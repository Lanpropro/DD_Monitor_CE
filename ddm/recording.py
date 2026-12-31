"""每格独立的 FFmpeg 录制和即时回放；不接管 VLC 播放器。"""
from __future__ import annotations

import ctypes
import math
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from concurrent.futures import Future
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from . import config
from .encoders import (
    gop_args,
    resolve_encoder,
    resolve_encoder_async,
    segment_extension,
    segment_format,
)

from .recording_output import (SEGMENT_SECONDS, chzzk_recording_input_options, ffmpeg_path, safe_name,
                               output_path, input_args, recording_directory, segment_extension_for, segment_args)
CHECK_MS = 2000
STOP_TIMEOUT_SECONDS = 5

#: 纯缓存的会话多久裁一次分段。ffmpeg 每 SEGMENT_SECONDS 秒落一个文件，
#: 30 秒能攒下 3 个，来得及；再密就是白扫目录（`_prune_cache` 要 glob 整个
#: `.ddm-parts`，分段一多那一趟并不便宜）。
PRUNE_SECONDS = 30

from .recording_process import _FFMPEG_FLAGS, _adopt_process, _ensure_job


from .recording_session import BackgroundRecordingSource, _Session
from .recording_replay import RecordingReplay
from .recording_history import RecordingHistory
from .recording_segments import next_output, size_limit_reached, title_changed


# Supported session base for recording plugins; retain the historical import.
RecordingSession = _Session


class RecordingManager(QObject):
    """所有操作在 Qt 主线程发起；FFmpeg 子进程各自独立，轮询不阻塞界面。"""

    retain_cache_at_eof = False
    notice = Signal(str)
    noticeWithRoom = Signal(str, dict)
    saveFailed = Signal(str)
    backgroundTransition = Signal(str, dict)
    changed = Signal(object)

    def __init__(self, settings: dict, parent=None, *, source_resolver=None, history_path=None):
        super().__init__(parent)
        self.replay_control = RecordingReplay(self)
        self.history = RecordingHistory(history_path)
        self.settings = settings
        self.source_resolver = source_resolver
        self.playback_pending = None
        self.session_factory = RecordingSession
        self.backend_owner = None
        self.sessions: dict[Any, _Session] = {}
        self.exports: list[tuple[subprocess.Popen, Path, list[Path], bool]] = []
        self.export_tasks = {}
        self._export_rooms: dict[Path, dict] = {}
        self._export_info = {}
        self._delete_after_exports: set[Path] = set()
        self._recovered_parts = {}
        self._part_leases: dict[str, tuple[Path, ...]] = {}
        self._announced_folders = set()
        self._exiting = False
        self.timer = QTimer(self)
        self.timer.setInterval(CHECK_MS)
        self.timer.timeout.connect(self._poll)
        self.timer.start()

    @property
    def supports_replay(self):
        return getattr(self.session_factory, 'supports_replay', True)

    def _say(self, message: str, room=None) -> None:
        print(f"[录制] {message}", file=sys.stderr, flush=True)
        self.notice.emit(message)
        self.noticeWithRoom.emit(message, dict(room or {}))

    def _announce_start(self, session, message):
        room = session.room
        if session.folder not in self._announced_folders:
            self._announced_folders.add(session.folder)
            room = dict(room, _recording_folder=session.folder)
        self._say(message, room)

    def _directory(self, text: str) -> Path:
        try:
            folder = Path(text).expanduser().resolve()
            folder.mkdir(parents=True, exist_ok=True)
        except (OSError, RuntimeError, ValueError) as error:
            raise ValueError(f'请在「设置 → 录制」选择可写的保存目录。{error}') from error
        return folder

    @property
    def directory_setting(self):
        return self._directory_setting(self.session_factory)

    def _directory_setting(self, factory, *, refresh=True):
        override = str(getattr(factory, 'recording_directory', '') or '').strip()
        return override or recording_directory(self.settings, refresh=refresh)

    @property
    def background_clip_factory(self):
        return getattr(self.backend_owner, 'background_clip_factory', None)

    def _background_factory(self, mode):
        if mode == 'normal':
            return RecordingSession
        if mode == 'clip':
            return self.background_clip_factory
        return self.session_factory

    def background_directory(self, mode):
        return self._directory_setting(self._background_factory(mode), refresh=False)

    def _free_enough(self, folder: Path) -> bool:
        return shutil.disk_usage(folder).free >= max(
            256, int(self.settings.get("recording_min_free_mb", 2048))) * 1024 * 1024

    def start(self, tile, *, recording: bool) -> bool:
        if not recording and not self.supports_replay:
            return False
        if recording and not bool(self.settings.get("recording_enabled", True)):
            self._say("录制功能已在「设置 → 录制」里关闭")
            return False
        if not tile.room.get("live") or not tile.room.get("room_id") or not tile.isVisible():
            self._say("只能录制正在显示的直播格子")
            return False
        return self._start(tile, recording=recording)

    def start_background(self, source: BackgroundRecordingSource) -> bool:
        if not self.settings.get('recording_enabled', True) or self.source_resolver is None:
            return False
        factory = self._background_factory(source.recording_mode)
        if factory is None:
            self._say("自动录制未开始：DDCut 切片录制不可用", source.room)
            return False
        return self._start(source, recording=True, factory=factory)

    def _start(self, tile, *, recording: bool, factory=None) -> bool:
        if self._exiting:
            return False
        background = isinstance(tile, BackgroundRecordingSource)
        room = tile.room if background else None
        if tile in self.sessions:
            if self.sessions[tile].stopping:
                self._say("上一段正在结束，请稍后再开始")
                return False
            session = self.sessions[tile]
            if recording and not session.recording:
                for key in ("recording_segment_enabled", "recording_segment_minutes",
                            "recording_name_template", "recording_segment_size_mb",
                            "recording_segment_by_title", "recording_danmaku_xml"):
                    session.settings[key] = self.settings.get(key, config.DEFAULT_SETTINGS[key])
                if type(session) is RecordingSession:
                    session.output_sequence = 1
                    session.output_timestamp = time.time()
                    session.output_size = None
                    session.room['title'] = tile.room.get('title') or ''
                session.recording = True
                session.output_started_at = time.monotonic()
                if session.started_at:
                    session.recording_started_at = session.output_started_at
                if session.recording_started() and session.process is not None:
                    session.next_url = session.url
                    session.next_headers = dict(tile.stream_headers or {})
                    self._end_process(session)
                self.history.track(session, promotion=True)
                self.changed.emit(tile)
                if session.process is not None:
                    self._announce_start(session, f"{session.name} 开始录制")
            return True
        factory = factory or self.session_factory

        def reject(reason):
            if recording and factory is RecordingSession:
                self.history.start_failed(tile.room, reason)
            self._say(reason, room)
            return False

        executable = ffmpeg_path(self.settings)
        if not executable:
            return reject("找不到 FFmpeg；请检查发布包中的 ffmpeg.exe")
        if not background and not getattr(tile, "stream_url", ""):
            return reject("这一格仍在连接中，请等画面出现后重试")
        try:
            folder = self._directory(self._directory_setting(factory))
            if not self._free_enough(folder):
                return reject("录制未开始：保存目录所在磁盘剩余空间不足")
            # 取不到 stream_codec 的老格子（或插件造的假格子）按空串处理：
            # segment_extension 认不出编码就原样返回，行为跟改动前一致。
            session = factory(tile, self.settings, recording, folder,
                              str(getattr(tile, "stream_codec", "") or ""))
            for destination in session.recording_directories():
                destination.mkdir(parents=True, exist_ok=True)
                if not self._free_enough(destination):
                    raise ValueError('保存目录所在磁盘剩余空间不足：' + str(destination))
            session.catalog_metadata = self.backend_owner is not None
            self.sessions[tile] = session
            if background:
                session.refreshing = True
                self.source_resolver(session)
            else:
                self._launch(session, tile.stream_url, dict(tile.stream_headers or {}))
            self.changed.emit(tile)
            return True
        except (OSError, ValueError) as error:
            self.sessions.pop(tile, None)
            return reject(f"录制启动失败：{error}")

    def _launch(self, session: _Session, url: str, headers: dict) -> None:
        if session.settings.get("recording_codec", "copy") == "h264" and session.encoder is None:
            if session.encoder_future is None:
                session.encoder_future = resolve_encoder_async(
                    session.settings.get("recording_encoder", "auto"), ffmpeg_path(session.settings))
            if not session.encoder_future.done():
                return
            session.encoder = session.encoder_future.result()
            session.encoder_future = None
        session.stop_deadline = None
        session.chunk += 1
        parts_dir = session.parts_directory()
        parts_dir.mkdir(parents=True, exist_ok=True)
        # 同一时刻不同格子/重启均不会共用文件名；文件名不含房间号。
        nonce = f"{time.time_ns()}_{session.chunk}"
        pattern = parts_dir / f"{safe_name(session.name)}_{nonce}_%05d.{session.extension}"
        background = isinstance(session.tile, BackgroundRecordingSource)
        inputs = input_args(url, headers, reconnect=False) if background else input_args(url, headers)
        command = [ffmpeg_path(session.settings), "-y", *chzzk_recording_input_options(session.room_id, url),
                   *inputs]
        command += session.segment_options(pattern)
        if type(session) is RecordingSession and not background and self.settings.get('recording_replay_enabled', True):
            from .wall_replay_timeline import replay_index_path
            index = replay_index_path(pattern)
            session.replay_indexes.append(index)
            count = int(session.settings.get('recording_replay_minutes', 3)) * 60 // session.segment_seconds + 2
            command[-1:-1] = ['-segment_list', str(index), '-segment_list_type', index.suffix[1:],
                              '-segment_list_size', str(count)]
        log_path = parts_dir / f"{safe_name(session.name)}_{nonce}.log"
        session.log_path = log_path
        with log_path.open("wb") as log:
            session.process = subprocess.Popen(command, stdin=subprocess.PIPE,
                                               stdout=subprocess.DEVNULL, stderr=log,
                                               creationflags=_FFMPEG_FLAGS)
        _adopt_process(session.process)
        first_start = not session.started_at
        session.active_pattern = pattern
        session.url = url
        session.retry_at = 0.0
        session.started_at = time.monotonic()
        if session.recording:
            if not session.recording_started_at:
                session.recording_started_at = session.started_at
            if not session.output_started_at:
                session.output_started_at = session.started_at
                if type(session) is RecordingSession:
                    session.output_timestamp = time.time()
            self.history.track(session)
        if isinstance(session.tile, BackgroundRecordingSource):
            if first_start:
                self.changed.emit(session.tile)
                self._announce_start(session, f"{session.name} 开始自动录制")
                self.backgroundTransition.emit('started', session.room)
        elif session.chunk == 1:
            if session.recording:
                self._announce_start(session, session.recording_message("start"))
            else:
                self._say(f"{session.name} 开启即时回放缓存", session.room)

    @staticmethod
    def _end_process(session: _Session) -> None:
        process = session.process
        if not process or process.poll() is not None or session.stop_deadline is not None:
            return
        session.stop_deadline = time.monotonic() + STOP_TIMEOUT_SECONDS
        if process.stdin:
            try:
                process.stdin.write(b"q\n")
                process.stdin.flush()
            except OSError:
                pass

    def finish_to_cache(self, tile) -> None:
        """Seal the full output at the next chunk boundary and retain the replay buffer."""
        session = self.sessions[tile]
        if session.stopping or session.return_to_cache:
            return
        if session.process is None:
            self.stop(tile)
            return
        session.return_to_cache = True
        session.rotating = True
        self._end_process(session)

    def stop(self, tile, *, save_cache: bool = False, confirmed_offline: bool = False) -> None:
        session = self.sessions.get(tile)
        if session is None or session.stopping:
            return
        session.stopping = True
        session.stopped_on_offline = confirmed_offline
        session.save_cache_on_stop = bool(save_cache)
        self._cancel_source(session)
        self._end_process(session)
        self.changed.emit(tile)
        if session.process is None:
            self._finalize(session, save_replay=not self._exiting)

    @staticmethod
    def _cancel_source(session) -> None:
        if session.resolver is not None:
            session.resolver.cancel()
            session.resolver = None
        session.refreshing = False

    def _continue(self, session, url, headers) -> None:
        background = isinstance(session.tile, BackgroundRecordingSource)
        if background and session.encoder_future is not None:
            self._launch(session, url, headers)
        elif self.source_resolver is not None and (background or url.lower().startswith(('http://', 'https://'))):
            if not session.refreshing:
                session.refreshing = True
                session.retry_at = 0.0
                self._say(f"{session.name} 正在重新获取录制地址", session.room)
                self.source_resolver(session)
        else:
            self._launch(session, url, headers)

    def source_resolved(self, session, url, headers, codec) -> None:
        if (self.sessions.get(session.tile) is not session or session.stopping
                or str(session.tile.room.get('room_id') or '') != session.room_id):
            return
        self._cancel_source(session)
        try:
            was_recording = bool(session.started_at)
            self._change_codec(session, codec)
            self._launch(session, url, headers)
            if was_recording or not isinstance(session.tile, BackgroundRecordingSource):
                self._say(session.recording_message("resume"), session.room)
        except (OSError, ValueError) as error:
            self.source_failed(session, str(error))

    def source_failed(self, session, reason) -> None:
        if self.sessions.get(session.tile) is not session or session.stopping:
            return
        self._cancel_source(session)
        session.retry_count += 1
        session.retry_at = time.monotonic() + min(60, 2 ** min(6, session.retry_count))
        self._say(f"{session.name} 重新获取录制地址失败：{reason}；稍后重试", session.room)

    def _finalize(self, session: _Session, *, save_replay: bool = True) -> None:
        self.sessions.pop(session.tile, None)
        for index in getattr(session, 'replay_indexes', ()):
            try:
                index.unlink(missing_ok=True)
            except OSError as error:
                self._say(f'回放索引清理失败：{error}', session.room)
        background = isinstance(session.tile, BackgroundRecordingSource)
        if background:
            from .media_sources import discard
            discard(session.tile.stream_url)
            if session.stopped_on_offline and session.started_at:
                self.backgroundTransition.emit('stopped_offline', session.room)
            elif session.tile.schedule_completed and session.started_at:
                self.backgroundTransition.emit('stopped_schedule', session.room)
        self.changed.emit(session.tile)
        if session.recording:
            parts = session.finished_parts()
            # Stopping an already closed replay must not export a second copy.
            if (not background and session.supports_replay and
                    (session.save_on_seal or (save_replay and not session.replay_disabled
                     and self.settings.get("recording_replay_enabled", True)
                     and self.settings.get("recording_replay_save_on_stop", True)))):
                self._export_replay(session, session.replay_parts + parts)
            self._export(session, parts, full=True)
        elif session.save_cache_on_stop:
            parts = session.replay_parts + session.finished_parts()
            if not parts:
                session.save_task.result = False
                self.saveFailed.emit(f"{session.name}：缓存中暂无可保存的视频片段")
                self._say(f"{session.name} 缓存中暂无可保存的视频片段", session.room)
            elif self._export_replay(session, parts):
                self._discard_cache(session)
        else:
            self._discard_cache(session)

    def _export_replay(self, session: _Session, parts: list[Path]) -> bool:
        """单独存一份「最近 N 分钟」（即时回放），完整录制照旧另外导出。"""
        return self.replay_control.export_replay(session, parts)

    def on_resolved(self, tile) -> None:
        session = self.sessions.get(tile)
        if session is None or session.stopping:
            return
        if str(tile.room.get("room_id") or "") != session.room_id:
            self.stop(tile)
            return
        codec = str(getattr(tile, "stream_codec", "") or "")
        if session.process is None:
            self._cancel_source(session)
            try:
                reconnecting = session.chunk > 0
                self._change_codec(session, codec)
                self._launch(session, tile.stream_url, dict(tile.stream_headers or {}))
                if reconnecting and session.process is not None and session.recording:
                    self._say(session.recording_message("resume"), session.room)
            except OSError as error:
                self._resume_failed(session, error)
        elif (session.next_url or tile.stream_url != session.url or codec != session.video_codec
              or (session.manual_replay and not session.recording and session.process.poll() == 0)):
            session.next_url = tile.stream_url
            session.next_headers = dict(tile.stream_headers or {})
            session.next_video_codec = codec
            self._end_process(session)

    def _resume_failed(self, session, error, *, cpu=False):
        reason = 'CPU 续录失败' if cpu else '续录失败'
        self.history.abnormal_stop(session, reason)
        self._say(f"{session.name} {reason}：{error}", session.room)
        self.stop(session.tile)

    def _change_codec(self, session: _Session, codec: str) -> None:
        if codec == session.video_codec:
            return
        if session.settings.get("recording_codec", "copy") == "copy":
            parts = session.finished_parts()
            if session.recording and parts:
                self._export(session, parts, full=True)
                if type(session) is RecordingSession:
                    next_output(session)
                self._say(f"{session.name} 的直播编码已改变，后续录制保存为另一个文件", session.room)
            elif not session.recording:
                self._discard_cache(session)
            session.parts.clear()
            session.replay_parts.clear()
            session.output_started_at = 0.0
            self._cleanup_parts()
        session.video_codec = codec
        session.extension = segment_extension_for(session.settings, codec)

    def _fallback_encoder(self, session: _Session) -> bool:
        if session.encoder is None or session.encoder[2] == "cpu" or session.log_path is None:
            return False
        try:
            with session.log_path.open("rb") as log:
                log.seek(max(0, session.log_path.stat().st_size - 65536))
                detail = log.read().decode("utf-8", "replace").lower()
        except OSError:
            return False
        failures = ("error while opening encoder", "could not open encoder",
                    "openencodesessionex failed", "no capable devices found",
                    "unknown encoder", "device lost", "device removed")
        if not any(message in detail for message in failures):
            return False
        if "nothing was written into output file" in detail:
            prefix = session.log_path.stem + "_"
            session.parts = [path for path in session.parts
                             if path.parent != session.log_path.parent or not path.name.startswith(prefix)]
        session.encoder = resolve_encoder("cpu", ffmpeg_path(session.settings))
        self._say(f"{session.name} 硬件编码失败，改用 CPU 继续录制", session.room)
        return True

    def _close_chunk(self, session, *, wait=False):
        # 强停或异常退出可能留下缺少索引的 MP4。只检查最后一段，不阻塞界面。
        if (session.process is None or not session.process.returncode
                or getattr(session, 'recording_mode', '') == 'clip' or not session.active_pattern):
            session.close_chunk()
            return True
        if session.tail_check is None:
            parts = session.active_parts()
            if not parts:
                session.close_chunk()
                return True
            tail = parts[-1]
            try:
                probe = subprocess.Popen(
                    [ffmpeg_path(session.settings), '-v', 'error', '-xerror', '-abort_on', 'empty_output',
                     '-i', str(tail), '-map', '0:v:0', '-c', 'copy', '-f', 'null', '-'],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=_FFMPEG_FLAGS)
                _adopt_process(probe)
                session.tail_check = (probe, tail, time.monotonic() + STOP_TIMEOUT_SECONDS)
            except OSError as error:
                self._say(f'{session.name} 尾段校验启动失败：{error}', session.room)
        valid = False
        if session.tail_check is not None:
            probe, tail, deadline = session.tail_check
            if not wait and probe.poll() is None and time.monotonic() < deadline:
                return False
            try:
                valid = probe.wait(timeout=max(0, deadline - time.monotonic())) == 0
            except subprocess.TimeoutExpired:
                probe.kill()
                probe.wait()
            session.tail_check = None
        if not valid and type(session) is RecordingSession:
            session.close_chunk(rejected_tail=tail)
        else:
            session.close_chunk()
        if not valid and tail in session.parts:
            session.parts.remove(tail)
            if session.stopping or self._exiting:
                self.history.abnormal_stop(session, '停止时尾段未通过校验，已跳过并保留原文件')
            self._say(f'{session.name} 尾段未通过校验，已保留原文件并跳过：{tail}', session.room)
        return True

    def _awaiting_playback(self, session) -> bool:
        tile = session.tile
        return (not session.recording and session.manual_replay and self.playback_pending is not None
                and str(tile.room.get('room_id') or '') == session.room_id
                and bool(tile.room.get('live')) and self.playback_pending(tile))

    def _poll(self) -> None:
        for tile, session in list(self.sessions.items()):
            if session.history_id and session._xml is not None:
                session._xml.checkpoint()
            session.update_review()
            process = session.process
            if process is None:
                if ((session.encoder_future is not None and session.encoder_future.done())
                        or session.retry_at and time.monotonic() >= session.retry_at
                        and not self._awaiting_playback(session)):
                    try:
                        reconnecting = session.chunk > 0
                        self._continue(session, tile.stream_url,
                                       dict(tile.stream_headers or {}))
                        if reconnecting and session.process is not None:
                            self._say(f"{session.name} 重新连接录制流", session.room)
                    except OSError as error:
                        self._resume_failed(session, error)
                continue
            if session.save_on_seal and (parts := session.finished_parts()):
                session.save_on_seal = False
                self._export_replay(session, parts)
            if process.poll() is None:
                now = time.monotonic()
                if session.stop_deadline is not None and now >= session.stop_deadline:
                    # A network read can prevent FFmpeg from reaching the quit command.
                    try:
                        process.kill()
                    except OSError as error:
                        self._say(f"{session.name} 无法结束录制进程：{error}", session.room)
                    else:
                        if session.stopping:
                            self.history.abnormal_stop(session, '停止录制超时')
                        self._say(f"{session.name} 停止录制超时，正在保存已写完的分段", session.room)
                    session.stop_deadline = now + STOP_TIMEOUT_SECONDS
                if now - session.started_at > 30:
                    session.retry_count = 0
                if not session.stopping:
                    self._check_space(session)
                    if not session.stopping and session.recording:
                        if session.rotating or not session.output_started_at:
                            continue
                        reason = self._rotation_reason(session, now)
                        if reason:
                            session.rotating = True
                            self._say(f"{session.name} {reason}，正在保存分段", session.room)
                            self._end_process(session)
                    elif not session.stopping:
                        # 纯缓存的会话要**边录边裁**。以前只在 ffmpeg 退出后才裁一次，
                        # 而直播一开几小时进程根本不退，分段就一路堆 —— 用户实测
                        # 单格堆到 223 段、整个目录 4.3 GB 才被发现。
                        self._prune_cache(session)
                continue
            exit_code = process.returncode
            if not self._close_chunk(session):
                continue
            if session.history_id and not session.stopping and not session.rotating:
                self.history.track(session)
            session.update_review()
            if session.stopping:
                self._finalize(session, save_replay=not self._exiting)
            elif session.rotating:
                parts = list(session.parts)
                if parts:
                    self._export(session, parts, full=True)
                    if self.settings.get("recording_replay_enabled", True) and not session.replay_disabled:
                        session.replay_parts.extend(parts)
                        self._prune_recording_replay(session)
                    else:
                        session.replay_parts.clear()
                if type(session) is RecordingSession:
                    if not parts:
                        self.history.finish(session.history_id, error='没有可导出的完整分段')
                        session.history_id = ''
                        session.discard_xml()
                    next_output(session)
                session.parts.clear()
                session.rotating = False
                session.output_started_at = 0.0
                if session.return_to_cache:
                    session.return_to_cache = False
                    session.recording = False
                    session.recording_started_at = 0.0
                    self.changed.emit(tile)
                    if session.replay_disabled or not self.settings.get('recording_replay_enabled', True):
                        self.stop(tile)
                        continue
                url = session.next_url or tile.stream_url or session.url
                headers = (session.next_headers if session.next_url
                           else dict(tile.stream_headers or {}))
                codec = session.next_video_codec
                session.next_url = ""
                session.next_headers = {}
                session.next_video_codec = None
                try:
                    if codec is not None:
                        self._change_codec(session, codec)
                    self._continue(session, url, headers)
                    if session.recording:
                        self._say(f"{session.name} 分段已保存，{'正在获取新录制地址' if session.refreshing else '继续录制'}", session.room)
                except OSError as error:
                    self._resume_failed(session, error)
            elif session.next_url:
                url = session.next_url or session.url
                headers = session.next_headers or dict(tile.stream_headers or {})
                codec = session.next_video_codec
                session.next_url = ""
                session.next_headers = {}
                session.next_video_codec = None
                try:
                    if codec is not None:
                        self._change_codec(session, codec)
                    self._launch(session, url, headers)
                except OSError as error:
                    self._resume_failed(session, error)
            elif not exit_code and self._awaiting_playback(session):
                # The old stream ended during a quality change. on_resolved resumes this
                # cache; the normal retry path takes over if playback resolution fails.
                session.retry_at = time.monotonic() + CHECK_MS / 1000
            elif exit_code or isinstance(tile, BackgroundRecordingSource) or self.retain_cache_at_eof:
                if exit_code and self._fallback_encoder(session):
                    try:
                        self._launch(session, tile.stream_url, dict(tile.stream_headers or {}))
                    except OSError as error:
                        self._resume_failed(session, error, cpu=True)
                    continue
                if exit_code:
                    self._say(f"{session.name} 的 FFmpeg 意外退出（{exit_code}）；详见 .ddm-parts 日志", session.room)
                if not all(self._free_enough(folder) for folder in session.recording_directories()):
                    self._stop_for_space(session)
                else:
                    session.retry_count += 1
                    session.retry_at = time.monotonic() + min(60, 2 ** min(6, session.retry_count))
                    self._say(f"{session.name} 等待 {int(session.retry_at - time.monotonic()) + 1} 秒续录", session.room)
            else:
                self.stop(tile)
            if not session.recording and not session.stopping:
                self._prune_cache(session)
        for export in list(self.exports):
            process, result, parts, full = export
            if process.poll() is None:
                continue
            self.exports.remove(export)
            room = self._export_rooms.pop(result, {})
            metadata = self._export_info.pop(result, None)
            success = process.returncode == 0 and result.is_file() and result.stat().st_size > 0
            task = self.export_tasks.pop(result, None)
            if task is not None:
                task.result = success
                task.finish_xml(success)
                self.history.finish(task.history_id, saved=result if success else None,
                                    error='' if success else ('FFmpeg 导出失败' if process.returncode else '未生成有效文件'))
            feedback = task.feedback if task is not None else None
            if success:
                if metadata is not None:
                    try:
                        from . import images
                        for key, source in [('cover_path', images.room_cover_path(str(room.get('room_id') or ''))),
                                            ('avatar_path', images.room_avatar_path(str(room.get('room_id') or '')))]:
                            if Path(source).is_file():
                                image = result.with_suffix('.' + key + '.png')
                                shutil.copy2(source, image)
                                metadata[key] = str(image)
                        result.with_suffix(result.suffix + '.recording.json').write_text(
                            json.dumps({**metadata, 'path': str(result), 'ended_at': time.time()}, ensure_ascii=False), encoding='utf-8')
                    except OSError as error:
                        self._say(f'录像已保存，但信息文件写入失败：{error}', room)
                if feedback is not None:
                    feedback(True, str(result))
                else:
                    self._say(f"已保存{'录制' if full else '即时回放'}：{result}", room)
                for suffix in (".concat.txt", ".ffmpeg.log"):
                    result.with_suffix(suffix).unlink(missing_ok=True)
                if full and not (task and task.history_id and self.history.warning):
                    self._delete_after_exports.update(parts)
            else:
                if feedback is not None:
                    reason = 'FFmpeg 导出失败' if process.returncode else '未生成有效文件'
                    feedback(False, f'{reason}，原始分段已保留')
                else:
                    self._say(f"导出{'录制' if full else '即时回放'}失败（原始分段保留）：{result}", room)
                self._delete_after_exports.difference_update(parts)
                self.saveFailed.emit(f"{result.name}：{parts[0].parent if parts else result.parent}")
        for job in self.history.completed():
            if job.task.result:
                self._say(f'已保存录制：{job.task.path}', job.task.room)
                if not self.history.warning:
                    self._recovered_parts.update(job.cleanup)
            else:
                self._say(f'重新导出失败：{job.error}', job.task.room)
                self.saveFailed.emit(f"{job.row['name']}：{job.error}")
        self._cleanup_parts()

    def retry_recording(self, history_id):
        if self._exiting:
            return '程序正在退出'
        reserve = max(256, int(self.settings.get('recording_min_free_mb', 2048))) * 1024 * 1024
        return self.history.retry(history_id, ffmpeg_path(self.settings), reserve)

    def _rotation_reason(self, session, now):
        if type(session) is RecordingSession:
            if title_changed(session, now, self.settings.get('recording_segment_by_title', False)):
                return '直播标题已变化'
            if size_limit_reached(session):
                return f"已录制约 {session.settings['recording_segment_size_mb']} MB"
        if (session.settings.get("recording_segment_enabled", True)
                or getattr(session, 'recording_mode', None) == 'clip'):
            minutes = max(1, int(session.settings.get("recording_segment_minutes", 60)))
            if now - session.output_started_at >= minutes * 60:
                return f"已录制 {minutes} 分钟"
        return ''

    def pin_parts(self, parts: list[Path]) -> str:
        """Keep completed segments alive while a plugin prepares a local snapshot."""
        return self.replay_control.pin_parts(parts)

    def release_parts(self, token: str) -> None:
        return self.replay_control.release_parts(token)

    def _protected_parts(self) -> set[Path]:
        return self.replay_control.protected_parts()

    def _cleanup_parts(self) -> None:
        return self.replay_control.cleanup_parts()

    def _check_space(self, session: _Session) -> None:
        try:
            if not all(self._free_enough(folder) for folder in session.recording_directories()):
                self._stop_for_space(session)
        except OSError as error:
            self._say(f"磁盘检查失败：{error}")

    def _stop_for_space(self, session: _Session) -> None:
        self.history.abnormal_stop(session, '磁盘空间不足，录制提前停止')
        self._say(f"{session.name} 磁盘空间不足，录制已停止；已写入分段保留待恢复", session.room)
        self.stop(session.tile)

    def _prune_cache(self, session: _Session) -> None:
        """把纯缓存会话的分段裁到「最近 N 分钟」。

        节流到每 PRUNE_SECONDS 秒一趟：`finished_parts()` 要 glob 整个
        `.ddm-parts` 目录，跟着 2 秒一轮的巡检每次都扫反而变成新的开销。
        被跳过的那些轮次不影响正确性 —— 会话结束时 `_finalize()` 要么
        `_discard_cache()` 全清、要么 `_export()` 按需取样，都不看目录里的存量。
        """
        return self.replay_control.prune_cache(session, prune_seconds=PRUNE_SECONDS)

    def _discard_cache(self, session: _Session) -> None:
        return self.replay_control.discard_cache(session)

    def _prune_recording_replay(self, session: _Session) -> None:
        return self.replay_control.prune_recording_replay(session)

    def save_replay(self, tile, *, feedback=None) -> bool:
        return self.replay_control.save_replay(tile, feedback=feedback)

    def _export(self, session: _Session, parts: list[Path], *, full: bool, feedback=None) -> bool:
        if full and type(session) is RecordingSession:
            self.history.seal(session, parts)
        started = self.replay_control.export(session, parts, full=full, feedback=feedback, output_name=output_path,
                                             ffmpeg_binary=ffmpeg_path, adopt_process=_adopt_process,
                                             creation_flags=_FFMPEG_FLAGS)
        if full and type(session) is RecordingSession:
            session.history_id = ''
        if not started:
            if full and type(session) is RecordingSession:
                session.discard_xml()
            if self._exiting and full == session.recording:
                session.save_task.result = False
            self.saveFailed.emit(f'{session.name}：{parts[0].parent if parts else session.parts_directory()}')
        return started

    def begin_shutdown(self):
        self._exiting = True
        self.timer.stop()
        for tile in list(self.sessions):
            self.stop(tile)

    def shutdown(self) -> None:
        self.timer.stop()
        for session in self.sessions.values():
            self._cancel_source(session)
            self._end_process(session)
        for session in list(self.sessions.values()):
            if session.process:
                try:
                    session.process.wait(timeout=STOP_TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    self.history.abnormal_stop(session, '录制收尾超时')
                    self._say(f"{session.name} 收尾超时；原始分段保留", session.room)
                    session.process.terminate()
                    try:
                        session.process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        session.process.kill()
                        session.process.wait()
            self._close_chunk(session, wait=True)
            # 退出不自动保存回放；明确请求的缓存停止保存仍完成导出。
            # 等待重连时没有进程，也要收尾已有分段。
            self._finalize(session, save_replay=False)
        self.sessions.clear()
        # 直接关闭管理器时同样等待合并结束，不能按录像大小猜测完成时间。
        for process, _result, _parts, _full in self.exports:
            process.wait()
        for job in self.history.jobs.values():
            job.join()
        self._poll()
        self.history.close()
