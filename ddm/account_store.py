"""用当前 Windows 用户的 DPAPI 保存平台登录 Cookie。"""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re

from . import config


def _crypt(data: bytes, *, decrypt=False) -> bytes:
    if os.name != "nt":
        raise RuntimeError("当前系统不支持加密保存登录，请取消记住登录")

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]

    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    output = Blob()
    library = ctypes.WinDLL("crypt32", use_last_error=True)
    function = library.CryptUnprotectData if decrypt else library.CryptProtectData
    function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob),
                         ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    function.restype = wintypes.BOOL
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise RuntimeError("平台登录状态加密或解密失败，请重新登录")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        kernel.LocalFree(output.data)


class AccountStore:
    def __init__(self, platform: str, root=None):
        if not re.fullmatch(r"[a-z][a-z0-9_]*", platform):
            raise ValueError("Invalid account platform")
        self.path = Path(root or Path(config.data_root()) / "utils" / "accounts") / (platform + ".bin")

    def _load(self) -> dict:
        if not self.path.exists():
            return {"cookies": [], "account": {}}
        result = json.loads(_crypt(self.path.read_bytes(), decrypt=True))
        if isinstance(result, list):  # 兼容只保存 Cookie 的旧版本。
            result = {"cookies": result, "account": {}}
        if not isinstance(result, dict):
            raise ValueError("Invalid saved cookies")
        cookies = result.get("cookies")
        account = result.get("account", {})
        auth = result.get("auth", {})
        if (not isinstance(cookies, list) or not all(isinstance(item, str) for item in cookies)
                or not isinstance(account, dict) or not isinstance(auth, dict)):
            raise ValueError("Invalid saved account")
        return result

    def load(self) -> list[str]:
        return self._load()["cookies"]

    def load_web_session(self, uid) -> list[str]:
        """Read account and cookies from the same encrypted snapshot."""
        data = self._load()
        account = data.get('account', {})
        if not uid or account.get('uid') != uid or account.get('_login_expired') or data.get('auth'):
            return []
        return data['cookies']

    def load_account(self) -> dict:
        return self._load().get("account", {})

    def load_auth(self) -> dict:
        return self._load().get("auth", {})

    def youtube_profile(self, cookies=None):
        from .youtube_browser import profile_path
        try:
            data = self._load()
        except (RuntimeError, ValueError):
            # A broken legacy snapshot must not prevent logout or explicit sign-in.
            if cookies is not None:
                raise
            return None, None
        if cookies is not None and (not cookies or cookies != data["cookies"] or data.get("auth")):
            return None, None
        return profile_path(self.path.parent, data.get("youtube_profile")), data.get("account", {}).get("uid")

    def save(self, cookies: list[str], account=None, *, auth=None, youtube_profile=None) -> None:
        payload = {"cookies": cookies, "account": account or {}, "auth": auth or {}}
        previous = self.youtube_profile()[0] if self.path.name == "youtube.bin" else None
        if youtube_profile is not None:
            payload["youtube_profile"] = youtube_profile.name
        encoded = _crypt(json.dumps(payload).encode("utf-8"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_bytes(encoded)
        temporary.replace(self.path)
        if previous and previous != youtube_profile:
            from .youtube_browser import discard_profile
            discard_profile(previous, committed=True)

    def clear(self) -> None:
        if self.path.name == "youtube.bin":
            from .youtube_browser import discard_profile
            discard_profile(self.youtube_profile()[0])
        self.path.unlink(missing_ok=True)
