"""Additional wall-room subscriptions and source marks for a single chat pane."""
from html import escape

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QListWidget,
    QListWidgetItem, QVBoxLayout,
)

from . import images, theme
from .avatar_widgets import circular_pixmap


class PaneChatMix:
    def __init__(self, panel):
        self.panel = panel
        self.selected = ()
        self.active = ()
        self.show_avatar = True
        self.color_names = True
        self.rooms = {}
        self.faces = {}
        self.cached_faces = {}

    def extras(self, choices, primary_id):
        self.selected = tuple(room_id for room_id in self.selected if room_id in choices)
        self.active = tuple(room_id for room_id in self.selected if room_id != primary_id)
        return self.active

    def face(self, room_id, sidebar_faces):
        face = sidebar_faces.get(room_id)
        if face is not None and not face.isNull():
            return face
        if room_id not in self.cached_faces:
            self.cached_faces[room_id] = images.load_room_avatar(room_id)
        return self.cached_faces[room_id]

    def refresh(self, rooms, sidebar_faces):
        # Keep cached portraits for the active sources only.
        self.cached_faces = {room_id: face for room_id, face in self.cached_faces.items()
                             if room_id in rooms}
        faces = {room_id: self.face(room_id, sidebar_faces) for room_id in rooms} if self.show_avatar else {}
        if rooms != self.rooms or faces != self.faces:
            self.rooms, self.faces = rooms, faces
            for key in tuple(self.panel._images):
                if key.startswith('chat-source:'):
                    del self.panel._images[key]
            if self.panel._blocks:
                self.panel._render_all()

    def format_name(self, room_id, default_color, size):
        if room_id not in self.rooms:
            return '', default_color
        name, index = self.rooms[room_id]
        color = QColor.fromHsv((204 + 137 * index) % 360, 190 if theme.is_light() else 150,
                               136 if theme.is_light() else 255).name()
        prefix = ''
        if self.show_avatar:
            face = self.faces.get(room_id)
            if face is None:
                prefix = f'<span title="{escape(name, quote=True)}">〔{escape(name[:8])}〕</span>&#160;'
            else:
                dpr = self.panel.body.viewport().devicePixelRatioF()
                key = f'chat-source:{face.cacheKey()}:{size}:{dpr}'
                if key not in self.panel._images:
                    portrait = circular_pixmap(face, round(size * dpr))
                    portrait.setDevicePixelRatio(dpr)
                    self.panel._images[key] = portrait
                self.panel._register_image(key, self.panel._images[key])
                prefix = (f'<img src="{key}" width="{size}" height="{size}" '
                          f'alt="{escape(name, quote=True)}" style="vertical-align:middle">&#160;')
        return prefix, color if self.color_names else default_color


class PaneChatMixDialog(QDialog):
    def __init__(self, parent, rooms, primary_id, mix, faces):
        super().__init__(parent)
        self.setWindowTitle('混合弹幕来源')
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(360, 340)
        layout = QVBoxLayout(self)
        hint = QLabel('勾选要接收弹幕的直播间。只勾选一路可切回单路。'
                      '发送弹幕、礼物和 SC，以及 SC 抽屉，都使用主房间。', wordWrap=True)
        hint.setObjectName('SettingsHint')
        layout.addWidget(hint)
        self.rooms = QListWidget(self)
        self.rooms.setAccessibleName('直播间来源')
        self.rooms.setIconSize(QSize(22, 22))
        for room_id, name in rooms.items():
            primary = room_id == primary_id
            item = QListWidgetItem(name, self.rooms)
            item.setData(Qt.UserRole, room_id)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if primary or room_id in mix.selected else Qt.Unchecked)
            if (face := faces.get(room_id)) is not None:
                item.setIcon(QIcon(circular_pixmap(face, 22)))
        layout.addWidget(self.rooms)
        self.primary = QComboBox(self)
        self.primary.setAccessibleName('主房间')
        form = QFormLayout()
        form.addRow('主房间', self.primary)
        layout.addLayout(form)
        self.show_avatar = QCheckBox('在发言者昵称前显示主播头像')
        self.show_avatar.setChecked(mix.show_avatar)
        layout.addWidget(self.show_avatar)
        self.color_names = QCheckBox('按直播间为发言者昵称着色')
        self.color_names.setChecked(mix.color_names)
        layout.addWidget(self.color_names)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.apply_button = buttons.button(QDialogButtonBox.Ok)
        self.apply_button.setText('应用')
        buttons.button(QDialogButtonBox.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh_primary(rooms, primary_id)
        self.rooms.itemChanged.connect(lambda _: self.refresh_primary(rooms, self.primary.currentData()))

    def refresh_primary(self, rooms, room_id):
        self.primary.clear()
        for selected in self.selected_rooms():
            self.primary.addItem(rooms[selected], selected)
        self.primary.setCurrentIndex(max(0, self.primary.findData(room_id)))
        self.apply_button.setEnabled(self.primary.count() > 0)

    def selected_rooms(self):
        return tuple(item.data(Qt.UserRole) for row in range(self.rooms.count())
                     if (item := self.rooms.item(row)).checkState() == Qt.Checked)
