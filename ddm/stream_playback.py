"""Stream requests and playback coordination; state and Qt children belong to the window."""
import sys
from functools import partial
from urllib.parse import urlsplit
from uuid import uuid4

from PySide6.QtCore import Qt, QThreadPool, QTimer

from . import bili, startup_timing, watchdog
from . import plugins as plugin_api
from .auto_quality import AUTO_QUALITY, OVERSEAS_PLATFORMS
from .free_layout_zoom import is_wall_covered
from .room_status import query_unknown_status
from .streamer_defaults import source_quality_option
from .smooth_switch import SmoothSwitch, can_switch
from .tile_widgets import Tile
from .wall_quality import WallQualityRequest, allows_wall_quality


class StreamPlayback:
    def __init__(self, host):
        self.host = host
        host._smooth_switches = {}
        host._pending_video_fits = {}

    @property
    def switches(self):
        return self.host._smooth_switches

    def cancel_switches(self):
        for switch in list(self.switches.values()):
            switch.cancel()

    def _user_switch(self, tile, previous, *, stream_quality=None):
        host = self.host
        pending = self.switches.get(tile)
        if pending is not None:
            previous = pending.previous_quality
        player = host.players.get(tile)
        if can_switch(host, tile, player):
            if stream_quality is not None and stream_quality == player.actual_quality:
                if pending is not None:
                    pending.cancel(restore=False)
                tile.set_actual_quality(player.actual_quality)
                return
            host.start_tile(tile, switch_from=previous, stream_quality=stream_quality)
        else:
            host.start_tile(tile)

    @staticmethod
    def _release_platform_session(tile):
        session = getattr(tile, '_platform_playback_session', None)
        if session is not None:
            tile._platform_playback_session = None
            platform, _, owner = session
            platform.release_playback_session(owner)

    def platform_account_changed(self, kind):
        """Reconnect this platform's active tiles using its new account and menu."""
        host = self.host
        if host._closing:
            return
        pip = getattr(host, 'picture_in_picture', None)
        tiles = dict.fromkeys((*host.wall.tiles, *getattr(pip, 'parallel_tiles', ())))
        for tile in tiles:
            room_id = str((tile.room or {}).get('room_id', ''))
            if room_id.partition(':')[0] != kind:
                continue
            # Closing the old account may finish the resolver before Qt delivers the account change.
            session = getattr(tile, '_platform_playback_session', None)
            active = (tile in host.players or tile in host._resolvers or tile in host._retry_timers
                      or session is not None and session[1] == room_id and not tile.isHidden())
            if active:
                host._stop_tile(tile)
            tile.stream_url = ''
            tile.stream_headers = {}
            tile.set_quality_options([], allow_empty=True)
            tile.quality = tile.room['quality'] = 250
            tile.set_actual_quality(0)
            tile.set_video_active(False)
            if tile.paused:
                tile.codec_reconnect_pending = True
            elif active and tile.room.get('live'):
                host.start_tile(tile)

    @staticmethod
    def _refreshing(tile, active, *, keep_quality=False):
        tile.state_control.set_ad_waiting(False)
        fixed = source_quality_option(tile.quality_options) is not None
        if active and fixed:
            tile.state_control.set_source_resolution('')
        tile.reload_button.set_refreshing(active)
        tile.reload_button.setEnabled(not active)
        if active:
            tile.reload_button.setToolTip('正在重新获取直播地址…' if fixed else '正在重新获取直播地址和画质…')
        else:
            tile.reload_button.setToolTip('重新连接这一路')
        if not keep_quality:
            tile.quality_button.setText('获取画质…' if active and not fixed else tile._quality_text())
            tile._layout_controls()

    def start_startup_tiles(self) -> None:
        host = self.host
        if host._closing:
            return
        pending = list(host.wall.tiles)
        def start_next():
            if host._closing:
                return
            while pending:
                tile = pending.pop(0)
                if (tile in host.wall.tiles and tile not in host.players
                        and tile not in host._resolvers):
                    host.start_tile(tile)
                    break
            if pending:
                QTimer.singleShot(0, host, start_next)
        QTimer.singleShot(0, host, start_next)

    def start_all(self) -> None:
        host = self.host
        for tile in host.wall.tiles:
            host.start_tile(tile)

    def _show_offline(self, tile):
        self.host._offline_tile(tile)
        status = getattr(self.host, 'room_status', None)
        reason = status.interruption_text(str(tile.room.get('room_id'))) if status else ''
        tile.set_status(reason or '未开播')

    def start_tile(self, tile, *, stream_quality: int | None = None,
                   wall_quality: WallQualityRequest | None = None, resolver_type, switch_from=None) -> None:
        host = self.host
        if tile in self.switches:
            self.switches[tile].cancel(restore=False)
        StreamResolver = resolver_type
        retiring = getattr(tile, '_retiring_output', None)
        if retiring is not None:
            # The previous video output still owns this HWND. Keep just the latest request.
            room = tile.room

            def resume():
                if not host._closing and tile in host.wall.tiles and tile.room is room:
                    self.start_tile(tile, stream_quality=stream_quality, wall_quality=wall_quality,
                                    resolver_type=resolver_type)

            retiring.resume = resume
            return
        if getattr(host, "_tray", None) is not None and host._tray.hold_playback(tile):
            return
        if host._match_sync_holds(tile):
            host._match_sync_saved.setdefault(tile, (str(tile.room.get("room_id") or ""), tile.paused))
            return
        if host._closing:
            return                    # 关窗途中别再起取流/播放器
        room = tile.room or {}
        room_id = str(room.get("room_id") or "")
        if not room_id:
            return
        capture = host._capture_quality.get(tile)
        if capture is not None and capture[0] != room_id:
            host._pending_capture.pop(tile, None)
            host._restore_capture_quality(tile)
        if wall_quality is not None and (getattr(tile, "quality_locked", False)
                                         or tile in host._capture_quality):
            return
        tile.codec_reconnect_pending = False
        platform = host.plugins.platform_for(room_id)
        exact_quality_options = getattr(platform, 'quality_options_are_exact', False) is True
        if (wall_quality is None and platform is not None and platform.kind in OVERSEAS_PLATFORMS
                and tile.quality == 250 and tile not in host._capture_quality
                and not room.get('_streamer_playback')):
            tile.quality = tile.room["quality"] = AUTO_QUALITY
        if ":" in room_id and platform is None:
            tile.set_status("请启用对应的平台插件并重启")
            return
        if not room.get("live") and (platform is None or room.get("live_known", True)):
            self._show_offline(tile)
            return
        host.playback_recovery.cancel_retry(tile)
        previous = host._resolvers.get(tile)
        if previous is not None:
            previous.cancel()
        player = host.players.get(tile)
        keeping_picture = wall_quality is not None and player is not None and tile._player_active
        preserving_pause = keeping_picture and tile.paused
        if wall_quality is not None:
            room.pop('_streamer_pending_height', None)
            room.pop('_entry_pending_height', None)
            stream_quality = wall_quality.tiers[0]
            if keeping_picture and tile.quality == tile.actual_quality == stream_quality:
                host._resolvers.pop(tile, None)
                self._refreshing(tile, False)
                return
        if player is not None:
            player.freeze_watch = bool(host.settings.get("freeze_watch", True))
        codec = host._codec_settings(tile)["bili_codec"]
        retained_codec = player.stream_codec if player is not None and tile.stream_url else ""
        strict_codec = platform is None and retained_codec in bili.CODEC_PARAM and codec != retained_codec
        switch = None
        if switch_from is not None and not strict_codec:
            switch = self.switches[tile] = SmoothSwitch(self, tile, player, switch_from)
            tile.set_actual_quality(player.actual_quality)
            if len(self.switches) > 2:
                switch.cancel('已有两路正在切换')
                return
        if strict_codec:
            names = {"avc": "H.264", "hevc": "HEVC", "av1": "AV1"}
            tile.codec_probe_note = f"正在探测 {names[codec]}；当前继续使用 {names[retained_codec]}。"
            if player is not None and player.paused and not tile.paused:
                player.set_paused(False)
        else:
            tile.codec_probe_note = ""
            if not keeping_picture and switch is None:
                tile.set_paused(False)    # 重新取流就恢复播放状态
                if host.playback_recovery.suspected_offline(tile) is True:
                    tile.set_status("疑似已下播", detail="正在复查直播流…")
                else:
                    tile.set_status("连接中…", detail=host.playback_recovery.feedback_detail(tile))
        # 以格子上的画质为准（信号带过来的字典是副本，不能当数据源）
        quality = int(tile.quality or room.get("quality", 250))
        source_offset = host._stream_attempts.get(tile, 0)
        host._stream_attempts[tile] = source_offset + 1
        if room_id.startswith("huya:"):
            print(f"[平台诊断] 阶段=source_request 房间={room_id} 画质={quality} 尝试={source_offset + 1}",
                  file=sys.stderr, flush=True)
        resolver = StreamResolver(room_id, quality if stream_quality is None else stream_quality,
                                  host, source_offset=source_offset,
                                  platform=platform,
                                  codec=codec, strict_codec=strict_codec)
        manual_switch = switch is not None and stream_quality is not None
        if manual_switch:
            resolver.prefer_requested_quality = True
        if (platform is None and room_id.isdigit() and stream_quality is None
                and player is not None and getattr(player, "state", "") in ("error", "frozen")
                and player.diagnostic_room == room_id and not strict_codec):
            resolver.avoid_host = urlsplit(player.stream_url).hostname or ""
        session = getattr(tile, '_platform_playback_session', None)
        if session is not None and (session[0] is not platform or session[1] != room_id):
            self._release_platform_session(tile)
            session = None
        if callable(getattr(type(platform), 'release_playback_session', None)):
            if session is None:
                session = tile._platform_playback_session = (platform, room_id, uuid4().hex)
            resolver.playback_session = session[2]
        if stream_quality is None and tile not in host._capture_quality:
            resolver.streamer_height = room.get('_streamer_pending_height', room.get('_entry_pending_height'))

        def current():
            pip = getattr(host, 'picture_in_picture', None)
            active = tile in host.wall.tiles or tile in getattr(pip, 'parallel_tiles', ())
            return (not host._closing and active
                    and (wall_quality is None or (not getattr(tile, "quality_locked", False)
                                                  and tile not in host._capture_quality))
                    and str(tile.room.get("room_id") or "") == room_id
                    and host._resolvers.get(tile) is resolver and not resolver.is_cancelled()
                    and host._codec_settings(tile)["bili_codec"] == codec)

        def fallback(reason):
            if len(wall_quality.tiers) > 1 and (not tile.paused or preserving_pause):
                lower = WallQualityRequest(wall_quality.ceiling, wall_quality.tiers[1:])
                self.start_tile(tile, wall_quality=lower, resolver_type=resolver_type)
                return True
            if keeping_picture and host.players.get(tile) is player and tile._player_active:
                tile.codec_probe_note = f"画质切换失败，继续播放原画面：{reason}"
                tile.quality_button.setToolTip(tile.codec_probe_note)
                return True
            return False

        def discard_wall_stream(url):
            if wall_quality is not None and url != tile.stream_url:
                from .media_sources import discard
                discard(url)

        def resolved(_rid, url, qn, profile, options):
            if not current() or int(tile.quality) != quality:
                discard_wall_stream(url)
                return
            host._resolvers.pop(tile, None)
            if switch is not None:
                if not can_switch(host, tile, player) or host.players.get(tile) is not player:
                    switch.cancel()
                    return
                if manual_switch and qn != quality and qn <= player.actual_quality:
                    # Rejoining the same stream can replay several seconds of audio.
                    target = tile._quality_name(quality, short=True)
                    active = tile._quality_name(player.actual_quality, short=True)
                    switch.cancel()
                    host._show_notice(f"未获取到 {target}，继续播放 {active}", kind="warning")
                    return
                commit = partial(self.play_on, tile, url, qn, profile, options, headers=resolver.headers,
                                 room_id=room_id, requested_quality=quality, player_type=type(player))
                switch.quality_note = getattr(resolver, 'original_quality_note', '')
                switch.prepare(url, profile, resolver.headers, commit)
                return
            self._refreshing(tile, False)
            if platform is None:
                host.playback_recovery.note_bili_sources(tile, False)
            if tile.paused and not preserving_pause:
                discard_wall_stream(url)
                tile.codec_reconnect_pending = True
                return
            if wall_quality is not None and not allows_wall_quality(tile, wall_quality, qn, options):
                discard_wall_stream(url)
                reason = "平台返回的画质与当前请求档位不符"
                if not fallback(reason):
                    self.resolve_failed(tile, reason, requested_quality=quality, retry=False)
                return
            if strict_codec:
                if bili.codec_from_profile(profile) != codec:
                    discard_wall_stream(url)
                    host._keep_tile_codec(tile, codec, retained_codec, unavailable=True)
                    return
                tile.codec_probe_note = ""
            elif platform is not None:
                tile.codec_probe_note = getattr(resolver, "codec_probe_note", "")
            elif getattr(resolver, "original_quality_note", ""):
                self._use_default_codec(tile, resolver.original_quality_note)
            quality_for_playback = quality
            if wall_quality is not None:
                qn = int(qn or stream_quality)
                quality_for_playback = tile.quality = room['quality'] = qn
                if preserving_pause:
                    tile.set_paused(False)
                host._save_timer.start()
            elif getattr(resolver, 'streamer_height', None) is not None:
                room.pop('_streamer_pending_height', None)
                entry_height = room.pop('_entry_pending_height', None)
                if getattr(resolver, 'applied_streamer_quality', False) or (entry_height is not None and qn > 0):
                    quality_for_playback = tile.quality = room['quality'] = int(qn)
                    host._save_timer.start()
            if (quality_for_playback == AUTO_QUALITY and exact_quality_options
                    and qn > 0 and not any(int(item['qn']) == AUTO_QUALITY for item in options)):
                quality_for_playback = tile.quality = room['quality'] = qn
            host._play_on(tile, url, qn, profile, options, headers=resolver.headers,
                          room_id=room_id, requested_quality=quality_for_playback,
                          source_codec=(getattr(resolver, "source_codec", "")
                                        if platform is not None else None))

        def failed(_rid, reason):
            if not current() or int(tile.quality) != quality:
                return
            host._resolvers.pop(tile, None)
            if switch is not None:
                switch.cancel(reason)
                return
            self._refreshing(tile, False)
            if getattr(resolver, 'live_ended', False) is True:
                ended = plugin_api.RoomInfo(room_id, platform=platform.kind, extra={'live_known': True})
                host._on_status_updated({room_id: ended.as_dict()})
                return
            menu = getattr(resolver, "failure_quality_options", [])
            tile.set_quality_options(menu, allow_empty=exact_quality_options)
            user_message = getattr(resolver, 'failure_user_message', '')
            if wall_quality is not None:
                if not fallback(reason):
                    self.resolve_failed(tile, reason, requested_quality=quality,
                                        login_required=resolver.login_required, retry=False,
                                        user_message=user_message)
                return
            if strict_codec:
                host._keep_tile_codec(tile, codec, retained_codec,
                                      unavailable=resolver.codec_unavailable,
                                      quality_note=getattr(resolver, "original_quality_note", ""))
            else:
                tile.codec_probe_note = f"取流失败：{reason}"
                if platform is None:
                    host.playback_recovery.note_bili_sources(tile, getattr(resolver, 'sources_gone', False) is True)
                host._on_resolve_failed(tile, reason, requested_quality=quality,
                                        login_required=resolver.login_required, user_message=user_message)

        def connect_ad_state(signal_name, setter):
            def update(value):
                if not keeping_picture and current() and int(tile.quality) == quality:
                    setter(value)

            signal = getattr(resolver, signal_name, None)
            if signal is not None:
                signal.connect(update, Qt.QueuedConnection)

        connect_ad_state("ad_wait_changed", tile.state_control.set_ad_waiting)
        connect_ad_state("ad_remaining_changed", tile.state_control.set_ad_remaining)
        connect_ad_state("ad_media_changed", tile.state_control.set_ad_media)
        resolver.resolved.connect(resolved)
        resolver.failed.connect(failed)
        resolver.finished.connect(lambda t=tile, r=resolver: host._on_resolver_finished(t, r))
        resolver.finished.connect(resolver.deleteLater)
        host._resolvers_running.add(resolver)
        host._resolvers[tile] = resolver
        self._refreshing(tile, True, keep_quality=switch is not None)
        resolver.start()
        host._stats_refresh_timer.start()  # 取流优先，多路同时开播时合并人数查询

    def resolver_finished(self, tile, resolver) -> None:
        host = self.host
        if host._resolvers.get(tile) is resolver:
            host._resolvers.pop(tile, None)
            self._refreshing(tile, False)
        host._resolvers_running.discard(resolver)

    def set_live_catchup(self, tile, enabled: bool) -> None:
        if not tile.room.get("live"):
            return
        tile.state_control.live_catchup_override = enabled
        player = self.host.players.get(tile)
        if player is not None:
            player.set_live_catchup_enabled(enabled)

    def apply_live_catchup_default(self) -> None:
        for tile, player in self.host.players.items():
            if tile.state_control.live_catchup_override is None:
                player.set_live_catchup_enabled(tile.state_control.live_catchup_enabled(self.host.settings))

    def apply_video_fit_setting(self) -> None:
        host = self.host
        enabled = bool(host.settings.get('video_fit'))
        for tile in host.wall.tiles:
            player = host.players.get(tile)
            if player is not None:
                player.set_video_fit_tracking(enabled)

    def on_video_fit_changed(self, player) -> None:
        host = self.host
        if host._closing:
            return
        tile = host._tile_of_player(player)
        if tile is None:
            return
        if len(host.wall.tiles) < 2 or not player.video_fits_16_9:
            tile.presentation_control.sync_video_fit()
            return
        # First frames can arrive together. Resize one native pane per event
        # loop turn, using the latest player for each tile.
        if not host._pending_video_fits:
            QTimer.singleShot(0, host, self._apply_next_video_fit)
        host._pending_video_fits[tile] = player

    def _apply_next_video_fit(self):
        host = self.host
        pending = host._pending_video_fits
        if host._closing:
            pending.clear()
            return
        tile = next(iter(pending))
        player = pending.pop(tile)
        if pending:
            QTimer.singleShot(0, host, self._apply_next_video_fit)
        if host.players.get(tile) is player and tile in host.wall.tiles and player.video_fits_16_9:
            tile.presentation_control.sync_video_fit()

    def _use_default_codec(self, tile, note):
        host = self.host
        tile.codec_probe_note = f"{note}；已使用默认 H.264。"
        tile.codec_overrides["bili_codec"] = "avc"
        dialog = host._codec_dialogs.get(tile)
        if dialog is not None:
            dialog.controls.set_values(tile.codec_overrides)
        host._save_timer.start()

    def play_on(self, tile, url: str, quality: int = 0, profile: str = "web",
                 options: list | None = None, headers: dict | None = None,
                 room_id: str = "", requested_quality: int = 0,
                 source_codec: str | None = None, *, player_type, prepared=None) -> None:
        host = self.host
        TilePlayer = player_type
        if host._closing:
            # 关窗后迟到的取流回调：播放器已经 release，碰它就是野指针
            return
        if host._match_sync_holds(tile):
            return
        if getattr(host, "_tray", None) is not None and host._tray.hold_playback(tile):
            return
        if room_id and str(tile.room.get("room_id") or "") != str(room_id):
            return                    # 迟到的取流结果（格子已经换台/被换走了）
        if requested_quality and int(tile.quality) != requested_quality:
            return                    # 画质已切换，旧请求不能覆盖新流
        if prepared is not None:
            if prepared.player.state != 'playing':
                prepared.player._set_state('playing')
            prepared.activate()
            host.playback_recovery.note_bili_sources(tile, False)
            if prepared.quality_note:
                self._use_default_codec(tile, prepared.quality_note)
        if ":" in str(tile.room.get("room_id") or ""):
            tile.set_live(True)
        if options:
            discover_highest = (not tile.quality_options and host._fullscreen_tile is tile
                                and requested_quality == 10000)
            tile.set_quality_options(options)
            if prepared is None and discover_highest and host._upgrade_fullscreen_quality(tile):
                return  # 首次档位迟到：直接取最高档，不先播放旧的较低档。
            if (quality and requested_quality != AUTO_QUALITY and tile not in host._capture_quality
                    and ":" in str(tile.room.get("room_id") or "")):
                tile.quality = quality
                tile.room["quality"] = quality
        if quality:
            tile.set_actual_quality(quality)
            if (requested_quality != AUTO_QUALITY and ":" in str(tile.room.get("room_id") or "") and requested_quality != quality
                    and any(int(option["qn"]) == requested_quality for option in options or [])):
                tile.quality_button.setToolTip(
                    f"请求 {tile._quality_name(requested_quality)}，平台实际返回 {tile._quality_name(quality)}")
        if host._audio_devices is None:
            with startup_timing.step('audio_monitor'):
                self._start_audio_monitor()
        player = host.players.get(tile)
        if prepared is not None or player is None:
            if player is None:
                player = TilePlayer(tile.video, host)
            # 连接里不锁死格子：秒切之后播放器会挂到别的格子上，回调现查
            player.stateChanged.connect(
                lambda state, p=player:
                host._on_player_state(host._tile_of_player(p), state))
            player.pictureActivity.connect(
                lambda p=player: host._on_picture_activity(host._tile_of_player(p)))
            player.videoResolutionChanged.connect(
                lambda resolution, p=player: self.on_video_resolution(p, resolution))
            player.videoFitChanged.connect(lambda p=player: self.on_video_fit_changed(p))
            player.autoQualityRequested.connect(lambda qn, p=player: host._on_auto_quality(p, qn))
            player.decoderFallback.connect(lambda mode, p=player: host._on_decoder_fallback(p, mode))
            host.players[tile] = player
        fixed_quality = source_quality_option(tile.quality_options) is not None
        bili_room = str(tile.room.get('room_id', '')).isdigit()
        report_original_resolution = bili_room and (quality or tile.quality) == 10000
        grid = getattr(host.wall, 'snap_grid', None)
        player.report_video_resolution = (fixed_quality or report_original_resolution
                                          or (grid is not None and grid.wants_video_aspect(tile)))
        if fixed_quality or bili_room:
            tile.state_control.set_source_resolution('')
        player.freeze_watch = bool(host.settings.get("freeze_watch", True))
        player.set_volume_normalization(bool(host.settings.get("volume_normalization", False)), host.settings.get('volume_normalization_curve'))
        if prepared is None or player.volume != int(tile.volume):
            player.set_volume(int(tile.volume))
        if prepared is None or player.audio_channel != int(tile.audio_channel):
            player.set_audio_channel(int(tile.audio_channel))
        muted = tile.muted or is_wall_covered(tile) or bool(getattr(host, "_match_sync_active", False))
        player.set_muted(muted)
        player.set_live_catchup_enabled(tile.state_control.live_catchup_enabled(host.settings))
        # 把这一路的取流结果记在格子和播放器上：插件（录像等）要拿它去拉同一路流；
        # 播放器上那份是给「秒切」用的 —— 画面搬走时取流结果跟着一起走。
        room = tile.room or {}
        stream_codec = (source_codec if source_codec is not None else
                        bili.codec_from_profile(profile) if host._is_bili_tile(tile) else "")
        tile.stream_url = url
        tile.stream_profile = profile
        tile.stream_codec = stream_codec
        tile.stream_headers = dict(headers or TilePlayer.PROFILE_HEADERS.get(
            profile, TilePlayer.PROFILE_HEADERS["web"]))
        player.stream_url = tile.stream_url
        player.stream_profile = profile
        player.stream_codec = stream_codec
        player.stream_headers = dict(tile.stream_headers)
        player.diagnostic_room = str(room.get("room_id") or "")
        player.actual_quality = int(quality or 0)
        player.configure_auto_quality(str(room.get("room_id") or ""),
            options if tile.quality == AUTO_QUALITY and profile in OVERSEAS_PLATFORMS else [])
        try:
            if prepared is None:
                with startup_timing.step('play'):
                    player.play(url, profile, tile.stream_headers,
                                options=host.media_options(tile))
        except (RuntimeError, OSError) as error:
            tile.set_buffering(False)
            tile.set_status(str(error))
            tile.codec_probe_note = f"播放失败：{error}"
            return
        player.set_video_fit_tracking(bool(host.settings.get('video_fit')) and tile in host.wall.tiles)
        independent = tile.property('pictureInPictureIndependent') is True
        if not independent:
            host.recorder.on_resolved(tile)
            if tile in host._pending_capture:
                host._finish_pending_capture(tile)
            host._emit_stream_resolved(tile, quality)
        if getattr(host, "_tray", None) is not None and host._tray.hold_playback(tile):
            host._stop_tile(tile)
            return
        resume = getattr(host, "_match_sync_resume_pause", {}).pop(tile, None)
        if resume == str(tile.room.get("room_id") or ""):
            tile.set_paused(True)
            player.set_paused(True)
        if prepared is not None:
            self.on_player_state(tile, 'playing', prepared=True)
        # 直播起来了：即时回放该开的就在这里开，不用用户手动点
        if not independent:
            host._sync_replay_scope()

    def on_video_resolution(self, player, resolution: str) -> None:
        host = self.host
        tile = host._tile_of_player(player)
        if tile is not None and not host._closing:
            tile.state_control.set_source_resolution(resolution)
            grid = getattr(host.wall, 'snap_grid', None)
            if grid is not None and grid.wants_video_aspect(tile):
                from .pip_geometry import video_aspect
                grid.apply_video_aspect(tile, video_aspect(player))
            player.report_video_resolution = source_quality_option(tile.quality_options) is not None

    def auto_quality(self, player, quality: int) -> None:
        host = self.host
        tile = host._tile_of_player(player)
        if (host._closing or tile is None or tile.quality != AUTO_QUALITY or tile.paused
                or tile in host._resolvers or tile in host._capture_quality
                or not tile.room.get("live") or player.auto_quality is None
                or str(tile.room.get("room_id")) != player.auto_quality.room_id):
            return
        host.start_tile(tile, stream_quality=quality)

    def emit_stream_resolved(self, tile, quality: int = 0) -> None:
        """把「这一格现在播的是哪路流」告诉插件（录像等要靠它拉同一路流）。"""
        host = self.host
        room = tile.room or {}
        host.plugins.emit(
            plugin_api.EVENT_STREAM_RESOLVED,
            source=plugin_api.StreamSource(
                room_id=str(room.get("room_id") or ""),
                url=str(tile.stream_url or ""),
                quality=int(quality or 0),
                channel=str(tile.stream_profile or "web"),
                headers=dict(tile.stream_headers or {}),
                platform=str(room.get("platform") or "bilibili"),
                uname=str(room.get("uname") or ""),
                title=str(room.get("title") or ""),
            ),
            tile=tile,
        )

    def resolve_failed(self, tile, reason: str, requested_quality: int = 0,
                           *, login_required=False, retry=True, user_message='') -> None:
        host = self.host
        if host._closing:
            return                    # 关窗后迟到的取流失败：别再拉轮询线程
        if requested_quality and int(tile.quality) != requested_quality:
            return
        if not tile.room.get("live") and tile.room.get("live_known", True):
            self._show_offline(tile)
            return
        if tile in host._pending_capture:
            recording = host._pending_capture.pop(tile)
            configured = tile.room.keys() & {'_streamer_recording_height', '_streamer_recording_choice'}
            label = "指定画质" if recording and configured else "原画"
            host._record_notice(f"{label}取流失败，录制未开始：{reason}", tile.room)
            host._restore_capture_quality(tile)
            if not login_required:
                return
        if login_required:
            tile.set_buffering(False)
            if retry:
                tile.set_status(reason)
            else:
                tile.set_status("连接失败", detail=reason)
            kind = str(tile.room.get("room_id") or "").partition(":")[0]
            account = host._accounts.get(kind)
            already_warned = bool(account and account.get("_login_expired"))
            if account is not None:
                account["_login_expired"] = True
            host._render_account(load_avatar=False)
            if not already_warned:
                host._show_notice(reason, kind="warning")
            return
        tile.set_buffering(False)
        tile.set_status("连接失败", detail=user_message)
        host.playback_recovery.record_failure(tile, reason=reason, user_message=user_message)
        print(f"[取流失败] {tile.room.get('uname')}: {reason}")
        host.plugins.emit(plugin_api.EVENT_STREAM_FAILED, tile=tile, reason=reason,
                          room=dict(tile.room or {}))
        if not retry:
            return
        host.refresh_status()       # 取不到流时立刻确认是否已经下播
        if host.playback_recovery.suspected_offline(tile) is True:
            host._clear_freeze_recovery(tile)
        if tile in host._freeze_refreshed:
            host._on_picture_frozen(tile)
        elif tile.room.get("room_id") and tile.room.get("live") and not tile.paused:
            host._schedule_retry(tile)

    def _start_audio_monitor(self):
        from concurrent.futures import Future
        from PySide6.QtMultimedia import QMediaDevices

        host = self.host
        host._audio_devices = QMediaDevices(host)
        # The first WASAPI stream opens the OS default itself. Only the later
        # hotplug audit needs its ID. Never pass the window or player to the pool.
        result = host._initial_output = Future()
        host._audio_changed_pending = False

        def query():
            try:
                with startup_timing.step('audio_query'):
                    device_id = bytes(QMediaDevices.defaultAudioOutput().id())
                result.set_result(device_id)
            except Exception as error:
                result.set_exception(error)

        host._audio_devices.audioOutputsChanged.connect(self._audio_outputs_changed)
        host._audio_device_timer.start()
        QThreadPool.globalInstance().start(query)

    def _audio_outputs_changed(self):
        if self.host._initial_output is not None:
            self.host._audio_changed_pending = True
        self.check_audio_output_device()

    def check_audio_output_device(self) -> None:
        host = self.host
        if host._closing or host._audio_devices is None:
            return
        initial = getattr(host, "_initial_output", None)
        if initial is not None:
            if not initial.done():
                return
            host._initial_output = None
            # A device may have changed while the initial lookup was pending.
            # Compare with a fresh ID, and force one refresh on lookup failure.
            host._default_audio_output_id = (None if host._audio_changed_pending or initial.exception()
                                             else initial.result())
        watchdog.WATCHDOG.note("audio-query", once=True)
        device_id = bytes(host._audio_devices.defaultAudioOutput().id())
        watchdog.WATCHDOG.note("audio-ready", once=True)
        host._audio_reload.check(host, device_id)

    def on_player_state(self, tile, state: str, *, prepared=False) -> None:
        host = self.host
        if tile is None:
            return                        # 播放器已经不在任何格子上（刚被停掉）
        if not tile.room.get("room_id"):
            return
        if state == "playing":
            host.playback_recovery.cancel_retry(tile)
            if getattr(host, 'room_status', None) is not None:
                host.room_status.playback_resumed(str(tile.room['room_id']))
            tile.set_video_active(True)
            tile.set_buffering(False)
            tile.set_status("")
            player = host.players.get(tile)
            if player is not None and tile.room.get("live_from_playback"):
                host.room_status.confirm_playback_live(tile)
            tile.start_elapsed_timer()
            host.playback_recovery.reset_retry_after_playing(tile)
            if player is not None and not prepared:
                # 声道要在音频输出模块起来之后再设一次，否则会被初始化冲掉
                player.reapply_audio_channel()
            if tile.property('pictureInPictureIndependent') is not True:
                platform = host.plugins.platforms.get(tile.room.get('platform'))
                if player is not None and getattr(platform, 'capture_first_playback_cover', False):
                    host.room_images.capture_first_frame(tile.room, player)
                host.plugins.emit(plugin_api.EVENT_TILE_PLAYING, tile=tile,
                                  room=dict(tile.room or {}))
        elif state == "connecting":
            tile.set_video_active(False)
            tile.set_status("连接中…", detail=host.playback_recovery.feedback_detail(tile))
        elif state == "buffering":
            detail = host.playback_recovery.feedback_detail(tile)
            if detail:
                tile.set_status("缓冲中，正在等待直播数据…", detail=detail)
            tile.set_buffering(True)         # 卡顿时也显示缓冲动画
        elif state == "frozen":
            player = host.players.get(tile)
            if str(tile.room.get("room_id", "")).startswith("douyu:") and player is not None:
                host.plugins.emit(plugin_api.EVENT_STREAM_FAILED, tile=tile, room=dict(tile.room),
                    source_url=player.stream_url, reason="STALL")
            host._on_picture_frozen(tile)
        elif state == "error":
            host.playback_recovery.record_failure(tile)
            host._clear_freeze_recovery(tile)
            tile.set_video_active(False)
            tile.stop_elapsed_timer()
            player = host.players.get(tile)
            if str(tile.room.get("room_id", "")).startswith(("huya:", "douyu:")) and player is not None:
                host.plugins.emit(plugin_api.EVENT_STREAM_FAILED, tile=tile, room=dict(tile.room),
                    source_url=player.stream_url, reason=player.source_failure or "STALL")
            host.refresh_status()           # 断流可能来自下播，立即向接口确认
            host._schedule_retry(tile)
        else:
            tile.set_video_active(False)
            tile.stop_elapsed_timer()
        tile.raise_overlays()

    def stop_tile(self, tile, *, replacing=False) -> None:
        host = self.host
        if tile in self.switches:
            self.switches[tile].cancel()
        retiring = getattr(tile, '_retiring_output', None)
        if retiring is not None:
            retiring.resume = None
        dialog = host._codec_dialogs.get(tile)
        if dialog is not None:
            dialog.close()
        host._replay_suppressed.pop(tile, None)
        host.playback_recovery.clear_tile(tile)
        host._stream_attempts.pop(tile, None)
        player = host.players.pop(tile, None)
        if player is not None:
            if replacing and hasattr(player, 'release_for_replacement'):
                def released():
                    output, tile._retiring_output = tile._retiring_output, None
                    if output.resume is not None:
                        output.resume()

                tile._retiring_output = player.release_for_replacement(released)
            else:
                player.release()
            if tile.property('videoAdapted'):
                tile.presentation_control.sync_video_fit()
        resolver = host._resolvers.pop(tile, None)
        self._refreshing(tile, False)
        if resolver is not None:
            # 只作废、不强杀：terminate() 会带走线程本地存储和锁，主线程可能
            # 整个卡死（窗口不动也不退出，用户看到的就是「直接崩了」）
            resolver.cancel()
        self._release_platform_session(tile)
        if tile.property('pictureInPictureIndependent') is not True:
            host.plugins.emit(plugin_api.EVENT_TILE_STOPPED, tile=tile,
                              room=dict(tile.room or {}))

    def match_sync_holds(self, tile):
        host = self.host
        if not getattr(host, "_match_sync_active", False):
            return False
        return tile not in host.recorder.sessions and tile not in host._pending_capture

    def set_match_sync_playback(self, active):
        """Release hidden watching sessions and mute playback kept for recordings."""
        host = self.host
        if bool(active) == getattr(host, "_match_sync_active", False):
            return
        host._match_sync_active = bool(active)
        if active:
            saved = host._match_sync_saved = {}
            host._match_sync_resume_pause = {}
            pending = []
            for tile, player in host.players.items():
                player.set_muted(True)
                if host._match_sync_holds(tile):
                    pending.append((tile, player, str(tile.room.get("room_id") or "")))
            # Invalidate in-flight requests before they can apply to the hidden wall.
            for tile in set(host._resolvers) | set(host._retry_timers):
                if host._match_sync_holds(tile):
                    saved[tile] = (str(tile.room.get("room_id") or ""), tile.paused)
                    host._stop_tile(tile)

            def stop_next():
                if host._closing or host._match_sync_saved is not saved:
                    return
                while pending:
                    tile, player, room_id = pending.pop()
                    if (host.players.get(tile) is player and host._match_sync_holds(tile)
                            and room_id == str(tile.room.get("room_id") or "")):
                        saved[tile] = (room_id, tile.paused)
                        host._stop_tile(tile)
                        break
                if pending:
                    QTimer.singleShot(0, host, stop_next)

            if pending:
                QTimer.singleShot(0, host, stop_next)
        else:
            saved, host._match_sync_saved = getattr(host, "_match_sync_saved", {}), {}
            if host._closing:
                return
            for tile, player in host.players.items():
                player.set_muted(tile.muted or is_wall_covered(tile))
            for tile, (room_id, paused) in saved.items():
                if (tile.isVisible() and room_id == str(tile.room.get("room_id") or "")
                        and tile.room.get("live")):
                    if paused:
                        host._match_sync_resume_pause[tile] = room_id
                    host.start_tile(tile)

    def sync_tile_playback(self, *, start_visible: bool = False) -> None:
        """只让**看得见**的格子播放。

        布局从 9 格换成 6 格时，多出来的格子以前只是 ``setVisible(False)``：播放器
        一步没停，还在解码、**还在出声**（用户报「没显示出来的格子也在响」）。这里
        把当前布局放不下的停掉；已选择的可见房间按需起播，新增位置保持空白。
        """
        host = self.host
        if getattr(host, "_tray", None) is not None and host._tray.playback_suspended:
            return
        if not getattr(host, "plugins", None):
            start_visible = False       # 构造期间插件还没装好，不能在这里起流
        for tile in host.wall.tiles:
            if getattr(host, "_match_sync_active", False):
                continue
            player = host.players.get(tile)
            if tile.isVisible() or is_wall_covered(tile):
                if start_visible and player is None and tile.room.get("live"):
                    host.start_tile(tile)
            else:
                host._pending_capture.pop(tile, None)
                host.recorder.stop(tile)
                if tile not in host.recorder.sessions:
                    host._restore_capture_quality(tile)
                if (player is None and tile not in host._resolvers
                        and tile not in host._retry_timers
                        and tile not in host._freeze_retry_timers):
                    continue
                print(f"[布局] {tile.room.get('uname')} 当前布局放不下，先停播",
                      file=sys.stderr, flush=True)
                host._stop_tile(tile)

    def offline_tile(self, tile) -> None:
        """这一路下播：停掉播放（画面变黑），格子继续留给它，等重新开播自动接上。"""
        host = self.host
        host.playback_recovery.cancel_retry(tile, reset_attempts=True)
        host._pending_capture.pop(tile, None)
        host.recorder.stop(tile)
        host._stop_tile(tile)
        tile.set_offline()
        if tile not in host.recorder.sessions:
            host._restore_capture_quality(tile)
        print(f"[下播] {tile.room.get('uname')} 画面已清空，格子保留",
              file=sys.stderr, flush=True)

    def tile_of(self, room_id: str):
        host = self.host
        return next((tile for tile in host.wall.tiles
                     if str(tile.room.get("room_id") or "") == str(room_id)), None)

    def sender_tile(self):
        """发信号的那个格子；不是格子发的（定时器之类）返回 None。

        定位操作对象**别用 room_id 反查**：同一个直播间占了两个格子时（配置里
        存重了、或同一张卡片被拖上两次），反查只命中列表里第一个 —— 于是「静音
        这一格」把另一格的播放器静音了，这一格反倒还在出声，而标志是画在自己
        身上的、照样亮着。用户报的「开这格静音，旁边那格声音不对」就是这个。
        这些信号都是直接连接的，sender() 可靠；反查只留作兜底。
        """
        host = self.host
        sender = host.sender()
        return sender if isinstance(sender, Tile) else None

    def tile_of_player(self, player):
        """播放器现在挂在哪个格子上（格子换位置之后连接不用重接，靠这个现查）。"""
        host = self.host
        for tile, candidate in host.players.items():
            if candidate is player:
                return tile
        return None

    def on_tile_clicked(self, room: dict) -> None:
        # 信号带过来的字典是副本，用房间号比较（不能比较对象身份）
        host = self.host
        room_id = str(room.get("room_id") or "")
        host.sidebar.watch_history.select(room_id)
        for tile in host.wall.tiles:
            tile.set_focused(bool(room_id) and str(tile.room.get("room_id") or "") == room_id)
        host.sidebar.select_room(room)

    def on_volume_changed(self, room: dict, value: int) -> None:
        host = self.host
        tile = host._sender_tile() or host._tile_of(str(room.get("room_id")))
        player = host.players.get(tile) if tile is not None else None
        if player is not None:
            player.set_volume(value)
        host._save_timer.start()       # 滑块停下 700ms 后保存每个格子的音量

    def on_audio_changed(self, room: dict, value: int) -> None:
        host = self.host
        tile = host._sender_tile() or host._tile_of(str(room.get("room_id")))
        player = host.players.get(tile) if tile is not None else None
        if player is not None:
            player.set_audio_channel(value)
            # 播放中的这一路要等音频输出模块起来后再补一次，否则会被初始化冲掉
            player.reapply_audio_channel()
        host._save_timer.start()       # 声道属于格子，和音量一起记住

    def on_quality_changed(self, room: dict, quality: int) -> None:
        # 注意：Qt 信号传过来的 dict 是副本，必须写回格子自己的字典
        host = self.host
        tile = host._sender_tile() or host._tile_of(str(room.get("room_id")))
        if tile is None:
            return
        if tile in host._capture_quality:
            return
        tile.room.pop('_streamer_pending_height', None)
        tile.room.pop('_entry_pending_height', None)
        current = host.players.get(tile)
        previous_quality = tile.room.get("quality") or getattr(current, 'actual_quality', 0) or quality
        tile.quality = quality
        tile.room["quality"] = quality
        host._save_timer.start()
        if tile.room.get("live"):
            player = host.players.get(tile)
            if (player is not None and player.stream_profile in OVERSEAS_PLATFORMS
                    and player._media is not None and player.state in ("playing", "buffering")
                    and any(int(item["qn"]) == player.actual_quality
                            for item in tile.quality_options)
                    and quality in (AUTO_QUALITY, player.actual_quality)):
                # 自动是画质策略；沿用正在播放的档位，避免点击时停掉原生解码器。
                # 锁定当前档也只需关掉策略。其他手选档位仍走正常换流流程。
                previous = host._resolvers.pop(tile, None)
                if previous is not None:
                    previous.cancel()
                player.configure_auto_quality(str(tile.room["room_id"]),
                    tile.quality_options if quality == AUTO_QUALITY else [])
                tile.set_actual_quality(player.actual_quality)
                return
            self._user_switch(tile, previous_quality, stream_quality=quality)

    def on_mute_changed(self, room: dict, muted: bool) -> None:
        host = self.host
        tile = host._sender_tile() or host._tile_of(str(room.get("room_id")))
        player = host.players.get(tile) if tile is not None else None
        if player is not None:
            player.set_muted(muted or is_wall_covered(tile) or bool(getattr(host, "_match_sync_active", False)))
        host._save_timer.start()       # 静音也是格子状态，和音量一起记住

    def audit_audio(self) -> None:
        """保持每格的独立音量、静音和声道。"""
        host = self.host
        suspended = getattr(host, "_match_sync_active", False)
        for tile in host.wall.tiles:
            player = host.players.get(tile)
            if player is not None and tile.room.get("room_id"):
                player.sync_audio(int(tile.volume), bool(tile.muted or suspended or is_wall_covered(tile)),
                                  int(tile.audio_channel))

    def on_reload(self, room: dict) -> None:
        host = self.host
        tile = host._sender_tile() or host._tile_of(str(room.get("room_id")))
        if tile is not None:
            host._clear_freeze_recovery(tile)
            if host._is_bili_tile(tile) and tile.codec_probe_note:
                tile.codec_probe_note = ""
            if not query_unknown_status(host, tile):
                self._user_switch(tile, tile.quality)

    def on_pause_toggled(self, room: dict) -> None:
        host = self.host
        tile = host._sender_tile() or host._tile_of(str(room.get("room_id")))
        if tile is None:
            return
        if (view := getattr(tile, '_replay_view', None)) is not None and view.in_history:
            view.toggle_pause()
            return
        paused = not tile.paused
        if paused and tile in self.switches:
            self.switches[tile].cancel()
        tile.set_paused(paused)
        resolver = host._resolvers.get(tile)
        if paused and resolver is not None:
            host._resolvers.pop(tile, None)
            resolver.cancel()
            self._refreshing(tile, False)
            tile.codec_reconnect_pending = True
            tile.codec_probe_note = "探测已暂停；恢复播放时重新探测，当前流保持暂停。"
        if not paused and getattr(tile, "codec_reconnect_pending", False):
            host.start_tile(tile)
            return
        player = host.players.get(tile)
        if player is not None:
            player.set_paused(paused)
            if (not paused and str(tile.room["room_id"]).isdigit() and player.state == "playing"
                    and tile in host.playback_recovery.retry_count):
                host.playback_recovery.reset_retry_after_playing(tile)
        print(f"[暂停] {tile.room.get('uname')} -> {'暂停' if paused else '继续'}",
              file=sys.stderr, flush=True)
