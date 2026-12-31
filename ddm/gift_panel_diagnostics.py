"""Numeric, on-demand timings for the host's gift pickers. Never inspect gift or account data."""
from collections import defaultdict, deque
from contextlib import ExitStack
from functools import wraps
from time import perf_counter

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from shiboken6 import isValid

from .bili_interaction.gift_popup import GiftCard, GiftPopup
from .danmaku_diagnostics import _milliseconds
from .live_diagnostics import replace_hook


class GiftPanelProbe(QObject):
    MAX_SELECTIONS = 64

    def __init__(self, window, emit, done, seconds):
        super().__init__(window)
        self.window, self.emit, self.done = window, emit, done
        self.cleanup = ExitStack()
        self.timer = QTimer(self, singleShot=True, interval=seconds * 1000)
        self.timer.timeout.connect(self.finish)
        self.beat = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self.beat.timeout.connect(self.pulse)
        self.heartbeat = []
        self.phases = defaultdict(lambda: deque(maxlen=16384))
        self.selections = []
        self.skipped = 0
        self.active = {}

    def start(self):
        for name in ('open_at', '_theme', 'set_state', '_select', '_arrange', '_visible_media',
                     '_build_batch', 'hideEvent', 'show_super_chat'):
            if hasattr(GiftPopup, name):
                self.hook(name)
        original = GiftCard.__init__

        @wraps(original)
        def create(card, *args, **kwargs):
            started = perf_counter()
            original(card, *args, **kwargs)
            elapsed = perf_counter() - started
            popup = card.window()
            if self.active.get(popup):
                self.phases['GiftCard.__init__'].append(elapsed)
                _, row, watching = self.active[popup]
                row['construct_ms'] += elapsed * 1000
                if row['first_paint_ms'] is None:
                    watching.append(card)
                    card.installEventFilter(self)

        replace_hook(self.cleanup, GiftCard, '__init__', create)
        self.last_beat = perf_counter()
        self.beat.start()
        self.timer.start()

    def pulse(self):
        now = perf_counter()
        self.heartbeat.append(now - self.last_beat)
        self.last_beat = now

    def hook(self, name):
        original = getattr(GiftPopup, name)

        # Keep the slot name for PySide connections made before or during capture.
        @wraps(original)
        def measure(popup, *args, **kwargs):
            owner = popup.parentWidget()
            while owner is not None and owner is not self.window:
                owner = owner.parentWidget()
            if owner is None:
                return original(popup, *args, **kwargs)
            if name in ('_select', 'hideEvent', 'show_super_chat'):
                self.end(popup, {'_select': 'switched', 'hideEvent': 'hidden',
                                 'show_super_chat': 'super-chat'}[name])
            started = perf_counter()
            # A catalog can arrive while hidden. Start timing when construction resumes.
            if (name in ('_select', '_build_batch') and popup not in self.active
                    and popup.isVisible() and popup._sc_page is None):
                items = popup._current_items()
                if items:
                    if len(self.selections) < self.MAX_SELECTIONS:
                        row = dict(expected=len(items), built=0, construct_ms=0,
                                   start_cards=len(popup._cards) if name == '_build_batch' else 0,
                                   select_ms=None, first_paint_ms=None, complete_ms=None,
                                   batch_count=0, max_batch_ms=0, outcome='pending')
                        self.selections.append(row)
                        self.active[popup] = (started, row, [])
                    else:
                        self.active[popup] = None  # Count this selection only once across batches.
                        self.skipped += 1
            try:
                return original(popup, *args, **kwargs)
            finally:
                now = perf_counter()
                elapsed = now - started
                self.phases[name].append(elapsed)
                if name in ('_select', '_build_batch') and self.active.get(popup):
                    since, row, _ = self.active[popup]
                    duration = round(elapsed * 1000, 3)
                    if name == '_select':
                        row['select_ms'] = duration
                    else:
                        row['batch_count'] += 1
                        row['max_batch_ms'] = max(row['max_batch_ms'], duration)
                    # Last builder return includes insertion and layout work, not media downloads.
                    row['built'] = len(popup._cards)
                    if row['built'] == row['expected'] and row['complete_ms'] is None:
                        row['complete_ms'] = round((now - since) * 1000, 3)
                        row['outcome'] = 'complete'

        replace_hook(self.cleanup, GiftPopup, name, measure)

    def eventFilter(self, card, event):
        if event.type() == QEvent.Paint:
            popup = card.window()
            if self.active.get(popup):
                since, row, watching = self.active[popup]
                row['first_paint_ms'] = round((perf_counter() - since) * 1000, 3)
                self.unwatch(watching)
        return False

    def unwatch(self, watching):
        while watching:
            card = watching.pop()
            if isValid(card):
                card.removeEventFilter(self)

    def end(self, popup, reason):
        if active := self.active.pop(popup, None):
            _, row, watching = active
            self.unwatch(watching)
            row['construct_ms'] = round(row['construct_ms'], 3)
            if row['outcome'] == 'pending':
                row['outcome'] = reason

    def finish(self):
        for popup in list(self.active):
            self.end(popup, 'capture-ended')
        self.emit('gift-panel-summary', heartbeat_ms=_milliseconds(self.heartbeat),
                  over_50_ms=sum(gap >= .05 for gap in self.heartbeat),
                  phases_ms={k: dict(count=len(v), **_milliseconds(v)) for k, v in self.phases.items()},
                  selections=self.selections, skipped=self.skipped)
        self.done('window-ended')

    def stop(self):
        self.timer.stop()
        self.beat.stop()
        self.cleanup.close()
        for popup in list(self.active):
            self.end(popup, 'capture-ended')
        self.deleteLater()
