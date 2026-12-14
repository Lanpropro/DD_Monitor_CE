"""Geometry and disk format for the independent free-layout editor."""
from dataclasses import asdict, dataclass, replace
import json
from math import ceil, isfinite

SIZE = 1000
MIN_EDGE = 24
DIRECTIONS = ('横屏', '竖屏')
DEFAULT_GRID = (12, 8)
GRID_PRESETS = (DEFAULT_GRID, (2, 2), (3, 3), (4, 4))
MAX_GRID_DIVISIONS = 32


def grid_spec(value):
    if (isinstance(value, (list, tuple)) and len(value) == 2
            and all(type(n) is int and 1 <= n <= MAX_GRID_DIVISIONS for n in value)):
        return tuple(value)
    return DEFAULT_GRID


def grid_marks(divisions):
    return tuple(round(i * SIZE / divisions) for i in range(1, divisions))


@dataclass(frozen=True)
class Pane:
    kind: str
    number: int
    box: tuple  # left, top, right, bottom in thousandths of the wall
    source: int = 0
    overlay: bool = False
    group: int = 0
    locked: bool = False
    ratio_locked: bool = False
    follow_main: bool = False

    @property
    def label(self):
        return f'{self.kind} {self.number:02}'

    def can_drag(self, edges):
        if edges == 'move':
            return not self.locked
        return bool(edges) and (not self.locked or all(edge[0] in 'rb' for edge in edges))

    def allows_box(self, box):
        if self.locked and self.box[:2] != box[:2]:
            return False
        if not self.ratio_locked:
            return True
        x, y, r, b = self.box
        width, height = r - x, b - y
        # The shorter scaled edge is rounded to the nearest canvas unit.
        error = abs((box[2] - box[0]) * height - (box[3] - box[1]) * width)
        return 2 * error <= max(width, height)

    def state(self):
        data = asdict(self)
        if not self.locked:
            data.pop('locked')
        if not self.ratio_locked:
            data.pop('ratio_locked')
        if not self.follow_main:
            data.pop('follow_main')
        return data


def primary_video(panes):
    """Return the original index of the unique largest video, never break ties by slot number."""
    sizes = [(i, p.box[2] - p.box[0], p.box[3] - p.box[1])
             for i, p in enumerate(panes) if p.kind == '画面']
    if sizes:
        winner, width, height = max(sizes, key=lambda item: item[1] * item[2])
        # Thirds and similar equal partitions differ by one canvas unit after rounding.
        if all(i == winner or w * h < (width - 1) * (height - 1) for i, w, h in sizes):
            return winner


def visual_order(panes, occupied=None):
    """Prefer an unambiguous main video, then read rows without using hidden slot IDs."""
    main = primary_video(panes)
    return sorted(range(len(panes)), key=lambda i: (
        occupied is not None and panes[i].kind == '画面' and panes[i].number not in occupied,
        i != main, panes[i].box[1], panes[i].box[0]))


def blank():
    return {direction: [] for direction in DIRECTIONS}


def demo():
    return {
        '横屏': [Pane('画面', 1, (0, 0, 630, 1000)),
               Pane('画面', 2, (630, 0, 1000, 340)),
               Pane('画面', 3, (630, 340, 1000, 680)),
               Pane('弹幕', 1, (630, 680, 1000, 1000), 1)],
        '竖屏': [Pane('画面', 1, (0, 0, 1000, 450)),
               Pane('画面', 2, (0, 450, 500, 680)),
               Pane('画面', 3, (500, 450, 1000, 680)),
               Pane('弹幕', 1, (0, 680, 1000, 1000), 1)],
    }


def problem(panes, *, draft=False):
    videos = {p.number for p in panes if p.kind == '画面'}
    if len(videos) > 16 and not draft:
        return '每版最多可放置 16 个画面格'
    if len({(p.kind, p.number) for p in panes}) != len(panes):
        return '格子编号重复'
    for i, p in enumerate(panes):
        x, y, r, b = p.box
        if (p.kind not in ('画面', '弹幕') or type(p.number) is not int or p.number < 1
                or type(p.source) is not int or type(p.overlay) is not bool
                or type(p.group) is not int or p.group < 0 or type(p.locked) is not bool
                or type(p.ratio_locked) is not bool or type(p.follow_main) is not bool
                or any(type(v) is not int for v in p.box)):
            return '格子数据无效'
        if p.kind == '画面' and (p.source or p.overlay or p.follow_main) or p.source and p.source not in videos:
            return '弹幕来源无效'
        if not (0 <= x < r <= SIZE and 0 <= y < b <= SIZE):
            return '格子超出了画布'
        if min(r - x, b - y) < MIN_EDGE:
            return '格子太小，请拉大一些'
        if draft:
            continue
        for other in panes[:i]:
            if other.kind != p.kind and (other.overlay or p.overlay):
                continue
            l2, t2, r2, b2 = other.box
            if max(x, l2) < min(r, r2) and max(y, t2) < min(b, b2):
                return '此处已有格子，请换个位置或调整大小'
    return ''


def _nearest_box(origin, size, obstacles, area, point=None):
    """Find the closest free origin, optionally keeping the cursor inside the box."""
    x, y = origin
    w, h = size
    left, top, right, bottom = 0, 0, SIZE - w, SIZE - h
    if point is not None:
        px, py = point
        left, top = max(left, px - w), max(top, py - h)
        right, bottom = min(right, px), min(bottom, py)
    # A closest horizontal position either keeps x or touches a blocking edge.
    starts = {max(left, min(x, right))}
    for l, _, r, _ in obstacles:
        starts.update((l - w, r))
    best = None
    for start in starts:
        if not left <= start <= right:
            continue
        # Sweep the occupied vertical spans and project y into each gap.
        spans = sorted((t, b) for l, t, r, b in obstacles if start < r and start + w > l)
        low = top
        for t, b in [*spans, (SIZE, SIZE)]:
            high = min(bottom, t - h)
            if low <= high:
                row = max(low, min(y, high))
                distance = ((start - x) * area[0]) ** 2 + ((row - y) * area[1]) ** 2
                candidate = (distance, start, row)
                if best is None or candidate < best:
                    best = candidate
            low = max(low, b)
            if low > bottom:
                break
    if best is not None:
        _, x, y = best
        return x, y, x + w, y + h


def obstacles(panes, index):
    pane = panes[index]
    return [p.box for i, p in enumerate(panes) if i != index and
            (p.kind == pane.kind or not (p.overlay or pane.overlay))]


def nearest_box(panes, index, area):
    """Move one pane to a legal landing without resizing it or its neighbors."""
    x, y, r, b = panes[index].box
    return _nearest_box((x, y), (r - x, b - y), obstacles(panes, index), area)


def room_box(panes, point, aspect, area):
    """Preserve the default drop size when possible, then fit the gap under the cursor."""
    ratio = (aspect or 16/9) / (area[0] / area[1])
    obstacles = [p.box for p in panes if not p.overlay]
    low, high = MIN_EDGE, 320
    length = high
    best = None
    while low <= high:
        w, h = round(length * min(1, ratio)), round(length * min(1, 1 / ratio))
        origin = (point[0] - w // 2, point[1] - h // 2)
        if min(w, h) < MIN_EDGE:
            low = length + 1
        elif box := _nearest_box(origin, (w, h), obstacles, area, point):
            best = box
            low = length + 1
        else:
            high = length - 1
        length = (low + high) // 2
    return best


def remove(panes, index):
    deleted = panes[index]
    return [replace(p, source=0) if deleted.kind == '画面' and p.source == deleted.number else p
            for i, p in enumerate(panes) if i != index]


def convert_video_to_chat(panes, video_number, chat_number):
    return [replace(p, kind='弹幕', number=chat_number)
            if p.kind == '画面' and p.number == video_number
            else replace(p, source=0) if p.source == video_number else p for p in panes]


def members(panes, indices):
    groups = {panes[i].group for i in indices if panes[i].group}
    return set(indices) | {i for i, p in enumerate(panes) if p.group in groups}


def bounds(panes):
    return (min(p.box[0] for p in panes), min(p.box[1] for p in panes),
            max(p.box[2] for p in panes), max(p.box[3] for p in panes))


def translated(panes, indices, dx, dy):
    if any(panes[i].locked for i in indices):
        return list(panes)
    return _offset(panes, indices, dx, dy)


def _offset(panes, indices, dx, dy):
    left, top, right, bottom = bounds([panes[i] for i in indices])
    dx = max(-left, min(dx, SIZE - right))
    dy = max(-top, min(dy, SIZE - bottom))
    return [replace(p, box=(p.box[0]+dx, p.box[1]+dy, p.box[2]+dx, p.box[3]+dy))
            if i in indices else p for i, p in enumerate(panes)]


def new_numbers(panes, incoming):
    numbers = {}
    for kind in ('画面', '弹幕'):
        last = max((p.number for p in panes if p.kind == kind), default=0)
        for p in incoming:
            if p.kind == kind:
                last += 1
                numbers[kind, p.number] = last
    return numbers


def duplicate(panes, indices, gap):
    """Place a selected copy below the originals. Overlaps can be resolved before saving."""
    selected = [panes[i] for i in sorted(indices)]
    return paste_panes(panes, selected, gap, keep_sources=True)


def paste_panes(panes, selected, gap, *, keep_sources):
    numbers = new_numbers(panes, selected)
    sources = {p.number for p in panes if p.kind == '画面'} if keep_sources else set()
    last_group = max((p.group for p in panes), default=0)
    groups = {g: last_group + i for i, g in enumerate(sorted({p.group for p in selected if p.group}), 1)}
    copies = [replace(p, number=numbers[p.kind, p.number], group=groups.get(p.group, 0),
                      source=numbers.get(('画面', p.source), p.source if p.source in sources else 0))
              for p in selected]
    _, top, _, bottom = bounds(copies)
    return [*panes, *_offset(copies, range(len(copies)), 0, bottom-top+gap)]


def insert_style(panes, style, x, y):
    """Stamp one new group; only chat sources inside the saved selection travel with it."""
    group = max((p.group for p in panes), default=0) + 1
    numbers = new_numbers(panes, style)
    left, top, _, _ = bounds(style)
    stamped = [replace(p, group=group, number=numbers[p.kind, p.number],
                       source=numbers.get(('画面', p.source), 0)) for p in style]
    return [*panes, *_offset(stamped, range(len(stamped)), x-left, y-top)]


def encode_style(name, panes, aspect):
    return json.dumps({'version': 1, 'name': name, 'aspect': aspect,
                       'panes': [p.state() for p in insert_style([], panes, 0, 0)]}, ensure_ascii=False)


def read_style(raw):
    data = json.loads(raw)
    if 'pages' in data:
        name, pages = decode(raw)
        return name, pages['横屏'], None
    aspect = data['aspect']
    if (data['version'] != 1 or not isinstance(data['name'], str) or not data['name'].strip()
            or type(aspect) not in (int, float) or not isfinite(aspect) or aspect <= 0):
        raise ValueError('无法识别组合样式')
    return data['name'], decode_panes(data['panes']), aspect


def fit_style(panes, original_aspect, target_aspect):
    """Keep the group's physical proportions when stamping onto a differently shaped wall."""
    if original_aspect is None or original_aspect == target_aspect:
        return panes
    ratio = original_aspect / target_aspect
    sx, sy = min(1., ratio), min(1., 1 / ratio)
    shortest = min(min((p.box[2]-p.box[0])*sx, (p.box[3]-p.box[1])*sy) for p in panes)
    scale = max(1., MIN_EDGE / shortest)
    return [replace(p, box=tuple(round(v * factor * scale) for v, factor in zip(p.box, (sx, sy)*2)))
            for p in panes]


def _scaled_box(box, edges, dx, dy, obstacles, *, fixed_origin):
    """Scale one pane within the board and its stationary neighbors."""
    x, y, r, b = box
    w, h = r - x, b - y
    hx = -1 if 'l' in edges else 1 if 'r' in edges else 0
    hy = -1 if 't' in edges else 1 if 'b' in edges else 0
    # Project the drag onto the resize direction for continuous scaling even
    # when the horizontal and vertical components point in opposite directions.
    vx, vy = hx * w, hy * h
    factor = 1 + (vx * dx + vy * dy) / (vx * vx + vy * vy)
    # Use the dragged axis first. Only a side handle can use spare room on
    # the perpendicular axis; a corner always keeps its opposite corner fixed.
    axis = 0 if hx else 1
    cross = 1 - axis
    directions = (hx, hy)
    start, end = box[axis::2]
    cross_start, cross_end = box[cross::2]
    span = max(w, h)

    def fit(length):
        extent = round((end - start) * length / span)
        cross_extent = round((cross_end - cross_start) * length / span)
        near = start if directions[axis] > 0 else end - extent
        far = near + extent
        if near < 0 or far > SIZE:
            return None
        low, high = 0, SIZE
        if length > span:
            for other in obstacles:
                if far <= other[axis] or near >= other[axis + 2]:
                    continue
                if other[cross + 2] <= cross_start:
                    low = max(low, other[cross + 2])
                elif other[cross] >= cross_end:
                    high = min(high, other[cross])
                else:
                    return None
        if directions[cross] > 0 or fixed_origin:
            origin = cross_start
        elif directions[cross] < 0:
            origin = cross_end - cross_extent
        else:
            centered = round((cross_start + cross_end - cross_extent) / 2)
            origin = max(low, min(centered, high - cross_extent))
        if origin < low or origin + cross_extent > high:
            return None
        if axis == 0:
            return near, origin, far, origin + cross_extent
        return origin, near, origin + cross_extent, far

    requested = min(SIZE, max(ceil(MIN_EDGE * span / min(w, h)), round(span * factor)))
    if target := fit(requested):
        return target
    # Larger boxes need at least as much clearance. Find the last fitting
    # size in integer canvas units so a fast drag also stops at first contact.
    low, high = span + 1, requested - 1
    best = box
    while low <= high:
        middle = (low + high) // 2
        if target := fit(middle):
            best = target
            low = middle + 1
        else:
            high = middle - 1
    return best


def moved(panes, index, edges, dx, dy, proportional=False):
    """Move one pane, resize it proportionally, or drag a connected seam."""
    original = panes[index]
    if not original.can_drag(edges):
        return list(panes)
    boxes = [list(p.box) for p in panes]
    x, y, r, b = original.box
    if edges == 'move':
        dx = max(-x, min(dx, SIZE - r))
        dy = max(-y, min(dy, SIZE - b))
        boxes[index] = [x + dx, y + dy, r + dx, b + dy]
    elif proportional or original.ratio_locked:
        boxes[index] = _scaled_box(original.box, edges, dx, dy, obstacles(panes, index),
                                   fixed_origin=original.locked)
    else:
        target = [v + (dy if i % 2 else dx) if e in edges else v
                  for i, (v, e) in enumerate(zip(original.box, 'ltrb'))]
        for axis, value in enumerate(target):
            if value == original.box[axis]:
                continue
            along = (axis + 1) % 2
            level = original.box[axis]
            seam = {(index, axis)}
            if not original.overlay:
                pending = list(seam)
                while pending:
                    i, side = pending.pop()
                    opposite = (side + 2) % 4
                    low, high = panes[i].box[along::2]
                    for j, p in enumerate(panes):
                        key = (j, opposite)
                        a, z = p.box[along::2]
                        if (key not in seam and not p.overlay and not p.locked and not p.ratio_locked
                                and p.box[opposite] == level and max(low, a) < min(high, z)):
                            seam.add(key)
                            pending.append(key)
            for j, side in seam:
                boxes[j][side] = value
    return [replace(p, box=tuple(box)) for p, box in zip(panes, boxes)]


def layout_aspect(value):
    if type(value) not in (float, int):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if value > 0 and isfinite(value) else None


def collapsed_slots(original, edited):
    """Reuse the expanded slots even if a redrawn draft has new local numbers."""
    originals = sorted(original, key=lambda p: (p.kind, p.number))
    draft = sorted(edited, key=lambda p: (p.kind, p.number))
    if [p.kind for p in originals] != [p.kind for p in draft]:
        return None
    slots = {(p.kind, p.number): base for p, base in zip(draft, originals)}
    result = []
    for p in edited:
        base = slots[p.kind, p.number]
        result.append(replace(p, number=base.number, source=base.source, overlay=base.overlay,
                              locked=base.locked, ratio_locked=base.ratio_locked, follow_main=base.follow_main))
    return result


@dataclass(frozen=True)
class CollapsedLayout:
    aspect: float
    boxes: tuple

    @classmethod
    def from_panes(cls, aspect, panes):
        return cls(aspect, tuple(sorted((p.kind, p.number, p.box) for p in panes)))

    @classmethod
    def read(cls, data, panes):
        if not isinstance(data, dict) or not (aspect := layout_aspect(data.get('aspect'))):
            return None
        try:
            boxes = tuple(sorted((kind, number, tuple(box)) for kind, number, box in data['boxes']))
            layout = cls(aspect, boxes)
            return layout if layout.apply(panes) is not None else None
        except (KeyError, TypeError, ValueError):
            return None

    def state(self):
        return dict(aspect=self.aspect, boxes=[(kind, number, list(box)) for kind, number, box in self.boxes])

    def apply(self, panes):
        boxes = {(kind, number): box for kind, number, box in self.boxes}
        if len(boxes) != len(self.boxes) or boxes.keys() != {(p.kind, p.number) for p in panes}:
            return None
        resolved = [replace(p, box=boxes[p.kind, p.number]) for p in panes]
        return None if problem(resolved) else resolved


def encode(name, pages, fitted=(), *, aspects=None, collapsed=None):
    data = {'version': 2, 'name': name, 'pages': {
        d: [p.state() for p in pages[d]] for d in DIRECTIONS}}
    if fitted:
        data['fitted'] = sorted(fitted)
    if aspects:
        data['aspects'] = aspects
    if collapsed:
        data['collapsed'] = {direction: layout.state() for direction, layout in collapsed.items()}
    return json.dumps(data, ensure_ascii=False)


def decode_panes(rows, *, draft=False):
    if not isinstance(rows, list):
        raise ValueError('格子数据无效')
    try:
        panes = [replace(Pane(**row), box=tuple(row['box'])) for row in rows]
        reason = problem(panes, draft=draft)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError('格子数据无效') from error
    if reason:
        raise ValueError(reason)
    return panes


def read_drawing(raw):
    data = json.loads(raw)
    if data['version'] not in (1, 2) or not isinstance(data['name'], str) or not data['name'].strip():
        raise ValueError('无法识别布局')
    pages = {d: decode_panes(data['pages'][d]) for d in DIRECTIONS}
    fitted = set(DIRECTIONS if data['version'] == 1 else data.get('fitted', ()))
    aspects, collapsed = {}, {}
    stored_aspects = data.get('aspects', {})
    stored_collapsed = data.get('collapsed', {})
    for direction in DIRECTIONS:
        if not pages[direction]:
            continue
        if isinstance(stored_aspects, dict) and (aspect := layout_aspect(stored_aspects.get(direction))):
            aspects[direction] = aspect
        if isinstance(stored_collapsed, dict) and (variant := CollapsedLayout.read(
                stored_collapsed.get(direction), pages[direction])):
            collapsed[direction] = variant
    return data['name'], pages, fitted.intersection(d for d in DIRECTIONS if pages[d]), aspects, collapsed


def read_design(raw):
    return read_drawing(raw)[:3]


def decode(raw):
    name, pages, _ = read_design(raw)
    return name, pages
