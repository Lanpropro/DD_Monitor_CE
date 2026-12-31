"""离线验证窗口内平台按钮、登录/关注切换、失败重试与取消收尾。"""
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock, patch

from shiboken6 import isValid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DDM_NO_SAVE"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QLabel, QPushButton  # noqa: E402
from ddm import app as app_module, bili, theme  # noqa: E402
from ddm.account_dialog import AccountPlatformDialog  # noqa: E402
from ddm.dialogs import FollowImportDialog  # noqa: E402
from ddm.login import LoginWindow  # noqa: E402
from ddm.platform_login import PlatformFollowDialog  # noqa: E402
from ddm.ui.progress import SettingsProgressBar  # noqa: E402
from dev.selfcheck_platform_follows import ROOMS, wait_for  # noqa: E402


def choose_platform(dialog, kind):
    if dialog.import_follows:
        picker = dialog.import_bar.platform
        assert picker.isEnabled()
        if picker.buttons[kind].isVisible():
            QTest.mouseClick(picker.buttons[kind], Qt.LeftButton)
        else:
            picker.actions[kind].trigger()
    else:
        QTest.mouseClick(dialog.platform_buttons[kind], Qt.LeftButton)


def dispose(app, dialog):
    dialog.reject()
    dialog.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def follows_ready(dialog):
    return isinstance(dialog.page, FollowImportDialog) and not dialog.page.property("loading")


def check_background_bili(app, owner):
    entered, release = threading.Event(), threading.Event()

    def loading(*, read, **kwargs):
        read.update("正在读取 B 站关注，第 20 页", 11)
        entered.set()
        assert release.wait(10)
        return [dict(ROOMS[0], room_id="123", platform="bilibili")]

    youtube_rooms = [dict(ROOMS[1], room_id="youtube:abc", platform="youtube")]
    youtube = SimpleNamespace(kind="youtube", label="YouTube", browser_login_url="about:blank",
                              browser_cookie_domains=("youtube.com",), oauth_provider="youtube",
                              browser_account_info=lambda *_: {"uid": "fixture"},
                              browser_follow_rooms=Mock(return_value=youtube_rooms))
    with patch.object(bili, "follow_rooms", side_effect=loading) as fetch, \
            patch.dict(owner._accounts, youtube={"uid": "fixture"}), \
            patch.dict(owner._platform_login_sessions, youtube={"cookies": ["fixture"]}), \
            patch.object(owner, "_render_account"), \
            patch("ddm.browser_account_worker.AccountBrowser", side_effect=AssertionError("Unexpected login")):
        dialog = AccountPlatformDialog(owner, {"YouTube": youtube}, import_follows=True)
        dialog.show()
        try:
            assert entered.wait(2)
            wait_for(app, lambda: dialog.bili_progress.isVisible())
            loader, progress = dialog._bili_loader, dialog.page
            assert not dialog.import_bar.refresh.isEnabled() and not progress.import_button.isEnabled()
            choose_platform(dialog, "youtube")
            wait_for(app, lambda: dialog.kind == "youtube" and follows_ready(dialog))
            subscriptions = dialog.page
            assert subscriptions.rooms == youtube_rooms and loader.isRunning()
            subscriptions._check_all(True)
            subscriptions.search_edit.setText("offline")
            loader.progress.emit("正在读取 B 站关注，第 21 页", 12)
            choose_platform(dialog, "bilibili")
            assert dialog.page is progress and dialog._bili_loader is loader
            assert dialog.bili_progress.value() == 12 and "第 21 页" in dialog.status.text()
            choose_platform(dialog, "youtube")
            release.set()
            wait_for(app, lambda: dialog._bili_loader is None)
            assert dialog.page is subscriptions and dialog.kind == "youtube"
            assert subscriptions.selected() == youtube_rooms and subscriptions.search_edit.text() == "offline"
            assert dialog.import_bar.refresh.isEnabled() and loader not in owner._platform_info_running
            choose_platform(dialog, "bilibili")
            assert follows_ready(dialog) and dialog.page.rooms[0]["room_id"] == "123"
            fetch.assert_called_once()
            youtube.browser_follow_rooms.assert_called_once()
        finally:
            release.set()
            wait_for(app, lambda: dialog._bili_loader is None)
            dispose(app, dialog)


def check_background_bili_failure(app, owner, provider):
    finish_bili, finish_other = threading.Event(), threading.Event()

    def fail(**kwargs):
        assert finish_bili.wait(10)
        raise RuntimeError("Bilibili failed")

    def other(*_):
        assert finish_other.wait(10)
        return ROOMS

    with patch.object(bili, "follow_rooms", side_effect=fail) as fetch, \
            patch.dict(owner._accounts, douyu={"uid": "fixture"}), \
            patch.object(provider, "follow_rooms", other):
        dialog = AccountPlatformDialog(owner, {"斗鱼": provider}, import_follows=True)
        dialog.show()
        try:
            choose_platform(dialog, "douyu")
            loading, worker = dialog.page, owner._follow_loader
            assert loading.property("loading") and worker is not dialog._bili_loader
            finish_bili.set()
            wait_for(app, lambda: dialog._bili_loader is None)
            assert owner._follow_loader is worker and dialog.page is loading
            assert not dialog.import_bar.platform.isEnabled() and "斗鱼" in loading.header.text()
            finish_other.set()
            wait_for(app, lambda: follows_ready(dialog))
            choose_platform(dialog, "bilibili")
            assert dialog.retry_button.isEnabled() and "Bilibili failed" in dialog.status.text()
            fetch.assert_called_once()
        finally:
            finish_bili.set()
            finish_other.set()
            wait_for(app, lambda: dialog._bili_loader is None and owner._follow_loader is None)
            dispose(app, dialog)


def check_bili_recovery(app, owner):
    from ddm import bili_request_policy as limits
    from ddm.ui.basics import ActionButton
    import json
    from urllib.parse import parse_qs
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

    class Reply(QObject):
        finished = Signal()
        aborted = False

        def send(self, data):
            self.readAll = lambda: json.dumps(data).encode()
            self.finished.emit()

        def abort(self):
            self.aborted = True
            self.finished.emit()

        def error(self):
            return QNetworkReply.NoError

        def attribute(self, key):
            assert key == QNetworkRequest.HttpStatusCodeAttribute
            return 200

    policy = limits.RequestPolicy()
    def response(payload):
        return Mock(status_code=200, headers={}, json=lambda: payload)
    with patch.object(limits, "policy", policy), patch.object(bili, "_UID_CACHE", {"uid": None}), \
            patch.object(bili.requests, "get") as get, \
            patch.object(QNetworkAccessManager, "post", side_effect=lambda *_: Reply()) as post:
        try:
            policy.inspect("streams", payload={"v_voucher": "private"}, url="/room/play")
        except limits.RequestPaused:
            pass
        dialog = AccountPlatformDialog(owner, {}, import_follows=True)
        dialog.show()
        wait_for(app, lambda: dialog._bili_loader is None)
        get.assert_not_called()
        post.assert_not_called()
        assert "网页验证" in dialog.status.text() and "侧栏" not in dialog.status.text()
        assert dialog.import_bar.account.uname == "待验证"
        with patch.dict(owner._accounts, {"bilibili": {"uname": "test"}}):
            dialog._update_platform_labels()
            assert dialog.import_bar.account.uname == "test"
        assert dialog.verify_button.isVisible() and isinstance(dialog.verify_button, ActionButton)
        assert "手动" in dialog.retry_button.text() and not dialog.import_bar.refresh.isEnabled()
        assert not dialog.page.import_button.isEnabled()
        QTest.mouseClick(dialog.verify_button, Qt.LeftButton)
        popup = dialog._verification_dialog
        assert popup.isVisible() and popup.browser.page().profile().isOffTheRecord()
        req, form = post.call_args.args
        assert req.url().toString() == "https://api.bilibili.com/x/gaia-vgate/v1/register"
        assert req.attribute(QNetworkRequest.RedirectPolicyAttribute) == QNetworkRequest.ManualRedirectPolicy
        assert parse_qs(bytes(form).decode())["v_voucher"] == ["private"]
        pending = popup.client._reply
        dialog._open_bili_verification()
        post.assert_called_once()
        popup.reject()
        assert pending.aborted and dialog._verification_dialog is None and dialog.isVisible()
        assert policy.verification_required()
        get.assert_not_called()
        dispose(app, dialog)
        assert policy.verification_required(), "Closing must not resume requests"

        dialog = AccountPlatformDialog(owner, {}, import_follows=True)
        dialog.show()
        wait_for(app, lambda: dialog._bili_loader is None)
        get.side_effect = [response({"code": 0, "data": {"isLogin": True, "mid": 123}}),
                           response({"code": -352, "data": {"v_voucher": "private"}}),
                           response({"code": 0, "data": {"list": [], "total": 0}})]
        read = dialog._bili_read
        QTest.mouseClick(dialog.retry_button, Qt.LeftButton)
        wait_for(app, lambda: dialog._bili_loader is None)
        assert read is not None and dialog._bili_read is read and dialog.bili_progress.isHidden()
        assert get.call_count == 2 and dialog.verify_button.isVisible()
        assert policy.verification_required() and "private" not in dialog.status.text()
        def submit():
            QTest.mouseClick(dialog.verify_button, Qt.LeftButton)
            popup = dialog._verification_dialog
            with patch.object(popup.browser, "setHtml") as page:
                popup.client._reply.send({"code": 0, "data": {"type": "geetest", "token": "server-token",
                                                             "geetest": {"gt": "test", "challenge": "test"}}})
                html = page.call_args.args[0]
                assert "server-token" not in html and "private" not in html and bili.SESSION_DATA not in html
            popup.bridge.ready()
            answer = {"geetest_challenge": "reply", "geetest_validate": "proof", "geetest_seccode": "code"}
            count = post.call_count
            popup.bridge.submit(answer)
            popup.bridge.submit(answer)
            popup.bridge.error()  # A late widget error must not cancel the server confirmation.
            assert post.call_count == count + 1 and popup.client._reply is not None
            req, form = post.call_args.args
            assert req.url().path().endswith("/validate")
            assert parse_qs(bytes(form).decode())["token"] == ["server-token"]
            assert get.call_count == 2 and policy.verification_required()
            return popup

        popup = submit()
        popup.client._reply.send({"code": 0, "data": {"is_valid": 0}})
        assert popup.isVisible() and get.call_count == 2 and policy.verification_required()
        popup.reject()
        popup = submit()
        with patch.object(bili, "SESSION_DATA", "new-session"):
            popup.client._reply.send({"code": 0, "data": {"is_valid": 1, "grisk_id": "stale"}})
        assert popup.isVisible() and get.call_count == 2 and policy.verification_required()
        popup.reject()
        popup = submit()
        with patch.object(bili, "follow_rooms", wraps=bili.follow_rooms) as resumed:
            popup.client._reply.send({"code": 0, "data": {"is_valid": 1, "grisk_id": "verified"}})
            assert dialog._verification_dialog is None and not popup.isVisible()
            wait_for(app, lambda: follows_ready(dialog))
            assert resumed.call_args.kwargs["read"] is read
        assert get.call_count == 3 and not policy.verification_required()
        assert get.call_args.kwargs["params"]["gaia_vtoken"] == "verified"
        assert dialog.page.rooms == [] and dialog.import_bar.refresh.isEnabled()
        dispose(app, dialog)

        get.side_effect = [response({"code": -101})]
        dialog = AccountPlatformDialog(owner, {}, import_follows=True)
        dialog.show()
        wait_for(app, lambda: dialog._bili_loader is None)
        assert dialog.retry_button.text() == "重新登录" and not dialog.verify_button.isVisible()
        assert dialog._bili_read is None and dialog.bili_progress.isHidden()
        assert dialog.import_bar.account.uname == "登录已失效"
        QTest.mouseClick(dialog.retry_button, Qt.LeftButton)
        assert isinstance(dialog.page, LoginWindow)
        with patch.object(bili, "follow_rooms", return_value=[]):
            dialog.page._on_success("test-session")
            wait_for(app, lambda: follows_ready(dialog))
        dispose(app, dialog)

        get.side_effect = [response({"code": -352})]
        dialog = AccountPlatformDialog(owner, {}, import_follows=True)
        dialog.show()
        wait_for(app, lambda: dialog._bili_loader is None)
        assert "限制请求" in dialog.status.text() and not dialog.verify_button.isVisible()
        assert dialog.retry_button.text() == "重新读取" and not policy.verification_required()
        QTest.mouseClick(dialog.retry_button, Qt.LeftButton)
        wait_for(app, lambda: dialog._bili_loader is None)
        assert "限制请求" in dialog.status.text()
        dispose(app, dialog)


def main():
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(theme.qss())
    account = {"uid": "123", "uname": "test", "face": ""}
    provider = SimpleNamespace(kind="douyu", label="斗鱼", follow_cookie_domain="douyu.com",
        follow_login_url="about:blank", account_login_url="about:blank#login",
        account_info=lambda _s, _c: account, follow_rooms=lambda _s, _c: ROOMS)
    with patch.object(app_module.QTimer, "singleShot"):
        owner = app_module.MainWindow([], [], state={"plugins_enabled": [], "settings": {"close_behavior": "exit"}})
    owner._startup_update_timer.stop()  # Installed plugin catalogs must not trigger network checks.
    owner.plugins.platforms["douyu"] = provider
    owner.show()
    try:
        def offline_qr(page):
            page._thread = None
            page.qr_label.setText("offline QR")
        with patch.object(LoginWindow, "start_login", offline_qr), \
                patch.object(QInputDialog, "getItem", side_effect=AssertionError("Standalone picker")), \
                patch.object(owner, "_on_login", side_effect=bili.set_sessdata):
            bili.set_sessdata("")
            dialog = AccountPlatformDialog(owner, {"斗鱼": provider})
            dialog.show()
            app.processEvents()
            first = dialog.page
            thread = Mock(isRunning=Mock(return_value=True))
            first._thread = thread
            choose_platform(dialog, "douyu")
            assert isinstance(dialog.page, PlatformFollowDialog)
            thread.cancel.assert_called_once()
            assert dialog.page.parentWidget() is dialog.pages and not dialog.page.isWindow()
            assert dialog.page._owner is owner and dialog.page.browser.zoomFactor() == .8
            assert len([w for w in app.topLevelWidgets() if w.isVisible() and w is not owner]) == 1
            choose_platform(dialog, "bilibili")
            assert isinstance(dialog.page, LoginWindow) and dialog.isVisible()
            dialog.page._on_success("test-session")
            assert dialog.result() == QDialog.Accepted and not dialog.isVisible()
            dispose(app, dialog)

            # 第三方登录成功直接关闭；导入关注则在同一窗口进入勾选列表。
            dialog = AccountPlatformDialog(owner, {"斗鱼": provider}, platform_kind="douyu")
            dialog.show()
            dialog.page._read()
            wait_for(app, lambda: not dialog.isVisible())
            assert dialog.result() == QDialog.Accepted and not dialog.rooms
            assert all(owner._accounts["douyu"][key] == value for key, value in account.items())
            dispose(app, dialog)

            # 已登录平台只展示身份，不再次创建二维码或浏览器登录页。
            with patch.object(LoginWindow, "start_login") as qr, \
                    patch("ddm.platform_login.PlatformFollowDialog", side_effect=AssertionError("Login reopened")):
                dialog = AccountPlatformDialog(owner, {"斗鱼": provider})
                dialog.show()
                assert "此平台已登录" in [label.text() for label in dialog.page.findChildren(QLabel)]
                dialog.select_platform("douyu")
                from ddm.widgets import AccountRow
                assert dialog.page.findChild(AccountRow).uid == "123"
                dialog.select_platform("bilibili")
                qr.assert_not_called()
                dispose(app, dialog)

            # 此段覆盖未登录的平台由用户手动读取的入口。
            owner._clear_platform_account("douyu")
            dialog = AccountPlatformDialog(owner, {"斗鱼": provider}, import_follows=True,
                                           platform_kind="douyu")
            dialog.show()
            dialog.page._read()
            assert not dialog.import_bar.platform.isEnabled()
            wait_for(app, lambda: follows_ready(dialog))
            assert dialog.isVisible() and dialog.page.rooms == ROOMS
            assert dialog.import_bar.platform.isEnabled()
            dialog.page._check_all(True)
            dialog.page.accept()
            assert dialog.rooms == ROOMS and dialog.result() == QDialog.Accepted
            dispose(app, dialog)
            owner._clear_platform_account("douyu")

            # 成功读取后切回直接恢复列表，各平台的勾选、搜索和文件夹分别保留。
            bili.set_sessdata("")
            bili_rooms = [dict(ROOMS[0], room_id="123")]
            folders = [{"id": "games", "name": "赛事", "type": "normal"}]
            with patch.object(bili, "follow_rooms", return_value=bili_rooms) as bili_read, \
                    patch.object(provider, "follow_rooms", return_value=ROOMS) as douyu_read, \
                    patch.object(owner.sidebar, "folder_state", return_value=folders):
                dialog = AccountPlatformDialog(owner, {"斗鱼": provider}, import_follows=True)
                dialog.show()
                dialog.page._on_success("test-session")
                wait_for(app, lambda: follows_ready(dialog))
                bili_page = dialog.page
                bili_page._check_all(True)
                bili_page.search_edit.setText("live")
                choose_platform(dialog, "douyu")
                assert isinstance(dialog.page, PlatformFollowDialog) and not dialog.rooms
                dialog.page._read()
                wait_for(app, lambda: follows_ready(dialog))
                assert dialog.page.selected() == []
                douyu_page = dialog.page
                douyu_page.list.item(1).setCheckState(Qt.Checked)
                douyu_page.search_edit.setText("offline")
                next(a for a in douyu_page.folder_button.menu().actions()
                     if a.data() == "games").trigger()
                completed = Mock()
                dialog.finished.connect(completed)
                browser = dialog._platform_pages["douyu"].browser
                with patch.object(browser, "load") as browser_load:
                    for _ in range(4):
                        choose_platform(dialog, "bilibili")
                        assert dialog.page is bili_page and not douyu_page.isVisible()
                        assert dialog.page.selected() == bili_rooms
                        assert dialog.page.search_edit.text() == "live" and dialog.page.folder_id == ""
                        choose_platform(dialog, "douyu")
                        assert dialog.page is douyu_page and not bili_page.isVisible()
                        assert dialog.page.selected() == [ROOMS[1]]
                        assert dialog.page.search_edit.text() == "offline"
                        assert dialog.page.folder_id == "games" and dialog.pages.count() == 1
                    browser_load.assert_not_called()
                bili_read.assert_called_once()
                douyu_read.assert_called_once()
                completed.assert_not_called()
                douyu_page.accept()
                assert dialog.rooms == [ROOMS[1]] and dialog.folder_id == "games"
                assert dialog.result() == QDialog.Accepted
                completed.assert_called_once_with(QDialog.Accepted)
                dispose(app, dialog)
                assert not isValid(bili_page) and not isValid(douyu_page)

            check_bili_recovery(app, owner)
            check_background_bili(app, owner)
            check_background_bili_failure(app, owner, provider)

            results = [RuntimeError("test failure"), [], [], RuntimeError("interrupted"), []]
            with patch.object(bili, "follow_rooms", side_effect=results) as fetch:
                dialog = AccountPlatformDialog(owner, {"斗鱼": provider}, import_follows=True)
                dialog.show()
                wait_for(app, lambda: dialog._bili_loader is None)
                assert "test failure" in dialog.status.text() and dialog.retry_button.isEnabled()
                assert dialog.retry_button.isVisible() and not dialog.page.import_button.isEnabled()
                assert dialog.retry_button.width() < dialog.page.width() // 2
                assert "bilibili" not in dialog._follow_pages
                read = fetch.call_args.kwargs["read"]
                QTest.mouseClick(dialog.retry_button, Qt.LeftButton)
                wait_for(app, lambda: follows_ready(dialog))
                assert read is not None and fetch.call_args.kwargs["read"] is read
                QTest.mouseClick(dialog.import_bar.refresh, Qt.LeftButton)
                wait_for(app, lambda: follows_ready(dialog))
                assert fetch.call_count == 3 and fetch.call_args.kwargs["read"] is not read
                assert dialog.page.rooms == []
                empty_bili = dialog.page
                with patch.object(provider, "follow_rooms", return_value=[]) as douyu_read:
                    choose_platform(dialog, "douyu")
                    wait_for(app, lambda: follows_ready(dialog))
                    empty_douyu = dialog.page
                    assert empty_douyu.rooms == []
                    choose_platform(dialog, "bilibili")
                    assert dialog.page is empty_bili
                    QTest.mouseClick(dialog.import_bar.refresh, Qt.LeftButton)
                    wait_for(app, lambda: dialog._bili_loader is None)
                    interrupted = dialog._bili_read
                    assert interrupted is not None and "interrupted" in dialog.status.text()
                    choose_platform(dialog, "douyu")
                    assert dialog.page is empty_douyu and dialog._bili_read is None
                    choose_platform(dialog, "bilibili")
                    wait_for(app, lambda: follows_ready(dialog))
                    assert fetch.call_args.kwargs["read"] is not interrupted
                    douyu_read.assert_called_once()
                dispose(app, dialog)

            # 取消正在读取的斗鱼请求：待线程退出后关闭，无迟到结果导入。
            entered, release = threading.Event(), threading.Event()
            def blocked(_session, _cancelled):
                entered.set()
                assert release.wait(5)
                return ROOMS
            with patch.object(provider, "follow_rooms", blocked):
                owner._clear_platform_account("douyu")
                dialog = AccountPlatformDialog(owner, {"斗鱼": provider}, import_follows=True,
                                               platform_kind="douyu")
                dialog.show()
                page = dialog.page
                page._read()
                assert entered.wait(2)
                dialog.reject()
                assert dialog.isVisible() and page._worker.isRunning()
                release.set()
                wait_for(app, lambda: not dialog.isVisible())
                assert page._worker is None and not dialog.rooms
                assert dialog.result() == QDialog.Rejected
                dispose(app, dialog)

            # 加载页使用列表页的按钮行；读取完成前后按钮位置、大小和窗口尺寸一致。
            entered, release = threading.Event(), threading.Event()
            def loading_bili(**kwargs):
                entered.set()
                assert release.wait(5)
                return ROOMS
            with patch.object(bili, "follow_rooms", loading_bili):
                dialog = AccountPlatformDialog(owner, {"斗鱼": provider}, import_follows=True)
                dialog.show()
                assert entered.wait(2)
                app.processEvents()
                page = dialog.page
                assert isinstance(page, FollowImportDialog) and page.property("loading")
                assert not page.import_button.isEnabled()
                assert all(not b.isEnabled() for b in page.filter_buttons)
                assert not dialog.retry_button.isVisible()
                assert dialog.status.isVisible() and "加载" in dialog.status.text()
                assert isinstance(dialog.bili_progress, SettingsProgressBar) and dialog.bili_progress.isHidden()
                dialog._bili_loader.progress.emit("正在读取 B 站关注，第 24 页", 38)
                assert "第 24 页" in dialog.status.text()
                assert dialog.bili_progress.isVisible() and dialog.bili_progress.value() == 38
                dialog._bili_loader.progress.emit("等待 5 秒后继续", -1)
                assert "5 秒" in dialog.status.text() and dialog.bili_progress.isHidden()
                cancel = next(b for b in page.findChildren(QPushButton) if b.text() == "取消")
                loading_size = dialog.size()
                cancel_rect = cancel.geometry()
                import_rect = page.import_button.geometry()
                list_rect = page.list.geometry()
                assert cancel.isEnabled() and cancel.objectName() == "IconButton"
                assert abs(cancel_rect.center().y() - import_rect.center().y()) <= 1
                assert cancel_rect.right() < import_rect.left()
                release.set()
                wait_for(app, lambda: follows_ready(dialog))
                app.processEvents()
                page = dialog.page
                cancel = next(b for b in page.findChildren(QPushButton) if b.text() == "取消")
                assert dialog.size() == loading_size and page.list.geometry() == list_rect
                assert cancel.geometry() == cancel_rect and page.import_button.geometry() == import_rect
                assert not page.import_button.isEnabled() and all(b.isEnabled() for b in page.filter_buttons)
                dispose(app, dialog)

            # 独立预览只使用隔离目录及模拟登录，不写入账号或主播资料。
            import tempfile
            from tools.diagnostics import follow_preview
            with tempfile.TemporaryDirectory() as tmp, \
                    patch.dict(os.environ, TEMP=str(ROOT / "work/preview-temp")), \
                    patch.object(follow_preview, "login", return_value=""), \
                    patch.object(bili, "my_uid", return_value=55), \
                    patch.object(bili.requests, "get", side_effect=[
                        Mock(status_code=200, headers={}, json=lambda: dict(code=0, data=dict(
                            list=[dict(mid=87654321, uname="PRIVATE")], total=1))),
                        Mock(status_code=412, headers={"Content-Type": "text/html"}, json=lambda: {})]) as request, \
                    patch.object(bili, "SESSION_DATA", "test-session"), \
                    patch.object(bili, "BILI_JCT", ""), patch.object(bili, "_UID_CACHE", {"uid": None}):
                from ddm import bili_request_policy as limits
                with patch.object(limits, "policy", limits.RequestPolicy()):
                    preview = follow_preview.Preview(Path(tmp))
                    preview.show()
                    wait_for(app, lambda: preview.exit.text() == "关闭")
                    assert request.call_count == 2 and preview.list.count() == 1
                    assert "待识别" in preview.list.item(0).text()
                    report, = Path(tmp).glob("DDM-Follow-GET-*.txt")
                    text = report.read_text(encoding="utf-8-sig")
                    assert "HTTP 412" in text and "HTML" in text and "未完成查询 1" in text
                    assert all(x not in text for x in ("PRIVATE", "87654321", "test-session", tmp))
                    preview.close()
                    preview.deleteLater()

            # 批量 412 后同页识别勾选项，暂停后仍可仅保存选择。
            from ddm import bili_request_policy as limits
            from ddm.bili_follow_cache import FollowCache
            def reply(data, status=200):
                return Mock(status_code=status, headers={"Retry-After": "1"},
                            json=lambda: {"code": 0, "data": data})
            follows = reply(dict(list=[dict(mid=87654321, uname="未完成主播")], total=1))
            cache = FollowCache()
            with patch.object(bili, "my_uid", return_value=55), patch.object(FollowCache, "for_user", return_value=cache), \
                    patch.object(limits, "policy", limits.RequestPolicy()), \
                    patch.object(bili.requests, "get", side_effect=[follows, reply({}, 412)]) as request:
                dialog = AccountPlatformDialog(owner, {}, import_follows=True)
                dialog.show()
                wait_for(app, lambda: follows_ready(dialog))
                assert dialog.page.rooms[0]["room_id"] == ""
                dialog.page._check_all(True)
                assert not dialog.page.import_button.isEnabled()
                dialog.page.bili_lookup.toggle.click()
                assert dialog.page.import_button.text() == "保存待识别"
                dialog.page.import_button.click()
                assert dialog.pending_count == 1 and not dialog.rooms and cache.pending == {87654321: ""}
                assert request.call_count == 2
                dispose(app, dialog)
            several = reply(dict(list=[dict(mid=mid, uname=f"主播{mid}") for mid in (11, 22, 33)], total=3))
            resolved = reply(dict(roomStatus=1, roomid=87654322, liveStatus=1))
            with patch.object(bili, "my_uid", return_value=55), \
                    patch.object(limits, "policy", limits.RequestPolicy()), \
                    patch.object(bili.requests, "get", side_effect=[
                        several, reply({}, 412), resolved, reply(dict(roomStatus=0))]) as request:
                dialog = AccountPlatformDialog(owner, {}, import_follows=True)
                dialog.show()
                wait_for(app, lambda: follows_ready(dialog))
                page = dialog.page
                page._check_all(True)
                page.search_edit.setText("主播11")
                page._check_all(False)
                page.search_edit.setText("主播22")
                page._check_all(True)
                page.folder_id = "keep"
                QTest.qWait(350)
                assert request.call_count == 2
                wait_for(app, lambda: page.rooms[1]["room_id"])
                assert dialog.page is page and page.folder_id == "keep" and page.search_edit.text() == "主播22"
                assert page.bili_read.cache.rooms[22][0] == "87654322"
                assert request.call_args.args[0].endswith("getRoomInfoOld")
                assert request.call_args.kwargs["params"] == {"mid": 22}
                assert "cookies" not in request.call_args.kwargs
                QTest.qWait(450)
                assert bili._faces_by_room([902100004]) == {}
                assert request.call_count == 3
                wait_for(app, lambda: page.rooms[2].get("no_live_room"))
                assert request.call_args.kwargs["params"] == {"mid": 33}
                assert [row["uid"] for row in page.selected()] == [22]
                assert not bili._FOLLOW_SELECTION_WAITING.is_set()
                page._check_all(False)
                page._check_all(True)
                assert page.import_button.isEnabled() and request.call_count == 4
                page.import_button.click()
                assert [row["room_id"] for row in dialog.rooms] == ["87654322"]
                dispose(app, dialog)

            # No selection never probes. A second denial stops the entire queue.
            with patch.object(bili, "my_uid", return_value=55), \
                    patch.object(limits, "policy", limits.RequestPolicy()), \
                    patch.object(bili.requests, "get", side_effect=[several, reply({}, 412), reply({}, 429)]) as request:
                dialog = AccountPlatformDialog(owner, {}, import_follows=True)
                dialog.show()
                wait_for(app, lambda: follows_ready(dialog))
                page = dialog.page
                QTest.qWait(1350)
                assert request.call_count == 2
                page._check_all(True)
                wait_for(app, lambda: page.bili_lookup.paused)
                assert not page.bili_lookup.timer.isActive() and page.import_button.isEnabled()
                assert not page.bili_read.cache.rooms and request.call_count == 3
                dispose(app, dialog)

            # Do not apply a late reply or schedule the rest after closing the import.
            sent, unblock = threading.Event(), threading.Event()
            def held_lookup(url, **kwargs):
                if url.endswith("followings"):
                    return several
                if url.endswith("get_status_info_by_uids"):
                    return reply({}, 412)
                sent.set()
                assert unblock.wait(5)
                return resolved
            with patch.object(bili, "my_uid", return_value=55), \
                    patch.object(limits, "policy", limits.RequestPolicy()), \
                    patch.object(bili.requests, "get", side_effect=held_lookup) as request:
                dialog = AccountPlatformDialog(owner, {}, import_follows=True)
                dialog.show()
                wait_for(app, lambda: follows_ready(dialog))
                page = dialog.page
                page._check_all(True)
                wait_for(app, sent.is_set)
                worker = page.bili_lookup.worker
                cache = page.bili_read.cache
                dispose(app, dialog)
                unblock.set()
                wait_for(app, lambda: worker not in owner._platform_info_running)
                assert not cache.rooms and request.call_count == 3
                assert not bili._FOLLOW_SELECTION_WAITING.is_set()

            with patch.object(bili, "my_uid", return_value=55), \
                    patch.object(limits, "policy", limits.RequestPolicy()), \
                    patch.object(bili.requests, "get", side_effect=[several, reply({}, 412)]) as request:
                dialog = AccountPlatformDialog(owner, {}, import_follows=True)
                dialog.show()
                wait_for(app, lambda: follows_ready(dialog))
                page = dialog.page
                page._check_all(True)
                with patch.object(bili, "_LOGIN_REVISION", bili._LOGIN_REVISION + 1):
                    wait_for(app, lambda: "账号已切换" in page.bili_lookup.notice.text())
                    assert request.call_count == 2 and not page.import_button.isEnabled()
                    assert not bili._FOLLOW_SELECTION_WAITING.is_set()
                    dispose(app, dialog)

            # B 站旧请求返回时不能替换已关闭窗口或导入列表。
            entered, release = threading.Event(), threading.Event()
            def blocked_bili(*, read, **kwargs):
                read.update("等待 3 秒后继续", 52)
                entered.set()
                assert release.wait(5)
                return ROOMS
            with patch.object(bili, "follow_rooms", blocked_bili):
                dialog = AccountPlatformDialog(owner, {"斗鱼": provider}, import_follows=True)
                dialog.show()
                assert entered.wait(2)
                try:
                    worker = dialog._bili_loader
                    wait_for(app, lambda: dialog.bili_progress.isVisible())
                    assert dialog.bili_progress.value() == 52 and "3 秒" in dialog.status.text()
                    choose_platform(dialog, "legacy_config")
                    assert dialog.kind == "legacy_config" and not worker.isInterruptionRequested()
                    dialog.reject()
                    assert not dialog.isVisible() and worker.isInterruptionRequested()
                    assert dialog._bili_read is None
                    worker.progress.emit("迟到的进度", 99)
                    assert "迟到" not in dialog.status.text()
                finally:
                    release.set()
                wait_for(app, lambda: dialog._bili_loader is None)
                assert not dialog.rooms and dialog.result() == QDialog.Rejected
                dispose(app, dialog)

            # 真实宿主模态入口直接打开带按钮的窗口，勾选后只添加一次。
            def confirm_import():
                dialog = next(w for w in app.topLevelWidgets()
                              if isinstance(w, AccountPlatformDialog) and w.isVisible())
                if not follows_ready(dialog):
                    QTimer.singleShot(10, confirm_import)
                    return
                assert dialog.import_bar.platform.isVisible()
                dialog.page._check_all(True)
                if dialog.page.selected():
                    assert dialog.page.import_button.isEnabled()
                    dialog.page.accept()
                else:
                    assert not dialog.page.import_button.isEnabled()
                    dialog.reject()
            with patch.object(bili, "follow_rooms", return_value=ROOMS), \
                    patch.object(owner, "load_avatars_for"), patch.object(owner, "_refresh_meta"):
                for _ in range(2):
                    QTimer.singleShot(0, confirm_import)
                    owner.open_import_follows()
                    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                assert len(owner.sidebar.rooms()) == 2
                assert not any(tile.room.get("room_id") for tile in owner.wall.tiles)
    finally:
        bili.set_sessdata("")
        owner.close()
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    print("PASS: inline platforms, cached lists/selections/search/folders, no duplicate read/import, empty lists, retry and cancel")


if __name__ == "__main__":
    main()
