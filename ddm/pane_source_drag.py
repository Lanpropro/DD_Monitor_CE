"""Copy a chat source across wall panes and floating chat panels with one drag."""
from PySide6.QtCore import QEvent, QObject, QRectF, QTimer, Qt
from PySide6.QtGui import QCursor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import isValid

from . import theme
from .corner_geometry import continuous_path
from .sidebar_hit_test import widget_at


class SourceChangeMark(QWidget):
    def __init__(self, panel, text):
        super().__init__(panel)
        self.text = text
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setGeometry(panel.rect())
        panel.installEventFilter(self)
        self.show()
        self.raise_()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Resize:
            self.setGeometry(watched.rect())
        return False

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        accent = theme.qcolor(theme.ACCENT)
        painter.setPen(QPen(accent, 2))
        painter.drawPath(continuous_path(QRectF(self.rect()).adjusted(2, 2, -2, -2), 8))
        badge_width = min(self.width() - 16, self.fontMetrics().horizontalAdvance(self.text) + 16)
        badge = QRectF(self.width() - 8 - badge_width, 38, badge_width, 24)
        painter.setBrush(theme.qcolor(theme.BG))
        painter.drawRoundedRect(badge, 6, 6)
        painter.setPen(theme.qcolor(theme.TEXT1))
        painter.drawText(badge, Qt.AlignCenter, self.text)


class PaneSourceDrag(QObject):
    def __init__(self, controller):
        super().__init__(controller.wall)
        self.controller = controller
        self.anchor = None
        self.dragging = False
        self.marks = {}
        self.clear_timer = QTimer(self, singleShot=True, interval=1100)
        self.clear_timer.timeout.connect(self._clear_marks)

    def arm(self, panel, anchor, point):
        if self.anchor is not None:
            self._finish()
        self.anchor = anchor
        self.owner = anchor.window()
        self.origin = panel
        self.start = self.last_point = point
        self.layout_id = self.controller.wall.layout_id
        self.source = self.controller.target(panel) or -1
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, watched, event):
        if self.anchor is None:
            return False
        kind = event.type()
        if kind == QEvent.MouseMove:
            if not event.buttons() & Qt.LeftButton or self.controller.wall.layout_id != self.layout_id:
                self._finish()
                return False
            point = event.globalPosition().toPoint()
            if not self.dragging:
                if (point - self.start).manhattanLength() < QApplication.startDragDistance():
                    return False
                self.dragging = True
                self.clear_timer.stop()
                self._clear_marks()
                self.targets = []
                self.anchor.setDown(False)
                self.owner.grabMouse(QCursor(Qt.ClosedHandCursor))
            self._preview_marks(self._sweep_to(point) is not None)
            return True
        if kind == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            dragged = self.dragging
            point = event.globalPosition().toPoint()
            confirmed = dragged and self._confirm_at(point)
            self._finish(confirmed=confirmed)
            return dragged
        if self.dragging and kind in (QEvent.ShortcutOverride, QEvent.KeyPress) and event.key() == Qt.Key_Escape:
            if kind == QEvent.KeyPress:
                self._finish()
            event.accept()
            return True
        if (kind == QEvent.ApplicationDeactivate
                or watched is self.owner and kind in (QEvent.Hide, QEvent.Close, QEvent.WindowDeactivate,
                                                       QEvent.UngrabMouse)
                or not self.dragging and watched is self.anchor and kind in (QEvent.Hide, QEvent.UngrabMouse)):
            self._finish()
        return False

    def _sweep_to(self, point):
        start, self.last_point = self.last_point, point
        delta = point - start
        # Coalesced mouse moves can span a whole pane. Check the path between events.
        steps = max(1, (max(abs(delta.x()), abs(delta.y())) + 23) // 24)
        target = None
        for step in range(1, steps + 1):
            if not self.dragging:
                return None
            target = self._panel_at(start + delta * (step / steps))
            if target is self.origin:
                self.targets.clear()
            elif target is not None:
                if target in self.targets:
                    del self.targets[self.targets.index(target) + 1:]
                else:
                    self.targets.append(target)
        return target if target is not self.origin else None

    def _preview_marks(self, show):
        for panel, mark in self.marks.items():
            if (not show or panel not in self.targets) and isValid(mark):
                mark.hide()
        if not show:
            return
        text = '待清空所属' if self.source == -1 else '待切换主播'
        for panel in self.targets:
            if not isValid(panel) or not panel.isVisible():
                continue
            mark = self.marks.get(panel)
            if mark is None:
                self.marks[panel] = SourceChangeMark(panel, text)
            elif mark.isHidden():
                mark.show()
                mark.raise_()

    def _panel_at(self, point):
        rendered = set(self.controller.rendered())
        panel = widget_at(point)
        while panel is not None and panel not in rendered:
            panel = panel.parentWidget()
        return panel if panel is not None and panel.isVisible() else None

    def _confirm_at(self, point):
        panes = self.controller
        if (panes.wall.layout_id != self.layout_id or not isValid(self.origin) or not self.origin.isVisible()
                or (panes.target(self.origin) or -1) != self.source or self._sweep_to(point) is None):
            return False
        visible = {panel for panel in panes.rendered() if panel.isVisible()}
        changed_cells, changed_floats = panes.commit_source_drag(
            self.origin, visible.intersection(self.targets), self.source)
        self._clear_marks()
        visible = {panel for panel in panes.rendered() if panel.isVisible()}
        marked = {panes.panels[leader] for leader, cells in panes.groups.items()
                  if changed_cells.intersection(cells)}
        for panel in visible & (marked | changed_floats):
            text = '已清空所属' if panes.target(panel) is None else '已切换主播'
            self.marks[panel] = SourceChangeMark(panel, text)
        return True

    def _clear_marks(self):
        for mark in self.marks.values():
            if isValid(mark):
                mark.hide()
                mark.deleteLater()
        self.marks.clear()

    def _finish(self, *, confirmed=False):
        QApplication.instance().removeEventFilter(self)
        anchor, self.anchor = self.anchor, None
        if self.dragging and isValid(anchor):
            anchor.setDown(False)
        if self.dragging and QWidget.mouseGrabber() is self.owner:
            self.owner.releaseMouse()
        if self.dragging:
            if confirmed and self.marks:
                self.clear_timer.start()
            else:
                self._clear_marks()
            self.targets.clear()
        self.dragging = False
        self.origin = self.owner = None
