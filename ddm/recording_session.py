"""Recording source, session state and completed segment bookkeeping."""
from __future__ import annotations
import math
import subprocess
import time
import uuid
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .recording_xml import RecordingXML


@dataclass(eq=False)
class SaveTask:
    """One output, including the transition from a live session to its final export."""
    room: dict
    full: bool = True
    path: Path | None = None
    size: int = 0
    started: float = 0
    result: bool | None = None
    _written: int = 0
    _changed: float = 0
    feedback: Callable[[bool, str], None] | None = None
    xml: RecordingXML | None = None
    history_id: str = ''

    def finish_xml(self, success):
        if self.xml is not None:
            self.xml.finish(self.path if success else None)
            self.xml = None

    def start(self, path, size):
        self.path = path
        self.size = size
        self.started = time.monotonic()

    @property
    def percent(self):
        # The last sampled byte count is only an estimate until remuxing finishes.
        return min(99, self._written * 100 // self.size) if self.size else 0

    def remaining(self, now):
        # Remuxing copies streams. Container overhead and faststart can change
        # the final size, so only the exporter can mark the job complete.
        if not self.path or self.result is not None or now - self.started < 1:
            return None
        try:
            written = self.path.stat().st_size
        except OSError:
            return None
        if written != self._written:
            self._written = written
            self._changed = now
        if not 0 < written < self.size or now - self._changed > 4:
            return None
        return math.ceil((self.size - written) * (now - self.started) / written)


@dataclass(eq=False)
class BackgroundRecordingSource:
    room: dict
    quality: int | dict | None
    stream_url: str = ''
    stream_headers: dict = field(default_factory=dict)
    stream_codec: str = ''
    recording_mode: str | None = None
    scheduled_end: datetime | None = None
    schedule_completed: bool = False
    scheduled_start: datetime | None = None


def concat_input(parts: list[Path], playlist: Path) -> list[str]:
    playlist.write_text("".join("file '" + str(p).replace("'", "'\\''") + "'\n"
                                for p in parts), encoding="utf-8")
    return ["-f", "concat", "-safe", "0", "-i", str(playlist)]


class _Session:
    supports_replay = True
    wants_danmaku = False

    def __init__(self, tile, settings: dict, recording: bool, folder: Path,
                 video_codec: str = ""):
        from . import recording as api
        self.tile = tile
        self.session_id = uuid.uuid4().hex
        self.history_id = ''
        self.created_at = time.time()
        self.room = dict(tile.room)
        self.save_task = SaveTask(self.room, recording)
        self.settings = dict(settings)
        self.recording = recording
        self.folder = folder
        self.name = str(tile.room.get("uname") or "直播")
        self.room_id = str(tile.room.get("room_id") or "")
        #: 这一路流的视频编码（avc / hevc / av1），由 start() 从格子上取。分段容器
        #: 要靠它挑（AV1 装不进 MOV）；取不到就是空串，而 segment_extension 对认不出
        #: 的编码原样返回，所以老路径行为不变。
        self.video_codec = video_codec
        self.extension = api.segment_extension_for(settings, self.video_codec)
        self.parts: list[Path] = []
        self.replay_parts: list[Path] = []
        self.replay_indexes: list[Path] = []
        self.process: subprocess.Popen | None = None
        self.active_pattern: Path | None = None
        self.url = ""
        self.chunk = 0
        self.stopping = False
        self.stop_deadline = None
        self.tail_check = None
        self.stopped_on_offline = False
        self.save_cache_on_stop = False
        self.manual_replay = False
        self.replay_disabled = False
        self.return_to_cache = False
        self.save_on_seal = False
        self.next_url = ""
        self.next_headers: dict = {}
        self.next_video_codec: str | None = None
        self.encoder: tuple[str, list[str], str] | None = None
        self.encoder_future: Future | None = None
        self.log_path: Path | None = None
        self.warned = False
        self.retry_count = 0
        self.retry_at = 0.0
        self.started_at = 0.0
        self.recording_started_at = 0.0
        self.output_started_at = 0.0
        self.output_sequence = 1
        self.output_timestamp = 0.0
        self.next_title = ''
        self.title_changed_at = 0.0
        self.output_size = None
        self._xml: RecordingXML | None = None
        self.rotating = False
        self.resolver = None
        self.refreshing = False
        self.pruned_at = 0.0        # 上次裁分段的时间；纯缓存会话用（见 _prune_cache）
        self.segment_seconds = api.SEGMENT_SECONDS

    def recording_message(self, event, path=None):
        return {'start': f'{self.name} 开始录制',
                'resume': f'{self.name} 取到新流，继续录制',
                'saved': f'已保存录制：{path}'}[event]

    def parts_directory(self) -> Path:
        return self.folder / ".ddm-parts"

    def segment_options(self, pattern: Path) -> list[str]:
        from . import recording as api
        return api.segment_args(self.settings, pattern, self.video_codec,
                            encoder=self.encoder, segment_seconds=self.segment_seconds)

    def update_review(self) -> None:
        """Optional recording backend hook; only publish completed segments."""

    def recording_started(self) -> bool:
        """Return True if promotion from a replay cache needs a new output chunk."""
        if self.wants_xml:
            self._current_xml().include_cache(self)
        return False

    @property
    def wants_xml(self):
        return (type(self) is _Session and self.recording
                and self.settings.get('recording_danmaku_xml') is True)

    def _current_xml(self):
        if self._xml is None:
            self._xml = RecordingXML(self.parts_directory())
        return self._xml

    def record_xml(self, event):
        if (self.wants_xml and not self.stopping and not self.rotating
                and self.process is not None and self.process.poll() is None):
            self._current_xml().append(event, self.started_at)

    def take_xml(self):
        if self.wants_xml:
            xml, self._xml = self._current_xml(), None
            return xml

    def discard_xml(self):
        if self._xml is not None:
            self._xml.finish(None)
            self._xml = None

    def recording_directories(self):
        return [self.folder]

    def additional_recordings(self):
        """Completed auxiliary outputs and an optional error, after full save."""
        return [], ''

    def save_recording(self, parts: list[Path]) -> Path | None:
        """Return a durable recording path when the backend already saved it."""
        return None

    def review_info(self) -> dict | None:
        return None

    def export_input(self, parts: list[Path], playlist: Path) -> list[str]:
        return concat_input(parts, playlist)

    def snapshot_info(self, parts: list[Path]) -> dict:
        return {}

    def review_parts(self):
        return list(dict.fromkeys(self.replay_parts + self.finished_parts()))

    def active_parts(self) -> list[Path]:
        if self.active_pattern is None:
            return []
        return sorted(self.active_pattern.parent.glob(self.active_pattern.name.replace("%05d", "*")))

    def finished_parts(self) -> list[Path]:
        current = self.active_parts()
        # 异常退出的尾段在校验完成前也不能交给回放。
        result = self.parts + (current[:-1] if self.process and self.process.poll() != 0 else current)
        return [path for path in result if path.exists() and path.stat().st_size > 0]

    def close_chunk(self, *, rejected_tail: Path | None = None) -> None:
        if stdin := getattr(self.process, 'stdin', None):
            try:
                stdin.close()
            except OSError:
                pass  # The encoder has already exited and closed its end of the pipe.
        current = self.active_parts()
        if self.wants_xml and (rejected_tail is not None or not self.stopping and not self.rotating):
            # The manager still owns removal and reporting of rejected parts.
            kept = current if rejected_tail is None else [part for part in current if part != rejected_tail]
            self._current_xml().include_chunk(kept, self.started_at, rejected=rejected_tail is not None)
        self.parts.extend(current)
        self.active_pattern = None
        self.process = None
        self.stop_deadline = None
