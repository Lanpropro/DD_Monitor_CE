"""FFmpeg 本体录制：双格独立、格式/请求头、设置、回放及收尾。"""
from contextlib import contextmanager, ExitStack
import os
import shutil
import subprocess
import sys
import tempfile
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QObject, Signal

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
os.environ.setdefault("DDM_NO_SAVE", "1")

from ddm.config import DEFAULT_SETTINGS  # noqa: E402
from ddm.dialogs import SettingsDialog  # noqa: E402
from ddm.app import MainWindow  # noqa: E402
from ddm.auto_recording import AutoRecording
from ddm.encoders import HARDWARE_ENCODERS, SOFTWARE_ENCODER, resolve_encoder
from ddm.recording import (RecordingManager, ffmpeg_path, input_args, output_path,
                           safe_name, segment_args, _Session)  # noqa: E402
from ddm.recording_session import BackgroundRecordingSource

#: 硬件编码器名字集合；断言不能写死 libx264 —— 本机可能真的用上显卡。
ENCODER_NAMES = {encoder for encoder, _args in HARDWARE_ENCODERS.values()} | {SOFTWARE_ENCODER}


@contextmanager
def isolated_window_tasks():
    """Keep recording regressions offline and away from installed plugins/accounts."""
    with tempfile.TemporaryDirectory(prefix="ddm-record-window-") as temp, ExitStack() as stack:
        stack.enter_context(patch("ddm.config.DATA_ROOT", temp))
        stack.enter_context(patch("ddm.images.REPO", temp))
        stack.enter_context(patch("ddm.plugins.DEFAULT_PLUGINS_DIR", str(Path(temp) / "plugins")))
        stack.enter_context(patch("ddm.plugins.PluginManager.load"))
        stack.enter_context(patch.dict(os.environ, DDM_SETTINGS_PROCESS="0"))
        for name in ("start_all", "start_tile", "refresh_status", "refresh_stats", "refresh_account",
                     "sync_danmaku", "load_room_avatars", "load_avatars_for", "load_cached_covers",
                     "load_cached_avatars", "_check_startup_update", "_check_startup_plugins"):
            stack.enter_context(patch.object(MainWindow, name))
        yield


class FakeTile:
    def __init__(self, name: str, room_id: str, url: str):
        self.room = {"uname": name, "room_id": room_id, "live": True}
        self.stream_url = url
        self.stream_headers = {}
        self.stream_codec = ""
        self.visible = True

    def isVisible(self):
        return self.visible


class FakeProcess:
    """假装还在跑的 FFmpeg：轮询时 poll() 返回 None（进程未退出）。"""

    def poll(self):
        return None


def ffprobe_path(ffmpeg: str) -> str:
    """优先用 PATH 上的 ffprobe，没有就找与 ffmpeg 同目录的那一份。"""
    found = shutil.which("ffprobe")
    if found:
        return found
    sibling = Path(ffmpeg).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
    return str(sibling) if sibling.is_file() else ""


def _run_text(command: list[str]) -> subprocess.CompletedProcess:
    # FFmpeg 的横幅里会出现中文路径，默认按 GBK 解会炸掉读取线程。
    return subprocess.run(command, check=True, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def assert_h264(probe_path: str, path: Path, note: str, ffmpeg: str) -> None:
    """确认输出就是 h264，并且整条流能完整解一遍。"""
    if probe_path:
        result = _run_text([probe_path, "-v", "error", "-show_entries",
                            "stream=codec_name,codec_type", "-of", "csv=p=0", str(path)])
        streams = [line.split(",") for line in result.stdout.strip().splitlines()]
        assert any(codec == "h264" and kind == "video" for codec, kind in streams), \
            f"{note} 的视频流不是 h264：{result.stdout}"
        assert any(kind == "audio" for _codec, kind in streams), f"{note} 丢了音轨"
    else:
        # 没有 ffprobe 时用 ffmpeg 自己看编码名（发布包只带 ffmpeg.exe）。
        # 只给 `-i` 不给输出参数时 ffmpeg 打完信息会以 1 退出，属正常。
        info = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=False)
        assert "Video: h264" in info.stderr, \
            f"{note} 的视频流不是 h264：{info.stderr[-400:]}"
        assert "Audio:" in info.stderr, f"{note} 丢了音轨"
    subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-f", "null", "-"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def until(app, condition, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.05)
    return False


def check_chzzk_recording_input():
    room_id = 'chzzk:c7d3b49d29be2d2b1d74ba8403f5851a'
    hls = 'https://livecloud.akamaized.net/live/playlist.m3u8?token=fixture'
    headers = {'Referer': 'https://chzzk.naver.com/'}
    compatibility = ['-f', 'hls', '-extension_picky', '0',
                     '-protocol_whitelist', 'http,https,tcp,tls,crypto',
                     '-format_whitelist', 'hls,mov,mpegts']
    with tempfile.TemporaryDirectory() as folder:
        manager = RecordingManager(dict(DEFAULT_SETTINGS, recording_dir=folder,
                                        recording_min_free_mb=256))
        try:
            for rid, url, recording, expected in (
                    (room_id, hls, True, compatibility),
                    (room_id, hls, False, compatibility),
                    ('12345', hls, True, []),
                    ('m3u:fixture', hls, False, []),
                    (room_id, 'https://example.com/live.flv', True, []),
                    (room_id, 'local.m3u8', False, [])):
                tile = FakeTile('录制输入测试', rid, url)
                tile.stream_headers = headers
                with patch('ddm.recording.subprocess.Popen') as launch, patch('ddm.recording._adopt_process'):
                    assert manager.start(tile, recording=recording)
                command = launch.call_args.args[0]
                assert command[2:command.index('-i') + 2] == expected + input_args(url, headers), command
                manager.sessions.pop(tile)
        finally:
            manager.shutdown()


def check_live_flv_timestamps(ffmpeg):
    with tempfile.TemporaryDirectory(prefix='ddm-live-flv-') as temp:
        root = Path(temp)

        def run(*args):
            return subprocess.check_output([ffmpeg, '-v', 'error', '-nostdin', *args], cwd=root, timeout=25)

        run('-f', 'lavfi', '-i', 'testsrc2=size=160x90:rate=30', '-t', '2', '-c:v', 'libx264',
            '-threads', '1', '-g', '30', 'part.ts')
        (root / 'gap.ffconcat').write_text("file 'part.ts'\nduration 35800.786000\nfile 'part.ts'\n",
                                         encoding='ascii')
        run('-f', 'concat', '-safe', '0', '-i', 'gap.ffconcat', '-c', 'copy', 'source.flv')
        data = (root / 'source.flv').read_bytes()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Type', 'video/x-flv')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f'http://127.0.0.1:{server.server_port}/stream.FLV?token=fixture'
            fixed = input_args(url, {})
            background = input_args(url, {}, reconnect=False)
            assert '-reconnect' not in background and '-reconnect' in fixed
            assert int(background[background.index('-rw_timeout') + 1]) == 8_000_000
            assert '-rw_timeout' not in input_args('capture.mp4', {})
            position = fixed.index('live_flv')
            old = fixed[:position - 1] + fixed[position + 1:]
            durations = []
            for mode, args in (('old', old), ('fixed', fixed)):
                run(*args, '-c', 'copy', '-f', 'hls', '-hls_time', '1', '-hls_list_size', '0', f'{mode}.m3u8')
                durations.append(sum(float(line[8:].rstrip(',')) for line in
                    (root / f'{mode}.m3u8').read_text(encoding='ascii').splitlines() if line.startswith('#EXTINF:')))
            assert durations[0] > 35000 and 3.8 < durations[1] < 4.2, durations
            frames = run('-i', 'fixed.m3u8', '-map', '0:v:0', '-f', 'framemd5', '-').splitlines()
            assert sum(not line.startswith(b'#') for line in frames) == 120
            assert 'live_flv' not in input_args('https://host.test/live.m3u8?q=.flv', {})
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


def check_recording_rotation_settings(root):
    tile = FakeTile('手动', '1001', '')
    background = BackgroundRecordingSource(tile.room, None, recording_mode='normal')
    settings = {'recording_segment_minutes': 2}
    manager = RecordingManager(settings)
    try:
        with patch.object(manager, '_check_space'), patch.object(manager, '_end_process') as end_process, \
                patch('ddm.recording.time.monotonic') as clock:
            for source in (tile, background):
                for mode, enabled, rotates in (('normal', None, True), ('normal', True, True),
                                               ('normal', False, False), ('both', False, False),
                                               ('clip', False, True)):
                    options = dict(settings)
                    if enabled is not None:
                        options['recording_segment_enabled'] = enabled
                    session = _Session(source, options, True, root)
                    session.recording_mode = mode
                    session.process = FakeProcess()
                    session.started_at = session.output_started_at = 10
                    manager.sessions[source] = session
                    clock.return_value = 129
                    manager._poll()
                    assert not session.rotating
                    clock.return_value = 130
                    manager._poll()
                    assert session.rotating is rotates, (source, mode, enabled)
                    assert end_process.call_count == int(rotates)
                    end_process.reset_mock()
                    del manager.sessions[source]
            cache = _Session(tile, settings, False, root)
            manager.sessions[tile] = cache
            manager.settings = {'recording_segment_enabled': False, 'recording_segment_minutes': 5}
            assert manager.start(tile, recording=True)
            assert cache.settings['recording_segment_enabled'] is False
            assert cache.settings['recording_segment_minutes'] == 5
            del manager.sessions[tile]
    finally:
        manager.sessions.clear()
        manager.shutdown()
    print('PASS: 普通录制按开关与时长分段，切片独立，回放缓存升级使用最新设置')


def check_background_recording(app, root, source, *, offline):
    folder = root / ('background-offline' if offline else 'background-stop')
    settings = dict(DEFAULT_SETTINGS, recording_dir=str(folder), recording_min_free_mb=256,
                    recording_format='mkv', recording_segment_enabled=False, recording_segment_minutes=1,
                    streamer_defaults={'fixture:1001': {'name': '后台测试', 'auto_record': True,
                                                         'auto_record_mode': 'normal' if offline else None,
                                                         'recording': {'qn': 720, 'label': '720P'}}})
    launched = []
    verified = []
    live = True

    class TestPlatform:
        def play_url(self, room_id, quality):
            launched.append((room_id, quality))
            return str(source), quality, 'test', {}

        def room_quality_options(self, room_id):
            return [{'qn': 720, 'desc': '720P'}]

        def rooms_status(self, room_ids):
            verified.extend(room_ids)
            return {room_id: {'live': live} for room_id in room_ids}

    host = QObject()
    host.settings = settings
    host._closing = False
    host._pending_capture = {}
    host._resolvers_running = set()
    host._codec_settings = lambda: {'bili_codec': 'avc'}
    platform = TestPlatform()
    host.plugins = SimpleNamespace(platform_for=lambda _room_id: platform)
    auto = AutoRecording(host)
    recorder = host.recorder = RecordingManager(settings, source_resolver=auto.resolve_source)
    notices = []
    transitions = []
    activity = []
    recorder.noticeWithRoom.connect(lambda message, room: notices.append((message, room['room_id'])))
    recorder.backgroundTransition.connect(lambda event, room: transitions.append((event, room['room_id'])))
    recorder.changed.connect(lambda source: activity.append(any(
        session.started_at and not session.stopping for session in recorder.sessions.values())))
    with patch('ddm.recording.input_args', side_effect=lambda url, headers, **kw: ['-re', *input_args(url, headers, **kw)]), \
            patch.object(recorder, '_export', wraps=recorder._export) as export:
        try:
            status = {'fixture:1001': {'live': True, 'uid': '123', 'face': 'https://fixture.invalid/avatar.jpg'}}
            assert auto.apply_status(status) == {'fixture:1001': status['fixture:1001']['face']}
            assert auto.room_details['fixture:1001']['uid'] == '123'
            assert auto.apply_status(status) == {}
            auto.apply_status({'fixture:1001': {'live': True}})
            session, = recorder.sessions.values()
            assert until(app, lambda: session.process is not None and session.process.poll() is None)
            session.output_started_at -= 61
            recorder._poll()
            assert not session.rotating, '后台普通录制达到分段时长后应继续写入'
            assert until(app, lambda: session.retry_at > 0)
            assert launched == [('fixture:1001', 720)]
            assert transitions == [('started', 'fixture:1001')]
            assert activity == [False, True], '头像圆环在录制进程启动后才变红'
            first_parts = session.finished_parts()
            assert first_parts and all(part.suffix == '.mkv' for part in first_parts)
            auto.apply_status({'fixture:1001': {'live': False, 'live_known': False}})
            assert auto.source_for('fixture:1001') is session.tile

            session.retry_at = time.monotonic() - 1
            assert until(app, lambda: session.chunk == 2 and session.retry_at > 0)
            assert launched == [('fixture:1001', 720)] * 2
            parts = session.finished_parts()
            assert parts[:len(first_parts)] == first_parts and len(parts) > len(first_parts)
            assert not export.called and not list(folder.glob('*.mkv'))
            if offline:
                live = False
                session.retry_at = time.monotonic() - 1
            else:
                recorder.stop(session.tile)
            assert until(app, lambda: any(text.startswith('已保存录制：') for text, _ in notices))
            export.assert_called_once_with(session, parts, full=True)
            assert verified == ['fixture:1001'] * (2 if offline else 1)
            auto.apply_status(status)
            assert len(launched) == 2, '本场停录后旧的开播状态不得重新取流'
            assert auto.source_for('fixture:1001') is None
            auto.apply_status({'fixture:1001': {'live': False}})
            assert 'fixture:1001' not in auto.attempted
            if offline:
                assert transitions == [('started', 'fixture:1001'), ('stopped_offline', 'fixture:1001')]
            assert activity[-1] is False
            result, = folder.glob('*.mkv')
            assert result.stat().st_size > 0 and not recorder.sessions
            assert not list((folder / 'replays').glob('*.mkv'))
            assert not list((folder / '.ddm-parts').glob('*.mkv'))
            _run_text([ffmpeg_path(settings), '-v', 'error', '-i', str(result), '-f', 'null', '-'])
        finally:
            host._closing = True
            recorder.shutdown()
            assert until(app, lambda: not host._resolvers_running)
    print(f'PASS: 后台普通录制跨时长和断流，{"下播" if offline else "手动停录"}时保存一个 MKV')


def check_codec_switch_queue():
    switched = FakeTile("换编码", "91010", "x")
    switched.stream_codec = "avc"
    settings = dict(DEFAULT_SETTINGS, recording_format="mov")
    manager = RecordingManager(settings)
    session = _Session(switched, settings, True, Path.cwd(), "avc")
    session.process = cast(subprocess.Popen, FakeProcess())
    session.url = switched.stream_url
    manager.sessions[switched] = session
    try:
        with patch.object(manager, "_end_process") as end:
            switched.stream_codec = "av1"
            manager.on_resolved(switched)
            assert end.called and session.next_video_codec == "av1"
            assert session.video_codec == "avc" and session.extension == "mov"
            switched.stream_codec = "avc"
            manager.on_resolved(switched)
            assert session.next_video_codec == "avc", "快速切回原编码时必须覆盖待启动的流"
            switched.stream_codec = "av1"
            manager.on_resolved(switched)
        session.close_chunk()
        with patch.object(manager, "_launch"):
            manager.on_resolved(switched)
        assert session.video_codec == "av1" and session.extension == "mp4"
    finally:
        manager.timer.stop()


def check_recording_source_isolation():
    class Resolver(QObject):
        resolved = Signal(str, str, int, str, list)
        failed = Signal(str, str)
        finished = Signal()
        def __init__(self, room, quality, parent, **kwargs):
            super().__init__()
            self.headers = {'X-Test': 'fresh'}
            self.source_codec = 'avc'
            self.cancelled = False
        def start(self):
            pass
        def cancel(self):
            self.cancelled = True
    tile = FakeTile('isolated', '123', 'https://cdn.test/old')
    tile.quality = tile.actual_quality = 250
    manager = RecordingManager(dict(DEFAULT_SETTINGS))
    manager.timer.stop()
    owner = SimpleNamespace(_closing=False, recorder=manager,
        plugins=SimpleNamespace(platform_for=lambda _rid: None), wall=SimpleNamespace(tiles=[tile]),
        _codec_settings=lambda _tile: {'bili_codec': 'avc'}, _resolvers_running=set())
    from ddm.capture_control import CaptureControl
    owner.capture_control = CaptureControl(owner)
    manager.source_resolver = lambda session: MainWindow._refresh_recording_source(owner, session)
    session = _Session(tile, DEFAULT_SETTINGS, True, Path.cwd(), 'avc')
    manager.sessions[tile] = session
    with patch('ddm.app.StreamResolver', Resolver), patch.object(manager, '_launch') as launch:
        manager._continue(session, tile.stream_url, {})
        resolver = session.resolver
        manager._continue(session, tile.stream_url, {})
        assert session.resolver is resolver and len(owner._resolvers_running) == 1
        resolver.resolved.emit('123', 'https://cdn.test/fresh', 250, 'app', [])
        launch.assert_called_once_with(session, 'https://cdn.test/fresh', {'X-Test': 'fresh'})
        assert resolver.cancelled and tile.stream_url == 'https://cdn.test/old'
        resolver.finished.emit()
        assert not owner._resolvers_running
        manager._continue(session, tile.stream_url, {})
        resolver = session.resolver
        resolver.failed.emit('123', 'fixture temporary failure')
        assert not session.refreshing and session.retry_at > 0
        manager._continue(session, tile.stream_url, {})
        resolver = session.resolver
        tile.room = dict(tile.room, room_id='456')
        resolver.resolved.emit('123', 'https://cdn.test/stale-room', 250, 'app', [])
        assert launch.call_count == 1, 'Room changes must invalidate recording resolution'
        manager.stop(tile)
        assert resolver.cancelled
        resolver.resolved.emit('123', 'https://cdn.test/late', 250, 'app', [])
        assert launch.call_count == 1, 'Stopped session must ignore late resolution results'


def check_expired_http_source(app, root, ffmpeg):
    """A split and a 403 retry must resolve independently of the watching player."""
    source = root / 'http-source.ts'
    _run_text([ffmpeg, '-y', '-f', 'lavfi', '-i', 'color=c=blue:s=160x90:r=10',
               '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=44100', '-t', '30',
               '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '10', '-c:a', 'aac',
               '-f', 'mpegts', str(source)])
    data = source.read_bytes()
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            allowed = self.path == '/fresh.ts' or self.path == '/old.ts' and '/old.ts' not in requests
            requests.append(self.path)
            if not allowed:
                self.send_error(403)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'video/mp2t')
            self.end_headers()
            try:
                for index in range(0, len(data), 1024):
                    self.wfile.write(data[index:index + 1024])
                    self.wfile.flush()
                    time.sleep(.03)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_port}'
    tile = FakeTile('HTTP expiry', '123', base + '/old.ts')
    tile.stream_codec = 'avc'
    calls = []
    def resolve(session):
        calls.append(session)
        manager.source_resolved(session, base + ('/denied.ts' if len(calls) == 2 else '/fresh.ts'),
                                {'X-Test': 'fresh-header'}, 'avc')
    settings = dict(DEFAULT_SETTINGS, recording_dir=str(root / 'http-output'),
                    recording_format='mkv', recording_min_free_mb=256, recording_replay_enabled=False)
    manager = RecordingManager(settings, source_resolver=resolve)
    manager.timer.setInterval(50)
    try:
        assert manager.start(tile, recording=True)
        session = manager.sessions[tile]
        assert until(app, lambda: bool(list((root / 'http-output/.ddm-parts').glob('*.mkv'))))
        time.sleep(.5)
        for count in (1, 2):
            with patch('ddm.recording.time.monotonic', return_value=session.output_started_at + 3601):
                manager._poll()
            assert until(app, lambda: len(calls) >= count), 'Split must request a fresh recording source'
            if count == 1:
                assert until(app, lambda: '/fresh.ts' in requests)
                time.sleep(.5)
        assert until(app, lambda: session.process is None and session.retry_at > 0)
        session.retry_at = time.monotonic() - 1
        assert until(app, lambda: len(calls) == 3 and requests.count('/fresh.ts') == 2)
        assert session.process.poll() is None
        assert requests.count('/old.ts') == 1, 'Expired input must not be reused after splitting'
        assert tile.stream_url == base + '/old.ts', 'Recording refresh must not replace the watching source'
        manager.stop(tile)
        assert until(app, lambda: tile not in manager.sessions and not manager.exports)
        count = session.chunk
        manager.source_resolved(session, base + '/fresh.ts', {}, 'avc')
        assert session.chunk == count, 'Late results must not restart stopped recordings'
        assert len(list((root / 'http-output').glob('*.mkv'))) >= 2
    finally:
        manager.shutdown()
        server.shutdown()
        server.server_close()


def check_replay_indicator(app):
    from ddm import theme
    from ddm.widgets import RecordingButton
    previous = theme.mode()
    try:
        for mode in ('dark', 'light'):
            theme.apply(mode)
            app.setStyleSheet(theme.qss())
            for width in (36, 64):
                button = RecordingButton('IR' if width == 36 else '● IR')
                button.setObjectName('TileCtrl')
                button.setProperty('tileButton', True)
                button.setProperty('replayOnly', True)
                button.setFixedSize(width, 26)
                button.show()
                app.processEvents()
                image = button.grab().toImage()
                colors = [image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height())]
                assert any(color.blue() > 140 and color.green() > 80 and color.red() < 100
                           for color in colors), (mode, width)
                assert not any(color.red() > 170 and color.green() < 140 and color.blue() < 140
                               for color in colors), (mode, width)
                button.close()
    finally:
        theme.apply(previous)
        app.setStyleSheet(theme.qss())


def main():
    app = QApplication(sys.argv)
    check_replay_indicator(app)
    if '--indicator-only' in sys.argv:
        print('PASS: blue IR indicator in both themes and button widths')
        return
    check_chzzk_recording_input()
    check_recording_source_isolation()
    assert safe_name('A:/\\*?<>|"B').startswith("A_")
    assert all(char not in safe_name('A:/\\*?<>|"B') for char in ':/*?<>|"\\')
    assert "12345" not in output_path(Path.cwd(), "主播", "mp4").name
    assert input_args("x", {"User-Agent": "A", "Referer": "B"})[-3:] == [
        "-headers", "User-Agent: A\r\nReferer: B\r\n", "-i", "x"][-3:]
    assert "-c" in segment_args(DEFAULT_SETTINGS, Path("x_%05d.mp4"))
    assert "6000k" in segment_args({"recording_codec": "h264"}, Path("x_%05d.mp4"))
    # 重编码会真的探测硬件编码器（本机 NVENC 可用），所以只断言「是 h264 系的
    # 某个编码器」，写死 libx264 在显卡机器上必挂。
    transcoded = segment_args({"recording_codec": "h264"}, Path("x_%05d.mp4"))
    assert transcoded[transcoded.index("-c:v") + 1] in ENCODER_NAMES, transcoded
    cpu_only = segment_args({"recording_codec": "h264", "recording_encoder": "cpu"},
                            Path("x_%05d.mp4"))
    assert cpu_only[cpu_only.index("-c:v") + 1] == SOFTWARE_ENCODER
    assert "mov" in segment_args({"recording_format": "mov"}, Path("x_%05d.mov"))
    assert "mpegts" in segment_args({"recording_format": "ts"}, Path("x_%05d.ts"))
    # AV1 源选 MOV 时容器要换成 MP4，否则 FFmpeg 直接拒绝启动。
    av1_args = segment_args({"recording_format": "mov"}, Path("x_%05d.mp4"), "av1")
    assert av1_args[av1_args.index("-segment_format") + 1] == "mp4"

    # 会话的扩展名跟着这一路流的编码走（MOV + AV1 -> mp4）。
    av1_tile = FakeTile("AV1 源", "70007", "x")
    av1_tile.stream_codec = "av1"
    mov = dict(DEFAULT_SETTINGS, recording_format="mov")
    assert _Session(av1_tile, mov, True, Path.cwd(), av1_tile.stream_codec).extension == "mp4"
    assert _Session(av1_tile, mov, True, Path.cwd(), "av1").extension == "mp4"
    assert _Session(av1_tile, dict(mov, recording_codec="h264"), True, Path.cwd(),
                    "av1").extension == "mov"
    assert _Session(FakeTile("HEVC 源", "80008", "x"), mov, True, Path.cwd(),
                    "hevc").extension == "mov"
    assert _Session(av1_tile, dict(DEFAULT_SETTINGS), True, Path.cwd(), "av1").extension == "mp4"
    # 老格子取不到 stream_codec，扩展名按设置原样走。
    assert _Session(FakeTile("未知源", "90009", "x"), mov, True, Path.cwd()).extension == "mov"

    check_codec_switch_queue()

    dialog = SettingsDialog(DEFAULT_SETTINGS, {})
    assert dialog.recording_page.values()["recording_format"] == "mp4"
    assert dialog.recording_page.segment_minutes.value() == 60
    assert dialog.recording_page.segment_minutes.minimum() == 1
    assert dialog.recording_page.segment_minutes.maximum() == 1440
    assert [dialog.recording_page.format.itemData(i) for i in range(
        dialog.recording_page.format.count())] == ["mp4", "mkv", "mov", "ts"]
    assert dialog.recording_page.bitrate.isEnabled() and dialog.recording_page.fps.isEnabled()
    assert dialog.recording_page.codec.currentData() == "copy"
    assert [dialog.recording_page.fps.itemData(i) for i in range(
        dialog.recording_page.fps.count())] == [24, 25, 30, 50, 60]
    assert dialog.recording_page.bitrate.suffix() == ""
    assert dialog.recording_page.min_free.suffix() == ""
    assert not hasattr(dialog.recording_page, "backup")
    assert not hasattr(dialog.recording_page, "ffmpeg")
    assert dialog.recording_page.lock_quality.isChecked()
    dialog.recording_page.fps.setCurrentIndex(dialog.recording_page.fps.findData(50))
    assert dialog.recording_page.codec.currentData() == "h264", \
        "用户直接调帧率时应自动启用重编码"
    dialog.recording_page.format.setCurrentIndex(1)
    dialog.recording_page.bitrate.setValue(8500)
    dialog.recording_page.segment_minutes.setValue(45)
    assert dialog.settings()["recording_format"] == "mkv"
    assert dialog.settings()["recording_bitrate"] == 8500
    assert dialog.settings()["recording_fps"] == 50
    assert dialog.settings()["recording_segment_minutes"] == 45
    assert dialog.settings()["recording_lock_quality"] is True
    assert dialog.settings().keys().isdisjoint({"recording_backup_dir", "recording_ffmpeg"})
    assert dialog.recording_page.fps.isEnabled()
    dialog.recording_page.reset()
    assert dialog.recording_page.fps.isEnabled()
    assert dialog.recording_page.codec.currentData() == "copy"
    dialog.nav.setCurrentRow(dialog.stack.indexOf(dialog.recording_page))
    dialog.show()
    app.processEvents()
    assert dialog.recording_page.min_free.geometry().bottom() <= dialog.recording_page.height(), \
        "录制设置页所有选项应留在窗口内"
    dialog.close()

    ffmpeg = ffmpeg_path(DEFAULT_SETTINGS)
    if ffmpeg:
        check_live_flv_timestamps(ffmpeg)
    assert ffmpeg, "本机需有 FFmpeg 才能完成录制自检"
    with tempfile.TemporaryDirectory(prefix="ddm-record-check-") as temp:
        root = Path(temp)
        check_expired_http_source(app, root, ffmpeg)
        source = root / "source.mp4"
        command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                   "-f", "lavfi", "-i", "color=c=blue:s=160x90:r=10",
                   "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
                   "-t", "2", "-c:v", "mpeg4", "-c:a", "aac", str(source)]
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
        check_recording_rotation_settings(root)
        for offline in (True, False):
            check_background_recording(app, root, source, offline=offline)
        bundled = root / "ffmpeg.exe"
        bundled.write_bytes(b"test")
        with patch("ddm.recording.config.REPO", str(root)):
            assert ffmpeg_path() == str(bundled), "发布包应优先自动使用相邻的 FFmpeg"
        # 用户指定的目录被文件占用时应报错，不能改写到其他磁盘。
        default_folder = root / "recordings"
        invalid = RecordingManager(dict(DEFAULT_SETTINGS, recording_dir=str(source)))
        with patch('ddm.recording_output.default_recording_directory', return_value=default_folder):
            assert not invalid.start(FakeTile("目录冲突", "9", str(source)), recording=True)
        assert not default_folder.exists()
        invalid.shutdown()
        settings = dict(DEFAULT_SETTINGS, recording_dir=str(root / "out"),
                        recording_min_free_mb=256)
        manager = RecordingManager(settings)
        for recording in (True, False):
            boundary_tile = FakeTile("切换保护", "99000", "x")
            boundary = _Session(boundary_tile, settings, recording, root, "avc")
            part = root / f"old-{recording}.mp4"
            part.write_bytes(b"keep-on-failure")
            boundary.parts = [part]
            with patch.object(manager, "_export", return_value=False):
                manager._change_codec(boundary, "av1")
            assert not boundary.parts and boundary.video_codec == "av1"
            assert part.exists() == recording, "导出失败保留原始录像；纯缓存切换后清理"
        encoded = _Session(boundary_tile, dict(settings, recording_codec="h264",
                                               recording_format="mov"), True, root, "avc")
        encoded.parts = [root / "old-True.mp4"]
        with patch.object(manager, "_export") as export:
            manager._change_codec(encoded, "av1")
            assert not export.called and encoded.parts and encoded.extension == "mov"
        first = FakeTile("主播甲", "10001", str(source))
        second = FakeTile("主播乙", "20002", str(source))
        assert manager.start(first, recording=True)
        assert manager.start(second, recording=True)
        assert len(manager.sessions) == 2
        assert manager.sessions[first].process.pid != manager.sessions[second].process.pid
        manager.settings["recording_dir"] = ""  # 录制中改设置不应挪走这两路输出
        assert until(app, lambda: not manager.sessions and not manager.exports), \
            "两格应分别完成录制/无损封装"
        manager.settings["recording_dir"] = str(root / "out")
        files = sorted((root / "out").glob("*.mp4"))
        assert len(files) == 2, files
        assert all(path.stat().st_size > 500 for path in files)
        assert all("10001" not in path.name and "20002" not in path.name for path in files)
        probe = shutil.which("ffprobe")
        if probe:
            for path in files:
                result = subprocess.run([probe, "-v", "error", "-show_entries",
                                         "stream=codec_type", "-of", "csv=p=0", str(path)],
                                        check=True, capture_output=True, text=True)
                assert "video" in result.stdout and "audio" in result.stdout

        # 用户时长到达时单独封装一个文件并继续；最近回放应跨越自动分段边界。
        split = FakeTile("自动分段", "21001", str(source))
        split_notices = []
        manager.noticeWithRoom.connect(lambda message, room: split_notices.append((message, room)))
        manager.settings = dict(settings, recording_segment_minutes=1,
                                recording_replay_minutes=1)
        with patch("ddm.recording.SEGMENT_SECONDS", 1), patch(
                "ddm.recording.input_args",
                side_effect=lambda url, _headers: ["-re", "-stream_loop", "-1", "-i", url]):
            assert manager.start(split, recording=True)
            split_session = manager.sessions[split]
            recording_started_at = split_session.recording_started_at
            assert recording_started_at > 0
            time.sleep(2.3)
            with patch("ddm.recording.time.monotonic",
                       return_value=split_session.output_started_at + 61):
                manager._poll()
            assert split_session.rotating, "达到设置时长后应结束当前文件"
            assert until(app, lambda: split_session.chunk >= 2 and
                         not split_session.rotating and not manager.exports, 10), \
                "第一段导出后应自动启动下一段"
            assert split_session.recording_started_at == recording_started_at < split_session.output_started_at
            time.sleep(1.3)
            manager.stop(split)
            assert until(app, lambda: split not in manager.sessions and
                         not manager.exports, 15), "停止后应完成最后一段和回放导出"
        split_files = sorted((root / "out").glob("自动分段*.mp4"))
        replay_files = sorted((root / "out" / "replays").glob("自动分段*.mp4"))
        assert len(split_files) == 2, split_files
        assert len(replay_files) == 1, replay_files
        rotation_notices = [room for message, room in split_notices
                            if '正在保存分段' in message or '分段已保存' in message]
        assert len(rotation_notices) == 2 and all(
            room.get('room_id') == '21001' for room in rotation_notices)
        for path in split_files + replay_files:
            assert path.stat().st_size > 500, path
            _run_text([ffmpeg, "-v", "error", "-i", str(path), "-f", "null", "-"])

        transcoded = FakeTile("主播转码", "25002", str(source))
        manager.settings = dict(settings, recording_format="mkv", recording_codec="h264",
                                recording_bitrate=8500, recording_fps=12)
        assert manager.start(transcoded, recording=True)
        assert until(app, lambda: transcoded not in manager.sessions and
                     not manager.exports)
        mkv_files = list((root / "out").glob("主播转码*.mkv"))
        assert len(mkv_files) == 1 and mkv_files[0].stat().st_size > 500
        if probe:
            result = subprocess.run([probe, "-v", "error", "-show_entries",
                                     "stream=codec_name", "-of", "csv=p=0", str(mkv_files[0])],
                                    check=True, capture_output=True, text=True)
            assert "h264" in result.stdout and "aac" in result.stdout
        for fmt in ("mov", "ts"):
            alternate = FakeTile(f"主播_{fmt}", f"25{fmt}", str(source))
            manager.settings = dict(settings, recording_format=fmt, recording_codec="h264")
            assert manager.start(alternate, recording=True)
            assert until(app, lambda: alternate not in manager.sessions and
                         not manager.exports), fmt
            files = list((root / "out").glob(f"主播_{fmt}*.{fmt}"))
            assert len(files) == 1 and files[0].stat().st_size > 500, fmt
            if probe:
                result = subprocess.run([probe, "-v", "error", "-show_entries",
                                         "stream=codec_type", "-of", "csv=p=0", str(files[0])],
                                        check=True, capture_output=True, text=True)
                assert "video" in result.stdout and "audio" in result.stdout
        # 真跑一次硬件编码：auto 选中显卡时把那一族钉死在设置里再录一遍，
        # 确认这段命令在本机起得来、出来的确实还是 h264。
        auto_encoder, _auto_extra, auto_family = resolve_encoder("auto", ffmpeg)
        if auto_family == "cpu":
            print(f"本机 auto 解析为 {auto_encoder}（没有可用的硬件编码器），"
                  "跳过硬件编码录制自检")
        else:
            hardware = FakeTile(f"硬件_{auto_family}", f"27{auto_family}", str(source))
            manager.settings = dict(settings, recording_format="mp4", recording_codec="h264",
                                    recording_encoder=auto_family)
            assert manager.start(hardware, recording=True)
            assert until(app, lambda: hardware not in manager.sessions and
                         not manager.exports, 30), f"{auto_family} 硬件录制没收尾"
            hardware_files = list((root / "out").glob(f"硬件_{auto_family}*.mp4"))
            assert len(hardware_files) == 1, f"{auto_family} 硬件录制没出文件"
            assert hardware_files[0].stat().st_size > 500
            assert_h264(ffprobe_path(ffmpeg), hardware_files[0],
                        f"{auto_family} 硬件录制", ffmpeg)
            print(f"本机 auto 解析为 {auto_encoder}，硬件编码录制自检通过")

        # AV1 源 + MOV：FFmpeg 的 MOV 复用器明确拒绝 AV1（"av1 only supported in
        # MP4 and AVIF"），所以扩展名要换成 mp4，否则这一路直接启动即失败。
        av1_source = root / "source-av1.mp4"
        made_av1 = subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
             "-f", "lavfi", "-i", "color=c=red:s=160x90:r=10",
             "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
             "-t", "2", "-c:v", "libsvtav1", "-preset", "12", "-c:a", "aac",
             str(av1_source)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if made_av1.returncode:
            print("这份 FFmpeg 编不出 AV1，跳过 AV1 选 MOV 的容器修正自检")
        else:
            for codec in ("copy", "h264"):
                av1_tile = FakeTile(f"AV1_{codec}", f"28{codec}", str(av1_source))
                av1_tile.stream_codec = "av1"
                manager.settings = dict(settings, recording_format="mov",
                                        recording_codec=codec)
                assert manager.start(av1_tile, recording=True)
                assert until(app, lambda target=av1_tile: target not in manager.sessions and
                             not manager.exports, 30), f"AV1 {codec} 录制没收尾"
                ext = "mp4" if codec == "copy" else "mov"
                av1_files = list((root / "out").glob(f"AV1_{codec}*.{ext}"))
                assert len(av1_files) == 1 and av1_files[0].stat().st_size > 500, \
                    f"AV1 {codec} 录制格式不正确"
            print("AV1 直存换 MP4、重编码保留 MOV：通过")

            avc_source = root / "source-avc.mp4"
            _run_text([ffmpeg, "-y", "-v", "error", "-i", str(source),
                       "-c:v", "libx264", "-c:a", "copy", str(avc_source)])
            switch = FakeTile("混合编码", "29000", str(avc_source))
            switch.stream_codec = "avc"
            manager.settings = dict(settings, recording_format="mov", recording_codec="copy",
                                    recording_replay_enabled=False)
            assert manager.start(switch, recording=True)
            for codec, path in (("av1", av1_source), ("avc", avc_source)):
                process = manager.sessions[switch].process
                assert process is not None
                process.wait(timeout=15)
                switch.stream_codec, switch.stream_url = codec, str(path)
                manager.on_resolved(switch)
                manager._poll()
            assert until(app, lambda: switch not in manager.sessions and not manager.exports, 20)
            outputs = sorted((root / "out").glob("混合编码*.*"))
            outputs = [path for path in outputs if path.suffix in (".mov", ".mp4")]
            assert len(outputs) == 3, outputs
            total_frames = 0
            for path in outputs:
                decoded = _run_text([ffmpeg, "-v", "error", "-i", str(path),
                                     "-progress", "pipe:1", "-f", "null", "-"])
                frames = [int(line.split("=")[1]) for line in decoded.stdout.splitlines()
                          if line.startswith("frame=")]
                assert frames[-1] == 20 and not decoded.stderr, (path, decoded.stderr)
                total_frames += frames[-1]
            assert total_frames == 60, "换编码必须分别保存全部画面，不能静默丢帧"

        pending = Future()
        queued = FakeTile("后台探测", "29100", str(source))
        manager.settings = dict(settings, recording_codec="h264")
        with patch("ddm.recording.resolve_encoder_async", return_value=pending):
            assert manager.start(queued, recording=True)
            assert manager.sessions[queued].process is None
            manager.stop(queued)
            pending.set_result(("libx264", ["-preset", "veryfast"], "cpu"))
            manager._poll()
        assert queued not in manager.sessions, "停止等待中的会话后不能在后台启动录制"

        failed = Future()
        failed.set_result(("h264_nvenc", ["-gpu", "999"], "nvenc"))
        fallback = FakeTile("运行时回退", "29200", str(source))
        with patch("ddm.recording.resolve_encoder_async", return_value=failed):
            assert manager.start(fallback, recording=True)
        fallback_session = manager.sessions[fallback]
        assert until(app, lambda: fallback not in manager.sessions and not manager.exports, 20)
        assert fallback_session.encoder is not None and fallback_session.encoder[2] == "cpu", \
            "硬件初始化失败后必须回退 CPU"
        assert_h264(ffprobe_path(ffmpeg), next((root / "out").glob("运行时回退*.mp4")),
                    "CPU 回退", ffmpeg)

        ten_bit = root / "source-ten-bit.mkv"
        _run_text([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i",
                   "color=s=256x144:r=10,format=yuv420p10le", "-f", "lavfi", "-i",
                   "sine=frequency=440:sample_rate=44100", "-t", "2", "-c:v", "ffv1",
                   "-c:a", "aac", str(ten_bit)])
        ten = FakeTile("十位输入", "29300", str(ten_bit))
        ten.stream_codec = "hevc"
        assert manager.start(ten, recording=True)
        assert until(app, lambda: ten not in manager.sessions and not manager.exports, 20)
        ten_output = next((root / "out").glob("十位输入*.mp4"))
        assert_h264(ffprobe_path(ffmpeg), ten_output, "10-bit 输入", ffmpeg)
        if probe:
            pixel = _run_text([probe, "-v", "error", "-select_streams", "v:0",
                               "-show_entries", "stream=pix_fmt", "-of", "csv=p=0", str(ten_output)])
            assert pixel.stdout.strip() == "yuv420p", pixel.stdout
        manager.settings = settings

        # 缓存模式不生成完整文件；结束时只删它自己创建的临时分段。
        third = FakeTile("主播丙", "30003", str(source))
        assert manager.start(third, recording=False)
        assert until(app, lambda: third not in manager.sessions)
        assert not list((root / "out").glob("主播丙*.mp4"))

        replay = FakeTile("主播丁", "40004", str(source))
        with patch("ddm.recording.SEGMENT_SECONDS", 1), patch(
                "ddm.recording.input_args",
                side_effect=lambda url, _headers: ["-re", "-stream_loop", "-1", "-i", url]):
            assert manager.start(replay, recording=False)
        assert until(app, lambda: bool(manager.sessions[replay].finished_parts()), 8)
        assert manager.save_replay(replay)
        assert until(app, lambda: not manager.exports, 8)
        # 只认主播丁那一份：结束录制时会**顺手也存一份「最近 N 分钟」**，
        # 所以前面几路（主播甲 / 主播乙 / 转码 / mov / ts）的回放也都落在
        # replays 里，用 `*.mp4` 数会数到 3 个。
        replay_files = list((root / "out" / "replays").glob("主播丁*.mp4"))
        assert len(replay_files) == 1 and replay_files[0].stat().st_size > 500
        assert manager.start(replay, recording=True)  # 缓存升级为持续录制
        with patch.object(manager, "_free_enough", return_value=False):
            manager._check_space(manager.sessions[replay])
        assert manager.sessions[replay].stopping, "空间不足应停止并保留分段，不再换备用盘"
        assert not manager.start(replay, recording=True), "正在封装时不能误报新录制成功"
        assert until(app, lambda: replay not in manager.sessions and not manager.exports)
        assert len(list((root / "out").glob("主播丁*.mp4"))) == 1

        # 首次拉流失败后会保留录制意图；新流地址到来时自动续录。
        reconnect = FakeTile("主播戊", "50005", str(root / "missing.mp4"))
        assert manager.start(reconnect, recording=True)
        assert until(app, lambda: reconnect in manager.sessions and
                     manager.sessions[reconnect].process is None, 8)
        reconnect.stream_url = str(source)
        manager.on_resolved(reconnect)
        assert until(app, lambda: reconnect not in manager.sessions and
                     not manager.exports, 8)
        assert len(list((root / "out").glob("主播戊*.mp4"))) == 1
        manager.shutdown()

        room = {"uname": "格子录制", "room_id": "60006", "live": False,
                "muted": True, "volume": 42, "quality": 250}
        window = MainWindow([dict(room)], [dict(room)], layout_id="main2", state={})
        window.setGeometry(-9000, -9000, 1200, 700)
        window.show()
        app.processEvents()
        tile = window.wall.tiles[0]
        window.settings.update(dict(settings, recording_lock_quality=False, recording_replay_storage="disk"))
        def choose_capture(index, expected):
            tile.recording_button.click()
            menu = app.activePopupWidget()
            assert menu is not None
            action = menu.actions()[index]
            assert action.text() == expected, action.text()
            menu.hide()
            action.trigger()

        assert "● REC" in tile.recording_button.text()
        assert not tile.recording_button.property('recording')
        assert tile.volume_label.x() < tile.status_label.x() < tile.recording_button.x(), \
            "音量控件应在底栏左侧，录制按钮在右侧"
        tile.room["live"] = True
        tile.stream_url = str(source)
        tile.stream_headers = {}
        window.settings["recording_lock_quality"] = True
        before_quality = tile.quality
        window.settings['recording_dir'] = ''
        with patch('ddm.recording_output.default_recording_directory', return_value=default_folder), \
                patch.object(window, 'open_settings', return_value=False) as open_settings, \
                patch('ddm.recording.SEGMENT_SECONDS', 30), patch(
                'ddm.recording.input_args', side_effect=lambda url, _headers:
                ['-re', '-stream_loop', '-1', '-i', url]):
            choose_capture(1, '开启即时回放')
            open_settings.assert_not_called()
        assert window.settings['recording_dir'] == ''
        cached_session = window.recorder.sessions[tile]
        assert cached_session.folder == default_folder.resolve()
        window.settings['recording_dir'] = str(root / 'out')
        cached_process = cached_session.process
        assert cached_session.manual_replay and not cached_session.recording
        assert '● IR' in tile.recording_button.text()
        assert tile.save_clip_button.isVisible()
        assert tile.recording_button.property('replayOnly') is True
        assert '即时回放' in tile.recording_button.accessibleName()
        assert tile.quality == before_quality and tile not in window._pending_capture
        window._sync_replay_scope()
        assert window.recorder.sessions[tile] is cached_session
        assert until(app, lambda: time.monotonic() - cached_session.started_at > 1.2, 4)
        assert cached_session.process.poll() is None and not cached_session.finished_parts(), \
            'This stop must save the still-open first segment'
        # A manual stop suppresses automatic caching until the user explicitly starts it again.
        window._stop_replay(tile)
        window._stop_replay(tile)  # Repeated clicks must not export twice.
        assert until(app, lambda: tile not in window.recorder.sessions and not window.recorder.exports)
        saved_cache = set((default_folder / 'replays').glob('格子录制*.mp4'))
        assert len(saved_cache) == 1, 'Stopping the manual cache must save one replay'
        saved_path = saved_cache.pop()
        decoded = _run_text([ffmpeg, '-v', 'error', '-i', str(saved_path),
                             '-progress', 'pipe:1', '-f', 'null', '-'])
        frames = [int(line.split('=')[1]) for line in decoded.stdout.splitlines() if line.startswith('frame=')]
        assert frames and frames[-1] > 0 and not decoded.stderr, 'Saved cache must decode usable video'
        probe = ffprobe_path(ffmpeg)
        if probe:
            streams = _run_text([probe, '-v', 'error', '-show_entries', 'stream=codec_type',
                                 '-of', 'csv=p=0', str(saved_path)]).stdout
            assert 'video' in streams and 'audio' in streams, 'Saved cache must preserve both tracks'
        assert not cached_session.finished_parts(), 'Successful replay export must clean temporary cache parts'
        window.settings["recording_replay_scope"] = "all"
        window._sync_replay_scope()
        assert tile not in window.recorder.sessions
        window.settings["recording_replay_scope"] = "recorded"
        window._start_replay(tile)
        cached_session = window.recorder.sessions[tile]
        cached_process = cached_session.process
        assert cached_session.manual_replay and not cached_session.recording
        replay_started_at = cached_session.started_at
        assert not cached_session.recording_started_at
        promotion_time = replay_started_at + 1
        with patch('ddm.recording.time.monotonic', return_value=promotion_time):
            choose_capture(0, '开始录制')
        assert tile in window.recorder.sessions
        assert window.recorder.sessions[tile] is cached_session
        assert cached_session.process is cached_process, "转为录制应复用回放进程和已有缓存"
        assert cached_session.recording_started_at == cached_session.output_started_at == promotion_time
        assert "● REC" in tile.recording_button.text()
        assert tile.save_clip_button.isVisible()
        assert tile.recording_button.property('replayOnly') is False
        assert tile.recording_button.property("recording") is True
        assert tile.recording_time.text(), "Recording status signal must update the duration label"
        window._fill_plugin_menu(tile)
        labels = [label for label, _callback in tile.plugin_actions]
        assert any("停止录制" in label for label in labels)
        assert any("保存最近" in label for label in labels)
        window.settings['recording_replay_save_on_stop'] = False
        with patch.object(window.recorder, 'save_replay') as save:
            tile.save_clip_button.click()
            tile.save_clip_button.click()
            assert save.call_count == 2
            choose_capture(1, '关闭即时回放')
            assert save.call_count == 2 and tile.save_clip_button.isHidden()
            assert cached_session.recording and not cached_session.stopping
            assert cached_session.process is cached_process
            choose_capture(1, '开启即时回放')
            assert tile.save_clip_button.isVisible()
        window.settings['recording_replay_save_on_stop'] = True
        window._offline_tile(tile)
        assert until(app, lambda: tile not in window.recorder.sessions and
                     not window.recorder.exports)
        assert tile.recording_button.property("recording") is False
        assert not tile.recording_time.text(), "Stopping must clear the duration label"
        # A replay started before recording must survive stopping the full recording.
        tile.room["live"] = True
        tile.stream_url = str(source)
        window.settings["recording_lock_quality"] = False
        with patch('ddm.recording.SEGMENT_SECONDS', 1), patch(
                'ddm.recording.input_args', side_effect=lambda url, _headers:
                ['-re', '-stream_loop', '-1', '-i', url]):
            choose_capture(1, '开启即时回放')
            choose_capture(0, '开始录制')
            session = window.recorder.sessions[tile]
            assert until(app, lambda: bool(session.finished_parts()), 8)
            choose_capture(0, '停止录制')
            assert until(app, lambda: not session.recording and not window.recorder.exports)
            assert window.recorder.sessions[tile] is session and session.replay_parts
            assert tile.save_clip_button.isVisible() and "IR" in tile.recording_button.text()
            before = set((root / 'out' / 'replays').glob('格子录制*.mp4'))
            window.settings['recording_replay_save_on_stop'] = False
            with patch.dict(window.settings, notifications_enabled=False):
                with patch.object(session, 'finished_parts', return_value=[]), patch.object(session, 'replay_parts', []):
                    tile.save_clip_button.click()
                    assert '分段' in tile.volume_feedback.text and not window.recorder.exports
                tile.save_clip_button.click()
                assert tile.save_clip_button.export_state == 'exporting'
                assert not tile.volume_feedback.isVisible()
                pending = window.sidebar.notification_button.center.entries[-1]
                assert '正在导出' in pending.message
                assert until(app, lambda: not window.recorder.exports)
                assert tile.save_clip_button.export_state == 'saved'
                assert not tile.volume_feedback.isVisible()
                assert '已保存' in pending.message and Path(pending.file_path).is_file()
            choose_capture(1, '关闭即时回放')
            assert until(app, lambda: tile not in window.recorder.sessions and not window.recorder.exports)
            assert len(set((root / 'out' / 'replays').glob('格子录制*.mp4')) - before) == 1
            window.settings['recording_replay_save_on_stop'] = True

            # Auto replay can be stopped even before the first segment seals.
            before = set((root / 'out' / 'replays').glob('格子录制*.mp4'))
            choose_capture(0, '开始录制')
            session = window.recorder.sessions[tile]
            process = session.process
            assert tile.save_clip_button.isVisible()
            choose_capture(1, '关闭即时回放')
            assert session.save_on_seal and tile.save_clip_button.isHidden()
            assert until(app, lambda: not session.save_on_seal and not window.recorder.exports, 8)
            assert session.process is process and process.poll() is None
            choose_capture(0, '停止录制')
            assert until(app, lambda: tile not in window.recorder.sessions and not window.recorder.exports)
            assert len(set((root / 'out' / 'replays').glob('格子录制*.mp4')) - before) == 1
        hidden = window.wall.tiles[1]
        hidden.set_room({"uname": "隐藏格子", "room_id": "60007", "live": False})
        hidden.room["live"] = True
        hidden.stream_url = str(source)
        assert window.recorder.start(hidden, recording=True)
        tile.room["live"] = True  # 首格占位，否则“开播优先”会把 hidden 换到首格
        with patch.object(window, "start_tile"):
            window._on_layout_changed("1x1")
        app.processEvents()
        assert not hidden.isVisible() and window.recorder.sessions[hidden].stopping
        assert until(app, lambda: hidden not in window.recorder.sessions and
                     not window.recorder.exports)
        # 目录留空时按钮直接开始录制，不改写用户配置。
        window.settings.update(recording_dir="", recording_replay_enabled=False, recording_lock_quality=False)
        tile.stream_url = str(source)
        window._sync_recording_switch()
        with patch('ddm.recording_output.default_recording_directory', return_value=default_folder), \
                patch.object(window, "open_settings", return_value=False) as open_settings:
            tile.recording_button.click()
            open_settings.assert_not_called()
            assert window.recorder.sessions[tile].folder == default_folder.resolve()
            assert until(app, lambda: tile not in window.recorder.sessions and not window.recorder.exports)
        assert window.settings["recording_dir"] == ""
        saved_recording, = default_folder.glob("*.mp4")
        _run_text([ffmpeg, "-v", "error", "-xerror", "-i", str(saved_recording), "-f", "null", "-"])
        # 开启原画锁定：先请求原画，实际取到原画后才启动 FFmpeg；结束恢复原画前画质。
        window.settings.update(settings)
        window.settings['recording_replay_enabled'] = True
        window._sync_recording_switch()
        window.settings["recording_lock_quality"] = True
        tile.room["live"] = True
        tile.quality = 250
        tile.actual_quality = 250
        tile.stream_url = str(source)
        with patch.object(window, "start_tile") as start_tile:
            window._start_capture(tile, recording=True)
        start_tile.assert_called_once_with(tile)
        assert tile.quality == 10000 and not tile.quality_button.isEnabled()
        assert tile not in window.recorder.sessions
        tile.actual_quality = 10000
        window._finish_pending_capture(tile)
        assert tile in window.recorder.sessions
        assert tile in window._capture_quality and not tile.signalsBlocked()
        tile.set_quality(250)
        assert tile.quality == 10000, f"录制期间不能切走原画: {tile.quality}"
        with patch.object(window, "start_tile") as restart:
            window.recorder.stop(tile)
            assert until(app, lambda: tile not in window.recorder.sessions and
                         not window.recorder.exports)
        assert tile.quality == 250 and tile.quality_button.isEnabled()
        restart.assert_called_once_with(tile)
        tile.actual_quality = 250
        with patch.object(window, "start_tile"), patch.object(window, "_record_notice") as notice:
            window._start_capture(tile, recording=True)
            assert tile in window._pending_capture
            window._finish_pending_capture(tile)
        assert tile not in window.recorder.sessions
        assert tile.quality == 250 and tile.quality_button.isEnabled()
        assert "未提供原画" in notice.call_args.args[0]
        # A second button click cancels the original-quality request and unlocks the tile.
        with patch.object(window, "start_tile"):
            choose_capture(0, '开始录制')
            assert tile in window._pending_capture
            choose_capture(0, '取消录制请求')
        assert tile not in window._pending_capture and tile not in window.recorder.sessions
        assert tile.quality == 250 and not tile.quality_locked and tile.quality_button.isEnabled()
        with patch.object(window, "start_tile"):
            window._start_capture(tile, recording=True)
            assert tile in window._pending_capture
            window._on_close_tile(dict(tile.room))
        assert not tile.room.get("room_id")
        assert tile not in window._capture_quality and tile not in window._pending_capture
        assert not tile.quality_locked and tile.quality_button.isEnabled()

        # A selected resolution uses the room's actual tiers even when the global lock is off.
        tile.set_room({'room_id': '1001', 'live': True, '_streamer_recording_height': 1080})
        tile.set_quality_options([{'qn': 400, 'desc': '1920x1080'}, {'qn': 250, 'desc': '720P'}])
        tile.quality = tile.actual_quality = 250
        tile.stream_url = str(source)
        window.settings['recording_lock_quality'] = False
        with patch.object(window, 'start_tile') as resolve, patch.object(
                window.recorder, 'start', return_value=True) as record:
            window._start_capture(tile, recording=True)
            resolve.assert_called_once_with(tile)
            assert tile.quality == 400 and tile.quality_locked
            tile.set_quality(10000)
            assert tile.quality == 400
            record.assert_not_called()
            tile.set_actual_quality(400)
            window._finish_pending_capture(tile)
            record.assert_called_once_with(tile, recording=True)
            window._restore_capture_quality(tile)
            assert tile.quality == 250 and not tile.quality_locked
            assert resolve.call_count == 2

        tile.set_actual_quality(250)
        window.recorder.sessions[tile] = SimpleNamespace(recording=False, stopping=False, supports_replay=True, replay_disabled=False)
        with patch.object(window.recorder, 'stop') as stop, patch.object(window, 'start_tile') as resolve:
            window._start_capture(tile, recording=True)
            stop.assert_called_once_with(tile)
            resolve.assert_not_called()
            window.recorder.sessions.pop(tile)
            window.capture_control.record_state_changed(tile)
            resolve.assert_called_once_with(tile)
            window.capture_control.toggle_recording(tile)
            assert tile.quality == 250 and not tile.quality_locked
            assert tile not in window._pending_capture

        # The shared highest-quality setting also works for a fixed source with no selectable tiers.
        tile.set_room({'room_id': 'fixture:7', 'live': True, '_streamer_recording_height': 0})
        tile.set_quality_options([{'qn': 0, 'desc': '直播源决定'}])
        tile.stream_url = str(source)
        with patch.object(window, 'start_tile') as resolve, patch.object(
                window.recorder, 'start', return_value=True) as record:
            window._start_capture(tile, recording=True)
            record.assert_called_once_with(tile, recording=True)
            resolve.assert_not_called()
            assert tile not in window._pending_capture

        # A platform-specific tier may have no numerical resolution mapping.
        tile.set_room({'room_id': 'fixture:7', 'live': True,
                       '_streamer_recording_choice': {'qn': 7, 'label': '原始码率'}})
        tile.quality = 2
        tile.set_actual_quality(2)
        tile.stream_url = str(source)
        with patch.object(window, 'start_tile') as resolve, patch.object(
                window.recorder, 'start', return_value=True) as record, patch.object(window, '_record_notice') as notice:
            window._start_capture(tile, recording=True)
            assert tile.quality == 7 and tile.quality_locked
            resolve.assert_called_once_with(tile)
            tile.set_actual_quality(2)
            window._finish_pending_capture(tile)
            record.assert_not_called()
            assert '原始码率' in notice.call_args.args[0]
            assert tile.quality == 2 and not tile.quality_locked
        window.close()
    print("FFmpeg 双格独立录制、设置、原画锁定、即时回放、满盘停止与断流续录：通过")


if __name__ == "__main__":
    with isolated_window_tasks():
        main()
