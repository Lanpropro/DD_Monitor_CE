"""Placement and gestures for the wall's custom grids."""
from collections import defaultdict
from dataclasses import dataclass
from time import monotonic

from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QMenu, QWidget

from . import layouts, snap_grid, snap_grid_moves
from .danmaku_sources import is_live_danmaku_source
from .pip_geometry import video_aspect
from .sidebar_drag import GRID_GRAB_MIME, ROOM_MIME, TILE_MIME
from .widget_support import DANMAKU_CELL_MIME, DANMAKU_MIME


@dataclass
class _Placement:
    index: int
    target: tuple
    cells: list
    changed: bool
    new_room: str | None
    vacant_exchange: int | None = None
    action: str = 'outside'


@dataclass
class _BlockMove:
    source: tuple
    target: tuple
    cells: list | None
    action: str
    secondary: tuple = ()


@dataclass
class _TileSwap:
    source: QWidget
    destination: QWidget


@dataclass
class _PaneLink:
    source: QWidget
    panel: QWidget


class WallSnapGrid:
    def __init__(self, wall, auto_portraits=None):
        self.wall = wall
        self.guide = None
        self._orientation_checks = {}
        self._orientations = {}
        self._pending_drops = {}
        self._auto_portraits = {}
        self._resize_steps = defaultdict(snap_grid.ResizeSteps)
        self._chat_growth = defaultdict(dict)
        if isinstance(auto_portraits, dict):
            for base, owners in auto_portraits.items():
                size = layouts.snap_grid_size(base)
                if size and isinstance(owners, dict):
                    self._auto_portraits[base] = {
                        index: room_id for index in range(size * size)
                        if isinstance(room_id := owners.get(str(index)), str) and room_id
                    }

    def auto_portrait_state(self):
        return {base: {str(index): room for index, room in owners.items()}
                for base, owners in self._auto_portraits.items() if owners}

    def clear_resize_state(self, base):
        self._auto_portraits.pop(base, None)
        self._resize_steps.pop(base, None)
        self._chat_growth.pop(base, None)

    def set_cells(self, cells):
        base = self.wall.layout_id
        previous = self.wall._layout_ratios[base].get('grid', self.wall._cells())
        owners = self._auto_portraits.get(base, {})
        self._auto_portraits[base] = {index: room for index, room in owners.items()
                                      if previous[index] == cells[index]}
        self.wall._layout_ratios[base] = {'grid': list(cells)}
        if steps := self._resize_steps.get(base):
            steps.retain(cells)
        history = self._chat_growth.get(base, {})
        for members, path in list(history.items()):
            if any(cells[i] != rect for i, rect in path[-1].items()):
                del history[members]

    def restore_vacated_portrait_cells(self):
        """An automatically tall slot belongs to the room that earned that shape."""
        wall = self.wall
        owners = self._auto_portraits.get(wall.layout_id)
        if not owners or not self.interactive():
            return False
        panes = wall.pane_danmaku
        tiles, chat = panes.cell_tiles(), panes.bindings()
        occupied = self.occupied()
        cells = list(wall._layout_ratios[wall.layout_id].get('grid', wall._cells()))
        before = list(cells)
        for index, owner in list(owners.items()):
            tile = tiles.get(index)
            room_id = str(tile.room.get('room_id') or '') if tile is not None else ''
            # A temporarily empty slot may get its original room back through Undo.
            if index in chat:
                owners.pop(index)
                continue
            if not room_id or room_id == owner:
                continue
            owners.pop(index)
            cell = cells[index]
            if cell is not None and cell[2] > 1 and cell[3] == 1:
                cells = snap_grid.place(self.size, cells, index, (*cell[:2], 1, 1), occupied)
        if cells != before:
            self.set_cells(cells)
            wall.layoutRatiosChanged.emit()
            return True
        return False

    @property
    def size(self):
        return layouts.snap_grid_size(self.wall.layout_id)

    def interactive(self):
        wall = self.wall
        return bool(self.size and wall.fullscreen_tile is None and not wall._fullscreen_layout_pending
                    and wall.picture_in_picture_tiles is None)

    def _video_cells(self):
        return {cell for cell, tile in self.wall.pane_danmaku.cell_tiles().items() if tile.room.get('room_id')}

    def occupied(self):
        return set(self.wall.pane_danmaku.bindings()) | self._video_cells()

    def cells(self):
        wall = self.wall
        saved = wall._layout_ratios[wall.layout_id].get('grid', wall._cells())
        return snap_grid.with_occupied(saved, self.occupied())

    def geometry(self, rectangles, *, layout=None, area=None, new_video=None, chat=None):
        """Map logical rectangles using the whole current or proposed layout."""
        wall = self.wall
        aspect = None
        if wall.layout_id == layouts.ASPECT_GRID:
            occupied = self._video_cells()
            if chat is None:
                chat = wall.pane_danmaku.bindings()
            if new_video is not None:
                occupied.add(new_video)
            aspect = snap_grid.aspect_tracks(layout or self.cells(), occupied, chat)
        return snap_grid.geometry(self.size, rectangles, area or wall._corner_area(), wall.grid.spacing(),
                                  aspect=aspect)

    def prepare_entry(self, base, *, inherit):
        wall = self.wall
        size = layouts.snap_grid_size(base)
        chat = set(wall.pane_danmaku.settings.get(base, ()))
        occupied = chat | {index for index, tile in enumerate(wall.tiles[:size * size])
                           if tile.room.get('room_id')}
        source = layouts.BY_ID.get(wall.layout_id, {}).get('spec') if inherit else None
        cells = snap_grid.entry_cells(size, occupied, source, wall._cell_order())
        if base == layouts.ASPECT_GRID and source:
            # Inherit the anchor, but don't strand a landscape video in a 3×2 or 2×1 slot.
            for index in sorted(occupied - chat):
                row, col, height, width = cells[index]
                if height != width and not self.is_portrait_video(wall.tiles[index]):
                    span = min(height, width)
                    cells = snap_grid.place(size, cells, index, (row, col, span, span), occupied)
        self.cancel_aspect_requests(base)
        wall.layout_control.set_preset_ratios(base, {'grid': cells})

    def free_tiles(self):
        occupied = self.occupied()
        cells = self.cells()
        tiles = self.wall.pane_danmaku.cell_tiles()
        free = sorted((index for index in tiles if index not in occupied and cells[index] is not None),
                      key=lambda index: cells[index][:2])
        return [tiles[index] for index in free]

    def sync_visibility(self):
        if self.interactive():
            wall = self.wall
            wanted = set(wall._preset_widgets().values())
            if self.restore_vacated_portrait_cells() or any(
                    tile.isHidden() == (tile in wanted) for tile in wall.tiles):
                wall._relayout_preset(apply_visibility=True)

    def watch_new_room_aspect(self, tile):
        if self.interactive():
            cell = self.wall.layout_control.cell_of(tile)
            if cell is not None and cell[2] == cell[3]:
                tile.state_control.pending_grid_aspect = self.wall.layout_id

    def wants_video_aspect(self, tile):
        return tile.state_control.pending_grid_aspect is not None

    def is_portrait_video(self, tile):
        # Re-read the current stream even when the player was reused after a reload.
        player = getattr(self.wall.window(), 'players', {}).get(tile)
        aspect = video_aspect(player)
        if aspect is not None:
            return aspect < 1
        room = tile.room
        cached = self._orientations.get(str(room.get('room_id')))
        return bool(room.get('live') and cached and cached[0] == room.get('live_start_ts')
                    and cached[1] > monotonic() and cached[2])

    def cancel_aspect_requests(self, base):
        self.clear_resize_state(base)
        if base == self.wall.layout_id:
            self.cancel_pending_drops()
        for tile in self.wall.tiles:
            if tile.state_control.pending_grid_aspect == base:
                tile.state_control.pending_grid_aspect = None

    def apply_video_aspect(self, tile, aspect):
        base = tile.state_control.pending_grid_aspect
        tile.state_control.pending_grid_aspect = None
        if (base != self.wall.layout_id or not self.interactive() or tile.isHidden()
                or aspect is None or aspect >= 1):
            return
        index = self.wall.pane_danmaku.cell_for_tile(tile)
        if index is None or index in self.wall.pane_danmaku.bindings():
            return
        cells = self.cells()
        cell = cells[index]
        if cell is None or cell[2] != cell[3]:
            return
        plan = self._portrait_placement(cells, self.occupied(), index, cell)
        if plan is not None and plan.changed:
            self._commit(plan.cells, auto_portrait=(index, str(tile.room.get('room_id') or '')))

    def _portrait_placement(self, cells, occupied, index, anchor, room_id=None):
        for rows in ((3, 2) if self.size == 4 else (2,)):
            target = snap_grid.portrait_cell(self.size, anchor, rows)
            result = snap_grid.place(self.size, cells, index, target, occupied)
            if result != cells or target == cells[index]:
                return _Placement(index, target, result, result != cells, room_id)
        return None

    def prepare_room_drag(self, mime):
        if not mime.hasFormat(ROOM_MIME):
            return
        room_id = bytes(mime.data(ROOM_MIME)).decode('utf-8', 'ignore')
        host = self.wall.window()
        if not room_id.isdigit() or not hasattr(host, 'sidebar') or host._tile_of(room_id) is not None:
            return
        room = next((item for item in host.sidebar.rooms() if str(item.get('room_id')) == room_id), None)
        if room is None or not room.get('live'):
            return
        started = room.get('live_start_ts')
        cached = self._orientations.get(room_id)
        if room_id in self._orientation_checks or (cached and cached[0] == started and cached[1] > monotonic()):
            return
        self._orientations.pop(room_id, None)
        from .bili_workers import RoomOrientation
        worker = RoomOrientation(room_id, host)
        self._orientation_checks[room_id] = worker
        host._platform_info_running.add(worker)
        worker.finished.connect(lambda: self._orientation_ready(worker, started))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _orientation_ready(self, worker, started):
        host = self.wall.window()
        host._platform_info_running.discard(worker)
        room_id = worker.room_id
        self._orientation_checks.pop(room_id, None)
        unit = self._pending_drops.pop(room_id, None)
        if host._closing:
            return
        if worker.portrait is not None:
            self._orientations[room_id] = (started, monotonic() + 60, worker.portrait)
        host.sidebar.drag_session.refresh_snap_target(self)
        if unit is not None and self.interactive() and host._tile_of(room_id) is None:
            if plan := self._new_room_placement(room_id, unit, self.cells(), self.occupied()):
                self._place_room(plan, self.wall.roomDropped.emit)

    def cancel_pending_drops(self):
        self._pending_drops.clear()

    def _commit(self, cells, *, auto_portrait=None):
        wall = self.wall
        hidden = [tile for tile in wall.tiles if tile.isHidden() and tile.room.get('room_id')]
        self.set_cells(cells)
        if auto_portrait is not None:
            index, room_id = auto_portrait
            self._auto_portraits[wall.layout_id][index] = room_id
        wall._relayout_preset(apply_visibility=True)
        wall.layoutRatiosChanged.emit()
        if (any(not tile.isHidden() for tile in hidden) or
                wall.pane_danmaku.sources.main_cells() and wall.pane_danmaku.sources.refresh()):
            wall.paneConfigurationChanged.emit()

    def _room_cell(self, tile):
        if self.interactive() and tile.room.get('room_id') and not tile.isHidden():
            return self.wall.pane_danmaku.cell_for_tile(tile)
        return None

    def resize_tile(self, tile, step, *, height_only=False):
        index = self._room_cell(tile)
        if index is None:
            return False
        if height_only and not self.is_portrait_video(tile):
            return True
        cells = self.cells()
        cell = cells[index]
        if cell is not None:
            tile.state_control.pending_grid_aspect = None
            occupied = self.occupied()
            if height_only:
                target = snap_grid.resize_height(self.size, cell, step)
                result = snap_grid.place(self.size, cells, index, target, occupied)
            else:
                steps = self._resize_steps[self.wall.layout_id]
                result = steps.apply(self.size, cells, index, step, occupied, owner=tile.room['room_id'])
            if result != cells:
                self._commit(result)
        return True

    def resize_danmaku_at(self, point, step):
        panes = self.wall.pane_danmaku
        for panel in panes.rendered():
            if panel in panes.floating or panel.isHidden() or not panel.geometry().contains(point):
                continue
            index = panes.panel_cell(panel)
            if index is None:
                continue
            cells = self.cells()
            members = panes.cells_for(index)
            # Growth can use either edge. Undo only this group's last footprint,
            # preserving other rooms and the individual cells of a merged panel.
            history = self._chat_growth[self.wall.layout_id]
            current = {i: cells[i] for i in members}
            path = history.get(members)
            if not path or path[-1] != current:
                path = [current]
            occupied = self.occupied()
            if step < 0 and len(path) > 1:
                result = snap_grid_moves.apply(self.size, cells, path[-2], occupied)
                if result is not None:
                    self._commit(result)
                    if len(path) > 2:
                        history[members] = path[:-1]
                return True
            resized = snap_grid_moves.resize_chat(self.size, cells, members, step, occupied)
            if resized is not None:
                result, removed = resized
                if removed:
                    tiles = panes.cell_tiles()
                    if any(tiles[index].room.get('room_id') for index in removed):
                        return True
                    self.set_cells(result)
                    panes.apply({i: source for i, source in panes.bindings().items() if i not in removed})
                    self.wall.layoutRatiosChanged.emit()
                    self.wall.paneConfigurationChanged.emit()
                else:
                    self._commit(result)
                    if step > 0:
                        history[members] = [*path, {i: result[i] for i in members}]
            return True
        return False

    def _unit_at(self, point, *, include_wall_margin=False):
        if not self.interactive():
            return None
        wall = self.wall
        area = wall._corner_area()
        if not area.contains(point):
            if not include_wall_margin or not wall.rect().contains(point) or area.isEmpty():
                return None
            point = QPoint(max(area.left(), min(point.x(), area.right())),
                           max(area.top(), min(point.y(), area.bottom())))
        gap = wall.grid.spacing()
        defaults = wall._cells()
        units = self.geometry(defaults)
        if include_wall_margin and wall.layout_id == layouts.ASPECT_GRID:
            return defaults[snap_grid.nearest_unit(units, point)]
        return next((defaults[i] for i, rect in units.items()
                     if rect.adjusted(-gap // 2, -gap // 2, gap // 2, gap // 2).contains(point)), None)

    def _vacancy(self, unit):
        if unit is None or not self.interactive():
            return None
        row, column, _, _ = unit
        cells = self.cells()
        index = next(i for i, cell in enumerate(cells)
                     if cell is not None and cell[0] <= row < cell[0] + cell[2]
                     and cell[1] <= column < cell[1] + cell[3])
        if index not in self.occupied():
            return index, cells
        return None

    def vacant_unit_at(self, point):
        unit = self._unit_at(point)
        return unit if self._vacancy(unit) is not None else None

    def place_room_in_unit(self, unit, room_id, assign):
        vacancy = self._vacancy(unit)
        if vacancy is None:
            return False
        index, cells = vacancy
        result = snap_grid.place(self.size, cells, index, unit, self.occupied())
        return self._place_room(_Placement(index, unit, result, result != cells, room_id), assign)

    def floating_chat_target(self, point):
        unit = self._unit_at(point)
        vacancy = self._vacancy(unit)
        if vacancy is None:
            return None
        index, cells = vacancy
        planned = snap_grid.place(self.size, cells, index, unit, self.occupied())
        if planned[index] == unit:
            rect = self.geometry([unit], layout=planned)[0]
            return index, rect, planned

    def drag_units(self):
        return tuple(self.geometry(self.wall._cells()).values())

    def mark_drag(self, mime, tile, press):
        if not self.interactive():
            return False
        index = self.wall.pane_danmaku.cell_for_tile(tile)
        if index is None or (cell := self.cells()[index]) is None:
            return False
        return self._mark_grab(mime, index, cell, tile.mapTo(self.wall, press))

    def mark_danmaku_drag(self, mime, panel, press):
        if not self.interactive():
            return False
        panes = self.wall.pane_danmaku
        if (index := panes.panel_cell(panel)) is None or panel in panes.floating:
            return False
        cells = self.cells()
        cell = snap_grid_moves.bounds([cells[i] for i in panes.cells_for(index)])
        return self._mark_grab(mime, index, cell, panel.mapTo(self.wall, press))

    def _mark_grab(self, mime, index, cell, point):
        if (unit := self._unit_at(point)) is None:
            return False
        row, column, height, width = cell
        dy, dx = unit[0] - row, unit[1] - column
        if not (0 <= dy < height and 0 <= dx < width):
            return False
        mime.setData(GRID_GRAB_MIME, bytes((index, dy, dx)))
        return True

    def resize_drag(self, tile, mime, point, step):
        index = self._room_cell(tile)
        unit = self._unit_at(point, include_wall_margin=True)
        if index is None or unit is None:
            return False
        cells = self.cells()
        source = cells[index]
        plan = self._placement(mime, point)
        # Start from the visible preview, including a large video hovering over a single vacant unit.
        if isinstance(plan, (_Placement, _BlockMove)):
            current = plan.target
        else:
            height, width = source[2:]
            current = min(unit[0], self.size - height), min(unit[1], self.size - width), height, width
        occupied = self.occupied()
        target = current
        for candidate in snap_grid.resize_targets(self.size, current, step, anchor=unit):
            if candidate == source or snap_grid.place(self.size, cells, index, candidate, occupied) != cells:
                target = candidate
                break
        row, col, height, width = target
        # This property lives only on the in-process drag. Never change the wall before drop.
        mime.setProperty('gridResize', (unit[0] - row, unit[1] - col, height, width))
        return True

    def show_wall_pane_drag(self, source, receiver, mime, position):
        wall = self.wall
        origin = QRect(source.mapTo(wall, QPoint()), source.size())
        if receiver is wall and self.interactive():
            self.show_drag_guide(mime, wall.mapFromGlobal(position), source=origin)
            return
        panes = wall.pane_danmaku
        dragging_chat = mime.hasFormat(DANMAKU_MIME)
        target, action = None, ''
        if receiver is not source and receiver in wall.tiles:
            if not dragging_chat or panes.can_drag_to_tile(source, receiver):
                target = receiver.geometry()
                action = 'swap' if receiver.room.get('room_id') else 'move'
        elif not dragging_chat and receiver is not None and wall.isAncestorOf(receiver):
            if receiver in panes.rendered():
                if panes.tile_drop_swaps(receiver):
                    target = panes.rectangles.get(panes.cell_at(receiver, position))
                    action = 'swap'
                elif is_live_danmaku_source(source.room) and panes.panel_cell(receiver) is not None:
                    target = QRect(receiver.mapTo(wall, QPoint()), receiver.size())
                    action = 'link'
        self.present_drag_guide((), target, source=origin, action=action)

    def show_drag_guide(self, mime, point, *, source=None, receiver=None):
        if not self.interactive():
            self.hide_drag_guide()
            return
        wall = self.wall
        units = self.drag_units()
        if receiver in wall.tiles and mime.hasFormat(ROOM_MIME):
            # A card dropped on a tile replaces it in place, even while its orientation is pending.
            room_id = bytes(mime.data(ROOM_MIME)).decode('utf-8', 'ignore')
            target = receiver.geometry() if room_id and room_id != str(receiver.room.get('room_id')) else None
            self.present_drag_guide(units, target, action='outside')
            return
        plan = self._placement(mime, point)
        if isinstance(plan, _PaneLink):
            self.present_drag_guide(units, plan.panel.geometry(), source=plan.source.geometry(), action='link')
            return
        if isinstance(plan, _TileSwap):
            self.present_drag_guide(units, plan.destination.geometry(), source=plan.source.geometry(), action='inside')
            return
        if isinstance(plan, _BlockMove):
            origin = self.geometry([plan.source])[0]
            geometry = self.geometry([plan.target, *plan.secondary], layout=plan.cells)
            self.present_drag_guide(units, geometry[0] if plan.action else None,
                                    source=origin, action=plan.action,
                                    secondary=tuple(geometry[i] for i in range(1, len(geometry))))
            return
        target = (self.geometry([plan.target], layout=plan.cells, new_video=plan.index)[0]
                  if plan and plan.new_room not in self._orientation_checks and (source is None or plan.changed)
                  else None)
        self.present_drag_guide(units, target, source=source, action=plan.action if target is not None else '')

    def present_drag_guide(self, units, target, *, source=None, action='', secondary=()):
        if self.size and not getattr(self.wall.window(), 'settings', {}).get('show_custom_grid_drag_dashes', True):
            if target is None:
                self.hide_drag_guide()
                return
            units, source = (), None
        if self.guide is None:
            from .snap_grid_guide import SnapGridGuide
            self.guide = SnapGridGuide(self.wall)
        self.guide.present(units, target, source=source, action=action, secondary=secondary)

    def hide_drag_guide(self):
        if self.guide is not None:
            self.guide.hide()

    def can_drop(self, mime, point):
        plan = self._placement(mime, point)
        return plan is not None and (not isinstance(plan, _BlockMove) or plan.cells is not None)

    def _placement(self, mime, point):
        dragging_tile = mime.hasFormat(TILE_MIME)
        grid_drag = dragging_tile or mime.hasFormat(GRID_GRAB_MIME) or mime.hasFormat(DANMAKU_CELL_MIME)
        unit = self._unit_at(point, include_wall_margin=grid_drag)
        if unit is None:
            return None
        wall = self.wall
        cells = self.cells()
        occupied = self.occupied()
        dy, dx = 0, 0
        grab = None
        if mime.hasFormat(GRID_GRAB_MIME):
            grab = bytes(mime.data(GRID_GRAB_MIME))
            if len(grab) != 3:
                return None
            _, dy, dx = grab
        video = None
        dragging_chat = mime.hasFormat(DANMAKU_MIME)
        if dragging_chat:
            value = bytes(mime.data(DANMAKU_CELL_MIME))
            if not value.isdigit() or (index := int(value)) not in wall.pane_danmaku.bindings():
                return None
            if grab is not None and grab[0] != index:
                return None
        elif dragging_tile or mime.hasFormat(ROOM_MIME):
            kind = TILE_MIME if dragging_tile else ROOM_MIME
            room_id = bytes(mime.data(kind)).decode('utf-8', 'ignore')
            if not room_id:
                return None
            tiles = wall.pane_danmaku.cell_tiles()
            if grab is not None:
                index = grab[0]
                tile = tiles.get(index)
                if tile is None or tile.isHidden() or str(tile.room.get('room_id') or '') != room_id:
                    return None
            else:
                index = next((i for i, tile in tiles.items() if not tile.isHidden()
                              and str(tile.room.get('room_id') or '') == room_id), None)
            if dragging_tile:
                if index is None:
                    return None
                video = tiles[index]
        else:
            return None
        row, column, height, width = unit
        if index is None:
            return self._new_room_placement(room_id, unit, cells, occupied)
        if cells[index] is None:
            return None
        if dragging_tile and (preview := mime.property('gridResize')):
            dy, dx, height, width = preview
            if max(height, width) > self.size:
                return None
            row = max(0, min(row - dy, self.size - height))
            column = max(0, min(column - dx, self.size - width))
            target = row, column, height, width
            # A wheel resize never swaps rooms, rebinds chat or displaces occupied neighbours.
            result = snap_grid.place(self.size, cells, index, target, occupied)
            if result[index] != target:
                return _BlockMove(cells[index], target, None, 'blocked')
            return _BlockMove(cells[index], target, result, 'move' if result != cells else '')
        if dragging_chat or dragging_tile or grab is not None:
            return self._block_placement(index, unit, point, cells, occupied, dy, dx, video)
        height, width = cells[index][2:]
        if not (0 <= row <= self.size - height and 0 <= column <= self.size - width):
            return None
        target = row, column, height, width
        if target in cells:
            destination = cells.index(target)
            if destination not in occupied:
                return self._exchange_vacant(cells, index, destination)
        result = snap_grid.place(self.size, cells, index, target, occupied)
        changed = result != cells
        if changed or target == cells[index]:
            return _Placement(index, target, result, changed, None)
        return None

    @staticmethod
    def _exchange_vacant(cells, index, destination, action='outside'):
        # Keep the exact pair even when other slots have no footprint.
        result = list(cells)
        result[index], result[destination] = cells[destination], cells[index]
        return _Placement(index, result[index], result, True, None, vacant_exchange=destination, action=action)

    def _block_placement(self, index, unit, point, cells, occupied, dy, dx, video):
        panes = self.wall.pane_danmaku
        bindings = panes.bindings()
        members = panes.cells_for(index) if index in bindings else (index,)
        source = snap_grid_moves.bounds([cells[i] for i in members])
        _, _, height, width = source
        if dy >= height or dx >= width:
            return None
        # A source change uses the whole visible pane, independent of the video's footprint.
        if video is not None and index not in bindings:
            for panel in panes.rendered():
                if panel in panes.floating or panel.isHidden() or not panel.geometry().contains(point):
                    continue
                if panes.tile_drop_swaps(panel):
                    break
                return _PaneLink(video, panel) if is_live_danmaku_source(video.room) else None

        # Keep the whole block inside the grid before looking for collisions.
        row = max(0, min(unit[0] - dy, self.size - height))
        column = max(0, min(unit[1] - dx, self.size - width))
        target = row, column, height, width
        if target == source:
            return _BlockMove(source, target, cells, '')

        groups = dict.fromkeys(panes.cells_for(i) if i in bindings else (i,) for i in sorted(occupied))
        others = {group: snap_grid_moves.bounds([cells[i] for i in group])
                  for group in groups if group != members and all(cells[i] is not None for i in group)}
        immovable = {panes.cells_for(i) for panel in panes.floating if (i := panes.panel_cell(panel)) is not None}
        if members in immovable:
            return None
        pixels = self.geometry(others.values(), layout=cells)
        for (group, rect), pixel in zip(others.items(), pixels.values()):
            if not snap_grid.internal_swap_area(pixel).contains(point):
                continue
            if group not in immovable:
                if index not in bindings and group[0] not in bindings:
                    tiles = panes.cell_tiles()
                    return _TileSwap(tiles[index], tiles[group[0]])
                for first, second in snap_grid_moves.swap_positions(source, rect):
                    changes = snap_grid_moves.translate(cells, members, source, first)
                    changes.update(snap_grid_moves.translate(cells, group, rect, second))
                    if (result := snap_grid_moves.apply(self.size, cells, changes, occupied)) is not None:
                        return _BlockMove(source, first, result, 'outside', (second,))
            return _BlockMove(source, rect, None, 'blocked')

        # Empty units use the same inner hit area as occupied tiles. Only the
        # outer ring carries a large video's full footprint into collision handling.
        if index not in bindings:
            pixel = self.geometry([unit], layout=cells)[0]
            if snap_grid.internal_swap_area(pixel).contains(point) and (vacancy := self._vacancy(unit)):
                destination, _ = vacancy
                if (height, width) == (1, 1) and cells[destination] == unit:
                    return self._exchange_vacant(cells, index, destination, 'inside')
                result = snap_grid.place(self.size, cells, index, unit, occupied)
                return _Placement(index, unit, result, True, None, vacant_exchange=destination, action='inside')

        footprint = snap_grid.tiles_in(target)
        hits = {group: rect for group, rect in others.items() if footprint & snap_grid.tiles_in(rect)}
        if (source[2:] == (2, 2) and index not in bindings and hits
                and all(group[0] not in bindings for group in hits)):
            if areas := snap_grid_moves.small_tile_exchange_areas(source, target, hits.values()):
                incoming, destination = areas
                small_tiles = [group[0] for group in hits]
                changes = snap_grid_moves.translate(cells, small_tiles, incoming, destination)
                changes[index] = target
                if (result := snap_grid_moves.apply(self.size, cells, changes, occupied)) is not None:
                    return _BlockMove(source, target, result, 'outside', (destination,))

        if index not in bindings and target in cells and (destination := cells.index(target)) not in occupied:
            return self._exchange_vacant(cells, index, destination)
        if immovable.intersection(hits):
            return _BlockMove(source, target, None, 'blocked')
        changes = snap_grid_moves.translate(cells, members, source, target)
        positions = snap_grid_moves.avoid(self.size, source, target, tuple(hits.values()),
                                          [rect for group, rect in others.items() if group not in hits]) if hits else ()
        if positions is not None:
            for (group, rect), position in zip(hits.items(), positions):
                changes.update(snap_grid_moves.translate(cells, group, rect, position))
            if (result := snap_grid_moves.apply(self.size, cells, changes, occupied)) is not None:
                return _BlockMove(source, target, result, 'outside', positions)
        return _BlockMove(source, target, None, 'blocked')

    def _new_room_placement(self, room_id, unit, cells, occupied):
        index = next((i for i in range(len(cells)) if i not in occupied), None)
        if index is None:
            return None
        if (orientation := self._orientations.get(room_id)) and orientation[1] > monotonic() and orientation[2]:
            if plan := self._portrait_placement(cells, occupied, index, unit, room_id):
                return plan
        result = snap_grid.place(self.size, cells, index, unit, occupied)
        if result != cells or unit == cells[index]:
            return _Placement(index, unit, result, result != cells, room_id)
        return None

    def drop(self, mime, point):
        plan = self._placement(mime, point)
        if plan is None:
            return False
        if isinstance(plan, _PaneLink):
            self.wall.pane_danmaku.choose_source(plan.panel, plan.source)
            return True
        if isinstance(plan, _TileSwap):
            # An explicit swap keeps both slots, even if either first video frame is still pending.
            for tile in (plan.source, plan.destination):
                tile.state_control.pending_grid_aspect = None
            self.wall.tilePairSwapRequested.emit(plan.source, plan.destination)
            return True
        if isinstance(plan, _BlockMove):
            if plan.cells is None:
                return False
            if plan.action:
                before = self.cells()
                for index, tile in self.wall.pane_danmaku.cell_tiles().items():
                    if before[index] != plan.cells[index]:
                        tile.state_control.pending_grid_aspect = None
                self._commit(plan.cells)
            return True
        if plan.new_room is not None:
            if plan.new_room in self._orientation_checks:
                self._pending_drops[plan.new_room] = self._unit_at(point)
                return True
            return self._place_room(plan, self.wall.roomDropped.emit)
        if plan.changed:
            if plan.action == 'inside':
                self.wall.pane_danmaku.cell_tiles()[plan.index].state_control.pending_grid_aspect = None
            if plan.vacant_exchange is not None:
                panes = self.wall.pane_danmaku
                tiles = panes.cell_tiles()
                panes.sources.remember_vacancy(tiles[plan.index], self.cells()[plan.index][:2])
            self._commit(plan.cells)
            if plan.vacant_exchange is not None:
                self.wall.vacantTileExchanged.emit(tiles[plan.index], tiles[plan.vacant_exchange])
        return True

    def _place_room(self, plan, assign):
        wall = self.wall
        base = wall.layout_id
        previous = wall._layout_ratios[base]
        previous_owners = self._auto_portraits.get(base, {}).copy()
        if plan.changed:
            self.set_cells(plan.cells)
        tile = wall.tiles[plan.index]
        assign(tile, plan.new_room)
        # A hot swap moves the widgets themselves. Verify the destination slot.
        if str(wall.tiles[plan.index].room.get('room_id') or '') != plan.new_room:
            wall._layout_ratios[base] = previous
            self._auto_portraits[base] = previous_owners
            return False
        if plan.changed and plan.target[2] > 1 and plan.target[3] == 1:
            self._auto_portraits[base][plan.index] = plan.new_room
        wall.layoutRatiosChanged.emit()
        return True

    def open_menu(self, point, global_point):
        if self.vacant_unit_at(point) is None:
            return False
        menu = QMenu(self.wall)
        menu.addAction('添加弹幕格', lambda: self.add_danmaku(point))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(global_point)
        return True

    def add_danmaku(self, point):
        unit = self._unit_at(point)
        vacancy = self._vacancy(unit)
        if vacancy is not None:
            _, cells = vacancy
            occupied = self.occupied()
            index = next(i for i in reversed(range(len(cells))) if i not in occupied)
            result = snap_grid.place(self.size, cells, index, unit, occupied)
            if result != cells:
                self._commit(result)
            self.wall.pane_danmaku.request(index, -1)
            self.wall.pane_danmaku.expand_picker(index)
