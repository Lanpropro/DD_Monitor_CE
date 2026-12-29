"""One optional entry snapshot per room shared by the visible chat panels."""
from PySide6.QtCore import QThread
from shiboken6 import isValid

from . import bili_danmaku_history, config, qt_lifecycle
from .danmaku_filter import event_blocked


class RoomHistory(QThread):
    @qt_lifecycle.construction
    def __init__(self, room_id, host):
        super().__init__(host)
        self.room_id = room_id
        self._panels = {}
        self._events = []
        self._ready = False
        self._limit = None
        self.finished.connect(self._deliver)

    @qt_lifecycle.running
    def run(self):
        try:
            if not self.isInterruptionRequested():
                self._events = bili_danmaku_history.fetch_history(
                    self.room_id, cancelled=self.isInterruptionRequested)
        except Exception:  # An optional snapshot must never interrupt the live connection.
            self._events = []

    def subscribe(self, panels):
        added = [panel for panel in panels if panel not in self._panels]
        # Clear changes the epoch, but does not count as a new entry.
        self._panels = {panel: self._panels.get(panel, panel._message_epoch) for panel in panels}
        if self._ready:
            if self._limit != config.bili_danmaku_history_count(self.parent().settings):
                self._show(panels)
            elif added:
                self._show(added)

    def _deliver(self):
        self._ready = True
        if self._panels:
            self._show(tuple(self._panels))
        else:
            retired = self.parent()._danmaku_retired
            if self in retired:
                retired.remove(self)
            self.deleteLater()

    def _show(self, panels):
        host = self.parent()
        if host._closing or host.settings.get('bili_danmaku_history_enabled', True) is not True:
            return
        self._limit = config.bili_danmaku_history_count(host.settings)
        allowed = [e for e in self._events if not event_blocked(e, self.room_id, host.settings)]
        if self._limit:
            allowed = allowed[-self._limit:]
        for panel in panels:
            if isValid(panel) and self._panels.get(panel) == panel._message_epoch:
                panel.document_control.prepend_history(allowed, room_id=self.room_id)

    def retire(self):
        self._panels.clear()
        if self._ready:
            self.deleteLater()
        else:
            self.requestInterruption()
            self.parent()._danmaku_retired.append(self)
