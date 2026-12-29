"""Bounded MPEG-TS segment storage shared by live and replay readers."""
# Adapted from Soraray, DD_Monitor_Plugins PR #172 (4779aea and d16849d), LGPL-2.1.
from collections import OrderedDict, deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from itertools import islice
from threading import Lock
from time import monotonic, time

REPLAY_READ_BYTES = 64_000_000
EVICTION_GRACE_BYTES = 32_000_000
EXPORT_OVERLAP_BYTES = 32_000_000


class ReplayReadBusy(Exception):
    """The bounded reserve for in-flight history responses is occupied."""


@dataclass
class Part:
    source: int = 0
    chunks: list = field(default_factory=list)
    size: int = 0
    uploaded: bool = False
    captured_until: float = 0
    start: float = 0
    end: float = 0
    readers: int = 0
    exporting: bool = False
    in_ring: bool = True


class ReplayBuffer:
    EVICTION_GRACE_SECONDS = 8

    def __init__(self, duration, limit):
        self._lock = Lock()
        self._parts = OrderedDict()
        self._retired = OrderedDict()
        self._duration = duration
        self._limit = limit
        self._size = 0
        self._retired_bytes = 0
        self._reading_bytes = 0
        self._exporting = False
        self._export_detached_bytes = 0
        self._history_open = False
        self._closed = False
        self._origin = time()

    def begin_input(self):
        # Media time excludes the outage. Wall-clock timestamps used for
        # danmaku start afresh on each input.
        with self._lock:
            start = next((p.end for p in reversed(self._parts.values()) if p.uploaded and p.end), 0)
            self._origin = time() - start
            return start

    def open_part(self, number, *, source=0):
        with self._lock:
            if self._closed or number in self._parts:
                return False
            self._parts[number] = Part(source=source)
            return True

    def append(self, number, chunk):
        with self._lock:
            part = self._parts.get(number)
            if part is None or part.uploaded or part.size + len(chunk) > self._limit:
                return False
            part.chunks.append(chunk)
            part.size += len(chunk)
            self._size += len(chunk)
            self._trim()
            return True

    def finish_part(self, number):
        with self._lock:
            if part := self._parts.get(number):
                part.uploaded = True
                if part.end:
                    self._trim()

    def describe(self, number, start, end):
        with self._lock:
            if (part := self._parts.get(number)) is None or end <= start:
                return
            part.start, part.end = start, end
            # FFmpeg publishes several segments at once after probing. Use media time
            # instead of assigning every comment to the instant the index was flushed.
            part.captured_until = self._origin + end
            if part.uploaded:
                self._trim()

    def configure(self, duration, limit):
        with self._lock:
            self._duration, self._limit = duration, limit
            self._trim()

    def set_history_open(self, enabled):
        with self._lock:
            self._history_open = enabled and not self._closed
            if not self._history_open:
                self._retired.clear()
                self._retired_bytes = 0

    def _trim(self):
        end = next((part.end for part in reversed(self._parts.values()) if part.uploaded and part.end), 0)
        oldest = end - self._duration if self._duration else 0
        now = monotonic()
        while len(self._parts) > 1:
            first = next(iter(self._parts.values()))
            if (self._size <= self._limit
                    and self._size + self._export_detached_bytes <= self._limit + EXPORT_OVERLAP_BYTES):
                if not self._duration:
                    break
                # A later segment's start bounds an older, unindexed segment.
                first_end = first.end or next((part.start for part in islice(self._parts.values(), 1, None)
                                               if part.end), None)
                if first_end is None or first_end > oldest:
                    break
            number, removed = self._parts.popitem(last=False)
            self._size -= removed.size
            removed.in_ring = False
            if removed.exporting:
                self._export_detached_bytes += removed.size
            if self._history_open and removed.uploaded and removed.end and removed.size <= EVICTION_GRACE_BYTES:
                self._retired[number] = (now, removed)
                self._retired_bytes += removed.size
        self._trim_retired(now)

    def _trim_retired(self, now):
        while self._retired:
            retired_at, _ = next(iter(self._retired.values()))
            if self._retired_bytes <= EVICTION_GRACE_BYTES and now - retired_at < self.EVICTION_GRACE_SECONDS:
                break
            _, (_, removed) = self._retired.popitem(last=False)
            self._retired_bytes -= removed.size

    def history(self):
        with self._lock:
            return tuple((number, part.start, part.end, part.captured_until)
                         for number, part in self._parts.items() if part.uploaded and part.end)

    def discard_incomplete(self):
        with self._lock:
            for number, part in tuple(self._parts.items()):
                if not (part.uploaded and part.end):
                    del self._parts[number]
                    self._size -= part.size

    def discontinuities(self, numbers):
        with self._lock:
            result = set()
            previous = None
            for number in numbers:
                part = self._parts.get(number)
                if part is None and number in self._retired:
                    _, part = self._retired[number]
                if part is not None:
                    if previous is not None and part.source != previous:
                        result.add(number)
                    previous = part.source
            return result

    def begin_export(self, seconds, *, numbers=None):
        """Snapshot complete segments by reference and release each after it is written."""
        with self._lock:
            if self._exporting or self._closed:
                raise RuntimeError('回放缓存不可导出，请稍后重试')
            if numbers is not None:
                parts = deque(self._parts.get(number) for number in numbers)
                if any(not part or not part.uploaded or not part.end for part in parts):
                    raise RuntimeError('所选回放分段已过期')
            else:
                parts = deque(part for part in self._parts.values() if part.uploaded and part.end)
            if not parts:
                raise RuntimeError('正在缓存，暂时没有可保存的视频')
            if numbers is None:
                cutoff = parts[-1].end - seconds
                while parts[0].end <= cutoff:
                    parts.popleft()
            size = sum(part.size for part in parts)
            for part in parts:
                part.exporting = True
            self._exporting = True
        return ExportSnapshot(self, parts, size)

    @contextmanager
    def read_part(self, number):
        with self._lock:
            self._trim_retired(monotonic())
            part = self._parts.get(number)
            if part is None and number in self._retired:
                _, part = self._retired[number]
            if part is None or not part.uploaded:
                raise FileNotFoundError(number)
            if not part.readers:
                if self._reading_bytes + part.size > REPLAY_READ_BYTES:
                    raise ReplayReadBusy
                self._reading_bytes += part.size
            part.readers += 1
        try:
            # Uploaded chunks are immutable. Hold their references until the response finishes.
            yield part.size, part.chunks
        finally:
            with self._lock:
                part.readers -= 1
                if not part.readers:
                    self._reading_bytes -= part.size

    def close(self):
        with self._lock:
            self._closed = True
            self._history_open = False
            detached = (self._parts, self._retired)
            self._parts, self._retired = OrderedDict(), OrderedDict()
            self._size = 0
            self._retired_bytes = 0
            return detached


class ExportSnapshot:
    def __init__(self, ring, parts, size):
        self._ring = ring
        self._parts = parts
        self.size = size

    def write_to(self, output):
        while self._parts:
            part = self._parts[0]
            for chunk in part.chunks:
                output.write(chunk)
            self._release_first()

    def _release_first(self):
        part = self._parts.popleft()
        with self._ring._lock:
            if not part.in_ring:
                self._ring._export_detached_bytes -= part.size
            part.exporting = False

    def close(self):
        if self._ring is None:
            return
        while self._parts:
            self._release_first()
        with self._ring._lock:
            self._ring._exporting = False
        self._ring = None
