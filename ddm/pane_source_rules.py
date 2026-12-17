"""Keep wall chat sources independent of on-video danmaku and of saved room identities."""
from dataclasses import replace

from .free_layout import primary_video


class PaneSourceRules:
    def __init__(self, panes):
        self.panes = panes
        self.wall = panes.wall
        self.main_by_layout = {}
        self._last_rooms = {}
        self._last_layout = None

    @property
    def follows_room(self):
        return getattr(self.wall.window(), 'settings', {}).get('pane_danmaku_follows_room', True)

    def main_cells(self):
        if page := self.wall.free_page:
            return {i for i in page.sources if page.panes[i].follow_main}
        return self.main_by_layout.get(self.wall.layout_id, set())

    def restore(self, identifier, entries):
        main = {item['cell'] for item in entries if item.get('follow_main')}
        if main:
            self.main_by_layout[identifier] = main
        else:
            self.main_by_layout.pop(identifier, None)

    def mark_main(self, cells, enabled):
        main = self.main_cells()
        changed = set(cells) - main if enabled else set(cells) & main
        if changed:
            if page := self.wall.free_page:
                panes = tuple(replace(p, follow_main=enabled) if i in changed else p
                              for i, p in enumerate(page.panes))
                self._set_page(replace(page, panes=panes))
            else:
                self.main_by_layout[self.wall.layout_id] = main ^ changed
        return changed

    def _set_page(self, page):
        wall = self.wall
        wall.free_page = wall.free_layouts.applied[wall.layout_id] = page

    def exchange_vacant(self, source, vacant):
        # Only this grid exchanged rectangles. Other layouts still use the same tiles.
        if self.follows_room:
            return False
        bindings = self.panes.bindings()
        main = self.main_cells()
        changed = False
        for cell, tile in bindings.items():
            if cell not in main and (tile is source or tile is vacant):
                bindings[cell] = vacant if tile is source else source
                changed = True
        return changed

    def swap(self, first, second, hot):
        # Ordinary bindings point at Tile objects. Free-page bindings point at slots.
        # A hot swap exchanges Tile objects, a cold swap exchanges their rooms.
        follows_room = self.follows_room
        for identifier, bindings in self.panes.settings.items():
            for cell, tile in bindings.items():
                # With no distinct main view, keep the last main room through swaps.
                if (follows_room or cell in self.main_by_layout.get(identifier, ())) == hot:
                    continue
                if tile is first:
                    bindings[cell] = second
                elif tile is second:
                    bindings[cell] = first
        if page := self.wall.free_page:
            bindings = self.panes.bindings()
            exchange = {first: second, second: first}
            primary = self._main_tile() if self.main_cells() else None
            for cell, tile in bindings.items():
                if page.panes[cell].follow_main and primary is not None:
                    bindings[cell] = primary
                elif follows_room or page.panes[cell].follow_main:
                    bindings[cell] = exchange.get(tile, tile)
            rebound = page.rebind(bindings, self.wall.tiles)
            if rebound != page:
                self._set_page(rebound)
                self.wall.layoutRatiosChanged.emit()

    def _main_tile(self):
        wall = self.wall
        if wall.free_page:
            page = wall.layout_control.free_presentation(wall._corner_area())
            index = primary_video(page.panes)
            return wall.tiles[index] if index is not None and index < len(wall.tiles) else None
        cells = wall.snap_grid.cells() if wall.snap_grid.size else wall._cells()
        occupied = wall.snap_grid.occupied() if wall.snap_grid.size else range(len(cells))
        excluded = self.panes.bindings()
        areas = {tile: cells[i][2] * cells[i][3] for i, tile in self.panes.cell_tiles().items()
                 if i in occupied and i not in excluded and cells[i]}
        largest = max(areas.values(), default=0)
        winners = [tile for tile, area in areas.items() if area == largest]
        return winners[0] if len(winners) == 1 else None

    def refresh(self):
        """Run after placement settles, before subscribers and send controls are selected."""
        wall = self.wall
        bindings = self.panes.bindings()
        if not bindings or not self.panes.custom:
            self._last_rooms.clear()
            self._last_layout = None
            return False
        previous = self._last_rooms
        current = {tile: str(tile.room.get('room_id') or '') for tile in wall.tiles}
        if self._last_layout != wall.layout_id or getattr(wall.window(), '_applying_room_preset', False):
            previous = {}
        self._last_layout, self._last_rooms = wall.layout_id, current
        main = self.main_cells()
        primary = self._main_tile() if main else None
        departed = set(previous.values()) - set(current.values()) - {''}
        follows_room = self.follows_room
        changed = False
        for cell, source in bindings.items():
            if cell in main and primary is not None:
                if source is not primary:
                    bindings[cell] = primary
                    changed = True
            elif (cell in main or follows_room) and previous.get(source) in departed:
                bindings[cell] = -1
                changed = True
        if changed and wall.free_page:
            self._set_page(wall.free_page.rebind(bindings, wall.tiles))
            wall.layoutRatiosChanged.emit()
        return changed
