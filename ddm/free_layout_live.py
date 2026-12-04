"""Geometry tools for the real free-layout wall."""
from dataclasses import replace

from PySide6.QtCore import QEvent, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QRegion
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QVBoxLayout, QWidget

from . import theme
from .free_layout import Pane, grid_marks, grid_spec
from .free_layout_canvas import LayoutCanvas
from .ui import ActionButton, HintLabel


class LiveDrawingCanvas(LayoutCanvas):
    """Reuse the drawing gesture in gaps, leaving every real tile as a drop target."""

    def __init__(self, wall):
        super().__init__(wall)
        self.setParent(wall)
        self.setMinimumSize(0, 0)
        self.setAttribute(Qt.WA_NativeWindow)
        self.wall_margins = wall.grid.contentsMargins()
        self.hide()

    def arm(self, kind):
        self.reset_gesture()
        page = self.wall.free_page
        self.direction = self.wall_direction = '竖屏' if self.wall.layout_id.endswith(':portrait') else '横屏'
        self.panes = list(page.panes)
        self.fitted = page.fitted
        self.frame_aspect = page.aspect if page.fitted else None
        number = max((pane.number for pane in self.panes if pane.kind == kind), default=0) + 1
        self.tool = Pane(kind, number, (0, 0, 250, 250))
        if not self.position_over_gaps():
            self.reset_gesture()
            self.message.emit('请先移动或缩小格子，留出绘制空间')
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
                painter.drawRoundedRect(self.tile_rect(self.candidate[-1].box).adjusted(1, 1, -1, -1), 5, 5)
            self.guides.paint(painter)


class MoveHandle(ActionButton):
    """A separate grip keeps the normal video surface and its controls interactive."""

    def __init__(self, wall):
        super().__init__('移动', wall)
        self.interaction = wall._border_interaction
        self.cell = -1
        self.setAutoDefault(False)
        self.setAccessibleName('移动选中的格子')
        self.setToolTip('拖动手柄移动选中的格子')
        self.setCursor(Qt.SizeAllCursor)
        self.setStyleSheet('padding: 0; min-height: 0; min-width: 0;')
        self.setAttribute(Qt.WA_NativeWindow)
        self.setFixedSize(48, 23)
        self.hide()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.interaction.begin_free(self, self.cell, 'move', event.globalPosition().toPoint())
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.interaction.drag and self.interaction.drag['border'] is self:
            self.interaction.move(event.globalPosition().toPoint())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.interaction.finish(self, event.globalPosition().toPoint())
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.interaction.cancel()
        else:
            super().keyPressEvent(event)


class FreeLayoutLiveTools(QFrame):
    @classmethod
    def open_on_wall(cls, host):
        wall = host.wall
        if (wall.free_page is None or host._closing or wall.fullscreen_tile is not None
                or wall.picture_in_picture_tiles is not None):
            return None
        workspace = host.plugins._workspace_pages
        if workspace is not None and not workspace.close_active():
            return None
        tools = host._content.findChild(cls)
        if tools is None:
            tools = cls(host)
            layout = host._content.layout()
            layout.insertWidget(layout.indexOf(wall), tools)
        tools.show()
        tools.set_expanded(True)
        return tools

    def __init__(self, host):
        super().__init__(host._content)
        self.host = host
        self.wall = host.wall
        self.setObjectName('FreeLayoutLiveTools')
        self.canvas = LiveDrawingCanvas(self.wall)
        self.move_handle = MoveHandle(self.wall)
        self.canvas.committed.connect(self.add_pane)
        self.canvas.escapeRequested.connect(self.cancel_drawing)
        self.canvas.drawing_shortcuts = host.shortcuts
        host.shortcut_control.bindingsChanged.connect(self.set_shortcuts)
        self.move_target = None
        self.resume_after_presentation = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 4, 8, 4)
        outer.setSpacing(3)
        primary = QHBoxLayout()
        primary.setSpacing(6)
        outer.addLayout(primary)
        self.toggle = ActionButton('收起绘制工具')
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self.set_expanded)
        primary.addWidget(self.toggle)
        primary.addStretch()
        self.save = ActionButton('保存预设')
        self.save.clicked.connect(self.save_preset)
        primary.addWidget(self.save)

        self.detail = QWidget(self)
        body = QVBoxLayout(self.detail)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(3)
        actions = QHBoxLayout()
        body.addLayout(actions)
        self.draw_video = ActionButton('绘制画面格')
        self.draw_chat = ActionButton('绘制弹幕格')
        for button, kind in ((self.draw_video, '画面'), (self.draw_chat, '弹幕')):
            button.setCheckable(True)
            button.clicked.connect(lambda checked, kind=kind: self.arm(kind) if checked else self.cancel_drawing())
            actions.addWidget(button)
        actions.addStretch()
        self.exchange = ActionButton('与画面格换位')
        self.exchange.clicked.connect(self.open_exchange_menu)
        actions.addWidget(self.exchange)
        outer.addWidget(self.detail)
        selection = QHBoxLayout()
        body.addLayout(selection)
        self.panes = QComboBox()
        self.panes.setAccessibleName('选中格子')
        self.panes.currentIndexChanged.connect(self.sync_selection)
        selection.addWidget(self.panes, 1)
        self.lock = ActionButton('锁定格子')
        self.lock.clicked.connect(self.toggle_lock)
        selection.addWidget(self.lock)
        self.hint = HintLabel()
        body.addWidget(self.hint)
        self.canvas.message.connect(self.hint.setText)

        self.wall.layoutChanged.connect(self.close_tools)
        self.wall.layoutRatiosChanged.connect(self.refresh_panes)
        self.wall.presentationChanged.connect(self.sync_presentation)
        self.wall._border_interaction.freePaneSelected.connect(self.select_cell)
        self.wall.installEventFilter(self)

    def set_shortcuts(self, shortcuts):
        self.canvas.drawing_shortcuts = shortcuts

    def set_expanded(self, expanded):
        with QSignalBlocker(self.toggle):
            self.toggle.setChecked(expanded)
        self.toggle.setText('收起绘制工具' if expanded else '展开绘制工具')
        self.detail.setVisible(expanded)
        self.save.setVisible(expanded)
        if expanded:
            self.refresh_panes()
            self.hint.setText('选中格子后可拖动手柄或边角')
        else:
            self.cancel_drawing()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_panes()

    def hideEvent(self, event):
        self.cancel_drawing()
        super().hideEvent(event)

    def close_tools(self):
        self.resume_after_presentation = False
        self.hide()

    def sync_presentation(self):
        if self.wall.fullscreen_tile is not None or self.wall.picture_in_picture_tiles is not None:
            if self.isVisible():
                self.resume_after_presentation = True
                self.hide()
        elif self.resume_after_presentation:
            self.resume_after_presentation = False
            self.show()

    def refresh_panes(self):
        if self.canvas.isVisible():
            self.cancel_drawing()
        page = self.wall.free_page
        selected = self.panes.currentData()
        blocked = self.panes.blockSignals(True)
        self.panes.clear()
        if page is not None:
            for pane in page.panes:
                self.panes.addItem(pane.label + (' · 已锁定' if pane.locked else ''), (pane.kind, pane.number))
            index = self.panes.findData(selected)
            self.panes.setCurrentIndex(max(0, index))
        self.panes.blockSignals(blocked)
        self.sync_selection()

    def select_cell(self, index):
        if self.isVisible() and self.toggle.isChecked():
            self.panes.setCurrentIndex(index)

    def sync_selection(self):
        wall = self.wall
        index = self.panes.currentIndex()
        page = wall.free_page
        pane = page.panes[index] if page is not None and 0 <= index < len(page.panes) else None
        self.lock.setEnabled(pane is not None)
        self.lock.setText('解锁格子' if pane and pane.locked else '锁定格子')
        self.exchange.setVisible(pane is not None and pane.kind == '弹幕')
        self.exchange.setEnabled(pane is not None and not pane.locked)
        self.draw_video.setEnabled(page is not None and page.video_count < 16)
        visible = (self.isVisible() and self.toggle.isChecked() and wall.isVisible() and pane is not None
                   and not pane.locked and not self.canvas.isVisible()
                   and wall.fullscreen_tile is None and wall.picture_in_picture_tiles is None)
        target = wall._preset_widgets().get(index) if visible else None
        if target is not self.move_target:
            if self.move_target is not None:
                self.move_target.removeEventFilter(self)
            self.move_target = target
            self.move_handle.setParent(target or wall)
            if target is not None:
                target.installEventFilter(self)
        self.move_handle.cell = index
        self.position_handle()

    def position_handle(self):
        target = self.move_target
        handle = self.move_handle
        visible = bool(target and target.isVisible() and target.width() >= 10 and target.height() >= 10)
        handle.setVisible(visible)
        if visible:
            width, height = min(48, target.width()), min(23, target.height())
            header = getattr(target, 'header', None)
            top = header.geometry().bottom() + 5 if header is not None else 8
            handle.setFixedSize(width, height)
            handle.setText('移动' if width >= 42 and height >= 20 else '↕')
            handle.move((target.width() - width) // 2, min(top, target.height() - height))
            handle.raise_()

    def eventFilter(self, watched, event):
        if watched is self.move_target and event.type() in (QEvent.Resize, QEvent.Show, QEvent.Hide):
            self.position_handle()
        if watched is self.wall and event.type() in (QEvent.Resize, QEvent.Show, QEvent.Hide):
            # The wall applies its pane rectangles after the resize notification.
            QTimer.singleShot(0, self, self.sync_wall_visibility)
        return super().eventFilter(watched, event)

    def sync_wall_visibility(self):
        if not self.wall.isVisible() or self.wall.fullscreen_tile is not None:
            self.cancel_drawing()
        elif self.canvas.isVisible() and not self.canvas.position_over_gaps():
            self.cancel_drawing()
        self.sync_selection()

    def arm(self, kind):
        if self.wall.free_page is None or self.wall.fullscreen_tile is not None:
            self.cancel_drawing()
            return
        if self.host.sidebar.collapsed:
            self.host.sidebar.set_collapsed(False, animate=False)
        settings = self.host.settings
        self.canvas.show_grid = settings.get('free_layout_show_grid', True)
        self.canvas.set_grid_snap(settings.get('free_layout_snap_grid') is True)
        direction = '竖屏' if self.wall.layout_id.endswith(':portrait') else '横屏'
        grid_specs = settings.get('free_layout_grid_specs')
        self.canvas.set_grid_spec(grid_spec(grid_specs.get(direction) if isinstance(grid_specs, dict) else None))
        if self.canvas.arm(kind):
            self.draw_video.setChecked(kind == '画面')
            self.draw_chat.setChecked(kind == '弹幕')
            self.hint.setText('在空白处拖出格子，按 Esc 退出绘制')
            self.sync_selection()
        else:
            self.cancel_drawing()

    def cancel_drawing(self):
        self.canvas.hide()
        self.canvas.reset_gesture()
        self.draw_video.setChecked(False)
        self.draw_chat.setChecked(False)
        self.sync_selection()

    def add_pane(self, proposal, index):
        wall = self.wall
        page = wall.free_page
        pane = proposal[index]
        try:
            candidate = page.with_added_pane(pane)
        except ValueError as error:
            self.hint.setText(str(error))
            return
        self.cancel_drawing()
        wall.layout_control.commit_free_page(candidate)
        self.panes.setCurrentIndex(self.panes.findData((pane.kind, pane.number)))
        message = '格子已加入当前墙。点击「保存预设」更新模板。'
        if page.collapsed is not None and candidate.collapsed is None:
            message = '格子已加入当前墙。关注栏收起时自动排布。'
        self.hint.setText(message)

    def toggle_lock(self):
        index = self.panes.currentIndex()
        if index < 0:
            return
        self.cancel_drawing()
        self.wall._cancel_border_drag()
        page = self.wall.free_page
        panes = list(page.panes)
        panes[index] = replace(panes[index], locked=not panes[index].locked)
        self.wall.layout_control.commit_free_page(replace(page, panes=tuple(panes)))

    def open_exchange_menu(self):
        if self.wall.free_page is None:
            return
        menu = self.wall.pane_danmaku.free_exchange_menu(self.panes.currentIndex(), self.exchange)
        if menu.isEmpty():
            self.hint.setText('没有可换位的画面格，请先检查格子是否锁定')
            menu.deleteLater()
            return
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.exchange.mapToGlobal(self.exchange.rect().bottomLeft()))

    def save_preset(self):
        try:
            self.wall.free_layouts.save_applied(self.wall.layout_id)
        except (OSError, ValueError) as error:
            self.hint.setText(f'保存预设失败 · {error}')
        else:
            self.hint.setText('已保存当前排布到预设')
