"""Plugin-owned settings windows, user prompts and shell actions."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QApplication, QInputDialog, QMessageBox, QProgressDialog,
                               QScrollArea, QWidget)
from shiboken6 import isValid

from .settings_window import SettingsWindow
from .shortcut_actions import DEFAULT_SHORTCUTS


class SettingsPage(SettingsWindow):
    DEFAULT_WIDTH = 680
    DEFAULT_HEIGHT = 540

    def __init__(self, parent, title, factory, settings):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.window_header.breadcrumb.setText(title)
        self.set_material(settings)
        self._fit_settings_window(initial=True)
        self.body_layout.setContentsMargins(16, 8, 16, 16)
        area = QScrollArea(self)
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.NoFrame)
        try:
            content = factory(area)
        except Exception:
            self.deleteLater()
            raise
        if not isinstance(content, QWidget) or content.parentWidget() is not area:
            self.deleteLater()
            raise ValueError('Page factory must return a new widget with the supplied parent')
        area.setWidget(content)
        self.body_layout.addWidget(area)


def reserved(host):
    keys = set(getattr(host, 'shortcuts', DEFAULT_SHORTCUTS).values())
    if 'Return' in keys:
        keys.add('Enter')
    if getattr(host, 'layout_presets', None) is not None:
        keys.update(host.layout_presets.shortcuts())
    return keys


class PluginUI:
    def __init__(self, context):
        self.context = context
        self.pages = {}
        self.windows = {}
        self.shortcuts = {}
        self.tray = {}
        self.progress_windows = set()
        context.manager._plugin_ui[context] = self

    def register_page(self, key, title, factory):
        self.context._require_gui()
        if not key or not title or not callable(factory) or key in self.pages:
            raise ValueError('Expected a unique page id, title and factory')
        self.pages[key] = (str(title), factory)

    def open_page(self, key, *, parent=None):
        host = self.context._require_gui()
        title, factory = self.pages[key]
        dialog = self.windows.get(key)
        if dialog is None or not isValid(dialog):
            dialog = SettingsPage(parent or QApplication.activeModalWidget() or host,
                                  title, factory, host.settings)
            dialog.setAttribute(Qt.WA_DeleteOnClose)
            self.windows[key] = dialog
            dialog.finished.connect(lambda: self.windows.pop(key, None))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def _parent(self):
        host = self.context._require_gui()
        return QApplication.activeModalWidget() or getattr(host, '_fullscreen_tile', None) or host

    def confirm(self, message):
        return QMessageBox.question(self._parent(), self.context._notice_name, str(message),
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes

    def input(self, message, *, default=''):
        value, ok = QInputDialog.getText(self._parent(), self.context._notice_name, str(message), text=default)
        return value if ok else None

    def choose(self, message, choices):
        value, ok = QInputDialog.getItem(self._parent(), self.context._notice_name, str(message),
                                         list(choices), 0, False)
        return value if ok else None

    def progress(self, message):
        window = QProgressDialog(str(message), '取消', 0, 100, self._parent())
        window.setWindowTitle(self.context._notice_name)
        window.setMinimumDuration(0)
        window.setAutoReset(False)
        window.setAttribute(Qt.WA_DeleteOnClose)
        self.progress_windows.add(window)
        window.destroyed.connect(lambda: self.progress_windows.discard(window))
        window.setValue(0)
        window.show()
        return window

    def _guard(self, callback):
        if not callable(callback):
            raise TypeError('Expected a callable')
        def invoke():
            if self.context._active:
                self.context.manager.run_action(callback)
        return invoke

    def register_tray(self, key, title, callback):
        host = self.context._require_gui()
        if not key or key in self.tray or not title:
            raise ValueError('Expected a unique tray action id and title')
        guarded = self._guard(callback)
        action = QAction(str(title).replace('&', '&&'), host)
        action.triggered.connect(guarded)
        self.tray[key] = action

    def shortcut_conflict(self, sequence, *, excluding=None):
        host = self.context._require_gui()
        value = QKeySequence(sequence)
        if value.count() != 1 or not value.toString():
            raise ValueError('Expected one shortcut')
        key = value.toString()
        if key in reserved(host):
            return 'host'
        for ui in self.context.manager._plugin_ui.values():
            for name, (other, _) in ui.shortcuts.items():
                if other == key and not (ui is self and name == excluding):
                    return ui.context.name
        return None

    def register_shortcut(self, key, sequence, callback):
        if not key or key in self.shortcuts:
            raise ValueError('Expected a unique shortcut id')
        self._bind(key, sequence, self._guard(callback))

    def rebind(self, key, sequence):
        self._bind(key, sequence, self.shortcuts[key][1])

    def _bind(self, key, sequence, callback):
        conflict = self.shortcut_conflict(sequence, excluding=key)
        if conflict:
            raise ValueError(f'Shortcut conflicts with {conflict}')
        self.shortcuts[key] = (QKeySequence(sequence).toString(), callback)
        self._refresh()

    def unregister_shortcut(self, key):
        self.context._require_gui()
        self.shortcuts.pop(key, None)
        self._refresh()

    def _refresh(self):
        host = self.context.window
        if hasattr(host, '_window_shortcuts') and not getattr(host, '_closing', False):
            host._refresh_shortcuts()

    def close(self):
        self.context.manager._plugin_ui.pop(self.context, None)
        for item in (*self.windows.values(), *self.progress_windows):
            if isValid(item):
                item.close()
        for action in self.tray.values():
            if isValid(action):
                action.setEnabled(False)
                action.deleteLater()
        if self.shortcuts:
            self._refresh()
        self.shortcuts.clear()
        self.tray.clear()
        self.pages.clear()
