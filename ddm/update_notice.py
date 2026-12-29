"""Update indicators and update notification presentation."""
from math import ceil

from PySide6.QtCore import QEasingCurve, QElapsedTimer, QEvent, QPoint, QRectF, Qt, QTimer, Signal, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPen, QTextOption
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
                               QStyledItemDelegate, QTextBrowser, QVBoxLayout, QWidget)
from .corner_geometry import continuous_path
from . import motion_profile, app_icon, motion, theme
from .ui.progress import SettingsProgressBar
from .update_notice_details import notice_details_html
from .update_version import release_label
from .widget_support import TILE_BAR_HEIGHT, _repolish
from .window_fullscreen import set_presentation_owner


class UpdateDot(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(8, 8)
        self.setStyleSheet('background: #ff5263; border: none; border-radius: 4px;')
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        if parent:
            parent.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Resize, QEvent.Show):
            self.move(watched.width() - 16, (watched.height() - 8) // 2)
        return False


def set_update_dot(widget, active):
    if not hasattr(widget, '_update_dot'):
        widget._update_dot = UpdateDot(widget)
    widget._update_dot.move(widget.width() - 16, (widget.height() - 8) // 2)
    widget._update_dot.setVisible(active)
    widget._update_dot.raise_()


class UpdateNavDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if index.data(Qt.UserRole + 1):
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor('#ff5263'))
            painter.drawEllipse(option.rect.right() - 22, option.rect.center().y() - 4, 8, 8)
            painter.restore()


class UpdateNotice(QFrame):
    """不抢焦点的悬浮更新提醒，十秒后自动收起。"""
    activated = Signal()
    dismissed = Signal(object)
    updateRequested = Signal(str)
    _slide_distance = motion_profile.value('notice', 'distance')
    _notice_position = 'top_left'

    def __init__(self, parent):
        super().__init__(parent, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self._fullscreen_owner = None
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setObjectName('UpdateNotice')
        self._history_entries = set()
        self._update_rows = {}
        self._offered_versions = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 12, 14)
        layout.setSpacing(12)
        self.heading = QHBoxLayout()
        self.heading.setSpacing(10)
        self.indicator = QLabel(self)
        self.indicator.setFixedSize(28, 28)
        self._sync_app_icon()
        self.heading.addWidget(self.indicator, 0, Qt.AlignTop)
        self.text_column = QWidget(self)
        self.text_column.setMinimumWidth(0)
        content = QVBoxLayout(self.text_column)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(4)
        self.category = QLabel('版本更新')
        self.category.setObjectName('NoticeHeading')
        content.addWidget(self.category)
        self.title = QLabel('')
        self.title.setObjectName('NoticeText')
        self.title.setTextFormat(Qt.PlainText)
        self.title.setWordWrap(True)
        self.title.setMinimumWidth(0)
        content.addWidget(self.title)
        self.description = QLabel('查看更新说明，选择是否安装。')
        self.description.setObjectName('NoticeDescription')
        self.description.setWordWrap(True)
        content.addWidget(self.description)
        self.heading.addWidget(self.text_column, 1)
        close = QPushButton('×')
        close.setObjectName('NoticeClose')
        close.setFixedSize(24, 24)
        close.setToolTip('关闭提示')
        close.clicked.connect(self._dismiss_by_user)
        self.heading.addWidget(close, 0, Qt.AlignTop)
        layout.addLayout(self.heading)
        self.updates_scroll = None
        self.action = QPushButton('查看更新')
        self.action.setObjectName('PrimaryButton')
        self.action.clicked.connect(self._open)
        self.actions = QHBoxLayout()
        self.actions.addStretch(1)
        self.actions.addWidget(self.action)
        self.details_action = QPushButton('查看详情', self)
        self.details_action.setObjectName('IconButton')
        self.details_action.setProperty('textActionKind', 'plain')
        self.details_action.clicked.connect(self._toggle_details)
        self.details_action.hide()
        self.actions.addWidget(self.details_action)
        layout.addLayout(self.actions)
        self.settings_action = None
        self.details = QTextBrowser(self)
        self.details.setObjectName('UpdateNotes')
        self.details.setAccessibleName('更新详情')
        self.details.setFrameShape(QFrame.NoFrame)
        self.details.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.details.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.details.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.details.document().setDocumentMargin(0)
        self.details.hide()
        layout.addWidget(self.details)
        self._detail_entries = []
        self._hovered = False
        self._menu_open = False
        self._paused_ms = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.dismiss)
        self._countdown = SettingsProgressBar(self)
        self._countdown.setAccessibleName('通知自动关闭剩余时间')
        self._countdown.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._countdown.setFixedHeight(3)
        self._countdown.hide()
        self._countdown_tick = QTimer(self)
        self._countdown_tick.timeout.connect(self._sync_countdown)
        self._progress = 1.0
        self._leaving = False
        self._live_notice = False
        self._stack_offset = 0
        self._stack_clock = QElapsedTimer()
        self._stack_timer = QTimer(self)
        self._stack_timer.setTimerType(Qt.PreciseTimer)
        self._stack_timer.timeout.connect(self._advance_stack)
        self._motion = QVariantAnimation(self)
        self._motion.setEasingCurve(motion_profile.curve('notice', QEasingCurve.OutCubic))
        self._motion.valueChanged.connect(self._motion_frame)
        self._motion.finished.connect(self._motion_finished)
        # Closing must complete even if Qt's shared animation clock stops advancing.
        self._close_timer = QTimer(self)
        self._close_timer.setSingleShot(True)
        self._close_timer.timeout.connect(self._motion_finished)
        parent.installEventFilter(self)
        sidebar = getattr(parent, 'sidebar', None)
        if isinstance(sidebar, QWidget):
            sidebar.installEventFilter(self)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._countdown.setGeometry(16, self.height() - 8, max(0, self.width() - 32), 3)

    def enterEvent(self, event):
        super().enterEvent(event)
        self._hovered = True
        self._update_auto_close()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._hovered = False
        self._update_auto_close()

    def _set_auto_close(self, duration_ms):
        self.timer.stop()
        self._paused_ms = duration_ms or None
        if duration_ms:
            self._countdown.setMaximum(duration_ms)
        self._update_auto_close()

    def _update_auto_close(self):
        # A menu can cause a leave event, and details may outlast the hover.
        if self._hovered or self._menu_open or not self.details.isHidden():
            if self.timer.isActive():
                self._paused_ms = self.timer.remainingTime()
                self.timer.stop()
        elif self._paused_ms is not None:
            self.timer.start(self._paused_ms)
            self._paused_ms = None
        if self.timer.isActive():
            self._countdown_tick.start(33 if motion.enabled() else 150)
        else:
            self._countdown_tick.stop()
        self._sync_countdown()

    def _sync_countdown(self):
        remaining = self._paused_ms if self._paused_ms is not None else self.timer.remainingTime()
        if remaining < 0 or self._menu_open or not self.details.isHidden():
            self._countdown_tick.stop()
            self._countdown.hide()
            return
        self._countdown.setValue(min(remaining, self._countdown.maximum()))
        self._countdown.show()

    def show_offer(self, offer, *, persistent=False):
        if _notifications_hidden(self.parentWidget()):
            return
        was_visible = self.isVisible()
        self._close_timer.stop()
        self._motion.stop()
        self._leaving = False
        if not self._update_rows:
            self.title.setText('发现新版本 v' + release_label(offer))
        self._resize_to_content()
        self._progress = self._progress if was_visible else 0.0
        if not motion.enabled():
            self._progress = 1.0
        self.setWindowOpacity(self._progress)
        self.reposition()
        self.show()
        self.raise_()
        self._set_auto_close(0 if persistent else 10_000)
        if self._progress < 1.0:
            self._animate_to(1.0, motion_profile.value('notice'))

    def _animate_to(self, target, duration):
        start = self._progress
        self._motion.stop()
        self._motion.setCurrentTime(0)
        self._motion.setDuration(duration)
        self._motion.setStartValue(start)
        self._motion.setEndValue(target)
        self._motion.start()

    def _motion_frame(self, value):
        self._progress = value
        self.setWindowOpacity(value)
        self.reposition()

    def _motion_finished(self):
        if self._leaving:
            self._close_timer.stop()
            self._motion.stop()
            self.hide()

    def paintEvent(self, event):
        from .skin_parts import values_for
        from PySide6.QtGui import QPainterPath, QPixmap
        custom = values_for('notices')
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity(getattr(self, '_background_opacity', 1.0))
        painter.setBrush(theme.qcolor(custom.get('background', theme.ELEVATED)))
        painter.setPen(Qt.NoPen if custom.get('border_width') == 0 else
            QPen(theme.qcolor(custom.get('border_color', 'rgba(131, 131, 145, 0.31)')),
                 custom.get('border_width', 1)))
        radius = custom.get('radius', theme.RADIUS_LG)
        painter.drawPath(continuous_path(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), radius))
        if custom.get('image'):
            clip = QPainterPath()
            clip.addPath(continuous_path(QRectF(self.rect()), radius))
            painter.setClipPath(clip)
            painter.drawPixmap(self.rect(), QPixmap(custom['image']))

    def _toggle_details(self):
        if self.details.isHidden():
            self.details.setHtml(notice_details_html(self._detail_entries))
            self.details.verticalScrollBar().setValue(0)
            self.details.show()
            self.details_action.setText('收起详情')
        else:
            self.details.hide()
            self.details_action.setText('查看详情')
        self._update_auto_close()
        self._resize_to_content()

    def _resize_to_content(self):
        self.ensurePolished()
        count = len(self._update_rows)
        preferred = 380 if count == 1 else 420
        if count > 1:
            preferred = max(preferred, self.fontMetrics().horizontalAdvance('128.00 MB / 128.00 MB · 12.34 MB/s') + 180)
        owner = self._fullscreen_owner or self.parentWidget()
        width = min(preferred, max(80, owner.width() - 32))
        self.setFixedWidth(width)
        if count > 1:
            available = max(80, width - 48)
            rows_height = self.updates.totalHeightForWidth(available)
            if rows_height < 0:
                rows_height = self.updates.totalSizeHint().height()
            self.updates_scroll.setFixedHeight(min(rows_height, max(100, owner.height() // 2)))
        details_visible = not self.details.isHidden()
        if details_visible:
            self.details.setFixedHeight(0)
        self.layout().invalidate()
        height = self.layout().totalHeightForWidth(width)
        if height < 0:
            height = self.layout().totalSizeHint().height()
        height = max(76, height)
        if details_visible:
            margins = self.layout().contentsMargins()
            document = self.details.document()
            document.setTextWidth(max(1, width - margins.left() - margins.right()))
            remaining = max(0, owner.height() - self._stack_inset() - height - 16)
            details_height = min(ceil(document.size().height()), remaining, 320)
            self.details.setFixedHeight(details_height)
            height += details_height
        self.setFixedHeight(height)
        self.layout().activate()
        self.text_column.layout().activate()
        if details_visible:
            document.setTextWidth(max(1, self.details.viewport().width()))
        self._reflow()

    def set_presentation_owner(self, owner):
        parent = self.parentWidget()
        fullscreen_owner = None if owner is parent else owner
        if fullscreen_owner is self._fullscreen_owner:
            return
        if self._fullscreen_owner is not None:
            self._fullscreen_owner.removeEventFilter(self)
        self._fullscreen_owner = fullscreen_owner
        if fullscreen_owner is not None:
            fullscreen_owner.installEventFilter(self)
        set_presentation_owner(self, owner)
        if not self.isVisible():
            return
        self._resize_to_content()
        self.reposition()

    def reposition(self):
        owner = self._fullscreen_owner or self.parentWidget()
        offset = round(-self._slide_distance * (1 - self._progress)) if motion.enabled() else 0
        x = max(0, min(16, owner.width() - self.width() - 16)) + offset
        y = self._stack_inset()
        if self._notice_position.endswith('_right'):
            x = owner.width() - self.width() - x
        if self._notice_position.startswith('bottom_'):
            y = owner.height() - self.height() - y
        self.move(owner.mapToGlobal(QPoint(x, y)))

    def _stack_inset(self):
        inset = 20
        if self._fullscreen_owner is not None:
            if self._notice_position.startswith('bottom_'):
                bar = getattr(self._fullscreen_owner, 'bottom', None)
                inset = TILE_BAR_HEIGHT + getattr(bar, 'timeline_height', 0) + 16
            else:
                inset = theme.TILE_CONTROL_HEIGHT + 16
        for notice in getattr(self.parentWidget(), '_notices', []):
            if notice is self:
                break
            if notice._notice_position == self._notice_position and notice.isVisible():
                inset += notice.height() + 8 + notice._stack_offset
        return inset + self._stack_offset

    def _advance_stack(self):
        # The next notice owns the closing gap. Later entries follow that same offset.
        fraction = min(1.0, self._stack_clock.elapsed() / 180)
        self._stack_offset = round(self._stack_start * (1 - fraction) ** 3)
        if not self._stack_offset:
            self._stack_timer.stop()
        self._reflow()

    def _reflow(self):
        for notice in getattr(self.parentWidget(), '_notices', []):
            notice.reposition()

    def showEvent(self, event):
        parent = self.parentWidget()
        if not hasattr(parent, '_notices'):
            parent._notices = []
        if self not in parent._notices:
            parent._notices.append(self)
        tile = getattr(parent, '_fullscreen_tile', None)
        if tile is not None and tile.isWindow() and tile.isVisible():
            self.set_presentation_owner(tile)
        super().showEvent(event)
        self._reflow()

    def hideEvent(self, event):
        self._hovered = False
        self._set_auto_close(0)
        self.details.hide()
        self.details_action.setText('查看详情')
        self._close_timer.stop()
        parent = self.parentWidget()
        notices = getattr(parent, '_notices', [])
        self._stack_timer.stop()
        if self in notices:
            index = notices.index(self)
            notices.pop(index)
            following = next((item for item in notices[index:]
                              if item._notice_position == self._notice_position), None)
            if (following is not None and self._live_notice and self._leaving
                    and parent.isVisible() and not getattr(parent, '_closing', False) and motion.enabled()):
                following._stack_offset += self.height() + 8 + self._stack_offset
                following._stack_start = following._stack_offset
                following._stack_clock.start()
                following._stack_timer.start(16)
        self._stack_offset = 0
        self.set_presentation_owner(self.parentWidget())
        super().hideEvent(event)
        self._reflow()
        # Refresh the mask after the surviving notices have reached their new positions.
        layer = getattr(getattr(parent, 'wall', None), '_quick_danmaku_layer', None)
        if layer is not None and not getattr(parent, '_closing', False):
            layer.show()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._open_settings()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _sync_app_icon(self):
        icon = self.parentWidget().windowIcon()
        if icon.isNull():
            icon = app_icon.load_icon(None)
        self.indicator.setPixmap(icon.pixmap(self.indicator.size(), self.indicator.devicePixelRatioF()))

    def eventFilter(self, watched, event):
        kind = event.type()
        parent = self.parentWidget()
        if (watched is parent and kind == QEvent.WindowIconChange and not self.indicator.text()
                and not getattr(self, '_card', None)):
            self._sync_app_icon()
        if not self.isVisible():
            return False
        if watched is (self._fullscreen_owner or parent):
            if kind == QEvent.Resize:
                self._resize_to_content()
            if kind in (QEvent.Move, QEvent.Resize, QEvent.WindowStateChange):
                self.reposition()
        if watched in (parent, self._fullscreen_owner):
            if kind == QEvent.Hide:
                self.dismiss(animate=False)
        elif kind in (QEvent.Move, QEvent.Resize, QEvent.Show, QEvent.Hide):
            self.reposition()
        return False

    def track_history(self, record):
        if record is not None and record[1] is not None:
            self._history_entries.add(record)

    def _dismiss_by_user(self):
        versions = dict(self._offered_versions)
        self.dismiss(handled=True)
        self.dismissed.emit(versions)

    def dismiss(self, animate=True, *, handled=False):
        if handled:
            for center, entry in self._history_entries:
                entry.unread = False
                center._sync()
            self._history_entries.clear()
        self._set_auto_close(0)
        if (animate and self.isVisible() and self.parentWidget().isVisible()
                and not getattr(self.parentWidget(), '_closing', False) and motion.enabled()):
            self._leaving = True
            self._animate_to(0.0, motion_profile.value('notice', 'close'))
            if not self._close_timer.isActive():
                self._close_timer.start(self._motion.duration() + 100)  # Allow the normal exit its final frame.
        else:
            self._motion.stop()
            self.hide()

    def _open(self):
        if self._update_rows:
            for key, (_, _, button) in self._update_rows.items():
                if button.isEnabled() and button.property('phase') != 'ready':
                    self.updateRequested.emit(key)
            return
        self.dismiss(animate=False, handled=True)
        self.activated.emit()

    def _open_settings(self):
        self.dismiss(animate=False, handled=True)
        self.activated.emit()

    def set_updates(self, entries):
        from .update_progress_ui import UpdateProgress
        self._offered_versions = {entry['key']: entry['version'] for entry in entries if 'version' in entry}
        single = len(entries) == 1
        if self.updates_scroll is None:
            self.updates_container = QWidget(self)
            self.updates = QVBoxLayout(self.updates_container)
            self.updates.setContentsMargins(0, 0, 0, 0)
            self.updates.setSpacing(10)
            self.updates_scroll = QScrollArea(self)
            self.updates_scroll.setFrameShape(QFrame.NoFrame)
            self.updates_scroll.setWidgetResizable(True)
            self.updates_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.updates_scroll.setWidget(self.updates_container)
            self.layout().insertWidget(1, self.updates_scroll)
            self.settings_action = QPushButton('前往设置', self)
            self.settings_action.setObjectName('IconButton')
            self.settings_action.clicked.connect(self._open_settings)
            self.actions.addWidget(self.settings_action)
            self.actions.setSpacing(8)
            self.layout().setSpacing(10)
        keys = {entry['key'] for entry in entries}
        for key in set(self._update_rows) - keys:
            widget, _, _ = self._update_rows.pop(key)
            self.updates.removeWidget(widget)
            self.actions.removeWidget(widget)
            self.layout().removeWidget(widget)
            widget.hide()
            widget.deleteLater()
        for entry in entries:
            key = entry['key']
            if key not in self._update_rows:
                widget = QWidget(self)
                body = QVBoxLayout(widget)
                body.setContentsMargins(0, 0, 0, 0)
                title = QLabel(entry['title'], widget)
                title.setObjectName('UpdateItemTitle')
                title.setTextFormat(Qt.PlainText)
                title.setWordWrap(True)
                body.addWidget(title)
                button = QPushButton('下载更新', widget)
                button.setObjectName('IconButton')
                button.setProperty('updateReady', False)
                button.clicked.connect(lambda checked=False, k=key: self.updateRequested.emit(k))
                progress = UpdateProgress(widget, button=button)
                body.addWidget(progress)
                self._update_rows[key] = widget, progress, button
            widget, _, button = self._update_rows[key]
            title = widget.findChild(QLabel, 'UpdateItemTitle')
            title.setText(entry['title'])
            title.setVisible(not single)
            if button.property('noticePrimary') != single:
                button.setProperty('noticePrimary', single)
                _repolish(button)
            button.setEnabled(entry.get('enabled', True))
            button.setToolTip(entry.get('hint', ''))
        self._layout_update_rows([entry['key'] for entry in entries])
        if self._detail_entries != entries:
            self._detail_entries = list(entries)
            if not self.details.isHidden():
                self.details.setHtml(notice_details_html(entries))
        self.details_action.setVisible(bool(entries))
        if not entries:
            self.details.hide()
            self._update_auto_close()
            self.details_action.setText('查看详情')
        self.action.setText('全部下载')
        self.action.setVisible(len(entries) > 1)
        self.settings_action.show()
        self.category.setVisible(not entries)
        if self.title.property('updateHeadline') != bool(entries):
            self.title.setProperty('updateHeadline', bool(entries))
            _repolish(self.title)
        if entries:
            self.title.setText(entries[0]['title'] + ' 可更新' if single else f'有 {len(entries)} 项更新')
        self.description.setText('下载完成后可选择重启。')
        self._resize_to_content()
        self.reposition()

    def _layout_update_rows(self, keys):
        single = len(keys) == 1
        inline = (single and self._update_rows[keys[0]][2].property('phase')
                  not in ('downloading', 'verifying', 'failed'))
        self.actions.setStretch(0, 0 if inline else 1)
        for index, key in enumerate(keys):
            widget = self._update_rows[key][0]
            target = self.actions if inline else self.layout() if single else self.updates
            position = 1 if single else index
            if target.indexOf(widget) != position:
                target.insertWidget(position, widget, int(inline))
                widget.show()
        self.updates_scroll.setVisible(len(keys) > 1)

    def set_transfer(self, key, state):
        if key not in self._update_rows:
            return
        _, progress, button = self._update_rows[key]
        progress.set_state(state)
        phase = state['phase']
        previous_phase = button.property('phase')
        button.setProperty('phase', phase)
        button.setText({'downloading': '下载中…', 'verifying': '校验中…',
                        'ready': '重启以应用', 'failed': '重试'}.get(phase, '下载更新'))
        button.setEnabled(phase in ('ready', 'failed'))
        downloading = any(row[2].property('phase') in ('downloading', 'verifying')
                          for row in self._update_rows.values())
        for _, _, action in self._update_rows.values():
            if action.property('phase') == 'ready':
                action.setEnabled(not downloading)
                action.setToolTip('其他更新完成后可重启' if downloading else '')
        if phase in ('downloading', 'verifying'):
            self._set_auto_close(0)
        if len(self._update_rows) == 1 and phase != previous_phase:
            self._layout_update_rows((key,))
        self._resize_to_content()
        self.reposition()


def _notifications_hidden(parent):
    settings = getattr(parent, 'settings', {})
    if callable(settings):
        settings = settings()
    return bool(not settings.get('notifications_enabled', True)
                or (settings.get('notice_hide_fullscreen', False)
                    and (getattr(parent, '_fullscreen_tile', None) is not None or parent.isFullScreen())))
