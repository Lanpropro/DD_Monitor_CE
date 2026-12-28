"""Video-wall composition, pane geometry and resize presentation."""
from collections import deque
import math
import os
import sys

from PySide6.QtCore import QPoint, QRect, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QPainter, QRegion
from PySide6.QtWidgets import QApplication, QGridLayout, QStyle, QStyleOption, QWidget

from . import layouts, resize_layout, theme
from .wall_border import WallBorderInteraction, WallPaneBorder, WallResizePreview
from .danmaku_widgets import DanmakuPanel
from .danmaku_sources import is_live_danmaku_source
from .free_layout_drop import handle_follow_drop
from .tile_widgets import Tile
from .fullscreen_bar import ChildPanelOcclusion
from .widget_support import TILE_BAR_HEIGHT, _repolish
from .wall_layout import WallLayout
from .window_dpi import display_change_pending
from .wall_presentation import WallPresentation
from .wall_snap_grid import WallSnapGrid
from .wall_room_link import handle_room_link


from .wall_geometry import (best_columns)


class WallGrid(QWidget):
    """画面墙：自动网格或指定布局方案。"""

    addRoomRequested = Signal(object)
    tileClicked = Signal(dict)
    tileCreated = Signal(object)
    roomDropped = Signal(object, str)      # 目标格子, 房间号
    tileSwapped = Signal(str, object)      # 来源房间号, 目标格子
    tilePairSwapRequested = Signal(object, object)  # 自定义布局中实际拖起的格子、目标格子
    vacantTileExchanged = Signal(object, object)
    cornerRatiosChanged = Signal()         # 松开或重置后通知外层保存，不在拖动帧中写配置
    layoutRatiosChanged = Signal()
    layoutChanged = Signal(str)
    presentationChanged = Signal()
    paneEditRequested = Signal(int)
    paneApplyRequested = Signal(object)
    danmakuPanelCreated = Signal(object)
    paneConfigurationChanged = Signal()
    floatingDanmakuChanged = Signal()

    def __init__(self, rooms: list[dict], layout_id: str = "", parent=None, *, prepare_room=None,
                 corner_ratios=None, layout_ratios=None, pane_layouts=None, seamless=False, outer_seamless=False,
                 snap_grid_auto_portraits=None, room_danmaku_switches=None, free_layouts=None):
        super().__init__(parent)
        self.presentation_control = WallPresentation(self)
        self.layout_control = WallLayout(self)
        self.snap_grid = WallSnapGrid(self, snap_grid_auto_portraits)
        self.link_requests = {}
        self.control_bar_occlusion = (ChildPanelOcclusion(self)
                                      if sys.platform == 'win32' and QApplication.platformName() == 'windows' else None)
        self._prepare_room = prepare_room
        self.room_danmaku_switches = dict(room_danmaku_switches or {})
        self.setObjectName("WallGrid")
        self.setProperty('seamless', bool(seamless))
        self.outer_seamless = bool(outer_seamless)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.ensurePolished()  # Install local QSS before creating the tiles.
        self._quick_danmaku_layer = None
        self.free_overlay_region = QRegion()
        self._quick_danmaku_attempted = False
        self._quick_danmaku_requested = (
            os.environ.get("DDM_QTQUICK_DANMAKU") == "1" and sys.platform == "win32"
            and QApplication.platformName() == "windows")
        if self._quick_danmaku_requested:
            self.setAttribute(Qt.WA_NativeWindow, True)
        # 老配置里可能存着已经删掉的布局，回落到自动布局
        from .free_layout_wall import FreeLayouts
        self.free_layouts = free_layouts or FreeLayouts()
        self.free_page = self.free_layouts.applied.get(layout_id)
        self.layout_id = layout_id if self.free_page or layout_id in layouts.BY_ID else layouts.DEFAULT_LAYOUT
        self.setAcceptDrops(bool(self.free_page or self.snap_grid.size))
        self.tiles: list[Tile] = []
        self._retired_tiles = deque()
        self._switching_live = False
        self._pending_restacks = {}
        self._restack_timer = QTimer(self, interval=16)
        self._restack_timer.timeout.connect(self.layout_control.restack_next_tile)
        self.picture_in_picture_tiles = None
        self.picture_in_picture_columns = 0
        self.picture_in_picture_primary = 0
        self.picture_in_picture_aspects = []
        self.fullscreen_tile: Tile | None = None
        #: 退出全屏时「布局先算好、格子分批露面」用的状态（见 reveal_tiles_staggered）
        self._defer_show = False
        self._pending_reveal: list[Tile] = []
        self._fullscreen_layout_pending = False
        self._applied_preset_viewport = None
        self._stagger_first: Tile | None = None
        self._sidebar_animating = False
        self._sidebar_layout = None
        self._interactive_resize = False
        self._resize_pending = False
        self._resize_on_show = False
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._resize_timer.setInterval(33)
        self._resize_timer.timeout.connect(self._flush_resize)
        self._columns = 0
        self._last_height = 0
        self._last_count = 0
        self._relayout_timer = QTimer(self)
        self._relayout_timer.setSingleShot(True)
        self._relayout_timer.setInterval(120)
        self._relayout_timer.timeout.connect(self.relayout)

        self.grid = QGridLayout(self)
        self.presentation_control.update_grid_margins()
        self.grid.setSpacing(0 if self.seamless else 8)

        # 一大五小保留原播放格及父窗口，边框交互只改变几何。
        self.restore_corner_ratios(corner_ratios)

        from .room_presets import partition, validate_ratios
        self._partitions = {key: partition(key) for key in layouts.BY_ID if key != "corner"}
        saved = layout_ratios if isinstance(layout_ratios, dict) else {}
        self._layout_ratios = {
            identifier: resize_layout.validated_weights(saved.get(identifier), tree)
            for identifier, tree in self._partitions.items()}
        for identifier in self._partitions:
            if layouts.snap_grid_size(identifier):
                try:
                    self._layout_ratios[identifier] = validate_ratios(identifier, saved.get(identifier, {}))
                except ValueError:
                    pass
        self._preset_dividers = {}
        self._divider_rects = {}

        self._pane_borders = {}
        self._border_interaction = WallBorderInteraction(self)
        self._free_wheel_steps = []

        # 弹幕格：占一整格，只在带弹幕的布局里出现（可以拖到别的格子上）
        self.danmaku = DanmakuPanel(self)
        self.danmaku.setVisible(False)
        self._danmaku_cell = layouts.danmaku_cell(layout_id)
        from .pane_danmaku import PaneDanmaku
        self.pane_danmaku = PaneDanmaku(self, pane_layouts)

        for room in rooms:
            self._make_tile(room)
        self.ensure_slots()
        self.pane_danmaku.restore_sources()
        self.relayout(force=True)

    @property
    def seamless(self):
        return self.property('seamless')

    def set_seamless(self, enabled, *, outer=None):
        enabled = bool(enabled)
        outer = self.outer_seamless if outer is None else bool(outer)
        if self.seamless == enabled and self.outer_seamless == outer:
            return
        self._cancel_border_drag()
        self.setProperty('seamless', enabled)
        self.outer_seamless = outer
        self.presentation_control.update_grid_margins()
        self.grid.setSpacing(0 if enabled else 8)
        self.relayout(force=True)
        self.grid.activate()
        for tile in self.tiles:
            tile._layout_areas()
            tile.update()
        for pane in self.pane_danmaku.wall_widgets():
            pane.update()
            for child in pane.findChildren(QWidget):
                child.update()

    def refresh_theme(self):
        # Finish theme-driven geometry before snapshot overlays start watching
        # video surfaces; a delayed Resize would cancel the reveal immediately.
        self.grid.activate()

    def ensure_quick_danmaku_layer(self):
        return self.presentation_control.ensure_quick_danmaku_layer()

    def set_free_overlay_region(self, region):
        if region != self.free_overlay_region:
            self.free_overlay_region = region
            if self._quick_danmaku_layer is not None:
                self._quick_danmaku_layer.set_child_occlusion(region)
            if self.control_bar_occlusion is not None:
                self.control_bar_occlusion.timer.start(0)

    def set_picture_in_picture(self, tiles, columns=0, aspects=None, primary=0):
        return self.presentation_control.set_picture_in_picture(tiles, columns, aspects, primary)

    def _relayout_picture_in_picture(self):
        return self.presentation_control.relayout_picture_in_picture()

    def set_layout(self, layout_id: str, *, relayout: bool = True) -> None:
        page = self.free_layouts.applied.get(layout_id)
        if layout_id == self.layout_id and self.free_page is page:
            return
        self._free_wheel_steps.clear()
        self.link_requests.clear()
        self.snap_grid.cancel_pending_drops()
        self.snap_grid.hide_drag_guide()
        self.pane_danmaku.return_all_floating()
        self.set_interactive_resize(False)
        self._resize_on_show = False
        self._relayout_timer.stop()
        self._cancel_border_drag()
        self._preset_dividers = {}
        self._applied_preset_viewport = None
        if (self.free_page or self.layout_id == layouts.ASPECT_GRID) and not page:
            for tile in self.tiles:
                tile.setMinimumSize(*Tile.WALL_MINIMUM)
        if self.free_page or page:
            self.pane_danmaku.groups.clear()
        self.free_page = page
        self.layout_id = layout_id
        self.setAcceptDrops(bool(page or self.snap_grid.size))
        self._danmaku_cell = layouts.danmaku_cell(layout_id)
        self._columns = -1
        self._last_height = 0
        self.update()  # Exposed gaps may now use a different wall backdrop.
        if relayout:
            self.relayout(force=True)
        self.layoutChanged.emit(layout_id)

    def set_fullscreen_tile(self, tile: Tile | None, *, stagger: bool = False,
                            first: Tile | None = None) -> None:
        """临时只显示一个格子，保持原布局和格子顺序。

        ``stagger=True``（退出全屏时用）只把布局算好，**不立刻显示**其余格子，
        它们交给 :meth:`reveal_tiles_staggered` 分批露面；``first`` 指定的那个
        格子仍然马上显示（用户刚从那格退出来，视线在它身上）。

        为什么要拆：一次把 9 个格子的 VLC 原生窗口全重配，4K 上实测约 190 ms，
        期间主线程完全僵住 —— 盖在上面的过渡图也就跟着"冻"在原地，看起来就是
        卡住再突然一跳。拆成几帧之后，帧与帧之间事件循环能跑，过渡图才淡得动。
        """
        return self.presentation_control.set_fullscreen_tile(tile, stagger=stagger, first=first)

    def reveal_tiles_staggered(self, chunk: int = 2) -> None:
        """把「布局算好了但还没露面」的格子分批显示，每批一帧。

        每批只放两格：4K 下单格 VLC 原生窗口重配约 23 ms（实测 9 格一起做是
        190 ms 上下），一批两格就是约 46 ms —— 差不多三帧，是可感知的上限；
        再大就又开始"僵住"。

        批次之间用 `singleShot(0)` 让出事件循环：一来下一批要等这一批的窗口
        重配落地，二来让遮盖图的淡出动画有机会推进（连着做完主线程一样是僵的，
        那就白拆了）。代价是"分批期间格子还没全部可见"，所以调用方如果要立刻
        读可见性，得先让事件循环跑完。
        """
        return self.presentation_control.reveal_tiles_staggered(chunk)

    def remove_room(self, room: dict) -> None:
        room_id = str(room.get("room_id") or "")
        tile = next((item for item in self.tiles
                     if room_id and str(item.room.get("room_id") or "") == room_id), None)
        if tile is None:
            return
        tile.set_room(None)

    def add_room(self, room: dict) -> Tile:
        tile = self._make_tile(room)
        self.relayout(force=True)
        return tile

    def _make_tile(self, room: dict) -> Tile:
        if self._prepare_room is not None:
            room = self._prepare_room(room)
        # 竖屏布局是手动 setGeometry，不经过 QGridLayout 的 addWidget；
        # 先挂到画面墙，新增空格才不会在 setVisible() 时变成顶层悬浮窗。
        tile = Tile(room, self, room_danmaku_switches=self.room_danmaku_switches)
        tile.videoDanmakuChanged.connect(lambda enabled, t=tile: self._sync_room_danmaku(t, enabled))
        tile.open_danmaku_float = lambda position=None: self.pane_danmaku.open_for_tile(tile, position=position)
        if self._quick_danmaku_layer is not None:
            tile.video_danmaku.attach_quick_layer(self._quick_danmaku_layer)
        tile.addRoomRequested.connect(lambda t=tile: self.addRoomRequested.emit(t))
        tile.clicked.connect(self.tileClicked.emit)
        tile.roomDropped.connect(lambda rid, t=tile: self.roomDropped.emit(t, rid))
        tile.tileDropped.connect(lambda rid, t=tile: self.tileSwapped.emit(rid, t))
        tile.danmakuDropped.connect(lambda t=tile: self.move_danmaku_to_tile(t))
        tile.danmakuPaneDropped.connect(lambda cell, t=tile: self.pane_danmaku.move(cell, t))
        tile.paneEditRequested.connect(lambda t=tile: self.paneEditRequested.emit(
            self.pane_danmaku.cell_for_tile(t) if self.pane_danmaku.cell_for_tile(t) is not None else -1))
        tile.set_interactive_resize(self._interactive_resize)
        self.tiles.append(tile)
        self.tileCreated.emit(tile)
        return tile

    def _sync_room_danmaku(self, source: Tile, enabled: bool) -> None:
        rid = str(source.room.get("room_id") or "")
        if rid:
            for tile in self.tiles:
                if tile is not source and str(tile.room.get("room_id") or "") == rid:
                    tile.danmaku_button.setChecked(enabled)

    def _delete_next_retired_tile(self):
        self._retired_tiles.popleft().deleteLater()
        if self._retired_tiles:
            QTimer.singleShot(16, self, self._delete_next_retired_tile)

    def _drop_tile(self, tile: Tile, *, stagger=False) -> None:
        controls = getattr(tile, '_plugin_controls', None)
        if controls is not None:
            controls.shutdown()
        border = self._pane_borders.pop(tile, None)
        if border is not None and (self._hover_border is border or
                                   self._border_drag is not None and self._border_drag["border"] is border):
            self._cancel_border_drag()
        self.grid.removeWidget(tile)
        if self._quick_danmaku_layer is not None:
            group = tile.video_danmaku._quick_group
            if group is not None:
                self._quick_danmaku_layer.remove_group(group)
                tile.video_danmaku._quick_group = None
                tile.video_danmaku._quick_layer = None
        # Keep the native children on the wall until Qt processes DeferredDelete.
        tile.hide()
        if tile in self.tiles:
            self.tiles.remove(tile)
        if getattr(tile, '_retiring_streams', 0):
            # A switching player still owns a child HWND until its worker exits.
            tile._delete_after_streams = True
        elif stagger:
            # Deleting a wall of native video widgets in one event stalls input after the first paint.
            self._retired_tiles.append(tile)
            if len(self._retired_tiles) == 1:
                QTimer.singleShot(16, self, self._delete_next_retired_tile)
        else:
            tile.deleteLater()

    def _capacity(self) -> int:
        """当前布局能放几路；自动布局返回 0（格子数跟着房间数走）。"""
        return self.layout_control.capacity()

    def _cells(self) -> list:
        return self.layout_control.cells()

    def _cell_order(self) -> list[int]:
        """画面格子依次用哪些 cell（跳过弹幕占的那一格）。"""
        return self.layout_control.cell_order()

    def entry_quality_role(self, index: int) -> str:
        layout = layouts.BY_ID.get(self.layout_id, {})
        main_cells = layout.get("main_cells")
        if self.free_page is not None or not main_cells:
            return "entry_quality"
        order = self._cell_order()
        if not 0 <= index < len(order):
            return "entry_quality"
        return "main_entry_quality" if order[index] in main_cells else "secondary_entry_quality"

    def main_index(self) -> int | None:
        """当前布局里"主画面"是第几路画面（弹幕格不算）；等分布局返回 None。"""
        return self.layout_control.main_index()

    @property
    def has_danmaku(self) -> bool:
        shown = self.picture_in_picture_tiles is None
        return shown and bool(self.pane_danmaku.bindings()) and bool(self._cells())

    def danmaku_target_tile(self):
        if self.pane_danmaku.custom:
            return self.pane_danmaku.target(self.danmaku)
        main = self.main_index()
        if main is not None and 0 <= main < len(self.tiles):
            tile = self.tiles[main]
            return tile if is_live_danmaku_source(tile.room) else None
        return next((tile for tile in self.tiles if is_live_danmaku_source(tile.room)), None)

    def sync_sc_placement(self):
        panes = self.pane_danmaku
        linked = {panel: panes.target(panel) for panel in panes.rendered()
                  if self.has_danmaku or panel in panes.floating}
        targets = {tile for panel, tile in linked.items() if self.fullscreen_tile is None or panel in panes.floating}
        independent = set(linked.values())
        for tile in self.tiles:
            tile.video_danmaku.set_sc_independent(tile in independent)
            tile.video_danmaku.set_sc_in_panel(tile in targets)

    def cell_of(self, tile: Tile):
        """这一路画面用的是哪个 cell（排查布局问题时用）。"""
        return self.layout_control.cell_of(tile)

    def danmaku_geometry_cell(self):
        """弹幕格当前用的 cell。"""
        return self.layout_control.danmaku_geometry_cell()

    def move_danmaku_to_tile(self, tile: Tile) -> None:
        """把弹幕格拖到某一路上：两边换位置（弹幕挪过去，那一格挪到弹幕原来的位置）。"""
        cells = self._cells()
        if self._danmaku_cell is None or not cells:
            return
        try:
            target = self.tiles.index(tile)
        except ValueError:
            return
        order = self._cell_order()
        if target >= len(order):
            return
        old_cell, new_cell = self._danmaku_cell, order[target]
        moved = self.tiles.pop(target)
        new_order = [index for index in range(len(cells)) if index != new_cell]
        insert_at = new_order.index(old_cell) if old_cell in new_order else len(self.tiles)
        self.tiles.insert(min(insert_at, len(self.tiles)), moved)
        self._danmaku_cell = new_cell
        self.relayout(force=True)
        print(f"弹幕格已挪到第 {target + 1} 个画面位置", file=sys.stderr, flush=True)

    def _on_danmaku_room_dropped(self, room_id: str) -> None:
        """把一路直播拖到弹幕格上：等于把弹幕换到那一格去。"""
        tile = next((item for item in self.tiles
                     if str(item.room.get("room_id") or "") == str(room_id)), None)
        if tile is not None and is_live_danmaku_source(tile.room):
            self.move_danmaku_to_tile(tile)

    def ensure_slots(self) -> None:
        """按布局把格子补齐：缺的位置显示成"拖入直播间"的空格。"""
        capacity = self._capacity()
        if capacity <= 0:
            return
        used = sum(1 for tile in self.tiles if tile.room.get("room_id"))
        target = max(capacity, used)
        while len(self.tiles) < target:
            self._make_tile({})
        while len(self.tiles) > target:
            # Keep the backing tiles of custom cells in place, including an empty released slot.
            removable = self.tiles[capacity:] if self.pane_danmaku.custom else self.tiles
            empty = next((tile for tile in reversed(removable)
                          if not tile.room.get("room_id")), None)
            if empty is None:
                break
            self._drop_tile(empty)

    def _clear(self, *, keep_borders=False) -> None:
        self._applied_preset_viewport = None
        if not (keep_borders and self.free_page) and not self.free_overlay_region.isEmpty():
            self.set_free_overlay_region(QRegion())
        self._cancel_border_drag()
        if not keep_borders:
            for border in self._pane_borders.values():
                border.hide()
        self._preset_dividers = {}
        self.setMinimumSize(0, 0)
        for index in range(24):
            self.grid.setColumnStretch(index, 0)
            self.grid.setRowStretch(index, 0)
        for tile in self.tiles:
            self.grid.removeWidget(tile)
        self.grid.removeWidget(self.danmaku)

    def _auto_columns(self) -> int:
        return self.layout_control.auto_columns(column_selector=best_columns)

    def set_sidebar_animating(self, active: bool) -> None:
        """收缩期间保持原生视频窗口尺寸，结束后统一调整。"""
        return self.presentation_control.set_sidebar_animating(active)

    def relayout(self, force: bool = False) -> None:
        if self._quick_danmaku_layer is None:
            return self.layout_control.relayout(force)
        # All moving Quick groups share one native mask on this wall.
        window = self._quick_danmaku_layer.window
        window.begin_mask_batch()
        try:
            return self.layout_control.relayout(force)
        finally:
            window.end_mask_batch()

    def _sync_danmaku_controls(self) -> None:
        panes = self.pane_danmaku
        desired = dict.fromkeys(panes.all_panels())
        shared = {}
        floating_rooms = {str(tile.room['room_id']) for panel in panes.floating
                          if (tile := panes.send_target(panel)) is not None}
        panels = sorted((panel for panel in panes.rendered() if panel not in panes.floating),
                        key=lambda panel: (panel.geometry().bottom(), panel.geometry().right()), reverse=True)
        for panel in panels:
            tile = panes.send_target(panel) if self.has_danmaku and self.fullscreen_tile is None else None
            target = getattr(tile, '_plugin_controls', None)
            room = str(tile.room.get('room_id') or '') if tile is not None else ''
            if target is not None and not target._disposed and room not in shared and room not in floating_rooms:
                desired[panel] = target
                shared[room] = target
        for panel in panes.all_panels():
            tile = panes.send_target(panel)
            room = str(tile.room.get('room_id') or '') if tile is not None else ''
            panel._linked_controls = (getattr(tile, '_plugin_controls', None)
                                      if room in floating_rooms else shared.get(room))
        # Detach all old owners first: two panels may exchange their input widgets.
        for panel, target in desired.items():
            previous = panel._tile_controls
            if previous is not None and previous is not target:
                previous.set_panel(None)
        for panel, target in desired.items():
            panel._tile_controls = target
            if target is not None:
                target.set_panel(panel)
                target.layout_panel()
        for panel, floating in panes.floating.items():
            controls = floating.sync_sender(panel, panes.send_target(panel))
            if controls is not None:
                panel._linked_controls = controls
            panel.set_composer_controls_visible(controls is not None)

    # ---- 其余预设：分区树只计算几何，视频始终是 WallGrid 的直接子窗口 ----
    def layout_ratios(self) -> dict:
        return self.layout_control.layout_ratios()

    def reset_layout_ratios(self) -> None:
        """只恢复当前预设，不影响其他预设保存的比例。"""
        return self.layout_control.reset_layout_ratios()

    def _preset_defaults(self, node, area):
        return self.layout_control.preset_defaults(node, area)

    def _preset_widgets(self):
        return self.layout_control.preset_widgets()

    def _preset_minimum(self, cell):
        return self.layout_control.preset_minimum(cell)

    def _relayout_preset(self, apply_visibility=False):
        return self.layout_control.relayout_preset(apply_visibility)

    def _preset_viewport(self):
        return self.layout_id, self._corner_area(), self.grid.spacing(), self.devicePixelRatioF()

    def _sync_pane_borders(self, widgets, dividers):
        return self.layout_control.sync_pane_borders(widgets, dividers, border_type=WallPaneBorder)

    def _repaint_preview_damage(self, region):
        return self.layout_control.repaint_preview_damage(region)

    @property
    def _hover_border(self):
        return self._border_interaction.hover_border

    @property
    def _hover_edges(self):
        return self._border_interaction.hover_edges

    @property
    def _border_drag(self):
        return self._border_interaction.drag

    @property
    def _border_pending(self):
        return self._border_interaction.pending

    @property
    def _border_drag_timer(self):
        return self._border_interaction.timer

    @property
    def _border_preview(self):
        return self._border_interaction.preview

    def _set_hover_border(self, border=None, edges=None):
        return self._border_interaction.set_hover(border, edges)

    def _border_model(self):
        return self.layout_control.border_model()

    def _begin_border_drag(self, border, edges, position):
        return self._border_interaction.begin(border, edges, position)

    def _move_border_drag(self, position):
        return self._border_interaction.move(position)

    def _apply_border_weights(self, weights):
        return self.layout_control.apply_border_weights(weights)

    def _flush_border_drag(self):
        return self._border_interaction.flush()

    def _finish_border_drag(self, border, position):
        return self._border_interaction.finish(border, position)

    def _cancel_border_drag(self):
        if hasattr(self, '_border_interaction'):
            self._border_interaction.cancel()

    def _reset_border(self, border, edges):
        return self.layout_control.reset_border(border, edges)

    def _reset_preset_pair(self, key):
        return self.layout_control.reset_preset_pair(key)

    # ---- 一大五小：手动几何保持视频 HWND 不变，拖动只调整区域比例 ----
    def corner_ratios(self) -> dict:
        """导出独立比例；不依赖当前布局是否显示、窗口尺寸或全屏状态。"""
        return self.layout_control.corner_ratios()

    def restore_corner_ratios(self, saved) -> None:
        """旧配置或非法字段使用默认值；边界也排除 NaN、无穷值和布尔值。"""
        return self.layout_control.restore_corner_ratios(saved)

    def reset_corner_ratios(self) -> None:
        """恢复全部区域比例；保留房间、播放器和每个格子的音频设置。"""
        return self.layout_control.reset_corner_ratios()

    def _corner_area(self) -> QRect:
        return self.layout_control.corner_area()

    def _reset_corner(self, target) -> None:
        return self.layout_control.reset_corner(target)

    def _corner_rectangles(self, weights, area):
        return self.layout_control.corner_rectangles(weights, area)

    def _relayout_corner(self, *, apply_visibility: bool = False) -> None:
        return self.layout_control.relayout_corner(apply_visibility=apply_visibility)

    def visible_tiles(self) -> list[Tile]:
        return [tile for tile in self.tiles if tile.isVisible()]

    def video_slots(self) -> list[Tile]:
        """当前布局分配的画面格，包含因窗口状态暂时隐藏的空位。"""
        if not self.free_page and not self._capacity():
            return self.tiles
        panes = self.pane_danmaku
        chat_cells = panes.bindings()
        return [tile for cell, tile in panes.cell_tiles().items() if cell not in chat_cells]

    def hidden_count(self) -> int:
        return sum(1 for tile in self.tiles if not tile.isVisible())

    def dragEnterEvent(self, event):
        self.dragMoveEvent(event)

    def dragMoveEvent(self, event):
        if self.free_page:
            return handle_follow_drop(self, event)
        if self.snap_grid.can_drop(event.mimeData(), event.position().toPoint()):
            event.acceptProposedAction()
        elif not handle_room_link(self, event):
            event.ignore()

    def dragLeaveEvent(self, event):
        self.snap_grid.hide_drag_guide()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        if self.free_page:
            return handle_follow_drop(self, event, commit=True)
        if self.snap_grid.drop(event.mimeData(), event.position().toPoint()):
            event.acceptProposedAction()
        elif not handle_room_link(self, event, commit=True):
            event.ignore()

    def contextMenuEvent(self, event):
        if self.snap_grid.open_menu(event.pos(), event.globalPos()):
            event.accept()
        else:
            super().contextMenuEvent(event)

    def paint_backdrop(self, painter, exposed, *, area=None, custom_layout=False):
        if theme._skin_active:
            controller = getattr(self.window(), 'skin_controller', None)
            if custom_layout and controller is not None and controller.layer.mask > 0:
                backdrop = theme.qcolor(theme.BG)
                backdrop.setAlphaF(.84)
                painter.fillRect(exposed, backdrop)
        else:
            painter.fillRect(exposed, theme.qcolor(theme.BG))
            option = QStyleOption()
            option.initFrom(self)
            if area is not None:
                option.rect = area
            self.style().drawPrimitive(QStyle.PE_Widget, option, painter, self)

    def _has_custom_backdrop(self):
        return self.picture_in_picture_tiles is None and (self.free_page is not None or self.snap_grid.size)

    def refresh_fitted_video_corners(self):
        for tile in self.tiles:
            tile.presentation_control.refresh_fitted_corners()

    def paint_tile_backdrop(self, tile, painter, exposed):
        controller = getattr(self.window(), 'skin_controller', None)
        if controller is None or not controller.layer.isVisible():
            if tile.property('videoAdapted'):
                offset = tile.mapTo(self, QPoint())
                painter.save()
                painter.translate(-offset)
                self.paint_backdrop(painter, exposed.translated(offset), area=self.rect())
                painter.restore()
            return
        layer = controller.layer
        offset = layer.mapFromGlobal(tile.mapToGlobal(QPoint()))
        painter.save()
        painter.translate(-offset)
        layer.paint_background(painter, exposed.translated(offset))
        painter.restore()
        if self._has_custom_backdrop():
            self.paint_backdrop(painter, exposed, custom_layout=True)

    def paintEvent(self, event) -> None:
        custom_layout = self._has_custom_backdrop()
        if theme._skin_active and not custom_layout:
            return
        with QPainter(self) as painter:
            self.paint_backdrop(painter, event.rect(), custom_layout=custom_layout)

    def set_interactive_resize(self, active: bool) -> None:
        return self.layout_control.set_interactive_resize(active)

    def finish_resize(self) -> None:
        return self.layout_control.finish_resize()

    def _flush_resize(self) -> None:
        trace = getattr(getattr(self.window(), 'dpi_control', None), 'move_trace', None)
        if trace is None or not self._resize_pending:
            return self.layout_control.flush_resize()
        trace.mark('layout-begin')
        try:
            return self.layout_control.flush_resize()
        finally:
            trace.mark('layout-end')

    def hideEvent(self, event) -> None:
        if self.control_bar_occlusion is not None:
            self.control_bar_occlusion.stop_watching()
        self.set_interactive_resize(False)
        self._relayout_timer.stop()
        self._cancel_border_drag()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.control_bar_occlusion is not None:
            self.control_bar_occlusion.start_watching()
        if self._quick_danmaku_layer is not None:
            self._quick_danmaku_layer.show()
        if self._resize_on_show:
            self._resize_pending = True
            self._flush_resize()

    def closeEvent(self, event) -> None:
        self.set_interactive_resize(False)
        self._relayout_timer.stop()
        self._cancel_border_drag()
        super().closeEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if getattr(self, '_fullscreen_layout_pending', False):
            return
        if self.picture_in_picture_tiles is not None:
            self._relayout_picture_in_picture()
            if self._quick_danmaku_layer is not None:
                self._quick_danmaku_layer.resize()
            return
        if self._sidebar_animating:
            if self._quick_danmaku_layer is not None:
                self._quick_danmaku_layer.move_window()
            return
        if self._quick_danmaku_layer is not None:
            self._quick_danmaku_layer.resize()
        self._cancel_border_drag()
        if (self._interactive_resize and self.fullscreen_tile is None
                and (self.free_page or self.layout_id == "corner" or self.layout_id in self._partitions)):
            self._resize_pending = True
            dpi = getattr(self.window(), 'dpi_control', None)
            if dpi is not None and dpi.moving_across_screens:
                self._resize_timer.stop()
                # Windows still adjusts the caption and borders by a few pixels.
                # Keep the native videos in place until DPI is committed on release.
                if not dpi.dpi_held:
                    self._flush_resize()
            elif not self._resize_timer.isActive() and not display_change_pending(self):
                self._resize_timer.start()
            return
        if self.fullscreen_tile is None and self.free_page:
            self.layout_control.relayout_free()
            return
        if (self.fullscreen_tile is None and hasattr(self, "_partitions")
                and (self.layout_id == "corner" or self.layout_id in self._partitions)):
            # The native fullscreen frame can deliver the restored wall size
            # after the presenter already put the target in its original slot.
            if self._applied_preset_viewport != self._preset_viewport() or self._resize_on_show:
                if self.layout_id == "corner":
                    self._relayout_corner()
                else:
                    self._relayout_preset()
            return
        # 兼容未指定预设的旧自动模式，仍由网格布局管理。
        if self.fullscreen_tile is None and self.layout_id == "auto":
            self._relayout_timer.start()
