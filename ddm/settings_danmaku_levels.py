"""Global and per-streamer Bilibili danmaku level settings."""
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout,
                               QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from .danmaku_level_filter import MAX_LEVEL, identity, normalize_rules
from .settings_layout import SettingsSection
from .settings_streamer_picker import StreamerPicker
from .ui import Avatar, ElidedLabel, NavigationButton, SegmentedControl, StepperControl, ToggleSwitch


class _LevelRuleControls(QWidget):
    edited = Signal(dict)

    def __init__(self, *, room=False):
        super().__init__()
        self._defaults = {}
        self._loading = False
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)
        grid.setColumnStretch(0, 1)
        self.enabled, self.follow, self.minimum, self.steppers = {}, {}, {}, {}
        for row, key, title, minimum_label in (
                (0, 'medal', '本房粉丝牌过滤', '最低本房粉丝牌等级'),
                (3, 'glory', '直播荣耀过滤', '最低直播荣耀等级')):
            switch = self.enabled[key] = ToggleSwitch(title)
            switches = QHBoxLayout()
            switches.setSpacing(12)
            if room:
                follow = self.follow[key] = QCheckBox('跟随全局')
                follow.setAccessibleName(f'{title}跟随全局')
                switches.addWidget(follow)
                follow.toggled.connect(lambda _checked, group=key: self._changed(group))
            switches.addWidget(switch)
            self._label(grid, row, title, switch)
            grid.addLayout(switches, row, 1, Qt.AlignRight)
            spin = self.minimum[key] = QSpinBox()
            spin.setAccessibleName(minimum_label)
            spin.setRange(0 if key == 'medal' else 1, MAX_LEVEL)
            spin.setSuffix(' 级')
            if key == 'medal':
                spin.setSpecialValueText('不限')
            self._label(grid, row + 1, minimum_label, spin)
            self.steppers[key] = StepperControl(spin)
            grid.addWidget(self.steppers[key], row + 1, 1, Qt.AlignRight)
            switch.toggled.connect(lambda _checked, group=key: self._changed(group))
            spin.valueChanged.connect(lambda _value, group=key: self._changed(group))
        self.hide_unworn = ToggleSwitch('隐藏未佩戴本房粉丝牌')
        self._label(grid, 2, '隐藏未佩戴本房粉丝牌', self.hide_unworn)
        grid.addWidget(self.hide_unworn, 2, 1, Qt.AlignRight)
        self.hide_unworn.toggled.connect(lambda: self._changed('medal'))

    @staticmethod
    def _label(grid, row, name, buddy):
        label = QLabel(name)
        label.setWordWrap(True)
        label.setBuddy(buddy)
        grid.addWidget(label, row, 0)

    def load(self, row, defaults=None):
        self._defaults = defaults or {}
        for key in self.enabled:
            inherited = key in self.follow and key not in row
            if key in self.follow:
                with QSignalBlocker(self.follow[key]):
                    self.follow[key].setChecked(inherited)
            self._show_rule(key, self._defaults.get(key) if inherited else row.get(key), inherited)

    def _show_rule(self, key, rule, inherited):
        hide_unworn = False
        if key == 'medal':
            medal = rule or {}
            minimum, hide_unworn = medal.get('minimum', 0), medal.get('hide_unworn', False)
            with QSignalBlocker(self.hide_unworn):
                self.hide_unworn.setChecked(hide_unworn)
        else:
            minimum = rule or 0
        with QSignalBlocker(self.enabled[key]):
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

    def _inherits(self, key):
        return key in self.follow and self.follow[key].isChecked()

    def _changed(self, key):
        if self._loading:
            return
        if self._inherits(key):
            self._show_rule(key, self._defaults.get(key), True)
        else:
            self._update_controls(key, False)
        row = {}
        for group, switch in self.enabled.items():
            if not self._inherits(group):
                enabled = switch.isChecked()
                minimum = self.minimum[group].value() if enabled else 0
                row[group] = ({'minimum': minimum, 'hide_unworn': enabled and self.hide_unworn.isChecked()}
                              if group == 'medal' else minimum)
        self.edited.emit(row)


class _RoomLevelCard(QFrame):
    def __init__(self, room_id, room):
        super().__init__(objectName='PluginCard')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        header = QHBoxLayout()
        layout.addLayout(header)
        name = room.get('name') or room_id
        label = f'{name}（{room_id}）' if name != room_id else room_id
        self.toggle = QToolButton(checkable=True, autoRaise=True, arrowType=Qt.RightArrow)
        self.toggle.setAccessibleName(f'展开或收起 {label} 的过滤方案')
        header.addWidget(self.toggle)
        avatar = Avatar(name, 0, size=26)
        if room.get('avatar'):
            avatar.set_pixmap_image(QPixmap(room['avatar']))
        header.addWidget(avatar)
        title = ElidedLabel(label)
        title.setTextFormat(Qt.PlainText)
        title.setToolTip(label)
        header.addWidget(title, 1)
        self.remove = NavigationButton('移除方案', 'clear', self)
        self.remove.setAutoDefault(False)
        header.addWidget(self.remove)
        self.summary = QLabel(objectName='SettingsHint')
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.controls = None

    def show_summary(self, row):
        medal = row.get('medal')
        if medal is None:
            medal_text = '跟随全局'
        else:
            parts = []
            if medal['minimum']:
                parts.append(f"{medal['minimum']} 级起")
            if medal.get('hide_unworn'):
                parts.append('隐藏未佩戴')
            medal_text = '，'.join(parts) or '本房关闭'
        glory = row.get('glory')
        glory_text = '跟随全局' if glory is None else f'{glory} 级起' if glory else '本房关闭'
        self.summary.setText(f'粉丝牌 {medal_text}　·　直播荣耀 {glory_text}')


class DanmakuLevelsEditor(QWidget):
    changed = Signal()
    layoutChanged = Signal()
    profileAdded = Signal(QWidget)

    def __init__(self, rules, streamer_rooms):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self._rooms = {rid: room for key, room in (streamer_rooms or {}).items() if (rid := identity(key))}
        self.cards = {}
        self.room_section = None
        self.scope = SegmentedControl((('global', '全局'), ('room', '单个直播间')), 'global')
        self.scope.setAccessibleName('应用范围')
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 8, 0, 0)
        self._layout.setSpacing(12)
        self._layout.setAlignment(Qt.AlignTop)
        # Keep added or expanded plans from being clipped by the enclosing card's cached height.
        self._layout.setSizeConstraints(QLayout.SetDefaultConstraint, QLayout.SetFixedSize)
        self._layout.addWidget(QLabel('B 站等级过滤', objectName='SettingsSectionTitle'))
        scope_row = QHBoxLayout()
        label = QLabel('应用范围')
        label.setBuddy(self.scope)
        scope_row.addWidget(label, 1)
        scope_row.addWidget(self.scope)
        self._layout.addLayout(scope_row)
        self.global_rules = _LevelRuleControls()
        self._layout.addWidget(self.global_rules)
        hint = QLabel('低于所设等级的普通弹幕会隐藏。缺少等级或无法确认粉丝牌归属时仍会显示。',
                      objectName='SettingsHint')
        hint.setWordWrap(True)
        self._layout.addWidget(hint)

        self.global_rules.edited.connect(self._edit_global)
        self.scope.valueChanged.connect(self._change_scope)
        self.set_rules(rules)

    def set_rules(self, rules):
        self._rules = normalize_rules(rules)
        self.global_rules.load(self._rules.get('global', {}))
        if self.room_section is not None:
            self._sync_cards()
        self.layoutChanged.emit()

    def values(self):
        return normalize_rules(self._rules)

    def _create_room_section(self):
        self.room_section = QWidget()
        layout = QVBoxLayout(self.room_section)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        add = SettingsSection('添加主播')
        self.picker = StreamerPicker({rid: {**room, 'name': room.get('name') or rid, 'platform': 'B 站',
                                          'followed': room.get('followed', True)}
                                      for rid, room in self._rooms.items()})
        self.picker.selected.connect(self._add_room)
        self.picker.search.returnPressed.connect(self.picker.select_first)
        self.picker.search.textChanged.connect(self.layoutChanged)
        self.picker.live_only.toggled.connect(self.layoutChanged)
        add.grid.addWidget(self.picker, 0, 0, 1, 2)
        layout.addWidget(add)
        layout.addWidget(QLabel('已配置的主播', objectName='SettingsSectionTitle'))
        self.empty = QLabel('尚未添加主播', objectName='SettingsHint')
        layout.addWidget(self.empty)
        self._profiles = QVBoxLayout()
        self._profiles.setSpacing(8)
        layout.addLayout(self._profiles)
        self._layout.insertWidget(self._layout.indexOf(self.global_rules) + 1, self.room_section)

    def _change_scope(self, scope):
        room = scope == 'room'
        self.global_rules.setVisible(not room)
        if room and self.room_section is None:
            self._create_room_section()
        if self.room_section is not None:
            self.room_section.setVisible(room)
            if room:
                self._sync_cards()
        self.layoutChanged.emit()

    def _sync_cards(self):
        rooms = self._rules.get('rooms', {})
        for rid in tuple(self.cards):
            if rid not in rooms:
                card = self.cards.pop(rid)
                self._profiles.removeWidget(card)
                card.hide()
                card.deleteLater()
        for index, (rid, row) in enumerate(rooms.items()):
            card = self.cards.get(rid)
            if card is None:
                card = self.cards[rid] = _RoomLevelCard(rid, self._rooms.get(rid, {}))
                card.toggle.toggled.connect(lambda expanded, room_id=rid: self._expand(room_id, expanded))
                card.remove.clicked.connect(lambda _checked=False, room_id=rid: self._remove_room(room_id))
            if self._profiles.indexOf(card) != index:
                self._profiles.insertWidget(index, card)
            card.show_summary(row)
            if card.controls is not None:
                card.controls.load(row, self._rules.get('global', {}))
        self.empty.setVisible(not rooms)
        self.picker.set_occupied(rooms)

    def _add_room(self, rid):
        rooms = self._rules.setdefault('rooms', {})
        if rid in rooms:
            return
        rooms[rid] = {}
        self._sync_cards()
        card = self.cards[rid]
        card.toggle.setChecked(True)
        card.toggle.setFocus()
        self.changed.emit()
        self.profileAdded.emit(card)

    def _expand(self, rid, expanded):
        card = self.cards[rid]
        card.toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        card.summary.setVisible(not expanded)
        if expanded and card.controls is None:
            card.controls = _LevelRuleControls(room=True)
            card.controls.load(self._rules['rooms'][rid], self._rules.get('global', {}))
            card.controls.edited.connect(lambda row: self._edit_room(rid, row))
            card.layout().addWidget(card.controls)
        if card.controls is not None:
            card.controls.setVisible(expanded)
        self.layoutChanged.emit()

    def _remove_room(self, rid):
        self._rules['rooms'].pop(rid)
        self._sync_cards()
        self.changed.emit()
        self.layoutChanged.emit()

    def _edit_room(self, rid, row):
        self._rules['rooms'][rid] = row
        self.cards[rid].show_summary(row)
        self.changed.emit()

    def _edit_global(self, row):
        self._rules['global'] = row
        self.changed.emit()
