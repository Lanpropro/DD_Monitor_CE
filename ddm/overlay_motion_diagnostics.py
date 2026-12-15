"""Bounded GUI-thread timings only. No message data, image captures or per-frame I/O."""
from collections import Counter, defaultdict, deque
from functools import wraps
from time import perf_counter
from weakref import WeakKeyDictionary, ref

from PySide6.QtCore import Qt, QTimer

from .danmaku_diagnostics import _milliseconds
from .live_diagnostics import replace_hook
from .result_notice import ResultNotice
from .video_danmaku_quick import QuickDanmakuLayer, _owned_by
from .video_super_chat import SuperChatOverlay


class OverlayMotion:
    def __init__(self, window, cleanup):
        self.window = window
        self.samples = defaultdict(lambda: deque(maxlen=4096))
        self.calls = Counter()
        self.last = WeakKeyDictionary()
        self.stopped = False
        for owner, methods in (
            (SuperChatOverlay, dict(mouseMoveEvent='sc.drag', sync='sc.sync',
                                    _clip_surface='sc.position', paintEvent='sc.paint')),
            (QuickDanmakuLayer, dict(_update_occlusion='quick.occlusion')),
            (ResultNotice, dict(show_message='notice.show', paintEvent='notice.paint',
                                _motion_frame='notice.entry', reposition='notice.reposition',
                                dismiss='notice.dismiss', hideEvent='notice.hide')),
        ):
            for name, phase in methods.items():
                replace_hook(cleanup, owner, name, self.wrap(getattr(owner, name), phase))
        self.timer = QTimer(window)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.pulse)
        self.tick = perf_counter()
        cleanup.callback(self.stop)
        self.timer.start(16)

    def stop(self):
        self.stopped = True
        self.timer.stop()
        self.timer.deleteLater()

    def record(self, phase, seconds):
        self.calls[phase] += 1
        self.samples[phase].append(seconds)

    def pulse(self):
        now = perf_counter()
        self.record('heartbeat', now - self.tick)
        self.tick = now

    def summary(self):
        return {name: dict(calls=self.calls[name], **_milliseconds(values))
                for name, values in self.samples.items()}

    def wrap(self, method, phase):
        # A new toast can connect a Qt signal to a bound method during capture.
        # Do not retain the capture or window through that signal after cleanup.
        reference = ref(self)

        @wraps(method)
        def call(widget, *args, **kwargs):
            trace = reference()
            if trace is None or trace.stopped:
                return method(widget, *args, **kwargs)
            owner = widget.parent if phase == 'quick.occlusion' else widget
            if not _owned_by(owner, trace.window):
                return method(widget, *args, **kwargs)
            if phase == 'sc.drag' and widget._gesture != 'drag':
                return method(widget, *args, **kwargs)
            if isinstance(widget, ResultNotice):
                live = (kwargs.get('kind') == 'live' if phase == 'notice.show'
                        else widget._live_notice)
                if not live:
                    return method(widget, *args, **kwargs)
            start = perf_counter()
            state = trace.last.setdefault(widget, {})
            label = phase
            if phase == 'notice.show':
                state.clear()
                state['show'] = start
            elif phase == 'notice.entry':
                state['frame_hook'] = True
                label = 'notice.exit' if widget._leaving else 'notice.entry'
            elif phase == 'notice.reposition':
                if widget._stack_offset:
                    label = 'notice.reflow'
                elif widget._live_timer.isActive() and not state.get('frame_hook'):
                    # A pre-existing toast connected its frame slot before the hook.
                    label = 'notice.exit' if widget._leaving else 'notice.entry'
            elif phase == 'sc.drag' and not widget._moved:
                state.clear()
            if label in ('sc.drag', 'notice.entry', 'notice.exit', 'notice.reflow'):
                previous = state.get(label)
                if previous is not None:
                    trace.record(label + '.gap', start - previous)
                state[label] = start
            result = method(widget, *args, **kwargs)
            end = perf_counter()
            trace.record(label, end - start)
            if phase == 'notice.paint' and 'show' in state:
                trace.record('notice.first_paint', end - state.pop('show'))
            return result

        return call
