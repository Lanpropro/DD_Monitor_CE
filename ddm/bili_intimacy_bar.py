"""Second-top-row intimacy task strip with one explicit like action."""
from dataclasses import dataclass

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QPushButton

from . import theme
from .corner_geometry import continuous_path
from .fullscreen_bar import FullscreenBar
from .playback_badges import BADGE_HEIGHT, _badge_font


ROW_GAP = 6
TEXT_PADDING = 10
CONTENT_GAP = 8
BUTTON_HEIGHT = 20


@dataclass(frozen=True)
class IntimacyRowView:
    text: str = ''
    short_text: str = ''
    tight_text: str = ''
    action: str = ''
    action_tip: str = ''
    action_enabled: bool = False
    tooltip: str = ''


def _button_font() -> QFont:
    font = _badge_font()
    font.setPixelSize(12)
    font.setWeight(QFont.DemiBold)
    return font


class IntimacyLikeButton(QPushButton):
    """A small rounded action drawn inside the translucent top overlay."""

    def __init__(self, parent=None):
        super().__init__('', parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAttribute(Qt.WA_Hover, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setFixedHeight(BUTTON_HEIGHT)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        radius = rect.height() / 2
        if not self.isEnabled():
            background = QColor(127, 136, 149, 72)
            foreground = QColor(241, 242, 245, 150)
        elif self.isDown():
            background = QColor('#e25a7f')
            foreground = QColor('#ffffff')
        elif self.underMouse():
            background = QColor('#ff86a7')
            foreground = QColor('#ffffff')
        else:
            background = QColor('#fb7299')
            foreground = QColor('#ffffff')
        painter.setPen(Qt.NoPen)
        painter.setBrush(background)
        painter.drawRoundedRect(rect, radius, radius)
        painter.setFont(_button_font())
        painter.setPen(foreground)
        painter.drawText(self.rect(), int(Qt.AlignCenter), self.text())
        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor('#ffffff'), 1.2))
            painter.drawRoundedRect(rect.adjusted(1.2, 1.2, -1.2, -1.2),
                                    radius - 1.2, radius - 1.2)
        painter.end()

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update()


class IntimacyBar(FullscreenBar):
    """The task row below the existing LIVE/title/time badges.

    It follows the top overlay's visibility and only becomes interactive while
    enabled by the viewing-report setting. Text/action are supplied by the
    service as a view so this widget never talks to Bilibili itself.
    """

    likeRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, top=True)
        self.setObjectName('TileIntimacy')
        self._enabled = False
        self._wanted = False
        self._fitted = False
        self._view = IntimacyRowView()
        self._max_width = 0
        self._shown_text = ''
        self._shape_path = QPainterPath()
        self._button_width = 0
        self.like_button = IntimacyLikeButton(self)
        self.like_button.clicked.connect(self.likeRequested.emit)
        self.like_button.hide()
        self.setAccessibleName('亲密度任务')
        self.setVisible(False)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def wanted(self) -> bool:
        return self._wanted

    @property
    def fitted(self) -> bool:
        return self._fitted

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if not enabled:
            self._wanted = False
            self.sync_overlay_visibility()
        self._fit()

    def set_view(self, view: IntimacyRowView) -> bool:
        if view == self._view:
            return False
        self._view = view
        self.setToolTip(view.tooltip)
        self.setAccessibleName('亲密度任务' + (f'：{view.text}' if view.text else ''))
        self._fit()
        return True

    def clear_view(self) -> None:
        """Forget the previous room's task immediately; the service refills it."""
        if self._view == IntimacyRowView():
            return
        self._view = IntimacyRowView()
        self.setToolTip('')
        self.setAccessibleName('亲密度任务')
        self._fit()

    def set_max_width(self, width: int) -> None:
        width = max(0, int(width))
        if width == self._max_width:
            return
        self._max_width = width
        self._fit()

    def set_wanted(self, wanted: bool) -> None:
        wanted = bool(wanted) and self._enabled and self._fitted
        self._wanted = wanted
        self.sync_overlay_visibility()

    def sync_overlay_visibility(self) -> None:
        if self.windowed_overlay:
            if not self._wanted:
                if not self.isHidden():
                    self.hide()
                return
            super().sync_windowed_visibility()
            return
        tile = self.parentWidget()
        visible = bool(self._wanted and getattr(tile, '_overlay_visible', False)
                       and not tile.property('pictureInPicture'))
        if self.isVisible() != visible:
            self.setVisible(visible)

    def sync_windowed_visibility(self) -> None:
        if not self._wanted:
            if not self.isHidden():
                self.hide()
            return
        super().sync_windowed_visibility()

    def shape_path(self) -> QPainterPath:
        return QPainterPath(self._shape_path)

    def _apply_hit_region(self) -> None:
        region = (QRegion(self._shape_path.toFillPolygon().toPolygon())
                  if self._fitted and not self._shape_path.isEmpty() else QRegion())
        self.set_button_region(region)

    def set_fullscreen(self, enabled, *, windowed_overlay=False):
        super().set_fullscreen(enabled, windowed_overlay=windowed_overlay)
        self._apply_hit_region()

    def _button_width_for(self, text: str) -> int:
        if not text:
            return 0
        advance = QFontMetrics(_button_font()).horizontalAdvance(text)
        return max(40, advance + 18)

    def _fit(self) -> None:
        metrics = QFontMetrics(_badge_font())
        view = self._view
        self._button_width = self._button_width_for(view.action)
        action_space = self._button_width + CONTENT_GAP if self._button_width else 0
        available_text = max(0, self._max_width - TEXT_PADDING * 2 - action_space)
        chosen = ''
        for candidate in (view.text, view.short_text, view.tight_text):
            if candidate and metrics.horizontalAdvance(candidate) <= available_text:
                chosen = candidate
                break
        if not chosen:
            # Drop the prefix and units before eliding; never let the title
            # crowd out the actual watch/danmaku/like state on narrow tiles.
            fallback = view.tight_text or view.short_text or view.text
            chosen = (metrics.elidedText(fallback, Qt.ElideRight, available_text)
                      if fallback else '')
        fitted = bool(self._enabled and self._max_width > 0 and chosen
                      and available_text >= 12)
        self._fitted = fitted
        self._shown_text = chosen if fitted else ''
        if fitted:
            text_width = metrics.horizontalAdvance(chosen)
            width = min(self._max_width,
                        TEXT_PADDING * 2 + text_width + action_space)
            self.resize(width, BADGE_HEIGHT)
            self._shape_path = continuous_path(
                QRectF(0, 0, width, BADGE_HEIGHT), BADGE_HEIGHT / 2)
            self.like_button.setVisible(bool(view.action))
            if view.action:
                self.like_button.setText(view.action)
                self.like_button.setAccessibleName(view.action)
                self.like_button.setToolTip(view.action_tip or view.tooltip)
                self.like_button.setFixedWidth(self._button_width)
                self.like_button.move(width - TEXT_PADDING - self._button_width,
                                      (BADGE_HEIGHT - BUTTON_HEIGHT) // 2)
                self.like_button.setEnabled(bool(view.action_enabled))
        else:
            self.resize(0, BADGE_HEIGHT)
            self._shape_path = QPainterPath()
            self.like_button.hide()
        if not self._enabled or not fitted:
            self._wanted = False
            self.sync_overlay_visibility()
        self._apply_hit_region()
        self.update()

    def _primary_color(self) -> QColor:
        if self.property('overVideo'):
            return QColor('#eef1f5')
        return theme.overlay_color('#eef1f5', '#202630')

    def _backing_color(self) -> QColor:
        if self.property('overVideo'):
            return QColor(*theme.VIDEO_CONTROL_BACKING)
        return theme.overlay_color('#15171c', '#F7F9FC')

    def paintEvent(self, event):
        if not self._fitted or not self._shown_text:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillPath(self._shape_path, self._backing_color())
        if theme.is_light() and not self.property('overVideo'):
            painter.setPen(QPen(QColor('#D7DDE7'), 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(self._shape_path)
        painter.setPen(self._primary_color())
        painter.setFont(_badge_font())
        painter.drawText(
            QRectF(TEXT_PADDING, 0, self.width() - TEXT_PADDING * 2, BADGE_HEIGHT),
            int(Qt.AlignVCenter | Qt.AlignLeft), self._shown_text)
        painter.end()

    def sizeHint(self) -> QSize:
        return QSize(self.width(), BADGE_HEIGHT)
