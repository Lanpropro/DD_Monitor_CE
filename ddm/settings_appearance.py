"""Settings appearance; owned page implementations with legacy exports in dialogs."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget
)
from . import app_icon, theme
from .config import DEFAULT_SETTINGS
from .ui import page_header as _page_head
from .ui import SegmentedControl, SelectControl, ToggleSwitch
from .settings_layout import SettingsColumns, SettingsSection
from .settings_performance import measure


class AppearanceSettingsPage(QWidget):
    modeChanged = Signal(str)
    materialChanged = Signal(dict)

    def __init__(self, settings, parent=None, skin_controller=None, *, defer_parts=False):
        super().__init__(parent)
        self.setObjectName("SettingsPage")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        self.scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        scroll.setWidget(content)
        outer.addWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        layout.addLayout(_page_head("外观", ""))
        self.sections = SettingsColumns(content)
        colors = SettingsSection('主题与颜色', self.sections)
        colors.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        colors.grid.addWidget(QLabel('界面主题'), 0, 0)
        self.mode_control = SegmentedControl(
            (("dark", "深色"), ("light", "浅色"), ("system", "跟随系统")), parent=colors)
        self.mode_control.setMinimumWidth(260)
        self.buttons = self.mode_control.buttons
        self.group = self.mode_control.group
        self.mode_control.valueChanged.connect(self._choose)
        colors.grid.addWidget(self.mode_control, 0, 1, Qt.AlignRight)
        icon_label = QLabel('应用图标')
        self.app_icon_control = SelectControl(colors)
        self.app_icon_control.setProperty('showItemIcons', True)
        self.app_icon_control.setMinimumWidth(theme.SETTINGS_STEPPER_WIDTH)
        self.app_icon_control.setAccessibleName(icon_label.text())
        for style, label in (('d', 'A · DD娘1'), ('b', 'B · DD娘2'), ('f', 'C · 经典DDCE')):
            self.app_icon_control.addItem(app_icon.load_icon(style), label, style)
        self.app_icon_control.setCurrentIndex(self.app_icon_control.findData(
            app_icon.normalize_style(settings.get('app_icon_style'))))
        from .windows_exe_icons import MANIFEST
        if (app_icon.RESOURCE_ROOT / MANIFEST).is_file():
            self.app_icon_control.setToolTip('窗口和托盘立即更新，完全退出软件后同步 EXE 和快捷方式。')
        icon_label.setBuddy(self.app_icon_control)
        colors.grid.addWidget(icon_label, 1, 0)
        colors.grid.addWidget(self.app_icon_control, 1, 1, Qt.AlignRight)
        from .settings_theme_editor import SettingsThemeEditor
        fonts = SettingsSection('字体与显示', self.sections)
        fonts.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        self.theme_editor = measure('appearance.theme-editor', SettingsThemeEditor, settings, colors, font_grid=fonts.grid)
        self.theme_editor.changed.connect(self._preferences_changed)
        colors.grid.addWidget(self.theme_editor, 2, 0, 1, 2)
        self.sections.add_section('theme', colors)
        self.sections.add_section('fonts', fonts)
        from .settings_material_editor import SettingsMaterialEditor
        self.material_editor = measure('appearance.material-editor', SettingsMaterialEditor, settings, self.sections)
        self.material_editor.changed.connect(self._emit_material)
        self.material_editor.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        self.sections.add_section('material', self.material_editor)
        controls = SettingsSection('控制栏', self.sections)
        controls.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        controls.grid.setColumnStretch(0, 1)
        controls.grid.setColumnStretch(1, 0)
        self.windowed_transparent_controls = ToggleSwitch('使用透明控制栏', controls)
        self.windowed_auto_hide_controls = ToggleSwitch('非全屏时自动收起控制栏', controls)
        self.fullscreen_auto_hide_controls = ToggleSwitch('全屏时自动收起控制栏', controls)
        for row, (key, switch) in enumerate((
            ('windowed_transparent_controls', self.windowed_transparent_controls),
            ('windowed_auto_hide_controls', self.windowed_auto_hide_controls),
            ('fullscreen_auto_hide_controls', self.fullscreen_auto_hide_controls),
        )):
            label = QLabel(switch.accessibleName())
            label.setWordWrap(True)
            label.setBuddy(switch)
            controls.grid.addWidget(label, row, 0)
            controls.grid.addWidget(switch, row, 1, Qt.AlignRight)
            switch.setChecked(bool(settings.get(key, DEFAULT_SETTINGS[key])))
        self.windowed_transparent_controls.toggled.connect(self.windowed_auto_hide_controls.setEnabled)
        self.windowed_auto_hide_controls.setEnabled(self.windowed_transparent_controls.isChecked())
        self.sections.add_section('controls', controls)
        layout.addWidget(self.sections)
        self._parts_setup = settings, skin_controller
        if defer_parts:
            self.hide()
        else:
            self.finish_parts()

    def finish_parts(self):
        settings, skin_controller = self._parts_setup
        del self._parts_setup
        content = self.scroll.widget()
        layout = content.layout()
        from .skin_settings import PartSettings, SkinSettings
        self.parts_editor = None
        if skin_controller is not None:
            self.parts_editor = measure('appearance.parts-editor', PartSettings,
                                        skin_controller.window, content, embedded=True)
            self.skin_settings = self.parts_editor.background_controls
            layout.addWidget(self.parts_editor)
        else:
            self.skin_settings = SkinSettings(settings, skin_controller, self)
            self.skin_settings.hide()
        self.skin_settings.changed.connect(self._emit_material)
        layout.addStretch(1)
        self._mode = theme.normalize_mode(settings.get("appearance_mode"))
        self.sync(self._mode)
        theme.signals().changed.connect(self.sync)

    def sync(self, mode):
        self._mode = mode
        previous = self.mode_control.blockSignals(True)
        self.mode_control.setValue(mode)
        self.mode_control.blockSignals(previous)
        # Qt keeps a hidden popup's palette. Calling view() before first use creates it.
        if self.app_icon_control._popup_prepared:
            view = self.app_icon_control.view()
            view.style().unpolish(view)
            view.style().polish(view)

    def _choose(self, mode):
        self.sync(mode)
        self.modeChanged.emit(mode)

    def values(self):
        return {"appearance_mode": self._mode, "app_icon_style": self.app_icon_control.currentData(),
                "windowed_transparent_controls": self.windowed_transparent_controls.isChecked(),
                "windowed_auto_hide_controls": self.windowed_auto_hide_controls.isChecked(),
                'fullscreen_auto_hide_controls': self.fullscreen_auto_hide_controls.isChecked(),
                **self.material_editor.values(),
                **self.theme_editor.values(), **self.skin_settings.values()}

    def _preferences_changed(self):
        if theme.configure_appearance(self.theme_editor.values()):
            theme.apply(theme.mode())
        self._emit_material()

    def _emit_material(self, *_args):
        values = {**self.material_editor.values(), **self.theme_editor.values(), **self.skin_settings.values()}
        if self.skin_settings.controller is not None:
            values['settings_backdrop_path'] = self.skin_settings.controller.layer.path
        else:
            from pathlib import Path
            from . import config
            values['settings_backdrop_path'] = str(Path(config.data_root()) / self.skin_settings.path) if self.skin_settings.path else ''
        self.materialChanged.emit(values)

    def showEvent(self, event):
        super().showEvent(event)
        self._emit_material()

    def reset(self):
        self.app_icon_control.setCurrentIndex(self.app_icon_control.findData(app_icon.DEFAULT_STYLE))
        self.windowed_transparent_controls.setChecked(DEFAULT_SETTINGS['windowed_transparent_controls'])
        self.windowed_auto_hide_controls.setChecked(DEFAULT_SETTINGS['windowed_auto_hide_controls'])
        self.fullscreen_auto_hide_controls.setChecked(DEFAULT_SETTINGS['fullscreen_auto_hide_controls'])
        self.theme_editor.set_values({})
        self.material_editor.reset()
        self._preferences_changed()
        self._choose("dark")
