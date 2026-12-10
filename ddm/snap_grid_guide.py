"""Input-transparent drag guides drawn over the native video surfaces."""
from PySide6.QtCore import QByteArray, QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

from . import theme
from .sidebar_navigation import PATHS


DROP_ICONS = {
    'swap': ('交换位置', PATHS['replace']),
    'move': ('移到这里', '<path d="M4 12h15m-5-5 5 5-5 5"/>'),
    'link': ('关联弹幕', '<path d="m9 15 6-6m-7 4-2 2a3.5 3.5 0 0 0 5 5l2-2m-2-12 2-2a3.5 3.5 0 0 1 5 5l-2 2"/>'),
}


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
            self.setAccessibleName(DROP_ICONS[action][0] if action else '')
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
        size, inset = 24, 4
        if target.width() < size + 2 * inset or target.height() < size + 2 * inset:
            return
        badge = QRectF(target.right() - inset - size, target.center().y() - size / 2, size, size)
        background = theme.qcolor(theme.ELEVATED)
        background.setAlpha(245)
        painter.setPen(QPen(theme.qcolor(theme.ACCENT), 1))
        painter.setBrush(background)
        painter.drawRoundedRect(badge, 6, 6)
        color = theme.qcolor(theme.TEXT1)
        path = DROP_ICONS[self.action][1]
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
               f'fill="none" stroke="{color.name()}" stroke-width="1.8" stroke-linecap="round" '
               f'stroke-linejoin="round">{path}</svg>')
        QSvgRenderer(QByteArray(svg.encode())).render(painter, badge.adjusted(4, 4, -4, -4))
