"""Transient volume feedback composited over a tile's native video."""
from ctypes.wintypes import MSG

from PySide6.QtCore import QPointF, QRect, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QFont, QPainter, QPainterPath, QPen

from . import theme
from .badge_surface import BadgeSurface
from .corner_geometry import continuous_path


class VolumeFeedback(BadgeSurface):
    visibilityChanged = Signal()
    WIDTH = 112
    HEIGHT = 48

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self._mask_path = QPainterPath()
        self.text = ''
        self.silent = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(1200)
        self.timer.timeout.connect(self.hide)
        self.hide()

    @property
    def badge_path(self):
        return self._mask_path

    def center_in(self, area):
        scale = min(1, area.width() / self.WIDTH, area.height() / self.HEIGHT)
        width, height = max(1, int(self.WIDTH * scale)), max(1, int(self.HEIGHT * scale))
        geometry = QRect(area.x() + (area.width() - width) // 2,
                         area.y() + (area.height() - height) // 2, width, height)
        if geometry != self.geometry() or self._mask_path.isEmpty():
            self._mask_path = continuous_path(QRectF(.5, .5, width - 1, height - 1), 11 * scale)
            self.setGeometry(geometry)

    def display(self, area, volume, muted):
        if self.isHidden():
            self.center_in(area)
        self.text = '静音' if muted and volume else f'{volume}%'
        self.silent = muted or not volume
        self.setAccessibleName('音量 ' + self.text)
        self.show()
        self.timer.start()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if not self.testAttribute(Qt.WA_NativeWindow):
            self.setAttribute(Qt.WA_NativeWindow)
        self.raise_()
        self.visibilityChanged.emit()

    def hideEvent(self, event):
        self.timer.stop()
        self.visibilityChanged.emit()
        super().hideEvent(event)

    def nativeEvent(self, event_type, message):
        if event_type == b'windows_generic_MSG' and MSG.from_address(int(message)).message == 0x0084:
            # A layered child must let Windows hit-test the video beneath it.
            return True, -1  # WM_NCHITTEST → HTTRANSPARENT
        return super().nativeEvent(event_type, message)

    def _layered_render_key(self):
        return self.text, self.silent, theme.is_light()

    def paint_badge(self, painter):
        painter.setRenderHint(QPainter.Antialiasing)
        background = theme.overlay_color('#1b1e24', '#f7f9fc')
        background.setAlpha(232)
        painter.fillPath(self.badge_path, background)
        painter.save()
        painter.scale(self.width() / self.WIDTH, self.height() / self.HEIGHT)
        ink = theme.overlay_color('#eef1f5', '#202630')
        speaker = QPainterPath(QPointF(17, 20))
        for x, y in ((22, 20), (29, 14), (29, 34), (22, 28), (17, 28)):
            speaker.lineTo(x, y)
        speaker.closeSubpath()
        painter.fillPath(speaker, ink)
        painter.setPen(QPen(ink, 2, Qt.SolidLine, Qt.RoundCap))
        if self.silent:
            painter.drawLine(34, 21, 40, 27)
            painter.drawLine(34, 27, 40, 21)
        else:
            painter.drawArc(QRectF(23, 17, 16, 14), -53 * 16, 106 * 16)
            painter.drawArc(QRectF(18, 11, 28, 26), -53 * 16, 106 * 16)
        font = QFont(theme.FONT_DEFAULT)
        font.setPixelSize(22)
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.drawText(QRectF(47, 0, 58, self.HEIGHT), Qt.AlignCenter, self.text)
        painter.restore()
