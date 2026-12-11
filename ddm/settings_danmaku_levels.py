"""Room-scoped Bilibili danmaku level controls."""
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QGridLayout, QLabel, QSizePolicy, QSpinBox, QWidget

from .danmaku_level_filter import MAX_LEVEL, identity, normalize_rules
from .ui import SelectControl, StepperControl, ToggleSwitch


class DanmakuLevelsEditor(QWidget):
    changed = Signal()

    def __init__(self, rules, streamer_rooms):
        super().__init__()
        self._rooms = {}
        for room_id, room in (streamer_rooms or {}).items():
            if room_id := identity(room_id):
                name = room.get('name') or room_id
                self._rooms[room_id] = name if name == room_id else f'{name}（{room_id}）'
        self.scope = SelectControl()
        self.scope.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.scope.setMaximumWidth(280)
        self.medal_mode = SelectControl()
        self.glory_mode = SelectControl()
        self.medal_minimum = QSpinBox()
        self.glory_minimum = QSpinBox()
        for spin, name in ((self.medal_minimum, '最低本房粉丝牌等级'),
                           (self.glory_minimum, '最低直播荣耀等级')):
            spin.setAccessibleName(name)
            spin.setRange(1, MAX_LEVEL)
            spin.setSuffix(' 级')
        self.medal_minimum.setMinimum(0)
        self.medal_minimum.setSpecialValueText('不限')
        self.hide_unworn = ToggleSwitch('隐藏未佩戴本房粉丝牌')

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 8, 0, 0)
        grid.setSpacing(12)
        grid.setColumnStretch(0, 1)
        heading = QLabel('B 站等级过滤')
        heading.setObjectName('SettingsSectionTitle')
        grid.addWidget(heading, 0, 0, 1, 2)
        self.medal_stepper = StepperControl(self.medal_minimum)
        self.glory_stepper = StepperControl(self.glory_minimum)
        for row, (name, control, buddy) in enumerate((
                ('应用范围', self.scope, self.scope),
                ('本房粉丝牌过滤', self.medal_mode, self.medal_mode),
                ('最低本房粉丝牌等级', self.medal_stepper, self.medal_minimum),
                ('隐藏未佩戴本房粉丝牌', self.hide_unworn, self.hide_unworn),
                ('直播荣耀过滤', self.glory_mode, self.glory_mode),
                ('最低直播荣耀等级', self.glory_stepper, self.glory_minimum)), start=1):
            label = QLabel(name)
            label.setWordWrap(True)
            label.setBuddy(buddy)
            buddy.setAccessibleName(name)
            grid.addWidget(label, row, 0)
            grid.addWidget(control, row, 1, Qt.AlignRight)
        hint = QLabel('低于所设等级的普通弹幕会隐藏。缺少等级或无法确认粉丝牌归属时仍会显示。')
        hint.setObjectName('SettingsHint')
        hint.setWordWrap(True)
        grid.addWidget(hint, 7, 0, 1, 2)

        self.set_rules(rules)
        self.scope.currentIndexChanged.connect(self._load_scope)
        for mode in (self.medal_mode, self.glory_mode):
            mode.currentIndexChanged.connect(self._save_scope)
        for spin in (self.medal_minimum, self.glory_minimum):
            spin.valueChanged.connect(self._save_scope)
        self.hide_unworn.toggled.connect(self._save_scope)

    def set_rules(self, rules):
        self._rules = normalize_rules(rules)
        selected = self.scope.currentData()
        with QSignalBlocker(self.scope):
            self.scope.clear()
            self.scope.addItem('全局（所有 B 站直播间）', '')
            for room_id in dict.fromkeys([*self._rooms, *self._rules.get('rooms', {})]):
                self.scope.addItem(self._rooms.get(room_id, room_id), room_id)
            self.scope.setCurrentIndex(max(0, self.scope.findData(selected)))
        self._load_scope()

    def values(self):
        return normalize_rules(self._rules)

    def _load_scope(self):
        self._loading_scope = True
        room_id = self.scope.currentData()
        rules = (self._rules.get('rooms', {}).get(room_id, {}) if room_id
                 else self._rules.get('global', {}))
        medal = rules.get('medal', {})
        for mode, rule, enabled in ((self.medal_mode, medal.get('minimum'),
                                      medal.get('minimum') or medal.get('hide_unworn')),
                                     (self.glory_mode, rules.get('glory'), rules.get('glory'))):
            with QSignalBlocker(mode):
                mode.clear()
                if room_id:
                    mode.addItem('跟随全局', 'inherit')
                mode.addItem('本房关闭' if room_id else '关闭', 'off')
                mode.addItem('单独设置' if room_id else '启用', 'on')
                mode.setCurrentIndex(mode.findData('on' if enabled else
                                     'inherit' if room_id and rule is None else 'off'))
        for spin, minimum in ((self.medal_minimum, medal.get('minimum')), (self.glory_minimum, rules.get('glory'))):
            spin.setValue(minimum if minimum is not None else 1)
        self.hide_unworn.setChecked(medal.get('hide_unworn', False))
        self._loading_scope = False
        self._update_enabled()

    def _update_enabled(self):
        medal_enabled = self.medal_mode.currentData() == 'on'
        self.medal_stepper.setEnabled(medal_enabled)
        self.hide_unworn.setEnabled(medal_enabled)
        self.glory_stepper.setEnabled(self.glory_mode.currentData() == 'on')

    def _save_scope(self):
        if self._loading_scope:
            return
        self._update_enabled()
        row = {}
        medal_mode = self.medal_mode.currentData()
        if medal_mode != 'inherit':
            row['medal'] = {'minimum': self.medal_minimum.value() if medal_mode == 'on' else 0,
                            'hide_unworn': medal_mode == 'on' and self.hide_unworn.isChecked()}
        glory_mode = self.glory_mode.currentData()
        if glory_mode != 'inherit':
            row['glory'] = self.glory_minimum.value() if glory_mode == 'on' else 0
        if room_id := self.scope.currentData():
            self._rules.setdefault('rooms', {})[room_id] = row
        else:
            self._rules['global'] = row
        self.changed.emit()
