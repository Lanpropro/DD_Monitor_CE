"""Dock icon feedback without moving buttons or changing their click targets."""
from PySide6.QtCore import QAbstractAnimation, QEvent, QObject, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QBrush, QColor, QEnterEvent, QIcon, QInputDevice, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QStyle, QStyleOptionToolButton, QToolButton
from shiboken6 import isValid

from . import motion_profile, motion, theme


# One-shot icon poses adapted from BewlyCat's favorites, home and edit motion.
# Each pose is (scale_x, scale_y, rotation, vertical_offset); hit targets stay fixed.
REST = (1.0, 1.0, 0.0, 0.0)
SPEED_LINES_MS = 260
PART_MOTION_MS = 340
HOVER_POSES = {
    'follow': [(0, REST), (.3, (1.2, 1.2, 10, 0)), (.62, (.96, .96, -5, 0)), (1, REST)],
    'functions': [(0, REST), (1, (1, 1, 90, 0))],
    'appearance': [(0, REST), (1, (1, 1, 360, 0))],
    'notification': [(0, REST), (.22, (1, 1, -10, 0)), (.48, (1, 1, 8, 0)),
                     (.72, (1, 1, -4, 0)), (1, REST)],
    'pip': [(0, REST), (.4, (1.22, 1.22, 0, 0)), (.7, (.96, .96, 0, 0)), (1, REST)],
    'hop': [(0, REST), (.18, (1.06, .92, 0, 1.5)), (.48, (.96, 1.04, 0, -5)),
            (.68, (1.05, .95, 0, 1.5)), (.84, (.99, 1.01, 0, -1.5)), (1, REST)],
}
HOVER_POSES['settings'] = HOVER_POSES['notification']


def active(button):
    selected = button.property('dockActive')
    return button.isChecked() if selected is None else bool(selected)


def hovered(widget):
    value = widget.property('dockHovered')
    return value if value is not None and widget.property('dockRail') else widget.underMouse()


def icon_color(button):
    in_rail = button.property('dockRail')
    if in_rail and active(button):
        color = theme.qcolor('#ffffff' if theme.is_light() else theme.BG)
    else:
        highlighted = hovered(button) or (button.property('accentWhenChecked') and active(button))
        accent = theme.LIGHT_INDICATOR_PINK if in_rail and theme.is_light() else theme.ACCENT
        color = theme.qcolor(accent if highlighted else theme.TEXT2)
    if not button.isEnabled():
        color.setAlpha(90)
    return color


class DockFeedback(QObject):
    def __init__(self, button):
        super().__init__(button)
        self.button = button
        self.preserve_icon = False
        self.scale = 1.0
        self.keyboard = False
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(160)
        self.animation.setEasingCurve(motion.THEME_WAVE_EASING)
        self.animation.valueChanged.connect(self._set_scale)
        self.pose = REST
        self._poses = [(0, REST), (1, REST)]
        self.has_speed_lines = button.property('dockMotion') == 'slide-in-left'
        self.has_part_motion = bool(button.property('dockGlyphMotion'))
        self.streak_progress = 1.0
        self.part_progress = 1.0
        self.hover_animation = QVariantAnimation(self)
        self.hover_animation.setStartValue(0.0)
        self.hover_animation.setEndValue(1.0)
        if self.has_speed_lines or self.has_part_motion:
            self.hover_animation.setDuration(SPEED_LINES_MS if self.has_speed_lines else PART_MOTION_MS)
            self.hover_animation.valueChanged.connect(self._one_shot_frame)
        else:
            self.hover_animation.valueChanged.connect(self._hover_frame)
            self.hover_animation.finished.connect(self._finish_hover)
        button.installEventFilter(self)

    def _hover_frame(self, progress):
        for (start, first), (end, last) in zip(self._poses, self._poses[1:]):
            if progress <= end:
                fraction = motion.THEME_WAVE_EASING.valueForProgress((progress-start)/(end-start))
                self.pose = tuple(a+(b-a)*fraction for a, b in zip(first, last))
                self.button.update()
                return

    def _finish_hover(self):
        # Full/quarter turns end at an equivalent orientation of their glyph.
        self.pose = REST
        self.button.update()

    def _motion_enabled(self):
        return (not self.keyboard and motion.enabled()
                and (self.button.property('dockRail') or self.button.property('portraitDockMotion')))

    def hover(self, *, entering=False, animate=True):
        allowed = animate and self._motion_enabled()
        if self.has_speed_lines or self.has_part_motion:
            if not allowed or not self.button.isEnabled():
                self.hover_animation.stop()
                self._one_shot_frame(1.0)
            elif entering and self.hover_animation.state() != QAbstractAnimation.Running:
                self._one_shot_frame(0.0)
                self.hover_animation.start()
            return
        self.hover_animation.stop()
        if not allowed:
            self._finish_hover()
            return
        kind = self.button.property('dockMotion') or getattr(self.button, 'kind', 'hop')
        frames = HOVER_POSES.get(kind, HOVER_POSES['hop']) if entering else [(0, REST), (1, REST)]
        self._poses = [(0, self.pose), *frames[1:]]
        if self.pose == REST and not entering:
            return
        duration = motion_profile.value('follow') if kind == 'follow' else 280
        self.hover_animation.setDuration(duration if entering else motion.CONTROL_FEEDBACK_MS)
        self.hover_animation.start()

    def _one_shot_frame(self, value):
        if self.has_speed_lines:
            self.streak_progress = float(value)
        else:
            self.part_progress = float(value)
        self.button.update()

    def _paint_speed_lines(self, painter):
        if not self.has_speed_lines or self.streak_progress >= 1.0:
            return
        bounds = QRectF(self.button.rect())
        painter.save()
        painter.setClipRect(bounds.adjusted(3, 2, -3, -2))
        head = (bounds.width() + 24) * self.streak_progress - 5
        center = bounds.center().y()
        # (height offset, lead offset, length, thickness, head color)
        for y, lead, length, thickness, tip in (
                (-10, -1, 8, 1.0, '#ff344d'),
                (-6, 4, 11, 1.0, '#ff344d'),
                (0, 0, 18, 1.5, '#ffb9c0'),
                (6, -5, 9, 1.0, '#ff344d'),
                (10, 2, 10, 1.0, '#ff344d')):
            start, end = head + lead - length, head + lead
            trail = QLinearGradient(start, 0, end, 0)
            trail.setColorAt(0, QColor(255, 52, 77, 0))
            trail.setColorAt(.75, QColor('#e1223c'))
            trail.setColorAt(1, QColor(tip))
            painter.fillRect(QRectF(start, center + y - thickness / 2, length, thickness), QBrush(trail))
        painter.restore()

    def transform(self, painter):
        sx, sy, rotation, offset = self.pose
        painter.translate(0, offset)
        painter.rotate(rotation)
        painter.scale(self.scale*sx, self.scale*sy)

    def _set_scale(self, value):
        self.scale = float(value)
        self.button.update()

    def transition(self, target, *, animate=True):
        target = float(target)
        if self.has_speed_lines or self.has_part_motion:
            target = min(1.0, target)
        self.animation.stop()
        if not self._motion_enabled():
            target, animate = 1.0, False
        if animate and self.button.isVisible() and self.scale != target:
            self.animation.setStartValue(self.scale)
            self.animation.setEndValue(target)
            self.animation.start()
        else:
            self._set_scale(target)

    def pulse(self):
        if not self.keyboard and motion.enabled():
            self._set_scale(.9)
            self.transition(1.1 if self.button.underMouse() else 1.0)

    def _keyboard_focus(self, enabled):
        self.keyboard = enabled
        if self.button.property('keyboardFocus') != enabled:
            self.button.setProperty('keyboardFocus', enabled)
        self.button.update()

    def eventFilter(self, watched, event):
        if not isValid(self.button):
            return False
        kind = event.type()
        if kind == QEvent.FocusIn:
            self._keyboard_focus(event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason))
            if self.keyboard:
                self.transition(1.0, animate=False)
                self.hover(animate=False)
        elif kind == QEvent.FocusOut:
            self._keyboard_focus(False)
        elif kind == QEvent.MouseButtonPress:
            self._keyboard_focus(False)
            self.transition(.9, animate=False)
            if self.has_part_motion:
                self.hover(animate=False)
            elif not self.has_speed_lines:
                self.hover()
        elif kind == QEvent.MouseButtonRelease:
            self.transition(1.1 if watched.underMouse() else 1.0)
        elif kind == QEvent.Enter:
            if self.has_speed_lines or self.has_part_motion:
                self.hover(entering=isinstance(event, QEnterEvent) and event.pointingDevice().type()
                           in (QInputDevice.DeviceType.Mouse, QInputDevice.DeviceType.TouchPad))
            else:
                self.transition(1.1)
                self.hover(entering=True)
        elif kind == QEvent.Leave:
            self.transition(1.0)
            self.hover()
        elif kind == QEvent.KeyPress:
            self._keyboard_focus(True)
            self.transition(1.0, animate=False)
            self.hover(animate=False)
        elif kind == QEvent.Hide:
            if watched.property('dockHovered') is not None:
                watched.setProperty('dockHovered', None)
            self.transition(1.0, animate=False)
            self.hover(animate=False)
        elif kind == QEvent.Paint and isinstance(watched, QToolButton) and watched.property('dockRail'):
            option = QStyleOptionToolButton()
            watched.initStyleOption(option)
            option.icon = QIcon()
            option.text = ''
            option.state &= ~QStyle.State_HasFocus
            painter = QPainter(watched)
            watched.style().drawComplexControl(QStyle.CC_ToolButton, option, painter, watched)
            self._paint_speed_lines(painter)
            size = watched.iconSize()
            pixmap = watched.icon().pixmap(size, watched.devicePixelRatioF(),
                                          QIcon.Normal if watched.isEnabled() else QIcon.Disabled,
                                          QIcon.On if watched.isChecked() else QIcon.Off)
            if not self.preserve_icon:
                tinted = QPixmap(pixmap.size())
                tinted.setDevicePixelRatio(pixmap.devicePixelRatioF())
                tinted.fill(Qt.transparent)
                tint = QPainter(tinted)
                tint.drawPixmap(0, 0, pixmap)
                tint.setCompositionMode(QPainter.CompositionMode_SourceIn)
                color = (theme.qcolor(theme.TEXT2) if self.has_speed_lines and watched.isEnabled()
                         and not active(watched) else icon_color(watched))
                tint.fillRect(tinted.rect(), color)
                tint.end()
                pixmap = tinted
            width, height = size.width(), size.height()
            painter.save()
            painter.translate(watched.width()/2, watched.height()/2)
            self.transform(painter)
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawPixmap(QRectF(-width/2, -height/2, width, height),
                               pixmap, QRectF(pixmap.rect()))
            painter.restore()
            if watched.property('workspaceRunning'):
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setPen(QPen(theme.qcolor(theme.SIDEBAR), 1.5))
                painter.setBrush(theme.qcolor(theme.SUCCESS))
                painter.drawEllipse(QRectF(watched.width() - 10, 3, 7, 7))
            painter.end()
            return True
        return False


def attach(button):
    if not hasattr(button, '_dock_feedback'):
        button._dock_feedback = DockFeedback(button)
    return button._dock_feedback
