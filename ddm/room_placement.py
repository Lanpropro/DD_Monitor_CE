"""Room placement and tile swaps; the host owns playback, recording and UI services."""
import sys
from .room_catalog import RoomCatalog
from .room_navigation import RoomNavigation
from .streamer_defaults import entry_quality_value, room_defaults


def _swap_audio_settings(first, second):
    first.volume, second.volume = second.volume, first.volume
    first.muted, second.muted = second.muted, first.muted
    first.audio_channel, second.audio_channel = second.audio_channel, first.audio_channel


def _swap_danmaku_overrides(first, second):
    first.video_danmaku_overrides, second.video_danmaku_overrides = (
        second.video_danmaku_overrides, first.video_danmaku_overrides)


class RoomPlacement:
    def __init__(self, host):
        self.host = host
        self.navigation = RoomNavigation(self.host)
        self.catalog = RoomCatalog(self.host)
        self.replacement = None

    def _audio_follows_room(self):
        return getattr(self.host, "settings", {}).get("audio_follows_room", False)

    def place_live_notice_rooms(self, rooms):
        from .workspace_pages import workspace_room_action
        action = workspace_room_action(self.host.sidebar)
        if action is not None:
            action[1](rooms)
            return
        from .wall_replacement import WallReplacement
        if self.replacement is None:
            self.replacement = WallReplacement(self)
        self.replacement.place(rooms)

    def drop_room(self, tile, room_id: str, *, room=None) -> None:
        from .room_status import query_unknown_status
        host = self.host
        try:
            position = host.wall.tiles.index(tile) + 1
        except ValueError:
            return  # A queued drop may outlive a layout change that removed its target.
        room = room if room is not None else host._room_dict(room_id)
        if not room:
            print(f"拖入的直播间 {room_id} 查询失败")
            return
        host.sidebar.watch_history.select(str(room_id))
        other = host._tile_of(room_id)
        if other is tile:
            query_unknown_status(host, tile)
            return
        if other is not None and other is not tile and host._hot_swap(other, tile):
            # 拖进来的这个直播间本来就在别的格子里：两边直接对调画面
            print(f"{room.get('uname')} ↔ 第 {position} 个格子",
                  file=sys.stderr, flush=True)
            return
        if other is None:
            room = self._prepare_new_entry(room, position - 1)
        newly_placed = other is None and not tile.room.get("room_id")
        to_start = []
        follows_room = other is not None and self._audio_follows_room()
        if other is not None and other is not tile:
            # 已经在别的格子里：两边交换，避免同一个直播间出现两次
            room, previous = dict(other.room), dict(tile.room)
            host.recorder.stop(other)
            host._stop_tile(other, replacing=True)
        host.recorder.stop(tile)
        host._stop_tile(tile, replacing=True)
        if other is not None:
            if follows_room:
                _swap_audio_settings(other, tile)
            self._assign_swapped_rooms(other, tile, room, previous)
            if previous.get("room_id"):
                to_start.append(other)
        else:
            tile.set_room(room)
        self._sync_snap_grid(new_tile=tile if newly_placed else None)
        if other is not None:
            host.wall.pane_danmaku.swap_sources(other, tile)
            if follows_room:
                other.sync_audio_ui()
                tile.sync_audio_ui()
        to_start.append(tile)
        for candidate in to_start:
            if not query_unknown_status(host, candidate):
                host.start_tile(candidate)
        host._refresh_meta()
        print(f"{room.get('uname')} → 第 {position} 个格子")

    def _assign_swapped_rooms(self, first, second, first_room, second_room):
        follows_room = self._danmaku_follows_room()
        if follows_room:
            _swap_danmaku_overrides(first, second)
        first_enabled = first.danmaku_button.isChecked()
        second_enabled = second.danmaku_button.isChecked()
        for tile, room, enabled, catchup_override in (
                (first, second_room, second_enabled if follows_room else first_enabled,
                 second.state_control.live_catchup_override),
                (second, first_room, first_enabled if follows_room else second_enabled,
                 first.state_control.live_catchup_override)):
            tile.set_room(room if room.get("room_id") else None, danmaku_enabled=enabled)
            tile.state_control.live_catchup_override = catchup_override
            if follows_room:
                tile.apply_video_danmaku_settings()

    def _danmaku_follows_room(self):
        return getattr(self.host, "settings", {}).get("danmaku_follows_room", False)

    def swap_tiles(self, source_room_id: str, target_tile) -> None:
        self.swap_tile_widgets(self.host._tile_of(source_room_id), target_tile)

    def preserve_vacant_slot_danmaku(self, source, vacant) -> None:
        wall = self.host.wall
        rebound = wall.pane_danmaku.sources.exchange_vacant(source, vacant)
        if rebound:
            wall._sync_danmaku_controls()
        if self._danmaku_follows_room():
            if rebound:
                self.host.sync_danmaku()
            return
        # The custom grid already exchanged the rectangles and kept the player on its tile.
        enabled = vacant.danmaku_button.isChecked(), source.danmaku_button.isChecked()
        _swap_danmaku_overrides(source, vacant)
        for tile, checked in zip((source, vacant), enabled):
            tile.state_control.restore_video_danmaku(checked)
            tile.apply_video_danmaku_settings()
        self.host.sync_danmaku()

    def swap_tile_widgets(self, source, target_tile) -> None:
        """把来源格子里的直播间和目标格子互换（也包括拖到空格子上）。

        两边都在播的时候走**秒切**：播放器和它绑定的原生窗口都还在，只是换个
        格子挂上去 —— 不重新取流、不重新缓冲，画面直接对调。有一边没有播放器
        （空格子、取流还没回来）或者要换音频输出路径时，退回「停掉再各自起」。
        """
        host = self.host
        if source is None or source is target_tile:
            return
        if host._hot_swap(source, target_tile):
            return
        first, second = dict(source.room), dict(target_tile.room)
        host.recorder.stop(source)
        host.recorder.stop(target_tile)
        host._stop_tile(source)
        host._stop_tile(target_tile)
        follows_room = self._audio_follows_room()
        if follows_room:
            _swap_audio_settings(source, target_tile)
        self._assign_swapped_rooms(source, target_tile, first, second)
        self._sync_snap_grid()
        if follows_room:
            source.sync_audio_ui()
            target_tile.sync_audio_ui()
        host.wall.pane_danmaku.swap_sources(source, target_tile)
        to_start = [tile for tile in (source, target_tile) if tile.room.get("room_id")]
        for tile in to_start:
            host.start_tile(tile)
        host._refresh_meta()
        print("两个格子的直播间已互换")

    def hot_swap(self, source, target) -> bool:
        """两个格子互换：**把两个格子本身换个位置**，播放器一个都不动。

        为什么不搬播放器：实测（work/probe_sethwnd.py、work/repro_canvas_swap2.py）
        正在播的时候 `set_hwnd` 到别的窗口，画面不会乖乖跟过去 —— 旧窗口留着最后一帧、
        新窗口里只铺一小块；改用「关掉视频轨重建」能让画面动，但 播放器 会另外冒一个
        独立的播放窗（用户看到的「悬浮窗」，还会把另一格弄黑）。
        格子换位置就没这些事：画面、控制条、原生窗口一起搬，媒体一直在播，
        连 set_hwnd 都不用碰。
        """
        host = self.host
        source_player = host.players.get(source)
        target_player = host.players.get(target)
        source_live = bool(source.room.get("room_id") and source.room.get("live"))
        target_live = bool(target.room.get("room_id") and target.room.get("live"))
        if not source_live and not target_live:
            return False
        if (source_live and source_player is None) or (target_live and target_player is None):
            return False                       # 取流还没回来，没有画面可换
        tiles = host.wall.tiles
        try:
            first_index, second_index = tiles.index(source), tiles.index(target)
        except ValueError:
            return False
        presentation = getattr(host.wall, 'presentation_control', None)
        show_frames = presentation.request_swap_frames(source, target, host.players) if presentation else None
        # 1) 两个格子换位置（房间里的一切跟着格子走：画质、取流结果、计时都还在）
        tiles[first_index], tiles[second_index] = tiles[second_index], tiles[first_index]
        if panes := getattr(host.wall, 'pane_danmaku', None):
            panes.swap_sources(source, target, hot=True)
        follows_room = self._audio_follows_room()
        if not follows_room:
            # 格子本身已换位。对调其音频设置，让声音留在原位置。
            _swap_audio_settings(source, target)
            for tile in (source, target):
                tile.room.update(volume=tile.volume, muted=tile.muted, audio_channel=tile.audio_channel)
                player = host.players.get(tile)
                if player is not None:
                    player.set_volume(int(tile.volume))
                    player.set_muted(tile.muted)
                    player.set_audio_channel(int(tile.audio_channel))
                    player.reapply_audio_channel()
        danmaku_follows_room = self._danmaku_follows_room()
        if not danmaku_follows_room:
            _swap_danmaku_overrides(source, target)
        source_enabled = source.danmaku_button.isChecked()
        target_enabled = target.danmaku_button.isChecked()
        # Disabling paint alone still lets child HWNDs move with stale pixels
        # while the composer is reparented. Apply each bar's layout only once.
        bars = [(tile.bottom, tile.bottom.updatesEnabled(), tile.bottom.layout().isEnabled())
                for tile in (source, target)]
        for bar, _updates, _layout in bars:
            bar.setUpdatesEnabled(False)
            bar.layout().setEnabled(False)
        try:
            if show_frames is not None:
                show_frames()
            host.wall.relayout(force=True)         # 换完位置重新摆一遍
            for tile in (source, target):
                if not follows_room:
                    tile.sync_audio_ui()
                tile.raise_overlays()
        finally:
            for bar, updates, layout in bars:
                bar.layout().setEnabled(layout)
                if layout:
                    bar.layout().activate()
                bar.setUpdatesEnabled(updates)
        for tile in (source, target):
            tile.apply_video_danmaku_settings()
            tile._refresh_moved_overlays()
        if not danmaku_follows_room and source_enabled != target_enabled:
            # Synchronize subscriptions once through _refresh_meta, with both tiles in place.
            for tile, enabled in ((source, target_enabled), (target, source_enabled)):
                tile.state_control.restore_video_danmaku(enabled)
        host._refresh_meta()
        print("两个格子的画面已秒切（格子互换位置，媒体没有中断）",
              file=sys.stderr, flush=True)
        return True

    def room_browser_url(self, room: dict) -> str:
        return self.navigation.room_browser_url(room)

    def open_room_browser(self, url: str) -> None:
        return self.navigation.open_room_browser(url)

    def normalize_room_input(self, text: str) -> str | None:
        return self.navigation.normalize_room_input(text)

    def sync_platform_rooms(self) -> None:
        return self.catalog.sync_platform_rooms()

    def tick_watch_history(self):
        from .watch_history_sampling import tick_watch_history
        return tick_watch_history(self.host)

    def prepare_room(self, room: dict) -> dict:
        """给新建格子补初始声音；已有格子的静音和音量由 Tile 保留。"""
        from . import config as config_module
        from .auto_quality import AUTO_QUALITY, OVERSEAS_PLATFORMS
        host = self.host
        if "muted" not in room:
            room["muted"] = bool(host.settings.get("default_muted", True))
        if "volume" not in room:
            room["volume"] = int(host.settings.get(
                "default_volume", config_module.DEFAULT_VOLUME))
        room.setdefault("quality", AUTO_QUALITY
            if str(room.get("room_id", "")).partition(":")[0] in OVERSEAS_PLATFORMS else 250)
        return room

    def _prepare_new_entry(self, room: dict, index: int) -> dict:
        """Apply the destination's initial quality only when adding a new stream."""
        room = self.prepare_wall_entry(room)
        if room.get('_streamer_playback'):
            return room
        settings = self.host.settings
        key = self.host.wall.entry_quality_role(index) if settings.get('auto_quality', True) else 'entry_quality'
        height = entry_quality_value(settings, key)
        if height == 'inherit':
            height = entry_quality_value(settings, 'entry_quality')
        if type(height) is int:
            room['_entry_pending_height'] = height
        return room

    def prepare_wall_entry(self, room: dict) -> dict:
        room = self.prepare_room(dict(room))
        defaults = room_defaults(self.host.settings, room.get('room_id'))
        if 'playback' in defaults:
            room['_streamer_playback'] = True
            playback = defaults['playback']
            if isinstance(playback, dict):
                room['quality'] = playback['qn']
            else:
                room['_streamer_pending_height'] = playback
        if 'recording' in defaults:
            recording = defaults['recording']
            if isinstance(recording, dict):
                room['_streamer_recording_choice'] = recording
            else:
                room['_streamer_recording_height'] = recording
        if 'volume' in defaults:
            room['volume'] = room['_streamer_initial_volume'] = defaults['volume']
        return room

    def room_dict(self, room_id: str) -> dict | None:
        return self.catalog.room_dict(room_id)

    def clear_tile_room(self, tile: "Tile") -> None:
        host = self.host
        host._pending_capture.pop(tile, None)
        host.recorder.stop(tile)
        host._stop_tile(tile)
        tile.set_room(None)
        if tile not in host.recorder.sessions:
            host._restore_capture_quality(tile)

    def on_close_tile(self, room: dict) -> None:
        """关掉这一路，但留下空格子等新的直播间拖进来。"""
        host = self.host
        tile = host._sender_tile() or host._tile_of(str(room.get("room_id")))
        if tile is None:
            return
        host._clear_tile_room(tile)
        host._refresh_meta()
        print(f"已关闭 {room.get('uname')}，格子已清空")

    def open_add_room(self, *, dialog_type=None, target_tile=None, resolver_type=None) -> None:
        return self.catalog.open_add_room(dialog_type=dialog_type, target_tile=target_tile, resolver_type=resolver_type)

    def add_room_id(self, room_id: str, *, folder_id: str = "", resolver_type, target_tile=None) -> None:
        return self.catalog.add_room_id(room_id, folder_id=folder_id, resolver_type=resolver_type, target_tile=target_tile)

    def on_platform_room_failed(self, resolver, platform, room_id, *, folder_id="", target_tile=None):
        return self.catalog.on_platform_room_failed(resolver, platform, room_id, folder_id=folder_id, target_tile=target_tile)

    def on_room_added(self, room: dict, *, folder_id: str = "", max_tiles, target_tile=None, notify=True) -> str | None:
        return self.catalog.on_room_added(room, folder_id=folder_id, max_tiles=max_tiles, target_tile=target_tile, notify=notify)

    def add_to_wall(self, room: dict, *, empty_only=False, max_tiles) -> None:
        from . import plugins as plugin_api
        host = self.host
        wall = host.wall
        room_id = str(room.get("room_id"))
        host.sidebar.watch_history.select(room_id)
        if host._tile_of(room_id) is not None:
            print(f"{room.get('uname')} 已经在画面墙上")
            return
        grid = wall.snap_grid
        candidates = grid.free_tiles() if grid.size else wall.video_slots()
        if empty_only and not grid.size:
            visible = set(wall.visible_tiles())
            candidates = [tile for tile in candidates if tile in visible]
        empty = next((tile for tile in candidates
                      if not tile.room.get("room_id")), None)
        if empty is not None:                      # 优先填空位
            host.recorder.stop(empty)
            host._stop_tile(empty)
            empty.set_room(self._prepare_new_entry(room, wall.tiles.index(empty)))
            self._sync_snap_grid(new_tile=empty)
            host._wire_tile(empty)
            host.start_tile(empty)
            host.plugins.emit(plugin_api.EVENT_TILE_ADDED, tile=empty,
                              room=dict(empty.room or {}))
            host._refresh_meta()
            return
        if empty_only:
            return
        if wall._capacity() or wall.free_page:
            print('当前布局没有空闲的画面格')
            return
        if len(wall.tiles) >= max_tiles:
            print(f"画面墙已满（{max_tiles} 路）")
            return
        tile = wall.add_room(self._prepare_new_entry(room, len(wall.tiles)))
        host._wire_tile(tile)
        host.start_tile(tile)
        host.plugins.emit(plugin_api.EVENT_TILE_ADDED, tile=tile,
                          room=dict(tile.room or {}))
        host._refresh_meta()

    def _sync_snap_grid(self, *, new_tile=None):
        grid = getattr(self.host.wall, 'snap_grid', None)
        if grid is not None:
            if new_tile is not None:
                grid.watch_new_room_aspect(new_tile)
            grid.sync_visibility()

    def remove_room(self, room: dict) -> None:
        return self.catalog.remove_room(room)

    def remove_rooms(self, rooms: list) -> None:
        return self.catalog.remove_rooms(rooms)
