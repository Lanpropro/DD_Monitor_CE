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
                self.changed_cells = set()
                self.changed_floats = set()
                self.anchor.setDown(False)
                self.owner.grabMouse(QCursor(Qt.ClosedHandCursor))
            self._sweep_to(point)
            return True
        if kind == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            dragged = self.dragging
            if dragged and self.controller.wall.layout_id == self.layout_id:
                self._sweep_to(event.globalPosition().toPoint())
            self._finish()
            return dragged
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
        for step in range(1, steps + 1):
            if not self.dragging:
                break
            self._visit(start + delta * (step / steps))

    def _visit(self, point):
        panes = self.controller
        rendered = set(panes.rendered())
        panel = widget_at(point)
        while panel is not None and panel not in rendered:
            panel = panel.parentWidget()
        if panel is None or panel is self.origin or not panel.isVisible():
            return
        floating = panes.floating.get(panel)
        if floating is not None and (floating.cell is None or floating.released):
            if floating.source == self.source:
                return
            panes.choose_source(panel, self.source)
            if floating.source == self.source:
                self.changed_floats.add(panel)
        else:
            before = dict(panes.bindings())
            cell = panes.panel_cell(panel)
            if cell is None or all(before[index] == self.source for index in panes.cells_for(cell)):
                return
            panes.choose_source(panel, self.source)
            changed = {index for index, source in panes.bindings().items() if before.get(index) != source}
            self.changed_cells.update(changed)
            if changed and floating is not None:
                self.changed_floats.add(panel)
        self._show_marks()

    def _show_marks(self):
        panes = self.controller
        visible = {panel for panel in panes.rendered() if panel.isVisible()}
        marked = {panes.panels[leader] for leader, cells in panes.groups.items()
                  if self.changed_cells.intersection(cells)}
        marked = visible & (marked | self.changed_floats)
        for panel in self.marks.keys() - marked:
            mark = self.marks.pop(panel)
            if isValid(mark):
                mark.hide()
                mark.deleteLater()
        for panel in marked:
            text = '已清空所属' if panes.target(panel) is None else '已切换主播'
            mark = self.marks.get(panel)
            if mark is None:
                self.marks[panel] = SourceChangeMark(panel, text)
            elif mark.text != text:
                mark.text = text
                mark.update()

    def _clear_marks(self):
        for mark in self.marks.values():
            if isValid(mark):
                mark.hide()
                mark.deleteLater()
        self.marks.clear()

    def _finish(self):
        QApplication.instance().removeEventFilter(self)
        anchor, self.anchor = self.anchor, None
        if self.dragging and isValid(anchor):
            anchor.setDown(False)
        if self.dragging and QWidget.mouseGrabber() is self.owner:
            self.owner.releaseMouse()
        if self.dragging and self.marks:
            self.clear_timer.start()
        self.dragging = False
        self.origin = self.owner = None
