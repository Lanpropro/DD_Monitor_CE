"""Additional wall-room subscriptions and source marks for a single chat pane."""
from html import escape

from PySide6.QtGui import QColor

from . import images, theme
from .avatar_widgets import circular_pixmap


class PaneChatMix:
    def __init__(self, panel):
        self.panel = panel
        self.selected = ()
        self.active = ()
        self.send_room_id = ''
        self.show_avatar = True
        self.color_names = True
        self.rooms = {}
        self.faces = {}
        self.cached_faces = {}

    def apply_settings(self, settings):
        self.show_avatar = settings.get('danmaku_mix_show_avatar', True) is True
        self.color_names = settings.get('danmaku_mix_color_names', True) is True

    def retain_available(self, choices):
        self.selected = tuple(room_id for room_id in self.selected if room_id in choices)

    def extras(self, choices, primary_id):
        self.retain_available(choices)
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
        faces = {room_id: self.face(room_id, sidebar_faces) for room_id in rooms}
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
