"""Arrange the existing free-layout cells in a larger wall viewport."""
from dataclasses import replace

from .free_layout import MIN_EDGE, SIZE, problem


def adapt_single_video(pane, expanded_aspect, target_aspect, board_aspect):
    """Keep the drawn footprint, including margins around a legacy fitted board."""
    sx = min(1., board_aspect / expanded_aspect)
    sy = min(1., expanded_aspect / board_aspect)
    left, top, right, bottom = pane.box
    old_width, old_height = (right-left)*sx, (bottom-top)*sy
    width = old_width * min(1., expanded_aspect / target_aspect)
    height = old_height * min(1., target_aspect / expanded_aspect)
    scale = max(1., MIN_EDGE / min(width, height))

    def interval(start, old_extent, extent):
        # Preserve edge and center anchors as the spare space changes.
        anchor = start / (SIZE - old_extent) if old_extent < SIZE else .5
        extent = min(SIZE, round(extent * scale))
        offset = round(anchor * (SIZE - extent))
        return offset, offset + extent

    left, right = interval((1-sx)*SIZE/2 + left*sx, old_width, width)
    top, bottom = interval((1-sy)*SIZE/2 + top*sy, old_height, height)
    return replace(pane, box=(left, top, right, bottom))


def _fit(boxes, area):
    left = min(box[0] for box in boxes.values())
    top = min(box[1] for box in boxes.values())
    width = max(box[2] for box in boxes.values()) - left
    height = max(box[3] for box in boxes.values()) - top
    x, y, w, h = area
    scale = min(w / width, h / height)
    dx = x + (w - width * scale) / 2
    dy = y + (h - height * scale) / 2
    return scale, {
        index: (dx + (l-left)*scale, dy + (t-top)*scale,
                dx + (r-left)*scale, dy + (b-top)*scale)
        for index, (l, t, r, b) in boxes.items()
    }


def _shelves(sizes, per_shelf, portrait):
    """Lay out contiguous rows or columns, retaining every original width and height."""
    along = 0 if not portrait else 1
    shelf_start = 0
    arranged = {}
    for start in range(0, len(sizes), per_shelf):
        shelf = sizes[start:start + per_shelf]
        depth = max(size[1-along] for _, size in shelf)
        cursor = 0
        for index, size in shelf:
            cross = shelf_start + (depth - size[1-along]) / 2
            x, y = (cursor, cross) if not portrait else (cross, cursor)
            arranged[index] = x, y, x + size[0], y + size[1]
            cursor += size[along]
        shelf_start += depth
    return arranged


def _chat_strip(indices, area, portrait):
    x, y, width, height = area
    # Partition the strip with shared edges. Long rows of chat channels wrap
    # before their lines become too narrow or their panes too short.
    columns = min(len(indices), max(1, int(width / 150))) if portrait else 1
    rows = (len(indices) + columns - 1) // columns
    return {
        index: (x + width * (i % columns) / columns, y + height * (i // columns) / rows,
                x + width * (i % columns + 1) / columns, y + height * (i // columns + 1) / rows)
        for i, index in enumerate(indices)
    }


def adapt_collapsed(panes, source_aspect, width, height, portrait):
    if not panes or width <= 0 or height <= 0:
        return tuple(panes)
    x_scale, y_scale = (1, 1/source_aspect) if source_aspect > 1 else (source_aspect, 1)
    raw = {i: (l*x_scale, t*y_scale, r*x_scale, b*y_scale)
           for i, (l, t, r, b) in enumerate(p.box for p in panes)}
    videos = {p.number: i for i, p in enumerate(panes) if p.kind == '画面'}
    overlay = {i: videos[p.source] for i, p in enumerate(panes) if p.overlay and p.source in videos}
    chats = [i for i, p in enumerate(panes) if p.kind == '弹幕' and i not in overlay]
    whole = (0, 0, width, height)
    _, original = _fit(raw, whole)
    video_area = chat_area = whole
    if videos and chats:
        if portrait:
            strip = min(height * .42, max(104, height * .26))
            video_area = (0, 0, width, height - strip)
            chat_area = (0, height - strip, width, strip)
        else:
            strip = min(width * .42, max(160, width * .24))
            video_area = (0, 0, width - strip, height)
            chat_area = (width - strip, 0, strip, height)
    placed = _chat_strip(chats, chat_area, portrait) if chats else {}
    if videos:
        video_boxes = {i: raw[i] for i in videos.values()}
        sizes = [(i, (r-l, b-t)) for i, (l, t, r, b) in video_boxes.items()]
        scale, rectangles = _fit(video_boxes, video_area)
        for vertical in (portrait, not portrait):
            for count in range(1, len(sizes) + 1):
                candidate, boxes = _fit(_shelves(sizes, count, vertical), video_area)
                if candidate > scale + 1e-6:
                    scale, rectangles = candidate, boxes
        placed.update(rectangles)
        for index, source in overlay.items():
            ox, oy, _, _ = raw[source]
            nx, ny, _, _ = placed[source]
            l, t, r, b = raw[index]
            placed[index] = (nx + (l-ox)*scale, ny + (t-oy)*scale,
                             nx + (r-ox)*scale, ny + (b-oy)*scale)

    def normalized(boxes):
        return tuple(replace(p, box=tuple(round(SIZE * max(0, min(1, value / limit)))
                                          for value, limit in zip(boxes[i], (width, height, width, height))))
                     for i, p in enumerate(panes))

    candidate = normalized(placed)
    # An overlay reaching outside its original video can cross another overlay
    # after reflow. The original composition still scales without overlaps.
    return normalized(original) if problem(candidate) else candidate
