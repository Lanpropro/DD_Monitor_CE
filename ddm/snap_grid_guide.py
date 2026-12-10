"""Input-transparent drag guides drawn over the native video surfaces."""
from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from . import theme


class SnapGridGuide(QWidget):
    def __init__(self, wall):
        super().__init__(wall.window(), Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.wall = wall
        self.units = ()
        self.source = None
        self.target = None
        self.action = ''

    def present(self, units, target, *, source=None, action=''):
        bounds = QRect(self.wall.mapToGlobal(QPoint()), self.wall.size())
        if self.geometry() != bounds:
            self.setGeometry(bounds)
        action = action if target is not None else ''
        if (units, source, target, action) != (self.units, self.source, self.target, self.action):
            self.units, self.source, self.target, self.action = units, source, target, action
            self.update()
        if not self.isVisible():
            self.show()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            shadow = QColor(0, 0, 0, 150)
            accent = theme.qcolor(theme.ACCENT)
            for color, width in ((shadow, 3), (QColor(238, 245, 255, 220), 1)):
                pen = QPen(color, width)
                pen.setDashPattern([6 / width, 4 / width])
                painter.setPen(pen)
                for rect in self.units:
                    painter.drawRect(QRectF(rect).adjusted(2, 2, -2, -2))

            if self.source is not None:
                source = QRectF(self.source).adjusted(3, 3, -3, -3)
                for color, width in ((shadow, 4), (accent, 2)):
                    pen = QPen(color, width)
                    pen.setDashPattern([8 / width, 5 / width])
                    painter.setPen(pen)
                    painter.drawRoundedRect(source, 7, 7)

            if self.target is not None:
                target = QRectF(self.target).adjusted(1, 1, -1, -1)
                fill = QColor(accent)
                fill.setAlpha(20 if self.source is not None else 56)
                if self.source is not None:
                    painter.setPen(QPen(shadow, 4))
                    painter.setBrush(Qt.NoBrush)
                    painter.drawRoundedRect(target, 8, 8)
                painter.setPen(QPen(accent, 2))
                painter.setBrush(fill)
                painter.drawRoundedRect(target, 8, 8)
                if self.action:
                    self._paint_action(painter, target)

    def _paint_action(self, painter, target):
        metrics = painter.fontMetrics()
        margin, padding = 7, 8
        height = metrics.height() + padding
        available = int(target.width()) - 2 * (margin + padding)
        if available < metrics.horizontalAdvance('…') or target.height() < height + 2 * margin:
            return
        text = metrics.elidedText(self.action, Qt.ElideRight, available)
        width = metrics.horizontalAdvance(text) + 2 * padding
        badge = QRectF(target.right() - margin - width, target.top() + margin, width, height)
        background = theme.qcolor(theme.ELEVATED)
        background.setAlpha(245)
        painter.setPen(Qt.NoPen)
        painter.setBrush(background)
        painter.drawRoundedRect(badge, height / 2, height / 2)
        painter.setPen(theme.qcolor(theme.TEXT1))
        painter.drawText(badge, Qt.AlignCenter, text)
