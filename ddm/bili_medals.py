"""Account-scoped Bilibili medal membership shared by task rows and the priority picker."""
from time import monotonic

from PySide6.QtCore import QObject

from . import bili, bili_intimacy
from .online_tasks import OnlineTask


class MedalCatalog(QObject):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.rooms = None
        self._task = None
        self._cookies = None
        self._listeners = []
        self._retry_at = 0

    def reset(self):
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

        def load(cancelled, _progress):
            try:
                return bili_intimacy.fetch_my_medals(cookies, lambda: cancelled() or bili._cookies() != cookies), ''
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
