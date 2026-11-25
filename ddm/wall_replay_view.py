"""Replace a tile's composer with its replay controls and present the cached media."""
from bisect import bisect_left
import math

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget
from shiboken6 import isValid

from .player import TilePlayer
from .ui import SettingsSlider
from .video_surface import VideoSurface
from .wall_replay_preview import ReplayPreview


def _clock(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    return f'{minutes:02d}:{seconds:02d}'


class TileReplayView(QObject):
    failed = Signal()
    roomChanged = Signal()

    def __init__(self, tile, snapshot, comments, seconds, executable, *, parent):
        super().__init__(parent)
        self.tile = tile
        self.snapshot = snapshot
        self.comments = comments
        self._comment_times = [position for position, _ in comments]
        self._cursor = 0
        self._limit = seconds
        self._pending_seek = None
        self._loaded = False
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
        self.slider = SettingsSlider(self.widget, fixed_width=False)
        self.slider.setAccessibleName('回放时间轴')
        self.slider.setTracking(False)
        self.slider.setEnabled(False)
        self.slider.valueChanged.connect(self.seek)
        self.status = QLabel('载入中…', self.widget, objectName='TileTitle')
        layout.addWidget(self.slider, 1)
        layout.addWidget(self.status)
        self.preview = ReplayPreview(self.slider, snapshot.frame_source, executable)
        self._timer = QTimer(self, interval=100)
        self._timer.timeout.connect(self.update_position)

    def start(self):
        tile = self.tile
        bar = tile.bottom.layout()
        bar.insertWidget(bar.indexOf(tile.status_label) + 1, self.widget, 1)
        tile.bottom.contrast_groups += ((self.widget,),)
        tile.roomChanged.connect(self._check_room)
        self.widget.show()
        self.sync_surface()
        self.surface.show()
        tile.video_danmaku.clear()
        tile.video_danmaku.set_active(True)
        tile.video_danmaku.set_paused(True)
        tile.pause_button.set_paused(True)
        tile.spinner.hide()
        tile.pause_overlay.hide()
        tile.raise_overlays()
        tile._layout_bottom_controls()
        tile.installEventFilter(self)
        self.sync_audio()
        self.player.play(self.snapshot.media_url())
        self.player.set_paused(True)
        self._timer.start()

    def sync_surface(self):
        self.surface.setGeometry(self.tile.video.geometry())
        self.surface.setMask(self.tile.video.mask())
        self.surface.raise_()

    def sync_audio(self):
        self.player.sync_audio(int(self.tile.volume), self.tile.muted, int(self.tile.audio_channel))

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

    def ready_to_play(self):
        return self._loaded

    def toggle_pause(self):
        if not self._loaded:
            return
        if self.player._prop('eof-reached', False):
            self.seek(self.slider.minimum())
            paused = False
        else:
            paused = not self.player.paused
        self.player.set_paused(paused)
        self.tile.pause_button.set_paused(paused)

    def seek(self, position):
        position = min(position, max(0, self.snapshot.duration - .15))
        if self.player.seek_to(position):
            self._pending_seek = position
            self.tile.video_danmaku.clear_comments()

    def update_position(self):
        position, duration = self.player.playback_timing()
        if position is None or not duration:
            return
        start = max(0, math.ceil(duration - self._limit))
        end = max(start, math.floor(duration))
        range_changed = not self._loaded or self.slider.minimum() != start
        if not self.slider.isSliderDown():
            with QSignalBlocker(self.slider):
                self.slider.setRange(start, end)
                self.slider.setValue(int(position))
        if range_changed:
            self._loaded = True
            if position < start:
                self.seek(start)
            else:
                self._cursor = bisect_left(self._comment_times, position)
        if self._pending_seek is not None:
            if self.player._prop('seeking', False) or abs(position - self._pending_seek) > .35:
                return
            self._cursor = bisect_left(self._comment_times, self._pending_seek)
            self._pending_seek = None
        self.slider.setEnabled(end > start)
        self.status.setVisible(self.widget.width() >= 125)
        if not self.slider.isSliderDown():
            self.status.setText(f'{_clock(position - start)} / {_clock(duration - start)}')
        eof = self.player._prop('eof-reached', False)
        paused = self.player.paused or eof or self.player._prop('paused-for-cache', False)
        if self.tile.video_danmaku.paused != paused:
            self.tile.video_danmaku.set_paused(paused)
        if eof:
            self.tile.pause_button.set_paused(True)
        if not paused:
            while self._cursor < len(self.comments) and self.comments[self._cursor][0] <= position:
                self.tile.video_danmaku.add_event(self.comments[self._cursor][1])
                self._cursor += 1

    def stop(self):
        self._timer.stop()
        if isValid(self.preview):
            self.preview.stop()
        if isValid(self.surface):
            self.surface.hide()
        tile = self.tile
        self.player.release()
        if not isValid(tile):
            self.deleteLater()
            return
        tile.removeEventFilter(self)
        tile.roomChanged.disconnect(self._check_room)
        self.surface.deleteLater()
        tile.bottom.contrast_groups = tuple(group for group in tile.bottom.contrast_groups if self.widget not in group)
        tile.bottom.layout().removeWidget(self.widget)
        self.widget.hide()
        self.widget.deleteLater()
        tile.video_danmaku.clear()
        tile.video_danmaku.set_active(tile._player_active)
        tile.set_paused(tile.paused)
        if tile._buffering or tile._connecting:
            tile.spinner.start()
        tile._layout_areas()
        self.deleteLater()
