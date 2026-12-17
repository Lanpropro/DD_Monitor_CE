"""Portrait presentation with synthetic rooms only; no accounts, plugins or media."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QAbstractAnimation, QCoreApplication, QEvent, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QBoxLayout, QLabel, QMenu, QWidget
from ddm import motion, theme
from ddm.widgets import Sidebar
from ddm.window_layout import WindowLayout

APP = QApplication.instance() or QApplication([])
QFontDatabase.addApplicationFont('C:/Windows/Fonts/msyh.ttc')


def settle():
    for _ in range(6):
        APP.processEvents()


class PortraitUiTests(unittest.TestCase):
    def setUp(self):
        self.animation = patch.object(motion, 'enabled', return_value=False)
        self.animation.start()
        self.host = QWidget()
        self.host.setStyleSheet(theme.qss())
        self.host._root_layout = QBoxLayout(QBoxLayout.LeftToRight, self.host)
        self.host._root_layout.setContentsMargins(0, 0, 0, 0)
        self.sidebar = self.host.sidebar = Sidebar([
            dict(room_id=str(i), uname=f'示例主播{i}', live=i % 2 == 0) for i in range(12)],
            auto_compact=False)
        self.host._content = QWidget()
        self.layout = WindowLayout(self.host)
        self.layout.build_arrangement('landscape')
        self.host.resize(1200, 850)
        self.host.show()
        settle()

    def tearDown(self):
        self.sidebar.workspace_controls.popup.hide()
        self.host.close()
        self.host.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.animation.stop()

    def portrait(self, width):
        self.layout.build_arrangement('portrait')
        self.sidebar._sync_bar_gaps()
        self.host.resize(width, 1000)
        settle()

    def test_orientation_keeps_follow_scroll_subtree_under_original_parent(self):
        scroll = self.sidebar.scroll
        parent = scroll.parentWidget()
        content = scroll.widget()
        cards = list(self.sidebar._items)
        for _ in range(3):
            self.portrait(480)
            self.assertIs(scroll.parentWidget(), parent)
            self.assertIs(scroll.widget(), content)
            self.assertEqual(self.sidebar._items, cards)
            self.assertGreater(self.sidebar._layout.indexOf(scroll),
                               self.sidebar._layout.indexOf(self.sidebar.presentation_control.orientation.portrait.controls))
            self.assertTrue(scroll.isVisible())
            self.sidebar.set_collapsed(True, animate=False)
            settle()
            self.assertFalse(scroll.isVisible())
            self.sidebar.set_collapsed(False, animate=False)
            self.layout.build_arrangement('landscape')
            self.host.resize(1200, 850)
            settle()
            self.assertIs(scroll.parentWidget(), parent)
            self.assertTrue(scroll.isVisible())
            self.assertFalse(scroll.horizontal_only)

    def test_find_reveals_hidden_follow_and_focuses_search(self):
        sidebar = self.sidebar
        sidebar.search.setText('示例主播2')
        sidebar.set_collapsed(True, animate=False)
        sidebar.navigation.follow_button.click()
        settle()
        self.assertTrue(sidebar._column.isHidden())
        QTest.keyClick(self.host, Qt.Key_F, Qt.ControlModifier)
        settle()
        self.assertTrue(sidebar.collapsed)
        self.assertTrue(sidebar._column.isVisible())
        popup = sidebar.navigation.search_popup
        self.assertTrue(popup.isVisible() and popup.input.hasFocus())
        self.assertEqual(popup.input.selectedText(), '示例主播2')
        popup.dismiss()
        self.assertIs(sidebar.navigation.active_button, sidebar.navigation.follow_button)

    def test_hidden_follow_does_not_hide_the_portrait_toolbar(self):
        sidebar, nav = self.sidebar, self.sidebar.navigation
        nav.follow_button.click()
        settle()
        self.assertTrue(sidebar._column.isHidden())
        self.portrait(480)
        self.assertTrue(sidebar._bar_row.isVisible())
        self.assertTrue(nav.follow_button.isVisible())
        self.assertTrue(sidebar.workspace_controls.launcher.isVisible())
        self.assertTrue(sidebar.scroll.isVisible())
        sidebar.set_collapsed(True, animate=False)
        self.assertTrue(sidebar._head_scroll.isVisible())
        nav.follow_button.click()
        settle()
        self.assertFalse(sidebar.collapsed)
        self.assertFalse(sidebar.search.hasFocus())
        self.layout.build_arrangement('landscape')
        self.host.resize(1200, 850)
        settle()
        self.assertTrue(nav.rail.isVisible())
        self.assertIs(nav.follow_button.parentWidget(), nav.rail)

    def test_compact_header_keeps_essential_access_in_both_collapse_states(self):
        previous = dict(theme._preferences)
        self.addCleanup(theme.configure_appearance, previous)
        for font_size, width in ((13, 360), (13, 420), (13, 450), (13, 480), (13, 519), (13, 520),
                                 (13, 720), (13, 1000), (20, 450), (20, 480), (20, 720),
                                 (20, 1000), (13, 480)):
            theme.configure_appearance({'appearance_font_size': font_size})
            self.host.setStyleSheet(theme.qss())
            self.portrait(width)
            for collapsed in (False, True):
                self.sidebar.set_collapsed(collapsed, animate=False)
                settle()
                self.assertEqual(self.host.width(), width,
                                 (width, self.sidebar.minimumSizeHint(), self.sidebar._bar_row.minimumSizeHint()))
                self.assertLessEqual(self.sidebar.height(), (100 if collapsed else 250) + max(0, font_size - 13) * 2)
                self.assertTrue(self.sidebar.navigation.rail.isHidden())
                monitor = self.sidebar.navigation.monitor_button
                for widget in (self.sidebar.notification_button, self.sidebar.account_row, monitor,
                               self.sidebar.workspace_controls.launcher, self.sidebar.settings_button,
                               self.sidebar.toggle_button, self.sidebar.navigation.follow_button,
                               self.sidebar.appearance_button,
                               self.sidebar.layout_button, self.sidebar.picture_in_picture_button,
                               self.sidebar.clear_wall_button):
                    self.assertTrue(widget.isVisible(), (width, collapsed, widget.accessibleName()))
                    self.assertTrue(self.sidebar.rect().contains(widget.mapTo(
                        self.sidebar, widget.rect().bottomRight())), (width, collapsed, widget.geometry()))
                ordered = [self.sidebar.navigation.follow_button, self.sidebar.workspace_controls.launcher,
                           self.sidebar.layout_button, self.sidebar.wall_settings_button]
                if width >= 420:
                    ordered.append(self.sidebar.replay_button)
                ordered.extend((self.sidebar.picture_in_picture_button, self.sidebar.clear_wall_button))
                if width >= 520:
                    ordered.append(monitor)
                ordered.extend((self.sidebar.notification_button, self.sidebar.appearance_button,
                                self.sidebar.settings_button, self.sidebar.account_row))
                if collapsed:
                    ordered.append(self.sidebar.navigation.collapsed_add_button)
                for previous_button, next_button in zip(ordered, ordered[1:]):
                    right = previous_button.mapTo(self.sidebar, previous_button.rect().bottomRight()).x()
                    left = next_button.mapTo(self.sidebar, next_button.rect().topLeft()).x()
                    self.assertLess(right, left, (width, previous_button.accessibleName(), next_button.accessibleName()))
                self.assertEqual(self.sidebar._head_scroll.isVisible(), collapsed)
                self.assertEqual(self.sidebar.scroll.isVisible(), not collapsed)
                self.assertFalse(self.sidebar._bar_right.isVisible())
                self.assertFalse(self.sidebar.tool_row.isVisible())
                portrait = self.sidebar.presentation_control.orientation.portrait
                expected_row = self.sidebar._bar_row if width >= 520 else portrait.controls
                self.assertIs(monitor.parentWidget(), expected_row)
                self.assertTrue(expected_row.rect().contains(monitor.geometry()))
                self.assertIs(self.sidebar.search.parentWidget(), portrait.controls)
                self.assertEqual(self.sidebar.navigation.manage_button.isVisible(), not collapsed)
                self.assertGreaterEqual(portrait.controls.mapTo(self.sidebar, portrait.controls.rect().topLeft()).y(),
                                        self.sidebar._bar_row.geometry().bottom())
                self.assertEqual(self.sidebar._bar_row_box.indexOf(portrait.follow_group), 0)
                self.assertEqual(self.sidebar._bar_row_box.indexOf(self.sidebar.workspace_controls.launcher), 1)
                self.assertFalse(any(label.text() == '关注' for label in portrait.follow_group.findChildren(QLabel)))
                self.assertLess(self.sidebar._bar_row_box.indexOf(self.sidebar.workspace_controls.launcher),
                                self.sidebar._bar_row_box.indexOf(self.sidebar.layout_button))
                self.assertLess(self.sidebar._bar_row_box.indexOf(self.sidebar.picture_in_picture_button),
                                self.sidebar._bar_row_box.indexOf(self.sidebar.notification_button))
                self.assertIs(self.sidebar.toggle_button.parentWidget(), portrait.controls)
                self.assertEqual(portrait.controls_box.indexOf(self.sidebar.navigation.folder_toggle_button),
                                 portrait.controls_box.indexOf(self.sidebar.navigation.filters) + 1)
                self.assertEqual(portrait.controls_box.indexOf(self.sidebar.toggle_button),
                                 portrait.controls_box.indexOf(self.sidebar.navigation.add_button) - 1)
                self.assertEqual(self.sidebar.navigation.folder_toggle_button.isVisible(), not collapsed)
                for button in (self.sidebar.batch_button, self.sidebar.refresh_button):
                    self.assertEqual(button.isVisible(), not collapsed)
                    self.assertIs(button.parentWidget(), portrait.controls)

    def test_monitor_uses_the_shared_popup_in_portrait_and_returns_to_the_rail(self):
        self.host.move(20, 20)
        nav = self.sidebar.navigation
        button, menu = nav.monitor_button, nav.monitor_menu
        requests = []
        menu.settingsRequested.connect(lambda: requests.append('settings'))
        for width in (720, 360):
            self.portrait(width)
            QTest.mouseClick(button, Qt.LeftButton)
            settle()
            self.assertTrue(menu.isVisible() and button.isChecked())
            self.assertTrue(button.screen().availableGeometry().contains(menu.geometry()))
            self.assertGreater(menu.y(), button.mapToGlobal(button.rect().bottomLeft()).y())
            menu.settings_button.click()
            settle()
            self.assertFalse(menu.isVisible() or button.isChecked())
        self.assertEqual(requests, ['settings', 'settings'])
        self.layout.build_arrangement('landscape')
        settle()
        self.assertIs(button.parentWidget(), nav.rail)
        self.assertGreaterEqual(nav.bottom.indexOf(button), 0)
        self.assertTrue(button.isVisible() and button.property('dockRail'))

    def test_portrait_icons_play_the_shared_hover_feedback(self):
        from ddm.dock_feedback import REST

        self.portrait(720)
        sidebar = self.sidebar
        portrait = sidebar.presentation_control.orientation.portrait
        buttons = (sidebar.navigation.follow_button, sidebar.workspace_controls.launcher,
                   *[button for button in portrait._animated_buttons() if button.isVisible()])
        with patch.object(motion, 'enabled', return_value=True):
            for button in buttons:
                with self.subTest(icon=button.accessibleName()):
                    feedback = button._dock_feedback
                    feedback.hover(animate=False)
                    feedback._keyboard_focus(False)
                    bounds = button.geometry()
                    resting = button.grab().toImage()
                    point = button.rect().center()
                    event = QEnterEvent(QPointF(point), QPointF(button.mapTo(button.window(), point)),
                                        QPointF(button.mapToGlobal(point)))
                    QApplication.sendEvent(button, event)
                    animation = feedback.hover_animation
                    self.assertEqual(animation.state(), QAbstractAnimation.Running)
                    animation.setCurrentTime(animation.duration() // 3)
                    if feedback.has_part_motion:
                        self.assertGreater(feedback.part_progress, 0.0)
                        self.assertLess(feedback.part_progress, 1.0)
                    else:
                        self.assertNotEqual(feedback.pose, REST)
                    self.assertNotEqual(button.grab().toImage(), resting)
                    self.assertEqual(button.geometry(), bounds)
                    QApplication.sendEvent(button, QEvent(QEvent.Leave))
        button = sidebar.navigation.monitor_button
        feedback = button._dock_feedback
        point = QPointF(button.rect().center())
        QApplication.sendEvent(button, QEnterEvent(point, point, point))
        self.assertEqual(feedback.part_progress, 1.0)
        self.assertEqual(feedback.hover_animation.state(), QAbstractAnimation.Stopped)

    def test_replay_icon_remains_available_in_narrow_portrait(self):
        for width in (720, 360, 450, 360):
            self.portrait(width)
            for collapsed in (False, True):
                self.sidebar.set_collapsed(collapsed, animate=False)
                settle()
                sidebar = self.sidebar
                portrait = sidebar.presentation_control.orientation.portrait
                button = sidebar.replay_button
                self.assertTrue(button.isVisible())
                self.assertTrue(sidebar.rect().contains(button.mapTo(sidebar, button.rect().bottomRight())))
                self.assertIs(button.parentWidget(), portrait.controls if width < 420 else sidebar._bar_row)
                if width >= 420:
                    row = sidebar._bar_row_box
                    self.assertEqual(row.indexOf(sidebar.wall_settings_button) + 1, row.indexOf(button))
                    self.assertEqual(row.indexOf(button) + 1, row.indexOf(sidebar.picture_in_picture_button))

    def test_follow_actions_share_folder_button_style_in_both_orientations(self):
        sidebar = self.sidebar
        folder = sidebar.navigation.folder_toggle_button
        previous = theme.mode()
        self.addCleanup(theme.apply, previous)

        def background(button):
            image = button.grab().toImage()
            scale = image.devicePixelRatio()
            return image.pixelColor(round(4 * scale), round(button.height() * scale / 2))

        for mode in ('dark', 'light'):
            theme.apply(mode)
            self.host.setStyleSheet(theme.qss())
            for side in ('left', 'top'):
                sidebar.set_side(side)
                settle()
                for button in (sidebar.batch_button, sidebar.refresh_button):
                    with self.subTest(mode=mode, side=side, button=button.accessibleName()):
                        self.assertEqual(button.objectName(), folder.objectName())
                        self.assertEqual(button.size(), folder.size())
                        for hovered in (False, True):
                            for item in (folder, button):
                                item.setAttribute(Qt.WA_UnderMouse, hovered)
                            self.assertEqual(background(button), background(folder))

    def test_follow_toolbar_keeps_buttons_inside_narrow_portrait_width(self):
        sidebar, nav = self.sidebar, self.sidebar.navigation
        for width in (360, 450, 720):
            self.portrait(width)
            row = sidebar.presentation_control.orientation.portrait.controls
            tools = [sidebar.search, nav.filters, nav.folder_toggle_button, sidebar.batch_button, sidebar.refresh_button]
            if width < 420:
                tools.append(sidebar.replay_button)
            tools.extend((sidebar.toggle_button, nav.add_button, nav.manage_button))
            for button in tools:
                self.assertTrue(button.isVisible() and row.rect().contains(button.geometry()), (width, button.geometry()))
            for left, right in zip(tools, tools[1:]):
                self.assertLess(left.geometry().right(), right.x(), width)

    def test_landscape_restores_control_identity_parents_styles_and_signals(self):
        sidebar = self.sidebar
        controls = [sidebar.search, sidebar.account_row, sidebar.layout_button,
                    sidebar.picture_in_picture_button, sidebar.notification_button,
                    sidebar.appearance_button, sidebar.settings_button, sidebar.refresh_button, sidebar.batch_button,
                    sidebar.navigation.add_button, sidebar.navigation.manage_button,
                    sidebar.navigation.filters, sidebar.workspace_controls.launcher,
                    sidebar.navigation.follow_button, sidebar.toggle_button, sidebar.clear_wall_button,
                    sidebar.navigation.folder_toggle_button, sidebar.navigation.monitor_button]
        baseline = [(widget, widget.parentWidget(), widget.objectName(), widget.size()) for widget in controls]
        row_counts = []
        clicks = []
        sidebar.settingsRequested.connect(lambda: clicks.append('settings'))
        sidebar.pictureInPictureRequested.connect(lambda: clicks.append('pip'))
        for width in (480, 720, 1000):
            self.portrait(width)
            portrait = sidebar.presentation_control.orientation.portrait
            row_counts.append(sidebar._bar_row_box.count() + portrait.controls_box.count())
            sidebar.settings_button.click()
            sidebar.picture_in_picture_button.click()
            self.layout.build_arrangement('landscape')
            self.host.resize(1200, 850)
            settle()
            for widget, parent, name, size in baseline:
                self.assertIs(widget.parentWidget(), parent, widget.accessibleName())
                self.assertEqual(widget.objectName(), name)
                self.assertEqual(widget.size(), size, widget.accessibleName())
            self.assertFalse(bool(sidebar.navigation.folder_toggle_button.property('horizontalFolderIcon')))
            tools = sidebar.navigation.filters.layout()
            self.assertLess(tools.indexOf(sidebar.navigation.folder_toggle_button), tools.indexOf(sidebar.batch_button))
            self.assertLess(tools.indexOf(sidebar.batch_button), tools.indexOf(sidebar.refresh_button))
            self.assertFalse(sidebar.scroll.horizontal_only)
            self.assertTrue(sidebar.navigation.rail.isVisible())
            self.assertEqual(sidebar._layout.indexOf(sidebar.navigation.filters),
                             sidebar._layout.indexOf(sidebar.search) + 1)
        self.assertEqual(clicks, ['settings', 'pip'] * 3)
        self.assertEqual(row_counts, [row_counts[0]] * 3)

    def test_collapsed_search_filters_in_place_and_restores_avatars(self):
        sidebar, nav = self.sidebar, self.sidebar.navigation
        sidebar.set_collapsed(True, animate=False)
        settle()
        button = nav.collapsed_search_button
        self.assertTrue(button.isVisible())
        self.assertEqual(button.x(), nav.collapsed_add_button.x())
        self.assertLess(button.geometry().bottom(), nav.collapsed_add_button.y())
        width = sidebar.width()
        QTest.mouseClick(button, Qt.LeftButton)
        settle()
        popup = nav.search_popup
        self.assertTrue(popup.input.hasFocus())
        QTest.keyClicks(popup.input, 'zhubo2')
        settle()
        self.assertEqual([item.room['room_id'] for item in sidebar.visible_items()], ['2'])
        self.assertTrue(sidebar.collapsed)
        self.assertEqual(sidebar.width(), width)
        QTest.mouseClick(sidebar.scroll.viewport(), Qt.LeftButton)
        self.assertTrue(popup.isVisible())
        QTest.mouseClick(button, Qt.LeftButton)
        settle()
        self.assertFalse(popup.isVisible())
        self.assertEqual(sidebar.search.text(), '')
        self.assertEqual(len(sidebar.visible_items()), 12)
        nav.live_button.click()
        QTest.keyClick(self.host, Qt.Key_F, Qt.ControlModifier)
        settle()
        self.assertTrue(popup.input.hasFocus())
        popup.input.setText('示例主播4')
        self.assertEqual(len(sidebar.visible_items()), 1)
        QTest.keyClick(popup.input, Qt.Key_Escape)
        settle()
        self.assertFalse(popup.isVisible())
        self.assertTrue(sidebar.live_only)
        self.assertEqual(len(sidebar.visible_items()), 6)
        button.click()
        popup.input.setText('99999')
        self.assertFalse(sidebar.visible_items())
        self.assertEqual(sidebar.list_box.empty_hint.text(), '没有\n匹配')
        QTest.mouseClick(self.host._content, Qt.LeftButton)
        self.assertFalse(popup.isVisible())
        self.assertEqual(len(sidebar.visible_items()), 6)
        button.click()
        popup.input.setText('示例主播4')
        sidebar.set_collapsed(False, animate=False)
        settle()
        self.assertFalse(popup.isVisible())
        self.assertFalse(button.isVisible())
        self.assertEqual(sidebar.filter_text, '')
        sidebar.focus_search()
        settle()
        self.assertTrue(sidebar.search.hasFocus())

    def test_follow_filter_scroll_search_and_overflow_keep_existing_actions(self):
        self.portrait(480)
        sidebar, nav = self.sidebar, self.sidebar.navigation
        self.assertTrue(sidebar.scroll.horizontal_only)
        self.assertGreater(sidebar.scroll.horizontalScrollBar().maximum(), 0)
        nav.live_button.click()
        self.assertEqual(len(sidebar.visible_items()), 6)
        sidebar.search.setText('zhubo2')
        self.assertEqual(len(sidebar.visible_items()), 1)
        sidebar.search.clear()
        nav.all_button.click()
        self.assertEqual(len(sidebar.visible_items()), 12)
        sidebar.set_collapsed(True, animate=False)
        settle()
        self.assertGreater(sidebar._head_scroll.horizontalScrollBar().maximum(), 0)
        sidebar.focus_search()
        settle()
        self.assertTrue(sidebar.collapsed)
        self.assertTrue(nav.collapsed_search_button.isVisible())
        self.assertTrue(nav.search_popup.input.hasFocus())
        nav.search_popup.input.setText('zhubo2')
        settle()
        self.assertEqual([room['room_id'] for room in sidebar._head_strip._rooms], ['2'])
        nav.search_popup.close_button.click()
        settle()
        self.assertEqual(len(sidebar._head_strip._rooms), 12)
        sidebar.set_collapsed(False, animate=False)
        settle()
        called = []
        sidebar.addRoomClicked.connect(lambda: called.append('add'))
        sidebar.pictureInPictureRequested.connect(lambda: called.append('pip'))
        sidebar.clearWallRequested.connect(lambda: called.append('clear'))
        sidebar.refreshRequested.connect(lambda: called.append('refresh'))
        nav.manage_button.click()
        settle()
        actions = {action.text(): action for action in nav.menu.actions()}
        self.assertTrue({'添加直播间…', '导入关注…', '新建文件夹…', '布局预设', '画中画', '切换外观', '切换卡片／列表',
                         '清空画面墙', '全部展开文件夹', '全部折叠文件夹', '多选管理', '刷新关注状态'}.isdisjoint(actions))
        nav.menu.close()
        sidebar.refresh_button.click()
        sidebar.batch_button.click()
        self.assertTrue(sidebar.select_mode and sidebar.batch_bar.isVisible())
        sidebar.set_select_mode(False)
        sidebar.add_button.click()
        sidebar.picture_in_picture_button.click()
        sidebar.clear_wall_button.click()
        self.assertEqual(called, ['refresh', 'add', 'pip', 'clear'])

    def test_external_folder_toggle_uses_existing_expand_and_restore_policy(self):
        self.portrait(450)
        sidebar, nav = self.sidebar, self.sidebar.navigation
        first = sidebar.create_folder('之前收起')
        second = sidebar.create_folder('之前展开')
        sidebar.get_folder(first)['collapsed'] = True
        sidebar.get_folder(second)['collapsed'] = False
        sidebar.set_folder_collapse_mode('previous')
        sidebar._refresh_folders(notify=False, animate=False)
        settle()
        self.assertTrue(nav.folder_toggle_button.isVisible())
        nav.folder_toggle_button.click()
        settle()
        self.assertTrue(all(not folder['collapsed'] for folder in sidebar.folders))
        self.assertIn('恢复', nav.folder_toggle_button.toolTip())
        nav.folder_toggle_button.click()
        settle()
        self.assertTrue(sidebar.get_folder(first)['collapsed'])
        self.assertFalse(sidebar.get_folder(second)['collapsed'])
        sidebar.set_folder_collapse_mode('all')
        sidebar.set_all_folders_collapsed(False)
        nav.folder_toggle_button.click()
        settle()
        self.assertTrue(all(folder['collapsed'] for folder in sidebar.folders))
        nav.folder_toggle_button.click()
        settle()
        self.assertTrue(all(not folder['collapsed'] for folder in sidebar.folders))

    def test_folder_icon_is_horizontal_and_sidebar_toggle_remains_reachable(self):
        from ddm.dock_feedback import icon_color
        def icon_bounds(button):
            bitmap = button.grab().toImage()
            color = icon_color(button)
            pixels = [(x, y) for x in range(bitmap.width()) for y in range(bitmap.height())
                      if sum(abs(a - b) for a, b in zip(bitmap.pixelColor(x, y).getRgb()[:3], color.getRgb()[:3])) < 80]
            self.assertTrue(pixels)
            return max(x for x, _y in pixels) - min(x for x, _y in pixels), max(y for _x, y in pixels) - min(y for _x, y in pixels)
        self.portrait(450)
        button = self.sidebar.navigation.folder_toggle_button
        for folded in (True, False):
            self.sidebar.set_all_folders_collapsed(folded)
            settle()
            width, height = icon_bounds(button)
            self.assertGreater(width, height)
        self.sidebar.toggle_button.click()
        settle()
        self.assertTrue(self.sidebar.collapsed)
        self.assertTrue(self.sidebar.toggle_button.isVisible())
        self.assertTrue(self.sidebar._head_scroll.isVisible())
        self.assertFalse(button.isVisible())
        self.sidebar.toggle_button.click()
        settle()
        self.assertFalse(self.sidebar.collapsed)
        self.assertTrue(button.isVisible())
        self.layout.build_arrangement('landscape')
        self.host.resize(1200, 850)
        settle()
        width, height = icon_bounds(button)
        self.assertGreater(height, width)

    def test_anonymous_and_synthetic_account_keep_the_original_entry(self):
        self.portrait(480)
        sidebar = self.sidebar
        logins = []
        sidebar.loginRequested.connect(lambda: logins.append(True))
        sidebar.account_row.clicked.emit()
        self.assertEqual(logins, [True])
        sidebar.set_account('本地示例账号', uid='fixture')
        for collapsed in (False, True):
            sidebar.set_collapsed(collapsed, animate=False)
            settle()
            self.assertTrue(sidebar.account_row.isVisible())
            self.assertLessEqual(sidebar.account_row.width(), 38)
            menu = QMenu(sidebar)
            menu.addAction('本地账号入口')
            with patch.object(menu, 'exec', return_value=None) as execute, \
                    patch.object(sidebar, 'account_menu', return_value=menu):
                sidebar.account_row.clicked.emit()
            execute.assert_called_once()
            menu.deleteLater()

    def test_selection_and_plugin_sync_keep_toolbar_and_follow_rows_separate(self):
        self.portrait(480)
        sidebar = self.sidebar
        portrait = sidebar.presentation_control.orientation.portrait
        for selected in (True, False):
            sidebar.set_select_mode(selected)
            sidebar._sync_appearance_row()
            settle()
            self.assertFalse(sidebar.tool_row.isVisible())
            self.assertEqual(sidebar.batch_bar.isVisible(), selected)
            self.assertEqual(sidebar.search.isVisible(), not selected)
            self.assertEqual(sidebar.navigation.filters.isVisible(), not selected)
            for widget in (sidebar.layout_button, sidebar.picture_in_picture_button,
                           sidebar.settings_button, sidebar.workspace_controls.launcher):
                self.assertTrue(widget.isVisible())
                self.assertIs(widget.parentWidget(), sidebar._bar_row)
            self.assertEqual(sidebar._bar_row_box.indexOf(sidebar.workspace_controls.launcher), 1)
        sidebar.set_collapsed(True, animate=False)
        sidebar._sync_appearance_row()
        settle()
        self.assertFalse(sidebar.navigation.filters.isVisible())
        self.assertTrue(sidebar.appearance_button.isVisible())
        self.assertTrue(sidebar._head_scroll.isVisible())
        sidebar.navigation.follow_button.click()
        settle()
        self.assertFalse(sidebar.collapsed)
        self.assertFalse(sidebar.search.hasFocus())
        self.assertIs(sidebar.batch_bar.parentWidget(), portrait.controls)

    def test_theme_entry_and_selected_follow_fill_match_landscape(self):
        self.portrait(450)
        sidebar, nav = self.sidebar, self.sidebar.navigation
        for mode in ('dark', 'light'):
            theme.apply(mode)
            self.host.setStyleSheet(theme.qss())
            sidebar._sync_top_mode()
            settle()
            expected = theme.qcolor(theme.LIGHT_INDICATOR_PINK if mode == 'light' else theme.TEXT1)
            self.assertTrue(nav.follow_button.property('dockActive'))
            self.assertEqual(nav.follow_button.grab().toImage().pixelColor(17, 4), expected)
            sidebar.workspace_controls.launcher.click()
            settle()
            self.assertFalse(nav.follow_button.property('dockActive'))
            self.assertTrue(sidebar.workspace_controls.launcher.property('dockActive'))
            self.assertEqual(sidebar.workspace_controls.launcher.grab().toImage().pixelColor(17, 4), expected)
            sidebar.workspace_controls.popup.hide()
            settle()
            self.assertTrue(nav.follow_button.property('dockActive'))
        clicked = []
        theme.apply('dark')
        sidebar.appearanceChanged.connect(lambda mode: (clicked.append(mode), theme.apply(mode)))
        for collapsed in (True, False):
            sidebar.set_collapsed(collapsed, animate=False)
            sidebar._sync_appearance_row()
            settle()
            self.assertTrue(sidebar.appearance_button.isVisible())
            sidebar.appearance_button.click()
        self.assertEqual(clicked, ['light', 'dark'])
        theme.apply('dark')

    def test_orientation_only_repositions_existing_empty_video_surfaces(self):
        from ddm.wall_widgets import WallGrid
        old = self.host._content
        self.host._root_layout.removeWidget(old)
        old.deleteLater()
        wall = self.host._content = WallGrid([], layout_id='portrait_main2')
        self.host._root_layout.addWidget(wall, 1)
        surfaces = [(tile, tile.video, tile.video.parentWidget()) for tile in wall.tiles]
        preset = wall.layout_id
        parent = wall.parentWidget()
        for width in (480, 720, 1000):
            self.portrait(width)
            self.assertIs(wall.parentWidget(), parent)
            self.assertEqual(wall.layout_id, preset)
            self.assertEqual(wall.tiles, [tile for tile, _video, _parent in surfaces])
            for tile, video, owner in surfaces:
                self.assertIs(tile.video, video)
                self.assertIs(video.parentWidget(), owner)
                self.assertFalse(tile._player_active)


if __name__ == '__main__':
    if len(sys.argv) == 1:
        from checks.widget_cases import run_widget_cases
        raise SystemExit(run_widget_cases(PortraitUiTests, __file__))
    else:
        unittest.main()
