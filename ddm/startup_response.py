"""Short first-window capture for the portable startup probe. Never log input content."""
from collections import Counter
import threading
import time

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication

from . import startup_timing
from .heartbeat_stacks import HeartbeatStacks
from .startup_scroll_diagnostics import ScrollCapture


def stack_key(stack):
    # Some frames come from plugins. Export only known host module names and lines.
    frames = []
    for frame in stack:
        path = frame['file'].replace('\\', '/')
        module = path.rsplit('/', 1)[-1].removesuffix('.py')
        if module in ('app', 'player', 'mpv', 'stream_playback', 'audio_output', 'sidebar_item',
                      'sidebar_items', 'sidebar_thumbnail', 'sidebar_interaction', 'sidebar_navigation',
                      'sidebar_sort', 'sidebar_folder_control', 'room_images', 'room_status',
                      'theme', 'plugins', 'tile_widgets', 'tile_presentation', 'continuous_corners',
                      'skin_background', 'fullscreen_bar', 'window_layout', 'video_surface'):
            frames.append(f"{module}:{frame['line']}")
        if len(frames) == 4:
            break
    return '>'.join(frames) or 'external'


class _Scroll(ScrollCapture):
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Wheel and self.probe.first_wheel < 0:
            self.probe.first_wheel = round((time.perf_counter() - self.probe.started) * 1000)
        return super().eventFilter(obj, event)


_EVENTS = {kind: kind.name for kind in (QEvent.Timer, QEvent.MetaCall, QEvent.UpdateRequest,
           QEvent.LayoutRequest, QEvent.Paint, QEvent.Resize, QEvent.Wheel, QEvent.Show,
           QEvent.PolishRequest, QEvent.StyleChange, QEvent.Expose, QEvent.DeferredDelete)}
_TARGETS = frozenset(('MainWindow', 'Sidebar', 'NavItem', 'Tile', 'VideoSurface', 'QWidget',
                      'QWindow', 'QLabel', 'QTimer', 'QScrollBar', 'QApplication', 'ElidedLabel',
                      'NavThumb', 'RoomListBox', 'QWidgetWindow'))


class StartupResponse(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.stopped = threading.Event()
        self.beat = QTimer(self)
        self.beat.setTimerType(Qt.PreciseTimer)
        self.beat.timeout.connect(self.pulse)
        self.sampler = HeartbeatStacks()
        window.destroyed.connect(self.sampler.stopped.set)
        self.scroll = None
        self.totals = {'idle': Counter(), 'scroll': Counter()}
        self.longest = {'idle': [], 'scroll': []}
        self.axes = {}
        self.wheels = 0
        self.first_wheel = self.first_move = -1
        self.moving = False
        self.first_paint = -1
        self.surface_count = self.surface_ms = self.surface_max = 0
        self.surfaces = set()
        self.slow_events = []
        self.dispatching = False
        self.app = QApplication.instance()
        window.installEventFilter(self)

    def eventFilter(self, window, event):
        if event.type() == QEvent.Show and not self.stopped.is_set():
            window.removeEventFilter(self)
            self.started = time.perf_counter()
            self.scroll = _Scroll(window.sidebar, self)
            self.original_notify = self.app.notify
            self.notify_override = vars(self.app).get('notify')
            self.app.notify = self.notify
            startup_timing.surface_observer = self.surface
            window.destroyed.connect(self.detach_events)
            self.sampler.pulse(self.started)
            self.sampler.worker.start()
            startup_timing.response('response_start offset_ms=%d', startup_timing.offset_ms(self.started))
            self.beat.start(16)
        return False

    def detach_events(self):
        if self.app.notify == self.notify:
            if self.notify_override is None:
                del self.app.notify
            else:
                self.app.notify = self.notify_override
        if startup_timing.surface_observer == self.surface:
            startup_timing.surface_observer = None

    def surface(self, widget, start, end):
        # Count the host style filter only, not presentation to the monitor.
        if self.first_paint < 0:
            if widget.window() != self.parent():
                return
            self.first_paint = round((start - self.started) * 1000)
        self.surface_count += 1
        elapsed = (end - start) * 1000
        self.surface_ms += elapsed
        self.surface_max = max(self.surface_max, elapsed)
        self.surfaces.add(id(widget))

    def notify(self, receiver, event):
        # Time outer GUI deliveries only. Delivery can delete the receiver.
        if self.dispatching or threading.get_ident() != self.sampler.gui_thread:
            return self.original_notify(receiver, event)
        kind, target = event.type(), type(receiver).__name__
        count, painted = self.surface_count, self.surface_ms
        self.dispatching = True
        start = time.perf_counter()
        try:
            return self.original_notify(receiver, event)
        finally:
            elapsed = (time.perf_counter() - start) * 1000
            self.dispatching = False
            if elapsed >= 25 and not self.stopped.is_set():
                self.slow_events.append((elapsed, round((start - self.started) * 1000),
                                         _EVENTS.get(kind, 'Other'), target if target in _TARGETS else 'Other',
                                         self.surface_count - count, self.surface_ms - painted))
                self.slow_events.sort(reverse=True)
                del self.slow_events[12:]

    def write(self, stage, **values):
        self.moving = True
        if stage == 'sidebar-scroll-start':
            if self.first_move < 0:
                self.first_move = round((time.perf_counter() - self.started) * 1000)
            return
        row = self.axes.setdefault(values['axis'], Counter())
        row['bursts'] += 1
        row['changes'] += values['changes']
        row['max_gap'] = max(row['max_gap'], round(values['max_change_gap_ms']))
        row['active'] += round(values['active_ms'])

    def pulse(self):
        now = time.perf_counter()
        elapsed, samples = self.sampler.pulse(now)
        at = round((now - self.started) * 1000)
        wheel = self.scroll.total_wheels != self.wheels
        self.wheels = self.scroll.total_wheels
        kind = 'scroll' if wheel or self.moving or self.scroll.timer.isActive() else 'idle'
        self.moving = False
        row = self.totals[kind]
        row['ticks'] += 1
        row['max'] = max(row['max'], elapsed)
        row['over50'] += elapsed >= 50
        row['over250'] += elapsed >= 250
        if elapsed >= 50:
            longest = self.longest[kind]
            longest.append((elapsed, max(0, at - round(elapsed)), samples))
            longest.sort(key=lambda item: item[0], reverse=True)
            del longest[3:]
        if at >= 15000:
            self.finish()

    def finish(self):
        if self.stopped.is_set():
            return
        self.beat.stop()
        if self.scroll is not None:
            self.detach_events()
            self.scroll.finish()
        self.stopped.set()
        self.sampler.stop()
        if self.scroll is not None:
            self.scroll.detach()
            startup_timing.response('first_paint_ms=%d surface_count=%d repeat_count=%d surface_ms=%.1f max_ms=%.1f',
                                    self.first_paint, self.surface_count, self.surface_count - len(self.surfaces),
                                    self.surface_ms, self.surface_max)
            self.surfaces.clear()
            for elapsed, at, kind, target, count, painted in self.slow_events:
                startup_timing.response('event=%s target=%s at_ms=%d duration_ms=%.1f paints=%d paint_ms=%.1f',
                                        kind, target, at, elapsed, count, painted)
            for kind, row in self.totals.items():
                startup_timing.response('heartbeat=%s ticks=%d max_ms=%.1f over50=%d over250=%d',
                                        kind, row['ticks'], row['max'], row['over50'], row['over250'])
                for elapsed, at, samples in self.longest[kind]:
                    counts = Counter(stack_key(s['stack']) for s in samples)
                    for stack, hits in counts.most_common(3) or [('external', 0)]:
                        startup_timing.response('gap=%s at_ms=%d duration_ms=%.1f hits=%d samples=%d stack=%s',
                                                kind, at, elapsed, hits, len(samples), stack)
            for axis, row in self.axes.items():
                startup_timing.response('axis=%s bursts=%d changes=%d active_ms=%d max_gap_ms=%d',
                                        axis, row['bursts'], row['changes'], row['active'], row['max_gap'])
            startup_timing.response('response_end duration_ms=%d wheels=%d first_wheel_ms=%d first_move_ms=%d',
                                    round((time.perf_counter() - self.started) * 1000), self.wheels,
                                    self.first_wheel, self.first_move)
        startup_timing.stop_details()
