"""Non-interactive release dots and setting labels, owned by their Qt targets."""
from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractButton, QLabel, QWidget

from .feature_marks import FEATURES, LAYOUTS, PAGES, SETTINGS, TYPES, FeatureMarks


def paint_dots(painter, colors, right, center):
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    for color in reversed(colors):
        painter.setBrush(QColor(color))
        painter.drawEllipse(QRectF(right - 6, center - 3, 6, 6))
        right -= 9
    painter.restore()


class MarksOverlay(QWidget):
    def __init__(self, target, marks, entries, *, capsule=False):
        super().__init__(target)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.NoFocus)
        self.marks = marks
        self.entries = tuple(entries)
        self.capsule = capsule
        if capsule:
            target.setMinimumHeight(max(target.minimumHeight(), 18))
        target.installEventFilter(self)
        marks.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        parent = self.parentWidget()
        self.colors = self.marks.dots(self.entries)
        if self.capsule:
            # Reserve space inside the label so long names can wrap before the tag.
            parent.setContentsMargins(0, 0, 44 if self.colors else 0, 0)
        self.setVisible(bool(self.colors))
        self._place()
        self.update()

    def _place(self):
        target = self.parentWidget()
        if self.capsule:
            x = min(target.fontMetrics().horizontalAdvance(target.text()) + 6, target.width() - 40)
            self.setGeometry(max(0, x), max(0, (target.height() - 18) // 2), 40, 18)
        else:
            width = len(self.colors) * 9
            self.setGeometry(target.width() - width - 3, 0 if target.height() <= 36 else 3, width, 9)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Resize, QEvent.Show, QEvent.FontChange):
            self._place()
        return False

    def paintEvent(self, event):
        with QPainter(self) as painter:
            if not self.capsule:
                paint_dots(painter, self.colors, self.width() - 1, 4.5)
                return
            color = QColor(self.colors[0])
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(self.rect()), 9, 9)
            font = self.font()
            font.setPixelSize(11)
            font.setBold(True)
            painter.setFont(font)
            light = color.red() * .299 + color.green() * .587 + color.blue() * .114
            painter.setPen(QColor('#101820') if light > 129 else Qt.white)
            painter.drawText(self.rect(), Qt.AlignCenter, TYPES[FEATURES[self.entries[0]]][0])


def mark_button(button, marks, key):
    if key not in FEATURES or any(item.entries == (key,) for item in button.findChildren(MarksOverlay)):
        return
    MarksOverlay(button, marks, (key,))
    button.clicked.connect(lambda: marks.seen(key))


def install(window):
    marks = window.feature_marks = FeatureMarks(window, window.settings.get('feature_marks'))

    def save():
        window.settings['feature_marks'] = marks.snapshot()
        window._save_timer.start()

    marks.changed.connect(save)
    if window.settings.get('feature_marks') != marks.snapshot():
        save()
    sidebar = window.sidebar
    MarksOverlay(sidebar.settings_button, marks, SETTINGS)
    if LAYOUTS:
        MarksOverlay(sidebar.layout_button, marks, LAYOUTS)
    MarksOverlay(sidebar.navigation.follow_button, marks, ('batch_follow', 'import_follow'))
    mark_button(sidebar.batch_button, marks, 'batch_follow')
    MarksOverlay(sidebar.navigation.add_button, marks, ('import_follow',))
    MarksOverlay(sidebar.navigation.collapsed_add_button, marks, ('import_follow',))
    MarksOverlay(sidebar.import_button, marks, ('import_follow',))
    sidebar.importFollowsClicked.connect(lambda: marks.seen('import_follow'))

    if 'announcement' in FEATURES:
        bell = sidebar.notification_button
        MarksOverlay(bell, marks, ('announcement',))
        mark_button(bell.center.tabs.buttons['announcements'], marks, 'announcement')

    def mark_tile(tile):
        mark_button(tile.recording_button, marks, 'record_entry')
        mark_button(tile.danmaku_settings_button, marks, 'video_danmaku')

    window.wall.tileCreated.connect(mark_tile)
    for tile in window.wall.tiles:
        mark_tile(tile)
    for panel in window.danmaku_lifecycle.panels():
        mark_button(panel.focus_drawer.trigger, marks, 'focus')


class _MarkVisit(QObject):
    """Keep attention local to the visible page until the user leaves it."""

    def __init__(self, widget, marks, interval, entries):
        super().__init__(widget)
        self.marks = marks
        self.interval = interval
        self.entries = entries
        self.elapsed = QElapsedTimer()
        self.pending = set()
        widget.installEventFilter(self)
        marks.readReset.connect(self.begin)

    def begin(self):
        self.pending.clear()
        if self.parent().isVisible():
            self.page = tuple(self.entries())
            self.elapsed.start()

    def collect(self):
        # Waiting for a close acknowledgement must not count as extra reading time.
        if self.elapsed.isValid() and self.elapsed.elapsed() >= self.interval:
            self.pending.update(self.page)
        self.elapsed.invalidate()
        return self.pending if self.marks.expiry.isActive() else ()

    def leave(self):
        self.marks.seen(*self.collect())
        self.pending.clear()

    def switch(self):
        self.leave()
        self.begin()

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Show:
            self.begin()
        elif event.type() == QEvent.Hide:
            self.leave()
        return False


def mark_layout(picker, marks):
    if not LAYOUTS:
        return
    from .layouts import CUSTOM_GRID_GROUP

    def entries():
        return LAYOUTS if picker.group() == CUSTOM_GRID_GROUP else ('grouping',)

    visit = _MarkVisit(picker, marks, 1000, entries)
    picker.groupChanged.connect(visit.switch)
    picker.chosen.connect(lambda _: visit.pending.update(entries()))
    for card in picker.findChildren(QAbstractButton):
        key = card.property('layoutId')
        if key in LAYOUTS:
            MarksOverlay(card, marks, (key,))


def bind_settings(dialog, saved):
    nav = dialog.navigation
    marks = nav.feature_marks = FeatureMarks(nav, saved)
    marks.changed.connect(nav.nav.viewport().update)
    marks.changed.connect(nav.update)

    def sync():
        dialog._initial_settings['feature_marks'] = marks.snapshot()
        dialog.auto_save.schedule()

    marks.changed.connect(sync)

    def page_entries():
        index = dialog.nav.currentRow()
        return PAGES.get(dialog.PAGES[index][0], ()) if index >= 0 else ()

    visit = _MarkVisit(dialog, marks, 2000, page_entries)
    dialog.nav.currentRowChanged.connect(visit.switch)

    def prepare_close():
        # The worker saves before Hide. Keep the visible badges until the save is acknowledged.
        dialog._initial_settings['feature_marks'] = marks.snapshot(visit.collect())

    dialog.auto_save.closeRequested.connect(prepare_close)

    bind_page_marks(dialog, marks, visit)


def bind_page_marks(dialog, marks, visit=None):
    # Embedded pages draw from the host. The settings worker owns dwell and read receipts.
    from .settings_pages import PAGE_INDEX

    def attach(label, key, signal=None):
        MarksOverlay(label, marks, (key,), capsule=True)
        if visit is not None and signal is not None:
            signal.connect(lambda: visit.pending.add(key))

    def tag(page, key, text, signal=None):
        if key not in SETTINGS:
            return
        for label in page.findChildren(QLabel):
            if label.text() == text:
                if signal is None and label.buddy() is not None:
                    signal = label.buddy().clicked
                attach(label, key, signal)
                break

    def dot(button, key):
        # The update page survives closing and reopening settings.
        if key in SETTINGS and not any(item.entries == (key,) for item in button.findChildren(MarksOverlay)):
            badge = MarksOverlay(button, marks, (key,))
            marks.destroyed.connect(badge.deleteLater)

    if visit is not None:
        tag(dialog.general_page, 'snapshot', '自动复制到剪贴板')

    def page_created(index, page):
        if index == PAGE_INDEX['playback']:
            tag(page, 'smooth_switch', '无感切换')
            tag(page, 'replay_speeds', '回放倍速档位', dialog.general_page.replay_speeds.textEdited)
        elif index == PAGE_INDEX['notifications']:
            tag(page, 'activity_alerts', 'B 站天选与红包提醒')
            tag(page, 'notice_countdown', '停留方式')
        elif index == PAGE_INDEX['danmaku']:
            tag(page, 'entry_history', '进入直播间时加载历史弹幕')
            tag(page, 'bili_auto_wear_medal', '发送前自动佩戴本房粉丝牌')
            tag(page.focus_rules, 'focus', '特看筛选', page.focus_rules.enabled_switch.clicked)
            tag(page, 'video_danmaku', '画面弹幕', page.video_danmaku_scale.clicked)
        elif index == PAGE_INDEX['recording']:
            tag(page, 'record_entry', '格子录制按钮')
            tag(page, 'save_on_stop', '关闭即时回放时自动保存')
            tag(page, 'recording_history', '录制历史')
            if not page.managed:
                tag(page, 'recording_dir', '保存目录', page.directory.textEdited)
                tag(page.file_options, 'recording_files', '录像文件与分段', page.name_template.textEdited)
                tag(page, 'recording_xml', '保存弹幕 XML')
        elif index == PAGE_INDEX['updates'] and hasattr(page, 'check'):
            dot(page.check, 'update_source')
        elif index == PAGE_INDEX['tray']:
            tag(page, 'tile_menu', '画面右键菜单', page.tile_menu.changed)
            tag(page, 'input_menu', '输入框右键菜单', page.input_menu.changed)
        elif index == PAGE_INDEX['guide'] and 'explore' in SETTINGS:
            MarksOverlay(page.explore, marks, ('explore',))
            page.explore.pressed.connect(lambda: visit.pending.add('explore'))
        elif index == PAGE_INDEX['streamer_defaults']:
            def mark_card(card):
                tag(card, 'auto_cache', '开播自动缓存', card.auto_cache.activated)

            for card in page.cards.values():
                mark_card(card)
            page.profileCreated.connect(mark_card)
        elif index == PAGE_INDEX['plugins']:
            if hasattr(page, 'segments'):
                dot(page.segments.buttons['installed'], 'plugin_list')
            if 'repository' in SETTINGS and hasattr(page, 'store_page'):
                page.mark_visit = page.store_page.mark_visit = visit

    dialog.pageCreated.connect(page_created)
    dialog.recordingPageReplaced.connect(lambda page: page_created(PAGE_INDEX['recording'], page))


def mark_repository(page, button):
    visit = getattr(page, 'mark_visit', None)
    if visit is not None:
        MarksOverlay(button, visit.marks, ('repository',))
        button.clicked.connect(lambda: visit.pending.add('repository'))


def mark_notice(button, window, kind):
    marks = getattr(window, 'feature_marks', None)
    if marks is None:
        return
    key = 'announcement' if kind == 'announcement' else (
        'replace' if kind == 'live' and button.text() == '替换' else None)
    if key not in FEATURES:
        key = None
    badge = getattr(button, 'notice_mark', None)
    if not key and badge is None:
        return
    if badge is None:
        badge = button.notice_mark = MarksOverlay(button, marks, ())
        button.clicked.connect(lambda: marks.seen(badge.entries[0]) if badge.entries else None)
    badge.entries = (key,) if key else ()
    badge.refresh()
