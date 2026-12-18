"""Offline checks for applying preset shapes on the live free-layout wall."""
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from ddm import layouts
from ddm.free_layout import Pane, problem
from ddm.free_layout_templates import arrange, preset_shape
import selfcheck_free_layout as fixtures


class ShapeTests(unittest.TestCase):
    def test_builtins_supply_shapes_and_respect_saved_geometry(self):
        for key in layouts.BY_ID:
            with self.subTest(key=key):
                panes = preset_shape(key, {})
                self.assertEqual(len(panes), layouts.capacity(key))
                self.assertFalse(problem(panes))
                self.assertTrue(all(p.kind == '画面' for p in panes))
        split = preset_shape('1x2', {'root': [.65, .35]})
        self.assertEqual(split[0].box, (0, 0, 650, 1000))
        grid = layouts.even_cells(3, 3)
        grid[0], grid[1] = (0, 0, 1, 2), None
        self.assertEqual(len(preset_shape('custom_grid9', {'grid': grid})), 8)

    def test_split_only_the_selected_slot_and_preserve_locks(self):
        fixed = Pane('画面', 5, (0, 0, 500, 1000), locked=True, ratio_locked=True)
        chat = Pane('弹幕', 2, (500, 0, 1000, 1000), 5)
        result = arrange([fixed, chat], {0}, preset_shape('1x2', {}), fixed.box)
        self.assertEqual(result[0], chat)
        self.assertEqual(result[1].box, (0, 0, 250, 500))
        self.assertTrue(result[1].locked and result[1].ratio_locked)
        self.assertEqual(result[2].box, (250, 0, 500, 1000))
        self.assertTrue(result[1].group == result[2].group > 0)
        self.assertFalse(problem(result))

    def test_main_first_then_visual_order_and_no_dangling_sources(self):
        panes = [Pane('画面', 1, (0, 500, 300, 1000)), Pane('画面', 3, (0, 0, 300, 500)),
                 Pane('画面', 10, (300, 0, 800, 1000)), Pane('弹幕', 1, (800, 0, 1000, 1000), 1)]
        result = arrange(panes, {0, 1, 2}, preset_shape('1x2', {}), (0, 0, 800, 1000))
        self.assertEqual([p.number for p in result[1:]], [10, 3])
        self.assertEqual(result[0].source, 0)
        self.assertFalse(problem(result))

    def test_user_template_rebinds_sources_to_new_slots(self):
        video = Pane('画面', 9, (0, 0, 1000, 1000))
        shape = [Pane('画面', 22, (0, 0, 600, 1000)), Pane('弹幕', 7, (600, 0, 1000, 1000), 22)]
        result = arrange([video], {0}, shape, video.box, typed=True)
        self.assertEqual(result[0].number, 9)
        self.assertEqual(result[1].source, 9)
        self.assertFalse(problem(result))

    def test_preserve_user_groups_without_joining_unrelated_wall_groups(self):
        existing = Pane('画面', 9, (0, 0, 400, 1000), group=1)
        shape = [Pane('画面', i+1, (250*i, 0, 250*(i+1), 1000), group=1+i//2) for i in range(4)]
        result = arrange([existing], set(), shape, (400, 0, 1000, 1000), typed=True)
        self.assertEqual([pane.group for pane in result], [1, 2, 2, 3, 3])


class LiveTemplateTests(unittest.TestCase):
    setUp = fixtures.PlaybackWallTests.setUp
    host = fixtures.PlaybackWallTests.host
    save_design = fixtures.PlaybackWallTests.save_design
    open_live_tools = fixtures.PlaybackWallTests.open_live_tools

    def test_merge_confirm_undo_and_selection_do_not_restart_survivor(self):
        host = self.host(2, '1x2')
        editor = self.open_live_tools(host)
        wall = host.wall
        before = wall.free_page
        left, right = wall.tiles[:2]
        right.set_volume(28)
        right.set_muted(True)
        host.players[left] = player = Mock()
        host.start_tile.reset_mock()
        editor.sync(1, {0, 1})
        with patch.object(host.room_preset_control, 'confirm_removed_recordings', return_value=False):
            editor.templates.merge.click()
        self.assertEqual(wall.free_page, before)
        self.assertEqual(wall.tiles[:2], [left, right])
        editor.templates.merge.click()
        self.assertEqual(wall.free_page.video_count, 1)
        self.assertIs(wall.tiles[0], left)
        self.assertIs(host.players[left], player)
        host.start_tile.assert_not_called()
        self.assertFalse(right.room.get('room_id'))
        self.assertTrue(editor.undo_button.isEnabled())
        editor.undo_button.click()
        self.assertEqual(wall.free_page, before)
        self.assertIs(wall.tiles[0], left)
        self.assertIs(host.players[left], player)
        restored = wall.tiles[1]
        self.assertEqual((restored.room['room_id'], restored.volume, restored.muted), ('102', 28, True))
        host.start_tile.assert_called_once_with(restored)
        self.assertFalse(editor.undo_button.isEnabled())
        editor.cancel()

    def test_split_group_and_regroup_without_disturbing_the_other_slot(self):
        host = self.host(2, '1x2')
        editor = self.open_live_tools(host)
        original = editor.panes
        tile = host.wall.tiles[1]
        tools = editor.templates
        for hidden in ('dm_pair', 'main_side', 'side_main2', 'portrait_bottom2'):
            self.assertEqual(tools.choices.findData(hidden), -1)
        tools.choices.setCurrentIndex(tools.choices.findData('2x2'))
        editor.sync(0)
        tools.selection.click()
        self.assertEqual(len(editor.panes), 5)
        self.assertEqual(editor.panes[1], original[1])
        self.assertIs(host.wall.tiles[1], tile)
        self.assertEqual(len(editor.canvas.indices), 4)
        editor.sync(0)
        self.assertEqual(editor.canvas.indices, {0})
        tools.select_group.click()
        self.assertEqual(len(editor.canvas.indices), 4)
        editor.ungroup.click()
        self.assertFalse(any(p.group for p in editor.panes))
        editor.group_button.click()
        self.assertEqual(len({editor.panes[i].group for i in editor.canvas.indices}), 1)
        for _ in range(3):
            editor.undo_button.click()
        self.assertEqual(editor.panes, original)
        editor.cancel()

    def test_drag_region_and_apply_saved_typed_template(self):
        host = self.host(1, '1x1')
        key, _, path = self.save_design(host, [Pane('画面', 9, (0, 0, 400, 1000)),
                                               Pane('弹幕', 2, (400, 0, 500, 1000), 9)])
        original = path.read_bytes()
        editor = self.open_live_tools(host)
        tools = editor.templates
        tools.choices.setCurrentIndex(tools.choices.findData(key))
        tools.wall.click()
        self.assertEqual(editor.panes[1].source, editor.panes[0].number)
        self.assertIs(host.wall.pane_danmaku.target(host.wall.pane_danmaku.rendered()[0]), host.wall.tiles[0])
        before = editor.panes
        tools.choices.setCurrentIndex(tools.choices.findData('2x2'))
        tools.region.click()
        canvas = editor.canvas
        self.assertTrue(canvas.template)
        rect = canvas.tile_rect((550, 50, 950, 950))
        QTest.mousePress(canvas, Qt.LeftButton, pos=rect.topLeft().toPoint())
        QTest.mouseRelease(canvas, Qt.LeftButton, pos=rect.bottomRight().toPoint())
        self.assertEqual(len(editor.panes), 6, editor.hint.text())
        self.assertEqual(len(canvas.indices), 4)
        self.assertIsNone(canvas.tool)
        editor.undo_button.click()
        self.assertEqual(editor.panes, before)
        editor.undo_button.click()
        self.assertEqual(len(editor.panes), 1)
        self.assertFalse(host.wall.pane_danmaku.rendered())
        editor.cancel()
        self.assertEqual(path.read_bytes(), original)

    def test_marquee_selects_playing_slots_and_group_shortcuts_work_on_wall(self):
        host = self.host(2, '1x2')
        panes = [Pane('画面', 1, (0, 0, 400, 500)), Pane('画面', 2, (500, 0, 900, 500))]
        key, _, _ = self.save_design(host, panes)
        self.assertTrue(host.layout_presets.apply(key))
        editor = self.open_live_tools(host)
        canvas = editor.canvas
        editor.sync()
        area = canvas.tile_rect((50, 100, 700, 750))
        QTest.mousePress(canvas, Qt.LeftButton, Qt.ControlModifier, pos=area.bottomRight().toPoint())
        self.assertIsNotNone(canvas.marquee)
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.ControlModifier, pos=area.topLeft().toPoint())
        self.assertEqual(canvas.indices, {0, 1})
        self.assertEqual(len(editor.panes), 2)
        for tile in host.wall.tiles[:2]:
            self.assertTrue(host.wall._pane_borders[tile]._selected_for_drawing())
        host.wall.setFocus()
        QTest.keyClick(host.wall, Qt.Key_G, Qt.ControlModifier)
        self.assertTrue(editor.panes[0].group == editor.panes[1].group > 0)
        QTest.keyClick(host.wall, Qt.Key_G, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertEqual(list(editor.panes), panes)
        editor.cancel()

    def test_automatic_main_source_is_part_of_the_template_undo_step(self):
        host = self.host(2, '1x2')
        panes = [Pane('画面', 1, (0, 0, 600, 1000)), Pane('画面', 2, (600, 0, 1000, 550)),
                 Pane('弹幕', 1, (600, 550, 1000, 1000), source=2, follow_main=True)]
        key, _, _ = self.save_design(host, panes)
        editor = self.open_live_tools(host)
        previous = editor.panes
        host.sync_danmaku.side_effect = host.wall.pane_danmaku.sources.refresh
        tools = editor.templates
        tools.choices.setCurrentIndex(tools.choices.findData(key))
        tools.wall.click()
        self.assertEqual(editor.panes[-1].source, editor.panes[0].number)
        self.assertEqual(len(editor.history), 1)
        editor.undo_button.click()
        self.assertEqual(editor.panes, previous)
        editor.cancel()


if __name__ == '__main__':
    unittest.main()
