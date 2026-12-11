"""Room-scoped Bilibili danmaku level controls."""
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QSizePolicy, QSpinBox, QVBoxLayout, QWidget)

from .danmaku_level_filter import MAX_LEVEL, identity, normalize_rules
from .search import matches_query
from .ui import ActionButton, SegmentedControl, StepperControl, ToggleSwitch


class DanmakuLevelsEditor(QWidget):
    changed = Signal()
    layoutChanged = Signal()

    def __init__(self, rules, streamer_rooms):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self._rooms = {rid: room for key, room in (streamer_rooms or {}).items() if (rid := identity(key))}
        self._room_id = ''
        self._loading = False
        self.scope = SegmentedControl((('global', '全局'), ('room', '单个直播间')), 'global')
        self.scope.setAccessibleName('应用范围')
        self.room_name = QLabel('尚未选择直播间')
        self.room_name.setWordWrap(True)
        self.choose_room = ActionButton('选择直播间')
        self.choose_room.setAutoDefault(False)
        self.room_row = QWidget()
        room_row = QHBoxLayout(self.room_row)
        room_row.setContentsMargins(0, 0, 0, 0)
        room_row.addWidget(self.room_name, 1)
        room_row.addWidget(self.choose_room)
        self.room_picker = QWidget()
        self.room_picker.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        picker = QVBoxLayout(self.room_picker)
        picker.setContentsMargins(0, 0, 0, 0)
        picker.setSpacing(8)
        self.room_search = QLineEdit(objectName='Search')
        self.room_search.setPlaceholderText('搜索主播名、拼音或房间号')
        self.room_search.setAccessibleName(self.room_search.placeholderText())
        self.room_search.setClearButtonEnabled(True)
        self.room_list = QListWidget(objectName='FollowList')
        self.room_list.setAccessibleName('可选的 B 站直播间')
        self.room_list.setUniformItemSizes(True)
        self.room_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.room_list.setFixedHeight(156)
        picker.addWidget(self.room_search)
        picker.addWidget(self.room_list)
        self.room_picker.hide()

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 8, 0, 0)
        grid.setSpacing(12)
        grid.setAlignment(Qt.AlignTop)
        grid.setColumnStretch(0, 1)
        grid.addWidget(QLabel('B 站等级过滤', objectName='SettingsSectionTitle'), 0, 0, 1, 2)
        scope_label = QLabel('应用范围')
        scope_label.setBuddy(self.scope)
        grid.addWidget(scope_label, 1, 0)
        grid.addWidget(self.scope, 1, 1, Qt.AlignRight)
        grid.addWidget(self.room_row, 2, 0, 1, 2)
        grid.addWidget(self.room_picker, 3, 0, 1, 2)

        self.rule_panel = QWidget()
        rule_grid = QGridLayout(self.rule_panel)
        rule_grid.setContentsMargins(0, 0, 0, 0)
        rule_grid.setSpacing(12)
        rule_grid.setColumnStretch(0, 1)
        self.enabled, self.follow, self.minimum, self.steppers = {}, {}, {}, {}
        for row, key, title, minimum_label in (
                (0, 'medal', '本房粉丝牌过滤', '最低本房粉丝牌等级'),
                (3, 'glory', '直播荣耀过滤', '最低直播荣耀等级')):
            switch = self.enabled[key] = ToggleSwitch(title)
            follow = self.follow[key] = QCheckBox('跟随全局')
            follow.setAccessibleName(f'{title}跟随全局')
            switches = QHBoxLayout()
            switches.setSpacing(12)
            switches.addWidget(follow)
            switches.addWidget(switch)
            self._label(rule_grid, row, title, switch)
            rule_grid.addLayout(switches, row, 1, Qt.AlignRight)
            spin = self.minimum[key] = QSpinBox()
            spin.setAccessibleName(minimum_label)
            spin.setRange(0 if key == 'medal' else 1, MAX_LEVEL)
            spin.setSuffix(' 级')
            if key == 'medal':
                spin.setSpecialValueText('不限')
            self._label(rule_grid, row + 1, minimum_label, spin)
            self.steppers[key] = StepperControl(spin)
            rule_grid.addWidget(self.steppers[key], row + 1, 1, Qt.AlignRight)
            switch.toggled.connect(lambda _checked, group=key: self._save_rule(group))
            spin.valueChanged.connect(lambda _value, group=key: self._save_rule(group))
            follow.toggled.connect(lambda _checked, group=key: self._save_rule(group))
        self.hide_unworn = ToggleSwitch('隐藏未佩戴本房粉丝牌')
        self._label(rule_grid, 2, '隐藏未佩戴本房粉丝牌', self.hide_unworn)
        rule_grid.addWidget(self.hide_unworn, 2, 1, Qt.AlignRight)
        hint = QLabel('低于所设等级的普通弹幕会隐藏。缺少等级或无法确认粉丝牌归属时仍会显示。',
                      objectName='SettingsHint')
        hint.setWordWrap(True)
        rule_grid.addWidget(hint, 5, 0, 1, 2)
        grid.addWidget(self.rule_panel, 4, 0, 1, 2)

        self.hide_unworn.toggled.connect(lambda: self._save_rule('medal'))
        self.scope.valueChanged.connect(self._change_scope)
        self.choose_room.clicked.connect(self._toggle_picker)
        self.room_search.textChanged.connect(self._search_rooms)
        self.room_search.returnPressed.connect(lambda: self._choose_item(self.room_list.currentItem()))
        self.room_list.itemClicked.connect(self._choose_item)
        self.room_list.itemActivated.connect(self._choose_item)
        self.set_rules(rules)

    @staticmethod
    def _label(grid, row, name, buddy):
        label = QLabel(name)
        label.setWordWrap(True)
        label.setBuddy(buddy)
        grid.addWidget(label, row, 0)

    def set_rules(self, rules):
        self._rules = normalize_rules(rules)
        if self._room_id not in self._rooms and self._room_id not in self._rules.get('rooms', {}):
            self._room_id = ''
        self._change_scope()

    def values(self):
        return normalize_rules(self._rules)

    def _room_label(self, rid):
        name = self._rooms.get(rid, {}).get('name') or rid
        return f'{name}（{rid}）' if name != rid else rid

    def _toggle_picker(self):
        self._show_picker(self.room_picker.isHidden())
        self.layoutChanged.emit()

    def _show_picker(self, visible):
        opening = visible and self.room_picker.isHidden()
        self.room_picker.setVisible(visible)
        self.choose_room.setText('收起选择' if visible else '更换直播间' if self._room_id else '选择直播间')
        if visible:
            if opening:
                with QSignalBlocker(self.room_search):
                    self.room_search.clear()
            self._search_rooms(self.room_search.text())
            self.room_search.setFocus()

    def _search_rooms(self, query):
        self.room_list.clear()
        for rid in dict.fromkeys([*self._rules.get('rooms', {}), *self._rooms]):
            label = self._room_label(rid)
            short_id = self._rooms.get(rid, {}).get('display_room_id') or ''
            if matches_query(f'{label} {short_id}', query):
                item = QListWidgetItem(label, self.room_list)
                item.setData(Qt.UserRole, rid)
        if self.room_list.count():
            self.room_list.setCurrentRow(0)
        else:
            text = '没有匹配的直播间' if query.strip() else '可在关注列表添加 B 站直播间。'
            QListWidgetItem(text, self.room_list).setFlags(Qt.NoItemFlags)

    def _choose_item(self, item):
        if item is not None and not self.room_picker.isHidden() and (rid := item.data(Qt.UserRole)):
            self._room_id = rid
            self._change_scope()
            self.choose_room.setFocus()

    def _change_scope(self):
        room_view = self.scope.value() == 'room'
        self.room_row.setVisible(room_view)
        self._show_picker(room_view and not self._room_id)
        self.room_name.setText(self._room_label(self._room_id) if self._room_id else '尚未选择直播间')
        self.rule_panel.setVisible(not room_view or bool(self._room_id))
        for key in self.enabled:
            self.follow[key].setVisible(room_view)
            self._load_rule(key)
        self.layoutChanged.emit()

    def _load_rule(self, key):
        room_view = self.scope.value() == 'room'
        defaults = self._rules.get('global', {})
        room_rules = self._rules.get('rooms', {}).get(self._room_id, {})
        inherited = room_view and key not in room_rules
        rule = (room_rules if room_view and not inherited else defaults).get(key)
        minimum, hide_unworn = 0, False
        if key == 'medal':
            if rule:
                minimum, hide_unworn = rule['minimum'], rule.get('hide_unworn', False)
            with QSignalBlocker(self.hide_unworn):
                self.hide_unworn.setChecked(hide_unworn)
        else:
            minimum = rule or 0
        with QSignalBlocker(self.follow[key]), QSignalBlocker(self.enabled[key]):
            self.follow[key].setChecked(inherited)
            self.enabled[key].setChecked(bool(minimum or hide_unworn))
        self._loading = True
        self.minimum[key].setValue(minimum if minimum or hide_unworn else 1)
        self._loading = False
        self._update_controls(key, inherited)

    def _update_controls(self, key, inherited):
        self.enabled[key].setEnabled(not inherited)
        editable = not inherited and self.enabled[key].isChecked()
        self.steppers[key].setEnabled(editable)
        if key == 'medal':
            self.hide_unworn.setEnabled(editable)

    def _save_rule(self, key):
        if self._loading:
            return
        if self.scope.value() == 'room':
            if not self._room_id:
                return
            rooms = self._rules.setdefault('rooms', {})
            row = rooms.setdefault(self._room_id, {})
            if self.follow[key].isChecked():
                row.pop(key, None)
                if not row:
                    rooms.pop(self._room_id)
                self._load_rule(key)
                self.changed.emit()
                return
        else:
            row = self._rules.setdefault('global', {})
        enabled = self.enabled[key].isChecked()
        minimum = self.minimum[key].value() if enabled else 0
        row[key] = ({'minimum': minimum, 'hide_unworn': enabled and self.hide_unworn.isChecked()}
                    if key == 'medal' else minimum)
        self._update_controls(key, False)
        self.changed.emit()
