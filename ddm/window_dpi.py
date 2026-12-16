"""Defer repeated QWidget DPI notifications until native geometry has caught up."""
import sys
import time

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import isValid


def display_change_pending(widget):
    control = getattr(widget.window(), 'dpi_control', None)
    return control is not None and control.display_pending


class DpiEventBatch(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self._display_events = 0
        self._widgets = set()
        self._events = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.flush)

    @property
    def display_pending(self):
        return self._display_events > 0

    def display_changed(self, *, mode_change):
        host = self.parent()
        if (not hasattr(host, 'wall') or host._closing or (host._startup_layout_pending and not mode_change)
                or host._interactive_resize or host._settling_resize or host._fullscreen_tile is not None
                or not host.isVisible() or host.isMinimized()):
            return
        # A visible window covered by native children may never receive its first paint.
        host._startup_layout_pending = False
        if not self.display_pending:
            self._display_started = time.perf_counter()
            self._display_events = 1
            host.wall.set_interactive_resize(True)
        else:
            self._display_events += 1
        host._resize_dirty = True
        host._resize_idle_timer.start()

    def end_display_change(self, *, settled=False):
        if not self.display_pending:
            return
        count, self._display_events = self._display_events, 0
        if settled:
            elapsed = (time.perf_counter() - self._display_started) * 1000
            print(f'[显示切换] 通知 {count} 次，至布局稳定 {elapsed:.1f} ms（含等待）',
                  file=sys.stderr, flush=True)

    def begin(self):
        if self._timer.isActive():
            return
        root = self.parent()
        self._widgets = {root, *root.findChildren(QWidget)}
        # The last installed application filter runs first, ahead of plugin filters.
        QApplication.instance().installEventFilter(self)
        self._timer.start(0)

    def eventFilter(self, watched, event):
        if watched in self._widgets:
            kind = event.type()
            if kind in (QEvent.ScreenChangeInternal, QEvent.DevicePixelRatioChange):
                self._events[watched, kind] = None
                return True
        return False

    def cancel(self):
        self._timer.stop()
        QApplication.instance().removeEventFilter(self)
        self._events = {}
        self._widgets.clear()

    def flush(self):
        started = time.perf_counter()
        events = self._events
        self.cancel()
        # Native QWindow handling has already updated screens and geometry.
        # Keep the first-seen order and deliver each widget/type pair once.
        for widget, kind in events:
            if isValid(widget):
                QApplication.sendEvent(widget, QEvent(kind))
        elapsed = (time.perf_counter() - started) * 1000
        if elapsed >= 200:
            print(f'[显示切换] 手动跨屏重放 {len(events)} 项耗时 {elapsed:.1f} ms',
                  file=sys.stderr, flush=True)
