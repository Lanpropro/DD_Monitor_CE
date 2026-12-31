"""Wide/narrow settings geometry, existing controls and plugin grid compatibility."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QBoxLayout, QCheckBox, QDialog, QLabel, QLineEdit, QPushButton, QScrollArea, QWidget
from PySide6.QtTest import QTest
from ddm import config, theme
from ddm.dialogs import SettingsDialog
from ddm.ui import SettingsSurface

APP = QApplication.instance() or QApplication([])


def settle():
    for _ in range(8):
        APP.processEvents()


class SettingsGenieTests(unittest.TestCase):
    def setUp(self):
        from ddm import settings_genie_glass
        self.create_layer = settings_genie_glass.create
        self.layer = self.enterContext(patch('ddm.settings_genie_glass.create', return_value=None))
        self.dialog = SettingsDialog(dict(config.DEFAULT_SETTINGS), {}, preview=True)
        self.dialog.setStyleSheet(theme.qss())
        self.dialog.set_host_layout(False)
        self.origin = (self.dialog.screen().geometry().bottomLeft() + QPoint(26, -40)).toTuple()

    def tearDown(self):
        from ddm.settings_genie import _Sheet
        if self.dialog is not None:
            self.dialog.close()
            self.dialog.deleteLater()
        if _Sheet.active is not None:
            _Sheet.active.finish()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        settle()

    @patch('ddm.motion.enabled', return_value=True)
    def test_gear_animation_restores_input_and_outlives_close(self, _enabled):
        from ddm.settings_genie import SettingsGenie, _Sheet
        genie = SettingsGenie.attach(self.dialog, self.origin)
        stages = []
        genie.motionStarted.connect(stages.append)
        genie.restored.connect(lambda: stages.append(self.dialog.windowOpacity()))
        self.dialog.show()
        settle()
        sheet = _Sheet.active
        self.assertEqual(sheet.mapToGlobal(sheet.origin).toTuple(), self.origin)
        scale = self.dialog.devicePixelRatioF()
        base = self.dialog.screen().geometry().topLeft()
        self.assertEqual((sheet.target.topLeft() * scale).toPoint() + (sheet.pos() - base) * scale,
                         (self.dialog.pos() - base) * scale)
        self.assertEqual(sheet.target.size().toSize(), self.dialog.size())
        self.assertFalse(self.dialog.updatesEnabled())
        self.assertEqual(sheet.animation.duration(), 220)
        self.assertEqual(stages, [220])
        self.assertEqual(sheet.animation.updateInterval(),
                         max(6, round(1000 / max(60, self.dialog.screen().refreshRate()))))
        sheet.animation.setCurrentTime(150)
        self.assertFalse(sheet.grab().isNull())
        self.assertEqual(self.dialog.windowOpacity(), 0)
        # A late tick may go straight from a deformed frame to finished.
        with patch.object(sheet, 'repaint', wraps=sheet.repaint) as repaint:
            sheet.animation.setCurrentTime(220)
            repaint.assert_called_once_with()
        self.assertTrue(self.dialog.updatesEnabled())
        self.assertIsNone(_Sheet.active)
        self.assertEqual(self.dialog.windowOpacity(), 1)
        self.assertEqual(stages, [220, 1.])
        self.dialog.nav.setCurrentRow(self.dialog.PAGE_INDEX['danmaku'])
        with patch.object(self.dialog.auto_save, 'request_close', return_value=False):
            self.dialog.window_header.close_button.click()
        self.assertTrue(self.dialog.isVisible())
        self.assertIsNone(_Sheet.active)
        captures = []
        handoff = []
        self.dialog.aboutToFinish.connect(lambda: handoff.append(any(
            isinstance(w, _Sheet) and w.isVisible() for w in APP.topLevelWidgets())))
        grab = self.dialog.grab

        def capture():
            captures.append(self.dialog.isVisible())
            return grab()

        with patch.object(self.dialog, 'grab', capture):
            self.dialog.window_header.close_button.click()
        self.assertEqual(captures, [True])
        if APP.platformName() == 'windows':
            self.assertEqual(handoff, [True])
        self.assertFalse(self.dialog.isVisible())
        self.assertEqual(_Sheet.active.animation.duration(), 208)
        prepared = []
        SettingsGenie.after_close(lambda: prepared.append(_Sheet.active))
        self.assertEqual(prepared, [])
        self.dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        settle()
        _Sheet.active.animation.setCurrentTime(208)
        self.assertIsNone(_Sheet.active)
        self.assertEqual(prepared, [None])
        SettingsGenie.after_close(lambda: prepared.append(_Sheet.active))
        self.assertEqual(prepared, [None, None])
        self.dialog = None

    @patch('ddm.motion.enabled', return_value=True)
    @patch('ddm.settings_window.apply_blur', return_value=True)
    @patch('ddm.settings_genie.apply_blur', return_value=True)
    def test_glass_tracks_window_in_both_directions_above_host(self, blur, _frame, _enabled):
        from ddm.settings_genie import SettingsGenie, _Sheet
        host = QWidget()
        self.addCleanup(host.close)
        host.show()
        self.dialog.winId()
        self.dialog.windowHandle().setTransientParent(host.windowHandle())
        self.dialog.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': 36})
        SettingsGenie.attach(self.dialog, self.origin)
        self.dialog.show()
        settle()
        opening = _Sheet.active
        self.assertIs(opening.windowHandle().transientParent(), host.windowHandle())
        blur.assert_called_once_with(opening, True)
        self.assertTrue(opening.windowHandle().mask().isEmpty())
        opening.animation.setCurrentTime(110)
        middle = opening.geometry()
        self.assertLess(middle.width(), self.dialog.width())
        self.assertLess(middle.height(), self.dialog.height())
        self.assertEqual(self.dialog.windowOpacity(), 0.)
        opening.animation.setCurrentTime(215)
        self.assertEqual(opening.geometry(), self.dialog.geometry())
        opening.animation.setCurrentTime(220)
        self.assertIsNone(_Sheet.active)
        self.assertEqual(self.dialog.windowOpacity(), 1.)
        submitted = []
        present = _Sheet._present_close_frame

        def submit(sheet):
            present(sheet)
            submitted.append((self.dialog.isVisible(), sheet.isVisible(), sheet.progress))

        with patch.object(_Sheet, '_present_close_frame', submit):
            QTest.keyClick(self.dialog, Qt.Key_Escape)
        self.assertEqual(submitted, [(True, False, 1.)] if APP.platformName() == 'windows' else [])
        closing = _Sheet.active
        self.assertIsNot(closing, opening)
        self.assertFalse(opening.isVisible())
        blur.assert_called_with(closing, True)
        self.assertEqual(blur.call_count, 2)
        self.assertEqual(closing.geometry(), self.dialog.geometry())
        self.assertEqual(closing.windowOpacity(), 1.)
        self.dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.dialog = None
        self.assertIs(closing.windowHandle().transientParent(), host.windowHandle())
        self.assertTrue(closing.testAttribute(Qt.WA_ShowWithoutActivating))
        self.assertTrue(closing.windowFlags() & Qt.WindowTransparentForInput)
        self.assertFalse(closing.windowFlags() & Qt.WindowStaysOnTopHint)
        settle()
        closing.animation.setCurrentTime(104)
        self.assertEqual(closing.progress, .5)
        self.assertEqual(closing.geometry(), middle)
        closing.animation.setCurrentTime(208)
        self.assertIsNone(_Sheet.active)

    @patch('ddm.motion.enabled', return_value=True)
    def test_escape_reverses_and_reopen_clears_old_sheet(self, _enabled):
        from ddm.settings_genie import SettingsGenie, _Sheet
        SettingsGenie.attach(self.dialog, self.origin)
        self.dialog.show()
        settle()
        sheet = _Sheet.active
        sheet.animation.setCurrentTime(55)
        forward = sheet.grab().toImage()
        sheet.animation.setCurrentTime(110)
        QTest.keyClick(self.dialog, Qt.Key_Escape)
        self.assertFalse(self.dialog.isVisible())
        self.assertTrue(self.dialog.updatesEnabled())
        self.assertEqual(sheet.animation.duration(), 104)
        prepared = []
        SettingsGenie.after_close(lambda: prepared.append(True))
        sheet.animation.setCurrentTime(52)
        self.assertEqual(sheet.grab().toImage(), forward)
        SettingsGenie.attach(self.dialog, self.origin)
        self.dialog.show()
        self.assertFalse(sheet.isVisible())
        self.dialog.reject()
        settle()
        self.assertEqual(prepared, [])
        self.assertIsNone(_Sheet.active)
        self.assertEqual(self.dialog.windowOpacity(), 1)

    @patch('ddm.motion.enabled', return_value=True)
    def test_input_finishes_opening_before_wheel_reaches_frozen_page(self, _enabled):
        from ddm.settings_genie import SettingsGenie, _Sheet
        SettingsGenie.attach(self.dialog, self.origin)
        self.dialog.show()
        settle()
        self.assertIsNotNone(_Sheet.active)
        self.assertFalse(self.dialog.updatesEnabled())
        event = QWheelEvent(QPointF(40, 40), QPointF(40, 40), QPoint(0, 0), QPoint(0, 120),
                            Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
        from PySide6.QtWidgets import QScrollBar
        bar = QScrollBar(Qt.Vertical, self.dialog)
        bar.setRange(0, 100)
        bar.setValue(50)
        bar.show()
        delivered = []
        bar.valueChanged.connect(lambda _: delivered.append(self.dialog.updatesEnabled()))
        QApplication.sendEvent(bar, event)
        self.assertEqual(delivered, [True])
        self.assertTrue(self.dialog.updatesEnabled())
        self.assertEqual(self.dialog.windowOpacity(), 1.)
        self.assertIsNone(_Sheet.active)

    @patch('ddm.motion.enabled', return_value=True)
    def test_first_child_click_before_capture_cancels_opening(self, _enabled):
        from ddm.settings_genie import SettingsGenie, _Sheet
        from PySide6.QtWidgets import QPushButton
        from PySide6.QtTest import QTest
        button = QPushButton(self.dialog)
        clicks = []
        button.clicked.connect(lambda: clicks.append(self.dialog.updatesEnabled()))
        SettingsGenie.attach(self.dialog, self.origin)
        self.dialog.show()
        QTest.mouseClick(button, Qt.LeftButton)
        settle()
        self.assertEqual(clicks, [True])
        self.assertIsNone(_Sheet.active)
        self.assertEqual(self.dialog.windowOpacity(), 1.)

    def test_immediate_minimize_releases_pending_overlays_once(self):
        from ddm.settings_process import PREFIX, SettingsProcess
        client = SettingsProcess(self.dialog)
        client.visible = True
        remaps = []
        client.occlusionChanged.connect(lambda: remaps.append(client.occlusion.isEmpty()))
        window = (PREFIX + '{"kind":"window","hwnd":42}\n').encode()
        minimized = (PREFIX + '{"kind":"occlusion","rect":[]}\n').encode()
        with patch.object(client.process, 'readAllStandardOutput', side_effect=[window, minimized, minimized]):
            client._read()
            self.assertEqual(remaps, [])
            client._read()
            self.assertEqual(remaps, [True])
            client._read()
            self.assertEqual(remaps, [True])

    @patch('ddm.motion.enabled', return_value=True)
    def test_host_pulses_without_placeholder_and_escape_cancels(self, _enabled):
        from types import SimpleNamespace
        from PySide6.QtGui import QKeySequence, QShortcut
        from ddm.settings_genie import _Sheet
        from ddm.settings_process import SettingsProcess
        host = QWidget()
        host.sidebar = SimpleNamespace(settings_button=QPushButton(host))
        shortcut = QShortcut(QKeySequence('Esc'), host)
        triggered = []
        shortcut.activated.connect(lambda: triggered.append(True))
        host.show()
        host.activateWindow()
        settle()
        client = SettingsProcess(host)
        button = host.sidebar.settings_button
        with patch.object(client, 'warm'), patch('ddm.dock_feedback.attach') as feedback:
            client.open({'settings_panel_motion': False}, {})
            feedback.assert_not_called()
            self.assertNotIn('settings_origin', client.pending)
            self.assertFalse(client._opening)
            client.dismiss()
            client.open({}, {})
            self.assertTrue(client._opening)
            self.assertIsNone(_Sheet.active)
            self.assertEqual(button.mapToGlobal(button.rect().center()).toTuple(), client.pending['settings_origin'])
            client.open({}, {})
            feedback.assert_called_once_with(button)
            feedback.return_value.pulse.assert_called_once_with()
            QTest.keyClick(host, Qt.Key_Escape)
            self.assertEqual(triggered, [])
            self.assertIsNone(client.pending)
            if host.isActiveWindow():
                QTest.keyClick(host, Qt.Key_Escape)
                self.assertEqual(triggered, [True])
            self.assertFalse(client._opening)
            client.open({}, {}, page='general')
            self.assertNotIn('settings_origin', client.pending)
            self.assertIsNone(_Sheet.active)
            client.dismiss()
            client.open({}, {})
            client.stop()
            self.assertFalse(client._opening)
            self.assertIsNone(_Sheet.active)
        host.close()

    @patch('ddm.motion.enabled', return_value=True)
    @patch('ddm.settings_window.apply_blur', return_value=True)
    @patch('ddm.settings_genie.apply_blur', return_value=True)
    def test_both_directions_use_current_controls_and_glass_at_native_size(self, _sheet, _blur, _enabled):
        from ddm.settings_genie import SettingsGenie, _Sheet
        self.dialog.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': 36})
        self.dialog.general_page.volume_slider.setValue(18)
        SettingsGenie.attach(self.dialog, self.origin)
        with patch.object(self.dialog, 'grab', wraps=self.dialog.grab) as grab:
            self.dialog.show()
            settle()
            grab.assert_called_once_with()
        sheet = _Sheet.active
        self.assertEqual(sheet.picture.deviceIndependentSize().toSize(), self.dialog.size())
        self.assertEqual(sheet.picture.devicePixelRatioF(), self.dialog.devicePixelRatioF())
        self.assertAlmostEqual(sheet.picture.toImage().pixelColor(25, 60).alpha(), 92, delta=1)
        if not self.dialog._native_corners:
            self.assertEqual(sheet.picture.toImage().pixelColor(0, 0).alpha(), 0)
        sheet.animation.setCurrentTime(sheet.animation.duration() - 2)
        # A later grab of the dialog may already include a new keyboard focus ring.
        # Compare the actual aligned frame against the original controls instead.
        from PySide6.QtCore import QRect
        offset = (sheet.target.topLeft() * sheet.devicePixelRatioF()).toPoint()
        frame = sheet.grab().toImage().copy(QRect(offset, sheet.picture.size()))
        self.assertEqual(frame, sheet.picture.toImage())
        self.assertEqual(sheet.windowOpacity(), 1)
        self.assertEqual(self.dialog.windowOpacity(), 0)
        sheet.animation.setCurrentTime(sheet.animation.duration())
        self.assertEqual(self.dialog.general_page.volume_slider.value(), 18)
        self.assertIsNone(_Sheet.active)
        live = self.dialog.grab()
        self.assertAlmostEqual(live.toImage().pixelColor(25, 60).alpha(), 92, delta=1)
        # The title and its transparency must survive the handoff unchanged.
        title = self.dialog.window_header.breadcrumb
        scale = sheet.picture.devicePixelRatioF()
        area = QRect(title.mapTo(self.dialog, QPoint()) * scale, title.size() * scale)
        self.assertEqual(sheet.picture.toImage().copy(area), live.toImage().copy(area))
        self.dialog.reject()
        self.assertEqual(_Sheet.active.picture.deviceIndependentSize().toSize(), self.dialog.size())
        self.assertEqual(_Sheet.active.picture.devicePixelRatioF(), self.dialog.devicePixelRatioF())
        self.assertAlmostEqual(_Sheet.active.picture.toImage().pixelColor(25, 60).alpha(), 92, delta=1)

    @patch('ddm.motion.enabled', return_value=True)
    @patch('ddm.settings_window.apply_blur', return_value=True)
    @patch('ddm.settings_genie.apply_blur', return_value=True)
    def test_glass_escape_retraces_bounds_without_restarting_blur(self, blur, _frame, _enabled):
        from ddm.settings_genie import SettingsGenie, _Sheet
        self.dialog.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': 10})
        SettingsGenie.attach(self.dialog, self.origin)
        self.dialog.show()
        settle()
        sheet = _Sheet.active
        sheet.animation.setCurrentTime(55)
        early = sheet.geometry()
        sheet.animation.setCurrentTime(110)
        middle = sheet.geometry()
        QTest.keyClick(self.dialog, Qt.Key_Escape)
        self.assertEqual(sheet.geometry(), middle)
        sheet.animation.setCurrentTime(52)
        self.assertEqual(sheet.geometry(), early)
        self.assertLess(early.width(), middle.width())
        blur.assert_called_once_with(sheet, True)

    @patch('ddm.motion.enabled', return_value=True)
    @patch('ddm.settings_window.apply_blur', return_value=True)
    @patch('ddm.settings_genie.apply_blur', return_value=False)
    def test_failed_animation_blur_keeps_live_glass(self, _sheet, _frame, _enabled):
        from ddm.settings_genie import SettingsGenie, _Sheet
        self.dialog.set_material({'settings_glass_enabled': True})
        SettingsGenie.attach(self.dialog, self.origin)
        self.dialog.show()
        settle()
        self.assertIsNone(_Sheet.active)
        self.assertTrue(self.dialog._native_glass)
        self.assertTrue(self.dialog.updatesEnabled())
        self.assertEqual(self.dialog.windowOpacity(), 1.)
        self.dialog.reject()
        self.assertIsNone(_Sheet.active)

    @patch('ddm.motion.enabled', return_value=True)
    @patch('ddm.settings_window.apply_blur', return_value=True)
    @patch('ddm.settings_genie.apply_blur')
    def test_composition_bends_glass_and_controls_and_never_shows_two_close_layers(self, blur, *_):
        from unittest.mock import Mock
        from ddm.settings_genie import SettingsGenie, _Sheet
        frames = []

        def create(sheet, picture):
            self.assertAlmostEqual(picture.toImage().pixelColor(25, 60).alpha(), 92, delta=1)
            layer = Mock()
            layer.draw.side_effect = lambda strips, alpha: frames.append(
                (list(strips), alpha, self.dialog.isVisible(), sheet.isVisible()))
            return layer

        self.layer.side_effect = create
        self.dialog.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': 36})
        SettingsGenie.attach(self.dialog, self.origin)
        self.dialog.show()
        settle()
        sheet = _Sheet.active
        sheet.animation.setCurrentTime(110)
        middle = frames[-1][0]
        self.assertGreater(len(middle), 100)
        self.assertGreater(len({r[1] for r in middle}), 10)
        self.assertTrue(all(a[2] == b[0] for a, b in zip(middle, middle[1:])))
        sheet.animation.setCurrentTime(220)
        aligned = frames[-1][0]
        self.assertEqual(len(aligned), 1)
        x, y = (sheet.target.topLeft() * sheet.devicePixelRatioF()).toPoint().toTuple()
        w, h = sheet.picture.size().toTuple()
        self.assertEqual(aligned[0], (x, y, x + w, y + h, 0, w))
        sheet.layer.close.assert_called_once_with()
        self.assertIsNone(_Sheet.active)
        QTest.keyClick(self.dialog, Qt.Key_Escape)
        closing = _Sheet.active
        self.assertFalse(self.dialog.isVisible())
        self.assertTrue(closing.isVisible())
        if APP.platformName() == 'windows':
            self.assertEqual(frames[-1], (aligned, 1., True, False))
        settle()
        closing.animation.setCurrentTime(104)
        self.assertEqual(frames[-1], (middle, 1., False, True))
        closing.animation.setCurrentTime(208)
        closing.layer.close.assert_called_once_with()
        blur.assert_not_called()

    @unittest.skipUnless(APP.platformName() == 'windows', 'requires Windows composition')
    @patch('ddm.motion.enabled', return_value=True)
    def test_native_glass_precommits_at_the_final_physical_position(self, _enabled):
        import ctypes
        from ctypes import wintypes
        from ddm.settings_genie import SettingsGenie, _Sheet
        from ddm.settings_genie_glass import _library
        if _library() is None:
            self.skipTest('requires DDMonitorGenie.dll on Windows 11')

        def rect(widget):
            bounds = wintypes.RECT()
            self.assertTrue(ctypes.windll.user32.GetWindowRect(
                wintypes.HWND(int(widget.winId())), ctypes.byref(bounds)))
            return bounds.left, bounds.top, bounds.right, bounds.bottom

        self.layer.side_effect = self.create_layer
        self.dialog.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': 36})
        SettingsGenie.attach(self.dialog, self.origin)
        self.dialog.show()
        settle()
        opening = _Sheet.active
        self.assertIsNotNone(opening.layer)
        opening.animation.setCurrentTime(110)
        opening.animation.setCurrentTime(220)
        self.assertIsNone(_Sheet.active)
        from PySide6.QtGui import QBackingStore
        expected = rect(self.dialog)
        submitted = []
        flushed = []
        present = _Sheet._present_close_frame
        flush = QBackingStore.flush

        def record_flush(store, region, window):
            flush(store, region, window)
            flushed.append((self.dialog.isVisible(), window.isVisible(), store.size(), region.boundingRect()))

        def submit(sheet):
            present(sheet)
            left, top, right, bottom, _, _ = next(sheet._strips())
            x, y, _, _ = rect(sheet)
            submitted.append((sheet.isVisible(), (x + left, y + top, x + right, y + bottom)))

        # Qt's Hide event arrives after the native dialog has disappeared.
        # The first animation frame must already be the sole visible HWND.
        handoff = []
        genie = self.dialog.findChild(SettingsGenie)

        def visible(widget):
            return bool(ctypes.windll.user32.IsWindowVisible(wintypes.HWND(int(widget.winId()))))

        self.dialog.aboutToFinish.connect(
            lambda: handoff.append((visible(self.dialog), visible(genie.closing))))
        with patch.object(QBackingStore, 'flush', record_flush), patch.object(_Sheet, '_present_close_frame', submit):
            self.dialog.reject()
        self.assertEqual(submitted, [(False, expected)])
        self.assertEqual(handoff, [(False, True)])
        closing = _Sheet.active
        self.assertEqual(flushed, [(True, False, closing.size(), closing.rect())])
        self.assertIsNotNone(_Sheet.active.layer)
        self.assertFalse(self.dialog.isVisible())
        self.assertTrue(_Sheet.active.isVisible())

    @patch('ddm.motion.enabled', return_value=True)
    @patch('ddm.settings_window.apply_blur', return_value=True)
    def test_glass_device_loss_restores_real_controls(self, *_):
        from unittest.mock import Mock
        from ddm.settings_genie import SettingsGenie, _Sheet
        self.layer.return_value = Mock()
        self.dialog.set_material({'settings_glass_enabled': True})
        SettingsGenie.attach(self.dialog, self.origin)
        self.dialog.show()
        settle()
        sheet = _Sheet.active
        sheet.layer.draw.side_effect = OSError('device removed')
        sheet.animation.setCurrentTime(100)
        self.assertIsNone(_Sheet.active)
        self.assertTrue(self.dialog.updatesEnabled())
        self.assertEqual(self.dialog.windowOpacity(), 1.)
        self.layer.return_value = None

    @patch('ddm.motion.enabled', return_value=True)
    def test_slow_open_keeps_motion_and_escape_during_handoff_reverses(self, _enabled):
        from ddm.settings_genie import SettingsGenie, _Sheet
        SettingsGenie.attach(self.dialog, self.origin, started=0.)
        self.dialog.show()
        settle()
        sheet = _Sheet.active
        self.assertEqual(sheet.animation.duration(), 148)
        sheet.animation.setCurrentTime(144)
        self.assertEqual(self.dialog.windowOpacity(), 0)
        QTest.keyClick(self.dialog, Qt.Key_Escape)
        self.assertFalse(self.dialog.isVisible())
        self.assertEqual(sheet.windowOpacity(), 1)
        self.assertEqual(self.dialog.windowOpacity(), 1)
        sheet.animation.setCurrentTime(sheet.animation.duration())
        self.assertIsNone(_Sheet.active)

    @patch('ddm.motion.enabled', return_value=True)
    def test_escape_before_capture_leaves_no_sheet(self, _enabled):
        from ddm.settings_genie import SettingsGenie, _Sheet
        SettingsGenie.attach(self.dialog, self.origin)
        self.dialog.show()
        QTest.keyClick(self.dialog, Qt.Key_Escape)
        settle()
        self.assertFalse(self.dialog.isVisible())
        self.assertTrue(self.dialog.updatesEnabled())
        self.assertEqual(self.dialog.windowOpacity(), 1)
        self.assertIsNone(_Sheet.active)

    def test_edge_starts_pinned_and_ends_at_actual_bounds(self):
        from PySide6.QtCore import QRect
        from ddm.settings_genie import _edge
        target = QRect(-1650, 100, 1200, 800)
        for origin in (QPoint(-1900, 970), QPoint(-180, 30), QPoint(-1050, 26)):
            edges = [_edge(.26, i / 100, origin, target)[0] for i in range(101)]
            self.assertEqual(edges, sorted(edges))
            self.assertEqual(_edge(0, .5, origin, target), (origin.x(), origin.y() - 8, 16))
            self.assertEqual(_edge(1, 0, origin, target), (-1650, 100, 800))
            self.assertEqual(_edge(1, 1, origin, target), (-450, 100, 800))

    def test_near_edge_lags_without_jumping_at_either_end(self):
        from PySide6.QtCore import QRect
        from ddm.settings_genie import _edge
        origin = QPoint(0, 1100)
        target = QRect(650, 0, 1200, 800)
        for u in (0., .5, 1.):
            xs = [_edge(i / 40, u, origin, target)[0] for i in range(41)]
            self.assertEqual(xs, sorted(xs))
            self.assertEqual(xs[-2], xs[-1])
            self.assertLess(max(b - a for a, b in zip(xs, xs[1:])), .05 * (xs[-1] - xs[0]))
        self.assertEqual(_edge(.18, 0, origin, target), _edge(0, 0, origin, target))
        self.assertGreater(_edge(.18, 1, origin, target)[0], _edge(0, 1, origin, target)[0])

    @patch('ddm.motion.enabled', return_value=True)
    def test_panel_preference_skips_genie_and_applies_before_close(self, _enabled):
        from ddm.settings_genie import SettingsGenie, _Sheet
        self.dialog.set_material({'settings_panel_motion': False})
        SettingsGenie.attach(self.dialog, self.origin)
        self.assertIsNone(self.dialog.findChild(SettingsGenie))
        self.dialog.set_material({'settings_panel_motion': True})
        SettingsGenie.attach(self.dialog, self.origin)
        self.dialog.show()
        settle()
        sheet = _Sheet.active
        sheet.animation.setCurrentTime(sheet.animation.duration())
        self.dialog.nav.setCurrentRow(1)
        self.dialog.appearance_page.material_editor.controls['settings_panel_motion'].click()
        self.assertFalse(self.dialog.property('settings_panel_motion'))
        self.dialog.reject()
        self.assertIsNone(_Sheet.active)

    def test_hidden_gear_and_reduced_motion_skip_animation(self):
        from ddm.settings_genie import SettingsGenie, _Sheet, button_center
        button = QPushButton()
        from types import SimpleNamespace
        host = SimpleNamespace(sidebar=SimpleNamespace(settings_button=button))
        self.assertIsNone(button_center(host))
        button.show()
        self.assertEqual(button_center(host), button.mapToGlobal(button.rect().center()).toTuple())
        button.close()
        with patch('ddm.motion.enabled', return_value=False):
            SettingsGenie.attach(self.dialog, self.origin)
            self.dialog.show()
            settle()
            self.assertIsNone(_Sheet.active)
            self.assertEqual(self.dialog.windowOpacity(), 1)


class SettingsLayoutTests(unittest.TestCase):
    def setUp(self):
        self.dialog = SettingsDialog(dict(config.DEFAULT_SETTINGS), {}, preview=True)
        self.assertEqual(self.dialog.property('skinPart'), 'settings')
        self.dialog.setAttribute(Qt.WA_DontShowOnScreen)
        self.dialog.setStyleSheet(theme.qss())
        self.dialog.show()
        self.dialog.resize(1200, 800)
        settle()

    def tearDown(self):
        self.dialog.close()
        self.dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        settle()

    def page(self, index):
        if isinstance(index, str):
            index = self.dialog.PAGE_INDEX[index]
        self.dialog.nav.setCurrentRow(index)
        settle()
        return self.dialog.general_page if index == 0 else self.dialog._loaded_pages[index]

    def test_wide_pages_use_two_columns_and_same_control_objects(self):
        for index in (0, 'danmaku', 'recording', 'notifications', 'shortcuts'):
            with self.subTest(page=index):
                page = self.page(index)
                self.assertEqual(page.sections.columns, 2)
                for _key, card, _wide in page.sections.entries:
                    self.assertIsInstance(card, SettingsSurface)
                left, right = [widget for _key, widget, wide in page.sections.entries if not wide][:2]
                self.assertEqual(left.y(), right.y())
                self.assertLess(left.geometry().right(), right.x())
                self.assertGreaterEqual(left.width(), 400)
                self.assertGreaterEqual(right.width(), 400)
                if index == 'notifications':
                    heading = page.sections.section('live').layout().itemAt(0).widget()
                    self.assertLess(heading.height(), heading.fontMetrics().height() * 2)

    def test_viewing_options_expand_and_collapse_in_the_visible_general_page(self):
        page = self.page(0)
        page.bili_viewing_report.setChecked(True)
        scope = page.bili_viewing_scope
        options = page.viewing_options
        card = page.sections.section('viewing')
        limit = page.bili_viewing_stop_at_limit
        footer = card.grid.itemAtPosition(4, 0).widget()
        scroll = self.dialog.general_scroll

        def check_expanded():
            settle()
            self.assertTrue(options.isVisible())
            self.assertTrue(limit.isVisible())
            self.assertLess(scope.geometry().bottom(), limit.y())
            self.assertLess(limit.geometry().bottom(), options.y())
            rows = (options.order, options.strategy, options.edit, options.hint)
            for upper, lower in zip(rows, rows[1:]):
                self.assertLess(upper.geometry().bottom(), lower.y())
            self.assertLess(options.hint.geometry().bottom(), options.height())
            self.assertLess(options.geometry().bottom(), footer.y())
            for label in (options.hint, footer):
                self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
            scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
            settle()
            self.assertLess(footer.mapTo(scroll.viewport(), footer.rect().bottomLeft()).y(),
                            scroll.viewport().height())

        for width, height in ((1200, 800), (760, 650)):
            with self.subTest(width=width):
                self.dialog.resize(width, height)
                settle()
                collapsed = card.height()
                scope.buttons['all'].click()
                check_expanded()
                self.assertGreater(card.height(), collapsed)
                options.order.setCurrentIndex(options.order.findData('remaining'))
                options.strategy.buttons['round'].click()
                check_expanded()
                scope.buttons['main'].click()
                settle()
                self.assertFalse(options.isVisible())
                self.assertEqual(card.height(), collapsed)
                scope.buttons['all'].click()
                check_expanded()
                scope.buttons['main'].click()
                options.restore({})

    def test_narrow_pages_stack_without_horizontal_scroll_and_keep_edits(self):
        for index in (0, 'danmaku', 'recording', 'notifications', 'shortcuts'):
            page = self.page(index)
            before = page.values()
            self.dialog.resize(760, 650)
            settle()
            with self.subTest(page=index):
                self.assertEqual(self.dialog.width(), 760)
                self.assertEqual(page.sections.columns, 1)
                left, right = [widget for _key, widget, wide in page.sections.entries if not wide][:2]
                self.assertLess(left.geometry().bottom(), right.y())
                self.assertEqual(page.values(), before)
                scroll = self.dialog.general_scroll if index == 0 else getattr(page, 'scroll', None)
                if isinstance(scroll, QScrollArea):
                    self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
            self.dialog.resize(1200, 800)
            settle()

    def test_segmented_window_actions_and_compact_widths(self):
        page = self.dialog.general_page
        options, interface = page.window_options, page.interface
        self.assertEqual(options.close_behavior.width(), interface.card_layout.width())
        self.assertEqual(interface.wheel_speed.width(), theme.SETTINGS_STEPPER_WIDTH)
        options.close_behavior.buttons['exit'].click()
        self.assertEqual(page.values()['close_behavior'], 'exit')
        self.page('wall')
        page.fullscreen_close_action.buttons['exit_fullscreen'].click()
        self.assertEqual(page.values()['fullscreen_close_action'], 'exit_fullscreen')
        page.reset('wall')
        self.assertEqual(page.values()['fullscreen_close_action'], config.DEFAULT_SETTINGS['fullscreen_close_action'])
        self.assertEqual(page.values()['close_behavior'], 'exit')

    def test_general_reset_and_released_plugin_insertion_anchor(self):
        page = self.page(0)
        grid = page.layout().itemAt(1).layout()
        anchor = page._checks['sidebar_platform_logos']
        row = grid.getItemPosition(grid.indexOf(anchor))[0] + 1
        checks = []
        for index, platform in enumerate(('domestic', 'global')):
            check = QCheckBox(platform + ' 平台标识', page)
            check.setObjectName(platform + '_show_platform_logo')
            grid.addWidget(check, row + index, 0, 1, 2)
            checks.append(check)
        settle()
        self.page('streamer_defaults')
        card = page.following.section('preview')
        self.assertTrue(card.isAncestorOf(page.bilibili_logo))
        logo_checks = [page.bilibili_logo, *checks]
        for check in logo_checks:
            self.assertTrue(check.isVisible())
            self.assertTrue(card.isAncestorOf(check))
        for previous, current in zip(logo_checks, logo_checks[1:]):
            self.assertLess(previous.geometry().bottom(), current.y())
        self.assertEqual(set(page.plugin_controls().values()), set(checks))
        page.volume_slider.setValue(19)
        page.poll_spin.setValue(8)
        seamless = page._checks['wall_seamless']
        outer = page._checks['wall_outer_seamless']
        self.page('wall')
        self.assertTrue(page.wall.sections.section('display').isAncestorOf(outer))
        self.assertTrue(page.wall.sections.section('display').isAncestorOf(seamless))
        for key, section in (('pane_danmaku_follows_room', 'exchange'), ('free_layout_zoom_keep_ratio', 'custom')):
            switch = page._checks[key]
            self.assertTrue(page.wall.sections.section(section).isAncestorOf(switch))
            self.assertTrue(switch.isChecked())
            switch.click()
            self.assertFalse(page.values()[key])
            page.reset('wall')
            self.assertTrue(switch.isChecked())
        self.assertTrue(seamless.isVisible())
        seamless.click()
        self.assertTrue(self.dialog.settings()['wall_seamless'])
        self.assertFalse(self.dialog.settings()['wall_outer_seamless'])
        outer.click()
        self.assertTrue(self.dialog.settings()['wall_outer_seamless'])
        self.assertEqual(self.dialog.settings()['default_volume'], 19)
        page.reset()
        self.assertFalse(seamless.isChecked())
        self.assertFalse(outer.isChecked())
        self.assertEqual(page.volume_slider.value(), config.DEFAULT_SETTINGS['default_volume'])
        self.assertEqual(page.poll_spin.value(), config.DEFAULT_SETTINGS['poll_minutes'])
        self.assertIsNotNone(grid.itemAt(grid.indexOf(anchor)))

    def test_show_event_plugin_hook_keeps_identity_on_reopen(self):
        from PySide6.QtCore import QObject
        page = self.page(0)
        class Hook(QObject):
            def eventFilter(self, watched, event):
                if watched is self.parent() and event.type() == QEvent.Show:
                    if page.findChild(QCheckBox, 'fixture_show') is None:
                        check = QCheckBox('显示插件标记', page)
                        check.setObjectName('fixture_show')
                        grid = page.layout().itemAt(1).layout()
                        anchor = page._checks['sidebar_platform_logos']
                        row = grid.getItemPosition(grid.indexOf(anchor))[0] + 1
                        grid.addWidget(check, row, 0, 1, 2)
                return False
        hook = Hook(self.dialog)
        APP.installEventFilter(hook)
        try:
            self.dialog.hide()
            self.dialog.show()
            settle()
            check = page.plugin_controls()['fixture_show']
            check.setChecked(True)
            self.assertTrue(page.sections.section('extensions').isAncestorOf(check))
            self.dialog.hide()
            self.dialog.show()
            settle()
            self.assertIs(page.plugin_controls()['fixture_show'], check)
            self.assertTrue(check.isChecked())
            self.assertEqual(len(page.findChildren(QCheckBox, 'fixture_show')), 1)
        finally:
            APP.removeEventFilter(hook)

    def test_settings_sliders_use_one_compact_width(self):
        from ddm.ui import SettingsSlider
        for index in ('playback', 'appearance', 'danmaku', 'notifications'):
            page = self.page(index)
            sliders = page.findChildren(SettingsSlider)
            self.assertTrue(sliders, index)
            for slider in sliders:
                self.assertEqual(slider.minimumWidth(), theme.SETTINGS_SLIDER_WIDTH)
                self.assertEqual(slider.maximumWidth(), theme.SETTINGS_SLIDER_WIDTH)

    def test_numeric_selection_clears_on_blank_and_other_control_clicks(self):
        APP.setActiveWindow(self.dialog)  # The isolated shell uses WA_DontShowOnScreen.
        self.page('playback')
        page = self.dialog.general_page
        first = page.normalization_editor.controls['target_lufs']
        second = page.normalization_editor.controls['hold']
        page.playback.ensureWidgetVisible(first)
        settle()
        QTest.mouseClick(first.lineEdit(), Qt.LeftButton)
        first.lineEdit().selectAll()
        self.assertTrue(first.lineEdit().hasSelectedText())
        QTest.mouseClick(page.playback.sections.section('normalization'), Qt.LeftButton)
        self.assertFalse(first.lineEdit().hasSelectedText())
        first.setFocus()
        first.lineEdit().selectAll()
        QTest.mouseClick(second.lineEdit(), Qt.LeftButton)
        self.assertFalse(first.lineEdit().hasSelectedText())
        self.assertTrue(second.hasFocus())

    def test_normalization_uses_the_shared_switch_and_preserves_values(self):
        from ddm.ui import ToggleSwitch
        self.page('playback')
        page = self.dialog.general_page
        switch = page._checks['volume_normalization']
        self.assertIsInstance(switch, ToggleSwitch)
        self.assertFalse(switch.isChecked())
        QTest.mouseClick(switch, Qt.LeftButton)
        self.assertTrue(page.values()['volume_normalization'])
        self.dialog._reset_current()
        self.assertFalse(page.values()['volume_normalization'])

    def test_general_steppers_share_one_surface_and_respect_auto_compact(self):
        self.page('streamer_defaults')
        page = self.dialog.general_page
        from ddm.ui import StepperControl
        self.assertIsInstance(page.poll_stepper, StepperControl)
        self.assertIs(page.poll_stepper.spin, page.poll_spin)
        self.assertEqual(page.poll_stepper.width(), theme.SETTINGS_STEPPER_WIDTH)
        self.assertEqual(page.compact_threshold_stepper.width(), theme.SETTINGS_STEPPER_WIDTH)
        self.assertEqual(page.poll_stepper.geometry().right(), page.compact_threshold_stepper.geometry().right())
        page.poll_stepper.setFixedWidth(theme.SETTINGS_STEPPER_WIDTH - 24)
        settle()
        self.assertEqual(page.poll_stepper.geometry().right(), page.compact_threshold_stepper.geometry().right())
        page.poll_stepper.setFixedWidth(theme.SETTINGS_STEPPER_WIDTH)
        settle()
        before = page.poll_spin.value()
        QTest.mouseClick(page.poll_stepper.plus, Qt.LeftButton)
        self.assertEqual(page.poll_spin.value(), before + 1)
        page._checks['sidebar_auto_compact'].setChecked(False)
        value = page.compact_threshold_spin.value()
        self.assertFalse(page.compact_threshold_stepper.isEnabled())
        QTest.mouseClick(page.compact_threshold_stepper.plus, Qt.LeftButton)
        self.assertEqual(page.compact_threshold_spin.value(), value)
        page._checks['sidebar_auto_compact'].setChecked(True)
        QTest.mouseClick(page.compact_threshold_stepper.plus, Qt.LeftButton)
        self.assertEqual(page.compact_threshold_spin.value(), value + 1)
        self.assertEqual(page.values()['poll_minutes'], before + 1)
        self.assertEqual(page.values()['sidebar_compact_threshold'], value + 1)

    def test_general_volume_value_uses_readable_theme_text(self):
        from PySide6.QtGui import QPalette
        before = theme.mode()
        try:
            for mode in ('light', 'dark'):
                theme.apply(mode)
                self.dialog.setStyleSheet(theme.qss())
                settle()
                label = self.dialog.general_page.volume_label
                self.assertEqual(label.palette().color(QPalette.WindowText).name(), theme.qcolor(theme.TEXT1).name())
                self.assertEqual(label.text(), '40')
                self.assertTrue(label.font().bold())
        finally:
            theme.apply(before)
            self.dialog.setStyleSheet(theme.qss())

    def test_general_codecs_have_a_compact_card_and_keep_edits_across_widths(self):
        self.page('playback')
        page = self.dialog.general_page
        card = page.playback.sections.section('codecs')
        self.assertTrue(card.isAncestorOf(page.codec_editor))
        self.assertTrue(page.codec_editor.isVisible())
        self.assertTrue(page.codec_editor.decode_hint.isHidden())
        self.assertIn('B站未提供所选格式或原画、或探测失败时，保留当前格式。'
                      '其他平台 AV1 依次尝试 HEVC、H.264；HEVC 不可用时回退 H.264。',
                      [label.text() for label in page.codec_editor.findChildren(QLabel)])
        self.assertLess(card.y(), page.playback.sections.section('normalization').y())
        with patch('ddm.dialogs.CodecSettingsDialog') as factory:
            page.codec_editor.source_buttons['hevc'].click()
            self.assertTrue(page.codec_editor.decode_hint.isHidden())
            page.codec_editor.decode_control.setCurrentIndex(page.codec_editor.decode_control.findData('none'))
            factory.assert_not_called()
        for width in (760, 1200):
            self.dialog.resize(width, 800)
            settle()
            self.assertTrue(page.codec_editor.isVisible())
            self.assertEqual(page.playback.horizontalScrollBar().maximum(), 0)
            self.assertEqual(self.dialog.settings()['bili_codec'], 'hevc')
            self.assertEqual(self.dialog.settings()['decode_mode'], 'none')
            select = page.codec_editor.decode_control
            self.assertLessEqual(select.geometry().right(), page.codec_editor.width())
            self.assertTrue(page.codec_editor.decode_hint.isVisible())
            self.assertEqual(page.codec_editor.decode_hint.text(), config.DECODE_HINTS['none'])
        select.setCurrentIndex(select.findData('auto'))
        self.assertTrue(page.codec_editor.decode_hint.isVisible())
        self.assertEqual(page.codec_editor.decode_hint.text(), config.DECODE_HINTS['auto'])
        self.dialog._reset_current()
        self.assertTrue(page.codec_editor.decode_hint.isHidden())
        self.assertEqual(page.values()['bili_codec'], config.DEFAULT_SETTINGS['bili_codec'])
        self.assertEqual(page.values()['decode_mode'], config.DEFAULT_SETTINGS['decode_mode'])

    def test_bili_smooth_switch_defaults_saves_and_resets(self):
        from ddm.settings_search import CATALOG
        from ddm.ui import ToggleSwitch

        self.page('playback')
        page = self.dialog.general_page
        key = 'bili_smooth_switch'
        switch = page._checks[key]
        card = page.playback.sections.section('codecs')
        label, = [item for item in card.findChildren(QLabel) if item.buddy() is switch]
        self.assertIsInstance(switch, ToggleSwitch)
        self.assertTrue(switch.isVisible() and switch.isChecked())
        self.assertEqual(label.text(), '无感切换')
        self.assertIn(label.text(), dict(CATALOG['playback'])['播放与解码'].split('|'))
        self.assertEqual(label.toolTip(), switch.toolTip())
        for term in ('B 站直播', '切换画质', '全屏', '刷新', '两路'):
            self.assertIn(term, switch.toolTip())

        self.dialog.auto_save.start()
        requested = []
        self.dialog.auto_save.requested.connect(requested.append)
        switch.click()
        self.dialog.auto_save.flush()
        self.assertEqual(requested, [{'settings': {key: False}}])
        self.dialog.auto_save.acknowledge()
        reopened = SettingsDialog(self.dialog.settings(), {}, preview=True)
        self.addCleanup(reopened.deleteLater)
        self.assertFalse(reopened.general_page._checks[key].isChecked())
        self.dialog._reset_current()
        self.assertTrue(switch.isChecked())
        self.assertTrue(self.dialog.settings()[key])

    def test_general_codec_cancel_keeps_input_and_saved_choices_reload(self):
        original = dict(config.DEFAULT_SETTINGS)
        draft = SettingsDialog(original, {}, preview=True)
        restored = None
        try:
            draft.general_page.codec_editor.source_buttons['av1'].click()
            draft.general_page.codec_editor.decode_control.setCurrentIndex(draft.general_page.codec_editor.decode_control.findData('dxva2'))
            saved = draft.settings()
            draft.reject()
            self.assertEqual(original, config.DEFAULT_SETTINGS)
            restored = SettingsDialog(saved, {}, preview=True)
            self.assertEqual(restored.settings()['bili_codec'], 'av1')
            self.assertEqual(restored.settings()['decode_mode'], 'dxva2')
            self.assertFalse(restored.general_page.codec_editor.isHidden())
            self.assertTrue(restored.general_page.codec_editor.decode_hint.isHidden())
        finally:
            for dialog in (draft, restored):
                if dialog is not None:
                    dialog.close()
                    dialog.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_codec_popup_does_not_move_cards_or_leading_controls(self):
        self.page('playback')
        page = self.dialog.general_page
        geometries = [card.geometry() for _key, card, _wide in page.playback.sections.entries]
        select = page.codec_editor.decode_control
        select.showPopup()
        settle()
        self.assertEqual([card.geometry() for _key, card, _wide in page.playback.sections.entries], geometries)
        select.hidePopup()
        settle()
        self.assertEqual([card.geometry() for _key, card, _wide in page.playback.sections.entries], geometries)

    def test_late_plugin_widgets_and_layouts_share_a_card_without_duplication(self):
        from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit
        page = self.page(0)
        grid = page.layout().itemAt(1).layout()
        row = QHBoxLayout()
        label, edit = QLabel('插件输入'), QLineEdit('保留值')
        row.addWidget(label)
        row.addWidget(edit)
        grid.addLayout(row, grid.rowCount(), 0, 1, 2)
        settle()
        card = page.sections.section('extensions')
        self.assertTrue(card.isAncestorOf(edit))
        self.assertEqual(edit.text(), '保留值')
        hidden = QLineEdit('条件选项', page)
        hidden.hide()
        grid.addWidget(hidden, grid.rowCount(), 0, 1, 2)
        page.plugin_controls()
        self.assertTrue(card.isAncestorOf(hidden))
        self.assertTrue(hidden.isHidden())
        check = QCheckBox('稍后追加', page)
        check.setObjectName('fixture_late')
        grid.addWidget(check, grid.rowCount(), 0, 1, 2)
        settle()
        self.assertIs(page.plugin_controls()['fixture_late'], check)
        from PySide6.QtWidgets import QSpinBox
        from ddm.ui import StepperControl
        stepper = StepperControl(QSpinBox())
        grid.addWidget(stepper, grid.rowCount(), 1, Qt.AlignRight)
        page.plugin_controls()
        self.assertTrue(card.grid.itemAt(card.grid.indexOf(stepper)).alignment() & Qt.AlignRight)
        self.assertTrue(card.isAncestorOf(check))
        for width in (760, 1200):
            self.dialog.resize(width, 800)
            settle()
            self.assertEqual(sum(key == 'extensions' for key, *_ in page.sections.entries), 1)
            self.assertEqual(self.dialog.general_scroll.horizontalScrollBar().maximum(), 0)
        self.assertLess(card.width(), page.sections.width() * .6)
        self.assertTrue(page.sections.section('viewing').isVisible())

    def test_frameless_drag_cursors_follow_mouse_targets(self):
        window = self.dialog
        header = window.window_header
        handle = window.windowHandle()
        w, h = window.width(), window.height()

        def hover(point, shape):
            QTest.mouseMove(handle, point)
            target = window.childAt(point) or window
            self.assertEqual(target.cursor().shape(), shape, (point, target))

        for x, y, edges, cursor in (
            (3, h // 2, Qt.LeftEdge, Qt.SizeHorCursor),
            (w - 4, h // 2, Qt.RightEdge, Qt.SizeHorCursor),
            (w // 2, 3, Qt.TopEdge, Qt.SizeVerCursor),
            (w // 2, h - 4, Qt.BottomEdge, Qt.SizeVerCursor),
            (5, 5, Qt.TopEdge | Qt.LeftEdge, Qt.SizeFDiagCursor),
            (w - 6, 5, Qt.TopEdge | Qt.RightEdge, Qt.SizeBDiagCursor),
            (5, h - 6, Qt.BottomEdge | Qt.LeftEdge, Qt.SizeBDiagCursor),
            (w - 6, h - 6, Qt.BottomEdge | Qt.RightEdge, Qt.SizeFDiagCursor),
        ):
            point = QPoint(x, y)
            hover(point, cursor)
            with patch.object(handle, 'startSystemResize', return_value=True) as resize:
                QTest.mouseClick(handle, Qt.LeftButton, pos=point)
                resize.assert_called_once_with(edges)

        hover(QPoint(600, 5), Qt.SizeVerCursor)
        with patch.object(handle, 'startSystemMove', return_value=True) as move:
            hover(QPoint(600, 7), Qt.SizeAllCursor)
            QTest.mouseClick(handle, Qt.LeftButton, pos=QPoint(600, 7))
            move.assert_called_once_with()
        for widget, shape in ((header.breadcrumb, Qt.SizeAllCursor),
                              (window.navigation.search, Qt.IBeamCursor),
                              (header.close_button, Qt.PointingHandCursor)):
            hover(widget.mapTo(window, widget.rect().center()), shape)
        hover(QPoint(w - 4, 200), Qt.SizeHorCursor)
        hover(QPoint(w - 10, h - 10), Qt.ArrowCursor)
        hover(QPoint(4, 200), Qt.SizeHorCursor)
        APP.sendEvent(window, QEvent(QEvent.Leave))
        self.assertEqual(window.cursor().shape(), Qt.ArrowCursor)

    def test_frameless_header_search_and_close_preserve_cancel_semantics(self):
        self.assertTrue(self.dialog.windowFlags() & Qt.FramelessWindowHint)
        header = self.dialog.window_header
        self.assertTrue(header.isAncestorOf(self.dialog.navigation.search))
        self.dialog.nav.setCurrentRow(self.dialog.PAGE_INDEX['recording'])
        settle()
        self.assertIn('录制', header.breadcrumb.text())
        self.dialog.navigation.set_collapsed(True, animate=False)
        self.assertTrue(self.dialog.navigation.search.isVisible())
        self.dialog.general_page.volume_slider.setValue(7)
        self.assertEqual(header.close_button.accessibleName(), '关闭设置')
        QTest.mouseClick(header.close_button, Qt.LeftButton)
        self.assertFalse(self.dialog.isVisible())
        self.assertEqual(self.dialog.result(), QDialog.Rejected)
        self.assertEqual(config.DEFAULT_SETTINGS['default_volume'], self.dialog._initial_settings['default_volume'])

    def test_danmaku_scrollbar_and_close_button_have_separate_click_areas(self):
        page = self.page(self.dialog.PAGE_INDEX['danmaku'])
        # Dialog-relative logical position of the reported click at 125% scaling.
        position = QPoint(1158, 28)
        receiver = self.dialog.childAt(position)
        QTest.mouseClick(receiver, Qt.LeftButton, pos=receiver.mapFrom(self.dialog, position))
        self.assertTrue(self.dialog.isVisible())

        button = self.dialog.window_header.close_button
        scrollbar = page.scroll.verticalScrollBar()
        for width in (1200, 760):
            with self.subTest(width=width):
                self.dialog.resize(width, 800)
                settle()
                self.assertTrue(scrollbar.isVisible())
                button_right = button.mapTo(self.dialog, button.rect().topRight()).x()
                scrollbar_left = scrollbar.mapTo(self.dialog, QPoint()).x()
                self.assertLess(button_right, scrollbar_left)

        QTest.keyClick(self.dialog, Qt.Key_Escape)
        self.assertFalse(self.dialog.isVisible())
        self.assertEqual(self.dialog.result(), QDialog.Rejected)

    def test_material_controls_preview_reset_and_shadow_rendering(self):
        from ddm.settings_material import DEFAULTS, normalize
        self.assertTrue(normalize({'settings_glass_enabled': True})['settings_glass_enabled'])
        self.assertEqual(normalize(dict(settings_glass_enabled='bad', settings_glass_blur=99,
                                        settings_glass_opacity=-10, settings_no_shadows=None)),
                         {**DEFAULTS, 'settings_glass_blur': 40, 'settings_glass_opacity': 0})
        editor = self.page(1).material_editor
        self.assertEqual(set(editor.controls), {'settings_no_shadows', 'settings_glass_enabled',
                                                'settings_segment_motion', 'settings_panel_motion'})
        self.assertTrue(normalize({'settings_panel_motion': 'false'})['settings_panel_motion'])
        self.assertTrue(editor.controls['settings_panel_motion'].isChecked())
        editor.controls['settings_panel_motion'].click()
        editor.controls['settings_no_shadows'].setChecked(True)
        self.assertTrue(self.dialog.property('settings_no_shadows'))
        self.assertFalse(self.dialog.property('settings_glass_enabled'))
        self.assertEqual(self.dialog.windowOpacity(), 1.0)
        self.dialog.reset_button.click()
        self.assertEqual(editor.values(), {k: v for k, v in DEFAULTS.items() if k != 'settings_card_layout'})
        self.page('playback')
        button = self.dialog.general_page.codec_editor.source_buttons['avc']
        before = button.grab().toImage()
        self.dialog.set_material(dict(settings_no_shadows=True))
        after = button.grab().toImage()
        self.assertNotEqual(before, after, 'The shadow preference must change actual selection pixels')

    def test_appearance_cards_and_compact_theme_preserve_mode_signals(self):
        from ddm.ui import SegmentedControl
        page = self.page(1)
        self.assertIsInstance(page.mode_control, SegmentedControl)
        modes = []
        page.modeChanged.connect(modes.append)
        page.buttons['light'].click()
        self.assertEqual(modes, ['light'])
        self.assertEqual(page.values()['appearance_mode'], 'light')
        page.sync('dark')
        self.assertEqual(modes, ['light'], 'Theme synchronization must not trigger another save')
        self.assertEqual(page.mode_control.value(), 'dark')
        for width, columns in ((1200, 2), (760, 1)):
            self.dialog.resize(width, 800)
            settle()
            self.assertEqual(page.sections.columns, columns)
            theme_card = page.sections.section('theme')
            material_card = page.sections.section('fonts')
            self.assertTrue(theme_card.isAncestorOf(page.mode_control))
            self.assertLessEqual(page.mode_control.width(), 260)
            if columns == 2:
                self.assertEqual(theme_card.y(), material_card.y())
                self.assertLess(theme_card.geometry().right(), material_card.x())
            else:
                self.assertLess(theme_card.geometry().bottom(), material_card.y())
            self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0)

    def test_appearance_control_bar_switches_save_and_reload(self):
        transparent_key = 'windowed_transparent_controls'
        auto_hide_key = 'windowed_auto_hide_controls'
        general = self.page(0)
        self.assertNotIn(transparent_key, general.values())
        self.assertNotIn(auto_hide_key, general.values())
        self.dialog.auto_save.start()
        requests = []
        self.dialog.auto_save.requested.connect(requests.append)
        page = self.page(self.dialog.PAGE_INDEX['appearance'])
        self.assertTrue(self.dialog.auto_save.flush())
        self.assertEqual(requests, [])
        card = page.sections.section('controls')
        transparent = page.windowed_transparent_controls
        auto_hide = page.windowed_auto_hide_controls
        labels = card.findChildren(QLabel)
        self.assertEqual([label.text() for label in labels],
                         ['控制栏', '使用透明控制栏', '非全屏时自动收起控制栏', '全屏时自动收起控制栏', '全屏关闭行为'])
        self.assertEqual(labels[-1].buddy().text(), '前往画面墙')
        self.assertFalse(auto_hide.isEnabled())
        for width in (760, 1200):
            self.dialog.resize(width, 800)
            settle()
            self.assertGreaterEqual(labels[2].width(), labels[2].fontMetrics().horizontalAdvance(labels[2].text()))
            self.assertEqual(labels[-1].buddy().geometry().right(), auto_hide.geometry().right())
            for switch in (transparent, auto_hide):
                self.assertTrue(card.isAncestorOf(switch))
                self.assertLessEqual(switch.geometry().right(), card.width())
            self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0)

        transparent.click()
        self.assertTrue(auto_hide.isEnabled())
        auto_hide.click()
        self.dialog.auto_save.flush()
        self.assertEqual(requests[-1], {'settings': {transparent_key: True, auto_hide_key: True}})
        self.dialog.auto_save.acknowledge()
        restored = SettingsDialog(self.dialog.settings(), {}, preview=True)
        try:
            self.assertTrue(restored.settings()[transparent_key])
            self.assertTrue(restored.settings()[auto_hide_key])
            restored_page = restored.appearance_page
            self.assertTrue(restored_page.windowed_transparent_controls.isChecked())
            self.assertTrue(restored_page.windowed_auto_hide_controls.isChecked())
            self.assertTrue(restored_page.windowed_auto_hide_controls.isEnabled())
        finally:
            restored.close()
            restored.deleteLater()
        transparent.click()
        self.assertFalse(auto_hide.isEnabled())
        self.assertTrue(auto_hide.isChecked())
        transparent.click()
        self.dialog._reset_current()
        self.assertEqual(requests[-1], {'settings': {transparent_key: False, auto_hide_key: False}})
        self.dialog.auto_save.acknowledge()

    def test_material_blur_strength_changes_cached_background_pixels(self):
        import tempfile
        from PySide6.QtGui import QColor, QPainter, QPixmap
        from ddm.ui.settings_surface import _frosted_image
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'background.png'
            image = QPixmap(960, 640)
            image.fill(QColor('black'))
            painter = QPainter(image)
            painter.fillRect(0, 0, 480, 640, QColor('white'))
            painter.end()
            image.save(str(path))
            stat = path.stat()
            sharp = _frosted_image(str(path), stat.st_mtime_ns, stat.st_size, 0).toImage()
            blurred = _frosted_image(str(path), stat.st_mtime_ns, stat.st_size, 32).toImage()
            self.assertLess(blurred.pixelColor(475, 320).red(), sharp.pixelColor(475, 320).red())

    @unittest.skipUnless(sys.platform == 'win32' and APP.platformName() == 'windows'
                         and sys.getwindowsversion().build >= 22621, 'Windows 11 system backdrop only')
    def test_glass_uses_composition_blur_without_changing_native_backdrop(self):
        from ddm.window_fullscreen import _dwm_get
        hwnd = int(self.dialog.winId())
        for enabled in (True, False, True):
            self.dialog.set_material({'settings_glass_enabled': enabled, 'settings_glass_opacity': 0})
            settle()
            self.assertEqual(self.dialog.property('settings_glass_enabled'), enabled)
            self.assertEqual(_dwm_get(hwnd, 38), 1)
            self.assertEqual(self.dialog._native_glass, enabled)
            self.assertEqual(self.dialog._blur_state, (hwnd, enabled))
            self.assertTrue(self.dialog.isVisible())
            self.assertEqual(int(self.dialog.winId()), hwnd)

    @patch('ddm.settings_window.apply_blur', return_value=True)
    def test_zero_glass_opacity_preserves_navigation_hit_area(self, _blur):
        self.page(self.dialog.PAGE_INDEX['appearance'])
        nav = self.dialog.nav
        index = self.dialog.PAGE_INDEX['recording']
        row = nav.visualItemRect(nav.item(index))
        point = nav.viewport().mapTo(self.dialog, QPoint(row.right() - 16, row.center().y()))

        for opacity, expected in ((50, 128), (1, 3), (0, 1)):
            self.dialog.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': opacity})
            settle()
            image = self.dialog.grab().toImage()
            scale = image.devicePixelRatio()
            self.assertEqual(self.dialog.property('settings_glass_opacity'), opacity)
            self.assertEqual(image.pixelColor(int(point.x() * scale), int(point.y() * scale)).alpha(), expected)
            if not self.dialog._native_corners:
                self.assertEqual(image.pixelColor(0, 0).alpha(), 0)

        QTest.mouseClick(self.dialog.windowHandle(), Qt.LeftButton, pos=point)
        self.assertEqual(nav.currentRow(), index)

    def test_native_frame_has_no_second_inner_corner_and_is_opaque(self):
        from PySide6.QtGui import QColor, QImage, QPainter
        from ddm.settings_window import SettingsWindow
        shell = SettingsWindow()
        shell.resize(240, 180)
        shell.set_material(dict(settings_glass_enabled=False, settings_glass_opacity=0))
        try:
            with patch('ddm.settings_window.apply_frame', return_value=True), \
                    patch('ddm.skin_parts.values_for', return_value={}):
                shell.show()
                settle()
                surface = shell.grab().toImage()
            scale = surface.devicePixelRatio()
            self.assertEqual(surface.pixelColor(round(3 * scale), round(3 * scale)).alpha(), 255,
                             'DWM owns the outer curve; the client must not expose another cutout')
            for background in ('#ffffff', '#000000'):
                composed = QImage(surface.size(), QImage.Format_ARGB32_Premultiplied)
                composed.fill(QColor(background))
                painter = QPainter(composed)
                painter.drawImage(composed.rect(), surface)
                painter.end()
                color = composed.pixelColor(composed.width() // 2, composed.height() // 2)
                self.assertEqual(color.name(), '#33373b', 'The base must be independent of desktop colours')
            shell._native_corners = False
            with patch('ddm.skin_parts.values_for', return_value={}):
                fallback = shell.grab().toImage()
            self.assertEqual(fallback.pixelColor(round(3 * scale), round(3 * scale)).alpha(), 0,
                             'The software fallback still owns its rounded transparent corners')
        finally:
            shell.close()
            shell.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    @unittest.skipUnless(sys.platform == 'win32' and APP.platformName() == 'windows'
                         and sys.getwindowsversion().build >= 22621, 'Windows 11 system backdrop only')
    def test_native_solid_frame_and_caption(self):
        import ctypes
        from ctypes import wintypes
        from ddm.window_fullscreen import _dwm_get
        hwnd = int(self.dialog.winId())
        self.assertTrue(self.dialog._native_corners)
        self.assertEqual(_dwm_get(hwnd, 38), 1)
        self.assertEqual(_dwm_get(hwnd, 33), 2)
        self.assertTrue(self.dialog.mask().isEmpty(), 'Keep native antialiasing at fractional DPI')
        get_style = ctypes.windll.user32.GetWindowLongPtrW
        get_style.argtypes = (wintypes.HWND, ctypes.c_int)
        get_style.restype = ctypes.c_ssize_t
        self.assertEqual(get_style(hwnd, -16) & 0x00c00000, 0)

    @unittest.skipUnless(sys.platform == 'win32' and APP.platformName() == 'windows'
                         and sys.getwindowsversion().build >= 22621, 'Windows 11 system backdrop only')
    def test_theme_switches_reuse_the_solid_frame_on_the_same_native_window(self):
        import ctypes
        from ctypes import wintypes
        extend = ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea
        extend.argtypes = (wintypes.HWND, ctypes.c_void_p)
        self.dialog._frame_hwnd = None
        hwnd = int(self.dialog.winId())
        geometry = self.dialog.geometry()
        try:
            with patch.object(ctypes.windll.dwmapi, 'DwmExtendFrameIntoClientArea', wraps=extend) as applied:
                for mode in ('light', 'dark', 'light'):
                    theme.apply(mode)
                    settle()
                    self.assertTrue(self.dialog.isVisible())
                    self.assertTrue(self.dialog._native_corners)
                    self.assertEqual(int(self.dialog.winId()), hwnd)
                    self.assertEqual(self.dialog.geometry(), geometry)
                self.assertEqual(applied.call_count, 1, 'Theme changes must not recreate the native frame')
        finally:
            theme.apply('dark')

    def test_audio_curve_is_inline_full_width_and_preserves_edits_when_stacked(self):
        self.page('playback')
        page = self.dialog.general_page
        page._checks['volume_normalization'].setChecked(True)
        editor = page.normalization_editor
        card = page.playback.sections.section('normalization')
        self.assertIs(editor.parentWidget(), card)
        self.assertIs(page._checks['volume_normalization'].parentWidget(), card)
        editor.controls['hold'].setValue(4.5)
        for width, direction in ((1200, QBoxLayout.LeftToRight), (760, QBoxLayout.TopToBottom)):
            self.dialog.resize(width, 800)
            settle()
            self.assertEqual(editor.body.direction(), direction)
            self.assertGreater(card.y(), page.playback.sections.section('playback').geometry().bottom())
            self.assertEqual(page.playback.horizontalScrollBar().maximum(), 0)
            self.assertLessEqual(editor.geometry().right(), card.width())
            if direction == QBoxLayout.LeftToRight:
                self.assertLess(editor.parameters_panel.geometry().right(), editor.preview_panel.x())
                self.assertEqual(editor.parameters_panel.y(), editor.preview_panel.y())
            else:
                self.assertLess(editor.parameters_panel.geometry().bottom(), editor.preview_panel.y())
            for control in editor.controls.values():
                self.assertTrue(editor.parameters_panel.isAncestorOf(control))
            self.assertTrue(editor.preview_panel.isAncestorOf(editor.graph))
            self.assertEqual(page.values()['volume_normalization_curve']['hold'], 4.5)

    def test_nested_audio_editor_and_controls_follow_base_colors_in_place(self):
        self.dialog.set_material({'settings_glass_enabled': False})
        self.page('playback')
        page = self.dialog.general_page
        graph = page.normalization_editor.graph
        geometry = self.dialog.geometry()
        hwnd = int(self.dialog.winId())
        def pixel(widget, x, y):
            image = widget.grab().toImage()
            scale = image.devicePixelRatio()
            return image.pixelColor(round(x * scale), round(y * scale)).name()
        try:
            for mode, card, control in (('light', '#ffffff', '#edecef'),
                                        ('dark', '#3c4044', '#43444b'),
                                        ('light', '#ffffff', '#edecef')):
                theme.apply(mode)
                settle()
                self.assertEqual(pixel(graph, 2, 30), control)
                presets = page.normalization_editor.presets
                self.assertEqual(pixel(presets, 12, presets.height() // 2), control)
                self.assertNotEqual(pixel(page.poll_stepper, page.poll_stepper.width() // 2, 3), card)
                self.assertEqual(self.dialog.geometry(), geometry)
                self.assertEqual(int(self.dialog.winId()), hwnd)
                self.assertTrue(self.dialog.isVisible())
        finally:
            theme.apply('dark')

    def test_danmaku_sections_have_their_final_parent_before_layout(self):
        from ddm.settings_layout import SettingsColumns
        add_section = SettingsColumns.add_section
        parents = {}

        def record(columns, key, widget, *, wide=False):
            parents[widget] = (widget.parentWidget(), columns.parentWidget())
            add_section(columns, key, widget, wide=wide)

        with patch.object(SettingsColumns, 'add_section', record):
            page = self.page('danmaku')
        for key, card, _wide in page.sections.entries:
            if key != 'focus':  # FocusSettings builds its own section.
                self.assertIs(parents[card][0], page.sections, key)
        for key, columns in (('blocking', page.blocking_columns), ('sc_placement', page.sc_columns),
                             ('danmaku_curve', page.video_columns)):
            for name, panel, _wide in columns.entries:
                self.assertEqual(parents[panel], (columns, page.sections.section(key)), (key, name))

    def test_danmaku_uses_shared_controls_and_responsive_preview_panels(self):
        from ddm.ui import FontSelectControl, SegmentedControl, StepperControl, ToggleSwitch
        page = self.page('danmaku')
        self.assertIsInstance(page.font_box, FontSelectControl)
        self.assertIsInstance(page.super_chat_layout_control, SegmentedControl)
        header = page.scroll.widget().layout().itemAt(0).layout()
        self.assertEqual([header.itemAt(i).widget().text() for i in range(header.count())], ['弹幕'])
        font_card = page.sections.section('font_filter')
        labels = font_card.findChildren(QLabel, options=Qt.FindDirectChildrenOnly)
        self.assertEqual([label.text() for label in labels if label.isVisible()],
                         ['弹幕字体与记录', '弹幕字体', '弹幕格字号', '显示弹幕栏字号滑块',
                          '显示 B 站舰队标识', '最多保留', '进入直播间时加载历史弹幕', '历史弹幕数量',
                          '显示历史弹幕分隔线', '表情大小', '联动调整'])
        for row, control, hint in (
            (0, page.font_box, '字体共用于弹幕格和画面弹幕。'),
            (1, page.size_spin, '仅控制弹幕栏字号。'),
            (4, page.keep_spin, '超过保留上限后移除最早的内容。'),
        ):
            self.assertEqual(font_card.grid.itemAtPosition(row, 0).widget().toolTip(), hint)
            self.assertIn(hint, control.toolTip())
        page.font_box.addItem('Fixture Font')
        page.font_box.setCurrentIndex(page.font_box.count() - 1)
        self.assertEqual(page.font_box.toolTip(), 'Fixture Font\n字体共用于弹幕格和画面弹幕。')
        for control in (page.super_chat_enabled, page.super_chat_scale_with_video,
                        page.super_chat_position_sync, page.video_danmaku_scale):
            self.assertIsInstance(control, ToggleSwitch)
        for control in (page.size_stepper, page.keep_stepper, page.super_chat_collapse_stepper):
            self.assertIsInstance(control, StepperControl)
            self.assertEqual(control.width(), theme.SETTINGS_STEPPER_WIDTH)
        page.super_chat_collapse_delay.setValue(12)
        page.keep_spin.setValue(500)
        points = [[0, .5], [1, 1], [2, 1.4]]
        page.super_chat_scale_curve.set_curve(points)
        page.super_chat_scale_curve.curveChanged.emit(points)
        for width, columns in ((1200, 2), (760, 1), (1200, 2)):
            self.dialog.resize(width, 800)
            settle()
            self.assertEqual(page.sc_columns.columns, columns)
            self.assertEqual(page.video_columns.columns, columns)
            self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0)
            self.assertTrue(page.sc_preview.isAncestorOf(page.super_chat_placement))
            self.assertTrue(page.sc_parameters.isAncestorOf(page.super_chat_scale_curve))
            self.assertEqual(page.values()['super_chat_collapse_delay'], 12)
            self.assertEqual(page.values()['danmaku_max_blocks'], 500)
            self.assertEqual(page.super_chat_placement.scale_curve, points)
            self.assertEqual(page.values()['super_chat_scale_curve'], points)
        page.super_chat_layout_control.buttons['panel'].click()
        self.assertEqual(page.super_chat_placement.layout_mode, 'panel')
        self.dialog._reset_current()
        self.assertEqual(page.values()['super_chat_collapse_delay'], config.DEFAULT_SETTINGS['super_chat_collapse_delay'])

    def test_danmaku_sc_options_share_one_card_with_the_preview(self):
        page = self.page('danmaku')
        self.assertIn('屏蔽词', [label.text() for label in
                                page.sections.section('blocking').findChildren(QLabel)])
        self.assertEqual(page.block_edit.placeholderText(), '每行输入一个屏蔽词')
        self.assertEqual([label.text() for label in page.video_parameters.findChildren(QLabel)][:2],
                         ['弹幕随画面缩放', '随画面高度调整弹幕大小。关闭后保留曲线。'])
        self.assertEqual([label.text() for label in page.sc_preview.findChildren(QLabel)],
                         ['同步画面与弹幕栏的 SC 位置'])
        self.assertEqual(page.super_chat_placement.toolTip(),
                         '拖动卡片调整位置，拖动右下角调整大小。双击恢复当前布局的默认位置和大小。')
        self.assertEqual([key for key, _card, _wide in page.sections.entries],
                         ['font_filter', 'bili_send', 'danmaku_mix', 'danmaku_curve', 'danmaku_float', 'danmaku_drag',
                          'blocking', 'focus', 'sc_placement', 'sc_drawer', 'sc_duration'])
        card = page.sections.section('sc_placement')
        for control in (page.super_chat_enabled, page.super_chat_opacity,
                        page.super_chat_collapse_stepper, page.super_chat_scale,
                        page.super_chat_scale_with_video, page.super_chat_scale_curve,
                        page.super_chat_layout_control, page.super_chat_placement,
                        page.super_chat_position_sync):
            self.assertTrue(card.isAncestorOf(control))
        for width in (1200, 760, 1200):
            self.dialog.resize(width, 850)
            settle()
            self.assertTrue(page.sc_parameters.isAncestorOf(page.super_chat_enabled))
            if page.sc_columns.columns == 2:
                self.assertLess(page.sc_parameters.geometry().right(), page.sc_preview.x())
            else:
                self.assertLess(page.sc_parameters.geometry().bottom(), page.sc_preview.y())
        page.super_chat_opacity.setValue(67)
        self.assertEqual(page.super_chat_placement.opacity, 67)
        saved = page.values()
        from ddm.settings_danmaku import DanmakuSettingsPage
        reopened = DanmakuSettingsPage(saved)
        self.assertEqual(reopened.values(), saved)
        reopened.deleteLater()

    def test_danmaku_float_close_choice_is_a_subordinate_autosaved_switch(self):
        page = self.page('danmaku')
        card = page.sections.section('danmaku_float')
        mode, keep = page.float_cell_mode, page.float_keep_video_slots
        mode_label = card.grid.itemAtPosition(0, 0).widget()
        keep_label = card.grid.itemAtPosition(1, 0).widget()
        keep_hint = card.grid.itemAtPosition(2, 0).widget()
        self.assertEqual(keep_label.indent(), mode_label.indent())
        self.assertTrue(card.isAncestorOf(mode) and card.isAncestorOf(keep))
        self.assertFalse(keep.isEnabled())
        self.assertTrue(keep_hint.isHidden())
        self.assertEqual(page.float_glass.accessibleName(), '浮窗毛玻璃')
        self.dialog.auto_save.start()
        requested = []
        self.dialog.auto_save.requested.connect(requested.append)
        mode.buttons['reuse'].click()
        self.assertTrue(keep.isEnabled())
        self.assertTrue(keep_hint.isVisible())
        keep.click()
        self.dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'], {
            'danmaku_float_reuse_cell': True, 'danmaku_float_keep_video_slots': True})
        self.dialog.auto_save.acknowledge()
        for width in (1200, 760):
            self.dialog.resize(width, 800)
            settle()
            self.assertLess(mode.geometry().bottom(), keep.y())
            self.assertTrue(card.rect().contains(keep.geometry()))
            self.assertEqual(keep_label.x(), mode_label.x())
        mode.buttons['reserve'].click()
        self.assertFalse(keep.isEnabled())
        self.assertTrue(keep_hint.isHidden())
        self.dialog.auto_save.flush()
        self.dialog.auto_save.acknowledge()

    def test_danmaku_float_send_bar_autosaves_independently_and_resets(self):
        from ddm.settings_danmaku import DanmakuSettingsPage

        key = 'danmaku_float_send_bar'
        page = self.page('danmaku')
        card = page.sections.section('danmaku_float')
        switch = page.float_send_bar
        label, = [item for item in card.findChildren(QLabel) if item.buddy() is switch]
        self.assertEqual(label.text(), '浮窗弹幕发送栏')
        self.assertEqual(switch.accessibleName(), label.text())
        self.assertFalse(config.DEFAULT_SETTINGS[key])
        self.assertFalse(switch.isChecked())
        for width in (1200, 760):
            self.dialog.resize(width, 800)
            settle()
            self.assertTrue(switch.isVisible() and switch.isEnabled())
            self.assertTrue(card.rect().contains(switch.geometry()))
            self.assertLess(label.geometry().right(), switch.x())
            self.assertEqual(switch.geometry().right(), page.float_glass.geometry().right())
        self.dialog.auto_save.start()
        requested = []
        self.dialog.auto_save.requested.connect(requested.append)
        switch.click()
        self.dialog.auto_save.flush()
        self.assertEqual(requested, [{'settings': {key: True}}])
        self.dialog.auto_save.acknowledge()
        reopened = DanmakuSettingsPage(page.values())
        self.addCleanup(reopened.deleteLater)
        self.assertTrue(reopened.float_send_bar.isChecked())
        reopened.reset()
        self.assertFalse(reopened.values()[key])

    def test_danmaku_large_font_and_single_column_keep_controls_in_bounds(self):
        page = self.page('danmaku')
        before = page.values()
        try:
            theme.configure_appearance({'appearance_font_size': 20})
            theme.apply('light')
            self.dialog.setStyleSheet(theme.qss())
            self.dialog.set_material({'settings_card_layout': 'vertical'})
            for width in (760, 1200):
                self.dialog.resize(width, 850)
                settle()
                self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0)
                self.assertEqual(page.sections.columns, 1)
                self.assertEqual(page.values(), before)
                from ddm.ui import SettingsValueLabel
                for label in page.findChildren(SettingsValueLabel):
                    self.assertGreaterEqual(label.width(), label.fontMetrics().horizontalAdvance(label.text()))
                graph = page.video_danmaku_scale_curve.graph
                self.assertGreaterEqual(graph.plot_rect().left() - 8, graph.fontMetrics().horizontalAdvance('200%'))
                for _name, card, _wide in page.sections.entries:
                    self.assertLessEqual(card.geometry().right(), page.sections.width())
        finally:
            theme.configure_appearance({'appearance_font_size': 13})
            theme.apply('dark')

    def test_danmaku_short_cards_pack_beside_preview_and_keep_single_column_order(self):
        page = self.page('danmaku')
        font, send, mix, curve, floating, drag, blocking = [w for _, w, _ in page.sections.entries[:7]]
        page.emoticon_scales_linked.setChecked(False)
        before = page.values()
        for width in (1200, 760, 1200):
            self.dialog.resize(width, 800)
            self.page('general')
            self.page('danmaku')
            self.assertEqual(before, page.values())
            if page.sections.columns == 2:
                self.assertLess(mix.height(), font.height() / 2)
                self.assertEqual(send.x(), mix.x())
                self.assertEqual(mix.x(), floating.x())
                self.assertEqual(mix.x(), drag.x())
                self.assertLess(floating.y(), font.geometry().bottom())
                self.assertLess(font.geometry().bottom(), curve.y())
                self.assertEqual(curve.width(), page.sections.width())
                cards = [send, mix, floating, drag, curve, blocking]
            else:
                cards = [font, send, mix, curve, floating, drag, blocking]
            for first, second in zip(cards, cards[1:]):
                self.assertLess(first.geometry().bottom(), second.y())
            self.assertEqual(page.bili_levels.scope.width(), page.keep_stepper.width())

    def test_bili_auto_wear_medal_is_opt_in_autosaved_and_resettable(self):
        key = 'bili_auto_wear_medal'
        page = self.page('danmaku')
        card = page.sections.section('bili_send')
        switch = page.bili_auto_wear_medal
        self.assertIs(card.grid.itemAtPosition(0, 0).widget().buddy(), switch)
        self.assertEqual(switch.accessibleName(), '发送前自动佩戴本房粉丝牌')
        hint = card.grid.itemAtPosition(1, 0).widget()
        self.assertTrue(hint.isVisible())
        for text in ('整个 B 站账号', '发送后保留', '无牌时照常发送', '换牌失败时保留输入'):
            self.assertIn(text, hint.text())
        self.assertIs(page.values()[key], False)
        self.dialog.auto_save.start()
        requested = []
        self.dialog.auto_save.requested.connect(requested.append)
        switch.click()
        self.dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'], {key: True})
        self.dialog.auto_save.acknowledge()
        reopened = type(page)(page.values())
        self.addCleanup(reopened.deleteLater)
        self.assertTrue(reopened.bili_auto_wear_medal.isChecked())
        reopened.reset()
        self.assertIs(reopened.values()[key], False)

    def test_bili_danmaku_history_settings_are_searchable_and_autosave(self):
        from ddm.settings_danmaku import DanmakuSettingsPage
        from ddm.settings_search import CATALOG

        page = self.page('danmaku')
        enabled, count, divider = ('bili_danmaku_history_enabled', 'bili_danmaku_history_count',
                                   'bili_danmaku_history_divider')
        defaults = {enabled: True, count: 20, divider: True}
        self.assertEqual({key: page.values()[key] for key in defaults}, defaults)
        self.assertEqual(config.bili_danmaku_history_count({count: False}), 20)
        self.assertIn('未登录 B 站', page.history_enabled.toolTip())
        self.assertEqual([page.history_count.itemData(i) for i in range(page.history_count.count())],
                         [10, 20, 30, 0])
        labels = dict(CATALOG['danmaku'])['弹幕字体与记录'].split('|')
        for control in (page.history_enabled, page.history_count, page.history_divider):
            self.assertIn(control.accessibleName(), labels)
        self.dialog.auto_save.start()
        requested = []
        self.dialog.auto_save.requested.connect(requested.append)
        for key, change in ((count, lambda: page.history_count.setCurrentIndex(3)),
                            (divider, page.history_divider.click), (enabled, page.history_enabled.click)):
            change()
            self.dialog.auto_save.flush()
            self.assertEqual(requested[-1]['settings'], {key: 0 if key == count else False})
            self.dialog.auto_save.acknowledge()

        reopened = DanmakuSettingsPage(page.values())
        self.addCleanup(reopened.deleteLater)
        self.assertFalse(reopened.history_count.isEnabled())
        self.assertFalse(reopened.history_divider.isEnabled())
        self.assertEqual(reopened.history_count.currentText(), '全部')
        self.assertFalse(reopened.history_divider.isChecked())
        reopened.reset()
        self.assertTrue(reopened.history_count.isEnabled())
        self.assertTrue(reopened.history_divider.isEnabled())
        self.assertEqual({key: reopened.values()[key] for key in defaults}, defaults)

    def test_mixed_danmaku_appearance_saves_independently_and_resets(self):
        from ddm.settings_danmaku import DanmakuSettingsPage

        page = self.page('danmaku')
        keys = ('danmaku_mix_show_avatar', 'danmaku_mix_color_names')
        self.assertEqual([page.values()[key] for key in keys], [True, True])
        self.dialog.auto_save.start()
        requested = []
        self.dialog.auto_save.requested.connect(requested.append)
        for key in keys:
            page.mix_switches[key].click()
            self.dialog.auto_save.flush()
            self.assertEqual(requested[-1]['settings'], {key: False})
            self.dialog.auto_save.acknowledge()
        reopened = DanmakuSettingsPage(page.values())
        self.addCleanup(reopened.deleteLater)
        self.assertEqual([reopened.values()[key] for key in keys], [False, False])
        reopened.reset()
        self.assertEqual([reopened.values()[key] for key in keys], [True, True])

    def test_danmaku_drag_choices_autosave_independently_and_reset_to_source(self):
        page = self.page('danmaku')
        keys = ('danmaku_drag_unlinked_swap', 'danmaku_drag_linked_swap')
        unlinked, linked = page.drag_unlinked, page.drag_linked
        self.assertEqual([page.values()[key] for key in keys], [False, False])
        self.dialog.auto_save.start()
        requested = []
        self.dialog.auto_save.requested.connect(requested.append)
        linked.buttons['swap'].click()
        self.dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'], {keys[1]: True})
        self.dialog.auto_save.acknowledge()
        unlinked.buttons['swap'].click()
        self.dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'], {keys[0]: True})
        self.dialog.auto_save.acknowledge()
        page.reset()
        self.assertEqual([page.values()[key] for key in keys], [False, False])

    def test_bili_guard_badges_preview_autosave_reopen_and_reset(self):
        from ddm.settings_search import CATALOG

        key = 'danmaku_show_guard_badges'
        self.assertIn('显示 B 站舰队标识', dict(CATALOG['danmaku'])['弹幕字体与记录'].split('|'))
        page = self.page('danmaku')
        self.assertTrue(page.show_guard_badges.isVisible())
        self.assertLess(page.font_slider_visible.y(), page.show_guard_badges.y())
        self.assertLess(page.show_guard_badges.y(), page.keep_stepper.y())
        self.assertLess(page.emoticon_scales_linked.y(), page.emoticon_preview.y())
        self.assertTrue(page.values()[key])
        self.assertIn('guard:3', page.emoticon_preview.body.toHtml())
        self.dialog.auto_save.start()
        requested = []
        self.dialog.auto_save.requested.connect(requested.append)
        page.show_guard_badges.click()
        self.dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'], {key: False})
        self.dialog.auto_save.acknowledge()
        self.assertNotIn('guard:', page.emoticon_preview.body.toHtml())
        self.assertIn('medal:', page.emoticon_preview.body.toHtml())
        reopened = type(page)(page.values())
        self.addCleanup(reopened.deleteLater)
        self.assertFalse(reopened.show_guard_badges.isChecked())
        self.assertNotIn('guard:', reopened.emoticon_preview.body.toHtml())
        reopened.reset()
        self.assertTrue(reopened.values()[key])
        self.assertIn('guard:3', reopened.emoticon_preview.body.toHtml())

    def test_danmaku_emoticon_sizes_preview_link_autosave_and_reset(self):
        from PySide6.QtGui import QTextFormat

        page = self.page('danmaku')
        keys = config.DANMAKU_EMOTICON_SCALE_KEYS
        link_key = 'danmaku_emoticon_scales_linked'
        slider_key = 'danmaku_font_slider_visible'
        preview = page.emoticon_preview
        emoji = page.emoticon_scale_spins[keys[1]]
        self.assertTrue(preview.isVisible())
        self.assertIn('晚上好！ 😀', preview.body.toPlainText())
        self.assertIn('图片表情：', preview.body.toPlainText())
        self.assertIn('B 站默认表情：', preview.body.toPlainText())
        self.assertTrue(preview.font_slider.isHidden())
        for resource in ('preview:bilibili-emoticon', 'preview:bilibili-default-emoji'):
            self.assertFalse(preview._images[resource].isNull())
            self.assertEqual(preview.body.toHtml().count(f'src="{resource}"'), 1)

        def preview_sizes():
            sizes = []
            block = preview.body.document().begin()
            while block.isValid():
                for fragment in block:
                    fmt = fragment.fragment().charFormat()
                    if fmt.isImageFormat() and fmt.toImageFormat().name().startswith("preview:"):
                        image = fmt.toImageFormat()
                        pixmap = preview._images[image.name()]
                        sizes.append(round(image.width() * pixmap.height() / pixmap.width()))
                block = block.next()
            return sizes

        def emoji_size():
            fmt, = (part.fragment().charFormat() for part in preview.body.document().begin()
                    if '😀' in part.fragment().text())
            return fmt.property(QTextFormat.FontPixelSize)

        self.assertEqual([page.values()[key] for key in keys], [100, 100])
        self.assertEqual(preview_sizes(), [13, 13])
        self.assertEqual(emoji_size(), 13)
        self.assertTrue(page.emoticon_scales_linked.isChecked())
        self.assertFalse(emoji.parentWidget().isVisible())
        self.dialog.auto_save.start()
        requested = []
        self.dialog.auto_save.requested.connect(requested.append)
        page.font_slider_visible.click()
        self.dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'], {slider_key: True})
        self.dialog.auto_save.acknowledge()
        self.assertTrue(preview.font_slider.isVisible())
        page.emoticon_scales_linked.click()
        self.dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'], {link_key: False})
        self.dialog.auto_save.acknowledge()
        self.assertTrue(emoji.parentWidget().isVisible())
        self.assertEqual(preview_sizes(), [13, 13])
        self.assertEqual(emoji_size(), 13)
        for key, value in zip(keys, (80, 150)):
            page.emoticon_scale_spins[key].setValue(value)
            self.dialog.auto_save.flush()
            self.assertEqual(requested[-1]['settings'], {key: value})
            self.dialog.auto_save.acknowledge()
        self.assertEqual(preview_sizes(), [10, 20])
        self.assertEqual(emoji_size(), 20)
        page.emoticon_scales_linked.click()
        self.dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'], {link_key: True})
        self.dialog.auto_save.acknowledge()
        self.assertEqual(preview_sizes(), [10, 10])
        self.assertEqual(emoji_size(), 10)
        self.assertFalse(emoji.parentWidget().isVisible())
        page.emoticon_scale_spins[keys[0]].setValue(400)
        self.dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'], {keys[0]: 400})
        self.dialog.auto_save.acknowledge()
        self.assertEqual(preview_sizes(), [52, 52])
        self.assertEqual(emoji_size(), 52)
        self.assertEqual(emoji.value(), 150)
        preview.font_slider.setValue(32)
        settle()
        self.assertEqual(preview_sizes(), [128, 128])
        self.assertEqual(emoji_size(), 128)
        self.assertEqual(preview.body.verticalScrollBar().maximum(), 0)
        self.dialog.auto_save.flush()
        self.dialog.auto_save.acknowledge()
        page.emoticon_scales_linked.click()
        self.dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'], {link_key: False})
        self.dialog.auto_save.acknowledge()
        self.assertTrue(emoji.parentWidget().isVisible())
        self.assertEqual(emoji.value(), 150)
        self.assertEqual(preview_sizes(), [128, 48])
        self.assertEqual(emoji_size(), 48)
        emoji.setValue(200)
        self.assertEqual(page.size_spin.value(), 32)
        self.assertEqual(preview_sizes(), [128, 64])
        self.assertEqual(preview._font_size(), 32)
        page.font_box.setCurrentIndex((page.font_box.currentIndex() + 1) % page.font_box.count())
        self.assertEqual(preview.body.document().defaultFont().family(), page.font_box.currentFont().family())
        preview.body.setStyleSheet('QTextBrowser {font-size: 11px;}')
        self.assertEqual(preview.body.document().defaultFont().family(), page.font_box.currentFont().family())
        page.reset()
        self.assertEqual([page.values()[key] for key in keys], [100, 100])
        self.assertTrue(page.values()[link_key])
        self.assertFalse(page.values()[slider_key])
        self.assertTrue(preview.font_slider.isHidden())
        self.assertFalse(emoji.parentWidget().isVisible())
        self.assertEqual(preview_sizes(), [13, 13])

    def test_danmaku_emoticon_link_keeps_saved_emoji_size_when_settings_reopen(self):
        settings = dict(config.DEFAULT_SETTINGS, danmaku_emoticon_scale=400,
                        danmaku_official_emoticon_scale=75)
        dialog = SettingsDialog(settings, {}, preview=True)
        self.addCleanup(dialog.deleteLater)
        dialog.nav.setCurrentRow(dialog.PAGE_INDEX['danmaku'])
        settle()
        page = dialog._loaded_pages[dialog.PAGE_INDEX['danmaku']]
        self.assertTrue(page.emoticon_scales_linked.isChecked())
        self.assertEqual(page.values()['danmaku_official_emoticon_scale'], 75)
        self.assertIn('width="52"', page.emoticon_preview.body.toHtml())
        page.emoticon_scales_linked.click()
        self.assertEqual(page.emoticon_scale_spins['danmaku_official_emoticon_scale'].value(), 75)
        self.assertIn('width="10"', page.emoticon_preview.body.toHtml())

    def test_danmaku_emoticon_preview_resizes_its_card_and_moves_the_next_card(self):
        page = self.page('danmaku')
        page.size_spin.setValue(17)
        switch = page.emoticon_scales_linked
        general, emoji = page.emoticon_scale_spins.values()
        card = page.sections.section('font_filter')
        preview = page.emoticon_preview
        next_card = page.sections.section('danmaku_curve')

        def assert_preview_fits():
            bottom_padding = card.layout().contentsMargins().bottom()
            self.assertLess(preview.geometry().bottom(), card.height() - bottom_padding)
            self.assertLess(card.geometry().bottom(), next_card.y())
            self.assertEqual(preview.body.verticalScrollBar().maximum(), 0)

        for width, height in ((1200, 800), (760, 650)):
            with self.subTest(width=width):
                self.dialog.resize(width, height)
                switch.setChecked(False)
                general.setValue(100)
                emoji.setValue(100)
                settle()
                initial_height = card.height()
                initial_next_y = next_card.y()
                assert_preview_fits()

                general.setValue(400)
                emoji.setValue(200)
                settle()
                assert_preview_fits()
                self.assertGreater(card.height(), initial_height)
                self.assertGreater(next_card.y(), initial_next_y)
                self.assertIn('width="68"', preview.body.toHtml())
                self.assertIn('width="34"', preview.body.toHtml())

                QTest.mouseClick(switch, Qt.LeftButton)
                settle()
                assert_preview_fits()
                self.assertEqual(preview.body.toHtml().count('width="68"'), 2)
                QTest.mouseClick(switch, Qt.LeftButton)
                settle()
                assert_preview_fits()
                self.assertEqual(emoji.value(), 200)
                self.assertIn('width="34"', preview.body.toHtml())

                general.setValue(100)
                emoji.setValue(100)
                settle()
                assert_preview_fits()
                self.assertEqual(card.height(), initial_height)
                self.assertEqual(next_card.y(), initial_next_y)

    def test_scale_curve_hint_stays_below_graph(self):
        page = self.page('danmaku')
        self.dialog.resize(1200, 850)
        settle()
        for control in (page.video_danmaku_scale_curve, page.super_chat_scale_curve):
            graph = control.graph
            hints = control.findChildren(QLabel)
            self.assertEqual([hint.text() for hint in hints], ['横轴为画面高度（px），纵轴为相对大小。'])
            self.assertGreaterEqual(graph.height(), 220)
            self.assertGreaterEqual(hints[0].y(), graph.geometry().bottom())
            self.assertIn('拖动线条新增节点', graph.toolTip())
            self.assertIn('右键删除节点', graph.toolTip())
            self.assertIn('720 px / 100%', graph.toolTip())

    def test_obs_danmaku_switch_is_global_searchable_and_autosaved(self):
        from ddm.settings_danmaku import DanmakuSettingsPage
        from ddm.settings_search import CATALOG

        key = 'danmaku_obs_capture'
        page = self.page('danmaku')
        self.assertFalse(config.DEFAULT_SETTINGS[key])
        self.assertNotIn(key, config.VIDEO_DANMAKU_SETTING_KEYS)
        switch = page.obs_capture
        self.assertFalse(switch.isChecked())
        label, = [item for item in page.video_parameters.findChildren(QLabel) if item.buddy() is switch]
        self.assertEqual(label.text(), 'OBS 窗口采集兼容')
        hint, = [item for item in page.video_parameters.findChildren(QLabel)
                 if 'OBS' in item.text() and 'GPU' in item.text() and 'CPU' in item.text()]
        self.assertIn(label.text(), dict(CATALOG['danmaku'])['画面弹幕'].split('|'))
        for width in (1200, 760):
            self.dialog.resize(width, 850)
            settle()
            self.assertTrue(switch.isVisible() and switch.isEnabled())
            self.assertLess(label.geometry().right(), switch.x())
            self.assertTrue(page.video_parameters.rect().contains(switch.geometry()))
            self.assertGreaterEqual(hint.height(), hint.heightForWidth(hint.width()))
        requested = []
        self.dialog.auto_save.start()
        self.dialog.auto_save.requested.connect(requested.append)
        switch.click()
        self.dialog.auto_save.flush()
        self.assertEqual(requested, [{'settings': {key: True}}])
        self.dialog.auto_save.acknowledge()
        reopened = DanmakuSettingsPage(page.values())
        self.addCleanup(reopened.deleteLater)
        self.assertTrue(reopened.obs_capture.isChecked())
        reopened.reset()
        self.assertFalse(reopened.values()[key])

    def test_video_danmaku_curve_hint_is_fully_visible_at_multiple_widths(self):
        page = self.page('danmaku')
        curve = page.video_danmaku_scale_curve
        hint = curve.findChild(QLabel, 'SettingsHint')
        for width, height in ((1200, 850), (680, 900), (2050, 950), (1200, 850)):
            with self.subTest(width=width, height=height):
                self.dialog.resize(width, height)
                settle()
                page.scroll.ensureWidgetVisible(hint, 0, 20)
                settle()
                self.assertGreaterEqual(hint.height(), hint.heightForWidth(hint.width()))
                self.assertEqual(hint.visibleRegion().boundingRect(), hint.rect())

    def test_video_danmaku_curve_can_reset_while_scaling_is_off(self):
        from ddm.viewport_scale import scale_curve_points
        page = self.page('danmaku')
        curve = page.video_danmaku_scale_curve
        button = curve.reset_button
        header = page.sections.section('danmaku_curve').layout().itemAt(0).layout()
        self.assertIs(header.itemAt(1).widget(), button)
        self.assertEqual(button.text(), '返回默认')
        page.super_chat_scale_curve.set_curve([[0, .6], [1, 1], [2, 1.4]])
        requests = []
        self.dialog.auto_save.requested.connect(requests.append)
        for enabled in (False, True):
            page.video_danmaku_scale.setChecked(enabled)
            curve.set_curve([[0, .4], [1, 1], [2, 1.5]])
            before = page.values()
            self.dialog.auto_save.start()
            requests.clear()
            self.assertEqual(curve.isEnabled(), enabled)
            self.assertTrue(button.isVisible() and button.isEnabled())
            button.click()
            self.assertEqual(page.values(), {**before, 'video_danmaku_scale_curve': scale_curve_points()})
            self.dialog.auto_save.flush()
            self.assertEqual(requests, [{'settings': {'video_danmaku_scale_curve': scale_curve_points()}}])
            self.dialog.auto_save.acknowledge()
            self.dialog.auto_save.stop()

    def test_recording_state_and_shortcuts_survive_column_changes(self):
        page = self.page('recording')
        page.directory.setText('offline-recordings')
        page.recording_enabled.setChecked(False)
        self.assertFalse(page.format.isEnabled())
        self.dialog.resize(760, 650)
        settle()
        self.assertEqual(page.values()['recording_dir'], 'offline-recordings')
        self.assertFalse(page.values()['recording_enabled'])
        self.dialog.resize(1200, 800)
        page = self.page('shortcuts')
        page._edits['mute'].setKeySequence('Ctrl+M')
        self.assertEqual(self.dialog.shortcuts()['mute'], 'Ctrl+M')
        self.dialog.resize(760, 650)
        settle()
        self.assertEqual(self.dialog.shortcuts()['mute'], 'Ctrl+M')
        self.dialog._reset_current()
        self.assertEqual(self.dialog.shortcuts()['mute'], 'M')

    def test_recording_initial_values_refresh_once_before_interactive_changes(self):
        from ddm.settings_recording import RecordingSettingsPage
        calls = []

        class ObservedPage(RecordingSettingsPage):
            def _update_enabled(self):
                calls.append('enabled')
                super()._update_enabled()

            def _update_codec(self):
                calls.append('codec')
                super()._update_codec()

            def _update_choice_hints(self, *_args):
                calls.append('hints')
                super()._update_choice_hints()

        page = ObservedPage(dict(config.DEFAULT_SETTINGS, recording_format='mkv', recording_fps=60,
                                 recording_codec='copy', recording_segment_enabled=True,
                                 recording_replay_storage='disk', recording_replay_scope='recorded'))
        self.addCleanup(page.deleteLater)
        self.assertCountEqual(calls, ['enabled', 'codec', 'hints'])
        self.assertEqual(page.codec.currentData(), 'copy')
        self.assertEqual(page.format.toolTip(), page.format.currentData(Qt.ToolTipRole))
        self.assertFalse(page.replay_budget_stepper.isEnabled())
        self.assertIs(page.segment_field.focusProxy(), page.segment_enabled)
        self.assertIs(page.segment_stepper.focusProxy(), page.segment_minutes)
        edits = []
        page.settings_edited.connect(lambda: edits.append(page.values()))
        page.segment_enabled.click()
        self.assertFalse(page.segment_minutes.isEnabled())
        page.replay_storage.setCurrentIndex(page.replay_storage.findData('ram'))
        self.assertTrue(page.replay_budget_stepper.isEnabled())
        self.assertEqual(page.replay_storage.toolTip(), page.replay_storage.currentData(Qt.ToolTipRole))
        self.assertEqual(len(edits), 2)
        self.assertFalse(edits[0]['recording_segment_enabled'])
        self.assertEqual(edits[1]['recording_replay_storage'], 'ram')

    def test_recording_page_reuses_controls_and_preserves_codec_and_switch_contracts(self):
        from ddm.ui import SelectControl, StepperControl, ToggleSwitch
        page = self.page('recording')
        self.assertEqual(page.values(), {key: config.DEFAULT_SETTINGS[key] for key in page.values()})
        header = page.scroll.widget().layout().itemAt(0).layout()
        self.assertEqual([header.itemAt(i).widget().text() for i in range(header.count())], ['录制与即时回放'])
        for control in (page.recording_enabled, page.lock_quality, page.segment_enabled, page.replay_enabled):
            self.assertIsInstance(control, ToggleSwitch)
        self.assertEqual(page.lock_quality.accessibleName(), '录制时锁定可用最高分辨率')
        self.assertIn('录制时锁定可用最高分辨率', {label.text() for label in page.findChildren(QLabel)})
        self.assertEqual(page.recording_enabled.toolTip(),
                         '关闭后停止并保存录制。若启用即时回放，底栏按钮直接控制回放。')
        self.assertNotIn('录制时锁定可用最高分辨率', page.lock_quality.toolTip())
        self.assertIn('账号权限', page.lock_quality.toolTip())
        self.assertIn('恢复录制前的画质', page.lock_quality.toolTip())
        for control in (page.format, page.codec, page.encoder, page.fps, page.replay_scope):
            self.assertIsInstance(control, SelectControl)
        for editor, stepper in ((page.bitrate, page.bitrate_stepper),
                                (page.segment_minutes, page.segment_stepper),
                                (page.replay_minutes, page.replay_minutes_stepper),
                                (page.replay_max, page.replay_max_stepper),
                                (page.min_free, page.min_free_stepper)):
            self.assertIsInstance(stepper, StepperControl)
            self.assertIs(stepper.spin, editor)
            self.assertEqual(editor.suffix(), '')
        self.assertEqual(page.codec.currentData(), 'copy')
        self.assertEqual(page.codec.toolTip(), '直接保存原始流，画质不变、负载低。')
        self.assertIn('改动码率或帧率会自动切换为 H.264 重编码', page.bitrate.toolTip())
        self.assertEqual(page.segment_minutes.toolTip(), '每隔设定时长保存一段，继续录制。')
        self.assertTrue(page.segment_enabled.isChecked())
        self.assertTrue(page.segment_minutes.isEnabled())
        page.segment_minutes.setValue(45)
        page.segment_enabled.click()
        self.assertFalse(page.segment_minutes.isEnabled())
        self.assertEqual(page.values()['recording_segment_minutes'], 45)
        page.segment_enabled.click()
        self.assertTrue(page.segment_minutes.isEnabled())
        self.assertEqual(page.segment_minutes.value(), 45)
        self.assertFalse(page.encoder.isEnabled())
        page.bitrate_stepper.plus.click()
        self.assertEqual(page.codec.currentData(), 'h264')
        self.assertTrue(page.encoder.isEnabled())
        page.codec.setCurrentIndex(page.codec.findData('copy'))
        page.fps.setCurrentIndex(page.fps.findData(60))
        self.assertEqual(page.codec.currentData(), 'h264')
        page.encoder.setCurrentIndex(page.encoder.findData('cpu'))
        self.assertEqual(page.encoder.currentText(), 'CPU')
        encoder_hints = {
            'auto': '优先使用可用的显卡编码器。不可用或编码失败时回退 CPU。',
            'cpu': '使用 libx264 软件编码，兼容性最好。',
            'nvenc': '使用支持 NVENC 的 NVIDIA 显卡编码。不可用时回退 CPU。',
            'qsv': '使用 Intel Quick Sync 硬件编码。不可用时回退 CPU。',
            'amf': '使用支持 AMF 的 AMD 显卡编码。不可用时回退 CPU。',
        }
        for key, hint in encoder_hints.items():
            index = page.encoder.findData(key)
            page.encoder.setCurrentIndex(index)
            self.assertEqual(page.encoder.itemData(index, Qt.ToolTipRole), hint)
            self.assertEqual(page.encoder.toolTip(), hint)
        page.recording_enabled.setChecked(False)
        self.assertTrue(page.directory.isEnabled() and page.browse.isEnabled())
        for control in (page.format, page.codec, page.encoder,
                        page.bitrate, page.bitrate_stepper.plus, page.fps, page.segment_enabled, page.segment_minutes,
                        page.min_free, page.lock_quality):
            self.assertFalse(control.isEnabled(), type(control).__name__)
        self.assertTrue(page.replay_scope.isEnabled())
        self.assertTrue(page.replay_minutes.isEnabled())
        page.recording_enabled.setChecked(True)
        self.assertTrue(page.replay_save_on_stop.isChecked())
        page.replay_save_on_stop.setChecked(False)
        self.assertFalse(page.values()['recording_replay_save_on_stop'])
        page._load(page.values())
        self.assertFalse(page.replay_save_on_stop.isChecked())
        page.replay_enabled.setChecked(False)
        for control in (page.replay_save_on_stop, page.replay_scope, page.replay_minutes, page.replay_max,
                        page.replay_minutes_stepper.plus, page.replay_max_stepper.plus):
            self.assertFalse(control.isEnabled(), type(control).__name__)
        self.assertTrue(page.format.isEnabled())
        self.assertTrue(page.bitrate.isEnabled())
        page.replay_enabled.setChecked(True)
        page.replay_scope.setCurrentIndex(page.replay_scope.findData('all'))
        self.assertTrue(page.replay_max.isEnabled())
        self.assertEqual(page.replay_max.toolTip(), '仅对「所有播放格子」生效。0 表示不限制。')
        page.replay_scope.setCurrentIndex(page.replay_scope.findData('recorded'))
        self.assertFalse(page.replay_max.isEnabled())
        page.reset()
        self.assertEqual(page.values(), {key: config.DEFAULT_SETTINGS[key] for key in page.values()})
        self.assertEqual(page.codec.currentData(), 'copy', 'Reset must not trigger transcode')

    def test_recording_page_retains_plugin_insertion_anchor_and_owned_values(self):
        page = self.page('recording')
        supplement = QWidget()
        plugin_edit = QLineEdit('plugin-owned', supplement)
        from PySide6.QtWidgets import QVBoxLayout
        QVBoxLayout(supplement).addWidget(plugin_edit)
        page.add_recording_mode(supplement)
        settle()
        self.assertIs(page.recording_mode_layout.itemAt(0).widget(), supplement)
        self.assertTrue(page.scroll.widget().isAncestorOf(supplement))
        self.assertFalse(page.sections.isAncestorOf(supplement))
        for enabled in (False, True):
            page.recording_enabled.setChecked(enabled)
            self.assertTrue(supplement.isEnabled())
            self.assertTrue(plugin_edit.isEnabled())
            self.assertEqual(plugin_edit.text(), 'plugin-owned')
        page.reset()
        self.assertEqual(plugin_edit.text(), 'plugin-owned')
        self.assertIs(page.recording_mode_layout.itemAt(0).widget(), supplement)

    def test_recording_name_buttons_keep_the_same_outline_when_selected(self):
        from ddm.continuous_corners import SurfaceFilter
        page = self.page('recording')
        surface = SurfaceFilter(page)
        for button in (*page.name_presets.values(), *page.folder_fields.values(), *page.name_fields.values()):
            self.assertEqual(button.focusPolicy(), Qt.TabFocus)
            for checked in (False, True):
                state = dict(checked=checked, hover=False, focus=False)
                normal = surface.values(button, overrides=state)
                self.assertEqual(normal['border-radius'], f'{theme.RADIUS_MD}px')
                self.assertEqual(normal['border'], '1px solid transparent')
                self.assertEqual(normal['outline'], 'none')
                hover = surface.values(button, overrides=dict(state, hover=True))
                focus = surface.values(button, overrides=dict(state, focus=True))
                self.assertNotEqual(hover.get('border-color'), normal.get('border-color'))
                self.assertNotEqual(focus.get('border-color'), normal.get('border-color'))

    def test_recording_folder_levels_and_filename_can_use_the_same_fields(self):
        from ddm.recording_names import preview_name
        from ddm.settings_recording import RecordingSettingsPage
        page = self.page('recording')
        for key in ('name', 'date'):
            QTest.mouseClick(page.folder_fields[key], Qt.LeftButton)
        self.assertEqual(page.values()['recording_name_template'], '{{name}}/{{date}}/{{default}}')
        self.assertIn('主播名/2026-12-18/' + preview_name(''), page.name_preview.text())
        self.assertFalse(any(button.isChecked() for button in page.name_fields.values()))
        for key in ('date', 'title'):
            QTest.mouseClick(page.name_fields[key], Qt.LeftButton)
        page.folder_fields['roomid'].click()
        self.assertFalse(page.folder_fields['time'].isEnabled())
        self.assertTrue(page.name_fields['time'].isEnabled())
        self.assertEqual(page.values()['recording_name_template'], '{{name}}/{{date}}/{{roomid}}/{{date}} {{title}}')
        restored = RecordingSettingsPage(page.values())
        self.addCleanup(restored.deleteLater)
        self.assertTrue(restored.folder_fields['date'].isChecked())
        self.assertTrue(restored.name_fields['date'].isChecked())
        restored.folder_fields['date'].click()
        self.assertTrue(restored.folder_fields['time'].isEnabled())
        self.assertEqual(restored.values()['recording_name_template'], '{{name}}/{{roomid}}/{{date}} {{title}}')
        restored.restore_name.click()
        self.assertFalse(any(button.isChecked() for button in restored.folder_fields.values()))
        self.assertEqual(restored.values()['recording_name_template'], '')

    def test_recording_file_options_preview_and_persistence(self):
        from ddm.recording_names import preview_name
        from ddm.settings_recording import RecordingSettingsPage
        page = self.page('recording')
        defaults = dict(recording_name_template='', recording_segment_size_mb=0,
                        recording_segment_by_title=False, recording_skip_title='', recording_danmaku_xml=False)
        self.assertEqual({key: page.values()[key] for key in defaults}, defaults)
        self.assertIn(preview_name(''), page.name_preview.text())
        self.assertTrue(page.name_template.isHidden())
        self.assertTrue(page.sections.section('behavior').isAncestorOf(page.danmaku_xml))
        for key in ('time', 'name', 'date'):
            QTest.mouseClick(page.name_fields[key], Qt.LeftButton)
            self.assertTrue(page.name_fields[key].isChecked())
        self.assertEqual(page.values()['recording_name_template'], '{{time}} {{name}} {{date}}')
        QTest.mouseClick(page.name_fields['name'], Qt.LeftButton)
        self.assertEqual(page.values()['recording_name_template'], '{{time}} {{date}}')
        self.assertFalse(page.name_fields['name'].isChecked())
        page.restore_name.click()
        self.assertEqual(page.values()['recording_name_template'], '')
        self.assertFalse(any(button.isChecked() for button in page.name_fields.values()))
        preset = page.name_presets['{{name}}/{{date}} {{time}}']
        QTest.mouseClick(preset, Qt.LeftButton)
        self.assertTrue(preset.isChecked())
        self.assertEqual(page.name_template.text(), '{{name}}/{{date}} {{time}}')
        self.assertTrue(page.folder_fields['name'].isChecked())
        self.assertFalse(page.name_fields['name'].isChecked())
        self.assertTrue(page.name_fields['date'].isChecked())
        page.name_fields['title'].click()
        self.assertFalse(preset.isChecked())
        self.assertEqual(page.name_template.text(), '{{name}}/{{date}} {{time}} {{title}}')
        page.edit_name.click()
        self.assertFalse(page.name_template.isHidden())
        template = '{{name}}/{{date}}/{{time}} {{title}}-{{seq}}'
        page.name_template.setText(template)
        page.format.setCurrentIndex(page.format.findData('mkv'))
        self.assertIn(preview_name(template, 'mkv'), page.name_preview.text())
        self.assertTrue(preset.toolTip().endswith('.mkv'))
        page.name_template.setText('{{mystery}}')
        self.assertIn('mystery', page.name_preview.text())
        self.assertEqual(page.values()['recording_name_template'], template)
        page.name_template.setText(template)
        page.segment_enabled.setChecked(False)
        self.assertFalse(page.segment_size_enabled.isChecked())
        self.assertFalse(page.segment_size_mb.isEnabled())
        page.segment_size_enabled.click()
        self.assertEqual(page.segment_size_mb.value(), 1024)
        self.assertTrue(page.segment_size_mb.isEnabled())
        edits = []
        page.settings_edited.connect(lambda: edits.append(page.values()))
        page.segment_size_mb.setValue(4096)
        page.segment_by_title.click()
        page.skip_title.setText('重播、挂机')
        page.danmaku_xml.click()
        self.assertEqual(len(edits), 4)
        expected = dict(recording_name_template=template, recording_segment_size_mb=4096,
                        recording_segment_by_title=True, recording_skip_title='重播、挂机', recording_danmaku_xml=True)
        self.assertEqual({key: edits[-1][key] for key in expected}, expected)
        restored = RecordingSettingsPage(page.values())
        self.addCleanup(restored.deleteLater)
        self.assertEqual(restored.values(), page.values())
        self.assertTrue(restored.name_fields['seq'].isChecked())
        self.assertTrue(restored.danmaku_xml.isChecked())
        self.assertTrue(restored.segment_size_enabled.isChecked())
        restored.segment_enabled.click()
        self.assertTrue(restored.segment_minutes.isEnabled())
        self.assertEqual(restored.values()['recording_segment_size_mb'], 4096)
        restored.segment_size_enabled.click()
        self.assertEqual(restored.values()['recording_segment_size_mb'], 0)
        self.assertTrue(restored.segment_minutes.isEnabled())
        restored.segment_size_enabled.click()
        self.assertEqual(restored.values()['recording_segment_size_mb'], 4096)
        page.recording_enabled.setChecked(False)
        self.assertFalse(page.segment_size_enabled.isEnabled())
        self.assertFalse(page.segment_size_mb.isEnabled())
        self.assertFalse(page.file_options.isEnabled())
        self.assertFalse(page.danmaku_xml.isEnabled())
        page.reset()
        self.assertEqual({key: page.values()[key] for key in defaults}, defaults)
        self.assertTrue(page.file_options.isEnabled())

    def test_recording_restore_hidden_literal_template_triggers_save(self):
        page = self.page('recording')
        page.name_template.setText('节目/固定名')
        self.assertTrue(page.name_template.isHidden())
        requests = []
        self.dialog.auto_save.requested.connect(requests.append)
        self.dialog.auto_save.start()
        try:
            page.restore_name.click()
            QTest.qWait(self.dialog.auto_save.timer.interval() + 100)
            self.assertEqual([r['settings'] for r in requests], [{'recording_name_template': ''}])
        finally:
            self.dialog.auto_save.stop()

    def test_recording_file_options_save_only_valid_edits(self):
        page = self.page('recording')
        requests = []
        self.dialog.auto_save.requested.connect(requests.append)
        self.dialog.auto_save.start()
        try:
            page.folder_fields['name'].click()
            page.name_fields['name'].click()
            page.name_fields['date'].click()
            page.segment_size_enabled.click()
            page.skip_title.setText('休息')
            page.segment_by_title.click()
            page.danmaku_xml.click()
            self.dialog.auto_save.flush()
            self.assertEqual(requests[-1]['settings'], {
                'recording_name_template': '{{name}}/{{name}} {{date}}', 'recording_segment_size_mb': 1024,
                'recording_skip_title': '休息', 'recording_segment_by_title': True, 'recording_danmaku_xml': True})
            self.dialog.auto_save.acknowledge()
            page.name_template.setText('../{{name}}')
            page.danmaku_xml.click()
            self.dialog.auto_save.flush()
            self.assertEqual(requests[-1]['settings'], {'recording_danmaku_xml': False})
        finally:
            self.dialog.auto_save.stop()

    def test_recording_directory_default_open_restore_and_replay_only(self):
        from ddm.settings_recording import RecordingSettingsPage
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / 'recordings'
        self.enterContext(patch('ddm.settings_recording.default_recording_directory', return_value=folder))
        page = RecordingSettingsPage({'recording_enabled': False, 'recording_replay_enabled': True})
        self.addCleanup(page.deleteLater)
        self.assertEqual(page.directory.placeholderText(), str(folder))
        self.assertEqual(page.directory.toolTip(), str(folder))
        self.assertEqual(page.values()['recording_dir'], '')
        self.assertFalse(page.restore_directory_button.isEnabled())
        with patch('ddm.settings_recording.QDesktopServices.openUrl', return_value=True) as opened:
            page.open_directory_button.click()
            self.assertIn('自动创建', page.directory_hint.text())
            self.assertFalse(folder.exists())
            opened.assert_not_called()
            page.directory.setText(str(folder.parent))
            page.open_directory_button.click()
            self.assertEqual(Path(opened.call_args.args[0].toLocalFile()), folder.parent)
            page.restore_directory_button.click()
            self.assertEqual(page.values()['recording_dir'], '')
            self.assertEqual(page.directory.toolTip(), str(folder))
            folder.mkdir()
            page.open_directory_button.click()
            self.assertEqual(Path(opened.call_args.args[0].toLocalFile()), folder)
        page._load({'recording_enabled': False, 'recording_replay_enabled': False})
        self.assertFalse(page.open_directory_button.isEnabled())

    def test_directory_picker_keeps_session_choices_and_cancel_does_not_change_path(self):
        from PySide6.QtWidgets import QMenu
        from ddm.settings_recording import RecordingSettingsPage
        page = RecordingSettingsPage({'recording_dir': 'D:/Old'})
        self.addCleanup(page.deleteLater)
        self.assertTrue(page.directory.isClearButtonEnabled())
        page._remember_dir('D:/New')
        page._remember_dir('D:/New')
        page._browse()
        menu = page.browse.findChild(QMenu)
        self.assertEqual(len(menu.actions()), 4)
        menu.close()
        self.assertEqual(page.directory.text(), 'D:/Old')
        page._browse()
        menu = page.browse.findChildren(QMenu)[-1]
        menu.actions()[0].trigger()
        menu.close()
        self.assertEqual(page.directory.text(), 'D:/New')

    def test_recording_controls_save_native_deltas_and_reopen_without_touching_plugin_fields(self):
        from ddm.settings_recording import RecordingSettingsPage
        page = self.page('recording')
        plugin_edit = QLineEdit('plugin-owned')
        page.add_recording_mode(plugin_edit)
        requests = []
        self.dialog.auto_save.requested.connect(requests.append)
        self.dialog.auto_save.start()
        try:
            page.bitrate_stepper.plus.click()
            self.dialog.auto_save.flush()
            self.assertEqual(requests[-1]['settings'], {'recording_codec': 'h264', 'recording_bitrate': 6001})
            self.dialog.auto_save.acknowledge()
            page.segment_enabled.click()
            self.dialog.auto_save.flush()
            self.assertEqual(requests[-1]['settings'], {'recording_segment_enabled': False})
            self.dialog.auto_save.acknowledge()
            page.recording_enabled.setChecked(False)
            self.dialog.auto_save.flush()
            self.assertEqual(requests[-1]['settings'], {'recording_enabled': False})
            self.assertEqual(plugin_edit.text(), 'plugin-owned')
            self.assertTrue(plugin_edit.isEnabled())
            restored = RecordingSettingsPage(page.values())
            try:
                self.assertEqual(restored.values(), page.values())
                self.assertFalse(restored.recording_enabled.isChecked())
                self.assertFalse(restored.segment_enabled.isChecked())
                self.assertFalse(restored.segment_minutes.isEnabled())
                self.assertEqual(restored.codec.currentData(), 'h264')
                self.assertEqual(restored.bitrate.value(), 6001)
            finally:
                restored.deleteLater()
        finally:
            self.dialog.auto_save.stop()

    def test_recording_page_keeps_directory_inline_and_units_outside_at_wide_and_narrow_sizes(self):
        page = self.page('recording')
        controls = (page.directory, page.browse, page.codec, page.bitrate_stepper, page.replay_scope)
        try:
            for font_size in (13, 20):
                theme.configure_appearance({'appearance_font_size': font_size})
                theme.apply('dark')
                self.dialog.setStyleSheet(theme.qss())
                for width in (1200, 760):
                    self.dialog.resize(width, 850)
                    settle()
                    self.assertEqual((page.directory, page.browse, page.codec, page.bitrate_stepper, page.replay_scope), controls)
                    self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0)
                    directory = page.directory.mapTo(page.scroll.widget(), page.directory.rect().center())
                    browse = page.browse.mapTo(page.scroll.widget(), page.browse.rect().center())
                    self.assertLessEqual(abs(directory.y() - browse.y()), 1)
                    self.assertLess(page.directory.mapTo(page.scroll.widget(), page.directory.rect().topRight()).x(),
                                    page.browse.mapTo(page.scroll.widget(), QPoint()).x())
                    for _key, card, _wide in page.sections.entries:
                        self.assertGreaterEqual(card.x(), 0)
                        self.assertLessEqual(card.geometry().right(), page.sections.width())
                    recording = page.sections.section('recording')
                    lefts = [control.mapTo(recording, QPoint()).x() for control in
                             (page.format, page.codec, page.encoder, page.bitrate_stepper, page.fps)]
                    self.assertTrue(page.sections.section('behavior').isAncestorOf(page.segment_stepper))
                    behavior = page.sections.section('behavior')
                    self.assertTrue(behavior.isAncestorOf(page.danmaku_xml))
                    self.assertLess(page.danmaku_xml.y(), page.segment_field.y())
                    self.assertTrue(behavior.isAncestorOf(page.segment_size_mb))
                    self.assertLess(page.segment_field.geometry().bottom(), page.segment_size_field.y())
                    for upper, lower in ((page.segment_enabled, page.segment_size_enabled),
                                         (page.segment_stepper, page.segment_size_stepper)):
                        self.assertEqual(upper.mapTo(behavior, QPoint()).x(), lower.mapTo(behavior, QPoint()).x())
                    for control in (*page.name_presets.values(), *page.name_fields.values(), *page.folder_fields.values(),
                                    page.edit_name, page.restore_name, page.skip_title,
                                    page.segment_by_title, page.name_preview):
                        self.assertTrue(page.file_options.rect().contains(
                            control.mapTo(page.file_options, control.rect().bottomRight())), control.accessibleName())
                        self.assertGreater(control.width(), 0)
                    self.assertEqual(len(set(lefts)), 1, 'Keep the input column aligned beside external units')
                    labels = {label.text() for label in page.findChildren(QLabel)}
                    self.assertTrue({'kbps', 'fps', '分钟', 'MB'}.issubset(labels))
                    for label in page.findChildren(QLabel):
                        if label.text() in ('kbps', 'fps', '分钟', 'MB'):
                            self.assertGreaterEqual(label.width(), label.fontMetrics().horizontalAdvance(label.text()))
                    output = os.environ.get('DDM_RECORDING_PREVIEW')
                    if output:
                        Path(output).mkdir(parents=True, exist_ok=True)
                        self.dialog.grab().save(str(Path(output) / f'recording-{font_size}-{width}.png'))
                        page.file_options.grab().save(str(Path(output) / f'recording-files-{font_size}-{width}.png'))
                        behavior.grab().save(str(Path(output) / f'recording-behavior-{font_size}-{width}.png'))
                    page.folder_fields['name'].click()
                    page.folder_fields['date'].click()
                    page.name_fields['time'].click()
                    page.name_fields['title'].click()
                    page.segment_size_enabled.click()
                    settle()
                    if output:
                        page.file_options.grab().save(str(Path(output) / f'recording-selected-{font_size}-{width}.png'))
                        behavior.grab().save(str(Path(output) / f'recording-segments-{font_size}-{width}.png'))
                    page.segment_size_enabled.click()
                    page.edit_name.click()
                    settle()
                    self.assertTrue(page.name_template.isVisible())
                    for button in page.name_fields.values():
                        self.assertLess(button.geometry().bottom(), page.name_template.y())
                    self.assertLess(page.name_template.mapTo(page.file_options, page.name_template.rect().bottomRight()).y(),
                                    page.segment_by_title.mapTo(page.file_options, QPoint()).y())
                    if output:
                        page.file_options.grab().save(str(Path(output) / f'recording-edit-{font_size}-{width}.png'))
                    page.edit_name.click()
                    page.restore_name.click()
                    settle()
        finally:
            theme.configure_appearance({'appearance_font_size': 13})
            theme.apply('dark')

    def test_shortcut_wheel_and_pip_groups_are_separate_and_match_edit_style(self):
        page = self.page('shortcuts')
        self.assertEqual([key for key, _widget, _wide in page.sections.entries],
                         ['home', 'general', 'fullscreen', 'wheel', 'pip', 'custom_layout', 'drawing'])
        for key in ('volume_up', 'volume_down'):
            edit = page._edits[key]
            self.assertIsInstance(edit, QLineEdit)
            self.assertEqual(edit.property('mouseShortcut'), True)
        wheel = page.sections.section('wheel')
        for _key, card, _wide in page.sections.entries:
            header = card.layout().itemAt(0).layout()
            title = header.itemAt(0).widget()
            button = header.itemAt(1).widget()
            self.assertEqual(title.objectName(), 'SettingsSectionTitle')
            self.assertEqual(button.accessibleName(), '恢复本组')
            self.assertEqual(button.text(), '')
            self.assertIn(title.text(), button.toolTip())
        reset = wheel.layout().itemAt(0).layout().itemAt(1).widget()
        page.search.setText('灵敏度')
        self.assertFalse(page.sections.entries)
        speed = self.dialog.general_page.interface.wheel_speed
        speed.setCurrentIndex(speed.findData(4))
        self.assertEqual(self.dialog.property('settings_wheel_speed'), 4)
        reset.click()
        self.assertEqual(speed.currentData(), 4)
        self.dialog.general_page.interface.reset()
        self.assertEqual(speed.currentData(), 1)
        self.assertIn('pip_volume_up', page.values())
        self.assertIn('pip_volume_down', page.values())

    def test_tray_retains_menu_order_and_visibility(self):
        page = self.page(self.dialog.PAGE_INDEX['tray'])
        header = page.layout().itemAt(0).layout()
        self.assertEqual([header.itemAt(i).widget().text() for i in range(header.count())], ['菜单管理'])
        close_card = self.dialog.general_page.window_options
        self.assertEqual(close_card.close_behavior.buttons['tray'].toolTip(), '右键打开托盘菜单，双击将窗口置于前台。')
        self.assertTrue(close_card.isAncestorOf(self.dialog.general_page._checks['keep_screen_awake']))
        pause_hint = '仅隐藏到托盘时暂停播放。恢复窗口后继续播放，录制不受影响。'
        self.assertEqual(close_card.pause_playback.toolTip(), pause_hint)
        self.assertEqual(close_card.grid.itemAtPosition(2, 0).widget().toolTip(), pause_hint)
        self.assertEqual(page.tray_menu.checks['toggle'].toolTip(), '在托盘菜单中提供显示和隐藏窗口的入口。')
        self.assertEqual(page.preview_audio.toolTip(), '点击直播格调节音量或静音。')
        self.assertEqual(page.tray_menu.layout().itemAt(0).widget().text(), '拖动排序，关掉开关可隐藏菜单项。')
        editor = page.tile_menu
        group = editor.categories.groups['播放与画质']
        self.assertTrue(group.body.isHidden())
        group.header.click()
        editor.move_before('reload', 'mute')
        group.checks['reload'].setChecked(False)
        before = editor.values()
        for width in (760, 1200):
            self.dialog.resize(width, 800)
            settle()
            self.assertEqual(editor.values(), before)
            self.assertTrue(editor.preview.isVisible())
            self.assertTrue(group.body.isVisible())
            self.assertNotIn('reload', dict(editor.preview.rows()))
            self.assertTrue(all(any(row is full for full in editor._choices) for row in editor.preview.choices))
            self.assertFalse(group.checks['reload'].isChecked())

    def test_menu_group_toggle_paints_only_the_settled_rows(self):
        from PySide6.QtCore import QObject
        page = self.page('tray')
        editor = page.tile_menu
        group = editor.categories.groups['播放与画质']
        following = editor.categories.groups['声音']
        # A short preview lets the expanding switches determine the card height.
        editor.set_choices([dict(row, enabled=row['id'] == 'quality') for row in editor.values()])
        settle()
        before = page.values()

        def positions():
            return tuple(widget.mapTo(editor, QPoint()).y() for widget in (group.header, following))

        frames = []

        class Watch(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Paint:
                    frames.append(positions())
                return False

        watch = Watch()
        group.header.installEventFilter(watch)
        for expanded in (True, False):
            initial = positions()
            frames.clear()
            QTest.mouseClick(group.header, Qt.LeftButton)
            first = positions()
            settle()
            self.assertEqual(group.body.isVisible(), expanded)
            self.assertEqual(positions()[0], initial[0])
            self.assertEqual(first, positions())
            self.assertTrue(set(frames) <= {initial, positions()}, frames)
            self.assertEqual(page.values(), before)

    def test_tray_cards_and_menu_controls_fit_narrow_wide_and_large_fonts(self):
        from ddm.dialogs import TraySettingsPage
        from ddm.ui import SegmentedControl, ToggleSwitch
        previous = dict(theme._preferences)
        self.addCleanup(theme.configure_appearance, previous)
        for font_size in (13, 20):
            theme.configure_appearance({'appearance_font_size': font_size})
            page = TraySettingsPage({})
            page.setStyleSheet(theme.qss())
            try:
                self.assertIsInstance(self.dialog.general_page.window_options.close_behavior, SegmentedControl)
                self.assertIsInstance(self.dialog.general_page.window_options.pause_playback, ToggleSwitch)
                categories = page.tile_menu.categories
                group = categories.groups['播放与画质']
                self.assertTrue(all(isinstance(check, ToggleSwitch) for check in group.checks.values()))
                changed = []
                page.tile_menu.changed.connect(lambda: changed.append(True))
                group.header.click()
                before = page.values()
                for width in (500, 1600, 500):
                    page.resize(width, 800)
                    page.show()
                    settle()
                    self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0)
                    expected = 2 if width == 1600 else 1
                    self.assertEqual(page.sections.columns, expected)
                    for widget in (page.tile_menu.preview, categories, *group.checks.values()):
                        if widget.isHidden():
                            continue
                        self.assertTrue(page.scroll.widget().rect().contains(
                            widget.mapTo(page.scroll.widget(), widget.rect().topLeft())))
                        self.assertTrue(page.scroll.widget().rect().contains(
                            widget.mapTo(page.scroll.widget(), widget.rect().bottomRight())))
                    self.assertEqual(page.values(), before)
                    self.assertEqual(changed, [])
                    self.assertEqual(page.findChildren(QScrollArea), [page.scroll])
                    menu_card = page.sections.section('menu')
                    for widget in (page.tile_menu.preview, group.header, group.body, categories):
                        bottom = widget.mapTo(menu_card, widget.rect().bottomRight())
                        self.assertTrue(menu_card.rect().contains(bottom),
                                        (font_size, width, type(widget).__name__, menu_card.rect(), bottom))
                    preview = page.tile_menu.preview
                    if width == 500:
                        self.assertLess(preview.geometry().bottom(), categories.y())
                    else:
                        self.assertLess(preview.geometry().right(), categories.x())
                page.reset()
                self.assertNotIn('close_behavior', page.values())
                self.assertNotIn('tray_pause_playback', page.values())
            finally:
                page.close()
                page.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                settle()

    def test_tray_changes_drag_and_default_restore_use_existing_autosave(self):
        from ddm.tile_menu import MENU_ITEMS, menu_choices
        page = self.page(self.dialog.PAGE_INDEX['tray'])
        self.dialog.auto_save.start()
        requested = []
        self.dialog.auto_save.requested.connect(requested.append)
        options = self.dialog.general_page.window_options
        options.close_behavior.buttons['tray'].click()
        options.pause_playback.setChecked(False)
        editor = page.tile_menu
        rows = dict(editor.preview.rows())
        start = rows['reload'].center().toPoint()
        end = rows['quality'].topLeft().toPoint() + QPoint(25, 1)
        QTest.mousePress(editor.preview, Qt.LeftButton, pos=start)
        QTest.mouseMove(editor.preview, end)
        QTest.mouseRelease(editor.preview, Qt.LeftButton, pos=end)
        ids = [entry['id'] for entry in editor.values()]
        self.assertLess(ids.index('reload'), ids.index('quality'))
        self.assertEqual(editor.preview.selected, 'reload')
        group = editor.categories.groups['录制与回放']
        group.header.click()
        group.checks['instant_replay'].click()
        self.assertNotIn('instant_replay', dict(editor.preview.rows()))
        self.assertFalse(group.checks['instant_replay'].isChecked())
        self.assertFalse(next(entry for entry in editor.values() if entry['id'] == 'instant_replay')['enabled'])
        self.assertTrue(self.dialog.auto_save.timer.isActive())
        self.dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'], {**options.values(), 'tile_context_menu': page.values()['tile_context_menu']})
        saved = page.values()
        self.dialog.auto_save.acknowledge()

        # Reopen from the saved delta without depending on any real configuration.
        from ddm.dialogs import TraySettingsPage
        reopened = TraySettingsPage(saved)
        self.assertEqual(reopened.values(), saved)
        reopened.deleteLater()
        requested.clear()
        editor.set_choices(None)
        self.assertTrue(self.dialog.auto_save.timer.isActive())
        self.dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'], {'tile_context_menu': menu_choices(None)})
        self.assertEqual([entry['id'] for entry in editor.values()], [key for key, _label in MENU_ITEMS])
        self.dialog.auto_save.acknowledge()

    def test_tile_browser_menu_defaults_off_and_uses_current_room_and_order(self):
        from types import SimpleNamespace
        from ddm.room_navigation import RoomNavigation
        from ddm.tile_menu import OPEN_ROOM_BROWSER
        from ddm.tile_widgets import Tile

        editor = self.page(self.dialog.PAGE_INDEX['tray']).tile_menu
        switch = editor.categories.groups['播放与画质'].checks[OPEN_ROOM_BROWSER]
        self.assertFalse(switch.isChecked())
        editor.set_choices([{'id': 'reload', 'enabled': True}])
        self.assertFalse(switch.isChecked())
        self.assertNotIn(OPEN_ROOM_BROWSER, dict(editor.preview.rows()))

        tile = Tile({'room_id': '123'})
        self.addCleanup(tile.deleteLater)
        platform = SimpleNamespace(room_url=lambda room_id: 'https://example.invalid/live/' + room_id.split(':')[1])
        navigation = RoomNavigation(SimpleNamespace(plugins=SimpleNamespace(platforms={'fixture': platform})))
        settings = {'tile_context_menu': editor.values()}
        tile.menu_control.bind_room_navigation(settings, navigation)

        def actions():
            menu = tile.build_menu()
            self.addCleanup(menu.deleteLater)
            return {action.data(): action for action in menu.actions() if not action.isSeparator()}

        self.assertNotIn(OPEN_ROOM_BROWSER, actions())
        switch.click()
        editor.move_before(OPEN_ROOM_BROWSER, 'reload')
        settings['tile_context_menu'] = editor.values()
        self.assertIn(OPEN_ROOM_BROWSER, dict(editor.preview.rows()))
        with patch('ddm.room_navigation.webbrowser.open', return_value=True) as browser:
            ordered = actions()
            self.assertLess(list(ordered).index(OPEN_ROOM_BROWSER), list(ordered).index('reload'))
            action = ordered[OPEN_ROOM_BROWSER]
            self.assertEqual(action.text(), '用默认浏览器打开直播间')
            action.trigger()
            browser.assert_called_once_with('https://live.bilibili.com/123')
            tile.set_room({'room_id': 'fixture:456'})
            tile.setProperty('fullscreen', True)
            actions()[OPEN_ROOM_BROWSER].trigger()
            self.assertEqual(browser.call_args.args, ('https://example.invalid/live/456',))
            tile.setProperty('fullscreen', False)
            tile.setProperty('pictureInPictureIndependent', True)
            self.assertIn(OPEN_ROOM_BROWSER, actions())
            tile.set_room({'room_id': 'unsupported:789'})
            self.assertNotIn(OPEN_ROOM_BROWSER, actions())
            tile.set_room({})
            self.assertNotIn(OPEN_ROOM_BROWSER, actions())
            self.assertEqual(browser.call_count, 2)

        editor.set_choices(None)
        self.assertFalse(switch.isChecked())
        self.assertNotIn(OPEN_ROOM_BROWSER, dict(editor.preview.rows()))

    def test_separate_menu_sections_preserve_drafts_and_save_only_tray_edits(self):
        from ddm.tray_menu import tray_menu_choices
        from ddm.dialogs import TraySettingsPage
        page = self.page(self.dialog.PAGE_INDEX['tray'])
        self.dialog.auto_save.start()
        requested = []
        self.dialog.auto_save.requested.connect(requested.append)
        before = page.values()
        settle()
        self.assertTrue(page.tray_menu.isVisible())
        self.assertTrue(page.tile_menu.isVisible())
        self.dialog.auto_save.flush()
        self.assertFalse(requested, 'Opening both menu sections must not save a preference')
        page.preview_audio.click()
        page.tray_menu.checks['layout_pip'].click()
        page.tray_menu.checks['layout_preview'].click()
        page.tray_menu.move_before('exit', 'pip')
        expected = page.tray_menu.values()
        self.dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'], {'tray_context_menu': expected, 'tray_preview_audio': True})
        self.dialog.auto_save.acknowledge()
        self.assertEqual(page.tile_menu.values(), before['tile_context_menu'])
        self.assertEqual(page.tray_menu.values(), expected)
        reopened = TraySettingsPage(page.values())
        self.assertEqual(reopened.tray_menu.values(), expected)
        self.assertTrue(reopened.preview_audio.isChecked())
        reopened.deleteLater()
        page.reset()
        self.assertFalse(page.preview_audio.isChecked())
        self.assertEqual(page.tray_menu.values(), tray_menu_choices(None))
        self.assertEqual(page.tile_menu.values(), before['tile_context_menu'])

    def test_input_menu_pins_order_visibility_preview_and_autosave(self):
        from ddm.dialogs import TraySettingsPage
        page = self.page('tray')
        editor = page.input_menu
        before = page.values()
        save = self.dialog.auto_save
        requested = []
        save.requested.connect(requested.append)
        save.start()

        preview = editor.preview
        self.assertEqual(preview.pins, ['edit-cut', 'edit-copy', 'edit-paste'])
        self.assertFalse(editor.pins['edit-undo'].isEnabled())
        editor.pins['edit-cut'].click()
        self.assertEqual(preview.pins, ['edit-copy', 'edit-paste'])
        self.assertGreater(preview.cells['edit-cut'].top(), preview.cells['edit-copy'].bottom())
        self.assertTrue(editor.pins['edit-undo'].isEnabled())
        editor.pins['edit-undo'].click()
        self.assertEqual(preview.pins, ['edit-undo', 'edit-copy', 'edit-paste'])
        editor.move_before('select-all', 'edit-redo')
        self.assertLess(preview.cells['select-all'].top(), preview.cells['edit-redo'].top())
        editor.checks['edit-paste'].click()
        self.assertFalse(editor.pins['edit-paste'].isChecked())
        self.assertFalse(editor.pins['edit-paste'].isEnabled())
        self.assertNotIn('edit-paste', preview.cells)
        self.assertEqual(preview.pins, ['edit-undo', 'edit-copy'])
        expected = editor.values()
        self.assertEqual(self.dialog.property('inputMenuChoices'), expected)
        self.assertEqual([row['id'] for row in expected if row['pinned']], preview.pins)
        self.assertTrue(save.timer.isActive())
        save.flush()
        self.assertEqual(requested[-1]['settings'], {'input_context_menu': expected})
        save.acknowledge()
        reopened = TraySettingsPage(page.values())
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.input_menu.values(), expected)
        page.reset()
        save.flush()
        self.assertEqual(requested[-1]['settings'], {'input_context_menu': before['input_context_menu']})
        save.acknowledge()
        self.assertEqual(page.values(), before)
        self.assertEqual(preview.pins, ['edit-cut', 'edit-copy', 'edit-paste'])
        self.assertEqual(self.dialog.property('inputMenuChoices'), editor.values())

    def test_input_menu_keeps_last_visible_action(self):
        editor = self.page('tray').input_menu
        for key, check in editor.checks.items():
            if key != 'select-all':
                check.click()
        self.assertFalse(editor.checks['select-all'].isEnabled())
        editor.set_enabled('select-all', False)
        self.assertEqual([row['id'] for row in editor.values() if row['enabled']], ['select-all'])
        editor.checks['edit-cut'].click()
        self.assertTrue(editor.checks['select-all'].isEnabled())
        self.assertFalse(editor.pins['edit-cut'].isChecked())

    def test_both_menu_sections_fit_large_fonts_and_narrow_wide_sizes(self):
        from ddm.dialogs import TraySettingsPage
        previous = dict(theme._preferences)
        self.addCleanup(theme.configure_appearance, previous)
        for font_size in (13, 20):
            theme.configure_appearance({'appearance_font_size': font_size})
            page = TraySettingsPage({})
            page.setStyleSheet(theme.qss())
            try:
                before = page.values()
                for width in (500, 1600, 500):
                    page.resize(width, 850)
                    page.show()
                    settle()
                    self.assertLess(page.sections.section('menu').geometry().bottom(),
                                    page.sections.section('tray_menu').y())
                    self.assertLess(page.sections.section('tray_menu').geometry().bottom(),
                                    page.sections.section('input_menu').y())
                    for key, pin in page.input_menu.pins.items():
                        check = page.input_menu.checks[key]
                        self.assertTrue(page.input_menu.items.rect().contains(pin.geometry()))
                        self.assertLess(pin.geometry().right(), check.x())
                    for kind, editor in (('tray_menu', page.tray_menu), ('menu', page.tile_menu),
                                         ('input_menu', page.input_menu)):
                        self.assertTrue(editor.isVisible())
                        self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0)
                        card = page.sections.section(kind)
                        other = editor.categories if editor is page.tile_menu else editor.items
                        for child in (other, editor.preview):
                            self.assertTrue(card.rect().contains(child.mapTo(card, child.rect().bottomRight())),
                                            (font_size, width, kind, child.geometry(), card.rect()))
                        self.assertEqual(page.values(), before)
            finally:
                page.close()
                page.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                settle()


class AppearanceEditorTests(unittest.TestCase):
    def test_embedded_controls_keep_values_scene_links_and_narrow_geometry(self):
        from copy import deepcopy
        from types import SimpleNamespace
        from PySide6.QtCore import QObject, Signal
        from PySide6.QtWidgets import QWidget
        from ddm.dialogs import AppearanceSettingsPage
        from ddm.skin_preview import SkinPreview
        from ddm.ui import SegmentedControl, SettingsSlider, SettingsSurface, SettingsValueLabel, ToggleSwitch

        class Layer(QObject):
            frameReady = Signal()
            path, image, mask = 'fixture.mp4', None, 35
            gpu_error = ''

        class Controller(QObject):
            changed = Signal()
            override, error = None, ''

        owner = QWidget()
        owner.settings = deepcopy(config.DEFAULT_SETTINGS)
        owner.settings['skin_background'] = 'fixture.mp4'
        owner.skin_controller = Controller(owner)
        owner.skin_controller.window = owner
        owner.skin_controller.layer = Layer(owner)

        def set_skin(values):
            owner.settings.update(values)
            owner.skin_controller.layer.mask = values['skin_mask']
            owner.skin_controller.layer.path = values['skin_background']
            owner.skin_controller.changed.emit()

        owner.set_skin = set_skin
        owner.set_skin_parts = lambda values: owner.settings.update(skin_parts=values)
        # Native playback and recursive screenshots are outside this layout check.
        with patch.object(SkinPreview, 'capture_interface'):
            page = AppearanceSettingsPage(owner.settings, skin_controller=owner.skin_controller)
            page.setProperty('settingsGlassWindow', True)
            page.setStyleSheet(theme.qss())
            page.show()
            try:
                editor = page.parts_editor
                background = editor.background_controls
                self.assertEqual(editor.findChildren(SettingsSurface), [editor.editor_card])
                self.assertTrue(editor.editor_card.isAncestorOf(editor.preview))
                self.assertTrue(editor.editor_card.isAncestorOf(background.choose))
                self.assertIsInstance(editor.scenes, SegmentedControl)
                self.assertIsInstance(background.video_toggle, ToggleSwitch)
                self.assertIsInstance(background.mask_slider, SettingsSlider)
                self.assertIsInstance(background.mask_label, SettingsValueLabel)
                for mode in ('light', 'dark'):
                    theme.apply(mode)
                    for width, columns in ((1100, 2), (540, 1)):
                        page.resize(width, 850)
                        settle()
                        self.assertEqual(editor.sections.columns, columns)
                        editor._select_part('background')
                        for asset in ('still.png', 'clip.mp4', 'still.png', 'clip.mp4'):
                            owner.set_skin(dict(background.values(), skin_background=asset))
                            settle()
                            self.assertGreaterEqual(background.height(), background.minimumSizeHint().height())
                            self.assertGreaterEqual(background.mask_toggle.y() - background.gallery.geometry().bottom(), 10)
                            self.assertEqual(background.video_mode_row.isVisible(), asset.endswith('.mp4'))
                            self.assertTrue(editor.editor_card.rect().contains(
                                background.mapTo(editor.editor_card, background.rect().bottomRight())))
                        self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0)
                        preview = editor.sections.section('preview')
                        controls = editor.sections.section('controls')
                        if columns == 2:
                            self.assertEqual(preview.y(), controls.y())
                            self.assertLess(preview.geometry().right(), controls.x())
                        else:
                            self.assertLess(preview.geometry().bottom(), controls.y())
                        for index, part in enumerate(('background', 'settings', 'layout_menu')):
                            scenes = tuple(editor.scenes.buttons.values())
                            scenes[(index + 1) % 3].click()
                            scenes[index].click()
                            settle()
                            self.assertEqual(editor.part.currentData(), part)
                            self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0)
                            reset = background.clear if part == 'background' else editor.builtin_button
                            self.assertTrue(reset.isVisible())
                            self.assertTrue(preview.isAncestorOf(editor.scenes))
                            self.assertTrue(controls.isAncestorOf(reset))
                            self.assertLess(editor.selection_title.geometry().right(), reset.x())
                            self.assertLess(editor.scenes.geometry().bottom(), editor.preview.y())
                            self.assertEqual(reset.width(), 180)
                            self.assertEqual(background.clear.isVisible(), part == 'background')
                            self.assertEqual(editor.builtin_button.isVisible(), part != 'background')
                            if part == 'background':
                                self.assertLess(background.gallery.geometry().bottom(), background.mask_toggle.y())
                                self.assertLess(background.mask_toggle.geometry().bottom(), background.mask_slider.y())
                                self.assertTrue(background.rect().contains(background.video_row.geometry()))
                                self.assertTrue(background.rect().contains(background.video_mode_row.geometry()))
                                self.assertLess(background.video_row.geometry().bottom(), background.video_mode_row.y())
                        editor._select_part('buttons.settings')
                        self.assertEqual(editor.scenes.value(), 'main')
                editor._select_part('background')
                self.assertTrue(background.video_toggle.isVisible())
                page.resize(360, 800)
                background.video_mode_row.setStyleSheet('QLabel {font-size: 17px;}')
                settle()
                self.assertTrue(background.video_mode_row.rect().contains(background.video_mode.geometry()))
                background.video_mode.buttons['smooth'].click()
                self.assertEqual(owner.settings['skin_video_mode'], 'smooth')
                background.video_toggle.click()
                self.assertFalse(background.video_mode.isEnabled())
                self.assertFalse(owner.settings['skin_video_enabled'])
                background.mask_slider.setValue(47)
                self.assertEqual(owner.settings['skin_mask'], 47)
                self.assertEqual(background.mask_label.text(), '47%')
                self.assertEqual(background.mask_slider.width(), theme.SETTINGS_SLIDER_WIDTH)
                background.clear.click()
                self.assertEqual(owner.settings['skin_background'], '')
                self.assertEqual(owner.settings['skin_mask'], 35)
                self.assertTrue(owner.settings['skin_video_enabled'])
                owner.settings['skin_parts'] = {'settings': {'radius': 13}, 'layout_menu': {'radius': 12}}
                editor._select_part('settings')
                editor.builtin_button.click()
                self.assertEqual(owner.settings['skin_parts'], {
                    'settings': {'radius': 13, 'builtin': True}, 'layout_menu': {'radius': 12}})
                owner.skin_controller.layer.path = 'fixture.png'
                background.sync()
                self.assertTrue(background.video_row.isHidden())
                self.assertTrue(background.video_mode_row.isHidden())
                self.assertTrue(background.video_toggle.isHidden())
            finally:
                page.close()
                page.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                owner.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


if __name__ == '__main__':
    unittest.main()
