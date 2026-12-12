"""Clip the provider's browser frame to its web document in a native Qt child."""
from math import ceil

from PySide6.QtCore import QEvent, QRect, Qt, QTimer
from PySide6.QtWidgets import QWidget


class EmbeddedLoginViewport(QWidget):
    def __init__(self, window, read_insets, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NativeWindow)
        self._read_insets = read_insets
        self._margins = (0, 0, 0, 0)
        self._container = QWidget.createWindowContainer(window, self)
        self._container.setFocusPolicy(Qt.StrongFocus)
        self.setFocusProxy(self._container)
        self._measure = QTimer(self)
        self._measure.setInterval(100)
        self._measure.timeout.connect(self._update_insets)
        self._measure.start()

    def _update_insets(self):
        margins = self._read_insets()
        if margins is not None:
            self._margins = margins
            self._fit()
            self._measure.stop()

    def _fit(self):
        dpi = self.devicePixelRatioF()
        left, top, right, bottom = (ceil(value / dpi) for value in self._margins)
        self._container.setGeometry(QRect(-left, -top, self.width() + left + right,
                                          self.height() + top + bottom))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()
        self._measure.start()

    def event(self, event):
        result = super().event(event)
        if event.type() == QEvent.DevicePixelRatioChange and hasattr(self, '_measure'):
            self._measure.start()
        return result
