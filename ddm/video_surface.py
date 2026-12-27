"""Keep libmpv's native rendering children inside the Qt video mask on Windows."""
import ctypes
import math
import sys
from ctypes import wintypes

from PySide6.QtCore import QEvent, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QPainterPath, QTransform
from PySide6.QtWidgets import QApplication, QFrame

from .corner_geometry import continuous_path
from . import theme
from .badge_surface import BadgeSurface
from .window_dpi import display_change_pending


class VideoCorner(BadgeSurface):
    """Small alpha-blended corners above libmpv's binary native clipping region."""
    def __init__(self, parent, *, right=False, bottom=False):
        super().__init__(parent)
        self.right, self.bottom = right, bottom
        self._fitted = False
        self._backdrop_revision = 0
        self._mask_path = QPainterPath()
        self.setFixedSize(12, 12)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)

    def showEvent(self, event):
        super().showEvent(event)
        # Unused wall slots must not add native children to every DPI transition.
        if not self.testAttribute(Qt.WA_NativeWindow):
            self.setAttribute(Qt.WA_NativeWindow)
            # Set up the alpha surface before Windows maps the child. Changing
            # the style after exposure forces a redraw for each visible corner.
            if sys.platform == 'win32' and QApplication.platformName() == 'windows':
                hwnd = self.internalWinId()
                if hwnd:
                    self._ensure_layered(int(hwnd))
            self.update()

    def refresh_theme(self):
        super().refresh_theme()

    def set_fitted(self, fitted):
        if self._fitted != fitted:
            self._fitted = fitted
            extent = 12 + int(fitted)
            self.setFixedSize(extent, extent)
            self.update()

    def align_to_video(self, area, *, fitted):
        self.set_fitted(fitted)
        # Keep 12 logical pixels inside the picture and cover the fractional
        # DPI rounding difference outside the edge of the video HWND.
        pad = int(fitted)
        x = area.right() + 1 + pad - self.width() if self.right else area.left() - pad
        y = area.bottom() + 1 + pad - self.height() if self.bottom else area.top() - pad
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)
            if fitted and self.isVisible():
                self.refresh_backdrop()

    def refresh_backdrop(self):
        self._backdrop_revision += 1
        if sys.platform == 'win32' and QApplication.platformName() == 'windows' and self.isVisible():
            self._schedule_layered_paint()
        else:
            self.update()

    def _layered_render_key(self):
        if self._fitted:
            return (self.geometry(), self._native_video_rect(), theme.is_light(), self._backdrop_revision)
        return self.right, theme.is_light()

    def _logical_video_rect(self):
        return QRectF(self.parentWidget().video.geometry().translated(-self.x(), -self.y()))

    def _native_video_rect(self):
        video = int(self.parentWidget().video.internalWinId())
        corner = int(self.internalWinId())
        if not video or not corner:
            return self._logical_video_rect()
        user32 = ctypes.windll.user32
        user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
        user32.MapWindowPoints.argtypes = (wintypes.HWND, wintypes.HWND,
                                         ctypes.POINTER(wintypes.POINT), wintypes.UINT)
        bounds = wintypes.RECT()
        if not user32.GetClientRect(video, ctypes.byref(bounds)):
            return self._logical_video_rect()
        origin = wintypes.POINT()
        user32.MapWindowPoints(video, corner, ctypes.byref(origin), 1)
        scale = self.devicePixelRatioF()
        return QRectF(origin.x / scale, origin.y / scale, bounds.right / scale, bounds.bottom / scale)

    def _paint_fitted(self, painter, clip):
        tile = self.parentWidget()
        painter.save()
        painter.setClipRect(clip, Qt.IntersectClip)
        painter.fillRect(clip, theme.qcolor(theme.BG))
        backdrop = getattr(tile.parentWidget(), 'paint_tile_backdrop', None)
        if backdrop is not None:
            painter.save()
            painter.translate(-self.x(), -self.y())
            backdrop(tile, painter, self.geometry())
            painter.restore()
        # Blend the backdrop on the actual video pixels only. The outer
        # guard stays transparent even when native geometry shifts by a pixel.
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setCompositionMode(QPainter.CompositionMode_DestinationOut)
        painter.fillPath(continuous_path(clip, 9), Qt.black)
        painter.restore()

    def _render_layered(self, painter):
        if self._fitted:
            self._paint_fitted(painter, self._native_video_rect())
        else:
            super()._render_layered(painter)

    def _render_badge(self, painter):
        if self._fitted:
            scale = painter.device().devicePixelRatioF()
            image = QImage(round(self.width() * scale), round(self.height() * scale),
                           QImage.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(scale)
            image.fill(Qt.transparent)
            with QPainter(image) as corner:
                self._paint_fitted(corner, self._logical_video_rect())
            painter.drawImage(0, 0, image)
            return
        painter.setRenderHint(QPainter.Antialiasing)
        if self.right:
            painter.translate(self.width(), 0)
            painter.scale(-1, 1)
        # Only blend the one-pixel rim. Filling the whole inverse corner would
        # cover the skin background outside the rounded tile with a solid block.
        rim = 1 / self.devicePixelRatioF()
        outside = QPainterPath()
        outside.addPath(continuous_path(QRectF(-rim, -rim, 24 + rim * 2, 24 + rim * 2), 9 + rim))
        inside = QPainterPath()
        inside.addPath(continuous_path(QRectF(0, 0, 24, 24), 9))
        painter.fillPath(outside.subtracted(inside),
                         theme.qcolor('#FFFFFF' if theme.is_light() else theme.TILE_BG))

    def paintEvent(self, event):
        if sys.platform == 'win32' and QApplication.platformName() == 'windows':
            self._schedule_layered_paint()
        else:
            painter = QPainter(self)
            self._render_badge(painter)


class VideoSurface(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._clip_timer = QTimer(self)
        self._clip_timer.setInterval(100)
        self._clip_timer.timeout.connect(self._retry_clip)
        self._clip_attempts = 0
        self._mask_clip_state = None
        self._mpv_output = 0

    def exposed_player_rect(self):
        """Opaque libmpv client pixels, relative to the Qt surface in logical coordinates."""
        root = wintypes.HWND(int(self.internalWinId()))
        output = wintypes.HWND(self._mpv_output)
        if not root or not output:
            return QRect()
        user32 = ctypes.windll.user32
        if not user32.IsChild(root, output) or not user32.IsWindowVisible(output):
            return QRect()
        rect = wintypes.RECT()
        if not user32.GetClientRect(output, ctypes.byref(rect)):
            return QRect()
        user32.MapWindowPoints(output, root, ctypes.cast(ctypes.byref(rect), ctypes.POINTER(wintypes.POINT)), 2)
        dpr = self.devicePixelRatioF()
        # Round inward so a fractional-DPI rim always gets the new background.
        x, y = math.ceil(rect.left / dpr), math.ceil(rect.top / dpr)
        return QRect(x, y, max(0, math.floor(rect.right / dpr) - x),
                     max(0, math.floor(rect.bottom / dpr) - y))

    def _clip_state(self):
        return (self.mask(), self.size(), self.devicePixelRatioF(),
                int(self.internalWinId()))

    def setMask(self, region):
        state = self._clip_state()
        if region == state[0] and state == self._mask_clip_state:
            return
        super().setMask(region)
        self.refresh_clip()
        self._clip_native_video()
        self._mask_clip_state = self._clip_state()

    def clearMask(self):
        self._mask_clip_state = None
        super().clearMask()

    def refresh_clip(self):
        self._mask_clip_state = None
        self._clip_attempts = 0
        if self._clip_timer.interval() != 100:
            self._clip_timer.setInterval(100)
        if not self._clip_timer.isActive():
            self._clip_timer.start()

    def _interactive_resize_active(self) -> bool:
        """Avoid rebuilding native regions for every frame of a window drag."""
        window = self.window()
        if window is None:
            return False
        if getattr(window, '_interactive_resize', False):
            return True
        wall = getattr(window, 'wall', None)
        return bool(getattr(wall, '_interactive_resize', False))

    def _retry_clip(self):
        if display_change_pending(self):
            return
        if self._interactive_resize_active():
            return
        self._clip_attempts += 1
        if (not self.isVisible() or sys.platform != "win32"
                or QApplication.platformName() != "windows" or self.mask().isEmpty()):
            self._clip_timer.stop()
            return
        if self._clip_native_video():
            # libmpv may reset the region or replace nested output windows later.
            self._clip_attempts = 0
            self._clip_timer.setInterval(500)
        elif self._clip_attempts >= 300:
            self._clip_timer.stop()
        else:
            self._clip_timer.setInterval(100)

    def event(self, event):
        result = super().event(event)
        if event.type() in (QEvent.Type.WinIdChange, QEvent.Type.Resize,
                            QEvent.Type.DevicePixelRatioChange, QEvent.Type.Show):
            timer = getattr(self, "_clip_timer", None)
            if timer is not None:
                self.refresh_clip()
                if event.type() != QEvent.Type.Resize:
                    self._clip_native_video()
        return result

    def nativeEvent(self, event_type, message):
        if sys.platform == "win32":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0210 and msg.wParam & 0xffff == 1:  # WM_PARENTNOTIFY / WM_CREATE
                self.refresh_clip()  # libmpv creates/replaces its output after binding.
        return super().nativeEvent(event_type, message)

    def _clip_native_video(self, *, apply_root=True):
        # Keep Qt's mask current. The existing retry timer clips mpv after the mode switch.
        if display_change_pending(self):
            return False
        if self._interactive_resize_active():
            self.refresh_clip()
            return False
        if (sys.platform != "win32" or QApplication.platformName() != "windows"
                or not self.testAttribute(Qt.WidgetAttribute.WA_NativeWindow) or self.mask().isEmpty()):
            return True
        root = int(self.internalWinId())
        if not root:
            return False
        user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumChildWindows.argtypes = (wintypes.HWND, callback_type, wintypes.LPARAM)
        user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        output_found = []
        def find_output(hwnd, _unused):
            name = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, name, len(name))
            if name.value.lower().startswith("mpv"):
                output_found.append(hwnd)
            return True
        user32.EnumChildWindows(root, callback_type(find_output), 0)
        self._mpv_output = output_found[0] if output_found else 0
        if not output_found:
            # Idle/offline tiles still receive the retry timer. Qt already masks
            # their surface; native regions are only needed for an mpv output.
            return False
        user32.EnableWindow.argtypes = (wintypes.HWND, wintypes.BOOL)
        user32.MapWindowPoints.argtypes = (wintypes.HWND, wintypes.HWND,
                                          ctypes.POINTER(wintypes.POINT), wintypes.UINT)
        user32.SetWindowRgn.argtypes = (wintypes.HWND, wintypes.HANDLE, wintypes.BOOL)
        user32.GetWindowRgn.argtypes = (wintypes.HWND, wintypes.HANDLE)
        gdi32.CreateRectRgn.argtypes = (ctypes.c_int,) * 4
        gdi32.CreateRectRgn.restype = wintypes.HANDLE
        gdi32.CombineRgn.argtypes = (wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.c_int)
        gdi32.OffsetRgn.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_int)
        gdi32.EqualRgn.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        gdi32.DeleteObject.argtypes = (wintypes.HANDLE,)
        # Qt 与 libmpv 使用同一份区域，避免两种圆角算法在高 DPI 下偏离。
        scale = self.devicePixelRatioF()
        mask = QTransform().scale(scale, scale).map(self.mask())
        native_mask = gdi32.CreateRectRgn(0, 0, 0, 0)
        for rect in mask:
            part = gdi32.CreateRectRgn(rect.x(), rect.y(),
                rect.x() + rect.width(), rect.y() + rect.height())
            try:
                gdi32.CombineRgn(native_mask, native_mask, part, 2)  # RGN_OR
            finally:
                gdi32.DeleteObject(part)

        def clip(hwnd, _unused):
            if hwnd != root:
                user32.EnableWindow(hwnd, False)
            origin = wintypes.POINT()
            user32.MapWindowPoints(root, hwnd, ctypes.byref(origin), 1)
            # libmpv can grow its output after creation without resizing this Qt
            # surface. Windows already clips to the child's current bounds;
            # intersecting with its initial bounds would freeze a small mask.
            region = gdi32.CreateRectRgn(0, 0, 0, 0)
            gdi32.CombineRgn(region, native_mask, None, 5)  # RGN_COPY
            gdi32.OffsetRgn(region, origin.x, origin.y)
            try:
                if region:
                    current = gdi32.CreateRectRgn(0, 0, 0, 0)
                    try:
                        unchanged = bool(current and user32.GetWindowRgn(hwnd, current)
                                         and gdi32.EqualRgn(current, region))
                    finally:
                        if current:
                            gdi32.DeleteObject(current)
                    if not unchanged and user32.SetWindowRgn(hwnd, region, True):
                        region = None  # Ownership transfers to Windows.
            finally:
                if region:
                    gdi32.DeleteObject(region)
            return True

        try:
            if apply_root:
                clip(root, 0)
            for hwnd in output_found:
                clip(hwnd, 0)
        finally:
            gdi32.DeleteObject(native_mask)
        return bool(output_found)
