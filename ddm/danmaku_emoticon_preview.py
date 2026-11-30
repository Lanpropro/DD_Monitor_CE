"""Offline sample images for the settings page's danmaku scale preview."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .config import DANMAKU_EMOTICON_SCALE_RANGE
from .danmaku_content import scaled_emoticon_height
from .ui import SettingsSurface


def _sample_pixmap(height, ratio, official):
    side = round(height * ratio)
    pixmap = QPixmap(side, side)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    scale = side / ratio / 24
    painter.scale(scale, scale)
    painter.setPen(Qt.NoPen)
    if official:
        painter.setBrush(QColor('#d98952'))
        painter.drawRoundedRect(QRectF(1, 1, 8, 13), 3, 3)
        painter.drawRoundedRect(QRectF(15, 1, 8, 13), 3, 3)
        painter.setBrush(QColor('#ffc477'))
        painter.drawEllipse(QRectF(2, 4, 20, 19))
        painter.setBrush(QColor('#ffe6a5'))
        painter.drawEllipse(QRectF(6, 12, 12, 9))
    else:
        painter.setBrush(QColor('#ffd05a'))
        painter.drawEllipse(QRectF(1, 1, 22, 22))
    ink = QColor('#51321e')
    painter.setBrush(ink)
    for x in (8, 16):
        painter.drawEllipse(QPointF(x, 10), 1.35, 1.65)
    if official:
        painter.drawEllipse(QPointF(12, 14), 2, 1.35)
    painter.setBrush(Qt.NoBrush)
    pen = QPen(ink, 1.5)
    pen.setCapStyle(Qt.RoundCap)
    painter.setPen(pen)
    smile = QPainterPath(QPointF(8, 15.5))
    smile.quadTo(12, 21, 16, 15.5)
    painter.drawPath(smile)
    painter.end()
    return pixmap


class DanmakuEmoticonPreview(SettingsSurface):
    def __init__(self, font_size_spin, scale_spins, parent=None):
        super().__init__(parent)
        self.setAccessibleName('弹幕表情大小预览')
        self._font_size_spin = font_size_spin
        self._scale_spins = tuple(scale_spins)
        self.samples = []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 8)
        layout.setSpacing(8)
        height = scaled_emoticon_height(font_size_spin.maximum(), DANMAKU_EMOTICON_SCALE_RANGE[1])
        for text in ('Emoji', 'B 站默认表情'):
            column = QWidget(self)
            box = QVBoxLayout(column)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(2)
            sample = QLabel(alignment=Qt.AlignCenter)
            sample.setFixedHeight(height)
            sample.setAccessibleName(text + '示例')
            label = QLabel(text, alignment=Qt.AlignCenter, objectName='SettingsHint')
            box.addWidget(sample)
            box.addWidget(label)
            self.samples.append(sample)
            layout.addWidget(column, 1)
        font_size_spin.valueChanged.connect(self.refresh)
        for spin in self._scale_spins:
            spin.valueChanged.connect(self.refresh)
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def refresh(self):
        font_size = self._font_size_spin.value()
        for index, (sample, spin) in enumerate(zip(self.samples, self._scale_spins)):
            height = scaled_emoticon_height(font_size, spin.value())
            sample.setPixmap(_sample_pixmap(height, sample.devicePixelRatioF(), official=index == 1))
            sample.setAccessibleDescription(f'{height} px')
