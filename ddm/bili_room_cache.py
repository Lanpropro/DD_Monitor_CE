"""Short-lived Bilibili room metadata shared by background workers."""
from collections import OrderedDict
from threading import Lock
import time


class RoomMetadataCache:
    def __init__(self, ttl: int):
        self._ttl = ttl
        self._entries = OrderedDict()
        self._lock = Lock()

    def get(self, key):
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            expires, value = entry
            if expires <= time.monotonic():
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return value

    def put(self, key, value):
        with self._lock:
            self._entries[key] = (time.monotonic() + self._ttl, value)
            self._entries.move_to_end(key)
            if len(self._entries) > 4096:
                self._entries.popitem(last=False)


faces = RoomMetadataCache(ttl=30 * 60)
room_base = RoomMetadataCache(ttl=2 * 60)
