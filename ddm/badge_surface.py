"""Per-pixel alpha for light badges above Windows native video windows."""
import ctypes
from ctypes import wintypes
import sys

from PySide6.QtCore import QEvent, QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

from . import theme
from .corner_geometry import continuous_path


class BitmapInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG),
        ("height", wintypes.LONG), ("planes", wintypes.WORD),
        ("bits", wintypes.WORD), ("compression", wintypes.DWORD),
        ("bytes", wintypes.DWORD), ("xppm", wintypes.LONG),
        ("yppm", wintypes.LONG), ("used", wintypes.DWORD),
        ("important", wintypes.DWORD)]


class Blend(ctypes.Structure):
    _fields_ = [("operation", ctypes.c_ubyte), ("flags", ctypes.c_ubyte),
        ("alpha", ctypes.c_ubyte), ("format", ctypes.c_ubyte)]


class BadgeSurface(QWidget):
    _layered_paint_trace = None
    _layered_direct_copy = False

    @property
    def badge_path(self):
        if not theme.is_light() or self.property('transparentPlaybackBadge'):
            return self._mask_path
        return continuous_path(QRectF(.5, .5, self.width()-1, self.height()-1),
                               (self.height()-1)/2)

    def _render_badge(self, painter):
        self.paint_badge(painter)
        if theme.is_light() and not self.property('transparentPlaybackBadge'):
            painter.setPen(QPen(QColor("#D7DDE7"), 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(self.badge_path)

    def refresh_theme(self):
        if not hasattr(self, "_mask_path"):
            return
        # Integer window regions clip away the antialiased edge. Both themes
        # use the same per-pixel alpha upload above native video windows.
        self.clearMask()
        self.update()
        if (sys.platform == 'win32' and QApplication.platformName() == 'windows'
                and self.testAttribute(Qt.WA_NativeWindow) and self.isVisible()):
            self._schedule_layered_paint()

    def paintEvent(self, event):
        painter = QPainter(self)
        self._render_badge(painter)
        painter.end()
        if (sys.platform == "win32"
                and QApplication.platformName() == "windows"
                and self.testAttribute(Qt.WA_NativeWindow) and self.isVisible()):
            self._schedule_layered_paint()

    def event(self, event):
        result = super().event(event)
        if event.type() in (QEvent.WinIdChange, QEvent.DevicePixelRatioChange, QEvent.Show):
            if hasattr(self, "_mask_path") and not getattr(self, '_theme_refresh_pending', False):
                self._theme_refresh_pending = True
                QTimer.singleShot(0, self, self._flush_theme_refresh)
        return result

    def _flush_theme_refresh(self):
        self._theme_refresh_pending = False
        self.refresh_theme()

    def _layered_render_key(self):
        return None

    def _render_layered(self, painter):
        self._render_badge(painter)

    def _copy_layered_pixels(self, image, destination):
        if self._layered_direct_copy:
            # The painter has ended and the QImage still owns this pixel buffer.
            pixels = ctypes.c_char.from_buffer(image.bits())
            ctypes.memmove(destination, ctypes.addressof(pixels), image.sizeInBytes())
        else:
            ctypes.memmove(destination, bytes(image.constBits()), image.sizeInBytes())

    def _schedule_layered_paint(self):
        if not getattr(self, '_layered_paint_pending', False):
            self._layered_paint_pending = True
            if self._layered_paint_trace is not None:
                self._layered_paint_trace.queue()
            QTimer.singleShot(0, self, self._flush_layered_paint)

    def _flush_layered_paint(self):
        # Native style/alpha updates can synchronously repaint the widget.
        # Leave Qt's paint stack first and coalesce paints during the upload.
        try:
            if self._layered_paint_pending and self.isVisible():
                self._paint_layered()
        finally:
            self._layered_paint_pending = False

    @staticmethod
    def _ensure_layered(hwnd):
        user32 = ctypes.windll.user32
        user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_long)
        style = user32.GetWindowLongW(hwnd, -20)
        if not style & 0x00080000:
            user32.SetWindowLongW(hwnd, -20, style | 0x00080000)

    def _paint_layered(self, capture=None):
        user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
        hwnd = int(self.winId())
        user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
        bounds = wintypes.RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(bounds)) or not bounds.right or not bounds.bottom:
            return
        key = self._layered_render_key()
        state = (hwnd, bounds.right, bounds.bottom, self.devicePixelRatioF(), key)
        if key is not None and state == getattr(self, '_last_alpha_state', None):
            return
        if capture is not None:
            capture.set_size(*state[1:4])
        image = QImage(bounds.right, bounds.bottom, QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(self.devicePixelRatioF())
        image.fill(Qt.transparent)
        if capture is not None:
            capture.mark('image_prepare_ms')
        painter = QPainter(image)
        self._render_layered(painter)
        painter.end()
        if capture is not None:
            capture.mark('draw_ms')

        user32.GetDC.argtypes = (wintypes.HWND,)
        user32.GetDC.restype = wintypes.HDC
        user32.ReleaseDC.argtypes = (wintypes.HWND, wintypes.HDC)
        user32.UpdateLayeredWindow.argtypes = (wintypes.HWND, wintypes.HDC,
            ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE), wintypes.HDC,
            ctypes.POINTER(wintypes.POINT), wintypes.DWORD, ctypes.POINTER(Blend), wintypes.DWORD)
        gdi32.CreateCompatibleDC.argtypes = (wintypes.HDC,)
        gdi32.CreateCompatibleDC.restype = wintypes.HDC
        gdi32.CreateDIBSection.argtypes = (wintypes.HDC, ctypes.POINTER(BitmapInfo),
            wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD)
        gdi32.CreateDIBSection.restype = wintypes.HANDLE
        gdi32.SelectObject.argtypes = (wintypes.HDC, wintypes.HANDLE)
        gdi32.SelectObject.restype = wintypes.HANDLE
        gdi32.DeleteObject.argtypes = (wintypes.HANDLE,)
        gdi32.DeleteDC.argtypes = (wintypes.HDC,)
        screen = user32.GetDC(None)
        memory = gdi32.CreateCompatibleDC(screen)
        info = BitmapInfo(40, image.width(), -image.height(), 1, 32, 0, 0, 0, 0, 0, 0)
        data = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(screen, ctypes.byref(info), 0, ctypes.byref(data), None, 0)
        try:
            if not memory or not bitmap:
                if capture is not None:
                    capture.mark('dib_prepare_ms')
                return
            previous = gdi32.SelectObject(memory, bitmap)
            try:
                if capture is not None:
                    capture.mark('dib_prepare_ms')
                self._copy_layered_pixels(image, data)
                if capture is not None:
                    capture.mark('copy_ms')
                self._ensure_layered(hwnd)
                size = wintypes.SIZE(image.width(), image.height())
                origin = wintypes.POINT(0, 0)
                blend = Blend(0, 0, 255, 1)
                if capture is not None:
                    capture.start_phase()
                self._alpha_uploaded = bool(user32.UpdateLayeredWindow(hwnd, screen, None,
                    ctypes.byref(size), memory, ctypes.byref(origin), 0, ctypes.byref(blend), 2))
                if capture is not None:
                    capture.mark('upload_ms')
                self._layered_hwnd = hwnd
                if self._alpha_uploaded:
                    self._last_alpha_state = state
            finally:
                gdi32.SelectObject(memory, previous)
        finally:
            if bitmap:
                gdi32.DeleteObject(bitmap)
            if memory:
                gdi32.DeleteDC(memory)
            user32.ReleaseDC(None, screen)
