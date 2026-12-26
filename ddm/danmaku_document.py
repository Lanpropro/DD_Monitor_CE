"""Chat document formatting, bounded history and emoticon resources; panel owns document and loaders."""
from html import escape
from itertools import islice

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRectF, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import (
    QColor, QCursor, QDrag, QFont, QFontMetrics, QFontMetricsF, QImage, QKeySequence, QPainter,
    QPainterPath, QPalette, QPen, QPixmap, QPyTextObject, QTextBlockFormat, QTextCharFormat,
    QTextCursor, QTextDocument, QTextFormat,
    QTextOption
)
from . import motion, theme
from .danmaku_content import EMOJI_FONT, content_html, content_runs, scaled_emoticon_height, uses_emoji_scale
from .danmaku_format import (_brightness, _medal_chip, _escape)
from .image_workers import ChatImageRequests


def _text_ink_center(font):
    return QFontMetricsF(font).tightBoundingRect('弹幕').center().y()


class _InlineImageHandler(QPyTextObject):
    """Align pictures to the chat text while retaining Qt's sizing and wrapping."""

    def __init__(self, layout):
        super().__init__(layout)
        self._image_handler = layout.handlerForObject(QTextFormat.ImageObject)
        self._font = None
        self._ink_center = 0.0
        self._image_centers = {}
        layout.registerHandler(QTextFormat.ImageObject, self)

    def intrinsicSize(self, document, position, fmt):
        return self._image_handler.intrinsicSize(document, position, fmt)

    def drawObject(self, painter, rect, document, position, fmt):
        image_format = fmt.toImageFormat()
        name = image_format.name()
        if (image_format.verticalAlignment() == QTextCharFormat.AlignMiddle
                and not name.startswith('chat-source:')):
            block = document.findBlock(position)
            layout = block.layout()
            line = layout.lineForTextPosition(position - block.position())
            if line.isValid():
                font = document.defaultFont()
                if self._font != font:
                    self._font = font
                    self._ink_center = _text_ink_center(font)
                baseline = layout.position().y() + line.y() + line.ascent()
                _, ink = self._image_centers.get(name, (None, .5))
                rect = rect.translated(0, baseline + self._ink_center - rect.top() - ink * rect.height())
        self._image_handler.drawObject(painter, rect, document, position, fmt)

    def register_image(self, name, image):
        if name.startswith(('medal:', 'chat-source:')):
            return
        key = image.cacheKey()
        if name in self._image_centers and self._image_centers[name][0] == key:
            return
        center = .5
        if image.hasAlphaChannel():
            source = image.toImage() if isinstance(image, QPixmap) else image
            alpha = source.convertToFormat(QImage.Format_Alpha8)
            data = alpha.constBits()
            stride, width = alpha.bytesPerLine(), alpha.width()
            rows = [row for row in range(alpha.height())
                    if any(data[row * stride:row * stride + width])]
            if rows:
                center = (rows[0] + rows[-1] + 1) / (2 * alpha.height())
        self._image_centers[name] = key, center


class DanmakuDocument:
    EMOTICON_LINE_HEIGHT = 120
    EMOTICON_BLOCKS_PER_UPDATE = 16

    def __init__(self, host):
        self.host = host
        self._font_selection = ""
        self._emoticon_scales = (100, 100)
        self._medal_style = None
        self._inline_images = None
        self._loaded_emoticons = set()
        self._emoticon_blocks = {}
        self.emoticons = ChatImageRequests(host, 'emoticons', self.on_emoticon_loaded)
        self._emoticon_refresh = QTimer(host)
        self._emoticon_refresh.setSingleShot(True)
        self._emoticon_refresh.setInterval(16)
        self._emoticon_refresh.timeout.connect(self._refresh_emoticon_blocks)

    def add_message(self, uname: str, text: str, color: str = "#00a1d6") -> None:
        """直接给文本的简写（预览、自检用）。"""
        host = self.host
        host.add_event({"kind": "danmaku", "uname": uname, "text": text, "color": color})

    def add_event(self, event: dict) -> None:
        self.add_events((event,))

    def event_entry(self, event: dict) -> dict:
        host = self.host
        return {
            "kind": event.get('kind') or 'danmaku',
            "uid": event.get('uid') or event.get('user_id') or event.get('author_id') or '',
            "platform": event.get('platform') or '',
            "room_id": event.get('room_id') or '',
            "uname": event.get("uname") or "",
            "text": event.get("text") or "",
            "color": event.get("color") or host.KIND_COLORS.get(
                event.get("kind") or "danmaku", theme.ACCENT),
            "medal": event.get("medal") or {},
            "bili_room_id": event.get('bili_room_id'),
            "bili_anchor_uid": event.get('bili_anchor_uid'),
            "bili_fan_medal": event.get('bili_fan_medal'),
            "bili_guard_level": event.get('bili_guard_level'),
            "bili_admin": event.get('bili_admin') is True,
            "bili_glory_level": event.get('bili_glory_level'),
            "emoticon": event.get("emoticon") or "",
            "dm_type": event.get("dm_type", 0),
            "emoticon_unique": event.get("emoticon_unique") or "",
            "emoticons": event.get("emoticons") or {},
            "content_parts": event.get("content_parts") or (),
            "bilibili_inline_emoji": event.get("bilibili_inline_emoji") is True,
            "self_sent": bool(event.get("self_sent")),
        }
    def add_events(self, events) -> None:
        host = self.host
        timeline = getattr(host, 'match_gui_timeline', None)
        prepared = timeline.begin() if timeline is not None else None
        entries, fragments = [], []
        for event in events:
            entry = host._event_entry(event)
            urls = frozenset(url for _, url in content_runs(entry) if url)
            entry['_emoticon_urls'] = urls
            for url in urls:
                host._ensure_emoticon(url)
            entries.append(entry)
            fragments.append(host._block_html(entry))
        if not entries:
            return
        if timeline is not None:
            timeline.end('chat.sidebar_prepare', prepared, len(entries))
        previous = len(host._blocks)
        removed = max(0, previous + len(entries) - host.max_blocks)
        scroll = timeline.begin() if timeline is not None else None
        scroll_state = host._scroll_state(min(removed, previous))
        if timeline is not None:
            timeline.end('chat.sidebar_scroll_state', scroll)
        if previous and removed >= previous:
            scroll_state = (scroll_state[0], 0, scroll_state[2])
        if host.focus_drawer.opened:
            host.focus_drawer.append_events(entries[-host.max_blocks:], host._blocks[:removed])
        host._blocks.extend(entries)
        if removed:
            del host._blocks[:removed]
        markup = ''.join(fragments[-host.max_blocks:])
        insertion = timeline.begin() if timeline is not None else None
        if host._has_content:
            host.body.append(markup)
        else:
            host.body.setHtml(markup)
            for key, image in host._images.items():
                host._register_image(key, image)
            host._has_content = True
        if EMOJI_FONT in markup:
            document = host.body.document()
            self._align_unicode_emoji(max(0, document.blockCount() - len(entries)))
        if timeline is not None:
            timeline.end('chat.sidebar_insert', insertion, len(entries))
            scroll = timeline.begin()
        host._received += len(entries)
        host._refresh_count()
        host._restore_scroll_state(scroll_state)
        if timeline is not None:
            timeline.end('chat.sidebar_scroll_restore', scroll)

    def apply_style(self, font_family: str, font_size: int, *, emoticon_scales=(100, 100)) -> None:
        """应用弹幕样式，同步顶部滑块并重排现有消息。"""
        host = self.host
        self._font_selection = font_family
        host._font_family = font_family or theme.danmaku_font_family()
        host._base_size = max(host.MIN_FONT_SIZE,
                              min(host.MAX_FONT_SIZE, int(font_size or host.BASE_FONT_SIZE)))
        self._emoticon_scales = emoticon_scales
        # Preserve the legacy panel text. The overlay and medal can still use the bundled default.
        host.body.apply_danmaku_font(theme.danmaku_font(font_family or theme.FONT_DEFAULT, host._base_size))
        host.font_slider.blockSignals(True)
        host.font_slider.setValue(host._base_size)
        host.font_slider.blockSignals(False)
        host.font_value.setText(str(host._base_size))
        if host._blocks:
            host._render_all()

    def font_size(self) -> int:
        host = self.host
        return host._base_size

    def set_max_blocks(self, count: int) -> None:
        """最多留多少条弹幕：超了就从最早的那条开始丢。"""
        host = self.host
        try:
            value = int(count)
        except (TypeError, ValueError):
            value = host.MAX_BLOCKS
        host.max_blocks = max(host.MIN_BLOCKS, value)
        scroll_state = host._scroll_state(max(0, len(host._blocks) - host.max_blocks))
        if len(host._blocks) > host.max_blocks:
            host._blocks = host._blocks[-host.max_blocks:]
            host.focus_drawer.refresh()
        host.body.document().setMaximumBlockCount(host.max_blocks)
        host._restore_scroll_state(scroll_state)

    def on_font_slider(self, value: int) -> None:
        """面板上拖字号：立刻重排，并通知外面存进配置。"""
        host = self.host
        self.apply_style(self._font_selection, value, emoticon_scales=self._emoticon_scales)
        host.fontSizeChanged.emit(host._base_size)

    def block_html(self, entry: dict, label='') -> str:
        host = self.host
        size = host._font_size()
        color = "#202630" if theme.is_light() else "#e6e9ee"
        picker = getattr(host, 'source_picker', None)
        prefix, name_color = ('', entry['color']) if picker is None else picker.mix.format_name(
            entry['room_id'], entry['color'], size)
        name = f'<span style="color:{name_color}">{_escape(entry["uname"])}</span>'
        mark = (f'<span style="color:{theme.PINK};font-weight:700">▍</span> '
                if entry.get("self_sent") else "")
        if label:
            mark = (f'<span style="font-size:{max(10, size - 2)}px;color:{theme.TEXT2};'
                    f'background-color:{theme.CONTENT_HOVER}">&nbsp;{label}&nbsp;</span>&nbsp;') + mark
        body = host._body_html(entry)
        line_height = self.EMOTICON_LINE_HEIGHT if '<img ' in body else 150
        return (f'<div style="font-size:{size}px;line-height:{line_height}%;margin:0 0 4px 0">'
                f'{mark}{prefix}{host._medal_html(entry["medal"])}{name}'
                f'<span style="color:{color}">：{body}</span></div>')

    def body_html(self, entry: dict) -> str:
        host = self.host
        size = host._font_size()
        general, emoji = self._emoticon_scales
        height = scaled_emoticon_height(size, emoji if uses_emoji_scale(entry) else general)
        return content_html(content_runs(entry), host._images, height, fit_line=True,
                            emoji_pixels=scaled_emoticon_height(size, emoji))

    def _align_unicode_emoji(self, first_block, count=None):
        document = self.host.body.document()
        block = document.findBlockByNumber(first_block)
        end = document.blockCount() if count is None else first_block + count
        fragments = []
        while block.isValid() and block.blockNumber() < end:
            for item in block:
                fragment = item.fragment()
                fmt = fragment.charFormat()
                if fmt.fontFamilies() and fmt.fontFamilies()[0] == EMOJI_FONT:
                    fragments.append((fragment.position(), fragment.length(), fmt.font()))
            block = block.next()
        if not fragments:
            return
        text_center = _text_ink_center(document.defaultFont())
        offsets = {}
        cursor = QTextCursor(document)
        cursor.beginEditBlock()
        for position, length, font in fragments:
            if font not in offsets:
                metrics = QFontMetricsF(font)
                # Qt expresses a positive baseline offset as a percentage
                # of the emoji font height, moving the glyph up.
                style = QTextCharFormat()
                emoji_center = metrics.tightBoundingRect('😀').center().y()
                style.setBaselineOffset(100 * (emoji_center - text_center) / metrics.height())
                offsets[font] = style
            cursor.setPosition(position)
            cursor.setPosition(position + length, QTextCursor.KeepAnchor)
            cursor.mergeCharFormat(offsets[font])
        cursor.endEditBlock()

    def medal_html(self, medal: dict) -> str:
        """将粉丝牌渲染为随弹幕字号和 DPI 缩放的内嵌图片。"""
        host = self.host
        name = str(medal.get("name") or "")
        if not name:
            return ""
        level = str(medal.get("level") or "")
        color = str(medal.get("color") or "#c792ea")
        size = host._font_size()
        dpr = host.body.viewport().devicePixelRatioF()
        family = host._font_family
        style = size, family, dpr
        if style != self._medal_style:
            self._medal_style = style
            for key in tuple(host._images):
                if key.startswith('medal:'):
                    del host._images[key]
        palette = medal.get("palette")
        colors = (
            tuple(str(palette.get(role) or "") for role in ("start", "end", "border", "text"))
            if isinstance(palette, dict) else ()
        )
        key = f"medal:{name}|{level}|{color}"
        if colors:
            key += "|" + "|".join(colors)
        guard = medal.get('bili_guard_level', 0) if host.show_guard_badges else 0
        if type(guard) is not int or guard not in (1, 2, 3):
            guard = 0
        if guard:
            key += f"|guard:{guard}"
        if key not in host._images:
            host._images[key] = _medal_chip(name, level, color, size, font_family=family, dpr=dpr,
                                            palette=colors, guard=guard)
        chip = host._images[key]
        host._register_image(key, chip)          # 不注册的话新到的弹幕会画成白块
        logical = chip.deviceIndependentSize()
        return (f'<img src="{escape(key, quote=True)}" width="{round(logical.width())}" '
                f'height="{round(logical.height())}" style="vertical-align:middle">&#160;')

    def refresh_medal_scale(self) -> None:
        if self._medal_style is not None and self.host._blocks:
            self.host._render_all()

    def register_image(self, key: str, image) -> None:
        """把图片挂到文本文档上，这样富文本里的 <img> 才画得出来。"""
        document = self.host.body.document()
        if self._inline_images is None and not key.startswith('chat-source:'):
            self._inline_images = _InlineImageHandler(document.documentLayout())
        if self._inline_images is not None:
            self._inline_images.register_image(key, image)
        document.addResource(QTextDocument.ImageResource, QUrl(key), image)

    def render_all(self, *, history=None) -> None:
        """重排当前消息。屏蔽或撤回时按消息定位，避免套用旧文档的滚动距离。"""
        host = self.host
        self.clear_emoticon_updates()
        scroll_state = host._scroll_state()
        document = host.body.document()
        anchor = None
        if history is not None:
            if history and not scroll_state[0]:
                first = host.body.cursorForPosition(QPoint()).block()
                indices = {id(entry): i for i, entry in enumerate(history)}
                # 顶部消息也被屏蔽时，让下一条保留的消息补位。
                anchor = next((indices[id(entry)] for entry in host._blocks[first.blockNumber():]
                               if id(entry) in indices), len(history) - 1)
                old_top = document.documentLayout().blockBoundingRect(first).top()
            host._blocks = history
        html = "".join(host._block_html(entry) for entry in host._blocks)
        if history is None:
            host.body.setHtml(html or "")
        else:
            # setHtml 会先暴露长文档的预估高度，首帧可能滚到最后一行以下。
            cursor = QTextCursor(document)
            cursor.beginEditBlock()
            cursor.select(QTextCursor.Document)
            if html:
                cursor.insertHtml(html)
            else:
                cursor.removeSelectedText()
            cursor.endEditBlock()
        for url, image in host._images.items():       # 图片按 url 注册成文档资源
            host._register_image(url, image)
        if EMOJI_FONT in html:
            self._align_unicode_emoji(0)
        host._has_content = bool(host._blocks)
        host.focus_drawer.refresh()
        if anchor is not None:
            block = document.findBlockByNumber(anchor)
            delta = document.documentLayout().blockBoundingRect(block).top() - old_top
            scroll_state = (False, max(0, scroll_state[1] + round(delta)), scroll_state[2])
        host._restore_scroll_state(scroll_state)

    def ensure_emoticon(self, url: str) -> None:
        if url not in self.host._images:
            self.emoticons.request(url)

    def on_emoticon_loaded(self, url: str, image) -> None:
        host = self.host
        if image is None or image.isNull():
            return
        host._images[url] = image
        host._register_image(url, image)
        if host._blocks:
            self._loaded_emoticons.add(url)
            if not self._emoticon_refresh.isActive():
                self._emoticon_refresh.start()

    def clear_emoticon_updates(self) -> None:
        self._emoticon_refresh.stop()
        self._loaded_emoticons.clear()
        self._emoticon_blocks.clear()

    def _refresh_emoticon_blocks(self) -> None:
        host = self.host
        document = host.body.document()
        if self._loaded_emoticons:
            host.focus_drawer.refresh_emoticons(self._loaded_emoticons)
            for index, entry in enumerate(host._blocks):
                if not self._loaded_emoticons.isdisjoint(entry.get('_emoticon_urls', ())):
                    self._emoticon_blocks[id(entry)] = (entry, document.findBlockByNumber(index))
            self._loaded_emoticons.clear()
        if not self._emoticon_blocks:
            return
        state = host._scroll_state()
        anchor = host.body.cursorForPosition(QPoint()).block()
        layout = document.documentLayout()
        previous_top = layout.blockBoundingRect(anchor).top() if not state[0] and anchor.isValid() else None
        transaction = QTextCursor(document)
        transaction.beginEditBlock()
        try:
            for key in tuple(islice(self._emoticon_blocks, self.EMOTICON_BLOCKS_PER_UPDATE)):
                entry, block = self._emoticon_blocks.pop(key)
                if not block.isValid():
                    continue
                index = block.blockNumber()
                if not 0 <= index < len(host._blocks) or host._blocks[index] is not entry:
                    continue
                cursor = QTextCursor(block)
                cursor.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
                markup = host._block_html(entry)
                cursor.insertHtml(markup)
                style = cursor.blockFormat()
                style.setLineHeight(self.EMOTICON_LINE_HEIGHT, QTextBlockFormat.ProportionalHeight.value)
                cursor.setBlockFormat(style)
                if EMOJI_FONT in markup:
                    self._align_unicode_emoji(index, 1)
        finally:
            transaction.endEditBlock()
        if previous_top is not None and anchor.isValid():
            delta = round(layout.blockBoundingRect(anchor).top() - previous_top)
            state = (state[0], max(0, state[1] + delta), state[2])
        host._restore_scroll_state(state)
        if self._emoticon_blocks:
            self._emoticon_refresh.start()

    def clear(self) -> None:
        host = self.host
        host.set_placeholder("等待主画面的直播间…")

    def set_sample(self, messages: list[tuple[str, str, str]]) -> None:
        """预览用：塞几条示例弹幕，看看排版效果。"""
        host = self.host
        for uname, text, color in messages:
            host.add_message(uname, text, color)
