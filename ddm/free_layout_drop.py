"""Place a followed room in an empty part of the free wall outside the editor."""
from . import layouts
from .free_layout import SIZE, Pane, room_box
from .sidebar_drag import ROOM_MIME


def _target(wall, mime, point, area, portrait):
    page = wall.free_page
    host = wall.window()
    sidebar = getattr(host, 'sidebar', None)
    if (not mime.hasFormat(ROOM_MIME) or page.video_count >= 16
            or wall._border_interaction.drawing_active or wall.fullscreen_tile is not None
            or wall._fullscreen_layout_pending or wall.picture_in_picture_tiles is not None
            or sidebar is None or sidebar.collapsed or wall._sidebar_animating):
        return None
    board = page.board(area, portrait, page.aspect) if page.fitted else area
    if not board.contains(point) or any(rect.contains(point) for rect in wall.pane_danmaku.rectangles.values()):
        return None
    rid = bytes(mime.data(ROOM_MIME)).decode('utf-8', errors='replace')
    if not rid or host._tile_of(rid) is not None:
        return None
    room = next((room for room in sidebar.rooms() if str(room.get('room_id') or '') == rid), None)
    if room is None:
        return None
    cursor = (round((point.x() - board.x()) * SIZE / board.width()),
              round((point.y() - board.y()) * SIZE / board.height()))
    box = room_box(page.panes, cursor, None, board.size().toTuple())
    if box is None:
        return None
    number = max((p.number for p in page.panes if p.kind == '画面'), default=0) + 1
    candidate = page.with_panes([*page.panes, Pane('画面', number, box)])
    # The new video goes before the chat slots, even when the drawing has sparse IDs.
    return candidate, page.video_count, room


def handle_follow_drop(wall, event, *, commit=False):
    area = wall._corner_area()
    portrait = layouts.is_portrait_layout(wall.layout_id)
    target = _target(wall, event.mimeData(), event.position().toPoint(), area, portrait)
    if commit or target is None:
        wall.snap_grid.hide_drag_guide()
    if target is None:
        event.ignore()
        return
    page, slot, room = target
    if commit:
        wall.layout_control.commit_free_page(page)
        wall.window().room_placement.drop_room(wall.tiles[slot], str(room['room_id']), room=room)
    else:
        wall.snap_grid.present_drag_guide((), page.geometry(area, portrait)[slot])
    event.acceptProposedAction()
