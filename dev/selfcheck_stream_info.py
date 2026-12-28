"""Offline stream properties, menu dispatch, per-tile refresh and dialog cleanup."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from contextlib import ExitStack
from unittest.mock import Mock, patch

os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from ddm import theme
from ddm.app import MainWindow
from ddm.player import TilePlayer
from ddm.stream_info import StreamInfoDialog, format_stream_info
from ddm.widgets import Tile

APP = QApplication.instance() or QApplication([])
theme.danmaku_font_family()
APP.setStyleSheet(theme.qss())


class StreamInfoTests(unittest.TestCase):
    def player(self):
        widget = QWidget()
        player = TilePlayer(widget)
        self.addCleanup(widget.close)
        self.addCleanup(player.release)
        player.player = Mock()
        player._media = 'fixture'
        player.url = 'https://user:private@cdn.example.test/live.flv?token=secret'
        player.state = 'playing'
        return player

    def test_properties_units_and_source_host(self):
        player = self.player()
        props = {'video-params': {'w': 1920, 'h': 1080}, 'container-fps': 59.94,
                 'video-format': 'hevc', 'hwdec-current': 'd3d11va', 'file-format': 'flv',
                 'audio-params': {'samplerate': 44100, 'channels': 'stereo'},
                 'audio-codec-name': 'aac', 'audio-bitrate': 320000, 'video-bitrate': 2_000_000,
                 'metadata': {'ENCODER': 'obs-output'}, 'demuxer-cache-duration': 3.631,
                 'demuxer-cache-state': {'fw-bytes': 1048576}, 'demuxer-via-network': True,
                 'cache-speed': 256250, 'estimated-vf-fps': 59.91,
                 'decoder-frame-drop-count': 0, 'frame-drop-count': 2}
        player._prop = lambda key, default=None: props.get(key, default)
        info = player.stream_info()
        shown = format_stream_info(info)
        self.assertEqual(info['host'], 'cdn.example.test')
        self.assertNotIn('private', repr(info))
        self.assertNotIn('secret', repr(info))
        self.assertEqual(shown['download'], '2.05 Mbps')
        self.assertEqual(shown['video_bitrate'], '2 Mbps')
        self.assertIn('1920×1080', shown['video'])
        self.assertIn('59.94 FPS', shown['video'])
        self.assertIn('d3d11va', shown['video'])
        self.assertEqual(shown['audio'], 'aac · 44.1 kHz · 立体声 · 320 kbps')
        self.assertEqual(shown['buffer'], '3.63 秒 · 1 MiB')
        self.assertEqual(shown['encoder'], 'obs-output')
        self.assertIn('丢帧 0 / 2', shown['decode'])
        player.player.command.assert_not_called()

    def test_relay_speed_is_upstream_bits_and_marked_estimated(self):
        player = self.player()
        player._prop = lambda key, default=None: default
        player._hls_proxy = Mock()
        player._hls_proxy.network_speed.return_value = (2_500_000, 4)
        self.assertEqual(format_stream_info(player.stream_info())['download'], '2.5 Mbps（分片估算）')
        player._hls_proxy.network_speed.return_value = (0, 0)
        self.assertEqual(format_stream_info(player.stream_info())['download'], '未知')

    def test_absent_stopped_and_reconnecting_do_not_show_old_properties(self):
        player = self.player()
        player._prop = Mock(return_value=None)
        self.assertEqual(format_stream_info(player.stream_info())['video'], '未知')
        for state in ('connecting', 'error'):
            player.state = state
            player._prop.reset_mock()
            self.assertNotIn('video', player.stream_info())
            player._prop.assert_not_called()
        player._media = None
        self.assertEqual(player.stream_info(), {'state': 'idle'})
        player._released = True
        self.assertEqual(player.stream_info(), {'state': 'idle'})

    def test_local_media_has_no_network_download_rate(self):
        player = self.player()
        player.url = 'F:/fixtures/local.mp4'
        player._prop = lambda key, default=None: default
        info = player.stream_info()
        self.assertEqual(info['host'], '本地文件')
        self.assertEqual(format_stream_info(info)['download'], '未知')
        player.paused = True
        self.assertEqual(format_stream_info(player.stream_info())['state'], '已暂停')

    def test_menu_action_dispatches_after_menu_callback(self):
        tile = Tile({'room_id': '101', 'uname': 'Fixture'})
        self.addCleanup(tile.close)
        received = []
        tile.streamInfoRequested.connect(lambda: received.append(True))
        menu = tile.build_menu()
        action = next(action for action in menu.actions() if action.text() == '直播流信息…')
        action.trigger()
        self.assertEqual(received, [])
        APP.processEvents()
        self.assertEqual(received, [True])
        empty = Tile({})
        self.addCleanup(empty.close)
        self.assertFalse(next(action for action in empty.build_menu().actions()
                              if action.text() == '直播流信息…').isEnabled())

    def test_dialog_timer_updates_plain_text_and_stops_when_hidden(self):
        source = {'state': 'playing', 'host': '<b>plain.test</b>', 'room': 'Fixture'}
        dialog = StreamInfoDialog(lambda: dict(source))
        self.addCleanup(dialog.close)
        dialog.show()
        self.assertTrue(dialog.timer.isActive())
        close = dialog.window_header.close_button
        self.assertEqual(dialog.width() - close.mapTo(dialog, QPoint()).x() - close.width(), 24)
        self.assertTrue(dialog.windowFlags() & Qt.FramelessWindowHint)
        self.assertEqual(dialog.window_header.breadcrumb.text(), '直播流信息')
        self.assertEqual(dialog.values['state'].text(), '播放中')
        self.assertTrue(dialog.values['host'].textInteractionFlags() & Qt.TextSelectableByMouse)
        self.assertEqual(dialog.values['host'].textFormat(), Qt.PlainText)
        self.assertEqual(dialog.values['host'].text(), '<b>plain.test</b>')
        source['host'] = 'changed.test'
        QTest.qWait(1200)
        self.assertEqual(dialog.values['host'].text(), 'changed.test')
        dialog.hide()
        self.assertFalse(dialog.timer.isActive())

    def test_dialog_aligns_to_tile_top_left_and_stays_in_work_area(self):
        tile = QWidget()
        self.addCleanup(tile.close)
        area = tile.screen().availableGeometry()
        tile.setGeometry(area.adjusted(20, 8, -8, -20))
        dialog = StreamInfoDialog(lambda: {'state': 'playing'})
        self.addCleanup(dialog.close)
        dialog.position_for_tile(tile)
        self.assertEqual(dialog.geometry().topLeft(),
                         tile.mapToGlobal(tile.rect().topLeft()) + QPoint(10, 10))

        tile.move(area.left() - 30, area.bottom() - 30)
        dialog.position_for_tile(tile)
        self.assertTrue(area.contains(dialog.geometry()))
        self.assertEqual(dialog.geometry().bottomLeft(), area.bottomLeft())

    def test_main_window_menu_is_wired_to_its_own_player(self):
        with ExitStack() as stack:
            for method in ('start_tile', 'refresh_status', 'refresh_stats', 'refresh_account',
                           'sync_danmaku', 'load_avatars_for', 'load_room_avatars',
                           'load_cached_covers', 'load_cached_avatars', '_start_avatar_loader'):
                stack.enter_context(patch.object(MainWindow, method))
            stack.enter_context(patch('ddm.images.load_room_avatar', return_value=None))
            stack.enter_context(patch('ddm.images.load_cached_avatar', return_value=None))
            rooms = [{'room_id': '314', 'uname': 'Wired fixture', 'live': False}]
            window = MainWindow(rooms, rooms, layout_id='2x2', state={
                'plugins_enabled': [], 'settings': {'settings_glass_enabled': True, 'settings_glass_opacity': 45,
                                                    'settings_playback_control_color': '#FFFFFF'}})
            try:
                self.assertNotIn('settings_playback_control_color', window.settings)
                tile = window.wall.tiles[0]
                player = Mock()
                player.stream_info.return_value = {'host': 'wired.test', 'state': 'playing'}
                window.players[tile] = player
                menu = tile.build_menu()
                next(action for action in menu.actions() if action.text() == '直播流信息…').trigger()
                APP.processEvents()
                dialog = window._stream_info_dialogs[tile]
                self.assertEqual(dialog.values['host'].text(), 'wired.test')
                self.assertTrue(dialog.property('settings_glass_enabled'))
                self.assertEqual(dialog.property('settings_glass_opacity'), 45)
                self.assertEqual(tile.controls.property('playbackGlassOpacity'), 45)
                window._remote_settings_saved({'settings': {'settings_glass_opacity': 62}})
                self.assertEqual(dialog.property('settings_glass_opacity'), 62)
                self.assertEqual(tile.controls.property('playbackGlassOpacity'), 62)
            finally:
                window.close()
            self.assertFalse(window._stream_info_dialogs)

    def test_reopen_is_singleton_and_refresh_follows_current_tile_player(self):
        window = QWidget()
        self.addCleanup(window.close)
        first = Tile({'room_id': '101', 'uname': 'First'})
        second = Tile({'room_id': '202', 'uname': 'Second'})
        self.addCleanup(first.close)
        self.addCleanup(second.close)
        area = first.screen().availableGeometry()
        first.setGeometry(area.adjusted(20, 1, -1, -20))
        second.setGeometry(area.adjusted(30, 5, -7, -30))
        window._closing = False
        window.wall = SimpleNamespace(tiles=[first, second])
        window._stream_info_dialogs = {}
        window.players = {first: Mock(), second: Mock()}
        window.players[first].stream_info.return_value = {'host': 'first.test'}
        window.players[second].stream_info.return_value = {'host': 'second.test'}
        from ddm.codec_control import CodecControl
        window.codec_control = CodecControl(window)
        window._stream_info_snapshot = lambda tile: MainWindow._stream_info_snapshot(window, tile)
        MainWindow._open_tile_stream_info(window, first)
        MainWindow._open_tile_stream_info(window, second)
        dialog = window._stream_info_dialogs[first]
        self.addCleanup(dialog.close)
        other_dialog = window._stream_info_dialogs[second]
        self.addCleanup(other_dialog.close)
        for host_tile, info_dialog in ((first, dialog), (second, other_dialog)):
            self.assertEqual(info_dialog.geometry().topLeft(),
                             host_tile.mapToGlobal(host_tile.rect().topLeft()) + QPoint(10, 10))
        dialog.move(QPoint(60, 55))
        position = dialog.pos()
        MainWindow._open_tile_stream_info(window, first)
        self.assertEqual(dialog.pos(), position)
        dialog.hide()
        first.move(area.topLeft() + QPoint(15, 9))
        MainWindow._open_tile_stream_info(window, first)
        self.assertEqual(len(window._stream_info_dialogs), 2)
        self.assertIs(window._stream_info_dialogs[first], dialog)
        self.assertEqual(dialog.geometry().topLeft(),
                         first.mapToGlobal(first.rect().topLeft()) + QPoint(10, 10))
        first.room = {'room_id': '303', 'uname': 'Replacement'}
        replacement = Mock()
        replacement.stream_info.return_value = {'host': 'replacement.test'}
        window.players[first] = replacement
        dialog.refresh()
        self.assertIn('Replacement', dialog.room.text())
        self.assertEqual(dialog.values['host'].text(), 'replacement.test')
        del window.players[first]
        dialog.refresh()
        self.assertEqual(dialog.values['host'].text(), '未知')
        first.room = {}
        dialog.refresh()
        self.assertNotIn(first, window._stream_info_dialogs)
        self.assertFalse(dialog.timer.isActive())
        window.wall.tiles.remove(second)
        window._stream_info_dialogs[second].refresh()
        self.assertFalse(window._stream_info_dialogs)

    def test_stream_dialog_follows_independent_fullscreen_owner_and_survives_exit(self):
        with ExitStack() as stack:
            for method in ('start_tile', 'refresh_status', 'refresh_stats', 'refresh_account',
                           'sync_danmaku', 'load_avatars_for', 'load_room_avatars',
                           'load_cached_covers', 'load_cached_avatars', '_start_avatar_loader',
                           '_check_startup_update', '_check_startup_plugins'):
                stack.enter_context(patch.object(MainWindow, method))
            rooms = [{'room_id': '315', 'uname': 'Owner fixture', 'live': False}]
            window = MainWindow(rooms, rooms, layout_id='2x2', state={
                'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
            window.setAttribute(Qt.WA_ShowWithoutActivating)
            window.setGeometry(-12000, -12000, 1000, 700)
            window.show()
            APP.processEvents()
            try:
                tile = window.wall.tiles[0]
                area = QRect(-12000, -12000, 1200, 800)
                # Keep the dialog on the same off-desktop test area as the fullscreen tile.
                screen = SimpleNamespace(availableGeometry=lambda: area)
                stack.enter_context(patch.object(QApplication, 'screenAt', return_value=screen))
                for _ in range(3):
                    window._fullscreen_presentation.enter(tile, area)
                    window._open_tile_stream_info(tile)
                    dialog = window._stream_info_dialogs[tile]
                    APP.processEvents()
                    self.assertTrue(dialog.isVisible())
                    self.assertIs(dialog.windowHandle().transientParent(), tile.windowHandle())
                    self.assertEqual(dialog.geometry().topLeft(),
                                     tile.mapToGlobal(tile.rect().topLeft()) + QPoint(10, 10))
                    dialog.hide()
                    window._open_tile_stream_info(tile)
                    self.assertIs(window._stream_info_dialogs[tile], dialog)
                    self.assertTrue(dialog.isVisible())
                    window._fullscreen_presentation.leave()
                    APP.processEvents()
                    self.assertTrue(dialog.isVisible())
                    self.assertTrue(dialog.timer.isActive())
                    self.assertIs(dialog.windowHandle().transientParent(), window.windowHandle())
            finally:
                window._fullscreen_presentation.leave()
                window.close()


if __name__ == '__main__':
    unittest.main()
