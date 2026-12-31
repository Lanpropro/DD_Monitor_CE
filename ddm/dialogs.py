"""对话框：设置（常规 / 快捷键）、添加直播间、从关注导入。"""
import sys
import time

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QFrame, QHBoxLayout, QMessageBox, QPushButton,
    QScrollArea, QVBoxLayout, QWidget, QLabel
)

from .update_version import update_identity
from .motion import SettingsStack
from .ui import page_header as _page_head, step_button as _step_button

# 快捷键动作：键名 -> (显示名, 默认按键)
# 按下的键用 QKeySequence 的字符串表示，组合键写成 "Alt+M" / "Ctrl+Shift+F"。
from .shortcut_actions import SHORTCUT_ACTIONS, configured_shortcuts
from .settings_general import (CodecSettingsPanel, CodecSettingsDialog, GeneralSettingsPage, TraySettingsPage)
from .settings_notifications import (NotificationSwitch, NoticeBlurPreview, NotificationSettingsPage)
from .settings_shortcuts import ShortcutSettingsPage
from .settings_danmaku import DanmakuSettingsPage
from .settings_recording import RecordingSettingsPage
from .settings_plugins import (PluginRemovePrompt, PluginSettingsPage)
from .settings_appearance import AppearanceSettingsPage


from . import settings_pages
from .settings_pages import PAGE_INDEX
from .settings_window import SettingsWindow


class SettingsDialog(SettingsWindow):
    updatesViewed = Signal(object)
    appearanceChanged = Signal(str)
    pageCreated = Signal(int, object)
    recordingPageReplaced = Signal(object)
    navigationRequested = Signal(str, str, str)
    streamerQualityRequested = Signal(str, str)
    medalsRequested = Signal(str)
    medalsReady = Signal(str, dict, str)
    externalSettingsOpenRequested = Signal(object)
    """设置总窗口：左边选类别，右边改内容，不再弹二级菜单。"""

    PAGES = settings_pages.SETTINGS_PAGES
    PAGE_INDEX = settings_pages.PAGE_INDEX

    def __init__(self, settings: dict, shortcuts: dict, parent=None, plugin_manager=None, *, preview=False,
                 update_page_factory=None, hosted=False, streamer_rooms=None):
        super().__init__(parent)
        self.setProperty('skinPart', 'settings')
        self.set_material(settings)
        self.input_focus.set_wheel_speed(settings.get('settings_wheel_speed'))
        self._created_at = time.perf_counter()
        self._paint_logged = False
        self._compact_navigation_for_width = False
        from .config import DEFAULT_SETTINGS
        # Part artwork and per-tile video danmaku are saved by their own editors.
        self._initial_settings = {key: settings.get(key, default) for key, default in DEFAULT_SETTINGS.items()
                                  if not key.startswith('video_danmaku_')
                                  and key not in ('skin_parts', 'danmaku_retention_version')}
        self._initial_shortcuts = configured_shortcuts(shortcuts)
        self._plugin_manager = plugin_manager
        self._recording_access = getattr(plugin_manager, 'recording_settings_access', None)
        if self._recording_access is not None:
            self._recording_access.changed.connect(self._sync_recording_management)
        self._recording_settings_entry = None
        if not hosted:
            self.externalSettingsOpenRequested.connect(self._close_for_recording_settings)
            self.finished.connect(self._open_recording_settings_after_close)
        self._preview_only = preview
        self._update_page_factory = update_page_factory
        self.setWindowTitle("设置")
        self.restart_requested = False
        self.seen_versions = dict(settings.get('seen_update_versions') or {})
        self._fit_settings_window(initial=True)

        root = self.body_layout
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        from .settings_navigation import SettingsNavigation
        from .online_ui import AppUpdatePage
        self.navigation = SettingsNavigation(self.PAGES, self)
        self.navigation.set_footer_icon(settings.get('app_icon_style'))
        self.nav = self.navigation.nav
        self.window_header.set_search(self.navigation.search)
        self.navigation.search.resultChosen.connect(self._open_search_result)
        self.nav.currentRowChanged.connect(self._update_window_heading)
        root.addWidget(self.navigation)

        self.content = QWidget(self)
        right = QVBoxLayout(self.content)
        right.setContentsMargins(20, 18, 20, 16)
        right.setSpacing(14)
        if hosted and QApplication.platformName() == 'windows':
            from .settings_native_position import WindowsHostedSettingsStack
            self.stack = WindowsHostedSettingsStack()
        else:
            self.stack = SettingsStack()
        self.stack.setObjectName("SettingsStack")
        # Install the scroll area before populating it to avoid reparenting
        # the entire settings tree through the stack and content layout.
        right.addWidget(self.stack, 1)
        self.general_scroll = QScrollArea()
        self.general_scroll.setFrameShape(QFrame.NoFrame)
        self.general_scroll.setWidgetResizable(True)
        self.general_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.stack.addWidget(self.general_scroll)
        if hosted:
            from .settings_host_general import HostedGeneralPage
            self.general_page = HostedGeneralPage(settings)
        else:
            self.general_page = GeneralSettingsPage(settings, self.general_scroll.viewport(),
                                                    streamer_rooms=streamer_rooms)
            viewing = self.general_page.viewing_options
            viewing.medalsRequested.connect(self.medalsRequested)
            self.medalsReady.connect(viewing.medalsReady)
            self.navigationRequested.connect(self._navigate_setting)
            interface = self.general_page.interface
            interface.wheel_speed.currentIndexChanged.connect(
                lambda: self.input_focus.set_wheel_speed(interface.wheel_speed.currentData()))
            interface.card_layout.valueChanged.connect(lambda: self.set_material(self.settings()))
        # Build the expensive controls only when their page is first requested.
        # Keep the public page properties so callers and settings validation
        # still use the same controls and value normalization.
        from .data_settings import DataSettingsPage
        from .tile_menu_sources import menu_plugins
        self._tile_menu_plugins = None
        from .settings_diagnostics import DiagnosticsPage
        from .settings_streamer_defaults import StreamerDefaultsPage
        self.guide_progress = {}
        self.guide_offer = None
        self._page_factories = {
            PAGE_INDEX['guide']: self._guide_page,
            PAGE_INDEX['diagnostics']: lambda: DiagnosticsPage(settings, self.stack),
            PAGE_INDEX['playback']: lambda: self.general_page.playback,
            PAGE_INDEX['wall']: lambda: self.general_page.wall,
            PAGE_INDEX['streamer_defaults']: lambda: StreamerDefaultsPage(
                settings, streamer_rooms or {}, following=self.general_page.following),
            PAGE_INDEX['appearance']: lambda: AppearanceSettingsPage(
                settings, self.stack, skin_controller=getattr(parent, 'skin_controller', None), defer_parts=hosted),
            PAGE_INDEX['danmaku']: lambda: DanmakuSettingsPage(settings, self.stack, streamer_rooms=streamer_rooms),
            PAGE_INDEX['recording']: lambda: self._recording_settings_page(settings, defer_options=hosted),
            PAGE_INDEX['notifications']: lambda: NotificationSettingsPage(settings, self.stack),
            PAGE_INDEX['shortcuts']: lambda: ShortcutSettingsPage(self._initial_shortcuts, self.stack, settings=settings),
            PAGE_INDEX['tray']: lambda: TraySettingsPage(settings, self.stack, menu_plugins=(
                self._tile_menu_plugins if self._tile_menu_plugins is not None else menu_plugins(plugin_manager))),
            PAGE_INDEX['plugins']: lambda: PluginSettingsPage(
                plugin_manager, self.stack, include_preview=bool(settings.get('plugin_preview_updates', False)),
                defer_store=True, defer_installed=hosted),
            PAGE_INDEX['updates']: lambda: update_page_factory(settings) if update_page_factory else AppUpdatePage(settings),
            PAGE_INDEX['storage']: lambda: DataSettingsPage(
                settings, self.stack, state_provider=getattr(parent, 'current_state', None)),
        }
        self._loaded_pages = {}
        self._staged_editors = {} if hosted else None
        if not hosted:
            self._add_setting_links('general', self.general_page)
        if preview:
            # The appearance thumbnail needs the real controls, without creating
            # update/download workers or reading an installation result.
            self._page_factories[PAGE_INDEX['plugins']] = QWidget
            self._page_factories[PAGE_INDEX['updates']] = QWidget
        self.general_scroll.setWidget(self.general_page)
        for _index in range(len(self.PAGES) - 1):
            self.stack.addWidget(QWidget())

        from .settings_autosave import SettingsAutoSave
        self._auto_save_enabled = False
        self.auto_save = SettingsAutoSave(self)
        self.auto_save.statusChanged.connect(self._auto_save_status)
        self.reset_button = QPushButton("恢复默认")
        self.reset_button.setObjectName("SettingsTextButton")
        self.reset_button.clicked.connect(self._reset_current)
        self.save_status = QLabel('')
        self.save_status.setObjectName('SettingsHint')
        self.retry_button = QPushButton('重试')
        self.retry_button.setObjectName('SettingsTextButton')
        self.retry_button.clicked.connect(self._retry_auto_save)
        self.retry_button.hide()
        self.confirm_button = QPushButton("重启以应用")
        self.confirm_button.setObjectName("PrimaryButton")
        self.confirm_button.clicked.connect(self._save)
        self.confirm_button.hide()
        for index, widget in enumerate((self.reset_button, self.save_status, self.retry_button, self.confirm_button), 1):
            self.window_header.row.insertWidget(index, widget)
        self.reset_button.hide()
        self.save_status.hide()
        root.addWidget(self.content, 1)

        self.nav.currentRowChanged.connect(self._on_page_changed)
        self.nav.setCurrentRow(0)
        if not hosted and settings.get('feature_marks'):
            from .feature_mark_ui import bind_settings
            bind_settings(self, settings['feature_marks'])
        self.nav.setFocus(Qt.OtherFocusReason)
        if preview:
            return
        self._update_save_button()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        navigation = getattr(self, 'navigation', None)
        if navigation is None:
            return
        if self.width() < 560:
            if not navigation.collapsed:
                self._compact_navigation_for_width = True
                navigation.set_collapsed(True, animate=False)
        elif self._compact_navigation_for_width:
            self._compact_navigation_for_width = False
            navigation.set_collapsed(False, animate=False)

    def _guide_page(self):
        from .settings_guide import GuidePage
        return GuidePage(self, self.guide_progress, getattr(self.navigation, 'feature_marks', None))

    def _recording_settings_page(self, settings, *, defer_options=False):
        managed = self._recording_access is not None and self._recording_access.managed
        page = RecordingSettingsPage(self._recording_access.values() if managed else settings, self.stack,
                                     recorder=getattr(self.parentWidget(), 'recorder', None),
                                     defer_options=defer_options)
        return page if defer_options else self._connect_recording_page(page)

    def _connect_recording_page(self, page):
        managed = self._recording_access is not None and self._recording_access.managed
        if managed:
            name, open_settings = self._recording_access.settings_entry()
            page.set_managed(True, name, shortcut=open_settings is not None)
            if open_settings is not None:
                page.management_open_requested.connect(lambda: self.externalSettingsOpenRequested.emit(open_settings))
            return page
        page.presentation_refresh_requested.connect(self._refresh_recording_settings_page, Qt.QueuedConnection)
        if self._plugin_manager is not None:
            for plugin in self._plugin_manager.plugins:
                create_view = getattr(plugin, 'recording_settings_view', None)
                if create_view is not None:
                    view = create_view(page, page.recording_controls())
                    if view is not None:
                        page.use_recording_view(view)
                        return page
            from .settings_layout import SettingsSection
            for plugin in self._plugin_manager.plugins:
                widget = plugin.recording_settings(page)
                if widget is not None:
                    card = SettingsSection(getattr(plugin, 'recording_settings_title', '') or plugin.name)
                    card.grid.addWidget(widget, 0, 0, 1, 2)
                    page.sections.entries.append(('plugin_' + plugin.context.name, card, True))
            page.sections._arrange()
        return page

    def _refresh_recording_settings_page(self):
        previous = self._loaded_pages.get(PAGE_INDEX['recording'])
        if previous is None or previous is not self.sender():
            return
        self._replace_recording_settings_page(previous, previous.values())

    def _sync_recording_management(self):
        if self._staged_editors is not None:
            staged = self._staged_editors.pop(PAGE_INDEX['recording'], None)
            if staged is not None:
                staged.deleteLater()
        values = self._recording_access.values()
        self._initial_settings.update(values)
        previous = self._loaded_pages.get(PAGE_INDEX['recording'])
        if previous is not None:
            if previous.managed != self._recording_access.managed:
                self._replace_recording_settings_page(previous, values)
            elif previous.managed:
                previous.set_values(values)
        self.auto_save.adopt('settings', values)

    def _replace_recording_settings_page(self, previous, values):
        index = PAGE_INDEX['recording']
        page = self._recording_settings_page(values)
        self._loaded_pages[index] = page
        self._add_setting_links('recording', page)
        self.recordingPageReplaced.emit(page)
        self.stack.insertWidget(index, page)
        if self.stack.currentWidget() is previous:
            self.stack.setCurrentWidget(page)
        self.stack.removeWidget(previous)
        previous.deleteLater()
        if self.auto_save.active:
            self.auto_save.watch(page)
            self.auto_save.schedule()

    def _update_window_heading(self, index):
        title = self.PAGES[index][1] if 0 <= index < len(self.PAGES) else ''
        self.window_header.breadcrumb.setText('设置  ›  ' + title)

    def showEvent(self, event):
        super().showEvent(event)
        if self.isVisible() and self._auto_save_enabled:
            self.auto_save.start()

    def _retry_auto_save(self):
        self.auto_save.flush()

    def _auto_save_status(self, state, error):
        self.save_status.setText({'saving': '正在保存…', 'saved': '已保存', 'error': '保存失败'}[state])
        self.save_status.setToolTip(error)
        self.save_status.setVisible(state == 'error')
        self.retry_button.setVisible(state == 'error')

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self._paint_logged:
            self._paint_logged = True
            print(f"[设置耗时] 首次绘制 {(time.perf_counter() - self._created_at) * 1000:.1f}ms",
                  file=sys.stderr, flush=True)

    def _mark_update_page(self, key, active):
        for index in range(self.nav.count()):
            item = self.nav.item(index)
            if item.data(Qt.UserRole) == key:
                item.setData(Qt.UserRole + 1, active)

    def stage_editor(self, index):
        # A partial editor belongs to the stack, but not to settings collection,
        # plugin hooks, search links or autosave until the request resumes.
        if index not in self._staged_editors:
            self._staged_editors[index] = self._page_factories[index]()

    def _page(self, index):
        if index not in self._loaded_pages:
            started = time.perf_counter()
            placeholder = self.stack.widget(index)
            if self._staged_editors is not None and index in (PAGE_INDEX['appearance'], PAGE_INDEX['recording']):
                self.stage_editor(index)
                page = self._staged_editors.pop(index)
                if index == PAGE_INDEX['appearance']:
                    page.finish_parts()
                else:
                    page.finish_options()
                    self._connect_recording_page(page)
            else:
                page = self._page_factories[index]()
            self._loaded_pages[index] = page
            self.stack.removeWidget(placeholder)
            self.stack.insertWidget(index, page)
            placeholder.deleteLater()
            self._add_setting_links(self.PAGES[index][0], page)
            if index == PAGE_INDEX['appearance']:
                page.app_icon_control.currentIndexChanged.connect(
                    lambda: self.navigation.set_footer_icon(page.app_icon_control.currentData()))
                page.modeChanged.connect(self.appearanceChanged)
                page.materialChanged.connect(self._preview_material)
            elif index == PAGE_INDEX['plugins'] and not self._preview_only:
                from .online_ui import UpdateDot
                page.store_page.seen_versions = self.seen_versions
                self._plugin_update_dot = UpdateDot(page.segments.buttons['store'])
                page.changed.connect(self._update_save_button)
                page.accountSettingsRequested.connect(self.externalSettingsOpenRequested)
                page.store_page.busyChanged.connect(self._update_save_button)
                self.nav.currentRowChanged.connect(page.navigation_changed)
                page.store_page.offersChanged.connect(self._mark_plugin_updates)
                self._mark_plugin_updates(page.store_page.offers)
            elif index == PAGE_INDEX['updates'] and not self._preview_only:
                page.saveRequested.connect(self._save)
                page.busyChanged.connect(self._update_save_button)
                page.releaseChecked.connect(self._mark_app_update)
                self._update_save_button()
            elif index == PAGE_INDEX['storage'] and not self._preview_only:
                page.changed.connect(self._update_save_button)
            if index == PAGE_INDEX['streamer_defaults']:
                page.qualityRequested.connect(self.streamerQualityRequested)
            if index in (PAGE_INDEX['streamer_defaults'], PAGE_INDEX['notifications']):
                streamers = self._loaded_pages.get(PAGE_INDEX['streamer_defaults'])
                notifications = self._loaded_pages.get(PAGE_INDEX['notifications'])
                if streamers is not None and notifications is not None:
                    switch = notifications.windows_recording_notice
                    switch.toggled.connect(streamers.set_windows_notice_available)
                    streamers.set_windows_notice_available(switch.isChecked())
            self.pageCreated.emit(index, page)
            print(f"[设置耗时] 创建 {self.PAGES[index][0]} 页 {(time.perf_counter() - started) * 1000:.1f}ms",
                  file=sys.stderr, flush=True)
        return self._loaded_pages[index]

    def receive_streamer_quality(self, room_id, token, options, error):
        page = self._loaded_pages.get(PAGE_INDEX['streamer_defaults'])
        if page is not None:
            page.receive_quality(room_id, token, options, error)

    appearance_page = property(lambda self: self._page(PAGE_INDEX['appearance']))
    danmaku_page = property(lambda self: self._page(PAGE_INDEX['danmaku']))
    recording_page = property(lambda self: self._page(PAGE_INDEX['recording']))
    notification_page = property(lambda self: self._page(PAGE_INDEX['notifications']))
    shortcut_page = property(lambda self: self._page(PAGE_INDEX['shortcuts']))
    plugin_page = property(lambda self: self._page(PAGE_INDEX['plugins']))
    update_page = property(lambda self: self._page(PAGE_INDEX['updates']))
    data_page = property(lambda self: self._page(PAGE_INDEX['storage']))

    def _remember_versions(self, versions):
        if any(self.seen_versions.get(key) != value for key, value in versions.items()):
            self.seen_versions.update(versions)
            self.updatesViewed.emit(dict(self.seen_versions))

    def set_guide_offer(self, offer):
        if self.guide_offer == offer:
            return
        self.guide_offer = offer
        guide = self._loaded_pages.get(PAGE_INDEX['guide'])
        if guide is not None:
            guide.refresh_release()

    def _mark_app_update(self, offer):
        self.set_guide_offer(offer)
        if offer and self.nav.currentRow() == PAGE_INDEX['updates']:
            self._remember_versions({'app': update_identity(offer)})
        active = bool(offer and self.seen_versions.get('app') != update_identity(offer))
        self._mark_update_page('updates', active)

    def _mark_plugin_updates(self, offers):
        from .online_ui import plugin_update_offers
        updates = plugin_update_offers(self.plugin_page.store_page.manager, offers)
        if self.nav.currentRow() == PAGE_INDEX['plugins']:
            self._remember_versions({offer['id']: offer['version'] for offer in updates})
        active = any(self.seen_versions.get(offer['id']) != offer['version'] for offer in updates)
        self._mark_update_page('plugins', active)
        self._plugin_update_dot.setVisible(active)
        self.plugin_page.store_page.update_dots()

    def _update_save_button(self, *_args) -> None:
        if self._preview_only:
            self.confirm_button.hide()
            return
        plugin, update = self._loaded_pages.get(PAGE_INDEX['plugins']), self._loaded_pages.get(PAGE_INDEX['updates'])
        data = self._loaded_pages.get(PAGE_INDEX['storage'])
        restart = (plugin is not None and plugin.needs_restart()) or getattr(data, 'target', None) is not None
        self.confirm_button.setText("迁移并重启" if getattr(data, 'target', None) is not None else "重启以应用")
        self.confirm_button.setVisible(restart and self.nav.currentRow() in (PAGE_INDEX['plugins'], PAGE_INDEX['storage']))
        self.confirm_button.setEnabled(not (plugin is not None and plugin.store_page.downloads.jobs)
                                      and not (update is not None and update.jobs))

    def _save(self) -> None:
        if self.auto_save.defer(self._save):
            return
        appearance = self._loaded_pages.get(1)
        if appearance is not None and appearance.parts_editor is not None:
            if not appearance.parts_editor.save_changes():
                self.nav.setCurrentRow(1)
                appearance.scroll.ensureWidgetVisible(appearance.parts_editor.status)
                return
        plugin = self._loaded_pages.get(PAGE_INDEX['plugins'])
        data = self._loaded_pages.get(PAGE_INDEX['storage'])
        if data is not None and not data.prepare():
            self.nav.setCurrentRow(PAGE_INDEX['storage'])
            data.scroll.ensureWidgetVisible(data.status)
            return
        self.restart_requested = (plugin is not None and plugin.needs_restart()) or getattr(data, 'target', None) is not None
        self.accept()

    def done(self, result):
        if self.auto_save.request_close(result):
            self._finish_done(result)

    def _close_for_recording_settings(self, open_settings):
        if self._recording_settings_entry is None:
            self._recording_settings_entry = open_settings
            self.reject()

    def _open_recording_settings_after_close(self, _result):
        open_settings, self._recording_settings_entry = self._recording_settings_entry, None
        if open_settings is not None:
            QTimer.singleShot(0, open_settings)

    def _finish_done(self, result):
        self.auto_save.stop()
        if self._preview_only:
            return super().done(result)
        self.stack.finish_transition()
        if PAGE_INDEX['plugins'] in self._loaded_pages:
            self._loaded_pages[PAGE_INDEX['plugins']].stop()
        if result != QDialog.Accepted and PAGE_INDEX['storage'] in self._loaded_pages:
            self.data_page.cancel_target()
        if PAGE_INDEX['updates'] in self._loaded_pages:
            page = self._loaded_pages[PAGE_INDEX['updates']]
            if self._update_page_factory is None:
                page.stop()
            elif page.parentWidget() is self.stack:
                page.saveRequested.disconnect()
                page.busyChanged.disconnect(self._update_save_button)
                page.releaseChecked.disconnect(self._mark_app_update)
                self.stack.removeWidget(page)
                page.hide()
                page.setParent(self.parentWidget())
        super().done(result)

    def _preview_material(self, values):
        self.set_material({**values, 'settings_card_layout': self.property('settings_card_layout')})

    def _navigate_setting(self, key, section, label):
        self._open_search_result(PAGE_INDEX[key], section, label)

    def _add_setting_links(self, key, page):
        from .settings_navigation import add_setting_links
        add_setting_links(key, page, self.navigationRequested)

    def _open_search_result(self, index, section, label):
        self.nav.setCurrentRow(index)
        self._reveal_search_result(index, section, label)

    def _reveal_search_result(self, index, section, label):
        if self.nav.currentRow() != index:
            return
        from .settings_search import reveal_setting
        if index == PAGE_INDEX['shortcuts']:
            self.shortcut_page.search.clear()
        self.stack.finish_transition()
        page = self.stack.currentWidget()
        if index == PAGE_INDEX['recording'] and section == settings_pages.RECORDING_HISTORY:
            page.show_history(label)
            return
        QTimer.singleShot(0, page, lambda: reveal_setting(page, section, label)
                          if self.nav.currentRow() == index and self.stack.currentWidget() is page else None)

    def _on_page_changed(self, index: int) -> None:
        # The settings worker deselects the hosted page without hiding its Qt stack.
        recording = self._loaded_pages.get(PAGE_INDEX['recording'])
        if index != PAGE_INDEX['recording'] and isinstance(recording, RecordingSettingsPage):
            recording.show_settings(focus=False)
        if index >= 0:
            if index in self._page_factories:
                self._page(index)
            self.stack.show_page(index, animate=bool(QApplication.mouseButtons()))
            self.reset_button.setText("恢复本页默认")
            self.reset_button.hide()
            if index == PAGE_INDEX['plugins'] and not self._preview_only:
                self._mark_plugin_updates(self.plugin_page.store_page.offers)
            elif index == PAGE_INDEX['updates'] and not self._preview_only:
                self._mark_app_update(self.update_page.offer)
            self._update_save_button()

    def _reset_current(self) -> None:
        key = self.PAGES[self.stack.currentIndex()][0]
        page = self.stack.currentWidget()
        if key in ('general', 'playback', 'wall', 'streamer_defaults'):
            self.general_page.reset(key)
        elif hasattr(page, "reset"):
            page.reset()
        else:
            return
        self.auto_save.flush()

    def settings(self) -> dict:
        values = dict(self._initial_settings)
        values.update(self.general_page.values())
        for key in ('appearance', 'danmaku', 'recording', 'notifications', 'tray', 'diagnostics', 'streamer_defaults', 'storage'):
            index = PAGE_INDEX[key]
            if index in self._loaded_pages:
                values.update(self._loaded_pages[index].values())
        plugin = self._loaded_pages.get(PAGE_INDEX['plugins'])
        if plugin is not None and not self._preview_only:
            values.update(plugin.values())
        if PAGE_INDEX['updates'] in self._loaded_pages:
            values.update(self._loaded_pages[PAGE_INDEX['updates']].values())
        values['seen_update_versions'] = dict(self.seen_versions)
        return values

    def shortcuts(self) -> dict:
        shortcuts = self._loaded_pages.get(PAGE_INDEX['shortcuts'])
        return shortcuts.values() if shortcuts is not None else dict(self._initial_shortcuts)

    def enabled_plugins(self):
        if PAGE_INDEX['plugins'] in self._loaded_pages:
            return self._loaded_pages[PAGE_INDEX['plugins']].enabled_plugins()
        enabled = self._plugin_manager.enabled if self._plugin_manager is not None else None
        return None if enabled is None else set(enabled)


from .room_dialogs import (_add_folder_option, _create_folder_for_dialog, AddRoomDialog, FollowImportDialog)
