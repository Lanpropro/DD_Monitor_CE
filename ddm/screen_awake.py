"""Application wake request with a platform-owned lifetime."""
import sys


class ScreenAwake:
    def __init__(self):
        if sys.platform == "win32":
            from .platforms.windows_awake import ScreenAwake as Backend
        elif sys.platform == "darwin":
            from .platforms.macos_awake import ScreenAwake as Backend
        else:
            Backend = None
        self._backend = Backend() if Backend else None

    def set_enabled(self, enabled):
        if self._backend is not None:
            self._backend.set_enabled(enabled)
