"""Range selection and review for local follows. Selection never changes the catalog."""
from collections import Counter
from datetime import date

from PySide6.QtCore import QSize, Qt, QVariantAnimation
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QListWidget, QPushButton,
    QBoxLayout, QFrame, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from . import motion, motion_profile
from .free_layout_tools import DrawerHandle
from .ui import SelectControl
from .follow_folders import PLATFORM_NAMES, room_platform


def _heading(text):
    label = QLabel(text)
    label.setObjectName('SectionLabel')
    return label


class SelectionRange(QFrame):
    """In-column selection tools. Opening and dismissing leave the current checks alone."""

    def __init__(self, sidebar):
        super().__init__(sidebar._column)
        self.sidebar = sidebar
        self.portrait_layout = sidebar.presentation_control.orientation.portrait
        self.portrait = sidebar.side == 'top'
        self._preferred_extent = 0
        self.box = QBoxLayout(QBoxLayout.TopToBottom, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(3)
        self.toggle = DrawerHandle(self)
        self.toggle.setAccessibleName('收起选择范围')
        self.toggle.clicked.connect(lambda: self.dismiss())
        self.box.addWidget(self.toggle)
        self.body = QWidget()
        self.box.addWidget(self.body, 1)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        header = QHBoxLayout()
        header.addWidget(QLabel('可多选 · 留空不限', objectName='SettingsHint'), 1)
        self.period = SelectControl()
        self.period.setAccessibleName('开播记录范围')
        for days in (7, 30, 90):
            self.period.addItem(f'近 {days} 天', days)
        self.period.setCurrentIndex(1)
        self.period.setMinimumContentsLength(4)
        self.period.setFixedWidth(100)
        header.addWidget(self.period)
        layout.addLayout(header)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        layout.addWidget(self.scroll, 1)
        actions = QHBoxLayout()
        actions.setSpacing(4)
        layout.addLayout(actions)
        self.invert = QPushButton('反选', objectName='IconButton')
        self.clear = QPushButton('清空', objectName='IconButton')
        self.apply = QPushButton(objectName='PrimaryButton')
        for button in (self.invert, self.clear, self.apply):
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet('padding: 0 5px;')
            actions.addWidget(button, int(button is self.apply))
        self.invert.setToolTip('反选范围内的关注')
        self.clear.setToolTip('清空全部勾选')
        self.invert.clicked.connect(lambda: self._apply_range(invert=True))
        self.clear.clicked.connect(lambda: self._choose(set()))
        self.apply.clicked.connect(lambda: self._apply_range())
        self.entries, self.names, self.checks = None, {}, {}
        self.period.currentIndexChanged.connect(self.refresh)
        self.refresh()
        self.slide = QVariantAnimation(self)
        self.slide.setDuration(motion_profile.value('tools'))
        self.slide.setEasingCurve(motion_profile.curve('tools', motion.THEME_WAVE_EASING))
        self.slide.valueChanged.connect(self.set_extent)
        self.slide.finished.connect(self._finish)
        self.escape = QShortcut(QKeySequence.Cancel, self, context=Qt.WidgetWithChildrenShortcut)
        self.escape.activated.connect(self.dismiss)
        sidebar._column_order.insert(sidebar._column_order.index(sidebar.batch_bar), self)
        if not self.portrait:
            sidebar._layout.insertWidget(sidebar._layout.indexOf(sidebar.batch_bar), self)
        sidebar.sideChanged.connect(self._orient)
        sidebar.collapsedChanged.connect(self._close_if_hidden)
        sidebar.followHiddenChanged.connect(self._close_if_hidden)
        self._orient(sidebar.side)
        self.set_extent(0)

    def _entries(self):
        sb = self.sidebar
        day = date.today().toordinal()
        alerts, pins = sb.follow_alerts(), set(sb.pinned)
        entries = {}
        for item in sb.visible_items():
            room = item.room
            rid = str(room['room_id'])
            entries[rid] = dict(
                folders=sb.folder_for(rid), platforms=room_platform(room),
                status=sb.follow_activity.status(room),
                activity=sb.follow_activity.recent(room, self.period.currentData(), day),
                pinned=rid in pins, alerts=rid in alerts, watched=rid in sb.watch_history.records)
        return entries

    def refresh(self):
        sb = self.sidebar
        entries = self._entries()
        names = {f['id']: f['name'] for f in sb.folders}
        if self.entries == entries and self.names == names:
            return
        self.entries, self.names = entries, names
        panel = QWidget()
        self.columns = QBoxLayout(QBoxLayout.LeftToRight if self.portrait else QBoxLayout.TopToBottom, panel)
        self.columns.setContentsMargins(4, 0, 4, 0)
        self.columns.setSpacing(10)
        first, second = QVBoxLayout(), QVBoxLayout()
        for column in (first, second):
            column.setSpacing(12)
            self.columns.addLayout(column, 1 if self.portrait else 0)
        self._group(first, 'activity', '开播记录', {'quiet': '未见开播', 'recent': '有开播', 'unknown': '记录不足'},
                    '优先使用平台提供的上次开播时间。\n没有平台历史时，含今天在内每天都需有本机记录。\n软件关闭或两次检查之间的直播可能漏记。')
        self._group(first, 'status', '当前状态', {'live': '直播中', 'offline': '未开播', 'unknown': '状态未知'})
        self._group(first, 'watched', '本机常看', {True: '有记录', False: '无记录'},
                    '启用常看排序后，主动观看满一分钟才会记录。无记录不代表从未看过。')
        self._group(second, 'pinned', '置顶', {True: '已置顶', False: '未置顶'})
        self._group(second, 'alerts', '开播提醒', {True: '已开启', False: '未开启'}, '主播单独设置的 Windows 开播提醒')
        self.folders = self._group(second, 'folders', '文件夹', names)
        self.platforms = self._group(second, 'platforms', '平台', PLATFORM_NAMES)
        if sb.undo_follow_removal:
            undo = QPushButton('撤销上次移除', objectName='SettingsTextButton')
            undo.clicked.connect(self._undo)
            second.addWidget(undo)
        first.addStretch()
        second.addStretch()
        offset = self.scroll.verticalScrollBar().value()
        self.scroll.setWidget(panel)
        self.scroll.verticalScrollBar().setValue(offset)
        self._update_count()

    def _group(self, parent, group, title, names, tip=''):
        column = QVBoxLayout()
        column.setSpacing(5)
        parent.addLayout(column)
        label = _heading(title)
        label.setToolTip(tip)
        column.addWidget(label)
        counts = Counter(row[group] for row in self.entries.values())
        previous = self.checks.get(group, {})
        if group not in ('folders', 'platforms'):
            counts = {key: counts[key] for key in names}
        checks = self.checks[group] = {}
        # Never drop a checked option when a search temporarily hides all its matches.
        for key, check in previous.items():
            if check.isChecked():
                counts.setdefault(key, 0)
        for key, count in counts.items():
            text = names.get(key, key)
            check = QCheckBox(text.replace('&', '&&'))
            check.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            check.setToolTip(tip or f'{text} · {count} 个')
            check.setAccessibleName(f'{title}，{text}，{count} 个')
            if key in previous:
                check.setChecked(previous[key].isChecked())
            check.setEnabled(bool(count) or check.isChecked())
            check.toggled.connect(self._update_count)
            row = QHBoxLayout()
            row.setSpacing(3)
            row.addWidget(check, 1)
            row.addWidget(QLabel(str(count), objectName='SettingsHint'))
            column.addLayout(row)
            checks[key] = check
        return checks

    def chosen_ids(self, entries=None):
        allowed = {group: {key for key, check in options.items() if check.isChecked()}
                   for group, options in self.checks.items()}
        rows = self.entries if entries is None else entries
        return {rid for rid, row in rows.items()
                if all(not keys or row[group] in keys for group, keys in allowed.items())}

    def _apply_range(self, *, invert=False):
        # Recheck the preview at click time, without silently including new matches.
        ids = self.chosen_ids() & self.chosen_ids(self._entries())
        if ids:
            self._choose(ids, invert=invert)
        else:
            self.refresh()

    def _update_count(self):
        count = len(self.chosen_ids())
        verb = '全选' if count == len(self.entries) else '选中'
        self.apply.setText(f'{verb} {count} 个')
        self.apply.setEnabled(bool(count))
        self.invert.setEnabled(bool(count))

    def _choose(self, ids, *, invert=False):
        self.sidebar.selection_control.select_ids(ids, invert=invert)
        self.dismiss()

    def _undo(self):
        self.dismiss()
        if self.sidebar.undo_follow_removal:
            self.sidebar.undo_follow_removal()

    def _orient(self, side):
        self.slide.stop()
        if not self.sidebar.range_button.isChecked():
            self._finish()
            return
        self.toggle.single_click.stop()
        self.toggle.press_at = None
        self.toggle.dragging = False
        self.toggle.setDown(False)
        self.portrait = side == 'top'
        direction = QBoxLayout.LeftToRight if self.portrait else QBoxLayout.TopToBottom
        self.box.setDirection(direction)
        self.columns.setDirection(direction)
        self.toggle.setMinimumSize(0, 0)
        self.toggle.setMaximumSize(16_777_215, 16_777_215)
        if self.portrait:
            self.toggle.setFixedWidth(18)
            self.toggle.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
            self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)
        else:
            self.toggle.setFixedHeight(18)
            self.toggle.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.set_extent(self._default_extent())

    def _default_extent(self):
        if self.portrait:
            return min(max(232, round(self.sidebar.width() * .53)), 340, self.full_extent())
        content = self.scroll.widget().sizeHint().height() + self.body.sizeHint().height() + 12
        return min(max(116, content), 420, self.full_extent())

    def full_extent(self):
        if self.portrait:
            return max(158, self.sidebar._column.width() - 118)
        return max(96, self.height() + self.sidebar.scroll.height() - 96 - 18 - self.box.spacing())

    def extent(self):
        return self.body.width() if self.portrait else self.body.height()

    def sizeHint(self):
        # Leave room for the follow list when the window shrinks mid-drag.
        total = self._preferred_extent + 18 + self.box.spacing()
        return QSize(total, 0) if self.portrait else QSize(0, total)

    def minimumSizeHint(self):
        return QSize(0, 0)

    def set_extent(self, size):
        self._preferred_extent = size
        self.updateGeometry()

    def finish_drag(self, size):
        if size < (158 if self.portrait else 80):
            self.dismiss()
        else:
            self.set_extent(size)

    def toggle_full_extent(self):
        if self.extent() >= self.full_extent():
            self.dismiss()
        else:
            self._slide_to(self.full_extent())

    def open(self):
        if self.sidebar._drawing_drawer is not None:
            self.sidebar._drawing_drawer.hide()
        if self.portrait:
            self.portrait_layout.sync_follow_drawers()
        self.show()
        self.body.show()
        self.toggle.setChecked(True)
        self._slide_to(self._default_extent())
        self.apply.setFocus(Qt.OtherFocusReason)

    def _slide_to(self, target):
        self.slide.stop()
        current = self._preferred_extent
        if current != target and motion.enabled():
            self.slide.setStartValue(current)
            self.slide.setEndValue(target)
            self.slide.start()
        else:
            self.set_extent(target)
            self._finish()

    def _close_if_hidden(self, hidden):
        if hidden:
            self.dismiss(animate=False)

    def dismiss(self, *, animate=True):
        self.sidebar.range_button.setChecked(False)
        if animate:
            self._slide_to(0)
        else:
            self.slide.stop()
            self._finish()

    def _finish(self):
        sb = self.sidebar
        if sb.range_drawer is not self or sb.range_button.isChecked():
            return
        sb.range_drawer = None
        self.toggle.single_click.stop()
        self.hide()
        if sb._drawing_drawer is not None:
            sb._drawing_drawer.show()
        sb._column_order.remove(self)
        sb._layout.removeWidget(self)
        self.portrait_layout.sync_follow_drawers()
        self.deleteLater()


class ConfirmRemoval(QDialog):
    def __init__(self, sidebar, rooms, groups, *, importing=False):
        super().__init__(sidebar)
        self.setWindowTitle('撤销本次导入' if importing else '批量移除关注')
        self.resize(448, 448)
        self.total = len(sidebar.items())
        self.rooms = {str(room['room_id']): room for room in rooms}
        self.groups = groups
        self.protect = {}
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        self.summary = _heading('')
        layout.addWidget(self.summary)
        hint = QLabel(('只处理本次新增的关注，保留待识别账号。' if importing else '') +
                      '仅从本机关注列表移除，不会取消平台关注。')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addWidget(_heading('保留以下主播'))
        row = QHBoxLayout()
        layout.addLayout(row)
        for key, label in [('pinned', '已置顶'), ('playing', '画面中'), ('alerts', '开播提醒')]:
            count = len(groups[key].intersection(self.rooms))
            check = QCheckBox(f'{label} {count}')
            check.setChecked(True)
            check.toggled.connect(self._refresh)
            self.protect[key] = check
            row.addWidget(check)
        self.protect['playing'].setToolTip('包括画面墙和画中画中的主播，断线或暂未开播也保留')
        locked = len(groups['capture'].intersection(self.rooms))
        layout.addWidget(QLabel(f'录制和即时回放始终保留（{locked} 个）'))
        self.preview = QListWidget()
        self.preview.setAccessibleName('待移除的关注')
        self.preview.setUniformItemSizes(True)
        self.preview.setSelectionMode(QListWidget.NoSelection)
        layout.addWidget(self.preview, 1)
        self.warning = QLabel('移除画面中的主播会停止播放，撤销仅恢复关注。')
        self.warning.setWordWrap(True)
        layout.addWidget(self.warning)
        buttons = QDialogButtonBox()
        cancel = buttons.addButton('取消', QDialogButtonBox.RejectRole)
        cancel.setDefault(True)
        self.remove = QPushButton(objectName='DangerButton')
        self.remove.setAutoDefault(False)
        buttons.addButton(self.remove, QDialogButtonBox.DestructiveRole)
        self.remove.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._refresh()

    def chosen_ids(self, groups=None):
        groups = groups or self.groups
        ids = self.rooms.keys() - groups['capture']
        for key, check in self.protect.items():
            if check.isChecked():
                ids.difference_update(groups[key])
        return ids

    def _refresh(self):
        chosen = self.chosen_ids()
        count = len(chosen)
        self.summary.setText(f'已选 {len(self.rooms)} 个  ·  保护 {len(self.rooms) - count} 个  ·  移除后剩余 {self.total - count} 个')
        self.remove.setText(f'确认移除 {count} 个' if count else '没有可移除的关注')
        self.remove.setEnabled(bool(count))
        self.warning.setVisible(bool(chosen & self.groups['playing']))
        self.preview.clear()
        self.preview.addItems([f"{room.get('uname') or '未命名'}   ·   {rid}" for rid, room in self.rooms.items()
                               if rid in chosen])
