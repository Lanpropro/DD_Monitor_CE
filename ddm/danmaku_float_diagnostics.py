"""Bounded geometry and Qt handler timings for a live floating chat capture."""
from collections import deque
from contextlib import ExitStack
from time import perf_counter

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtWidgets import QApplication

from .danmaku_diagnostics import _milliseconds
from .danmaku_float_window import DanmakuFloatWindow
from .danmaku_widgets import DanmakuPanel, DanmakuTextBrowser
from .live_diagnostics import replace_hook
from .pane_source_picker import SourcePicker


# Gaps between gestures are not frames. Long handler durations remain uncapped.
_IDLE_SECONDS = .1
_SAMPLE_LIMIT = 16384


class _Timings:
    def __init__(self):
        self.samples = deque(maxlen=_SAMPLE_LIMIT)
        self.count = 0
        self.maximum = 0.0

    def add(self, seconds):
        self.samples.append(seconds)
        self.count += 1
        self.maximum = max(self.maximum, seconds)

    def summary(self):
        result = _milliseconds(self.samples) or {}
        result.update(count=self.count, sampled=len(self.samples))
        if self.count:
            result['max'] = round(self.maximum * 1000, 3)
        return result


class DanmakuFloatTrace(QObject):
    def __init__(self, window, emit, done, seconds):
        super().__init__(window)
        self.window, self.emit, self.done = window, emit, done
        self.cleanup = ExitStack()
        self.timer = QTimer(self, singleShot=True, interval=seconds * 1000)
        self.timer.timeout.connect(self.finish)
        self.frames = {}
        self.panels = set()
        self.beat = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self.beat.timeout.connect(self.pulse)
        self.heartbeat = _Timings()
        self.over_50_ms = 0
        self.windows_seen = self.max_blocks = 0
        self.phases = {}
        self.motion = {action: dict(changes=0, idle_breaks=0, interval_ms=_Timings())
                       for action in ('move', 'horizontal', 'vertical', 'both')}

    def start(self):
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, DanmakuFloatWindow):
                self.watch(widget)
        original = DanmakuFloatWindow.__init__

        def create(window, *args, **kwargs):
            original(window, *args, **kwargs)
            self.watch(window)

        replace_hook(self.cleanup, DanmakuFloatWindow, '__init__', create)
        self.last_beat = perf_counter()
        self.beat.start()
        self.timer.start()

    def pulse(self):
        now = perf_counter()
        elapsed = now - self.last_beat
        self.last_beat = now
        self.heartbeat.add(elapsed)
        self.over_50_ms += elapsed >= .05

    def watch(self, window):
        if window.parentWidget() is not self.window:
            return
        # PySide caches virtual methods on live widgets. Bind each instance,
        # including ones created before capture, and restore via replace_hook.
        self.hook(window, 'event', {
            QEvent.Show: 'show', QEvent.Hide: 'hide', QEvent.Move: 'float-move',
            QEvent.Resize: 'float-resize', QEvent.Paint: 'float-paint', QEvent.UpdateRequest: 'float-update'})
        self.hook(window, '_move_group', 'group-move')
        self.hook(window, '_snap_candidate', 'snap')
        self.hook(window, '_sync_glass', 'glass')
        self.hook(window, 'setGeometry', 'resize-commit')
        self.hook(window, 'attach_panel', 'attach-panel')
        if window.isVisible():
            self.observe(window)

    def observe(self, window):
        if window not in self.frames:
            self.windows_seen += 1
        self.frames[window] = window.geometry().getRect(), None, None
        for panel in window.findChildren(DanmakuPanel):
            self.watch_panel(panel)

    def watch_panel(self, panel):
        if panel in self.panels:
            return
        self.panels.add(panel)
        self.max_blocks = max(self.max_blocks, panel.body.document().blockCount())
        self.hook(panel.body, 'viewportEvent', {
            QEvent.Resize: 'viewport-resize', QEvent.Paint: 'viewport-paint'})
        self.hook(panel, 'resizeEvent', 'panel-resize')
        self.hook(panel, '_layout_header', 'header-layout')
        if isinstance(getattr(panel, 'source_picker', None), SourcePicker):
            self.hook(panel.source_picker, '_place_header', 'source-header')

    def change(self, window, now):
        frame = self.frames.get(window)
        if frame is None:
            return
        previous, last_action, last_time = frame
        rect = window.geometry().getRect()
        if previous == rect:
            return
        # Dragging a left/top edge sends both Move and Resize for one geometry.
        width = rect[2] != previous[2]
        height = rect[3] != previous[3]
        if width and height:
            action = 'both'
        elif width:
            action = 'horizontal'
        else:
            action = 'vertical' if height else 'move'
        self.frames[window] = rect, action, now
        data = self.motion[action]
        data['changes'] += 1
        if action == last_action:
            elapsed = now - last_time
            if elapsed < _IDLE_SECONDS:
                data['interval_ms'].add(elapsed)
            else:
                data['idle_breaks'] += 1

    def hook(self, widget, name, labels):
        original = getattr(widget, name)

        def measured(*args, **kwargs):
            label = labels.get(args[0].type()) if isinstance(labels, dict) else labels
            if label is None or (label == 'resize-commit' and
                                 getattr(getattr(widget, '_resize', None), 'press', None) is None):
                return original(*args, **kwargs)
            window = widget.window()
            if not isinstance(window, DanmakuFloatWindow) or window.parentWidget() is not self.window:
                return original(*args, **kwargs)
            if label == 'show':
                self.observe(window)
            elif label == 'hide':
                self.frames[window] = None
            elif label == 'attach-panel':
                self.watch_panel(args[0] if args else kwargs['panel'])
            elif label in ('float-move', 'float-resize'):
                self.change(window, perf_counter())
            elif isinstance(widget, DanmakuTextBrowser):
                self.max_blocks = max(self.max_blocks, widget.document().blockCount())
            started = perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                if label not in self.phases:
                    self.phases[label] = _Timings()
                self.phases[label].add(perf_counter() - started)

        replace_hook(self.cleanup, widget, name, measured)

    def finish(self):
        self.emit('danmaku-float-summary', windows_seen=self.windows_seen, max_blocks=self.max_blocks,
                  idle_gap_ms=round(_IDLE_SECONDS * 1000),
                  heartbeat_ms=dict(self.heartbeat.summary(), over_50_ms=self.over_50_ms),
                  motion={k: dict(v, interval_ms=v['interval_ms'].summary()) for k, v in self.motion.items()},
                  phases={k: timing.summary() for k, timing in self.phases.items()})
        self.done('window-ended')

    def stop(self):
        self.timer.stop()
        self.beat.stop()
        self.cleanup.close()
        self.frames.clear()
        self.panels.clear()
        self.deleteLater()
