"""Paint and manipulate a draft with no native video surfaces."""
from dataclasses import replace

from PySide6.QtCore import QElapsedTimer, QEvent, QLineF, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from . import motion, theme
from .free_layout import (DEFAULT_GRID, SIZE, Pane, bounds, grid_marks, insert_style, members, moved,
                          problem, room_box, translated)
from .free_layout_rooms import ROOM_MIME, paint_room_identity
from .free_layout_wall import FreePage
from .shortcut_actions import DEFAULT_SHORTCUTS, DRAWING_SHORTCUTS
from .sidebar_drag import ROOM_MIME as FOLLOW_ROOM_MIME


def paint_tile(p, rect, pane, selected=False, hover=False, room=None, avatar=None, status='',
               *, preview=False, seamless=False):
    if not seamless:
        rect = rect.adjusted(2, 2, -2, -2)
    if rect.isEmpty():
        return
    chat = pane.kind == '弹幕'
    accent = QColor('#91d9c5' if chat else '#89c9f1')
    p.save()
    p.setClipRect(rect)
    if preview:
        fill = theme.qcolor(theme.CONTENT if chat else theme.BG if theme._skin_active else theme.TILE_BG)
        if theme._skin_active or pane.overlay:
            fill.setAlphaF(.88 if chat else .84)
        p.setPen(Qt.NoPen if seamless else QPen(theme.qcolor(theme.BORDER), 1))
        p.setBrush(fill)
        radius = 0 if seamless else 9
        p.drawRoundedRect(rect, radius, radius)
    else:
        ramp = QLinearGradient(rect.topLeft(), rect.bottomRight())
        ramp.setColorAt(0, QColor('#243e3d' if chat else '#25435a'))
        ramp.setColorAt(1, QColor('#16272a' if chat else '#172632'))
        p.setPen(QPen(QColor(theme.ACCENT) if selected else accent if hover else ramp.stops()[0][1].lighter(127),
                      2 if selected else 1))
        p.setBrush(ramp)
        p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 7, 7)
    if room and room[1] is not None:
        inset = rect if seamless else rect.adjusted(2, 2, -2, -2)
        clip = QPainterPath()
        clip.addRoundedRect(inset, 0 if seamless else 6, 0 if seamless else 6)
        p.setClipPath(clip)
        pixmap = room[1]
        size = pixmap.size().toSizeF()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(inset, Qt.black)
        size.scale(inset.size(), Qt.KeepAspectRatio)
        target = QRectF(QPointF(), size)
        target.moveCenter(inset.center())
        p.drawPixmap(target, pixmap, QRectF(pixmap.rect()))
    if room:
        paint_room_identity(p, rect, room[0], avatar)
        if status and rect.height() >= 65:
            p.setPen(Qt.white)
            text = p.fontMetrics().elidedText(status, Qt.ElideRight, max(0, int(rect.width()-16)))
            p.drawText(rect, Qt.AlignCenter, text)
    elif not preview and rect.width() >= 66 and rect.height() >= 34:
        text = rect.adjusted(12, 8, -8, -5)
        font = QFont(p.font())
        font.setPixelSize(13)
        font.setBold(True)
        p.setFont(font)
        p.setPen(accent)
        p.drawText(text, Qt.AlignLeft | Qt.AlignTop, p.fontMetrics().elidedText(pane.label, Qt.ElideRight, int(text.width())))
        if chat and rect.height() > 64:
            font.setBold(False)
            font.setPixelSize(12)
            p.setFont(font)
            p.drawText(text.adjusted(0, 23, 0, 0), Qt.AlignLeft | Qt.AlignTop,
                       f'来自画面 {pane.source:02}' if pane.source else '待绑定画面')
        elif not chat and not room and min(rect.width(), rect.height()) > 72:
            # Indicate a video surface independently of the text label.
            cx, cy = rect.center().toTuple()
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor('#55778e'), 1))
            for sx in (-1, 1):
                for sy in (-1, 1):
                    a = QPointF(cx + sx * 19, cy + sy * 12)
                    p.drawLine(a, a - QPointF(sx * 7, 0))
                    p.drawLine(a, a - QPointF(0, sy * 6))
            p.drawPoint(rect.center())
    p.restore()


def snap_offset(values, delta, targets, tolerance, held=None):
    if held is not None:
        feature, target = held
        if (feature < len(values) and target in targets and
                abs(target - values[feature] - delta) <= tolerance * 1.8):
            return target - values[feature], held
    distance, target, feature = min((abs(mark-value-delta), mark, i)
                                    for i, value in enumerate(values) for mark in targets)
    if distance <= tolerance:
        return target - values[feature], (feature, target)
    return delta, None


class SnapGuides(QObject):
    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.matches = [None, None]
        self.spread = [0., 0.]
        self.speed = [0., 0.]
        self.clock = QElapsedTimer()
        self.timer = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self.timer.timeout.connect(self.step)

    def show_matches(self, matches):
        if self.matches == matches:
            return
        animate = self.canvas.isVisible() and motion.enabled()
        for axis, match in enumerate(matches):
            if match is None or not animate:
                self.spread[axis] = self.speed[axis] = 0.
            elif match != self.matches[axis]:
                self.speed[axis] = min(190., self.speed[axis] + 145.)
        self.matches = matches
        if animate and any(matches) and not self.timer.isActive():
            self.clock.start()
            self.timer.start()
        elif not animate or not any(matches):
            self.timer.stop()
        self.canvas.update()

    def line(self, axis, mark):
        f = self.canvas.frame()
        if axis == 0:
            x = f.left() + mark * f.width() / SIZE
            return QLineF(x, f.top(), x, f.bottom())
        y = f.top() + mark * f.height() / SIZE
        return QLineF(f.left(), y, f.right(), y)

    def step(self):
        elapsed = self.clock.restart() / 1000
        animate = self.canvas.isVisible() and motion.enabled()
        for axis, match in enumerate(self.matches):
            if match is None:
                continue
            spread, speed = motion.spring_step(self.spread[axis], self.speed[axis], 0., elapsed, response=.28)
            if not animate or (abs(spread) < .06 and abs(speed) < .6):
                spread = speed = 0.
            self.spread[axis], self.speed[axis] = spread, speed
            line = self.line(axis, match[1])
            self.canvas.update(QRectF(line.p1(), line.p2()).normalized().adjusted(-9, -9, 9, 9).toAlignedRect())
        if not any(self.speed) and not any(self.spread):
            self.timer.stop()

    def paint(self, p):
        for axis, match in enumerate(self.matches):
            if match is None:
                continue
            line = self.line(axis, match[1])
            color = theme.qcolor(theme.ACCENT)
            halo = QColor(color)
            halo.setAlpha(65)
            p.setPen(QPen(halo, 3 + min(8, max(0, self.spread[axis]))))
            p.drawLine(line)
            p.setPen(QPen(color, 1.5))
            p.drawLine(line)
            cap = 4 + min(5, max(0, self.spread[axis]))
            offset = QPointF(cap, 0) if axis == 0 else QPointF(0, cap)
            for end in (line.p1(), line.p2()):
                p.drawLine(end-offset, end+offset)


class LayoutCanvas(QWidget):
    committed = Signal(list, int)
    roomDropped = Signal(str, list, int)
    selected = Signal(int)
    groupRequested = Signal(bool)
    deleteRequested = Signal()
    copyRequested = Signal()
    pasteRequested = Signal()
    escapeRequested = Signal()
    viewportChanged = Signal()
    message = Signal(str)
    geometryPreviewed = Signal(object)

    def __init__(self, wall=None):
        super().__init__()
        self.wall = wall
        self.setMinimumSize(310, 240)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.panes = []
        self.direction = '横屏'
        self.wall_direction = '横屏'
        self.index = self.hover = -1
        self.indices = set()
        self.marquee = None
        self.style_panes = None
        self.template = None
        self.expand_groups = True
        self.wall_margins = None
        self.fitted = False
        self.frame_aspect = None
        self.locked = False
        self.drawing_shortcuts = {}
        self.tool = self.drag = self.candidate = None
        self.creation_ratio = None
        self.aspect_locked = False
        self.outside = self.last_drag_pos = None
        self.from_margin = False
        self.snap = True
        self.snap_grid = False
        self.grid_spec = DEFAULT_GRID
        self.guides = SnapGuides(self)
        self.drag_axis = None
        self.show_grid = True
        self.pick_video = False
        self.reason = ''
        self.placements = {}
        self.room_previews = {}
        self.room_avatars = {}
        self.room_status = {}
        self.room_info = None
        self.drag_room = None
        self.drag_aspect = None
        self.drop_preview = None

    def available_frame(self):
        if self.wall_margins is not None:
            area = QRectF(self.rect().marginsRemoved(self.wall_margins))
            if self.direction == self.wall_direction:
                return area
            return FreePage.board(area, self.direction == '竖屏')
        area = QRectF(self.rect()).adjusted(15, 16, -15, -16)
        return FreePage.board(area, self.direction == '竖屏')

    def frame(self):
        area = self.available_frame()
        if self.frame_aspect is not None or self.fitted:
            return FreePage.board(area, self.direction == '竖屏', self.frame_aspect)
        return area

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.viewportChanged.emit()

    def tile_rect(self, box):
        frame = self.frame()
        x, y, r, b = box
        return QRectF(frame.x() + x * frame.width() / SIZE, frame.y() + y * frame.height() / SIZE,
                      (r - x) * frame.width() / SIZE, (b - y) * frame.height() / SIZE)

    def units(self, pos):
        frame = self.frame()
        return (round((pos.x() - frame.x()) * SIZE / frame.width()),
                round((pos.y() - frame.y()) * SIZE / frame.height()))

    def reset_gesture(self):
        self.drag_axis = None
        self.guides.show_matches([None, None])
        self.drag = self.candidate = self.tool = None
        self.marquee = self.style_panes = self.template = None
        self.outside = self.last_drag_pos = None
        self.from_margin = False
        self.pick_video = False
        self.reason = ''
        self.unsetCursor()
        self.update()

    def select(self, indices, primary=-1):
        self.indices = members(self.panes, indices) if self.expand_groups else set(indices)
        self.index = primary if primary in self.indices else min(self.indices, default=-1)
        self.selected.emit(self.index)
        self.update()

    def hit(self, pos):
        for i in reversed(self.order(self.panes)):
            if self.pick_video and self.panes[i].kind != '画面':
                continue
            rect = self.tile_rect(self.panes[i].box)
            if rect.contains(pos):
                x, y = pos.toTuple()
                edge = ('l' if x - rect.left() < 7 else 'r' if rect.right() - x < 7 else '')
                edge += ('t' if y - rect.top() < 7 else 'b' if rect.bottom() - y < 7 else '')
                return i, edge or 'move'
        return -1, ''

    @staticmethod
    def order(panes):
        return sorted(range(len(panes)), key=lambda i: panes[i].overlay)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        frame = self.frame()
        if self.locked:
            if self.wall is None:
                p.fillRect(event.rect(), theme.qcolor(theme.BG))
            else:
                self.wall.paint_backdrop(p, event.rect(), area=self.rect(), custom_layout=True)
        else:
            p.fillRect(self.rect(), theme.qcolor(theme.SIDEBAR))
            p.fillRect(frame, theme.qcolor(theme.BG))
            p.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 1))
            p.drawRect(frame)
        if self.show_grid and not self.locked:
            for axis, divisions in enumerate(self.grid_spec):
                for mark in grid_marks(divisions):
                    p.drawLine(self.guides.line(axis, mark))
        panes = self.candidate if self.candidate is not None else self.panes
        selected = self.indices
        if self.drag and self.tool and self.candidate:
            selected = {len(panes) - 1}
        elif self.style_panes and self.candidate:
            selected = set(range(len(self.panes), len(panes)))
        for i in self.order(panes):
            pane = panes[i]
            rect = self.tile_rect(pane.box)
            if not event.rect().intersects(rect.toAlignedRect()):
                continue
            rid = self.placements.get(pane.number) if pane.kind == '画面' else None
            paint_tile(p, rect, pane, not self.locked and i in selected, not self.locked and i == self.hover,
                       self.room_previews.get(rid), self.room_avatars.get(rid), self.room_status.get(rid, ''),
                       preview=self.locked, seamless=self.locked and self.wall and self.wall.property('seamless'))
        if not self.locked and selected:
            rect = self.tile_rect(bounds([panes[i] for i in selected])).normalized().adjusted(3, 3, -3, -3)
            color = QColor(theme.ERROR if self.reason else theme.ACCENT)
            p.setPen(QPen(color, 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect, 6, 6)
            if len(selected) == 1:
                p.setBrush(color)
                for a in (rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight()):
                    p.drawEllipse(a, 3, 3)
        self.guides.paint(p)
        self.paint_marquee(p)
        if self.drop_preview:
            self.paint_drop_preview(p)
        elif not self.locked and not panes and not self.drag:
            p.setPen(theme.qcolor(theme.TEXT2))
            hint = '拖入关注卡或原墙画面，或选择工具绘制空格' if self.room_info else '选择添加工具，在画布上拖出一个格子'
            p.drawText(frame, Qt.AlignCenter, hint)

    def paint_marquee(self, painter):
        if self.marquee:
            start, end, _ = self.marquee
            painter.setPen(QPen(QColor(theme.ACCENT), 1, Qt.DashLine))
            painter.setBrush(QColor(0, 161, 214, 38))
            painter.drawRect(QRectF(start, end).normalized())

    def paint_drop_preview(self, painter):
        rect = self.tile_rect(self.drop_preview).adjusted(2, 2, -2, -2)
        painter.setPen(QPen(QColor(theme.ACCENT), 2, Qt.DashLine))
        painter.setBrush(QColor(0, 161, 214, 45))
        painter.drawRoundedRect(rect, 6, 6)

    def room_target(self, pos):
        panes = self.panes
        for index, pane in enumerate(panes):
            if pane.kind == '画面' and self.tile_rect(pane.box).contains(pos):
                break
        else:
            box = room_box(panes, self.units(pos), self.drag_aspect, self.frame().size().toTuple())
            if box is None:
                self.message.emit('这里放不下新画面，请拖到更大的空白处')
                return None
            number = max((p.number for p in panes if p.kind == '画面'), default=0) + 1
            index = len(panes)
            panes = [*panes, Pane('画面', number, box)]
        if reason := problem(panes):
            self.message.emit(reason)
            return None
        return panes, index

    @staticmethod
    def room_id(mime):
        return bytes(mime.data(FOLLOW_ROOM_MIME) or mime.data(ROOM_MIME)).decode('utf-8', errors='replace')

    def dragEnterEvent(self, event):
        self.drag_room = self.drag_aspect = self.drop_preview = None
        rid = self.room_id(event.mimeData())
        if not self.locked and rid and self.room_info and (info := self.room_info(rid)):
            self.drag_room = rid
            name, cover, self.drag_aspect = info
            self.room_previews[rid] = (name, cover)
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        self.drop_preview = None
        if not self.locked and self.drag_room and self.frame().contains(event.position()):
            if target := self.room_target(event.position()):
                panes, index = target
                self.drop_preview = panes[index].box
                event.acceptProposedAction()
        if self.drop_preview is None:
            event.ignore()
        self.update()

    def dragLeaveEvent(self, event):
        self.drop_preview = self.drag_room = self.drag_aspect = None
        self.update()

    def dropEvent(self, event):
        self.drop_preview = None
        self.update()
        rid = self.room_id(event.mimeData())
        if self.locked or not rid or rid != self.drag_room or not self.frame().contains(event.position()):
            return
        target = self.room_target(event.position())
        aspect = self.drag_aspect
        self.drag_room = self.drag_aspect = None
        if target and self.place_room(rid, *target, aspect):
            event.acceptProposedAction()

    def place_room(self, rid, panes, index, aspect):
        created = len(panes) > len(self.panes)
        self.roomDropped.emit(rid, panes, index)
        if created:
            self.message.emit(f'已按直播宽高比 {aspect:.2f} 放置' if aspect else '暂无直播尺寸，已按 16:9 放置')
        return True

    def mousePressEvent(self, event):
        if self.locked or event.button() != Qt.LeftButton:
            return
        if not self.frame().contains(event.position()):
            self.begin_outside(event.position())
            return
        self.setFocus()
        if self.style_panes:
            self.candidate = insert_style(self.panes, self.style_panes, *self.units(event.position()))
            if reason := problem(self.candidate):
                self.message.emit(reason)
            else:
                self.committed.emit(self.candidate, len(self.panes))
            self.update()
            return
        i, edges = self.hit(event.position())
        if self.edit_hit(i):
            self.escapeRequested.emit()
        if not self.tool:
            if self.pick_video:
                self.selected.emit(i)
                return
            additive = bool(event.modifiers() & Qt.ControlModifier)
            if i < 0:
                base = self.indices.copy() if additive else set()
                self.select(base)
                self.marquee = (event.position(), event.position(), base)
                return
            if additive:
                unit = members(self.panes, {i})
                self.select(self.indices - unit if i in self.indices else self.indices | unit, i)
                if i not in self.indices:
                    return
            else:
                self.select(self.indices if i in self.indices else {i}, i)
            if len(self.indices) > 1:
                edges = 'move'
        self.drag = (self.units(event.position()), edges)
        self.update()

    def edit_hit(self, index):
        # A deliberately overlaid chat can still be painted on a video.
        return (index >= 0 and self.tool and
                not (self.tool.overlay and self.panes[index].kind == '画面'))

    def begin_outside(self, pos):
        if not self.tool or self.locked:
            return False
        self.setFocus()
        self.outside = self.units(pos)
        self.from_margin = True
        return True

    def enter_board(self, pos):
        """Clip the latest pointer segment to the board to find the actual entry point."""
        if self.outside is None:
            return
        start, end = self.outside, self.units(pos)
        self.outside = end
        enter, leave = 0., 1.
        for a, b in zip(start, end):
            if a == b:
                if not 0 <= a <= SIZE:
                    return
            else:
                near, far = sorted((-a / (b - a), (SIZE - a) / (b - a)))
                enter, leave = max(enter, near), min(leave, far)
        if enter <= leave:
            anchor = tuple(round(a + (b - a) * enter) for a, b in zip(start, end))
            self.drag = (anchor, '')
            self.outside = None

    def set_snap(self, enabled):
        self.snap = enabled
        self.guides.show_matches([None, None])

    def set_grid_snap(self, enabled):
        self.snap_grid = enabled
        self.guides.show_matches([None, None])

    def set_grid_spec(self, spec):
        self.grid_spec = spec
        self.guides.show_matches([None, None])
        self.update()

    def proposal(self, pos, modifiers):
        shift = bool(modifiers & Qt.ShiftModifier)
        (ox, oy), edge = self.drag
        x, y = self.units(pos)
        peers = [p for i, p in enumerate(self.panes) if self.tool or i not in self.indices] if self.snap else []
        marks = []
        for axis, divisions in enumerate(self.grid_spec):
            targets = {0, SIZE // 2, SIZE} if self.snap else set()
            if self.snap_grid:
                targets.update(grid_marks(divisions))
            for p in peers:
                a, b = p.box[axis::2]
                targets.update((a, (a + b) // 2, b))
            marks.append(targets)
        fx, fy = (5 * SIZE / self.frame().width(), 5 * SIZE / self.frame().height())
        matches = [None, None]

        def offset(axis, values, delta, track=True):
            if not marks[axis]:
                return delta
            held = self.guides.matches[axis] if track else None
            adjusted, match = snap_offset(values, delta, marks[axis], (fx, fy)[axis], held)
            if track:
                matches[axis] = match
            return adjusted

        if self.tool:
            x += offset(0, [x], 0)
            y += offset(1, [y], 0)
            ax = ox + offset(0, [ox], 0, False)
            ay = oy + offset(1, [oy], 0, False)
            x, y = max(0, min(x, SIZE)), max(0, min(y, SIZE))
            width = self.tool.box[2] - self.tool.box[0]
            height = self.tool.box[3] - self.tool.box[1]
            board = self.frame()
            board_ratio = board.width() / board.height()
            # Convert a visible aspect to the draft's square coordinate system.
            ratio = self.creation_ratio
            if self.template:
                ratio = None
            elif ratio is not None:
                ratio /= board_ratio
            elif shift:
                ratio = 1 / board_ratio
            if not self.from_margin and abs(x - ax) < fx and abs(y - ay) < fy:
                if ratio:
                    height = min(width / ratio, height)
                    width, height = round(height * ratio), round(height)
                ax, ay = min(ax, SIZE - width), min(ay, SIZE - height)
                x, y = ax + width, ay + height
            elif ratio:
                sx = -1 if x < ax or ax == SIZE else 1
                sy = -1 if y < ay or ay == SIZE else 1
                height = min(max(abs(x - ax) / ratio, abs(y - ay)),
                             (ax if sx < 0 else SIZE - ax) / ratio,
                             ay if sy < 0 else SIZE - ay)
                x, y = ax + sx * round(height * ratio), ay + sy * round(height)
            box = (min(ax, x), min(ay, y), max(ax, x), max(ay, y))
            if self.template:
                from .free_layout_templates import arrange
                result = arrange(self.panes, set(), self.template, box, typed=True)
            else:
                result = [*self.panes, replace(self.tool, box=box)]
        else:
            l, t, r, b = bounds([self.panes[i] for i in self.indices])
            dx, dy = x - ox, y - oy
            moving = edge == 'move'
            if moving and modifiers & Qt.AltModifier:
                if self.drag_axis is None:
                    # Compare logical pixels on screen, independently of the wall aspect.
                    if max(abs(dx)/fx, abs(dy)/fy) < .6:
                        self.guides.show_matches([None, None])
                        return self.panes
                    self.drag_axis = 0 if abs(dx)/fx >= abs(dy)/fy else 1
            else:
                self.drag_axis = None
            xs = [l, r, (l + r) // 2] if moving else [l if 'l' in edge else r]
            ys = [t, b, (t + b) // 2] if moving else [t if 't' in edge else b]
            if self.drag_axis == 1:
                dx = 0
            elif (dx or dy) and (moving or 'l' in edge or 'r' in edge):
                dx = offset(0, xs, dx)
            if self.drag_axis == 0:
                dy = 0
            elif (dx or dy) and (moving or 't' in edge or 'b' in edge):
                dy = offset(1, ys, dy)
            if len(self.indices) > 1:
                result = translated(self.panes, self.indices, dx, dy)
            else:
                result = moved(self.panes, self.index, edge, dx, dy, proportional=self.aspect_locked or shift)
            box = bounds([result[i] for i in self.indices])

        # Clamping and proportional sizing can supersede a pointer snap.
        for axis, match in enumerate(matches):
            a, b = box[axis::2]
            points = (a, b, (a+b)//2) if edge == 'move' else (a, b)
            if match is not None and match[1] not in points:
                matches[axis] = None
        self.guides.show_matches(matches)
        return result

    def preview_drag(self, pos, modifiers):
        self.enter_board(pos)
        if self.drag:
            self.last_drag_pos = pos
            self.candidate = self.proposal(pos, modifiers)
            self.reason = problem(self.candidate)
            if not self.tool and len(self.indices) == 1:
                self.geometryPreviewed.emit(self.candidate[self.index].box)
            self.update()

    def drawing_shortcut(self, action):
        return self.drawing_shortcuts.get(action, DEFAULT_SHORTCUTS[action])

    def _drawing_action(self, event):
        pressed = QKeySequence(event.keyCombination()).toString()
        return next((action for action in DRAWING_SHORTCUTS
                     if pressed and pressed == self.drawing_shortcut(action)), None)

    def event(self, event):
        # Canvas bindings take precedence over window shortcuts with the same key.
        if event.type() == QEvent.ShortcutOverride and self._drawing_action(event):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        action = self._drawing_action(event)
        if action in ('drawing_delete', 'drawing_delete_alt'):
            if self.indices and not self.locked and not self.drag and not event.isAutoRepeat():
                self.deleteRequested.emit()
            event.accept()
        elif action in ('drawing_copy', 'drawing_paste'):
            if not self.locked and not self.drag and not self.marquee and not event.isAutoRepeat():
                signal = self.copyRequested if action == 'drawing_copy' else self.pasteRequested
                signal.emit()
            event.accept()
        elif action == 'drawing_cancel':
            self.escapeRequested.emit()
            event.accept()
        elif action in ('drawing_group', 'drawing_ungroup'):
            if not self.locked:
                self.groupRequested.emit(action == 'drawing_group')
            event.accept()
        elif event.key() in (Qt.Key_Shift, Qt.Key_Alt) and self.last_drag_pos is not None:
            flag = Qt.AltModifier if event.key() == Qt.Key_Alt else Qt.ShiftModifier
            self.preview_drag(self.last_drag_pos, event.modifiers() | flag)
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() in (Qt.Key_Shift, Qt.Key_Alt) and self.last_drag_pos is not None:
            flag = Qt.AltModifier if event.key() == Qt.Key_Alt else Qt.ShiftModifier
            self.preview_drag(self.last_drag_pos, event.modifiers() & ~flag)
        else:
            super().keyReleaseEvent(event)

    def mouseMoveEvent(self, event):
        if self.locked:
            return
        if self.marquee:
            self.update_marquee(event.position())
        elif self.style_panes:
            self.candidate = insert_style(self.panes, self.style_panes, *self.units(event.position()))
            self.reason = problem(self.candidate)
        elif self.drag or self.outside is not None:
            self.preview_drag(event.position(), event.modifiers())
        else:
            self.hover, edge = self.hit(event.position())
            cursors = {'l': Qt.SizeHorCursor, 'r': Qt.SizeHorCursor, 't': Qt.SizeVerCursor,
                       'b': Qt.SizeVerCursor, 'lt': Qt.SizeFDiagCursor, 'rb': Qt.SizeFDiagCursor,
                       'rt': Qt.SizeBDiagCursor, 'lb': Qt.SizeBDiagCursor, 'move': Qt.SizeAllCursor}
            if self.hover in self.indices and len(self.indices) > 1:
                edge = 'move'
            drawing = self.tool and not self.edit_hit(self.hover)
            self.setCursor(Qt.CrossCursor if drawing or self.pick_video else cursors.get(edge, Qt.ArrowCursor))
        self.update()

    def update_marquee(self, pos):
        start, _, base = self.marquee
        self.marquee = (start, pos, base)
        area = QRectF(start, pos).normalized()
        self.select(base | {i for i, p in enumerate(self.panes) if area.intersects(self.tile_rect(p.box))})

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self.marquee:
                self.update_marquee(event.position())
                self.marquee = None
                self.update()
                return
            self.finish_drag(event.position(), event.modifiers())

    def finish_drag(self, pos, modifiers):
        self.enter_board(pos)
        self.outside = self.last_drag_pos = None
        if not self.drag:
            self.from_margin = False
            return
        proposal = self.proposal(pos, modifiers)
        self.drag_axis = None
        self.guides.show_matches([None, None])
        self.from_margin = False
        index = len(proposal) - 1 if self.tool else self.index
        reason = problem(proposal, draft=not self.tool and bool(problem(self.panes)))
        self.drag = self.candidate = None
        self.reason = ''
        if reason:
            if not self.tool and len(self.indices) == 1:
                self.geometryPreviewed.emit(self.panes[self.index].box)
            self.message.emit(reason)
        else:
            self.committed.emit(proposal, index)
        self.update()

    def leaveEvent(self, event):
        self.hover = -1
        if self.style_panes:
            self.candidate = None
        self.update()
