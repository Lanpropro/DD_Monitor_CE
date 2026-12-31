"""Account-scoped Bilibili medal membership shared by task rows and the priority picker."""
from contextlib import contextmanager
from threading import Lock
from time import monotonic

from PySide6.QtCore import QObject, Signal

from . import bili, bili_intimacy
from .bili_request_policy import policy
from .online_tasks import OnlineTask


class MedalWear:
    """Worker-side ordering of catalog refreshes, manual wear and wear + send."""
    def __init__(self, lock, changed):
        self.lock = lock
        self.changed = changed
        self.revision = bili._LOGIN_REVISION
        self.active = True
        self.index = None

    def _check(self, cookies, still_current):
        current = bili._cookies()
        if (not self.active or not still_current() or self.revision != bili._LOGIN_REVISION
                or any(current.get(k) != cookies.get(k) for k in ('SESSDATA', 'bili_jct'))):
            raise bili_intimacy.IntimacyError('登录状态或直播间已变化')
        if policy.verification_required():
            raise bili_intimacy.IntimacyError('请先完成 B 站网页验证')
        if self.index is None:
            raise bili_intimacy.IntimacyError('无法确认粉丝牌列表')

    def _wear(self, medal_id, cookies, still_current):
        if type(medal_id) is not int or medal_id <= 0:
            raise bili_intimacy.IntimacyError('无法确认本房粉丝牌编号')
        if self.index.worn_id == medal_id:
            return
        try:
            bili_intimacy.wear_medal(medal_id, cookies,
                                     before_post=lambda: self._check(cookies, still_current))
        except bili_intimacy.IntimacyError:
            raise
        except Exception as exc:
            # A timeout may have changed the remote account. Never skip the next wear.
            self.index.worn_id = None
            self.changed()
            raise bili_intimacy.IntimacyError('未能确认佩戴结果，请刷新后查看') from exc
        self.index.worn_id = medal_id
        self.changed()

    def manual(self, medal_id, cookies, still_current):
        with self.lock:
            self._check(cookies, still_current)
            if not any(item['id'] == medal_id for item in self.index.records.values()):
                raise bili_intimacy.IntimacyError('粉丝牌列表已变化，请刷新后查看')
            self._wear(medal_id, cookies, still_current)

    @contextmanager
    def for_send(self, room_id, uid, cookies, still_current):
        with self.lock:
            try:
                self._check(cookies, still_current)
                if self.index.lighted(room_id, uid) is not None:
                    item = self.index.records.get(str(uid), {})
                    self._wear(item.get('id'), cookies, still_current)
                    self._check(cookies, still_current)
            except bili_intimacy.IntimacyError as exc:
                raise ValueError(f'粉丝牌切换失败，弹幕未发送。{exc}') from exc
            # Keep the account reserved until the message POST returns, even if it fails.
            yield


class MedalCatalog(QObject):
    wornChanged = Signal()

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.wear = MedalWear(Lock(), self.wornChanged.emit)
        self.rooms = None
        self._task = None
        self._cookies = None
        self._listeners = []
        self._retry_at = 0

    def reset(self):
        self.wear.active = False
        self.wear = MedalWear(self.wear.lock, self.wornChanged.emit)
        if self._task is not None:
            self._task.requestInterruption()
            self._task = None
        self.rooms = None
        self._cookies = None
        self._retry_at = 0
        self._notify('状态已变化，请重新打开名单')

    def request(self, cookies, reply=None):
        # One read per account/day or explicit refresh. Opening the picker
        # asks for fresh lighting states and can join an in-flight read.
        if reply is not None:
            self._listeners.append(reply)
        elif self.rooms is not None or monotonic() < self._retry_at:
            return
        if self._task is not None:
            return

        wear = self.wear

        def load(cancelled, _progress):
            def stale():
                return not wear.active or cancelled() or bili._cookies() != cookies

            try:
                with wear.lock:
                    # Keep the old display during refresh, but only authorize a complete read.
                    wear.index = None
                    index = bili_intimacy.fetch_my_medals(cookies, stale)
                    if stale():
                        return {}, '登录状态已变化，请重新读取粉丝牌'
                    wear.index = index
                    return index, ''
            except bili_intimacy.LoginRequired:
                return {}, 'B 站登录已失效，请重新登录'
            except bili_intimacy.IntimacyError as exc:
                return {}, str(exc)
            except Exception:
                return {}, '粉丝牌读取失败，请重新打开名单'

        task = self._task = OnlineTask(load, None, self)
        task.finished.connect(self._finished)
        self.host._platform_info_running.add(task)
        self._cookies = cookies
        task.start()

    def _finished(self):
        task = self.sender()
        self.host._platform_info_running.discard(task)
        task.deleteLater()
        if task is not self._task or self.host._closing:
            return
        self._task = None
        rooms, error = task.result or ({}, '粉丝牌读取失败，请重新打开名单')
        if self._cookies != bili._cookies():
            self.reset()
            return
        self._cookies = None
        if error:
            self._retry_at = monotonic() + 60
        else:
            self.rooms = rooms
        self._notify(error)

    def _notify(self, error):
        listeners, self._listeners = self._listeners, []
        for reply in listeners:
            reply({} if error else self.rooms, error)
