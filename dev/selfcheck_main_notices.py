"""Offline checks for per-tile D shortcut, compact notices and startup live baseline."""
from contextlib import ExitStack
import faulthandler
import os
import json
from pathlib import Path
import runpy
import sys
import subprocess
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
runpy.run_path(str(ROOT / 'main.py'), run_name='bootstrap')
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QContextMenuEvent, QEnterEvent, QKeySequence, QPixmap, QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QMenu, QPushButton, QWidget, QLineEdit
from ddm import motion, theme
from ddm.app import MainWindow
from ddm.dialogs import ShortcutSettingsPage
from ddm.online_ui import show_result, UpdateNotice


class MainNoticesTests(unittest.TestCase):
    def test_update_notice_uses_selected_app_icon_and_refreshes_on_change(self):
        from ddm import app_icon
        from ddm.notice_dialog import NoticeDialog
        from ddm.online_ui import ResultNotice

        owner = QWidget()
        initial_app_icon = QApplication.windowIcon()
        self.addCleanup(QApplication.setWindowIcon, initial_app_icon)
        self.addCleanup(owner.deleteLater)
        app_icon.apply_icon('f', owner)
        update = UpdateNotice(owner)

        def check_icon(label, style):
            expected = app_icon.load_icon(style).pixmap(label.pixmap().deviceIndependentSize().toSize(),
                                                      label.devicePixelRatioF())
            self.assertFalse(expected.isNull())
            self.assertEqual(label.pixmap().toImage(), expected.toImage())

        check_icon(update.indicator, 'f')
        result = ResultNotice(owner)
        result.indicator.setText('!')
        app_icon.apply_icon('b', owner)
        check_icon(update.indicator, 'b')
        self.assertEqual(result.indicator.text(), '!')
        details = NoticeDialog('官方公告', '测试', '确认', owner, settings={'app_icon_style': 'd'})
        check_icon(details.findChild(QLabel, 'NoticeAppIcon'), 'd')

    @unittest.skipUnless(sys.platform == 'win32', 'Windows MSG layout required')
    def test_native_caption_press_delegates_without_mouse_capture(self):
        import ctypes
        from ctypes import wintypes
        window = self.window([])
        message = wintypes.MSG()
        message.hWnd = int(window.winId())
        message.message, message.wParam = 0x00A1, 2
        with patch.object(QApplication, 'platformName', return_value='windows'), \
                patch.object(QMainWindow, 'nativeEvent', return_value=(False, 0)) as native, \
                patch.object(QWidget, 'grabMouse') as capture:
            result = window.nativeEvent(b'windows_generic_MSG', ctypes.addressof(message))
        self.assertEqual(result, (False, 0))
        native.assert_called_once()
        capture.assert_not_called()

    def test_native_idle_cursor_only_targets_the_video_window_or_its_children(self):
        from ddm import fullscreen_cursor as module
        user32 = Mock()
        video = Mock()
        video.winId.return_value = 123
        video.internalWinId.return_value = 123
        user32.GetCursorPos.return_value = True
        user32.WindowFromPoint.return_value = 456
        user32.IsChild.return_value = False
        with patch.object(module.sys, 'platform', 'win32'), \
                patch.object(QApplication, 'platformName', return_value='windows'), \
                patch.object(module.ctypes, 'windll', Mock(user32=user32), create=True):
            module.set_native_cursor(Qt.BlankCursor, video)
            user32.SetCursor.assert_not_called()
            user32.IsChild.return_value = True
            module.set_native_cursor(Qt.BlankCursor, video)
            user32.SetCursor.assert_called_once_with(None)
            module.set_native_cursor(Qt.SizeHorCursor, video)
            user32.SetCursor.assert_called_once_with(None)
            video.internalWinId.return_value = 0
            module.set_native_cursor(Qt.PointingHandCursor, video)
            video.winId.assert_not_called()
            user32.SetCursor.assert_called_once_with(None)

    def test_idle_empty_and_offline_tiles_keep_cursor_without_forcing_native_windows(self):
        window = self.window([{'room_id': '1001', 'live': False}])
        for tile, button in ((window.wall.tiles[0], 'replace_room_button'),
                             (window.wall.tiles[1], 'add_room_button')):
            control = getattr(tile, button)
            self.assertTrue(control.isVisible())
            point = tile.video.mapToGlobal(QPoint(30, tile.video.height() // 2))
            with patch('ddm.widgets.QCursor.pos', return_value=point) as pointer, \
                    patch('ddm.tile_widgets.set_native_cursor') as native:
                tile._poll_control_hover()
                tile._control_last_move -= tile.CONTROL_IDLE_SECONDS + 1
                tile._poll_control_hover()
                self.assertFalse(tile._overlay_visible)
                self.assertFalse(tile._normal_cursor_hidden)
                self.assertNotEqual(tile.video.cursor().shape(), Qt.BlankCursor)
                native.reset_mock()
                pointer.return_value = control.mapToGlobal(control.rect().center())
                tile._poll_control_hover()
                native.assert_not_called()

    def test_crossing_back_to_video_repairs_native_cursor_after_idle_and_exit(self):
        window = self.window([{'room_id': '1001'}, {'room_id': '1002'}])
        left, right = window.wall.tiles[:2]
        right.set_video_active(True)
        point = right.video.mapToGlobal(right.video.rect().center())
        with patch('ddm.widgets.QCursor.pos', return_value=point) as pointer, \
                patch('ddm.tile_widgets.set_native_cursor') as native:
            right._poll_control_hover()
            right._control_last_move -= right.CONTROL_IDLE_SECONDS + 1
            right._poll_control_hover()
            self.assertTrue(right._normal_cursor_hidden)
            pointer.return_value = left.video.mapToGlobal(left.video.rect().center())
            native.reset_mock()
            right._poll_control_hover()
            self.assertFalse(right._normal_cursor_hidden)
            native.assert_not_called()
            for dx in (0, 3, 6):
                pointer.return_value = point + QPoint(dx, 0)
                right._poll_control_hover()
                native.assert_called_once_with(Qt.PointingHandCursor, right.video)
                native.reset_mock()
            right._poll_control_hover()
            native.assert_not_called()
            right._control_last_move -= right.CONTROL_IDLE_SECONDS + 1
            right._poll_control_hover()
            self.assertTrue(right._normal_cursor_hidden)
            right.set_offline()
            right._poll_control_hover()
            self.assertFalse(right._normal_cursor_hidden)
            self.assertNotEqual(right.video.cursor().shape(), Qt.BlankCursor)

    def test_windowed_video_only_hides_cursor_during_active_playback(self):
        window = self.window([{'room_id': '1001'}])
        tile = window.wall.tiles[0]
        tile.set_video_active(True)
        point = tile.video.mapToGlobal(tile.video.rect().center())
        with patch('ddm.widgets.QCursor.pos', return_value=point), \
                patch('ddm.tile_widgets.set_native_cursor'), \
                patch.object(window, 'isActiveWindow', return_value=True) as active:
            tile._poll_control_hover()
            tile._control_last_move -= tile.CONTROL_IDLE_SECONDS + 1
            tile._poll_control_hover()
            self.assertTrue(tile._normal_cursor_hidden)
            tile.set_paused(True)
            tile._poll_control_hover()
            self.assertFalse(tile._normal_cursor_hidden)
            tile.set_paused(False)
            active.return_value = False
            tile._poll_control_hover()
            self.assertFalse(tile._normal_cursor_hidden)

    def test_normal_tile_hides_top_overlays_when_idle_and_wakes_on_native_pointer_move(self):
        window = self.window([{'room_id': '1001', 'uname': 'Fixture'}])
        tile = window.wall.tiles[0]
        tile.set_video_active(True)
        position = [tile.video.mapToGlobal(tile.video.rect().center())]
        clock = [100.0]
        cursor = tile.video.cursor().shape()
        with patch('ddm.widgets.QCursor.pos', side_effect=lambda: position[0]), \
                patch('ddm.widgets.time.monotonic', side_effect=lambda: clock[0]):
            tile._poll_control_hover()
            self.assertTrue(tile.controls.isVisible())
            clock[0] += tile.CONTROL_IDLE_SECONDS + .1
            tile._poll_control_hover()
            self.assertFalse(tile.controls.isVisible())
            self.assertFalse(tile.title_badge.isVisible())
            self.assertEqual(tile.video.cursor().shape(), Qt.BlankCursor)
            self.assertIsNone(QApplication.overrideCursor())
            self.assertTrue(tile.bottom.isVisible())
            self.assertTrue(tile._control_hover_timer.isActive())
            position[0] = position[0] + QPoint(1, 0)
            tile._poll_control_hover()
            self.assertTrue(tile.controls.isVisible())
            self.assertTrue(tile.bottom.isVisible())
            position[0] = tile.mapToGlobal(QPoint(-30, -30))
            self.assertEqual(tile.video.cursor().shape(), cursor)
            tile._poll_control_hover()
            self.assertFalse(tile.controls.isVisible())
            self.assertFalse(tile._control_hover_timer.isActive())
            tile.hide()
            tile._poll_control_hover()
            self.assertFalse(tile._normal_hover_active)
            self.assertFalse(tile._control_hover_timer.isActive())

    def test_windowed_tile_can_keep_its_cursor_when_idle(self):
        window = self.window([{'room_id': '1001'}])
        tile = window.wall.tiles[0]
        tile.set_video_active(True)
        tile.setProperty('keepWindowedVideoCursor', True)
        point = tile.video.mapToGlobal(tile.video.rect().center())
        tile.video.setCursor(Qt.CrossCursor)
        with patch('ddm.widgets.QCursor.pos', return_value=point), \
                patch('ddm.widgets.time.monotonic', return_value=100.) as clock, \
                patch('ddm.tile_widgets.set_native_cursor') as native:
            tile._poll_control_hover()
            clock.return_value += tile.CONTROL_IDLE_SECONDS + .1
            tile._poll_control_hover()
            self.assertFalse(tile.controls.isVisible())
            self.assertEqual(tile.video.cursor().shape(), Qt.CrossCursor)
            native.assert_not_called()

    def test_normal_cursor_restores_for_menu_hide_and_fullscreen_without_a_global_override(self):
        window = self.window([{'room_id': '1001'}])
        tile = window.wall.tiles[0]
        tile.set_video_active(True)
        position = tile.video.mapToGlobal(tile.video.rect().center())
        tile.video.setCursor(Qt.CrossCursor)
        clock = [100.0]
        with patch('ddm.widgets.QCursor.pos', return_value=position) as pointer, \
                patch('ddm.widgets.time.monotonic', side_effect=lambda: clock[0]), \
                patch('ddm.tile_widgets.set_native_cursor') as native:
            tile._poll_control_hover()
            for reason in ('menu', 'outside', 'override', 'fullscreen', 'hide'):
                clock[0] += 4
                tile._poll_control_hover()
                self.assertTrue(tile._normal_cursor_hidden)
                native.assert_called_with(Qt.BlankCursor, tile.video)
                if reason == 'menu':
                    with patch.object(QApplication, 'activePopupWidget', return_value=object()):
                        tile._poll_control_hover()
                elif reason == 'outside':
                    pointer.return_value = tile.mapToGlobal(QPoint(-30, -30))
                    tile._poll_control_hover()
                    pointer.return_value = position
                    tile._poll_control_hover()
                elif reason == 'override':
                    QApplication.setOverrideCursor(Qt.CrossCursor)
                    try:
                        native.reset_mock()
                        tile._poll_control_hover()
                        native.assert_not_called()
                        self.assertEqual(QApplication.overrideCursor().shape(), Qt.CrossCursor)
                    finally:
                        QApplication.restoreOverrideCursor()
                elif reason == 'fullscreen':
                    tile.setProperty('fullscreen', True)
                    tile._poll_control_hover()
                    tile.setProperty('fullscreen', False)
                    tile._poll_control_hover()
                else:
                    tile.hide()
                self.assertFalse(tile._normal_cursor_hidden)
                self.assertEqual(tile.video.cursor().shape(), Qt.CrossCursor)
                self.assertIsNone(QApplication.overrideCursor())

    def test_normal_tile_keeps_overlays_during_control_and_menu_interaction(self):
        window = self.window([{'room_id': '1001'}])
        tile = window.wall.tiles[0]
        position = [tile.video.mapToGlobal(tile.video.rect().center())]
        clock = [100.0]
        with patch('ddm.widgets.QCursor.pos', side_effect=lambda: position[0]), \
                patch('ddm.widgets.time.monotonic', side_effect=lambda: clock[0]):
            tile._poll_control_hover()
            position[0] = tile.close_button.mapToGlobal(tile.close_button.rect().center())
            tile._poll_control_hover()
            clock[0] += 10
            tile._poll_control_hover()
            self.assertTrue(tile.controls.isVisible())
            position[0] = tile.mapToGlobal(QPoint(-30, -30))
            with patch.object(QApplication, 'activePopupWidget', return_value=object()):
                tile._poll_control_hover()
                tile._hide_controls_if_outside()
                self.assertTrue(tile.controls.isVisible())
            tile.setProperty('fullscreen', True)
            tile._poll_control_hover()
            self.assertTrue(tile.controls.isVisible())
            tile.setProperty('fullscreen', False)

    def test_sidebar_release_assigns_room_and_starts_target_after_ghost_removal(self):
        window = self.window([{'room_id': '1001', 'uname': 'Fixture'}])
        item = window.sidebar.items()[0]
        target = window.wall.tiles[1]
        session = window.sidebar.drag_session
        self.addCleanup(session.cancel)
        window.start_tile.reset_mock()
        QTest.mousePress(item, Qt.LeftButton, pos=QPoint(5, 5))
        QTest.mouseMove(item, QPoint(40, 40))
        self.assertTrue(session.active)
        ghost = session.ghost
        with patch.object(QApplication, 'widgetAt', side_effect=lambda _p:
                          None if ghost.isVisible() else target.video):
            QTest.mouseRelease(window, Qt.LeftButton,
                pos=window.mapFromGlobal(target.video.mapToGlobal(QPoint(20, 20))))
        self.assertFalse(session.active)
        self.assertIsNone(QWidget.mouseGrabber())
        self.assertEqual(target.room['room_id'], '1001')
        window.start_tile.assert_called_once_with(target)

    def test_sidebar_switch_is_complete_before_return_and_repaint(self):
        window = self.window([dict(room_id=str(i), uname='Fixture') for i in range(12)])
        sidebar, wall = window.sidebar, window.wall
        source = QPixmap(400, 225)
        source.fill(QColor('green'))
        for item in sidebar.items():
            item.thumb.set_cover(source)
        self.app.processEvents()
        original_updates = sidebar.setUpdatesEnabled
        revealed = []

        def check_updates(enabled):
            if enabled:
                self.assertFalse(sidebar._collapse_animating)
                self.assertFalse(wall._sidebar_animating)
                self.assertEqual(sidebar._column.width(), theme.SIDEBAR_RAIL_WIDTH if sidebar.collapsed else theme.SIDEBAR_WIDTH)
                for item in sidebar.items():
                    self.assertEqual(item._compact, sidebar.collapsed)
                    self.assertFalse(item.thumb._cover_hold)
                    if not sidebar.collapsed and not item.thumb.visibleRegion().isEmpty():
                        self.assertEqual(item.thumb.cover.pixmap().size(), item.thumb.size())
                        self.assertFalse(item.thumb._cover_dirty)
                revealed.append(sidebar.collapsed)
            original_updates(enabled)

        with patch.object(motion, 'enabled', return_value=True), \
                patch.object(sidebar, 'setUpdatesEnabled', side_effect=check_updates), \
                patch.object(wall, '_clear', wraps=wall._clear) as clear, \
                patch.object(wall, '_relayout_preset', wraps=wall._relayout_preset) as geometry:
            for card_mode in (True, False):
                sidebar.set_card_mode(card_mode)
                for collapsed in (True, False) * 5:
                    sidebar.set_collapsed(collapsed)
                    self.assertEqual(sidebar._column.width(), theme.SIDEBAR_RAIL_WIDTH if collapsed else theme.SIDEBAR_WIDTH)
                    self.assertFalse(sidebar._collapse_animating)
                    self.assertTrue(sidebar.updatesEnabled())
            clear.assert_not_called()
            self.assertEqual(geometry.call_count, 20)
        self.assertEqual(revealed, [True, False] * 10)
        width = sidebar.width()
        self.wait_for_events(300)
        self.assertEqual(sidebar.width(), width)
        self.assertFalse(sidebar._collapse_animating)

    def test_sidebar_paint_waits_for_wall_geometry(self):
        window = self.window([dict(room_id=str(i), uname='Fixture') for i in range(12)])
        sidebar, wall = window.sidebar, window.wall
        paints = []

        class PaintRecorder(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Paint:
                    right = max(tile.geometry().right() + 1 for tile in wall.visible_tiles())
                    settled = (not wall._sidebar_animating
                               and right == wall.width() - wall.grid.contentsMargins().right())
                    paints.append((sidebar.collapsed, sidebar._column.width(), settled))
                return False

        recorder = PaintRecorder(sidebar)
        sidebar.installEventFilter(recorder)
        original = wall._relayout_preset
        observations = []
        def resize_while_held():
            observations.append((bool(paints), sidebar.updatesEnabled()))
            return original()

        with patch.object(wall, '_relayout_preset', side_effect=resize_while_held) as resize:
            for collapsed in (True, False) * 3:
                paints.clear()
                sidebar.set_collapsed(collapsed)
                self.assertTrue(wall.updatesEnabled() and wall.grid.isEnabled())
                self.assertFalse(wall._sidebar_animating)
                self.app.processEvents()
                width = theme.SIDEBAR_RAIL_WIDTH if collapsed else theme.SIDEBAR_WIDTH
                self.assertTrue(paints)
                self.assertEqual(set(paints), {(collapsed, width, True)})
            self.assertEqual(resize.call_count, 6)
        self.assertEqual(observations, [(False, False)] * 6,
                         'The wall must resize before the sidebar can paint again')

    def test_sidebar_width_settles_all_video_areas_before_raising_overlays(self):
        window = self.window([dict(room_id=str(i), uname='Fixture') for i in range(4)])
        sidebar, wall = window.sidebar, window.wall
        tiles = wall.visible_tiles()
        tile = tiles[-1]
        prior_sizes = [item.video.size() for item in tiles]
        layout = wall._relayout_preset

        with patch.object(tile.bottom, 'raise_', wraps=tile.bottom.raise_) as restack, \
                patch.object(tile.bottom, 'repaint', wraps=tile.bottom.repaint) as repaint, \
                patch.object(tile.bottom, 'update', wraps=tile.bottom.update) as update:
            def resize_video_areas():
                self.assertTrue(all(item._interactive_resize for item in tiles))
                layout()
                self.assertTrue(all(item.video.size() != size for item, size in zip(tiles, prior_sizes)))
                restack.assert_not_called()
                tile._move_repaint_timer.start(0)

            with patch.object(wall, '_relayout_preset', side_effect=resize_video_areas) as resize:
                sidebar.set_collapsed(True)
            resize.assert_called_once()
            self.assertTrue(all(not item._interactive_resize for item in tiles))
            restack.assert_called_once()
            self.assertFalse(tile._move_repaint_timer.isActive())
            update.assert_called()
            self.app.processEvents()
            repaint.assert_not_called()

    def test_sidebar_switch_restores_repaint_after_preparation_failure(self):
        window = self.window([dict(room_id='1001', uname='Fixture')])
        sidebar, wall = window.sidebar, window.wall
        with patch.object(sidebar, '_apply_collapsed_controls', side_effect=RuntimeError('fixture')):
            with self.assertRaises(RuntimeError):
                sidebar.set_collapsed(True)
        self.assertTrue(sidebar.updatesEnabled() and wall.updatesEnabled() and wall.grid.isEnabled())
        self.assertFalse(sidebar._collapse_animating or wall._sidebar_animating)
        self.assertFalse(any(item.thumb._cover_hold for item in sidebar.items()))
        sidebar.set_collapsed(False)
        self.assertEqual(sidebar._column.width(), theme.SIDEBAR_WIDTH)
        sidebar.setUpdatesEnabled(False)
        sidebar.set_collapsed(True)
        self.assertFalse(sidebar.updatesEnabled())
        sidebar.setUpdatesEnabled(True)

    def test_sidebar_switch_preserves_smart_copies_and_hidden_state(self):
        window = self.window([dict(room_id='1001', uname='Fixture')])
        sidebar = window.sidebar
        sidebar.create_folder('Copies', rule={'display': 'copy', 'status': 'any', 'sources': []})
        self.app.processEvents()
        self.assertTrue(sidebar._smart_cards)
        sidebar.set_collapsed(True)
        sidebar.set_collapsed(False)
        self.assertTrue(all(card.original in sidebar.items() for card in sidebar._smart_cards.values()))
        sidebar.hide()
        sidebar.set_collapsed(True)
        sidebar.set_collapsed(False)
        sidebar.show()
        self.app.processEvents()
        self.assertEqual(sidebar._column.width(), theme.SIDEBAR_WIDTH)
        self.assertTrue(sidebar.updatesEnabled() and window.wall.grid.isEnabled())

    def test_sidebar_layout_change_during_hold_still_rebuilds_visibility(self):
        window = self.window([dict(room_id=str(i), uname='Fixture') for i in range(4)])
        wall = window.wall
        wall.set_sidebar_animating(True)
        wall.set_layout('dm_main3')
        with patch.object(wall, '_clear', wraps=wall._clear) as clear:
            wall.set_sidebar_animating(False)
        clear.assert_called_once_with(keep_borders=True)
        self.assertEqual(len(wall.visible_tiles()), 3)
        self.assertTrue(wall.danmaku.isVisible())
        self.assertTrue(wall.updatesEnabled() and wall.grid.isEnabled())

    def test_sidebar_geometry_failure_restores_repaint_and_layout(self):
        window = self.window([dict(room_id=str(i), uname='Fixture') for i in range(4)])
        wall = window.wall
        wall.set_sidebar_animating(True)
        with patch.object(wall, '_relayout_preset', side_effect=RuntimeError('fixture')):
            with self.assertRaises(RuntimeError):
                wall.set_sidebar_animating(False)
        self.assertFalse(wall._sidebar_animating)
        self.assertFalse(wall._resize_pending)
        self.assertTrue(wall.updatesEnabled() and wall.grid.isEnabled())

    def test_avatar_components_import_without_window_or_player(self):
        subprocess.run([sys.executable, '-c',
            'import sys; import ddm.avatar_widgets; '
            'assert not {"ddm.widgets", "ddm.app", "ddm.player", "mpv"}.intersection(sys.modules)'],
            cwd=ROOT, check=True, timeout=15)
        from ddm import avatar_widgets, widgets
        for name in ('AVATAR_COLORS', 'Avatar', 'PinnedArc', 'RoomStrip', 'circular_pixmap'):
            self.assertIs(getattr(widgets, name), getattr(avatar_widgets, name))

    def test_extracted_avatar_painting_preserves_alpha_and_resize(self):
        from ddm.avatar_widgets import Avatar, circular_pixmap
        source = QPixmap(80, 40)
        source.fill(QColor('green'))
        circle = circular_pixmap(source, 32).toImage()
        self.assertEqual(circle.pixelColor(0, 0).alpha(), 0)
        self.assertEqual(circle.pixelColor(16, 16), QColor('green'))
        avatar = Avatar('Fixture', 0, size=32)
        self.addCleanup(avatar.close)
        avatar.set_pixmap_image(source)
        avatar.set_size(48)
        self.assertEqual(avatar.pixmap().size().width(), 48)
        self.assertEqual(avatar.pixmap().toImage().pixelColor(24, 24), QColor('green'))
        self.assertEqual(avatar.pixmap().toImage().pixelColor(0, 0).alpha(), 0)

    def test_avatar_image_updates_do_not_clear_or_repolish_existing_image(self):
        from ddm.avatar_widgets import Avatar
        avatar = Avatar('Fixture', 0, size=28)
        self.addCleanup(avatar.close)
        source = QPixmap(64, 64)
        source.fill(QColor('green'))
        avatar.set_pixmap_image(source)
        self.assertEqual(avatar.text(), '')
        self.assertEqual(avatar.styleSheet(), 'background: transparent;')
        with patch.object(avatar, 'setStyleSheet', wraps=avatar.setStyleSheet) as style, \
                patch.object(avatar, 'setText', wraps=avatar.setText) as clear:
            for size in (32, 28, 48, 28):
                avatar.set_size(size)
                avatar.set_pixmap_image(source)
                self.assertEqual(avatar.pixmap().width(), size)
                self.assertEqual(avatar.pixmap().toImage().pixelColor(size // 2, size // 2), QColor('green'))
                self.assertEqual(avatar.pixmap().toImage().pixelColor(0, 0).alpha(), 0)
            changed = QPixmap(64, 64)
            changed.fill(QColor('blue'))
            avatar.set_pixmap_image(changed)
            self.assertEqual(avatar.pixmap().toImage().pixelColor(14, 14), QColor('blue'))
            style.assert_not_called()
            clear.assert_not_called()

    def test_sidebar_platform_badge_keeps_parent_and_avatar_corner(self):
        window = self.window([dict(room_id='1001', uname='Fixture', live=True)])
        sidebar = window.sidebar
        item = sidebar.items()[0]
        badge = item.platform_badge
        badge.setProperty('showPlatform', True)
        parent = badge.parentWidget()
        with patch.object(badge, 'setParent', wraps=badge.setParent) as reparent:
            for card_mode in (True, False):
                sidebar.set_card_mode(card_mode)
                sidebar.set_collapsed(True)
                self.assertIs(badge.parentWidget(), parent)
                self.assertEqual(badge.mapToGlobal(QPoint()),
                                 item.thumb.face.mapToGlobal(QPoint(0, item.thumb.face.height() - badge.height())))
                self.assertTrue(badge.isVisible())
                sidebar.set_collapsed(False)
                self.assertIs(badge.parentWidget(), parent)
                self.assertTrue(badge.isVisible())
                self.assertTrue(item.rect().contains(badge.geometry()))
                if not card_mode:
                    self.assertLess(item.name_label.mapToGlobal(item.name_label.rect().topRight()).x(),
                                    badge.mapToGlobal(QPoint()).x())
            reparent.assert_not_called()
        badge.setProperty('showPlatform', False)
        sidebar.set_collapsed(True)
        self.assertTrue(badge.isHidden())
        sidebar.set_collapsed(False)
        self.assertTrue(badge.isHidden())
        badge.setProperty('showPlatform', True)
        sidebar.set_side('top')
        self.app.processEvents()
        self.assertTrue(badge.isVisible())
        sidebar.set_side('left')
        self.app.processEvents()
        self.assertTrue(item.rect().contains(badge.geometry()))

    def test_sidebar_avatar_replacement_renders_once_at_target_size(self):
        window = self.window([dict(room_id='1001', uname='Fixture')])
        item = window.sidebar.items()[0]
        source = QPixmap(80, 40)
        source.fill(QColor('green'))
        item.thumb.set_face(source)
        with patch.object(item.thumb.face, 'set_pixmap_image', wraps=item.thumb.face.set_pixmap_image) as render:
            for compact in (True, False):
                render.reset_mock()
                item.set_compact(compact)
                render.assert_called_once()
                size = item.thumb._avatar_size()
                bitmap = item.thumb.face.pixmap().toImage()
                self.assertEqual(bitmap.width(), size)
                self.assertEqual(bitmap.pixelColor(size // 2, size // 2), QColor('green'))
                self.assertEqual(bitmap.pixelColor(0, 0).alpha(), 0)
                self.assertGreater(bitmap.pixelColor(size // 2, 1).red(), 0)

    def test_idle_thumbnail_stop_does_no_visual_work_but_clears_pending_hint(self):
        window = self.window([dict(room_id='1001', uname='Fixture')])
        thumb = window.sidebar.items()[0].thumb
        with patch.object(thumb, '_set_overlay_visible', wraps=thumb._set_overlay_visible) as restore:
            thumb.stop()
            restore.assert_not_called()
            thumb.set_hint('Fixture loading')
            thumb.stop()
            self.assertTrue(thumb.hint.isHidden())
            restore.assert_called_once_with(True)
        player = Mock()
        thumb._player = player
        thumb.stop()
        player.stop.assert_called_once_with()
        thumb._player = None

    def focused_cover(self, boxes, width=1000, height=600):
        from ddm import cover_focus
        cover = QPixmap(width, height)
        cover.fill(QColor('green'))
        with patch.object(cover_focus, '_detect_faces', return_value=boxes):
            return cover_focus.prepare_cover(cover)

    def test_cover_face_cache_persists_positive_and_negative_results(self):
        from ddm import cover_focus, images
        for boxes in ([], [[0.7, 0.05, 0.15, 0.2]]):
            with self.subTest(boxes=boxes), tempfile.TemporaryDirectory() as directory, \
                    patch.object(images, 'REPO', directory):
                url = 'https://example.invalid/cover.jpg'
                path = Path(images._cache_path(url, 'covers'))
                path.parent.mkdir(parents=True)
                original = QPixmap(400, 240)
                original.fill(QColor('red'))
                original.save(str(path))
                with patch.object(cover_focus, '_detect_faces', return_value=boxes) as detect:
                    prepared = images.load_cover(url)
                    self.assertEqual(cover_focus.faces_for(prepared), boxes)
                    images.remember_room_cover('123', url)
                    loader = images.CachedCoverLoader(['123'])
                    seen = []
                    loader.loaded.connect(lambda _, cover: seen.append(cover))
                    loader.run()
                    self.assertEqual(cover_focus.faces_for(seen[0]), boxes)
                    images.load_cover(url)
                    detect.assert_called_once()

    def test_cover_detector_failure_is_retryable(self):
        from ddm import cover_focus
        cover = QPixmap(400, 240)
        with patch.object(cover_focus, '_detect_faces', return_value=None) as detect:
            self.assertIs(cover_focus.prepare_cover(cover), cover)
            self.assertIsNone(cover_focus.faces_for(cover))
            cover_focus.prepare_cover(cover)
            self.assertEqual(detect.call_count, 2)

    def test_cached_cover_detection_runs_on_worker_thread(self):
        import threading
        from ddm import cover_focus, images
        with tempfile.TemporaryDirectory() as directory, patch.object(images, 'REPO', directory):
            path = Path(images.room_cover_path('123'))
            path.parent.mkdir(parents=True)
            cover = QPixmap(400, 240)
            cover.fill(QColor('black'))
            cover.save(str(path))
            called_on = []
            def detect(_):
                called_on.append(threading.get_ident())
                return []
            with patch.object(cover_focus, '_detect_faces', side_effect=detect):
                loader = images.CachedCoverLoader(['123'])
                loader.start()
                self.assertTrue(loader.wait(5000))
            self.assertEqual(len(called_on), 1)
            self.assertNotEqual(called_on[0], threading.get_ident())
            self.assertEqual(cover_focus.faces_for(images.load_room_cover('123')), [])

    def test_cover_focus_keeps_top_face_and_banner_stays_centered(self):
        from ddm import cover_focus
        from PySide6.QtCore import QRectF
        cover = self.focused_cover([[0.75, 0.02, 0.12, 0.18]])
        sx, sy = cover.width() / 1000, cover.height() / 600
        with patch.object(cover_focus, '_detect_faces', side_effect=AssertionError('paint detection')):
            crop = cover_focus.source_rect(cover, 420, 120)
            self.assertTrue(crop.contains(QRectF(750 * sx, 12 * sy, 120 * sx, 108 * sy)))
            centered = cover_focus.source_rect(cover, 420, 120, focus=False)
            self.assertAlmostEqual(centered.center().y(), cover.height() / 2)
            self.assertLess(crop.top(), centered.top())

    def test_cover_focus_group_and_largest_face_selection(self):
        from ddm import cover_focus
        from PySide6.QtCore import QRectF
        cover = self.focused_cover([[0.5, 0.1, 0.1, 0.1], [0.7, 0.12, 0.1, 0.1]])
        sx, sy = cover.width() / 1000, cover.height() / 600
        crop = cover_focus.source_rect(cover, 420, 120)
        self.assertTrue(crop.contains(QRectF(500 * sx, 60 * sy, 300 * sx, 72 * sy)))
        cover = self.focused_cover([[0.4, 0.1, 0.1, 0.1], [0.6, 0.12, 0.1, 0.1]])
        crop = cover_focus.source_rect(cover, 60, 100)
        self.assertTrue(crop.contains(QRectF(400 * sx, 60 * sy, 300 * sx, 72 * sy)))
        cover = self.focused_cover([[0.1, 0.05, 0.2, 0.2], [0.7, 0.75, 0.1, 0.1]])
        crop = cover_focus.source_rect(cover, 420, 120)
        self.assertTrue(crop.contains(QRectF(100 * sx, 30 * sy, 200 * sx, 120 * sy)))

    def test_cover_focus_edges_thin_strips_and_no_face_fallback(self):
        from ddm import cover_focus
        for box in ([0., 0., 0.3, 0.5], [0.7, 0.5, 0.3, 0.5]):
            cover = self.focused_cover([box])
            for width, height in ((420, 48), (60, 100), (1920, 1080)):
                crop = cover_focus.source_rect(cover, width, height)
                self.assertGreaterEqual(crop.left(), 0)
                self.assertGreaterEqual(crop.top(), 0)
                self.assertLessEqual(crop.right(), cover.width() + 1e-8)
                self.assertLessEqual(crop.bottom(), cover.height() + 1e-8)
                self.assertAlmostEqual(crop.width() / crop.height(), width / height)
        cover = self.focused_cover([])
        crop = cover_focus.source_rect(cover, 420, 120)
        self.assertAlmostEqual(crop.center().x(), cover.width() / 2)
        self.assertAlmostEqual(crop.center().y(), cover.height() / 2)

    def test_cover_models_match_pinned_sources_and_load_offline(self):
        import hashlib
        from ddm import cover_focus
        assets = ROOT / 'ddm/assets'
        records = json.loads((assets / 'licenses/cover-focus-SOURCE.json').read_text())
        with tempfile.TemporaryDirectory(prefix='ddm-封面-') as temporary:
            module_dir = Path(temporary)
            for record in records:
                model = (assets / record['file']).read_bytes()
                self.assertEqual(hashlib.sha256(model).hexdigest(), record['sha256'])
                model_path = module_dir / 'assets' / record['file']
                model_path.parent.mkdir(parents=True, exist_ok=True)
                model_path.write_bytes(model)
            cover = QPixmap(412, 232)
            cover.fill(QColor('black'))
            with patch.object(cover_focus, '__file__', str(module_dir / 'cover_focus.py')), \
                    patch.object(cover_focus, '_DETECTORS', None):
                self.assertEqual(cover_focus._detect_faces(cover.toImage()), [])

    def test_room_background_crops_the_center_and_clips_corners(self):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter
        from ddm.room_artwork import paint_room_background
        source = QPixmap(300, 100)
        source.fill(QColor('red'))
        painter = QPainter(source)
        painter.fillRect(100, 0, 100, 100, QColor('green'))
        painter.fillRect(200, 0, 100, 100, QColor('blue'))
        painter.end()
        target = QPixmap(60, 100)
        target.fill(Qt.transparent)
        painter = QPainter(target)
        paint_room_background(painter, QRectF(0, 0, 60, 100), source, 12)
        painter.end()
        image = target.toImage()
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
        for x in (4, 30, 55):
            color = image.pixelColor(x, 50)
            self.assertGreater(color.green(), max(color.red(), color.blue()))

    def test_notice_frost_blurs_artwork_and_refreshes_cached_image(self):
        from PySide6.QtGui import QPainter
        from ddm.room_artwork import RoomArtwork, notice_frost
        artwork = RoomArtwork(())
        source = QPixmap(160, 80)
        source.fill(Qt.black)
        painter = QPainter(source)
        painter.fillRect(80, 0, 80, 80, Qt.white)
        painter.end()
        artwork.cover = source
        frost = artwork.frosted()
        self.assertEqual(frost.size(), source.size())
        self.assertGreater(frost.toImage().pixelColor(78, 40).red(), 0)
        self.assertLess(frost.toImage().pixelColor(82, 40).red(), 255)
        self.assertEqual(artwork.frosted().cacheKey(), frost.cacheKey())
        self.assertEqual(source.toImage().pixelColor(78, 40).red(), 0)
        owner = QWidget()
        child = QWidget(owner)
        owner.settings = {'notice_banner_blur': 0}
        self.assertIsNone(notice_frost(child, artwork))
        owner.settings['notice_banner_blur'] = 4
        weak = notice_frost(child, artwork)
        owner.settings['notice_banner_blur'] = 40
        strong = notice_frost(child, artwork)
        self.assertGreater(strong.toImage().pixelColor(77, 40).red(),
                           weak.toImage().pixelColor(77, 40).red())
        self.assertEqual(notice_frost(child, artwork).cacheKey(), strong.cacheKey())
        artwork.banner = QPixmap(160, 80)
        artwork.banner.fill(Qt.red)
        self.assertNotEqual(artwork.frosted().cacheKey(), frost.cacheKey())
        artwork.banner = artwork.cover = None
        self.assertIsNone(artwork.frosted())

    def test_streamer_background_priority_and_platform_logo(self):
        self.addCleanup(theme.apply, theme.mode())
        from ddm import images
        from ddm.room_artwork import RoomArtwork
        from ddm.notification_center import NoticeEntry, NoticeRow
        from ddm.online_ui import ResultNotice
        from ddm.widgets import NavItem
        with tempfile.TemporaryDirectory() as directory, patch.object(images, 'REPO', directory):
            cover = QPixmap(160, 90)
            cover.fill(QColor('#20b060'))
            banner = QPixmap(300, 70)
            banner.fill(QColor('#e06020'))
            for rid in ('1001', 'huya:2', 'douyin:3', 'douyin:4'):
                path = Path(images.room_cover_path(rid))
                path.parent.mkdir(parents=True, exist_ok=True)
                cover.save(str(path))
                if rid == 'douyin:4':
                    continue
                path = Path(images.room_banner_path(rid))
                path.parent.mkdir(parents=True, exist_ok=True)
                banner.save(str(path))
            owner = QWidget()
            owner.resize(900, 700)
            self.addCleanup(owner.close)
            room = {'room_id': '1001', 'uname': '示例主播'}
            self.assertEqual(RoomArtwork([room]).source.toImage().pixelColor(0, 0).name(), '#e06020')
            self.assertEqual(RoomArtwork([{'room_id': 'huya:2'}]).source.toImage().pixelColor(0, 0).name(), '#20b060')
            self.assertEqual(RoomArtwork([{'room_id': 'douyin:3'}]).source.toImage().pixelColor(0, 0).name(), '#e06020')
            self.assertEqual(RoomArtwork([{'room_id': 'douyin:4'}]).source.toImage().pixelColor(0, 0).name(), '#20b060')
            self.assertIsNone(RoomArtwork([room, {'room_id': 'huya:2'}]).source)
            notice = ResultNotice(owner)
            notice.show_message('示例主播 开播了', [room], kind='live')
            notice.timer.stop()  # Keep the visual fixture alive while slow CI compares both themes.
            row = NoticeRow(NoticeEntry('示例主播 开播了', 'live', '20:36', rooms=(room,)), owner)
            row.resize(360, row.sizeHint().height())
            row.show()
            item = NavItem(room, 0)
            self.addCleanup(item.close)
            item.set_card_mode(False)
            item.resize(300, 60)
            item.show()
            owner.show()
            self.app.processEvents()
            for card in (notice, row):
                self.assertIsNotNone(card.artwork.source)
                self.assertTrue(card.findChildren(QWidget, 'NoticePlatform'))
                for mode in ('light', 'dark'):
                    theme.apply(mode)
                    self.app.processEvents()
                    rendered = card.grab().toImage()
                    scale = rendered.devicePixelRatio()
                    pixel = rendered.pixelColor(round((card.width() - 8) * scale), round(card.height() / 2 * scale))
                    self.assertGreater(pixel.red(), pixel.green(), 'Banner must be painted, not the theme surface')
                    self.assertGreater(card.title.palette().color(card.title.foregroundRole()).lightness()
                                       if hasattr(card, 'title') else card.message.palette().color(card.message.foregroundRole()).lightness(), 200,
                                       (type(card).__name__, card.property('roomBackdrop'), mode))
            self.assertFalse(item.thumb.cover.isHidden())
            self.assertEqual(item.thumb._banner_source.toImage().pixelColor(0, 0).name(), '#e06020')
            item.set_compact(True)
            self.assertTrue(item.thumb.cover.isHidden(), 'The avatar rail must remain compact')

    def test_profile_banner_accepts_current_and_legacy_api_fields(self):
        from ddm import bili
        for data, expected in (
                ({'top_photo': 'bfs/space/old.png', 'top_photo_v2': {'l_img': 'https://i1.hdslb.com/new.png'}},
                 'https://i1.hdslb.com/new.png'),
                ({'top_photo': 'bfs/space/old.png'}, 'https://i0.hdslb.com/bfs/space/old.png'),
                ({'top_photo': '//i0.hdslb.com/old.png'}, 'https://i0.hdslb.com/old.png'),
                ({}, '')):
            with patch.object(bili, '_wbi_key', return_value='test'), \
                    patch.object(bili.requests, 'get', return_value=Mock(json=lambda: {'code': 0, 'data': data})):
                self.assertEqual(bili.profile_banner(12), expected)
        with patch.object(bili, '_wbi_key', return_value='test'), \
                patch.object(bili.requests, 'get', side_effect=bili.requests.Timeout):
            self.assertEqual(bili.profile_banner(12), '')

    def test_bili_default_headers_are_not_personal_banners(self):
        from ddm import bili
        legacy = 'bfs/space/cb1c3ef50e22b6096fde67febe863494caefebad.png'
        current = 'https://i1.hdslb.com/bfs/activity-plat/static/0977767b2e79d8ad0a36a731068a83d7/1sz3p8w2Sk.png'
        for data, expected in (
                ({'top_photo': legacy, 'top_photo_v2': {'sid': 1,
                    'l_img': 'https://i0.hdslb.com/' + legacy, 'l_200h_img': current}}, ''),
                ({'top_photo': '//i2.hdslb.com/' + legacy + '@960w.webp'}, ''),
                ({'top_photo': current + '@3840w_400h_1c_100q.avif?from=space'}, ''),
                ({'top_photo_v2': {'l_img': 'https://i0.hdslb.com/custom-old.png',
                    'l_200h_img': current}}, ''),
                ({'top_photo': legacy, 'top_photo_v2': {'sid': 0,
                    'l_200h_img': 'https://i1.hdslb.com/custom-current.png'}},
                 'https://i1.hdslb.com/custom-current.png')):
            with self.subTest(data=data), patch.object(bili, '_wbi_key', return_value='test'), \
                    patch.object(bili.requests, 'get', return_value=Mock(json=lambda: {'code': 0, 'data': data})):
                self.assertEqual(bili.profile_banner(1298779265), expected)

    def test_official_space_preset_ids_are_not_personal_banners(self):
        from ddm import bili
        # The official Fresh Space client excludes these IDs from custom headers.
        presets = (1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13, 14, 15, 19)
        for sid in (*presets, 0, 103):
            photo = {'sid': sid, 'l_img': 'https://i1.hdslb.com/legacy.png',
                     'l_200h_img': 'https://i0.hdslb.com/arbitrary-header.png'}
            with self.subTest(sid=sid), patch.object(bili, '_wbi_key', return_value='test'), \
                    patch.object(bili.requests, 'get', return_value=Mock(json=lambda: {'code': 0, 'data': {
                        'top_photo_v2': photo}})):
                expected = '' if sid in presets else photo['l_200h_img']
                self.assertEqual(bili.profile_banner(193559518), expected)

    def test_all_space_header_categories_fall_back_without_rejecting_uploads(self):
        from ddm import bili
        catalog = json.loads((ROOT / 'ddm/assets/bilibili-space-presets.json').read_text(encoding='utf-8'))
        groups = catalog['categories']
        self.assertEqual({key: len(value) for key, value in groups.items()}, {'经典': 15, '季节': 29, '其他': 8})
        paths = [item['path'] for group in groups.values() for item in group]
        self.assertEqual(len(set(paths)), 52)
        for path in paths:
            for url in ('https://i0.hdslb.com' + path,
                        '//i2.hdslb.com' + path + '@3840w_400h_1c_100q.avif?from=space'):
                with self.subTest(url=url), patch.object(bili, '_wbi_key', return_value='test'), \
                        patch.object(bili.requests, 'get', return_value=Mock(json=lambda: {'code': 0, 'data': {
                            'top_photo_v2': {'sid': 103, 'l_200h_img': url}}})):
                    self.assertEqual(bili.profile_banner(12), '')
        for sid, filename in ((7759001, '66c1d9886a5f73a4f8e18f990cc1ce4e559e73ee.png'),
                              (36402681, '451d967c8418b4b88551bb905d63721006ab3bee.png')):
            url = 'https://i1.hdslb.com/bfs/space/' + filename
            with self.subTest(sid=sid), patch.object(bili, '_wbi_key', return_value='test'), \
                    patch.object(bili.requests, 'get', return_value=Mock(json=lambda: {'code': 0, 'data': {
                        'top_photo_v2': {'sid': sid, 'l_200h_img': url}}})):
                self.assertEqual(bili.profile_banner(12), url)

    def test_default_banner_invalidates_old_cache_and_updates_visible_notices(self):
        from ddm import images
        from ddm.room_artwork import RoomArtwork
        with tempfile.TemporaryDirectory() as directory, patch.object(images, 'REPO', directory):
            room = {'room_id': '1001', 'uid': 12, 'uname': '主播甲'}
            cover, banner = QPixmap(100, 50), QPixmap(100, 50)
            cover.fill(QColor('green'))
            banner.fill(QColor('red'))
            for path, pixmap in (
                    (Path(directory) / 'cache/banners/room/1001.png', banner),
                    (Path(directory) / 'cache/banners/custom-room/1001.png', banner),
                    (Path(directory) / 'cache/banners/personal-room/1001.png', banner),
                    (Path(images.room_cover_path('1001')), cover)):
                path.parent.mkdir(parents=True, exist_ok=True)
                pixmap.save(str(path))
            self.assertIsNone(RoomArtwork([room]).banner, 'The old unfiltered banner cache must be ignored')
            target = Path(images.room_banner_path('1001'))
            target.parent.mkdir(parents=True, exist_ok=True)
            banner.save(str(target))
            window = self.window([room])
            window._show_notice('主播甲开播了', rooms=[room], kind='live')
            notice = window._result_notice
            center = window.sidebar.notification_button.center
            entry = center.entries[-1]
            center._add_row(entry)
            row = center.rows[entry]
            self.assertIsNotNone(notice.artwork.banner)
            loader = images.AvatarLoader({'1001': room}, subdir='banners')
            loader.loaded.connect(window._on_room_banner)
            with patch.object(images.bili, '_wbi_key', return_value='test'), \
                    patch.object(images.bili.requests, 'get', return_value=Mock(json=lambda: {'code': 0, 'data': {
                        'top_photo': 'bfs/space/c919a9818172a8297f8b0597722f96504a1e1d88.png',
                        'top_photo_v2': {'sid': 11,
                            'l_200h_img': 'https://i0.hdslb.com/bfs/activity-plat/static/0977767b2e79d8ad0a36a731068a83d7/UIAMgvvo2L.png'}}})), \
                    patch.object(images, 'load_pixmap') as download:
                loader.run()
            download.assert_not_called()
            self.assertFalse(target.exists())
            self.assertIsNone(notice.artwork.banner)
            self.assertIsNone(row.artwork.banner)
            self.assertIsNotNone(row.artwork.source)
            self.assertEqual(notice.artwork.source.toImage().pixelColor(0, 0).name(), '#008000')
            self.assertIsNone(window.sidebar._items[0].thumb._banner_source)

    def test_streamer_background_failure_and_late_updates(self):
        from ddm import images
        from ddm.room_artwork import RoomArtwork
        with tempfile.TemporaryDirectory() as directory, patch.object(images, 'REPO', directory):
            room = {'room_id': '1001', 'uname': '主播甲', 'uid': 12}
            window = self.window([room])
            window._show_notice('主播甲 开播了', rooms=[{'room_id': '1001'}], kind='live')
            notice = window._result_notice
            center = window.sidebar.notification_button.center
            entry = center.entries[-1]
            center._add_row(entry)
            row = center.rows[entry]
            self.assertIsNone(notice.artwork.source)
            image = QPixmap(100, 40)
            image.fill(QColor('#e06020'))
            window._on_room_artwork('1001', image, 'banners')
            self.assertIsNotNone(notice.artwork.source)
            self.assertIsNotNone(row.artwork.source)
            window._on_room_cover('1001', image)
            self.assertIsNotNone(notice.artwork.banner)
            plain = RoomArtwork([])
            self.assertIsNone(plain.source)
            self.assertFalse(plain.set_image('1001', image, 'banners'))
            with patch.object(images.bili, 'profile_banner', return_value='https://example.test/banner') as profile, \
                    patch.object(images, 'load_pixmap', return_value=None):
                loader = images.AvatarLoader({'1001': room}, subdir='banners')
                loader.run()
                profile.assert_called_once_with(12)
                self.assertFalse(Path(images.room_banner_path('1001')).exists())
            with patch.object(images.bili, 'profile_banner', return_value='https://example.test/banner'), \
                    patch.object(images, 'load_pixmap', return_value=image):
                received = []
                loader = images.AvatarLoader({'1001': room}, subdir='banners')
                loader.loaded.connect(lambda rid, pixmap: received.append(rid))
                loader.run()
                self.assertEqual(received, ['1001'])
                self.assertIsNotNone(images.load_room_banner('1001'))

    def test_toasts_anchor_on_the_left_and_stack_down(self):
        window = self.window([])
        window.resize(1200, 800)
        update = UpdateNotice(window)
        update.show_offer({'version': 'test'}, persistent=True)
        show_result(window, '左侧通知', persistent=True)
        result = window._result_notice
        for side in ('left', 'top', 'left'):
            window.sidebar.set_side(side)
            for collapsed in (False, True):
                window.sidebar.set_collapsed(collapsed, animate=False)
                self.app.processEvents()
                for card in (update, result):
                    expected = 16
                    expected = max(0, min(expected, window.width() - card.width() - 16))
                    self.assertEqual(card.x(), window.mapToGlobal(QPoint(expected, 0)).x())
                self.assertGreater(result.y(), update.geometry().bottom())

    def test_notice_history_collects_results_and_update_once(self):
        window = self.window([{'room_id': '1001', 'uname': '主播甲'}])
        center = window.sidebar.notification_button.center
        window._show_notice('主播甲开播了', rooms=[{'room_id': '1001'}], kind='live')
        window._record_notice('录制已完成')
        self.assertEqual([entry.message for entry in center.entries], ['主播甲开播了', '录制已完成'])
        with patch.object(window, '_unread_app_update', return_value={'version': '0.5'}), \
                patch.object(window, '_unread_plugin_updates', return_value=[]), \
                patch.object(window, 'open_settings') as settings, \
                patch.object(window.app_updates, 'start_notice_update') as start, \
                patch.object(sys, 'frozen', True, create=True):
            window._show_update_notice()
            window._show_update_notice()
            self.assertEqual(len(center.entries), 3)
            self.assertEqual(center.entries[-1].message, '软件有新版 v0.5')
            notice = window._update_notice
            self.assertEqual(center.entries[-1].action, '下载更新')
            center.entries[-1].callback()
            self.assertIs(window._update_notice, notice)
            self.assertTrue(notice.isVisible())
            self.assertEqual(len(center.entries), 3)
            settings.assert_not_called()
            start.assert_called_once_with('app')
            self.assertEqual(center.entries[-1].secondary_action, '查看设置详情')
            center.entries[-1].secondary_callback()
            settings.assert_called_once_with('updates')

    def test_manually_closed_update_versions_stay_quiet_after_restart(self):
        from ddm import config
        from ddm.update_version import update_identity

        window = self.window([])
        app_offer = dict(version='9.0', revision=1)
        plugin = dict(id='fixture', name='测试插件', version='2.0', available=True)
        window.settings['auto_update'] = True
        window._set_app_update(app_offer)
        window._plugin_update_offers = [plugin]
        window._show_update_notice()
        notice = window._update_notice
        notice.timer.timeout.emit()
        self.assertFalse(notice.isVisible())
        self.assertNotIn('dismissed_update_versions', window.settings)
        window._startup_update_ready((None, app_offer))
        self.assertFalse(notice.isVisible())
        entry = window.sidebar.notification_button.center.entries[-1]
        self.assertIs(window.app_updates.show_update_notice(reopen=entry.key), notice)
        self.assertTrue(notice.isVisible())

        with tempfile.TemporaryDirectory() as directory, patch.object(
            config, 'CONFIG_PATH', str(Path(directory) / 'config.json')
        ):
            with patch.dict(os.environ):
                os.environ.pop('DDM_NO_SAVE', None)
                notice.findChild(QPushButton, 'NoticeClose').click()
            saved = config.load()
        self.assertEqual(saved['settings']['notified_app_updates'], [update_identity(app_offer)])
        self.assertEqual(saved['settings']['notified_plugin_updates'], {'fixture': ['2.0']})
        self.assertEqual(saved['settings']['dismissed_update_versions'],
                         {'app': update_identity(app_offer), 'fixture': '2.0'})
        self.assertTrue(all(not entry.unread for entry in window.sidebar.notification_button.center.entries))

        reopened = MainWindow([], [], layout_id='2x2', state=saved)
        self.addCleanup(self.close_window, reopened)
        reopened.show()
        self.app.processEvents()
        installed = [dict(id='fixture', version='1.0')]
        with patch.object(reopened.plugins, 'catalog', return_value=installed):
            reopened._startup_update_ready((None, app_offer))
            reopened._startup_plugins_ready((None, [plugin]))
            self.assertIsNone(reopened._update_notice)
            self.assertEqual(reopened.sidebar.notification_button.center.entries, [])
            self.assertEqual(reopened._available_update, app_offer)
            self.assertEqual(reopened._plugin_update_offers, [plugin])
            reopened._startup_update_ready((None, dict(app_offer, revision=2)))
            notice = reopened._update_notice
            self.assertEqual(list(notice._update_rows), ['app'])
            notice.findChild(QPushButton, 'NoticeClose').click()
            reopened._startup_plugins_ready((None, [dict(plugin, version='2.1')]))
            self.assertTrue(notice.isVisible())
            self.assertEqual(list(notice._update_rows), ['fixture'])

    def test_closed_update_notice_can_resume_from_history_without_duplicate_or_lost_progress(self):
        window = self.window([])
        center = window.sidebar.notification_button.center
        start = self.stack.enter_context(patch.object(window.app_updates, 'start_notice_update'))
        restart = self.stack.enter_context(patch.object(window.app_updates, 'restart_updates'))
        self.stack.enter_context(patch.object(sys, 'frozen', True, create=True))
        page = window._get_update_page({})
        offer = {'version': '9.0', 'size': 100}
        window._available_update = offer
        page.offer = offer
        state = dict(received=25, total=100, speed=10, percent=25, phase='downloading')
        page._transfer_progress(state)
        notice = window._update_notice
        entry = center.entries[-1]
        self.assertEqual(entry.action, '下载更新')
        self.assertTrue(entry.unread)
        notice.findChild(QPushButton, 'NoticeClose').click()
        self.app.processEvents()
        self.assertFalse(notice.isVisible())
        self.assertIn(entry, center.entries)
        self.assertFalse(entry.unread)
        center.show()
        self.app.processEvents()
        row = center.rows[entry]
        self.assertEqual(row.action.text(), '下载更新')
        self.assertEqual(row.secondary_action.text(), '查看设置详情')
        with patch.object(window, 'open_settings') as settings:
            row.action.click()
        self.app.processEvents()
        settings.assert_not_called()
        self.assertFalse(center.isVisible())
        self.assertIs(window._update_notice, notice)
        self.assertTrue(notice.isVisible())
        self.assertEqual(center.entries, [entry])
        self.assertEqual(notice._update_rows['app'][1].bar.value(), 25)
        self.assertEqual(page.download_state, state)
        start.assert_not_called()
        with patch.object(window, 'open_settings') as settings:
            center.show()
            self.app.processEvents()
            center.rows[entry].secondary_action.click()
        settings.assert_called_once_with('updates')
        self.assertFalse(center.isVisible())
        start.assert_not_called()
        for phase, text in (('failed', '重试'), ('ready', '重启以应用')):
            start.reset_mock()
            current = dict(state, phase=phase, percent=100 if phase == 'ready' else 25,
                           error='等待服务器传输数据超时，请稍后重试')
            page._transfer_progress(current)
            notice.findChild(QPushButton, 'NoticeClose').click()
            self.assertIn(entry, center.entries)
            center.show()
            self.app.processEvents()
            center.rows[entry].action.click()
            self.app.processEvents()
            self.assertIs(window._update_notice, notice)
            self.assertTrue(notice.isVisible())
            self.assertEqual(notice._update_rows['app'][2].text(), text)
            self.assertEqual(notice._update_rows['app'][2].property('phase'), phase)
            self.assertEqual(page.download_state, current)
            self.assertEqual(center.entries, [entry])
            if phase == 'failed':
                start.assert_called_once_with('app')
            else:
                start.assert_not_called()
            restart.assert_not_called()
        center.show()
        self.app.processEvents()
        center.rows[entry].remove_button.click()
        self.assertNotIn(entry, center.entries)

    def test_plugin_history_download_and_settings_buttons_have_separate_actions(self):
        window = self.window([])
        center = window.sidebar.notification_button.center
        offer = dict(id='fixture', name='测试插件', version='2.0', available=True)
        with patch.object(window, '_unread_app_update', return_value=None), \
                patch.object(window, '_unread_plugin_updates', return_value=[offer]), \
                patch.object(window.app_updates, 'start_notice_update') as start, \
                patch.object(window.app_updates, 'restart_updates') as restart, \
                patch.object(window, 'open_settings') as settings:
            window._show_update_notice()
            entry = center.entries[-1]
            window._update_notice.findChild(QPushButton, 'NoticeClose').click()
            center.show()
            self.app.processEvents()
            row = center.rows[entry]
            self.assertEqual(row.action.text(), '下载更新')
            self.assertEqual(row.secondary_action.text(), '查看设置详情')
            self.assertLessEqual(abs(row.action.geometry().center().y()
                                     - row.secondary_action.geometry().center().y()), 1)
            self.assertFalse(row.action.geometry().intersects(row.secondary_action.geometry()))
            timestamp = row.findChild(QLabel, 'NoticeDescription')
            for button in (row.action, row.secondary_action):
                self.assertTrue(row.rect().contains(button.geometry()))
                self.assertFalse(timestamp.geometry().intersects(button.geometry()))
                self.assertGreaterEqual(button.width(), button.fontMetrics().horizontalAdvance(button.text()) + 16)
            directory = os.environ.get('DDM_UPDATE_PREVIEW')
            if directory:
                Path(directory).mkdir(parents=True, exist_ok=True)
                center.grab().save(str(Path(directory) / 'history-two-actions.png'))
            row.action.click()
            start.assert_called_once_with('fixture')
            settings.assert_not_called()
            restart.assert_not_called()
            self.assertFalse(center.isVisible())
            self.assertTrue(window._update_notice.isVisible())
            center.show()
            self.app.processEvents()
            center.rows[entry].secondary_action.click()
            settings.assert_called_once_with('plugins')
            self.assertEqual(start.call_count, 1)
            restart.assert_not_called()
            self.assertFalse(center.isVisible())
            self.assertEqual(center.entries, [entry])

    def test_single_line_notice_keeps_heading_message_and_action_visible(self):
        owner = QWidget()
        owner.resize(1000, 700)
        owner.show()
        self.addCleanup(owner.close)
        from ddm.online_ui import ResultNotice
        notice = ResultNotice(owner)
        notice.title.setWordWrap(False)
        notice.show_message('已保存录制：example.mp4', on_click=Mock())
        self.assertEqual(notice.text_column.layout().geometry().width(), notice.text_column.width())
        self.app.processEvents()
        self.assertGreaterEqual(notice.category.height(), notice.category.fontMetrics().height())
        self.assertGreaterEqual(notice.title.height(), notice.title.fontMetrics().height())
        self.assertGreater(notice.action.y(), notice.text_column.geometry().bottom())
        self.assertGreaterEqual(notice.height(), notice.layout().totalSizeHint().height())
    def test_recording_file_notices_shorten_paths_and_reflow_on_resize(self):
        room = {'room_id': '1001', 'uname': '主播甲'}
        window = self.window([room])
        filename = '主播甲_' + '很长的录像文件名_' * 18 + '20261020_120000_part002.mp4'
        path = str(Path(tempfile.gettempdir()) / ('深层目录' * 25) / filename)
        for prefix in ('已保存录制', '已保存即时回放', '正在导出录制', '正在导出即时回放'):
            window.recorder._say(prefix + '：' + path, room)
            notice = window._result_notice
            self.assertEqual(notice._file_path, path)
            entry = window.sidebar.notification_button.center.entries[-1]
            self.assertEqual(entry.message, prefix + '：' + filename)
            self.assertEqual(entry.file_path, path)
            with patch('ddm.notification_center.reveal_file') as reveal:
                if prefix.startswith('正在导出'):
                    self.assertIsNone(entry.callback)
                else:
                    entry.callback()
                    reveal.assert_called_once_with(path)
            self.assertIn('1001', notice._avatars)
            self.assertNotIn(str(Path(path).parent), notice.title.text())
            self.assertIn('…', notice.title.text())
            self.assertTrue(notice.title.text().endswith('.mp4'))
            self.assertIn(path, notice.toolTip())
            self.assertFalse(notice.title.wordWrap())
            self.assertGreaterEqual(notice.category.height(), notice.category.fontMetrics().height())
            self.assertGreaterEqual(notice.title.height(), notice.title.fontMetrics().height())
            self.assertEqual(notice.action.text(), '正在导出…' if prefix.startswith('正在导出') else '打开文件位置')
            self.assertGreaterEqual(notice.height(), 76)
            for width in (320, 1000):
                window.resize(width, 700)
                self.app.processEvents()
                self.assertLessEqual(notice.width(), min(480, window.width() - 32))
                self.assertGreaterEqual(notice.height(), 76)
                self.assertLessEqual(notice.title.fontMetrics().horizontalAdvance(notice.title.text()),
                                     notice.title.width())
            notice.dismiss(animate=False)
        window.recorder._say('已保存录制：' + str(Path(tempfile.gettempdir()) / 'short.mp4'), room)
        self.assertEqual(window._result_notice.title.text(), '已保存录制：short.mp4')
        window.recorder._say('导出失败；原始分段仍保留在 .ddm-parts：错误目录', room)
        self.assertEqual(window._result_notice._file_path, '')
        self.assertIn('错误目录', window._result_notice.title.text())

    def test_recording_start_waits_for_encoder_and_announces_only_once(self):
        from concurrent.futures import Future
        from ddm import recording
        for codec, ready_via in (('copy', 'poll'), ('h264', 'poll'), ('h264', 'resolved')):
            with self.subTest(codec=codec, ready_via=ready_via), tempfile.TemporaryDirectory() as directory:
                window = self.window([{'room_id': '1001', 'uname': '主播甲', 'live': True}])
                tile = window.wall.tiles[0]
                tile.stream_url, tile.stream_headers = 'synthetic://stream', {}
                manager = window.recorder
                manager.settings.update(recording_dir=directory, recording_codec=codec)
                future = Future()
                process = Mock()
                process.poll.return_value = None
                messages = []
                manager.notice.connect(messages.append)
                try:
                    with patch.object(recording, 'ffmpeg_path', return_value='synthetic-ffmpeg'), \
                            patch.object(recording, 'resolve_encoder_async', return_value=future), \
                            patch.object(recording, 'segment_args', return_value=[]), \
                            patch.object(recording.subprocess, 'Popen', return_value=process), \
                            patch.object(recording, '_adopt_process'), \
                            patch.object(manager, '_free_enough', return_value=True), \
                            patch.object(manager, '_check_space'):
                        self.assertTrue(manager.start(tile, recording=True))
                        if codec == 'h264':
                            self.assertEqual(messages, [], 'Encoder probing is not a started recording')
                            future.set_result(('libx264', [], 'CPU'))
                            if ready_via == 'resolved':
                                manager.on_resolved(tile)
                            else:
                                manager._poll()
                        manager._poll()
                        self.assertEqual(messages, ['主播甲 开始录制'])
                        center = window.sidebar.notification_button.center
                        folder = Path(directory).resolve()
                        self.assertEqual([entry.message for entry in center.entries],
                                         [f'主播甲 开始录制，保存到 {folder}'])
                        self.assertEqual(len(window._notices), 1)
                        self.assertEqual(window._result_notice.action.text(), '打开文件夹')
                        with patch('PySide6.QtGui.QDesktopServices.openUrl', return_value=True) as opened:
                            center.entries[0].callback()
                            self.assertEqual(Path(opened.call_args.args[0].toLocalFile()), folder)
                        session = manager.sessions[tile]
                        session.close_chunk()
                        session.retry_at = 0.001
                        manager._poll()
                        self.assertEqual(messages, ['主播甲 开始录制', '主播甲 重新连接录制流'])
                finally:
                    manager.sessions.clear()
                    manager.timer.stop()

    def test_interrupted_recordings_show_once_after_window_opens(self):
        from ddm.recording_history import RecordingHistory
        from ddm.recording_history_page import RecordingHistoryPage
        from ddm.recording_session import _Session
        from selfcheck_recording import FakeTile
        folder = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        path = folder / 'history.json'
        data = RecordingHistory(path)
        for room_id in ('101', '102'):
            session = _Session(FakeTile('主播', room_id, 'local'), {}, True, folder)
            session.active_pattern = folder / '主播_1700000000000000000_1_%05d.mp4'
            data.track(session)
        data.start_failed({'room_id': '103'}, '未开始录制')
        data.close()
        with patch('ddm.recording.RecordingHistory', side_effect=lambda _: RecordingHistory(path)):
            window = self.window([])
        self.wait_for_events(100)
        notice = window._result_notice
        self.assertTrue(notice.isVisible())
        self.assertEqual(notice.action.text(), '查看录制历史')
        center = window.sidebar.notification_button.center
        self.assertIn('2 条录制异常', center.entries[-1].message)
        self.assertEqual(center.entries[-1].kind, 'warning')
        dialog = window._create_settings_dialog()
        dialog.show()
        with patch.object(window, '_local_settings_dialog', dialog, create=True):
            QTest.mouseClick(notice.action, Qt.LeftButton)
            self.wait_for_events(100)
            self.assertEqual(dialog.nav.currentRow(), dialog.PAGE_INDEX['recording'])
            history = dialog.recording_page.history_page
            self.assertIsInstance(history, RecordingHistoryPage)
            self.assertTrue(history.isVisible() and not history.isWindow())
            self.assertEqual(history._current()['room_id'], '102')
            history.back_button.click()
            self.assertFalse(history.isVisible())
            center.entries[-1].callback()
            self.assertTrue(history.isVisible())
        dialog.reject()
        window.hide()
        window.show()
        self.wait_for_events(100)
        self.assertEqual(sum('录制异常' in entry.message for entry in center.entries), 1)
        self.assertFalse(window.recorder.history.startup_ids)

    def test_recording_status_has_no_unrelated_browser_action(self):
        room = {'room_id': '1001', 'uname': '主播甲'}
        window = self.window([room])
        with patch.object(window, '_open_room_browser') as browser:
            for message in ('主播甲 开始录制', '主播甲 没有可导出的录制分段'):
                window.recorder._say(message, room)
                notice = window._result_notice
                self.assertTrue(notice.action.isHidden())
                self.assertIsNone(notice._on_click)
                self.assertIsNone(window.sidebar.notification_button.center.entries[-1].callback)
                QTest.mouseClick(notice.title, Qt.LeftButton)
            browser.assert_not_called()

    def test_fullscreen_notice_switch_keeps_history_without_popup(self):
        window = self.window([{'room_id': '1001'}])
        window._fullscreen_tile = window.wall.tiles[0]
        window.settings['notice_hide_fullscreen'] = True
        window._show_notice('全屏提示')
        self.assertFalse(getattr(window, '_notices', []))
        center = window.sidebar.notification_button.center
        self.assertEqual(center.entries[-1].message, '全屏提示')
        with patch.object(window, '_unread_app_update', return_value={'version': 'test'}), \
                patch.object(window, '_unread_plugin_updates', return_value=[]):
            window._show_update_notice()
            self.assertFalse(window._update_notice.isVisible())
            self.assertEqual(center.entries[-1].kind, 'update')
        window.settings['notice_hide_fullscreen'] = False
        window._show_notice('全屏允许提示')
        self.assertTrue(window._result_notice.isVisible())
        window._result_notice.dismiss(animate=False)
        window.settings['notice_hide_fullscreen'] = True
        window._fullscreen_tile = None
        window._show_notice('窗口提示')
        self.assertTrue(window._result_notice.isVisible())

    def test_fullscreen_notice_stays_above_video_when_bar_hides(self):
        if self.app.platformName() != 'windows':
            self.skipTest('Requires Windows native window ownership and Z order')
        import ctypes
        from ctypes import wintypes

        window = self.window([{'room_id': '1001'}], offscreen=True)
        window.setAttribute(Qt.WA_ShowWithoutActivating)
        window.settings['notice_hide_fullscreen'] = False
        window.settings['notice_persist_warning'] = False
        tile = window.wall.tiles[0]
        window._show_notice('进入全屏前的提示', kind='warning')
        previous = window._result_notice
        enter = window._fullscreen_presentation.enter
        with patch.object(window, '_upgrade_fullscreen_quality'), \
                patch.object(window._fullscreen_presentation, 'enter',
                             side_effect=lambda target: enter(target, QRect(-9000, -9000, 900, 600))):
            window._on_fullscreen(tile)
        window._fullscreen_cursor.stop()
        self.addCleanup(window._exit_fullscreen)

        action = Mock()
        window._show_notice('发送未成功，请稍后重试', kind='warning', on_click=action)
        warning = window._result_notice
        tile.set_fullscreen_controls_hidden(True)
        tile.raise_()
        self.app.processEvents()
        self.assertTrue(tile.bottom.isHidden())
        self.assertTrue(warning.isVisible())
        self.assertTrue(warning.timer.isActive())
        self.assertEqual(warning.timer.interval(), 6000)
        self.assertTrue(previous.timer.isActive())
        get_window = ctypes.windll.user32.GetWindow
        get_window.argtypes = (wintypes.HWND, wintypes.UINT)
        get_window.restype = wintypes.HWND
        warning_handle = int(warning.winId())
        handle = get_window(int(tile.winId()), 3)  # GW_HWNDPREV
        while handle and handle != warning_handle:
            handle = get_window(handle, 3)
        self.assertEqual(handle, warning_handle, 'Fullscreen tile covered the still-active warning')
        self.assertEqual(get_window(warning_handle, 4), int(tile.winId()))  # GW_OWNER
        self.assertEqual(get_window(int(previous.winId()), 4), int(tile.winId()))
        self.assertIs(warning.windowHandle().transientParent(), tile.windowHandle())
        self.assertIs(previous.windowHandle().transientParent(), tile.windowHandle())
        self.assertGreaterEqual(previous.y(), tile.mapToGlobal(tile.stream_badge.geometry().bottomLeft()).y())
        self.assertGreater(warning.y(), previous.geometry().bottom())

        QTest.mouseClick(warning.action, Qt.LeftButton)
        action.assert_called_once_with()
        window._exit_fullscreen()
        self.assertIs(previous.windowHandle().transientParent(), window.windowHandle())
        self.assertEqual(get_window(int(previous.winId()), 4), int(window.winId()))
        self.assertTrue(previous.timer.isActive())
        previous.timer.timeout.emit()
        self.assertFalse(previous.isVisible())
        center = window.sidebar.notification_button.center
        self.assertIn('进入全屏前的提示', [entry.message for entry in center.entries])

    def test_export_updates_one_card_and_history_entry_per_file(self):
        room = {'room_id': '1001', 'uname': '主播甲'}
        window = self.window([room])
        center = window.sidebar.notification_button.center
        cards = []
        for label, path in (('录制', '/synthetic/record.mp4'), ('即时回放', '/synthetic/replay.mp4')):
            window.recorder._say('正在导出' + label + '：' + path, room)
            card = window._result_notice
            cards.append(card)
            self.assertFalse(card.action.isEnabled())
            self.assertFalse(card.timer.isActive(), 'Export card must survive long exports')
        entries = list(center.entries)
        center.show()
        self.app.processEvents()
        for index, (label, path) in enumerate((('录制', '/synthetic/record.mp4'), ('即时回放', '/synthetic/replay.mp4'))):
            window.recorder._say('已保存' + label + '：' + path, room)
            self.assertIs(window._result_notice, cards[index])
            self.assertIs(center.entries[index], entries[index])
            self.assertEqual(cards[index].category.text(), '已完成')
            self.assertTrue(cards[index].action.isEnabled())
            self.assertEqual(cards[index].action.text(), '打开文件位置')
            self.assertTrue(cards[index].timer.isActive())
            self.assertEqual(center.rows[entries[index]].message.text(), '已保存' + label + '：' + Path(path).name)
            self.assertEqual(center.rows[entries[index]].toolTip(), path)
        self.assertEqual(len(window._notices), 2)
        self.assertEqual(len(center.entries), 2)
        center.hide()

    def test_export_failure_updates_pending_card_and_dismissed_export_can_complete(self):
        room = {'room_id': '1001'}
        window = self.window([room])
        path = Path('/synthetic/failed.mp4')
        window.recorder._say('正在导出录制：' + str(path), room)
        card = window._result_notice
        process = Mock(returncode=1)
        process.poll.return_value = 1
        window.recorder.exports.append((process, path, [], True))
        window.recorder._export_rooms[path] = room
        window.recorder._poll()
        self.assertIs(window._result_notice, card)
        self.assertEqual(card.category.text(), '导出失败')
        self.assertIn('原始分段保留', card.title.text())
        self.assertTrue(card.timer.isActive())
        card.dismiss(animate=False, handled=True)
        window.recorder._say('已保存录制：' + str(path), room)
        self.assertEqual(len(window._notices), 1)
        self.assertEqual(window._result_notice.category.text(), '已完成')
        self.assertEqual(len(window.sidebar.notification_button.center.entries), 1)

    def test_recording_file_click_and_context_copy_use_full_path(self):
        window = self.window([{'room_id': '1001', 'uname': '主播甲'}])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '中文 name, & test.mp4'
            path.touch()
            window.recorder._say('已保存录制：' + str(path), {'room_id': '1001'})
            notice = window._result_notice
            with patch('ddm.online_ui.subprocess.Popen') as reveal, \
                    patch('ddm.online_ui.sys.platform', 'win32'), \
                    patch.object(window, '_open_room_browser') as browser:
                QTest.mouseClick(notice.title, Qt.LeftButton)
                reveal.assert_called_once_with(['explorer.exe', '/select,', str(path)])
                browser.assert_not_called()
                self.assertFalse(notice.isVisible())
            window.recorder._say('已保存录制：' + str(path), {'room_id': '1001'})
            notice = window._result_notice
            original_clipboard = self.app.clipboard().text()
            self.addCleanup(self.app.clipboard().setText, original_clipboard)
            def select_copy(menu, point):
                actions = menu.actions()
                self.assertEqual([action.text() for action in actions], ['打开文件位置', '复制完整路径'])
                actions[1].trigger()
            menu = QMenu(notice)
            with patch('ddm.online_ui.QMenu', return_value=menu), \
                    patch.object(menu, 'exec', side_effect=lambda point: select_copy(menu, point)) as context:
                point = notice.rect().center()
                event = QContextMenuEvent(QContextMenuEvent.Mouse, point, notice.mapToGlobal(point))
                self.assertTrue(notice.isEnabled())
                self.assertEqual(notice.contextMenuPolicy(), Qt.DefaultContextMenu)
                self.assertEqual(notice._file_path, str(path))
                self.app.sendEvent(notice, event)
                context.assert_called_once()
            self.assertEqual(self.app.clipboard().text(), str(path))
            self.assertTrue(notice.isVisible())
            self.assertTrue(notice.timer.isActive())
            path.unlink()
            with patch('ddm.online_ui.QDesktopServices.openUrl', return_value=True) as folder:
                notice._open_file_location()
                self.assertEqual(Path(folder.call_args.args[0].toLocalFile()), path.parent)

    def test_recording_reconnect_progress_updates_one_notice_per_room(self):
        room = {'room_id': '1001', 'uname': '主播甲'}
        other = {'room_id': '1002', 'uname': '主播乙'}
        window = self.window([room, other])
        messages = ('开始录制', '已录制 60 分钟，正在保存分段', '正在重新获取录制地址',
                    '分段已保存，正在获取新录制地址', '取到新流，继续录制')
        notice = None
        for text in messages:
            window.recorder._say('主播甲 ' + text, room)
            if notice is None:
                notice = window._result_notice
            self.assertIs(window._result_notice, notice)
        center = window.sidebar.notification_button.center
        self.assertEqual(len(center.entries), 1)
        self.assertEqual(center.entries[0].message, '主播甲 取到新流，继续录制')
        window.recorder._say('主播乙 正在重新获取录制地址', other)
        self.assertEqual(len(center.entries), 2)
        window.recorder._say('主播甲 的 FFmpeg 意外退出（3436169992）；详见 .ddm-parts 日志', room)
        self.assertEqual(center.entries[0].kind, 'warning')
        window.recorder._say('主播甲 等待 3 秒续录', room)
        window.recorder._say('主播甲 正在重新获取录制地址', room)
        window.recorder._say('主播甲 取到新流，继续录制', room)
        self.assertEqual(len(center.entries), 2)
        window.recorder._say('正在导出录制：/synthetic/record.mkv', room)
        self.assertEqual(len(center.entries), 3)
        window.recorder._say('已保存录制：/synthetic/record.mkv', room)
        self.assertEqual(len(center.entries), 3)

    def test_room_notices_include_room_and_update_all_avatars(self):
        room = {'room_id': '1001', 'uname': '主播甲'}
        window = self.window([room])
        window.recorder._say('主播甲 开始录制', room)
        recording = window._result_notice
        self.assertIn('1001', recording._avatars)
        window._show_notice('房间提示', rooms=[room])
        sending = window._result_notice
        self.assertIn('1001', sending._avatars)
        with patch.object(recording, 'set_room_avatar') as first, \
                patch.object(sending, 'set_room_avatar') as second:
            pixmap = QPixmap(32, 32)
            pixmap.fill(QColor('#00a1d6'))
            window._on_room_avatar('1001', pixmap)
            first.assert_called_once_with('1001', pixmap)
            second.assert_called_once_with('1001', pixmap)

    def test_notification_settings_defaults_save_and_reset(self):
        from ddm.dialogs import SettingsDialog
        from ddm.config import DEFAULT_SETTINGS
        dialog = SettingsDialog(DEFAULT_SETTINGS, {}, preview=True)
        self.addCleanup(dialog.close)
        page = dialog.notification_page
        self.assertTrue(page.values()['notice_persist_updates'])
        self.assertTrue(page.values()['notice_persist_pinned_live'])
        self.assertFalse(page.values()['notice_persist_live'])
        page._checks['notice_persist_warning'].setChecked(True)
        page._checks['live_alert'].setChecked(False)
        self.assertTrue(dialog.settings()['notice_persist_warning'])
        self.assertFalse(dialog.settings()['live_alert'])
        page.reset()
        self.assertFalse(page.values()['notice_persist_warning'])
        self.assertTrue(page.values()['live_alert'])

    def test_notifications_stack_reflow_close_and_jump_independently(self):
        owner = QWidget()
        owner.resize(1000, 700)
        owner.show()
        self.addCleanup(owner.close)
        activated = Mock()
        update = UpdateNotice(owner)
        update.activated.connect(activated)
        update.show_offer({'version': 'test'}, persistent=True)
        show_result(owner, '持续提示', persistent=True, on_click=activated)
        first = owner._result_notice
        show_result(owner, '普通提示')
        second = owner._result_notice
        self.app.processEvents()
        self.assertEqual(len(owner._notices), 3)
        self.assertFalse(update.timer.isActive())
        self.assertFalse(first.timer.isActive())
        self.assertTrue(second.timer.isActive())
        self.assertGreater(first.y(), update.y() + update.height())
        self.assertGreater(second.y(), first.y() + first.height())
        before = second.y()
        first.findChild(QPushButton, 'NoticeClose').click()
        self.assertLess(second.y(), before)
        activated.assert_not_called()
        self.assertTrue(second.isVisible())
        QTest.mouseClick(update.title, Qt.LeftButton)
        activated.assert_called_once()
        self.assertEqual(len(owner._notices), 1)

    def test_pinned_live_policy_and_room_navigation(self):
        window = self.window([{'room_id': '1001', 'uname': '主播甲', 'live': False},
                              {'room_id': '1002', 'uname': '主播乙', 'live': False}])
        window.sidebar.apply_pins(['1001'])
        for tile in window.wall.tiles:
            tile.set_room(None)
        window.start_tile.reset_mock()
        with patch.object(window, '_open_room_browser') as browser:
            window._show_notice('甲开播了', rooms=[{'room_id': '1001'}], kind='live')
            notice = window._result_notice
            self.assertFalse(notice.timer.isActive())
            QTest.mouseClick(notice.title, Qt.LeftButton)
            browser.assert_not_called()
            self.assertIsNotNone(window._tile_of('1001'))
            window.start_tile.assert_called_once()
        window._show_notice('乙开播了', rooms=[{'room_id': '1002'}], kind='live')
        self.assertTrue(window._result_notice.timer.isActive())
        window.settings['notice_persist_warning'] = True
        window._show_notice('警告', kind='warning')
        self.assertFalse(window._result_notice.timer.isActive())

    def test_live_notices_follow_active_workspace_room_action(self):
        from ddm.plugins import PluginContext

        window = self.window([{'room_id': str(index), 'live': False} for index in range(1, 5)])
        add_rooms = Mock()
        workspace = QWidget(window._content)
        workspace.workspace_room_action = lambda: ('添加二路', add_rooms)
        context = PluginContext(window.plugins, 'room-action-fixture')
        room = {'room_id': '999', 'uname': '通知测试', 'live': True}
        window._show_notice('主播开播了', rooms=[room], kind='live')
        toast = window._result_notice
        self.assertEqual(toast.action.text(), '替换')
        self.assertTrue(context.show_workspace(workspace))
        self.assertEqual(toast.action.text(), '添加二路')
        QTest.mouseClick(toast.action, Qt.LeftButton)
        self.assertEqual(add_rooms.call_args.args[0][0]['room_id'], '999')
        self.assertIsNone(window.room_placement.replacement)

        next_room = {'room_id': '1000', 'live': True}
        window._show_notice('另一个主播开播了', rooms=[next_room], kind='live')
        self.assertEqual(window._result_notice.action.text(), '添加二路')
        center = window.sidebar.notification_button.center
        center.show()
        self.app.processEvents()
        entry = center.entries[-1]
        self.assertEqual(center.rows[entry].action.text(), '添加二路')
        QTest.mouseClick(center.rows[entry].action, Qt.LeftButton)
        self.assertEqual(add_rooms.call_args.args[0][0]['room_id'], '1000')
        self.assertEqual(add_rooms.call_count, 2)
        self.assertIsNone(window.room_placement.replacement)

        workspace.close()
        self.app.processEvents()
        self.assertEqual(center.rows[entry].action.text(), '替换')
        self.assertEqual([tile.room['room_id'] for tile in window.wall.tiles], ['1', '2', '3', '4'])

    def hover_live_replacement(self, window, widget, point=None):
        from PySide6.QtGui import QMouseEvent
        point = point if point is not None else widget.rect().center()
        self.app.sendEvent(widget, QMouseEvent(QEvent.MouseMove, point, widget.mapToGlobal(point),
                                                Qt.NoButton, Qt.NoButton, Qt.NoModifier))
        self.assertIsNotNone(window.wall.snap_grid.guide)
        return window.wall.snap_grid.guide

    def test_live_notice_selects_one_replacement_without_expanding_full_wall(self):
        window = self.window([{'room_id': str(index), 'live': False} for index in range(1, 5)])
        original = [dict(tile.room) for tile in window.wall.tiles]
        with patch.object(window.wall, 'add_room') as add, \
                patch.object(window, '_open_room_browser') as browser:
            window._show_notice('新主播开播了', rooms=[{'room_id': '999'}], kind='live')
            notice = window._result_notice
            self.assertEqual(notice.action.text(), '替换')
            QTest.mouseClick(notice.title, Qt.LeftButton)
            self.assertFalse(notice.isVisible())
            self.assertEqual([tile.room for tile in window.wall.tiles], original)
            target = window.wall.tiles[2]
            guide = self.hover_live_replacement(window, window.wall.tiles[0].video)
            self.assertTrue(guide.isVisible())
            self.assertEqual(guide.target, window.wall.tiles[0].geometry())
            self.hover_live_replacement(window, target.video)
            self.assertEqual(guide.target, target.geometry())
            self.assertEqual(guide.action, 'replace')
            self.assertEqual(guide.accessibleName(), '替换直播间')
            self.assertTrue(guide.testAttribute(Qt.WA_TransparentForMouseEvents))
            self.assertEqual([tile.room for tile in window.wall.tiles], original)
            window.start_tile.reset_mock()
            with patch.object(window, '_room_dict', side_effect=AssertionError('No network lookup')), \
                    patch.object(window.recorder, 'stop') as stop:
                QTest.mouseClick(target.video, Qt.LeftButton, pos=target.video.rect().center())
                self.app.processEvents()
                stop.assert_called_once_with(target)
            self.assertEqual(target.room['room_id'], '999')
            self.assertFalse(guide.isVisible())
            self.assertEqual([tile.room['room_id'] for tile in window.wall.tiles], ['1', '2', '999', '4'])
            window.start_tile.assert_called_once_with(target)
            self.assertFalse(window.room_placement.replacement.replacement_rooms)
            add.assert_not_called()
            browser.assert_not_called()

    def test_live_replacement_accepts_window_dispatch_before_widget_events(self):
        window = self.window([{'room_id': str(index), 'live': False} for index in range(1, 5)],
                             offscreen=True)
        window.settings['close_behavior'] = 'exit'
        target = window.wall.tiles[2]
        window._place_live_notice_rooms([{'room_id': '999'}])
        # The offline fixture skips player startup, which normally creates the native surface.
        target.video.winId()
        handle = target.video.windowHandle()
        self.assertIsNotNone(handle)
        guide = self.hover_live_replacement(window, target.video)
        self.assertTrue(guide.isVisible())
        self.assertEqual(guide.target, target.geometry())
        with patch.object(window.recorder, 'stop') as stop:
            # Real Windows clicks visit QWidgetWindow before Qt dispatches to QWidget.
            QTest.mouseClick(handle, Qt.LeftButton, pos=target.video.rect().center())
            self.app.processEvents()
            self.assertEqual(target.room['room_id'], '999')
            stop.assert_called_once_with(target)
        self.assertFalse(guide.isVisible())
        self.assertFalse(window.room_placement.replacement.replacement_rooms)
        self.assertIsNone(QApplication.overrideCursor())

    def test_live_notice_places_room_in_clicked_custom_grid_vacancy(self):
        from ddm import layouts, snap_grid

        for base, size in (('custom_grid9', 3), ('custom_grid16', 4)):
            with self.subTest(base=base):
                window = self.window([{'room_id': '1', 'live': False}], offscreen=True)
                window.layout_presets.select_builtin(base)
                wall = window.wall
                units = snap_grid.geometry(size, layouts.even_cells(size, size),
                                           wall._corner_area(), wall.grid.spacing())
                wall.snap_grid.add_danmaku(units[1].center())
                panel = next(iter(wall.pane_danmaku.panels.values()))
                target = units[size + 1].center()
                window._show_notice('新主播开播了', rooms=[{'room_id': '999', 'live': True}], kind='live')
                button = window.sidebar.notification_button
                button.click()
                center = button.center
                entry = next(entry for entry in center.entries if entry.kind == 'live')
                action = center.rows[entry].action
                self.assertEqual(action.text(), '替换')
                QTest.mouseClick(action, Qt.LeftButton)
                self.assertFalse(center.isVisible())
                selection = window.room_placement.replacement
                self.assertTrue(selection.replacement_rooms)
                guide = self.hover_live_replacement(window, wall, target)
                self.assertTrue(guide.isVisible())
                self.assertEqual((guide.action, guide.target), ('move', units[size + 1]))
                self.hover_live_replacement(window, panel)
                self.assertFalse(guide.isVisible())
                QTest.mouseClick(panel, Qt.LeftButton, pos=panel.rect().center())
                QTest.mousePress(wall, Qt.LeftButton, pos=units[2].center())
                self.hover_live_replacement(window, wall, target)
                self.assertFalse(guide.isVisible())
                QTest.mouseRelease(wall, Qt.LeftButton, pos=target)
                self.app.processEvents()
                self.assertIsNone(window._tile_of('999'))
                self.assertTrue(selection.replacement_rooms)

                window.start_tile.reset_mock()
                with patch.object(window, '_room_dict', side_effect=AssertionError('No network lookup')):
                    QTest.mouseClick(wall, Qt.LeftButton, pos=target)
                    self.app.processEvents()
                added = window._tile_of('999')
                self.assertIsNotNone(added)
                self.assertTrue(added.isVisible())
                self.assertEqual(added.geometry(), units[size + 1])
                self.assertTrue(window._tile_of('1').isVisible())
                self.assertEqual(added.state_control.pending_grid_aspect, base)
                window.start_tile.assert_called_once_with(added)
                self.assertFalse(selection.replacement_rooms)
                self.assertIsNone(QApplication.overrideCursor())

                window._place_live_notice_rooms([{'room_id': '998'}])
                window.settings['show_custom_grid_drag_dashes'] = False
                self.hover_live_replacement(window, added.video)
                self.assertTrue(guide.isVisible())
                self.assertEqual((guide.units, guide.action, guide.target), ((), 'replace', added.geometry()))
                QTest.mouseClick(added.video, Qt.LeftButton, pos=added.video.rect().center())
                self.app.processEvents()
                self.assertFalse(guide.isVisible())
                self.assertIs(window._tile_of('998'), added)
                self.assertEqual(added.geometry(), units[size + 1])

    @unittest.skipUnless(sys.platform == 'win32', 'Windows click diagnostics')
    def test_live_replacement_trace_preserves_window_dispatch(self):
        from ddm.wall_replacement import WallReplacement
        from dev.diagnose_wall_replacement import ReplacementTrace
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            for name in ('place', 'cancel_replacement', 'eventFilter'):
                stack.enter_context(patch.object(WallReplacement, name, getattr(WallReplacement, name)))
            trace = ReplacementTrace(Path(directory) / 'replacement.jsonl')
            trace.install()
            self.test_live_replacement_accepts_window_dispatch_before_widget_events()
            rows = [json.loads(line) for line in trace.path.read_text().splitlines()]
            releases = [rows[index + 1] for index, row in enumerate(rows[:-1])
                        if row['stage'] == 'qt:before' and row.get('watched') == 'QWindow'
                        and row['event'] == 'MouseButtonRelease' and row['hasPressed']]
            self.assertTrue(releases)
            self.assertTrue(all(not row['consumed'] and row['hasPressed'] for row in releases))
            self.assertFalse(trace.timer.isActive())

    def test_live_replacement_can_cancel_and_does_not_accept_sidebar_clicks(self):
        window = self.window([{'room_id': str(index), 'live': False} for index in range(1, 5)])
        original = [dict(tile.room) for tile in window.wall.tiles]
        window._place_live_notice_rooms([{'room_id': '999'}])
        selection = window.room_placement.replacement
        guide = self.hover_live_replacement(window, window.wall.tiles[0].video)
        self.assertTrue(guide.isVisible())
        self.hover_live_replacement(window, window.sidebar)
        self.assertFalse(guide.isVisible())
        window.sidebar.roomSelected.emit(window.sidebar.items()[0].room)
        self.assertTrue(selection.replacement_rooms)
        self.hover_live_replacement(window, window.wall.tiles[1].video)
        self.app.sendEvent(window.wall, QEvent(QEvent.Leave))
        self.assertFalse(guide.isVisible())
        self.hover_live_replacement(window, window.wall.tiles[1].video)
        QTest.keyClick(window, Qt.Key_Escape)
        self.assertFalse(guide.isVisible())
        self.assertFalse(selection.replacement_rooms)
        self.assertEqual([tile.room for tile in window.wall.tiles], original)
        self.assertIsNone(QApplication.overrideCursor())
        window._place_live_notice_rooms([{'room_id': '998'}])
        self.hover_live_replacement(window, window.wall.tiles[0].video)
        window.hide()
        self.assertFalse(guide.isVisible())
        self.assertFalse(selection.replacement_rooms)
        self.assertIsNone(QApplication.overrideCursor())

    def test_live_notice_uses_visible_empty_slot_before_replacement_and_skips_duplicates(self):
        window = self.window([{'room_id': str(index), 'live': False} for index in range(1, 5)])
        window.wall.tiles[1].set_room(None)
        window._show_notice('开播了', rooms=[{'room_id': '999'}], kind='live')
        self.assertEqual(window._result_notice.action.text(), '放入画面墙')
        window._place_live_notice_rooms([{'room_id': '999'}, {'room_id': '999'}])
        self.assertEqual(window.wall.tiles[1].room['room_id'], '999')
        self.assertFalse(window.room_placement.replacement.replacement_rooms)
        window.wall.set_layout('1x1')
        window.wall.tiles[-1].set_room(None)
        window._place_live_notice_rooms([{'room_id': '998'}])
        self.assertTrue(window.room_placement.replacement.replacement_rooms)
        window.room_placement.replacement.cancel_replacement()

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(theme.qss())

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.fixture_plugins = self.stack.enter_context(
            tempfile.TemporaryDirectory(prefix='ddm-window-plugins-'))
        self.stack.enter_context(patch('ddm.plugins.DEFAULT_PLUGINS_DIR', self.fixture_plugins))
        for method in ('_start_startup_tiles', 'start_tile', 'refresh_status', 'refresh_stats', 'refresh_account',
                       'sync_danmaku', 'load_avatars_for', 'load_room_avatars',
                       'load_cached_covers', 'load_cached_avatars', '_start_avatar_loader',
                       '_check_startup_update'):
            self.stack.enter_context(patch.object(MainWindow, method))
        self.stack.enter_context(patch.object(motion, 'enabled', return_value=False))
        self.stack.enter_context(patch('ddm.images.load_room_avatar', return_value=None))
        self.stack.enter_context(patch('ddm.images.load_cached_avatar', return_value=None))

    def window(self, rooms, *, offscreen=False, layout_id='2x2'):
        window = MainWindow([dict(room) for room in rooms], [dict(room) for room in rooms],
                            layout_id=layout_id, state={'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
        window.resize(1000, 700)
        if offscreen:
            window.move(-10000, -10000)
        window.show()
        self.app.processEvents()
        self.addCleanup(self.close_window, window)
        return window

    def close_window(self, window):
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_fixture_closes_without_interactive_prompt_when_tray_is_available(self):
        window = self.window([])
        with patch.object(window._tray, 'available', return_value=True), \
                patch('ddm.system_tray.CloseWindowDialog') as prompt:
            window.close()
        prompt.assert_not_called()
        self.assertTrue(window._closing)

    def wait_for_events(self, milliseconds):
        # Qt Quick render callbacks need the GIL while the GUI waits.
        from dev.selfcheck_mpv import pump
        pump(self.app, milliseconds / 1000)

    def test_fixture_wait_delivers_worker_callback_before_return(self):
        import threading
        from PySide6.QtCore import QTimer

        delivered = []

        def post():
            QTimer.singleShot(0, self.app, lambda: delivered.append(threading.get_ident()))

        worker = threading.Timer(0.04, post)
        worker.start()
        try:
            self.wait_for_events(300)
            self.assertEqual(delivered, [threading.get_ident()])
        finally:
            worker.join(timeout=1)

    def test_fixture_cleanup_keeps_other_theme_listeners(self):
        listener = Mock()
        connection = theme.signals().changed.connect(listener)
        try:
            self.window([])
            self.assertTrue(self.doCleanups())
            listener.reset_mock()
            theme.signals().changed.emit('dark')
            listener.assert_called_once_with('dark')
        finally:
            QObject.disconnect(connection)

    def test_fixture_uses_empty_plugins_directory(self):
        window = self.window([])
        self.assertEqual(window.plugins.plugins_dir, self.fixture_plugins)
        self.assertEqual(list(Path(self.fixture_plugins).iterdir()), [])

    def status(self, live, **values):
        return dict(live=live, viewers='', title='', uname='', face='', **values)

    def test_unknown_bili_drop_reuses_poll_and_retries_missing_status(self):
        from ddm.bili import StatusPoller
        from ddm.room_configuration import build_rooms

        rooms, _ = build_rooms({'rooms': ['1001', '1002']})
        window = self.window(rooms, offscreen=True)
        first, second = window.wall.tiles[:2]
        for tile in (first, second):
            window._clear_tile_room(tile)
        window.refresh_status.side_effect = lambda **kw: window.room_status.refresh_status(StatusPoller, **kw)
        with patch.object(StatusPoller, 'start') as start, patch.object(StatusPoller, 'isRunning', return_value=True):
            window.room_placement.drop_room(first, '1001')
            self.assertEqual(first.cover.text(), '正在查询开播状态')
            window.room_placement.drop_room(second, '1002')
            window.room_placement.drop_room(first, '1001')
            start.assert_called_once()
            self.assertFalse(window._refresh_queued)
            window.start_tile.assert_not_called()
            poller = window._poller
            poller.updated.emit({'1002': self.status(False)})
            poller.failed.emit('partial response')
            poller.status_ready.emit()
            self.assertIn('刷新重试', first.cover.text())
            self.assertEqual(second._status_text, '未开播')
            self.assertFalse(first.room['live_known'])
            poller.finished.emit()
            first.reload_button.click()
            self.assertEqual(first.cover.text(), '正在查询开播状态')
            self.assertEqual(start.call_count, 2)
            retry = window._poller
            retry.updated.emit({'1001': dict(self.status(True), uname='Fixture')})
            retry.status_ready.emit()
            retry.finished.emit()
            self.assertEqual(first.room['uname'], 'Fixture')
            window.start_tile.assert_called_once_with(first)

    def test_follow_hiding_is_temporary_but_restart_keeps_the_column_width(self):
        window = self.window([], offscreen=True)
        sidebar = window.sidebar
        for collapsed in (False, True):
            with self.subTest(collapsed=collapsed):
                sidebar.set_collapsed(collapsed, animate=False)
                width = sidebar.width()
                wall_width = window.wall.width()
                sidebar.navigation.follow_button.click()
                self.assertTrue(sidebar._column.isHidden())
                self.assertEqual(window.wall.width(), wall_width + width - sidebar.width())
                state = json.loads(json.dumps(window.current_state()))
                self.assertEqual(state['ui']['sidebar_collapsed'], collapsed)
                restored = MainWindow([], [], state=state)
                self.addCleanup(self.close_window, restored)
                restored.show()
                self.app.processEvents()
                self.assertFalse(restored.sidebar._column.isHidden())
                self.assertTrue(restored.sidebar.scroll.isVisible())
                self.assertEqual(restored.sidebar.search.isVisible(), not collapsed)
                self.assertEqual(restored.sidebar.collapsed, collapsed)
                self.assertEqual(restored.sidebar.width(), width)
                self.assertTrue(restored.sidebar.navigation.follow_button.property('dockActive'))
                sidebar.navigation.follow_button.click()

    def test_sidebar_icon_order_saves_and_restores_independent_groups(self):
        from ddm.plugins import PluginContext
        from PySide6.QtWidgets import QToolButton
        window = self.window([])
        window.settings['close_behavior'] = 'exit'
        nav = window.sidebar.navigation
        context = PluginContext(window.plugins, 'order-fixture')
        for priority, key in enumerate(('first', 'second', 'third', 'fourth', 'fifth', 'sixth')):
            button = QToolButton()
            button.setText(key)
            context.register_workspace_control(key, button, priority=priority)
        controls = window.sidebar.workspace_controls
        for key in ('third', 'fourth', 'fifth', 'sixth'):
            controls.toggle_pin(('order-fixture', key))
        tools = nav.movable_tools()
        window._save_timer.stop()
        nav.reorder_group(tools, list(reversed(tools)))
        self.assertTrue(window._save_timer.isActive())
        window._save_timer.stop()
        controls.reorder_pins(list(reversed(controls.pinned())))
        self.assertTrue(window._save_timer.isActive())
        state = window.current_state()
        self.assertEqual(state['ui']['sidebar_tool_order'], [nav.tool_key(button) for button in reversed(tools)])
        self.assertEqual(state['ui']['workspace_pins'], [['order-fixture', key] for key in ('sixth', 'fifth', 'fourth', 'third', 'second', 'first')])
        restored = MainWindow([], [], layout_id='2x2', state=state)
        restored.settings['close_behavior'] = 'exit'
        self.addCleanup(self.close_window, restored)
        other = restored.sidebar.navigation
        self.assertEqual(other.order_state(), nav.order_state())
        self.assertEqual([other.tool_key(button) for button in other.movable_tools()], other.order_state())
        self.assertEqual(restored.sidebar.workspace_controls.pin_state(), controls.pin_state())

    def complete_startup(self, window):
        poller = Mock()
        window._poller = poller
        window._on_poller_finished(poller)
        self.assertTrue(window._startup_status_complete)

    def test_b_targets_one_tile_remaps_and_preserves_typing(self):
        window = self.window([{'room_id': '1001'}, {'room_id': '1002'}])
        first, second = window.wall.tiles[:2]
        first.state_control.restore_video_danmaku(False)
        second.state_control.restore_video_danmaku(False)
        cursor = self.stack.enter_context(patch.object(window, '_tile_under_cursor', return_value=second))
        self.assertEqual(window.shortcuts['video_danmaku'], 'B')
        QTest.keyClick(window, Qt.Key_B)
        self.assertTrue(second.danmaku_button.isChecked())
        self.assertFalse(first.danmaku_button.isChecked())
        self.assertTrue(window.current_state()['wall'][1]['video_danmaku_enabled'])
        QTest.keyClick(window, Qt.Key_B)
        self.assertFalse(second.danmaku_button.isChecked())
        page = ShortcutSettingsPage(window.shortcuts)
        page._edits['video_danmaku'].setKeySequence(QKeySequence('K'))
        window.shortcuts = page.values()
        QTest.keyClick(window, Qt.Key_B)
        self.assertFalse(second.danmaku_button.isChecked())
        QTest.keyClick(window, Qt.Key_K)
        self.assertTrue(second.danmaku_button.isChecked())
        page.reset()
        window.shortcuts = page.values()
        self.assertEqual(window.shortcuts['video_danmaku'], 'B')
        window.sidebar.search.clear()
        QTest.keyClick(window.sidebar.search, Qt.Key_B)
        self.assertEqual(window.sidebar.search.text(), 'b')
        self.assertTrue(second.danmaku_button.isChecked())
        for target in (None, window.wall.tiles[2]):
            cursor.return_value = target
            QTest.keyClick(window, Qt.Key_B)
        self.assertFalse(first.danmaku_button.isChecked())
        window.sync_danmaku.assert_called()

    def test_input_shortcut_over_danmaku_panel_routes_to_its_composer(self):
        window = self.window([{'room_id': '1001'}])
        window.wall.set_layout('dm_pair')
        self.app.processEvents()
        panel = window.wall.danmaku
        controls = panel._tile_controls
        self.assertIsNotNone(controls)
        with patch('ddm.app.QCursor.pos', return_value=panel.mapToGlobal(panel.rect().center())), \
                patch.object(controls, 'focus_input', return_value=True) as focus:
            self.assertTrue(window._handle_shortcut(window.shortcuts['danmaku_input']))
            focus.assert_called_once_with()

    def test_record_shortcut_routes_to_hovered_tile_and_preserves_typing(self):
        window = self.window([{'room_id': '1001'}, {'room_id': '1002'}])
        tile = window.wall.tiles[1]
        with patch.object(window, '_tile_under_cursor', return_value=tile) as cursor, \
                patch.object(window, '_toggle_recording') as toggle:
            self.assertEqual(window.shortcuts['record'], 'R')
            QTest.keyClick(window, Qt.Key_R)
            toggle.assert_called_once_with(tile)
            toggle.reset_mock()
            for target in (None, window.wall.tiles[2]):
                cursor.return_value = target
                QTest.keyClick(window, Qt.Key_R)
            toggle.assert_not_called()
            cursor.return_value = tile
            window.sidebar.search.clear()
            QTest.keyClick(window.sidebar.search, Qt.Key_R)
            self.assertEqual(window.sidebar.search.text(), 'r')
            toggle.assert_not_called()
            page = ShortcutSettingsPage(window.shortcuts)
            self.addCleanup(page.close)
            page._edits['record'].setKeySequence(QKeySequence('Ctrl+R'))
            window.shortcuts = page.values()
            self.assertEqual(window.current_state()['ui']['shortcuts']['record'], 'Ctrl+R')
            window._handle_shortcut('R')
            toggle.assert_not_called()
            window._handle_shortcut('Ctrl+R')
            toggle.assert_called_once_with(tile)
            page.reset()
            self.assertEqual(page.values()['record'], 'R')
        with patch.object(window, '_start_capture') as start:
            window._toggle_recording(tile)
            start.assert_called_once_with(tile, recording=True)
        with patch.dict(window.recorder.sessions, {tile: Mock(recording=True)}), \
                patch.object(window.recorder, 'stop') as stop:
            window._toggle_recording(tile)
            stop.assert_called_once_with(tile)

    def test_compact_background_switch_hides_banner_and_cover_only_in_compact_mode(self):
        window = self.window([{'room_id': '1001', 'uname': '背景测试'}])
        window.settings['sidebar_card_mode'] = False
        window.apply_preview_settings()
        thumb = window.sidebar._items[0].thumb
        cover, banner = QPixmap(400, 200), QPixmap(800, 80)
        cover.fill(QColor('green'))
        banner.fill(QColor('red'))
        thumb.set_cover(cover)
        thumb.set_banner(banner)
        thumb.set_face(cover)
        self.app.processEvents()
        self.assertFalse(thumb.cover.isHidden())
        window.settings['sidebar_compact_background'] = False
        window.apply_preview_settings()
        self.assertTrue(thumb.cover.isHidden())
        thumb.set_banner(None)
        self.assertTrue(thumb.cover.isHidden(), 'Cover fallback must also respect the switch')
        self.assertFalse(thumb.face.isHidden())
        self.assertFalse(thumb._overlay_widgets[0].isHidden())
        window.sidebar.add_room({'room_id': '1002', 'uname': '新关注'})
        added = window.sidebar._items[-1].thumb
        added.set_cover(cover)
        self.assertTrue(added.cover.isHidden(), 'New items inherit the saved policy')
        self.assertFalse(window.current_state()['settings']['sidebar_compact_background'])
        window.settings['sidebar_card_mode'] = True
        window.apply_preview_settings()
        self.app.processEvents()
        self.assertFalse(thumb.cover.isHidden(), 'Large cover cards keep their artwork')
        window.settings['sidebar_card_mode'] = False
        window.settings['sidebar_compact_background'] = True
        window.apply_preview_settings()
        self.app.processEvents()
        self.assertFalse(thumb.cover.isHidden(), 'Re-enabling restores the cached cover')

    def test_preview_stop_respects_compact_background_switch(self):
        window = self.window([{'room_id': '1001', 'uname': 'Preview background'}])
        window.settings['sidebar_card_mode'] = False
        window.apply_preview_settings()
        thumb = window.sidebar._items[0].thumb
        cover, banner = QPixmap(400, 200), QPixmap(800, 80)
        cover.fill(QColor('green'))
        banner.fill(QColor('red'))
        thumb.set_cover(cover)
        thumb.set_face(cover)
        for artwork in (banner, None):
            with self.subTest(banner=artwork is not None):
                thumb.set_banner(artwork)
                thumb.set_compact_background(True)
                self.app.processEvents()
                self.assertFalse(thumb.cover.isHidden())
                thumb.set_compact_background(False)
                for hold in (False, True):
                    thumb.set_cover_hold(hold)
                    # Popup previews finish here without an embedded tile player.
                    thumb.stop()
                    self.assertTrue(thumb.cover.isHidden())
                    self.assertFalse(thumb.face.isHidden())
                    self.assertFalse(thumb._overlay_widgets[0].isHidden())
                    self.assertFalse(thumb._overlay_widgets[0].property('roomBackdrop'))
                thumb.set_cover_hold(False)
                thumb.set_compact_background(True)
                thumb.stop()
                self.assertFalse(thumb.cover.isHidden())
        window.settings['sidebar_card_mode'] = True
        window.apply_preview_settings()
        thumb.set_compact_background(False)
        thumb.stop()
        self.assertFalse(thumb.cover.isHidden(), 'Large cards retain the cover')

    def test_tile_selection_does_not_change_border_in_dark_or_light_theme(self):
        window = self.window([{'room_id': '1001'}])
        tile = window.wall.tiles[0]
        for mode in ('dark', 'light'):
            theme.apply(mode)
            self.app.processEvents()
            tile.set_focused(False)
            before = tile.grab().toImage()
            tile.set_focused(True)
            after = tile.grab().toImage()
            self.assertTrue(tile.property('focused'), 'Selection behavior is retained')
            for x, y in ((before.width() // 2, 0), (0, before.height() // 2),
                         (before.width() - 1, before.height() // 2)):
                self.assertEqual(before.pixelColor(x, y), after.pixelColor(x, y), mode)
        theme.apply('dark')

    def test_delete_closes_only_hovered_tile_and_keeps_empty_slot(self):
        window = self.window([{'room_id': '1001'}, {'room_id': '1001'}])
        first, second = window.wall.tiles[:2]
        original_tiles = list(window.wall.tiles)
        with patch.object(window, '_tile_under_cursor', return_value=second), \
                patch.object(window.recorder, 'stop', wraps=window.recorder.stop) as stop:
            self.assertEqual(window.shortcuts['close_tile'], 'Del')
            QTest.keyClick(window, Qt.Key_Delete)
            self.assertEqual(first.room['room_id'], '1001')
            self.assertFalse(second.room.get('room_id'))
            self.assertEqual(window.wall.tiles, original_tiles)
            stop.assert_called_once_with(second)
            self.assertFalse(window.current_state()['wall'][1].get('room_id'))
            QTest.keyClick(window, Qt.Key_Delete)
            self.assertEqual(stop.call_count, 1)
        with patch.object(window, '_tile_under_cursor', return_value=None), \
                patch.object(window, '_clear_tile_room') as clear:
            QTest.keyClick(window, Qt.Key_Delete)
            clear.assert_not_called()

    def test_close_shortcut_uses_the_key_position_instead_of_the_moved_cursor(self):
        from PySide6.QtGui import QKeyEvent

        for shortcut_dispatch in (True, False):
            with self.subTest(shortcut_dispatch=shortcut_dispatch):
                window = self.window([{'room_id': '1001'}, {'room_id': '1002'}], offscreen=True)
                first, second = window.wall.tiles[:2]
                window.shortcuts['close_tile'] = 'Ctrl+W'
                point_a = first.mapToGlobal(first.rect().center())
                point_b = second.mapToGlobal(second.rect().center())
                event = QKeyEvent(QEvent.ShortcutOverride, Qt.Key_W, Qt.ControlModifier)
                event.setTimestamp(1000)
                controller = window.shortcut_control
                with patch.object(controller, '_close_key_point', return_value=point_a), \
                        patch('ddm.app_shortcuts.QCursor.pos', return_value=point_b):
                    controller.eventFilter(window.windowHandle(), event)
                    if shortcut_dispatch:
                        controller._activate_shortcut('Ctrl+W')
                    else:
                        press = QKeyEvent(QEvent.KeyPress, Qt.Key_W, Qt.ControlModifier)
                        press.setTimestamp(1000)
                        window.keyPressEvent(press)
                self.assertFalse(first.room.get('room_id'))
                self.assertEqual(second.room.get('room_id'), '1002')

    @unittest.skipUnless(sys.platform == 'win32', 'Windows key message timestamps')
    def test_close_shortcut_skips_stale_and_unmatched_native_messages(self):
        from PySide6.QtGui import QKeyEvent
        from ddm import window_fullscreen

        window = self.window([{'room_id': '1001'}, {'room_id': '1002'}], offscreen=True)
        window.shortcuts['close_tile'] = 'Ctrl+W'
        controller = window.shortcut_control
        for stamp, transition, expected_read in ((766, None, False), (998, 999, False), (998, 997, True)):
            with self.subTest(stamp=stamp, transition=transition):
                controller._close_layout_changed = transition
                event = QKeyEvent(QEvent.ShortcutOverride, Qt.Key_W, Qt.ControlModifier)
                event.setTimestamp(stamp)
                with patch.object(QApplication, 'platformName', return_value='windows'), \
                        patch.object(window_fullscreen, 'keyboard_tick_ms', return_value=1000), \
                        patch.object(window_fullscreen, 'key_message_point', return_value=None) as read, \
                        patch.object(window, '_clear_tile_room') as clear:
                    controller.eventFilter(window.windowHandle(), event)
                    controller._activate_shortcut('Ctrl+W')
                self.assertEqual(read.called, expected_read)
                clear.assert_not_called()

    def test_batch_delete_removes_selected_follows_without_new_windows(self):
        rooms = [{'room_id': rid, 'uname': rid, 'live': False} for rid in ('1001', '1002', '1003')]
        window = self.window(rooms)
        remaining_tile = next(tile for tile in window.wall.tiles if tile.room.get('room_id') == '1003')
        count = len(window.wall.tiles)
        visible_windows = {widget for widget in QApplication.topLevelWidgets() if widget.isVisible()}
        window.sidebar.set_select_mode(True)
        for item in window.sidebar.items():
            if item.room.get('room_id') in ('1001', '1002'):
                item.check.click()
        self.assertEqual(window.sidebar.batch_label.text(), '已选 2 个')
        with patch('ddm.follow_cleanup.ConfirmRemoval.exec', return_value=0):
            window.sidebar.delete_button.click()
        self.assertTrue(window.sidebar.select_mode)
        self.assertEqual(set(window.sidebar.selected_sort_ids()), {'1001', '1002'})
        choices = []

        def confirm(dialog):
            choices.append(set(dialog.chosen_ids()))
            dialog.protect['playing'].setChecked(False)
            choices.append(set(dialog.chosen_ids()))
            return dialog.DialogCode.Accepted

        with patch('ddm.follow_cleanup.ConfirmRemoval.exec', confirm):
            window.sidebar.delete_button.click()
        self.app.processEvents()
        self.assertEqual(choices, [set(), {'1001', '1002'}])
        self.assertEqual([room['room_id'] for room in window.sidebar.rooms()], ['1003'])
        self.assertFalse(window.sidebar.select_mode)
        self.assertEqual(len(window.wall.tiles), count)
        self.assertIn(remaining_tile, window.wall.tiles)
        self.assertEqual([tile.room['room_id'] for tile in window.wall.tiles if tile.room.get('room_id')], ['1003'])
        opened = {widget for widget in QApplication.topLevelWidgets() if widget.isVisible()} - visible_windows
        self.assertLessEqual(opened, {getattr(window, '_result_notice', None)})
        saved = window.current_state()
        self.assertEqual([room['room_id'] for room in saved['wall'] if room.get('room_id')], ['1003'])

    def test_batch_delete_protects_pins_alerts_and_recording_started_during_confirmation(self):
        rooms = [dict(room_id=str(i), uname=str(i), live=False) for i in range(1001, 1007)]
        window = self.window(rooms[:1])
        window.sidebar.add_rooms(rooms[1:])
        window.sidebar.apply_pins(['1002'])
        window.settings['streamer_defaults'] = {'1003': {'monitor_live': True, 'windows_live_notice': True}}
        window.sidebar.set_select_mode(True)
        for item in window.sidebar.items():
            item.check.click()
        choices = []
        source = object()
        session = SimpleNamespace(room_id='1004', recording=True, started_at=1, stopping=False)

        def confirm(dialog):
            choices.append(set(dialog.chosen_ids()))
            # A background recording can start while the user reviews the list.
            window.recorder.sessions[source] = session
            return dialog.DialogCode.Accepted

        with patch.dict(window.recorder.sessions), patch.object(window.wall_replay.memory, 'instant', {'1006'}), \
                patch('ddm.follow_cleanup.ConfirmRemoval.exec', confirm):
            window.sidebar.delete_button.click()
            self.app.processEvents()
            self.assertIs(window.recorder.sessions.get(source), session)
        self.assertEqual(choices, [{'1004', '1005'}])
        self.assertEqual({room['room_id'] for room in window.sidebar.rooms()}, {'1001', '1002', '1003', '1004', '1006'})
        self.assertEqual(window.sidebar.pinned, ['1002'])
        self.assertEqual(window.sidebar.notification_button.center.entries[-1].action, '撤销移除')

    def test_full_wall_adds_to_follows_without_creating_an_outside_slot(self):
        rooms = [dict(room_id=str(index), uname=f'主播 {index}', live=False) for index in range(1, 7)]
        window = self.window(rooms, layout_id='corner')
        slots = list(window.wall.tiles)
        added = dict(room_id='7', uname='新主播', live=True)
        window.start_tile.reset_mock()
        window._on_room_added(added, notify=False)
        self.assertEqual(window.wall.tiles, slots)
        self.assertEqual([tile.room['room_id'] for tile in slots], [room['room_id'] for room in rooms])
        self.assertIn('7', window.current_state()['rooms'])
        self.assertIsNone(window._tile_of('7'))
        window.start_tile.assert_not_called()

        window._clear_tile_room(slots[3])
        window._on_room_added(added, notify=False)
        self.assertEqual(window.wall.tiles, slots)
        self.assertIs(window._tile_of('7'), slots[3])
        window.start_tile.assert_called_once_with(slots[3])

        window.sidebar.clear_wall_button.click()
        menu = window.wall_removal.menu
        window.wall_removal.select('all')
        self.assertTrue(window.wall_removal.remove_selected())
        self.assertFalse(menu.extra_panes)
        self.assertTrue(all(not tile.room.get('room_id') for tile in slots))
        self.assertIn('7', window.current_state()['rooms'])

    def test_restart_and_smaller_layout_keep_excess_rooms_only_in_follows(self):
        rooms = [dict(room_id=str(index), uname=f'主播 {index}', live=index == 2) for index in range(1, 6)]
        window = self.window(rooms)
        self.assertEqual([tile.room['room_id'] for tile in window.wall.tiles], ['1', '2', '3', '4'])
        window._on_layout_changed('1x1')
        self.assertEqual([tile.room['room_id'] for tile in window.wall.tiles], ['2'])
        saved = window.current_state()
        self.assertEqual(saved['rooms'], ['1', '2', '3', '4', '5'])
        self.assertEqual([slot['room_id'] for slot in saved['wall']], ['2'])
        window._on_layout_changed('2x2')
        self.assertEqual([tile.room.get('room_id', '') for tile in window.wall.tiles], ['2', '', '', ''])

        restored = 'fixture:6'
        window.state['suspended_platform_rooms'] = {'fixture': {
            'rooms': [{'index': 5, 'room_id': restored}],
            'wall': [{'index': 5, 'slot': {'room_id': restored}}],
        }}
        window.plugins.enabled = {'fixture'}
        window.plugins._platform_owner['fixture'] = 'fixture'
        window._sync_platform_rooms()
        self.assertIn(restored, window.current_state()['rooms'])
        self.assertIsNone(window._tile_of(restored))
        self.assertEqual(len(window.wall.tiles), 4)

    def test_clear_wall_removes_immediately_without_confirmation_and_empty_wall_is_a_noop(self):
        window = self.window([{'room_id': '1001', 'live': False}])
        tile = window.wall.tiles[0]
        with patch('ddm.app.QMessageBox.question') as confirm, \
                patch.object(window, '_clear_tile_room', wraps=window._clear_tile_room) as clear:
            window.sidebar.clear_wall_button.click()
            menu = window.wall_removal.menu
            confirm.assert_not_called()
            menu.remove_button.click()
            confirm.assert_not_called()
            clear.assert_called_once_with(tile)
            self.assertFalse(tile.room.get('room_id'))
            self.assertTrue(menu.isVisible())
            self.assertTrue(window.sidebar.clear_wall_button.isEnabled())
            self.assertFalse(menu.remove_button.isEnabled())
            self.assertTrue(menu.undo_button.isEnabled())
            self.assertFalse(window.wall_removal.remove_selected())
            self.assertEqual(clear.call_count, 1)
            menu.undo_button.click()
            self.assertEqual(tile.room['room_id'], '1001')
            confirm.assert_not_called()

    def test_clear_wall_cleans_duplicate_offline_and_hidden_tiles_without_changing_layout(self):
        rooms = [{'room_id': '1001', 'live': True}, {'room_id': '1001', 'live': False},
                 {'room_id': '1002', 'live': False}]
        window = self.window(rooms)
        wall = window.wall
        wall.set_layout('1x1')
        original_tiles = list(wall.tiles)
        original_layout = (wall.layout_id, wall.layout_ratios(), wall.corner_ratios())
        follows = window.sidebar.rooms()
        occupied = [tile for tile in wall.tiles if tile.room.get('room_id')]
        self.assertTrue(any(tile.isHidden() for tile in occupied))
        players = {tile: Mock() for tile in occupied}
        resolvers = {tile: Mock() for tile in occupied}
        window.players.update(players)
        window._resolvers.update(resolvers)
        window._pending_capture.update({tile: True for tile in occupied})
        with patch.object(window.recorder, 'stop', wraps=window.recorder.stop) as stop, \
                patch.object(window, '_refresh_meta', wraps=window._refresh_meta) as refresh:
            window.sidebar.clear_wall_button.click()
            window.wall_removal.select('all')
            window.wall_removal.menu.remove_button.click()
            self.assertEqual([call.args[0] for call in stop.call_args_list], occupied)
            refresh.assert_called_once_with()
        self.assertEqual(wall.tiles, original_tiles)
        self.assertEqual((wall.layout_id, wall.layout_ratios(), wall.corner_ratios()), original_layout)
        self.assertEqual(window.sidebar.rooms(), follows)
        self.assertTrue(all(not slot['room_id'] for slot in window.current_state()['wall']))
        self.assertFalse(window.players)
        self.assertFalse(window._resolvers)
        self.assertFalse(window._pending_capture)
        self.assertTrue(window._save_timer.isActive())
        self.assertTrue(window.sidebar.clear_wall_button.isEnabled())
        self.assertTrue(window.wall_removal.menu.undo_button.isEnabled())
        for tile in occupied:
            players[tile].release.assert_called_once_with()
            resolvers[tile].cancel.assert_called_once_with()
        self.assertTrue(window.wall_removal.undo())
        self.assertEqual([tile.room.get('room_id') for tile in occupied], ['1001', '1001', '1002'])

    def test_removal_preview_selects_known_offline_only_and_supports_each_scope(self):
        window = self.window([{'room_id': '1', 'live': True, 'uname': '正在直播'},
                              {'room_id': '2', 'live': False, 'uname': '未开播主播'},
                              {'room_id': '3', 'live': False, 'live_known': False}])
        window.sidebar.clear_wall_button.click()
        control = window.wall_removal
        menu = control.menu
        first, second, unknown, empty = window.wall.tiles
        self.assertEqual(control.selected, {second})
        panes = {tile: button for tile, button, _rect in menu.preview.panes}
        self.assertEqual(set(panes), set(window.wall.tiles))
        self.assertFalse(panes[empty].isEnabled())
        self.assertIn('状态未知', panes[unknown].accessibleName())
        panes[first].click()
        self.assertEqual(control.selected, {first, second})
        menu.scope_buttons['all'].click()
        self.assertEqual(control.selected, {first, second, unknown})
        menu.scope_buttons['none'].click()
        self.assertFalse(menu.remove_button.isEnabled())
        menu.scope_buttons['offline'].click()
        self.assertEqual(control.selected, {second})
        control.toggle_menu()
        control.toggle_menu()
        self.assertEqual(control.selected, {second})
        self.assertTrue(menu.isVisible())

    def test_removal_preview_matches_resized_portrait_and_danmaku_layouts(self):
        window = self.window([{'room_id': str(i), 'live': False} for i in range(4)])
        window.sidebar.clear_wall_button.click()
        control = window.wall_removal
        for identifier in ('corner', 'dm_left', 'portrait_main4', 'portrait_dm2'):
            window.wall.set_layout(identifier)
            control.sync()
            preview = control.menu.preview
            self.assertEqual(len(preview.panes), len(window.wall._preset_widgets()))
            for tile, button, rect in preview.panes:
                self.assertTrue(preview.rect().contains(button.geometry()), identifier)
                self.assertEqual(rect, (tile or window.wall.danmaku).geometry())
            if window.wall.has_danmaku:
                dm = next(button for tile, button, _rect in preview.panes if tile is None)
                self.assertFalse(dm.isEnabled())
                self.assertEqual(dm.accessibleName(), '弹幕')

    def test_removal_menu_toggle_outside_click_and_escape_do_not_remove_rooms(self):
        window = self.window([{'room_id': '1', 'live': False}])
        button = window.sidebar.clear_wall_button
        button.click()
        menu = window.wall_removal.menu
        hidden = []
        class PopupTrace(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Hide:
                    hidden.append(watched.testAttribute(Qt.WA_NoMouseReplay))
                return False
        trace = PopupTrace(menu)
        menu.installEventFilter(trace)
        menu.hide()
        for _ in range(3):
            button.click()
            menu = window.wall_removal.menu
            self.assertTrue(menu.isVisible())
            point = menu.mapFromGlobal(button.mapToGlobal(button.rect().center()))
            QTest.mouseClick(menu, Qt.LeftButton, pos=point)
            self.app.processEvents()
            self.assertFalse(menu.isVisible())
            self.assertTrue(hidden[-1])
            self.assertFalse(menu.timer.isActive())
        button.click()
        QTest.keyClick(menu, Qt.Key_Escape)
        self.assertFalse(menu.isVisible())
        self.assertEqual(window.wall.tiles[0].room['room_id'], '1')

    def test_selected_removal_and_undo_keep_other_players_and_slot_sound(self):
        window = self.window([{'room_id': '1', 'live': True}, {'room_id': '2', 'live': True}])
        first, second = window.wall.tiles[:2]
        first.set_volume(65)
        first.set_muted(False)
        first.set_quality(80)
        first.set_paused(True)
        keep = Mock()
        window.players[second] = keep
        window.sidebar.clear_wall_button.click()
        control = window.wall_removal
        control.toggle_selection(first, True)
        with patch.object(window.recorder, 'stop', wraps=window.recorder.stop) as stop:
            self.assertTrue(control.remove_selected())
            stop.assert_called_once_with(first)
        self.assertIs(window.players[second], keep)
        keep.release.assert_not_called()
        window.start_tile.reset_mock()
        with patch.object(window, '_start_capture') as record:
            self.assertTrue(control.undo())
            record.assert_not_called()
        self.assertEqual(first.room['room_id'], '1')
        self.assertEqual((first.volume, first.muted, first.quality, first.paused), (65, False, 80, True))
        self.assertEqual(second.room['room_id'], '2')
        window.start_tile.assert_called_once_with(first)
        self.assertIs(window.players[second], keep)
        self.assertFalse(control.can_undo())

    def test_removal_undo_does_not_overwrite_new_rooms_or_layout_changes(self):
        window = self.window([{'room_id': '1', 'live': False}])
        tile = window.wall.tiles[0]
        window.sidebar.clear_wall_button.click()
        control = window.wall_removal
        self.assertTrue(control.remove_selected())
        tile.set_room({'room_id': 'new', 'live': False})
        control.sync()
        self.assertFalse(control.menu.undo_button.isEnabled())
        self.assertNotIn('可撤回上次移除', control.menu.summary.text())
        self.assertFalse(control.undo())
        self.assertEqual(tile.room['room_id'], 'new')
        tile.set_room(None)
        window.wall.set_layout('1x1')
        self.assertFalse(control.undo())

    def test_removal_does_not_remove_a_replaced_room_before_the_next_menu_poll(self):
        window = self.window([{'room_id': '1', 'live': False}])
        tile = window.wall.tiles[0]
        window.sidebar.clear_wall_button.click()
        control = window.wall_removal
        tile.set_room({'room_id': 'new', 'live': True})
        with patch.object(window, '_clear_tile_room') as clear:
            self.assertFalse(control.remove_selected())
            clear.assert_not_called()
        self.assertEqual(tile.room['room_id'], 'new')

    def test_removal_undo_uses_latest_live_status_and_survives_empty_menu_reopen(self):
        window = self.window([{'room_id': '1', 'live': False}])
        window.sidebar.clear_wall_button.click()
        control = window.wall_removal
        self.assertTrue(control.remove_selected())
        control.toggle_menu()
        control.toggle_menu()
        self.assertTrue(control.menu.undo_button.isEnabled())
        window.sidebar.rooms()[0]['live'] = True
        window.start_tile.reset_mock()
        self.assertTrue(control.undo())
        window.start_tile.assert_called_once_with(window.wall.tiles[0])

    def test_delete_preserves_search_and_composer_editing(self):
        window = self.window([{'room_id': '1001'}])
        tile = window.wall.tiles[0]
        with patch.object(window, '_tile_under_cursor', return_value=tile), \
                patch.object(window, '_clear_tile_room') as clear:
            for edit in (window.sidebar.search, QLineEdit(tile.bottom)):
                edit.setText('abc')
                edit.setCursorPosition(0)
                edit.setFocus()
                self.app.processEvents()
                QTest.keyClick(edit, Qt.Key_Delete)
                self.assertEqual(edit.text(), 'bc')
                clear.assert_not_called()
                edit.clear()

    def test_close_shortcut_can_be_remapped_saved_and_reset(self):
        window = self.window([{'room_id': '1001'}])
        page = ShortcutSettingsPage(window.shortcuts)
        self.addCleanup(page.close)
        page._edits['close_tile'].setKeySequence(QKeySequence('Ctrl+K'))
        window.shortcuts = page.values()
        window._refresh_shortcuts()
        tile = window.wall.tiles[0]
        with patch.object(window, '_tile_under_cursor', return_value=tile):
            QTest.keyClick(window, Qt.Key_Delete)
            self.assertEqual(tile.room['room_id'], '1001')
            QTest.keyClick(window, Qt.Key_K, Qt.ControlModifier)
            self.assertFalse(tile.room.get('room_id'))
        self.assertEqual(window.current_state()['ui']['shortcuts']['close_tile'], 'Ctrl+K')
        page.reset()
        self.assertEqual(page.values()['close_tile'], 'Del')

    def test_reauthentication_opens_login_without_discarding_existing_cookies(self):
        from ddm import bili
        from ddm.account_dialog import AccountPlatformDialog
        from ddm.login import LoginWindow
        window = self.window([])
        with patch.object(bili, 'SESSION_DATA', 'existing-session'), \
                patch.object(LoginWindow, 'start_login'):
            dialog = AccountPlatformDialog(window, {}, reauthenticate=True)
            try:
                self.assertIsInstance(dialog.page, LoginWindow)
                self.assertEqual(bili.SESSION_DATA, 'existing-session')
            finally:
                dialog.reject()

    def test_notice_width_wrap_and_warning_feedback(self):
        owner = QWidget()
        owner.resize(1000, 600)
        owner.show()
        self.addCleanup(owner.close)
        show_result(owner, '完成')
        notice = owner._result_notice
        self.app.processEvents()
        short_width = notice.width()
        self.assertEqual(short_width, 420)
        self.assertGreaterEqual(notice.height(), 76)
        show_result(owner, '主播甲 开播了', rooms=[{'room_id': 'test', 'uname': '主播甲'}], kind='live')
        notice = owner._result_notice
        self.assertEqual(notice.width(), short_width)
        self.assertEqual(notice.timer.interval(), 5000)
        self.assertEqual(len(notice._avatars), 1)
        self.app.processEvents()
        self.assertGreaterEqual(notice.title.width(), notice.title.fontMetrics().horizontalAdvance(notice.title.text()))
        self.assertGreaterEqual(notice.height(), 76)
        show_result(owner, '主播甲、主播乙 等 4 位主播开播了',
                    rooms=[{'room_id': str(index), 'uname': '主播'} for index in range(3)], kind='live')
        notice = owner._result_notice
        self.app.processEvents()
        self.assertGreaterEqual(notice.title.height(),
                                notice.title.heightForWidth(notice.title.width()))
        show_result(owner, '请先选择录制保存目录，再开始录制。' * 8, kind='warning')
        notice = owner._result_notice
        self.app.processEvents()
        self.assertLessEqual(notice.width(), 480)
        self.assertGreater(notice.height(), 48)
        self.assertEqual(notice.timer.interval(), 6000)
        self.assertFalse(notice._avatars)
        owner.resize(240, 600)
        self.app.processEvents()
        self.assertLessEqual(notice.width(), 208)
        owner.hide()
        self.assertFalse(notice.isVisible())
        self.assertFalse(notice.timer.isActive())

    def test_card_actions_and_close_do_not_duplicate_navigation(self):
        owner = QWidget()
        owner.resize(1000, 700)
        owner.show()
        self.addCleanup(owner.close)
        for kind, text, label in (('live', '主播开播了', '放入画面墙'),
                                  ('warning', '请重新登录', '前往登录'),
                                  ('info', '操作完成', '查看详情')):
            callback = Mock()
            show_result(owner, text, kind=kind, on_click=callback, persistent=True)
            notice = owner._result_notice
            self.app.processEvents()
            self.assertTrue(notice.action.isVisible())
            self.assertEqual(notice.action.text(), label)
            self.assertGreater(notice.action.y(), notice.text_column.geometry().bottom())
            self.assertGreater(notice.action.x(), notice.width() // 2)
            self.assertEqual(notice.findChild(QPushButton, 'NoticeClose').y(), 14)
            QTest.mouseClick(notice.action, Qt.LeftButton)
            callback.assert_called_once_with()
            self.assertFalse(notice.isVisible())
        show_result(owner, '普通提示')
        self.assertTrue(owner._result_notice.action.isHidden())
        self.assertEqual(owner._result_notice.category.text(), '操作提示')

    def test_banner_countdown_tracks_close_timer_and_reuse(self):
        from ddm.online_ui import ResultNotice
        owner = QWidget()
        owner.resize(1000, 700)
        owner.show()
        self.addCleanup(owner.close)
        notice = ResultNotice(owner)
        notice.show_message('通知内容')
        bar = notice._countdown
        self.assertTrue(bar.isVisible())
        self.assertTrue(bar.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertEqual(bar.maximum(), 3000)
        self.assertGreater(bar.value(), 2500)
        self.assertEqual(bar.y() + bar.height(), notice.height() - 5)
        with patch.object(notice.timer, 'remainingTime', return_value=1500):
            notice._countdown_tick.timeout.emit()
            image = bar.grab().toImage()
            y = image.height() // 2
            accent = theme.qcolor(theme.ACCENT).name()
            self.assertEqual(image.pixelColor(image.width() // 4, y).name(), accent)
            self.assertNotEqual(image.pixelColor(3 * image.width() // 4, y).name(), accent)
        size = notice.size()
        notice.show_message('通知内容', persistent=True)
        self.assertEqual(notice.size(), size)
        self.assertTrue(bar.isHidden())
        self.assertFalse(notice._countdown_tick.isActive())
        notice.show_message('提醒', kind='warning')
        self.assertEqual(bar.maximum(), 6000)
        self.assertGreater(bar.value(), 5500)
        notice.timer.timeout.emit()
        self.assertTrue(bar.isHidden())
        self.assertFalse(notice._countdown_tick.isActive())

    def test_hover_freezes_countdown_and_resumes_only_remaining_time(self):
        from ddm.online_ui import ResultNotice
        owner = QWidget()
        owner.move(-10000, -10000)
        owner.show()
        self.addCleanup(owner.close)
        notice = ResultNotice(owner)
        notice.show_message('文件', file_path='example.mp4')
        bar = notice._countdown

        def enter():
            point = QPointF(notice.rect().center())
            self.app.sendEvent(notice, QEnterEvent(point, point, notice.mapToGlobal(point)))

        def leave():
            self.app.sendEvent(notice, QEvent(QEvent.Leave))

        for remaining in (1600, 700):
            with patch.object(notice.timer, 'remainingTime', return_value=remaining):
                enter()
            self.assertFalse(notice.timer.isActive())
            self.assertFalse(notice._countdown_tick.isActive())
            self.assertTrue(bar.isVisible())
            self.assertEqual(bar.value(), remaining)
            menu = QMenu(notice)
            with patch('ddm.online_ui.QMenu', return_value=menu), patch.object(menu, 'exec'):
                self.app.sendEvent(notice, QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint()))
            self.assertFalse(notice.timer.isActive())
            self.assertEqual(bar.value(), remaining)
            leave()
            self.assertTrue(notice.timer.isActive())
            self.assertEqual(notice.timer.interval(), remaining)
            self.assertEqual(bar.maximum(), 3000)
            self.assertTrue(notice._countdown_tick.isActive())

        enter()
        notice.show_message('新通知', kind='warning')
        self.assertFalse(notice.timer.isActive())
        self.assertEqual(bar.value(), 6000)
        leave()
        self.assertEqual(notice.timer.interval(), 6000)
        enter()
        notice.show_message('常驻通知', persistent=True)
        leave()
        self.assertFalse(notice.timer.isActive())
        self.assertTrue(bar.isHidden())

    def test_update_countdown_stops_for_details_and_transfer(self):
        owner = QWidget()
        owner.show()
        self.addCleanup(owner.close)
        notice = UpdateNotice(owner)
        notice.set_updates([{'key': 'app', 'title': '本体'}])
        notice.show_offer({'version': '1.0'})
        self.assertEqual(notice._countdown.maximum(), 10000)
        self.assertTrue(notice._countdown.isVisible())
        point = QPointF(notice.rect().center())
        with patch.object(notice.timer, 'remainingTime', return_value=4200):
            self.app.sendEvent(notice, QEnterEvent(point, point, notice.mapToGlobal(point)))
        notice._toggle_details()
        self.assertTrue(notice._countdown.isHidden())
        self.app.sendEvent(notice, QEvent(QEvent.Leave))
        self.assertFalse(notice.timer.isActive())
        notice._toggle_details()
        self.assertTrue(notice._countdown.isVisible())
        self.assertEqual(notice.timer.interval(), 4200)
        self.app.sendEvent(notice, QEnterEvent(point, point, notice.mapToGlobal(point)))
        notice.set_transfer('app', {'phase': 'downloading', 'percent': 25})
        self.assertTrue(notice._countdown.isHidden())
        self.assertFalse(notice._countdown_tick.isActive())
        self.assertTrue(notice._update_rows['app'][1].bar.isVisible())
        self.app.sendEvent(notice, QEvent(QEvent.Leave))
        self.assertFalse(notice.timer.isActive())

    def test_cards_follow_theme_and_resize_without_clipping(self):
        owner = QWidget()
        owner.resize(1000, 700)
        owner.show()
        self.addCleanup(owner.close)
        self.addCleanup(theme.apply, theme._mode)
        update = UpdateNotice(owner)
        update.show_offer({'version': '0.5'}, persistent=True)
        show_result(owner, '需要检查的说明。' * 12, kind='warning', on_click=Mock())
        notice = owner._result_notice
        for mode in ('light', 'dark'):
            theme.apply(mode)
            self.app.processEvents()
            for card in (update, notice):
                rendered = card.grab().toImage()
                self.assertEqual(rendered.pixelColor(4, card.height() // 2).name(),
                                 theme.qcolor(theme.ELEVATED).name())
                self.assertEqual(rendered.pixelColor(0, 0).alpha(), 0)
                scale = rendered.devicePixelRatio()
                x, y = card.action.x(), card.action.y()
                corner = rendered.pixelColor(round(x * scale), round(y * scale))
                self.assertEqual(corner.name(), theme.qcolor(theme.ELEVATED).name())
                self.assertNotEqual(corner, rendered.pixelColor(
                    round((x + card.action.width() // 2) * scale), round((y + 1) * scale)))
            for width in (240, 800):
                owner.resize(width, 700)
                self.app.processEvents()
                for card in (update, notice):
                    self.assertLessEqual(card.width(), width - 32)
                    self.assertEqual(card.x(), owner.mapToGlobal(owner.rect().topLeft()).x()
                                     + 16)
                    self.assertGreaterEqual(card.title.height(),
                                            card.title.heightForWidth(card.title.width()))
                    self.assertLess(card.action.geometry().bottom(), card.height())
                self.assertGreater(notice.y(), update.geometry().bottom())

    def test_startup_all_platform_batches_and_shared_room_are_silent(self):
        rooms = [{'room_id': '1001', 'live': False, 'live_known': False},
                 {'room_id': 'douyu:1002', 'live': False, 'live_known': True}]
        window = self.window(rooms)
        window.wall.tiles[0].room = window.sidebar._items[0].room
        with patch.object(window, '_show_notice') as notice, patch.object(window.sidebar, 'play_live_alerts') as alerts:
            window._on_status_updated({'1001': self.status(True)})
            window._on_status_updated({'douyu:1002': self.status(True)})
            notice.assert_not_called()
            alerts.assert_not_called()
            self.complete_startup(window)
            window._on_status_updated({'1001': self.status(True)})
            notice.assert_not_called()
            window._on_status_updated({'1001': self.status(False)})
            window._on_status_updated({'1001': self.status(True)})
            notice.assert_called_once()
            alerts.assert_called_once()
            self.assertEqual(notice.call_args.kwargs['kind'], 'live')
            window._on_status_updated({'1001': self.status(True)})
            self.assertEqual(notice.call_count, 1)

    def test_unknown_recovery_and_disabled_live_alert_are_silent(self):
        window = self.window([{'room_id': '1001', 'live': False, 'live_known': False}])
        self.complete_startup(window)
        with patch.object(window, '_show_notice') as notice:
            window._on_status_updated({'1001': self.status(False, live_known=False)})
            window._on_status_updated({'1001': self.status(True)})
            notice.assert_not_called()
            window._on_status_updated({'1001': self.status(False)})
            window.settings['live_alert'] = False
            window._on_status_updated({'1001': self.status(True)})
            notice.assert_not_called()

    def test_large_startup_snapshot_and_enrichment_do_not_notify(self):
        window = self.window([{'room_id': str(index), 'live': False, 'live_known': False}
                              for index in range(1001, 1061)])
        with patch.object(window, '_show_notice') as notice, patch.object(window.sidebar, 'play_live_alerts') as alerts:
            first = {str(index): self.status(True) for index in range(1001, 1031)}
            second = {str(index): self.status(True) for index in range(1031, 1061)}
            window._on_status_updated(first)
            window._on_status_updated(second)
            window._on_status_updated({**first, **second})
            self.complete_startup(window)
            window._on_status_updated({**first, **second})
            notice.assert_not_called()
            alerts.assert_not_called()
            self.assertTrue(all(item.room['live'] for item in window.sidebar._items))

    def test_status_avatar_changes_use_background_cache_loading(self):
        window = self.window([{'room_id': '1001', 'live': False}])
        url = 'https://example.invalid/avatar.png'
        item = window.sidebar.items()[0]
        with patch('ddm.app.load_cached_avatar',
                          side_effect=AssertionError('UI status callback must not decode avatar files')), \
                patch.object(window, '_start_avatar_loader') as load:
            window._on_status_updated({'1001': dict(self.status(False), face=url)})
            load.assert_called_once_with({'1001': url}, window._on_room_avatar)
            window._on_status_updated({'1001': dict(self.status(False), face=url)})
            self.assertEqual(load.call_count, 1, 'Unchanged avatar must not reload')
        pixmap = QPixmap(24, 24)
        pixmap.fill(QColor('green'))
        window._on_room_avatar('1001', pixmap)
        self.assertEqual(item.thumb.face_pixmap().cacheKey(), pixmap.cacheKey())

    def test_strip_face_updates_do_not_recreate_unrelated_avatars_on_drop(self):
        from ddm.widgets import RoomStrip
        strip = RoomStrip()
        self.addCleanup(strip.close)
        rooms = [dict(room_id=str(i), uname='Fixture', live=True) for i in range(1, 5)]
        strip.set_rooms(rooms)
        previous = dict(strip._avatars)
        image = QPixmap(24, 24)
        image.fill(QColor('green'))
        faces = {room['room_id']: image for room in rooms}
        for room_id in faces:
            strip.set_room_face(room_id, image)
        with patch.object(strip, '_add_avatar', wraps=strip._add_avatar) as create:
            strip.set_rooms(rooms, faces, {'1'})
            self.assertEqual(create.call_count, 1, 'Only the dropped room wall badge changed')
        for room_id in ('2', '3', '4'):
            self.assertIs(strip._avatars[room_id], previous[room_id])
        changed = dict(rooms[1], live=False)
        strip.set_rooms([rooms[0], changed, *rooms[2:]], faces, {'1'})
        self.assertIsNot(strip._avatars['2'], previous['2'], 'Live badge changes must still update')

    def test_background_avatar_loader_uses_disk_cache_without_network(self):
        import threading
        import time
        from ddm import images
        with tempfile.TemporaryDirectory() as directory, patch.object(images, 'REPO', directory):
            url = 'https://example.invalid/avatar.png'
            path = Path(images._cache_path(url, 'avatars'))
            path.parent.mkdir(parents=True)
            image = QPixmap(24, 24)
            image.fill(QColor('green'))
            image.save(str(path))
            loaded, threads = [], []
            original = images.load_pixmap
            def read(*args, **kwargs):
                threads.append(threading.get_ident())
                return original(*args, **kwargs)
            loader = images.AvatarLoader({'1001': url})
            loader.loaded.connect(lambda rid, pixmap: loaded.append((rid, pixmap)))
            with patch.object(images, 'load_pixmap', side_effect=read), \
                    patch.object(images.requests, 'get', side_effect=AssertionError('Cache hit must not use network')):
                try:
                    loader.start()
                    deadline = time.monotonic() + 5
                    while loader.isRunning() and time.monotonic() < deadline:
                        self.app.processEvents()
                        time.sleep(.01)  # Release the GIL for the Python image workers.
                    self.assertTrue(loader.isFinished())
                    self.app.processEvents()
                finally:
                    loader.wait(15000)  # Keep the cache fixture alive until all worker handles close.
            self.assertEqual([rid for rid, _ in loaded], ['1001'])
            self.assertFalse(loaded[0][1].isNull())
            self.assertTrue(threads and all(t != threading.get_ident() for t in threads))

    def test_simultaneous_live_rooms_receive_independent_notices(self):
        window = self.window([{'room_id': str(index), 'uname': '主播' + str(index),
                               'live': False, 'live_known': True} for index in range(1, 5)])
        self.complete_startup(window)
        with patch.object(window, '_show_notice') as notice:
            window._on_status_updated({str(index): self.status(True) for index in range(1, 5)})
            self.assertEqual(notice.call_count, 4)
            self.assertEqual({call.args[0] for call in notice.call_args_list},
                             {f'主播{index} 开播了' for index in range(1, 5)})
            self.assertEqual({call.kwargs['rooms'][0]['room_id'] for call in notice.call_args_list},
                             {str(index) for index in range(1, 5)})
            self.assertTrue(all(len(call.kwargs['rooms']) == 1 and call.kwargs['kind'] == 'live'
                                for call in notice.call_args_list))
        window._on_status_updated({str(index): self.status(False) for index in range(1, 5)})
        window.sidebar.apply_pins(['1', '2'])
        for tile in window.wall.tiles:
            tile.set_room(None)
        with patch.object(window, '_place_live_notice_rooms') as place:
            window._on_status_updated({str(index): self.status(True) for index in range(1, 5)})
            notices = [notice for notice in window._notices if hasattr(notice, 'artwork')]
            self.assertEqual(len(notices), 4)
            self.assertEqual(len(window.sidebar.notification_button.center.entries), 4)
            for card in notices:
                rid = card.artwork.room['room_id']
                self.assertEqual(card.timer.isActive(), rid not in ('1', '2'))
                QTest.mouseClick(card.action, Qt.LeftButton)
                self.assertEqual([room['room_id'] for room in place.call_args.args[0]], [rid])
            self.assertEqual(place.call_count, 4)

    def test_recording_uses_main_notice(self):
        window = self.window([])
        window._record_notice('请先选择录制保存目录')
        self.assertEqual(window._result_notice.title.text(), '请先选择录制保存目录')
        self.assertEqual(window._result_notice.timer.interval(), 6000)
        window._closing = True
        with patch('ddm.online_ui.show_result') as result:
            window._record_notice('录制已完成')
            result.assert_not_called()
        window._closing = False


if __name__ == '__main__':
    if len(sys.argv) == 1:
        from checks.widget_cases import run_widget_cases
        raise SystemExit(run_widget_cases(MainNoticesTests, __file__))
    else:
        faulthandler.dump_traceback_later(60, repeat=True)
        try:
            unittest.main(verbosity=2)
        finally:
            faulthandler.cancel_dump_traceback_later()
