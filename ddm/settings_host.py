"""Host-dependent settings content embedded in the existing worker window."""
from types import SimpleNamespace

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtGui import QKeySequence, QShortcut, QWindow
from PySide6.QtWidgets import QApplication, QLayout

from .dialogs import SettingsDialog
from .config import DEFAULT_SETTINGS
from .settings_process import _save_trace, host_layout_context
from .settings_pages import PAGE_INDEX


class SettingsHost(QObject):
    def __init__(self, window, client, message):
        super().__init__(window)
        self.window, self.client = window, client
        self.before = (None if window.plugins.enabled is None else set(window.plugins.enabled),
                       dict(window.plugins._platform_owner), set(window.plugins._removed))
        self.dialog = window._create_settings_dialog(
            {**window.settings, **{key: value for key, value in message['settings'].items()
                                   if key in DEFAULT_SETTINGS}}, message['shortcuts'], hosted=True)
        self.stack = self.dialog.stack
        from .settings_focus import SettingsInputFocus
        self.stack_input_focus = SettingsInputFocus(self.stack)
        self.stack_input_focus.set_wheel_speed(self.dialog.settings().get('settings_wheel_speed'))
        from .settings_material import apply_properties
        apply_properties(self.stack, self.dialog.settings())
        self.embedded = False
        self.pending_search = None
        self.pending_direction = 0
        self.pending_request = None
        self.embedded_parent = None
        self.pending_apply = None
        self.recording_settings_entry = None
        # Existing plugins contribute controls on SettingsDialog's Show event.
        # Dispatch that event without showing or activating a second window.
        QApplication.sendEvent(self.dialog, QEvent(QEvent.Show))
        page = self.dialog.general_page
        self.plugin_checks = page.plugin_controls()
        escape = QShortcut(QKeySequence(Qt.Key_Escape), self.stack)
        escape.setContext(Qt.WidgetWithChildrenShortcut)
        escape.activated.connect(lambda: client._send({'kind': 'host-cancel'}))
        self.dialog.navigationRequested.connect(lambda page, section, label: client._send({
            'kind': 'host-navigate', 'page': page, 'section': section, 'label': label}))
        self.dialog.pageCreated.connect(self._page_created)
        if hasattr(window, 'feature_marks'):
            from .feature_mark_ui import bind_page_marks
            bind_page_marks(self.dialog, window.feature_marks)
        self.dialog.externalSettingsOpenRequested.connect(self._close_for_recording_settings)
        self.dialog.auto_save.statusChanged.connect(self._auto_status)
        self.dialog.auto_save.start()
        self.last_state = None
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.sync)
        self.timer.start()

    def _prepare_surface(self):
        if self.stack.windowHandle() is not None:
            return
        self.stack.setProperty('embeddedSettings', True)
        self.stack.setProperty('settingsGlassContent', True)
        from .theme import refresh_theme_properties
        refresh_theme_properties(self.stack)
        self.stack.layout().setSizeConstraint(QLayout.SetNoConstraint)
        self.stack.setMinimumSize(0, 0)
        self.stack.setAttribute(Qt.WA_TranslucentBackground)
        self.stack.setParent(None, Qt.FramelessWindowHint)
        self.stack.setAttribute(Qt.WA_ShowWithoutActivating)
        self.stack.style().polish(self.stack)
        windows = QApplication.platformName() == 'windows'
        if windows:
            # Select Qt's composited backing store before creating the HWND.
            # Its raster flush also moves a layered child on scaled monitors.
            from PySide6.QtWidgets import QRhiWidget
            compositor = QRhiWidget(self.stack)
            compositor.setFixedSize(0, 0)
            compositor.hide()
        self.stack.winId()

    def _prepare_after_paint(self):
        if not self.timer.isActive() or self.embedded:
            return
        # Prepare only the native surface. The normal page factory builds the
        # appearance editor on first visit, without blocking other categories.
        self._prepare_surface()

    def _auto_status(self, state, error):
        self.client._send({'kind': 'auto-status', 'state': state, 'error': error})

    def _material_changed(self, values):
        from .settings_material import apply_properties
        apply_properties(self.stack, {**values, 'settings_card_layout': self.stack.property('settings_card_layout')})
        self.sync()

    def _page_created(self, index, page):
        if index == PAGE_INDEX['appearance']:
            page.materialChanged.connect(self._material_changed)
        if index == PAGE_INDEX['updates']:
            page.saveRequested.disconnect(self.dialog._save)
            page.saveRequested.connect(lambda: self.client._send({'kind': 'host-request-save'}))

    def _close_for_recording_settings(self, open_settings):
        if self.recording_settings_entry is None:
            self.recording_settings_entry = open_settings
            self.client._send({'kind': 'host-cancel'})

    def handle(self, message):
        kind = message['kind']
        if kind == 'host-general':
            QTimer.singleShot(0, self, self._prepare_after_paint)
            master = self.dialog.general_page._checks['sidebar_platform_logos'].isChecked()
            self.client._send({'kind': 'host-general-controls', 'controls': [
                {'name': name, 'label': check.text(), 'checked': check.isChecked() and
                 (master if name.endswith('_show_platform_logo') else True)}
                for name, check in self.plugin_checks.items()]})
        elif kind == 'host-page':
            self.pending_search = None
            if not self.embedded:
                self._prepare_surface()
                windows = QApplication.platformName() == 'windows'
                # Establish Qt's parent before the worker embeds the HWND, so
                # layered repaints use child coordinates from the first frame.
                self.embedded_parent = QWindow.fromWinId(message['parent_hwnd'])
                if windows:
                    self._set_embedded_screen(message['screen_origin'])
                self.stack.windowHandle().setParent(self.embedded_parent)
                if windows:
                    self.stack.track_position(message['parent_hwnd'])
                from .settings_wheel import EmbeddedSettingsWheel, deliver
                self.wheel_bridge = EmbeddedSettingsWheel(
                    self.stack, lambda values: deliver(self.stack, values))
                self.embedded = True
            # When moving between two hosted pages the same HWND stays visible.
            # Freeze its old frame until the worker accepts this request.
            if self.stack.isVisible() and self.dialog.nav.currentRow() >= 0:
                self.stack.setUpdatesEnabled(False)
                self.stack.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.stack.resize(*message['size'])
            from .settings_material import apply_properties
            apply_properties(self.stack, message['settings'])
            self.stack_input_focus.set_wheel_speed(message['settings'].get('settings_wheel_speed'))
            index = message['index']
            self.pending_request = message['request']
            self.pending_direction = message.get('direction', 0)
            if index in (PAGE_INDEX['appearance'], PAGE_INDEX['recording']) and index not in self.dialog._loaded_pages:
                self.dialog.stage_editor(index)
                QTimer.singleShot(1, self, lambda: self._finish_editor(index, message['request']))
            else:
                self._present_page(index, message['request'])
        elif kind == 'host-find-setting':
            target = (message['index'], message['section'], message['label'])
            if self.pending_request is None:
                self.dialog._reveal_search_result(*target)
            else:
                self.pending_search = target
        elif kind == 'host-screen' and self.embedded:
            self._set_embedded_screen(message['screen_origin'])
            # Windows may have resized the child using the OS DPI while Qt
            # still had the previous screen. Reapply the shell's logical rect.
            self.stack.setGeometry(*message['geometry'])
        elif kind == 'host-plugin-store':
            self.dialog.plugin_page.tabs.setCurrentIndex(1)
        elif kind == 'host-wheel':
            if self.embedded:
                from .settings_wheel import deliver
                deliver(self.stack, message['wheel'])
        elif kind == 'host-reset':
            self.dialog._reset_current()
            self.sync()
        elif kind == 'host-attached':
            if message['request'] != self.pending_request:
                return
            self.pending_request = None
            self.stack.setAttribute(Qt.WA_TransparentForMouseEvents, False)
            self.stack.setUpdatesEnabled(True)
            self.stack.resize(*message['size'])
            self.stack.show()
            self._reveal_page()
            self.client._send({'kind': 'host-shown'})
        elif kind == 'host-hidden':
            self.pending_request = None
            self.stack.setAttribute(Qt.WA_TransparentForMouseEvents, False)
            self.stack.setUpdatesEnabled(True)
            self.stack.finish_transition()
            self.pending_direction = 0
            self.pending_search = None
            self.dialog.nav.setCurrentRow(-1)
        elif kind == 'host-flush':
            if not self.dialog.auto_save.defer(self._flushed):
                self._flushed()
        elif kind == 'host-retry':
            self.dialog.auto_save.flush()
        elif kind == 'host-save':
            self.save(message['changes'])
        elif kind == 'host-detached':
            # Applying a save and opening plugin settings still require result.
            if self.pending_apply is None and self.recording_settings_entry is None:
                self.window._close_settings_host()
        elif kind == 'result':
            if self.pending_apply is not None and message.get('host_saved'):
                adapter, before = self.pending_apply, self.before
                self.pending_apply = None
                window = self.window
                window._close_settings_host()
                window._apply_settings_dialog(adapter, before)
            open_settings, self.recording_settings_entry = self.recording_settings_entry, None
            if open_settings is not None:
                QTimer.singleShot(0, open_settings)

    def _finish_editor(self, index, request):
        if request != self.pending_request or not self.timer.isActive():
            return
        self.dialog._page(index)
        # Let overdue playback and input events run before native layout.
        QTimer.singleShot(1, self, lambda: self._present_page(index, request))

    def _present_page(self, index, request):
        if request != self.pending_request or not self.timer.isActive():
            return
        self.dialog.nav.setCurrentRow(index)
        self.stack.finish_transition()
        self.stack.layout().activate()
        if self.stack.isVisible() and self.stack.updatesEnabled():
            self.pending_request = None
            self._reveal_page()
            self.stack.repaint()
        self.client._send({'kind': 'host-ready', 'hwnd': int(self.stack.winId()),
                           'attach': self.pending_request is not None, 'index': index, 'request': request})
        self.sync()

    def _reveal_page(self):
        if self.pending_search is not None:
            self.dialog._reveal_search_result(*self.pending_search)
            self.pending_search = None
        else:
            self.stack.reveal_page(self.pending_direction)
        self.pending_direction = 0

    def _flushed(self):
        self.client._send({'kind': 'host-flushed'})

    def values(self):
        values = {'seen_update_versions': dict(self.dialog.seen_versions)}
        for key in ('appearance', 'recording', 'updates', 'storage'):
            page = self.dialog._loaded_pages.get(PAGE_INDEX[key])
            if page is not None:
                values.update(page.values())
        return values

    def sync(self):
        context = host_layout_context(self.window)
        self.stack.setProperty('settings_portrait', context['portrait'])
        offer = self.window._available_update or {}
        state = {'kind': 'host-state', 'values': self.values(), **context,
                 'guide_offer': {key: offer[key] for key in
                                 ('version', 'release_tag', 'revision', 'published_at', 'notes') if key in offer},
                 'material_background': self.stack.property('settings_backdrop_path') or '',
                 'save_enabled': self.dialog.confirm_button.isEnabled(),
                 'action_visible': not self.dialog.confirm_button.isHidden(),
                 'save_text': self.dialog.confirm_button.text(),
                 'marks': {key: bool(self.dialog.nav.item(index).data(Qt.UserRole + 1))
                           for index, (key, _label) in enumerate(self.dialog.PAGES)}}
        if state != self.last_state:
            self.last_state = state
            self.client._send(state)

    def save(self, changes):
        if self.pending_apply is not None:
            return
        started = _save_trace('host.validation.begin')
        for name, checked in changes.get('plugin_controls', {}).items():
            self.plugin_checks[name].setChecked(checked)
        self.dialog._update_save_button()
        if not self.dialog.confirm_button.isEnabled():
            _save_trace('host.validation.busy', started)
            self.sync()
            return
        # Resume the whole host/worker handshake when pending edits are saved.
        # Deferring only dialog._save() would lose the subsequent host-saved reply.
        if self.dialog.auto_save.defer(lambda: self.save(changes)):
            return
        self.dialog.setResult(SettingsDialog.Rejected)
        self.dialog._save()
        _save_trace('host.validation.finished', started)
        if self.dialog.result() != SettingsDialog.Accepted:
            self.client._send({'kind': 'host-save-blocked', 'index': self.dialog.nav.currentRow()})
            return
        collected = _save_trace('host.collection.begin')
        values = {**changes.get('settings', {}), **self.values()}
        shortcuts = {**self.window.shortcuts, **changes.get('shortcuts', {})}
        enabled = self.dialog.enabled_plugins()
        update = self.dialog._loaded_pages.get(PAGE_INDEX['updates'])
        update = SimpleNamespace(install_requested=bool(getattr(update, 'install_requested', False)),
                                 plan_path=getattr(update, 'plan_path', ''))
        self.pending_apply = SimpleNamespace(
            settings=lambda: values,
            shortcuts=lambda: shortcuts,
            enabled_plugins=lambda: enabled,
            _loaded_pages={PAGE_INDEX['updates']: update},
            update_page=update,
            restart_requested=self.dialog.restart_requested)
        _save_trace('host.collection.finished', collected)
        # The worker must unembed and close its shell before the host can exit.
        self.client._send({'kind': 'host-saved'})
        _save_trace('host.reply.sent', started)

    def _set_embedded_screen(self, origin):
        # The foreign Qt wrapper does not receive the settings shell's screen
        # changes. Use the desktop origin because two monitors can share a name.
        screen = next((screen for screen in QApplication.screens()
                       if screen.geometry().topLeft().toTuple() == tuple(origin)), None)
        if screen is not None and self.embedded_parent.screen() != screen:
            self.embedded_parent.setScreen(screen)

    def close(self):
        from .settings_performance import measure
        self.timer.stop()
        self.dialog.auto_save.stop()
        if self.embedded_parent is not None and QApplication.platformName() == 'windows':
            self.stack.stop_tracking_position()
        measure('close.stack', self.stack.close)
        if self.embedded_parent is not None:
            measure('close.host-detach', self.stack.windowHandle().setParent, None)
            self.embedded_parent.deleteLater()
        measure('close.host-reject', self.dialog.reject)
        # reject() returns the shared update page. Only a detached stack needs its own deletion.
        if self.stack.parentWidget() is None:
            self.stack.deleteLater()
        self.dialog.deleteLater()
        self.deleteLater()
