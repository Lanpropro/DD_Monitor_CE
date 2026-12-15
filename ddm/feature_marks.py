"""Local read state for the feature set introduced after v1.1.2."""
from time import time

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtGui import QColor


BATCH = 'after-1.1.2'
LIFETIME = 5 * 24 * 60 * 60
TYPES = {'new': ('新增', '#23ba81'), 'improved': ('优化', '#4798ff'), 'changed': ('变更', '#f39241')}
# Each feature has one read receipt, shared by its entry and all ancestors.
PAGES = {
    'general': {'priority': 'new', 'scope': 'changed', 'task': 'new'},
    'guide': {'guide': 'new'},
    'appearance': {'appearance': 'improved'},
    'playback': {'playback': 'changed'},
    'wall': {'zoom': 'new', 'follow_chat': 'new', 'wall': 'changed'},
    'streamer_defaults': {'streamer_defaults': 'changed'},
    'danmaku': {'float_send': 'new', 'capture': 'new'},
}
SETTINGS = {key: kind for entries in PAGES.values() for key, kind in entries.items()}
LAYOUTS = dict.fromkeys(('main_side', 'side_main2', 'portrait_bottom2', 'portrait_bottom4',
                         'portrait_bottom6', 'custom_grid16_169'), 'new')
LAYOUTS.update(draw='new', draft='new', link='new', grouping='changed')
NOTICES = {'announcement': 'new', 'replace': 'improved'}
FEATURES = {**SETTINGS, **LAYOUTS, **NOTICES, 'follow': 'changed'}


class FeatureMarks(QObject):
    changed = Signal()

    def __init__(self, parent, saved):
        super().__init__(parent)
        self.expiry = QTimer(self)
        self.expiry.setSingleShot(True)
        self.expiry.setTimerType(Qt.PreciseTimer)
        self.expiry.timeout.connect(self.changed)
        self.load(saved)

    def load(self, saved):
        saved = saved if isinstance(saved, dict) else {}
        colors = saved.get('colors')
        self.colors = {}
        for kind, (_, default) in TYPES.items():
            value = colors.get(kind) if isinstance(colors, dict) else None
            valid = isinstance(value, str) and len(value) == 7 and value.startswith('#') and QColor(value).isValid()
            self.colors[kind] = value if valid else default
        self.hidden = self._keys(saved.get('hidden'), TYPES)
        batch = saved if saved.get('batch') == BATCH else {}
        self.read = self._keys(batch.get('read'), FEATURES)
        now = int(time())
        start = batch.get('start')
        self.start = start if type(start) is int and 0 < start <= now else now
        self.expiry.stop()
        remaining = self.start + LIFETIME - now
        if remaining > 0:
            self.expiry.start(remaining * 1000)
        self.changed.emit()

    @staticmethod
    def _keys(values, allowed):
        return {key for key in values if isinstance(key, str) and key in allowed} if isinstance(values, list) else set()

    def snapshot(self):
        return dict(batch=BATCH, start=self.start, read=sorted(self.read),
                    colors=dict(self.colors), hidden=sorted(self.hidden))

    def visible(self, key):
        return self.expiry.isActive() and key not in self.read and FEATURES[key] not in self.hidden

    def dots(self, entries):
        active = {FEATURES[key] for key in entries if self.visible(key)}
        return [self.colors[kind] for kind in TYPES if kind in active]

    def seen(self, key):
        if key in FEATURES and key not in self.read and self.expiry.isActive():
            self.read.add(key)
            self.changed.emit()

    def set_all(self, read):
        self.read = set(FEATURES) if read else set()
        self.changed.emit()
