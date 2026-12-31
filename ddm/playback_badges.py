"""Playback status badges; independent of tile, wall, sidebar and player ownership."""
import os
import sys

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QMovie, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QWidget

from .corner_geometry import continuous_path
from . import theme
from .badge_surface import BadgeSurface
from .ui.optical_text import ink_offset


BADGE_HEIGHT = 24             # 左上角浮标高度

HOLE_SIZE = 16                # 浮标左侧圆形镂空直径

HOLE_MARGIN = 4

ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")

def _badge_font() -> QFont:
    """画面浮标用的字体。

    量文字宽度和画文字都必须用它，**不能用 `widget.fontMetrics()`**：
    QSS 里的 font-size 是 polish 之后才落到控件上的，构造时量出来的宽度会偏小，
    等真正画的时候字变大，人数就被自己的遮罩截掉了（用户报的「人数被遮挡」）。
    """
    font = QFont(theme.FONT_DEFAULT)
    font.setPixelSize(theme.FONT_CONTROL)
    return font

def _top_badge_color(badge, dark, light):
    return QColor(dark) if badge.property('transparentPlaybackBadge') else theme.overlay_color(dark, light)


class _TopBadge(BadgeSurface):
    transparent_backing = theme.VIDEO_CONTROL_BACKING

    def _native_surface(self):
        return self

    def showEvent(self, event):
        super().showEvent(event)
        if self._native_surface() is self and not self.isWindow() and not self.testAttribute(Qt.WA_NativeWindow):
            self.setAttribute(Qt.WA_NativeWindow, True)
            self.update()

    def _backing_color(self):
        if self.property('transparentPlaybackBadge'):
            return QColor(*self.transparent_backing)
        return theme.overlay_color('#15171c', '#F7F9FC')

    def paintEvent(self, event):
        surface = self._native_surface()
        if (sys.platform != 'win32' or QApplication.platformName() != 'windows'
                or not surface.testAttribute(Qt.WA_NativeWindow) or not self.isVisible()):
            super().paintEvent(event)
            return
        with QPainter(self) as painter:
            backing = self.backingStore()
            # Before the first expose Windows has no backing image for paintDevice().
            if (backing is None or backing.size().isEmpty()
                    or painter.paintEngine().paintDevice() is not backing.paintDevice()):
                # Explicit widget snapshots still need the badge drawn into their own image.
                self._render_badge(painter)
        # The window itself only gets the freshly cleared per-pixel alpha image.
        surface._schedule_layered_paint()


class StreamBadge(_TopBadge):
    """画面左上角的浮标：左侧同心圆环，右边是 LIVE 和直播间人数。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.live = True
        self.offline = False
        self.viewers = ""
        self._mask_path = QPainterPath()
        self._rebuild()

    def set_state(self, live: bool, viewers: str = "") -> None:
        changed = ((live != self.live) or ((viewers or "") != self.viewers)
                   or self.offline)
        self.offline = False
        self.live = live
        self.viewers = viewers or ""
        if changed:
            self._rebuild()
            self.update()

    def set_offline(self) -> None:
        """这一路刚下播：浮标显示"已下播"。"""
        self.offline = True
        self.live = False
        self.viewers = ""
        self._rebuild()
        self.update()

    def set_compact(self, compact: bool) -> None:
        """格子窄的时候只留 LIVE，不显示人数。"""
        compact = bool(compact)
        if compact == getattr(self, "_compact", False):
            return
        self._compact = compact
        self._rebuild()
        self.update()

    def full_width(self) -> int:
        """不压缩时（带人数）需要的宽度，用来判断放不放得下。"""
        metrics = QFontMetrics(_badge_font())
        meta = self.viewers if (self.live and self.viewers) else ""
        width = HOLE_MARGIN * 2 + HOLE_SIZE + 6 + metrics.horizontalAdvance("LIVE")
        if meta:
            width += 8 + metrics.horizontalAdvance(meta)
        return width + 10

    def _text(self) -> str:
        if self.offline:
            return "已下播"
        return "LIVE" if self.live else "未开播"

    def _rebuild(self) -> None:
        metrics = QFontMetrics(_badge_font())
        meta = ""
        if self.live and self.viewers and not getattr(self, "_compact", False):
            meta = self.viewers
        width = HOLE_MARGIN * 2 + HOLE_SIZE + 6 + metrics.horizontalAdvance(self._text())
        if meta:
            width += 8 + metrics.horizontalAdvance(meta)
        width += 10
        self.resize(width, BADGE_HEIGHT)

        pill = QPainterPath()
        pill.addPath(continuous_path(QRectF(0, 0, width, BADGE_HEIGHT), BADGE_HEIGHT / 2))
        # 圆环和圆点在 paintEvent 里用同一个中心画；不再把圆孔做成遮罩，
        # 避免路径转整数 QRegion 后圆孔边缘与抗锯齿圆点错开 1px。
        self._mask_path = pill
        self.refresh_theme()

    def paint_badge(self, painter) -> None:
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillPath(self.badge_path, self._backing_color())
        dot = HOLE_MARGIN + HOLE_SIZE / 2
        center = QPointF(dot, BADGE_HEIGHT / 2)
        painter.setPen(QPen(QColor("#7b828c"), 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(center, HOLE_SIZE / 2 - 1, HOLE_SIZE / 2 - 1)
        painter.setBrush(_top_badge_color(self, "#fb7299", "#B93665") if self.live else QColor("#7b828c"))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(center, 4.5, 4.5)
        font = _badge_font()
        painter.setFont(font)
        metrics = QFontMetrics(font)
        x = float(HOLE_MARGIN * 2 + HOLE_SIZE + 6)
        painter.setPen(_top_badge_color(self, "#fb7299", "#B93665"))
        painter.drawText(QRectF(x, 0, 120, BADGE_HEIGHT),
                         int(Qt.AlignVCenter | Qt.AlignLeft), self._text())
        if self.live and self.viewers:
            x += metrics.horizontalAdvance(self._text()) + 8
            painter.setPen(_top_badge_color(self, "#e6e9ef", "#202630"))
            painter.drawText(QRectF(x, 0, 120, BADGE_HEIGHT),
                             int(Qt.AlignVCenter | Qt.AlignLeft), self.viewers)

    def danmaku_mask_key(self):
        return self._text(), self.viewers, theme.FONT_DEFAULT, theme.FONT_CONTROL

class TimeBadge(_TopBadge):
    """直播间标题旁的时长浮标。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.text = ""
        self._mask_path = QPainterPath()
        self._rebuild()

    def set_text(self, text: str) -> None:
        text = text or ""
        if text == self.text:
            return
        self.text = text
        self._rebuild()
        self.update()

    def _rebuild(self) -> None:
        metrics = QFontMetrics(_badge_font())
        width = metrics.horizontalAdvance(self.text or "0:00:00") + 20
        self.resize(width, BADGE_HEIGHT)
        path = QPainterPath()
        path.addPath(continuous_path(QRectF(0, 0, width, BADGE_HEIGHT), BADGE_HEIGHT / 2))
        self._mask_path = path
        self.refresh_theme()

    def paint_badge(self, painter) -> None:
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillPath(self.badge_path, self._backing_color())
        painter.setPen(_top_badge_color(self, "#eef1f5", "#4A5565"))
        painter.setFont(_badge_font())
        painter.drawText(self.rect(), int(Qt.AlignCenter), self.text)

    def danmaku_mask_key(self):
        return self.text, theme.FONT_DEFAULT, theme.FONT_CONTROL

class PauseIndicator(BadgeSurface):
    """Static pause glyph above the native video, with no visible status text."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAccessibleName("已暂停")
        self.setFixedSize(48, 48)
        self._mask_path = continuous_path(QRectF(self.rect()), 24)
        self.hide()

    def start(self):
        self.show()
        self.raise_()

    def stop(self):
        self.hide()

    def showEvent(self, event):
        super().showEvent(event)
        if not self.testAttribute(Qt.WA_NativeWindow):
            self.setAttribute(Qt.WA_NativeWindow, True)
        self.update()

    def paint_badge(self, painter):
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity(205 / 255)
        painter.fillPath(self.badge_path, theme.overlay_color('#1b1e24', '#F7F9FC'))
        painter.setPen(Qt.NoPen)
        painter.setBrush(theme.overlay_color('#eef1f5', '#202630'))
        for x in (17, 27):
            painter.drawRoundedRect(QRectF(x, 15, 4, 18), 1.5, 1.5)


class LoadingLabel(QLabel):
    """保留布局和字体信息，由浮层统一绘制到带 Alpha 的画布。"""

    def paintEvent(self, event):
        pass

class LoadingIndicator(BadgeSurface):
    """缓冲动画：沿用 BewlyCat 的 loading.gif + 文案，样式与整体一致。"""

    def __init__(self, parent=None, text: str = "连接中…", icon: bool = True):
        super().__init__(parent)
        self.setObjectName("LoadingIndicator")
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self._mask_path = QPainterPath()
        self._presentation_scale = 1.0
        self.ad_waiting = False
        self.ad_remaining = None
        self._ad_icon = None
        self._content = QWidget(self)
        self._content.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout = QHBoxLayout(self._content)
        layout.setContentsMargins(12 if icon else 14, 7, 16 if icon else 14, 7)
        layout.setSpacing(8)
        self._icon = LoadingLabel(self._content) if icon else None
        self._movie = None
        if self._icon is not None:
            self._movie = QMovie(os.path.join(ASSETS_DIR, "loading.gif"))
            self._icon.setFixedSize(32, 32)
            self._movie.setScaledSize(QSize(32, 32))
            self._icon.setMovie(self._movie)
            self._movie.frameChanged.connect(self.update)
            layout.addWidget(self._icon)
        self._text = LoadingLabel(text)
        self._text.setObjectName("LoadingText")
        layout.addWidget(self._text)
        self._sync_size()
        self.setVisible(False)

    def natural_size(self) -> QSize:
        if self.ad_waiting:
            width = 128
            if self.ad_remaining is not None:
                metrics = QFontMetrics(self._ad_detail_font())
                # Keep the pill in place as the countdown passes 100 or 10.
                text_width = max(metrics.horizontalAdvance("其实是广告 · 剩 888 秒"),
                                 metrics.horizontalAdvance(self._ad_detail_text()))
                width = max(width, 52 + text_width + 16)
            return QSize(width, 46)
        self._content.ensurePolished()
        return self._content.sizeHint()

    def set_ad_waiting(self, active: bool) -> bool:
        if self.ad_waiting == active:
            return False
        self.ad_waiting = active
        self.ad_remaining = None
        if active:
            if self._ad_icon is None:
                self._ad_icon = QPixmap(os.path.join(ASSETS_DIR, "ad_wait_tv.png"))
            if self._movie is not None:
                self._movie.stop()
        self._sync_size()
        self.update()
        return True

    def set_ad_remaining(self, seconds: int | None) -> bool:
        """Redraw the official countdown; return whether the owner must recenter the badge."""
        if not self.ad_waiting:
            return False
        seconds = seconds if type(seconds) is int and seconds >= 0 else None
        if self.ad_remaining == seconds:
            return False
        before = self.natural_size()
        self.ad_remaining = seconds
        resized = before != self.natural_size()
        if resized:
            self._sync_size()
        self.update()
        return resized

    def _ad_detail_font(self):
        font = QFont(self._text.font())
        font.setPixelSize(10)
        font.setWeight(QFont.Medium)
        return font

    def _ad_detail_text(self):
        if self.ad_remaining is None:
            return "其实是广告"
        return f"其实是广告 · 剩 {self.ad_remaining} 秒"

    def set_text(self, text: str) -> None:
        if text == self._text.text():
            return
        self._text.setText(text)
        self._content.layout().invalidate()
        self._sync_size()
        self.update()

    def sizeHint(self) -> QSize:
        natural = self.natural_size()
        return QSize(round(natural.width() * self._presentation_scale),
                     round(natural.height() * self._presentation_scale))

    def set_presentation_scale(self, scale: float) -> None:
        if abs(scale - self._presentation_scale) < .001:
            return
        self._presentation_scale = scale
        self._sync_size()
        if self._movie is not None:
            pixels = round(32 * self.devicePixelRatioF() * scale)
            self._movie.setScaledSize(QSize(pixels, pixels))
        self.update()

    def _sync_size(self) -> None:
        size = self.natural_size()
        if not self.ad_waiting:
            self._content.resize(size)
            self._content.layout().activate()
            size = self._content.size()
        self.resize(round(size.width() * self._presentation_scale),
                    round(size.height() * self._presentation_scale))
        self._apply_mask()

    def start(self) -> None:
        if self._movie is not None:
            scale = self.devicePixelRatioF() * self._presentation_scale
            self._movie.setScaledSize(QSize(round(32 * scale), round(32 * scale)))
        if not self.ad_waiting and self._movie is not None and self._movie.isValid():
            self._movie.start()
        self._sync_size()
        self.setVisible(True)
        self.raise_()

    def stop(self) -> None:
        if self._movie is not None:
            self._movie.stop()
        self.setVisible(False)

    def _apply_mask(self) -> None:
        path = QPainterPath()
        if self.ad_waiting:
            size = self.natural_size()
            rect = QRectF(0, 0, size.width(), size.height())
        else:
            rect = QRectF(self._content.rect())
        path.addPath(continuous_path(rect, rect.height() / 2))
        self._mask_path = path
        self.clearMask()

    def refresh_theme(self):
        self.clearMask()
        if getattr(self, '_movie', None) is not None:
            scale = self.devicePixelRatioF() * self._presentation_scale
            self._movie.setScaledSize(QSize(round(32 * scale), round(32 * scale)))
        self._sync_size()
        self.update()

    def _render_badge(self, painter):
        painter.scale(self._presentation_scale, self._presentation_scale)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.setOpacity(205 / 255)
        painter.fillPath(self._mask_path, theme.overlay_color('#1b1e24', '#F7F9FC'))
        if self.ad_waiting:
            self._paint_ad_wait(painter)
            return
        if self._movie is not None:
            pixmap = self._movie.currentPixmap()
            painter.drawPixmap(self._icon.geometry(), pixmap, pixmap.rect())
        painter.setFont(self._text.font())
        painter.setPen(theme.qcolor(theme.TEXT2))
        painter.drawText(self._text.geometry(), Qt.AlignCenter, self._text.text())

    def _paint_ad_wait(self, painter):
        painter.setOpacity(1)
        painter.drawPixmap(QRectF(12, 7, 32, 32), self._ad_icon, QRectF(self._ad_icon.rect()))
        font = QFont(self._text.font())
        font.setPixelSize(12)
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(theme.overlay_color('#EDF0F4', '#292F3B'))
        painter.drawText(QRectF(52, 9, 60, 15), Qt.AlignLeft | Qt.AlignVCenter, "少女祈祷中")
        painter.setFont(self._ad_detail_font())
        painter.setPen(theme.overlay_color('#A5ACB8', '#566173'))
        detail_width = self.natural_size().width() - 52 - 16
        painter.drawText(QRectF(52, 25, detail_width, 13), Qt.AlignLeft | Qt.AlignVCenter, self._ad_detail_text())

    def paintEvent(self, event):
        if sys.platform == 'win32' and QApplication.platformName() == 'windows':
            self._schedule_layered_paint()
        else:
            painter = QPainter(self)
            self._render_badge(painter)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_mask()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self.testAttribute(Qt.WA_NativeWindow):
            self.setAttribute(Qt.WA_NativeWindow, True)
        self.update()

class TitleBadge(_TopBadge):
    """浮在画面上的标题条：主播名 + 直播间标题，摆在 LIVE 浮标右侧。"""

    transparent_backing = theme.VIDEO_TITLE_BACKING

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.uname = ""
        self.title = ""
        self._name_text = ""
        self._title_text = ""
        self._max_width = 320
        self._mask_path = QPainterPath()
        self.setVisible(False)

    def set_text(self, uname: str, title: str) -> None:
        uname = uname or ""
        title = title or ""
        if (uname, title) == (self.uname, self.title):
            return
        self.uname, self.title = uname, title
        self._rebuild()

    def set_max_width(self, width: int) -> None:
        if width == self._max_width:
            return
        self._max_width = max(60, int(width))
        self._rebuild()

    def _fit_width(self, width):
        return max(60, min(self._max_width, width))

    def _rebuild(self) -> None:
        metrics = self.fontMetrics()
        limit = self._max_width - 20
        name = self.uname
        if metrics.horizontalAdvance(name) > limit * 0.5:
            name = metrics.elidedText(name, Qt.ElideRight, int(limit * 0.5))
        self._name_text = name
        self._title_text = ""
        if self.title:
            used = metrics.horizontalAdvance(name + " · ")
            room = limit - used
            if room > 24:
                self._title_text = metrics.elidedText(self.title, Qt.ElideRight, int(room))
        text = self._name_text + (" · " + self._title_text if self._title_text else "")
        self.resize(self._fit_width(metrics.horizontalAdvance(text) + 20), BADGE_HEIGHT)
        path = QPainterPath()
        path.addPath(continuous_path(QRectF(0, 0, self.width(), BADGE_HEIGHT), BADGE_HEIGHT / 2))
        self._mask_path = path
        self.refresh_theme()
        self.update()

    def paint_badge(self, painter) -> None:
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillPath(self.badge_path, self._backing_color())
        font = self.font()
        painter.setFont(font)
        metrics = self.fontMetrics()
        suffix = " · " + self._title_text if self._title_text else ""
        text = self._name_text + suffix
        dx, dy = ink_offset(font, text, painter.device().devicePixelRatioF())
        x = (self.width() - metrics.horizontalAdvance(text)) / 2 + dx
        painter.setPen(_top_badge_color(self, "#eef1f5", "#202630"))
        painter.drawText(QRectF(x, dy, self.width(), BADGE_HEIGHT),
                         int(Qt.AlignVCenter | Qt.AlignLeft), self._name_text)
        if self._title_text:
            x += metrics.horizontalAdvance(self._name_text)
            painter.setPen(_top_badge_color(self, "#98a0ab", "#4A5565"))
            painter.drawText(QRectF(x, dy, self.width() - x, BADGE_HEIGHT),
                             int(Qt.AlignVCenter | Qt.AlignLeft), suffix)

    def danmaku_mask_key(self):
        return self._name_text, self._title_text, self.font().key()
