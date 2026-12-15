"""Local video fixture for the experimental DirectComposition surface, never loaded by the app."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import time
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from ddm import theme
from ddm.app import MainWindow
from ddm.player import TilePlayer
from ddm.recording import ffmpeg_path
from composition import Composition
from load import measure


def settle(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(.004)


def capture(folder, window, tiles):
    command = [str(folder / 'capture.exe'), str(os.getpid()), str(int(window.winId())),
               *(str(int(tile.video.winId())) for tile in tiles)]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True,
                          creationflags=subprocess.CREATE_NO_WINDOW) as process:
        deadline = time.monotonic() + 10
        while process.poll() is None and time.monotonic() < deadline:
            settle(.01)
        if process.poll() is None:
            process.kill()
            raise TimeoutError('WGC capture')
        if process.returncode:
            raise RuntimeError(f'Capture failed: {process.returncode}')
        values = [tuple(map(int, line.split())) for line in process.stdout]
    assert len(values) == 2 * len(tiles)
    return list(zip(values[:len(tiles)], values[len(tiles):]))


def batch(tiles, scene, rows):
    for tile in tiles:
        tile.set_controls_visible(False)
        overlay = tile.video_danmaku
        overlay.clear()
        overlay.set_enabled(True)
        overlay.set_active(True)
        overlay.set_paused(False)
        assert overlay.lane_count() >= rows, (overlay.size(), overlay.lane_count())
        for lane in range(rows):
            assert overlay.add_event({'text': f'GPU 弹幕 {lane} 8888'})
    settle(.25)
    for tile in tiles:
        overlay = tile.video_danmaku
        assert len(overlay.comments) == rows
        # Start all tiles at the same relative position, away from edge clipping.
        for comment in overlay.comments:
            width = comment.image.width() / comment.image.devicePixelRatioF()
            comment.x = .70 * overlay.width() - .30 * width
        overlay._last_tick = time.perf_counter()
    if scene:
        scene.submit()
    settle(.15)


def run_stage(folder, window, scene, name, tiles, rows):
    batch(tiles, scene, rows)
    readings = capture(folder, window, tiles)
    print(json.dumps(dict(stage=name, dpr=window.devicePixelRatioF(), rows=rows,
                          pixels=readings)), flush=True)
    for tile, (first, second) in zip(tiles, readings):
        size = tile.video.size()
        area = size.width() * size.height() * tile.video.devicePixelRatioF() ** 2
        assert min(first[0], second[0]) > .45 * area, ('video missing', first, second, area)
        assert min(first[1], second[1]) > 60 and first[2] > second[2], ('text missing or static', first, second)


def check_controls(folder, window, tiles, scene):
    # A held comment straddles the right edge of tile 0, beneath the close button.
    first = tiles[0]
    for tile in tiles[1:]:
        tile.video_danmaku.clear()
    batch([first], scene, 1)
    overlay = first.video_danmaku
    overlay.set_paused(True)
    overlay.comments[0].x = overlay.width() - 85
    scene.submit()
    counts = []
    try:
        for visible in (False, True, False):
            first.set_controls_visible(visible)
            first._controls_hide_timer.stop()
            first._control_hover_timer.stop()
            settle(.15)
            readings = capture(folder, window, tiles)
            assert first.controls.isVisible() == visible
            assert all(a[1] == b[1] == 0 for a, b in readings[1:]), 'Comment leaked into adjacent video'
            a, b = readings[0]
            assert a[1:] == b[1:], 'Held comment changed position'
            counts.append(a[1])
        print('Control occlusion:', counts, flush=True)
        assert counts[0] == counts[2] and counts[0] > counts[1] > 0
    finally:
        overlay.set_paused(False)


def compare(folder, window, tiles, scene):
    rows = min(6, *(tile.video_danmaku.lane_count() for tile in tiles))
    assert rows > 0
    for gpu in (False, True, True, False):
        for tile in tiles:
            overlay = tile.video_danmaku
            overlay.clear()
            overlay.set_raster_frame_interval(50 if gpu else None)
        scene.submit()
        window.settings['danmaku_obs_capture'] = not gpu
        window.apply_danmaku_settings()
        mode = 'dcomp' if gpu else 'raster'
        run_stage(folder, window, scene if gpu else None, mode, tiles, rows)
        stats = measure(settle, 3)
        assert all(len(t.video_danmaku.comments) == rows for t in tiles)
        print(json.dumps(dict(backend=mode, tiles=len(tiles), rows=rows, **stats)), flush=True)
    for tile in tiles:
        tile.video_danmaku.clear()


def exercise(folder, window, cross_screen, benchmark):
    # Orientation changes can append an empty slot to the wall.
    tiles = tuple(window.wall.tiles)
    handles = [int(tile.video.winId()) for tile in tiles]
    window.wall.ensure_quick_danmaku_layer = lambda: None
    for tile in tiles:
        # Retain comment admission, rasterization and motion bookkeeping at Quick cadence.
        tile.video_danmaku.set_raster_frame_interval(50)
    scene = Composition(folder / 'layer.dll', tiles)
    try:
        if benchmark:
            compare(folder, window, tiles, scene)
        else:
            run_stage(folder, window, scene, 'window', tiles, 2)
        if cross_screen:
            check_controls(folder, window, tiles, scene)
            screens = QApplication.screens()
            assert len(screens) >= 2
            for screen in (screens[1], screens[0]):
                window.showNormal()
                window.resize(820, 650)
                window.move(screen.availableGeometry().center() - window.rect().center())
                settle(.55)
                window.showMaximized()
                settle(.7)
                assert window.screen() == screen
                run_stage(folder, window, scene, 'maximized', tiles, 2)
            window._on_fullscreen(tiles[0])
            settle(.6)
            assert window._fullscreen_tile is tiles[0]
            run_stage(folder, window, scene, 'fullscreen', [tiles[0]], 2)
            window._exit_fullscreen()
            settle(.7)
            run_stage(folder, window, scene, 'restored', tiles, 2)
        assert handles == [int(tile.video.winId()) for tile in tiles]
    finally:
        scene.close()
    settle(.2)
    assert all(a[1] == b[1] == 0 for a, b in capture(folder, window, tiles))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    parser.add_argument('--side', type=int, choices=range(1, 5), default=1)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--screens', action='store_true')
    mode.add_argument('--benchmark', action='store_true')
    args = parser.parse_args()
    assert os.environ['DDM_NO_SAVE'] == '1' and os.environ['DDM_CHECK_MODE'] == 'offline'
    assert os.environ['DDM_QTQUICK_DANMAKU'] == '1'
    folder = args.folder.resolve()
    source = folder / 'green.mp4'
    if not source.exists():
        subprocess.run([ffmpeg_path(), '-hide_banner', '-loglevel', 'error', '-f', 'lavfi',
                        '-i', 'color=c=green:s=640x360:r=30', '-t', '30', '-c:v', 'libx264',
                        '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', str(source)], check=True)
    app = QApplication([])
    assert app.platformName() == 'windows'
    app.setStyleSheet(theme.qss())
    rooms = [dict(room_id=str(9800 + i), uname=f'Local {i}', live=False) for i in range(args.side**2)]
    with ExitStack() as stack:
        for name in ('start_all', 'start_tile', 'refresh_status', 'refresh_stats', 'refresh_account',
                     'load_room_avatars', 'load_cached_avatars', 'sync_danmaku', 'load_cached_covers',
                     '_check_startup_update', '_check_startup_plugins', '_upgrade_fullscreen_quality'):
            stack.enter_context(patch.object(MainWindow, name, return_value=False))
        stack.enter_context(patch('ddm.plugins.DEFAULT_PLUGINS_DIR', str(folder / 'empty-plugins')))
        settings = dict(close_behavior='exit', video_danmaku_size=18, video_danmaku_scale=False,
                        video_danmaku_color_mode='custom', video_danmaku_color='#ff00ff',
                        video_danmaku_area=100, video_danmaku_opacity=100)
        window = MainWindow(rooms, [dict(room) for room in rooms], layout_id=f'{args.side}x{args.side}',
                            state={'plugins_enabled': [], 'settings': settings})
        window.setAttribute(Qt.WA_ShowWithoutActivating)
        window.setWindowFlags(window.windowFlags() | Qt.WindowDoesNotAcceptFocus | Qt.WindowStaysOnBottomHint)
        window.resize(1500, 900)
        window.move(window.screen().availableGeometry().center() - window.rect().center())
        window._fullscreen_cursor.start = lambda: None
        window.show()
        stack.callback(window.close)
        settle(.3)
        assert len(window.wall.tiles) == len(rooms)
        for tile in window.wall.tiles:
            player = TilePlayer(tile.video, silent=True)
            window.players[tile] = player
            player.play(str(source))
            player.player.loop_file = 'inf'
            tile.set_video_active(True)
        settle(1.5)
        assert all(player.player.video_out_params for player in window.players.values())
        exercise(folder, window, args.screens, args.benchmark)
        print('PASS', flush=True)


if __name__ == '__main__':
    main()
