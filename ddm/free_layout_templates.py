"""Turn layout presets into editable groups without saving room identities."""
from dataclasses import replace

from PySide6.QtCore import QRect, QSize

from . import layouts, resize_layout, room_presets, snap_grid
from .free_layout import MIN_EDGE, SIZE, Pane, new_numbers, primary_video


def preset_shape(base, ratios):
    """Preserve legacy divider edits, but leave content choices to the wall."""
    width, height = (900, 1600) if layouts.is_portrait_layout(base) else (SIZE, SIZE)
    area = QRect(0, 0, width, height)
    if size := layouts.snap_grid_size(base):
        grid = ratios.get('grid', layouts.even_cells(size, size))
        cells = snap_grid.geometry(size, grid, area, 0)
    else:
        weights = room_presets.partition_weights(base, ratios or room_presets.default_layout_ratios(base))
        cells, _ = resize_layout.geometry(
            room_presets.partition(base), area, 0, lambda _: QSize(MIN_EDGE, MIN_EDGE), weights,
            lambda node, rect: room_presets.partition_defaults(base, node, rect, 0))
    return [Pane('画面', index + 1, (round(r.x() * SIZE / width), round(r.y() * SIZE / height),
                                    round((r.x() + r.width()) * SIZE / width),
                                    round((r.y() + r.height()) * SIZE / height)))
            for index, r in cells.items()]


def _order(panes, occupied=None):
    main = primary_video(panes)
    return sorted(range(len(panes)), key=lambda i: (
        occupied is not None and panes[i].kind == '画面' and panes[i].number not in occupied,
        i != main, panes[i].box[1], panes[i].box[0]))


def _fit(box, area, lock):
    left, top, right, bottom = area
    x, y, r, b = tuple(origin + round(value * extent / SIZE)
                       for value, origin, extent in zip(box, (left, top)*2, (right-left, bottom-top)*2))
    if lock and lock.ratio_locked:
        l0, t0, r0, b0 = lock.box
        scale = min((r-x) / (r0-l0), (b-y) / (b0-t0))
        r, b = x + round((r0-l0) * scale), y + round((b0-t0) * scale)
    return x, y, r, b


def arrange(panes, selected, shape, area, *, typed=False, occupied=None):
    """Keep stable pane numbers so surviving video widgets never change rooms."""
    source = [p for i, p in enumerate(panes) if i in selected]
    available = [source[i] for i in _order(source, occupied)]
    fresh = new_numbers(panes, shape)
    last_group = max((p.group for p in panes), default=0)
    saved_groups = sorted({p.group for p in shape if typed and p.group})
    groups = {g: last_group + i for i, g in enumerate(saved_groups, 1)}
    default_group = last_group + 1 if len(shape) > 1 and not groups else 0
    placed = []
    bindings = {}
    for index in _order(shape):
        slot = shape[index]
        old = next((p for p in available if not typed or p.kind == slot.kind), None)
        if old:
            available.remove(old)
        number = old.number if old else fresh[slot.kind, slot.number]
        pane = slot if typed or not old else old
        box = _fit(slot.box, area, old if old and old.ratio_locked else pane)
        placed.append(replace(pane, box=box, number=number, group=groups.get(slot.group, default_group),
                              locked=pane.locked or bool(old and old.locked),
                              ratio_locked=pane.ratio_locked or bool(old and old.ratio_locked)))
        if typed and slot.kind == '画面':
            bindings[slot.number] = number
    if typed:
        placed = [replace(p, source=bindings.get(p.source, 0)) if p.kind == '弹幕' else p for p in placed]
    result = [p for i, p in enumerate(panes) if i not in selected] + placed
    videos = {p.number for p in result if p.kind == '画面'}
    return [replace(p, source=0) if p.source and p.source not in videos else p for p in result]
