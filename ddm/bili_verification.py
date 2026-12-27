"""One interactive Bilibili verification. Login cookies never enter the web view."""
from dataclasses import dataclass
import json
import re
from urllib.parse import urlencode

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from . import bili, bili_request_policy


@dataclass(frozen=True, repr=False)
class VerifiedRead:
    session: str
    token: str


def validated_token(data):
    token = data.get("grisk_id")
    if data.get("is_valid") == 1 and isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9._~-]{1,512}", token):
        return token
    return ""


class VerificationClient(QObject):
    ready = Signal(str, str)
    passed = Signal(object)
    failed = Signal(str)

    def __init__(self, verification, parent):
        super().__init__(parent)
        self.verification = verification
        self._session = bili.SESSION_DATA
        self._network = QNetworkAccessManager(self)
        self._reply = None
        self._token = ""

    def start(self):
        voucher = bili_request_policy.policy.voucher_for(self.verification)
        self._post("register", {"v_voucher": voucher})

    def submit(self, answer):
        if not self._token or self._reply is not None:
            return
        fields = {key: answer.get("geetest_" + key) for key in ("challenge", "validate", "seccode")}
        if not all(isinstance(value, str) and 0 < len(value) < 4096 for value in fields.values()):
            self.failed.emit("验证结果不完整，请重试。")
            return
        self._post("validate", dict(fields, token=self._token))

    def _current(self):
        return bool(self._session and self._session == bili.SESSION_DATA
                    and bili_request_policy.policy.voucher_for(self.verification))

    def _post(self, step, fields):
        # The regular API queue stays paused throughout the challenge.
        cookies = bili._cookies()
        if not self._current() or cookies.get("SESSDATA") != self._session:
            self.failed.emit("验证请求已失效，请返回并手动重新读取。")
            return
        request = QNetworkRequest(QUrl("https://api.bilibili.com/x/gaia-vgate/v1/" + step))
        request.setTransferTimeout(12000)
        request.setAttribute(QNetworkRequest.RedirectPolicyAttribute, QNetworkRequest.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.CookieSaveControlAttribute, QNetworkRequest.Manual)
        request.setRawHeader(b"Content-Type", b"application/x-www-form-urlencoded")
        request.setRawHeader(b"User-Agent", bili.UA.encode())
        request.setRawHeader(b"Referer", bili.HEADERS["Referer"].encode())
        request.setRawHeader(b"Cookie", "; ".join(f"{k}={v}" for k, v in cookies.items()).encode())
        if cookies.get("bili_jct"):
            fields["csrf"] = cookies["bili_jct"]
        self._reply = self._network.post(request, urlencode(fields).encode())
        self._reply.finished.connect(self._finished)

    def _finished(self):
        reply = self._reply
        if reply is None or self.sender() is not reply:
            return
        self._reply = None
        reply.deleteLater()
        if reply.error() != QNetworkReply.NoError or reply.attribute(QNetworkRequest.HttpStatusCodeAttribute) != 200:
            self.failed.emit("无法连接 B 站验证服务，请稍后重试。")
            return
        try:
            payload = json.loads(bytes(reply.readAll()))
        except ValueError:
            payload = None
        self._receive(payload)

    def _receive(self, payload):
        if not self._current():
            self.failed.emit("验证请求已失效，请返回并手动重新读取。")
            return
        data = payload.get("data") if isinstance(payload, dict) and payload.get("code") == 0 else None
        if not isinstance(data, dict):
            self.failed.emit("B 站未接受本次验证，请稍后手动重新读取。")
            return
        if self._token:
            self._token = ""
            token = validated_token(data)
            if token:
                self.passed.emit(VerifiedRead(self._session, token))
            else:
                self.failed.emit("B 站未确认验证通过，请重试。")
            return
        challenge = data.get("geetest")
        if (data.get("type") == "geetest" and isinstance(challenge, dict)
                and all(isinstance(v, str) and v for v in
                        (data.get("token"), challenge.get("gt"), challenge.get("challenge")))):
            self._token = data["token"]
            self.ready.emit(challenge["gt"], challenge["challenge"])
        else:
            self.failed.emit("暂不支持这种验证方式，请返回并手动重新读取。")

    def cancel(self):
        self._token = self._session = ""
        reply, self._reply = self._reply, None
        if reply is not None:
            reply.abort()
            reply.deleteLater()
