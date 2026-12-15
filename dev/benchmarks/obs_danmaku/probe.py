"""Local video fixture for the OBS compatibility switch and its DirectComposition backend."""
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
from ddm.video_danmaku_composition import Composition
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


def batch(tiles, rows):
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
        overlay.set_paused(True)
        # Start all tiles at the same relative position, away from edge clipping.
        for comment in overlay.comments:
            width = comment.image.width() / comment.image.devicePixelRatioF()
            comment.x = .70 * overlay.width() - .30 * width
        overlay.set_paused(False)
    settle(.15)


def run_stage(folder, window, name, tiles, rows):
    batch(tiles, rows)
    for tile in tiles:
        surface = tile.video_danmaku.surface_control
        assert (surface.composition is not None) == (name != 'raster'), name
        if surface.composition:
            assert len(surface.composition.items) == rows
    readings = capture(folder, window, tiles)
    print(json.dumps(dict(stage=name, dpr=window.devicePixelRatioF(), rows=rows,
                          pixels=readings)), flush=True)
    for tile, (first, second) in zip(tiles, readings):
        size = tile.video.size()
        area = size.width() * size.height() * tile.video.devicePixelRatioF() ** 2
        assert min(first[0], second[0]) > .45 * area, ('video missing', first, second, area)
        assert min(first[1], second[1]) > 60 and first[2] > second[2], ('text missing or static', first, second)


def check_controls(folder, window, tiles):
    # A held comment straddles the right edge of tile 0, beneath the close button.
    first = tiles[0]
    for tile in tiles[1:]:
        tile.video_danmaku.clear()
    batch([first], 1)
    overlay = first.video_danmaku
    overlay.set_paused(True)
    overlay.comments[0].x = overlay.width() - 85
    overlay.update()
    counts = []
    try:
        # Compare the same post-transition state before and after a second cycle.
        for visible in (True, False, True, False):
            first.set_controls_visible(visible)
            first._controls_hide_timer.stop()
            first._control_hover_timer.stop()
            settle(.5)
            readings = capture(folder, window, tiles)
            assert first.controls.isVisible() == visible
            assert all(a[1] == b[1] == 0 for a, b in readings[1:]), 'Comment leaked into adjacent video'
            a, b = readings[0]
            print('Control clip:', visible, a, b, overlay.comments[0].x, flush=True)
            assert a[1:] == b[1:], 'Held comment changed position'
            counts.append(a[1])
        print('Control occlusion:', counts, flush=True)
        assert counts[1] == counts[3] and counts[1] > counts[2] > 0
    finally:
        overlay.set_paused(False)


def enable(window, enabled):
    window.settings['danmaku_obs_capture'] = enabled
    window.apply_danmaku_settings()
    settle(.15)


def check_stream(folder, window, tile):
    overlay = tile.video_danmaku
    surface = overlay.surface_control
    scene = surface.composition
    first = overlay.comments[0]
    with patch.object(overlay, '_poll_hover'):
        overlay._set_hover(first)
        assert overlay.add_event({'text': 'next message 888'})
        settle(.35)
        assert first.held and len(scene.items) == 3
        overlay._set_hover(None)
        overlay.filter_events(lambda event: event['text'] == first.text)
        settle(.1)
        assert set(scene.items) == {id(first)}
        overlay.set_paused(True)
        settle(.15)
        a, b = capture(folder, window, [tile])[0]
        assert a[1] > 60 and a[1:] == b[1:], (a, b)
        window.settings['video_danmaku_opacity'] = 35
        window.apply_danmaku_settings()
        settle(.15)
        # At 35% the glyphs must be below the capture helper's magenta threshold.
        assert scene.opacity == .35
        assert all(frame[1] == 0 for frame in capture(folder, window, [tile])[0])
        window.settings['video_danmaku_opacity'] = 100
        window.apply_danmaku_settings()
        overlay.set_paused(False)
        settle(.15)
        a, b = capture(folder, window, [tile])[0]
        assert a[2] > b[2] > 0, (a, b)
        with patch.object(scene, 'sync', side_effect=OSError('simulated device loss')):
            settle(.2)
        assert not scene.handle and surface.composition is None and overlay.timer.isActive()
        a, b = capture(folder, window, [tile])[0]
        assert a[2] > b[2] > 0, (a, b)
        enable(window, False)
        assert overlay._quick_requested
        enable(window, True)
        assert surface.composition and overlay.comments[0] is first
        first.x = 1 - first.image.width() / first.image.devicePixelRatioF()
        settle(.2)
        assert not overlay.comments and not surface.composition.items and not overlay.timer.isActive()
    print('Stream, hold, removal, pause, opacity, fallback, recovery and expiry PASS', flush=True)


def compare(folder, window, tiles):
    rows = min(6, *(tile.video_danmaku.lane_count() for tile in tiles))
    assert rows > 0
    for gpu in (False, True, True, False):
        for tile in tiles:
            overlay = tile.video_danmaku
            overlay.clear()
        enable(window, False)
        enable(window, True)
        mode = 'dcomp' if gpu else 'raster'
        with ExitStack() as stack:
            if not gpu:
                stack.enter_context(patch.object(Composition, '__init__', side_effect=OSError('no device')))
            run_stage(folder, window, mode, tiles, rows)
        stats = measure(settle, 3)
        assert all(len(t.video_danmaku.comments) == rows for t in tiles)
        print(json.dumps(dict(backend=mode, tiles=len(tiles), rows=rows, **stats)), flush=True)
    for tile in tiles:
        tile.video_danmaku.clear()


def exercise(folder, window, cross_screen, benchmark):
    # Orientation changes can append an empty slot to the wall.
    tiles = tuple(window.wall.tiles)
    handles = [int(tile.video.winId()) for tile in tiles]
    if benchmark:
        compare(folder, window, tiles)
    else:
        enable(window, True)
        run_stage(folder, window, 'window', tiles, 2)
        check_stream(folder, window, tiles[0])
        if cross_screen:
            check_controls(folder, window, tiles)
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
                run_stage(folder, window, 'maximized', tiles, 2)
            window._on_fullscreen(tiles[0])
            settle(.6)
            assert window._fullscreen_tile is tiles[0]
            run_stage(folder, window, 'fullscreen', [tiles[0]], 2)
            window._exit_fullscreen()
            settle(.7)
            run_stage(folder, window, 'restored', tiles, 2)
    assert handles == [int(tile.video.winId()) for tile in tiles]
    for tile in tiles:
        tile.video_danmaku.clear()
    settle(.15)
    assert all(a[1] == b[1] == 0 for a, b in capture(folder, window, tiles))
    enable(window, False)
    assert all(tile.video_danmaku.surface_control.composition is None for tile in tiles)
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
