"""Bilibili focus drawer rules edited inside the danmaku settings page."""
import re

from PySide6.QtCore import QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QSizePolicy, QSpinBox, QVBoxLayout, QWidget)

from .danmaku_focus import ROLES, active_rule, normalize, normalize_settings
from .image_workers import ChatImageRequests
from .super_chat_avatar import paint_sc_avatar
from .danmaku_level_filter import MAX_LEVEL, identity
from .settings_layout import SettingsColumns, SettingsSection
from .ui import ActionButton, SelectControl, StepperControl


class FocusSettings(SettingsSection):
    changed = Signal()

    def __init__(self, value, rooms):
        super().__init__('特看筛选')
        self._rooms = {str(k): v.get('name') or str(k) for k, v in (rooms or {}).items() if identity(k)}
        self.scope = SelectControl()
        self.scope.setAccessibleName('特看规则范围')
        self.scope.setMinimumWidth(130)
        self.scope.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.independent = QCheckBox('启用独立规则')
        choose = ActionButton('指定房间')
        choose.setAutoDefault(False)
        choose.clicked.connect(self._choose_room)
        header = QHBoxLayout()
        header.addWidget(self.scope, 1)
        header.addWidget(choose)
        header.addWidget(self.independent)
        self.grid.addLayout(header, 0, 0, 1, 2)

        columns = SettingsColumns(respect_preference=False)
        self.grid.addWidget(columns, 1, 0, 1, 2)
        self.conditions = QWidget()
        left = QGridLayout(self.conditions)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(10)
        left.addWidget(QLabel('用户身份'), 0, 0, 1, 2)
        roles = QGridLayout()
        self.roles = {}
        for index, (key, name) in enumerate(ROLES.items()):
            check = QCheckBox(name)
            roles.addWidget(check, index // 3, index % 3)
            self.roles[key] = check
            check.toggled.connect(self._edit)
        left.addLayout(roles, 1, 0, 1, 2)
        self.levels = {}
        for row, (key, name) in enumerate((('medal', '本房间粉丝牌等级'), ('glory', '荣耀等级')), 2):
            spin = QSpinBox()
            spin.setAccessibleName(name + '下限')
            spin.setRange(0, MAX_LEVEL)
            spin.setSpecialValueText('未启用')
            spin.setPrefix('≥ ')
            self.levels[key] = spin
            spin.valueChanged.connect(self._edit)
            left.addWidget(QLabel(name, wordWrap=True), row, 0)
            left.addWidget(StepperControl(spin), row, 1, Qt.AlignRight)
        left.setRowStretch(4, 1)
        columns.add_section('conditions', self.conditions)

        self.people = QWidget()
        right = QVBoxLayout(self.people)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(8)
        title = QHBoxLayout()
        title.addWidget(QLabel('特定用户'), 1)
        self.remove = ActionButton('移除所选')
        self.remove.setAutoDefault(False)
        self.remove.clicked.connect(self._remove)
        title.addWidget(self.remove)
        right.addLayout(title)
        self.users = QListWidget(objectName='BlockedUsersList')
        self.avatars = ChatImageRequests(self, 'sc-avatars', self._avatar_loaded)
        self.users.setIconSize(QSize(24, 24))
        self.users.setAccessibleName('特定用户')
        self.users.setProperty('settingsWheelLocal', True)
        self.users.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.users.setSelectionMode(QListWidget.ExtendedSelection)
        self.users.setFixedHeight(104)
        self.users.itemChanged.connect(self._edit)
        self.users.itemSelectionChanged.connect(self._selection_changed)
        right.addWidget(self.users)
        manual = QHBoxLayout()
        self.uid = QLineEdit()
        self.uid.setAccessibleName('特看用户 UID')
        self.uid.setPlaceholderText('多个 UID 用空格或逗号分隔')
        self.uid.setMinimumWidth(0)
        self.uid.returnPressed.connect(self._add)
        manual.addWidget(self.uid, 1)
        add = ActionButton('添加')
        add.setAutoDefault(False)
        add.clicked.connect(self._add)
        manual.addWidget(add)
        right.addLayout(manual)
        columns.add_section('users', self.people)
        self.hint = QLabel(objectName='SettingsHint', wordWrap=True)
        self.grid.addWidget(self.hint, 2, 0, 1, 2)
        self.scope.currentIndexChanged.connect(self._load)
        self.independent.toggled.connect(self._toggle_independent)
        self.set_rules(value)

    def values(self):
        return normalize_settings(self.rules)

    def set_rules(self, value):
        self.rules = normalize_settings(value)
        current = self.scope.currentData()
        with QSignalBlocker(self.scope):
            self.scope.clear()
            self.scope.addItem('共用规则', '')
            for rid in dict.fromkeys([*self.rules['rooms'], *self._rooms]):
                self._append_room(rid)
            self.scope.setCurrentIndex(max(0, self.scope.findData(current)))
        self._load()

    def _append_room(self, rid):
        name = self._rooms.get(rid)
        self.scope.addItem(f'{name} · {rid}' if name and name != rid else f'房间 {rid}', rid)

    def _choose_room(self):
        text, ok = QInputDialog.getText(self, '指定房间', 'B 站直播间号')
        if not ok:
            return
        rid = identity(text.strip())
        if not rid:
            self.hint.setText('请输入有效的数字房间号。')
            return
        if self.scope.findData(rid) < 0:
            self._append_room(rid)
        self.scope.setCurrentIndex(self.scope.findData(rid))

    def _load(self):
        rid = self.scope.currentData()
        row = active_rule(self.rules, rid)
        inherited = bool(rid) and row is self.rules['global']
        with QSignalBlocker(self.independent):
            self.independent.setVisible(bool(rid))
            self.independent.setChecked(bool(rid) and not inherited)
        self.conditions.setEnabled(not inherited)
        self.people.setEnabled(not inherited)
        for key, check in self.roles.items():
            with QSignalBlocker(check):
                check.setChecked(key in row['roles'])
        self._loading = True
        for key, spin in self.levels.items():
            spin.setValue(row[key])
        self._loading = False
        self.uid.clear()
        self.avatars.cancel()
        with QSignalBlocker(self.users):
            self.users.clear()
            for uid, user in row['users'].items():
                name = user['name']
                item = QListWidgetItem((name + '  ·  ' if name else '') + 'UID ' + uid, self.users)
                item.setData(Qt.UserRole, uid)
                item.setToolTip(item.text())
                self._set_avatar(item, name, None)
                if user.get('face'):
                    self.avatars.request(user['face'])
                item.setCheckState(Qt.Checked if user['enabled'] else Qt.Unchecked)
        self._selection_changed()
        if inherited:
            self.hint.setText('当前使用共用规则。勾选「启用独立规则」后，此房间只按自己的条件筛选。')
        elif rid:
            self.hint.setText('此房间只使用独立规则，不叠加共用条件。切回共用后会保留此处的设置。')
        else:
            self.hint.setText('未启用独立规则的房间使用这套条件，满足任一项即可显示。点击弹幕可直接加入特看。')

    def _set_avatar(self, item, name, pixmap):
        ratio = self.devicePixelRatioF()
        size = round(24 * ratio)
        icon = QPixmap(size, size)
        icon.setDevicePixelRatio(ratio)
        icon.fill(Qt.transparent)
        painter = QPainter(icon)
        paint_sc_avatar(painter, QRectF(0, 0, 24, 24), pixmap, name)
        painter.end()
        item.setIcon(QIcon(icon))

    def _avatar_loaded(self, url, image):
        users = self._row()['users']
        with QSignalBlocker(self.users):
            for index in range(self.users.count()):
                item = self.users.item(index)
                user = users[item.data(Qt.UserRole)]
                if user.get('face') == url:
                    self._set_avatar(item, user['name'], QPixmap.fromImage(image))

    def _toggle_independent(self, enabled):
        rid = self.scope.currentData()
        if not enabled:
            self.rules['rooms'][rid]['enabled'] = False
        else:
            row = self.rules['rooms'].setdefault(rid, normalize({'roles': []}))
            row.pop('enabled', None)
        self._load()
        self.changed.emit()

    def _row(self):
        return active_rule(self.rules, self.scope.currentData())

    def _edit(self):
        if self._loading:
            return
        row = self._row()
        row['roles'] = [key for key, check in self.roles.items() if check.isChecked()]
        row.update({key: spin.value() for key, spin in self.levels.items()})
        for index in range(self.users.count()):
            item = self.users.item(index)
            row['users'][item.data(Qt.UserRole)]['enabled'] = item.checkState() == Qt.Checked
        self.changed.emit()

    def _selection_changed(self):
        self.remove.setEnabled(bool(self.users.selectedItems()))

    def _remove(self):
        for item in self.users.selectedItems():
            self._row()['users'].pop(item.data(Qt.UserRole))
        self._load()
        self.changed.emit()

    def _add(self):
        uids = [identity(s) for s in re.findall(r'[^,，、；;\s]+', self.uid.text())]
        if not uids or not all(uids):
            self.hint.setText('请输入有效的数字 UID，多个 UID 用空格或逗号分隔。')
            return
        for uid in uids:
            self._row()['users'].setdefault(uid, {'name': ''})['enabled'] = True
        self._load()
        self.users.scrollToBottom()
        self.changed.emit()
