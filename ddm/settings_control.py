"""Settings entry, page wiring and application; the window owns sessions and state."""
from copy import deepcopy
import os
import sys
import time

from . import config as config_module
from .update_version import update_identity


class SettingsControl:
    def __init__(self, host):
        self.host = host

    def streamer_rooms(self):
        from .streamer_settings_catalog import room_choices
        return room_choices(self.host)

    def request_streamer_quality(self, room_id, reply):
        if getattr(self, '_streamer_catalog', None) is None:
            from .streamer_settings_catalog import StreamerSettingsCatalog
            self._streamer_catalog = StreamerSettingsCatalog(self.host)
        self._streamer_catalog.request(room_id, reply)

    def _request_medals(self, reply):
        def followed_only(medals, error):
            matched = {}
            if not error:
                for room in self.host.sidebar.rooms():
                    rid = str(room.get('room_id'))
                    lit = medals.lighted(rid, room.get('uid'))
                    if lit is not None:
                        matched[rid] = lit
            reply(matched, error)

        self.host.bili_intimacy.request_medals(followed_only)

    def _open_process(self, page):
        requested_at = time.perf_counter()
        host = self.host
        session = getattr(host, '_settings_host', None)
        if session is not None:
            session.sync()
        options = {'streamer_rooms': self.streamer_rooms()}
        if page is not None:
            options['page'] = page
        else:
            options['requested_at'] = requested_at
        host._get_settings_process().open(host.settings, host.shortcuts, host._sc_preview_context(), **options)
        return False

    def sc_preview_context(self):
        host = self.host
        from PySide6.QtCore import QPoint
        def surface(widget, events, presentation):
            cards = [{'message': event.get('message') or event.get('text') or '',
                      'collapsed': presentation.is_collapsed(event)} for event in events]
            return {'size': [max(1, widget.width()), max(1, widget.height())],
                    'cards': cards or [{'message': '', 'collapsed': False}]}

        panel = host.wall.danmaku
        context = {'panel': surface(panel.body.viewport(), panel.super_chats._events,
                                    panel.super_chats.presentation)}
        viewport = panel.body.viewport()
        origin = viewport.mapTo(panel, QPoint())
        context['panel'].update(outer_size=[max(1, panel.width()), max(1, panel.height())],
                                viewport_rect=[origin.x(), origin.y(), viewport.width(), viewport.height()])
        tile = host._fullscreen_tile or host.wall.danmaku_target_tile()
        if tile is not None:
            video = tile.video_danmaku
            context['video'] = surface(video, video.super_chat_overlay.chats,
                                       video.super_chat_overlay.presentation)
        return context

    def replay_guide(self, action):
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self.host, lambda: self.host.open_guide(replay=True, action=action))

    def get_settings_process(self):
        host = self.host
        if getattr(host, "_settings_process", None) is None:
            from .settings_process import SettingsProcess
            host._settings_process = SettingsProcess(host)
            host._settings_process.saved.connect(host._remote_settings_saved)
            from .settings_autosave_apply import handle_request
            host._settings_process.autoSaveRequested.connect(lambda message: handle_request(host, message))
            host._settings_process.hostRequest.connect(host._settings_host_request)
            host._settings_process.closed.connect(host._close_settings_host)
            host._settings_process.guideRequested.connect(self.replay_guide)
            host._settings_process.reopenRequested.connect(host._open_sidebar_settings)
            host._settings_process.occlusionChanged.connect(self._sync_settings_occlusion)
            host._settings_process.failed.connect(lambda message: host._show_notice(
                "独立设置窗口未能启动；点击此通知使用原设置窗口", kind="error", on_click=host.open_settings))
        return host._settings_process

    def _sync_settings_occlusion(self):
        host = self.host
        if host._closing:
            return
        for tile in host.wall.tiles:
            tile.bottom.sync_windowed_visibility()
            tile.controls.sync_windowed_visibility()
        if host.wall._quick_danmaku_layer is not None:
            host.wall._quick_danmaku_layer.show()

    def remote_settings_saved(self, changes):
        host = self.host
        if getattr(host, '_closing', False) or not any(changes.values()):
            return
        from types import SimpleNamespace
        dialog = SimpleNamespace(
            settings=lambda: changes.get("settings", {}),
            shortcuts=lambda: {**host.shortcuts, **changes.get("shortcuts", {})},
            enabled_plugins=lambda: host.plugins.enabled,
            _loaded_pages={}, restart_requested=False)
        before = (None if host.plugins.enabled is None else set(host.plugins.enabled),
                  dict(host.plugins._platform_owner), set(host.plugins._removed))
        host._apply_settings_dialog(dialog, before)

    def settings_host_request(self, message):
        host = self.host
        if getattr(host, '_closing', False):
            return
        if message['kind'] == 'viewing-medals':
            client = host._settings_process
            token = message.get('token')
            if isinstance(token, str) and token:
                def send_medals(medals, error):
                    if client.visible and not client.closing:
                        client._send({'kind': 'viewing-medals-result', 'token': token,
                                      'medals': medals, 'error': error})
                self._request_medals(send_medals)
            return
        if message['kind'] == 'streamer-quality':
            room_id, token = message.get('room_id'), message.get('token')
            client = host._settings_process
            if isinstance(room_id, str) and room_id and isinstance(token, str):
                def reply(options, error):
                    if client.visible and not client.closing:
                        client._send({'kind': 'streamer-quality-result', 'room_id': room_id,
                                      'token': token, 'options': options, 'error': error})
                self.request_streamer_quality(room_id, reply)
            return
        session = getattr(host, '_settings_host', None)
        if session is None:
            if message['kind'] not in ('host-page', 'host-general'):
                return
            from .settings_host import SettingsHost
            session = host._settings_host = SettingsHost(host, host._settings_process, message)
        session.handle(message)

    def close_settings_host(self):
        host = self.host
        session = getattr(host, '_settings_host', None)
        if session is not None:
            host._settings_host = None
            session.close()

    def get_update_page(self, settings):
        host = self.host
        if getattr(host, '_app_update_page', None) is None:
            from .online_ui import AppUpdatePage
            host._app_update_page = AppUpdatePage(settings, host)
            host._app_update_page.releaseChecked.connect(host._set_app_update)
            host._app_update_page.transferChanged.connect(host.app_updates.app_transfer_changed)
        page = host._app_update_page
        page.auto.setChecked(bool(settings.get('auto_update', False)))
        return page

    def create_settings_dialog(self, settings=None, shortcuts=None, *, dialog_class, hosted=False):
        host = self.host
        SettingsDialog = dialog_class
        seen = dict(host.settings.get('seen_update_entry_versions') or {})
        if host._available_update:
            seen['app'] = update_identity(host._available_update)
        seen.update({offer['id']: offer['version'] for offer in host._plugin_update_offers})
        if seen != (host.settings.get('seen_update_entry_versions') or {}):
            host.settings['seen_update_entry_versions'] = seen
            host._mark_updates()
            config_module.save(host.current_state())
        dialog = SettingsDialog(host.settings if settings is None else settings,
                                host.shortcuts if shortcuts is None else shortcuts, host,
                                plugin_manager=host.plugins, update_page_factory=host._get_update_page,
                                streamer_rooms=self.streamer_rooms(),
                                **({'hosted': True} if hosted else {}))
        from .settings_process import host_layout_context
        dialog.set_host_layout(**host_layout_context(host))
        if not hosted:
            from .settings_process import guide_progress
            dialog.guide_progress = guide_progress(host)
            dialog.guide_offer = host._available_update
            dialog.navigation.add_guide_entry(dialog)
            dialog.finished.connect(lambda: self.replay_guide(dialog.property('guideRequested'))
                                    if dialog.property('guideRequested') else None)

        def page_created(index, widget):
            key = dialog.PAGES[index][0]
            if key == 'danmaku':
                widget.sync_blocking(host.settings)
                widget.super_chat_placement.set_preview_context(host._sc_preview_context())
            elif key == 'plugins':
                widget.store_page.set_downloads(host.app_updates.plugin_downloads())
                widget.store_page.offersChanged.connect(host._set_plugin_updates)
                if host._plugin_catalog_offers:
                    widget.store_page._catalog_ready(host._plugin_catalog_offers)
            elif key == 'updates':
                if (host._available_update and not (widget.jobs or widget.plan_path)
                        and (not widget._checked or not widget.offer
                             or update_identity(widget.offer) != update_identity(host._available_update))):
                    widget._release_ready(host._available_update)
                    widget._busy(False)
        dialog.pageCreated.connect(page_created)
        def request_streamer_quality(room_id, token):
            from shiboken6 import isValid

            def reply(options, error):
                if isValid(dialog):
                    dialog.receive_streamer_quality(room_id, token, options, error)

            self.request_streamer_quality(room_id, reply)

        def request_medals(token):
            from shiboken6 import isValid

            def reply(medals, error):
                if isValid(dialog):
                    dialog.medalsReady.emit(token, medals, error)

            self._request_medals(reply)

        def remember_updates(versions):
            host._remember_updates(versions)
            # The host handles read marks immediately. Keep unrelated edits pending.
            if host.settings.get('seen_update_versions') == versions:
                dialog.auto_save.adopt('settings', {'seen_update_versions': versions})

        dialog.medalsRequested.connect(request_medals)
        dialog.streamerQualityRequested.connect(request_streamer_quality)
        dialog.updatesViewed.connect(remember_updates)
        dialog.appearanceChanged.connect(host.set_appearance)
        dialog._mark_update_page('plugins', any(dialog.seen_versions.get(offer['id']) != offer['version']
                                                for offer in host._plugin_update_offers))
        dialog._mark_update_page('updates', bool(host._available_update and
                                                dialog.seen_versions.get('app') != update_identity(host._available_update)))
        from .settings_autosave_apply import bind_dialog
        bind_dialog(host, dialog)
        return dialog

    def open_settings(self, page: str | None, *, dialog_class, prefer_process=False) -> bool:
        """Route all settings requests through the active local or isolated window."""
        host = self.host
        if host._closing:
            return False
        dialog = getattr(host, '_local_settings_dialog', None)
        if dialog is not None:
            from .settings_process import _activate_dialog
            self._select_page(dialog, page)
            _activate_dialog(dialog)
            return False
        client = getattr(host, '_settings_process', None)
        if client is not None and client.focus(page):
            return False
        if os.environ.get('DDM_SETTINGS_PROCESS') == '1' and (prefer_process or page in ('updates', 'streamer_defaults')):
            return self._open_process(page)
        started = time.perf_counter()
        plugins_before = (None if host.plugins.enabled is None else set(host.plugins.enabled),
                          dict(host.plugins._platform_owner), set(host.plugins._removed))
        dialog = host._create_settings_dialog()
        host._local_settings_dialog = dialog
        dialog.occlusionChanged.connect(self._sync_settings_occlusion)
        try:
            print(f"[设置耗时] 准备窗口 {(time.perf_counter() - started) * 1000:.1f}ms", file=sys.stderr, flush=True)
            self._select_page(dialog, page or 'general')
            if prefer_process and page is None:
                from .settings_genie import SettingsGenie, button_center
                SettingsGenie.attach(dialog, button_center(host))
            if dialog.exec() != dialog_class.Accepted:
                return False
            host._local_settings_dialog = None
            return host._apply_settings_dialog(dialog, plugins_before)
        finally:
            if host._local_settings_dialog is dialog:
                host._local_settings_dialog = None
            self._sync_settings_occlusion()
            dialog.deleteLater()

    @staticmethod
    def _select_page(dialog, page):
        from .settings_pages import select_recording_history
        if select_recording_history(dialog, page):
            return
        index = dialog.PAGE_INDEX.get('plugins' if page == 'plugins_category' else page)
        if index is not None:
            dialog.nav.setCurrentRow(index)
        if page == 'plugins':
            dialog.plugin_page.tabs.setCurrentIndex(1)

    def apply_plugin_selection(self, enabled_plugins):
        from .settings_performance import measure

        host = self.host
        manager = host.plugins
        before = manager.enabled
        after = None if enabled_plugins is None else set(enabled_plugins)
        manager.enabled = after

        def eligibility_changed(owner):
            return (before is None or owner in before) != (after is None or owner in after)

        if any(plugin.skin is not None and eligibility_changed(plugin.context.name)
               for plugin in manager.plugins):
            measure('SettingsControl.plugin_selection_skin', host.refresh_skin)
        if any(eligibility_changed(owner) for owner in manager._platform_owner.values()):
            measure('SettingsControl.plugin_selection_rooms', host._sync_platform_rooms)
        host.state['settings'] = dict(host.settings)
        state = measure('SettingsControl.plugin_selection_state', host.current_state)
        measure('SettingsControl.plugin_selection_save', config_module.save, state, raise_errors=True)

    def apply_settings_dialog(self, dialog, plugins_before, *, dialog_class):
        host = self.host
        SettingsDialog = dialog_class
        saved_at = time.perf_counter()
        appearance_before = {key: deepcopy(value) for key, value in host.settings.items()
                             if key.startswith('skin_') or key == 'appearance_mode'}
        codecs_before = {tile: host._codec_settings(tile) for tile in host.wall.tiles}
        from . import app_icon
        updated_settings = dict(dialog.settings())
        access = getattr(host.plugins, 'recording_settings_access', None)
        if access is not None and access.managed:
            from .recording_preferences import RECORDING_DEFAULTS
            updated_settings = {key: value for key, value in updated_settings.items() if key not in RECORDING_DEFAULTS}
        if 'app_icon_style' in updated_settings:
            updated_settings['app_icon_style'] = app_icon.normalize_style(updated_settings['app_icon_style'])
        changed_keys = {key for key, value in updated_settings.items() if host.settings.get(key) != value}
        from .settings_material import DEFAULTS as MATERIAL_DEFAULTS, set_segment_motion
        from .appearance_preferences import DEFAULTS as APPEARANCE_DEFAULTS
        windowed_bar_settings = {'windowed_transparent_controls', 'windowed_auto_hide_controls'}
        presentation_only = bool(changed_keys) and changed_keys <= (
            MATERIAL_DEFAULTS.keys() | APPEARANCE_DEFAULTS.keys() | config_module.FLOAT_GLASS_KEYS
            | windowed_bar_settings | {'bili_activity_alerts', 'notice_banner_enabled', 'tray_context_menu', 'input_context_menu',
                                       'settings_wheel_speed', 'wall_seamless', 'wall_outer_seamless',
                                       'app_icon_style', 'feature_marks',
                                       'inherit_custom_grid_layout', 'fullscreen_close_action',
                                       'free_layout_zoom_keep_ratio', 'pane_danmaku_follows_room',
                                       'keep_screen_awake', 'show_custom_grid_drag_dashes', 'video_fit',
                                       'in_tile_replacement', 'follow_dropped_room',
                                       'screenshot_clipboard', 'screenshot_save_file',
                                       'bili_auto_wear_medal', 'bili_viewing_stop_at_limit', 'bili_viewing_priority',
                                       'bili_viewing_order', 'bili_viewing_strategy'})
        host.settings.update(updated_settings)
        if 'feature_marks' in changed_keys and hasattr(host, 'feature_marks'):
            host.feature_marks.load(updated_settings['feature_marks'])
        if changed_keys & {'pane_danmaku_follows_room', 'bili_activity_alerts'}:
            host.sync_danmaku()
        if changed_keys & {'bili_viewing_report', 'bili_viewing_scope'}:
            host.bili_viewing.configure(host.settings['bili_viewing_report'], host.settings['bili_viewing_scope'])
        if 'bili_viewing_report' in changed_keys:
            host.bili_intimacy.configure(host.settings['bili_viewing_report'])
        if 'keep_screen_awake' in changed_keys:
            host.screen_awake.set_enabled(host.settings['keep_screen_awake'])
        if 'bili_live_catchup' in changed_keys:
            host.stream_playback.apply_live_catchup_default()
        if 'video_fit' in changed_keys:
            host.stream_playback.apply_video_fit_setting()
        if 'fullscreen_close_action' in changed_keys and host._fullscreen_tile is not None:
            host._fullscreen_tile.controls_control.sync_close_button_tooltip()
        if changed_keys & config_module.FLOAT_GLASS_KEYS:
            for window in host.wall.pane_danmaku.floating_windows():
                window.set_material(host.settings)
        if changed_keys & {'wall_seamless', 'wall_outer_seamless'}:
            host.wall.set_seamless(host.settings['wall_seamless'], outer=host.settings['wall_outer_seamless'])
        elif changed_keys & windowed_bar_settings:
            for tile in host.wall.tiles:
                tile._layout_areas()
        if 'settings_segment_motion' in changed_keys:
            set_segment_motion(host, host.settings['settings_segment_motion'])
        if changed_keys & {"settings_glass_enabled", "settings_glass_opacity", "settings_no_shadows"}:
            from .notice_dialog import NoticeDialog
            announcement = getattr(getattr(host, 'notice_control', None), 'official_announcement', None)
            if announcement and announcement.reader:
                announcement.reader.set_material(host.settings)
            for notice in host.findChildren(NoticeDialog):
                notice.set_material(host.settings)
        from . import theme
        if theme.configure_appearance(host.settings):
            theme.apply(host.settings['appearance_mode'])
        playback_material = {'settings_glass_enabled', 'settings_glass_opacity'}
        if changed_keys & playback_material:
            from .playback_material import refresh_plugin_popups, sync_controls
            for tile in host.wall.tiles:
                sync_controls(tile, host.settings)
            refresh_plugin_popups(host)
        if changed_keys & (playback_material | {'settings_no_shadows'}):
            for stream_info in getattr(host, '_stream_info_dialogs', {}).values():
                stream_info.set_material(host.settings)
        from .native_diagnostics import set_dump_enabled
        set_dump_enabled(host.settings.get("native_crash_dump", False))
        from .notification_center import NoticeRow
        from .online_ui import ResultNotice
        for notice in [*host.findChildren(NoticeRow), *host.findChildren(ResultNotice)]:
            if 'notice_banner_enabled' in changed_keys:
                from .room_artwork import style_room_notice
                style_room_notice(notice, notice.artwork)
            else:
                notice.update()
        for codec_dialog in host._codec_dialogs.values():
            codec_dialog.controls.set_defaults(config_module.codec_settings(host.settings))
        if 'auto_update' in changed_keys:
            host.app_updates.sync_app_check_setting()
        if not host.settings.get("auto_update", False):
            update_page = getattr(host, '_app_update_page', None)
            downloads = getattr(host, '_plugin_downloads', None)
            if (host._update_notice is not None and not
                    ((update_page and update_page.download_state) or (downloads and downloads.states))):
                host._update_notice.dismiss()
        host._sync_fullscreen_audio()
        host.shortcuts = dialog.shortcuts()
        host._refresh_shortcuts()
        enabled_plugins = dialog.enabled_plugins()
        host.plugins.enabled = None if enabled_plugins is None else set(enabled_plugins)
        plugins_changed = (host.plugins.enabled, host.plugins._platform_owner, host.plugins._removed) != plugins_before
        appearance_after = {key: value for key, value in host.settings.items()
                            if key.startswith('skin_') or key == 'appearance_mode'}
        if appearance_after != appearance_before or plugins_changed:
            host.refresh_skin()
        print(f"[设置耗时] 应用控件和外观 {(time.perf_counter() - saved_at) * 1000:.1f}ms", file=sys.stderr, flush=True)
        if plugins_changed:
            host._sync_platform_rooms()
        host.state["settings"] = dict(host.settings)
        host.state.setdefault("ui", {})["shortcuts"] = dict(host.shortcuts)
        host._poll_timer.setInterval(host.poll_interval_ms())
        for player in host.players.values():
            player.freeze_watch = bool(host.settings.get("freeze_watch", True))
            player.set_volume_normalization(bool(host.settings.get("volume_normalization", False)), host.settings.get('volume_normalization_curve'))
        for tile in host.wall.tiles:
            if host._tile_codecs_changed(tile, codecs_before.get(tile, {})):
                host._restart_codec_tile(tile)
        if getattr(dialog, 'auto_saving', False) is True:
            config_module.save(host.current_state(), raise_errors=True)
        else:
            config_module.save(host.current_state())
        if 'app_icon_style' in updated_settings:
            style = host.settings['app_icon_style']
            app_icon.apply_icon(style, host)
            process = getattr(host, '_settings_process', None)
            if process is not None:
                process.push_settings({'app_icon_style': style})
        # 两个总开关改完要立刻生效：录制开关还可能停掉正在录的会话
        host._sync_recording_switch()
        host._sync_replay_scope()
        if not presentation_only or plugins_changed:
            host.apply_danmaku_settings()
        host.apply_preview_settings()
        if changed_keys and hasattr(host.plugins, 'settings_changed'):
            host.plugins.settings_changed(changed_keys)
        print(f"[设置耗时] 保存并应用全部设置 {(time.perf_counter() - saved_at) * 1000:.1f}ms", file=sys.stderr, flush=True)
        print(f"[设置] {host.settings} 快捷键 {host.shortcuts}", file=sys.stderr, flush=True)
        update_page = dialog._loaded_pages.get(SettingsDialog.PAGE_INDEX['updates'])
        if getattr(update_page, "install_requested", False):
            host._update_plan = dialog.update_page.plan_path
            host.close()
        elif getattr(dialog, "restart_requested", False):
            host._restart_requested = True
            host.close()
        return True

    def set_appearance(self, mode: str) -> None:
        from PySide6.QtCore import QPoint
        from . import theme
        host = self.host
        host.settings["appearance_mode"] = theme.normalize_mode(mode)
        source = host.sender()
        page = getattr(source, 'appearance_page', None)
        if page is not None:
            if hasattr(host, '_theme_transition'):
                host._theme_transition.finish()
            theme.apply(host.settings["appearance_mode"])
        else:
            from .theme_transition import ThemeTransition
            if not hasattr(host, '_theme_transition'):
                host._theme_transition = ThemeTransition(host)
            button = host.sidebar.appearance_button
            host._theme_transition.change(host.settings["appearance_mode"], button.mapToGlobal(QPoint()))
        host._save_timer.start()

    def sidebar_card_mode_changed(self, enabled):
        host = self.host
        host.settings['sidebar_card_mode'] = enabled
        host.settings['sidebar_auto_compact'] = False
        host._save_timer.start()

    def set_skin(self, values):
        from .settings_performance import measure

        host = self.host
        active = host.plugins.active_skin()
        if active is not None and active['version'] == 1:
            host.refresh_skin()
            return
        host.settings.update(values)
        measure('skin.refresh', host.refresh_skin)
        state = measure('skin.collect_state', host.current_state)
        measure('skin.save', config_module.save, state)

    def set_skin_parts(self, values):
        host = self.host
        from .skin_parts import validate_parts
        from pathlib import Path
        validate_parts(values, Path(config_module.data_root()) / 'utils' / 'skins')
        host.settings['skin_parts'] = deepcopy(values)
        host.refresh_skin()
        config_module.save(host.current_state())

    def apply_preview_settings(self) -> None:
        """关注列表样式与悬停预览开关。"""
        host = self.host
        before = host.sidebar.card_mode
        host.sidebar.set_folder_collapse_mode(host.settings.get('folder_collapse_mode', 'all'))
        host.sidebar.show_platform_logos = bool(host.settings.get("sidebar_platform_logos", True))
        host.sidebar.show_bilibili_logo = bool(host.settings.get("sidebar_bilibili_logo", True))
        host.sidebar._sync_count()
        host.sidebar.set_compact_background(
            bool(host.settings.get("sidebar_compact_background", True)))
        host.sidebar.set_compact_policy(
            bool(host.settings.get("sidebar_card_mode", True)),
            bool(host.settings.get("sidebar_auto_compact", True)),
            int(host.settings.get("sidebar_compact_threshold", 18)),
        )
        if host.sidebar.card_mode != before:
            host.hover_preview.stop()
        host.hover_preview.enabled = bool(host.settings.get("preview_on_hover", True))
        if not host.hover_preview.enabled:
            host.hover_preview.stop()
