"""User-requested snapshots over a local pipe; no idle polling or capture."""
import ctypes
from ctypes import wintypes
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtGui import QDrag
from PySide6.QtNetwork import QLocalServer
from PySide6.QtWidgets import QApplication

from .live_diagnostics import LiveDiagnostics, SPECIALTIES

WINDOW_DRAG_MODES = ('main-window-drag', 'main-window-drag-maximized')
TIMED_MODES = ('playback', 'sidebar-performance', 'danmaku-float', 'gift-panel',
               'main-window-observe', *WINDOW_DRAG_MODES, *SPECIALTIES)


def folder_snapshot(sidebar):
    from .sidebar_diagnostics import SidebarEvidence
    evidence = SidebarEvidence(sidebar, SimpleNamespace(stopped=threading.Event()))
    try:
        return evidence.inspect(detail=True)
    finally:
        evidence.stop()
        evidence.deleteLater()


def native_snapshot():
    if sys.platform != 'win32' or QApplication.platformName() != 'windows':
        return {'available': False}
    from .drag_diagnostics import ole32, user32, windows
    apartment, qualifier = wintypes.DWORD(), wintypes.DWORD()
    result = ole32.CoGetApartmentType(ctypes.byref(apartment), ctypes.byref(qualifier))
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    rows = windows()
    for row in rows[:256]:
        rect = wintypes.RECT()
        if user32.GetWindowRect(int(row['hwnd'], 16), ctypes.byref(rect)):
            row['rect'] = [rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top]
    return dict(available=True, apartment=[result, apartment.value, qualifier.value],
                cursor=[point.x, point.y], hit=hex(user32.WindowFromPoint(point) or 0),
                windows=rows[:256], truncated=len(rows) > 256)


class OneDrag(QObject):
    """Observe one native/internal drag, or stop after 60 seconds/cancel."""
    def __init__(self, window, emit, done):
        super().__init__(window)
        self.window, self.emit, self.done = window, emit, done
        self.originals, self.events = [], []
        self.closed = False
        self.started = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self.finish('timeout'))

    def start(self):
        self.emit('drag-armed', native=self.native())
        original = QDrag.exec
        def execute(drag, *args, **kwargs):
            if drag.source() is None or drag.source().window() is not self.window:
                return original(drag, *args, **kwargs)
            self.emit('drag-before', native=self.native(),
                      formats=list(drag.mimeData().formats()) if drag.mimeData() is not None else [])
            try:
                action = original(drag, *args, **kwargs)
                self.emit('drag-return', action=str(action), native=self.native())
                return action
            finally:
                self.finish('attempt-finished')
        self.wrap(QDrag, 'exec', execute)
        session = self.window.sidebar.drag_session
        cleanup = session._cleanup
        def end_internal(*args, **kwargs):
            try:
                return cleanup(*args, **kwargs)
            finally:
                self.emit('internal-drag-ended', native=self.native())
                self.finish('attempt-finished')
        self.wrap(session, '_cleanup', end_internal)
        interaction = getattr(getattr(self.window, 'wall', None), '_border_interaction', None)
        if interaction is not None:
            self.wrap(interaction, 'move_capture', self)
        QApplication.instance().installEventFilter(self)
        self.timer.start(60000)

    def free_move_started(self):
        self.frames = []
        self.emit('free-move-started')

    def free_move_frame(self, started, before_layout, input_at, changed):
        now = time.perf_counter()
        if len(self.frames) < 3600:
            self.frames.append((started, started - input_at, before_layout - started,
                                now - before_layout if changed else None))

    def free_move_ended(self, outcome, commit_started):
        def summarize(values):
            values = sorted(value * 1000 for value in values)
            if not values:
                return None
            return {name: round(value, 3) for name, value in
                    [('median', values[len(values) // 2]), ('p95', values[(len(values) - 1) * 95 // 100]),
                     ('max', values[-1])]}

        frames = self.frames
        self.emit('free-move-summary', outcome=outcome, frames=len(frames),
                  applied_frames=sum(row[3] is not None for row in frames),
                  input_wait_ms=summarize(row[1] for row in frames),
                  constraint_ms=summarize(row[2] for row in frames),
                  geometry_ms=summarize(row[3] for row in frames if row[3] is not None),
                  frame_gap_ms=summarize(b[0] - a[0] for a, b in zip(frames, frames[1:])),
                  release_ms=round((time.perf_counter() - commit_started) * 1000, 3))
        self.finish('attempt-finished')

    @staticmethod
    def native():
        try:
            return native_snapshot()
        except Exception as error:
            return dict(available=False, error_type=type(error).__name__)

    def wrap(self, owner, name, wrapped):
        self.originals.append((owner, name, getattr(owner, name), wrapped))
        setattr(owner, name, wrapped)

    def eventFilter(self, watched, event):
        kinds = (QEvent.DragEnter, QEvent.DragMove, QEvent.DragLeave, QEvent.Drop)
        if (not self.closed and event.type() in kinds and hasattr(watched, 'window')
                and watched.window() is self.window and len(self.events) < 96):
            entry = dict(event=event.type().name, receiver=type(watched).__name__,
                         at_ms=round((time.monotonic() - self.started) * 1000, 3))
            if hasattr(event, 'mimeData'):
                entry['formats'] = list(event.mimeData().formats())
                entry['proposed_action'] = str(event.proposedAction())
            if event.type() in (QEvent.DragEnter, QEvent.Drop):
                entry['native'] = self.native()
            self.events.append(entry)
            self.emit('drag-event', **entry)
        return False

    def stop(self):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        QApplication.instance().removeEventFilter(self)
        for owner, name, original, wrapped in reversed(self.originals):
            if getattr(owner, name) is wrapped:
                setattr(owner, name, original)
        self.originals.clear()
        self.deleteLater()

    def finish(self, reason):
        if self.closed:
            return
        self.stop()
        self.done(reason)


class DiagnosticEndpoint(QObject):
    """A per-process, current-user pipe accepting fixed diagnostic requests."""
    def __init__(self, window, directory, root, *, name=None):
        super().__init__(window)
        self.window, self.root = window, str(Path(root).resolve())
        self.directory = Path(directory)
        self.active = None
        self.host_request_active = False
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.setMaxPendingConnections(2)
        self.server.newConnection.connect(self.accept)
        self.listening = self.server.listen(name or f'DDMonitorCE-diagnostics-{os.getpid()}')
        QApplication.instance().aboutToQuit.connect(self.close)

    def accept(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            socket.setReadBufferSize(4097)
            timer = QTimer(socket)
            timer.setSingleShot(True)
            timer.timeout.connect(socket.abort)
            timer.start(3000)
            socket.readyRead.connect(lambda socket=socket, timer=timer: self.read(socket, timer))
            socket.disconnected.connect(lambda socket=socket: self.disconnected(socket))
            socket.disconnected.connect(socket.deleteLater)
            self.read(socket, timer)

    @staticmethod
    def send(socket, values):
        socket.write(json.dumps(values, ensure_ascii=False).encode('utf-8') + b'\n')
        socket.flush()

    def read(self, socket, timer):
        if socket.bytesAvailable() > 4096:
            socket.abort()
            return
        if not socket.canReadLine():
            return
        timer.stop()
        try:
            request = json.loads(bytes(socket.readLine()))
            if (isinstance(request, dict) and request.get('mode') == 'host-mcp'
                    and type(request.get('protocol')) is int and request['protocol'] == 1):
                self.read_host_request(socket, request)
                return
            keys = {'protocol', 'mode'}
            seconds = 60
            first_slot = None
            if isinstance(request, dict) and request.get('mode') == 'playback' and 'first_slot' in request:
                keys.add('first_slot')
                first_slot = request['first_slot']
                if type(first_slot) is not int or not 1 <= first_slot <= len(self.window.wall.tiles):
                    raise ValueError('invalid-request')
            if isinstance(request, dict) and request.get('mode') in TIMED_MODES and 'seconds' in request:
                keys.add('seconds')
                seconds = request['seconds']
            if (not isinstance(request, dict) or type(request.get('protocol')) is not int or request['protocol'] != 1
                    or request.get('mode') not in ('folders', 'drag', 'dock-hover', *TIMED_MODES)
                    or set(request) != keys or type(seconds) is not int or not 1 <= seconds <= 60
                    or request.get('mode') in WINDOW_DRAG_MODES and seconds not in (4, 8, 12, 16, 20)):
                raise ValueError('invalid-request')
        except (ValueError, TypeError):
            self.send(socket, dict(status='error', reason='invalid-request'))
            socket.disconnectFromServer()
            return
        if self.active is not None:
            self.send(socket, dict(status='error', reason='capture-busy'))
            socket.disconnectFromServer()
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(self.directory / 'on-demand.jsonl',
                                      maxBytes=512 * 1024, backupCount=1, encoding='utf-8')
        logger = logging.Logger('ddm.on-demand')
        logger.addHandler(handler)
        records = []
        identity = str(time.time_ns())
        self.active = dict(socket=socket, observer=None, handler=handler, records=records, identity=identity)
        def emit(stage, **values):
            if self.active is None or self.active['identity'] != identity:
                return
            if 'session' in values:
                values['probe_session'] = values.pop('session')
            record = dict(time=time.time(), session=identity, stage=stage, pid=os.getpid(), **values)
            if len(records) < 100 or (request['mode'] == 'dock-hover'
                                     and stage in ('dock-hover-mismatch', 'capture-ended')):
                records.append(record)
            logger.warning(json.dumps(record, ensure_ascii=False))
        def done(reason):
            if self.active is None or self.active['identity'] != identity:
                return
            emit('capture-ended', reason=reason)
            self.release()
            self.send(socket, dict(protocol=1, status='complete', mode=request['mode'],
                                  pid=os.getpid(), root=self.root, reason=reason, session=identity,
                                  history_available=False, records=records))
            socket.disconnectFromServer()
        try:
            emit('capture-request', mode=request['mode'], history_available=False)
            if request['mode'] == 'folders':
                emit('folder-snapshot', state=folder_snapshot(self.window.sidebar))
                done('snapshot-finished')
            else:
                if request['mode'] == 'playback':
                    from .playback_capture import PlaybackCapture
                    observer = PlaybackCapture(self.window, emit, done, seconds=seconds, first_slot=first_slot)
                elif request['mode'] == 'danmaku-float':
                    from .danmaku_float_diagnostics import DanmakuFloatTrace
                    observer = DanmakuFloatTrace(self.window, emit, done, seconds)
                elif request['mode'] == 'gift-panel':
                    from .gift_panel_diagnostics import GiftPanelProbe
                    observer = GiftPanelProbe(self.window, emit, done, seconds)
                elif request['mode'] == 'dock-hover':
                    from .dock_hover_diagnostics import DockHoverTrace
                    observer = DockHoverTrace(self.window, emit, done)
                elif request['mode'] in ('main-window-observe', *WINDOW_DRAG_MODES):
                    from .main_window_diagnostics import MainWindowTrace
                    observer = MainWindowTrace(self.window, emit, done, seconds,
                                               drive=request['mode'] in WINDOW_DRAG_MODES,
                                               from_maximized=request['mode'] == 'main-window-drag-maximized')
                elif request['mode'] == 'sidebar-performance':
                    from .sidebar_performance import SidebarPerformance
                    observer = SidebarPerformance(self.window, emit, done, seconds)
                elif request['mode'] in SPECIALTIES:
                    observer = LiveDiagnostics(self.window, self.directory, request['mode'], seconds, emit, done)
                else:
                    observer = OneDrag(self.window, emit, done)
                self.active['observer'] = observer
                observer.start()
                self.send(socket, dict(status='armed', protocol=1, pid=os.getpid(),
                                      root=self.root, timeout_seconds=seconds))
        except Exception as error:
            emit('capture-error', error_type=type(error).__name__)
            if request['mode'] in WINDOW_DRAG_MODES and str(error) in (
                    'normal-idle-window-required', 'maximized-idle-window-required', 'two-screens-required'):
                done(str(error))
            else:
                done('capture-error')

    def read_host_request(self, socket, request):
        from .host_mcp import dispatch
        if self.host_request_active:
            self.send(socket, dict(status='error', reason='host-busy'))
        else:
            self.host_request_active = True
            try:
                result = dispatch(self.window, request)
                self.send(socket, dict(status='complete', result=result))
            except ValueError as error:
                self.send(socket, dict(status='error', reason=str(error)))
            except Exception:
                logging.exception('Host MCP request failed')
                self.send(socket, dict(status='error', reason='host-operation-failed'))
            finally:
                self.host_request_active = False
        socket.disconnectFromServer()

    def release(self):
        active, self.active = self.active, None
        if active is not None:
            try:
                if active['observer'] is not None:
                    active['observer'].stop()
            except Exception:
                logging.exception('Diagnostic capture cleanup failed')
            finally:
                active['handler'].close()

    def disconnected(self, socket):
        if self.active is not None and self.active['socket'] is socket:
            self.release()

    def close(self):
        self.release()
        self.server.close()
