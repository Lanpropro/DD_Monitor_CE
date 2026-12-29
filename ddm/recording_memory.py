"""One live-player tap per room, shared by wall history and recent-clip exports."""
from dataclasses import dataclass
from pathlib import Path
import subprocess
from threading import Thread
from time import monotonic

from PySide6.QtCore import QObject, Signal, Slot
from shiboken6 import isValid

from .recording_memory_capture import Capture
from .recording_memory_export import export_snapshot
from .recording_output import clip_export_error, ffmpeg_path
from .recording_session import SaveTask
from .recording_process import _adopt_process, _FFMPEG_FLAGS
from .wall_replay_settings import memory_budget_mb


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
    saved = Signal(str, object)
    saveFailed = Signal(str)

    def __init__(self, wall):
        super().__init__(wall)
        self.wall = wall
        self.host = wall.host
        self.caches = {}
        self.manual = set()
        self.instant = set()
        self.failed = {}
        self.exports = {}
        self.saved.connect(self._saved)

    @Slot(str, object)
    def _saved(self, detail, task):
        if task.feedback is not None:
            task.feedback(task.result, detail)
        else:
            self.host._record_notice(f'已保存即时回放：{detail}' if task.result else detail, task.room)

    def _instant_rooms(self, rooms):
        host = self.host
        if not host._replay_enabled():
            self.manual.clear()
            return set()
        self.manual.intersection_update(room for room, tile in rooms.items()
                                        if tile.room.get('live') is not False)
        wanted = self.manual | self.wall.instant_targets(rooms)
        if host._replay_scope() == 'all':
            limit = host._replay_max_tiles()
            for room, tile in rooms.items():
                if limit > 0 and len(wanted) >= limit:
                    break
                if room in self.wall.auto_history or room in self.wall.stopped_instant:
                    continue
                if (tile.isVisible() and tile.room.get('live') and (tile.stream_url or room in self.instant)
                        and not self.wall.recording_supplies_replay(tile)
                        and host._replay_suppressed.get(tile) != room):
                    wanted.add(room)
        else:
            # Clip-only recordings have no replay segments. Follow them with the player's tap.
            for room, tile in rooms.items():
                session = host.recorder.sessions.get(tile)
                if (session and session.recording and not session.stopping and not session.supports_replay
                        and tile.room.get('live') and room not in self.wall.stopped_instant
                        and host._replay_suppressed.get(tile) != room):
                    wanted.add(room)
        tile = host._fullscreen_tile
        if tile is not None and tile.room.get('live') and host.settings.get('recording_replay_fullscreen', True):
            room = str(tile.room.get('room_id') or '')
            if (room in rooms and host._replay_suppressed.get(tile) != room
                    and room not in self.wall.auto_history and room not in self.wall.stopped_instant):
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
            wanted[room] = max(wanted.get(room, 0), self.wall.instant_minutes(room))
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

    def save(self, tile, *, feedback=None, numbers=None):
        host = self.host
        # A wall-history consumer can keep the buffer alive after instant replay stops.
        if numbers is None and (not host._replay_enabled() or not self.has_instant(tile)):
            return False
        room = dict(tile.room)
        room_id = str(room['room_id'])
        cache = self.caches[room_id]
        directory = host.recorder.directory_setting
        if not directory:
            message = '请先在录制设置中选择录像目录'
            if feedback is not None:
                feedback(False, message)
            else:
                host._record_notice(message, room)
            return False
        minutes = self.wall.instant_minutes(room_id)
        try:
            snapshot = (cache.capture.buffer.begin_export(minutes * 60) if numbers is None else
                        cache.capture.buffer.begin_export(minutes * 60, numbers=numbers))
        except RuntimeError as error:
            if feedback is not None:
                feedback(False, str(error))
            else:
                host._record_notice(str(error), room)
            return False
        name = str(room.get('uname') or room_id)
        extension = host.settings.get('recording_format', 'mp4')
        reserve = max(256, int(host.settings.get('recording_min_free_mb', 2048))) * 1024 * 1024

        task = SaveTask(room, False, feedback=feedback)

        def export():
            try:
                path = export_snapshot(snapshot, _launch, Path(directory) / 'replays', name, extension, reserve, task=task)
                task.result = True
                message = str(path)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                task.result = False
                message = clip_export_error(error) if feedback is not None else f'导出即时回放失败：{error}'
                if isValid(self):
                    self.saveFailed.emit(f'{name}：{message}')
            if isValid(self):
                self.saved.emit(message, task)

        self.exports = {job: item for job, item in self.exports.items() if job.is_alive()}
        job = Thread(target=export, name='ddm-replay-export', daemon=True)
        self.exports[job] = task
        job.start()
        if feedback is None:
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
        for job in self.exports:
            job.join()
