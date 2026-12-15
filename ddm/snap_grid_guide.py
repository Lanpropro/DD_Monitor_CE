"""Input-transparent drag guides drawn over the native video surfaces."""
from PySide6.QtCore import QByteArray, QElapsedTimer, QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

from . import motion, theme
from .sidebar_navigation import PATHS


_REPLACE_ICON = '<path d="M12 2v20M2 12h20M9 5l3-3 3 3M9 19l3 3 3-3M5 9l-3 3 3 3M19 9l3 3-3 3"/>'
DROP_ICONS = {
    'replace': ('替换直播间', _REPLACE_ICON),
    'swap': ('交换位置', PATHS['replace']),
    'move': ('移到这里', '<path d="M4 12h15m-5-5 5 5-5 5"/>'),
    'inside': ('内部交换', ''),
    'outside': ('外部换位', ''),
    'blocked': ('空间不足', ''),
    'link': ('关联弹幕', '<path d="m9 15 6-6m-7 4-2 2a3.5 3.5 0 0 0 5 5l2-2m-2-12 2-2a3.5 3.5 0 0 1 5 5l-2 2"/>'),
}


class SnapGridGuide(QWidget):
    _CAPSULE_HEIGHT = 24
    _CAPSULE_INSET = 7

    def __init__(self, wall):
        super().__init__(wall.window(), Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.wall = wall
        self.units = ()
        self.source = None
        self.target = None
        self.secondary = ()
        self.action = ''
        self._action_offset = self._action_speed = 0.
        self._action_clock = QElapsedTimer()
        self._action_timer = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self._action_timer.timeout.connect(self._step_action)

    def present(self, units, target, *, source=None, action='', secondary=()):
        bounds = QRect(self.wall.mapToGlobal(QPoint()), self.wall.size())
        if self.geometry() != bounds:
            self.setGeometry(bounds)
        action = action if target is not None else ''
        visible = self.isVisible()
        new_badge = not visible or target != self.target or not self.action
        if (units, source, target, action, secondary) != (self.units, self.source, self.target, self.action, self.secondary):
            self.units, self.source, self.target, self.action, self.secondary = units, source, target, action, secondary
            self.setAccessibleName(DROP_ICONS[action][0] if action else '')
            self.update()
        if not action:
            self._stop_action()
        elif new_badge:
            self._stop_action()
            if motion.enabled():
                self._action_offset = -(self._CAPSULE_HEIGHT + self._CAPSULE_INSET)
                self._action_clock.start()
                self._action_timer.start()
        if not visible:
            self.show()

    def _stop_action(self):
        self._action_timer.stop()
        self._action_offset = self._action_speed = 0.

    def _step_action(self):
        elapsed = self._action_clock.restart() / 1000
        self._action_offset, self._action_speed = motion.spring_step(
            self._action_offset, self._action_speed, 0., elapsed,
            response=.28, damping_ratio=.8)
        if (not motion.enabled() or
                (abs(self._action_offset) < .1 and abs(self._action_speed) < 3.)):
            self._stop_action()
        self.update(self.target)

    def hideEvent(self, event):
        self._stop_action()
        super().hideEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            shadow = QColor(0, 0, 0, 150)
            accent = theme.qcolor(theme.LIGHT_INDICATOR_PINK if theme.is_light() else theme.ACCENT)
            for color, width in ((shadow, 3), (QColor(238, 245, 255, 220), 1)):
                pen = QPen(color, width)
                pen.setDashPattern([6 / width, 4 / width])
                painter.setPen(pen)
                for rect in self.units:
                    painter.drawRect(QRectF(rect).adjusted(2, 2, -2, -2))

            if self.source is not None and self.source not in self.secondary:
                source = QRectF(self.source).adjusted(3, 3, -3, -3)
                for color, width in ((shadow, 4), (accent, 2)):
                    pen = QPen(color, width)
                    pen.setDashPattern([8 / width, 5 / width])
                    painter.setPen(pen)
                    painter.drawRoundedRect(source, 7, 7)

            if self.target is not None:
                for rect in self.secondary:
                    pen = QPen(accent, 2, Qt.DashLine)
                    painter.setPen(pen)
                    painter.setBrush(Qt.NoBrush)
                    painter.drawRoundedRect(QRectF(rect).adjusted(4, 4, -4, -4), 7, 7)
                if self.action == 'blocked':
                    accent = QColor('#ed7979')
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
                    self._paint_action(painter, target, accent)

    def _paint_action(self, painter, target, accent):
        height, inset = self._CAPSULE_HEIGHT, self._CAPSULE_INSET
        label, path = DROP_ICONS[self.action]
        text_badge = self.action in ('inside', 'outside', 'blocked')
        desired_width = painter.fontMetrics().horizontalAdvance(label) + 16 if text_badge else 44.
        width = min(desired_width, target.width() - 8)
        if width < height or target.height() < height + inset + 2:
            return
        badge = QRectF(target.center().x() - width / 2,
                       target.top() + inset + self._action_offset, width, height)
        painter.save()
        painter.setClipRect(target.adjusted(1, 1, -1, -1))
        background = theme.qcolor(theme.ELEVATED)
        background.setAlpha(245)
        painter.setPen(QPen(accent, 1))
        painter.setBrush(background)
        painter.drawRoundedRect(badge, height / 2, height / 2)
        color = theme.qcolor(theme.TEXT1)
        if text_badge:
            painter.setPen(color)
            painter.drawText(badge, Qt.AlignCenter, label)
            painter.restore()
            return
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
               f'fill="none" stroke="{color.name()}" stroke-width="1.8" stroke-linecap="round" '
               f'stroke-linejoin="round">{path}</svg>')
        icon_size = 16
        icon = QRectF(badge.center().x() - icon_size / 2, badge.center().y() - icon_size / 2,
                      icon_size, icon_size)
        QSvgRenderer(QByteArray(svg.encode())).render(painter, icon)
        painter.restore()
