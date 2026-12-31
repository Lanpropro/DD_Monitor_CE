"""Offline navigation, plugin overflow, action ownership and orientation regression."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ['DDM_NO_SAVE'] = '1'
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QAbstractAnimation, QEvent, QObject, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import (QAction, QColor, QEnterEvent, QFocusEvent, QIcon, QImage, QInputDevice,
                          QMouseEvent, QPainter, QPixmap, QPointingDevice, QTransform, QWheelEvent)
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLineEdit, QStyle, QToolButton, QVBoxLayout, QWidget
from ddm import continuous_corners as corners, motion, theme
from ddm.auto_recording import AutoRecording
from ddm.capture_control import CaptureControl, MonitorEntry
from ddm.dock_feedback import DockFeedback, REST, active, icon_color
from ddm.plugins import PluginContext, PluginManager
from ddm.sidebar_navigation import RAIL_WIDTH
from ddm.widgets import Sidebar

APP = QApplication.instance() or QApplication([])


def settle():
    for _ in range(5):
        APP.processEvents()


class PanelMotionTests(unittest.TestCase):
    def setUp(self):
        from ddm import panel_motion
        from PySide6.QtWidgets import QFrame
        self.fx = panel_motion
        self.enabled = self.enterContext(patch.object(motion, 'enabled', return_value=True))
        self.host = QWidget()
        self.anchor = QToolButton(self.host)
        self.anchor.setGeometry(8, 10, 32, 32)
        self.host.setGeometry(35, 35, 470, 370)
        self.host.show()
        self.panel = QFrame(self.host, Qt.Popup | Qt.FramelessWindowHint)
        self.panel.setStyleSheet('background:#123456')
        self.edit = QLineEdit(self.panel)
        self.edit.setText('test')
        self.panel.setGeometry(self.anchor.mapToGlobal(QPoint(46, 0)).x(), 60, 260, 160)
        settle()

    def tearDown(self):
        self.host.hide()
        self.panel.hide()
        self.host.deleteLater()
        APP.sendPostedEvents(None, QEvent.DeferredDelete)
        settle()

    def test_panel_preference_controls_all_profiles_and_interrupts_close(self):
        self.host.settings = {'settings_panel_motion': False}
        for kind in self.fx._PROFILES:
            with self.subTest(kind=kind):
                self.fx.show_panel(self.panel, self.anchor, kind)
                self.assertTrue(self.panel.isVisible())
                self.assertIsNone(self.fx._Surface.active)
                self.assertEqual(self.panel.windowOpacity(), 1.)
                self.panel.hide()
                self.assertIsNone(self.fx._Surface.active)
        self.host.settings['settings_panel_motion'] = True
        self.fx.show_panel(self.panel, self.anchor, 'monitor')
        self.assertIsNotNone(self.fx._Surface.active)
        self.host.settings['settings_panel_motion'] = False
        self.panel.hide()
        self.assertIsNone(self.fx._Surface.active)
        self.assertEqual(self.panel.windowOpacity(), 1.)

    def test_profiles_keep_real_popup_geometry_and_input(self):
        for kind, up, down in (('layout', 200, 160), ('functions', 160, 120), ('notifications', 180, 140),
                               ('monitor', 180, 140), ('add', 160, 120), ('remove', 160, 120),
                               ('replace', 140, 100), ('pip', 180, 140), ('replay', 180, 140)):
            with self.subTest(kind=kind):
                self.fx.show_panel(self.panel, self.anchor, kind)
                surface = self.fx._Surface.active
                self.assertEqual(surface.kind, kind)
                self.assertEqual(surface.animation.duration(), up)
                self.assertTrue(surface.testAttribute(Qt.WA_ShowWithoutActivating))
                self.assertTrue(surface.windowFlags() & Qt.WindowTransparentForInput)
                self.assertTrue(self.panel.isVisible())
                self.assertIs(APP.activePopupWidget(), self.panel)
                target = self.panel.geometry()
                surface.animation.setCurrentTime(up // 2)
                self.assertEqual(self.panel.geometry(), target)
                frame = surface.grab().toImage()
                self.assertFalse(frame.isNull())
                surface.animation.setCurrentTime(up)
                self.assertEqual(self.panel.windowOpacity(), 1.)
                self.assertIsNone(self.fx._Surface.active)
                self.panel.hide()
                self.assertFalse(self.panel.isVisible())
                closing = self.fx._Surface.active
                self.assertFalse(closing.opening)
                self.assertEqual(closing.animation.duration(), down)
                closing.animation.setCurrentTime(down)
                self.assertIsNone(self.fx._Surface.active)

    def test_reversal_reopen_input_and_reduced_motion(self):
        self.fx.show_panel(self.panel, self.anchor, 'functions')
        surface = self.fx._Surface.active
        surface.animation.setCurrentTime(80)
        self.panel.hide()
        self.assertIs(self.fx._Surface.active, surface)
        self.assertAlmostEqual(surface.progress, .5)
        self.assertEqual(surface.animation.duration(), 60)
        surface.animation.setCurrentTime(30)
        self.fx.show_panel(self.panel, self.anchor, 'functions')
        reopened = self.fx._Surface.active
        self.assertTrue(reopened.opening)
        self.assertAlmostEqual(reopened.progress, .25)
        self.fx.show_panel(self.panel, self.anchor, 'functions')
        self.assertIs(self.fx._Surface.active, reopened)
        QTest.keyClicks(self.edit, 'a')
        self.assertEqual(self.edit.text(), 'testa')
        self.assertEqual(self.panel.windowOpacity(), 1.)
        self.assertIsNone(self.fx._Surface.active)
        self.enabled.return_value = False
        self.panel.hide()
        self.fx.show_panel(self.panel, self.anchor, 'layout')
        self.assertTrue(self.panel.isVisible())
        self.assertIsNone(self.fx._Surface.active)
        self.panel.hide()
        self.assertIsNone(self.fx._Surface.active)

    def test_child_panel_hands_off_on_typing_without_hiding_siblings(self):
        child = QWidget(self.host)
        edit = QLineEdit(child)
        self.fx.show_panel(child, self.anchor, 'add')
        surface = self.fx._Surface.active
        self.assertFalse(surface.isWindow())
        self.assertTrue(surface.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertEqual(surface.mapToGlobal(QPoint()), child.mapToGlobal(QPoint()))
        QTest.keyClicks(self.anchor, 'x')
        self.assertIs(self.fx._Surface.active, surface)
        QTest.keyClicks(edit, 'a')
        self.assertEqual(edit.text(), 'a')
        self.assertIsNone(child.graphicsEffect())
        self.assertIsNone(self.fx._Surface.active)

    @unittest.skipUnless(APP.platformName() == 'windows', 'requires native Windows visibility')
    def test_close_commits_while_original_window_is_still_visible(self):
        import ctypes
        from ctypes import wintypes
        visible = ctypes.windll.user32.IsWindowVisible
        visible.argtypes = [wintypes.HWND]
        for dismiss in (self.panel.hide, self.panel.close):
            self.fx.show_panel(self.panel, self.anchor, 'layout')
            opening = self.fx._Surface.active
            opening.animation.setCurrentTime(opening.animation.duration())
            hwnd = int(self.panel.winId())
            frames = []
            prime = motion.prime_window

            def record(*args):
                prime(*args)
                frames.append(bool(visible(hwnd)))

            with patch.object(motion, 'prime_window', record):
                dismiss()
            self.assertEqual(frames, [True])
            self.assertFalse(visible(hwnd))
            self.assertFalse(self.fx._Surface.active.opening)
            self.fx._Surface.active.finish()

    def test_replay_toolbar_animates_plain_plugin_dialog(self):
        from PySide6.QtCore import QSize
        from PySide6.QtWidgets import QDialog, QVBoxLayout
        from ddm.toolbar_panel import ToolbarPanel
        self.host.sidebar = SimpleNamespace(replay_button=self.anchor)
        dialog = QDialog(self.host)
        QVBoxLayout(dialog)
        toolbar = ToolbarPanel(dialog, self.host, self.anchor, below=False, preferred_size=QSize(240, 180))
        self.assertTrue(toolbar.attach())
        dialog.show()
        opening = self.fx._Surface.active
        self.assertIsNotNone(opening)
        self.assertEqual(opening.kind, 'replay')
        opening.animation.setCurrentTime(opening.animation.duration())
        dialog.reject()
        closing = self.fx._Surface.active
        self.assertFalse(closing.opening)
        self.assertEqual(closing.kind, 'replay')

    def test_layout_uses_button_in_both_sidebar_states_and_flips_near_top(self):
        from ddm.sidebar_layout_picker import SidebarLayoutPicker
        host = self.host
        host._layout_id = '2x2'
        host.layout_button = self.anchor
        host.side = 'left'
        host._on_layout_chosen = lambda key: None
        host.resize(620, 610)
        host.move(APP.primaryScreen().availableGeometry().topLeft() + QPoint(30, 30))
        picker = SidebarLayoutPicker(host)
        for host.collapsed, y in ((False, 552), (True, 552), (True, 12)):
            self.anchor.move(24, y)
            picker.open_layout_picker()
            panel = host._picker
            origin = self.anchor.mapToGlobal(QPoint())
            expected = origin.y() - panel.height() - 6 if y > 12 else origin.y() + self.anchor.height() + 6
            # move() positions the outer frame, including the offscreen backend's border.
            self.assertEqual(panel.windowHandle().framePosition(), QPoint(origin.x(), expected))
            panel.close()

    def test_monitor_popup_uses_its_button_and_stops_refresh_on_escape(self):
        from ddm.sidebar_monitor_menu import StreamerMonitorMenu
        menu = StreamerMonitorMenu(self.anchor)
        menu.read_rows = lambda: (MonitorEntry('fixture:1', '测试主播', 'monitoring', live=True),)
        with patch('ddm.streamer_monitor_panel.images.load_room_avatar', return_value=QPixmap()):
            self.anchor.click()
        opening = self.fx._Surface.active
        self.assertIsNotNone(opening)
        self.assertEqual(opening.kind, 'monitor')
        self.assertIs(opening.anchor, self.anchor)
        self.assertIs(APP.activePopupWidget(), menu)
        self.assertTrue(menu.panel.rows.itemAt(0).widget().isVisible())
        self.assertTrue(menu.panel._timer.isActive())
        opening.animation.setCurrentTime(opening.animation.duration())
        QTest.keyClick(menu.panel.scroll, Qt.Key_Escape)
        self.assertFalse(self.anchor.isChecked())
        self.assertFalse(menu.panel._timer.isActive())
        closing = self.fx._Surface.active
        self.assertIsNotNone(closing)
        self.assertFalse(closing.opening)
        self.assertEqual(closing.kind, 'monitor')
        closing.animation.setCurrentTime(closing.animation.duration())
        self.assertIsNone(self.fx._Surface.active)

    def test_switch_and_hide_owner_restore_controls(self):
        self.panel.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
        other = QWidget(self.host, Qt.Tool | Qt.FramelessWindowHint)
        self.fx.show_panel(self.panel, self.anchor, 'pip')
        self.fx.show_panel(other, self.anchor, 'replay')
        self.assertEqual(self.panel.windowOpacity(), 1.)
        self.assertEqual(self.fx._Surface.active.kind, 'replay')
        self.host.hide()
        self.assertEqual(other.windowOpacity(), 1.)
        self.assertIsNone(self.fx._Surface.active)


class WorkspaceControlTests(unittest.TestCase):
    def test_plugin_card_drag_shows_ghost_and_releases_owner_on_cancel(self):
        from unittest.mock import Mock
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QPixmap
        from PySide6.QtWidgets import QListView
        source=QListView(self.host)
        source.show()
        mime=QMimeData()
        mime.setData('application/x-test-card',b'fixture')
        pixmap=QPixmap(100,60)
        pixmap.fill(Qt.red)
        done=Mock()
        session=self.sidebar.drag_session
        try:
            self.assertTrue(self.context.start_sidebar_drag(source,mime,pixmap,QPoint(20,30),
                source.mapToGlobal(QPoint(20,30)),on_finished=done))
            self.assertTrue(session.ghost.isVisible())
            self.assertIs(session.area,source)
            self.assertEqual(session.plugin_owner,'workspace-test')
            self.assertFalse(self.context.start_sidebar_drag(source,mime,pixmap,QPoint(),QPoint(),on_finished=Mock()))
            self.context._clear_workspace_controls()
            done.assert_called_once()
            self.assertFalse(session.active)
            self.assertIsNone(session.ghost)
            self.assertIsNone(QWidget.mouseGrabber())
            self.assertIsNone(QWidget.keyboardGrabber())
        finally:
            session.cancel()
            source.deleteLater()

    def test_plugin_card_drag_source_hide_cancels_once(self):
        from unittest.mock import Mock
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QPixmap
        source=QWidget(self.host)
        source.show()
        done=Mock()
        self.context.start_sidebar_drag(source,QMimeData(),QPixmap(20,20),QPoint(),QPoint(),on_finished=done)
        source.hide()
        self.context.cancel_sidebar_drag()
        done.assert_called_once()
        self.assertFalse(self.sidebar.drag_session.active)
        source.deleteLater()

    def test_sidebar_extension_search_keeps_follow_query_and_header(self):
        from unittest.mock import Mock
        self.sidebar.search.setText('示例主播1')
        widget, query = QWidget(), Mock()
        icon = self.host.style().standardIcon(QStyle.SP_MediaPlay)
        self.context.register_sidebar_page('order',widget,title='观看顺序',icon=icon,on_filter=query)
        pages = self.sidebar.plugin_pages
        pages.select(('workspace-test','order'))
        self.sidebar.search.setText('视频')
        query.assert_called_with('视频')
        self.assertEqual(self.sidebar.filter_text,'示例主播1')
        self.assertFalse(self.sidebar.navigation.add_button.isHidden())
        self.assertEqual(self.sidebar.navigation.title.text(),'关注')
        self.sidebar.navigation.follow_button.click()
        self.assertIsNone(pages.current)
        self.assertTrue(self.sidebar.scroll.isVisible())
        self.assertEqual(self.sidebar.search.text(),'示例主播1')
        self.context.unregister_sidebar_page('order')
        widget.deleteLater()

    def test_sidebar_refresh_follows_selected_page_and_restores_follow_progress(self):
        from unittest.mock import Mock
        page, refresh = QWidget(), Mock()
        icon = self.host.style().standardIcon(QStyle.SP_MediaPlay)
        self.context.register_sidebar_page('order', page, title='观看顺序', icon=icon, on_refresh=refresh)
        pages, button = self.sidebar.plugin_pages, self.sidebar.refresh_button
        follow = QSignalSpy(self.sidebar.refreshRequested)
        self.sidebar.set_refreshing(True)
        pages.select(('workspace-test', 'order'))
        self.assertEqual(button.accessibleName(), '刷新观看顺序')
        self.assertFalse(button.property('refreshing'))
        button.click()
        refresh.assert_called_once_with()
        self.assertEqual(follow.count(), 0)
        self.context.set_sidebar_page_refreshing('order', True)
        self.sidebar.set_refreshing(False)
        self.assertTrue(button.property('refreshing'))
        pages.select()
        self.assertFalse(button.property('refreshing'))
        self.assertEqual(button.accessibleName(), '刷新关注状态')
        self.assertIn('关注列表', button.toolTip())
        button.click()
        self.assertEqual(follow.count(), 1)
        pages.select(('workspace-test', 'order'))
        self.assertTrue(button.property('refreshing'))
        self.context.unregister_sidebar_page('order')
        self.context.set_sidebar_page_refreshing('order', True)
        self.assertFalse(button.property('refreshing'))
        button.click()
        self.assertEqual(follow.count(), 2)
        refresh.assert_called_once_with()
        page.deleteLater()

    def test_sidebar_extension_switches_follow_and_cleans_only_its_owner(self):
        first, second = QWidget(), QWidget()
        icon = self.host.style().standardIcon(QStyle.SP_MediaPlay)
        self.context.register_sidebar_page('order', first, title='观看顺序', icon=icon)
        pages = self.sidebar.plugin_pages
        pages.add('other', 'other', second, '其他页面', icon)
        pages.select(('workspace-test','order'))
        settle()
        self.assertTrue(first.isVisible())
        self.assertTrue(self.sidebar.scroll.isHidden())
        self.assertFalse(self.sidebar.search.isHidden())
        self.assertEqual(self.sidebar.navigation.title.text(),'关注')
        self.sidebar.navigation.all_button.click()
        self.assertTrue(first.isHidden())
        self.assertFalse(self.sidebar.scroll.isHidden())
        self.context._clear_workspace_controls()
        self.assertNotIn(('workspace-test','order'),pages.entries)
        self.assertIn(('other','other'),pages.entries)
        self.assertIsNone(first.parentWidget())
        pages.remove_owner('other')
        first.deleteLater()
        second.deleteLater()

    def test_sidebar_extension_collapsed_and_portrait_restore_follow(self):
        widget = QWidget()
        icon = self.host.style().standardIcon(QStyle.SP_MediaPlay)
        self.context.register_sidebar_page('order',widget,title='观看顺序',icon=icon)
        pages = self.sidebar.plugin_pages
        pages.select(('workspace-test','order'))
        self.sidebar.set_collapsed(True,animate=False)
        self.assertIsNone(pages.current)
        self.assertTrue(widget.isHidden())
        self.sidebar.set_collapsed(False,animate=False)
        pages.select(('workspace-test','order'))
        self.sidebar.set_side('top')
        settle()
        self.assertIsNone(pages.current)
        self.assertTrue(widget.isHidden())
        self.sidebar.set_side('left')
        self.context.unregister_sidebar_page('order')
        widget.deleteLater()

    def setUp(self):
        self.host = QWidget()
        self.host.setAttribute(Qt.WA_DontShowOnScreen)
        self.host.setStyleSheet(theme.qss())
        rooms = [{'room_id': str(i), 'uname': f'示例主播{i}', 'live': i % 2 == 0}
                 for i in range(8)]
        self.sidebar = self.host.sidebar = Sidebar(rooms, auto_compact=False)
        QHBoxLayout(self.host).addWidget(self.sidebar)
        self.host.resize(900, 760)
        self.manager = PluginManager(window=self.host, plugins_dir='unused', enabled=[])
        self.context = PluginContext(self.manager, 'workspace-test')
        self.host.show()
        settle()

    def tearDown(self):
        self.manager.unload()
        self.sidebar.workspace_controls.popup.hide()
        self.host.close()
        self.host.deleteLater()
        # processEvents alone leaves earlier sidebars alive in this offline loop.
        APP.sendPostedEvents(None, QEvent.DeferredDelete)
        settle()

    def add(self, key, text, priority=0, *, dock_motion=None):
        action = QAction(text, self.host)
        action.setCheckable(True)
        action.setIcon(self.host.style().standardIcon(QStyle.SP_DialogSaveButton))
        widget = QToolButton(self.host)
        if dock_motion is not None:
            widget.setProperty('dockMotion', dock_motion)
        widget.setDefaultAction(action)
        self.assertTrue(self.context.register_workspace_control(key, widget, priority=priority))
        settle()
        return widget, action

    def move_pointer(self, source, position):
        APP.sendEvent(source, QMouseEvent(QEvent.MouseMove, source.mapFromGlobal(position),
            position, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))

    def drag_icon(self, source, target, *, cancel=False):
        QTest.mousePress(source, Qt.LeftButton, pos=source.rect().center())
        position = target.mapToGlobal(QPoint(target.width()//2, target.height()-2))
        self.move_pointer(source, position)
        self.assertIsNotNone(self.sidebar.navigation.icon_drag.ghost)
        if cancel:
            QTest.keyClick(source, Qt.Key_Escape)
        QTest.mouseRelease(source, Qt.LeftButton, pos=source.mapFromGlobal(position))
        settle()

    def test_drag_plugin_icons_reorders_pins_without_triggering_actions(self):
        first, first_action = self.add('first', '第一项')
        second, second_action = self.add('second', '第二项')
        panel = self.sidebar.workspace_controls
        changes = []
        clicks = []
        panel.pinsChanged.connect(lambda: changes.append(panel.pin_state()))
        first.clicked.connect(lambda: clicks.append('first'))
        second.clicked.connect(lambda: clicks.append('second'))
        nav = self.sidebar.navigation
        nav.activate(first)
        self.drag_icon(first, second)
        self.assertEqual(panel.pinned(), [('workspace-test', 'second'), ('workspace-test', 'first')])
        self.assertLess(second.y(), first.y())
        self.assertEqual(len(changes), 1)
        self.assertEqual(clicks, [])
        self.assertFalse(first_action.isChecked())
        self.assertFalse(second_action.isChecked())
        self.assertIs(nav.active_button, first)
        self.assertIsNone(QWidget.mouseGrabber())
        self.assertIsNone(nav.icon_drag.ghost)
        QTest.mouseClick(first, Qt.LeftButton)
        self.assertEqual(clicks, ['first'])
        self.assertTrue(first_action.isChecked())

    def test_drag_tools_keeps_fixed_icons_spacing_and_survives_orientation(self):
        nav = self.sidebar.navigation
        source, target = self.sidebar.layout_button, self.sidebar.picture_in_picture_button
        changes = []
        clicks = []
        nav.orderChanged.connect(lambda: changes.append(nav.order_state()))
        source.clicked.connect(lambda: clicks.append('layout'))
        fixed_buttons = [nav.monitor_button, self.sidebar.notification_button,
                         self.sidebar.appearance_button, self.sidebar.settings_button]
        fixed = [button.y() for button in fixed_buttons]
        self.drag_icon(source, target)
        expected = [button for button in nav.movable_tools()]
        self.assertIs(expected[-1], source)
        self.assertEqual(clicks, [])
        self.assertEqual(len(changes), 1)
        self.assertEqual([button.y() for button in fixed_buttons], fixed)
        physical_tools = [nav.bottom.itemAt(i).widget() for i in range(nav.bottom.indexOf(nav.fixed_divider))]
        for group in (physical_tools, fixed_buttons):
            positions = [button.mapTo(nav.rail, QPoint()).y() for button in group]
            self.assertEqual([b-a for a,b in zip(positions, positions[1:])], [40]*(len(group)-1))
        saved = nav.order_state()
        for collapsed in (True, False):
            self.sidebar.set_collapsed(collapsed, animate=False)
            settle()
            self.assertEqual(nav.movable_tools(), expected)
        self.sidebar.set_side('top')
        settle()
        self.sidebar.set_side('left')
        settle()
        self.assertEqual(nav.movable_tools(), expected)
        self.assertEqual(nav.order_state(), saved)
        fixed_after_orientation = [button.y() for button in fixed_buttons]
        nav.restore_order(['notification', 'layout', 'pip'])
        self.assertNotIn('notification', nav.order_state())
        self.assertEqual([button.y() for button in fixed_buttons], fixed_after_orientation)
        self.assertTrue(nav.fixed_divider.isVisible())
        self.assertGreater(nav.fixed_divider.y(), nav.movable_tools()[-1].mapTo(nav.rail, QPoint()).y()+34)
        self.assertLess(nav.fixed_divider.geometry().bottom(), fixed_buttons[0].mapTo(nav.rail, QPoint()).y())
        nav.restore_order(saved)
        self.assertEqual(nav.movable_tools(), expected)

    def test_fixed_icons_cannot_drag_and_cross_group_drops_cancel(self):
        first, _ = self.add('first', '第一项')
        second, _ = self.add('second', '第二项')
        nav = self.sidebar.navigation
        panel = self.sidebar.workspace_controls
        for button in (nav.follow_button, panel.launcher, nav.monitor_button,
                       self.sidebar.notification_button, self.sidebar.appearance_button,
                       self.sidebar.settings_button):
            QTest.mousePress(button, Qt.LeftButton, pos=button.rect().center())
            self.assertIsNone(nav.icon_drag.source)
            QTest.mouseRelease(button, Qt.LeftButton, pos=QPoint(-20, -20))
        before = panel.pin_state()
        tools = nav.movable_tools()
        self.drag_icon(first, self.sidebar.notification_button)
        self.assertEqual(panel.pin_state(), before)
        self.assertEqual(nav.movable_tools(), tools)
        self.drag_icon(self.sidebar.layout_button, second)
        self.assertEqual(panel.pin_state(), before)
        self.assertEqual(nav.movable_tools(), tools)
        self.assertTrue(nav.divider.isVisible())
        divider = nav.tools_divider
        self.assertTrue(divider.isVisible())
        self.assertGreater(divider.y(), second.mapTo(nav.rail, QPoint()).y()+second.height())
        self.assertLess(divider.geometry().bottom(), tools[0].mapTo(nav.rail, QPoint()).y())

    def test_drag_escape_outside_and_plugin_unload_release_input_without_saving(self):
        first, _ = self.add('first', '第一项')
        second, _ = self.add('second', '第二项')
        nav = self.sidebar.navigation
        panel = self.sidebar.workspace_controls
        changes = []
        panel.pinsChanged.connect(lambda: changes.append(True))
        self.drag_icon(first, second, cancel=True)
        self.assertEqual(panel.pinned()[0], ('workspace-test', 'first'))
        QTest.mousePress(first, Qt.LeftButton, pos=first.rect().center())
        outside = self.host.mapToGlobal(QPoint(self.host.width()-10, 20))
        self.move_pointer(first, outside)
        self.assertIsNotNone(nav.icon_drag.ghost)
        self.assertFalse(nav.icon_drag.marker.isVisible())
        QTest.mouseRelease(first, Qt.LeftButton, pos=first.mapFromGlobal(outside))
        self.assertIsNone(nav.icon_drag.source)
        QTest.mousePress(first, Qt.LeftButton, pos=first.rect().center())
        self.move_pointer(first, second.mapToGlobal(second.rect().center()))
        self.context.unregister_workspace_control('first')
        settle()
        self.assertIsNone(nav.icon_drag.source)
        self.assertIsNone(QWidget.mouseGrabber())
        self.assertFalse(changes)

    def test_pin_reorder_preserves_unavailable_plugins_and_restore_order_validation(self):
        first, _ = self.add('first', '第一项')
        second, _ = self.add('second', '第二项')
        panel = self.sidebar.workspace_controls
        panel.restore_pins([['workspace-test', 'first'], ['missing', 'entry'], ['workspace-test', 'second']])
        self.drag_icon(first, second)
        self.assertEqual(panel.pin_state(), [['workspace-test', 'second'], ['workspace-test', 'first'], ['missing', 'entry']])
        saved = panel.pin_state()
        panel.restore_pins([])
        panel.restore_pins(saved)
        self.assertLess(second.y(), first.y())
        nav = self.sidebar.navigation
        nav.restore_order(['notification', None, 'settings', 'notification', 'follow', 'pip'])
        self.assertEqual(nav.order_state(), ['pip'])
        self.assertIs(nav.movable_tools()[0], self.sidebar.picture_in_picture_button)
        nav.restore_order(None)
        self.assertEqual(nav.order_state(), [])

    def assert_global_buttons(self):
        for widget in (self.sidebar.layout_button, self.sidebar.clear_wall_button, self.sidebar.picture_in_picture_button,
                       self.sidebar.settings_button, self.sidebar.notification_button,
                       self.sidebar.appearance_button, self.sidebar.workspace_controls.launcher):
            self.assertTrue(widget.isVisible(), widget.accessibleName())
            self.assertTrue(self.sidebar.rect().contains(widget.mapTo(self.sidebar, QPoint(0, 0))))

    def open_page(self):
        self.host._content = QWidget(self.host)
        self.host.layout().addWidget(self.host._content, 1)
        wall = QWidget(self.host._content)
        QVBoxLayout(self.host._content).addWidget(wall)
        button, action = self.add('page', '录制切片示例')
        class Page(QWidget):
            allow_close = True

            def closeEvent(self, event):
                if not self.allow_close:
                    event.ignore()
                    return
                action.setChecked(False)
                super().closeEvent(event)
        page = Page()
        button.click()
        self.assertTrue(self.context.show_workspace(page))
        settle()
        return page, button, action, wall

    def test_follow_icon_toggles_the_entire_column_and_preserves_width(self):
        sidebar, nav = self.sidebar, self.sidebar.navigation
        content = QWidget(self.host)
        self.host.layout().addWidget(content, 1)
        sidebar.search.setText('示例主播1')
        for collapsed in (False, True):
            with self.subTest(collapsed=collapsed):
                sidebar.set_collapsed(collapsed, animate=False)
                settle()
                changed = QSignalSpy(sidebar.collapsedChanged)
                width = theme.SIDEBAR_RAIL_WIDTH if collapsed else theme.SIDEBAR_WIDTH
                original = content.width()
                QTest.mouseClick(nav.follow_button, Qt.LeftButton)
                settle()
                self.assertTrue(sidebar._column.isHidden())
                self.assertFalse(sidebar.scroll.isVisible())
                self.assertEqual(sidebar.width(), RAIL_WIDTH)
                self.assertEqual(content.width(), original + width)
                self.assertEqual(sidebar.collapsed, collapsed)
                self.assertIsNone(nav.active_button)
                self.assertFalse(active(nav.follow_button))
                self.assert_global_buttons()

                controls = sidebar.workspace_controls
                controls.launcher.click()
                self.assertTrue(controls.popup.isVisible())
                QTest.keyClick(controls.search, Qt.Key_Escape)
                settle()
                self.assertFalse(controls.popup.isVisible())
                self.assertIsNone(nav.active_button)
                self.assertTrue(sidebar._column.isHidden())
                QTest.mouseClick(nav.follow_button, Qt.LeftButton)
                settle()
                self.assertIs(nav.active_button, nav.follow_button)
                self.assertTrue(sidebar.scroll.isVisible())
                self.assertEqual(sidebar.width(), RAIL_WIDTH + width)
                self.assertEqual(content.width(), original)
                self.assertEqual(sidebar.collapsed, collapsed)
                self.assertEqual(changed.count(), 0)
                self.assertFalse(sidebar.search.hasFocus())
                self.assertEqual(sidebar.search.text(), '示例主播1')

    def test_follow_icon_returns_from_plugin_page_and_follow_browsing_keeps_selection(self):
        page, button, action, wall = self.open_page()
        nav = self.sidebar.navigation
        self.assertTrue(page.isVisible())
        self.assertTrue(wall.isHidden())
        QTest.mouseClick(self.sidebar.search, Qt.LeftButton)
        self.assertIs(nav.active_button, button)
        self.assertTrue(active(button))
        self.assertFalse(active(nav.follow_button))
        QTest.mouseClick(nav.follow_button, Qt.LeftButton)
        settle()
        self.assertFalse(self.sidebar.search.hasFocus())
        self.assertTrue(page.isHidden())
        self.assertTrue(wall.isVisible())
        self.assertFalse(action.isChecked())
        self.assertIsNone(self.manager._workspace_pages.active)
        self.assertTrue(self.sidebar._column.isVisible())
        self.assertIs(nav.active_button, nav.follow_button)
        self.assertEqual(sum(active(entry) for entry in nav.buttons()), 1)

    def test_follow_icon_keeps_page_and_selection_if_close_is_refused(self):
        page, button, action, wall = self.open_page()
        page.allow_close = False
        self.sidebar.navigation.follow_button.click()
        settle()
        self.assertTrue(page.isVisible())
        self.assertTrue(wall.isHidden())
        self.assertTrue(action.isChecked())
        self.assertTrue(self.sidebar._column.isVisible())
        self.assertIs(self.sidebar.navigation.active_button, button)
        self.assertFalse(active(self.sidebar.navigation.follow_button))
        page.allow_close = True

    def test_current_rail_icon_closes_page_without_retriggering_action(self):
        page, button, action, wall = self.open_page()
        calls = []
        action.triggered.connect(calls.append)
        QTest.mouseClick(button, Qt.LeftButton)
        settle()
        self.assertTrue(page.isHidden())
        self.assertTrue(wall.isVisible())
        self.assertFalse(action.isChecked())
        self.assertEqual(calls, [])
        self.assertIs(self.sidebar.navigation.active_button, self.sidebar.navigation.follow_button)

    def test_current_rail_icon_and_function_center_respect_close_refusal(self):
        page, button, action, wall = self.open_page()
        page.allow_close = False
        calls = []
        action.triggered.connect(calls.append)
        QTest.keyClick(button, Qt.Key_Space)
        settle()
        self.assertTrue(page.isVisible())
        self.assertTrue(active(button))
        self.assertTrue(action.isChecked())
        panel = self.sidebar.workspace_controls
        panel._rows[('workspace-test', 'page')][1].click()
        settle()
        self.assertTrue(page.isVisible())
        self.assertTrue(wall.isHidden())
        self.assertEqual(calls, [])
        page.allow_close = True
        panel._rows[('workspace-test', 'page')][1].click()
        settle()
        self.assertTrue(page.isHidden())
        self.assertTrue(wall.isVisible())
        self.assertEqual(calls, [])

    def test_page_close_and_replacement_keep_navigation_in_sync(self):
        page, button, action, wall = self.open_page()
        page.close()
        settle()
        nav = self.sidebar.navigation
        self.assertTrue(wall.isVisible())
        self.assertIs(nav.active_button, nav.follow_button)
        button.click()
        self.context.show_workspace(page)
        other = PluginContext(self.manager, 'other-page')
        other_action = QAction('另一个功能页', self.host)
        other_action.setCheckable(True)
        other_button = QToolButton(self.host)
        other_button.setDefaultAction(other_action)
        other.register_workspace_control('page', other_button)
        other_page = QWidget()
        other_button.click()
        self.assertTrue(other.show_workspace(other_page))
        settle()
        self.assertTrue(page.isHidden())
        self.assertFalse(action.isChecked())
        self.assertTrue(other_page.isVisible())
        self.assertIs(nav.active_button, other_button)
        # A plugin may update its QAction after the page has closed.
        other_page.close()
        settle()
        self.assertTrue(other_action.isChecked())
        self.assertIs(nav.active_button, nav.follow_button)
        self.assertFalse(active(other_button))

    def test_checkable_tool_window_keeps_the_embedded_page_open(self):
        page, page_button, page_action, wall = self.open_page()
        page_action.toggled.connect(lambda checked: None if checked else page.close())
        controls = self.sidebar.workspace_controls
        tool_window = QWidget(self.host, Qt.Tool)
        tool_window.setAttribute(Qt.WA_DontShowOnScreen)
        tool_action = QAction('网络代理示例', self.host)
        tool_action.setCheckable(True)
        tool_button = QToolButton(self.host)
        tool_button.setDefaultAction(tool_action)
        tool_action.triggered.connect(lambda: tool_window.setVisible(tool_action.isChecked()))
        tool = PluginContext(self.manager, 'proxy')
        self.assertTrue(tool.register_workspace_control('tool', tool_button))
        original_page = controls.pages.active

        def launch_from_center():
            controls.launcher.click()
            controls._rows[('proxy', 'tool')][1].click()

        for launch in (tool_button.click, launch_from_center):
            for opened in (True, False):
                launch()
                settle()
                self.assertEqual(tool_window.isVisible(), opened)
                self.assertEqual(tool_action.isChecked(), opened)
                self.assertTrue(page_action.isChecked())
                self.assertTrue(page.isVisible())
                self.assertTrue(wall.isHidden())
                self.assertIs(controls.pages.active, original_page)
                self.assertIs(self.sidebar.navigation.active_button, page_button)

    def test_card_area_and_global_actions_are_independent(self):
        self.assertEqual(self.sidebar.width(), theme.SIDEBAR_WIDTH + RAIL_WIDTH)
        self.assert_global_buttons()
        self.assertTrue(self.sidebar.normal_bar.isHidden())
        self.assertTrue(self.sidebar.tool_row.isHidden())
        self.assertTrue(self.sidebar.navigation.header.isVisible())
        self.assertEqual(self.sidebar.scroll.width(), theme.SIDEBAR_WIDTH-24)
        calls = []
        self.sidebar.pictureInPictureRequested.connect(lambda: calls.append('pip'))
        self.sidebar.settingsRequested.connect(lambda: calls.append('settings'))
        self.sidebar.clearWallRequested.connect(lambda: calls.append('clear'))
        self.sidebar.set_wall_rooms(['1'])
        self.sidebar.clear_wall_button.click()
        self.sidebar.picture_in_picture_button.click()
        self.sidebar.settings_button.click()
        self.assertEqual(calls, ['clear', 'pip', 'settings'])

    def test_rail_button_sizes_and_spacing_match_prototype(self):
        self.add('first', '第一项')
        self.add('second', '第二项')
        navigation = self.sidebar.navigation
        rail = navigation.rail
        top = [navigation.follow_button,
               self.sidebar.workspace_controls.launcher]
        plugins = [self.sidebar.workspace_controls.entries[i][1]
                   for i in self.sidebar.workspace_controls.pinned()]
        bottom = [navigation.bottom.itemAt(i).widget()
                  for i in range(navigation.bottom.indexOf(navigation.fixed_divider))]
        fixed = [navigation.monitor_button, self.sidebar.notification_button, self.sidebar.appearance_button,
                  self.sidebar.settings_button]
        for group in (top, plugins, bottom, fixed):
            for button in group:
                self.assertEqual((button.width(), button.height()), (34, 34))
            positions = [button.mapTo(rail, QPoint()).y() for button in group]
            self.assertEqual([b-a for a,b in zip(positions, positions[1:])], [40]*(len(group)-1))
        divider = self.sidebar.navigation.divider
        self.assertTrue(divider.isVisible())
        self.assertEqual((divider.width(), divider.height()), (24, 2))
        self.assertGreater(divider.y(), top[-1].mapTo(rail, QPoint()).y()+34)
        self.assertLess(divider.geometry().bottom(), plugins[0].mapTo(rail, QPoint()).y())
        self.assertEqual(divider.geometry().center().x(), rail.rect().center().x())

    def test_monitor_rows_follow_recording_and_automatic_monitoring(self):
        host = SimpleNamespace(sidebar=self.sidebar, _pending_capture={},
                               recorder=SimpleNamespace(sessions={}), settings={'streamer_defaults': {
                                   '1': {'name': '旧名称', 'auto_record': True, 'recording': 720},
                                   '2': {'auto_record': True, 'recording': 1080},
                                   'off-wall': {'name': '后台主播', 'auto_record': True,
                                                'recording': {'qn': 200, 'label': ' 720p '}},
                                   '3': {'auto_record': False},
                               }})
        host.auto_recording = AutoRecording(host)
        self.sidebar.rooms()[1]['uid'] = 1024
        host.auto_recording.room_details['off-wall'] = {'anchor_uid': '117', 'platform': 'douyin'}
        capture = CaptureControl(host)
        active = SimpleNamespace(room_id='1', name='示例主播1', recording=True, stopping=False,
                                 started_at=11, recording_started_at=1, retry_at=0, refreshing=False, room={}, tile=None)
        reconnecting = SimpleNamespace(room_id='manual', name='手动录制主播', recording=True,
                                       stopping=False, started_at=1, retry_at=1, refreshing=False, room={}, tile=None)
        duplicate = SimpleNamespace(room_id='1', name='同一主播旧会话', recording=True,
                                    stopping=True, started_at=1, retry_at=0, refreshing=False, room={}, tile=None)
        cache = SimpleNamespace(room_id='3', recording=False)
        host.recorder.sessions = dict(active=active, reconnecting=reconnecting, duplicate=duplicate, cache=cache)
        pending = QWidget(self.host)
        pending.room = {'room_id': 'pending', 'uname': '待录制主播'}
        host._pending_capture[pending] = True

        rows = capture.monitor_rows()
        self.assertEqual([(row.name, row.state) for row in rows], [('示例主播1', 'recording'),
                         ('手动录制主播', 'reconnecting'), ('待录制主播', 'preparing'),
                         ('后台主播', 'monitoring'), ('示例主播2', 'monitoring')])
        self.assertEqual((rows[0].account_id, rows[0].platform, rows[0].started_at), ('1024', 'bilibili', 1))
        self.assertEqual((rows[3].account_id, rows[3].platform), ('117', 'douyin'))
        self.assertEqual(rows[4].display_room_id, '2')
        self.assertEqual(rows[0].profile_group, rows[3].profile_group)
        self.assertNotEqual(rows[0].profile_group, rows[4].profile_group)
        self.assertIsNone(rows[1].profile_group)
        host.auto_recording.failed_to_start.add('2')
        self.assertEqual(next(row.state for row in capture.monitor_rows() if row.room_id == '2'), 'failed')
        active.stopping = True
        self.assertEqual(next(row.state for row in capture.monitor_rows() if row.room_id == '1'), 'stopping')
        host.recorder.sessions.clear()
        host._pending_capture.clear()
        self.assertEqual(next(row.state for row in capture.monitor_rows() if row.room_id == '1'), 'monitoring')
        host.settings['recording_enabled'] = False
        self.assertEqual({row.room_id for row in capture.monitor_rows()}, {'1', '2', 'off-wall'})

    def test_sidebar_monitor_popup_shows_updates_and_closes(self):
        navigation = self.sidebar.navigation
        button, menu = navigation.monitor_button, navigation.monitor_menu
        panel = menu.panel
        rows = [MonitorEntry('fixture:1', '一位主播', 'monitoring', 'bilibili', '1024', live=True),
                MonitorEntry('fixture:2', '另一位主播', 'recording', 'douyin', display_room_id='77'),
                MonitorEntry('fixture:3', '未开播主播', 'monitoring', live=False)]
        menu.read_rows = lambda: tuple(rows)
        available = button.screen().availableGeometry()
        self.assertNotIn(button, navigation.movable_tools())

        cached_avatar = QPixmap(28, 28)
        cached_avatar.fill(Qt.blue)
        with patch.object(motion, 'enabled', return_value=False), patch(
                'ddm.streamer_monitor_panel.images.load_room_avatar', return_value=cached_avatar):
            QTest.mouseClick(button, Qt.LeftButton)
            settle()
        self.assertTrue(menu.isVisible())
        self.assertTrue(button.isChecked())
        self.assertTrue(available.contains(menu.geometry()))
        self.assertEqual(menu.settings_button.width(), menu.layout().contentsRect().width())
        picture = menu.grab().toImage()
        self.assertTrue(menu.testAttribute(Qt.WA_TranslucentBackground))
        for corner in (picture.rect().topLeft(), picture.rect().topRight(),
                       picture.rect().bottomLeft(), picture.rect().bottomRight()):
            self.assertEqual(picture.pixelColor(corner).alpha(), 0)
        self.assertEqual(picture.pixelColor(picture.rect().center()).alpha(), 255)
        first_row = panel.rows.itemAt(0).widget()
        self.assertEqual(first_row.name.accessibleName(), '一位主播')
        self.assertEqual(first_row.identifier.text(), 'ID 1024')
        self.assertEqual(first_row.status.text(), '直播中')
        self.assertEqual(first_row.status.accessibleDescription(), '监控中 · 直播中')
        badge = first_row.status.grab().toImage()
        self.assertEqual(badge.pixelColor(badge.width() - 5, badge.height() // 2), QColor('#48549a'))
        offline = panel.rows.itemAt(2).widget().status
        self.assertEqual(offline.text(), '监控中')
        self.assertEqual(offline.accessibleDescription(), '监控中 · 未开播')
        badge = offline.grab().toImage()
        blue = badge.pixelColor(badge.width() - 6, badge.height() // 2)
        self.assertGreater(blue.blue(), max(blue.red(), blue.green()))
        self.assertTrue(first_row.elapsed.isHidden())
        self.assertFalse(first_row.avatar.pixmap().isNull())
        self.assertEqual(first_row.platform_badge.parentWidget(), first_row.avatar.parentWidget())
        self.assertEqual(first_row.platform_badge.accessibleName(), '哔哩哔哩')
        self.assertFalse(first_row.platform_badge.pixmap().isNull())
        self.assertEqual(first_row.avatar.recording_state, '')
        second_row = panel.rows.itemAt(1).widget()
        self.assertEqual(second_row.identifier.text(), '房间号 77')
        self.assertEqual(second_row.avatar.recording_state, 'recording')
        self.assertIsNone(second_row.avatar._ripple_timer)

        self.assertTrue(panel._timer.isActive())
        rows[0] = MonitorEntry('fixture:1', '一位主播', 'recording', 'bilibili', '1024', started_at=100)
        with patch.object(motion, 'enabled', return_value=True), patch(
                'ddm.streamer_monitor_panel.time.monotonic', return_value=3761):
            panel._timer.timeout.emit()
            settle()
        first_row = panel.rows.itemAt(0).widget()
        self.assertEqual(first_row.status.text(), '录制中')
        badge = first_row.status.grab().toImage()
        self.assertEqual(badge.pixelColor(badge.width() - 5, badge.height() // 2), QColor(theme.PINK))
        self.assertTrue(first_row.elapsed.isVisible())
        self.assertEqual(first_row.elapsed.text(), '01:01:01')
        self.assertEqual(first_row.avatar.recording_state, 'recording')
        self.assertEqual(first_row.avatar.recording_color, theme.PINK)
        ripple_timer = first_row.avatar._ripple_timer
        self.assertTrue(ripple_timer.isActive())
        with patch.object(first_row.avatar, '_ripple_clock', SimpleNamespace(elapsed=lambda: 100)):
            early_ripple = first_row.avatar.grab().toImage()
        with patch.object(first_row.avatar, '_ripple_clock', SimpleNamespace(elapsed=lambda: 800)):
            self.assertNotEqual(first_row.avatar.grab().toImage(), early_ripple)
        with patch('ddm.streamer_monitor_panel.time.monotonic', return_value=3762):
            panel._timer.timeout.emit()
        self.assertIs(panel.rows.itemAt(0).widget(), first_row)
        self.assertEqual(first_row.elapsed.text(), '01:01:02')
        QTest.keyClick(panel.scroll, Qt.Key_Escape)
        settle()
        self.assertFalse(menu.isVisible())
        self.assertFalse(button.isChecked())
        self.assertFalse(panel._timer.isActive())
        self.assertFalse(ripple_timer.isActive())

        rows[:] = [MonitorEntry(f'fixture:{index}', f'监控主播 {index}', 'monitoring') for index in range(18)]
        button.click()
        settle()
        self.assertEqual(panel.rows.count(), 18)
        self.assertGreater(panel.scroll.verticalScrollBar().maximum(), 0)
        anchor = menu.mapFromGlobal(button.mapToGlobal(button.rect().center()))
        QTest.mouseClick(menu, Qt.LeftButton, pos=anchor)
        settle()
        self.assertFalse(menu.isVisible())
        self.assertFalse(button.isChecked())

        rows.clear()
        self.sidebar.set_collapsed(True, animate=False)
        settle()
        self.assertTrue(button.isVisible())
        QTest.keyClick(button, Qt.Key_Space)
        settle()
        self.assertTrue(menu.isVisible())
        self.assertEqual(panel.rows.itemAt(0).widget().text(), '暂无监控或录制中的主播')
        self.assertEqual(menu.settings_button.width(), menu.layout().contentsRect().width())
        settings = QSignalSpy(menu.settingsRequested)
        QTest.mouseClick(menu.settings_button, Qt.LeftButton)
        self.assertEqual(settings.count(), 1)
        self.assertFalse(menu.isVisible())
        button.click()
        self.sidebar.set_side('top')
        settle()
        self.assertFalse(menu.isVisible())
        self.assertTrue(button.isVisible())
        self.assertFalse(button.isChecked())

    def test_dock_selection_tracks_follow_interaction_without_closing_plugin(self):
        nav = self.sidebar.navigation
        first, action = self.add('first', '第一个')
        first.click()
        self.assertIs(nav.active_button, first)
        self.assertTrue(active(first))
        self.assertFalse(active(nav.follow_button))
        QTest.mouseClick(self.sidebar.search, Qt.LeftButton)
        self.assertIs(nav.active_button, nav.follow_button)
        self.assertTrue(active(nav.follow_button))
        self.assertFalse(active(first))
        self.assertTrue(action.isChecked(), 'Visual navigation must not stop a running plugin')
        nav.activate(first)
        self.sidebar.workspace_controls.launcher.click()
        self.assertIs(nav.active_button, self.sidebar.workspace_controls.launcher)
        self.sidebar.workspace_controls.popup.hide()
        self.assertIs(nav.active_button, first)
        self.context.unregister_workspace_control('first')
        self.assertIs(nav.active_button, nav.follow_button)

    def test_registering_an_already_active_plugin_has_only_one_selected_icon(self):
        action = QAction('已开启功能', self.host)
        action.setCheckable(True)
        action.setChecked(True)
        button = QToolButton(self.host)
        button.setDefaultAction(action)
        self.context.register_workspace_control('already-active', button)
        settle()
        nav = self.sidebar.navigation
        self.assertIs(nav.active_button, button)
        self.assertEqual(sum(active(entry) for entry in nav.buttons()), 1)
        self.assertFalse(active(nav.follow_button))
        QTest.mouseClick(self.sidebar.search, Qt.LeftButton)
        self.assertTrue(action.isChecked())
        self.assertEqual(sum(active(entry) for entry in nav.buttons()), 1)
        self.assertFalse(active(button))
        self.assertEqual(corners._filter.values(button)['background'], 'transparent')
        button.click()
        self.assertFalse(action.isChecked(), 'Second plugin click must retain its original wall-return toggle')
        self.assertTrue(active(nav.follow_button))

    def test_sidebar_popup_toggles_do_not_replay_the_dismissing_press(self):
        from ddm.wall_quick_settings import WallQuickSettings

        self.host.wall = SimpleNamespace(picture_in_picture_tiles=None, visible_tiles=list,
                                         pane_danmaku=SimpleNamespace(floating=[]))
        wall = WallQuickSettings(self.host)
        sidebar = self.sidebar
        sidebar.wallSettingsRequested.connect(wall.open)
        nav = sidebar.navigation
        center = sidebar.workspace_controls
        hidden = []

        class PopupTrace(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Hide:
                    hidden.append(watched.testAttribute(Qt.WA_NoMouseReplay))
                return False

        trace = PopupTrace(self.host)
        for button, popup in ((sidebar.notification_button, lambda: sidebar.notification_button.center),
                              (sidebar.wall_settings_button, lambda: wall.menu),
                              (sidebar.layout_button, lambda: sidebar._picker),
                              (nav.monitor_button, lambda: nav.monitor_menu),
                              (sidebar.layout_button, lambda: sidebar._picker),
                              (center.launcher, lambda: center.popup)):
            with self.subTest(button=button.accessibleName()):
                for _ in range(2):
                    QTest.mouseClick(button, Qt.LeftButton)
                    settle()
                    panel = popup()
                    self.assertTrue(panel.isVisible())
                    panel.installEventFilter(trace)
                    hidden.clear()
                    point = panel.mapFromGlobal(button.mapToGlobal(button.rect().center()))
                    QTest.mouseClick(panel, Qt.LeftButton, pos=point)
                    settle()
                    self.assertFalse(popup().isVisible())
                    self.assertFalse(button.isChecked())
                    self.assertEqual(hidden, [True])

    def test_function_center_toggle_does_not_replay_its_outside_press(self):
        panel = self.sidebar.workspace_controls
        nav = self.sidebar.navigation
        plugin, _action = self.add('first', '第一个')
        plugin.click()
        events = []
        class PopupTrace(QObject):
            def eventFilter(self, watched, event):
                if event.type() in (QEvent.Show, QEvent.Hide):
                    events.append((event.type(), watched.testAttribute(Qt.WA_NoMouseReplay)))
                return False
        trace = PopupTrace(panel.popup)
        panel.popup.installEventFilter(trace)
        for _ in range(4):
            panel.launcher.click()
            settle()
            self.assertTrue(panel.popup.isVisible())
            self.assertIs(nav.active_button, panel.launcher)
            point = panel.popup.mapFromGlobal(panel.launcher.mapToGlobal(panel.launcher.rect().center()))
            QTest.mouseClick(panel.popup, Qt.LeftButton, pos=point)
            settle()
            self.assertEqual(events[-2:], [(QEvent.Show, False), (QEvent.Hide, True)])
            self.assertFalse(panel.popup.isVisible())
            self.assertFalse(panel.launcher.isChecked())
            self.assertIs(nav.active_button, plugin)
            self.assertEqual(sum(active(entry) for entry in nav.buttons()), 1)
        panel.launcher.click()
        QTest.keyClick(panel.search, Qt.Key_Escape)
        settle()
        self.assertFalse(panel.popup.isVisible())
        self.assertIs(nav.active_button, plugin)

    def test_popup_focus_restoration_does_not_select_follow(self):
        panel = self.sidebar.workspace_controls
        nav = self.sidebar.navigation
        plugin, _action = self.add('first', '第一个')
        plugin.click()
        APP.setActiveWindow(self.host)
        plugin.setFocus(Qt.OtherFocusReason)
        self.sidebar.search.setFocus(Qt.OtherFocusReason)
        settle()
        self.assertTrue(self.sidebar.search.hasFocus())
        self.assertIs(nav.active_button, plugin)
        panel.launcher.click()
        APP.sendEvent(self.sidebar.search, QFocusEvent(QEvent.FocusIn, Qt.PopupFocusReason))
        self.assertIs(nav.active_button, panel.launcher)
        panel.popup.hide()
        self.assertIs(nav.active_button, plugin)
        APP.sendEvent(self.sidebar.search, QFocusEvent(QEvent.FocusIn, Qt.TabFocusReason))
        self.assertIs(nav.active_button, nav.follow_button)

    def test_semantic_hover_plays_once_and_interrupts_without_moving_buttons(self):
        nav = self.sidebar.navigation
        for button in (nav.follow_button, self.sidebar.workspace_controls.launcher,
                       self.sidebar.picture_in_picture_button, self.sidebar.notification_button,
                       self.sidebar.appearance_button, self.sidebar.settings_button):
            geometry = button.geometry()
            feedback = button._dock_feedback
            with patch.object(motion, 'enabled', return_value=True):
                feedback.keyboard = False
                feedback.hover(entering=True)
                feedback.hover_animation.setCurrentTime(84)
                self.assertNotEqual(feedback.pose, REST)
                self.assertFalse(button.grab().isNull())
                current = feedback.pose
                feedback.hover()
                self.assertEqual(feedback.pose, current)
                feedback.hover_animation.setCurrentTime(160)
                self.assertEqual(feedback.pose, REST)
                feedback.hover(entering=True)
                feedback.hover_animation.setCurrentTime(280)
                self.assertEqual(feedback.pose, REST)
                feedback.hover(entering=True)
                feedback.hover_animation.setCurrentTime(84)
                APP.sendEvent(button, QFocusEvent(QEvent.FocusIn, Qt.TabFocusReason))
                self.assertEqual(feedback.pose, REST)
                self.assertEqual(feedback.scale, 1)
                APP.sendEvent(button, QFocusEvent(QEvent.FocusOut))
            with patch.object(motion, 'enabled', return_value=False):
                feedback.hover(entering=True)
                self.assertEqual(feedback.pose, REST)
            self.assertEqual(button.geometry(), geometry)

    def test_pointer_focus_has_no_border_and_keyboard_still_activates(self):
        first, action = self.add('first', '第一个')
        QTest.mouseClick(first, Qt.LeftButton)
        self.assertTrue(action.isChecked())
        self.assertFalse(first.property('keyboardFocus'))
        self.assertEqual(corners._filter.values(first)['border'], 'none')
        APP.sendEvent(first, QFocusEvent(QEvent.FocusIn, Qt.TabFocusReason))
        self.assertTrue(first.property('keyboardFocus'))
        with patch.object(first, 'hasFocus', return_value=True):
            self.assertIn(theme.ACCENT, corners._filter.values(first)['border'])
        QTest.keyClick(first, Qt.Key_Space)
        self.assertFalse(action.isChecked())
        QTest.mouseClick(first, Qt.LeftButton)
        self.assertFalse(first.property('keyboardFocus'))
        self.assertEqual(corners._filter.values(first)['border'], 'none')

    def test_dock_parts_follow_their_paths_and_return_to_rest(self):
        buttons = (self.sidebar.navigation.monitor_button, self.sidebar.replay_button,
                   self.sidebar.wall_settings_button, self.sidebar.clear_wall_button)
        mouse = QPointingDevice.primaryPointingDevice()
        touch = QPointingDevice('Touch', 1, QInputDevice.DeviceType.TouchScreen,
                                QPointingDevice.PointerType.Finger, QInputDevice.Capability.Position, 1, 0)

        def frame(button):
            image = QImage(72, 72, QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            painter = QPainter(image)
            painter.translate(36, 36)
            painter.scale(4, 4)  # Three image pixels per SVG unit.
            with patch('ddm.sidebar_navigation.icon_color', return_value=QColor(Qt.white)):
                button._paint_icon(painter)
            painter.end()
            return image

        def ink(image, x, y):
            return image.pixelColor(round(3 * x), round(3 * y)).alpha() > 100

        with patch.object(motion, 'enabled', return_value=True):
            for button in buttons:
                with self.subTest(icon=button.kind):
                    feedback = button._dock_feedback
                    feedback.hover(animate=False)
                    feedback.transition(1, animate=False)
                    geometry = button.geometry()
                    before = frame(button)
                    pos = QPointF(button.rect().center())
                    global_pos = QPointF(button.mapToGlobal(pos.toPoint()))
                    APP.sendEvent(button, QEnterEvent(pos, pos, global_pos, touch))
                    self.assertEqual(feedback.hover_animation.state(), QAbstractAnimation.Stopped)
                    APP.sendEvent(button, QEnterEvent(pos, pos, global_pos, mouse))
                    self.assertEqual(feedback.hover_animation.state(), QAbstractAnimation.Running)
                    duration = feedback.hover_animation.duration()
                    self.assertEqual(duration, 340)
                    feedback.hover_animation.setCurrentTime(duration // 4)
                    early = frame(button)
                    progress = feedback.part_progress
                    APP.sendEvent(button, QEvent(QEvent.Leave))
                    APP.sendEvent(button, QEnterEvent(pos, pos, global_pos, mouse))
                    self.assertEqual(feedback.part_progress, progress)
                    feedback.hover_animation.setCurrentTime(duration // 2)
                    middle = frame(button)
                    self.assertNotEqual(before, middle)
                    self.assertEqual(feedback.pose, REST)
                    self.assertEqual(feedback.scale, 1)
                    self.assertEqual(button.geometry(), geometry)
                    if button.kind == 'monitor':
                        self.assertTrue(ink(early, 7, 12))
                        self.assertFalse(ink(early, 18, 12))
                        self.assertTrue(ink(before, 18, 12))
                    elif button.kind == 'replay':
                        play = QRect(30, 33, 17, 6)
                        self.assertTrue(ink(before, 10.33, 12))
                        self.assertEqual(before.copy(play), early.copy(play))
                        self.assertNotEqual(before, early)
                    elif button.kind == 'wall_settings':
                        self.assertTrue(ink(before, 9, 8) and ink(before, 15, 17))
                        self.assertTrue(ink(middle, 16, 8) and ink(middle, 8, 17))
                    else:
                        self.assertFalse(ink(before, 5, 1.4))
                        self.assertTrue(ink(middle, 5, 1.4) and ink(middle, 21, 6))
                        self.assertEqual(before.copy(0, 27, 72, 45), middle.copy(0, 27, 72, 45))
                    feedback.hover_animation.setCurrentTime(duration)
                    self.assertEqual(frame(button), before)
                    APP.sendEvent(button, QEnterEvent(pos, pos, global_pos, mouse))
                    feedback.hover_animation.setCurrentTime(duration // 2)
                    APP.sendEvent(button, QFocusEvent(QEvent.FocusIn, Qt.TabFocusReason))
                    self.assertEqual(frame(button), before)
                    APP.sendEvent(button, QFocusEvent(QEvent.FocusOut))
                    with patch.object(motion, 'enabled', return_value=False):
                        APP.sendEvent(button, QEnterEvent(pos, pos, global_pos, mouse))
                        self.assertEqual(feedback.hover_animation.state(), QAbstractAnimation.Stopped)
                        self.assertEqual(frame(button), before)

    def test_dock_feedback_preserves_geometry_and_respects_motion_and_keyboard(self):
        button = self.sidebar.navigation.follow_button
        feedback = button._dock_feedback
        geometry = button.geometry()
        with patch.object(motion, 'enabled', return_value=True):
            feedback.transition(1.1)
            feedback.animation.setCurrentTime(80)
            current = feedback.scale
            self.assertGreater(current, 1)
            self.assertLessEqual(current, 1.1)
            feedback.transition(1)
            self.assertEqual(feedback.animation.startValue(), current)
            feedback.animation.setCurrentTime(160)
            self.assertEqual(feedback.scale, 1)
            APP.sendEvent(button, QFocusEvent(QEvent.FocusIn, Qt.TabFocusReason))
            feedback.transition(1.1)
            self.assertEqual(feedback.scale, 1)
            APP.sendEvent(button, QFocusEvent(QEvent.FocusOut))
        with patch.object(motion, 'enabled', return_value=False):
            feedback.transition(1.1)
            self.assertEqual(feedback.scale, 1)
        self.assertEqual(button.geometry(), geometry)

    def test_late_focus_out_during_dock_button_destruction(self):
        from shiboken6 import delete
        button = QToolButton()
        feedback = DockFeedback(button)
        delete(button)
        self.assertFalse(feedback.eventFilter(button, QFocusEvent(QEvent.FocusOut)))

    def test_rail_speed_lines_move_right_behind_stationary_icon(self):
        button, action = self.add('slide', 'F1 Play', dock_motion='slide-in-left')
        glyph = QPixmap(button.iconSize())
        glyph.fill(Qt.transparent)
        painter = QPainter(glyph)
        painter.fillRect(7, 7, 4, 4, Qt.white)
        painter.end()
        action.setIcon(QIcon(glyph))
        geometry = button.geometry()
        feedback = button._dock_feedback
        pos = QPointF(button.rect().center())
        global_pos = QPointF(button.mapToGlobal(pos.toPoint()))

        def enter(device):
            APP.sendEvent(button, QEnterEvent(pos, pos, global_pos, device))

        def red_pixels():
            frame = button.grab().toImage()
            scale = frame.devicePixelRatio()
            return [(x / scale, y / scale) for y in range(frame.height()) for x in range(frame.width())
                    if (color := frame.pixelColor(x, y)).red() > color.green() + 40
                    and color.red() > color.blue() + 30]

        mouse = QPointingDevice.primaryPointingDevice()
        touchscreen = QPointingDevice('Touch', 1, QInputDevice.DeviceType.TouchScreen,
                                      QPointingDevice.PointerType.Finger, QInputDevice.Capability.Position, 1, 0)
        with patch.object(motion, 'enabled', return_value=True):
            duration = feedback.hover_animation.duration()
            self.assertEqual(duration, 260)
            enter(touchscreen)
            self.assertEqual(feedback.streak_progress, 1)
            enter(mouse)
            self.assertEqual(feedback.streak_progress, 0)
            self.assertEqual(red_pixels(), [])
            feedback.hover_animation.setCurrentTime(65)
            first = red_pixels()
            self.assertTrue(first)
            transform = QTransform()
            feedback.transform(transform)
            self.assertTrue(transform.isIdentity())
            feedback.hover_animation.setCurrentTime(duration // 2)
            middle = red_pixels()
            center = button.height() / 2
            for offset in (-10, -6, 0, 6, 10):
                self.assertTrue(any(abs(y - center - offset) <= 1 for _, y in middle))
            feedback.hover_animation.setCurrentTime(155)
            later = red_pixels()
            self.assertTrue(later)
            self.assertGreater(sum(x for x, _ in later) / len(later), sum(x for x, _ in first) / len(first))
            self.assertTrue(all(3 <= x < button.width() - 3 for x, _ in first + later + middle))
            current = feedback.streak_progress
            APP.sendEvent(button, QEvent(QEvent.Leave))
            self.assertAlmostEqual(feedback.streak_progress, current)
            enter(mouse)
            self.assertAlmostEqual(feedback.streak_progress, current)
            feedback.hover_animation.setCurrentTime(duration)
            self.assertEqual(red_pixels(), [])
            enter(mouse)
            feedback.hover_animation.setCurrentTime(65)
            APP.sendEvent(button, QFocusEvent(QEvent.FocusIn, Qt.TabFocusReason))
            self.assertEqual(red_pixels(), [])
            APP.sendEvent(button, QFocusEvent(QEvent.FocusOut))
            QTest.keyClick(button, Qt.Key_Space)
            self.assertTrue(action.isChecked())
            APP.sendEvent(button, QFocusEvent(QEvent.FocusOut))
        with patch.object(motion, 'enabled', return_value=False):
            enter(mouse)
            self.assertEqual(red_pixels(), [])
            self.assertEqual(feedback.hover_animation.state(), QAbstractAnimation.Stopped)
        self.assertEqual(button.geometry(), geometry)

    def test_dock_selected_surface_and_icon_follow_both_themes(self):
        self.addCleanup(theme.apply, theme.mode())
        plugin, _action = self.add('first', '第一个')
        for mode, background, foreground in (('dark', 'TEXT1', 'BG'),
                                              ('light', 'LIGHT_INDICATOR_PINK', '#ffffff')):
            theme.apply(mode)
            self.host.setStyleSheet(theme.qss())
            settle()
            for button in (self.sidebar.navigation.follow_button, plugin):
                self.sidebar.navigation.activate(button)
                self.assertEqual(corners._filter.values(button)['background'], getattr(theme, background))
                self.assertEqual(icon_color(button), theme.qcolor(getattr(theme, foreground, foreground)))
                image = button.grab().toImage()
                scale = image.devicePixelRatio()
                self.assertEqual(image.pixelColor(round(button.width()/2*scale), round(3*scale)).name(),
                                 theme.qcolor(getattr(theme, background)).name())
            tool = self.sidebar.layout_button
            tool.setProperty('dockHovered', False)
            self.assertEqual(icon_color(tool), theme.qcolor(theme.TEXT2))
            tool.setProperty('dockHovered', True)
            self.assertEqual(icon_color(tool), theme.qcolor(
                theme.LIGHT_INDICATOR_PINK if mode == 'light' else theme.ACCENT))
            tool.setProperty('dockHovered', False)

    def test_dock_hover_recovers_without_qt_enter_and_clears_on_miss(self):
        first, action = self.add('first', '插件入口')
        second, _ = self.add('second', '另一入口')
        clicked = QSignalSpy(first.clicked)
        nav = self.sidebar.navigation
        with patch('PySide6.QtGui.QCursor.pos') as cursor, \
                patch.object(QApplication, 'widgetAt') as hit:
            for button in (first, second, self.sidebar.layout_button):
                button.setAttribute(Qt.WA_UnderMouse, False)
                cursor.return_value = button.mapToGlobal(button.rect().center())
                hit.return_value = button
                self.sidebar._hover_sync_timer.timeout.emit()
                self.assertFalse(button.underMouse())
                self.assertEqual(icon_color(button), theme.qcolor(theme.ACCENT))
                self.assertEqual(corners._filter.values(button)['background'], theme.CONTENT_HOVER)
                image = button.grab().toImage()
                scale = image.devicePixelRatio()
                self.assertEqual(image.pixelColor(round(button.width() / 2 * scale), round(3 * scale)).name(),
                                 theme.qcolor(theme.CONTENT_HOVER).name())
                if button is not first:
                    self.assertEqual(icon_color(first), theme.qcolor(theme.TEXT2))
            layout_button = self.sidebar.layout_button
            layout_button.setAttribute(Qt.WA_UnderMouse, True)
            hit.return_value = None
            self.sidebar._hover_sync_timer.timeout.emit()
            self.assertEqual(icon_color(layout_button), theme.qcolor(theme.TEXT2))
            self.assertNotEqual(corners._filter.values(layout_button)['background'], theme.CONTENT_HOVER)
            layout_button.setAttribute(Qt.WA_UnderMouse, False)
            cursor.return_value = first.mapToGlobal(first.rect().center())
            hit.return_value = first
            self.sidebar._hover_sync_timer.timeout.emit()
            self.assertEqual(clicked.count(), 0)
            self.assertIs(nav.active_button, nav.follow_button)
            QTest.mouseClick(first, Qt.LeftButton)
            self.assertEqual(clicked.count(), 1)
            self.assertTrue(action.isChecked())

    def test_plugin_icons_keep_colors_in_rail_and_function_center(self):
        self.addCleanup(theme.apply, theme.mode())
        panel = self.sidebar.workspace_controls
        colors = (QColor('#ef3456'), QColor('#15aadb'))
        glyph = QPixmap(36, 36)
        with QPainter(glyph) as painter:
            for i, color in enumerate(colors):
                painter.fillRect(i * 18, 0, 18, 36, color)
        icon = QIcon(glyph)
        for use_action in (False, True):
            button = QToolButton(self.host)
            key = str(use_action)
            if use_action:
                action = QAction(icon, key, button)
                action.setCheckable(True)
                button.setDefaultAction(action)
            else:
                button.setText(key)
                button.setIcon(icon)
                button.setCheckable(True)
            self.context.register_workspace_control(key, button)
            launch = panel._rows[('workspace-test', key)][1]
            self.assertEqual(launch.icon().cacheKey(), icon.cacheKey())
            self.assertEqual(button.icon().cacheKey(), icon.cacheKey())
            for mode in ('dark', 'light'):
                theme.apply(mode)
                self.host.setStyleSheet(theme.qss())
                for selected in (True, False):
                    button.setChecked(selected)
                    settle()
                    image = button.grab().toImage()
                    offset = round(4 * image.devicePixelRatio())
                    for sign, color in zip((-1, 1), colors):
                        self.assertEqual(image.pixelColor(image.width() // 2 + sign * offset, image.height() // 2),
                                         color, (mode, selected, use_action))
        action.setIcon(self.host.style().standardIcon(QStyle.SP_MediaPlay))
        self.assertEqual(launch.icon().cacheKey(), action.icon().cacheKey())

    def test_running_badge_survives_plugin_icon_and_selected_surface(self):
        self.addCleanup(theme.apply, theme.mode())
        button, _action = self.add('running', '运行状态')
        for mode in ('dark', 'light'):
            theme.apply(mode)
            self.host.setStyleSheet(theme.qss())
            for selected in (True, False):
                self.sidebar.navigation.activate(button if selected else self.sidebar.navigation.follow_button)
                for running in (True, False):
                    button.setProperty('workspaceRunning', running)
                    button.update()
                    settle()
                    image = button.grab().toImage()
                    scale = image.devicePixelRatio()
                    pixel = image.pixelColor(round((button.width() - 6.5) * scale), round(6.5 * scale))
                    self.assertEqual(pixel == theme.qcolor(theme.SUCCESS), running, (mode, selected))

    def test_24_plugins_do_not_reduce_follow_height(self):
        panel = self.sidebar.workspace_controls
        before = self.sidebar.scroll.height()
        for i in range(24):
            self.add(str(i), f'插件功能 {i:02}', i)
        self.assertEqual(self.sidebar.scroll.height(), before)
        self.assertEqual(len(panel.pinned()), 2)
        self.assertEqual(sum(w.isVisible() for _p, w in panel.entries.values()), 2)
        panel.launcher.click()
        settle()
        self.assertTrue(panel.popup.isVisible())
        self.assertEqual(len(panel._rows), 24)
        self.assertGreater(panel.scroll.verticalScrollBar().maximum(), 0)
        area = panel.popup.screen().availableGeometry()
        self.assertTrue(area.contains(panel.popup.frameGeometry()))
        self.assertLessEqual(panel.popup.width(), 352)
        self.assertEqual(self.sidebar.scroll.height(), before)
        panel.search.setText('功能 23')
        self.assertEqual(sum(not row.isHidden() for row, _b, _p in panel._rows.values()), 1)
        panel.search.setText('不存在')
        self.assertTrue(panel.empty.isVisible())
        QTest.keyClick(panel.search, Qt.Key_Escape)
        settle()
        self.assertFalse(panel.popup.isVisible())
        self.assertFalse(panel.launcher.isChecked())

    def test_function_search_supports_pinyin_and_keeps_action_order(self):
        first, first_action = self.add('subtitle', '字幕工具 42')
        first.setToolTip('实时翻译 · 小明 Example')
        self.add('recording', '录制助手')
        panel = self.sidebar.workspace_controls
        panel.launcher.click()
        settle()
        order = list(panel._rows)
        cases = [('字幕', {'subtitle'}), ('zimu', {'subtitle'}), ('ZM', {'subtitle'}),
                 ('ssfy', {'subtitle'}), ('XM', {'subtitle'}), ('EXAMPLE', {'subtitle'}),
                 ('42', {'subtitle'}), ('zimu 42 example', {'subtitle'}), ('lz', {'recording'}),
                 ('zm missing', set()), ('subtitle', set())]
        for query, expected in cases:
            panel.search.setText(query)
            self.assertEqual({key[1] for key, (row, _launch, _pin) in panel._rows.items()
                              if not row.isHidden()}, expected, query)
            self.assertEqual(list(panel._rows), order)
        panel.search.clear()
        self.assertTrue(all(not row.isHidden() for row, _launch, _pin in panel._rows.values()))
        self.assertFalse(first_action.isChecked(), 'Searching must not activate a function')
        self.assertIs(panel.entries[('workspace-test', 'subtitle')][1], first)

    def test_popup_uses_original_click_and_action_state(self):
        panel = self.sidebar.workspace_controls
        first, action = self.add('first', '第一个', 0)
        _second, other = self.add('second', '第二个', 1)
        clicks = []
        first.clicked.connect(lambda: clicks.append('original'))
        panel._rows[('workspace-test', 'first')][1].click()
        self.assertEqual(clicks, ['original'])
        self.assertTrue(action.isChecked())
        other.setChecked(True)
        self.assertTrue(panel._rows[('workspace-test', 'first')][1].isChecked())
        self.assertTrue(panel._rows[('workspace-test', 'second')][1].isChecked())
        action.setEnabled(False)
        self.assertFalse(panel._rows[('workspace-test', 'first')][1].isEnabled())

    def test_all_pins_and_empty_pins_survive_reload(self):
        panel = self.sidebar.workspace_controls
        for i in range(6):
            self.add(str(i), f'工具{i}', i)
        panel.toggle_pin(('workspace-test', '2'))
        panel.toggle_pin(('workspace-test', '3'))
        panel.toggle_pin(('workspace-test', '4'))
        panel.toggle_pin(('workspace-test', '5'))
        self.assertEqual(len(panel.pinned()), 6)
        saved = panel.pin_state()
        panel.restore_pins(saved)
        self.assertEqual(panel.pin_state(), saved)
        self.assertEqual(len(panel.pinned()), 6)
        self.context.unregister_workspace_control('2')
        self.assertIn(['workspace-test', '2'], panel.pin_state())
        self.add('2', '工具2', 2)
        self.assertEqual(panel.pin_state(), saved)
        self.assertIn(('workspace-test', '2'), panel.pinned())
        panel.restore_pins([])
        self.assertEqual(panel.pinned(), [])
        self.add('new', '新增插件', 9)
        self.assertEqual(panel.pin_state(), [])
        self.assertFalse(panel.isVisible())
        self.assertTrue(panel.launcher.isVisible())

    def test_portrait_pins_fit_in_order_and_overflow_stays_launchable(self):
        panel = self.sidebar.workspace_controls
        items = [self.add(str(index), f'工具{index}', index) for index in range(8)]
        pins = [['workspace-test', str(i)] for i in reversed(range(len(items)))]
        panel.restore_pins(pins)
        self.sidebar.set_side('top')
        for width in (1000, 720, 480, 360, 720):
            self.host.resize(width, 1050)
            settle()
            row = self.sidebar._bar_row
            start = panel.launcher.mapTo(row, panel.launcher.rect().topRight()).x()
            end = self.sidebar.layout_button.mapTo(row, QPoint()).x()
            visible = [b for b, _ in reversed(items) if b.isVisible()]
            if width == 1000:
                self.assertEqual(len(visible), 8)
            elif width == 720:
                self.assertTrue(0 < len(visible) < 8)
            elif width == 360:
                self.assertFalse(visible)
            self.assertEqual(visible, [b for b, _ in reversed(items)][:len(visible)])
            for button in visible:
                self.assertGreater(button.mapTo(row, QPoint()).x(), start)
                start = button.mapTo(row, button.rect().topRight()).x()
                self.assertLess(start, end)
                self.assertTrue(button.visibleRegion().contains(button.rect().center()))
            self.assertEqual(panel.pin_state(), pins)
        QTest.mouseClick(items[-1][0], Qt.LeftButton)
        self.assertTrue(items[-1][1].isChecked())
        panel.launcher.click()
        panel._rows[('workspace-test', '0')][1].click()
        self.assertTrue(items[0][1].isChecked())
        panel.toggle_pin(('workspace-test', '7'))
        settle()
        self.assertFalse(items[-1][0].isVisible())
        self.assertTrue(items[-2][0].isVisible())
        self.context.unregister_workspace_control('6')
        settle()
        self.assertTrue(items[-3][0].isVisible())
        self.sidebar.set_side('left')
        settle()
        self.assertIs(items[-3][0].parentWidget(), panel.row)
        self.assertTrue(items[0][1].isChecked())

    def test_cancel_portrait_page_resets_action_from_toolbar_and_center(self):
        self.host._content = QWidget(self.host)
        self.host.orientation = 'portrait'
        panel = self.sidebar.workspace_controls
        entry, action = self.add('page', '比赛页面')
        tool, standalone = self.add('tool', '独立工具')
        self.sidebar.set_side('top')
        settle()
        page = QWidget()
        action.triggered.connect(lambda checked: checked and self.context.show_workspace(page))
        with patch('ddm.workspace_pages.confirm_landscape', return_value=False) as ask:
            QTest.mouseClick(tool, Qt.LeftButton)
            ask.assert_not_called()
            QTest.mouseClick(entry, Qt.LeftButton)
            ask.assert_called_once_with(self.host, '比赛页面')
            self.assertFalse(action.isChecked())
            panel.launcher.click()
            panel._rows[('workspace-test', 'page')][1].click()
            self.assertEqual(ask.call_count, 2)
            self.assertFalse(action.isChecked())
            self.assertTrue(standalone.isChecked())
            self.assertTrue(page.isHidden())
            self.assertEqual(self.host.orientation, 'portrait')

    def test_many_pins_scroll_without_hiding_global_tools(self):
        panel = self.sidebar.workspace_controls
        follow_height = self.sidebar.scroll.height()
        controls = [self.add(str(i), f'工具{i}', i) for i in range(24)]
        panel.restore_pins([])
        for i in range(24):
            pin = panel._rows[('workspace-test', str(i))][2]
            self.assertTrue(pin.isEnabled())
            pin.click()
        settle()
        self.assertEqual(len(panel.pinned()), 24)
        self.assertEqual(self.sidebar.scroll.height(), follow_height)
        self.assert_global_buttons()
        scroll = self.sidebar.navigation.pin_scroll
        self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
        scroll.verticalScrollBar().setValue(0)
        point = scroll.viewport().rect().center()
        APP.sendEvent(scroll.viewport(), QWheelEvent(point, scroll.viewport().mapToGlobal(point),
            QPoint(), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
        settle()
        self.assertGreater(scroll.verticalScrollBar().value(), 0)
        last, action = controls[-1]
        scroll.ensureWidgetVisible(last, 0, 0)
        settle()
        self.assertGreater(scroll.verticalScrollBar().value(), 0)
        self.assertTrue(scroll.viewport().rect().contains(last.mapTo(scroll.viewport(), last.rect().center())))
        QTest.mouseClick(last, Qt.LeftButton)
        self.assertTrue(action.isChecked())
        saved = panel.pin_state()
        self.sidebar.set_side('top')
        settle()
        self.sidebar.set_side('left')
        settle()
        self.assertEqual(panel.pin_state(), saved)
        self.assertEqual(len(panel.pinned()), 24)
        self.assert_global_buttons()

    def test_collapse_portrait_restore_and_selection_keep_global_access(self):
        panel = self.sidebar.workspace_controls
        self.add('record', '录制中心')
        for _ in range(3):
            for collapsed in (True, False):
                self.sidebar.set_collapsed(collapsed, animate=False)
                settle()
                self.assert_global_buttons()
                self.assertEqual(self.sidebar.width(), RAIL_WIDTH + (
                    theme.SIDEBAR_RAIL_WIDTH if collapsed else theme.SIDEBAR_WIDTH))
            self.sidebar.set_side('top')
            settle()
            self.assertTrue(self.sidebar.navigation.rail.isHidden())
            self.assertIs(panel.launcher.parentWidget(), self.sidebar._bar_row)
            for button in (self.sidebar.layout_button, self.sidebar.picture_in_picture_button):
                self.assertIs(button.parentWidget(), self.sidebar._bar_row)
                self.assertTrue(button.isVisible())
                self.assertEqual(button.size(), self.sidebar.settings_button.size())
                self.assertTrue(self.sidebar.rect().contains(button.mapTo(
                    self.sidebar, button.rect().bottomRight())))
            self.assertTrue(self.sidebar.clear_wall_button.isVisible())
            self.assertIs(self.sidebar.clear_wall_button.parentWidget(), self.sidebar._bar_row)
            for collapsed in (True, False):
                self.sidebar.set_collapsed(collapsed, animate=False)
                settle()
                self.assertTrue(panel.launcher.isVisible())
            self.sidebar.set_side('left')
            settle()
            self.assert_global_buttons()
            self.assertEqual(self.sidebar._layout.indexOf(self.sidebar.navigation.filters),
                             self.sidebar._layout.indexOf(self.sidebar.search)+1)
        self.sidebar.set_select_mode(True)
        settle()
        self.assert_global_buttons()
        self.assertTrue(self.sidebar.batch_bar.isVisible())

    def test_search_live_filter_and_density_preserve_order(self):
        nav = self.sidebar.navigation
        before = [room['room_id'] for room in self.sidebar.rooms()]
        nav.live_button.click()
        self.assertEqual(len(self.sidebar.visible_items()), 4)
        self.sidebar.search.setText('主播2')
        self.assertEqual(len(self.sidebar.visible_items()), 1)
        self.sidebar.search.clear()
        nav.all_button.click()
        self.assertEqual(len(self.sidebar.visible_items()), 8)
        calls = []
        self.sidebar.refreshRequested.connect(lambda: calls.append('refresh'))
        self.assertTrue(self.sidebar.batch_button.isVisible() and self.sidebar.refresh_button.isVisible())
        self.sidebar.refresh_button.click()
        self.assertEqual(calls, ['refresh'])
        self.sidebar.batch_button.click()
        self.assertTrue(self.sidebar.select_mode)
        self.sidebar.batch_button.click()
        self.assertFalse(self.sidebar.select_mode)

        def choose_density(label):
            nav.open_manage_menu()
            actions = {action.text(): action for action in nav.menu.actions()}
            self.assertTrue({'多选管理', '刷新关注状态'}.isdisjoint(actions))
            actions[label].trigger()
            nav.menu.close()

        choose_density('切换为列表')
        self.assertFalse(self.sidebar.card_mode)
        choose_density('切换为封面卡片')
        self.assertTrue(self.sidebar.card_mode)
        self.assertEqual([room['room_id'] for room in self.sidebar.rooms()], before)
        self.assertEqual(self.sidebar.scroll.width(), theme.SIDEBAR_WIDTH-24)
        self.sidebar.set_select_mode(True)
        self.sidebar.set_select_mode(False)
        self.assertTrue(self.sidebar.normal_bar.isHidden())
        self.assertTrue(self.sidebar.tool_row.isHidden())
        self.assert_global_buttons()

    def test_unpinned_button_without_action_retains_click_behavior(self):
        panel = self.sidebar.workspace_controls
        panel.restore_pins([])
        button = QToolButton(self.host)
        button.setText('独立按钮')
        calls = []
        button.clicked.connect(lambda: calls.append('clicked'))
        self.context.register_workspace_control('plain', button)
        panel._rows[('workspace-test', 'plain')][1].click()
        self.assertEqual(calls, ['clicked'])
        self.assertIs(self.sidebar.navigation.active_button, self.sidebar.navigation.follow_button)

    def test_menus_emit_existing_signals_and_store_route(self):
        calls = []
        self.sidebar.addRoomClicked.connect(lambda: calls.append('add'))
        self.sidebar.importFollowsClicked.connect(lambda: calls.append('import'))
        self.sidebar.pluginSettingsRequested.connect(lambda: calls.append('store'))
        nav = self.sidebar.navigation
        nav.open_add_menu()
        self.sidebar.import_button.click()
        self.sidebar.workspace_controls.store_button.click()
        self.assertEqual(calls, ['add', 'import', 'store'])

    def test_unregister_only_removes_owned_entries(self):
        self.add('first', '第一个')
        other = PluginContext(self.manager, 'other')
        widget = QToolButton(self.host)
        widget.setText('其他工具')
        other.register_workspace_control('entry', widget)
        self.context.unregister_workspace_control('first')
        settle()
        self.assertEqual(set(self.sidebar.workspace_controls.entries), {('other', 'entry')})
        self.manager.unload()
        settle()
        self.assertFalse(self.sidebar.workspace_controls.entries)
        with self.assertRaises(RuntimeError):
            self.context.register_workspace_control('late', QToolButton(self.host))


if __name__ == '__main__':
    unittest.main()
