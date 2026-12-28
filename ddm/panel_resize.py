"""Pointer geometry shared by frameless resizable panels."""
from PySide6.QtCore import QEvent, QObject, QRect, Qt
from shiboken6 import isValid


def resize_edges(widget, point):
    edges = Qt.Edge(0)
    if point.x() < 8:
        edges |= Qt.LeftEdge
    elif point.x() >= widget.width() - 8:
        edges |= Qt.RightEdge
    if point.y() < 8:
        edges |= Qt.TopEdge
    elif point.y() >= widget.height() - 8:
        edges |= Qt.BottomEdge
    return edges


def set_resize_cursor(widget, edges):
    if edges in (Qt.TopEdge | Qt.LeftEdge, Qt.BottomEdge | Qt.RightEdge):
        widget.setCursor(Qt.SizeFDiagCursor)
    elif edges in (Qt.TopEdge | Qt.RightEdge, Qt.BottomEdge | Qt.LeftEdge):
        widget.setCursor(Qt.SizeBDiagCursor)
    elif edges & (Qt.LeftEdge | Qt.RightEdge):
        widget.setCursor(Qt.SizeHorCursor)
    elif edges:
        widget.setCursor(Qt.SizeVerCursor)
    else:
        widget.unsetCursor()


class WindowResize(QObject):
    """Track the frame locally, including hover events propagated from children."""

    def __init__(self, window, *, chrome=False):
        super().__init__(window)
        self.chrome = chrome
        self.target = None
        window.setAttribute(Qt.WA_Hover)
        window.installEventFilter(self)

    def _clear(self):
        target, self.target = self.target, None
        if target is not None and isValid(target):
            if self.previous is None:
                target.unsetCursor()
            else:
                target.setCursor(self.previous)

    def eventFilter(self, window, event):
        kind = event.type()
        if kind in (QEvent.Leave, QEvent.Hide, QEvent.WindowStateChange, QEvent.ParentChange):
            self._clear()
            return False
        if kind not in (QEvent.HoverMove, QEvent.HoverEnter, QEvent.MouseButtonPress):
            return False
        if not window.isWindow() or window.isMaximized() or window.isFullScreen() or not window.windowHandle():
            return False
        point = event.position().toPoint()
        edges = resize_edges(window, point)
        if window.minimumWidth() == window.maximumWidth():
            edges &= ~(Qt.LeftEdge | Qt.RightEdge)
        if window.minimumHeight() == window.maximumHeight():
            edges &= ~(Qt.TopEdge | Qt.BottomEdge)
        if kind == QEvent.MouseButtonPress:
            # Ordinary chrome already intercepts presses on the whole child tree.
            return bool(not self.chrome and event.button() == Qt.LeftButton and edges
                        and window.windowHandle().startSystemResize(edges))

        child = window.childAt(point) if edges else None
        if not edges or (child is not None and not self.chrome):
            self._clear()
            return False
        target = child or window
        if self.target is not target or self.edges != edges:
            self._clear()
            self.target = target
            self.edges = edges
            self.previous = target.cursor() if target.testAttribute(Qt.WA_SetCursor) else None
            set_resize_cursor(target, edges)
        return False


def resized_rect(original, edges, delta, area, minimum):
    result = QRect(original)
    if edges & Qt.LeftEdge:
        result.setLeft(max(area.left(), min(original.left() + delta.x(), original.right() - minimum.width() + 1)))
    elif edges & Qt.RightEdge:
        result.setRight(min(area.right(), max(original.right() + delta.x(), original.left() + minimum.width() - 1)))
    if edges & Qt.TopEdge:
        result.setTop(max(area.top(), min(original.top() + delta.y(), original.bottom() - minimum.height() + 1)))
    elif edges & Qt.BottomEdge:
        result.setBottom(min(area.bottom(), max(original.bottom() + delta.y(), original.top() + minimum.height() - 1)))
    return result
