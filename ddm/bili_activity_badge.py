"""Dismissible activity countdowns above live video, with no participation actions."""
import time
from ctypes.wintypes import MSG

from PySide6.QtCore import QRect, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QLinearGradient, QPainter, QPainterPath, QPen

from . import motion
from .badge_surface import BadgeSurface


class ActivityBadge(BadgeSurface):
    dismissed = Signal(str, tuple)

    def __init__(self, tile):
        super().__init__(tile)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.NoFocus)
        self.setProperty('transparentPlaybackBadge', True)
        self._mask_path = QPainterPath()
        self.items = []
        self.prompt = ''
        self._pressed = None
        self._intro = QVariantAnimation(self)
        self._intro.setDuration(450)
        self._intro.setStartValue(0.)
        self._intro.setEndValue(1.)
        self._intro.valueChanged.connect(lambda _: self.update())
        self.hide()

    def display(self, items):
        previous = {row[2] for row in self.items}
        self.items = items
        if not items:
            self._intro.stop()
            self._pressed = None
            self.prompt = ''
            self.hide()
            self.parentWidget()._update_quick_danmaku_mask()
            return
        self.setAccessibleName('，'.join(f'{label} {clock}' for label, clock, *_ in items))
        if any(key not in previous and time.monotonic() - started < 1
               for _, _, key, started in items) and motion.enabled():
            self._intro.stop()
            self._intro.start()
        self.place()
        self.update()

    def place(self):
        if not self.items:
            return
        tile = self.parentWidget()
        area = tile.video.geometry()
        exposed = tile.bottom.controls_exposed()
        if tile.property('pictureInPicture'):
            tools = getattr(tile.window(), 'tools', None)
            exposed = tools is not None and tools.isVisible()
        elif exposed:
            bar = tile.bottom.layout_rect
            if bar.intersects(area):
                area.setBottom(bar.top() - 1)
        now = time.monotonic()
        self.prompt = ' · '.join(label for label, _, _, started in self.items if now - started < 3)
        if not exposed and all(now - started >= 6 for _, _, _, started in self.items):
            if not self.isHidden():
                self.hide()
                tile._update_quick_danmaku_mask()
            return
        self._size = min(40, max(22, area.height() // 4), max(22, area.width() // 4))
        width = len(self.items) * (self._size + 10) - 4
        height = self._size + 6
        if self.prompt:
            width = max(width, min(area.width() - 16, self.fontMetrics().horizontalAdvance(self.prompt) + 22))
            height += 27
        old = self.geometry()
        self.setGeometry(area.right() - width - 7, area.bottom() - height - 7, width, height)
        was_hidden = self.isHidden()
        if was_hidden:
            if not self.testAttribute(Qt.WA_NativeWindow):
                self.setAttribute(Qt.WA_NativeWindow)
            self.show()
            self.raise_()
        if was_hidden or old != self.geometry():
            tile._update_quick_danmaku_mask()

    def close_rect(self, index):
        right = self.width() - (len(self.items) - 1 - index) * (self._size + 10)
        return QRect(right - 18, self.height() - self._size - 6, 18, 18)

    def _hit(self, point):
        return next((row[2] for i, row in enumerate(self.items) if self.close_rect(i).contains(point)), None)

    def nativeEvent(self, event_type, message):
        if event_type == b'windows_generic_MSG' and MSG.from_address(int(message)).message == 0x0084:
            if self._hit(self.mapFromGlobal(QCursor.pos())) is None:
                return True, -1  # HTTRANSPARENT outside the close buttons
        return super().nativeEvent(event_type, message)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pressed = self._hit(event.position().toPoint())
            if self._pressed:
                return
        event.ignore()

    def mouseReleaseEvent(self, event):
        pressed, self._pressed = self._pressed, None
        if pressed and event.button() == Qt.LeftButton and pressed == self._hit(event.position().toPoint()):
            self.dismissed.emit(str(self.parentWidget().room.get('room_id')), pressed)
        else:
            event.ignore()

    def paint_badge(self, painter):
        painter.setRenderHint(QPainter.Antialiasing)
        progress = self._intro.currentValue() if self._intro.state() == QVariantAnimation.Running else 1.
        if self.prompt:
            painter.setOpacity(min(1., progress * 3))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(19, 19, 32, 215))
            painter.drawRoundedRect(QRectF(0, 0, self.width(), 23), 10, 10)
            painter.setPen(Qt.white)
            font = QFont('Microsoft YaHei UI')
            font.setPixelSize(12)
            painter.setFont(font)
            painter.drawText(QRectF(0, 0, self.width(), 23), Qt.AlignCenter, self.prompt)
        # Reveal the caption first, then bring in the countdowns.
        slide = min(1., (1. - progress) * 1.6) ** 3
        painter.setOpacity(1. - slide)
        painter.translate(0, slide * 10)
        for index, (label, clock, *_) in enumerate(self.items):
            painter.save()
            rect = self.close_rect(index)
            painter.translate(rect.right() - self._size - 5, self.height() - self._size)
            painter.scale(self._size / 40, self._size / 40)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(23, 19, 41, 175))
            painter.drawRoundedRect(QRectF(0, 0, 40, 40), 8, 8)
            gradient = QLinearGradient(0, 0, 0, 30)
            font = QFont('Microsoft YaHei UI')
            font.setBold(True)
            if label == '天选时刻':
                painter.save()
                painter.translate(20, 16)
                painter.rotate(9)
                painter.setBrush(QColor('#7543df'))
                painter.drawRoundedRect(QRectF(-9, -13, 22, 26), 4, 4)
                painter.rotate(-18)
                gradient.setColorAt(0, QColor('#915bff'))
                gradient.setColorAt(1, QColor('#edacff'))
                gradient.setStart(0, -14)
                gradient.setFinalStop(0, 13)
                painter.setBrush(gradient)
                painter.drawRoundedRect(QRectF(-13, -14, 23, 27), 4, 4)
                painter.setPen(Qt.white)
                font.setPixelSize(20)
                painter.setFont(font)
                painter.drawText(QRectF(-13, -16, 23, 25), Qt.AlignCenter, '?')
                painter.restore()
            else:
                gradient.setColorAt(0, QColor('#ff875f'))
                gradient.setColorAt(1, QColor('#e72745'))
                painter.setBrush(gradient)
                painter.drawRoundedRect(QRectF(6, 4, 28, 26), 5, 5)
                painter.setPen(QPen(QColor('#ffdd97'), 1.4))
                painter.drawArc(QRectF(6, 2, 28, 14), 180 * 16, 180 * 16)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor('#ffdf83'))
                painter.drawEllipse(QRectF(11.5, 7.5, 17, 17))
                painter.setPen(QColor('#b64524'))
                font.setPixelSize(13)
                painter.setFont(font)
                painter.drawText(QRectF(11, 6, 18, 19), Qt.AlignCenter,
                                 {'舰长红包': '舰', '上舰优惠券': '券', '电池红包': '电', '亲密度红包': '♥'}.get(label, '福'))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(25, 20, 40, 225))
            painter.drawRoundedRect(QRectF(1, 25, 38, 14), 6, 6)
            painter.setPen(Qt.white)
            font.setPixelSize(11)
            painter.setFont(font)
            painter.drawText(QRectF(0, 24, 40, 15), Qt.AlignCenter, clock)
            painter.restore()
            painter.save()
            painter.translate(rect.center())
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(30, 30, 42, 240))
            painter.drawEllipse(QRectF(-7, -7, 14, 14))
            painter.setPen(QPen(Qt.white, 1.5, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(-2, -2, 2, 2)
            painter.drawLine(-2, 2, 2, -2)
            painter.restore()
