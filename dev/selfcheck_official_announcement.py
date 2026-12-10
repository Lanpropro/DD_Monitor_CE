"""Startup announcements use one background request and one notification per ID."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Event, Thread, Timer
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt, QTimer, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from ddm import motion, official_announcement as bulletin, theme
from ddm.app_notices import AppNotices
from ddm.notification_center import NotificationButton
from ddm.ui import NavigationButton


ANNOUNCEMENT = {"id": "notice-1", "title": "频道维护", "body": "维护将在周末进行。\n<em>按原文显示</em>",
                "link": "https://github.com/Lanpropro/DD_Monitor_CE"}


def check_parsing():
    def parse(item):
        return bulletin.parse_announcement(json.dumps(item).encode("utf-8"))

    key, title, body, url = parse(ANNOUNCEMENT)
    assert (key, title, body) == tuple(ANNOUNCEMENT[name] for name in ("id", "title", "body"))
    assert url == QUrl(ANNOUNCEMENT["link"])
    assert parse(dict(ANNOUNCEMENT, link=""))[-1].isEmpty()
    for invalid in (None, [], {}, dict(ANNOUNCEMENT, id="非法"), dict(ANNOUNCEMENT, title="<html>" * 30),
                    dict(ANNOUNCEMENT, link="file:///C:/test"), dict(ANNOUNCEMENT, link="https://name@host/")):
        assert parse(invalid) is None, invalid
    assert bulletin.parse_announcement(b'{"broken"') is None
    assert bulletin.parse_announcement(b' ' * (bulletin.MAX_RESPONSE_BYTES + 1)) is None


def check_https_redirect():
    response = Mock(is_redirect=True, url="https://example.test/feed")
    response.headers = {"Location": "/new-feed"}
    bulletin._check_redirect(response)
    response.close.assert_not_called()
    response.headers = {"Location": "http://example.test/feed"}
    try:
        bulletin._check_redirect(response)
    except ValueError:
        response.close.assert_called_once()
    else:
        raise AssertionError("HTTPS announcement accepted an HTTP redirect")


def main():
    app = QApplication([])
    app.setStyleSheet(theme.qss())
    app.setQuitOnLastWindowClosed(False)
    check_parsing()
    check_https_redirect()
    paths = []
    pending, release_pending = Event(), Event()
    responses = {
        "/active": (200, json.dumps(ANNOUNCEMENT).encode()),
        "/empty": (200, b"null"),
        "/missing": (404, b""),
        "/oversize": (200, b" " * (bulletin.MAX_RESPONSE_BYTES + 1)),
        "/pending": (200, json.dumps(ANNOUNCEMENT).encode()),
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path)
            if self.path == "/pending":
                pending.set()
                release_pending.wait(2)
            status, payload = responses[self.path]
            self.send_response(status)
            if self.path != "/oversize":
                self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()

        def launch(path, state, *, visible=False, wait=True):
            host = QWidget()
            host._closing = False
            host._save_timer = Mock()
            host.settings = {"auto_update": False}
            host.state = state
            host.sidebar = SimpleNamespace(notification_button=NotificationButton(host))
            if visible:
                host.resize(800, 600)
                host.show()
            controller = AppNotices(host)
            with patch.object(bulletin, "ANNOUNCEMENT_URL", f"http://127.0.0.1:{server.server_port}{path}"):
                controller.check_official_announcement()
                controller.check_official_announcement()
            if wait:
                for _ in range(250):
                    if controller.official_announcement.task is None:
                        break
                    QTest.qWait(20)
                assert controller.official_announcement.task is None, path
                controller.check_official_announcement()
            return host, controller

        try:
            state = {}
            with patch.object(motion, "enabled", return_value=False):
                host, controller = launch("/active", state, visible=True)
            entries = host.sidebar.notification_button.center.entries
            assert len(entries) == 1
            entry = entries[0]
            assert (entry.message, entry.kind, entry.unread) == ("频道维护", "announcement", True)
            assert state["official_announcement_id"] == "notice-1"
            host._save_timer.start.assert_called_once()
            popup = host._result_notice
            assert popup.isVisible() and not popup.timer.isActive()
            assert popup.category.text() == "官方公告" and popup.action.text() == "查看详情"

            host.settings.update(settings_glass_enabled=True, settings_glass_opacity=48)

            def view(dialog):
                assert dialog.heading.text() == ANNOUNCEMENT["title"]
                assert dialog.content.toPlainText() == ANNOUNCEMENT["body"]
                assert dialog.confirm_button.text() == "我知道了"
                assert dialog.window_header.breadcrumb.text() == "官方公告"
                original, = dialog.window_header.findChildren(NavigationButton)
                assert original.kind == "external_link" and not original.text()
                assert original.accessibleName() == original.toolTip() == "查看原文"
                row = dialog.window_header.row
                assert row.indexOf(original) + 1 == row.indexOf(dialog.window_header.close_button)
                with patch("ddm.notice_dialog.QDesktopServices.openUrl") as open_url:
                    original.click()
                    open_url.assert_called_once_with(QUrl(ANNOUNCEMENT["link"]))
                assert dialog.property("settings_glass_enabled") is True
                assert dialog.property("settings_glass_opacity") == 48
                with patch("ddm.settings_window.apply_frame", return_value=False), \
                        patch("ddm.settings_window.apply_blur", side_effect=lambda _window, enabled: enabled) as blur:
                    dialog.show()
                    app.processEvents()
                    blur.assert_called_with(dialog, True)
                    viewport = dialog.content.viewport()
                    point = viewport.mapTo(dialog, viewport.rect().bottomRight() - QPoint(16, 16))
                    assert 0 < dialog.grab().toImage().pixelColor(point).alpha() < 255
                    dialog.set_material({**host.settings, "settings_glass_enabled": False})
                    blur.assert_called_with(dialog, False)
                    assert dialog.grab().toImage().pixelColor(point).alpha() == 255
                    dialog.hide()

            with patch.object(bulletin.NoticeDialog, "exec", lambda dialog: view(dialog)):
                QTest.mouseClick(popup.action, Qt.LeftButton)
            assert host._result_notice is None
            assert not entry.unread
            controller.cancel_official_announcement()
            host.close()
            host.deleteLater()

            for path, saved in (("/active", state.copy()), ("/empty", {}), ("/missing", {}), ("/oversize", {})):
                host, controller = launch(path, saved)
                assert not host.sidebar.notification_button.center.entries
                host._save_timer.start.assert_not_called()
                host.deleteLater()

            host, controller = launch("/pending", {}, wait=False)
            heartbeat = Event()
            QTimer.singleShot(0, heartbeat.set)
            for _ in range(100):
                if pending.is_set() and heartbeat.is_set():
                    break
                QTest.qWait(10)
            assert pending.is_set() and heartbeat.is_set()
            assert controller.official_announcement.task.isRunning()
            timer = Timer(.05, release_pending.set)
            timer.start()
            controller.cancel_official_announcement()
            timer.join()
            QTest.qWait(20)
            assert not host.sidebar.notification_button.center.entries
            host._save_timer.start.assert_not_called()
            host.deleteLater()

            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            assert paths == ["/active", "/active", "/empty", "/missing", "/oversize", "/pending"], paths
        finally:
            release_pending.set()
            server.shutdown()
            worker.join()
    print("PASS: background fetch, cancellation, HTTPS redirect policy, size limit, and announcement display")


if __name__ == "__main__":
    main()
