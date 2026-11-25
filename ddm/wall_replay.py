"""Opt-in rolling replay caches, owned by the room while it is on the wall."""
from dataclasses import dataclass, field
from tempfile import TemporaryDirectory

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QDialog

from .recording import RecordingManager, RecordingSession, ffmpeg_path
from .wall_replay_dialog import ReplaySelection, TileReplayDialog


@dataclass(eq=False)
class _ReplaySource:
    room: dict
    stream_url: str = ''
    stream_codec: str = ''
    stream_headers: dict = field(default_factory=dict)

    def isVisible(self):
        # A selected room can remain on the wall in a temporarily hidden layout.
        return True


class _ReplaySession(RecordingSession):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.segment_seconds = 4

    def parts_directory(self):
        return self.folder / self.session_id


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
        for log in directory.glob('*.log'):
            log.unlink(missing_ok=True)
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()


class WallReplay(QObject):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.minutes = 3
        self.sources = {}
        self._reviews = {}
        self._leases = {}
        self._muted_players = {}
        self.recorder = None
        self._directory = None
        self._timer = QTimer(self, interval=500)
        self._timer.timeout.connect(self.sync)

    def _wall_rooms(self):
        return {str(tile.room['room_id']): tile for tile in self.host.wall.tiles
                if tile.room.get('room_id') and not tile.property('pictureInPictureTemporary')}

    def is_selected(self, tile):
        return tile in self.host.wall.tiles and str(tile.room.get('room_id') or '') in self.sources

    def _choices(self):
        return {room_id: tile.room.get('uname') or room_id for room_id, tile in self._wall_rooms().items()
                if room_id in self.sources or tile.room.get('live')}

    def choose(self):
        dialog = ReplaySelection(self.host, self._choices(), self.sources, self.minutes)
        try:
            if dialog.exec() == QDialog.Accepted:
                self.configure(dialog.selected_rooms(), dialog.minutes.value())
        finally:
            dialog.deleteLater()

    def configure(self, room_ids, minutes):
        rooms = self._wall_rooms()
        selected = {room_id: rooms[room_id] for room_id in dict.fromkeys(room_ids)
                    if room_id in rooms and (room_id in self.sources or rooms[room_id].room.get('live'))}
        if selected and self.recorder is None:
            if not ffmpeg_path(self.host.settings):
                self.host._record_notice('找不到 FFmpeg，无法开启直播回放缓存。', {})
                return
            try:
                self._directory = TemporaryDirectory(prefix='ddm-wall-replay-')
            except OSError as error:
                self.host._record_notice(f'无法创建回放缓存目录：{error}', {})
                return
            settings = dict(self.host.settings, recording_dir=self._directory.name,
                            recording_codec='copy', recording_format='mkv')
            self.recorder = _ReplayRecorder(settings, self)
            self.recorder.session_factory = _ReplaySession
            self.recorder.noticeWithRoom.connect(self.host._record_notice)
        self.minutes = max(1, min(60, int(minutes)))
        for room_id in self.sources.keys() - selected.keys():
            self._remove(room_id)
        if self.recorder is None:
            return
        self.recorder.settings['recording_replay_minutes'] = self.minutes
        for room_id, tile in selected.items():
            source = self.sources.setdefault(room_id, _ReplaySource(dict(tile.room)))
            if dialog := self._reviews.get(room_id):
                dialog.set_limit(self.minutes * 60)
            session = self.recorder.sessions.get(source)
            if session is not None:
                session.settings['recording_replay_minutes'] = self.minutes
                session.pruned_at = 0
            else:
                source.stream_url = ''   # Confirming again retries a failed start.
        self.sync()
        if self.sources:
            self._timer.start()

    def sync(self):
        if not self.sources:
            self._timer.stop()
            return
        rooms = self._wall_rooms()
        for room_id, source in tuple(self.sources.items()):
            if room_id not in rooms:
                self._remove(room_id)
                continue
            tile = rooms[room_id]
            source.room = dict(tile.room)
            if room_id in self._reviews:
                dialog = self._reviews[room_id]
                live_player = self.host.players.get(tile) if dialog.ready_to_play else None
                self._set_live_mute(room_id, live_player)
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
        if not self.sources:
            self._timer.stop()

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

    def open_review(self, tile):
        if not self.is_selected(tile):
            return
        room_id = str(tile.room['room_id'])
        current = self._reviews.get(room_id)
        if current is not None:
            current.raise_()
            current.activateWindow()
            return
        session = self.recorder.sessions.get(self.sources[room_id])
        if session is None or not session.finished_parts():
            self.host._record_notice('回放缓存还没有可播放的分段，请稍后再回看。', tile.room)
            return
        dialog = TileReplayDialog(self.host, tile.room.get('uname') or room_id, tile.volume)
        self._reviews[room_id] = dialog
        dialog.finished.connect(lambda _code: self._close_review(room_id))
        dialog.refreshRequested.connect(lambda: self._load_review(room_id))
        dialog.show()
        self._load_review(room_id)

    def _load_review(self, room_id):
        dialog = self._reviews[room_id]
        session = self.recorder.sessions.get(self.sources[room_id])
        parts = session.finished_parts() if session is not None else []
        if not parts:
            dialog.status.setText('没有更新的缓存分段')
            return
        # Keep one extra keyframe segment available, but cap the actual seek range in the player.
        parts = tuple(parts[-(self.minutes * 60 // session.segment_seconds + 2):])
        if dialog.parts == parts:
            dialog.set_limit(self.minutes * 60)
            return
        token = self.recorder.pin_parts(list(parts))
        previous = self._leases.pop(room_id, None)
        try:
            dialog.load(parts, self.minutes * 60)
        except (RuntimeError, OSError) as error:
            dialog.player.stop()
            self.recorder.release_parts(token)
            dialog.status.setText(f'回放加载失败：{error}')
            self._set_live_mute(room_id, None)
        else:
            self._leases[room_id] = token
        finally:
            if previous is not None:
                self.recorder.release_parts(previous)

    def _close_review(self, room_id):
        self._reviews.pop(room_id, None)
        if token := self._leases.pop(room_id, None):
            self.recorder.release_parts(token)
        self._set_live_mute(room_id, None)

    def _remove(self, room_id):
        if dialog := self._reviews.get(room_id):
            dialog.close()
        self.recorder.stop(self.sources.pop(room_id))

    def shutdown(self):
        self._timer.stop()
        for room_id in tuple(self.sources):
            self._remove(room_id)
        if self.recorder is not None:
            self.recorder.shutdown()
            self._directory.cleanup()
            self.recorder = None
