"""One live-player tap per room, shared by wall history and recent-clip exports."""
from dataclasses import dataclass
from pathlib import Path
import subprocess
from threading import Thread
from time import monotonic

from PySide6.QtCore import QObject, Signal
from shiboken6 import isValid

from .recording_memory_capture import Capture
from .recording_memory_export import export_snapshot
from .recording_output import ffmpeg_path
from .recording_process import _adopt_process, _FFMPEG_FLAGS
from .wall_replay_settings import cache_minutes, memory_budget_mb


def _launch(args, *, stdout):
    process = subprocess.Popen([ffmpeg_path(), *args], stdin=subprocess.DEVNULL, stdout=stdout,
                               stderr=subprocess.DEVNULL, creationflags=_FFMPEG_FLAGS)
    _adopt_process(process)
    return process


@dataclass
class RoomCache:
    player: object
    session: str
    capture: Capture
    retry_at: float = 0

    def detach(self):
        player, self.player = self.player, None
        if player is not None and isValid(player) and player.play_session == self.session:
            player.set_replay_capture('')
        return self.capture.stop_input()


class SharedReplay(QObject):
    saved = Signal(str, dict)

    def __init__(self, wall):
        super().__init__(wall)
        self.wall = wall
        self.host = wall.host
        self.caches = {}
        self.manual = set()
        self.instant = set()
        self.failed = {}
        self.exports = set()
        self.saved.connect(self.host._record_notice)

    def _instant_rooms(self, rooms):
        host = self.host
        if not host._replay_enabled():
            self.manual.clear()
            return set()
        self.manual.intersection_update(room for room, tile in rooms.items()
                                        if tile.room.get('live') is not False)
        wanted = self.manual.copy()
        if host._replay_scope() == 'all':
            limit = host._replay_max_tiles()
            for room, tile in rooms.items():
                if limit > 0 and len(wanted) >= limit:
                    break
                if (tile.isVisible() and tile.room.get('live') and (tile.stream_url or room in self.instant)
                        and tile not in host.recorder.sessions and tile not in host._pending_capture
                        and host._replay_suppressed.get(tile) != room):
                    wanted.add(room)
        tile = host._fullscreen_tile
        if tile is not None and tile.room.get('live') and host.settings.get('recording_replay_fullscreen', True):
            room = str(tile.room.get('room_id') or '')
            if room in rooms and host._replay_suppressed.get(tile) != room:
                wanted.add(room)
        return wanted

    def has_instant(self, tile):
        room = str(tile.room.get('room_id') or '')
        return room in self.instant and room in self.caches

    def _remove(self, room):
        self.wall._close_review(room)
        cache = self.caches.pop(room)
        cache.detach()
        cache.capture.close()

    def sync(self, rooms):
        host = self.host
        instant = self._instant_rooms(rooms)
        wanted = {room: source.minutes for room, source in self.wall.sources.items() if room in rooms}
        for room in instant:
            wanted[room] = max(wanted.get(room, 0), cache_minutes(host.settings.get('recording_replay_minutes')))
        for room in self.failed.keys() - wanted.keys():
            del self.failed[room]
        before = self.instant.intersection(self.caches)
        self.instant = instant
        for room, cache in tuple(self.caches.items()):
            tile = rooms.get(room)
            if room not in wanted:
                self._remove(room)
                continue
            if cache.player is None:
                continue
            player = host.players.get(tile)
            if (not tile.room.get('live') or player is not cache.player
                    or player.play_session != cache.session or not player._media):
                # The room owns published history. A playback session owns only its input.
                cache.detach()
            elif cache.capture.ended:
                if cache.detach():
                    cache.retry_at = monotonic() + 2
                else:
                    # A producer that never indexed a segment must not spin indefinitely.
                    self._fail(room, tile, player, '采集已停止')
                    if not cache.capture.buffer.history():
                        self._remove(room)
        limit = memory_budget_mb(host.settings) * 1_000_000 // max(1, len(wanted))
        for room, minutes in wanted.items():
            tile = rooms[room]
            cache = self.caches.get(room)
            if cache is not None:
                cache.capture.buffer.configure(minutes * 60, limit)
                if cache.player is not None:
                    continue
            player = host.players.get(tile)
            if not tile.room.get('live') or player is None or player.state != 'playing' or not tile.stream_url:
                continue
            if self.failed.get(room) == player.play_session:
                continue
            if cache and cache.session == player.play_session and monotonic() < cache.retry_at:
                continue
            if not player.can_capture_replay(tile.stream_url, tile.stream_codec):
                self._fail(room, tile, player, '此直播源不支持内存缓存')
                continue
            try:
                if cache is None:
                    cache = RoomCache(None, '', Capture(minutes * 60, limit))
                player.set_replay_capture(cache.capture.start_from_player(_launch))
            except (RuntimeError, OSError, ValueError) as error:
                if cache is not None:
                    if room in self.caches:
                        cache.capture.stop_input()
                    else:
                        cache.capture.close()
                self._fail(room, tile, player, str(error))
                continue
            cache.player, cache.session, cache.retry_at = player, player.play_session, 0
            self.caches[room] = cache
            self.failed.pop(room, None)
        for room in before ^ instant.intersection(self.caches):
            if room in rooms:
                host.capture_control.sync_tile_recording(rooms[room])
        return bool(wanted)

    def _fail(self, room, tile, player, reason):
        self.failed[room] = player.play_session
        self.host._record_notice(f'内存回放不可用（{reason}），可在录制设置切回磁盘缓存', tile.room)

    def save(self, tile):
        host = self.host
        room = dict(tile.room)
        room_id = str(room.get('room_id') or '')
        cache = self.caches.get(room_id)
        if cache is None or not host._replay_enabled():
            return False
        directory = host.recorder.directory_setting
        if not directory:
            host._record_notice('请先在录制设置中选择录像目录', room)
            return False
        minutes = cache_minutes(host.settings.get('recording_replay_minutes'))
        try:
            snapshot = cache.capture.buffer.begin_export(minutes * 60)
        except RuntimeError as error:
            host._record_notice(str(error), room)
            return False
        name = str(room.get('uname') or room_id)
        extension = host.settings.get('recording_format', 'mp4')
        reserve = max(256, int(host.settings.get('recording_min_free_mb', 2048))) * 1024 * 1024

        def export():
            try:
                path = export_snapshot(snapshot, _launch, Path(directory) / 'replays', name, extension, reserve)
                message = f'已保存即时回放：{path}'
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                message = f'导出即时回放失败：{error}'
            if isValid(self):
                self.saved.emit(message, room)

        self.exports = {job for job in self.exports if job.is_alive()}
        job = Thread(target=export, name='ddm-replay-export', daemon=True)
        self.exports.add(job)
        job.start()
        host._record_notice('正在导出即时回放', room)
        return True

    def clear(self):
        self.instant.clear()
        self.manual.clear()
        self.failed.clear()
        for room in tuple(self.caches):
            self._remove(room)

    def shutdown(self):
        self.clear()
        deadline = monotonic() + 10
        for job in self.exports:
            job.join(timeout=max(0, deadline - monotonic()))
