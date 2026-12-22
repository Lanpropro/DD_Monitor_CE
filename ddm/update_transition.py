"""Non-activating Windows update feedback, independent of Qt and the player."""
import ctypes
from ctypes import wintypes as w
import os
from pathlib import Path
import sys
import threading
import time

from .version import DISPLAY_NAME


CLOSING = '正在关闭主程序…'
INSTALLING = '正在安装更新…'
AUTHORIZING = '正在请求授权并安装更新…'
STARTING = '正在启动新版本…'
RECOVERING = '更新未完成，正在重新启动…'


def start_transition():
    if os.name != 'nt' or not getattr(sys, 'frozen', False):
        return None
    try:
        return UpdateWindow()
    except (OSError, RuntimeError):
        return None  # Feedback is optional. Never prevent exit or installation.


def wait_for_handoff(pid):
    """Overlap the two prompts while the staged interpreter starts, without waiting for installation."""
    if os.name != 'nt' or not getattr(sys, 'frozen', False):
        return
    deadline = time.monotonic() + 1.0
    try:
        while time.monotonic() < deadline and not window_visible(pid):
            time.sleep(.02)
    except OSError:
        pass  # The helper must be allowed to proceed even if its UI is unavailable.


def window_visible(pid, title=None):
    user = ctypes.WinDLL('user32')
    found = False

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def visit(hwnd, _):
        nonlocal found
        owner = w.DWORD()
        handle = w.HWND(hwnd)
        user.GetWindowThreadProcessId(handle, ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(handle):
            caption = ctypes.create_unicode_buffer(128)
            user.GetWindowTextW(handle, caption, len(caption))
            found = title is None or caption.value == title
        return not found

    user.EnumWindows(visit, 0)
    return found


class UpdateWindow:
    def __init__(self):
        self.phase = CLOSING
        self.hwnd = None
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._run, name='update-transition', daemon=True)
        self.thread.start()

    def close(self):
        self.stopped.set()
        self.thread.join(timeout=.25)

    def wait_for_window(self, process, timeout=45):
        deadline = time.monotonic() + timeout
        while self.thread.is_alive() and time.monotonic() < deadline:
            try:
                if process.poll() is not None or window_visible(process.pid, DISPLAY_NAME):
                    return
            except OSError:
                return
            self.stopped.wait(.1)

    def _run(self):
        # A separate native message pump keeps the marquee alive during blocking
        # shutdown, file operations and the elevated helper's UAC handshake.
        user = ctypes.WinDLL('user32', use_last_error=True)
        gdi = ctypes.WinDLL('gdi32')
        common = ctypes.WinDLL('comctl32')
        create = user.CreateWindowExW
        create.restype = w.HWND
        create.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int,
                           ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU,
                           w.HINSTANCE, w.LPVOID]
        user.SendMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        user.SendMessageW.restype = w.LPARAM
        user.LoadImageW.restype = w.HANDLE
        gdi.CreateFontW.restype = w.HFONT
        user.MonitorFromPoint.restype = w.HMONITOR
        if hasattr(user, 'SetThreadDpiAwarenessContext'):
            user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # Per-monitor v2
        controls = (w.DWORD * 2)(8, 0x20)  # ICC_PROGRESS_CLASS
        common.InitCommonControlsEx(ctypes.byref(controls))

        class MonitorInfo(ctypes.Structure):
            _fields_ = [('size', w.DWORD), ('screen', w.RECT), ('work', w.RECT), ('flags', w.DWORD)]

        cursor = w.POINT()
        user.GetCursorPos(ctypes.byref(cursor))
        monitor = user.MonitorFromPoint(cursor, 2)
        info = MonitorInfo(ctypes.sizeof(MonitorInfo))
        if not user.GetMonitorInfoW(w.HMONITOR(monitor), ctypes.byref(info)):
            return
        area = info.work
        # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW. Create hidden on the target monitor
        # so that font, icon and layout use its actual DPI before first paint.
        hwnd = create(0x08000080, 'STATIC', '', 0x80800000, area.left, area.top,
                      1, 1, None, None, None, None)
        if not hwnd:
            return
        handle = w.HWND(hwnd)
        fonts = []
        icon = None
        try:
            dpi = user.GetDpiForWindow(handle) if hasattr(user, 'GetDpiForWindow') else 96

            def px(value):
                return round(value * dpi / 96)

            width, height = px(360), px(132)
            user.SetWindowPos(handle, None, (area.left + area.right - width) // 2,
                              (area.top + area.bottom - height) // 2, width, height, 0x14)

            def child(kind, text, style, x, y, width, height):
                return create(0, kind, text, 0x50000000 | style, px(x), px(y),
                              px(width), px(height), handle, None, None, None)

            def label(text, y, size, weight):
                control = child('STATIC', text, 0x80, 90, y, 252, size + 10)
                font = gdi.CreateFontW(-px(size), 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 5, 0, 'Microsoft YaHei UI')
                if font:
                    fonts.append(font)
                    user.SendMessageW(control, 0x30, font, 1)  # WM_SETFONT
                return control

            # Match the system background of both static labels and the icon.
            child('STATIC', '', 0, 0, 0, 360, 132)
            from .app_icon import RESOURCE_ROOT
            icon = user.LoadImageW(None, str(RESOURCE_ROOT / 'assets' / 'favicon.ico'),
                                   1, px(48), px(48), 0x10)
            if icon:
                user.SendMessageW(child('STATIC', '', 3, 24, 25, 48, 48), 0x170, icon, 0)
            label(DISPLAY_NAME, 21, 19, 600)
            phase = self.phase
            status = label(phase, 51, 15, 400)
            bar = child('msctls_progress32', '', 8, 24, 96, 310, 8)
            user.SendMessageW(bar, 0x40A, 1, 30)  # PBM_SETMARQUEE
            user.ShowWindow(handle, 4)  # SW_SHOWNOACTIVATE
            user.UpdateWindow(handle)
            self.hwnd = hwnd
            msg = w.MSG()
            while not self.stopped.wait(.03) and user.IsWindow(handle):
                if self.phase != phase:
                    phase = self.phase
                    user.SetWindowTextW(w.HWND(status), phase)
                while user.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    user.TranslateMessage(ctypes.byref(msg))
                    user.DispatchMessageW(ctypes.byref(msg))
        finally:
            self.hwnd = None
            user.DestroyWindow(handle)
            for font in fonts:
                gdi.DeleteObject(w.HFONT(font))
            if icon:
                user.DestroyIcon(w.HICON(icon))
