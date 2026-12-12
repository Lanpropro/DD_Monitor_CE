"""Inline material controls; the dialog coordinates preview and persistence."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .settings_material import DEFAULTS, normalize
from .ui import SettingsSlider, SettingsSurface, SettingsValueLabel, ToggleSwitch


class SettingsMaterialEditor(SettingsSurface):
    changed = Signal()

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(18)
        title = QLabel('视觉效果')
        title.setObjectName('SettingsSectionTitle')
        layout.addWidget(title)
        self.controls = {}
        self.glass_parameters = QWidget(self)
        parameters = QVBoxLayout(self.glass_parameters)
        parameters.setContentsMargins(18, 0, 0, 4)
        parameters.setSpacing(10)
        heading = QLabel('毛玻璃参数')
        heading.setObjectName('SettingsHint')
        parameters.addWidget(heading)
        self.background_status = QLabel()
        self.background_status.setObjectName('SettingsHint')
        self.background_status.setWordWrap(True)
        parameters.addWidget(self.background_status)
        entries = (
            ('settings_glass_enabled', '毛玻璃效果', '设置窗口、公告详情和直播流信息使用系统模糊。'
             '通知菜单和播放弹窗跟随底色不透明度。'),
            ('settings_segment_motion', '滑动分段指示器', '点选或拖动时滑动切换。关闭系统动画后直接切换。'),
            ('settings_no_shadows', '禁用卡片与控件阴影', ''),
        )
        for key, label, hint in entries:
            row = QHBoxLayout()
            text = QVBoxLayout()
            text.setSpacing(4)
            name = QLabel(label)
            name.setObjectName('SettingsText')
            text.addWidget(name)
            if hint:
                description = QLabel(hint)
                description.setObjectName('SettingsHint')
                description.setWordWrap(True)
                text.addWidget(description)
            row.addLayout(text, 1)
            control = ToggleSwitch(label)
            control.toggled.connect(self._changed)
            row.addWidget(control)
            self.controls[key] = control
            layout.addLayout(row)
            if key == 'settings_glass_enabled':
                layout.addWidget(self.glass_parameters)
        self.sliders = {}
        for key, label, minimum, maximum in (
                ('settings_glass_opacity', '底色不透明度', 0, 100),):
            row = QHBoxLayout()
            row.addWidget(QLabel(label), 1)
            slider = SettingsSlider()
            slider.setRange(minimum, maximum)
            slider.setAccessibleName(label)
            value = SettingsValueLabel()
            slider.valueChanged.connect(value.setNum)
            slider.valueChanged.connect(self._changed)
            row.addWidget(slider)
            row.addWidget(value)
            parameters.addLayout(row)
            self.sliders[key] = (slider, value)
        self.set_values(settings)

    def set_values(self, settings):
        self._values = normalize(settings)
        self._values.pop('settings_card_layout')
        for key, control in self.controls.items():
            previous = control.blockSignals(True)
            control.setChecked(self._values[key])
            control.blockSignals(previous)
        for key, (slider, label) in self.sliders.items():
            previous = slider.blockSignals(True)
            slider.setValue(self._values[key])
            slider.blockSignals(previous)
            label.setNum(slider.value())
        self._sync_enabled()

    def values(self):
        return {**self._values, **{key: control.isChecked() for key, control in self.controls.items()},
                **{key: slider.value() for key, (slider, _label) in self.sliders.items()}}

    def _changed(self, *_args):
        self._sync_enabled()
        self.changed.emit()

    def _sync_enabled(self):
        for slider, label in self.sliders.values():
            slider.setEnabled(self.controls['settings_glass_enabled'].isChecked())
            label.setEnabled(slider.isEnabled())
        from .settings_backdrop import blur_available
        self.background_status.setText('系统实时模糊的程度由 Windows 控制。' if blur_available()
            else '当前平台不支持系统模糊。设置窗口、公告详情和直播流信息使用纯色底板。')

    def reset(self):
        self.set_values(DEFAULTS)
        self.changed.emit()
