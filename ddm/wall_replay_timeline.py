"""Translate FFmpeg segment times into independent replay and danmaku positions."""
from bisect import bisect_right
from dataclasses import dataclass
import math
from pathlib import Path


def format_time(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    return f'{minutes:02d}:{seconds:02d}'


@dataclass(frozen=True)
class ReplayClip:
    path: Path | str
    duration: float
    captured_until: float


def replay_index_path(part):
    return part.with_name(part.stem.rsplit('_', 1)[0] + '.m3u8')


def completed_clips(parts):
    durations = {}
    for index in dict.fromkeys(map(replay_index_path, parts)):
        try:
            duration = None
            for line in index.read_text(encoding='utf-8').splitlines():
                if line.startswith('#EXTINF:'):
                    try:
                        duration = float(line.partition(':')[2].partition(',')[0])
                    except ValueError:
                        duration = None
                elif duration and not line.startswith('#'):
                    if math.isfinite(duration) and duration > 0:
                        durations[Path(line).name] = duration
                    duration = None
        except FileNotFoundError:
            continue
    return tuple(ReplayClip(part, durations[part.name], part.stat().st_mtime)
                 for part in parts if part.name in durations)


class ReplayTimeline:
    def __init__(self, clips, previous=None):
        self.clips = clips
        self.capture = None
        self.offsets = []
        self.start = 0.0
        if previous and previous.clips and clips:
            first = clips[0]
            known = dict(zip((clip.path for clip in previous.clips), previous.offsets))
            if first.path in known:
                self.start = known[first.path]
            else:
                gap = first.captured_until - first.duration - previous.clips[-1].captured_until
                self.start = previous.end + max(0, gap)
        self.end = self.start
        for clip in clips:
            self.offsets.append(self.end)
            self.end += clip.duration

    @classmethod
    def from_memory(cls, capture, previous, seconds):
        parts = capture.buffer.history()
        if parts:
            cutoff = parts[-1][2] - seconds
            parts = tuple(part for part in parts if part[2] > cutoff)
        if previous and previous.capture is capture and previous.parts == parts:
            return previous
        clips = tuple(ReplayClip(capture.part_url(number), end - start, stamp)
                      for number, start, end, stamp in parts)
        timeline = cls(clips, previous)
        timeline.capture, timeline.parts = capture, parts
        return timeline

    def media_url(self):
        if self.capture is not None:
            return self.capture.snapshot(self.parts)
        entries = []
        for clip in self.clips:
            path = clip.path.as_posix()
            entries.append(f'%{len(path.encode("utf-8"))}%{path},length={clip.duration:.6f}')
        return 'edl://' + ';'.join(entries)

    def in_input_lead_in(self, target, position):
        # An input may have audio before its first decodable video frame.
        if self.capture is None or not self.start <= target < position < self.end:
            return False
        index = bisect_right(self.offsets, target) - 1
        if position >= self.offsets[index] + self.clips[index].duration:
            return False
        if index == 0:
            return True
        numbers = (self.parts[index - 1][0], self.parts[index][0])
        return numbers[1] in self.capture.buffer.discontinuities(numbers)

    def frame_source(self, position):
        if not self.clips:
            return None
        index = max(0, bisect_right(self.offsets, position) - 1)
        clip = self.clips[index]
        path = clip.path
        if isinstance(path, Path) and path.suffix == '.mp4':
            path = f"concat:{replay_index_path(path).with_suffix('.init.mp4')}|{path}"
        return path, min(max(0, position - self.offsets[index]), max(0, clip.duration - .15))

    def comments(self, events):
        # Match each event to the wall-clock interval of its captured segment. The
        # first matching boundary ends the interval, so gaps between inputs stay gaps.
        captured = sorted((clip.captured_until, offset, clip.duration)
                          for offset, clip in zip(self.offsets, self.clips))
        ends = [end for end, _offset, _duration in captured]
        comments = []
        for stamp, event in events:
            index = bisect_right(ends, stamp)
            if index < len(captured):
                end, offset, duration = captured[index]
                if stamp >= end - duration:
                    comments.append((offset + (stamp - (end - duration)), event))
        return sorted(comments, key=lambda item: item[0])
