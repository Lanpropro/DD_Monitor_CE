"""Slot-addressed floating chat actions for the local host pipe."""
import time

from PySide6.QtWidgets import QApplication

from .danmaku_sources import is_live_danmaku_source


def float_state(wall):
    panes = wall.pane_danmaku
    indexes = {tile: index for index, tile in enumerate(wall.tiles, 1)}
    floats = []
    for window in panes.floating_windows():
        slots = [indexes.get(panes.target(panel)) for panel in window.tabs.panels()]
        current = window.tabs.currentIndex()
        x, y, width, height = window.geometry().getRect()
        floats.append(dict(slots=slots, active_slot=slots[current] if current >= 0 else None,
                           x=x, y=y, width=width, height=height, pinned=window.pin.isChecked(),
                           visible=window.isVisible() and not window.isMinimized()))
    return dict(floats=floats)


def change_float(wall, request):
    started = time.perf_counter()
    action, slot = request['action'], request['slot']
    if type(slot) is not int or not 1 <= slot <= len(wall.tiles):
        raise ValueError('invalid-slot')
    tile = wall.tiles[slot - 1]
    panes = wall.pane_danmaku
    matches = [panel for panel in panes.floating if panes.target(panel) is tile]
    if len(matches) > 1:
        raise ValueError('ambiguous-float')
    if not matches:
        if action != 'danmaku_float_open':
            raise ValueError('float-not-found')
        if not tile.isVisible() or not is_live_danmaku_source(tile.room):
            raise ValueError('slot-unavailable')
        # Reuse the docked chat if present, otherwise create a standalone tab.
        panes.open_for_tile(tile)
    else:
        panel, = matches
        window = panes.floating[panel].window
        if panel not in window.tabs.panels() or not window.isVisible() or window.isMinimized():
            raise ValueError('float-unavailable')
        # Opening an existing tab is a no-op, including when another tab is active.
        if action == 'danmaku_float_return':
            panes.return_floating(panel)
        elif action == 'danmaku_float_move':
            x, y = request['x'], request['y']
            areas = (screen.availableGeometry() for screen in QApplication.screens())
            if (type(x) is not int or type(y) is not int
                    or not any(area.left() <= x <= area.right() - window.width() + 1
                               and area.top() <= y <= area.bottom() - window.height() + 1 for area in areas)):
                raise ValueError('invalid-position')
            window.move(x, y)
        elif action == 'danmaku_float_resize':
            width, height = request['width'], request['height']
            area = window.screen().availableGeometry()
            if (type(width) is not int or type(height) is not int
                    or not window.minimumWidth() <= width <= area.width()
                    or not window.minimumHeight() <= height <= area.height()):
                raise ValueError('invalid-size')
            window.resize(width, height)
    return dict(sync_ms=round((time.perf_counter() - started) * 1000, 3), **float_state(wall))
