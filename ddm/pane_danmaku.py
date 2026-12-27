"""Per-layout chat panes, source selection and floating-panel lifecycle."""
from dataclasses import dataclass, field
import re
from uuid import uuid4

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtWidgets import QMenu

from . import layouts
from .danmaku_sources import is_live_danmaku_source
from .pane_source_drag import PaneSourceDrag
from .pane_source_rules import PaneSourceRules
from .plugin_controls import TileControls


@dataclass
class FloatingPane:
    window: object
    slot: object
    cell: int | None
    released: dict
    source: object
    reserved: tuple = ()
    senders: dict = field(default_factory=dict)

    def sync_sender(self, panel, target):
        """Keep one independent draft per selected room, created on first use."""
        picker = panel.source_picker
        if not picker.float_send_enabled():
            target = None
        if target is None and not self.senders:
            return None
        room_id = str(target.room['room_id']) if target is not None else ''
        active = set(picker.mix.active)
        primary = picker.controller.target(panel)
        if primary is not None:
            active.add(str(primary.room['room_id']))
        for key, controls in tuple(self.senders.items()):
            selected = target if key == room_id else None
            if key not in active or not controls.sync_floating_input(key, selected):
                self.senders.pop(key).shutdown()
        if target is not None and room_id not in self.senders:
            controls = TileControls.floating_input(target, panel.composer_bar)
            if controls is not None:
                self.senders[room_id] = controls
        return self.senders.get(room_id)


@dataclass(frozen=True)
class UnassignedGroup:
    """An explicit, persisted group of panes with no video source."""

    id: str


def validate_panels(value, count):
    if not isinstance(value, list):
        raise ValueError('弹幕格配置无效')
    result, seen = [], set()
    for item in value:
        if not isinstance(item, dict):
            raise ValueError('弹幕格配置无效')
        cell, source = item.get('cell'), item.get('source')
        if type(cell) is not int or not 0 <= cell < count or cell in seen:
            raise ValueError('弹幕格位置重复或越界')
        if source is not None and (type(source) is not int or source < -1):
            raise ValueError('弹幕来源无效')
        seen.add(cell)
        entry = dict(cell=cell, source=source)
        if type(item.get('follow_main', False)) is not bool:
            raise ValueError('弹幕来源无效')
        if item.get('follow_main'):
            entry['follow_main'] = True
        if 'unassigned_group' in item:
            group = item['unassigned_group']
            if source != -1 or not isinstance(group, str) or not re.fullmatch(r'[0-9a-f]{32}', group):
                raise ValueError('无所属弹幕格的合并配置无效')
            entry['unassigned_group'] = group
        result.append(entry)
    return sorted(result, key=lambda item: item['cell'])


def encode_panels(bindings, source_index, main_cells=()):
    result = []
    for cell, source in sorted(bindings.items()):
        item = dict(cell=cell, source=None if source is None else -1)
        if cell in main_cells:
            item['follow_main'] = True
        if isinstance(source, UnassignedGroup):
            item['unassigned_group'] = source.id
        elif source is not None:
            index = source_index(source)
            item['source'] = -1 if index is None else index
        result.append(item)
    return result


def decode_panels(entries, resolve_source):
    return {item['cell']: UnassignedGroup(item['unassigned_group']) if 'unassigned_group' in item else
            None if item['source'] is None else resolve_source(item['source']) for item in entries}


def join_adjacent_panes(areas, rectangles, gap, *, main_cells=()):
    """Join compatible adjacent panes when they cover no other cell."""
    changed = True
    while changed:
        changed = False
        for first, (cells, rect, merge_key) in enumerate(areas):
            if not merge_key:
                continue
            for second in range(first + 1, len(areas)):
                others, other, source = areas[second]
                if (cells[0] in main_cells) != (others[0] in main_cells):
                    continue
                horizontal = (max(rect.top(), other.top()) <= min(rect.bottom(), other.bottom()) and
                    (rect.right() + gap + 1 == other.left() or other.right() + gap + 1 == rect.left()))
                vertical = (max(rect.left(), other.left()) <= min(rect.right(), other.right()) and
                    (rect.bottom() + gap + 1 == other.top() or other.bottom() + gap + 1 == rect.top()))
                if source == merge_key and (horizontal or vertical):
                    combined = rect.united(other)
                    joined = cells + others
                    if any(combined.intersects(area) for cell, area in rectangles.items() if cell not in joined):
                        continue
                    areas[first] = (joined, combined, merge_key)
                    areas.pop(second)
                    changed = True
                    break
            if changed:
                break
    return areas


class PaneDanmaku:
    def __init__(self, wall, saved):
        self.wall = wall
        self.settings = {}
        self.extra = []
        self.panels = {}
        self.groups = {}
        self.floating = {}
        self._pending_returns = set()
        self._layout_changed_in_fullscreen = False
        self._docking_panel = None
        self.rectangles = {}
        self.dividers = []
        self.source_drag = PaneSourceDrag(self)
        self.sources = PaneSourceRules(self)
        self._saved = saved if isinstance(saved, dict) else {}
        for identifier, value in self._saved.items():
            if identifier not in layouts.BY_ID:
                continue
            try:
                entries = validate_panels(value, layouts.capacity(identifier))
                self.settings[identifier] = decode_panels(entries, lambda index: index)
                self.sources.restore(identifier, entries)
            except ValueError:
                continue

    @property
    def custom(self):
        return self.wall.free_page is not None or self.wall.layout_id in self.settings

    def restore_sources(self):
        for bindings in self.settings.values():
            for cell, index in list(bindings.items()):
                if isinstance(index, UnassignedGroup):
                    continue
                bindings[cell] = (self.wall.tiles[index] if type(index) is int and
                                  0 <= index < len(self.wall.tiles) else
                                  None if index is None else -1)

    def state(self):
        indexes = {tile: index for index, tile in enumerate(self.wall.tiles)}
        return {identifier: encode_panels(bindings, indexes.get, self.sources.main_by_layout.get(identifier, ()))
                for identifier, bindings in self.settings.items()}

    def bindings(self):
        if page := self.wall.free_page:
            tiles = self.wall.tiles
            return {cell: tiles[i] if 0 <= i < len(tiles) else -1 for cell, i in page.sources.items()}
        if self.custom:
            return self.settings[self.wall.layout_id]
        cell = self.wall._danmaku_cell
        return {cell: None} if cell is not None else {}

    def cell_tiles(self):
        return dict(zip(self.wall._cell_order(), self.wall.tiles))

    def cell_for_tile(self, tile):
        return next((cell for cell, item in self.cell_tiles().items() if item is tile), None)

    def automatic_target(self):
        if not self.custom:
            tile = self.wall.danmaku_target_tile()
            return tile if tile is not None and is_live_danmaku_source(tile.room) else None
        tiles = self.cell_tiles()
        visible = {cell: tile for cell, tile in tiles.items() if cell not in self.bindings()}
        main = self.wall.main_index()
        if main is not None and main < len(self.wall.tiles):
            tile = self.wall.tiles[main]
            if tile in visible.values() and is_live_danmaku_source(tile.room):
                return tile
        return next((tile for tile in visible.values() if is_live_danmaku_source(tile.room)), None)

    def target(self, panel):
        floating = self.floating.get(panel)
        if floating is not None and (floating.cell is None or floating.released):
            source = floating.source
        else:
            cell = self.panel_cell(panel)
            if cell is None:
                return None
            source = self.bindings().get(cell)
            if source is None:
                return self.automatic_target()
        source_cell = self.cell_for_tile(source)
        if (source_cell is not None and is_live_danmaku_source(source.room)
                and (source_cell not in self.bindings() or self.panels.get(source_cell) is panel
                     or self.bindings().get(source_cell) is source)):
            # A pane can replace its own video and continue showing that room's chat.
            return source
        return None

    def panel_cell(self, panel):
        return next((cell for cell, item in self.panels.items() if item is panel), None)

    def send_target(self, panel):
        primary = self.target(panel)
        picker = getattr(panel, 'source_picker', None)
        if picker is None:
            return primary
        active = picker.mix.active
        room_id = picker.mix.send_room_id
        if primary is None and active and room_id not in active:
            room_id = active[0]
        if room_id in active:
            return picker.available_rooms().get(room_id) or primary
        return primary

    def all_panels(self):
        return [self.wall.danmaku, *self.extra,
                *(panel for panel, floating in self.floating.items() if floating.cell is None)]

    def wall_widget(self, panel):
        floating = self.floating.get(panel)
        return floating.slot if floating is not None else panel

    def wall_widgets(self):
        return [widget for panel in self.all_panels() if (widget := self.wall_widget(panel)) is not None]

    def rendered(self):
        if not self.groups:
            docked = self.panels.values()
        else:
            docked = [self.panels[cell] for cell in self.groups if cell in self.panels]
        return list(dict.fromkeys((*docked, *self.floating)))

    def cells_for(self, cell):
        return next((cells for cells in self.groups.values() if cell in cells), (cell,))

    def cell_at(self, panel, global_point):
        cell = self.panel_cell(panel)
        if cell is None:
            return None
        cells = self.cells_for(cell)
        if len(cells) == 1:
            return cell
        point = self.wall.mapFromGlobal(global_point)

        def distance(index):
            rect = self.rectangles[index]
            dx = max(rect.left() - point.x(), point.x() - rect.right(), 0)
            dy = max(rect.top() - point.y(), point.y() - rect.bottom(), 0)
            return dx * dx + dy * dy

        return min(cells, key=distance)

    def remove_at(self, global_point):
        if self.wall.free_page:
            return False
        for panel in self.rendered():
            if panel in self.floating or not panel.isVisible():
                continue
            if panel.rect().contains(panel.mapFromGlobal(global_point)):
                cell = self.cell_at(panel, global_point)
                if cell in self.bindings():
                    self.request(cell, video=True)
                    return True
        return False

    def reset_preset(self, identifier):
        if identifier == self.wall.layout_id:
            self.return_all_floating()
        changed = identifier in self.settings
        self.settings.pop(identifier, None)
        self.sources.main_by_layout.pop(identifier, None)
        if identifier == self.wall.layout_id:
            default = layouts.danmaku_cell(identifier)
            changed |= self.wall._danmaku_cell != default
            self.wall._danmaku_cell = default
            self.prepare()
        return changed

    def arrange(self, rectangles, widgets, *, gap=None):
        """Join adjacent sources only when their bounding rectangle covers no other cell."""
        if self.wall.free_page:
            # Each explicit free-layout pane owns its rectangle, even when two
            # neighbouring chat panes display the same source.
            return widgets
        self.rectangles = {cell: QRect(rect) for cell, rect in rectangles.items()}
        if not self.panels:
            self.groups = {}
            return widgets
        previous = set(self.rendered())
        bindings = self.bindings()
        areas = []
        primary_ids = {}
        available = None
        for cell, panel in self.panels.items():
            if cell not in rectangles:
                continue
            tile = self.target(panel)
            room = str(tile.room.get('room_id') or '') if tile is not None else ''
            primary_ids[cell] = room
            # Subscriptions refresh after layout and hidden members have no active rooms.
            rooms = {room} if room else set()
            selected = panel.source_picker.mix.selected
            if selected:
                if available is None:
                    available = panel.source_picker.available_rooms()
                rooms.update(available.keys() & selected)
            binding = bindings.get(cell)
            merge_key = frozenset(rooms) or (binding if isinstance(binding, UnassignedGroup) else None)
            areas.append(([cell], QRect(rectangles[cell]), merge_key))
        gap = self.wall.grid.spacing() if gap is None else gap
        join_adjacent_panes(areas, rectangles, gap, main_cells=self.sources.main_cells())
        self.groups = {}
        visible = dict(widgets)
        for cell, rect in rectangles.items():
            if cell in self.panels:
                self.wall_widget(self.panels[cell]).setGeometry(rect)
        for cells, rect, _ in areas:
            # Keep an existing message document when an adjacent pane is added.
            keeping = [cell for cell in cells if self.panels[cell] in previous and
                       getattr(self.panels[cell], '_linked_room_id', '') == primary_ids[cell]]
            docked = next((cell for cell in cells if self.panels[cell] is self._docking_panel), None)
            leader = (docked if docked is not None else
                      max(keeping or cells, key=lambda cell: (rectangles[cell].bottom(), rectangles[cell].right())))
            self.groups[leader] = tuple(sorted(cells))
            self.wall_widget(self.panels[leader]).setGeometry(rect)
            for cell in cells:
                if cell != leader:
                    visible.pop(cell, None)
        active = set(visible.values())
        for widget in self.wall_widgets():
            widget.setVisible(widget in active)
        self.wall._sync_danmaku_controls()
        self.wall.sync_sc_placement()
        return visible

    def prepare(self):
        from .danmaku_widgets import DanmakuPanel
        cells = sorted(self.bindings())
        unavailable = {panel for panel, floating in self.floating.items()
                       if floating.cell is None or floating.released}
        while len(self.all_panels()) - len(unavailable) < len(cells):
            panel = DanmakuPanel(self.wall)
            panel.hide()
            self.extra.append(panel)
            self.wall.danmakuPanelCreated.emit(panel)
        retained = {cell: panel for cell, panel in self.panels.items() if cell in cells and panel not in unavailable}
        if not self.custom:
            retained = {cell: self.wall.danmaku for cell in cells}
        available = iter(panel for panel in self.all_panels() if panel not in retained.values() and panel not in unavailable)
        self.panels = {cell: retained[cell] if cell in retained else next(available) for cell in cells}
        for panel in self.all_panels():
            self._install_panel_menu(panel)
            cell = next((cell for cell, item in self.panels.items() if item is panel), None)
            panel.setProperty('paneCell', cell if self.custom else None)
            if panel not in self.panels.values() and panel in self.floating and panel not in unavailable:
                self._detach_window(panel)
            if panel not in self.panels.values() and panel not in self.floating:
                # Recycled widgets no longer own a cell's room selection.
                mix = panel.source_picker.mix
                mix.selected = mix.active = ()
                mix.send_room_id = ''
                panel.hide()

    def _install_panel_menu(self, panel):
        if panel.property('paneMenuInstalled'):
            return
        from .pane_source_picker import SourcePicker
        from .sidebar_navigation import NavigationButton
        panel.source_picker = SourcePicker(panel, self)
        panel.float_button = NavigationButton('弹出弹幕栏', 'pip', panel.header)
        panel.float_button.setFixedSize(24, 24)
        panel.float_button.clicked.connect(lambda: self.toggle_floating(panel))
        layout = panel.header.layout()
        layout.insertWidget(layout.indexOf(panel.source_picker.mix_button), panel.float_button)
        panel.float_button.hide()
        panel.header.setContextMenuPolicy(Qt.CustomContextMenu)
        panel.header.customContextMenuRequested.connect(
            lambda point: self.menu(panel, panel.header.mapToGlobal(point)))
        panel.body.setContextMenuPolicy(Qt.CustomContextMenu)
        panel.body.customContextMenuRequested.connect(
            lambda point: self.menu(panel, panel.body.viewport().mapToGlobal(point)))
        panel.roomDropped.connect(lambda rid: self.room_dropped(panel, rid))
        panel.tileDropped.connect(lambda rid, point: self.tile_dropped(panel, rid, point))
        panel.setProperty('paneMenuInstalled', True)

    def open_for_tile(self, tile, *, position=None):
        if not tile.isVisible() or not tile.room.get('room_id'):
            return
        pinned = self.wall.fullscreen_tile is tile
        for panel, floating in self.floating.items():
            if self.target(panel) is tile:
                if panel in self._pending_returns:
                    self._pending_returns.remove(panel)
                    floating.window.attach_panel(panel)
                floating.window.select_panel(panel)
                if pinned:
                    floating.window.pin.setChecked(True)
                floating.window.show()
                floating.window.raise_()
                floating.window.activateWindow()
                return
        for panel in self.rendered():
            if panel.isVisible() and self.target(panel) is tile:
                self.toggle_floating(panel, pinned=pinned, position=position)
                return

        from .danmaku_widgets import DanmakuPanel
        panel = DanmakuPanel(self.wall)
        self._install_panel_menu(panel)
        self.wall.danmakuPanelCreated.emit(panel)
        size = tile.size().boundedTo(QSize(360, 480))
        window = self._open_window(panel, None, QRect(tile.mapToGlobal(QPoint()), size), {}, tile,
                                   position=position)
        window.pin.setChecked(pinned)
        window.show()
        self.wall.floatingDanmakuChanged.emit()

    def toggle_floating(self, panel, *, pinned=False, position=None):
        if panel in self.floating:
            self.return_floating(panel)
            return
        cell = self.panel_cell(panel)
        if cell is None or not panel.isVisible():
            return
        from .danmaku_float_window import DanmakuFloatSlot
        owner = self.wall.window()
        reuse = not self.wall.free_page and bool(getattr(owner, 'settings', {}).get('danmaku_float_reuse_cell', False))
        bindings = self.bindings()
        group = self.cells_for(cell)
        released = {index: bindings[index] for index in group} if reuse else {}
        rect = QRect(panel.mapToGlobal(QPoint()), panel.size())
        slot = None if reuse else DanmakuFloatSlot(self.wall, lambda: self.return_floating(panel))
        window = self._open_window(panel, cell, rect, released, self.target(panel), slot, () if reuse else group,
                                   position=position)
        if released:
            self.apply({index: source for index, source in bindings.items() if index not in released})
        else:
            self.wall.relayout(force=True)
        window.pin.setChecked(pinned)
        window.show()
        self.wall.paneConfigurationChanged.emit()

    def _open_window(self, panel, cell, rect, released, source, slot=None, reserved=(), *, position=None):
        window = self._create_floating_window(rect, position=position)
        border = self.wall._pane_borders.pop(panel, None)
        if border is not None:
            border.hide()
            border.deleteLater()
        self.floating[panel] = FloatingPane(window, slot, cell, released, source, reserved)
        self._set_float_button(panel, True)
        # Return the composer to the source tile before reparenting its chat panel.
        self.wall._sync_danmaku_controls()
        window.attach_panel(panel)
        return window

    def _create_floating_window(self, rect, *, position=None):
        from .danmaku_float_window import DanmakuFloatWindow
        window = DanmakuFloatWindow(self.wall.window(), self, rect, position=position)
        window.returnRequested.connect(lambda: self._return_window(window))
        tile = self.wall.fullscreen_tile
        if tile is not None:
            window.set_fullscreen_owner(tile.window())
        return window

    def floating_windows(self):
        return tuple(dict.fromkeys(entry.window for entry in self.floating.values()))

    def set_floating_fullscreen_owner(self, owner):
        for window in self.floating_windows():
            window.set_fullscreen_owner(owner)

    def move_floating_tab(self, panel, destination, index):
        source = self.floating[panel].window
        if source is destination:
            original = source.tabs.panels().index(panel)
            source.tabs.moveTab(original, index - int(index > original))
            source.select_panel(panel)
            return
        scroll = panel.scroll_control.scroll_state()
        source.release_panel(panel, self.wall)
        self.floating[panel].window = destination
        destination.attach_panel(panel, index)
        panel.scroll_control.restore_scroll_state(scroll)
        self._discard_empty_window(source)
        destination.show()
        destination.raise_()
        destination.activateWindow()

    def split_floating_tab(self, panel, position):
        source = self.floating[panel].window
        if source.tabs.count() > 1:
            rect = QRect(position - QPoint(24, 16), source.size())
            self.move_floating_tab(panel, self._create_floating_window(rect), 0)

    def floating_dock_available(self):
        wall = self.wall
        return (not wall.free_page and wall.fullscreen_tile is None and not wall._fullscreen_layout_pending
                and wall.picture_in_picture_tiles is None and bool(wall._cells()))

    def _floating_dock_target(self, point):
        if not self.floating_dock_available():
            return None
        wall = self.wall
        tiles = self.cell_tiles()
        bindings = self.bindings()
        target = next(((cell, tile.geometry(), None) for cell, tile in tiles.items()
                       if cell not in bindings and tile.isVisible() and tile.geometry().contains(point)), None)
        if target is None and wall.snap_grid.interactive():
            target = wall.snap_grid.floating_chat_target(point)
        if target is not None:
            cell, _, _ = target
            tile = tiles.get(cell)
            if tile is not None and cell not in bindings:
                host = wall.window()
                session = host.recorder.sessions.get(tile)
                if not (session is not None and session.recording) and not host._pending_capture.get(tile):
                    return target
        return None

    def _released_cells(self, panel):
        return {index for index in self.floating[panel].reserved
                if self.panels.get(index) is panel or self.panels.get(index) not in self.floating}

    def show_floating_dock(self, panel, point):
        grid = self.wall.snap_grid
        target = self._floating_dock_target(point)
        if target is not None or grid.interactive():
            rect = target[1] if target is not None else None
            if target is not None and self.wall.layout_id == layouts.ASPECT_GRID:
                cell, _, planned = target
                chat = (set(self.bindings()) - self._released_cells(panel)) | {cell}
                cells = planned or grid.cells()
                rect = grid.geometry([cells[cell]], layout=cells, chat=chat)[0]
            grid.present_drag_guide(grid.drag_units() if grid.interactive() else (), rect)
        else:
            grid.hide_drag_guide()

    def dock_floating_tab(self, panel, point):
        target = self._floating_dock_target(point)
        if target is None or panel not in self.floating:
            return False
        cell, _, grid_cells = target
        source = self.target(panel) or -1
        scroll = panel.scroll_control.scroll_state()
        bindings = dict(self.bindings())
        for index in self._released_cells(panel):
            bindings.pop(index, None)
            self.panels.pop(index, None)
        self._detach_window(panel)
        if panel is not self.wall.danmaku and panel not in self.extra:
            self.extra.append(panel)
        self.panels[cell] = panel
        bindings[cell] = source
        if grid_cells is not None:
            self.wall.snap_grid.set_cells(grid_cells)
        self._docking_panel = panel
        try:
            self.apply(bindings)
        finally:
            self._docking_panel = None
        panel.scroll_control.restore_scroll_state(scroll)
        if grid_cells is not None:
            self.wall.layoutRatiosChanged.emit()
        self.wall.paneConfigurationChanged.emit()
        return True

    def _return_window(self, window):
        for panel in window.tabs.panels():
            self.return_floating(panel)

    def _discard_empty_window(self, window):
        if not window.tabs.count() and window not in self.floating_windows():
            window.deleteLater()

    @staticmethod
    def _set_float_button(panel, floating):
        button = panel.float_button
        button.kind = 'close' if floating else 'pip'
        label = '关闭弹幕浮窗' if floating else '弹出弹幕栏'
        button.setToolTip(label)
        button.setAccessibleName(label)
        button.update()

    def _detach_window(self, panel):
        floating = self.floating.pop(panel)
        for controls in floating.senders.values():
            controls.shutdown()
        panel.set_composer_controls_visible(False)
        self._pending_returns.discard(panel)
        floating.window.release_panel(panel, self.wall)
        self._set_float_button(panel, False)
        if floating.slot is not None:
            self.wall._pane_borders.pop(floating.slot, None)
            floating.slot.hide()
            floating.slot.deleteLater()
        self._discard_empty_window(floating.window)
        return floating

    def return_floating(self, panel, *, notify=True):
        if panel not in self.floating:
            return
        if notify and self.floating[panel].cell is not None and self.wall._fullscreen_layout_pending:
            # Fullscreen keeps a snapshot of wall widgets until its original layout returns.
            self._pending_returns.add(panel)
            self.floating[panel].window.release_panel(panel, self.wall)
            return
        floating = self._detach_window(panel)
        if floating.cell is None:
            panel.deleteLater()
            self.wall._sync_danmaku_controls()
            if notify:
                self.wall.floatingDanmakuChanged.emit()
            return
        bindings = self.bindings()
        tiles = self.cell_tiles()
        keep_video = notify and getattr(self.wall.window(), 'settings', {}).get('danmaku_float_keep_video_slots', False)
        if floating.released and not keep_video and all(
                cell not in bindings and cell in tiles and not tiles[cell].room.get('room_id')
                for cell in floating.released):
            self.panels[floating.cell] = panel
            self.apply({**bindings, **floating.released})
        elif floating.released:
            self.wall._sync_danmaku_controls()
            if notify:
                self.wall.floatingDanmakuChanged.emit()
            return
        else:
            self.wall.relayout(force=True)
        if notify:
            self.wall.paneConfigurationChanged.emit()

    def return_all_floating(self):
        for panel in tuple(self.floating):
            self.return_floating(panel, notify=False)

    def finish_pending_returns(self):
        for panel in tuple(self._pending_returns):
            self.return_floating(panel)
        if self._layout_changed_in_fullscreen:
            self._layout_changed_in_fullscreen = False
            self.wall.relayout(force=True)

    def refresh_sources(self, *, avatar_rooms=None):
        # Cache batches only change faces. A newly assigned panel gets a full
        # refresh from sync_danmaku, using the latest images from the sidebar.
        if avatar_rooms is not None and avatar_rooms.isdisjoint(
                str(tile.room.get('room_id')) for tile in self.wall.tiles):
            return
        for panel in self.all_panels():
            if (avatar_rooms is not None and panel not in self.panels.values()
                    and panel not in self.floating and panel.isHidden()):
                continue
            if hasattr(panel, 'source_picker'):
                panel.source_picker.refresh()
            entry = self.floating.get(panel)
            if entry is not None and panel not in self._pending_returns:
                entry.window.tabs.refresh_source(panel)

    def apply(self, bindings, *, exchange=None):
        wall = self.wall
        previous = self.bindings()
        if wall.free_page:
            if bindings.keys() != previous.keys() or exchange:
                raise ValueError('请在自由布局编辑器中调整格子类型和位置')
            wall.free_page = wall.free_page.rebind(bindings, wall.tiles)
            wall.free_layouts.applied[wall.layout_id] = wall.free_page
            wall._sync_danmaku_controls()
            wall.layoutRatiosChanged.emit()
            return
        layout_changed = not self.custom or set(bindings) != set(previous)
        old = dict(self.cell_tiles())
        if not self.custom and wall._danmaku_cell is not None:
            # Give the legacy chat position its own empty backing video slot once.
            cell = wall._danmaku_cell
            tile = wall._make_tile({})
            old[cell] = tile
            active = [old[index] for index in sorted(old)]
            wall.tiles = active + [item for item in wall.tiles if item not in active]
        if exchange is not None:
            first, second = (wall.tiles.index(old[cell]) for cell in exchange)
            wall.tiles[first], wall.tiles[second] = wall.tiles[second], wall.tiles[first]
        for leader, cells in self.groups.items():
            panel = self.panels.get(leader)
            if panel is None or panel in self.floating or leader not in previous or leader in bindings:
                continue
            remaining = next((cell for cell in cells if cell in bindings and cell in previous
                              and bindings[cell] is previous[cell]), None)
            if remaining is not None:
                # Keep the visible message document when the clicked part was its original cell.
                # The surviving cell may use a different primary for the same room set.
                panel.source_picker.mix.selected = self.panels[remaining].source_picker.mix.selected
                self.panels[remaining] = self.panels.pop(leader)
        self.settings[wall.layout_id] = dict(bindings)
        self.sources.main_cells().intersection_update(bindings)
        self.prepare()
        if wall._fullscreen_layout_pending:
            # Keep the fullscreen visibility snapshot intact while changing sources.
            if layout_changed:
                self._layout_changed_in_fullscreen = True
            wall._sync_danmaku_controls()
        elif layout_changed:
            wall.relayout(force=True)
        else:
            widgets = self.arrange(self.rectangles, wall._preset_widgets())
            wall._sync_pane_borders(widgets, self.dividers)

    def swap_sources(self, first, second, *, hot=False):
        self.sources.swap(first, second, hot)
        if hot:
            return
        for floating in self.floating.values():
            if floating.source is first:
                floating.source = second
            elif floating.source is second:
                floating.source = first
        released = (floating.released for floating in self.floating.values())
        for bindings in released:
            for cell, tile in list(bindings.items()):
                if tile is first:
                    bindings[cell] = second
                elif tile is second:
                    bindings[cell] = first

    def convert_free_video(self, cell):
        wall = self.wall
        page = wall.free_page.video_as_chat(cell)
        wall.window()._clear_tile_room(wall.tiles[cell])
        wall._cancel_border_drag()
        # Keep the backing tile behind active video slots, as in a smaller free layout.
        tile = wall.tiles.pop(cell)
        wall.tiles.insert(page.video_count, tile)
        tile.hide()
        wall.layout_control.commit_free_page(page)
        return self.panels.get(len(page.panes) - 1)

    def convert_free_chat(self, cell):
        wall = self.wall
        if not wall.free_page or cell not in wall.free_page.sources:
            return
        try:
            page = wall.free_page.chat_as_video(cell)
        except ValueError as error:
            wall.window()._show_notice(str(error), kind='warning')
            return
        wall._cancel_border_drag()
        # commit_free_page shifts every chat by one for the newly added video slot.
        self.remap_free_panels({i: i - int(i > cell) for i in wall.free_page.sources if i != cell})
        wall.layout_control.commit_free_page(page)

    def expand_picker(self, cell):
        panel = self.panels.get(cell)
        if panel is not None:
            picker = panel.source_picker
            QTimer.singleShot(0, picker, lambda: picker.set_expanded(True)
                              if self.panels.get(cell) is panel and panel.isVisible() else None)

    def remap_free_panels(self, cells):
        for panel, entry in tuple(self.floating.items()):
            if entry.cell is not None:
                if entry.cell not in cells:
                    self.return_floating(panel, notify=False)
                else:
                    entry.cell = cells[entry.cell]
                    entry.reserved = tuple(cells[cell] for cell in entry.reserved if cell in cells)
        self.panels = {cells[cell]: panel for cell, panel in self.panels.items() if cell in cells}

    def shift_free_video_slots(self, count):
        self.panels = {cell + count: panel for cell, panel in self.panels.items()}
        for entry in self.floating.values():
            if entry.cell is not None:
                entry.cell += count
                entry.reserved = tuple(cell + count for cell in entry.reserved)

    def can_drag_to_tile(self, panel, tile):
        cell, destination = self.panel_cell(panel), self.cell_for_tile(tile)
        if cell is None or destination is None or destination in self.bindings():
            return False
        if self.wall.free_page:
            return self._free_exchange(cell, destination) is not None
        return True

    def _free_exchange(self, cell, destination):
        if destination is None or self.panels.get(cell) in self.floating:
            return None
        wall = self.wall
        displayed = wall.layout_control.free_presentation(wall._corner_area())
        if candidate := displayed.exchanged(cell, destination):
            return candidate, displayed is not wall.free_page
        return None

    def move(self, cell, tile):
        wall = self.wall
        destination = self.cell_for_tile(tile)
        if wall.free_page:
            if exchange := self._free_exchange(cell, destination):
                candidate, collapsed = exchange
                wall._cancel_border_drag()
                wall.layout_control.commit_free_geometry(candidate, collapsed=collapsed)
            return
        bindings = dict(self.bindings())
        if cell not in bindings or destination is None or destination in bindings:
            return
        source = bindings.pop(cell)
        if cell in self.sources.main_cells():
            self.sources.mark_main([cell], False)
            self.sources.mark_main([destination], True)
        bindings[destination] = (self.target(self.panels[cell]) or -1) if source is None else source
        if len(self.cells_for(cell)) == 1:
            self.panels[destination] = self.panels.pop(cell)
        self.apply(bindings, exchange=(cell, destination))
        self.wall.paneConfigurationChanged.emit()

    def tile_drop_swaps(self, panel):
        key = 'danmaku_drag_linked_swap' if self.target(panel) is not None else 'danmaku_drag_unlinked_swap'
        settings = getattr(self.wall.window(), 'settings', {})
        return not self.wall.free_page and panel not in self.floating and settings.get(key, False)

    def tile_dropped(self, panel, room_id, point):
        bindings = self.bindings()
        tile = next((tile for cell, tile in self.cell_tiles().items()
                     if cell not in bindings and str(tile.room.get('room_id') or '') == room_id), None)
        if tile is None:
            return
        if self.tile_drop_swaps(panel):
            if (cell := self.cell_at(panel, point)) is not None:
                self.move(cell, tile)
        else:
            self.choose_source(panel, tile)

    def room_dropped(self, panel, room_id):
        source = next((tile for tile in self.cell_tiles().values()
                       if str(tile.room.get('room_id') or '') == str(room_id)), None)
        if source is not None and not is_live_danmaku_source(source.room):
            return
        if not self.custom and panel not in self.floating:
            self.wall._on_danmaku_room_dropped(room_id)
            return
        if source is None or self.cell_for_tile(source) in self.bindings():
            return
        self.choose_source(panel, source)

    def _sync_group_selection(self, panel, source):
        # A merged pane has one visible picker, even if its cells had different primaries.
        cell = self.panel_cell(panel)
        members = [self.panels[i] for i in self.cells_for(cell)] if cell is not None else [panel]
        extras = panel.source_picker.mix.selected if source != -1 else ()
        for member in members:
            member.source_picker.mix.selected = extras
        return members

    def choose_source(self, panel, source, *, mixed=False):
        if source not in (None, -1) and not is_live_danmaku_source(source.room):
            return
        members = self._sync_group_selection(panel, source)
        if mixed and all(self.target(member) is source for member in members):
            return
        floating = self.floating.get(panel)
        if floating is not None and (floating.cell is None or floating.released):
            floating.source = source
            if floating.released:
                floating.released = dict.fromkeys(floating.released, source)
            self.wall._sync_danmaku_controls()
            if floating.cell is None:
                self.wall.floatingDanmakuChanged.emit()
            else:
                self.wall.paneConfigurationChanged.emit()
        elif (cell := self.panel_cell(panel)) is not None:
            self.request(cell, source)

    def commit_source_drag(self, origin, targets, source):
        before = self.bindings()
        bindings = dict(before)
        cells = set()
        joinable = set()
        changed_floats = set()
        docked_floats = {}
        for panel in targets:
            self._sync_group_selection(panel, source)
            floating = self.floating.get(panel)
            if floating is not None and (floating.cell is None or floating.released):
                if floating.source != source:
                    floating.source = source
                    floating.released = dict.fromkeys(floating.released, source)
                    changed_floats.add(panel)
            elif (cell := self.panel_cell(panel)) is not None:
                group = self.cells_for(cell)
                cells.update(group)
                if floating is None:
                    joinable.update(group)
                else:
                    docked_floats[panel] = group

        tiles = self.cell_tiles()
        replaced = {tiles[cell] for cell in cells if cell in tiles and before[cell] != source
                    and tiles[cell] is not source}
        for cell, old in before.items():
            if cell in cells:
                if source != -1 or not isinstance(old, UnassignedGroup):
                    bindings[cell] = source
            elif old in replaced:
                bindings[cell] = -1

        if source == -1 and joinable:
            origin_cell = self.panel_cell(origin)
            if origin_cell is not None and origin not in self.floating:
                joinable.update(self.cells_for(origin_cell))
            areas = [([cell], self.rectangles[cell], True) for cell in sorted(joinable)
                     if cell in self.rectangles]
            for joined, _, _ in join_adjacent_panes(areas, self.rectangles, self.wall.grid.spacing()):
                if len(joined) > 1:
                    key = bindings[joined[0]]
                    if not isinstance(key, UnassignedGroup) or any(bindings[cell] != key for cell in joined):
                        key = UnassignedGroup(uuid4().hex)
                        bindings.update(dict.fromkeys(joined, key))

        changed_cells = {cell for cell in bindings if bindings[cell] != before[cell]}
        changed_cells.update(self.sources.mark_main(cells, False))
        if changed_cells:
            self.apply(bindings)
            changed_floats.update(panel for panel, group in docked_floats.items()
                                  if changed_cells.intersection(group))
        elif changed_floats:
            self.wall._sync_danmaku_controls()
        if changed_cells or changed_floats:
            self.wall.paneConfigurationChanged.emit()
        return changed_cells, changed_floats

    def menu(self, panel, point):
        if panel in self.floating:
            menu = QMenu(panel)
            menu.addAction('关闭弹幕浮窗', lambda: self.return_floating(panel))
            menu.exec(point)
            menu.deleteLater()
        elif (cell := self.cell_at(panel, point)) is not None:
            self.open_menu(cell, point)

    def create_menu(self, cell):
        menu = QMenu(self.wall)
        if (page := self.wall.free_page) is not None:
            if cell in page.sources:
                menu.addAction('切换为画面', lambda: self.convert_free_chat(cell))
            if cell in page.sources and not page.panes[cell].locked:
                exchange = self.free_exchange_menu(cell, menu)
                if not exchange.isEmpty():
                    menu.addMenu(exchange)
        elif cell in range(len(self.wall._cells())) and cell in self.bindings():
            label = '移除弹幕格' if self.wall.snap_grid.size else '切换为画面'
            menu.addAction(label, lambda: self.request(cell, video=True))
        if cell in self.bindings():
            follow = menu.addAction('跟随主画面')
            follow.setCheckable(True)
            follow.setChecked(cell in self.sources.main_cells())
            follow.triggered.connect(lambda enabled: self.follow_main(cell, enabled))
        return menu

    def follow_main(self, cell, enabled):
        if cell not in self.panels:
            return
        panel = self.panels[cell]
        panel.source_picker.mix.selected = ()
        self.sources.mark_main([cell], enabled)
        self.wall.paneApplyRequested.emit({**self.bindings(), cell: self.target(panel) or -1})

    def free_exchange_menu(self, cell, parent):
        page = self.wall.layout_control.free_presentation(self.wall._corner_area())
        exchange = QMenu('与画面格换位', parent)
        for i, tile in self.cell_tiles().items():
            if page.exchanged(cell, i) is not None:
                pane = page.panes[i]
                name = tile.room.get('uname') or tile.room.get('label') or ''
                label = f'{pane.label} · {name}' if name else pane.label
                exchange.addAction(label, lambda tile=tile: self.move(cell, tile))
        return exchange

    def request(self, cell, source=None, *, video=False):
        if not video and source not in (None, -1) and not is_live_danmaku_source(source.room):
            return
        bindings = dict(self.bindings())
        if video:
            bindings.pop(cell, None)
        else:
            cells = self.cells_for(cell) if cell in bindings else (cell,)
            self.sources.mark_main(cells, False)
            for index in cells:
                replaced = self.cell_tiles().get(index)
                # A source replaced by a chat pane becomes unlinked, never silently retargeted.
                for other, target in list(bindings.items()):
                    if replaced is not None and target is replaced:
                        bindings[other] = -1
                bindings[index] = source
        self.wall.paneApplyRequested.emit(bindings)

    def open_menu(self, cell, point):
        menu = self.create_menu(cell)
        if not menu.isEmpty():
            menu.exec(point)
        menu.deleteLater()
