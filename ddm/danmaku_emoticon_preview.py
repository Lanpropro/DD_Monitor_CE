"""Settings preview using the same document rendering as the chat pane."""
from math import ceil
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtGui import QPixmap
from .danmaku_widgets import DanmakuPanel


class DanmakuEmoticonPreview(DanmakuPanel):
    heightChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAccessibleName('弹幕栏预览')
        self.title.setText('弹幕栏预览')
        self.setAcceptDrops(False)
        self.unsetCursor()
        self.count.hide()
        self.body.messageClicked.disconnect(self._message_clicked)
        self.setFixedHeight(204)
        self.body.document().documentLayout().documentSizeChanged.connect(self._fit_document)
        sample = 'preview:bilibili-emoticon'
        default = 'preview:bilibili-default-emoji'
        assets = Path(__file__).with_name('assets')
        self._images[sample] = QPixmap(str(assets / 'bilibili-emoticon-preview.png'))
        self._images[default] = QPixmap(str(assets / 'bilibili-default-emoji-preview.png'))
        self.add_events((
            {'uname': 'Unicode Emoji', 'text': '晚上好！ 😀'},
            {'uname': '图片表情', 'text': '[贴贴]', 'emoticon': sample},
            {'uname': 'B 站默认表情', 'text': '[dog]', 'emoticons': {'[dog]': default}, 'bilibili_inline_emoji': True},
            {'uname': '小星', 'text': '大家好！',
             'medal': {'name': '星光', 'level': '32', 'color': '#388edb', 'bili_guard_level': 3}},
        ))

    def _fit_document(self, size):
        height = max(204, self.header.height() + ceil(size.height()))
        if height != self.minimumHeight():
            self.setFixedHeight(height)
            self.heightChanged.emit()
