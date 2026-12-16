"""Non-interactive release dots and setting labels, owned by their Qt targets."""
from PySide6.QtCore import QEvent, QRectF, Qt, QTimer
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
    MarksOverlay(sidebar.layout_button, marks, LAYOUTS)
    mark_button(sidebar.navigation.follow_button, marks, 'follow')


class _DwellTimer(QTimer):
    def __init__(self, widget, interval, callback):
        super().__init__(widget)
        self.setSingleShot(True)
        self.setTimerType(Qt.PreciseTimer)
        self.setInterval(interval)
        self.timeout.connect(callback)
        widget.installEventFilter(self)

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Show:
            self.start()
        elif event.type() == QEvent.Hide:
            self.stop()
        return False


def mark_layout(picker, marks):
    for card in picker.findChildren(QAbstractButton):
        key = card.property('layoutId')
        if key in LAYOUTS:
            MarksOverlay(card, marks, (key,))
            _DwellTimer(card, 1000, lambda k=key: marks.seen(k))
    _DwellTimer(picker, 1000, lambda: marks.seen('grouping'))

    def chosen(key):
        from .layouts import ASPECT_GRID, CUSTOM_GRID_GROUP
        if key == ASPECT_GRID or picker.group() == CUSTOM_GRID_GROUP:
            marks.seen(*LAYOUTS)
        else:
            marks.seen('grouping')

    picker.chosen.connect(chosen)


def bind_settings(dialog, saved):
    from .settings_pages import PAGE_INDEX
    nav = dialog.navigation
    marks = nav.feature_marks = FeatureMarks(nav, saved)
    marks.changed.connect(nav.nav.viewport().update)
    marks.changed.connect(nav.update)

    def sync():
        dialog._initial_settings['feature_marks'] = marks.snapshot()
        dialog.auto_save.schedule()

    marks.changed.connect(sync)

    def read_page():
        index = dialog.nav.currentRow()
        if index >= 0:
            marks.seen(*PAGES.get(dialog.PAGES[index][0], ()))

    dwell = _DwellTimer(dialog, 2000, read_page)
    dialog.nav.currentRowChanged.connect(lambda _: dwell.start() if dialog.isVisible() else None)

    def attach(label, key, control=None):
        MarksOverlay(label, marks, (key,), capsule=True)
        (control or label.buddy()).clicked.connect(lambda: marks.seen(key))

    def tag_labels(page, items):
        for label in page.findChildren(QLabel):
            if label.text() in items and label.buddy() is not None:
                attach(label, items[label.text()])

    general = dialog.general_page
    tag_labels(general.wall, {'独立弹幕栏跟随主播': 'follow_chat'})
    tag_labels(general, {'观看时长上报范围': 'scope', 'B站亲密度任务': 'task'})
    general.bili_viewing_scope.buttons['all'].clicked.connect(lambda: marks.seen('scope'))
    for label in general.viewing_options.findChildren(QLabel):
        if label.text() == '优先上报主播':
            attach(label, 'priority', general.viewing_options.edit)

    def page_created(index, page):
        if index == PAGE_INDEX['danmaku']:
            tag_labels(page, {'浮窗弹幕发送栏': 'float_send', 'OBS 窗口采集兼容': 'capture'})

    dialog.pageCreated.connect(page_created)


def mark_notice(button, window, kind):
    marks = getattr(window, 'feature_marks', None)
    if marks is None:
        return
    key = 'announcement' if kind == 'announcement' else (
        'replace' if kind == 'live' and button.text() == '替换' else None)
    badge = getattr(button, 'notice_mark', None)
    if not key and badge is None:
        return
    if badge is None:
        badge = button.notice_mark = MarksOverlay(button, marks, ())
        button.clicked.connect(lambda: marks.seen(badge.entries[0]) if badge.entries else None)
    badge.entries = (key,) if key else ()
    badge.refresh()
