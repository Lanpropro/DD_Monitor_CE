"""Transient volume and action feedback composited over a tile's native video."""
from ctypes.wintypes import MSG

from PySide6.QtCore import QPointF, QRect, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen

from . import theme
from .badge_surface import BadgeSurface
from .corner_geometry import continuous_path


class VolumeFeedback(BadgeSurface):
    visibilityChanged = Signal()
    WIDTH = 104
    HEIGHT = 46

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self._mask_path = QPainterPath()
        self.text = ''
        self._message_width = 0
        self.silent = False
        self.level = 0
        self.over_video = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(1200)
        self.timer.timeout.connect(self.hide)
        self.hide()

    @property
    def badge_path(self):
        return self._mask_path

    def center_in(self, area):
        preferred = self._message_width or self.WIDTH
        scale = min(1, area.width() / preferred, area.height() / self.HEIGHT)
        width, height = max(1, int(preferred * scale)), max(1, int(self.HEIGHT * scale))
        geometry = QRect(area.x() + (area.width() - width) // 2,
                         area.y() + (area.height() - height) // 2, width, height)
        if geometry != self.geometry() or self._mask_path.isEmpty():
            self._mask_path = continuous_path(QRectF(.5, .5, width - 1, height - 1),
                                              theme.VIDEO_CONTROL_RADIUS * scale)
            self.setGeometry(geometry)
            if self.isVisible():
                self.visibilityChanged.emit()  # Refresh the hole in the Quick danmaku layer.

    def set_over_video(self, enabled):
        if enabled != self.over_video:
            self.over_video = enabled
            self.update()

    def hide_volume(self):
        if not self._message_width:
            self.hide()

    def display(self, area, volume, muted):
        if self.isHidden() or self._message_width:
            if self._message_width:
                self.timer.setInterval(1200)
                self._message_width = 0
            self.center_in(area)
        self.text = '静音' if muted and volume else f'{volume}%'
        self.silent = muted or not volume
        self.level = 0 if muted else volume
        self.setAccessibleName('音量 ' + self.text)
        self.show()
        self.timer.start()
        self.update()

    def display_message(self, area, text):
        self.text = text
        self._message_font = QFont(theme.FONT_DEFAULT)
        self._message_font.setPixelSize(15)
        self._message_width = QFontMetrics(self._message_font).horizontalAdvance(text) + 32
        self.center_in(area)
        self.setAccessibleName(text)
        self.show()
        self.timer.start(2400)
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
        return self.text, self._message_width, self.level, self.silent, self.over_video, theme.is_light(), theme.ACCENT

    def _render_badge(self, painter):
        painter.setRenderHint(QPainter.Antialiasing)
        if self.over_video:
            background = QColor(*(theme.VIDEO_TITLE_BACKING if self._message_width else theme.VIDEO_CONTROL_BACKING))
            border = QColor(255, 255, 255, 52)
            ink = QColor(255, 255, 255)
        else:
            background = theme.qcolor(theme.ELEVATED)
            border = theme.qcolor(theme.BORDER_STRONG)
            ink = theme.qcolor(theme.TEXT1)
        painter.fillPath(self.badge_path, background)
        painter.setPen(QPen(border, 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(self.badge_path)
        painter.save()
        if self._message_width:
            painter.setFont(self._message_font)
            painter.setPen(ink)
            painter.scale(self.width() / self._message_width, self.height() / self.HEIGHT)
            painter.drawText(QRect(0, 0, self._message_width, self.HEIGHT), Qt.AlignCenter, self.text)
            painter.restore()
            return
        painter.scale(self.width() / self.WIDTH, self.height() / self.HEIGHT)
        painter.setPen(QPen(ink, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        speaker = QPainterPath(QPointF(20, 17))
        for x, y in ((24, 17), (29, 13), (29, 27), (24, 23), (20, 23)):
            speaker.lineTo(x, y)
        speaker.closeSubpath()
        painter.drawPath(speaker)
        if self.silent:
            painter.drawLine(33, 18, 38, 23)
            painter.drawLine(33, 23, 38, 18)
        else:
            painter.drawArc(QRectF(24, 15, 12, 10), -52 * 16, 104 * 16)
            painter.drawArc(QRectF(19, 11, 22, 18), -52 * 16, 104 * 16)
        font = QFont(theme.FONT_DEFAULT)
        font.setPixelSize(18)
        font.setWeight(QFont.Medium)
        painter.setFont(font)
        painter.drawText(QRectF(47, 4, 48, 31), Qt.AlignVCenter | Qt.AlignLeft, self.text)

        track = ink.toRgb()
        track.setAlpha(60)
        painter.setPen(Qt.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(QRectF(20, 35, 64, 2), 1, 1)
        if self.level:
            painter.setBrush(ink if self.over_video else theme.qcolor(theme.ACCENT))
            painter.drawRoundedRect(QRectF(20, 35, 64 * self.level / 100, 2), 1, 1)
        painter.restore()
