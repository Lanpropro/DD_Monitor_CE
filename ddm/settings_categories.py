"""Settings cards for window behavior, interface preferences and playback input."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout, QWidget

from .config import DEFAULT_SETTINGS
from .settings_focus import WHEEL_SPEEDS, normalize_wheel_speed
from .settings_layout import SettingsColumns, SettingsSection
from .settings_material import normalize
from .shortcut_actions import DEFAULT_HOVER_WHEEL_VOLUME_STEP, wheel_volume_step
from .ui import SelectControl, StepperControl, ToggleSwitch, page_header


class CategoryPage(QScrollArea):
    """The general editor keeps one set of bindings for these scrollable views."""

    def __init__(self, title, parent):
        super().__init__(parent)
        self.setFrameShape(QFrame.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName('SettingsPage')
        self.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(14)
        layout.addLayout(page_header(title, ''))
        self.sections = SettingsColumns(content)
        layout.addWidget(self.sections)
        layout.addStretch(1)
        self.hide()


class WindowPreferences(SettingsSection):
    def __init__(self, settings):
        super().__init__('窗口与托盘')
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        self.close_behavior_combo = SelectControl()
        self.close_behavior_combo.setAccessibleName("关闭窗口时")
        for label, value in (("每次询问", "ask"), ("隐藏到托盘", "tray"), ("退出程序", "exit")):
            self.close_behavior_combo.addItem(label, value)
        self.close_behavior_combo.setCurrentIndex(max(
            0, self.close_behavior_combo.findData(settings.get("close_behavior", "ask"))))
        label = QLabel('关闭窗口时')
        label.setBuddy(self.close_behavior_combo)
        self.grid.addWidget(label, 0, 0)
        self.grid.addWidget(self.close_behavior_combo, 0, 1, Qt.AlignRight)
        close_hint = QLabel('右键打开托盘菜单，双击显示或隐藏窗口。')
        close_hint.setObjectName('SettingsHint')
        close_hint.setWordWrap(True)
        self.grid.addWidget(close_hint, 1, 0, 1, 2)
        self.pause_playback = ToggleSwitch("隐藏到托盘后暂停播放")
        self.pause_playback.setChecked(bool(settings.get("tray_pause_playback", True)))
        self.pause_playback.setToolTip('仅隐藏到托盘时暂停播放。恢复窗口后继续播放，录制不受影响。')
        pause_label = QLabel('隐藏后暂停播放')
        pause_label.setBuddy(self.pause_playback)
        pause_label.setToolTip(self.pause_playback.toolTip())
        pause_label.setWordWrap(True)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 0)
        self.grid.addWidget(pause_label, 2, 0)
        self.grid.addWidget(self.pause_playback, 2, 1, Qt.AlignRight)

    def values(self):
        return {'close_behavior': self.close_behavior_combo.currentData(),
                'tray_pause_playback': self.pause_playback.isChecked()}

    def reset(self):
        self.pause_playback.setChecked(DEFAULT_SETTINGS['tray_pause_playback'])
        self.close_behavior_combo.setCurrentIndex(self.close_behavior_combo.findData(DEFAULT_SETTINGS['close_behavior']))


class InterfacePreferences(SettingsSection):
    def __init__(self, settings):
        super().__init__('设置界面')
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        self.card_layout = SelectControl()
        self.card_layout.setFixedWidth(180)
        self.card_layout.setAccessibleName('设置卡片布局')
        self.card_layout.addItem('自动', 'auto')
        self.card_layout.addItem('单列', 'vertical')
        self.card_layout.addItem('双列', 'horizontal')
        self.card_layout.setToolTip('自动模式在竖向设置窗口优先单列；双列在空间不足时仍会切换为单列，避免内容裁切')
        self.card_layout.setCurrentIndex(self.card_layout.findData(normalize(settings)['settings_card_layout']))
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 0)
        layout_label = QLabel('设置卡片布局')
        layout_label.setBuddy(self.card_layout)
        self.grid.addWidget(layout_label, 0, 0)
        self.grid.addWidget(self.card_layout, 0, 1, Qt.AlignRight)
        label = QLabel('设置页滚轮灵敏度')
        label.setWordWrap(True)
        self.wheel_speed = SelectControl()
        self.wheel_speed.setFixedWidth(88)
        self.wheel_speed.setAccessibleName(label.text())
        self.wheel_speed.setAccessibleDescription('调节设置页每格滚轮的移动距离，默认 1×。')
        label.setBuddy(self.wheel_speed)
        for speed in WHEEL_SPEEDS:
            self.wheel_speed.addItem(f'{speed}×', speed)
        self.wheel_speed.setCurrentIndex(self.wheel_speed.findData(
            normalize_wheel_speed(settings.get('settings_wheel_speed'))))
        self.grid.addWidget(label, 1, 0)
        self.grid.addWidget(self.wheel_speed, 1, 1, Qt.AlignRight)

    def values(self):
        return {'settings_card_layout': self.card_layout.currentData(),
                'settings_wheel_speed': self.wheel_speed.currentData()}

    def reset(self):
        self.card_layout.setCurrentIndex(0)
        self.wheel_speed.setCurrentIndex(0)


class VolumeWheelSettings(SettingsSection):
    def __init__(self, settings):
        super().__init__('滚轮音量控制')
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        grid = self.grid
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 0)
        self.wheel_step = self._add_wheel_step(
            grid, 2, '组合键滚动每格音量', wheel_volume_step(settings.get('wheel_volume_step')))
        self.wheel_step.setToolTip('音量滑条、喇叭图标和直播画面均使用快捷键页设置的滚轮组合键，默认使用 Shift。')
        hover = QLabel('悬停画面时滚轮调音量', self)
        hover.setWordWrap(True)
        self.hover_wheel_volume = ToggleSwitch(hover.text(), self)
        self.hover_wheel_volume.setChecked(bool(settings.get('hover_wheel_volume', False)))
        self.hover_wheel_volume.setToolTip('开启后，主窗口和画中画的直播画面都可以直接滚轮调音量。')
        hover.setBuddy(self.hover_wheel_volume)
        grid.addWidget(hover, 0, 0)
        grid.addWidget(self.hover_wheel_volume, 0, 1, Qt.AlignRight)
        self.hover_wheel_step = self._add_wheel_step(
            grid, 1, '直接滚动每格音量',
            wheel_volume_step(settings.get('hover_wheel_volume_step'), DEFAULT_HOVER_WHEEL_VOLUME_STEP))
        self.hover_wheel_step.setToolTip('适用于音量滑条和喇叭图标。开启悬停画面调音量后，也适用于直播画面。')

    def _add_wheel_step(self, grid, row, title, value):
        step = QLabel(title)
        step.setWordWrap(True)
        spin = QSpinBox()
        spin.setRange(1, 100)
        spin.setSuffix(' 点')
        spin.setAccessibleName(title)
        spin.setValue(value)
        step.setBuddy(spin)
        grid.addWidget(step, row, 0)
        grid.addWidget(StepperControl(spin), row, 1, Qt.AlignRight)
        return spin

    def values(self):
        return {'hover_wheel_volume': self.hover_wheel_volume.isChecked(),
                'hover_wheel_volume_step': self.hover_wheel_step.value(),
                'wheel_volume_step': self.wheel_step.value()}

    def reset(self):
        self.hover_wheel_volume.setChecked(DEFAULT_SETTINGS['hover_wheel_volume'])
        self.hover_wheel_step.setValue(DEFAULT_SETTINGS['hover_wheel_volume_step'])
        self.wheel_step.setValue(DEFAULT_SETTINGS['wheel_volume_step'])
