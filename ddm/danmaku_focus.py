"""Local Bilibili focus rules, evaluated only on visible, unblocked chat history."""
from .danmaku_level_filter import MAX_LEVEL, identity, level_number, medal_belongs_here

SETTING = 'bili_danmaku_focus'
ROLES = {'anchor': '主播', 'admin': '房管', 'captain': '舰长', 'admiral': '提督', 'governor': '总督'}
GUARDS = {1: 'governor', 2: 'admiral', 3: 'captain'}


def normalize(value):
    value = value if isinstance(value, dict) else {}
    roles = value.get('roles')
    uids = value.get('uids')
    ids = (identity(uid) for uid in uids) if isinstance(uids, list) else ()
    rules = {'roles': [key for key in ROLES if not isinstance(roles, list) or key in roles],
             'uids': list(dict.fromkeys(uid for uid in ids if uid))}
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


def match_label(event, rules):
    if event.get('kind') != 'danmaku' or event.get('platform') not in ('', None, 'bilibili'):
        return ''
    room = identity(event.get('room_id'))
    source = identity(event.get('bili_room_id')) or room
    if not source:
        return ''
    roles = rules['roles']
    uid = identity(event.get('uid'))
    if 'anchor' in roles and uid and uid == identity(event.get('bili_anchor_uid')):
        return ROLES['anchor']
    if 'admin' in roles and event.get('bili_admin') is True:
        return ROLES['admin']
    guard = GUARDS.get(level_number(event.get('bili_guard_level')))
    if guard in roles:
        return ROLES[guard]
    if uid and uid in rules['uids']:
        return 'UID'
    medal = event.get('bili_fan_medal')
    if (rules['medal'] and isinstance(medal, dict) and medal.get('worn') is not False
            and (level_number(medal.get('level')) or 0) >= rules['medal']
            and medal_belongs_here(event, medal, source, room)):
        return f"粉丝牌 {level_number(medal['level'])}"
    glory = level_number(event.get('bili_glory_level'))
    if rules['glory'] and glory and glory >= rules['glory']:
        return f'荣耀 {glory}'
    return ''
