"""Opt-in room selection and the independent replay timeline for one wall room."""
import math

from PySide6.QtCore import QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QScrollArea,
                               QSpinBox, QVBoxLayout, QWidget)

from .player import TilePlayer
from .ui import ActionButton, SettingsSlider, StepperControl, page_header
from .video_surface import VideoSurface


class ReplaySelection(QDialog):
    def __init__(self, parent, rooms, selected, minutes):
        super().__init__(parent)
        self.setWindowTitle('直播回放')
        self.resize(420, 360)
        outer = QVBoxLayout(self)
        outer.addLayout(page_header('直播回放', '勾选要缓存的直播，确认后开始。每路使用自己的回放时间轴。'))
        scroll = QScrollArea(self, widgetResizable=True)
        items = QWidget(scroll)
        layout = QVBoxLayout(items)
        self.checks = {}
        for room_id, name in rooms.items():
            check = QCheckBox(str(name).replace('&', '&&'), items)
            check.setChecked(room_id in selected)
            check.setToolTip(f'房间号 {room_id}')
            layout.addWidget(check)
            self.checks[room_id] = check
        if not rooms:
            layout.addWidget(QLabel('当前画面墙没有开播的直播间'))
        layout.addStretch(1)
        scroll.setWidget(items)
        outer.addWidget(scroll, 1)

        duration = QHBoxLayout()
        text = QLabel('每路缓存时长')
        duration.addWidget(text, 1)
        self.minutes = QSpinBox()
        self.minutes.setRange(1, 60)
        self.minutes.setValue(minutes)
        self.minutes.setAccessibleName('每路缓存时长')
        text.setBuddy(self.minutes)
        duration.addWidget(StepperControl(self.minutes))
        duration.addWidget(QLabel('分钟'))
        outer.addLayout(duration)
        hint = QLabel('确认后，在直播格右键选择「回看这路直播」。每路会额外拉取一个直播流到临时目录。'
                      '取消勾选或将主播下墙会清理缓存。',
                      wordWrap=True, objectName='SettingsHint')
        outer.addWidget(hint)
        controls = QHBoxLayout()
        controls.addStretch()
        cancel = ActionButton('取消', self)
        confirm = ActionButton('确认', self)
        confirm.setDefault(True)
        cancel.clicked.connect(self.reject)
        confirm.clicked.connect(self.accept)
        controls.addWidget(cancel)
        controls.addWidget(confirm)
        outer.addLayout(controls)

    def selected_rooms(self):
        return tuple(room_id for room_id, check in self.checks.items() if check.isChecked())


def _media_url(parts):
    # mpv's EDL escapes a path by its UTF-8 byte length, including commas and semicolons.
    paths = [part.as_posix() for part in parts]
    return 'edl://' + ';'.join(f'%{len(path.encode("utf-8"))}%{path}' for path in paths)


def _clock(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    return f'{minutes:02d}:{seconds:02d}'


class TileReplayDialog(QDialog):
    refreshRequested = Signal()

    def __init__(self, parent, name, volume):
        super().__init__(parent)
        self.setWindowTitle(f'直播回放 · {name}')
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(720, 465)
        layout = QVBoxLayout(self)
        self.video = VideoSurface(self)
        self.video.setObjectName('TileVideo')
        self.video.setStyleSheet('#TileVideo {background: #000;}')
        self.video.setMinimumHeight(180)
        layout.addWidget(self.video, 1)
        self.player = TilePlayer(self.video, self)
        self.player.freeze_watch = False
        self.player.set_volume(volume)
        self.parts = ()
        self._limit_seconds = 0
        self._seeking_start = False

        time_row = QHBoxLayout()
        self.timeline = SettingsSlider(self, fixed_width=False)
        self.timeline.setAccessibleName('回放时间轴')
        self.timeline.setTracking(False)
        self.timeline.setEnabled(False)
        self.timeline.valueChanged.connect(self._seek)
        self.status = QLabel('正在载入回放…', self, objectName='SettingsHint')
        time_row.addWidget(self.timeline, 1)
        time_row.addWidget(self.status)
        layout.addLayout(time_row)
        buttons = QHBoxLayout()
        self.pause = ActionButton('播放', self)
        self.pause.clicked.connect(self._toggle_pause)
        self.pause.setEnabled(False)
        buttons.addWidget(self.pause)
        mute = ActionButton('静音', self)
        mute.setCheckable(True)
        mute.toggled.connect(self.player.set_muted)
        buttons.addWidget(mute)
        buttons.addStretch()
        refresh = ActionButton('更新缓存', self)
        refresh.clicked.connect(self.refreshRequested.emit)
        buttons.addWidget(refresh)
        live = ActionButton('返回直播', self)
        live.clicked.connect(self.close)
        buttons.addWidget(live)
        layout.addLayout(buttons)
        self._timer = QTimer(self, interval=200)
        self._timer.timeout.connect(self._update_time)

    def load(self, parts, limit_seconds):
        self._limit_seconds = limit_seconds
        self.parts = ()
        self._timer.stop()
        self.timeline.setEnabled(False)
        self.pause.setEnabled(False)
        self.pause.setText('播放')
        self.status.setText('正在载入回放…')
        self.player.play(_media_url(parts))
        self.player.set_paused(True)
        self.parts = parts
        self._seeking_start = True
        self._timer.start()

    @property
    def ready_to_play(self):
        return bool(self.parts) and self.pause.isEnabled() and self.player.state not in ('error', 'frozen')

    def set_limit(self, seconds):
        if seconds != self._limit_seconds:
            self._limit_seconds = seconds
            position, duration = self.player.playback_timing()
            if duration and position is not None and position < duration - seconds:
                self.player.seek_to(math.ceil(duration - seconds))

    def _update_time(self):
        position, duration = self.player.playback_timing()
        if not duration or position is None:
            if self.player.state in ('error', 'frozen'):
                self.status.setText('无法播放这段回放')
            return
        start = max(0, math.ceil(duration - self._limit_seconds))
        end = max(start, math.floor(duration))
        if self._seeking_start:
            self._seeking_start = False
            if start:
                self.player.seek_to(start)
        self.timeline.setEnabled(end > start)
        self.pause.setEnabled(True)
        if not self.timeline.isSliderDown():
            with QSignalBlocker(self.timeline):
                self.timeline.setRange(start, end)
                self.timeline.setValue(int(position))
            self.status.setText(f'{_clock(position - start)} / {_clock(duration - start)}')

    def _toggle_pause(self):
        self.player.set_paused(not self.player.paused)
        self.pause.setText('播放' if self.player.paused else '暂停')

    def _seek(self, position):
        _current, duration = self.player.playback_timing()
        if duration:
            self.player.seek_to(min(position, max(0, duration - .1)))

    def done(self, result):
        self._timer.stop()
        self.player.release()
        super().done(result)
