"""Bounded packet caching and refill recovery for high bitrate domestic streams."""
import math

from .bili import is_hls_profile


BUFFERED_PROFILES = frozenset(('douyu', 'douyin'))


def cache_options(profile, *, silent=False, live_rewind=False):
    buffered = not silent and profile in BUFFERED_PROFILES
    # Bilibili HLS needs more headroom after a stall, without delaying first playback.
    longer_refill = buffered or (not silent and is_hls_profile(profile))
    options = {'demuxer-max-bytes': '64MiB' if buffered else '16MiB',
               'cache-pause-initial': buffered,
               'cache-pause-wait': 3 if longer_refill else 1}
    # A wall core can return to live playback after a watch-later video.
    if not silent and not live_rewind:
        options['demuxer-max-back-bytes'] = '16MiB' if profile == 'bili_watchlater' else 0
    return options


class RefillWatch:
    """Watch the video cache timestamp, not incoming audio bytes alone."""
    IDLE_TICKS = 6
    MAX_REFILL_TICKS = 20

    def __init__(self):
        self.reset()

    def reset(self):
        self.end = None
        self.idle_ticks = self.IDLE_TICKS

    BILI_IDLE_TICKS = 4

    def bili_wait_limit(self, default, end):
        """During a cache pause, distinguish a growing buffer from a stale snapshot."""
        if not isinstance(end, (int, float)) or not math.isfinite(end):
            self.reset()
            return default
        if self.end is None:
            self.idle_ticks = 1
        elif end > self.end:
            self.idle_ticks = 0
        else:
            self.idle_ticks += 1
        self.end = end
        return self.BILI_IDLE_TICKS if self.idle_ticks >= self.BILI_IDLE_TICKS else self.MAX_REFILL_TICKS

    def wait_limit(self, default, end):
        if not isinstance(end, (int, float)) or not math.isfinite(end):
            self.reset()
            return default
        if end > 0 and (self.end is None or end > self.end):
            self.idle_ticks = 0
        elif self.end is not None and end < self.end:
            self.idle_ticks = self.IDLE_TICKS
        else:
            self.idle_ticks += 1
        self.end = end
        return max(default, self.MAX_REFILL_TICKS) if self.idle_ticks < self.IDLE_TICKS else default
