"""Local display rules for Bilibili fan-medal and live glory levels."""

SETTING = 'bili_danmaku_levels'
MAX_LEVEL = 9999


def level_number(value):
    if type(value) is int:
        return value if value >= 0 else None
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 10:
        return int(value)
    return None


def identity(value):
    if type(value) is int:
        return str(value) if value > 0 else ''
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 20:
        return identity(int(value))
    return ''


def _threshold(value):
    number = level_number(value)
    return number if number is not None and number <= MAX_LEVEL else None


def normalize_row(row):
    if not isinstance(row, dict):
        return {}
    result = {}
    medal = row.get('medal')
    if isinstance(medal, dict) and (minimum := _threshold(medal.get('minimum'))) is not None:
        result['medal'] = {'minimum': minimum}
        if medal.get('hide_unworn') is True:
            result['medal']['hide_unworn'] = True
    if (glory := _threshold(row.get('glory'))) is not None:
        result['glory'] = glory
    return result


def normalize_rules(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    if isinstance(value.get('merge_identical'), bool):
        result['merge_identical'] = value['merge_identical']
    defaults = normalize_row(value.get('global'))
    medal = defaults.get('medal', {})
    if medal and not (medal['minimum'] or medal.get('hide_unworn')):
        defaults.pop('medal')
    if not defaults.get('glory'):
        defaults.pop('glory', None)
    if defaults:
        result['global'] = defaults
    rooms = value.get('rooms')
    if isinstance(rooms, dict):
        # An explicitly added room can inherit both global rules.
        saved = {rid: row for key, rules in rooms.items()
                 if (rid := identity(key)) and ((row := normalize_row(rules)) or rules == {})}
        if saved:
            result['rooms'] = saved
    return result


def medal_belongs_here(event, medal, room_id, source_room):
    owner = identity(medal.get('owner_uid'))
    anchor = identity(event.get('bili_anchor_uid'))
    if owner and anchor:
        return owner == anchor
    medal_room = identity(medal.get('room_id'))
    return medal_room in (room_id, source_room) if medal_room else None


def _blocks_medal(event, rule, room_id, source_room):
    if not isinstance(rule, dict):
        return False
    minimum = _threshold(rule.get('minimum'))
    hide_unworn = rule.get('hide_unworn') is True
    if minimum is None or not (minimum or hide_unworn):
        return False
    medal = event.get('bili_fan_medal')
    if not isinstance(medal, dict):
        return False
    if medal.get('worn') is False:
        return hide_unworn
    belongs_here = medal_belongs_here(event, medal, room_id, source_room)
    if belongs_here is None:
        return False
    if not belongs_here:
        return hide_unworn
    level = level_number(medal.get('level'))
    return level is not None and level < minimum


def bili_levels_blocked(event, room_id, value):
    if not isinstance(value, dict) or not value:
        return False
    source_room = identity(room_id)
    room_id = identity(event.get('bili_room_id')) or source_room
    if not room_id:
        return False
    defaults = value.get('global')
    defaults = defaults if isinstance(defaults, dict) else {}
    rooms = value.get('rooms')
    local = (rooms.get(room_id) or rooms.get(source_room)) if isinstance(rooms, dict) else None
    local = local if isinstance(local, dict) else {}
    glory = level_number(event.get('bili_glory_level'))
    minimum = _threshold(local.get('glory', defaults.get('glory')))
    return bool((minimum and glory is not None and glory < minimum)
                or _blocks_medal(event, local.get('medal', defaults.get('medal')), room_id, source_room))
