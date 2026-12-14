"""Resolve live free-wall resizes in canvas units, independently of the playback widgets."""
from dataclasses import dataclass, replace

from .free_layout import MIN_EDGE, SIZE, bounds, moved, problem, translated


def intersects(a, b):
    return a[0] < b[2] and a[1] < b[3] and b[0] < a[2] and b[1] < a[3]


def shared_side(panes, cell, edge):
    pane = panes[cell]
    side = 'ltrb'.index(edge[0])
    cross = 1 - side % 2
    a, b = pane.box[cross::2]
    return not pane.overlay and any(
        not p.overlay and p.box[(side + 2) % 4] == pane.box[side] and
        p.box[cross] < b and a < p.box[cross + 2] for p in panes)


def _last_fit(propose, dx, dy, fallback):
    """Keep the last valid rectangle when a gesture runs into a locked pane or a wall."""
    target = propose(dx, dy)
    if target is not None:
        return target
    steps = max(abs(dx), abs(dy))
    low, high = 1, steps - 1
    while low <= high:
        mid = (low + high) // 2
        candidate = propose(round(dx * mid / steps), round(dy * mid / steps))
        if candidate is None:
            high = mid - 1
        else:
            fallback = candidate
            low = mid + 1
    return fallback


def _yield_to(pane, source, target, other, panes):
    """Push only the direct neighbour along the collision axis, then trim at the next obstacle."""
    if pane.locked:
        return None
    best = None
    for side in range(4):
        far = (side + 2) % 4
        direction = 1 if side < 2 else -1
        overlap = direction * (target[far] - pane.box[side])
        if overlap <= 0 or direction * (source[far] - panes[other].box[side]) > 0:
            continue
        origin, end = pane.box[side], pane.box[far]
        length = (end - origin) * direction
        cross = 1 - side % 2
        top, bottom = pane.box[cross::2]
        limit = SIZE if direction > 0 else 0
        for i, obstacle in enumerate(panes):
            if i == other or obstacle.overlay:
                continue
            near = obstacle.box[side]
            if (direction * (near - end) >= 0 and direction * (limit - near) > 0
                    and top < obstacle.box[cross+2] and bottom > obstacle.box[cross]):
                limit = near
        available = direction * (limit - target[far])
        size = min(length, available)
        if size < MIN_EDGE:
            continue
        box = list(pane.box)
        box[side], box[far] = target[far], target[far] + direction * size
        if pane.ratio_locked and size < length:
            height = round((bottom - top) * size / length)
            if height < MIN_EDGE:
                continue
            box[cross] = (top + bottom - height) // 2
            box[cross+2] = box[cross] + height
        score = (length - size, overlap, tuple(box))
        if best is None or score < best:
            best = score
    return replace(pane, box=best[2]) if best else None


def _group_adjust(panes, group, gesture, dx, dy, proportional):
    if gesture == 'move':
        result = translated(panes, group, dx, dy)
    else:
        result = list(panes)
        group_box = bounds([panes[i] for i in group])
        outline = replace(panes[min(group)], box=group_box, locked=False,
                          ratio_locked=any(panes[i].ratio_locked for i in group))
        target = moved([outline], 0, gesture, dx, dy, proportional)[0].box

        def scale(value, axis):
            start, end = group_box[axis::2]
            low, high = target[axis::2]
            return low + round((value - start) * (high - low) / (end - start))

        for i in group:
            box = tuple(scale(value, j % 2) for j, value in enumerate(panes[i].box))
            if not panes[i].allows_box(box):
                return None
            result[i] = replace(panes[i], box=box)
    return None if problem(result) else tuple(result)


def restore_vacated(panes, cell, history):
    """A moved owner can leave behind a gap without a second resize gesture."""
    result, remaining = list(panes), {}
    for i, (before, after) in history.items():
        if i == cell or i >= len(panes) or after != panes[i]:
            continue
        result[i] = before
        if problem(result):
            result[i] = after
            remaining[i] = before, after
    return tuple(result), remaining


def adjust(panes, cell, gesture, dx, dy, proportional=False, *, history=None, group=()):
    """A shared side moves its seam; a corner changes just one pane and yields locally."""
    if group:
        def transform(x, y):
            return _group_adjust(panes, group, gesture, x, y, proportional)
        return _last_fit(transform, dx, dy, panes), {}
    # Drop undo anchors invalidated by a manual edit, content change or preset switch.
    origins = {i: before for i, (before, after) in (history or {}).items()
               if i != cell and i < len(panes) and after == panes[i]}
    pane = panes[cell]

    def resize(x, y):
        if len(gesture) == 1 and not origins and not pane.ratio_locked and not proportional:
            candidate = moved(panes, cell, gesture, x, y, proportional)
            if not problem(candidate):
                return tuple(candidate), {}
        items = list(panes)
        items[cell] = moved([pane], 0, gesture, x, y, proportional)[0]
        target = items[cell].box
        if not (0 <= target[0] < target[2] <= SIZE and 0 <= target[1] < target[3] <= SIZE):
            return None
        history = {}
        for i, peer in enumerate(panes):
            if i == cell or peer.overlay or pane.overlay:
                continue
            original = origins.get(i, peer)
            if intersects(target, original.box):
                yielded = _yield_to(original, pane.box, target, i, items)
                if yielded is None:
                    return None
                history[i] = original, yielded
                items[i] = yielded
            elif i in origins:
                items[i] = original
                if any(j != i and not p.overlay and intersects(original.box, p.box)
                       for j, p in enumerate(items)):
                    items[i] = peer
                    history[i] = original, peer
        if not problem(items):
            return tuple(items), history
    return _last_fit(resize, dx, dy, (panes, history or {}))


@dataclass(frozen=True)
class Zoom:
    box: tuple
    covered: frozenset
    signature: tuple


def projected(panes, layers):
    return tuple(replace(p, box=layers[i].box) if i in layers else p for i, p in enumerate(panes))


def zoomed(panes, layers, cell, gesture, dx, dy, keep_ratio=True, proportional=False, *, contact=None):
    """Return the permanent contact layout and a non-persistent whole-pane cover."""
    owner = panes[cell]
    existing = layers.get(cell)
    if owner.overlay:
        return panes, existing
    start = replace(owner, box=existing.box) if existing else owner
    moving = replace(start, ratio_locked=start.ratio_locked and keep_ratio)

    def limit(x, y):
        target = moved([moving], 0, gesture, x, y, proportional)[0]
        l, t, r, b = target.box
        if l >= 0 and t >= 0 and r <= SIZE and b <= SIZE and min(r-l, b-t) >= MIN_EDGE:
            return target

    target = _last_fit(limit, dx, dy, moving)

    def fit(x, y):
        result = list(panes)
        result[cell] = moved([owner], 0, gesture, x, y, proportional)[0]
        return tuple(result) if not problem(result) else None

    home = contact or (panes if existing else _last_fit(fit, dx, dy, panes))
    covered = frozenset(i for i, p in enumerate(panes)
                        if i != cell and not p.overlay and intersects(target.box, p.box))
    if not covered:
        return home, None
    # Touching a peer in a regular row/column snaps to the shared grid. An irregular
    # neighbour must actually fit inside the dragged rectangle before it disappears.
    for i in covered:
        peer = panes[i].box
        if all(a <= b for a, b in zip(target.box[:2], peer[:2])) and all(
                a >= b for a, b in zip(target.box[2:], peer[2:])):
            continue
        for axis in (0, 1):
            near, far = home[cell].box[axis::2]
            if peer[axis+2] <= near or peer[axis] >= far:
                cross = 1 - axis
                low, high = home[cell].box[cross::2]
                if abs(peer[cross+2] - peer[cross] - (high - low)) > 1:
                    return home, existing
    box = bounds([target, home[cell], *(panes[i] for i in covered)])
    # Do not grow an untouched edge or fill a partial third pane to complete an irregular shape.
    if (any(box[j] != home[cell].box[j] for j, side in enumerate('ltrb') if side not in gesture
            and (not existing or existing.box[j] != box[j]))
            or (keep_ratio and not owner.allows_box(box))
            or any(i != cell and intersects(box, layer.box) for i, layer in layers.items())
            or any(i != cell and not p.overlay and i not in covered and intersects(box, p.box)
                   for i, p in enumerate(panes))):
        return home, existing
    signature = tuple((i, home[i]) for i in sorted(covered | {cell}))
    return home, Zoom(box, covered, signature)
