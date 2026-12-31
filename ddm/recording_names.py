"""Custom filenames for ordinary recording exports and their settings preview."""
from datetime import datetime
from itertools import count
import os
from pathlib import Path, PureWindowsPath
import re

from .encoders import SEGMENT_FORMATS
from .recording_output import output_path, safe_name


_TOKEN = re.compile(r"{{\s*(\w+)\s*}}")
_DEFAULT_FILE = '{{default}}'
_PREVIEW_STEM = '主播名_2026-12-18_21-30-00_123456789'
MAX_FOLDERS = 3


def template_fields(template):
    return [match[1].lower() for match in _TOKEN.finditer(template)]


def split_template(template):
    *folders, filename = template.strip().replace('\\', '/').split('/')
    return folders, '' if filename == _DEFAULT_FILE else filename


def _toggle_part(part, key):
    match = next((m for m in _TOKEN.finditer(part) if m[1].lower() == key), None)
    if match is None:
        return (part + ' ' if part else '') + '{{' + key + '}}'
    left, right = part[:match.start()], part[match.end():]
    if right.startswith((' ', '-', '_')):
        right = right[1:]
    elif left.endswith((' ', '-', '_')):
        left = left[:-1]
    return (left + right).strip()


def toggle_field(template, key, *, folder=False):
    """Change one row of the editor without consuming fields in the other row."""
    folders, filename = split_template(template)
    if folder:
        for index, part in enumerate(folders):
            if key in template_fields(part):
                remaining = _toggle_part(part, key)
                if remaining:
                    folders[index] = remaining
                else:
                    folders.pop(index)
                break
        else:
            if len(folders) >= MAX_FOLDERS:
                return template
            folders.append('{{' + key + '}}')
    else:
        filename = _toggle_part(filename, key)
    return '/'.join([*folders, filename or _DEFAULT_FILE]) if folders else filename


def _parts(template, *, name, room_id, title, started, seq, extension):
    if extension not in SEGMENT_FORMATS:
        raise ValueError('不支持的录制格式')
    template = template.strip().replace('\\', '/')
    if PureWindowsPath(template).anchor:
        raise ValueError('请使用保存目录下的相对路径')
    parts = template.split('/')
    if len(parts) > MAX_FOLDERS + 1:
        raise ValueError('文件名前最多可设三级子目录')
    values = dict(name=name, roomid=room_id, title=title, seq=seq,
                  date=started.strftime('%Y-%m-%d'), time=started.strftime('%H-%M-%S'))

    def expand(match):
        key = match[1].lower()
        if key not in values:
            raise ValueError(f'未知的文件名变量：{key}')
        return str(values[key] or '')

    # Only literal separators in the template may introduce subdirectories.
    result = []
    for part in parts:
        if part == _DEFAULT_FILE and len(result) == len(parts) - 1:
            result.append(None)
            continue
        if not part.strip(' .'):
            raise ValueError('目录和文件名不能为空，不能使用 . 或 ..')
        literal = _TOKEN.sub('', part)
        if '{' in literal or '}' in literal:
            raise ValueError('变量需使用双花括号，例如 {{name}}')
        text = safe_name(_TOKEN.sub(expand, part)).rstrip(' .')
        if PureWindowsPath(text).is_reserved():
            text = '_' + text
        result.append(text)
    return result


def preview_name(template: str, extension: str = 'mp4') -> str:
    if not template.strip():
        return f'{_PREVIEW_STEM}.{extension}'
    parts = _parts(template, name='主播名', room_id='123456', title='直播标题',
                   started=datetime(2026, 12, 18, 21, 30), seq=1, extension=extension)
    parts[-1] = parts[-1] or _PREVIEW_STEM
    return '/'.join(parts) + '.' + extension


def recording_path(folder: Path, template: str, *, name, room_id, title, started_at: float,
                   seq: int, extension: str, default_name=None) -> Path:
    """Reserve an empty target. The exporter owns it from this point on."""
    *directories, stem = _parts(template, name=name, room_id=room_id, title=title,
                               started=datetime.fromtimestamp(started_at), seq=seq, extension=extension)
    for directory in directories:
        folder = folder / directory
        if folder.is_symlink() or folder.is_junction():
            raise ValueError('录制子目录不能使用链接或联接点')
        folder.mkdir(exist_ok=True)
    if stem is None:
        stem = output_path(folder, default_name or name, extension).stem

    # Exports with different video formats still share a playlist and log.
    siblings = ['.concat.txt', '.ffmpeg.log', '.xml', '.cover_path.png', '.avatar_path.png',
                f'.{extension}.recording.json'] + ['.' + ext for ext in SEGMENT_FORMATS if ext != extension]
    for index in count(1):
        base = stem if index == 1 else f'{stem}_{index}'
        target = folder / f'{base}.{extension}'
        try:
            target.touch(exist_ok=False)
        except FileExistsError:
            continue
        if not any(os.path.lexists(target.with_suffix(suffix)) for suffix in siblings):
            return target
        target.unlink()
