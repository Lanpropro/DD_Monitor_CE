"""System window materials with lazy OS-specific backends."""
import sys
from PySide6.QtWidgets import QApplication


def _backend():
    if sys.platform == 'darwin' and QApplication.platformName() == 'cocoa':
        from .platforms import macos_backdrop
        return macos_backdrop
    if sys.platform == 'win32' and QApplication.platformName() == 'windows':
        from .platforms import windows_backdrop
        return windows_backdrop
    return None


def blur_available():
    backend = _backend()
    return backend is not None and backend.blur_available()


def apply_blur(widget, enabled):
    backend = _backend()
    return backend.apply_blur(widget, enabled) if backend is not None else False


def set_window_corners(widget, enabled):
    backend = _backend()
    return backend.set_window_corners(widget, enabled) if backend is not None else False


def apply_frame(widget, light):
    backend = _backend()
    return backend.apply_frame(widget, light) if backend is not None else False
