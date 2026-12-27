"""Transient, off-the-record human verification for the follow importer."""
import json

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QVBoxLayout

from . import theme
from .bili_verification import VerificationClient
from .ui.basics import ActionButton
from .web_login import _NoPopupPage


_SDK = '<script src="https://static.geetest.com/static/js/gt.0.5.0.js"></script>'
_HTML = """<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src https://*.geetest.com https://*.geevisit.com
 https://*.gsensebot.com data: blob: 'unsafe-inline' qrc:; base-uri 'none'; form-action 'none'">
<style>body{margin:0;display:grid;min-height:100vh;place-items:center}</style>
<div id="captcha"></div>
<script src="qrc:///qtwebchannel/qwebchannel.js"></script>
""" + _SDK + """
<script>
new QWebChannel(qt.webChannelTransport, channel => {
  const bridge = channel.objects.verification;
  const fail = () => bridge.error();
  if (typeof initGeetest !== 'function') return fail();
  initGeetest(PARAMETERS, captcha => {
    captcha.onReady(() => bridge.ready());
    captcha.onSuccess(() => bridge.submit(captcha.getValidate()));
    captcha.onError(fail);
    captcha.appendTo('#captcha');
  });
});
</script>"""


class _Page(_NoPopupPage):
    def acceptNavigationRequest(self, url, kind, is_main_frame):
        if is_main_frame:
            return url.scheme() == "data" and self.url().isEmpty()
        return super().acceptNavigationRequest(url, kind, is_main_frame)


class _Bridge(QObject):
    loaded = Signal()
    failed = Signal()
    submitted = Signal(dict)

    @Slot()
    def ready(self):
        self.loaded.emit()

    @Slot()
    def error(self):
        self.failed.emit()

    @Slot("QVariantMap")
    def submit(self, answer):
        self.submitted.emit(answer)


class BiliVerificationDialog(QDialog):
    def __init__(self, verification, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle("B 站网页验证")
        self.resize(460, 510)
        self.verified = None
        self.client = VerificationClient(verification, self)
        self.client.ready.connect(self._show_captcha)
        self.client.passed.connect(self._passed)
        self.client.failed.connect(self._failed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        self.status = QLabel("正在向 B 站申请验证…", self)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.browser = QWebEngineView(self)
        self.profile = QWebEngineProfile(QApplication.instance())
        page = _Page(self.profile, self.browser)
        page.destroyed.connect(self.profile.deleteLater)
        page.setBackgroundColor(theme.qcolor(theme.BG))
        self.browser.setPage(page)
        self.browser.setContextMenuPolicy(Qt.NoContextMenu)
        self.browser.hide()
        layout.addWidget(self.browser, 1)
        self.channel = QWebChannel(page)
        self.bridge = _Bridge(self.channel)
        self.bridge.loaded.connect(self._ready)
        self.bridge.failed.connect(self._load_failed)
        self.bridge.submitted.connect(self._submit)
        self.channel.registerObject("verification", self.bridge)
        page.setWebChannel(self.channel)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._load_failed)
        cancel = ActionButton("返回", self)
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        layout.addWidget(cancel, 0, Qt.AlignRight)
        self._waiting = False

    def _show_captcha(self, gt, challenge):
        self.status.setText("正在加载极验组件…")
        self.browser.show()
        params = json.dumps(dict(gt=gt, challenge=challenge, product="embed", https=True,
                                 offline=False, new_captcha=True)).replace("<", "\\u003c")
        self.timer.start(20000)
        self.browser.setHtml(_HTML.replace("PARAMETERS", params))

    def _ready(self):
        if self.timer.isActive():
            self.timer.stop()
            self._waiting = True
            self.status.setText("请在下方完成验证。B 站确认通过后，窗口将自动关闭并重新读取关注。")

    def _submit(self, answer):
        if self._waiting:
            self._waiting = False
            self.bridge.failed.disconnect(self._load_failed)
            self.status.setText("正在等待 B 站确认…")
            self.client.submit(answer)

    def _load_failed(self):
        self._failed("验证组件加载失败，请检查网络后返回重试。")

    def _failed(self, message):
        self.timer.stop()
        self._waiting = False
        self.client.cancel()
        self.browser.stop()
        self.browser.hide()
        self.status.setText(message)
        self.resize(self.width(), 160)

    def _passed(self, verified):
        self.verified = verified
        self.accept()

    def done(self, result):
        self.timer.stop()
        self._waiting = False
        self.client.cancel()
        self.browser.stop()
        super().done(result)
