"""Exercise free layout editing, serialization and the preset page entry."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, QMimeData, QObject, QPoint, QPointF, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QContextMenuEvent, QDragEnterEvent, QDragMoveEvent, QDropEvent, QEnterEvent, QImage, QKeyEvent, QMouseEvent, QWheelEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox, QWidget

from ddm import layouts, theme
from ddm.free_layout import CollapsedLayout, Pane, decode, demo, encode, insert_style, moved, problem, read_drawing, remove
from ddm.free_layout_adapt import adapt_collapsed
from ddm.free_layout_editor import FreeLayoutEditor, capture_wall
from ddm.free_layout_draft import DRAFT_CARD, DrawingDraft
from ddm.free_layout_wall import FreeLayouts, FreePage
from ddm.motion import AnimatedDialog
from ddm.settings_window import SettingsTitleBar
from ddm.sidebar_drag import ROOM_MIME
from ddm.ui import ActionButton

APP = QApplication.instance() or QApplication([])
theme.apply('dark')


class DrawingTests(unittest.TestCase):
    def test_delete_key_uses_canvas_selection_and_undo(self):
        w, c = self.w, self.c
        panes = [Pane('画面', 1, (0, 0, 200, 200)), Pane('画面', 2, (250, 0, 450, 200)),
                 Pane('弹幕', 1, (500, 0, 700, 200), 1)]
        w.commit_edit(panes, 0, indices={0, 1})
        w.name.setText('AB')
        w.name.setCursorPosition(0)
        QTest.keyClick(w.name, Qt.Key_Delete)
        self.assertEqual(w.name.text(), 'B')
        self.assertEqual(w.panes, panes)
        w.preview.click()
        QTest.keyClick(c, Qt.Key_Delete)
        self.assertEqual(w.panes, panes)
        w.preview.click()
        w.sync(0, {0, 1})
        QTest.keyClick(c, Qt.Key_Delete)
        self.assertEqual(w.panes, [replace(panes[2], source=0)])
        w.undo_button.click()
        self.assertEqual(w.panes, panes)
        self.assertEqual(c.indices, {0, 1})

    def test_backspace_deletes_selection_but_keeps_text_editing(self):
        w, c = self.w, self.c
        pane = Pane('画面', 1, (0, 0, 200, 200))
        w.commit_edit([pane], 0)
        for field in (w.name, w.style_name):
            field.setText('AB')
            field.setCursorPosition(2)
            QTest.keyClick(field, Qt.Key_Backspace)
            self.assertEqual(field.text(), 'A')
            self.assertEqual(w.panes, [pane])
        QTest.keyClick(c, Qt.Key_Backspace)
        self.assertEqual(w.panes, [])
        w.undo()
        self.assertEqual(w.panes, [pane])

    def test_canvas_copy_paste_keeps_text_clipboard_and_undoes_as_one_edit(self):
        w, c = self.w, self.c
        panes = [Pane('画面', 1, (100, 80, 300, 270), group=1),
                 Pane('弹幕', 1, (300, 80, 430, 270), source=1, group=1)]
        w.commit_edit(panes, 0, {1: 'room'})
        QTest.keyClick(c, Qt.Key_V, Qt.ControlModifier)
        self.assertEqual(w.panes, panes)
        QTest.keyClick(c, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(w.panes, panes)

        w.name.setText('标题')
        w.name.selectAll()
        QTest.keyClick(w.name, Qt.Key_C, Qt.ControlModifier)
        w.name.clear()
        QTest.keyClick(w.name, Qt.Key_V, Qt.ControlModifier)
        self.assertEqual(w.name.text(), '标题')
        self.assertEqual(w.panes, panes)

        c.select(set())
        c.setFocus()
        QTest.keyClick(c, Qt.Key_V, Qt.ControlModifier)
        video, chat = w.panes[2:]
        self.assertEqual(c.indices, {2, 3})
        self.assertEqual((video.group, chat.group, chat.source), (2, 2, video.number))
        self.assertEqual(w.placements[w.direction], {1: 'room'})
        w.undo_button.click()
        self.assertEqual(w.panes, panes)
        self.assertFalse(c.indices)

        w.views.setValue('竖屏')
        QTest.keyClick(c, Qt.Key_V, Qt.ControlModifier)
        self.assertEqual(w.panes[1].source, w.panes[0].number)

    def test_ratio_applies_to_selected_panes_and_preserves_unselected_geometry(self):
        w, c = self.w, self.c
        panes = [Pane('画面', 1, (100, 100, 440, 410)),
                 Pane('弹幕', 1, (440, 100, 740, 410), source=1),
                 Pane('画面', 2, (100, 410, 440, 760))]
        w.commit_edit(panes, -1, {1: 'room'})
        QTest.mouseClick(c, Qt.LeftButton, pos=self.point(.25, .25))
        QTest.mouseClick(c, Qt.LeftButton, Qt.ControlModifier, pos=self.point(.60, .25))
        w.aspect_lock.setChecked(True)
        w.ratio.buttons['9:16'].click()
        self.assertEqual(c.indices, {0, 1})
        self.assertEqual(w.panes[2], panes[2])
        self.assertEqual(w.placements[w.direction], {1: 'room'})
        for before, after in zip(panes[:2], w.panes[:2]):
            self.assert_aspect(after, 9/16)
            self.assertEqual(before, replace(after, box=before.box))
            self.assertEqual(before.box[:2], after.box[:2])
            self.assertLessEqual(after.box[2], before.box[2])
            self.assertLessEqual(after.box[3], before.box[3])
        self.assertFalse(problem(w.panes))
        resized = w.panes
        w.ratio.buttons['自由'].click()
        self.assertEqual(w.panes, resized)
        self.assertIsNone(c.creation_ratio)
        w.undo_button.click()
        self.assertEqual(w.panes, panes)

        w.commit_edit([Pane('画面', 1, (0, 0, 24, 24))], 0)
        w.ratio.buttons['1:1'].click()
        self.assertEqual(w.panes[0].box, (0, 0, 24, 24))
        self.assertIn('格子太小', w.hint.text())

    def test_rebinding_cancel_inside_standalone_editor_does_not_reject_dialog(self):
        w, c = self.w, self.c
        w.set_shortcuts({'drawing_cancel': 'Ctrl+E'})
        w.arm('画面')
        c.setFocus()
        self.assertTrue(c.hasFocus())
        QTest.keyClick(c, Qt.Key_Escape)
        self.assertIsNotNone(c.tool)
        self.assertTrue(w.isVisible())
        QTest.keyClick(c, Qt.Key_E, Qt.ControlModifier)
        self.assertIsNone(c.tool)

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.w = FreeLayoutEditor(directory=Path(directory.name))
        self.addCleanup(self.w.deleteLater)
        self.w.show()
        APP.processEvents()
        self.w.load_choice(1)
        self.c = self.w.canvas

    def point(self, x, y):
        f = self.c.frame()
        return QPoint(round(f.left() + x*f.width()), round(f.top() + y*f.height()))

    def test_room_drop_refuses_tiny_gaps_and_extra_videos(self):
        canvas = self.c
        messages = QSignalSpy(canvas.message)
        canvas.panes = [Pane('画面', 1, (0, 0, 490, 1000)), Pane('弹幕', 1, (510, 0, 550, 1000), 1)]
        self.assertIsNone(canvas.room_target(self.point(.5, .5)))
        self.assertIn('放不下', messages.at(0)[0])
        canvas.panes = [Pane('画面', i + 1, (i * 50, 0, i * 50 + 50, 200)) for i in range(16)]
        self.assertIsNone(canvas.room_target(self.point(.5, .5)))
        self.assertIn('16', messages.at(1)[0])
        self.assertEqual(canvas.room_target(self.point(.02, .1)), (canvas.panes, 0))

    def assert_aspect(self, pane, ratio):
        rect = self.c.tile_rect(pane.box)
        tolerance = (self.c.frame().width() + ratio*self.c.frame().height()) / 1000
        self.assertAlmostEqual(rect.width(), rect.height()*ratio, delta=tolerance)

    def test_aspect_lock_keeps_resize_ratio_and_preserves_drawing_choices(self):
        w, c = self.w, self.c
        w.snap.setChecked(False)
        self.assertFalse(w.aspect_lock.isChecked())
        w.add_video.click()
        QTest.mousePress(c, Qt.LeftButton, pos=self.point(.10, .12))
        QTest.mouseRelease(c, Qt.LeftButton, pos=self.point(.32, .24))
        original = c.tile_rect(w.panes[0].box)
        ratio = original.width() / original.height()
        self.assertNotAlmostEqual(ratio, 1, delta=.15)

        w.aspect_lock.click()
        corner = original.bottomRight().toPoint() - QPoint(2, 2)
        QTest.mousePress(c, Qt.LeftButton, pos=corner)
        QTest.mouseRelease(c, Qt.LeftButton, pos=corner + QPoint(40, 10))
        self.assertGreater(c.tile_rect(w.panes[0].box).width(), original.width())
        self.assert_aspect(w.panes[0], ratio)

        w.add_video.click()
        start, end = self.point(.55, .38), self.point(.82, .47)
        QTest.mousePress(c, Qt.LeftButton, pos=start)
        QTest.mouseRelease(c, Qt.LeftButton, pos=end)
        self.assertEqual(w.panes[1].box, (*c.units(start), *c.units(end)))
        w.ratio.buttons['9:16'].click()
        QTest.mousePress(c, Qt.LeftButton, pos=self.point(.10, .52))
        QTest.mouseRelease(c, Qt.LeftButton, pos=self.point(.24, .82))
        self.assert_aspect(w.panes[2], 9/16)

    def test_locked_right_handle_grows_up_around_a_touching_pane(self):
        w, c = self.w, self.c
        panes = [Pane('画面', 1, (100, 200, 500, 400)), Pane('画面', 2, (100, 400, 330, 530))]
        w.commit_edit(panes, 0)
        w.aspect_lock.click()
        start = self.point(.50, .30) - QPoint(1, 0)
        end = self.point(.70, .30) - QPoint(1, 0)
        QTest.mousePress(c, Qt.LeftButton, pos=start)
        QTest.mouseMove(c, end)
        preview = c.candidate
        QTest.mouseRelease(c, Qt.LeftButton, pos=end)
        self.assertEqual(w.panes, preview)
        self.assertEqual(w.panes[1], panes[1])
        x, y, r, b = w.panes[0].box
        self.assertEqual((x, b), (100, 400))
        self.assertLess(y, 200)
        self.assertGreater(r, 500)
        self.assertAlmostEqual(r-x, 2*(b-y), delta=1)
        w.undo()
        self.assertEqual(w.panes, panes)
        QTest.mousePress(c, Qt.LeftButton, pos=start)
        QTest.mouseRelease(c, Qt.LeftButton, pos=self.point(.32, .30))
        self.assertLess(w.panes[0].box[2], panes[0].box[2])
        self.assertEqual(w.panes[1], panes[1])

    def test_discard_prompt_describes_both_actions_and_defaults_to_editing(self):
        w = self.w
        w.name.setText('有改动')
        observations = []

        def respond(key):
            dialog = APP.activeModalWidget()
            buttons = dialog.findChildren(ActionButton)
            observations.append((
                dialog.windowTitle(),
                [(button.text(), button.objectName(), button.isDefault()) for button in buttons],
            ))
            if key == Qt.Key_Return or key == Qt.Key_Escape:
                QTest.keyClick(dialog, key)
            elif key == 'close' and (titlebar := dialog.findChild(SettingsTitleBar)):
                QTest.mouseClick(titlebar.close_button, Qt.LeftButton)
            elif button := dialog.findChild(ActionButton, 'IconButton'):
                QTest.mouseClick(button, Qt.LeftButton)
            else:
                dialog.reject()

        for key, discarded in ((Qt.Key_Return, False), (Qt.Key_Escape, False), ('close', False), (None, True)):
            QTimer.singleShot(0, lambda key=key: respond(key))
            self.assertEqual(w.may_discard(), discarded)
        self.assertEqual(observations, [
            ('未保存的布局', [('放弃修改', 'IconButton', False), ('继续编辑', 'PrimaryButton', True)])
        ] * 4)

    def test_video_brush_selects_moves_and_resizes_existing_pane(self):
        w, c = self.w, self.c
        w.add_video.click()
        QTest.mousePress(c, Qt.LeftButton, pos=self.point(.12, .12))
        QTest.mouseRelease(c, Qt.LeftButton, pos=self.point(.42, .42))
        self.assertTrue(w.add_video.isChecked())
        def hover(pos):
            QApplication.sendEvent(c, QMouseEvent(QEvent.MouseMove, QPointF(pos), QPointF(c.mapToGlobal(pos)),
                                                  Qt.NoButton, Qt.NoButton, Qt.NoModifier))

        hover(self.point(.78, .71))
        self.assertEqual(c.cursor().shape(), Qt.CrossCursor)
        center = self.point(.25, .26)
        hover(center)
        self.assertEqual(c.cursor().shape(), Qt.SizeAllCursor)
        self.assertTrue(w.add_video.isChecked())
        QTest.mouseClick(c, Qt.LeftButton, pos=center)
        self.assertFalse(w.add_video.isChecked())
        self.assertEqual(c.indices, {0})
        w.add_video.click()
        box = c.tile_rect(w.panes[0].box)
        edge = QPoint(round(box.right()-2), round(box.center().y()))
        hover(edge)
        self.assertEqual(c.cursor().shape(), Qt.SizeHorCursor)
        QTest.mousePress(c, Qt.LeftButton, pos=edge)
        QTest.mouseRelease(c, Qt.LeftButton, pos=edge+QPoint(30, 0))
        self.assertFalse(w.add_video.isChecked())
        self.assertEqual(len(w.panes), 1)
        self.assertGreater(c.tile_rect(w.panes[0].box).width(), box.width()+25)

    def test_drawing_switches_show_the_canvas_state_on_mouse_release(self):
        with patch('ddm.motion.enabled', return_value=True):
            for switch, option in ((self.w.aspect_lock, 'aspect_locked'),
                                   (self.w.grid_switch, 'show_grid')):
                initial = switch.isChecked()
                for expected in (not initial, initial):
                    QTest.mouseClick(switch, Qt.LeftButton)
                    self.assertEqual(getattr(self.c, option), expected)
                    self.assertEqual(switch._position, float(expected), option)

    def test_grid_switch_repaints_only_the_guides(self):
        switch = self.w.grid_switch
        self.assertTrue(switch.isChecked())
        for direction in ('横屏', '竖屏'):
            self.w.views.setValue(direction)
            # Sample an interior grid line, clear of labels, handles and the board outline.
            sample = self.c.tile_rect((242, 150, 258, 190)).toAlignedRect()
            shown = self.c.grab(sample).toImage()
            QTest.mouseClick(switch, Qt.LeftButton)
            hidden = self.c.grab(sample).toImage()
            self.assertNotEqual(hidden, shown)
            self.assertTrue(self.c.snap)
            self.w.snap.click()
            QTest.mouseClick(switch, Qt.LeftButton)
            self.assertEqual(self.c.grab(sample).toImage(), shown)
            self.assertFalse(self.c.snap)
            self.w.preview.click()
            self.assertEqual(self.c.grab(sample).toImage(), hidden)
            self.w.preview.click()
            self.assertEqual(self.c.grab(sample).toImage(), shown)
            self.w.snap.click()
        self.assertFalse(self.w.history)

    def test_geometry_inputs_commit_validate_follow_drag_and_undo(self):
        w, c = self.w, self.c
        video = Pane('画面', 1, (0, 0, 200, 200))
        peer = Pane('画面', 2, (500, 0, 750, 450))
        w.commit_edit([video, peer], 0, {1: 'temporary'})
        left, top, width, height = w.geometry_fields.fields
        self.assertEqual([field.text() for field in (left, top, width, height)], ['0%', '0%', '20%', '20%'])
        for field, value in zip((left, top, width, height), ('10%', '5', '26.5', '18.2%')):
            field.setText(value)
        QTest.keyClick(height, Qt.Key_Return)
        self.assertEqual(w.panes[0].box, (100, 50, 365, 232))
        self.assertEqual(w.placements[w.direction], {1: 'temporary'})
        edited = w.panes[0]
        history = len(w.history)
        for value, message in (('45%', '已有格子'), ('95%', '超出了画布'), ('0.25%', '一位小数')):
            left.setText(value)
            QTest.keyClick(left, Qt.Key_Return)
            self.assertIn(message, w.geometry_hint.text())
            self.assertEqual(w.panes[0], edited)
            self.assertEqual(len(w.history), history)
        w.undo()
        self.assertEqual(w.panes[0], video)
        self.assertEqual(width.text(), '20%')
        start = self.point(.1, .1)
        end = self.point(.2, .18)
        QTest.mousePress(c, Qt.LeftButton, pos=start)
        self.move_pointer(end)
        self.assertEqual(w.geometry_fields.box(), c.candidate[0].box)
        self.assertNotEqual(left.text(), '0%')
        self.assertEqual(w.panes[0], video)
        QTest.mouseRelease(c, Qt.LeftButton, pos=end)
        self.assertEqual(w.geometry_fields.box(), w.panes[0].box)
        c.select({0, 1}, 0)
        self.assertTrue(w.geometry_fields.isHidden())

    def test_grid_spec_and_snap_are_independent_of_visibility_and_edge_snap(self):
        w, c = self.w, self.c
        self.assertEqual(c.grid_spec, (12, 8))
        self.assertFalse(w.grid_snap.isChecked())
        sample = c.tile_rect((326, 155, 341, 195)).toAlignedRect()
        default_grid = c.grab(sample).toImage()
        w.grid_options.presets.setCurrentIndex(3)
        self.assertEqual(c.grid_spec, (4, 4))
        self.assertFalse(w.grid_options.custom.isVisible())
        self.assertNotEqual(c.grab(sample).toImage(), default_grid)
        w.views.setValue('竖屏')
        self.assertEqual(c.grid_spec, (12, 8))
        w.grid_options.presets.setCurrentIndex(4)
        w.grid_options.columns.setValue(5)
        w.grid_options.rows.setValue(7)
        self.assertTrue(w.grid_options.custom.isVisible())
        self.assertEqual(c.grid_spec, (5, 7))
        w.views.setValue('横屏')
        self.assertEqual(c.grid_spec, (4, 4))
        w.views.setValue('竖屏')
        self.assertEqual(c.grid_spec, (5, 7))
        self.assertTrue(w.grid_options.custom.isVisible())

        w.views.setValue('横屏')
        w.grid_switch.setChecked(False)
        w.snap.setChecked(False)
        w.grid_snap.setChecked(True)
        video = Pane('画面', 1, (100, 100, 200, 200))
        w.commit_edit([video], 0)
        start, end = self.point(.15, .15), self.point(.197, .15)
        QTest.mousePress(c, Qt.LeftButton, pos=start)
        self.move_pointer(end)
        self.assertEqual(c.candidate[0].box[2], 250)
        self.assertEqual(c.guides.matches[0][1], 250)
        QTest.mouseRelease(c, Qt.LeftButton, pos=end)
        self.assertEqual(w.panes[0].box[2], 250)
        self.assertFalse(any(c.guides.matches))
        w.undo()
        w.grid_snap.setChecked(False)
        QTest.mousePress(c, Qt.LeftButton, pos=start)
        self.move_pointer(end)
        self.assertNotEqual(c.candidate[0].box[2], 250)
        self.assertFalse(any(c.guides.matches))
        QTest.mouseRelease(c, Qt.LeftButton, pos=end)

        peer = Pane('画面', 2, (239, 400, 360, 600))
        w.commit_edit([video, peer], 0)
        w.snap.setChecked(True)
        w.grid_snap.setChecked(True)
        for pointer, mark in ((.191, 239), (.198, 250)):
            end = self.point(pointer, .15)
            QTest.mousePress(c, Qt.LeftButton, pos=start)
            self.move_pointer(end)
            self.assertEqual(c.candidate[0].box[2], mark)
            self.assertEqual(c.guides.matches[0][1], mark)
            QTest.mouseRelease(c, Qt.LeftButton, pos=end)
            w.undo()

        w.commit_edit([], -1)
        w.snap.setChecked(False)
        w.grid_options.presets.setCurrentIndex(2)
        w.add_video.click()
        start, end = self.point(.332, .332), self.point(.668, .668)
        QTest.mousePress(c, Qt.LeftButton, pos=start)
        QTest.mouseRelease(c, Qt.LeftButton, pos=end)
        self.assertEqual(w.panes[0].box, (333, 333, 667, 667))

    def test_custom_grid_units_stay_outside_and_wheel_scrolls_without_editing(self):
        w = self.w
        options = w.grid_options
        options.presets.setCurrentIndex(4)
        scroll = w.tools_scroll
        APP.processEvents()
        units = options.custom.layout()
        for spin, unit, number, index in ((options.columns, '列', 12, 1), (options.rows, '行', 8, 3)):
            label = units.itemAt(index).widget()
            self.assertEqual(label.text(), unit)
            self.assertIs(label.buddy(), spin)
            self.assertGreater(label.geometry().left(), spin.geometry().right())
            self.assertEqual(spin.lineEdit().text(), str(number))

        bar = scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        for control in (options.presets, options.columns.lineEdit(), options.rows.lineEdit()):
            control.setFocus()
            bar.setValue(0)
            center = control.rect().center()
            wheel = QWheelEvent(QPointF(center), QPointF(control.mapToGlobal(center)), QPoint(), QPoint(0, -120),
                                Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
            QApplication.sendEvent(control, wheel)
            self.assertGreater(bar.value(), 0, control.accessibleName())
            self.assertIsNone(options.presets.currentData())
            self.assertEqual(self.c.grid_spec, (12, 8))

        field = options.columns.lineEdit()
        field.selectAll()
        QTest.keyClicks(field, '6')
        QTest.keyClick(field, Qt.Key_Return)
        self.assertEqual(self.c.grid_spec, (6, 8))

    def move_pointer(self, pos, modifiers=Qt.NoModifier):
        QApplication.sendEvent(self.c, QMouseEvent(QEvent.MouseMove, QPointF(pos), QPointF(self.c.mapToGlobal(pos)),
                                                  Qt.NoButton, Qt.LeftButton, modifiers))

    def test_alt_locks_initial_axis_for_single_and_group_on_both_boards(self):
        w, c = self.w, self.c
        for direction, first, turn, axis in [('横屏', (13, 2), (24, 65), 0), ('竖屏', (2, 13), (65, 24), 1)]:
            w.views.setValue(direction)
            panes = [Pane('画面', 1, (90, 140, 220, 300)), Pane('弹幕', 1, (490, 140, 630, 300), 1)]
            w.commit_edit(panes, 0)
            for indices in ({0}, {0, 1}):
                c.select(indices, 0)
                start = self.point(.16, .22)
                QTest.mousePress(c, Qt.LeftButton, Qt.AltModifier, pos=start)
                self.move_pointer(start+QPoint(*first), Qt.AltModifier)
                self.assertEqual(c.drag_axis, axis)
                end = start+QPoint(*turn)
                self.move_pointer(end, Qt.AltModifier)
                QTest.keyRelease(c, Qt.Key_Alt)
                self.assertNotEqual(c.candidate[0].box[1-axis], panes[0].box[1-axis])
                self.move_pointer(start+QPoint(*first), Qt.AltModifier)
                QTest.mouseRelease(c, Qt.LeftButton, Qt.AltModifier, pos=end)
                for i in indices:
                    self.assertEqual(w.panes[i].box[1-axis::2], panes[i].box[1-axis::2])
                    self.assertNotEqual(w.panes[i].box[axis], panes[i].box[axis],
                                        (direction, indices, w.hint.text(), w.panes))
                self.assertIsNone(c.drag_axis)
                w.undo_button.click()

    def test_snap_contact_release_and_motion_preference(self):
        c, w = self.c, self.w
        w.commit_edit([Pane('画面', 1, (100, 180, 300, 370))], 0)
        start = self.point(.2, .27)
        contact = start + QPoint(round(c.frame().width()*.2)-3, 0)
        for animate in (True, False):
            with patch('ddm.motion.enabled', return_value=animate):
                QTest.mousePress(c, Qt.LeftButton, pos=start)
                self.move_pointer(contact)
                self.assertEqual(c.candidate[0].box[2], 500)
                self.assertEqual(c.guides.matches[0], (1, 500))
                self.assertEqual(c.guides.timer.isActive(), animate)
                if animate:
                    QTest.qSleep(18)
                    c.guides.step()
                    self.assertGreater(c.guides.spread[0], 0.)
                mark = self.point(.5, .75)
                sample = QRect(mark-QPoint(1, 1), QSize(3, 3))
                displayed = c.grab(sample).toImage()
                self.move_pointer(contact+QPoint(10, 0))
                self.assertEqual(c.candidate[0].box[2], 500)
                self.move_pointer(contact+QPoint(16, 0))
                self.assertIsNone(c.guides.matches[0])
                self.assertNotEqual(c.grab(sample).toImage(), displayed)
                self.move_pointer(contact)
                w.snap.click()
                self.move_pointer(contact)
                self.assertNotEqual(c.candidate[0].box[2], 500)
                self.assertFalse(any(c.guides.matches))
                w.snap.click()
                self.move_pointer(contact)
                QTest.mouseRelease(c, Qt.LeftButton, pos=contact)
                self.assertFalse(any(c.guides.matches))
                self.assertFalse(c.guides.timer.isActive())
                w.undo_button.click()

    def test_selection_copy_is_immediate_and_validated_before_writing(self):
        w, c = self.w, self.c
        panes = [Pane('画面', 4, (100, 50, 260, 200), group=2),
                 Pane('弹幕', 8, (260, 50, 360, 200), source=4, group=2),
                 Pane('画面', 5, (0, 205, 360, 450)),
                 Pane('弹幕', 9, (360, 50, 470, 200), source=5)]
        w.commit_edit(panes, 0, {4: 'temporary'}, indices={0, 1, 3})
        w.save_button.click()
        valid_bytes = w.path.read_bytes()
        QTest.mouseClick(w.duplicate, Qt.LeftButton)
        copied = w.panes[4:]
        self.assertEqual(c.indices, {4, 5, 6})
        self.assertEqual([p.group for p in copied], [3, 3, 0])
        self.assertEqual([p.source for p in copied[1:]], [copied[0].number, 5])
        self.assertEqual(w.placements[w.direction], {4: 'temporary'})
        gap = c.tile_rect(copied[0].box).top() - c.tile_rect(panes[0].box).bottom()
        self.assertAlmostEqual(gap, 12, delta=1)
        self.assertEqual(copied[0].box[::2], panes[0].box[::2])
        self.assertTrue(problem(w.panes))
        w.save_button.click()
        self.assertIn('无法保存', w.hint.text())
        self.assertEqual(w.path.read_bytes(), valid_bytes)
        QTest.mouseClick(w.undo_button, Qt.LeftButton)
        self.assertEqual(w.panes, panes)
        self.assertEqual(c.indices, {0, 1, 3})
        w.duplicate.click()
        start = c.tile_rect(w.panes[4].box).center().toPoint()
        end = start + QPoint(round(.49*c.frame().width()), 0)
        QTest.mousePress(c, Qt.LeftButton, pos=start)
        QTest.mouseRelease(c, Qt.LeftButton, pos=end)
        self.assertFalse(problem(w.panes))
        w.save_button.click()
        self.assertEqual(decode(w.path.read_text(encoding='utf-8'))[1][w.direction], w.panes)

    def test_bottom_copy_stays_reachable_and_both_pages_are_checked_on_save(self):
        w, c = self.w, self.c
        w.views.setValue('竖屏')
        w.commit_edit([Pane('画面', 1, (200, 800, 700, 1000))], 0)
        w.duplicate.click()
        self.assertEqual(c.indices, {1})
        self.assertEqual(c.hit(c.tile_rect(w.panes[1].box).center())[0], 1)
        w.views.setValue('横屏')
        w.commit_edit([Pane('画面', 1, (0, 0, 500, 500))], 0)
        w.save_button.click()
        self.assertIsNone(w.path)
        self.assertIn('竖屏布局无法保存', w.hint.text())

    def test_preset_click_and_drag_on_both_boards(self):
        for direction in ('横屏', '竖屏'):
            self.w.views.setValue(direction)
            for label, ratio in [('16:9', 16/9), ('9:16', 9/16), ('4:3', 4/3), ('1:1', 1)]:
                with self.subTest(direction=direction, label=label):
                    QTest.mouseClick(self.w.ratio.buttons[label], Qt.LeftButton)
                    QTest.mouseClick(self.w.add_video, Qt.LeftButton)
                    QTest.mouseClick(self.c, Qt.LeftButton, pos=self.point(.98, .98))
                    self.assert_aspect(self.w.panes[0], ratio)
                    self.w.undo()
                    QTest.mouseClick(self.w.add_chat, Qt.LeftButton)
                    QTest.mousePress(self.c, Qt.LeftButton, pos=self.point(.62, .6))
                    QTest.mouseMove(self.c, self.point(.09, .1))
                    self.assert_aspect(self.c.candidate[0], ratio)
                    QTest.mouseRelease(self.c, Qt.LeftButton, pos=self.point(.09, .1))
                    self.assert_aspect(self.w.panes[0], ratio)
                    self.w.undo()

    def test_continuous_drawing_selection_groups_and_style_roundtrip(self):
        w, c = self.w, self.c
        self.assertTrue(w.style_hint.isVisible())
        self.assertIn('Ctrl', w.style_hint.text())
        self.assertTrue(w.styles.isHidden())

        def click(x, y, modifiers=Qt.NoModifier):
            QTest.mouseClick(c, Qt.LeftButton, modifiers, pos=self.point(x, y))

        def drag(start, end):
            QTest.mousePress(c, Qt.LeftButton, pos=self.point(*start))
            QTest.mouseMove(c, self.point(*end))
            QTest.mouseRelease(c, Qt.LeftButton, pos=self.point(*end))

        w.add_video.click()
        drag((.05, .10), (.24, .24))
        drag((.70, .10), (.91, .24))
        self.assertTrue(w.add_video.isChecked())
        w.add_chat.click()
        drag((.05, .28), (.24, .38))
        self.assertTrue(w.add_chat.isChecked())
        QTest.keyClick(c, Qt.Key_Escape)
        self.assertFalse(w.add_chat.isChecked())
        w.source.setCurrentIndex(w.source.findData(1))
        w.source.activated.emit(w.source.currentIndex())
        click(.12, .16)
        click(.12, .33, Qt.ControlModifier)
        self.assertEqual(c.indices, {0, 2})
        click(.12, .33, Qt.ControlModifier)
        self.assertEqual(c.indices, {0})
        drag((.02, .06), (.27, .41))
        self.assertEqual(c.indices, {0, 2})
        original = w.panes
        drag((.12, .16), (.28, .27))
        dx = w.panes[0].box[0] - original[0].box[0]
        dy = w.panes[0].box[1] - original[0].box[1]
        self.assertGreater(min(dx, dy), 70)
        self.assertEqual(w.panes[2].box, tuple(v+d for v,d in zip(original[2].box, (dx,dy)*2)))
        self.assertEqual(w.panes[1], original[1])
        w.undo_button.click()
        self.assertEqual(w.panes, original)
        drag((.12, .16), (.79, .16))
        self.assertEqual(w.panes, original)
        w.group_button.click()
        self.assertEqual([p.group for p in w.panes], [1, 0, 1])
        click(.55, .9)
        click(.11, .32)
        self.assertEqual(c.indices, {0, 2})
        drag((.11, .32), (.02, .01))
        self.assertEqual(w.panes[0].box[:2], (0, 0))
        w.undo_button.click()
        w.name.setText('带组合的布局')
        w.save_button.click()
        w.load_choice(w.library.findData(str(w.path)))
        click(.12, .33)
        self.assertEqual(c.indices, {0, 2})
        self.assertTrue(w.style_name.isVisible() and w.save_style.isVisible())
        self.assertIn('存为样式', w.style_hint.text())
        w.style_name.setText('主播与弹幕')
        w.save_style.click()
        self.assertEqual(w.styles.itemText(1), '主播与弹幕')
        w.ungroup.click()
        self.assertFalse(any(p.group for p in w.panes))
        w.undo_button.click()
        self.assertEqual(c.indices, {0, 2})

        other = FreeLayoutEditor(directory=w.directory)
        self.addCleanup(other.deleteLater)
        other.show()
        APP.processEvents()
        other.load_choice(1)
        self.assertTrue(other.styles.isVisible() and other.styles.isEnabled())

        def place(x, y):
            pos = other.canvas.tile_rect((x, y, x, y)).topLeft().toPoint()
            QTest.mouseClick(other.canvas, Qt.LeftButton, pos=pos)

        for x in (40, 500):
            other.styles.activated.emit(1)
            place(x, 100)
        self.assertEqual([p.group for p in other.panes], [1, 1, 2, 2])
        self.assertEqual([p.source for p in other.panes if p.kind == '弹幕'], [1, 2])
        self.assertEqual(other.canvas.indices, {2, 3})
        other.styles.activated.emit(1)
        place(500, 100)
        self.assertEqual(len(other.panes), 4)
        QTest.keyClick(other.canvas, Qt.Key_Escape)
        other.undo_button.click()
        self.assertEqual(len(other.panes), 2)
        source_box = c.tile_rect(w.panes[0].box)
        other.views.setValue('竖屏')
        other.styles.activated.emit(1)
        place(100, 200)
        stamped_box = other.canvas.tile_rect(other.panes[0].box)
        ratio = source_box.width() / source_box.height()
        tolerance = (other.canvas.frame().width() + ratio*other.canvas.frame().height())/1000
        self.assertAlmostEqual(stamped_box.width(), stamped_box.height()*ratio, delta=tolerance)

    def test_shift_during_drag_and_side_resize(self):
        QTest.mouseClick(self.w.add_video, Qt.LeftButton)
        start, end = self.point(.2, .2), self.point(.5, .55)
        QTest.mousePress(self.c, Qt.LeftButton, pos=start)
        QTest.mouseMove(self.c, end)
        free = self.c.candidate[0]
        QTest.keyPress(self.c, Qt.Key_Shift)
        self.assert_aspect(self.c.candidate[0], 1)
        QTest.keyRelease(self.c, Qt.Key_Shift)
        self.assertEqual(self.c.candidate[0], free)
        QTest.mouseRelease(self.c, Qt.LeftButton, pos=end)
        self.w.add_video.click()  # Return to selection before using the resize handles.
        initial = self.w.panes[0]
        rect = self.c.tile_rect(initial.box)
        ratio = rect.width() / rect.height()
        for handle in (rect.bottomRight().toPoint() - QPoint(2, 2),
                       QPoint(round(rect.right()) - 2, round(rect.center().y()))):
            QTest.mousePress(self.c, Qt.LeftButton, Qt.ShiftModifier, pos=handle)
            QTest.mouseMove(self.c, handle + QPoint(42, 2))
            QTest.mouseRelease(self.c, Qt.LeftButton, Qt.ShiftModifier, pos=handle + QPoint(42, 2))
            self.assert_aspect(self.w.panes[0], ratio)
            self.assertGreater(self.w.panes[0].box[2], initial.box[2])
            self.w.undo()
            self.assertEqual(self.w.panes[0], initial)

    def test_drag_into_board_from_canvas_and_dialog_margins(self):
        self.w.add_video.click()
        outside = self.point(0, .28) - QPoint(10, 0)
        QTest.mouseClick(self.c, Qt.LeftButton, pos=outside)
        self.assertEqual(self.w.panes, [])
        for surface in (self.c, self.w):
            with self.subTest(origin=type(surface).__name__):
                if not self.w.add_video.isChecked():
                    self.w.add_video.click()
                start = self.point(0, .1) - QPoint(10, 0)
                before = self.point(0, .36) - QPoint(3, 0)
                end = self.point(.34, .63)
                if surface is self.w:
                    start, before, end = [self.c.mapTo(self.w, p) for p in (start, before, end)]
                    start.setX(self.c.x() - 4)
                QTest.mousePress(surface, Qt.LeftButton, pos=start)
                self.assertTrue(self.c.from_margin, (surface, start))
                QTest.mouseMove(surface, before)
                self.assertIsNone(self.c.candidate)
                QTest.mouseMove(surface, end)
                self.assertEqual(self.c.candidate[0].box[0], 0)
                QTest.mouseRelease(surface, Qt.LeftButton, pos=end)
                l, t, r, b = self.w.panes[0].box
                self.assertEqual(l, 0)
                self.assertTrue(350 <= t <= 390, t)
                self.assertAlmostEqual(r, 340, delta=5)
                self.assertAlmostEqual(b, 630, delta=5)
                self.w.undo()


class LayoutTests(unittest.TestCase):
    def test_nearest_free_box_uses_pixel_distance_and_keeps_size(self):
        from ddm.free_layout import nearest_box
        video = Pane('画面', 1, (480, 470, 580, 570), ratio_locked=True)
        other = Pane('画面', 2, (300, 300, 600, 600), locked=True)
        chat = Pane('弹幕', 1, (0, 600, 1000, 1000), source=1)
        self.assertEqual(nearest_box([video, other], 0, (2000, 1000)), (480, 600, 580, 700))
        self.assertEqual(nearest_box([other, video], 1, (1000, 2000)), (600, 470, 700, 570))
        self.assertEqual(nearest_box([video, other, chat], 0, (2000, 1000)), (600, 470, 700, 570))
        overlay = replace(chat, overlay=True)
        self.assertEqual(nearest_box([video, other, overlay], 0, (2000, 1000)), (480, 600, 580, 700))
        self.assertIsNone(nearest_box([video, replace(other, box=(0, 0, 920, 1000))], 0, (900, 500)))

    def test_room_drop_fits_the_local_gap_before_using_a_distant_one(self):
        from ddm.free_layout import room_box
        wall = (1600, 900)
        video = Pane('画面', 1, (0, 0, 300, 1000), locked=True)
        chat = Pane('弹幕', 1, (480, 0, 550, 1000), source=1)
        self.assertEqual(room_box([video], (320, 500), 16/9, wall), (300, 340, 620, 660))
        self.assertEqual(room_box([video, chat], (320, 500), 16/9, wall), (300, 410, 480, 590))
        self.assertEqual(room_box([video, chat], (320, 500), 8/9, wall), (300, 340, 460, 660))
        tiny = replace(chat, box=(323, 0, 550, 1000))
        self.assertIsNone(room_box([video, tiny], (320, 500), 16/9, wall))
        minimum = replace(chat, box=(324, 0, 550, 1000))
        self.assertEqual(room_box([video, minimum], (320, 500), None, wall), (300, 488, 324, 512))
        self.assertEqual(room_box([video, replace(chat, overlay=True)], (320, 500), 16/9, wall),
                         (300, 340, 620, 660))

    def test_position_and_ratio_locks_are_independent(self):
        from ddm.free_layout import translated
        fixed = Pane('画面', 1, (100, 150, 500, 350), locked=True)
        for edge in ('move', 'l', 't', 'lb', 'rt'):
            self.assertEqual(moved([fixed], 0, edge, 80, 30), [fixed])
        self.assertTrue(fixed.can_drag({'right': (0, 'right'), 'bottom': (0, 'bottom')}))
        self.assertFalse(fixed.can_drag({'top': (0, 'top')}))
        self.assertEqual(moved([fixed], 0, 'r', 80, 30)[0].box, (100, 150, 580, 350))
        ratio = replace(fixed, locked=False, ratio_locked=True)
        self.assertEqual(moved([ratio], 0, 'move', 80, 30)[0].box, (180, 180, 580, 380))
        self.assertEqual(moved([ratio], 0, 'r', 80, 30)[0].box, (100, 130, 580, 370))
        both = replace(fixed, ratio_locked=True)
        for edge in ('r', 'b', 'rb'):
            resized = moved([both], 0, edge, 80, 40)[0]
            self.assertEqual(resized.box, (100, 150, 580, 390))
            self.assertTrue(both.allows_box(resized.box))
        self.assertFalse(both.allows_box((100, 150, 580, 350)))
        self.assertFalse(both.allows_box((120, 150, 520, 350)))
        self.assertTrue(both.allows_box((100, 150, 581, 390)))
        self.assertEqual(moved([both], 0, 'r', 2000, 0)[0].box, (100, 150, 1000, 600))
        other = Pane('画面', 2, (600, 150, 800, 350))
        self.assertEqual(translated([both, other], {0, 1}, 80, 40), [both, other])
        self.assertEqual(insert_style([], [both], 0, 0)[0].box, (0, 0, 400, 200))

    def test_locked_neighbor_seam_and_chat_exchange(self):
        pane = Pane('画面', 1, (0, 0, 400, 200))
        for locks in ({'locked': True}, {'ratio_locked': True}):
            neighbor = Pane('弹幕', 1, (400, 0, 600, 200), source=1, **locks)
            self.assertEqual(moved([pane, neighbor], 0, 'r', -100, 0)[1], neighbor)
            page = FreePage.ordered('锁定', [pane, neighbor])
            self.assertIsNone(page.exchanged(1, 0))
            resized = page.resized(0, ['right'], QPoint(100, 0), QRect(0, 0, 1000, 1000),
                                   False, False, clamp=True)
            self.assertEqual(resized, page)
        chat = Pane('弹幕', 1, (400, 0, 600, 100), source=1, ratio_locked=True)
        swapped = FreePage.ordered('换位', [pane, chat]).exchanged(1, 0)
        self.assertEqual(swapped.panes[1], replace(chat, box=pane.box))

    def test_pane_locks_round_trip_and_legacy_default(self):
        old = Pane('画面', 1, (0, 0, 500, 250), locked=True)
        new = replace(old, locked=False, ratio_locked=True)
        pages = {'横屏': [old], '竖屏': [new]}
        raw = encode('锁定', pages)
        self.assertNotIn('ratio_locked', json.loads(raw)['pages']['横屏'][0])
        self.assertEqual(decode(raw), ('锁定', pages))
        page = FreePage.ordered('锁定', [new])
        self.assertEqual(FreePage.from_state(page.state()), page)
        state = page.state()
        state['panes'][0]['ratio_locked'] = 1
        with self.assertRaises(ValueError):
            FreePage.from_state(state)

    def test_single_video_retains_its_anchor_and_relative_size_on_collapse(self):
        for width, height, source, start, expected in (
                (600, 1000, .75, (0, 0, 350, 220), (0, 0, 350, 176)),
                (600, 1000, .75, (650, 780, 1000, 1000), (650, 824, 1000, 1000)),
                (1000, 600, 800 / 600, (325, 390, 675, 610), (360, 390, 640, 610))):
            pane = Pane('画面', 7, start)
            page = FreePage.ordered('单格', [pane], aspect=source)
            result = page.for_collapsed(width, height, height > width, source)
            self.assertEqual(result.panes, (replace(pane, box=expected),))
            self.assertEqual(page.panes, (pane,))

        centered = Pane('画面', 1, (250, 250, 750, 750))
        legacy = FreePage.ordered('旧画布', [centered], fitted=True, aspect=1.)
        auto = legacy.for_collapsed(800, 1200, True, .8)
        left, top, right, bottom = auto.panes[0].box
        self.assertEqual((left, right), (250, 750))
        self.assertAlmostEqual(bottom - top, 1000 / 3, delta=1)
        self.assertAlmostEqual((top + bottom) / 2, 500, delta=.5)
        custom = replace(centered, box=(0, 50, 900, 850))
        saved = replace(legacy, collapsed=CollapsedLayout.from_panes(.7, [custom]))
        self.assertEqual(saved.for_collapsed(800, 1200, True, .8).panes, (custom,))

    def test_auto_collapse_preserves_video_aspects_and_attached_overlay(self):
        original = [Pane('画面', 1, (0, 0, 560, 650)), Pane('画面', 2, (560, 0, 1000, 650)),
                    Pane('弹幕', 1, (0, 650, 1000, 1000), 1),
                    Pane('弹幕', 2, (56, 130, 280, 390), 1, True)]
        for width, height, reference, portrait in ((1100, 768, 912 / 768, False),
                                                     (450, 800, 450 / 645, True)):
            with self.subTest(portrait=portrait):
                result = adapt_collapsed(original, reference, width, height, portrait)
                self.assertFalse(problem(result))
                for before, after in zip(original[:2], result[:2]):
                    l, t, r, b = before.box
                    x, y, u, v = after.box
                    self.assertAlmostEqual((u-x)*width / ((v-y)*height), (r-l)*reference/(b-t), delta=.008)
                x, y, u, v = result[0].box
                l, t, r, b = result[3].box
                self.assertAlmostEqual((l-x)/(u-x), .1, delta=.006)
                self.assertAlmostEqual((t-y)/(v-y), .2, delta=.006)
                self.assertAlmostEqual((r-x)/(u-x), .5, delta=.006)
                self.assertAlmostEqual((b-y)/(v-y), .6, delta=.006)
                self.assertEqual(result[3].source, 1)
                l, t, r, b = result[2].box
                self.assertGreater((r-l)*width/1000, 150)
                self.assertGreater((b-t)*height/1000, 100)

    def test_collapsed_variant_serializes_geometry_only_and_reuses_current_bindings(self):
        layout = [Pane('画面', 5, (0, 0, 550, 1000)), Pane('画面', 8, (550, 0, 1000, 1000)),
                  Pane('弹幕', 1, (10, 300, 400, 700), 5, True)]
        edited = [replace(layout[0], box=(0, 0, 1000, 650)), replace(layout[1], box=(0, 650, 1000, 1000)),
                  replace(layout[2], box=(300, 200, 850, 530))]
        variant = CollapsedLayout.from_panes(1.4, edited)
        raw = encode('两套排布', {'横屏': layout, '竖屏': []},
                     aspects={'横屏': 1.1}, collapsed={'横屏': variant})
        state = json.loads(raw)['collapsed']['横屏']
        self.assertEqual(set(state), {'aspect', 'boxes'})
        name, pages, _fitted, aspects, collapsed = read_drawing(raw)
        self.assertEqual(collapsed['横屏'].apply(pages['横屏']), edited)
        self.assertEqual(aspects, {'横屏': 1.1})
        page = FreePage.ordered(name, layout, aspect=1.1, collapsed=variant)
        self.assertEqual(FreePage.from_state(page.state()), page)
        changed = replace(page, panes=tuple(replace(p, source=8) if p.kind == '弹幕' else p for p in page.panes))
        self.assertEqual(changed.for_collapsed(1400, 1000, False, 1.1).sources, {2: 1})
        bad = json.loads(raw)
        bad['collapsed']['横屏']['boxes'].pop()
        self.assertEqual(read_drawing(json.dumps(bad))[-1], {})

    def test_legacy_preset_and_snapshot_keep_their_fitted_playback(self):
        area = QRect(13, 17, 800, 700)
        with TemporaryDirectory() as tmp:
            lib = FreeLayouts(directory=Path(tmp))
            path = Path(tmp) / ('a'*32 + '.json')
            page = [Pane('画面', 1, (0, 0, 1000, 1000))]
            raw = json.loads(encode('旧版', {'横屏': page, '竖屏': []}))
            raw['version'] = 1
            raw['pages']['横屏'][0].pop('group')
            path.write_text(json.dumps(raw), encoding='utf-8')
            old, = lib.read(path).values()
            self.assertEqual(old.geometry(area, False)[0], QRect(13, 142, 800, 450))
            state = old.state()
            state.pop('fitted')
            self.assertEqual(FreePage.from_state(state), old)
            fresh = FreePage.ordered('整墙', page)
            self.assertEqual(fresh.geometry(area, False)[0], area)
            for layout in (fresh, old):
                resized = layout.resized(0, ['bottom'], QPoint(0, -50), area, False, False)
                self.assertAlmostEqual(resized.geometry(area, False)[0].height(),
                                       layout.geometry(area, False)[0].height()-50, delta=1)

    def test_style_keeps_only_internal_sources(self):
        video = Pane('画面', 4, (120, 100, 300, 250))
        chats = [Pane('弹幕', n, (120, 250+n*60, 300, 300+n*60), target)
                 for n, target in ((1, 4), (2, 7))]
        result = insert_style([Pane('画面', 7, (0, 0, 100, 100), group=4)], [video, *chats], 200, 100)
        self.assertEqual([p.group for p in result], [4, 5, 5, 5])
        self.assertEqual([p.source for p in result[-2:]], [8, 0])
        self.assertFalse(problem(result))

    def test_proportional_resize_limits_and_overlay_exceptions(self):
        pane = Pane('画面', 1, (200, 200, 400, 400))
        for neighbor, edge, dx, dy, expected in (
                ((200, 400, 350, 500), 'r', 900, 0, (200, 0, 600, 400)),
                ((200, 100, 350, 200), 'l', -100, 0, (100, 200, 400, 500)),
                ((100, 200, 200, 350), 'b', 0, 100, (200, 200, 500, 500)),
                ((400, 200, 500, 350), 't', 0, -100, (100, 100, 400, 400)),
                ((500, 300, 800, 680), 'rb', 400, 400, (200, 200, 500, 500)),
                ((400, 200, 500, 350), 'r', 300, 0, pane.box)):
            with self.subTest(edge=edge, neighbor=neighbor):
                other = Pane('画面', 2, neighbor)
                result = moved([pane, other], 0, edge, dx, dy, proportional=True)
                self.assertEqual(result, [replace(pane, box=expected), other])
                self.assertFalse(problem(result))
        chat = Pane('弹幕', 1, (400, 200, 500, 350), source=1, overlay=True)
        self.assertEqual(moved([pane, chat], 0, 'r', 100, 0, proportional=True),
                         [replace(pane, box=(200, 150, 500, 450)), chat])

    def test_geometry_and_identity(self):
        panes = demo()['横屏']
        after = moved(panes, 1, 'l', -100, 0)
        self.assertEqual([p.box[0] for p in after[1:]], [530] * 3)
        self.assertEqual(after[0].box[2], 530)
        self.assertFalse(problem(after))
        self.assertTrue(problem(moved(panes, 1, 'l', -640, 0)))
        self.assertEqual(remove(panes, 0)[-1].source, 0)
        self.assertEqual(remove(panes, 1)[1].number, 3)
        overlap = replace(panes[-1], box=(10, 10, 200, 200))
        self.assertTrue(problem([panes[0], overlap]))
        self.assertFalse(problem([panes[0], replace(overlap, overlay=True)]))
        full = [Pane('画面', i+1, (i*50, 0, i*50+50, 100)) for i in range(16)]
        self.assertFalse(problem(full + [Pane('弹幕', 1, (0, 100, 500, 200), 16)]))
        self.assertTrue(problem(full + [Pane('画面', 17, (0, 100, 500, 200))]))
        self.assertEqual(decode(encode('赛事', demo())), ('赛事', demo()))

    def test_mouse_edit_round_trip(self):
        with TemporaryDirectory() as tmp:
            w = FreeLayoutEditor(directory=Path(tmp))
            w.show()
            APP.processEvents()
            c = w.canvas

            def point(x, y):
                frame = c.frame()
                return QPoint(round(frame.x() + frame.width()*x), round(frame.y() + frame.height()*y))

            def drag(start, end):
                QTest.mousePress(c, Qt.LeftButton, pos=point(*start))
                QTest.mouseMove(c, point(*end))
                QTest.mouseRelease(c, Qt.LeftButton, pos=point(*end))

            def click(button):
                if w.tools_scroll.isAncestorOf(button):
                    APP.processEvents()
                    w.tools_scroll.ensureWidgetVisible(button)
                    APP.processEvents()
                QTest.mouseClick(button, Qt.LeftButton)

            drag((.632, .2), (.5, .2))
            self.assertEqual(w.panes[0].box[2], 500)
            self.assertEqual([p.box[0] for p in w.panes[1:]], [500]*3)
            click(w.undo_button)
            self.assertEqual(w.panes, demo()['横屏'])
            w.library.setCurrentIndex(1)
            w.library.activated.emit(1)
            click(w.add_video)
            drag((.05, .10), (.55, .7))
            self.assertEqual(len(w.panes), 1)
            click(w.add_chat)
            click(w.overlay)
            drag((.12, .45), (.42, .65))
            self.assertEqual([p.kind for p in w.panes], ['画面', '弹幕'])
            click(w.pick)
            self.assertTrue(w.picking)
            QTest.mouseClick(c, Qt.LeftButton, pos=point(.25, .55))
            self.assertEqual(w.panes[1].source, 1)
            before = w.panes
            click(w.preview)
            drag((.28, .55), (.68, .55))
            self.assertEqual(w.panes, before)
            click(w.preview)
            drag((.28, .55), (.68, .55))
            self.assertGreater(w.panes[1].box[0], 500)
            right, bottom = w.panes[1].box[2:]
            drag(((right-3)/1000, (bottom-4)/1000), (.92, .8))
            self.assertGreater(w.panes[1].box[3], 740)
            click(w.duplicate)
            self.assertEqual(w.panes[-1].number, 2)
            click(w.delete)
            self.assertEqual(len(w.panes), 2)
            click(w.views.buttons['竖屏'])
            click(w.add_video)
            drag((.1, .1), (.9, .6))
            w.name.setText('上下屏草稿')
            click(w.save_button)
            expected = w.pages
            self.assertEqual(decode(w.path.read_text(encoding='utf-8')), ('上下屏草稿', expected))
            w.close()
            reopened = FreeLayoutEditor(directory=Path(tmp))
            reopened.load_choice(2)
            self.assertEqual(reopened.pages, expected)
            self.assertEqual(reopened.panes[-1].source, 1)
            reopened.delete_selected()
            with patch.object(AnimatedDialog, 'exec', return_value=QDialog.Rejected):
                reopened.load_choice(1)
                self.assertEqual(reopened.name.text(), '上下屏草稿')
            with patch.object(AnimatedDialog, 'exec', return_value=QDialog.Accepted):
                reopened.cancel()
            self.assertEqual(decode(w.path.read_text(encoding='utf-8'))[1], expected)
            reopened.close()

    def test_wall_snapshot(self):
        host = QWidget()
        host.layout_presets = SimpleNamespace(items={}, overrides={})
        host.room_presets = {'version': 1, 'items': []}
        host.room_preset_snapshot = lambda: {}
        wall = QWidget(host)
        host.wall = wall
        wall.resize(600, 300)
        wall._corner_area = wall.rect
        tile, chat = QWidget(wall), QWidget(wall)
        tile.setGeometry(0, 0, 400, 300)
        chat.setGeometry(400, 0, 200, 300)
        wall.tiles = [tile]
        wall.pane_danmaku = SimpleNamespace(rendered=lambda: [chat], wall_widget=lambda p: p,
                                            target=lambda p: tile, panel_cell=lambda p: 1,
                                            sources=SimpleNamespace(main_cells=lambda: {1}))
        direction, panes = capture_wall(wall)
        self.assertEqual(direction, '横屏')
        self.assertEqual(panes, [Pane('画面', 1, (0, 0, 667, 1000)),
                                 Pane('弹幕', 1, (667, 0, 1000, 1000), 1, follow_main=True)])
        host.close()


class PlaybackWallTests(unittest.TestCase):
    def setUp(self):
        from selfcheck_main_notices import MainNoticesTests
        self.fixture = MainNoticesTests()
        self.fixture.setUpClass()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)

    def host(self, count, layout):
        rooms = [dict(room_id=str(i+101), live=True) for i in range(count)]
        w = self.fixture.window(rooms, offscreen=True, layout_id=layout)
        w.layout_presets.free.directory = self.directory
        return w

    def save_design(self, host, landscape, portrait=()):
        editor = FreeLayoutEditor(host)
        editor.pages = {'横屏': list(landscape), '竖屏': list(portrait)}
        editor.name.setText('直播与弹幕')
        editor.save_button.click()
        self.assertTrue(editor.path.is_file())
        editor.close()
        key = 'free:' + editor.path.stem + ':'
        return key + 'landscape', key + 'portrait', editor.path

    def test_free_layout_reveals_after_final_geometry(self):
        w = self.host(2, '2x2')
        panes = [Pane('画面', 1, (0, 0, 500, 1000)),
                 Pane('画面', 2, (500, 0, 1000, 1000))]
        land, _, _ = self.save_design(w, panes)
        self.assertTrue(w.layout_presets.apply(land))
        APP.processEvents()
        wall = w.wall
        wall.hide()
        for tile in wall.tiles:
            tile.hide()
            tile.setGeometry(1, 1, 7, 7)
        shown = []
        originals = []
        for tile in wall.tiles:
            original = tile.show
            originals.append((tile, original))
            def record(original=original, tile=tile):
                shown.append([item.geometry() for item in wall.tiles[:2]])
                return original()
            tile.show = record
        try:
            wall.layout_control.relayout_free(apply_visibility=True)
            APP.processEvents()
            self.assertEqual(len(shown), 2)
            self.assertEqual(shown[0], [item.geometry() for item in wall.tiles[:2]])
            widgets = wall._preset_widgets()
            extra = QWidget(wall)
            extra.hide()
            with patch.object(wall, '_preset_widgets', return_value={**widgets, 99: extra, 100: None}):
                wall.layout_control.relayout_free(apply_visibility=True)
            self.assertTrue(extra.isHidden())
        finally:
            for tile, original in originals:
                tile.show = original

    def start_drawing(self, w):
        w.sidebar.open_layout_picker()
        picker = w.sidebar._picker
        QTest.mouseClick(picker.tabs.buttons[layouts.CUSTOM_GRID_GROUP], Qt.LeftButton)
        QTest.mouseClick(picker.free_layout, Qt.LeftButton)
        APP.processEvents()
        self.assertFalse(picker.isVisible())
        editor = w.plugins._workspace_pages.active[1]
        self.assertFalse(editor.isWindow())
        self.assertIs(editor.parentWidget(), w._content)
        self.assertEqual(editor.geometry(), w._content.rect())
        self.assertEqual(editor.panes, [])
        return editor

    def test_legacy_preset_auto_adapts_on_repeated_wall_collapse_in_both_orientations(self):
        w = self.host(2, '2x2')
        panes = [Pane('画面', 1, (0, 0, 500, 600)), Pane('画面', 2, (500, 0, 1000, 600)),
                 Pane('弹幕', 1, (0, 600, 1000, 1000), 2),
                 Pane('弹幕', 2, (150, 350, 450, 550), 1, True)]
        land, port, path = self.save_design(w, panes, panes)
        self.assertNotIn('collapsed', json.loads(path.read_text(encoding='utf-8')))
        for key, size in ((land, (1240, 800)), (port, (580, 1000))):
            with self.subTest(key=key):
                w.resize(*size)
                self.assertTrue(w.layout_presets.apply(key))
                APP.processEvents()
                wall = w.wall
                before = tuple(tile.geometry() for tile in wall.tiles)
                players = tuple(wall.tiles)
                rooms = tuple(tile.room.get('room_id') for tile in players)
                panels = wall.pane_danmaku.wall_widgets()
                bindings = wall.pane_danmaku.bindings()
                self.assertEqual(bindings, {2: players[1], 3: players[0]})
                w.start_tile.reset_mock()
                for _ in range(2):
                    w.sidebar.set_collapsed(True, animate=False)
                    APP.processEvents()
                    after = tuple(tile.geometry() for tile in wall.tiles)
                    self.assertNotEqual(after, before)
                    for old, new in zip(before, after):
                        self.assertAlmostEqual(new.width() / new.height(),
                                               old.width() / old.height(), delta=.012)
                    self.assertEqual(wall.pane_danmaku.wall_widgets(), panels)
                    self.assertEqual(wall.pane_danmaku.bindings(), bindings)
                    self.assertEqual(tuple(wall.tiles), players)
                    self.assertEqual(tuple(tile.room.get('room_id') for tile in wall.tiles), rooms)
                    w.sidebar.set_collapsed(False, animate=False)
                    APP.processEvents()
                    self.assertEqual(tuple(tile.geometry() for tile in wall.tiles), before)
                w.start_tile.assert_not_called()

    def test_editing_collapsed_arrangement_saves_one_card_and_restores_expanded_draft(self):
        w = self.host(2, '2x2')
        w.resize(1240, 800)
        APP.processEvents()
        original = [Pane('画面', 2, (0, 0, 500, 1000)), Pane('画面', 5, (500, 0, 1000, 1000)),
                    Pane('弹幕', 2, (10, 650, 300, 950), 2, True)]
        key, _, path = self.save_design(w, original)
        self.assertTrue(w.layout_presets.apply(key))
        APP.processEvents()
        w.sidebar.set_collapsed(True, animate=False)
        APP.processEvents()
        expected_auto = w.wall.layout_control.free_presentation(w.wall._corner_area())
        collapsed_size = w.wall._corner_area().size()
        editor = FreeLayoutEditor.open_on_wall(w, key)
        APP.processEvents()
        self.assertTrue(editor.edit_collapsed)
        self.assertEqual(editor.panes, list(expected_auto.panes))
        self.assertAlmostEqual(editor.canvas.frame().width() / editor.canvas.frame().height(),
                               collapsed_size.width() / collapsed_size.height(), delta=.005)
        redrawn = [Pane('画面', 1, (0, 0, 1000, 520)),
                   Pane('画面', 2, (0, 520, 1000, 1000)),
                   Pane('弹幕', 1, (520, 300, 950, 500))]
        editor.commit_edit(redrawn, 0)
        editor.layout_variant.setValue('expanded')
        self.assertEqual(editor.panes, original)
        editor.layout_variant.setValue('collapsed')
        self.assertEqual([p.box for p in editor.panes], [p.box for p in redrawn])
        self.assertEqual([p.number for p in editor.panes], [2, 5, 2])
        self.assertEqual(editor.panes[2].source, 2)
        w.hide()
        w.show()
        APP.processEvents()
        self.assertTrue(editor.edit_collapsed)
        editor.save_button.click()
        self.assertIsNone(w.plugins._workspace_pages.active)
        saved = w.layout_presets.free.read_pair(key)[key]
        self.assertEqual(list(saved.panes), original)
        self.assertEqual(set(json.loads(path.read_text(encoding='utf-8'))['collapsed']['横屏']), {'aspect', 'boxes'})
        self.assertEqual(saved.collapsed.apply(saved.panes)[2].source, 2)
        picker = w.sidebar._picker
        self.assertEqual(picker.card_ids().count(key), 1)
        picker.close()
        self.assertTrue(w.layout_presets.apply(key))
        w.sidebar.set_collapsed(True, animate=False)
        APP.processEvents()
        expected = saved.for_collapsed(collapsed_size.width(), collapsed_size.height(), False, 1)
        for index, rect in expected.geometry(w.wall._corner_area(), False).items():
            self.assertEqual(w.wall.pane_danmaku.rectangles[index], rect)
        reopened = FreeLayoutEditor.open_on_wall(w, key)
        APP.processEvents()
        self.assertEqual(reopened.panes, list(expected.panes))
        reopened.layout_variant.setValue('expanded')
        self.assertEqual(reopened.panes, original)
        reopened.cancel()

    def test_portrait_single_pane_preview_matches_first_sidebar_collapse(self):
        w = self.host(1, '2x2')
        w.resize(910, 1455)
        # Finish the resize before editing. Rearranging the widgets alone
        # leaves the old orientation until the resize timer fires.
        w._finish_interactive_resize()
        self.assertEqual(w.orientation, 'portrait')
        e = self.start_drawing(w)
        pane = Pane('画面', 1, (0, 0, 350, 220))
        e.commit_edit([pane], 0)
        e.layout_variant.setValue('collapsed')
        preview = e.panes[0]
        frame = e.canvas.frame()
        self.assertEqual(preview.box[:3], (0, 0, 350))
        e.save_button.click()
        key = 'free:' + e.path.stem + ':portrait'
        w.sidebar._picker.close()
        self.assertTrue(w.layout_presets.apply(key))
        APP.processEvents()
        before = w.wall.tiles[0].geometry()
        w.sidebar.set_collapsed(True, animate=False)
        APP.processEvents()
        area = w.wall._corner_area()
        self.assertAlmostEqual(frame.width()/frame.height(), area.width()/area.height(), delta=.005)
        self.assertEqual(w.wall.layout_control.free_presentation(area).panes, (preview,))
        after = w.wall.tiles[0].geometry()
        self.assertEqual(before.topLeft(), after.topLeft())
        self.assertEqual(before.width(), after.width())
        self.assertAlmostEqual(before.height(), after.height(), delta=2)
        w.sidebar.set_collapsed(False, animate=False)
        APP.processEvents()
        self.assertEqual(w.wall.tiles[0].geometry(), before)

    def test_portrait_collapsed_draft_uses_the_same_geometry_as_the_wall(self):
        w = self.host(2, '2x2')
        original = [Pane('画面', 1, (0, 0, 1000, 660)), Pane('画面', 2, (0, 660, 1000, 1000))]
        _, key, path = self.save_design(w, [], original)
        w.resize(570, 930)
        self.assertTrue(w.layout_presets.apply(key))
        APP.processEvents()
        w.sidebar.set_collapsed(True, animate=False)
        APP.processEvents()
        automatic = w.wall.layout_control.free_presentation(w.wall._corner_area())
        editor = FreeLayoutEditor.open_on_wall(w, key)
        APP.processEvents()
        self.assertTrue(editor.edit_collapsed)
        self.assertEqual(editor.panes, list(automatic.panes))
        updated = [replace(original[0], box=(0, 0, 1000, 360)),
                   replace(original[1], box=(0, 360, 1000, 1000))]
        editor.commit_edit(updated, 0)
        editor.undo()
        self.assertEqual(editor.panes, list(automatic.panes))
        editor.commit_edit(updated, 0)
        editor.save_button.click()
        self.assertEqual(set(json.loads(path.read_text(encoding='utf-8'))['collapsed']), {'竖屏'})
        self.assertTrue(w.layout_presets.apply(key))
        w.sidebar.set_collapsed(True, animate=False)
        APP.processEvents()
        actual = tuple(t.geometry() for t in w.wall.tiles)
        reopened = FreeLayoutEditor.open_on_wall(w, key)
        APP.processEvents()
        self.assertTrue(reopened.edit_collapsed)
        self.assertEqual(reopened.panes, updated)
        for pane, rect in zip(reopened.panes, actual):
            preview = reopened.canvas.tile_rect(pane.box)
            self.assertAlmostEqual(rect.width() / rect.height(), preview.width() / preview.height(), delta=.009)
        reopened.cancel()

    def test_right_click_drawn_card_reveals_delete_without_applying(self):
        w = self.host(1, '2x2')
        pane = Pane('画面', 1, (0, 0, 500, 500))
        land, portrait, path = self.save_design(w, [pane], [pane])
        other, _, other_path = self.save_design(w, [pane])
        self.assertTrue(w.layout_presets.apply(land))
        tile = w.wall.tiles[0]
        w.sidebar.open_layout_picker()
        p = w.sidebar._picker
        group = layouts.CUSTOM_GRID_GROUP
        p.set_group(group)

        def reveal(key):
            card = next(c for c in p._cards[group] if c.property('layoutId') == key)
            pos = card.rect().center()
            QApplication.sendEvent(card, QContextMenuEvent(QContextMenuEvent.Mouse, pos, card.mapToGlobal(pos)))
            APP.processEvents()
            actions = p._card_actions
            self.assertTrue(actions.isVisibleTo(card))
            button = actions.layout().itemAt(1).widget()
            self.assertIs(card.childAt(button.mapTo(card, button.rect().center())), button)
            self.assertLess(card.width() - button.mapTo(card, button.rect().topRight()).x(), 8)
            self.assertLess(button.mapTo(card, QPoint()).y(), 8)
            return button

        old = reveal(other)
        delete = reveal(land)
        self.assertFalse(old.isVisible())
        QTest.mouseClick(delete, Qt.LeftButton)
        self.assertTrue(p.isVisible())
        self.assertNotIn(land, p.card_ids())
        self.assertIn(portrait, p.card_ids())
        self.assertEqual(set(FreeLayouts(directory=self.directory).available()), {other, portrait})
        self.assertEqual(w.wall.layout_id, land)
        self.assertIs(w.wall.tiles[0], tile)
        QTest.mouseClick(reveal(portrait), Qt.LeftButton)
        self.assertFalse(path.exists())
        self.assertTrue(other_path.exists())
        QTest.mouseClick(reveal(other), Qt.LeftButton)
        APP.processEvents()
        self.assertTrue(p.free_layout.isVisible())
        self.assertEqual(p.free_layout.accessibleName(), '新建自由布局')
        self.assertEqual(p.free_layout.kind, 'plus')
        viewport = p.scroll.viewport()
        heading = p.drawn_header.layout().itemAt(0).widget()
        builtin_heading = p._sections[group][0]
        self.assertEqual(heading.text(), '我绘制的布局')
        for width in (345, 560):
            p.resize(width, 480)
            APP.processEvents()
            self.assertEqual(heading.mapTo(viewport, QPoint()).x(),
                             builtin_heading.mapTo(viewport, QPoint()).x())
            self.assertGreater(p.free_layout.x(), heading.geometry().right())
            builtin = next(card for card in p._cards[group] if card.property('layoutId') == 'custom_grid9')
            self.assertGreater(p.drawn_header.mapTo(viewport, QPoint()).y(),
                               builtin.mapTo(viewport, builtin.rect().bottomLeft()).y())
            self.assertEqual(p._drawn_grid.itemAtPosition(0, 0).widget().property('layoutId'), DRAFT_CARD)
        self.assertIn('custom_grid9', p.card_ids())
        p.set_group('普通布局')
        self.assertFalse(p.free_layout.isVisible())
        p.set_group(group)
        QTest.mouseClick(p.free_layout, Qt.LeftButton)
        editor = w.plugins._workspace_pages.active[1]
        self.assertEqual(editor.panes, [])
        editor.cancel()

    def drop(self, editor, rid, x, y):
        c = editor.canvas
        mime = QMimeData()
        mime.setData(ROOM_MIME, rid.encode())
        self.deliver(c, mime, x, y)

    def test_new_wall_draft_starts_with_video_brush(self):
        w = self.host(0, '2x2')
        for direction in ('landscape', 'portrait'):
            with self.subTest(direction=direction):
                w._build_arrangement(direction)
                editor = self.start_drawing(w)
                canvas = editor.canvas
                self.assertTrue(editor.add_video.isChecked())
                self.assertFalse(editor.add_chat.isChecked())
                QTest.mouseClick(canvas, Qt.LeftButton, pos=canvas.frame().center().toPoint())
                self.assertEqual([pane.kind for pane in editor.panes], ['画面'])
                QTest.keyClick(canvas, Qt.Key_Escape)
                self.assertFalse(editor.add_video.isChecked())
                editor.undo()
                editor.cancel()

    def deliver(self, c, mime, x, y):
        point = c.tile_rect((x, y, x, y)).topLeft().toPoint()
        for kind in (QDragEnterEvent, QDragMoveEvent, QDropEvent):
            event = kind(point, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            QApplication.sendEvent(c, event)
            self.assertTrue(event.isAccepted(), (kind, point, c.frame()))

    def test_wall_drawing_places_current_rooms_once(self):
        w = self.host(3, '2x2')
        tiles = {t.room.get('room_id'): t for t in w.wall.tiles}
        handles = {rid: int(t.video.winId()) for rid, t in tiles.items()}
        editor = self.start_drawing(w)
        self.assertEqual(set(editor.cards.tiles), {'101', '102', '103'})
        self.assertEqual(set(editor.cards.rooms.values()), set(editor.cards.tiles))
        editor.ratio.buttons['16:9'].click()
        self.drop(editor, '103', 200, 200)
        QTest.mouseClick(editor.canvas, Qt.LeftButton, pos=editor.canvas.tile_rect((610, 120, 610, 120)).topLeft().toPoint())
        self.drop(editor, '101', 690, 180)
        self.assertEqual(len(editor.panes), 2)
        self.assertEqual(editor.placements['横屏'], {1: '103', 2: '101'})
        editor.delete.click()
        self.assertEqual(editor.placements['横屏'], {1: '103'})
        self.assertEqual(len(editor.panes), 1)
        editor.undo_button.click()
        editor.add_video.click()
        QTest.mouseClick(editor.canvas, Qt.LeftButton, pos=editor.canvas.tile_rect((70, 650, 70, 650)).topLeft().toPoint())
        editor.add_chat.click()
        QTest.mouseClick(editor.canvas, Qt.LeftButton, pos=editor.canvas.tile_rect((580, 650, 580, 650)).topLeft().toPoint())
        editor.source.setCurrentIndex(editor.source.findData(1))
        editor.source.activated.emit(editor.source.currentIndex())
        editor.name.setText('现场绘制')
        editor.save_button.click()
        picker = w.sidebar._picker
        self.assertTrue(picker.isVisible())
        self.assertEqual(picker.group(), layouts.CUSTOM_GRID_GROUP)
        self.assertEqual(w.wall.layout_id, '2x2')
        self.assertIsNone(w.plugins._workspace_pages.active)
        key, = w.layout_presets.free.available()
        data = json.loads(next(self.directory.glob('*.json')).read_text(encoding='utf-8'))
        self.assertEqual(set(data), {'version', 'pages', 'name', 'aspects'})
        self.assertTrue(all(set(p) == {'kind', 'number', 'box', 'source', 'overlay', 'group'} for p in data['pages']['横屏']))
        QTest.mouseClick(next(c for c in picker._cards[picker.group()] if c.property('layoutId') == key), Qt.LeftButton)
        self.assertEqual([str(t.room.get('room_id') or '') for t in w.wall.tiles], ['103', '101', ''])
        for rid, tile in zip(('103', '101'), w.wall.tiles):
            self.assertIs(tile, tiles[rid])
            self.assertEqual(int(tile.video.winId()), handles[rid])
        self.assertIs(w.wall.pane_danmaku.bindings()[3], tiles['103'])
        self.assertFalse(picker._drawing)
        # Subsequent selections use whoever is on the wall now.
        w.wall.tiles[0].set_room(dict(room_id='999', uname='换台'))
        self.assertTrue(w.layout_presets.apply(key))
        self.assertEqual(w.wall.tiles[0].room['room_id'], '999')

    def test_cancel_and_reedit_from_custom_card(self):
        w = self.host(2, '2x2')
        wall = list(w.wall.tiles)
        key, _, path = self.save_design(w, demo()['横屏'])
        original = path.read_bytes()
        w.sidebar.open_layout_picker()
        picker = w.sidebar._picker
        picker.set_group(layouts.CUSTOM_GRID_GROUP)
        picker.edit_button.click()
        QTest.mouseClick(next(c for c in picker._cards[picker.group()] if c.property('layoutId') == key), Qt.LeftButton)
        editor = w.plugins._workspace_pages.active[1]
        self.assertEqual(editor.path, path)
        self.drop(editor, '102', 200, 350)
        with patch.object(AnimatedDialog, 'exec', return_value=QDialog.Rejected):
            self.assertFalse(w.plugins._workspace_pages.close_active())
        with patch.object(AnimatedDialog, 'exec', return_value=QDialog.Accepted):
            editor.cancel()
        self.assertIsNone(w.plugins._workspace_pages.active)
        self.assertFalse(w.wall.isHidden())
        self.assertEqual(w.wall.tiles, wall)
        self.assertEqual(path.read_bytes(), original)

    def test_account_drawer_keeps_follow_list_and_whole_canvas_available(self):
        w = self.host(16, '4x4')
        sb = w.sidebar
        sb.set_collapsed(True, animate=False)
        editor = self.start_drawing(w)
        drawer = editor.drawer
        self.assertFalse(sb.collapsed)
        self.assertTrue(w.wall.isHidden())
        self.assertEqual(editor.canvas.geometry(), editor.rect())
        ratios = editor.ratio.layout()
        ratio_card = editor.ratio.buttons['16:9']
        landscape_icon = ratio_card.iconSize()
        self.assertEqual(ratios.getItemPosition(3)[:2], (1, 0))
        self.assertIs(drawer.parentWidget(), sb._column)
        self.assertEqual(sb._layout.indexOf(drawer) + 1, sb._layout.indexOf(sb.account_row))
        self.assertLess(sb.scroll.geometry().bottom(), drawer.y())
        self.assertGreater(sb.scroll.viewport().height(), 40)
        with patch('ddm.motion.enabled', return_value=False):
            drawer.toggle.click()
            self.assertFalse(drawer.scroll.isVisible())
            drawer.toggle.click()
            self.assertTrue(drawer.scroll.isVisible())
            handle = drawer.toggle
            self.assertLess(handle.y(), drawer.body.y())
            for dy in (45, -45):
                extent = drawer.extent()
                point = handle.rect().center()
                start = handle.mapToGlobal(point)
                QTest.mousePress(handle, Qt.LeftButton, pos=point)
                end = start + QPoint(0, dy)
                for kind, button, buttons in ((QEvent.MouseMove, Qt.NoButton, Qt.LeftButton),
                                              (QEvent.MouseButtonRelease, Qt.LeftButton, Qt.NoButton)):
                    QApplication.sendEvent(handle, QMouseEvent(kind, QPointF(handle.mapFromGlobal(end)),
                        QPointF(end), button, buttons, Qt.NoModifier))
                self.assertTrue(handle.isChecked())
                self.assertTrue(drawer.scroll.isVisible())
                self.assertEqual(drawer.extent(), extent - dy)
        w._build_arrangement('portrait')
        APP.processEvents()
        self.assertEqual(editor.direction, '竖屏')
        self.assertFalse(editor.views.buttons['横屏'].isEnabled())
        self.assertTrue(drawer.isVisible())
        row = sb._portrait_follow_row
        self.assertEqual(row.indexOf(drawer), row.indexOf(sb.scroll) + 1)
        self.assertLess(sb.scroll.geometry().right(), drawer.geometry().left())
        self.assertEqual(sb.scroll.height(), drawer.height())
        self.assertEqual(drawer.scroll.verticalScrollBarPolicy(), Qt.ScrollBarAlwaysOff)
        with patch('ddm.motion.enabled', return_value=False):
            sb.set_select_mode(True)
            sb.range_button.click()
            APP.processEvents()
            self.assertTrue(drawer.isHidden())
            self.assertEqual(sb._portrait_follow_row.indexOf(sb.range_drawer), 1)
            sb.cancel_button.click()
            APP.processEvents()
            self.assertTrue(drawer.isVisible())
            self.assertEqual(sb._portrait_follow_row.indexOf(drawer), 1)
        self.assertEqual(drawer.scroll.horizontalScrollBarPolicy(), Qt.ScrollBarAsNeeded)
        self.assertEqual(ratios.getItemPosition(3)[:2], (0, 3))
        self.assertLess(ratio_card.iconSize().width(), landscape_icon.width())
        self.assertTrue(drawer.scroll.widget().isAncestorOf(editor.save_button))
        self.assertEqual(editor.canvas.geometry(), editor.rect())
        w._build_arrangement('landscape')
        APP.processEvents()
        self.assertEqual(editor.direction, '横屏')
        self.assertTrue(editor.views.buttons['竖屏'].isEnabled())
        self.assertEqual(sb._layout.indexOf(drawer) + 1, sb._layout.indexOf(sb.account_row))
        self.assertEqual(drawer.scroll.verticalScrollBarPolicy(), Qt.ScrollBarAsNeeded)
        self.assertEqual(drawer.scroll.horizontalScrollBarPolicy(), Qt.ScrollBarAlwaysOff)
        self.assertEqual(ratios.getItemPosition(3)[:2], (1, 0))
        self.assertEqual(ratio_card.iconSize(), landscape_icon)
        self.assertTrue(drawer.actions.isAncestorOf(editor.save_button))
        self.assertFalse(drawer.scroll.widget().isAncestorOf(editor.save_button))
        self.assertTrue(drawer.scroll.isVisible())
        self.assertEqual(editor.add_video.text(), '')
        self.assertTrue(editor.cards.timer.isActive())
        editor.cancel()
        self.assertTrue(sb.collapsed)
        self.assertNotIn(drawer, sb._column_order)
        self.assertFalse(drawer.isVisible())
        self.assertFalse(editor.cards.timer.isActive())

    def test_landscape_drawer_keeps_direction_and_ratio_previews_readable(self):
        self.addCleanup(theme.apply, theme.mode())
        self.addCleanup(theme.configure_appearance, theme._preferences.copy())
        theme.configure_appearance({'appearance_font_size': 16})
        theme.apply('dark')
        w = self.host(0, '2x2')
        w.resize(1500, 830)
        with patch('ddm.motion.enabled', return_value=False):
            editor = self.start_drawing(w)
            drawer = editor.drawer
            panel = drawer.scroll.widget()

            def bounds(widget):
                return QRect(widget.mapTo(panel, QPoint()), widget.size())

            APP.processEvents()
            for button in editor.ratio.buttons.values():
                self.assertGreaterEqual(button.height(), button.sizeHint().height(), button.text())
            direction = bounds(editor.views)
            self.assertLessEqual(abs(direction.center().x() - bounds(editor.ratio).center().x()), 1)
            for tool in (editor.add_video, editor.add_chat):
                self.assertLess(direction.bottom(), bounds(tool).top())
            self.assertLess(bounds(editor.ratio).bottom(), bounds(editor.grid_switch).top())
            presets = editor.grid_options.presets
            self.assertEqual(presets.currentText(), '12 × 8')
            for index in range(presets.count()):
                label = presets.itemText(index)
                self.assertEqual(presets.fontMetrics().elidedText(label, Qt.ElideRight, presets.width() - 46),
                                 label)
            editor.cancel()

    def test_landscape_can_draw_portrait_and_portrait_rejects_landscape(self):
        w = self.host(0, '2x2')
        w.resize(1400, 850)
        with patch('ddm.motion.enabled', return_value=False):
            editor = self.start_drawing(w)
            landscape = [Pane('画面', 1, (0, 0, 600, 500))]
            portrait = [Pane('画面', 1, (250, 100, 750, 500))]
            editor.commit_edit(landscape, 0)
            editor.views.buttons['竖屏'].click()
            self.assertEqual(editor.direction, '竖屏')
            self.assertEqual(w.sidebar.side, 'left')
            board = editor.canvas.frame()
            self.assertAlmostEqual(board.width() / board.height(), 9/16)
            editor.commit_edit(portrait, 0)
            editor.views.buttons['横屏'].click()
            self.assertEqual(editor.panes, landscape)
            editor.views.buttons['竖屏'].click()
            self.assertEqual(editor.panes, portrait)
            editor.save_button.click()
            path = editor.path
            _, saved = decode(path.read_text(encoding='utf-8'))
            self.assertEqual(saved, {'横屏': landscape, '竖屏': portrait})
            self.assertEqual(w.sidebar.side, 'left')
            w.sidebar._picker._open_free_layout(key=f'free:{path.stem}:portrait')
            APP.processEvents()
            editor = w.plugins._workspace_pages.active[1]
            self.assertEqual(editor.direction, '竖屏')
            self.assertEqual(editor.panes, portrait)
            w._build_arrangement('portrait')
            APP.processEvents()
            self.assertFalse(editor.views.buttons['横屏'].isEnabled())
            editor.views.setValue('横屏')
            self.assertEqual(editor.views.value(), '竖屏')
            self.assertEqual(editor.panes, portrait)
            editor.cancel()

    def test_portrait_drawer_scrolls_the_original_tool_blocks_and_saves(self):
        w = self.host(6, '2x2')
        w._build_arrangement('portrait')
        w.resize(440, 820)
        APP.processEvents()
        sb = w.sidebar
        scroll_parent = sb.scroll.parentWidget()
        with patch('ddm.motion.enabled', return_value=False):
            editor = self.start_drawing(w)
            drawer = editor.drawer
            APP.processEvents()
            available = sb.scroll.width()
            canvas = editor.canvas.geometry()
            self.assertIs(sb.scroll.parentWidget(), scroll_parent)
            self.assertGreater(available, 120)
            self.assertTrue(sb.scroll.horizontal_only)
            self.assertLess(sb.scroll.geometry().right(), drawer.geometry().left())
            self.assertEqual(sb.scroll.height(), drawer.height())
            scroll = drawer.scroll
            viewport = scroll.viewport()
            bar = scroll.horizontalScrollBar()
            self.assertTrue(bar.isVisible())
            self.assertGreater(bar.maximum(), 0)
            self.assertEqual([editor.add_video.text(), editor.add_chat.text(), editor.undo_button.text()],
                             ['', '', ''])
            panel = scroll.widget()
            mode, lock, grid = (QRect(widget.mapTo(panel, QPoint()), widget.size())
                                for widget in (editor.layout_variant, editor.aspect_lock, editor.grid_switch))
            self.assertLess(mode.bottom(), lock.top())
            self.assertLess(lock.bottom(), grid.top())
            self.assertEqual(mode.right(), lock.right())
            self.assertEqual(lock.right(), grid.right())
            drawing_bottom = editor.add_video.mapTo(panel, editor.add_video.rect().bottomLeft()).y()
            self.assertGreater(editor.ratio.mapTo(panel, QPoint()).y(), drawing_bottom)
            self.assertEqual(editor.ratio.x(), editor.name.x())
            self.assertLess(editor.ratio.mapTo(panel, editor.ratio.rect().topRight()).x(),
                            editor.grid_switch.parentWidget().mapTo(panel, QPoint()).x())
            self.assertEqual(scroll.verticalScrollBar().maximum(), 0)
            editor.grid_options.presets.setCurrentIndex(4)
            APP.processEvents()
            scroll.ensureWidgetVisible(editor.grid_options.custom, 0, 0)
            for control in (editor.grid_options.columns, editor.grid_options.rows):
                rect = QRect(control.mapTo(viewport, QPoint()), control.size())
                self.assertTrue(viewport.rect().contains(rect), (control.accessibleName(), rect, viewport.rect()))
            field = editor.grid_options.columns.lineEdit()
            point = field.rect().center()
            before = bar.value()
            wheel = QWheelEvent(QPointF(point), QPointF(field.mapToGlobal(point)), QPoint(), QPoint(0, -120),
                                Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
            QApplication.sendEvent(field, wheel)
            self.assertGreater(bar.value(), before)
            self.assertEqual(editor.canvas.grid_spec, (12, 8))
            scroll.ensureWidgetVisible(editor.grid_snap, 0, 0)
            self.assertTrue(viewport.rect().contains(QRect(editor.grid_snap.mapTo(viewport, QPoint()),
                                                        editor.grid_snap.size())))
            editor.grid_options.presets.setCurrentIndex(0)
            bar.setValue(0)
            APP.processEvents()
            self.assertTrue(viewport.rect().contains(QRect(editor.add_video.mapTo(viewport, QPoint()),
                                                         editor.add_video.size())))
            self.assertTrue(viewport.rect().contains(QRect(editor.ratio.mapTo(viewport, QPoint()),
                                                         editor.ratio.size())))
            ratio = editor.ratio.buttons['9:16']
            QTest.mouseClick(ratio, Qt.LeftButton)
            self.assertTrue(ratio.isChecked())
            self.assertEqual(editor.canvas.creation_ratio, 9/16)
            center = viewport.rect().center()
            for pixels, angle, expected in ((QPoint(), QPoint(0, -120), 120),
                                            (QPoint(-35, 0), QPoint(), 155)):
                event = QWheelEvent(QPointF(center), QPointF(viewport.mapToGlobal(center)), pixels, angle,
                                    Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
                QApplication.sendEvent(viewport, event)
                self.assertEqual(bar.value(), expected)
            self.assertEqual(editor.canvas.geometry(), canvas)
            scroll.ensureWidgetVisible(editor.aspect_lock, 0, 0)
            self.assertTrue(viewport.rect().contains(QRect(editor.aspect_lock.mapTo(viewport, QPoint()),
                                                         editor.aspect_lock.size())))
            editor.commit_edit([Pane('弹幕', 1, (100, 100, 500, 500))], 0)
            APP.processEvents()
            scroll.ensureWidgetVisible(editor.geometry_fields, 0, 0)
            for control in editor.geometry_fields.fields:
                self.assertTrue(viewport.rect().contains(QRect(control.mapTo(viewport, QPoint()), control.size())))
            for control in (editor.source, editor.pick, editor.overlay):
                self.assertTrue(control.isVisible())
                scroll.ensureWidgetVisible(control, 0, 0)
                self.assertTrue(viewport.rect().contains(QRect(control.mapTo(viewport, QPoint()), control.size())))
            self.assertEqual(scroll.verticalScrollBar().maximum(), 0)
            editor.commit_edit([], -1)
            APP.processEvents()
            drawer.toggle.click()
            APP.processEvents()
            self.assertGreater(sb.scroll.width(), available)
            self.assertEqual(editor.canvas.geometry(), canvas)
            self.assertFalse(drawer.body.isVisible())
            self.assertTrue(drawer.toggle.isVisible())
            handle = drawer.toggle
            point = handle.rect().center()
            start = handle.mapToGlobal(point)
            QTest.mousePress(handle, Qt.LeftButton, pos=point)
            end = start - QPoint(40, 0)
            for kind, button, buttons in ((QEvent.MouseMove, Qt.NoButton, Qt.LeftButton),
                                          (QEvent.MouseButtonRelease, Qt.LeftButton, Qt.NoButton)):
                QApplication.sendEvent(handle, QMouseEvent(kind, QPointF(handle.mapFromGlobal(end)),
                    QPointF(end), button, buttons, Qt.NoModifier))
            APP.processEvents()
            self.assertTrue(drawer.body.isVisible())
            self.assertEqual(drawer.extent(), 40)
            self.assertGreater(sb.scroll.width(), available)
            drawer.toggle.click()
            drawer.toggle.click()
            APP.processEvents()
            self.assertEqual(sb.scroll.width(), available)
            bar.setValue(bar.maximum())
            self.assertTrue(viewport.rect().contains(QRect(editor.save_button.mapTo(viewport, QPoint()),
                                                         editor.save_button.size())))
            with patch('ddm.free_layout_editor.QToolTip.showText') as feedback:
                editor.save_button.click()
                self.assertIn('再保存布局', feedback.call_args.args[1])
            editor.commit_edit([Pane('画面', 1, (100, 100, 500, 500))], 0)
            editor.save_button.click()
            self.assertTrue(editor.path.is_file())
            self.assertIsNone(sb._portrait_follow_row)
            self.assertGreaterEqual(sb._layout.indexOf(sb.scroll), 0)

    def test_original_wall_preview_drag_import_and_canvas_extents(self):
        w = self.host(2, '2x2')
        area = w.wall._corner_area()
        cells = list(capture_wall(w.wall)[1])
        handles = [int(t.video.winId()) for t in w.wall.tiles]
        editor = self.start_drawing(w)
        self.assertEqual(editor.canvas.frame().toRect(), area)
        preview = editor.cards
        self.assertTrue(preview.isVisible())
        self.assertLessEqual(preview.x(), 10)
        self.assertLess(editor.height()-preview.geometry().bottom(), 10)
        start = next(rect.center().toPoint() for rid, rect in preview.map.cells() if rid == '102')

        with patch('ddm.sidebar_drag.widget_at', return_value=editor.canvas):
            QTest.mousePress(preview.map, Qt.LeftButton, pos=start)
            pos = start+QPoint(APP.startDragDistance()+2, 0)
            QApplication.sendEvent(preview.map, QMouseEvent(QEvent.MouseMove, QPointF(pos),
                QPointF(preview.map.mapToGlobal(pos)), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
            session = w.sidebar.drag_session
            self.assertIs(session.source, preview.map)
            end = editor.canvas.tile_rect((500, 400, 500, 400)).topLeft().toPoint()
            QTest.mouseRelease(editor.canvas, Qt.LeftButton, pos=end)
            self.assertFalse(session.active)
        self.assertEqual(editor.canvas.placements, {1: '102'})
        preview.use_layout.click()
        self.assertEqual(editor.panes, cells)
        self.assertEqual(editor.canvas.placements, {1: '101', 2: '102'})
        editor.undo_button.click()
        self.assertEqual(editor.canvas.placements, {1: '102'})
        editor.show_wall.click()
        self.assertFalse(preview.isVisible())
        self.assertEqual(editor.canvas.frame().toRect(), area)
        with patch.object(AnimatedDialog, 'exec', return_value=QDialog.Accepted):
            editor.cancel()
        self.assertEqual([int(t.video.winId()) for t in w.wall.tiles], handles)

    def test_existing_design_keeps_visible_positions_when_edited_on_the_full_wall(self):
        w = self.host(1, '2x2')
        path = self.directory / ('b'*32 + '.json')
        page = [Pane('画面', 1, (0, 0, 1000, 1000))]
        raw = json.loads(encode('旧设计', {'横屏': page, '竖屏': page}))
        raw['version'] = 1
        path.write_text(json.dumps(raw), encoding='utf-8')
        key = 'free:' + path.stem + ':landscape'
        lib = w.layout_presets.free
        self.assertTrue(w.layout_presets.apply(key))
        APP.processEvents()
        before = w.wall.tiles[0].geometry()
        e = FreeLayoutEditor.open_on_wall(w, key)
        APP.processEvents()
        self.assertFalse(e.add_video.isChecked())
        self.assertFalse(e.canvas.fitted)
        self.assertEqual(e.canvas.frame().toRect(), w.wall._corner_area())
        self.assertEqual(e.canvas.tile_rect(e.panes[0].box).toRect(), before)
        e.save_button.click()
        pair = lib.read_pair(key)
        self.assertFalse(pair[key].fitted)
        self.assertTrue(pair[key.replace('landscape','portrait')].fitted)
        self.assertEqual(pair[key].geometry(w.wall._corner_area(), False)[0], before)

    def test_bgr0_stream_frame_is_opaque_inside_the_rounded_preview(self):
        from concurrent.futures import Future
        w = self.host(1, '2x2')
        e = self.start_drawing(w)
        preview = e.cards
        rid, cell = next((rid, rect) for rid, rect in preview.map.cells() if rid)
        frame = Future()
        frame.set_result(dict(format='bgr0', w=80, h=45, stride=320,
                              data=bytes((50, 112, 237, 0)) * (80*45)))
        preview.pending[rid] = [frame]
        preview.refresh_frame()
        crop = preview.geometry().adjusted(-4, -4, 4, 4)
        image = e.canvas.grab(crop).toImage()
        center = cell.center().toPoint() + QPoint(4, 4)
        self.assertEqual(image.pixelColor(center*image.devicePixelRatio()).getRgb(), (237, 112, 50, 255))
        e.cancel()

    def test_placed_video_uses_follow_avatar_and_nickname(self):
        from PySide6.QtGui import QColor, QPixmap
        from ddm.super_chat_avatar import paint_sc_avatar
        w = self.host(1, '2x2')
        tile = w.wall.tiles[0]
        tile.room['uname'] = '旧墙昵称'
        face = QPixmap(30, 30)
        face.fill(QColor('#f15a38'))
        follow = w.sidebar.items()[0]
        follow.set_uname('关注卡昵称')
        follow.set_room_avatar(face)
        e = self.start_drawing(w)
        self.assertEqual(e.canvas.room_previews['101'][0], '关注卡昵称')
        follow.set_uname('CS-advent')
        self.drop(e, '101', 400, 300)
        painted = []

        def record_avatar(painter, rect, pixmap, name):
            # Only record values: retaining the painter outlives QWidget.grab's paint device.
            painted.append((pixmap.cacheKey() if pixmap is not None else None, name))
            paint_sc_avatar(painter, rect, pixmap, name)

        with patch('ddm.super_chat_avatar.paint_sc_avatar', record_avatar):
            e.canvas.grab(e.canvas.tile_rect(e.panes[0].box).toAlignedRect())
        self.assertIn((face.cacheKey(), 'CS-advent'), painted)
        with patch.object(AnimatedDialog, 'exec', return_value=QDialog.Accepted):
            e.cancel()

    def test_slow_room_does_not_block_other_frame_and_placed_picture_uses_display_size(self):
        from concurrent.futures import Future
        from unittest.mock import Mock
        w = self.host(2, '2x2')
        e = self.start_drawing(w)
        p = e.cards
        self.drop(e, '102', 340, 240)
        e.commit_edit([replace(e.panes[0], box=(0, 0, 1000, 800))], 0)
        pending, ready = Future(), Future()
        ready.set_result(dict(format='bgr0', w=1280, h=720, stride=5120,
                              data=bytes((50, 112, 237, 0)) * (1280*720)))
        p.pending.update({'101': [pending], '102': [ready]})
        with patch.dict(w.players, {t: Mock(state='playing', request_video_frame=Mock(return_value=None))
                                    for t in w.wall.tiles}):
            p.refresh_frame()
        pix = e.canvas.room_previews['102'][1]
        self.assertEqual(p.pending['101'], [pending])
        target = p.target_sizes()['102']
        self.assertGreater(pix.width(), 256)
        expected = QSize(1280, 720).scaled(target.boundedTo(QSize(1280, 720)), Qt.KeepAspectRatio)
        self.assertEqual(pix.size(), expected)
        self.assertGreater(pix.height(), 144)
        self.assertEqual(pix.toImage().pixelColor(10, 10).alpha(), 255)
        with patch.object(AnimatedDialog, 'exec', return_value=QDialog.Accepted):
            e.cancel()
        self.assertFalse(p.pending)

    def test_capture_can_receive_first_frame_while_connecting_and_bounds_the_queue(self):
        from concurrent.futures import Future
        from unittest.mock import Mock
        w = self.host(2, '2x2')
        e = self.start_drawing(w)
        preview = e.cards
        players = {tile: Mock(state='connecting', request_video_frame=Mock(side_effect=Future))
                   for tile in preview.tiles.values()}
        with patch.dict(w.players, players), patch('ddm.free_layout_rooms.monotonic',
                side_effect=[1, 1.01, 1.02, 1.12, 1.22, 1.32]):
            for _ in range(3):
                preview.refresh_frame()
            self.assertEqual([player.request_video_frame.call_count for player in players.values()], [1, 1])
            for player in players.values():
                player.state = 'playing'
            for _ in range(3):
                preview.refresh_frame()
            self.assertEqual(sorted(map(len, preview.pending.values())), [2, 2])
        e.cancel()
        self.assertFalse(preview.pending)

    def test_locked_preview_keeps_the_live_wall_background(self):
        w = self.host(0, '2x2')
        key, _, _ = self.save_design(w, [Pane('画面', 1, (50, 80, 350, 330))])
        self.assertTrue(w.layout_presets.apply(key))
        layer = w.skin_controller.layer
        self.addCleanup(theme.set_skin_active, False)
        theme.set_skin_active(True, True)
        layer.mask = 0
        layer.image = QImage(32, 32, QImage.Format_RGB32)
        layer.image.fill(QColor('#a04c28'))
        layer.show()
        layer.lower()
        APP.processEvents()
        root = w.centralWidget()
        point = w.wall.mapTo(root, w.wall.rect().center())

        def pixel():
            return root.grab(QRect(point, QSize(1, 1))).toImage().pixelColor(0, 0)

        expected = pixel()
        self.assertEqual(expected, QColor('#a04c28'))
        editor = self.start_drawing(w)
        editor.copy_wall.click()
        before = pixel()
        self.assertNotEqual(before, expected)
        editor.preview.click()
        self.assertEqual(pixel(), expected)
        layer.image.fill(QColor('#5c408c'))
        layer.update()
        self.assertEqual(pixel(), QColor('#5c408c'))
        self.assertFalse(editor.cards.isVisible())
        editor.preview.click()
        self.assertEqual(pixel(), before)
        with patch.object(AnimatedDialog, 'exec', return_value=QDialog.Accepted):
            editor.cancel()

    def test_repeated_shrink_removes_overflow_and_finishes_deletion(self):
        from shiboken6 import isValid
        w = self.host(1, '2x2')
        key, _, _ = self.save_design(w, [Pane('画面', 1, (20, 20, 370, 380))])
        wall = w.wall
        retained = wall.tiles[0]
        retired = []
        for _ in range(2):
            retired.extend(wall.tiles[1:])
            last_deletion = QSignalSpy(retired[-1].destroyed)
            self.assertTrue(w.layout_presets.apply(key))
            self.assertEqual(wall.tiles, [retained])
            self.assertTrue(all(t.isHidden() and t.parentWidget() is wall for t in retired if isValid(t)))
            w.window_layout.on_layout_changed('2x2')
        if not last_deletion.count():
            self.assertTrue(last_deletion.wait(3000))
        self.assertTrue(all(not isValid(t) for t in retired))
        self.assertEqual(len(wall.tiles), 4)
        self.assertIs(wall.tiles[0], retained)
        self.assertEqual(retained.room['room_id'], '101')

    def test_switch_sets_live_hit_boxes_before_restacks_and_can_shrink_again(self):
        w = self.host(4, '2x2')
        wall = w.wall
        panes = [Pane('画面', i+1, (i*250, 0, (i+1)*250, 840)) for i in range(4)]
        key, _, _ = self.save_design(w, panes)
        for tile in wall.tiles:
            tile.set_video_active(True)
            tile.set_controls_visible(False)
            tile.setAttribute(Qt.WA_UnderMouse, False)
        self.assertTrue(w.layout_presets.apply(key))
        self.assertTrue(wall._pending_restacks)
        for tile in wall.tiles:
            self.assertEqual(tile.video_danmaku.geometry(), tile.video.geometry())
            self.assertLessEqual(tile.bottom.layout_top + tile.bottom.height(), tile.height())
            self.assertEqual(wall._pane_borders[tile].size(), tile.size())
        key, _, _ = self.save_design(w, panes[:1])
        self.assertTrue(w.layout_presets.apply(key))
        QTest.qWait(360)
        self.assertFalse(wall._pending_restacks)
        self.assertFalse(wall._restack_timer.isActive())
        self.assertEqual(len(wall.tiles), 1)

    def test_locked_and_applied_free_wall_share_the_custom_grid_veil(self):
        w = self.host(0, '2x2')
        key, _, _ = self.save_design(w, [Pane('画面', 1, (20, 20, 370, 380))])
        layer = w.skin_controller.layer
        self.addCleanup(theme.set_skin_active, False)
        theme.set_skin_active(True, True)
        layer.mask = 12
        layer.image = QImage(32, 32, QImage.Format_RGB32)
        layer.image.fill(QColor('#c48157'))
        layer.show()
        layer.lower()
        root = w.centralWidget()

        def pixels():
            APP.processEvents()
            points = (QPoint(2, 2), QPoint(w.wall.width()-3, 4), QPoint(4, w.wall.height()-3))
            return tuple(root.grab(QRect(w.wall.mapTo(root, point), QSize(1, 1)))
                         .toImage().pixelColor(0, 0) for point in points)

        ordinary = pixels()
        w.window_layout.on_layout_changed('custom_grid9')
        custom = pixels()
        self.assertTrue(all(a.lightness() < b.lightness() for a, b in zip(custom, ordinary)))
        w.window_layout.on_layout_changed('2x2')
        editor = self.start_drawing(w)
        editor.preview.click()
        self.assertEqual(pixels(), custom)
        editor.cancel()
        self.assertEqual(pixels(), ordinary)
        w.sidebar.open_layout_picker()
        picker = w.sidebar._picker
        QTest.mouseClick(picker.tabs.buttons[layouts.CUSTOM_GRID_GROUP], Qt.LeftButton)
        card = next(b for b in picker._cards[layouts.CUSTOM_GRID_GROUP] if b.property('layoutId') == key)
        QTest.mouseClick(card, Qt.LeftButton)
        self.assertEqual(w.wall.layout_id, key)
        self.assertEqual(pixels(), custom)

    def test_original_wall_has_pip_chrome_on_hover_and_keyboard_focus(self):
        from ddm.pip_window import PictureInPictureButton
        w = self.host(2, '2x2')
        e = self.start_drawing(w)
        preview = e.cards
        self.assertIsInstance(preview.use_layout, PictureInPictureButton)
        self.assertEqual(preview.use_layout.kind, 'apply_layout')
        self.assertIsInstance(preview.dismiss, PictureInPictureButton)
        self.assertEqual(preview.map.geometry(), preview.rect())
        self.assertEqual(preview.use_layout.accessibleName(), '沿用原墙排布')
        e.canvas.setFocus()
        QApplication.sendEvent(preview, QEvent(QEvent.Leave))
        self.assertTrue(preview.use_layout.isHidden() and preview.dismiss.isHidden())
        crop = preview.geometry()
        idle = e.canvas.grab(crop).toImage()
        e.show_wall.click()
        behind = e.canvas.grab(crop).toImage()
        self.assertEqual(idle.pixelColor(0, 0), behind.pixelColor(0, 0))
        self.assertNotEqual(idle.pixelColor(idle.width()//2, idle.height()//2),
                            behind.pixelColor(behind.width()//2, behind.height()//2))
        e.show_wall.click()
        pt = preview.rect().center()
        QApplication.sendEvent(preview, QEnterEvent(QPointF(pt), QPointF(pt), QPointF(preview.mapToGlobal(pt))))
        for button in (preview.use_layout, preview.dismiss):
            self.assertTrue(button.isVisible())
            self.assertTrue(preview.rect().contains(button.geometry()))
            self.assertEqual(button.width(), 24)
        self.assertNotEqual(e.canvas.grab(crop).toImage(), idle)
        self.assertEqual(preview.map.geometry(), preview.rect())
        QTest.mouseClick(preview.use_layout, Qt.LeftButton)
        self.assertEqual(len(e.panes), 4)
        e.undo_button.click()
        QTest.mouseClick(preview.dismiss, Qt.LeftButton)
        self.assertTrue(preview.isHidden())
        self.assertFalse(e.show_wall.isChecked())
        e.show_wall.click()
        QApplication.sendEvent(preview, QEvent(QEvent.Leave))
        preview.setFocus(Qt.TabFocusReason)
        APP.processEvents()
        self.assertTrue(preview.use_layout.isVisible())
        e.canvas.setFocus()
        QApplication.sendEvent(preview, QEvent(QEvent.Leave))
        self.assertTrue(preview.use_layout.isHidden())
        e.cancel()

    def open_drawing_draft(self, host):
        host.sidebar.open_layout_picker()
        picker = host.sidebar._picker
        picker.set_group(layouts.CUSTOM_GRID_GROUP)
        card = next(card for card in picker._cards[picker.group()] if card.property('layoutId') == DRAFT_CARD)
        first_drawn = picker._drawn_grid.itemAtPosition(0, 0)
        self.assertIs(first_drawn.widget(), card)
        QTest.mouseClick(card, Qt.LeftButton)
        APP.processEvents()
        editor = host.plugins._workspace_pages.active[1]
        self.assertTrue(editor.drawing_draft)
        return editor

    def test_draft_resumes_on_the_playing_wall_and_each_save_creates_a_new_preset(self):
        host = self.host(2, '2x2')
        left = Pane('画面', 1, (0, 0, 600, 850))
        right = Pane('画面', 2, (600, 0, 1000, 550))
        chat = Pane('弹幕', 1, (600, 550, 1000, 1000), 2)
        panes = [left, right, chat]
        compact = [replace(p, box=box) for p, box in zip(panes, ((0, 0, 580, 900),
                   (580, 0, 1000, 600), (580, 600, 1000, 1000)))]
        portrait = [replace(left, box=(0, 0, 1000, 720))]
        _, _, old_file = self.save_design(host, panes)
        old_contents = old_file.read_bytes()
        saved = DrawingDraft('接着画', {'横屏': panes, '竖屏': portrait}, set(), {},
                             {'横屏': compact}, {'横屏': 1.7},
                             {'横屏': {1: '999', 2: '102'}, '竖屏': {1: '102'}}, '横屏', False)
        saved.save(self.directory)

        first, second = host.wall.tiles[:2]
        players = {first: Mock(), second: Mock()}
        host.players.update(players)
        host.start_tile.reset_mock()
        editor = self.open_drawing_draft(host)
        self.assertIsNotNone(editor.live)
        self.assertTrue(host.wall.isVisible())
        self.assertEqual(editor.name.text(), '接着画')
        self.assertEqual(host.wall.free_page.panes, tuple(panes))
        self.assertEqual(host.wall.free_page.collapsed.apply(panes), compact)
        self.assertEqual(host.wall.tiles, [first, second])
        self.assertEqual(host.players, players)
        host.start_tile.assert_not_called()
        panel = host.wall.pane_danmaku.rendered()[0]
        self.assertTrue(panel.isVisibleTo(host.wall))
        self.assertIs(host.wall.pane_danmaku.target(panel), second)
        self.assertIs(second, host.wall.tiles[1])
        self.assertTrue(second.isVisibleTo(host.wall))

        for count in (2, 3):
            editor.save_button.click()
            self.assertIs(host.plugins._workspace_pages.active[1], editor)
            self.assertEqual(len(list(self.directory.glob('*.json'))), count)
            self.assertEqual(old_file.read_bytes(), old_contents)
            self.assertEqual(host.players, players)
        editor.cancel()
        self.assertIsNone(host.plugins._workspace_pages.active)
        self.assertTrue(panel.isVisibleTo(host.wall))
        self.assertIs(host.wall.pane_danmaku.target(panel), second)
        persisted = DrawingDraft.load(self.directory)
        self.assertEqual(persisted.pages, {'横屏': panes, '竖屏': portrait})
        self.assertEqual(persisted.placements, {'横屏': {1: '101', 2: '102'}, '竖屏': {1: '102'}})
        reopened = self.open_drawing_draft(host)
        self.assertIs(host.wall.pane_danmaku.rendered()[0], panel)
        self.assertEqual(host.players, players)
        reopened.cancel()

    def test_smaller_draft_uses_current_layout_and_preserves_all_playing_rooms(self):
        host = self.host(2, '2x2')
        _, panes = capture_wall(host.wall)
        page = [Pane('画面', 1, (10, 10, 510, 610))]
        saved = DrawingDraft('继续绘制', {'横屏': page, '竖屏': []}, set(), {}, {}, {},
                             {'横屏': {1: '777'}, '竖屏': {}}, '横屏', False)
        saved.save(self.directory)
        tiles = tuple(host.wall.tiles[:2])
        players = {tile: Mock() for tile in tiles}
        host.players.update(players)
        host.start_tile.reset_mock()
        editor = self.open_drawing_draft(host)
        self.assertEqual(host.wall.free_page.panes, tuple(panes))
        self.assertEqual(tuple(host.wall.tiles[:2]), tiles)
        self.assertEqual(host.players, players)
        host.start_tile.assert_not_called()
        self.assertTrue(host.wall.isVisible())
        editor.cancel()

    def test_first_draft_keeps_the_current_danmaku_panel_and_video_overlay_receiving(self):
        from selfcheck_video_danmaku import Client, Snapshot

        host = self.host(1, 'dm_main3')
        original = host.wall.pane_danmaku.rendered()[0]
        source = host.wall.pane_danmaku.target(original)
        self.assertIsNotNone(source)
        with patch('ddm.app.DanmakuClient', Client), patch('ddm.app.SuperChatSnapshot', Snapshot), \
                patch('ddm.app.bili._cookies', return_value={}), \
                patch.object(host, 'sync_danmaku', wraps=host.danmaku_lifecycle.sync_danmaku):
            host.sync_danmaku()
            client = host._danmaku_clients['101']
            client.message.emit(dict(text='进入绘制前'))
            editor = self.open_drawing_draft(host)
            self.assertTrue(host.wall.isVisible())
            panel, = host.wall.pane_danmaku.rendered()
            self.assertIs(panel, original)
            self.assertTrue(panel.isVisibleTo(host.wall))
            self.assertIs(host.wall.pane_danmaku.target(panel), source)
            self.assertIs(host._danmaku_clients['101'], client)
            source._set_video_danmaku_independent(True)
            with patch.object(source.video_danmaku, 'add_event', wraps=source.video_danmaku.add_event) as overlay:
                client.message.emit(dict(text='绘制过程中'))
                self.assertEqual(overlay.call_args.args[0]['text'], '绘制过程中')
            self.assertEqual([event['text'] for event in panel._blocks[-2:]], ['进入绘制前', '绘制过程中'])
            editor.cancel()

    def test_live_session_reopens_with_folded_drawer_and_exits_without_overwriting(self):
        from ddm.app import MainWindow
        host = self.host(2, '2x2')
        editor = self.open_live_tools(host)
        editor.position_lock.click()
        editor.drawer.finish_drag(0)
        self.assertFalse(editor.drawer.toggle.isChecked())
        self.assertTrue(host.wall._border_interaction.drawing_active)
        host.sidebar.open_layout_picker()
        host.sidebar._picker.close()
        APP.processEvents()
        self.assertIs(host.plugins._workspace_pages.active[1], editor)
        page = host.wall.free_page
        key = host.wall.layout_id
        self.assertTrue(host.close())
        state = host.current_state()
        self.assertEqual(state['ui']['drawing_session']['layout'], key)
        rooms = [dict(room_id=str(i + 101), live=True) for i in range(2)]
        restored = MainWindow(rooms, rooms, state=state)
        restored.layout_presets.free.directory = self.directory
        self.addCleanup(self.fixture.close_window, restored)
        restored.move(-10000, -10000)
        restored.show()
        APP.processEvents()
        tools = restored.plugins._workspace_pages.active[1]
        self.assertTrue(restored.wall._border_interaction.drawing_active)
        self.assertEqual(restored.wall.free_page, page)
        self.assertFalse(tools.drawer.toggle.isChecked())
        self.assertFalse(tools.canvas.tool)
        tools.cancel()
        APP.processEvents()
        self.assertFalse(restored.current_state()['ui']['drawing_session'])
        self.assertFalse(restored.wall._border_interaction.drawing_active)
        self.assertEqual(restored.wall.free_page, page)
        self.assertEqual(list(self.directory.glob('*.json')), [])

    def test_exit_application_preserves_the_edit_and_its_room(self):
        host = self.host(1, '2x2')
        editor = self.open_drawing_draft(host)
        panes = list(host.wall.free_page.panes)
        panes[0] = replace(panes[0], box=(10, 10, 400, 400))
        editor.commit_edit(panes, 0)
        self.assertEqual(host.wall.free_page.panes, tuple(panes))
        self.assertTrue(host.close())
        saved = DrawingDraft.load(self.directory)
        self.assertEqual(saved.pages['横屏'], panes)
        self.assertEqual(saved.placements['横屏'], {1: '101'})
        self.assertFalse(list(self.directory.glob('*.json')))
        reopened = self.open_drawing_draft(self.host(1, '2x2'))
        self.assertEqual(reopened.panes, tuple(panes))
        reopened.cancel()

    def test_handle_double_click_reaches_the_full_endpoint_then_collapses(self):
        for direction, size in (('landscape', (1280, 1000)), ('portrait', (550, 1000))):
            with self.subTest(direction=direction), patch('ddm.motion.enabled', return_value=False):
                host = self.host(0, '2x2' if direction == 'landscape' else 'portrait_main4')
                host.resize(*size)
                host._build_arrangement(direction)
                editor = self.open_drawing_draft(host)
                drawer, handle = editor.drawer, editor.drawer.toggle
                APP.processEvents()
                standard = drawer.open_extent()
                self.assertEqual(drawer.extent(), standard)
                for expanded in (True, False, True):
                    QTest.mouseClick(handle, Qt.LeftButton)
                    self.assertEqual(drawer.body.isVisible(), handle.isChecked())
                    QTest.mouseDClick(handle, Qt.LeftButton)
                    QTest.mouseRelease(handle, Qt.LeftButton)
                    APP.processEvents()
                    self.assertFalse(handle.single_click.isActive())
                    self.assertEqual(drawer.body.isVisible(), expanded)
                    if expanded:
                        self.assertGreater(drawer.extent(), standard)
                        self.assertEqual(drawer.extent(), drawer.full_extent())
                    else:
                        self.assertEqual(drawer.extent(), 0)
                        self.assertTrue(handle.isVisible())
                QTest.mouseClick(handle, Qt.LeftButton)
                QTest.qWait(QApplication.doubleClickInterval() + 50)
                self.assertFalse(drawer.body.isVisible())
                editor.cancel()

    def test_drawing_drawer_double_click_reaches_both_endpoints_from_each_preset_entry(self):
        for direction, size in (('landscape', (1280, 1000)), ('portrait', (550, 1000))):
            for entry in ('new', 'edit', 'live'):
                with self.subTest(direction=direction, entry=entry), patch('ddm.motion.enabled', return_value=False):
                    w = self.host(0, '2x2' if direction == 'landscape' else 'portrait_main4')
                    w.resize(*size)
                    w._build_arrangement(direction)
                    if entry == 'new':
                        editor = self.start_drawing(w)
                    else:
                        panes = [Pane('画面', 1, (0, 0, 600, 850))]
                        land, port, _ = self.save_design(w, panes, panes)
                        key = land if direction == 'landscape' else port
                        if entry == 'live':
                            self.assertTrue(w.layout_presets.apply(key))
                            editor = self.open_live_tools(w)
                        else:
                            w.sidebar.open_layout_picker()
                            w.sidebar._picker._open_free_layout(key=key)
                            editor = w.plugins._workspace_pages.active[1]
                    drawer, handle = editor.drawer, editor.drawer.toggle
                    QTest.qWait(20)
                    standard = drawer.extent()
                    full = None
                    for expanded in (True, False, True):
                        self.assertIs(w.childAt(handle.mapTo(w, handle.rect().center())), handle)
                        QTest.mouseClick(handle, Qt.LeftButton)
                        QTest.mouseDClick(handle, Qt.LeftButton)
                        QTest.mouseRelease(handle, Qt.LeftButton)
                        QTest.qWait(20)
                        self.assertEqual(drawer.body.isVisible(), expanded)
                        if expanded:
                            self.assertGreater(drawer.extent(), standard)
                            self.assertEqual(drawer.extent(), drawer.full_extent())
                            if full is None:
                                full = drawer.extent()
                            self.assertEqual(drawer.extent(), full)
                        else:
                            self.assertEqual(drawer.extent(), 0)
                    editor.cancel()

    def test_two_clicks_on_the_drawer_handle_expand_and_collapse_while_editing_a_pane(self):
        w = self.host(0, '2x2')
        w.resize(1500, 1000)
        panes = [Pane('画面', 1, (0, 0, 660, 660)), Pane('画面', 2, (670, 0, 1000, 660))]
        key, _, _ = self.save_design(w, panes)
        w.sidebar.open_layout_picker()
        with patch('ddm.motion.enabled', return_value=True):
            w.sidebar._picker._open_free_layout(key=key)
        editor = w.plugins._workspace_pages.active[1]
        drawer, handle = editor.drawer, editor.drawer.toggle
        self.assertEqual(drawer.extent(), drawer.open_extent())
        window = w.windowHandle()
        QTest.qWait(20)
        selected = editor.canvas.tile_rect(panes[0].box).center().toPoint()
        QTest.mouseClick(window, Qt.LeftButton, pos=editor.canvas.mapTo(w, selected))
        self.assertEqual(editor.canvas.indices, {0})
        standard = drawer.extent()

        for expanded in (True, False, True):
            first = handle.rect().center()
            second = first + QPoint(APP.styleHints().mouseDoubleClickDistance() + 2, 0)
            with patch('ddm.motion.enabled', return_value=True):
                for point in (first, second):
                    pos = handle.mapTo(w, point)
                    self.assertIs(w.childAt(pos), handle)
                    QTest.mouseClick(window, Qt.LeftButton, pos=pos)
            self.assertFalse(handle.single_click.isActive())
            self.assertEqual(drawer.body.isVisible(), expanded)
            if expanded:
                self.assertGreater(drawer.extent(), standard)
                self.assertEqual(drawer.extent(), drawer.full_extent())
            else:
                self.assertEqual(drawer.extent(), 0)
            APP.processEvents()
            self.assertEqual(editor.canvas.indices, {0})
        editor.cancel()

    def test_drawer_slide_reverses_without_jumping(self):
        w = self.host(0, '2x2')
        with patch('ddm.motion.enabled', return_value=True):
            editor = self.start_drawing(w)
            drawer = editor.drawer
            drawer.slide.setCurrentTime(drawer.slide.duration())
            full = drawer.body.height()
            drawer.toggle.click()
            drawer.slide.setCurrentTime(drawer.slide.duration() // 3)
            middle = drawer.body.height()
            self.assertTrue(0 < middle < full, (middle, full))
            drawer.toggle.click()
            self.assertEqual(drawer.body.height(), middle)
            drawer.slide.setCurrentTime(drawer.slide.duration())
            self.assertEqual(drawer.body.height(), full)
            drawer.toggle.click()
            drawer.slide.setCurrentTime(drawer.slide.duration())
            self.assertTrue(drawer.body.isHidden())
            self.assertTrue(drawer.toggle.isVisible())
            editor.cancel()

    def test_drawer_scroll_stays_clear_of_commands_throughout_slide(self):
        w = self.host(1, '2x2')
        with patch('ddm.motion.enabled', return_value=True):
            editor = self.start_drawing(w)
            drawer = editor.drawer
            drawer.slide.setCurrentTime(drawer.slide.duration())
            self.drop(editor, '101', 200, 200)
            drawer.scroll.ensureWidgetVisible(editor.style_hint)
            for _ in range(2):
                drawer.toggle.click()
                for percentage in (10, 45, 70, 100):
                    drawer.slide.setCurrentTime(drawer.slide.duration() * percentage // 100)
                    APP.processEvents()
                    viewport = drawer.scroll.viewport()
                    contents = QRect(viewport.mapTo(drawer.body, QPoint()), viewport.size())
                    footer_y = editor.save_button.mapTo(drawer.body, QPoint()).y()
                    for button in (editor.duplicate, editor.delete, editor.undo_button, editor.preview):
                        bounds = QRect(button.mapTo(drawer.body, QPoint()), button.size())
                        self.assertFalse(contents.intersected(drawer.body.rect()).intersects(bounds),
                                         (percentage, contents, bounds))
                        self.assertLess(bounds.bottom(), footer_y)

    def test_canvas_resize_keeps_drawing_after_room_drop_and_seamless_changes(self):
        w = self.host(1, '2x2')
        w.wall.set_seamless(True)
        editor = self.start_drawing(w)
        canvas = editor.canvas
        self.drop(editor, '101', 180, 180)
        editor.layout_variant.setValue('collapsed')
        editor.commit_edit([Pane('画面', 1, (0, 0, 270, 300))], 0)
        editor.drawer.scroll.ensureWidgetVisible(editor.add_video)
        APP.processEvents()
        for enabled in (True, False, True):
            button = w.childAt(editor.add_video.mapTo(w, editor.add_video.rect().center()))
            self.assertIs(button, editor.add_video)
            QTest.mouseClick(button, Qt.LeftButton)
            self.assertEqual(button.isChecked(), enabled)
            self.assertEqual(canvas.tool is not None, enabled)
        for index, enabled in enumerate((True, False, True)):
            w.wall.set_seamless(enabled)
            left = 380 + index * 180
            start = canvas.tile_rect((left, 150, left, 150)).topLeft().toPoint()
            self.assertIs(w.childAt(canvas.mapTo(w, start)), canvas)
            QTest.mousePress(canvas, Qt.LeftButton, pos=start)
            QTest.mouseMove(canvas, start + QPoint(20, 15))
            w.resize(w.width()+24, w.height()+12)
            APP.processEvents()
            self.assertTrue(editor.add_video.isChecked())
            end = canvas.tile_rect((left+120, 450, left+120, 450)).topLeft().toPoint()
            QTest.mouseRelease(canvas, Qt.LeftButton, pos=end)
            self.assertEqual(len(editor.panes), index+2)
        self.assertEqual(editor.placements[editor.direction], {1: '101'})

    def test_canvas_claims_drawing_shortcuts_inside_the_host(self):
        w = self.host(1, '2x2')
        e = self.start_drawing(w)
        e.add_chat.click()
        c = e.canvas
        for key, mods in ((Qt.Key_Escape, Qt.NoModifier), (Qt.Key_G, Qt.ControlModifier),
                          (Qt.Key_G, Qt.ControlModifier | Qt.ShiftModifier)):
            override = QKeyEvent(QEvent.ShortcutOverride, key, mods)
            override.ignore()
            QApplication.sendEvent(c, override)
            self.assertTrue(override.isAccepted())
        QTest.keyClick(c, Qt.Key_Escape)
        self.assertIsNone(c.tool)
        self.assertFalse(e.add_chat.isChecked())
        e.cancel()

    def test_default_ungroup_shortcut_after_clicking_group(self):
        w = self.host(0, '2x2')
        e = self.start_drawing(w)
        c = e.canvas
        panes = [Pane('画面', 1, (0, 0, 200, 200)), Pane('画面', 2, (250, 0, 450, 200))]
        QTest.keyClick(c, Qt.Key_Escape)
        e.commit_edit(panes, 0)
        QTest.mouseClick(c, Qt.LeftButton, Qt.ControlModifier,
                         c.tile_rect(panes[1].box).center().toPoint())
        self.assertEqual(c.indices, {0, 1})
        if not e.drawer.toggle.isChecked():
            e.drawer.toggle.click()
        e.drawer.slide.setCurrentTime(e.drawer.slide.duration())
        e.drawer.scroll.ensureWidgetVisible(e.group_button)
        self.assertTrue(e.group_button.isVisible())
        QTest.mouseClick(e.group_button, Qt.LeftButton)
        self.assertEqual([pane.group for pane in e.panes], [1, 1])
        QTest.keyClick(APP.focusWidget(), Qt.Key_G, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertEqual(e.panes, panes)
        self.assertEqual(c.indices, {0, 1})
        self.assertIs(APP.focusWidget(), c)
        QTest.keyClick(APP.focusWidget(), Qt.Key_G, Qt.ControlModifier)
        self.assertEqual([pane.group for pane in e.panes], [1, 1])
        QTest.mouseClick(e.ungroup, Qt.LeftButton)
        self.assertEqual(e.panes, panes)
        self.assertIs(APP.focusWidget(), c)
        e.commit_edit([], -1)
        e.cancel()

    def test_drawing_shortcuts_refresh_and_stay_on_the_canvas(self):
        w = self.host(1, '2x2')
        e = self.start_drawing(w)
        c = e.canvas
        w.shortcuts = {**w.shortcuts, 'drawing_delete': '', 'drawing_delete_alt': 'Ctrl+K',
                       'drawing_group': 'Ctrl+J', 'drawing_ungroup': 'Ctrl+U',
                       'drawing_cancel': 'Ctrl+E'}
        w._refresh_shortcuts()
        window_keys = {shortcut.key().toString() for shortcut in w._window_shortcuts}
        self.assertTrue(window_keys.isdisjoint({'Ctrl+K', 'Ctrl+J', 'Ctrl+U', 'Ctrl+E'}))
        self.assertIn('Ctrl+K', e.delete.toolTip())
        self.assertIn('Ctrl+J', e.group_button.toolTip())
        e.add_chat.click()
        QTest.keyClick(c, Qt.Key_Escape)
        self.assertIsNotNone(c.tool)
        QTest.keyClick(c, Qt.Key_E, Qt.ControlModifier)
        self.assertIsNone(c.tool)
        panes = [Pane('画面', 1, (0, 0, 200, 200)), Pane('画面', 2, (250, 0, 450, 200))]
        e.commit_edit(panes, 0, indices={0, 1})
        QTest.keyClick(c, Qt.Key_Backspace)
        self.assertEqual(e.panes, panes)
        QTest.keyClick(c, Qt.Key_J, Qt.ControlModifier)
        self.assertEqual([p.group for p in e.panes], [1, 1])
        QTest.keyClick(c, Qt.Key_U, Qt.ControlModifier)
        self.assertEqual(e.panes, panes)
        w.shortcuts = {**w.shortcuts, 'screenshot': 'Ctrl+K'}
        w._refresh_shortcuts()
        with patch.object(w, '_handle_shortcut', wraps=w._handle_shortcut) as window_handler:
            QTest.keyClick(c, Qt.Key_K, Qt.ControlModifier)
        self.assertEqual(e.panes, [])
        self.assertNotIn(('Ctrl+K',), [call.args for call in window_handler.call_args_list])
        e.cancel()

    def test_follow_drag_starts_temporary_playback_and_saves_only_geometry(self):
        w = self.host(0, '2x2')
        editor = self.start_drawing(w)
        w.sidebar.add_room(dict(room_id='555', uname='新关注', live=True))
        item = w.sidebar.items()[0]
        canvas = editor.canvas
        editor.ratio.buttons['1:1'].click()
        pos = QPoint(40, 18)
        with patch('ddm.sidebar_drag.widget_at', return_value=canvas), patch(
                'ddm.free_layout_stream.StreamResolver.start', autospec=True) as start_preview:
            QTest.mousePress(item, Qt.LeftButton, pos=QPoint(4, 4))
            QApplication.sendEvent(item, QMouseEvent(QEvent.MouseMove, QPointF(pos),
                QPointF(item.mapToGlobal(pos)), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
            session = w.sidebar.drag_session
            self.assertTrue(session.active)
            session.position = canvas.mapToGlobal(canvas.frame().center().toPoint())
            self.assertTrue(session.finish())
        self.assertEqual(canvas.placements, {1: '555'})
        stream = editor.cards.streams['555']
        worker = stream.resolver
        start_preview.assert_called_once()
        self.assertIn(worker, w._resolvers_running)
        self.assertEqual(canvas.room_status['555'], '正在连接…')
        with patch('ddm.free_layout_stream.TilePlayer') as player:
            worker.resolved.emit('555', 'sample-url', 250, 'web', [])
            player.assert_called_once_with(stream.surface, stream, silent=True)
            player.return_value.play.assert_called_once_with('sample-url', 'web', headers={}, options=('audio=no',))
        rect = canvas.tile_rect(editor.panes[0].box)
        self.assertAlmostEqual(rect.width()/rect.height(), 16/9, delta=.012)
        self.assertIn('暂无直播尺寸', editor.hint.text())
        w.start_tile.assert_not_called()
        editor.save_button.click()
        self.assertNotIn('555', editor.path.read_text(encoding='utf-8'))
        self.assertTrue(stream.closed)
        self.assertTrue(worker.is_cancelled())
        player.return_value.release.assert_called_once()
        worker.finished.emit()
        picker = w.sidebar._picker
        key, = w.layout_presets.free.available()
        picker._choose(key)
        tile, = w.wall.tiles
        self.assertEqual(tile.room['uname'], '新关注')
        w.start_tile.assert_called_once_with(tile)

    def test_wall_drawer_remembers_drawing_options_outside_the_preset(self):
        w = self.host(0, '2x2')
        editor = self.start_drawing(w)
        from ddm.ui import ToggleSwitch
        for control in (editor.aspect_lock, editor.grid_switch, editor.show_wall, editor.snap, editor.grid_snap):
            self.assertIsInstance(control, ToggleSwitch)
            self.assertTrue(editor.drawer.isAncestorOf(control))
        for command in (editor.duplicate, editor.delete, editor.undo_button, editor.preview):
            self.assertTrue(editor.drawer.actions.isAncestorOf(command))
            self.assertFalse(editor.drawer.scroll.isAncestorOf(command))
        for button in (editor.add_video, editor.add_chat, editor.duplicate, editor.delete,
                       editor.undo_button, editor.preview, editor.drawer.toggle):
            self.assertFalse(button.text())
            self.assertTrue(button.accessibleName())
            self.assertTrue(button.toolTip())
        parent = editor.ratio.parentWidget()
        buttons = list(editor.ratio.buttons.values())
        self.assertEqual([button.text() for button in buttons], ['自由', '16:9', '9:16', '4:3', '1:1'])
        self.assertEqual([button.y() for button in buttons[:3]], [buttons[0].y()]*3)
        self.assertEqual(buttons[3].y(), buttons[4].y())
        self.assertGreater(buttons[3].y(), buttons[0].geometry().bottom())
        for button in buttons:
            self.assertFalse(button.icon().isNull())
            self.assertTrue(parent.rect().contains(button.mapTo(parent, button.rect().center())))
            self.assertGreaterEqual(button.width()-8, button.fontMetrics().horizontalAdvance(button.text()))
            QTest.mouseClick(button, Qt.LeftButton)
            self.assertEqual([b for b in buttons if b.isChecked()], [button])
        saved = editor.saved
        QTest.mouseClick(editor.aspect_lock, Qt.LeftButton)
        QTest.mouseClick(editor.grid_switch, Qt.LeftButton)
        editor.grid_options.presets.setCurrentIndex(3)
        editor.grid_snap.setChecked(True)
        QTest.mouseClick(editor.views.buttons['竖屏'], Qt.LeftButton)
        self.assertEqual(editor.direction, '竖屏')
        self.assertFalse(editor.canvas.show_grid)
        editor.grid_options.presets.setCurrentIndex(1)
        self.assertEqual(encode(editor.name.text(), editor.pages), saved)
        settings = json.loads(json.dumps(w.current_state()['settings']))
        self.assertFalse(settings['free_layout_show_grid'])
        self.assertTrue(settings['free_layout_aspect_locked'])
        self.assertTrue(settings['free_layout_snap_grid'])
        self.assertEqual(settings['free_layout_grid_specs'], {'横屏': [4, 4], '竖屏': [2, 2]})
        editor.cancel()
        w.settings.update(settings)
        editor = self.start_drawing(w)
        self.assertFalse(editor.grid_switch.isChecked())
        self.assertFalse(editor.canvas.show_grid)
        self.assertTrue(editor.aspect_lock.isChecked())
        self.assertTrue(editor.canvas.aspect_locked)
        self.assertTrue(editor.canvas.snap)
        self.assertTrue(editor.canvas.snap_grid)
        self.assertEqual(editor.canvas.grid_spec, (4, 4))
        editor.views.setValue('竖屏')
        self.assertEqual(editor.canvas.grid_spec, (2, 2))
        editor.cancel()

    def test_measured_aspect_for_followed_and_temporary_rooms(self):
        w = self.host(3, '2x2')
        w.sidebar.remove_room(w.sidebar.rooms()[-1])
        editor = self.start_drawing(w)
        self.assertIn('103', editor.cards.rooms.values())
        self.assertTrue(editor.cards.isVisible())
        editor.ratio.buttons['4:3'].click()
        for direction in ('横屏', '竖屏'):
            if direction == '竖屏':
                w.resize(600, 1000)
            w._build_arrangement('portrait' if direction == '竖屏' else 'landscape')
            QTest.qWait(editor.drawer.slide.duration() + 80)
            sizes = []
            for tile, dims, point in zip(w.wall.tiles, ((1920, 1080), (1280, 720), (1920, 1080)),
                                         ((180, 180), (600, 180), (800, 680))):
                rid = tile.room['room_id']
                params = dict(dw=dims[0], dh=dims[1], rotate=90 if rid == '103' else 0)
                player = SimpleNamespace(_prop=lambda key: params)
                with patch.dict(w.players, {tile: player}):
                    self.drop(editor, rid, *point)
                rect = editor.canvas.tile_rect(editor.panes[-1].box)
                aspect = 9/16 if rid == '103' else 16/9
                frame = editor.canvas.frame()
                self.assertAlmostEqual(rect.width(), rect.height()*aspect,
                                       delta=(frame.width() + aspect*frame.height())/1000)
                sizes.append(rect.size())
            self.assertEqual(sizes[0], sizes[1])
            before = list(editor.panes)
            self.drop(editor, '103', 180, 180)
            self.assertEqual(before, editor.panes)
            self.assertEqual(editor.canvas.placements, {1: '103', 2: '102'})
        editor.preview.click()
        mime = QMimeData()
        mime.setData(ROOM_MIME, b'101')
        event = QDragEnterEvent(QPoint(2, 2), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(editor.canvas, event)
        self.assertFalse(event.isAccepted())
        with patch.object(AnimatedDialog, 'exec', return_value=QDialog.Accepted):
            editor.cancel()

    def test_refused_recording_change_keeps_wall_and_draft(self):
        w = self.host(2, '2x2')
        editor = self.start_drawing(w)
        self.drop(editor, '102', 500, 500)
        editor.save_button.click()
        key, = w.layout_presets.free.available()
        taken = list(w.wall.tiles)
        picker = w.sidebar._picker
        card = next(c for c in picker._cards[picker.group()] if c.property('layoutId') == key)
        with patch.dict(w._pending_capture, {taken[0]: True}), patch.object(QMessageBox, 'question', return_value=QMessageBox.No):
            QTest.mouseClick(card, Qt.LeftButton)
        self.assertEqual(w.wall.layout_id, '2x2')
        self.assertEqual(w.wall.tiles, taken)
        self.assertNotIn(key, w.layout_presets.free.applied)
        self.assertIn(key, picker._drawing)
        QTest.mouseClick(card, Qt.LeftButton)
        self.assertEqual(w.wall.tiles, [taken[1]])

    def test_saved_empty_slots_and_changed_wall(self):
        w = self.host(2, '2x2')
        for change_first in (True, False):
            editor = self.start_drawing(w)
            w._build_arrangement('portrait')
            editor.add_video.click()
            QTest.mouseClick(editor.canvas, Qt.LeftButton, pos=editor.canvas.frame().center().toPoint())
            w._build_arrangement('landscape')
            editor.add_video.click()
            QTest.mouseClick(editor.canvas, Qt.LeftButton, pos=editor.canvas.frame().center().toPoint())
            editor.name.setText('留空')
            editor.save_button.click()
            key = 'free:' + editor.path.stem + ':landscape'
            if change_first:
                # New live content after saving takes precedence over transient assignments.
                w.wall.tiles[0].set_room(dict(room_id='998', uname='新房间', live=True))
            picker = w.sidebar._picker
            QTest.mouseClick(next(c for c in picker._cards[picker.group()] if c.property('layoutId') == key), Qt.LeftButton)
            self.assertEqual(str(w.wall.tiles[0].room.get('room_id') or ''), '998' if change_first else '')
            self.assertIn(key.replace('landscape', 'portrait'), w.layout_presets.free.applied)
            w.sidebar._picker.close()

    def test_smaller_preset_keeps_visible_main_then_top_video_instead_of_slot_numbers(self):
        host = self.host(4, '2x2')
        key, _, _ = self.save_design(host, [
            Pane('画面', 1, (650, 660, 1000, 1000)),
            Pane('画面', 2, (650, 0, 1000, 330)),
            Pane('画面', 3, (650, 330, 1000, 660)),
            Pane('画面', 4, (0, 0, 650, 1000)),
        ])
        self.assertTrue(host.layout_presets.apply(key))
        first, second, third, main = host.wall.tiles
        host._on_layout_changed('1x2')
        self.assertEqual(host.wall.tiles, [main, second])

    def test_saved_menu_applies_sixteen_players_and_linked_chat(self):
        w = self.host(16, '4x4')
        wall = w.wall
        tiles = list(wall.tiles)
        handles = [int(t.video.winId()) for t in tiles]
        video = [Pane('画面', 2*i+1, (i%4*200, i//4*250, (i%4+1)*200, (i//4+1)*250))
                 for i in range(16)]
        other = [Pane('弹幕', 1, (800, 0, 1000, 1000), video[10].number),
                 Pane('弹幕', 3, (0, 0, 160, 160), video[0].number, True)]
        key, _, _ = self.save_design(w, list(reversed(video)) + other)
        w.sidebar.open_layout_picker()
        picker = w.sidebar._picker
        QTest.mouseClick(picker.tabs.buttons[layouts.CUSTOM_GRID_GROUP], Qt.LeftButton)
        APP.processEvents()
        self.assertEqual(picker.card_ids(), ['custom_grid9', 'custom_grid16', layouts.ASPECT_GRID, DRAFT_CARD, key])
        QTest.mouseClick(picker._cards[picker.group()][-1], Qt.LeftButton)
        self.assertFalse(picker.isVisible())
        self.assertEqual(wall.layout_id, key)
        self.assertEqual(wall.tiles, tiles)
        self.assertEqual([int(t.video.winId()) for t in tiles], handles)
        panes = wall.pane_danmaku
        self.assertEqual(panes.bindings(), {16: tiles[10], 17: tiles[0]})
        self.assertEqual(panes.target(panes.panels[16]), tiles[10])
        self.assertTrue(all(p.isVisibleTo(wall) for p in panes.rendered()))
        self.assertEqual(capture_wall(wall), ('横屏', video + other))
        self.assertEqual(panes.panels[17].geometry(), wall.free_page.geometry(wall._corner_area(), False)[17])
        self.assertEqual(wall.free_overlay_region.boundingRect(), panes.panels[17].geometry())
        wall.set_fullscreen_tile(tiles[0])
        self.assertTrue(wall.free_overlay_region.isEmpty())
        wall.set_fullscreen_tile(None)
        self.assertEqual(wall.free_overlay_region.boundingRect(), panes.panels[17].geometry())
        panes.request(16, tiles[1])
        self.assertIs(panes.target(panes.panels[16]), tiles[1])
        panel = panes.panels[16]
        panes.toggle_floating(panel)
        placeholder = panes.wall_widget(panel)
        self.assertIn(placeholder, wall._pane_borders)
        self.assertNotIn(panel, wall._pane_borders)
        panes.return_floating(panel)
        self.assertNotIn(placeholder, wall._pane_borders)
        self.assertIs(panes.target(panel), tiles[1])
        w.layout_presets.select_builtin('4x4')
        self.assertFalse(panes.rendered())
        self.assertTrue(w.layout_presets.apply(key))
        self.assertIs(panes.target(panes.panels[16]), tiles[10])
        self.assertEqual([int(t.video.winId()) for t in tiles], handles)

    def test_window_drag_coalesces_geometry_and_commits_the_final_size(self):
        w = self.host(2, '2x2')
        key, _, _ = self.save_design(w, demo()['横屏'])
        w.layout_presets.apply(key)
        wall = w.wall
        old = [tile.geometry() for tile in wall.tiles]
        borders = [wall._pane_borders[t] for t in wall.tiles]
        with patch.object(wall.layout_control, 'relayout_free', wraps=wall.layout_control.relayout_free) as layout:
            wall.set_interactive_resize(True)
            wall.resize(wall.width()-40, wall.height()-30)
            wall.resize(wall.width()-35, wall.height()-20)
            self.assertTrue(wall._resize_pending)
            self.assertTrue(wall._resize_timer.isActive())
            self.assertEqual([tile.geometry() for tile in wall.tiles], old)
            wall._flush_resize()
            self.assertNotEqual([tile.geometry() for tile in wall.tiles], old)
            wall.resize(wall.width()+20, wall.height()+15)
            wall.finish_resize()
            self.assertEqual(layout.call_count, 2)
            self.assertFalse(wall._resize_timer.isActive())
        expected = wall.free_page.geometry(wall._corner_area(), False)
        self.assertEqual([t.geometry() for t in wall.tiles], [expected[i] for i in range(3)])
        self.assertEqual([wall._pane_borders[t] for t in wall.tiles], borders)

    def test_orientation_preset_skips_intermediate_player_sizes(self):
        w = self.host(3, '2x2')
        wall = w.wall
        landscape, portrait, _ = self.save_design(w, demo()['横屏'], demo()['竖屏'])
        self.assertTrue(w.layout_presets.apply(landscape))
        APP.processEvents()
        tile = wall.tiles[0]
        layout = wall.layout_control.relayout_free
        for key in (portrait, landscape):
            with self.subTest(key=key):
                sizes = []

                def record(*args, **kwargs):
                    layout(*args, **kwargs)
                    sizes.append(tile.geometry().getRect())

                with patch.object(wall.layout_control, 'relayout_free', side_effect=record):
                    self.assertTrue(w.layout_presets.apply(key))
                    APP.processEvents()
                expected = wall.free_page.geometry(wall._corner_area(), key == portrait)[0]
                self.assertEqual(set(sizes), {expected.getRect()})
                self.assertFalse(wall._interactive_resize)
                self.assertFalse(wall._resize_timer.isActive())

    def test_shared_edge_live_resize_snapshot_and_restore(self):
        w = self.host(2, '2x2')
        wall = w.wall
        cells = [Pane('画面', 5, (0, 0, 500, 1000)), Pane('画面', 8, (500, 0, 1000, 1000))]
        key, portrait, path = self.save_design(w, cells, [Pane('画面', 1, (0, 0, 1000, 1000))])
        self.assertTrue(w.layout_presets.apply(key))
        before = [t.geometry() for t in wall.tiles]
        border = wall._pane_borders[wall.tiles[0]]
        start = QPoint(border.width()-2, border.height()//2)
        end = start-QPoint(30, 0)
        QTest.mousePress(border, Qt.LeftButton, pos=start)
        QTest.mouseMove(border, end)
        wall._border_interaction.flush()
        self.assertFalse(wall._border_preview.guides)
        self.assertLess(wall.tiles[0].width(), before[0].width())
        self.assertGreater(wall.tiles[1].width(), before[1].width())
        self.assertEqual(wall.free_page.panes, tuple(cells))
        with patch.object(wall._border_preview, 'show_guides', wraps=wall._border_preview.show_guides) as guides:
            QTest.mouseRelease(border, Qt.LeftButton, pos=end-QPoint(4, 0))
            guides.assert_not_called()
        self.assertLess(wall.tiles[0].width(), before[0].width())
        self.assertEqual(wall.tiles[0].geometry().right()+1, wall.tiles[1].x())
        saved_page = wall.free_page
        record = w.save_room_preset('拖动后')
        ui = json.loads(json.dumps(w.current_state()['ui']))
        restored = FreeLayouts(ui['free_layout_pages'], self.directory)
        self.assertEqual(restored.applied[key], saved_page)
        self.assertIn(portrait, restored.applied)
        w.layout_presets.apply(key)
        self.assertEqual(wall.tiles[0].geometry(), before[0])
        w.layout_presets.apply(portrait)
        self.assertEqual(w.orientation, 'portrait')
        self.assertEqual(len(wall.tiles), 1)
        path.unlink()
        self.assertFalse(w.layout_presets.apply(key))
        self.assertEqual(wall.layout_id, portrait)
        self.assertTrue(w.apply_room_preset(record))
        self.assertEqual(wall.free_page, saved_page)
        self.assertEqual([t.room.get('room_id') for t in wall.tiles], ['101', '102'])
        self.assertEqual(w.orientation, 'landscape')
        from ddm import config
        state = json.loads(json.dumps(w.current_state()))
        rooms, slots = config.build_rooms(state)
        reopened = type(w)(rooms, slots, state=state)
        self.addCleanup(self.fixture.close_window, reopened)
        self.assertEqual(reopened.wall.layout_id, key)
        self.assertEqual(reopened.wall.free_page, saved_page)
        self.assertEqual([t.room.get('room_id') for t in reopened.wall.tiles], ['101', '102'])

    def test_wall_border_drag_only_changes_the_collapsed_geometry(self):
        w = self.host(2, '2x2')
        wall = w.wall
        cells = [Pane('画面', 1, (0, 0, 500, 500)), Pane('画面', 2, (500, 0, 1000, 500))]
        key, _, _ = self.save_design(w, cells)
        self.assertTrue(w.layout_presets.apply(key))
        APP.processEvents()
        expanded = [tile.geometry() for tile in wall.tiles]
        w.sidebar.set_collapsed(True, animate=False)
        APP.processEvents()
        border = wall._pane_borders[wall.tiles[0]]
        start = QPoint(border.width()-2, border.height()//2)
        width = wall.tiles[0].width()
        QTest.mousePress(border, Qt.LeftButton, pos=start)
        QTest.mouseRelease(border, Qt.LeftButton, pos=start-QPoint(30, 0))
        self.assertLess(wall.tiles[0].width(), width)
        self.assertEqual(list(wall.free_page.panes), cells)
        self.assertIsNotNone(wall.free_page.collapsed)
        adjusted = [tile.geometry() for tile in wall.tiles]
        w.sidebar.set_collapsed(False, animate=False)
        APP.processEvents()
        self.assertEqual([tile.geometry() for tile in wall.tiles], expanded)
        w.sidebar.set_collapsed(True, animate=False)
        APP.processEvents()
        self.assertEqual([tile.geometry() for tile in wall.tiles], adjusted)

    def open_live_tools(self, window):
        window.sidebar.open_layout_picker()
        QTest.mouseClick(window.sidebar._picker.live_edit, Qt.LeftButton)
        APP.processEvents()
        tools = window.plugins._workspace_pages.active[1]
        self.assertIsInstance(tools, FreeLayoutEditor)
        self.assertIsNotNone(tools.live)
        self.assertTrue(tools.drawer.isVisible())
        panel = tools.drawer.scroll.widget()
        self.assertTrue(panel.isAncestorOf(tools.add_video))
        self.assertTrue(panel.isAncestorOf(tools.ratio))
        self.assertTrue(panel.isAncestorOf(tools.grid_options))
        self.assertTrue(tools.isVisible())
        self.assertTrue(window.wall.isVisible())
        return tools

    def test_live_drawer_restores_hidden_follow_column_on_exit(self):
        host = self.host(1, '2x2')
        sidebar = host.sidebar
        self.assertEqual(sidebar.side, 'left')
        sidebar.set_collapsed(True, animate=False)
        QTest.mouseClick(sidebar.navigation.follow_button, Qt.LeftButton)
        APP.processEvents()
        self.assertTrue(sidebar._column.isHidden())
        self.assertTrue(sidebar.collapsed)

        editor = self.open_live_tools(host)
        self.assertFalse(sidebar.collapsed)
        self.assertTrue(editor.drawer.scroll.isVisible())
        editor.drawer.toggle.click()
        self.assertFalse(editor.drawer.scroll.isVisible())
        editor.drawer.toggle.click()
        self.assertTrue(editor.drawer.scroll.isVisible())
        finish = next(button for button in editor.drawer.actions.findChildren(ActionButton)
                      if button.text() == '退出绘制')
        QTest.mouseClick(finish, Qt.LeftButton)
        APP.processEvents()
        self.assertIsNone(host.plugins._workspace_pages.active)
        self.assertTrue(sidebar._column.isHidden())
        self.assertTrue(sidebar.collapsed)

    def test_follow_drop_in_free_wall_gap_without_editor(self):
        from PySide6.QtGui import QPixmap
        host = self.host(1, '2x2')
        video = Pane('画面', 3, (0, 0, 300, 1000), locked=True)
        chat = Pane('弹幕', 1, (480, 0, 550, 1000), source=3)
        key, _, path = self.save_design(host, [video, chat])
        self.assertTrue(host.layout_presets.apply(key))
        APP.processEvents()
        wall = host.wall
        self.assertTrue(wall.acceptDrops())
        self.assertFalse(wall._border_interaction.drawing_active)
        old_tile, = wall.tiles
        player = host.players[old_tile] = Mock()
        panel = wall.pane_danmaku.panels[1]
        host.sidebar.add_room(dict(room_id='555', uname='新关注', live=True))
        host.start_tile.reset_mock()
        session = host.sidebar.drag_session
        self.addCleanup(session.cancel)
        mime = QMimeData()
        mime.setData(ROOM_MIME, b'555')
        gap = QPoint(old_tile.geometry().right() + 8, old_tile.geometry().center().y())
        point = wall.mapToGlobal(gap)

        def start():
            self.assertTrue(session.start(host.sidebar, mime, QPixmap(), QPoint(), point))
            session._update_target()

        with patch('ddm.sidebar_drag.widget_at', return_value=wall):
            start()
            self.assertIs(session.target, wall)
            guide = wall.snap_grid.guide
            self.assertTrue(guide.isVisible())
            session.cancel()
            self.assertFalse(guide.isVisible())
            start()
            session.position = wall.mapToGlobal(QPoint())
            self.assertFalse(session.finish())
            self.assertFalse(guide.isVisible())
            start()
            with patch.object(host.sidebar, 'rooms', return_value=[]):
                self.assertFalse(session.finish())
            self.assertFalse(guide.isVisible())
            self.assertEqual(wall.free_page.video_count, 1)
            host.start_tile.assert_not_called()
            start()
            preview = guide.target
            self.assertTrue(session.finish())
            self.assertFalse(guide.isVisible())
            point = wall.mapToGlobal(QPoint(panel.geometry().right() + 8, gap.y()))
            start()
            self.assertFalse(session.finish())
        self.assertEqual(wall.free_page.video_count, 2)
        self.assertEqual(wall.free_page.panes[0], video)
        self.assertEqual(wall.free_page.panes[1].box[::2], (300, 480))
        self.assertEqual(wall.tiles[1].geometry(), preview)
        self.assertEqual(wall.tiles[1].room['room_id'], '555')
        self.assertIs(wall.tiles[0], old_tile)
        self.assertIs(host.players[old_tile], player)
        self.assertIs(wall.pane_danmaku.panels[2], panel)
        self.assertIs(wall.pane_danmaku.target(panel), old_tile)
        host.start_tile.assert_called_once_with(wall.tiles[1])
        self.assertEqual(read_drawing(path.read_text(encoding='utf-8'))[1]['横屏'], [video, chat])

    def test_live_follow_drop_fills_a_gap_and_rejects_duplicates_and_stale_cards(self):
        w = self.host(1, '2x2')
        video = Pane('画面', 1, (0, 0, 300, 1000))
        chat = Pane('弹幕', 1, (740, 0, 1000, 250), source=1)
        key, _, path = self.save_design(w, [video, chat])
        self.assertTrue(w.layout_presets.apply(key))
        old_tile, = w.wall.tiles
        player = w.players[old_tile] = Mock()
        panel = w.wall.pane_danmaku.panels[1]
        editor = self.open_live_tools(w)
        canvas = editor.canvas
        self.assertTrue(canvas.isVisible() and canvas.acceptDrops())
        self.assertFalse(canvas.mask().contains(old_tile.geometry().center()))
        w.sidebar.add_room(dict(room_id='555', uname='新关注', live=True))
        w.start_tile.reset_mock()

        def drag(rid, coords):
            from PySide6.QtGui import QPixmap
            pos = canvas.tile_rect(coords).center().toPoint()
            mime = QMimeData()
            mime.setData(ROOM_MIME, rid.encode())
            local = canvas.mapTo(w._content, pos)
            self.assertIs(w._content.childAt(local), canvas)
            session = w.sidebar.drag_session
            with patch('ddm.sidebar_drag.widget_at', return_value=canvas):
                self.assertTrue(session.start(w.sidebar, mime, QPixmap(), QPoint(), canvas.mapToGlobal(pos)))
                session._update_target()
                preview = canvas.drop_preview
                self.assertEqual(session.finish(), bool(preview))
                self.assertIsNone(canvas.drop_preview)
                return preview

        gap = (500, 350, 900, 800)
        self.assertIsNone(drag('777', gap))
        self.assertEqual(w.wall.free_page.video_count, 1)
        w.start_tile.assert_not_called()
        editor.sync()
        editor.ratio.buttons['1:1'].click()
        editor.drawer.toggle.click()
        self.assertFalse(editor.drawer.toggle.isChecked())
        box = drag('555', (310, 0, 340, 100))
        self.assertIsNotNone(box)
        self.assertEqual(box[0], 300)
        rect = canvas.tile_rect(box)
        self.assertAlmostEqual(rect.width() / rect.height(), 1, delta=.012)
        self.assertEqual(w.wall.free_page.panes[1].box, box)
        self.assertIs(w.wall.tiles[0], old_tile)
        self.assertIs(w.players[old_tile], player)
        self.assertIs(w.wall.pane_danmaku.panels[2], panel)
        self.assertIs(w.wall.pane_danmaku.target(panel), old_tile)
        self.assertEqual(w.wall.tiles[1].room['room_id'], '555')
        self.assertFalse(canvas.mask().contains(w.wall.tiles[1].geometry().center()))
        self.assertIsNone(drag('555', gap))
        self.assertEqual(w.wall.free_page.video_count, 2)
        w.start_tile.assert_called_once_with(w.wall.tiles[1])
        self.assertEqual(read_drawing(path.read_text(encoding='utf-8'))[1]['横屏'], [video, chat])

    def test_live_gap_click_deselects_drag_draws_without_arming_a_brush(self):
        w = self.host(1, '2x2')
        key, _, _ = self.save_design(w, [Pane('画面', 1, (0, 0, 400, 1000))])
        self.assertTrue(w.layout_presets.apply(key))
        editor = self.open_live_tools(w)
        canvas = editor.canvas
        editor.sync(0)
        rect = canvas.tile_rect((520, 120, 870, 620)).toRect()
        start, end = rect.topLeft(), rect.bottomRight()
        self.assertTrue(canvas.isVisible())
        self.assertIsNone(canvas.tool)
        QTest.mouseClick(canvas, Qt.LeftButton, pos=start)
        self.assertEqual(w.wall.free_page.video_count, 1)
        self.assertEqual(canvas.index, -1)
        QTest.mousePress(canvas, Qt.LeftButton, pos=start)
        QTest.mouseMove(canvas, end)
        self.assertIsNotNone(canvas.candidate)
        self.assertEqual(w.wall.free_page.video_count, 1)
        QTest.mouseRelease(canvas, Qt.LeftButton, pos=end)
        self.assertEqual(w.wall.free_page.video_count, 2)
        self.assertFalse(w.wall.tiles[1].room.get('room_id'))
        self.assertIsNone(canvas.tool)
        self.assertFalse(editor.add_video.isChecked())
        self.assertFalse(canvas.mask().contains(w.wall.tiles[1].geometry().center()))
        editor.drawer.toggle.click()
        self.assertTrue(canvas.isVisible())
        self.assertTrue(canvas.acceptDrops())
        editor.drawer.toggle.click()
        self.assertTrue(canvas.isVisible())

    def test_adjusting_with_danmaku_does_not_sync_deleted_wall_after_sidebar_closes(self):
        host = self.host(1, '2x2')
        panes = [Pane('画面', 1, (0, 0, 700, 1000)), Pane('弹幕', 1, (700, 0, 1000, 1000), 1)]
        key, _, _ = self.save_design(host, panes)
        self.assertTrue(host.layout_presets.apply(key))
        APP.processEvents()
        host.wall.set_sidebar_animating(True)
        host.wall.set_sidebar_animating(False)
        self.fixture.doCleanups()
        with patch('sys.excepthook') as errors:
            APP.processEvents()
        errors.assert_not_called()

    def test_current_wall_adjustment_does_not_load_or_replace_saved_draft(self):
        host = self.host(2, '2x2')
        saved = DrawingDraft('保留草稿', {'横屏': [Pane('画面', 1, (0, 0, 600, 850))], '竖屏': []},
                             set(), {}, {}, {}, {'横屏': {1: '999'}, '竖屏': {}}, '横屏', False)
        saved.save(self.directory)
        tiles = list(host.wall.tiles)
        players = {tile: Mock() for tile in tiles[:2]}
        host.players.update(players)
        host.start_tile.reset_mock()
        expected = capture_wall(host.wall)[1]
        editor = self.open_live_tools(host)
        self.assertEqual(list(editor.panes), expected)
        self.assertEqual(host.wall.tiles, tiles)
        self.assertEqual(host.players, players)
        host.start_tile.assert_not_called()
        editor.position_lock.click()
        editor.aspect_lock.click()
        editor.cancel()
        APP.processEvents()
        self.assertEqual(DrawingDraft.load(self.directory), saved)
        self.assertEqual(list(self.directory.glob('*.json')), [])
        editor = self.open_live_tools(host)
        self.assertTrue(editor.position_lock.isChecked())
        self.assertTrue(editor.aspect_lock.isChecked())
        editor.save_button.click()
        self.assertEqual(len(list(self.directory.glob('*.json'))), 1)
        editor.cancel()

    def test_live_locks_apply_to_selected_pane_and_new_chat_follows_its_video(self):
        host = self.host(2, '2x2')
        panes = [Pane('画面', 1, (0, 0, 400, 500)), Pane('画面', 2, (500, 0, 900, 500))]
        key, _, path = self.save_design(host, panes)
        self.assertTrue(host.layout_presets.apply(key))
        original = path.read_bytes()
        editor = self.open_live_tools(host)
        editor.aspect_lock.click()
        editor.position_lock.click()
        editor.geometry_fields.fields[2].setText('32%')
        editor.apply_geometry()
        self.assertEqual(editor.panes[0].box, (0, 0, 320, 400))
        self.assertTrue(editor.panes[0].locked and editor.panes[0].ratio_locked)
        QTest.mouseClick(host.wall.tiles[1].video, Qt.LeftButton)
        self.assertFalse(editor.aspect_lock.isChecked())
        self.assertFalse(editor.position_lock.isChecked())
        self.assertEqual(editor.panes[1], panes[1])
        self.assertTrue(editor.link_chat.isVisible())
        editor.link_chat.click()
        canvas = editor.canvas
        self.assertEqual(canvas.tool.source, 2)
        rect = canvas.tile_rect((500, 600, 900, 930))
        QTest.mousePress(canvas, Qt.LeftButton, pos=rect.topLeft().toPoint())
        QTest.mouseRelease(canvas, Qt.LeftButton, pos=rect.bottomRight().toPoint())
        self.assertEqual(editor.panes[-1].source, 2)
        self.assertEqual(editor.panes[-1].kind, '弹幕')
        self.assertIs(host.wall.pane_danmaku.target(host.wall.pane_danmaku.rendered()[0]), host.wall.tiles[1])
        self.assertFalse(editor.undo_button.isEnabled())
        editor.cancel()
        self.assertEqual(path.read_bytes(), original)

    def test_live_chat_wheel_down_grows_and_up_restores_bottom_edge(self):
        host = self.host(1, '2x2')
        panes = [Pane('画面', 1, (0, 0, 600, 1000)), Pane('弹幕', 1, (600, 500, 1000, 1000), 1)]
        key, _, _ = self.save_design(host, panes)
        self.assertTrue(host.layout_presets.apply(key))
        editor = self.open_live_tools(host)
        panel, = host.wall.pane_danmaku.rendered()
        original = panel.geometry()
        for delta in (-120, 120):
            body = panel.body.viewport()
            point = body.rect().center()
            event = QWheelEvent(QPointF(point), QPointF(body.mapToGlobal(point)), QPoint(), QPoint(0, delta),
                                Qt.NoButton, Qt.AltModifier, Qt.NoScrollPhase, False)
            self.assertTrue(APP.sendEvent(body, event) and event.isAccepted())
            self.assertEqual(panel.width(), original.width())
            if delta < 0:
                self.assertLess(panel.geometry().top(), original.top())
                self.assertEqual(panel.geometry().bottom(), original.bottom())
            else:
                self.assertEqual(panel.geometry(), original)
        editor.cancel()

    def test_live_windows_alt_wheel_changes_only_landscape_video_height(self):
        host = self.host(1, '2x2')
        pane = Pane('画面', 1, (100, 100, 700, 500))
        key, _, _ = self.save_design(host, [pane])
        self.assertTrue(host.layout_presets.apply(key))
        editor = self.open_live_tools(host)
        tile, = host.wall.tiles
        original = tile.geometry()
        player = Mock()
        player._prop.return_value = {'w': 1920, 'h': 1080}

        def wheel(delta):
            point = tile.video.rect().center()
            event = QWheelEvent(QPointF(point), QPointF(tile.video.mapToGlobal(point)), QPoint(), QPoint(delta, 0),
                                Qt.NoButton, Qt.AltModifier, Qt.NoScrollPhase, False)
            self.assertTrue(APP.sendEvent(tile.video, event) and event.isAccepted())
            self.assertEqual(tile.width(), original.width())

        with patch.dict(host.players, {tile: player}), patch('ddm.shortcut_actions.sys.platform', 'win32'):
            wheel(120)
            self.assertGreater(tile.height(), original.height())
            wheel(-120)
            self.assertEqual(tile.geometry(), original)
            wheel(-120)
            self.assertLess(tile.height(), original.height())
        editor.cancel()

    def test_live_tools_move_resize_lock_and_save_the_actual_wall(self):
        w = self.host(1, '2x2')
        pane = Pane('画面', 1, (100, 100, 480, 570))
        portrait = Pane('画面', 1, (0, 0, 900, 700))
        key, _, path = self.save_design(w, [pane], [portrait])
        self.assertTrue(w.layout_presets.apply(key))
        tile, = w.wall.tiles
        player = w.players[tile] = Mock()
        template = path.read_bytes()
        tools = self.open_live_tools(w)
        self.assertTrue(tile.isVisible())
        self.assertTrue(tools.live.handle.isVisible())
        QTest.mouseClick(tools.drawer.toggle, Qt.LeftButton)
        QTest.qWait(QApplication.doubleClickInterval() + 80)
        self.assertTrue(tools.live.handle.isVisible())
        self.assertTrue(tile.isVisible())
        QTest.mouseClick(tools.drawer.toggle, Qt.LeftButton)
        QTest.qWait(QApplication.doubleClickInterval() + 80)
        grip = tools.live.handle
        with patch.object(grip, 'raise_', wraps=grip.raise_) as raise_grip:
            tile.raise_overlays()
        raise_grip.assert_called_once()
        start = grip.rect().center()
        end = start + QPoint(38, 17)
        before = tile.geometry()
        destination = grip.mapToGlobal(end)
        QTest.mousePress(grip, Qt.LeftButton, pos=start)
        QTest.mouseMove(grip, end)
        w.wall._border_interaction.flush()
        self.assertGreater(tile.x(), before.x())
        self.assertLessEqual(abs(tile.width() - before.width()), 1)
        self.assertLessEqual(abs(tile.height() - before.height()), 1)
        self.assertFalse(w.wall._border_preview.guides)
        self.assertEqual(w.wall.free_page.panes, (pane,))
        QTest.mouseRelease(grip, Qt.LeftButton, pos=grip.mapFromGlobal(destination))
        shifted, = w.wall.free_page.panes
        self.assertGreater(shifted.box[0], pane.box[0])
        self.assertEqual(shifted.box[2] - shifted.box[0], pane.box[2] - pane.box[0])
        self.assertIs(w.players[tile], player)

        QTest.mouseClick(tools.position_lock, Qt.LeftButton)
        self.assertTrue(w.wall.free_page.panes[0].locked)
        self.assertTrue(grip.locked and grip.isVisible())
        border = w.wall._pane_borders[tile]
        corner = QPoint(border.width() - 6, border.height() - 6)
        QTest.mousePress(border, Qt.LeftButton, pos=corner)
        QTest.mouseRelease(border, Qt.LeftButton, pos=corner + QPoint(32, 26))
        anchored = w.wall.free_page.panes[0]
        self.assertEqual(anchored.box[:2], shifted.box[:2])
        self.assertGreater(anchored.box[2], shifted.box[2])
        self.assertFalse(tools.geometry_fields.fields[0].isEnabled())
        self.assertTrue(tools.geometry_fields.fields[2].isEnabled())

        QTest.mouseClick(tools.position_lock, Qt.LeftButton)
        corner = QPoint(border.width() - 6, border.height() - 6)
        QTest.mousePress(border, Qt.LeftButton, pos=corner)
        QTest.mouseRelease(border, Qt.LeftButton, pos=corner + QPoint(32, 26))
        resized, = w.wall.free_page.panes
        self.assertGreater(resized.box[2], shifted.box[2])
        self.assertGreater(resized.box[3], shifted.box[3])
        self.assertIs(w.players[tile], player)
        self.assertEqual(path.read_bytes(), template)
        QTest.mouseClick(tools.save_button, Qt.LeftButton)
        _, on_disk, _, _, _ = read_drawing(path.read_text(encoding='utf-8'))
        self.assertEqual(on_disk, {'横屏': [resized], '竖屏': [portrait]})
        w.wall.set_fullscreen_tile(tile)
        self.assertTrue(tools.drawer.isHidden())
        w.wall.set_fullscreen_tile(None)
        self.assertTrue(tools.drawer.isVisible())
        w.window_layout.on_layout_changed('2x2')
        self.assertTrue(tools.isHidden())

    def test_drawing_draft_moves_with_the_handle_and_resizes_its_visible_edge(self):
        host = self.host(2, '2x2')
        first = Pane('画面', 1, (100, 100, 580, 600))
        second = Pane('画面', 2, (760, 600, 960, 940))
        key, _, _ = self.save_design(host, [first, second])
        self.assertTrue(host.layout_presets.apply(key))
        tiles = list(host.wall.tiles)
        tile = tiles[0]
        player = host.players[tile] = Mock(video_fits_16_9=True)
        editor = self.open_drawing_draft(host)
        interaction = host.wall._border_interaction

        def drag(receiver, start, offset, *, cancel=False):
            end = start + offset
            QTest.mousePress(receiver, Qt.LeftButton, pos=start)
            endpoint = receiver.mapToGlobal(end)
            move = QMouseEvent(QEvent.MouseMove, QPointF(end), QPointF(endpoint),
                               Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
            QApplication.sendEvent(receiver, move)
            interaction.flush()
            if cancel:
                QTest.keyClick(receiver, Qt.Key_Escape)
                self.assertIsNone(interaction.drag)
            QTest.mouseRelease(receiver, Qt.LeftButton, pos=receiver.mapFromGlobal(endpoint))
            APP.processEvents()

        grip = editor.live.handle
        with patch.object(host.sidebar.drag_session, 'start') as swap:
            drag(grip, grip.rect().center(), QPoint(38, 22))
        swap.assert_not_called()
        moved_pane = host.wall.free_page.panes[0]
        self.assertGreater(moved_pane.box[0], first.box[0])
        self.assertGreater(moved_pane.box[1], first.box[1])
        self.assertEqual(moved_pane.box[2] - moved_pane.box[0], first.box[2] - first.box[0])
        self.assertEqual(moved_pane.box[3] - moved_pane.box[1], first.box[3] - first.box[1])
        self.assertEqual(host.wall.tiles, tiles)
        self.assertIs(host.players[tile], player)

        editor.position_lock.click()
        self.assertTrue(editor.position_lock.isChecked())
        self.assertFalse(editor.aspect_lock.isChecked())
        self.assertTrue(grip.locked and grip.isVisible())
        drag(tile.video, tile.video.rect().center(), QPoint(30, 22))
        self.assertEqual(host.wall.free_page.panes[0].box, moved_pane.box)
        editor.position_lock.click()

        editor.set_drawing_ratio(4 / 3)
        editor.aspect_lock.setChecked(True)
        host.settings['video_fit'] = True
        tile.set_video_active(True)
        tile.presentation_control.sync_video_fit()
        APP.processEvents()
        self.assertTrue(tile.property('videoAdapted'))
        previous = tile.geometry()
        old_video = tile.video.geometry()
        self.assertGreater(old_video.y(), 0)
        point = QPoint(tile.video.width() // 2, tile.video.height() - 7)
        drag(tile.video, point, QPoint(0, 38))
        scaled = tile.geometry()
        self.assertGreater(scaled.height(), previous.height() + 20)
        self.assertGreater(scaled.width(), previous.width())
        self.assertAlmostEqual(scaled.width() / scaled.height(), previous.width() / previous.height(), delta=.015)

        editor.aspect_lock.setChecked(False)
        right = QPoint(tile.video.width() - 7, tile.video.height() // 2)
        drag(tile.video, right, QPoint(24, 0))
        self.assertGreater(tile.width(), scaled.width())
        self.assertEqual(tile.height(), scaled.height())
        right = QPoint(tile.width() - 2, tile.height() // 2)
        drag(host.wall._pane_borders[tile], right, QPoint(2000, 0))
        self.assertGreater(tile.width(), scaled.width() + 24)
        self.assertLessEqual(tile.geometry().right(), host.wall._corner_area().right())
        self.assertEqual(host.wall.free_page.panes[1], second)
        self.assertEqual(host.wall.tiles, tiles)
        self.assertIs(host.players[tile], player)

        editor.drawer.toggle.click()
        self.assertTrue(interaction.drawing_active)
        editor.drawer.toggle.click()
        before, rect = host.wall.free_page.panes, tile.geometry()
        drag(grip, grip.rect().center(), QPoint(0, -22), cancel=True)
        self.assertEqual(host.wall.free_page.panes, before)
        self.assertEqual(tile.geometry(), rect)
        drag(grip, grip.rect().center(), QPoint(0, -22))
        self.assertLess(host.wall.free_page.panes[0].box[1], before[0].box[1])
        editor.cancel()
        self.assertFalse(interaction.drawing_active)
        if APP.platformName() != 'windows':
            before = host.wall.free_page.panes
            with patch.object(host.sidebar.drag_session, 'start') as swap:
                drag(tile.video, tile.video.rect().center(), QPoint(0, -22))
            swap.assert_called_once()
            self.assertEqual(host.wall.free_page.panes, before)

    def test_adjustment_drags_playing_video_directly_and_undo_restores_geometry(self):
        host = self.host(2, '2x2')
        first = Pane('画面', 1, (0, 0, 450, 500))
        second = Pane('画面', 2, (720, 580, 1000, 980))
        key, _, _ = self.save_design(host, [first, second])
        self.assertTrue(host.layout_presets.apply(key))
        editor = self.open_drawing_draft(host)
        wall = host.wall
        tile = wall.tiles[0]
        handle = editor.live.handle
        self.assertFalse(hasattr(editor, 'drag_mode'))
        self.assertTrue(handle.isVisible())
        quality = tile.controls.layout_rect
        self.assertEqual(handle.y(), quality.y())
        self.assertEqual(handle.geometry().right() + 7, quality.left())

        self.assertIsNone(editor.canvas.tool)
        editor.snap.setChecked(False)
        before, page = tile.geometry(), wall.free_page
        source = tile.video.rect().center()
        start = tile.video.mapToGlobal(source)
        end = start + QPoint(40, 24)
        with patch.object(host.sidebar.drag_session, 'start') as swap:
            QTest.mousePress(tile.video, Qt.LeftButton, pos=source)
            previous = before.x()
            for step in range(1, 11):
                point = start + QPoint(4 * step, 24)
                QApplication.sendEvent(wall, QMouseEvent(QEvent.MouseMove, QPointF(wall.mapFromGlobal(point)),
                                                         QPointF(point), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
                wall._border_interaction.flush()
                self.assertGreater(tile.x(), previous)
                previous = tile.x()
                self.assertEqual(tile.size(), before.size())
                self.assertFalse(wall._border_preview.guides)
                self.assertTrue(editor.canvas.isVisible())
                self.assertTrue(editor.canvas.mask().contains(before.center()))
                self.assertIs(wall.free_page, page)
            QApplication.sendEvent(wall, QMouseEvent(QEvent.MouseButtonRelease, QPointF(wall.mapFromGlobal(end)),
                                                     QPointF(end), Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
            swap.assert_not_called()
        self.assertIsNot(wall.free_page, page)
        self.assertEqual(tile.size(), before.size())
        self.assertEqual(wall.free_page.panes[1], second)
        self.assertTrue(editor.canvas.isVisible())

        self.assertTrue(editor.undo_button.isEnabled())
        editor.undo_button.click()
        self.assertEqual(tile.geometry(), before)
        self.assertEqual(wall.free_page, page)
        self.assertFalse(editor.undo_button.isEnabled())
        self.assertTrue(handle.isVisible())
        self.assertIs(handle.parentWidget(), tile)
        editor.cancel()

    def test_live_crossing_does_not_commit_overlap_and_resize_repaints_exposed_area(self):
        host = self.host(2, '2x2')
        first = Pane('画面', 1, (50, 100, 250, 460))
        fixed = Pane('画面', 2, (400, 0, 600, 1000), locked=True)
        key, _, _ = self.save_design(host, [first, fixed])
        self.assertTrue(host.layout_presets.apply(key))
        editor = self.open_live_tools(host)
        wall = host.wall
        tile, other = wall.tiles[:2]
        interaction = wall._border_interaction
        page, obstacle = wall.free_page, other.geometry()
        editor.drawer.toggle.click()

        def send(kind, point, modifiers=Qt.NoModifier):
            release = kind == QEvent.MouseButtonRelease
            QApplication.sendEvent(wall, QMouseEvent(kind, QPointF(wall.mapFromGlobal(point)), QPointF(point),
                                                     Qt.LeftButton if release else Qt.NoButton,
                                                     Qt.NoButton if release else Qt.LeftButton, modifiers))
            interaction.flush()

        QTest.mousePress(tile, Qt.LeftButton, pos=tile.rect().center())
        over = wall.mapToGlobal(obstacle.center() + QPoint(15, 0))
        send(QEvent.MouseMove, over)
        self.assertTrue(tile.geometry().intersects(obstacle))
        self.assertIs(wall.free_page, page)
        self.assertTrue(editor.canvas.isVisible())
        self.assertFalse(wall._border_preview.isVisible())
        if tile.bottom.windowed_overlay:
            self.assertFalse(tile.bottom.isVisible())
        send(QEvent.MouseButtonRelease, over)
        landed = wall.free_page.panes[0]
        self.assertEqual(landed.box[0], fixed.box[2])
        self.assertEqual(landed.box[2] - landed.box[0], 200)
        self.assertEqual(wall.free_page.panes[1], fixed)
        self.assertEqual(other.geometry(), obstacle)
        self.assertFalse(problem(wall.free_page.panes))
        self.assertFalse(editor.canvas.mask().contains(tile.geometry().center()))
        self.assertFalse(any(editor.canvas.guides.matches))

        before = tile.geometry()
        corner = tile.rect().bottomRight() - QPoint(4, 4)
        end = tile.mapToGlobal(corner - QPoint(36, 24))
        QTest.mousePress(tile, Qt.LeftButton, pos=corner)
        with patch.object(wall.layout_control, 'repaint_preview_damage',
                          wraps=wall.layout_control.repaint_preview_damage) as paint:
            send(QEvent.MouseMove, end)
            self.assertTrue(any(call.args[0].contains(before.bottomRight()) for call in paint.call_args_list))
        self.assertLess(tile.width(), before.width())
        self.assertLess(tile.height(), before.height())
        self.assertFalse(wall._border_preview.isVisible())
        self.assertEqual(wall.free_page.panes[0], landed)
        QTest.keyClick(wall, Qt.Key_Escape)
        self.assertIsNone(interaction.drag)
        self.assertEqual(tile.geometry(), before)
        self.assertFalse(editor.canvas.mask().contains(before.center()))
        self.assertEqual(len(editor.history), 1)
        editor.undo_button.click()
        self.assertEqual(wall.free_page, page)

    def test_live_grip_can_set_both_locks_without_unfolding_the_tools(self):
        host = self.host(1, '2x2')
        key, _, _ = self.save_design(host, [Pane('画面', 1, (50, 100, 650, 720))])
        self.assertTrue(host.layout_presets.apply(key))
        editor = self.open_live_tools(host)
        editor.drawer.toggle.click()
        grip = editor.live.handle
        for index in (0, 1, 0):
            with patch.object(QMenu, 'popup'):
                QTest.mouseClick(grip, Qt.LeftButton)
            menu = grip.findChildren(QMenu)[-1]
            action = menu.actions()[index]
            self.assertEqual(action.isChecked(), (editor.position_lock, editor.aspect_lock)[index].isChecked())
            action.trigger()
            menu.deleteLater()
            self.assertTrue(grip.isVisible())
            self.assertFalse(editor.drawer.toggle.isChecked())
            pane = host.wall.free_page.panes[0]
            self.assertEqual(pane.locked, grip.locked)
            self.assertEqual(pane.ratio_locked, editor.aspect_lock.isChecked())
        self.assertTrue(pane.ratio_locked and not pane.locked)

    def test_finished_layout_locks_positions_until_reopened_without_overwriting_template(self):
        from PySide6.QtGui import QPixmap
        from ddm.sidebar_drag import TILE_MIME
        host = self.host(2, '2x2')
        panes = [Pane('画面', 1, (30, 90, 230, 480)), Pane('画面', 2, (400, 0, 640, 1000))]
        key, _, path = self.save_design(host, panes)
        original = path.read_bytes()
        self.assertTrue(host.layout_presets.apply(key))
        editor = self.open_live_tools(host)
        editor.cancel()
        APP.processEvents()
        wall = host.wall
        first, second = wall.tiles
        players = {tile: Mock() for tile in wall.tiles}
        host.players.update(players)
        initial = wall.free_page
        start = first.geometry()
        gap = wall._corner_area().topLeft() + QPoint(round(wall._corner_area().width() * .82),
                                                    round(wall._corner_area().height() * .36))
        session = host.sidebar.drag_session
        mime = QMimeData()
        mime.setData(TILE_MIME, str(first.room['room_id']).encode())

        with patch('ddm.sidebar_drag.widget_at', return_value=wall):
            self.assertTrue(session.start(first, mime, QPixmap(), first.rect().center(),
                                          wall.mapToGlobal(gap)))
            self.assertFalse(session.finish())
        self.assertEqual(first.geometry(), start)
        self.assertIs(wall.free_page, initial)
        self.assertEqual(host.players, players)
        menu = first.build_menu()
        action = next(a for a in menu.actions() if a.data() == 'edit_free_layout')
        action.trigger()
        APP.processEvents()
        menu.deleteLater()
        tools = host.plugins._workspace_pages.active[1]
        self.assertEqual(tools.canvas.index, 0)
        self.assertIs(wall.free_page, initial)
        tools.position_lock.click()
        moved_page = wall.free_page
        self.assertNotEqual(moved_page, initial)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(tools.save_button.text(), '更新原预设')
        tools.save_button.click()
        self.assertNotEqual(path.read_bytes(), original)
        self.assertEqual(wall.free_layouts.read_pair(key)[key], moved_page)

    def test_after_adjustment_video_drag_swaps_playing_content_inside_fixed_video_cells(self):
        host = self.host(2, '2x2')
        left = Pane('画面', 1, (0, 0, 420, 800))
        right = Pane('画面', 2, (600, 100, 1000, 900))
        key, _, _ = self.save_design(host, [left, right])
        self.assertTrue(host.layout_presets.apply(key))
        editor = self.open_drawing_draft(host)
        editor.cancel()
        APP.processEvents()
        wall = host.wall
        first, second = wall.tiles
        first_player = host.players[first] = Mock()
        second_player = host.players[second] = Mock()
        original = wall.free_page
        positions = [tile.geometry() for tile in wall.tiles]
        start = first.video.rect().center()
        drop = second.video.mapToGlobal(second.video.rect().center())
        with patch('ddm.sidebar_drag.widget_at', return_value=second.video):
            QTest.mousePress(first.video, Qt.LeftButton, pos=start)
            QApplication.sendEvent(first.video, QMouseEvent(
                QEvent.MouseMove, QPointF(first.video.mapFromGlobal(drop)), QPointF(drop),
                Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
            self.assertTrue(host.sidebar.drag_session.active)
            QApplication.sendEvent(host, QMouseEvent(
                QEvent.MouseButtonRelease, QPointF(host.mapFromGlobal(drop)), QPointF(drop),
                Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
        APP.processEvents()
        self.assertFalse(host.sidebar.drag_session.active)
        self.assertEqual(wall.tiles, [second, first])
        self.assertIs(wall.free_page, original)
        self.assertEqual([tile.geometry() for tile in wall.tiles], positions)
        self.assertIs(host.players[first], first_player)
        self.assertIs(host.players[second], second_player)
        first_player.release.assert_not_called()
        second_player.release.assert_not_called()

    def test_draft_brush_can_resize_from_the_gap_and_delete_a_drawn_slot(self):
        host = self.host(2, '2x2')
        first = Pane('画面', 1, (0, 0, 420, 400))
        second = Pane('画面', 2, (680, 50, 990, 450))
        chat = Pane('弹幕', 1, (680, 500, 990, 900), 2)
        key, _, _ = self.save_design(host, [first, second, chat])
        self.assertTrue(host.layout_presets.apply(key))
        editor = self.open_drawing_draft(host)
        wall = host.wall
        first_tile, second_tile = wall.tiles[:2]
        first_player = host.players[first_tile] = Mock()
        second_player = host.players[second_tile] = Mock()
        panel, = wall.pane_danmaku.rendered()

        editor.arm('画面')
        APP.processEvents()
        self.assertTrue(editor.canvas.isVisible())
        point = first_tile.mapToGlobal(QPoint(first_tile.width() + 5, first_tile.height() // 2))
        start = editor.canvas.mapFromGlobal(point)
        receiver = editor.canvas
        QTest.mousePress(receiver, Qt.LeftButton, pos=start)
        end = point + QPoint(55, 0)
        target = wall.mapFromGlobal(end)
        QApplication.sendEvent(wall, QMouseEvent(QEvent.MouseMove, QPointF(target), QPointF(end),
                                                  Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        QApplication.sendEvent(wall, QMouseEvent(QEvent.MouseButtonRelease, QPointF(target), QPointF(end),
                                                  Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
        self.assertGreater(wall.free_page.panes[0].box[2], first.box[2])
        self.assertEqual(wall.free_page.panes[1], second)
        self.assertIs(host.players[first_tile], first_player)

        extra = Pane('画面', 3, (80, 550, 400, 790))
        self.assertIsNotNone(editor.canvas.tool)
        layout = [*wall.free_page.panes, extra]
        editor.commit_edit(layout, len(layout) - 1)
        self.assertIsNotNone(editor.canvas.tool)
        slot = wall.tiles[2]
        self.assertFalse(slot.room.get('room_id'))
        QTest.mouseClick(slot.video, Qt.LeftButton, pos=slot.video.rect().center())
        self.assertIn(2, editor.canvas.indices)
        self.assertTrue(editor.delete.isVisible())
        QTest.keyClick(slot.video, Qt.Key_Delete)
        self.assertNotIn(extra, wall.free_page.panes)
        self.assertEqual(wall.tiles[:2], [first_tile, second_tile])
        self.assertIs(host.players[second_tile], second_player)
        self.assertIs(wall.pane_danmaku.target(panel), second_tile)

        editor.sync(1)
        host._pending_capture[second_tile] = True
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.No) as confirm:
            QTest.keyClick(second_tile.video, Qt.Key_Delete)
        confirm.assert_called_once()
        self.assertIn(second_tile, wall.tiles)
        self.assertIs(host.players[second_tile], second_player)
        host._pending_capture.pop(second_tile)
        page_before_clear = wall.free_page
        geometry_before_clear = second_tile.geometry()
        QTest.keyClick(second_tile.video, Qt.Key_Delete)
        self.assertIs(wall.tiles[1], second_tile)
        self.assertFalse(second_tile.room.get('room_id'))
        self.assertNotIn(second_tile, host.players)
        second_player.release.assert_called_once()
        self.assertIs(wall.free_page, page_before_clear)
        self.assertEqual(second_tile.geometry(), geometry_before_clear)
        self.assertEqual(editor.canvas.indices, {1})
        self.assertIsNone(wall.pane_danmaku.target(panel))
        QTest.keyClick(second_tile.video, Qt.Key_Delete)
        self.assertNotIn(second_tile, wall.tiles)
        self.assertIs(host.players[first_tile], first_player)
        self.assertEqual(wall.free_page.panes[1].source, 0)
        self.assertIs(wall.pane_danmaku.rendered()[0], panel)
        editor.sync(1)
        editor.delete.click()
        editor.commit_edit([*wall.free_page.panes, extra], 1)
        editor.sync(1, {0, 1})
        editor.delete.click()
        self.assertEqual(wall.tiles, [first_tile])
        self.assertFalse(first_tile.room.get('room_id'))
        self.assertEqual(editor.canvas.indices, {0})
        QTest.keyClick(first_tile.video, Qt.Key_Backspace)
        self.assertFalse(wall.free_page.panes)
        editor.arm('画面')
        self.assertTrue(editor.canvas.isVisible())
        editor.cancel()
        self.assertFalse(DrawingDraft.load(self.directory).pages['横屏'])
        reopened = self.open_drawing_draft(self.host(0, '2x2'))
        self.assertFalse(reopened.panes)
        reopened.arm('画面')
        self.assertTrue(reopened.canvas.isVisible())
        reopened.cancel()

    def test_drawer_drag_keeps_intermediate_extent_instead_of_snapping_closed(self):
        host = self.host(0, '2x2')
        host.resize(1280, 1000)
        editor = self.open_drawing_draft(host)
        drawer, handle = editor.drawer, editor.drawer.toggle

        def slide(delta):
            APP.processEvents()
            point = handle.mapToGlobal(handle.rect().center())
            QTest.mousePress(handle, Qt.LeftButton, pos=handle.rect().center())
            end = point + QPoint(0, delta)
            for kind, button, buttons in ((QEvent.MouseMove, Qt.NoButton, Qt.LeftButton),
                                          (QEvent.MouseButtonRelease, Qt.LeftButton, Qt.NoButton)):
                local = handle.mapFromGlobal(end)
                QApplication.sendEvent(handle, QMouseEvent(kind, QPointF(local), QPointF(end),
                                                            button, buttons, Qt.NoModifier))
                APP.processEvents()

        with patch('ddm.motion.enabled', return_value=False):
            standard = drawer.extent()
            slide(80)
            self.assertTrue(drawer.body.isVisible())
            self.assertEqual(drawer.extent(), standard - 80)
            slide(-45)
            self.assertEqual(drawer.extent(), standard - 35)
            slide(1000)
            self.assertFalse(drawer.body.isVisible())
            self.assertEqual(drawer.extent(), 0)
            slide(-120)
            self.assertEqual(drawer.extent(), 120)
            self.assertTrue(drawer.body.isVisible())
        editor.cancel()

    def test_live_tools_convert_selected_video_without_moving_the_other_room(self):
        host = self.host(2, '2x2')
        left = Pane('画面', 1, (0, 0, 600, 1000))
        right = Pane('画面', 2, (600, 0, 1000, 1000))
        key, _, path = self.save_design(host, [left, right])
        self.assertTrue(host.layout_presets.apply(key))
        original = path.read_bytes()
        removed, survivor = host.wall.tiles
        player = host.players[survivor] = Mock()
        editor = self.open_live_tools(host)
        editor.sync(0)
        self.assertTrue(editor.convert_video.isEnabled())
        QTest.mouseClick(editor.convert_video, Qt.LeftButton)
        self.assertFalse(removed.room.get('room_id'))
        video, chat = host.wall.free_page.panes
        self.assertEqual(video, right)
        self.assertEqual((chat.kind, chat.box), ('弹幕', left.box))
        self.assertIs(host.wall.tiles[0], survivor)
        self.assertIs(host.players[survivor], player)
        self.assertEqual(path.read_bytes(), original)

    def test_live_drawing_adds_a_real_tile_with_normal_room_and_vod_drop_routes(self):
        from ddm.plugin_controls import TileControl
        from ddm.tile_widgets import Tile

        class VodDrop(QObject):
            def __init__(self, tile):
                super().__init__(tile)
                tile.installEventFilter(self)

            def eventFilter(self, watched, event):
                if event.type() in (QEvent.DragEnter, QEvent.Drop) and event.mimeData().hasFormat(vod_mime):
                    event.acceptProposedAction()
                    if event.type() == QEvent.Drop:
                        on_vod(watched, bytes(event.mimeData().data(vod_mime)))
                    return True
                return False

        w = self.host(1, '2x2')
        vod_mime = 'application/x-bili-watchlater-video'
        on_vod = Mock()

        def attach_vod(context):
            tile = context.parent
            while not isinstance(tile, Tile):
                tile = tile.parentWidget()
            control = TileControl(QWidget(), preferred_width=0)
            control.drop_filter = VodDrop(tile)
            return control

        w.plugins.register_tile_control('fixture', 'vod', attach_vod)
        original = Pane('画面', 1, (0, 0, 400, 650))
        chat = Pane('弹幕', 1, (750, 0, 1000, 400), source=1)
        key, _, path = self.save_design(w, [original, chat])
        w.layout_presets.apply(key)
        old_tile, = w.wall.tiles
        old_chat = w.wall.pane_danmaku.panels[1]
        player = w.players[old_tile] = Mock()
        tools = self.open_live_tools(w)
        QTest.mouseClick(tools.add_video, Qt.LeftButton)
        canvas = tools.canvas
        self.assertTrue(canvas.isVisible())
        self.assertFalse(canvas.mask().contains(old_tile.geometry().center()))
        start = canvas.tile_rect((470, 480, 780, 830)).topLeft().toPoint()
        end = canvas.tile_rect((470, 480, 780, 830)).bottomRight().toPoint()
        QTest.mousePress(canvas, Qt.LeftButton, pos=start)
        QTest.mouseMove(canvas, end)
        self.assertEqual(w.wall.free_page.video_count, 1)
        QTest.mouseRelease(canvas, Qt.LeftButton, pos=end)
        original_tile, added = w.wall.tiles
        self.assertIs(original_tile, old_tile)
        self.assertIs(w.players[original_tile], player)
        self.assertTrue(added.isVisible())
        self.assertFalse(canvas.isVisible() and canvas.mask().contains(added.geometry().center()))
        hit = w._content.childAt(added.mapTo(w._content, added.rect().center()))
        self.assertTrue(hit is added or added.isAncestorOf(hit))
        self.assertFalse(added.room.get('room_id'))
        self.assertIs(w.wall.pane_danmaku.panels[2], old_chat)
        self.assertIs(w.wall.pane_danmaku.target(old_chat), original_tile)
        self.assertEqual(read_drawing(path.read_text(encoding='utf-8'))[1]['横屏'], [original, chat])

        w.sidebar.add_room(dict(room_id='555', uname='新关注', live=True))
        w.start_tile.reset_mock()
        point = added.rect().center()
        for format_name, data in ((ROOM_MIME, b'555'), (vod_mime, b'fixture-vod')):
            mime = QMimeData()
            mime.setData(format_name, data)
            enter = QDragEnterEvent(point, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            drop = QDropEvent(QPointF(point), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            APP.sendEvent(added, enter)
            APP.sendEvent(added, drop)
            self.assertTrue(enter.isAccepted())
            self.assertTrue(drop.isAccepted())
        self.assertEqual(added.room['room_id'], '555')
        w.start_tile.assert_called_once_with(added)
        on_vod.assert_called_once_with(added, b'fixture-vod')

    def test_free_layout_right_click_converts_video_in_place(self):
        w = self.host(2, '2x2')
        design = [Pane('画面', 1, (0, 0, 390, 700)), Pane('画面', 2, (410, 0, 690, 620)),
                  Pane('弹幕', 1, (710, 0, 990, 450), source=2),
                  Pane('弹幕', 2, (710, 470, 990, 810), source=1)]
        key, _, path = self.save_design(w, design)
        self.assertTrue(w.layout_presets.apply(key))
        wall = w.wall
        panes = wall.pane_danmaku
        first, second = wall.tiles
        first_box, second_box = QRect(first.geometry()), QRect(second.geometry())
        compact = [replace(p, box=(p.box[0] + 5, p.box[1], p.box[2] + 5, p.box[3])) for p in design]
        collapsed = CollapsedLayout.from_panes(1.7, compact)
        wall.layout_control.commit_free_page(replace(wall.free_page, collapsed=collapsed))
        first_source, second_source = (panes.panels[cell] for cell in (2, 3))
        player = w.players[second] = Mock()
        retired = w.players[first] = Mock()
        menu = first.build_menu()
        self.addCleanup(menu.deleteLater)
        convert = next(action for action in menu.actions() if action.data() == 'switch_danmaku')

        with patch.object(w, '_show_notice') as notice:
            with patch.dict(w._pending_capture, {first: True}):
                convert.trigger()
                self.assertEqual(wall.free_page.video_count, 2)
                self.assertIn('录制', notice.call_args.args[0])
            notice.reset_mock()
            convert.trigger()
            notice.assert_not_called()

        APP.processEvents()
        page = wall.free_page
        self.assertEqual(page.video_count, 1)
        self.assertEqual([p.box for p in page.panes], [design[i].box for i in (1, 2, 3, 0)])
        self.assertEqual([p.box for p in page.collapsed.apply(page.panes)],
                         [compact[i].box for i in (1, 2, 3, 0)])
        self.assertIs(wall.tiles[0], second)
        self.assertTrue(first.isHidden())
        self.assertFalse(first.room.get('room_id'))
        retired.release.assert_called_once_with()
        self.assertIs(w.players[second], player)
        self.assertEqual(second.geometry(), second_box)
        self.assertIs(panes.panels[1], first_source)
        self.assertIs(panes.target(first_source), second)
        self.assertIs(panes.panels[2], second_source)
        self.assertIsNone(panes.target(second_source))
        converted = panes.panels[3]
        self.assertEqual(converted.geometry(), first_box)
        self.assertTrue(converted.isVisible())
        self.assertTrue(converted.source_picker.expanded)
        self.assertIsNone(panes.target(converted))
        QTest.mouseClick(converted.source_picker.buttons[second], Qt.LeftButton)
        self.assertIs(panes.target(converted), second)
        self.assertEqual(read_drawing(path.read_text(encoding='utf-8'))[1]['横屏'], design)

    def test_live_explicit_swap_keeps_video_player_and_chat_source(self):
        from ddm.widget_support import TILE_MIME
        w = self.host(2, '2x2')
        first = Pane('画面', 1, (0, 0, 390, 720))
        second = Pane('画面', 2, (410, 0, 690, 620))
        chat = Pane('弹幕', 1, (710, 0, 990, 450), source=1)
        key, _, path = self.save_design(w, [first, second, chat])
        w.layout_presets.apply(key)
        wall = w.wall
        video, source = wall.tiles
        panel = wall.pane_danmaku.panels[2]
        player = w.players[video] = Mock()
        video.set_paused(True)

        mime = QMimeData()
        mime.setData(TILE_MIME, b'102')
        point = panel.rect().center()
        APP.sendEvent(panel, QDragEnterEvent(point, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        APP.sendEvent(panel, QDropEvent(QPointF(point), Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
        self.assertIs(wall.pane_danmaku.target(panel), source)
        self.assertEqual(tuple(p.box for p in wall.free_page.panes), (first.box, second.box, chat.box))

        tools = self.open_live_tools(w)
        border = wall._pane_borders[panel]
        QTest.mouseClick(border, Qt.LeftButton, pos=QPoint(border.width() - 2, border.height() // 2))
        self.assertTrue(tools.live.exchange.isVisible())
        QTest.mouseClick(tools.live.exchange, Qt.LeftButton)
        swap = tools.live.exchange.findChild(QMenu)
        self.assertEqual(swap.title(), '与画面格换位')
        swap.actions()[0].trigger()
        swap.close()
        after = wall.free_page.panes
        self.assertEqual(tuple(p.box for p in after), (chat.box, second.box, first.box))
        self.assertIs(wall.pane_danmaku.panels[2], panel)
        self.assertIs(wall.pane_danmaku.target(panel), source)
        self.assertIs(w.players[video], player)
        self.assertTrue(video.paused)
        self.assertEqual(read_drawing(path.read_text(encoding='utf-8'))[1]['横屏'], [first, second, chat])

    def test_danmaku_drag_guides_skip_locked_free_layout_panes(self):
        w = self.host(2, '2x2')
        first = Pane('画面', 1, (0, 0, 390, 720), locked=True)
        second = Pane('画面', 2, (410, 0, 690, 620))
        chat = Pane('弹幕', 1, (710, 0, 990, 450), source=1)
        key, _, _ = self.save_design(w, [first, second, chat])
        self.assertTrue(w.layout_presets.apply(key))
        wall = w.wall
        locked, target = wall.tiles
        panel = wall.pane_danmaku.panels[2]
        origin, destination = panel.geometry(), target.geometry()
        session = w.sidebar.drag_session
        point = QPoint(26, 12)
        move = point + QPoint(25, 0)
        with patch('ddm.sidebar_drag.widget_at', return_value=panel.header) as hit:
            QTest.mousePress(panel, Qt.LeftButton, pos=point)
            event = QMouseEvent(QEvent.MouseMove, QPointF(move), QPointF(panel.mapToGlobal(move)),
                                Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
            APP.sendEvent(panel, event)
            self.assertIs(session.source, panel)
            guide = wall.snap_grid.guide
            hit.return_value = locked.video
            session.position = locked.mapToGlobal(locked.rect().center())
            session._update_target()
            self.assertEqual((guide.source, guide.target, guide.action), (origin, None, ''))
            hit.return_value = target.video
            session.position = target.mapToGlobal(target.rect().center())
            session._update_target()
            self.assertEqual((guide.source, guide.target, guide.action), (origin, destination, 'swap'))
            self.assertTrue(session.finish())
        self.assertFalse(guide.isVisible())
        self.assertEqual(panel.geometry(), destination)
        self.assertIs(wall.pane_danmaku.target(panel), locked)
        self.assertEqual(tuple(p.box for p in wall.free_page.panes), (first.box, chat.box, second.box))

    def test_chat_only_and_invalid_edit_do_not_allocate_players(self):
        w = self.host(2, '2x2')
        key, _, path = self.save_design(w, [Pane('弹幕', 3, (0, 0, 1000, 1000))])
        self.assertTrue(w.layout_presets.apply(key))
        self.assertFalse(w.wall.tiles)
        self.assertTrue(w.wall.isVisible())
        self.assertFalse(w.empty_hint.isVisible())
        self.assertEqual(w.wall.pane_danmaku.bindings(), {0: -1})
        w.add_to_wall(dict(room_id='300'))
        self.assertFalse(w.wall.tiles)
        page = w.wall.free_page
        path.write_text(encode('无效', {'横屏': [Pane('弹幕', 2, (0, 0, 1000, 1000), 9)], '竖屏': []}),
                        encoding='utf-8')
        self.assertFalse(w.layout_presets.apply(key))
        self.assertIs(w.wall.free_page, page)
        self.assertEqual(w.room_preset_snapshot()['slots'], [])
        w.layout_presets.select_builtin('2x2')
        self.assertEqual(len(w.wall.tiles), 4)
        self.assertFalse(any(t.room.get('room_id') for t in w.wall.tiles))


if __name__ == '__main__':
    unittest.main()
