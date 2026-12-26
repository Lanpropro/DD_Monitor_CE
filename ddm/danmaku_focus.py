"""Local Bilibili focus rules, evaluated only on visible, unblocked chat history."""
from .danmaku_level_filter import MAX_LEVEL, identity, level_number, medal_belongs_here

SETTING = 'bili_danmaku_focus'
ROLES = {'anchor': '主播', 'admin': '房管', 'captain': '舰长', 'admiral': '提督', 'governor': '总督'}
GUARDS = {1: 'governor', 2: 'admiral', 3: 'captain'}


def normalize(value):
    value = value if isinstance(value, dict) else {}
    roles = value.get('roles')
    users = {}
    # Upgrade the original manually entered UID list without losing selections.
    uids = value.get('uids')
    if isinstance(uids, list):
        users.update({uid: {'name': '', 'enabled': True} for key in uids if (uid := identity(key))})
    saved = value.get('users')
    if isinstance(saved, dict):
        for key, item in saved.items():
            if (uid := identity(key)) and isinstance(item, dict):
                users[uid] = {'name': str(item.get('name') or ''), 'enabled': item.get('enabled') is not False}
    rules = {'roles': [key for key in ROLES if not isinstance(roles, list) or key in roles], 'users': users}
    for key in ('medal', 'glory'):
        level = level_number(value.get(key))
        rules[key] = level if level and level <= MAX_LEVEL else 0
    return rules


def normalize_settings(value):
    value = value if isinstance(value, dict) else {}
    rooms = value.get('rooms')
    rooms = rooms if isinstance(rooms, dict) else {}
    return {'global': normalize(value.get('global')),
            'rooms': {rid: normalize(row) for rid, row in rooms.items()
                      if identity(rid) == rid and rid and isinstance(row, dict)}}


def matches(event, rules):
    if event.get('kind') != 'danmaku' or event.get('platform') not in ('', None, 'bilibili'):
        return False
    room = identity(event.get('room_id'))
    source = identity(event.get('bili_room_id')) or room
    if not source:
        return False
    roles = rules['roles']
    uid = identity(event.get('uid'))
    if 'anchor' in roles and uid and uid == identity(event.get('bili_anchor_uid')):
        return True
    if 'admin' in roles and event.get('bili_admin') is True:
        return True
    guard = GUARDS.get(level_number(event.get('bili_guard_level')))
    if guard in roles:
        return True
    if rules['users'].get(uid, {}).get('enabled'):
        return True
    medal = event.get('bili_fan_medal')
    if (rules['medal'] and isinstance(medal, dict) and medal.get('worn') is not False
            and (level_number(medal.get('level')) or 0) >= rules['medal']
            and medal_belongs_here(event, medal, source, room)):
        return True
    glory = level_number(event.get('bili_glory_level'))
    return bool(rules['glory'] and glory and glory >= rules['glory'])
