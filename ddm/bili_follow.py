"""One in-memory Bilibili import. Only the active loader advances its checkpoints."""
import math
import time

from . import bili_request_policy as limits
from .bili_follow_cache import FollowCache


BATCH_SIZE = 50


class FollowRead:
    PAGE_INTERVAL = .35
    BATCH_INTERVAL = .55

    def __init__(self, *, cache=None, known=None, preview=False):
        self.cache = cache or FollowCache()
        self.known = known or {}
        self.preview = preview
        self.progress = None
        self.cancelled = None
        self.reset()

    def reset(self):
        self.revision = None
        self.uid = None
        self.follows = []
        self.page = 1
        self.total = None
        self.pages_done = False
        self.rooms = []
        self.offset = 0
        self.stage = ''
        self.percent = -1
        self.next_request = 0
        self.retry_until = 0
        self.todo = None
        self.cached = 0
        self.partial = ""
        self.batches = 0
        self.status_batches = 0
        self.cache_error = False
        self.stale = set()
        self.resumed = False
        self.checked = None
        self.singles = 0
        self.last_http, self.last_type = 0, "未知"

    def prepare_rooms(self, infos):
        if self.todo is not None:
            return
        self.cache.load(self.uid, infos)
        self.todo = []
        for mid, item in infos.items():
            room = self.known.get(mid) or self.cache.rooms.get(mid, (None,))[0]
            if not room:
                self.todo.append(mid)
                continue
            self.rooms.append(dict(item, room_id=room, live=False, live_known=False, title="",
                                   viewers="", cover_url="", last_live_ts=0))
        self.cached = len(self.rooms)
        self.todo.sort(key=lambda mid: mid not in self.cache.pending)

    def results(self):
        rows = [dict(row) for row in self.rooms if row["uid"] not in self.stale]
        if self.partial:
            unknown = set(self.todo[self.offset:]) | self.stale
            rows.extend(dict(item, anchor_uid=str(item["uid"]), room_id="", live=False,
                             live_known=False, title="", viewers="", cover_url="", last_live_ts=0)
                        for item in self.follows if item["uid"] in unknown)
        for row in rows:
            if row["uid"] in self.cache.pending:
                row["pending_folder_id"] = self.cache.pending[row["uid"]]
                row["pending_import"] = True
            if self.checked is not None:
                row["bili_checked"] = row["uid"] in self.checked
            elif row.get("pending_import") and row.get("room_id"):
                row["bili_checked"] = True
        rows.sort(key=lambda room: (not room.get("pending_import"), not room["live"], room["uname"]))
        return rows

    def update(self, message, percent=None):
        if percent is not None:
            self.stage, self.percent = message, percent
        if self.progress:
            self.progress(message, self.percent)

    def check(self):
        from . import bili
        if self.cancelled and self.cancelled():
            raise bili.Cancelled()
        if self.revision != bili._LOGIN_REVISION:
            self.reset()
            raise RuntimeError("B 站账号已切换，请重新读取关注")

    def wait(self, seconds, message=""):
        until = time.monotonic() + seconds
        if message:
            self.retry_until = until
        previous = None
        while True:
            self.check()
            remaining = until - time.monotonic()
            if remaining <= 0:
                return
            if message and math.ceil(remaining) != previous:
                previous = math.ceil(remaining)
                self.update(f"{message}，{previous} 秒后自动继续")
            time.sleep(min(.1, remaining))

    def pace(self, group):
        self.wait(self.next_request - time.monotonic())
        interval = self.PAGE_INTERVAL if group == "following" else self.BATCH_INTERVAL
        self.next_request = time.monotonic() + interval

    def run(self, verified):
        from . import bili
        if self.revision != bili._LOGIN_REVISION:
            self.reset()
            self.revision = bili._LOGIN_REVISION
        self.partial = ""
        self.retry_until = 0
        for attempt in range(2):
            self.check()
            try:
                bili._follow_rooms(verified, self)
                break
            except limits.RequestPaused as error:
                if error.verification:
                    raise
                if self.todo is not None:
                    self.partial = error.reason
                    self.retry_until = time.monotonic() + error.remaining
                    break
                if (attempt or self.preview or error.reason not in ("HTTP 412", "HTTP 429")
                        or error.remaining <= 0):
                    raise
                stage = self.stage.split("\n", 1)[0] if self.stage else "准备读取 B 站关注"
                self.wait(error.remaining, f"{stage}\nB 站限制请求（{error.reason}）")
            except bili.RoomLookupError:
                self.partial = "直播间信息暂不可用"
                break
        self.check()
        if not self.preview:
            try:
                self.cache.save()
            except (OSError, RuntimeError, ValueError):
                self.cache_error = True
        rows = self.results()
        identified = sum(bool(row["room_id"]) for row in rows)
        self.update(f"已识别 {identified} 个直播间，待识别 {len(rows)-identified} 人", 100)
        return rows
