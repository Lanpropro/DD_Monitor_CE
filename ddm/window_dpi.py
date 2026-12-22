"""Defer repeated QWidget DPI notifications until native geometry has caught up."""
from collections import OrderedDict
import ctypes
from ctypes import wintypes
import sys
import time

from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QWindow
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import isValid


_SCREEN_CHANGE = QEvent.Type.ScreenChangeInternal
_SCALE_CHANGE = QEvent.Type.DevicePixelRatioChange


def display_change_pending(widget):
    control = getattr(widget.window(), 'dpi_control', None)
    return control is not None and control.display_pending


class _ChildDpiHold(QAbstractNativeEventFilter):
    """Keep Qt video children at their current pixel size during a native move."""

    def __init__(self, hwnd, dpi, client):
        super().__init__()
        self.hwnd = wintypes.HWND(hwnd)
        self.dpi = dpi
        self.client = client
        self.children = {}

    def nativeEventFilter(self, event_type, message):
        msg = wintypes.MSG.from_address(int(message))
        if (msg.message == 0x02e3  # WM_DPICHANGED_AFTERPARENT
                and ctypes.windll.user32.IsChild(self.hwnd, wintypes.HWND(msg.hWnd))):
            widget = QWidget.find(msg.hWnd)
            if widget is not None:
                self.children[msg.hWnd] = widget
                return True, 0
        return False, 0

    def _landing_size(self, rect):
        # Windows has already adjusted the non-client margins. Scaling the old
        # frame would round them again and force a second resize on release.
        api = ctypes.WinDLL('user32')
        api.MonitorFromWindow.restype = api.MonitorFromPoint.restype = wintypes.HMONITOR
        target = api.MonitorFromWindow(self.hwnd, 2)
        bounds = wintypes.RECT()
        if target and api.GetClientRect(self.hwnd, ctypes.byref(bounds)):
            for screen in QApplication.screens():
                # On Windows Qt leaves screen origins in native coordinates.
                origin = screen.geometry().topLeft()
                if api.MonitorFromPoint(wintypes.POINT(origin.x(), origin.y()), 0) == target:
                    pixels = self.client * screen.devicePixelRatio()
                    return (rect.right - rect.left - bounds.right + pixels.width(),
                            rect.bottom - rect.top - bounds.bottom + pixels.height())
        return None

    def apply(self):
        api = ctypes.windll.user32
        dpi = api.GetDpiForWindow(self.hwnd)
        rect = wintypes.RECT()
        if not dpi or dpi == self.dpi or not api.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            return
        # Build a fresh suggested rectangle at the landing position. The
        # WM_DPICHANGED pointer was only valid during the original call.
        size = self._landing_size(rect)
        if size is None:
            scale = dpi / self.dpi
            size = round((rect.right - rect.left) * scale), round((rect.bottom - rect.top) * scale)
        rect.right, rect.bottom = rect.left + size[0], rect.top + size[1]
        api.SendMessageW(self.hwnd, 0x02e0, wintypes.WPARAM(dpi | (dpi << 16)),
                         wintypes.LPARAM(ctypes.addressof(rect)))
        for hwnd, widget in self.children.items():
            if (isValid(widget) and widget.internalWinId() == hwnd
                    and api.IsChild(self.hwnd, wintypes.HWND(hwnd))):
                api.SendMessageW(wintypes.HWND(hwnd), 0x02e3, 0, 0)


class DpiEventBatch(QObject):
    SLICE_SECONDS = 0.004

    def __init__(self, parent):
        super().__init__(parent)
        self.move_trace = None
        self._hold = None
        self._held_layout = None
        self._added_static_contents = False
        self._unhook = QTimer(self, singleShot=True)
        self._unhook.timeout.connect(self._stop_filter)
        self._display_events = 0
        self._landing_windows = {}
        self._widgets = set()
        self._events = OrderedDict()
        self._replaying = False
        self._delivered = self._slices = 0
        self._longest = 0.0
        self._screen = parent.screen()
        self._screen_dpr = parent.devicePixelRatioF()
        self.reset_move()
        parent.installEventFilter(self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.flush)

    @property
    def display_pending(self):
        return self._display_events > 0

    def display_changed(self, *, mode_change):
        host = self.parent()
        if (not hasattr(host, 'wall') or host._closing or (host._startup_layout_pending and not mode_change)
                or host._interactive_resize or host._settling_resize or host._fullscreen_tile is not None
                or not host.isVisible() or host.isMinimized()):
            return
        # A visible window covered by native children may never receive its first paint.
        host._startup_layout_pending = False
        if not self.display_pending:
            self._display_started = time.perf_counter()
            self._display_events = 1
            host.wall.set_interactive_resize(True)
        else:
            self._display_events += 1
        host._resize_dirty = True
        host._resize_idle_timer.start()

    def end_display_change(self, *, settled=False):
        if not self.display_pending:
            return
        count, self._display_events = self._display_events, 0
        if settled:
            elapsed = (time.perf_counter() - self._display_started) * 1000
            print(f'[显示切换] 通知 {count} 次，至布局稳定 {elapsed:.1f} ms（含等待）',
                  file=sys.stderr, flush=True)

    @property
    def dpi_held(self):
        return self._hold is not None

    def _stop_filter(self):
        if self._hold is not None:
            QApplication.instance().removeNativeEventFilter(self._hold)
        self._unhook.stop()

    def moving(self):
        # A drag from maximized can begin with a sizing notification.
        self._sizing = False

    def hold_dpi(self, message):
        if (not self.moving_across_screens or not self._start_dpi
                or not message.lParam or self.parent()._closing):
            return False
        if self._hold is None:
            self._hold = _ChildDpiHold(message.hWnd, self._start_dpi, self._move_client)
            # Windows changes the non-client margins even with a fixed frame.
            # Keep that small resize from propagating to all native children.
            layout = self.parent().layout()
            if layout.isEnabled():
                self._held_layout = layout
                layout.setEnabled(False)
                if not self.parent().testAttribute(Qt.WA_StaticContents):
                    self.parent().setAttribute(Qt.WA_StaticContents)
                    self._added_static_contents = True
        # Windows sends AFTERPARENT synchronously. Avoid intercepting unrelated
        # native events for the rest of a long drag.
        if not self._unhook.isActive():
            QApplication.instance().installNativeEventFilter(self._hold)
            self._unhook.start(0)
        if self.move_trace is not None:
            self.move_trace.mark('dpi-held')
        return True

    def reset_move(self, *, sizing=False):
        self._stop_filter()
        hold, self._hold = self._hold, None
        self._sizing = sizing
        self._move_frame = self._move_client = None
        if self._held_layout is not None:
            layout, self._held_layout = self._held_layout, None
            if self._added_static_contents:
                self.parent().setAttribute(Qt.WA_StaticContents, False)
                self._added_static_contents = False
            layout.setEnabled(True)
            layout.invalidate()
        if hold is not None and not self.parent()._closing:
            # Detach before SendMessage re-enters the main window.
            if self.move_trace is not None:
                self.move_trace.mark('dpi-release')
            self._landing_windows = {
                widget.windowHandle(): widget for hwnd, widget in hold.children.items()
                if isValid(widget) and widget.internalWinId() == hwnd and not widget.isWindow()
            }
            children = len(self._landing_windows)
            try:
                hold.apply()
                if self.move_trace is not None:
                    self.move_trace.mark('dpi-children', windows=children,
                                         merged=children - len(self._landing_windows))
            finally:
                self._landing_windows.clear()
        if self._events:
            self._timer.start(0)

    @property
    def moving_across_screens(self):
        return self._move_frame is not None and self.parent()._interactive_resize

    def negotiate_move(self, message):
        """Keep the frame under the cursor until the native move loop exits."""
        root = self.parent()
        if (self._sizing or not root._interactive_resize or root._closing
                or root._fullscreen_tile is not None or root.isMaximized()
                or root.isFullScreen() or root.isMinimized() or not message.lParam):
            return False
        if self._move_frame is None:
            rect = wintypes.RECT()
            if not ctypes.windll.user32.GetWindowRect(wintypes.HWND(message.hWnd), ctypes.byref(rect)):
                return False
            self._move_frame = rect.right - rect.left, rect.bottom - rect.top
            self._start_dpi = ctypes.windll.user32.GetDpiForWindow(wintypes.HWND(message.hWnd))
            self._move_client = root.size()
        size = wintypes.SIZE.from_address(message.lParam)
        size.cx, size.cy = self._move_frame
        return True

    def finish_move(self):
        root = self.parent()
        client = self._move_client
        self.reset_move()
        if (client is not None and root._interactive_resize and not root._closing
                and root.isVisible() and root._fullscreen_tile is None
                and not (root.isMaximized() or root.isFullScreen() or root.isMinimized())
                and root.size() != client):
            root.resize(client)

    def begin(self):
        if self._widgets:
            return
        root = self.parent()
        # WM_DPICHANGED arrives before Qt updates the screen and widget ratios.
        # Only Qt can tell whether the window has actually switched screens.
        self._widgets = {root, *root.findChildren(QWidget)}
        # The last installed application filter runs first, ahead of plugin filters.
        QApplication.instance().installEventFilter(self)
        self._timer.start(0)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == _SCALE_CHANGE:
            # Qt updates QWindow's ratio before notifying its QWidget tree.
            # The root already queued these widgets and scheduled the repaint.
            if self._landing_windows and isinstance(watched, QWindow):
                child = self._landing_windows.get(watched)
                root = self.parent()
                if (child is not None and isValid(child) and child.window() is root
                        and child.windowHandle() is watched
                        and (root, kind) in self._events and (child, kind) in self._events
                        and watched.devicePixelRatio() == root.devicePixelRatioF()):
                    del self._landing_windows[watched]
                    return True
                return False
        elif kind != _SCREEN_CHANGE:
            return False
        # Same-scale crossings can start at the root QWidget without WM_DPICHANGED.
        if not self._replaying and kind == _SCREEN_CHANGE and watched is self.parent():
            screen = watched.screen()
            changed = screen is not self._screen
            self._screen = screen
            if not getattr(watched, '_interactive_resize', False):
                self._screen_dpr = watched.devicePixelRatioF()
                return False
            # Even at equal scale, changing monitors propagates repeated notifications
            # through native video children. Only skip redundant same-screen events.
            if not changed and watched.devicePixelRatioF() == self._screen_dpr and not self._events:
                if self._widgets:
                    self._cancel_events()
                return False
            self.begin()
        if watched in self._widgets:
            self._events[watched, kind] = None
            return True
        return False

    def cancel(self):
        self.reset_move()
        self._cancel_events()

    def _cancel_events(self):
        self._timer.stop()
        QApplication.instance().removeEventFilter(self)
        self._events.clear()
        self._widgets.clear()
        self._delivered = self._slices = 0
        self._longest = 0.0

    def flush(self):
        self._timer.stop()
        if self._widgets:
            QApplication.instance().removeEventFilter(self)
            self._widgets.clear()
        if self._events and self.moving_across_screens:
            # Geometry follows the native move immediately. Merge repeated
            # widget notifications until release instead of rebuilding masks
            # while the user is still dragging. Poll only for a cancelled move.
            self._timer.start(100)
            return
        # Leave native input and playback a turn between slices. A new crossing
        # merges into the undelivered tail without reordering widget notifications.
        started = time.perf_counter()
        self._replaying = True
        try:
            while self._events:
                (widget, kind), _ = self._events.popitem(last=False)
                if isValid(widget):
                    QApplication.sendEvent(widget, QEvent(kind))
                    self._delivered += 1
                if self._widgets or time.perf_counter() - started >= self.SLICE_SECONDS:
                    break
        finally:
            self._replaying = False
        self._slices += 1
        self._longest = max(self._longest, time.perf_counter() - started)
        if self._events:
            self._timer.start(1)
        else:
            self._screen_dpr = self.parent().devicePixelRatioF()
            if self._delivered >= 1000 or self._longest >= .05:
                print(f'[显示切换] 跨屏重放 {self._delivered} 项，分 {self._slices} 批，'
                      f'最长 {self._longest * 1000:.1f} ms', file=sys.stderr, flush=True)
            self._delivered = self._slices = 0
            self._longest = 0.0
