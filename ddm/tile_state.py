"""Tile state; mutable state and Qt ownership stay with Tile."""
import time
from PySide6.QtCore import QSignalBlocker
from PySide6.QtGui import QAction, QPixmap
from PySide6.QtWidgets import QMenu
from .auto_quality import AUTO_QUALITY, OVERSEAS_PLATFORMS
from .config import DEFAULT_SETTINGS, VIDEO_DANMAKU_SETTING_KEYS, video_danmaku_overrides
from .quality_labels import compact_quality_label, distinguish_quality_labels
from .streamer_defaults import source_quality_option
from .widget_support import QUALITY_CHOICES, QUALITY_NAMES, WATCHING_TEXT, _repolish


class TileState:
    def __init__(self, host):
        self.host = host
        self.ad_preview = None
        self.source_resolution = ''
        self.pending_grid_aspect = None
        self.live_catchup_override: bool | None = None

    def live_catchup_enabled(self, settings: dict) -> bool:
        if self.live_catchup_override is not None:
            return self.live_catchup_override
        return bool(settings.get("bili_live_catchup", DEFAULT_SETTINGS["bili_live_catchup"]))

    def restore_video_danmaku(self, enabled: bool | None = None) -> None:
        host = self.host
        room = host.room
        rid = str(room.get("room_id") or "")
        if rid:
            if enabled is None:
                enabled = host.room_danmaku_switches.setdefault(
                    rid, bool(room.get("video_danmaku_enabled", True)))
            room["video_danmaku_enabled"] = enabled
        else:
            saved = room.pop("video_danmaku_enabled", False)
            if enabled is None:
                enabled = bool(saved)
        if host.danmaku_button.isChecked() != enabled:
            with QSignalBlocker(host.danmaku_button):
                host.danmaku_button.setChecked(enabled)
            self.apply_video_danmaku_enabled(enabled)

    def set_room(self, room: dict | None, cover: QPixmap | None = None, *,
                 danmaku_enabled: bool | None = None) -> None:
        """换这一个格子播放的房间；音量和静音属于格子，不跟着房间移动。"""
        host = self.host
        self.pending_grid_aspect = None
        host.volume_feedback.hide()
        host.save_clip_button.set_export_state('idle')
        self.live_catchup_override = None
        host.room = dict(room or {})
        bar = getattr(host, 'intimacy_bar', None)
        if bar is not None:
            bar.clear_view()
        volume = host.room.pop('_streamer_initial_volume', None)
        if volume is not None:
            host.volume = volume
        controls = getattr(host, '_plugin_controls', None)
        if controls is not None:
            controls.set_room(host.room)
        host.codec_probe_note = ""
        host.codec_reconnect_pending = False
        host.reload_button.set_refreshing(False)
        host.reload_button.setEnabled(True)
        host.reload_button.setToolTip('重新连接这一路')
        host.video_danmaku.clear()
        host.clear_translation_caption()
        host.quality_options = []          # 换平台/直播间后不能沿用上一个房间的档位
        self.source_resolution = ''
        host.actual_quality = 0
        host.stream_url = ""
        host.stream_headers = {}
        host.set_recording_state("")
        empty = not host.room.get("room_id")
        host.setProperty("empty", empty)
        _repolish(host)
        host.set_controls_visible(False)
        host.set_paused(False)
        self.set_ad_waiting(False)
        host.set_video_active(False)
        host.set_buffering(False)
        self.restore_video_danmaku(danmaku_enabled)
        host._layout_areas()

        if empty:
            # 平台画质编号属于房间，空格子不能把它作为分辨率显示或继续保存。
            host.quality = 250
            self.sync_quality_button()
            host._layout_controls()
            host._cover_source = None
            host.title_badge.set_text("", "")
            host.title_badge.setVisible(False)
            host.stream_badge.setVisible(False)
            host.set_status("拖入直播间")
            return

        host.room["volume"] = host.volume
        host.room["muted"] = host.muted
        host._sync_stream_badge()
        host._cover_source = cover if cover is not None else host.room.get("cover")
        host.title_badge.set_text(host.room.get("uname", ""), host.room.get("title", ""))
        host.title_badge.setVisible(bool(host.room.get("uname")) and host._overlay_visible)
        host._refresh_badge()
        host.quality = int(host.room.get("quality", AUTO_QUALITY
            if str(host.room.get("room_id", "")).partition(":")[0] in OVERSEAS_PLATFORMS else 250))
        # 声道和音量 / 静音一样属于**格子**，不跟着房间走：换台不该把用户调好的
        # 「只播左 / 只播右」丢掉。房间自带的那份只在第一次上墙时用（_prepare_room）。
        host.room["audio_channel"] = host.audio_channel
        self.sync_quality_button()
        host.volume_slider.blockSignals(True)
        host.volume_slider.setValue(host.volume)
        host.volume_slider.blockSignals(False)
        host.volume_label.setText(str(host.volume))
        host.volume_button.set_state(host.muted, host.volume, host.audio_channel)
        if volume is not None:
            host._sync_vertical_volume()
        host.set_status("" if host.room.get("live") else "未开播")
        host.stop_elapsed_timer()
        if host.room.get("live"):
            host.start_elapsed_timer()
        host._layout_cover()

    def toggle_video_danmaku(self, enabled: bool) -> None:
        host = self.host
        if rid := str(host.room.get("room_id") or ""):
            host.room_danmaku_switches[rid] = bool(enabled)
            host.room["video_danmaku_enabled"] = bool(enabled)
        self.apply_video_danmaku_enabled(enabled)
        host.videoDanmakuChanged.emit(enabled)

    def apply_video_danmaku_enabled(self, enabled: bool) -> None:
        host = self.host
        host.danmaku_button.setToolTip("关闭画面弹幕（默认 B）" if enabled
                                       else "开启画面弹幕（默认 B）")
        host.video_danmaku.set_enabled(enabled)
        if getattr(host, "_overlay_ready", False):
            host.raise_overlays()
            # Creating the layered danmaku HWND can expose Qt's rectangular
            # backing masks; restore native overlay contours after it settles.
            host._mask_refresh_timer.start(0)

    def change_video_danmaku_settings(self, values: dict) -> None:
        host = self.host
        global_values = dict(values)
        if host.video_danmaku_overrides is not None:
            for key in VIDEO_DANMAKU_SETTING_KEYS:
                if key in global_values:
                    host.video_danmaku_overrides[key] = global_values.pop(key)
        host._video_danmaku_global_settings.update(global_values)
        host.apply_video_danmaku_settings()
        host.videoDanmakuSettingsChanged.emit(global_values)

    def apply_video_danmaku_settings(self, settings=None) -> None:
        host = self.host
        if settings is not None:
            host._video_danmaku_global_settings = dict(settings)
            host.video_danmaku.surface_control.set_obs_capture(settings.get('danmaku_obs_capture') is True)
        effective = {**host._video_danmaku_global_settings, **(host.video_danmaku_overrides or {})}
        host.video_danmaku.apply_settings(effective)
        menu = host._danmaku_settings_menu
        if menu is not None:
            menu.apply_settings(effective, independent=host.video_danmaku_overrides is not None)

    def set_video_danmaku_independent(self, enabled: bool) -> None:
        host = self.host
        host.video_danmaku_overrides = (
            video_danmaku_overrides(host._video_danmaku_global_settings) if enabled else None)
        host.apply_video_danmaku_settings()
        host.videoDanmakuSettingsChanged.emit({})

    def capture_clicked(self):
        host = self.host
        if host._capture_mode == 'combined':
            host.recording_button.open_actions(host, host._recording_state == 'record',
                                               host._instant_replay, host._recording_pending)
        elif host._capture_mode == 'replay':
            host.instantReplayRequested.emit()
        else:
            host.recordingRequested.emit()

    def set_recording_state(self, state, *, managed, combined, replay_only, caching, pending):
        host = self.host
        host._capture_mode = 'combined' if combined else 'replay' if replay_only else 'record'
        host._instant_replay = caching
        host._recording_pending = pending
        host._recording_state = state
        button = host.recording_button
        button.setProperty("managedRecording", managed)
        button.setProperty("recording", state == "record")
        button.setEnabled(not managed)
        host._update_recording_button()
        _repolish(button)

    def set_recording_elapsed(self, text: str) -> None:
        """更新「● REC」旁边的已录制时长；空串就把标签收起来。"""
        host = self.host
        if not hasattr(host, "recording_time"):
            return
        host.recording_time.setText(text)
        host._layout_bottom_controls()

    def set_recording_available(self, available: bool) -> None:
        """两项都不可用时，隐藏共用入口和保存按钮。"""
        host = self.host
        host._recording_available = bool(available)
        host._update_recording_button()

    def update_recording_button(self, *, layout: bool = True) -> None:
        host = self.host
        if not hasattr(host, "recording_button"):
            return
        button = host.recording_button
        available = getattr(host, "_recording_available", True)
        button.setVisible(available)
        host.save_clip_button.setVisible(available and host._instant_replay)
        state = host._recording_state
        managed = button.property('managedRecording')
        button.setProperty('replayOnly', state == 'cache')
        if managed:
            action = '录制由「主播监控」管理'
        elif host._capture_mode == 'combined':
            action = '选择录制或即时回放'
        elif host._capture_mode == 'replay':
            action = '关闭即时回放' if host._instant_replay else '开启即时回放'
        else:
            action = '取消录制请求' if host._recording_pending else '停止录制这一路' if state == 'record' else '开始录制这一路'
        status = '录制中，' if state == 'record' else ''
        if host._instant_replay:
            status += '即时回放缓存中，'
        button.setAccessibleName(status + action)
        button.setToolTip(status + action)
        label = '● IR' if state == 'cache' else '● REC'
        if managed and not state:
            label = '● 监控'
        narrow = host.width() < 320
        compact = host.width() < 300
        if compact:
            label = label.removeprefix('● ')
        expands = host._capture_mode == 'combined' and not managed
        button.setProperty('captureMenu', expands)
        # Reserve less text padding for the chevron on the 36 px compact button.
        padding = '\u2002' if compact else '\u2003'
        button.setText(label + (padding if expands else ''))
        normal = 72 if expands else 64
        button.setFixedWidth(36 if compact else 56 if narrow else normal)
        button.update()
        if layout:
            host._layout_bottom_controls()

    def set_video_active(self, active: bool) -> None:
        host = self.host
        host._player_active = active
        if not active and getattr(host, 'activity_badge', None) is not None:
            host.activity_badge.display([])
        host.presentation_control.sync_video_fit()
        host.video_danmaku.set_active(active or self._showing_replay())
        host.cover.setVisible(not active)
        host._layout_cover()
        if active:
            host.spinner.stop()
            host._connecting = False
        else:
            host.pause_overlay.stop()
        host.raise_overlays()

    def set_status(self, text: str, *, detail: str = '') -> None:
        host = self.host
        host._status_text = text
        host._status_detail = detail
        host._connecting = text.startswith("连接中")
        host._sync_status_label()
        if self._showing_replay():
            return
        if detail:
            host.spinner.start()
            host._layout_areas()
            host._layout_cover()
        elif not host._player_active:
            if host._connecting:
                host.spinner.start()
            else:
                host.spinner.stop()
            host._layout_cover()              # 让封面文字随状态刷新（连接时不显示文字）
        elif not host._buffering:
            host.spinner.stop()

    def set_offline(self) -> None:
        """下播：画面清成黑的，格子继续留给这个直播间。"""
        host = self.host
        self.live_catchup_override = None
        host.room["live"] = False
        host._cover_source = None
        host.set_video_active(False)
        host.set_buffering(False)
        host.set_paused(False)
        host.stop_elapsed_timer()
        host._refresh_badge()
        host.stream_badge.set_offline()
        host.set_status("已下播")
        # The cover already hides the last frame; let Qt coalesce the clearing
        # with pending startup/layout paints instead of flushing the whole wall.
        host.video.update()

    def set_buffering(self, active: bool) -> None:
        """卡顿/缓冲中：显示缓冲动画（和连接时同一套样式）。"""
        host = self.host
        host._connecting = active
        host._buffering = bool(active)
        host._sync_status_label()
        if active and not self._showing_replay():
            host.spinner.start()
        else:
            host.spinner.stop()
        if not host._player_active:
            host._layout_cover()

    def set_ad_waiting(self, active: bool) -> None:
        host = self.host
        if not active and self.ad_preview is not None:
            self.ad_preview.close()
            self.ad_preview = None
        if not host.spinner.set_ad_waiting(active):
            return
        if not self._showing_replay():
            if active or host._status_detail or host._buffering or (host._connecting and not host._player_active):
                host.spinner.start()
            else:
                host.spinner.stop()
        host._layout_areas()

    def set_ad_remaining(self, seconds: int | None) -> None:
        if self.host.spinner.set_ad_remaining(seconds):
            self.host._layout_areas()

    def set_ad_media(self, source) -> None:
        if not self.host.spinner.ad_waiting:
            return
        from .ad_preview import AdPreview
        url = AdPreview.media_url(source)
        if self.ad_preview is None:
            if not url:
                return
            self.ad_preview = AdPreview(self.host)
        self.ad_preview.set_source(url, source["position"] if url else 0)

    def sync_status_label(self) -> None:
        """底栏保留空白布局区域；状态仍用于封面、加载图形及内部判断。"""
        host = self.host
        host.status_label.setText("")
        host.spinner.set_text(f'{host._status_text}\n{host._status_detail}'
                              if host._status_detail else '连接中…')

    def set_paused(self, paused: bool) -> None:
        host = self.host
        host.paused = bool(paused)
        if self._showing_replay():
            return
        host.pause_button.set_paused(host.paused)
        host.video_danmaku.set_paused(host.paused)
        if host.paused and host._player_active:
            host.pause_overlay.start()
            host.pause_overlay.raise_()
        else:
            host.pause_overlay.stop()
        host._update_quick_danmaku_mask()
        host._layout_controls()

    def _showing_replay(self):
        view = self.host._replay_view
        return view is not None and view.in_history

    def set_live(self, live: bool, viewers: str = "") -> None:
        host = self.host
        previous_live = host.room.get("live")
        host.room["live"] = live
        if viewers:
            host.room["viewers"] = viewers
        if not live:
            host.room.pop("online", None)      # 下播后旧的在线人数不能再留着显
            host.stop_elapsed_timer()
        host._refresh_badge()
        if previous_live != live:
            host._layout_cover()

    def set_uname_title(self, uname: str, title: str) -> None:
        """补上主播名/标题：启动占位后由状态刷新补齐（悬停浮标显示用）。"""
        host = self.host
        host.room["uname"] = uname or ""
        host.room["title"] = title or ""
        if (host.title_badge.uname, host.title_badge.title) == (host.room["uname"], host.room["title"]):
            return
        host.title_badge.set_text(host.room["uname"], host.room["title"])
        host.presentation_control.layout_status_badges()
        if host._overlay_visible:
            host._update_quick_danmaku_mask()

    def set_watched(self, watched_text: str) -> None:
        """实时在线人数（高能榜 onlineNum，和 B 站页面一致）。"""
        host = self.host
        if watched_text:
            host.room["online"] = watched_text
        host._refresh_badge()

    def refresh_badge(self) -> None:
        host = self.host
        supports_count = str(host.room.get("room_id", "")).isdigit()
        watched = (host.room.get("online") or "") if supports_count else ""
        popularity = (host.room.get("viewers") or "") if supports_count else ""
        live = bool(host.room.get("live"))
        # 优先显示实时在线人数；还没拉到就别拿人气值顶上（那个数看着很像异常）
        host.stream_badge.set_state(live, watched or (WATCHING_TEXT if live and supports_count else ""))
        # 悬停才露（和控制条同步）；不然一屏好几格的 LIVE 一直挂着太吵。
        # 宽度够不够同时放下它和控制条，交给 _sync_stream_badge() 一起算
        host.presentation_control.layout_status_badges()
        if host._overlay_visible:
            host._update_quick_danmaku_mask()
        if not supports_count:
            host.stream_badge.setToolTip("直播中" if live else "未开播")
        elif watched and popularity:
            host.stream_badge.setToolTip(f"{watched} 人在线 · 人气 {popularity}")
        elif watched:
            host.stream_badge.setToolTip(f"{watched} 人在线")
        elif live and popularity:
            host.stream_badge.setToolTip(f"正在获取在线人数…（当前人气 {popularity}）")
        elif live:
            host.stream_badge.setToolTip("正在获取在线人数…")
        elif popularity:
            host.stream_badge.setToolTip(f"人气 {popularity}")

    def quality_text(self) -> str:
        host = self.host
        if not host.room.get("room_id"):
            return "画质"
        if source_quality_option(host.quality_options) is not None:
            return self.source_resolution or host._quality_name(0, short=True)
        if host.quality == AUTO_QUALITY:
            return "自动" + (" · " + host._quality_name(host.actual_quality, short=True)
                           if host.actual_quality else "")
        return host._quality_name(host.actual_quality or host.quality, short=True)

    def _quality_display(self, item):
        host = self.host
        bili = str(host.room.get('room_id', '')).isdigit()
        active_qn = host.actual_quality or host.quality
        actual = self.source_resolution if bili and int(item['qn']) == active_qn else ''
        return compact_quality_label(item, bili=bili, actual_resolution=actual)

    def quality_name(self, qn: int, *, short: bool = False) -> str:
        host = self.host
        if qn == AUTO_QUALITY:
            return "自动" if short else "自动（根据网络选择流畅的最高画质）"
        for item in host.quality_options:
            if int(item.get("qn") or 0) == int(qn):
                return self._quality_display(item) if short else str(item.get("desc") or item.get("label") or qn)
        if ":" in str(host.room.get("room_id") or ""):
            return "最高可用" if int(qn) == 10000 else "获取画质…"
        name = QUALITY_NAMES.get(int(qn), f"{qn}P")
        return self._quality_display({'qn': qn, 'desc': name}) if short else name

    def quality_choices(self) -> list[tuple[str, int]]:
        """优先用接口给的档位：直播间只提供哪些，菜单里就只留哪些。"""
        host = self.host
        if not host.room.get("room_id") or source_quality_option(host.quality_options) is not None:
            return []
        options = host.quality_options
        if not options and ":" in str(host.room.get("room_id") or ""):
            return []                     # 接口返回前不展示 B 站的固定画质菜单
        options = options or [{'qn': qn, 'desc': label} for label, qn in QUALITY_CHOICES]
        labels = distinguish_quality_labels([self._quality_display(item) for item in options], options)
        return [(label, int(item['qn'])) for label, item in zip(labels, options)]

    def set_quality_options(self, options: list, *, allow_empty: bool = False) -> None:
        host = self.host
        if not options and not allow_empty:
            return
        host.quality_options = [dict(item) for item in options]
        self.sync_quality_button()
        host._layout_controls()

    def sync_quality_button(self) -> None:
        host = self.host
        fixed = source_quality_option(host.quality_options) is not None
        host.quality_button.setText(host._quality_text())
        host.quality_button.setEnabled(not fixed and not getattr(host, 'quality_locked', False))
        host.quality_button.setToolTip(self.source_quality_tooltip() if fixed else "选择这一路的画质")

    def source_quality_tooltip(self) -> str:
        return (f"实际分辨率 {self.source_resolution} · " if self.source_resolution else "") + "画质由播放源决定"

    def set_source_resolution(self, resolution: str) -> None:
        host = self.host
        if self.source_resolution == resolution:
            return
        fixed = source_quality_option(host.quality_options) is not None
        if not fixed and not str(host.room.get('room_id', '')).isdigit():
            return
        self.source_resolution = resolution
        if fixed:
            self.sync_quality_button()
        else:
            host.quality_button.setText(host._quality_text())
        host._layout_controls()

    def set_actual_quality(self, quality: int) -> None:
        """接口实际给的画质（未登录时通常只有 720P）。"""
        host = self.host
        actual = int(quality or 0)
        fixed = source_quality_option(host.quality_options) is not None
        if not fixed and host.actual_quality != actual:
            self.source_resolution = ''
        host.actual_quality = actual
        host.quality_button.setText(host._quality_text())
        host._layout_controls()
        if fixed:
            host.quality_button.setToolTip(self.source_quality_tooltip())
        elif ":" in str(host.room.get("room_id") or ""):
            host.quality_button.setToolTip(("自动画质，当前：" if host.quality == AUTO_QUALITY else "")
                                          + host._quality_name(host.actual_quality))
        elif host.actual_quality and host.actual_quality < host.quality:
            host.quality_button.setToolTip(
                f"请求 {host._quality_name(host.quality)}，"
                f"实际 {host._quality_name(host.actual_quality)}"
                f"（该直播间/当前账号最高只提供这一档）")
        else:
            host.quality_button.setToolTip("选择这一路的画质")

    def open_quality_menu(self, *, menu_type) -> None:
        QMenu = menu_type
        host = self.host
        choices = host._quality_choices()
        if not choices:
            return
        menu = QMenu(host)
        from .playback_material import style_menu
        style_menu(menu, host.controls.property('playbackGlassOpacity'))
        menu.setToolTipsVisible(True)
        for name, value in choices:
            action = QAction(name, menu)
            action.setToolTip(host._quality_name(value))
            action.setCheckable(True)
            action.setChecked(value == host.quality)
            action.triggered.connect(lambda _checked=False, v=value: host.set_quality(v))
            menu.addAction(action)
        host.quality_button.set_popup_open(True)
        try:
            menu.exec(host.quality_button.mapToGlobal(host.quality_button.rect().bottomLeft()))
        finally:
            host.quality_button.set_popup_open(False)
            menu.deleteLater()

    def set_quality(self, value: int) -> None:
        host = self.host
        if getattr(host, "quality_locked", False) and value != host.quality:
            return
        host.quality = value
        host.actual_quality = 0
        if source_quality_option(host.quality_options) is None:
            self.source_resolution = ''
        host.quality_button.setText(host._quality_text())
        if source_quality_option(host.quality_options) is None:
            host.quality_button.setToolTip("选择这一路的画质")
        host._layout_controls()
        host.qualityChanged.emit(host.room, value)

    def toggle_mute(self) -> None:
        host = self.host
        host.set_muted(not host.muted)
        host.show_audio_feedback()

    def set_muted(self, muted: bool) -> None:
        host = self.host
        host.muted = bool(muted)
        host.room["muted"] = host.muted
        host.volume_button.set_state(muted, host.volume, host.audio_channel)
        host._layout_controls()
        host.muteToggled.emit(host.room, muted)

    def set_volume(self, value: int) -> None:
        host = self.host
        value = max(0, min(100, int(value)))
        host.volume = value
        host.room["volume"] = value
        host.volume_label.setText(str(value))
        host.volume_button.set_state(host.muted, value, host.audio_channel)
        host._sync_vertical_volume()
        if host.volume_slider.value() != value:
            host.volume_slider.blockSignals(True)
            host.volume_slider.setValue(value)
            host.volume_slider.blockSignals(False)
        host.volumeChanged.emit(host.room, value)
        if host.muted and value > 0:
            # Apply the new level before making the player's audio audible.
            host.set_muted(False)

    def sync_vertical_volume(self) -> None:
        host = self.host
        blocked = host.vertical_volume.blockSignals(True)
        host.vertical_volume.setValue(host.volume)
        host.vertical_volume.blockSignals(blocked)
        host.vertical_volume_label.setText(str(host.volume))

    def sync_audio_ui(self) -> None:
        """按自己的 volume / muted / audio_channel 重画音量条（不发信号）。

        「秒切」把音量 / 静音 / 声道在对调的两个格子之间换了位，但只改了
        ``self.volume`` 这几个值、没重画控件 —— 用户看到的就是「音量条跟着画面
        跑过去，跟实际听到的声音对不上」。
        """
        host = self.host
        host._sync_vertical_volume()
        if host.volume_slider.value() != host.volume:
            host.volume_slider.blockSignals(True)
            host.volume_slider.setValue(host.volume)
            host.volume_slider.blockSignals(False)
        host.volume_label.setText(str(host.volume))
        host.volume_button.set_state(host.muted, host.volume, host.audio_channel)
        host._layout_controls()

    def elapsed_visible(self) -> bool:
        """直播时长浮标该不该露出来。

        和顶部的 LIVE 浮标、标题、控制条一起自动隐藏。
        """
        host = self.host
        return bool(not host.property('pictureInPicture') and host._overlay_visible
                    and getattr(host, "_elapsed_timer", None) is not None
                    and host._elapsed_timer.isActive()
                    and host.room.get("live")
                    and host.room.get("live_start_ts"))

    def refresh_elapsed(self) -> None:
        host = self.host
        start = int(host.room.get("live_start_ts") or 0)
        if not start or not host.room.get("live"):
            self.stop_elapsed_timer()
            return
        seconds = max(0, int(time.time()) - start)
        hours, rest = divmod(seconds, 3600)
        minutes, secs = divmod(rest, 60)
        text = f"{hours}:{minutes:02d}:{secs:02d}"
        previous_width = host.time_badge.width()
        host.time_badge.set_text(text)
        if host._overlay_visible:
            if host.time_badge.isHidden() or host.time_badge.width() != previous_width:
                host.presentation_control.layout_status_badges()
            host._update_quick_danmaku_mask()

    def start_elapsed_timer(self) -> None:
        host = self.host
        if host.room.get("live_start_ts"):
            host._elapsed_timer.start()
            host._refresh_elapsed()

    def stop_elapsed_timer(self) -> None:
        host = self.host
        host._elapsed_timer.stop()
        if not host.time_badge.isHidden():
            host.presentation_control.layout_status_badges()
            host._update_quick_danmaku_mask()
