"""User result notifications and file actions."""
from pathlib import Path
import subprocess
import sys
from PySide6.QtCore import QElapsedTimer, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QDesktopServices, QPainter
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QMenu, QWidget
from . import motion, theme
from .update_notice import UpdateNotice, _notifications_hidden


class ResultNotice(UpdateNotice):
    """顶部通知卡片：不抢焦点，按提示类型自动收起。"""
    _slide_distance = 12
    _card = None
    _pressed_card = None

    def __init__(self, parent):
        super().__init__(parent)
        from .room_artwork import RoomArtwork
        self.artwork = RoomArtwork(())
        theme.signals().changed.connect(self._refresh_artwork_theme)
        self.platform_layout = QHBoxLayout()
        self.platform_layout.setContentsMargins(0, 0, 0, 0)
        self.platform_layout.setSpacing(4)
        self.text_column.layout().removeWidget(self.category)
        self.text_column.layout().insertLayout(0, self.platform_layout)
        self.text_column.layout().insertWidget(1, self.description)
        self.description.hide()
        self.action.hide()
        self.timer.setInterval(3000)
        self.avatar_strip = QWidget(self)
        self.avatar_layout = QHBoxLayout(self.avatar_strip)
        self.avatar_layout.setContentsMargins(0, 0, 0, 0)
        self.avatar_layout.setSpacing(4)
        self.heading.insertWidget(0, self.avatar_strip, 0, Qt.AlignTop)
        self._avatars = {}
        self.avatar_strip.hide()
        self._on_click = None
        self._file_path = ''
        self._screenshot = False
        self._file_message = ''
        self._live_room_action = False
        self._live_clock = QElapsedTimer()
        self._live_timer = QTimer(self)
        self._live_timer.setTimerType(Qt.PreciseTimer)
        self._live_timer.timeout.connect(self._advance_live_motion)
        self._motion.finished.connect(self._live_timer.stop)

    def _open_file_location(self):
        path = Path(self._file_path)
        if sys.platform == 'win32' and path.is_file():
            try:
                subprocess.Popen(['explorer.exe', '/select,', str(path)])
                return
            except OSError:
                pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def contextMenuEvent(self, event):
        from .online_ui import QMenu
        if self._screenshot:
            return
        if not self._file_path:
            return super().contextMenuEvent(event)
        menu = QMenu(self)
        menu.addAction('打开文件位置', self._open_file_location)
        menu.addAction('复制完整路径', lambda _checked=False, path=self._file_path:
                       QApplication.clipboard().setText(path))
        active = self.timer.isActive()
        self.timer.stop()
        try:
            menu.exec(event.globalPos())
        finally:
            menu.deleteLater()
            if active and self.isVisible():
                self.timer.start()
        event.accept()

    def _open_secondary(self):
        if self._card and self.isVisible() and not self._leaving:
            card = self._card
            self.dismiss(animate=False, handled=True)
            card.secondary()

    def _open(self):
        if self._card and (not self.isVisible() or self._leaving):
            return
        if self._live_notice and self._leaving:
            return
        callback = self._on_click
        self.dismiss(animate=self._live_notice and not self._card, handled=True)
        if callback is not None:
            callback()

    def mousePressEvent(self, event):
        if self._card and event.button() == Qt.LeftButton:
            self._pressed_card = self._card
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            if not self._card or self._pressed_card is self._card:
                self._open()
            self._pressed_card = None
            event.accept()
            return
        QFrame.mouseReleaseEvent(self, event)

    def hideEvent(self, event):
        self._live_timer.stop()
        if self._card:
            self._card.closed('hidden')
        super().hideEvent(event)
        if getattr(self.parentWidget(), '_result_notice', None) is self:
            self.parentWidget()._result_notice = None
        self.deleteLater()

    def _set_rooms(self, rooms):
        from .images import load_cached_avatar, load_room_avatar
        from .avatar_widgets import Avatar
        while self.avatar_layout.count():
            widget = self.avatar_layout.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        self._avatars.clear()
        for index, room in enumerate(rooms[:3]):
            room_id = str(room.get("room_id", ""))
            avatar = Avatar(str(room.get("uname") or "?"), index, size=28)
            pixmap = load_cached_avatar(room.get("face")) if room.get("face") else None
            if pixmap is None:
                pixmap = load_room_avatar(room_id)
            if pixmap is not None:
                avatar.set_pixmap_image(pixmap)
            self.avatar_layout.addWidget(avatar)
            self._avatars[room_id] = avatar
        count = self.avatar_layout.count()
        self.avatar_strip.setFixedWidth(count * 28 + max(0, count - 1) * self.avatar_layout.spacing())
        self.avatar_strip.setVisible(bool(self._avatars))
        from .room_artwork import RoomArtwork, add_platform_logos, style_room_notice
        self.artwork = RoomArtwork(() if self._screenshot else rooms)
        while self.platform_layout.count():
            widget = self.platform_layout.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                if widget is not self.category:
                    widget.deleteLater()
        if not self._screenshot:
            add_platform_logos(self.platform_layout, rooms, self.text_column)
        self.platform_layout.addWidget(self.category)
        self.category.show()
        self.platform_layout.addStretch()
        style_room_notice(self, self.artwork)

    def set_room_artwork(self, room_id, pixmap, kind):
        from .room_artwork import style_room_notice
        if self.artwork.set_image(room_id, pixmap, kind):
            style_room_notice(self, self.artwork)

    def _refresh_artwork_theme(self, _mode):
        from .room_artwork import style_room_notice
        style_room_notice(self, self.artwork)

    def paintEvent(self, event):
        super().paintEvent(event)
        from .room_artwork import paint_room_background, notice_frost, notice_source
        source = notice_source(self, self.artwork)
        if source is not None:
            painter = QPainter(self)
            if self._card:
                painter.setOpacity(self._background_opacity)
            paint_room_background(painter, self.rect(), source, theme.RADIUS_LG,
                                  focus=self.artwork.banner is None, frost=notice_frost(self, self.artwork))

    def set_room_avatar(self, room_id, pixmap):
        avatar = self._avatars.get(str(room_id))
        if avatar is not None:
            avatar.set_pixmap_image(pixmap)

    def show_message(self, message, rooms=(), *, kind='info', on_click=None, persistent=False,
                     file_path=None, pending=False, action_text=''):
        from .notification_center import live_notice_action, screenshot_streamer
        self._live_timer.stop()
        self._live_notice = kind == 'live'
        self._screenshot = kind == 'screenshot'
        self._file_path = str(file_path or '')
        show_filename = bool(self._file_path) and not self._screenshot
        self._file_message = message + Path(self._file_path).name if show_filename else message
        self._on_click = None if pending else self._open_file_location if self._file_path else on_click
        self._live_room_action = kind == 'live' and not self._card and not self._file_path and self._on_click is not None
        self.setCursor(Qt.PointingHandCursor if self._on_click else Qt.ArrowCursor)
        self.setToolTip('' if self._screenshot else self._file_path if pending else
                        self._file_path + '\n点击打开文件位置；右键复制完整路径' if self._file_path
                        else ((action_text or '点击跳转') if on_click else ''))
        self._close_timer.stop()
        self._motion.stop()
        self._leaving = False
        self.title.setWordWrap(not show_filename)
        self.title.setText(self._file_message)
        if self._screenshot:
            self.category.setText(screenshot_streamer(rooms))
        elif self._file_path:
            self.category.setText('正在导出' if pending else '导出失败' if kind == 'warning' else '已完成')
        else:
            self.category.setText({'live': '开播提醒', 'warning': '需要留意', 'announcement': '官方公告'}.get(kind, '操作提示'))
        self.action.setVisible(pending or self._on_click is not None)
        self.action.setEnabled(not pending)
        self.action.setText('正在导出…' if pending else '打开文件位置' if self._file_path else
                            (live_notice_action(self.parentWidget()) if kind == 'live' else
                             action_text or ('前往登录' if kind != 'announcement' and '登录' in message else '查看详情')))
        from .feature_mark_ui import mark_notice
        if not self._card:
            mark_notice(self.action, self.parentWidget(), kind)
        if kind == 'announcement':
            from .announcement_style import style_announcement_button
            style_announcement_button(self.action, getattr(self, '_notice_key', None))
        self._set_rooms(rooms)
        symbol, colour = {'live': ('●', theme.PINK),
                          'warning': ('!', '#e8b86d')}.get(kind, ('i', theme.ACCENT))
        self.indicator.setText(symbol)
        self.indicator.setStyleSheet('color: ' + colour + '; font-weight: 600;')
        self.indicator.setVisible(not bool(self._avatars))
        self.timer.setInterval({'live': 5000, 'warning': 6000}.get(kind, 3000))
        if self._card:
            self._apply_card()
        self._resize_to_content()
        self._progress = self._progress if self.isVisible() else 0.0
        if not motion.enabled():
            self._progress = 1.0
        self.setWindowOpacity(self._progress if self._live_notice else 1.0)
        self.reposition()
        self.show()
        self.raise_()
        self.timer.stop()
        if not persistent:
            self.timer.start()
        if self._progress < 1.0:
            self._animate_to(1.0, 240 if self._live_notice else 160)

    def _apply_card(self):
        card = self._card
        self.category.setTextFormat(Qt.PlainText)
        self.category.setWordWrap(True)
        self.category.setText(card.title)
        self.description.setTextFormat(Qt.PlainText)
        self.description.setText(card.subtitle)
        self.description.setVisible(bool(card.subtitle))
        if card.set_icon(self.indicator):
            self.indicator.show()
        if card.duration_ms:
            self.timer.setInterval(card.duration_ms)
        # A keyed redraw can land between mouse down and mouse up.
        self.action.setDown(False)
        self._pressed_card = None
        if not hasattr(self, 'secondary_action'):
            from PySide6.QtWidgets import QPushButton
            self.secondary_action = QPushButton(self)
            self.secondary_action.setObjectName('IconButton')
            self.secondary_action.setProperty('textActionKind', 'plain')
            self.secondary_action.clicked.connect(self._open_secondary)
            self.actions.addWidget(self.secondary_action)
        self.secondary_action.setDown(False)
        self.secondary_action.setVisible(len(card.actions) == 2)

    def refresh_live_room_action(self, label):
        if self._live_room_action and self.action.text() != label:
            self.action.setText(label)
            from .feature_mark_ui import mark_notice
            mark_notice(self.action, self.parentWidget(), 'live')
            self._resize_to_content()
            self.reposition()

    def _resize_to_content(self):
        super()._resize_to_content()
        if self._card:
            self._card.fit_actions(self)
            # Keep the full message in history. Only the transient banner is abbreviated.
            for label, text, lines in ((self.category, self._card.title, 1),
                                       (self.description, self._card.subtitle, 1),
                                       (self.title, self._file_message, 3)):
                width = max(60, self.text_column.width() - (self.platform_layout.spacing() + 18
                                                            if label is self.category and self._avatars else 0))
                if len(text.splitlines()) > lines:
                    text = ' '.join(text.splitlines())
                label.setText(label.fontMetrics().elidedText(text, Qt.ElideRight, width * lines))
            self.text_column.layout().invalidate()
            self.text_column.updateGeometry()
            self.heading.invalidate()
            super()._resize_to_content()
        if self._file_path and not self._screenshot:
            self.title.setText(self.title.fontMetrics().elidedText(
                self._file_message, Qt.ElideMiddle, self.title.width()))
            super()._resize_to_content()

    def _animate_to(self, target, duration):
        if not self._live_notice:
            return super()._animate_to(target, duration)
        # Rewinding a previous entry animation can emit its old initial value.
        with QSignalBlocker(self._motion):
            super()._animate_to(target, duration)
            self._motion.pause()
        # Qt Quick can stall Qt's shared animation clock. Start the entry clock
        # on the next GUI turn so batch creation does not consume the entrance.
        self._live_clock.invalidate()
        if self._leaving:
            self._live_clock.start()
        self._live_timer.start(16)

    def _advance_live_motion(self):
        if not self._live_clock.isValid():
            self._live_clock.start()
        self._motion.setCurrentTime(min(self._live_clock.elapsed(), self._motion.duration()))

    def _motion_frame(self, value):
        self._progress = value
        if self._live_notice:
            self.setWindowOpacity(value)
        self.reposition()


def show_result(parent, message, rooms=(), *, kind='info', on_click=None, persistent=False,
                file_path=None, notice_key=None, pending=False, action_text=''):
    from .notification_center import remember_result
    if getattr(parent, '_closing', False):
        return
    record = remember_result(parent, message, kind=kind, on_click=on_click, file_path=file_path,
                             rooms=rooms, notice_key=notice_key, pending=pending, action_text=action_text)
    if not parent.isVisible() or _notifications_hidden(parent):
        return
    notice = next((item for item in getattr(parent, '_notices', [])
                   if notice_key is not None and getattr(item, '_notice_key', None) == notice_key), None)
    if notice is None:
        notice = ResultNotice(parent)
    notice._notice_key = notice_key
    parent._result_notice = notice
    notice.track_history(record)
    notice.show_message(message, rooms, kind=kind, on_click=on_click,
                        persistent=persistent or pending, file_path=file_path, pending=pending, action_text=action_text)


def show_card(parent, card, message, rooms, kind, persistent):
    """Reuse the host banner, history rows and room art, scoped to a single plugin owner."""
    button = getattr(parent.sidebar, 'notification_button', None)
    if card.merge:
        previous = next((item._card for item in getattr(parent, '_notices', ())
                         if getattr(item, '_card', None) and item._card.notice_key == card.notice_key), None)
        if previous is None and button is not None:
            previous = next((entry.card for entry in reversed(button.center.entries)
                             if entry.card and entry.card.notice_key == card.notice_key), None)
        if previous is not None:
            card.count = previous.count + 1
    labels = [f'{card.progress}%' if card.progress is not None else '', card.group,
              f'共 {card.count} 条' if card.count > 1 else '', card.subtitle]
    card.subtitle = ' · '.join(item for item in labels if item)
    callback = card.primary if card.actions else None
    record = None
    if button is not None:
        center = button.center
        if card.history:
            entry = center.add(message, kind=kind, callback=callback, rooms=rooms, card=card,
                               key=card.notice_key, replace=True,
                               action=card.actions[0][0] if callback else '',
                               secondary_callback=card.secondary if len(card.actions) == 2 else None,
                               secondary_action=card.actions[1][0] if len(card.actions) == 2 else '')
            record = center, entry
        elif card.key is not None:
            center.remove_cards(card.owner, card.key)

    siblings = []
    notice = None
    for item in getattr(parent, '_notices', ()):
        previous = getattr(item, '_card', None)
        if previous is None or previous.owner is not card.owner:
            continue
        if card.key is not None and previous.key == card.key:
            notice = item
            previous.revoke()
        elif previous.position == card.position:
            siblings.append(item)
    if not card.banner or not parent.isVisible() or parent.isMinimized() or _notifications_hidden(parent):
        if notice:
            notice.dismiss(animate=False)
        if not card.history or button is None:
            card.closed('suppressed')
        return
    for oldest in siblings[:max(0, len(siblings) + 1 - card.max_visible)]:
        oldest.dismiss(animate=False)
    if notice is None:
        notice = ResultNotice(parent)
    notice._history_entries.clear()
    notice.track_history(record)
    notice._card = card
    notice._notice_position = card.position
    notice._background_opacity = card.background_opacity
    parent._result_notice = notice
    notice.show_message(message, rooms, kind=kind, on_click=callback,
                        persistent=persistent or card.duration_ms == 0)
