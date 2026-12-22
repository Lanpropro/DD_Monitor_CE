"""Video wall layout geometry, ratios and resize settlement; WallGrid owns all mutable state."""
from dataclasses import replace
from itertools import accumulate, pairwise
import math
from PySide6.QtCore import QRect, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QRegion
from . import layouts, resize_layout, theme
from .free_layout import CollapsedLayout
from .tile_widgets import Tile


class WallLayout:
    def __init__(self, host):
        self.host = host

    def relayout_live_switch(self):
        wall = self.host
        wall._switching_live = sum(tile._player_active and tile.isVisible() for tile in wall.tiles) > 1
        try:
            wall.relayout(force=True)
        finally:
            wall._switching_live = False

    def defer_switch_restack(self, tile):
        wall = self.host
        if not wall._switching_live or not tile._player_active or tile._overlay_visible or tile.underMouse():
            return False
        # All hit boxes and video clips are already at their final coordinates.
        # Resizing sibling HWNDs preserves their order. Repair one idle pane per frame.
        wall._pending_restacks[tile] = None
        if not wall._restack_timer.isActive():
            wall._restack_timer.start()
        return True

    def restack_next_tile(self):
        wall = self.host
        while wall._pending_restacks:
            tile = next(iter(wall._pending_restacks))
            del wall._pending_restacks[tile]
            if tile in wall.tiles and tile.isVisible():
                tile.raise_overlays()
                break
        if not wall._pending_restacks:
            wall._restack_timer.stop()

    def capacity(self) -> int:
        """当前布局能放几路；自动布局返回 0（格子数跟着房间数走）。"""
        host = self.host
        if host.layout_id == "auto":
            return 0
        return len(host._cell_order())

    def cells(self) -> list:
        host = self.host
        if host.free_page:
            return host.free_page.cells
        layout = layouts.BY_ID.get(host.layout_id)
        if not layout or not layout.get("spec"):
            return []
        return layout["spec"][2]

    def cell_order(self) -> list[int]:
        """画面格子依次用哪些 cell（跳过弹幕占的那一格）。"""
        host = self.host
        if host.free_page:
            return list(range(host.free_page.video_count))
        cells = host._cells()
        if host.pane_danmaku.custom:
            return list(range(len(cells)))
        return [index for index in range(len(cells)) if index != host._danmaku_cell]

    def main_index(self) -> int | None:
        """当前布局里"主画面"是第几路画面（弹幕格不算）；等分布局返回 None。"""
        host = self.host
        cells = host._cells()
        order = host._cell_order()
        if not cells or not order:
            return None
        if host.snap_grid.size:
            cells = host.snap_grid.cells()
            occupied = host.snap_grid.occupied()
            cells = [cell if index in occupied else None for index, cell in enumerate(cells)]
        areas = [0 if not cells[cell] or cell in host.pane_danmaku.bindings() else cells[cell][2] * cells[cell][3]
                 for cell in order]
        if len(set(areas)) <= 1:
            return None
        return areas.index(max(areas))

    def cell_of(self, tile: Tile):
        """这一路画面用的是哪个 cell（排查布局问题时用）。"""
        host = self.host
        order = host._cell_order()
        try:
            index = host.tiles.index(tile)
        except ValueError:
            return None
        cells = host._cells()
        if not cells or index >= len(order):
            return None
        return (host.snap_grid.cells() if host.snap_grid.size else cells)[order[index]]

    def danmaku_geometry_cell(self):
        """弹幕格当前用的 cell。"""
        host = self.host
        cells = host._cells()
        if host._danmaku_cell is None or not cells:
            return None
        return cells[host._danmaku_cell]

    def auto_columns(self, *, column_selector) -> int:
        host = self.host
        best_columns = column_selector
        height = max(host.height(), 1)
        count = len(host.tiles)
        if host._columns > 0 and height == host._last_height and count == host._last_count:
            return host._columns          # 只有宽度变化（收起侧栏）时保持原布局
        host._last_height = height
        host._last_count = count
        return best_columns(count, max(host.width(), 1), height)

    def relayout(self, force: bool = False) -> None:
        host = self.host
        if host.picture_in_picture_tiles is not None:
            host._relayout_picture_in_picture()
            return
        if host._fullscreen_layout_pending:
            return
        host.pane_danmaku.prepare()
        host.sync_sc_placement()
        if host._sidebar_animating:
            return
        if force:
            host._relayout_timer.stop()
            host._resize_timer.stop()
            host._resize_pending = False
        host.ensure_slots()          # 按布局补空位
        host._sync_danmaku_controls()
        if not host.tiles and not host.free_page:
            return
        layout = layouts.BY_ID.get(host.layout_id)     # 老配置可能存着已经删掉的布局
        spec = None if layout is None else layout.get("spec")
        if not force and spec is None and not host.free_page:
            # 自动模式：列数没变就不用重排
            if host._auto_columns() == host._columns:
                return
        manual = host.fullscreen_tile is None and (host.free_page is not None or spec is not None)
        host._clear(keep_borders=manual)
        if not manual:
            for widget in host.pane_danmaku.wall_widgets():
                widget.hide()

        if host.fullscreen_tile is not None:
            for tile in host.tiles:
                if tile is host.fullscreen_tile:
                    host.grid.addWidget(tile, 0, 0)
                    tile.setVisible(True)
                else:
                    tile.setVisible(False)
            host.grid.setColumnStretch(0, 1)
            host.grid.setRowStretch(0, 1)
            return

        if host.free_page:
            self.relayout_free(apply_visibility=True)
            return

        if host.layout_id == "corner":
            host._relayout_corner(apply_visibility=True)
            return

        if spec is None:
            columns = host._auto_columns()
            host._columns = columns
            for index, tile in enumerate(host.tiles):
                host.grid.addWidget(tile, index // columns, index % columns)
                tile.setVisible(True)
            for column in range(columns):
                host.grid.setColumnStretch(column, 1)
            for row in range(math.ceil(len(host.tiles) / columns)):
                host.grid.setRowStretch(row, 1)
            return

        host._relayout_preset(apply_visibility=True)

    def layout_ratios(self) -> dict:
        host = self.host
        return {identifier: {key: list(values) for key, values in ratios.items()}
                for identifier, ratios in host._layout_ratios.items() if ratios}

    def free_presentation(self, area):
        host = self.host
        page = host.free_page
        sidebar = getattr(host.window(), 'sidebar', None)
        if page is None or sidebar is None or not sidebar.collapsed or area.isEmpty():
            return page
        portrait = layouts.is_portrait_layout(host.layout_id)
        width, height = area.width(), area.height()
        expanded = sidebar.presentation_control.collapse.wall_size_for((width, height), False)
        return page.for_collapsed(width, height, portrait, expanded[0] / expanded[1])

    def sidebar_collapse_changed(self, _collapsed):
        self.host._free_wheel_steps.clear()
        if self.host.free_page and self.host.fullscreen_tile is None:
            self.host._cancel_border_drag()
            self.relayout_free()
            if self.host.pane_danmaku.sources.main_cells() and self.host.pane_danmaku.sources.refresh():
                self.host.paneConfigurationChanged.emit()

    def wheel_free_at(self, point, step, height_only):
        wall = self.host
        # Overlay chat panes own the pointer before the video underneath.
        widgets = wall._preset_widgets()
        cell = next((i for i in reversed(widgets) if widgets[i] is not None and widgets[i].isVisible()
                     and widgets[i].geometry().contains(point)), None)
        if cell is None:
            return False
        zoom = wall._border_interaction.zoom
        if cell in zoom.layers:
            return True
        panel = wall.pane_danmaku.panels.get(cell)
        if panel is not None:
            if not height_only or panel in wall.pane_danmaku.floating:
                return False
            step = -step  # Chat extends on wheel-down, opposite to video height.
        area = wall._corner_area()
        previous = wall.free_page
        page = self.free_presentation(area)
        collapsed = page is not previous
        # Retrace consecutive wheel steps exactly, even when a boundary
        # changed the growing corner. Never undo unrelated layout edits.
        history = wall._free_wheel_steps
        key = (wall.layout_id, cell, id(widgets[cell]), collapsed, height_only, area.size())
        if history:
            last_key, direction, before, after = history[-1]
            if last_key != key or after is not previous:
                history.clear()
            elif direction == -step:
                history.pop()
                self.commit_free_page(before)
                return True
        candidate = page.wheel_resized(cell, step, height_only=height_only)
        if candidate != page and next(zoom.conflicts(candidate), None) is None:
            self.commit_free_geometry(candidate, collapsed=collapsed)
            history.append((key, step, previous, wall.free_page))
            del history[:-32]
        return True

    def commit_free_geometry(self, page, *, collapsed):
        if collapsed:
            area = self.host._corner_area()
            aspect = page.aspect or area.width() / area.height()
            page = replace(self.host.free_page, collapsed=CollapsedLayout.from_panes(aspect, page.panes))
        self.commit_free_page(page)

    def _replace_template_slots(self, target, rooms):
        """Reuse the same native players for all surviving pane numbers."""
        wall = self.host
        host, page = wall.window(), wall.free_page
        by_number = {p.number: tile for p, tile in zip(page.panes[:page.video_count], wall.tiles)}
        parked = wall.tiles[page.video_count:]
        assigned = [by_number.pop(p.number, None) or wall._make_tile({})
                    for p in target.panes[:target.video_count]]
        for tile in by_number.values():
            host._clear_tile_room(tile)
            if tile in host.recorder.sessions:
                tile.hide()
                host._preset_retired_tiles.add(tile)
            else:
                wall._drop_tile(tile)
        wall.tiles[:] = assigned + parked
        # Restore before paneConfigurationChanged synchronizes playback and chat.
        for pane, tile in zip(target.panes, assigned):
            if pane.number in rooms:
                room, volume, channel, muted = rooms[pane.number]
                tile.set_volume(volume)
                tile.set_audio_channel(channel)
                tile.set_muted(muted)
                rid = str(room.get('room_id') or '')
                if rid and not host._tile_of(rid):
                    tile.set_room(room)
        cells = {(p.kind, p.number): i for i, p in enumerate(target.panes)}
        wall.pane_danmaku.remap_free_panels({i: cells[p.kind, p.number] for i, p in enumerate(page.panes)
                                           if (p.kind, p.number) in cells})

    def commit_free_page(self, page, *, template_rooms=None):
        wall = self.host
        previous = wall.free_page
        if previous == page:
            return
        video_delta = page.video_count - previous.video_count
        if template_rooms is not None:
            self._replace_template_slots(page, template_rooms)
        elif video_delta:
            # New empty cells must not inherit hidden occupied players.
            for index in range(previous.video_count, page.video_count):
                tile = next((tile for tile in wall.tiles[index:] if not tile.room.get('room_id')), None)
                if tile is None:
                    tile = wall._make_tile({})
                wall.tiles.remove(tile)
                wall.tiles.insert(index, tile)
            wall.pane_danmaku.shift_free_video_slots(video_delta)
        wall.free_page = wall.free_layouts.applied[wall.layout_id] = page
        if template_rooms is not None or video_delta or len(page.panes) != len(previous.panes):
            wall.relayout(force=True)
            wall.paneConfigurationChanged.emit()
        else:
            self.relayout_free()
            if (page.sources != previous.sources or
                    wall.pane_danmaku.sources.main_cells() and wall.pane_danmaku.sources.refresh()):
                wall._sync_danmaku_controls()
                wall.paneConfigurationChanged.emit()
        wall.layoutRatiosChanged.emit()

    def delete_free_selection(self, cells):
        wall = self.host
        host = wall.window()
        previous = wall.free_page
        videos = {cell: wall.tiles[cell] for cell in sorted(cells) if cell < previous.video_count}
        occupied = {cell: tile for cell, tile in videos.items() if tile.room.get('room_id') or tile in host.players}
        if not host.room_preset_control.confirm_removed_recordings(occupied.values(), '移除画面'):
            return False
        for tile in occupied.values():
            host._clear_tile_room(tile)
        cells = cells - occupied.keys()
        if not cells:
            wall.paneConfigurationChanged.emit()
            return True
        removed = [tile for cell, tile in videos.items() if cell in cells]
        keep = {cell: index for index, cell in enumerate(i for i in range(len(previous.panes))
                                                        if i not in cells)}
        sources = {previous.panes[i].number for i in cells if i < previous.video_count}
        panes = [pane for index, pane in enumerate(previous.panes) if index in keep]
        page = previous.with_panes([replace(pane, source=0) if pane.source in sources else pane for pane in panes])
        wall._cancel_border_drag()
        wall.pane_danmaku.remap_free_panels(keep)
        wall.free_page = wall.free_layouts.applied[wall.layout_id] = page
        wall.tiles[:] = [tile for tile in wall.tiles if tile not in removed]
        for tile in removed:
            host._clear_tile_room(tile)
            if tile in host.recorder.sessions:
                tile.hide()
                host._preset_retired_tiles.add(tile)
            else:
                wall._drop_tile(tile)
        wall.relayout(force=True)
        wall.paneConfigurationChanged.emit()
        wall.layoutRatiosChanged.emit()
        return True

    def relayout_free(self, apply_visibility=False, *, page=None, moving_cell=None):
        host = self.host
        if host.picture_in_picture_tiles is not None or host._fullscreen_layout_pending:
            return
        area = host._corner_area()
        if area.isEmpty():
            return
        if page is None:
            page = self.free_presentation(area)
        zoom = host._border_interaction.zoom
        page = zoom.project(page, crossing=moving_cell is not None)
        rects = page.geometry(area, layouts.is_portrait_layout(host.layout_id))
        widgets = {i: widget for i, widget in host._preset_widgets().items()
                   if i in rects and widget is not None}
        if moving_cell is not None and (moving := widgets.get(moving_cell)) is not None:
            # Rounding both edges separately would resize the native video on alternate frames.
            rect = rects[moving_cell]
            rect.setSize(moving.size())
            if rect.right() > area.right():
                rect.moveRight(area.right())
            if rect.bottom() > area.bottom():
                rect.moveBottom(area.bottom())
        panes = host.pane_danmaku
        panes.rectangles = rects
        panes.dividers = []
        host._divider_rects = page.borders(rects)
        host._resize_on_show = False
        drawing = host._border_interaction.drawing
        damage = QRegion()
        for i, widget in widgets.items():
            if apply_visibility:
                widget.setMinimumSize(0, 0)
                if page.panes[i].overlay:
                    widget.setAttribute(Qt.WA_NativeWindow)
            if widget.geometry() != rects[i]:
                if not apply_visibility:
                    damage |= QRegion(widget.geometry()).subtracted(rects[i])
                widget.setGeometry(rects[i])
            border = host._pane_borders.get(widget)
            if border is None:
                from .wall_border import WallPaneBorder
                border = host._pane_borders[widget] = WallPaneBorder(widget, host)
            targets = {edge: (i, edge) for edge in ('left', 'right', 'top', 'bottom')}
            if border.targets != targets or border.size() != widget.size() or border.isHidden():
                border.sync(targets)
        if apply_visibility:
            for tile in host.tiles[page.video_count:]:
                tile.hide()
            for widget in panes.wall_widgets():
                if widget not in widgets.values():
                    widget.hide()
            for widget in widgets.values():
                if isinstance(widget, Tile) and host._defer_show and widget is not host._stagger_first:
                    host._pending_reveal.append(widget)
                else:
                    widget.show()
            for i in page.sources:
                if page.panes[i].overlay and i in widgets:
                    widgets[i].raise_()
        zoom.sync(widgets)
        occlusion = QRegion()
        for i in page.sources:
            if page.panes[i].overlay and i in widgets and not widgets[i].isHidden():
                occlusion |= widgets[i].geometry()
        host.set_free_overlay_region(occlusion)
        if not damage.isEmpty():
            self.repaint_preview_damage(damage)
            if drawing is not None and drawing.canvas.isVisible():
                drawing.canvas.repaint(damage)
            else:
                host.repaint(damage)

    def set_preset_ratios(self, identifier, ratios):
        if identifier == 'corner':
            self.host.restore_corner_ratios(ratios)
        else:
            self.host.snap_grid.clear_resize_state(identifier)
            self.host._layout_ratios[identifier] = {key: list(values) for key, values in ratios.items()}

    def reset_layout_ratios(self) -> None:
        """只恢复当前预设，不影响其他预设保存的比例。"""
        host = self.host
        host._cancel_border_drag()
        if host.layout_id == "corner":
            host.reset_corner_ratios()
            return
        changed = bool(host._layout_ratios.get(host.layout_id))
        host._layout_ratios[host.layout_id] = {}
        host.snap_grid.clear_resize_state(host.layout_id)
        if host.fullscreen_tile is None:
            if layouts.snap_grid_size(host.layout_id):
                host._relayout_preset(apply_visibility=True)
            else:
                host._relayout_preset()
        if changed:
            host.layoutRatiosChanged.emit()

    def preset_defaults(self, node, area):
        from .room_presets import partition_defaults
        host = self.host
        return partition_defaults(host.layout_id, node, area, host.grid.spacing())

    def preset_widgets(self):
        host = self.host
        if host.snap_grid.size:
            cells = host.snap_grid.cells()
            widgets = {cell: tile for cell, tile in host.pane_danmaku.cell_tiles().items()
                       if cells[cell] is not None and tile.room.get('room_id')}
            widgets.update({cell: host.pane_danmaku.wall_widget(panel)
                            for cell, panel in host.pane_danmaku.panels.items() if cells[cell] is not None})
            return widgets
        if host.pane_danmaku.custom:
            widgets = host.pane_danmaku.cell_tiles()
            widgets.update({cell: host.pane_danmaku.wall_widget(panel)
                            for cell, panel in host.pane_danmaku.panels.items()})
            return widgets
        if layouts.is_portrait_layout(host.layout_id):
            # 竖屏弹幕始终占底部，与原竖屏规则一致。
            count = host._capacity()
            widgets = {index: tile for index, tile in enumerate(host.tiles[:count])}
            if host.has_danmaku:
                widgets[count] = host.pane_danmaku.wall_widget(host.danmaku)
            return widgets
        widgets = {cell: tile for cell, tile in zip(host._cell_order(), host.tiles)}
        if host.has_danmaku:
            widgets[host._danmaku_cell] = host.pane_danmaku.wall_widget(host.danmaku)
        return widgets

    def preset_minimum(self, cell):
        host = self.host
        if host.snap_grid.size:
            return QSize(200, 150)
        widget = host._preset_widgets().get(cell)
        if widget in host.pane_danmaku.wall_widgets():
            return QSize(max(200, widget.minimumWidth()), max(140, widget.minimumHeight()))
        return QSize(max(200, widget.minimumWidth()), max(150, widget.minimumHeight()))

    def relayout_preset(self, apply_visibility=False):
        host = self.host
        if host.picture_in_picture_tiles is not None:
            host._relayout_picture_in_picture()
            return
        if host.fullscreen_tile is not None or host.layout_id not in host._partitions:
            return
        if apply_visibility:
            host.snap_grid.restore_vacated_portrait_cells()
        widgets = host._preset_widgets()
        if not host.snap_grid.size and len(widgets) < len(host._cells()):
            # 应用切方向时先选预设、再调整窗口、最后补齐格子；中间的 resize 不排布。
            return
        tree = host._partitions[host.layout_id]
        gap = host.grid.spacing()
        margins = host.grid.contentsMargins()
        minimum = tree.minimum(gap, host._preset_minimum)
        host.setMinimumSize(minimum.width() + margins.left() + margins.right(),
                            minimum.height() + margins.top() + margins.bottom())
        viewport = host._preset_viewport()
        area = host._corner_area()
        # 顶层窗口尺寸变更可能在下一次事件循环才完成，计算区域也遵守最小尺寸。
        area.setWidth(max(area.width(), minimum.width()))
        area.setHeight(max(area.height(), minimum.height()))
        if host.snap_grid.size:
            cells = host.snap_grid.cells()
            leaves = host.snap_grid.geometry(cells, layout=cells, area=area)
            dividers = []
        else:
            leaves, dividers = resize_layout.geometry(
                tree, area, gap, host._preset_minimum,
                host._layout_ratios[host.layout_id], host._preset_defaults)
        for cell, rect in leaves.items():
            widget = widgets.get(cell)
            if widget is None:
                continue
            if host.layout_id == layouts.ASPECT_GRID and isinstance(widget, Tile):
                # At the minimum wall width a 200 px video is only 112 or 113 px tall.
                widget.setMinimumHeight(Tile.WALL_MINIMUM[0] * 9 // 16)
            same_size = widget.size() == rect.size()
            widget.setGeometry(rect)
            if isinstance(widget, Tile) and same_size:
                # One equal cell can retain its size while its neighbour gains
                # the last pixel. Resized cells use their existing resize path.
                widget._layout_bottom_controls()
        host.pane_danmaku.dividers = dividers
        widgets = host.pane_danmaku.arrange(leaves, widgets)
        host._resize_on_show = False
        if apply_visibility:
            active = set(widgets.values())
            for tile in host.tiles:
                if tile not in active:
                    tile.hide()
                elif host._defer_show and tile is not host._stagger_first:
                    host._pending_reveal.append(tile)
                else:
                    tile.show()
            for widget in host.pane_danmaku.wall_widgets():
                widget.setVisible(widget in active)
        old_regions = list(host._divider_rects.values())
        host._preset_dividers = {}
        host._divider_rects = {}
        for node, index, rect, node_area, sizes in dividers:
            key = (node.key, index)
            host._preset_dividers[key] = (node, node_area, sizes)
            host._divider_rects[key] = rect
        for rect in old_regions + list(host._divider_rects.values()):
            host.update(rect)
        host._columns = layouts.BY_ID[host.layout_id]["spec"][1]
        host._sync_pane_borders(widgets, dividers)
        host._applied_preset_viewport = viewport

    def sync_pane_borders(self, widgets, dividers, *, border_type):
        host = self.host
        WallPaneBorder = border_type
        for pane, border in list(host._pane_borders.items()):
            if pane not in host.tiles and pane not in host.pane_danmaku.wall_widgets():
                del host._pane_borders[pane]
            elif pane not in widgets.values() or pane.isHidden():
                border.hide()
        for pane in widgets.values():
            if pane not in host._pane_borders:
                host._pane_borders[pane] = WallPaneBorder(pane, host)
            targets = resize_layout.border_targets(pane.geometry(), dividers)
            host._pane_borders[pane].sync(targets)
        host._set_hover_border(host._hover_border, host._hover_edges)

    def repaint_preview_damage(self, region):
        host = self.host
        if region.isEmpty():
            return
        # Native mask changes expose stale Qt backing-store pixels unless owners repaint them.
        host.update(region)
        for pane, border in host._pane_borders.items():
            if pane.isVisible():
                local = region.translated(-pane.pos()).intersected(pane.rect())
                if not local.isEmpty():
                    pane.update(local)
                    if border.isVisible():
                        border.update(local.intersected(border.mask()))

    def border_model(self):
        host = self.host
        if host.layout_id == "corner":
            from .room_presets import partition_weights
            tree = resize_layout.build_partition(layouts.BY_ID["corner"]["spec"][2])
            weights = partition_weights(host.layout_id, host.corner_ratios())
            widgets = host._preset_widgets()
            minimum = lambda cell: widgets[cell].minimumSize()
            return tree, weights, widgets, minimum, None
        return (host._partitions[host.layout_id], host._layout_ratios[host.layout_id],
                host._preset_widgets(), host._preset_minimum, host._preset_defaults)

    def apply_border_weights(self, weights):
        host = self.host
        if host.layout_id == "corner":
            from .room_presets import corner_ratios_from_weights
            host.restore_corner_ratios(corner_ratios_from_weights(weights))
        else:
            host._layout_ratios[host.layout_id] = weights
            host._relayout_preset()

    def reset_border(self, border, edges):
        host = self.host
        if host.free_page:
            return
        if host.fullscreen_tile is not None or not border.isVisible() or not edges:
            return
        host._cancel_border_drag()
        keys = list(dict.fromkeys(value for edge, value in edges.items()
                                  if border.targets.get(edge) == value))
        before = host.corner_ratios() if host.layout_id == "corner" else host.layout_ratios()
        if host.layout_id == "corner":
            targets = {("root", 0): Qt.Vertical, ("root/0", 0): Qt.Horizontal,
                       ("root/0/1", 0): "right", ("root/1", 0): "bottom_left",
                       ("root/1", 1): "bottom_right"}
            for key in keys:
                host._reset_corner(targets[key])
            if host.corner_ratios() != before:
                host.cornerRatiosChanged.emit()
        else:
            for key in keys:
                host._reset_preset_pair(key)
            if host.layout_ratios() != before:
                host.layoutRatiosChanged.emit()

    def reset_preset_pair(self, key):
        host = self.host
        node, area, current = host._preset_dividers[key]
        index = key[1] + 1
        length = sum(current)
        minimums = [child.minimum(host.grid.spacing(), host._preset_minimum) for child in node.children]
        spans = [size.width() if node.axis == Qt.Horizontal else size.height() for size in minimums]
        defaults = resize_layout.allocate(length, host._preset_defaults(node, area), spans)

        boundaries = list(accumulate(current, initial=0))
        boundaries[index] = sum(defaults[:index])
        # Move adjacent boundaries only as far as needed to keep every pane usable.
        for cut in range(index - 1, 0, -1):
            boundaries[cut] = min(boundaries[cut], boundaries[cut + 1] - spans[cut])
        for cut in range(index + 1, len(current)):
            boundaries[cut] = max(boundaries[cut], boundaries[cut - 1] + spans[cut - 1])
        sizes = [right - left for left, right in pairwise(boundaries)]
        ratios = host._layout_ratios[host.layout_id]
        if sizes == defaults:
            ratios.pop(node.key, None)
        elif sizes != current:
            ratios[node.key] = [size / length for size in sizes]
        else:
            return
        host._relayout_preset()

    def corner_ratios(self) -> dict:
        """导出独立比例；不依赖当前布局是否显示、窗口尺寸或全屏状态。"""
        host = self.host
        return {"width": host._corner_width_ratio, "height": host._corner_height_ratio,
                "right": host._corner_right_ratio, "bottom": list(host._corner_bottom_ratios)}

    def restore_corner_ratios(self, saved) -> None:
        """旧配置或非法字段使用默认值；边界也排除 NaN、无穷值和布尔值。"""
        from .room_presets import default_layout_ratios
        host = self.host
        saved = saved if isinstance(saved, dict) else {}
        defaults = default_layout_ratios('corner')

        def valid(value):
            return type(value) in (int, float) and 0 < value < 1

        for name in ('width', 'height', 'right'):
            value = saved.get(name)
            setattr(host, f'_corner_{name}_ratio', float(value) if valid(value) else defaults[name])
        bottom = saved.get("bottom")
        if (isinstance(bottom, (list, tuple)) and len(bottom) == 2
                and all(valid(value) for value in bottom) and bottom[0] < bottom[1]):
            host._corner_bottom_ratios = [float(value) for value in bottom]
        else:
            host._corner_bottom_ratios = defaults['bottom']
        if host.tiles and host.layout_id == "corner" and host.fullscreen_tile is None:
            host._relayout_corner()

    def reset_corner_ratios(self) -> None:
        """恢复全部区域比例；保留房间、播放器和每个格子的音频设置。"""
        host = self.host
        before = host.corner_ratios()
        host._cancel_border_drag()
        host.restore_corner_ratios(None)
        if host.corner_ratios() != before:
            host.cornerRatiosChanged.emit()

    def corner_area(self) -> QRect:
        host = self.host
        margins = host.grid.contentsMargins()
        return host.rect().adjusted(margins.left(), margins.top(),
                                    -margins.right(), -margins.bottom())

    def reset_corner(self, target) -> None:
        host = self.host
        if target == Qt.Horizontal:
            host._corner_width_ratio = 2 / 3
        elif target == Qt.Vertical:
            host._corner_height_ratio = 2 / 3
        elif target == "right":
            host._corner_right_ratio = 1 / 2
        elif target in ("bottom_left", "bottom_right"):
            left, middle, right = host.tiles[3:6]
            span = max(1, left.width() + middle.width() + right.width())
            first, second = left.width() / span, (left.width() + middle.width()) / span
            if target == "bottom_left":
                first = second / 2
            else:
                second = (1 + first) / 2
            host._corner_bottom_ratios = [first, second]
        if host.layout_id == "corner" and host.fullscreen_tile is None:
            host._relayout_corner()

    def corner_rectangles(self, weights, area):
        host = self.host
        main, right_top, right_bottom, *bottom = host.tiles[:6]
        gap = host.grid.spacing()
        minimum_top = max(main.minimumHeight(),
                          right_top.minimumHeight() + gap + right_bottom.minimumHeight())
        minimum_bottom = max(tile.minimumHeight() for tile in bottom)
        minimum_right = max(right_top.minimumWidth(), right_bottom.minimumWidth())
        width, height = max(1, area.width() - gap), max(1, area.height() - gap)
        main_width = max(main.minimumWidth(),
                         min(width - minimum_right, round(width * weights["root/0"][0])))
        top_height = max(minimum_top,
                         min(height - minimum_bottom, round(height * weights["root"][0])))
        x, y = area.left(), area.top()
        right_x, bottom_y = x + main_width + gap, y + top_height + gap
        right_span = top_height - gap
        right_height = max(right_top.minimumHeight(),
                           min(right_span - right_bottom.minimumHeight(),
                               round(right_span * weights["root/0/1"][0])))
        bottom_width = area.width() - 2 * gap
        first = max(bottom[0].minimumWidth(),
                    min(bottom_width - bottom[1].minimumWidth() - bottom[2].minimumWidth(),
                        round(bottom_width * weights["root/1"][0])))
        second = max(first + bottom[1].minimumWidth(),
                     min(bottom_width - bottom[2].minimumWidth(),
                         round(bottom_width * sum(weights["root/1"][:2]))))
        boundaries = (0, first, second, bottom_width)
        if weights["root/0"][0] == 2 / 3:
            # Default columns share one pixel boundary despite different gap counts.
            main_width = max(main.minimumWidth(),
                             min(width - minimum_right, round(bottom_width * 2 / 3) + gap))
            right_x = x + main_width + gap
        rectangles = {
            0: QRect(x, y, main_width, top_height),
            1: QRect(right_x, y, width - main_width, right_height),
            2: QRect(right_x, y + right_height + gap,
                     width - main_width, top_height - gap - right_height),
        }
        for index in range(3):
            start, end = boundaries[index:index + 2]
            rectangles[index + 3] = QRect(x + start + index * gap, bottom_y,
                                          end - start, height - top_height)
        dividers = {
            ("root", 0): QRect(x, y + top_height, area.width(), gap),
            ("root/0", 0): QRect(x + main_width, y, gap, top_height),
            ("root/0/1", 0): QRect(right_x, y + right_height, width - main_width, gap),
            **{("root/1", index): QRect(x + boundaries[index + 1] + index * gap,
                                       bottom_y, gap, height - top_height)
               for index in range(2)},
        }
        return rectangles, dividers

    def relayout_corner(self, *, apply_visibility: bool = False) -> None:
        host = self.host
        if host.picture_in_picture_tiles is not None:
            host._relayout_picture_in_picture()
            return
        if len(host.tiles) < 6:
            return
        old_regions = list(host._divider_rects.values())
        gap = host.grid.spacing()
        if apply_visibility:
            main, right_top, right_bottom, *bottom = host.tiles[:6]
            minimum_top = max(main.minimumHeight(),
                              right_top.minimumHeight() + gap + right_bottom.minimumHeight())
            minimum_bottom = max(tile.minimumHeight() for tile in bottom)
            minimum_right = max(right_top.minimumWidth(), right_bottom.minimumWidth())
            margins = host.grid.contentsMargins()
            minimum_width = max(main.minimumWidth() + gap + minimum_right,
                                sum(tile.minimumWidth() for tile in bottom) + 2 * gap)
            host.setMinimumSize(minimum_width + margins.left() + margins.right(),
                                minimum_top + gap + minimum_bottom + margins.top() + margins.bottom())
        area = host._corner_area()
        viewport = host._preset_viewport()
        tree, weights, widgets, minimum, defaults = host._border_model()
        rectangles, host._divider_rects = host._corner_rectangles(weights, area)
        for cell, rect in rectangles.items():
            widgets[cell].setGeometry(rect)
        widgets = host.pane_danmaku.arrange(rectangles, widgets)
        host._resize_on_show = False
        if apply_visibility:
            for widget in host.pane_danmaku.wall_widgets():
                widget.setVisible(widget in widgets.values())
            for index, tile in enumerate(host.tiles):
                if tile not in widgets.values():
                    tile.hide()
                elif host._defer_show and tile is not host._stagger_first:
                    host._pending_reveal.append(tile)
                else:
                    tile.show()
        # Repaint exposed gaps without creating another set of interactive widgets.
        for rect in old_regions + list(host._divider_rects.values()):
            host.update(rect)
        host._columns = 3
        _, dividers = resize_layout.geometry(tree, area, gap, minimum, weights, defaults)
        # Use the rendered coordinates (corner rounding differs from the generic allocator).
        dividers = [(node, index, host._divider_rects[(node.key, index)], rect, sizes)
                    for node, index, _handle, rect, sizes in dividers]
        host.pane_danmaku.dividers = dividers
        host._sync_pane_borders(widgets, dividers)
        host._applied_preset_viewport = viewport

    def set_interactive_resize(self, active: bool) -> None:
        host = self.host
        active = bool(active)
        if not active:
            host._resize_timer.stop()
            host._resize_on_show = host._resize_on_show or host._resize_pending
            host._resize_pending = False
        if active == host._interactive_resize:
            return
        host._interactive_resize = active
        for tile in host.tiles:
            tile.set_interactive_resize(active)

    def finish_resize(self) -> None:
        host = self.host
        host._resize_timer.stop()
        host._flush_resize()
        host.set_interactive_resize(False)

    def flush_resize(self) -> None:
        host = self.host
        if not host._resize_pending:
            return
        host._resize_pending = False
        if host._sidebar_animating or host.fullscreen_tile is not None:
            return
        if host.layout_id == "corner":
            host._relayout_corner()
        elif host.layout_id in host._partitions:
            host._relayout_preset()
        elif host.free_page:
            self.relayout_free()
