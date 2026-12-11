"""Plan moves of occupied rectangles in a small snap grid."""
from itertools import product

from .snap_grid import tiles_in


def bounds(rectangles):
    top = min(cell[0] for cell in rectangles)
    left = min(cell[1] for cell in rectangles)
    bottom = max(row + height for row, _, height, _ in rectangles)
    right = max(col + width for _, col, _, width in rectangles)
    return top, left, bottom - top, right - left


def contains(size, rect):
    row, col, height, width = rect
    return 0 <= row < row + height <= size and 0 <= col < col + width <= size


def translate(cells, members, source, target):
    dy, dx = target[0] - source[0], target[1] - source[1]
    return {index: (row + dy, col + dx, height, width)
            for index in members for row, col, height, width in (cells[index],)}


def apply(size, cells, changes, occupied):
    """Repartition vacant cells after applying all changed slots together."""
    reserved = set()
    for rect in changes.values():
        if rect is None:
            continue
        if not contains(size, rect) or reserved & tiles_in(rect):
            return None
        reserved.update(tiles_in(rect))
    result = list(cells)
    for index, rect in enumerate(cells):
        if index in changes:
            result[index] = changes[index]
        elif rect is not None and reserved & tiles_in(rect):
            if index in occupied:
                return None
            result[index] = None
    covered = set().union(*(tiles_in(rect) for rect in result if rect is not None))
    free = iter(sorted((index for index, rect in enumerate(result) if rect is None),
                       key=lambda index: index not in occupied))
    for row, col in sorted(set(product(range(size), repeat=2)) - covered):
        result[next(free)] = row, col, 1, 1
    return result


def swap_positions(source, other):
    """Reverse the order along a separating axis, retaining each block's size."""
    for axis in sorted(range(2), key=lambda i: -abs(2 * (source[i] - other[i]) + source[i + 2] - other[i + 2])):
        a, b = list((*other[:2], *source[2:])), list((*source[:2], *other[2:]))
        if source[axis] + source[axis + 2] <= other[axis]:
            a[axis] += other[axis + 2] - source[axis + 2]
        elif other[axis] + other[axis + 2] <= source[axis]:
            b[axis] += source[axis + 2] - other[axis + 2]
        else:
            continue
        yield tuple(a), tuple(b)


def small_tile_exchange_areas(source, target, small_tiles):
    """Match a filled incoming rectangle to the equal rectangle freed by a move."""
    if not small_tiles or any(rect[2:] != (1, 1) for rect in small_tiles):
        return None
    previous, next_tiles = tiles_in(source), tiles_in(target)
    vacated = previous - next_tiles
    if len(vacated) != len(small_tiles) or {rect[:2] for rect in small_tiles} != next_tiles - previous:
        return None
    incoming = bounds(small_tiles)
    destination = bounds([(*point, 1, 1) for point in vacated])
    if incoming[2:] == destination[2:] and len(vacated) == destination[2] * destination[3]:
        return incoming, destination
    return None


def avoid(size, source, target, obstacles, fixed):
    """Find a joint placement for the blocks directly obstructing the target."""
    dy, dx = target[0] - source[0], target[1] - source[1]
    blocked = set().union(tiles_in(target), *(tiles_in(rect) for rect in fixed))
    choices = []
    for row, col, height, width in obstacles:
        positions = []
        for y, x in product(range(size - height + 1), range(size - width + 1)):
            rect = y, x, height, width
            area = tiles_in(rect)
            if not area & blocked:
                distance = abs(y - row) + abs(x - col)
                direction = (y - row) * dy + (x - col) * dx
                positions.append((distance, -direction, rect, area))
        choices.append(sorted(positions))

    order = sorted(range(len(obstacles)), key=lambda index: len(choices[index]))
    best = None
    placed = [None] * len(obstacles)

    def search(depth, used, total, largest, against_drag):
        nonlocal best
        if best is not None and total > best[0]:
            return
        if depth == len(order):
            score = total, largest, against_drag, tuple(placed)
            if best is None or score < best:
                best = score
            return
        index = order[depth]
        for distance, direction, rect, area in choices[index]:
            if not area & used:
                placed[index] = rect
                search(depth + 1, used | area, total + distance, max(largest, distance), against_drag + direction)

    search(0, set(), 0, 0, 0)
    return best[-1] if best is not None else None


def resize_chat(size, cells, members, step, occupied):
    source = bounds([cells[index] for index in members])
    top, _, height, _ = source
    if step < 0 and height == 1:
        return None
    # Prefer the lower edge. Growth can fall back to the upper edge.
    for from_top in ((False, True) if step > 0 else (False,)):
        changes = {}
        for index in members:
            row, col, rows, width = cells[index]
            if (row == top if from_top else row + rows == top + height):
                changes[index] = (row - step * from_top, col, rows + step, width) if rows + step else None
        if (result := apply(size, cells, changes, occupied)) is not None:
            return result, {index for index in changes if changes[index] is None}
    return None
