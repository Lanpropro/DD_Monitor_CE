"""Shared painting for text actions. Keep the owning QPushButton and its layout."""
from math import ceil

from PySide6.QtCore import QEvent, QObject, QRect, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import qGray, QColor, QFont, QFontMetrics, QFontMetricsF, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QDialogButtonBox, QPushButton

from .. import motion, theme
from ..settings_material_paint import draw_control_text, glass_active


_ROLES = {
    'PrimaryButton': 'primary', 'IconSave': 'primary', 'SCPurchaseSubmit': 'primary',
    'IconButton': 'text', 'IconCancel': 'text', 'AccountPopupButton': 'text',
    'PresetManageButton': 'text', 'SettingsTextButton': 'plain', 'IconReset': 'plain',
    'SettingsRelatedAction': 'plain', 'ShortcutAction': 'plain', 'PluginDetailsButton': 'disclosure',
    'AccountLogoutButton': 'plain', 'DangerButton': 'danger',
}


def install_text_action(button):
    role = button.property('textActionKind') or _ROLES.get(button.objectName())
    box = button.parentWidget()
    if isinstance(box, QDialogButtonBox):
        if box.buttonRole(button) == QDialogButtonBox.DestructiveRole:
            role = 'danger'
        elif not role:
            role = 'text'
    if not role or button.property('tileButton') or button.property('followFolderSelect'):
        return
    if button.cursor().shape() == Qt.SizeAllCursor:
        return
    if button.property('customControlSurface') and role != 'disclosure':
        return
    # Some icon-only tools also use IconButton for their QSS.
    if not any(c.isalnum() for c in button.text()) or '\n' in button.text():
        return
    if button.findChild(_Feedback, options=Qt.FindDirectChildrenOnly) is None:
        button.setProperty('customControlSurface', True)
        button.installEventFilter(_Feedback(button, role))


class _Feedback(QObject):
    def __init__(self, button, role):
        super().__init__(button)
        self.role = role
        self.hover = self.press = None
        button.pressed.connect(self._press)
        button.released.connect(self._release)

    def _animate(self, name, active, curve):
        button = self.parent()
        animation = getattr(self, name)
        if animation is None:
            if not active:
                return
            animation = QVariantAnimation(self)
            animation.setEasingCurve(curve)
            animation.setStartValue(0.)
            animation.setEndValue(1.)
            animation.valueChanged.connect(button.update)
            setattr(self, name, animation)
        animation.stop()
        animation.setStartValue(animation.currentValue())
        animation.setEndValue(float(active))
        duration = 120 if self.role in ('plain', 'navigation') else 300
        animation.setDuration(duration if motion.enabled() else 0)
        animation.start()
        # Respond on the input frame even before Qt's first animation tick.
        if active and animation.duration():
            animation.setCurrentTime(16)

    def _press(self):
        self._animate('press', True, motion.SWITCH_TRANSITION_EASING)

    def _release(self):
        self._animate('press', False, motion.SWITCH_TRANSITION_EASING)

    def eventFilter(self, button, event):
        kind = event.type()
        if kind in (QEvent.Enter, QEvent.Leave):
            self._animate('hover', kind == QEvent.Enter and button.isEnabled(), motion.THEME_WAVE_EASING)
        elif kind in (QEvent.Hide, QEvent.EnabledChange):
            for animation in (self.hover, self.press):
                if animation:
                    animation.stop()
                    animation.setStartValue(0.)
                    animation.setEndValue(0.)
        elif kind == QEvent.StyleChange and button.property('skinPart'):
            # An explicit skin owns the whole surface, including its corner treatment.
            from ..skin_parts import values_for
            button.setProperty('customControlSurface', not values_for(button.property('skinPart')))
        elif kind == QEvent.Paint:
            if not button.property('customControlSurface') or button.property('cacheRefreshing') or not button.text():
                return False
            hover = self.hover.currentValue() if self.hover and button.isEnabled() else 0.
            press = self.press.currentValue() if self.press and button.isEnabled() else 0.
            role = button.property('textActionKind') or self.role
            if button.property('deleteConfirm'):
                role = 'danger'
            elif button.property('noticePrimary'):
                role = 'primary'
            _paint(button, role, hover, press)
            return True
        return False


def _paint(button, role, hover, press):
    plain = role in ('plain', 'navigation')
    light = theme.is_light()
    ready = button.property('updateReady')
    enabled = button.isEnabled()
    glass = enabled and role in ('text', 'navigation', 'plain') and glass_active(button)
    background = QColor(Qt.transparent)
    if ready:
        ink = theme.TEXT1
        background = theme.qcolor(theme.SUCCESS)
        background.setAlphaF(.18 + .1 * hover)
    elif not enabled:
        ink = '#5e6a7d' if light else '#a7adb8'
        if role in ('primary', 'danger'):
            background = theme.qcolor(theme.CONTENT_HOVER)
    elif role in ('primary', 'danger'):
        ink = '#ffffff'
        background = theme.qcolor(theme.ERROR if role == 'danger' else theme.ACCENT)
        # Very pale custom accents can otherwise hide the white label.
        brightness = qGray(background.rgb())
        if brightness > 155:
            background = background.darker(round(100 * brightness / 155))
        background.setAlphaF(1 - .2 * hover)
    elif button.isChecked():
        ink = theme.ACCENT
        background = theme.qcolor(theme.ACCENT)
        background.setAlphaF(.14 + .10 * hover)
    elif plain:
        normal = theme.TEXT1 if glass else '#666d76' if light else '#9499a2'
        ink = theme.mix(normal, theme.ACCENT, hover)
    else:
        ink = '#ffffff' if button.property('overVideo') else theme.TEXT1 if glass else '#354055' if light else '#c9ccd0'
        background = QColor('#838391')
        background.setAlphaF((.30 if light else .20) * hover)

    rect = QRectF(button.rect())
    with QPainter(button) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        scale = 1 - (.02 if plain else .05) * press
        painter.translate(rect.center())
        painter.scale(scale, scale)
        painter.translate(-rect.center())
        if background.alpha():
            painter.setPen(Qt.NoPen)
            painter.setBrush(background)
            painter.drawRoundedRect(rect, 8, 8)
        if button.hasFocus() and button.testAttribute(Qt.WA_KeyboardFocusChange):
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(theme.qcolor(ink if role in ('primary', 'danger') else theme.ACCENT), 2))
            if plain:
                painter.drawLine(0, button.height() - 1, button.width(), button.height() - 1)
            else:
                painter.drawRoundedRect(rect.adjusted(2, 2, -2, -2), 6, 6)
        font = QFont(button.font())
        font.setWeight(QFont.Normal if plain else QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(theme.qcolor(ink))
        metrics = QFontMetrics(font)
        if button.menu() or role in ('navigation', 'disclosure'):
            x, y = rect.right() - 13, rect.center().y()
            arrow = QPainterPath()
            if role == 'navigation':
                arrow.moveTo(x - 2, y - 4)
                arrow.lineTo(x + 2, y)
                arrow.lineTo(x - 2, y + 4)
            else:
                dy = -2 if button.isChecked() else 2
                arrow.moveTo(x - 4, y - dy)
                arrow.lineTo(x, y + dy)
                arrow.lineTo(x + 4, y - dy)
            painter.setPen(QPen(theme.qcolor(ink), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(arrow)
            rect.adjust(3, 0, -23, 0)
        icon = button.icon()
        size = button.iconSize().width() if not icon.isNull() else 0
        spacing = size + 5 if size else 0
        text = metrics.elidedText(button.text(), Qt.ElideRight, max(0, int(rect.width()) - spacing))
        if size:
            left = int(rect.left() + (rect.width() - metrics.horizontalAdvance(text) - spacing) / 2)
            icon.paint(painter, QRect(left, (button.height() - size) // 2, size, size),
                       Qt.AlignCenter, QIcon.Normal if enabled else QIcon.Disabled)
            rect.adjust(spacing, 0, 0, 0)
        draw_control_text(painter, rect, Qt.AlignCenter | Qt.TextHideMnemonic, text, glass)


class TextButton(QPushButton):
    """Content-sized actions for compact rows with dynamic labels."""
    def __init__(self, text, *, kind):
        super().__init__(text)
        self.plain = kind == 'plain'
        self.setProperty('textActionKind', kind)
        self.setAutoDefault(False)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        font = self.font()
        font.setPixelSize(13)
        font.setWeight(QFont.Normal if self.plain else QFont.DemiBold)
        self.setFont(font)
        self.setText(text)

    @property
    def primary(self):
        return self.property('textActionKind') == 'primary'

    @primary.setter
    def primary(self, value):
        self.setProperty('textActionKind', 'primary' if value else 'text')
        self.update()

    def setText(self, text):
        super().setText(text)
        width = ceil(QFontMetricsF(self.font()).horizontalAdvance(text))
        self.setFixedSize(width if self.plain else width + 24, 24 if self.plain else 34)
