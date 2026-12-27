"""Hide the idle fullscreen cursor, including over VLC's native video child."""
import ctypes
from ctypes import wintypes
import sys
import time

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication


def set_native_cursor(shape, widget=None):
    if sys.platform != "win32" or QApplication.platformName() != "windows":
        return
    user32 = ctypes.windll.user32
    if widget is not None:
        # A cursor check must not promote an offline placeholder to a native window.
        owner = widget.internalWinId()
        if not owner:
            return
        user32.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
        user32.WindowFromPoint.argtypes = (wintypes.POINT,)
        user32.WindowFromPoint.restype = wintypes.HWND
        user32.IsChild.argtypes = (wintypes.HWND, wintypes.HWND)
        point = wintypes.POINT()
        if not user32.GetCursorPos(ctypes.byref(point)):
            return
        target = user32.WindowFromPoint(point)
        if target != owner and not user32.IsChild(owner, target):
            return
    user32.SetCursor.argtypes = (ctypes.c_void_p,)
    if shape == Qt.BlankCursor:
        user32.SetCursor(None)
    else:
        resource = {Qt.ArrowCursor: 32512, Qt.PointingHandCursor: 32649,
                    Qt.IBeamCursor: 32513, Qt.CrossCursor: 32515}.get(shape)
        if resource is None and widget is not None:
            return
        user32.LoadCursorW.restype = ctypes.c_void_p
        cursor = user32.LoadCursorW(None, resource or 32512)
        if cursor:
            user32.SetCursor(cursor)


class FullscreenCursor(QObject):
    IDLE_SECONDS = 3.0

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.hidden = False
        self._hidden_tile = None
        self._position = None
        self._last_move = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.update_cursor)

    def start(self):
        self.stop()
        self._position = QCursor.pos()
        self._last_move = time.monotonic()
        tile = self.window._fullscreen_tile
        if tile is not None:
            tile.set_controls_visible(True)
        self.timer.start()

    def stop(self):
        self.timer.stop()
        self._show()

    def _show(self):
        if self._hidden_tile is not None:
            self._hidden_tile.set_fullscreen_controls_hidden(False)
            self._hidden_tile = None
        self._restore_cursor()

    def _restore_cursor(self):
        if self.hidden:
            QApplication.restoreOverrideCursor()
            self.hidden = False
            if sys.platform == "win32" and QApplication.platformName() == "windows":
                widget = QApplication.widgetAt(QCursor.pos())
                shape = widget.cursor().shape() if widget else Qt.ArrowCursor
                set_native_cursor(shape)

    def update_cursor(self):
        tile = self.window._fullscreen_tile
        position = QCursor.pos()
        now = time.monotonic()
        if tile is not None and getattr(tile, 'plugin_interaction_active', lambda: False)():
            self._position = position
            self._last_move = now
            self._show()
            tile.set_fullscreen_controls_hidden(False)
            if not tile._overlay_visible:
                tile.set_controls_visible(True)
            return
        outside = tile is not None and not tile.rect().contains(tile.mapFromGlobal(position))
        if (outside
                and QApplication.activePopupWidget() is None
                and QApplication.activeModalWidget() is None and not QApplication.mouseButtons()):
            # Hide controls after leaving this screen, but never hide the cursor
            # on the user's other monitor. Moving back restores both bars.
            self._restore_cursor()
            self._hidden_tile = tile
            tile.set_fullscreen_controls_hidden(True, hide_bar=bool(
                self.window.settings.get("fullscreen_auto_hide_controls", True)))
            self._position = position
            self._last_move = now
            return
        # Poll the global position: VLC's child HWND does not send Qt mouse moves.
        owner = tile.window() if tile is not None else self.window
        active = owner.isActiveWindow() or (tile is not None and tile.bottom.isActiveWindow())
        if not active and sys.platform == "win32" and QApplication.platformName() == "windows":
            # VLC 的原生子窗口获得焦点时，Qt 的活动窗口状态可能尚未同步。
            user32 = ctypes.windll.user32
            user32.GetForegroundWindow.restype = wintypes.HWND
            user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
            user32.GetAncestor.restype = wintypes.HWND
            foreground = user32.GetForegroundWindow()
            roots = {int(owner.winId())}
            if tile is not None and tile.bottom.isWindow():
                roots.add(int(tile.bottom.winId()))
            active = bool(foreground and user32.GetAncestor(foreground, 2) in roots)
        eligible = (tile is not None and active
                    and QApplication.activePopupWidget() is None
                    and QApplication.activeModalWidget() is None
                    and not QApplication.mouseButtons()
                    and tile.video.rect().contains(tile.video.mapFromGlobal(position)))
        if eligible:
            for widget in (tile.controls, tile.stream_badge, tile.title_badge,
                           tile.intimacy_bar, tile.bottom):
                if widget.isVisible() and widget.rect().contains(widget.mapFromGlobal(position)):
                    eligible = False
                    break
        if position != self._position or not eligible:
            self._position = position
            self._last_move = now
            self._show()
            return
        if now - self._last_move < self.IDLE_SECONDS:
            return
        if not self.hidden:
            self._hidden_tile = tile
            QApplication.setOverrideCursor(Qt.BlankCursor)
            self.hidden = True
        tile.set_fullscreen_controls_hidden(True, hide_bar=bool(
            self.window.settings.get("fullscreen_auto_hide_controls", True)))
        if sys.platform == "win32" and QApplication.platformName() == "windows":
            # Qt's override alone cannot change VLC's native child cursor.
            set_native_cursor(Qt.BlankCursor)
