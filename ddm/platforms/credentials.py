"""Encrypted account bytes; no plaintext fallback when secure storage fails."""
import base64
import secrets
import sys

_SERVICE = "DDMonitorCE"
_ACCOUNT = "account-encryption-key-v1"
_MAGIC = b"DDMAC1"


def crypt(data, *, decrypt=False):
    if sys.platform == "win32":
        from .windows_credentials import _crypt
        return _crypt(data, decrypt=decrypt)
    if sys.platform != "darwin":
        raise RuntimeError("当前系统不支持加密保存登录，请取消记住登录")
    # Explicitly use the native Keychain backend, never an installed plaintext
    # keyring backend. The OS may request user authorization for key access.
    from keyring.backends.macOS import Keyring
    from Crypto.Cipher import AES
    keychain = Keyring()
    encoded = keychain.get_password(_SERVICE, _ACCOUNT)
    if encoded is None:
        if decrypt:
            raise RuntimeError("钥匙串中的登录密钥不存在，请重新登录")
        encoded = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
        keychain.set_password(_SERVICE, _ACCOUNT, encoded)
    key = base64.b64decode(encoded, validate=True)
    if len(key) != 32:
        raise ValueError("Invalid Keychain encryption key")
    if decrypt:
        if not data.startswith(_MAGIC) or len(data) < len(_MAGIC) + 32:
            raise ValueError("Invalid macOS account data")
        body = data[len(_MAGIC):]
        cipher = AES.new(key, AES.MODE_GCM, nonce=body[:16])
        cipher.update(_MAGIC)
        return cipher.decrypt_and_verify(body[32:], body[16:32])
    cipher = AES.new(key, AES.MODE_GCM)
    cipher.update(_MAGIC)
    encrypted, tag = cipher.encrypt_and_digest(data)
    return _MAGIC + cipher.nonce + tag + encrypted
