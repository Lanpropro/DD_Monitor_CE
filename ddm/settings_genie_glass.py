"""Windows 11 backdrop and the captured controls share one composition tree."""
import ctypes as c
from functools import cache
from pathlib import Path
import sys

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

MAX_STRIPS = 128
_Strip = c.c_int32 * 6


@cache
def _library():
    if QApplication.platformName() != 'windows' or sys.getwindowsversion().build < 22000:
        return None
    root = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
    name = 'settings-genie/DDMonitorGenie.dll'
    path = root / name
    if not path.is_file() and not getattr(sys, 'frozen', False):
        path = root / 'work' / name
    try:
        dll = c.OleDLL(str(path))
        ptr, uint = c.c_void_p, c.c_uint
        dll.warm_genie.argtypes = []
        dll.create_genie.argtypes = [ptr, ptr, uint, uint, uint, c.POINTER(ptr)]
        dll.draw_genie.argtypes = [ptr, c.POINTER(_Strip), uint, c.c_float]
        dll.close_genie.argtypes = [ptr]
        dll.close_genie.restype = None
        dll.close_runtime.argtypes = []
        dll.close_runtime.restype = None
    except (OSError, AttributeError):
        return None
    QApplication.instance().aboutToQuit.connect(dll.close_runtime)
    return dll


def warm():
    dll = _library()
    if dll is not None:
        try:
            dll.warm_genie()
        except OSError:
            pass


def create(sheet, picture):
    dll = _library()
    if dll is None:
        return None
    try:
        layer = _Glass(dll, int(sheet.winId()), picture)
    except OSError:
        return None
    sheet.destroyed.connect(layer.close)
    return layer


class _Glass:
    def __init__(self, dll, hwnd, picture):
        self.dll = dll
        self.handle = c.c_void_p()
        self.strips = (_Strip * MAX_STRIPS)()
        image = picture.toImage().convertedTo(QImage.Format_ARGB32_Premultiplied)
        pixels = c.addressof(c.c_ubyte.from_buffer(image.bits()))
        dll.create_genie(hwnd, pixels, image.width(), image.height(), image.bytesPerLine(),
                         c.byref(self.handle))

    def draw(self, strips, opacity):
        count = 0
        for strip in strips:
            self.strips[count][:] = strip
            count += 1
        self.dll.draw_genie(self.handle, self.strips, count, opacity)

    def close(self):
        if self.handle:
            self.dll.close_genie(self.handle)
            self.handle = None
