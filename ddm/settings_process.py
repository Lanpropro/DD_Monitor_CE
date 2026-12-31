"""Isolated settings shell with embedded host-owned pages and JSON commands."""
import json
from copy import deepcopy
import os
from pathlib import Path
import sys
import time

from PySide6.QtCore import QEvent, QObject, QProcess, QProcessEnvironment, QRect, Qt, QTimer, Signal

PREFIX = 'DDM_SETTINGS:'
from .settings_pages import PAGE_INDEX


HOST_PAGES = {PAGE_INDEX[key]: key for key in ('appearance', 'recording', 'plugins', 'updates', 'storage')}


def _save_trace(stage, started=None):
    now = time.perf_counter_ns()
    elapsed = '' if started is None else f' elapsed_ms={(now - started) / 1_000_000:.3f}'
    print(f'[设置保存] stage={stage} pid={os.getpid()} at_ns={now}{elapsed}',
          file=sys.stderr, flush=True)
    return now


def _allow_foreground(pid):
    if sys.platform == 'win32' and pid:
        import ctypes
        # A prewarmed process did not receive the user's click. The foreground
        # host must grant permission to the real worker, not the venv launcher.
        return ctypes.windll.user32.AllowSetForegroundWindow(ctypes.c_ulong(pid))


def host_layout_context(window):
    """Send the host screen work area in Qt logical coordinates."""
    from PySide6.QtWidgets import QWidget
    context = {'portrait': getattr(window, 'orientation', '') == 'portrait'}
    if isinstance(window, QWidget):
        context['work_area'] = window.screen().availableGeometry().getRect()
    return context


def _needs_activation(dialog, page):
    from PySide6.QtWidgets import QApplication
    # Raising an already active window can wait on its cross-process native
    # child. Explicit gear clicks and modal prompts still need activation.
    return (not page or not dialog.isVisible() or dialog.isMinimized()
            or not dialog.isActiveWindow() or QApplication.activeModalWidget() is not None)


def _activate_dialog(dialog):
    from PySide6.QtWidgets import QApplication
    from .settings_performance import measure
    if dialog.isMinimized():
        measure('window.show', dialog.showNormal)
    else:
        measure('window.show', dialog.show)
    target = QApplication.activeModalWidget() or dialog
    measure('window.raise', target.raise_)
    measure('window.activate', target.activateWindow)
    if sys.platform == 'win32':
        import ctypes
        measure('window.foreground', ctypes.windll.user32.SetForegroundWindow,
                ctypes.c_void_p(int(target.winId())))


def worker_command():
    args = ['--settings-worker']
    if not getattr(sys, 'frozen', False):
        args.insert(0, str(Path(__file__).resolve().parents[1] / 'main.py'))
    return sys.executable, args


def guide_progress(host):
    state = getattr(host, 'state', {})
    return {'step': state.get('guide_step', ''), 'completed': bool(state.get('guide_completed'))}


class SettingsProcess(QObject):
    saved = Signal(dict)
    autoSaveRequested = Signal(dict)
    hostRequest = Signal(dict)
    reopenRequested = Signal(object)
    guideRequested = Signal(str)
    closed = Signal()
    failed = Signal(str)
    received = Signal(dict)
    occlusionChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        from .settings_performance import install
        install('host')
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.readyReadStandardError.connect(self._stderr)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.buffer = b''
        self.ready = self.visible = self.closing = False
        self.pending = None
        self._focus_serial = 0
        self._opening = False
        self.opening_metrics = {}
        self.current_page = None
        self.worker_pid = None
        self.window_hwnd = 0
        self._awaiting_bounds = False
        self.occlusion = QRect()
        self.start_timer = QTimer(self)
        self.start_timer.setSingleShot(True)
        self.start_timer.timeout.connect(self.process.kill)
        self.kill_timer = QTimer(self)
        self.kill_timer.setSingleShot(True)
        self.kill_timer.timeout.connect(self.process.kill)
        from . import theme
        theme.signals().changed.connect(self._theme_changed)

    def _theme_changed(self, mode):
        if self.closing:
            return
        if self.pending is not None:
            self.pending['settings']['appearance_mode'] = mode
        if self.ready and self.visible:
            self._send({'kind': 'host-theme', 'mode': mode})

    def warm(self):
        if self.closing or self.process.state() != QProcess.NotRunning:
            return
        program, args = worker_command()
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert('DDM_NO_SAVE', '1')
        environment.insert('PYTHONUTF8', '1')
        from . import config, diagnostics
        environment.insert('DDM_DIAGNOSTIC_APP_ROOT', str(config.REPO))
        environment.insert('DDM_DIAGNOSTIC_HOST_PID', str(os.getpid()))
        session = diagnostics.get_session()
        if session is not None:
            environment.insert('DDM_DIAGNOSTIC_LOG_DIR', str(session.directory))
        self.process.setProcessEnvironment(environment)
        self.process.setProgram(program)
        self.process.setArguments(args)
        self.process.start()
        self.start_timer.start(10000)

    def focus(self, page=None):
        if self.closing:
            return False
        if self.pending is not None:
            if page is not None:
                self.pending['page'] = page
                self._end_opening()
            return True
        # A newer request wins even when the controller opens it locally.
        self._focus_serial += 1
        if not self.visible:
            return False
        _allow_foreground(self.worker_pid)
        self._send({'kind': 'focus', 'page': page, 'serial': self._focus_serial,
                    **host_layout_context(self.parent())})
        return True

    @staticmethod
    def _snapshot(settings, shortcuts, streamer_rooms):
        from .config import DEFAULT_SETTINGS
        return {'settings': {key: settings.get(key, value) for key, value in DEFAULT_SETTINGS.items()},
                'shortcuts': dict(shortcuts), 'streamer_rooms': streamer_rooms or {}}

    def _prepare(self):
        host = self.parent()
        if (self.ready and not self.closing and not self.visible and self.pending is None
                and getattr(host, 'settings_control', None) is not None and not host._closing):
            snapshot = self._snapshot(host.settings, host.shortcuts, host.settings_control.streamer_rooms())
            self._send(dict(snapshot, kind='prepare'))

    def open(self, settings, shortcuts, sc_preview_context=None, *, streamer_rooms=None, page=None, requested_at=None):
        if self.closing or self.focus(page):
            return
        started = time.perf_counter()
        self.opening_metrics = {}
        self.pending = dict(self._snapshot(settings, shortcuts, streamer_rooms), kind='open', page=page)
        if requested_at is not None:
            self.pending['requested_at'] = requested_at
            self.opening_metrics['context_ms'] = round((started - requested_at) * 1000, 2)
        from .tile_menu_sources import menu_plugins
        self.pending['tile_menu_plugins'] = menu_plugins(getattr(self.parent(), 'plugins', None))
        self.pending['guide_progress'] = guide_progress(self.parent())
        self.pending['sc_preview_context'] = sc_preview_context or {}
        self.pending.update(host_layout_context(self.parent()))
        from PySide6.QtWidgets import QWidget
        if isinstance(self.parent(), QWidget):
            self.pending['owner_hwnd'] = int(self.parent().window().winId())
        if page is None and settings.get('settings_panel_motion') is not False:
            from . import motion
            from .settings_genie import button_center
            center = button_center(self.parent())
            if center and motion.enabled():
                from .dock_feedback import attach
                attach(self.parent().sidebar.settings_button).pulse()
                self.pending['settings_origin'] = center
                self.pending['settings_started'] = started
                self._opening = True
                self.parent().installEventFilter(self)
        if self.ready:
            self._open_pending()
        else:
            self.warm()

    def _send(self, message):
        self.process.write((json.dumps(message) + '\n').encode('utf-8'))

    def eventFilter(self, watched, event):
        if (self._opening and event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress)
                and event.key() == Qt.Key_Escape):
            if event.type() == QEvent.ShortcutOverride:
                event.accept()  # The host also binds Esc to exit fullscreen.
            else:
                self.dismiss()
            return True
        return False

    def _end_opening(self):
        if self._opening:
            self.parent().removeEventFilter(self)
            self._opening = False

    def dismiss(self):
        self._end_opening()
        self.pending = None
        if self.visible and not self.closing:
            self._send({'kind': 'host-cancel'})

    def push_settings(self, values):
        """Push host-owned values into an already open isolated settings window."""
        if not values:
            return
        if self.pending is not None:
            self.pending['settings'].update(values)
        if self.ready and self.visible and not self.closing:
            self._send({'kind': 'host-settings', 'values': values})

    def _set_occlusion(self, rect, *, force=False):
        if force or rect != self.occlusion:
            self.occlusion = rect
            self.occlusionChanged.emit()

    def _open_pending(self):
        if self.pending is not None:
            _allow_foreground(self.worker_pid)
            self._send(self.pending)
            if 'requested_at' in self.pending:
                self.opening_metrics['sent_ms'] = round((time.perf_counter() - self.pending['requested_at']) * 1000, 2)
            self.pending = None
            self.visible = True
            self.window_hwnd = 0
            self._set_occlusion(QRect(), force=True)

    def stack_overlay_below(self, window):
        """Keep an owned Quick window behind the visible cross-process dialog."""
        from PySide6.QtWidgets import QApplication
        if (not self.visible or self.closing or not self.window_hwnd
                or sys.platform != 'win32' or QApplication.platformName() != 'windows'):
            return False
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.IsWindowVisible.argtypes = (wintypes.HWND,)
        user32.IsIconic.argtypes = (wintypes.HWND,)
        if not user32.IsWindowVisible(self.window_hwnd) or user32.IsIconic(self.window_hwnd):
            return False
        user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT)
        # hWndInsertAfter places Quick behind settings without activation,
        # movement, resizing, or changing either window's owner.
        return bool(user32.SetWindowPos(int(window.winId()), self.window_hwnd,
                                       0, 0, 0, 0, 0x13))

    def _read(self):
        self.buffer += bytes(self.process.readAllStandardOutput())
        while b'\n' in self.buffer:
            line, self.buffer = self.buffer.split(b'\n', 1)
            if not line.startswith(PREFIX.encode()):
                continue
            message = json.loads(line[len(PREFIX):])
            self.received.emit(message)
            kind = message.get('kind')
            if kind == 'ready':
                self.start_timer.stop()
                self.worker_pid = message['pid']
                self.ready = True
                if not self.closing:
                    if self.pending is None:
                        self._prepare()
                    else:
                        self._open_pending()
            elif kind == 'window' and self.visible and not self.closing:
                # The HWND is still hidden. Wait for the first bounds before
                # remapping overlays, otherwise every bar is shown then clipped.
                self.window_hwnd = int(message['hwnd'])
                self._awaiting_bounds = True
            elif kind == 'selected-page' and self.visible and not self.closing:
                self.current_page = message['page']
            elif kind == 'occlusion' and self.visible and not self.closing:
                # Even the first empty report (minimized on Show) releases the pending suppression.
                first, self._awaiting_bounds = self._awaiting_bounds, False
                self._set_occlusion(QRect(*message['rect']) if message['rect'] else QRect(), force=first)
            elif kind == 'auto-save' and not self.closing:
                self.autoSaveRequested.emit(message)
            elif kind in ('streamer-quality', 'viewing-medals') and not self.closing:
                self.hostRequest.emit(message)
            elif kind == 'focus-missed' and not self.closing and message['serial'] == self._focus_serial:
                self.reopenRequested.emit(message['page'])
            elif kind == 'painted':
                self._end_opening()
            elif kind == 'interactive' and self.visible and not self.closing:
                self.opening_metrics.update(message['timings'])
            elif kind == 'result':
                self._end_opening()
                started = _save_trace('host.result.received')
                self.visible = False
                self.current_page = None
                self.window_hwnd = 0
                self._set_occlusion(QRect(), force=not self.closing)
                if not self.closing:
                    if message.get('host_saved'):
                        self.hostRequest.emit(message)
                    elif message.get('accepted'):
                        self.saved.emit(message['changes'])
                    else:
                        self.hostRequest.emit(message)
                self.closed.emit()
                if not self.closing and message.get('guide_requested'):
                    self.guideRequested.emit(message['guide_requested'])
                _save_trace('host.result.applied', started)
                # The worker knows whether a closing animation is still running.
                QTimer.singleShot(0, self, self._prepare)
            elif kind in ('host-general', 'host-page', 'host-screen', 'host-save', 'host-reset', 'host-attached',
                          'host-hidden', 'host-retry', 'host-flush', 'host-wheel', 'host-plugin-store',
                          'host-find-setting', 'host-detached') and not self.closing:
                started = _save_trace('host.save.received') if kind == 'host-save' else None
                self.hostRequest.emit(message)
                if started is not None:
                    _save_trace('host.save.dispatched', started)

    def _stderr(self):
        text = bytes(self.process.readAllStandardError()).decode('utf-8', errors='replace')
        if text:
            print('[独立设置] ' + text.rstrip(), file=sys.stderr, flush=True)

    def _error(self, error):
        if error == QProcess.FailedToStart:
            self._finished()

    def _finished(self, *_args):
        self._end_opening()
        self.start_timer.stop()
        self.kill_timer.stop()
        was_visible = self.visible
        was_open = self.visible or self.pending is not None
        self.ready = self.visible = False
        self.current_page = None
        self.pending = None
        self.buffer = b''
        self.worker_pid = None
        self.window_hwnd = 0
        self._set_occlusion(QRect(), force=was_visible and not self.closing)
        self.closed.emit()
        if was_open and not self.closing:
            self.failed.emit(self.process.errorString())

    def stop(self):
        self._end_opening()
        self.closing = True
        if sys.platform == 'win32' and self.window_hwnd and self.worker_pid:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(self.window_hwnd, ctypes.byref(pid))
            if pid.value == self.worker_pid:
                # Hide independently of the JSON pipe while the host is busy
                # releasing players; never wait for the worker's GUI thread.
                user32.ShowWindowAsync.argtypes = (wintypes.HWND, ctypes.c_int)
                user32.ShowWindowAsync(self.window_hwnd, 0)
        self.window_hwnd = 0
        self._set_occlusion(QRect(), force=self.visible)
        self.start_timer.stop()
        self.pending = None
        if self.process.state() != QProcess.NotRunning:
            self._send({'kind': 'quit'})
            self.process.closeWriteChannel()
            self.kill_timer.start(1000)

    def finish(self, timeout=1000):
        """Final shutdown also works after the host event loop has stopped."""
        self.stop()
        self.kill_timer.stop()
        if self.process.state() == QProcess.NotRunning or self.process.waitForFinished(timeout):
            return True
        self.process.kill()
        return self.process.state() == QProcess.NotRunning or self.process.waitForFinished(timeout)


from .settings_worker import run_worker
