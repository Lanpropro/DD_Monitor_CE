"""Own the room panels and share one account-scoped medal list across the wall."""
from PySide6.QtCore import QObject
from shiboken6 import isValid

from . import bili
from .room_medals import RoomMedals


def _bili_room(room):
    return (room.get('platform', 'bilibili') == 'bilibili'
            and str(room.get('room_id') or '').isdigit())


class RoomInfoController(QObject):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.audience = self.panel = None
        self._account = bili._LOGIN_REVISION
        self.medals = RoomMedals(host)
        self.medals.changed.connect(self._refresh_tiles)
        host.sidebar.items_control.bind_room_info(self)
        for tile in host.wall.tiles:
            self.bind(tile)
        host.wall.tileCreated.connect(self.bind)

    def bind(self, tile):
        rail = tile.info_rail
        rail.audienceRequested.connect(lambda: self.toggle_audience(rail.status, tile.room))
        rail.medalRequested.connect(lambda: self.toggle_medal(rail.medal, tile.room))
        tile.roomChanged.connect(lambda: self._room_changed(tile))
        self._update(tile)

    def load_medals(self, *, refresh=False):
        if not bili.SESSION_DATA or self.host._closing:
            return
        if (any(_bili_room(tile.room) for tile in self.host.wall.tiles)
                or any(_bili_room(room) for room in self.host.sidebar.rooms())):
            self.medals.ensure(refresh=refresh)

    def sync_account(self):
        if self._account != bili._LOGIN_REVISION:
            self._account = bili._LOGIN_REVISION
            self._hide(self.panel)
            self._hide(self.audience)
            if bili.SESSION_DATA:
                self.load_medals()
            else:
                self.medals.ensure()
            self._refresh_tiles()

    def _refresh_tiles(self):
        if not self.host._closing:
            for tile in self.host.wall.tiles:
                self._update(tile)

    def _update(self, tile):
        room = tile.room
        item = self.medals.lookup(room['room_id'], room.get('uid')) if _bili_room(room) else {}
        if tile.info_rail.medal.set_medal(item):
            tile.info_rail.relayout()

    def _room_changed(self, tile):
        rail = tile.info_rail
        if self._at(self.audience, rail.status):
            self.audience.hide()
        self._update(tile)
        if self._at(self.panel, rail.medal):
            if _bili_room(tile.room):
                self.panel.open_at(rail.medal, tile.room)
            else:
                self.panel.hide()

    @staticmethod
    def _at(popup, anchor):
        return popup is not None and isValid(popup) and popup.isVisible() and popup._anchor is anchor

    @staticmethod
    def _hide(popup):
        if popup is not None and isValid(popup):
            popup.hide()

    def toggle_audience(self, anchor, room):
        if not _bili_room(room) or self.host._closing:
            return
        self._hide(self.panel)
        if self._at(self.audience, anchor):
            self.audience.hide()
            return
        if self.audience is None or not isValid(self.audience):
            from .bili_interaction.audience_popup import AudiencePopup
            self.audience = AudiencePopup(self.host)
        self.audience.open_at(anchor, room)

    def toggle_medal(self, anchor, room):
        if not _bili_room(room) or self.host._closing:
            return
        self._hide(self.audience)
        if self._at(self.panel, anchor):
            self.panel.hide()
            return
        if self.panel is None or not isValid(self.panel):
            from .medal_panel import MedalPanel
            self.panel = MedalPanel(self.host, self.medals)
        self.panel.open_at(anchor, room)

    def shutdown(self):
        for popup in (self.audience, self.panel):
            if popup is not None and isValid(popup):
                popup.shutdown()
        self.medals.shutdown()
