"""Count eligible live playback and drive one Bilibili viewing session."""

from itertools import count
import logging
from threading import Condition, Event, Thread
from time import monotonic

import requests
from PySide6.QtCore import QTimer

from . import bili
from .bili_viewing import ViewingClient, ViewingError


SETTING = 'bili_viewing_report'


def viewing_rooms(host):
    rooms = {}
    for tile, player in host.players.items():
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
        for sequence in count(1):
            if clock.wait(reply[3]):
                break
            reply = client.heartbeat(sequence, reply)
    except (requests.RequestException, ValueError, KeyError, TypeError) as error:
        if not clock.stopped.is_set():
            detail = str(error) if isinstance(error, ViewingError) else type(error).__name__
            logging.getLogger(__name__).info('B 站观看上报已停止：%s', detail)
    finally:
        client.http.close()


class BiliViewingPlayback:
    def __init__(self, host):
        self.host = host
        self.room_id = None
        self.credentials = None
        self.last_picture = None
        self.clock = None
        self.worker = None
        self.timer = QTimer(host)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.tick)

    def set_enabled(self, enabled):
        if enabled is True:
            self.timer.start()
        else:
            self.timer.stop()
            self.stop_session()

    def stop_session(self):
        if self.clock is not None:
            self.clock.stop()
        self.room_id = self.credentials = self.last_picture = self.clock = None

    def tick(self):
        if not self.timer.isActive():
            return
        cookies = bili._cookies()
        credentials = (cookies.get('SESSDATA'), cookies.get('bili_jct'))
        if not all(credentials):
            self.stop_session()
            return

        rooms = viewing_rooms(self.host)
        if self.credentials != credentials or self.room_id not in rooms:
            self.stop_session()

        now = monotonic()
        if self.room_id is not None:
            if not rooms[self.room_id]:
                self.last_picture = None
                return
            # 不补计缓冲或系统休眠造成的采样间隔。
            if self.last_picture is not None and 0 < now - self.last_picture <= 2:
                self.clock.advance(now - self.last_picture)
            self.last_picture = now
            return

        room_id = next((rid for rid, playing in rooms.items() if playing), None)
        if room_id is None or (self.worker is not None and self.worker.is_alive()):
            return
        self.room_id = room_id
        self.credentials = credentials
        self.last_picture = now
        self.clock = PlaybackClock()
        self.worker = Thread(target=report_session, args=(room_id, cookies, self.clock), daemon=True)
        self.worker.start()
