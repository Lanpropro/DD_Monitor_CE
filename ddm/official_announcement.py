"""Fetch a single official bulletin once per application launch."""
from datetime import datetime, timezone
import json
import re
from urllib.parse import urljoin, urlsplit

from PySide6.QtCore import QObject, QTimer, QUrl, Slot

from .announcement_content import is_https
from .announcement_window import AnnouncementWindow
from .online_tasks import OnlineTask
from .release_repository import session
from .result_notice import show_result


ANNOUNCEMENT_URL = "https://raw.githubusercontent.com/Lanpropro/DD_Monitor_CE/main/docs/releases/announcement.json"
MAX_RESPONSE_BYTES = 32 * 1024
HISTORY_LIMIT = 10
ID_PATTERN = re.compile(r"[a-zA-Z0-9_-]{1,80}")


def parse_announcement(payload, *, include_expired=False):
    if len(payload) > MAX_RESPONSE_BYTES:
        return None
    try:
        item = json.loads(payload)
    except ValueError:
        return None
    return _parse_item(item, include_expired=include_expired)


def _parse_item(item, *, include_expired=False):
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
    if not ID_PATTERN.fullmatch(key):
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


def _restore_archive(raw):
    if not isinstance(raw, dict):
        raw = {}
    deleted = raw.get("deleted")
    if not isinstance(deleted, list):
        deleted = []
    deleted = [key for key in deleted if isinstance(key, str) and ID_PATTERN.fullmatch(key)]
    seen = set(deleted)
    items = []
    records = raw.get("items")
    for item in records[:HISTORY_LIMIT + 1] if isinstance(records, list) else ():
        if not _parse_item(item, include_expired=True) or item["id"] in seen:
            continue
        try:
            datetime.strptime(item.get("received"), "%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            continue
        seen.add(item["id"])
        items.append(item)
    current = items[0]["id"] if items and items[0]["id"] == raw.get("current") else ""
    return {"deleted": deleted, "current": current, "items": items[:HISTORY_LIMIT + bool(current)]}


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
        self.task = None
        self.started = False
        self.expiry = QTimer(self)
        self.expiry.setSingleShot(True)
        self.expiry.timeout.connect(self._check_expiry)
        self.center = host.sidebar.notification_button.center
        self.center.announcement_deleted.connect(self._delete)
        self.archive = _restore_archive(host.state.get("official_announcements"))
        host.state["official_announcements"] = self.archive
        self._populate()
        self._check_expiry()

    def start(self):
        if self.started:
            return
        self.started = True
        url = ANNOUNCEMENT_URL
        self.task = OnlineTask(lambda cancelled, _progress: _fetch_announcement(url, cancelled), None, self)
        self.task.succeeded.connect(self._ready)
        self.task.finished.connect(self._finished)
        self.task.start()

    def cancel(self):
        self.expiry.stop()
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
        try:
            item = json.loads(payload)
        except ValueError:
            return
        if _parse_item(item):
            self.deliver(item)
        elif item is None or _parse_item(item, include_expired=True):
            self._archive_current()

    @Slot()
    def _finished(self):
        task = self.sender()
        if task is self.task:
            self.task = None
        task.deleteLater()

    def deliver(self, item):
        key = item["id"]
        if key in self.archive["deleted"]:
            self._archive_current()
            return
        items = self.archive["items"]
        previous = next((record for record in items if record["id"] == key), None)
        record = {field: item[field] for field in ("id", "title", "body", "link", "markdown", "expires_at")
                  if field in item}
        record["received"] = previous["received"] if previous else datetime.now().strftime("%Y-%m-%d %H:%M")
        if self.archive["current"] == key and previous == record:
            return
        state = self.host.state
        notify = previous is None and state.get("official_announcement_id") != key
        if state.get("official_announcement_id") != key:
            state.pop("official_announcement_progress", None)
            state["official_announcement_id"] = key
        self.archive["current"] = key
        self.archive["items"] = [record] + [other for other in items if other is not previous][:HISTORY_LIMIT]
        self._populate(notify=notify)
        self._check_expiry()
        self.host._save_timer.start()

    def _populate(self, *, notify=False):
        self.center.reset_announcements()
        for item in reversed(self.archive["items"]):
            announcement = _parse_item(item, include_expired=True)
            key, title = announcement[:2]
            archived = key != self.archive["current"]
            notice_key = ("official-announcement", key)

            def open_reader(value=announcement):
                self.show_details(value)

            if notify and not archived:
                show_result(self.host, title, kind="announcement", notice_key=notice_key,
                            on_click=open_reader, persistent=True)
            else:
                self.center.add(title, kind="announcement", key=notice_key, callback=open_reader,
                                action="继续阅读" if self._progress(key) else "查看详情",
                                read=True, archived=archived, received=item["received"])

    def _check_expiry(self):
        self.expiry.stop()
        if not self.archive["current"]:
            return
        stamp = self.archive["items"][0].get("expires_at")
        if stamp:
            remaining = (datetime.fromisoformat(stamp) - datetime.now(timezone.utc)).total_seconds()
            if remaining <= 0:
                self._archive_current()
            else:
                self.expiry.start(min(int(remaining * 1000) + 1, 2_000_000_000))

    def _dismiss_popup(self, key):
        for notice in tuple(getattr(self.host, "_notices", ())):
            if getattr(notice, "_notice_key", None) == ("official-announcement", key):
                notice.dismiss(animate=False, handled=True)

    def _archive_current(self):
        if self.archive["current"]:
            self._dismiss_popup(self.archive["current"])
            self.expiry.stop()
            self.archive["current"] = ""
            del self.archive["items"][HISTORY_LIMIT:]
            self._populate()
            self.host._save_timer.start()

    def _delete(self, notice_key):
        if not notice_key or notice_key[0] != "official-announcement":
            return
        key = notice_key[1]
        self._dismiss_popup(key)
        self.archive["deleted"].append(key)
        self.archive["items"] = [item for item in self.archive["items"] if item["id"] != key]
        if self.archive["current"] == key:
            self.expiry.stop()
            self.archive["current"] = ""
        if self.host.state.get("official_announcement_id") == key:
            self.host.state.pop("official_announcement_progress", None)
        self.host._save_timer.start()

    def _progress(self, key):
        state = self.host.state
        value = state.get("official_announcement_progress")
        if state.get("official_announcement_id") == key and isinstance(value, float) and 0 < value < 1:
            return value
        return 0

    def show_details(self, announcement):
        if self.host._closing or announcement[0] in self.archive["deleted"]:
            return
        self._dismiss_popup(announcement[0])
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
        if self.host.state.get("official_announcement_id") != reader.key or reader.key in self.archive["deleted"]:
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
