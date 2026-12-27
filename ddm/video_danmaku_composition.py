"""DirectComposition scrolling text on the existing Windows video child."""
import ctypes as c
from functools import cache
from pathlib import Path
import sys

from PySide6.QtGui import QImage


def _binary(filename):
    root = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
    name = f'danmaku-composition/{filename}'
    path = root / name
    if not path.is_file() and not getattr(sys, 'frozen', False):
        path = root / 'work' / name
    return path


@cache
def _pacing_library():
    try:
        dll = c.CDLL(str(_binary('DDMonitorPacing.dll')))
    except OSError:
        # Source checkouts without the native helper use Qt's swap interval.
        return None
    dll.install_pacer.argtypes = [c.c_void_p]
    dll.install_pacer.restype = c.c_void_p
    dll.set_period.argtypes = [c.c_void_p, c.c_longlong]
    dll.set_period.restype = None
    return dll


def install_pacer(window):
    from shiboken6 import getCppPointer
    dll = _pacing_library()
    if dll:
        handle = dll.install_pacer(getCppPointer(window)[0])
        if handle:
            return lambda ns: dll.set_period(handle, ns)
    return None


@cache
def _library():
    path = _binary('DDMonitorDanmaku.dll')
    # OleDLL raises OSError on failed HRESULTs, including device removal.
    dll = c.OleDLL(str(path))
    ptr, key, uint = c.c_void_p, c.c_uint64, c.c_uint
    dll.create_canvas.argtypes = [ptr, c.POINTER(ptr)]
    dll.set_text.argtypes = [ptr, key, ptr, uint, uint, uint] + [c.c_float] * 4
    dll.remove_text.argtypes = [ptr, key]
    dll.check_canvas.argtypes = [ptr]
    dll.commit_canvas.argtypes = [ptr, c.c_float]
    dll.close_canvas.argtypes = [ptr]
    dll.close_canvas.restype = None
    return dll


class Composition:
    def __init__(self, hwnd):
        self.hwnd = hwnd
        self.dll = _library()
        self.handle = c.c_void_p()
        self.items = {}
        self.opacity = None
        self.dll.create_canvas(hwnd, c.byref(self.handle))

    def close(self):
        if self.handle:
            self.dll.close_canvas(self.handle)
            self.handle = None
            self.items.clear()

    def sync(self, overlay):
        self.dll.check_canvas(self.handle)
        scale = overlay.devicePixelRatioF()
        lane = overlay.lane_height() * scale
        elapsed = overlay._rolling_elapsed()
        opacity = int(overlay.settings.get('video_danmaku_opacity') or 80) / 100
        changed = opacity != self.opacity
        current = {}
        for comment in overlay._paint_order():
            key = id(comment)
            pixmap = comment.image
            ratio = scale / pixmap.devicePixelRatioF()
            speed = 0 if comment.held or overlay.paused else comment.motion_speed
            y = comment.lane * lane
            # Keep the comment alive until removal so its Python id cannot be reused.
            signature = (pixmap.cacheKey(), ratio, y, speed, comment.x if not speed else None)
            current[key] = (signature, comment)
            previous = self.items.get(key)
            if previous and previous[0] == signature:
                continue
            pixels, pitch = None, 0
            if not previous or previous[0][0] != signature[0]:
                image = pixmap.toImage().convertToFormat(QImage.Format_ARGB32_Premultiplied)
                pixels = c.addressof(c.c_ubyte.from_buffer(image.bits()))
                pitch = image.bytesPerLine()
            self.dll.set_text(self.handle, key, pixels, pixmap.width(), pixmap.height(), pitch,
                              ratio, (comment.x - speed * elapsed) * scale, y, speed * scale)
            changed = True
        for key in self.items.keys() - current.keys():
            self.dll.remove_text(self.handle, key)
            changed = True
        if changed:
            self.dll.commit_canvas(self.handle, opacity)
            self.items = current
            self.opacity = opacity
