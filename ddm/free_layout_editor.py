"""Free layout drawing in the wall workspace and the standalone preview."""
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QIODevice, QPoint, QRectF, QSaveFile, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QSizeGrip, QVBoxLayout)

from .free_layout import DIRECTIONS, SIZE, Pane, blank, decode, demo, encode, problem, remove
from .free_layout_canvas import LayoutCanvas
from .free_layout_rooms import WallRoomCards
from .free_layout_tools import DrawingDrawer
from .free_layout_wall import PAGE_KEY, FreePage, default_directory
from .ui import ActionButton, HintLabel, SegmentedControl, SelectControl, ToggleSwitch
from .window_chrome import install_window_chrome


def capture_wall(wall):
    if page := getattr(wall, 'free_page', None):
        return ('竖屏' if wall.layout_id.endswith(':portrait') else '横屏'), list(page.panes)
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
        direction = '竖屏' if host.orientation == 'portrait' else '横屏'
        if key:
            match = PAGE_KEY.fullmatch(key)
            idx = editor.library.findData(str(editor.directory / (match[1] + '.json'))) if match else -1
            if idx < 0:
                editor.deleteLater()
                return None
            direction = '竖屏' if match[2] == 'portrait' else '横屏'
        editor.load_choice(idx)
        editor.views.setValue(direction)
        if key and key == host.wall.layout_id:
            editor.placements[direction] = editor.wall_placements(host.wall.free_page.panes)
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
            self.setAutoFillBackground(True)
        self.setWindowTitle('自由布局编辑器')
        if not on_wall:
            self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.host = host
        library = getattr(getattr(host, 'layout_presets', None), 'free', None)
        self.directory = directory or (library.directory if library else default_directory())
        self.pages = demo()
        self.path = None
        self.history = []
        self.saved = encode('赛事监控', self.pages)
        self.picking = False
        self.canvas = LayoutCanvas()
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
        create = QHBoxLayout() if on_wall else tools
        actions = QHBoxLayout() if on_wall else tools
        self.add_video = self.button(create, '＋ 画面格', lambda: self.arm('画面'))
        self.add_chat = self.button(create, '＋ 弹幕格', lambda: self.arm('弹幕'))
        tools.addStretch()
        self.undo_button = self.button(actions, '撤销', self.undo)
        self.preview = self.button(actions, '锁定预览', self.lock)
        self.preview.setCheckable(True)
        middle = QHBoxLayout()
        outer.addLayout(middle, 1)
        middle.addWidget(self.canvas, 1)
        panel = QFrame(objectName='PluginCard')
        if on_wall:
            self.drawer = DrawingDrawer(self, panel)
            self.canvas.setMinimumSize(72, 72)
            self.canvas.setAcceptDrops(True)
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
            side.addLayout(tools)
            side.addLayout(create)
            self.cards = WallRoomCards(host, self.canvas)
            self.canvas.room_info = self.cards.room_info
        ratio_row = QHBoxLayout()
        side.addLayout(ratio_row)
        ratio_row.addWidget(QLabel('手绘比例' if on_wall else '新格比例'))
        self.ratio = SelectControl()
        self.ratio.setAccessibleName('新格比例')
        self.ratio.setToolTip('按画面实际宽高创建，支持单击放置或拖动绘制')
        for label, value in [('自由', None), ('16:9', 16/9), ('9:16', 9/16),
                             ('4:3', 4/3), ('1:1', 1.)]:
            self.ratio.addItem(label, value)
        self.ratio.currentIndexChanged.connect(self.set_creation_ratio)
        ratio_row.addWidget(self.ratio)
        grid_row = QHBoxLayout()
        grid_row.addWidget(QLabel('网格参考线'), 1)
        self.grid_switch = ToggleSwitch('网格参考线')
        if host is not None:
            self.canvas.show_grid = host.settings.get('free_layout_show_grid', True)
        self.grid_switch.setChecked(self.canvas.show_grid)
        self.grid_switch.toggled.connect(self.set_grid_visible)
        grid_row.addWidget(self.grid_switch)
        side.addLayout(grid_row)
        if on_wall:
            if self.cards.count():
                side.addWidget(QLabel('墙上临时房间', objectName='SettingsSectionTitle'))
            side.addWidget(self.cards)
            self.cards.setVisible(bool(self.cards.count()))
        self.copy_wall = self.button(side, '从当前画面墙复制', self.import_wall)
        self.copy_wall.setVisible(host is not None)
        side.addSpacing(6)
        self.detail = QLabel(objectName='SettingsSectionTitle')
        side.addWidget(self.detail)
        self.geometry_hint = HintLabel()
        side.addWidget(self.geometry_hint)
        row = QHBoxLayout()
        side.addLayout(row)
        self.duplicate = self.button(row, '复制格子', self.duplicate_selected)
        self.delete = self.button(row, '移除', self.delete_selected)
        self.unplace = self.button(side, '移出房间，保留空格', self.unplace_selected)
        self.source_label = QLabel('弹幕来源')
        side.addWidget(self.source_label)
        self.source = SelectControl()
        side.addWidget(self.source)
        self.pick = self.button(side, '在画布点选来源', self.pick_source)
        self.overlay = QCheckBox('允许覆盖画面')
        side.addWidget(self.overlay)
        if self.cards is None or not self.cards.count():
            side.addStretch()
        self.snap = QCheckBox('边缘与中心吸附')
        self.snap.setChecked(True)
        side.addWidget(self.snap)
        if on_wall:
            side.addLayout(actions)
        else:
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
        self.canvas.message.connect(self.hint.setText)
        self.source.activated.connect(self.bind_combo)
        self.overlay.clicked.connect(self.set_overlay)
        self.snap.toggled.connect(lambda on: setattr(self.canvas, 'snap', on))
        self.populate()
        self.sync(0)
        if not on_wall:
            install_window_chrome(self)

    def showEvent(self, event):
        super().showEvent(event)
        if self.on_wall:
            self.drawer.attach()
            if self.cards.tiles:
                self.cards.timer.start()

    def hideEvent(self, event):
        if self.on_wall:
            self.cards.timer.stop()
            self.cards.frame = None
            if self.isHidden():
                self.drawer.detach()
        super().hideEvent(event)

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
        if key == 'blank':
            name, pages = '我的布局', blank()
        elif key == 'demo':
            name, pages = '赛事监控', demo()
        else:
            path = Path(key)
            try:
                raw = path.read_text(encoding='utf-8')
                name, pages = decode(raw.lstrip('\ufeff'))
            except (ValueError, KeyError, TypeError, OSError) as e:
                self.hint.setText(f'无法打开布局 · {e}')
                self.library.setCurrentIndex(self.choice)
                return
        self.pages, self.path, self.choice = pages, path, i
        self.placements = {d: {} for d in DIRECTIONS}
        self.original_placements = {d: {} for d in DIRECTIONS}
        self.disk_text = raw if path is not None else None
        self.name.setText(name)
        self.saved = encode(name, pages)
        self.history.clear()
        self.sync(0 if self.panes else -1)

    def sync(self, index=-1):
        self.picking = False
        self.canvas.reset_gesture()
        self.canvas.panes = self.panes
        self.canvas.placements = self.placements[self.direction]
        if self.cards is not None:
            self.cards.mark_placements(self.canvas.placements)
        self.canvas.index = index
        self.canvas.hover = -1
        self.selection(index)
        self.undo_button.setEnabled(bool(self.history) and not self.canvas.locked)
        self.hint.setText('预览已锁定，点击「继续编辑」可调整布局' if self.canvas.locked else
                          '拖动格子移动，拖边或角缩放。按住 Shift 保持原比例。')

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
        p = self.panes[index] if index >= 0 else None
        editable = not self.canvas.locked
        self.detail.setText(p.label if p else '格子属性')
        if p:
            x, y, r, b = p.box
            self.geometry_hint.setText(f'宽 {(r-x)/10:g}%   ·   高 {(b-y)/10:g}%')
        else:
            self.geometry_hint.setText('点击画布上的格子查看属性')
        self.duplicate.setEnabled(bool(p and editable))
        self.delete.setEnabled(bool(p and editable))
        self.unplace.setVisible(bool(self.on_wall and p and p.kind == '画面' and p.number in self.canvas.placements))
        self.unplace.setEnabled(editable)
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
        self.canvas.direction = direction
        self.sync()

    def commit_edit(self, panes, index, placements=None):
        if self.canvas.locked:
            return
        old = self.placements[self.direction]
        if placements is None:
            placements = {p.number: old[p.number] for p in panes if p.kind == '画面' and p.number in old}
        if panes != self.panes or placements != old:
            self.history.append((self.direction, self.panes, self.canvas.index, old))
            self.pages[self.direction] = panes
            self.placements[self.direction] = placements
        self.sync(index)

    def drop_room(self, rid, panes, index):
        placed = {n: r for n, r in self.placements[self.direction].items() if r != rid}
        placed[panes[index].number] = rid
        self.commit_edit(panes, index, placed)

    def unplace_selected(self):
        placed = self.placements[self.direction].copy()
        placed.pop(self.panes[self.canvas.index].number)
        self.commit_edit(self.panes, self.canvas.index, placed)

    def arm(self, kind, template=None):
        if self.canvas.locked:
            return
        existing = [p.number for p in self.panes if p.kind == kind]
        if kind == '画面' and len(existing) >= 16:
            self.hint.setText('这一版已有 16 个画面格')
            return
        self.sync()
        p = template or Pane(kind, 0, (0, 0, 250, 250))
        self.canvas.tool = replace(p, number=max(existing, default=0) + 1)
        self.canvas.copying = template is not None
        self.hint.setText('单击放置，或拖入画板绘制。按 Esc 取消。' if template else
                          '单击放置或拖出格子。自由比例下按 Shift 画正方形。')
        if kind == '弹幕':
            self.overlay.setChecked(p.overlay)
            self.overlay.setVisible(True)
            self.overlay.setEnabled(True)

    def duplicate_selected(self):
        p = self.panes[self.canvas.index]
        self.arm(p.kind, p)

    def set_creation_ratio(self):
        self.canvas.creation_ratio = self.ratio.currentData()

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
        self.commit_edit(remove(self.panes, self.canvas.index), -1)

    def change_pane(self, i, **values):
        panes = list(self.panes)
        panes[i] = replace(panes[i], **values)
        if reason := problem(panes):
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
        self.picking = True
        self.canvas.pick_video = True
        self.bind_index = self.canvas.index
        self.hint.setText('点击要读取弹幕的画面格')

    def undo(self):
        if self.history and not self.canvas.locked:
            direction, panes, index, placed = self.history.pop()
            self.pages[direction] = panes
            self.placements[direction] = placed
            self.views.setValue(direction)
            self.sync(index if index < len(panes) else -1)

    def lock(self, on):
        self.canvas.locked = on
        self.preview.setText('继续编辑' if on else '锁定预览')
        for control in (self.add_video, self.add_chat, self.copy_wall, self.ratio, self.grid_switch, self.snap, self.name):
            control.setEnabled(not on)
        self.sync()

    def import_wall(self):
        try:
            direction, panes = capture_wall(self.host.wall)
        except ValueError as e:
            self.hint.setText(f'无法复制当前墙 · {e}')
            return
        self.views.setValue(direction)
        self.commit_edit(panes, 0, self.wall_placements(panes) if self.on_wall else None)
        self.hint.setText('已复制墙上格子的位置与可用的弹幕绑定')

    def wall_placements(self, panes):
        videos = (p for p in panes if p.kind == '画面')
        tiles = (t for t in self.host.wall.tiles if t.isVisibleTo(self.host.wall))
        return {p.number: str(t.room['room_id']) for p, t in zip(videos, tiles) if t.room.get('room_id')}

    def save(self):
        name = self.name.text().strip()
        if not name:
            self.hint.setText('请输入布局名称')
            return
        if not any(self.pages.values()):
            self.hint.setText('请先画一个画面格或弹幕格，再保存布局')
            return
        path = self.path or self.directory / f'{uuid4().hex}.json'
        raw = encode(name, self.pages)
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            if self.path and path.read_text(encoding='utf-8') != self.disk_text:
                self.hint.setText('此布局已在另一窗口更新，请重新打开后编辑')
                return
            file = QSaveFile(str(path))
            payload = raw.encode('utf-8')
            if (not file.open(QIODevice.WriteOnly) or file.write(payload) != len(payload)
                    or not file.commit()):
                raise OSError(file.errorString())
        except OSError as e:
            self.hint.setText(f'保存失败 · {e}')
            return
        self.name.setText(name)
        self.path, self.saved, self.disk_text = path, raw, raw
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
        if self.canvas.tool or self.canvas.drag or self.picking:
            self.sync(self.canvas.index)
        else:
            self.cancel()
