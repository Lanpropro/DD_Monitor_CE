"""Checkable room card with an avatar or a cover preview."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton, QSizePolicy, QVBoxLayout

from . import theme
from .ui import Avatar, ElidedLabel
from .widget_support import rounded_pixmap


class RoomChoice(QPushButton):
    def __init__(self, room, name, index, pixmap, parent, *, platform_label='', preview=None):
        super().__init__(parent)
        self.preview_name = name
        self.setObjectName('PipRoomChoice')
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(80 if platform_label else 64)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setToolTip(' · '.join(part for part in (name, str(room['room_id']), platform_label) if part))
        self.setAccessibleName(self.toolTip())
        box = QVBoxLayout(self)
        box.setContentsMargins(5, 5, 5, 4)
        box.setSpacing(3)
        display = str(room.get('uname') or room['room_id'])
        self.preview = None
        if preview is None:
            self.avatar = Avatar(display, index, size=28, parent=self)
            self.avatar.set_pixmap_image(pixmap)
            box.addWidget(self.avatar, 0, Qt.AlignHCenter)
        else:
            self.setFixedWidth(172)
            self.setMinimumHeight(124)
            self.preview = QLabel(self, objectName='ReplayRoomPreview')
            self.preview.setFixedSize(160, 90)
            self.preview.setAlignment(Qt.AlignCenter)
            self.preview.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.preview.setStyleSheet('background: palette(window); border-radius: 7px;')
            box.addWidget(self.preview)
            self.set_preview(preview)
        label = ElidedLabel(display, self)
        label.setStyleSheet(f'color: {theme.TEXT1};')
        label.setAlignment(Qt.AlignCenter)
        label.setTextFormat(Qt.PlainText)
        label.setAttribute(Qt.WA_TransparentForMouseEvents)
        box.addWidget(label)
        if platform_label:
            from .room_artwork import platform_icon, room_platform

            platform = QLabel(self, objectName='RoomChoicePlatform')
            platform.setAlignment(Qt.AlignCenter)
            platform.setPixmap(platform_icon(room_platform(room)).pixmap(16, 16))
            platform.setAccessibleName(platform_label)
            platform.setAttribute(Qt.WA_TransparentForMouseEvents)
            box.addWidget(platform, 0, Qt.AlignHCenter)
        self.badge = QLabel('✓', self)
        self.badge.setObjectName('PipChoiceBadge')
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.badge.setFixedSize(16, 16)
        self.badge.hide()
        self.toggled.connect(self.badge.setVisible)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        inset, top = (24, 9) if self.preview is not None else (20, 4)
        self.badge.move(self.width() - inset, top)

    def set_preview(self, pixmap):
        if pixmap.isNull():
            self.preview.setText('暂无预览')
        else:
            scale = self.devicePixelRatioF()
            scaled = rounded_pixmap(pixmap, self.preview.size() * scale, round(7 * scale))
            scaled.setDevicePixelRatio(scale)
            self.preview.setPixmap(scaled)
