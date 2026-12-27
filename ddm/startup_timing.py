"""Bounded startup measurements. Only internal stage names and source locations enter the log."""
from collections import Counter
from contextlib import contextmanager
import logging
import sys
import threading
import time


_log = logging.getLogger('ddm.output')
_active = None
surface_observer = None


def _location(frame):
    while frame:
        path = frame.f_code.co_filename.replace('\\', '/').split('/')
        if len(path) >= 2 and path[-2] == 'ddm' and path[-1].endswith('.py'):
            module = path[-1][:-3]
            if module.isascii() and module.isidentifier():
                return f'{module}:{frame.f_lineno}'
        frame = frame.f_back
    return 'external'


class StartupTrace:
    def __init__(self):
        self.owner = threading.get_ident()
        self.started = time.perf_counter()
        self.current = ('paths', self.started, time.thread_time())
        self.stages = {}
        self.stages_start = self.started
        self.plugins = {}
        self.done = threading.Event()

    def enter(self, name):
        now = time.perf_counter()
        cpu = time.thread_time()
        stage, since, used = self.current
        if name == 'sidebar':
            self.stages_start = now
        self.current = name, now, cpu
        self.stages[stage] = (round((now - since) * 1000, 1), round((cpu - used) * 1000, 1))

    def sample(self):
        # No Qt calls from this thread. Do not retain frames or inspect locals.
        for _ in range(240):
            if self.done.wait(0.25):
                return
            phase = self.current
            name, since, _ = phase
            elapsed = time.perf_counter() - since
            if elapsed < 0.5 or name == 'notice':
                continue
            location = _location(sys._current_frames().get(self.owner))
            if self.current is phase and not self.done.is_set():
                _log.info('[启动采样] stage=%s elapsed_ms=%d at=%s', name, elapsed * 1000, location)


def _sample_response(owner, start, last_tick, stop):
    # Only inspect the GUI frame after a missed heartbeat. No Qt access here.
    while not stop.wait(.125):
        now = time.perf_counter()
        if now - start >= 15:
            break
        tick = last_tick()
        if now - tick < .20:
            continue
        location = _location(sys._current_frames().get(owner))
        if last_tick() == tick and not stop.is_set():
            _log.info('[启动采样] stage=event_loop elapsed_ms=%d at=%s',
                      (now - start) * 1000, location)


def watch_response(window):
    if _active is None:
        return
    from PySide6.QtCore import QTimer
    start = tick = _active.current[1]
    cpu = time.thread_time()
    stop = threading.Event()
    timer = QTimer(window)
    dispatcher = window.thread().eventDispatcher()
    wakes = blocks = 0

    def awake():
        nonlocal wakes
        wakes += 1

    def blocking():
        nonlocal blocks
        blocks += 1

    wake_connection = dispatcher.awake.connect(awake)
    block_connection = dispatcher.aboutToBlock.connect(blocking)

    def detach():
        if not stop.is_set():
            dispatcher.disconnect(wake_connection)
            dispatcher.disconnect(block_connection)
            stop.set()

    timer.destroyed.connect(detach)
    window.destroyed.connect(stop_details)
    start_details()
    counts = _details[1]

    def pulse():
        nonlocal tick, cpu, wakes, blocks
        previous, used = tick, cpu
        tick, cpu = time.perf_counter(), time.thread_time()
        if tick - previous >= .15:
            response('pulse_gap start_ms=%d elapsed_ms=%.1f cpu_ms=%.1f',
                     round((previous - start) * 1000), (tick - previous) * 1000, (cpu - used) * 1000)
            response('dispatch start_ms=%d wakes=%d blocks=%d wheels=%d changes=%d',
                     round((previous - start) * 1000), wakes, blocks,
                     counts['wheel'], counts['move'])
        wakes = blocks = 0
        if tick - start >= 15 or window._closing:
            detach()
            timer.stop()
            timer.deleteLater()
            stop_details()

    timer.timeout.connect(pulse)
    timer.start(50)
    threading.Thread(target=_sample_response, args=(_active.owner, start, lambda: tick, stop),
                     name='startup-response', daemon=True).start()


def begin():
    global _active
    trace = _active = StartupTrace()
    threading.Thread(target=trace.sample, name='startup-sampler', daemon=True).start()
    return trace


def phase(name):
    if _active is not None:
        _active.enter(name)
        if name == 'event_loop':
            # A fully covered native parent may never receive a paint event.
            from PySide6.QtCore import QTimer
            trace = _active

            def first_turn():
                if _active is trace:
                    trace.enter('first_turn')
                    QTimer.singleShot(0, finish)

            QTimer.singleShot(0, first_turn)


@contextmanager
def plugin_step(owner, step):
    """Aggregate by startup order. Never include an owner name in diagnostics."""
    trace = _active
    if (trace is None or trace.current[0] != 'plugins'
            or (len(trace.plugins) >= 32 and owner not in trace.plugins)):
        yield
        return
    row = trace.plugins.setdefault(owner, {'import': 0., 'load': 0., 'controls': 0., 'calls': 0})
    start = time.perf_counter()
    cpu = time.thread_time()
    try:
        yield
    except Exception as error:
        plugin_failure(owner, step, error)
        raise
    finally:
        if step == 'import':
            row['import_cpu'] = (time.thread_time() - cpu) * 1000
        row[step] += (time.perf_counter() - start) * 1000
        if step == 'controls':
            row['calls'] += 1


def plugin_failure(owner, step, error=None):
    trace = _active
    if trace is None or owner not in trace.plugins or trace.current[0] != 'plugins':
        return
    kind, dependency = 'other', 'other'
    if isinstance(error, ModuleNotFoundError):
        kind = 'missing'
    elif isinstance(error, ImportError):
        kind = 'import'
    elif isinstance(error, OSError):
        kind = 'io'
    elif isinstance(error, SyntaxError):
        kind = 'syntax'
    elif isinstance(error, AttributeError):
        kind = 'attribute'
    if isinstance(error, ImportError) and isinstance(error.name, str):
        root = error.name.partition('.')[0]
        if root in ('streamlink', 'ddm', 'PySide6', 'requests', 'cv2'):
            dependency = root
    index = list(trace.plugins).index(owner) + 1
    if isinstance(error, AttributeError) and _streamlink_attribute(error):
        dependency = 'streamlink'
    response('plugin_failure=%d phase=%s error=%s dependency=%s', index, step, kind, dependency)
    if step == 'import':
        import_issue(index, error)


def _streamlink_attribute(error):
    return str(error).startswith(("module 'streamlink'", "partially initialized module 'streamlink'"))


def import_issue(index, error):
    # Never copy the exception message, attribute name or path to diagnostics.
    message = str(error)
    partial = 'partially initialized module' in message
    if isinstance(error, ImportError):
        public = isinstance(error.name, str) and error.name.partition('.')[0] == 'streamlink'
        source = 'streamlink' if public else 'other'
        kind = 'missing' if isinstance(error, ModuleNotFoundError) else 'import'
    elif isinstance(error, AttributeError):
        source = 'streamlink' if _streamlink_attribute(error) else 'other'
        kind = 'attribute'
    else:
        source = kind = 'other'
    orphan = 'streamlink' not in sys.modules and 'streamlink.utils' in sys.modules
    response('import_issue=%d error=%s source=%s partial=%d orphan=%d utils=%d',
             index, kind, source, partial, orphan, "has no attribute 'utils'" in message)


def finish():
    global _active
    trace, _active = _active, None
    if trace is None:
        return
    trace.done.set()
    trace.enter('done')
    fields = ' '.join(f'{name}={wall}/{cpu}' for name, (wall, cpu) in trace.stages.items())
    _log.info('[启动分段] total_ms=%.1f wall_ms/thread_cpu_ms %s',
              (time.perf_counter() - trace.started) * 1000, fields)
    for index, row in enumerate(trace.plugins.values(), 1):
        _log.info('[启动插件] index=%d import_ms=%.1f load_ms=%.1f controls_ms=%.1f calls=%d',
                  index, row['import'], row['load'], row['controls'], row['calls'])
        if _details is not None and 'import_cpu' in row:
            response('plugin=%d import_cpu_ms=%.1f', index, row['import_cpu'])


# The extended probe outlives the original startup trace's first event turn.
_details = None


def start_details():
    global _details
    _details = (time.perf_counter(), Counter())


def stop_details():
    global _details
    details, _details = _details, None
    if details is not None:
        counts = details[1]
        response('sidebar_input wheels=%d changes=%d first_wheel_ms=%d first_move_ms=%d max_gap_ms=%d',
                 counts['wheel'], counts['move'], counts.get('first_wheel', -1),
                 counts.get('first_move', -1), counts['move_gap'])


def scroll_event(kind):
    if _details is None:
        return
    counts = _details[1]
    now = offset_ms(time.perf_counter())
    if kind == 'move' and not counts['wheel']:
        return
    counts[kind] += 1
    counts.setdefault('first_' + kind, now)
    if kind == 'move':
        if 'last_move' in counts:
            counts['move_gap'] = max(counts['move_gap'], now - counts['last_move'])
        counts['last_move'] = now


def offset_ms(now):
    return round((now - _details[0]) * 1000)


def response(fmt, *args):
    _log.info('[首窗] ' + fmt, *args)


@contextmanager
def step(name):
    details = _details
    if details is None or details[1][name] >= 8:
        yield
        return
    details[1][name] += 1
    start = time.perf_counter()
    cpu = time.thread_time()
    try:
        yield
    finally:
        if _details is details:
            response('job=%s start_ms=%d elapsed_ms=%.1f cpu_ms=%.1f', name,
                     round((start - details[0]) * 1000), (time.perf_counter() - start) * 1000,
                     (time.thread_time() - cpu) * 1000)


def checkpoint(name):
    if _active is not None and _active.current[0].startswith('sidebar'):
        response('checkpoint=%s offset_ms=%d', name,
                 round((time.perf_counter() - _active.stages_start) * 1000))
