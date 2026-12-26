"""Versioned backup of host preferences and followed rooms, without login data."""
from copy import deepcopy
import json
import logging
import os
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile
from uuid import NAMESPACE_URL, uuid5

from .config import DEFAULT_SETTINGS, STATE_VERSION
from .follow_folders import SORT_MODES, default_folder, normalize_folders
from .shortcut_actions import DEFAULT_SHORTCUTS
from .streamer_defaults import room_defaults

FORMAT = 'DDMonitorCE.settings-and-follows'
VERSION = 1
MAX_BYTES = 16 * 1024 * 1024
LOCAL_SETTINGS = {'screenshot_dir', 'recording_dir', 'skin_background', 'skin_parts',
                  'skin_package_owner', 'skin_background_override', 'skin_mask_override', 'skin_sidebar_override'}
OPTIONAL_SETTINGS = {
    'tile_context_menu': list, 'tray_context_menu': list, 'input_context_menu': list, 'volume_normalization_curve': dict,
    'super_chat_position': list, 'super_chat_panel_position': list, 'super_chat_scale_curve': list,
    'video_danmaku_scale_curve': list,
}
ROOM_FIELDS = ('uname', 'title', 'platform', 'playback_mode', 'display_room_id',
               'anchor_uid', 'sec_uid', 'resolved_room_id')
ORDER_FIELDS = ('rooms', 'import_order', 'custom_order', 'pinned')


def _room_id(value):
    return (isinstance(value, str) and 0 < len(value) <= 512 and value.isprintable()
            and re.fullmatch(r'[0-9]+|[a-zA-Z][a-zA-Z0-9_.-]*:[^\s/\\?&=#]+', value) is not None)


def _strings(values):
    if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
        raise ValueError('备份中的列表格式无效。')
    return list(dict.fromkeys(values))


def _object(value):
    if not isinstance(value, dict):
        raise ValueError('备份的数据结构无效。')
    return value


def _setting_shape(key, value):
    if value is None:
        return True
    if key in ('tile_context_menu', 'tray_context_menu', 'input_context_menu'):
        return all(isinstance(row, dict) and isinstance(row.get('id'), str) for row in value)
    if key in ('super_chat_position', 'super_chat_panel_position'):
        return len(value) == 2 and all(type(coordinate) in (int, float) and 0 <= coordinate <= 1
                                       for coordinate in value)
    return True


def _settings(values):
    result = {}
    for key, value in _object(values).items():
        if key not in DEFAULT_SETTINGS or key in LOCAL_SETTINGS:
            continue
        default = DEFAULT_SETTINGS[key]
        valid = (value is None or type(value) is OPTIONAL_SETTINGS.get(key)) if default is None else (
            type(value) is type(default))
        if (not valid or type(value) is int and not -(2**31) <= value < 2**31
                or not _setting_shape(key, value)):
            raise ValueError(f'备份中的设置格式无效：{key}')
        if key == 'streamer_defaults':
            value = {room: {**room_defaults({'streamer_defaults': value}, room),
                            **({'name': row['name']} if isinstance(row.get('name'), str) else {})}
                     for room, row in value.items() if _room_id(room) and isinstance(row, dict)}
        result[key] = value
    return result


def _shortcuts(values):
    return {key: value for key, value in _object(values).items()
            if key in DEFAULT_SHORTCUTS and isinstance(value, str)}


def _metadata(values, rooms):
    metadata = {}
    for room_id, row in _object(values).items():
        if room_id not in rooms:
            continue
        row = _object(row)
        metadata[room_id] = {key: row[key] for key in ROOM_FIELDS if isinstance(row.get(key), str)}
        if row.get('follow_account_ref') is True:
            metadata[room_id]['follow_account_ref'] = True
    return metadata


def _folders(values, rooms):
    if not isinstance(values, list):
        raise ValueError('备份中的关注文件夹格式无效。')
    folders = []
    for row in values:
        row = _object(row)
        entry = {key: row.get(key) for key in ('id', 'name', 'type', 'sort') if isinstance(row.get(key), str)}
        entry['collapsed'] = row.get('collapsed') is True
        entry['rooms'] = [room for room in _strings(row.get('rooms', [])) if room in rooms]
        if isinstance(icon := row.get('icon'), dict) and icon.get('type') == 'builtin':
            entry['icon'] = icon
        if row.get('type') == 'smart':
            rule = _object(row.get('rule') or {})
            entry['rule'] = {'status': rule.get('status'), 'display': rule.get('display'),
                             'platforms': _strings(rule.get('platforms', []))}
            if 'sources' in rule:
                entry['rule']['sources'] = _strings(rule['sources'])
        folders.append(entry)
    return normalize_folders(folders)


def _follows(rooms, state):
    rooms = list(dict.fromkeys(rooms))
    ids = set(rooms)
    result = {'rooms': rooms}
    for key in ORDER_FIELDS[1:]:
        result[key] = [room for room in _strings(state.get(key, [])) if room in ids]
    result['platform_rooms'] = _metadata(state.get('platform_rooms', {}), ids)
    result['follow_folders'] = _folders(state.get('follow_folders', []), ids)
    sort = state.get('sort')
    result['sort'] = sort if isinstance(sort, str) and sort in dict(SORT_MODES) else 'custom'
    return result


def make_backup(state):
    source = {key: list(state.get(key) or []) for key in ORDER_FIELDS}
    source['platform_rooms'] = dict(state.get('platform_rooms') or {})
    for platform in (state.get('suspended_platform_rooms') or {}).values():
        source['platform_rooms'].update(platform.get('platform_rooms') or {})
        for key in ORDER_FIELDS:
            source[key].extend(row['room_id'] for row in platform.get(key, ()))
    source['follow_folders'] = state.get('follow_folders') or []
    source['sort'] = state.get('sort')
    rooms = [room for room in source['rooms'] if _room_id(room)]
    return {'format': FORMAT, 'version': VERSION, 'settings': _settings(state.get('settings') or {}),
            'shortcuts': _shortcuts((state.get('ui') or {}).get('shortcuts') or {}),
            'follows': _follows(rooms, source)}


def _invalid_number(_value):
    raise ValueError('备份中包含无效数值。')


def read_backup(path):
    with Path(path).open('rb') as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('备份文件过大。')
    try:
        payload = _object(json.loads(data, parse_constant=_invalid_number))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError('无法读取备份文件，请选择软件导出的 JSON 备份。') from error
    if payload.get('format') != FORMAT or type(payload.get('version')) is not int or payload['version'] != VERSION:
        raise ValueError('此文件不是受支持的 DD 监控室备份。')
    follows = _object(payload.get('follows'))
    rooms = _strings(follows.get('rooms'))
    if not all(map(_room_id, rooms)):
        raise ValueError('备份中包含无效的直播间标识。')
    return {'format': FORMAT, 'version': VERSION, 'settings': _settings(payload.get('settings')),
            'shortcuts': _shortcuts(payload.get('shortcuts')), 'follows': _follows(rooms, follows)}


def _merge_folders(existing, imported, added):
    folders = normalize_folders(existing)
    by_id = {folder['id']: folder for folder in folders}
    local_default = default_folder(folders)['id']
    mapping = {}
    created = set()
    for folder in imported:
        source_id = folder['id']
        if folder['type'] == 'unclassified':
            mapping[source_id] = local_default
            continue
        key = source_id
        if key in by_id and by_id[key]['type'] != folder['type']:
            key = uuid5(NAMESPACE_URL, f'{FORMAT}:{source_id}:{folder["type"]}').hex
        mapping[source_id] = key
        if key not in by_id:
            target = dict(folder, id=key, rooms=[])
            folders.append(target)
            by_id[key] = target
            created.add(key)
    for folder in imported:
        key = mapping[folder['id']]
        target = by_id[key]
        if folder['type'] != 'smart':
            target['rooms'].extend(room for room in folder['rooms'] if room in added)
        elif key in created:
            rule = folder['rule']
            target['rule'] = dict(rule, sources=[mapping.get(source, source) for source in rule['sources']])
    return normalize_folders(folders)


def merge_backup(state, backup):
    restored = deepcopy(state)
    restored.setdefault('version', STATE_VERSION)
    restored['settings'] = {**(restored.get('settings') or {}), **backup['settings']}
    ui = dict(restored.get('ui') or {})
    ui['shortcuts'] = {**(ui.get('shortcuts') or {}), **backup['shortcuts']}
    restored['ui'] = ui
    follows = backup['follows']
    local_rooms = restored.get('rooms') or []
    present = set(local_rooms)
    for platform in (restored.get('suspended_platform_rooms') or {}).values():
        present.update(row['room_id'] for row in platform.get('rooms', ()))
    added = [room for room in follows['rooms'] if room not in present]
    additions = set(added)
    for key in ORDER_FIELDS:
        original = restored.get(key) or []
        imported = [room for room in follows[key] if room in additions]
        if key in ('import_order', 'custom_order'):
            original = [*original, *local_rooms]
            imported.extend(added)
        restored[key] = list(dict.fromkeys([*original, *imported]))
    metadata = dict(restored.get('platform_rooms') or {})
    restored['platform_rooms'] = metadata
    for room in added:
        if room in follows['platform_rooms']:
            metadata.setdefault(room, follows['platform_rooms'][room])
    folders = restored.get('follow_folders') or []
    restored['follow_folders'] = (_merge_folders(folders, follows['follow_folders'], additions)
                                  if folders or present else deepcopy(follows['follow_folders']))
    restored.setdefault('sort', follows['sort'])
    return restored


def _write_json(path, values, *, portable=False):
    text = json.dumps(values, ensure_ascii=False, allow_nan=False, indent=2)
    if portable and len(text.encode('utf-8')) > MAX_BYTES:
        raise ValueError('备份文件过大。')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                prefix='.ddm-backup-', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(text)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def pending_path(config_path):
    return Path(config_path).with_name('pending-settings-restore.json')


def export_backup(path, state, config_path):
    path = Path(path)
    protected = (Path(config_path), Path(str(config_path) + '.bak'), pending_path(config_path))
    if path.resolve() in {item.resolve() for item in protected}:
        raise ValueError('请选择其他保存位置，避免覆盖软件正在使用的配置或待导入文件。')
    payload = make_backup(state)
    _write_json(path, payload, portable=True)
    return len(payload['follows']['rooms'])


def stage_restore(config_path, backup):
    _write_json(pending_path(config_path), backup, portable=True)


def restore_pending(config_path, state):
    pending = pending_path(config_path)
    if not pending.is_file():
        return state
    backup = read_backup(pending)
    restored = merge_backup(state, backup)
    config_path = Path(config_path)
    if config_path.is_file():
        shutil.copyfile(config_path, str(config_path) + '.bak')
    _write_json(config_path, restored)
    try:
        pending.unlink(missing_ok=True)
    except OSError:
        logging.warning('已恢复备份，无法清理暂存文件：%s', pending, exc_info=True)
    return restored
