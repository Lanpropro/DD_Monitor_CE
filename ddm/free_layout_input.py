"""Pointer and delete handling for the live free-layout editor."""
from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QCursor, QWindow
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QApplication, QComboBox,
                               QLineEdit, QPlainTextEdit, QScrollBar, QSlider, QTextEdit, QWidget)

from .sidebar_drag import TILE_MIME
from .tile_widgets import Tile


class DrawingWallInput(QObject):
    EDGE_MARGIN = 12
    CONTROLS = (QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QPlainTextEdit,
                QScrollBar, QSlider, QTextEdit)

    def __init__(self, editing):
        super().__init__(editing)
        self.editing = editing
        self.wall = editing.wall
        self.borders = self.wall._border_interaction
        self.press = None

    def cancel(self):
        if self.press is None:
            return
        brush = self.press[3]
        self.press = None
        self.borders.cancel()
        self.release_grab()
        self.editing.restore_brush(brush)

    def release_grab(self):
        if QWidget.mouseGrabber() is self.wall:
            self.wall.releaseMouse()

    def hit(self, point):
        closest = None
        widgets = self.wall._preset_widgets()
        for cell, widget in reversed(tuple(widgets.items())):
            if not widget.isVisible():
                continue
            local = widget.mapFromGlobal(point)
            border = self.wall._pane_borders.get(widget)
            surface = getattr(widget, 'video', None)
            if border:
                areas = (surface.geometry(), widget.rect()) if surface and surface.isVisible() else (widget.rect(),)
                for area in areas:
                    near = QPoint(max(area.left(), min(local.x(), area.right())),
                                  max(area.top(), min(local.y(), area.bottom())))
                    distance = (near - local).manhattanLength()
                    if distance > self.EDGE_MARGIN:
                        continue
                    edges = border.edges_at(near, area=area, margin=self.EDGE_MARGIN)
                    if edges and distance == 0:
                        return cell, edges
                    if edges and (closest is None or distance < closest[0]):
                        closest = distance, cell, edges
            if widget.rect().contains(local):
                return closest[1:] if closest and closest[1] == cell else (cell, 'move')
        return closest[1:] if closest else None

    def pointer_event(self, watched, event):
        kind = event.type()
        if kind == QEvent.UngrabMouse and watched is self.wall:
            self.cancel()
            return False
        if kind == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            control = watched
            button = False
            while control is not self.wall:
                if control is None or (control.isWindow() and not isinstance(control.parentWidget(), Tile)):
                    return False
                button |= isinstance(control, self.CONTROLS)
                control = control.parentWidget()
            point = event.globalPosition().toPoint()
            handle = self.editing.handle
            if watched is handle:
                target = (handle.cell, 'move')
            else:
                target = self.hit(point)
                if target is None:
                    return False
                # Reserve just the corner grip. The rest of a playback button stays clickable.
                if button and (len(target[1]) != 2 or not self.editing.presentation.panes[target[0]].can_drag(target[1])):
                    return False
            self.press = (point, *target, self.editing.canvas.tool, watched is handle)
            self.wall.setFocus(Qt.MouseFocusReason)
            self.wall.grabMouse()
            return True
        if self.press is None:
            return False
        if kind == QEvent.MouseMove:
            if not event.buttons() & Qt.LeftButton:
                self.cancel()
                return False
            point = event.globalPosition().toPoint()
            self.begin_drag_if_needed(point)
            self.borders.set_resize_modifiers(event.modifiers())
            self.borders.move(point)
            return True
        if kind == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            point = event.globalPosition().toPoint()
            origin, cell, _, brush, handle = self.press
            self.begin_drag_if_needed(point)
            self.press = None
            if self.borders.drag is not None:
                self.borders.set_resize_modifiers(event.modifiers())
                self.borders.finish(self.wall, point)
            elif handle and (point - origin).manhattanLength() < QApplication.startDragDistance():
                self.release_grab()
                self.editing.open_lock_menu()
                return True
            else:
                self.editing.select_border(cell)
            self.release_grab()
            self.editing.restore_brush(brush)
            return True
        return False

    def begin_drag_if_needed(self, point):
        origin, cell, edges, _brush, _handle = self.press
        if (self.borders.drag is None and self.editing.presentation.panes[cell].can_drag(edges)
                and (point - origin).manhattanLength() >= QApplication.startDragDistance()):
            self.borders.begin_free(self.wall, cell, edges, origin)

    def owns_key(self, watched):
        host = self.editing.editor.host
        if isinstance(watched, QWidget):
            return watched.window() is host
        if isinstance(watched, QWindow):
            while watched.parent() is not None:
                watched = watched.parent()
            return watched is host.windowHandle()
        return False

    def eventFilter(self, watched, event):
        if not self.editing.editing_wall():
            return False
        kind = event.type()
        if kind in (QEvent.ShortcutOverride, QEvent.KeyPress) and self.owns_key(watched):
            if QApplication.activePopupWidget() or QApplication.activeModalWidget():
                return False
            focus = QApplication.focusWidget()
            if isinstance(focus, (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox)) and not focus.isReadOnly():
                return False
            action = self.editing.canvas._drawing_action(event)
            grouping = action in ('drawing_group', 'drawing_ungroup')
            cancel = event.key() == Qt.Key_Escape and self.press is not None
            restore = None
            if event.key() == Qt.Key_Escape and not cancel and self.borders.zoom.layers:
                restore = self.borders.zoom.owner_at(self.wall.mapFromGlobal(QCursor.pos()))
            if cancel or restore is not None or grouping or action in ('drawing_delete', 'drawing_delete_alt'):
                if kind == QEvent.KeyPress and not event.isAutoRepeat():
                    if cancel:
                        self.cancel()
                    elif restore is not None:
                        self.borders.zoom.reset(restore)
                        self.editing.configure_canvas()
                    elif self.press is None and not self.editing.canvas.drag:
                        if grouping:
                            self.editing.editor.group_selection(action == 'drawing_group')
                        else:
                            self.editing.editor.delete_selected()
                event.accept()
                return True
        if (kind == QEvent.Drop and isinstance(watched, Tile) and watched.parentWidget() is self.wall
                and event.mimeData().hasFormat(TILE_MIME)):
            QTimer.singleShot(0, self.editing, self.editing.refresh)
        if isinstance(watched, QWidget) and self.pointer_event(watched, event):
            event.accept()
            return True
        return False
