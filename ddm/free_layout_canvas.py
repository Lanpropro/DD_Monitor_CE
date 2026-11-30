"""Paint and manipulate a draft with no native video surfaces."""
from dataclasses import replace

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from . import theme
from .free_layout import SIZE, Pane, bounds, insert_style, members, moved, problem, translated
from .free_layout_rooms import ROOM_MIME, paint_room_identity
from .free_layout_wall import FreePage
from .sidebar_drag import ROOM_MIME as FOLLOW_ROOM_MIME


def paint_tile(p, rect, pane, selected=False, hover=False, room=None, avatar=None, status=''):
    rect = rect.adjusted(2, 2, -2, -2)
    if rect.isEmpty():
        return
    chat = pane.kind == '弹幕'
    accent = QColor('#91d9c5' if chat else '#89c9f1')
    ramp = QLinearGradient(rect.topLeft(), rect.bottomRight())
    ramp.setColorAt(0, QColor('#243e3d' if chat else '#25435a'))
    ramp.setColorAt(1, QColor('#16272a' if chat else '#172632'))
    p.save()
    p.setClipRect(rect)
    p.setPen(QPen(QColor(theme.ACCENT) if selected else accent if hover else ramp.stops()[0][1].lighter(127),
                  2 if selected else 1))
    p.setBrush(ramp)
    p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 7, 7)
    if room and room[1] is not None:
        inset = rect.adjusted(2, 2, -2, -2)
        clip = QPainterPath()
        clip.addRoundedRect(inset, 6, 6)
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
    elif rect.width() >= 66 and rect.height() >= 34:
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


class LayoutCanvas(QWidget):
    committed = Signal(list, int)
    roomDropped = Signal(str, list, int)
    selected = Signal(int)
    groupRequested = Signal(bool)
    escapeRequested = Signal()
    message = Signal(str)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(310, 240)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.panes = []
        self.direction = '横屏'
        self.index = self.hover = -1
        self.indices = set()
        self.marquee = None
        self.style_panes = None
        self.wall_margins = None
        self.fitted = False
        self.locked = False
        self.tool = self.drag = self.candidate = None
        self.creation_ratio = None
        self.copying = False
        self.outside = self.last_drag_pos = None
        self.from_margin = False
        self.snap = True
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

    def frame(self):
        if self.wall_margins is not None:
            area = QRectF(self.rect().marginsRemoved(self.wall_margins))
            return FreePage.board(area, self.direction == '竖屏') if self.fitted else area
        area = QRectF(self.rect()).adjusted(15, 16, -15, -16)
        return FreePage.board(area, self.direction == '竖屏')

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
        self.drag = self.candidate = self.tool = None
        self.marquee = self.style_panes = None
        self.outside = self.last_drag_pos = None
        self.from_margin = self.copying = False
        self.pick_video = False
        self.reason = ''
        self.unsetCursor()
        self.update()

    def select(self, indices, primary=-1):
        self.indices = members(self.panes, indices)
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
        p.fillRect(self.rect(), theme.qcolor(theme.SIDEBAR))
        frame = self.frame()
        p.fillRect(frame, theme.qcolor(theme.BG))
        p.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 1))
        p.drawRect(frame)
        if self.show_grid and not self.locked:
            for axis in range(1, 12):
                x = frame.left() + axis * frame.width() / 12
                p.drawLine(QPointF(x, frame.top()), QPointF(x, frame.bottom()))
            for axis in range(1, 8):
                y = frame.top() + axis * frame.height() / 8
                p.drawLine(QPointF(frame.left(), y), QPointF(frame.right(), y))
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
                       self.room_previews.get(rid), self.room_avatars.get(rid), self.room_status.get(rid, ''))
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
        if self.marquee:
            start, end, _ = self.marquee
            p.setPen(QPen(QColor(theme.ACCENT), 1, Qt.DashLine))
            p.setBrush(QColor(0, 161, 214, 38))
            p.drawRect(QRectF(start, end).normalized())
        if self.drop_preview:
            rect = self.tile_rect(self.drop_preview).adjusted(2, 2, -2, -2)
            p.setPen(QPen(QColor(theme.ACCENT), 2, Qt.DashLine))
            p.setBrush(QColor(0, 161, 214, 45))
            p.drawRoundedRect(rect, 6, 6)
        elif not panes and not self.drag:
            p.setPen(theme.qcolor(theme.TEXT2))
            hint = '拖入关注卡或原墙画面，或选择工具绘制空格' if self.room_info else '选择添加工具，在画布上拖出一个格子'
            p.drawText(frame, Qt.AlignCenter, hint)

    def room_target(self, pos):
        for i, pane in enumerate(self.panes):
            if pane.kind == '画面' and self.tile_rect(pane.box).contains(pos):
                return self.panes, i
        x, y = self.units(pos)
        ratio = (self.drag_aspect or 16/9) / (self.frame().width() / self.frame().height())
        # Bound the longer side in board units, independent of the stream's pixel count.
        w, h = round(320 * min(1, ratio)), round(320 * min(1, 1 / ratio))
        x, y = min(SIZE-w, max(0, x-w//2)), min(SIZE-h, max(0, y-h//2))
        number = max((p.number for p in self.panes if p.kind == '画面'), default=0) + 1
        panes = [*self.panes, Pane('画面', number, (x, y, x+w, y+h))]
        return panes, len(panes)-1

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
            panes, index = self.room_target(event.position())
            self.drop_preview = panes[index].box
            if reason := problem(panes):
                self.message.emit(reason)
                self.drop_preview = None
            else:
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
        panes, index = self.room_target(event.position())
        aspect = self.drag_aspect
        self.drag_room = self.drag_aspect = None
        if reason := problem(panes):
            self.message.emit(reason)
            return
        created = len(panes) > len(self.panes)
        self.roomDropped.emit(rid, panes, index)
        if created:
            self.message.emit(f'已按直播宽高比 {aspect:.2f} 放置' if aspect else '暂无直播尺寸，已按 16:9 放置')
        event.acceptProposedAction()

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
        return (index >= 0 and self.tool and not self.copying and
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

    def offset(self, vals, delta, targets, tolerance):
        if self.snap:
            near = min((target - value - delta for value in vals for target in targets), key=abs)
            if abs(near) <= tolerance:
                return delta + near
        return delta

    def proposal(self, pos, shift=False):
        (ox, oy), edge = self.drag
        x, y = self.units(pos)
        peers = [p for i, p in enumerate(self.panes) if self.tool or i not in self.indices]
        marks = []
        for axis in (0, 1):
            targets = {0, SIZE // 2, SIZE}
            for p in peers:
                a, b = p.box[axis::2]
                targets.update((a, (a + b) // 2, b))
            marks.append(targets)
        fx, fy = (5 * SIZE / self.frame().width(), 5 * SIZE / self.frame().height())
        if self.tool:
            x = self.offset([x], 0, marks[0], fx) + x
            y = self.offset([y], 0, marks[1], fy) + y
            ax = ox + self.offset([ox], 0, marks[0], fx)
            ay = oy + self.offset([oy], 0, marks[1], fy)
            x, y = max(0, min(x, SIZE)), max(0, min(y, SIZE))
            width = self.tool.box[2] - self.tool.box[0]
            height = self.tool.box[3] - self.tool.box[1]
            board = self.frame()
            board_ratio = board.width() / board.height()
            # Convert a visible aspect to the draft's square coordinate system.
            ratio = None if self.copying else self.creation_ratio
            if ratio is not None:
                ratio /= board_ratio
            elif shift:
                ratio = width / height if self.copying else 1 / board_ratio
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
            return [*self.panes, replace(self.tool, box=box)]
        l, t, r, b = bounds([self.panes[i] for i in self.indices])
        if (x, y) == (ox, oy):
            return self.panes
        xs = [l, r, (l + r) // 2] if edge == 'move' else [l if 'l' in edge else r]
        ys = [t, b, (t + b) // 2] if edge == 'move' else [t if 't' in edge else b]
        dx = self.offset(xs, x - ox, marks[0], fx)
        dy = self.offset(ys, y - oy, marks[1], fy)
        if len(self.indices) > 1:
            return translated(self.panes, self.indices, dx, dy)
        return moved(self.panes, self.index, edge, dx, dy, proportional=shift)

    def preview_drag(self, pos, modifiers):
        self.enter_board(pos)
        if self.drag:
            self.last_drag_pos = pos
            self.candidate = self.proposal(pos, bool(modifiers & Qt.ShiftModifier))
            self.reason = problem(self.candidate)
            self.update()

    def event(self, event):
        # The host also registers Esc as a window shortcut for leaving fullscreen.
        if event.type() == QEvent.ShortcutOverride and not self.locked:
            if (event.key() == Qt.Key_Escape or
                    event.key() == Qt.Key_G and event.modifiers() in
                    (Qt.ControlModifier, Qt.ControlModifier | Qt.ShiftModifier)):
                event.accept()
                return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.escapeRequested.emit()
        elif event.key() == Qt.Key_G and event.modifiers() & Qt.ControlModifier and not self.locked:
            self.groupRequested.emit(not bool(event.modifiers() & Qt.ShiftModifier))
        elif event.key() == Qt.Key_Shift and self.last_drag_pos is not None:
            self.preview_drag(self.last_drag_pos, Qt.ShiftModifier)
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key_Shift and self.last_drag_pos is not None:
            self.preview_drag(self.last_drag_pos, Qt.NoModifier)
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
        proposal = self.proposal(pos, bool(modifiers & Qt.ShiftModifier))
        self.from_margin = False
        index = len(proposal) - 1 if self.tool else self.index
        reason = problem(proposal)
        self.drag = self.candidate = None
        self.reason = ''
        if reason:
            self.message.emit(reason)
        else:
            self.committed.emit(proposal, index)
        self.update()

    def leaveEvent(self, event):
        self.hover = -1
        if self.style_panes:
            self.candidate = None
        self.update()
