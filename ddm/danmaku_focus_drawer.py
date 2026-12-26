"""A filtered, read-only view of the current panel's retained chat messages."""
from collections import deque
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap, QTextDocument
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QFrame, QSizePolicy, QTextBrowser

from . import theme
from .danmaku_drawer import PanelDrawer
from .danmaku_focus import matches, normalize_settings
from .super_chat_layout import readable_text_color
from .ui.labels import ElidedLabel


@lru_cache(maxsize=8)
def _focus_icon(color):
    svg = Path(theme.asset('lucide-message-square-text.svg')).read_bytes()
    pixmap = QPixmap(54, 54)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(svg.replace(b'currentColor', color.encode())).render(painter)
    painter.end()
    return QIcon(pixmap)


class _Feed(QTextBrowser):
    def contextMenuEvent(self, event):
        from .danmaku_actions import add_focus_action
        from .danmaku_widgets import chat_text_menu
        menu = chat_text_menu(self, event.pos())
        drawer = self.parentWidget()
        block = self.cursorForPosition(event.pos()).block()
        rect = self.document().documentLayout().blockBoundingRect(block)
        if (0 <= block.blockNumber() < len(drawer.entries)
                and rect.contains(event.pos().x(), event.pos().y() + self.verticalScrollBar().value())):
            add_focus_action(menu, drawer.panel, drawer.entries[block.blockNumber()])
        menu.exec(event.globalPos())
        menu.deleteLater()

    def loadResource(self, kind, url):
        if kind == QTextDocument.ImageResource:
            return self.parentWidget().panel.body.document().resource(kind, url)
        return None


class FocusDrawer(PanelDrawer):
    LIMIT = 200

    def __init__(self, panel, header):
        super().__init__(panel, header, 'FocusFeed', '特看')
        self.trigger.setText('')
        self.trigger.setIconSize(QSize(18, 18))
        self._preferred_height = 220
        self.rules = normalize_settings(None)
        self.sources = ()
        self.entries = deque(maxlen=self.LIMIT)
        self.summary = ElidedLabel()
        self.summary.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.summary.setContentsMargins(10, 6, 8, 0)
        self.layout().insertWidget(0, self.summary)
        self.feed = _Feed(self)
        self.feed.setFrameShape(QFrame.NoFrame)
        self.feed.setOpenLinks(False)
        self.feed.setAccessibleName('特看弹幕，最新消息在底部')
        self.feed.setPlaceholderText('暂无符合条件的弹幕')
        self.feed.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.feed.document().setDocumentMargin(9)
        self.layout().insertWidget(1, self.feed, 1)
        self.modeChanged.connect(self._mode_changed)
        self._refresh_style()

    def _refresh_style(self):
        super()._refresh_style()
        self._update_icon()

    def _update_icon(self):
        color = readable_text_color(theme.ACCENT).name() if self.opened else theme.TEXT1
        self.trigger.setIcon(_focus_icon(color))

    def _refresh_surface(self):
        super()._refresh_surface()
        self.feed.setStyleSheet('background:transparent;border:none')
        self.feed.viewport().setAutoFillBackground(False)
        self.summary.setStyleSheet(f'color:{theme.TEXT2};font-size:12px')

    def configure(self, value):
        rules = normalize_settings(value)
        if self.rules != rules:
            self.rules = rules
            if self.opened:
                self._render()

    def set_sources(self, room_ids):
        sources = tuple(rid for rid in room_ids if rid.isascii() and rid.isdecimal())
        if sources != self.sources:
            self.sources = sources
            self._sync_trigger()
            if self.opened:
                self._render()

    def _sync_trigger(self):
        if self.opened and not self.sources:
            self.toggle()
        self.trigger.setVisible(bool(self.sources))
        self.trigger.setEnabled(self._max_height() >= 76 or self.opened)
        action = '收起' if self.opened else '展开'
        self.trigger.setAccessibleName(action + '特看弹幕抽屉')
        self.trigger.setToolTip(action + '特看弹幕，按身份、UID 或等级筛选。点击或向下拖动。')

    def _mode_changed(self, opened):
        self._update_icon()
        if not opened:
            self.entries.clear()
            self.feed.clear()

    def _update_summary(self):
        self.summary.setText(f'特看  {len(self.entries)} 条')
        self.summary.setToolTip(f'最多显示最近 {self.LIMIT} 条匹配弹幕。前往设置 → 弹幕 → 特看筛选修改规则。')

    def _match(self, entry):
        rid = str(entry['room_id'])
        if rid in self.sources:
            return matches(entry, self.rules['rooms'].get(rid, self.rules['global']))
        return False

    def refresh(self):
        if self.opened:
            self._render()

    def refresh_emoticons(self, urls):
        if self.opened and any(not urls.isdisjoint(e['_emoticon_urls']) for e in self.entries):
            bar = self.feed.verticalScrollBar()
            value = bar.value() if bar.value() < bar.maximum() - 2 else None
            self._render()
            if value is not None:
                bar.setValue(value)

    def _render(self):
        self.entries.clear()
        for entry in reversed(self.panel._blocks):
            if self._match(entry):
                self.entries.appendleft(entry)
                if len(self.entries) == self.LIMIT:
                    break
        self.feed.document().setMaximumBlockCount(self.LIMIT)
        self.feed.document().setDefaultFont(self.panel.body.document().defaultFont())
        self.feed.setHtml(''.join(self.panel._block_html(e) for e in self.entries))
        bar = self.feed.verticalScrollBar()
        bar.setValue(bar.maximum())
        self._update_summary()

    def append_events(self, entries, expired):
        fragments = []
        previous = len(self.entries)
        for entry in expired:
            if self.entries and self.entries[0] is entry:
                self.entries.popleft()
        for entry in entries:
            if self._match(entry):
                self.entries.append(entry)
                fragments.append(self.panel._block_html(entry))
        if not fragments and previous == len(self.entries):
            return
        bar = self.feed.verticalScrollBar()
        follow = bar.value() >= bar.maximum() - 2
        if self.entries:
            self.feed.document().setMaximumBlockCount(len(self.entries))
            if fragments:
                self.feed.append(''.join(fragments))
        else:
            self.feed.clear()
        if follow:
            bar.setValue(bar.maximum())
        self._update_summary()
