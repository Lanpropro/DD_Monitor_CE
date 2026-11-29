"""Editable preview in the same color palette as the displayed SC card."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QSizePolicy, QVBoxLayout, QWidget

from ddm.super_chat_avatar import SuperChatAvatar
from ddm.super_chat_layout import readable_text_color
from ddm.super_chat_model import format_price, super_chat_palette
from ddm.super_chat_widgets import SuperChatAvatarView


class SuperChatDraftPreview(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.header = QFrame(self)
        self.header.setObjectName('SCDraftHeader')
        header = QHBoxLayout(self.header)
        header.setContentsMargins(12, 9, 12, 9)
        header.setSpacing(9)
        self.avatar_image = SuperChatAvatar(self)
        self.avatar = SuperChatAvatarView(self.header)
        self.avatar.setFixedSize(32, 32)
        self.avatar_image.changed.connect(self.avatar.update)
        self.name = QLabel('B 站账号', textFormat=Qt.PlainText)
        self.price = QLabel(textFormat=Qt.PlainText)
        header.addWidget(self.avatar)
        header.addWidget(self.name, 1)
        header.addWidget(self.price)
        layout.addWidget(self.header)

        self.body = QFrame(self)
        self.body.setObjectName('SCDraftBody')
        body = QVBoxLayout(self.body)
        body.setContentsMargins(10, 6, 10, 8)
        body.setSpacing(0)
        self.editor = QPlainTextEdit()
        self.editor.setFrameShape(QFrame.NoFrame)
        self.editor.setPlaceholderText('输入要发送的醒目留言')
        self.editor.setAccessibleName('醒目留言内容')
        self.editor.setTabChangesFocus(True)
        self.editor.setFixedHeight(56)
        self.editor.viewport().setAutoFillBackground(False)
        body.addWidget(self.editor)
        self.length = QLabel(alignment=Qt.AlignRight)
        self.length.setAccessibleName('醒目留言字数')
        body.addWidget(self.length)
        layout.addWidget(self.body, 1)
        self._tier_price = -1
        self.show_tier(None)

    def set_profile(self, name, avatar_url):
        self.name.setText(name or 'B 站账号')
        self.name.setToolTip(name)
        self.avatar_image.set_url(avatar_url)
        self.avatar.update()

    def show_tier(self, tier, battery_amount=None):
        price = tier.price if tier else 0
        display = f'{battery_amount} 电池' if battery_amount is not None else format_price(price) if tier else ''
        if (price, display) == self._tier_price:
            return
        self._tier_price = (price, display)
        self.price.setText(display)
        if tier:
            palette = super_chat_palette(price)
            header, body = palette['background_color'], palette['background_bottom_color']
            header_ink, body_ink = readable_text_color(header).name(), readable_text_color(body).name()
        else:
            header, body = 'palette(alternate-base)', 'palette(base)'
            header_ink = body_ink = 'palette(window-text)'
        self.header.setStyleSheet(f'#SCDraftHeader {{background: {header}; border-top-left-radius: 10px;'
                                  'border-top-right-radius: 10px}')
        self.name.setStyleSheet(f'background: transparent; color: {header_ink}; font-weight: 600')
        self.price.setStyleSheet(f'background: transparent; color: {header_ink}; font-weight: 700')
        self.body.setStyleSheet(f'#SCDraftBody {{background: {body}; border-bottom-left-radius: 10px;'
                                'border-bottom-right-radius: 10px}')
        self.editor.setStyleSheet(f'background: transparent; color: {body_ink}; border: 0; padding: 0;')
        self.length.setStyleSheet(f'background: transparent; color: {body_ink}; font-weight: 600; font-size: 12px')
