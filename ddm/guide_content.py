"""Local guide articles. Only built-in settings and shortcuts are actionable."""
from dataclasses import dataclass
from functools import lru_cache
from importlib.util import find_spec
import json
from pathlib import Path

from .search import matches_query
from .shortcut_actions import SHORTCUT_ACTIONS


@dataclass(frozen=True)
class Article:
    category: str
    title: str
    summary: str
    body: str
    id: str
    keywords: str = ''
    target: tuple = ()
    shortcuts: tuple = ()
    related: tuple = ()

    def bindings(self, values):
        return [f'{label}　{values.get(key, default) or "已禁用"}'
                for key, label, default in SHORTCUT_ACTIONS if key in self.shortcuts]


@lru_cache(maxsize=1)
def articles():
    source = Path(__file__).with_name('assets') / 'guide.md'
    try:
        return _parse(source.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError, TypeError, KeyError):
        return {}


def _parse(text):
    result = {}
    for group in ('\n' + text).split('\n# ')[1:]:
        category, *items = group.split('\n## ')
        for item in items:
            title, metadata, text = item.split('\n', 2)
            fields = json.loads(metadata.removeprefix('<!--').removesuffix('-->'))
            if fields['id'] == 'follow-range' and find_spec('ddm.follow_activity') is None:
                continue
            summary, body = text.strip().split('\n', 1)
            for key in ('target', 'shortcuts', 'related'):
                fields[key] = tuple(fields.get(key, ()))
            article = Article(category.strip(), title.strip(), summary, body.strip(), **fields)
            if article.id in result:
                raise ValueError(f'Duplicate guide article: {article.id}')
            result[article.id] = article
    return result


def search_articles(query, values):
    titles, matches = [], []
    for article in articles().values():
        if matches_query(article.title, query):
            titles.append(article)
        elif matches_query(' '.join((article.title, article.category, article.keywords, article.summary,
                                     article.body, *article.target, *article.bindings(values))), query):
            matches.append(article)
    return titles + matches
