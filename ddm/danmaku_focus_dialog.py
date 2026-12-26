"""Edit shared or room-specific focus drawer rules without affecting the main chat feed."""
import re

from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QSpinBox, QVBoxLayout

from .danmaku_focus import ROLES, normalize
from .danmaku_level_filter import MAX_LEVEL, identity
from .motion import AnimatedDialog
from .ui import ActionButton
from .ui.stepper import StepperControl


class FocusDialog(AnimatedDialog):
    def __init__(self, parent, rules, sources):
        super().__init__(parent)
        self.setWindowTitle('特看筛选')
        self.setMinimumWidth(410)
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 18, 20, 18)
        box.setSpacing(12)
        self.rules = rules
        self.scope = QComboBox()
        self.scope.setAccessibleName('规则范围')
        self.scope.addItem('共用规则', '')
        for rid in sources:
            self.scope.addItem(f'房间 {rid}', rid)
        self.inherit = QCheckBox('沿用共用规则')
        scope_row = QHBoxLayout()
        scope_row.addWidget(self.scope, 1)
        scope_row.addWidget(self.inherit)
        box.addLayout(scope_row)
        self.hint = QLabel(objectName='AppSubtitle')
        box.addWidget(self.hint)
        box.addWidget(QLabel('用户身份'))
        row = QHBoxLayout()
        self.roles = {}
        for key, name in ROLES.items():
            check = QCheckBox(name)
            self.roles[key] = check
            row.addWidget(check)
        box.addLayout(row)
        box.addWidget(QLabel('指定用户 UID'))
        self.uids = QLineEdit()
        self.uids.setAccessibleName('指定用户 UID')
        self.uids.setPlaceholderText('多个 UID 用空格或逗号分隔')
        box.addWidget(self.uids)
        box.addWidget(QLabel('平台未提供 UID 的弹幕无法按指定用户匹配。', objectName='AppSubtitle'))
        self.levels = {}
        for key, name in (('medal', '本房间粉丝牌等级'), ('glory', '荣耀等级')):
            row = QHBoxLayout()
            row.addWidget(QLabel(name), 1)
            spin = QSpinBox()
            spin.setRange(0, MAX_LEVEL)
            spin.setSpecialValueText('未启用')
            spin.setPrefix('≥ ')
            spin.setAccessibleName(name + '下限')
            self.levels[key] = spin
            row.addWidget(StepperControl(spin))
            box.addLayout(row)
        self.error = QLabel()
        self.error.hide()
        box.addWidget(self.error)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = ActionButton('取消')
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        apply = ActionButton('应用')
        apply.setObjectName('PrimaryButton')
        apply.setDefault(True)
        apply.clicked.connect(self.accept)
        actions.addWidget(apply)
        box.addLayout(actions)
        self.scope.setCurrentIndex(1 if sources[0] in rules['rooms'] else 0)
        self.scope.currentIndexChanged.connect(self._load_scope)
        self.inherit.toggled.connect(self._load_fields)
        self._load_scope()

    def _load_scope(self):
        rid = self.scope.currentData()
        self.inherit.setVisible(bool(rid))
        self.inherit.setChecked(bool(rid) and rid not in self.rules['rooms'])
        self.hint.setText('仅影响本房间，符合任一条件即可显示。' if rid else
                          '适用于未单独设置的 B 站房间，符合任一条件即可显示。')
        self._load_fields()

    def _load_fields(self):
        self.error.hide()
        inherit = self.inherit.isChecked()
        room = self.scope.currentData()
        shared = self.rules['global']
        row = shared if inherit else self.rules['rooms'].get(room, shared)
        for key, check in self.roles.items():
            check.setChecked(key in row['roles'])
            check.setEnabled(not inherit)
        self.uids.setText(', '.join(row['uids']))
        self.uids.setEnabled(not inherit)
        for key, spin in self.levels.items():
            spin.setValue(row[key])
            spin.parentWidget().setEnabled(not inherit)

    def accept(self):
        uids = re.findall(r'[^,，、；;\s]+', self.uids.text())
        if any(not identity(uid) for uid in uids):
            self.error.setText('请输入有效的数字 UID，多个 UID 用空格或逗号分隔。')
            self.error.show()
            self.uids.setFocus()
            return
        row = normalize({'roles': [key for key, box in self.roles.items() if box.isChecked()],
                         'uids': uids, **{k: spin.value() for k, spin in self.levels.items()}})
        if not any(row.values()):
            self.error.setText('请至少选择一项筛选条件。')
            self.error.show()
            return
        self.room = self.scope.currentData()
        self.result_rule = None if self.inherit.isChecked() else row
        super().accept()
