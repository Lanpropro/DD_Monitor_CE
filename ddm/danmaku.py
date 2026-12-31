"""弹幕接入：一路一个后台线程，用 blivedm 连 B 站的弹幕服务器。

blivedm 是异步库，这里为每个房间在 Python 线程里跑一个独立的事件循环；
收到的消息通过 Qt 信号回到界面线程（跨线程发信号本身是安全的）。
"""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
import http.cookies
import json
import logging
import random
import sys
import threading
import time

from PySide6.QtCore import QObject, Qt, Signal

from . import bili_room_events, qt_lifecycle

from . import bili
from . import config as config_module
from .bili_request_policy import RequestPaused, policy
from .danmaku_level_filter import identity, level_number
from .super_chat_model import normalize as normalize_super_chat

# blivedm 在原仓库根目录，独立版也放在项目根目录
if config_module.REPO not in sys.path:
    sys.path.insert(0, config_module.REPO)

try:
    import aiohttp
    import yarl
    import blivedm
    from blivedm.clients import ws_base as blivedm_ws_base
    IMPORT_ERROR = ""
    # blivedm 会把没处理的消息类型（LIKE_INFO_V3_CLICK、INTERACT_WORD_V2…）
    # 一条条写进 stderr，控制台会被刷屏，这里只留错误
    logging.getLogger("blivedm").setLevel(logging.ERROR)
    logging.getLogger("blivedm").propagate = False
except Exception as error:              # noqa: BLE001
    # aiohttp / brotli 没装时，弹幕用不了，但别让整个程序起不来
    aiohttp = None
    blivedm = None
    blivedm_ws_base = None
    IMPORT_ERROR = f"{type(error).__name__}: {error}"


class DanmakuEvents(QObject):
    """One GUI relay per main window. Queued events keep the exact source."""
    message = Signal(object, dict)
    status = Signal(object, str)
    finished = Signal(str, object)

    @qt_lifecycle.construction
    def __init__(self, parent):
        super().__init__(parent)
        self.message.connect(parent._on_danmaku_message, Qt.QueuedConnection)
        self.status.connect(parent._on_danmaku_status, Qt.QueuedConnection)
        self.finished.connect(parent._on_danmaku_finished, Qt.QueuedConnection)


class _StandaloneSignals(QObject):
    """Keep the direct client interface for standalone connection probes."""
    message = Signal(dict)
    status = Signal(str)
    finished = Signal()


class DanmakuClient(threading.Thread):
    """每条订阅有独立的停止标记和 asyncio 循环，切房不复用旧连接。"""

    def __init__(self, room_id: str, parent=None, *, events=None):
        super().__init__(name="bili-danmaku")
        self.room_id = str(room_id)
        self._events = events
        if events is None:
            self._signals = _StandaloneSignals(parent)
            self.message, self.status = self._signals.message, self._signals.status
            self.finished = self._signals.finished
        self._loop = None
        self._client = None
        self._stopped = threading.Event()
        self.alerts_only = False
        qt_lifecycle.task_created(self, 'receive')

    def load_activities(self):
        loop, client = self._loop, self._client
        if loop is None or not client or not client.room_id or self._stopped.is_set():
            return
        task = self._load_activities(client)
        try:
            asyncio.run_coroutine_threadsafe(task, loop)
        except RuntimeError:  # The receiver stopped while the GUI processed its status.
            task.close()

    async def _load_activities(self, client):
        for event in await asyncio.to_thread(bili_room_events.snapshot, client.room_id):
            if self._stopped.is_set() or client is not self._client:
                return
            self._emit_message(event)

    def _emit_message(self, event):
        if self._events is None:
            self.message.emit(event)
        else:
            self._events.message.emit(self, event)

    def _emit_status(self, text):
        if self._events is None:
            self.status.emit(text)
        else:
            self._events.status.emit(self, text)

    def isRunning(self):
        return self.is_alive()

    def wait(self, msecs=None):
        self.join(None if msecs is None else msecs / 1000)
        return not self.is_alive()

    # ---- 线程外控制 ----
    def stop(self) -> None:
        """让事件循环把客户端停掉（线程结束后调用也没关系）。"""
        self._stopped.set()
        loop, client = self._loop, self._client
        if loop is None or client is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(client.stop)
        except RuntimeError:            # 循环已经停了
            pass

    # ---- 线程里跑 ----
    def run(self) -> None:
        try:
            self._receive()
        finally:
            if self._events is None:
                self.finished.emit()
            else:
                self._events.finished.emit(self.room_id, self)

    @qt_lifecycle.running
    def _receive(self) -> None:
        if self._stopped.is_set():
            return
        if blivedm is None:
            self._emit_status(f"弹幕组件不可用（{IMPORT_ERROR}）")
            return
        try:
            room_id = int(self.room_id)
        except ValueError:
            self._emit_status("这个直播间没有弹幕（房间号不是数字）")
            return
        try:
            asyncio.run(self._main(room_id))
        except Exception as error:      # noqa: BLE001
            self._emit_status(f"弹幕连接出错：{error}")

    async def _main(self, room_id: int) -> None:
        self._loop = asyncio.get_running_loop()
        try:
            cookies = http.cookies.SimpleCookie()
            for name, value in bili._cookies().items():
                cookies[name] = value
                cookies[name]["domain"] = "bilibili.com"
            async with aiohttp.ClientSession(
                    headers=bili.HEADERS,
                    timeout=aiohttp.ClientTimeout(total=None, connect=15)) as session:
                session.cookie_jar.update_cookies(cookies)
                try:
                    if self._stopped.is_set():
                        return
                    self._emit_status("连接中…")
                    client = _Client(room_id, session=session, on_status=self._emit_status)
                    client.set_handler(_Handler(self._emit_message, self))
                    self._client = client
                    client.start()
                    if self._stopped.is_set():
                        client.stop()
                    await client.join()
                finally:
                    client = self._client
                    self._client = None
                    if client is not None:
                        await client.stop_and_close()
        finally:
            self._loop = None


if blivedm is not None:
    _ClientBase = blivedm.BLiveClient
    _HandlerBase = blivedm.BaseHandler
else:                                     # 上游库缺失时的占位，保证模块能导入

    class _ClientBase:
        pass

    class _HandlerBase:
        pass


class _Client(_ClientBase):
    """共用持久化的浏览器身份，初始化和重连时刷新签名凭据。"""

    def __init__(self, room_id, *, session=None, hosts=None, token="", on_status=None):
        super().__init__(room_id, session=session)
        self._room_id = int(room_id)
        self._room_owner_uid = 0
        self._host_server_list = list(hosts or [])
        self._host_server_token = token or None
        self._on_status = on_status
        self._authenticated = False
        self._auth_failed = False
        self._stopping = False
        self._authenticated_at = None
        self._consecutive_retries = 0
        self._paused_until = 0.0
        self.set_reconnect_policy(self._reconnect_delay)

    def _reconnect_delay(self, _attempt, _total):
        self._consecutive_retries += 1
        remaining = self._paused_until - time.monotonic()
        if remaining > 0:
            return remaining + random.uniform(0, 1)
        if self._consecutive_retries == 1:
            return 1.0
        delay = 2 ** min(self._consecutive_retries - 1, 5)
        return delay + random.uniform(0, delay / 2)

    def _pause_connection(self, error):
        self._auth_failed = True
        self._need_init_room = True
        if not error.verification:
            self._paused_until = time.monotonic() + error.remaining
        if self._on_status is not None:
            self._on_status(str(error))
        return aiohttp.ClientConnectionError(str(error))

    @asynccontextmanager
    async def _uid_request(self):
        async with policy.async_slot("account"):
            async with super()._uid_request() as response:
                yield response

    def _inspect_uid_response(self, response, payload=None):
        policy.inspect("account", response.status, response.headers, payload, url=blivedm.clients.web.UID_INIT_URL)

    @asynccontextmanager
    async def _open_websocket(self, retry_count):
        async with AsyncExitStack() as connection:
            try:
                async with policy.async_slot("danmaku"):
                    try:
                        websocket = await connection.enter_async_context(super()._open_websocket(retry_count))
                    except aiohttp.WSServerHandshakeError as error:
                        policy.inspect("danmaku", error.status, error.headers)
                        raise
            except RequestPaused as error:
                raise self._pause_connection(error) from error
            yield websocket

    async def init_room(self) -> bool:
        """UID、设备 Cookie、token 和 WebSocket 来自同一个会话快照。"""
        if self._uid is None:
            try:
                ready = await self._init_uid()
            except RequestPaused as error:
                raise self._pause_connection(error) from error
            except (aiohttp.ClientError, OSError, ValueError, KeyError, TypeError) as error:
                raise aiohttp.ClientConnectionError("Unable to initialize danmaku user") from error
            if not ready:
                raise aiohttp.ClientConnectionError("Unable to initialize danmaku user")
        if not self._get_buvid():
            await self._init_buvid()
        cookies = {name: cookie.value for name, cookie in
                   self._session.cookie_jar.filter_cookies(yarl.URL(blivedm.clients.web.UID_INIT_URL)).items()}
        try:
            real_id, token, hosts, owner = await asyncio.to_thread(
                bili.danmaku_conf, str(self._tmp_room_id), cookies=cookies,
                user_agent=self._session.headers.get("User-Agent", bili.UA), include_owner=True)
        except RequestPaused as error:
            raise self._pause_connection(error) from error
        except (OSError, ValueError) as error:
            raise aiohttp.ClientConnectionError("Unable to load danmaku servers") from error
        if not hosts:
            if self._on_status is not None:
                self._on_status("拿不到弹幕服务器，准备重试…（网络或风控问题）")
            raise aiohttp.ClientConnectionError("No danmaku servers available")
        self._room_id = real_id or self._tmp_room_id
        self._room_owner_uid = owner
        self._host_server_list = list(hosts)
        self._host_server_token = token or None
        return True

    async def _init_buvid(self):
        try:
            value = await asyncio.to_thread(bili.ensure_buvid3)
        except RequestPaused as error:
            raise self._pause_connection(error) from error
        except (OSError, ValueError) as error:
            raise aiohttp.ClientConnectionError("Unable to initialize browser identity") from error
        cookies = http.cookies.SimpleCookie()
        cookies["buvid3"] = value
        cookies["buvid3"]["domain"] = "bilibili.com"
        self._session.cookie_jar.update_cookies(cookies)
        return True

    async def _on_ws_connect(self):
        self._authenticated = False
        self._auth_failed = False
        if self._on_status is not None:
            self._on_status("连接中…")
        await super()._on_ws_connect()

    async def _parse_business_message(self, header, body):
        """必须等服务端鉴权响应成功，才能向界面报告“已连接”。"""
        auth_reply = header.operation == blivedm_ws_base.Operation.AUTH_REPLY
        try:
            if auth_reply:
                policy.inspect("danmaku", payload=json.loads(body), url="AUTH_REPLY")
            await super()._parse_business_message(header, body)
        except RequestPaused as error:
            raise self._pause_connection(error) from error
        except blivedm_ws_base.AuthError:
            self._auth_failed = True
            if self._on_status is not None:
                self._on_status("弹幕鉴权失败，准备切换服务器…")
            raise
        if auth_reply:
            self._authenticated = True
            self._authenticated_at = time.monotonic()
            if self._on_status is not None:
                self._on_status("已连接")

    async def _on_ws_close(self):
        was_authenticated = self._authenticated
        if self._authenticated_at is not None and time.monotonic() - self._authenticated_at >= 15:
            self._consecutive_retries = 0
        self._authenticated_at = None
        await super()._on_ws_close()
        self._authenticated = False
        if self._stopping or self._on_status is None or self._auth_failed:
            return
        if was_authenticated:
            self._on_status("弹幕连接中断，准备重连…")
        else:
            self._on_status("弹幕连接失败，准备切换服务器…")

    def stop(self):
        self._stopping = True
        super().stop()

    async def _on_before_ws_connect(self, retry_count):
        self._authenticated = False
        try:
            policy.check("danmaku")
        except RequestPaused as error:
            raise self._pause_connection(error) from error
        if retry_count:
            self._need_init_room = True  # 普通断线也刷新凭据，不等到鉴权拒绝后才换 token。
        if self._on_status is not None:
            self._on_status(f"重连中…（第 {retry_count} 次）" if retry_count else "连接中…")
        await super()._on_before_ws_connect(retry_count)


class _Handler(_HandlerBase):
    """把 blivedm 的回调转成一条条信号（带粉丝牌和表情信息）。"""

    def __init__(self, emit, receiver=None):
        super().__init__()
        self._emit = emit
        self._receiver = receiver

    def handle(self, client, command):
        cmd = command.get('cmd', '').split(':', 1)[0]
        if cmd not in bili_room_events.COMMANDS:
            if self._receiver is not None and self._receiver.alerts_only:
                return
            return super().handle(client, command)
        target = command.get('roomid') or command.get('room_id')
        if not target or str(target) == str(client.room_id):
            event = bili_room_events.room_event(cmd, command.get('data') or {}, client.room_id)
            if event:
                self._emit(event)

    def _on_danmaku(self, client, message):
        emoticon = message.emoticon_options_dict if message.dm_type == 1 else {}
        # Text messages can contain several inline emotes in mode_info.extra.
        mode_info = getattr(message, "mode_info", {})
        extra = mode_info.get("extra", {}) if isinstance(mode_info, dict) else {}
        if isinstance(extra, str):
            try:
                extra = json.loads(extra)
            except (ValueError, TypeError):
                extra = {}
        emotes = extra.get("emots", {}) if isinstance(extra, dict) else {}
        emotes = emotes if isinstance(emotes, dict) else {}
        inline_emoji = {text: item["url"] for text, item in emotes.items()
                        if isinstance(item, dict) and isinstance(item.get("url"), str)}
        user = mode_info.get('user') if isinstance(mode_info, dict) else None
        user = user if isinstance(user, dict) else {}
        base = user.get("base")
        face = base.get("face") if isinstance(base, dict) else None
        medal = _medal_info(message)
        stamp = getattr(message, 'timestamp', 0)
        # privilege_type belongs to this room even without a displayed medal.
        guard = level_number(getattr(message, 'privilege_type', None))
        if medal and guard in (1, 2, 3):
            medal['bili_guard_level'] = guard
        self._emit({
            "kind": "danmaku",
            "uid": str(getattr(message, 'uid', '') or ''),
            "uname": message.uname,
            "face": face or user.get("face") or "",
            "text": message.msg,
            "message_id": str(extra.get("id_str") or "") if isinstance(extra, dict) else "",
            "timestamp": stamp // 1000 if isinstance(stamp, int) else 0,
            "recording_style": (getattr(message, "mode", 1), getattr(message, "font_size", 25),
                                getattr(message, "color", 0xffffff)),
            "dm_type": message.dm_type,
            "emoticon_unique": emoticon.get("emoticon_unique", "") if isinstance(emoticon, dict) else "",
            "self_sent": bool(getattr(client, "uid", 0)) and str(client.uid) == str(
                getattr(message, "uid", "")),
            "medal": medal,
            "bili_room_id": identity(getattr(client, 'room_id', None)),
            "bili_anchor_uid": identity(getattr(client, 'room_owner_uid', None)),
            "bili_guard_level": guard,
            "bili_admin": level_number(getattr(message, 'admin', None)) == 1,
            "bili_fan_medal": _filter_medal(message, user),
            "bili_glory_level": _glory_level(user, extra),
            "emoticon": emoticon.get("url", "") if isinstance(emoticon, dict) else "",
            "emoticons": inline_emoji,
            "bilibili_inline_emoji": bool(inline_emoji),
        })

    def _on_gift(self, client, message):
        self._emit({
            "kind": "gift",
            "uid": str(getattr(message, 'uid', '') or ''),
            "uname": message.uname,
            "text": f"投喂 {message.gift_name} ×{message.num}",
        })

    def _on_buy_guard(self, client, message):
        self._emit({
            "kind": "guard",
            "uid": str(getattr(message, 'uid', '') or ''),
            "uname": message.username,
            "text": f"开通了 {message.gift_name}",
        })

    def _on_super_chat(self, client, message):
        self._emit_open_super_chat(message)

    def _on_open_live_super_chat(self, client, message):
        self._emit_open_super_chat(message)

    def _emit_open_super_chat(self, message):
        data = dict(vars(message))
        if not data.get("message"):
            data["message"] = getattr(message, "msg", "")
        if "rmb" in data:
            data["price"] = data.get("rmb")
        if "uface" in data:
            data["face"] = data.get("uface")
        if "message_id" in data and not data.get("id"):
            data["id"] = data.get("message_id")
        self._emit(normalize_super_chat(data, source="websocket"))

    def _on_super_chat_delete(self, client, message):
        ids = (message.ids if hasattr(message, "ids")
               else getattr(message, "message_ids", ()))
        self._emit_super_chat_delete(ids)

    def _on_open_live_super_chat_delete(self, client, message):
        self._emit_super_chat_delete(getattr(message, "message_ids", ()))

    def _emit_super_chat_delete(self, ids):
        self._emit({
            "kind": "super_chat_delete",
            "ids": [str(chat_id) for chat_id in (ids or [])],
        })


def _filter_medal(message, user):
    if 'medal' in user:
        medal = user['medal']
        if medal is None or (isinstance(medal, dict) and medal.get('is_light') in (0, '0')):
            return {'worn': False}
        if isinstance(medal, dict):
            return {'owner_uid': identity(medal.get('ruid')), 'level': level_number(medal.get('level'))}
        return None
    if not hasattr(message, 'medal_name'):
        return None
    if not message.medal_name:
        return {'worn': False}
    return {'owner_uid': identity(getattr(message, 'medal_owner_uid', None)),
            'room_id': identity(getattr(message, 'medal_room_id', None)),
            'level': level_number(getattr(message, 'medal_level', None))}


def _glory_level(user, extra):
    wealth = user.get('wealth')
    if isinstance(wealth, dict) and (level := level_number(wealth.get('level'))) is not None:
        return level
    return level_number(extra.get('wealth_level')) if isinstance(extra, dict) else None


def _medal_info(message) -> dict:
    """Read the current web medal, with the old DM array as a fallback."""
    mode_info = getattr(message, "mode_info", None)
    user = mode_info.get("user") if isinstance(mode_info, dict) else None
    if isinstance(user, dict):
        medal = user.get("medal")
        # The web chat displays the server-selected, lit medal from this user block.
        if (not isinstance(medal, dict) or not medal.get("name")
                or medal.get("is_light") not in (1, "1")):
            return {}
        fields = ("start", "end", "border", "text")
        return {
            "name": str(medal["name"]),
            "level": str(medal.get("level") or 1),
            "palette": {field: medal.get("v2_medal_color_" + field) for field in fields},
        }

    name = str(getattr(message, "medal_name", "") or "")
    if not name:
        return {}
    color = int(getattr(message, "mcolor", 0) or 0)
    return {
        "name": name,
        "level": str(getattr(message, "medal_level", "") or ""),
        "color": f"#{color & 0xFFFFFF:06x}" if color else "",
    }
