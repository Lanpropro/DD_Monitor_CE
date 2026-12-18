"""Offline integration checks for per-pane source policies and content conversion."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import selfcheck_pane_danmaku as fixtures
from PySide6.QtCore import QRect, Qt
from ddm import layouts, room_presets
from PySide6.QtTest import QTest
from ddm.free_layout import CollapsedLayout, Pane, primary_video
from ddm.free_layout_editor import FreeLayoutEditor, capture_wall
from ddm.free_layout_wall import FreePage
from ddm.pane_danmaku import validate_panels


def design(split=500):
    return [Pane('画面', 3, (0, 0, split, 600)), Pane('画面', 8, (split, 0, 1000, 600)),
            Pane('弹幕', 1, (0, 600, 500, 1000), 3), Pane('弹幕', 2, (500, 600, 1000, 1000), 8)]


class WallSourcesTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.PaneDanmakuTests.setUpClass.__func__)
    setUp = fixtures.PaneDanmakuTests.setUp
    window = fixtures.PaneDanmakuTests.window
    close_window = fixtures.PaneDanmakuTests.close_window

    def host(self, *, free=True, split=500):
        rooms = [dict(room_id=str(i), uname=f'主播 {i}', live=True) for i in (101, 102)]
        host = self.window(rooms, offscreen=True, layout_id='2x2')
        host.settings['close_behavior'] = 'exit'
        wall = host.wall
        if free:
            directory = TemporaryDirectory()
            self.addCleanup(directory.cleanup)
            wall.free_layouts.directory = Path(directory.name)
            key = 'free:' + 'a' * 32 + ':landscape'
            wall.free_layouts.applied[key] = FreePage.ordered('两路画面', design(split))
            host.window_layout.on_layout_changed(key, preserve_rooms=True)
        else:
            host.configure_wall_panes({2: wall.tiles[0], 3: wall.tiles[1]})
        self.app.processEvents()
        return host, wall, wall.pane_danmaku

    def test_side_and_bottom_shapes_are_only_available_for_legacy_layouts(self):
        hidden = {'main_side', 'side_main2', 'portrait_bottom2', 'portrait_bottom4', 'portrait_bottom6'}
        self.assertTrue(hidden.issubset(layouts.BY_ID))
        for _, group in layouts.GROUPS:
            for item in group:
                self.assertNotIn(item['id'], hidden)
                self.assertNotIn(layouts.counterpart(item['id'], not layouts.is_portrait_layout(item['id'])), hidden)
        for small in (2, 4, 6):
            key, legacy = f'portrait_bottom{small}', f'portrait_dm{small}'
            self.assertIsNone(layouts.danmaku_cell(key))
            self.assertEqual(layouts.danmaku_cell(legacy), small + 1)
            def geometry(identifier):
                snapshot = {'layout': {'id': identifier, 'ratios': {}}}
                return room_presets.thumbnail_geometry(snapshot, QRect(0, 0, 480, 960))
            self.assertEqual(geometry(key), geometry(legacy))
        host, wall, panes = self.host(free=False)
        from ddm.layout_picker import LayoutPicker
        with patch.dict(host.layout_presets.overrides, {'side_main2': {'ratios': {}}}):
            picker = LayoutPicker('main_side', presets_host=host)
            self.addCleanup(picker.deleteLater)
            self.assertTrue({'main_side', 'side_main2'}.issubset(picker.card_ids()))
            picker.set_group('竖屏布局')
            self.assertTrue(hidden.isdisjoint(picker.card_ids()))
        host._on_layout_changed('main_side')
        self.assertFalse(panes.bindings())
        first, second = wall.tiles
        rect = second.geometry()
        host.switch_tile_to_danmaku(1)
        self.app.processEvents()
        self.assertTrue(panes.panels[1].source_picker.expanded)
        self.assertIsNone(panes.target(panes.panels[1]))
        panes.request(1, video=True)
        self.assertEqual(wall.tiles, [first, second])
        self.assertEqual(second.geometry(), rect)
        self.assertFalse(second.room.get("room_id"))

    def test_global_policy_on_hot_and_cold_swap_and_room_replacement(self):
        for free in (False, True):
            for follows in (True, False):
                with self.subTest(free=free, follows=follows):
                    host, wall, panes = self.host(free=free)
                    host.settings['pane_danmaku_follows_room'] = follows
                    first, second = wall.tiles[:2]
                    panel = panes.panels[2]
                    self.assertIs(panes.target(panel), first)
                    with patch.dict(host.players, {first: Mock(), second: Mock()}):
                        self.assertTrue(host._hot_swap(first, second))
                    self.assertIs(panes.target(panel), first if follows else second)
                    with patch.object(host, '_hot_swap', return_value=False):
                        host.room_placement.swap_tile_widgets(first, second)
                    self.assertEqual(panel._linked_room_id, '101')
                    room = dict(room_id='103', uname='主播 103', live=True)
                    wall.tiles[0].set_room(room)
                    host.sync_danmaku()
                    self.assertEqual(panel._linked_room_id, '' if follows else '103')
                    if follows:
                        self.assertEqual(panes.bindings()[2], -1)
                        self.assertIsNone(panes.target(panel))
                    else:
                        self.assertIs(panes.target(panel), wall.tiles[0])

    def test_follow_main_is_per_pane_keeps_last_on_tie_and_yields_to_manual_choice(self):
        host, wall, panes = self.host(split=300)
        first, second = wall.tiles[:2]
        panel, other = panes.panels[2], panes.panels[3]
        menu = panes.create_menu(2)
        self.addCleanup(menu.deleteLater)
        next(action for action in menu.actions() if action.text() == '跟随主画面').trigger()
        self.assertIs(panes.target(panel), second)
        self.assertEqual(panes.sources.main_cells(), {2})
        for split, expected in ((500, second), (700, first)):
            page = wall.free_page
            wall.layout_control.commit_free_page(page.with_panes(design(split)[:2] + list(page.panes[2:])))
            self.assertIs(panes.target(panel), expected)
            self.assertIs(panes.target(other), second)
        state = wall.free_page.state()
        self.assertTrue(FreePage.from_state(state).panes[2].follow_main)
        self.assertNotIn('101', str(state))
        panel.source_picker.choose(second)
        self.assertIs(panes.target(panel), second)
        self.assertFalse(panes.sources.main_cells())
        host._on_close_tile(dict(second.room))
        self.assertIsNone(panes.target(panel))
        self.assertEqual(panes.bindings()[2], -1)

    def test_normal_follow_main_survives_layout_capture_and_room_snapshot(self):
        host, wall, panes = self.host(free=False)
        panes.follow_main(2, True)
        self.assertEqual(panes.sources.main_cells(), {2})
        entry = panes.state()['2x2'][0]
        self.assertEqual(entry, {'cell': 2, 'source': 0, 'follow_main': True})
        self.assertEqual(host.room_preset_snapshot()['layout']['panels'][0], entry)
        self.assertEqual(sum(p.follow_main for p in capture_wall(wall)[1]), 1)
        panes.choose_source(panes.panels[2], wall.tiles[0])
        self.assertFalse(panes.sources.main_cells())
        with self.assertRaises(ValueError):
            validate_panels([dict(entry, follow_main=1)], 4)

    def test_matching_ordinary_panes_can_split_their_follow_rules(self):
        host, wall, panes = self.host(free=False)
        host.configure_wall_panes({2: wall.tiles[0], 3: wall.tiles[0]})
        self.assertEqual(len(panes.rendered()), 1)
        panes.follow_main(2, True)
        self.assertEqual(panes.sources.main_cells(), {2})
        self.assertEqual(len(panes.rendered()), 2)
        host.settings['pane_danmaku_follows_room'] = False
        first, second = wall.tiles[:2]
        with patch.dict(host.players, {first: Mock(), second: Mock()}):
            self.assertTrue(host._hot_swap(first, second))
        self.assertIs(panes.target(panes.panels[2]), first)
        self.assertIs(panes.target(panes.panels[3]), second)

    def test_new_chat_requests_source_even_after_selecting_video(self):
        host, wall, panes = self.host()
        wall.layout_control.commit_free_page(wall.free_page.with_panes(design()[:2]))
        editor = FreeLayoutEditor.open_on_wall(host, live=True)
        self.app.processEvents()
        editor.sync(0)
        editor.add_chat.click()
        canvas = editor.canvas
        self.assertEqual(canvas.tool.source, 0)
        rect = canvas.tile_rect((500, 640, 950, 960))
        QTest.mousePress(canvas, Qt.LeftButton, pos=rect.topLeft().toPoint())
        QTest.mouseRelease(canvas, Qt.LeftButton, pos=rect.bottomRight().toPoint())
        self.app.processEvents()
        panel = panes.panels[2]
        self.assertTrue(panel.source_picker.expanded)
        self.assertIsNone(panes.target(panel))
        panel.source_picker.choose(wall.tiles[1])
        self.assertIs(panes.target(panel), wall.tiles[1])
        editor.sync(2)
        editor.bind_combo(editor.source.findData(-1))
        self.assertEqual(panes.sources.main_cells(), {2})
        editor.bind_combo(editor.source.findData(3))
        self.assertFalse(panes.sources.main_cells())
        self.assertIs(panes.target(panel), wall.tiles[0])
        editor.cancel()

    def test_chat_to_empty_video_keeps_sibling_panels_and_both_variants(self):
        host, wall, panes = self.host()
        other = panes.panels[3]
        before = wall.free_page
        compact = CollapsedLayout.from_panes(1.5, design(350))
        wall.layout_control.commit_free_page(replace(before, collapsed=compact))
        panes.follow_main(2, True)
        menu = panes.create_menu(2)
        self.addCleanup(menu.deleteLater)
        next(action for action in menu.actions() if action.text() == '切换为画面').trigger()
        self.app.processEvents()
        after = wall.free_page
        self.assertEqual(after.video_count, 3)
        self.assertFalse(wall.tiles[2].room.get('room_id'))
        self.assertEqual(after.panes[2].box, before.panes[2].box)
        self.assertFalse(after.panes[2].follow_main)
        self.assertEqual(after.collapsed.apply(after.panes)[2].box, design(350)[2].box)
        self.assertIs(panes.panels[3], other)
        self.assertIs(panes.target(other), wall.tiles[1])

    def test_equal_thirds_and_invalid_follow_marker(self):
        cuts = (0, 333, 667, 1000)
        panes = [Pane('画面', row * 3 + col + 1,
                      (cuts[col], cuts[row], cuts[col + 1], cuts[row + 1]))
                 for row in range(3) for col in range(3)]
        self.assertIsNone(primary_video(panes))
        with self.assertRaises(ValueError):
            FreePage.ordered('三等分', panes).with_panes([replace(panes[0], follow_main=True)])


if __name__ == '__main__':
    unittest.main()
