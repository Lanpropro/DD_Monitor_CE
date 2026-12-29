"""Bilibili's read-only room alerts. Never forward participation text or sender data."""
from datetime import datetime
import time

import requests

from .bili_request_policy import request_json


def _number(value):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return 0


def lock_status(info, *, now=None):
    if not isinstance(info, dict) or info.get('is_locked') is not True:
        return ''
    until = _number(info.get('lock_till'))
    if until <= 0 or until >= 2**31 - 1:
        return '直播间已锁定'
    if until <= (time.time() if now is None else now):
        return ''
    return '直播间临时封禁\n至 ' + datetime.fromtimestamp(until).strftime('%m-%d %H:%M')


def _packet_label(data):
    names = [data.get('gift_name')]
    awards = data.get('awards')
    if isinstance(awards, list):
        names.extend(item.get('gift_name') for item in awards if isinstance(item, dict))
    guard = data.get('rp_guard_info')
    if (isinstance(guard, dict) and guard.get('discount_rent')) or any(
            isinstance(n, str) and '券' in n and '舰' in n for n in names):
        return '上舰优惠券'
    if any(n in ('舰长', '舰长红包', '舰长资格', '舰长体验卡') for n in names):
        return '舰长红包'
    return {3: '电池红包', 4: '亲密度红包', 5: '电池红包'}.get(_number(data.get('rp_type')), '红包')


_START = {'ANCHOR_LOT_START', 'POPULARITY_RED_POCKET_START', 'POPULARITY_RED_POCKET_V2_START'}
_END = {'ANCHOR_LOT_END', 'ANCHOR_LOT_AWARD', 'POPULARITY_RED_POCKET_WINNER_LIST',
        'POPULARITY_RED_POCKET_V2_WINNER_LIST'}
COMMANDS = _START | _END | {'ROOM_LOCK', 'CUT_OFF'}


def room_event(cmd, data, room_id, *, now=None):
    if cmd not in COMMANDS or not isinstance(data, dict):
        return None
    target = data.get('room_id') or data.get('roomid')
    if target and str(target) != str(room_id):
        return None
    if cmd in ('ROOM_LOCK', 'CUT_OFF'):
        return dict(kind='bili_room_event', cmd=cmd)
    anchor = cmd.startswith('ANCHOR_LOT_')
    ident = _number(data.get('id') if anchor else data.get('lot_id'))
    if ident <= 0:
        return None
    event = dict(kind='bili_room_event', cmd=cmd, key=('anchor' if anchor else 'packet', ident), until=0)
    if cmd in _END:
        return event
    now = int(time.time()) if now is None else now
    if anchor:
        if _number(data.get('lot_status')) != 0:
            return None
        duration = _number(data.get('time'))
        if duration <= 0:
            return None
        until = (_number(data.get('current_time')) or now) + duration
    else:
        if _number(data.get('lot_status')) == 2 or _number(data.get('start_time')) > now + 5:
            return None
        until = _number(data.get('end_time'))
        if _number(data.get('remove_time')) and _number(data['remove_time']) <= now:
            return None
    if not now < until <= now + 86400:
        return None
    return dict(event, until=until, label='天选时刻' if anchor else _packet_label(data))


def snapshot(room_id):
    """One public lookup on entry. Live events still work when unavailable."""
    from . import bili
    try:
        payload = request_json('room-activities', requests.get,
            'https://api.live.bilibili.com/xlive/lottery-interface/v1/lottery/getLotteryInfoWeb',
            params={'roomid': room_id, 'need_guard': 'true'}, headers=bili.HEADERS, timeout=4)
    except (requests.RequestException, ValueError):
        return []
    if not isinstance(payload, dict) or payload.get('code') != 0 or not isinstance(payload.get('data'), dict):
        return []
    data = payload['data']
    packets = data.get('popularity_red_pocket')
    if isinstance(packets, dict):
        packets = packets.get('list') or packets.get('lot_info') or [packets]
    events = [room_event('ANCHOR_LOT_START', data.get('anchor'), room_id)]
    if isinstance(packets, list):
        events.extend(room_event('POPULARITY_RED_POCKET_V2_START', row, room_id) for row in packets)
    return [row for row in events if row]
