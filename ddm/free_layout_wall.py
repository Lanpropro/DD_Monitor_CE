"""Saved free-layout pages, slot numbering and geometry shared by the real wall and snapshots."""
from dataclasses import dataclass, replace
from functools import cached_property
import re

from PySide6.QtCore import QIODevice, QRect, QRectF, QSaveFile

from .data_paths import user_home
from .free_layout import (CollapsedLayout, DIRECTIONS, MIN_EDGE, SIZE, convert_video_to_chat, decode_panes,
                          encode, layout_aspect, moved, nearest_box, obstacles, problem, read_drawing)
from .free_layout_adapt import adapt_collapsed, adapt_single_video

PAGE_KEY = re.compile(r'free:([0-9a-f]{32}):(landscape|portrait)')


def default_directory():
    # Keep designs made with the standalone editor available in the host.
    return user_home() / 'free-layout-preview'


@dataclass(frozen=True)
class FreePage:
    name: str
    panes: tuple
    fitted: bool = False
    aspect: float | None = None
    collapsed: CollapsedLayout | None = None

    @classmethod
    def ordered(cls, name, panes, fitted=False, aspect=None, collapsed=None):
        # Stable video numbers map to consecutive real player slots. Chat cells
        # follow them and never allocate hidden players.
        return cls(name, tuple(sorted(panes, key=lambda p: (p.kind == '弹幕', p.number))),
                   fitted, aspect, collapsed)

    @classmethod
    def from_state(cls, state):
        if not isinstance(state, dict) or not isinstance(state.get('name'), str) or not state['name'].strip():
            raise ValueError('自由布局名称无效')
        panes = decode_panes(state.get('panes'))
        return cls.ordered(state['name'], panes, state.get('fitted', True), layout_aspect(state.get('aspect')),
                           CollapsedLayout.read(state.get('collapsed'), panes))

    def state(self):
        state = dict(name=self.name, panes=[p.state() for p in self.panes], fitted=self.fitted)
        if self.aspect is not None:
            state['aspect'] = self.aspect
        if self.collapsed is not None:
            state['collapsed'] = self.collapsed.state()
        return state

    def for_collapsed(self, width, height, portrait, expanded_aspect):
        if self.collapsed is not None and (panes := self.collapsed.apply(self.panes)) is not None:
            return replace(self, panes=tuple(panes), fitted=True, aspect=self.collapsed.aspect, collapsed=None)
        source = self.aspect or (self.default_aspect(portrait) if self.fitted else expanded_aspect)
        if len(self.panes) == 1 and self.panes[0].kind == '画面' and width > 0 and height > 0:
            pane = adapt_single_video(self.panes[0], expanded_aspect, width / height,
                                      source if self.fitted else expanded_aspect)
            panes = (pane,)
        else:
            panes = adapt_collapsed(self.panes, source, width, height, portrait)
        return replace(self, panes=panes, fitted=False, aspect=None, collapsed=None)

    @cached_property
    def video_count(self):
        return sum(p.kind == '画面' for p in self.panes)

    @cached_property
    def cells(self):
        return [(t, l, b - t, r - l) for l, t, r, b in (p.box for p in self.panes)]

    @cached_property
    def sources(self):
        slots = {p.number: i for i, p in enumerate(self.panes[:self.video_count])}
        return {i: slots.get(p.source, -1) for i, p in enumerate(self.panes) if p.kind == '弹幕'}

    def rebind(self, bindings, tiles):
        numbers = {t: p.number for t, p in zip(tiles, self.panes[:self.video_count])}
        return replace(self, panes=tuple(replace(p, source=numbers.get(bindings[i], 0))
                                         if i in self.sources else p for i, p in enumerate(self.panes)))

    @staticmethod
    def default_aspect(portrait):
        return 9 / 16 if portrait else 16 / 9

    @staticmethod
    def board(area, portrait, aspect=None):
        # Fit the designed board into the available wall. Round shared endpoints
        # together so adjacent panes meet and a 16:9 video stays 16:9.
        aspect = aspect or FreePage.default_aspect(portrait)
        w = min(area.width(), area.height() * aspect)
        h = w / aspect
        x = area.x() + (area.width() - w) / 2
        y = area.y() + (area.height() - h) / 2
        return QRectF(x, y, w, h)

    @classmethod
    def expand_fitted(cls, panes, area, portrait, aspect=None):
        """Express the old board's four edges in whole-wall coordinates."""
        board = cls.board(area, portrait, aspect)

        def x(value):
            return round(((board.left() - area.left())*SIZE + value*board.width()) / area.width())

        def y(value):
            return round(((board.top() - area.top())*SIZE + value*board.height()) / area.height())

        return [replace(p, box=(x(p.box[0]), y(p.box[1]), x(p.box[2]), y(p.box[3]))) for p in panes]

    def resized(self, cell, edges, delta, area, portrait, proportional, *, clamp=False, crossing=False):
        board = self.board(area, portrait, self.aspect) if self.fitted else QRectF(area)
        if board.isEmpty():
            return None
        gesture = 'move' if edges == 'move' else ''.join(edge[0] for edge in edges)
        dx = round(delta.x() * SIZE / board.width())
        dy = round(delta.y() * SIZE / board.height())
        panes = moved(self.panes, cell, gesture, dx, dy, proportional)
        if (gesture == 'move' and crossing) or not problem(panes):
            return replace(self, panes=tuple(panes))
        if not clamp:
            return None
        if gesture == 'move':
            # Only the held frame may overlap. Release never resizes or displaces neighbours.
            box = nearest_box(panes, cell, (board.width(), board.height()))
            if box is None:
                return self
            panes[cell] = replace(panes[cell], box=box)
            return replace(self, panes=tuple(panes))

        # Keep the last usable geometry when the cursor passes the wall or a neighbour.
        steps = max(abs(dx), abs(dy))
        low, high = 1, steps - 1
        best = self.panes
        while low <= high:
            step = (low + high) // 2
            candidate = moved(self.panes, cell, gesture, round(dx * step / steps),
                              round(dy * step / steps), proportional)
            if problem(candidate):
                high = step - 1
            else:
                best = tuple(candidate)
                low = step + 1
        return replace(self, panes=best)

    def wheel_resized(self, cell, step, *, height_only):
        """Resize one slot without dragging a shared divider or moving another slot."""
        pane = self.panes[cell]
        x, y, r, b = pane.box
        width, height = r - x, b - y
        # A 10% growth step uses 1/1.1 for the reverse direction.
        factor = .1 if step > 0 else -1 / 11
        dx, dy = round(width * factor), round(height * factor)
        if height_only:
            if pane.ratio_locked:
                return self
            top, bottom = (y if pane.locked else 0), SIZE
            for left, low, right, high in obstacles(self.panes, cell):
                if x < right and r > left:
                    if high <= y:
                        top = max(top, high)
                    elif low >= b:
                        bottom = min(bottom, low)
            extent = max(MIN_EDGE, height + dy)
            end = min(bottom, y + extent)
            panes = list(self.panes)
            panes[cell] = replace(pane, box=(x, max(top, end - extent), r, end))
        else:
            # Prefer keeping the top-left fixed. At a boundary try the other
            # corners so an unlocked pane can still grow into remaining space.
            def area(items):
                left, top, right, bottom = items[cell].box
                return (right - left) * (bottom - top)

            choices = ('rb',) if step < 0 or pane.locked else ('rb', 'lb', 'rt', 'lt')
            candidates = (moved(self.panes, cell, edges, -dx if 'l' in edges else dx,
                                -dy if 't' in edges else dy, proportional=True) for edges in choices)
            panes = max(candidates, key=area)
        return replace(self, panes=tuple(panes))

    def video_as_chat(self, cell):
        video = self.panes[cell]
        if video.locked:
            raise ValueError('请先解锁要切换的画面格')
        number = max((p.number for p in self.panes if p.kind == '弹幕'), default=0) + 1
        chat = replace(video, kind='弹幕', number=number)
        panes = convert_video_to_chat(self.panes, video.number, number)
        return self._converted(panes, video, chat)

    def chat_as_video(self, cell):
        chat = self.panes[cell]
        number = max((p.number for p in self.panes if p.kind == '画面'), default=0) + 1
        video = replace(chat, kind='画面', number=number, source=0, follow_main=False, overlay=False)
        panes = list(self.panes)
        panes[cell] = video
        return self._converted(panes, chat, video)

    def _converted(self, panes, old, new):
        candidate = replace(self, collapsed=None).with_panes(panes)
        if self.collapsed is None:
            return candidate
        boxes = tuple((new.kind, new.number, box) if (kind, n) == (old.kind, old.number)
                      else (kind, n, box) for kind, n, box in self.collapsed.boxes)
        collapsed = replace(self.collapsed, boxes=tuple(sorted(boxes)))
        if collapsed.apply(candidate.panes) is None:
            raise ValueError('收起排布中的弹幕格会重叠，请先调整排布')
        return replace(candidate, collapsed=collapsed)

    def exchanged(self, chat, video):
        if chat not in self.sources or not 0 <= video < self.video_count:
            return None
        first, second = self.panes[chat], self.panes[video]
        if not first.allows_box(second.box) or not second.allows_box(first.box):
            return None
        panes = list(self.panes)
        panes[chat], panes[video] = replace(first, box=second.box), replace(second, box=first.box)
        return None if problem(panes) else replace(self, panes=tuple(panes))

    def with_panes(self, panes):
        if reason := problem(panes):
            raise ValueError(reason)
        collapsed = self.collapsed
        if collapsed is not None:
            old = {(kind, number): box for kind, number, box in collapsed.boxes}
            boxes = tuple(sorted((p.kind, p.number, old.get((p.kind, p.number), p.box)) for p in panes))
            collapsed = replace(collapsed, boxes=boxes)
            if collapsed.apply(panes) is None:
                collapsed = None
        return self.ordered(self.name, panes, self.fitted, self.aspect, collapsed)

    def geometry(self, area, portrait):
        board = self.board(area, portrait, self.aspect) if self.fitted else area
        x, y, w, h = board.getRect()
        # Round a free-standing pane's size once, independent of its position.
        # Shared edges still use one common pixel boundary on both sides.
        lefts = {p.box[0] for p in self.panes}
        tops = {p.box[1] for p in self.panes}
        rects = {}
        for i, p in enumerate(self.panes):
            l, t, r, b = p.box
            left, top = round(x + w*l/SIZE), round(y + h*t/SIZE)
            width = round(x + w*r/SIZE) - left if r in lefts or r == SIZE else round(w*(r-l)/SIZE)
            height = round(y + h*b/SIZE) - top if b in tops or b == SIZE else round(h*(b-t)/SIZE)
            rects[i] = QRect(left, top, max(1, width), max(1, height))
        return rects

    @staticmethod
    def borders(rects):
        lines = {}
        for cell, rect in rects.items():
            for edge, x in (('left', rect.left()), ('right', rect.right())):
                lines[cell, edge] = QRect(x, rect.top(), 1, rect.height())
            for edge, y in (('top', rect.top()), ('bottom', rect.bottom())):
                lines[cell, edge] = QRect(rect.left(), y, rect.width(), 1)
        return lines


def write_design(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    file = QSaveFile(str(path))
    payload = raw.encode('utf-8')
    if not file.open(QIODevice.WriteOnly) or file.write(payload) != len(payload) or not file.commit():
        raise OSError(file.errorString())


class FreeLayouts:
    """Disk presets and the applied versions have independent lifetimes."""
    def __init__(self, saved=None, directory=None):
        self.directory = directory or default_directory()
        self.applied = {}
        for key, state in (saved.items() if isinstance(saved, dict) else ()):
            if isinstance(key, str) and PAGE_KEY.fullmatch(key):
                try:
                    self.applied[key] = FreePage.from_state(state)
                except ValueError:
                    pass

    def read(self, path):
        try:
            name, pages, fitted, aspects, collapsed = read_drawing(path.read_text(encoding='utf-8-sig'))
        except (KeyError, TypeError, ValueError, OSError):
            return {}
        return {f'free:{path.stem}:{orientation}': FreePage.ordered(
                    name, pages[d], d in fitted, aspects.get(d), collapsed.get(d))
                for d, orientation in zip(DIRECTIONS, ('landscape', 'portrait')) if pages[d]}

    def available(self):
        pages = {}
        for path in sorted(self.directory.glob('*.json')):
            if re.fullmatch('[0-9a-f]{32}', path.stem):
                pages.update(self.read(path))
        return pages

    def read_pair(self, key):
        match = PAGE_KEY.fullmatch(key)
        return self.read(self.directory / (match[1] + '.json')) if match else {}

    def save_applied(self, key):
        """Write the current wall into its template, keeping the other orientation."""
        match = PAGE_KEY.fullmatch(key)
        page = self.applied.get(key)
        if not match or page is None or not page.panes:
            raise ValueError('当前没有可保存的格子')
        path = self.directory / (match[1] + '.json')
        try:
            name, pages, fitted, aspects, collapsed = read_drawing(path.read_text(encoding='utf-8-sig'))
        except (KeyError, TypeError) as error:
            raise ValueError('无法识别布局') from error
        direction = '竖屏' if match[2] == 'portrait' else '横屏'
        pages[direction] = page.panes
        fitted.discard(direction)
        aspects.pop(direction, None)
        collapsed.pop(direction, None)
        if page.fitted:
            fitted.add(direction)
        if page.aspect is not None:
            aspects[direction] = page.aspect
        if page.collapsed is not None:
            collapsed[direction] = page.collapsed
        write_design(path, encode(name, pages, fitted, aspects=aspects, collapsed=collapsed))

    def delete(self, key):
        match = PAGE_KEY.fullmatch(key)
        if not match:
            raise ValueError('请选择绘制的布局')
        path = self.directory / (match[1] + '.json')
        try:
            name, pages, fitted, aspects, collapsed = read_drawing(path.read_text(encoding='utf-8-sig'))
        except FileNotFoundError:
            return
        except (KeyError, TypeError) as error:
            raise ValueError('无法识别布局') from error
        direction = '横屏' if match[2] == 'landscape' else '竖屏'
        pages[direction] = []
        fitted.discard(direction)
        aspects.pop(direction, None)
        collapsed.pop(direction, None)
        if any(pages.values()):
            write_design(path, encode(name, pages, fitted, aspects=aspects, collapsed=collapsed))
        else:
            path.unlink(missing_ok=True)

    def select(self, key, pair=None):
        if pair is None:
            pair = self.read_pair(key)
        if key not in pair:
            return False
        for orientation in ('landscape', 'portrait'):
            self.applied.pop(key.rsplit(':', 1)[0] + ':' + orientation, None)
        self.applied.update(pair)
        return True

    def state(self, keys):
        # Retain the paired orientation even if it has not been visited yet.
        pairs = {k.rsplit(':', 1)[0] for k in keys if k in self.applied}
        return {k: p.state() for k, p in self.applied.items() if k.rsplit(':', 1)[0] in pairs}
