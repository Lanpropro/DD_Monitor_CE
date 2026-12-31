"""Keep the Windows layered settings child in its parent's coordinates."""
import ctypes
from ctypes import wintypes

from PySide6.QtCore import QEvent, QPointF, QTimer

from .motion import SettingsStack


class WindowsHostedSettingsStack(SettingsStack):
    def __init__(self):
        super().__init__()
        self._embedded_window = None
        self._after_expose = QTimer(self)
        self._after_expose.setSingleShot(True)
        self._after_expose.timeout.connect(self._restore_position)

    def track_position(self, parent_hwnd):
        self._embedded_window = self.windowHandle()
        self._embedded_parent_hwnd = parent_hwnd
        self._embedded_hwnd = int(self._embedded_window.winId())
        self._embedded_window.installEventFilter(self)

    def stop_tracking_position(self):
        self._after_expose.stop()
        self._embedded_window.removeEventFilter(self)
        self._embedded_window = None

    def event(self, event):
        if event.type() == QEvent.DeferredDelete:
            from .settings_performance import measure
            return measure('close.stack-delete', super().event, event)
        handled = super().event(event)
        if event.type() == QEvent.UpdateRequest and self._embedded_window is not None:
            # Hover can repaint every frame. Correct the HWND before returning
            # to the event loop so the page does not blink on the next frame.
            self._restore_position()
        return handled

    def eventFilter(self, watched, event):
        if watched is self._embedded_window and event.type() == QEvent.Expose:
            self._after_expose.start(0)
        return super().eventFilter(watched, event)

    def _restore_position(self):
        window = self._embedded_window
        if not self.isVisible() or not window.isExposed():
            return
        # Qt 6.11's layered backing-store flush uses the monitor origin when
        # scaling this child-relative position. Restore it after the flush.
        origin = QPointF(window.screen().geometry().topLeft())
        scale = window.devicePixelRatio()
        if origin.isNull() or scale == 1:
            return
        point = QPointF(window.frameGeometry().topLeft())
        shifted = ((point - origin) * scale + origin).toPoint()
        local = (point * scale).toPoint()
        user32 = ctypes.windll.user32
        actual = wintypes.POINT()
        user32.MapWindowPoints(wintypes.HWND(self._embedded_hwnd), wintypes.HWND(self._embedded_parent_hwnd),
                              ctypes.byref(actual), 1)
        if (abs(actual.x - shifted.x()) <= 1 and abs(actual.y - shifted.y()) <= 1
                and (abs(actual.x - local.x()) > 1 or abs(actual.y - local.y()) > 1)):
            # Keep the painted surface and avoid a new repaint or activation.
            flags = 0x0001 | 0x0004 | 0x0008 | 0x0010  # NOSIZE, NOZORDER, NOREDRAW, NOACTIVATE
            user32.SetWindowPos(wintypes.HWND(self._embedded_hwnd), None, local.x(), local.y(), 0, 0, flags)
