"""Follow search filters the existing room list in place."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QLineEdit

from . import theme


class SearchField(QLineEdit):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAccessibleName('关注搜索框')
        self.setProperty('roomSearch', True)
        self.setFixedHeight(34)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            pen = QPen(theme.qcolor(theme.ACCENT if self.hasFocus() else theme.TEXT2), 1.6)
            pen.setCapStyle(Qt.RoundCap)
            painter.setPen(pen)
            painter.drawEllipse(QRectF(13, 11, 10, 10))
            painter.drawLine(22, 20, 26, 24)


class RoomSearch(SearchField):
    def __init__(self, parent):
        super().__init__(parent)
        from .sidebar_navigation import NavigationButton
        self.clear_button = NavigationButton('清空搜索', 'close', self)
        self.clear_button.setFixedSize(24, 24)
        self.clear_button.setFocusPolicy(Qt.NoFocus)
        self.clear_button.clicked.connect(self.clear)
        self.clear_button.hide()
        self.textChanged.connect(self._update_clear)

    def _update_clear(self, text):
        self.clear_button.setVisible(bool(text))
        self.setTextMargins(0, 0, 24 if text else 0, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.clear_button.move(self.width() - 30, (self.height() - 24) // 2)
