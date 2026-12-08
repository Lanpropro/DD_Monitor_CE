"""Build short, plain-text excerpts for the update notification."""
from datetime import datetime, timedelta, timezone
import re

from PySide6.QtGui import QTextDocument

from .release_history import history_entry, release_entry_html


_LIMIT = 6
_UTC_PLUS_8 = timezone(timedelta(hours=8))


def _published_date(value):
    if not isinstance(value, str) or not value:
        return ''
    try:
        published = datetime.fromisoformat(value)
    except ValueError:
        return ''
    return published.astimezone(_UTC_PLUS_8).date().isoformat() if published.tzinfo else ''


def _note_points(notes):
    if not isinstance(notes, str) or not notes.strip() or notes.strip() in ('暂无更新说明', '暂无更新说明。'):
        return []
    doc = QTextDocument()
    doc.setMarkdown(notes, QTextDocument.MarkdownDialectGitHub | QTextDocument.MarkdownNoHTML)
    headings, paragraphs, bullets = [], [], []
    section = 0
    block = doc.begin()
    while block.isValid():
        text = ' '.join(block.text().replace('\ufffc', '').split())
        if text:
            if block.blockFormat().headingLevel():
                section += 1
                headings.append((section, text))
            elif block.textList():
                bullets.append((section, text))
            else:
                paragraphs.append((section, text))
        block = block.next()

    candidates = bullets or paragraphs or headings
    first_by_section = {}
    for index, (section, _text) in enumerate(candidates):
        first_by_section.setdefault(section, index)
    priority = dict.fromkeys((*first_by_section.values(), *range(len(candidates))))
    selected = sorted(list(priority)[:_LIMIT])
    points = []
    for index in selected:
        text = candidates[index][1]
        first = re.split(r'(?<=[。！？])', text, maxsplit=1)[0]
        points.append(first if len(first) <= 88 else first[:87].rstrip() + '…')
    return points


def notice_details_html(entries):
    sections = []
    for entry in entries:
        published_on = _published_date(entry.get('published_at'))
        points = _note_points(entry.get('notes'))
        if entry['key'] == 'app' and entry.get('release_tag') and (not published_on or not points):
            archived = history_entry(entry['release_tag'])
            if archived:
                published_on = published_on or archived['published_on']
                points = points or archived['points'][:_LIMIT]
        sections.append(release_entry_html(entry['title'], published_on, points))
    return '<hr>'.join(sections)
