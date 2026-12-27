"""回归自检：录制 / 即时回放这两个开关的语义。

用户要求：
  1. 即时回放**跟着格子的直播自动开启**，不需要手动点；
  2. 没手动保存的话，缓存文件在停播/下播时**自动清理**（不留垃圾）；
  3. 右键可独立开启/停止回放缓存，录制时自动提供回放；
  4. 适用范围（所有格子 / 只跟着录制走）放在**设置 → 录制**里；
  5. 即时回放要有**总开关**，关掉就彻底不开缓存（`recording_replay_enabled`）；
  6. 录制也要有**总开关**，关掉就不起新录制、保留可用的即时回放入口、在录的正常收尾
     （`recording_enabled`）。

清理那条由 `RecordingManager._finalize()` 负责：非录制的会话走 `_discard_cache()`，
录制的才 `_export()`。这里把其余几条钉住。
"""
import ctypes
import os
import subprocess
import sys
import time
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("DDM_NO_SAVE", "1")

from ddm import config as config_module  # noqa: E402
from ddm import theme  # noqa: E402
from ddm.app import MainWindow  # noqa: E402
from ddm.dialogs import RecordingSettingsPage  # noqa: E402

ROOMS = [{"room_id": f"96{index:02d}", "uname": f"主播{index}", "title": "t",
          "live": True, "muted": True, "volume": 40, "quality": 250}
         for index in range(1, 4)]


class FakeSession:
    save_cache_on_stop = False
    supports_replay = True
    segment_seconds = 10
    started_at = 0
    room_id = ""
    manual_replay = False
    replay_disabled = False
    save_on_seal = False
    process = None

    def __init__(self, recording: bool):
        self.recording = recording
        self.replay_parts = []
        self.stopping = False
        self.settings = {"recording_replay_minutes": 3}
        self.tile = object()          # _finalize 要拿它去 pop / emit

    def finished_parts(self) -> list:
        return []                     # 导出/丢弃都被 mock 掉了，这里只要别炸


class FakeRecorder:
    """只记调用，不起真的 FFmpeg。"""

    def __init__(self):
        self.supports_replay = True
        self.directory_setting = "fixture"
        self.sessions: dict = {}
        self.started: list = []
        self.stopped: list = []

    def start(self, tile, *, recording):
        self.started.append((str(tile.room.get("room_id")), recording))
        if tile in self.sessions:
            self.sessions[tile].recording |= recording
        else:
            self.sessions[tile] = FakeSession(recording)
        return True

    def stop(self, tile, *, save_cache=False):
        self.stopped.append(str(tile.room.get("room_id")))
        self.sessions.pop(tile, None)

    def save_replay(self, _tile):
        pass

    def shutdown(self):
        pass

    def on_resolved(self, _tile):
        pass


def settle(app, seconds: float = 0.3) -> None:
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def menu_texts(window, tile) -> list:
    window._fill_plugin_menu(tile)                 # noqa: SLF001
    return [label for label, _cb in tile.plugin_actions]


def main() -> None:
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:  # noqa: BLE001
        pass
    app = QApplication(sys.argv)
    app.setStyleSheet(theme.qss())
    settings = dict(config_module.DEFAULT_SETTINGS, recording_replay_storage="disk")
    settings["recording_dir"] = os.environ.get("TEMP") or REPO
    from contextlib import ExitStack
    with ExitStack() as stack:
        for method in ('_start_startup_tiles', 'start_tile', 'refresh_status', 'refresh_stats',
                       'refresh_account', 'sync_danmaku', 'load_avatars_for', 'load_room_avatars',
                       'load_cached_covers', 'load_cached_avatars', '_start_avatar_loader',
                       '_check_startup_update'):
            stack.enter_context(patch.object(MainWindow, method))
        window = MainWindow([dict(room) for room in ROOMS],
                            [dict(room) for room in ROOMS],
                            layout_id="2x2", state={"plugins_enabled": [], "settings": dict(settings)})
        window.setGeometry(-9000, -9000, 1200, 700)
        window.show()
        settle(app, 0.5)
    recorder = FakeRecorder()
    original_recorder = window.recorder
    window.recorder = recorder
    try:
        tiles = [tile for tile in window.wall.tiles if tile.isVisible()]
        for tile in tiles:
            tile.room["live"] = True
            tile.stream_url = "https://example.invalid/live.flv"
        # 2x2 有四个格子、但只有三个房间，空格子不该被开缓存
        live_tiles = [tile for tile in tiles if tile.room.get("room_id")]
        recorder.supports_replay = False
        assert not window._replay_enabled(), "仅切片不提供磁盘回放"
        window.settings["recording_replay_storage"] = "ram"
        assert window._replay_enabled(), "仅切片仍可复用播放器的内存回放"
        window.settings["recording_replay_storage"] = "disk"
        recorder.supports_replay = True
        print(f"可见格子 {len(tiles)} 个，其中有直播的 {len(live_tiles)} 个")

        print("\n=== 1. 默认范围：只跟着录制走，不自动铺开缓存 ===")
        assert config_module.DEFAULT_SETTINGS.get("recording_replay_scope") == "recorded", \
            "默认范围该是「只跟着录制走」——「所有格子」会一次拉起一堆 ffmpeg"
        assert config_module.DEFAULT_SETTINGS.get("recording_replay_max_tiles") == 3, \
            "缓存格子数要有默认上限"
        window.settings["recording_replay_scope"] = "recorded"
        window._sync_replay_scope()                # noqa: SLF001
        print(f"  默认范围下开的格子={recorder.started}（该是空）")
        assert recorder.started == [], "「只跟着录制走」不该给没录制的格子开缓存"

        # Main-wall profiles bypass the automatic tile quota but respect the master switch.
        window.settings['recording_replay_max_tiles'] = 1
        window.settings['streamer_defaults'] = {
            str(t.room['room_id']): dict(monitor_live=True, auto_cache='instant', instant_minutes=8)
            for t in live_tiles[1:]}
        window._sync_replay_scope()
        assert set(recorder.sessions) == set(live_tiles[1:])
        assert all(s.settings['recording_replay_minutes'] == 8 for s in recorder.sessions.values())
        window.settings['recording_replay_enabled'] = False
        window._sync_replay_scope()
        assert not recorder.sessions
        window.settings.update(recording_replay_enabled=True, recording_replay_max_tiles=3, streamer_defaults={})
        recorder.started.clear()
        recorder.stopped.clear()

        print("\n=== 1b. 范围设成「所有格子」：在播格子自动开缓存 ===")
        window.settings["recording_replay_scope"] = "all"
        window.settings["recording_replay_max_tiles"] = 0     # 先不设限，测「都开」
        window._sync_replay_scope()                # noqa: SLF001
        print(f"  自动开的格子={recorder.started}")
        assert len(recorder.started) == len(live_tiles), \
            f"所有在播格子都该自动开缓存：{recorder.started}"
        assert all(recording is False for _rid, recording in recorder.started), \
            "自动开的只是回放缓存，不该顺带开始录制"
        # 已经有会话的格子不该重复开
        recorder.started.clear()
        window._sync_replay_scope()                # noqa: SLF001
        print(f"  再跑一次（应该不重复开）：{recorder.started}")
        assert recorder.started == [], "已经有缓存的格子不该重复开"

        print("\n=== 1c. 缓存格子数上限：超出的格子不开 ===")
        recorder.sessions.clear()
        recorder.started.clear()
        window.settings["recording_replay_max_tiles"] = 2
        window._sync_replay_scope()                # noqa: SLF001
        print(f"  上限 2 时开的格子={recorder.started}")
        assert len(recorder.started) == 2, \
            f"上限 2 就该只开 2 格，实际 {recorder.started}"
        # 额度按「已经在缓存的」现数：停掉一格之后要能补上，否则先开的会一直占着
        first_id = recorder.started[0][0]
        first_tile = next(tile for tile in tiles
                          if str(tile.room.get("room_id")) == first_id)
        recorder.stop(first_tile)
        recorder.started.clear()
        window._sync_replay_scope()                # noqa: SLF001
        print(f"  停掉一格后再跑：新开的={recorder.started}")
        assert len(recorder.started) == 1, \
            f"让出额度后该补开一格，实际 {recorder.started}"
        # 用户手动录制的那格不占缓存额度
        recorder.sessions.clear()
        recorder.started.clear()
        window.settings["recording_replay_max_tiles"] = 1
        manual_tile = next(tile for tile in tiles if tile.room.get("room_id"))
        recorder.sessions[manual_tile] = FakeSession(recording=True)
        window._sync_replay_scope()                # noqa: SLF001
        print(f"  上限 1、另有一格在手动录制时开的缓存={recorder.started}")
        assert len(recorder.started) == 1, \
            f"录制不占缓存额度，仍该开满 1 格，实际 {recorder.started}"

        print("\n=== 2. 范围收窄成「只跟着录制走」：纯缓存的会话要被停掉 ===")
        recorder.sessions.clear()
        recorder.started.clear()
        recorder.stopped.clear()
        window.settings["recording_replay_max_tiles"] = 0      # 先铺满
        window.settings["recording_replay_scope"] = "all"
        window._sync_replay_scope()                # noqa: SLF001
        assert len(recorder.started) == len(live_tiles), "先决条件：缓存已经铺满"
        recorder.started.clear()
        window.settings["recording_replay_scope"] = "recorded"
        window._sync_replay_scope()                # noqa: SLF001
        print(f"  停掉的格子={recorder.stopped}")
        assert len(recorder.stopped) == len(live_tiles), "收窄范围该停掉纯缓存"
        # 录制中的会话要留着（它本来就在写分段）
        recorder.sessions.clear()
        recorder.stopped.clear()
        recording_tile = tiles[0]
        recorder.sessions[recording_tile] = FakeSession(recording=True)
        window._sync_replay_scope()                # noqa: SLF001
        print(f"  录制中的格子被停了吗={recorder.stopped}（应该是空）")
        assert recorder.stopped == [], "录制中的格子要留着，它本来就在写分段"
        assert recorder.started == [], "「只跟着录制走」不该给别的格子开缓存"

        print("\n=== 3. 右键菜单：独立开启、保存和停止回放 ===")
        window.settings["recording_replay_scope"] = "all"
        plain = tiles[1]
        recorder.sessions.pop(plain, None)
        texts = menu_texts(window, plain)
        print(f"  没有会话时：{texts}")
        assert any("开启即时回放缓存" in text for text in texts)
        assert not any("关闭即时回放缓存" in text for text in texts)
        assert any("开始录制这一路" in text for text in texts)

        recorder.sessions[plain] = FakeSession(recording=False)
        texts = menu_texts(window, plain)
        print(f"  有缓存时：{texts}")
        assert any("保存最近约" in text for text in texts), "要有保存即时重放"
        assert any("停止即时回放缓存" in text for text in texts)
        assert not any("开启即时回放缓存" in text for text in texts)

        recorder.sessions.clear()
        window.settings["recording_replay_scope"] = "recorded"
        window.settings["recording_enabled"] = False
        window._start_replay(plain)
        assert recorder.sessions[plain].manual_replay
        assert not recorder.sessions[plain].recording, "独立回放不能开启完整录制"
        window._sync_replay_scope()
        assert plain in recorder.sessions, "手动回放不能被状态轮询停止"
        window._stop_replay(plain)
        window.settings["recording_replay_scope"] = "all"
        window._sync_replay_scope()
        assert plain not in recorder.sessions, "手动停止后自动缓存不能立即重开"
        window._start_replay(plain)
        assert plain in recorder.sessions
        window.settings["recording_enabled"] = True
        window._start_capture(plain, recording=True)
        assert recorder.sessions[plain].recording, "缓存可直接转为完整录制"
        texts = menu_texts(window, plain)
        assert any("保存最近约" in text for text in texts)
        assert any("停止即时回放缓存" in text for text in texts), "应允许在录制期间单独停止缓存"
        window._stop_replay(plain)
        assert recorder.sessions[plain].recording
        assert recorder.sessions[plain].replay_disabled
        assert plain in window._replay_suppressed
        window._start_replay(plain)
        assert not recorder.sessions[plain].replay_disabled
        assert plain not in window._replay_suppressed

        print("\n=== 4. 范围设置进了「设置 → 录制」页 ===")
        page = RecordingSettingsPage(dict(settings))
        values = page.values()
        print(f"  读出的值={values.get('recording_replay_scope')!r}　"
              f"上限={values.get('recording_replay_max_tiles')!r}　"
              f"选项={[page.replay_scope.itemData(i) for i in range(page.replay_scope.count())]}")
        assert "recording_replay_scope" in values, "设置页要交出这一项"
        assert "recording_replay_max_tiles" in values, "设置页要交出缓存格子上限"
        assert "recording_replay_enabled" in values, "设置页要交出即时回放总开关"
        assert set(page.replay_scope.itemData(i)
                   for i in range(page.replay_scope.count())) == {"all", "recorded"}
        page._load({"recording_replay_enabled": False})        # noqa: SLF001
        print(f"  总开关关掉：范围可编辑={page.replay_scope.isEnabled()} "
              f"时长可编辑={page.replay_minutes.isEnabled()} "
              f"上限可编辑={page.replay_max.isEnabled()}（都该 False）")
        assert not page.replay_scope.isEnabled(), "总开关关掉时范围该置灰"
        assert not page.replay_minutes.isEnabled(), "总开关关掉时时长该置灰"
        assert not page.replay_max.isEnabled(), "总开关关掉时上限该置灰"
        page._load({"recording_replay_enabled": True,
                    "recording_replay_scope": "all"})          # noqa: SLF001
        print(f"  总开关打开：「所有格子」下范围可编辑={page.replay_scope.isEnabled()} "
              f"上限可编辑={page.replay_max.isEnabled()}（都该 True）")
        assert page.replay_scope.isEnabled() and page.replay_minutes.isEnabled(), \
            "总开关打开时范围和时长该恢复可编辑"
        assert page.replay_max.isEnabled(), "「所有格子」+ 总开关打开时上限该可编辑"
        page._load({"recording_replay_scope": "all",
                    "recording_replay_max_tiles": 5})          # noqa: SLF001
        print(f"  读回：范围={page.replay_scope.currentData()!r} "
              f"上限={page.replay_max.value()}")
        assert page.replay_scope.currentData() == "all", "设置页要能读回已存的范围"
        assert page.replay_max.value() == 5, "上限要能读回已存的值"
        page._load({"recording_replay_scope": "recorded"})     # noqa: SLF001
        print(f"  「只跟着录制走」时上限控件可编辑={page.replay_max.isEnabled()}（该 False）")
        assert not page.replay_max.isEnabled(), \
            "「只跟着录制走」时上限不起作用，该置灰"

        print("\n=== 5. 没保存就清理：非录制会话走丢弃、录制才导出 ===")
        from ddm.recording import RecordingManager
        manager = RecordingManager(dict(settings), None)
        discarded, exported = [], []
        with patch.object(RecordingManager, "_discard_cache",
                          lambda _self, session: discarded.append(session.recording)), \
             patch.object(RecordingManager, "_export",
                          lambda _self, session, parts, full: exported.append(full)), \
             patch.object(RecordingManager, "_end_process", lambda _self, _s: None):
            cache_session = FakeSession(recording=False)
            record_session = FakeSession(recording=True)
            # 有分段才会去导回放（没分段自然什么都不导）
            record_session.finished_parts = lambda: [f"part{i}" for i in range(5)]
            manager.sessions[object()] = cache_session
            manager._finalize(cache_session)       # noqa: SLF001
            manager.sessions[object()] = record_session
            manager._finalize(record_session)      # noqa: SLF001
        print(f"  被丢弃的（recording 标志）={discarded}　被导出的={exported}")
        assert discarded == [False], "纯缓存会话结束时该直接丢弃、不留文件"
        assert exported == [False, True], \
            f"结束录制要导两份：先即时回放（full=False）再完整录制（full=True），实际 {exported}"

        with patch.object(RecordingManager, '_export') as export:
            manager.settings['recording_replay_save_on_stop'] = False
            manager._finalize(record_session)
            assert export.call_count == 1 and export.call_args.kwargs['full']
            manager.settings['recording_replay_save_on_stop'] = True
        print("\n=== 6. 结束录制时会额外存一份「最近 N 分钟」 ===")
        manager2 = RecordingManager(dict(settings), None)
        exported2: list = []
        with patch.object(RecordingManager, "_export",
                          lambda _self, session, parts, full: exported2.append(
                              (full, len(parts)))), \
             patch.object(RecordingManager, "_end_process", lambda _self, _s: None):
            session = FakeSession(recording=True)
            session.finished_parts = lambda: [f"part{i}" for i in range(30)]  # noqa: E731
            manager2.sessions[object()] = session
            manager2._finalize(session)            # noqa: SLF001
        print(f"  两次导出 (full, 分段数)={exported2}")
        assert len(exported2) == 2, f"该导两份（回放 + 完整录制），实际 {exported2}"
        assert exported2[0][0] is False and exported2[1][0] is True, \
            "先导即时回放、再导完整录制"
        assert exported2[0][1] < exported2[1][1], \
            "即时回放只取最近一段，不该等于完整录制的分段数"
        manager2.timer.stop()

        print("\n=== 7. 录制时长 / ffmpeg 优先级 / 孤儿兜底 / 蓝框重设 ===")
        from ddm import recording_process as recording_module
        from ddm.recording import _FFMPEG_FLAGS, input_args
        if os.name == "nt":
            print(f"  ffmpeg 创建标志=0x{_FFMPEG_FLAGS:08X}"
                  f"（CREATE_NO_WINDOW + BELOW_NORMAL_PRIORITY_CLASS）")
            assert _FFMPEG_FLAGS & 0x00004000, \
                "ffmpeg 要跑在「低于正常」优先级，别跟游戏抢 CPU"
            assert _FFMPEG_FLAGS & 0x08000000, "别弹控制台窗口"
            # 起来之后还要再切到「后台模式」：连**磁盘 IO** 优先级一起降
            # （创建标志里的优先级类只管 CPU）
            assert recording_module._PROCESS_MODE_BACKGROUND_BEGIN == 0x00100000
            assert recording_module._kernel32 is not None, "kernel32 该能加载"
            # 真起一个进程，验证它确实进了 Job —— ctypes 的结构体版面或句柄宽度
            # 写错的话，这里是唯一会露馅的地方（自检之外没法验证「连坐」）
            job = recording_module._ensure_job()           # noqa: SLF001
            print(f"  Job Object 句柄={'有' if job else '无'}")
            assert job, "要有 Job Object 兜住孤儿 ffmpeg（主进程一死连坐）"
            probe = subprocess.Popen(
                [os.environ.get("COMSPEC", "cmd.exe"), "/c",
                 "ping -n 5 127.0.0.1 > nul"],
                creationflags=_FFMPEG_FLAGS)
            try:
                recording_module._adopt_process(probe)     # noqa: SLF001
                recording_module._kernel32.IsProcessInJob.restype = ctypes.c_int
                recording_module._kernel32.IsProcessInJob.argtypes = [
                    ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
                inside = ctypes.c_int()
                ok = recording_module._kernel32.IsProcessInJob(
                    ctypes.c_void_p(int(probe._handle)), ctypes.c_void_p(job),
                    ctypes.byref(inside))
                print(f"  真起一个进程验证：IsProcessInJob={ok} inside={inside.value}")
                assert ok and inside.value == 1, \
                    "子进程必须真的进 Job，否则孤儿兜底是空的"
            finally:
                probe.kill()
                probe.wait(timeout=5)
            # http 流带内建重连（少一次整段重启就少一个分段接缝）；非 http 不能带
            http_args = input_args(       # noqa: SLF001
                "https://example.invalid/live.flv", {})
            rtmp_args = input_args(       # noqa: SLF001
                "rtmp://example.invalid/live", {})
            print(f"  http 输入参数={http_args}")
            assert "-reconnect" in http_args, "http 流该带内建重连"
            assert "-reconnect" not in rtmp_args, "非 http 流不能带 http 协议选项"

        tile = live_tiles[0]
        tile.set_recording_elapsed("12:34")
        print(f"  录制时长标签：{tile.recording_time.text()!r} "
              f"可见={tile.recording_time.isVisible()}")
        assert tile.recording_time.text() == "12:34" and tile.recording_time.isVisible()
        tile.set_recording_elapsed("")
        assert not tile.recording_time.isVisible(), "不在录制时要把时长收起来"

        # 蓝框：列表动过之后按当前墙面重设（用户报的「刚加进关注栏就被标成在墙上」）
        sidebar = window.sidebar
        sidebar.set_wall_rooms(["9601"])
        settle(app, 0.15)
        sidebar.add_room({"room_id": "9699", "uname": "新来的", "title": "t",
                          "live": True, "muted": True, "volume": 40, "quality": 250})
        settle(app, 0.15)
        fresh = next(item for item in sidebar.items()
                     if str(item.room.get("room_id")) == "9699")
        print(f"  新加的 9699 蓝框={bool(fresh.property('onWall'))}（该 False）")
        assert not fresh.property("onWall"), "新加的卡片不该带「已在画面墙」的蓝框"
        sidebar.set_wall_rooms(["9601", "9699"])
        settle(app, 0.15)
        print(f"  上墙后 9699 蓝框={bool(fresh.property('onWall'))}（该 True）")
        assert fresh.property("onWall"), "真上墙了就该有蓝框"
        sidebar.set_wall_rooms(["9601"])
        sidebar.remove_room({"room_id": "9699"})
        settle(app, 0.15)
        sidebar.add_room({"room_id": "9699", "uname": "又来了", "title": "t",
                          "live": True, "muted": True, "volume": 40, "quality": 250})
        settle(app, 0.15)
        again = next(item for item in sidebar.items()
                     if str(item.room.get("room_id")) == "9699")
        print(f"  下墙后再加 9699 蓝框={bool(again.property('onWall'))}（该 False）")
        assert not again.property("onWall"), "下墙之后再加，不该还留着蓝框"
        manager.timer.stop()

        print("\n=== 8. 纯缓存会话边录边裁（不再无限堆积） ===")

        class FakePart:
            def __init__(self, index):
                self.index = index
                self.removed = False

            def unlink(self, missing_ok=False):
                self.removed = True

            def __repr__(self):
                return f"part{self.index}"

        manager3 = RecordingManager(dict(settings), None)
        manager3.timer.stop()
        session = FakeSession(recording=False)
        session.settings = {"recording_replay_minutes": 1}
        session.pruned_at = 0.0
        parts = [FakePart(index) for index in range(20)]
        session.parts = list(parts)
        session.finished_parts = lambda: list(parts)
        manager3._prune_cache(session)                 # noqa: SLF001
        kept = [part for part in parts if not part.removed]
        print(f"  20 段裁完剩 {len(kept)} 段（最近 1 分钟 = 6 段，再加 2 段余量）")
        assert len(kept) == 8, f"该留 8 段，实际留下 {len(kept)}"
        assert all(part.removed for part in parts[:-8]), "裁掉的该是最早那些分段"
        # 紧接着再调用要节流：finished_parts() 要 glob 整个 .ddm-parts 目录，
        # 跟着 2 秒一轮的巡检每次都扫，反而变成新的开销
        scans: list = []
        session.finished_parts = lambda: scans.append(1) or list(parts)
        manager3._prune_cache(session)                 # noqa: SLF001
        print(f"  节流窗口内再调用：扫目录 {len(scans)} 次（该 0）")
        assert scans == [], "同一个会话的裁剪要节流"
        session.pruned_at = 0.0                        # 假装过了节流窗口
        manager3._prune_cache(session)                 # noqa: SLF001
        print(f"  过了节流窗口再调用：扫目录 {len(scans)} 次（该 1）")
        assert len(scans) == 1, "过了节流窗口要能再裁一次"

        print("\n=== 9. 即时回放总开关：关掉后彻底不开缓存 ===")
        recorder.sessions.clear()
        recorder.started.clear()
        recorder.stopped.clear()
        window.settings["recording_replay_enabled"] = False
        window.settings["recording_replay_scope"] = "all"
        window.settings["recording_replay_max_tiles"] = 0
        window._sync_replay_scope()                # noqa: SLF001
        print(f"  关掉总开关后开的格子={recorder.started}（该是空）")
        assert recorder.started == [], "总开关关掉时不该开任何缓存"
        # 已经在跑的纯缓存要停掉，录制中的会话留着（它本来就在写分段）
        recorder.sessions.clear()
        recorder.stopped.clear()
        recorder.sessions[live_tiles[0]] = FakeSession(recording=False)
        recorder.sessions[live_tiles[1]] = FakeSession(recording=True)
        window._sync_replay_scope()                # noqa: SLF001
        print(f"  关掉总开关时停掉的={recorder.stopped}（只该有纯缓存那格）")
        assert recorder.stopped == [str(live_tiles[0].room.get("room_id"))], \
            f"只该停纯缓存、留着录制中的，实际 {recorder.stopped}"
        # 菜单里不再有「保存最近约 N 分钟」
        menu_tile = live_tiles[1]
        texts = menu_texts(window, menu_tile)
        print(f"  关掉总开关后的右键菜单={texts}")
        assert not any("保存最近约" in text for text in texts), \
            "总开关关掉时菜单里不该还有「保存最近约 N 分钟」"
        # 直接调 API 也要挡住（老菜单项 / 其它调用路径）
        manager4 = RecordingManager(dict(window.settings), None)
        manager4.timer.stop()
        assert not manager4.save_replay(menu_tile), "总开关关掉时不该还能保存回放"
        # 关掉时结束录制不再顺手存一份回放，只导完整录制
        exported4: list = []
        with patch.object(RecordingManager, "_export",
                          lambda _self, session, parts, full: exported4.append(full)), \
             patch.object(RecordingManager, "_end_process", lambda _self, _s: None):
            closing = FakeSession(recording=True)
            closing.finished_parts = lambda: [f"part{i}" for i in range(5)]
            manager4.sessions[object()] = closing
            manager4._finalize(closing)            # noqa: SLF001
        print(f"  关掉总开关时结束录制的导出={exported4}（该只有一份完整录制）")
        assert exported4 == [True], \
            f"总开关关掉时不该再顺手存回放，实际 {exported4}"
        # 打开总开关，一切恢复
        recorder.sessions.clear()
        recorder.started.clear()
        window.settings["recording_replay_enabled"] = True
        window._sync_replay_scope()                # noqa: SLF001
        print(f"  重新打开总开关后开的格子={len(recorder.started)} 个")
        assert len(recorder.started) == len(live_tiles), "总开关打开后该照常开缓存"
        texts = menu_texts(window, menu_tile)
        print(f"  重新打开后的右键菜单={texts}")
        assert any("保存最近约" in text for text in texts), \
            "总开关打开后菜单里该恢复「保存最近约 N 分钟」"

        print("\n=== 10. 录制总开关：关掉后不起新录制，已在录的正常收尾 ===")
        # 设置页：录制参数跟着开关置灰，即时回放那组不受连累
        page2 = RecordingSettingsPage(dict(settings))
        assert "recording_enabled" in page2.values(), "设置页要交出录制总开关"
        page2._load({"recording_enabled": False})              # noqa: SLF001
        print(f"  关掉录制：目录可编辑={page2.directory.isEnabled()} "
              f"浏览按钮可编辑={page2.browse.isEnabled()} "
              f"格式可编辑={page2.format.isEnabled()} "
              f"锁定原画可编辑={page2.lock_quality.isEnabled()} "
              f"即时回放范围可编辑={page2.replay_scope.isEnabled()}")
        assert page2.directory.isEnabled(), "回放也需要保存目录"
        assert page2.browse.isEnabled()
        assert not page2.format.isEnabled(), "输出格式该置灰"
        assert not page2.lock_quality.isEnabled(), "「锁定原画」也是录制参数"
        assert page2.replay_scope.isEnabled(), "即时回放是另一个开关，不该被连累"
        page2._load({"recording_enabled": True})               # noqa: SLF001
        assert page2.directory.isEnabled() and page2.browse.isEnabled(), \
            "总开关打开时录制参数该恢复可编辑"

        # 窗口层：仅启用回放时保留按钮，菜单里没有录制项，在录的会话正常结束。
        window.settings["recording_enabled"] = False
        window.settings["recording_replay_enabled"] = True
        window.settings["recording_replay_scope"] = "recorded"
        recorder.sessions.clear()
        recorder.stopped.clear()
        keep_tile, drop_tile = live_tiles[0], live_tiles[1]
        recorder.sessions[drop_tile] = FakeSession(recording=True)
        recorder.sessions[keep_tile] = FakeSession(recording=False)
        window._sync_recording_switch()            # noqa: SLF001
        print(f"  关掉录制时停掉的={recorder.stopped}（只该有在录那格）")
        assert recorder.stopped == [str(drop_tile.room.get("room_id"))], \
            f"只该停掉正在录制的会话（纯缓存的留着），实际 {recorder.stopped}"
        assert drop_tile.recording_button.isVisible(), "仅开启回放时应保留单击入口"
        window.settings["recording_replay_enabled"] = False
        window._sync_recording_switch()
        assert not drop_tile.recording_button.isVisible(), "两项关闭后隐藏入口"
        window.settings["recording_replay_enabled"] = True
        window._sync_recording_switch()
        texts = menu_texts(window, drop_tile)
        print(f"  关掉录制后的右键菜单={texts}")
        assert not any("录制这一路" in text for text in texts), \
            "录制总开关关掉时菜单里不该有开始/停止录制"
        # manager 层也挡一道（插件或别的调用路径）；用真的 RecordingManager
        manager5 = RecordingManager(dict(window.settings), None)
        manager5.timer.stop()
        # 把 _launch 挡掉：这里只验开关，别真去起 ffmpeg 拉 example.invalid
        with patch.object(RecordingManager, "_launch", lambda *_a, **_k: None):
            assert not manager5.start(drop_tile, recording=True), \
                "录制总开关关掉时不该还能起新录制"
            assert manager5.start(drop_tile, recording=False), \
                "即时回放缓存不该被录制总开关连累"
        manager5.shutdown()

        # 打开开关，一切恢复
        window.settings["recording_enabled"] = True
        window._sync_recording_switch()            # noqa: SLF001
        print(f"  重新打开后「● 录制」按钮可见={drop_tile.recording_button.isVisible()}（该 True）")
        assert drop_tile.recording_button.isVisible(), "总开关打开后按钮该回来"
        texts = menu_texts(window, drop_tile)
        print(f"  重新打开后的右键菜单={texts}")
        assert any("录制这一路" in text for text in texts), \
            "总开关打开后菜单里该恢复录制项"
    finally:
        window.recorder = original_recorder
        window.close()
        settle(app, 0.25)
    print("\n全部通过")


if __name__ == "__main__":
    main()
    QApplication.instance().shutdown()
