"""Check screenshot routing and real mpv PNG output without using a live account."""
from concurrent.futures import Future
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QImage, QKeyEvent, QKeySequence
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget

from ddm.app_shortcuts import AppShortcuts
from ddm.pip_window import PictureInPictureWindow
from ddm.player import TilePlayer
from ddm.settings_shortcuts import ShortcutSettingsPage
from ddm.shortcut_actions import configured_shortcuts
from ddm.tile_widgets import Tile


class TileScreenshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_menu_and_shortcut_capture_only_the_selected_tile(self):
        window = QWidget()
        self.addCleanup(window.deleteLater)
        first, second = Tile({'room_id': '1'}, window), Tile({'room_id': '2'}, window)
        cores = [Mock(), Mock()]
        notify = Mock()
        players = {tile: SimpleNamespace(player=core) for tile, core in zip((first, second), cores)}
        for tile in (first, second):
            tile.menu_control.bind_screenshot(players, notify)
        window._fullscreen_tile = None
        window.shortcuts = configured_shortcuts({})
        window.wall = SimpleNamespace(tiles=[first, second])
        window._tile_under_cursor = Mock(return_value=second)
        shortcuts = AppShortcuts(window)
        menu = first.build_menu()
        self.assertFalse(next(action for action in menu.actions() if action.data() == 'screenshot').isEnabled())
        for tile in players:
            tile.set_video_active(True)
        spy = QSignalSpy(first.menu_control.screenshot.finished)
        with TemporaryDirectory() as temporary, patch('ddm.tile_screenshot.screenshot_directory', return_value=Path(temporary)):
            result = Future()
            cores[0].command_async.return_value = result
            cores[1].command_async.return_value = Future()
            action = next(action for action in first.build_menu().actions() if action.data() == 'screenshot')
            self.assertTrue(action.isEnabled())
            action.trigger()
            command, filename, flags = cores[0].command_async.call_args.args
            self.assertEqual((command, flags), ('screenshot-to-file', 'video'))
            cores[1].command_async.assert_not_called()
            notify.assert_not_called()
            Path(filename).write_bytes(b'fixture')
            result.set_result(None)
            self.assertIn('截图已保存', spy.at(0)[0])
            notify.assert_called_once_with('截图已保存：', file_path=filename)
            failed = Future()
            cores[0].command_async.return_value = failed
            action.trigger()
            failed.set_exception(RuntimeError('fixture'))
            self.assertIn('截图失败', spy.at(1)[0])
            self.assertEqual(notify.call_args.kwargs, {'kind': 'warning'})
            self.assertTrue(shortcuts.handle_shortcut('Q'))
            self.assertEqual(cores[0].command_async.call_count, 2)
            cores[1].command_async.assert_called_once()
            self.assertNotEqual(cores[1].command_async.call_args.args[1], filename)
            second._replay_view = object()
            self.assertTrue(shortcuts.handle_shortcut('Q'))
            cores[1].command_async.assert_called_once()
            second._replay_view = None
            first.apply_video_danmaku_settings({'tile_context_menu': [{'id': 'screenshot', 'enabled': False}]})
            self.assertNotIn('screenshot', [action.data() for action in first.build_menu().actions()])

    def test_window_shortcut_respects_text_input(self):
        window = QWidget()
        self.addCleanup(window.deleteLater)
        editor = QLineEdit(window)
        window._fullscreen_tile = None
        window.shortcuts = configured_shortcuts({})
        window.wall = SimpleNamespace(tiles=[], pane_danmaku=SimpleNamespace(floating_windows=lambda: []))
        action = Mock()
        window._tile_under_cursor = lambda: SimpleNamespace(menu_control=SimpleNamespace(capture_screenshot=action))
        shortcuts = AppShortcuts(window)
        window._sync_input_shortcuts = shortcuts.sync_input_shortcuts
        window._handle_shortcut = shortcuts.handle_shortcut
        with patch.object(QApplication, 'focusWidget', return_value=None):
            shortcuts.refresh_shortcuts()
            binding = next(key for key in window._window_shortcuts if key.key().toString() == 'Q')
            self.assertTrue(binding.isEnabled())
            binding.activated.emit()
            self.assertTrue(shortcuts.handle_key_press('Q', Mock(isAutoRepeat=lambda: True)))
        action.assert_called_once_with()
        with patch.object(QApplication, 'focusWidget', return_value=editor):
            shortcuts.sync_input_shortcuts()
            self.assertFalse(binding.isEnabled())
            self.assertFalse(shortcuts.handle_shortcut('Q'))
        action.assert_called_once_with()

    def test_default_and_custom_shortcut_are_editable(self):
        page = ShortcutSettingsPage({})
        self.addCleanup(page.deleteLater)
        self.assertEqual(page.values()['screenshot'], 'Q')
        page._edits['screenshot'].setKeySequence(QKeySequence('Ctrl+Alt+S'))
        self.assertEqual(page.values()['screenshot'], 'Ctrl+Alt+S')
        page._row_toggles['screenshot'].setChecked(False)
        self.assertEqual(page.values()['screenshot'], '')

    def test_pip_q_captures_once_and_respects_text_input(self):
        window = QWidget()
        self.addCleanup(window.deleteLater)
        editor = QLineEdit(window)
        window.controller = SimpleNamespace(host=SimpleNamespace(shortcuts=configured_shortcuts({})))
        window.tools = window.audio_tools = window.audio_panel = None
        action = Mock()
        window._pointer_over = lambda: True
        window._tile_at = lambda _point: SimpleNamespace(menu_control=SimpleNamespace(capture_screenshot=action))
        for focused, repeat, handled in ((None, False, True), (None, True, True), (editor, False, False)):
            event = QKeyEvent(QEvent.KeyPress, Qt.Key_Q, Qt.NoModifier, 'q', repeat)
            with patch.object(QApplication, 'focusWidget', return_value=focused):
                self.assertEqual(PictureInPictureWindow._handle_shortcut(window, window, event), handled)
        action.assert_called_once_with()

    def test_legacy_default_is_migrated_once_and_custom_choices_are_retained(self):
        for old, expected in (('Ctrl+Shift+S', 'Q'), ('Ctrl+Alt+S', 'Ctrl+Alt+S'), ('', '')):
            with self.subTest(old=old):
                self.assertEqual(configured_shortcuts({'screenshot': old}, migrate_screenshot=True)['screenshot'], expected)
                self.assertEqual(configured_shortcuts({'screenshot': old})['screenshot'], old)

    @unittest.skipUnless(sys.platform == 'win32', 'Requires the Windows libmpv runtime')
    def test_native_video_frame_is_written_at_source_resolution(self):
        if self.app.platformName() != 'windows':
            self.skipTest('Requires native Windows Qt')
        tile = Tile({'room_id': '1'})
        tile.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
        tile.setAttribute(Qt.WA_ShowWithoutActivating)
        tile.setGeometry(-15000, -15000, 350, 275)
        tile.show()
        player = TilePlayer(tile.video, tile)
        player.set_muted(True)
        notify = Mock()
        tile.menu_control.bind_screenshot({tile: player}, notify)
        try:
            with TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = root / 'source.png'
                image = QImage(160, 90, QImage.Format_RGB32)
                image.fill(Qt.blue)
                self.assertTrue(image.save(str(source)))
                player.bind()
                player.play(str(source))
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline and not player._prop('vo-configured', False):
                    QTest.qWait(30)
                self.assertTrue(player._prop('vo-configured', False))
                tile.set_video_active(True)
                output = root / '图片'
                spy = QSignalSpy(tile.menu_control.screenshot.finished)
                with patch('ddm.tile_screenshot.screenshot_directory', return_value=output):
                    tile.menu_control.capture_screenshot()
                    self.assertTrue(spy.count() or spy.wait(5000), 'mpv did not report completion')
                self.assertIn('截图已保存', spy.at(0)[0])
                path = next(output.glob('*.png'))
                self.app.processEvents()
                notify.assert_called_once_with('截图已保存：', file_path=str(path))
                captured = QImage(str(path))
                self.assertEqual(captured.size(), image.size())
                self.assertGreater(captured.pixelColor(80, 45).blue(), 200)
        finally:
            player.release()
            tile.close()
            tile.deleteLater()


if __name__ == '__main__':
    unittest.main()
