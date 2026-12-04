"""在统一账号页显示平台的官网扫码窗口和播放账号状态。"""
from threading import Event

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QWindow
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .ui.basics import ActionButton


_STATES = {
    'guest': '访客',
    'saved': '已保留登录状态，待官网确认',
    'verified': '已登录',
    'expired': '登录已失效',
}


class _AccountOperation(QThread):
    windowReady = Signal(object)
    stageChanged = Signal(str)

    def __init__(self, operation, parent, *, embedded=False):
        super().__init__(parent)
        self.operation = operation
        self.failed = False
        self.confirmation = Event() if embedded else None

    def run(self):
        try:
            if self.confirmation is None:
                self.operation()
            else:
                self.operation(self.windowReady.emit, self.confirmation, self.stageChanged.emit)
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
        self._embedded_login = getattr(self.backend, 'begin_embedded_login', None)
        self._browser = None
        self._foreign = None
        self._hwnd = None
        self._stage = ''
        self._previous_size = None
        self._login_size = None
        self.resize(500, 216)
        box = QVBoxLayout(self)
        self.status = QLabel(self)
        self.status.setObjectName('AppTitle')
        box.addWidget(self.status)
        self.hint = QLabel(self)
        self.hint.setWordWrap(True)
        self.hint.setObjectName('SettingsHint')
        box.addWidget(self.hint)
        self.browser_box = QVBoxLayout()
        box.addLayout(self.browser_box, 1)
        row = QHBoxLayout()
        self.login = ActionButton('官网扫码登录')
        self.login.clicked.connect(self.start_login)
        self.logout = ActionButton('退出登录')
        self.logout.clicked.connect(self.start_logout)
        self.refresh = ActionButton('刷新状态')
        self.refresh.clicked.connect(self.refresh_status)
        self.cancel = ActionButton('取消等待')
        self.cancel.clicked.connect(self.cancel_read)
        self.confirm = ActionButton('确认登录')
        self.confirm.clicked.connect(self.confirm_login)
        for button in (self.login, self.logout, self.refresh, self.confirm, self.cancel):
            button.setAutoDefault(False)
            row.addWidget(button)
        row.addStretch()
        box.addLayout(row)
        self._cancel_timer = QTimer(self)
        self._cancel_timer.setInterval(150)
        self._cancel_timer.timeout.connect(self.backend.cancel_login)
        self.refresh_status()

    def refresh_status(self):
        state = self.backend.status()
        self.status.setText(_STATES.get(state, '暂时无法确认登录状态'))
        self.hint.setText('点击「官网扫码登录」，在这里打开官网。' if self._embedded_login else
                          f'在{self.platform_label}官网扫码登录后，关闭专用窗口。监控室会确认登录状态并用于此平台直播。')
        self.login.setText('更换账号' if state == 'verified' else '官网扫码登录')
        self.login.show()
        self.logout.setVisible(state in ('verified', 'saved', 'expired'))
        self.refresh.show()
        self.cancel.hide()
        self.confirm.hide()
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
        self._stage = ''
        operation = self.backend.logout
        if login:
            operation = self._embedded_login or self.backend.begin_login
            if self._embedded_login:
                dialog = self.window()
                self._previous_size = dialog.size()
                available = dialog.screen().availableGeometry()
                dialog.resize(min(max(dialog.width(), 840), available.width() - 24),
                              min(max(dialog.height(), 640), available.height() - 40))
                self._login_size = dialog.size()
                center = getattr(dialog, '_center_on_owner', None)
                if center is not None:
                    center()
            self.hint.setText('正在打开官网登录页…' if self._embedded_login else
                              f'请在{self.platform_label}官网完成扫码登录，然后关闭专用窗口，监控室会确认登录状态。')
        else:
            self.hint.setText('正在退出登录…')
        worker = self._worker = _AccountOperation(operation, self, embedded=bool(login and self._embedded_login))
        worker.windowReady.connect(self._show_browser)
        worker.stageChanged.connect(self._login_stage)
        worker.finished.connect(self._finished)
        worker.finished.connect(worker.deleteLater)
        self.busyChanged.emit(True)
        worker.start()

    def _login_stage(self, stage):
        if self.sender() is not self._worker or self._cancel_timer.isActive():
            return
        messages = {
            'verifying': '正在向官网确认登录状态…',
            'guest': '官网仍显示访客。请在下方官网确认扫码已经完成，再点「确认登录」。',
            'verify_unavailable': '暂时无法确认账号。已保留本次登录，可以再次点「确认登录」。',
            'native_unavailable': '无法在这里打开官网登录页。请确认本机已安装 Chrome 或 Edge。',
            'timeout': '本次登录等待已超时，请重新打开扫码登录。',
        }
        if stage in messages:
            self._stage = stage
            if stage == 'verifying':
                self.status.setText('正在确认登录')
            self.hint.setText(messages[stage])

    def _show_browser(self, hwnd):
        if self.sender() is not self._worker or self._cancel_timer.isActive():
            return
        if not self.backend.owns_login_window(hwnd):
            return
        self._remove_browser()
        window = QWindow.fromWinId(hwnd)
        if window is None:
            self._stage = 'native_unavailable'
            self.hint.setText('当前窗口无法显示官网登录页。')
            self.cancel_read()
            return
        self._hwnd, self._foreign = hwnd, window
        insets = getattr(self.backend, 'login_window_insets', None)
        if callable(insets):
            from .embedded_login_viewport import EmbeddedLoginViewport
            self._browser = EmbeddedLoginViewport(window, lambda: insets(hwnd), self)
        else:
            self._browser = QWidget.createWindowContainer(window, self)
        self._browser.setFocusPolicy(Qt.StrongFocus)
        self.browser_box.addWidget(self._browser)
        self._browser.show()
        self.confirm.show()
        self.confirm.setEnabled(True)
        self.status.setText('等待扫码确认')
        if self._stage not in ('guest', 'verify_unavailable'):
            self.hint.setText(f'在下方{self.platform_label}官网点击「登录」并扫码，手机确认后点「确认登录」。')

    def _remove_browser(self):
        if self._browser is None:
            return
        if self.backend.owns_login_window(self._hwnd):
            self._foreign.hide()
            self._foreign.setParent(None)
            self._foreign.hide()
        self._browser.hide()
        self.browser_box.removeWidget(self._browser)
        self._browser.deleteLater()
        self._foreign.deleteLater()
        self._browser = self._foreign = self._hwnd = None

    def confirm_login(self):
        if self._worker is not None and self._browser is not None:
            self._remove_browser()
            self.confirm.hide()
            self.status.setText('正在确认登录')
            self.hint.setText('正在向官网确认登录状态…')
            self._worker.confirmation.set()

    def cancel_read(self):
        if self._worker is not None and self._interactive_read:
            self._remove_browser()
            self.confirm.hide()
            self.cancel.setEnabled(False)
            self.hint.setText('正在关闭官网窗口…')
            self.backend.cancel_login()
            # Cancellation can precede the worker establishing the login session.
            self._cancel_timer.start()

    def _finished(self):
        worker, self._worker = self._worker, None
        cancelled = self._cancel_timer.isActive()
        self._cancel_timer.stop()
        self._remove_browser()
        if self._previous_size is not None:
            if self.window().size() == self._login_size:
                self.window().resize(self._previous_size)
            self._previous_size = self._login_size = None
        logged_in = self._interactive_read
        self._interactive_read = False
        self.refresh_status()
        changed = (self.backend.identity_generation != self._generation
                   and self._state == ('verified' if logged_in else 'guest'))
        if changed:
            self.identityChanged.emit()
        if not changed and self._stage in ('timeout', 'native_unavailable'):
            self.hint.setText('本次登录等待已超时，请重新打开扫码登录。' if self._stage == 'timeout'
                              else '无法在这里打开官网登录页。请确认本机已安装 Chrome 或 Edge。')
        elif worker.failed:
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
