"""Isolated startup regressions; native timing is not a live performance claim."""
from contextlib import ExitStack
import os
from pathlib import Path
import runpy
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DDM_NO_SAVE'] = '1'
runpy.run_path(str(ROOT / 'main.py'), run_name='bootstrap')

from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QObject, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from ddm import config, plugins, theme
from ddm.app import MainWindow
from ddm.fullscreen_bar import FullscreenBar
from ddm.player import TilePlayer
from ddm.widgets import Sidebar


class TopLevelShows(QObject):
    def __init__(self):
        super().__init__()
        self.widgets = []
        self.frames = []
        self.native_sizes = []
        self.reparented = []

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.ParentChange and isinstance(watched, QWidget)
                and watched.objectName() in ('Root', 'NavName', 'NavPlatformBadge', 'NavCheck')):
            self.reparented.append(watched.objectName())
        if isinstance(watched, QWidget) and event.type() == QEvent.Show and watched.isWindow():
            self.widgets.append((type(watched).__name__, watched.objectName()))
        if isinstance(watched, MainWindow) and event.type() == QEvent.Paint:
            wall = watched.wall
            tiles = wall.visible_tiles()
            if tiles:
                bounds = tiles[0].geometry()
                for tile in tiles[1:]:
                    bounds = bounds.united(tile.geometry())
                self.frames.append((bounds, wall._corner_area()))
        if (isinstance(watched, MainWindow) and event.type() == QEvent.WinIdChange
                and watched.internalWinId()):
            self.native_sizes.append(watched.size())
        return False


class StartupWindowsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(theme.qss())

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        directory = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(config, 'DATA_ROOT', directory))
        self.stack.enter_context(patch.object(config, 'CONFIG_PATH', str(Path(directory) / 'config.json')))
        self.stack.enter_context(patch.object(plugins, 'DEFAULT_PLUGINS_DIR', str(Path(directory) / 'plugins')))
        self.stack.enter_context(patch.object(plugins.PluginManager, 'load'))
        for method in ('start_all', 'start_tile', 'refresh_status', 'refresh_stats', 'refresh_account',
                       'sync_danmaku', 'load_avatars_for', 'load_room_avatars', 'load_cached_covers',
                       'load_cached_avatars', '_check_startup_update', '_check_startup_plugins'):
            self.stack.enter_context(patch.object(MainWindow, method))
        self.shows = TopLevelShows()
        self.app.installEventFilter(self.shows)
        self.addCleanup(self.app.removeEventFilter, self.shows)

    def test_sidebar_live_filter_survives_close_and_restart(self):
        state = {'rooms': ['1001', '1002'], 'plugins_enabled': [],
                 'settings': {'auto_update': False, 'close_behavior': 'exit'},
                 'ui': {'room_add_followed_live_only': True}}
        for expected in (False, True, False):
            rooms, _ = config.build_rooms(state)
            window = MainWindow(rooms, [], layout_id='1x1', state=state)
            try:
                sidebar = window.sidebar
                nav = sidebar.navigation
                self.assertEqual(sidebar.live_only, expected)
                self.assertEqual(nav.live_button.isChecked(), expected)
                self.assertEqual(nav.all_button.isChecked(), not expected)
                self.assertTrue(window.room_placement.catalog.followed_live_only)
                window._on_status_updated({'1001': {'live': True, 'title': 'Live'},
                                           '1002': {'live': False, 'title': ''}})
                self.assertEqual({item.room['room_id'] for item in sidebar.visible_items()},
                                 {'1001'} if expected else {'1001', '1002'})
                window._save_timer.stop()
                (nav.all_button if expected else nav.live_button).click()
                self.assertTrue(window._save_timer.isActive())
                self.assertEqual(sidebar.live_only, not expected)
                with patch.dict(os.environ, {'DDM_NO_SAVE': ''}):
                    window.close()
                state = config.load()
                self.assertIs(state['ui']['sidebar_live_only'], not expected)
                self.assertTrue(state['ui']['room_add_followed_live_only'])
            finally:
                window.close()
                window.deleteLater()
                self.app.processEvents()

    def test_sidebar_construction_never_shows_detached_header_or_account_windows(self):
        sidebar = Sidebar([])
        try:
            self.assertEqual(self.shows.widgets, [])
            for widget in (sidebar.logo_label, sidebar.title_label,
                           sidebar.subtitle_label, sidebar.account_row):
                self.assertIsNotNone(widget.parentWidget())
        finally:
            sidebar.close()
            sidebar.deleteLater()
            self.app.processEvents()

    def test_settings_preparation_never_shows_detached_viewing_options(self):
        from ddm.dialogs import SettingsDialog

        for scope in ('main', 'all'):
            with self.subTest(scope=scope):
                settings = dict(config.DEFAULT_SETTINGS, bili_viewing_report=True,
                                bili_viewing_scope=scope, bili_viewing_order='remaining',
                                bili_viewing_priority=['1001'])
                self.shows.widgets.clear()
                dialog = SettingsDialog(settings, {}, preview=True, streamer_rooms={'1001': 'Fixture'})
                try:
                    dialog.ensurePolished()
                    dialog.layout().activate()
                    self.app.processEvents()
                    # A detached panel can already have been hidden by reparenting.
                    self.assertEqual(self.shows.widgets, [])
                    page = dialog.general_page
                    options = page.viewing_options
                    self.assertTrue(page.sections.section('viewing').isAncestorOf(options))
                    self.assertEqual(options.isHidden(), scope != 'all')
                    self.assertEqual(options.order.currentData(), 'remaining')
                    self.assertEqual(options.priority, ['1001'])
                finally:
                    dialog.close()
                    dialog.deleteLater()
                    self.app.processEvents()

    def test_startup_builds_follow_rows_under_their_final_parents(self):
        rooms = [{'room_id': str(index), 'uname': 'Test'} for index in range(101, 121)]
        window = MainWindow(rooms, rooms[:4], layout_id='2x2', state={
            'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
        self.addCleanup(window.close)
        self.assertEqual(self.shows.reparented, [])
        sidebar = window.sidebar
        self.assertIs(sidebar.parentWidget(), window.centralWidget())
        self.assertIs(sidebar.list_box.parentWidget(), sidebar.scroll.viewport())
        self.assertEqual(len(sidebar._items), len(rooms))
        for item in sidebar._items:
            self.assertIs(item.check.parentWidget(), item.thumb)
            self.assertIs(item.platform_badge.parentWidget(), item)
            for label in (item.name_label, item.sub, item.badge):
                self.assertIs(label.parentWidget(), item.thumb)
        self.assertFalse(sidebar.card_mode)

    def test_cached_banner_batch_does_not_decode_all_rows_on_gui_thread(self):
        from PySide6.QtGui import QPixmap
        from ddm import images
        rooms = [dict(room_id=str(i)) for i in range(100, 155)]
        with tempfile.TemporaryDirectory() as folder, patch.object(images, 'REPO', folder):
            Path(images.room_banner_path('100')).parent.mkdir(parents=True)
            image = QPixmap(8, 8)
            image.fill(Qt.red)
            for room in rooms:
                self.assertTrue(image.save(images.room_banner_path(room['room_id'])))
            with patch.object(images, 'load_room_banner', wraps=images.load_room_banner) as read:
                sidebar = Sidebar(rooms, card_mode=False)
                self.addCleanup(sidebar.close)
                self.assertLess(read.call_count, len(rooms))
            last, changed = sidebar._items[-1].thumb, sidebar._items[-2].thumb
            image.fill(Qt.blue)
            changed.set_banner(image)
            sidebar.resize(320, 480)
            sidebar.show()
            self.app.processEvents()
            self.assertTrue(sidebar._items[0].thumb._banner_source.toImage().pixelColor(0, 0) == Qt.red)
            self.assertTrue(last.isHidden())
            with patch.object(last, '_render_face', wraps=last._render_face) as draw:
                last.set_face(image)
                draw.assert_not_called()
                self.assertEqual(last.face_pixmap().toImage().pixelColor(0, 0), Qt.blue)
                bar = sidebar.scroll.verticalScrollBar()
                bar.setValue(bar.maximum())
                self.app.processEvents()
                draw.assert_called()
            self.assertEqual(last._banner_source.toImage().pixelColor(0, 0), Qt.red)
            self.assertEqual(changed._banner_source.toImage().pixelColor(0, 0), Qt.blue)

    def test_startup_import_and_scroll_diagnostics_are_anonymous(self):
        from ddm import startup_timing as timing
        trace = timing.StartupTrace()
        with patch.object(timing, '_active', trace), self.assertLogs('ddm.output', level='INFO') as logs:
            trace.enter('sidebar')
            timing.checkpoint('sidebar_header')
            trace.enter('plugins')
            with self.assertRaises(AttributeError), timing.plugin_step('PRIVATE', 'import'):
                raise AttributeError("partially initialized module 'streamlink' has no attribute 'utils' PRIVATE")
            timing.start_details()
            try:
                timing.scroll_event('wheel')
                timing.scroll_event('move')
                timing.scroll_event('move')
                timing.stop_details()
            finally:
                timing.stop_details()
        text = str(logs.output)
        self.assertIn('checkpoint=sidebar_header', text)
        self.assertIn('dependency=streamlink', text)
        self.assertIn('partial=1', text)
        self.assertIn('wheels=1 changes=2', text)
        self.assertNotIn('PRIVATE', text)

    def test_follow_rows_reuse_slots_and_skip_missing_banner_decodes(self):
        from PySide6.QtGui import QPixmap
        from ddm import images
        rooms = [dict(room_id=str(i)) for i in range(100, 115)]
        with tempfile.TemporaryDirectory() as folder, patch.object(images, 'REPO', folder):
            path = Path(images.room_banner_path('100'))
            path.parent.mkdir(parents=True)
            image = QPixmap(8, 8)
            image.fill(Qt.red)
            self.assertTrue(image.save(str(path)))
            with patch.object(images, 'room_banner_files', wraps=images.room_banner_files) as scan:
                sidebar = Sidebar(rooms, card_mode=False)
                self.addCleanup(sidebar.close)
                scan.assert_called_once_with()
            self.assertIsNotNone(sidebar._items[0].thumb._banner_source)
            self.assertIsNone(sidebar._items[1].thumb._banner_source)
            self.assertTrue(image.save(images.room_banner_path('200')))
            self.assertTrue(sidebar.add_room(dict(room_id='200')))
            self.assertIsNotNone(sidebar._items[-1].thumb._banner_source)
        opened = []
        sidebar.addToWallRequested.connect(opened.append)
        for item in sidebar._items:
            item.openRequested.emit(item.room)
        self.assertEqual(opened, [item.room for item in sidebar._items])
        self.assertIs(sidebar.items_control.host, sidebar)
        self.assertGreaterEqual(Sidebar.staticMetaObject.indexOfSlot('_open_follow_room(QVariantMap)'), 0)

    def test_follow_rows_create_optional_controls_only_when_needed(self):
        rooms = [{'room_id': str(i)} for i in range(100, 120)]
        sidebar = Sidebar(rooms, card_mode=True, auto_compact=True, compact_threshold=18)
        self.addCleanup(sidebar.close)
        sidebar.show()
        self.app.processEvents()
        item = sidebar._items[0]
        thumb = item.thumb
        thumb.stop()
        self.assertFalse(item.is_checked())
        for name in ('NavThumbVideo', 'NavThumbHint', 'NavCheck', 'NavLiveDot'):
            self.assertIsNone(sidebar.findChild(QWidget, name), name)
        self.assertFalse(item.name_label.property('cardMode'))
        self.assertEqual(thumb.height(), thumb.LIST_HEIGHT)
        received = []
        sidebar.roomSelected.connect(received.append)
        item.clicked.emit(item.room)
        self.assertEqual(received, [item.room])
        sidebar.set_select_mode(True)
        item.check.click()
        self.assertTrue(item.is_checked())
        sidebar.set_select_mode(False)
        self.assertFalse(item.is_checked())
        item.set_card_mode(True)
        thumb.set_hint('loading')
        self.assertEqual(thumb.hint.text(), 'loading')
        self.assertFalse(thumb.hint.isHidden())
        video = thumb.video
        self.assertIs(video.parentWidget(), thumb)
        self.assertEqual(video.geometry(), thumb.rect())
        thumb.stop()
        self.assertTrue(thumb.hint.isHidden())
        self.assertIs(thumb.video, video)
        item.set_live(True)
        item.set_compact(True)
        self.assertFalse(item.live_dot.isHidden())
        self.assertIs(item.live_dot.parentWidget(), thumb.face)
        item.set_compact(False)
        self.assertTrue(item.live_dot.isHidden())

    def test_first_window_finishes_host_polish_before_plugin_filters(self):
        from PySide6.QtCore import QTimer
        called = []
        QTimer.singleShot(0, lambda: called.append(True))
        rooms = [{'room_id': '1001', 'uname': 'Fixture'}]
        seen = []

        class Watch(QObject):
            def eventFilter(self, widget, event):
                if event.type() == QEvent.PolishRequest and isinstance(widget, QWidget):
                    seen.append(widget.objectName())
                return False

        watch = Watch()
        plugins.PluginManager.load.side_effect = lambda: self.app.installEventFilter(watch)
        self.addCleanup(self.app.removeEventFilter, watch)
        window = MainWindow(rooms, [], layout_id='1x1', state={
            'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
        self.addCleanup(self.app.processEvents)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        self.assertFalse(called)
        QApplication.sendPostedEvents(None, QEvent.PolishRequest)
        self.assertNotIn('NavItem', seen)
        self.assertNotIn('NavThumb', seen)
        self.assertFalse(called)

    def test_initial_composer_keeps_plugin_styles_without_late_repolish(self):
        from PySide6.QtWidgets import QPushButton
        from ddm.plugin_controls import TileControl

        def factory(context):
            widget = QWidget(context.parent)
            widget.setObjectName('DanmakuComposer')
            widget.setStyleSheet('QLineEdit {padding: 2px;}')
            button = QPushButton(widget)
            button.setObjectName('TileCtrl')
            button.setStyleSheet('QPushButton {padding: 4px;}')
            widget.hide()
            controls.extend((widget, button))
            return TileControl(widget)

        controls = []
        def load(manager):
            manager.register_tile_control('fixture', 'input', factory)

        with patch.object(plugins.PluginManager, 'load', load):
            window = MainWindow([], [], layout_id='1x1', state={
                'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
        self.addCleanup(self.app.processEvents)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        self.assertEqual(len(controls), 2)
        before = [widget.styleSheet() for widget in controls]
        QApplication.sendPostedEvents(None, QEvent.PolishRequest)
        self.assertEqual([widget.styleSheet() for widget in controls], before)
        for style, padding in zip(before, ('2px', '4px')):
            self.assertIn(padding, style)
            self.assertIn('overVideo', style)

    def test_startup_styles_large_containers_before_adding_children(self):
        installations = []
        original = QWidget.setStyleSheet

        def record(widget, style):
            if widget.objectName() in ('Root', 'Sidebar', 'WallGrid', 'Tile'):
                installations.append((widget.objectName(), len(widget.findChildren(QWidget))))
            original(widget, style)

        style_changes = []
        send = QApplication.sendEvent

        def track_badge(widget, event):
            if event.type() == QEvent.StyleChange and widget.objectName() in ('BadgeLive', 'BadgeOff'):
                style_changes.append(widget)
            return send(widget, event)

        with patch.object(QWidget, 'setStyleSheet', record), patch.object(QApplication, 'sendEvent', track_badge):
            rooms = [{'room_id': '1001', 'uname': 'Fixture'}]
            window = MainWindow(rooms, rooms, layout_id='2x2', state={
                'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
            self.addCleanup(self.app.processEvents)
            self.addCleanup(window.deleteLater)
            self.addCleanup(window.close)
            window.show()
        item = window.sidebar._items[0]
        self.assertTrue(item.property('onWall'))
        self.assertEqual(item.contentsMargins().left(), 1)
        self.assertEqual(item.contentsMargins().right(), 1)
        self.assertEqual(style_changes, [])
        badge_size = item.badge.size()
        QApplication.sendEvent(item.badge, QEvent(QEvent.StyleChange))
        self.assertEqual(badge_size, item.badge.sizeHint())
        self.assertCountEqual(installations, [('Sidebar', 0), ('WallGrid', 0)] + [('Tile', 0)] * 4)

    def test_first_follow_polish_uses_current_appearance(self):
        from ddm.sidebar_item import NavItem
        theme.signals()
        refreshed = []
        original = theme._refresh_widget_palette

        def track(widget, **kwargs):
            if widget.objectName() in ('NavThumbCover', 'BadgeOff'):
                refreshed.append(widget.objectName())
            return original(widget, **kwargs)

        with patch.object(theme, '_refresh_widget_palette', track):
            item = NavItem({'room_id': '1001', 'uname': 'Fixture'}, 0, banner_files={})
            self.addCleanup(item.deleteLater)
            item.ensurePolished()
        for label in (item.thumb.cover, item.badge):
            self.assertTrue(label.testAttribute(Qt.WA_WState_Polished))
            self.assertEqual(label.property('appearanceLight'), theme.is_light())
        self.assertEqual(refreshed, [])
        item.set_live(True)
        self.assertEqual(item.badge.objectName(), 'BadgeLive')
        item.set_live(False)
        self.assertEqual(item.badge.objectName(), 'BadgeOff')
        self.assertEqual(item.badge.property('appearanceLight'), theme.is_light())

    def test_follow_placeholder_reuses_identical_style(self):
        from ddm.avatar_widgets import FollowAvatar
        from ddm.continuous_corners import source_stylesheet
        face = FollowAvatar('A', 0, 28)
        self.addCleanup(face.deleteLater)
        original = source_stylesheet(face.styleSheet())
        with patch.object(face, 'setStyleSheet', wraps=face.setStyleSheet) as setter:
            face.set_color(None)
            setter.assert_not_called()
        face.set_recording_state('monitoring')
        self.assertEqual(face.styleSheet(), 'background: transparent;')
        face.set_recording_state('')
        self.assertEqual(source_stylesheet(face.styleSheet()), original)
        face.set_size(32)
        self.assertNotEqual(source_stylesheet(face.styleSheet()), original)

    def test_stream_badge_ready_for_binding_and_task_bar_created_on_reveal(self):
        from ddm.bili_intimacy_bar import IntimacyRowView
        rooms = [{'room_id': str(1001 + i), 'uname': 'Fixture'} for i in range(4)]
        window = MainWindow(rooms, rooms, layout_id='2x2', state={
            'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
        self.addCleanup(self.app.processEvents)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        window.resize(1280, 840)
        window.show()
        for tile in window.wall.tiles:
            self.assertTrue(tile.intimacy_bar.isHidden())
            if self.app.platformName() == 'windows':
                self.assertFalse(tile.intimacy_bar.testAttribute(Qt.WA_NativeWindow))
                self.assertFalse(tile.intimacy_bar.internalWinId())
                self.assertTrue(tile.info_rail.internalWinId())
                self.assertFalse(any(part.internalWinId() for part in tile.info_rail.sections))
        tile = window.wall.tiles[0]
        rail = tile.info_rail
        rail_handle = rail.internalWinId()
        if self.app.platformName() == 'windows':
            tile.video.winId()
            self.assertEqual(rail.internalWinId(), rail_handle)
        bar = tile.intimacy_bar
        bar.set_enabled(True)
        bar.set_view(IntimacyRowView('Task', action='Like', action_enabled=True))
        tile.set_controls_visible(True)
        self.assertTrue(bar.like_button.isVisible())
        self.assertTrue(tile.stream_badge.isVisible())
        handle = bar.internalWinId()
        if self.app.platformName() == 'windows':
            self.assertTrue(handle)
        tile.set_controls_visible(False)
        self.assertTrue(bar.isHidden())
        tile.set_controls_visible(True)
        self.assertTrue(bar.isVisible())
        self.assertEqual(bar.internalWinId(), handle)
        if self.app.platformName() == 'windows':
            self.assertEqual(rail.internalWinId(), rail_handle)
            for part in rail.sections:
                self.assertIs(part.parentWidget(), rail)
                self.assertFalse(part.testAttribute(Qt.WA_NativeWindow))
                self.assertFalse(part.internalWinId())

    def test_first_tile_show_needs_no_move_or_handle_repair(self):
        from PySide6.QtGui import QMoveEvent
        window = MainWindow([], [], layout_id='2x2', state={
            'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
        self.addCleanup(self.app.processEvents)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        window.resize(1200, 800)
        window.show()
        for tile in window.wall.tiles:
            with self.subTest(tile=tile.pos()):
                self.assertTrue(tile.isVisible())
                self.assertFalse(tile._move_repaint_timer.isActive())
                self.assertFalse(tile._mask_refresh_timer.isActive())
                self.assertFalse(tile.video.mask().isEmpty())
                self.assertTrue(tile.controls.mask().contains(tile.close_button.geometry().center()))
        tile = window.wall.tiles[0]
        self.app.sendEvent(tile, QMoveEvent(tile.pos(), tile.pos() + QPoint(1, 0)))
        self.assertTrue(tile._move_repaint_timer.isActive())
        self.app.sendEvent(tile.controls, QEvent(QEvent.WinIdChange))
        self.assertTrue(tile._mask_refresh_timer.isActive())
        self.app.processEvents()
        self.assertFalse(tile._move_repaint_timer.isActive())
        self.assertFalse(tile._mask_refresh_timer.isActive())
        self.app.sendEvent(tile, QEvent(QEvent.DevicePixelRatioChange))
        self.assertTrue(tile._mask_refresh_timer.isActive())
        tile.hide()
        self.assertFalse(tile._mask_refresh_timer.isActive())

    def test_native_corner_is_layered_before_first_upload(self):
        if self.app.platformName() != 'windows':
            self.skipTest('Windows native corner')
        import ctypes
        from ctypes import wintypes
        from ddm.video_surface import VideoCorner
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        self.addCleanup(parent.close)
        corner = VideoCorner(parent)
        self.assertFalse(corner.internalWinId())
        parent.show()
        hwnd = wintypes.HWND(int(corner.internalWinId()))
        self.assertTrue(ctypes.windll.user32.GetWindowLongW(hwnd, -20) & 0x80000)
        self.app.processEvents()
        self.app.processEvents()
        self.assertTrue(corner._alpha_uploaded)

    def test_startup_skips_polygon_when_native_mask_succeeds(self):
        from ddm.tile_presentation import TilePresentation
        window = MainWindow([], [], layout_id='1x1', state={
            'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
        self.addCleanup(self.app.processEvents)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        tile = window.wall.tiles[0]
        tile._controls_mask_key = None
        tile.controls.setProperty('overVideo', False)
        with (patch('ddm.tile_presentation.sys.platform', 'win32'),
              patch.object(QApplication, 'platformName', return_value='windows'),
              patch.object(tile.controls, 'internalWinId', return_value=1),
              patch.object(tile, '_apply_native_controls_mask', return_value=True) as native,
              patch.object(TilePresentation, 'top_control_paths', return_value=[]) as paths):
            tile._update_controls_mask()
            native.assert_called_once()
            paths.assert_not_called()
            tile._controls_mask_key = None
            native.return_value = False
            tile._update_controls_mask()
            paths.assert_called_once()

    def test_initial_refreshes_count_from_event_loop_and_skip_closed_window(self):
        pending = []
        with patch('ddm.app.QTimer.singleShot', side_effect=lambda ms, *args: pending.append((ms, args[-1]))):
            window = MainWindow([], [], layout_id='1x1', state={
                'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
            self.addCleanup(self.app.processEvents)
            self.addCleanup(window.deleteLater)
            self.addCleanup(window.close)
            jobs = [window.load_cached_covers, window.load_cached_avatars, window.refresh_account,
                    window.load_room_avatars, window.refresh_status]
            self.assertFalse(any(callback is job for _, callback in pending for job in jobs))
            start, = [callback for ms, callback in pending
                      if not ms and callback == window._schedule_startup_refreshes]
            pending.clear()
            window._startup_update_timer.stop()
            audit = window._audio_audit_timer
            self.assertTrue(audit.isActive())
            with patch.object(audit, 'start', wraps=audit.start) as restart:
                start()
                restart.assert_called_once_with()
            self.assertEqual(audit.interval(), 2000)
            self.assertFalse(window._startup_update_timer.isActive())
            for delay, job in zip((120, 120, 560, 400, 300), jobs):
                self.assertEqual(len(pending), 1)
                ms, callback = pending.pop()
                self.assertEqual(ms, delay)
                callback()
                job.assert_called_once_with()
            self.assertFalse(pending)
            audit.stop()
            start()
            self.assertFalse(audit.isActive())
            window.close()
            _, callback = pending.pop()
            callback()
            self.assertFalse(pending)
            for job in jobs:
                job.assert_called_once_with()

    def test_first_local_stylesheet_applies_theme_without_second_polish(self):
        theme.signals()
        widget = QWidget()
        self.addCleanup(widget.close)
        widget.setObjectName('Sidebar')
        with patch.object(theme, '_refresh_widget_palette', wraps=theme._refresh_widget_palette) as refresh:
            widget.ensurePolished()
        self.assertEqual(widget.property('appearanceLight'), theme.is_light())
        self.assertIn('#Sidebar[skinBackground=', widget.styleSheet())
        self.assertFalse(any(call.args[0] is widget for call in refresh.call_args_list))

    def test_text_refresh_keeps_overlay_geometry_without_repositioning(self):
        sidebar = Sidebar([dict(room_id='1', uname='Initial', title='old')])
        self.addCleanup(sidebar.deleteLater)
        self.addCleanup(sidebar.close)
        sidebar.show()
        self.app.processEvents()
        item = sidebar.items()[0]
        thumb = item.thumb
        before = [w.geometry() for w in thumb._overlay_widgets]
        with patch.object(thumb, '_layout_overlay', wraps=thumb._layout_overlay) as layout:
            item.set_title('Long title ' * 25)
            item.set_uname('New nickname')
            self.assertEqual(item.sub._full_text, 'Long title ' * 25)
            self.assertEqual(item.name_label._full_text, 'New nickname')
            self.assertEqual(before, [w.geometry() for w in thumb._overlay_widgets])
            layout.assert_not_called()
            item.set_live(True)
            self.assertEqual(item.badge.text(), '直播中')
            layout.assert_called_once()

    def test_round_surfaces_skip_discarded_paths_and_preserve_color_changes(self):
        from ddm import continuous_corners as corners
        from PySide6.QtGui import QPainter, QPixmap, QColor
        px = QPixmap(28, 28)
        for color in ('#abcdef', '#123456'):
            with patch.object(corners, 'continuous_path', wraps=corners.continuous_path) as path:
                with QPainter(px) as painter:
                    corners._draw_surface(painter, px.rect(),
                                          {'border-radius': '14px', 'background': color}, self.app.palette())
                self.assertEqual(px.toImage().pixelColor(14, 14), QColor(color))
                path.assert_not_called()

    def test_first_window_diagnostics_are_bounded_and_detach(self):
        from ddm import startup_timing
        from ddm.startup_response import StartupResponse, stack_key
        window = MainWindow([{'room_id': str(n)} for n in range(30)], [], layout_id='1x1',
                            state={'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        self.addCleanup(startup_timing.stop_details)
        window.resize(900, 640)
        with self.assertLogs('ddm.output', level='INFO') as logs:
            startup_timing.start_details()
            original_notify = self.app.notify
            monitor = StartupResponse(window)
            window.show()
            self.assertTrue(monitor.beat.isActive())
            window.sidebar.scroll.verticalScrollBar().setValue(30)
            with startup_timing.step('mpv_bind'):
                QTest.qWait(25)
            from PySide6.QtCore import QCoreApplication
            class PrivateName(QObject):
                def event(self, event):
                    if event.type() == QEvent.User:
                        import time
                        time.sleep(.035)
                        return True
                    return super().event(event)
            QCoreApplication.sendEvent(PrivateName(), QEvent(QEvent.User))
            window.grab()
            monitor.sampler.tick -= .35
            monitor.pulse()
            monitor.finish()
            monitor.finish()
        self.assertFalse(monitor.beat.isActive())
        self.assertFalse(monitor.sampler.worker.is_alive())
        self.assertEqual(monitor.scroll.connections, [])
        text = '\n'.join(logs.output)
        self.assertEqual(self.app.notify, original_notify)
        self.assertIn('event=Other target=Other', text)
        self.assertNotIn('PrivateName', text)
        self.assertIn('surface_count=', text)
        self.assertIsNone(startup_timing.surface_observer)
        self.assertIn(' paint_ms=', text)
        self.assertRegex(text, r'first_paint_ms=[0-9]+')
        self.assertIn('job=mpv_bind', text)
        self.assertIn('changes=1', text)
        self.assertIn('over250=1', text)
        self.assertEqual(text.count('response_end'), 1)
        self.assertNotIn('PRIVATE', stack_key([{'file': 'C:/PRIVATE.py', 'line': 1}]))
        self.assertIn('player:219', stack_key([{'file': 'ddm/player.py', 'line': 219}]))

    def test_startup_plugin_breakdown_is_anonymous_and_bounded(self):
        from ddm import startup_timing as timing
        with self.assertLogs('ddm.output', level='INFO') as logs:
            timing.start_details()
            self.addCleanup(timing.stop_details)
            timing.begin()
            try:
                timing.phase('plugins')
                with timing.plugin_step('PRIVATE', 'import'):
                    pass
                for _ in range(2):
                    with timing.plugin_step('PRIVATE', 'controls'):
                        pass
                for i in range(40):
                    with timing.plugin_step('PRIVATE' + str(i), 'load'):
                        pass
            finally:
                timing.finish()
        lines = [s for s in logs.output if '[启动插件]' in s]
        self.assertEqual(len(lines), 32)
        self.assertIn('plugin=1 import_cpu_ms=', str(logs.output))
        self.assertNotIn('PRIVATE', str(logs.output))
        self.assertRegex(lines[0], r'index=1 import_ms=\d+\.\d load_ms=0\.0 controls_ms=\d+\.\d calls=2$')

    def test_first_window_sampler_skips_healthy_ticks_and_stops_without_notify(self):
        from ddm import startup_timing as timing
        notify = vars(self.app).get('notify')
        stop = Mock()
        stop.is_set.return_value = False
        stop.wait.side_effect = [False, False, False, True]
        frame = SimpleNamespace(f_code=SimpleNamespace(co_filename='C:/private/ddm/room_images.py'),
                                f_lineno=123, f_back=None)
        with patch.object(sys, '_current_frames', return_value={42: frame}) as frames, \
                patch.object(timing.time, 'perf_counter', side_effect=[10.03, 10.5, 26.]), \
                self.assertLogs('ddm.output', level='INFO') as results:
            timing._sample_response(42, 10., lambda: 10., stop)
        frames.assert_called_once_with()
        self.assertEqual(len(results.output), 1)
        self.assertIn('stage=event_loop elapsed_ms=500 at=room_images:123', results.output[0])
        self.assertNotIn('private', results.output[0])
        self.assertIs(vars(self.app).get('notify'), notify)

    def test_startup_samples_only_source_location_and_stops(self):
        from ddm import startup_timing
        trace = startup_timing.StartupTrace()
        trace.enter('sidebar_rows')
        trace.done.wait = Mock(side_effect=[False, True])
        frame = SimpleNamespace(f_code=SimpleNamespace(co_filename='C:/private/ddm/sidebar_item.py'),
                                f_lineno=126, f_back=None)
        with patch.object(sys, '_current_frames', return_value={trace.owner: frame}), \
                patch.object(startup_timing.time, 'perf_counter', return_value=trace.started + 2), \
                self.assertLogs('ddm.output', level='INFO') as results:
            trace.sample()
        self.assertEqual(len(results.output), 1)
        self.assertIn('stage=sidebar_rows', results.output[0])
        self.assertIn('at=sidebar_item:126', results.output[0])
        self.assertNotIn('private', results.output[0])

    def test_startup_reuses_platform_icons_and_installs_input_on_first_show(self):
        from ddm import sidebar_item
        state = {'rooms': ['1001', '1002'], 'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}}
        rooms, wall = config.build_rooms(state)
        with patch.object(sidebar_item, 'platform_icon', wraps=sidebar_item.platform_icon) as load:
            window = MainWindow(rooms, wall, layout_id='1x1', state=state)
        try:
            load.assert_called_once()
            first, second = window.sidebar._items
            self.assertEqual(first.platform_badge.icon.cacheKey(), second.platform_badge.icon.cacheKey())
            self.assertIsNot(first.platform_badge.icon, second.platform_badge.icon)
            self.assertFalse(window.sidebar.navigation._listening)
            self.assertFalse(getattr(window, '_shortcut_wheel_filter', False))
            window.show()
            self.assertTrue(window.sidebar.navigation._listening)
            self.assertTrue(window._shortcut_wheel_filter)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_startup_timing_ends_without_parent_paint(self):
        from ddm import startup_timing
        trace = startup_timing.begin()
        self.addCleanup(startup_timing.finish)
        with self.assertLogs('ddm.output', level='INFO') as captured:
            startup_timing.phase('show')
            startup_timing.phase('event_loop')
            self.assertFalse(trace.done.is_set())
            QTest.qWait(50)
            self.assertTrue(trace.done.is_set())
            startup_timing.finish()  # app.exec() has returned
        self.assertIn('event_loop', trace.stages)
        self.assertEqual(sum('[启动分段]' in line for line in captured.output), 1)

    def test_startup_318_follows_16_tiles(self):
        from ddm import startup_timing
        # The suite-wide recorder would route every child event through Python.
        self.app.removeEventFilter(self.shows)
        ids = [str(40000000 + i) for i in range(318)]
        state = {'rooms': ids, 'wall': [{'room_id': rid} for rid in ids[:16]],
                 'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}}
        captured = self.stack.enter_context(self.assertLogs('ddm.output', level='INFO'))
        trace = startup_timing.begin()
        self.addCleanup(startup_timing.finish)
        startup_timing.phase('rooms')
        rooms, wall = config.build_rooms(state)
        startup_timing.phase('window')
        with patch.dict(os.environ, DDM_SETTINGS_PROCESS='0'):
            window = MainWindow(rooms, wall, layout_id='custom_grid16_169', state=state)
        window.installEventFilter(self.shows)
        try:
            startup_timing.phase('show')
            window.show_initial_maximized()
            startup_timing.phase('event_loop')
            for _ in range(100):
                if trace.done.is_set():
                    break
                QTest.qWait(10)
            print(*(line for line in captured.output if '[启动' in line), sep='\n', flush=True)
            self.assertEqual(sum('[启动分段]' in line for line in captured.output), 1)
            self.assertTrue(any('[启动插件] index=1 ' in line and line.endswith(' calls=16')
                                for line in captured.output))
            self.assertNotIn(ids[0], '\n'.join(line for line in captured.output if '[启动' in line))
            self.assertTrue(trace.done.is_set())
            self.assertTrue(self.shows.frames)
            self.assertEqual(len(window.wall.visible_tiles()), 16)
            self.assertEqual([t.room['room_id'] for t in window.wall.tiles[:16]], ids[:16])
            self.assertCountEqual([r['room_id'] for r in window.sidebar.rooms()], ids)
            for phase in ('sidebar_rows', 'wall', 'layout', 'plugins', 'room_sync', 'show', 'first_turn'):
                self.assertIn(phase, trace.stages)
            print('startup318', round(sum(t[0] for t in trace.stages.values()), 1), trace.stages, flush=True)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_settings_warmup_starts_before_first_paint_without_showing_a_window(self):
        with patch.dict(os.environ, DDM_SETTINGS_PROCESS='1'), patch('ddm.settings_process.SettingsProcess.warm') as warm:
            window = MainWindow([], [], layout_id='1x1', state={
                'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
            try:
                warm.assert_called_once_with()
                self.app.processEvents()
                warm.assert_called_once_with()
                self.assertFalse(window._settings_process.visible)
                self.assertIsNone(window._settings_process.pending)
            finally:
                window.close()
                window.deleteLater()
                self.app.processEvents()

    def test_startup_sets_saved_icon_on_window_and_first_tray_icon(self):
        from ddm import app_icon, system_tray
        from selfcheck_system_tray import FakeTray

        self.addCleanup(self.app.setWindowIcon, self.app.windowIcon())
        # Model a generic/stale application-wide icon at the start of an upgrade.
        self.app.setWindowIcon(app_icon.load_icon('f'))
        with patch.object(system_tray, 'QSystemTrayIcon', FakeTray):
            for saved, expected_style in (({}, 'd'), ({'app_icon_style': 'b'}, 'b'),
                                          ({'app_icon_style': 'f'}, 'f')):
                with self.subTest(style=expected_style):
                    window = MainWindow([], [], layout_id='1x1', state={
                        'plugins_enabled': [], 'settings': {'close_behavior': 'exit', **saved}})
                    try:
                        expected = app_icon.load_icon(expected_style).pixmap(32, 32).toImage()
                        self.assertEqual(window.windowIcon().pixmap(32, 32).toImage(), expected)
                        self.assertEqual(window._tray.icon.current_icon.pixmap(32, 32).toImage(), expected)
                        if self.app.platformName() == 'windows':
                            import ctypes
                            from ctypes import wintypes
                            send = ctypes.windll.user32.SendMessageW
                            send.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
                            send.restype = ctypes.c_ssize_t
                            self.assertTrue(send(int(window.winId()), 0x007f, 1, 0))  # WM_GETICON / ICON_BIG
                    finally:
                        window.close()
                        window.deleteLater()
                        self.app.processEvents()

    def layout_window(self, state):
        window = MainWindow(*config.build_rooms(state), state=state)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        return window

    def test_legacy_layout_only_fills_a_missing_direction(self):
        for ui, expected in (({'layout': 'main3'}, 'main3'),
                             ({'layout': 'main3', 'layout_landscape': '2x2'}, '2x2')):
            window = self.layout_window({'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}, 'ui': ui})
            self.assertEqual(window.wall.layout_id, expected)
            self.assertNotIn('layout', window.state['ui'])
            window.close()

    def test_builtin_layout_autosaves_and_survives_restart(self):
        window = self.layout_window({'plugins_enabled': [], 'settings': {'close_behavior': 'exit'},
                                     'ui': {'layout_landscape': 'main3'}})
        self.assertEqual(window.wall.layout_id, 'main3')
        self.assertFalse(window._save_timer.isActive())
        with patch.dict(os.environ, {'DDM_NO_SAVE': ''}):
            window.sidebar.layoutChosen.emit('2x2')
            self.assertTrue(window._save_timer.isActive())
            QTest.qWait(window._save_timer.interval() + 200)
            self.assertEqual(config.load()['ui']['layout_landscape'], '2x2')
            window.close()
        self.assertEqual(self.layout_window(config.load()).wall.layout_id, '2x2')

    def test_orientation_mapping_survives_normal_close_and_restart(self):
        portrait = QWidget()
        portrait.resize(400, 560)
        state = {'plugins_enabled': [], 'settings': {'close_behavior': 'exit'},
                 'geometry': bytes(portrait.saveGeometry().toBase64()).decode('ascii'),
                 'ui': {'layout_landscape': 'main3', 'layout_portrait': 'portrait_main4'}}
        window = self.layout_window(state)
        self.assertEqual(window.wall.layout_id, 'portrait_main4')
        window.resize(760, 480)
        window._apply_orientation()
        self.assertEqual(window.wall.layout_id, 'main4')
        with patch.dict(os.environ, {'DDM_NO_SAVE': ''}):
            window.close()
        saved = config.load()
        self.assertEqual(saved['ui']['layout_landscape'], 'main4')
        self.assertEqual(saved['ui']['layout_portrait'], 'portrait_main4')
        self.assertEqual(self.layout_window(saved).wall.layout_id, 'main4')

    def test_startup_restores_normal_geometry_saved_on_close(self):
        state = {'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit'}}
        source = MainWindow([], [], layout_id='1x1', state=state)
        source.setAttribute(Qt.WA_ShowWithoutActivating)
        source.show()
        area = source.screen().availableGeometry()
        source.resize(round(area.width() * .7), round(area.height() * .7))
        source.move(area.center() - source.rect().center())
        self.app.processEvents()
        expected = source.geometry()
        expected_pos = source.pos()
        with patch.dict(os.environ, {'DDM_NO_SAVE': ''}):
            source.close()
        restored = MainWindow([], [], state=config.load())
        restored.setAttribute(Qt.WA_ShowWithoutActivating)
        try:
            restored.show_initial_maximized()
            self.app.processEvents()
            self.assertFalse(restored.isMaximized(), 'Saved normal state must survive startup')
            self.assertFalse(restored.windowFlags() & Qt.FramelessWindowHint)
            self.assertFalse(restored.property('appWindowChrome'))
            if self.app.platformName() == 'windows':
                import ctypes
                from ctypes import wintypes
                style = ctypes.windll.user32.GetWindowLongW(wintypes.HWND(int(restored.winId())), -16)
                self.assertEqual(style & 0x00c00000, 0x00c00000, 'Main window needs the native WS_CAPTION')
            self.assertLessEqual(abs(restored.width() - expected.width()), 1)
            self.assertLessEqual(abs(restored.height() - expected.height()), 1)
            self.assertLessEqual(abs(restored.x() - expected_pos.x()), 2)
            self.assertLessEqual(abs(restored.y() - expected_pos.y()), 2)
            self.assert_wall_filled(restored)
        finally:
            restored.close()
            self.app.processEvents()

    def test_initial_maximize_keeps_a_smaller_normal_restore_rectangle(self):
        window = MainWindow([], [], layout_id='1x1', state={
            'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit'}})
        window.resize(850, 600)
        window.setAttribute(Qt.WA_ShowWithoutActivating)
        expected = window.size()
        try:
            window.show_initial_maximized()
            self.app.processEvents()
            self.assertTrue(window.isMaximized())
            window.showNormal()
            self.app.processEvents()
            self.assertLessEqual(abs(window.width() - expected.width()), 1)
            self.assertLessEqual(abs(window.height() - expected.height()), 1)
        finally:
            window.close()
            self.app.processEvents()

    def test_saved_maximized_state_keeps_normal_size_after_restart(self):
        source = MainWindow([], [], layout_id='1x1', state={
            'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit'}})
        source.setAttribute(Qt.WA_ShowWithoutActivating)
        area = source.screen().availableGeometry()
        source.resize(min(850, area.width() - 80), min(600, area.height() - 80))
        source.showMaximized()
        self.app.processEvents()
        expected = source.normalGeometry().size()
        with patch.dict(os.environ, {'DDM_NO_SAVE': ''}):
            source.close()
        restored = MainWindow([], [], state=config.load())
        restored.setAttribute(Qt.WA_ShowWithoutActivating)
        try:
            restored.show_initial_maximized()
            self.app.processEvents()
            self.assertTrue(restored.isMaximized())
            restored.showNormal()
            self.app.processEvents()
            self.assertLessEqual(abs(restored.width() - expected.width()), 1)
            self.assertLessEqual(abs(restored.height() - expected.height()), 1)
            QTest.qWait(350)  # Ordinary restore uses the existing resize settlement timer.
            self.assert_wall_filled(restored)
        finally:
            restored.close()
            self.app.processEvents()

    def test_startup_discards_stale_fullscreen_only(self):
        for maximized in (False, True):
            with self.subTest(maximized=maximized):
                source = QWidget()
                area = source.screen().availableGeometry()
                source.setGeometry(area.x() + 42, area.y() + 60,
                                   min(1050, area.width() - 100), min(690, area.height() - 140))
                flags = Qt.WindowMaximized if maximized else Qt.WindowNoState
                source.setWindowState(flags | Qt.WindowFullScreen)
                geometry = bytes(source.saveGeometry().toBase64()).decode('ascii')
                source.close()
                window = MainWindow([], [], layout_id='1x1', state={
                    'geometry': geometry, 'plugins_enabled': [],
                    'settings': {'auto_update': False, 'close_behavior': 'exit'}})
                try:
                    self.assertTrue(window._geometry_restored)
                    self.assertIsNone(window._fullscreen_tile)
                    self.assertFalse(window.isFullScreen())
                    self.assertEqual(window.isMaximized(), maximized)
                    expected = source.normalGeometry().size().expandedTo(window.minimumSize())
                    self.assertEqual(window.normalGeometry().size(), expected)
                    self.assertEqual(window.normalGeometry().topLeft(), source.normalGeometry().topLeft())
                finally:
                    window.close()

    def test_pending_fullscreen_restore_never_overwrites_windowed_geometry(self):
        window = MainWindow([], [], layout_id='1x1', state={
            'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit'}})
        window.setGeometry(42, 60, 660, 460)
        window.setWindowState(Qt.WindowMaximized)
        before = window.current_state()['geometry']
        try:
            # Windows can still report both flags after the presentation has ended.
            window.setWindowState(Qt.WindowMaximized | Qt.WindowFullScreen)
            with patch.object(config, 'save') as save:
                window._save_timer.timeout.emit()
            self.assertEqual(save.call_args.args[0]['geometry'], before)
            self.assertTrue(window.isFullScreen(), 'Saving must not resize the active window')
            window.setWindowState(Qt.WindowNoState)
            window.resize(710, 500)
            after = window.current_state()['geometry']
            self.assertNotEqual(after, before)
            window.setWindowState(Qt.WindowFullScreen)
            with patch.dict(os.environ, {'DDM_NO_SAVE': ''}):
                window.close()
            self.assertEqual(config.load()['geometry'], after)
        finally:
            if not window._closing:
                window.close()

    def test_exit_from_tray_during_fullscreen_preserves_maximized_window(self):
        if self.app.platformName() != 'windows':
            self.skipTest('Windows native fullscreen frame')
        from ddm import system_tray
        from dev.selfcheck_system_tray import FakeTray

        with patch.object(system_tray, 'QSystemTrayIcon', FakeTray), \
                patch.dict(os.environ, {'DDM_NO_SAVE': '', 'DDM_FULLSCREEN_WINDOW_CAPTURE': '1'}):
            window = MainWindow([], [dict(room_id='1001', live=True, uname='Fixture')],
                                layout_id='1x1', state={'plugins_enabled': [], 'settings': {
                                    'auto_update': False, 'close_behavior': 'tray'}})
            window.setAttribute(Qt.WA_ShowWithoutActivating)
            try:
                window.showMaximized()
                self.app.processEvents()
                self.assertTrue(window.isMaximized())
                expected = window.current_state()['geometry']
                window._on_fullscreen(window.wall.tiles[0])
                self.app.processEvents()
                self.assertIsNotNone(window._fullscreen_presentation._maximized_frame)
                window.close()
                self.assertFalse(window.isVisible())
                self.assertFalse(window._closing)
                self.assertEqual(config.load()['geometry'], expected)
                window._tray.request_exit()
                self.assertTrue(window._closing)
                self.assertEqual(config.load()['geometry'], expected)
            finally:
                if not window._closing:
                    window._tray.request_exit()
                self.app.processEvents()

    def test_invalid_saved_geometry_uses_initial_maximized_default(self):
        window = MainWindow([], [], layout_id='1x1', state={
            'geometry': 'invalid', 'plugins_enabled': [],
            'settings': {'auto_update': False, 'close_behavior': 'exit'}})
        window.setAttribute(Qt.WA_ShowWithoutActivating)
        try:
            self.assertFalse(window._geometry_restored)
            window.show_initial_maximized()
            self.app.processEvents()
            self.assertTrue(window.isMaximized())
        finally:
            window.close()
            self.app.processEvents()

    def test_preview_native_window_keeps_other_cards_alien(self):
        window = QWidget(None, Qt.WindowDoesNotAcceptFocus)
        window.setAttribute(Qt.WA_ShowWithoutActivating)
        sidebar = Sidebar([dict(room_id=str(i), uname=f'Fixture {i}') for i in range(24)], window)
        sidebar.setGeometry(0, 0, 248, 600)
        window.resize(500, 650)
        window.move(-20000, -20000)
        try:
            window.show()
            self.app.processEvents()
            first, other = sidebar.items()[:2]
            self.assertFalse(other.testAttribute(Qt.WA_NativeWindow))
            flag = Qt.AA_DontCreateNativeWidgetSiblings
            previous = QApplication.testAttribute(flag)
            with patch('ddm.player.mpv.MPV'):
                player = TilePlayer(first.thumb.video, silent=True)
                player.bind()
                self.assertTrue(first.thumb.video.internalWinId())
                self.assertEqual(QApplication.testAttribute(flag), previous)
                first.thumb.video.show()
                self.app.processEvents()
                player.release()
            self.assertFalse(first.testAttribute(Qt.WA_NativeWindow))
            self.assertFalse(first.thumb.testAttribute(Qt.WA_NativeWindow))
            self.assertFalse(other.testAttribute(Qt.WA_NativeWindow), 'One preview must not promote the whole list')
            self.assertFalse(other.thumb.video.testAttribute(Qt.WA_NativeWindow))
            self.assertFalse(other.internalWinId())
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_startup_skips_idle_icon_drag_and_merges_cover_sweeps(self):
        from ddm.sidebar_icon_drag import SidebarIconDrag
        sidebar = Sidebar([dict(room_id=str(i)) for i in range(40)])
        self.addCleanup(sidebar.deleteLater)
        self.addCleanup(sidebar.close)
        sidebar.resize(250, 480)
        sidebar.show()
        self.app.processEvents()
        bar = sidebar.scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 30)
        with patch.object(SidebarIconDrag, 'eventFilter', return_value=False) as drag, \
                patch.object(sidebar.items_control, 'refresh_visible_covers') as refresh:
            self.app.sendEvent(sidebar, QEvent(QEvent.User))
            drag.assert_not_called()
            with patch.object(sidebar.navigation.icon_drag, 'source', sidebar.navigation.follow_button):
                event = QEvent(QEvent.User)
                sidebar.navigation.eventFilter(sidebar, event)
                drag.assert_called_once_with(sidebar, event)
            for i in range(1, 31):
                bar.setValue(i)
            self.app.processEvents()
            refresh.assert_called_once()
            bar.setValue(0)
            self.app.processEvents()
            self.assertEqual(refresh.call_count, 2)

    def test_cached_covers_polish_offscreen_labels_only_on_reveal(self):
        from PySide6.QtGui import QPixmap
        from ddm import sidebar_thumbnail
        sidebar = Sidebar([dict(room_id=str(i)) for i in range(40)])
        self.addCleanup(sidebar.deleteLater)
        self.addCleanup(sidebar.close)
        sidebar.resize(250, 480)
        sidebar.set_card_mode(False)
        sidebar.show()
        self.app.processEvents()
        item = sidebar.items()[-1]
        thumb = item.thumb
        self.assertTrue(thumb.visibleRegion().isEmpty())
        image = QPixmap(120, 72)
        image.fill(Qt.red)
        with patch.object(sidebar_thumbnail, '_repolish', wraps=sidebar_thumbnail._repolish) as polish:
            thumb.set_cover(image)
            self.assertTrue(thumb._cover_dirty)
            polish.assert_not_called()
            bar = sidebar.scroll.verticalScrollBar()
            bar.setValue(bar.maximum())
            QTest.qWait(80)
            self.assertFalse(thumb.visibleRegion().isEmpty())
            self.assertFalse(thumb._cover_dirty)
            self.assertEqual(thumb.cover.pixmap().size(), thumb.size())
            self.assertTrue(item.name_label.property('roomBackdrop'))
            self.assertTrue(item.sub.property('roomBackdrop'))
            self.assertEqual(polish.call_count, 2)
            thumb.set_compact_background(False)
            self.assertFalse(item.name_label.property('roomBackdrop'))
            self.assertTrue(thumb.cover.isHidden())

    def test_unchanged_status_does_not_repolish_or_relayout_cards(self):
        sidebar = Sidebar([dict(room_id='1', uname='Fixture', title='Title', live=False)])
        item = sidebar.items()[0]
        try:
            with patch('ddm.sidebar_item._repolish') as polish, \
                    patch.object(item.thumb, '_layout_overlay') as layout:
                item.set_live(False)
                item.set_title('Title')
                item.set_uname('Fixture')
                sidebar._sync_count()
                polish.assert_not_called()
                layout.assert_not_called()
                # Tiles may already have mutated the shared model: compare displayed state.
                item.room.update(live=True, title='New', uname='Renamed')
                item.set_live(True)
                layout.assert_called_once()
                self.assertEqual(item.sub._full_text, 'New')
                item.set_title('New')
                layout.assert_called_once()
                item.set_uname('Renamed')
                self.assertEqual(item.badge.text(), '直播中')
                self.assertEqual(item.sub._full_text, 'New')
                self.assertEqual(item.name_label._full_text, 'Renamed')
                self.assertEqual(polish.call_count, 1)
                layout.assert_called_once()  # Only the badge change affects geometry.
        finally:
            sidebar.close()
            sidebar.deleteLater()
            self.app.processEvents()

    def test_startup_starts_one_current_tile_per_event_loop_turn_and_stops_on_close(self):
        tiles = [object(), object(), object()]
        host = SimpleNamespace(_closing=False, wall=SimpleNamespace(tiles=tiles[:]),
            players={tiles[1]: object()}, _resolvers={}, start_tile=Mock())
        from ddm.stream_playback import StreamPlayback
        host.stream_playback = StreamPlayback(host)
        callbacks = []
        with patch('ddm.app.QTimer.singleShot', side_effect=lambda delay, context, callback: callbacks.append(callback)):
            MainWindow._start_startup_tiles(host)
            host.start_tile.assert_not_called()
            callbacks.pop(0)()
            host.start_tile.assert_called_once_with(tiles[0])
            self.assertEqual(len(callbacks), 1)
            callbacks.pop(0)()
            self.assertEqual([call.args[0] for call in host.start_tile.call_args_list], [tiles[0], tiles[2]])
            self.assertEqual(callbacks, [])
            host.start_tile.reset_mock()
            MainWindow._start_startup_tiles(host)
            host._closing = True
            callbacks.pop(0)()
            host.start_tile.assert_not_called()
            self.assertEqual(callbacks, [])

    def test_first_show_and_resize_fill_wall_before_the_settle_timer(self):
        for identifier, size in (('corner', (1600, 900)), ('2x2', (1600, 900)),
                                 ('portrait_main6', (850, 1400))):
            with self.subTest(layout=identifier):
                window = MainWindow([], [], layout_id=identifier, state={
                    'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit'}})
                try:
                    window.move(-20000, -20000)
                    window.resize(*size)
                    window.show()
                    self.app.processEvents()
                    self.assert_wall_filled(window)
                    window.resize(size[0] + 60, size[1] + 40)
                    # Ordinary resizing must still settle after the first paint.
                    QTest.qWait(350)
                    self.assert_wall_filled(window)
                    self.assertFalse(window._resize_dirty)
                    window.hide()
                    window.show()
                    QTest.qWait(350)
                    self.assert_wall_filled(window)
                finally:
                    window.close()
                    self.app.processEvents()

    def test_initial_maximize_does_not_enter_interactive_resize_mode(self):
        window = MainWindow([], [], layout_id='corner', state={
            'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit'}})
        try:
            window.resize(1600, 900)
            window.showMaximized()
            self.assertFalse(window.wall._interactive_resize)
            self.assertFalse(window._resize_dirty)
            self.assert_wall_filled(window)
            self.app.processEvents()
            self.assert_wall_filled(window)
            QTest.qWait(350)
            self.assert_wall_filled(window)
            self.assertTrue(self.shows.frames)
            for bounds, area in self.shows.frames:
                self.assertEqual(bounds, area, 'A startup frame used stale pane geometry')
        finally:
            window.close()
            self.app.processEvents()

    def test_badge_refresh_coalesces_only_pending_events(self):
        from ddm.video_surface import VideoCorner
        corner = VideoCorner(None)
        self.addCleanup(corner.deleteLater)
        with patch.object(corner, 'refresh_theme') as refresh:
            corner.event(QEvent(QEvent.WinIdChange))
            corner.event(QEvent(QEvent.DevicePixelRatioChange))
            self.app.processEvents()
            refresh.assert_called_once_with()
            corner.event(QEvent(QEvent.WinIdChange))
            self.app.processEvents()
            self.assertEqual(refresh.call_count, 2)

    def test_main_window_filters_route_input_and_skip_layout(self):
        from PySide6.QtGui import QFocusEvent
        window = MainWindow([], [], layout_id='single', state={
            'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
        self.addCleanup(self.app.processEvents)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        window.show()
        nav = window.sidebar.navigation
        panels = window.wall.control_bar_occlusion
        router = window.shortcut_control
        with patch.object(nav, 'eventFilter', wraps=nav.eventFilter) as dispatch:
            router.eventFilter(window, QEvent(QEvent.LayoutRequest))
            dispatch.assert_not_called()
            router.eventFilter(window, QFocusEvent(QEvent.FocusIn, Qt.TabFocusReason))
            dispatch.assert_called_once()
            with patch.object(nav.icon_drag, 'source', window), patch.object(
                    nav.icon_drag, 'eventFilter', return_value=True):
                self.assertTrue(router.eventFilter(window, QEvent(QEvent.MouseMove)))
        if panels is not None:
            with patch.object(panels, 'eventFilter', return_value=False) as panel_event:
                router.eventFilter(window, QEvent(QEvent.LayoutRequest))
                panel_event.assert_not_called()
                router.eventFilter(window, QEvent(QEvent.Move))
                panel_event.assert_called_once()
                panels.stop_watching()
                router.eventFilter(window, QEvent(QEvent.Move))
                panel_event.assert_called_once()
                panels.start_watching()
                router.eventFilter(window, QEvent(QEvent.Resize))
                self.assertEqual(panel_event.call_count, 2)

    def test_search_warmup_requires_user_intent_and_runs_once(self):
        from PySide6.QtGui import QFocusEvent
        from ddm.search import warm_pinyin
        from threading import Thread
        window = MainWindow([], [], layout_id='single', state={
            'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
        self.addCleanup(self.app.processEvents)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        sidebar = window.sidebar
        tasks = []
        start = Thread.start

        def record(worker):
            if worker.name == 'pinyin-warmup':
                tasks.append(worker)
            else:
                start(worker)

        warm_pinyin.cache_clear()
        self.addCleanup(warm_pinyin.cache_clear)
        with patch.object(Thread, 'start', record):
            window.show()
            self.app.processEvents()
            nav = sidebar.navigation
            nav.eventFilter(sidebar.search, QFocusEvent(QEvent.FocusIn, Qt.ActiveWindowFocusReason))
            nav.eventFilter(sidebar.toggle_button, QFocusEvent(QEvent.FocusIn, Qt.TabFocusReason))
            self.assertFalse(tasks)
            # Another test may already have run a real query in this process.
            with patch.dict(sys.modules):
                sys.modules.pop('pypinyin', None)
                self.app.sendEvent(sidebar.search, QFocusEvent(QEvent.FocusIn, Qt.TabFocusReason))
                self.assertEqual(len(tasks), 1)
                sidebar.focus_search()
                self.assertEqual(len(tasks), 1)
                warm_pinyin.cache_clear()
                QTest.mouseClick(sidebar.search, Qt.LeftButton)
                self.assertEqual(len(tasks), 2)
                warm_pinyin.cache_clear()
                sidebar.set_collapsed(True, animate=False)
                sidebar.focus_search()
                self.assertEqual(len(tasks), 3)
                nav.search_popup.dismiss()

    def test_idle_tile_raises_once_but_resume_still_restacks(self):
        window = MainWindow([], [], layout_id='single', state={
            'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
        self.addCleanup(self.app.processEvents)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        window.show()
        tile = window.wall.tiles[0]
        tile.room = {'room_id': '1234', 'live': False}
        with patch.object(tile, 'raise_overlays', wraps=tile.raise_overlays) as raised:
            tile.set_offline()
            raised.assert_called_once_with()
            tile.set_video_active(True)
            tile.set_paused(True)
            raised.reset_mock()
            tile.set_paused(False)
            self.assertTrue(raised.called)
            self.assertFalse(tile.video_danmaku.paused)

    def test_cached_avatar_refresh_only_visits_relevant_panes(self):
        from PySide6.QtGui import QPixmap
        rooms = [{'room_id': str(i), 'uname': f'room{i}'} for i in range(1, 18)]
        window = MainWindow(rooms, rooms[:4], layout_id='2x2', state={
            'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
        self.addCleanup(self.app.processEvents)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        window.show()
        wall = window.wall
        picker = wall.danmaku.source_picker
        images = window.room_images
        picture = QPixmap(16, 16)
        picture.fill(Qt.red)
        def deliver(rid):
            images._pending['avatar', rid] = picture
            images._flush_cache()
        with patch.object(picker, 'refresh', wraps=picker.refresh) as refresh:
            deliver('1')
            refresh.assert_not_called()
            self.assertEqual(window.sidebar._items[0].thumb.face_pixmap().cacheKey(), picture.cacheKey())
            window.configure_wall_panes({3: wall.tiles[0]})
            refresh.reset_mock()
            deliver('17')
            refresh.assert_not_called()
            deliver('1')
            refresh.assert_called_once_with()
            self.assertEqual(picker.anchor.face_key, picture.cacheKey())
            self.assertEqual(picker.buttons[wall.tiles[0]].face_key, picture.cacheKey())
            refresh.reset_mock()
            updated = QPixmap(16, 16)
            updated.fill(Qt.blue)
            window._on_room_avatar('17', updated)
            refresh.assert_not_called()
            self.assertEqual(window.sidebar._items[-1].thumb.face_pixmap().cacheKey(), updated.cacheKey())
            window._on_room_avatar('1', updated)
            refresh.assert_called_once_with()
            self.assertEqual(picker.anchor.face_key, updated.cacheKey())

    def test_offline_tiles_clear_state_without_reentrant_paint_delivery(self):
        window = MainWindow([], [], layout_id='single', state={
            'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit'}})
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.resize(900, 600)
        class Paints(QObject):
            def __init__(self):
                super().__init__()
                self.seen = []
            def eventFilter(self, watched, event):
                if (event.type() == QEvent.Paint and isinstance(watched, QWidget)
                        and (watched is window or window.isAncestorOf(watched))):
                    self.seen.append(type(watched).__name__)
                return False
        paints = Paints()
        try:
            window.show()
            self.app.processEvents()
            tile = window.wall.tiles[0]
            tile.room = {'room_id': 'fixture:offline', 'live': True}
            tile.set_video_active(True)
            tile.set_buffering(True)
            self.app.processEvents()
            self.app.installEventFilter(paints)
            for _ in range(3):
                tile.set_offline()
            self.assertEqual(paints.seen, [], 'Offline initialization must not synchronously paint the window')
            self.assertFalse(tile.room['live'])
            self.assertFalse(tile._player_active)
            self.assertFalse(tile._buffering)
            self.assertIsNone(tile._cover_source)
            self.assertTrue(tile.cover.isVisible())
            self.app.processEvents()
            self.assertTrue(paints.seen, 'Queued clearing must still be painted on the next event-loop turn')
            self.assertEqual(tile.offline_room_status.text(), '已下播')
            self.assertTrue(tile.offline_room_actions.isVisible())
            self.assertTrue(tile.replace_room_button.isEnabled())
        finally:
            self.app.removeEventFilter(paints)
            window.close()
            self.app.processEvents()

    def test_hidden_construction_does_not_create_native_video_windows(self):
        window = MainWindow([], [], layout_id='corner', state={
            'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit'}})
        try:
            self.assertEqual(int(window.internalWinId()), 0)
            self.assertTrue(all(int(tile.video.internalWinId()) == 0 for tile in window.wall.tiles))
        finally:
            window.close()
            self.app.processEvents()

    def test_wall_hover_shows_controls_before_native_enter_and_keeps_idle_hiding(self):
        window = MainWindow([], [], layout_id='corner', state={
            'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit'}})
        window.move(-10000, -10000)
        window.show()
        self.app.processEvents()
        first, second = window.wall.visible_tiles()[:2]
        try:
            timer = window._wall_control_hover.timer
            self.assertEqual(timer.timerType(), Qt.PreciseTimer)
            self.assertLess(timer.interval(), 16)
            with patch('ddm.tile_controls.QCursor') as cursor, \
                    patch.object(window, 'isActiveWindow', return_value=True) as active:
                for tile in (first, second):
                    tile._normal_hover_active = False
                    tile.set_controls_visible(False)
                self.assertFalse(first._control_hover_timer.isActive())
                cursor.pos.return_value = first.mapToGlobal(first.video.geometry().center())
                active.return_value = False
                QTest.qWait(75)
                self.assertFalse(first.controls.isVisible())
                active.return_value = True
                QTest.qWait(75)
                self.assertTrue(first.controls.isVisible())

                first._control_last_move -= first.CONTROL_IDLE_SECONDS + 1
                QTest.qWait(100)
                self.assertFalse(first.controls.isVisible())
                self.assertTrue(first._control_hover_timer.isActive())

                # An active idle timer must not delay a new movement until its next tick.
                cursor.pos.return_value = cursor.pos.return_value + QPoint(2, 0)
                window._wall_control_hover.sync()
                self.assertTrue(first.controls.isVisible())

                cursor.pos.return_value = second.mapToGlobal(second.video.geometry().center())
                QTest.qWait(100)
                self.assertTrue(second.controls.isVisible())
                self.assertFalse(first._control_hover_timer.isActive())

                window.hide()
                self.assertFalse(window._wall_control_hover.timer.isActive())
        finally:
            window.close()
            self.app.processEvents()

    def test_fullscreen_cancels_preview_and_ignores_covered_sidebar(self):
        from selfcheck_preview_scroll import Player, Resolver
        from PySide6.QtGui import QCursor

        class Pending(Resolver):
            def isRunning(self):
                return False

        rooms = [dict(room_id=str(i), uname='Fixture', live=True) for i in (1001, 1002)]
        window = MainWindow(rooms, [dict(rooms[0])], layout_id='1x1', state={
            'plugins_enabled': [], 'settings': {'close_behavior': 'exit', 'preview_on_hover': True}})
        sidebar, preview = window.sidebar, window.hover_preview
        item = sidebar._items[1]
        try:
            window.resize(1200, 800)
            window.show()
            self.app.processEvents()
            point = item.mapToGlobal(item.rect().center())
            with (patch.object(QCursor, 'pos', return_value=point),
                  patch('ddm.preview.StreamResolver', Pending),
                  patch('ddm.preview.TilePlayer', Player),
                  patch('ddm.sidebar_thumbnail.TilePlayer', Player)):
                sidebar._sync_pointer_hover()
                preview._begin_resolve()
                pending = preview._resolver
                self.assertIsNotNone(pending)
                window._on_fullscreen(window.wall.tiles[0])
                self.assertTrue(pending.cancelled)
                pending.resolved.emit('1002', 'fixture', 80, 'web', [])
                sidebar._sync_pointer_hover()
                sidebar.previewHovered.emit(item.room)
                self.assertIsNone(sidebar._pointer_hover_item)
                self.assertFalse(preview._delay.isActive())
                self.assertFalse(preview._resolve_delay.isActive())
                self.assertIsNone(preview._resolver)
                self.assertFalse(preview._popup.isVisible())
                self.assertFalse(item.thumb.video.isVisible())
                window._exit_fullscreen()
                sidebar._sync_pointer_hover()
                self.assertTrue(preview._delay.isActive())
                self.assertTrue(preview.enabled)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_windowed_hover_reveals_bar_without_relaying_out_video(self):
        window = MainWindow([], [], layout_id='corner', state={
            'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit',
                                                'windowed_auto_hide_controls': True}})
        window.move(-10000, -10000)
        window.show()
        self.app.processEvents()
        tile = window.wall.visible_tiles()[0]
        try:
            tile.resize(200, 188)
            tile.set_room(dict(room_id="123", uname="主播", title="标题"))
            tile.bottom.set_fullscreen(False, windowed_overlay=True)
            tile.set_controls_visible(False)
            self.assertFalse(tile.bottom.controls_exposed())
            with patch.object(tile, '_layout_areas', wraps=tile._layout_areas) as layout:
                tile.set_controls_visible(True)
                layout.assert_not_called()
            self.assertTrue(tile.bottom.controls_exposed())
            self.assertTrue(tile.controls.isVisible())
            self.assertFalse(tile.title_badge.isVisible())
            with patch.object(tile, '_layout_areas') as layout, patch.object(tile, 'raise_overlays') as raise_all:
                tile.set_live(True)
                tile.set_watched("12345")
                tile.set_uname_title("改名", "改题")
                layout.assert_not_called()
                raise_all.assert_not_called()
                self.assertIn("12345", tile.stream_badge.toolTip())
                self.assertEqual(tile.title_badge.title, "改题")
                self.assertFalse(tile.title_badge.isVisible())
            tile.resize(720, 360)
            tile.set_controls_visible(False)
            tile.set_controls_visible(True)
            self.assertTrue(tile.title_badge.isVisible())
            title = tile.title_badge
            bounds = title.rect().translated(title.mapTo(tile, QPoint()))
            self.assertFalse(tile.controls.geometry().intersects(bounds))
            self.assertTrue(tile.rect().contains(bounds))
        finally:
            window.close()
            self.app.processEvents()

    def test_video_mouse_move_wakes_controls_without_tile_enter_or_timer_tick(self):
        window = MainWindow([], [], layout_id='corner', state={
            'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit'}})
        window.setAttribute(Qt.WA_ShowWithoutActivating)
        window.move(-10000, -10000)
        window.show()
        self.app.processEvents()
        tile = window.wall.visible_tiles()[0]
        try:
            window._wall_control_hover.timer.stop()
            tile._normal_hover_active = False
            tile.set_controls_visible(False)
            point = tile.video.rect().center()
            global_point = tile.video.mapToGlobal(point)
            with patch('ddm.tile_controls.QCursor') as cursor:
                cursor.pos.return_value = global_point
                event = QMouseEvent(QEvent.MouseMove, QPointF(point), QPointF(global_point),
                                    Qt.NoButton, Qt.NoButton, Qt.NoModifier)
                self.app.sendEvent(tile.video, event)
            self.assertTrue(tile.controls.isVisible())
            self.assertTrue(tile.video.hasMouseTracking())
        finally:
            window.close()
            self.app.processEvents()

    def test_normal_bars_do_not_filter_unrelated_wall_events(self):
        window = MainWindow([], [], layout_id='corner', state={
            'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit'}})
        try:
            calls = []
            with patch.object(FullscreenBar, 'eventFilter', lambda self, watched, event: calls.append(watched) or False):
                self.app.sendEvent(window.wall, QEvent(QEvent.User))
            self.assertEqual(calls, [])
        finally:
            window.close()
            self.app.processEvents()

    def test_overlay_bar_tracks_its_controls_without_filtering_new_plugin_widgets(self):
        owner = QWidget()
        tile = QWidget(owner)
        received = []

        class ObservedBar(FullscreenBar):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.User:
                    received.append(watched)
                return super().eventFilter(watched, event)

        bar = ObservedBar(tile)
        owner.installEventFilter(bar)
        try:
            plugin = QWidget()
            plugin.setParent(owner)
            plugin_child = QWidget()
            plugin_child.setParent(plugin)
            control = QWidget()
            control.setParent(bar)
            button = QWidget()
            button.setParent(control)
            for widget in (plugin, plugin_child, control, button):
                self.app.sendEvent(widget, QEvent(QEvent.User))
            self.assertEqual(received, [control, button])
        finally:
            owner.deleteLater()
            self.app.processEvents()

    @unittest.skipUnless(sys.platform == 'win32', 'Native Windows visibility order')
    def test_native_maximized_client_is_ready_before_first_paint(self):
        if self.app.platformName() != 'windows':
            self.skipTest('Requires Windows Qt on an isolated desktop')
        import ctypes
        from ctypes import wintypes
        class Visibility(QAbstractNativeEventFilter):
            def __init__(self):
                super().__init__()
                self.frames = []

            def nativeEventFilter(self, kind, message):
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == 0x000f and msg.hWnd == window.internalWinId():  # WM_PAINT
                    user32 = ctypes.windll.user32
                    if user32.IsWindowVisible(wintypes.HWND(msg.hWnd)):
                        bounds = wintypes.RECT()
                        user32.GetClientRect(wintypes.HWND(msg.hWnd), ctypes.byref(bounds))
                        scale = window.devicePixelRatioF()
                        self.frames.append(((bounds.right, bounds.bottom),
                            (round(window.width()*scale), round(window.height()*scale))))
                return False, 0
        window = MainWindow([], [], layout_id='corner', state={
            'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit'}})
        capture = Visibility()
        self.app.installNativeEventFilter(capture)
        try:
            window.show_initial_maximized()
            self.app.processEvents()
            self.assertTrue(capture.frames)
            self.assertTrue(self.shows.native_sizes)
            # Window-position messages may precede Qt's size handling. Validate
            # the actual native paint frames while preserving normal geometry.
            for native, logical in capture.frames:
                self.assertTrue(all(abs(a-b) <= 1 for a,b in zip(native,logical)), capture.frames)
            self.assert_wall_filled(window)
            self.assertTrue(self.shows.frames)
            for bounds, area in self.shows.frames:
                self.assertEqual(bounds, area, 'A visible startup frame used stale pane geometry')
        finally:
            self.app.removeNativeEventFilter(capture)
            window.close()
            self.app.processEvents()

    def assert_wall_filled(self, window):
        wall = window.wall
        tiles = wall.visible_tiles()
        self.assertTrue(tiles)
        bounds = tiles[0].geometry()
        for tile in tiles[1:]:
            bounds = bounds.united(tile.geometry())
        self.assertEqual(bounds, wall._corner_area())


if __name__ == '__main__':
    unittest.main()
