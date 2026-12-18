"""使用系统保护的密钥加密保存平台登录 Cookie。"""
import json
from pathlib import Path
import re

from . import config


def _crypt(data: bytes, *, decrypt=False) -> bytes:
    from .platforms.credentials import crypt
    return crypt(data, decrypt=decrypt)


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

    def load_account(self) -> dict:
        return self._load().get("account", {})

    def load_auth(self) -> dict:
        return self._load().get("auth", {})

    def save(self, cookies: list[str], account=None, *, auth=None) -> None:
        encoded = _crypt(json.dumps({"cookies": cookies, "account": account or {},
                                    "auth": auth or {}}).encode("utf-8"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_bytes(encoded)
        temporary.replace(self.path)

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)
