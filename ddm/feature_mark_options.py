"""Preferences for the current release's feature markers."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QColorDialog, QHBoxLayout, QLabel

from .feature_marks import TYPES
from .settings_layout import SettingsSection
from .ui import ActionButton, ToggleSwitch


def add_options(page, marks):
    section = SettingsSection('功能标记')
    grid = section.grid
    grid.setColumnStretch(0, 1)
    switches, buttons = {}, {}

    def refresh():
        for key in TYPES:
            switch = switches[key]
            switch.blockSignals(True)
            switch.setChecked(key not in marks.hidden)
            switch.blockSignals(False)
            sample = QPixmap(16, 16)
            sample.fill(Qt.transparent)
            with QPainter(sample) as painter:
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(marks.colors[key]))
                painter.drawEllipse(1, 1, 14, 14)
            buttons[key].setIcon(QIcon(sample))
        reset_read.setEnabled(bool(marks.read) and marks.expiry.isActive())
        clear.setEnabled(marks.expiry.isActive())

    def choose(key):
        color = QColorDialog.getColor(QColor(marks.colors[key]), page, '选择标记颜色')
        if color.isValid():
            marks.colors[key] = color.name()
            marks.changed.emit()

    def visibility(key, enabled):
        if enabled:
            marks.hidden.discard(key)
        else:
            marks.hidden.add(key)
        marks.changed.emit()

    def restore():
        marks.colors = {key: default for key, (_, default) in TYPES.items()}
        marks.hidden.clear()
        marks.changed.emit()

    for row, (key, (title, _)) in enumerate(TYPES.items()):
        label = QLabel(title)
        switch = switches[key] = ToggleSwitch(title + '标记')
        label.setBuddy(switch)
        switch.toggled.connect(lambda checked, k=key: visibility(k, checked))
        button = buttons[key] = ActionButton('颜色')
        button.setAccessibleName(title + '标记颜色')
        button.clicked.connect(lambda _, k=key: choose(k))
        grid.addWidget(label, row, 0)
        grid.addWidget(button, row, 1)
        grid.addWidget(switch, row, 2, Qt.AlignRight)

    hint = QLabel('在设置页停留 2 秒、在自定义布局停留 1 秒或使用对应功能后，标记会在切页或关闭窗口时消失。首次启动本版本满 5 天后，所有标记自动隐藏。')
    hint.setObjectName('SettingsHint')
    hint.setWordWrap(True)
    grid.addWidget(hint, 3, 0, 1, 3)
    actions = QHBoxLayout()
    clear = ActionButton('全部已读')
    clear.clicked.connect(lambda: marks.set_all(True))
    reset_read = ActionButton('重置已读')
    reset_read.clicked.connect(lambda: marks.set_all(False))
    defaults = ActionButton('恢复默认')
    defaults.setToolTip('恢复三种标记的默认颜色与开关，保留已读状态')
    defaults.clicked.connect(restore)
    for button in (clear, reset_read, defaults):
        actions.addWidget(button)
    grid.addLayout(actions, 4, 0, 1, 3)
    page.sections.add_section('feature_marks', section)
    marks.changed.connect(refresh)
    refresh()
