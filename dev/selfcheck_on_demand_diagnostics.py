"""On-demand lifecycle and pipe checks; fixtures are not bug reproductions."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PySide6.QtCore import QMimeData, QPoint, Qt
from PySide6.QtGui import QDrag
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from ddm.on_demand_diagnostics import DiagnosticEndpoint, folder_snapshot
from ddm.widgets import Sidebar


class OnDemandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.window = QWidget()
        self.window.setGeometry(-12000, -12000, 500, 700)
        self.window.sidebar = Sidebar([dict(room_id=str(i), uname='PRIVATE_NAME') for i in range(5)],
                                      self.window, auto_compact=False)
        self.window.sidebar.setGeometry(0, 0, 248, 650)
        self.window.show()
        self.app.processEvents()
        self.addCleanup(self.window.close)
        self.name = 'DDMonitorCE-test-' + uuid.uuid4().hex
        self.endpoint = DiagnosticEndpoint(self.window, self.root / 'logs', self.root, name=self.name)
        self.assertTrue(self.endpoint.listening)
        self.addCleanup(self.endpoint.close)
        self.sockets = []
        self.addCleanup(lambda: [socket.abort() for socket in self.sockets])

    def wait(self, predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            QTest.qWait(5)
        self.fail('Timed out waiting for diagnostic state')

    def connect(self, request):
        socket = QLocalSocket()
        self.sockets.append(socket)
        socket.connectToServer(self.name)
        self.wait(lambda: socket.state() == QLocalSocket.ConnectedState)
        socket.write(request)
        socket.flush()
        return socket

    def request(self, mode):
        return self.connect(json.dumps(dict(protocol=1, mode=mode)).encode() + b'\n')

    def reply(self, socket):
        self.wait(socket.canReadLine)
        return json.loads(bytes(socket.readLine()))

    def test_idle_endpoint_has_no_capture_timers_logs_or_wrappers(self):
        original = QDrag.exec
        QTest.qWait(50)
        self.assertIsNone(self.endpoint.active)
        self.assertFalse((self.root / 'logs').exists())
        self.assertFalse(self.endpoint.findChildren(type(self.window.sidebar.drag_session.timer)))
        self.assertIs(QDrag.exec, original)

    def test_playback_pipe_captures_live_state_and_disconnect_removes_observers(self):
        self.window.players = {}
        self.window.wall = SimpleNamespace(tiles=[])
        socket = self.request('playback')
        self.assertEqual(self.reply(socket)['status'], 'armed')
        observer = self.endpoint.active['observer']
        self.assertTrue(observer.timer.isActive())
        self.assertEqual(self.reply(self.request('folders'))['reason'], 'capture-busy')
        observer.started -= 61
        observer.sample()
        reply = self.reply(socket)
        self.assertEqual(reply['reason'], 'limit')
        self.assertTrue(any(row['stage'] == 'playback-sample' for row in reply['records']))
        self.assertIsNone(self.endpoint.active)
        socket = self.request('playback')
        self.assertEqual(self.reply(socket)['status'], 'armed')
        observer = self.endpoint.active['observer']
        socket.abort()
        self.wait(lambda: self.endpoint.active is None)
        self.assertTrue(observer.closed)

    def test_floating_chat_motion_and_qt_timings_for_current_and_new_windows(self):
        from PySide6.QtCore import QRect
        from ddm.danmaku_float_window import DanmakuFloatWindow
        from ddm.danmaku_widgets import DanmakuPanel

        def floating(owner):
            window = DanmakuFloatWindow(owner, SimpleNamespace(), QRect(20, 20, 400, 300))
            panel = DanmakuPanel(window)
            panel.body.setPlainText('PRIVATE_MESSAGE\n' * 13)
            window.stack.addWidget(panel)
            window.show()
            self.addCleanup(window.close)
            self.app.processEvents()
            return window

        first = floating(self.window)
        socket = self.connect(b'{"protocol":1,"mode":"danmaku-float","seconds":5}\n')
        self.assertEqual(self.reply(socket)['timeout_seconds'], 5)
        observer = self.endpoint.active['observer']
        self.wait(lambda: observer.heartbeat.count > 0)
        second = floating(self.window)
        other_owner = QWidget()
        self.addCleanup(other_owner.close)
        unrelated = floating(other_owner)
        unrelated.resize(450, 400)
        observer.beat.stop()
        with patch('ddm.danmaku_float_diagnostics.perf_counter', return_value=1.0) as clock:
            first.move(40, 40)
            second.move(80, 50)
            clock.return_value = 1.02
            first.move(60, 60)
            clock.return_value = 2.0
            first.move(70, 60)
            first.resize(420, 300)
            second.resize(400, 350)
            clock.return_value = 2.03
            with patch.object(first, '_resize', SimpleNamespace(press=True), create=True):
                first.setGeometry(60, 60, 430, 300)
            second.resize(400, 380)
            first.resize(410, 280)
            self.app.processEvents()
        observer.finish()
        report = self.reply(socket)['records'][-2]
        self.assertEqual(report['stage'], 'danmaku-float-summary')
        self.assertEqual(report['windows_seen'], 2)
        self.assertEqual(report['max_blocks'], 14)
        self.assertGreater(report['heartbeat_ms']['count'], 0)
        self.assertEqual(report['phases']['resize-commit']['count'], 1)
        self.assertNotIn('event', vars(first))
        self.assertNotIn('viewportEvent', vars(second.stack.currentWidget().body))
        motion = report['motion']
        self.assertEqual({k: v['changes'] for k, v in motion.items()},
                         dict(move=4, horizontal=2, vertical=2, both=1))
        self.assertEqual(motion['move']['idle_breaks'], 1)
        self.assertEqual(motion['move']['interval_ms']['count'], 1)
        self.assertEqual(motion['move']['interval_ms']['max'], 20)
        self.assertEqual(motion['horizontal']['interval_ms']['max'], 30)
        self.assertEqual(motion['vertical']['interval_ms']['max'], 30)
        for name in ('float-resize', 'float-paint', 'viewport-resize', 'viewport-paint',
                     'panel-resize', 'header-layout'):
            self.assertGreater(report['phases'][name]['count'], 0)
        self.assertNotIn('PRIVATE_', json.dumps(report))

    def test_floating_chat_idle_and_disconnect_uninstall_hooks(self):
        from ddm.danmaku_float_window import DanmakuFloatWindow
        original = DanmakuFloatWindow.__init__
        for abort in (True, False):
            socket = self.request('danmaku-float')
            self.assertEqual(self.reply(socket)['status'], 'armed')
            observer = self.endpoint.active['observer']
            self.assertTrue(observer.timer.isActive())
            self.assertIsNot(DanmakuFloatWindow.__init__, original)
            if abort:
                window = DanmakuFloatWindow(self.window, SimpleNamespace(), self.window.rect())
                self.addCleanup(window.close)
                self.assertIn('event', vars(window))
                socket.abort()
                self.wait(lambda: self.endpoint.active is None)
                self.assertNotIn('event', vars(window))
                self.assertNotIn('setGeometry', vars(window))
            else:
                observer.timer.start(10)
                report = self.reply(socket)['records'][-2]
                self.assertEqual(report['windows_seen'], 0)
                self.assertFalse(report['phases'])
                self.assertFalse(any(item['changes'] for item in report['motion'].values()))
            self.assertIs(DanmakuFloatWindow.__init__, original)

    def test_floating_chat_deleted_during_capture_does_not_break_timeout_cleanup(self):
        from PySide6.QtCore import QEvent
        from shiboken6 import isValid
        from ddm.danmaku_float_window import DanmakuFloatWindow
        from ddm.danmaku_widgets import DanmakuPanel

        original = DanmakuFloatWindow.__init__
        socket = self.request('danmaku-float')
        self.assertEqual(self.reply(socket)['status'], 'armed')
        observer = self.endpoint.active['observer']
        window = DanmakuFloatWindow(self.window, SimpleNamespace(), self.window.rect())
        panel = DanmakuPanel(window)
        window.stack.addWidget(panel)
        window.show()
        self.assertIn('viewportEvent', vars(panel.body))
        with self.assertNoLogs(level='ERROR'):
            window.close()
            window.deleteLater()
            self.app.sendPostedEvents(None, QEvent.DeferredDelete)
            self.assertFalse(isValid(window))
            self.assertFalse(isValid(panel))
            observer.timer.start(10)
            report = self.reply(socket)['records'][-2]
        self.assertEqual(report['windows_seen'], 1)
        self.assertIsNone(self.endpoint.active)
        self.assertIs(DanmakuFloatWindow.__init__, original)
        self.assertFalse(observer.frames)
        self.assertFalse(observer.panels)

    def test_folder_snapshot_preserves_wrong_geometry_without_layout_or_screenshot(self):
        item = self.window.sidebar._items[0]
        item.move(item.pos() + QPoint(0, 300))
        before = [(entry.geometry(), entry.isHidden(), entry.internalWinId())
                  for entry in self.window.sidebar._items]
        with patch.object(self.window.sidebar.list_box, 'relayout', side_effect=AssertionError('No layout')), \
                patch.object(QWidget, 'winId', side_effect=AssertionError('No new HWND')), \
                patch.object(QWidget, 'grab', side_effect=AssertionError('No screenshot')):
            state = folder_snapshot(self.window.sidebar)
        self.assertGreater(state['mismatches'], 0)
        self.assertEqual(before, [(entry.geometry(), entry.isHidden(), entry.internalWinId())
                                  for entry in self.window.sidebar._items])
        self.assertNotIn('PRIVATE_', json.dumps(state))

    def test_sidebar_performance_observes_card_drag_and_two_scroll_axes(self):
        from ddm.sidebar_drag import ROOM_MIME
        sidebar = self.window.sidebar
        session, card = sidebar.drag_session, sidebar._items[0]
        socket = self.request('sidebar-performance')
        self.assertEqual(self.reply(socket)['status'], 'armed')
        observer = self.endpoint.active['observer']
        mime = QMimeData()
        mime.setData(ROOM_MIME, b'fixture')
        for drop in (False, True):
            pixmap = card._drag_pixmap()
            self.assertTrue(session.start(card, mime, pixmap, QPoint(), QPoint(-20000, -20000)))
            session._update_target()
            if drop:
                session.finish()
            else:
                session.cancel()
        for bar in (sidebar.scroll.horizontalScrollBar(), sidebar.scroll.verticalScrollBar()):
            bar.setRange(0, 100)
            bar.setValue(20)
            bar.setValue(40)
        sidebar._refresh_visible_covers()
        observer.finish()
        report = self.reply(socket)['records'][-2]
        self.assertEqual(report['stage'], 'sidebar-performance')
        self.assertEqual(report['phases']['card-pixmap']['calls'], 2)
        self.assertEqual(report['phases']['drag-start']['calls'], 2)
        self.assertGreaterEqual(report['phases']['drag-target']['calls'], 2)
        self.assertEqual(report['phases']['drag-cleanup']['calls'], 2)
        self.assertEqual(report['phases']['scroll-covers']['calls'], 1)
        self.assertEqual(report['drag_outcomes'], dict(accepted=0, rejected=1, cancelled=1))
        for axis in ('horizontal', 'vertical'):
            self.assertGreaterEqual(report['scroll'][axis]['changes'], 2)
        self.assertIn('drag+scroll', report['heartbeat'])
        self.assertNotIn('PRIVATE_', json.dumps(report))
        self.assertNotIn('start', vars(session))

    def test_sidebar_performance_disconnect_restores_hooks_and_stops_scrolling_capture(self):
        from ddm.sidebar_item import NavItem
        original = NavItem._drag_pixmap
        socket = self.request('sidebar-performance')
        self.assertEqual(self.reply(socket)['status'], 'armed')
        observer = self.endpoint.active['observer']
        self.assertEqual(self.reply(self.request('drag'))['reason'], 'capture-busy')
        socket.abort()
        self.wait(lambda: self.endpoint.active is None)
        self.assertTrue(observer.stopped.is_set())
        self.assertFalse(observer.sampler.worker.is_alive())
        self.assertIs(NavItem._drag_pixmap, original)
        self.assertFalse(observer.scroll.connections)

    def test_delay_stacks_belong_to_the_completed_heartbeat_only(self):
        from ddm.heartbeat_stacks import HeartbeatStacks
        sampler = HeartbeatStacks()
        sampler.worker.start()
        try:
            deadline = time.monotonic() + 3
            while not sampler.samples and time.monotonic() < deadline:
                time.sleep(.01)
            elapsed, samples = sampler.pulse(time.perf_counter())
            self.assertGreaterEqual(elapsed, 45)
            self.assertTrue(any(frame['function'] == self._testMethodName
                                for sample in samples for frame in sample['stack']))
            self.assertEqual(sampler.pulse(time.perf_counter())[1], [])
        finally:
            sampler.stop()

    def test_dock_hover_uses_bounded_capture_and_stops_on_disconnect(self):
        socket = self.request('dock-hover')
        self.assertEqual(self.reply(socket)['timeout_seconds'], 60)
        observer = self.endpoint.active['observer']
        self.assertTrue(observer.timer.isActive())
        self.assertEqual(self.reply(self.request('folders'))['reason'], 'capture-busy')
        observer.started -= 61
        observer.sample_pointer()
        complete = self.reply(socket)
        self.assertEqual((complete['mode'], complete['reason']), ('dock-hover', 'timeout'))
        self.assertIn('dock-hover-armed', [row['stage'] for row in complete['records']])
        self.assertIsNone(self.endpoint.active)

        socket = self.request('dock-hover')
        self.assertEqual(self.reply(socket)['status'], 'armed')
        observer = self.endpoint.active['observer']
        socket.abort()
        self.wait(lambda: self.endpoint.active is None)
        self.assertTrue(observer.closed)

    def test_folder_pipe_reply_and_log_are_complete_and_single_use(self):
        reply = self.reply(self.request('folders'))
        self.assertEqual(reply['status'], 'complete')
        self.assertFalse(reply['history_available'])
        self.assertEqual(reply['reason'], 'snapshot-finished')
        self.assertIsNone(self.endpoint.active)
        log = self.root / 'logs/on-demand.jsonl'
        contents = log.read_bytes()
        QTest.qWait(40)
        self.assertEqual(log.read_bytes(), contents)
        self.assertNotIn(b'PRIVATE_', contents)

    def test_invalid_and_oversized_requests_never_start_capture(self):
        for request in (b'{"protocol":1,"mode":"execute"}\n', b'[]\n',
                        b'{"protocol":1,"mode":"folders","path":"private"}\n',
                        b'{"protocol":1,"mode":"danmaku-float","seconds":61}\n',
                        b'{"protocol":1,"mode":"sidebar-performance","seconds":61}\n'):
            self.assertEqual(self.reply(self.connect(request))['status'], 'error')
        socket = self.connect(b'x' * 4097)
        self.wait(lambda: socket.state() == QLocalSocket.UnconnectedState)
        self.assertFalse((self.root / 'logs').exists())

    def test_drag_disconnect_timeout_and_busy_restore_all_hooks(self):
        original = QDrag.exec
        cleanup = self.window.sidebar.drag_session._cleanup
        socket = self.request('drag')
        self.assertEqual(self.reply(socket)['status'], 'armed')
        self.assertEqual(self.reply(self.request('folders'))['reason'], 'capture-busy')
        self.assertIsNot(QDrag.exec, original)
        socket.abort()
        self.wait(lambda: self.endpoint.active is None)
        self.assertIs(QDrag.exec, original)
        self.assertEqual(self.window.sidebar.drag_session._cleanup, cleanup)
        socket = self.request('drag')
        self.assertEqual(self.reply(socket)['status'], 'armed')
        self.endpoint.active['observer'].timer.start(10)
        self.assertEqual(self.reply(socket)['reason'], 'timeout')
        self.assertIs(QDrag.exec, original)

    def test_drawing_drag_capture_reports_constraint_and_geometry_phases(self):
        interaction = SimpleNamespace(move_capture=None)
        self.window.wall = SimpleNamespace(_border_interaction=interaction)
        socket = self.request('drag')
        self.assertEqual(self.reply(socket)['status'], 'armed')
        probe = interaction.move_capture
        probe.free_move_started()
        now = time.perf_counter()
        probe.free_move_frame(now - .004, now - .002, now - .005, True)
        probe.free_move_frame(now, now, now, False)
        probe.free_move_ended('released', now)
        result = self.reply(socket)
        record = next(r for r in result['records'] if r['stage'] == 'free-move-summary')
        self.assertEqual((record['frames'], record['applied_frames']), (2, 1))
        self.assertAlmostEqual(record['constraint_ms']['max'], 2.0, places=2)
        self.assertGreaterEqual(record['geometry_ms']['max'], 2.0)
        self.assertIsNone(interaction.move_capture)

    def test_native_drag_result_is_preserved_and_capture_stops_after_one_attempt(self):
        with patch.object(QDrag, 'exec', return_value='fixture-ignore') as original:
            socket = self.request('drag')
            self.assertEqual(self.reply(socket)['status'], 'armed')
            self.assertEqual(QDrag(self.window.sidebar).exec(), 'fixture-ignore')
            reply = self.reply(socket)
            self.assertEqual(reply['reason'], 'attempt-finished')
            self.assertEqual(next(r['action'] for r in reply['records'] if r['stage'] == 'drag-return'), 'fixture-ignore')
            self.assertIs(QDrag.exec, original)
            original.assert_called_once()

    def test_cancel_during_native_drag_does_not_write_when_drag_later_returns(self):
        def cancel_inside_drag(*args, **kwargs):
            self.endpoint.active['observer'].finish('timeout')
            log = self.root / 'logs/on-demand.jsonl'
            self.stopped_contents = log.read_bytes()
            return 'fixture-ignore'
        with patch.object(QDrag, 'exec', side_effect=cancel_inside_drag):
            socket = self.request('drag')
            self.assertEqual(self.reply(socket)['status'], 'armed')
            self.assertEqual(QDrag(self.window.sidebar).exec(), 'fixture-ignore')
            self.assertEqual(self.reply(socket)['reason'], 'timeout')
            self.assertEqual((self.root / 'logs/on-demand.jsonl').read_bytes(), self.stopped_contents)

    @unittest.skipUnless(os.name == 'nt', 'Windows .NET pipe interoperability')
    def test_dotnet_tool_connects_to_qt_and_packages_exact_live_evidence(self):
        # Compile the existing console test driver, which uses the actual tool client/collector.
        from selfcheck_diagnostics import DiagnosticTests
        DiagnosticTests.compiler = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework/v4.0.30319/csc.exe'
        driver = self.root / 'client.exe'
        DiagnosticTests.compile(driver, [ROOT / 'tools/diagnostics/Collector.cs',
            ROOT / 'tools/diagnostics/NativeDependencies.cs', ROOT / 'tools/diagnostics/Program.cs',
            ROOT / 'dev/diagnostics_tests.cs'])
        (self.root / 'main.py').write_text('# fixture: never execute\n', encoding='utf-8')
        self.endpoint.close()
        self.endpoint = DiagnosticEndpoint(self.window, self.root / 'logs', self.root)
        self.addCleanup(self.endpoint.close)
        import zipfile
        for mode in ('folders', 'drag', 'dock-hover', 'unsupported-host'):
            output = self.root / mode
            output.mkdir()
            pid = 2147483000 if mode == 'unsupported-host' else os.getpid()
            with patch.object(QDrag, 'exec', return_value=Qt.IgnoreAction):
                process = subprocess.Popen([str(driver), '--live-capture', str(self.root), str(pid),
                                            'folders' if mode == 'unsupported-host' else mode, str(output)],
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                if mode == 'drag':
                    self.wait(lambda: self.endpoint.active is not None and self.endpoint.active['observer'] is not None)
                    self.assertEqual(QDrag(self.window.sidebar).exec(), Qt.IgnoreAction)
                if mode == 'dock-hover':
                    self.wait(lambda: self.endpoint.active is not None and self.endpoint.active['observer'] is not None)
                    observer = self.endpoint.active['observer']
                    for _ in range(110):
                        observer.record('dock-hover-event', event='Paint')
                    observer.emit('dock-hover-mismatch', reason='missing-on-entry')
                    observer.finish('mismatch-found')
                self.wait(lambda: process.poll() is not None, timeout=40)
                stdout, stderr = process.communicate()
            self.assertEqual(process.returncode, 0, stderr)
            with zipfile.ZipFile(next(output.glob('*.zip'))) as archive:
                evidence = json.loads(archive.read('live-capture.json'))
                self.assertEqual(evidence['status'], 'external-only' if mode == 'unsupported-host' else 'captured')
                if mode != 'unsupported-host':
                    self.assertEqual(evidence['host']['pid'], os.getpid())
                if mode == 'dock-hover':
                    self.assertEqual(evidence['host']['reason'], 'mismatch-found')
                    stages = [row['stage'] for row in evidence['host']['records']]
                    self.assertIn('dock-hover-armed', stages)
                    self.assertEqual(stages[-2:], ['dock-hover-mismatch', 'capture-ended'])
                self.assertIn('logs/on-demand.jsonl', archive.namelist())
                self.assertNotIn('PRIVATE_', archive.read('live-capture.json').decode())
            self.assertIn(b'live capture passed', stdout)


if __name__ == '__main__':
    unittest.main()
