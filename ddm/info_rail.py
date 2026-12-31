"""One native room header with independently clickable Qt sections."""
from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication

from . import theme
from .badge_surface import BadgeSurface
from .bili_intimacy_bar import ROW_GAP
from .corner_geometry import continuous_path
from .ui.optical_text import ink_offset
from .playback_badges import (
    BADGE_HEIGHT, StreamBadge, TimeBadge, TitleBadge, _TopBadge, _badge_font, _top_badge_color,
)


def _aligned_width(width):
    # Keep the section clips on device pixels at Windows' common DPI scales.
    return (width + 3) // 4 * 4


def _draw_dot(painter, x, color):
    painter.setPen(Qt.NoPen)
    painter.setBrush(color)
    painter.drawEllipse(QPointF(x, BADGE_HEIGHT / 2), 4, 4)


def _draw_readout(painter, rect, text):
    # Use one baseline for all numeric values, including elapsed time.
    sample = '0123456789' if text[:1].isdigit() else text
    _, dy = ink_offset(painter.font(), sample, painter.device().devicePixelRatioF())
    painter.drawText(QRectF(rect).translated(0, dy), Qt.AlignVCenter | Qt.AlignLeft, text)


class _RailSection:
    """Qt owns hit testing. The parent uploads every section in one bitmap."""
    ends = (True, True)

    def _native_surface(self):
        return self.parentWidget()

    def join(self, first, last):
        if self.ends != (first, last):
            self.ends = first, last
            self.update()

    @property
    def badge_path(self):
        # Let the surface clip the shared background. Antialiasing the join
        # as a path edge too leaves a dark pixel at a half-pixel origin.
        rect = QRectF(self.rect())
        if theme.is_light() and not self.property('transparentPlaybackBadge'):
            rect.adjust(.5, .5, -.5, -.5)
        first, last = self.ends
        rect.adjust(0 if first else -BADGE_HEIGHT, 0, 0 if last else BADGE_HEIGHT, 0)
        return continuous_path(rect, rect.height() / 2)

    @property
    def danmaku_mask_path(self):
        clip = QPainterPath()
        clip.addRect(QRectF(self.rect()))
        return self.badge_path.intersected(clip)

    def danmaku_mask_key(self):
        return self.ends, super().danmaku_mask_key()


class _Status(_RailSection, StreamBadge):
    clock = False
    dot_only = False
    _compact = False

    def configure(self, clock, dot_only, compact):
        if (clock, dot_only, compact) != (self.clock, self.dot_only, self._compact):
            self.clock, self.dot_only, self._compact = clock, dot_only, compact
            self._rebuild()
            self.update()

    def measure(self, clock, compact):
        metrics = QFontMetrics(_badge_font())
        x = 0 if clock else 21 + metrics.horizontalAdvance(self._text())
        if self.live and self.viewers and not compact:
            start = x + (10 if x else 0)
            return _aligned_width(start + 16 + metrics.horizontalAdvance(self.viewers) + 10), start
        return _aligned_width(x + 10), 0

    def full_width(self):
        return self.measure(self.clock, False)[0]

    def _rebuild(self):
        width, start = (BADGE_HEIGHT, 0) if self.dot_only else self.measure(self.clock, self._compact)
        self.viewers_rect = (QRect(start, 0, width - start, BADGE_HEIGHT)
                             if not self.dot_only and self.live and self.viewers
                             and not self._compact else QRect())
        self.resize(width, BADGE_HEIGHT)
        self.refresh_theme()

    def paint_badge(self, painter):
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillPath(self.badge_path, self._backing_color())
        color = _top_badge_color(self, '#fb7299', '#B93665') if self.live else QColor('#939ba5')
        painter.setFont(_badge_font())
        if not self.clock:
            _draw_dot(painter, 12, color)
            if not self.dot_only:
                painter.setPen(color)
                _draw_readout(painter, self.rect().adjusted(21, 0, 0, 0), self._text())
        if not self.viewers_rect.isEmpty():
            x = self.viewers_rect.x()
            # Between the clock and title, share the trailing gap with the
            # leading edge. Keep the icon fixed when the viewer count changes.
            if self.clock and not self.ends[1]:
                x += 3
            fg = _top_badge_color(self, '#eef1f5', '#202630')
            painter.setPen(QPen(fg, 1.3, Qt.SolidLine, Qt.RoundCap))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QPointF(x + 6, 9), 2.6, 2.6)
            painter.drawArc(QRectF(x + 1, 13, 10, 8), 0, 180 * 16)
            _draw_readout(painter, QRect(x + 16, 0, self.width() - x - 16, BADGE_HEIGHT), self.viewers)

    def danmaku_mask_key(self):
        return self.clock, self.dot_only, self.viewers_rect.getRect(), super().danmaku_mask_key()


class _Clock(_RailSection, TimeBadge):
    def _rebuild(self):
        width = QFontMetrics(_badge_font()).horizontalAdvance(self.text or '0:00:00') + 30
        self.resize(_aligned_width(width), BADGE_HEIGHT)
        self.refresh_theme()

    def paint_badge(self, painter):
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillPath(self.badge_path, self._backing_color())
        _draw_dot(painter, 12, _top_badge_color(self, '#fb7299', '#B93665'))
        painter.setPen(_top_badge_color(self, '#eef1f5', '#202630'))
        painter.setFont(_badge_font())
        _draw_readout(painter, self.rect().adjusted(21, 0, 0, 0), self.text)


class _Title(_RailSection, TitleBadge):
    transparent_backing = theme.VIDEO_CONTROL_BACKING

    def _fit_width(self, width):
        return min(self._max_width // 4 * 4, _aligned_width(max(60, width)))


class _Medal(_RailSection, _TopBadge):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self._mask_path = QPainterPath()
        self.medal = {}
        self.hide()

    def set_medal(self, medal):
        if medal == self.medal:
            return False
        self.medal = dict(medal)
        if medal:
            from .medal_chip import chip_width
            self.resize(chip_width(medal) + 12, BADGE_HEIGHT)
            self.setToolTip('查看粉丝牌详情')
        self.update()
        return True

    def paint_badge(self, painter):
        from .medal_chip import paint_medal_chip
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillPath(self.badge_path, self._backing_color())
        if self.medal:
            paint_medal_chip(painter, self.rect().adjusted(4, 2, -8, -2), self.medal)

    def danmaku_mask_key(self):
        return (self.ends, self.medal.get('name'), self.medal.get('level'),
                self.medal.get('lighted'), self.medal.get('guard'))


class InfoRail(BadgeSurface):
    audienceRequested = Signal()
    medalRequested = Signal()

    def __init__(self, tile):
        super().__init__(tile)
        self.tile = tile
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.hide()
        self.status = _Status(self)
        self.clock = _Clock(self)
        self.title = _Title(self)
        self.medal = _Medal(self)
        self.sections = self.status, self.clock, self.title, self.medal
        self.collapsed = False
        self.expanded = False
        self._pressed = None
        for widget in self.sections:
            widget.hide()
            widget.installEventFilter(self)
            if widget is not self.title:
                widget.setCursor(Qt.PointingHandCursor)
        tile.roomChanged.connect(self.reset)
        self._typography = theme.FONT_FAMILY, theme.FONT_CONTROL
        theme.signals().changed.connect(self._sync_typography)

    def _sync_typography(self):
        typography = theme.FONT_FAMILY, theme.FONT_CONTROL
        if typography == self._typography:
            return
        self._typography = typography
        # Refit unchanged text before painting it in a different font size.
        for part in (self.clock, self.status, self.title):
            part._rebuild()
        if self.tile._overlay_visible:
            self.tile.presentation_control.layout_status_badges()
            self.tile._update_quick_danmaku_mask()

    def _layered(self):
        return QApplication.platformName() == 'windows' and self.testAttribute(Qt.WA_NativeWindow)

    def paintEvent(self, event):
        # Qt draws the children itself for snapshots and non-Windows surfaces.
        if self._layered():
            self._schedule_layered_paint()

    def _render_layered(self, painter):
        for part in self.sections:
            if part.isVisible():
                painter.save()
                painter.translate(part.pos())
                painter.setClipRect(part.rect(), Qt.IntersectClip)
                part._render_badge(painter)
                painter.restore()

    def reset(self):
        self.collapsed = self.expanded = False
        self._pressed = None
        self.medal.set_medal({})

    def _action(self, widget, pos):
        if widget is self.medal:
            return 'medal' if widget.rect().adjusted(4, 2, -8, -2).contains(pos) else ''
        if widget is self.status and self.status.viewers_rect.contains(pos):
            return 'audience'
        if widget is self.clock or widget is self.status:
            if not self.status.dot_only and (pos.x() < 4 or pos.x() >= widget.width() - 6):
                return ''
            return 'toggle'
        return ''

    def eventFilter(self, widget, event):
        kind = event.type()
        if kind not in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick):
            return False
        if event.button() != Qt.LeftButton:
            return False
        pos = event.position().toPoint()
        action = self._action(widget, pos)
        if kind == QEvent.MouseButtonPress:
            self._pressed = (widget, action)
        elif kind == QEvent.MouseButtonRelease:
            pressed, self._pressed = self._pressed, None
            if widget.rect().contains(pos) and pressed == (widget, action):
                if action == 'medal':
                    self.medalRequested.emit()
                elif action == 'audience':
                    self.audienceRequested.emit()
                elif action == 'toggle':
                    self.expanded = self.status.dot_only
                    self.collapsed = not self.expanded
                    self.tile.presentation_control.layout_status_badges()
                    if self.isVisible() and self._layered():
                        self._paint_layered()
                    self.tile._update_quick_danmaku_mask()
        return True

    def relayout(self):
        if self.tile._overlay_visible:
            self.tile.presentation_control.layout_status_badges()
            self.tile.raise_overlays()

    def arrange(self, controls):
        tile = self.tile
        video = tile.video.geometry()
        origin = video.topLeft() if tile.property('videoAdapted') else tile.rect().topLeft()
        x, y = 10, 8
        width = video.width() - 20
        first = min(width, controls.x() - origin.x() - x - 8)
        status, clock, title, medal = self.sections
        if (not tile._overlay_visible or tile.property('pictureInPicture')
                or not tile.room.get('room_id') or width < BADGE_HEIGHT or video.height() < y + BADGE_HEIGHT):
            self.hide()
            for widget in self.sections:
                widget.hide()
            self.expanded = False
            return origin.y() + y

        # Expanding a narrow tile borrows a row beneath the fixed top controls.
        narrow = width < 220 or first < 74
        if (first < BADGE_HEIGHT or (self.expanded and first < 150)) and video.height() >= 66:
            y += BADGE_HEIGHT + ROW_GAP
            first = width
        if first < BADGE_HEIGHT:
            self.hide()
            for widget in self.sections:
                widget.hide()
            return origin.y() + y
        timed = tile._elapsed_visible()
        clock_width = clock.width() if timed else 0
        viewers = bool(status.viewers and status.live)
        # Measure without resizing the visible dot on every elapsed-time tick.
        compact = clock_width + status.measure(timed, False)[0] > first
        wanted = clock_width if timed else status.measure(False, compact)[0]
        if self.collapsed or wanted > first or (narrow and not self.expanded):
            status.configure(False, True, False)
            rows = [[status]]
        else:
            status.configure(timed, False, compact)
            row = [clock] if timed else []
            if not timed or (viewers and not compact):
                row.append(status)
            rows = [row]
            left = first - sum(w.width() for w in row)
            has_medal = bool(medal.medal)
            has_title = bool(title.uname or title.title)
            minimum = (medal.width() if has_medal else 0) + (82 if has_title else 0)
            stacked = ((video.width() < 420 or left < minimum)
                       and video.height() >= y + BADGE_HEIGHT * 2 + ROW_GAP)
            details = [] if stacked else row
            space = width if stacked else left
            if has_medal and medal.width() <= space:
                space -= medal.width()
            else:
                has_medal = False
            if has_title and space >= 60:
                title.set_max_width(space)
                details.append(title)
            if has_medal:
                details.append(medal)
            if stacked and details:
                rows.append(details)

        shown = set()
        right = 0
        for index, row in enumerate(rows):
            left = x
            for i, widget in enumerate(row):
                widget.join(i == 0, i == len(row) - 1)
                widget.move(left, y + index * (BADGE_HEIGHT + ROW_GAP))
                widget.show()
                shown.add(widget)
                left += widget.width()
            right = max(right, left)
        for widget in self.sections:
            if widget not in shown:
                widget.hide()
        last_y = y + (len(rows) - 1) * (BADGE_HEIGHT + ROW_GAP)
        bottom = last_y + BADGE_HEIGHT
        # Keep the native bounds stable when folding. The new bitmap clears
        # all old text in the same upload that draws the stationary dot.
        if status.dot_only and self.isVisible():
            right = max(right, min(self.width(), video.width()))
            bottom = max(bottom, min(self.height(), video.height()))
        self.setGeometry(origin.x(), origin.y(), right, bottom)
        self.show()
        return origin.y() + last_y
