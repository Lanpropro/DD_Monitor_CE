"""Offline summaries of official application releases."""
from html import escape
import json
from pathlib import Path

from .update_version import app_tag, update_key


_HISTORY = Path(__file__).with_name('assets') / 'release-history.json'


def history_html(current_version):
    current = update_key(current_version)
    history = json.loads(_HISTORY.read_text(encoding='utf-8'))
    releases = []
    for entry in history:
        tag = entry['tag']
        release, hotfix = app_tag(tag)
        if update_key(release, hotfix) >= current:
            continue
        label = f'v{release} · Hotfix {hotfix}' if hotfix else tag
        date = '/'.join(str(int(part)) for part in entry['published_on'].split('-'))
        points = ''.join(f'<li>{escape(point)}</li>' for point in entry['points'])
        releases.append(
            '<table width="100%" cellspacing="0" cellpadding="0"><tr>'
            f'<td><b>{escape(label)}</b></td>'
            f'<td align="right" style="white-space: nowrap"><small>发布于 {date}</small></td>'
            f'</tr></table><ul>{points}</ul>'
        )
    return '<hr>'.join(releases)
