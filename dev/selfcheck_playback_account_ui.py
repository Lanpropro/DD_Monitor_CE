"""在隔离界面验证官网播放账号的入口、异步取消和身份切换。"""
import os
from pathlib import Path
import sys
from threading import Event, get_ident
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton
from ddm import app as app_module, bili, theme
from ddm.account_dialog import AccountPlatformDialog
from ddm.plugin_types import Platform, PluginContext
from ddm.settings_plugins import PluginSettingsPage
from dev.selfcheck_account_dialog import dispose
from dev.selfcheck_platform_follows import wait_for


class FixtureAccount:
    def __init__(self):
        self.state = 'guest'
        self.identity_generation = 0
        self.started = Event()
        self.proceed = Event()
        self.cancelled = Event()
        self.ui_thread = get_ident()
        self.fail = False
        self.fail_cleanup = False

    def status(self):
        return self.state

    def begin_login(self):
        assert get_ident() != self.ui_thread
        self.started.set()
        assert self.proceed.wait(3)
        if self.fail:
            raise RuntimeError('private-url-placeholder')
        if not self.cancelled.is_set():
            self.state = 'verified'
            self.identity_generation += 1
            if self.fail_cleanup:
                raise OSError('fixture cleanup')

    def cancel_login(self):
        self.cancelled.set()
        self.proceed.set()

    def logout(self):
        assert get_ident() != self.ui_thread
        self.state = 'guest'
        self.identity_generation += 1
        if self.fail_cleanup:
            raise OSError('fixture cleanup')


def check(app, owner):
    p = Platform()
    p.kind, p.label, p.playback_account = 'playback_fixture', '播放测试', FixtureAccount()
    b = p.playback_account
    context = PluginContext(owner.plugins, 'fixture')
    context.register_platform(p)
    assert p.label in owner._account_platforms() and p.label not in owner._follow_platforms()
    visited = []
    def select_in_login_window(dlg):
        dlg.show()
        app.processEvents()
        picker = dlg.account_bar.platform
        if picker.buttons[p.kind].isVisible():
            QTest.mouseClick(picker.buttons[p.kind], Qt.LeftButton)
        else:
            picker.actions[p.kind].trigger()
        visited.append((dlg.kind, dlg.page.backend, dlg.page.parentWidget() is dlg.pages))
        return QDialog.Rejected
    with patch('ddm.login.LoginWindow.start_login', autospec=True), \
            patch.object(AccountPlatformDialog, 'exec', select_in_login_window):
        QTest.mouseClick(owner.sidebar.account_row, Qt.LeftButton)
    assert visited == [(p.kind, b, True)] and not b.started.is_set()
    with patch.dict(os.environ, {'DDM_NO_SAVE': '0'}), patch('ddm.account_store.AccountStore') as store:
        owner._restore_platform_accounts()
        assert p.kind not in [call.args[0] for call in store.call_args_list]
    providers = owner._account_dialog_platforms()
    other = Platform()
    other.kind, other.label, other.account_login_notice = 'other', '其他', '平台说明'
    providers[other.label] = other
    dialog = AccountPlatformDialog(owner, providers, platform_kind=p.kind)
    dialog.show()
    app.processEvents()
    page = dialog.page
    assert page.login.isVisible() and page.refresh.isVisible() and page.logout.isHidden()
    assert page.status.text() == '访客' and not b.started.is_set()
    assert '关闭专用窗口' in page.hint.text()
    for width in (390, 524):
        dialog.resize(width, dialog.height())
        app.processEvents()
        for button in (page.login, page.refresh):
            assert page.rect().contains(button.geometry()), (page.size(), button.geometry())
    for state, text in [('saved', '待官网确认'), ('expired', '已失效')]:
        b.state = state
        page.refresh.click()
        assert text in page.status.text() and page.logout.isVisible()
        assert not dialog.platform_buttons[p.kind].property('loggedIn')
        assert p.label in owner._login_choices() and p.kind not in owner._accounts
    with patch.object(owner.stream_playback, 'platform_account_changed', create=True) as reloaded, \
            patch.object(owner.plugins, 'emit') as emitted:
        page.login.click()
        wait_for(app, b.started.is_set)
        assert page.cancel.isVisible()
        assert '关闭专用窗口' in page.hint.text()
        b.proceed.set()
        wait_for(app, lambda: page._worker is None)
        assert page.status.text() == '已登录' and page.login.text() == '更换账号'
        assert dialog.platform_buttons[p.kind].property('loggedIn')
        assert p.kind not in owner._accounts and p.label not in owner._login_choices()
        info = dict(owner.sidebar.logged_accounts)[p.kind]
        assert 'uid' not in info and '已登录' in info['uname']
        reloaded.assert_called_once_with(p.kind)
        emitted.assert_any_call('account.playback_session_changed', platform=p.kind)
        # 同一已登录标签下实际换号，仍须重开播放。
        b.fail_cleanup = True
        page.login.click()
        wait_for(app, lambda: page._worker is None)
        assert reloaded.call_count == 2
        assert '旧会话清理未完成' in page.hint.text()
        b.fail_cleanup = False
        b.fail = True
        page.login.click()
        wait_for(app, lambda: page._worker is None)
        assert page.hint.text() == '账号操作未完成，请重试。' and reloaded.call_count == 2
        b.fail = False
        b.proceed.clear()
        b.started.clear()
        page.login.click()
        wait_for(app, b.started.is_set)
        dialog.select_platform('other')
        wait_for(app, lambda: dialog.kind == 'other')
        assert b.cancelled.is_set() and reloaded.call_count == 2
        dialog.select_platform(p.kind)
        b.started.clear()
        b.proceed.clear()
        page.login.click()
        dialog.reject()
        wait_for(app, lambda: page._worker is None and not dialog.isVisible())
        assert reloaded.call_count == 2 and b.state == 'verified'
        dispose(app, dialog)

        def exec_logout(dlg):
            wait_for(app, lambda: b.state == 'guest' and dlg.page._worker is None)
            assert '旧会话清理未完成' in dlg.page.hint.text()
            return QDialog.Rejected
        b.fail_cleanup = True
        with patch.object(AccountPlatformDialog, 'exec', exec_logout), \
                patch('ddm.platform_login.clear_platform_login') as clear:
            owner.logout(p.kind)
            clear.assert_not_called()
        assert reloaded.call_count == 3 and p.kind not in dict(owner.sidebar.logged_accounts)

    item = dict(id='fixture', description='', name='插件', version='1', status='已加载',
                reason='', enabled=True, icon_png='')
    with patch.object(owner.plugins, 'catalog', return_value=[item]), \
            patch.object(owner.plugins, 'plugins', [SimpleNamespace(context=context)]):
        page = PluginSettingsPage(owner.plugins)
        button, = [b for b in page.findChildren(QPushButton) if b.text() == '播放测试账号设置']
        pending = []
        page.accountSettingsRequested.connect(pending.append)
        with patch.object(owner, 'open_login') as opened:
            button.click()
            opened.assert_not_called()
            pending[0]()
            wait_for(app, lambda: opened.called)
            opened.assert_called_once_with(p.kind, reauthenticate=False)
            assert context.open_platform_account('missing') is False
        page.deleteLater()


def check_embedded(app, owner):
    from PySide6.QtGui import QWindow
    from ddm import playback_account_ui

    class EmbeddedAccount(FixtureAccount):
        def owns_login_window(self, hwnd):
            return hwnd in (11, 12)

        def login_window_insets(self, hwnd):
            return (6, 30, 6, 6) if self.owns_login_window(hwnd) else None

        def begin_embedded_login(self, window, confirm, status):
            window(1234)  # A stale callback must never embed a different window.
            window(11)
            assert confirm.wait(4)
            status('verifying')
            confirm.clear()
            status('verify_unavailable')
            window(12)
            assert confirm.wait(4)
            self.state = 'verified'
            self.identity_generation += 1

    backend = EmbeddedAccount()
    provider = SimpleNamespace(kind='fixture', label='测试', playback_account=backend)
    page = playback_account_ui.PlaybackAccountPage(provider, owner)
    changed = []
    page.identityChanged.connect(lambda: changed.append(backend.status()))
    page.show()
    app.processEvents()
    with patch.object(playback_account_ui, 'QWindow') as native:
        native.fromWinId.side_effect = lambda _hwnd: QWindow()
        page.login.click()
        wait_for(app, lambda: page.confirm.isVisible())
        assert page._hwnd == 11 and page.cancel.isVisible() and page.status.text() == '等待扫码确认'
        viewport = page._browser
        wait_for(app, lambda: viewport._container.y() < 0)
        from math import ceil
        top = ceil(30 / viewport.devicePixelRatioF())
        side = ceil(6 / viewport.devicePixelRatioF())
        def check_frame():
            frame = viewport._container.geometry()
            assert (frame.x(), frame.y()) == (-side, -top)
            assert (frame.width(), frame.height()) == (viewport.width() + side * 2,
                                                       viewport.height() + top + side)
        check_frame()
        page.resize(730, 460)
        app.processEvents()
        check_frame()
        page.confirm.click()
        assert page.status.text() == '正在确认登录'
        wait_for(app, lambda: page._hwnd == 12)
        assert '已保留本次登录' in page.hint.text() and backend.state == 'guest'
        page.confirm.click()
        wait_for(app, lambda: page._worker is None)
        assert [c.args[0] for c in native.fromWinId.call_args_list] == [11, 12]
        assert page._browser is None and page.confirm.isHidden()
        assert changed == ['verified'] and page.status.text() == '已登录'
    page.close()
    page.deleteLater()
    app.processEvents()


def check_tencent_account_row(app, owner):
    from threading import Thread
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtGui import QIcon
    from ddm.follow_import_ui import ImportPlatformTabs

    class Account(QObject):
        displayChanged = Signal()
        info = {}

        def status(self):
            return 'verified' if self.info else 'saved'

        def display_account(self):
            return self.info.copy()

    account = Account()
    p = Platform()
    p.kind, p.label, p.playback_account = 'tencent_video', '腾讯视频', account
    tabs = ImportPlatformTabs([(p.kind, p.label)])
    expected = QIcon(str(ROOT / 'assets/platforms/tencent_video.ico'))
    assert len(expected.availableSizes()) >= 4
    assert tabs.buttons[p.kind].icon().pixmap(18).toImage() == expected.pixmap(18).toImage()
    for size in expected.availableSizes():
        mark = expected.pixmap(size).toImage()
        assert mark.pixelColor(0, 0).alpha() == mark.pixelColor(mark.width()-1, mark.height()-1).alpha() == 0
        assert mark.pixelColor(mark.width()*2//5, mark.height()//2).getRgb() == (255, 255, 255, 255)
    with (patch.object(owner, '_account_platforms', return_value={p.label:p}),
          patch.object(owner.stream_playback, 'platform_account_changed') as restarted):
        owner._render_account()
        account.info = {'uid': '12345', 'uname': '测试昵称'}
        worker = Thread(target=account.displayChanged.emit)
        worker.start()
        worker.join()
        row = owner.sidebar.account_row
        wait_for(app, lambda: row.uid == '12345')
        assert row.uname == '测试昵称' and '12345' in row.toolTip() and not row.account_id.isHidden()
        assert row.platform_badge.pixmap().toImage() == expected.pixmap(12).toImage()
        assert row.avatar._source is not None
        account.info = {}
        account.displayChanged.emit()
        wait_for(app, lambda: not row.uid)
        restarted.assert_not_called()
    tabs.deleteLater()


if __name__ == '__main__':
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(theme.qss())
    bili.set_sessdata('')
    with patch.object(app_module.QTimer, 'singleShot'):
        owner = app_module.MainWindow([], [], state={'plugins_enabled': []})
    try:
        check(app, owner)
        check_embedded(app, owner)
        check_tencent_account_row(app, owner)
    finally:
        owner.close()
        app.processEvents()
    print('PASS: playback account states, login, switch, cancel, logout and installed-plugin account entry')
