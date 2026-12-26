"""Offline release information for the settings guide."""
from datetime import date
from pathlib import Path
import sys

from . import version
from .release_history import history_entry
from .update_notice_details import _note_points, _published_date
from .update_version import app_tag, running_revision, update_key


def _release_root():
    # The isolated settings process redirects config.REPO to a scratch folder.
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def _tag(base, number):
    return f'v{base}' + (f'-hotfix.{number}' if number else '')


def _summary(tag):
    try:
        entry = history_entry(tag)
    except (OSError, ValueError, KeyError, TypeError):
        return '', []
    if not entry:
        return '', []
    try:
        published = date.fromisoformat(entry.get('published_on')).isoformat()
    except (TypeError, ValueError):
        published = ''
    points = entry.get('points')
    if not isinstance(points, list):
        points = []
    return published, [s for s in points if isinstance(s, str) and s.strip()]


def _matches(label, key):
    base, number = label
    # A public tag can carry cumulative revisions. An explicit hotfix must agree.
    return update_key(base, number or key[1]) == key


def _notes(text, key):
    if not isinstance(text, str) or not text.strip():
        return '', False
    heading = text.lstrip().split('\n', 1)[0].split()
    if heading[:2] == ['#', version.DISPLAY_NAME] and len(heading) > 2:
        try:
            label = app_tag(heading[2])
        except ValueError:
            return '', False
        if not _matches(label, key):
            return '', False
        return text, bool(label[1])
    return text, False


def current_release():
    root = _release_root()
    number = running_revision(root)
    key = update_key(version.VERSION, number)
    tag = _tag(version.VERSION, number)
    base = _tag(version.VERSION, 0)
    published, points = _summary(tag)
    docs = root / 'docs' / 'releases'
    paths = [docs / f'RELEASE-{tag}.md']
    cumulative = number and not (published or points or paths[0].is_file())
    if cumulative:
        paths.append(docs / f'RELEASE-{base}.md')
    # The Windows package always names the file after the public version.
    paths.append(root / f'RELEASE-{base}.md')
    notes, standalone = '', False
    for path in paths:
        try:
            notes, standalone = _notes(path.read_text(encoding='utf-8-sig'), key)
        except (OSError, UnicodeError):
            continue
        if notes:
            break
    # A standalone hotfix may only be identifiable by its packaged heading.
    if cumulative and not standalone:
        published, points = _summary(base)
    return tag, published, points or _note_points(notes), notes


def available_release(offer):
    if not isinstance(offer, dict) or not isinstance(offer.get('version'), str):
        return None
    label = offer.get('release_tag', offer['version'])
    if not isinstance(label, str):
        return None
    try:
        release = app_tag(label)
        number = offer.get('revision', release[1])
        key = update_key(offer['version'], number)
        if not _matches(release, key) or key <= update_key(version.VERSION, running_revision(_release_root())):
            return None
    except ValueError:
        return None
    tag = _tag(release[0], number)
    published, points = _summary(tag)
    notes, _ = _notes(offer.get('notes'), key)
    try:
        published = _published_date(offer.get('published_at')) or published
    except OverflowError:
        pass
    return tag, published, points or _note_points(notes), notes
