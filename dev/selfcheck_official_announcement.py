"""Startup announcements use one background request and one notification per ID."""
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
from threading import Event, Thread, Timer
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QBuffer, QCoreApplication, QEvent, QIODevice, QPoint, Qt, QTimer, QUrl
from PySide6.QtGui import QFont, QImage, QTextDocument
from PySide6.QtNetwork import QNetworkReply
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QTextBrowser, QWidget

from ddm import announcement_content as content, motion, official_announcement as bulletin, theme
from ddm.app_notices import AppNotices
from ddm.notification_center import NotificationButton
from ddm.ui import NavigationButton


ANNOUNCEMENT = {"id": "notice-1", "title": "频道维护", "body": "维护将在周末进行。\n<em>按原文显示</em>",
                "link": "https://github.com/Lanpropro/DD_Monitor_CE"}


def check_parsing():
    def parse(item):
        return bulletin.parse_announcement(json.dumps(item).encode("utf-8"))

    key, title, body, url, markdown = parse(ANNOUNCEMENT)
    assert not markdown
    with patch.object(bulletin, "datetime", wraps=datetime) as clock:
        clock.now.return_value = datetime(2026, 12, 25, tzinfo=timezone.utc)
        assert parse(dict(ANNOUNCEMENT, expires_at="2026-12-25T00:00:01Z")) == parse(ANNOUNCEMENT)
        assert parse(dict(ANNOUNCEMENT, expires_at="2026-12-25T00:00:00Z")) is None
    for deadline in ("2000-01-01T00:00:00Z", "2026-02-30T00:00:00Z", "2999-01-01", "", None, 1):
        assert parse(dict(ANNOUNCEMENT, expires_at=deadline)) is None
    past = json.dumps(dict(ANNOUNCEMENT, expires_at="2000-01-01T00:00:00Z")).encode()
    assert bulletin.parse_announcement(past, include_expired=True) == parse(ANNOUNCEMENT)
    assert (key, title, body) == tuple(ANNOUNCEMENT[name] for name in ("id", "title", "body"))
    assert url == QUrl(ANNOUNCEMENT["link"])
    assert parse(dict(ANNOUNCEMENT, link=""))[3].isEmpty()
    assert parse(dict(ANNOUNCEMENT, markdown=123)) is None
    assert parse(dict(ANNOUNCEMENT, markdown="a" * 5001)) is None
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


def check_rich_text():
    source = content._IMAGE_ROOT + "test.png"
    markdown = ("## 维护安排\n\n**周六**\n\n- 第一项\n- 第二项\n\n"
                f"![公告图]({source})\n\n[官网](https://example.test/)")
    info = bulletin.parse_announcement(json.dumps(dict(ANNOUNCEMENT, markdown=markdown)).encode())
    assert info[-1] == markdown
    assert "周六" in content.markdown_to_plain(markdown)
    assert "• 第一项" in content.markdown_to_plain(markdown)
    assert "[公告图]" in content.markdown_to_plain(markdown)
    assert "**" not in content.markdown_to_plain(markdown)
    image = QImage(1200, 600, QImage.Format_RGB32)
    image.fill(Qt.red)
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    assert image.save(buffer, "PNG")
    data = bytes(buffer.data())
    browser = QTextBrowser()
    with patch.object(content._ImageLoader, "fetch") as fetch:
        content.set_announcement_content(browser, "fallback", QUrl(source), markdown, preview_images={source: data})
        fetch.assert_not_called()
    browser.show()
    doc = browser.document()
    assert doc.firstBlock().blockFormat().headingLevel() == 2
    assert doc.find("周六").charFormat().fontWeight() >= QFont.Bold
    assert doc.find("第一项").block().textList()
    assert doc.find("官网").charFormat().anchorHref() == "https://example.test/"
    assert doc.toPlainText().count("\ufffc") == 1
    assert doc.resource(QTextDocument.ImageResource, QUrl(source)).size() == image.size()
    for width in (560, 265, 480):
        browser.resize(width, 380)
        QTest.qWait(20)
        assert not browser.horizontalScrollBar().maximum()
    browser.close()
    browser.deleteLater()

    untrusted = QTextBrowser()
    markup = ("[本地](file:///C:/private) ![本地图片](file:///C:/test.png)\n\n"
              "![图床](https://example.test/p.png)\n\n<img src='file:///C:/private'>")
    with patch.object(content._ImageLoader, "fetch") as fetch:
        content.set_announcement_content(untrusted, "fallback", QUrl(), markup)
        fetch.assert_not_called()
    assert not untrusted.openLinks() and not untrusted.openExternalLinks()
    assert "\ufffc" not in untrusted.toPlainText() and "[本地图片]" in untrusted.toPlainText()
    with patch.object(content.QDesktopServices, "openUrl") as opened:
        for url in ("file:///C:/test", "http://example.test/", "https://a@b.test/", "javascript:test"):
            untrusted.anchorClicked.emit(QUrl(url))
        opened.assert_not_called()
        untrusted.anchorClicked.emit(QUrl("https://example.test/"))
        opened.assert_called_once_with(QUrl("https://example.test/"))
    untrusted.deleteLater()
    return data


def check_picture_download(server, data):
    root = f"http://127.0.0.1:{server.server_port}"
    with patch.object(content, "_IMAGE_URL", re.compile(re.escape(root) + r"/picture(-bad|-pending)?")):
        for path in ("/picture", "/picture-bad", "/picture-pending"):
            browser = QTextBrowser()
            url = QUrl(root + path)
            content.set_announcement_content(browser, "正文", url)
            browser.show()
            if path != "/picture-pending":
                for _ in range(250):
                    if not browser.findChildren(QNetworkReply):
                        break
                    QTest.qWait(10)
                assert not browser.findChildren(QNetworkReply)
                assert browser.toPlainText().startswith("正文")
                if path == "/picture":
                    image = browser.document().resource(QTextDocument.ImageResource, url)
                    assert image.size() == QImage.fromData(data).size()
                    assert browser.document().size().height() > 60
                else:
                    assert "图片加载失败" in browser.toPlainText()
            browser.close()
            browser.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def main():
    app = QApplication([])
    app.setStyleSheet(theme.qss())
    app.setQuitOnLastWindowClosed(False)
    from ddm.notice_dialog import NoticeDialog
    for link in (None, QUrl(ANNOUNCEMENT["link"])):
        dialog = NoticeDialog("官方公告", "测试公告", "我知道了", link=link)
        dialog.show()
        app.processEvents()
        close = dialog.window_header.close_button
        confirm = dialog.confirm_button
        assert close.mapTo(dialog, close.rect().topRight()).x() == confirm.mapTo(
            dialog, confirm.rect().topRight()).x()
        QTest.mouseClick(close, Qt.LeftButton)
        assert not dialog.isVisible()
        dialog.deleteLater()
    check_parsing()
    check_https_redirect()
    picture = check_rich_text()
    paths = []
    pending, release_pending = Event(), Event()
    responses = {
        "/rich": (200, json.dumps(dict(ANNOUNCEMENT, markdown="## 更新\n\n**新功能**")).encode()),
        "/picture": (200, picture),
        "/picture-bad": (200, b"not an image"),
        "/picture-pending": (200, b""),
        "/active": (200, json.dumps(ANNOUNCEMENT).encode()),
        "/expired": (200, json.dumps(dict(ANNOUNCEMENT, expires_at="2000-01-01T00:00:00Z")).encode()),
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
                assert dialog.isVisible() and not dialog.isModal() and not dialog.parentWidget()
                assert not app.activeModalWidget() and not dialog.windowHandle().transientParent()
                assert dialog.confirm_button.icon().isNull()
                assert dialog.heading.text() == ANNOUNCEMENT["title"]
                assert dialog.content.toPlainText() == ANNOUNCEMENT["body"]
                assert dialog.confirm_button.text() == "我知道了"
                assert dialog.window_header.breadcrumb.text() == "官方公告"
                original, = dialog.window_header.findChildren(NavigationButton)
                assert original.kind == "external_link" and not original.text()
                assert original.accessibleName() == original.toolTip() == "查看原文"
                row = dialog.window_header.row
                assert row.indexOf(original) + 1 == row.indexOf(dialog.minimize_button)
                with patch("ddm.notice_dialog.QDesktopServices.openUrl") as open_url:
                    original.click()
                    open_url.assert_called_once_with(QUrl(ANNOUNCEMENT["link"]))
                assert dialog.property("settings_glass_enabled") is True
                assert dialog.property("settings_glass_opacity") == 48
                with patch("ddm.settings_window.apply_frame", return_value=False), \
                        patch("ddm.settings_window.apply_blur", side_effect=lambda _window, enabled: enabled) as blur:
                    dialog._sync_frame()
                    app.processEvents()
                    blur.assert_called_with(dialog, True)
                    viewport = dialog.content.viewport()
                    point = viewport.mapTo(dialog, viewport.rect().bottomRight() - QPoint(16, 16))
                    assert 0 < dialog.grab().toImage().pixelColor(point).alpha() < 255
                    dialog.set_material({**host.settings, "settings_glass_enabled": False})
                    blur.assert_called_with(dialog, False)
                    assert dialog.grab().toImage().pixelColor(point).alpha() == 255
                    dialog.confirm_button.click()

            normal_popup = popup.action.objectName(), popup.action.property("customControlSurface")
            assert popup.action.icon().isNull()
            QTest.mouseClick(popup.action, Qt.LeftButton)
            normal = controller.official_announcement.reader.confirm_button
            normal_button = normal.objectName(), normal.property("customControlSurface"), normal.size()
            view(controller.official_announcement.reader)
            assert controller.official_announcement.reader is None
            assert host._result_notice is None
            assert not entry.unread
            controller.cancel_official_announcement()
            host.close()
            host.deleteLater()

            for path, saved in (("/active", state.copy()), ("/expired", {}), ("/empty", {}), ("/missing", {}), ("/oversize", {})):
                host, controller = launch(path, saved)
                entries = host.sidebar.notification_button.center.entries
                if path == "/active":
                    assert len(entries) == 1 and not entries[0].unread
                    assert not getattr(host, "_result_notice", None)
                else:
                    assert not entries
                if path == "/expired":
                    assert "official_announcement_id" not in saved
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
            assert paths == ["/active", "/active", "/expired", "/empty", "/missing", "/oversize", "/pending"], paths
            # A withdrawn item remains in history. A failed request preserves the last valid current item.
            cached = json.loads(json.dumps(state))
            host, controller = launch("/missing", cached)
            item, = host.sidebar.notification_button.center.entries
            assert not item.unread and not item.archived
            host.deleteLater()
            host, controller = launch("/empty", cached)
            item, = host.sidebar.notification_button.center.entries
            assert item.archived and not item.unread
            host.deleteLater()
            broken = json.loads(json.dumps(state))
            broken["official_announcements"]["items"][0].pop("received")
            host, controller = launch("/missing", broken)
            assert not host.sidebar.notification_button.center.entries
            host.deleteLater()

            expiring = json.loads(json.dumps(state))
            expiring["official_announcements"]["items"][0]["expires_at"] = "2000-01-01T00:00:00Z"
            host, controller = launch("/missing", expiring)
            item, = host.sidebar.notification_button.center.entries
            assert item.archived
            host.deleteLater()

            host, controller = launch("/active", {}, visible=True)
            popup = host._result_notice
            center = host.sidebar.notification_button.center
            center.show()
            center.tabs.buttons["announcements"].click()
            center.rows[center.entries[0]].remove_button.click()
            assert not popup.isVisible()
            host.close()
            host.deleteLater()
            check_picture_download(server, picture)
            host, controller = launch("/rich", {}, visible=True)
            entry = host.sidebar.notification_button.center.entries[0]
            assert entry.kind == "announcement"
            host._result_notice.action.click()
            reader = controller.official_announcement.reader
            assert reader.content.toPlainText().split() == ["更新", "新功能"]
            controller.cancel_official_announcement()
            assert not reader.isVisible()
            host.close()
            host.deleteLater()

            state = {}
            responses["/annual"] = (200, json.dumps(dict(ANNOUNCEMENT, id="annual-2027",
                title="年度回顾", body="回顾和展望\n" * 150)).encode())
            host, controller = launch("/annual", state, visible=True)
            button = QPushButton("主窗操作", host)
            button.setCheckable(True)
            button.show()
            center = host.sidebar.notification_button.center
            entry, = center.entries
            popup = host._result_notice
            assert not popup.action.icon().isNull()
            assert (popup.action.objectName(), popup.action.property("customControlSurface")) == normal_popup
            popup.action.click()
            app.processEvents()
            reader = controller.official_announcement.reader
            assert not reader.confirm_button.icon().isNull()
            assert reader.confirm_button.text() == "谢谢陪伴，明年见！"
            confirm = reader.confirm_button
            assert (confirm.objectName(), confirm.property("customControlSurface"), confirm.size()) == normal_button
            assert reader.isVisible() and not reader.isModal() and not app.activeModalWidget()
            QTest.mouseClick(button, Qt.LeftButton)
            assert button.isChecked()
            bar = reader.content.verticalScrollBar()
            assert bar.maximum() > 100
            position = bar.maximum() // 3
            bar.setValue(position)
            reader.minimize_button.click()
            assert reader.isMinimized()
            center.show()
            center.tabs.buttons["announcements"].click()
            row = center.rows[entry]
            assert not row.action.icon().isNull()
            row.action.click()
            app.processEvents()
            assert controller.official_announcement.reader is reader and not reader.isMinimized()
            assert bar.value() == position
            reader.window_header.close_button.click()
            assert controller.official_announcement.reader is None
            assert entry.action == row.action.text() == "继续阅读"
            assert abs(state["official_announcement_progress"] - 1/3) < .01
            entry.callback()
            app.processEvents()
            reader = controller.official_announcement.reader
            assert abs(reader.content.verticalScrollBar().value() - position) <= 1, (position, reader.reading_progress())
            controller.cancel_official_announcement()
            host.close()
            host.deleteLater()

            host, controller = launch("/annual", state.copy(), visible=True)
            center = host.sidebar.notification_button.center
            entry, = center.entries
            assert not entry.unread and entry.action == "继续阅读"
            assert not getattr(host, "_result_notice", None)
            entry.callback()
            app.processEvents()
            reader = controller.official_announcement.reader
            assert abs(reader.reading_progress() - 1/3) < .01
            reader.content.verticalScrollBar().triggerAction(reader.content.verticalScrollBar().SliderAction.SliderToMaximum)
            reader.confirm_button.click()
            assert not host.state["official_announcement_progress"]
            assert entry.action == "查看详情"
            entry.callback()
            reader = controller.official_announcement.reader
            center.clear()
            reader.close()
            assert center.entries == [entry] and controller.official_announcement.reader is None
            host.close()
            host.deleteLater()
            saved = {}
            for index in range(12):
                data = dict(ANNOUNCEMENT, id=f"item-{index}", title=f"标题 {index}", body=f"正文 {index}")
                responses["/sequence"] = (200, json.dumps(data).encode())
                host, controller = launch("/sequence", saved)
                saved = json.loads(json.dumps(host.state))
                host.deleteLater()
            saved["official_announcement_progress"] = .25
            host, controller = launch("/sequence", saved, visible=True)
            center = host.sidebar.notification_button.center
            assert len(center.entries) == 11 and all(not item.unread for item in center.entries)
            assert [item.message for item in center.entries] == [f"标题 {i}" for i in range(1, 12)]
            assert not getattr(host, "_result_notice", None)
            center.show()
            center.tabs.buttons["announcements"].click()
            current = center.entries[-1]
            assert len(center.rows) == 1 and center.rows[current].action.text() == "继续阅读"
            center.history_button.click()
            app.processEvents()
            previous = center.entries[-2]
            assert center.rows[current].y() < center.rows[previous].y() < center.rows[center.entries[-3]].y()
            center.rows[previous].action.click()
            reader = controller.official_announcement.reader
            assert reader.content.toPlainText() == "正文 10"
            reader.close()
            assert saved["official_announcement_progress"] == .25
            center.show()
            with patch.object(motion, "enabled", return_value=False):
                center.rows[previous].remove_button.click()
                current.callback()
                reader = controller.official_announcement.reader
                center.rows[current].remove_button.click()
                reader.close()
            assert not saved.get("official_announcement_progress")
            assert len(center.entries) == 9
            assert "正文 10" not in str(saved) and "正文 11" not in str(saved)
            host.close()
            host.deleteLater()

            for index in (11, 10):
                data = dict(ANNOUNCEMENT, id=f"item-{index}", title="不应恢复")
                responses["/sequence"] = (200, json.dumps(data).encode())
                host, controller = launch("/sequence", saved, visible=True)
                assert not getattr(host, "_result_notice", None)
                entries = host.sidebar.notification_button.center.entries
                assert len(entries) == 9 and all(e.archived for e in entries)
                host.close()
                host.deleteLater()
        finally:
            release_pending.set()
            server.shutdown()
            worker.join()
    print("PASS: background fetch, cancellation, HTTPS redirect policy, size limit, and announcement display")


if __name__ == "__main__":
    main()
