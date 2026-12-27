"""Windows 原生验收检查。使用独立临时目录，真实账号与直播不参与。"""
from contextlib import ExitStack
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ['DDM_NO_SAVE'] = '1'
os.environ.pop('DDM_SETTINGS_PROCESS', None)
runpy.run_path('main.py', run_name='bootstrap')

from PySide6.QtCore import QAbstractAnimation, QEvent, QPoint, QRect, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QToolButton

from ddm import bili, config, plugins, theme
from ddm.app import MainWindow
from ddm.settings_navigation import HelpButton
from .accept import HostedGuide


class DividerTests(unittest.TestCase):
    def test_classic_layout_offers_only_draggable_shared_edges(self):
        from dataclasses import replace
        from ddm.free_layout import Pane
        from .divider import shared_side

        left = Pane('画面', 1, (0, 0, 500, 500))
        right = Pane('画面', 2, (500, 0, 1000, 500))
        below = Pane('画面', 3, (0, 500, 500, 1000))
        panes = [left, right, below]
        for cell, edge in [(0, 'right'), (1, 'left'), (0, 'bottom'), (2, 'top')]:
            self.assertTrue(shared_side(panes, cell, edge))
        for cell, edge in [(0, 'left'), (1, 'bottom'), (2, 'right')]:
            self.assertFalse(shared_side(panes, cell, edge))
        for other in [replace(right, locked=True), replace(right, overlay=True)]:
            self.assertFalse(shared_side([left, other], 0, 'right'))
            self.assertFalse(shared_side([left, other], 1, 'left'))


class HostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        theme.apply('dark')

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        path = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch.object(config, 'DATA_ROOT', str(path)))
        stack.enter_context(patch.object(config, 'CONFIG_PATH', str(path / 'config.json')))
        stack.enter_context(patch.object(plugins, 'DEFAULT_PLUGINS_DIR', str(path / 'plugins')))
        stack.enter_context(patch.object(plugins.PluginManager, 'load'))
        self.playback = stack.enter_context(patch.object(MainWindow, 'set_match_sync_playback'))
        for method in ('start_all', 'start_tile', 'refresh_status', 'refresh_stats',
                       'refresh_account', 'sync_danmaku', 'load_room_avatars', 'load_cached_covers',
                       'load_cached_avatars', '_check_startup_update', '_check_startup_plugins'):
            stack.enter_context(patch.object(MainWindow, method))
        self.win = MainWindow([], [], state={'plugins_enabled': [], 'user_notice_accepted': True,
                                    'settings': {'close_behavior': 'exit', 'auto_update': False}})
        self.win.setAttribute(Qt.WA_DontShowOnScreen)
        self.win.resize(1160, 760)
        self.win.show()
        QTest.qWait(100)
        self.open()

    def open(self):
        with patch.object(HostedGuide, 'show', self.show_hidden):
            self.win.open_guide()
        QTest.qWait(50)
        self.g = self.win.guide

    @staticmethod
    def show_hidden(widget):
        widget.setAttribute(Qt.WA_DontShowOnScreen)
        widget.showNormal()

    def tearDown(self):
        if self.win.guide:
            self.win.guide.close()
        self.win.close()
        self.app.processEvents()
        # Closing hides the real host. Don't retain its timers and filters for later tests.
        self.win.deleteLater()
        self.app.sendPostedEvents(self.win, QEvent.DeferredDelete)

    def click(self, text):
        card = self.g.travelling or self.g.card
        control = next(b for b in card.findChildren(QPushButton) if text in b.text())
        QTest.mouseClick(control, Qt.LeftButton)
        self.app.processEvents()

    def assert_panel_clear(self, panel):
        g = self.g
        for frame in range(12):
            area = self.win.centralWidget()
            bounds = QRect(area.mapFromGlobal(panel.mapToGlobal(QPoint())), panel.size())
            self.assertEqual(g.stage.r['flyout'], bounds.intersected(area.rect()))
            card = g.travelling or g.card
            self.assertTrue(card.isVisible())
            visible = panel.mask()
            if visible.isEmpty():
                self.assertFalse(card.geometry().intersects(bounds), (frame, card.geometry(), bounds))
            else:
                origin = area.mapFromGlobal(panel.mapToGlobal(QPoint()))
                self.assertFalse(visible.intersects(card.geometry().translated(-origin)), frame)
            QTest.qWait(16)

    def wait_for_card(self):
        g = self.g
        for _ in range(50):
            if g.card.pos() == g.destination and g.travelling is None:
                break
            QTest.qWait(15)
        self.assertEqual(g.card.pos(), g.destination, g.page)
        self.assertIsNone(g.travelling)
        self.assertTrue(g.card.isVisible())
        self.assertEqual(g.card.findChild(QLabel, 'heading').text(), g.steps[g.page]['title'])

    def test_steps_without_shared_animation_ticks(self):
        g = self.g
        g.go('invite')
        for index, page in enumerate(list(g.steps)[:7], 1):
            self.click('开始导览' if index == 1 else '下一步')
            self.assertEqual(g.page, page)
            # 故障注入只暂停共享动画，不代替界面推进时间或切换文字。
            if g.motion and g.motion.state() == QAbstractAnimation.Running:
                g.motion.pause()
            self.wait_for_card()
            self.assertIn(f'{index}/15', g.card.findChild(QLabel, 'section').text())

    def test_interrupted_page_motion(self):
        g = self.g
        g.go('overview')
        self.assertNotEqual(g.card.pos(), g.destination)
        self.wait_for_card()
        for page in ('area1', 'follow', 'functions'):
            start = g.card.pos()
            self.click('下一步')
            self.assertEqual(g.page, page)
            self.assertNotEqual(start, g.card.pos())
            self.assertNotEqual(g.card.pos(), g.destination)
            self.wait_for_card()
            self.assertTrue(g.card.isVisible())
        self.click('下一步')
        self.assertEqual(g.page, 'area2')
        self.assertTrue(g.travelling.isVisible())
        self.assertFalse(g.card.isVisible())
        self.assertEqual(g.travelling.findChild(QLabel, 'heading').text(), '功能中心')
        self.click('下一步')
        self.assertEqual(g.page, 'layout')
        self.assertFalse(g.card.isVisible())
        self.click('下一步')
        self.assertEqual(g.page, 'clear')
        QTest.qWait(280)
        self.assertIsNone(g.travelling)
        self.assertTrue(g.card.isVisible())
        self.assertEqual(g.card.pos(), g.destination)
        self.assertEqual(g.card.findChild(QLabel, 'heading').text(), '移除画面')
        self.assertLess(abs(g.card.geometry().center().y() - g.stage.r['clear'].center().y()), 150)

    def test_removal_panel_instructions(self):
        from ddm.wall_removal import RemovalMenu
        g, host = self.g, self.win
        room = dict(room_id='101', uname='示例', live=True, title='', face='')
        host.sidebar.add_room(room)
        host.add_to_wall(room)
        g.go('clear')
        with patch.object(RemovalMenu, 'show', self.show_hidden):
            host.sidebar.clear_wall_button.click()
        menu = host.wall_removal.menu
        self.assert_panel_clear(menu)
        copy = g.card.findChild(QLabel, 'copy')
        self.assertIn('勾选', copy.text())
        self.assertTrue(g.panel_ring.isVisible())
        self.assertTrue(g.panel_ring.testAttribute(Qt.WA_TransparentForMouseEvents))
        button = next(b for tile, b, _ in menu.preview.panes if tile is host._tile_of('101'))
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertIn('取消选择', copy.text())
        self.assertIn('撤回', copy.text())
        menu.scope_buttons['none'].click()
        self.assertIn('勾选', copy.text())
        self.assertIsNotNone(host._tile_of('101'))
        menu.scope_buttons['all'].click()
        menu.remove_button.click()
        self.assertIsNone(host._tile_of('101'))
        self.assertIn('撤回上次移除', copy.text())
        menu.undo_button.click()
        self.assertIsNotNone(host._tile_of('101'))
        menu.hide()
        self.assertNotIn('flyout', g.stage.r)
        self.assertIn('垃圾桶', copy.text())
        self.assertIsNone(g.panel_ring)

    def test_layout_panel_first_frame(self):
        from ddm.layout_picker import LayoutPicker
        for page in ('layout', 'split'):
            self.g.go(page)
            self.wait_for_card()
            with patch.object(LayoutPicker, 'show', self.show_hidden):
                self.win.sidebar.layout_button.click()
            picker = self.win.sidebar._picker
            self.assert_panel_clear(picker)
            self.advance_from_panel(picker)

    def test_removal_bubble_continuous(self):
        from ddm.wall_removal import RemovalMenu
        g = self.g
        self.win.move(0, 0)
        self.win.resize(2560, 1440)
        g.go('clear')
        self.wait_for_card()
        start = g.card.pos()
        with patch.object(RemovalMenu, 'show', self.show_hidden):
            QTest.mouseClick(self.win.sidebar.clear_wall_button, Qt.LeftButton)
        menu = self.win.wall_removal.menu
        distance = g.destination.x() - start.x()
        self.assertGreater(distance, 150)
        self.assertLess(g.card.x() - start.x(), distance // 2)
        self.assertFalse(list(g.stage.overlay_highlights()))
        self.assertTrue(g.mask().contains(g.stage.r['select'].center()))
        self.assert_panel_clear(menu)
        self.wait_for_card()
        shape = menu.mask()
        self.assertTrue(shape.isEmpty() or shape.boundingRect() == menu.rect())
        self.assertFalse(g.card.geometry().intersects(g.stage.r['flyout']))
        menu.hide()
        self.wait_for_card()
        with patch.object(RemovalMenu, 'show', self.show_hidden):
            self.win.sidebar.clear_wall_button.click()
        self.advance_from_panel(menu)
        self.assertEqual(menu.mask(), shape)

    def advance_from_panel(self, panel):
        # 弹窗抓取鼠标时，导览外部点击的接收者是弹窗本身。
        g = self.g
        expected = g.pages[g.pages.index(g.page) + 1]
        button = g.card.findChild(QPushButton, 'primary')
        point = button.mapToGlobal(button.rect().center())
        window = (panel if panel.windowType() == Qt.Popup else g).windowHandle()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, window.mapFromGlobal(point))
        self.app.processEvents()
        self.assertEqual(g.page, expected)
        self.assertNotIn('flyout', g.stage.r)
        self.wait_for_card()

    def test_center_and_toolbar_single_click(self):
        from ddm.wall_replay_dialog import ReplaySelection
        from ddm.wall_removal import RemovalMenu
        g, bar = self.g, self.win.sidebar
        center = bar.workspace_controls
        center.popup.setAttribute(Qt.WA_DontShowOnScreen)
        for installed in (False, True):
            if installed:
                center.add('example', 'guide', QToolButton())
            g.go('functions')
            center.launcher.click()
            self.assert_panel_clear(center.popup)
            text = g.card.findChild(QLabel, 'copy').text()
            if installed:
                self.assertIn('search', g.stage.highlights())
                self.assertIn('筛选', text)
            else:
                self.assertIn('store', g.stage.highlights())
                self.assertIn('插件商店', text)
                self.assertNotIn('搜索', text)
            self.advance_from_panel(center.popup)
        g.go('clear')
        with patch.object(RemovalMenu, 'show', self.show_hidden):
            bar.clear_wall_button.click()
        self.advance_from_panel(self.win.wall_removal.menu)
        g.go('replay')
        with patch.object(ReplaySelection, 'show', self.show_hidden):
            bar.replay_button.click()
        self.advance_from_panel(self.win.wall_replay.dialog)
        for page, button, panel in (('monitor', bar.navigation.monitor_button, bar.navigation.monitor_menu),
                                    ('notice', bar.notification_button, bar.notification_button.center)):
            g.go(page)
            panel.setAttribute(Qt.WA_DontShowOnScreen)
            button.click()
            self.assert_panel_clear(panel)
            self.advance_from_panel(panel)

    def test_tutorial_on_real_window(self):
        host, guide = self.win, self.g
        self.assertIs(guide.parentWidget(), host)
        self.assertTrue(guide.stage.transparent)
        self.assertEqual(guide.size(), host.centralWidget().size())
        self.assertEqual(guide.mapToGlobal(QPoint()), host.centralWidget().mapToGlobal(QPoint()))
        self.assertEqual(guide.page, 'welcome')
        prior = host.current_state()
        self.click('跳过设置')
        self.click('开始导览')
        self.playback.assert_not_called()
        for key in guide.steps:
            self.assertEqual(guide.page, key)
            self.wait_for_card()
            s = guide.stage
            s.timer.stop()
            s.seek(3100)
            self.app.processEvents()
            self.assertTrue(s.rect().contains(guide.card.geometry()), key)
            if s.step['chapter'] <= 2 or key == 'split':
                self.assertTrue(s.transparent, key)
                self.assertFalse(s.moves, key)
                self.assertFalse(s.opened, key)
                self.assertNotIn('popup', s.r)
            if key == 'functions':
                launcher = host.sidebar.workspace_controls.launcher
                self.assertTrue(s.anchors)
                self.assertEqual(s.r[key].topLeft(), launcher.mapTo(host.centralWidget(), QPoint()))
                self.assertFalse(guide.mask().contains(s.r[key].center()))
            self.assertTrue(s.transparent, key)
            self.assertFalse(s.moves, key)
            self.assertFalse(s.timer.isActive(), key)
            if key == 'double':
                self.assertIn('虚拟主播', guide.card.findChild(QLabel, 'copy').text())
            self.assertFalse(guide.grab().isNull())
            self.click('完成' if key == 'panel' else '下一步')
        self.playback.assert_not_called()
        self.click('开始使用')
        self.assertIsNone(host.guide)
        self.assertEqual(host.current_state()['guide_step'], '')
        for k in ('rooms', 'wall', 'settings'):
            self.assertEqual(host.current_state().get(k), prior.get(k))

    def test_real_controls_and_movement(self):
        from ddm.user_notice import UserNoticeDialog
        notice = UserNoticeDialog()
        self.assertEqual(notice.window_header.row.contentsMargins().right(), 16)
        notice.deleteLater()
        g, bar = self.g, self.win.sidebar
        self.assertEqual(g.windowModality(), Qt.NonModal)
        g.go('overview')
        origin = g.card.pos()
        self.click('下一步')
        QTest.qWait(110)
        midway = g.card.pos()
        QTest.qWait(350)
        self.assertNotEqual(origin, midway)
        self.assertNotEqual(midway, g.card.pos())
        top = g.card.pos()
        for page in ('follow', 'functions', 'layout', 'global', 'replay', 'monitor', 'theme'):
            g.go(page)
            QTest.qWait(350)
            if page == 'functions':
                self.assertLess(g.card.y(), 90)
                self.assertLess(g.card.x(), 200)
                self.assertIn('左上角', g.card.findChild(QLabel, 'copy').text())
            if page == 'theme':
                self.assertGreater(g.card.y(), top.y() + 200)
                self.assertLess(g.card.x(), 200)
            self.assertFalse(g.mask().contains(g.stage.r[page].center()), page)
            self.assertTrue(g.mask().contains(g.card.geometry().center()))
        original = theme.is_light()
        bar.appearance_button.click()
        QTest.qWait(700)
        self.assertNotEqual(theme.is_light(), original)
        self.assertEqual(g.dark, not theme.is_light())
        self.assertTrue(g.stage.transparent)
        bar.appearance_button.click()
        QTest.qWait(700)
        g.go('functions')
        center = bar.workspace_controls
        center.popup.setAttribute(Qt.WA_DontShowOnScreen)
        QTest.mouseClick(center.launcher, Qt.LeftButton)
        self.assertTrue(center.popup.isVisible())
        self.assert_panel_clear(center.popup)
        self.assertIn('插件商店', g.card.findChild(QLabel, 'copy').text())
        self.assertFalse(g.card.geometry().intersects(g.stage.r['flyout']))
        center.popup.hide()
        g.refresh_targets()
        self.click('跳过')
        self.assertTrue(g.menu.isVisible())
        QTest.mouseClick(g.card.findChild(QLabel, 'heading'), Qt.LeftButton)
        self.assertFalse(g.menu.isVisible())
        self.click('跳过')
        QTest.mouseClick(self.win.wall, Qt.LeftButton)
        self.assertFalse(g.menu.isVisible())
        self.click('跳过')
        self.click('跳过')
        self.assertFalse(g.menu.isVisible())
        self.click('跳过')
        QTest.mouseClick(g.menu.findChildren(QPushButton)[0], Qt.LeftButton)
        self.assertEqual(g.page, 'add')
        self.assertFalse(g.menu.isVisible())
        for b in g.card.findChildren(QPushButton, 'flat'):
            b.setAttribute(Qt.WA_UnderMouse, True)
            surface = b.grab().toImage()
            self.assertLess(surface.pixelColor(0, 0).alpha(), surface.pixelColor(surface.width() // 2, 5).alpha())

    def test_practice_uses_empty_slots_only(self):
        g, host = self.g, self.win
        bar, wall = host.sidebar, host.wall
        bar.add_room(dict(room_id='101', uname='已关注', title='', live=False, face=''))
        before = host.current_state()
        g.go('double')
        self.wait_for_card()
        practice = g.practice
        first, second = practice.cards
        self.assertTrue(bar.items()[0].isVisible())
        self.assertTrue(first.isVisible())
        self.assertFalse(practice.players)
        self.assertFalse(g.mask().contains(g.stage.r['room0'].center()))
        one, two = wall.visible_tiles()[:2]
        QTest.mouseDClick(first, Qt.LeftButton)
        self.assertIs(practice.players[one].card, first)
        self.click('下一步')
        self.wait_for_card()
        self.assertEqual(g.page, 'drag')

        def drag(widget, slot):
            point = widget.mapFromGlobal(slot.mapToGlobal(slot.rect().center()))
            QTest.mousePress(widget, Qt.LeftButton)
            QTest.mouseMove(widget, point)
            QTest.mouseRelease(widget, Qt.LeftButton, Qt.NoModifier, point)

        drag(second, two)
        self.assertIs(practice.players[two].card, second)
        g.go('swap')
        drag(practice.players[one].video, two)
        self.assertIs(practice.players[two].card, first)
        self.assertIs(practice.players[one].card, second)
        player = practice.players[one]
        g.go('pause')
        player.pause_button.click()
        self.assertTrue(player.paused)
        g.go('full')
        player.fullscreen_button.click()
        self.assertIs(practice.zoom, player)
        QTest.keyClick(g, Qt.Key_Escape)
        self.assertIsNone(practice.zoom)
        self.assertIs(host.guide, g)
        g.go('chat')
        player.danmaku_button.click()
        self.assertTrue(player.danmaku_button.isChecked())
        self.assertFalse(any(t.room.get('room_id') for t in wall.tiles))
        self.assertEqual([r['room_id'] for r in bar.rooms()], ['101'])
        for key in ('wall', 'rooms'):
            self.assertEqual(before[key], host.current_state()[key])
        g.go('add')
        self.assertIsNone(g.practice)
        self.assertFalse(player.isVisible())
        self.assertFalse(first.isVisible())
        g.go('drag')
        self.assertFalse(g.practice.players)
        g.close()
        self.assertIsNone(g.practice)
        self.playback.assert_not_called()

    def test_guide_divider_drag(self):
        g, wall = self.g, self.win.wall
        wall.set_layout('1x2')
        g.go('double')
        for card in g.practice.cards:
            QTest.mouseDClick(card, Qt.LeftButton)
        self.assertEqual(len(g.practice.players), 2)
        for layout, delta in (('1x2', QPoint(95, 0)), ('2x1', QPoint(0, -60)), ('corner', QPoint(-80, 0))):
            wall.set_layout(layout)
            g.go('divider')
            self.wait_for_card()
            line = g.stage.r['divide']
            self.assertFalse(g.card.geometry().intersects(line))
            self.assertTrue(g.mask().contains(line.center()))
            original = wall.visible_tiles()[0].geometry()
            start = line.center()
            window = g.windowHandle()
            QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
            self.assertIsNotNone(wall._border_drag)
            self.assertEqual(wall._border_drag['origin'], start)
            QTest.mouseMove(window, start + delta)
            QTest.qWait(100)
            self.assertTrue(wall._border_preview.isVisible())
            self.assertEqual(g.divider.geometry().center(), start + delta)
            self.assertFalse(g.card.isVisible())
            QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, start + delta)
            self.assertIsNone(wall._border_drag)
            self.assertFalse(wall._border_preview.isVisible())
            self.assertTrue(g.card.isVisible())
            resized = wall.visible_tiles()[0].geometry()
            self.assertEqual(resized.bottomRight() - original.bottomRight(), delta)
            self.assertEqual(g.stage.r['divide'].center(), start + delta)
            self.assertFalse(g.card.geometry().intersects(g.divider.geometry()))
            for slot, player in g.practice.players.items():
                self.assertEqual(slot.geometry(), player.geometry())
        wall.set_layout('1x1')
        g.refresh_targets()
        self.assertFalse(g.stage.highlights())
        self.assertIn('没有可调整', g.card.findChild(QLabel, 'copy').text())
        self.playback.assert_not_called()

    def test_guide_divider_cancel(self):
        g, wall = self.g, self.win.wall
        wall.set_layout('1x2')
        g.go('swap')
        self.wait_for_card()
        g.go('divider')
        window = g.windowHandle()
        line = g.stage.r['divide']
        original = wall.visible_tiles()[0].geometry()
        start = line.center() + QPoint(14, 0)
        end = start + QPoint(-70, 0)
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(window, end)
        QTest.qWait(280)
        self.assertTrue(wall._border_preview.isVisible())
        self.assertFalse(g.card.isVisible())
        self.assertIsNone(g.travelling)
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, end)
        self.assertIsNone(wall._border_drag)
        self.assertFalse(wall._border_preview.isVisible())
        self.assertEqual(g.divider.geometry(), line)
        self.assertEqual(wall.visible_tiles()[0].geometry(), original)
        self.assertTrue(g.card.isVisible())
        self.click('下一步')
        self.assertFalse(g.divider.isVisible())

    def test_practice_preserves_occupied_slots(self):
        g, host = self.g, self.win
        for number, tile in enumerate(host.wall.visible_tiles()):
            tile.set_room(dict(room_id=str(200 + number), uname='离线', live=False))
        before = host.current_state()['wall']
        g.go('double')
        self.wait_for_card()
        self.assertIn('没有空位', g.card.findChild(QLabel, 'copy').text())
        QTest.mouseDClick(g.practice.cards[0], Qt.LeftButton)
        self.assertFalse(g.practice.players)
        self.assertEqual(host.current_state()['wall'], before)
        host.wall.visible_tiles()[0].set_room(None)
        QTest.mouseDClick(g.practice.cards[0], Qt.LeftButton)
        self.assertEqual(len(g.practice.players), 1)
        host.sidebar.add_room(dict(room_id='101', uname='刚开播', live=True, title='', face=''))
        g.go('drag')
        self.assertIsNone(g.practice)
        self.playback.assert_not_called()

    def test_live_follow_uses_real_wall(self):
        bar, g = self.win.sidebar, self.g
        bar.add_room(dict(room_id='101', uname='测试', live=True, title='', face=''))
        QTest.qWait(130)
        for page in g.steps:
            g.go(page)
            self.assertIsNone(g.practice)
            self.assertTrue(g.stage.transparent, page)
            self.assertFalse(g.stage.timer.isActive())
            self.playback.assert_not_called()
            if page in ('double', 'drag'):
                pos = bar.items()[0].mapTo(self.win.centralWidget(), bar.items()[0].rect().center())
                self.assertFalse(g.mask().contains(pos))
                self.assertFalse(g.mask().contains(g.stage.r['tile0'].center()))
        self.assertFalse(any(tile.room.get('room_id') for tile in self.win.wall.tiles))
        bar.add_room(dict(room_id='102', uname='第二位', live=True, title='', face=''))
        QTest.qWait(400)
        g.go('double')
        for item in bar.items():
            pos = item.mapTo(self.win.centralWidget(), item.rect().center())
            self.assertFalse(g.mask().contains(pos))
        QTest.mouseDClick(bar.items()[0], Qt.LeftButton)
        QTest.qWait(350)
        self.assertIsNotNone(self.win._tile_of('101'))
        self.assertEqual(g.page, 'double')
        self.click('下一步')
        self.assertEqual(g.page, 'drag')
        self.assertTrue(g.stage.transparent)
        self.assertIsNotNone(self.win._tile_of('101'))
        slot = self.win.wall.visible_tiles()[1]
        self.assertFalse(g.mask().contains(slot.mapTo(self.win.centralWidget(), slot.rect().center())))
        g.go('full')
        tile = self.win._tile_of('101')
        QTest.qWait(430)
        self.assertFalse(g.mask().contains(tile.close_button.mapTo(self.win.centralWidget(),
                                                                  tile.close_button.rect().center())))
        tile.set_controls_visible(True)
        g.refresh_targets()
        self.assertIn('extra', g.stage.highlights())
        body = g.card.findChild(QLabel, 'copy').text()
        self.assertNotIn('双击', body)
        self.assertIn('右上角', body)
        for button in (tile.fullscreen_button, tile.close_button):
            point = button.mapTo(self.win.centralWidget(), button.rect().center())
            self.assertFalse(g.mask().contains(point))
            self.assertTrue(any(g.stage.r[key].contains(point) for key in g.stage.highlights()))
        self.playback.assert_not_called()

    def test_add_panel_import_guide(self):
        from ddm.room_add_panel import RoomAddPanel
        g, bar = self.g, self.win.sidebar
        g.go('add')
        self.wait_for_card()
        with patch.object(RoomAddPanel, 'show', self.show_hidden):
            bar.navigation.add_button.click()
        panel = bar.room_add_panel
        self.assert_panel_clear(panel)
        self.assertTrue(panel.isVisible())
        self.assertIn('导入关注', g.card.findChild(QLabel, 'copy').text())
        self.assertFalse(g.card.geometry().intersects(g.stage.r['flyout']))
        self.assertFalse(g.mask().contains(g.stage.r['import'].center()))
        with patch.object(self.win.account_control, 'open_import_follows') as show:
            QTest.mouseClick(panel.import_button, Qt.LeftButton)
            self.assertTrue(show.called)
        g.refresh_targets()
        self.assertNotIn('import', g.stage.r)
        self.assertEqual(g.page, 'add')

    def test_panel_follows_real_picker(self):
        host, g = self.win, self.g
        for room_id in ('101', '102'):
            room = dict(room_id=room_id, uname='测试' + room_id, live=True, title='', face='')
            host.sidebar.add_room(room)
            host.add_to_wall(room)
        g.go('panel')
        panes = host.wall.pane_danmaku
        empty = host.wall.visible_tiles()[2]
        self.assertEqual(g.stage.r['tile1'].topLeft(), empty.mapTo(host.centralWidget(), QPoint()))
        cell = panes.cell_for_tile(empty)
        host.switch_tile_to_danmaku(cell)
        QTest.qWait(720)
        panel = panes.panels[cell]
        picker = panel.source_picker
        self.assertTrue(picker.expanded)
        self.assertIn('头像', g.card.findChild(QLabel, 'copy').text())
        self.assertNotIn('tile1', g.stage.highlights())
        def check_target(button):
            point = button.mapTo(host.centralWidget(), button.rect().center())
            self.assertFalse(g.mask().contains(point))
            self.assertTrue(any(g.stage.r[k].contains(point) for k in g.stage.highlights()))
            self.assertFalse(g.card.geometry().contains(point))
        for button in picker.buttons.values():
            check_target(button)
        picker.set_expanded(False, animate=False)
        g.refresh_targets()
        check_target(picker.anchor)
        QTest.mouseClick(picker.anchor, Qt.LeftButton)
        QTest.qWait(450)
        source = host._tile_of('102')
        check_target(picker.buttons[source])
        QTest.mouseClick(picker.buttons[source], Qt.LeftButton)
        # 头像正在收起时，已关联的按钮可能尚未重新显示。
        picker.anchor.hide()
        g.refresh_targets()
        self.assertFalse(g.stage.r['linked'].isEmpty())
        self.assertGreater(g.destination.x(), host.width() // 2)
        picker.anchor.show()
        QTest.qWait(500)
        self.assertIs(panes.target(panel), source)
        self.assertIn('已关联', g.card.findChild(QLabel, 'copy').text())
        self.click('完成')
        self.assertEqual(g.page, 'end')

    def test_account_choices(self):
        with patch.object(self.win, 'open_login') as login, patch.object(self.win, 'open_import_follows') as choose:
            self.click('快速设置')
            self.click('登录 B 站')
            login.assert_called_once_with('bilibili')
            self.assertEqual(self.g.page, 'login')
            with patch.object(bili, 'SESSION_DATA', 'local-test'):
                self.click('登录 B 站')
                self.assertEqual(self.g.page, 'import')
                choose.assert_not_called()
                self.click('选择关注')
                choose.assert_called_once_with()
                self.assertEqual(self.g.page, 'invite')
            self.click('自己探索')
            self.assertIsNone(self.win.guide)

    def start_exploring(self):
        self.g.close()
        # Keep targets on an actual screen even with WA_DontShowOnScreen.
        self.win.move(self.win.screen().availableGeometry().center() - self.win.rect().center())
        self.win.open_guide(replay=True, action='explore')
        QTest.qWait(50)
        self.assertIsNone(self.win.guide)
        mode = self.win.exploration
        self.assertTrue(mode.bar.isVisible())
        self.addCleanup(lambda: mode.stop() if self.win.exploration else None)
        return mode

    def test_explore_read_only_and_exit(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QKeyEvent, QWheelEvent
        mode = self.start_exploring()
        button = QPushButton('action', self.win)
        button.show()
        calls = []
        button.clicked.connect(lambda: calls.append(1))
        tile = self.win.wall.tiles[0]
        before = (tile.volume, self.win.wall.layout_id, self.win.state.get('guide_step'))
        with patch.object(self.win.shortcut_control, 'handle_shortcut') as shortcut:
            QTest.mouseClick(button, Qt.LeftButton)
            QTest.mouseDClick(button, Qt.LeftButton)
            QTest.keyClick(self.win, Qt.Key_R)
            QTest.keyClick(button, Qt.Key_Space)
            for kind in (QEvent.ShortcutOverride, QEvent.KeyPress, QEvent.KeyRelease):
                self.app.sendEvent(self.win.windowHandle(), QKeyEvent(kind, Qt.Key_R, Qt.NoModifier))
            self.assertFalse(shortcut.called)
        wheel = QWheelEvent(QPointF(2, 2), QPointF(tile.mapToGlobal(QPoint(2, 2))), QPoint(),
                            QPoint(0, -120), Qt.NoButton, Qt.ShiftModifier, Qt.ScrollUpdate, False)
        self.app.sendEvent(tile, wheel)
        self.assertEqual(calls, [])
        self.assertEqual(before, (tile.volume, self.win.wall.layout_id, self.win.state.get('guide_step')))
        self.playback.assert_not_called()
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.assertIsNone(self.win.exploration)
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertEqual(calls, [1])

    def test_explore_browse_and_detail(self):
        mode = self.start_exploring()
        from ddm.settings_pages import PAGE_INDEX
        bar = self.win.sidebar
        from PySide6.QtGui import QCursor
        point = bar.layout_button.mapToGlobal(bar.layout_button.rect().center())
        # A test on a hidden Windows desktop must not depend on the real pointer.
        with patch.object(QCursor, 'pos', return_value=point), \
                patch.object(QApplication, 'widgetAt', return_value=bar.layout_button):
            mode._poll()
            self.assertTrue(mode.outline.isVisible())
            self.assertFalse(mode.bubble.isVisible())
            QTest.qWait(260)
            self.assertTrue(mode.bubble.isVisible(), (mode.rect, self.win.screen().availableGeometry()))
        self.assertEqual(mode.bubble.title.text(), '布局预设')
        self.assertEqual(mode.bubble.mode.text(), '可浏览')
        self.assertFalse(mode.bubble.geometry().intersects(mode.bar.geometry()))
        mode.inspect(mode.bubble, mode.bubble.geometry().center())
        self.assertTrue(mode.bubble.isVisible())
        QTest.mouseClick(mode.bubble.detail_button, Qt.LeftButton)
        QTest.qWait(120)
        dialog = mode.settings
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.nav.currentRow(), PAGE_INDEX['guide'])
        self.assertEqual(dialog.stack.currentWidget().view, ('article', 'choose-layout'))
        item = dialog.nav.visualItemRect(dialog.nav.item(PAGE_INDEX['playback']))
        QTest.mouseClick(dialog.nav.viewport(), Qt.LeftButton, pos=item.center())
        self.assertEqual(dialog.nav.currentRow(), PAGE_INDEX['playback'])
        from ddm.ui import ToggleSwitch
        switch = next(w for w in dialog.stack.currentWidget().findChildren(ToggleSwitch)
                      if w.isVisible() and w.isEnabled())
        checked = switch.isChecked()
        QTest.mouseClick(switch, Qt.LeftButton)
        self.assertEqual(switch.isChecked(), checked)
        self.assertFalse(dialog._auto_save_enabled)
        dangerous = QPushButton('恢复默认背景', dialog.stack.currentWidget(), objectName='SettingsRelatedAction')
        calls = []
        dangerous.clicked.connect(lambda: calls.append(True))
        dangerous.show()
        QTest.mouseClick(dangerous, Qt.LeftButton)
        self.assertFalse(calls)
        QTest.mouseClick(dialog.window_header.close_button, Qt.LeftButton)
        self.assertFalse(dialog.isVisible())
        QTest.mouseClick(mode.bar.exit_button, Qt.LeftButton)
        self.assertIsNone(self.win.exploration)

    def test_explore_panels_do_not_apply_or_consume_notices(self):
        mode = self.start_exploring()
        bar = self.win.sidebar
        layout = self.win.wall.layout_id
        QTest.mouseClick(bar.layout_button, Qt.LeftButton)
        picker = mode.panel
        self.assertTrue(picker.isVisible())
        name = next(key for key in picker.tabs.buttons if key != picker.group())
        QTest.mouseClick(picker.tabs.buttons[name], Qt.LeftButton)
        self.assertEqual(picker.group(), name)
        self.assertTrue(mode._is_tab(picker.tabs.buttons[name]))
        card = next(b for b in picker.findChildren(QToolButton) if b.isVisible() and b.text())
        QTest.mouseClick(card, Qt.LeftButton)
        self.assertEqual(self.win.wall.layout_id, layout)
        mode.close_panel()
        center = bar.notification_button.center
        center.add('仅测试', kind='info')
        unread = [e.unread for e in center.entries]
        QTest.mouseClick(bar.notification_button, Qt.LeftButton)
        self.assertTrue(mode.panel.isVisible())
        self.assertEqual(unread, [e.unread for e in center.entries])
        mode.close_panel()
        with patch.object(self.win.wall_replay, 'configure') as configure:
            QTest.mouseClick(bar.replay_button, Qt.LeftButton)
            self.assertIsNotNone(self.win.wall_replay.dialog)
            mode.close_panel()
            self.assertIsNone(self.win.wall_replay.dialog)
            configure.assert_not_called()
        with patch.object(self.win.wall_removal, 'remove_selected') as remove:
            previous = self.win.wall_removal.selected
            QTest.mouseClick(bar.clear_wall_button, Qt.LeftButton)
            QTest.mouseClick(mode.panel.scope_buttons['all'], Qt.LeftButton)
            QTest.mouseClick(mode.panel.remove_button, Qt.LeftButton)
            mode.close_panel()
            self.assertIs(self.win.wall_removal.selected, previous)
            remove.assert_not_called()
        QTest.mouseClick(bar.workspace_controls.launcher, Qt.LeftButton)
        self.assertTrue(bar.workspace_controls.popup.isVisible())
        with patch.object(self.win.shortcut_control, 'handle_shortcut') as shortcut:
            QTest.keyClick(bar.workspace_controls.search, Qt.Key_R)
            self.assertFalse(shortcut.called)
            self.assertEqual(bar.workspace_controls.search.text(), '')
        mode.stop()
        self.assertFalse(bar.workspace_controls.popup.isVisible())

    def test_explore_player_and_menus(self):
        mode = self.start_exploring()
        tile = self.win.wall.tiles[0]
        tile.set_controls_visible(False)
        mode.inspect(tile, tile.mapToGlobal(QPoint(10, 10)))
        self.assertTrue(tile._overlay_visible)
        record = tile.recording_button
        mode.inspect(record, record.mapToGlobal(record.rect().center()))
        self.assertIs(mode.target[0], record)
        mode._explain()
        self.assertTrue(mode.bubble.isVisible(), (mode.rect, self.win.screen().availableGeometry()))
        self.assertIn('快捷键', mode.bubble.bindings.text())
        calls = []
        record.clicked.connect(lambda: calls.append('record'))
        QTest.mouseClick(record, Qt.LeftButton)
        self.assertFalse(calls)
        if getattr(tile, '_capture_mode', '') == 'combined':
            self.assertEqual(list(mode.panel.items.values()), ['manual-record', 'save-replay'])
        mode.close_panel()
        QTest.mouseClick(tile, Qt.RightButton)
        self.assertTrue(mode.panel.items)
        mode.close_panel()
        self.assertFalse(tile._overlay_visible)
        bar = self.win.sidebar
        QTest.mouseClick(bar.wall_settings_button, Qt.LeftButton)
        panel = mode.panel
        self.assertTrue(panel.isVisible())
        QTest.mouseClick(panel.volume, Qt.LeftButton)
        self.assertIs(self.win.exploration, mode)
        mode.close_panel()
        QTest.mouseClick(bar.navigation.monitor_button, Qt.LeftButton)
        panel = mode.panel
        self.assertTrue(panel.isVisible())
        QTest.mouseClick(panel.settings_button, Qt.LeftButton)
        self.assertFalse(panel.isVisible())
        self.assertTrue(mode.settings.isVisible())
        self.assertEqual(mode.settings.PAGES[mode.settings.nav.currentRow()][0], 'streamer_defaults')
        mode.stop()
        self.playback.assert_not_called()

    def test_explore_settings_and_tour_handoff(self):
        mode = self.start_exploring()
        before = dict(self.win.settings)
        from ddm.settings_pages import SETTINGS_PAGES
        for key, _title in SETTINGS_PAGES:
            mode.browse(key)
            self.app.processEvents()
            self.assertTrue(mode.settings.stack.currentWidget().isVisible(), key)
        self.assertEqual(before, self.win.settings)
        mode.browse('guide')
        page = mode.settings.stack.currentWidget()
        self.assertFalse(page.explore.isVisible())
        self.assertIsNone(self.win.guide)
        QTest.mouseClick(page.search, Qt.LeftButton)
        QTest.keyClicks(page.search, 'REC')
        self.assertEqual(page.view, ('search', 'REC'))
        page.search.setText('布局')
        QTest.keyClick(page.search, Qt.Key_Return)
        self.assertEqual(page.view[0], 'article')
        self.assertIsNone(self.win.guide)
        page.scroll.ensureWidgetVisible(page.launch_tour)
        with patch.object(HostedGuide, 'show', self.show_hidden):
            QTest.mouseClick(page.launch_tour, Qt.LeftButton)
            QTest.qWait(100)
        self.assertIsNone(self.win.exploration)
        self.assertEqual(self.win.guide.page, 'overview')
        self.playback.assert_not_called()

    def test_explore_from_local_settings(self):
        self.g.close()
        dialog = self.win._create_settings_dialog()
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        entry = dialog.findChild(HelpButton)
        QTimer.singleShot(100, entry.click)
        QTimer.singleShot(350, dialog, lambda: dialog.stack.currentWidget().explore.click())
        QTimer.singleShot(1800, dialog, dialog.reject)
        dialog.exec()
        QTest.qWait(160)
        self.assertIsNotNone(self.win.exploration)
        self.win.exploration.stop()
        self.assertIsNone(self.app.overrideCursor())
        self.app.setOverrideCursor(Qt.CrossCursor)
        try:
            with patch.object(self.win, '_show_notice') as notice:
                self.win.open_guide(action='explore')
                self.assertIsNone(self.win.exploration)
                notice.assert_called_once()
                self.assertEqual(self.app.overrideCursor().shape(), Qt.CrossCursor)
        finally:
            self.app.restoreOverrideCursor()

    def test_explore_from_worker(self):
        self._worker_request('--explore-probe')

    def test_settings_worker_guide(self):
        self._worker_request('--settings-probe')

    def _worker_request(self, probe):
        from ddm import settings_process
        self.g.go('drag')
        self.g.close()
        client = self.win._get_settings_process()
        self.win._available_update = {'version': '99.1', 'notes': '新版说明', 'url': 'omitted'}
        worker = [sys.executable, ['-m', 'design.guide.test_accept', probe]]
        with patch.object(settings_process, 'worker_command', return_value=worker), \
                patch.dict(os.environ, DDM_SETTINGS_PROCESS='1'), \
                patch.object(HostedGuide, 'show', self.show_hidden):
            try:
                self.win._open_sidebar_settings()
                for _ in range(400):
                    if self.win.guide is not None or self.win.exploration is not None:
                        break
                    QTest.qWait(40)
                self.assertFalse(client.visible)
                if probe == '--explore-probe':
                    self.assertIsNotNone(self.win.exploration)
                    self.win.exploration.stop()
                    self.assertEqual(self.win.current_state()['guide_step'], 'drag')
                    return
                self.assertIsNotNone(self.win.guide)
                self.assertEqual(self.win.guide.page, 'drag')
            finally:
                client.stop()
                client.finish()

    def test_settings_resume(self):
        self.g.go('drag')
        QTest.keyClick(self.g, Qt.Key_Escape)
        self.assertEqual(self.win.current_state()['guide_step'], 'drag')
        self.playback.assert_not_called()
        dialog = self.win._create_settings_dialog()
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        entry = dialog.findChild(HelpButton)
        self.assertEqual(entry.accessibleName(), '使用指南')
        self.assertEqual(entry.height(), 44)
        layout = dialog.navigation.layout()
        divider = layout.itemAt(layout.indexOf(entry) - 1).widget()
        self.assertEqual(divider.objectName(), 'SettingsRelatedDivider')
        self.assertEqual(divider.height(), 1)
        self.assertFalse(entry.grab().isNull())
        dialog.navigation.set_collapsed(True, animate=False)
        QTimer.singleShot(100, entry.click)
        QTimer.singleShot(350, dialog, lambda: dialog.stack.currentWidget().actions['resume'].click())
        QTimer.singleShot(1800, dialog, dialog.reject)
        with patch.object(HostedGuide, 'show', self.show_hidden):
            dialog.exec()
            QTest.qWait(180)
        self.assertTrue(entry.isVisibleTo(dialog))
        dialog.deleteLater()
        self.g = self.win.guide
        self.assertIsNotNone(self.g)
        self.assertEqual(self.g.page, 'drag')
        self.assertTrue(self.g.stage.transparent)
        self.assertIsNotNone(self.g.practice)
        self.playback.assert_not_called()
        self.g.close()
        self.playback.assert_not_called()

    def test_real_account_and_import_dialogs(self):
        from ddm.account_dialog import AccountPlatformDialog
        from ddm.login import LoginWindow

        rooms = [dict(room_id=str(i), uname=f'离线主播 {i}', live=False, title='', face='')
                 for i in (101, 102)]
        original = AccountPlatformDialog.exec
        shown = []

        def display(dialog):
            dialog.setAttribute(Qt.WA_DontShowOnScreen)
            shown.append((dialog.import_follows, bool(dialog.findChild(QLabel, 'guideImportHint'))))

            def choose():
                page = dialog.page
                if isinstance(page, LoginWindow):
                    page._on_success('offline-test')
                else:
                    listing = page.list
                    rect = listing.visualItemRect(listing.item(1))
                    QTest.mouseClick(listing.viewport(), Qt.LeftButton, pos=rect.center())
                    # 勾选后由关注页的零间隔定时器更新选择计数并启用按钮。
                    QTimer.singleShot(50, page, page.import_button.click)

            QTimer.singleShot(100, dialog, choose)
            QTimer.singleShot(2500, dialog, dialog.reject)
            return original(dialog)

        with ExitStack() as stack:
            stack.callback(bili.set_login_cookies, '', '', '')
            stack.enter_context(patch.object(AccountPlatformDialog, 'exec', display))
            stack.enter_context(patch.object(LoginWindow, 'start_login'))
            stack.enter_context(patch.object(AccountPlatformDialog, '_load_bili',
                                             lambda dialog: dialog._show_rooms(rooms)))
            stack.enter_context(patch.object(self.win, 'load_avatars_for'))
            stack.enter_context(patch('ddm.online_ui.show_result'))
            self.click('快速设置')
            self.click('登录 B 站')
            self.assertEqual(self.g.page, 'import')
            self.assertEqual(self.win.sidebar.rooms(), [])
            self.click('选择关注')
            self.assertEqual(shown, [(False, False), (True, True)])
            self.assertEqual(self.g.page, 'invite')
            self.assertEqual(self.win.current_state()['rooms'], ['102'])
            self.click('开始导览')
            self.assertTrue(self.g.stage.transparent)
            self.g.go('double')
            self.assertTrue(self.g.stage.transparent)
            self.assertIsNotNone(self.g.practice)
            self.g.close()
            self.assertEqual(self.win.current_state()['rooms'], ['102'])


def startup_probe(directory):
    # 在全新的子进程跑正式入口，配置、日志和凭据路径全部落在临时目录。
    from ddm import user_notice
    from dev.checks.bootstrap import require_local_network
    root = Path(directory)
    entry = root / 'main.py'
    shutil.copyfile('main.py', entry)
    config.REPO = str(root)
    plugins.DEFAULT_PLUGINS_DIR = str(root / 'plugins_user')
    isolated = '--isolated' in sys.argv
    sys.argv = [str(entry)] + (['--guide-accept'] if isolated else [])
    expected = root / 'work/guide-profile' if isolated else root
    config.DATA_ROOT = str(root)
    config.CONFIG_PATH = str(root / 'utils/config.json')
    os.environ.pop('DDM_NO_SAVE', None)
    sys.addaudithook(lambda event, args: require_local_network(event, args, []))
    phase = 'second' if (root / 'first').exists() else 'first'

    def notice(dialog):
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        QTimer.singleShot(5, dialog.accept)
        return super(user_notice.UserNoticeDialog, dialog).exec()

    def show(host):
        host.setAttribute(Qt.WA_DontShowOnScreen)
        host.show()
        host._startup_update_timer.stop()

        def verify():
            try:
                assert Path(config.CONFIG_PATH) == expected / 'utils/config.json'
                assert ('引导验收版' in host.windowTitle()) == isolated
                assert host.state['user_notice_accepted']
                if phase == 'first':
                    assert host.guide.page == 'welcome'
                    host.guide.go('pip')
                    host.guide.close()
                else:
                    assert host.guide is None
                    assert host.state['guide_step'] == 'pip'
                (root / phase).touch()
            finally:
                host._tray.request_exit()

        QTimer.singleShot(250, host, verify)

    with patch.object(user_notice.UserNoticeDialog, 'exec', notice), \
            patch.object(config, 'initialize_paths'), \
            patch('ddm.app_notices.AppNotices.check_official_announcement'), \
            patch.object(MainWindow, 'show_initial_maximized', show), \
            patch.object(HostedGuide, 'show', HostTests.show_hidden):
        runpy.run_path(str(entry), run_name='__main__')


class StartupTests(unittest.TestCase):
    def test_two_launches(self):
        self.check_launches('--isolated')

    def test_normal_startup(self):
        self.check_launches()

    def check_launches(self, *options):
        with TemporaryDirectory() as temp:
            for phase in ('first', 'second'):
                result = subprocess.run([sys.executable, '-m', 'design.guide.test_accept', '--boot', temp, *options],
                                        capture_output=True, timeout=50)
                self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', 'replace')[-1000:])
                self.assertTrue((Path(temp) / phase).exists())


if __name__ == '__main__':
    if sys.argv[1:2] in (['--settings-probe'], ['--explore-probe']):
        explore = sys.argv[1] == '--explore-probe'
        from ddm import settings_process, settings_worker

        def click_guide(dialog):
            dialog.setAttribute(Qt.WA_DontShowOnScreen)
            dialog.show()
            dialog.findChild(HelpButton).click()
            guide = dialog.stack.currentWidget()
            from ddm import version
            notes = Path(__file__).resolve().parents[2] / 'docs' / 'releases' / f'RELEASE-v{version.VERSION}.md'
            if notes.exists() and not version.UPDATE_REVISION:
                assert guide.installed[3].strip() == notes.read_text(encoding='utf-8-sig').strip()

            def resume_when_synced():
                if not dialog.guide_offer:
                    QTimer.singleShot(50, dialog, resume_when_synced)
                    return
                assert dialog.guide_offer == {'version': '99.1', 'notes': '新版说明'}
                assert guide.available[0] == 'v99.1'
                (guide.explore if explore else guide.actions['resume']).click()

            QTimer.singleShot(0, dialog, resume_when_synced)

        with patch.object(settings_process, '_activate_dialog', click_guide):
            sys.exit(settings_worker.run_worker())
    if sys.argv[1:2] == ['--boot']:
        startup_probe(sys.argv[2])
    unittest.main(verbosity=2)
