"""Determinate progress and an indeterminate page placeholder."""
from math import cos, tau

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QTimeLine
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QLabel, QProgressBar, QVBoxLayout, QWidget
from .. import motion, theme
from ..corner_geometry import continuous_path


class _LoadingRing(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(36, 36)
        self.timeline = QTimeLine(1200, self)
        self.timeline.setEasingCurve(QEasingCurve.Linear)
        self.timeline.setUpdateInterval(20)
        self.timeline.setLoopCount(0)
        self.timeline.valueChanged.connect(lambda _: self.update())

    def showEvent(self, event):
        super().showEvent(event)
        if motion.enabled():
            self.timeline.start()

    def hideEvent(self, event):
        self.timeline.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        phase = self.timeline.currentValue()
        sweep = 155 + 90 * cos(tau * phase)
        start = 90 - 360 * phase + sweep / 2
        rect = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(theme.qcolor(theme.BORDER), 3))
            painter.drawEllipse(rect)
            painter.setPen(QPen(theme.qcolor(theme.ACCENT), 3, Qt.SolidLine, Qt.RoundCap))
            painter.drawArc(rect, round(start * 16), -round(sweep * 16))


class LoadingPlaceholder(QWidget):
    """Use as the current page while the next page has no content to display."""
    def __init__(self, text='正在加载…', parent=None):
        super().__init__(parent)
        self.ring = _LoadingRing(self)
        self.label = QLabel(self)
        self.label.setTextFormat(Qt.PlainText)
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setWordWrap(True)
        self.setText(text)
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 12, 12, 12)
        box.setSpacing(10)
        box.addStretch()
        box.addWidget(self.ring, 0, Qt.AlignHCenter)
        box.addWidget(self.label)
        box.addStretch()

    def setText(self, text):
        self.label.setText(text)
        self.setAccessibleName(text)


class SettingsProgressBar(QProgressBar):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setRange(0, 100)
        self.setTextVisible(False)
        self.setFixedHeight(8)
        self.setProperty('customControlSurface', True)
        self.setAccessibleName('下载进度')

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        rect = QRectF(self.rect())
        from ..settings_material_paint import glass_control_tint
        painter.setBrush(glass_control_tint(self, hovered=True) or theme.qcolor(theme.CONTENT_HOVER))
        painter.drawPath(continuous_path(rect, 4))
        span = self.maximum() - self.minimum()
        portion = max(0, min(1, (self.value() - self.minimum()) / span)) if span else 0
        if portion:
            painter.setClipPath(continuous_path(rect, 4))
            rect.setWidth(rect.width() * portion)
            painter.setBrush(theme.qcolor(theme.ACCENT))
            painter.drawPath(continuous_path(rect, 4))
