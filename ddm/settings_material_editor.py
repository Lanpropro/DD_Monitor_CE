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
        self.glass_heading = QLabel('毛玻璃参数', objectName='SettingsHint')
        parameters.addWidget(self.glass_heading)
        entries = (
            ('settings_glass_enabled', '毛玻璃效果', '设置窗口、公告详情和直播流信息使用系统模糊。'
             '通知菜单和播放弹窗跟随底色不透明度。'),
            ('settings_panel_motion', '功能栏视觉效果', '控制设置窗口的神灯效果和功能栏面板的展开与收起动效。关闭系统动画后直接开关。'),
            ('settings_segment_motion', '滑动分段指示器', '点选或拖动时滑动切换。关闭系统动画后直接切换。'),
            ('settings_no_shadows', '禁用卡片与控件阴影', ''),
        )
        for key, label, hint in entries:
            row = QHBoxLayout()
            name = QLabel(label)
            name.setObjectName('SettingsText')
            row.addWidget(name, 1)
            control = ToggleSwitch(label)
            name.setBuddy(control)
            name.setToolTip(hint)
            control.setToolTip(hint)
            control.setAccessibleDescription(hint)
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
        hint = ('系统实时模糊的程度由 Windows 控制。' if blur_available()
                else '当前平台不支持系统模糊。设置窗口、公告详情和直播流信息使用纯色底板。')
        self.glass_heading.setToolTip(hint)
        self.glass_parameters.setToolTip(hint)
        self.glass_parameters.setAccessibleDescription(hint)

    def reset(self):
        self.set_values(DEFAULTS)
        self.changed.emit()
