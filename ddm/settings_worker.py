"""Settings worker application and snapshot-driven isolated dialog."""
import json
from copy import deepcopy
import os
from pathlib import Path
import sys
import time
from PySide6.QtCore import QObject, QTimer, Signal


def run_worker():
    check_evidence = None
    if os.environ.get('DDM_CHECK_EVIDENCE_DIR'):
        from .check_diagnostics import start
        check_evidence = start(Path(sys.argv[0]).name, role='settings-worker')
        if check_evidence is not None:
            check_evidence.record('worker.begin')
    # The worker receives a settings snapshot; it must not read/write the
    # portable installation's account, configuration or installed plugins.
    from . import settings_process as host_api
    os.environ['DDM_NO_SAVE'] = '1'
    import tempfile
    import threading
    from PySide6.QtCore import QEvent, QPoint, Qt
    from PySide6.QtGui import QWindow
    from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QVBoxLayout, QWidget
    from . import app_icon, config, theme
    from .dialogs import SettingsDialog
    from .settings_genie import SettingsGenie
    from .shortcut_actions import SHORTCUT_ACTIONS

    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    from .settings_performance import install, measure
    performance = install('worker')
    from .localization import install_chinese_translations
    install_chinese_translations(app)
    app_icon.apply_icon(app_icon.DEFAULT_STYLE)

    def send(message):
        print(host_api.PREFIX + json.dumps(message), flush=True)

    class RemoteDialog(SettingsDialog):
        def __init__(self, snapshot):
            from .native_diagnostics import set_dump_enabled
            set_dump_enabled(snapshot["settings"].get("native_crash_dump", False))
            self._host_save_error = False
            self.host_action_visible = False
            self.host_action_text = ''
            self.host_requested = False
            self.host_request = 0
            self.host_saved = False
            self.host_flush_done = False
            self.pending_close_result = None
            self.host_values = {}
            self.host_container = None
            self.host_surface_ready = False
            self.foreign = None
            self.plugin_checks = {}
            self.painted = False
            self.requested_at = None
            self.timings = {}
            self.wait_for_motion = False
            super().__init__(snapshot['settings'], snapshot['shortcuts'], preview=True,
                             streamer_rooms=snapshot.get('streamer_rooms'))
            self.medalsRequested.connect(lambda token: send({'kind': 'viewing-medals', 'token': token}))
            self.streamerQualityRequested.connect(lambda room_id, token: send({
                'kind': 'streamer-quality', 'room_id': room_id, 'token': token}))
            self.navigation.add_guide_entry(self)

        def refresh_appearance(self, changes):
            # Only for an unused editor, before binding live preview and autosave.
            from .settings_material import normalize
            settings = self._initial_settings
            settings.update(changes)
            mode = theme.normalize_mode(settings.get('appearance_mode'))
            if theme.configure_appearance(settings) or theme.mode() != mode:
                theme.apply(mode)
            if 'app_icon_style' in changes:
                app_icon.apply_icon(settings['app_icon_style'], self)
                self.navigation.set_footer_icon(settings['app_icon_style'])
            if 'settings_card_layout' in changes:
                self.general_page.interface.card_layout.setValue(normalize(settings)['settings_card_layout'])
            self.set_material(settings)

        def bind_request(self, snapshot):
            self._tile_menu_plugins = snapshot.get('tile_menu_plugins', {})
            self.guide_progress = snapshot.get('guide_progress', {})
            self.set_host_layout(bool(snapshot.get('portrait', False)), snapshot.get('work_area'))
            self._auto_save_enabled = True
            self.auto_save.requested.connect(lambda changes: send({'kind': 'auto-save', 'changes': changes}))
            self.occlusion_timer = QTimer(self)
            self.occlusion_timer.setSingleShot(True)
            self.occlusion_timer.timeout.connect(self.publish_occlusion)
            self.pageCreated.connect(lambda index, page: page.super_chat_placement.set_preview_context(
                snapshot.get('sc_preview_context', {})) if index == self.PAGE_INDEX['danmaku'] else None)
            self.owner_window = None
            if snapshot.get('owner_hwnd') and app.platformName() == 'windows':
                # A separate process has no QWidget parent. Native ownership
                # keeps settings above the host when its video overlays raise.
                self.owner_window = QWindow.fromWinId(snapshot['owner_hwnd'])
                self.winId()
                self.windowHandle().setTransientParent(self.owner_window)
            # Compare against the values shown by the controls, not raw input.
            # settings() adds metadata such as an empty seen_update_versions map.
            self.initial_settings = deepcopy(self.settings())
            self.initial_shortcuts = {
                **{key: default for key, _label, default in SHORTCUT_ACTIONS},
                **self.shortcuts()}

        def event(self, event):
            result = super().event(event)
            if (event.type() in (QEvent.Show, QEvent.Hide, QEvent.Move, QEvent.Resize,
                                 QEvent.WindowStateChange)
                    and hasattr(self, 'occlusion_timer')):
                self.occlusion_timer.start(0)
            return result

        def _auto_save_status(self, state, error):
            self._host_save_error = False
            super()._auto_save_status(state, error)

        def _retry_auto_save(self):
            if self._host_save_error:
                send({'kind': 'host-retry'})
            else:
                self.auto_save.flush()

        def publish_occlusion(self):
            # The host cannot find this cross-process dialog in topLevelWidgets.
            rect = list(self.frameGeometry().getRect()) if self.isVisible() and not self.isMinimized() else []
            send({'kind': 'occlusion', 'rect': rect})

        def select_page(self, page):
            from .settings_pages import select_recording_history
            if select_recording_history(self, page):
                return
            index = self.PAGE_INDEX.get('plugins' if page == 'plugins_category' else page)
            if index is not None:
                self.nav.setCurrentRow(index)
                if page == 'plugins':
                    send({'kind': 'host-plugin-store'})

        def changes(self):
            return {'settings': {key: value for key, value in self.settings().items()
                                 if value != self.initial_settings.get(key)},
                    'shortcuts': {key: value for key, value in self.shortcuts().items()
                                  if value != self.initial_shortcuts.get(key)},
                    'plugin_controls': {name: check.isChecked() for name, check in self.plugin_checks.items()}}

        def set_plugin_controls(self, controls):
            if self.plugin_checks:
                return
            page = self.general_page
            grid = page.layout().itemAt(1).layout()
            anchor = page._checks['sidebar_platform_logos']
            row = grid.getItemPosition(grid.indexOf(anchor))[0] + 1
            for control in reversed(controls):
                for index in range(grid.count() - 1, -1, -1):
                    old_row, column, rows, columns = grid.getItemPosition(index)
                    if old_row >= row:
                        item = grid.takeAt(index)
                        grid.addItem(item, old_row + 1, column, rows, columns)
                check = QCheckBox(control['label'], page)
                check.setObjectName(control['name'])
                check.setChecked(control['checked'])
                grid.addWidget(check, row, 0, 1, 2)
                self.plugin_checks[control['name']] = check
            page.plugin_controls()
            self.auto_save.adopt('plugin_controls', {name: check.isChecked() for name, check in self.plugin_checks.items()})
            if any(name.endswith('_show_platform_logo') for name in self.plugin_checks):
                anchor.hide()
                anchor.setChecked(True)  # Per-plugin switches now decide which platforms are visible.

        def settings(self):
            return {**super().settings(), **self.host_values}

        def _publish_host_screen(self):
            if self.host_container is None:
                return
            container = self.host_container
            origin = container.mapTo(self, QPoint())
            send({'kind': 'host-screen', 'screen_origin': self.screen().geometry().topLeft().toTuple(),
                  'geometry': [origin.x(), origin.y(), container.width(), container.height()]})

        def _open_search_result(self, index, section, label):
            if index in host_api.HOST_PAGES:
                self.nav.setCurrentRow(index)
                send({'kind': 'host-find-setting', 'index': index, 'section': section, 'label': label})
            else:
                super()._open_search_result(index, section, label)

        def _on_page_changed(self, index):
            if index not in host_api.HOST_PAGES:
                self.stack.setAttribute(Qt.WA_TransparentForMouseEvents, False)
                super()._on_page_changed(index)
                if self.host_requested:
                    send({'kind': 'host-hidden'})
                return
            if not self.host_requested:
                self.winId()
                if app.platformName() == 'windows':
                    self.windowHandle().screenChanged.connect(
                        lambda _screen: QTimer.singleShot(0, self, self._publish_host_screen))
                self.host_requested = True
            self.stack.finish_transition()
            self.host_request += 1
            direction = self.stack.select_direction(index)
            if self.isVisible():
                # Keep the last frame until the requested page can replace it.
                self.stack.setAttribute(Qt.WA_TransparentForMouseEvents)
            else:
                # Direct launches have no previous frame.
                placeholder = self.stack.widget(index)
                if placeholder.layout() is None:
                    layout = QVBoxLayout(placeholder)
                    label = QLabel('正在加载设置…')
                    label.setAlignment(Qt.AlignCenter)
                    layout.addWidget(label)
                self.stack.setCurrentIndex(index)
            self.confirm_button.hide()
            self.reset_button.hide()
            self.reset_button.setText('恢复本页默认')
            if self.host_container is None:
                payload = {'settings': self.settings(), 'shortcuts': self.shortcuts()}
            else:
                # The attached host already owns its controls. Avoid collecting values
                # from every visited page just to switch the visible one.
                from .settings_material import properties
                payload = {'settings': {**properties(self),
                                        'settings_wheel_speed': self.property('settings_wheel_speed')}}
            send({'kind': 'host-page', 'index': index, 'request': self.host_request,
                  'direction': direction if QApplication.mouseButtons() else 0,
                  'size': [self.stack.width(), self.stack.height()],
                  'parent_hwnd': int(self.winId()),
                  'screen_origin': self.screen().geometry().topLeft().toTuple(), **payload})

        def embed_host(self, hwnd, index, request, *, attach=False):
            if request != self.host_request or self.nav.currentRow() != index:
                return
            if self.host_container is None:
                self.foreign = measure('window.foreign', QWindow.fromWinId, hwnd)
                if self.foreign is None:
                    raise RuntimeError('The platform cannot embed the host settings page')
                self.host_container = measure('window.container', QWidget.createWindowContainer,
                                              self.foreign, self.stack)
                self.host_container.setFocusPolicy(Qt.StrongFocus)
                if app.platformName() == 'windows':
                    from .settings_wheel import EmbeddedSettingsWheel
                    self.wheel_bridge = EmbeddedSettingsWheel(self.host_container,
                        lambda values: send({'kind': 'host-wheel', 'wheel': values}))
                self.stack.addWidget(self.host_container)
            measure('window.mount', self.stack.setCurrentWidget, self.host_container)
            self.stack.setAttribute(Qt.WA_TransparentForMouseEvents, False)
            measure('window.layout', self.stack.layout().activate)
            self.confirm_button.setText(self.host_action_text)
            self.confirm_button.setVisible(self.host_action_visible)
            if attach:
                send({'kind': 'host-attached', 'request': request,
                      'size': [self.host_container.width(), self.host_container.height()]})
            if app.platformName() == 'windows':
                self._publish_host_screen()

        def _reset_current(self):
            if self.nav.currentRow() in host_api.HOST_PAGES:
                send({'kind': 'host-reset'})
            else:
                super()._reset_current()

        def _save(self):
            if self.auto_save.defer(self._save):
                return
            self._save_clicked_at = host_api._save_trace('worker.click')
            if self.host_requested or self.plugin_checks:
                self.confirm_button.setEnabled(False)
                started = time.perf_counter_ns()
                changes = self.changes()
                host_api._save_trace('worker.changes.collected', started)
                send({'kind': 'host-save', 'changes': changes})
                host_api._save_trace('worker.host-save.sent', self._save_clicked_at)
            else:
                super()._save()

        def done(self, result):
            if not self.auto_save.request_close(result):
                return
            if self.host_requested and not self.host_saved and not self.host_flush_done:
                self.pending_close_result = int(result)
                send({'kind': 'host-flush'})
                return
            started = getattr(self, '_save_clicked_at', None)
            detached = time.perf_counter_ns()
            if self.foreign is not None:
                measure('close.foreign-hide', self.foreign.hide)
                measure('close.foreign-detach', self.foreign.setParent, None)
                self.foreign = None
                # A local page's closing frame needs no pixels from the detached
                # host. Let it release the hidden editors while we capture it.
                if (self.host_flush_done and not self.host_saved and result == SettingsDialog.Rejected
                        and self.stack.currentWidget() is not self.host_container):
                    send({'kind': 'host-detached'})
            if started is not None:
                host_api._save_trace('worker.detach.finished', detached)
            super().done(result)
            if started is not None:
                host_api._save_trace('worker.done', started)

        def mark(self, stage):
            self.timings[stage] = round((time.perf_counter() - self.requested_at) * 1000, 2)

        def motion_started(self, duration):
            self.mark('motion_ms')
            self.timings['duration_ms'] = duration

        def interactive(self):
            if self.isVisible() and self.requested_at is not None:
                self.mark('ready_ms')
                send({'kind': 'interactive', 'timings': self.timings})
                self.requested_at = None

        def paintEvent(self, event):
            super().paintEvent(event)
            if not self.painted:
                self.painted = True
                if self.requested_at is not None:
                    self.mark('paint_ms')
                    if not self.wait_for_motion:
                        QTimer.singleShot(0, self, self.interactive)
                send({'kind': 'painted', 'pid': os.getpid()})
                send({'kind': 'host-general', 'settings': self.settings(), 'shortcuts': self.shortcuts()})

    class Worker(QObject):
        request = Signal(dict)

        def __init__(self):
            super().__init__()
            self.dialog = None
            self.prepared = None
            self.focus_after_close = None
            self.request.connect(self.handle)

        def build(self, snapshot, timings):
            settings = snapshot['settings']
            if self.prepared is not None:
                old, dialog = self.prepared
                self.prepared = None
                from .appearance_preferences import DEFAULTS as THEME_DEFAULTS
                from .settings_material import DEFAULTS as MATERIAL_DEFAULTS
                appearance = THEME_DEFAULTS.keys() | MATERIAL_DEFAULTS.keys() | {'appearance_mode', 'app_icon_style'}
                changed = {key for key, value in settings.items() if old['settings'].get(key) != value}
                if old['shortcuts'] != snapshot['shortcuts']:
                    timings['prepared'] = 'shortcuts'
                elif not changed <= appearance:
                    timings['prepared'] = 'settings'
                else:
                    timings['prepared'] = 'reused'
                    rooms = old['streamer_rooms']
                    current = snapshot['streamer_rooms']
                    if rooms != current or list(rooms) != list(current):
                        # The priority picker and lazy page factories share this mapping.
                        rooms.clear()
                        rooms.update(current)
                        timings['prepared'] = 'refreshed-rooms'
                    if changed:
                        # Lazy page factories still refer to the original settings.
                        old['settings'].update(settings)
                        dialog.refresh_appearance({key: settings[key] for key in changed})
                    dialog._created_at = time.perf_counter()
                    return dialog
                dialog.deleteLater()
            app_icon.apply_icon(settings.get('app_icon_style'))
            mode = theme.normalize_mode(settings.get('appearance_mode'))
            theme.configure_appearance(settings)
            theme.apply(mode)
            return RemoteDialog(snapshot)

        def prepare(self, snapshot):
            if self.dialog is not None or self.prepared is not None:
                return
            # Ownership and live data bind only on open.
            dialog = self.build(snapshot, {})
            dialog.ensurePolished()
            dialog.layout().activate()
            self.prepared = snapshot, dialog
            if dialog.property('settings_panel_motion') and dialog.property('settings_glass_enabled'):
                from .settings_genie_glass import warm
                warm()

        def activate(self, dialog):
            if self.dialog is dialog:
                host_api._activate_dialog(dialog)
                if dialog.requested_at is not None and 'activated_ms' not in dialog.timings:
                    dialog.mark('activated_ms')

        @staticmethod
        def report_missed_focus(message):
            serial = message.get('serial')
            if serial is not None:
                send({'kind': 'focus-missed', 'serial': serial, 'page': message.get('page')})

        def handle(self, message):
            kind = message.get('kind')
            if kind == 'quit':
                if self.dialog is not None:
                    self.dialog.hide()
                    self.dialog.auto_save.stop()
                    self.dialog.host_flush_done = True
                    self.dialog.reject()
                app.quit()
            elif kind == 'host-ready' and self.dialog is not None:
                self.dialog.embed_host(message['hwnd'], message['index'], message['request'],
                                       attach=message['attach'])
            elif kind == 'host-shown' and self.dialog is not None:
                self.dialog.host_surface_ready = True
            elif kind == 'host-flushed' and self.dialog is not None:
                self.dialog.host_flush_done = True
                self.dialog.done(self.dialog.pending_close_result)
            elif kind == 'auto-saved' and self.dialog is not None:
                self.dialog.auto_save.acknowledge(message.get('error', ''))
            elif kind == 'viewing-medals-result' and self.dialog is not None:
                self.dialog.medalsReady.emit(message['token'], message['medals'], message.get('error', ''))
            elif kind == 'streamer-quality-result' and self.dialog is not None:
                self.dialog.receive_streamer_quality(message['room_id'], message['token'],
                                                    message['options'], message.get('error', ''))
            elif kind == 'auto-status' and self.dialog is not None:
                self.dialog._host_save_error = message['state'] == 'error'
                SettingsDialog._auto_save_status(self.dialog, message['state'], message['error'])
            elif kind == 'host-navigate' and self.dialog is not None:
                self.dialog._open_search_result(self.dialog.PAGE_INDEX[message['page']],
                                                message['section'], message['label'])
            elif kind == 'host-state' and self.dialog is not None:
                self.dialog.set_host_layout(bool(message.get('portrait', False)), message.get('work_area'))
                self.dialog.set_guide_offer(message.get('guide_offer'))
                self.dialog.host_values = message['values']
                if theme.configure_appearance(message['values']):
                    theme.apply(theme.mode())
                self.dialog.set_material({**self.dialog._initial_settings, **message['values'],
                                          'settings_card_layout': self.dialog.general_page.interface.card_layout.value(),
                                          'settings_backdrop_path': message.get('material_background', '')})
                self.dialog.auto_save.adopt('settings', message['values'])
                self.dialog.host_action_visible = message.get('action_visible', False)
                self.dialog.host_action_text = message['save_text']
                self.dialog.confirm_button.setVisible(self.dialog.host_action_visible and
                                                      self.dialog.stack.currentWidget() is self.dialog.host_container and
                                                      not self.dialog.stack.testAttribute(Qt.WA_TransparentForMouseEvents))
                self.dialog.confirm_button.setEnabled(message['save_enabled'])
                self.dialog.confirm_button.setText(message['save_text'])
                for key, active in message['marks'].items():
                    self.dialog._mark_update_page(key, active)
            elif kind == 'host-general-controls' and self.dialog is not None:
                self.dialog.set_plugin_controls(message['controls'])
            elif kind == 'host-theme' and self.dialog is not None:
                theme.apply(message['mode'])
            elif kind == 'host-settings' and self.dialog is not None:
                values = message.get('values') or {}
                if 'app_icon_style' in values:
                    app_icon.apply_icon(values['app_icon_style'], self.dialog)
                self.dialog.host_values.update(values)
                self.dialog.initial_settings.update(values)
                self.dialog.auto_save.adopt('settings', values)
                page = self.dialog._loaded_pages.get(self.dialog.PAGE_INDEX['danmaku'])
                if page is not None:
                    page.sync_blocking(values)
            elif kind == 'host-save-blocked' and self.dialog is not None:
                host_api._save_trace('worker.save.blocked', getattr(self.dialog, '_save_clicked_at', None))
                self.dialog._save_clicked_at = None
                self.dialog.confirm_button.setEnabled(True)
                self.dialog.nav.setCurrentRow(message['index'])
            elif kind == 'host-saved' and self.dialog is not None:
                host_api._save_trace('worker.host-saved.received')
                self.dialog.host_saved = True
                self.dialog.reject()  # Unembed before acknowledging that the host may apply/restart.
            elif kind == 'host-request-save' and self.dialog is not None:
                self.dialog._save()
            elif kind == 'host-cancel' and self.dialog is not None:
                self.dialog.reject()
            elif kind == 'focus':
                dialog = self.dialog
                if dialog is None:
                    self.report_missed_focus(message)
                    return
                if dialog.pending_close_result is not None or dialog.auto_save.closing is not None:
                    self.focus_after_close = message
                if 'portrait' in message:
                    dialog.set_host_layout(bool(message['portrait']), message.get('work_area'))
                page = message.get('page')
                dialog.select_page(page)
                if host_api._needs_activation(dialog, page):
                    QTimer.singleShot(0, dialog, lambda: self.activate(dialog))
            elif kind == 'prepare':
                SettingsGenie.after_close(lambda: self.prepare(message))
            elif kind == 'open' and self.dialog is None:
                # perf_counter uses the same clock in the host and worker.
                requested_at = message.get('requested_at')
                timings = {'prepared': 'missing'}
                if requested_at is not None:
                    timings['received_ms'] = round((time.perf_counter() - requested_at) * 1000, 2)
                dialog = self.build(message, timings)
                dialog.requested_at = requested_at
                dialog.timings = timings
                if requested_at is not None:
                    dialog.mark('built_ms')
                dialog.bind_request(message)
                self.dialog = dialog
                if message.get('settings_origin') and not message.get('page'):
                    genie = SettingsGenie.attach(dialog, message['settings_origin'], started=message.get('settings_started'))
                    if genie is not None and requested_at is not None:
                        dialog.wait_for_motion = True
                        genie.motionStarted.connect(dialog.motion_started)
                        genie.restored.connect(dialog.interactive)
                if requested_at is not None:
                    dialog.mark('bound_ms')
                dialog.finished.connect(self.finished)
                send({'kind': 'window', 'hwnd': int(dialog.winId())})
                from .settings_pages import SETTINGS_PAGES
                def publish_page(index):
                    if 0 <= index < len(SETTINGS_PAGES):
                        send({'kind': 'selected-page', 'page': SETTINGS_PAGES[index][0]})
                dialog.select_page(message.get('page'))
                publish_page(dialog.nav.currentRow())
                dialog.nav.currentRowChanged.connect(publish_page)
                QTimer.singleShot(0, dialog, lambda: self.activate(dialog))

        def finished(self, accepted):
            dialog, self.dialog = self.dialog, None
            started = getattr(dialog, '_save_clicked_at', None)
            if started is not None:
                host_api._save_trace('worker.finished', started)
            send({'kind': 'result', 'accepted': accepted == SettingsDialog.Accepted,
                  'changes': dialog.changes() if accepted == SettingsDialog.Accepted else {},
                  'host_saved': dialog.host_saved, 'guide_requested': dialog.property('guideRequested')})
            if self.focus_after_close is not None:
                self.report_missed_focus(self.focus_after_close)
                self.focus_after_close = None
            if started is not None:
                host_api._save_trace('worker.result.sent', started)
            dialog.deleteLater()

    if performance is not None:
        performance.wrap(RemoteDialog, '_on_page_changed')
        performance.wrap(RemoteDialog, 'embed_host', trace_each=True)
        performance.wrap(RemoteDialog, 'done', trace_each=True)
        performance.wrap(SettingsGenie, '_capture', trace_each=True)
        performance.wrap(SettingsGenie, '_close', trace_each=True)
        performance.wrap(Worker, 'handle')

    with tempfile.TemporaryDirectory(prefix='ddm_settings_') as temporary:
        config.REPO = temporary
        config.CONFIG_PATH = str(Path(temporary) / 'config.json')
        theme.apply('dark')
        worker = Worker()

        def read_requests():
            for line in sys.stdin:
                message = json.loads(line)
                worker.request.emit(message)
                if message.get('kind') == 'quit':
                    return
            worker.request.emit({'kind': 'quit'})

        threading.Thread(target=read_requests, name='settings-input', daemon=True).start()
        QTimer.singleShot(0, lambda: send({'kind': 'ready', 'pid': os.getpid()}))
        result = app.exec()
        if check_evidence is not None:
            check_evidence.record('worker.event-loop.end', code=result)
    app.shutdown()
    if check_evidence is not None:
        check_evidence.record('worker.shutdown.end')
    return result
