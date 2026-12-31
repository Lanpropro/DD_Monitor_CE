"""Shared room subscriptions and worker retirement; MainWindow owns Qt lifetimes."""
import sys
import time
from html import escape

from PySide6.QtCore import QObject, QTimer

from . import danmaku_focus
from .danmaku_filter import event_blocked, platform_name, text_blocked
from . import bili
from .danmaku import DanmakuClient, DanmakuEvents
from . import config as config_module
from . import plugins as plugin_api
from .danmaku_sources import is_live_danmaku_source
from .danmaku_history import RoomHistory
from .recording_session import _Session
from .super_chat_model import SuperChatStore, sc_duration_overrides


_VIDEO_SLIDERS = {
    'video_danmaku_area', 'video_danmaku_size', 'video_danmaku_speed',
    'video_danmaku_opacity', 'video_danmaku_outline_width',
}


class DanmakuLifecycle:
    def __init__(self, host):
        self.host = host
        self._bili_events = DanmakuEvents(host) if isinstance(host, QObject) else None
        self.recording_rooms = set()
        self.watching = set()
        self.alerts_only = set()
        self.activities = {}
        self._dismissed = {}
        self._shown_own_ids = {}
        self._entry_history = {}

    def capture_changed(self) -> None:
        rooms = {session.room_id for session in self.host.recorder.sessions.values()
                 if (getattr(session, 'wants_danmaku', False) or type(session) is _Session and session.wants_xml)
                 and session.recording and not session.stopping
                 and is_live_danmaku_source(session.room)}
        if rooms != self.recording_rooms:
            self.recording_rooms = rooms
            self.sync_danmaku()

    def panels(self, *, rendered=False):
        panes = self.host.wall.pane_danmaku
        yield from panes.rendered() if rendered else panes.all_panels()
        pip = getattr(self.host, 'picture_in_picture', None)
        yield from getattr(pip, 'danmaku_panels', {}).values()

    def _video_tiles(self):
        pip = getattr(self.host, 'picture_in_picture', None)
        return (*self.host.wall.tiles, *getattr(pip, 'moved_tiles', ()))

    def _watch_tiles(self):
        pip = getattr(self.host, 'picture_in_picture', None)
        return (*self.host.wall.tiles, *getattr(pip, 'parallel_tiles', ()))

    @staticmethod
    def _watching_live(tile):
        view = getattr(tile, '_replay_view', None)
        return (is_live_danmaku_source(tile.room) and str(tile.room['room_id']).isdigit()
                and tile._player_active and tile.isVisible() and not getattr(view, 'in_history', False))

    def _watching(self):
        if self.host.settings.get('bili_activity_alerts') is not True:
            return set()
        return {str(t.room['room_id']) for t in self._watch_tiles() if self._watching_live(t)}

    def _room_event(self, rid, event):
        if event['cmd'] in ('CUT_OFF', 'ROOM_LOCK'):
            if any(str(t.room.get('room_id')) == rid and self._watching_live(t) for t in self._watch_tiles()):
                self.host.room_status.check_interruption(rid, event['cmd'])
            return
        if rid not in self.watching or rid not in self._watching():
            return
        entries = self.activities.setdefault(rid, {})
        key = event['key']
        # Keep a short tombstone so a late entry snapshot cannot revive a draw.
        if not event['until']:
            entries[key] = ('', int(time.time()) + 30, 0)
        elif key not in entries and (rid, key) not in self._dismissed:
            entries[key] = (event['label'], event['until'], time.monotonic())
        self._show_activities()

    def _dismiss_activity(self, rid, key):
        entries = self.activities.get(rid, {})
        if key in entries:
            self._dismissed[rid, key] = entries.pop(key)[1]
            self._show_activities()

    def _show_activities(self):
        now = int(time.time())
        visible = {}
        for rid, entries in list(self.activities.items()):
            if rid not in self.watching:
                del self.activities[rid]
                continue
            groups = {}
            for key, (label, until, started) in list(entries.items()):
                if until <= now:
                    del entries[key]
                elif label:
                    group = key[0]
                    if group not in groups or until < groups[group][0]:
                        groups[group] = (until, label, key, started)
            visible[rid] = [(label, '%02d:%02d' % divmod(until - now, 60), key, started)
                            for _, (until, label, key, started) in sorted(groups.items())]
            if not entries:
                del self.activities[rid]
        for tile in self._watch_tiles():
            items = visible.get(str(tile.room.get('room_id')))
            badge = getattr(tile, 'activity_badge', None)
            if items and self._watching_live(tile):
                if badge is None:
                    from .bili_activity_badge import ActivityBadge
                    tile.activity_badge = badge = ActivityBadge(tile)
                    badge.dismissed.connect(self._dismiss_activity)
                badge.display(items)
            elif badge is not None and badge.items:
                badge.display([])

    def sync_danmaku(self) -> None:
        """弹幕格与每路画面按需订阅；同房间共用连接，隐藏的画面不另开连接。"""
        host = self.host
        if host._closing or not getattr(host, "plugins", None):
            return                     # 插件装载完成后 _sync_platform_rooms 会再次同步
        wall = host.wall
        panes = wall.pane_danmaku
        if panes.sources.refresh():
            wall._sync_danmaku_controls()
        if wall.has_danmaku and not wall.free_page and wall.fullscreen_tile is None and wall.picture_in_picture_tiles is None:
            widgets = panes.arrange(panes.rectangles, wall._preset_widgets())
            wall._sync_pane_borders(widgets, panes.dividers)
        wall.sync_sc_placement()
        targets = {}
        wall_panels = panes.rendered()
        for panel in wall_panels:
            # Shared PiP hides wall widgets temporarily, without unlinking their rooms.
            if wall.has_danmaku or wall.picture_in_picture_tiles is not None or panel in panes.floating:
                tile = panes.target(panel)
                targets[panel] = tile.room if tile is not None else {}
        pip = getattr(host, 'picture_in_picture', None)
        pip_targets = pip.danmaku_targets() if getattr(pip, 'danmaku_panels', None) else {}
        targets.update(pip_targets)
        wanted = {str(tile.room['room_id']) for tile in self._video_tiles()
                  if (tile.isVisible() or tile.property('pictureInPictureIndependent'))
                  and (tile.danmaku_button.isChecked() or
                      (wall.has_danmaku or panes.floating) and host.settings.get('super_chat_enabled', True))
                  and is_live_danmaku_source(tile.room) and (tile.room.get('live') or tile._player_active)}
        wanted.update(str(room['room_id']) for room in targets.values() if room.get('room_id'))
        mixed = {}
        send_target_removed = False
        for panel in panes.all_panels():
            picker = panel.source_picker
            room = targets.get(panel)
            if room is None:
                # Hidden members of a merged pane lose unavailable sources along with the leader.
                if picker.mix.selected and panel in panes.panels.values():
                    picker.mix.retain_available(picker.available_rooms())
                picker.mix.active = ()
                continue
            room_id = str(room.get('room_id') or '')
            if picker.mix.selected:
                extra = picker.mix.extras(picker.available_rooms(), room_id)
                if extra:
                    mixed[panel] = extra
                    wanted.update(extra)
            else:
                picker.mix.active = ()
            if picker.mix.send_room_id and picker.mix.send_room_id not in (room_id, *picker.mix.active):
                picker.mix.send_room_id = ''
                send_target_removed = True
        # A deselected secondary source may still own a hidden floating draft.
        if send_target_removed or panes.floating:
            wall._sync_danmaku_controls()
        wanted.update(self.recording_rooms)
        feed = getattr(host.plugins, '_room_feed', None)
        if feed is not None:
            wanted.update(feed.wanted())
        replay = getattr(host, 'wall_replay', None)
        if replay is not None:
            wanted.update(replay.chat_rooms())
        primary = str(targets.get(wall.danmaku, {}).get('room_id') or '')
        if primary != host._danmaku_room:
            host._danmaku, host._danmaku_room = None, ''
        for panel in self.panels():
            room = targets.get(panel, {})
            room_id = str(room.get('room_id') or '')
            previous = getattr(panel, '_linked_room_id', '')
            panel._linked_room_id = room_id
            panel.super_chat_drawer.set_room(room_id)
            source_name = room.get('uname') if panel in pip_targets else None
            extra = mixed.get(panel, ())
            panel.focus_drawer.set_sources((room_id, *extra))
            picker = getattr(panel, 'source_picker', None)
            preserve_history = (previous != room_id and room_id and picker is not None
                                and {room_id, *extra} <= picker.mix.rooms.keys())
            title = (f'弹幕 · {len(extra) + bool(room_id)} 路' if extra else
                     f'弹幕 · {source_name}' if source_name else '弹幕')
            panel.title.setText(title)
            if panel in pip_targets:
                panel.title.setToolTip(title)
            if not room_id:
                if extra:
                    if not panel._has_content:
                        panel.set_placeholder('正在连接混合弹幕…')
                    continue
                if previous or not panel._has_content:
                    panel.set_placeholder('没有可用的弹幕来源' if panel in pip_targets
                                          else '点击上方头像选择关联画面')
                panel.set_status('未关联')
                continue
            if previous != room_id:
                if preserve_history:
                    panel.set_super_chats([])
                else:
                    panel.set_placeholder(f"正在连接 {escape(str(room.get('uname') or room_id))} 的弹幕…")
                    if panel in pip_targets:
                        # Seed once per room change. Entry snapshots are delivered separately.
                        source = next((p for p in wall_panels if p._linked_room_id == room_id), None)
                        if source is not None:
                            panel.add_events(row for row in source._blocks
                                             if row['room_id'] == room_id and not row.get('history'))
            if panel is wall.danmaku:
                if host._danmaku is None:
                    if preserve_history:
                        host._ensure_danmaku_client(room_id, for_panel=True)
                    else:
                        host.start_danmaku(room_id, room.get('uname', ''))
                client = host._danmaku
            else:
                client = host._ensure_danmaku_client(room_id)
            panel.set_status(host._danmaku_status.get(room_id, '连接中…') if client is not None else '暂不支持')
            if client is None and not extra:
                panel.set_placeholder('此平台弹幕尚未接入，直播画面可正常播放')
            host._publish_super_chats(room_id)
        wall.pane_danmaku.refresh_sources()
        watching = self._watching()
        entered = watching - self.watching
        self.watching = watching
        resumed = self.alerts_only & wanted
        self.alerts_only = watching - wanted
        for rid in resumed | self.alerts_only:
            client = host._danmaku_clients.get(rid)
            if isinstance(client, DanmakuClient):
                client.alerts_only = rid in self.alerts_only
                if rid in resumed:
                    host._load_super_chat_snapshot(rid, client)
        wanted.update(watching)
        for unused in set(host._danmaku_clients) - wanted:
            host._stop_danmaku_client(unused)
        for room_id in wanted - set(host._danmaku_clients):
            host._ensure_danmaku_client(room_id)
        for rid in entered:
            client = host._danmaku_clients.get(rid)
            if isinstance(client, DanmakuClient) and host._danmaku_status.get(rid) == '已连接':
                client.load_activities()
        if self.activities:
            self._show_activities()
        for panel, extra in mixed.items():
            self._set_mixed_status(panel, extra)
        self._sync_entry_history(targets)
        if self._sc_history_requires_open_drawer():
            self._expire_super_chat_stores()

    def _sync_entry_history(self, panels):
        host = self.host
        rooms = {}
        if host.settings.get('bili_danmaku_history_enabled', True) is True:
            for panel in panels:
                picker = getattr(panel, 'source_picker', None)
                extra = picker.mix.active if picker is not None else ()
                for rid in (getattr(panel, '_linked_room_id', ''), *extra):
                    if rid and rid.isdigit() and isinstance(host._danmaku_clients.get(rid), DanmakuClient):
                        rooms.setdefault(rid, []).append(panel)
        for rid in self._entry_history.keys() - rooms.keys():
            self._entry_history.pop(rid).retire()
        for rid, listeners in rooms.items():
            if rid in self._entry_history:
                self._entry_history[rid].subscribe(listeners)
            else:
                snapshot = self._entry_history[rid] = RoomHistory(rid, host)
                snapshot.subscribe(listeners)
                snapshot.start()

    def start_danmaku(self, room_id: str, uname: str = "") -> None:
        host = self.host
        panel = host.wall.danmaku
        panel.set_placeholder(f"正在连接 {uname or room_id} 的弹幕…")
        panel.set_status(host._danmaku_status.get(str(room_id), "连接中…"))
        client = host._ensure_danmaku_client(str(room_id), for_panel=True)
        if client is None:
            panel.set_placeholder("此平台弹幕尚未接入，直播画面可正常播放")
            panel.set_status("暂不支持")
        else:
            host._publish_super_chats(str(room_id))

    def _ensure_danmaku_client(self, room_id: str, client_type, *, for_panel: bool = False):
        host = self.host
        client = host._danmaku_clients.get(room_id)
        new = client is None
        if new:
            builtin = room_id.isdigit() and client_type is DanmakuClient and self._bili_events is not None
            if builtin:
                client = client_type(room_id, host, events=self._bili_events)
            elif room_id.isdigit():
                client = client_type(room_id, host)
            else:
                platform = host.plugins.platform_for(room_id)
                client = platform.danmaku_client(room_id, host) if platform is not None else None
            if client is None:
                for tile in self._video_tiles():
                    if str(tile.room.get("room_id") or "") == room_id:
                        tile.danmaku_button.setToolTip("此平台弹幕尚未接入")
                return None
            host._danmaku_clients[room_id] = client
            if builtin:
                client.alerts_only = room_id in self.alerts_only
            if room_id.isdigit() and room_id not in self.alerts_only:
                QTimer.singleShot(0, lambda rid=room_id, source=client:
                                  host._load_super_chat_snapshot(rid, source))
            if not builtin:
                client.message.connect(
                    lambda event, source=client: host._on_danmaku_message(source, event))
                echo = getattr(client, "local_echo", None)
                if echo is not None:
                    self._shown_own_ids[room_id] = {}
                    echo.connect(lambda event, source=client: self.on_danmaku_message(source, event, local_echo=True))
                client.status.connect(
                    lambda text, source=client: host._on_danmaku_status(source, text))
                client.finished.connect(
                    lambda rid=room_id, source=client: host._on_danmaku_finished(rid, source))
                client.finished.connect(client.deleteLater)
        if for_panel:
            host._danmaku, host._danmaku_room = client, room_id
        if new:
            client.start()
            print(f"[弹幕] 开始接收房间 {room_id}", file=sys.stderr, flush=True)
        return client

    def _load_super_chat_snapshot(self, room_id: str, client=None, *, snapshot_type) -> None:
        host = self.host
        if host._danmaku_clients.get(room_id) is None:
            return
        if client is not None and host._danmaku_clients.get(room_id) is not client:
            return                      # 排队期间已换台，别为旧房间发请求
        running = host._super_chat_snapshots.get(room_id)
        if running is not None and running.isRunning():
            return
        loader = snapshot_type(room_id, host)
        loader.loaded.connect(lambda rid, events, source=loader:
                              host._on_super_chat_snapshot(rid, events, source=source))
        loader.finished.connect(lambda rid=room_id, source=loader:
                                host._on_super_chat_snapshot_finished(rid, source))
        loader.finished.connect(loader.deleteLater)
        host._super_chat_snapshots[room_id] = loader
        loader.start()

    def _on_super_chat_snapshot(self, room_id: str, events: list, *, source=None) -> None:
        host = self.host
        if host._closing or room_id in self.alerts_only or host._danmaku_clients.get(room_id) is None:
            return
        if source is not None and host._super_chat_snapshots.get(room_id) is not source:
            return
        store = self._super_chat_store(room_id)
        archive_expired = not self._sc_history_requires_open_drawer()
        for event in events:
            if not event_blocked(event, room_id, host.settings):
                store.upsert(event, archive_expired=archive_expired)
        host._publish_super_chats(room_id)

    def _on_super_chat_snapshot_finished(self, room_id: str, source) -> None:
        host = self.host
        if host._super_chat_snapshots.get(room_id) is source:
            host._super_chat_snapshots.pop(room_id, None)
        if source in host._super_chat_retired:
            host._super_chat_retired.remove(source)

    def _on_danmaku_finished(self, room_id: str, source) -> None:
        host = self.host
        if source in host._danmaku_retired:
            host._danmaku_retired.remove(source)
        if host._danmaku_clients.get(room_id) is source:
            host._danmaku_clients.pop(room_id)
            self._shown_own_ids.pop(room_id, None)
            if host._danmaku is source:
                host._danmaku, host._danmaku_room = None, ""
            feed = getattr(getattr(host, 'plugins', None), '_room_feed', None)
            if feed is not None and room_id in feed.wanted() and not host._closing:
                host._danmaku_status[room_id] = '等待重连'
                host.plugins.emit(plugin_api.EVENT_DANMAKU_STATUS, room_id=room_id, status='等待重连')
                QTimer.singleShot(5000, host, host.sync_danmaku)

    def stop_danmaku(self) -> None:
        host = self.host
        self._sync_entry_history(())
        host._danmaku, host._danmaku_room = None, ""
        for room_id in list(host._danmaku_clients):
            host._stop_danmaku_client(room_id)
        for tile in self._video_tiles():
            tile.video_danmaku.clear()

    def _stop_danmaku_client(self, room_id: str) -> None:
        host = self.host
        client = host._danmaku_clients.pop(room_id)
        self._shown_own_ids.pop(room_id, None)
        host._danmaku_status.pop(room_id, None)
        store = host._super_chats.get(room_id)
        if store is not None and not (store.items or store.history):
            host._super_chats.pop(room_id)
        host._publish_super_chats(room_id)
        loader = host._super_chat_snapshots.pop(room_id, None)
        if loader is not None:
            loader.requestInterruption()
            host._super_chat_retired.append(loader)
        client.stop()
        try:
            if client.isRunning():
                # 取消取服务器信息时可能仍在等待 HTTP；换布局不阻塞，退出统一等待。
                host._danmaku_retired.append(client)
        except RuntimeError:
            pass

    def connect_danmaku_panel(self, panel):
        host = self.host
        panel._danmaku_blocking = host.danmaku_blocking
        panel.apply_style(str(host.settings.get('danmaku_font') or ''),
                          int(host.settings.get('danmaku_font_size') or 13),
                          emoticon_scales=config_module.danmaku_emoticon_scales(host.settings),
                          show_guard_badges=host.settings.get('danmaku_show_guard_badges', True))
        panel.set_font_slider_visible(host.settings.get('danmaku_font_slider_visible') is True)
        panel.set_max_blocks(int(host.settings.get('danmaku_max_blocks') or 3000))
        panel.apply_super_chat_settings(host.settings)
        panel.document_control.configure_history(host.settings)
        panel.focus_drawer.configure(host.settings.get(danmaku_focus.SETTING))
        if hasattr(host, 'feature_marks'):
            from .feature_mark_ui import mark_button
            mark_button(panel.focus_drawer.trigger, host.feature_marks, 'focus')
        panel.fontSizeChanged.connect(host._on_danmaku_font_size)
        drawer = panel.super_chat_drawer
        drawer.modeChanged.connect(lambda opened: self._on_sc_drawer_mode(drawer, opened))
        panel.superChatDismissed.connect(lambda chat_id, p=panel:
            host._dismiss_super_chat(getattr(p, '_linked_room_id', ''), chat_id))

    def switch_tile_to_danmaku(self, cell=-1):
        host = self.host
        wall = host.wall
        panes = wall.pane_danmaku
        if page := wall.free_page:
            if not 0 <= cell < page.video_count:
                return
            try:
                self._check_pane_recording(wall.tiles[cell])
                panel = panes.convert_free_video(cell)
            except ValueError as error:
                host._show_notice(str(error), kind='warning')
                return
        else:
            if cell not in range(len(wall._cells())):
                return
            panes.request(cell, -1)
            panel = panes.panels.get(cell)
        if panel is not None:
            panes.expand_picker(panes.panel_cell(panel))

    def apply_pane_menu(self, bindings):
        host = self.host
        try:
            self.configure_wall_panes(bindings, from_menu=True)
        except ValueError as error:
            host._show_notice(str(error), kind='warning')

    def _check_pane_recording(self, tile):
        host = self.host
        session = host.recorder.sessions.get(tile)
        if (session is not None and session.recording) or host._pending_capture.get(tile):
            raise ValueError('该格正在录制，请先结束录制后再改为弹幕栏。')

    def configure_wall_panes(self, bindings, *, from_menu=False):
        host = self.host
        panes = host.wall.pane_danmaku
        tiles = panes.cell_tiles()
        # Only explicit type changes discard rooms, including hidden slots from older saves.
        changed = set()
        if from_menu and not host.wall.free_page:
            previous = panes.bindings()
            changed = bindings.keys() - previous.keys()
            if not host.wall.snap_grid.size:
                # Removing a docked custom-grid panel can reveal its own live source.
                changed.update(previous.keys() - bindings.keys())
        for cell in bindings.keys() | changed:
            self._check_pane_recording(tiles.get(cell))
        for cell in changed:
            tile = tiles.get(cell)
            if tile is not None and tile.room:
                host._clear_tile_room(tile)
        panes.apply(bindings)
        host._pane_configuration_changed()

    def pane_configuration_changed(self):
        host = self.host
        if not host.wall._fullscreen_layout_pending:
            host._sync_tile_playback(start_visible=True)
        host.sync_danmaku()
        host._refresh_meta()
        host._save_timer.start()

    def danmaku_target_room(self) -> dict:
        """弹幕格跟着主画面走；没有主画面就跟第一路有人的画面。"""
        host = self.host
        tile = host.wall.danmaku_target_tile()
        return tile.room if tile is not None else {}

    def on_video_danmaku_changed(self, enabled: bool) -> None:
        host = self.host
        host.sync_danmaku()
        host._save_timer.start()

    def on_video_danmaku_settings_changed(self, values: dict) -> None:
        host = self.host
        host.settings.update(values)
        # Independent edits are already applied by the tile and emit an empty
        # patch for persistence. Video sliders never affect panel history.
        if values and values.keys() <= _VIDEO_SLIDERS:
            for tile in self._video_tiles():
                tile.apply_video_danmaku_settings(host.settings)
        elif values:
            host.apply_danmaku_settings()
        host._save_timer.start()

    def apply_danmaku_settings(self) -> None:
        """把设置里的弹幕字体、字号、保留条数交给弹幕格。"""
        host = self.host
        if host.wall.pane_danmaku.floating:
            host.wall._sync_danmaku_controls()
            host.wall.pane_danmaku.refresh_sources()
        scales = config_module.danmaku_emoticon_scales(host.settings)
        show_font_slider = host.settings.get('danmaku_font_slider_visible') is True
        for panel in self.panels():
            if picker := getattr(panel, 'source_picker', None):
                picker.mix.apply_settings(host.settings)
            panel.apply_style(str(host.settings.get("danmaku_font") or ""),
                              int(host.settings.get("danmaku_font_size") or 13), emoticon_scales=scales,
                              show_guard_badges=host.settings.get('danmaku_show_guard_badges', True))
            panel.set_font_slider_visible(show_font_slider)
            panel.set_max_blocks(int(host.settings.get("danmaku_max_blocks") or 3000))
            panel.apply_super_chat_settings(host.settings)
            panel.document_control.configure_history(host.settings)
            panel.focus_drawer.configure(host.settings.get(danmaku_focus.SETTING))
        for tile in self._video_tiles():
            tile.apply_video_danmaku_settings(host.settings)
        durations = sc_duration_overrides(host.settings.get('super_chat_duration_overrides'))
        history_rooms = self._sc_history_rooms()
        for room_id, store in host._super_chats.items():
            if store.duration_overrides != durations or history_rooms is not None:
                store.duration_overrides = durations
                store.expire(keep_history=history_rooms is None or room_id in history_rooms)
        host.danmaku_blocking.apply()
        self._sync_entry_history(self.panels(rendered=True))

    def on_danmaku_font_size(self, value: int) -> None:
        """面板上拖了字号：记住并延迟写盘（拖一次会发很多次信号）。"""
        host = self.host
        host.settings["danmaku_font_size"] = int(value)
        host._save_timer.start()

    def danmaku_blocked(self, text: str) -> bool:
        """命中屏蔽词就不显示这条弹幕（大小写不敏感）。"""
        host = self.host
        return text_blocked(text, host.settings.get('danmaku_block_words'))

    def _already_shown(self, room_id, event):
        seen = self._shown_own_ids.get(room_id)
        uid = event.get("uid")
        if seen is None or not uid:
            return False
        keys = [(uid, mid) for mid in (event.get("message_id"), event.get("common_message_id")) if mid]
        duplicate = any(key in seen for key in keys)
        if duplicate or event.get("self_sent"):
            # 收到广播时记住两层 ID，后续重连或延迟回执只显示一次。
            for key in keys:
                seen[key] = None
            while len(seen) > 512:
                seen.pop(next(iter(seen)))
        return duplicate

    def on_danmaku_message(self, source, event: dict, *, local_echo=False) -> None:
        host = self.host
        room_id = next((rid for rid, client in host._danmaku_clients.items()
                        if client is source), "")
        if host._closing or not room_id:
            return                         # 已切换房间，忽略旧线程排队中的消息
        kind = event.get("kind") or "danmaku"
        if local_echo and (kind != "danmaku" or not event.get("self_sent")
                           or not event.get("uid") or not event.get("message_id")):
            return
        if kind == 'bili_room_event':
            self._room_event(room_id, event)
            return
        if room_id in self.alerts_only and not local_echo:
            return
        if (kind == 'danmaku' and not local_echo and not event.get('history')
                and room_id in self.recording_rooms):
            for session in host.recorder.sessions.values():
                if type(session) is _Session and session.room_id == room_id:
                    session.record_xml(event)
        if event_blocked(event, room_id, host.settings):
            return
        event = dict(event, platform=platform_name(room_id), room_id=room_id)
        shown = kind == "danmaku" and self._already_shown(room_id, event)
        if local_echo:
            # 回执只用于界面。录制、回看和插件事件仍由独立广播驱动。
            if not shown:
                self._display_danmaku(room_id, kind, event)
            return
        replay = getattr(host, 'wall_replay', None)
        if kind == 'danmaku' and replay is not None:
            replay.record_comment(room_id, event)
        if kind == "super_chat":
            store = self._super_chat_store(room_id)
            event = store.upsert(event, archive_expired=not self._sc_history_requires_open_drawer())
            host._publish_super_chats(room_id)
        elif kind == "super_chat_delete":
            store = self._super_chat_store(room_id)
            store.remove(event.get("ids") or ())
            host._publish_super_chats(room_id)
        if not shown:
            self._display_danmaku(room_id, kind, event)
        host.plugins.emit(plugin_api.EVENT_DANMAKU, room_id=room_id,
                          message=dict(event))

    def _display_danmaku(self, room_id, kind, event):
        if kind not in ("super_chat", "super_chat_delete"):
            for panel in self.panels(rendered=True):
                picker = getattr(panel, 'source_picker', None)
                if (getattr(panel, "_linked_room_id", "") == room_id
                        or picker is not None and room_id in picker.mix.active):
                    panel.add_event(event)
        for tile in self._video_tiles():
            if str(tile.room.get("room_id") or "") == room_id:
                view = getattr(tile, '_replay_view', None)
                if kind == "danmaku" and (view is None or not view.in_history):
                    tile.video_danmaku.add_event(event)

    def _super_chat_store(self, room_id: str) -> SuperChatStore:
        host = self.host
        store = host._super_chats.get(room_id)
        if store is None:
            durations = sc_duration_overrides(host.settings.get('super_chat_duration_overrides'))
            store = host._super_chats[room_id] = SuperChatStore(duration_overrides=durations)
        return store

    def dismiss_super_chat(self, room_id: str, chat_id: str) -> None:
        host = self.host
        store = host._super_chats.get(room_id)
        if store is not None:
            for tile in self._video_tiles():
                if str(tile.room.get('room_id') or '') == room_id:
                    tile.video_danmaku.super_chat_overlay.animate_dismiss(chat_id)
            for panel in self.panels(rendered=True):
                if getattr(panel, "_linked_room_id", "") == room_id:
                    panel.super_chats.animate_dismiss(chat_id)
            store.dismiss(chat_id)
            host._publish_super_chats(room_id)

    def publish_super_chats(self, room_id: str) -> None:
        host = self.host
        store = host._super_chats.get(room_id)
        chats = store.active() if store is not None and room_id in host._danmaku_clients else []
        chats = [chat for chat in chats if not event_blocked(chat, room_id, host.settings)]
        for tile in self._video_tiles():
            view = getattr(tile, '_replay_view', None)
            if str(tile.room.get("room_id") or "") == room_id and (view is None or not view.in_history):
                tile.video_danmaku.set_super_chats(chats)
        panels = [panel for panel in self.panels(rendered=True)
                  if getattr(panel, "_linked_room_id", "") == room_id]
        if panels:
            timeline = store.timeline(chats) if store is not None else []
            timeline = [entry for entry in timeline if not event_blocked(entry, room_id, host.settings)]
            for panel in panels:
                panel.set_super_chats(chats)
                panel.super_chat_drawer.set_entries(timeline)

    def _sc_history_requires_open_drawer(self):
        return self.host.settings.get('super_chat_drawer_keep_expired_only_open') is True

    def _sc_history_rooms(self, *, excluding=None):
        if not self._sc_history_requires_open_drawer():
            return None
        return {drawer.room_id for panel in self.panels(rendered=True)
                if (drawer := panel.super_chat_drawer) is not excluding and drawer.opened}

    def _on_sc_drawer_mode(self, drawer, opened):
        # 展开的这一刻仍按此前的状态处理，避免带回在收起期间到期的消息。
        rooms = self._sc_history_rooms(excluding=drawer if opened else None)
        room_id = drawer.room_id
        store = self.host._super_chats.get(room_id)
        if rooms is not None and store is not None and store.expire(keep_history=room_id in rooms):
            self.host._publish_super_chats(room_id)

    def _expire_super_chat_stores(self):
        host = self.host
        changed = False
        history_rooms = self._sc_history_rooms()
        for room_id, store in list(host._super_chats.items()):
            if store.expire(keep_history=history_rooms is None or room_id in history_rooms):
                changed = True
                host._publish_super_chats(room_id)
        return changed

    def tick_super_chats(self) -> None:
        host = self.host
        if self._dismissed:
            now = time.time()
            self._dismissed = {k: end for k, end in self._dismissed.items() if end > now}
        if self._watching() != self.watching:
            self.sync_danmaku()
        elif self.activities:
            self._show_activities()
        changed = self._expire_super_chat_stores()
        if changed or any(store.items for store in host._super_chats.values()):
            for panel in self.panels():
                panel.super_chats.tick()
                panel.super_chat_drawer.tick()
            for tile in self._video_tiles():
                if tile.video_danmaku.super_chats:
                    tile.video_danmaku.super_chat_overlay.set_chats(
                        tile.video_danmaku.super_chats,
                        int(host.settings.get(
                            "super_chat_video_opacity",
                            host.settings.get("super_chat_opacity",
                                               config_module.DEFAULT_SETTINGS["super_chat_opacity"]))) / 100)

    def on_danmaku_status(self, source, text: str) -> None:
        host = self.host
        room_id = next((rid for rid, client in host._danmaku_clients.items()
                        if client is source), "")
        if host._closing or not room_id:
            return                         # 旧连接不能覆盖当前连接的状态
        host._danmaku_status[room_id] = text
        if text == '已连接' and room_id in self.watching and isinstance(source, DanmakuClient):
            source.load_activities()
        if text == "已连接" and host.state.get("buvid3", "") != bili.BUVID3:
            host.state["buvid3"] = bili.BUVID3
            host._save_timer.start()  # 旧配置首次补齐设备身份后自动持久化。
        for tile in self._video_tiles():
            if str(tile.room.get("room_id") or "") == room_id:
                tile.danmaku_button.setToolTip(
                    f"画面弹幕：{text}\n显示参数在「设置 → 弹幕」调整")
        for panel in self.panels(rendered=True):
            picker = getattr(panel, 'source_picker', None)
            extra = picker.mix.active if picker is not None else ()
            if extra and (room_id == panel._linked_room_id or room_id in extra):
                self._set_mixed_status(panel, extra)
            elif getattr(panel, "_linked_room_id", "") == room_id:
                panel.set_status(text)
        host.plugins.emit(plugin_api.EVENT_DANMAKU_STATUS,
                          room_id=room_id, status=text)

    def _set_mixed_status(self, panel, extra):
        room_ids = ((panel._linked_room_id,) if panel._linked_room_id else ()) + extra
        host = self.host
        statuses = [host._danmaku_status.get(room_id, '连接中…')
                    if room_id in host._danmaku_clients else '暂不支持' for room_id in room_ids]
        connected = statuses.count('已连接')
        if connected:
            panel.set_status(f'已连接 {connected}/{len(room_ids)} 路')
        elif all(status == '暂不支持' for status in statuses):
            panel.set_status('暂不支持')
        else:
            panel.set_status(statuses[0] if len(set(statuses)) == 1 else '连接中…')
        names = panel.source_picker.mix.rooms
        panel.count.setToolTip('\n'.join(f'{names.get(room_id, (room_id,))[0]}：{status}'
                                        for room_id, status in zip(room_ids, statuses)))
