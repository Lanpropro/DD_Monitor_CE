"""Settings preview using the same document rendering as the chat pane."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from .danmaku_widgets import DanmakuPanel


def _sample_pixmap(official):
    side = 128
    pixmap = QPixmap(side, side)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    scale = side / 24
    painter.scale(scale, scale)
    painter.setPen(Qt.NoPen)
    if official:
        painter.setBrush(QColor('#d98952'))
        painter.drawRoundedRect(QRectF(1, 1, 8, 13), 3, 3)
        painter.drawRoundedRect(QRectF(15, 1, 8, 13), 3, 3)
        painter.setBrush(QColor('#ffc477'))
        painter.drawEllipse(QRectF(2, 4, 20, 19))
        painter.setBrush(QColor('#ffe6a5'))
        painter.drawEllipse(QRectF(6, 12, 12, 9))
    else:
        painter.setBrush(QColor('#ffd05a'))
        painter.drawEllipse(QRectF(1, 1, 22, 22))
    ink = QColor('#51321e')
    painter.setBrush(ink)
    for x in (8, 16):
        painter.drawEllipse(QPointF(x, 10), 1.35, 1.65)
    if official:
        painter.drawEllipse(QPointF(12, 14), 2, 1.35)
    painter.setBrush(Qt.NoBrush)
    pen = QPen(ink, 1.5)
    pen.setCapStyle(Qt.RoundCap)
    painter.setPen(pen)
    smile = QPainterPath(QPointF(8, 15.5))
    smile.quadTo(12, 21, 16, 15.5)
    painter.drawPath(smile)
    painter.end()
    return pixmap


class DanmakuEmoticonPreview(DanmakuPanel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAccessibleName('弹幕栏预览')
        self.title.setText('弹幕栏预览')
        self.setAcceptDrops(False)
        self.unsetCursor()
        self.font_controls.hide()
        self.count.hide()
        self.body.messageClicked.disconnect(self._message_clicked)
        self.setFixedHeight(192)
        emoji = 'preview:emoji'
        official = 'preview:official-emoticon'
        self._images.update({emoji: _sample_pixmap(False), official: _sample_pixmap(True)})
        self.add_events((
            {'uname': '观众甲', 'text': '晚上好！'},
            {'uname': '观众乙', 'text': '这个片段好看 [笑]', 'emoticons': {'[笑]': emoji}},
            {'uname': '观众丙', 'text': '[狗头]', 'emoticon': official, 'emoticon_unique': 'official_preview'},
        ))
