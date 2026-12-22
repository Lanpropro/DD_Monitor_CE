"""Bounded main-window movement diagnostics. Never send input or activate windows."""
import ctypes
from ctypes import wintypes
from time import perf_counter, thread_time

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtWidgets import QApplication

from .danmaku_diagnostics import _milliseconds


class NativeRoute:
    """Use the same HWND and native move loop as the display-transition check."""

    def __init__(self, window, *, from_maximized=False):
        if (QApplication.platformName() != 'windows' or not window.isVisible()
                or window.windowState() & (Qt.WindowMinimized | Qt.WindowFullScreen) or window._interactive_resize
                or window.isMaximized() != from_maximized
                or window._fullscreen_tile is not None or window._closing
                or QApplication.activeModalWidget() or QApplication.mouseButtons()):
            raise ValueError('maximized-idle-window-required' if from_maximized else 'normal-idle-window-required')
        screen = window.screen()
        others = [s for s in QApplication.screens() if s is not screen]
        if not others:
            raise ValueError('two-screens-required')
        other = min(others, key=lambda s: (s.geometry().center() - screen.geometry().center()).manhattanLength())
        self.window = window
        self.hwnd = int(window.winId())
        self.api = ctypes.windll.user32
        self.api.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
        self.api.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                         ctypes.c_int, ctypes.c_int, wintypes.UINT)
        self.api.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        self.original = self.rect()
        self.from_maximized = from_maximized
        self.normal = None
        self.start = self.original[:2]
        area = other.availableGeometry()
        self.end = (area.x() + round(32 * other.devicePixelRatio()),
                    area.y() + round(32 * other.devicePixelRatio()))
        self.entered = False

    def rect(self):
        rect = wintypes.RECT()
        if not self.api.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            raise OSError('window-unavailable')
        return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top

    def _change_state(self, show):
        # The Quick render thread can be inside a Python frameSwapped callback
        # when Qt synchronously resizes the owner. Fence it before entering Qt,
        # using the same surface reset as a native window-state change.
        layer = self.window.wall._quick_danmaku_layer
        if layer is not None and layer.window.isVisible():
            layer.reset_surface()
        show()

    def prepare(self):
        if self.from_maximized:
            self._change_state(self.window.showNormal)
            self.normal = self.rect()
            self.start = self.normal[:2]

    def move(self, seconds):
        if not self.entered:
            self.entered = True
            self.api.SendMessageW(self.hwnd, 0x0231, 0, 0)  # WM_ENTERSIZEMOVE
        fraction = 1 - abs(seconds % 4 - 2) / 2
        x, y = (round(a + (b - a) * fraction) for a, b in zip(self.start, self.end))
        # NOSIZE | NOZORDER | NOACTIVATE
        if not self.api.SetWindowPos(self.hwnd, None, x, y, 0, 0, 0x15):
            raise OSError('window-move-failed')

    def restore(self):
        if not self.entered and not self.from_maximized:
            return True
        window = self.window
        try:
            if (window._closing or not window.isVisible() or window.windowState() &
                    (Qt.WindowMinimized | Qt.WindowMaximized | Qt.WindowFullScreen)):
                return False
            target = self.normal or self.original
            if self.entered:
                self.api.SetWindowPos(self.hwnd, None, *target, 0x14)
                # A DPI transition can replace the first requested size.
                if self.rect() != target:
                    self.api.SetWindowPos(self.hwnd, None, *target, 0x14)
        finally:
            if self.entered:
                self.entered = False
                self.api.SendMessageW(self.hwnd, 0x0232, 0, 0)  # WM_EXITSIZEMOVE
        normal_ok = self.rect() == target
        if self.from_maximized:
            self._change_state(window.showMaximized)
        return normal_ok and window.isMaximized() == self.from_maximized and self.rect() == self.original


class MainWindowTrace(QObject):
    def __init__(self, window, emit, done, seconds, *, drive, from_maximized=False):
        super().__init__(window)
        self.window, self.emit, self.done = window, emit, done
        self.seconds, self.drive = seconds, drive
        self.route = None
        self.from_maximized = from_maximized
        self.geometry = []
        self.geometry_truncated = False
        self.resize_count = 0
        self.prepare_ms = self.restore_ms = None
        self.crossing_gaps = []
        self.timer = QTimer(self, timerType=Qt.PreciseTimer, interval=16)
        self.timer.timeout.connect(self.tick)
        self.beats, self.moves, self.calls = [], [], []
        self.crossings = self.move_count = self.overlay_samples = self.reset_samples = 0
        self.last_move = None
        self.scales = set()
        self.stopped = False
        self.phases = []
        self.phases_truncated = False
        self.last_moving = None
        self.pending_dpi = False

    def start(self):
        if self.drive:
            self.route = NativeRoute(self.window, from_maximized=self.from_maximized)
        self._monitor_from_window = None
        if QApplication.platformName() == 'windows':
            self._monitor_from_window = ctypes.WinDLL('user32').MonitorFromWindow
            self._monitor_from_window.restype = wintypes.HANDLE
        self.screen = self._monitor()
        self.scales.add(self.window.devicePixelRatioF())
        self.players = [(i, p, p.play_session, p._prop('time-pos'))
                        for i, tile in enumerate(self.window.wall.tiles, 1)
                        if (p := self.window.players.get(tile)) is not None]
        self.window.installEventFilter(self)
        self.started = self.last = perf_counter()
        self.cpu_started = thread_time()
        self.window.dpi_control.move_trace = self
        self._geometry('start')
        if self.from_maximized:
            self.route.prepare()
            self.prepare_ms = round((perf_counter() - self.started) * 1000, 3)
        self.motion_start = None if self.from_maximized else self.started
        self.timer.start()

    def _monitor(self):
        # The Qt screen intentionally stays at the starting scale during a move.
        if self._monitor_from_window is not None:
            return self._monitor_from_window(wintypes.HWND(int(self.window.winId())), 2)
        return self.window.screen()

    def mark(self, phase, **details):
        if len(self.phases) >= 160:
            self.phases_truncated = True
            return
        self.phases.append(dict(phase=phase, at_ms=round((perf_counter()-self.started)*1000, 2),
                                cpu_ms=round((thread_time()-self.cpu_started)*1000, 2), **details))

    def native(self, msg):
        code = msg.message
        if code == 0x0231:  # WM_ENTERSIZEMOVE
            self.last_moving = None
            self.mark('enter')
        elif code == 0x0216 and msg.lParam:  # WM_MOVING, not emitted by SetWindowPos
            now = perf_counter()
            gap = (now-self.last_moving)*1000 if self.last_moving is not None else 0
            self.last_moving = now
            if not gap or gap >= 32 or self.pending_dpi:
                rect = wintypes.RECT()
                if ctypes.windll.user32.GetWindowRect(wintypes.HWND(msg.hWnd), ctypes.byref(rect)):
                    target = wintypes.RECT.from_address(msg.lParam)
                    self.mark('moving', gap_ms=round(gap, 2),
                              step_px=max(abs(target.left-rect.left), abs(target.top-rect.top)))
        elif code == 0x02e4:
            dpi = msg.wParam & 0xffff
            last = self.phases[-1] if self.phases else {}
            if last.get('phase') == 'dpi-request' and last['dpi'] == dpi:
                last['count'] = last.get('count', 1) + 1
            else:
                self.mark('dpi-request', dpi=dpi)
        elif code == 0x02e0:
            self.pending_dpi = True
            self.mark('dpi-change', dpi=msg.wParam & 0xffff)
        elif code == 0x47 and self.pending_dpi:  # WM_WINDOWPOSCHANGED
            self.mark('native-position')
        elif code == 0x85 and self.pending_dpi:  # WM_NCPAINT
            self.mark('nonclient-paint')
        elif code == 5:
            self.mark('native-size')
        elif code == 3 and self.pending_dpi:
            self.pending_dpi = False
            self.mark('native-move')
        elif code == 0x0232:
            self.pending_dpi = False
            self.mark('exit')

    def _geometry(self, phase):
        # Cap high-frequency resize streams and always reserve the final sample.
        if len(self.geometry) >= 63 and phase != 'end':
            self.geometry_truncated = True
            return
        w = self.window
        row = dict(at_ms=round((perf_counter() - self.started) * 1000, 2), phase=phase,
                   client_dip=[w.width(), w.height()], scale=w.devicePixelRatioF(),
                   maximized=w.isMaximized())
        if QApplication.platformName() == 'windows' and w.isVisible():
            rect = wintypes.RECT()
            row['native_dpi'] = ctypes.windll.user32.GetDpiForWindow(wintypes.HWND(int(w.winId())))
            if ctypes.windll.user32.GetWindowRect(wintypes.HWND(int(w.winId())), ctypes.byref(rect)):
                row['frame_px'] = [rect.right - rect.left, rect.bottom - rect.top]
        layer = w.wall._quick_danmaku_layer
        row['comments_visible'] = bool(layer and layer.items and layer.window.isVisible())
        self.geometry.append(row)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Move:
            now = perf_counter()
            if self.last_move is not None:
                self.moves.append(now - self.last_move)
                if now - self.last_move >= .05 and self.window._interactive_resize:
                    self.mark('qt-move', gap_ms=round(self.moves[-1]*1000, 2))
            self.last_move = now
            self.move_count += 1
        elif event.type() == QEvent.Resize:
            self.mark('qt-size')
            self.resize_count += 1
            self._geometry('resize')
        elif event.type() == QEvent.DevicePixelRatioChange:
            self._geometry('scale')
        elif event.type() == QEvent.WindowStateChange:
            self._geometry('state')
        return False

    def tick(self):
        now = perf_counter()
        self.beats.append(now - self.last)
        if self.beats[-1] >= .05:
            self.mark('heartbeat', gap_ms=round(self.beats[-1]*1000, 2))
        self.last = now
        if self.motion_start is None:
            # Win32 changes the frame synchronously. Qt dispatches the client resize later.
            self._geometry('normal')
            self.motion_start = now
        elapsed = now - self.motion_start
        screen = self._monitor()
        if screen != self.screen:
            self.screen = screen
            self.crossings += 1
            self.crossing_gaps.append(self.beats[-1])
            self._geometry('crossing')
        self.scales.add(self.window.devicePixelRatioF())
        layer = self.window.wall._quick_danmaku_layer
        if layer is not None and layer.items and layer.window.isVisible():
            self.overlay_samples += 1
        elif layer is not None and layer.items and layer._surface_dirty:
            self.reset_samples += 1
        if elapsed >= self.seconds:
            self.finish('complete')
        elif self.route is not None:
            if (self.window._closing or not self.window.isVisible() or QApplication.activeModalWidget()
                    or self.window.windowState() & (Qt.WindowMinimized | Qt.WindowMaximized | Qt.WindowFullScreen) or QApplication.mouseButtons()):
                self.finish('interrupted')
                return
            try:
                self.route.move(elapsed)
            except OSError:
                self.finish('move-failed')
                return
            self.calls.append(perf_counter() - now)

    def stop(self):
        self._stop_motion()
        self.deleteLater()

    def _stop_motion(self):
        if self.stopped:
            return
        self.stopped = True
        self.timer.stop()
        self.window.removeEventFilter(self)
        before = perf_counter()
        try:
            self.restored = self.route.restore() if self.route else None
        except OSError:
            self.restored = False
        finally:
            # The automatic route sends WM_EXITSIZEMOVE inside restore().
            if self.window.dpi_control.move_trace is self:
                self.window.dpi_control.move_trace = None
        if self.route:
            self.restore_ms = round((perf_counter() - before) * 1000, 3)

    def finish(self, reason):
        elapsed = perf_counter() - self.started
        self._geometry('before-restore')
        self._stop_motion()
        if self.route:
            # Let the Quick layer's 100 ms surface reset and the Qt client resize settle.
            deadline = perf_counter() + 1

            def settled():
                layer = self.window.wall._quick_danmaku_layer
                if layer and layer._surface_dirty and perf_counter() < deadline:
                    QTimer.singleShot(25, self, settled)
                    return
                self._report(reason, elapsed)

            QTimer.singleShot(250, self, settled)
        else:
            self._report(reason, elapsed)

    def _report(self, reason, elapsed):
        self._geometry('end')
        if self.restored:
            try:
                self.restored = (self.window.isMaximized() == self.from_maximized
                                 and self.route.rect() == self.route.original)
            except OSError:
                self.restored = False
        players = []
        for slot, player, session, start in self.players:
            current = self.window.players.get(self.window.wall.tiles[slot-1]) if slot <= len(self.window.wall.tiles) else None
            same = current is player and session == player.play_session
            end = player._prop('time-pos') if same else None
            players.append(dict(slot=slot, same_session=same, state=current.state if current else 'absent',
                                advanced_s=round(end - start, 3) if start is not None and end is not None else None))
        self.emit('main-window-summary', driven=self.drive, restored=self.restored, reason=reason,
                  elapsed_ms=round(elapsed * 1000), crossings=self.crossings, scales=sorted(self.scales),
                  moves=self.move_count, move_gap_ms=_milliseconds(self.moves),
                  heartbeat_ms=_milliseconds(self.beats), heartbeat_count=len(self.beats),
                  over_50_ms=sum(g > .05 for g in self.beats), native_move_ms=_milliseconds(self.calls),
                  geometry=self.geometry, geometry_truncated=self.geometry_truncated, resize_count=self.resize_count,
                  prepare_ms=self.prepare_ms, restore_ms=self.restore_ms,
                  phases=self.phases, phases_truncated=self.phases_truncated,
                  crossing_heartbeat_ms=_milliseconds(self.crossing_gaps),
                  visible_comment_samples=self.overlay_samples, surface_reset_samples=self.reset_samples,
                  players=players)
        self.done(reason)
