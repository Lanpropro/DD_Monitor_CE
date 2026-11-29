"""Shared text/image runs for the chat list and video overlay."""
import html
import re


def is_official_emoticon(event: dict) -> bool:
    return bool(event.get("emoticon")) and str(event.get("emoticon_unique") or "").startswith("official_")


def scaled_emoticon_height(height: int, percent: int) -> int:
    return max(1, round(height * percent / 100))


def content_runs(event: dict) -> list[tuple[str, str]]:
    """Return (fallback text, image URL), preserving Unicode and run order."""
    text = str(event.get("text") or "")
    if event.get("emoticon"):
        return [(text, str(event["emoticon"]))]
    emotes = event.get("emoticons") or {}
    if not isinstance(emotes, dict):
        return [(text, "")]
    emotes = {key: url for key, url in emotes.items()
              if isinstance(key, str) and key and isinstance(url, str) and url}
    if not emotes:
        return [(text, "")]
    pattern = "(" + "|".join(re.escape(key) for key in sorted(emotes, key=len, reverse=True)) + ")"
    return [(part, emotes.get(part, "")) for part in re.split(pattern, text) if part]


def content_html(runs, images, height: int, *, fit_line: bool = False) -> str:
    parts = []
    # Qt keeps the intrinsic aspect ratio when only the width is constrained.
    sizing = 'style="vertical-align:middle;max-width:100%"' if fit_line else f'height="{height}"'
    for text, url in runs:
        image = images.get(url) if url else None
        if image is None or image.isNull():
            parts.append(html.escape(text))
        else:
            width = max(1, round(image.width() * height / max(1, image.height())))
            parts.append(f'<img src="{html.escape(url, quote=True)}" '
                         f'width="{width}" {sizing}>')
    return "".join(parts)
