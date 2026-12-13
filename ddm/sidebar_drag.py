"""关注栏内部拖拽：单张拖影、鼠标捕获与现有 Qt 落点事件。"""
import logging

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QCursor, QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QLabel, QWidget
from shiboken6 import isValid

from .sidebar_hit_test import widget_at
from .card_drop import remember_card
from .widget_support import DANMAKU_CELL_MIME, DANMAKU_MIME

ROOM_MIME = 'application/x-ddm-room'
TILE_MIME = 'application/x-ddm-tile'
GRID_GRAB_MIME = 'application/x-ddm-grid-grab'
NAV_MIME = 'application/x-ddm-nav'
FOLDER_MIME = 'application/x-ddm-folder'


class SidebarDrag(QObject):
    """拖影按屏幕刷新节奏合并移动；落点每 16 ms 检查一次。"""

    def __init__(self, sidebar):
        super().__init__(sidebar)
        self.sidebar = sidebar
        self.source = None
        self.target = None
        self.ghost = None
        self.owner = None
        self.mime = None
        self.plugin_owner = None
        self.on_finished = None
        self.area = None
        self.snap_grid = None
        self.free_move = None
        self.over_gap = False
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._tick)
        self.visual_timer = QTimer(self)
        self.visual_timer.setTimerType(Qt.PreciseTimer)
        self.visual_timer.timeout.connect(self._move_ghost)

    @property
    def active(self):
        return self.source is not None

    @property
    def wall_pane_drag(self):
        return self.snap_grid is not None and self.mime is not None and (
            self.mime.hasFormat(TILE_MIME) or self.mime.hasFormat(DANMAKU_MIME))

    def start(self, source, mime, pixmap, hotspot, global_pos, *, plugin_owner=None, on_finished=None):
        if self.active:
            return False
        self.source, self.mime = source, mime
        self.plugin_owner, self.on_finished = plugin_owner, on_finished
        self.area = source if isinstance(source, QAbstractScrollArea) else self.sidebar.scroll
        if not pixmap.isNull() and mime.hasFormat(ROOM_MIME):
            remember_card(mime, pixmap, hotspot)
        self.position = QPoint(global_pos)
        self.hotspot = QPoint(hotspot)
        self._last_update = None
        self.owner = self.sidebar.window()
        wall = getattr(self.owner, 'wall', None)
        grid = getattr(wall, 'snap_grid', None)
        pane = mime.hasFormat(DANMAKU_MIME)
        if grid is not None:
            if (pane or mime.hasFormat(TILE_MIME)) and wall.isAncestorOf(source):
                self.snap_grid = grid
            if grid.interactive() and (mime.hasFormat(ROOM_MIME) or self.snap_grid is grid):
                self.snap_grid = grid
                grid.prepare_room_drag(mime)
        self.actions = (Qt.MoveAction if pane or mime.hasFormat(FOLDER_MIME) or mime.hasFormat(TILE_MIME)
                        else Qt.CopyAction | Qt.MoveAction)
        if not pixmap.isNull() and not (pane or mime.hasFormat(TILE_MIME)):
            self.ghost = QLabel(self.owner, Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowTransparentForInput)
            self.ghost.setAttribute(Qt.WA_ShowWithoutActivating)
            self.ghost.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.ghost.setAttribute(Qt.WA_TranslucentBackground)
            self.ghost.setPixmap(pixmap)
            self.ghost.resize(pixmap.deviceIndependentSize().toSize())
        QApplication.instance().installEventFilter(self)
        source.destroyed.connect(self.cancel)
        try:
            if (self.snap_grid is not None and mime.hasFormat(TILE_MIME) and getattr(wall, 'free_page', None)
                    and source in wall.tiles and not wall._border_interaction.drawing_active):
                interaction = wall._border_interaction
                interaction.begin_free(source, wall.tiles.index(source), 'move', source.mapToGlobal(hotspot))
                self.free_move = interaction.drag
            if mime.hasFormat(FOLDER_MIME):
                self.sidebar.start_folder_drag()
            elif mime.hasFormat(NAV_MIME):
                rid = bytes(mime.data(NAV_MIME)).decode()
                self.sidebar.show_drop_indicator(rid, source._index_in_host())
            if self.ghost is not None:
                self.ghost.move(self.position - self.hotspot)
                self.ghost.show()
                if plugin_owner is not None:
                    self.ghost.repaint()
                handle = self.ghost.windowHandle()
                self._set_frame_interval(handle.screen())
                handle.screenChanged.connect(self._set_frame_interval)
            if self.wall_pane_drag:
                self.owner.grabMouse(QCursor(Qt.ClosedHandCursor))
            else:
                self.owner.grabMouse()
            self.owner.grabKeyboard()
            self.timer.start()
            if self.ghost is not None:
                self.visual_timer.start()
            if self.snap_grid is not None:
                self._update_target()
            return self.active
        except BaseException:
            self.cancel()
            raise

    def eventFilter(self, watched, event):
        if not self.active:
            return False
        kind = event.type()
        if kind == QEvent.MouseMove:
            self.position = event.globalPosition().toPoint()
            if not event.buttons() & Qt.LeftButton:
                self.cancel()
            return True
        if kind == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            self.position = event.globalPosition().toPoint()
            self.finish()
            return True
        if kind == QEvent.ShortcutOverride and event.key() == Qt.Key_Escape:
            event.accept()  # Keep the window shortcut from taking Esc before the drag receives it.
            return True
        if kind == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            self.cancel()
            return True
        if kind == QEvent.Wheel:
            self._wheel(event)
            return True
        if (kind == QEvent.ApplicationDeactivate or
                watched is self.owner and kind in (QEvent.WindowDeactivate, QEvent.Hide, QEvent.Close, QEvent.UngrabMouse) or
                watched is self.sidebar and kind == QEvent.Hide or
                self.plugin_owner is not None and watched is self.source and kind in (QEvent.Hide, QEvent.Close)):
            self.cancel()
        return False

    def _wheel(self, event):
        area = self.area
        if not area.viewport().rect().contains(area.viewport().mapFromGlobal(event.globalPosition().toPoint())):
            return
        horizontal = area is self.sidebar.scroll and self.sidebar.list_box.horizontal
        bar = area.horizontalScrollBar() if horizontal else area.verticalScrollBar()
        pixels = event.pixelDelta()
        delta = (pixels.x() or pixels.y()) if horizontal else pixels.y()
        if delta == 0:
            angle = event.angleDelta()
            delta = (angle.y() or angle.x()) / 120 * self.sidebar.list_box.WHEEL_PIXELS
        bar.setValue(bar.value() - round(delta))

    def _tick(self):
        if not self.active:
            return
        if not isValid(self.source) or not self.owner.isVisible():
            self.cancel()
            return
        try:
            area = self.area
            key = (self.position.x(), self.position.y(), area.horizontalScrollBar().value(),
                   area.verticalScrollBar().value())
            if key != self._last_update:
                self._last_update = key
                self._update_target()
        except BaseException:
            self.cancel()
            raise

    def _set_frame_interval(self, screen):
        rate = max(60, screen.refreshRate() if screen is not None else 60)
        self.visual_timer.setInterval(max(1, int(1000 / rate)))

    def _move_ghost(self):
        if self.active and self.ghost is not None:
            target = self.position - self.hotspot
            if self.ghost.pos() != target:
                self.ghost.move(target)

    def _event(self, kind, target):
        point = target.mapFromGlobal(self.position)
        modifiers = QApplication.keyboardModifiers()
        if kind is QDropEvent:
            return kind(QPointF(point), self.actions, self.mime, Qt.LeftButton, modifiers)
        return kind(point, self.actions, self.mime, Qt.LeftButton, modifiers)

    def _leave(self):
        target, self.target = self.target, None
        if target is not None and isValid(target):
            QApplication.sendEvent(target, QDragLeaveEvent())

    def refresh_snap_target(self, grid):
        if self.snap_grid is grid:
            self._last_update = None

    def _update_target(self):
        widget = widget_at(self.position)
        grid = self.snap_grid
        grid_drag = False
        if self.free_move is not None:
            wall = grid.wall
            interaction = wall._border_interaction
            if interaction.drag is not self.free_move:
                self._leave()
                self.over_gap = False
                return
            self.over_gap = False
            if widget is not None and (widget is wall or wall.isAncestorOf(widget)):
                # The moving player is now under the pointer. Hit-test the other
                # original slots instead so the video cannot swallow its own drop.
                point = wall.mapFromGlobal(self.position)
                widget = next((pane for pane in reversed(tuple(wall._preset_widgets().values()))
                               if pane and pane is not self.source and pane.isVisible()
                               and pane.geometry().contains(point)), None)
                self.over_gap = widget is None and wall._corner_area().contains(point)
                interaction.move(self.position)
                interaction.flush()
        if grid is not None:
            wall = grid.wall
            if widget is not None and (widget is wall or wall.isAncestorOf(widget)):
                grid_drag = grid.interactive() and (self.mime.hasFormat(TILE_MIME)
                                                    or self.mime.hasFormat(GRID_GRAB_MIME)
                                                    or self.mime.hasFormat(DANMAKU_CELL_MIME))
                if grid_drag:
                    widget = wall
                if not self.wall_pane_drag:
                    grid.show_drag_guide(self.mime, wall.mapFromGlobal(self.position))
            elif not self.wall_pane_drag:
                grid.hide_drag_guide()
        candidate = None
        while widget is not None:
            if widget.acceptDrops() and widget.isEnabled():
                candidate = widget
                if candidate is self.target:
                    break
                self._leave()
                enter = self._event(QDragEnterEvent, candidate)
                QApplication.sendEvent(candidate, enter)
                if enter.isAccepted():
                    break
                candidate = None
            widget = widget.parentWidget()
        if candidate is not self.target:
            self._leave()
            self.target = candidate
        if self.target is not None:
            QApplication.sendEvent(self.target, self._event(QDragMoveEvent, self.target))
        if self.free_move is not None and self.target is None:
            grid.hide_drag_guide()
        elif self.wall_pane_drag:
            grid.show_wall_pane_drag(self.source, grid.wall if grid_drag else self.target, self.mime, self.position)
        viewport = self.sidebar.scroll.viewport()
        if not viewport.rect().contains(viewport.mapFromGlobal(self.position)):
            self.sidebar.list_box.set_scroll_dir(0)

    def finish(self):
        if not self.active:
            return False
        try:
            hovered = type(self.target).__name__ if self.target is not None else 'none'
            # Exclude our transparent top-level from Qt's mask-based widgetAt lookup.
            if self.ghost is not None:
                self.ghost.hide()
            self._update_target()  # Release position wins over the last throttled move.
            target = self.target
            drop = self._event(QDropEvent, target) if target is not None else None
            self._release_input()  # Playback callbacks must not run with mouse capture held.
            if self.free_move is not None:
                interaction = self.snap_grid.wall._border_interaction
                if interaction.drag is not self.free_move:
                    return False
                if self.over_gap:
                    interaction.finish(self.source, self.position)
                    return True
                interaction.cancel()
                if target in self.snap_grid.wall.tiles:
                    self.snap_grid.wall.tilePairSwapRequested.emit(self.source, target)
                    return True
            if target is not None and isValid(target):
                QApplication.sendEvent(target, drop)
            accepted = drop is not None and drop.isAccepted()
            logging.getLogger(__name__).info('sidebar_drop hovered=%s target=%s accepted=%s',
                hovered, type(target).__name__ if target is not None else 'none', accepted)
            return accepted
        finally:
            self._release_input()
            self._cleanup()

    def cancel(self, *_args):
        if self.active:
            self._release_input()
            self._cleanup()

    def _release_input(self):
        self.timer.stop()
        self.visual_timer.stop()
        QApplication.instance().removeEventFilter(self)
        if QWidget.mouseGrabber() is self.owner:
            self.owner.releaseMouse()
        if QWidget.keyboardGrabber() is self.owner:
            self.owner.releaseKeyboard()
        if self.ghost is not None:
            self.ghost.hide()
        if self.snap_grid is not None:
            self.snap_grid.hide_drag_guide()

    def _cleanup(self):
        source, self.source = self.source, None
        try:
            state, self.free_move = self.free_move, None
            if state is not None and self.snap_grid.wall._border_interaction.drag is state:
                self.snap_grid.wall._border_interaction.cancel()
            self.over_gap = False
            self._leave()
        finally:
            if source is not None and isValid(source):
                source.destroyed.disconnect(self.cancel)
                source._press_pos = None
                if hasattr(source, 'setDown'):
                    source.setDown(False)
            if self.ghost is not None:
                self.ghost.deleteLater()
                self.ghost = None
            self.snap_grid = None
            folder = self.mime.hasFormat(FOLDER_MIME)
            wall_pane = self.mime.hasFormat(TILE_MIME) or self.mime.hasFormat(DANMAKU_MIME)
            plugin = self.plugin_owner is not None
            callback, self.on_finished = self.on_finished, None
            self.plugin_owner = None
            self.area = None
            self.mime = self.owner = None
            try:
                if folder:
                    self.sidebar.end_folder_drag()
                elif not wall_pane and not plugin:
                    self.sidebar.end_drag()
            finally:
                if callback is not None and source is not None and isValid(source):
                    callback()
