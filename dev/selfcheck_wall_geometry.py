"""Live wall geometry, temporary coverage and playback identity regressions."""
from dataclasses import replace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from ddm.free_layout import MIN_EDGE, Pane, problem
from ddm.free_layout_adjust import adjust, restore_vacated, zoomed


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.a = Pane('画面', 1, (0, 0, 300, 400))
        self.b = Pane('画面', 2, (400, 0, 700, 400))
        self.c = Pane('画面', 3, (900, 0, 1000, 400))

    def test_use_empty_space_before_shrinking_then_restore(self):
        initial = (self.a, self.b, self.c)
        result, history = adjust(initial, 0, 'rb', 200, 0)
        self.assertEqual(result[1].box, (500, 0, 800, 400))
        self.assertEqual(result[2], self.c)
        result, history = adjust(result, 0, 'rb', 200, 0, history=history)
        self.assertEqual(result[1].box, (700, 0, 900, 400))
        result, history = adjust(result, 0, 'rb', -400, 0, history=history)
        self.assertEqual(result, initial)
        self.assertFalse(history)

    def test_position_and_ratio_constraints(self):
        panes = (self.a, replace(self.b, locked=True))
        result, _ = adjust(panes, 0, 'rb', 700, 0)
        self.assertEqual(result[0].box[2], 400)
        self.assertEqual(result[1], panes[1])
        locked = replace(self.b, ratio_locked=True)
        result, _ = adjust((self.a, locked, self.c), 0, 'rb', 670, 0)
        self.assertTrue(locked.allows_box(result[1].box))
        self.assertEqual(result[1].box[2] - result[1].box[0], MIN_EDGE)
        self.assertFalse(problem(result))

    def test_passive_position_not_restored_over_manual_edit(self):
        pushed, history = adjust((self.a, self.b), 0, 'rb', 200, 0)
        edited = replace(pushed[1], box=(500, 450, 800, 850))
        result, _ = adjust((pushed[0], edited), 0, 'rb', -200, 0, history=history)
        self.assertEqual(result[1], edited)

    def test_moving_the_owner_away_recovers_passive_neighbors(self):
        pushed, history = adjust((self.a, self.b), 0, 'rb', 200, 0)
        moved = replace(pushed[0], box=(0, 500, 500, 900))
        result, history = restore_vacated((moved, pushed[1]), 0, history)
        self.assertEqual(result, (moved, self.b))
        self.assertFalse(history)

    def test_side_drags_seam_but_corner_is_independent(self):
        touching = replace(self.b, box=(300, 0, 700, 400))
        panes = (self.a, touching)
        result, _ = adjust(panes, 0, 'r', -100, 0)
        self.assertEqual(result[1].box[0], 200)
        result, _ = adjust(panes, 0, 'rb', -100, -100)
        self.assertEqual(result[1], touching)

    def test_group_move_and_scale(self):
        panes = (self.a, self.b)
        result, _ = adjust(panes, 0, 'move', 10, 100, group={0, 1})
        self.assertEqual([p.box[:2] for p in result], [(10, 100), (410, 100)])
        result, _ = adjust(panes, 1, 'rb', -350, -200, group={0, 1})
        self.assertEqual([p.box for p in result], [(0, 0, 150, 200), (200, 0, 350, 200)])

    def test_zoom_restore_at_contact_and_controlled_overlap(self):
        panes = (self.a, replace(self.b, locked=True), self.c)
        home, layer = zoomed(panes, {}, 0, 'r', 150, 0)
        self.assertEqual(home[0].box[2], 400)
        self.assertEqual(layer.box, (0, 0, 700, 400))
        self.assertEqual(layer.covered, {1})
        back, layer = zoomed(home, {0: layer}, 0, 'r', -300, 0)
        self.assertIsNone(layer)
        self.assertEqual(back, home)
        back, layer = zoomed(panes, {}, 0, 'r', 70, 0, contact=home)
        self.assertEqual(back, home)
        self.assertIsNone(layer)

    def test_zoom_steps_and_overlay(self):
        panes = tuple(Pane('画面', i+1, ((i%2)*500, (i//2)*500, (i%2+1)*500, (i//2+1)*500))
                      for i in range(4)) + (Pane('弹幕', 1, (550, 0, 700, 1000), overlay=True),)
        home, layer = zoomed(panes, {}, 0, 'rb', 200, 200)
        self.assertEqual(layer.covered, {1, 2, 3})
        home, layer = zoomed(home, {0: layer}, 0, 'rb', 0, -500)
        self.assertEqual(layer.covered, {1})
        self.assertEqual(layer.box, (0, 0, 1000, 500))

    def test_zoom_lock_and_two_independent_regions(self):
        rows = (self.a, self.b, replace(self.a, number=3, box=(0, 500, 300, 900)),
                replace(self.b, number=4, box=(400, 500, 700, 900)))
        home, first = zoomed(rows, {}, 0, 'r', 200, 0)
        home, second = zoomed(home, {0: first}, 2, 'r', 200, 0)
        self.assertEqual(first.covered, {1})
        self.assertEqual(second.covered, {3})
        _, blocked = zoomed(home, {0: first, 2: second}, 0, 'b', 0, 500)
        self.assertEqual(blocked, first)
        locked = replace(self.a, ratio_locked=True)
        home, layer = zoomed((locked, self.b), {}, 0, 'r', 200, 0)
        self.assertTrue(locked.allows_box(home[0].box))
        self.assertTrue(layer is None or locked.allows_box(layer.box))

    def test_irregular_neighbour_needs_deliberate_coverage(self):
        tall = replace(self.b, box=(300, 0, 600, 800))
        home, layer = zoomed((self.a, tall), {}, 0, 'rb', 20, 10)
        self.assertIsNone(layer)
        home, layer = zoomed(home, {}, 0, 'rb', 300, 400)
        self.assertEqual(layer.box, (0, 0, 600, 800))
        _, previous = zoomed(home, {0: layer}, 0, 'rb', -200, -300)
        self.assertEqual(previous, layer)
        _, previous = zoomed(home, {0: layer}, 0, 'rb', -300, -400)
        self.assertIsNone(previous)

    def test_ratio_lock_setting_applies_to_coverage_only(self):
        locked = replace(self.a, ratio_locked=True)
        peer = replace(self.b, box=(300, 0, 600, 400))
        home, strict = zoomed((locked, peer), {}, 0, 'r', 100, 0)
        self.assertIsNone(strict)
        home, free = zoomed(home, {}, 0, 'r', 100, 0, keep_ratio=False)
        self.assertTrue(locked.allows_box(home[0].box))
        self.assertEqual(free.box, (0, 0, 600, 400))


class WallGestureTests(unittest.TestCase):
    def setUp(self):
        from selfcheck_free_layout import PlaybackWallTests
        fixture = PlaybackWallTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.host = host = fixture.host(4, '2x2')
        self.wall = host.wall
        panes = [Pane('画面', i+1, ((i%2)*500, (i//2)*500, (i%2+1)*500, (i//2+1)*500))
                 for i in range(4)]
        key, _, _ = fixture.save_design(host, panes)
        self.assertTrue(host.layout_presets.apply(key))
        self.editor = fixture.open_live_tools(host)
        self.editor.snap.setChecked(False)
        self.interaction = self.wall._border_interaction
        self.tiles = self.wall.tiles[:4]
        for i, tile in enumerate(self.tiles):
            tile.set_muted(i == 3)
            host.players[tile] = Mock(video_fits_16_9=True)

    def drag(self, tile, offset, *, ctrl=True, center=False, cancel=False):
        pos = tile.rect().center() if center else QPoint(tile.width() - 2, tile.height() // 2)
        mod = Qt.ControlModifier if ctrl else Qt.NoModifier
        end = tile.mapToGlobal(pos) + offset
        QTest.mousePress(tile, Qt.LeftButton, mod, pos=pos)
        for kind in (QEvent.MouseMove, QEvent.MouseButtonRelease):
            release = kind == QEvent.MouseButtonRelease
            if cancel and release:
                QTest.keyClick(self.wall, Qt.Key_Escape)
                break
            QApplication.sendEvent(self.wall, QMouseEvent(kind, QPointF(self.wall.mapFromGlobal(end)), QPointF(end),
                                                         Qt.LeftButton if release else Qt.NoButton,
                                                         Qt.NoButton if release else Qt.LeftButton, mod))
            self.interaction.flush()
        QApplication.processEvents()

    def test_cover_keeps_players_and_restores_only_hovered_owner(self):
        a, b, c, d = self.tiles
        page = self.wall.free_page
        before = [tile.geometry() for tile in self.tiles]
        self.drag(a, QPoint(40, 0))
        self.drag(c, QPoint(40, 0))
        self.assertEqual(set(self.interaction.zoom.layers), {0, 2})
        self.assertEqual([tile.isHidden() for tile in self.tiles], [False, True, False, True])
        self.assertEqual(a.geometry(), before[0].united(before[1]))
        self.assertEqual(self.wall.free_page, page)
        player = self.host.players[b]
        player.set_muted.assert_called_with(True)
        self.assertFalse(b.muted)
        self.host.stream_playback.sync_tile_playback()
        self.host.stream_playback.audit_audio()
        self.assertIs(self.host.players[b], player)
        player.sync_audio.assert_called_with(b.volume, True, b.audio_channel)
        with patch('ddm.free_layout_input.QCursor') as cursor:
            cursor.pos.return_value = a.mapToGlobal(a.rect().center())
            QTest.keyClick(self.wall, Qt.Key_Escape)
        self.assertTrue(b.isVisible())
        self.assertEqual(self.interaction.zoom.layers.keys(), {2})
        player.set_muted.assert_called_with(False)
        self.assertTrue(d.isHidden())
        self.editor.cancel()
        QApplication.processEvents()
        self.assertTrue(d.isVisible())
        self.host.players[d].set_muted.assert_called_with(True)
        self.assertEqual([tile.geometry() for tile in self.tiles], before)

    def test_escape_during_drag_and_reverse_after_release(self):
        a, b = self.tiles[:2]
        self.drag(a, QPoint(40, 0), cancel=True)
        self.assertFalse(self.interaction.zoom.layers)
        self.assertTrue(b.isVisible())
        self.drag(a, QPoint(40, 0))
        self.assertTrue(b.isHidden())
        self.drag(a, QPoint(-a.width() // 2 - 4, 0))
        self.assertTrue(b.isVisible())
        self.assertFalse(self.interaction.zoom.layers)

    def test_drag_on_another_video_uses_hot_swap(self):
        a, b = self.tiles[:2]
        before = dict(self.host.players)
        self.drag(a, b.geometry().center() - a.geometry().center(), ctrl=False, center=True)
        self.assertEqual(self.wall.tiles[:2], [b, a])
        self.assertEqual(self.host.players, before)

    def test_crossing_temporary_zoom_does_not_dismiss_it(self):
        a, b, c, d = self.tiles
        self.drag(a, QPoint(40, 0))
        self.drag(c, b.geometry().center() - c.geometry().center(), ctrl=False, center=True)
        self.assertEqual(self.interaction.zoom.layers.keys(), {0})
        self.assertTrue(b.isHidden())
        self.assertEqual(self.wall.tiles[:4], [a, b, c, d])
        self.wall.layout_control.wheel_free_at(a.geometry().center(), -1, False)
        self.assertTrue(b.isHidden())
        self.assertEqual(self.interaction.zoom.layers.keys(), {0})

    def test_fullscreen_and_layout_switch_release_hidden_audio(self):
        a, b = self.tiles[:2]
        self.drag(a, QPoint(40, 0))
        self.wall.set_fullscreen_tile(a)
        self.assertFalse(self.interaction.zoom.layers)
        self.assertFalse(b._wall_covered)
        self.assertTrue(b.isHidden())
        self.wall.set_fullscreen_tile(None)
        self.assertTrue(b.isVisible())
        self.drag(a, QPoint(40, 0))
        self.assertTrue(b.isHidden())
        self.wall.set_layout('2x2')
        self.assertFalse(self.interaction.zoom.layers)
        self.assertTrue(b.isVisible())
        self.assertFalse(b._wall_covered)
        self.host.players[b].set_muted.assert_called_with(False)

    def test_hiding_host_releases_temporary_projection(self):
        a, b = self.tiles[:2]
        self.drag(a, QPoint(40, 0))
        self.host.hide()
        QApplication.processEvents()
        self.assertFalse(self.interaction.zoom.layers)
        self.assertFalse(b._wall_covered)
        self.host.show()
        QApplication.processEvents()
        self.assertTrue(b.isVisible())

    def test_unshared_corner_not_available_outside_live_mode(self):
        self.editor.cancel()
        QApplication.processEvents()
        tile = self.tiles[0]
        self.interaction.begin_free(tile, 0, ['right', 'bottom'], tile.mapToGlobal(tile.rect().bottomRight()))
        self.assertIsNone(self.interaction.drag)


if __name__ == '__main__':
    unittest.main()
