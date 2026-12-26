"""本体与插件共用的中文、全拼、首字母及多词搜索匹配。"""
from functools import lru_cache
from itertools import groupby


@lru_cache(maxsize=1)
def warm_pinyin() -> None:
    # Called on the GUI thread on search intent. An immediate query still
    # uses the normal import and waits for the same dictionary if necessary.
    from importlib import import_module
    import sys
    from threading import Thread

    if 'pypinyin' not in sys.modules:
        Thread(target=import_module, args=('pypinyin',), name='pinyin-warmup').start()


@lru_cache(maxsize=8192)
def _pinyin_keys(text: str) -> tuple[str, ...]:
    if not any('\u3400' <= char <= '\u9fff' for char in text):
        return '', ''
    from pypinyin import Style, lazy_pinyin
    full, initials = (''.join(''.join(lazy_pinyin(text, style=style)).split())
                      for style in (Style.NORMAL, Style.FIRST_LETTER))
    abbreviated = ''.join(char if char.isalpha() else ''.join(run)
                          for char, run in groupby(initials))
    return full, initials, abbreviated


def matches_text(text: str, query: str) -> bool:
    text, query = text.casefold(), query.casefold()
    if query in text:
        return True
    compact = ''.join(query.split())
    return bool(compact) and any(compact in key for key in _pinyin_keys(text))


def matches_query(text: str, query: str) -> bool:
    return all(matches_text(text, term) for term in query.split())
