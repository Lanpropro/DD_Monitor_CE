"""Bilibili's recent room messages, fetched once by a background worker."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import requests

from . import bili
from .bili_request_policy import policy, request_json
from .danmaku import _filter_medal, _glory_level, _medal_info
from .danmaku_focus import avatar_url
from .danmaku_level_filter import identity, level_number


HISTORY_API = 'https://api.live.bilibili.com/xlive/web-room/v1/dM/gethistory'
BEIJING = timezone(timedelta(hours=8))


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _timestamp(item):
    seconds = level_number(_mapping(item.get('check_info')).get('ts'))
    if seconds:
        return seconds
    try:
        local = datetime.strptime(item.get('timeline'), '%Y-%m-%d %H:%M:%S')
    except (TypeError, ValueError):
        return 0
    return int(local.replace(tzinfo=BEIJING).timestamp())


def _medals(item, user, guard):
    # History can carry the web user block or just the older DANMU_MSG medal array.
    message = SimpleNamespace()
    if 'medal' in user:
        message.mode_info = {'user': user}
    elif isinstance(item.get('medal'), list):
        old = item['medal']
        message.medal_name = old[1] if len(old) >= 2 and (len(old) < 12 or old[11] in (1, '1')) else ''
        if message.medal_name:
            message.medal_level = level_number(old[0])
            message.medal_room_id = old[3] if len(old) > 3 else None
            message.mcolor = level_number(old[4]) if len(old) > 4 else None
            message.medal_owner_uid = old[12] if len(old) > 12 else None
    medal = _medal_info(message)
    if medal and guard in (1, 2, 3):
        medal['bili_guard_level'] = guard
    return medal, _filter_medal(message, user)


def parse_history(data, room_id, *, real_room_id='', anchor_uid=None) -> list[dict]:
    """Merge ordinary and moderator messages in chronological order."""
    events = []
    seen = set()
    for group in ('room', 'admin'):
        items = _mapping(data).get(group)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            user = _mapping(item.get('user'))
            base = _mapping(user.get('base'))
            icon = _mapping(item.get('emoticon'))
            text = item.get('text') or icon.get('text')
            if not isinstance(text, str) or not text.strip():
                continue
            uid = identity(item.get('uid')) or identity(user.get('uid'))
            timestamp = _timestamp(item)
            message_id = str(item.get('id_str') or '')
            key = message_id or (uid, timestamp, text)
            if key in seen:
                continue
            if message_id or (uid and timestamp):
                seen.add(key)
            guard = level_number(item.get('guard_level'))
            medal, fan_medal = _medals(item, user, guard)
            inline = {name: url for name, value in _mapping(item.get('emots')).items()
                      if name and (url := avatar_url(_mapping(value).get('url')))}
            events.append({
                'kind': 'danmaku', 'room_id': str(room_id), 'platform': 'bilibili',
                'message_id': message_id, 'timestamp': timestamp, 'uid': uid,
                'uname': str(item.get('nickname') or base.get('name') or ''),
                'face': avatar_url(base.get('face')), 'text': text, 'medal': medal,
                'bili_room_id': identity(real_room_id) or identity(room_id),
                'bili_anchor_uid': identity(anchor_uid), 'bili_guard_level': guard,
                'bili_admin': level_number(item.get('isadmin')) == 1 or group == 'admin',
                'bili_fan_medal': fan_medal, 'bili_glory_level': _glory_level(user, item),
                'dm_type': level_number(item.get('dm_type')) or 0,
                'emoticon_unique': str(icon.get('emoticon_unique') or ''),
                'emoticon': avatar_url(icon.get('url')), 'emoticons': inline,
                'bilibili_inline_emoji': bool(inline),
            })
    return sorted(events, key=lambda event: event['timestamp'])


def fetch_history(room_id: str, *, cancelled=None) -> list[dict]:
    """Resolve short IDs but keep the panel's original room ID on all events."""
    if not identity(room_id):
        return []
    policy.check('danmaku-history')
    real_id, owner = bili._resolve_room_identity(room_id, timeout=4)
    if not identity(real_id) or (cancelled and cancelled()):
        return []
    payload = request_json('danmaku-history', requests.get, HISTORY_API,
                           params={'roomid': real_id, 'room_type': 0}, headers=bili.HEADERS,
                           cookies=bili._cookies(), timeout=4)
    if _mapping(payload).get('code') != 0:
        return []
    return parse_history(payload.get('data'), room_id, real_room_id=real_id, anchor_uid=owner)
