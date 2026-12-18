"""Shared text/image runs for the chat list and video overlay."""
import html
import re
import sys
from PySide6.QtCore import QTextBoundaryFinder


EMOJI_FONT = 'Apple Color Emoji' if sys.platform == 'darwin' else 'Segoe UI Emoji'


# Unicode 17.0 Emoji_Presentation ranges, merged from ucd/emoji/emoji-data.txt.
_EMOJI_PRESENTATION = (
    r"\u231a-\u231b\u23e9-\u23ec\u23f0\u23f3\u25fd-\u25fe\u2614-\u2615\u2648-\u2653\u267f\u2693\u26a1"
    r"\u26aa-\u26ab\u26bd-\u26be\u26c4-\u26c5\u26ce\u26d4\u26ea\u26f2-\u26f3\u26f5\u26fa\u26fd\u2705"
    r"\u270a-\u270b\u2728\u274c\u274e\u2753-\u2755\u2757\u2795-\u2797\u27b0\u27bf\u2b1b-\u2b1c\u2b50"
    r"\u2b55\U0001f004\U0001f0cf\U0001f18e\U0001f191-\U0001f19a\U0001f1e6-\U0001f1ff\U0001f201"
    r"\U0001f21a\U0001f22f\U0001f232-\U0001f236\U0001f238-\U0001f23a\U0001f250-\U0001f251"
    r"\U0001f300-\U0001f320\U0001f32d-\U0001f335\U0001f337-\U0001f37c\U0001f37e-\U0001f393"
    r"\U0001f3a0-\U0001f3ca\U0001f3cf-\U0001f3d3\U0001f3e0-\U0001f3f0\U0001f3f4\U0001f3f8-\U0001f43e"
    r"\U0001f440\U0001f442-\U0001f4fc\U0001f4ff-\U0001f53d\U0001f54b-\U0001f54e\U0001f550-\U0001f567"
    r"\U0001f57a\U0001f595-\U0001f596\U0001f5a4\U0001f5fb-\U0001f64f\U0001f680-\U0001f6c5\U0001f6cc"
    r"\U0001f6d0-\U0001f6d2\U0001f6d5-\U0001f6d8\U0001f6dc-\U0001f6df\U0001f6eb-\U0001f6ec"
    r"\U0001f6f4-\U0001f6fc\U0001f7e0-\U0001f7eb\U0001f7f0\U0001f90c-\U0001f93a\U0001f93c-\U0001f945"
    r"\U0001f947-\U0001f9ff\U0001fa70-\U0001fa7c\U0001fa80-\U0001fa8a\U0001fa8e-\U0001fac6\U0001fac8"
    r"\U0001facd-\U0001fadc\U0001fadf-\U0001faea\U0001faef-\U0001faf8"
)
_EMOJI_MARK = re.compile(rf"[{_EMOJI_PRESENTATION}](?!\ufe0e)|[\ufe0f\u20e3]")


def uses_emoji_scale(event: dict) -> bool:
    if event.get("platform") == "douyin":
        return True
    if event.get("emoticon"):
        return str(event.get("emoticon_unique") or "").startswith(("official_", "emoji_"))
    return event.get("bilibili_inline_emoji") is True


def scaled_emoticon_height(height: int, percent: int) -> int:
    return max(1, round(height * percent / 100))


def has_unicode_emoji(text: str) -> bool:
    return bool(_EMOJI_MARK.search(text))


def _text_html(text: str, emoji_pixels: int | None) -> str:
    if emoji_pixels is None or not has_unicode_emoji(text):
        return html.escape(text)
    # Qt returns UTF-16 offsets. Format whole graphemes so joined emoji,
    # skin tones, flags and keycaps retain their original shaping.
    utf16 = text.encode('utf-16-le', errors='surrogatepass')
    finder = QTextBoundaryFinder(QTextBoundaryFinder.Grapheme, text)
    opening = f'<span style="font-family:\'{EMOJI_FONT}\';font-size:{emoji_pixels}px">'
    parts = []
    start = run_start = 0
    emoji_run = False
    while (end := finder.toNextBoundary()) >= 0:
        cluster = utf16[2 * start:2 * end].decode('utf-16-le', errors='surrogatepass')
        emoji = has_unicode_emoji(cluster)
        if emoji != emoji_run:
            run = utf16[2 * run_start:2 * start].decode('utf-16-le', errors='surrogatepass')
            parts.extend((html.escape(run), opening if emoji else '</span>'))
            run_start, emoji_run = start, emoji
        start = end
    parts.append(html.escape(utf16[2 * run_start:].decode('utf-16-le', errors='surrogatepass')))
    if emoji_run:
        parts.append('</span>')
    return ''.join(parts)


def content_runs(event: dict) -> list[tuple[str, str]]:
    """Return (fallback text, image URL), preserving Unicode and run order."""
    text = str(event.get("text") or "")
    if event.get("emoticon"):
        return [(text, str(event["emoticon"]))]
    parts = event.get("content_parts") or [(text, "")]
    emotes = event.get("emoticons") or {}
    if not isinstance(emotes, dict):
        return parts
    emotes = {key: url for key, url in emotes.items()
              if isinstance(key, str) and key and isinstance(url, str) and url}
    if not emotes:
        return parts
    pattern = "(" + "|".join(re.escape(key) for key in sorted(emotes, key=len, reverse=True)) + ")"
    runs = []
    for label, url in parts:
        if url:
            runs.append((label, url))
        else:
            runs.extend((part, emotes.get(part, "")) for part in re.split(pattern, label) if part)
    return runs


def content_html(runs, images, height: int, *, fit_line: bool = False, emoji_pixels: int | None = None) -> str:
    parts = []
    # Qt keeps the intrinsic aspect ratio when only the width is constrained.
    sizing = 'style="vertical-align:middle;max-width:100%"' if fit_line else f'height="{height}"'
    for text, url in runs:
        image = images.get(url) if url else None
        if image is None or image.isNull():
            parts.append(_text_html(text, emoji_pixels))
        else:
            width = max(1, round(image.width() * height / max(1, image.height())))
            parts.append(f'<img src="{html.escape(url, quote=True)}" '
                         f'width="{width}" {sizing}>')
    return "".join(parts)
