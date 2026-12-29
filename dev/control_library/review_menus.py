"""Local-only trials of follow actions and playback menu organization."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from ddm import tile_menu
from ddm.follow_folders import SORT_MODES
from ddm.tile_menu import MENU_ITEMS, MenuOrderList, MenuPreview, menu_choices
from ddm.ui import ActionButton
from .bewly_panels import ContextMenu, Overlay


class FollowMenu(ContextMenu):
    def __init__(self):
        self.sorts = [label for _, label in SORT_MODES] + ['固定当前显示顺序']
        super().__init__(['返回关注管理', *self.sorts], danger=None)
        for item in self.entries:
            item.inset = item.right_inset = 16
        self.sort = self.sorts[0]
        self.cards = True
        self.folders = ''
        self.trigger.setText('关注管理')
        self.trigger.adjustSize()
        self.trigger.move((self.width()-self.trigger.width())//2, (self.height()-self.trigger.height())//2)
        self.page(False, False)

    def page(self, sorting, focus=True):
        self.sorting = sorting
        labels = (['‹  关注管理'] + [('✓  ' if name == self.sort else '') + name for name in self.sorts]
                  if sorting else ['切换为列表' if self.cards else '切换为封面卡片',
                                   '全部展开文件夹', '全部折叠文件夹', '默认分组排序     ›'])
        self.panel.setFixedHeight(120+round((len(labels)-3)*37.75))
        self.panel.move(16, (self.height()-self.panel.height())//2)
        for i, item in enumerate(self.entries):
            item.setVisible(i < len(labels))
            if i < len(labels):
                item.setText(labels[i]+('   ✓' if labels[i] == self.folders else ''))
                item.setAccessibleName(item.text())
        self.highlight(0, focus)
        self.update()

    def highlight(self, i, focus=True):
        super().highlight(i % (len(self.entries) if getattr(self, 'sorting', False) else 4), focus)

    def settled(self):
        self.trigger.setVisible(not self.effect.open)
        self.update()

    def showEvent(self, event):
        if not self.started:
            # The reference menu or the gallery search may already own keyboard focus.
            self.started = True
            Overlay.open_panel(self)

    def open_panel(self):
        self.page(False, False)
        super().open_panel()

    def keyPressEvent(self, event):
        if self.sorting and event.key() in (Qt.Key_Left, Qt.Key_Escape):
            self.page(False)
            self.highlight(3)
        elif not self.sorting and self.index == 3 and event.key() == Qt.Key_Right:
            self.page(True)
        else:
            super().keyPressEvent(event)

    def select(self, i):
        if self.sorting:
            if not i:
                self.page(False)
                return
            self.sort = self.sorts[i-1] if i < len(self.sorts) else self.sorts[0]
        elif i == 3:
            self.page(True)
            return
        elif i == 0:
            self.cards = not self.cards
        else:
            self.folders = ('全部展开文件夹', '全部折叠文件夹')[i-1]
        super().select(i)


class MenuOrganizer(QWidget):
    groups = {
        '播放': {'quality', 'live_catchup', 'codec', 'stream_info', 'reload'},
        '声音': {'volume', 'audio_channel', 'mute'},
        '弹幕': {'danmaku_settings', 'danmaku_float', 'switch_danmaku'},
        '画面': {'screenshot', 'fullscreen', 'edit_free_layout'},
    }
    if hasattr(tile_menu, 'CAPTURE_ITEMS'):
        groups['录制与回放'] = set(dict(tile_menu.CAPTURE_ITEMS))

    def __init__(self):
        super().__init__()
        self.setMinimumSize(314, 288)
        self.setMaximumSize(500, 440)
        self.setProperty('fitGalleryHeight', True)
        self.labels = dict(MENU_ITEMS)
        self.choices = menu_choices(None)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        tools = QHBoxLayout()
        self.group = QComboBox()
        self.group.addItems(['全部功能', *self.groups, '其他', '已隐藏'])
        self.search = QLineEdit()
        self.search.setMinimumWidth(86)
        self.search.setPlaceholderText('搜索菜单项')
        self.search.setClearButtonEnabled(True)
        self.preview = ActionButton('预览菜单')
        self.preview.setCheckable(True)
        tools.addWidget(self.group)
        tools.addWidget(self.search, 1)
        tools.addWidget(self.preview)
        layout.addLayout(tools)
        self.info = QLabel()
        self.info.setObjectName('SettingsHint')
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.items = MenuOrderList()
        self.menu = MenuPreview()
        self.views = []
        for body in (self.items, self.menu):
            scroll = QScrollArea()
            scroll.setFrameShape(QScrollArea.NoFrame)
            scroll.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
            scroll.setWidgetResizable(True)
            scroll.setWidget(body)
            layout.addWidget(scroll, 1)
            self.views.append(scroll)
            body.orderChanged.connect(self.reorder)
            body.selectedChanged.connect(self.select)
        self.items.enabledChanged.connect(self.toggle)
        actions = QHBoxLayout()
        for title, delta in (('上移', -1), ('下移', 1)):
            button = ActionButton(title)
            button.clicked.connect(lambda _, d=delta: self.shift(d))
            actions.addWidget(button)
        actions.addStretch()
        reset = ActionButton('恢复默认')
        reset.clicked.connect(self.reset)
        actions.addWidget(reset)
        layout.addLayout(actions)
        self.search.textChanged.connect(self.refresh)
        self.group.currentIndexChanged.connect(self.refresh)
        self.preview.toggled.connect(self.refresh)
        self.refresh()

    def reset(self):
        self.choices = menu_choices(None)
        self.search.clear()
        self.group.setCurrentIndex(0)
        self.preview.setChecked(False)
        self.refresh()

    def toggle(self, key, enabled):
        next(item for item in self.choices if item['id'] == key)['enabled'] = enabled
        self.refresh()

    def select(self, key):
        body = self.menu if self.preview.isChecked() else self.items
        body.selected = key
        body.update()
        if key:
            self.views[int(self.preview.isChecked())].ensureVisible(0, int(dict(body.rows())[key].center().y()))

    def refresh(self):
        preview = self.preview.isChecked()
        self.preview.setText('返回编辑' if preview else '预览菜单')
        for i, scroll in enumerate(self.views):
            scroll.setVisible(i == int(preview))
        self.search.setEnabled(not preview)
        self.group.setEnabled(not preview)
        group = self.group.currentText()
        keys = self.groups.get(group, self.labels.keys())
        if group == '其他':
            keys = self.labels.keys() - set.union(*self.groups.values())
        query = self.search.text().strip().casefold()
        visible = [item for item in self.choices if item['id'] in keys
                   and (group != '已隐藏' or not item['enabled'])
                   and query in self.labels[item['id']].casefold()]
        for check in self.items.checks.values():
            check.hide()
        self.items.set_choices(visible)
        self.menu.set_choices(self.choices)
        body = self.menu if preview else self.items
        self.keys = [key for key, rect in body.rows()]
        count = sum(item['enabled'] for item in self.choices)
        note = '拖动排序' if self.keys else ('菜单为空' if preview else '没有匹配项')
        self.info.setText(f'显示 {count} / {len(self.choices)} 项    ·    当前 {len(self.keys)} 项    ·    {note}')
        selected = body.selected if body.selected in self.keys else next(iter(self.keys), '')
        body.selected = selected
        body.update()

    def shift(self, delta):
        if self.keys:
            key = (self.menu if self.preview.isChecked() else self.items).selected
            target = self.keys.index(key)+delta
            if 0 <= target < len(self.keys):
                self.reorder(key, self.keys[target] if delta < 0 else next(iter(self.keys[target+1:]), ''))

    def reorder(self, key, before):
        # Reorder only the visible slots. Hidden and filtered items keep their positions.
        subset = [item for item in self.choices if item['id'] in self.keys]
        moved = subset.pop(self.keys.index(key))
        pos = next((i for i, item in enumerate(subset) if item['id'] == before), len(subset))
        subset.insert(pos, moved)
        ordered = iter(subset)
        self.choices = [next(ordered) if item['id'] in self.keys else item for item in self.choices]
        self.refresh()
        self.select(key)
