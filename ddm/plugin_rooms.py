"""Shared read-only room data and bounded leases on the host chat clients."""
from collections import deque
import time

from .danmaku_filter import event_blocked, platform_name
from .danmaku_sources import is_live_danmaku_source
from .follow_folders import assign_folders, smart_members

ROOM_FIELDS = ('uname', 'title', 'face', 'cover_url', 'banner_url', 'area', 'area_name',
               'live_start_ts', 'viewers', 'online', 'online_text', 'popularity', 'display_room_id')
CHAT_FIELDS = ('kind', 'text', 'uname', 'uid', 'message_id', 'timestamp', 'price', 'id',
               'gift_name', 'num', 'guard_level', 'platform', 'room_id', 'self_sent')


def public(row, keys):
    return {key: value for key in keys if isinstance(value := row.get(key), (bool, int, str, float))}


def valid_room_id(manager, rid):
    return (rid.isascii() and rid.isdigit() and 0 < len(rid) <= 20 and int(rid) > 0
            or ':' in rid and manager.platform_for(rid) is not None)


class RoomFeed:
    def __init__(self, manager):
        self.manager = manager
        self.host = manager.window
        self.watchers = {}
        self.history = {}
        self.details = {}
        self.previous = {}
        self.groups = ()
        self.order = ()
        sidebar = self.host.sidebar
        for name in ('orderChanged', 'foldersChanged', 'membershipChanged'):
            signal = getattr(sidebar, name, None)
            if signal is not None:
                signal.connect(self.refresh)
        recorder = getattr(self.host, 'recorder', None)
        if hasattr(recorder, 'changed'):
            recorder.changed.connect(self._recording_changed)
        self.refresh(initial=True)

    def _recording_changed(self, tile):
        self.refresh()

    def wanted(self, kind='chat'):
        return {room for leases in self.watchers.values() for room, flags in leases.items() if kind in flags}

    def record(self, room, event):
        if room in self.history:
            if event.get('kind') == 'super_chat_delete':
                ids = {str(value) for value in event.get('ids', ())}
                self.history[room] = deque((entry for entry in self.history[room]
                                            if str(entry[1].get('id')) not in ids), maxlen=50)
                return
            self.history[room].append((time.monotonic(), dict(event)))

    def update_stats(self, rows):
        for rid, values in rows.items():
            self.details.setdefault(rid, {}).update(public(values, ('online', 'online_text', 'popularity')))
        self.refresh()

    def refresh(self, *, initial=False, status=None):
        if self.manager._unloaded or getattr(self.host, '_closing', False):
            return
        host = self.host
        followed = host.sidebar.rooms()
        folders = host.sidebar.folder_state()
        pending = getattr(host.sidebar, '_folder_pending', ())
        assigned = assign_folders(followed, folders, pending)
        groups = tuple((f['id'], f['name'], f['type'], tuple(sorted(
            smart_members(followed, folders, f, pending) if f['type'] == 'smart'
            else (rid for rid in assigned if assigned[rid] == f['id'])))) for f in folders)
        monitor = {}
        if hasattr(host, 'capture_control') and hasattr(host, 'auto_recording'):
            monitor = {str(item.room_id): item.state for item in host.capture_control.monitor_rows()}
        rooms = {str(t.room['room_id']): t.room for t in host.wall.tiles if t.room.get('room_id')}
        rooms.update((str(item['room_id']), item) for item in followed)
        for rid in self.wanted('stats'):
            rooms.setdefault(rid, {'room_id': rid})
        current = {}
        for rid, room in rooms.items():
            extra = self.details.setdefault(rid, {})
            if status and rid in status:
                info = status[rid]
                extra.update(public(info, ROOM_FIELDS))
                extra['live'] = info.get('live') if info.get('live_known', True) else None
                if not info.get('live'):
                    for key in ('live_start_ts', 'online', 'online_text', 'popularity'):
                        extra.pop(key, None)
            values = {**public(room, ROOM_FIELDS), **extra}
            current[rid] = dict(room_id=rid, platform=platform_name(rid), followed=rid in assigned,
                                group_id=assigned.get(rid), monitor=monitor.get(rid),
                                live=(room.get('live', extra.get('live')) if room.get('live_known', True) else None),
                                **{key: values.get(key) for key in ROOM_FIELDS})
        previous, self.previous = self.previous, current
        before, self.groups = self.groups, groups
        old_order, self.order = self.order, tuple(assigned)
        for rid in self.details.keys() - current.keys():
            self.details.pop(rid)
        if not initial:
            removed = previous.keys() - current.keys()
            if removed:
                for rid in removed - self.wanted():
                    self.history.pop(rid, None)
            if before != groups or old_order != self.order:
                self.manager.emit('follows.changed', room_ids=tuple(assigned))
            for rid in previous.keys() | current.keys():
                if previous.get(rid) != current.get(rid):
                    self.manager.emit('room.changed', room_id=rid, room=current.get(rid))


class PluginRooms:
    def __init__(self, context):
        self.context = context
        manager = context.manager
        if manager._room_feed is None:
            manager._room_feed = RoomFeed(manager)
        self.feed = manager._room_feed
        self.leases = self.feed.watchers[context] = {}

    def info(self, room_id):
        self.context._require_gui()
        row = self.feed.previous.get(str(room_id))
        if not row:
            return None
        start = row['live_start_ts']
        elapsed = max(0, int(time.time() - start)) if row['live'] and isinstance(start, (int, float)) and start > 0 else None
        return dict(row, live_seconds=elapsed)

    def follows(self):
        self.context._require_gui()
        return tuple(self.info(key) for key in self.feed.order)

    def groups(self):
        self.context._require_gui()
        return tuple(dict(id=key, name=name, type=kind, rooms=rooms)
                     for key, name, kind, rooms in self.feed.groups)

    def watch(self, room_id, *, chat=True, stats=False):
        host = self.context._require_gui()
        rid = str(room_id)
        room = next((item for item in host.sidebar.rooms() if str(item['room_id']) == rid), None)
        if not room:
            room = next((tile.room for tile in host.wall.tiles if str(tile.room.get('room_id')) == rid), None)
        if not room and valid_room_id(self.context.manager, rid):
            room = {'room_id': rid}
        if not room or (chat and not is_live_danmaku_source(room)) or not (chat or stats):
            raise ValueError('Unknown or unavailable room')
        before = self.feed.wanted()
        if len(before | self.feed.wanted('stats') | {rid}) > 32:
            raise RuntimeError('Room subscription limit reached')
        self.leases[rid] = {key for key, active in (('chat', chat), ('stats', stats)) if active}
        self._sync(before)
        self.feed.refresh()
        return self.status(rid)

    def _sync(self, before):
        after = self.feed.wanted()
        for room in after - before:
            self.feed.history[room] = deque(maxlen=50)
        for room in before - after:
            self.feed.history.pop(room, None)
        if before != after and not self.context.manager._unloaded:
            self.feed.host.sync_danmaku()

    def unwatch(self, room_id):
        self.context._require_gui()
        before = self.feed.wanted()
        result = self.leases.pop(str(room_id), None)
        self._sync(before)
        self.feed.refresh()
        return result is not None

    def status(self, room_id):
        host = self.context._require_gui()
        rid = str(room_id)
        tile = next((t for t in host.wall.tiles if str(t.room.get('room_id')) == rid), None)
        status = host._danmaku_status.get(rid)
        return dict(watching='chat' in self.leases.get(rid, ()), has_client=rid in host._danmaku_clients,
                    status=status, video_enabled=bool(tile and tile.danmaku_button.isChecked()))

    def reconnect(self, room_id):
        host = self.context._require_gui()
        rid = str(room_id)
        if 'chat' not in self.leases.get(rid, ()) or rid in host._danmaku_clients:
            return False
        return host._ensure_danmaku_client(rid) is not None

    def blocked(self, room_id, event):
        return event_blocked(event, str(room_id), self.context._require_gui().settings)

    def recent(self, room_id):
        self.context._require_gui()
        rid = str(room_id)
        if 'chat' not in self.leases.get(rid, ()):
            return ()
        cutoff = time.monotonic() - 180
        return tuple(public(event, CHAT_FIELDS) for stamp, event in self.feed.history.get(rid, ())
                     if stamp >= cutoff and not self.blocked(rid, event))

    def close(self):
        before = self.feed.wanted()
        self.feed.watchers.pop(self.context, None)
        self.leases.clear()
        self._sync(before)
        self.feed.refresh()
