"""Numeric motion capture must not touch render-thread nodes or message data."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ['DDM_NO_SAVE'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QObject, QPoint, QRect, QTimer, Qt, Signal
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from ddm.danmaku_float_window import DanmakuFloatWindow
from ddm.danmaku_diagnostics import _QuickCadence
from ddm.video_danmaku import VideoDanmaku
from ddm.video_danmaku_quick import QuickDanmakuLayer
from dev.diagnose_danmaku_motion import MotionTrace


class MotionDiagnosticsTests(unittest.TestCase):
    def test_quick_swap_timestamps_are_batched_separately_from_raster_paints(self):
        class Window(QObject):
            frameSwapped = Signal()

            def isExposed(self):
                return True

            def winId(self):
                return 123

            def devicePixelRatio(self):
                return 1.25

        overlay = Mock(comments=[object()])
        overlay.y.return_value = 10
        overlay.height.return_value = 900
        overlay.lane_height.return_value = 30
        overlay.lane_count.return_value = 12
        layer = SimpleNamespace(window=Window(), _active_groups={1},
                                parent=SimpleNamespace(video_danmaku=overlay))
        emit = Mock()
        cadence = _QuickCadence(layer, emit)
        with patch('ddm.danmaku_diagnostics.time.perf_counter', side_effect=[1, 1.020, 1.100, 2]):
            layer.window.frameSwapped.emit()
            layer.window.frameSwapped.emit()
            layer.window.frameSwapped.emit()
            emit.assert_not_called()
            cadence.sample()
            cadence.stop()
            layer.window.frameSwapped.emit()
        stage, = emit.call_args.args
        row = emit.call_args.kwargs
        self.assertEqual(stage, 'quick-cadence')
        self.assertEqual((row['swaps'], row['over_50_ms'], row['over_100_ms']), (3, 1, 0))
        self.assertEqual(row['scroll_bottom'], 370)
        self.assertEqual(row['swap_gap_ms']['max'], 80)
        self.assertEqual(len(cadence.timestamps), 0)

    def test_match_arrivals_check_projected_lane_without_an_extra_tick(self):
        app = QApplication.instance() or QApplication([])
        overlay = VideoDanmaku()
        try:
            overlay.set_native_video(False)
            overlay.raster_control.enable_motion_coalescing()
            overlay.resize(400, 200)
            overlay.active = overlay.enabled = True
            overlay._last_tick = 10.
            item = SimpleNamespace(lane=0, held=False, right=377., speed=100., motion_speed=100.)
            overlay.comments.append(item)
            self.assertFalse(overlay._lane_available(0, 0))
            with patch.object(overlay, 'isVisible', return_value=True), \
                    patch.object(overlay, 'lane_count', return_value=1), \
                    patch.object(overlay.timer, 'isActive', return_value=True), \
                    patch.object(overlay, '_tick') as tick, \
                    patch('ddm.video_danmaku.perf_counter', return_value=10.014):
                self.assertTrue(overlay.add_event({'text': 'fixture'}))
                tick.assert_not_called()
                self.assertEqual(len(overlay._pending_comments), 1)
                self.assertEqual(item.right, 377.)
                image = QImage(16, 8, QImage.Format_ARGB32)
                image.fill(Qt.white)
                self.assertTrue(overlay._admit_comment(image, (), 'fixture', Qt.white, [], False, {}))
                self.assertEqual(overlay.comments[-1].x, 400.)
        finally:
            overlay._comment_resize_timer.stop()
            overlay.comments.clear()
            overlay.close()
            overlay.deleteLater()
            app.processEvents()

    def test_match_raster_update_joins_video_or_flushes_on_timeout(self):
        app = QApplication.instance() or QApplication([])
        overlay = VideoDanmaku()
        try:
            overlay.set_native_video(False)
            raster = overlay.raster_control
            first, second = QRect(0, 0, 40, 20), QRect(0, 0, 40, 35)
            with patch.object(overlay, 'update') as update:
                raster.queue_motion_update(first)
                update.assert_called_once_with(first)
                update.reset_mock()
                join = raster.enable_motion_coalescing()
                raster.queue_motion_update(first)
                raster.queue_motion_update(second)
                update.assert_not_called()
                join()
                update.assert_called_once_with(second)
                QTest.qWait(25)
                self.assertEqual(update.call_count, 1)
                self.assertEqual(raster.joined_motion_updates, 1)
                update.reset_mock()
                raster.queue_motion_update(first)
                QTest.qWait(25)
                update.assert_called_once_with(first)
                self.assertEqual(raster.standalone_motion_updates, 1)
        finally:
            overlay.close()
            overlay.deleteLater()
            app.processEvents()

    def test_float_group_emits_one_summary_per_drag(self):
        emit = Mock()
        trace = MotionTrace('unused.jsonl', emit=emit)
        floating = Mock(_move_followers={object(): QPoint()}, property=Mock(return_value=True))
        with patch.object(QuickDanmakuLayer, '__init__'), patch.object(QuickDanmakuLayer, 'move'), \
                patch.object(trace, 'install_raster'), \
                patch.object(DanmakuFloatWindow, '_move_group') as move, \
                patch.object(DanmakuFloatWindow, '_finish_move') as finish:
            trace.install()
            DanmakuFloatWindow._move_group(floating, QPoint(10, 2))
            DanmakuFloatWindow._move_group(floating, QPoint(11, 3))
            emit.assert_not_called()
            DanmakuFloatWindow._finish_move(floating)
            self.assertEqual(move.call_count, 2)
            finish.assert_called_once_with(floating)
        emit.assert_called_once()
        self.assertEqual(emit.call_args.args, ('float-group-move',))
        row = emit.call_args.kwargs
        self.assertEqual((row['windows'], row['pointerUpdates'], row['glass']), (2, 2, True))
        self.assertGreaterEqual(row['maxMoveMs'], 0)

    def test_raster_tick_and_paint_are_counted_independently(self):
        emit = Mock()
        trace = MotionTrace('unused.jsonl', emit=emit)
        overlay = Mock(native_video=False, _quick_requested=False, _last_tick=9.984,
                       comments=[Mock(message='private')])
        overlay.timer.interval.return_value = 4
        overlay.timer.isActive.return_value = True
        clock = Mock(return_value=10)
        with patch('ddm.danmaku_diagnostics.time.perf_counter', clock), \
                patch.object(VideoDanmaku, '_tick'), patch.object(VideoDanmaku, 'paintEvent'), \
                patch.object(VideoDanmaku, '_stop_timer'):
            trace.install_raster()
            VideoDanmaku._tick(overlay)
            for offset in (.020, .050):
                clock.return_value = 10 + offset
                VideoDanmaku.paintEvent(overlay, object())
            VideoDanmaku._stop_timer(overlay)
            clock.return_value = 10.9
            VideoDanmaku.paintEvent(overlay, object())
            clock.return_value = 11.02
            overlay._last_tick = 11
            VideoDanmaku._tick(overlay)
        emit.assert_called_once()
        stage, = emit.call_args.args
        row = emit.call_args.kwargs
        self.assertEqual(stage, 'raster-cadence')
        self.assertEqual((row['ticks'], row['paints']), (2, 3))
        self.assertEqual(row['paint_gap_ms']['max'], 30)
        self.assertEqual(row['tick_gap_ms']['max'], 20)
        self.assertNotIn('private', str(row))

    def test_live_layer_sampling_is_bounded_and_preserves_items(self):
        app = QApplication.instance() or QApplication([])
        if app.platformName() != 'windows':
            self.skipTest('Native Quick window requires Windows')
        import ctypes
        import PySide6
        qt_dir = Path(PySide6.__file__).parent
        with os.add_dll_directory(str(qt_dir)):
            ctypes.WinDLL(str(qt_dir / 'Qt6QuickEffects.dll'))
        with tempfile.TemporaryDirectory() as directory:
            parent = QWidget()
            parent.setAttribute(Qt.WA_ShowWithoutActivating)
            parent.setWindowFlag(Qt.WindowDoesNotAcceptFocus, True)
            parent.setGeometry(-14000, -14000, 800, 500)
            parent.show()
            parent.winId()
            layer = QuickDanmakuLayer(parent)
            trace = MotionTrace(Path(directory) / 'motion.jsonl')
            trace.LIMIT = 10
            group = layer.create_group(0, 0, 800, 500)
            image = QImage(100, 30, QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.white)
            identifier = layer.add(group, image, 600, 30, 100, 30, 80)
            item = layer.items[identifier]['item']
            children = list(item.childItems())
            trace.attach(layer)
            try:
                QTest.qWait(150)
                layer.set_group_active(group, False)
                layer.window.hide()
                QTest.qWait(150)
                layer.set_group_active(group, True)
                layer.show()
                QTest.qWait(150)
                self.assertEqual(item.childItems(), children, 'No render-thread probes may be attached')
                self.assertEqual(set(layer.items), {identifier})
                self.assertIs(layer.items[identifier]['item'], item)
                timer = layer.findChildren(QTimer)[-1]
                for _ in range(30):
                    timer.timeout.emit()
                rows = [json.loads(line) for line in trace.path.read_text().splitlines()]
                self.assertEqual(len(rows), trace.LIMIT)
                self.assertTrue(any(row['stage'] == 'sample' for row in rows))
                self.assertTrue(all(row['session'] == trace.session for row in rows))
                self.assertFalse(timer.isActive())
                for row in rows:
                    self.assertFalse({'text', 'message', 'cookie', 'frames'} & row.keys())
                trace.arm()
                self.assertTrue(timer.isActive(), 'A later user marker must restart bounded sampling')
                for _ in range(30):
                    timer.timeout.emit()
                self.assertFalse(timer.isActive())
                self.assertEqual(len(trace.path.read_text().splitlines()), trace.LIMIT * 2)
            finally:
                layer.remove_group(group)
                layer.window.hide()
                parent.close()
                layer.window.destroy()
                app.processEvents()


if __name__ == '__main__':
    unittest.main()
