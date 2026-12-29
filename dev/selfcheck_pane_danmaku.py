"""Wall-only chat pane actions, shared subscriptions, identity and persistence."""
from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

NATIVE = '--native' in sys.argv
if NATIVE:
    sys.argv.remove('--native')
    os.environ['QT_QPA_PLATFORM'] = 'windows'
    os.environ['DDM_QTQUICK_DANMAKU'] = '1'

import selfcheck_main_notices as fixtures
from PySide6.QtCore import QAbstractAnimation, QEvent, QMimeData, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor, QContextMenuEvent, QDragEnterEvent, QDropEvent, QImage, QMouseEvent, QPixmap, QWheelEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QMenu, QPushButton, QTabBar, QWidget
from ddm import config, layouts, room_presets, theme
from ddm.app import MainWindow
from ddm.bili_interaction.composer import DanmakuComposer
from ddm.danmaku_float_snap import snapped_position
from ddm.danmaku_float_window import DanmakuFloatWindow
from ddm.sidebar_navigation import NavigationButton
from ddm.widget_support import TILE_MIME
from ddm.widgets import DanmakuPanel, WallGrid
from selfcheck_video_danmaku import Client, Snapshot


REAL_SYNC = MainWindow.sync_danmaku
FLOAT_SHOW = DanmakuFloatWindow.show
FULLSCREEN_RECT = QRect(-10000, -10000, 960, 620)


def show_float_offscreen(floating):
    floating.setAttribute(Qt.WA_ShowWithoutActivating)
    floating.move(FULLSCREEN_RECT.topLeft() + QPoint(20, 50))
    FLOAT_SHOW(floating)


class PaneDanmakuTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.MainNoticesTests.setUpClass.__func__)
    window = fixtures.MainNoticesTests.window
    close_window = fixtures.MainNoticesTests.close_window

    def setUp(self):
        fixtures.MainNoticesTests.setUp(self)
        self.stack.enter_context(patch.object(MainWindow, "sync_danmaku", REAL_SYNC))
        self.stack.enter_context(patch("ddm.app.bili._cookies", return_value={}))
        self.stack.enter_context(patch('ddm.app.DanmakuClient', Client))
        self.stack.enter_context(patch('ddm.app.SuperChatSnapshot', Snapshot))

    def wall_window(self):
        window = self.window([dict(room_id=str(1001 + i), uname=f'主播 {i + 1}',
                                 live=True, volume=20 + 10 * i, muted=bool(i % 2)) for i in range(4)], offscreen=True)
        window.settings["close_behavior"] = "exit"
        return window

    def drop_video(self, panel, tile, cell):
        wall = panel.parentWidget()
        point = wall.mapToGlobal(wall.pane_danmaku.rectangles[cell].center())
        position = panel.mapFromGlobal(point)
        mime = QMimeData()
        room_id = tile.room['room_id']
        mime.setData(TILE_MIME, room_id.encode())
        mime.setText(room_id)
        enter = QDragEnterEvent(position, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier)
        drop = QDropEvent(QPointF(position), Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier)
        self.app.sendEvent(panel, enter)
        self.assertTrue(enter.isAccepted())
        self.app.sendEvent(panel, drop)
        self.assertTrue(drop.isAccepted())

    def drag_float_tab(self, bar, index, point, target=None, *, cancel=False, highlight=None):
        dock = highlight is not None
        receiver = bar.floating.dock if dock else bar
        if dock:
            bar.setCurrentIndex(index)
        initial = receiver.rect().center() if dock else bar.tabRect(index).center()
        QTest.mousePress(receiver, Qt.LeftButton, pos=initial)
        target_tabs = getattr(target, 'tabs', None)
        grid = bar.floating.controller.wall.snap_grid
        with patch('ddm.danmaku_float_tabs.widget_at', return_value=target):
            for kind, button, buttons in ((QEvent.MouseMove, Qt.NoButton, Qt.LeftButton),
                                          (QEvent.MouseButtonRelease, Qt.LeftButton, Qt.NoButton)):
                event = QMouseEvent(kind, QPointF(receiver.mapFromGlobal(point)), QPointF(point),
                                    button, buttons, Qt.NoModifier)
                self.app.sendEvent(receiver, event)
                if kind == QEvent.MouseMove:
                    self.assertIsNotNone(bar._ghost)
                    if target_tabs is not None:
                        self.assertIsNotNone(target_tabs._insertion)
                    if highlight is not None:
                        self.assertTrue(grid.guide.isVisible())
                        self.assertEqual(grid.guide.target, highlight)
                    if cancel:
                        QTest.keyClick(receiver, Qt.Key_Escape)
        self.assertIsNone(bar._ghost)
        if target_tabs is not None:
            self.assertIsNone(target_tabs._insertion)
        if grid.guide is not None:
            self.assertFalse(grid.guide.isVisible())

    def test_live_source_capability_preserves_offline_rooms(self):
        from ddm import plugins as api
        from ddm.danmaku_sources import is_live_danmaku_source
        self.assertEqual(api.ROOM_SUPPORTS_LIVE_DANMAKU, 'supports_live_danmaku')
        self.assertTrue(is_live_danmaku_source(dict(room_id='1001', live=False)))
        self.assertTrue(is_live_danmaku_source(dict(room_id='1001', supports_live_danmaku=True)))
        self.assertFalse(is_live_danmaku_source(dict(room_id='1001', supports_live_danmaku=False)))
        self.assertFalse(is_live_danmaku_source(dict(room_id='')))
        self.assertFalse(is_live_danmaku_source(None))

    def test_second_window_mouse_click_closes_multiselect(self):
        from ddm import motion

        window = self.wall_window()
        first, second = window.wall.tiles[:2]
        window.configure_wall_panes({3: first})
        picker = window.wall.pane_danmaku.panels[3].source_picker

        def click_icon():
            button = picker.mix_button
            pos = button.mapTo(window, button.rect().center())
            self.assertIs(window.childAt(pos), button)
            QTest.mouseClick(window.windowHandle(), Qt.LeftButton, Qt.NoModifier, pos)

        with patch.object(motion, 'enabled', return_value=True):
            click_icon()
            self.assertTrue(picker.expanded)
            picker.animation.setCurrentTime(picker.animation.duration())
            picker.buttons[second].click()
            self.assertEqual(picker.mix.active, ('1002',))
            click_icon()
            self.assertFalse(picker.expanded)
            picker.animation.setCurrentTime(picker.animation.duration())
            self.assertTrue(picker.tray.isHidden())
            self.assertFalse(picker.mix_button.isChecked())
            self.assertEqual(picker.mix.active, ('1002',))

    def test_mixed_chat_selection_routes_wall_rooms_and_moves_with_panel(self):
        window = self.wall_window()
        wall = window.wall
        panes = wall.pane_danmaku
        first, second, third = wall.tiles[:3]
        window.configure_wall_panes({3: first})
        panel = panes.panels[3]
        picker = panel.source_picker
        face = QPixmap(24, 24)
        face.fill(QColor('orange'))
        with patch.object(picker, 'sidebar_faces', return_value=dict.fromkeys(('1001', '1002', '1003'), face)):
            self.assertFalse(picker.expanded)
            self.assertTrue(picker.mix_button.isVisible())
            self.assertEqual(picker.mix_button.parentWidget(), panel.header)
            gap = panel.header.layout().spacing()
            self.assertEqual(picker.mix_button.x() - panel.float_button.geometry().right() - 1, gap)
            self.assertEqual(picker.mix_button.text(), '')
            QTest.mouseClick(picker.mix_button, Qt.LeftButton)
            self.assertTrue(picker.expanded)
            self.assertEqual(picker.mix_button.x() - panel.float_button.geometry().right() - 1, gap)
            self.assertGreater(picker.tray.x(), picker.mix_button.geometry().right())
            composer = panel._tile_controls.widget
            full_composer_width = composer.width()
            self.assertEqual(list(picker.buttons), [first, second, third])
            QTest.mouseClick(picker.buttons[second], Qt.LeftButton)
            QTest.mouseClick(picker.buttons[third], Qt.LeftButton)
            self.assertEqual(picker.mix.active, ('1002', '1003'))
            self.assertTrue(picker.send_targets.isVisible())
            self.assertEqual(list(picker.send_targets.buttons), ['1001', '1002', '1003'])
            self.assertLess(composer.width(), full_composer_width)
            self.assertEqual(picker.buttons[first].mark.text(), '✓')
            self.assertEqual(picker.buttons[second].mark.text(), '✓')
            QTest.mouseClick(picker.mix_button, Qt.LeftButton)
            self.assertFalse(picker.expanded)
            self.assertTrue(picker.mix_button.isVisible())
            self.assertCountEqual(picker.summary, ('1002', '1003'))
            panel.resize(210, 300)
            self.app.processEvents()
            self.assertGreater(picker.send_targets.horizontalScrollBar().maximum(), 0)
            self.assertLessEqual(picker.send_targets.width(), panel.width() // 3)
            positions = [button.x() for button in picker.summary.values()] + [picker.anchor.x()]
            self.assertEqual(positions, sorted(set(positions)))
            self.assertTrue(all(button.isVisible() and button.face_key == face.cacheKey()
                                for button in (*picker.summary.values(), picker.anchor)))
            # The visible secondary portrait is also an entry into the same inline selector.
            QTest.mouseClick(picker.summary['1002'], Qt.LeftButton)
            self.assertTrue(picker.mix_button.isChecked())
            picker.buttons[third].click()
            self.assertEqual(picker.mix.active, ('1002',))
            self.assertEqual(panel._linked_room_id, '1001')
            clients = window._danmaku_clients
            second_client = clients['1002']
            for room_id, label in (('1001', 'first'), ('1002', 'second'), ('1003', 'excluded')):
                clients[room_id].message.emit(dict(uname=label, text='hello'))
            self.app.processEvents()
            self.assertEqual([entry['room_id'] for entry in panel._blocks], ['1001', '1002'])
            left, right = [picker.mix.format_name(room_id, '#00a1d6', 17) for room_id in ('1001', '1002')]
            self.assertIn('chat-source:', right[0])
            self.assertNotEqual(left[1], right[1])
            window._on_video_danmaku_settings_changed({'danmaku_mix_show_avatar': False})
            self.assertEqual(picker.mix.format_name('1002', '#00a1d6', 17), ('', right[1]))
            window._on_video_danmaku_settings_changed({'danmaku_mix_color_names': False})
            self.assertEqual(picker.mix.format_name('1002', '#00a1d6', 17), ('', '#00a1d6'))
            QTest.keyClick(picker.mix_button, Qt.Key_Escape)
            self.assertTrue(picker.summary['1002'].isVisible())
            self.assertIs(panes.target(panel), first)
            top = (picker.anchor.identity, picker.anchor.pos(), picker.summary['1002'].pos())
            QTest.mouseClick(picker.send_targets.buttons['1002'], Qt.LeftButton)
            self.assertEqual((picker.anchor.identity, picker.anchor.pos(), picker.summary['1002'].pos()), top)
            self.assertEqual(panel._linked_room_id, '1001')
            self.assertIs(panes.target(panel), first)
            self.assertIs(panes.send_target(panel), second)
            self.assertEqual(panel._tile_controls.room_id(), '1002')
            self.assertEqual([entry['room_id'] for entry in panel._blocks], ['1001', '1002'])
            self.assertTrue(picker.send_targets.buttons['1002'].isChecked())
            self.assertEqual(picker.mix.active, ('1002',))
            window._on_video_danmaku_settings_changed({'danmaku_float_send_bar': True})
            with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
                panel.float_button.click()
            self.assertIn(panel, panes.floating)
            self.assertTrue(picker.send_targets.isVisible())
            self.assertIs(second_client, window._danmaku_clients['1002'])
            self.assertEqual(panel._linked_controls.room_id(), '1002')
            QTest.mouseClick(picker.send_targets.buttons['1001'], Qt.LeftButton)
            self.assertEqual(panel._linked_room_id, '1001')
            self.assertEqual(panel._linked_controls.room_id(), '1001')
            self.assertEqual([entry['room_id'] for entry in panel._blocks], ['1001', '1002'])
            panes.return_floating(panel)
            self.assertEqual(picker.mix.active, ('1002',))
            QTest.mouseClick(picker.send_targets.buttons['1002'], Qt.LeftButton)
            QTest.mouseClick(picker.mix_button, Qt.LeftButton)
            picker.buttons[second].click()
            self.assertEqual(panel._linked_room_id, '1001')
            self.assertEqual(picker.mix.active, ())
            self.assertTrue(picker.send_targets.isHidden())
            self.assertEqual(panel._tile_controls.room_id(), '1001')
            window._on_danmaku_message(second_client, dict(uname='excluded', text='stop receiving'))
            self.assertEqual([entry['room_id'] for entry in panel._blocks], ['1001', '1002'])
            picker.buttons[second].click()
            self.assertTrue(picker.send_targets.buttons['1001'].isChecked())
            picker.buttons[first].click()
            self.assertIs(panes.target(panel), second)
            self.assertEqual(panel._tile_controls.room_id(), '1002')
            self.assertEqual([entry['room_id'] for entry in panel._blocks], ['1001', '1002'])
            picker.buttons[second].click()
            self.assertIsNone(panes.target(panel))
            self.assertTrue(picker.send_targets.isHidden())
            picker.buttons[first].click()
            picker.buttons[second].click()
            picker.send_targets.buttons['1002'].click()
            second.set_room({**second.room, 'supports_live_danmaku': False})
            window.sync_danmaku()
            self.assertEqual(picker.mix.active, ())
            self.assertNotIn('1002', clients)
            self.assertIs(panes.target(panel), first)

    def test_live_source_opt_out_filters_picker_and_subscription(self):
        window = self.wall_window()
        wall = window.wall
        source = wall.tiles[0]
        source.set_room({**source.room, 'live':False, 'supports_live_danmaku':False})
        window.configure_wall_panes({3: source})
        panes = wall.pane_danmaku
        panel = panes.panels[3]
        panel.source_picker.refresh()
        self.assertNotIn(source, panel.source_picker.buttons)
        self.assertIsNone(panes.target(panel))
        window.sync_danmaku()
        self.assertNotIn('1001', window._danmaku_clients)

    def test_automatic_source_and_direct_requests_skip_opted_out_tiles(self):
        window = self.wall_window()
        wall = window.wall
        source = wall.tiles[0]
        source.set_room({**source.room, 'supports_live_danmaku':False})
        window.configure_wall_panes({3: None})
        panes = wall.pane_danmaku
        panel = panes.panels[3]
        self.assertIs(panes.automatic_target(), wall.tiles[1])
        changes = []
        wall.paneApplyRequested.connect(changes.append)
        panes.request(3, source)
        panes.room_dropped(panel, '1001')
        panes.choose_source(panel, source)
        self.assertFalse(changes)

    def test_legacy_source_opt_out_does_not_select_a_different_main(self):
        window = self.wall_window()
        wall = window.wall
        wall.set_layout('dm_main2')
        main = wall.tiles[wall.main_index()]
        main.set_room({**main.room, 'supports_live_danmaku':False})
        self.assertIsNone(wall.danmaku_target_tile())
        self.assertIsNone(wall.pane_danmaku.automatic_target())
        with patch.object(wall, 'move_danmaku_to_tile') as move:
            wall.pane_danmaku.room_dropped(wall.danmaku, main.room['room_id'])
        move.assert_not_called()

    def test_replacing_selected_live_with_opt_out_then_restoring_updates_sources(self):
        window = self.wall_window()
        source = window.wall.tiles[0]
        original = dict(source.room)
        window.configure_wall_panes({3:source})
        panes = window.wall.pane_danmaku
        panel = panes.panels[3]
        source.set_room({**original, 'supports_live_danmaku':False})
        source.set_video_active(True)
        source.danmaku_button.setChecked(True)
        window.sync_danmaku()
        panes.refresh_sources()
        self.assertIsNone(panes.target(panel))
        self.assertNotIn(source, panel.source_picker.buttons)
        self.assertNotIn('1001', window._danmaku_clients)
        source.set_room(original)
        window.sync_danmaku()
        panes.refresh_sources()
        self.assertIs(panes.target(panel),source)
        self.assertIn(source,panel.source_picker.buttons)
        self.assertIn('1001', window._danmaku_clients)

    def test_mixed_floating_chat_sends_only_to_selected_room(self):
        host = self.wall_window()
        panes = host.wall.pane_danmaku
        first, second, third = host.wall.tiles[:3]
        original = first.bottom.findChild(DanmakuComposer)
        original.edit.setText('画面草稿')
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(first)
        panel, = panes.floating
        window = panes.floating[panel].window
        picker = panel.source_picker
        self.assertIsNone(panel._tile_controls)
        self.assertTrue(panel.composer_bar.isHidden())
        picker.mix_button.click()
        picker.buttons[second].click()
        picker.buttons[third].click()
        picker.mix_button.click()
        window.resize(360, 480)
        self.app.processEvents()
        self.assertTrue(panel.composer_bar.isHidden() and picker.send_targets.isHidden())
        self.assertIsNone(panel.composer_bar.findChild(DanmakuComposer))

        def active_composer():
            self.app.processEvents()
            composer, = [item for item in panel.composer_bar.findChildren(DanmakuComposer)
                         if item.edit.isVisible()]
            return composer

        host._on_video_danmaku_settings_changed({'danmaku_float_send_bar': True})
        a = active_composer()
        self.assertIsNot(a, original)
        self.assertEqual(a.edit.text(), '')
        self.assertTrue(picker.send_targets.isVisible())
        a.edit.setText('第一路草稿')
        picker.send_targets.buttons['1002'].click()
        b = active_composer()
        self.assertTrue(b.send_button.isVisible())
        self.assertEqual(b._room_id, '1002')
        self.assertEqual(b.edit.text(), '')
        self.assertIs(second._plugin_controls.widget.parentWidget(), second.bottom)
        b.edit.setText('第二路草稿')
        with patch.object(DanmakuComposer, '_send', autospec=True) as send:
            QTest.keyClick(b.edit, Qt.Key_Return)
            send.assert_called_once_with(b, '第二路草稿', 0)
            send.reset_mock()
            point = b.send_button.mapTo(window, b.send_button.rect().center())
            self.assertIs(window.childAt(point), b.send_button)
            QTest.mouseClick(window.windowHandle(), Qt.LeftButton, Qt.NoModifier, point)
            send.assert_called_once_with(b, '第二路草稿', 0)
        picker.send_targets.buttons['1001'].click()
        self.assertIs(active_composer(), a)
        self.assertEqual(a.edit.text(), '第一路草稿')
        self.assertEqual(original.edit.text(), '画面草稿')
        picker.send_targets.buttons['1002'].click()
        self.assertEqual(active_composer().edit.text(), '第二路草稿')
        host._on_video_danmaku_settings_changed({'danmaku_float_send_bar': False})
        window.resize(240, 480)
        self.app.processEvents()
        self.assertTrue(panel.composer_bar.isHidden() and picker.send_targets.isHidden())
        host._on_video_danmaku_settings_changed({'danmaku_float_send_bar': True})
        self.assertIs(active_composer(), b)
        self.assertEqual(b.edit.text(), '第二路草稿')
        picker.send_targets.buttons['1001'].click()
        picker.mix_button.click()
        picker.buttons[second].click()
        self.assertTrue(b._closing)
        picker.buttons[third].click()
        self.assertIs(active_composer(), a)
        self.assertEqual(a._room_id, '1001')
        self.assertTrue(picker.send_targets.isHidden())
        self.assertIs(first._plugin_controls.widget.parentWidget(), first.bottom)
        panes.return_floating(panel)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(original.edit.text(), '画面草稿')

    def test_source_change_does_not_focus_send_bar(self):
        from ddm import motion
        host = self.wall_window()
        panes = host.wall.pane_danmaku
        first, second = host.wall.tiles[:2]
        host._on_video_danmaku_settings_changed({'danmaku_float_send_bar': True})
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(first)
        panel, = panes.floating
        picker = panel.source_picker
        self.app.setActiveWindow(panel.window())
        panel.body.setFocus()
        self.app.processEvents()
        for animated, target in ((False, second), (True, first)):
            with self.subTest(animated=animated), patch.object(motion, 'enabled', return_value=animated):
                picker.set_expanded(True, animate=False)
                button = picker.buttons[target]
                QTest.mouseClick(button, Qt.LeftButton)
                self.assertIs(panes.target(panel), target)
                editor = next(c.edit for c in panel.composer_bar.findChildren(DanmakuComposer)
                              if c.edit.isVisible())
                self.assertTrue(panel.body.hasFocus())
                self.assertFalse(editor.hasFocus())
                QTest.mouseClick(editor, Qt.LeftButton)
                if animated:
                    picker.animation.setCurrentTime(picker.animation.duration())
                self.assertTrue(editor.hasFocus())
                self.assertFalse(picker.tray.isVisible())

        panes.return_all_floating()
        host.configure_wall_panes({3: first})
        self.app.setActiveWindow(host)
        panel = panes.panels[3]
        picker = panel.source_picker
        picker.set_expanded(True, animate=False)
        QTest.mouseClick(picker.buttons[second], Qt.LeftButton)
        picker.animation.setCurrentTime(picker.animation.duration())
        self.assertIs(panes.target(panel), second)
        self.assertTrue(panel.body.hasFocus())

    def test_float_send_bar_toggle_updates_all_windows_and_preserves_video_editors(self):
        host = self.wall_window()
        panes = host.wall.pane_danmaku
        first, second = host.wall.tiles[:2]
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(first)
            host._on_video_danmaku_settings_changed({'danmaku_float_send_bar': True})
            panes.open_for_tile(second)
        self.app.processEvents()
        self.assertEqual(len(panes.floating), 2)
        for panel in panes.floating:
            source = panes.target(panel)
            edit = panel.composer_bar.findChild(DanmakuComposer)
            self.assertTrue(edit.edit.isVisible())
            self.assertEqual(edit._room_id, source.room['room_id'])
            self.assertIsNot(edit, source.bottom.findChild(DanmakuComposer))
            self.assertIsNone(panel._tile_controls)
        host._on_video_danmaku_settings_changed({'danmaku_float_send_bar': False})
        for panel in panes.floating:
            self.assertTrue(panel.composer_bar.isHidden())
            self.assertIs(panel._linked_controls, panes.target(panel)._plugin_controls)
        panes.return_all_floating()
    def test_float_uses_the_same_panel_and_returns_the_composer_to_video(self):
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        source = wall.tiles[0]
        window.configure_wall_panes({2: source, 3: source})
        panel, = panes.rendered()
        original_size, document = panel.size(), panel.body.document()
        composer = source._plugin_controls
        builtin, = composer.widget.findChildren(DanmakuComposer)
        editor = builtin.edit
        editor.setText('未发送草稿')
        client = window._danmaku_clients['1001']
        client.message.emit(dict(kind='danmaku', text='浮出前'))
        self.assertIs(composer.widget.parentWidget(), panel.composer_bar)

        panel.float_button.click()
        floated = panes.floating[panel]
        self.assertIs(panel.parentWidget(), floated.window)
        self.assertTrue(floated.window.isVisible() and floated.slot.isVisible())
        self.assertEqual(floated.window.size(), original_size)
        self.assertIs(panel.body.document(), document)
        self.assertIs(composer.widget.parentWidget(), source.bottom)
        self.assertEqual(editor.text(), '未发送草稿')
        self.assertIs(window._danmaku_clients['1001'], client)
        client.message.emit(dict(kind='danmaku', text='浮出后'))
        self.assertEqual([event['text'] for event in panel._blocks[-2:]], ['浮出前', '浮出后'])
        handle = floated.window.windowHandle()
        with patch.object(handle, 'startSystemMove', return_value=True) as move, \
                patch.object(handle, 'startSystemResize', return_value=True) as resize:
            QTest.mouseClick(panel.title, Qt.LeftButton)
            move.assert_called_once_with()
            edge = QPoint(floated.window.width() - 2, 40)
            if QApplication.platformName() == 'windows':
                with patch.object(floated.window, 'grabMouse'):
                    QTest.mousePress(floated.window, Qt.LeftButton, pos=edge)
                    self.assertEqual(floated.window._resize.press[2], Qt.RightEdge)
                    QTest.mouseRelease(floated.window, Qt.LeftButton, pos=edge)
                self.assertIsNone(floated.window._resize.press)
                resize.assert_not_called()
            else:
                QTest.mouseClick(floated.window, Qt.LeftButton, pos=edge)
                resize.assert_called_once_with(Qt.RightEdge)
        floated.window.resize(original_size + QSize(10, 30))
        self.assertEqual(floated.window.size(), original_size + QSize(10, 30))
        floated.slot.findChild(QPushButton).click()
        self.assertFalse(panes.floating)
        self.assertIs(panel.parentWidget(), wall)
        self.assertIs(composer.widget.parentWidget(), panel.composer_bar)
        self.assertEqual(editor.text(), '未发送草稿')
        panel.float_button.click()
        self.assertEqual(panes.floating[panel].window.size(), original_size)
        wall._fullscreen_layout_pending = True
        panes.floating[panel].window.close()
        self.assertFalse(panes.floating[panel].window.isVisible())
        wall._fullscreen_layout_pending = False
        panes.finish_pending_returns()
        self.assertFalse(panes.floating)

        window.configure_wall_panes({1: source, 2: source})
        diagonal = panes.panels[2]
        diagonal.float_button.click()
        self.assertIs(composer.widget.parentWidget(), source.bottom)
        self.assertTrue(panes.panels[1].isVisible())
        panes.floating[diagonal].window.close()

    def test_drag_floating_tabs_preserves_history_and_original_slots(self):
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        first, second, third = wall.tiles[:3]
        window.configure_wall_panes({3: first})
        docked = panes.panels[3]
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            docked.float_button.click()
            panes.open_for_tile(second)
            panes.open_for_tile(third)
        grouped = panes.floating[docked].window
        incoming, last = [panel for panel in panes.floating if panel is not docked]
        source, extra = (panes.floating[panel].window for panel in (incoming, last))
        grouped.resize(430, 240)
        source.move(grouped.x() - 500, grouped.y())
        extra.move(grouped.x() - 500, grouped.y() - 350)
        self.app.processEvents()

        client = window._danmaku_clients['1001']
        for number in range(32):
            client.message.emit(dict(kind='danmaku', text=f'历史消息 {number}'))
        self.app.processEvents()
        scroll = docked.body.verticalScrollBar()
        self.assertGreater(scroll.maximum(), 90)
        scroll.setValue(64)
        docked.scroll_control.on_user_scroll()
        document = docked.body.document()
        with patch.object(window, '_sync_tile_playback') as playback:
            end = grouped.tabs.mapToGlobal(QPoint(grouped.tabs.width()-4, 14))
            self.drag_float_tab(source.tabs, 0, end, grouped, cancel=True)
            self.assertEqual(grouped.tabs.panels(), [docked])
            self.drag_float_tab(source.tabs, 0, end, grouped)
            self.app.processEvents()
            end = grouped.tabs.mapToGlobal(QPoint(grouped.tabs.width()-4, 14))
            self.drag_float_tab(extra.tabs, 0, end, grouped)
            playback.assert_not_called()
        self.assertEqual(panes.floating_windows(), (grouped,))
        self.assertEqual(grouped.tabs.panels(), [docked, incoming, last])
        self.assertIs(grouped.stack.currentWidget(), last)
        self.assertFalse(docked.isVisible())
        self.assertTrue(last.isVisible())
        client.message.emit(dict(kind='danmaku', text='后台标签仍接收'))
        QTest.mouseClick(grouped.tabs, Qt.LeftButton, pos=grouped.tabs.tabRect(0).center())
        self.app.processEvents()
        self.assertIs(docked.body.document(), document)
        self.assertEqual(docked._blocks[-1]['text'], '后台标签仍接收')
        self.assertEqual(scroll.value(), 64)
        self.assertIs(window._danmaku_clients['1001'], client)

        left = grouped.tabs.mapToGlobal(QPoint(2, 14))
        self.drag_float_tab(grouped.tabs, 2, left, grouped)
        self.assertEqual(grouped.tabs.panels(), [last, docked, incoming])
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            self.drag_float_tab(grouped.tabs, 0, grouped.frameGeometry().bottomLeft() + QPoint(20, 60))
        detached = panes.floating[last].window
        self.assertIsNot(detached, grouped)
        self.assertEqual(detached.tabs.panels(), [last])
        self.assertEqual(grouped.tabs.panels(), [docked, incoming])

        incoming.source_picker.choose(first)
        self.assertEqual(grouped.tabs.tabText(1), '主播 1')
        wall._fullscreen_layout_pending = True
        grouped.select_panel(docked)
        QTest.mouseClick(grouped.tabs.tabButton(0, QTabBar.RightSide), Qt.LeftButton)
        self.assertEqual(grouped.tabs.panels(), [incoming])
        self.assertTrue(grouped.isVisible())
        self.assertIn(docked, panes.floating)
        wall._fullscreen_layout_pending = False
        panes.finish_pending_returns()
        self.assertIs(panes.panels[3], docked)
        self.assertIs(docked.parentWidget(), wall)
        self.assertIs(panes.target(docked), first)
        panes.move_floating_tab(last, grouped, 1)
        grouped.close()
        self.assertFalse(panes.floating)
        self.app.processEvents()

    def test_crowded_floating_tabs_keep_selected_name_and_restore_other_labels(self):
        host = self.wall_window()
        panes = host.wall.pane_danmaku
        long_name = '很长的主播名字 & 试播版本'
        host.wall.tiles[-1].set_room({**host.wall.tiles[-1].room, 'uname': long_name})
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            for tile in host.wall.tiles:
                panes.open_for_tile(tile)
        first, *others = panes.floating
        floating = panes.floating[first].window
        for panel in others:
            panes.move_floating_tab(panel, floating, floating.tabs.count())
        floating.resize(360, 210)
        self.app.processEvents()
        tabs = floating.tabs
        self.assertTrue(tabs.tabText(tabs.currentIndex()).endswith('…'))
        self.assertEqual(tabs.tabToolTip(tabs.currentIndex()), long_name)
        self.assertEqual(tabs.accessibleTabName(tabs.currentIndex()), long_name)
        self.assertTrue(all(tabs.rect().contains(tabs.tabRect(index)) for index in range(tabs.count())))
        QTest.mouseClick(tabs, Qt.LeftButton, pos=tabs.tabRect(1).center())
        self.assertIs(floating.stack.currentWidget(), others[0])
        self.assertEqual(tabs.tabText(1), '主播 2')
        labelled = sum(bool(tabs.tabText(index)) for index in range(tabs.count()))
        floating.resize(449, 210)
        self.app.processEvents()
        self.assertGreater(sum(bool(tabs.tabText(index)) for index in range(tabs.count())), labelled)
        self.assertTrue(all(tabs.rect().contains(tabs.tabRect(index)) for index in range(tabs.count())))
        floating.resize(270, 210)
        self.app.processEvents()
        self.assertTrue(all(not tabs.tabText(index) and not tabs.tabIcon(index).isNull()
                            for index in range(tabs.count())))
        self.assertTrue(all(tabs.rect().contains(tabs.tabRect(index)) for index in range(tabs.count())))
        self.assertEqual(tabs.tabToolTip(1), '主播 2')
        self.assertEqual(tabs.accessibleTabName(1), '主播 2')
        self.assertIsNone(tabs.tabButton(tabs.currentIndex(), QTabBar.RightSide))
        QTest.mouseClick(tabs, Qt.LeftButton, pos=tabs.tabRect(0).center())
        self.assertIs(floating.stack.currentWidget(), first)
        floating.resize(640, 210)
        self.app.processEvents()
        self.assertTrue(all(tabs.tabText(index) for index in range(tabs.count())))
        self.assertIsInstance(tabs.tabButton(0, QTabBar.RightSide), NavigationButton)
        self.assertTrue(all(isinstance(button, NavigationButton)
                            for button in (floating.dock, floating.pin, floating.more)))

    def test_drag_floating_tab_into_an_empty_cell_only_moves_that_tab(self):
        host = self.wall_window()
        wall, panes = host.wall, host.wall.pane_danmaku
        first, second, occupied, vacant = wall.tiles
        vacant.set_room(None)
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(first)
            panes.open_for_tile(second)
        original, incoming = panes.floating
        floating = panes.floating[original].window
        panes.move_floating_tab(incoming, floating, 1)
        floating.move(-11500, -11300)
        floating.resize(420, 230)
        self.app.processEvents()
        document = incoming.body.document()
        client = host._danmaku_clients['1002']
        client.message.emit(dict(kind='danmaku', text='停回前的消息'))
        wall._fullscreen_layout_pending = True
        try:
            self.assertIsNone(floating.tabs._wall_point(host, vacant.mapToGlobal(vacant.rect().center())))
        finally:
            wall._fullscreen_layout_pending = False
        self.drag_float_tab(floating.tabs, 1, occupied.mapToGlobal(occupied.rect().center()), host,
                            highlight=occupied.geometry(), cancel=True)
        self.assertEqual(floating.tabs.panels(), [original, incoming])
        with patch.dict(host._pending_capture, {vacant: True}):
            self.assertFalse(panes.dock_floating_tab(incoming, vacant.geometry().center()))
        self.drag_float_tab(floating.tabs, 1, vacant.mapToGlobal(vacant.rect().center()), host,
                            highlight=vacant.geometry())
        self.assertEqual(floating.tabs.panels(), [original])
        self.assertIs(panes.panels[3], incoming)
        self.assertIs(incoming.parentWidget(), wall)
        self.assertIs(incoming.body.document(), document)
        self.assertIs(panes.target(incoming), second)
        self.assertEqual(incoming._blocks[-1]['text'], '停回前的消息')
        self.assertIs(host._danmaku_clients['1002'], client)
        self.assertEqual(occupied.room['room_id'], '1003')

    def test_dock_icon_can_replace_its_own_live_video_in_a_custom_grid(self):
        host = self.wall_window()
        wall, panes = host.wall, host.wall.pane_danmaku
        wall.set_layout('custom_grid9')
        tile = wall.tiles[0]
        for empty in wall.tiles[1:]:
            empty.set_room(None)
        wall.snap_grid.resize_tile(tile, 1)
        area = tile.geometry()
        self.assertGreater(area.width(), wall.snap_grid.drag_units()[0].width())
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(tile)
        panel, = panes.floating
        floating = panes.floating[panel].window
        document = panel.body.document()
        client = host._danmaku_clients['1001']
        point = tile.mapToGlobal(tile.rect().center())
        self.drag_float_tab(floating.tabs, 0, point, host)
        self.assertIn(panel, panes.floating)
        with patch.dict(host._pending_capture, {tile: True}):
            self.assertFalse(panes.dock_floating_tab(panel, area.center()))
        self.drag_float_tab(floating.tabs, 0, point, host, highlight=area)
        cell = panes.cell_for_tile(tile)
        self.assertIs(panes.panels[cell], panel)
        self.assertFalse(tile.isVisible())
        self.assertEqual(panel.geometry(), area)
        self.assertIs(panes.target(panel), tile)
        self.assertIs(panel.body.document(), document)
        self.assertIs(host._danmaku_clients['1001'], client)
        panes.request(cell, video=True)
        self.assertTrue(tile.isVisible())
        self.assertEqual(tile.room['room_id'], '1001')

    def test_floating_tab_can_move_from_a_reserved_slot_to_a_hidden_custom_grid_vacancy(self):
        host = self.wall_window()
        wall, panes = host.wall, host.wall.pane_danmaku
        wall.set_layout('custom_grid9')
        first = wall.tiles[0]
        for tile in wall.tiles[1:]:
            tile.set_room(None)
        # The two adjacent cells originally shared one chat and one return placeholder.
        host.configure_wall_panes({1: first, 2: first})
        panel, = panes.rendered()
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panel.float_button.click()
        floating = panes.floating[panel].window
        floating.move(-11500, -11300)
        self.app.processEvents()
        unit_rect = wall.snap_grid.drag_units()[-1]
        self.assertIsNotNone(wall.snap_grid.vacant_unit_at(unit_rect.center()))
        self.assertFalse(wall.tiles[8].isVisible())
        self.drag_float_tab(floating.tabs, 0, wall.mapToGlobal(unit_rect.center()), host, highlight=unit_rect)
        self.assertFalse(panes.floating)
        self.assertEqual(panes.bindings(), {8: first})
        self.assertIs(panes.panels[8], panel)
        self.assertEqual(panel.geometry(), unit_rect)
        self.assertIsNotNone(wall.snap_grid.vacant_unit_at(wall.snap_grid.drag_units()[1].center()))

    def test_float_resize_coalesces_edges_and_grip_and_commits_the_release(self):
        host = self.wall_window()
        panes = host.wall.pane_danmaku
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(host.wall.tiles[0])
        floating, = panes.floating_windows()
        floating.resize(360, 260)
        self.app.processEvents()
        if QApplication.platformName() != 'windows':
            from ddm.danmaku_float_resize import FloatResize
            floating._resize = FloatResize(floating)
        self.assertIs(floating._resize.parent(), floating)
        self.assertIsNone(floating._resize.press)
        self.assertFalse(floating._resize.frame.isActive())

        def pointer(target, kind, delta):
            point = start + delta
            button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
            buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
            self.app.sendEvent(target, QMouseEvent(kind, QPointF(target.mapFromGlobal(point)),
                                                     QPointF(point), button, buttons, Qt.NoModifier))

        floating.set_material({'danmaku_float_glass_enabled': True, 'danmaku_float_glass_opacity': 60})
        native = floating._native_glass
        with patch.object(floating, 'grabMouse'), patch.object(
                floating, '_suspend_drag_glass', wraps=floating._suspend_drag_glass) as suspend:
            for grip, delta in ((False, QPoint(36, 0)), (False, QPoint(0, 30)), (True, QPoint(36, 30))):
                original = floating.geometry()
                target = floating.grip if grip else floating
                pos = (target.rect().center() if grip else
                       QPoint(target.width() - 2, 60) if delta.x() else QPoint(50, target.height() - 2))
                start = target.mapToGlobal(pos)
                suspend.reset_mock()
                pointer(target, QEvent.MouseButtonPress, QPoint())
                for step in range(1, 5):
                    pointer(target, QEvent.MouseMove, delta * step)
                self.assertEqual(floating.geometry(), original)
                suspend.assert_called_once_with(True)
                self.assertFalse(floating._native_glass)
                if native:
                    import ctypes
                    from ctypes import wintypes
                    bounds = wintypes.RECT()
                    self.assertEqual(ctypes.windll.user32.GetWindowRgnBox(
                        wintypes.HWND(int(floating.winId())), ctypes.byref(bounds)), 0)
                QTest.qWait(45)
                self.assertEqual(floating.geometry(), original.adjusted(0, 0, delta.x() * 4, delta.y() * 4))
                pointer(target, QEvent.MouseMove, delta * 2)
                pointer(target, QEvent.MouseButtonRelease, delta)
                QTest.qWait(30)
                self.assertEqual(floating.geometry(), original.adjusted(0, 0, delta.x(), delta.y()))
                self.assertEqual([entry.args for entry in suspend.call_args_list], [(True,), (False,)])
                self.assertEqual(floating._native_glass, native)
                self.assertFalse(floating._glass_suspended)

            original = floating.geometry()
            start = floating.mapToGlobal(QPoint(2, 2))
            pointer(floating, QEvent.MouseButtonPress, QPoint())
            pointer(floating, QEvent.MouseMove, QPoint(500, 500))
            QTest.qWait(45)
            self.assertEqual(floating.geometry().bottomRight(), original.bottomRight())
            self.assertEqual(floating.size(), floating.minimumSize())
            QTest.keyClick(floating, Qt.Key_Escape)
            self.assertEqual(floating.geometry(), original)
            self.assertIsNot(QWidget.mouseGrabber(), floating)
            suspend.assert_called_with(False)

            pointer(floating, QEvent.MouseButtonPress, QPoint())
            pointer(floating, QEvent.MouseMove, QPoint(32, 15))
            self.app.sendEvent(floating, QEvent(QEvent.WindowDeactivate))
            QTest.qWait(30)
            self.assertEqual(floating.geometry(), original)
            self.assertIsNot(QWidget.mouseGrabber(), floating)
            suspend.assert_called_with(False)

    def test_floating_window_starts_drag_only_from_its_own_controls(self):
        host = self.wall_window()
        tile = host.wall.tiles[0]
        panes = host.wall.pane_danmaku
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(tile)
        panel, = panes.floating
        floating = panes.floating[panel].window
        original_position = floating.pos()
        with patch.object(floating, 'start_move', return_value=True) as start:
            for widget in (host, tile.video):
                with self.subTest(widget=type(widget).__name__):
                    start.reset_mock()
                    QTest.mouseClick(widget, Qt.LeftButton, pos=widget.rect().center())
                    start.assert_not_called()
                    self.assertEqual(floating.pos(), original_position)

            for widget, independent in ((floating.move_handle, True), (panel.title, False)):
                start.reset_mock()
                point = widget.rect().center()
                QTest.mouseClick(widget, Qt.LeftButton, pos=point)
                start.assert_called_once_with(widget.mapToGlobal(point), independent=independent)

    def test_touching_floats_follow_each_pointer_sample_and_independent_handle_detaches(self):
        host = self.wall_window()
        panes = host.wall.pane_danmaku
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            for tile in host.wall.tiles:
                panes.open_for_tile(tile)
        first, second, third, detached = panes.floating_windows()
        area = QRect(-12000, -11500, 1600, 1200)
        offsets = [QPoint(100, 140), QPoint(340, 140), QPoint(580, 140), QPoint(580, 420)]
        for floating, offset in zip(panes.floating_windows(), offsets):
            floating.resize(240, 180)
            floating.move(area.topLeft() + offset)
        stationary = detached.pos()
        with patch.object(QApplication, 'screenAt', return_value=Mock(availableGeometry=lambda: area)), \
                patch.object(second.windowHandle(), 'startSystemMove', return_value=True):
            start = first.mapToGlobal(QPoint(50, 10))
            self.assertTrue(first.start_move(start))
            if QApplication.platformName() == 'windows':
                self.assertEqual([w._glass_suspended for w in (first, second, third, detached)],
                                 [True, True, True, False])
            point = start + QPoint(40, -134)
            self.app.sendEvent(first, QMouseEvent(QEvent.MouseMove, QPointF(), QPointF(point),
                                                 Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
            self.assertFalse(first._move_frame.isActive())
            self.assertEqual(second.pos(), first.pos() + QPoint(240, 0))
            self.assertEqual(third.pos(), first.pos() + QPoint(480, 0))
            self.assertEqual(detached.pos(), stationary)
            self.app.sendEvent(first, QMouseEvent(QEvent.MouseButtonRelease, QPointF(), QPointF(point),
                                                 Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
            self.assertEqual(first.y(), area.top())
            self.assertEqual(second.y(), area.top())
            self.assertEqual(third.y(), area.top())

            starts = [item.pos() for item in (first, second, third)]
            self.assertTrue(second.start_move(second.mapToGlobal(QPoint(50, 10))))
            second._move_group(QPoint(0, 45))
            self.assertEqual(first.pos(), starts[0] + QPoint(0, 45))
            QTest.keyClick(second, Qt.Key_Escape)
            self.assertEqual([item.pos() for item in (first, second, third)], starts)
            self.assertFalse(any(w._glass_suspended for w in (first, second, third)))

            QTest.mousePress(second.move_handle, Qt.LeftButton)
            self.assertFalse(second._drag_snapping)
            second.move(starts[1] + QPoint(0, 6))
            second._finish_move()
            QTest.mouseRelease(second.move_handle, Qt.LeftButton)
            self.assertEqual(second.pos(), starts[1] + QPoint(0, 6))
            self.assertEqual((first.pos(), third.pos()), (starts[0], starts[2]))

    @unittest.skipUnless(NATIVE and os.environ.get('DDM_CHECK_FLOAT_COMPOSITION') == '1',
                         'requires an interactive Windows desktop for compositor sampling')
    def test_float_glass_does_not_blur_the_background_outside_its_corners(self):
        from PySide6.QtGui import QPainter
        from types import SimpleNamespace

        class Stripes(QWidget):
            def paintEvent(self, event):
                painter = QPainter(self)
                painter.fillRect(self.rect(), Qt.black)
                for x in range(0, self.width(), 6):
                    painter.fillRect(x, 0, 3, self.height(), Qt.white)

        screen = self.app.primaryScreen()
        area = screen.availableGeometry()
        pad = Stripes(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.addCleanup(pad.close)
        pad.setAttribute(Qt.WA_ShowWithoutActivating)
        pad.setGeometry(area.right() - 279, area.bottom() - 205, 260, 182)
        pad.show()
        pad.settings = {'danmaku_float_glass_enabled': True, 'danmaku_float_glass_opacity': 45}
        floating = DanmakuFloatWindow(pad, SimpleNamespace(), pad.geometry().adjusted(20, 20, -20, -20))
        self.addCleanup(floating.close)
        floating.setAttribute(Qt.WA_ShowWithoutActivating)
        floating.show()

        def sample():
            QTest.qWait(100)
            image = screen.grabWindow(0, *floating.geometry().getRect()).toImage()
            self.assertFalse(image.isNull())
            corners = [image.pixelColor(x, y).red() for x in (0, image.width() - 1)
                       for y in (0, image.height() - 1)]
            center = [image.pixelColor(image.width() // 2 + x, image.height() // 2).red() for x in range(24)]
            return corners, max(center) - min(center)

        if not floating._native_glass:
            self.skipTest('native blur unavailable')
        before = sample()
        floating._suspend_drag_glass(True)
        during = sample()
        floating._suspend_drag_glass(False)
        after = sample()
        self.assertGreater(during[1], 80)
        for corners, contrast in (before, after):
            self.assertLess(contrast, 30, 'Interior should be blurred')
            for actual, plain in zip(corners, during[0]):
                self.assertAlmostEqual(actual, plain, delta=20, msg='Blur leaked outside the rounded frame')

    def test_floating_window_snaps_on_release_and_independent_move_skips_snapping(self):
        area = QRect(-1200, -600, 1200, 570)
        other = QRect(-800, -450, 260, 230)
        frame = QRect(-531, -420, 240, 200)
        self.assertEqual(snapped_position(frame, area, [other]),
                         (QPoint(-540, -450), Qt.LeftEdge | Qt.TopEdge))
        self.assertEqual(snapped_position(frame.translated(0, 215), area, [other]),
                         (QPoint(-531, -205), Qt.Edge(0)))
        corner = QRect(-1194, -595, 240, 200)
        self.assertEqual(snapped_position(corner, area, []), (area.topLeft(), Qt.LeftEdge | Qt.TopEdge))

        peer = QRect(-800, -400, 240, 160)
        with self.subTest(alignment='same row'):
            self.assertEqual(snapped_position(QRect(-553, -368, 240, 160), area, [peer]),
                             (QPoint(-560, -400), Qt.LeftEdge | Qt.TopEdge))
        with self.subTest(alignment='same column'):
            self.assertEqual(snapped_position(QRect(-772, -233, 240, 160), area, [peer]),
                             (QPoint(-800, -240), Qt.TopEdge | Qt.LeftEdge))
        with self.subTest(alignment='moving a connected group'):
            companion = QRect(-553, -368, 240, 160)
            lead = companion.translated(companion.width(), 0)
            self.assertEqual(snapped_position(lead, area, [peer], companions=[companion]),
                             (QPoint(-320, -400), Qt.LeftEdge | Qt.TopEdge))
        with self.subTest(alignment='avoid overlapping another window'):
            obstacle = QRect(-500, -435, 100, 50)
            self.assertEqual(snapped_position(QRect(-553, -368, 240, 160), area, [peer, obstacle]),
                             (QPoint(-560, -368), Qt.LeftEdge))
        with self.subTest(alignment='keep the group within the screen'):
            screen_peer = QRect(-800, -595, 240, 150)
            frame = QRect(-553, -556, 240, 240)
            above = frame.translated(0, -20).adjusted(0, 0, 0, -220)
            self.assertEqual(snapped_position(frame, area, [screen_peer], companions=[above]),
                             (QPoint(-560, -556), Qt.LeftEdge))

        window = self.wall_window()
        panes = window.wall.pane_danmaku
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(window.wall.tiles[0])
        floating, = panes.floating_windows()
        with patch.object(floating.windowHandle(), 'startSystemMove', return_value=True), \
                patch.object(floating, '_snap_candidate', side_effect=lambda: snapped_position(
                    floating.frameGeometry(), area, [])):
            floating.move(area.topLeft() + QPoint(25, 30))
            self.assertTrue(floating.start_move(corner.topLeft()))
            floating.move(corner.topLeft())
            floating._flush_move()
            self.assertEqual(floating._snap_edges, Qt.LeftEdge | Qt.TopEdge)
            if NATIVE:
                import ctypes
                from ctypes import wintypes
                send_message = ctypes.windll.user32.SendMessageW
                send_message.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
                send_message(int(floating.winId()), 0x0232, 0, 0)  # WM_EXITSIZEMOVE
                self.app.processEvents()
            else:
                floating._finish_move()
            self.assertEqual(floating.pos(), area.topLeft())
            self.assertFalse(floating._snap_edges)
            self.assertTrue(floating.start_move(corner.topLeft(), independent=True))
            floating.move(corner.topLeft())
            floating._finish_move()
            self.assertEqual(floating.pos(), corner.topLeft())

        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(window.wall.tiles[1])
        _, neighbor = panes.floating_windows()
        neighbor.setGeometry(peer)
        floating.setGeometry(QRect(-520, -350, 240, 160))
        with patch.object(QApplication, 'screenAt', return_value=Mock(availableGeometry=lambda: area)), \
                patch.object(floating.windowHandle(), 'startSystemMove', return_value=True):
            self.assertTrue(floating.start_move(floating.pos()))
            floating.move(-553, -368)
            floating._finish_move()
        self.assertEqual(floating.pos(), QPoint(-560, -400))
        self.assertEqual(neighbor.geometry(), peer)

    def test_active_float_keeps_playback_shortcuts_targeted_at_hovered_tile(self):
        host = self.wall_window()
        source, target = host.wall.tiles[:2]
        panes = host.wall.pane_danmaku
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(source)
        floating, = panes.floating_windows()
        panel, = floating.tabs.panels()
        self.app.setActiveWindow(floating)
        panel.body.setFocus()
        self.assertTrue(floating.isActiveWindow())
        original_mute = target.muted
        original_source_mute = source.muted
        point = target.video.mapToGlobal(target.video.rect().center())
        with patch('ddm.app_shortcuts.QCursor.pos', return_value=point), \
                patch('ddm.app_shortcuts.widget_at', return_value=target.video) as hit:
            QTest.keyClick(panel.body, Qt.Key_M)
            self.assertNotEqual(target.muted, original_mute)
            self.assertEqual(source.muted, original_source_mute)
            self.assertTrue(floating.isActiveWindow())

            host.shortcuts['mute'] = 'Ctrl+K, Ctrl+M'
            host._refresh_shortcuts()
            QTest.keyClick(panel.body, Qt.Key_M)
            self.assertNotEqual(target.muted, original_mute)
            QTest.keyClick(panel.body, Qt.Key_K, Qt.ControlModifier)
            QTest.keyClick(panel.body, Qt.Key_M, Qt.ControlModifier)
            self.assertEqual(target.muted, original_mute)

            hit.return_value = panel.body
            QTest.keyClick(panel.body, Qt.Key_K, Qt.ControlModifier)
            QTest.keyClick(panel.body, Qt.Key_M, Qt.ControlModifier)
            self.assertEqual(target.muted, original_mute)
            hit.return_value = None
            QTest.keyClick(panel.body, Qt.Key_K, Qt.ControlModifier)
            QTest.keyClick(panel.body, Qt.Key_M, Qt.ControlModifier)
            self.assertEqual(target.muted, original_mute)
            hit.return_value = target.video
            close_target = QSignalSpy(target.closeRequested)
            close_source = QSignalSpy(source.closeRequested)
            target.closeRequested.disconnect(host._on_close_tile)
            try:
                QTest.keyClick(panel.body, Qt.Key_Delete)
                self.assertEqual(close_target.count(), 1)
                self.assertEqual(close_target.at(0)[0]['room_id'], target.room['room_id'])
                self.assertEqual(close_source.count(), 0)
            finally:
                target.closeRequested.connect(host._on_close_tile)
            self.assertEqual(floating.tabs.panels(), [panel])

            hit.return_value = target.bottom
            with patch.object(host, '_handle_shortcut', return_value=True) as handle:
                for key in (Qt.Key_F, Qt.Key_R, Qt.Key_B, Qt.Key_Return):
                    QTest.keyClick(panel.body, key)
                self.assertEqual([item.args[0] for item in handle.call_args_list], [
                    host.shortcuts[key] for key in ('focus', 'record', 'video_danmaku', 'danmaku_input')])
            hit.return_value = target.video
            host.shortcuts['mute'] = 'M'
            host._refresh_shortcuts()
            editor = QLineEdit(floating)
            editor.show()
            editor.setFocus()
            QTest.keyClick(editor, Qt.Key_M)
            self.assertEqual(editor.text(), 'm')
            self.assertEqual(target.muted, original_mute)

            editor.hide()
            hit.return_value = panel.body
            host.shortcuts['mute'] = 'Right'
            host._refresh_shortcuts()
            panel.font_slider.setFocus()
            original_size = panel.font_slider.value()
            QTest.keyClick(panel.font_slider, Qt.Key_Right)
            self.assertEqual(panel.font_slider.value(), original_size + 1)
            self.assertEqual(target.muted, original_mute)

    def test_delete_closes_only_the_selected_float_tab_and_respects_editing_and_remapping(self):
        host = self.wall_window()
        panes = host.wall.pane_danmaku
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            for tile in host.wall.tiles[:2]:
                panes.open_for_tile(tile)
        first, second = panes.floating
        floating = panes.floating[first].window
        panes.move_floating_tab(second, floating, 1)
        self.app.setActiveWindow(floating)
        editor = QLineEdit(floating)
        editor.setText('ab')
        editor.setCursorPosition(0)
        editor.show()
        editor.setFocus()
        QTest.keyClick(editor, Qt.Key_Delete)
        self.assertEqual(editor.text(), 'b')
        self.assertEqual(floating.tabs.panels(), [first, second])
        editor.hide()
        second.body.setFocus()
        QTest.keyClick(second.body, Qt.Key_Delete)
        self.assertEqual(floating.tabs.panels(), [first])
        self.assertFalse(second in panes.floating)

        host.shortcuts['close_tile'] = 'Ctrl+K'
        host._refresh_shortcuts()
        first.body.setFocus()
        QTest.keyClick(first.body, Qt.Key_Delete)
        self.assertEqual(floating.tabs.panels(), [first])
        with patch('ddm.app_shortcuts.widget_at', return_value=first.body):
            self.assertTrue(host._handle_shortcut('Ctrl+K'))
        self.assertFalse(panes.floating)

    def test_float_stays_translucent_during_native_move_and_resize(self):
        if QApplication.platformName() != 'windows':
            self.skipTest('requires native Windows move/resize messages')
        import ctypes
        host = self.wall_window()
        panes = host.wall.pane_danmaku
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(host.wall.tiles[0])
        floating, = panes.floating_windows()
        handle = ctypes.c_void_p(int(floating.winId()))
        def message(kind):
            ctypes.windll.user32.SendMessageW(handle, kind, 0, 0)
        def alpha():
            image = floating.grab().toImage()
            return image.pixelColor(QPoint(4, 42) * image.devicePixelRatio()).alpha()
        with patch('ddm.danmaku_float_window.apply_blur', side_effect=lambda _, on: on) as blur:
            floating.set_material({'danmaku_float_glass_enabled': True, 'danmaku_float_glass_opacity': 60})
            if not floating._native_glass:
                self.skipTest('requires native glass support')
            self.assertEqual(alpha(), 153)
            blur.reset_mock()
            message(0x0231)
            floating.resize(floating.width(), floating.height() + 30)
            message(0x0231)
            self.assertEqual(alpha(), 153)
            self.assertTrue(floating._glass_suspended)
            blur.assert_called_once_with(floating, False)
            message(0x0232)
            self.assertEqual(alpha(), 153)
            self.assertTrue(floating._native_glass)
            message(0x0231)
            floating.set_material({'danmaku_float_glass_enabled': False})
            message(0x0232)
            self.assertFalse(floating._native_glass)
            self.assertEqual(alpha(), 255)

    def test_float_glass_falls_back_to_translucent_client_corners(self):
        host = self.wall_window()
        panes = host.wall.pane_danmaku
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(host.wall.tiles[0])
        floating, = panes.floating_windows()
        for supported in (False, True):
            with self.subTest(corners=supported), patch('ddm.danmaku_float_window.blur_available', return_value=True), \
                    patch('ddm.danmaku_float_window.set_window_corners',
                          side_effect=lambda _, enabled: supported and enabled) as corners, \
                    patch('ddm.danmaku_float_window.apply_blur', return_value=False) as blur:
                floating.set_material({'danmaku_float_glass_enabled': True, 'danmaku_float_glass_opacity': 60})
                if supported:
                    blur.assert_called_once_with(floating, True)
                    corners.assert_called_with(floating, False)
                else:
                    blur.assert_not_called()
                self.assertFalse(floating._native_glass)
                self.assertFalse(floating._native_corners)
                image = floating.grab().toImage()
                self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
                self.assertEqual(image.pixelColor(QPoint(4, 42) * image.devicePixelRatio()).alpha(), 153)
                floating.set_material({'danmaku_float_glass_enabled': False})

    def test_float_glass_settings_update_the_background_without_tinting_foreground(self):
        host = self.wall_window()
        panes = host.wall.pane_danmaku
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(host.wall.tiles[0])
        floating, = panes.floating_windows()
        handle = int(floating.winId())
        point = floating.rect().center() + QPoint(0, 35)
        outer = QPoint(4, 42)

        def pixel(image, at):
            return image.pixelColor(at * image.devicePixelRatio())

        self.app.processEvents()
        self.assertEqual(pixel(floating.grab().toImage(), point).alpha(), 255)
        dialog = host._create_settings_dialog()
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.auto_save.stop)
        page = dialog.danmaku_page
        self.assertFalse(page.float_glass.isChecked())
        self.assertFalse(page.float_glass_opacity.isEnabled())
        dialog.auto_save.start()
        with patch.object(config, 'save') as save:
            page.float_glass.click()
            page.float_glass_opacity.setValue(60)
            self.assertTrue(dialog.auto_save.flush())
            saved = save.call_args.args[0]['settings']
            self.assertTrue(saved['danmaku_float_glass_enabled'])
            self.assertEqual(saved['danmaku_float_glass_opacity'], 60)
        self.app.processEvents()
        self.assertTrue(floating.property('danmakuFloatGlass'))
        panel = floating.stack.currentWidget()
        panel.body.setHtml('<span style="color:white; font-size:24px">████</span>')
        self.addCleanup(theme.apply, 'dark')
        self.addCleanup(theme.set_skin_active, False)
        theme.set_skin_active(True)
        for mode in ('light', 'dark'):
            theme.apply(mode)
            self.app.processEvents()
            image = floating.grab().toImage()
            self.assertEqual(pixel(image, outer).alpha(), 153)
            self.assertAlmostEqual(pixel(image, point).alpha(), 183, delta=1)
            self.assertAlmostEqual(pixel(image, QPoint(4, point.y())).alpha(), 183, delta=1,
                                   msg='The text scrim should reach the rounded shell without a side seam')
            body_top = panel.body.viewport().mapTo(floating, QPoint()).y()
            scrim_top = QPoint(floating.width() - 45, body_top)
            self.assertLess(pixel(image, scrim_top + QPoint(0, 2)).alpha(),
                            pixel(image, scrim_top + QPoint(0, 14)).alpha(),
                            'The text scrim should fade in below the header')
            if floating._native_corners:
                # QWidget.grab() precedes the compositor: the tint must reach the DWM edge.
                self.assertEqual(image.pixelColor(0, 0).alpha(), 153)
                self.assertAlmostEqual(image.pixelColor(0, image.height() - 1).alpha(), 183, delta=1)
            else:
                for x in (0, image.width() - 1):
                    for y in (0, image.height() - 1):
                        self.assertEqual(image.pixelColor(x, y).alpha(), 0, (x, y))
                self.assertTrue(any(0 < image.pixelColor(x, y).alpha() < 153
                                    for x in range(1, 14) for y in range(1, 14)))
        self.assertFalse(panel.body.viewport().autoFillBackground())
        floating.set_material({**saved, 'danmaku_float_glass_opacity': 18})
        self.app.processEvents()
        dimmer = floating.grab().toImage()
        self.assertAlmostEqual(pixel(dimmer, point).alpha(), 108, delta=1)
        self.assertLess(pixel(dimmer, outer).alpha(), pixel(image, outer).alpha())
        text = panel.body.viewport().mapTo(floating, QPoint(8, 8))
        self.assertTrue(any(pixel(dimmer, text + QPoint(x, y)) == QColor('white')
                            for x in range(80) for y in range(28)), 'Text should stay opaque')
        self.assertEqual(floating.windowOpacity(), 1.0)
        self.assertEqual(int(floating.winId()), handle)
        if floating._native_corners:
            import ctypes
            from ctypes import wintypes
            self.assertTrue(floating._native_glass)
            self.assertTrue(floating.mask().isEmpty())
            floating.resize(floating.width() + 17, floating.height() + 13)
            self.app.processEvents()
            preference = wintypes.DWORD()
            result = ctypes.windll.dwmapi.DwmGetWindowAttribute(
                wintypes.HWND(handle), 33, ctypes.byref(preference), ctypes.sizeof(preference))
            self.assertEqual((result, preference.value), (0, 2))
            self.assertEqual(ctypes.windll.user32.GetWindowRgnBox(
                wintypes.HWND(handle), ctypes.byref(wintypes.RECT())), 0)
        grip = floating.grip
        self.assertIs(floating.childAt(grip.geometry().center()), grip)
        grip.hide()
        without_grip = floating.grab(grip.geometry()).toImage()
        grip.show()
        self.assertEqual(floating.grab(grip.geometry()).toImage(), without_grip)
        with patch.object(config, 'save'):
            page.reset()
            self.assertTrue(dialog.auto_save.flush())
        self.assertFalse(floating.property('danmakuFloatGlass'))
        self.assertEqual(page.float_glass_opacity.value(), 75)
        self.assertFalse(panel.property('customControlSurface'))
        self.assertFalse(floating._native_glass)
        self.assertFalse(floating._native_corners)
        self.assertEqual(floating.grab().toImage().pixelColor(0, 0).alpha(), 0)

    def test_unpainted_float_grip_still_resizes(self):
        host = self.wall_window()
        panes = host.wall.pane_danmaku
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(host.wall.tiles[0])
        floating, = panes.floating_windows()
        floating.resize(360, 480)
        self.app.processEvents()
        grip = floating.grip
        start = grip.mapToGlobal(grip.rect().center())
        for kind, button, buttons, delta in (
                (QEvent.MouseButtonPress, Qt.LeftButton, Qt.LeftButton, QPoint()),
                (QEvent.MouseMove, Qt.NoButton, Qt.LeftButton, QPoint(32, 24)),
                (QEvent.MouseButtonRelease, Qt.LeftButton, Qt.NoButton, QPoint(32, 24))):
            point = start + delta
            self.app.sendEvent(grip, QMouseEvent(kind, QPointF(grip.mapFromGlobal(point)),
                                                 QPointF(point), button, buttons, Qt.NoModifier))
        self.assertEqual(floating.size(), QSize(392, 504))

    def test_reuse_float_cell_only_reclaims_an_empty_video_slot(self):
        window = self.wall_window()
        window.settings['danmaku_float_reuse_cell'] = True
        wall, panes = window.wall, window.wall.pane_danmaku
        source, other, _third, slot = wall.tiles[:4]
        slot.set_room(None)
        window.configure_wall_panes({3: source})
        panel = panes.panels[3]
        panel.float_button.click()
        self.assertTrue(slot.isVisible())
        self.assertFalse(panes.bindings())
        self.assertIs(panes.target(panel), source)
        self.assertIs(wall._preset_widgets()[3], slot)
        panel.source_picker.choose(other)
        self.assertIs(panes.target(panel), other)
        panes.floating[panel].window.close()
        self.assertIs(panes.panels[3], panel)
        self.assertIs(panes.target(panel), other)

        panel.float_button.click()
        room = dict(room_id='7001', uname='新直播', live=True)
        with patch.object(window, '_room_dict', return_value=room), patch.object(window, 'start_tile'):
            slot.roomDropped.emit('7001')
        with patch.object(window, '_sync_tile_playback') as playback:
            panes.floating[panel].window.close()
            playback.assert_not_called()
        self.assertFalse(panes.bindings())
        self.assertTrue(slot.isVisible())
        self.assertEqual(slot.room['room_id'], '7001')
        self.assertFalse(panel.isVisible())

    def test_fullscreen_context_menu_places_new_float_at_right_click(self):
        window = self.wall_window()
        wall = window.wall
        tile = wall.tiles[0]
        panes = wall.pane_danmaku
        available = window.screen().availableGeometry()

        class OpenChatMenu(QMenu):
            def exec(self, _position):
                next(action for action in self.actions() if action.data() == 'danmaku_float').trigger()

        for fullscreen, clicks_at_edge in ((False, False), (True, False), (True, True)):
            with self.subTest(fullscreen=fullscreen, clicks_at_edge=clicks_at_edge):
                wall.set_fullscreen_tile(tile if fullscreen else None)
                clicked = available.bottomRight() if clicks_at_edge else available.topLeft() + QPoint(30, 40)
                event = QContextMenuEvent(QContextMenuEvent.Mouse, tile.mapFromGlobal(clicked), clicked)
                with patch('ddm.tile_widgets.QMenu', OpenChatMenu), patch.object(DanmakuFloatWindow, 'show'):
                    tile.contextMenuEvent(event)
                floating, = panes.floating_windows()
                try:
                    self.assertEqual(floating.pin.isChecked(), fullscreen)
                    self.assertTrue(available.contains(floating.geometry()))
                    if clicks_at_edge:
                        self.assertEqual(floating.geometry().bottomRight(), clicked)
                    elif fullscreen:
                        self.assertEqual(floating.pos(), clicked)
                    else:
                        self.assertNotEqual(floating.pos(), clicked)
                finally:
                    panes.return_floating(floating.tabs.panels()[0])

    def test_fullscreen_float_can_change_room_without_syncing_wall_playback(self):
        window = self.wall_window()
        window.setAttribute(Qt.WA_ShowWithoutActivating)
        wall, panes = window.wall, window.wall.pane_danmaku
        source, other = wall.tiles[:2]
        window.configure_wall_panes({3: source})
        panel = panes.panels[3]
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panel.float_button.click()
        floated = panes.floating[panel]
        enter = window._fullscreen_presentation.enter
        with patch.object(window._fullscreen_presentation, 'enter',
                          side_effect=lambda tile: enter(tile, FULLSCREEN_RECT)):
            window._on_fullscreen(source)
        self.app.processEvents()
        try:
            self.assertTrue(floated.slot.isHidden())
            self.assertTrue(other.isHidden())
            picker = panel.source_picker
            with patch('ddm.motion.enabled', return_value=False), \
                    patch.object(window, '_sync_tile_playback') as playback:
                QTest.mouseClick(picker.anchor, Qt.LeftButton)
                self.assertTrue(picker.expanded)
                QTest.mouseClick(picker.buttons[other], Qt.LeftButton)
                playback.assert_not_called()
            self.assertFalse(picker.expanded)
            self.assertIs(panes.target(panel), other)
            self.assertEqual(panel._linked_room_id, '1002')
            window._danmaku_clients['1002'].message.emit(dict(kind='danmaku', text='换源成功'))
            self.assertEqual(panel._blocks[-1]['text'], '换源成功')
            self.assertTrue(floated.slot.isHidden())
            self.assertTrue(other.isHidden())
            self.assertIs(wall.fullscreen_tile, source)
        finally:
            window._exit_fullscreen()
        self.assertIs(panes.target(panel), other)
        floated.window.close()
        self.app.processEvents()
        self.assertIs(panes.target(panes.panels[3]), other)

    def test_close_can_keep_the_empty_video_cells_created_by_a_merged_float(self):
        window = self.wall_window()
        window.settings.update(danmaku_float_reuse_cell=True, danmaku_float_keep_video_slots=True)
        wall, panes = window.wall, window.wall.pane_danmaku
        source, _other, *slots = wall.tiles[:4]
        for tile in slots:
            tile.set_room(None)
        window.configure_wall_panes({2: source, 3: source})
        panel, = panes.rendered()
        panel.float_button.click()
        self.assertTrue(all(tile.isVisible() for tile in slots))
        panel.float_button.click()
        self.assertFalse(panes.floating)
        self.assertFalse(panes.bindings())
        self.assertFalse(panel.isVisible())
        self.assertEqual([wall._preset_widgets()[index] for index in (2, 3)], slots)
        self.assertTrue(all(tile.isVisible() and not tile.room.get('room_id') for tile in slots))

    def test_video_menu_reuses_the_linked_panel_and_raises_an_open_float(self):
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        source = wall.tiles[0]
        window.configure_wall_panes({3: source})
        panel = panes.panels[3]
        menu = source.build_menu()
        self.addCleanup(menu.deleteLater)
        action = next(action for action in menu.actions() if action.data() == 'danmaku_float')
        action.trigger()
        floated = panes.floating[panel]
        action.trigger()
        self.assertEqual(list(panes.floating), [panel])
        self.assertIs(panes.floating[panel], floated)
        self.assertTrue(floated.window.isVisible())
        floated.window.close()
        self.assertIs(panes.panels[3], panel)
        self.assertTrue(panel.isVisible())

    def test_video_menu_opens_and_closes_without_creating_a_wall_slot(self):
        window = self.wall_window()
        window.settings['danmaku_float_reuse_cell'] = True
        wall, panes = window.wall, window.wall.pane_danmaku
        other, source = wall.tiles[:2]
        window.configure_wall_panes({3: other})
        docked = panes.panels[3]
        before = panes.state()
        menu = source.build_menu()
        self.addCleanup(menu.deleteLater)
        action = next(action for action in menu.actions() if action.text() == '打开弹幕浮窗')
        with patch.object(window, '_sync_tile_playback') as playback:
            action.trigger()
            playback.assert_not_called()
        panel, = panes.floating
        self.assertIs(panes.target(panel), source)
        self.assertTrue(docked.isVisible() and source.isVisible())
        self.assertIs(panes.panels[3], docked)
        self.assertIsNone(panes.floating[panel].slot)
        client = window._danmaku_clients[source.room['room_id']]
        client.message.emit(dict(kind='danmaku', text='来自右键选中的直播'))
        self.assertIn('来自右键选中的直播', panel.body.toPlainText())
        self.assertNotIn('来自右键选中的直播', docked.body.toPlainText())
        with patch.object(window, '_sync_tile_playback') as playback:
            panel.float_button.click()
            playback.assert_not_called()
        self.assertFalse(panes.floating)
        self.assertNotIn(panel, panes.all_panels())
        self.assertFalse(panel.isVisible())
        self.assertEqual(panes.state(), before)
        self.assertTrue(source.isVisible())

    def test_wall_quick_settings_apply_to_visible_rooms_and_use_existing_float_lifecycle(self):
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        first, second, locked, hidden = wall.tiles[:4]
        second.set_room(dict(room_id='douyin:3001', uname='竖屏', volume=30, muted=True, live=True))
        window.configure_wall_panes({3: first})
        first.set_quality_options([{'qn': 20000, 'desc': '4K'}, {'qn': 15000, 'desc': '2K'},
                                   {'qn': 400, 'desc': '蓝光 1080P'}, {'qn': 250, 'desc': '超清 720P'}])
        second.set_quality_options([{'qn': 23, 'desc': '720x1280 · 60fps'}, {'qn': 88, 'desc': '540x960'}])
        locked.quality_locked = True
        first.danmaku_button.setChecked(True)
        second.danmaku_button.setChecked(False)
        locked.room['supports_live_danmaku'] = False
        locked.danmaku_button.setChecked(False)
        hidden.danmaku_button.setChecked(True)
        original_locked, original_hidden = locked.quality, (hidden.quality, hidden.volume)
        controls = window.wall_quick_settings
        self.assertIsNone(controls.menu)
        window.sidebar.wall_settings_button.click()
        menu = controls.menu
        self.assertTrue(menu.isVisible())
        self.assertNotIn('无边界布局', {label.text() for label in menu.findChildren(QLabel)})
        self.assertEqual(menu.volume_value.text(), '混合')
        self.assertEqual(menu.quality.currentText(), '选择画质')

        menu.volume.setValue(63)
        self.assertEqual([tile.volume for tile in (first, second, locked)], [63] * 3)
        self.assertFalse(second.muted)
        second.set_muted(True)
        menu.volume.sliderReleased.emit()
        self.assertFalse(second.muted)
        second.set_muted(True)
        menu.volume.setValue(0)
        self.assertTrue(second.muted)
        self.assertEqual([tile.volume for tile in (first, second, locked)], [0] * 3)
        self.assertEqual(hidden.volume, original_hidden[1])

        self.assertGreaterEqual(menu.quality.findData(2160), 0)
        index = menu.quality.findData(1440)
        self.assertGreaterEqual(index, 0)
        with patch.object(window, 'start_tile') as start:
            menu.quality.setCurrentIndex(index)
            menu.quality.activated.emit(index)
        self.assertEqual([call.args[0] for call in start.call_args_list], [first, second])
        self.assertEqual([call.kwargs['wall_quality'].tiers for call in start.call_args_list],
                         [(15000, 400, 250), (23, 88)])
        self.assertEqual((locked.quality, hidden.quality), (original_locked, original_hidden[0]))
        self.assertIn('保留当前画质', menu.status.text())

        self.assertIn('部分开启', menu.danmaku_label.text())
        with patch.object(window, '_on_video_danmaku_changed', wraps=window._on_video_danmaku_changed) as changed:
            menu.danmaku.click()
            changed.assert_called_once_with(True)
        self.assertTrue(first.danmaku_button.isChecked() and second.danmaku_button.isChecked())
        self.assertFalse(locked.danmaku_button.isChecked())
        self.assertTrue(hidden.danmaku_button.isChecked())
        menu.danmaku.click()
        self.assertFalse(first.danmaku_button.isChecked() or second.danmaku_button.isChecked())
        self.assertFalse(locked.danmaku_button.isChecked())
        self.assertTrue(hidden.danmaku_button.isChecked())

        panel = panes.panels[3]
        menu.floats.click()
        self.assertFalse(menu.isVisible())
        self.assertIn(panel, panes.floating)
        self.assertEqual(len(panes.floating), 2)
        self.assertIs(panes.target(panel), first)
        standalone, = (other for other in panes.floating if other is not panel)
        self.assertIs(panes.target(standalone), second)
        self.assertIsNone(panes.floating[standalone].cell)
        window.sidebar.wall_settings_button.click()
        self.assertTrue(menu.floats.isChecked())
        menu.floats.click()
        self.assertFalse(panes.floating)
        self.assertIs(panes.panels[3], panel)
        window.sidebar.wall_settings_button.click()
        self.assertTrue(menu.isVisible())
        QTest.keyClick(menu, Qt.Key_Escape)
        self.assertFalse(menu.isVisible())

    def test_legacy_seamless_only_removes_inner_gaps(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                state = {'plugins_enabled': [], 'settings': {'wall_seamless': enabled, 'close_behavior': 'exit'}}
                window = MainWindow([], [], layout_id='2x2', state=state)
                self.addCleanup(self.close_window, window)
                self.assertEqual(window.wall.grid.spacing(), 0 if enabled else 8)
                self.assertEqual(window.wall.grid.getContentsMargins(), (16, 16, 16, 16))
                self.assertFalse(window.current_state()['settings']['wall_outer_seamless'])

    def test_wall_seamless_switch_keeps_slots_and_round_trips(self):
        window = self.window([], offscreen=True)
        wall = window.wall
        first, second, lower, last = wall.visible_tiles()
        margins = wall.grid.contentsMargins()
        original = (first.geometry(), second.geometry())
        cover = QPixmap(64, 64)
        cover.fill(QColor('#20a0d0'))
        first.set_room(dict(room_id='1001', uname='测试', live=False), cover)
        self.assertFalse(first.video.mask().contains(QPoint(0, 0)))
        self.assertEqual(first.cover.pixmap().toImage().pixelColor(0, 0).alpha(), 0)

        dialog = window._create_settings_dialog()
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.auto_save.stop)
        dialog.auto_save.start()
        switch = dialog.general_page._checks['wall_seamless']
        outer = dialog.general_page._checks['wall_outer_seamless']
        self.assertFalse(outer.isChecked())
        self.assertFalse(switch.isChecked())
        self.assertTrue(switch.isEnabled())
        with patch.object(config, 'save') as save:
            switch.click()
            self.assertTrue(dialog.auto_save.flush())
            self.assertTrue(save.call_args.args[0]['settings']['wall_seamless'])
            self.assertEqual(wall.grid.contentsMargins(), margins)
            self.assertEqual(wall.grid.spacing(), 0)
            outer.click()
            self.assertTrue(dialog.auto_save.flush())
            self.assertTrue(save.call_args.args[0]['settings']['wall_outer_seamless'])
        self.app.processEvents()
        self.assertTrue(wall.grid.contentsMargins().isNull())
        self.assertEqual(first.geometry().topLeft(), wall.rect().topLeft())
        self.assertEqual(last.geometry().bottomRight(), wall.rect().bottomRight())
        self.assertEqual(first.geometry().right() + 1, second.x())
        self.assertEqual(first.geometry().bottom() + 1, lower.y())
        self.assertEqual(first.video.geometry().topLeft(), QPoint())
        self.assertEqual(first.video.width(), first.width())
        self.assertTrue(first.video.mask().contains(QPoint(0, 0)))
        self.assertEqual(first.cover.pixmap().toImage().pixelColor(0, 0).alpha(), 255)
        self.assertEqual(first.bottom.geometry().bottom(), first.rect().bottom())
        window.settings['windowed_transparent_controls'] = True
        first._layout_areas()
        self.assertEqual(first.bottom.mask().boundingRect(), first.bottom.rect())

        saved = window.current_state()['settings']
        self.assertTrue(saved['wall_seamless'])
        reopened = MainWindow([], [], layout_id='2x2', state={'plugins_enabled': [], 'settings': saved})
        self.addCleanup(self.close_window, reopened)
        self.assertTrue(reopened.wall.seamless)
        self.assertEqual(reopened.wall.grid.spacing(), 0)
        self.assertTrue(reopened.wall.grid.contentsMargins().isNull())

        wall.set_layout('custom_grid9')
        first, second, third = wall.tiles[:3]
        second.set_room(dict(room_id='1002', live=False))
        third.set_room(dict(room_id='1003', live=False))
        wall.relayout(force=True)
        self.app.processEvents()
        self.assertEqual(wall.visible_tiles(), [first, second, third])
        self.assertEqual(first.geometry().right() + 1, second.x())
        self.assertEqual(second.geometry().right() + 1, third.x())
        window.configure_wall_panes({1: first})
        panel = wall.pane_danmaku.panels[1]
        self.assertTrue(panel.isVisible())
        self.assertEqual(first.geometry().right() + 1, panel.x())
        self.assertEqual(panel.geometry().right() + 1, third.x())
        self.assertEqual(wall.pane_danmaku.target(panel), first)

        second.set_room(None)
        third.set_room(None)
        wall.set_layout('2x2')
        self.assertTrue(switch.isChecked())
        switch.click()
        self.assertTrue(dialog.auto_save.flush())
        self.app.processEvents()
        self.assertFalse(window.settings['wall_seamless'])
        self.assertEqual(wall.grid.spacing(), 8)
        self.assertTrue(wall.grid.contentsMargins().isNull())
        self.assertEqual(first.pos(), QPoint())
        self.assertEqual(last.geometry().bottomRight(), wall.rect().bottomRight())
        self.assertEqual(first.geometry().right() + 9, second.x())
        outer.click()
        self.assertTrue(dialog.auto_save.flush())
        self.app.processEvents()
        self.assertEqual(wall.grid.contentsMargins(), margins)
        self.assertEqual((first.geometry(), second.geometry()), original)
        self.assertFalse(first.video.mask().contains(QPoint(0, 0)))

    def test_seamless_fullscreen_and_wall_round_trip(self):
        wall = self.wall_window().wall
        first = wall.tiles[0]
        for layout in ('1x1', '2x2', 'corner'):
            with self.subTest(layout=layout):
                wall.set_layout(layout)
                wall.set_seamless(False, outer=True)
                wall.set_fullscreen_tile(first)
                wall.set_fullscreen_tile(None)
                self.assertTrue(wall.grid.contentsMargins().isNull())
                tiles = wall.visible_tiles()
                self.assertEqual(tiles[0].geometry().topLeft(), QPoint())
                self.assertEqual(tiles[-1].geometry().bottomRight(), wall.rect().bottomRight())
                wall.set_fullscreen_tile(first)
                wall.set_seamless(True, outer=False)
                self.assertTrue(wall.grid.contentsMargins().isNull())
                wall.set_fullscreen_tile(None)
                self.assertEqual(wall.grid.getContentsMargins(), (16, 16, 16, 16))
                self.assertEqual(first.pos(), QPoint(16, 16))
                self.assertEqual(wall.grid.spacing(), 0)

    def test_seamless_shared_edge_still_previews_and_resizes(self):
        from selfcheck_corner_drag_updates import move_to, release_at
        from selfcheck_pane_borders import press

        window = self.wall_window()
        wall = window.wall
        wall.set_seamless(True)
        self.app.processEvents()
        first, second = wall.visible_tiles()[:2]
        border = wall._pane_borders[first]
        self.assertEqual(first.geometry().right() + 1, second.x())
        self.assertEqual(border.targets['right'], wall._pane_borders[second].targets['left'])
        before = first.width()
        origin = press(border, ['right'])
        moved = origin + QPoint(30, 0)
        move_to(border, moved)
        QTest.qWait(80)
        self.assertTrue(wall._border_preview.isVisible())
        self.assertEqual(first.width(), before)
        release_at(border, moved)
        self.assertEqual(first.width(), before + 30)
        self.assertEqual(first.geometry().right() + 1, second.x())
        wall.set_seamless(False)
        self.assertEqual(first.geometry().right() + 9, second.x())

    def test_wall_quick_floats_fill_a_plain_wall_once_per_room(self):
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        source, duplicate, *others = wall.tiles[:4]
        duplicate.set_room(dict(source.room))
        self.assertFalse(panes.bindings())
        panes.open_for_tile(source)
        existing, = panes.floating
        window.sidebar.wall_settings_button.click()
        menu = window.wall_quick_settings.menu
        self.assertTrue(menu.floats.isEnabled())
        self.assertFalse(menu.floats.isChecked())
        self.assertIn('部分开启', menu.floats_label.text())
        menu.floats.click()
        self.assertIn(existing, panes.floating)
        self.assertCountEqual([panes.target(panel) for panel in panes.floating], [source, *others])
        self.assertTrue(all(floating.cell is None for floating in panes.floating.values()))
        window.sidebar.wall_settings_button.click()
        self.assertTrue(menu.floats.isChecked())
        menu.floats.click()
        self.assertFalse(panes.floating)
        self.assertFalse(panes.bindings())

    def test_float_cell_setting_round_trips_and_resets(self):
        from ddm.settings_danmaku import DanmakuSettingsPage
        page = DanmakuSettingsPage({'danmaku_float_reuse_cell': True, 'danmaku_float_keep_video_slots': True})
        self.addCleanup(page.deleteLater)
        self.assertTrue(page.values()['danmaku_float_reuse_cell'])
        self.assertTrue(page.values()['danmaku_float_keep_video_slots'])
        self.assertTrue(page.float_keep_video_slots.isEnabled())
        page.float_cell_mode.buttons['reserve'].click()
        self.assertFalse(page.float_keep_video_slots.isEnabled())
        page.float_cell_mode.buttons['reuse'].click()
        self.assertTrue(page.float_keep_video_slots.isEnabled())
        self.assertTrue(page.float_keep_video_slots.isChecked())
        page.reset()
        self.assertFalse(page.values()['danmaku_float_reuse_cell'])
        self.assertFalse(page.values()['danmaku_float_keep_video_slots'])
        self.assertFalse(page.float_keep_video_slots.isEnabled())

    def test_reuse_legacy_chat_reserves_its_video_backing_slot(self):
        window = self.wall_window()
        window.settings['danmaku_float_reuse_cell'] = True
        wall, panes = window.wall, window.wall.pane_danmaku
        wall.set_layout('dm_main2')
        window.sync_danmaku()
        panel = wall.danmaku
        cell = panes.panel_cell(panel)
        source = panes.target(panel)
        panel.float_button.click()
        self.assertTrue(panes.cell_tiles()[cell].isVisible())
        self.assertIs(panes.target(panel), source)
        panes.floating[panel].window.close()
        self.assertIs(panes.panels[cell], panel)
        panel.float_button.click()
        panes.reset_preset(wall.layout_id)
        self.assertFalse(panes.floating)
        self.assertIs(panes.panels[cell], panel)

    def test_added_rooms_skip_chat_backing_slots_in_corner_layout(self):
        window = self.wall_window()
        wall = window.wall
        wall.set_layout('corner')
        wall.tiles[1].set_room(None)
        wall.tiles[2].set_room(None)
        window.configure_wall_panes({1: None, 2: None})
        tiles = list(wall.tiles)
        self.assertTrue(tiles[1].isHidden() and tiles[2].isHidden())
        with patch.object(window, 'start_tile') as start:
            for index in (4, 5):
                room = dict(room_id=str(1001 + index), uname=f'New {index}', live=False)
                if index == 4:
                    window._on_room_added(room)
                else:
                    window.add_to_wall(room)
                self.assertIs(window._tile_of(room['room_id']), tiles[index])
                self.assertTrue(tiles[index].isVisible())
                start.assert_called_with(tiles[index])
        self.assertEqual(wall.tiles, tiles)
        self.assertEqual(set(wall.pane_danmaku.bindings()), {1, 2})
        self.assertFalse(tiles[1].room.get('room_id'))
        self.assertFalse(tiles[2].room.get('room_id'))
        # Dropping on a chat pane still links its source rather than playing there.
        panel = wall.pane_danmaku.panels[1]
        wall.pane_danmaku.room_dropped(panel, '1005')
        self.assertIs(wall.pane_danmaku.target(panel), tiles[4])
        self.assertFalse(tiles[1].room.get('room_id'))

    def test_hidden_video_overflow_is_not_eligible_for_automatic_placement(self):
        window = self.wall_window()
        window.wall.set_layout('corner')
        overflow = window.wall.tiles[4]
        overflow.set_room(dict(room_id='9000', uname='Retained overflow', live=False))
        window.wall.set_layout('2x2')
        self.assertTrue(overflow.isHidden())
        overflow.set_room(None)
        room = dict(room_id='1005', uname='Overflow', live=False)
        with patch.object(window, 'start_tile') as start:
            window.add_to_wall(room)
        self.assertIsNone(window._tile_of('1005'))
        self.assertFalse(overflow.room.get('room_id'))
        start.assert_not_called()

    def test_default_pane_starts_with_empty_main_and_occupied_secondary(self):
        room = dict(room_id='1002', uname='Secondary fixture', live=False)
        state = {'plugins_enabled': [], 'settings': {'close_behavior': 'exit'},
                 'ui': {'layout_landscape': 'dm_main2'}}
        window = MainWindow([dict(room)], [{}, dict(room)], layout_id='dm_main2', state=state)
        self.addCleanup(self.close_window, window)
        panes = window.wall.pane_danmaku
        self.assertTrue(window.wall.has_danmaku)
        self.assertIsNone(panes.target(window.wall.danmaku))
        picker = window.wall.danmaku.source_picker
        self.assertEqual(picker.anchor.identity[0], '')
        self.assertIn(window.wall.tiles[1], picker.buttons)
        self.assertFalse(picker.anchor.isChecked())
        picker.choose(window.wall.tiles[1])
        self.assertIs(panes.target(window.wall.danmaku), window.wall.tiles[1])
        self.assertEqual(picker.anchor.identity[0], '1002')

    def test_default_pane_clears_source_when_main_video_is_closed(self):
        window = self.wall_window()
        window.wall.set_layout('dm_main2')
        window._refresh_meta()
        panel = window.wall.danmaku
        main = window.wall.tiles[window.wall.main_index()]
        self.assertIs(window.wall.pane_danmaku.target(panel), main)
        self.assertFalse(panel.float_button.isHidden())
        window._on_close_tile(dict(main.room))
        self.assertIsNone(window.wall.pane_danmaku.target(panel))
        self.assertEqual(panel._linked_room_id, '')
        self.assertEqual(panel.source_picker.anchor.identity[0], '')
        self.assertFalse(panel.source_picker.anchor.isChecked())
        self.assertTrue(panel.source_picker.buttons)
        self.assertTrue(panel.float_button.isHidden())

        source = next(iter(panel.source_picker.buttons))
        panel.source_picker.choose(source)
        panel.float_button.click()
        window._on_close_tile(dict(source.room))
        self.assertFalse(panel.source_picker.anchor.isChecked())
        self.assertTrue(panel.float_button.isVisible())
        self.assertEqual(panel.float_button.kind, 'close')
        panel.float_button.click()
        self.assertTrue(panel.float_button.isHidden())

    def test_wall_menu_clears_room_and_preserves_sound(self):
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        backing, source = wall.tiles[1], wall.tiles[0]
        original = deepcopy(source.room), backing.volume, backing.muted
        self.assertTrue(backing.room.get('room_id'))
        with patch.dict(window._pending_capture, {backing: True}), patch.object(window, '_show_notice') as notice:
            window.switch_tile_to_danmaku(1)
            self.assertIn('录制', notice.call_args.args[0])
            self.assertTrue(backing.room.get('room_id'))
            self.assertFalse(panes.panels)
        retired = window.players[backing] = Mock()
        menu = backing.build_menu()
        self.addCleanup(menu.deleteLater)
        self.assertNotIn('格子内容…', [action.text() for action in menu.actions()])
        next(action for action in menu.actions() if action.text() == '切换为弹幕').trigger()
        panel = panes.panels[1]
        self.assertTrue(panel.isVisible())
        self.assertTrue(backing.isHidden())
        retired.release.assert_called_once_with()
        self.assertNotIn(backing, window.players)
        self.app.processEvents()
        picker = panel.source_picker
        self.assertTrue(picker.expanded)
        self.assertEqual(set(picker.buttons), {wall.tiles[0], wall.tiles[2], wall.tiles[3]})
        self.assertIsNone(panes.target(panel))
        self.assertTrue(panel.float_button.isHidden())
        QTest.mouseClick(picker.buttons[source], Qt.LeftButton)
        self.assertFalse(picker.expanded)
        self.assertTrue(picker.tray.isHidden())
        self.assertTrue(picker.anchor.isVisible())
        self.assertFalse(panel.font_controls.isHidden())
        self.assertIs(panes.target(panel), source)
        self.assertEqual(panel._linked_room_id, '1001')
        self.assertTrue(panel.float_button.isVisible())
        self.assertLess(panel.float_button.geometry().right(), picker.mix_button.x())
        self.assertLess(picker.mix_button.geometry().right(), picker.x())
        self.assertLess(picker.x() - picker.mix_button.geometry().right(), 10)
        self.assertLessEqual(picker.geometry().right(), panel.count.x())
        self.assertLess(panel.count.x() - picker.geometry().right(), 10)
        self.assertFalse(backing.room.get('room_id'))
        self.assertEqual((source.room, backing.volume, backing.muted), original)
        menu = panes.create_menu(1)
        self.addCleanup(menu.deleteLater)
        self.assertEqual([action.text() for action in menu.actions()], ['切换为画面', '跟随主画面'])
        next(action for action in menu.actions() if action.text() == '切换为画面').trigger()
        self.assertFalse(panes.panels)
        self.assertTrue(backing.isVisible())
        self.assertFalse(backing.room.get('room_id'))
        self.assertEqual((source.room, backing.volume, backing.muted), original)
        source.setProperty('pictureInPicture', True)
        menu = source.build_menu()
        self.addCleanup(menu.deleteLater)
        self.assertNotIn('切换为弹幕', [action.text() for action in menu.actions()])
        source.setProperty('pictureInPicture', False)

    def test_avatar_strip_reopens_scrolls_and_receives_late_cached_images(self):
        window = self.wall_window()
        wall = window.wall
        wall.set_layout('4x4')
        for index, tile in enumerate(wall.tiles[4:], 4):
            tile.set_room(dict(room_id=str(1001 + index), uname=f'主播 {index + 1}', live=False))
        window.configure_wall_panes({15: wall.tiles[0]})
        panel = wall.pane_danmaku.panels[15]
        picker = panel.source_picker
        QTest.mouseClick(picker.anchor, Qt.LeftButton)
        self.assertTrue(picker.expanded)
        self.assertEqual(len(picker.buttons), 15)
        positions = [button.x() for button in picker.buttons.values()]
        self.assertEqual(positions, sorted(positions, reverse=True))
        self.assertGreater(picker.scroll.horizontalScrollBar().maximum(), 0)
        # Every candidate remains reachable within the existing header height.
        bar = picker.scroll.horizontalScrollBar()
        bar.setValue(0)
        self.assertEqual(picker.buttons[wall.tiles[14]].x(), 0)
        height = panel.header.height()
        selected = wall.tiles[14]
        QTest.mouseClick(picker.buttons[selected], Qt.LeftButton)
        self.assertIs(wall.pane_danmaku.target(panel), selected)
        self.assertEqual(panel.header.height(), height)
        self.assertEqual(picker.anchor.identity[0], selected.room['room_id'])
        picker.set_expanded(True, animate=False)
        QTest.keyClick(picker.buttons[selected], Qt.Key_Escape)
        self.assertFalse(picker.expanded)
        self.assertTrue(picker.anchor.isVisible())
        # Avatar loading updates an already selected anchor without clearing its source.
        pixmap = QPixmap(32, 32)
        pixmap.fill(QColor('red'))
        target = wall.tiles[0]
        window.configure_wall_panes({15: target})
        window._on_room_avatar(target.room['room_id'], pixmap)
        self.assertEqual(picker.anchor.face_key, pixmap.cacheKey())
        self.assertEqual(picker.buttons[target].face_key, pixmap.cacheKey())
        self.assertIs(wall.pane_danmaku.target(panel), target)

    def test_avatar_header_only_compacts_when_candidates_do_not_fit(self):
        window = self.wall_window()
        window.configure_wall_panes({3: window.wall.tiles[0]})
        panel = window.wall.pane_danmaku.panels[3]
        picker = panel.source_picker
        panel.resize(700, 300)
        self.app.processEvents()
        picker.set_expanded(True, animate=False)
        self.assertTrue(panel.title.isVisible())
        self.assertTrue(panel.font_controls.isVisible())
        self.assertGreaterEqual(picker.tray.x(), panel.font_controls.geometry().right())
        self.assertLessEqual(picker.tray.geometry().right(), panel.count.x())
        sc_trigger = panel.super_chat_drawer.trigger
        self.assertTrue(sc_trigger.isVisible())
        self.assertLess(panel.font_controls.geometry().right(), sc_trigger.x())
        self.assertLess(sc_trigger.geometry().right(), picker.tray.x())
        panel.resize(210, 300)
        self.app.processEvents()
        self.assertTrue(picker.expanded)
        self.assertTrue(panel.title.isHidden())
        self.assertTrue(panel.font_controls.isHidden())
        self.assertEqual(sc_trigger.x(), panel.header.layout().contentsMargins().left())
        self.assertLess(max(sc_trigger.geometry().right(), panel.float_button.geometry().right()), picker.tray.x())
        panel.resize(700, 300)
        self.app.processEvents()
        self.assertTrue(panel.title.isVisible())
        self.assertTrue(panel.font_controls.isVisible())
        self.assertGreaterEqual(picker.tray.x(), panel.font_controls.geometry().right())
        picker.set_expanded(False, animate=False)
        self.assertTrue(panel.title.isVisible())
        self.assertTrue(panel.font_controls.isVisible())

    def test_lower_corners_are_continuous_with_and_without_send_bar(self):
        from ddm import continuous_corners
        host = QWidget()
        self.addCleanup(host.deleteLater)
        self.addCleanup(host.close)
        host.setObjectName('PanelCornersFixture')
        host.setStyleSheet('#PanelCornersFixture {background: #ff00ff;}')
        host.setGeometry(-10000, -10000, 384, 304)
        panel = DanmakuPanel(host)
        panel.setGeometry(12, 12, 360, 280)
        panel.body.setPlainText('\n'.join('滚动消息 ' + str(index) for index in range(100)))
        host.show()
        for mode in ('dark', 'light'):
            theme.apply(mode)
            self.app.setStyleSheet(theme.qss())
            for sending in (False, True):
                with self.subTest(theme=mode, send_bar=sending):
                    panel.composer_bar.setVisible(sending)
                    self.app.processEvents()
                    panel.body.verticalScrollBar().setValue(panel.body.verticalScrollBar().maximum())
                    surface = panel.composer_bar if sending else panel.body
                    values = continuous_corners._filter.values(surface)
                    self.assertEqual(values['border-bottom-left-radius'], '10px')
                    self.assertEqual(values['border-bottom-right-radius'], '10px')
                    image = host.grab().toImage()
                    scale = image.devicePixelRatio()
                    for x in (12, 13, 370, 371):
                        self.assertEqual(image.pixelColor(round(x * scale), round(291 * scale)).name(), '#ff00ff')
                    self.assertNotEqual(image.pixelColor(round(180 * scale), round(291 * scale)).name(), '#ff00ff')

    def test_docked_danmaku_send_bar_squares_and_restores_corners_with_seamless_layout(self):
        from ddm import continuous_corners

        host = QWidget()
        self.addCleanup(host.deleteLater)
        self.addCleanup(host.close)
        host.setObjectName('SeamlessDanmakuFixture')
        host.setStyleSheet('#SeamlessDanmakuFixture {background: #ff00ff;}')
        host.setGeometry(-10000, -10000, 480, 350)
        wall = WallGrid([], '2x2', host)
        wall.resize(host.size())
        panel = wall.danmaku
        host.show()
        for mode in ('dark', 'light'):
            theme.apply(mode)
            self.app.setStyleSheet(theme.qss())
            for seamless in (False, True, False):
                with self.subTest(theme=mode, seamless=seamless):
                    wall.set_seamless(seamless)
                    panel.setGeometry(0, 0, 400, 275)
                    panel.show()
                    panel.composer_bar.show()
                    self.app.processEvents()
                    values = continuous_corners._filter.values(panel.composer_bar)
                    for side in ('left', 'right'):
                        self.assertEqual(values[f'border-bottom-{side}-radius'], '0' if seamless else '10px')
                    image = host.grab().toImage()
                    scale = image.devicePixelRatio()
                    bottom = panel.geometry().bottom()
                    reference = image.pixelColor(round(8 * scale), round(bottom * scale))
                    corner = image.pixelColor(0, round(bottom * scale))
                    self.assertEqual(corner == reference, seamless, (corner.name(), reference.name()))

    def test_avatar_motion_is_right_anchored_interruptible_and_stops_when_hidden(self):
        from ddm import motion
        window = self.wall_window()
        window.configure_wall_panes({3: window.wall.tiles[1]})
        panel = window.wall.pane_danmaku.panels[3]
        picker = panel.source_picker
        with patch.object(motion, 'enabled', return_value=True):
            picker.set_expanded(True)
            picker.animation.setCurrentTime(60)
            progress = picker.progress
            self.assertGreater(progress, 0)
            self.assertLess(progress, 1)
            picker.set_expanded(False)
            self.assertAlmostEqual(picker.animation.startValue(), progress)
            picker.animation.setCurrentTime(picker.animation.duration())
            self.assertTrue(picker.tray.isHidden())
            self.assertTrue(picker.anchor.isVisible())
            picker.set_expanded(True)
            panel.hide()
            self.assertEqual(picker.animation.state(), QAbstractAnimation.Stopped)
            self.assertFalse(picker.expanded)
            self.assertTrue(picker.tray.isHidden())
        panel.show()
        with patch.object(motion, 'enabled', return_value=False):
            picker.set_expanded(True)
            self.assertEqual(picker.progress, 1)
            self.assertEqual(picker.animation.state(), QAbstractAnimation.Stopped)

    def test_multiple_panes_share_clients_and_route_messages_status_and_sc(self):
        window = self.wall_window()
        # This scenario routes a replacement stream into the same bound slot.
        window.settings['pane_danmaku_follows_room'] = False
        wall, panes = window.wall, window.wall.pane_danmaku
        first, second = wall.tiles[:2]
        window.configure_wall_panes({2: first, 3: first})
        panels = panes.rendered()
        self.assertEqual(len(panels), 1)
        self.assertEqual(set(window._danmaku_clients), {'1001', '1002'})  # visible SC sources too
        client = window._danmaku_clients['1001']
        client.message.emit(dict(kind='danmaku', text='共享消息', uname='测试'))
        for panel in panels:
            self.assertEqual(panel._blocks[-1]['text'], '共享消息')
        client.status.emit('已连接')
        self.assertTrue(all(panel._status == '已连接' for panel in panels))
        now = int(time.time())
        client.message.emit(dict(kind='super_chat', id='shared-sc', uid='1', uname='测试',
                                 price=30, message='共享 SC', start_time=now, end_time=now + 120))
        self.assertTrue(all(panel.super_chats._events for panel in panels))
        client.message.emit(dict(kind='super_chat_delete', ids=['shared-sc']))
        self.assertTrue(all(not panel.super_chats._events for panel in panels))
        window.configure_wall_panes({2: first, 3: second})
        panels = list(panes.panels.values())
        self.assertIs(window._danmaku_clients['1001'], client)
        client.message.emit(dict(kind='danmaku', text='只给第一栏'))
        self.assertEqual(panels[0]._blocks[-1]['text'], '只给第一栏')
        self.assertFalse(any(event.get('text') == '只给第一栏' for event in panels[1]._blocks))
        # Old clients queued after a source change must not route into the new pane.
        first.set_room(dict(room_id='2001', uname='新主播', live=True))
        window.sync_danmaku()
        client.message.emit(dict(kind='danmaku', text='旧房间排队消息'))
        self.assertFalse(any(event.get('text') == '旧房间排队消息' for event in panels[0]._blocks))
        self.assertEqual(panels[0]._linked_room_id, '2001')
        first.set_room(None)
        window.sync_danmaku()
        self.assertEqual(panels[0]._linked_room_id, '')
        self.assertEqual(panels[0].count.property("state"), "idle")
        self.assertIsNone(panes.target(panels[0]))

    def test_swap_and_move_keep_explicit_sources_and_recording_is_not_interrupted(self):
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        first, second = wall.tiles[:2]
        window.configure_wall_panes({3: first})
        wall.tiles[0], wall.tiles[1] = second, first
        wall.relayout(force=True)
        window.sync_danmaku()
        self.assertIs(panes.target(panes.panels[3]), first)
        with patch.object(window, '_hot_swap', return_value=False):
            window._on_tile_swapped('1001', second)
        self.assertIs(panes.target(panes.panels[3]), second)
        self.assertEqual(panes.target(panes.panels[3]).room['room_id'], '1001')
        destination = panes.cell_for_tile(first)
        panes.move(3, first)
        self.assertIn(destination, panes.bindings())
        self.assertIs(panes.target(panes.panels[destination]), second)
        window.recorder.sessions[second] = Mock(recording=True, stopping=False)
        self.addCleanup(window.recorder.sessions.clear)
        with self.assertRaisesRegex(ValueError, '录制'):
            window.configure_wall_panes({panes.cell_for_tile(second): None})

    def drag_grid_video(self, grid, tile, destination):
        mime = QMimeData()
        mime.setData(TILE_MIME, tile.room['room_id'].encode())
        self.assertTrue(grid.mark_drag(mime, tile, tile.rect().center()))
        self.assertTrue(grid.drop(mime, grid.geometry([destination])[0].center()))

    def test_grid_chat_keeps_messages_across_vacant_moves(self):
        for layout, follow, overlay in (('custom_grid16', False, True), ('custom_grid16', False, False),
                                        ('custom_grid16', True, False), ('custom_grid9', False, False),
                                        ('custom_grid16_169', False, True)):
            with self.subTest(layout=layout, follow=follow, overlay=overlay):
                window = self.wall_window()
                window._on_layout_changed(layout)
                window.settings.update(pane_danmaku_follows_room=follow, danmaku_follows_room=overlay)
                wall = window.wall
                panes, grid = wall.pane_danmaku, wall.snap_grid
                first = wall.tiles[0]
                window.configure_wall_panes({8: first})
                panel = panes.panels[8]
                panes.settings['2x2'] = {3: first}
                original = grid.cells()[0]
                client = window._danmaku_clients['1001']
                client.message.emit(dict(kind='danmaku', text='history'))
                for destination in (grid.cells()[5], original):
                    self.drag_grid_video(grid, first, destination)
                    self.assertEqual(grid.cells()[0], destination)
                    self.assertIs(panes.bindings()[8], first)
                    self.assertIs(panes.settings['2x2'][3], first)
                    self.assertEqual(panel._linked_room_id, '1001')
                    self.assertIs(panes.target(panel), first)
                    self.assertIs(window._danmaku_clients['1001'], client)
                    self.assertIn('history', [block.get('text') for block in panel._blocks])

    def test_grid_chat_switches_only_when_original_position_is_refilled(self):
        from ddm.sidebar_drag import ROOM_MIME

        for follow in (False, True):
            for sidebar in (False, True):
                with self.subTest(follow=follow, sidebar=sidebar):
                    window = self.wall_window()
                    window._on_layout_changed('custom_grid16')
                    window.settings.update(pane_danmaku_follows_room=follow, danmaku_follows_room=True)
                    wall = window.wall
                    panes, grid = wall.pane_danmaku, wall.snap_grid
                    first, second = wall.tiles[:2]
                    window.configure_wall_panes({8: first})
                    panel = panes.panels[8]
                    original = grid.cells()[0]
                    client = window._danmaku_clients['1001']
                    client.message.emit(dict(kind='danmaku', text='history'))
                    self.drag_grid_video(grid, first, grid.cells()[5])
                    grid.resize_tile(first, 1)
                    self.assertEqual(grid.cells()[0][2:], (2, 2))
                    client.message.emit(dict(kind='danmaku', text='enlarged'))
                    grid.resize_tile(first, -1)
                    self.drag_grid_video(grid, first, grid.cells()[10])
                    self.assertEqual([b['text'] for b in panel._blocks[-2:]], ['history', 'enlarged'])
                    if sidebar:
                        mime = QMimeData()
                        mime.setData(ROOM_MIME, b'7001')
                        room = dict(room_id='7001', uname='新直播', live=True)
                        with patch.object(window, '_room_dict', return_value=room), patch.object(window, 'start_tile'):
                            self.assertTrue(grid.drop(mime, grid.geometry([original])[0].center()))
                        replacement = '7001'
                    else:
                        self.drag_grid_video(grid, second, original)
                        replacement = '1002'
                    self.assertEqual(panel._linked_room_id, '1001' if follow else replacement)
                    self.assertEqual(any(b.get('text') == 'history' for b in panel._blocks), follow)

    def test_grid_chat_manual_source_overrides_vacated_position(self):
        window = self.wall_window()
        window._on_layout_changed('custom_grid16')
        window.settings['pane_danmaku_follows_room'] = False
        panes, grid = window.wall.pane_danmaku, window.wall.snap_grid
        first, second, third = window.wall.tiles[:3]
        window.configure_wall_panes({8: first, 11: first})
        original = grid.cells()[0]
        self.drag_grid_video(grid, first, grid.cells()[5])
        panes.choose_source(panes.panels[8], third)
        self.drag_grid_video(grid, second, original)
        self.assertIs(panes.target(panes.panels[8]), third)
        self.assertIs(panes.target(panes.panels[11]), second)

    def test_custom_grid16_video_swap_keeps_danmaku_panes_bound_to_rooms(self):
        for hot_swap in (True, False):
            for follows_room in (True, False):
                with self.subTest(hot_swap=hot_swap, follows_room=follows_room):
                    window = self.wall_window()
                    window._on_layout_changed('custom_grid16')
                    window.settings['danmaku_follows_room'] = follows_room
                    wall = window.wall
                    first, second = wall.tiles[:2]
                    first.set_room(first.room, danmaku_enabled=True)
                    second.set_room(second.room, danmaku_enabled=False)
                    first.video_danmaku_overrides = {'video_danmaku_size': 44}
                    second.video_danmaku_overrides = {'video_danmaku_size': 25}
                    window.configure_wall_panes({9: first, 12: second})
                    panes = wall.pane_danmaku
                    positions = {cell: QRect(pane.geometry()) for cell, pane in panes.panels.items()}
                    video_positions = [QRect(tile.geometry()) for tile in (first, second)]
                    first_chat, second_chat = (panes.panels[cell] for cell in (9, 12))
                    clients = [window._danmaku_clients[room] for room in ('1001', '1002')]
                    clients[0].message.emit(dict(kind='danmaku', text='before swap'))
                    self.assertEqual(first_chat._blocks[-1]['text'], 'before swap')

                    mime = QMimeData()
                    mime.setData(TILE_MIME, b'1001')
                    self.assertTrue(wall.snap_grid.mark_drag(mime, first, first.rect().center()))
                    session = window.sidebar.drag_session
                    players = {first: Mock(), second: Mock()} if hot_swap else {}
                    with patch.dict(window.players, players), patch(
                            'ddm.sidebar_drag.widget_at', return_value=first.video) as hit:
                        start = first.mapToGlobal(first.rect().center())
                        self.assertTrue(session.start(first, mime, QPixmap(), QPoint(), start))
                        hit.return_value = second.video
                        session.position = second.mapToGlobal(second.rect().center())
                        self.assertTrue(session.finish())
                        self.app.processEvents()
                        self.assertEqual(window._tile_of('1001').geometry(), video_positions[1])
                        self.assertEqual(window._tile_of('1002').geometry(), video_positions[0])
                        self.assertEqual(first_chat._blocks[-1]['text'], 'before swap')
                        for cell, pane, room, client in zip((9, 12), (first_chat, second_chat),
                                                            ('1001', '1002'), clients):
                            self.assertIs(panes.panels[cell], pane)
                            self.assertEqual(pane.geometry(), positions[cell])
                            self.assertIs(panes.target(pane), window._tile_of(room))
                            self.assertEqual(pane._linked_room_id, room)
                            self.assertIs(window._danmaku_clients[room], client)
                            self.assertFalse(client.stopped)
                            client.message.emit(dict(kind='danmaku', text=room))
                        self.assertEqual(first_chat._blocks[-1]['text'], '1001')
                        self.assertEqual(second_chat._blocks[-1]['text'], '1002')

                        current = window._tile_of('1001')
                        self.assertEqual(current.danmaku_button.isChecked(), follows_room)
                        self.assertEqual(current.video_danmaku_overrides['video_danmaku_size'],
                                         44 if follows_room else 25)
                        saved = window.current_state()
                        bindings = saved['ui']['pane_layouts']['custom_grid16']
                        self.assertEqual({entry['cell']: saved['wall'][entry['source']]['room_id']
                                          for entry in bindings}, {9: '1001', 12: '1002'})

    def test_docked_danmaku_drag_has_wall_guides_and_moves_the_panel(self):
        for layout, action in (('dm_main2', 'swap'), ('custom_grid9', 'outside')):
            with self.subTest(layout=layout):
                window = self.wall_window()
                wall, panes = window.wall, window.wall.pane_danmaku
                window._on_layout_changed(layout)
                if layout == 'custom_grid9':
                    window.configure_wall_panes({0: -1})
                    panel = panes.panels[0]
                    occupied = [tile.geometry() for tile in wall.tiles if tile.isVisible()] + [panel.geometry()]
                    destination = next(rect for rect in wall.snap_grid.drag_units()
                                       if not any(rect.intersects(used) for used in occupied))
                    receiver = wall
                else:
                    panel = wall.danmaku
                    target = wall.tiles[0]
                    destination = target.geometry()
                    receiver = target.video
                source = panel.geometry()
                point = panel.rect().topLeft() + QPoint(32, 12)
                move = point + QPoint(25, 0)
                session = window.sidebar.drag_session
                with patch('ddm.danmaku_widgets.QDrag') as native_drag, \
                        patch('ddm.sidebar_drag.widget_at', return_value=panel.header) as hit:
                    QTest.mousePress(panel, Qt.LeftButton, pos=point)
                    event = QMouseEvent(QEvent.MouseMove, QPointF(move), QPointF(panel.mapToGlobal(move)),
                                        Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
                    self.app.sendEvent(panel, event)
                    self.assertIs(session.source, panel)
                    native_drag.assert_not_called()
                    guide = wall.snap_grid.guide
                    self.assertEqual((guide.source, guide.target), (source, None))
                    self.assertIsNone(session.ghost)
                    hit.return_value = receiver
                    session.position = wall.mapToGlobal(destination.center())
                    session._update_target()
                    self.assertEqual((guide.target, guide.action), (destination, action))
                    self.assertTrue(session.finish())
                    self.assertFalse(guide.isVisible())
                    self.assertEqual(panel.geometry(), destination)

    def test_video_drop_uses_independent_settings_for_linked_and_unlinked_panes(self):
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        owner, video, _other, backing = wall.tiles[:4]
        for linked in (False, True):
            for swap in (False, True):
                with self.subTest(linked=linked, swap=swap):
                    window.settings['danmaku_drag_linked_swap'] = swap if linked else not swap
                    window.settings['danmaku_drag_unlinked_swap'] = swap if not linked else not swap
                    window.configure_wall_panes({3: owner if linked else -1})
                    original = panes.panels[3]
                    self.drop_video(original, video, 3)
                    self.assertEqual(panes.bindings(), {1: owner if linked else -1} if swap else {3: video})
                    if swap:
                        self.assertIs(panes.cell_tiles()[3], video)
                        self.assertIs(panes.cell_tiles()[1], backing)
                        self.assertIs(panes.panels[1], original)
                        panes.move(1, video)
                    else:
                        self.assertIs(panes.cell_tiles()[1], video)

    def test_sidebar_room_replacement_marks_the_entire_offline_grid_tile(self):
        from ddm.sidebar_drag import ROOM_MIME

        for layout in ('custom_grid9', 'custom_grid16'):
            rooms = [dict(room_id=str(i), uname=f'主播 {i}', live=i == 1) for i in (1, 2)]
            with self.subTest(layout=layout), closing(self.window(rooms, offscreen=True, layout_id=layout)) as host:
                wall, session = host.wall, host.sidebar.drag_session
                grid = wall.snap_grid
                source, target = wall.tiles[:2]
                source.set_room(None)
                grid.sync_visibility()
                if layout == 'custom_grid16':
                    with patch.object(grid, 'is_portrait_video', return_value=True):
                        self.assertTrue(grid.resize_tile(target, 1, height_only=True))
                    self.assertEqual(wall.layout_control.cell_of(target)[2], 2)
                    host.settings['show_custom_grid_drag_dashes'] = False
                host.settings.update(windowed_transparent_controls=True, windowed_auto_hide_controls=True)
                target._layout_areas()
                if self.app.platformName() != 'windows':
                    for bar in (target.controls, target.bottom):
                        bar.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
                before = grid.cells()
                item = next(item for item in host.sidebar.items() if item.room['room_id'] == '1')
                mime = QMimeData()
                mime.setData(ROOM_MIME, b'1')
                position = target.mapToGlobal(target.rect().center())
                with patch('ddm.sidebar_drag.widget_at', return_value=target.video) as hit, \
                        patch.dict(grid._orientation_checks, {'1': object()}):
                    try:
                        self.assertTrue(session.start(item, mime, QPixmap(), QPoint(), position))
                        for widget, point in ((target.video, target.rect().center()),
                                              (target.close_button, target.rect().topRight() + QPoint(-7, 7)),
                                              (target.fullscreen_button, target.rect().bottomRight() - QPoint(7, 7))):
                            hit.return_value = widget
                            session.position = target.mapToGlobal(point)
                            session._update_target()
                            self.assertIs(session.target, target)
                            self.assertTrue(grid.guide.isVisible())
                            self.assertEqual((grid.guide.target, grid.guide.action), (target.geometry(), 'outside'))
                            self.assertFalse(target.property('dropActive'))
                            self.assertEqual(target.room['room_id'], '2')
                        hit.return_value = host.sidebar
                        session._update_target()
                        self.assertFalse(grid.guide.isVisible())
                        hit.return_value = target.fullscreen_button
                        self.assertTrue(session.finish())
                    finally:
                        session.cancel()
                self.assertFalse(grid.guide.isVisible())
                self.assertIs(host._tile_of('1'), target)
                self.assertEqual(grid.cells(), before)
                with patch('ddm.sidebar_drag.widget_at', return_value=target.video):
                    try:
                        self.assertTrue(session.start(item, mime, QPixmap(), QPoint(), position))
                        self.assertFalse(grid.guide.isVisible() and grid.guide.target is not None)
                        self.assertFalse(target.property('dropActive'))
                    finally:
                        session.cancel()
                self.assertFalse(grid.guide.isVisible())

    def test_custom_grid_drag_keeps_the_wall_target_over_windowed_controls(self):
        for layout in ('custom_grid9', 'custom_grid16'):
            rooms = [dict(room_id=str(i), uname=f'主播 {i}', live=i == 1) for i in (1, 2)]
            with self.subTest(layout=layout), closing(self.window(rooms, offscreen=True, layout_id=layout)) as host:
                wall, session = host.wall, host.sidebar.drag_session
                source, target = wall.tiles[:2]
                host.settings.update(windowed_transparent_controls=True, windowed_auto_hide_controls=True)
                target._layout_areas()
                for bar in (target.controls, target.bottom):
                    if self.app.platformName() != 'windows':
                        # Reproduce the separate Windows tool window on the offscreen backend.
                        bar.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
                    self.assertFalse(wall.isAncestorOf(bar))
                grid = wall.snap_grid
                before = grid.cells()
                normal_swaps = QSignalSpy(wall.tileSwapped)
                internal_swaps = QSignalSpy(wall.tilePairSwapRequested)
                mime = QMimeData()
                mime.setData(TILE_MIME, source.room['room_id'].encode())
                self.assertTrue(grid.mark_drag(mime, source, source.rect().center()))
                rect = target.rect()
                bottom = rect.bottomRight() - QPoint(7, 7)
                top = rect.topRight() + QPoint(-7, 7)
                with patch('ddm.sidebar_drag.widget_at', return_value=source.video) as hit:
                    try:
                        self.assertTrue(session.start(source, mime, QPixmap(), QPoint(),
                                                      source.mapToGlobal(source.rect().center())))
                        for widget, point, action in ((target.video, rect.center(), 'inside'),
                                                      (target.video, bottom, 'outside'),
                                                      (target.bottom, bottom, 'outside'),
                                                      (target.fullscreen_button, bottom, 'outside'),
                                                      (target.close_button, top, 'outside'),
                                                      (target.video, rect.center(), 'inside')):
                            hit.return_value = widget
                            session.position = target.mapToGlobal(point)
                            session._update_target()
                            self.assertIs(session.target, wall)
                            self.assertEqual(grid.guide.action, action)
                            self.assertEqual(grid.cells(), before)
                        # Release on the overlay before the next throttled preview.
                        hit.return_value = target.fullscreen_button
                        session.position = target.mapToGlobal(bottom)
                        self.assertTrue(session.finish())
                    finally:
                        session.cancel()
                self.assertEqual(grid.cells()[0], before[1])
                self.assertEqual((normal_swaps.count(), internal_swaps.count()), (0, 0))

    def test_custom_grid9_video_drag_respects_pane_settings(self):
        self.check_custom_grid_video_drag('custom_grid9')

    def test_custom_grid16_video_drag_respects_pane_settings(self):
        self.check_custom_grid_video_drag('custom_grid16')

    def check_custom_grid_video_drag(self, layout):
        from ddm.sidebar_drag import TILE_MIME

        for linked in (False, True):
            for swap in (False, True):
                with self.subTest(layout=layout, linked=linked, swap=swap), closing(self.wall_window()) as window:
                    window._on_layout_changed(layout)
                    wall = window.wall
                    panes, grid = wall.pane_danmaku, wall.snap_grid
                    owner, video = wall.tiles[:2]
                    cell = len(wall._cells()) - 1
                    source_cell = panes.cell_for_tile(video)
                    source = owner if linked else -1
                    window.settings['danmaku_drag_linked_swap'] = swap if linked else not swap
                    window.settings['danmaku_drag_unlinked_swap'] = swap if not linked else not swap
                    window.configure_wall_panes({cell: source})
                    original = panes.panels[cell]
                    cells_before = grid.cells()
                    mime = QMimeData()
                    mime.setData(TILE_MIME, video.room['room_id'].encode())
                    press = video.rect().center()
                    self.assertTrue(grid.mark_drag(mime, video, press))
                    session = window.sidebar.drag_session
                    with patch('ddm.sidebar_drag.widget_at', return_value=video) as hit:
                        try:
                            self.assertTrue(session.start(video, mime, QPixmap(), QPoint(),
                                                          video.mapToGlobal(press)))
                            self.assertIs(session.target, wall)
                            hit.return_value = original.body.viewport()
                            session.position = wall.mapToGlobal(panes.rectangles[cell].center())
                            session._update_target()
                            self.assertEqual(grid.guide.action, 'outside' if swap else 'link')
                            self.assertEqual(grid.guide.target, original.geometry())
                            self.assertEqual(panes.bindings(), {cell: source})
                            self.assertTrue(session.finish())
                        finally:
                            session.cancel()
                    expected = list(cells_before)
                    if swap:
                        expected[source_cell], expected[cell] = expected[cell], expected[source_cell]
                    self.assertEqual(grid.cells(), expected)
                    self.assertEqual(panes.bindings(), {cell: source if swap else video})
                    self.assertIs(panes.cell_tiles()[source_cell], video)
                    self.assertIs(panes.panels[cell], original)

    def test_custom_grid16_large_video_links_only_the_hovered_pane(self):
        from ddm import snap_grid

        rooms = [dict(room_id='1001', uname='主播', live=True)]
        window = self.window(rooms, offscreen=True, layout_id='custom_grid16')
        window.settings.update(danmaku_drag_unlinked_swap=False, danmaku_drag_linked_swap=True)
        wall, session = window.wall, window.sidebar.drag_session
        panes, grid, video = wall.pane_danmaku, wall.snap_grid, wall.tiles[0]
        base = snap_grid.place(4, layouts.even_cells(4, 4), 0, (2, 0, 2, 2), {0})
        grid._commit(base)
        upper, lower = (base.index((row, 2, 1, 1)) for row in (2, 3))
        window.configure_wall_panes({upper: -1, lower: -1})
        panel = panes.panels[upper]
        mime = QMimeData()
        mime.setData(TILE_MIME, b'1001')
        press = video.mapFrom(wall, grid.drag_units()[9].center())
        self.assertTrue(grid.mark_drag(mime, video, press))
        with patch('ddm.sidebar_drag.widget_at', return_value=video) as hit:
            try:
                self.assertTrue(session.start(video, mime, QPixmap(), QPoint(), video.mapToGlobal(press)))
                rect = panel.geometry()
                for widget, point in ((panel.body.viewport(), rect.center()),
                                      (panel.header, QPoint(rect.center().x(), rect.top() + 4))):
                    hit.return_value = widget
                    session.position = wall.mapToGlobal(point)
                    session._update_target()
                    self.assertEqual((grid.guide.action, grid.guide.target), ('link', rect))
                    self.assertFalse(grid.guide.secondary)
                    self.assertEqual(panes.bindings(), {upper: -1, lower: -1})
                self.assertTrue(session.finish())
            finally:
                session.cancel()
        self.assertEqual(grid.cells(), base)
        self.assertEqual(panes.bindings(), {upper: video, lower: -1})
        self.assertFalse(grid.guide.isVisible())

    def test_custom_grid_source_change_targets_the_whole_merged_pane(self):
        window = self.wall_window()
        window._on_layout_changed('custom_grid9')
        window.settings['danmaku_drag_linked_swap'] = False
        wall = window.wall
        panes, grid = wall.pane_danmaku, wall.snap_grid
        owner, video = wall.tiles[:2]
        window.configure_wall_panes({5: owner, 8: owner})
        panel, = panes.rendered()
        before = grid.cells()
        point = panes.rectangles[8].center()
        mime = QMimeData()
        mime.setData(TILE_MIME, video.room['room_id'].encode())
        self.assertTrue(grid.mark_drag(mime, video, video.rect().center()))
        with patch.dict(video.room, supports_live_danmaku=False):
            self.assertFalse(grid.can_drop(mime, point))
            self.assertFalse(grid.drop(mime, point))
            self.assertEqual(panes.bindings(), {5: owner, 8: owner})
        grid.show_drag_guide(mime, point)
        self.assertEqual((grid.guide.action, grid.guide.target), ('link', panel.geometry()))
        self.assertTrue(grid.drop(mime, point))
        self.assertEqual(panes.bindings(), {5: video, 8: video})
        self.assertEqual(grid.cells(), before)

    def test_custom_grid_merged_chat_moves_avoids_and_resizes_as_one_panel(self):
        from ddm import snap_grid
        from ddm.widget_support import DANMAKU_CELL_MIME, DANMAKU_MIME

        for size in (3, 4):
            layout = f'custom_grid{size * size}'
            rooms = [dict(room_id='1001', uname='主播', live=True)]
            with self.subTest(size=size), closing(self.window(rooms, offscreen=True, layout_id=layout)) as window:
                wall = window.wall
                panes, grid, video = wall.pane_danmaku, wall.snap_grid, wall.tiles[0]
                base = snap_grid.place(size, layouts.even_cells(size, size), 0, (0, 0, 2, 2), {0})
                grid._commit(base)
                members = tuple(base.index(rect) for rect in ((0, 2, 1, 1), (1, 2, 1, 1)))
                window.settings['danmaku_drag_linked_swap'] = True
                window.configure_wall_panes(dict.fromkeys(members, video))
                panel, = panes.rendered()
                leader = panes.panel_cell(panel)
                self.assertEqual(panes.cells_for(leader), tuple(sorted(members)))
                units = grid.drag_units()
                checks = []
                if size == 4:
                    checks.append((0, wall.rect().right(), 2, 1))
                checks.extend(((1, units[2].center().x(), 1, 0),
                               (1, units[2].left() + 4, 1, 0 if size == 3 else 3)))
                for grab_column, x, video_column, chat_column in checks:
                    grid._commit(base)
                    mime = QMimeData()
                    mime.setData(TILE_MIME, b'1001')
                    press = video.mapFrom(wall, units[grab_column].center())
                    self.assertTrue(grid.mark_drag(mime, video, press))
                    # Near the first row's lower edge, still inside the merged chat's center.
                    target = QPoint(x, units[2].bottom() - 4)
                    session = window.sidebar.drag_session
                    with patch('ddm.sidebar_drag.widget_at', return_value=video) as hit:
                        try:
                            self.assertTrue(session.start(video, mime, QPixmap(), QPoint(), video.mapToGlobal(press)))
                            hit.return_value = panel.body.viewport() if panel.geometry().contains(target) else wall
                            session.position = wall.mapToGlobal(target)
                            session._update_target()
                            self.assertEqual(grid.guide.action, 'outside')
                            self.assertEqual(grid.guide.target, units[video_column].united(units[size + video_column + 1]))
                            self.assertEqual(grid.guide.secondary, (units[chat_column].united(units[size + chat_column]),))
                            self.assertEqual(grid.cells(), base)
                            self.assertTrue(session.finish())
                        finally:
                            session.cancel()
                    cells = grid.cells()
                    self.assertEqual(cells[0], (0, video_column, 2, 2))
                    self.assertEqual([cells[i] for i in members], [(0, chat_column, 1, 1), (1, chat_column, 1, 1)])
                    self.assertEqual(snap_grid.validate(size, cells), cells)
                    self.assertIs(panes.panels[leader], panel)
                    self.assertIs(panes.target(panel), video)

                mime = QMimeData()
                mime.setData(DANMAKU_MIME, b'1')
                mime.setData(DANMAKU_CELL_MIME, str(leader).encode())
                press = panel.mapFrom(wall, units[size + chat_column].center())
                self.assertTrue(grid.mark_danmaku_drag(mime, panel, press))
                self.assertTrue(grid.drop(mime, units[size * 2 + chat_column].center()))
                self.assertEqual([grid.cells()[i] for i in members], [(1, chat_column, 1, 1), (2, chat_column, 1, 1)])

                def wheel(delta):
                    global_point = panel.mapToGlobal(panel.rect().center())
                    event = QWheelEvent(QPointF(panel.rect().center()), QPointF(global_point), QPoint(), QPoint(0, delta),
                                        Qt.NoButton, Qt.AltModifier, Qt.NoScrollPhase, False)
                    self.app.sendEvent(panel, event)
                    self.assertTrue(event.isAccepted())

                before = [grid.cells()[i] for i in members]
                wheel(-120)
                expected = [(0, chat_column, 2, 1), (2, chat_column, 1, 1)] if size == 3 else [
                    (1, chat_column, 1, 1), (2, chat_column, 2, 1)]
                self.assertEqual([grid.cells()[i] for i in members], expected)
                if size == 4:
                    # Lower edge is full. Grow from the top and retrace both steps.
                    wheel(-120)
                    self.assertEqual([grid.cells()[i] for i in members],
                                     [(0, chat_column, 2, 1), (2, chat_column, 2, 1)])
                    wheel(120)
                    self.assertEqual([grid.cells()[i] for i in members], expected)
                wheel(120)
                self.assertEqual([grid.cells()[i] for i in members], before)
                self.assertEqual(snap_grid.validate(size, grid.cells()), grid.cells())
                self.assertEqual(panes.rendered(), [panel])
                self.assertIs(panes.target(panel), video)
                self.assertEqual(wall.layout_ratios()[layout]['grid'], grid.cells())

    def test_custom_grid16_exchanges_a_large_video_with_a_row_or_block_of_small_videos(self):
        from ddm import snap_grid, snap_grid_moves

        rooms = [dict(room_id=str(1001 + i), uname=f'主播 {i + 1}', live=i < 2) for i in range(6)]
        window = self.window(rooms, offscreen=True, layout_id='custom_grid16')
        wall, session = window.wall, window.sidebar.drag_session
        grid, video = wall.snap_grid, wall.tiles[0]
        small = {1: (2, 0, 1, 1), 2: (2, 1, 1, 1), 3: (3, 0, 1, 1), 4: (3, 1, 1, 1)}
        before = snap_grid_moves.apply(4, grid.cells(), {0: (0, 0, 2, 2), **small, 5: (1, 3, 1, 1)}, grid.occupied())
        self.assertIsNotNone(before)
        units = grid.drag_units()
        tiles = tuple(wall.tiles[:6])
        room_ids = [tile.room['room_id'] for tile in tiles]
        for rows, marked in ((1, True), (2, True), (2, False)):
            with self.subTest(rows=rows, marked=marked):
                grid._commit(before)
                saved = QSignalSpy(wall.layoutRatiosChanged)
                mime = QMimeData()
                mime.setData(TILE_MIME, video.room['room_id'].encode())
                press = video.mapFrom(wall, units[(2 - rows) * 4].center())
                if marked:
                    self.assertTrue(grid.mark_drag(mime, video, press))

                with patch('ddm.sidebar_drag.widget_at', return_value=video) as hit:
                    try:
                        self.assertTrue(session.start(video, mime, QPixmap(), QPoint(), video.mapToGlobal(press)))
                        hit.return_value = tiles[1].video
                        small_rect = units[8]
                        center = small_rect.center()
                        inset_x, inset_y = small_rect.width() // 5, small_rect.height() // 5
                        edge = small_rect.topLeft()
                        if rows == 1:
                            session.position = wall.mapToGlobal(edge)
                            with patch.dict(tiles[2].room, room_id=''):
                                session._update_target()
                                self.assertEqual(grid.guide.action, 'outside')
                                self.assertEqual(len(grid.guide.secondary), 1)

                        inside_points = (center, QPoint(small_rect.left() + inset_x, center.y()),
                                         QPoint(small_rect.right() - inset_x, center.y()),
                                         QPoint(center.x(), small_rect.top() + inset_y),
                                         QPoint(center.x(), small_rect.bottom() - inset_y))
                        for point in inside_points:
                            session.position = wall.mapToGlobal(point)
                            session._update_target()
                            self.assertEqual(grid.guide.target, small_rect)
                            self.assertEqual(grid.guide.action, 'inside')
                            self.assertEqual(grid.guide.accessibleName(), '内部交换')
                            self.assertEqual(grid.guide.secondary, ())
                            self.assertEqual(grid.cells(), before)

                        gap = (small_rect.right() + units[9].left()) // 2
                        hit.return_value = wall
                        session.position = wall.mapToGlobal(QPoint(gap, center.y()))
                        session._update_target()
                        self.assertEqual(grid.guide.action, 'outside')

                        hit.return_value = tiles[1].video
                        outside_points = (QPoint(small_rect.left(), center.y()), QPoint(small_rect.right(), center.y()),
                                          QPoint(center.x(), small_rect.top()), QPoint(center.x(), small_rect.bottom()),
                                          small_rect.topRight(), small_rect.bottomRight(), small_rect.bottomLeft(), edge)
                        for point in outside_points:
                            session.position = wall.mapToGlobal(point)
                            session._update_target()
                            self.assertIs(session.target, wall)
                            self.assertEqual(grid.guide.action, 'outside')
                            self.assertEqual(grid.guide.accessibleName(), '外部换位')
                            self.assertEqual(grid.guide.target, units[rows * 4].united(units[rows * 4 + 5]))
                            self.assertEqual(grid.guide.secondary, (units[0].united(units[(rows - 1) * 4 + 1]),))
                            self.assertEqual(grid.cells(), before)
                        self.assertTrue(session.finish())
                    finally:
                        session.cancel()

                expected = list(before)
                expected[0] = (rows, 0, 2, 2)
                for index, (row, col, height, width) in small.items():
                    if row < 2 + rows:
                        expected[index] = (row - 2, col, height, width)
                self.assertEqual(grid.cells(), expected)
                self.assertEqual(snap_grid.validate(4, expected), expected)
                self.assertEqual(saved.count(), 1)
                self.assertEqual(tuple(wall.tiles[:6]), tiles)
                self.assertEqual([tile.room['room_id'] for tile in tiles], room_ids)

    def test_video_drop_in_legacy_layout_can_relink_or_swap_without_relinking(self):
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        window._on_layout_changed('dm_main2')
        cell = wall._danmaku_cell
        owner, video = wall.tiles[:2]
        destination = panes.cell_for_tile(video)
        self.assertFalse(panes.custom)
        self.drop_video(wall.danmaku, video, cell)
        self.assertEqual(panes.bindings(), {cell: video})
        self.assertIs(panes.cell_tiles()[destination], video)
        window._on_layout_changed('dm_main2')
        self.assertIs(panes.target(wall.danmaku), owner)

        window.settings['danmaku_drag_linked_swap'] = True
        self.drop_video(wall.danmaku, video, cell)
        self.assertEqual(panes.bindings(), {destination: owner})
        self.assertIs(panes.cell_tiles()[cell], video)
        self.assertIs(panes.panels[destination], wall.danmaku)

    def test_video_drop_swaps_only_the_hit_cell_of_a_merged_pane(self):
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        owner, video = wall.tiles[:2]
        window.settings['danmaku_drag_linked_swap'] = True
        window.configure_wall_panes({2: owner, 3: owner})
        merged, = panes.rendered()
        self.drop_video(merged, video, 2)
        self.assertEqual(panes.bindings(), {1: owner, 3: owner})
        self.assertIs(panes.cell_tiles()[2], video)
        self.assertTrue(video.isVisible())

    def test_explicit_layout_selection_resets_manual_panes_including_current_layout(self):
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        window.configure_wall_panes({3: wall.tiles[0]})
        window._on_layout_changed('1x2')
        window._on_layout_changed('2x2')
        self.assertFalse(panes.bindings())
        self.assertTrue(all(tile.isVisible() for tile in wall.tiles[:4]))
        window.configure_wall_panes({3: wall.tiles[0]})
        window._on_layout_changed('2x2')
        self.assertFalse(panes.bindings())
        window._on_layout_changed('dm_main2')
        default = layouts.danmaku_cell('dm_main2')
        window.configure_wall_panes({0: -1})
        window._on_layout_changed('dm_main2')
        self.assertFalse(panes.custom)
        self.assertEqual(set(panes.bindings()), {default})
        self.assertIs(panes.panels[default], wall.danmaku)

    def test_merged_pane_context_menu_restores_only_the_clicked_cell(self):
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        source = wall.tiles[0]
        window.configure_wall_panes({2: source})
        original = panes.panels[2]
        client = window._danmaku_clients['1001']
        client.message.emit(dict(kind='danmaku', text='合并前消息'))
        window.configure_wall_panes({2: source, 3: source})
        merged, = panes.rendered()
        self.assertIs(merged, original)
        self.assertEqual(merged._blocks[-1]['text'], '合并前消息')
        self.assertEqual(merged.geometry(), panes.rectangles[2].united(panes.rectangles[3]))
        self.assertEqual(set(panes.cells_for(2)), {2, 3})
        wall.set_fullscreen_tile(source)
        window.sync_danmaku()
        self.assertTrue(all(panel.isHidden() for panel in panes.all_panels()))
        wall.set_fullscreen_tile(None)
        window.sync_danmaku()
        self.assertIs(panes.rendered()[0], merged)
        self.assertEqual(merged._blocks[-1]['text'], '合并前消息')
        panes.room_dropped(merged, '1002')
        self.assertTrue(all(tile is wall.tiles[1] for tile in panes.bindings().values()))
        self.assertEqual(len(panes.rendered()), 1)
        source = wall.tiles[1]
        for clicked, remaining in ((2, 3), (3, 2)):
            with self.subTest(clicked=clicked):
                window.configure_wall_panes({2: source, 3: source})
                merged, = panes.rendered()
                window._danmaku_clients['1002'].message.emit(dict(kind='danmaku', text='保留的消息'))
                viewport = merged.body.viewport()
                point = wall.mapToGlobal(panes.rectangles[clicked].center())
                event = QContextMenuEvent(QContextMenuEvent.Mouse, viewport.mapFromGlobal(point), point)

                def restore(cell, _point):
                    menu = panes.create_menu(cell)
                    self.addCleanup(menu.deleteLater)
                    self.assertEqual([action.text() for action in menu.actions()], ['切换为画面', '跟随主画面'])
                    menu.actions()[0].trigger()

                with patch.object(panes, 'open_menu', side_effect=restore):
                    self.app.sendEvent(viewport, event)
                self.assertEqual(panes.bindings(), {remaining: source})
                self.assertTrue(panes.cell_tiles()[clicked].isVisible())
                self.assertFalse(panes.cell_tiles()[clicked].room.get('room_id'))
                self.assertIs(panes.rendered()[0], merged)
                self.assertEqual(merged._blocks[-1]['text'], '保留的消息')
                self.assertEqual(merged.geometry(), panes.rectangles[remaining])

    def test_corner_right_column_merges_across_independently_allocated_rows(self):
        window = self.wall_window()
        window._on_layout_changed('corner')
        wall, panes = window.wall, window.wall.pane_danmaku
        source = wall.tiles[0]
        window.configure_wall_panes({1: source, 2: source, 5: source})
        for width in (1200, 1401):
            with self.subTest(width=width):
                wall.reset_corner_ratios()
                window.resize(width, 900)
                self.app.processEvents()
                wall.relayout(force=True)
                window.sync_danmaku()
                self.assertEqual(panes.rectangles[1].left(), panes.rectangles[5].left())
                # A small independent drag may offset the column without covering a video.
                area = wall._corner_area()
                gap = wall.grid.spacing()
                wall._corner_width_ratio = (panes.rectangles[1].left() - area.left() - gap + 2) / (area.width() - gap)
                wall.relayout(force=True)
                self.assertNotEqual(panes.rectangles[1].left(), panes.rectangles[5].left())
                merged, = panes.rendered()
                expected = panes.rectangles[1].united(panes.rectangles[2]).united(panes.rectangles[5])
                self.assertEqual(merged.geometry(), expected)
                self.assertEqual(set(panes.cells_for(5)), {1, 2, 5})
                for cell in (0, 3, 4):
                    self.assertFalse(merged.geometry().intersects(panes.rectangles[cell]))
        client = window._danmaku_clients['1001']
        client.message.emit(dict(kind='danmaku', text='环绕布局单份消息'))
        self.assertEqual(sum(event.get('text') == '环绕布局单份消息' for event in merged._blocks), 1)
        panes.request(5, video=True)
        self.assertEqual(set(panes.bindings()), {1, 2})
        self.assertTrue(wall.tiles[5].isVisible())
        self.assertTrue(all(not wall.tiles[cell].isVisible() for cell in (1, 2)))

    def test_corner_default_rows_align_without_overriding_independent_ratios(self):
        wall = WallGrid([], layout_id='corner')
        self.addCleanup(wall.deleteLater)
        self.addCleanup(wall.close)
        wall.show()
        for width in (1200, 1401, 3840):
            with self.subTest(width=width):
                wall.resize(width, 900)
                self.app.processEvents()
                wall.relayout(force=True)
                self.assertEqual(wall.tiles[1].x(), wall.tiles[5].x())
                self.assertEqual(wall.tiles[0].geometry().right(), wall.tiles[4].geometry().right())
        wall.restore_corner_ratios(dict(width=.6, bottom=[.3, .7]))
        self.assertEqual(wall.corner_ratios()['width'], .6)
        self.assertEqual(wall.corner_ratios()['bottom'], [.3, .7])
        self.assertNotEqual(wall.tiles[1].x(), wall.tiles[5].x())
        wall.reset_corner_ratios()
        self.assertEqual(wall.tiles[1].x(), wall.tiles[5].x())
        main = wall.tiles[0].geometry()
        wall.restore_corner_ratios(dict(width=2 / 3, bottom=[.3, .7]))
        self.assertEqual(wall.tiles[0].geometry(), main)

    def drag_source_over(self, panes, origin, cells, *, check, cancel=None, reenter=False):
        anchor = origin.source_picker.anchor
        drag = panes.source_drag
        wall = panes.wall

        def hit(point):
            return next((panel.body.viewport() for panel in panes.rendered() if panel.isVisible()
                         and panel.rect().contains(panel.mapFromGlobal(point))), None)

        def send(kind, point, button, buttons):
            event = QMouseEvent(kind, QPointF(anchor.mapFromGlobal(point)), QPointF(point),
                                button, buttons, Qt.NoModifier)
            self.app.sendEvent(anchor, event)

        with patch('ddm.pane_source_drag.widget_at', side_effect=hit):
            QTest.mousePress(anchor, Qt.LeftButton, pos=anchor.rect().center())
            for cell in cells:
                point = wall.mapToGlobal(panes.rectangles[cell].center())
                send(QEvent.MouseMove, point, Qt.NoButton, Qt.LeftButton)
                self.assertTrue(drag.dragging)
                check(cell)
            if cancel == 'outside' or reenter:
                outside = wall.mapToGlobal(QPoint(-20, -20))
                send(QEvent.MouseMove, outside, Qt.NoButton, Qt.LeftButton)
                self.assertTrue(drag.dragging)
                self.assertFalse(any(mark.isVisible() for mark in drag.marks.values()))
                if reenter:
                    send(QEvent.MouseMove, point, Qt.NoButton, Qt.LeftButton)
                    check(cells[-1])
                else:
                    point = outside
            elif cancel == 'origin':
                point = anchor.mapToGlobal(anchor.rect().center())
                send(QEvent.MouseMove, point, Qt.NoButton, Qt.LeftButton)
                self.assertTrue(drag.dragging)
                self.assertFalse(any(mark.isVisible() for mark in drag.marks.values()))
            elif cancel == 'escape':
                QTest.keyClick(anchor, Qt.Key_Escape)
            send(QEvent.MouseButtonRelease, point, Qt.LeftButton, Qt.NoButton)
        self.assertFalse(drag.dragging)
        self.assertFalse(origin.source_picker.expanded)
        self.assertEqual(drag.clear_timer.isActive(), cancel is None)
        if cancel:
            self.assertFalse(drag.marks)

    def test_drag_from_source_avatar_copies_to_each_passed_pane(self):
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        window._on_layout_changed('3x3')
        first, second, third = wall.tiles[:3]
        before = {3: first, 4: second, 5: third, 8: -1}
        window.configure_wall_panes(before)
        origin = panes.panels[3]
        picker = origin.source_picker
        QTest.mouseClick(picker.anchor, Qt.LeftButton)
        self.assertTrue(picker.expanded)
        self.assertEqual(panes.bindings(), before)
        picker.set_expanded(False, animate=False)

        def check(_cell):
            self.assertEqual(panes.bindings(), before)
            self.assertIs(panes.target(panes.panels[4]), second)
            self.assertIs(panes.target(panes.panels[5]), third)
            marks = panes.source_drag.marks
            for cell in (4, 5):
                self.assertTrue(marks[panes.panels[cell]].isVisible())
                self.assertEqual(marks[panes.panels[cell]].text, '待切换主播')

        with patch.object(panes, 'apply', wraps=panes.apply) as apply:
            for cancel in ('outside', 'origin', 'escape'):
                self.drag_source_over(panes, origin, (5,), check=check, cancel=cancel)
                self.assertEqual(panes.bindings(), before)
            apply.assert_not_called()
            self.drag_source_over(panes, origin, (5,), check=check, reenter=True)
            apply.assert_called_once()
        self.assertEqual(panes.bindings(), {3: first, 4: first, 5: first, 8: -1})
        self.assertEqual(panes.cells_for(3), (3, 4, 5))
        self.assertEqual({mark.text for mark in panes.source_drag.marks.values()}, {'已切换主播'})
        QTest.qWait(panes.source_drag.clear_timer.interval() + 60)
        self.assertFalse(panes.source_drag.marks)

    def test_drag_from_source_avatar_backtracks_without_changing_the_retracted_pane(self):
        window = self.wall_window()
        panes = window.wall.pane_danmaku
        window._on_layout_changed('3x3')
        first, second, third = window.wall.tiles[:3]
        before = {3: first, 4: second, 5: third}
        window.configure_wall_panes(before)
        origin, previous, last = (panes.panels[cell] for cell in (3, 4, 5))

        def check(cell):
            self.assertEqual(panes.bindings(), before)
            visible = {panel for panel, mark in panes.source_drag.marks.items() if mark.isVisible()}
            self.assertEqual(visible, {previous, last} if cell == 5 else {previous})

        self.drag_source_over(panes, origin, (5, 4), check=check)
        self.assertEqual(panes.bindings(), {3: first, 4: first, 5: third})
        self.assertEqual(panes.cells_for(3), (3, 4))
        self.assertNotIn(last, panes.source_drag.marks)

    def test_drag_from_unassigned_avatar_clears_and_merges_adjacent_panes(self):
        from ddm.pane_danmaku import decode_panels, validate_panels

        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        window._on_layout_changed('3x3')
        second = wall.tiles[1]
        before = {3: -1, 4: second, 5: -1}
        window.configure_wall_panes(before)
        origin = panes.panels[3]

        def check(cell):
            self.assertEqual(panes.bindings(), before)
            self.assertEqual(panes.cells_for(3), (3,))
            self.assertEqual(panes.source_drag.marks[panes.panels[cell]].text, '待清空所属')

        self.drag_source_over(panes, origin, (4,), check=check, cancel='outside')
        self.assertEqual(panes.bindings(), before)
        self.drag_source_over(panes, origin, (4,), check=check)
        self.assertEqual(panes.cells_for(3), (3, 4))
        self.assertEqual(panes.cells_for(5), (5,))
        self.assertTrue(all(panes.target(panel) is None for panel in panes.rendered()))
        self.assertEqual({mark.text for mark in panes.source_drag.marks.values()}, {'已清空所属'})
        saved = panes.state()['3x3']
        self.assertEqual(saved[0]['unassigned_group'], saved[1]['unassigned_group'])
        self.assertEqual(saved[2], {'cell': 5, 'source': -1})
        self.assertEqual(window.room_preset_control.snapshot()['layout']['panels'], saved)
        window.configure_wall_panes(decode_panels(validate_panels(saved, 9), lambda source: source))
        self.assertEqual(panes.cells_for(3), (3, 4))
        self.assertEqual(panes.cells_for(5), (5,))

        before = {3: -1, 4: -1, 5: -1}
        window.configure_wall_panes(before)
        self.assertEqual(len(panes.rendered()), 3)
        self.drag_source_over(panes, panes.panels[3], (4,), check=check)
        self.assertEqual(panes.cells_for(3), (3, 4))
        self.assertEqual(panes.cells_for(5), (5,))

    def add_mixed_room(self, panel, tile):
        picker = panel.source_picker
        picker.mix_button.click()
        picker.buttons[tile].click()
        return picker

    def test_mixed_panes_merge_by_rooms_in_either_order_and_keep_one_message_stream(self):
        window = self.wall_window()
        window.layout_presets.select_builtin('custom_grid16')
        wall, panes = window.wall, window.wall.pane_danmaku
        first, second = wall.tiles[:2]
        window.configure_wall_panes({6: first, 10: second})
        top, bottom = panes.panels[6], panes.panels[10]
        self.add_mixed_room(top, second)
        picker = self.add_mixed_room(bottom, first)
        self.assertEqual(panes.cells_for(6), (6, 10))
        self.assertEqual(panes.rendered(), [bottom])
        self.assertEqual(bottom.geometry(), panes.rectangles[6].united(panes.rectangles[10]))
        self.assertIs(panes.target(top), first)
        self.assertIs(panes.target(bottom), second)
        picker.send_targets.buttons['1001'].click()
        window.sync_danmaku()
        self.assertEqual(panes.rendered(), [bottom])
        self.assertIs(panes.send_target(bottom), first)
        for room_id in ('1001', '1002'):
            window._danmaku_clients[room_id].message.emit(dict(text=room_id))
        self.assertEqual([event['text'] for event in bottom._blocks], ['1001', '1002'])

        picker.send_targets.buttons['1002'].click()
        panes.request(10, video=True)
        self.assertIs(panes.panels[6], bottom)
        self.assertIs(panes.target(bottom), first)
        self.assertEqual(picker.mix.active, ('1002',))
        self.assertEqual([event['text'] for event in bottom._blocks], ['1001', '1002'])
        self.assertIs(panes.send_target(bottom), second)
        self.assertEqual(bottom._tile_controls.room_id(), '1002')

    def test_mixed_panes_with_same_primary_require_the_same_remaining_rooms(self):
        window = self.wall_window()
        window._on_layout_changed('3x3')
        wall, panes = window.wall, window.wall.pane_danmaku
        first, second, third = wall.tiles[:3]
        window.configure_wall_panes({4: first, 5: -1})
        left = self.add_mixed_room(panes.panels[4], second)
        right = self.add_mixed_room(panes.panels[5], first)
        self.assertEqual(len(panes.rendered()), 2)
        right.buttons[third].click()
        self.assertEqual(len(panes.rendered()), 2)
        left.buttons[third].click()
        self.assertEqual(len(panes.rendered()), 2)
        right.buttons[second].click()
        self.assertEqual(panes.cells_for(4), (4, 5))
        self.assertEqual(right.mix.active, ('1003', '1002'))
        window.sync_danmaku()
        self.assertEqual(panes.cells_for(4), (4, 5))

        third_room = dict(third.room)
        third.set_room({**third_room, 'supports_live_danmaku': False})
        window.sync_danmaku()
        self.assertEqual(panes.cells_for(4), (4, 5))
        self.assertEqual(right.mix.active, ('1002',))
        third.set_room(third_room)
        window.sync_danmaku()
        self.assertEqual(panes.cells_for(4), (4, 5))
        self.assertEqual(right.mix.active, ('1002',))

    def test_editing_merged_mixed_panes_changes_the_whole_group(self):
        window = self.wall_window()
        window._on_layout_changed('3x3')
        wall, panes = window.wall, window.wall.pane_danmaku
        first, second, third = wall.tiles[:3]
        window.configure_wall_panes({4: first, 5: second})
        self.add_mixed_room(panes.panels[4], second)
        picker = self.add_mixed_room(panes.panels[5], first)
        self.assertEqual(panes.cells_for(4), (4, 5))
        picker.buttons[first].click()
        self.assertEqual(panes.cells_for(4), (4, 5))
        self.assertEqual(picker.mix.active, ())
        self.assertIs(panes.target(picker.panel), second)
        picker.buttons[third].click()
        self.assertEqual(panes.cells_for(4), (4, 5))
        self.assertEqual(picker.mix.active, ('1003',))
        picker.buttons[second].click()
        self.assertEqual(panes.cells_for(4), (4, 5))
        self.assertIs(panes.target(picker.panel), third)

    def test_rebinding_merged_panes_keeps_one_selection_and_releases_removed_cells(self):
        window = self.wall_window()
        window._on_layout_changed('3x3')
        wall, panes = window.wall, window.wall.pane_danmaku
        first, second, third = wall.tiles[:3]
        window.configure_wall_panes({4: first, 5: second, 8: -1})
        self.add_mixed_room(panes.panels[4], second)
        picker = self.add_mixed_room(panes.panels[5], first)
        panes.room_dropped(picker.panel, '1003')
        self.assertEqual(panes.cells_for(4), (4, 5))
        self.assertIs(panes.target(picker.panel), third)
        self.assertEqual(picker.mix.active, ('1001',))
        panes.request(4, video=True)
        panes.request(4, -1)
        self.assertEqual(panes.panels[4].source_picker.mix.active, ())
        self.assertEqual(picker.mix.active, ('1001',))
        panes.commit_source_drag(panes.panels[8], {picker.panel}, -1)
        self.assertEqual(panes.cells_for(5), (5, 8))
        self.assertEqual(picker.mix.selected, ())

    def test_rectangular_merges_never_cover_unrelated_cells_and_follow_source_changes(self):
        window = self.wall_window()
        window.settings['pane_danmaku_follows_room'] = False
        wall, panes = window.wall, window.wall.pane_danmaku
        window._on_layout_changed('3x3')
        first, second = wall.tiles[:2]
        cases = [({3: first, 4: first}, 1), ({3: first, 6: first}, 1),
                 ({3: first, 4: first, 6: first, 7: first}, 1),
                 ({3: first, 7: first}, 2), ({3: first, 4: second}, 2),
                 ({3: -1, 4: -1}, 2), ({3: first, 4: first, 6: first}, 2)]
        for bindings, count in cases:
            with self.subTest(cells=tuple(bindings), count=count):
                window.configure_wall_panes(bindings)
                self.assertEqual(len(panes.rendered()), count)
                for panel in panes.rendered():
                    for cell, rect in panes.rectangles.items():
                        if cell not in bindings:
                            self.assertFalse(panel.geometry().intersects(rect))
        window.configure_wall_panes({3: first, 4: second})
        second.set_room(dict(first.room))
        window.sync_danmaku()
        self.assertEqual(len(panes.rendered()), 1)
        second.set_room(dict(room_id='2002', uname='换台', live=True))
        window.sync_danmaku()
        self.assertEqual(len(panes.rendered()), 2)
        self.assertEqual({panel._linked_room_id for panel in panes.rendered()}, {'1001', '2002'})
        second.set_room(None)
        window.sync_danmaku()
        self.assertEqual(len(panes.rendered()), 2)
        self.assertEqual(panes.panels[4]._linked_room_id, '')

    def test_custom_grids_merge_adjacent_chat_and_leave_vacant_cells_clear(self):
        for layout, size in (('custom_grid9', 3), ('custom_grid16', 4)):
            with self.subTest(layout=layout):
                window = self.window([dict(room_id='1001', uname='主播', live=True)], offscreen=True)
                window.layout_presets.select_builtin(layout)
                wall, panes = window.wall, window.wall.pane_danmaku
                source = wall.tiles[0]
                top, bottom = 2, size + 2
                window.configure_wall_panes({top: source})
                original, = panes.rendered()
                client = window._danmaku_clients['1001']
                client.message.emit(dict(text='合并前消息'))

                window.configure_wall_panes({top: source, bottom: source})
                merged, = panes.rendered()
                self.assertIs(merged, original)
                self.assertTrue(merged.isVisible())
                self.assertTrue(panes.panels[bottom].isHidden())
                self.assertEqual(merged.geometry(), panes.rectangles[top].united(panes.rectangles[bottom]))
                self.assertIs(window._danmaku_clients['1001'], client)
                client.message.emit(dict(text='合并后消息'))
                self.assertEqual([event['text'] for event in merged._blocks], ['合并前消息', '合并后消息'])

                window.configure_wall_panes({1: source, top: source, bottom: source})
                self.assertEqual(len(panes.rendered()), 2)
                vacant = panes.rectangles[size + 1]
                self.assertFalse(any(panel.geometry().intersects(vacant) for panel in panes.rendered()))

    def test_delete_removes_only_the_hovered_custom_chat_cell(self):
        window = self.window([dict(room_id='1001', uname='主播', live=True)], offscreen=True)
        window.layout_presets.select_builtin('custom_grid9')
        wall, panes = window.wall, window.wall.pane_danmaku
        source = wall.tiles[0]
        window.configure_wall_panes({2: source, 5: source})
        merged = panes.panels[5]
        client = window._danmaku_clients['1001']
        client.message.emit(dict(text='保留的弹幕'))
        self.app.setActiveWindow(window)
        merged.body.setFocus()
        self.app.processEvents()

        for clicked, remaining in ((5, {2: source}), (2, {})):
            point = panes.rectangles[clicked].center()
            with patch('ddm.app_shortcuts.QCursor.pos', return_value=wall.mapToGlobal(point)):
                QTest.keyClick(merged.body, Qt.Key_Delete)
            self.assertEqual(panes.bindings(), remaining)
            self.assertIsNotNone(wall.snap_grid.vacant_unit_at(point))
            self.assertTrue(source.isVisible())
            self.assertEqual(source.room['room_id'], '1001')
            if remaining:
                self.assertEqual(panes.rendered(), [merged])
                self.assertEqual(merged._blocks[-1]['text'], '保留的弹幕')
        self.assertFalse(panes.rendered())

    def test_state_and_named_presets_restore_type_links_and_backing_slots(self):
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        first, second = wall.tiles[:2]
        window.configure_wall_panes({2: first, 3: second})
        snapshot = window.room_preset_snapshot()
        self.assertEqual(snapshot['layout']['panels'], [dict(cell=2, source=0), dict(cell=3, source=1)])
        self.assertEqual(len(snapshot['slots']), 4)
        key = window.save_room_preset('双路弹幕')
        window.configure_wall_panes({})
        self.assertTrue(window.apply_room_preset(key))
        self.assertEqual(window.room_preset_snapshot(), snapshot)
        state = window.current_state()
        state["settings"]["danmaku_font_size"] = 18
        # A software restart creates a fresh QApplication in a new process.
        with tempfile.TemporaryDirectory(prefix='ddm-pane-state-') as directory:
            state_file = Path(directory) / 'state.json'
            state_file.write_text(json.dumps(state), encoding='utf-8')
            result = subprocess.run([sys.executable, str(Path(__file__).parent / 'checks/bootstrap.py'),
                str(Path(__file__).resolve()), '--restore-state', str(state_file)],
                capture_output=True, text=True, encoding='utf-8', timeout=45)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('PASS: fresh-process pane restoration', result.stdout)
        invalid = deepcopy(snapshot)
        invalid['layout']['panels'][0]['source'] = 3
        with self.assertRaises(ValueError):
            room_presets.validate(invalid)

    @unittest.skipUnless(NATIVE, 'Windows native floating window ownership check')
    def test_native_bottom_bar_stays_below_float_when_controls_reappear(self):
        import ctypes
        from ctypes import wintypes

        window = self.wall_window()
        window.settings.update(windowed_transparent_controls=True, windowed_auto_hide_controls=True,
                               danmaku_float_glass_enabled=True, danmaku_float_glass_opacity=60)
        panes = window.wall.pane_danmaku
        tile = window.wall.tiles[0]
        tile._layout_areas()
        tile.set_controls_visible(True)
        bar = tile.bottom
        self.assertTrue(bar.isVisible() and bar.qt_composited)
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(tile)
        floating, = panes.floating_windows()
        user32 = ctypes.windll.user32
        user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
        user32.GetWindow.restype = wintypes.HWND

        def assert_bar_behind_float(window):
            handle = int(window.winId())
            above = user32.GetWindow(int(bar.winId()), 3)  # GW_HWNDPREV
            while above and above != handle:
                above = user32.GetWindow(above, 3)
            self.assertEqual(above, handle, 'Native controls were raised over the floating chat')

        floating.resize(max(200, bar.width() // 2), 180)
        floating.move(bar.geometry().topLeft() - QPoint(30, 130))
        self.app.processEvents()
        self.assertTrue(floating.geometry().intersects(bar.geometry()))
        floating.raise_()
        assert_bar_behind_float(floating)
        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(window.wall.tiles[1])
        other, = (item for item in panes.floating_windows() if item is not floating)
        other.move(floating.pos() + QPoint(40, 18))
        other.raise_()
        tile.set_controls_visible(False)
        self.assertTrue(bar.isHidden() or bar.windowOpacity() == 0,
                        'An unfocused composited bar may stay mapped and transparent')
        tile.set_controls_visible(True)
        self.app.processEvents()
        self.assertTrue(bar.isVisible())
        self.assertEqual(bar.windowOpacity(), 1)
        assert_bar_behind_float(floating)
        assert_bar_behind_float(other)
        self.assertTrue(bar.mask().contains(QPoint(bar.width() - 18, bar.height() // 2)))
        bar.hide()
        bar.show()
        self.app.processEvents()
        assert_bar_behind_float(floating)
        assert_bar_behind_float(other)
        QTest.mouseClick(other.pin, Qt.LeftButton)
        tile.raise_overlays()
        assert_bar_behind_float(floating)
        assert_bar_behind_float(other)
        user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.GetWindowLongW.restype = ctypes.c_long
        self.assertFalse(user32.GetWindowLongW(int(bar.winId()), -20) & 0x8)

    @unittest.skipUnless(NATIVE, 'Windows native floating window ownership check')
    def test_native_detached_fullscreen_keeps_only_pinned_floats_above_video(self):
        self.check_native_fullscreen_float_layer(detached=True)

    @unittest.skipUnless(NATIVE, 'Windows native floating window ownership check')
    def test_native_main_window_fullscreen_keeps_only_pinned_floats_above_video(self):
        self.check_native_fullscreen_float_layer(detached=False)

    def check_native_fullscreen_float_layer(self, *, detached):
        import ctypes
        from ctypes import wintypes
        from types import SimpleNamespace
        from ddm.video_danmaku_quick import QuickDanmakuLayer

        window = self.wall_window()
        window.setAttribute(Qt.WA_ShowWithoutActivating)
        wall, panes = window.wall, window.wall.pane_danmaku
        source, other = wall.tiles[:2]
        overlay = SimpleNamespace(parent=wall, _presentation_window=None)

        user32 = ctypes.windll.user32
        user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
        user32.GetWindow.restype = wintypes.HWND
        user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.GetWindowLongW.restype = ctypes.c_long

        def assert_above(upper, lower):
            above = user32.GetWindow(lower, 3)  # GW_HWNDPREV
            while above and above != upper:
                above = user32.GetWindow(above, 3)
            self.assertEqual(above, upper)

        with patch.object(DanmakuFloatWindow, 'show', show_float_offscreen):
            panes.open_for_tile(source)
            panel, = panes.floating
            floating = panes.floating[panel].window
            handle = int(floating.winId())
            self.assertFalse(user32.GetWindowLongW(handle, -20) & 0x8)  # GWL_EXSTYLE / WS_EX_TOPMOST
            QTest.mouseClick(floating.pin, Qt.LeftButton)
            self.assertTrue(user32.GetWindowLongW(handle, -20) & 0x8)
            self.assertEqual(int(floating.winId()), handle)
            enter = window._fullscreen_presentation.enter
            if detached:
                with patch.object(window._fullscreen_presentation, 'enter',
                                  side_effect=lambda tile: enter(tile, FULLSCREEN_RECT)):
                    window._on_fullscreen(source)
            else:
                with patch.dict(os.environ, DDM_FULLSCREEN_WINDOW_CAPTURE='1'):
                    window._on_fullscreen(source)
            try:
                video = int(source.window().winId())
                self.assertEqual(source.isWindow(), detached)
                self.assertTrue(user32.GetWindowLongW(handle, -20) & 0x8)
                self.assertEqual(user32.GetWindow(handle, 4), video)  # GW_OWNER
                assert_above(handle, video)
                self.assertIn(floating, QuickDanmakuLayer._occluding_widgets(overlay))
                source.bottom.raise_()
                assert_above(handle, int(source.bottom.winId()))
                picker = panel.source_picker
                with patch('ddm.motion.enabled', return_value=False):
                    QTest.mouseClick(picker.anchor, Qt.LeftButton)
                    QTest.mouseClick(picker.buttons[other], Qt.LeftButton)
                self.assertIs(panes.target(panel), other)
                QTest.mouseClick(floating.pin, Qt.LeftButton)
                self.assertFalse(user32.GetWindowLongW(handle, -20) & 0x8)
                floating.raise_()
                self.assertTrue(floating.isVisible())
                assert_above(video, handle)
                self.assertNotIn(floating, QuickDanmakuLayer._occluding_widgets(overlay))
                case = self

                class ChatMenu(QMenu):
                    def exec(menu, _position):
                        action = next((action for action in menu.actions() if action.data() == 'danmaku_float'), None)
                        case.assertIsNotNone(action, 'Fullscreen right-click must offer to open the chat')
                        case.assertTrue(action.isEnabled())
                        action.trigger()

                point = source.rect().center()
                event = QContextMenuEvent(QContextMenuEvent.Mouse, point, source.mapToGlobal(point))
                with patch('ddm.tile_widgets.QMenu', ChatMenu):
                    source.contextMenuEvent(event)
                extra, = (entry.window for item, entry in panes.floating.items() if item is not panel)
                self.app.processEvents()
                extra_handle = int(extra.winId())
                self.assertTrue(extra.pin.isChecked())
                self.assertTrue(user32.GetWindowLongW(extra_handle, -20) & 0x8)
                self.assertEqual(user32.GetWindow(extra_handle, 4), video)
                source.window().raise_()  # Another click on the video must not cover the chat.
                source.bottom.raise_()
                assert_above(extra_handle, video)
                assert_above(extra_handle, int(source.bottom.winId()))
                QTest.mouseClick(extra.pin, Qt.LeftButton)
                assert_above(video, extra_handle)
                with patch('ddm.tile_widgets.QMenu', ChatMenu):
                    source.contextMenuEvent(event)
                self.assertEqual(len(panes.floating), 2)
                self.assertEqual(int(extra.winId()), extra_handle)
                self.assertTrue(extra.pin.isChecked())
                assert_above(extra_handle, video)
                if not detached:
                    user32.IsWindowVisible.argtypes = (wintypes.HWND,)
                    user32.IsWindowVisible.restype = wintypes.BOOL
                    window.hide()
                    self.app.processEvents()
                    self.assertFalse(user32.IsWindowVisible(handle))
                    window.show()
                    self.app.processEvents()
                    self.assertTrue(user32.IsWindowVisible(handle))
                    assert_above(video, handle)
                    state = window.windowState()
                    window.setWindowState(state | Qt.WindowMinimized)
                    self.app.processEvents()
                    self.assertFalse(user32.IsWindowVisible(handle))
                    window.setWindowState(state)
                    self.app.processEvents()
                    self.assertTrue(user32.IsWindowVisible(handle))
                    assert_above(video, handle)
                assert_above(int(extra.winId()), video)
                self.assertIn(extra, QuickDanmakuLayer._occluding_widgets(overlay))
            finally:
                window._exit_fullscreen()
            self.assertEqual(int(floating.winId()), handle)
            for entry in panes.floating.values():
                self.assertEqual(user32.GetWindow(int(entry.window.winId()), 4), int(window.winId()))

    @unittest.skipUnless(NATIVE, 'Windows native window stacking check')
    def test_native_quick_layer_stays_below_moving_chat_without_mask_holes(self):
        import ctypes
        from ctypes import wintypes
        import PySide6
        from ddm.danmaku_float_window import DanmakuFloatWindow
        from selfcheck_mpv import pump

        qt_dir = Path(PySide6.__file__).parent
        with os.add_dll_directory(str(qt_dir)):
            ctypes.WinDLL(str(qt_dir / 'Qt6QuickEffects.dll'))
        window = self.wall_window()
        wall, panes = window.wall, window.wall.pane_danmaku
        origin = wall.mapToGlobal(QPoint())
        layer = wall.ensure_quick_danmaku_layer()
        group = layer.create_group(0, 0, wall.width(), wall.height())
        image = QImage(100, 20, QImage.Format_ARGB32)
        image.fill(QColor('white'))
        layer.add(group, image, 45, 65, image.width(), image.height(), speed=30)
        show = DanmakuFloatWindow.show

        def show_offscreen(floating):
            floating.setAttribute(Qt.WA_ShowWithoutActivating)
            floating.move(origin + QPoint(32 + 20 * len(panes.floating), 40))
            show(floating)

        with patch.object(DanmakuFloatWindow, 'show', show_offscreen):
            for source in wall.tiles[:2]:
                panes.open_for_tile(source)
        pump(self.app, .2)
        floats = [floating.window for floating in panes.floating.values()]
        self.assertEqual(len(floats), 2)
        self.assertTrue(layer.window.isVisible())
        overlay = int(layer.window.winId())
        user32 = ctypes.windll.user32
        user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
        user32.GetWindow.restype = wintypes.HWND

        def assert_above_overlay(floating):
            above = user32.GetWindow(overlay, 3)  # GW_HWNDPREV
            handle = int(floating.winId())
            while above and above != handle:
                above = user32.GetWindow(above, 3)
            self.assertEqual(above, handle)

        for step in range(3):
            floats[0].move(origin + QPoint(75 + step * 35, 55 + step * 12))
            layer.raise_()
            pump(self.app, .05)
            for floating in floats:
                assert_above_overlay(floating)
                point = floating.mapToGlobal(floating.rect().center()) - origin
                self.assertTrue(wall.rect().contains(point))
                self.assertTrue(layer.window.mask().contains(point))
        point = floats[0].mapToGlobal(floats[0].rect().center()) - origin
        with patch('ddm.video_danmaku_quick._stack_below', return_value=False):
            self.assertTrue(layer._update_occlusion())
            self.assertFalse(layer.window.mask().contains(point))
        self.assertTrue(layer._update_occlusion())
        self.assertTrue(layer.window.mask().contains(point))
        for floating in floats:
            floating.close()
        pump(self.app, .08)
        self.assertTrue(layer.window.mask().contains(wall.rect().center()))

    @unittest.skipUnless(NATIVE, 'Windows native local MP4 check')
    def test_native_playback_core_and_hwnd_survive_type_changes_and_hot_swap(self):
        from ddm.player import TilePlayer
        from selfcheck_mpv import ready, pump
        window = self.wall_window()
        source, empty = window.wall.tiles[:2]
        empty.set_room(None)
        with tempfile.TemporaryDirectory(prefix='ddm-chat-panes-') as directory:
            media = Path(directory) / 'silent.mp4'
            subprocess.run([shutil.which('ffmpeg') or 'ffmpeg', '-hide_banner', '-loglevel', 'error',
                '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30', '-t', '10', '-c:v', 'libx264',
                '-preset', 'ultrafast', str(media)], check=True, timeout=30)
            player = TilePlayer(source.video, window, silent=True)
            window.players[source] = player
            try:
                player.play(str(media))
                ready(self.app, player)
                core, handle, generation = player.player, int(source.video.winId()), player.state_generation
                position = player._prop('time-pos') or 0
                window.configure_wall_panes({2: source, 3: source})
                self.assertTrue(window._hot_swap(source, empty))
                pump(self.app, .3)
                self.assertIs(player.player, core)
                self.assertEqual(int(source.video.winId()), handle)
                self.assertGreater(player._prop('time-pos') or 0, position)
                self.assertTrue(all(window.wall.pane_danmaku.target(panel) is source
                                    for panel in window.wall.pane_danmaku.panels.values()))
                panes = window.wall.pane_danmaku
                panel, = panes.rendered()
                panel.float_button.click()
                self.assertTrue(panes.floating[panel].window.isVisible())
                self.assertIs(player.player, core)
                self.assertEqual(int(source.video.winId()), handle)
                panes.floating[panel].window.close()
                window.picture_in_picture.start([window.wall.tiles.index(source)])
                pump(self.app, .3)
                self.assertTrue(all(panel.isHidden() for panel in window.wall.pane_danmaku.all_panels()))
                window.picture_in_picture.restore(activate=True)
                self.assertEqual(len(window.wall.pane_danmaku.rendered()), 1)
                self.assertTrue(window.wall.pane_danmaku.rendered()[0].isVisible())
                window.settings['danmaku_drag_linked_swap'] = True
                panel, = panes.rendered()
                cell, destination = panes.panel_cell(panel), panes.cell_for_tile(source)
                self.drop_video(panel, source, cell)
                self.assertIs(panes.cell_tiles()[cell], source)
                self.assertIs(panes.bindings()[destination], source)
                pump(self.app, .15)
                self.assertIs(player.player, core)
                self.assertEqual(int(source.video.winId()), handle)
                window.configure_wall_panes({})
                self.assertIs(player.player, core)
                self.assertEqual(int(source.video.winId()), handle)
                self.assertEqual(player.state_generation, generation)
            finally:
                window.players.pop(source, None)
                player.release()

    def test_every_preset_accepts_arbitrary_cells_including_portrait_and_corner(self):
        wall = WallGrid([], layout_id='2x2')
        self.addCleanup(wall.deleteLater)
        self.addCleanup(wall.close)
        wall.resize(1200, 900)
        wall.show()
        self.app.processEvents()
        for identifier in layouts.BY_ID:
            with self.subTest(layout=identifier):
                wall.set_layout(identifier)
                count = layouts.capacity(identifier)
                wall.pane_danmaku.apply({0: None, count - 1: None})
                self.app.processEvents()
                widgets = wall._preset_widgets()
                expected = {0, count - 1} if layouts.snap_grid_size(identifier) else set(range(count))
                self.assertEqual(set(widgets), expected)
                self.assertEqual(set(wall.pane_danmaku.panels), {0, count - 1})
                self.assertTrue(all(panel.isVisible() for panel in wall.pane_danmaku.panels.values()))
                self.assertTrue(all(rect.width() > 0 and rect.height() > 0 for rect in
                                    (widget.geometry() for widget in widgets.values())))


def restore_state(path):
    state = json.loads(Path(path).read_text(encoding='utf-8'))
    case = PaneDanmakuTests('test_state_and_named_presets_restore_type_links_and_backing_slots')
    case.setUpClass()
    case.setUp()
    try:
        follows, rooms = config.build_rooms(state)
        window = MainWindow(follows, rooms, layout_id='2x2', state=state)
        window.settings['close_behavior'] = 'exit'
        case.addCleanup(case.close_window, window)
        window.move(-10000, -10000)
        window.show()
        case.app.processEvents()
        panes = window.wall.pane_danmaku
        case.assertEqual(set(panes.panels), {2, 3})
        case.assertTrue(all(panel.font_slider.value() == 18 for panel in panes.panels.values()))
        case.assertEqual([panes.target(panel).room['room_id'] for panel in panes.panels.values()], ['1001', '1002'])
        case.assertEqual(window.current_state()['ui']['pane_layouts'], state['ui']['pane_layouts'])
        print('PASS: fresh-process pane restoration', flush=True)
    finally:
        case.doCleanups()


if __name__ == '__main__':
    if '--restore-state' in sys.argv:
        restore_state(sys.argv[sys.argv.index('--restore-state') + 1])
    elif len(sys.argv) == 1:
        from checks.widget_cases import run_widget_cases
        raise SystemExit(run_widget_cases(PaneDanmakuTests, __file__, ('--native',) if NATIVE else ()))
    else:
        unittest.main(verbosity=2)
