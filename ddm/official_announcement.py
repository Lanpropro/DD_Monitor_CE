"""Fetch a single official bulletin once per application launch."""
from datetime import datetime, timezone
import json
import re
from urllib.parse import urljoin, urlsplit

from PySide6.QtCore import QObject, QUrl, Slot

from .announcement_content import is_https
from .announcement_window import AnnouncementWindow
from .online_tasks import OnlineTask
from .release_repository import session
from .result_notice import show_result


ANNOUNCEMENT_URL = "https://raw.githubusercontent.com/Lanpropro/DD_Monitor_CE/main/docs/releases/announcement.json"
MAX_RESPONSE_BYTES = 32 * 1024


def parse_announcement(payload, *, include_expired=False):
    if len(payload) > MAX_RESPONSE_BYTES:
        return None
    try:
        item = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(item, dict):
        return None
    if "expires_at" in item:
        stamp = item["expires_at"]
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        try:
            deadline = datetime.strptime(stamp, fmt).replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            return None
        if deadline.strftime(fmt) != stamp or (not include_expired and datetime.now(timezone.utc) >= deadline):
            return None
    key, title, body, link = (item.get(field, "") for field in ("id", "title", "body", "link"))
    if not all(isinstance(value, str) for value in (key, title, body, link)):
        return None
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", key):
        return None
    title, body = title.strip(), body.strip()
    if not 0 < len(title) <= 120 or not 0 < len(body) <= 5000:
        return None
    url = QUrl(link, QUrl.StrictMode)
    if link and not is_https(url):
        return None
    markdown = item.get("markdown", "")
    if not isinstance(markdown, str) or len(markdown) > 5000:
        return None
    return key, title, body, url, markdown if markdown.strip() else ""


def _check_redirect(response, **_kwargs):
    if response.is_redirect and urlsplit(response.url).scheme == "https":
        target = urljoin(response.url, response.headers["Location"])
        if urlsplit(target).scheme != "https":
            response.close()
            raise ValueError("Official announcement redirected to a non-HTTPS URL")


def _fetch_announcement(url, cancelled):
    if cancelled():
        return None
    with session() as client, client.get(url, headers={"Accept": "application/json"},
                                        stream=True, timeout=5, hooks={"response": _check_redirect}) as response:
        response.raise_for_status()
        length = response.headers.get("Content-Length", "")
        if length.isdecimal() and int(length) > MAX_RESPONSE_BYTES:
            return None
        payload = bytearray()
        for chunk in response.iter_content(4096):
            if cancelled() or len(payload) + len(chunk) > MAX_RESPONSE_BYTES:
                return None
            payload.extend(chunk)
    return payload


class OfficialAnnouncement(QObject):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.reader = None
        url = ANNOUNCEMENT_URL
        self.task = OnlineTask(lambda cancelled, _progress: _fetch_announcement(url, cancelled), None, self)
        self.task.succeeded.connect(self._ready)
        self.task.finished.connect(self._finished)
        self.task.start()

    def cancel(self):
        if self.reader is not None:
            self.reader.close()
        task, self.task = self.task, None
        if task is not None:
            task.requestInterruption()
            # The window is already hidden. Join before Qt destroys its child thread.
            task.wait()

    @Slot(object)
    def _ready(self, result):
        task, payload = result
        if task is not self.task or payload is None or self.host._closing:
            return
        # Check expiry on delivery, including time spent waiting in the Qt event queue.
        announcement = parse_announcement(payload)
        if announcement is not None:
            self.deliver(announcement)

    @Slot()
    def _finished(self):
        task = self.sender()
        if task is self.task:
            self.task = None
        task.deleteLater()

    def deliver(self, announcement):
        key, title = announcement[:2]
        host = self.host
        notice_key = ("official-announcement", key)

        def open_reader():
            self.show_details(announcement)

        if host.state.get("official_announcement_id") == key:
            if self._progress(key):
                center = host.sidebar.notification_button.center
                center.add(title, kind="announcement", key=notice_key, callback=open_reader,
                           action="继续阅读", read=True)
            return
        show_result(host, title, kind="announcement", notice_key=notice_key, on_click=open_reader, persistent=True)
        host.state["official_announcement_id"] = key
        host.state.pop("official_announcement_progress", None)
        host._save_timer.start()

    def _progress(self, key):
        state = self.host.state
        value = state.get("official_announcement_progress")
        if state.get("official_announcement_id") == key and isinstance(value, float) and 0 < value < 1:
            return value
        return 0

    def show_details(self, announcement):
        if self.host._closing:
            return
        if hasattr(self.host, 'feature_marks'):
            self.host.feature_marks.seen('announcement')
        if self.reader is not None and self.reader.key != announcement[0]:
            self.reader.close()
        if self.reader is None:
            self.reader = AnnouncementWindow(self.host, announcement, self._progress(announcement[0]))
            self.reader.finished.connect(self._reader_closed)
            self.host.destroyed.connect(self.reader.close)
        reader = self.reader
        if reader.isMinimized():
            reader.showNormal()
        reader.show()
        reader.raise_()
        reader.activateWindow()

    @Slot()
    def _reader_closed(self):
        reader, self.reader = self.reader, None
        if self.host.state.get("official_announcement_id") != reader.key:
            return
        progress = reader.reading_progress()
        center = self.host.sidebar.notification_button.center
        for entry in center.entries:
            if entry.key == ("official-announcement", reader.key):
                entry.action = "继续阅读" if progress else "查看详情"
                if entry in center.rows:
                    center.rows[entry].action.setText(entry.action)
                break
        if self._progress(reader.key) != progress:
            self.host.state["official_announcement_progress"] = progress
            if not self.host._closing:
                self.host._save_timer.start()
