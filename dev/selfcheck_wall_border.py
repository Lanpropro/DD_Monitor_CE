"""One wall's border session, cancellation and Qt ownership; synthetic panes, no media."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import isValid

from ddm.app_shortcuts import AppShortcuts
from ddm.free_layout import Pane
from ddm.free_layout_live import LiveDrawingCanvas
from ddm.free_layout_snap import retain_matches, snap_drag
from ddm.free_layout_wall import FreePage
from ddm.wall_border import WallBorderInteraction, WallPaneBorder, WallResizePreview
from ddm.wall_widgets import WallGrid


class WallBorderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.wall = WallGrid([], layout_id='corner')
        self.wall.setAttribute(Qt.WA_ShowWithoutActivating)
        self.wall.setGeometry(-20000, -20000, 1200, 800)
        self.wall.show()
        self.app.processEvents()

    def tearDown(self):
        if isValid(self.wall):
            self.wall.close()
            self.wall.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def begin(self):
        border = self.wall._pane_borders[self.wall.tiles[0]]
        edges = {'right': border.targets['right']}
        origin = QPoint(100, 100)
        self.wall._begin_border_drag(border, edges, origin)
        self.assertIs(self.wall._border_drag['border'], border)
        return border, origin

    def test_live_move_snaps_independently_and_alt_releases_both_axes(self):
        canvas = LiveDrawingCanvas(self.wall)
        page = FreePage('test', (Pane('画面', 1, (50, 70, 250, 270)), Pane('画面', 2, (400, 400, 680, 550))))

        def move(x, y, bypass=False):
            return snap_drag(canvas, page, 0, 'move', QPoint(x, y), QRect(0, 0, 1000, 1000), False, False, bypass)

        self.assertEqual(move(147, 302), QPoint(150, 305))
        self.assertEqual(canvas.guides.matches, [(1, 400), (2, 475)])
        self.assertEqual(move(158, 320), QPoint(150, 320))
        self.assertEqual(move(160, 320), QPoint(160, 320))
        self.assertEqual(move(147, 302, True), QPoint(147, 302))
        self.assertFalse(any(canvas.guides.matches))
        # Moving across a neighbour remains possible before release.
        self.assertEqual(move(389, 305), QPoint(390, 305))

    def test_live_grid_snap_respects_fitted_board_and_fractional_pixels(self):
        canvas = LiveDrawingCanvas(self.wall)
        canvas.set_snap(False)
        canvas.set_grid_snap(True)
        canvas.set_grid_spec((3, 4))
        page = FreePage('test', (Pane('画面', 1, (40, 50, 240, 250)),), fitted=True, aspect=.5)
        area = QRect(99, 14, 400, 700)
        delta = snap_drag(canvas, page, 0, 'move', QPoint(31, 0), area, True, False, False)
        result = page.resized(0, 'move', delta, area, True, False)
        self.assertEqual(result.panes[0].box, (133, 50, 333, 250))
        self.assertEqual(canvas.guides.matches[0], (1, 333))
        canvas.set_grid_snap(False)
        self.assertEqual(snap_drag(canvas, page, 0, 'move', QPoint(31, 0), area, True, False, False), QPoint(31, 0))

    def test_live_resize_matches_peer_size_and_keeps_locked_corner_proportional(self):
        canvas = LiveDrawingCanvas(self.wall)
        area = QRect(0, 0, 1000, 1000)
        edges = ['right', 'bottom']
        peer = Pane('画面', 2, (550, 600, 820, 750))
        for pane, delta, expected in (
                (Pane('画面', 1, (50, 70, 250, 270)), QPoint(68, -46), (50, 70, 320, 220)),
                (Pane('画面', 1, (50, 70, 250, 170), ratio_locked=True), QPoint(58, 60), (50, 70, 320, 205))):
            page = FreePage('test', (pane, peer))
            change = snap_drag(canvas, page, 0, edges, delta, area, False, False, False)
            result = page.resized(0, edges, change, area, False, False)
            self.assertEqual(result.panes[0].box, expected)
            retain_matches(canvas, pane.box)
            self.assertFalse(any(canvas.guides.matches))

    def test_live_proportional_snap_does_not_pin_a_tall_narrow_pane(self):
        canvas = LiveDrawingCanvas(self.wall)
        page = FreePage('test', (Pane('弹幕', 1, (476, 100, 500, 900)),))
        area, edges = QRect(0, 0, 1000, 1000), ['right', 'bottom']
        delta = snap_drag(canvas, page, 0, edges, QPoint(0, 14), area, False, True, False)
        result = page.resized(0, edges, delta, area, False, True)
        self.assertEqual(result.panes[0].box, (476, 100, 500, 914))

    def free_wheel(self, *panes):
        wall = self.wall
        key = 'free:' + 'a' * 32 + ':landscape'
        wall.free_layouts.applied[key] = FreePage('test', panes)
        wall.set_layout(key)
        wall._border_interaction.drawing = SimpleNamespace(
            editing_wall=lambda: True, target=None, canvas=LiveDrawingCanvas(wall))
        self.addCleanup(setattr, wall._border_interaction, 'drawing', None)
        wall.wall = wall
        self.addCleanup(delattr, wall, 'wall')
        wall.picture_in_picture = SimpleNamespace(floating=None)
        wall._fullscreen_tile = None
        wall.shortcuts, wall.settings = {}, {}
        shortcuts = AppShortcuts(wall)

        def send(cell, delta=120, modifiers=Qt.ControlModifier, receiver=None, buttons=Qt.NoButton):
            target = wall._preset_widgets()[cell]
            point = target.mapToGlobal(target.rect().center())
            watched = receiver or target
            event = QWheelEvent(QPointF(watched.mapFromGlobal(point)), QPointF(point), QPoint(), QPoint(0, delta),
                                buttons, modifiers, Qt.ScrollUpdate, False)
            return shortcuts.eventFilter(watched, event)
        return send

    def test_free_wheel_proportional_at_boundary_is_reversible_and_rebindable(self):
        pane = Pane('画面', 1, (700, 800, 1000, 1000), ratio_locked=True)
        wheel = self.free_wheel(pane)
        old = self.wall.free_page
        custom = Qt.ControlModifier | Qt.AltModifier
        self.wall.shortcuts.update(layout_grow='Ctrl+Alt+WheelDown', layout_shrink='Ctrl+Alt+WheelUp')
        self.assertFalse(wheel(0))
        for _ in range(2):
            self.assertTrue(wheel(0, -120, custom))
        grown = self.wall.free_page.panes[0]
        self.assertLess(grown.box[0], pane.box[0])
        self.assertEqual(grown.box[2:], (1000, 1000))
        self.assertTrue(pane.allows_box(grown.box))
        for _ in range(2):
            self.assertTrue(wheel(0, 120, custom))
        self.assertEqual(self.wall.free_page, old)
        wheel(0, 120, Qt.AltModifier)
        self.assertEqual(self.wall.free_page, old)

    def test_free_wheel_height_does_not_drag_shared_edges_or_unlock_positions(self):
        tile = Pane('画面', 1, (0, 100, 500, 500), locked=True)
        chat = Pane('弹幕', 1, (0, 500, 500, 800), source=1)
        wheel = self.free_wheel(tile, chat)
        wheel(0, 120, Qt.AltModifier)
        self.assertEqual(self.wall.free_page.panes, (tile, chat))
        self.assertTrue(wheel(1, -120, Qt.AltModifier))
        first, second = self.wall.free_page.panes
        self.assertEqual(first, tile)
        self.assertEqual(second.box[:3], chat.box[:3])
        self.assertGreater(second.box[3], chat.box[3])
        wheel(1, 120, Qt.AltModifier)
        self.assertEqual(self.wall.free_page.panes, (tile, chat))
        wheel(0, -120)
        self.assertEqual(self.wall.free_page.panes[0].box[:2], tile.box[:2])
        self.assertEqual(self.wall.free_page.panes[1], chat)

    def test_free_wheel_retraces_corner_switch_but_never_undoes_other_edits(self):
        # After one step only the left side has room. Recomputing the anchor
        # on the reverse step used to move the left edge from 67 to 133.
        tile = Pane('画面', 1, (67, 845, 722, 958))
        peer = Pane('画面', 2, (800, 0, 1000, 1000))
        wheel = self.free_wheel(tile, peer)
        wall = self.wall
        wheel(0)
        self.assertGreater(wall.free_page.panes[0].box[2], tile.box[2])
        wheel(0, -120)
        self.assertEqual(wall.free_page.panes, (tile, peer))
        wheel(0)
        changed = Pane('画面', 2, (820, 0, 1000, 1000))
        wall.layout_control.commit_free_page(FreePage('test', (wall.free_page.panes[0], changed)))
        wheel(0, -120)
        self.assertEqual(wall.free_page.panes[1], changed)
        wall.layout_control.sidebar_collapse_changed(True)
        self.assertFalse(wall._free_wheel_steps)
        wheel(0)
        self.assertTrue(wall._free_wheel_steps)
        wall.set_layout('2x2')
        self.assertFalse(wall._free_wheel_steps)

    def test_free_wheel_ignores_other_surfaces_controls_popups_and_drags(self):
        wheel = self.free_wheel(Pane('画面', 1, (100, 100, 500, 500)))
        page = self.wall.free_page
        with patch.object(self.wall._border_interaction, 'drawing', None):
            self.assertFalse(wheel(0))
            self.assertIs(self.wall.free_page, page)
        other = QWidget()
        self.assertFalse(wheel(0, receiver=other))
        self.assertFalse(wheel(0, buttons=Qt.LeftButton))
        with patch.object(QApplication, 'activePopupWidget', return_value=other):
            self.assertFalse(wheel(0))
        with patch.object(self.wall._border_interaction, 'drag', {}):
            self.assertFalse(wheel(0))
        with patch.object(self.wall, 'fullscreen_tile', self.wall.tiles[0]):
            self.assertFalse(wheel(0))
        wheel(0, receiver=self.wall.tiles[0].volume_button)
        self.assertEqual(self.wall.free_page, page)
        self.wall.set_layout('2x2')
        self.assertFalse(wheel(0))

    def test_free_wheel_overlay_and_collapsed_arrangement_are_independent(self):
        tile = Pane('画面', 1, (0, 0, 800, 800))
        chat = Pane('弹幕', 1, (250, 250, 550, 550), source=1, overlay=True)
        wheel = self.free_wheel(tile, chat)
        self.assertFalse(wheel(1))  # Ctrl over chat must not reach the underlying video.
        compact = FreePage('test', (tile, chat), fitted=True, aspect=1.5)
        with patch.object(self.wall.layout_control, 'free_presentation', return_value=compact):
            self.assertTrue(wheel(1, -120, Qt.AltModifier))
        current = self.wall.free_page
        self.assertEqual(current.panes, (tile, chat))
        first, second = current.collapsed.apply(current.panes)
        self.assertEqual(first, tile)
        self.assertGreater(second.box[3], chat.box[3])

    def test_ownership_and_legacy_aliases_have_one_session(self):
        from ddm import wall_widgets, widgets
        owner = self.wall._border_interaction
        self.assertIsInstance(owner, WallBorderInteraction)
        self.assertIs(owner.parent(), self.wall)
        self.assertIs(owner.timer.parent(), owner)
        self.assertIs(owner.preview.parentWidget(), self.wall)
        self.assertIs(owner.preview, self.wall._border_preview)
        self.assertIs(owner.timer, self.wall._border_drag_timer)
        for name, value in (('WallPaneBorder', WallPaneBorder), ('WallResizePreview', WallResizePreview)):
            self.assertIs(getattr(wall_widgets, name), value)
            self.assertIs(getattr(widgets, name), value)
        self.begin()
        self.assertIs(self.wall._border_drag, owner.drag)
        self.wall._cancel_border_drag()
        self.assertIsNone(owner.drag)
        self.assertIsNone(self.wall._border_drag)

    def test_preview_defers_geometry_and_release_commits_once(self):
        wall = self.wall
        tiles = list(wall.tiles)
        before = [tile.geometry() for tile in tiles]
        changed = []
        wall.cornerRatiosChanged.connect(lambda: changed.append(True))
        border, origin = self.begin()
        wall._move_border_drag(origin + QPoint(80, 0))
        self.assertTrue(wall._border_drag_timer.isActive())
        wall._flush_border_drag()
        self.assertTrue(wall._border_preview.isVisible())
        self.assertEqual([tile.geometry() for tile in tiles], before)
        wall._finish_border_drag(border, origin + QPoint(80, 0))
        self.assertEqual(changed, [True])
        self.assertEqual(wall.tiles, tiles)
        self.assertNotEqual(wall.tiles[0].geometry(), before[0])
        self.assertIsNone(wall._border_drag)
        self.assertFalse(wall._border_drag_timer.isActive())
        self.assertFalse(wall._border_preview.isVisible())
        QTest.qWait(50)
        self.assertEqual(changed, [True])

    def test_cancel_discards_pending_preview_and_leaves_ratios(self):
        wall = self.wall
        before = wall.corner_ratios()
        border, origin = self.begin()
        wall._move_border_drag(origin + QPoint(60, 0))
        wall._flush_border_drag()
        wall._cancel_border_drag()
        QTest.qWait(50)
        self.assertEqual(wall.corner_ratios(), before)
        self.assertIsNone(wall._border_pending)
        self.assertIsNone(wall._border_drag)
        self.assertFalse(wall._border_drag_timer.isActive())
        self.assertFalse(wall._border_preview.isVisible())
        self.assertTrue(all(not item.highlights for item in wall._pane_borders.values()))

    def test_layout_change_and_hide_cancel_the_session(self):
        wall = self.wall
        _, origin = self.begin()
        wall._move_border_drag(origin + QPoint(80, 0))
        wall.set_layout('2x2')
        QTest.qWait(50)
        self.assertIsNone(wall._border_drag)
        self.assertFalse(wall._border_drag_timer.isActive())
        wall.set_layout('corner')
        _, origin = self.begin()
        wall._move_border_drag(origin + QPoint(80, 0))
        wall.hide()
        QTest.qWait(50)
        self.assertIsNone(wall._border_drag)
        self.assertFalse(wall._border_preview.isVisible())
        self.assertFalse(wall._border_drag_timer.isActive())

    def test_deleting_wall_releases_session_timer_and_preview(self):
        wall = self.wall
        owner = wall._border_interaction
        timer, preview = owner.timer, owner.preview
        _, origin = self.begin()
        wall._move_border_drag(origin + QPoint(80, 0))
        wall.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()
        for child in (wall, owner, timer, preview):
            self.assertFalse(isValid(child))

    def test_deleting_wall_container_releases_native_panel_observer(self):
        wall = self.wall
        observer = wall.control_bar_occlusion
        if observer is None:
            self.skipTest('requires the Windows native Qt backend')
        container = QWidget()
        container.setAttribute(Qt.WA_ShowWithoutActivating)
        container.setGeometry(-20000, -20000, 1200, 800)
        try:
            wall.setParent(container)
            wall.resize(container.size())
            container.show()
            wall.show()
            self.assertTrue(observer.timer.isActive())
        finally:
            container.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            self.app.processEvents()
        self.assertFalse(isValid(wall))
        self.assertFalse(isValid(observer))


if __name__ == '__main__':
    unittest.main()
