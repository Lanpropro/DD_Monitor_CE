"""Logical cells and pixel placement for the editable grids."""
from dataclasses import dataclass
from itertools import product
from math import gcd, sqrt

from PySide6.QtCore import QRect, QRectF

from .layouts import even_cells


def internal_swap_area(rect):
    # Scale both axes by sqrt(1/2) to reserve half of the tile's area.
    margin = (1 - sqrt(0.5)) / 2
    x, y = rect.width() * margin, rect.height() * margin
    return QRectF(rect).adjusted(x, y, -x, -y)


def tiles_in(cell):
    row, col, height, width = cell
    return {(y, x) for y in range(row, row + height) for x in range(col, col + width)}


def validate(size, cells):
    if not isinstance(cells, (list, tuple)) or len(cells) != size * size:
        raise ValueError('网格布局无效')
    covered = set()
    result = []
    for cell in cells:
        if cell is None:
            result.append(None)
            continue
        if (not isinstance(cell, (list, tuple)) or len(cell) != 4
                or any(type(value) is not int for value in cell)):
            raise ValueError('网格位置无效')
        row, col, height, width = cell
        if not (0 <= row < row + height <= size and 0 <= col < col + width <= size):
            raise ValueError('网格位置越界')
        occupied = tiles_in(cell)
        if covered & occupied:
            raise ValueError('网格位置重叠')
        covered.update(occupied)
        result.append(tuple(cell))
    if len(covered) != size * size:
        raise ValueError('网格布局不完整')
    return result


def with_occupied(cells, occupied):
    """Use vacant positions when switching in with rooms from a different preset."""
    free = iter(i for i, cell in enumerate(cells) if cell is not None and i not in occupied)
    result = list(cells)
    for index in sorted(occupied):
        if result[index] is None:
            donor = next(free, None)
            if donor is None:
                break
            result[index], result[donor] = result[donor], None
    return result


def entry_cells(size, occupied, source, source_order):
    """Project source slots onto the target grid, then assign vacant units."""
    defaults = even_cells(size, size)
    cells = [None] * len(defaults)
    used = set()
    if source is not None:
        rows, columns, slots = source
        target_rows, target_columns = min(rows, size), min(columns, size)
        for index, source_slot in enumerate(source_order):
            if index not in occupied:
                continue
            row, column, height, width = slots[source_slot]
            top, bottom = (round(edge * target_rows / rows) for edge in (row, row + height))
            left, right = (round(edge * target_columns / columns) for edge in (column, column + width))
            if top < bottom and left < right:
                cells[index] = top, left, bottom - top, right - left
                used.update(tiles_in(cells[index]))
    vacant = [cell for cell in defaults if cell[:2] not in used]
    if len(vacant) < sum(cells[index] is None for index in occupied):
        # A larger source grid can leave some occupied slots without a projection.
        return entry_cells(size, occupied, None, ())
    indices = sorted((index for index, cell in enumerate(cells) if cell is None),
                     key=lambda index: index not in occupied)
    for index, cell in zip(indices, vacant):
        cells[index] = cell
    return cells


def portrait_cell(size, cell, rows):
    row, column = cell[:2]
    return min(row, size - rows), column, rows, 1


def resize_height(size, cell, step):
    row, col, height, width = cell
    rows = max(1, min(size, height + step))
    return min(row, size - rows), col, rows, width


def resize_targets(size, cell, step, *, anchor=None):
    row, col, height, width = cell
    units = gcd(height, width)
    span = units + step
    rows, columns = height // units * span, width // units * span
    if span <= 0 or max(rows, columns) > size:
        return
    if step <= 0:
        if anchor is not None:
            row = max(row, anchor[0] - rows + 1)
            col = max(col, anchor[1] - columns + 1)
        yield row, col, rows, columns
        return

    # Keep the current footprint inside the larger rectangle and move its top-left as little as possible.
    up = range(max(0, row + rows - size), min(row, rows - height) + 1)
    left = range(max(0, col + columns - size), min(col, columns - width) + 1)
    for dy, dx in sorted(product(up, left), key=lambda shift: (sum(shift), shift[1])):
        yield row - dy, col - dx, rows, columns


def resize(size, cells, index, step, occupied):
    for target in resize_targets(size, cells[index], step):
        result = place(size, cells, index, target, occupied)
        if result != cells:
            return result
    return cells


def place(size, cells, index, target, occupied):
    if target == cells[index]:
        return cells
    target_cells = tiles_in(target)
    hits = [i for i, cell in enumerate(cells) if i != index and cell and tiles_in(cell) & target_cells]
    if any(i in occupied for i in hits):
        return cells
    result = list(cells)
    result[index] = target
    for i in hits:
        result[i] = None
    covered = set().union(*(tiles_in(cell) for cell in result if cell))
    # Missing occupied slots can occur when switching from a fuller layout.
    # Give those rooms first use of newly uncovered positions.
    available = iter(sorted((i for i, cell in enumerate(result) if cell is None), key=lambda i: i not in occupied))
    for row, col, height, width in even_cells(size, size):
        if (row, col) not in covered:
            result[next(available)] = (row, col, height, width)
    return result


class ResizeSteps:
    """Remember the footprints a tile grew from during proportional wheel resizing."""
    def __init__(self):
        self._steps = {}

    def apply(self, size, cells, index, step, occupied, *, owner=None):
        current = cells[index]
        last_owner, last_cell, previous = self._steps.get(index, (None, None, ()))
        if last_owner != owner or last_cell != current:
            previous = ()

        if step == -1 and previous:
            result = place(size, cells, index, previous[-1], occupied)
            if result != cells:
                previous = previous[:-1]
        else:
            result = resize(size, cells, index, step, occupied)
            if result != cells:
                previous = (*previous, current) if step == 1 else ()

        if previous:
            self._steps[index] = owner, result[index], previous
        else:
            self._steps.pop(index, None)
        return result

    def retain(self, cells):
        self._steps = {index: entry for index, entry in self._steps.items() if cells[index] == entry[1]}


@dataclass
class AspectTracks:
    rows: set
    columns: set
    videos: set


def aspect_tracks(cells, occupied, chat):
    """Only stretch tracks containing chat and no video, including spanning cells."""
    rows, columns = set(), set()
    for index in chat:
        if cells[index] is not None:
            row, col, height, width = cells[index]
            rows.update(range(row, row + height))
            columns.update(range(col, col + width))
    videos = {tuple(cells[i]) for i in occupied if i not in chat and cells[i] is not None}
    for row, col, height, width in videos:
        rows.difference_update(range(row, row + height))
        columns.difference_update(range(col, col + width))
    return AspectTracks(rows, columns, videos)


def _edges(size, origin, extent, gap, base, flexible):
    extra = extent - base
    offset = 0 if flexible else (extent - round(base)) // 2
    share = extra / len(flexible) if flexible else 0
    edges = []
    for i in range(size + 1):
        edges.append(origin + round(base * i / size + offset) + i * gap)
        if i in flexible:
            offset += share
    return edges


def nearest_unit(units, point):
    """Clamp to the nearest cell across gutters or the centered grid's outer margins."""
    def distance(i):
        rect = units[i]
        return (max(rect.left() - point.x(), 0, point.x() - rect.right())
                + max(rect.top() - point.y(), 0, point.y() - rect.bottom()))
    return min(units, key=distance)


def geometry(size, cells, area, gap, *, aspect=None):
    width = max(1, area.width() - gap * (size - 1))
    height = max(1, area.height() - gap * (size - 1))
    if aspect is None:
        x = [area.x() + round(width * i / size) + i * gap for i in range(size + 1)]
        y = [area.y() + round(height * i / size) + i * gap for i in range(size + 1)]
    else:
        x = _edges(size, area.x(), width, gap, min(width, height * 16 / 9), aspect.columns)
        y = _edges(size, area.y(), height, gap, min(height, width * 9 / 16), aspect.rows)
    rectangles = {}
    for index, cell in enumerate(cells):
        if cell is not None:
            row, col, rows, columns = cell
            rect = QRect(x[col], y[row], x[col + columns] - x[col] - gap, y[row + rows] - y[row] - gap)
            if aspect and gap and rows == columns and tuple(cell) in aspect.videos:
                # Correct square gutters and independent edge rounding without opening seams in gapless mode.
                excess = rect.height() - rect.width() * 9 / 16
                if excess > 1:
                    trim = round(excess)
                    rect.adjust(0, trim // 2, 0, -(trim - trim // 2))
                elif excess < -1:
                    rect.adjust(0, 0, -1, 0)
            rectangles[index] = rect
    return rectangles
