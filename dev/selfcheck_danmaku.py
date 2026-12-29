"""自查：弹幕格的连接对象、消息进面板、换布局/换台时断开与重连。不联网。"""
import asyncio
import os
import sys
import time
from concurrent.futures import Future
from unittest.mock import patch

import aiohttp

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("DDM_NO_SAVE", "1")

from ddm import bili, theme  # noqa: E402
from ddm import app as app_module  # noqa: E402
from ddm import image_workers  # noqa: E402
from ddm.app import MainWindow  # noqa: E402
from ddm.danmaku import _Client, blivedm_ws_base  # noqa: E402


def boom(room_id, quality=250, **_kwargs):        # noqa: ANN001, ANN201
    raise RuntimeError("selfcheck：不联网取流")


class FakeDanmakuClient(QThread):
    """顶掉真的弹幕客户端：不联网，手动喂消息。"""

    message = Signal(dict)
    status = Signal(str)

    instances: list = []

    def __init__(self, room_id, parent=None):
        super().__init__(parent)
        self.room_id = str(room_id)
        self.stopped = False
        self._stop = False
        FakeDanmakuClient.instances.append(self)

    def run(self) -> None:
        self.status.emit("连接中…")
        while not self._stop:
            time.sleep(0.03)

    def stop(self) -> None:
        self.stopped = True
        self._stop = True


def skip_emoticon_download(_pool, _url, _kind):
    """测试里手动把图塞进去。"""
    future = Future()
    future.set_result(None)
    return future


class FakeSuperChatSnapshot(QThread):
    loaded = Signal(str, list)
    instances: list = []

    def __init__(self, room_id, parent=None):
        super().__init__(parent)
        self.room_id = str(room_id)
        self.started = False
        self.interrupted = False
        FakeSuperChatSnapshot.instances.append(self)

    def start(self) -> None:
        self.started = True
        self.loaded.emit(self.room_id, [])

    def requestInterruption(self) -> None:
        self.interrupted = True

    def isRunning(self) -> bool:
        return self.started and not self.interrupted


ROOMS = [
    {"room_id": "1001", "uname": "示例主播A", "title": "示例直播标题", "live": True,
     "muted": True, "quality": 250},
    {"room_id": "1002", "uname": "示例主播B", "title": "练习", "live": True,
     "muted": True, "quality": 250},
]


def settle(app, seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        app.processEvents()
        time.sleep(0.03)


def is_running(thread) -> bool:
    """线程已经被 Qt 回收时也算没在跑。"""
    try:
        return thread.isRunning()
    except RuntimeError:
        return False


class FakeWebSocket:
    closed = False

    async def send_bytes(self, _data) -> None:
        return


async def check_handshake_status() -> None:
    """TCP 建连不算成功，必须收到鉴权成功响应后才能显示“已连接”。"""
    async with aiohttp.ClientSession() as session:
        statuses = []
        client = _Client(1001, session=session,
                         hosts=[{"host": "example.invalid", "wss_port": 443}],
                         token="test", on_status=statuses.append)
        client._websocket = FakeWebSocket()            # noqa: SLF001
        await client._on_ws_connect()                  # noqa: SLF001
        assert statuses == ["连接中…"], "只完成 WebSocket 建连时不能显示已连接"
        header = blivedm_ws_base.HeaderTuple(
            0, 16, blivedm_ws_base.ProtoVer.NORMAL,
            blivedm_ws_base.Operation.AUTH_REPLY, 1)
        await client._parse_business_message(header, b'{"code": 0}')  # noqa: SLF001
        assert statuses == ["连接中…", "已连接"]
        await client._on_ws_close()
        assert statuses[-1] == "弹幕连接中断，准备重连…" and not client._authenticated
        # A new connection must clear the old connected state before slow setup.
        started, release = asyncio.Event(), asyncio.Event()
        async def slow_setup(_client, retry_count):
            started.set()
            await release.wait()
        with patch.object(blivedm_ws_base.WebSocketClientBase, "_on_before_ws_connect", slow_setup):
            attempt = asyncio.create_task(client._on_before_ws_connect(1))
            await started.wait()
            assert statuses[-1] == "重连中…（第 1 次）"
            release.set()
            await attempt
        await client._on_ws_connect()
        assert statuses[-1] == "连接中…" and not client._authenticated
        await client._parse_business_message(header, b'{"code": 0}')
        assert statuses[-1] == "已连接"
        client._stopping = True                        # noqa: SLF001
        await client._on_ws_close()                    # noqa: SLF001

        failed = []
        client = _Client(1001, session=session,
                         hosts=[{"host": "example.invalid", "wss_port": 443}],
                         token="bad", on_status=failed.append)
        client._websocket = FakeWebSocket()            # noqa: SLF001
        try:
            await client._parse_business_message(      # noqa: SLF001
                header, b'{"code": -101}')
        except blivedm_ws_base.AuthError:
            pass
        assert failed == ["弹幕鉴权失败，准备切换服务器…"]


def check_room_alerts(window, client):
    from ddm.danmaku import _Handler
    from types import SimpleNamespace
    tile = window.wall.tiles[0]
    lifecycle = window.danmaku_lifecycle
    from ddm.settings_notifications import NotificationSettingsPage
    settings = NotificationSettingsPage({})
    key = 'bili_activity_alerts'
    assert not settings.values()[key]
    tile.set_video_active(True)
    lifecycle.tick_super_chats()
    assert not lifecycle.watching
    settings._checks[key].click()
    window.settings[key] = settings.values()[key]
    assert NotificationSettingsPage(window.settings).values()[key]
    settings.reset()
    assert not settings.values()[key]
    lifecycle.tick_super_chats()
    assert lifecycle.watching == {'1001'}
    handler = _Handler(client.message.emit)
    server = SimpleNamespace(room_id=1001)
    start = dict(cmd='ANCHOR_LOT_START', data=dict(id=18, time=90))
    window._on_danmaku_message(object(), {'kind': 'bili_room_event'})
    handler.handle(server, dict(start, roomid=1002))
    assert not lifecycle.activities
    handler.handle(server, start)
    badge = tile.activity_badge
    assert badge.isVisible() and badge.items[0][0] == '天选时刻'
    deadline = lifecycle.activities['1001'][('anchor', 18)]
    handler.handle(server, dict(start, data=dict(id=18, time=120)))
    assert lifecycle.activities['1001'][('anchor', 18)] == deadline
    handler.handle(server, dict(cmd='POPULARITY_RED_POCKET_V2_START',
                                data=dict(lot_id=20, end_time=int(time.time()) + 40, rp_type=3)))
    assert [item[0] for item in badge.items] == ['天选时刻', '电池红包']
    assert tile.video.geometry().contains(badge.geometry())
    assert badge.geometry().right() == tile.video.geometry().right() - 8
    assert badge.y() > tile.video.geometry().center().y() and '天选时刻' in badge.prompt
    assert badge.geometry().bottom() < tile.bottom.layout_rect.top()
    from ddm.tile_widgets import Tile
    pip = Tile(dict(ROOMS[0]))
    pip.set_video_active(True)
    pip.show()
    with patch.object(type(window.picture_in_picture), 'parallel_tiles', (pip,)):
        lifecycle._show_activities()
        assert pip.activity_badge.isVisible() and pip.activity_badge.items == badge.items
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        QTest.mouseClick(pip.activity_badge, Qt.LeftButton, pos=pip.activity_badge.close_rect(0).center())
        assert badge.items == pip.activity_badge.items and len(badge.items) == 1
        assert badge.items[0][0] == '电池红包'
        handler.handle(server, start)
        assert len(badge.items) == 1
        pip.set_room(dict(ROOMS[1]))
        assert pip.activity_badge.isHidden()
        pip.set_video_active(True)
        lifecycle._show_activities()
        assert pip.activity_badge.isHidden()
    pip.close()
    handler.handle(server, dict(cmd='ANCHOR_LOT_END', data=dict(id=18)))
    handler.handle(server, start)
    assert len(badge.items) == 1 and badge.items[0][0] == '电池红包'
    with patch.object(window, 'refresh_status') as refresh:
        handler.handle(server, dict(cmd='CUT_OFF', roomid=1001))
        refresh.assert_called_once_with(force=True)
        window.room_status._pending_checks.clear()
    with patch('ddm.danmaku_lifecycle.time.time', return_value=time.time() + 60):
        lifecycle._show_activities()
    assert badge.isHidden()
    handler.handle(server, dict(start, data=dict(id=19, time=60)))
    assert badge.isVisible()
    with patch('ddm.bili_activity_badge.time.monotonic', return_value=time.monotonic() + 10):
        with patch.object(tile.bottom, 'controls_exposed', return_value=False):
            badge.place()
            assert badge.isHidden() and not badge.prompt
        with patch.object(tile.bottom, 'controls_exposed', return_value=True):
            badge.place()
            assert badge.isVisible()
    badge.hide()
    window.settings[key] = False
    lifecycle.sync_danmaku()
    badge.place()
    assert badge.isHidden() and not lifecycle.watching and not badge.items
    window.settings[key] = True
    lifecycle.sync_danmaku()
    handler.handle(server, dict(start, data=dict(id=20, time=60)))
    tile.set_video_active(False)
    assert badge.isHidden()
    lifecycle.tick_super_chats()
    assert not lifecycle.watching and not lifecycle.activities


def main() -> None:
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:  # noqa: BLE001
        pass
    print("=== 0. 只有鉴权通过后才显示已连接 ===")
    asyncio.run(check_handshake_status())
    print("  WebSocket 建连、鉴权成功、鉴权失败三种状态区分正确")
    bili.play_url = boom
    app_module.DanmakuClient = FakeDanmakuClient
    app_module.SuperChatSnapshot = FakeSuperChatSnapshot
    MainWindow.refresh_status = lambda self: None
    MainWindow.refresh_stats = lambda self: None
    MainWindow._check_startup_plugins = lambda self: None
    image_workers.queue_chat_image = skip_emoticon_download
    FakeDanmakuClient.instances = []
    app = QApplication(sys.argv)
    app.setStyleSheet(theme.qss())

    window = MainWindow([dict(room) for room in ROOMS], [dict(room) for room in ROOMS],
                        layout_id="dm_pair", state={"plugins_enabled": [],
                                                    "settings": {"auto_update": False}})
    window.setGeometry(-8000, -8000, 1400, 800)
    window.show()
    settle(app, 1.0)
    panel = window.wall.danmaku

    print("=== 1. 弹幕布局：自动连主画面那一路 ===")
    print(f"  布局={window.wall.layout_id} 有弹幕格={window.wall.has_danmaku}"
          f" 连接数={len(FakeDanmakuClient.instances)}"
          f" 连的是={FakeDanmakuClient.instances[-1].room_id if FakeDanmakuClient.instances else '-'}")
    assert window.wall.has_danmaku
    assert len(FakeDanmakuClient.instances) == 1, "应该只连一路"
    assert FakeDanmakuClient.instances[-1].room_id == "1001", "要连主画面那一路"
    assert FakeSuperChatSnapshot.instances[-1].room_id == "1001"
    assert panel.count.text() == "连接中…", "鉴权完成前右上角不能显示已连接"
    assert panel.count.property("state") == "connecting"
    client = FakeDanmakuClient.instances[-1]
    check_room_alerts(window, client)
    window._on_danmaku_status(object(), "已连接")
    assert panel.count.text() == "连接中…", "旧客户端的已连接信号必须被忽略"
    window._on_danmaku_status(client, "已连接")
    assert panel.count.text() == "已连接", f"当前客户端鉴权后应显示已连接，实际 {panel.count.text()!r}"
    assert "正在连接" not in panel.body.toPlainText()
    assert "等待弹幕" in panel.body.toPlainText()
    assert panel.count.property("state") == "connected"

    print("\n=== 2. 收到消息会进面板（弹幕 / 礼物 / SC 固定卡片）===")
    client.message.emit({"kind": "danmaku", "uname": "示例主播A", "text": "今天的直播好看",
                         "medal": {"name": "绿冻", "level": "10", "color": "#8d8366"}})
    client.message.emit({"kind": "gift", "uname": "路人甲", "text": "投喂 辣条 ×2"})
    now = int(time.time())
    client.message.emit({"kind": "super_chat", "id": "sc-1", "uid": "9",
                         "uname": "老板", "message": "加油", "text": "加油",
                         "price": 30, "start_time": now,
                         "end_time": now + 120,
                         "background_color": "#ffdd00",
                         "background_price_color": "#ff8800"})
    settle(app, 0.4)
    text = panel.body.toPlainText()
    print(f"  条数={panel._received} 状态位={panel.count.text()!r}")
    print(f"  正文={text[:60]!r}")
    assert panel._received == 2
    assert "今天的直播好看" in text and "辣条" in text
    assert "加油" not in text, "SC 不应混进普通弹幕时间线"
    assert sum(not card.isHidden() for card in panel.super_chats._cards) == 1
    assert panel.super_chats._cards[0].message.text() == "加油"
    assert panel.super_chats._cards[0].price.text() == "¥30"

    print("\n=== 2a. 快照 / 实时去重、删除与过期 ===")
    window._on_super_chat_snapshot("1001", [
        {"kind": "super_chat", "id": "sc-1", "uid": "9", "uname": "老板",
         "message": "加油", "price": 30, "start_time": now, "end_time": now + 120,
         "source": "snapshot"},
        {"kind": "super_chat", "id": "sc-2", "uid": "10", "uname": "观众",
         "message": "第二条", "price": 50, "start_time": now + 1,
         "end_time": now + 120, "source": "snapshot"},
    ])
    assert len(window._super_chats["1001"].items) == 2, "快照与实时同 ID 必须去重"
    history_before_delete = panel.body.toPlainText()
    received_before_delete = panel._received
    client.message.emit({"kind": "super_chat_delete", "ids": ["sc-1"]})
    settle(app, 0.1)
    assert "sc-1" not in window._super_chats["1001"].items
    assert any("第二条" in card.message.text()
               for card in panel.super_chats._cards)
    assert panel.body.toPlainText() == history_before_delete, "删除 SC 不能写进普通弹幕历史"
    assert panel._received == received_before_delete, "删除 SC 不能增加普通弹幕计数"
    expire_id = "sc-expire"
    client.message.emit({"kind": "super_chat", "id": expire_id, "uid": "11",
                         "uname": "过期", "message": "马上到期", "price": 1,
                         "start_time": now - 2, "end_time": now - 1})
    settle(app, 0.1)
    assert expire_id not in window._super_chats["1001"].items, "过期 SC 应立刻过滤"
    window._on_super_chat_snapshot("1001", [])
    assert panel.count.text() == "已连接", "连接状态不应附带弹幕数量"
    history = panel.body.toPlainText()
    window._on_danmaku_status(client, "重连中…（第 1 次）")
    assert panel.count.text() == "重连中…（第 1 次）"
    assert panel.count.property("state") == "connecting"
    assert panel.body.toPlainText() == history, "重连时应保留已收到的弹幕"
    window._on_danmaku_status(client, "已连接")
    html = panel.body.toHtml()
    assert theme.PINK in html, "礼物应该有自己的颜色"

    print("\n=== 2b. 粉丝牌和表情 ===")
    # 粉丝牌要画成圆角小图（富文本不支持圆角），所以这里看有没有插进图片
    assert "medal:" in html, "粉丝牌要画成圆角小图贴进弹幕行"
    print(f"  粉丝牌图片={'medal:' in html} 图片数={html.count('<img')}")
    emoticon_url = "https://i0.hdslb.com/bfs/live/fake-emoticon.png"
    client.message.emit({"kind": "danmaku", "uname": "表情党", "text": "[大笑]",
                         "emoticon": emoticon_url})
    settle(app, 0.3)
    print(f"  还没下好时：正文={panel.body.toPlainText().splitlines()[-1]!r}")
    assert "[大笑]" in panel.body.toPlainText(), "图没到时先显示文字"
    image = QPixmap(32, 32)
    image.fill(QColor("#7bc96f"))
    panel._on_emoticon_loaded(emoticon_url, image)       # noqa: SLF001
    settle(app, 0.3)
    html = panel.body.toHtml()
    print(f"  下好之后：文档里出现 <img>={'<img' in html}")
    assert "<img" in html, "表情下好之后要换成图片"
    assert panel._received == 3        # 2 条普通 + 礼物 + SC 不计入时间线

    print("\n=== 2c. 面板上的字号滑块 ===")
    panel.apply_style("", 13)
    settle(app, 0.3)
    before = panel._font_size()              # noqa: SLF001
    panel.font_slider.setValue(22)
    settle(app, 0.3)
    print(f"  字号 {before} -> {panel._font_size()}（标签 {panel.font_value.text()!r}）")
    print(f"  滑块范围 {panel.font_slider.minimum()}–{panel.font_slider.maximum()}")
    assert panel._font_size() == 22 and panel.font_value.text() == "22"
    client.message.emit({"kind": "danmaku", "uname": "测试", "text": "换字号之后来的弹幕"})
    settle(app, 0.3)
    assert "font-size:22px" in panel.body.toHtml(), "新弹幕要用新字号"
    print("  新来的弹幕用的是新字号")
    panel.font_slider.setValue(13)
    settle(app, 0.2)

    print("\n=== 2d. 屏蔽词 ===")
    window.settings["danmaku_block_words"] = ["广告", "打卡"]
    before = panel._received                # noqa: SLF001
    client.message.emit({"kind": "danmaku", "uname": "小号", "text": "这里有广告，快来看"})
    client.message.emit({"kind": "danmaku", "uname": "小号", "text": "正常的一句弹幕"})
    client.message.emit({"kind": "gift", "uname": "老板", "text": "投喂 广告位 ×1"})
    settle(app, 0.4)
    print(f"  发了 3 条（其中 1 条命中屏蔽词、1 条是礼物），面板条数 {before} -> {panel._received}")
    assert panel._received == before + 2, "命中的弹幕要丢掉，礼物不受影响"
    client.message.emit({"kind": "super_chat", "id": "sc-blocked", "uid": "12",
                         "uname": "老板", "message": "广告", "price": 5,
                         "start_time": now, "end_time": now + 120})
    settle(app, 0.2)
    assert any(chat["id"] == "sc-blocked" and chat["message"] == "广告" for chat in panel.super_chats._events), "屏蔽词不能过滤 SC"
    assert panel._received == before + 2, "SC 不应计入普通弹幕时间线"
    window.settings["danmaku_block_words"] = []

    print("\n=== 2e. 手动查看旧弹幕时不强制跳回最新 ===")
    for index in range(45):
        client.message.emit({"kind": "danmaku", "uname": f"用户{index}",
                             "text": f"第 {index} 条测试消息"})
    settle(app, 0.4)
    scroll_bar = panel.body.verticalScrollBar()
    assert scroll_bar.maximum() > 20
    panel._on_scroll_pressed()                 # noqa: SLF001
    scroll_bar.setValue(scroll_bar.maximum() // 2)
    panel._on_scroll_released()                # noqa: SLF001
    viewed_value = scroll_bar.value()
    assert not panel._follow_tail              # noqa: SLF001
    client.message.emit({"kind": "danmaku", "uname": "新消息", "text": "不要把我强行顶到底部"})
    settle(app, 0.2)
    print(f"  手动位置={viewed_value} 新消息后={scroll_bar.value()} 最大值={scroll_bar.maximum()}")
    assert scroll_bar.value() == viewed_value, "用户查看旧弹幕时不能自动跳到底部"
    panel._render_all()                        # noqa: SLF001
    settle(app, 0.2)
    assert scroll_bar.value() == viewed_value, "表情加载引起整页重排时也要保持阅读位置"
    scroll_bar.setValue(scroll_bar.maximum())
    panel._on_user_scroll()                     # noqa: SLF001
    client.message.emit({"kind": "danmaku", "uname": "回到底部", "text": "应继续跟随最新消息"})
    settle(app, 0.2)
    assert scroll_bar.value() == scroll_bar.maximum(), "回到底部后应恢复自动跟随"

    print("\n=== 3. 换成普通布局：断开；切回弹幕布局：重新连，且不会重复连 ===")
    # Only the chat panel should keep this fixture subscribed.
    for tile in window.wall.tiles:
        tile.danmaku_button.setChecked(False)
    window.wall.set_layout("2x2")
    window._refresh_meta()                       # noqa: SLF001
    settle(app, 0.4)
    old = FakeDanmakuClient.instances[-1]
    print(f"  普通布局：旧连接已停={old.stopped} 连接总数={len(FakeDanmakuClient.instances)}")
    assert old.stopped and not is_running(old), "没有弹幕格就不该占着连接"
    assert window._danmaku is None               # noqa: SLF001

    # A playing tile still receives alerts without a panel or normal comments.
    active = window.wall.tiles[0]
    active.set_video_active(True)
    lifecycle = window.danmaku_lifecycle
    snapshot_count = len(FakeSuperChatSnapshot.instances)
    lifecycle.tick_super_chats()
    assert lifecycle.alerts_only == {'1001'}
    alert_client = window._danmaku_clients['1001']
    with patch.object(lifecycle, '_display_danmaku') as display:
        alert_client.message.emit({'kind': 'danmaku', 'text': 'ignored'})
        display.assert_not_called()
    assert len(FakeSuperChatSnapshot.instances) == snapshot_count
    active.set_video_active(False)
    lifecycle.tick_super_chats()
    assert alert_client.stopped and not lifecycle.alerts_only

    window.wall.set_layout("dm_pair")
    window._refresh_meta()                       # noqa: SLF001
    settle(app, 0.4)
    window._refresh_meta()                       # noqa: SLF001
    window._refresh_meta()                       # noqa: SLF001
    settle(app, 0.3)
    print(f"  切回弹幕布局：连接总数={len(FakeDanmakuClient.instances)}"
          f" 连的是={FakeDanmakuClient.instances[-1].room_id}")
    assert len(FakeDanmakuClient.instances) == 3, "同一路不该反复重连"

    print("\n=== 4. 主画面换台：弹幕跟着换 ===")
    window.wall.tiles[0].set_room(dict(ROOMS[1]))
    window._refresh_meta()                       # noqa: SLF001
    settle(app, 0.5)
    latest = FakeDanmakuClient.instances[-1]
    print(f"  连接总数={len(FakeDanmakuClient.instances)}"
          f" 现在连的是={latest.room_id} 上一个已停={FakeDanmakuClient.instances[-2].stopped}")
    assert latest.room_id == "1002", "主画面换人，弹幕要跟着换"
    assert FakeDanmakuClient.instances[-2].stopped, "旧连接要断开"
    assert panel._received == 0, "换台后弹幕要清空"

    print("\n=== 5. 弹幕组件缺失时的降级 ===")
    from ddm import danmaku
    print(f"  blivedm 可用={danmaku.blivedm is not None} 导入错误={danmaku.IMPORT_ERROR or '（无）'!r}")
    assert danmaku.blivedm is not None, "本机应该能导入 blivedm（aiohttp + brotli）"

    print("\n=== 6. 关窗会断开弹幕 ===")
    alive = [item for item in FakeDanmakuClient.instances if not item.stopped]
    window.close()
    settle(app, 0.5)
    still_running = [item for item in alive if is_running(item)]
    print(f"  关窗前在跑={len(alive)} 关窗后还在跑={len(still_running)}")
    assert not still_running, "关窗要停掉弹幕线程"

    print("\n全部通过")


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    sys.stderr.flush()
