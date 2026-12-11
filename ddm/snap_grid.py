"""Fixed grid coordinates for editable nine- and sixteen-cell layouts."""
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


def resize(size, cell, step):
    row, col, height, width = cell
    units = gcd(height, width)
    span = units + step
    rows, columns = height // units * span, width // units * span
    if span > 0 and row + rows <= size and col + columns <= size:
        return row, col, rows, columns
    return cell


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


def geometry(size, cells, area, gap):
    width = max(1, area.width() - gap * (size - 1))
    height = max(1, area.height() - gap * (size - 1))
    x = [area.x() + round(width * i / size) + i * gap for i in range(size + 1)]
    y = [area.y() + round(height * i / size) + i * gap for i in range(size + 1)]
    rectangles = {}
    for index, cell in enumerate(cells):
        if cell is not None:
            row, col, rows, columns = cell
            rectangles[index] = QRect(x[col], y[row], x[col + columns] - x[col] - gap,
                                      y[row + rows] - y[row] - gap)
    return rectangles
