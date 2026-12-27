"""Public tile extensions: attachment, isolation, layout and disposal."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import shiboken6

os.environ.setdefault('DDM_NO_SAVE', '1')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLineEdit, QPushButton, QWidget
from PySide6.QtGui import QImage, QPainter, QPalette
from ddm import plugins as api
from ddm.widgets import DanmakuPanel, Tile, WallGrid
from ddm import theme

APP = QApplication.instance() or QApplication([])


class ControlsTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(hasattr(api, 'TileControl'), 'public tile extension API is missing')
        self.manager = api.PluginManager()
        self.tiles = []
        self.controls = []

    def tearDown(self):
        self.manager.unload()
        for tile in self.tiles:
            tile.close()
            tile.deleteLater()
        APP.processEvents()

    def tile(self, room=None):
        tile = Tile(room or {})
        self.tiles.append(tile)
        tile.show()
        self.manager.attach_tile(tile)
        return tile

    def test_platform_control_waits_for_match_then_keeps_normal_lifecycle(self):
        ctx = api.PluginContext(self.manager, 'provider')
        made, rooms = [], []

        class Control(api.TileControl):
            def __init__(self, context):
                super().__init__(QLineEdit(context.parent))
                made.append(context)
                self.shutdown = Mock()

            def set_room(self, room):
                rooms.append(room)
                self.widget.setVisible(room.get('platform') == 'demo')

        ctx.register_platform_tile_control('demo', 'input', Control, priority=100)
        tile = self.tile({'room_id': '123'})
        self.manager.attach_tile(tile)
        tile.set_room({'platform': 'other', 'room_id': 'other:a'})
        self.assertFalse(made)
        match = {'platform': 'demo', 'room_id': 'demo:1'}
        tile.set_room(match)
        self.assertEqual([c.room for c in made], [match])
        self.assertEqual(rooms, [match])
        controls = tile._plugin_controls
        control = controls.entries[0].control
        self.assertEqual([e.control for e in controls.applicable()], [control])
        tile.set_room({})
        self.assertFalse(controls.applicable())
        tile.set_room(match)
        self.assertEqual(len(made), 1)
        self.assertEqual(len(rooms), 3)
        self.tile(match)
        self.assertEqual(len(made), 2)
        waiting = self.tile()
        self.manager._remove_tile_owner('provider')
        control.shutdown.assert_called_once()
        waiting.set_room(match)
        self.assertEqual(len(made), 2)

    def register(self, owner='demo', priority=0, broken=False):
        controls = self.controls
        class Control(api.TileControl):
            def __init__(self, ctx):
                super().__init__(QLineEdit(ctx.parent), minimum_width=90)
                self.ctx, self.rooms, self.stops = ctx, [], 0
                controls.append(self)
            def set_room(self, room):
                self.rooms.append(dict(room))
                room['mutated'] = True
                self.widget.setVisible(str(room.get('room_id', '')).isdigit())
                if broken:
                    raise ValueError('test update failure')
            def shutdown(self):
                self.stops += 1
        self.manager.register_tile_control(owner, 'edit', Control, priority=priority)

    def test_focus_dispatch_skips_hidden_disabled_and_removed_controls(self):
        class Input(api.TileControl):
            def __init__(self, context):
                super().__init__(QLineEdit(context.parent), minimum_width=90)
            def focus_input(self):
                self.widget.setFocus(Qt.ShortcutFocusReason)
                return True
        self.manager.register_tile_control('input', 'edit', Input)
        tile = self.tile({'room_id': '12'})
        tile.resize(900, 400)
        APP.processEvents()
        edit = tile._plugin_controls.entries[0].control.widget
        self.assertTrue(tile._plugin_controls.focus_input())
        self.assertTrue(edit.hasFocus())
        edit.clearFocus()
        edit.setEnabled(False)
        self.assertFalse(tile._plugin_controls.focus_input())
        edit.setEnabled(True)
        tile.resize(200, 240)
        APP.processEvents()
        self.assertFalse(tile._plugin_controls.focus_input())
        self.manager.detach_tile(tile)
        tile.focus_danmaku_input()  # No provider is a safe no-op.

    def test_floating_input_skips_utility_controls_and_rejects_stale_rooms(self):
        self.register('utility', priority=100)
        tile = self.tile({'room_id': '12'})
        panel = DanmakuPanel()
        self.addCleanup(panel.deleteLater)
        self.assertIsNone(api.TileControls.floating_input(tile, panel.composer_bar))

        class Editor(api.TileControl):
            def __init__(self, ctx):
                super().__init__(QLineEdit(ctx.parent))
            def focus_input(self):
                self.widget.setFocus()
                return True

        self.manager.register_tile_control('chat', 'send', Editor)
        sender = api.TileControls.floating_input(tile, panel.composer_bar)
        self.addCleanup(sender.shutdown)
        self.assertEqual(len(self.controls), 1)
        self.assertEqual([entry.owner for entry in sender.entries], ['chat'])
        self.assertTrue(sender.sync_floating_input('12', tile))
        self.assertIsNot(sender.entries[0].control, tile._plugin_controls.entries[1].control)
        tile.set_room({'room_id': '13'})
        self.assertFalse(sender.sync_floating_input('12', tile))
        self.manager._remove_tile_owner('chat')
        self.assertFalse(sender.sync_floating_input('13', tile))

    def test_existing_new_and_initially_empty_tiles_receive_one_control(self):
        first = self.tile()
        self.register()
        self.manager.attach_tile(first)
        second = self.tile({'room_id': '12'})
        self.assertEqual(len(self.controls), 2)
        empty_room = dict(first.room)
        self.assertFalse(empty_room.get('room_id'))
        first.set_room({'room_id': '11'})
        self.assertEqual(self.controls[0].rooms, [empty_room, {'room_id': '11'}])
        self.assertFalse(self.controls[0].widget.isHidden())

    def test_startup_attachment_finishes_one_layout_before_returning(self):
        events = []

        class Editor(api.TileControl):
            def __init__(self, ctx, key):
                super().__init__(QLineEdit(ctx.parent), minimum_width=90)
                self.ctx, self.key = ctx, key
                events.append(('factory', key, ctx.room['room_id']))
                ctx.invalidate_layout()

            def set_room(self, room):
                events.append(('room', self.key, room['room_id']))
                self.widget.setVisible(True)
                self.ctx.invalidate_layout()

        self.manager.register_tile_control('demo', 'low', lambda ctx: Editor(ctx, 'low'))
        self.manager.register_tile_control('demo', 'high', lambda ctx: Editor(ctx, 'high'), priority=100)
        tile = Tile({'room_id': '12'})
        self.tiles.append(tile)
        wall = QWidget()
        self.addCleanup(wall.deleteLater)
        wall._sync_danmaku_controls = Mock()
        tile.setParent(wall)
        tile.resize(900, 400)
        tile._layout_areas()
        layout_bar = tile._layout_bottom_controls

        def layout():
            events.append(('layout', tuple(e.key for e in tile._plugin_controls.entries)))
            layout_bar()

        with patch.object(tile, '_layout_bottom_controls', side_effect=layout) as relayout:
            self.manager.attach_tile(tile, startup=True)
            self.assertEqual(events, [
                ('factory', 'low', '12'), ('room', 'low', '12'),
                ('factory', 'high', '12'), ('room', 'high', '12'),
                ('layout', ('high', 'low')),
            ])
            wall._sync_danmaku_controls.assert_called_once_with()
            wall._sync_danmaku_controls.reset_mock()
            entries = tile._plugin_controls.entries
            self.assertTrue(all(not entry.wrapper.isHidden() for entry in entries))
            self.assertTrue(all(entry.wrapper.width() >= 90 for entry in entries))
            relayout.reset_mock()
            self.manager.attach_tile(tile, startup=True)
            relayout.assert_not_called()
            wall._sync_danmaku_controls.assert_not_called()
            entries[0].context.invalidate_layout()
            wall._sync_danmaku_controls.assert_called_once_with()
            relayout.assert_called_once_with()
            relayout.reset_mock()
            self.register(owner='late')
            relayout.assert_called_once_with()

    def test_late_controls_insert_in_priority_order_without_removing_siblings(self):
        tile = self.tile()
        controls = tile._plugin_controls
        group = controls.widget.layout()
        with patch.object(group, 'removeWidget', wraps=group.removeWidget) as remove:
            for key, priority in [('first', 1), ('last', 0), ('top', 2), ('second', 1)]:
                self.register(owner=key, priority=priority)
            remove.assert_not_called()
        self.assertEqual([e.owner for e in controls.entries], ['top', 'first', 'second', 'last'])
        for index, entry in enumerate(controls.entries):
            self.assertIs(group.itemAt(index).widget(), entry.wrapper)

    def test_equal_tiles_share_volume_style_across_pixel_rounding(self):
        wall = WallGrid([], layout_id='1x2')
        self.addCleanup(wall.deleteLater)
        self.addCleanup(wall.close)
        wall.setAttribute(Qt.WA_ShowWithoutActivating)
        wall.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
        # Fixed off-screen placement avoids a monitor/DPI transition at first show.
        wall.setGeometry(-13000, -13000, 1239, 450)  # 32 margins + 8 gap + 1199 shared.
        wall.show()
        APP.processEvents()
        first, second = wall.tiles
        self.assertEqual(sorted(tile.width() for tile in wall.tiles), [599, 600])
        for tile in wall.tiles:
            self.assertTrue(tile.volume_slider.isHidden())
            self.assertTrue(tile.volume_label.isHidden())
            self.assertTrue(tile.volume_button.compact_popup)
        wall.resize(1240, 450)
        APP.processEvents()
        self.assertEqual([tile.width() for tile in wall.tiles], [600, 600])
        self.assertTrue(all(not tile.volume_slider.isHidden() for tile in wall.tiles))
        # Saved unequal proportions retain independent responsive behaviour.
        wall._layout_ratios['1x2'] = {'root': [0.45, 0.55]}
        wall.relayout(force=True)
        APP.processEvents()
        self.assertTrue(first.volume_slider.isHidden())
        self.assertFalse(second.volume_slider.isHidden())
        wall.reset_layout_ratios()
        APP.processEvents()
        self.assertTrue(all(not tile.volume_slider.isHidden() for tile in wall.tiles))
        wall.resize(1239, 450)
        APP.processEvents()
        self.assertTrue(all(tile.volume_slider.isHidden() for tile in wall.tiles))

    def test_equal_volume_style_does_not_leak_into_fullscreen_or_other_layout(self):
        wall = WallGrid([], layout_id='1x2')
        self.addCleanup(wall.deleteLater)
        self.addCleanup(wall.close)
        wall.setAttribute(Qt.WA_ShowWithoutActivating)
        wall.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
        wall.setGeometry(-13000, -13000, 1239, 450)
        wall.show()
        APP.processEvents()
        first = wall.tiles[0]
        self.assertTrue(first.volume_slider.isHidden())
        wall.set_fullscreen_tile(first)
        APP.processEvents()
        self.assertFalse(first.volume_slider.isHidden())
        wall.set_fullscreen_tile(None)
        APP.processEvents()
        self.assertTrue(first.volume_slider.isHidden())
        wall.set_layout('1x1')
        APP.processEvents()
        self.assertFalse(first.volume_slider.isHidden())

    def test_equal_grid_volume_style_ignores_row_heights_and_keeps_tile_volume(self):
        wall = WallGrid([], layout_id='2x2')
        self.addCleanup(wall.deleteLater)
        self.addCleanup(wall.close)
        wall._layout_ratios['2x2'] = {'root': [0.4, 0.6]}
        wall.setAttribute(Qt.WA_ShowWithoutActivating)
        wall.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
        wall.setGeometry(-13000, -13000, 1239, 700)
        wall.show()
        APP.processEvents()
        for index, tile in enumerate(wall.tiles):
            tile.set_volume(10 + index)
            self.assertTrue(tile.volume_slider.isHidden())
        wall.resize(1240, 700)
        APP.processEvents()
        for index, tile in enumerate(wall.tiles):
            self.assertFalse(tile.volume_slider.isHidden())
            self.assertEqual(tile.volume_slider.value(), 10 + index)

    def test_danmaku_layout_moves_existing_editor_and_restores_it(self):
        self.register()
        wall = WallGrid([{'room_id': '12'}, {'room_id': '13'}], layout_id='dm_main2')
        self.addCleanup(wall.deleteLater)
        self.addCleanup(wall.close)
        wall.resize(1200, 700)
        wall.show()
        for tile in wall.tiles:
            self.manager.attach_tile(tile)
        APP.processEvents()
        main, small = wall.tiles
        controls = main._plugin_controls
        edit = controls.entries[0].control.widget
        edit.setText('unsent draft')
        panel = wall.danmaku
        self.assertIs(controls.widget.parentWidget(), panel.composer_bar)
        self.assertTrue(panel.composer_bar.isVisible())
        self.assertTrue(panel.composer_bar.rect().contains(controls.widget.geometry()))
        self.assertGreater(panel.composer_bar.y(), panel.body.geometry().bottom())
        self.assertIs(small._plugin_controls.widget.parentWidget(), small.bottom)
        wall.resize(600, 480)
        APP.processEvents()

        self.assertTrue(panel.composer_bar.rect().contains(controls.widget.geometry()))
        wall.set_fullscreen_tile(main)
        APP.processEvents()
        self.assertIs(controls.widget.parentWidget(), main.bottom)
        self.assertTrue(panel.composer_bar.isHidden())
        wall.set_fullscreen_tile(None)
        APP.processEvents()
        self.assertIs(controls.widget.parentWidget(), panel.composer_bar)
        self.assertEqual(edit.text(), 'unsent draft')
        main.set_room({'room_id': 'other:12'})
        APP.processEvents()
        self.assertTrue(panel.composer_bar.isHidden())
        main.set_room({'room_id': '14'})
        APP.processEvents()
        self.assertTrue(panel.composer_bar.isVisible())
        self.assertEqual(controls.entries[0].context.room['room_id'], '14')
        wall.set_layout('1x2')
        APP.processEvents()
        self.assertIs(controls.widget.parentWidget(), main.bottom)
        self.assertEqual(edit.text(), 'unsent draft')
        wall.set_layout('dm_main2')
        APP.processEvents()
        self.manager.detach_tile(main)
        APP.processEvents()
        self.assertIsNone(panel._tile_controls)
        self.assertTrue(panel.composer_bar.isHidden())

    def test_plugin_send_row_owns_its_composer_bar(self):
        panel = QWidget()
        self.addCleanup(panel.deleteLater)
        panel.composer_bar = QWidget(panel)
        QHBoxLayout(panel.composer_bar)
        panel.resize(340, 40)
        tile = self.tile({'room_id': '12'})
        controls = tile._plugin_controls
        controls.set_panel(panel)
        self.assertTrue(panel.composer_bar.isHidden())
        self.register()
        self.assertIs(controls.widget.parentWidget(), panel.composer_bar)
        self.assertFalse(panel.composer_bar.isHidden())
        self.assertEqual(controls.widget.width(), panel.width() - 16)
        edit = controls.entries[0].control.widget
        edit.setText('unsent')
        controls.set_panel(None)
        self.assertTrue(panel.composer_bar.isHidden())
        self.assertIsNone(panel._tile_controls)
        self.assertIs(controls.widget.parentWidget(), tile.bottom)
        controls.set_panel(panel)
        self.assertEqual(edit.text(), 'unsent')
        self.manager.detach_tile(tile)
        self.assertTrue(panel.composer_bar.isHidden())
        self.assertIsNone(panel._tile_controls)
        self.assertEqual(self.controls[0].stops, 1)

    def test_mixed_wall_picker_retains_its_space_and_bar_without_controls(self):
        self.register()
        wall = WallGrid([{'room_id': '12'}, {'room_id': '13'}], layout_id='2x2')
        self.addCleanup(wall.deleteLater)
        self.addCleanup(wall.close)
        wall.resize(1200, 700)
        wall.show()
        first = wall.tiles[0]
        self.manager.attach_tile(first)
        wall.pane_danmaku.apply({3: first})
        APP.processEvents()
        panel = wall.pane_danmaku.panels[3]
        controls, picker = panel._tile_controls, panel.source_picker
        self.assertTrue(picker.send_targets.isHidden())
        full_width = panel.width() - 16
        self.assertEqual(controls.widget.width(), full_width)
        picker.mix.selected = ('13',)
        picker.mix.extras(picker.available_rooms(), '12')
        picker.refresh()
        self.assertTrue(picker.send_targets.isVisible())
        self.assertEqual(controls.widget.width(),
                         full_width - picker.send_targets.width() - panel.composer_bar.layout().spacing())
        self.manager._remove_tile_owner('demo')
        self.assertTrue(controls.widget.isHidden())
        self.assertTrue(panel.composer_bar.isVisible())
        self.manager.detach_tile(first)
        self.assertIsNone(panel._tile_controls)
        self.assertTrue(picker.send_targets.isVisible())
        self.assertTrue(panel.composer_bar.isVisible())

    def test_recording_slot_stays_between_gear_and_rec_when_composer_moves(self):
        self.register()

        class RecordingControl(api.TileControl):
            placement = 'before_recording'

        self.manager.register_tile_control('recording', 'mark',
            lambda ctx: RecordingControl(QPushButton('P', ctx.parent), minimum_width=26, preferred_width=26))
        tile = self.tile({'room_id': '12'})
        tile.resize(900, 420)
        APP.processEvents()
        controls = tile._plugin_controls
        group = controls.recording_group
        layout = tile.bottom.layout()
        self.assertTrue(group.isVisible())
        self.assertEqual(group.width(), 26)
        self.assertEqual(layout.indexOf(group), layout.indexOf(tile.danmaku_settings_button) + 1)
        self.assertEqual(layout.indexOf(group), layout.indexOf(tile.save_clip_button) - 1)
        self.assertEqual(layout.indexOf(tile.save_clip_button), layout.indexOf(tile.recording_button) - 1)
        tile.set_recording_state('record', combined=True, caching=True)
        APP.processEvents()
        self.assertLess(group.geometry().right(), tile.save_clip_button.x())
        self.assertLess(tile.save_clip_button.geometry().right(), tile.recording_button.x())
        self.assertIn(group, tile.bottom.contrast_groups[1])
        panel = DanmakuPanel()
        self.addCleanup(panel.deleteLater)
        controls.set_panel(panel)
        self.assertIs(controls.widget.parentWidget(), panel.composer_bar)
        self.assertIs(group.parentWidget(), tile.bottom)
        self.assertEqual(group.layout().count(), 1)
        controls.set_panel(None)
        controls.remove_owner('recording')
        self.assertTrue(group.isHidden())

    def test_destroyed_wall_disposes_docked_controls_once(self):
        self.register()
        wall = WallGrid([{'room_id': '12'}], layout_id='dm_pair')
        tile = wall.tiles[0]
        self.manager.attach_tile(tile)
        wall.show()
        APP.processEvents()
        control = tile._plugin_controls.entries[0].control
        wall.deleteLater()
        APP.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertNotIn(tile, self.manager._tiles)
        self.assertEqual(control.stops, 1)

    def test_independent_fullscreen_moves_docked_input_and_preserves_drafts(self):
        from ddm.fullscreen_presentation import FullscreenPresentation
        self.register()
        host = QWidget()
        self.addCleanup(host.deleteLater)
        self.addCleanup(host.close)
        host.setAttribute(Qt.WA_ShowWithoutActivating)
        host.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
        host.setGeometry(-10000, -10000, 1400, 900)
        host.wall = wall = WallGrid([{'room_id': '12'}, {'room_id': '13'},
                                     {'room_id': '14'}], parent=host, layout_id='dm_main2')
        wall.setGeometry(host.rect())
        host.show()
        wall.show()
        for tile in wall.tiles:
            self.manager.attach_tile(tile)
        APP.processEvents()
        main, small, _other = wall.tiles
        drafts = {}
        native_styles = {}
        for tile in wall.tiles:
            edit = tile._plugin_controls.entries[0].control.widget
            edit.setText('draft-' + tile.room['room_id'])
            edit.winId()  # Match composers that already have native input windows.
            drafts[tile] = (edit, int(tile.video.winId()))
            if APP.platformName() == 'windows':
                import ctypes
                from ctypes import wintypes
                user32 = ctypes.windll.user32
                user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
                for widget in (tile.bottom, tile.volume_label, tile.status_label, edit):
                    native_styles[widget] = user32.GetWindowLongW(int(widget.winId()), -20) & 0x80000
        presentation = FullscreenPresentation(host)
        try:
            for tile in (main, small, main):
                presentation.enter(tile, QRect(-10000, -10000, 1100, 800))
                APP.processEvents()
                controls = tile._plugin_controls
                edit, video_handle = drafts[tile]
                self.assertIs(controls.widget.parentWidget(), tile.bottom)
                self.assertTrue(edit.isVisible())
                self.assertTrue(tile.bottom.rect().contains(controls.widget.geometry()))
                self.assertTrue(wall.danmaku.composer_bar.isHidden())
                self.assertEqual(int(tile.video.winId()), video_handle)
                layout = tile._layout_areas
                def restored_layout():
                    if tile is main and not tile.property('fullscreen') and not tile._presentation_changing:
                        self.assertIs(controls.widget.parentWidget(), wall.danmaku.composer_bar,
                                      'Restore docking before the first normal bottom-bar layout')
                    return layout()
                from unittest.mock import patch
                with patch.object(tile, '_layout_areas', side_effect=restored_layout):
                    presentation.leave()
                APP.processEvents()
                self.assertIs(main._plugin_controls.widget.parentWidget(), wall.danmaku.composer_bar)
                self.assertTrue(wall.danmaku.composer_bar.isVisible())
                for pane, (editor, handle) in drafts.items():
                    self.assertEqual(editor.text(), 'draft-' + pane.room['room_id'])
                    self.assertEqual(int(pane.video.winId()), handle)
                if APP.platformName() == 'windows':
                    for widget in (tile.bottom, edit):
                        self.assertEqual(user32.GetWindowLongW(int(widget.winId()), -20) & 0x80000,
                                         native_styles[widget], widget.objectName())
                    for label in (tile.volume_label, tile.status_label):
                        self.assertFalse(label.testAttribute(Qt.WA_NativeWindow), label.objectName())
                        self.assertFalse(label.internalWinId(), label.objectName())
        finally:
            presentation.leave()

    def test_fullscreen_exit_first_bar_show_uses_restored_width(self):
        from ddm.fullscreen_presentation import FullscreenPresentation

        self.register()
        host = QWidget()
        self.addCleanup(host.deleteLater)
        self.addCleanup(host.close)
        host.setAttribute(Qt.WA_ShowWithoutActivating)
        host.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
        if APP.platformName() == 'offscreen':
            # Exercise the show/layout events without mapping a native backing
            # store on the offscreen plugin's simulated desktop.
            host.setAttribute(Qt.WA_DontShowOnScreen)
        host.setGeometry(-10000, -10000, 1485, 780)
        host.wall = WallGrid([{'room_id': '12'}], parent=host, layout_id='1x1')
        host.wall.setGeometry(host.rect())
        host.show()
        host.wall.show()
        tile = host.wall.tiles[0]
        self.manager.attach_tile(tile)
        APP.processEvents()
        bar = tile.bottom
        normal_width = bar.width()
        editor = tile._plugin_controls.entries[0].control.widget
        editor.setText('local draft')
        presentation = FullscreenPresentation(host)
        first_show = []

        class BarShow(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Show and not watched.property('fullscreen'):
                    first_show.append((watched.width(), tile.fullscreen_button.geometry().right()))
                return False

        observer = BarShow()
        try:
            presentation.enter(tile, QRect(-15000, -15000, 2560, 1080))
            APP.processEvents()
            self.assertEqual(bar.width(), 2560)
            bar.installEventFilter(observer)
            presentation.leave()
            self.assertTrue(first_show)
            self.assertEqual(first_show[0][0], normal_width)
            self.assertLess(first_show[0][1], normal_width)
            self.assertGreater(first_show[0][1], normal_width - 20)
            self.assertEqual(editor.text(), 'local draft')
            self.assertTrue(bar.rect().contains(tile._plugin_controls.widget.geometry()))
        finally:
            bar.removeEventFilter(observer)
            if presentation.tile is not None:
                presentation.leave()

    def test_danmaku_header_background_stays_inside_rounded_top_corners(self):
        host = QWidget()
        host.setObjectName('Root')
        host.resize(360, 240)
        panel = DanmakuPanel(host)
        panel.setGeometry(16, 16, 328, 208)
        self.addCleanup(host.deleteLater)
        self.addCleanup(host.close)
        self.addCleanup(theme.apply, theme.mode())
        host.show()

        def pixel(x, y):
            return host.grab(QRect(x, y, 1, 1)).toImage().pixelColor(0, 0)

        for mode in ('light', 'dark'):
            theme.apply(mode)
            APP.setStyleSheet(theme.qss())
            APP.processEvents()
            outside = pixel(2, 2)
            for x in (panel.x(), panel.geometry().right()):
                self.assertEqual(pixel(x, panel.y()), outside, mode)
            self.assertNotEqual(pixel(panel.x() + 164, panel.y() + 2), outside, mode)

    def test_docked_composer_and_bottom_icon_follow_light_dark_theme(self):
        previous = theme.mode()
        self.addCleanup(theme.apply, previous)
        theme.apply('dark')
        def factory(context):
            widget = QWidget(context.parent)
            widget.setObjectName('DanmakuComposer')
            widget.setStyleSheet('#DanmakuComposer {background: transparent; border: none;}')
            layout = QHBoxLayout(widget)
            layout.setContentsMargins(0, 0, 0, 0)
            edit = QLineEdit(widget)
            edit.setPlaceholderText('输入弹幕，Enter 发送')
            layout.addWidget(edit)
            send = QPushButton('发送', widget)
            send.setObjectName('TileCtrl')
            send.setEnabled(False)
            layout.addWidget(send)
            return api.TileControl(widget, minimum_width=90)
        self.manager.register_tile_control('synthetic', 'interaction', factory)
        wall = WallGrid([{'room_id': '12'}], layout_id='dm_pair')
        self.addCleanup(wall.deleteLater)
        self.addCleanup(wall.close)
        wall.resize(900, 600)
        wall.show()
        self.manager.attach_tile(wall.tiles[0])
        panel = wall.danmaku
        for i in range(100):
            panel.add_message('Viewer', str(i))
        APP.processEvents()
        panel.body.verticalScrollBar().setValue(0)
        panel._on_user_scroll()
        composer = panel._tile_controls.entries[0].control.widget
        edit = composer.findChild(QLineEdit)
        self.assertTrue(edit.isVisible())
        for mode in ('light', 'dark', 'light'):
            theme.apply(mode)
            APP.processEvents()
            self.assertEqual(panel.header.property('appearanceLight'), mode == 'light')
            self.assertEqual(panel.composer_bar.property('appearanceLight'), mode == 'light')
            for bar in (panel.header, panel.composer_bar):
                pixel = panel.grab().toImage().pixelColor(bar.x() + 2, bar.y() + 8)
                self.assertEqual(pixel.lightness() > 200, mode == 'light')
            self.assertEqual(edit.palette().color(QPalette.Text).lightness() < 128, mode == 'light')
            image = edit.grab().toImage()
            ink = [image.pixelColor(x, y).lightness()
                   for y in range(6, image.height() - 6) for x in range(10, min(100, image.width() - 10))]
            self.assertGreater(max(ink) - min(ink), 60)
            self.assertEqual(edit.palette().color(QPalette.PlaceholderText).lightness() < 128, mode == 'light')
            send = composer.findChild(QPushButton)
            self.assertEqual(send.palette().color(QPalette.ButtonText).lightness() < 160, mode == 'light')
            button = panel.bottom_button
            self.assertTrue(button.isVisible())
            pixel = button.grab().toImage().pixelColor(3, 16)
            self.assertEqual(pixel.lightness() > 200, mode == 'light',
                             (mode, pixel.name(), pixel.alpha(), button.styleSheet()))

    def test_danmaku_target_switch_and_late_registration(self):
        wall = WallGrid([{'room_id': '12'}, {'room_id': '13'}], layout_id='dm_pair')
        self.addCleanup(wall.deleteLater)
        self.addCleanup(wall.close)
        wall.resize(1200, 700)
        wall.show()
        for tile in wall.tiles:
            self.manager.attach_tile(tile)
        APP.processEvents()
        self.assertTrue(wall.danmaku.composer_bar.isHidden())
        self.register()
        APP.processEvents()
        first, second = wall.tiles
        self.assertIs(wall.danmaku._tile_controls, first._plugin_controls)
        first.set_room(None)
        APP.processEvents()
        self.assertIs(wall.danmaku._tile_controls, second._plugin_controls)
        self.assertIs(first._plugin_controls.widget.parentWidget(), first.bottom)
        self.manager._remove_tile_owner('demo')
        APP.processEvents()
        self.assertTrue(wall.danmaku.composer_bar.isHidden())

    def test_multiple_panels_exchange_existing_editors_and_share_message_controls(self):
        self.register()
        wall = WallGrid([{'room_id': str(12 + i)} for i in range(4)], layout_id='2x2')
        self.addCleanup(wall.deleteLater)
        self.addCleanup(wall.close)
        wall.resize(1200, 800)
        wall.show()
        for tile in wall.tiles:
            self.manager.attach_tile(tile)
        APP.processEvents()
        first, second = wall.tiles[:2]
        first_edit = first._plugin_controls.entries[0].control.widget
        second_edit = second._plugin_controls.entries[0].control.widget
        first_edit.setText('first draft')
        second_edit.setText('second draft')
        wall.pane_danmaku.apply({2: first, 3: second})
        panels = wall.pane_danmaku.panels
        self.assertIs(first._plugin_controls.widget.parentWidget(), panels[2].composer_bar)
        self.assertIs(second._plugin_controls.widget.parentWidget(), panels[3].composer_bar)
        wall.pane_danmaku.apply({2: second, 3: first})
        self.assertIs(first._plugin_controls.widget.parentWidget(), panels[3].composer_bar)
        self.assertIs(second._plugin_controls.widget.parentWidget(), panels[2].composer_bar)
        self.assertEqual(first_edit.text(), 'first draft')
        self.assertEqual(second_edit.text(), 'second draft')
        wall.pane_danmaku.apply({2: first, 3: first})
        self.assertIs(panels[2]._linked_controls, first._plugin_controls)
        self.assertIs(panels[3]._linked_controls, first._plugin_controls)
        merged, = wall.pane_danmaku.rendered()
        self.assertIs(first._plugin_controls.widget.parentWidget(), merged.composer_bar)
        self.assertTrue(merged.composer_bar.isVisible())
        self.assertEqual(first_edit.text(), 'first draft')
        # Disconnected panes use the bottom-right region, independent of creation order.
        wall.pane_danmaku.apply({1: first, 2: first})
        self.assertEqual(len(wall.pane_danmaku.rendered()), 2)
        self.assertIs(first._plugin_controls.widget.parentWidget(), wall.pane_danmaku.panels[2].composer_bar)
        self.assertTrue(wall.pane_danmaku.panels[1].composer_bar.isHidden())
        self.assertEqual(first_edit.text(), 'first draft')
        wall.set_layout('corner')
        wall.pane_danmaku.apply({1: first, 2: first, 5: first})
        merged, = wall.pane_danmaku.rendered()
        self.assertIs(first._plugin_controls.widget.parentWidget(), merged.composer_bar)
        self.assertTrue(merged.composer_bar.isVisible())
        self.assertEqual(first_edit.text(), 'first draft')
        self.assertEqual(merged.geometry().bottom(), wall.pane_danmaku.rectangles[5].bottom())

    def test_every_assignment_is_delivered_as_a_copy(self):
        self.register()
        tile = self.tile({'room_id': '12'})
        for room in (None, {'room_id': '12', 'title': 'new'}, {'room_id': '13'}, {'room_id': '12'}):
            tile.set_room(room)
            self.assertNotIn('mutated', tile.room)
            self.assertEqual(self.controls[0].rooms[-1].get('room_id'), (room or {}).get('room_id'))
            self.assertEqual(self.controls[0].ctx.room.get('room_id'), (room or {}).get('room_id'))
        self.assertEqual(len(self.controls), 1)

    def test_danmaku_swap_docks_input_before_new_geometry(self):
        self.register()
        host = QWidget()
        self.addCleanup(host.deleteLater)
        self.addCleanup(host.close)
        host.setAttribute(Qt.WA_ShowWithoutActivating)
        host.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
        host.setGeometry(-10000, -10000, 1400, 900)
        wall = WallGrid([{'room_id': '12'}, {'room_id': '13'}, {'room_id': '14'}],
                        parent=host, layout_id='dm_main2')
        wall.setGeometry(host.rect())
        host.show()
        for tile in wall.tiles:
            self.manager.attach_tile(tile)
        APP.processEvents()
        editors = {tile: tile._plugin_controls.entries[0].control.widget for tile in wall.tiles}
        for tile, edit in editors.items():
            edit.setText('draft-' + tile.room['room_id'])
            edit.winId()
            tile.status_label.winId()
        from unittest.mock import patch
        for _ in range(3):
            wall.tiles[0], wall.tiles[1] = wall.tiles[1], wall.tiles[0]
            target = wall.tiles[0]
            layout = target._layout_areas
            def checked_layout():
                self.assertIs(target._plugin_controls.widget.parentWidget(), wall.danmaku.composer_bar,
                              'Dock the new main input before resizing its native video/bar')
                return layout()
            with patch.object(target, '_layout_areas', side_effect=checked_layout):
                wall.relayout(force=True)
            self.assertIs(wall.danmaku._tile_controls, target._plugin_controls)
            APP.processEvents()
            for tile, edit in editors.items():
                self.assertEqual(edit.text(), 'draft-' + tile.room['room_id'])
                if APP.platformName() == 'windows' and tile in wall.tiles[:2]:
                    self.assertFalse(tile.status_label.internalWinId(), tile.room['room_id'])

    def test_hot_swap_refreshes_native_audio_controls_at_final_geometry(self):
        from contextlib import ExitStack
        from unittest.mock import patch
        from ddm.room_placement import RoomPlacement
        self.register()
        host = QWidget()
        self.addCleanup(host.deleteLater)
        self.addCleanup(host.close)
        host.setAttribute(Qt.WA_ShowWithoutActivating)
        host.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
        host.setGeometry(-10000, -10000, 2400, 1300)
        wall = WallGrid([{'room_id': '12', 'live': True, 'volume': 20},
                         {'room_id': '13', 'live': True, 'volume': 40},
                         {'room_id': '14'}], parent=host, layout_id='dm_main2')
        wall.setGeometry(host.rect())
        host.show()
        for tile in wall.tiles:
            self.manager.attach_tile(tile)
        APP.processEvents()
        first, second = wall.tiles[:2]
        expected_geometry = {first: QRect(second.geometry()), second: QRect(first.geometry())}
        expected_volume = {first: second.volume, second: first.volume}
        observed = []
        moved = []
        watched = {}
        class PaintProbe(QObject):
            def eventFilter(self, widget, event):
                if event.type() == QEvent.Paint:
                    tile = watched[widget]
                    observed.append((widget, QRect(tile.geometry()), tile.volume_slider.value()))
                elif event.type() == QEvent.Move:
                    moved.append((widget, QRect(widget.geometry())))
                return False
        probe = PaintProbe(host)
        with ExitStack() as stack:
            for tile in (first, second):
                original = tile.sync_audio_ui
                def sync(tile=tile, original=original):
                    self.assertEqual(tile.geometry(), expected_geometry[tile],
                                     'Do not redraw new audio values in the previous slot geometry')
                    return original()
                stack.enter_context(patch.object(tile, 'sync_audio_ui', side_effect=sync))
                for widget in (tile.pause_button, tile.volume_slider):
                    widget.winId()
                    watched[widget] = tile
                    widget.installEventFilter(probe)
            APP.processEvents()
            observed.clear()
            moved.clear()
            control_geometry = {widget: QRect(widget.geometry()) for widget in watched}
            placement = RoomPlacement(SimpleNamespace(wall=wall, players={first: Mock(), second: Mock()},
                                                      _refresh_meta=Mock()))
            self.assertTrue(placement.hot_swap(first, second))
            if APP.platformName() == 'windows':
                self.assertEqual({widget for widget, _rect, _value in observed}, set(watched),
                                 'Flush every moved native button/slider before the swap returns')
            for widget, rect, value in observed:
                tile = watched[widget]
                self.assertEqual(rect, expected_geometry[tile])
                self.assertEqual(value, expected_volume[tile])
            for widget, rect in moved:
                self.assertEqual(rect, control_geometry[widget],
                                 'Native audio controls must not visit intermediate composer layout positions')
            for tile in (first, second):
                self.assertFalse(tile._move_repaint_timer.isActive(), 'Swap must consume its queued repaint')

    @unittest.skipUnless(sys.platform == 'win32', 'Read native geometry on Windows')
    def test_swap_trace_preserves_native_state_and_excludes_input_text(self):
        import json
        from contextlib import ExitStack
        from unittest.mock import patch
        from dev.diagnose_control_swap import SwapTrace
        from ddm.room_placement import RoomPlacement
        self.register()
        wall = WallGrid([{'room_id': '12', 'live': True}, {'room_id': '13', 'live': True}],
                        layout_id='dm_main2')
        self.addCleanup(wall.deleteLater)
        self.addCleanup(wall.close)
        wall.setGeometry(-10000, -10000, 2400, 1300)
        wall.show()
        for tile in wall.tiles:
            self.manager.attach_tile(tile)
        APP.processEvents()
        source, target = wall.tiles[:2]
        source._plugin_controls.entries[0].control.widget.setText('private-unsent-message')
        widgets = [source.bottom, source.volume_slider, source.volume_label]
        native = [int(widget.internalWinId()) for widget in widgets]
        with tempfile.TemporaryDirectory() as root, ExitStack() as stack:
            for owner, name in ((RoomPlacement, 'hot_swap'), (Tile, '_layout_bottom_controls'),
                                (Tile, '_refresh_moved_overlays')):
                stack.enter_context(patch.object(owner, name, getattr(owner, name)))
            trace = SwapTrace(Path(root) / 'swap.jsonl')
            trace.install()
            self.addCleanup(APP.removeEventFilter, trace)
            placement = RoomPlacement(SimpleNamespace(wall=wall,
                players={source: Mock(), target: Mock()}, _refresh_meta=Mock()))
            self.assertTrue(placement.hot_swap(source, target))
            trace.finish()
            payload = trace.path.read_text()
            self.assertNotIn('private-unsent-message', payload)
            rows = json.loads(payload)['events']
            self.assertTrue(any(row['stage'] == 'swap:return' for row in rows))
            self.assertEqual(native, [int(widget.internalWinId()) for widget in widgets])

    def test_failed_load_rolls_back_controls(self):
        self.tile({'room_id': '12'})
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / 'bad'
            folder.mkdir()
            (folder / 'plugin.py').write_text('from ddm.plugins import *\n'
                'from PySide6.QtWidgets import QLineEdit\n'
                'class Bad(Plugin):\n'
                ' def on_load(self, c):\n'
                '  c.register_tile_control("bad", lambda x: TileControl(QLineEdit(x.parent)))\n'
                '  raise ValueError("intentional")\nplugin=Bad()\n', encoding='utf-8')
            self.manager.plugins_dir = root
            self.manager.load()
        self.assertEqual(len(self.manager.plugins), 0)
        self.assertEqual(self.tiles[0]._plugin_controls.entries, [])

    def test_provider_exceptions_do_not_block_others(self):
        self.register('bad', broken=True)
        self.register('good')
        tile = self.tile({'room_id': '12'})
        tile.set_room({'room_id': '13'})
        self.assertEqual(self.controls[-1].rooms[-1]['room_id'], '13')

    def test_remove_and_unload_shutdown_once(self):
        self.register()
        tile = self.tile({'room_id': '12'})
        self.manager.detach_tile(tile)
        self.manager.detach_tile(tile)
        self.manager.unload()
        self.assertEqual(self.controls[0].stops, 1)

    def test_dropped_wall_tile_does_not_break_later_registration(self):
        self.register()
        wall = WallGrid([], layout_id='1x1')
        self.addCleanup(wall.deleteLater)
        self.addCleanup(wall.close)
        dropped = wall.tiles[0]
        self.manager.attach_tile(dropped)
        old_control = self.controls[0]
        controls = dropped._plugin_controls
        retiring = [dropped, controls.widget, controls.spacer, controls.entries[0].wrapper]
        parents = [widget.parentWidget() for widget in retiring]
        wall._drop_tile(dropped)
        self.assertNotIn(dropped, wall.tiles)
        for widget, parent in zip(retiring, parents):
            self.assertIs(widget.parentWidget(), parent)
            self.assertTrue(widget.isHidden())
        APP.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertTrue(all(not shiboken6.isValid(widget) for widget in retiring))
        self.assertFalse(shiboken6.isValid(dropped))
        live = self.tile({'room_id': '13'})
        self.register('next')
        self.assertNotIn(dropped, self.manager._tiles)
        self.assertEqual([entry.owner for entry in live._plugin_controls.entries], ['demo', 'next'])
        self.assertEqual(old_control.stops, 1)

    def test_destroyed_tile_unregisters_with_a_retained_python_wrapper(self):
        self.register()
        tile = self.tile({'room_id': '12'})
        self.tiles.remove(tile)
        control = self.controls[0]
        tile.close()
        tile.deleteLater()
        APP.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(shiboken6.isValid(tile))
        self.register('next')
        self.assertNotIn(tile, self.manager._tiles)
        self.assertEqual(control.stops, 1)

    def test_no_extension_layout_is_preserved(self):
        tile = self.tile({'room_id': '12'})
        tile.resize(360, 240)
        APP.processEvents()
        self.assertTrue(tile.volume_slider.isHidden())
        self.assertFalse(tile.danmaku_settings_button.isHidden())
        self.assertLess(tile.fullscreen_button.geometry().right(), tile.width())

    def register_timeline(self, owner='vod', priority=0):
        class Progress(api.TileControl):
            def __init__(self, ctx):
                super().__init__(QWidget(ctx.parent), minimum_width=240)
                self.timeline = QWidget(self.widget)
                self.timeline.setFixedHeight(22)

            def set_room(self, room):
                self.widget.setVisible(room.get('room_id') == 'vod:1')

            def interaction_active(self):
                return True

        self.manager.register_tile_control(owner, 'progress', Progress, priority=priority)

    def timeline_tile(self):
        tile = Tile({'room_id': 'vod:1'})
        self.tiles.append(tile)
        tile.setAttribute(Qt.WA_ShowWithoutActivating)
        tile.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
        tile.setMinimumHeight(0)
        tile.setGeometry(-13000, -13000, 1600, 420)
        tile.show()
        self.manager.attach_tile(tile)
        APP.processEvents()
        return tile

    def test_timeline_has_its_own_row_without_changing_live_layout(self):
        self.assertIsNone(api.TileControl.timeline)
        tile = self.timeline_tile()
        original = tile.bottom.geometry(), tile.video.geometry(), tile.fullscreen_button.geometry()
        self.register_timeline()
        entry = tile._plugin_controls.entries[0]
        bar, timeline = tile.bottom, entry.control.timeline
        self.assertIs(timeline.parentWidget(), bar)
        self.assertEqual(timeline.geometry(), QRect(6, 0, bar.width() - 12, 22))
        self.assertGreater(entry.wrapper.width(), 1100)
        self.assertEqual(bar.height(), original[0].height() + 22)
        self.assertEqual(tile.video.height(), original[1].height() - 22)
        self.assertEqual(tile.fullscreen_button.geometry(), original[2].translated(0, 22))
        tile.resize(320, 140)
        APP.processEvents()
        self.assertTrue(entry.wrapper.isHidden())
        self.assertTrue(timeline.isVisible())
        self.assertTrue(tile._plugin_controls.interaction_active())
        for width, height in ((319, 140), (900, 139)):
            tile.resize(width, height)
            APP.processEvents()
            self.assertTrue(timeline.isHidden())
            self.assertTrue(entry.wrapper.isHidden())
            self.assertFalse(tile._plugin_controls.interaction_active())
        tile.resize(1600, 420)
        tile.set_room({'room_id': '12'})
        APP.processEvents()
        self.assertTrue(timeline.isHidden())
        self.assertEqual((bar.geometry(), tile.video.geometry(), tile.fullscreen_button.geometry()), original)
        tile.set_room({'room_id': 'vod:1'})
        self.assertTrue(timeline.isVisible())
        tile.setProperty('pictureInPicture', True)
        tile._layout_areas()
        self.assertTrue(timeline.isHidden())
        tile.setProperty('pictureInPicture', False)
        tile._layout_areas()
        self.assertTrue(timeline.isVisible())
        self.manager.detach_tile(tile)
        self.assertTrue(timeline.isHidden())
        self.assertEqual((bar.geometry(), tile.video.geometry(), tile.fullscreen_button.geometry()), original)

    def test_timeline_overlay_priority_and_fullscreen_slide(self):
        self.register_timeline('low')
        tile = self.timeline_tile()
        tile.resize(900, 420)
        tile.settings = {'windowed_transparent_controls': True}
        tile._layout_areas()
        low = tile._plugin_controls.entries[0].control.timeline
        self.register_timeline('high', priority=10)
        high = tile._plugin_controls.entries[0].control.timeline
        self.assertTrue(low.isHidden())
        self.assertFalse(high.isHidden())
        self.assertTrue(high.property('overVideo'))
        self.assertEqual(tile.video.height(), tile.height() - 2)
        bar = tile.bottom
        self.assertEqual(bar.height(), 58)
        image = QImage(bar.size(), QImage.Format_ARGB32)
        image.fill(Qt.white)
        with QPainter(image) as painter:
            bar._render_badge(painter)
        self.assertGreater(image.pixelColor(50, 0).red(), 240)
        self.assertLess(image.pixelColor(50, 40).red(), 115)
        self.assertEqual(image.pixelColor(50, 40), image.pixelColor(450, 40))
        self.manager._remove_tile_owner('high')
        self.assertFalse(low.isHidden())
        self.assertTrue(high.isHidden())
        tile.setProperty('fullscreen', True)
        tile._layout_areas()
        tile._slide_fullscreen_bar(.5)
        self.assertEqual(bar.layout_top, tile.height() - 29)
        self.assertEqual(low.width(), bar.width() - 12)
        tile._slide_fullscreen_bar(0)
        self.assertEqual(bar.layout_top, tile.height() - 58)
        tile.setProperty('fullscreen', False)
        tile._layout_areas()
        self.manager._remove_tile_owner('low')
        self.assertEqual(bar.height(), 36)

    def test_priority_overflow_recovers_on_widening(self):
        self.register('low', priority=0)
        self.register('high', priority=100)
        tile = self.tile({'room_id': '12'})
        tile.resize(480, 260)
        APP.processEvents()
        entries = tile._plugin_controls.entries
        self.assertEqual(entries[0].owner, 'high')
        self.assertFalse(entries[0].wrapper.isHidden())
        self.assertTrue(entries[1].wrapper.isHidden())
        tile.resize(900, 400)
        APP.processEvents()
        self.assertTrue(all(not e.wrapper.isHidden() for e in entries))
        self.assertEqual([e.wrapper.width() for e in entries], [240, 165])
        tile.set_room({'room_id': 'demo:12'})
        tile.resize(950, 400)
        APP.processEvents()
        self.assertTrue(all(e.control.widget.isHidden() for e in entries))

    def test_compact_controls_fit_200_360_900(self):
        self.register()
        tile = self.tile({'room_id': '12'})
        for width in (200, 360, 900, 1600):
            tile.resize(width, 260)
            APP.processEvents()
            control = self.controls[0].widget
            self.assertEqual(control.parentWidget().isVisible(), width >= 360)
            if width >= 900:
                self.assertGreaterEqual(control.width(), 90)
            self.assertTrue(tile.volume_button.isVisible())
            self.assertTrue(tile.fullscreen_button.isVisible())
            self.assertLess(tile.fullscreen_button.geometry().right(), width)
            self.assertTrue(tile.recording_button.isVisible())
            if control.parentWidget().isVisible():
                self.assertTrue(tile.bottom.rect().contains(tile._plugin_controls.widget.geometry()))

    def test_single_control_is_centered_bounded_and_stable_on_hover(self):
        self.register()
        tile = self.tile({'room_id': '12'})
        for width, cap in ((900, 405), (1600, 520)):
            tile.resize(width, 400)
            tile.set_status('Short')
            APP.processEvents()
            region = tile._plugin_controls.widget
            self.assertEqual(region.width(), cap)
            self.assertLessEqual(abs(region.geometry().center().x() - tile.bottom.width() / 2), 2)
            geometry = region.geometry()
            editor = self.controls[0].widget
            editor.setFocus()
            editor.setText('draft')
            APP.processEvents()
            focused = editor.hasFocus()
            for _ in range(5):
                tile.set_controls_visible(True)
                tile._layout_areas()
                APP.processEvents()
                self.assertEqual(region.geometry(), geometry)
                self.assertEqual(editor.hasFocus(), focused)
                self.assertEqual(editor.text(), 'draft')

    def test_layout_recovers_after_unsupported_room_and_recording_changes(self):
        self.register()
        tile = self.tile({'room_id': '12'})
        tile.resize(900, 400)
        APP.processEvents()
        region = tile._plugin_controls.widget
        tile.set_room({'room_id': 'other:12'})
        APP.processEvents()
        self.assertFalse(region.isVisible())
        tile.set_room({'room_id': '13'})
        APP.processEvents()
        self.assertTrue(region.isVisible())
        tile.set_recording_state('record')
        tile.set_recording_elapsed('123:45:56')
        APP.processEvents()
        self.assertLess(region.geometry().right(), tile.danmaku_button.x())
        self.assertTrue(tile.bottom.rect().contains(region.geometry()))
        tile.set_recording_elapsed('')
        APP.processEvents()
        self.assertEqual(region.width(), 405)

    def test_removed_callback_is_inert_and_shutdown_once(self):
        self.register()
        tile = self.tile({'room_id': '12'})
        control = self.controls[0]
        invalidate = control.ctx.invalidate_layout
        initial_room = dict(tile.room)
        self.manager.detach_tile(tile)
        tile.set_room({'room_id': 'replacement'})
        invalidate()
        self.manager.unload()
        self.assertEqual(control.stops, 1)
        self.assertEqual(control.rooms, [initial_room])

    def test_detach_restores_ordinary_bar_without_a_resize(self):
        tile = self.tile({'room_id': '12'})
        tile.resize(900, 400)
        APP.processEvents()
        original = tile.fullscreen_button.geometry()
        self.register()
        APP.processEvents()
        self.manager.detach_tile(tile)
        APP.processEvents()
        self.assertEqual(tile.bottom.layout().stretch(
            tile.bottom.layout().indexOf(tile.status_label)), 1)
        self.assertEqual(tile.fullscreen_button.geometry(), original)

    def test_failed_factory_does_not_leave_a_region_or_block_next_provider(self):
        def bad(ctx):
            QLineEdit(ctx.parent)
            raise ValueError('intentional factory failure')
        self.manager.register_tile_control('bad', 'broken', bad)
        self.register('good')
        tile = self.tile({'room_id': '12'})
        tile.resize(900, 400)
        APP.processEvents()
        self.assertEqual([e.owner for e in tile._plugin_controls.entries], ['good'])
        self.assertTrue(self.controls[0].widget.isVisible())


if __name__ == '__main__':
    unittest.main()
