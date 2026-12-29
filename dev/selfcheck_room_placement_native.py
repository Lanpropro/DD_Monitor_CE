"""Local libmpv swap regression: preserve cores, video HWNDs, progress and position audio."""
from concurrent.futures import Future
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DDM_NO_SAVE'] = '1'
from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from ddm import config
from ddm.app import MainWindow
from ddm.player import TilePlayer
from ddm.plugins import PluginManager
from dev.checks.bootstrap import require_local_network
from selfcheck_mpv import mta_lifetime, pump, ready


def drop_link(app, tile, room_id):
    mime = QMimeData()
    mime.setUrls([QUrl(f'https://live.bilibili.com/{room_id}')])
    point = tile.video.rect().center()
    for event_type in (QDragEnterEvent, QDragMoveEvent, QDropEvent):
        event = event_type(point, Qt.CopyAction | Qt.LinkAction, mime, Qt.LeftButton, Qt.NoModifier)
        app.sendEvent(tile.video.windowHandle(), event)
        assert event.isAccepted() and event.dropAction() == Qt.CopyAction
    pump(app, .15)


def main():
    denied = []
    sys.addaudithook(lambda event, args: require_local_network(event, args, denied))
    with mta_lifetime(), tempfile.TemporaryDirectory(prefix='ddm-placement-') as directory:
        media = Path(directory)/'fixture.mp4'
        subprocess.run([shutil.which('ffmpeg') or 'ffmpeg', '-hide_banner', '-loglevel', 'error',
            '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30', '-t', '15',
            '-c:v', 'libx264', '-preset', 'ultrafast', str(media)], check=True, timeout=30)
        app = QApplication([])
        app.setQuitOnLastWindowClosed(False)
        with ExitStack() as stack:
            for method in ('start_tile', 'refresh_status', 'refresh_stats', 'refresh_account',
                           'sync_danmaku', 'load_avatars_for', 'load_room_avatars',
                           'load_cached_covers', 'load_cached_avatars', '_check_startup_update'):
                stack.enter_context(patch.object(MainWindow, method))
            stack.enter_context(patch.object(PluginManager, 'load'))
            rooms = [dict(room_id=str(1001+i), uname=f'Local {i}', live=True,
                          muted=True, volume=20+i*50) for i in range(2)]
            window = MainWindow(rooms, [dict(room) for room in rooms], layout_id='2x2',
                state={'plugins_enabled': [], 'settings': {'auto_quality': False,
                    'close_behavior': 'exit', 'auto_update': False, 'preview_on_hover': False,
                    'recording_enabled': False, 'recording_replay_enabled': False}})
            window.setAttribute(Qt.WA_ShowWithoutActivating)
            window.setGeometry(-15000, 0, 1000, 700)
            window.show()
            players = []
            try:
                first, second, empty = window.wall.tiles[:3]
                for tile in (first, second):
                    player = TilePlayer(tile.video, window, silent=True)
                    player.freeze_watch = False
                    player.set_muted(True)
                    player.play(str(media))
                    tile.set_video_active(True)
                    window.players[tile] = player
                    players.append(player)
                    ready(app, player)
                pump(app, .05)
                window.start_tile.reset_mock()
                cores = [player.player for player in players]
                generations = [player.state_generation for player in players]
                handles = {tile: int(tile.video.winId()) for tile in window.wall.tiles}
                audio = [(tile.volume, tile.muted, tile.audio_channel) for tile in window.wall.tiles]
                first.danmaku_button.setChecked(True)
                second.danmaku_button.setChecked(False)
                assert first.video_danmaku.enabled and not second.video_danmaku.enabled
                first._set_video_danmaku_independent(True)
                first._change_video_danmaku_settings({'video_danmaku_size': 44})
                positions = [player._prop('time-pos') for player in players]
                owners = dict(window.players)
                assert first.room.get('room_id') == '1001'
                # Exercise both drag directions, including a second swap before reveal.
                window.wall.set_layout('main3')
                pump(app, .12)
                assert first.width() > second.width()
                from ddm.wall_swap_frame import SwapFrame
                for small, large in ((second, first), (first, second)):
                    destinations = {small: large.video.geometry().translated(large.pos()),
                                    large: small.video.geometry().translated(small.pos())}
                    original = window.wall.relayout
                    def check_cover(**kwargs):
                        covers = [w for w in window.wall.findChildren(SwapFrame) if w.isVisible()]
                        assert len(covers) == 2
                        assert {w.tile: w.geometry() for w in covers} == destinations
                        assert all(w.testAttribute(Qt.WA_TransparentForMouseEvents) for w in covers)
                        assert all(not w.frame.isNull() and w._alpha_uploaded for w in covers)
                        return original(**kwargs)
                    with patch.object(window.wall, 'relayout', side_effect=check_cover):
                        assert window._hot_swap(second, first)
                    assert window.wall.tiles[0] is small
                pump(app, .4)
                assert not window.wall.findChildren(SwapFrame)
                assert window.players == owners
                # A stalled or cancelled readback must not block the swap.
                pending, cancelled, failed = Future(), Future(), Future()
                cancelled.cancel()
                failed.set_exception(RuntimeError('No frame'))
                with patch.object(players[0], 'request_video_frame', side_effect=[pending, SystemError()]), \
                        patch.object(players[1], 'request_video_frame', side_effect=[cancelled, failed]):
                    assert window._hot_swap(second, first)
                    assert window.wall.tiles[0] is second and not window.wall.findChildren(SwapFrame)
                    assert window._hot_swap(first, second)
                    assert window.wall.tiles[0] is first and not window.wall.findChildren(SwapFrame)
                window.wall.set_layout('2x2')
                pump(app, .1)
                assert window.wall.presentation_control.request_swap_frames(first, second, owners) is None
                with patch.object(window.recorder, 'stop', wraps=window.recorder.stop) as stop_recording:
                    window._on_tile_swapped('1001', second)
                    assert window.wall.tiles[0] is second and window.wall.tiles[1] is first
                    assert second.video_danmaku.enabled and not first.video_danmaku.enabled
                    assert second.video_danmaku.settings['video_danmaku_size'] == 44
                    window._on_room_dropped(empty, '1001')
                    assert window.wall.tiles[2] is first and window.wall.tiles[1] is empty
                    stop_recording.assert_not_called()
                pump(app, .25)
                assert window.players == owners
                assert [player.player for player in players] == cores
                assert [player.state_generation for player in players] == generations
                assert all(not player._released and player._prop('vo-configured') for player in players)
                assert all(player._prop('time-pos') > before for player, before in zip(players, positions))
                assert {tile: int(tile.video.winId()) for tile in window.wall.tiles} == handles
                assert [(tile.volume, tile.muted, tile.audio_channel) for tile in window.wall.tiles] == audio
                window.settings['audio_follows_room'] = True
                window.settings['danmaku_follows_room'] = True
                window._on_tile_swapped('1001', second)
                assert window.wall.tiles[0] is first and window.wall.tiles[2] is second
                assert second.video_danmaku.enabled and not first.video_danmaku.enabled
                assert second.video_danmaku.settings['video_danmaku_size'] == 44
                assert [(tile.volume, tile.muted, tile.audio_channel) for tile in window.wall.tiles] == [
                    audio[2], audio[1], audio[0], *audio[3:]]
                assert window.players == owners
                assert [player.state_generation for player in players] == generations
                window.settings['hover_wheel_volume'] = True
                volume = first.volume
                QTest.wheelEvent(first.video.windowHandle(), first.video.rect().center(), QPoint(0, 120))
                assert first.volume == min(volume + 3, 100) and second.volume == audio[0][0]
                # Native browser-style drops on a playing video use the same hot swap.
                drop_link(app, second, '1001')
                assert window.wall.tiles[2] is first and window.wall.tiles[0] is second
                assert window.players == owners and [player.player for player in players] == cores
                window.start_tile.assert_not_called()

                from selfcheck_room_add_entry import Resolver
                with patch('ddm.bili.InfoResolver', Resolver):
                    drop_link(app, first, '4321')
                    drop_link(app, first, '8765')
                    Resolver.created[-2].complete()
                    assert window.players[first] is players[0]
                    window.start_tile.assert_not_called()
                    Resolver.created[-1].complete()
                    assert window._tile_of('8765') is first and window.wall.tiles[2] is first
                    window.start_tile.assert_called_once_with(first)
                    assert window.players[second] is players[1] and players[1].player is cores[1]
                    assert '8765' not in window.current_state()['rooms']
                    # Wait for the old video output to give up this exact native window.
                    assert players[0]._released and players[0].player is None
                    for _ in range(100):
                        if first._retiring_output is None:
                            break
                        pump(app, .05)
                    assert first._retiring_output is None
                    replacement = TilePlayer(first.video, window, silent=True)
                    players.append(replacement)
                    window.players[first] = replacement
                    replacement.play(str(media))
                    ready(app, replacement)
                    assert int(first.video.winId()) == handles[first]
                    assert players[1].player is cores[1] and players[1]._prop('vo-configured')
                    window._stop_tile(first)

                # Restoring a wall-only platform room must not require a follow.
                first.set_room(dict(room_id='fixture:42', platform='fixture', playback_mode='browser',
                                    uname='测试', title='测试标题', live=False))
                sidebar, wall = config.build_rooms(window.current_state())
                assert all(room['room_id'] != 'fixture:42' for room in sidebar)
                assert wall[2]['room_id'] == 'fixture:42' and wall[2]['playback_mode'] == 'browser'
                assert wall[2]['uname'] == '测试'
                assert not denied
            finally:
                window.close()
                app.processEvents()
                assert all(player._released for player in players)
        app.shutdown()
    print('PASS: native libmpv swaps preserve playback with both audio and danmaku modes; hover wheel and shutdown')


if __name__ == '__main__':
    main()
