"""Free layout drawing in the wall workspace and the standalone preview."""
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QBoxLayout, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QLayout, QLineEdit, QScrollArea, QSizeGrip, QSizePolicy, QToolTip, QVBoxLayout, QWidget)

from . import theme
from .free_layout import (CollapsedLayout, DIRECTIONS, SIZE, Pane, blank, collapsed_slots, convert_video_to_chat,
                          decode, demo, duplicate, encode, encode_style, fit_style, grid_spec, paste_panes, problem, read_drawing, read_style, remove)
from .free_layout_canvas import LayoutCanvas
from .free_layout_draft import DrawingDraft
from .free_layout_rooms import WallRoomCards
from .free_layout_tools import DrawingDrawer, DrawingRatios, GridOptions, PaneGeometryFields
from .motion import AnimatedDialog
from .settings_window import SettingsTitleBar
from .sidebar_navigation import NavigationButton
from .free_layout_wall import PAGE_KEY, FreePage, default_directory, write_design
from .ui import ActionButton, HintLabel, SegmentedControl, SelectControl, ToggleSwitch


def capture_wall(wall):
    if page := getattr(wall, 'free_page', None):
        portrait = wall.layout_id.endswith(':portrait')
        area = wall._corner_area()
        if not area.isEmpty():
            page = wall.layout_control.free_presentation(area)
        panes = list(page.panes)
        if page.fitted and not area.isEmpty():
            expanded = FreePage.expand_fitted(panes, area, portrait, page.aspect)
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
            result.append(Pane('弹幕', i, bounds(slot), numbers.get(panes.target(panel), 0),
                               follow_main=panes.panel_cell(panel) in panes.sources.main_cells()))
    if reason := problem(result):
        raise ValueError(reason)
    if not result:
        raise ValueError('当前墙没有可见格子')
    direction = '横屏' if area.width() >= area.height() else '竖屏'
    return direction, result


def thumbnail(panes, portrait=False, aspect=None, *, draft=False):
    pix = QPixmap(76, 42)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    area = FreePage.board(pix.rect(), portrait, aspect)
    video, chat = '#587f9b', '#64a995'
    if draft:
        video = theme.mix(theme.TEXT1, theme.ACCENT, .4)
        chat = theme.mix(theme.TEXT1, theme.SUCCESS, .4)
        painter.fillRect(area, theme.qcolor(theme.BG))
        if not panes:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(theme.qcolor(theme.TEXT1), 2))
            painter.drawRoundedRect(QRectF(area).adjusted(3, 3, -3, -3), 5, 5)
    else:
        painter.fillRect(area, QColor('#171e25'))
    for i in LayoutCanvas.order(panes):
        p = panes[i]
        x, y, r, b = p.box
        painter.fillRect(QRectF(area.x()+x*area.width()/SIZE, area.y()+y*area.height()/SIZE,
                                (r-x)*area.width()/SIZE, (b-y)*area.height()/SIZE)
                         .adjusted(.6, .6, -.6, -.6), QColor(chat if p.kind == '弹幕' else video))
    painter.end()
    return QIcon(pix)


class FreeLayoutEditor(QDialog):
    @classmethod
    def open_on_wall(cls, host, key=None, *, live=False, draft=False):
        from .workspace_pages import host_workspace
        if host._closing or host._fullscreen_tile is not None:
            return None
        if live and host.wall.picture_in_picture_tiles is not None:
            return None
        workspace = host_workspace(host, host.plugins)
        if workspace.active and not workspace.close_active():
            return None
        if host.picture_in_picture.moves_main_wall:
            host.picture_in_picture.restore()
        draft_state = draft_key = None
        if draft or live:
            try:
                draft_state, draft_key = DrawingDraft.open(host) if draft else DrawingDraft.current(host)
            except (OSError, ValueError) as error:
                host._show_notice(f'无法打开绘制草稿 · {error}')
                return None
            if draft and draft_state is None:
                return None
            live = True
        editor = cls(host, on_wall=True, live=live, draft=draft_state, draft_key=draft_key)
        if live:
            workspace.show_page('自由布局', editor, manages_content=True)
            return editor
        idx = 1
        if key:
            match = PAGE_KEY.fullmatch(key)
            idx = editor.library.findData(str(editor.directory / (match[1] + '.json'))) if match else -1
            if idx < 0:
                editor.deleteLater()
                return None
        editor.load_choice(idx)
        editor.follow_wall_direction(host.sidebar.side)
        if key and key.endswith(':portrait'):
            editor.views.setValue('竖屏')
        if key and key == host.wall.layout_id:
            editor.placements[editor.direction] = editor.wall_placements(host.wall.free_page.panes)
            editor.sync()
        editor.original_placements = {d: m.copy() for d, m in editor.placements.items()}
        workspace.show_page('自由布局', editor)
        if key:
            editor.canvas.setFocus()
        else:
            editor.arm('画面')
        return editor

    def __init__(self, host=None, directory=None, *, on_wall=False, live=False, draft=None, draft_key=None):
        super().__init__(host)
        self.on_wall = on_wall
        self.drawing_draft = draft
        self.draft_key = draft_key
        self.live = None
        self.placements = {d: {} for d in DIRECTIONS}
        self.original_placements = {d: {} for d in DIRECTIONS}
        self.cards = None
        if on_wall:
            self.original_wall = host.layout_presets.wall_signature()
            self.setParent(host._content, Qt.Widget)
            self.setAttribute(Qt.WA_DeleteOnClose)
            self.setObjectName('FreeLayoutWallEditor')
            self.setStyleSheet('QDialog#FreeLayoutWallEditor { background: transparent; }')
            if live:
                self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setWindowTitle('自由布局编辑器')
        if not on_wall:
            self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.host = host
        settings = host.settings if host is not None else {}
        saved_grids = settings.get('free_layout_grid_specs')
        self.grid_specs = {direction: grid_spec(saved_grids.get(direction) if isinstance(saved_grids, dict) else None)
                           for direction in DIRECTIONS}
        library = getattr(getattr(host, 'layout_presets', None), 'free', None)
        self.directory = directory or (library.directory if library else default_directory())
        self.pages = demo()
        self.fitted = set()
        self.aspects = {}
        self.compact_pages = {}
        self.compact_aspects = {}
        self.saved_compact = {}
        self.edit_collapsed = False
        self.copied_panes = []
        self.copied_direction = None
        self.visible_compact_panes = []
        self.path = None
        self.history = []
        self.saved = encode('赛事监控', self.pages)
        self.picking = False
        if live:
            from .free_layout_live import LiveDrawingCanvas
            self.canvas = LiveDrawingCanvas(host.wall)
        else:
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
        if on_wall:
            tools.addStretch()
        else:
            outer.addLayout(tools)
        self.views = SegmentedControl([(d, d) for d in DIRECTIONS], '横屏')
        tools.addWidget(self.views)
        create = QHBoxLayout() if on_wall else tools
        create.addWidget(QLabel('绘制工具'))
        self.add_video = self.icon_button(create, '绘制画面格', 'filter_all', lambda: self.arm('画面'))
        self.add_chat = self.icon_button(create, '绘制弹幕格', 'danmaku', lambda: self.arm('弹幕'))
        self.convert_video = self.icon_button(create, '将当前画面格切换为弹幕格', 'replace', self.convert_selected)
        if on_wall:
            create.addStretch()
        self.add_video.setCheckable(True)
        self.add_chat.setCheckable(True)
        tools.addStretch()
        middle = QHBoxLayout()
        outer.addLayout(middle, 1)
        if not live:
            middle.addWidget(self.canvas, 1)
        panel = QFrame(objectName='PluginCard')
        if on_wall:
            self.drawer = DrawingDrawer(self, panel)
            if not live:
                self.canvas.setMinimumSize(72, 72)
                self.canvas.setAcceptDrops(True)
            self.canvas.wall_margins = host.wall.grid.contentsMargins()
        else:
            scroll = QScrollArea()
            self.tools_scroll = scroll
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setWidgetResizable(True)
            scroll.setFixedWidth(235)
            panel.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            scroll.setWidget(panel)
            middle.addWidget(scroll)
        self._tools_panel = QBoxLayout(QBoxLayout.TopToBottom, panel)
        if on_wall:
            self._tools_panel.setContentsMargins(8, 6, 8, 6)
        else:
            self._tools_panel.setContentsMargins(12, 14, 12, 12)
        self._tools_panel.setSpacing(7)
        side = self.tool_block()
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
        if on_wall:
            self._drawing_tools = side
            self._name_row = QBoxLayout(QBoxLayout.TopToBottom)
            self._name_row.setSpacing(7)
            self._name_row.addWidget(self.name)
            self._name_row.addLayout(tools)
            side.addLayout(self._name_row)
            side.addLayout(create)
            if not live:
                try:
                    _, original = capture_wall(host.wall)
                except ValueError:
                    original = []
                self.cards = WallRoomCards(host, self.canvas, original, self.wall_placements(original))
                self.canvas.room_info = self.cards.room_info
        else:
            side.addWidget(self.name)
        self._ratio_heading = QLabel('手绘比例')
        if not live:
            side.addWidget(self._ratio_heading)
        self.ratio = DrawingRatios()
        self.ratio.ratioChanged.connect(self.set_drawing_ratio)
        if not live:
            side.addWidget(self.ratio)
        side = self.tool_block()
        if on_wall:
            self.layout_variant = SegmentedControl([('expanded', '展开排布'), ('collapsed', '收起排布')], 'expanded')
            self.layout_variant.setAccessibleName('关注栏排布')
            self.layout_variant.setToolTip('选择关注栏展开或收起时使用的排布')
            side.addWidget(self.layout_variant)
            self.layout_variant.valueChanged.connect(self.set_layout_variant)
            self.layout_variant.setVisible(not live)
        self.detail = QLabel(objectName='SettingsSectionTitle')
        if live:
            self.pane_actions = QHBoxLayout()
            self.pane_actions.addWidget(self.detail, 1)
            side.addLayout(self.pane_actions)
            self.position_lock = self.switch(side, '锁定位置')
            self.position_lock.setToolTip('固定所选格子的左上角，仍可从右边和下边缩放')
            self.position_lock.toggled.connect(lambda locked: self.change_pane(self.canvas.index, locked=locked))
        self.aspect_lock = self.switch(side, '锁定格子比例')
        description = ('缩放时保持所选格子的宽高比，仍可移动' if live else
                       '缩放已有单格时保持原比例，新建格子时沿用当前手绘比例')
        self.aspect_lock.setToolTip(description)
        self.aspect_lock.setAccessibleDescription(description)
        self.canvas.aspect_locked = not live and settings.get('free_layout_aspect_locked') is True
        self.aspect_lock.setChecked(self.canvas.aspect_locked)
        self.aspect_lock.toggled.connect(self.set_aspect_lock)
        if live:
            side = self.tool_block()
            side.addWidget(self._ratio_heading)
            side.addWidget(self.ratio)
            side = self.tool_block()
        self.grid_switch = self.switch(side, '网格参考线')
        if host is not None:
            self.canvas.show_grid = host.settings.get('free_layout_show_grid', True)
        self.grid_switch.setChecked(self.canvas.show_grid)
        self.grid_switch.toggled.connect(self.set_grid_visible)
        side = self.tool_block()
        self.grid_options = GridOptions()
        self.grid_options.set_spec(self.grid_specs[self.direction])
        self.canvas.set_grid_spec(self.grid_specs[self.direction])
        self.grid_options.specChanged.connect(self.set_grid_spec)
        side.addWidget(self.grid_options)
        side = self.tool_block()
        self.grid_snap = self.switch(side, '吸附到网格')
        self.grid_snap.setToolTip('拖动格子或绘制时吸附到当前网格。隐藏参考线后仍可吸附。')
        self.grid_snap.setChecked(settings.get('free_layout_snap_grid') is True)
        self.canvas.set_grid_snap(self.grid_snap.isChecked())
        self.grid_snap.toggled.connect(self.set_grid_snap)
        self.snap = self.switch(side, '边缘与中心吸附')
        self.snap.setChecked(True)
        if self.cards is not None:
            self.show_wall = self.switch(side, '显示原墙预览')
            self.show_wall.setChecked(bool(self.cards.rooms))
            self.show_wall.setEnabled(bool(self.cards.panes))
            self.show_wall.toggled.connect(self.cards.setVisible)
            self.cards.dismiss.clicked.connect(self.show_wall.click)
            self.cards.setVisible(self.show_wall.isChecked())
            self.copy_wall = self.cards.use_layout
            self.copy_wall.clicked.connect(self.import_wall)
        elif not live:
            self.copy_wall = self.button(side, '沿用原墙排布', self.import_wall)
            self.copy_wall.setVisible(host is not None)
        side.addSpacing(6)
        side = self.tool_block()
        if not live:
            side.addWidget(self.detail)
        self.geometry_fields = PaneGeometryFields()
        self.geometry_fields.submitted.connect(self.apply_geometry)
        side.addWidget(self.geometry_fields)
        self.geometry_hint = HintLabel()
        side.addWidget(self.geometry_hint)
        actions = self.drawer.commands if on_wall else QHBoxLayout()
        if not on_wall:
            side.addLayout(actions)
        self.duplicate = self.icon_button(self.pane_actions if live else actions, '复制格子', 'copy',
                                          self.duplicate_selected)
        delete_label = '移除画面或格子' if live else '移除选中的格子'
        self.delete = self.icon_button(actions, delete_label, 'clear', self.delete_selected)
        self.undo_button = self.icon_button(actions, '撤销', 'undo', self.undo)
        self.preview = self.icon_button(actions, '锁定预览', 'eye', self.lock)
        self.preview.setCheckable(True)
        actions.addStretch()
        if live:
            self.link_chat = self.button(actions, '＋ 关联弹幕', lambda: self.arm('弹幕', linked=True))
            self.link_chat.setToolTip('在空白处绘制弹幕栏，自动绑定到当前画面格')
            if hasattr(self.host, 'feature_marks'):
                from .feature_mark_ui import mark_button
                mark_button(self.link_chat, self.host.feature_marks, 'link')
        grouping = QHBoxLayout()
        side.addLayout(grouping)
        self.group_button = self.button(grouping, '组合', lambda: self.group_selection(True))
        self.ungroup = self.button(grouping, '解组', lambda: self.group_selection(False))
        if live:
            from .free_layout_template_control import LayoutTemplates
            self.templates = LayoutTemplates(self, thumbnail, grouping)
        self.set_shortcuts(getattr(host, 'shortcuts', {}))
        if shortcut_control := getattr(host, 'shortcut_control', None):
            shortcut_control.bindingsChanged.connect(self.set_shortcuts)
        side = self.tool_block()
        self._style_block = QBoxLayout(QBoxLayout.TopToBottom)
        self._style_block.setSpacing(7)
        side.addLayout(self._style_block)
        style_details = QVBoxLayout()
        style_details.setSpacing(7)
        self._style_block.addLayout(style_details)
        style_details.addWidget(QLabel('组合样式', objectName='SettingsSectionTitle'))
        self.style_hint = HintLabel()
        style_details.addWidget(self.style_hint)
        style_row = QHBoxLayout()
        style_details.addLayout(style_row)
        self.style_name = QLineEdit(placeholderText='组合样式名称')
        self.style_name.setAccessibleName('组合样式名称')
        self.style_name.setMaxLength(60)
        style_row.addWidget(self.style_name, 1)
        self.save_style = self.button(style_row, '存为样式', self.store_style)
        self.styles = SelectControl()
        self.styles.setAccessibleName('插入组合样式')
        self._style_block.addWidget(self.styles, alignment=Qt.AlignTop)
        self.styles.activated.connect(self.choose_style)
        self.populate_styles()
        side = self.tool_block()
        self._source_row = QBoxLayout(QBoxLayout.TopToBottom)
        self._source_row.setSpacing(7)
        side.addLayout(self._source_row)
        self.source_label = QLabel('弹幕来源')
        self._source_row.addWidget(self.source_label)
        self.source = SelectControl()
        self._source_row.addWidget(self.source)
        self.pick = self.button(side, '在画布点选来源', self.pick_source)
        self.overlay = QCheckBox('允许覆盖画面')
        side.addWidget(self.overlay, alignment=Qt.AlignLeft)
        self._tools_panel.addStretch()
        if not on_wall:
            side.addWidget(HintLabel('示意预览 · 无直播连接'))
        self.hint = HintLabel()
        if on_wall:
            self._drawer_last_block = self.tool_block()
            self._drawer_last_block.addWidget(self.hint)
            footer = self.drawer.footer
        else:
            footer = QHBoxLayout()
            outer.addLayout(footer)
            footer.addWidget(self.hint, 1)
        exit_label = '退出绘制' if live else '取消编辑'
        save_label = '另存为预设' if draft else '更新原预设' if live else '保存布局'
        finish = self.button(footer, exit_label, self.cancel)
        self.save_button = self.button(footer, save_label, self.save)
        (finish if live else self.save_button).setObjectName('PrimaryButton')
        if not on_wall:
            footer.addWidget(QSizeGrip(self))
        self.library.activated.connect(self.load_choice)
        self.views.valueChanged.connect(self.set_direction)
        self.canvas.committed.connect(self.commit_edit)
        self.canvas.roomDropped.connect(self.drop_room)
        self.canvas.selected.connect(self.selection)
        self.canvas.geometryPreviewed.connect(self.geometry_fields.set_box)
        self.canvas.groupRequested.connect(self.group_selection)
        self.canvas.deleteRequested.connect(self.delete_selected)
        self.canvas.copyRequested.connect(self.copy_selection)
        self.canvas.pasteRequested.connect(self.paste_selection)
        self.canvas.escapeRequested.connect(self.escape_tool)
        self.canvas.message.connect(self.hint.setText)
        self.source.activated.connect(self.bind_combo)
        self.overlay.clicked.connect(self.set_overlay)
        self.snap.toggled.connect(self.canvas.set_snap)
        self.populate()
        if on_wall:
            host.sidebar.sideChanged.connect(self.follow_wall_direction)
            if not live:
                self.canvas.viewportChanged.connect(self.sync_variant_viewport)
        if live:
            from .free_layout_live import LiveWallEditing
            self.live = LiveWallEditing(self)
            finish.setToolTip('保留当前排布，回到普通观看。不会覆盖已保存的预设。')
            self.views.hide()
            self.name.setReadOnly(draft is None)
            self.preview.hide()
            self.undo_button.setToolTip('撤销格子调整，不改变直播或录制')
        self.sync(0)

    def showEvent(self, event):
        super().showEvent(event)
        if self.on_wall:
            collapsed = self.host.sidebar.collapsed
            attached = self.drawer.attach()
            if self.live:
                self.live.shown()
            elif attached:
                self.expand_legacy_page()
                self.follow_sidebar_collapse(collapsed)
            if self.cards is not None:
                self.cards.sync_sources()

    def set_shortcuts(self, shortcuts):
        self.canvas.drawing_shortcuts = shortcuts
        for button, label, actions in (
            (self.delete, self.delete.accessibleName(), ('drawing_delete', 'drawing_delete_alt')),
            (self.group_button, '组合格子', ('drawing_group',)),
            (self.ungroup, '解组', ('drawing_ungroup',)),
        ):
            keys = ' / '.join(filter(None, map(self.canvas.drawing_shortcut, actions)))
            button.setToolTip(f'{label}（{keys}）' if keys else label)

    def hideEvent(self, event):
        if self.on_wall:
            if self.live:
                self.live.detach()
            if self.cards is not None:
                drag = self.host.sidebar.drag_session
                if drag.source is self.cards.map:
                    drag.cancel()
                self.cards.stop()
            if self.isHidden():
                self.drawer.detach()
        super().hideEvent(event)

    def tool_block(self):
        panel = self._tools_panel
        if not self.on_wall:
            return panel
        section = QWidget()
        block = QVBoxLayout(section)
        block.setContentsMargins(0, 0, 0, 0)
        block.setSpacing(7)
        block.setSizeConstraint(QLayout.SetMinimumSize)
        panel.addWidget(section)
        return block

    def set_portrait_tools(self, portrait):
        panel = self._tools_panel
        direction = QBoxLayout.LeftToRight if portrait else QBoxLayout.TopToBottom
        panel.setDirection(direction)
        panel.setSpacing(16 if portrait else 7)
        inset = 4 if portrait else 6
        panel.setContentsMargins(8, inset, 8, inset)
        self._drawing_tools.setSpacing(3 if portrait else 7)
        self._name_row.setDirection(direction)
        self.name.setMinimumWidth(100 if portrait else 0)
        self._style_block.setDirection(direction)
        self._source_row.setDirection(direction)
        self._ratio_heading.setVisible(not portrait)
        self.ratio.set_portrait(portrait)
        for hint, width in ((self.geometry_hint, 150), (self.style_hint, 200), (self.hint, 185)):
            hint.setMinimumWidth(width if portrait else 0)
        drawer = self.drawer
        body = drawer.body.layout()
        if portrait:
            body.removeWidget(drawer.actions)
            self._drawer_last_block.insertWidget(0, drawer.actions)
        else:
            self._drawer_last_block.removeWidget(drawer.actions)
            body.addWidget(drawer.actions)
        drawer.actions.show()
        for index in range(panel.count()):
            item = panel.itemAt(index).widget()
            if item is not None:
                panel.setAlignment(item, Qt.AlignVCenter if portrait else Qt.AlignmentFlag(0))

    def show_save_error(self, message):
        self.hint.setText(message)
        if self.on_wall and self.drawer.portrait and self.save_button.isVisible():
            QToolTip.showText(self.save_button.mapToGlobal(self.save_button.rect().bottomLeft()),
                              message, self.save_button)

    @staticmethod
    def switch(layout, text):
        row = QHBoxLayout()
        label = QLabel(text)
        switch = ToggleSwitch(text, animate=False)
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
        if self.live:
            return self.live.presentation.panes
        if self.edit_collapsed:
            return self.visible_compact_panes
        return self.pages[self.direction]

    def set_layout_variant(self, mode):
        collapsed = mode == 'collapsed'
        if collapsed and not self.pages[self.direction]:
            self.layout_variant.setValue('expanded')
            return
        if self.edit_collapsed != collapsed:
            self.edit_collapsed = collapsed
            self.sync()
            self.canvas.setFocus()

    def follow_sidebar_collapse(self, collapsed):
        if self.live:
            self.live.refresh()
            return
        self.layout_variant.setValue('collapsed' if collapsed and self.pages[self.direction] else 'expanded')
        self.sync_variant_viewport()

    def sync_variant_viewport(self):
        canvas = self.canvas
        adapting = self.isVisible() and (self.edit_collapsed or self.host.sidebar.collapsed)
        if not adapting and canvas.frame_aspect is None:
            return
        # A viewport change only remaps geometry. A full sync would disarm the brush.
        self.configure_variant_canvas()
        canvas.panes = self.panes
        if canvas.drag and canvas.last_drag_pos is not None:
            canvas.preview_drag(canvas.last_drag_pos, QApplication.keyboardModifiers())
        elif len(canvas.indices) == 1:
            self.geometry_fields.set_box(canvas.panes[canvas.index].box)
        canvas.update()

    def configure_variant_canvas(self):
        self.canvas.frame_aspect = None
        if not self.on_wall:
            return
        sidebar = self.host.sidebar
        viewport = self.canvas.available_frame()
        size = viewport.width(), viewport.height()
        if viewport.isEmpty():
            return
        direction = self.direction
        matching = direction == self.wall_direction()
        collapse = sidebar.presentation_control.collapse
        expanded = collapse.wall_size_for(size, False) if matching else size
        if not self.edit_collapsed:
            if matching and sidebar.collapsed and direction not in self.fitted:
                self.canvas.frame_aspect = expanded[0] / expanded[1]
            return
        width, height = collapse.wall_size_for(size, True) if matching else size
        aspect = self.compact_aspects.get(direction, width / height)
        self.canvas.frame_aspect = aspect
        if direction in self.compact_pages:
            draft = self.compact_pages[direction]
            mapped = collapsed_slots(self.pages[direction], draft)
            self.visible_compact_panes = draft if mapped is None else mapped
        else:
            base = FreePage.ordered('', self.pages[direction], direction in self.fitted,
                                    self.aspects.get(direction))
            page = base.for_collapsed(width, height, direction == '竖屏', expanded[0] / expanded[1])
            self.visible_compact_panes = list(page.panes)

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
        if (self.saved == encode(self.name.text(), self.pages) and self.placements == self.original_placements
                and self.compact_pages == self.saved_compact):
            return True
        prompt = AnimatedDialog(self)
        prompt.setWindowTitle('未保存的布局')
        prompt.setWindowFlag(Qt.FramelessWindowHint)
        prompt.setAttribute(Qt.WA_TranslucentBackground)
        prompt.setObjectName('DiscardLayoutPrompt')
        prompt.setStyleSheet('#DiscardLayoutPrompt { background: palette(window); '
                             'border: 1px solid palette(mid); border-radius: 22px; }')
        prompt.setMinimumWidth(328)
        outer = QVBoxLayout(prompt)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        titlebar = SettingsTitleBar(prompt)
        titlebar.row.setContentsMargins(18, 6, 10, 6)
        titlebar.breadcrumb.setText(prompt.windowTitle())
        outer.addWidget(titlebar)
        body = QVBoxLayout()
        body.setContentsMargins(18, 6, 18, 16)
        body.setSpacing(16)
        body.addWidget(QLabel('当前草稿的修改尚未保存。', wordWrap=True))
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch()
        discard = ActionButton('放弃修改')
        discard.setAutoDefault(False)
        discard.clicked.connect(prompt.accept)
        buttons.addWidget(discard)
        keep_editing = ActionButton('继续编辑')
        keep_editing.setObjectName('PrimaryButton')
        keep_editing.setDefault(True)
        keep_editing.clicked.connect(prompt.reject)
        buttons.addWidget(keep_editing)
        body.addLayout(buttons)
        outer.addLayout(body)
        keep_editing.setFocus()
        discarded = prompt.exec() == QDialog.Accepted
        prompt.deleteLater()
        return discarded

    def load_choice(self, i):
        if not self.may_discard():
            self.library.setCurrentIndex(self.choice)
            return
        key = self.library.itemData(i)
        path = None
        fitted, aspects, collapsed = set(), {}, {}
        if key == 'blank':
            name, pages = '我的布局', blank()
        elif key == 'demo':
            name, pages = '赛事监控', demo()
        else:
            path = Path(key)
            try:
                raw = path.read_text(encoding='utf-8')
                name, pages, fitted, aspects, collapsed = read_drawing(raw.lstrip('\ufeff'))
            except (ValueError, KeyError, TypeError, OSError) as e:
                self.hint.setText(f'无法打开布局 · {e}')
                self.library.setCurrentIndex(self.choice)
                return
        self.pages, self.path, self.choice = pages, path, i
        self.copied_direction = None
        self.fitted = fitted
        self.aspects = aspects
        self.compact_pages = {d: variant.apply(pages[d]) for d, variant in collapsed.items()}
        self.compact_aspects = {d: variant.aspect for d, variant in collapsed.items()}
        self.saved_compact = self.compact_pages.copy()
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
        if self.live:
            self.live.configure_canvas()
        else:
            self.configure_variant_canvas()
        if self.on_wall and not self.live:
            self.layout_variant.buttons['collapsed'].setEnabled(bool(self.pages[self.direction]))
        self.canvas.panes = self.panes
        self.canvas.placements = self.placements[self.direction]
        if self.cards is not None and self.isVisible():
            self.cards.sync_sources()
        if not self.live:
            self.canvas.fitted = not self.edit_collapsed and self.direction in self.fitted
        self.canvas.hover = -1
        selected = indices if indices is not None else {index}
        self.canvas.select({i for i in selected if 0 <= i < len(self.panes)}, index)
        if self.live:
            self.undo_button.setEnabled(bool(self.history))
        else:
            self.undo_button.setEnabled(any(not self.on_wall or h[:2] == (self.direction, self.edit_collapsed)
                                            for h in self.history) and not self.canvas.locked)
        issue = problem(self.panes)
        self.hint.setText(self.live.drag_hint() if self.live else
                          '再点眼睛图标可继续编辑' if self.canvas.locked else
                          f'保存前需调整 · {issue}' if issue else
                          'Ctrl 多选，Alt 横移或竖移，Shift 等比缩放。')

    def selection(self, index):
        if self.picking:
            chat_index = self.bind_index
            self.picking = False
            if index >= 0 and self.panes[index].kind == '画面':
                self.change_pane(chat_index, source=self.panes[index].number, follow_main=False)
            else:
                self.sync(chat_index)
                self.hint.setText('请选择画面格作为弹幕来源')
            return
        selected = self.canvas.indices
        multi = len(selected) > 1
        primary = self.panes[index] if index >= 0 else None
        p = primary if not multi else None
        editable = not self.canvas.locked
        grouped = {self.panes[i].group for i in selected}
        single_group = multi and len(grouped) == 1 and 0 not in grouped
        self.detail.setText((f'组合 · {len(selected)} 格' if single_group else f'已选 {len(selected)} 格')
                            if multi else p.label if p else '格子属性')
        self.geometry_fields.setVisible(p is not None)
        self.geometry_fields.setEnabled(editable)
        self.geometry_hint.setVisible(p is None)
        if p:
            self.geometry_fields.set_box(p.box)
            for field in self.geometry_fields.fields[:2]:
                field.setEnabled(not p.locked)
        elif editable:
            self.geometry_hint.setText('拖动任一选中格即可一起移动' if multi else '点击画布上的格子查看属性')
        else:
            self.geometry_hint.hide()
        self.duplicate.setEnabled(bool(selected) and editable)
        self.delete.setEnabled(bool(selected) and editable)
        self.convert_video.setEnabled(editable and (not multi or single_group) and primary is not None
                                      and primary.kind == '画面' and not primary.locked)
        self.group_button.setVisible(multi and not (self.live and single_group))
        self.group_button.setEnabled(editable and not single_group)
        self.ungroup.setVisible(bool(grouped - {0}))
        self.ungroup.setEnabled(editable)
        if self.live:
            self.templates.update(p)
        self.style_name.setVisible(multi and editable)
        self.save_style.setVisible(multi and editable)
        self.style_hint.setText('给选区命名，点「存为样式」，即可在其他布局插入。' if multi else
                                '按住 Ctrl 点选格子，或按住 Ctrl 从空白处框选。' if self.live else
                                '按住 Ctrl 点选至少两个格子，或从空白处框选，即可存为样式。')
        self.style_hint.setVisible(editable)
        chat = p is not None and p.kind == '弹幕' and not self.edit_collapsed
        for control in (self.source, self.source_label, self.pick, self.overlay):
            control.setVisible(chat)
            control.setEnabled(editable)
        if chat:
            self.source.clear()
            self.source.addItem('待绑定', 0)
            for v in self.panes:
                if v.kind == '画面':
                    self.source.addItem(v.label, v.number)
            self.source.addItem('跟随主画面', -1)
            self.source.setCurrentIndex(self.source.findData(-1 if p.follow_main else p.source))
            self.overlay.setChecked(p.overlay)
        if self.live:
            self.live.selection_changed(index, p)

    def apply_geometry(self):
        canvas = self.canvas
        if canvas.locked or len(canvas.indices) != 1:
            return
        try:
            box = self.geometry_fields.box()
        except ValueError as error:
            reason = str(error)
        else:
            panes = list(self.panes)
            index = canvas.index
            pane = panes[index]
            if pane.ratio_locked:
                x, y, right, bottom = box
                left, top, r, b = pane.box
                width, height = r - left, b - top
                if right - x != width:
                    bottom = y + round((right - x) * height / width)
                else:
                    right = x + round((bottom - y) * width / height)
                box = x, y, right, bottom
            panes[index] = replace(pane, box=box)
            reason = problem(panes) if pane.allows_box(box) else '请先解除格子锁定'
            if not reason:
                self.commit_edit(panes, index)
                return
        self.geometry_hint.setText(reason)
        self.geometry_hint.show()

    def set_direction(self, direction):
        if self.on_wall and self.wall_direction() == '竖屏' and direction == '横屏':
            self.views.setValue('竖屏')
            return
        self.canvas.direction = direction
        self.grid_options.set_spec(self.grid_specs[direction])
        self.canvas.set_grid_spec(self.grid_specs[direction])
        if self.edit_collapsed and not self.pages[direction]:
            self.layout_variant.setValue('expanded')
        self.sync()
        if self.on_wall and self.isVisible():
            self.expand_legacy_page()

    def wall_direction(self):
        return '竖屏' if self.host.sidebar.side == 'top' else '横屏'

    def follow_wall_direction(self, side):
        if self.live:
            self.live.refresh()
            return
        direction = '竖屏' if side == 'top' else '横屏'
        self.canvas.wall_direction = direction
        self.views.buttons['横屏'].setEnabled(side != 'top')
        if self.direction != direction:
            self.views.setValue(direction)
        else:
            self.canvas.update()

    def expand_legacy_page(self):
        if self.edit_collapsed or self.direction not in self.fitted or self.direction != self.wall_direction():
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
        self.aspects[self.direction] = area.width() / area.height()
        if clean:
            self.saved = encode(self.name.text(), self.pages)
        self.sync()

    def commit_edit(self, panes, index, placements=None, *, indices=None):
        if self.canvas.locked:
            return
        if self.live:
            self.live.commit_edit(panes, index, indices)
            return
        c = self.canvas
        brush = c.tool
        if indices is None and c.style_panes:
            indices = set(range(len(self.panes), len(panes)))
        elif indices is None and not c.tool and index == c.index and len(panes) == len(self.panes):
            indices = c.indices
        old = self.placements[self.direction]
        if placements is None:
            placements = (old if self.edit_collapsed else
                          {p.number: old[p.number] for p in panes if p.kind == '画面' and p.number in old})
        if panes != self.panes or placements != old:
            drafts = self.compact_pages if self.edit_collapsed else self.pages
            aspects = self.compact_aspects if self.edit_collapsed else self.aspects
            self.history.append((self.direction, self.edit_collapsed, drafts.get(self.direction),
                                 c.index, set(c.indices), old, aspects.get(self.direction), None))
            drafts[self.direction] = panes
            frame = c.frame()
            if self.on_wall and not frame.isEmpty():
                aspects[self.direction] = frame.width() / frame.height()
            self.placements[self.direction] = placements
        self.sync(index, indices)
        if brush:
            self.set_brush(brush)

    def drop_room(self, rid, panes, index):
        placed = {n: r for n, r in self.placements[self.direction].items() if r != rid}
        placed[panes[index].number] = rid
        self.commit_edit(panes, index, placed)

    def arm(self, kind, *, linked=False):
        if self.canvas.locked:
            return
        if self.canvas.tool and self.canvas.tool.kind == kind:
            self.sync(self.canvas.index, self.canvas.indices)
            return
        source = 0
        if linked and self.live and kind == '弹幕' and len(self.canvas.indices) == 1:
            selected = self.panes[self.canvas.index]
            if selected.kind == '画面':
                source = selected.number
        self.sync()
        self.set_brush(Pane(kind, 0, (0, 0, 250, 250), source=source))
        if source and self.canvas.tool:
            self.hint.setText(f'在空白处画出弹幕栏，来源为画面 {source:02}。')

    def set_brush(self, p):
        kind = p.kind
        existing = [p.number for p in self.panes if p.kind == kind]
        if kind == '画面' and len(existing) >= 16:
            self.hint.setText('这一版已有 16 个画面格')
            return
        self.canvas.tool = replace(p, number=max(existing, default=0) + 1, group=0)
        self.add_video.setChecked(kind == '画面')
        self.add_chat.setChecked(kind == '弹幕')
        self.hint.setText(f'在空白处绘制{kind}格，拖已有格子移动。' if self.live else
                          f'在空白处连续绘制{kind}格，点已有格子可调整')
        self.canvas.setCursor(Qt.CrossCursor)
        self.canvas.setFocus()
        if self.live and not self.live.arm_canvas():
            return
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

    def copy_selection(self):
        if self.canvas.indices and not self.picking:
            self.copied_panes = [self.panes[i] for i in sorted(self.canvas.indices)]
            self.copied_direction = self.direction
            self.hint.setText(f'已复制 {len(self.copied_panes)} 个格子')

    def paste_selection(self):
        if not self.copied_panes or self.picking:
            return
        first = len(self.panes)
        gap = max(1, round(12 * SIZE / self.canvas.frame().height()))
        panes = paste_panes(self.panes, self.copied_panes, gap,
                            keep_sources=self.copied_direction == self.direction)
        if self.canvas.tool or self.canvas.style_panes:
            self.sync(self.canvas.index, self.canvas.indices)
        self.commit_edit(panes, first, indices=set(range(first, len(panes))))

    def set_drawing_ratio(self, ratio):
        canvas = self.canvas
        canvas.creation_ratio = ratio
        if (ratio is None or canvas.locked or self.picking or not canvas.indices
                or canvas.tool or canvas.style_panes):
            return
        frame = canvas.frame()
        if frame.isEmpty():
            return
        ratio *= frame.height() / frame.width()
        panes = list(self.panes)
        for index in canvas.indices:
            pane = panes[index]
            if pane.ratio_locked:
                self.hint.setText('请先关闭所选格子的比例锁定')
                return
            x, y, right, bottom = pane.box
            width, height = right - x, bottom - y
            fitted_height = min(height, width / ratio)
            panes[index] = replace(pane, box=(x, y, x + round(fitted_height * ratio), y + round(fitted_height)))
        if issue := problem(panes, draft=True):
            self.hint.setText(f'无法调整比例 · {issue}')
        else:
            self.commit_edit(panes, canvas.index, indices=canvas.indices)
        canvas.setFocus()

    def set_grid_visible(self, visible):
        self.canvas.show_grid = visible
        self.canvas.update()
        if self.host is not None:
            self.host.settings['free_layout_show_grid'] = visible
            self.host._save_timer.start()

    def set_grid_spec(self, spec):
        self.grid_specs[self.direction] = spec
        self.canvas.set_grid_spec(spec)
        if self.host is not None:
            self.host.settings['free_layout_grid_specs'] = self.grid_specs.copy()
            self.host._save_timer.start()

    def set_grid_snap(self, enabled):
        self.canvas.set_grid_snap(enabled)
        if self.host is not None:
            self.host.settings['free_layout_snap_grid'] = enabled
            self.host._save_timer.start()

    def set_aspect_lock(self, locked):
        if self.live:
            self.change_pane(self.canvas.index, ratio_locked=locked)
            return
        self.canvas.aspect_locked = locked
        if self.host is not None:
            self.host.settings['free_layout_aspect_locked'] = locked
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

    def convert_selected(self):
        index = self.canvas.index
        if not self.convert_video.isEnabled() or index < 0:
            return
        if self.live:
            try:
                self.host.danmaku_lifecycle._check_pane_recording(self.host.wall.tiles[index])
                self.host.wall.pane_danmaku.convert_free_video(index)
            except ValueError as error:
                self.hint.setText(str(error))
            else:
                self.sync(len(self.host.wall.free_page.panes) - 1)
                self.host.wall.pane_danmaku.expand_picker(self.canvas.index)
            return
        direction, collapsed = self.direction, self.edit_collapsed
        video = self.panes[index]
        expanded, compact = self.pages[direction], self.compact_pages.get(direction)
        mapped = collapsed_slots(expanded, compact) if compact is not None else None
        if collapsed and compact is not None and mapped is None:
            self.hint.setText('请先让展开与收起排布中的画面格对应起来')
            return
        chat_number = max((p.number for p in (*expanded, *(compact or ())) if p.kind == '弹幕'), default=0) + 1
        placements = self.placements[direction]
        self.history.append((direction, collapsed, None, index, set(self.canvas.indices), placements, None,
                             (expanded, compact)))
        self.pages[direction] = convert_video_to_chat(expanded, video.number, chat_number)
        if mapped is not None:
            self.compact_pages[direction] = convert_video_to_chat(mapped, video.number, chat_number)
        self.placements[direction] = {n: rid for n, rid in placements.items() if n != video.number}
        self.configure_variant_canvas()
        selected = next((i for i, pane in enumerate(self.panes)
                         if pane.kind == '弹幕' and pane.number == chat_number), -1)
        self.sync(selected)

    def delete_selected(self):
        if self.live:
            self.live.delete_selected()
            return
        panes = self.panes
        for index in sorted(self.canvas.indices, reverse=True):
            panes = remove(panes, index)
        self.commit_edit(panes, -1)

    def group_selection(self, group):
        selected = self.canvas.indices
        if self.live and not group:
            from .free_layout import members
            selected = members(self.panes, selected)
        if self.canvas.locked or len(selected) < 2:
            return
        groups = {self.panes[i].group for i in selected}
        if group and len(groups) == 1 and 0 not in groups:
            return
        value = max((p.group for p in self.panes), default=0) + 1 if group else 0
        panes = [replace(p, group=value) if i in selected else p for i, p in enumerate(self.panes)]
        self.commit_edit(panes, self.canvas.index, indices=selected)
        self.canvas.setFocus()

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
            if self.live:
                self.live.arm_canvas()

    def change_pane(self, i, **values):
        panes = list(self.panes)
        panes[i] = replace(panes[i], **values)
        if reason := problem(panes, draft=bool(problem(self.panes))):
            self.sync(i)
            self.hint.setText(reason)
        else:
            self.commit_edit(panes, i)

    def set_overlay(self, on):
        if self.canvas.tool and self.canvas.tool.kind == '弹幕':
            self.canvas.tool = replace(self.canvas.tool, overlay=on)
        else:
            self.change_pane(self.canvas.index, overlay=on)

    def bind_combo(self, i):
        source = self.source.itemData(i)
        if source == -1:
            self.change_pane(self.canvas.index, follow_main=True)
        else:
            self.change_pane(self.canvas.index, source=source, follow_main=False)

    def pick_source(self):
        self.sync(self.canvas.index)
        self.picking = True
        self.canvas.pick_video = True
        self.bind_index = self.canvas.index
        self.hint.setText('点击要读取弹幕的画面格')

    def undo(self):
        if self.live:
            self.live.undo()
            return
        steps = [i for i, h in enumerate(self.history)
                 if not self.on_wall or h[:2] == (self.direction, self.edit_collapsed)]
        if steps and not self.canvas.locked:
            direction, collapsed, panes, index, indices, placed, aspect, conversion = self.history.pop(steps[-1])
            if conversion is not None:
                expanded, compact = conversion
                self.pages[direction] = expanded
                if compact is None:
                    self.compact_pages.pop(direction, None)
                else:
                    self.compact_pages[direction] = compact
                self.placements[direction] = placed
                self.views.setValue(direction)
                self.sync(index, indices)
                return
            drafts = self.compact_pages if collapsed else self.pages
            aspects = self.compact_aspects if collapsed else self.aspects
            if panes is None:
                drafts.pop(direction, None)
            else:
                drafts[direction] = panes
            if aspect is None:
                aspects.pop(direction, None)
            else:
                aspects[direction] = aspect
            if not collapsed:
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
        for control in (self.add_video, self.add_chat, self.copy_wall, self.ratio,
                        self.aspect_lock, self.grid_switch, self.snap, self.grid_snap, self.grid_options, self.name):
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
        if self.live:
            self.live.save_preset()
            return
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
        collapsed = {}
        for direction, panes in self.compact_pages.items():
            original = self.pages[direction]
            if not original:
                continue
            remapped = collapsed_slots(original, panes)
            if remapped is None:
                self.show_save_error(f'{direction}收起排布需要和展开排布有相同数量的画面格及弹幕格，请切换排布调整')
                return
            if reason := problem(remapped):
                self.show_save_error(f'{direction}收起排布无法保存 · {reason}')
                return
            if remapped:
                collapsed[direction] = CollapsedLayout.from_panes(self.compact_aspects[direction], remapped)
        path = self.path or self.directory / f'{uuid4().hex}.json'
        raw = encode(name, self.pages, self.fitted, aspects=self.aspects, collapsed=collapsed)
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
        self.saved_compact = self.compact_pages.copy()
        if self.on_wall:
            self.original_placements = {d: m.copy() for d, m in self.placements.items()}
            if not self.close():
                return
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
        if self.drawing_draft and DrawingDraft.is_saved_draft(self.draft_key):
            try:
                self.live.update_draft()
                self.drawing_draft.save(self.directory)
            except OSError as error:
                self.show_save_error(f'绘制草稿保存失败 · {error}')
                event.ignore()
            else:
                event.accept()
            return
        event.setAccepted(bool(self.live) or self.host._closing or self.may_discard())

    def reject(self):
        if self.canvas.tool or self.canvas.drag or self.canvas.style_panes or self.canvas.marquee or self.picking:
            self.escape_tool()
        else:
            self.cancel()

    def keyPressEvent(self, event):
        if self.canvas.hasFocus() and event.matches(QKeySequence.StandardKey.Cancel):
            # An unbound Esc on the canvas must not fall back to QDialog.reject().
            event.ignore()
            return
        super().keyPressEvent(event)

    def escape_tool(self):
        if self.canvas.tool or self.canvas.drag or self.canvas.style_panes or self.canvas.marquee or self.picking:
            self.sync(self.canvas.index, self.canvas.indices)
        else:
            self.sync()
