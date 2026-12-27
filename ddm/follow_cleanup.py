"""Local follow removal, capture safeguards and session-only undo."""
from weakref import ref

from .follow_cleanup_ui import ConfirmRemoval


def _alert_ids(host):
    return {rid for rid, row in host.settings.get('streamer_defaults', {}).items()
            if row.get('windows_live_notice')}


def _groups(host):
    def tile_ids(tiles):
        return {str(tile.room.get('room_id')) for tile in tiles if tile.room}

    memory = host.wall_replay.memory
    capture = {str(session.room_id) for session in host.recorder.sessions.values()}
    capture.update(tile_ids(host._pending_capture))
    capture.update(memory.instant)
    return {
        'capture': capture,
        'playing': tile_ids(host.wall.tiles) | tile_ids(host.picture_in_picture.parallel_tiles),
        'pinned': set(host.sidebar.pinned),
        'alerts': _alert_ids(host),
    }


def _restore_order(current, previous, restored):
    """Insert only restored IDs next to surviving neighbours; keep later edits."""
    current = [rid for rid in current if rid not in restored]
    present = set(current)
    after = {}
    anchor = None
    for rid in previous:
        if rid in present:
            anchor = rid
        elif rid in restored:
            after.setdefault(anchor, []).append(rid)
    merged = after.get(None, [])
    for rid in current:
        merged.append(rid)
        merged.extend(after.get(rid, ()))
    return merged


class FollowCleanup:
    def __init__(self, host):
        self.host = host
        self.last = None
        host.sidebar.follow_alerts = lambda: _alert_ids(host)

    def import_action(self, added):
        # A later follow of the same room is a different card, outside this import.
        imported = {id(room) for room in added}
        cards = [ref(item) for item in self.host.sidebar.items() if id(item.room) in imported]

        def undo_import():
            current = set(self.host.sidebar.items())
            rooms = [item.room for card in cards if (item := card()) in current]
            self.confirm(rooms, importing=True)

        return undo_import

    def _busy(self):
        if self.host._closing:
            return True
        if getattr(self.host, '_follow_import_timer', None) is not None:
            from .online_ui import show_result
            show_result(self.host, '正在导入关注，请在完成后重试')
            return True
        return False

    def confirm(self, rooms, *, importing=False):
        from .online_ui import show_result
        host = self.host
        sidebar = host.sidebar
        if self._busy():
            return
        if not rooms:
            show_result(host, '本次新增的关注已不在列表中')
            return
        # Qt transports the list as values. Track the actual cards across the modal loop.
        cards = set(sidebar.items())
        dialog = ConfirmRemoval(sidebar, rooms, _groups(host), importing=importing)
        try:
            if not dialog.exec() or self._busy():
                return
            # The modal loop can receive new status, recording and catalog events.
            requested = dialog.chosen_ids()
            safe = requested & dialog.chosen_ids(_groups(host))
            current = sidebar.items() if importing else sidebar.visible_items()
            removed = [item.room for item in current if item in cards and str(item.room['room_id']) in safe]
        finally:
            dialog.deleteLater()
        if not removed:
            show_result(host, '选中的关注已变化或受到保护，未移除')
            return

        token = object()
        self.last = (token, removed, list(sidebar.import_order), list(sidebar.custom_order),
                     list(sidebar.pinned), {f['id']: list(f['rooms']) for f in sidebar.folders},
                     set(sidebar._folder_pending))
        if sidebar.select_mode:
            sidebar.set_select_mode(False)
        host.remove_rooms(removed)
        sidebar.undo_follow_removal = lambda: self.restore(token)
        message = f'已移除 {len(removed)} 个本地关注'
        if len(removed) < len(rooms):
            message += f'，保留 {len(rooms) - len(removed)} 个'
        show_result(host, message, action_text='撤销移除', on_click=sidebar.undo_follow_removal)

    def restore(self, token):
        from .online_ui import show_result
        host = self.host
        sidebar = host.sidebar
        if self._busy():
            return
        if not self.last or self.last[0] is not token:
            show_result(host, '这次移除已撤销或已过期，只能撤销最近一次移除')
            return
        _, removed, imported, custom, pinned, folders, pending = self.last
        self.last = sidebar.undo_follow_removal = None
        if len(removed) > 8:
            show_result(host, f'正在恢复 {len(removed)} 个关注…')

        def finish(added):
            self._finish_restore(added, imported, custom, pinned, folders, pending)

        host.account_control.add_follow_batches(removed, finish)

    def _finish_restore(self, added, imported, custom, pinned, folders, pending):
        from .online_ui import show_result
        host = self.host
        sidebar = host.sidebar
        current = {id(room) for room in sidebar.rooms()}
        added = [room for room in added if id(room) in current]
        ids = {str(room['room_id']) for room in added}
        if ids:
            sidebar._folder_pending.difference_update(ids - pending)
            for folder in sidebar.folders:
                previous = folders.get(folder['id'], ())
                folder['rooms'] = _restore_order(folder['rooms'], previous, ids)
            sidebar.import_order = _restore_order(sidebar.import_order, imported, ids)
            sidebar.custom_order = _restore_order(sidebar.custom_order, custom, ids)
            sidebar.apply_pins(_restore_order(sidebar.pinned, pinned, ids))
            host.load_avatars_for(added)
            host._refresh_meta()
            host._save_timer.start()
        show_result(host, f'已恢复 {len(added)} 个关注' if added else '这些主播已经在关注列表中')
