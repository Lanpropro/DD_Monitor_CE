"""在导览遮罩上操作画面墙已有的分隔线，尺寸与比例由画面墙管理。"""
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget


def shared_side(panes, cell, edge):
    """The classic wall exposes outer borders too. Only teach dragging a common edge."""
    pane = panes[cell]
    if pane.overlay or pane.locked:
        return False
    side = ('left', 'top', 'right', 'bottom').index(edge)
    axis = 1 - side % 2
    start, end = pane.box[axis::2]
    return any(not other.overlay and not other.locked
               and other.box[(side + 2) % 4] == pane.box[side]
               and max(start, other.box[axis]) < min(end, other.box[axis + 2])
               for other in panes)


class GuideDivider(QWidget):
    def __init__(self, guide):
        super().__init__(guide.stage)
        self.guide = guide
        self.wall = guide.host.wall
        self.drag = None
        self.setAccessibleName('拖动画面分隔线')
        self.wall._border_drag_timer.timeout.connect(self.preview)
        self.hide()

    def sync(self):
        wall = self.wall
        if self.drag is not None:
            if self.drag is wall._border_drag:
                return self.guide.stage.r['divide']
            self.drag = None
            self.guide.card.show()
            self.update()
        # 格间空隙本身不接受拖动，必须找到负责这条边的原生边框。
        for border in wall._pane_borders.values():
            if not border.isVisible():
                continue
            for edge, key in border.targets.items():
                line = wall._divider_rects.get(key)
                if line is None or (wall.free_page and not shared_side(wall.free_page.panes, key[0], edge)):
                    continue
                self.border, self.edge, self.key = border, edge, key
                self.vertical = edge in ('left', 'right')
                self.setCursor(Qt.SizeHorCursor if self.vertical else Qt.SizeVerCursor)
                self.setGeometry(self.band(line))
                self.show()
                return self.geometry()
        self.hide()
        return QRect()

    def band(self, line):
        origin = self.guide.stage.mapFromGlobal(self.wall.mapToGlobal(QPoint()))
        rect = QRect(line)
        if self.vertical:
            rect.setWidth(48)
        else:
            rect.setHeight(48)
        rect.moveCenter(line.center())
        return rect.translated(origin)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.translate(self.rect().center())
            if not self.vertical:
                p.rotate(90)
            length = self.height() if self.vertical else self.width()
            for color, width in (('#12374d', 7), ('#5adeff', 4)):
                p.setPen(QPen(QColor(color), width))
                p.drawLine(0, -length // 2, 0, length // 2)
            p.setBrush(QColor('#007fae' if not self.drag else '#005a80'))
            p.setPen(QPen(QColor('#99eeff'), 2))
            p.drawRoundedRect(QRect(-22, -16, 44, 32), 12, 12)
            p.setPen(QPen(Qt.white, 2.5, Qt.SolidLine, Qt.RoundCap))
            for direction in (-1, 1):
                for dy in (-6, 6):
                    p.drawLine(13 * direction, 0, 7 * direction, dy)

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        # 边框调整只计算位移。窗口坐标在不同缩放比例的屏幕之间保持连续。
        self.wall._begin_border_drag(self.border, {self.edge: self.key}, event.scenePosition().toPoint())
        self.drag = self.wall._border_drag
        if self.drag:
            self.setFocus(Qt.MouseFocusReason)
            self.guide.finish_motion()
            self.guide.card.hide()
            self.update()

    def mouseMoveEvent(self, event):
        if self.drag and self.drag is self.wall._border_drag:
            self.wall._move_border_drag(event.scenePosition().toPoint())

    def preview(self):
        if self.drag and self.drag is self.wall._border_drag:
            line = self.wall._border_preview.guides.get(self.key) or self.wall._divider_rects.get(self.key)
            if line:
                self.setGeometry(self.band(line))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.drag:
            if self.drag is self.wall._border_drag:
                self.wall._finish_border_drag(self.border, event.scenePosition().toPoint())
            self.restore()

    def cancel(self):
        if self.drag:
            if self.drag is self.wall._border_drag:
                self.wall._cancel_border_drag()
            self.restore()

    def restore(self):
        self.drag = None
        self.guide.refresh_targets()
        # 拖动后旧气泡位置可能正好压在新分隔线上。
        self.guide.finish_motion()
        self.guide.card.show()
        self.update()
