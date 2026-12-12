"""Offline summaries of official application releases."""
from html import escape
import json
from pathlib import Path

from .update_version import app_tag, update_key


_HISTORY = Path(__file__).with_name('assets') / 'release-history.json'


def history_entry(tag):
    return next((entry for entry in _history() if entry['tag'] == tag), None)


def _history():
    return json.loads(_HISTORY.read_text(encoding='utf-8'))


def release_entry_html(title, published_on, points):
    date = '/'.join(str(int(part)) for part in published_on.split('-')) if published_on else ''
    caption = f'发布于 {date}' if date else '发布日期未提供'
    bullets = ''.join(f'<li>{escape(point)}</li>' for point in points)
    body = f'<ul>{bullets}</ul>' if bullets else '<p>暂无更新说明。</p>'
    return (
        '<table width="100%" cellspacing="0" cellpadding="0"><tr>'
        f'<td><b>{escape(title)}</b></td>'
        f'<td align="right" style="white-space: nowrap"><small>{caption}</small></td>'
        f'</tr></table>{body}'
    )


def history_html(current_version):
    current = update_key(current_version)
    releases = []
    for entry in _history():
        tag = entry['tag']
        release, hotfix = app_tag(tag)
        if update_key(release, hotfix) >= current:
            continue
        label = f'v{release} · Hotfix {hotfix}' if hotfix else tag
        releases.append(release_entry_html(label, entry['published_on'], entry['points']))
    return '<hr>'.join(releases)
