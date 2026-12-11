"""Super Chat normalization, expiry and room-local data; no Qt or network dependencies."""
from __future__ import annotations
import time
from dataclasses import dataclass, field
from copy import deepcopy
from urllib.parse import urlparse


DEFAULT_DURATION = 60
DEFAULT_COLLAPSE_DELAY = 3
SC_DURATION_DEFAULTS = {2: 5, 30: DEFAULT_DURATION, 50: 120, 100: 300, 500: 1800, 1000: 3600, 2000: 7200}
MAX_SC_DISPLAY_DURATION = 24 * 60 * 60
SC_HISTORY_LIMIT = 500
DEFAULT_DRAWER_ENTRY_LIMIT = 120
DEFAULT_DRAWER_COLUMNS = 2
MAX_DRAWER_COLUMNS = 3
DEFAULT_DRAWER_COLUMN_WIDTH = 208
MIN_DRAWER_COLUMN_WIDTH = 160
MAX_DRAWER_COLUMN_WIDTH = 1200


SC_PRICE_TIERS = (
    (30, '#EDF5FF', '#2A60B2', '#7497CD'),
    (50, '#DBFFFD', '#427D9E', '#7DA4BD'),
    (100, '#FFF1C5', '#E2B52B', '#ECCF75'),
    (500, '#FFEAD2', '#E09443', '#E8AF79'),
    (1000, '#FFE7E4', '#E54D4D', '#EE8B8B'),
    (2000, '#FFD8D8', '#AB1A32', '#C86A7A'),
)


SC_USER_COLOR = '#666666'


SC_PRICE_COLOR = '#333333'


SC_CONTENT_COLOR = '#FFFFFF'


SC_BODY_PADDING = 12


def _price_tier(price):
    amount = _number(price)
    return next((tier for tier in reversed(SC_PRICE_TIERS) if amount >= tier[0]), SC_PRICE_TIERS[0])


def _duration_tier(price: int) -> int:
    return price if price in SC_DURATION_DEFAULTS else _price_tier(price)[0]


def super_chat_palette(price):
    tier = _price_tier(price)
    return dict(zip(('background_color', 'background_bottom_color', 'background_price_color'), tier[1:]))


def order_super_chats(chats):
    ordered = sorted(chats, key=lambda item: (-_number(item.get('price')),
                     _number(item.get('start_time')), str(item.get('id') or '')))
    return ordered


def _text(value) -> str:
    return str(value or "").strip()


def _number(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def drawer_columns(value) -> int:
    return max(1, min(MAX_DRAWER_COLUMNS, _number(value, DEFAULT_DRAWER_COLUMNS)))


def drawer_column_width(value) -> int:
    return max(MIN_DRAWER_COLUMN_WIDTH, min(MAX_DRAWER_COLUMN_WIDTH, _number(value, DEFAULT_DRAWER_COLUMN_WIDTH)))


def drawer_entry_limit(value) -> int:
    return max(1, min(SC_HISTORY_LIMIT, _number(value, DEFAULT_DRAWER_ENTRY_LIMIT)))


def sc_duration_overrides(values) -> dict[str, int]:
    if not isinstance(values, dict):
        return {}
    result = {}
    for price, default in SC_DURATION_DEFAULTS.items():
        duration = values.get(str(price))
        if type(duration) is int and 0 < duration <= MAX_SC_DISPLAY_DURATION and duration != default:
            result[str(price)] = duration
    return result


def _hosted_asset_url(value) -> str:
    url = _text(value)
    parsed = urlparse(url)
    return url if parsed.scheme in ("http", "https") and parsed.netloc else ""


def normalize(event: dict, *, source: str = "websocket") -> dict:
    """Turn either a blivedm message or an API entry into one event shape."""
    source = _text(source) or "websocket"
    user = event.get("user_info") if isinstance(event.get("user_info"), dict) else {}
    chat_id = _text(event.get("id") or event.get("super_chat_id"))
    message = _text(event.get("message") or event.get("text"))
    uname = _text(event.get("uname") or user.get("uname"))
    price = _number(event.get("price"))
    start = _number(event.get("start_time"))
    end = _number(event.get("end_time"))
    now = int(time.time())
    duration = max(0, _number(event.get("time"))) or SC_DURATION_DEFAULTS[_duration_tier(price)]
    if start <= 0:
        start = max(0, min(now, end - duration)) if end > 0 else now
    if end <= start:
        end = start + duration
    face = _text(event.get("face") or user.get("face"))
    if face.startswith("//"):
        face = "https:" + face
    return {
        "kind": "super_chat",
        "super_chat_id": chat_id,
        "id": chat_id,
        "uid": _text(event.get("uid") or user.get("uid")),
        "uname": uname,
        "text": message,
        "message": message,
        "price": price,
        "start_time": start,
        "end_time": end,
        "time": max(0, end - now),
        "face": face,
        "guard_level": _number(event.get("guard_level") or user.get("guard_level")),
        "user_level": _number(event.get("user_level") or user.get("user_level")),
        **super_chat_palette(price),
        "background_image": _hosted_asset_url(event.get("background_image")),
        "background_icon": _hosted_asset_url(event.get("background_icon")),
        "message_trans": _text(event.get("message_trans")),
        "source": source,
    }


@dataclass
class SuperChatStore:
    """Room-local active and recent expired chats, keyed by Super Chat ID."""

    items: dict[str, dict] = field(default_factory=dict)
    removed: set[str] = field(default_factory=set)
    dismissed: set[str] = field(default_factory=set)
    history: dict[str, dict] = field(default_factory=dict)
    duration_overrides: dict[str, int] = field(default_factory=dict, kw_only=True)
    _arrival_order: dict[str, int] = field(default_factory=dict, init=False)
    _next_arrival: int = field(default=0, init=False)

    def upsert(self, event: dict, *, archive_expired=True) -> dict:
        source = _text(event.get("source")) or "websocket"
        item = normalize(event, source=source)
        if not item["super_chat_id"]:
            item["super_chat_id"] = item["id"] = f"{item['uid']}:{item['start_time']}"
        chat_id = item["super_chat_id"]
        if chat_id in self.removed or chat_id in self.history:
            return item
        current = self.items.get(chat_id)
        if current is None:
            self._arrival_order[chat_id] = self._next_arrival
            self._next_arrival += 1
        else:
            # 快照只补实时事件缺的字段，不能覆盖刚收到的内容。
            if source == "snapshot" and current.get("source") == "websocket":
                item = {**item, **deepcopy(current), "face": current.get("face") or item["face"]}
            else:
                item = {**deepcopy(current),
                        **{key: value for key, value in item.items()
                           if value not in ("", 0)}}
        if self._end_time(item) > time.time():
            self.items[chat_id] = item
        elif current is None:
            if archive_expired:
                self._archive(item)
            else:
                del self._arrival_order[chat_id]
        return item

    def remove(self, ids) -> None:
        for chat_id in ids or ():
            chat_id = _text(chat_id)
            self.removed.add(chat_id)
            self.items.pop(chat_id, None)
            self.history.pop(chat_id, None)
            self._arrival_order.pop(chat_id, None)
            self.dismissed.discard(chat_id)

    def dismiss(self, chat_id) -> None:
        """Hide one message locally without sending a moderation request."""
        self.dismissed.add(_text(chat_id))

    def _chronological(self, chat):
        return chat["start_time"], self._arrival_order[chat["id"]]

    def _end_time(self, chat):
        if self.duration_overrides:
            duration = self.duration_overrides.get(str(_duration_tier(chat["price"])))
            if duration is not None and chat["start_time"] > 0:
                return chat["start_time"] + duration
        return chat["end_time"]

    def _archive(self, chat) -> None:
        self.history[chat["id"]] = dict(chat, end_time=self._end_time(chat))
        if len(self.history) > SC_HISTORY_LIMIT:
            earliest = min(self.history.values(), key=self._chronological)
            del self.history[earliest["id"]]
            del self._arrival_order[earliest["id"]]

    def expire(self, now: float | None = None, *, keep_history=True) -> bool:
        discarded_history = not keep_history and bool(self.history)
        if discarded_history:
            for chat_id in self.history:
                del self._arrival_order[chat_id]
            self.history.clear()
        now = time.time() if now is None else now
        expired = [key for key, item in self.items.items()
                   if self._end_time(item) <= now]
        for key in expired:
            chat = self.items.pop(key)
            if keep_history:
                self._archive(chat)
            else:
                del self._arrival_order[key]
            self.dismissed.discard(key)
        return bool(expired) or discarded_history

    def active(self, now: float | None = None) -> list[dict]:
        now = time.time() if now is None else now
        chats = [dict(deepcopy(item), end_time=self._end_time(item)) for item in self.items.values()
                 if self._end_time(item) > now and item['id'] not in self.dismissed]
        return order_super_chats(chats)

    def timeline(self, active: list[dict]) -> list[dict]:
        return sorted([*self.history.values(), *active], key=self._chronological)


def format_price(price) -> str:
    return f"¥{_number(price):,}"


def remaining_seconds(end_time, now: float | None = None) -> int:
    now = time.time() if now is None else now
    return max(0, _number(end_time) - int(now))


def format_remaining(seconds) -> str:
    seconds = max(0, _number(seconds))
    minutes, rest = divmod(seconds, 60)
    return f"{minutes}:{rest:02d}" if minutes else f"{rest}秒"
