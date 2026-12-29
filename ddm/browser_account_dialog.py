"""Minimal website login entry, with the existing OAuth flow available as an alternative."""
import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .account_store import AccountStore
from .browser_account_worker import BrowserAccountLoader


def prefer_browser_login(platform, owner, *, reauthenticate=False):
    if not getattr(platform, 'browser_login_url', ''):
        return False
    # Client registration alone does not identify a signed-in YouTube account.
    if platform.kind == 'youtube':
        account = getattr(owner, '_accounts', {}).get('youtube')
        if reauthenticate or not account or account.get('_login_expired'):
            return True
    memory = getattr(owner, '_platform_login_sessions', {}).get(platform.kind)
    if memory is not None:
        return not bool(memory.get('auth', {}).get('access_token'))
    if platform.kind in getattr(owner, '_accounts', {}) and os.environ.get('DDM_NO_SAVE') != '1':
        try:
            return not bool(AccountStore(platform.kind).load_auth().get('access_token'))
        except (OSError, RuntimeError, ValueError):
            pass
    if platform.kind != 'youtube' and getattr(platform, 'oauth_provider', '') and os.environ.get('DDM_NO_SAVE') != '1':
        try:
            client = AccountStore(platform.kind + '_oauth_client').load_account()
            if client.get('client_id'):
                return False
        except (OSError, RuntimeError, ValueError):
            pass
    return True


class BrowserAccountDialog(QDialog):
    accountCleared = Signal(str)
    busyChanged = Signal(bool)
    readFailed = Signal(str)

    def __init__(self, platform, parent=None, *, owner=None, login_only=False, embedded=False,
                 defer_login=False):
        super().__init__(parent)
        if embedded:
            self.setWindowFlags(Qt.Widget)
        else:
            self.setWindowTitle('浏览器登录')
        self.platform, self._owner, self.login_only = platform, owner or parent, login_only
        self.account, self.rooms, self._cookies = {}, [], []
        self._worker, self._pending_done = None, None
        self._save_failed = False
        self._interactive_read, self._read_cancelled = True, False
        self.account_store = AccountStore(platform.kind)
        self.resize(620, 300)
        self.status = QLabel('无需注册开发者账号。点击下方按钮，在独立官方浏览器窗口完成登录。')
        self.status.setWordWrap(True)
        self.remember = QCheckBox('记住登录（本机加密保存）')
        self.remember.setChecked(True)
        self.guide = None
        if platform.kind == 'youtube':
            from .youtube_signin_guide import YouTubeSignInGuide
            self.guide = YouTubeSignInGuide(self)
            self.guide.relogin.clicked.connect(lambda: self._read(fresh_login=True))
            cancel = self.guide.cancel
        else:
            self.read_button = QPushButton('打开网页登录' if login_only else '登录并读取关注')
            self.forget_button = QPushButton('退出账号')
            self.oauth_button = QPushButton('OAuth 授权（高级）')
            cancel = QPushButton('取消')
            for button in (self.read_button, self.forget_button, self.oauth_button, cancel):
                button.setObjectName('IconButton')
                button.setCursor(Qt.PointingHandCursor)
                button.setAutoDefault(False)
            layout = QVBoxLayout(self)
            layout.addWidget(self.status)
            hint = QLabel('支持 Chrome / Edge。完成登录后关闭独立窗口，软件将读取关注。已开启内置代理时沿用该代理。')
            hint.setWordWrap(True)
            layout.addWidget(hint)
            layout.addStretch()
            layout.addWidget(self.remember)
            actions = QHBoxLayout()
            for button in (self.read_button, self.forget_button, self.oauth_button, cancel):
                actions.addWidget(button)
            layout.addLayout(actions)
        self.read_button.setProperty('textActionKind', 'primary')
        self.forget_button.setProperty('textActionKind', 'plain')
        self.oauth_button.setProperty('textActionKind', 'plain')
        self.read_button.clicked.connect(self._read)
        self.forget_button.clicked.connect(self._forget)
        self.oauth_button.clicked.connect(self._oauth)
        cancel.clicked.connect(self.reject)
        load_error = False
        try:
            memory = getattr(self._owner, '_platform_login_sessions', {}).get(platform.kind)
            if memory is not None:
                self._cookies = list(memory.get('cookies', []))
                self.remember.setChecked(memory.get('remember', True))
            elif os.environ.get('DDM_NO_SAVE') != '1':
                self._cookies = self.account_store.load()
        except (OSError, ValueError, RuntimeError):
            load_error = True
        if self.guide:
            self.guide.ready()
        if load_error:
            self.status.setText('保存的登录无法读取，请重新打开网页登录')

    def _read(self, _checked=False, *, fresh_login=False):
        if self._pending_done is not None:
            return
        if self._worker is not None:
            if not fresh_login:
                self.cancel_read()
            return
        self._read_cancelled = self._save_failed = False
        # Only this attempt skips the saved session. _identity commits its replacement.
        saved = [] if fresh_login else self._cookies
        worker = BrowserAccountLoader(self.platform, saved, self._owner or self,
                                      login_only=self.login_only)
        if self.guide and self.remember.isChecked() and os.environ.get('DDM_NO_SAVE') != '1':
            if not saved:
                worker.profile_root = self.account_store.path.parent
            else:
                try:
                    worker.profile, uid = self.account_store.youtube_profile(saved)
                    if worker.profile:
                        if not uid:
                            raise ValueError('Missing account identity')
                        worker.expected_uid = uid
                except (OSError, RuntimeError, ValueError):
                    self._failed('无法确认保存的 YouTube 账号，请重新网页登录')
                    worker.deleteLater()
                    return
        self._worker = worker
        if hasattr(self._owner, '_wait_background'):
            self._owner._follow_loader = worker
        if self.guide:
            self.guide.actions(True)
            self.guide.progress('checking' if saved else 'opening')
            worker.stage.connect(self._stage)
        worker.status.connect(self._status)
        worker.identity.connect(self._identity)
        worker.loaded.connect(self._loaded)
        worker.failed.connect(self._failed)
        worker.finished.connect(lambda: self._finished(worker))
        if not self.guide:
            self.read_button.setText('停止读取')
        self.oauth_button.setEnabled(False)
        self.forget_button.setEnabled(False)
        self.remember.setEnabled(False)
        self.busyChanged.emit(True)
        worker.start()

    def _stage(self, stage):
        if not self._read_cancelled and self._pending_done is None:
            self.guide.progress(stage)

    def _status(self, text):
        if not self._read_cancelled and self._pending_done is None:
            self.status.setText(text)

    def _identity(self, account, cookies):
        if self._read_cancelled or self._pending_done is not None or getattr(self._owner, '_closing', False):
            return
        try:
            if os.environ.get('DDM_NO_SAVE') != '1':
                if self.remember.isChecked():
                    if self.guide and self._worker and self._worker.profile:
                        if self._worker.saved:
                            current, uid = self.account_store.youtube_profile(self._worker.saved)
                            if current != self._worker.profile or uid != account['uid']:
                                raise RuntimeError('Session changed')
                        self.account_store.save(cookies, account, youtube_profile=self._worker.profile)
                        self._worker.profile_root = None
                    else:
                        self.account_store.save(cookies, account)
                else:
                    self.account_store.clear()
        except (OSError, RuntimeError, ValueError):
            if trace := getattr(self._worker, 'trace', None):
                trace.mark('save_failed')
            self._save_failed = True
            self._failed('登录保存失败，取消「记住登录」后重试')
            self._read_cancelled = True
            self._worker.cancel()
            return
        self.account, self._cookies = account, list(cookies)
        if trace := getattr(self._worker, 'trace', None):
            trace.mark('identity_applied', remember=self.remember.isChecked())
        if hasattr(self._owner, '_platform_login_sessions'):
            self._owner._platform_login_sessions[self.platform.kind] = {
                'cookies': list(cookies), 'remember': self.remember.isChecked()}
            self._owner._accounts[self.platform.kind] = dict(account)
            if self.platform.kind == 'youtube' and getattr(self._worker, 'fresh_login', False):
                # A fresh login can keep the same UID after a verification challenge.
                self._owner._youtube_playback_identity = None
            self._owner._render_account()

    def _loaded(self, rooms):
        if not self._read_cancelled and self._pending_done is None and not getattr(self._owner, '_closing', False):
            self.rooms = rooms
            self.accept()

    def _failed(self, reason):
        if not self._read_cancelled and self._pending_done is None:
            if self.guide:
                self.guide.failed(reason, save_failed=self._save_failed)
            else:
                self.status.setText(reason)
            self.readFailed.emit(reason)

    def cancel_read(self):
        if self._worker is not None:
            self._read_cancelled = True
            self._worker.cancel()
            self.status.setText('正在停止读取并关闭本次登录窗口…')

    def _finished(self, worker):
        if worker.profile_root and worker.profile:
            from .youtube_browser import discard_profile
            try:
                discard_profile(worker.profile)
            except OSError:
                self.status.setText('本次浏览器数据清理失败，请关闭独立登录窗口后重试')
        if getattr(self._owner, '_follow_loader', None) is worker:
            self._owner._follow_loader = None
        self._worker = None
        worker.deleteLater()
        if self.guide:
            if self._read_cancelled and not self._save_failed:
                self.guide.ready()
            else:
                self.guide.actions(False)
        else:
            self.read_button.setText('打开网页登录' if self.login_only else '登录并读取关注')
        self.oauth_button.setEnabled(True)
        self.forget_button.setEnabled(True)
        self.remember.setEnabled(True)
        self.busyChanged.emit(False)
        if self._pending_done is not None:
            result, self._pending_done = self._pending_done, None
            self.done(result)

    def _forget(self):
        try:
            if os.environ.get('DDM_NO_SAVE') != '1':
                self.account_store.clear()
        except OSError:
            self.status.setText('登录状态清除失败，请重试')
            return
        self.account, self.rooms, self._cookies = {}, [], []
        if hasattr(self._owner, '_platform_login_sessions'):
            self._owner._platform_login_sessions.pop(self.platform.kind, None)
            self._owner._accounts.pop(self.platform.kind, None)
            self._owner._render_account()
        if self.guide:
            self.guide.ready()
        self.accountCleared.emit(self.platform.kind)
        self.status.setText('已退出此平台账号，可以重新登录')

    def _oauth(self):
        from .oauth_login import OAuthAccountDialog
        page = OAuthAccountDialog(self.platform, self, owner=self._owner, login_only=self.login_only)
        page.accountCleared.connect(self.accountCleared)
        if page.exec() == QDialog.Accepted:
            self.account, self.rooms = page.account, page.rooms
            self.accept()
        page.deleteLater()

    def done(self, result):
        if self._worker is not None:
            self._pending_done = result
            self.cancel_read()
            return
        super().done(result)
