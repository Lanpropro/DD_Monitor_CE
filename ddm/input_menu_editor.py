"""Visibility, order and independent pinned actions for the input context menu."""
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QWidget

from .input_menu import INPUT_ITEMS, MAX_PINNED, InputMenuPreview, input_menu_choices
from .sidebar_navigation import NavigationButton
from .tile_menu import MenuOrderList, TileMenuEditor


class InputMenuList(MenuOrderList):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        self.pins = {}
        for key, label in INPUT_ITEMS:
            pin = NavigationButton('置顶' + label, 'pin', self)
            pin.setProperty('accentWhenChecked', True)
            pin.setCheckable(True)
            pin.setFixedSize(28, 28)
            QWidget.setTabOrder(pin, self.checks[key])
            self.pins[key] = pin

    def _position_switches(self):
        super()._position_switches()
        for key, pin in self.pins.items():
            check = self.checks[key]
            pin.move(check.x() - pin.width() - 10, check.y() + (check.height() - pin.height()) // 2)
            pin.setVisible(not check.isHidden())

    def set_choices(self, choices):
        super().set_choices(choices)
        full = sum(item['pinned'] for item in choices) >= MAX_PINNED
        last = sum(item['enabled'] for item in choices) == 1
        for item in choices:
            key, enabled, pinned = item['id'], item['enabled'], item['pinned']
            label = self._labels[key]
            check = self.checks[key]
            check.setEnabled(not (enabled and last))
            check.setToolTip('显示' + label if check.isEnabled() else '至少保留一项可见操作')
            pin = self.pins[key]
            with QSignalBlocker(pin):
                pin.setChecked(pinned)
            pin.setEnabled(enabled and (pinned or not full))
            if not enabled:
                pin.setToolTip('先开启此项再置顶')
            elif full and not pinned:
                pin.setToolTip(f'已置顶 {MAX_PINNED} 项，请先取消一项')
            else:
                pin.setToolTip(('取消置顶' if pinned else '置顶') + label)


class InputMenuEditor(TileMenuEditor):
    list_type = InputMenuList
    hint_text = f'拖动排序，点击图钉置顶，最多 {MAX_PINNED} 项。置顶已满时先取消一项。关闭开关会隐藏并取消置顶。'

    def __init__(self, choices=None):
        super().__init__(choices, items=INPUT_ITEMS, normalize=input_menu_choices,
                         preview_factory=InputMenuPreview)
        self.pins = self.items.pins
        for key, pin in self.pins.items():
            pin.toggled.connect(lambda value, name=key: self.set_pinned(name, value))
        self.changed.connect(self._sync_window)

    def _sync_window(self):
        window = self.window()
        if window is not self:
            window.setProperty('inputMenuChoices', self.values())

    def select_item(self, key):
        self.items.selected = key
        self.items.update()
        self.preview.set_selected(key)

    def set_pinned(self, key, pinned):
        item = next(row for row in self._choices if row['id'] == key)
        if not self.pins[key].isEnabled() or item['pinned'] == pinned:
            self.items.set_choices(self._choices)
            return
        item['pinned'] = pinned
        self.items.set_choices(self._choices)
        self.preview.set_choices(self._choices)
        self.select_item(key)
        self.changed.emit()

    def set_enabled(self, key, enabled):
        if not enabled:
            if not any(row['enabled'] and row['id'] != key for row in self._choices):
                self.items.set_choices(self._choices)
                return
            next(row for row in self._choices if row['id'] == key)['pinned'] = False
        super().set_enabled(key, enabled)
