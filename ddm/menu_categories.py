"""Collapsible switch groups for the playback context menu."""
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from .ui import DisclosureButton, ToggleSwitch


CATEGORIES = (
    ('播放与画质', ('quality', 'live_catchup', 'codec', 'stream_info', 'reload', 'fullscreen', 'open_room_browser')),
    ('声音', ('volume', 'audio_channel', 'mute')),
    ('弹幕', ('danmaku_settings', 'danmaku_float', 'switch_danmaku')),
    ('录制与回放', ('live_review', 'recording', 'save_replay', 'instant_replay', 'screenshot')),
    ('窗口与布局', ('edit_free_layout', 'close')),
)


def heading(text):
    label = QLabel(text)
    label.setObjectName('SettingsSectionTitle')
    return label


class MenuGroup(QWidget):
    def __init__(self, name, labels):
        super().__init__()
        self.header = DisclosureButton()
        self.header.setText(name)
        self.header.setToolTip(name)
        self.header.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.body = QWidget()
        self.body.hide()
        self.header.toggled.connect(self.body.setVisible)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.header)
        layout.addWidget(self.body)
        rows = QVBoxLayout(self.body)
        rows.setContentsMargins(12, 8, 10, 8)
        rows.setSpacing(8)
        self.checks = {}
        for key, text in labels.items():
            line = QHBoxLayout()
            label = QLabel(text)
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            check = ToggleSwitch(text)
            label.setBuddy(check)
            line.addWidget(label, 1)
            line.addWidget(check)
            rows.addLayout(line)
            self.checks[key] = check

    def sync(self, states):
        for key, check in self.checks.items():
            with QSignalBlocker(check):
                check.setChecked(states[key])
        count = sum(states.values())
        self.header.set_summary(f'{count} / {len(states)}')
        return count


class MenuCategories(QWidget):
    resized = Signal()
    toggled = Signal(str, str, bool)

    def __init__(self, labels, plugins):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        self.groups = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(heading('功能管理'))
        for name, keys in CATEGORIES:
            group = self._group(name, name, {k: labels[k] for k in keys})
            layout.addWidget(group)
        self.plugin_title = heading('插件')
        layout.addWidget(self.plugin_title)
        self.active = QVBoxLayout()
        self.inactive = QVBoxLayout()
        self.disclosure = DisclosureButton()
        self.disclosure.setText('未启用的插件')
        self.disclosure.toggled.connect(self._show_inactive)
        layout.addLayout(self.active)
        layout.addWidget(self.disclosure)
        layout.addLayout(self.inactive)
        self.plugins = plugins
        for key, actions in plugins.items():
            self._group(key, labels[key], actions or {'': '显示插件菜单项'})

    def _group(self, key, title, labels):
        group = MenuGroup(title, labels)
        self.groups[key] = group
        group.header.toggled.connect(group.layout().activate)
        group.header.toggled.connect(self.resized)
        for item, check in group.checks.items():
            check.toggled.connect(lambda on, k=key, i=item: self.toggled.emit(k, i, on))
        return group

    def _show_inactive(self, expanded):
        for i in range(self.inactive.count()):
            self.inactive.itemAt(i).widget().setVisible(expanded)
        self.resized.emit()

    def sync(self, rows):
        by_id = {row['id']: row for row in rows}
        for name, keys in CATEGORIES:
            self.groups[name].sync({k: by_id[k]['enabled'] for k in keys})
        for key, actions in self.plugins.items():
            row = by_id[key]
            states = {a['id']: row['enabled'] and a['enabled']
                      for a in row['actions'] if a['id'] in actions}
            group = self.groups[key]
            count = group.sync(states or {'': row['enabled']})
            target = self.active if count else self.inactive
            if target.indexOf(group) == -1:
                other = self.inactive if count else self.active
                other.removeWidget(group)
                target.addWidget(group)
                if not count:
                    group.header.setChecked(False)
            group.setVisible(bool(count) or self.disclosure.isChecked())
        self.plugin_title.setVisible(bool(self.active.count()))
        self.disclosure.setVisible(bool(self.inactive.count()))
        self.disclosure.set_summary(str(self.inactive.count()))
        if not self.inactive.count():
            self.disclosure.setChecked(False)
