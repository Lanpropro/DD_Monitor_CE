"""Notice close lifecycle regression; synthetic data, not a real-load reproduction."""
import ctypes
from contextlib import ExitStack
from ctypes import wintypes
import os
from pathlib import Path
import sys
import json
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ['DDM_NO_SAVE'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QEventLoop, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QWidget
from shiboken6 import isValid
from ddm import motion, theme
from ddm.notification_center import NotificationButton, NoticeRow
from ddm.online_ui import ResultNotice, UpdateNotice, show_result


class NoticeCloseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(theme.qss())

    def setUp(self):
        self.animation_setting = patch.object(motion, 'enabled', return_value=True)
        self.animation_setting.start()
        self.addCleanup(self.animation_setting.stop)
        self.owner = QWidget()
        self.owner.setAttribute(Qt.WA_ShowWithoutActivating)
        self.owner.setWindowFlag(Qt.WindowDoesNotAcceptFocus, True)
        self.owner.setGeometry(-13000, -13000, 1000, 800)
        self.button = NotificationButton(self.owner)
        self.owner.sidebar = SimpleNamespace(notification_button=self.button)
        self.owner.show()
        self.addCleanup(self.owner.close)

    def assert_hidden(self, notice):
        self.assertFalse(notice.isVisible())
        self.assertFalse(notice.timer.isActive())
        if self.app.platformName() == 'windows':
            native_visible = ctypes.windll.user32.IsWindowVisible
            native_visible.argtypes = (wintypes.HWND,)
            self.assertFalse(native_visible(int(notice.internalWinId())), 'Native and Qt visibility must agree')

    def test_manual_close_hides_each_notice_and_marks_the_kept_record_read(self):
        notices = []
        for index in range(4):
            show_result(self.owner, f'Fixture {index}', persistent=True)
            notice = self.owner._result_notice
            notice._motion.setCurrentTime(notice._motion.duration())
            notices.append(notice)
        self.assertEqual(len(self.button.center.entries), 4)
        for index, notice in enumerate(notices):
            _, entry = next(iter(notice._history_entries))
            self.assertTrue(entry.unread)
            with patch.object(notice, '_animate_to', wraps=notice._animate_to) as animate:
                QTest.mouseClick(notice.findChild(QPushButton, 'NoticeClose'), Qt.LeftButton)
                self.assertTrue(notice._leaving)
                self.assertTrue(notice.isVisible())
                notice._motion.setCurrentTime(notice._motion.duration())
                self.assert_hidden(notice)
                animate.assert_called_once_with(0.0, 180)
            self.assertFalse(entry.unread)
            self.assertIn(entry, self.button.center.entries)
            self.assertEqual(len(self.button.center.entries), 4)
            self.assertEqual(len(self.owner._notices), 3 - index)
            for remaining in notices[index + 1:]:
                self.assertTrue(remaining.isVisible())

    def test_live_motion_survives_stalled_animation_clock_and_interruption(self):
        notice = ResultNotice(self.owner)
        calls, frames = [], []
        notice._motion.valueChanged.connect(frames.append)
        notice.show_message('Fixture', kind='live', on_click=lambda: calls.append(1))
        self.assertEqual(notice.timer.interval(), 5000)
        self.assertEqual(notice.windowOpacity(), 0)
        self.assertEqual(notice._motion.state(), notice._motion.State.Paused)
        QTest.qWait(340)
        self.assertEqual(notice._progress, 1)
        self.assertEqual(notice.windowOpacity(), 1)
        frames.clear()
        notice.timer.timeout.emit()
        notice._motion.setCurrentTime(60)
        self.assertTrue(0 < notice.windowOpacity() < 1)
        self.assertEqual(frames, sorted(frames, reverse=True))
        progress = notice._progress
        notice.show_message('Fixture', kind='live', on_click=lambda: calls.append(1))
        self.assertEqual(notice._progress, progress)
        QTest.qWait(340)
        self.assertTrue(notice.isVisible())
        self.assertEqual(notice._progress, 1)
        notice.action.click()
        notice._open()
        self.assertEqual(calls, [1])
        self.assertTrue(notice._leaving and notice.isVisible())
        QTest.qWait(400)
        self.assertFalse(self.owner._notices)

    def test_independent_corner_stacks_follow_owner_geometry_and_motion(self):
        corners = ('top_left', 'top_right', 'bottom_left', 'bottom_right')
        stacks = {corner: [] for corner in corners}
        for _ in range(2):
            for corner in corners:
                notice = ResultNotice(self.owner)
                if corner != 'top_left':
                    notice._notice_position = corner
                notice.show_message('Fixture', persistent=True)
                notice._motion.setCurrentTime(notice._motion.duration())
                stacks[corner].append(notice)

        def check_positions():
            for corner, (first, second) in stacks.items():
                right = corner.endswith('right')
                bottom = corner.startswith('bottom')
                for notice in (first, second):
                    x = self.owner.width() - notice.width() - 16 if right else 16
                    gap = 20 if notice is first else 20 + first.height() + 8
                    y = self.owner.height() - notice.height() - gap if bottom else gap
                    self.assertEqual(notice.pos(), self.owner.mapToGlobal(QPoint(x, y)), corner)

        check_positions()
        self.owner.setGeometry(-12700, -12500, 1100, 900)
        self.app.processEvents()
        check_positions()
        for corner, (first, _) in stacks.items():
            end = first.pos()
            first._motion_frame(0.5)
            self.assertEqual(first.pos(), end + QPoint(6 if corner.endswith('right') else -6, 0))

    def test_bottom_live_closing_gap_skips_unrelated_corner(self):
        first, other, second = (ResultNotice(self.owner) for _ in range(3))
        for notice in (first, other, second):
            notice._notice_position = 'top_right' if notice is other else 'bottom_right'
            notice.show_message('Fixture', kind='live', persistent=True)
            notice._motion.setCurrentTime(notice._motion.duration())
        self.app.processEvents()
        before, other_pos, target = second.pos(), other.pos(), first.pos()
        first.dismiss()
        first._motion.setCurrentTime(first._motion.duration())
        self.assertEqual(second.pos(), before)
        self.assertFalse(other._stack_timer.isActive())
        self.assertTrue(second._stack_timer.isActive())
        QTest.qWait(300)
        self.assertEqual(other.pos(), other_pos)
        self.assertEqual(second.pos(), target)

    def test_bottom_corner_follows_fullscreen_tile_and_clears_its_controls(self):
        from ddm.widget_support import TILE_BAR_HEIGHT
        tile = QWidget()
        tile.setAttribute(Qt.WA_ShowWithoutActivating)
        tile.setGeometry(-11700, -12500, 1370, 880)
        tile.bottom = SimpleNamespace(timeline_height=24)
        tile.show()
        self.addCleanup(tile.close)
        self.owner._fullscreen_tile = tile
        notice = ResultNotice(self.owner)
        notice._notice_position = 'bottom_right'
        notice.show_message('Fixture', persistent=True)
        notice._motion.setCurrentTime(notice._motion.duration())
        for width in (1370, 980):
            tile.resize(width, 880)
            self.app.processEvents()
            offset = QPoint(width - notice.width() - 16,
                            tile.height() - notice.height() - TILE_BAR_HEIGHT - 24 - 16)
            self.assertEqual(notice.pos(), tile.mapToGlobal(offset))
        self.owner._fullscreen_tile = None
        notice.set_presentation_owner(self.owner)
        offset = QPoint(self.owner.width() - notice.width() - 16, self.owner.height() - notice.height() - 20)
        self.assertEqual(notice.pos(), self.owner.mapToGlobal(offset))

    def test_live_reflow_retargets_in_flight_and_respects_motion_setting(self):
        first, second, third = [ResultNotice(self.owner) for _ in range(3)]
        for notice in (first, second, third):
            notice.show_message('Fixture', kind='live', persistent=True)
            notice._motion.setCurrentTime(notice._motion.duration())
        self.app.processEvents()
        top, middle, bottom = (notice.y() for notice in (first, second, third))
        first.dismiss()
        first._motion.setCurrentTime(first._motion.duration())
        self.assertEqual(third.y(), bottom)
        QTest.qWait(50)
        self.assertTrue(middle < third.y() < bottom)
        before = third.y()
        second.dismiss()
        second._motion.setCurrentTime(second._motion.duration())
        self.assertEqual(third.y(), before)
        QTest.qWait(300)
        self.assertEqual(third.y(), top)
        with patch.object(motion, 'enabled', return_value=False):
            fourth = ResultNotice(self.owner)
            fourth.show_message('Fixture', kind='live')
            self.assertEqual(fourth.windowOpacity(), 1)
            third.dismiss()
            self.assertEqual(fourth.y(), top)
            fourth.dismiss()
            self.assertFalse(self.owner._notices)

    def test_native_quick_mask_recovers_in_notice_hide_and_tracks_the_remaining_notice(self):
        if self.app.platformName() != 'windows':
            self.skipTest('Requires a native Windows Quick window')
        import PySide6
        from ddm.video_danmaku_quick import QuickDanmakuLayer

        qt_dir = Path(PySide6.__file__).parent
        with os.add_dll_directory(str(qt_dir)):
            ctypes.WinDLL(str(qt_dir / 'Qt6QuickEffects.dll'))
        flags = Qt.Window | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus
        presentation = QWidget(self.owner, flags)
        presentation.setAttribute(Qt.WA_ShowWithoutActivating)
        presentation.setGeometry(QRect(self.owner.mapToGlobal(QPoint()), self.owner.size()))
        presentation.show()
        self.addCleanup(presentation.close)
        wall = QWidget(self.owner)
        wall.setGeometry(self.owner.rect())
        wall.visible_tiles = lambda: []
        wall.show()
        self.owner.wall = wall
        layer = wall._quick_danmaku_layer = QuickDanmakuLayer(wall)
        self.addCleanup(layer.window.hide)
        layer.set_presentation_window(presentation)
        group = layer.create_group(0, 0, wall.width(), wall.height(), 100, False)
        image = QImage(300, 24, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.white)
        layer.add(group, image, 30, 60, 300, 24)

        def wait_for_quick(ms):
            # Let the render thread run Python callbacks while the GUI processes events.
            loop = QEventLoop()
            QTimer.singleShot(ms, loop.quit)
            loop.exec()

        def in_mask(point):
            point = layer.window.mapFromGlobal(point)
            ratio = layer.window.devicePixelRatio()
            user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
            user32.GetWindowRgn.argtypes = (wintypes.HWND, wintypes.HRGN)
            gdi32.CreateRectRgn.argtypes = (ctypes.c_int,) * 4
            gdi32.CreateRectRgn.restype = wintypes.HRGN
            gdi32.PtInRegion.argtypes = (wintypes.HRGN, ctypes.c_int, ctypes.c_int)
            gdi32.DeleteObject.argtypes = (wintypes.HANDLE,)
            region = gdi32.CreateRectRgn(0, 0, 0, 0)
            try:
                self.assertTrue(user32.GetWindowRgn(int(layer.window.winId()), region))
                return bool(gdi32.PtInRegion(region, round(point.x() * ratio), round(point.y() * ratio)))
            finally:
                gdi32.DeleteObject(region)

        review = QWidget(self.owner, flags)
        review.setAttribute(Qt.WA_ShowWithoutActivating)
        review.setAttribute(Qt.WA_DontShowOnScreen)
        review.setGeometry(QRect(presentation.mapToGlobal(QPoint(400, 220)), presentation.size() / 3))
        self.addCleanup(review.close)
        review.show()
        QTest.qWait(20)
        native_visible = ctypes.windll.user32.IsWindowVisible
        native_visible.argtypes = (wintypes.HWND,)
        self.assertTrue(review.isVisible())
        self.assertFalse(native_visible(int(review.internalWinId() or 0)))
        center = review.frameGeometry().center()
        self.assertTrue(in_mask(center), 'A background dialog must not cut a hole in the native danmaku window')
        review.hide()
        review.setAttribute(Qt.WA_DontShowOnScreen, False)
        review.show()
        QTest.qWait(20)
        self.assertTrue(native_visible(int(review.winId())))
        self.assertFalse(in_mask(review.frameGeometry().center()), 'An opened review dialog must occlude danmaku')
        review.close()
        QTest.qWait(20)
        self.assertTrue(in_mask(center))

        for closing in ('manual', 'timeout', 'immediate'):
            with self.subTest(closing=closing):
                first, second = ResultNotice(self.owner), ResultNotice(self.owner)
                for notice in (first, second):
                    notice.show_message('Fixture', kind='live', persistent=True)
                    notice._motion.setCurrentTime(notice._motion.duration())
                wait_for_quick(20)
                old_second = second.frameGeometry().center()
                self.assertTrue(layer.window.isVisible())
                self.assertFalse(in_mask(old_second))
                if closing == 'manual':
                    QTest.mouseClick(first.findChild(QPushButton, 'NoticeClose'), Qt.LeftButton)
                elif closing == 'timeout':
                    first.timer.timeout.emit()
                else:
                    first.dismiss(animate=False)
                if closing != 'immediate':
                    self.assertTrue(first.isVisible())
                    self.assertFalse(in_mask(first.frameGeometry().center()))
                    first._motion.setCurrentTime(first._motion.duration())
                self.assert_hidden(first)
                self.assertTrue(second.isVisible())
                self.assertFalse(in_mask(second.frameGeometry().center()))
                if closing != 'immediate':
                    self.assertEqual(old_second, second.frameGeometry().center())
                    wait_for_quick(300)
                    self.assertFalse(in_mask(second.frameGeometry().center()))
                self.assertTrue(in_mask(old_second), 'The vacated region must be available after reflow')
                second.dismiss(animate=False)
                self.assertTrue(in_mask(second.frameGeometry().center()))

    def test_close_during_entrance_and_reopen_update_notice(self):
        notice = UpdateNotice(self.owner)
        notice.show_offer({'version': 'fixture'}, persistent=True)
        notice._motion.pause()
        notice._motion.setCurrentTime(40)
        QTest.mouseClick(notice.findChild(QPushButton, 'NoticeClose'), Qt.LeftButton)
        notice._motion.setCurrentTime(notice._motion.duration())
        self.assert_hidden(notice)
        notice.show_offer({'version': 'next'}, persistent=True)
        notice._motion.setCurrentTime(notice._motion.duration())
        self.assertTrue(notice.isVisible())
        self.assertEqual(notice.windowOpacity(), 1.0)
        self.assertFalse(notice._leaving)
        self.assertEqual(self.owner._notices, [notice])
        notice.dismiss(animate=False)

    def test_automatic_timeout_keeps_the_existing_exit_animation(self):
        notice = UpdateNotice(self.owner)
        notice.show_offer({'version': 'fixture'})
        notice._motion.setCurrentTime(notice._motion.duration())
        notice.timer.timeout.emit()
        self.assertTrue(notice._leaving)
        self.assertTrue(notice.isVisible())
        notice._motion.setCurrentTime(notice._motion.duration())
        self.assert_hidden(notice)

    def test_stalled_exit_still_closes_both_toast_types(self):
        # Fault injection only: pause the shared animation, keep GUI timers running.
        for notice in (UpdateNotice(self.owner), ResultNotice(self.owner)):
            if isinstance(notice, ResultNotice):
                notice.show_message('Fixture', persistent=True)
            else:
                notice.show_offer({'version': 'fixture'}, persistent=True)
            notice._motion.setCurrentTime(notice._motion.duration())
            notice.dismiss()
            notice._motion.pause()
            QTest.qWait(450)
            if isinstance(notice, ResultNotice):
                self.assertFalse(isValid(notice), 'Closed result notices must be deleted')
            else:
                self.assert_hidden(notice)
            self.assertFalse(self.owner._notices)

    def test_reopening_cancels_previous_close_deadline(self):
        for notice in (UpdateNotice(self.owner), ResultNotice(self.owner)):
            def show():
                if isinstance(notice, ResultNotice):
                    notice.show_message('Fixture', persistent=True)
                else:
                    notice.show_offer({'version': 'fixture'}, persistent=True)
            show()
            notice.dismiss()
            notice._motion.pause()
            QTest.qWait(80)
            show()
            QTest.qWait(450)
            self.assertTrue(notice.isVisible())
            self.assertFalse(notice._leaving)
            notice.dismiss(animate=False)

    def test_stalled_history_exit_removes_once_and_clear_finishes(self):
        center = self.button.center
        entries = [center.add('Fixture') for _ in range(3)]
        center.show()
        self.app.processEvents()
        rows = [center.rows[entry] for entry in entries]
        removed = []
        for row in rows:
            row.removed.connect(removed.append)
        center.clear()
        for row in rows:
            self.assertIsNotNone(row._paper, 'Exercise the animated removal path')
            row.animation.pause()
            row.remove()  # Repeated requests must not postpone removal.
        QTest.qWait(500)
        self.assertFalse(center.entries)
        self.assertFalse(center.rows)
        self.assertCountEqual(removed, entries)
        self.assertFalse(center.clear_button.isEnabled())

    def test_history_completion_is_idempotent(self):
        entry = self.button.center.add('Fixture')
        row = NoticeRow(entry, self.owner)
        removed = []
        row.removed.connect(removed.append)
        row.remove()
        row.finish_removal()
        QTest.qWait(450)
        self.assertEqual(removed, [entry])

    def test_live_artwork_callback_does_not_unconditionally_reopen_hidden_notice(self):
        room = {'room_id': '__notice_probe__', 'uname': 'Fixture'}
        show_result(self.owner, 'Live fixture', rooms=[room], kind='live', persistent=True)
        notice = self.owner._result_notice
        notice._motion.setCurrentTime(notice._motion.duration())
        QTest.mouseClick(notice.findChild(QPushButton, 'NoticeClose'), Qt.LeftButton)
        image = QPixmap(32, 16)
        image.fill(QColor('green'))
        notice.set_room_artwork(room['room_id'], image, 'covers')
        self.assertTrue(notice._leaving, 'Artwork must not cancel an already requested close')
        notice._motion.setCurrentTime(notice._motion.duration())
        self.assert_hidden(notice)
        notice.set_room_artwork(room['room_id'], image, 'covers')
        self.assert_hidden(notice)

    def test_capture_stops_at_application_quit_before_qt_children_are_deleted(self):
        from shiboken6 import delete
        from ddm.notice_diagnostics import NoticeCloseTrace
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            trace = NoticeCloseTrace(Path(directory) / 'close.jsonl')
            stack.callback(trace.stop)
            for owner, names in ((UpdateNotice, ('__init__', 'dismiss', '_motion_frame', '_motion_finished', 'showEvent', 'hideEvent')),
                                 (ResultNotice, ('show_message', 'set_room_artwork', 'set_room_avatar', '_motion_frame', 'reposition', 'paintEvent')),
                                 (NoticeRow, ('__init__', 'remove', '_frame', 'finish_removal'))):
                for name in names:
                    stack.enter_context(patch.object(owner, name, getattr(owner, name)))
            trace.install()
            notice = UpdateNotice(self.owner)
            notice.show_offer({'version': 'Fixture'}, persistent=True)
            trace.watch(notice)
            trace.record('before-quit', notice)
            self.app.aboutToQuit.emit()
            self.assertFalse(trace.timer.isActive(), 'Quit must stop capture before Qt starts destroying children')
            count = trace.count
            delete(trace.timer)
            notice.dismiss(animate=False)
            trace.watch(notice)
            trace.sample()
            trace.record('after-quit', notice)
            self.assertEqual(trace.count, count, 'Shutdown callbacks must not resume capture or touch deleted timers')

    def test_capture_is_read_only_bounded_and_does_not_record_notice_text(self):
        from ddm.notice_diagnostics import NoticeCloseTrace
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            trace = NoticeCloseTrace(Path(directory) / 'close.jsonl')
            stack.callback(trace.stop)
            trace.LIMIT = 50
            for owner, names in ((UpdateNotice, ('__init__', 'dismiss', '_motion_frame', '_motion_finished', 'showEvent', 'hideEvent')),
                                 (ResultNotice, ('show_message', 'set_room_artwork', 'set_room_avatar', '_motion_frame', 'reposition', 'paintEvent')),
                                 (NoticeRow, ('__init__', 'remove', '_frame', 'finish_removal'))):
                for name in names:
                    stack.enter_context(patch.object(owner, name, getattr(owner, name)))
            trace.install()
            notice = UpdateNotice(self.owner)
            secret_text = 'private-notice-do-not-log'
            notice.show_offer({'version': secret_text}, persistent=True)
            notice._motion.setCurrentTime(notice._motion.duration())
            self.assertFalse(trace.path.exists(), 'Idle notices must not consume the capture budget')
            before = (notice.geometry(), notice.internalWinId(), notice.mask(), notice.windowOpacity())
            trace.watch(notice)
            trace.record('read-only', notice)
            self.assertEqual(before, (notice.geometry(), notice.internalWinId(), notice.mask(), notice.windowOpacity()))
            QTest.mouseClick(notice.findChild(QPushButton, 'NoticeClose'), Qt.LeftButton)
            notice._motion.setCurrentTime(notice._motion.duration())
            self.assert_hidden(notice)
            center = self.button.center
            entry = center.add(secret_text)
            center.show()
            self.app.processEvents()
            history_row = center.rows[entry]
            QTest.mouseClick(history_row.remove_button, Qt.LeftButton)
            history_row.animation.pause()
            QTest.qWait(450)
            self.assertNotIn(entry, center.entries)
            for _ in range(60):
                trace.sample()
            rows = [json.loads(line) for line in trace.path.read_text().splitlines()]
            self.assertLessEqual(len(rows), trace.LIMIT)
            self.assertFalse(trace.timer.isActive())
            self.assertNotIn(secret_text, trace.path.read_text())
            self.assertTrue(any(row['stage'] == 'button:clicked' for row in rows))
            self.assertTrue(any(row['stage'] == 'NoticeRow.finish_removal:after'
                                and row['surface'] == 'history' for row in rows))
            hidden = [row for row in rows if row['stage'] == 'UpdateNotice._motion_finished:after']
            self.assertTrue(hidden)
            self.assertFalse(hidden[-1]['visible'])
            if self.app.platformName() == 'windows':
                self.assertFalse(hidden[-1]['native_visible'])


if __name__ == '__main__':
    unittest.main()
