"""Inline accent and installed-font choices using the shared settings controls."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import QGridLayout, QLabel, QSpinBox, QVBoxLayout, QWidget

from . import theme
from .appearance_preferences import normalize
from .settings_material import segment_motion_enabled
from .ui import ActionButton, SelectControl, StepperControl
from .ui.color_dialog import ColorBoard, ColorPalette


class SettingsThemeEditor(QWidget):
    changed = Signal()

    def __init__(self, settings, parent=None, *, font_grid=None):
        super().__init__(parent)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(14)
        grid.setColumnStretch(1, 1)
        grid.addWidget(QLabel('主题色'), 0, 0)
        self.swatch_palette = ColorPalette((
            ('', '默认蓝色', lambda: '#007ba8' if theme.is_light() else '#00a1d6'),
            ('#20b976', '绿色', '#20b976'), ('#8866ee', '紫色', '#8866ee'),
            ('#ef638e', '粉色', '#ef638e'), ('#f58b32', '橙色', '#f58b32'),
            ('custom', '自定义主题色', None)), self)
        self.swatch_palette.selected.connect(self._choose_accent)
        grid.addWidget(self.swatch_palette, 0, 1, Qt.AlignRight)

        self.custom_controls = QWidget(self)
        custom_layout = QVBoxLayout(self.custom_controls)
        custom_layout.setContentsMargins(0, 0, 0, 0)
        custom_layout.setSpacing(9)
        self.color_board = ColorBoard(QColor(theme.ACCENT), self.custom_controls, compact=True)
        custom_layout.addWidget(self.color_board)
        self.apply_color = ActionButton('应用', self.custom_controls)
        self.apply_color.setAccessibleName('应用自定义主题色')
        self.apply_color.clicked.connect(self._apply_custom_accent)
        self.color_board.validityChanged.connect(self.apply_color.setEnabled)
        custom_layout.addWidget(self.apply_color, 0, Qt.AlignRight)
        grid.addWidget(self.custom_controls, 1, 0, 1, 2)
        if font_grid is not None:
            grid = font_grid
        grid.addWidget(QLabel('界面字体'), 2, 0)
        self.font = SelectControl()
        self.font.setFixedWidth(180)
        self.font.setAccessibleName('界面字体')
        self.font.addItem('系统默认', '')
        for family in QFontDatabase.families():
            self.font.addItem(family, family)
        self.font.currentIndexChanged.connect(self._font_changed)
        grid.addWidget(self.font, 2, 1, Qt.AlignRight)
        font_size_label = QLabel('界面字号')
        font_size_hint = '字体与字号用于主界面、设置、按钮和列表；弹幕及视频内文字仍由各自设置控制。'
        font_size_label.setToolTip(font_size_hint)
        grid.addWidget(font_size_label, 3, 0)
        self.font_size = QSpinBox()
        self.font_size.setRange(11, 20)
        self.font_size.setSuffix(' px')
        self.font_size.setAccessibleName('界面字号')
        self.font_size.setToolTip(font_size_hint)
        self.font_size.valueChanged.connect(self._font_changed)
        grid.addWidget(StepperControl(self.font_size), 3, 1, Qt.AlignRight)
        self.set_values(settings)

    def set_values(self, settings):
        self._values = normalize(settings)
        self.custom_controls.hide()
        index = self.font.findData(self._values['appearance_font'])
        previous = self.font.blockSignals(True)
        self.font.setCurrentIndex(max(0, index))
        self.font.blockSignals(previous)
        previous = self.font_size.blockSignals(True)
        self.font_size.setValue(self._values['appearance_font_size'])
        self.font_size.blockSignals(previous)
        self._sync_swatch()

    def values(self):
        return {**self._values, 'appearance_font': self.font.currentData() or '',
                'appearance_font_size': self.font_size.value()}

    def _choose_accent(self, key, pointer):
        if key != 'custom':
            self.custom_controls.hide()
            self.set_accent(key, pointer)
            return
        if self.custom_controls.isHidden():
            color = self._values['appearance_accent'] or theme.ACCENT
            self.color_board.setCurrentColor(QColor(color))
            self.custom_controls.show()
        else:
            self.custom_controls.hide()
        self._sync_swatch(pointer)

    def _apply_custom_accent(self):
        self.custom_controls.hide()
        self.set_accent(self.color_board.currentColor().name())
        self.swatch_palette.buttons['custom'].setFocus(Qt.OtherFocusReason)

    def set_accent(self, color, pointer=False):
        self._values['appearance_accent'] = color
        self._sync_swatch(pointer)
        self.changed.emit()

    def _sync_swatch(self, pointer=False):
        color = self._values['appearance_accent']
        key = color if self.custom_controls.isHidden() and color in self.swatch_palette.buttons else 'custom'
        self.swatch_palette.set_current(key, animate=pointer and segment_motion_enabled(self))

    def _font_changed(self, *_args):
        self.changed.emit()
