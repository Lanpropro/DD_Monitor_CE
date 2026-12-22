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
                self.assertEqual(layout.call_count, 2)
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
            self.assertFalse(tile.controls.geometry().intersects(tile.title_badge.geometry()))
            self.assertTrue(tile.rect().contains(tile.title_badge.geometry()))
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
