"""Recording/replay policy and tile state; the host owns sessions and shutdown."""
import time
from dataclasses import dataclass
from datetime import datetime
from weakref import ref
from shiboken6 import isValid
from . import bili
from .recording_schedule import WEEKDAYS, plan_hint
from .recording_session import BackgroundRecordingSource
from .room_artwork import room_platform
from .tile_menu_sources import TileMenuAction
from .wall_replay_settings import cache_minutes, use_memory
from .streamer_defaults import (QUALITY_LABELS, monitored_streamers, quality_tiers, room_defaults, source_quality_option,
                                streamer_profile_group)


MONITOR_STATES = ('recording', 'reconnecting', 'preparing', 'stopping', 'failed', 'monitoring')


@dataclass(frozen=True)
class MonitorEntry:
    room_id: str
    name: str
    state: str
    platform: str = ''
    account_id: str = ''
    display_room_id: str = ''
    started_at: float = 0.0
    profile_group: tuple | None = None
    live: bool | None = None
    schedule_hint: str = ''


class CaptureControl:
    def __init__(self, host):
        self.host = host
        self.waiting_for_cache = set()

    def replay_scope(self) -> str:
        """即时回放的适用范围：``recorded``（只跟录制走）或 ``all``（所有格子）。"""
        host = self.host
        scope = str(host.settings.get("recording_replay_scope", "recorded") or "")
        return scope if scope in ("recorded", "all") else "recorded"

    def recording_enabled(self) -> bool:
        """录制功能总开关。关掉时不起新录制，已经在录的正常收尾。"""
        host = self.host
        return bool(host.settings.get("recording_enabled", True))

    def sync_recording_switch(self) -> None:
        """更新录制和回放共用入口，关闭录制时正常收尾。

        停的是**正常收尾**（走 recorder.stop()，已录到的分段照样导出成文件），
        不是丢弃 —— 关开关的意图是「不想再录了」，不是「把刚才录的删掉」。
        """
        host = self.host
        enabled = host._recording_enabled()
        auto_recording = getattr(host, 'auto_recording', None)
        if auto_recording is not None:
            auto_recording.settings_changed()
            self.sync_follow_monitored_rooms()
        if not enabled:
            pending = list(host._pending_capture)
            host._pending_capture.clear()
            for tile in pending:
                host._restore_capture_quality(tile)
        for tile in host.wall.tiles:
            self.sync_tile_recording(tile)
            if enabled:
                continue
            session = host.recorder.sessions.get(tile)
            if session is not None and session.recording:
                self.stop_recording(tile, session)

    def replay_enabled(self) -> bool:
        """即时回放总开关；关掉时既不开缓存，也不提供「保存最近 N 分钟」。"""
        host = self.host
        # Memory replay taps the live player. Only disk replay needs recorder segments.
        return bool(host.settings.get("recording_replay_enabled", True)) and (
            use_memory(host.settings) or host.recorder.supports_replay)

    def _replay_minutes(self, tile):
        wall = getattr(self.host, 'wall_replay', None)
        if wall is None:
            return cache_minutes(self.host.settings.get('recording_replay_minutes'))
        return wall.instant_minutes(str(tile.room.get('room_id') or ''))

    def replay_max_tiles(self) -> int:
        """``all`` 时最多给几格开缓存；<= 0 表示不限制。"""
        host = self.host
        try:
            return int(host.settings.get("recording_replay_max_tiles", 3))
        except (TypeError, ValueError):
            return 3

    def drop_pure_caches(self, *, preserve_manual: bool = False) -> None:
        """停掉所有「纯缓存」会话；录制中的留着 —— 它本来就在写分段。"""
        host = self.host
        for tile in host.wall.tiles:
            session = host.recorder.sessions.get(tile)
            if (session is not None and not session.recording and
                    not (preserve_manual and getattr(session, "manual_replay", False))):
                host.recorder.stop(tile)

    def sync_replay_scope(self) -> None:
        """按「即时回放总开关 + 范围」自动开 / 关各格的缓存。

        ``recorded``：手动开启，录制时自动提供回放。保留手动缓存，停止自动缓存。
        ``all``：按格子上限自动开启。内存缓存复用播放器，磁盘模式额外取流，
        直接调用 recorder.start() 避免触发完整录制的原画锁定。
        """
        host = self.host
        host.wall_replay.sync_storage()
        if use_memory(host.settings):
            host._drop_pure_caches()
        host.wall_replay.sync(sync_disk=True)

    def sync_disk_replay(self):
        host = self.host
        wall = host.wall_replay
        if not host._replay_enabled():
            # 总开关关闭时，所有纯缓存都停止；完整录制继续。
            host._drop_pure_caches()
            return
        automatic = host._replay_scope() == 'all'
        limit = host._replay_max_tiles()
        cached = 0
        for tile in host.wall.tiles:
            session = host.recorder.sessions.get(tile)
            if session is None:
                continue
            room = str(tile.room.get('room_id') or '')
            session.settings['recording_replay_minutes'] = wall.instant_minutes(room)
            if session.recording:
                continue
            if not session.manual_replay and room not in wall.auto_instant and (
                    not automatic or room in wall.auto_history):
                host.recorder.stop(tile)
            else:
                cached += 1
        if not str(host.settings.get("recording_dir") or "").strip():
            return
        # Explicit room choices are considered first, even beyond the global tile limit.
        for tile in sorted(host.wall.tiles, key=lambda t: str(t.room.get('room_id')) not in wall.auto_instant):
            room = str(tile.room.get('room_id') or '')
            if tile in host.recorder.sessions or tile in host._pending_capture:
                continue
            if host._replay_suppressed.get(tile) == room or room in wall.stopped_instant:
                continue
            if room not in wall.auto_instant and (not automatic or room in wall.auto_history
                                                 or (limit > 0 and cached >= limit)):
                continue
            if not room or not tile.room.get('live') or not tile.stream_url:
                continue
            if tile.property('pictureInPictureTemporary') or (room not in wall.auto_instant and not tile.isVisible()):
                continue
            if host.recorder.start(tile, recording=False):
                host.recorder.sessions[tile].settings['recording_replay_minutes'] = wall.instant_minutes(room)
                cached += 1

    def start_replay(self, tile) -> None:
        host = self.host
        if not host._replay_enabled():
            return
        if not host.recorder.directory_setting and (not use_memory(host.settings) or host.recorder.supports_replay):
            if not host.open_settings("recording") or host._closing or not host._replay_enabled():
                return
            if not host.recorder.directory_setting:
                return
        host.wall_replay.stopped_instant.discard(str(tile.room.get('room_id') or ''))
        session = host.recorder.sessions.get(tile)
        if session and session.recording and not session.stopping and session.supports_replay:
            session.replay_disabled = False
            host._replay_suppressed.pop(tile, None)
            self.sync_tile_recording(tile)
            return
        if use_memory(host.settings):
            room = str(tile.room.get('room_id') or '')
            if room and tile.room.get('live'):
                host._replay_suppressed.pop(tile, None)
                host.wall_replay.memory.manual.add(room)
                host.wall_replay.memory.failed.pop(room, None)
                host.wall_replay.sync()
            return
        host._replay_suppressed.pop(tile, None)
        if host.recorder.start(tile, recording=False):
            host.recorder.sessions[tile].manual_replay = True
            host.recorder.sessions[tile].settings['recording_replay_minutes'] = self._replay_minutes(tile)

    def replay_active(self, tile):
        host = self.host
        if not self.replay_enabled():
            return False
        session = host.recorder.sessions.get(tile)
        if session and not session.stopping and session.supports_replay:
            return not session.replay_disabled
        return bool(getattr(host, 'wall_replay', None) and host.wall_replay.memory.has_instant(tile))

    def toggle_replay(self, tile):
        if self.replay_active(tile):
            self.stop_replay(tile)
        else:
            self.start_replay(tile)

    def save_clip(self, tile):
        from .notification_center import remember_result

        host = self.host
        owner, target = ref(host), ref(tile)
        room = dict(tile.room)
        key = object()
        started = False

        def feedback(success, detail):
            window = owner()
            if window is None or not isValid(window) or window._closing:
                return
            if success:
                remember_result(window, '已保存即时回放：', file_path=detail, rooms=[room], notice_key=key)
            else:
                remember_result(window, detail, kind='warning', rooms=[room], notice_key=key)
            current = target()
            if current is None or not isValid(current) or current.room.get('room_id') != room.get('room_id'):
                return
            button = current.save_clip_button
            # Every export keeps its history, but only the latest accepted one owns the icon.
            if started and button.export_key is not key:
                return
            if started or button.export_state != 'exporting':
                button.set_export_state('saved' if success else 'idle')
            if not success and current.isVisible():
                current.volume_feedback.display_message(current.video.geometry(), detail)

        if not self.replay_active(tile):
            feedback(False, '请先开启即时回放缓存')
            return
        memory = host.wall_replay.memory
        if use_memory(host.settings) and memory.has_instant(tile):
            started = memory.save(tile, feedback=feedback)
        else:
            started = host.recorder.save_replay(tile, feedback=feedback)
        if started:
            tile.volume_feedback.hide()
            tile.save_clip_button.set_export_state('exporting', key)
            remember_result(host, '正在导出即时回放', rooms=[room], notice_key=key, pending=True)

    def replay_actions(self, tile):
        host = self.host
        if not host._replay_enabled() or not tile.room.get('room_id'):
            return []
        if self.replay_active(tile):
            minutes = self._replay_minutes(tile)
            return [TileMenuAction('save_replay', f'保存最近约 {minutes} 分钟', lambda: self.save_clip(tile)),
                    TileMenuAction('instant_replay', '停止即时回放缓存', lambda: host._stop_replay(tile))]
        return [TileMenuAction('instant_replay', '开启即时回放缓存', lambda: host._start_replay(tile))]

    def stop_replay(self, tile) -> None:
        host = self.host
        if not self.replay_active(tile):
            return
        save = host.settings.get('recording_replay_save_on_stop', True)
        room = str(tile.room['room_id'])
        host._replay_suppressed[tile] = room
        if room in host.wall_replay.auto_instant:
            host.wall_replay.stopped_instant.add(room)
        session = host.recorder.sessions.get(tile)
        memory = host.wall_replay.memory
        ram = use_memory(host.settings) and memory.has_instant(tile)
        if session and session.recording and session.supports_replay:
            # Full recording keeps its process and output. Only switch off the replay consumer.
            if save and not ram:
                if session.replay_parts or session.finished_parts():
                    host.recorder.save_replay(tile)
                elif session.process is not None:
                    # Never interrupt full capture to close its still-open first segment.
                    session.save_on_seal = True
                    host._record_notice('将在首个分段完成后保存即时回放', tile.room)
            session.replay_disabled = True
            session.manual_replay = False
            session.replay_parts.clear()
        elif session and not session.recording:
            host.recorder.stop(tile, save_cache=save)
        if ram:
            if save:
                memory.save(tile)
            memory.manual.discard(room)
            host.wall_replay.sync()
        self.sync_tile_recording(tile)

    def monitors_recording(self, tile) -> bool:
        auto = getattr(self.host, 'auto_recording', None)
        return bool(auto and auto.controls_room(tile.room.get('room_id')))

    def toggle_recording(self, tile) -> None:
        host = self.host
        if self.monitors_recording(tile):
            return
        if tile in host._pending_capture:
            host._pending_capture.pop(tile)
            host._restore_capture_quality(tile)
            return
        session = host.recorder.sessions.get(tile)
        if session and session.recording:
            self.stop_recording(tile, session)
        else:
            host._start_capture(tile, recording=True)

    def stop_recording(self, tile, session):
        host = self.host
        if (self.replay_active(tile) and not use_memory(host.settings)
                and (session.manual_replay or self.replay_scope() == 'all'
                     or str(tile.room.get('room_id')) in host.wall_replay.auto_instant)):
            host.recorder.finish_to_cache(tile)
        else:
            host.recorder.stop(tile)

    def start_capture(self, tile, *, recording: bool) -> None:
        host = self.host
        if recording and self.monitors_recording(tile):
            return
        if recording and not host._recording_enabled():
            host._record_notice("录制功能已在「设置 → 录制」里关闭", tile.room)
            return
        if tile in host._pending_capture:
            return
        if not str(host.settings.get("recording_dir") or "").strip():
            if not host.open_settings("recording"):
                return
            if not host.recorder.directory_setting:
                host._record_notice("请先选择录制保存目录", tile.room)
                return
        height = tile.room.get('_streamer_recording_height') if recording else None
        choice = tile.room.get('_streamer_recording_choice') if recording else None
        custom_quality = height is not None or choice is not None
        if not custom_quality and not host.settings.get("recording_lock_quality", True):
            host.recorder.start(tile, recording=recording)
            return
        session = host.recorder.sessions.get(tile)
        if session is not None and (not custom_quality or session.recording or session.stopping):
            host.recorder.start(tile, recording=recording)
            return
        if not tile.room.get("live") or not tile.isVisible():
            host.recorder.start(tile, recording=recording)
            return
        room_id = str(tile.room.get("room_id") or "")
        target = 10000
        if choice is not None:
            target = choice['qn']
            if target == 10000 and choice['label'] in ('最高', '最高可用'):
                tiers = quality_tiers(room_id, tile.quality_options, 0, allow_lower=False)
                target = tiers[0] if tiers else target
        elif height is not None:
            tiers = quality_tiers(room_id, tile.quality_options, height, allow_lower=False)
            if tiers:
                target = tiers[0]
            elif height:
                host._record_notice(f"直播源未提供 {QUALITY_LABELS[height]}，录制未开始", tile.room)
                return
            elif source_quality_option(tile.quality_options) is not None:
                host.recorder.start(tile, recording=recording)
                return
        host._capture_quality[tile] = (room_id, int(tile.quality))
        host._pending_capture[tile] = recording
        self.sync_tile_recording(tile)
        tile.quality_button.setEnabled(False)
        already_resolved = tile.actual_quality == target and bool(tile.stream_url)
        if tile.quality != target:
            blocked = tile.blockSignals(True)
            try:
                tile.set_quality(target)
                if already_resolved:
                    tile.set_actual_quality(target)
            finally:
                tile.blockSignals(blocked)
            tile.room["quality"] = target
        tile.quality_locked = True
        if session is not None and not (already_resolved and session.url == tile.stream_url):
            # A replay cache may still be writing the previous source.
            self.waiting_for_cache.add(tile)
            host.recorder.stop(tile)
        elif already_resolved:
            host._finish_pending_capture(tile)
        else:
            host.start_tile(tile)

    def finish_pending_capture(self, tile) -> None:
        host = self.host
        if tile in self.waiting_for_cache:
            return
        recording = host._pending_capture.pop(tile)
        if recording and self.monitors_recording(tile):
            host._restore_capture_quality(tile)
            return
        if tile.actual_quality != tile.quality:
            height = tile.room.get('_streamer_recording_height') if recording else None
            choice = tile.room.get('_streamer_recording_choice') if recording else None
            label = f" {choice['label']}" if choice else (
                f" {QUALITY_LABELS[height]}" if height is not None else "原画")
            host._record_notice(f"直播源未提供{label}，录制未开始", tile.room)
            host._restore_capture_quality(tile)
        elif not host.recorder.start(tile, recording=recording):
            host._restore_capture_quality(tile)

    def restore_capture_quality(self, tile) -> None:
        host = self.host
        self.waiting_for_cache.discard(tile)
        previous = host._capture_quality.pop(tile, None)
        if previous is not None:
            self.sync_tile_recording(tile)
        if previous is None:
            return
        tile.quality_locked = False
        tile.quality_button.setEnabled(source_quality_option(tile.quality_options) is None)
        room_id, before = previous
        if str(tile.room.get("room_id") or "") != room_id:
            return
        if before != tile.quality:
            blocked = tile.blockSignals(True)
            try:
                tile.set_quality(before)
            finally:
                tile.blockSignals(blocked)
            tile.room["quality"] = before
            if tile.room.get("live") and tile.isVisible() and not host._closing:
                host.start_tile(tile)

    def sync_follow_monitored_rooms(self) -> None:
        host = self.host
        host.sidebar.items_control.set_monitored_rooms(monitored_streamers(host.settings))

    def sync_follow_recording_states(self) -> None:
        host = self.host
        host.sidebar.items_control.set_recording_rooms(
            session.room_id for session in host.recorder.sessions.values()
            if session.recording and not session.stopping and session.started_at)

    def monitor_rows(self):
        """Read the current manual recordings and opt-in background monitoring by room."""
        host = self.host
        planned = host.auto_recording.planned_rooms
        monitored = {**planned, **monitored_streamers(host.settings)}
        followed = {str(room.get('room_id')): room for room in host.sidebar.rooms()}
        saved = host.settings.get('streamer_defaults')
        profiles = saved if isinstance(saved, dict) else {}
        entries = {}

        def entry(room_id, name, state, room, started_at=0.0, scheduled_end=None, scheduled_start=None):
            observed = host.auto_recording.room_details.get(room_id, {})
            details = {**room, **observed}
            details.update({key: value for key, value in followed.get(room_id, {}).items() if value})
            details['room_id'] = room_id
            group = (streamer_profile_group(room_defaults(host.settings, room_id))
                     if isinstance(profiles.get(room_id), dict) else None)
            hint = ''
            plan = planned.get(room_id, {})
            if scheduled_start is not None:
                hint = '计划录制至下播'
            elif scheduled_end == datetime.max:
                hint = '按标题录制中' if plan and not plan.get('recording_schedule') else '计划录制中'
            elif scheduled_end is not None:
                hint = f'计划录制至 {WEEKDAYS[scheduled_end.weekday()]} {scheduled_end:%H:%M}'
            elif state in ('monitoring', 'failed') and room_id in planned:
                hint = plan_hint(plan.get('recording_schedule', ()), keywords=plan.get('recording_title_keywords', ()))
            return MonitorEntry(room_id, str(details.get('uname') or name or room_id), state,
                                room_platform(details), str(details.get('anchor_uid') or details.get('uid') or ''),
                                str(details.get('display_room_id') or room_id.split(':', 1)[-1]), started_at,
                                group, observed.get('live'), hint)

        for session in host.recorder.sessions.values():
            if not session.recording or not session.room_id:
                continue
            if session.stopping:
                state = 'stopping'
            elif session.retry_at or (session.started_at and session.refreshing):
                state = 'reconnecting'
            else:
                state = 'recording' if session.started_at else 'preparing'
            previous = entries.get(session.room_id)
            if previous is None or MONITOR_STATES.index(state) < MONITOR_STATES.index(previous.state):
                started = (session.recording_started_at or session.started_at) if state == 'recording' else 0.0
                entries[session.room_id] = entry(session.room_id, session.name, state, session.room, started,
                                                 getattr(session.tile, 'scheduled_end', None),
                                                 getattr(session.tile, 'scheduled_start', None))

        for tile, recording in host._pending_capture.items():
            room_id = str(tile.room.get('room_id') or '')
            if recording and room_id and room_id not in entries:
                entries[room_id] = entry(room_id, '', 'preparing', tile.room)

        for room_id, profile in monitored.items():
            if room_id not in entries:
                state = 'failed' if room_id in host.auto_recording.failed_to_start else 'monitoring'
                entries[room_id] = entry(room_id, profile.get('name'), state, {})
        return tuple(sorted(entries.values(), key=lambda row: (MONITOR_STATES.index(row.state), row.name.casefold())))

    def record_state_changed(self, tile) -> None:
        host = self.host
        if isinstance(tile, BackgroundRecordingSource):
            for wall_tile in host.wall.tiles:
                if str(wall_tile.room.get('room_id')) == str(tile.room.get('room_id')):
                    self.sync_tile_recording(wall_tile)
            return
        session = host.recorder.sessions.get(tile)
        if tile in host._preset_retired_tiles and session is None:
            host._preset_retired_tiles.remove(tile)
            host._capture_quality.pop(tile, None)
            self.waiting_for_cache.discard(tile)
            host.wall._drop_tile(tile)
            return
        if session is None and tile in self.waiting_for_cache:
            self.waiting_for_cache.remove(tile)
            saved = host._capture_quality.get(tile)
            if (not host._closing and tile in host._pending_capture and saved
                    and str(tile.room.get('room_id') or '') == saved[0]):
                if tile.actual_quality == tile.quality and tile.stream_url:
                    host._finish_pending_capture(tile)
                else:
                    host.start_tile(tile)
                return
        if (session is None or not session.recording) and tile not in host._pending_capture:
            host._restore_capture_quality(tile)
        if session and session.recording and not session.supports_replay and use_memory(host.settings):
            # The recorded-only scope may have no running cache timer yet.
            host.wall_replay.sync()
        self.sync_tile_recording(tile)
        host._tick_record_clock()

    def sync_tile_recording(self, tile) -> None:
        host = self.host
        session = host.recorder.sessions.get(tile)
        managed = self.monitors_recording(tile)
        if managed:
            source = host.auto_recording.source_for(str(tile.room.get('room_id')))
            background = host.recorder.sessions.get(source)
            if background and background.started_at and not background.stopping:
                session = background
        recording = bool(session and session.recording and not session.stopping)
        can_record = self.recording_enabled()
        can_replay = self.replay_enabled()
        caching = self.replay_active(tile)
        state = 'record' if recording else 'cache' if caching else ''
        tile.set_recording_available(can_record or can_replay)
        minutes = self._replay_minutes(tile)
        if session and session is host.recorder.sessions.get(tile) and session.recording:
            session.settings['recording_replay_minutes'] = minutes
        tile.save_clip_button.setToolTip(f'保存最近约 {minutes} 分钟，继续缓存')
        tile.set_recording_state(state, managed=managed, combined=can_record and can_replay and not managed,
                                 replay_only=can_replay and not can_record, caching=caching,
                                 pending=tile in host._pending_capture)
        if recording:
            # 记下开录时刻，交给 _tick_record_clock() 每秒刷「● REC 00:12:34」
            host._recording_since[tile] = float(
                getattr(session, 'recording_started_at', 0.0) or session.started_at or time.monotonic())
        else:
            host._recording_since.pop(tile, None)
            tile.set_recording_elapsed("")

    def tick_record_clock(self) -> None:
        """刷新每格的录制时长（REC 旁边那个）。"""
        host = self.host
        now = time.monotonic()
        for tile in host.wall.tiles:
            started = host._recording_since.get(tile)
            if started is None:
                continue
            seconds = max(0, int(now - started))
            hours, rest = divmod(seconds, 3600)
            minutes, secs = divmod(rest, 60)
            tile.set_recording_elapsed(
                f"{hours:d}:{minutes:02d}:{secs:02d}" if hours
                else f"{minutes:02d}:{secs:02d}")

    def refresh_recording_source(self, session, *, resolver_type) -> None:
        host = self.host
        StreamResolver = resolver_type
        tile = session.tile
        if isinstance(tile, BackgroundRecordingSource):
            host.auto_recording.resolve_source(session)
            return
        platform = host.plugins.platform_for(session.room_id)
        if host._closing or tile not in host.wall.tiles or (':' in session.room_id and platform is None):
            host.recorder.source_failed(session, '直播间已关闭或平台不可用')
            return
        resolver = StreamResolver(session.room_id, int(tile.actual_quality or tile.quality or 250),
                                  host, platform=platform,
                                  codec=session.video_codec or host._codec_settings(tile)['bili_codec'])
        session.resolver = resolver

        def current():
            return (not host._closing and host.recorder.sessions.get(tile) is session
                    and not session.stopping and session.resolver is resolver
                    and tile in host.wall.tiles
                    and str(tile.room.get('room_id') or '') == session.room_id)

        def resolved(_rid, url, quality, profile, _options):
            if current():
                if ((tile.room.keys() & {'_streamer_recording_height', '_streamer_recording_choice'})
                        and tile in host._capture_quality
                        and quality != tile.quality):
                    host.recorder.source_failed(session, '直播源未提供锁定的录制画质')
                    return
                codec = resolver.source_codec if platform is not None else bili.codec_from_profile(profile)
                host.recorder.source_resolved(session, url, dict(resolver.headers), codec)

        def failed(_rid, reason):
            if current():
                host.recorder.source_failed(session, reason)

        resolver.resolved.connect(resolved)
        resolver.failed.connect(failed)
        resolver.finished.connect(lambda: host._resolvers_running.discard(resolver))
        resolver.finished.connect(resolver.deleteLater)
        host._resolvers_running.add(resolver)
        resolver.start()
