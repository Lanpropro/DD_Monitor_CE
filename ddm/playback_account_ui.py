"""平台自管的官网播放账号，仅展示登录状态。"""
from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout

from .ui.basics import ActionButton


_STATES = {
    'guest': '访客',
    'saved': '已保留登录状态，待官网确认',
    'verified': '已登录',
    'expired': '登录已失效',
}


class _AccountOperation(QThread):
    def __init__(self, operation, parent):
        super().__init__(parent)
        self.operation = operation
        self.failed = False

    def run(self):
        try:
            self.operation()
        except Exception:
            # Provider errors can contain private browser URLs.
            self.failed = True


class PlaybackAccountPage(QDialog):
    busyChanged = Signal(bool)
    stateChanged = Signal()
    identityChanged = Signal()

    def __init__(self, provider, parent):
        super().__init__(parent)
        self.backend = provider.playback_account
        self.platform_label = provider.label or provider.kind
        self._worker = None
        self._closing = False
        self._interactive_read = False
        self._generation = None
        self._state = None
        self.resize(500, 216)
        box = QVBoxLayout(self)
        box.addStretch()
        self.status = QLabel(self)
        self.status.setObjectName('AppTitle')
        box.addWidget(self.status)
        self.hint = QLabel(self)
        self.hint.setWordWrap(True)
        self.hint.setObjectName('SettingsHint')
        box.addWidget(self.hint)
        row = QHBoxLayout()
        self.login = ActionButton('官网扫码登录')
        self.login.clicked.connect(self.start_login)
        self.logout = ActionButton('退出登录')
        self.logout.clicked.connect(self.start_logout)
        self.refresh = ActionButton('刷新状态')
        self.refresh.clicked.connect(self.refresh_status)
        self.cancel = ActionButton('取消等待')
        self.cancel.clicked.connect(self.cancel_read)
        for button in (self.login, self.logout, self.refresh, self.cancel):
            button.setAutoDefault(False)
            row.addWidget(button)
        row.addStretch()
        box.addLayout(row)
        box.addStretch()
        self._cancel_timer = QTimer(self)
        self._cancel_timer.setInterval(150)
        self._cancel_timer.timeout.connect(self.backend.cancel_login)
        self.refresh_status()

    def refresh_status(self):
        state = self.backend.status()
        self.status.setText(_STATES.get(state, '暂时无法确认登录状态'))
        self.hint.setText(f'在{self.platform_label}官网扫码登录后，关闭专用窗口。监控室会确认登录状态并用于此平台直播。')
        self.login.setText('更换账号' if state == 'verified' else '官网扫码登录')
        self.login.show()
        self.logout.setVisible(state in ('verified', 'saved', 'expired'))
        self.refresh.show()
        self.cancel.hide()
        if state != self._state:
            self._state = state
            self.stateChanged.emit()

    def start_login(self):
        self._start(login=True)

    def start_logout(self):
        self._start(login=False)

    def _start(self, *, login):
        if self._worker is not None:
            return
        self._generation = self.backend.identity_generation
        self._interactive_read = login
        self.login.hide()
        self.logout.hide()
        self.refresh.hide()
        self.cancel.setVisible(login)
        self.cancel.setEnabled(True)
        self.hint.setText(f'请在{self.platform_label}官网完成扫码登录，然后关闭专用窗口，监控室会确认登录状态。'
                          if login else '正在退出登录…')
        worker = self._worker = _AccountOperation(self.backend.begin_login if login else self.backend.logout, self)
        worker.finished.connect(self._finished)
        worker.finished.connect(worker.deleteLater)
        self.busyChanged.emit(True)
        worker.start()

    def cancel_read(self):
        if self._worker is not None and self._interactive_read:
            self.cancel.setEnabled(False)
            self.hint.setText('正在关闭官网窗口…')
            self.backend.cancel_login()
            # Cancellation can precede the worker establishing the login session.
            self._cancel_timer.start()

    def _finished(self):
        worker, self._worker = self._worker, None
        cancelled = self._cancel_timer.isActive()
        self._cancel_timer.stop()
        logged_in = self._interactive_read
        self._interactive_read = False
        self.refresh_status()
        changed = (self.backend.identity_generation != self._generation
                   and self._state == ('verified' if logged_in else 'guest'))
        if changed:
            self.identityChanged.emit()
        if worker.failed:
            self.hint.setText('播放会话已切换，旧会话清理未完成。' if changed else '账号操作未完成，请重试。')
        elif logged_in and not changed:
            self.hint.setText('已取消登录。' if cancelled else '官网未确认新的登录，请重试。')
        self.busyChanged.emit(False)
        if self._closing:
            super().reject()

    def reject(self):
        if self._worker is not None:
            self._closing = True
            self.cancel_read()
        else:
            super().reject()
