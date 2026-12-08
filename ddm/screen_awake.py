"""Windows wake requests for the main application's manual preference."""
import ctypes
from ctypes import wintypes
from functools import lru_cache
import logging
import sys


class _DetailedReason(ctypes.Structure):
    _fields_ = [
        ("module", wintypes.HMODULE),
        ("reason_id", wintypes.ULONG),
        ("string_count", wintypes.ULONG),
        ("strings", ctypes.POINTER(wintypes.LPWSTR)),
    ]


class _Reason(ctypes.Union):
    _fields_ = [("detailed", _DetailedReason), ("text", wintypes.LPWSTR)]


class _ReasonContext(ctypes.Structure):
    _fields_ = [("version", wintypes.ULONG), ("flags", wintypes.DWORD), ("reason", _Reason)]


_DISPLAY_REQUIRED = 0
_SYSTEM_REQUIRED = 1
_INVALID_HANDLE = ctypes.c_void_p(-1).value
_LOG = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _kernel32():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.PowerCreateRequest.argtypes = (ctypes.POINTER(_ReasonContext),)
    kernel.PowerCreateRequest.restype = wintypes.HANDLE
    for operation in (kernel.PowerSetRequest, kernel.PowerClearRequest):
        operation.argtypes = (wintypes.HANDLE, ctypes.c_int)
        operation.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    return kernel


class ScreenAwake:
    def __init__(self):
        self._handle = None

    def set_enabled(self, enabled):
        if sys.platform != "win32":
            return
        if enabled and self._handle is None:
            self._request()
        elif not enabled and self._handle is not None:
            self._release()

    def _request(self):
        kernel = _kernel32()
        context = _ReasonContext(0, 1, _Reason(text="DD监控室CE已开启防熄屏"))
        handle = kernel.PowerCreateRequest(ctypes.byref(context))
        if handle == _INVALID_HANDLE:
            _LOG.warning("无法创建防熄屏请求（%s）", ctypes.get_last_error())
            return
        if not (kernel.PowerSetRequest(handle, _DISPLAY_REQUIRED)
                and kernel.PowerSetRequest(handle, _SYSTEM_REQUIRED)):
            error = ctypes.get_last_error()
            kernel.CloseHandle(handle)
            _LOG.warning("无法开启防熄屏（%s）", error)
            return
        self._handle = handle

    def _release(self):
        handle, self._handle = self._handle, None
        kernel = _kernel32()
        for request in (_DISPLAY_REQUIRED, _SYSTEM_REQUIRED):
            if not kernel.PowerClearRequest(handle, request):
                _LOG.warning("释放唤醒请求失败（类型 %s，错误 %s）", request, ctypes.get_last_error())
        if not kernel.CloseHandle(handle):
            _LOG.warning("无法关闭防熄屏请求句柄（%s）", ctypes.get_last_error())
