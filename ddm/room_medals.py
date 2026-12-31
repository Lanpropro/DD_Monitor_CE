"""One host-side view of the signed-in viewer's Bilibili medals."""
from time import monotonic

from PySide6.QtCore import QObject, Signal

from . import bili, bili_intimacy
from .bili_request_policy import policy
from .online_tasks import OnlineTask


class RoomMedals(QObject):
    changed = Signal()

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.service = host.bili_intimacy
        self.service.medals.wornChanged.connect(self.changed)
        self.service.timer.timeout.connect(self._sync_detail)
        self._cookies = None
        self._loading = False
        self._retry = 0
        self._wear = None
        self._selection = self._key = self._last = None
        self.error = self.message = ''
        self._stopped = False

    @property
    def _index(self):
        if self._stopped or self._cookies != bili._cookies() or self.service.login_required:
            return None
        return self.service.medals.rooms

    @property
    def busy(self):
        entry = self.service.entries.get(self._key)
        return bool(self._loading or self._wear or (entry and (entry.loading or entry.liking)))

    def ensure(self, *, refresh=False):
        if self._stopped or self.host._closing:
            return
        cookies = bili._cookies()
        switched = self._cookies != cookies
        if switched:
            self.close_detail()
            if self._wear:
                self._wear.requestInterruption()
                self._wear = None
            self._cookies = cookies
            self._loading = False
            self._retry = 0
        self.service.sync_account(cookies)
        if not cookies.get('SESSDATA') or self.service.login_required or policy.verification_required():
            self.error = '请先完成 B 站网页验证' if policy.verification_required() else '请先登录 B 站'
            if switched:
                self.changed.emit()
            return
        if self._loading or (not refresh and monotonic() < self._retry):
            return
        if not refresh and self._index is not None and self.service.medals.wear.index is not None:
            if switched:
                self.changed.emit()
            return
        # Bind the reply to this read, including refreshes with equal credentials.
        self._cookies = cookies
        self._loading = True
        self.error = ''
        if switched:
            self.changed.emit()  # Clear previous account chips before the worker returns.

        def received(_index, error):
            if self._stopped or cookies is not self._cookies:
                return
            self._loading = False
            if cookies != bili._cookies():
                return
            self.error = error
            if error:
                self._retry = monotonic() + 60
            else:
                self._retry = 0
                if self._selection:
                    self._open_detail()
            self.changed.emit()

        self.service.request_medals(received)

    def lookup(self, room_id, uid=0):
        index = self._index
        if index is None or index.lighted(room_id, uid) is None:
            return {}
        rid = str(room_id)
        owner = str(uid) if str(uid) in index.by_uid else index.by_room.get(rid, ('',))[0]
        record = index.records.get(owner)
        if not record:
            return {}
        item = dict.fromkeys(('current', 'next', 'today', 'limit', 'likes'))
        item.update(record, like_enabled=False, like_hint='')
        if self._key == (rid, item['uid']):
            self._describe_like(item)
        return item

    def all_medals(self):
        index = self._index
        return [item.copy() for item in index.records.values()] if index else []

    def worn(self):
        index = self._index
        if index is not None and index.worn_id is None:
            return None
        if not index or not index.worn_id:
            return {}
        return next((m.copy() for m in index.records.values() if m['id'] == index.worn_id), {})

    def detail(self, room_id, uid=0, *, refresh=False):
        selection = (str(room_id), uid)
        if self._selection and self._selection != selection:
            self.close_detail()
        self.ensure(refresh=refresh)
        self._selection = selection
        self.message = ''
        if not self._loading and self._index is not None:
            self._open_detail()
        self.changed.emit()

    def _open_detail(self):
        medal = self.lookup(*self._selection)
        if not medal:
            self._key = None
            self.service.close_detail()
            self.error = '当前账号没有这个房间的粉丝牌'
            return
        self.error = ''
        self._key = self._selection[0], medal['uid']
        self.service.open_detail(self._key)
        self._last = None
        self._sync_detail()

    def close_detail(self):
        self._selection = self._key = self._last = None
        self.service.close_detail()
        self.message = ''

    def _sync_detail(self):
        if not self._key or self._stopped:
            return
        if self._cookies != bili._cookies() or self.service.login_required:
            self.close_detail()
            self.error = '登录状态已变化，请重新打开粉丝牌'
            self.changed.emit()
            return
        entry = self.service.entries.get(self._key)
        if not entry:
            return
        state = (entry.loading, entry.liking, entry.loaded_at, entry.error,
                 entry.action_error, entry.sent_at, entry.action_refresh_at)
        if self._last == state:
            return
        self._last = state
        index = self._index
        item = index.records.get(str(self._key[1])) if index else None
        if entry.progress and item:
            lit = entry.progress.is_lighted
            item.update(entry.progress.medal_stats, lighted=lit)
            index.by_uid[str(item['uid'])] = lit
            if item['room_id'] in index.by_room:
                index.by_room[item['room_id']] = str(item['uid']), lit
        self.error = entry.error or entry.action_error
        self.changed.emit()

    def _live(self):
        rid, uid = self._key
        for tile in self.service._tiles():
            if self.service._identity(tile) == self._key and self.service._is_bili_tile(tile):
                return bool(tile.room.get('live'))
        return any(str(room.get('room_id')) == rid and room.get('live')
                   and str(room.get('uid') or uid) == str(uid) for room in self.host.sidebar.rooms())

    def _describe_like(self, item):
        entry = self.service.entries.get(self._key)
        if not entry:
            return
        task = entry.progress.like if entry.progress else None
        if entry.liking:
            item['like_hint'] = '正在点赞…'
        elif entry.action_refresh_at:
            item['like_hint'] = f'已提交 {entry.sent_amount} 次点赞，正在刷新'
        elif task and task.actionable:
            item['likes'] = task.amount
            if not self.service.enabled:
                item['like_hint'] = '开启观看上报后可点赞'
            elif not self._cookies.get('bili_jct'):
                item['like_hint'] = '请重新登录 B 站后点赞'
            elif not self._live():
                item['like_hint'] = '开播后可点赞'
            else:
                item['like_enabled'] = not self.busy
        elif entry.sent_at:
            item['like_hint'] = f'已提交 {entry.sent_amount} 次点赞'

    def like(self, room_id, uid=0):
        item = self.lookup(room_id, uid)
        if item.get('like_enabled') and not self.host._closing:
            self.message = ''
            self.service.request_room_like(self._key, self._live())
            self._sync_detail()

    def prepare_send(self, ready):
        """Join the host's existing list read without waiting on the GUI thread."""
        self.ensure()
        if self._loading:
            def received(index, error):
                if error or index is not self._index:
                    ready(error=(error or '粉丝牌列表已变化') + '，弹幕未发送')
                else:
                    ready(self.service.medals.wear.for_send)
            self.service.request_medals(received)
        elif self._index is None or self.service.medals.wear.index is None:
            ready(error=(self.error or '无法读取粉丝牌') + '，弹幕未发送')
        else:
            ready(self.service.medals.wear.for_send)

    def wear(self, medal_id):
        if (self.busy or self._stopped or self.host._closing or not self._key
                or type(medal_id) is not int or medal_id <= 0
                or not any(item['id'] == medal_id for item in self.all_medals())
                or (self.worn() or {}).get('id') == medal_id):
            return
        cookies = self._cookies
        wear = self.service.medals.wear

        def send(cancelled, _progress):
            try:
                wear.manual(medal_id, cookies, lambda: not cancelled())
            except bili_intimacy.IntimacyError as exc:
                return str(exc)
            except Exception:
                return '未能确认佩戴结果，请刷新后查看'
            return ''

        task = self._wear = OnlineTask(send, None, self)
        task.finished.connect(self._wear_finished)
        self.host._platform_info_running.add(task)
        self.error = ''
        self.message = '正在更新佩戴…'
        task.start()
        self.changed.emit()

    def _wear_finished(self):
        task = self.sender()
        self.host._platform_info_running.discard(task)
        task.deleteLater()
        if task is not self._wear:
            return
        self._wear = None
        index = self._index
        if not index or self.host._closing:
            return
        if task.result == '':
            self.message = '已更新所有直播间的佩戴'
        else:
            self.message = ''
            self.error = task.result or '未能确认佩戴结果，请刷新后查看'
        self.changed.emit()

    def shutdown(self):
        self._stopped = True
        self.close_detail()
        if self._wear:
            self._wear.requestInterruption()
