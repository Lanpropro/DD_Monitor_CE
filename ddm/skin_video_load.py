"""Adaptive pacing for the Qt video wallpaper, independent of stream quality."""
import time

from PySide6.QtCore import Qt, QTimer


class WallpaperLoad:
    # Relative to the window's physical resolution. Keep the last frame at 0 fps.
    rates = (30, 15, 8, 0)
    scales = (1., .75, .5, .5)
    counters = ('frame-drop-count', 'decoder-frame-drop-count')

    def __init__(self, layer):
        self.layer = layer
        self.timer = QTimer(layer, interval=20, timerType=Qt.PreciseTimer)
        self.timer.timeout.connect(self._pulse)
        self._watched = {}
        self.level = self.busy = self.severe = self.stable = 0

    @property
    def paused(self):
        return self.rates[self.level] == 0

    def set_active(self, active):
        if active == self.timer.isActive():
            return
        if active:
            self._start = self._last = time.perf_counter()
            self._ticks = self._late = 0
            self.timer.start()
        else:
            self.timer.stop()
            self._detach(set(self._watched))
            self.level = self.busy = self.severe = self.stable = 0

    def _detach(self, keys):
        for key in keys:
            core, _ = key
            _, _, observed = self._watched.pop(key)
            if core.handle is not None:  # mpv may already have terminated.
                for name, callback in observed:
                    try:
                        core.unobserve_property(name, callback)
                    except (RuntimeError, ValueError):
                        pass  # The playback session may have ended during teardown.

    def drops(self):
        # mpv reports changes on its event thread. Never synchronously query
        # a busy video output from the GUI thread or touch Qt in the callback.
        active = {(p.player, p.play_session) for p in getattr(self.layer._window, 'players', {}).values()
                  if getattr(p, 'player', None) is not None and p.state == 'playing' and not p.paused}
        self._detach(self._watched.keys() - active)
        for key in active - self._watched.keys():
            values, observed = {}, []
            self._watched[key] = values, {}, observed
            callback = values.__setitem__
            for name in self.counters:
                try:
                    key[0].observe_property(name, callback)
                except (RuntimeError, ValueError):
                    continue
                observed.append((name, callback))
        total = 0
        for current, previous, _ in self._watched.values():
            for name, value in current.copy().items():
                if isinstance(value, int):
                    total += max(0, value - previous.get(name, value))
                    previous[name] = value
                else:
                    previous.pop(name, None)
        return total

    def _pulse(self):
        now = time.perf_counter()
        self._ticks += 1
        self._late += now - self._last >= .05
        self._last = now
        elapsed = now - self._start
        if elapsed >= 1:
            self.sample(elapsed * 1000 / self._ticks, self._late, self.drops())
            self._start = now
            self._ticks = self._late = 0

    def sample(self, mean_ms, late, drops):
        severe = mean_ms >= 45 or drops >= 12
        busy = mean_ms >= 32 or late >= 4 or drops >= 4
        stable = mean_ms < 26 and late <= 1 and drops <= 1
        self.busy = self.busy + 1 if busy else 0
        self.severe = self.severe + 1 if severe else 0
        self.stable = self.stable + 1 if stable else 0
        was_paused = self.paused
        if self.paused and not self._watched:
            self.level = 2
        elif severe or self.busy >= 2:
            # Only hold a frame for severe overload during live playback.
            if self.level < 2 or (self.level == 2 and self.severe >= 2 and self._watched):
                self.level += 1
            self.busy = 0
        elif self.stable >= 5:
            self.level = max(0, self.level - 1)
            self.stable = 0
        if self.paused != was_paused:
            self.layer._load_pause_changed()
