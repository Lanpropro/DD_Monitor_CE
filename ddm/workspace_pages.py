"""Mutually exclusive plugin pages inside the host's existing content area."""
from PySide6.QtCore import QEvent, QObject, Qt, Signal


def host_workspace(host, manager):
    if manager._workspace_pages is None:
        pages = WorkspacePages(host._content, getattr(host, 'set_match_sync_playback', None))
        manager._workspace_pages = pages
        controls = getattr(getattr(host, 'sidebar', None), 'workspace_controls', None)
        if controls is not None:
            controls.bind_pages(pages)
        notices = getattr(host, 'notice_control', None)
        if notices is not None:
            pages.changed.connect(notices.refresh_live_room_actions)
    return manager._workspace_pages


def confirm_landscape(host, title):
    from PySide6.QtWidgets import QMessageBox
    dialog = QMessageBox(host)
    dialog.setWindowTitle('切换到横屏？')
    dialog.setTextFormat(Qt.PlainText)
    dialog.setText(f'「{title}」需要横屏才能完整显示。')
    dialog.setInformativeText('切换后将使用横屏布局，超出格数的直播间会从画面墙移除。')
    switch = dialog.addButton('切换到横屏并打开', QMessageBox.AcceptRole)
    cancel = dialog.addButton('取消', QMessageBox.RejectRole)
    dialog.setDefaultButton(cancel)
    dialog.exec()
    accepted = dialog.clickedButton() is switch
    dialog.deleteLater()
    return accepted


def prepare_landscape(host, pages, owner, widget):
    if pages.active is not None and pages.active[1] is widget:
        return True
    controls = getattr(getattr(host, 'sidebar', None), 'workspace_controls', None)
    button = None
    if controls is not None:
        candidates = [entry for (name, _), (_, entry) in controls.entries.items() if name == owner]
        if len(candidates) == 1:
            button = candidates[0]
        elif host.sidebar.navigation.active_button in candidates:
            button = host.sidebar.navigation.active_button
    title = (button.text() if button is not None else '') or widget.windowTitle() or owner
    confirmed = confirm_landscape(host, title)
    if getattr(host, '_closing', False):
        return False
    if not confirmed or not pages.close_active():
        if (button is not None and any(entry is button for _, entry in controls.entries.values())
                and button is not controls.page_button() and button.isChecked()):
            (button.defaultAction() or button).setChecked(False)
        if controls is not None:
            controls._sync_page_selection()
        return False
    host._reshape_window(False)
    host._apply_orientation('landscape')
    return host.orientation == 'landscape'


def workspace_room_action(sidebar):
    controls = getattr(sidebar, 'workspace_controls', None)
    pages = getattr(controls, 'pages', None)
    if pages is not None and pages.active is not None:
        action = getattr(pages.active[1], 'workspace_room_action', None)
        if action is not None:
            return action()
    return None


class WorkspacePages(QObject):
    changed = Signal()

    def __init__(self, container, set_wall_playback_suspended=None):
        super().__init__(container)
        self.container = container
        self.set_wall_playback_suspended = set_wall_playback_suspended
        self.wall_playback_suspended = False
        self.active = None
        self.hidden = {}
        self.revision = 0
        container.installEventFilter(self)

    def show_page(self, owner, widget, *, manages_content=False, pause_wall_playback=False):
        if self.active is not None and self.active[1] is not widget:
            if not self.close_active():
                return False
        if self.active is None:
            self.active = (owner, widget, manages_content)
            if widget.parentWidget() is not self.container or widget.isWindow():
                widget.setParent(self.container, Qt.Widget)
            widget.installEventFilter(self)
            if not manages_content:
                layout = self.container.layout()
                if layout is not None:
                    for index in range(layout.count()):
                        base = layout.itemAt(index).widget()
                        if base is not None and base is not widget:
                            self.hidden[base] = not base.isHidden()
                            base.installEventFilter(self)
                            base.hide()
            widget.setGeometry(self.container.rect())
            if pause_wall_playback and self.set_wall_playback_suspended is not None:
                self.wall_playback_suspended = True
                self.set_wall_playback_suspended(True)
        self.revision += 1
        widget.show()
        widget.raise_()
        self.changed.emit()
        return True

    def close_active(self):
        current = self.active
        if current is not None:
            if not current[1].close():
                return False
            if self.active is current:
                self._restore()
        return True

    def close_owner(self, owner):
        if self.active is not None and self.active[0] == owner:
            self.active[1].close()
            if self.active is not None:
                self._restore()

    def _restore(self):
        if self.active is not None:
            self.active[1].removeEventFilter(self)
        self.active = None
        hidden, self.hidden = self.hidden, {}
        for base, visible in hidden.items():
            base.removeEventFilter(self)
            base.setVisible(visible)
        if self.wall_playback_suspended:
            self.wall_playback_suspended = False
            self.set_wall_playback_suspended(False)
        self.changed.emit()

    def eventFilter(self, watched, event):
        if self.active is not None:
            page = self.active[1]
            if watched is self.container and event.type() == QEvent.Resize:
                page.setGeometry(self.container.rect())
            elif watched is page and event.type() == QEvent.Hide and page.isHidden():
                self._restore()
            elif watched in self.hidden and event.type() == QEvent.Show:
                self.hidden[watched] = True
                watched.hide()
        return super().eventFilter(watched, event)
