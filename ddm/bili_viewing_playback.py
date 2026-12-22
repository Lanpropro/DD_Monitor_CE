"""Count eligible live playback and drive a single Bilibili viewing session."""

from dataclasses import dataclass
from itertools import count
from math import ceil
import logging
from threading import Condition, Event, Thread
from time import monotonic

import requests
from PySide6.QtCore import QTimer

from . import bili, bili_request_policy
from .bili_viewing import ViewingClient, ViewingError, ViewingLoginRequired
from .bili_viewing_queue import ViewingQueue


SETTLE_SECONDS = 5
RETRY_DELAYS = (5, 10, 20, 40)
COOLDOWN_SECONDS = 600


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
        self.reports = 0
        self.auth_failed = False
        self.rate_delay = 0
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
        clock.reports = 1
        clock.entered.set()
        for sequence in count(1):
            if clock.wait(reply[3]):
                break
            reply = client.heartbeat(sequence, reply)
            clock.reports += 1
    except (requests.RequestException, ValueError, KeyError, TypeError) as error:
        if not clock.stopped.is_set():
            clock.auth_failed = isinstance(error, ViewingLoginRequired)
            if isinstance(error, bili_request_policy.RequestPaused):
                clock.rate_delay = error.remaining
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
    checked_reports: int = 1
    progress_at: float = 0
    confirm_after: float | None = None

    def sample(self, advance, now):
        if not advance:
            self.last_picture = None
            return
        if self.last_picture is not None and 0 < now - self.last_picture <= 2:
            self.clock.advance(now - self.last_picture)
        self.last_picture = now


@dataclass
class Recovery:
    room: str | None = None
    failures: int = 0
    retry_at: float = 0
    progress: int | None = None
    reentered: bool = False


class BiliViewingPlayback:
    def __init__(self, host):
        self.host = host
        self.credentials = None
        self.scope = 'main'
        self._reset_queue()
        self.day = None
        self.sessions: dict[str, RoomSession] = {}
        self.retiring: dict[str, Thread] = {}
        self.timer = QTimer(host)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.tick)

    def _reset_queue(self):
        self.queue = ViewingQueue()
        self.recovery = Recovery()
        self.present = set()
        self.added = set()
        self.settle_at = 0
        self.rate_until = 0

    def configure(self, enabled, scope='main'):
        if self.scope != scope or enabled is not True:
            self._reset_queue()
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

    def _handle_failure(self, rid, session, service, now):
        clock = session.clock
        self.stop_session(rid)
        if clock.auth_failed:
            service.login_required = True
        elif clock.rate_delay:
            self.rate_until = now + clock.rate_delay
        else:
            retry = self.recovery
            if retry.failures < len(RETRY_DELAYS):
                retry.retry_at = now + RETRY_DELAYS[retry.failures]
                retry.failures += 1
            else:
                self.queue.retry_after[rid] = now + COOLDOWN_SECONDS
                self.recovery = Recovery()

    def _select_room(self, rooms, service, cookies, now, refresh):
        present = set(rooms)
        previous = self.queue.active
        if present - self.present:
            if not previous:
                self.settle_at = now + SETTLE_SECONDS
            self.added.update(present - self.present)
        self.present = present
        self.queue.observe(self.host, rooms)
        if now < self.settle_at or (not previous and not any(rooms.values())):
            return None
        refresh.update(self.added)
        self.added.clear()
        refresh.update(rid for rid, until in self.queue.retry_after.items() if now >= until)
        tasks = service.watch_tasks(list(rooms), previous, cookies, refresh)
        order = self.queue.ordered(self.host, rooms, tasks)
        if self.host.settings.get('bili_viewing_stop_at_limit', True):
            order = [rid for rid in order if not (tasks.get(rid) and tasks[rid].reach_free_intimacy_limit)]
        strategy = self.host.settings.get('bili_viewing_strategy')
        selected = self.queue.select(order, rooms, tasks, strategy, now)
        if selected and selected == previous:
            progress = tasks.get(selected)
            task = progress.watch if progress and progress.is_lighted else None
            if (task and task.current is not None and task.limit is not None
                    and self._stalled(selected, task, service, cookies, now)):
                selected = self.queue.select(order, rooms, tasks, strategy, now)
        if (selected != previous and self.host.settings.get('bili_viewing_order') == 'remaining'
                and any(rid not in tasks for rid in rooms)):
            self.queue.active = None
            return None
        if selected and selected != previous and previous is not None:
            fresh = service.watch_tasks([selected], None, cookies)
            if not fresh.get(selected) or fresh[selected] != tasks[selected]:
                self.queue.active = None
                return None
        return selected

    def _stalled(self, rid, task, service, cookies, now):
        session = self.sessions.get(rid)
        retry = self.recovery
        if not session or retry.room != rid:
            return False
        if retry.progress is None or task.current > retry.progress:
            retry.progress = task.current
            retry.reentered = False
            session.progress_at = session.clock.seconds
            session.confirm_after = None
        if session.clock.seconds - session.progress_at < (task.minutes + 5) * 60:
            return False
        if session.confirm_after is None:
            session.confirm_after = now
            service.watch_tasks([rid], rid, cookies, {rid})
            return False
        if not service.confirmed_since(rid, session.confirm_after):
            return False
        self.stop_session(rid)
        if retry.reentered:
            self.queue.retry_after[rid] = now + COOLDOWN_SECONDS
            self.queue.active = None
            return True
        retry.reentered = True
        return False

    def tick(self):
        if not self.timer.isActive():
            return
        self.retiring = {rid: worker for rid, worker in self.retiring.items() if worker.is_alive()}
        cookies = bili._cookies()
        credentials = (cookies.get('SESSDATA'), cookies.get('bili_jct'))
        service = self.host.bili_intimacy
        service.sync_account(cookies)
        day = service.day() if self.scope == 'all' else None
        if self.credentials != credentials or (day and self.day not in (None, day)):
            self._reset_queue()
            self.stop_sessions()
            self.credentials = credentials
        self.day = day
        now = monotonic()
        rooms = viewing_rooms(self.host, self.scope) if all(credentials) else {}
        refresh = set()
        for rid, session in tuple(self.sessions.items()):
            if rid not in rooms:
                self.stop_session(rid)
                continue
            clock = session.clock
            if clock.reports > session.checked_reports:
                session.checked_reports = clock.reports
                self.recovery.failures = 0
                refresh.add(rid)
            if clock.failed.is_set():
                self._handle_failure(rid, session, service, now)
        if not all(credentials) or service.login_required or bili_request_policy.policy.verification_required():
            self.stop_sessions()
            self._reset_queue()
            return
        if now < self.rate_until:
            return
        if self.scope == 'all':
            selected = self._select_room(rooms, service, cookies, now, refresh)
        else:
            selected = next(iter(rooms), None)
            stop_at_limit = self.host.settings.get('bili_viewing_stop_at_limit', True)
            if selected and stop_at_limit:
                tasks = service.watch_tasks([selected], selected, cookies, refresh)
                progress = tasks.get(selected)
                # Wait only for the first read. Missing medal data does not disable ordinary viewing.
                if ((selected not in tasks and selected not in self.sessions)
                        or (progress and progress.reach_free_intimacy_limit)):
                    selected = None
            elif selected in refresh:
                service.watch_tasks([selected], selected, cookies, refresh)
        if service.login_required or bili_request_policy.policy.verification_required():
            self.stop_sessions()
            return
        for rid in tuple(self.sessions):
            if rid != selected:
                self.stop_session(rid)
        if selected != self.recovery.room:
            self.recovery = Recovery(room=selected, progress=self.queue.baseline)
        if not selected:
            return
        playing = rooms[selected]
        if (session := self.sessions.get(selected)) is not None:
            session.sample(playing, now)
        elif (playing and not self.retiring and now >= self.recovery.retry_at
              and now >= self.queue.retry_after.get(selected, 0)):
            clock = PlaybackClock()
            worker = Thread(target=report_session, args=(selected, cookies, clock), daemon=True)
            self.sessions[selected] = RoomSession(clock, worker, now)
            worker.start()

    def queue_status(self, rid):
        if rid in self.queue.retry_after or rid == self.recovery.room:
            now = monotonic()
            until = max(self.queue.retry_after.get(rid, 0), self.rate_until)
            if until > now:
                return f'暂停上报 · {ceil(until - now)} 秒'
            if rid == self.recovery.room and self.recovery.retry_at > now:
                return f'重试中 · {ceil(self.recovery.retry_at - now)} 秒'
        if rid in self.sessions or rid == self.queue.active:
            session = self.sessions.get(rid)
            if not session or not session.clock.entered.is_set():
                return '连接中'
            if session.confirm_after is not None:
                return '进度待确认'
            return '上报中' if session.last_picture is not None else '缓冲中'
        position = self.queue.position(rid)
        return f'排队第 {position}' if position else ''

    def report_count(self, rid):
        session = self.sessions.get(rid)
        return session.clock.reports if session else 0

    def elapsed_seconds(self, room_id: str) -> float | None:
        """Return accumulated eligible playback seconds for an active session."""
        session = self.sessions.get(str(room_id))
        return session.clock.seconds if session is not None else None
