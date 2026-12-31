"""Fetch intimacy task progress on demand and drive the explicit like action."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from itertools import count
from queue import Empty, SimpleQueue
from threading import Thread
import time

from PySide6.QtCore import QTimer

from . import bili, bili_request_policy
from .bili_intimacy import (
    IntimacyError, IntimacyProgress, LoginRequired, fetch_progress, send_likes,
)
from .bili_intimacy_bar import IntimacyRowView
from .bili_medals import MedalCatalog


SHOW_REFRESH_MIN_SECONDS = 5.0
RETRY_SECONDS = 10.0
ACTION_REFRESH_SECONDS = 1.0
TICK_MS = 250


@dataclass
class _Entry:
    target_uid: int
    last_request_at: float | None = None
    loaded_at: float | None = None
    refresh_pending: bool = False
    failures: int = 0
    unlit_checks: int = 0
    visible: bool = False
    show_refresh_pending: bool = False
    retry_at: float | None = None
    progress: IntimacyProgress | None = None
    loading: bool = False
    liking: bool = False
    error: str = ''
    action_error: str = ''
    action_refresh_at: float | None = None
    sent_at: float | None = None
    sent_amount: int = 0


def _error_text(error: Exception) -> str:
    text = str(error).strip()
    return (text or type(error).__name__)[:220]


def _round_text(label: str, task) -> str:
    if task.current is not None and task.limit is not None:
        return f'{label} {task.current}/{task.limit}'
    return f'{label} —'


def _like_text(like, *, tight: bool = False) -> str:
    if not tight and like.current is not None and like.limit is not None:
        return f'点赞 {like.current}/{like.limit} 未完成'
    return '点赞 未完成'


_VIEWING_UNSET = object()


def format_viewing_time(seconds: float | None) -> str:
    """Format local eligible playback seconds for the diagnostic timer."""
    if seconds is None:
        return '—'
    try:
        total = max(0, int(seconds))
    except (TypeError, ValueError, OverflowError):
        return '—'
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f'{hours}:{minutes:02d}:{secs:02d}'
    return f'{minutes:02d}:{secs:02d}'


def summarize_progress(progress: IntimacyProgress, *,
                       viewing_seconds=_VIEWING_UNSET) -> tuple[str, str, str]:
    """Return full, short and tight text for a loaded task snapshot.

    The tight variant drops per-round like counts so watch, danmaku
    and the like completion state still fit on narrower tiles. When
    ``viewing_seconds`` is supplied, a local playing-time clock follows
    the watch task so reporting stalls can be distinguished from server
    settlement delays.
    """
    if not progress.is_lighted:
        like = progress.like
        danmaku = progress.danmaku
        like_need = (f'点赞 {like.limit} 次'
                     if like is not None and not like.complete and like.limit else None)
        danmaku_need = (f'发弹幕 {danmaku.limit} 次'
                        if danmaku is not None and not danmaku.done and danmaku.limit else None)
        needs = [need for need in (like_need, danmaku_need) if need]
        if needs:
            wanted = '或'.join(needs)
            detail = f'粉丝牌未点亮 · {wanted}可点亮'
            short = detail.removeprefix('粉丝牌')
            tight = (f'未点亮 · {"或".join(need.replace(" ", "") for need in needs)}可点亮'
                     if len(needs) == 2 else short)
        elif ((like is not None and like.complete)
              or (danmaku is not None and danmaku.done)):
            detail = '粉丝牌未点亮 · 点亮任务已提交'
            short = '未点亮 · 点亮任务已提交'
            tight = short
        elif like is not None or danmaku is not None:
            detail = '粉丝牌未点亮 · 暂不可点亮'
            short = '未点亮 · 暂不可点亮'
            tight = short
        else:
            detail = short = tight = '粉丝牌未点亮'
        return f'亲密度任务  {detail}', short, tight
    parts = []
    if progress.watch and not progress.watch.complete:
        watch = _round_text('观看', progress.watch)
        if viewing_seconds is not _VIEWING_UNSET and viewing_seconds is not None:
            watch = f'{watch} · 计时 {format_viewing_time(viewing_seconds)}'
        parts.append(watch)
    if progress.danmaku and not progress.danmaku.complete:
        parts.append(_round_text('弹幕', progress.danmaku))
    tight = parts.copy()
    if progress.like and not progress.like.complete:
        parts.append(_like_text(progress.like))
        tight.append(_like_text(progress.like, tight=True))
    detail = ' · '.join(parts)
    return ('亲密度任务  ' + detail if detail else '', detail, ' · '.join(tight))


class BiliIntimacyService:
    """One shared cache keyed by room/anchor; network work stays off the GUI thread."""

    def __init__(self, host):
        self.host = host
        self.medals = MedalCatalog(host)
        self.detail_key = None
        self.enabled = False
        self.login_required = False
        self._day_checks = []
        self._verification = False
        self.entries: dict[tuple[str, int], _Entry] = {}
        self._credentials = None
        self._jobs: dict[int, tuple[str, tuple[str, int]] | tuple[str, tuple[str, int], int | None]] = {}
        self._results = SimpleQueue()
        self._request_ids = count(1)
        self.timer = QTimer(host)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self.tick)

    def configure(self, enabled: bool) -> None:
        """Enable or disable task polling; disabling hides rows and drops cached work.

        A request already sent by a worker cannot be recalled; the worker checks
        the flag again before submitting a like.
        """
        enabled = enabled is True
        self.enabled = enabled
        self._day_checks.clear()
        self.entries.clear()
        self._jobs.clear()
        if enabled:
            if not self.timer.isActive():
                self.timer.start()
            self.tick()
            return
        self.timer.stop()
        self.medals.reset()
        for tile in self._tiles():
            bar = getattr(tile, 'intimacy_bar', None)
            if bar is not None and bar.enabled:
                bar.set_enabled(False)
                self._sync_layout(tile)

    def _has_medal(self, identity):
        medals = self.medals.rooms
        return identity is not None and medals is not None and medals.lighted(*identity) is not None

    def _tiles(self):
        wall = getattr(self.host, 'wall', None)
        return tuple(getattr(wall, 'tiles', ()) or ())

    def _is_bili_tile(self, tile) -> bool:
        predicate = getattr(self.host, '_is_bili_tile', None)
        return bool(predicate(tile)) if callable(predicate) else False

    @staticmethod
    def _identity(tile):
        room = getattr(tile, 'room', {}) or {}
        rid = str(room.get('room_id') or '')
        try:
            uid = int(room.get('uid') or 0)
        except (TypeError, ValueError):
            uid = 0
        if not rid.isdigit() or uid <= 0:
            return None
        return rid, uid

    @staticmethod
    def _sync_layout(tile) -> None:
        layout = getattr(getattr(tile, 'presentation_control', None),
                         'layout_status_badges', None)
        if callable(layout):
            layout()

    def _pollable(self, tile) -> bool:
        if not getattr(tile, '_overlay_visible', False):
            return False
        checker = getattr(tile, 'isVisible', None)
        if callable(checker) and not checker():
            return False
        prop = getattr(tile, 'property', None)
        if callable(prop) and prop('pictureInPicture'):
            return False
        host = self.host
        visible = getattr(host, 'isVisible', None)
        if callable(visible) and not visible():
            return False
        minimized = getattr(host, 'isMinimized', None)
        if callable(minimized) and minimized():
            return False
        return True

    @staticmethod
    def day():
        return datetime.now(timezone(timedelta(hours=8))).date()

    def sync_account(self, cookies):
        credentials = (self.day(), *(cookies.get(name, '')
                                    for name in ('SESSDATA', 'bili_jct', 'buvid3')))
        verification = bili_request_policy.policy.verification_required()
        if credentials != self._credentials or verification != self._verification:
            self.medals.reset()
            old = self._credentials
            self._credentials = credentials
            self._verification = verification
            if old is None or old[1:] != credentials[1:]:
                self.login_required = False
                self._day_checks.clear()
            elif old[0] != credentials[0]:
                now = time.monotonic()
                self._day_checks = [now + 60, now + 300]
            self.entries.clear()
            self._jobs.clear()

    def request_medals(self, reply):
        cookies = bili._cookies()
        self.sync_account(cookies)
        if not cookies.get('SESSDATA') or self.login_required:
            reply({}, '请先登录 B 站再查看粉丝牌')
        elif self._verification:
            reply({}, '请先完成 B 站网页验证')
        else:
            self.medals.request(cookies, reply)

    def open_detail(self, key):
        """Share an explicit medal read with the task row, even for sidebar-only rooms."""
        cookies = bili._cookies()
        self.sync_account(cookies)
        if (not cookies.get('SESSDATA') or self.login_required or self._verification
                or not self._has_medal(key)):
            return
        self.detail_key = key
        entry = self.entries.setdefault(key, _Entry(target_uid=key[1]))
        now = time.monotonic()
        if (not entry.loading and not entry.liking and entry.action_refresh_at is None
                and (entry.retry_at is None or now >= entry.retry_at)
                and (entry.last_request_at is None or now - entry.last_request_at >= SHOW_REFRESH_MIN_SECONDS)):
            self._start_load(key, entry, cookies)
        if not self.timer.isActive():
            self.timer.start()

    def close_detail(self):
        self.detail_key = None
        if not self.enabled and not self._jobs:
            self.timer.stop()
            self.entries.clear()

    def refresh_queue(self):
        # Explicit sidebar refresh can discover medals lit on another device.
        if self.enabled and not self.login_required:
            self.medals.reset()
            for entry in self.entries.values():
                entry.refresh_pending = True

    def confirmed_since(self, rid, since):
        return any(key[0] == rid and entry.loaded_at is not None and not entry.loading
                   and entry.last_request_at is not None and entry.last_request_at >= since
                   and entry.loaded_at >= entry.last_request_at
                   for key, entry in self.entries.items())

    def watch_tasks(self, order, active, cookies, refresh=()):
        """Coalesce heartbeat, wall and rollover reads with visible task rows."""
        if not self.enabled:
            return {}
        self.sync_account(cookies)
        self._drain_results()
        if self.login_required or self._verification:
            return {}
        keys = {key[0]: key for tile in self._tiles()
                if self._is_bili_tile(tile) and (key := self._identity(tile))}
        tasks = {}
        now = time.monotonic()
        rollover = bool(self._day_checks and now >= self._day_checks[0])
        if rollover:
            self._day_checks = [due for due in self._day_checks if due > now]
        slots = 2 - sum(entry.loading for entry in self.entries.values())
        for rid in order:
            key = keys.get(rid)
            if not key:
                tasks[rid] = None
                continue
            entry = self.entries.setdefault(key, _Entry(target_uid=key[1]))
            progress = entry.progress
            age = now - entry.loaded_at if entry.loaded_at is not None else 0
            unfinished = (progress and progress.is_lighted and progress.watch
                          and not progress.watch.complete and progress.watch.current is not None
                          and progress.watch.limit is not None)
            capped = (progress and progress.reach_free_intimacy_limit
                      and self.host.settings.get('bili_viewing_stop_at_limit', True))
            stale = active is None and unfinished and not capped and age >= 30
            if rollover or rid in refresh or (stale and not entry.loading):
                entry.refresh_pending = True
            if (progress and not entry.loading and not progress.is_lighted and entry.unlit_checks < 2
                    and age >= (60, 300)[entry.unlit_checks]):
                entry.refresh_pending = True
            due = entry.last_request_at is None or entry.refresh_pending
            if entry.retry_at is not None:
                due = now >= entry.retry_at and (entry.failures < 3 or entry.refresh_pending)
            if (due and slots > 0 and not entry.loading and not entry.liking
                    and entry.action_refresh_at is None):
                if progress and not progress.is_lighted:
                    entry.unlit_checks += 1
                self._start_load(key, entry, cookies)
                slots -= 1
            if entry.retry_at is not None:
                tasks[rid] = progress if capped else None
            elif rid != active and (entry.loading or entry.refresh_pending):
                # A queued read can still be waiting for one of the two load slots.
                continue
            elif progress is not None and not stale:
                tasks[rid] = progress
        return tasks

    def tick(self) -> None:
        """Drain results, refresh rows shown again and update their views."""
        if not self.enabled:
            # The panel may read medal details without enabling watch reports or likes.
            if self.detail_key or self._jobs:
                self.sync_account(bili._cookies())
                self._drain_results()
            if not self.detail_key and not self._jobs:
                self.close_detail()
            return
        cookies = dict(bili._cookies())
        self.sync_account(cookies)
        self._drain_results()
        logged_in = bool(cookies.get('SESSDATA'))
        can_act = logged_in and bool(cookies.get('bili_jct'))
        now = time.monotonic()
        used_keys = set()
        tiles = self._tiles()
        for tile in tiles:
            bar = getattr(tile, 'intimacy_bar', None)
            if bar is None:
                continue
            identity = self._identity(tile) if self._is_bili_tile(tile) else None
            visible = self._pollable(tile)
            if not logged_in or self.login_required or self._verification:
                identity = None
            if identity:
                used_keys.add(identity)
                if visible:
                    self.medals.request(cookies)
            if not self._has_medal(identity):
                if bar.enabled:
                    self._display(tile, bar, IntimacyRowView())
                if identity in self.entries:
                    self.entries[identity].visible = False
                    self.entries[identity].action_refresh_at = None
                continue
            key = identity
            entry = self.entries.setdefault(key, _Entry(target_uid=key[1]))
            if visible and not entry.visible:
                entry.show_refresh_pending = True
            elif not visible:
                entry.show_refresh_pending = False
            entry.visible = visible
            action_due = (entry.action_refresh_at is not None
                          and now >= entry.action_refresh_at)
            action_pending = (entry.action_refresh_at is not None
                              and not action_due)
            due = False
            if not entry.loading and not entry.liking:
                if action_due:
                    due = True
                elif not action_pending and visible:
                    if entry.show_refresh_pending:
                        if (entry.last_request_at is None
                                or now - entry.last_request_at
                                >= SHOW_REFRESH_MIN_SECONDS):
                            due = True
                    elif entry.retry_at is not None and now >= entry.retry_at and entry.failures < 3:
                        due = True
            if due:
                self._start_load(key, entry, cookies)
                if action_due:
                    entry.action_refresh_at = None
                if visible and entry.show_refresh_pending:
                    entry.show_refresh_pending = False
            view = self._view_for(tile, entry, cookies, now, can_act)
            self._display(tile, bar, view)
        detail = self.entries.get(self.detail_key)
        if detail is not None:
            used_keys.add(self.detail_key)
            if (detail.action_refresh_at is not None and now >= detail.action_refresh_at
                    and not detail.loading and not detail.liking and self._has_medal(self.detail_key)):
                detail.action_refresh_at = None
                self._start_load(self.detail_key, detail, cookies)
        for key in list(self.entries):
            if key not in used_keys:
                entry = self.entries[key]
                if not entry.loading and not entry.liking:
                    del self.entries[key]

    def _display(self, tile, bar, view):
        enabled = bool(view.text)
        changed = bar.set_view(view)
        if bar.enabled != enabled:
            bar.set_enabled(enabled)
            changed = True
        if changed:
            self._sync_layout(tile)

    def _view_for(self, tile, entry: _Entry, cookies: dict, now: float,
                  can_act: bool) -> IntimacyRowView:
        progress = entry.progress
        if progress is None:
            return IntimacyRowView()
        if progress.is_lighted and not any(task and not task.complete
                                            for task in (progress.watch, progress.danmaku, progress.like)):
            return IntimacyRowView()
        if entry.action_error:
            detail = entry.action_error
            if not detail.startswith('点赞失败'):
                detail = f'点赞失败：{detail}'
            return IntimacyRowView(
                text=f'亲密度任务  {detail}',
                short_text='点赞失败，可重试', action='重试' if can_act else '',
                action_tip='重新向 B 站提交剩余点赞',
                action_enabled=bool(can_act and tile.room.get('live') and not entry.loading),
                tooltip=entry.action_error,
            )
        if entry.liking:
            return IntimacyRowView(
                text='亲密度任务  正在点赞…', short_text='正在点赞…',
                tooltip='正在向 B 站发送点赞请求，请稍候')
        viewing = getattr(self.host, 'bili_viewing', None)
        rid = str(tile.room.get('room_id') or '')
        status_for = getattr(viewing, 'queue_status', None)
        status = status_for(rid) if callable(status_for) else ''
        if (entry.sent_at is not None
                and now - entry.sent_at < ACTION_REFRESH_SECONDS
                and not (progress.like is not None and progress.like.complete)):
            return IntimacyRowView(
                text='亲密度任务  点赞已发送，等待 B 站刷新',
                short_text='点赞已发送，等待刷新',
                tooltip=f'已向 B 站提交 {entry.sent_amount} 次点赞，正在等待任务状态刷新')
        elapsed = getattr(viewing, 'elapsed_seconds', None)
        viewing_seconds = elapsed(rid) if callable(elapsed) else _VIEWING_UNSET
        if (progress.is_lighted and progress.reach_free_intimacy_limit
                and self.host.settings.get('bili_viewing_stop_at_limit', True)):
            full = short = tight = '免费亲密度已达上限'
            if progress.like and not progress.like.complete:
                full += f' · {_like_text(progress.like)}'
        elif status and progress.is_lighted and progress.watch and not progress.watch.complete:
            tight = f"{status} · {_round_text('观看', progress.watch)}"
            short = tight
            if viewing_seconds is not None and viewing_seconds is not _VIEWING_UNSET:
                short += f' · 计时 {format_viewing_time(viewing_seconds)}'
                count_for = getattr(viewing, 'report_count', None)
                if callable(count_for):
                    short += f' · 已上报 {count_for(rid)} 次'
            parts = [short]
            if progress.danmaku and not progress.danmaku.complete:
                parts.append(_round_text('弹幕', progress.danmaku))
            if progress.like and not progress.like.complete:
                parts.append(_like_text(progress.like))
            full = ' · '.join(parts)
        else:
            full, short, tight = summarize_progress(progress, viewing_seconds=viewing_seconds)
        like = progress.like
        label = ''
        tip = ''
        if like is not None and like.actionable:
            if can_act:
                label = '点赞点亮' if like.lighting else '点赞'
                tip = (f'一次点赞 {like.amount} 次，点亮粉丝牌'
                       if like.lighting else f'一次补齐剩余 {like.amount} 个赞')
        enabled = bool(can_act and tile.room.get('live') and not entry.loading)
        if label and not enabled and can_act:
            tip += '（开播后才能点赞）'
        tooltip = full
        if tip:
            tooltip = f'{full}；{tip}'
        if not can_act and like is not None and like.actionable:
            tooltip += '；B 站登录状态不完整，请重新登录'
        return IntimacyRowView(
            text=full, short_text=short, tight_text=tight,
            action=label, action_tip=tip,
            action_enabled=bool(enabled and label), tooltip=tooltip)

    def _start_load(self, key: tuple[str, int], entry: _Entry,
                    cookies: dict) -> None:
        entry.last_request_at = time.monotonic()
        entry.refresh_pending = False
        entry.retry_at = None
        entry.loading = True
        entry.error = ''
        request_id = next(self._request_ids)
        self._jobs[request_id] = ('load', key)
        Thread(target=self._load_worker,
               args=(request_id, key[1], dict(cookies)), daemon=True).start()

    def _load_worker(self, request_id: int, target_uid: int, cookies: dict) -> None:
        try:
            progress = fetch_progress(target_uid, cookies)
        except Exception as error:  # A worker must report every failure to the GUI.
            self._results.put(('load', request_id, None, error))
        else:
            self._results.put(('load', request_id, progress, None))

    def request_like(self, tile) -> None:
        """Start one explicit submission for ``tile`` and ignore repeats while busy.

        No-op when disabled, loading, already liking, offline, signed out, or when
        the latest server snapshot has no actionable like task.
        """
        self.request_room_like(self._identity(tile), tile.room.get('live'))

    def request_room_like(self, identity, live):
        if not self.enabled or self.login_required or bili_request_policy.policy.verification_required():
            return
        cookies = dict(bili._cookies())
        self.sync_account(cookies)
        if not self._has_medal(identity):
            return
        entry = self.entries.get(identity)
        if entry is None or entry.loading or entry.liking:
            return
        progress = entry.progress
        if (progress is None or progress.like is None
                or not progress.like.actionable or not live):
            return
        if not (cookies.get('SESSDATA') and cookies.get('bili_jct')):
            return
        if (entry.sent_at is not None
                and time.monotonic() - entry.sent_at < ACTION_REFRESH_SECONDS
                and not progress.like.complete):
            return
        entry.liking = True
        entry.action_error = ''
        request_id = next(self._request_ids)
        manager = getattr(self.host, 'plugins', None)
        snapshot = manager.credentials('bilibili') if manager else None
        self._jobs[request_id] = ('like', identity, snapshot.generation if snapshot else None)
        Thread(target=self._like_worker,
               args=(request_id, identity, cookies), daemon=True).start()
        self.tick()

    def note_danmaku_sent(self, room_id: str) -> None:
        """Schedule one task refresh one second after an existing danmaku send.

        The schedule is independent of overlay visibility, so the refreshed
        state is already cached the next time the row is shown. Repeating a
        send within the delay resets the single pending refresh.
        """
        if not self.enabled:
            return
        room_id = str(room_id or '')
        now = time.monotonic()
        for tile in self._tiles():
            if (str(tile.room.get('room_id') or '') != room_id
                    or not self._is_bili_tile(tile)):
                continue
            identity = self._identity(tile)
            if not self._has_medal(identity):
                return
            entry = self.entries.get(identity)
            if entry is None:
                entry = _Entry(target_uid=identity[1])
                self.entries[identity] = entry
            entry.action_refresh_at = now + ACTION_REFRESH_SECONDS
            return

    def _like_worker(self, request_id: int, identity: tuple[str, int],
                     cookies: dict) -> None:
        room_id, anchor_uid = identity
        progress = None
        sent = 0
        try:
            progress = fetch_progress(anchor_uid, cookies)
            like = progress.like
            if like is None or like.complete:
                self._results.put(('like', request_id, progress, 0, None))
                return
            if not like.actionable:
                raise IntimacyError('无法计算本次点赞数量，请稍后重试')
            amount = like.amount
            if not self.enabled or self.login_required:
                raise IntimacyError('亲密度任务已暂停，未发送点赞')
            current = bili._cookies()
            if any(current.get(name, '') != cookies.get(name, '')
                   for name in ('SESSDATA', 'bili_jct', 'buvid3')):
                raise IntimacyError('B 站登录状态已变化，请重试')
            account_uid = bili.my_uid()
            if not account_uid:
                raise IntimacyError('B 站登录已失效，请重新登录')
            send_likes(room_id, anchor_uid, account_uid,
                       cookies.get('bili_jct', ''), amount, cookies)
            sent = amount
            self._results.put(('like', request_id, progress, sent, None))
        except Exception as error:  # report, never automatically retry a like request
            self._results.put(('like', request_id, progress, sent, error))

    def _drain_results(self) -> None:
        while True:
            try:
                item = self._results.get_nowait()
            except Empty:
                return
            kind, request_id = item[0], item[1]
            job = self._jobs.pop(request_id, None)
            if job is None or job[0] != kind:
                continue
            key = job[1]
            entry = self.entries.get(key)
            if entry is None:
                continue
            now = time.monotonic()
            if isinstance(item[-1], LoginRequired):
                self.login_required = True
                self.entries.clear()
                self._jobs.clear()
                continue
            if kind == 'load':
                _, _, progress, error = item
                entry.loading = False
                if error:
                    entry.error = _error_text(error)
                    entry.failures += 1
                    # A failed refresh cannot lift a confirmed cap or authorize stale actions.
                    if entry.progress and entry.progress.reach_free_intimacy_limit:
                        entry.progress = IntimacyProgress(entry.progress.is_lighted, reach_free_intimacy_limit=True)
                    else:
                        entry.progress = None
                    entry.loaded_at = None
                    entry.retry_at = now + max(RETRY_SECONDS, getattr(error, 'remaining', 0))
                else:
                    entry.failures = 0
                    if progress.is_lighted:
                        entry.unlit_checks = 0
                    entry.progress = progress
                    entry.loaded_at = now
                    entry.error = ''
                    entry.retry_at = None
                    if (entry.action_error
                            and (progress.like is None
                                 or not progress.like.actionable)):
                        entry.action_error = ''
                continue
            _, _, progress, sent, error = item
            entry.liking = False
            if progress is not None:
                entry.progress = progress
                entry.loaded_at = now
            if error:
                entry.action_error = _error_text(error)
                entry.retry_at = now + RETRY_SECONDS
            else:
                entry.action_error = ''
                entry.error = ''
                entry.last_request_at = now
                entry.retry_at = None
                if sent:
                    entry.sent_at = now
                    entry.sent_amount = sent
                    if len(job) == 3 and job[2] is not None:
                        from .local_interactions import confirmed
                        confirmed(self.host.plugins, job[2], key[0], 'like', quantity=sent)
                    entry.action_refresh_at = now + ACTION_REFRESH_SECONDS
