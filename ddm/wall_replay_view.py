"""Replace a tile's composer with its replay controls and present the cached media."""
from bisect import bisect_left, bisect_right
import math

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QStyle, QStyleOptionSlider, QVBoxLayout, QWidget
from shiboken6 import isValid

from . import motion, theme
from .free_layout_zoom import is_wall_covered
from .playback_controls import ReplayLatestButton, TileButton
from .player import TilePlayer
from .ui import SettingsSlider
from .video_surface import VideoSurface
from .wall_replay_playlist import ReplayPlaylist
from .wall_replay_preview import ReplayPreview
from .wall_replay_settings import DEFAULT_SPEEDS, replay_speeds
from .wall_replay_timeline import format_time


class ReplaySlider(SettingsSlider):
    def event(self, event):
        if event.type() in (QEvent.Hide, QEvent.UngrabMouse) and self.isSliderDown():
            self.setSliderPosition(self.value())
            self.setSliderDown(False)
        return super().event(event)

    def value_at(self, x):
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        size = self.style().pixelMetric(QStyle.PM_SliderLength, option, self)
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(),
            round(x) - size // 2, max(1, self.width() - size), option.upsideDown)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setSliderDown(True)
            self.setSliderPosition(self.value_at(event.position().x()))
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.setSliderPosition(self.value_at(event.position().x()))
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.isSliderDown():
            self.setSliderPosition(self.value_at(event.position().x()))
            self.setSliderDown(False)
            event.accept()
        else:
            super().mouseReleaseEvent(event)


class ReplayScale(QWidget):
    def __init__(self, tile, parent):
        super().__init__(parent)
        self.tile = tile
        self.duration = 0
        self.setFixedHeight(12)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def set_duration(self, seconds):
        if self.duration != seconds:
            self.duration = seconds
            self.update()

    def paintEvent(self, _event):
        if not self.duration:
            return
        painter = QPainter(self)
        color = '#dbe4ed' if self.tile.bottom.property('overVideo') else theme.TEXT2
        painter.setPen(theme.qcolor(color))
        font = painter.font()
        font.setPixelSize(10)
        painter.setFont(font)
        rect = QRect(2, 1, self.width() - 4, 11)
        if self.width() >= 56:
            painter.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, '00:00')
            painter.drawText(rect, Qt.AlignRight | Qt.AlignVCenter, format_time(self.duration))
        if self.width() >= 115:
            painter.drawText(rect, Qt.AlignCenter, format_time(self.duration // 2))
        for x in (2, self.width() // 2, self.width() - 3):
            painter.drawPoint(x, 0)


class TileReplayView(QObject):
    failed = Signal()
    roomChanged = Signal()
    historyChanged = Signal()

    def __init__(self, tile, snapshot, comments, seconds, executable, recorder, *, parent):
        super().__init__(parent)
        self.tile = tile
        self.snapshot = snapshot
        self.comments = comments
        self._comment_times = [position for position, _ in comments]
        self._cursor = 0
        self._comment_through = -1
        self._limit = seconds
        self._recorder = recorder
        self.cache_owner = None
        self._media = None
        self._playlist = None
        self._lease = None
        self._pending_seek = None
        self._seek_started = False
        self._seek_landing = None
        self._resume_after_seek = False
        self._room_id = tile.room.get('room_id')
        self.surface = VideoSurface(tile)
        self.surface.setObjectName('ReplayVideo')
        self.surface.setStyleSheet('#ReplayVideo {background: #000;}')
        self.surface.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.player = TilePlayer(self.surface, self)
        self.player.freeze_watch = False
        self.player.stateChanged.connect(self._state_changed)
        self.widget = QWidget(tile.bottom)
        self.widget.setObjectName('ReplayProgress')
        self.widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout = QHBoxLayout(self.widget)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(8)
        track = QWidget(self.widget)
        track.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        timeline = QVBoxLayout(track)
        timeline.setContentsMargins(0, 0, 0, 0)
        timeline.setSpacing(0)
        self.slider = ReplaySlider(track, fixed_width=False)
        self.slider.setFixedHeight(16)
        self.slider.setAccessibleDescription('拖动时预览，松手后跳转')
        self.slider.setAccessibleName('回放时间轴')
        self.slider.setTracking(False)
        self.slider.setEnabled(False)
        self.slider.valueChanged.connect(self.seek)
        self.scale = ReplayScale(tile, track)
        timeline.addWidget(self.slider)
        timeline.addWidget(self.scale)
        self.status = QLabel(self.widget, objectName='TileTitle')
        self.status.setToolTip('当前可回看的缓存时长')
        self.status.setAccessibleName(self.status.toolTip())
        self.speed_button = TileButton(self.widget)
        self.speed_button.setObjectName('TileCtrl')
        self.speed_button.setProperty('tileButton', True)
        self.speed_button.setProperty('overVideo', bool(tile.bottom.property('overVideo')))
        self.speed_button.setCursor(Qt.PointingHandCursor)
        self.speed_button.setFixedSize(max(48, self.speed_button.fontMetrics().horizontalAdvance('1.75×') + 10), 26)
        self.speed_menu = motion.AnimatedMenu(self.speed_button)
        self.speed_menu.triggered.connect(lambda action: self._set_speed(action.data()))
        self.speed_menu.aboutToHide.connect(lambda: self.speed_button.set_popup_open(False))
        self.speed_button.clicked.connect(self._open_speed_menu)
        self._set_speed(1)
        self.latest = ReplayLatestButton(self.widget)
        self.latest.setProperty('overVideo', bool(tile.bottom.property('overVideo')))
        self.latest.clicked.connect(self.go_latest)
        layout.addWidget(track, 1)
        layout.addWidget(self.status)
        layout.addWidget(self.speed_button)
        layout.addWidget(self.latest)
        self.preview = ReplayPreview(self.slider, tile, lambda position: self.snapshot.frame_source(position), executable)
        self._timer = QTimer(self, interval=100)
        self._timer.timeout.connect(self.update_position)

    def start(self):
        tile = self.tile
        tile.bottom.replay_progress = self.widget
        tile.roomChanged.connect(self._check_room)
        self.widget.show()
        tile._layout_bottom_controls()
        tile.installEventFilter(self)
        self.update_position()
        self._timer.start()

    def sync_surface(self):
        if not self.in_history:
            return
        self.surface.setGeometry(self.tile.video.geometry())
        self.surface.setMask(self.tile.video.mask())
        self.surface.raise_()

    def sync_audio(self):
        if self.in_history:
            tile = self.tile
            self.player.sync_audio(int(tile.volume), tile.muted or is_wall_covered(tile), int(tile.audio_channel))

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Move, QEvent.Resize, QEvent.Hide):
            self.preview.hide()
        return False

    def _check_room(self):
        if self.tile.room.get('room_id') != self._room_id:
            self.roomChanged.emit()

    def _state_changed(self, state):
        if state == 'error':
            self.failed.emit()

    def set_limit(self, seconds):
        self._limit = seconds

    @property
    def in_history(self):
        return self._media is not None

    @property
    def _media_end(self):
        return self._playlist.timeline.end if self._playlist else self._media.end

    def update_timeline(self, snapshot, events):
        self.snapshot = snapshot
        if (self._playlist and self._playlist.live and snapshot.clips
                and snapshot.capture is self._playlist.capture):
            try:
                self._playlist.update(snapshot, bool(self.tile.room.get('live')))
            except (OSError, RuntimeError):
                self.failed.emit()
                return
            if self._recorder is not None:
                previous = self._lease
                self._lease = self._recorder.pin_parts([clip.path for clip in snapshot.clips])
                self._recorder.release_parts(previous)
        self.comments = snapshot.comments(events)
        self._comment_times = [position for position, _ in self.comments]
        self._cursor = bisect_right(self._comment_times, self._comment_through)

    def _open_speed_menu(self):
        self.preview.hide()
        button = self.speed_button
        settings = self.parent().host.settings
        rates = replay_speeds(settings.get('replay_speeds')) or replay_speeds(DEFAULT_SPEEDS)
        self.speed_menu.clear()
        for rate in rates:
            action = self.speed_menu.addAction(f'{rate:g}×')
            action.setData(rate)
            action.setCheckable(True)
            action.setChecked(rate == self._speed)
        size = self.speed_menu.sizeHint()
        target = button.mapToGlobal(QPoint((button.width() - size.width()) // 2, -size.height() - 5))
        button.set_popup_open(True)
        self.speed_menu.popup(target)

    def _set_speed(self, rate):
        self._edge_wait = None
        if self.in_history:
            self.player._set('speed', rate)
        self._speed = rate
        label = f'{rate:g}×'
        self.speed_button.setText(label)
        self.speed_button.setAccessibleName(f'回放倍速 {label}')
        self.speed_button.setToolTip(f'回放倍速 {label}，仅对本格回放生效')
        for action in self.speed_menu.actions():
            action.setChecked(action.data() == rate)

    def toggle_pause(self):
        self._edge_wait = None
        if self._pending_seek is not None:
            self._resume_after_seek = not self._resume_after_seek
            self.tile.pause_button.set_paused(not self._resume_after_seek)
            return
        if (self.player._prop('eof-reached', False) and not self.tile.room.get('live')
                and self.snapshot.end <= self._media_end):
            self.seek(self.slider.minimum())
            self._resume_after_seek = True
            return
        paused = not self.player.paused
        self.player.set_paused(paused)
        self.tile.pause_button.set_paused(paused)

    def seek(self, position):
        if self.tile.room.get('live') and position == self.slider.maximum():
            self._return_to_live()
            return
        self._seek(position)

    def go_latest(self):
        self.preview.hide()
        if self.tile.room.get('live'):
            self._return_to_live()
        else:
            self._seek(self.snapshot.end)

    def _seek(self, position, *, continuous=False):
        self._edge_wait = None
        if not self.snapshot.clips:
            return
        position = max(self.snapshot.start, self.snapshot.end - self._limit,
                       min(position, self.snapshot.end - .15))
        media = self._media
        if self._pending_seek is None:
            self._resume_after_seek = media is None or not self.player.paused
        if not continuous:
            self.tile.video_danmaku.clear_comments()
            self._comment_through = math.nextafter(position, -math.inf)
            self._cursor = bisect_left(self._comment_times, position)
        self._pending_seek = position
        self._seek_started = False
        self._seek_landing = None
        # Keep the original clock origin even as the retained window slides forward.
        if (media is not None and media.start <= position <= self._media_end - .15
                and (position <= media.end - .15 or
                     position - media.start <= (self.player.playback_timing()[1] or 0) - .15)):
            self.player.set_paused(True)
            return
        self._media = self.snapshot
        old_playlist, self._playlist = self._playlist, None
        old_lease = self._lease
        if self._recorder is not None:
            self._lease = self._recorder.pin_parts([clip.path for clip in self._media.clips])
        try:
            options = (f'start={position - self._media.start:.6f}',) if continuous else ()
            if self.cache_owner is not None and self._media.capture is None:
                # Instant recording parts are standalone files, not HLS fragments with an init segment.
                url = self._media.media_url()
            else:
                self._playlist = ReplayPlaylist(self._media, live=bool(self.tile.room.get('live')))
                url = self._playlist.url
            self.player.play(url, profile='replay', options=options)
            self.player._set('speed', self._speed)
            self.player.set_paused(True)
            self._seek_started = continuous
        except (OSError, RuntimeError):
            self.failed.emit()
            return
        finally:
            if old_playlist:
                old_playlist.close()
            if old_lease is not None:
                self._recorder.release_parts(old_lease)
        if media is None:
            tile = self.tile
            tile.video_danmaku.clear()
            tile.video_danmaku.set_active(True)
            tile.video_danmaku.set_paused(True)
            tile.pause_button.set_paused(True)
            tile.spinner.hide()
            tile.pause_overlay.hide()
            self.surface.show()
            tile.raise_overlays()
            self.sync_audio()
            self.historyChanged.emit()

    def _sync_slider(self, position):
        start = max(math.ceil(self.snapshot.start), math.ceil(self.snapshot.end - self._limit))
        end = max(start, math.ceil(self.snapshot.end))
        self.slider.setEnabled(end > start)
        self.latest.setEnabled(self.in_history or (bool(self.snapshot.clips) and not self.tile.room.get('live')))
        width = self.widget.width()
        self.speed_button.setVisible(width >= 100)
        self.status.setVisible(width >= 220)
        retained = min(self._limit, self.snapshot.end - self.snapshot.start)
        self.status.setText(('已缓存 ' if width >= 280 else '') + format_time(retained))
        if not self.slider.isSliderDown():
            with QSignalBlocker(self.slider):
                self.slider.setRange(start, end)
                self.slider.setValue(end if position is None else int(position))
            self.scale.set_duration(end - start)

    def _return_to_live(self):
        self._set_speed(1)
        if self.in_history:
            self.player.stop(keep_core=True)
            self.surface.hide()
            self._media = None
            self._pending_seek = None
            self._resume_after_seek = False
            self._release_lease()
            self._restore_live_tile()
            self.historyChanged.emit()
        self.update_position()

    def _waiting_at_live_edge(self, position, remaining, previous):
        if (not self._playlist or not self._playlist.live or self._playlist.timeline is not self.snapshot
                or not self.snapshot.clips or abs(remaining) > .4 or self.player._prop('seeking', False)):
            return False
        # mpv can be one fragment behind the rolling playlist. Compare the
        # two clocks at the fragment boundary, not at the last decoded frame.
        playable_end = position + remaining
        if min(abs(playable_end - self.snapshot.end), abs(playable_end - self.snapshot.offsets[-1])) > .4:
            return False
        live = self.parent().host.players.get(self.tile)
        if not live or live.paused or live.state != 'playing':
            return False
        live_position = live._prop('time-pos')
        if live_position is None:
            return False
        self._edge_wait = (position, live.play_session, live_position)
        return (previous is not None and previous[0] == position
                and previous[1] == live.play_session and previous[2] < live_position)

    def update_position(self):
        previous_wait, self._edge_wait = self._edge_wait, None
        if not self.in_history:
            self._sync_slider(None)
            return
        if self._playlist and self._playlist.live and self.tile.room.get('live') is False:
            self._playlist.update(self._playlist.timeline, False)
        capture = self._media.capture
        if capture is not None and capture.history_missed(self.player.url) and self.snapshot.clips:
            self._media = None
            self._seek(self.snapshot.start)
            return
        local, duration = self.player.playback_timing()
        if local is None or not duration:
            self._sync_slider(self._pending_seek)
            return
        position = self._media.start + local
        if self._pending_seek is not None:
            target = min(self._pending_seek - self._media.start, max(0, duration - .15))
            if not self._seek_started:
                self._seek_started = self.player.seek_to(target)
                return
            if self.player._prop('seeking', False):
                self._seek_landing = None
                return
            if abs(local - target) > .35:
                # mpv can settle beyond an audio-only lead-in. Require a stable
                # paused frame in that same input's first segment.
                if self._seek_landing != local:
                    self._seek_landing = local
                    return
                if not self._media.in_input_lead_in(self._media.start + target, position):
                    return
            self._pending_seek = None
            if self._resume_after_seek:
                self._resume_after_seek = False
                self.player.set_paused(False)
        if position < max(self.snapshot.start, self.snapshot.end - self._limit) - .35:
            self._seek(max(self.snapshot.start, self.snapshot.end - self._limit))
            return
        self._sync_slider(position)
        waiting = self.player._prop('paused-for-cache', False)
        if (not self.player.paused and self._speed > 1 and self.tile.room.get('live')
                and not self.slider.isSliderDown()):
            if (self.snapshot.end - position <= .4
                    or waiting and self._waiting_at_live_edge(position, duration - local, previous_wait)):
                self._return_to_live()
                return
        eof = self.player._prop('eof-reached', False)
        if eof and not self.player.paused:
            if self.snapshot.end > self._media_end + .15:
                self._seek(self._media_end, continuous=True)
                return
            if self.tile.room.get('live'):
                self._return_to_live()
                return
            self.player.set_paused(True)
        if self.tile.pause_button.paused != (self.player.paused or eof):
            self.tile.pause_button.set_paused(self.player.paused or eof)
        paused = self.player.paused or eof or waiting
        if self.tile.video_danmaku.paused != paused:
            self.tile.video_danmaku.set_paused(paused)
        if not paused:
            while self._cursor < len(self.comments) and self.comments[self._cursor][0] <= position:
                self.tile.video_danmaku.add_event(self.comments[self._cursor][1])
                self._cursor += 1
            self._comment_through = max(self._comment_through, position)

    def _release_lease(self):
        if self._playlist:
            self._playlist.close()
            self._playlist = None
        if self.snapshot.capture is not None:
            self.snapshot.capture.clear_history()
        if self._lease is not None:
            self._recorder.release_parts(self._lease)
            self._lease = None

    def _restore_live_tile(self):
        tile = self.tile
        tile.video_danmaku.clear()
        tile.video_danmaku.set_active(tile._player_active)
        tile.set_paused(tile.paused)
        if tile._buffering or tile._connecting:
            tile.spinner.start()
        tile._layout_areas()

    def stop(self):
        self._timer.stop()
        if isValid(self.speed_menu):
            self.speed_menu.hide()
        if isValid(self.preview):
            self.preview.stop()
        if isValid(self.surface):
            self.surface.hide()
        tile = self.tile
        self.player.release()
        self._release_lease()
        if not isValid(tile):
            self.deleteLater()
            return
        tile.removeEventFilter(self)
        tile.roomChanged.disconnect(self._check_room)
        self.surface.deleteLater()
        tile.bottom.replay_progress = None
        tile.bottom.layout().removeWidget(self.widget)
        self.widget.hide()
        self.widget.deleteLater()
        if self.in_history:
            self._restore_live_tile()
        else:
            tile._layout_bottom_controls()
        self.deleteLater()
