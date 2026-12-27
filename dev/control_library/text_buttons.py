"""BewlyCat refresh and comment button studies. Clicks stay inside the control library."""
from PySide6.QtCore import QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ddm import motion, theme


class TextButton(QPushButton):
    def __init__(self, text, *, kind):
        super().__init__(text)
        self.primary = kind == 'primary'
        self.plain = kind == 'plain'
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFocusPolicy(Qt.StrongFocus)
        self.ink = QFont(self.font())
        self.ink.setPixelSize(13)
        self.ink.setWeight(QFont.Normal if self.plain else QFont.DemiBold)
        self.setFont(self.ink)
        width = self.fontMetrics().horizontalAdvance(text)
        self.setFixedSize(width if self.plain else width + 24, 24 if self.plain else 34)
        self.hover = self._transition(motion.THEME_WAVE_EASING)
        self.press = self._transition(motion.SWITCH_TRANSITION_EASING)
        self.pressed.connect(lambda: self._play(self.press, True))
        self.released.connect(lambda: self._play(self.press, False))

    def _transition(self, curve):
        animation = QVariantAnimation(self)
        animation.setEasingCurve(curve)
        animation.setStartValue(0.)
        animation.setEndValue(1.)
        animation.valueChanged.connect(lambda _: self.update())
        return animation

    def _play(self, animation, active):
        animation.stop()
        animation.setStartValue(animation.currentValue())
        animation.setEndValue(float(active))
        duration = 120 if self.plain else 300
        animation.setDuration(duration if motion.enabled() else 0)
        animation.start()

    def enterEvent(self, event):
        self._play(self.hover, True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._play(self.hover, False)
        super().leaveEvent(event)

    def paintEvent(self, event):
        light = theme.is_light()
        hover = self.hover.currentValue() if self.isEnabled() else 0
        rect = QRectF(self.rect())
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            if not self.isEnabled():
                painter.setOpacity(.6)
            scale = 1 - (.02 if self.plain else .05) * self.press.currentValue()
            painter.translate(rect.center())
            painter.scale(scale, scale)
            painter.translate(-rect.center())
            if self.plain:
                idle, active = ('#666d76', '#007ba8') if light else ('#7e838b', '#00aeec')
                ink = theme.mix(idle, active, hover)
            else:
                ink = '#ffffff' if self.primary else '#354055' if light else '#c9ccd0'
                background = QColor('#007da7' if light else '#009fd1') if self.primary else QColor('#838391')
                background.setAlphaF(1 - .2 * hover if self.primary else (.30 if light else .20) * hover)
                painter.setPen(Qt.NoPen)
                painter.setBrush(background)
                painter.drawRoundedRect(rect, 8, 8)
            if self.hasFocus() and self.testAttribute(Qt.WA_KeyboardFocusChange):
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor('#ffffff' if self.primary else theme.ACCENT), 2))
                if self.plain:
                    painter.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
                else:
                    painter.drawRoundedRect(rect.adjusted(2, 2, -2, -2), 6, 6)
            painter.setPen(QColor(ink))
            painter.setFont(self.ink)
            painter.drawText(rect, Qt.AlignCenter, self.text())


class TextButtons(QWidget):
    def __init__(self, *, plain=False):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        panel = QFrame()
        panel.setObjectName('TextActions')
        surface = '#ffffff' if theme.is_light() else '#18191c' if plain else '#222529'
        panel.setStyleSheet(f'#TextActions {{background: {surface}; border-radius: 12px;}}')
        row = QHBoxLayout(panel)
        row.setContentsMargins(12, 12, 12, 12)
        row.setSpacing(24 if plain else 8)
        row.setAlignment(Qt.AlignCenter)
        layout.addWidget(panel)
        self.feedback = QLabel()
        self.feedback.setObjectName('SettingsHint')
        self.feedback.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.feedback)
        labels = ('点击查看', '加载全部') if plain else ('稍后', '刷新全部页面', '立即刷新')
        for label in labels:
            kind = 'plain' if plain else 'primary' if label == '立即刷新' else 'text'
            button = TextButton(label, kind=kind)
            row.addWidget(button)
            button.clicked.connect(lambda checked, b=button: self.preview(b))

    def preview(self, button):
        self.feedback.setText('已点击「' + button.text() + '」')
        if button.plain:
            return
        button.setEnabled(False)
        QTimer.singleShot(800, button, lambda: button.setEnabled(True))
