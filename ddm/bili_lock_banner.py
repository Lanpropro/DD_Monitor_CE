"""Persistent room lock warning on the offline video surface."""
from PySide6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QToolButton, QWidget

from . import motion


class RoomLockBanner(QWidget):
    def __init__(self, actions):
        super().__init__(actions)
        self.close_button = QToolButton(self)
        self.close_button.setText('×')
        self.close_button.setAccessibleName('关闭本次封禁提示')
        self.close_button.setToolTip('关闭本次封禁提示')
        self.close_button.setFixedSize(22, 22)
        self.close_button.setFocusPolicy(Qt.StrongFocus)
        self.close_button.setCursor(Qt.PointingHandCursor)
        self.close_button.setStyleSheet(
            'QToolButton { color: white; background: transparent; border: none;'
            ' border-radius: 11px; padding: 0; font: 18px "Segoe UI" }'
            'QToolButton:hover, QToolButton:focus { background: rgba(255,255,255,42) }'
            'QToolButton:pressed { background: rgba(0,0,0,40) }')
        self.setFocusPolicy(Qt.NoFocus)
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(340)
        self.animation.setStartValue(0.)
        self.animation.setEndValue(1.)
        self.animation.setEasingCurve(QEasingCurve.OutCubic)
        self.animation.valueChanged.connect(self._position)
        self.progress = 1.
        self.hide()

    def present(self, text):
        video = self.parentWidget().parentWidget()
        self.title, _, self.deadline = text.partition('\n')
        self.setAccessibleName(text)
        self.compact = video.height() < 150
        height = 44 if self.compact else (62 if self.deadline else 48)
        self.setFixedSize(min(232, max(100, video.width() - 16)), height)
        self.close_button.move(self.width() - 24, 2)
        entering = self.isHidden()
        self.show()
        actions = self.parentWidget()
        actions.layout().activate()
        actions.adjustSize()
        if entering and motion.enabled():
            self._position(0.)
            self.animation.start()
        else:
            self._position(1. if entering else self.progress)

    def _position(self, progress):
        self.progress = progress
        actions = self.parentWidget()
        video = actions.parentWidget()
        room = max(0, video.height() - actions.height())
        end = max(room // 2, min(34, room))
        actions.move((video.width() - actions.width()) // 2,
                     round(end - (1 - progress) * (end + actions.height())))
        self.update()

    def hideEvent(self, event):
        self.animation.stop()
        self.progress = 1.
        super().hideEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(self.progress)
        gradient = QLinearGradient(0, 0, self.width(), self.height())
        gradient.setColorAt(0, QColor('#E53B50'))
        gradient.setColorAt(1, QColor('#BA203D'))
        p.setBrush(gradient)
        p.setPen(QPen(QColor(255, 255, 255, 55), 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 12, 12)
        p.translate(self.width() / 2, self.height() / 2)
        small = self.width() < 190
        if not small:
            p.save()
            p.translate(-68, 0)
            p.setBrush(QColor(255, 255, 255, 35))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QRectF(-17, -17, 34, 34))
            p.setPen(QPen(Qt.white, 2, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(-5, -10, 10, 13), 0, 180 * 16)
            p.setPen(Qt.NoPen)
            p.setBrush(Qt.white)
            p.drawRoundedRect(QRectF(-8, -4, 16, 13), 3, 3)
            p.setPen(QPen(QColor('#D42F46'), 2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(0, 1, 0, 4)
            p.restore()
            p.translate(11, 0)
        else:
            p.translate(-9, 0)
        p.setPen(Qt.white)
        font = QFont('Microsoft YaHei UI')
        font.setPixelSize(min(13, max(10, (self.width() - 28) // 7)) if small else (13 if self.compact else 16))
        font.setBold(True)
        p.setFont(font)
        heading_y = (-21 if self.compact else -23) if self.deadline else -13
        p.drawText(QRectF(-80, heading_y, 160, 26), Qt.AlignCenter, self.title)
        if self.deadline:
            font.setPixelSize(11 if small or self.compact else 13)
            font.setBold(False)
            p.setFont(font)
            p.drawText(QRectF(-80, 0 if self.compact else 2, 160, 20), Qt.AlignCenter, self.deadline)
        p.end()
