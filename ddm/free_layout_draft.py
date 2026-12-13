"""The local drawing session, separate from reusable layout presets."""
from dataclasses import dataclass, replace
import json
from uuid import uuid4

from .free_layout import (CollapsedLayout, DIRECTIONS, Pane, blank, collapsed_slots,
                          decode_panes, encode, layout_aspect, problem)
from .free_layout_wall import FreePage, write_design


DRAFT_CARD = 'drawing-draft'
_DRAFT_FILE = 'current-drawing.draft'
_CURRENT_LAYOUT = 'free:7418b5db881643cf93bbe69047ab4304'
_DRAFT_LAYOUT = 'free:d21a606a1e6242ec81dfa8c955e7062b'


@dataclass
class DrawingDraft:
    name: str
    pages: dict
    fitted: set
    aspects: dict
    compact_pages: dict
    compact_aspects: dict
    placements: dict
    direction: str
    collapsed: bool

    @classmethod
    def current(cls, host):
        """Edit the visible wall without loading or replacing the saved drawing."""
        wall = host.wall
        if wall.free_page and not wall.layout_id.startswith(_CURRENT_LAYOUT + ':'):
            if wall.layout_id.startswith(_DRAFT_LAYOUT + ':'):
                return cls.open(host)
            return None, None
        portrait = host.sidebar.side == 'top'
        direction = '竖屏' if portrait else '横屏'
        key = f"{_CURRENT_LAYOUT}:{'portrait' if portrait else 'landscape'}"
        draft = cls('我的布局', blank(), set(), {}, {}, {}, {d: {} for d in DIRECTIONS}, direction, False)
        if wall.free_page is None:
            from .free_layout_editor import capture_wall
            _, panes = capture_wall(wall)
            host.layout_presets.free.applied[key] = FreePage.ordered(draft.name, panes)
            host.window_layout.on_layout_changed(key, preserve_rooms=True)
            host._save_timer.start()
        return draft, wall.layout_id

    @staticmethod
    def is_saved_draft(key):
        return key.startswith(_DRAFT_LAYOUT + ':')

    @classmethod
    def open(cls, host):
        presets, wall = host.layout_presets, host.wall
        portrait = host.sidebar.side == 'top'
        direction = '竖屏' if portrait else '横屏'
        key = f"{_DRAFT_LAYOUT}:{'portrait' if portrait else 'landscape'}"
        saved = cls.load(presets.free.directory)
        draft = saved or cls('我的布局', blank(), set(), {}, {}, {},
                             {d: {} for d in DIRECTIONS}, direction, False)
        resume_blank = saved is not None and saved.direction == direction and not saved.pages[direction]
        draft.direction = direction
        if wall.layout_id == key:
            return draft, key
        tiles = [tile for tile in wall.tiles if tile.isVisibleTo(wall)]
        rooms = [str(tile.room['room_id']) for tile in tiles if tile.room.get('room_id')]
        duplicate_rooms = len(rooms) != len(set(rooms))
        chats = sum(panel.isVisibleTo(wall) for panel in wall.pane_danmaku.rendered()
                    if panel not in wall.pane_danmaku.floating)
        page = draft.page(direction)
        if page and not duplicate_rooms and page.video_count >= len(rooms) and len(page.sources) >= chats:
            placement = draft.resume_rooms(page, rooms)
        elif resume_blank and not rooms and not chats:
            page = FreePage.ordered(draft.name.strip() or '我的布局', [])
            placement = {}
        else:
            page = draft.capture_page(wall, tiles, chats)
            placement = {pane.number: str(tile.room['room_id'])
                         for pane, tile in zip(page.panes[:page.video_count], tiles) if tile.room.get('room_id')}

        if duplicate_rooms:
            # A room-combination snapshot requires unique IDs. The current wall already owns these tiles.
            presets.free.applied[key] = page
            host.window_layout.on_layout_changed(key, preserve_rooms=True)
            host._save_timer.start()
        elif not presets.apply_drawing(key, page, placement):
            return None, None
        return draft, key

    def capture_page(self, wall, tiles, chats):
        if wall.free_page:
            return replace(wall.free_page, name=self.name.strip() or '我的布局')
        if tiles or chats:
            from .free_layout_editor import capture_wall
            _, panes = capture_wall(wall)
        else:
            panes = [Pane('画面', 1, (0, 0, 500, 500))]
        return FreePage.ordered(self.name.strip() or '我的布局', panes)

    def page(self, direction):
        panes = self.pages[direction]
        if not panes or problem(panes):
            return None
        compact = self.compact_pages.get(direction)
        mapped = collapsed_slots(panes, compact) if compact else None
        collapsed = None
        if mapped and not problem(mapped):
            collapsed = CollapsedLayout.from_panes(self.compact_aspects[direction], mapped)
        return FreePage.ordered(self.name.strip() or '我的布局', panes, direction in self.fitted,
                                self.aspects.get(direction), collapsed)

    def resume_rooms(self, page, rooms):
        saved = self.placements[self.direction]
        numbers = [pane.number for pane in page.panes[:page.video_count]]
        pending = list(rooms)
        placement = {}
        for number in numbers:
            room = saved.get(number)
            if room in pending:
                placement[number] = room
                pending.remove(room)
        for number, room in zip((n for n in numbers if n not in placement), pending):
            placement[number] = room
        for number in numbers:
            room = saved.get(number)
            if number not in placement and room and room not in placement.values():
                placement[number] = room
        return placement

    def update(self, page, tiles, name, collapsed):
        direction = self.direction
        self.name = name
        self.collapsed = collapsed
        self.pages[direction] = list(page.panes)
        self.fitted.discard(direction)
        self.aspects.pop(direction, None)
        self.compact_pages.pop(direction, None)
        self.compact_aspects.pop(direction, None)
        if page.fitted:
            self.fitted.add(direction)
        if page.aspect is not None:
            self.aspects[direction] = page.aspect
        if page.collapsed and (compact := page.collapsed.apply(page.panes)) is not None:
            self.compact_pages[direction] = compact
            self.compact_aspects[direction] = page.collapsed.aspect
        self.placements[direction] = {pane.number: str(tile.room['room_id'])
                                      for pane, tile in zip(page.panes[:page.video_count], tiles)
                                      if tile.room.get('room_id')}

    def save_preset(self, directory):
        name = self.name.strip()
        if not name:
            raise ValueError('请输入布局名称')
        pages = {direction: self.page(direction) for direction in DIRECTIONS}
        if not any(pages.values()):
            raise ValueError('请先画一个画面格或弹幕格，再保存布局')
        if any(self.pages[d] and page is None for d, page in pages.items()):
            raise ValueError('请先调整有重叠的排布')
        raw = encode(name, self.pages, self.fitted, aspects=self.aspects,
                     collapsed={d: page.collapsed for d, page in pages.items() if page and page.collapsed})
        write_design(directory / f'{uuid4().hex}.json', raw)

    @classmethod
    def load(cls, directory):
        try:
            data = json.loads((directory / _DRAFT_FILE).read_text(encoding='utf-8'))
        except FileNotFoundError:
            return None
        if not isinstance(data, dict) or data.get('version') != 1:
            raise ValueError('无法识别绘制草稿')
        try:
            pages = {d: decode_panes(data['pages'][d], draft=True) for d in DIRECTIONS}
            compact = {d: decode_panes(data['compact_pages'][d], draft=True)
                       for d in DIRECTIONS if d in data['compact_pages']}
            aspects = {d: aspect for d in DIRECTIONS if (aspect := layout_aspect(data['aspects'].get(d)))}
            compact_aspects = {d: layout_aspect(data['compact_aspects'].get(d)) or
                               (9 / 16 if d == '竖屏' else 16 / 9) for d in compact}
            placements = {
                d: {p.number: rid for p in pages[d] if p.kind == '画面'
                    and isinstance(rid := data['placements'][d].get(str(p.number)), str) and rid}
                for d in DIRECTIONS
            }
            direction = data['direction']
            if direction not in DIRECTIONS or not isinstance(data['name'], str):
                raise ValueError('无法识别绘制草稿')
            fitted = {d for d in DIRECTIONS if d in data['fitted'] and pages[d]}
        except (AttributeError, KeyError, TypeError) as error:
            raise ValueError('无法识别绘制草稿') from error
        return cls(data['name'], pages, fitted, aspects, compact, compact_aspects,
                   placements, direction, data.get('collapsed') is True)

    def save(self, directory):
        payload = {
            'version': 1, 'name': self.name, 'direction': self.direction,
            'collapsed': self.collapsed, 'fitted': sorted(self.fitted),
            'aspects': self.aspects, 'compact_aspects': self.compact_aspects,
            'placements': self.placements,
            'pages': {d: [pane.state() for pane in panes] for d, panes in self.pages.items()},
            'compact_pages': {d: [pane.state() for pane in panes]
                              for d, panes in self.compact_pages.items()},
        }
        write_design(directory / _DRAFT_FILE, json.dumps(payload, ensure_ascii=False))
