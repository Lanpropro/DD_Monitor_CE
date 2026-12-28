"""Opt-in rolling replay caches, owned by the room while it is on the wall."""
from collections import deque
from dataclasses import dataclass, field
from tempfile import TemporaryDirectory
import time

from PySide6.QtCore import QObject, QSize, QTimer
from PySide6.QtWidgets import QDialog
from shiboken6 import isValid

from .danmaku_sources import is_live_danmaku_source
from .free_layout_zoom import is_wall_covered
from .recording import RecordingManager, RecordingSession, ffmpeg_path
from .recording_memory import SharedReplay
from .streamer_defaults import monitors_live
from .toolbar_panel import ToolbarPanel
from .wall_replay_dialog import ReplaySelection
from .wall_replay_settings import MAX_MINUTES, cache_minutes, use_memory
from .wall_replay_timeline import ReplayTimeline, completed_clips, replay_index_path
from .wall_replay_view import TileReplayView


@dataclass(eq=False)
class _ReplaySource:
    room: dict
    minutes: int
    stream_url: str = ''
    stream_codec: str = ''
    stream_headers: dict = field(default_factory=dict)
    comments: deque = field(default_factory=deque)
    from_history: bool = False

    def isVisible(self):
        # A selected room can remain on the wall in a temporarily hidden layout.
        return True


class _ReplaySession(RecordingSession):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.segment_seconds = 4
        self.settings['recording_replay_minutes'] = self.tile.minutes

    def parts_directory(self):
        return self.folder / self.session_id

    def segment_options(self, pattern):
        index = replay_index_path(pattern)
        args = ['-map', '0:v:0', '-map', '0:a:0?', '-c', 'copy', '-f', 'hls',
                '-hls_time', str(self.segment_seconds), '-hls_flags', 'temp_file+independent_segments',
                '-hls_list_size', str(MAX_MINUTES * 60 // self.segment_seconds + 12)]
        if pattern.suffix == '.mp4':  # AV1 cannot be carried as video in MPEG-TS.
            args += ['-hls_segment_type', 'fmp4', '-hls_fmp4_init_filename', index.with_suffix('.init.mp4').name]
        return args + ['-hls_segment_filename', pattern.as_posix(), index.as_posix()]

    def finished_parts(self):
        # HLS publishes with a rename. The last visible segment is already complete.
        return [part for part in self.parts + self.active_parts() if part.is_file()]


class _ReplayRecorder(RecordingManager):
    retain_cache_at_eof = True

    def _continue(self, session, url, headers):
        if not url:
            session.retry_at = 0.0  # Leave the cached preview available while the room is offline.
            return
        super()._continue(session, url, headers)

    def _finalize(self, session, *, save_replay=True):
        super()._finalize(session, save_replay=False)
        directory = session.parts_directory()
        for item in directory.iterdir() if directory.is_dir() else ():
            if item.suffix in ('.log', '.m3u8', '.tmp') or item.name.endswith('.init.mp4'):
                item.unlink(missing_ok=True)
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()


class WallReplay(QObject):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        ui = host.state.get('ui') or {}
        saved = ui.get('wall_replay_minutes')
        self.durations = {key: cache_minutes(value) for key, value in saved.items()
                          if isinstance(key, str) and key} if isinstance(saved, dict) else {}
        options = ui.get('wall_replay_options')
        options = options if isinstance(options, dict) else {}
        self.individual = options.get('individual') is True
        self.shared_minutes = cache_minutes(options.get('shared_minutes'))
        size = options.get('picker_size')
        self.picker_size = (tuple(size) if isinstance(size, (tuple, list)) and len(size) == 2
                            and all(type(value) is int and 0 < value <= 32767 for value in size) else None)
        self.dialog = None
        self.sources = {}
        self._locked_history = {}
        self.auto_history = {}
        self.auto_instant = {}
        self._manual_history = {}
        self._live_starts = {}
        self.stopped_history = set()
        self.stopped_instant = set()
        self._reviews = {}
        self._buttons = set()
        self._muted_players = {}
        self.memory = SharedReplay(self)
        self._ram = use_memory(host.settings)
        self.recorder = None
        self._directory = None
        self._timer = QTimer(self, interval=500)
        self._timer.timeout.connect(self.sync)

    def _wall_rooms(self):
        return {str(tile.room['room_id']): tile for tile in self.host.wall.tiles
                if tile.room.get('room_id') and not tile.property('pictureInPictureTemporary')}

    def is_selected(self, tile):
        room_id = str(tile.room.get('room_id') or '')
        return tile in self.host.wall.tiles and (room_id in self.sources or room_id in self._reviews)

    def _choices(self):
        return {room_id: tile for room_id, tile in self._wall_rooms().items()
                if room_id in self.sources or tile.room.get('live')}

    def chat_rooms(self):
        return (room_id for room_id, source in self.sources.items() if is_live_danmaku_source(source.room))

    def record_comment(self, room_id, event):
        if (source := self.sources.get(room_id)) is not None:
            now = time.time()
            source.comments.append((now, dict(event)))
            self._trim_comments(source, now)

    def _trim_comments(self, source, now):
        cutoff = now - (source.minutes * 60 + 30)
        while source.comments and source.comments[0][0] < cutoff:
            source.comments.popleft()

    def choose(self):
        if self.dialog is not None:
            self.dialog.reject()
            return
        sidebar = self.host.sidebar
        anchor = sidebar.replay_button
        if not anchor.isVisible():
            return
        dialog = self.dialog = ReplaySelection(self.host, self._choices(), self.sources, self.durations,
                                               individual=self.individual, shared_minutes=self.shared_minutes,
                                               automatic=self.auto_history, locked=self._locked_history)
        dialog.finished.connect(self._finish_selection)
        panel = ToolbarPanel(dialog, self.host, anchor, below=sidebar.side == 'top',
                             preferred_size=QSize(*self.picker_size) if self.picker_size else dialog.COMPACT_SIZE,
                             remember_size=self._remember_picker_size)
        if panel.attach():
            dialog.show()
            dialog.activateWindow()

    def _refresh_selection(self, previous):
        # A room can go live while the picker is open. Keep other unsaved choices.
        old = self.dialog
        old.reject()
        self.choose()
        current = self.dialog
        if current is None:
            return
        current.individual.setChecked(old.individual.isChecked())
        current.shared_minutes.setValue(old.shared_minutes.value())
        for key in old.checks.keys() & current.checks.keys():
            if previous.get(key) == self.auto_history.get(key):
                current.checks[key].setChecked(old.checks[key].isChecked())
                if key not in self._locked_history:
                    current.minutes[key].setValue(old.minutes[key].value())

    def _finish_selection(self, result):
        dialog, self.dialog = self.dialog, None
        dialog.deleteLater()
        if result == QDialog.Accepted:
            self.individual = dialog.individual.isChecked()
            self.shared_minutes = dialog.shared_minutes.value()
            self.configure(dialog.selected_durations(), remember_room_durations=self.individual)
            self.host._save_timer.start()

    def _remember_picker_size(self, size):
        self.picker_size = size.toTuple()
        self.host._save_timer.start()

    def options_state(self):
        return dict(individual=self.individual, shared_minutes=self.shared_minutes, picker_size=self.picker_size)

    def configure(self, durations, *, remember_room_durations=True):
        self.sync_storage()
        rooms = self._wall_rooms()
        selected = {key: cache_minutes(value) for key, value in durations.items()
                    if key in rooms and (key in self.sources or rooms[key].room.get('live'))}
        self.stopped_history.update(self.auto_history.keys() - selected.keys())
        self.stopped_history.difference_update(selected)
        updated = {key: value for key, value in selected.items() if key not in self._locked_history}
        if remember_room_durations and any(self.durations.get(key) != value for key, value in updated.items()):
            self.durations.update(updated)
            self.host._save_timer.start()
        # Confirming automatic rows must not turn them into permanent manual requests.
        self._manual_history = {key: updated.get(key, self._manual_history.get(key, value))
                                for key, value in selected.items()
                                if key not in self.auto_history or key in self._manual_history}
        for key in selected:
            self.memory.failed.pop(key, None)
        self.sync()

    def instant_minutes(self, room):
        return self.auto_instant.get(room, cache_minutes(self.host.settings.get('recording_replay_minutes')))

    def instant_targets(self, rooms):
        return {key for key in self.auto_instant if key not in self.stopped_instant
                and not self.recording_supplies_replay(rooms[key])
                and self.host._replay_suppressed.get(rooms[key]) != key}

    def recording_supplies_replay(self, tile):
        session = self.host.recorder.sessions.get(tile)
        if session is not None:
            return session.supports_replay
        return tile in self.host._pending_capture and self.host.recorder.supports_replay

    def _sync_profiles(self, rooms):
        profiles = self.host.settings.get('streamer_defaults')
        instant, history = {}, {}
        self._locked_history = {}
        for key, tile in rooms.items():
            started = tile.room.get('live_start_ts')
            offline = not tile.room.get('live') and tile.room.get('live_known', True)
            if offline or (started and self._live_starts.get(key, started) != started):
                self.stopped_history.discard(key)
                self.stopped_instant.discard(key)
                if self.host._replay_suppressed.get(tile) == key:
                    self.host._replay_suppressed.pop(tile)
            if offline:
                self._live_starts.pop(key, None)
                continue
            if not tile.room.get('live') and key not in self.auto_instant and key not in self.auto_history:
                continue
            profile = profiles.get(key) if isinstance(profiles, dict) else None
            if not isinstance(profile, dict) or not monitors_live(profile):
                continue
            mode = profile.get('auto_cache')
            if mode and started:
                self._live_starts[key] = started
            if mode in ('instant', 'both'):
                instant[key] = cache_minutes(profile.get('instant_minutes',
                                                         self.host.settings.get('recording_replay_minutes')))
            if mode == 'both':
                history[key] = instant[key]
            elif mode == 'history':
                default = self.durations.get(key, self.shared_minutes) if self.individual else self.shared_minutes
                history[key] = cache_minutes(profile.get('history_minutes', default))
            if mode == 'both' or (mode == 'history' and profile.get('history_minutes')):
                self._locked_history[key] = history[key]
        self.auto_instant = instant
        self.auto_history = history

    def _apply_history(self, rooms):
        for key in self._manual_history.keys() - rooms.keys():
            del self._manual_history[key]
        selected = self._manual_history.copy()
        selected.update((key, value) for key, value in self.auto_history.items()
                        if key not in self.stopped_history)
        # Plugins can expose an existing instant cache as a review source. Its
        # owner refreshes it in memory.sync(); do not close that view every tick.
        history = {key: source.minutes for key, source in self.sources.items()
                   if source.from_history or key not in rooms or key not in self.memory.instant}
        if selected == history:
            return
        if selected.keys() - self.sources.keys() and self.recorder is None:
            if not ffmpeg_path(self.host.settings):
                self.host._record_notice('找不到 FFmpeg，无法开启直播回放缓存。', {})
                return
            if not self._ram and not self._open_disk():
                return
        for room_id in history.keys() - selected.keys():
            self._remove(room_id)
        for room_id, minutes in selected.items():
            if room_id in history and history[room_id] == minutes:
                continue
            tile = rooms[room_id]
            if room_id not in history:
                self.sources[room_id] = _ReplaySource(dict(tile.room), minutes, from_history=True)
            source = self.sources[room_id]
            source.minutes = minutes
            self._trim_comments(source, time.time())
            if view := self._reviews.get(room_id):
                view.set_limit(minutes * 60)
            if self._ram:
                continue
            session = self.recorder.sessions.get(source)
            if session is not None:
                session.settings["recording_replay_minutes"] = minutes
                session.pruned_at = 0
            else:
                source.stream_url = ""

    def _open_disk(self):
        try:
            self._directory = TemporaryDirectory(prefix='ddm-wall-replay-')
        except OSError as error:
            self.host._record_notice(f'无法创建回放缓存目录：{error}', {})
            return False
        settings = dict(self.host.settings, recording_dir=self._directory.name,
                        recording_codec='copy', recording_format='ts')
        self.recorder = _ReplayRecorder(settings, self)
        self.recorder.session_factory = _ReplaySession
        self.recorder.noticeWithRoom.connect(self.host._record_notice)
        return True

    def _close_disk(self):
        if self.recorder is not None:
            self.recorder.shutdown()
            self._directory.cleanup()
            self.recorder = None

    def sync_storage(self):
        ram = use_memory(self.host.settings)
        if self._ram == ram:
            return
        for room in tuple(self._reviews):
            self._close_review(room)
        self.memory.clear()
        self._close_disk()
        self._ram = ram
        for source in self.sources.values():
            source.stream_url = ''
            source.comments.clear()
        if self.sources and not ram and not self._open_disk():
            self.sources.clear()
        for tile in self.host.wall.tiles:
            self.host.capture_control.sync_tile_recording(tile)

    def sync(self, *, sync_disk=False):
        if self.host._closing:
            return
        self.sync_storage()
        rooms = self._wall_rooms()
        pip = self.host.picture_in_picture
        moved = pip.moved_room_ids
        previous = self.auto_instant
        previous_history = self.auto_history
        self._sync_profiles({key: tile for key, tile in rooms.items() if key not in moved})
        if not self._ram and (sync_disk or previous != self.auto_instant):
            self.host.capture_control.sync_disk_replay()
        rooms.update((str(tile.room['room_id']), tile) for tile in pip.moved_tiles)
        before = set(self.sources)
        self._apply_history(rooms)
        if self.dialog is not None and previous_history != self.auto_history:
            self._refresh_selection(previous_history)
        pending = self._ram and self.memory.sync(rooms)
        if self.sources or pending or self._reviews:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
        for room_id in self._reviews.keys() - self.sources.keys():
            view = self._reviews[room_id]
            if (rooms.get(room_id) is not view.tile or view.tile.property('pictureInPicture')
                    or (view.tile.isHidden() and not is_wall_covered(view.tile))):
                self._close_review(room_id)
                continue
            from .plugin_replay import timeline_for
            timeline, _, _, owner = timeline_for(self.host, view.tile, view.snapshot)
            if not timeline.clips or owner != view.cache_owner:
                self._close_review(room_id)
                continue
            if timeline is not view.snapshot:
                view.update_timeline(timeline, ())
            view.sync_audio()
            self._set_live_mute(room_id, self.host.players.get(view.tile) if view.in_history else None)
        for room_id, source in tuple(self.sources.items()):
            tile = rooms[room_id]
            source.room = dict(tile.room)
            if view := self._reviews.get(room_id):
                if (view.tile is not tile or tile.property('pictureInPicture')
                        or (tile.isHidden() and not is_wall_covered(tile))):
                    self._close_review(room_id)
                else:
                    snapshot = self._timeline(room_id, view.snapshot)
                    if snapshot is not view.snapshot:
                        view.update_timeline(snapshot, source.comments)
                    view.sync_audio()
                    self._set_live_mute(room_id, self.host.players.get(tile) if view.in_history else None)
            if self._ram:
                continue
            session = self.recorder.sessions.get(source)
            if tile.room.get('live') is False and tile.room.get('live_known', True):
                if source.stream_url and session is not None:
                    session.next_url = ''
                    self.recorder._end_process(session)
                source.stream_url = ''
                continue
            url = tile.stream_url
            if not tile.room.get('live') or not url:
                continue
            headers, codec = dict(tile.stream_headers or {}), tile.stream_codec
            if (url, headers, codec) != (source.stream_url, source.stream_headers, source.stream_codec):
                source.stream_url, source.stream_headers, source.stream_codec = url, headers, codec
                if session is None:
                    self.recorder.start(source, recording=False)
                else:
                    self.recorder.on_resolved(source)
        self._sync_buttons(rooms[rid] for rid in self.sources.keys() | self._reviews.keys() if rid not in moved)
        for room in previous.keys() | self.auto_instant.keys():
            if room in rooms and previous.get(room) != self.auto_instant.get(room):
                self.host.capture_control.sync_tile_recording(rooms[room])
        if before != set(self.sources):
            self.host.sync_danmaku()

    def _sync_buttons(self, tiles):
        tiles = set(tiles)
        for tile in self._buttons ^ tiles:
            if isValid(tile):
                tile.replay_button.setVisible(tile in tiles)
                tile._layout_bottom_controls()
        self._buttons = tiles

    def _set_live_mute(self, room_id, player):
        previous = self._muted_players.get(room_id)
        if previous is player:
            return
        if previous is not None:
            previous.set_replay_muted(False)
            self._muted_players.pop(room_id)
        if player is not None:
            player.set_replay_muted(True)
            self._muted_players[room_id] = player

    def _timeline(self, room, previous=None):
        source = self.sources[room]
        if self._ram:
            cache = self.memory.caches.get(room)
            if cache is None:
                return previous or ReplayTimeline(())
            return ReplayTimeline.from_memory(cache.capture, previous, source.minutes * 60)
        session = self.recorder.sessions.get(source)
        clips = self._review_clips(session, previous.clips if previous else ())
        if previous and (not clips or clips == previous.clips):
            return previous
        return ReplayTimeline(clips, previous)

    def _review_clips(self, session, current=()):
        if session is None:
            return ()
        count = session.tile.minutes * 60 // session.segment_seconds + 2
        parts = session.finished_parts()[-count:]
        if parts == [clip.path for clip in current]:
            return current
        return completed_clips(parts)

    def _review_state_changed(self, room_id, view):
        tile = view.tile
        text = '返回直播' if view.in_history else '关闭回放时间轴'
        tile.replay_button.setToolTip(text)
        tile.replay_button.setAccessibleName(text)
        self._set_live_mute(room_id, self.host.players.get(tile) if view.in_history else None)
        if not view.in_history:
            self.host._publish_super_chats(room_id)

    def toggle_review(self, tile):
        if not self.is_selected(tile):
            return
        room_id = str(tile.room['room_id'])
        if room_id in self._reviews:
            self._close_review(room_id)
            return
        source = self.sources[room_id]
        snapshot = self._timeline(room_id)
        self.open_review(tile, snapshot, source.comments, source.minutes * 60, self.recorder)

    def open_review(self, tile, snapshot, comments, seconds, recorder, owner=None):
        room_id = str(tile.room['room_id'])
        view = TileReplayView(tile, snapshot, snapshot.comments(comments), seconds,
                              ffmpeg_path(self.host.settings), recorder, parent=self)
        view.cache_owner = owner
        self._reviews[room_id] = tile._replay_view = view
        if room_id not in self.sources:
            self._sync_buttons(self._buttons | {tile})
        tile.replay_button.setChecked(True)
        self._review_state_changed(room_id, view)
        view.failed.connect(lambda: self._review_failed(room_id))
        view.roomChanged.connect(lambda: self._close_review(room_id))
        view.historyChanged.connect(lambda: self._review_state_changed(room_id, view))
        try:
            view.start()
        except (RuntimeError, OSError):
            self._review_failed(room_id)

    def _review_failed(self, room_id):
        view = self._reviews.get(room_id)
        if not view:
            return
        self.host._record_notice('无法播放这段回放', view.tile.room)
        self._close_review(room_id)

    def _close_review(self, room_id):
        if view := self._reviews.pop(room_id, None):
            tile = view.tile
            if isValid(tile):
                tile._replay_view = None
                if room_id not in self.sources:
                    self._sync_buttons(self._buttons - {tile})
                tile.replay_button.setChecked(False)
                tile.replay_button.setToolTip('回看这路直播')
                tile.replay_button.setAccessibleName('回看这路直播')
            view.stop()
            self.host._publish_super_chats(room_id)
        self._set_live_mute(room_id, None)

    def _remove(self, room_id):
        self._close_review(room_id)
        source = self.sources.pop(room_id)
        if self.recorder is not None:
            self.recorder.stop(source)

    def shutdown(self):
        if self.dialog is not None:
            self.dialog.reject()
        self._timer.stop()
        for room_id in tuple(self._reviews):
            self._close_review(room_id)
        for room_id in tuple(self.sources):
            self._remove(room_id)
        self._sync_buttons(())
        self.memory.shutdown()
        self._close_disk()
