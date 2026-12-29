"""Account-scoped Bilibili room identities and explicitly saved selections."""
import os
import time


def _id(value):
    return isinstance(value, str) and value.isascii() and value.isdecimal() and 0 < len(value) <= 20 and int(value) > 0


class FollowCache:
    def __init__(self, store=None):
        self.store = store
        self.owner = None
        self.rooms = {}
        self.pending = {}

    @classmethod
    def for_user(cls):
        if os.environ.get("DDM_NO_SAVE"):
            return cls()
        from .account_store import AccountStore
        return cls(AccountStore("bilibili_follows"))

    def load(self, uid, following):
        self.owner = str(uid)
        self.rooms, self.pending = {}, {}
        if not self.store:
            return
        try:
            data = self.store.load_account()
        except (OSError, RuntimeError, ValueError):
            return
        if data.get("owner") != self.owner:
            return
        now = time.time()
        rooms, pending = data.get("rooms"), data.get("pending")
        for mid in following:
            key = str(mid)
            entry = rooms.get(key) if isinstance(rooms, dict) else None
            if (isinstance(entry, list) and len(entry) == 2 and _id(entry[0])
                    and type(entry[1]) is int and 0 <= now - entry[1] < 86400):
                self.rooms[mid] = entry
            folder = pending.get(key) if isinstance(pending, dict) else None
            if isinstance(folder, str):
                self.pending[mid] = folder

    def save(self):
        if self.store:
            self.store.save([], {"owner": self.owner, "rooms": self.rooms, "pending": self.pending})

    def confirm(self, selected, folder):
        previous = self.pending.copy()
        for item in selected:
            if item.get("room_id"):
                self.pending.pop(item["uid"], None)
            else:
                self.pending[item["uid"]] = folder
        try:
            self.save()
        except (OSError, RuntimeError, ValueError):
            self.pending = previous
            raise
