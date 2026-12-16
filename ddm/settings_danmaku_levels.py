"""Global and per-streamer Bilibili danmaku level settings."""
from PySide6.QtCore import QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout,
                               QPushButton, QScrollArea, QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from . import theme
from .danmaku_level_filter import MAX_LEVEL, identity, normalize_row, normalize_rules
from .room_artwork import platform_icon
from .settings_layout import SettingsSection
from .settings_streamer_picker import StreamerPicker
from .settings_streamer_undo import StreamerRemovalNotice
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
            spin.setRange(0, MAX_LEVEL)
            spin.setSuffix(' 级')
            spin.setSpecialValueText('关闭')
            if room:
                spin.setKeyboardTracking(False)
            self._label(grid, row + 1, minimum_label, spin)
            self.steppers[key] = StepperControl(spin)
            grid.addWidget(self.steppers[key], row + 1, 1, Qt.AlignRight)
            switch.toggled.connect(lambda checked, group=key: self._toggle(group, checked))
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
        self._loading = True
        self.minimum[key].setValue(minimum)
        self._loading = False
        self._update_controls(key, inherited)

    def _toggle(self, key, checked):
        if key == 'medal' and not checked:
            with QSignalBlocker(self.hide_unworn):
                self.hide_unworn.setChecked(False)
        spin = self.minimum[key]
        if not checked and spin.value() == 0:
            self._changed(key)
        else:
            spin.setValue(1 if checked else 0)

    def _update_controls(self, key, inherited):
        active = self.minimum[key].value() > 0 or (key == 'medal' and self.hide_unworn.isChecked())
        with QSignalBlocker(self.enabled[key]):
            self.enabled[key].setChecked(active)
        self.enabled[key].setEnabled(not inherited)
        self.steppers[key].setEnabled(not inherited)
        if key == 'medal':
            self.hide_unworn.setEnabled(not inherited and active)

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
    memberSelected = Signal(str)

    def __init__(self, members, rooms):
        super().__init__(objectName='PluginCard')
        self.members = members
        self.selected = None
        self.expanded = False
        self.labels = {}
        self.avatars = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(8)
        header = QHBoxLayout()
        layout.addLayout(header)
        self.toggle = QToolButton(autoRaise=True, arrowType=Qt.RightArrow)
        header.addWidget(self.toggle)
        avatars = QWidget()
        width = 34 + 23 * (len(members) - 1)
        avatars.setFixedSize(width, 34)
        for index, rid in enumerate(members):
            room = rooms.get(rid, {})
            name = room.get('name') or rid
            label = self.labels[rid] = f'{name}（{rid}）' if name != rid else rid
            avatar = Avatar(name, index, size=26)
            if room.get('avatar'):
                avatar.set_pixmap_image(QPixmap(room['avatar']))
            if len(members) == 1:
                header.addWidget(avatar)
                break
            button = self.avatars[rid] = QPushButton(avatars, objectName='StreamerStackAvatar')
            button.setFixedSize(34, 34)
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.setStyleSheet('QPushButton {border: 1px solid palette(mid); border-radius: 17px; '
                                 'background: palette(window);} QPushButton:checked, QPushButton:focus '
                                 '{border: 2px solid palette(highlight);}')
            button.move(index * 23, 0)
            avatar.setParent(button)
            avatar.setAttribute(Qt.WA_TransparentForMouseEvents)
            avatar.move(4, 4)
            logo = QLabel(button, objectName='StreamerAvatarPlatform')
            logo.setAttribute(Qt.WA_TransparentForMouseEvents)
            logo.setFixedSize(14, 14)
            logo.setAlignment(Qt.AlignCenter)
            logo.setStyleSheet('background: palette(window); border-radius: 7px;')
            logo.setPixmap(platform_icon('bilibili').pixmap(12, 12))
            logo.move(20, 20)
            button.clicked.connect(lambda _checked, room_id=rid: self.memberSelected.emit(room_id))
        if len(members) > 1:
            if width > 124:
                strip = QScrollArea()
                strip.setFrameShape(QFrame.NoFrame)
                strip.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
                strip.setFixedSize(124, 45)
                strip.setWidget(avatars)
                header.addWidget(strip)
            else:
                header.addWidget(avatars)
        self.title = ElidedLabel('')
        self.title.setTextFormat(Qt.PlainText)
        header.addWidget(self.title, 1)
        self.remove = NavigationButton('移除方案', 'clear', self)
        self.remove.setAutoDefault(False)
        header.addWidget(self.remove)
        self.summary = QWidget()
        summary = QHBoxLayout(self.summary)
        summary.setContentsMargins(0, 0, 0, 0)
        summary.setSpacing(14)
        self.summary_values = {}
        for key, label in (('medal', '粉丝牌'), ('glory', '直播荣耀')):
            metric = QHBoxLayout()
            metric.setSpacing(6)
            metric.addWidget(QLabel(label, objectName='SettingsHint'))
            value = self.summary_values[key] = ElidedLabel('')
            value.setTextFormat(Qt.PlainText)
            metric.addWidget(value, 1)
            summary.addLayout(metric, 1)
        layout.addWidget(self.summary)
        self.controls = None
        self.show_selection(None)

    @property
    def targets(self):
        return self.members if self.selected is None else (self.selected,)

    def show_selection(self, selected):
        self.selected = selected
        for rid, avatar in self.avatars.items():
            avatar.setChecked(rid == selected)
            if rid == selected:
                avatar.raise_()
        whole_group = selected is None and len(self.members) > 1
        title = f'编辑整组 · {len(self.members)} 位主播' if whole_group else self.labels[self.targets[0]]
        self.title.setText(title)
        self.title.setToolTip(title)
        self.toggle.setAccessibleName(f'展开或收起 {title} 的过滤方案')
        self.remove.setToolTip('移除整组主播方案' if whole_group else '移除该主播方案')

    def show_summary(self, row, defaults):
        medal = row.get('medal', defaults.get('medal')) or {}
        minimum = medal.get('minimum', 0)
        medal_parts = [f'{minimum} 级起'] if minimum else []
        if medal.get('hide_unworn'):
            medal_parts.append('隐藏未佩戴')
        glory = row.get('glory', defaults.get('glory', 0))
        for key, state in (('medal', ' · '.join(medal_parts) or '关闭'),
                           ('glory', f'{glory} 级起' if glory else '关闭')):
            value = state if key in row else f'继承 · {state}'
            self.summary_values[key].setText(value)
            self.summary_values[key].setToolTip(value)


class DanmakuLevelsEditor(QWidget):
    changed = Signal()
    layoutChanged = Signal()
    profileAdded = Signal(QWidget)

    def __init__(self, rules, streamer_rooms, *, scroll):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self._rooms = {rid: room for key, room in (streamer_rooms or {}).items() if (rid := identity(key))}
        self.cards = {}
        self.room_section = None
        self._removed = {}
        self._removal_order = ()
        self.undo_notice = StreamerRemovalNotice(scroll.parentWidget(), scroll)
        scroll.parentWidget().installEventFilter(self.undo_notice)
        self.undo_notice.undo_requested.connect(self._undo_removal)
        self.undo_notice.entry_undo_requested.connect(self._undo_removal)
        self.undo_notice.expired.connect(self._clear_removal)
        self.scope = SegmentedControl((('global', '全局'), ('room', '单独调整')), 'global')
        self.scope.setMinimumWidth(theme.SETTINGS_STEPPER_WIDTH)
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
        self.global_heading = QLabel('全局规则', objectName='SettingsSectionTitle')
        self.global_heading.hide()
        self._layout.addWidget(self.global_heading)
        self.global_rules = _LevelRuleControls()
        self._layout.addWidget(self.global_rules)
        hint = QLabel('低于所设等级的普通弹幕会隐藏。缺少等级或无法确认粉丝牌归属时仍会显示。',
                      objectName='SettingsHint')
        hint.setWordWrap(True)
        self._layout.addWidget(hint)

        self.global_rules.edited.connect(self._edit_global)
        self.scope.valueChanged.connect(self._change_scope)
        self._regroup_timer = QTimer(self, singleShot=True)
        self._regroup_timer.timeout.connect(self._regroup)
        self.set_rules(rules)

    def set_rules(self, rules):
        self._rules = normalize_rules(rules)
        self.global_rules.load(self._rules.get('global', {}))
        if self.room_section is not None:
            with QSignalBlocker(self.merge):
                self.merge.setChecked(self._rules.get('merge_identical', True))
            self._sync_cards(reload=True)
        self.layoutChanged.emit()

    def values(self):
        return normalize_rules(self._rules)

    def reset(self):
        self._clear_removal()
        self.undo_notice.confirm(0)
        self.set_rules({})
        self.changed.emit()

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
        heading = QHBoxLayout()
        heading.addWidget(QLabel('已配置的主播', objectName='SettingsSectionTitle'), 1)
        merge_label = QLabel('合并相同配置')
        self.merge = ToggleSwitch(merge_label.text())
        self.merge.setChecked(self._rules.get('merge_identical', True))
        merge_label.setBuddy(self.merge)
        heading.addWidget(merge_label)
        heading.addWidget(self.merge)
        layout.addLayout(heading)
        self.merge.toggled.connect(self._merge_changed)
        self.empty = QLabel('尚未添加主播', objectName='SettingsHint')
        layout.addWidget(self.empty)
        self._profiles = QVBoxLayout()
        self._profiles.setSpacing(8)
        layout.addLayout(self._profiles)
        self._layout.insertWidget(self._layout.indexOf(self.global_rules) + 1, self.room_section)

    def _change_scope(self, scope):
        room = scope == 'room'
        self.global_heading.setVisible(room)
        if room and self.room_section is None:
            self._create_room_section()
        if self.room_section is not None:
            self.room_section.setVisible(room)
            if room:
                self._sync_cards()
        self.undo_notice.setVisible(room and self.undo_notice.timer.isActive())
        self.layoutChanged.emit()

    def _groups(self, rooms):
        if not self.merge.isChecked():
            return [(rid,) for rid in rooms]
        groups = {}
        for rid, row in rooms.items():
            medal = row.get('medal')
            medal_key = None if medal is None else (medal['minimum'], medal.get('hide_unworn', False))
            groups.setdefault((medal_key, row.get('glory')), []).append(rid)
        return [tuple(group) for group in groups.values()]

    def _card_for(self, rid):
        return next(card for group, card in self.cards.items() if rid in group)

    def _sync_cards(self, *, reload=False, restore_expanded=()):
        rooms = self._rules.get('rooms', {})
        groups = self._groups(rooms)
        expanded = set(restore_expanded)
        selected = set()
        for group in tuple(self.cards):
            if group not in groups:
                card = self.cards.pop(group)
                if card.expanded:
                    expanded.update(card.targets)
                if card.selected is not None:
                    selected.add(card.selected)
                self._profiles.removeWidget(card)
                card.hide()
                card.deleteLater()
        for index, group in enumerate(groups):
            card = self.cards.get(group)
            if card is None:
                card = self.cards[group] = _RoomLevelCard(group, self._rooms)
                card.toggle.clicked.connect(lambda _checked=False, target=card: self._expand(target, not target.expanded))
                card.remove.clicked.connect(lambda _checked=False, target=card: self._remove_rooms(target.targets))
                card.memberSelected.connect(lambda rid, target=card: self._select_member(target, rid))
                card.show_selection(next((rid for rid in group if rid in selected), None))
                if expanded.intersection(group):
                    self._expand(card, True, refresh=False)
            if self._profiles.indexOf(card) != index:
                self._profiles.insertWidget(index, card)
            row = rooms[card.targets[0]]
            card.show_summary(row, self._rules.get('global', {}))
            if reload and card.controls is not None:
                card.controls.load(row, self._rules.get('global', {}))
        self.empty.setVisible(not rooms)
        self.picker.set_occupied(rooms)

    def _add_room(self, rid):
        rooms = self._rules.setdefault('rooms', {})
        if rid in rooms:
            return
        rooms[rid] = {}
        self._sync_cards()
        card = self._card_for(rid)
        self._expand(card, True)
        self.changed.emit()
        self.profileAdded.emit(card)
        if rid in self._removed:
            self._removed.pop(rid)
            self._removal_order = tuple(key for key in self._removal_order if key != rid)
            self._show_removal_notice()

    def _expand(self, card, expanded, *, refresh=True):
        card.expanded = expanded
        card.toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        card.summary.setVisible(not expanded)
        if expanded and card.controls is None:
            card.controls = _LevelRuleControls(room=True)
            card.controls.load(self._rules['rooms'][card.targets[0]], self._rules.get('global', {}))
            card.controls.edited.connect(lambda row: self._edit_rooms(card, row))
            card.layout().addWidget(card.controls)
        if card.controls is not None:
            card.controls.setVisible(expanded)
        if refresh:
            self.layoutChanged.emit()

    def _select_member(self, card, rid):
        card.show_selection(None if card.selected == rid else rid)
        if card.controls is not None:
            card.controls.load(self._rules['rooms'][card.targets[0]], self._rules.get('global', {}))
        self._expand(card, True)

    def _remove_rooms(self, room_ids):
        rooms = self._rules['rooms']
        self._removal_order = tuple(dict.fromkeys((*self._removal_order, *rooms)))
        for rid in room_ids:
            self._removed[rid] = rooms.pop(rid), self._card_for(rid).expanded
        self._sync_cards()
        self.changed.emit()
        self.layoutChanged.emit()
        self._show_removal_notice()

    def _undo_removal(self, room_id=None):
        targets = tuple(self._removed) if room_id is None else (room_id,)
        if not targets or any(rid not in self._removed for rid in targets):
            return
        rooms = self._rules.setdefault('rooms', {})
        expanded = set()
        for rid in targets:
            row, was_expanded = self._removed.pop(rid)
            rooms[rid] = row
            if was_expanded:
                expanded.add(rid)
        order = dict.fromkeys((*self._removal_order, *rooms))
        self._rules['rooms'] = {rid: rooms[rid] for rid in order if rid in rooms}
        self._sync_cards(restore_expanded=expanded)
        self.changed.emit()
        self.layoutChanged.emit()
        self._show_removal_notice(len(targets))

    def _show_removal_notice(self, restored=0):
        if self._removed:
            rooms = {rid: {**self._rooms.get(rid, {}), 'name': self._rooms.get(rid, {}).get('name') or rid}
                     for rid in self._removed}
            self.undo_notice.present(rooms)
        else:
            self._clear_removal()
            self.undo_notice.confirm(restored)

    def _clear_removal(self):
        self._removed.clear()
        self._removal_order = ()

    def _edit_rooms(self, card, row):
        row = normalize_row(row)
        for rid in card.targets:
            self._rules['rooms'][rid] = row
        card.show_summary(row, self._rules.get('global', {}))
        if self.merge.isChecked():
            self._regroup_timer.start(0)
        self.changed.emit()

    def _edit_global(self, row):
        self._rules['global'] = row
        for card in self.cards.values():
            room = self._rules['rooms'][card.targets[0]]
            card.show_summary(room, row)
            if card.controls is not None:
                card.controls.load(room, row)
        self.changed.emit()

    def _merge_changed(self, checked):
        self._rules['merge_identical'] = checked
        self._regroup()
        self.changed.emit()

    def _regroup(self):
        groups = self._groups(self._rules.get('rooms', {}))
        if set(self.cards) != set(groups):
            self._sync_cards()
            self.layoutChanged.emit()
