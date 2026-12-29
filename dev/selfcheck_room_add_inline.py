"""Inline add integration with real controls, isolated data and deferred fake room lookups."""
from contextlib import ExitStack
import ctypes
from ctypes import wintypes
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QAbstractAnimation, QCoreApplication, QEvent, QMimeData, QPoint, QRect, Qt, QTimer, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QPixmap
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QBoxLayout, QWidget
from ddm import config, images, motion, theme
from ddm.sidebar_widgets import Sidebar
from ddm.room_catalog import RoomCatalog
from ddm.room_add_panel import RoomAddPanel
from ddm.room_add_input import normalize_room_lines, normalize_room_text
from ddm.avatar_widgets import circular_pixmap
from ddm.room_placement import RoomPlacement
from ddm.room_list_import import RoomListImport
from ddm.plugin_types import RoomInfo, RoomList
from ddm.wall_widgets import WallGrid
from ddm.window_fullscreen import set_window_topmost
from selfcheck_room_add_entry import Resolver


class InlineRoomAddTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.stack = ExitStack()
        directory = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(config, 'DATA_ROOT', directory))
        self.stack.enter_context(patch.object(config, 'CONFIG_PATH', str(Path(directory) / 'config.json')))
        self.stack.enter_context(patch.object(images, 'REPO', directory))
        self.stack.enter_context(patch.object(motion, 'enabled', return_value=False))
        self.stack.enter_context(patch('ddm.online_ui.show_result'))
        self.host = QWidget()
        self.host.resize(1000, 800)
        self.box = QBoxLayout(QBoxLayout.LeftToRight, self.host)
        self.host.sidebar = Sidebar([dict(room_id='old', uname='测试关注', live=False)], self.host, auto_compact=False)
        self.wall = QWidget()
        self.box.addWidget(self.host.sidebar)
        self.box.addWidget(self.wall, 1)
        self.host._closing = False
        self.host._platform_info_running = set()
        self.host.plugins = SimpleNamespace(platforms={}, platform_for=lambda _rid: None)
        self.host._normalize_room_input = lambda text: None
        self.host._on_room_added = Mock()
        self.catalog = RoomCatalog(self.host)
        self.host.show()
        Resolver.created = []
        self.pump()

    def tearDown(self):
        self.host._closing = True
        self.host.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.stack.close()

    def pump(self):
        for _ in range(6):
            self.app.processEvents()

    def panel_geometry(self, panel):
        return QRect(self.host.mapFromGlobal(panel.mapToGlobal(QPoint())), panel.size())

    def open(self, target=None):
        self.catalog.open_add_room(target_tile=target, resolver_type=Resolver)
        self.pump()
        return self.catalog._add_panel

    def portrait(self):
        self.box.setDirection(QBoxLayout.TopToBottom)
        self.host.resize(480, 900)
        self.host.sidebar.set_side('top')
        self.pump()

    def install_wall(self):
        host = self.host
        wall = WallGrid([], 'grid4', host)
        self.box.replaceWidget(self.wall, wall)
        self.wall.deleteLater()
        self.wall = host.wall = wall
        host.settings = {}
        host.recorder = Mock()
        host._stop_tile = Mock()
        host.start_tile = Mock()
        host.load_avatars_for = Mock()
        host._refresh_meta = Mock()
        host._save_timer = Mock()
        host._tile_of = lambda rid: next((tile for tile in wall.tiles if tile.room.get('room_id') == rid), None)
        host.room_placement = RoomPlacement(host)
        host._prepare_room = host.room_placement.prepare_room
        host._on_room_added.side_effect = lambda room, **kwargs: self.catalog.on_room_added(
            room, max_tiles=4, **kwargs)
        wall.addRoomRequested.connect(lambda target: self.catalog.open_add_room(
            target_tile=target, resolver_type=Resolver))
        wall.show()
        self.pump()
        return wall

    @staticmethod
    def choices(picker):
        model = picker.model
        return [index for row in range(model.rowCount()) for column in range(model.columnCount())
                if (index := model.index(row, column)).data(Qt.UserRole)]

    def test_escape_closes_editor_with_host_restore_shortcut(self):
        from PySide6.QtGui import QKeySequence, QShortcut
        shortcut = QShortcut(QKeySequence(Qt.Key_Escape), self.host)
        restored = QSignalSpy(shortcut.activated)
        with patch.object(motion, 'enabled', return_value=True):
            panel = self.open()
            QTest.keyClick(panel.entry, Qt.Key_Escape)
            self.assertFalse(panel.isVisible())
            self.assertEqual(restored.count(), 0)
            self.assertEqual(panel.windowOpacity(), 1.)

    def test_dismissing_add_panel_from_empty_tile_returns_focus_to_its_button(self):
        wall = self.install_wall()
        button = wall.tiles[0].add_room_button
        search = self.host.sidebar.search
        for method in ('close button', 'Escape'):
            with self.subTest(method=method):
                QTest.mouseClick(button, Qt.LeftButton)
                self.pump()
                panel = self.catalog._add_panel
                self.assertIs(self.app.focusWidget(), panel.entry)
                focused = []

                def record_focus(_old, new):
                    focused.append(new)

                self.app.focusChanged.connect(record_focus)
                try:
                    if method == 'close button':
                        QTest.mouseClick(panel.close_button, Qt.LeftButton)
                    else:
                        QTest.keyClick(panel.entry, Qt.Key_Escape)
                    self.pump()
                finally:
                    self.app.focusChanged.disconnect(record_focus)
                self.assertFalse(panel.isVisible())
                self.assertNotIn(search, focused)
                self.assertIs(self.app.focusWidget(), button)

        QTest.mouseClick(button, Qt.LeftButton)
        self.pump()
        QTest.mouseClick(search, Qt.LeftButton)
        self.pump()
        self.assertFalse(panel.isVisible())
        self.assertIs(self.app.focusWidget(), search)

    def test_dismissing_add_panel_from_sidebar_plus_returns_focus_to_plus(self):
        sidebar = self.host.sidebar
        sidebar.addRoomClicked.connect(lambda: self.catalog.open_add_room(resolver_type=Resolver))
        for collapsed in (False, True):
            with self.subTest(collapsed=collapsed):
                sidebar.set_collapsed(collapsed, animate=False)
                self.pump()
                button = sidebar.navigation.collapsed_add_button if collapsed else sidebar.navigation.add_button
                self.assertTrue(button.isVisible())
                QTest.mouseClick(button, Qt.LeftButton)
                self.pump()
                panel = self.catalog._add_panel
                self.assertIs(self.app.focusWidget(), panel.entry)
                focused = QSignalSpy(self.app.focusChanged)
                QTest.mouseClick(panel.close_button, Qt.LeftButton)
                self.pump()
                self.assertFalse(panel.isVisible())
                self.assertNotIn(sidebar.search, [focused.at(i)[1] for i in range(focused.count())])
                self.assertIs(self.app.focusWidget(), button)

        sidebar.set_collapsed(False, animate=False)
        self.pump()
        QTest.mouseClick(sidebar.navigation.add_button, Qt.LeftButton)
        QTest.mouseClick(sidebar.search, Qt.LeftButton)
        self.pump()
        self.assertFalse(panel.isVisible())
        self.assertIs(self.app.focusWidget(), sidebar.search)

    def test_profile_normalization_keeps_panel_open_on_transient_owner_hide(self):
        panel = self.open()
        dismissed = QSignalSpy(panel.dismissed)
        url = 'https://www.douyin.com/user/MS4wLjABAAAAfixture_profile'
        observations = []

        def normalize(text):
            observations.append(text)
            QApplication.sendEvent(self.host, QEvent(QEvent.Hide))
            observations.append(dismissed.count())
            self.pump()
            observations.append(panel.isVisible())
            raise ValueError('主页读取已取消')

        self.host._normalize_room_input = normalize
        panel.entry.setPlainText(url)
        panel.submit_button.click()
        self.assertEqual(observations, [url, 0, True])
        self.assertEqual(panel.entry.toPlainText(), url)
        self.assertIn('主页读取已取消', panel.error.text())

        self.host.hide()
        self.pump()
        self.assertEqual(dismissed.count(), 1)
        self.assertTrue(panel.isHidden())

    def test_sidebar_plus_turns_clockwise_while_opening_once(self):
        sidebar = self.host.sidebar
        button = sidebar.navigation.add_button
        sidebar.addRoomClicked.connect(lambda: self.catalog.open_add_room(resolver_type=Resolver))
        requests = QSignalSpy(sidebar.addRoomClicked)
        turn = button._turn

        with patch.object(motion, 'enabled', return_value=True):
            QTest.mouseClick(button, Qt.LeftButton)
            self.assertEqual(turn.state(), QAbstractAnimation.Running)
            panel = self.catalog._add_panel
            self.assertTrue(panel.isVisible())
            self.assertEqual(requests.count(), 1)
            start = button.grab().toImage()
            turn.setCurrentTime(turn.duration() // 4)
            self.assertGreater(button._angle, 0)
            self.assertLess(button._angle, 45)
            self.assertNotEqual(button.grab().toImage(), start)
            elapsed = turn.currentTime()
            QTest.mouseClick(button, Qt.LeftButton)
            self.assertEqual(turn.currentTime(), elapsed)
            self.assertEqual(requests.count(), 1)
            QTest.mousePress(button, Qt.LeftButton)
            QTest.qWait(turn.duration() + 60)
            QTest.mouseRelease(button, Qt.LeftButton)
            self.assertEqual(turn.state(), QAbstractAnimation.Stopped)
            self.assertEqual(button._angle, 45)
            self.assertEqual(requests.count(), 1)
            self.assertTrue(panel.isVisible())
            self.assertGreaterEqual(self.panel_geometry(panel).left(), sidebar.geometry().right())
            self.assertIs(self.app.focusWidget(), panel.entry)

            panel.close_editor()
            turn.setCurrentTime(turn.duration() // 4)
            returning_angle = button._angle
            self.assertGreater(returning_angle, 0)
            self.assertLess(returning_angle, 45)
            QTest.mouseClick(button, Qt.LeftButton)
            self.assertAlmostEqual(button._angle, returning_angle)
            self.assertTrue(panel.isVisible())
            self.assertEqual(turn.state(), QAbstractAnimation.Running)
            turn.setCurrentTime(turn.duration())
            self.assertTrue(panel.isVisible())
            self.assertEqual(button._angle, 45)
            self.assertEqual(requests.count(), 2)

    def test_sidebar_plus_turns_back_after_each_panel_dismissal(self):
        sidebar = self.host.sidebar
        button = sidebar.navigation.add_button
        sidebar.addRoomClicked.connect(lambda: self.catalog.open_add_room(resolver_type=Resolver))
        turn = button._turn
        with patch.object(motion, 'enabled', return_value=True):
            for method in ('close button', 'Escape', 'outside click', 'rotated plus', 'window close'):
                with self.subTest(method=method):
                    QTest.mouseClick(button, Qt.LeftButton)
                    turn.setCurrentTime(turn.duration())
                    panel = self.catalog._add_panel
                    self.assertTrue(panel.isVisible())
                    self.assertEqual(button._angle, 45)
                    if method == 'Escape':
                        QTest.keyClick(panel.entry, Qt.Key_Escape)
                    elif method == 'window close':
                        panel.close()
                    else:
                        target = {'close button': panel.close_button, 'outside click': sidebar.search,
                                  'rotated plus': button}[method]
                        QTest.mouseClick(target, Qt.LeftButton)
                    self.assertFalse(panel.isVisible())
                    self.assertEqual(turn.state(), QAbstractAnimation.Running)
                    self.assertEqual(button._angle, 45)
                    turn.setCurrentTime(turn.duration() // 4)
                    self.assertGreater(button._angle, 0)
                    self.assertLess(button._angle, 45)
                    turn.setCurrentTime(turn.duration())
                    self.assertEqual(button._angle, 0)
                    self.assertFalse(panel.isVisible())

    def test_sidebar_plus_skips_or_cancels_turn_for_other_input(self):
        sidebar = self.host.sidebar
        button = sidebar.navigation.add_button
        sidebar.addRoomClicked.connect(lambda: self.catalog.open_add_room(resolver_type=Resolver))
        requests = QSignalSpy(sidebar.addRoomClicked)
        turn = button._turn

        QTest.mouseClick(button, Qt.LeftButton)  # System animation disabled.
        self.assertEqual(requests.count(), 1)
        self.assertEqual(turn.state(), QAbstractAnimation.Stopped)
        self.assertEqual(button._angle, 45)
        panel = self.catalog._add_panel
        panel.close_editor()
        self.assertEqual(turn.state(), QAbstractAnimation.Stopped)
        self.assertEqual(button._angle, 0)
        with patch.object(motion, 'enabled', return_value=True):
            QTest.keyClick(button, Qt.Key_Space)
            self.assertEqual(requests.count(), 2)
            self.assertEqual(turn.state(), QAbstractAnimation.Stopped)
            self.assertEqual(button._angle, 45)
            panel.close_editor()
            turn.setCurrentTime(turn.duration())
            for method, cancel in (
                    ('outside click', lambda: QTest.mouseClick(sidebar.search, Qt.LeftButton)),
                    ('Escape', lambda: QTest.keyClick(panel.entry, Qt.Key_Escape)),
                    ('hide', self.host.hide)):
                with self.subTest(method=method):
                    before = requests.count()
                    QTest.mouseClick(button, Qt.LeftButton)
                    self.assertEqual(turn.state(), QAbstractAnimation.Running)
                    self.assertTrue(panel.isVisible())
                    cancel()
                    if method == 'hide':
                        self.pump()
                    self.assertFalse(panel.isVisible())
                    if turn.state() == QAbstractAnimation.Running:
                        turn.setCurrentTime(turn.duration())
                    self.assertEqual(turn.state(), QAbstractAnimation.Stopped)
                    self.assertEqual(button._angle, 0)
                    self.assertEqual(requests.count(), before + 1)

    def test_native_replacement_panel_stays_above_a_bar_that_lost_its_owner(self):
        if self.app.platformName() != 'windows':
            self.skipTest('requires Windows window composition')
        tile = self.install_wall().tiles[0]
        tile.set_room({'room_id': 'fixture', 'uname': '测试直播', 'live': True})
        self.host.settings['windowed_transparent_controls'] = True
        tile._layout_areas()
        bar = tile.bottom
        self.assertTrue(bar.qt_composited)
        bar.hide()
        panel = self.open(tile)
        panel.followed_toggle.setChecked(True)
        self.pump()
        self.assertTrue(panel.followed.isVisible())
        self.assertTrue(panel.frameGeometry().intersects(bar.geometry()))
        bar.hide()

        user32 = ctypes.windll.user32
        get_window = user32.GetWindow
        get_window.argtypes = (wintypes.HWND, wintypes.UINT)
        get_window.restype = wintypes.HWND
        set_window_long = user32.SetWindowLongPtrW
        set_window_long.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
        set_window_long.restype = ctypes.c_ssize_t
        bar_handle = int(bar.winId())
        set_window_long(bar_handle, -8, 0)  # GWLP_HWNDPARENT
        set_window_topmost(bar, True)
        self.assertIsNone(get_window(bar_handle, 4))  # GW_OWNER

        bar.show()
        self.pump()
        self.assertEqual(get_window(bar_handle, 4), int(self.host.winId()))
        above = get_window(bar_handle, 3)  # GW_HWNDPREV
        while above and above != int(panel.winId()):
            above = get_window(above, 3)
        self.assertEqual(above, int(panel.winId()))
        self.assertTrue(bar.isVisible())
        panel.close_editor()
        self.assertTrue(bar.isVisible())

    def test_native_panel_composes_on_an_owned_surface_with_complete_border(self):
        if self.app.platformName() != 'windows':
            self.skipTest('requires Windows window composition')
        wall = self.install_wall()
        tile = wall.tiles[0]
        tile.set_room({'room_id': 'fixture', 'uname': '测试直播', 'live': True})
        tile.video.winId()
        tile.stream_badge.show()
        tile.stream_badge.raise_()
        self.assertTrue(tile.stream_badge.isVisible())
        sidebar = self.host.sidebar
        sidebar.addRoomClicked.connect(lambda: self.catalog.open_add_room(resolver_type=Resolver))

        user32 = ctypes.windll.user32
        user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
        user32.GetWindow.restype = wintypes.HWND
        user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.GetWindowLongW.restype = ctypes.c_long
        owner = int(self.host.winId())
        painted = []
        paint = RoomAddPanel.paintEvent

        def record_paint(panel, event):
            painted.append(event.rect())
            paint(panel, event)

        with patch.object(RoomAddPanel, 'paintEvent', record_paint):
            QTest.mouseClick(sidebar.navigation.add_button, Qt.LeftButton)
            self.pump()
        panel = self.catalog._add_panel
        self.assertTrue(panel.isWindow())
        hwnd = int(panel.winId())
        self.assertEqual(user32.GetAncestor(hwnd, 2), hwnd)  # GA_ROOT
        self.assertEqual(user32.GetWindow(hwnd, 4), owner)  # GW_OWNER
        self.assertTrue(user32.GetWindowLongW(hwnd, -20) & 0x00080000)  # WS_EX_LAYERED
        self.assertEqual(painted[:1], [panel.rect()])
        self.assertFalse(panel.entry.internalWinId() or panel.entry.viewport().internalWinId())
        image = panel.grab().toImage()
        scale = image.devicePixelRatioF()
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
        # Both borders and the interior must exist in the same panel backing store.
        self.assertGreater(image.pixelColor(0, round(28 * scale)).alpha(), 125)
        self.assertGreater(image.pixelColor(round(28 * scale), 0).alpha(), 125)
        self.assertEqual(image.pixelColor(round(24 * scale), round(30 * scale)).alpha(), 255)
        self.pump()
        self.assertIs(self.app.focusWidget(), panel.entry)

        relative = self.panel_geometry(panel)
        self.host.move(self.host.pos() + QPoint(31, 23))
        self.pump()
        self.assertEqual(self.panel_geometry(panel), relative)
        self.host.resize(650, 540)
        self.pump()
        self.assertTrue(self.host.rect().contains(self.panel_geometry(panel)))
        self.host.hide()
        self.pump()
        self.assertFalse(panel.isVisible())

    def test_live_filter_restores_saved_value_and_keeps_last_choice(self):
        wall = self.install_wall()
        self.host.state = {'ui': {'room_add_followed_live_only': True}}
        self.catalog = RoomCatalog(self.host)
        self.host.sidebar.add_rooms([dict(room_id='1002', uname='正在直播', live=True)])
        panel = self.open(wall.tiles[0])
        QTest.mouseClick(panel.followed_toggle, Qt.LeftButton)
        self.pump()
        self.assertTrue(panel.followed.live_only.isChecked())
        self.assertEqual([index.data() for index in self.choices(panel.followed)], ['正在直播'])
        self.host._save_timer.start.assert_not_called()
        QTest.mouseClick(panel.followed.live_only, Qt.LeftButton)
        self.assertFalse(self.catalog.followed_live_only)
        self.host._save_timer.start.assert_called_once_with()
        panel.close_editor()
        self.open(wall.tiles[1])
        QTest.mouseClick(panel.followed_toggle, Qt.LeftButton)
        self.assertFalse(panel.followed.live_only.isChecked())
        self.assertEqual({index.data() for index in self.choices(panel.followed)}, {'测试关注', '正在直播'})

    def test_empty_slot_expands_grouped_follows_and_places_offline_room_without_lookup(self):
        wall = self.install_wall()
        occupied = dict(room_id='old', uname='测试关注', live=False)
        chosen = dict(room_id='huya:321', display_room_id='7654', uname='星空主播', live=False)
        self.host.sidebar.add_rooms([chosen, dict(room_id='1002', uname='路人', live=True)])
        folder = self.host.sidebar.create_folder('赛事')
        self.host.sidebar.move_to_folder([chosen['room_id']], folder)
        wall.tiles[0].set_room(dict(occupied))
        target = wall.tiles[3]
        panel = self.open()
        self.assertTrue(panel.followed_toggle.isHidden())
        panel.close_editor()
        QTest.mouseClick(target.add_room_button, Qt.LeftButton)
        self.pump()
        self.assertIs(self.catalog._add_target, target)
        self.assertTrue(panel.followed_toggle.isVisible())
        self.assertEqual(panel.followed_toggle.y(), panel.import_button.y())
        self.assertGreater(panel.followed_toggle.x(), panel.import_button.x())
        self.assertEqual(panel.followed_toggle.accessibleName(), '从关注列表选择')
        self.assertIsNone(panel.followed)
        panel.entry.setPlainText('https://live.bilibili.com/1003')
        collapsed = self.panel_geometry(panel)
        QTest.mouseClick(panel.followed_toggle, Qt.LeftButton)
        self.pump()
        self.assertTrue(panel.followed.isVisible())
        self.assertFalse(panel.followed.live_only.isChecked())
        self.assertEqual(self.panel_geometry(panel).y(), collapsed.y())
        self.assertGreater(panel.height(), collapsed.height())
        self.assertTrue(self.host.rect().contains(self.panel_geometry(panel)))
        self.assertEqual({index.data() for index in self.choices(panel.followed)}, {'星空主播', '路人'})
        panel.followed.search.setText('xkzb 赛事')
        self.assertEqual([index.data() for index in self.choices(panel.followed)], ['星空主播'])
        QTest.mouseClick(panel.followed.live_only, Qt.LeftButton)
        self.assertFalse(self.choices(panel.followed))
        panel.followed.search.clear()
        self.assertEqual([index.data() for index in self.choices(panel.followed)], ['路人'])
        QTest.mouseClick(panel.followed.live_only, Qt.LeftButton)
        panel.followed.search.setText('7654')
        index, = self.choices(panel.followed)
        self.assertEqual(index.data(Qt.UserRole), 'huya:321')
        view = panel.followed.scroll
        focused = []
        def record_focus(_old, new):
            focused.append(new)

        self.app.focusChanged.connect(record_focus)
        try:
            QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=view.visualRect(index).center())
            self.pump()
        finally:
            self.app.focusChanged.disconnect(record_focus)
        self.assertFalse(panel.isVisible())
        self.assertNotIn(self.host.sidebar.search, focused)
        self.assertIsNot(self.app.focusWidget(), self.host.sidebar.search)
        self.assertEqual(target.room['room_id'], 'huya:321')
        self.assertFalse(wall.tiles[1].room.get('room_id'))
        self.assertFalse(Resolver.created)
        self.host.start_tile.assert_called_once_with(target)
        self.assertEqual(self.host.sidebar.folder_for('huya:321'), folder)
        self.assertEqual(panel.entry.toPlainText(), 'https://live.bilibili.com/1003')

    def test_followed_picker_scrolls_in_portrait_and_preserves_an_occupied_target(self):
        wall = self.install_wall()
        self.host.sidebar.add_rooms([dict(room_id=str(i), uname=f'关注 {i}', live=True) for i in range(100, 140)])
        for item in self.host.sidebar.items():
            face = QPixmap(96, 96)
            face.fill(Qt.blue)
            item.thumb.set_face(face)
        self.portrait()
        target = wall.tiles[3]
        target.add_room_button.click()
        panel = self.catalog._add_panel
        with patch('ddm.room_add_followed.circular_pixmap', wraps=circular_pixmap) as crop:
            panel.followed_toggle.click()
            self.pump()
            panel.followed.scroll.viewport().grab()
            visible_crops = crop.call_count
            self.assertGreater(visible_crops, 0)
            self.assertLess(visible_crops, len(self.choices(panel.followed)))
            panel.followed_toggle.click()
            panel.followed_toggle.click()
            self.pump()
            panel.followed.scroll.viewport().grab()
            self.assertEqual(crop.call_count, visible_crops)
        self.assertTrue(self.host.rect().contains(self.panel_geometry(panel)))
        self.assertGreater(panel.followed.scroll.verticalScrollBar().maximum(), 0)
        search = panel.followed.search
        search.setText('139')
        self.pump()
        index, = self.choices(panel.followed)
        target.set_room(dict(room_id='other', uname='现有房间', live=False))
        view = panel.followed.scroll
        view.setCurrentIndex(index)
        view.setFocus()
        QTest.keyClick(view, Qt.Key_Return)
        self.assertEqual(target.room['room_id'], 'other')
        self.assertTrue(panel.error.isVisible())
        self.assertTrue(self.host.rect().contains(self.panel_geometry(panel)))
        self.host._on_room_added.assert_not_called()
        search.setFocus()
        QTest.keyClick(search, Qt.Key_Escape)
        self.assertFalse(panel.isVisible())

    def test_collapsing_room_pickers_restores_compact_geometry_and_draft(self):
        wall = self.install_wall()
        # Exercise the Windows tool-window layout constraints in offline runs too.
        with patch.object(QApplication, 'platformName', return_value='windows'):
            panel = self.open(wall.tiles[0])
        self.assertTrue(panel.isWindow())
        panel.set_presets([(dict(room_id='iptv:fixture', uname='频道预设'), None)], [])
        draft = '1001\n1002'
        panel.entry.setPlainText(draft)
        self.pump()
        compact = self.panel_geometry(panel)
        for toggle, name in ((panel.followed_toggle, 'followed'), (panel.preset_button, 'presets')):
            with self.subTest(picker=toggle.accessibleName()):
                self.assertIsNone(getattr(panel, name))
                QTest.mouseClick(toggle, Qt.LeftButton)
                picker = getattr(panel, name)
                self.pump()
                self.assertTrue(picker.isVisible())
                self.assertGreater(panel.height(), compact.height())
                QTest.mouseClick(toggle, Qt.LeftButton)
                self.assertTrue(picker.isHidden())
                self.assertEqual(self.panel_geometry(panel), compact)
                self.pump()
                self.assertEqual(self.panel_geometry(panel), compact)
                self.assertEqual(panel.entry.toPlainText(), draft)

    def test_no_dialog_and_sidebar_query_or_wall_geometry_changes(self):
        self.host.sidebar.search.setText('原搜索')
        query = self.host.sidebar.search.text()
        wall, side = self.wall.geometry(), self.host.sidebar.geometry()
        panel = self.open()
        self.assertTrue(panel.isVisible())
        self.assertEqual(panel.isWindow(), self.app.platformName() == 'windows')
        self.assertIs(panel.parentWidget(), self.host)
        self.assertFalse(self.host.sidebar.search.isHidden())
        self.assertTrue(self.host.rect().contains(self.panel_geometry(panel)))
        self.assertLessEqual(panel.submit_button.mapTo(panel, panel.submit_button.rect().bottomRight()).x(), panel.width())
        self.assertGreater(self.panel_geometry(panel).x(), self.host.sidebar.geometry().right())
        panel.entry.setPlainText('1\n2\n3')
        self.pump()
        self.assertEqual(panel.submit_button.text(), '添加 3 个')
        self.assertEqual(self.wall.geometry(), wall)
        self.assertEqual(self.host.sidebar.geometry(), side)
        panel.close_button.click()
        self.assertFalse(panel.isVisible())
        self.assertEqual(self.host.sidebar.search.text(), query)
        self.assertEqual(self.wall.geometry(), wall)

    def test_portrait_keeps_search_follow_and_wall_for_many_inputs(self):
        self.portrait()
        wall, side = self.wall.geometry(), self.host.sidebar.geometry()
        panel = self.open()
        initial = self.panel_geometry(panel)
        self.assertIs(panel.parentWidget(), self.host)
        self.assertFalse(self.host.sidebar.search.isHidden())
        self.assertFalse(self.host.sidebar.scroll.isHidden())
        panel.entry.setPlainText('\n'.join(str(number) for number in range(100)))
        self.pump()
        self.assertEqual(self.panel_geometry(panel), initial)
        self.assertEqual(self.wall.geometry(), wall)
        self.assertEqual(self.host.sidebar.geometry(), side)
        self.assertEqual(panel.entry.document().blockCount(), 100)
        self.assertGreater(panel.entry.verticalScrollBar().maximum(), 0)
        self.assertGreaterEqual(panel.height(), panel.minimumSizeHint().height())
        panel.close_editor()
        self.assertFalse(self.host.sidebar.search.isHidden())
        self.assertFalse(self.host.sidebar.scroll.isHidden())
        self.assertEqual(self.wall.geometry(), wall)

    def test_orientation_resize_and_collapsed_entry_preserve_draft(self):
        panel = self.open()
        panel.entry.setPlainText('1001\n1002')
        self.portrait()
        self.assertFalse(panel.isVisible())
        self.open()
        self.assertTrue(panel.isVisible())
        self.assertEqual(panel.entry.toPlainText(), '1001\n1002')
        self.assertTrue(self.host.rect().contains(self.panel_geometry(panel)))
        self.host.sidebar.set_collapsed(True, animate=False)
        self.pump()
        self.assertTrue(self.host.sidebar.collapsed)
        self.assertFalse(panel.isVisible())
        self.open()
        self.assertTrue(panel.isVisible())
        self.assertIs(panel.parentWidget(), self.host)
        self.assertTrue(self.host.rect().contains(self.panel_geometry(panel)))
        panel.close_editor()
        self.box.setDirection(QBoxLayout.LeftToRight)
        self.host.resize(1000, 800)
        self.host.sidebar.set_side('left')
        self.pump()
        wall = self.wall.geometry()
        self.open()
        self.assertTrue(self.host.sidebar.collapsed)
        self.assertEqual(self.wall.geometry(), wall)

    def test_invalid_line_is_inline_and_preserves_all_input(self):
        panel = self.open()
        draft = '1001\n\n无效输入\n1002'
        panel.entry.setPlainText(draft)
        panel.submit_button.click()
        self.assertIn('第 3 行', panel.error.toolTip())
        self.assertTrue(panel.error.isVisible())
        self.assertEqual(panel.entry.toPlainText(), draft)
        self.assertFalse(Resolver.created)
        self.assertFalse(panel.busy)

    def test_in_tile_replacement_search_and_fallback(self):
        wall = self.install_wall()
        target = wall.tiles[-1]
        target.set_room(dict(room_id='old', uname='原主播', live=False))
        empty = self.open(target)
        self.assertTrue(empty.entry.isVisible())
        self.assertTrue(empty.replacement_title.isVisible())
        self.assertEqual(empty.replacement_avatar.text(), '原')
        self.assertFalse(empty.followed_toggle.isChecked())
        empty.close_editor()
        self.host.sidebar.add_room(dict(room_id='1002', uname='星空主播', live=True))
        self.host.sidebar.set_collapsed(True, animate=False)
        self.pump()
        panel = self.open(target)
        self.assertTrue(panel.followed_toggle.isChecked())
        self.assertIs(self.app.focusWidget(), panel.followed.search)
        self.assertTrue(panel.entry.isHidden())
        self.assertTrue(self.host.sidebar.collapsed)
        for size in ((1000, 800), (1500, 960), (2300, 1400), (700, 520)):
            self.host.resize(*size)
            self.pump()
            tile = QRect(target.mapTo(self.host, QPoint()), target.size())
            rect = self.panel_geometry(panel)
            if tile.width() >= 280 and tile.height() >= 190:
                if panel.isWindow() and target.internalWinId():
                    def pixels(widget):
                        bounds = wintypes.RECT()
                        self.assertTrue(ctypes.windll.user32.GetWindowRect(
                            wintypes.HWND(int(widget.winId())), ctypes.byref(bounds)))
                        return bounds.left, bounds.top, bounds.right, bounds.bottom
                    # Qt rounds the last physical pixel on fractional DPI screens.
                    bounds, expected = pixels(panel), pixels(target)
                    self.assertTrue(all(abs(a - b) <= 1 for a, b in zip(bounds, expected)), (bounds, expected))
                else:
                    self.assertEqual(rect, tile)
                self.assertTrue(panel.rect().contains(panel.followed.geometry()))
            else:
                self.assertTrue(self.host.rect().contains(rect), rect)
                self.assertTrue(rect.contains(tile.center()), (rect, tile))
            if panel.width() >= 600:
                self.assertGreater(panel.followed.width(), 500)
                self.assertGreater(panel.followed.model.columns, 3)
                self.assertGreater(panel.followed.height(), 280)
                self.assertLessEqual(panel.followed.width(), 960)
                self.assertGreater(panel.followed.scroll.itemDelegate().avatar_size, 28)
        self.assertEqual(panel.followed.scroll.itemDelegate().avatar_size, 28)
        QTest.keyClick(panel.followed.search, Qt.Key_Escape)
        self.pump()
        self.assertFalse(panel.isVisible())
        self.assertEqual(target.room['room_id'], 'old')
        target.replace_room_button.click()
        self.pump()
        panel.followed.search.setText('xkzb')
        index, = self.choices(panel.followed)
        view = panel.followed.scroll
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=view.visualRect(index).center())
        self.pump()
        self.assertEqual(target.room['room_id'], '1002')
        self.assertFalse(panel.isVisible())
        self.assertTrue(self.host.sidebar.collapsed)

        self.host.settings['in_tile_replacement'] = False
        target.set_room(dict(room_id='old', uname='原主播', live=False))
        self.open(target)
        self.assertFalse(panel.followed_toggle.isChecked())
        self.assertIs(self.app.focusWidget(), panel.entry)
        self.assertFalse(panel.replacement_prefix.isVisible())
        self.assertFalse(panel.replacement_title.isVisible())
        self.assertFalse(panel.manual_button.isVisible())
        self.assertIn('background:transparent', panel.entry.styleSheet())
        self.assertLess(self.panel_geometry(panel).left(), self.host.width() // 2)
        panel.close_editor()
        self.host.settings['in_tile_replacement'] = True
        self.open(wall.tiles[0])
        self.assertFalse(panel.followed_toggle.isChecked())
        self.assertTrue(panel.entry.isVisible())
        self.assertEqual(panel.width(), 400)

    def test_offline_slot_replaces_from_followed_and_then_by_room_id(self):
        wall = self.install_wall()
        target = wall.tiles[0]
        self.host.resize(1680, 1020)
        self.pump()
        face = QPixmap(48, 48)
        face.fill(Qt.red)
        self.host.sidebar.items()[0].thumb.set_face(face)
        self.host.sidebar.add_room(dict(room_id='1002', uname='第二个主播', live=False))
        target.set_room(dict(room_id='old', uname='测试关注', live=False))
        QTest.mouseClick(target.replace_room_button, Qt.LeftButton)
        panel = self.catalog._add_panel
        self.assertEqual(panel.submit_button.text(), '替换')
        self.pump()
        self.assertTrue(panel.followed.isVisible())
        self.assertEqual(panel.size(), target.size())
        self.assertGreater(panel.followed.height(), 200)
        self.assertIs(self.app.focusWidget(), panel.followed.search)
        avatar = panel.replacement_avatar
        self.assertTrue(avatar.isVisible())
        self.assertEqual(avatar.pixmap().toImage().pixelColor(12, 12), Qt.red)
        self.assertTrue(panel.replacement_prefix.isVisible())
        self.assertLess(panel.replacement_prefix.geometry().right(), avatar.x())
        self.assertLess(avatar.geometry().right(), panel.replacement_title.x())
        self.assertEqual(panel.replacement_title.text(), '测试关注')
        self.assertEqual(panel.manual_button.text(), '')
        self.assertEqual(panel.manual_button.toolTip(), '输入房间号或链接')
        self.assertEqual(panel.manual_button.accessibleName(), panel.manual_button.toolTip())
        QTest.mouseClick(panel.manual_button, Qt.LeftButton)
        self.pump()
        self.assertTrue(avatar.isVisible())
        self.assertTrue(panel.replacement_title.isVisible())
        self.assertEqual(panel.replacement_prefix.text(), '替换 ·')
        self.assertLess(panel.replacement_prefix.geometry().right(), avatar.x())
        self.assertLess(avatar.geometry().right(), panel.replacement_title.x())
        self.assertEqual(panel.replacement_title.text(), '测试关注')
        self.assertFalse(panel.manual_button.isVisible())
        self.assertLess(avatar.geometry().bottom(), panel.entry.y())
        self.assertLess(panel.entry.geometry().bottom(), panel.footer.y())
        self.assertIn('1px solid', panel.entry.styleSheet())
        # Continuous corners paint the fill separately from the native style sheet.
        image = panel.grab().toImage()
        center = panel.entry.geometry().center() * image.devicePixelRatio()
        self.assertEqual(image.pixelColor(center), theme.qcolor(theme.BG))
        self.assertTrue(panel.followed_toggle.isVisible())
        self.assertTrue(panel.entry.isVisible())
        self.assertIs(self.app.focusWidget(), panel.entry)
        QTest.keyClick(panel.entry, Qt.Key_Escape)
        self.pump()
        self.assertFalse(panel.isVisible())
        self.assertIs(self.app.focusWidget(), target.replace_room_button)
        target.replace_room_button.click()
        self.catalog._select_followed('1002')
        self.assertEqual(target.room['room_id'], '1002')
        self.host.start_tile.assert_called_with(target)
        self.assertFalse(panel.isVisible())
        target.replace_room_button.click()
        panel.manual_button.click()
        self.assertEqual(panel.replacement_avatar.text(), '第')
        panel.entry.setPlainText('1003\n1004')
        panel.submit_button.click()
        self.assertIn('一个房间号', panel.error.toolTip())
        self.assertFalse(Resolver.created)
        panel.entry.setPlainText('1003')
        panel.submit_button.click()
        self.assertTrue(panel.busy)
        Resolver.created[-1].resolved.emit(dict(room_id='1003', uname='第三个主播', live=True))
        self.assertEqual(target.room['room_id'], '1003')
        self.assertFalse(target.replace_room_button.isVisible())
        self.assertFalse(panel.isVisible())
        self.assertEqual({room['room_id'] for room in self.host.sidebar.rooms()}, {'old', '1002', '1003'})

    def test_replacement_resolution_preserves_restarted_or_changed_target(self):
        target = self.install_wall().tiles[0]
        self.host.add_to_wall = Mock()
        for new_room in (False, True):
            target.set_room(dict(room_id='old', uname='测试关注', live=False))
            panel = self.open(target)
            panel.entry.setPlainText('1004')
            panel.submit_button.click()
            self.assertTrue(panel.busy)
            if new_room:
                target.set_room(dict(room_id='other', live=False))
            else:
                target.set_live(True)
            Resolver.created[-1].resolved.emit(dict(room_id='1004', uname='候选主播', live=True))
            self.assertTrue(panel.isVisible())
            self.assertIn('已变化', panel.error.toolTip())
            self.assertEqual(target.room['room_id'], 'other' if new_room else 'old')
            self.assertEqual([room['room_id'] for room in self.host.sidebar.rooms()], ['old'])
            self.host.add_to_wall.assert_not_called()
            panel.close_editor()

    def test_offline_slot_uses_selected_channel_after_playlist_import(self):
        host = self.host
        target = self.install_wall().tiles[0]
        host.room_placement.catalog = self.catalog
        target.set_room(dict(room_id='old', uname='测试关注', live=False))
        self.open(target)
        channel = RoomInfo('fixture:channel', '替换频道', live=True)
        result = Mock()

        def import_channels(rooms, *, folder_id, on_complete):
            host.sidebar.add_rooms(rooms)
            on_complete()

        host._import_selected_follows = import_channels
        lookup = RoomListImport(host, lambda *_args: RoomList([channel]), 'fixture:list',
                                folder_id='', target_tile=target, on_complete=result)
        with patch.object(lookup, '_choose', return_value=([channel.as_dict()], '')):
            lookup.start()
            for _ in range(100):
                QTest.qWait(10)
                if result.called:
                    break
        result.assert_called_once_with(1, 0, '')
        self.assertEqual(target.room['room_id'], 'fixture:channel')
        self.assertIn('old', {room['room_id'] for room in host.sidebar.rooms()})

    def link_wall(self):
        wall = self.install_wall()
        self.stack.enter_context(patch('ddm.bili.InfoResolver', Resolver))
        self.host._normalize_room_input = self.host.room_placement.normalize_room_input
        self.host._show_notice = Mock()
        self.host.recorder.sessions = {}
        self.host._pending_capture = {}
        self.host._hot_swap = Mock(return_value=False)
        self.host.add_to_wall = Mock(side_effect=AssertionError('Do not pick another slot'))
        return wall

    def send_link(self, widget, data, *, point=None, start=None, accept=True, leave=False):
        mime = QMimeData()
        if isinstance(data, list):
            mime.setUrls([QUrl(url) for url in data])
            mime.setText('浏览器标签标题')
        else:
            mime.setText(data)
        args = (point or widget.rect().center(), Qt.CopyAction | Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier)
        enter = QDragEnterEvent(start or args[0], *args[1:])
        self.app.sendEvent(widget, enter)
        self.assertEqual(enter.isAccepted(), accept)
        if not accept:
            return
        self.assertEqual(enter.dropAction(), Qt.CopyAction)
        move = QDragMoveEvent(*args)
        self.app.sendEvent(widget, move)
        self.assertTrue(move.isAccepted())
        self.assertEqual(move.dropAction(), Qt.CopyAction)
        if leave:
            self.app.sendEvent(widget, QDragLeaveEvent())
            return
        drop = QDropEvent(*args)
        self.app.sendEvent(widget, drop)
        self.assertTrue(drop.isAccepted())
        self.assertEqual(drop.dropAction(), Qt.CopyAction)
        self.pump()

    def test_link_drop_uses_browser_url_and_exact_slot(self):
        wall = self.link_wall()
        tile = wall.tiles[3]
        self.send_link(tile, ['https://live.bilibili.com/blanc/123?from=web'], leave=True)
        self.assertFalse(tile.property('dropActive'))
        self.assertFalse(Resolver.created)
        self.send_link(tile, ['https://live.bilibili.com/blanc/123?from=web'])
        self.assertFalse(tile.property('dropActive'))
        self.assertEqual(Resolver.created[0].room_id, '123')
        Resolver.created[0].complete('456')
        self.assertIs(self.host._tile_of('456'), tile)
        self.host.start_tile.assert_called_once_with(tile)
        self.assertEqual([r['room_id'] for r in self.host.sidebar.rooms()], ['old'])
        self.host._save_timer.start.assert_called()
        self.assertIsNone(self.catalog._add_panel)

    def test_link_drop_resolves_profile_after_release_in_the_selected_tile(self):
        tile = self.link_wall().tiles[2]
        profile = 'https://space.bilibili.com/12345/video?from=web'
        self.send_link(tile, [profile], leave=True)
        self.assertFalse(Resolver.created)
        self.send_link(tile, [profile])
        self.assertEqual(Resolver.created[0].room_id, profile)
        Resolver.created[0].complete('6789')
        self.assertIs(self.host._tile_of('6789'), tile)
        self.assertIsNone(self.host._tile_of('12345'))

        self.send_link(tile, 'space.bilibili.com/9876')
        resolver = Resolver.created[1]
        self.assertEqual(resolver.room_id, 'https://space.bilibili.com/9876')
        resolver.error_message = '该主播尚未开通直播间'
        resolver.complete(fail=True)
        self.host._show_notice.assert_called_once_with(resolver.error_message)
        self.assertIs(self.host._tile_of('6789'), tile)
        self.host.start_tile.assert_called_once_with(tile)

    def test_occupied_tile_reads_external_link_only_on_enter(self):
        tile = self.link_wall().tiles[1]
        tile.set_room(dict(room_id='old', uname='原主播', live=True))
        from ddm import wall_room_link
        with patch.object(wall_room_link, '_room_link', wraps=wall_room_link._room_link) as read:
            self.send_link(tile, ['https://live.bilibili.com/123'])
            self.assertEqual(read.call_count, 1)
        self.assertEqual(Resolver.created[0].room_id, '123')
        mime = QMimeData()
        mime.setText('https://live.bilibili.com/234')
        args = tile.rect().center(), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier
        tile.dragEnterEvent(QDragEnterEvent(*args))
        self.host._pending_capture[tile] = True
        drop = QDropEvent(*args)
        tile.dropEvent(drop)
        self.assertFalse(drop.isAccepted())
        self.pump()
        self.assertEqual(len(Resolver.created), 1)
        self.assertFalse(tile.property('dropActive'))

    def test_link_drop_rejects_files_multiple_links_and_unrelated_text(self):
        tile = self.link_wall().tiles[1]
        url = 'https://live.bilibili.com/123'
        for data in (['file:///C:/123'], [url, url], '123', '直播间 123', url + ' ' + url,
                     'https://space.bilibili.com/0', 'https://space.bilibili.com.evil.test/123',
                     'https://user@space.bilibili.com/123', 'https://space.bilibili.com/abc',
                     'https://example.org/123', 'https://live.bilibili.com.evil.test/123', 'https://[bad'):
            with self.subTest(data=data):
                self.send_link(tile, data, accept=False)
        self.assertFalse(Resolver.created)
        self.host.start_tile.assert_not_called()

    def test_link_drop_does_not_overwrite_changed_slot_or_redirect_to_first_empty(self):
        tile = self.link_wall().tiles[2]
        self.send_link(tile, '分享 https://b23.tv/abc123。')
        self.assertEqual(Resolver.created[0].room_id, 'https://b23.tv/abc123')
        tile.set_room(dict(room_id='999', uname='后来放入', live=False))
        Resolver.created[0].complete('123')
        self.assertEqual(tile.room['room_id'], '999')
        self.host.start_tile.assert_not_called()
        self.host._show_notice.assert_called_once()
        self.assertEqual(len(self.host.sidebar.rooms()), 1)

    def test_link_drop_replaces_only_the_released_tile_and_optionally_follows(self):
        wall = self.link_wall()
        target = wall.tiles[2]
        target.set_room(dict(room_id='old', uname='原主播', live=True))
        url = 'https://live.bilibili.com/234'
        self.send_link(target, url)
        self.host._stop_tile.assert_not_called()
        Resolver.created[0].complete(fail=True)
        self.assertEqual(target.room['room_id'], 'old')
        self.send_link(target, url)
        Resolver.created[1].complete()
        self.assertIs(self.host._tile_of('234'), target)
        self.host.start_tile.assert_called_once_with(target)
        self.assertEqual([r['room_id'] for r in self.host.sidebar.rooms()], ['old'])
        self.host.settings['follow_dropped_room'] = True
        self.send_link(target, 'https://live.bilibili.com/345')
        Resolver.created[2].complete()
        self.assertIs(self.host._tile_of('345'), target)
        self.assertCountEqual([r['room_id'] for r in self.host.sidebar.rooms()], ['old', '345'])
        self.send_link(target, 'https://live.bilibili.com/345')
        self.assertEqual(len(self.host.sidebar.rooms()), 2)
        self.assertEqual(self.host.start_tile.call_count, 2)

    def test_link_drop_swaps_wall_only_rooms_without_lookup(self):
        wall = self.link_wall()
        source, target = wall.tiles[1:3]
        source.set_room(dict(room_id='234', uname='甲', live=True))
        target.set_room(dict(room_id='567', uname='乙', live=True))
        self.send_link(target, 'https://live.bilibili.com/234')
        self.assertFalse(Resolver.created)
        self.host._hot_swap.assert_called_once_with(source, target)
        self.assertIs(self.host._tile_of('234'), target)
        self.assertIs(self.host._tile_of('567'), source)
        self.assertEqual([r['room_id'] for r in self.host.sidebar.rooms()], ['old'])

    def test_link_drop_protects_both_recordings_and_pending_capture(self):
        wall = self.link_wall()
        source, target = wall.tiles[1:3]
        source.set_room(dict(room_id='234', uname='甲', live=True))
        target.set_room(dict(room_id='567', uname='乙', live=True))
        self.host.settings['follow_dropped_room'] = True
        self.host.recorder.sessions[source] = SimpleNamespace(recording=True)
        self.send_link(target, 'https://live.bilibili.com/234')
        self.host._hot_swap.assert_not_called()
        self.host._pending_capture[target] = True
        self.send_link(target, 'https://live.bilibili.com/678', accept=False)
        self.host._pending_capture.clear()
        self.send_link(target, 'https://live.bilibili.com/678')
        self.host.recorder.sessions[target] = SimpleNamespace(recording=True)
        Resolver.created[0].complete()
        self.assertIs(self.host._tile_of('567'), target)
        self.host.recorder.stop.assert_not_called()
        self.host._stop_tile.assert_not_called()
        self.assertEqual(len(self.host.sidebar.rooms()), 1)

    def test_link_drop_hot_swap_into_custom_grid_vacancy_keeps_destination(self):
        wall = self.link_wall()
        wall.set_layout('custom_grid9')
        self.pump()
        self.send_link(wall, 'https://live.bilibili.com/234', point=wall.snap_grid.drag_units()[1].center())
        Resolver.created[0].complete()
        self.pump()
        source = self.host._tile_of('234')
        source.room['live'] = True
        self.host.players = {source: Mock()}
        self.host._hot_swap = self.host.room_placement.hot_swap
        point = wall.snap_grid.drag_units()[7].center()
        unit = wall.snap_grid.vacant_unit_at(point)
        self.send_link(wall, 'https://live.bilibili.com/234', point=point)
        self.assertEqual(wall.snap_grid.cells()[wall.tiles.index(source)], unit)
        self.assertTrue(source.isVisible())
        self.host._show_notice.assert_not_called()

    def test_link_drop_platform_failure_and_layout_change(self):
        wall = self.link_wall()
        platform = SimpleNamespace(normalize=lambda url: 'fixture:42')
        prefixes = ('fixture:', 'https://example.test/')
        self.host.plugins.platform_for = lambda text: platform if text.startswith(prefixes) else None
        self.send_link(wall.tiles[1], 'https://example.test/42')
        self.assertEqual(Resolver.created[0].room_id, 'fixture:42')
        Resolver.created[0].complete(fail=True)
        self.host._show_notice.assert_called_once_with('网络请求超时')
        self.send_link(wall.tiles[1], 'live.bilibili.com/234')
        wall.set_layout('custom_grid9')
        self.pump()
        Resolver.created[1].complete()
        self.assertEqual(self.host._show_notice.call_count, 2)
        self.assertEqual(len(self.host.sidebar.rooms()), 1)
        self.host.start_tile.assert_not_called()

    def test_link_drop_latest_request_wins_per_slot(self):
        wall = self.link_wall()
        target, other = wall.tiles[1:3]
        target.set_room(dict(room_id='old', uname='原主播', live=True))
        self.host.settings['follow_dropped_room'] = True
        self.send_link(target, 'https://live.bilibili.com/111')
        self.send_link(other, 'https://live.bilibili.com/222')
        self.send_link(target, 'https://live.bilibili.com/333')
        Resolver.created[0].complete()
        self.assertEqual(target.room['room_id'], 'old')
        Resolver.created[1].complete()
        Resolver.created[2].complete()
        self.assertIs(self.host._tile_of('333'), target)
        self.assertIs(self.host._tile_of('222'), other)
        self.assertCountEqual([r['room_id'] for r in self.host.sidebar.rooms()], ['old', '222', '333'])
        self.host._show_notice.assert_not_called()

    def test_link_drop_grid_ignores_late_result_after_newer_failure(self):
        wall = self.link_wall()
        wall.set_layout('custom_grid9')
        self.pump()
        point = wall.snap_grid.drag_units()[7].center()
        self.send_link(wall, 'https://live.bilibili.com/111', point=point)
        self.send_link(wall, 'https://live.bilibili.com/222', point=point)
        Resolver.created[1].complete(fail=True)
        Resolver.created[0].complete()
        self.host.start_tile.assert_not_called()
        self.assertIsNone(self.host._tile_of('111'))
        self.host._show_notice.assert_called_once_with('网络请求超时')

    def test_link_drop_superseded_verification_does_not_open_dialog(self):
        tile = self.link_wall().tiles[1]
        platform = SimpleNamespace(normalize=lambda url: 'fixture:42', kind='douyin',
                                   room_browser_init_script='fixture')
        self.host.plugins.platform_for = lambda text: platform if text.startswith(('fixture:', 'https://example.test/')) else None
        self.send_link(tile, 'https://example.test/42')
        self.send_link(tile, 'https://live.bilibili.com/222')
        Resolver.created[1].complete()
        Resolver.created[0].browser_verification = True
        with patch('ddm.profile_room.ProfileRoomDialog') as dialog:
            Resolver.created[0].complete(fail=True)
            dialog.assert_not_called()
        self.host._show_notice.assert_not_called()
        self.assertIs(self.host._tile_of('222'), tile)

    def test_link_drop_tracks_from_grid_margin_but_never_places_there(self):
        wall = self.link_wall()
        wall.set_layout('custom_grid16_169')
        self.pump()
        grid = wall.snap_grid
        point = grid.drag_units()[5].center()
        margin = QPoint(1, point.y())
        self.assertIsNone(grid.vacant_unit_at(margin))
        unit = grid.vacant_unit_at(point)
        self.assertIsNotNone(unit)
        link = 'https://live.bilibili.com/876'
        mime = QMimeData()
        mime.setUrls([QUrl(link)])
        args = (Qt.CopyAction | Qt.LinkAction, mime, Qt.LeftButton, Qt.NoModifier)
        for cls, pos, accepted in ((QDragEnterEvent, margin, True), (QDragMoveEvent, point, True),
                                   (QDragMoveEvent, margin, False), (QDropEvent, margin, False)):
            event = cls(pos, *args)
            self.app.sendEvent(wall, event)
            self.assertEqual(event.isAccepted(), accepted, cls.__name__)
            self.assertEqual(bool(grid.guide and grid.guide.isVisible()), pos == point)
        self.pump()
        self.assertFalse(Resolver.created)
        self.send_link(wall, [link], start=margin, point=point)
        Resolver.created[0].complete()
        self.assertEqual(grid.cells()[wall.tiles.index(self.host._tile_of('876'))], unit)

    def test_link_drop_custom_grid_uses_vacant_unit(self):
        wall = self.link_wall()
        wall.set_layout('custom_grid9')
        self.pump()
        point = wall.snap_grid.drag_units()[7].center()
        unit = wall.snap_grid.vacant_unit_at(point)
        self.assertIsNotNone(unit)
        self.send_link(wall, 'https://live.bilibili.com/876', start=wall.snap_grid.drag_units()[1].center(), point=point)
        Resolver.created[0].complete()
        tile = self.host._tile_of('876')
        self.assertEqual(wall.snap_grid.cells()[wall.tiles.index(tile)], unit)
        self.assertFalse(wall.snap_grid.guide.isVisible())

    def test_one_input_uses_existing_resolver_target_and_closes_on_success(self):
        target = self.install_wall().tiles[0]
        panel = self.open(target)
        panel.entry.setPlainText('https://live.bilibili.com/1001')
        panel.submit_button.click()
        self.assertEqual(len(Resolver.created), 1)
        self.assertTrue(panel.busy)
        self.assertFalse(panel.submit_button.isEnabled())
        Resolver.created[-1].complete()
        self.assertFalse(panel.isVisible())
        self.assertTrue(target.replace_room_button.isVisible())
        self.assertEqual(target.replace_room_button.accessibleName(), '替换直播间')
        self.assertEqual(panel.entry.toPlainText(), '')
        self.assertIsNot(self.app.focusWidget(), self.host.sidebar.search)
        self.assertIs(self.host._on_room_added.call_args.kwargs['target_tile'], target)

    def test_failure_reason_preserves_draft_and_allows_retry(self):
        panel = self.open()
        panel.entry.setPlainText('1001')
        panel.submit_button.click()
        Resolver.created[-1].complete(fail=True)
        self.assertTrue(panel.isVisible())
        self.assertFalse(panel.busy)
        self.assertIn('网络请求超时', panel.error.toolTip())
        self.assertEqual(panel.entry.toPlainText(), '1001')
        self.assertTrue(panel.submit_button.isEnabled())

    def test_cancel_and_timeout_preserve_link_and_ignore_old_single_resolvers(self):
        panel = self.open()
        draft = 'https://live.bilibili.com/1001'
        panel.entry.setPlainText(draft)
        self.assertTrue(panel.cancel_button.isHidden())
        panel.submit_button.click()
        cancelled = Resolver.created[-1]
        self.assertTrue(panel.cancel_button.isVisible())
        self.assertTrue(panel.entry.isReadOnly())
        panel.cancel_button.click()
        self.assertTrue(panel.submit_button.isEnabled())
        self.assertTrue(panel.cancel_button.isHidden())
        self.assertFalse(panel.entry.isReadOnly())
        self.assertIn('已取消解析', panel.error.toolTip())
        self.assertEqual(panel.entry.toPlainText(), draft)

        with patch('ddm.room_catalog.ROOM_ADD_TIMEOUT_MS', 1):
            panel.submit_button.click()
            timed_out = Resolver.created[-1]
            QTest.qWait(25)
        self.assertTrue(panel.submit_button.isEnabled())
        self.assertTrue(panel.cancel_button.isHidden())
        self.assertFalse(panel.entry.isReadOnly())
        self.assertIn('解析超时', panel.error.toolTip())
        self.assertEqual(panel.entry.toPlainText(), draft)

        panel.submit_button.click()
        retry = Resolver.created[-1]
        cancelled.complete()
        timed_out.complete()
        self.assertTrue(panel.busy)
        self.assertEqual(panel.entry.toPlainText(), draft)
        self.host._on_room_added.assert_not_called()
        retry.complete()
        self.host._on_room_added.assert_called_once()
        self.assertFalse(panel.isVisible())

    def test_cancelled_batch_keeps_draft_and_never_starts_remaining_items(self):
        draft = 'https://live.bilibili.com/1001\n1002\n1003'
        panel = self.open()
        panel.entry.setPlainText(draft)
        panel.submit_button.click()
        self.pump()
        Resolver.created[-1].complete()
        self.pump()
        self.assertEqual([resolver.room_id for resolver in Resolver.created], ['1001', '1002'])
        panel.cancel_button.click()
        Resolver.created[-1].complete()
        self.pump()
        self.assertTrue(panel.submit_button.isEnabled())
        self.assertEqual(panel.entry.toPlainText(), draft)
        self.assertEqual(len(Resolver.created), 2)
        self.host._on_room_added.assert_called_once()
        self.assertEqual(self.host._on_room_added.call_args.args[0]['room_id'], '1001')

    def test_cancelled_channel_lookup_never_imports_or_opens_picker(self):
        draft = 'fixture:channels'
        self.host._normalize_room_input = lambda text: text
        self.host.plugins.platform_for = lambda room_id: SimpleNamespace(room_list=Mock())
        panel = self.open()
        panel.entry.setPlainText(draft)
        with patch.object(RoomListImport, 'start', autospec=True) as start:
            panel.submit_button.click()
        lookup = start.call_args.args[0]
        panel.cancel_button.click()
        self.assertTrue(lookup._cancelled())
        lookup.result = RoomList([RoomInfo('fixture:channel', '测试频道')])
        with patch.object(lookup, '_choose') as choose:
            lookup.finished.emit()
        choose.assert_not_called()
        self.host._on_room_added.assert_not_called()
        self.assertTrue(panel.submit_button.isEnabled())
        self.assertEqual(panel.entry.toPlainText(), draft)

    def test_auto_batch_deduplicates_and_keeps_only_failures_for_retry(self):
        panel = self.open()
        panel.entry.setPlainText('1001\n1001\n1002')
        panel.submit_button.click()
        self.pump()
        self.assertEqual(len(Resolver.created), 1)
        Resolver.created[-1].complete(fail=True)
        self.pump()
        self.assertEqual(len(Resolver.created), 2)
        Resolver.created[-1].complete()
        self.pump()
        self.assertTrue(panel.isVisible())
        self.assertFalse(panel.busy)
        self.assertEqual(panel.entry.toPlainText(), '1001')
        self.assertIn('网络请求超时', panel.error.toolTip())
        self.assertEqual(self.host._on_room_added.call_count, 1)

    def test_folder_selection_import_and_escape_reuse_original_actions(self):
        folder = self.host.sidebar.create_folder('赛事')
        panel = self.open()
        menu = panel.folder_button.menu()
        self.assertFalse(menu.actions())
        opened = QSignalSpy(menu.aboutToShow)
        def choose_folder():
            menu.setActiveAction(next(a for a in menu.actions() if a.data() == folder))
            QTest.keyClick(menu, Qt.Key_Return)

        menu.aboutToShow.connect(lambda: QTimer.singleShot(0, menu, choose_folder))
        QTest.mouseClick(panel.folder_button, Qt.LeftButton)
        self.pump()
        self.assertEqual(opened.count(), 1)
        self.assertEqual(panel.folder_id, folder)
        imports = []
        self.host.sidebar.importFollowsClicked.connect(lambda: imports.append(True))
        self.assertEqual(panel.import_button.kind, 'import_follows')
        self.assertEqual(panel.import_button.accessibleName(), '从平台账号导入关注')
        panel.import_button.click()
        self.assertEqual(imports, [True])
        self.assertFalse(panel.isVisible())
        self.host.activateWindow()
        self.open()
        self.assertEqual(panel.folder_id, folder)
        self.host.sidebar.delete_folder(folder)
        self.open()
        self.assertEqual(panel.folder_id, '')
        QTest.keyClick(panel.entry, Qt.Key_Escape)
        self.assertFalse(panel.isVisible())

    def test_closed_entry_stops_observing_host_events(self):
        panel = self.open()
        with patch.object(panel, 'eventFilter', wraps=panel.eventFilter) as observe:
            for visible in (True, False, True):
                if not visible:
                    panel.close_editor()
                elif panel.isHidden():
                    self.open()
                observe.reset_mock()
                event = QEvent(QEvent.User)
                QApplication.sendEvent(self.host, event)
                self.assertEqual(any(args == (self.host, event) for args, _ in observe.call_args_list), visible)

    def test_input_validation_is_shared_and_preserves_original_line_numbers(self):
        normalize = lambda text: normalize_room_text(text, None)
        self.assertEqual(normalize_room_lines('1001\nhttps://live.bilibili.com/1001\n1002', normalize), ['1001', '1002'])
        with self.assertRaisesRegex(ValueError, '第 3 行'):
            normalize_room_lines('1001\n\n无效输入', normalize)


if __name__ == '__main__':
    if len(sys.argv) == 1:
        from checks.widget_cases import run_widget_cases
        raise SystemExit(run_widget_cases(InlineRoomAddTests, __file__))
    unittest.main()
