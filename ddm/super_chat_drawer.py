"""Panel-only Super Chat drawer, pointer resizing and chronological cards."""
from PySide6.QtCore import QDateTime, QEasingCurve, QEvent, QPointF, QRect, QRectF, QTimer, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QPushButton,
    QScrollArea, QSizePolicy, QStyle, QVBoxLayout, QWidget,
)

from . import motion_profile, motion, theme
from .super_chat_avatar import SuperChatAvatar
from .super_chat_layout import paint_sc_background, readable_text_color
from .super_chat_model import (
    DEFAULT_DRAWER_COLUMNS, DEFAULT_DRAWER_COLUMN_WIDTH, DEFAULT_DRAWER_ENTRY_LIMIT, SC_PRICE_COLOR, SC_USER_COLOR,
    drawer_column_width, drawer_columns, drawer_entry_limit, format_price, format_remaining,
    remaining_seconds, super_chat_palette,
)
from .super_chat_widgets import SuperChatAvatarView


class DrawerDragButton(QPushButton):
    dragged = Signal(int)
    dragFinished = Signal(bool)
    resizeRequested = Signal(int)

    def __init__(self, parent, *, handle=False):
        super().__init__(parent)
        self.handle = handle
        self._origin = None
        self._dragging = False
        self.setCursor(Qt.SizeVerCursor)
        self.setAutoDefault(False)
        self.setFocusPolicy(Qt.StrongFocus)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._origin = event.globalPosition().y()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._origin is None:
            return super().mouseMoveEvent(event)
        offset = round(event.globalPosition().y() - self._origin)
        if self._dragging or abs(offset) >= QApplication.startDragDistance():
            self._dragging = True
            self.dragged.emit(offset)
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._dragging:
            self.dragged.emit(round(event.globalPosition().y() - self._origin))
            self._finish(True)
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            self._origin = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.handle and event.button() == Qt.LeftButton:
            self._origin = None
            self.setDown(False)
            self.resizeRequested.emit(0)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _finish(self, accepted):
        dragged = self._dragging
        self._origin, self._dragging = None, False
        if dragged:
            self.setDown(False)
            self.dragFinished.emit(accepted)

    def event(self, event):
        if event.type() == QEvent.UngrabMouse:
            self._finish(False)
        return super().event(event)

    def keyPressEvent(self, event):
        key = event.key()
        if self.handle and key in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Home, Qt.Key_Escape):
            self.resizeRequested.emit({Qt.Key_Up: -24, Qt.Key_Down: 24}.get(key, 0))
            event.accept()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.handle or self.text():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(theme.qcolor(theme.TEXT3), 1.5, Qt.SolidLine, Qt.RoundCap))
        center = self.rect().center()
        painter.drawLine(center.x() - 14, center.y(), center.x() + 14, center.y())


class _DrawerStatusLabel(QLabel):
    clock_ink = None

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.clock_ink is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(self.clock_ink, 1.2, Qt.SolidLine, Qt.RoundCap))
        center = QPointF(11, self.height() / 2)
        painter.drawEllipse(center, 5, 5)
        painter.drawLine(center - QPointF(0, 2.5), center)
        painter.drawLine(center, center + QPointF(2.5, 1))


class DrawerChatCard(QFrame):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName('SCFeedCard')
        self.setMinimumHeight(73)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.header = QWidget(self)
        top = QHBoxLayout(self.header)
        top.setContentsMargins(8, 4, 8, 4)
        top.setSpacing(6)
        self.name, self.price, self.sent = (QLabel(textFormat=Qt.PlainText) for _ in range(3))
        self.status = _DrawerStatusLabel(textFormat=Qt.PlainText)
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.avatar_image = SuperChatAvatar(self)
        self.avatar = SuperChatAvatarView(self.header, image=self.avatar_image, name=self.name)
        self.avatar_image.changed.connect(self.avatar.update)
        top.addWidget(self.avatar)
        identity = QVBoxLayout()
        identity.setSpacing(0)
        identity.addWidget(self.name)
        identity.addWidget(self.price)
        top.addLayout(identity, 1)
        metadata = QVBoxLayout()
        metadata.setSpacing(0)
        for label in (self.sent, self.status):
            label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            metadata.addWidget(label, 0, Qt.AlignRight)
        top.addLayout(metadata)
        box.addWidget(self.header)
        body = QVBoxLayout()
        body.setContentsMargins(8, 5, 8, 5)
        self.message = QLabel(textFormat=Qt.PlainText, wordWrap=True)
        self.message.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.message.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        body.addWidget(self.message)
        box.addLayout(body)
        self.entry = {}
        self._active = None
        self._colours = None

    def set_entry(self, entry):
        changed = self.entry != entry
        self.entry = entry
        if changed:
            self.name.setText(entry['uname'] or '匿名')
            self.name.setToolTip(self.name.text())
            # Only start network requests when the cards come into view.
            self.avatar_image.set_url(entry.get('face'), cached_only=True)
            self.avatar.update()
            self.price.setText(format_price(entry['price']))
            self.sent.setText(QDateTime.fromSecsSinceEpoch(entry['start_time']).toString('HH:mm')
                              if entry['start_time'] else '')
            self.message.setText(entry['message'])
            self.refresh_style()
        self.tick()

    def refresh_style(self):
        active = remaining_seconds(self.entry['end_time']) > 0
        self._active = active
        tier = super_chat_palette(self.entry['price'])
        accent = tier['background_bottom_color']
        background, header = (accent, tier['background_color']) if active else (theme.CONTENT, theme.CONTENT_HOVER)
        self._colours = (background, header)
        self._history_accent = None if active else accent
        header_ink = SC_USER_COLOR if active else readable_text_color(header).name()
        price_ink = SC_PRICE_COLOR if active else header_ink
        body_ink = readable_text_color(background).name()
        self.name.setStyleSheet(f'background:transparent;color:{header_ink};font-weight:600')
        self.price.setStyleSheet(f'background:transparent;color:{price_ink};font-weight:600')
        self.sent.setStyleSheet(f'background:transparent;color:{header_ink};font-size:11px')
        if active:
            self.status.clock_ink = None
            self.status.setStyleSheet(f'background:transparent;color:{header_ink};font-size:12px')
        else:
            badge = theme.BG
            self.status.clock_ink = readable_text_color(badge)
            ink = self.status.clock_ink.name()
            border = theme.mix(badge, ink, .46)
            self.status.setStyleSheet(f'background:{badge};color:{ink};font-size:12px;font-weight:700;'
                                      f'border:1px solid {border};border-radius:9px;padding:1px 6px 1px 20px')
        self.message.setStyleSheet(f'background:transparent;color:{body_ink}')
        self.update()

    def paintEvent(self, event):
        if self._colours is None:
            return
        painter = QPainter(self)
        paint_sc_background(painter, QRectF(self.rect()).adjusted(.5, .5, -.5, -.5),
                            *self._colours, self.header.height(), accent=self._history_accent,
                            border=theme.qcolor(theme.BORDER_STRONG) if not self._active else None)
        painter.end()

    def tick(self):
        left = remaining_seconds(self.entry['end_time'])
        if (left > 0) != self._active:
            self.refresh_style()
        self.status.setText(f'剩余 {format_remaining(left)}' if left else '已过期')


class SuperChatDrawer(QFrame):
    modeChanged = Signal(bool)
    SNAP_HEIGHT = 70

    def __init__(self, panel, header):
        super().__init__(panel)
        self.setObjectName('SCFeedDrawer')
        self.panel = panel
        self.room_id = ''
        self.enabled = True
        self.column_limit = DEFAULT_DRAWER_COLUMNS
        self.column_width = DEFAULT_DRAWER_COLUMN_WIDTH
        self.entry_limit = DEFAULT_DRAWER_ENTRY_LIMIT
        self._timeline = []
        self.cards = {}
        self._placement = None
        self._open = False
        self._follow_tail = True
        self._preferred_height = 320
        self._drag_origin = None
        self._floating_glass = False
        self.trigger = DrawerDragButton(header)
        self.trigger.setObjectName('SCFeedTrigger')
        self.trigger.setFixedSize(24, 24)
        self.trigger.setText('SC')
        self.trigger.clicked.connect(self.toggle)

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.empty = QLabel('暂无醒目留言', alignment=Qt.AlignCenter)
        self.empty.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        box.addWidget(self.empty, 1)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.scroll.setAccessibleName('醒目留言时间线，最新消息在底部')
        self.scroll.setFocusPolicy(Qt.StrongFocus)
        self.feed = QWidget()
        self.grid = QGridLayout(self.feed)
        self.grid.setContentsMargins(8, 6, 8, 6)
        self.grid.setSpacing(6)
        self.grid.setAlignment(Qt.AlignBottom)
        self.grid.setSizeConstraint(QLayout.SetMinimumSize)
        self.scroll.setWidget(self.feed)
        self._avatar_timer = QTimer(self, interval=30, singleShot=True)
        self._avatar_timer.timeout.connect(self._load_visible_avatars)
        self.scroll.viewport().installEventFilter(self)
        bar = self.scroll.verticalScrollBar()
        bar.rangeChanged.connect(self._scroll_range_changed)
        bar.valueChanged.connect(self._track_scroll)
        box.addWidget(self.scroll, 1)
        self.handle = DrawerDragButton(self, handle=True)
        self.handle.setObjectName('SCFeedResize')
        self.handle.setFixedHeight(23)
        self.handle.setToolTip('上拖到顶或双击可收起。方向键调整高度，Home 收回。')
        self.handle.setAccessibleName('调整 SC 抽屉高度，双击收起')
        self.handle.resizeRequested.connect(self._keyboard_resize)
        self.handle_row = QHBoxLayout()
        self.handle_row.setContentsMargins(8, 2, 8, 6)
        self.handle_row.addWidget(self.handle)
        box.addLayout(self.handle_row)
        for button in (self.trigger, self.handle):
            button.dragged.connect(self._drag)
            button.dragFinished.connect(self._finish_drag)

        self._snap = QVariantAnimation(self, duration=motion_profile.value('drawer'),
                                        easingCurve=motion_profile.curve('drawer', QEasingCurve.OutCubic))
        self._snap.setEndValue(0)
        self._snap.valueChanged.connect(self._set_height)
        self._snap.finished.connect(lambda: self._set_height(0))
        theme.signals().changed.connect(self._refresh_style)
        self._refresh_style()
        self.trigger.hide()
        self.hide()

    @property
    def opened(self):
        return self._open

    @property
    def entries(self):
        return self._timeline[-self.entry_limit:]

    def _max_height(self):
        bar = self.panel.composer_bar
        usable = self.panel.height() - self.panel.header.height() - (0 if bar.isHidden() else bar.height())
        return max(0, usable - min(120, max(0, usable // 3)))

    def _snap_height(self):
        return max(self.handle_row.minimumSize().height(), min(self.SNAP_HEIGHT, self._max_height() // 2))

    def configure(self, settings):
        self.column_limit = drawer_columns(settings.get('super_chat_drawer_columns'))
        self.column_width = drawer_column_width(settings.get('super_chat_drawer_column_width'))
        self.entry_limit = drawer_entry_limit(settings.get('super_chat_drawer_entry_limit'))
        self.enabled = (settings.get('super_chat_drawer_enabled', True) is True
                        and bool(settings.get('super_chat_enabled', True)))
        self._sync_trigger()
        if self.opened:
            self._render()

    def set_room(self, room_id):
        if room_id == self.room_id:
            return
        self.room_id = room_id
        self._timeline = []
        self._follow_tail = True
        self._render()
        self._sync_trigger()

    def set_entries(self, entries):
        self._timeline = entries
        self._sync_trigger()
        if self.opened:
            self._render()

    def geometry_changed(self):
        maximum = self._max_height()
        if self.opened and (maximum < 46 or self.height() > maximum):
            self._set_height(maximum if maximum >= 46 else 0)
        self._sync_trigger()
        if self.opened:
            self._render()

    def _sync_trigger(self):
        entries = self.entries
        supported = self.enabled and (self.room_id.isdigit() or bool(entries))
        if not supported and self.opened:
            self._snap.stop()
            self._set_height(0)
        count = sum(remaining_seconds(entry['end_time']) == 0 for entry in entries)
        state = '收起' if self.opened else '展开'
        description = f'{state}醒目留言抽屉，显示 {len(entries)}/{self.entry_limit} 条，已过期 {count} 条'
        self.trigger.setToolTip(description + '。按住按钮向下拖或点击展开。')
        self.trigger.setAccessibleName(description)
        self.trigger.setVisible(supported)
        self.trigger.setEnabled(self._max_height() >= 46)

    def toggle(self):
        self._snap.stop()
        self._set_height(0 if self.opened else self._preferred_height)

    def _set_height(self, requested):
        height = min(self._max_height(), max(0, int(requested)))
        opened = bool(height)
        previous, self._open = self._open, opened
        focus = QApplication.focusWidget()
        if previous and not opened and focus is not None and self.isAncestorOf(focus):
            self.trigger.setFocus()
        if opened:
            self.setFixedHeight(height)
        self.setVisible(opened)
        if previous != opened:
            self.trigger.setProperty('expanded', opened)
            self.trigger.style().unpolish(self.trigger)
            self.trigger.style().polish(self.trigger)
            self._sync_trigger()
            if opened:
                self._render()
            self.modeChanged.emit(opened)

    def _drag(self, offset):
        if self._drag_origin is None:
            self._snap.stop()
            self._drag_origin = self.height() if self.opened else 0
        requested = self._drag_origin + offset
        if requested <= 0:
            self._drag_origin = None
            self.handle.setText('')
            if self.opened:
                self._set_height(0)
            return
        height = max(self.handle_row.minimumSize().height(), requested)
        self.handle.setText('松开收回' if height <= self._snap_height() else '')
        self._set_height(height)

    def _finish_drag(self, accepted):
        initial, self._drag_origin = self._drag_origin, None
        self.handle.setText('')
        if not accepted:
            self._set_height(initial or 0)
        elif self.opened and self.height() <= self._snap_height():
            if motion.enabled():
                self._snap.setStartValue(self.height())
                self._snap.start()
            else:
                self._set_height(0)
        elif self.opened:
            self._preferred_height = self.height()

    def _keyboard_resize(self, offset):
        self._snap.stop()
        height = self.height() + offset
        if not offset or height <= self._snap_height():
            self._set_height(0)
        else:
            self._set_height(height)
            self._preferred_height = self.height()

    def _track_scroll(self, value):
        bar = self.scroll.verticalScrollBar()
        self._follow_tail = value >= bar.maximum() - 2
        self._avatar_timer.start()

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() in (QEvent.Resize, QEvent.Show):
            self._avatar_timer.start()
        return super().eventFilter(watched, event)

    def _load_visible_avatars(self):
        viewport = self.scroll.viewport()
        if not viewport.isVisible():
            return
        visible = QRect(self.feed.mapFrom(viewport, viewport.rect().topLeft()), viewport.size())
        for card in self.cards.values():
            if card.geometry().intersects(visible):
                card.avatar_image.load_if_missing()

    def _scroll_range_changed(self, _minimum, maximum):
        if self._follow_tail:
            self.scroll.verticalScrollBar().setValue(maximum)

    def _render(self):
        scrollbar = self.style().pixelMetric(QStyle.PM_ScrollBarExtent)
        available = self.panel.width() - scrollbar - 10
        columns = min(self.column_limit, max(1, available // (self.column_width + self.grid.spacing())))
        entries = self.entries
        identifiers = tuple(entry['id'] for entry in entries)
        placement = (columns, identifiers)
        if self._placement != placement:
            self._placement = placement
            while self.grid.count():
                self.grid.takeAt(0)
            for column in range(self.grid.columnCount()):
                self.grid.setColumnStretch(column, 0)
            for column in range(columns):
                self.grid.setColumnStretch(column, 1)
            for chat_id in self.cards.keys() - set(identifiers):
                card = self.cards.pop(chat_id)
                card.hide()
                card.deleteLater()
            for index, chat_id in enumerate(identifiers):
                if chat_id not in self.cards:
                    self.cards[chat_id] = DrawerChatCard(self.feed)
                row, column = divmod(index, columns)
                self.grid.addWidget(self.cards[chat_id], row, column)
        for entry in entries:
            self.cards[entry['id']].set_entry(entry)
        self.empty.setVisible(not entries)
        self.scroll.setVisible(bool(entries))
        if self.opened and entries:
            self._avatar_timer.start()

    def tick(self):
        if self.opened:
            for card in self.cards.values():
                card.tick()

    def set_floating_glass(self, enabled):
        if enabled == self._floating_glass:
            return
        self._floating_glass = enabled
        self._refresh_surface()

    def _refresh_style(self):
        ink = readable_text_color(theme.ACCENT).name()
        self.trigger.setStyleSheet(f'#SCFeedTrigger {{background:transparent;color:{theme.TEXT1};'
                                   f'border:1px solid transparent;border-radius:{theme.RADIUS_MD}px;'
                                   f'font-size:13px;font-weight:700;padding:0;outline:none}}'
                                   f'#SCFeedTrigger:hover {{background:{theme.CONTENT_HOVER};border-color:{theme.ACCENT}}}'
                                   f'#SCFeedTrigger[expanded="true"] {{background:{theme.ACCENT};color:{ink}}}'
                                   f'#SCFeedTrigger:focus {{border-color:{theme.ACCENT}}}')
        self._refresh_surface()
        for card in self.cards.values():
            card.refresh_style()

    def _refresh_surface(self):
        background = 'transparent' if self._floating_glass else theme.ELEVATED
        self.setStyleSheet(f'#SCFeedDrawer {{background:{background}}}'
                           f'#SCFeedDrawer QLabel {{color:{theme.TEXT1}}}'
                           f'#SCFeedDrawer QScrollArea {{background:{background}}}'
                           f'#SCFeedResize {{background:{theme.CONTENT_HOVER};color:{theme.TEXT2};'
                           f'border:1px solid {theme.BORDER_STRONG};border-radius:{theme.RADIUS_MD}px;'
                           f'font-size:11px;padding:0}}'
                           f'#SCFeedResize:hover, #SCFeedResize:focus {{background:{theme.ACCENT_SOFT};'
                           f'border-color:{theme.ACCENT}}}')
        self.scroll.viewport().setAutoFillBackground(not self._floating_glass)
        self.feed.setAutoFillBackground(not self._floating_glass)
