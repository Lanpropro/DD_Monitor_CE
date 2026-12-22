"""Local Bilibili activity. Never infer a local action from a room broadcast."""
import sys
import time

from .watch_history_sampling import active_rooms


def room_snapshot(host):
    active = active_rooms(host)
    rooms = {}
    for source, rows in (('followed', host.sidebar.rooms()),
                         ('wall', (tile.room for tile in host.wall.video_slots()))):
        for row in rows:
            rid = str(row.get('room_id') or '')
            if not rid.isdecimal() or row.get('platform', 'bilibili') != 'bilibili':
                continue
            item = rooms.setdefault(rid, dict(room_id=rid, followed=False, wall=False, playing=rid in active))
            item[source] = True
            for key in ('live', 'live_known', 'viewers', 'uname'):
                if row.get(key) is not None:
                    item[key] = row[key]
    return list(rooms.values())


def confirmed(manager, generation, room_id, kind, **details):
    subscribers = [ctx for ctx in tuple(getattr(manager, '_contexts', ()))
                   if ctx._active and ctx._local_activity is not None]
    if not subscribers:
        return
    account = manager.window.account_control.local_bili_account()
    if not account or generation != account['generation']:
        return
    event = dict(details, uid=account['uid'], generation=generation, room_id=str(room_id),
                 kind=kind, ts=time.time_ns() // 1_000_000)
    for ctx in subscribers:
        try:
            ctx._local_activity(event.copy())
        except Exception as error:
            print(f'[插件 {ctx.name}] 本机互动回调失败 {type(error).__name__}', file=sys.stderr)
