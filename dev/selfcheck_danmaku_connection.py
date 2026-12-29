"""Offline regression: shared browser identity, signed auth and reconnect recovery."""
import asyncio
import http.cookies
import json
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import aiohttp
from aiohttp import web
from ddm import bili
from ddm.bili_request_policy import RequestPolicy
from ddm.danmaku import DanmakuClient, _Client
from blivedm.clients import ws_base


class Socket:
    closed = False

    def __init__(self):
        self.packets = []

    async def send_bytes(self, packet):
        head = ws_base.HEADER_STRUCT.unpack_from(packet)
        self.packets.append((head[3], json.loads(packet[head[1]:head[0]])))


class HistoryTests(unittest.TestCase):
    def test_merge_order_identity_and_missing_fields(self):
        from ddm.bili_danmaku_history import parse_history
        latest = dict(text='第二条', nickname='昵称', uid=2, id_str='13', check_info={'ts': 3})
        first = dict(text='第一条', uid=1, id_str='12', timeline='1970-01-01 08:00:02')
        events = parse_history({'room': [latest, None, {}], 'admin': [first, latest]}, '6',
                               real_room_id='123', anchor_uid=88)
        self.assertEqual([(e['message_id'], e['timestamp']) for e in events], [('12', 2), ('13', 3)])
        self.assertTrue(events[0]['bili_admin'])
        self.assertEqual((events[1]['uid'], events[1]['uname']), ('2', '昵称'))
        self.assertEqual((events[1]['room_id'], events[1]['bili_room_id']), ('6', '123'))
        self.assertEqual(parse_history({'admin': [], 'room': None}, '6'), [])

    def test_history_uses_resolved_room_and_existing_login_if_available(self):
        from ddm import bili_danmaku_history as history
        for cookies in ({}, {'SESSDATA': 'fixture'}):
            with patch.object(bili, '_resolve_room_identity', return_value=('123', 88)), \
                    patch.object(bili, '_cookies', return_value=cookies), \
                    patch.object(history, 'request_json', return_value={'code': 0, 'data': {}}) as send:
                self.assertEqual(history.fetch_history('6'), [])
                self.assertEqual(send.call_args.kwargs['params'], {'roomid': '123', 'room_type': 0})
                self.assertEqual(send.call_args.kwargs['cookies'], cookies)
                send.reset_mock()
                self.assertEqual(history.fetch_history('6', cancelled=lambda: True), [])
                self.assertEqual(history.fetch_history('other:6'), [])
                send.assert_not_called()


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        for name in ("SESSION_DATA", "BILI_JCT", "BUVID3"):
            cache = patch.object(bili, name, "", create=True)
            cache.start()
            self.addCleanup(cache.stop)
        self.session = aiohttp.ClientSession(headers=bili.HEADERS)
        self.addAsyncCleanup(self.session.close)
        self.signed_requests = 0

    def config_get(self, url, **kwargs):
        if url.endswith("/finger/spi"):
            payload = {"code": 0, "data": {"b_3": "fixture-browser"}}
        elif url.endswith("/room_init"):
            payload = {"code": 0, "data": {"room_id": 123, "uid": 345}}
        elif url.endswith("/getDanmuInfo"):
            if kwargs.get("cookies", {}).get("buvid3") != "fixture-browser":
                payload = {"code": -352}
            else:
                self.signed_requests += 1
                self.assertEqual(kwargs["headers"]["User-Agent"], self.session.headers["User-Agent"])
                payload = {"code": 0, "data": {"token": f"signed-{self.signed_requests}",
                           "host_list": [{"host": "example.invalid", "wss_port": 443}]}}
        else:
            payload = {"code": 0, "data": {"token": "legacy-rejected-by-room",
                       "host_server_list": [{"host": "example.invalid", "wss_port": 443}]}}
        return Mock(status_code=200, json=lambda: payload)

    async def connect(self):
        client = _Client(123, session=self.session, token="legacy-rejected-by-room",
                         hosts=[{"host": "example.invalid", "wss_port": 443}])
        await client._on_before_ws_connect(0)
        return client

    def test_host_connections_share_gui_bridge_and_retire_by_identity(self):
        import threading
        from PySide6.QtCore import QCoreApplication, QObject
        from ddm.danmaku_lifecycle import DanmakuLifecycle

        app = QCoreApplication.instance() or QCoreApplication([])
        gui = threading.get_ident()
        delivered = []

        class Host(QObject):
            def _on_danmaku_status(self, source, text):
                if self._danmaku_clients.get(source.room_id) is source:
                    delivered.append((text, threading.get_ident()))

            def _on_danmaku_message(self, source, event):
                self._on_danmaku_status(source, event["text"])

            def _on_danmaku_finished(self, room, source):
                self.lifecycle._on_danmaku_finished(room, source)

            def _load_super_chat_snapshot(self, *args):
                pass

            def _publish_super_chats(self, room):
                pass

        host = Host()
        host._danmaku_clients, host._danmaku_retired = {}, []
        host._danmaku_status, host._super_chats, host._super_chat_snapshots = {}, {}, {}
        host._danmaku = None
        lifecycle = host.lifecycle = DanmakuLifecycle(host)
        async def receive(client, _room):
            client._emit_status("ready")
            client._emit_message({"text": "test"})

        with patch.object(DanmakuClient, "_main", receive):
            for _ in range(12):
                client = lifecycle._ensure_danmaku_client("123", DanmakuClient)
                self.assertTrue(client.wait(1000))
                self.assertNotIsInstance(client, QObject)
                lifecycle._stop_danmaku_client("123")
            last = lifecycle._ensure_danmaku_client("123", DanmakuClient)
            self.assertTrue(last.wait(1000))
            self.assertEqual(delivered, [])
            app.processEvents()
        self.assertEqual(delivered, [("ready", gui), ("test", gui)])
        self.assertEqual(host._danmaku_clients, {})
        self.assertEqual(host._danmaku_retired, [])

    async def test_signed_token_and_auth_share_browser_identity(self):
        with patch.object(bili.requests, "get", self.config_get), \
                patch.object(bili, "_wbi_key", return_value="fixture-wbi-key"):
            client = await self.connect()
            self.assertEqual(client.room_owner_uid, 345)
            socket = Socket()
            client._websocket = socket
            await client._send_auth()
            operation, auth = socket.packets[-1]
            self.assertEqual(operation, ws_base.Operation.AUTH)
            self.assertEqual(auth["buvid"], "fixture-browser")
            self.assertEqual(auth["key"], "signed-1")

    async def test_auth_rejection_refreshes_token_before_retry(self):
        with patch.object(bili.requests, "get", self.config_get), \
                patch.object(bili, "_wbi_key", return_value="fixture-wbi-key"):
            client = await self.connect()
            socket = Socket()
            client._websocket = socket
            header = ws_base.HeaderTuple(0, 16, ws_base.ProtoVer.NORMAL,
                                         ws_base.Operation.AUTH_REPLY, 1)
            with self.assertRaises(ws_base.AuthError):
                await client._parse_business_message(header, b'{"code": -101}')
            client._need_init_room = True  # Set by the upstream network loop on AuthError.
            await client._on_before_ws_connect(1)
            await client._send_auth()
            self.assertEqual(socket.packets[-1][1]["key"], "signed-2")

    async def test_lookup_failure_can_recover_on_next_attempt(self):
        client = _Client(123, session=self.session)
        with patch.object(bili, "ensure_buvid3", return_value="fixture-browser"), \
                patch.object(bili, "danmaku_conf", side_effect=[(123, "", [], 0),
                             (123, "new-token", [{"host": "example.invalid", "wss_port": 443}], 345)]):
            with self.assertRaises(aiohttp.ClientConnectionError):
                await client._on_before_ws_connect(0)
            await client._on_before_ws_connect(1)
            socket = Socket()
            client._websocket = socket
            await client._send_auth()
            self.assertEqual(socket.packets[-1][1]["key"], "new-token")

    async def test_normal_disconnect_also_refreshes_credentials(self):
        with patch.object(bili.requests, "get", self.config_get), \
                patch.object(bili, "_wbi_key", return_value="fixture-wbi-key"):
            client = await self.connect()
            await client._on_before_ws_connect(1)
            socket = Socket()
            client._websocket = socket
            await client._send_auth()
            self.assertEqual(socket.packets[-1][1]["key"], "signed-2")

    async def test_short_failures_back_off_and_stable_connection_restores_fast_retry(self):
        client = _Client(123, session=self.session)
        delay = client._get_reconnect_interval
        self.assertEqual(delay(1, 1), 1.0)
        # The protocol library can reset its own counter after a single auth reply.
        client._authenticated_at = time.monotonic()
        await client._on_ws_close()
        self.assertGreaterEqual(delay(1, 2), 2.0)
        self.assertGreaterEqual(delay(1, 3), 4.0)
        self.assertTrue(all(delay(1, n) <= 48 for n in range(4, 20)))
        client._authenticated_at = time.monotonic() - 20
        await client._on_ws_close()
        self.assertEqual(delay(1, 20), 1.0)

    async def test_websocket_http_denial_pauses_other_rooms(self):
        host = {"host": "example.invalid", "wss_port": 443}
        statuses = []
        first = _Client(123, session=self.session, hosts=[host], on_status=statuses.append)
        second = _Client(124, session=self.session, hosts=[host], on_status=statuses.append)
        handshake_error = aiohttp.WSServerHandshakeError(
            None, (), status=429, headers={"Retry-After": "12"})
        with patch("ddm.danmaku.policy", RequestPolicy()), \
                patch.object(self.session, "ws_connect", side_effect=handshake_error) as connect:
            for client in (first, second):
                with self.assertRaisesRegex(aiohttp.ClientConnectionError, "HTTP 429"):
                    async with client._open_websocket(0):
                        self.fail("Handshake should have stopped")
            connect.assert_called_once()
        self.assertEqual(len(statuses), 2)

    async def test_invalid_uid_response_is_retryable(self):
        client = _Client(123, session=self.session)
        calls = []
        async def uid():
            calls.append(True)
            if len(calls) == 1:
                raise aiohttp.ContentTypeError(None, (), message="Non-JSON response")
            client._uid = 1234
            return True
        with patch.object(client, "_init_uid", uid), \
                patch.object(bili.requests, "get", self.config_get), \
                patch.object(bili, "_wbi_key", return_value="fixture-wbi-key"):
            with self.assertRaises(aiohttp.ClientConnectionError):
                await client._on_before_ws_connect(0)
            await client._on_before_ws_connect(1)
            self.assertEqual(client._host_server_token, "signed-1")
            self.assertEqual(client._uid, 1234)

    async def test_existing_session_cookies_are_used_as_one_snapshot(self):
        cookies = http.cookies.SimpleCookie()
        for name, value in {"SESSDATA": "captured-session", "bili_jct": "captured-csrf", "buvid3": "fixture-browser"}.items():
            cookies[name] = value
            cookies[name]["domain"] = "bilibili.com"
        self.session.cookie_jar.update_cookies(cookies)
        # Switching the app account must not pair an old connection with the new account token.
        bili.set_login_cookies("new-session", "new-csrf", "new-browser")
        async def uid(client):
            client._uid = 1234
            return True
        with patch.object(bili.requests, "get", self.config_get), \
                patch.object(_Client, "_init_uid", uid), \
                patch.object(bili, "_wbi_key", return_value="fixture-wbi-key"), \
                patch.object(bili, "danmaku_conf", wraps=bili.danmaku_conf) as lookup:
            client = await self.connect()
            self.assertEqual(lookup.call_args.kwargs["cookies"],
                             {"SESSDATA": "captured-session", "bili_jct": "captured-csrf", "buvid3": "fixture-browser"})
            self.assertEqual(client._uid, 1234)

    async def test_network_retry_renews_token_and_preserves_user_agent(self):
        authenticated = asyncio.Event()
        received = []
        async def subscribe(request):
            socket = web.WebSocketResponse()
            await socket.prepare(request)
            message = await socket.receive()
            head = ws_base.HEADER_STRUCT.unpack_from(message.data)
            auth = json.loads(message.data[head[1]:head[0]])
            received.append((request.headers.get("User-Agent"), auth))
            code = -101 if len(received) == 1 else 0
            await socket.send_bytes(ws_base.WebSocketClientBase._make_packet(
                {"code": code}, ws_base.Operation.AUTH_REPLY))
            async for _ in socket:
                pass
            return socket
        server = web.Application()
        server.router.add_get("/sub", subscribe)
        runner = web.AppRunner(server)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        def status(text):
            if text == "已连接":
                authenticated.set()
        client = _Client(123, session=self.session, on_status=status)
        with patch.object(bili.requests, "get", self.config_get), \
                patch.object(bili, "_wbi_key", return_value="fixture-wbi-key"), \
                patch.object(client, "_get_ws_url", return_value=f"http://127.0.0.1:{port}/sub"), \
                patch.object(ws_base.logger, "exception"):
            try:
                client.start()
                await asyncio.wait_for(authenticated.wait(), 4)
            finally:
                await client.stop_and_close()
        self.assertEqual([item[0] for item in received], [bili.UA, bili.UA])
        self.assertEqual([item[1]["key"] for item in received], ["signed-1", "signed-2"])
        self.assertEqual([item[1]["buvid"] for item in received], ["fixture-browser"] * 2)


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_stop_before_network_task_starts_closes_owned_session(self):
        client = ws_base.WebSocketClientBase()
        self.addAsyncCleanup(client._session.close)
        client.start()
        client.stop()
        result = await asyncio.gather(client.stop_and_close(), return_exceptions=True)
        self.assertTrue(client._session.closed, "Stopping before the first task step must close the session")
        self.assertEqual(result, [None], "Normal stop must not escape as CancelledError")
        self.assertFalse(client.is_running)

    async def test_stop_during_setup_clears_danmaku_resources(self):
        owner = DanmakuClient("123")
        clients = []
        set_handler = _Client.set_handler

        def stop_before_start(client, handler):
            set_handler(client, handler)
            clients.append(client)
            self.addAsyncCleanup(client._session.close)
            # Pin the UI stop between the initial stopped-check and client.start().
            owner.stop()

        with patch.object(bili, "_cookies", return_value={}), \
                patch.object(_Client, "set_handler", stop_before_start):
            result = await asyncio.gather(owner._main(123), return_exceptions=True)
        self.assertTrue(clients[0]._session.closed)
        self.assertEqual(result, [None])
        self.assertIsNone(owner._client)
        self.assertIsNone(owner._loop)
        self.assertFalse(clients[0].is_running)

    async def test_cleanup_error_still_closes_session_and_clears_loop(self):
        owner = DanmakuClient("123")
        entered = asyncio.Event()
        clients = []

        async def network(client):
            clients.append(client)
            self.addAsyncCleanup(client._session.close)
            entered.set()
            await asyncio.Event().wait()

        async def fail_close(_client):
            raise RuntimeError("client cleanup failed")

        with patch.object(bili, "_cookies", return_value={}), \
                patch.object(_Client, "_network_coroutine", network), \
                patch.object(_Client, "close", fail_close):
            task = asyncio.create_task(owner._main(123))
            try:
                await asyncio.wait_for(entered.wait(), 1)
                owner.stop()
                with self.assertRaisesRegex(RuntimeError, "client cleanup failed"):
                    await task
                self.assertTrue(clients[0]._session.closed)
                self.assertIsNone(owner._client)
                self.assertIsNone(owner._loop)
            finally:
                owner.stop()
                await asyncio.gather(task, return_exceptions=True)

    async def test_cancelling_join_keeps_network_task_running(self):
        client = ws_base.WebSocketClientBase()
        self.addAsyncCleanup(client._session.close)
        entered = asyncio.Event()

        async def network():
            entered.set()
            await asyncio.Event().wait()

        with patch.object(client, "_network_coroutine", network):
            client.start()
            try:
                await asyncio.wait_for(entered.wait(), 1)
                network_task = client._network_future
                waiter = asyncio.create_task(client.join())
                await asyncio.sleep(0)
                waiter.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await waiter
                self.assertTrue(client.is_running)
                self.assertFalse(network_task.done())
            finally:
                await client.stop_and_close()

    async def test_established_websocket_and_heartbeat_close_without_reconnect(self):
        connected, disconnected = asyncio.Event(), asyncio.Event()
        clients, sockets = [], []
        owner = DanmakuClient("123")

        async def initialize(client):
            clients.append(client)
            self.addAsyncCleanup(client._session.close)
            client._uid = 0
            client._host_server_token = "fixture"
            return True

        async def subscribe(request):
            socket = web.WebSocketResponse()
            await socket.prepare(request)
            sockets.append(socket)
            await socket.receive()
            await socket.send_bytes(ws_base.WebSocketClientBase._make_packet(
                {"code": 0}, ws_base.Operation.AUTH_REPLY))
            try:
                async for _ in socket:
                    pass
            finally:
                disconnected.set()
            return socket

        async def authenticated(client, header, body):
            await parse_message(client, header, body)
            if header.operation == ws_base.Operation.AUTH_REPLY:
                connected.set()

        server = web.Application()
        server.router.add_get("/sub", subscribe)
        runner = web.AppRunner(server)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        parse_message = _Client._parse_business_message
        with patch.object(bili, "_cookies", return_value={}), \
                patch.object(_Client, "init_room", initialize), \
                patch.object(_Client, "_parse_business_message", authenticated), \
                patch.object(_Client, "_get_ws_url", return_value=f"http://127.0.0.1:{port}/sub"):
            task = asyncio.create_task(owner._main(123))
            try:
                await asyncio.wait_for(connected.wait(), 2)
                self.assertIsNotNone(clients[0]._heartbeat_timer_handle)
                owner.stop()
                await asyncio.wait_for(task, 2)
                await asyncio.wait_for(disconnected.wait(), 1)
                self.assertTrue(clients[0]._session.closed)
                self.assertFalse(clients[0].is_running)
                self.assertIsNone(clients[0]._websocket)
                self.assertIsNone(clients[0]._heartbeat_timer_handle)
                self.assertIsNone(owner._client)
                self.assertIsNone(owner._loop)
                self.assertEqual(len(sockets), 1)
            finally:
                owner.stop()
                await asyncio.gather(task, return_exceptions=True)


if __name__ == "__main__":
    unittest.main()
