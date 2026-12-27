"""Annual review artwork shared by the notification and reading window."""
import re

from PySide6.QtCore import QEvent, QPointF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget


_POPPER = b"""<svg xmlns="http://www.w3.org/2000/svg" width="28" height="28" viewBox="0 0 28 28">
<path fill="#ffcb4f" d="M2 24.8 6.7 10l11.2 11.1-14.5 5q-2 .6-1.4-1.3"/>
<path fill="#ff688c" d="m5.7 13.3 2.5 11.1 3.2-1.1-2.7-11.9ZM3 21.6l1.1 4.3 2.2-.7-2-7.7Z"/>
<ellipse fill="#662069" stroke="#ffdf7b" stroke-width="1.5" cx="12.2" cy="15.8" rx="7.8" ry="2.4" transform="rotate(45 12.2 15.8)"/>
<g fill="none" stroke-width="1.9" stroke-linecap="round">
<path stroke="#fff29b" d="M12 12q3-6-1-7"/><path stroke="#85ffed" d="M16 16q5-5 9 0"/>
<path stroke="#ff9eb9" d="M15.5 11c1-4 6-1 5-5s2-4 4-4"/>
<path stroke="#fff" d="m5 4 1 2m16 14 2 1M17 3l-.5 1"/>
</g><path fill="#ffe57e" d="M24 7l1 2 2 1-2 1-1 2-1-2-2-1 2-1Z"/>
</svg>"""


def style_announcement_button(button, key, *, closing=False):
    if isinstance(key, tuple) and len(key) == 2 and key[0] == 'official-announcement':
        key = key[1]
    if not isinstance(key, str) or not re.fullmatch(r"annual-[0-9]{4}", key):
        return
    pixmap = QPixmap(84, 84)
    pixmap.fill(Qt.transparent)
    with QPainter(pixmap) as painter:
        QSvgRenderer(_POPPER).render(painter)
    button.setIcon(QIcon(pixmap))
    button.setIconSize(QSize(22, 22))
    if closing:
        button.setText("谢谢陪伴，明年见！")
        _Confetti(button)


class _Confetti(QWidget):
    """Decorate the margins without replacing the themed button surface."""
    def __init__(self, button):
        super().__init__(button)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setGeometry(button.rect())
        button.installEventFilter(self)

    def eventFilter(self, button, event):
        if event.type() == QEvent.Resize:
            self.setGeometry(button.rect())
        return False

    def paintEvent(self, event):
        button = self.parentWidget()
        if self.width() - button.fontMetrics().horizontalAdvance(button.text()) < 270:
            return
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            for side in (1, -1):
                painter.save()
                inset = self.width() * .035
                painter.translate(inset if side == 1 else self.width() - inset, self.height() / 2)
                painter.scale(side, side)
                for x, y, dx, dy, color in (
                        (21, -5, 2, 4, "#ffdb76"), (34, 7, 4, -2, "#76ebdf"),
                        (51, -9, 0, 1, "#ffc7da"), (64, 3, 3, 3, "#ffd77f"),
                        (85, -6, 4, -2, "#ffc3f4"), (105, 8, 1, -2, "#8ee6f2")):
                    painter.setPen(QPen(QColor(color), 2.5, Qt.SolidLine, Qt.RoundCap))
                    painter.drawLine(QPointF(x, y), QPointF(x + dx, y + dy))
                painter.restore()
