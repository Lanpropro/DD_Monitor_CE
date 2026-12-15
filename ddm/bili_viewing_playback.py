"""Count eligible live playback and drive a single Bilibili viewing session."""

from dataclasses import dataclass
from itertools import count
import logging
from threading import Condition, Event, Thread
from time import monotonic

import requests
from PySide6.QtCore import QTimer

from . import bili
from .bili_viewing import ViewingClient, ViewingError
from .bili_viewing_queue import ViewingQueue


def primary_tile(host):
    if host._fullscreen_tile is not None:
        return host._fullscreen_tile
    pip = host.picture_in_picture
    if pip.moves_main_wall:
        wall = pip.display_wall
        tiles = wall.picture_in_picture_tiles
        return tiles[wall.picture_in_picture_primary] if tiles else None
    wall = host.wall
    index = wall.main_index()
    if index is not None and index < len(wall.tiles):
        return wall.tiles[index]
    return next((tile for tile in wall.tiles
                 if tile.isVisible() and tile.room.get('room_id')), None)


def viewing_rooms(host, scope):
    rooms = {}
    tiles = host.players if scope == 'all' else (primary_tile(host),)
    for tile in tiles:
        player = host.players.get(tile)
        if player is None:
            continue
        rid = str(tile.room.get('room_id') or '')
        if (not tile.room.get('live') or tile.paused or player.paused
                or player.state not in ('playing', 'buffering', 'frozen')
                or not tile.isVisible() or tile.window().isMinimized()
                or getattr(getattr(tile, '_replay_view', None), 'in_history', False)
                or not host._is_bili_tile(tile)):
            continue
        if not rooms.get(rid):
            rooms[rid] = player.state == 'playing' and not player._prop('paused-for-cache', False)
    return rooms


class PlaybackClock:
    def __init__(self):
        self.stopped = Event()
        self.entered = Event()
        self.failed = Event()
        self.changed = Condition()
        self.seconds = 0.0

    def advance(self, seconds):
        with self.changed:
            self.seconds += seconds
            self.changed.notify()

    def wait(self, seconds):
        with self.changed:
            target = self.seconds + seconds
            self.changed.wait_for(lambda: self.stopped.is_set() or self.seconds >= target)
            return self.stopped.is_set()

    def stop(self):
        with self.changed:
            self.stopped.set()
            self.changed.notify()


def report_session(room_id, cookies, clock):
    client = ViewingClient(room_id, cookies, clock.stopped)
    try:
        reply = client.enter()
        clock.entered.set()
        for sequence in count(1):
            if clock.wait(reply[3]):
                break
            reply = client.heartbeat(sequence, reply)
    except (requests.RequestException, ValueError, KeyError, TypeError) as error:
        if not clock.stopped.is_set():
            detail = str(error) if isinstance(error, ViewingError) else type(error).__name__
            logging.getLogger(__name__).info('B 站观看上报已停止：%s', detail)
    finally:
        if not clock.stopped.is_set():
            clock.failed.set()
        client.http.close()


@dataclass
class RoomSession:
    clock: PlaybackClock
    worker: Thread
    last_picture: float | None

    def sample(self, advance, now):
        if not advance:
            self.last_picture = None
            return
        if self.last_picture is not None and 0 < now - self.last_picture <= 2:
            self.clock.advance(now - self.last_picture)
        self.last_picture = now


class BiliViewingPlayback:
    def __init__(self, host):
        self.host = host
        self.credentials = None
        self.scope = 'main'
        self.queue = ViewingQueue()
        self.day = None
        self.sessions: dict[str, RoomSession] = {}
        self.retiring: dict[str, Thread] = {}
        self.timer = QTimer(host)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.tick)

    def configure(self, enabled, scope='main'):
        if self.scope != scope or enabled is not True:
            self.queue = ViewingQueue()
        self.scope = 'all' if scope == 'all' else 'main'
        if enabled is True:
            if self.timer.isActive():
                self.tick()
            else:
                self.timer.start()
        else:
            self.timer.stop()
            self.stop_sessions()

    def stop_session(self, room_id):
        session = self.sessions.pop(room_id)
        session.clock.stop()
        if session.worker.is_alive():
            self.retiring[room_id] = session.worker

    def stop_sessions(self):
        for room_id in tuple(self.sessions):
            self.stop_session(room_id)

    def tick(self):
        if not self.timer.isActive():
            return
        self.retiring = {room_id: worker for room_id, worker in self.retiring.items()
                         if worker.is_alive()}
        cookies = bili._cookies()
        credentials = (cookies.get('SESSDATA'), cookies.get('bili_jct'))
        service = getattr(self.host, 'bili_intimacy', None)
        day = service.day() if self.scope == 'all' else None
        if self.credentials != credentials or (day is not None and self.day not in (None, day)):
            self.queue = ViewingQueue()
            self.stop_sessions()
            if self.retiring:
                return
            self.credentials = credentials
        self.day = day
        if not all(credentials):
            return
        rooms = viewing_rooms(self.host, self.scope)
        now = monotonic()
        if self.scope == 'all':
            for rid, session in self.sessions.items():
                if session.clock.failed.is_set():
                    self.queue.retry_after[rid] = now + 60
            order = self.queue.ordered(self.host, rooms)
            previous = self.queue.active
            tasks = service.watch_tasks(order, previous, cookies)
            selected = self.queue.select(order, rooms, tasks,
                                         self.host.settings.get('bili_viewing_strategy'), now)
            if selected and selected != previous and previous is not None:
                if selected not in service.watch_tasks([selected], None, cookies):
                    self.queue.active = selected = None
            rooms = {selected: rooms[selected]} if selected else {}
        for room_id in self.sessions.keys() - rooms.keys():
            self.stop_session(room_id)
        for room_id, playing in rooms.items():
            if (session := self.sessions.get(room_id)) is not None:
                session.sample(playing, now)
            elif playing and not self.retiring:
                clock = PlaybackClock()
                worker = Thread(target=report_session, args=(room_id, cookies, clock), daemon=True)
                self.sessions[room_id] = RoomSession(clock, worker, now)
                worker.start()

    def queue_status(self, rid):
        if self.scope != 'all':
            return ''
        if rid in self.queue.retry_after:
            return '上报失败，稍后重试'
        if rid == self.queue.active:
            session = self.sessions.get(rid)
            if not session or not session.clock.entered.is_set():
                return '连接中'
            return '上报中' if session.last_picture is not None else '缓冲中'
        position = self.queue.position(rid)
        return f'排队第 {position}' if position else ''

    def elapsed_seconds(self, room_id: str) -> float | None:
        """Return accumulated eligible playback seconds for an active session."""
        session = self.sessions.get(str(room_id))
        return session.clock.seconds if session is not None else None
