"""Window operations facade; Win32 implementation is loaded only on Windows."""
import sys
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication


def _native():
    return sys.platform == "win32" and QApplication.platformName() == "windows"


def client_size_matches(widget):
    if _native():
        from .platforms.windows_window import client_size_matches as operation
        return operation(widget)
    return True


def set_window_topmost(widget, pinned):
    if _native():
        from .platforms.windows_window import set_window_topmost as operation
        return operation(widget, pinned)
    widget.winId()
    widget.windowHandle().setFlag(Qt.WindowStaysOnTopHint, pinned)


def set_presentation_owner(widget, owner):
    widget.winId()
    if owner is not None:
        owner.winId()
    if _native():
        from .platforms.windows_window import set_presentation_owner as operation
        return operation(widget, owner)
    widget.windowHandle().setTransientParent(owner.windowHandle() if owner else None)


def raise_below_native_windows(widget, anchors, *, owner=None):
    if _native():
        from .platforms.windows_window import raise_below_native_windows as operation
        return operation(widget, anchors, owner=owner)
    return False  # Callers use Qt stacking when native Z-order is unavailable.


def keyboard_tick_ms():
    if sys.platform == "win32":
        from .platforms.windows_window import keyboard_tick_ms as operation
        return operation()
    return time.monotonic_ns() // 1_000_000


def key_message_age_ms(timestamp, now):
    if sys.platform != "win32":
        return None  # Qt event clocks on other OSes need not share this epoch.
    from .platforms.windows_window import key_message_age_ms as operation
    return operation(timestamp, now)


def posted_key_cursor_px(timestamp):
    if _native():
        from .platforms.windows_window import posted_key_cursor_px as operation
        return operation(timestamp)
    return None


def key_message_point(window, timestamp):
    if _native():
        from .platforms.windows_window import key_message_point as operation
        return operation(window, timestamp)
    return None


def caption_snapshot(widget):
    if _native():
        from .platforms.windows_window import caption_snapshot as operation
        return operation(widget)
    from PySide6.QtGui import QPixmap
    return QPixmap()


def sync_titlebar(widget):
    if _native():
        from .platforms.windows_window import sync_titlebar as operation
        return operation(widget)


def _dwm_set(hwnd, attribute, value):
    if _native():
        from .platforms.windows_window import _dwm_set as operation
        return operation(hwnd, attribute, value)
    return None


def enter(widget):
    if _native():
        from .platforms.windows_window import enter as operation
        return operation(widget)
    state = (widget.saveGeometry(), widget.windowState())
    widget.showFullScreen()
    return state


def exit(widget, state):
    if _native():
        from .platforms.windows_window import exit as operation
        return operation(widget, state)
    geometry, window_state = state
    widget.setWindowState(window_state)
    widget.restoreGeometry(geometry)


def __getattr__(name):
    if sys.platform == "win32" and name in ("_dwm_get", "_MonitorInfo", "_FRAME_SWITCH_FLAGS"):
        from .platforms import windows_window
        return getattr(windows_window, name)
    raise AttributeError(name)
