"""Drop a single external room link onto the main wall without changing the drag source."""
from urllib.parse import urlsplit

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl

from .room_input import bili_profile_uid, bili_room_id, extract_room_input, is_bili_short_url
from .sidebar_drag import ROOM_MIME
from .widget_support import DANMAKU_MIME, TILE_MIME


def _room_link(mime, plugins):
    try:
        if mime.hasUrls():
            urls = mime.urls()
            if len(urls) != 1 or not urls[0].isValid():
                return ''
            text = urls[0].toString(QUrl.FullyEncoded)
        else:
            text = extract_room_input(mime.text())
            if text.lower().startswith(('live.bilibili.com/', 'space.bilibili.com/')):
                text = 'https://' + text
        parts = urlsplit(text)
        if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username is not None:
            return ''
        if (bili_room_id(text) or bili_profile_uid(text) or is_bili_short_url(text)
                or plugins.platform_for(text) is not None):
            return text
    except ValueError:
        pass  # Malformed URL or more than one link in the selection.
    return ''


def recording(host, tile):
    session = host.recorder.sessions.get(tile)
    return bool(host._pending_capture.get(tile) or (session and session.recording))


class RoomLinkTarget:
    """A deferred lookup must never fall back to another free slot."""

    def __init__(self, wall, tile, unit):
        self.layout = wall.layout_id
        self.unit = unit
        self.tile = tile
        if tile is not None:
            self.index = wall.tiles.index(tile)
            self.original = tile.room
        # Only the latest drop at this position may act on a deferred result.
        # Keep tokens, not tiles or resolver callbacks, on the wall.
        self.slot = self.index if tile is not None else unit
        self.token = object()
        wall.link_requests[self.slot] = self.token

    def current(self, host):
        return host.wall.link_requests.get(self.slot) is self.token

    def resolve(self, host, link):
        from .bili import InfoResolver
        if host._closing or not self.current(host):
            return
        try:
            room_id = host._normalize_room_input(link)
        except ValueError as error:
            if self.current(host):
                host._show_notice(str(error))
            return
        if not self.current(host):
            return
        if not room_id or callable(getattr(host.plugins.platform_for(room_id), 'room_list', None)):
            host._show_notice('请拖入单个直播间链接')
            return

        def complete(success, message):
            if not success and not host._closing and self.current(host):
                host._show_notice(message)

        # A wall-only room has no sidebar entry. Reuse it for a direct swap.
        existing = host._tile_of(room_id)
        if existing is not None:
            error = host._on_room_added(dict(existing.room), target_tile=self)
            if error:
                complete(False, error)
            return
        host.room_placement.catalog.add_room_id(room_id, target_tile=self, resolver_type=InfoResolver,
                                                on_complete=complete)

    def place(self, host, room):
        wall = host.wall
        rid = str(room['room_id'])
        source = host._tile_of(rid)
        if ((source is not None and recording(host, source))
                or (self.tile is not None and recording(host, self.tile))):
            return '正在录制，未替换画面'
        unavailable = '画面位置已变化，请重新拖入'
        if wall.layout_id != self.layout or not wall.isVisible() or wall.picture_in_picture_tiles is not None:
            return unavailable
        if self.unit is not None:
            def assign(tile, room_id):
                host.room_placement.drop_room(tile, room_id, room=room)
            return '' if wall.snap_grid.place_room_in_unit(self.unit, rid, assign) else unavailable
        if (self.tile not in wall.visible_tiles() or wall.tiles.index(self.tile) != self.index
                or self.tile.room is not self.original):
            return unavailable
        if source is not self.tile:
            host.room_placement.drop_room(self.tile, rid, room=room)
        return ''


def handle_room_link(wall, event, *, tile=None, commit=False, link=''):
    if wall is None:
        return False
    host = wall.window()
    if (getattr(host, 'wall', None) is not wall or not hasattr(host, 'room_placement')
            or wall.picture_in_picture_tiles is not None or not event.possibleActions() & Qt.CopyAction):
        return False
    if tile is not None and (tile not in wall.tiles or tile.property('roomDropOnly') or recording(host, tile)):
        return False
    if not link:
        mime = event.mimeData()
        if (any(mime.hasFormat(kind) for kind in (ROOM_MIME, TILE_MIME, DANMAKU_MIME))
                or not (mime.hasUrls() or mime.hasText())):
            return False
        link = _room_link(mime, host.plugins)
        if not link:
            return False
    if tile is not None and not commit:
        # Snapshot only the URL. A browser may serve MIME data over synchronous OLE.
        tile._link_drag = link
    unit = None
    if tile is None:
        grid = wall.snap_grid
        unit = grid.vacant_unit_at(event.position().toPoint())
        if commit or unit is None:
            grid.hide_drag_guide()
        if unit is None:
            # Qt stops forwarding moves to the wall if the link enters over a margin.
            if event.type() == QEvent.DragEnter and grid.interactive():
                event.setDropAction(Qt.CopyAction)
                event.accept()
                return True
            event.ignore()
            return True
        if not commit:
            units = grid.drag_units()
            grid.present_drag_guide(units, units[wall._cells().index(unit)], action='move')
    event.setDropAction(Qt.CopyAction)
    event.accept()
    if commit:
        target = RoomLinkTarget(wall, tile, unit)
        # Return to the drag source before a platform can request verification.
        QTimer.singleShot(0, host, lambda: target.resolve(host, link))
    return True
