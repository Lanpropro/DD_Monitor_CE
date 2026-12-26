"""A filtered, read-only view of the current panel's retained chat messages."""
from collections import deque
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter, QPixmap, QTextDocument
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QSizePolicy, QTextBrowser

from . import theme
from .danmaku_drawer import PanelDrawer
from .danmaku_focus import ROLES, match_label, normalize_settings
from .danmaku_focus_dialog import FocusDialog
from .super_chat_layout import readable_text_color
from .ui import ActionButton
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
    def loadResource(self, kind, url):
        if kind == QTextDocument.ImageResource:
            return self.parentWidget().panel.body.document().resource(kind, url)
        return None


class FocusDrawer(PanelDrawer):
    rulesChanged = Signal(str, object)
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
        self.filter_button = ActionButton('筛选')
        self.filter_button.setAccessibleName('设置特看筛选条件')
        self.filter_button.setFixedSize(52, 26)
        self.filter_button.clicked.connect(self._edit)
        row = QHBoxLayout()
        row.setContentsMargins(10, 6, 8, 0)
        row.addWidget(self.summary, 1)
        row.addWidget(self.filter_button)
        self.layout().insertLayout(0, row)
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
        self.filter_button.setStyleSheet(f'QPushButton#IconButton {{padding:0;min-height:24px;font-size:12px;'
                                         f'color:{theme.TEXT1};background:{theme.CONTENT_HOVER};border-radius:6px}}'
                                         f'QPushButton#IconButton:hover {{background:{theme.ACCENT_SOFT}}}')

    def _edit(self):
        dialog = FocusDialog(self, self.rules, self.sources)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.accepted.connect(self._apply_editor)
        dialog.open()

    def _apply_editor(self):
        dialog = self.sender()
        self.rulesChanged.emit(dialog.room, dialog.result_rule)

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
        self.trigger.setEnabled(self._max_height() >= 90 or self.opened)
        action = '收起' if self.opened else '展开'
        self.trigger.setAccessibleName(action + '特看弹幕抽屉')
        self.trigger.setToolTip(action + '特看弹幕，按身份、UID 或等级筛选。点击或向下拖动。')

    def _mode_changed(self, opened):
        self._update_icon()
        if not opened:
            self.entries.clear()
            self.feed.clear()

    def _update_summary(self):
        rooms = self.rules['rooms']
        local = [rid for rid in self.sources if rid in rooms]
        scope = '本房间规则' if local else '共用规则'
        rule = rooms.get(self.sources[0], self.rules['global'])
        names = [ROLES[key] for key in rule['roles']]
        if rule['uids']:
            names.append(f"UID × {len(rule['uids'])}")
        for key, name in (('medal', '粉丝牌'), ('glory', '荣耀')):
            if rule[key]:
                names.append(f"{name} ≥ {rule[key]}")
        detail = '按来源房间筛选' if local and len(self.sources) > 1 else '、'.join(names)
        if local and len(self.sources) > 1:
            scope = '按房间筛选'
        self.summary.setText(f'特看  {len(self.entries)} 条  ·  {scope}')
        self.summary.setToolTip(f'最多显示最近 {self.LIMIT} 条匹配弹幕\n{detail}')

    def _match(self, entry):
        rid = str(entry['room_id'])
        if rid in self.sources:
            return match_label(entry, self.rules['rooms'].get(rid, self.rules['global']))
        return ''

    def refresh(self):
        if self.opened:
            self._render()

    def refresh_emoticons(self, urls):
        if self.opened and any(not urls.isdisjoint(e['_emoticon_urls']) for e, _ in self.entries):
            bar = self.feed.verticalScrollBar()
            value = bar.value() if bar.value() < bar.maximum() - 2 else None
            self._render()
            if value is not None:
                bar.setValue(value)

    def _render(self):
        self.entries.clear()
        for entry in reversed(self.panel._blocks):
            if label := self._match(entry):
                self.entries.appendleft((entry, label))
                if len(self.entries) == self.LIMIT:
                    break
        self.feed.document().setMaximumBlockCount(self.LIMIT)
        self.feed.document().setDefaultFont(self.panel.body.document().defaultFont())
        self.feed.setHtml(''.join(self.panel.document_control.block_html(e, label) for e, label in self.entries))
        bar = self.feed.verticalScrollBar()
        bar.setValue(bar.maximum())
        self._update_summary()

    def append_events(self, entries, expired):
        fragments = []
        previous = len(self.entries)
        for entry in expired:
            if self.entries and self.entries[0][0] is entry:
                self.entries.popleft()
        for entry in entries:
            if label := self._match(entry):
                self.entries.append((entry, label))
                fragments.append(self.panel.document_control.block_html(entry, label))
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
