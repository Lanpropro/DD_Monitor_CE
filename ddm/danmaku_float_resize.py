"""Frame-paced resizing for the translucent Windows chat float."""
from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtWidgets import QWidget

from .panel_resize import resize_edges, resized_rect, set_resize_cursor


class FloatResize(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.press = None
        self.frame = QTimer(self, interval=16, singleShot=True, timerType=Qt.PreciseTimer)
        self.frame.timeout.connect(self.flush)
        window.installEventFilter(self)
        window.grip.installEventFilter(self)

    def eventFilter(self, watched, event):
        window = self.window
        kind = event.type()
        if self.press is None:
            if kind != QEvent.MouseButtonPress or event.button() != Qt.LeftButton:
                return False
            edges = (Qt.BottomEdge | Qt.RightEdge if watched is window.grip
                     else resize_edges(window, event.position().toPoint()))
            if not edges:
                return False
            self.point = event.globalPosition().toPoint()
            self.press = self.point, window.geometry(), edges
            set_resize_cursor(window, edges)
            window.grabMouse()
            window._suspend_drag_glass(True)
            return True
        if kind == QEvent.MouseMove:
            self.point = event.globalPosition().toPoint()
            if not self.frame.isActive():
                self.frame.start()
            return True
        if kind == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            self.point = event.globalPosition().toPoint()
            self.flush()
            self.finish()
            return True
        if kind in (QEvent.ShortcutOverride, QEvent.KeyPress) and event.key() == Qt.Key_Escape:
            if kind == QEvent.KeyPress:
                window.setGeometry(self.press[1])
                self.finish()
            event.accept()
            return True
        if watched is window and kind in (QEvent.UngrabMouse, QEvent.Hide, QEvent.WindowDeactivate):
            self.finish()
        return False

    def flush(self):
        start, original, edges = self.press
        window = self.window
        area = window.screen().virtualGeometry().united(original)
        rect = resized_rect(original, edges, self.point - start, area, window.minimumSize())
        if rect != window.geometry():
            window.setGeometry(rect)

    def finish(self):
        self.frame.stop()
        self.press = None
        if QWidget.mouseGrabber() is self.window:
            self.window.releaseMouse()
        self.window.unsetCursor()
        self.window._suspend_drag_glass(False)
