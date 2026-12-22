"""Windows two-screen MCP route check. Run on an isolated desktop with DDM_MCP_PYTHON."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


async def client(pid, maximized):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    server = StdioServerParameters(command=sys.executable, args=[str(ROOT / 'tools/host_mcp/server.py')])
    async with stdio_client(server) as streams, ClientSession(*streams) as session:
        await session.initialize()
        result = await session.call_tool('drag_main_window', dict(pid=pid, round_trips=2, from_maximized=maximized))
        assert not result.isError, result.content
        data = json.loads(result.content[0].text)
        print(json.dumps(data), flush=True)
        assert data['restored'] and data['reason'] == 'complete' and data['crossings'] == 4
        assert data['crossing_heartbeat_ms'] and data['restore_ms'] is not None
        assert not any(p['phase'] == 'moving' for p in data['phases'])
        crossings = [p for p in data['geometry'] if p['phase'] == 'crossing']
        assert len(crossings) == 4
        assert all(p['scale'] == data['geometry'][0]['scale'] for p in crossings)
        if len({p['native_dpi'] for p in crossings}) > 1:
            phases = [row['phase'] for row in data['phases']]
            assert 'dpi-held' in phases and phases.count('dpi-release') == 1
            assert 'layout-begin' not in phases[phases.index('dpi-held'):phases.index('exit')]
        first, last = data['geometry'][0], data['geometry'][-1]
        assert first['maximized'] == last['maximized'] == maximized
        assert first['frame_px'] == last['frame_px'] and first['client_dip'] == last['client_dip']
        if maximized:
            normal = next(r for r in data['geometry'] if r['phase'] == 'normal')
            assert not normal['maximized'] and normal['client_dip'] != first['client_dip']
        assert (data['prepare_ms'] is not None) == maximized
        if '--overlay' in sys.argv:
            assert first['comments_visible'] and last['comments_visible']
            assert data['visible_comment_samples'] > data['heartbeat_count'] * .8
            assert any(x['comments_visible'] for x in data['geometry'] if x['phase'] == 'before-restore')
        assert len(data['players']) == 2
        assert all(p['same_session'] and p['advanced_s'] > 0 for p in data['players'])


def check_landing(window, wait):
    """End a native move on the other monitor instead of restoring the source first."""
    import ctypes
    from ctypes import wintypes
    from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QObject, QPoint, Qt
    from PySide6.QtWidgets import QApplication
    from ddm.main_window_diagnostics import NativeRoute

    home, client = window.screen(), window.size()
    players = [(tile, player, player.play_session) for tile, player in window.players.items()]
    layer = window.wall._quick_danmaku_layer
    route = NativeRoute(window)
    widgets = (window.centralWidget(), window.sidebar, window._content, window.wall)
    initial_layout = [w.geometry() for w in widgets]
    children = {int(w.internalWinId()) for w in widgets if w.internalWinId()}
    child_sizes, landing_sizes = [], []

    class SizeProbe(QAbstractNativeEventFilter):
        def nativeEventFilter(self, kind, message):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 5:  # WM_SIZE
                if msg.hWnd in children and window.dpi_control.dpi_held:
                    child_sizes.append(msg.lParam)
                elif msg.hWnd == route.hwnd and not window.dpi_control.dpi_held:
                    landing_sizes.append((msg.lParam & 0xffff, msg.lParam >> 16))
            return False, 0

    # Count what arrives before the batch coalesces QWidget notifications.
    video = window.wall.tiles[0].video
    scale_events = []

    class ScaleProbe(QObject):
        def eventFilter(self, watched, event):
            if watched is video and event.type() == QEvent.DevicePixelRatioChange:
                scale_events.append(event.type())
            return False

    scale_probe = ScaleProbe()
    begin = window.dpi_control.begin

    def observe():
        begin()
        QApplication.instance().installEventFilter(scale_probe)

    probe = SizeProbe()
    QApplication.instance().installNativeEventFilter(probe)
    try:
        # Cross the boundary slowly. The narrower overlay can select the
        # target monitor before the main window does.
        def bounds(widget):
            rect = wintypes.RECT()
            assert route.api.GetWindowRect(wintypes.HWND(int(widget.winId())), ctypes.byref(rect))
            return rect.left, rect.top, rect.right, rect.bottom

        initial_scale = window.devicePixelRatioF()
        initial_frame = route.rect()[2:]
        initial_video = [bounds(t.video) for t in window.wall.tiles[:2]]
        for step in (1.30, 1.38, 1.46, 1.60, 2):
            route.move(step)
            wait(220)
            wall, overlay = bounds(window.wall), bounds(layer.window)
            assert all(abs(a-b) <= 2 for a, b in zip(wall, overlay)), (step, wall, overlay)
            scale = layer.stage.scale() * layer.window.devicePixelRatio()
            assert abs(scale - window.wall.devicePixelRatioF()) < .01, (step, scale)
            assert route.rect()[2:] == initial_frame
            # The OS caption height can change while the rendering scale stays fixed.
            assert window.devicePixelRatioF() == initial_scale, (
                step, window.devicePixelRatioF(), window.size(), client)
            for index, tile in enumerate(window.wall.tiles[:2]):
                old = initial_video[index]
                new = bounds(tile.video)
                assert (old[2]-old[0], old[3]-old[1]) == (new[2]-new[0], new[3]-new[1]), (step, old, new)
            assert initial_layout == [w.geometry() for w in widgets]
        assert not child_sizes, child_sizes
        if window.dpi_control.dpi_held:
            assert window.testAttribute(Qt.WA_StaticContents)
            assert not window.layout().isEnabled() and window.updatesEnabled()
        assert layer.window.isVisible() and layer.items
        image = layer.window.grabWindow()
        assert not image.isNull() and image.pixelColor(image.width() // 2, image.height() - 2).alpha() == 0
    finally:
        try:
            landing_sizes.clear()
            with patch.object(window.dpi_control, 'begin', observe):
                route.api.SendMessageW(route.hwnd, 0x0232, 0, 0)  # WM_EXITSIZEMOVE
        finally:
            QApplication.instance().removeEventFilter(scale_probe)
            QApplication.instance().removeNativeEventFilter(probe)
    wait(600)
    assert not window.dpi_control._landing_windows
    assert len(set(landing_sizes)) <= 1, landing_sizes
    assert window.layout().isEnabled() and not window.testAttribute(Qt.WA_StaticContents)
    assert window.centralWidget().size() == window.size()
    assert window.screen() is not home and window.size() == client, (window.size(), client)
    assert window.devicePixelRatioF() == window.screen().devicePixelRatio()
    if window.devicePixelRatioF() != initial_scale:
        assert len(scale_events) == 1, len(scale_events)
    for tile in window.wall.tiles[:2]:
        handle = tile.video.windowHandle()
        assert handle.screen() is window.screen()
        assert handle.devicePixelRatio() == window.devicePixelRatioF()
    assert not window.dpi_control.dpi_held
    assert not window._interactive_resize and not layer._surface_dirty
    assert layer.window.isVisible() and layer.items
    assert layer.window.position() == window.wall.mapToGlobal(QPoint())
    assert layer.window.size() == window.wall.size()
    assert all(window.players[t] is player and player.play_session == session for t, player, session in players)


def main(directory):
    import faulthandler
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtNetwork import QLocalSocket
    faulthandler.dump_traceback_later(65, exit=True)

    def wait(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    from ddm import config
    from ddm.on_demand_diagnostics import DiagnosticEndpoint
    from ddm.player import TilePlayer
    from selfcheck_main_notices import MainNoticesTests
    from selfcheck_mpv import ready

    fixture = MainNoticesTests()
    fixture.setUpClass()
    fixture.setUp()
    try:
        assert fixture.app.platformName() == 'windows' and len(fixture.app.screens()) >= 2
        fixture.stack.enter_context(patch.object(config, 'REPO', directory))
        fixture.stack.enter_context(patch.object(config, 'CONFIG_PATH', str(Path(directory) / 'config.json')))
        fixture.stack.enter_context(patch.object(config, 'DATA_ROOT', directory, create=True))
        fixture.stack.enter_context(patch.dict(os.environ, DDM_SETTINGS_PROCESS='0'))
        rooms = [dict(room_id=str(i + 1), uname='test', live=True, muted=True) for i in range(2)]
        window = fixture.window(rooms, layout_id='custom_grid16_169')
        # The moving sidebar can pass under the pointer. Only use the local
        # clips below, never resolve a hover preview for the fixture's fake rooms.
        window.hover_preview.enabled = False
        window.hover_preview.cancel()
        window.setGeometry(80, 80, 1200, 750)
        wait(400)
        endpoint = DiagnosticEndpoint(window, directory, directory)
        assert endpoint.listening
        fixture.addCleanup(endpoint.close)
        source = str(Path(directory) / 'video.mp4')
        subprocess.run(['ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=blue:s=640x360:r=30',
                        '-t', '60', '-c:v', 'libx264', '-preset', 'ultrafast', source], check=True, timeout=30)
        for tile in window.wall.tiles[:2]:
            player = TilePlayer(tile.video, silent=True)
            window.players[tile] = player
            player.play(source)
            ready(fixture.app, player)
        maximized = '--maximized' in sys.argv
        if maximized:
            window.showMaximized()
            wait(500)
            original = window.geometry(), window.normalGeometry()
            socket = QLocalSocket()
            socket.connectToServer(endpoint.server.serverName())
            assert socket.waitForConnected(1000)
            request = dict(protocol=1, mode='main-window-drag-maximized', seconds=4)
            socket.write(json.dumps(request).encode() + b'\n')
            socket.flush()
            wait(400)
            assert endpoint.active and not window.isMaximized()
            socket.abort()
            wait(400)
            assert endpoint.active is None and window.isMaximized()
            assert (window.geometry(), window.normalGeometry()) == original
        if '--overlay' in sys.argv:
            overlay = window.wall.tiles[0].video_danmaku
            overlay.set_enabled(True)
            overlay.set_active(True)
            overlay.set_paused(False)
            timer = QTimer(window, interval=400)
            timer.timeout.connect(lambda: overlay.add_event(dict(text='local test')))
            timer.start()
            assert overlay.add_event(dict(text='start'))
        wait(600)
        original = window.geometry(), window.normalGeometry()
        command = [os.environ['DDM_MCP_PYTHON'], __file__, '--client', str(os.getpid()), str(int(maximized))]
        if '--overlay' in sys.argv:
            command.append('--overlay')
        with subprocess.Popen(command) as process:
            for _ in range(600):
                if process.poll() is not None:
                    break
                wait(50)
            else:
                process.kill()
            assert process.wait() == 0
        wait(350)
        assert (window.geometry(), window.normalGeometry()) == original
        assert window.isMaximized() == maximized and endpoint.active is None
        if not maximized and '--overlay' in sys.argv:
            check_landing(window, wait)
    finally:
        fixture.doCleanups()
        faulthandler.cancel_dump_traceback_later()


if __name__ == '__main__':
    if sys.argv[1:2] == ['--client']:
        asyncio.run(client(int(sys.argv[2]), bool(int(sys.argv[3]))))
    else:
        with tempfile.TemporaryDirectory(prefix='ddm-mcp-drag-') as directory:
            main(directory)
