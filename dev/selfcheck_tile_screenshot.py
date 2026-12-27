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
from ddm.app_notices import AppNotices
from ddm.notification_center import NotificationButton, NoticeRow
from ddm.pip_window import PictureInPictureWindow
from ddm.player import TilePlayer
from ddm.data_settings import DataSettingsPage
from ddm.settings_shortcuts import ShortcutSettingsPage
from ddm.shortcut_actions import configured_shortcuts
from ddm.tile_widgets import Tile


class TileScreenshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_for_capture(self, spy, count=1):
        # Let the Python PNG worker run while the GUI delivers its queued signal.
        deadline = time.monotonic() + 5
        while spy.count() < count and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.01)
        self.app.processEvents()
        self.assertEqual(spy.count(), count)

    def test_menu_and_shortcut_capture_only_the_selected_tile(self):
        window = QWidget()
        self.addCleanup(window.deleteLater)
        first, second = Tile({'room_id': '1'}, window), Tile({'room_id': '2'}, window)
        cores = [Mock(), Mock()]
        notices = Mock()
        players = {tile: SimpleNamespace(player=core) for tile, core in zip((first, second), cores)}
        for tile in (first, second):
            tile.menu_control.bind_screenshot(players, {}, notices)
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
            notices.screenshot_saved.assert_not_called()
            Path(filename).write_bytes(b'fixture')
            result.set_result(None)
            self.assertEqual(spy.at(0)[1], filename)
            notices.screenshot_saved.assert_called_once_with(first.room, filename, copied=None)
            failed = Future()
            cores[0].command_async.return_value = failed
            action.trigger()
            failed.set_exception(RuntimeError('fixture'))
            self.assertIn('截图失败', spy.at(1)[0])
            self.assertEqual(notices.show_notice.call_args.kwargs, {'kind': 'warning'})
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

    def test_general_snapshot_switches_autosave_and_reset(self):
        from ddm.dialogs import SettingsDialog
        dialog = SettingsDialog({}, {}, preview=True)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.auto_save.stop)
        requested = QSignalSpy(dialog.auto_save.requested)
        dialog.auto_save.start()
        page = dialog.general_page
        copy, save = (page._checks[key] for key in ('screenshot_clipboard', 'screenshot_save_file'))
        card = page.sections.section('snapshot')
        self.assertTrue(card.isAncestorOf(copy) and card.isAncestorOf(save))
        self.assertFalse(copy.isChecked())
        self.assertTrue(save.isChecked() and not save.isEnabled())
        copy.click()
        self.assertTrue(save.isEnabled() and save.isChecked())
        save.click()
        dialog.auto_save.flush()
        self.assertEqual(requested.at(0)[0]['settings'],
                         {'screenshot_clipboard': True, 'screenshot_save_file': False})
        dialog.auto_save.acknowledge()
        copy.click()
        self.assertTrue(save.isChecked() and not save.isEnabled())
        dialog.auto_save.flush()
        self.assertEqual(requested.at(1)[0]['settings'],
                         {'screenshot_clipboard': False, 'screenshot_save_file': True})
        copy.click()
        save.click()
        page.reset('general')
        self.assertFalse(copy.isChecked())
        self.assertTrue(save.isChecked())

    def test_clipboard_only_uses_pixels_and_creates_no_directory(self):
        tile = Tile({'room_id': '1'})
        self.addCleanup(tile.deleteLater)
        tile.set_video_active(True)
        player, notices = Mock(), Mock()
        settings = {'screenshot_clipboard': True, 'screenshot_save_file': False}
        tile.menu_control.bind_screenshot({tile: player}, settings, notices)
        frame = Future()
        player.request_video_frame.return_value = frame
        with patch('ddm.tile_screenshot.screenshot_directory') as directory, \
                patch.object(QApplication, 'clipboard') as clipboard:
            clipboard.return_value.ownsClipboard.return_value = True
            tile.menu_control.capture_screenshot()
            settings['screenshot_save_file'] = True
            frame.set_result(dict(format='bgr0', w=1, h=1, stride=8, data=bytes([3, 2, 1, 0, 0, 0, 0, 0])))
            directory.assert_not_called()
            player.player.command_async.assert_not_called()
            image = clipboard.return_value.setImage.call_args.args[0]
            self.assertEqual(image.pixelColor(0, 0).getRgb(), (1, 2, 3, 255))
            notices.screenshot_saved.assert_called_once_with(tile.room, '', copied=True)
            settings['screenshot_save_file'] = False
            clipboard.return_value.setImage.side_effect = RuntimeError('busy')
            tile.menu_control.capture_screenshot()
            self.assertIn('剪贴板失败', notices.show_notice.call_args.args[0])
            directory.assert_not_called()
            player.request_video_frame.return_value = None
            tile.menu_control.capture_screenshot()
            self.assertIn('截图失败', notices.show_notice.call_args.args[0])
            self.assertEqual(clipboard.return_value.setImage.call_count, 2)

    def test_directory_picker_and_restore_notify_settings_autosave(self):
        from ddm.dialogs import SettingsDialog
        dialog = SettingsDialog({'screenshot_dir': 'D:/Existing'}, {}, preview=True)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.auto_save.stop)
        requested = QSignalSpy(dialog.auto_save.requested)
        dialog.auto_save.start()
        page = dialog.data_page
        self.assertIsInstance(page, DataSettingsPage)
        self.assertNotIn('screenshot_dir', dialog.general_page.values())
        self.assertEqual(page.values()['screenshot_dir'], 'D:/Existing')
        changed = QSignalSpy(page.changed)
        with patch('ddm.data_settings.QFileDialog.getExistingDirectory', return_value='D:/New') as chooser:
            page.browse_screenshot_button.click()
            chooser.assert_called_once_with(page, '选择截图保存目录', str(Path('D:/Existing')))
        self.assertEqual(page.values()['screenshot_dir'], 'D:/New')
        self.assertEqual(changed.count(), 1)
        self.assertTrue(dialog.auto_save.timer.isActive())
        dialog.auto_save.flush()
        self.assertEqual(requested.at(0)[0]['settings'], {'screenshot_dir': 'D:/New'})
        dialog.auto_save.acknowledge()
        page.restore_screenshot_button.click()
        self.assertEqual(page.values()['screenshot_dir'], '')
        self.assertTrue(page.screenshot_directory.placeholderText())
        self.assertEqual(changed.count(), 2)
        dialog.auto_save.flush()
        self.assertEqual(requested.at(1)[0]['settings'], {'screenshot_dir': ''})

    def test_open_snapshot_directory_uses_capture_path_for_default_and_custom(self):
        from ddm.tile_screenshot import screenshot_directory
        with TemporaryDirectory() as temporary:
            for configured in ('', str(Path(temporary) / '快照')):
                with self.subTest(configured=configured), \
                        patch('ddm.tile_screenshot.QStandardPaths.writableLocation', return_value=temporary), \
                        patch('ddm.data_settings.QDesktopServices.openUrl') as open_url:
                    page = DataSettingsPage({'screenshot_dir': configured})
                    try:
                        page.open_screenshot_button.click()
                        expected = screenshot_directory(configured)
                        self.assertTrue(expected.is_dir())
                        self.assertEqual(Path(open_url.call_args.args[0].toLocalFile()), expected)
                    finally:
                        page.deleteLater()

    def test_rapid_results_share_a_notice_and_keep_the_latest_file_action(self):
        host = QWidget()
        host.setAttribute(Qt.WA_ShowWithoutActivating)
        host.setGeometry(-15000, -15000, 480, 360)
        host.settings = {}
        host._closing = False
        host.sidebar = SimpleNamespace(_items=[], notification_button=NotificationButton(host))
        notices = AppNotices(host)
        host.show()
        center = host.sidebar.notification_button.center
        room = {'room_id': '1', 'uname': '示例主播'}
        try:
            with patch('ddm.app_notices.monotonic', side_effect=(10, 11, 12, 13, 15)):
                notices.screenshot_saved(room, 'D:/Pictures/first.png')
                banner = host._result_notice
                notices.screenshot_saved(room, 'D:/Pictures/second.png')
                self.assertIs(host._result_notice, banner)
                self.assertEqual(banner.category.text(), '示例主播')
                self.assertEqual(banner.title.text(), '已成功截图 2 张')
                self.assertIn('1', banner._avatars)
                self.assertEqual(banner.toolTip(), '')
                self.assertEqual(banner.action.text(), '打开文件位置')
                entry = center.entries[0]
                self.assertEqual(len(center.entries), 1)
                history = NoticeRow(entry, host)
                self.assertEqual(history.category.text(), '示例主播')
                self.assertEqual(history.message.text(), '已成功截图 2 张')
                self.assertEqual(history.message.toolTip(), '')
                with patch('ddm.notification_center.reveal_file') as reveal:
                    entry.callback()
                    reveal.assert_called_once_with('D:/Pictures/second.png')
                notices.screenshot_saved({'room_id': '2', 'uid': '200'}, 'D:/Pictures/third.png')
                notices.screenshot_saved(room, 'D:/Other/fourth.png')
                notices.screenshot_saved(room, 'D:/Pictures/fifth.png')
                self.assertEqual([item.message for item in center.entries],
                                 ['已成功截图 2 张', '已成功截图 1 张', '已成功截图 1 张', '已成功截图 1 张'])
            notices.screenshot_saved(room, '', copied=True)
            self.assertIn('已复制到剪贴板', center.entries[-1].message)
            self.assertFalse(center.entries[-1].file_path)
            self.assertIsNone(center.entries[-1].callback)
            self.assertTrue(host._result_notice.action.isHidden())
        finally:
            host.close()
            host.deleteLater()

    def test_clipboard_and_file_errors_are_independent(self):
        tile = Tile({'room_id': '1'})
        self.addCleanup(tile.deleteLater)
        tile.set_video_active(True)
        player, notices = Mock(), Mock()
        settings = {'screenshot_clipboard': True}
        tile.menu_control.bind_screenshot({tile: player}, settings, notices)
        frame = Future()
        frame.set_result(dict(format='bgr0', w=1, h=1, stride=4, data=bytes(4)))
        player.request_video_frame.return_value = frame
        with TemporaryDirectory() as directory, patch.object(QApplication, 'clipboard') as clipboard:
            settings['screenshot_dir'] = directory
            clipboard.return_value.setImage.side_effect = RuntimeError('busy')
            spy = QSignalSpy(tile.menu_control.screenshot.finished)
            tile.menu_control.capture_screenshot()
            self.wait_for_capture(spy)
            path = next(Path(directory).glob('*.png'))
            notices.screenshot_saved.assert_called_once_with(tile.room, str(path), copied=False)
            clipboard.return_value.setImage.side_effect = None
            clipboard.return_value.ownsClipboard.return_value = True
            settings['screenshot_dir'] = str(path)
            tile.menu_control.capture_screenshot()
            self.wait_for_capture(spy, 2)
            self.assertIn('已复制到剪贴板，但文件保存失败', notices.show_notice.call_args.args[0])

    def test_worker_frame_pastes_into_offscreen_clipboard(self):
        if self.app.platformName() != 'offscreen':
            self.skipTest('Never write to the user clipboard')
        from threading import Thread
        tile = Tile({'room_id': '1'})
        self.addCleanup(tile.deleteLater)
        tile.set_video_active(True)
        player, notices = Mock(), Mock()
        settings = {'screenshot_clipboard': True, 'screenshot_save_file': False}
        tile.menu_control.bind_screenshot({tile: player}, settings, notices)
        future = Future()
        player.request_video_frame.return_value = future
        clipboard = self.app.clipboard()
        self.addCleanup(clipboard.clear)
        spy = QSignalSpy(tile.menu_control.screenshot.finished)
        tile.menu_control.capture_screenshot()
        worker = Thread(target=future.set_result, args=(dict(format='bgr0', w=1, h=1,
                        stride=4, data=bytes([8, 7, 6, 0])),))
        worker.start()
        worker.join()
        self.wait_for_capture(spy)
        self.assertTrue(clipboard.mimeData().hasImage())
        self.assertEqual(clipboard.image().pixelColor(0, 0).getRgb(), (6, 7, 8, 255))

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
        notices = Mock()
        settings = {}
        tile.menu_control.bind_screenshot({tile: player}, settings, notices)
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
                settings['screenshot_dir'] = str(output)
                spy = QSignalSpy(tile.menu_control.screenshot.finished)
                tile.menu_control.capture_screenshot()
                self.wait_for_capture(spy)
                path = next(output.glob('*.png'))
                self.assertEqual(spy.at(0)[1], str(path))
                self.app.processEvents()
                notices.screenshot_saved.assert_called_once_with(tile.room, str(path), copied=None)
                captured = QImage(str(path))
                self.assertEqual(captured.size(), image.size())
                self.assertGreater(captured.pixelColor(80, 45).blue(), 200)
                settings['screenshot_clipboard'] = True
                with patch.object(QApplication, 'clipboard') as clipboard:
                    clipboard.return_value.ownsClipboard.return_value = True
                    for keep in (False, True):
                        settings['screenshot_save_file'] = keep
                        spy = QSignalSpy(tile.menu_control.screenshot.finished)
                        tile.menu_control.capture_screenshot()
                        self.wait_for_capture(spy)
                        self.assertEqual(spy.at(0)[0], '')
                        copied = clipboard.return_value.setImage.call_args.args[0]
                        self.assertEqual(copied.size(), image.size())
                        self.assertGreater(copied.pixelColor(80, 45).blue(), 200)
                        self.assertEqual(len(list(output.glob('*.png'))), 1 + keep)
                        if keep:
                            saved = QImage(spy.at(0)[1]).convertToFormat(copied.format())
                            self.assertEqual(saved, copied)
                        else:
                            self.assertEqual(spy.at(0)[1], '')
                    self.assertEqual(clipboard.return_value.setImage.call_count, 2)
        finally:
            player.release()
            tile.close()
            tile.deleteLater()


if __name__ == '__main__':
    unittest.main()
