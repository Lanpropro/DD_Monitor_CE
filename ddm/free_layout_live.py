"""Connect the shared free-layout drawer to the playing wall."""
from dataclasses import replace

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QRegion
from PySide6.QtWidgets import QApplication, QMenu

from . import theme
from .free_layout import Pane, grid_marks
from .free_layout_canvas import LayoutCanvas
from .free_layout_input import DrawingWallInput
from .free_layout_template_control import TemplateUndo
from .tile_widgets import Tile
from .ui import ActionButton


class LiveDrawingCanvas(LayoutCanvas):
    """Draw in the wall's gaps while native video widgets keep their input."""

    def __init__(self, wall):
        super().__init__(wall)
        self.setParent(wall)
        self.setObjectName('LiveDrawingCanvas')
        self.expand_groups = False
        self.setMinimumSize(0, 0)
        self.setAttribute(Qt.WA_NativeWindow)
        self.setAcceptDrops(True)
        self.gap_press = None
        self.hide()

    def reset_gesture(self):
        self.hide()
        self.gap_press = self.drop_preview = self.drag_room = self.drag_aspect = None
        super().reset_gesture()

    def show_in_gaps(self):
        if not self.position_over_gaps():
            self.reset_gesture()
            return False
        self.setCursor(Qt.CrossCursor)
        self.show()
        self.raise_()
        return True

    def position_over_gaps(self):
        self.setGeometry(self.wall.rect())
        region = QRegion(self.frame().toAlignedRect())
        for pane in self.panes:
            region -= QRegion(self.tile_rect(pane.box).toAlignedRect())
        for layer in self.wall._border_interaction.zoom.layers.values():
            region -= QRegion(self.tile_rect(layer.box).toAlignedRect())
        self.setMask(region)
        return not region.isEmpty()

    def mousePressEvent(self, event):
        if (event.button() == Qt.LeftButton and not self.locked and not self.tool
                and not event.modifiers() & Qt.ControlModifier
                and not self.style_panes and not self.pick_video and self.mask().contains(event.position().toPoint())):
            self.gap_press = event.position()
            number = max((p.number for p in self.panes if p.kind == '画面'), default=0) + 1
            self.tool = Pane('画面', number, (0, 0, 250, 250))
        super().mousePressEvent(event)

    def finish_drag(self, pos, modifiers):
        if self.gap_press is None:
            return super().finish_drag(pos, modifiers)
        if (pos - self.gap_press).manhattanLength() < QApplication.startDragDistance():
            self.select(set())
        else:
            super().finish_drag(pos, modifiers)
        self.gap_press = None
        super().reset_gesture()

    def followed_room(self, rid):
        host = self.editing.editor.host
        if host._tile_of(rid) is not None:
            self.message.emit('这位主播已在墙上，直接拖动画面即可移动')
            return None
        return next((room for room in host.sidebar.rooms() if str(room.get('room_id') or '') == rid), None)

    def dragEnterEvent(self, event):
        self.drag_room = self.drag_aspect = self.drop_preview = None
        rid = self.room_id(event.mimeData())
        if not self.locked and rid and self.followed_room(rid):
            self.drag_room = rid
            self.drag_aspect = self.creation_ratio
            event.acceptProposedAction()

    def place_room(self, rid, panes, index, aspect):
        if len(panes) == len(self.panes) or not self.isVisible():
            return False
        room = self.followed_room(rid)
        return room is not None and self.editing.commit_edit(panes, index, None, room=room)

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
            self.paint_marquee(painter)
            if self.drop_preview:
                self.paint_drop_preview(painter)


class MoveHandle(ActionButton):
    """Offer a grip alongside direct dragging on the playing surface."""

    def __init__(self, wall):
        super().__init__('移动', wall)
        self.cell = -1
        self.locked = False
        self.setAutoDefault(False)
        self.setAccessibleName('移动选中的格子')
        self.setToolTip('拖动可移动格子，单击设置位置锁和比例锁')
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
        self.handle.clicked.connect(self.open_lock_menu)
        self.input = DrawingWallInput(self)
        self.target = None
        self.draft_tiles = ()
        self.last_page = wall.free_page
        draft = editor.drawing_draft
        editor.name.setText(draft.name if draft else wall.free_page.name)
        editor.pane_actions.addWidget(editor.delete)
        self.exchange = editor.button(editor.drawer.commands, '与画面格换位', self.open_exchange_menu)
        editor.pick.setText('点选画面格作为来源')
        editor.drawer.toggle.toggled.connect(self.drawer_toggled)
        self.canvas.editing = self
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

    def drag_hint(self):
        return '拖画面移动或换位，拖边角缩放。Ctrl 拖边角临时放大，指向画面按 Esc 恢复。Alt 暂停吸附。'

    def begin_drag(self):
        # Put the grid behind the native players. A moving cutout would expose
        # the previous frame until the next mask and background paint arrive.
        self.canvas.lower()
        self.canvas.setMask(QRegion(self.canvas.frame().toAlignedRect()))
        self.canvas.show()

    def end_drag(self):
        self.canvas.guides.show_matches([None, None])
        if self.wall.free_page is None or not self.editing_wall():
            self.canvas.hide()
            return
        self.configure_canvas()

    def restore_brush(self, brush):
        if not self.editing_wall():
            return
        if brush is not None and brush.kind != '模板':
            self.editor.set_brush(brush)
        elif not self.canvas.isVisible():
            self.configure_canvas()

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
        canvas.panes = page.panes
        if self.editing_wall() and not editor.edit_collapsed and page.video_count < 16:
            canvas.show_in_gaps()
        else:
            canvas.hide()

    def shown(self):
        self.wall._border_interaction.drawing = self
        QApplication.instance().installEventFilter(self.input)
        self.editor.host._save_timer.start()
        self.refresh()

    def detach(self):
        QApplication.instance().removeEventFilter(self.input)
        if not self.editor.host._closing:
            self.editor.host._save_timer.start()
        self.hidden()
        if self.wall._border_interaction.drawing is self:
            self.wall._border_interaction.drawing = None

    def hidden(self):
        self.input.cancel()
        self.wall._cancel_border_drag()
        self.wall._border_interaction.zoom.reset()
        self.wall._border_interaction.displaced.clear()
        self.canvas.reset_gesture()
        self.set_handle_target(None)
        for border in self.wall._pane_borders.values():
            border.update()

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
        self.editor.host._save_timer.start()
        if self.editor.isVisible() and not expanded and self.canvas.tool:
            # A hidden brush should not keep drawing chat panes on ordinary drags.
            self.refresh()

    def refresh(self):
        if not self.editor.isVisible() or self.wall.free_page is None:
            return
        page = self.wall.free_page
        if self.editor.templates.applying:
            # A main-view source rebind is part of the same template undo step.
            self.last_page = page
        elif page != self.last_page:
            previous, self.last_page = self.last_page, page
            if [(p.kind, p.number) for p in page.panes] == [(p.kind, p.number) for p in previous.panes]:
                self.editor.history.append(previous)
                del self.editor.history[:-50]
            else:
                self.editor.history.clear()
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
        if not self.input.press and QApplication.keyboardModifiers() & Qt.ControlModifier:
            selection ^= self.canvas.indices
        self.editor.sync(index, selection)

    def selection_changed(self, index, pane):
        editor = self.editor
        for border in self.wall._pane_borders.values():
            border.update()
        for switch, state in ((editor.position_lock, pane and pane.locked),
                              (editor.aspect_lock, pane and pane.ratio_locked)):
            with QSignalBlocker(switch):
                switch.setChecked(bool(state))
            switch.setEnabled(pane is not None and not editor.edit_collapsed)
        chat = pane is not None and pane.kind == '弹幕'
        editor.link_chat.setVisible(pane is not None and not chat)
        editor.link_chat.setEnabled(not editor.edit_collapsed)
        self.exchange.setVisible(chat)
        self.exchange.setEnabled(chat and not pane.locked)
        self.handle.cell = index
        self.update_handle()

    def update_handle(self):
        index, wall = self.handle.cell, self.wall
        panes = self.presentation.panes if wall.free_page is not None else ()
        visible = 0 <= index < len(panes) and self.editing_wall()
        self.handle.locked = visible and panes[index].locked
        self.handle.setCursor(Qt.PointingHandCursor if self.handle.locked else Qt.SizeAllCursor)
        self.handle.setAccessibleName('已锁定位置，单击设置锁定' if self.handle.locked else '移动选中的格子，单击设置锁定')
        self.set_handle_target(wall._preset_widgets().get(index) if visible else None)

    def open_lock_menu(self):
        menu = QMenu(self.handle)
        for label, switch in (('锁定位置', self.editor.position_lock), ('锁定格子比例', self.editor.aspect_lock)):
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(switch.isChecked())
            action.setEnabled(switch.isEnabled())
            action.triggered.connect(switch.setChecked)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.handle.mapToGlobal(self.handle.rect().bottomLeft()))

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
                border = self.wall._pane_borders.get(pane)
                if border is not None:
                    border.update()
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
            wide = width >= 42 and height >= 20
            handle.setText(('已锁' if wide else '锁') if handle.locked else ('移动' if wide else '↕'))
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
        if opened:
            self.canvas.setFocus(Qt.OtherFocusReason)
        else:
            self.editor.add_video.setChecked(False)
            self.editor.add_chat.setChecked(False)
            self.editor.hint.setText('请先移动或缩小格子，留出绘制空间')
        self.update_handle()
        return opened

    def commit_edit(self, panes, index, indices, *, room=None):
        editor, wall = self.editor, self.wall
        page = wall.free_page
        if editor.edit_collapsed:
            return
        if self.canvas.template and len(panes) > len(page.panes) and room is None:
            return editor.templates.commit(panes, len(self.canvas.template))
        proposed = {(p.kind, p.number): p for p in panes}
        for p in page.panes:
            if not p.allows_box(proposed[p.kind, p.number].box):
                editor.sync(index)
                editor.hint.setText('请先解锁要调整的格子')
                return
        try:
            candidate = page.with_panes(panes)
        except ValueError as error:
            editor.hint.setText(str(error))
            return
        brush = self.canvas.tool if self.canvas.gap_press is None else None
        selected = {index} if indices is None else indices
        selected_panes = {panes[i] for i in selected if 0 <= i < len(panes)}
        new_indices = {i for i, p in enumerate(candidate.panes) if p in selected_panes}
        primary = candidate.panes.index(panes[index]) if index >= 0 else -1
        wall.layout_control.commit_free_page(candidate)
        if room is not None:
            editor.host.room_placement.drop_room(wall.tiles[primary], str(room['room_id']), room=room)
        editor.sync(primary, new_indices)
        if brush:
            editor.set_brush(brush)
        if len(candidate.panes) > len(page.panes):
            message = f'格子已加入当前墙。可点击「{editor.save_button.text()}」保存。'
            if page.collapsed is not None and candidate.collapsed is None:
                message = '格子已加入当前墙。关注栏收起时自动排布。'
            editor.hint.setText(message)
            if (len(candidate.panes) == len(page.panes) + 1 and primary >= 0
                    and candidate.panes[primary].kind == '弹幕' and not candidate.panes[primary].source):
                wall.pane_danmaku.expand_picker(primary)
        return True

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

    def undo(self):
        if not self.editor.history or self.input.press is not None:
            return
        if isinstance(self.editor.history[-1], TemplateUndo):
            self.editor.templates.undo(self.editor.history[-1])
            return
        self.last_page = self.editor.history.pop()
        self.wall.layout_control.commit_free_page(self.last_page)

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
            editor.templates.populate()
            editor.hint.setText('已另存为新预设' if editor.drawing_draft else '已保存当前排布到预设')
