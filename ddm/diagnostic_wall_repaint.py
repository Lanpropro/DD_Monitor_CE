"""Opt-in GUI timings for video parameter reads and the main surface paint pass."""
from collections import defaultdict
from contextlib import ExitStack
import sys
from threading import get_ident
from time import perf_counter

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel, QPushButton, QToolButton

from . import continuous_corners
from .live_diagnostics import replace_hook
from .player import TilePlayer


def _source(caller):
    # Only fixed labels are logged, never frame contents or mpv data.
    name = caller.f_code.co_name
    if name == 'video_aspect':
        parent = caller.f_back.f_code.co_name
        if parent not in ('_update_video_fit', '_refresh_aspects', 'aspects_for', 'on_video_resolution',
                          'is_portrait_video', 'room_info', '_start_parallel'):
            parent = 'other'
        return 'video_aspect.' + parent
    return name if name in ('_check', 'stream_info', 'poll', 'codec_status') else 'other'


def _record(row, start, end, origin):
    elapsed = (end - start) * 1000
    row['calls'] += 1
    row['total_ms'] += elapsed
    if elapsed > row['max_ms']:
        row['max_ms'] = elapsed
        row['max_at_ms'] = (start - origin) * 1000
    return elapsed


class WallRepaintTrace:
    def __init__(self, window, emit):
        self.window, self.emit = window, emit
        self.closed = False
        self.started = self.tick = self.interval = perf_counter()
        self.reset()
        self.timer = QTimer(window)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.pulse)
        self.cleanup = ExitStack()
        prop = TilePlayer._prop
        gui = get_ident()

        def measured(player, name, default=None):
            if (name not in ('video-params', 'video-out-params') or get_ident() != gui
                    or player.player is None or player._released):
                return prop(player, name, default)
            source = _source(sys._getframe(1))
            row = self.reads[source + ':' + name]
            start = perf_counter()
            result = prop(player, name, default)
            self.read_ms += _record(row, start, perf_counter(), self.started)
            if not isinstance(result, dict) or not result:
                row['empty'] += 1
            return result

        replace_hook(self.cleanup, TilePlayer, '_prop', measured)
        replace_hook(self.cleanup, continuous_corners, '_repaint_trace', self)
        window.destroyed.connect(self.stop)
        self.timer.start(16)

    def reset(self):
        self.reads = defaultdict(lambda: dict(calls=0, total_ms=0., max_ms=0., empty=0))
        self.surfaces = defaultdict(lambda: dict(calls=0, total_ms=0., max_ms=0., misses=0,
                                                  values_ms=0., no_radius=0, no_radius_ms=0.))
        self.heartbeat = dict(calls=0, max_ms=0., over_50_ms=0, over_250_ms=0)
        self.surface_ms = self.read_ms = 0.

    def surface(self, widget):
        for kind in (QLabel, QPushButton, QToolButton):
            if isinstance(widget, kind):
                return self.surfaces[kind.__name__]
        return self.surfaces['Tile' if type(widget).__name__ == 'Tile' else 'other']

    def paint(self, row, values, start, resolved, end):
        self.surface_ms += _record(row, start, end, self.started)
        lookup = (resolved - start) * 1000
        row['values_ms'] += lookup
        if not any(key.endswith('radius') for key in values):
            row['no_radius'] += 1
            row['no_radius_ms'] += lookup

    def record_gap(self, now, *, partial=False):
        gap = (now - self.tick) * 1000
        beat = self.heartbeat
        beat['calls'] += 1
        beat['over_50_ms'] += gap >= 50
        beat['over_250_ms'] += gap >= 250
        if gap > beat['max_ms']:
            beat.update(max_ms=gap, max_at_ms=(self.tick - self.started) * 1000, max_partial=partial,
                        read_ms=self.read_ms, surface_ms=self.surface_ms)
        self.tick = now
        self.surface_ms = self.read_ms = 0.

    def pulse(self):
        now = perf_counter()
        self.record_gap(now)
        if now - self.started >= 600:
            self.stop()
        elif now - self.interval >= 1:
            self.flush('interval')

    def flush(self, reason):
        if self.closed:
            return
        now = perf_counter()
        if reason != 'interval':
            # The marker or quit event can be dispatched before an overdue timer.
            if now - self.tick >= .05:
                self.record_gap(now, partial=True)
            self.tick = now
        for row in self.surfaces.values():
            row['hits'] = row['calls'] - row['misses']
        for row in (*self.surfaces.values(), *self.reads.values(), self.heartbeat):
            for key, value in row.items():
                if key.endswith('_ms'):
                    row[key] = round(value, 3)
        window = self.window
        self.emit('wall-repaint', reason=reason, at_ms=round((self.interval - self.started) * 1000),
                  duration_ms=round((now - self.interval) * 1000), tiles=len(window.wall.tiles),
                  players=len(window.players), playing=sum(p.state == 'playing' for p in window.players.values()),
                  sidebar_collapsed=window.sidebar.collapsed,
                  video_fit=bool(window.settings.get('video_fit')), pip=window.picture_in_picture.active,
                  heartbeat=self.heartbeat, reads=self.reads, surfaces=self.surfaces)
        self.interval = now
        self.reset()

    def stop(self):
        if not self.closed:
            self.timer.stop()
            self.cleanup.close()
            self.flush('stop')
            self.closed = True
