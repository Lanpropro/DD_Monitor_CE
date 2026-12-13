"""Snap a live gesture in the same board coordinates as FreePage.resized."""
from PySide6.QtCore import QPointF

from .free_layout import SIZE, grid_marks, moved
from .free_layout_canvas import snap_offset


def snap_drag(canvas, page, cell, edges, delta, area, portrait, proportional, bypass):
    pane = page.panes[cell]
    board = page.board(area, portrait, page.aspect) if page.fitted else area
    matches = [None, None]
    if (bypass or not (canvas.snap or canvas.snap_grid) or delta.isNull()
            or board.isEmpty() or not pane.can_drag(edges)):
        canvas.guides.show_matches(matches)
        return delta

    pixels = (board.width() / SIZE, board.height() / SIZE)
    change = [round(delta.x() / pixels[0]), round(delta.y() / pixels[1])]
    moving = edges == 'move'
    gesture = '' if moving else ''.join(edge[0] for edge in edges)
    corner = len(gesture) == 2 and (proportional or pane.ratio_locked)
    if corner:
        # Use the longer side to recover the projected scale. A narrow side can
        # still round to the same coordinate after a sizeable vertical drag.
        projected = moved(page.panes, cell, gesture, *change, proportional=True)[cell].box
        w, h = pane.box[2] - pane.box[0], pane.box[3] - pane.box[1]
        vector = (-w if 'l' in gesture else w, -h if 't' in gesture else h)
        growth = max(projected[2]-projected[0], projected[3]-projected[1]) / max(w, h) - 1
        span = max(w * pixels[0], h * pixels[1])
    corrections = []
    for axis, scale in enumerate(pixels):
        near, far = 'lt'[axis], 'rb'[axis]
        if not moving and near not in gesture and far not in gesture:
            continue
        a, b = pane.box[axis::2]
        start = near in gesture
        values = (a, b, (a+b)//2) if moving else (a if start else b,)
        targets = set(grid_marks(canvas.grid_spec[axis])) if canvas.snap_grid else set()
        if canvas.snap:
            targets.update((0, SIZE // 2, SIZE))
            for i, peer in enumerate(page.panes):
                if i == cell:
                    continue
                low, high = peer.box[axis::2]
                targets.update((low, (low+high)//2, high))
                if not moving:
                    # Equal width/height even when the opposite edges are offset.
                    mark = b - (high-low) if start else a + (high-low)
                    if 0 <= mark <= SIZE:
                        targets.add(mark)
        if not targets:
            continue
        offset = change[axis]
        if corner:
            offset = growth * vector[axis]
            scale = span / abs(vector[axis])
        held = canvas.guides.matches[axis]
        adjusted, match = snap_offset(values, offset, targets, 5 / scale, held)
        if match:
            matches[axis] = match
            change[axis] = adjusted
            corrections.append((match != held, abs(adjusted-offset)*scale, axis))

    if corner and corrections:
        # One degree of freedom: keep a held guide, then the nearest match.
        axis = min(corrections)[2]
        change[1-axis] = round(change[axis] * vector[1-axis] / vector[axis])
    canvas.guides.show_matches(matches)
    if not corrections:
        return delta
    # Preserve fractional pixels on boards smaller than 1000 logical pixels.
    return QPointF(change[0] * pixels[0], change[1] * pixels[1])


def retain_matches(canvas, box):
    """Discard guides superseded by a collision, a wall edge or the aspect lock."""
    matches = list(canvas.guides.matches)
    for axis, match in enumerate(matches):
        if match is not None and box is not None:
            a, b = box[axis::2]
            if match[1] in (a, b, (a+b)//2):
                continue
        matches[axis] = None
    canvas.guides.show_matches(matches)
