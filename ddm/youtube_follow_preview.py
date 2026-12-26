"""Fill in visible YouTube subscriptions without triggering global playback or alerts."""
from PySide6.QtCore import Qt, QThread, Slot

from .room_dialogs import FollowImportDialog
from .ui.basics import ActionButton


class _StatusLookup(QThread):
    def __init__(self, provider, room_ids, owner):
        super().__init__(owner)
        self.provider = provider
        self.room_ids = room_ids
        self.results = {}

    def run(self):
        if self.isInterruptionRequested():
            return
        try:
            results = self.provider.rooms_status(self.room_ids)
        except Exception:  # A failed request leaves the channels available for manual retry.
            return
        if isinstance(results, dict) and not self.isInterruptionRequested():
            self.results = results


class YouTubeFollowPreview(FollowImportDialog):
    def __init__(self, rooms, existing, owner, provider, sidebar_avatars):
        super().__init__(rooms, existing, owner, folders=owner.sidebar.folder_state(),
                         folder_creator=owner.sidebar.create_folder, sidebar_avatars=sidebar_avatars)
        self.owner = owner
        self.provider = provider
        self.running = getattr(owner, "_platform_info_running", set())
        self.lookup = None
        self.waiting = None
        self.failed = set()
        self.retry = ActionButton("重试直播状态", self)
        self.retry.setAutoDefault(False)
        self.retry.clicked.connect(self._retry)
        self.retry.hide()
        self.secondary_actions.addWidget(self.retry)
        self.secondary_actions.addStretch(1)
        self._avatar_timer.timeout.connect(self._query_visible)

    def hideEvent(self, event):
        if self.lookup is not None:
            self.lookup.requestInterruption()
            self.lookup = None
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._avatar_timer.start()

    def _retry(self):
        self.failed.clear()
        self.retry.hide()
        self._avatar_timer.start()

    @Slot()
    def _query_visible(self):
        if not self.isVisible() or self.lookup is not None or getattr(self.owner, "_closing", False):
            return
        # A hidden or replaced page may still be waiting for its last platform call.
        for thread in self.running:
            if isinstance(thread, _StatusLookup) and not thread.isFinished():
                if self.waiting is not thread:
                    self.waiting = thread
                    thread.finished.connect(self._resume)
                    if thread.isFinished():
                        self._resume()
                return
        ids = []
        for item in self._visible_items():
            room = item.data(Qt.UserRole)
            rid = str(room["room_id"])
            if (rid.startswith("youtube:") and room.get("live_known") is False
                    and rid not in self.failed and rid not in ids):
                ids.append(rid)
                if len(ids) == 6:
                    break
        if not ids:
            return
        worker = self.lookup = _StatusLookup(self.provider, ids, self.owner)
        self.running.add(worker)
        running = self.running
        worker.finished.connect(lambda: running.discard(worker))
        worker.finished.connect(self._finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    @Slot()
    def _resume(self):
        self.waiting = None
        if self.isVisible():
            self._avatar_timer.start()

    @Slot()
    def _finished(self):
        worker = self.sender()
        if worker is not self.lookup:
            return
        self.lookup = None
        if not self.isVisible() or getattr(self.owner, "_closing", False):
            return
        for rid in worker.room_ids:
            info = worker.results.get(rid)
            if (not isinstance(info, dict) or not isinstance(info.get("live"), bool)
                    or info.get("live_known", True) is not True):
                self.failed.add(rid)
                continue
            item = self._avatar_items[rid]
            index = item.data(Qt.UserRole + 2)
            live = info["live"]
            room = dict(self.rooms[index], live=live, live_known=True,
                        title=(info.get("title") or "") if live else "",
                        is_premiere=bool(live and info.get("is_premiere")))
            self.rooms[index] = room
            self._set_room_item(item, room)
        self.retry.setVisible(bool(self.failed))
        if self.sort_control.currentData() == "live":
            self._sort_rooms()
        self._avatar_timer.start()
