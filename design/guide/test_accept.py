"""Windows 原生验收检查。使用独立临时目录，真实账号与直播不参与。"""
from contextlib import ExitStack
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ['DDM_NO_SAVE'] = '1'
runpy.run_path('main.py', run_name='bootstrap')

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from ddm import bili, config, plugins, theme
from ddm.app import MainWindow
from .accept import AcceptanceWindow, HelpButton, HostedGuide


class HostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        theme.apply('dark')

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        path = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch.object(config, 'DATA_ROOT', str(path)))
        stack.enter_context(patch.object(config, 'CONFIG_PATH', str(path / 'config.json')))
        stack.enter_context(patch.object(plugins, 'DEFAULT_PLUGINS_DIR', str(path / 'plugins')))
        stack.enter_context(patch.object(plugins.PluginManager, 'load'))
        for method in ('start_all', 'start_tile', 'refresh_status', 'refresh_stats',
                       'refresh_account', 'sync_danmaku', 'load_room_avatars', 'load_cached_covers',
                       'load_cached_avatars', '_check_startup_update', '_check_startup_plugins'):
            stack.enter_context(patch.object(MainWindow, method))
        self.win = AcceptanceWindow([], [], state={'plugins_enabled': [], 'user_notice_accepted': True,
                                    'settings': {'close_behavior': 'exit', 'auto_update': False}})
        self.win.setAttribute(Qt.WA_DontShowOnScreen)
        self.win.resize(1160, 760)
        self.win.show()
        QTest.qWait(100)
        self.open()

    def open(self):
        with patch.object(HostedGuide, 'show', self.show_hidden):
            self.win.open_guide()
        QTest.qWait(50)
        self.g = self.win.guide

    @staticmethod
    def show_hidden(widget):
        widget.setAttribute(Qt.WA_DontShowOnScreen)
        widget.showNormal()

    def tearDown(self):
        if self.win.guide:
            self.win.guide.close()
        self.win.close()
        self.app.processEvents()

    def click(self, text):
        control = next(b for b in self.g.card.findChildren(QPushButton) if text in b.text())
        QTest.mouseClick(control, Qt.LeftButton)
        self.app.processEvents()

    def test_tutorial_on_real_window(self):
        host, guide = self.win, self.g
        self.assertIs(guide.parentWidget(), host)
        self.assertTrue(guide.stage.transparent)
        self.assertEqual(guide.size(), host.centralWidget().size())
        self.assertEqual(guide.mapToGlobal(QPoint()), host.centralWidget().mapToGlobal(QPoint()))
        self.assertEqual(guide.page, 'welcome')
        prior = host.current_state()
        self.click('跳过设置')
        self.click('开始导览')
        self.assertTrue(host._match_sync_active)
        for key in guide.steps:
            self.assertEqual(guide.page, key)
            s = guide.stage
            s.timer.stop()
            s.seek(3100)
            self.app.processEvents()
            self.assertTrue(s.rect().contains(guide.card.geometry()), key)
            if key == 'functions':
                launcher = host.sidebar.workspace_controls.launcher
                self.assertTrue(s.anchors)
                self.assertEqual(s.r[key].topLeft(), launcher.mapTo(host.centralWidget(), QPoint()))
                self.assertEqual(s.r['popup'].top(), s.r[key].top())
                self.assertFalse(guide.card.geometry().intersects(s.r['popup']))
            self.assertFalse(guide.grab().isNull())
            self.click('完成' if key == 'panel' else '下一步')
        self.assertFalse(host._match_sync_active)
        self.click('开始使用')
        self.assertIsNone(host.guide)
        self.assertEqual(host.current_state()['guide_step'], '')
        for k in ('rooms', 'wall', 'settings'):
            self.assertEqual(host.current_state().get(k), prior.get(k))

    def test_account_choices(self):
        with patch.object(self.win, 'open_login') as login, patch.object(self.win, 'open_import_follows') as choose:
            self.click('快速设置')
            self.click('登录 B 站')
            login.assert_called_once_with('bilibili')
            self.assertEqual(self.g.page, 'login')
            with patch.object(bili, 'SESSION_DATA', 'local-test'):
                self.click('登录 B 站')
                self.assertEqual(self.g.page, 'import')
                choose.assert_not_called()
                self.click('选择关注')
                choose.assert_called_once_with()
                self.assertEqual(self.g.page, 'invite')
            self.click('自己探索')
            self.assertIsNone(self.win.guide)

    def test_settings_resume(self):
        self.g.go('drag')
        QTest.keyClick(self.g, Qt.Key_Escape)
        self.assertEqual(self.win.current_state()['guide_step'], 'drag')
        self.assertFalse(self.win._match_sync_active)
        dialog = self.win._create_settings_dialog()
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        entry = dialog.findChild(HelpButton)
        self.assertEqual(entry.accessibleName(), '使用指南')
        dialog.navigation.set_collapsed(True, animate=False)
        QTimer.singleShot(100, entry.click)
        QTimer.singleShot(1800, dialog, dialog.reject)
        with patch.object(HostedGuide, 'show', self.show_hidden):
            dialog.exec()
            QTest.qWait(180)
        self.assertTrue(entry.isVisibleTo(dialog))
        dialog.deleteLater()
        self.g = self.win.guide
        self.assertIsNotNone(self.g)
        self.click('继续上次')
        self.assertEqual(self.g.page, 'drag')
        self.assertTrue(self.win._match_sync_active)
        self.g.close()
        self.assertFalse(self.win._match_sync_active)

    def test_real_account_and_import_dialogs(self):
        from ddm.account_dialog import AccountPlatformDialog
        from ddm.login import LoginWindow

        rooms = [dict(room_id=str(i), uname=f'离线主播 {i}', live=False, title='', face='')
                 for i in (101, 102)]
        original = AccountPlatformDialog.exec
        shown = []

        def display(dialog):
            dialog.setAttribute(Qt.WA_DontShowOnScreen)
            shown.append(dialog.import_follows)

            def choose():
                page = dialog.page
                if isinstance(page, LoginWindow):
                    page._on_success('offline-test')
                else:
                    listing = page.list
                    rect = listing.visualItemRect(listing.item(1))
                    QTest.mouseClick(listing.viewport(), Qt.LeftButton, pos=rect.center())
                    # 勾选后由关注页的零间隔定时器更新选择计数并启用按钮。
                    QTimer.singleShot(50, page, page.import_button.click)

            QTimer.singleShot(100, dialog, choose)
            QTimer.singleShot(2500, dialog, dialog.reject)
            return original(dialog)

        with ExitStack() as stack:
            stack.callback(bili.set_login_cookies, '', '', '')
            stack.enter_context(patch.object(AccountPlatformDialog, 'exec', display))
            stack.enter_context(patch.object(LoginWindow, 'start_login'))
            stack.enter_context(patch.object(AccountPlatformDialog, '_load_bili',
                                             lambda dialog: dialog._show_rooms(rooms)))
            stack.enter_context(patch.object(self.win, 'load_avatars_for'))
            stack.enter_context(patch('ddm.online_ui.show_result'))
            self.click('快速设置')
            self.click('登录 B 站')
            self.assertEqual(self.g.page, 'import')
            self.assertEqual(self.win.sidebar.rooms(), [])
            self.click('选择关注')
            self.assertEqual(shown, [False, True])
            self.assertEqual(self.g.page, 'invite')
            self.assertEqual(self.win.current_state()['rooms'], ['102'])
            self.click('开始导览')
            self.g.close()
            self.assertEqual(self.win.current_state()['rooms'], ['102'])


def startup_probe(directory):
    # 在全新的子进程跑正式入口，配置、日志和凭据路径全部落在临时目录。
    from ddm import user_notice
    from dev.checks.bootstrap import require_local_network
    root = Path(directory)
    entry = root / 'main.py'
    shutil.copyfile('main.py', entry)
    config.REPO = str(root)
    plugins.DEFAULT_PLUGINS_DIR = str(root / 'plugins_user')
    sys.argv = [str(entry), '--guide-accept']
    os.environ.pop('DDM_NO_SAVE', None)
    sys.addaudithook(lambda event, args: require_local_network(event, args, []))
    phase = 'second' if (root / 'first').exists() else 'first'

    def notice(dialog):
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        QTimer.singleShot(5, dialog.accept)
        return super(user_notice.UserNoticeDialog, dialog).exec()

    def show(host):
        host.setAttribute(Qt.WA_DontShowOnScreen)
        host.show()
        host._startup_update_timer.stop()

        def verify():
            try:
                assert Path(config.CONFIG_PATH) == root / 'work/guide-profile/utils/config.json'
                assert host.state['user_notice_accepted']
                if phase == 'first':
                    assert host.guide.page == 'welcome'
                    host.guide.go('pip')
                    host.guide.close()
                else:
                    assert host.guide is None
                    assert host.state['guide_step'] == 'pip'
                (root / phase).touch()
            finally:
                host._tray.request_exit()

        QTimer.singleShot(250, host, verify)

    with patch.object(user_notice.UserNoticeDialog, 'exec', notice), \
            patch.object(AcceptanceWindow, 'show_initial_maximized', show), \
            patch.object(HostedGuide, 'show', HostTests.show_hidden):
        runpy.run_path(str(entry), run_name='__main__')


class StartupTests(unittest.TestCase):
    def test_two_launches(self):
        with TemporaryDirectory() as temp:
            for phase in ('first', 'second'):
                result = subprocess.run([sys.executable, '-m', 'design.guide.test_accept', '--boot', temp],
                                        capture_output=True, timeout=50)
                self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', 'replace')[-1000:])
                self.assertTrue((Path(temp) / phase).exists())


if __name__ == '__main__':
    if sys.argv[1:2] == ['--boot']:
        startup_probe(sys.argv[2])
    unittest.main(verbosity=2)
