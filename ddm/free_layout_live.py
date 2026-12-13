"""Connect the shared free-layout drawer to the playing wall."""
from dataclasses import replace

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QRegion
from PySide6.QtWidgets import QApplication

from . import theme
from .free_layout import grid_marks
from .free_layout_canvas import LayoutCanvas
from .free_layout_input import DrawingWallInput
from .tile_widgets import Tile
from .ui import ActionButton


class LiveDrawingCanvas(LayoutCanvas):
    """Draw in the wall's gaps while native video widgets keep their input."""

    def __init__(self, wall):
        super().__init__(wall)
        self.setParent(wall)
        self.setObjectName('LiveDrawingCanvas')
        self.setMinimumSize(0, 0)
        self.setAttribute(Qt.WA_NativeWindow)
        self.hide()

    def reset_gesture(self):
        self.hide()
        super().reset_gesture()

    def show_in_gaps(self):
        if not self.position_over_gaps():
            self.reset_gesture()
            return False
        self.setCursor(Qt.CrossCursor)
        self.show()
        self.raise_()
        self.setFocus(Qt.OtherFocusReason)
        return True

    def position_over_gaps(self):
        self.setGeometry(self.wall.rect())
        region = QRegion(self.frame().toAlignedRect())
        for pane in self.panes:
            region -= QRegion(self.tile_rect(pane.box).toAlignedRect())
        self.setMask(region)
        return not region.isEmpty()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            self.wall.paint_backdrop(painter, event.rect(), area=self.rect(), custom_layout=True)
            if self.show_grid:
                painter.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 1))
                for axis, count in enumerate(self.grid_spec):
                    for mark in grid_marks(count):
                        painter.drawLine(self.guides.line(axis, mark))
            if self.candidate:
                accent = QColor(theme.ERROR if self.reason else theme.ACCENT)
                brush = QColor(accent)
                brush.setAlpha(38)
                painter.setPen(QPen(accent, 2))
                painter.setBrush(brush)
                for pane in self.candidate[len(self.panes):]:
                    painter.drawRoundedRect(self.tile_rect(pane.box).adjusted(1, 1, -1, -1), 5, 5)
            self.guides.paint(painter)


class MoveHandle(ActionButton):
    """Move the pane without taking over the video content drag."""

    def __init__(self, wall):
        super().__init__('移动', wall)
        self.cell = -1
        self.setAutoDefault(False)
        self.setAccessibleName('移动选中的格子')
        self.setToolTip('拖动手柄移动选中的格子')
        self.setCursor(Qt.SizeAllCursor)
        self.setStyleSheet('padding: 0; min-height: 0; min-width: 0;')
        self.setAttribute(Qt.WA_NativeWindow)
        self.setFixedSize(48, 23)
        self.hide()


class LiveWallEditing(QObject):
    """Translate the shared editor's commands to the wall's owned layout."""

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.wall = wall = editor.host.wall
        self.canvas = editor.canvas
        self.handle = MoveHandle(wall)
        self.input = DrawingWallInput(self)
        self.target = None
        self.draft_tiles = ()
        self.lock = editor.icon_button(editor.pane_actions, '锁定格子', 'unlock', self.toggle_lock)
        self.lock.setCheckable(True)
        editor.pane_actions.addWidget(editor.delete)
        self.exchange = editor.button(editor.drawer.commands, '与画面格换位', self.open_exchange_menu)
        editor.pick.setText('点选画面格边框')
        editor.drawer.toggle.toggled.connect(self.drawer_toggled)
        editor.drag_mode.valueChanged.connect(self.drag_mode_changed)
        editor.drag_mode.buttons['pen'].clicked.connect(self.arm_pen)
        editor.destroyed.connect(self.canvas.deleteLater)
        editor.destroyed.connect(self.handle.deleteLater)

        wall.layoutChanged.connect(editor.close)
        wall.layoutRatiosChanged.connect(self.refresh)
        wall.presentationChanged.connect(self.presentation_changed)
        wall._border_interaction.freePaneSelected.connect(self.select_border)
        wall.installEventFilter(self)

    @property
    def presentation(self):
        return self.wall.layout_control.free_presentation(self.wall._corner_area())

    def editing_wall(self):
        return (self.editor.isVisible() and self.wall.isVisible() and self.wall.fullscreen_tile is None
                and self.wall.picture_in_picture_tiles is None)

    def being_shown(self):
        return self.editing_wall() and self.editor.drawer.toggle.isChecked()

    @property
    def pen_mode(self):
        return self.editor.drag_mode.value() == 'pen'

    def drag_hint(self):
        if self.pen_mode:
            return '拖画面移动，拖边缘或角落缩放。'
        return '拖「移动」按钮调整位置，拖画面换位。'

    def drag_mode_changed(self, value):
        self.input.cancel()
        if value == 'pointer':
            self.editor.sync(self.canvas.index, self.canvas.indices)
        else:
            self.update_handle()
            self.editor.hint.setText(self.drag_hint())

    def arm_pen(self):
        if self.canvas.tool is None:
            self.editor.arm('画面')

    def restore_brush(self, brush):
        if brush is not None and self.pen_mode and self.being_shown():
            self.editor.set_brush(brush)

    def configure_canvas(self):
        editor, canvas, wall = self.editor, self.canvas, self.wall
        page = self.presentation
        direction = '竖屏' if wall.layout_id.endswith(':portrait') else '横屏'
        canvas.direction = canvas.wall_direction = direction
        canvas.wall_margins = wall.grid.contentsMargins()
        canvas.setGeometry(wall.rect())
        canvas.set_grid_spec(editor.grid_specs[direction])
        canvas.fitted, canvas.frame_aspect = page.fitted, page.aspect if page.fitted else None
        editor.edit_collapsed = page is not wall.free_page
        editor.add_video.setEnabled(page.video_count < 16)

    def shown(self):
        self.wall._border_interaction.drawing = self
        QApplication.instance().installEventFilter(self.input)
        draft = self.editor.drawing_draft
        self.editor.name.setText(draft.name if draft else self.wall.free_page.name)
        self.refresh()

    def detach(self):
        QApplication.instance().removeEventFilter(self.input)
        if self.wall._border_interaction.drawing is self:
            self.wall._border_interaction.drawing = None
        self.hidden()

    def hidden(self):
        self.input.cancel()
        self.wall._cancel_border_drag()
        self.canvas.reset_gesture()
        self.set_handle_target(None)

    def presentation_changed(self):
        if not self.editor.isVisible():
            return
        available = self.wall.fullscreen_tile is None and self.wall.picture_in_picture_tiles is None
        self.editor.drawer.setVisible(available)
        if available:
            self.refresh()
        else:
            self.hidden()

    def drawer_toggled(self, expanded):
        if not self.editor.isVisible():
            return
        if expanded:
            self.refresh()
        else:
            self.hidden()
            self.editor.add_video.setChecked(False)
            self.editor.add_chat.setChecked(False)

    def refresh(self):
        if not self.editor.isVisible() or self.wall.free_page is None:
            return
        if self.editor.drawing_draft:
            self.draft_tiles = tuple(self.wall.tiles)
        panes, canvas = self.presentation.panes, self.canvas
        selected = {(canvas.panes[i].kind, canvas.panes[i].number) for i in canvas.indices}
        primary = canvas.panes[canvas.index] if canvas.index >= 0 else None
        keys = [(p.kind, p.number) for p in panes]
        pick = keys.index((primary.kind, primary.number)) if primary and (primary.kind, primary.number) in keys else -1
        indices = {i for i, key in enumerate(keys) if key in selected}
        self.editor.sync(pick, indices)

    def select_border(self, index):
        if not self.editing_wall():
            return
        if self.editor.picking:
            self.canvas.selected.emit(index)
            return
        selection = {index}
        if QApplication.keyboardModifiers() & Qt.ControlModifier:
            selection ^= self.canvas.indices
        self.editor.sync(index, selection)

    def selection_changed(self, index, pane):
        locked = bool(pane and pane.locked)
        label = '解锁格子' if locked else '锁定格子'
        self.lock.setEnabled(pane is not None)
        self.lock.kind = 'lock' if locked else 'unlock'
        self.lock.setChecked(locked)
        self.lock.setToolTip(label)
        self.lock.setAccessibleName(label)
        self.lock.update()
        chat = pane is not None and pane.kind == '弹幕'
        self.exchange.setVisible(chat)
        self.exchange.setEnabled(chat and not pane.locked)
        self.editor.geometry_fields.setEnabled(pane is not None and not pane.locked)
        self.handle.cell = index
        self.update_handle()

    def update_handle(self):
        index, wall = self.handle.cell, self.wall
        panes = self.presentation.panes if wall.free_page is not None else ()
        visible = (0 <= index < len(panes) and not panes[index].locked and self.being_shown()
                   and not self.pen_mode)
        self.set_handle_target(wall._preset_widgets().get(index) if visible else None)

    def set_handle_target(self, target):
        previous = self.target
        if target is not previous:
            if previous is not None:
                previous.removeEventFilter(self)
            self.target = target
            self.handle.setParent(target or self.wall)
            if target is not None:
                target.installEventFilter(self)
        self.position_handle()
        if target is not previous:
            for pane in (previous, target):
                if isinstance(pane, Tile):
                    pane.presentation_control.layout_status_badges()
                    pane._update_quick_danmaku_mask()

    def position_handle(self):
        target, handle = self.target, self.handle
        visible = bool(target and target.isVisible() and target.width() >= 10 and target.height() >= 10)
        handle.setVisible(visible)
        if visible:
            width, height = min(48, target.width()), min(23, target.height())
            left = (target.width() - width) // 2
            header = getattr(target, 'header', None)
            top = header.geometry().bottom() + 5 if header is not None else 8
            if isinstance(target, Tile):
                controls = target.controls.layout_rect
                height = min(theme.TILE_CONTROL_HEIGHT, target.height())
                available = controls.left() - 6
                if available >= 22:
                    width = min(width, available)
                    left, top = available - width, controls.top()
                else:
                    left, top = max(0, min(controls.left(), target.width() - width)), controls.bottom() + 5
            handle.setFixedSize(width, height)
            handle.setText('移动' if width >= 42 and height >= 20 else '↕')
            handle.move(left, max(0, min(top, target.height() - height)))
            handle.raise_()

    def eventFilter(self, watched, event):
        if watched is self.target and event.type() in (QEvent.Resize, QEvent.Show, QEvent.Hide):
            self.position_handle()
        if watched is self.wall and event.type() in (QEvent.Resize, QEvent.Show, QEvent.Hide):
            QTimer.singleShot(0, self, self.wall_resized)
        return super().eventFilter(watched, event)

    def wall_resized(self):
        if not self.editor.isVisible() or self.wall.free_page is None:
            return
        if not self.wall.isVisible():
            self.canvas.reset_gesture()
        elif self.canvas.isVisible() and not self.canvas.position_over_gaps():
            self.editor.escape_tool()
        elif not self.canvas.isVisible():
            self.configure_canvas()
        self.update_handle()

    def arm_canvas(self):
        opened = self.canvas.show_in_gaps()
        if not opened:
            self.editor.add_video.setChecked(False)
            self.editor.add_chat.setChecked(False)
            self.editor.hint.setText('请先移动或缩小格子，留出绘制空间')
        self.update_handle()
        return opened

    def commit_edit(self, panes, index, indices):
        editor, wall = self.editor, self.wall
        page = wall.free_page
        if editor.edit_collapsed:
            return
        proposed = {(p.kind, p.number): p for p in panes}
        for p in page.panes:
            if p.locked and proposed[p.kind, p.number].box != p.box:
                editor.sync(index)
                editor.hint.setText('请先解锁要调整的格子')
                return
        try:
            candidate = page.with_panes(panes)
        except ValueError as error:
            editor.hint.setText(str(error))
            return
        brush = self.canvas.tool
        selected = {index} if indices is None else indices
        selected_panes = {panes[i] for i in selected if 0 <= i < len(panes)}
        new_indices = {i for i, p in enumerate(candidate.panes) if p in selected_panes}
        primary = candidate.panes.index(panes[index]) if index >= 0 else -1
        wall.layout_control.commit_free_page(candidate)
        editor.sync(primary, new_indices)
        if brush:
            editor.set_brush(brush)
        if len(candidate.panes) > len(page.panes):
            message = f'格子已加入当前墙。可点击「{editor.save_button.text()}」保存。'
            if page.collapsed is not None and candidate.collapsed is None:
                message = '格子已加入当前墙。关注栏收起时自动排布。'
            editor.hint.setText(message)

    def delete_selected(self):
        selected = self.canvas.indices
        if not selected:
            return
        if any(self.presentation.panes[index].locked for index in selected):
            self.editor.hint.setText('请先解锁要移除的格子')
            return
        self.set_handle_target(None)
        if self.wall.layout_control.delete_free_selection(selected):
            self.refresh()
        else:
            self.update_handle()

    def toggle_lock(self):
        index = self.canvas.index
        if index >= 0:
            pane = self.presentation.panes[index]
            self.editor.change_pane(index, locked=not pane.locked)

    def open_exchange_menu(self):
        menu = self.wall.pane_danmaku.free_exchange_menu(self.canvas.index, self.exchange)
        if menu.isEmpty():
            self.editor.hint.setText('没有可换位的画面格，请先检查格子是否锁定')
            menu.deleteLater()
            return
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.exchange.mapToGlobal(self.exchange.rect().bottomLeft()))

    def update_draft(self):
        editor, wall = self.editor, self.wall
        page = wall.free_layouts.applied[editor.draft_key]
        tiles = wall.tiles if wall.layout_id == editor.draft_key else self.draft_tiles
        editor.drawing_draft.update(page, tiles, editor.name.text(), editor.host.sidebar.collapsed)

    def save_preset(self):
        editor = self.editor
        try:
            if editor.drawing_draft:
                self.update_draft()
                editor.drawing_draft.save_preset(editor.directory)
            else:
                self.wall.free_layouts.save_applied(self.wall.layout_id)
        except (OSError, ValueError) as error:
            editor.show_save_error(f'保存预设失败 · {error}')
        else:
            editor.hint.setText('已另存为新预设' if editor.drawing_draft else '已保存当前排布到预设')
