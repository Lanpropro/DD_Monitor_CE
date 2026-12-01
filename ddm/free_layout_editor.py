"""Free layout drawing in the wall workspace and the standalone preview."""
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QSizeGrip, QSizePolicy, QToolTip, QVBoxLayout, QWidget)

from .free_layout import (DIRECTIONS, SIZE, Pane, blank, decode, demo, duplicate, encode, encode_style,
                          fit_style, problem, read_design, read_style, remove)
from .free_layout_canvas import LayoutCanvas
from .free_layout_rooms import WallRoomCards
from .free_layout_tools import DrawingDrawer, DrawingRatios
from .sidebar_navigation import NavigationButton
from .free_layout_wall import PAGE_KEY, FreePage, default_directory, write_design
from .ui import ActionButton, HintLabel, SegmentedControl, SelectControl, ToggleSwitch


def capture_wall(wall):
    if page := getattr(wall, 'free_page', None):
        portrait = wall.layout_id.endswith(':portrait')
        panes = list(page.panes)
        area = wall._corner_area()
        if page.fitted and not area.isEmpty():
            expanded = FreePage.expand_fitted(panes, area, portrait)
            if not problem(expanded):
                panes = expanded
        return ('竖屏' if portrait else '横屏'), panes
    area = wall._corner_area()
    result = []
    numbers = {}
    if area.isEmpty():
        raise ValueError('当前墙没有可复制的区域')

    def bounds(widget):
        pos = widget.mapTo(wall, QPoint()) - area.topLeft()
        x, y = pos.toTuple()
        return tuple(round(SIZE * v / length) for v, length in (
            (x, area.width()), (y, area.height()), (x + widget.width(), area.width()),
            (y + widget.height(), area.height())))

    for tile in wall.tiles:
        if tile.isVisibleTo(wall) and tile.parentWidget() is not None and wall.isAncestorOf(tile):
            number = len(result) + 1
            numbers[tile] = number
            result.append(Pane('画面', number, bounds(tile)))
    panes = wall.pane_danmaku
    for i, panel in enumerate(panes.rendered(), 1):
        slot = panes.wall_widget(panel)
        if slot is not None and wall.isAncestorOf(slot) and slot.isVisibleTo(wall):
            result.append(Pane('弹幕', i, bounds(slot), numbers.get(panes.target(panel), 0)))
    if reason := problem(result):
        raise ValueError(reason)
    if not result:
        raise ValueError('当前墙没有可见格子')
    direction = '横屏' if area.width() >= area.height() else '竖屏'
    return direction, result


def thumbnail(panes, portrait=False):
    pix = QPixmap(76, 42)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    area = FreePage.board(pix.rect(), portrait)
    painter.fillRect(area, QColor('#171e25'))
    for i in LayoutCanvas.order(panes):
        p = panes[i]
        x, y, r, b = p.box
        painter.fillRect(QRectF(area.x()+x*area.width()/SIZE, area.y()+y*area.height()/SIZE,
                                (r-x)*area.width()/SIZE, (b-y)*area.height()/SIZE)
                         .adjusted(.6, .6, -.6, -.6), QColor('#64a995' if p.kind == '弹幕' else '#587f9b'))
    painter.end()
    return QIcon(pix)


class FreeLayoutEditor(QDialog):
    @classmethod
    def open_on_wall(cls, host, key=None):
        from .workspace_pages import host_workspace
        if host._closing or host._fullscreen_tile is not None:
            return None
        workspace = host_workspace(host, host.plugins)
        if workspace.active and not workspace.close_active():
            return None
        if host.picture_in_picture.moves_main_wall:
            host.picture_in_picture.restore()
        editor = cls(host, on_wall=True)
        idx = 1
        if key:
            match = PAGE_KEY.fullmatch(key)
            idx = editor.library.findData(str(editor.directory / (match[1] + '.json'))) if match else -1
            if idx < 0:
                editor.deleteLater()
                return None
        editor.load_choice(idx)
        editor.follow_wall_direction(host.sidebar.side)
        if key and key == host.wall.layout_id:
            editor.placements[editor.direction] = editor.wall_placements(host.wall.free_page.panes)
            editor.sync()
        editor.original_placements = {d: m.copy() for d, m in editor.placements.items()}
        workspace.show_page('自由布局', editor)
        editor.canvas.setFocus()
        return editor

    def __init__(self, host=None, directory=None, *, on_wall=False):
        super().__init__(host)
        self.on_wall = on_wall
        self.placements = {d: {} for d in DIRECTIONS}
        self.original_placements = {d: {} for d in DIRECTIONS}
        self.cards = None
        if on_wall:
            self.original_wall = host.layout_presets.wall_signature()
            self.setParent(host._content, Qt.Widget)
            self.setAttribute(Qt.WA_DeleteOnClose)
            self.setObjectName('FreeLayoutWallEditor')
            self.setStyleSheet('QDialog#FreeLayoutWallEditor { background: transparent; }')
        self.setWindowTitle('自由布局编辑器')
        if not on_wall:
            self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.host = host
        library = getattr(getattr(host, 'layout_presets', None), 'free', None)
        self.directory = directory or (library.directory if library else default_directory())
        self.pages = demo()
        self.fitted = set()
        self.path = None
        self.history = []
        self.saved = encode('赛事监控', self.pages)
        self.picking = False
        self.canvas = LayoutCanvas(host.wall if on_wall else None)
        bounds = self.screen().availableGeometry()
        if not on_wall:
            self.resize(min(1060, bounds.width() - 36), min(690, bounds.height() - 48))
        outer = QVBoxLayout(self)
        if on_wall:
            outer.setContentsMargins(0, 0, 0, 0)
        else:
            outer.setContentsMargins(18, 10, 18, 10)
        outer.setSpacing(10)
        tools = QHBoxLayout()
        if not on_wall:
            outer.addLayout(tools)
        self.views = SegmentedControl([(d, d) for d in DIRECTIONS], '横屏')
        tools.addWidget(self.views)
        if on_wall:
            self._create_row = QWidget()
            create = QHBoxLayout(self._create_row)
            create.setContentsMargins(0, 0, 0, 0)
        else:
            create = tools
        self._create_heading = QLabel('绘制工具')
        create.addWidget(self._create_heading)
        self.add_video = self.icon_button(create, '绘制画面格', 'filter_all', lambda: self.arm('画面'))
        self.add_chat = self.icon_button(create, '绘制弹幕格', 'danmaku', lambda: self.arm('弹幕'))
        if on_wall:
            create.addStretch()
        self.add_video.setCheckable(True)
        self.add_chat.setCheckable(True)
        tools.addStretch()
        middle = QHBoxLayout()
        outer.addLayout(middle, 1)
        middle.addWidget(self.canvas, 1)
        panel = QFrame(objectName='PluginCard')
        if on_wall:
            self.drawer = DrawingDrawer(self, panel)
            self._portrait_header = QWidget()
            self._portrait_header.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
            header = QHBoxLayout(self._portrait_header)
            header.setContentsMargins(0, 0, 0, 0)
            header.setSpacing(6)
            self._portrait_more = ActionButton('更多工具')
            self._portrait_more.setAutoDefault(False)
            self._portrait_more.setCheckable(True)
            self._portrait_more.toggled.connect(self.show_portrait_details)
            header.addWidget(self._portrait_more)
            self.drawer.body.layout().insertWidget(0, self._portrait_header)
            self._portrait_header.hide()
            self.canvas.setMinimumSize(72, 72)
            self.canvas.setAcceptDrops(True)
            self.canvas.wall_margins = host.wall.grid.contentsMargins()
        else:
            panel.setFixedWidth(218)
            middle.addWidget(panel)
        side = QVBoxLayout(panel)
        if on_wall:
            side.setContentsMargins(8, 6, 8, 6)
        else:
            side.setContentsMargins(12, 14, 12, 12)
        side.setSpacing(7)
        if not on_wall:
            side.addWidget(QLabel('布局预设', objectName='SettingsSectionTitle'))
        self.library = QComboBox()
        self.library.setAccessibleName('打开布局草稿')
        self.library.setIconSize(QSize(54, 30))
        self.library.setMinimumHeight(35)
        side.addWidget(self.library)
        self.library.setVisible(not on_wall)
        self.name = QLineEdit('赛事监控')
        self.name.setAccessibleName('布局名称')
        self.name.setPlaceholderText('布局名称')
        self.name.setMaxLength(60)
        side.addWidget(self.name)
        if on_wall:
            self._tools_panel = side
            side.addLayout(tools)
            side.addWidget(self._create_row)
            try:
                _, original = capture_wall(host.wall)
            except ValueError:
                original = []
            self.cards = WallRoomCards(host, self.canvas, original, self.wall_placements(original))
            self.canvas.room_info = self.cards.room_info
        self._ratio_heading = QLabel('手绘比例')
        side.addWidget(self._ratio_heading)
        self.ratio = DrawingRatios()
        self.ratio.ratioChanged.connect(lambda value: setattr(self.canvas, 'creation_ratio', value))
        side.addWidget(self.ratio)
        if on_wall:
            self._compact_ratio_label = QLabel('比例')
            self._compact_ratio_label.setBuddy(self.ratio.compact)
            self._compact_ratio_label.hide()
            create.insertWidget(3, self._compact_ratio_label)
            create.insertWidget(4, self.ratio.compact)
        self.grid_switch = self.switch(side, '网格参考线')
        if host is not None:
            self.canvas.show_grid = host.settings.get('free_layout_show_grid', True)
        self.grid_switch.setChecked(self.canvas.show_grid)
        self.grid_switch.toggled.connect(self.set_grid_visible)
        self.snap = self.switch(side, '边缘与中心吸附')
        self.snap.setChecked(True)
        if on_wall:
            self.show_wall = self.switch(side, '显示原墙预览')
            self.show_wall.setChecked(bool(self.cards.rooms))
            self.show_wall.setEnabled(bool(self.cards.panes))
            self.show_wall.toggled.connect(self.cards.setVisible)
            self.cards.dismiss.clicked.connect(self.show_wall.click)
            self.cards.setVisible(self.show_wall.isChecked())
            self.copy_wall = self.cards.use_layout
            self.copy_wall.clicked.connect(self.import_wall)
        else:
            self.copy_wall = self.button(side, '沿用原墙排布', self.import_wall)
            self.copy_wall.setVisible(host is not None)
        side.addSpacing(6)
        self.detail = QLabel(objectName='SettingsSectionTitle')
        side.addWidget(self.detail)
        self.geometry_hint = HintLabel()
        side.addWidget(self.geometry_hint)
        actions = self.drawer.commands if on_wall else QHBoxLayout()
        if not on_wall:
            side.addLayout(actions)
        self.duplicate = self.icon_button(actions, '复制格子', 'copy', self.duplicate_selected)
        self.delete = self.icon_button(actions, '移除', 'clear', self.delete_selected)
        self.delete.setToolTip('移除选中的格子（Delete）')
        self.undo_button = self.icon_button(actions, '撤销', 'undo', self.undo)
        self.preview = self.icon_button(actions, '锁定预览', 'eye', self.lock)
        self.preview.setCheckable(True)
        actions.addStretch()
        grouping = QHBoxLayout()
        side.addLayout(grouping)
        self.group_button = self.button(grouping, '组合', lambda: self.group_selection(True))
        self.ungroup = self.button(grouping, '解组', lambda: self.group_selection(False))
        self.group_button.setToolTip('Ctrl+G')
        self.ungroup.setToolTip('Ctrl+Shift+G')
        side.addWidget(QLabel('组合样式', objectName='SettingsSectionTitle'))
        self.style_hint = HintLabel()
        side.addWidget(self.style_hint)
        style_row = QHBoxLayout()
        side.addLayout(style_row)
        self.style_name = QLineEdit(placeholderText='组合样式名称')
        self.style_name.setAccessibleName('组合样式名称')
        self.style_name.setMaxLength(60)
        style_row.addWidget(self.style_name, 1)
        self.save_style = self.button(style_row, '存为样式', self.store_style)
        self.styles = SelectControl()
        self.styles.setAccessibleName('插入组合样式')
        side.addWidget(self.styles)
        self.styles.activated.connect(self.choose_style)
        self.populate_styles()
        self.source_label = QLabel('弹幕来源')
        side.addWidget(self.source_label)
        self.source = SelectControl()
        side.addWidget(self.source)
        self.pick = self.button(side, '在画布点选来源', self.pick_source)
        self.overlay = QCheckBox('允许覆盖画面')
        side.addWidget(self.overlay)
        side.addStretch()
        if not on_wall:
            side.addWidget(HintLabel('示意预览 · 无直播连接'))
        self.hint = HintLabel()
        if on_wall:
            side.addWidget(self.hint)
            footer = self.drawer.footer
        else:
            footer = QHBoxLayout()
            outer.addLayout(footer)
            footer.addWidget(self.hint, 1)
        self.button(footer, '取消编辑', self.cancel)
        self.save_button = self.button(footer, '保存布局', self.save)
        self.save_button.setObjectName('PrimaryButton')
        if not on_wall:
            footer.addWidget(QSizeGrip(self))
        self.library.activated.connect(self.load_choice)
        self.views.valueChanged.connect(self.set_direction)
        self.canvas.committed.connect(self.commit_edit)
        self.canvas.roomDropped.connect(self.drop_room)
        self.canvas.selected.connect(self.selection)
        self.canvas.groupRequested.connect(self.group_selection)
        self.canvas.deleteRequested.connect(self.delete_selected)
        self.canvas.escapeRequested.connect(self.escape_tool)
        self.canvas.message.connect(self.hint.setText)
        self.source.activated.connect(self.bind_combo)
        self.overlay.clicked.connect(self.set_overlay)
        self.snap.toggled.connect(self.canvas.set_snap)
        self.populate()
        if on_wall:
            host.sidebar.sideChanged.connect(self.follow_wall_direction)
        self.sync(0)

    def showEvent(self, event):
        super().showEvent(event)
        if self.on_wall:
            self.drawer.attach()
            self.expand_legacy_page()
            self.cards.sync_sources()

    def hideEvent(self, event):
        if self.on_wall:
            drag = self.host.sidebar.drag_session
            if drag.source is self.cards.map:
                drag.cancel()
            self.cards.stop()
            if self.isHidden():
                self.drawer.detach()
        super().hideEvent(event)

    def set_portrait_tools(self, portrait):
        panel = self._tools_panel
        drawer = self.drawer
        body = drawer.body.layout()
        create = self._create_row.layout()
        header = self._portrait_header.layout()
        if portrait:
            panel.removeWidget(self.name)
            header.insertWidget(0, self.name, 1)
            panel.removeWidget(self._create_row)
            body.insertWidget(1, self._create_row)
            drawer.commands.removeWidget(self.undo_button)
            drawer.footer.insertWidget(0, self.undo_button)
            drawer.actions.layout().removeWidget(drawer.commands_row)
            panel.insertWidget(panel.indexOf(self.detail), drawer.commands_row)
        else:
            body.removeWidget(self._create_row)
            header.removeWidget(self.name)
            panel.insertWidget(panel.indexOf(self.library) + 1, self.name)
            panel.removeWidget(drawer.commands_row)
            panel.insertWidget(panel.indexOf(self.name) + 2, self._create_row)
            drawer.actions.layout().insertWidget(0, drawer.commands_row)
            drawer.footer.removeWidget(self.undo_button)
            drawer.commands.insertWidget(2, self.undo_button)
            self._portrait_more.setChecked(False)
            drawer.scroll.show()
            drawer.actions.show()
        self._portrait_header.setVisible(portrait)
        body.setStretchFactor(drawer.scroll, int(portrait))
        self.name.show()
        self._create_row.show()
        self.undo_button.show()
        drawer.commands_row.show()
        for button, short in ((self.add_video, '画面格'), (self.add_chat, '弹幕格'), (self.undo_button, '撤销')):
            button.setText(short if portrait else button.accessibleName())
            button.set_navigation_mode(not portrait)
            button.setStyleSheet('QPushButton#IconButton { padding: 0 5px; }' if portrait else '')
        self.ratio.compact.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        create.setSpacing(4 if portrait else -1)
        drawer.footer.setSpacing(4 if portrait else -1)
        for button in (self.add_video, self.add_chat):
            if portrait:
                button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            create.setStretchFactor(button, int(portrait))
        create.setStretch(create.count() - 1, int(not portrait))
        for widget in (self._create_heading, self.views, self._ratio_heading, self.ratio):
            widget.setVisible(not portrait)
        self._compact_ratio_label.setVisible(portrait)
        self.ratio.compact.setVisible(portrait)
        if portrait:
            self.show_portrait_details(self._portrait_more.isChecked())

    def show_portrait_details(self, opened):
        if not self.drawer.portrait:
            return
        self._portrait_more.setText('返回绘制' if opened else '更多工具')
        self._create_row.setVisible(not opened)
        self.drawer.actions.setVisible(not opened)
        self.drawer.scroll.setVisible(opened)

    def show_save_error(self, message):
        self.hint.setText(message)
        if self.on_wall and self.drawer.portrait and self.save_button.isVisible():
            QToolTip.showText(self.save_button.mapToGlobal(self.save_button.rect().bottomLeft()),
                              message, self.save_button)

    @staticmethod
    def switch(layout, text):
        row = QHBoxLayout()
        label = QLabel(text)
        switch = ToggleSwitch(text)
        label.setBuddy(switch)
        row.addWidget(label, 1)
        row.addWidget(switch)
        layout.addLayout(row)
        return switch

    @staticmethod
    def icon_button(layout, text, icon, callback):
        button = NavigationButton(text, icon)
        button.setAutoDefault(False)
        button.clicked.connect(callback)
        layout.addWidget(button)
        return button

    @staticmethod
    def button(layout, text, callback):
        btn = ActionButton(text)
        btn.setAutoDefault(False)
        btn.clicked.connect(callback)
        layout.addWidget(btn)
        return btn

    @property
    def direction(self):
        return self.canvas.direction

    @property
    def panes(self):
        return self.pages[self.direction]

    def populate(self):
        self.library.clear()
        self.library.addItem(thumbnail(demo()['横屏']), '赛事示例', 'demo')
        self.library.addItem(thumbnail([]), '新建空白布局', 'blank')
        for path in sorted(self.directory.glob('*.json')):
            try:
                name, pages = decode(path.read_text(encoding='utf-8-sig'))
            except (ValueError, TypeError, KeyError, OSError):
                continue
            self.library.addItem(thumbnail(pages['横屏'] or pages['竖屏']), name, str(path))
        if self.path is not None:
            self.library.setCurrentIndex(self.library.findData(str(self.path)))
        self.choice = self.library.currentIndex()

    def may_discard(self):
        return ((self.saved == encode(self.name.text(), self.pages) and self.placements == self.original_placements) or
                QMessageBox.question(self, '未保存的布局', '放弃当前草稿中的修改？',
                                     QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes)

    def load_choice(self, i):
        if not self.may_discard():
            self.library.setCurrentIndex(self.choice)
            return
        key = self.library.itemData(i)
        path = None
        fitted = set()
        if key == 'blank':
            name, pages = '我的布局', blank()
        elif key == 'demo':
            name, pages = '赛事监控', demo()
        else:
            path = Path(key)
            try:
                raw = path.read_text(encoding='utf-8')
                name, pages, fitted = read_design(raw.lstrip('\ufeff'))
            except (ValueError, KeyError, TypeError, OSError) as e:
                self.hint.setText(f'无法打开布局 · {e}')
                self.library.setCurrentIndex(self.choice)
                return
        self.pages, self.path, self.choice = pages, path, i
        self.fitted = fitted
        self.placements = {d: {} for d in DIRECTIONS}
        self.original_placements = {d: {} for d in DIRECTIONS}
        self.disk_text = raw if path is not None else None
        self.name.setText(name)
        self.saved = encode(name, pages)
        self.history.clear()
        self.sync(0 if self.panes else -1)

    def sync(self, index=-1, indices=None):
        self.picking = False
        self.canvas.reset_gesture()
        self.add_video.setChecked(False)
        self.add_chat.setChecked(False)
        self.canvas.panes = self.panes
        self.canvas.placements = self.placements[self.direction]
        if self.cards is not None and self.isVisible():
            self.cards.sync_sources()
        self.canvas.fitted = self.direction in self.fitted
        self.canvas.hover = -1
        self.canvas.select(indices if indices is not None else ({index} if index >= 0 else set()), index)
        self.undo_button.setEnabled(any(not self.on_wall or h[0] == self.direction for h in self.history)
                                    and not self.canvas.locked)
        issue = problem(self.panes)
        self.hint.setText('再点眼睛图标可继续编辑' if self.canvas.locked else
                          f'保存前需调整 · {issue}' if issue else
                          'Ctrl 多选，Alt 横移或竖移，Shift 等比缩放。')

    def selection(self, index):
        if self.picking:
            chat_index = self.bind_index
            self.picking = False
            if index >= 0 and self.panes[index].kind == '画面':
                self.change_pane(chat_index, source=self.panes[index].number)
            else:
                self.sync(chat_index)
                self.hint.setText('请选择画面格作为弹幕来源')
            return
        selected = self.canvas.indices
        multi = len(selected) > 1
        p = self.panes[index] if index >= 0 and not multi else None
        editable = not self.canvas.locked
        grouped = {self.panes[i].group for i in selected}
        single_group = multi and len(grouped) == 1 and 0 not in grouped
        self.detail.setText((f'组合 · {len(selected)} 格' if single_group else f'已选 {len(selected)} 格')
                            if multi else p.label if p else '格子属性')
        if p:
            x, y, r, b = p.box
            self.geometry_hint.setText(f'宽 {(r-x)/10:g}%   ·   高 {(b-y)/10:g}%')
        else:
            self.geometry_hint.setText('拖动任一选中格即可一起移动' if multi else '点击画布上的格子查看属性')
        self.duplicate.setEnabled(bool(selected) and editable)
        self.delete.setEnabled(bool(selected) and editable)
        self.group_button.setVisible(multi)
        self.group_button.setEnabled(editable and not single_group)
        self.ungroup.setVisible(bool(grouped - {0}))
        self.ungroup.setEnabled(editable)
        self.style_name.setVisible(multi and editable)
        self.save_style.setVisible(multi and editable)
        self.style_hint.setText('给选区命名，点「存为样式」，即可在其他布局插入。' if multi else
                                '按住 Ctrl 点选至少两个格子，或从空白处框选，即可存为样式。')
        self.style_hint.setVisible(editable)
        chat = p is not None and p.kind == '弹幕'
        for control in (self.source, self.source_label, self.pick, self.overlay):
            control.setVisible(chat)
            control.setEnabled(editable)
        if chat:
            self.source.clear()
            self.source.addItem('待绑定', 0)
            for v in self.panes:
                if v.kind == '画面':
                    self.source.addItem(v.label, v.number)
            self.source.setCurrentIndex(self.source.findData(p.source))
            self.overlay.setChecked(p.overlay)

    def set_direction(self, direction):
        if self.on_wall and direction != self.wall_direction():
            self.views.setValue(self.wall_direction())
            return
        self.canvas.direction = direction
        self.sync()
        if self.on_wall and self.isVisible():
            self.expand_legacy_page()

    def wall_direction(self):
        return '竖屏' if self.host.sidebar.side == 'top' else '横屏'

    def follow_wall_direction(self, side):
        direction = '竖屏' if side == 'top' else '横屏'
        for key, button in self.views.buttons.items():
            button.setEnabled(key == direction)
        self.views.setValue(direction)

    def expand_legacy_page(self):
        if self.direction not in self.fitted:
            return
        area = QRectF(self.canvas.rect().marginsRemoved(self.canvas.wall_margins))
        if area.isEmpty():
            return
        panes = FreePage.expand_fitted(self.panes, area, self.direction == '竖屏')
        if problem(panes):
            return  # A legacy minimum-size cell cannot always fit the full-wall coordinate precision.
        clean = self.saved == encode(self.name.text(), self.pages)
        self.pages[self.direction] = panes
        self.fitted.remove(self.direction)
        if clean:
            self.saved = encode(self.name.text(), self.pages)
        self.sync()

    def commit_edit(self, panes, index, placements=None, *, indices=None):
        if self.canvas.locked:
            return
        c = self.canvas
        brush = c.tool
        if indices is None and c.style_panes:
            indices = set(range(len(self.panes), len(panes)))
        elif indices is None and not c.tool and index == c.index and len(panes) == len(self.panes):
            indices = c.indices
        old = self.placements[self.direction]
        if placements is None:
            placements = {p.number: old[p.number] for p in panes if p.kind == '画面' and p.number in old}
        if panes != self.panes or placements != old:
            self.history.append((self.direction, self.panes, c.index, set(c.indices), old))
            self.pages[self.direction] = panes
            self.placements[self.direction] = placements
        self.sync(index, indices)
        if brush:
            self.set_brush(brush)

    def drop_room(self, rid, panes, index):
        placed = {n: r for n, r in self.placements[self.direction].items() if r != rid}
        placed[panes[index].number] = rid
        self.commit_edit(panes, index, placed)

    def arm(self, kind):
        if self.canvas.locked:
            return
        if self.canvas.tool and self.canvas.tool.kind == kind:
            self.sync(self.canvas.index, self.canvas.indices)
            return
        self.sync()
        self.set_brush(Pane(kind, 0, (0, 0, 250, 250)))

    def set_brush(self, p):
        kind = p.kind
        existing = [p.number for p in self.panes if p.kind == kind]
        if kind == '画面' and len(existing) >= 16:
            self.hint.setText('这一版已有 16 个画面格')
            return
        self.canvas.tool = replace(p, number=max(existing, default=0) + 1, group=0)
        self.add_video.setChecked(kind == '画面')
        self.add_chat.setChecked(kind == '弹幕')
        self.hint.setText(f'在空白处连续绘制{kind}格，点已有格子可调整')
        self.canvas.setCursor(Qt.CrossCursor)
        self.canvas.setFocus()
        if kind == '弹幕':
            self.overlay.setChecked(p.overlay)
            self.overlay.setVisible(True)
            self.overlay.setEnabled(True)

    def duplicate_selected(self):
        selected = self.canvas.indices
        if self.canvas.locked or not selected:
            return
        if self.canvas.tool:
            self.sync(self.canvas.index, selected)
        first = len(self.panes)
        gap = max(1, round(12 * SIZE / self.canvas.frame().height()))
        panes = duplicate(self.panes, selected, gap)
        self.commit_edit(panes, first, indices=set(range(first, len(panes))))

    def set_grid_visible(self, visible):
        self.canvas.show_grid = visible
        self.canvas.update()
        if self.host is not None:
            self.host.settings['free_layout_show_grid'] = visible
            self.host._save_timer.start()

    def mousePressEvent(self, event):
        # Accept a gesture starting on empty dialog margins as well as on the canvas.
        pos = self.canvas.mapFrom(self, event.position())
        if event.button() == Qt.LeftButton and self.canvas.begin_outside(pos):
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.canvas.from_margin:
            self.canvas.preview_drag(self.canvas.mapFrom(self, event.position()), event.modifiers())
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.canvas.from_margin and event.button() == Qt.LeftButton:
            self.canvas.finish_drag(self.canvas.mapFrom(self, event.position()), event.modifiers())
        else:
            super().mouseReleaseEvent(event)

    def delete_selected(self):
        panes = self.panes
        for index in sorted(self.canvas.indices, reverse=True):
            panes = remove(panes, index)
        self.commit_edit(panes, -1)

    def group_selection(self, group):
        selected = self.canvas.indices
        if self.canvas.locked or len(selected) < 2:
            return
        groups = {self.panes[i].group for i in selected}
        if group and len(groups) == 1 and 0 not in groups:
            return
        value = max((p.group for p in self.panes), default=0) + 1 if group else 0
        panes = [replace(p, group=value) if i in selected else p for i, p in enumerate(self.panes)]
        self.commit_edit(panes, self.canvas.index, indices=selected)

    def populate_styles(self):
        self.styles.clear()
        self.styles.addItem('插入组合样式…', None)
        for path in sorted((self.directory / 'styles').glob('*.json')):
            try:
                name, panes, aspect = read_style(path.read_text(encoding='utf-8'))
            except (KeyError, TypeError, ValueError, OSError):
                continue
            if len(panes) >= 2:
                self.styles.addItem(name, (panes, aspect))
        self.styles.setVisible(self.styles.count() > 1)
        self.styles.setEnabled(self.styles.count() > 1 and not self.canvas.locked)
        self.styles.setToolTip('选择已存样式，再点击画板放置')

    def store_style(self):
        name = self.style_name.text().strip()
        if not name or self.styles.findText(name) >= 0:
            self.hint.setText('请为这组格子输入一个新的样式名称')
            self.style_name.setFocus()
            return
        selected = [self.panes[i] for i in sorted(self.canvas.indices)]
        frame = self.canvas.frame()
        try:
            raw = encode_style(name, selected, frame.width() / frame.height())
            read_style(raw)  # A draft may contain copies that still overlap.
            write_design(self.directory / 'styles' / f'{uuid4().hex}.json', raw)
        except (ValueError, OSError) as e:
            self.hint.setText(f'保存样式失败 · {e}')
            return
        self.populate_styles()
        self.style_name.clear()
        self.hint.setText(f'已保存「{name}」，可在其他布局中插入')

    def choose_style(self, i):
        style = self.styles.itemData(i)
        self.styles.setCurrentIndex(0)
        if style and not self.canvas.locked:
            self.sync()
            panes, aspect = style
            frame = self.canvas.frame()
            self.canvas.style_panes = fit_style(panes, aspect, frame.width() / frame.height())
            self.canvas.setCursor(Qt.CrossCursor)
            self.canvas.setFocus()
            self.hint.setText('点击画板放置这组格子，按 Esc 取消')

    def change_pane(self, i, **values):
        panes = list(self.panes)
        panes[i] = replace(panes[i], **values)
        if reason := problem(panes, draft=bool(problem(self.panes))):
            self.sync(i)
            self.hint.setText(reason)
        else:
            self.commit_edit(panes, i)

    def set_overlay(self, on):
        if self.canvas.tool:
            self.canvas.tool = replace(self.canvas.tool, overlay=on)
        else:
            self.change_pane(self.canvas.index, overlay=on)

    def bind_combo(self, i):
        self.change_pane(self.canvas.index, source=self.source.itemData(i))

    def pick_source(self):
        self.sync(self.canvas.index)
        self.picking = True
        self.canvas.pick_video = True
        self.bind_index = self.canvas.index
        self.hint.setText('点击要读取弹幕的画面格')

    def undo(self):
        steps = [i for i, h in enumerate(self.history) if not self.on_wall or h[0] == self.direction]
        if steps and not self.canvas.locked:
            direction, panes, index, indices, placed = self.history.pop(steps[-1])
            self.pages[direction] = panes
            self.placements[direction] = placed
            self.views.setValue(direction)
            self.sync(index, indices)

    def lock(self, on):
        self.canvas.locked = on
        label = '继续编辑' if on else '锁定预览'
        self.preview.setAccessibleName(label)
        self.preview.setToolTip(label)
        self.styles.setEnabled(not on and self.styles.count() > 1)
        if self.cards is not None:
            self.cards.setVisible(not on and self.show_wall.isChecked())
            self.show_wall.setEnabled(not on and bool(self.cards.panes))
        for control in (self.add_video, self.add_chat, self.copy_wall, self.ratio, self.grid_switch, self.snap, self.name):
            control.setEnabled(not on)
        self.sync()

    def import_wall(self):
        if self.cards is not None:
            self.commit_edit(list(self.cards.panes), 0, self.cards.rooms.copy())
        else:
            try:
                direction, panes = capture_wall(self.host.wall)
            except ValueError as e:
                self.hint.setText(str(e))
                return
            self.views.setValue(direction)
            self.commit_edit(panes, 0)
        self.hint.setText('已沿用进入绘制时的排布和弹幕来源，可撤销')

    def wall_placements(self, panes):
        videos = (p for p in panes if p.kind == '画面')
        tiles = (t for t in self.host.wall.tiles if t.isVisibleTo(self.host.wall))
        return {p.number: str(t.room['room_id']) for p, t in zip(videos, tiles) if t.room.get('room_id')}

    def save(self):
        name = self.name.text().strip()
        if not name:
            self.show_save_error('请输入布局名称')
            return
        if not any(self.pages.values()):
            self.show_save_error('请先画一个画面格或弹幕格，再保存布局')
            return
        for direction, panes in self.pages.items():
            if reason := problem(panes):
                self.show_save_error(f'{direction}布局无法保存 · {reason}')
                return
        path = self.path or self.directory / f'{uuid4().hex}.json'
        raw = encode(name, self.pages, self.fitted)
        try:
            if self.path and path.read_text(encoding='utf-8') != self.disk_text:
                self.show_save_error('此布局已在另一窗口更新，请重新打开后编辑')
                return
            write_design(path, raw)
        except OSError as e:
            self.show_save_error(f'保存失败 · {e}')
            return
        self.name.setText(name)
        self.path, self.saved, self.disk_text = path, encode(name, self.pages), raw
        if self.on_wall:
            self.original_placements = {d: m.copy() for d, m in self.placements.items()}
            self.close()
            self.host.sidebar.open_layout_picker()
            self.host.sidebar._picker.offer_drawing(path, self.original_wall, self.placements, self.direction)
            return
        self.populate()
        self.hint.setText(f'已保存「{name}」，可在「布局预设 → 自定义布局」中应用。')

    def cancel(self):
        if self.on_wall:
            self.close()
        elif self.may_discard():
            super().reject()

    def closeEvent(self, event):
        if not self.on_wall:
            return super().closeEvent(event)
        event.setAccepted(self.host._closing or self.may_discard())

    def reject(self):
        if self.canvas.tool or self.canvas.drag or self.canvas.style_panes or self.canvas.marquee or self.picking:
            self.escape_tool()
        else:
            self.cancel()

    def escape_tool(self):
        if self.canvas.tool or self.canvas.drag or self.canvas.style_panes or self.canvas.marquee or self.picking:
            self.sync(self.canvas.index, self.canvas.indices)
        else:
            self.sync()
