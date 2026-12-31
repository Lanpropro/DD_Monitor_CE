"""Latest libmpv values for periodic UI checks, scoped to one load."""
from threading import Lock


class PlaybackProperties:
    NAMES = ('video-out-params', 'video-params', 'vo-configured', 'time-pos',
             'audio-pts', 'eof-reached', 'idle-active', 'seeking', 'paused-for-cache',
             'demuxer-cache-state', 'demuxer-cache-duration', 'hwdec-current', 'volume', 'mute')

    def __init__(self, core):
        self.core = core
        self._values = {}
        self._lock = Lock()
        self._registered = []

    @classmethod
    def observe(cls, core):
        if not hasattr(type(core), 'observe_property'):
            return None
        properties = cls(core)
        try:
            for name in cls.NAMES:
                # python-mpv appends the callback before asking libmpv to observe.
                properties._registered.append(name)
                core.observe_property(name, properties._changed)
        except (AttributeError, RuntimeError, TypeError, ValueError):
            properties.close()
            return None
        return properties

    def _changed(self, name, value):
        # Runs on the mpv event thread. A retired load cannot write into the next one.
        with self._lock:
            if value is None:
                self._values.pop(name, None)
            else:
                self._values[name] = value

    def snapshot(self):
        with self._lock:
            return self._values.copy()

    def close(self):
        for name in self._registered:
            try:
                self.core.unobserve_property(name, self._changed)
            except (AttributeError, RuntimeError, TypeError, ValueError):
                pass
        self._registered.clear()
        self.core = None


def poll_reader(player):
    """Read one consistent snapshot. Never synchronously fill individual gaps."""
    properties = getattr(player, '_poll_properties', None)
    if not isinstance(properties, PlaybackProperties):
        return player._prop  # Backends without property observation.
    if properties.core is None or properties.core is not player.player:
        return {}.get
    return properties.snapshot().get
