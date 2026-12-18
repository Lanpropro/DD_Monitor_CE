"""Layout template controls and reversible slot edits for the live drawing drawer."""
from dataclasses import dataclass

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QSizePolicy

from . import layouts
from .free_layout import SIZE, Pane, bounds, members
from .free_layout_templates import arrange, preset_shape
from .free_layout_wall import FreePage


@dataclass
class TemplateUndo:
    page: FreePage
    rooms: dict


class LayoutTemplates:
    def __init__(self, editor, thumbnail, grouping):
        self.editor = editor
        self.applying = False
        self.select_group = editor.button(grouping, '选中组合', self.select_members)
        self.merge = editor.button(grouping, '合并', lambda: self.apply(merge=True))
        self.merge.setToolTip('将选区合为一格，保留主画面或靠前的画面，停止其余播放。可撤销。')
        block = editor.tool_block()
        block.addWidget(QLabel('布局模板', objectName='SettingsSectionTitle'))
        self.choices = QComboBox()
        self.choices.setAccessibleName('布局模板')
        self.choices.setIconSize(QSize(48, 27))
        self.choices.setMinimumHeight(35)
        self.choices.setMinimumWidth(145)
        self.choices.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.choices.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.choices.currentTextChanged.connect(self.choices.setToolTip)
        block.addWidget(self.choices)
        self.thumbnail = thumbnail
        self.populate()
        actions = QHBoxLayout()
        actions.setSpacing(4)
        block.addLayout(actions)
        self.wall = editor.button(actions, '整墙', lambda: self.apply(whole=True))
        self.wall.setToolTip('应用到整面墙。格子不足时停止多余画面，可撤销。')
        self.selection = editor.button(actions, '选区', lambda: self.apply())
        self.selection.setToolTip('在选中范围内重新排布，选中单格时按模板拆分')
        self.region = editor.button(actions, '画区域', self.draw)
        self.region.setToolTip('在空白处拖框，按模板创建一组格子')

    def populate(self):
        previous = self.choices.currentData()
        self.choices.clear()
        presets = self.editor.host.layout_presets
        self.saved = presets.free.available()
        self.shapes = {}
        for key, spec in layouts.BY_ID.items():
            ratios = presets.overrides.get(key, {}).get('ratios', {})
            if not ratios and any(spec in group for _, group in layouts.LEGACY_GROUPS):
                continue
            if layouts.snap_grid_size(key):
                ratios = self.editor.host.wall.layout_ratios().get(key, {})
            self.shapes[key] = preset_shape(key, ratios)
            portrait = layouts.is_portrait_layout(key)
            name = spec['name'].replace('弹幕', '侧栏')
            self.choices.addItem(self.thumbnail(self.shapes[key], portrait), ('竖屏 · ' if portrait else '') + name, key)
        for key, item in presets.items.items():
            self.shapes[key] = preset_shape(item['base'], item['ratios'])
            self.choices.addItem(self.thumbnail(self.shapes[key]), item['name'], key)
        for key, page in self.saved.items():
            portrait = layouts.is_portrait_layout(key)
            self.shapes[key] = page.panes
            self.choices.addItem(self.thumbnail(page.panes, portrait), ('竖屏 · ' if portrait else '') + page.name, key)
        self.choices.setCurrentIndex(self.choices.findData(previous if previous in self.shapes else '2x2'))

    def update(self, pane):
        editor = self.editor
        count = len(editor.canvas.indices)
        enabled = not editor.edit_collapsed
        self.select_group.setVisible(bool(pane and pane.group))
        self.merge.setVisible(count > 1)
        self.merge.setEnabled(enabled)
        self.selection.setText('拆分' if count == 1 else '选区')
        self.selection.setEnabled(enabled and count > 0)
        self.wall.setEnabled(enabled)
        self.region.setEnabled(enabled)

    def select_members(self):
        canvas = self.editor.canvas
        self.editor.sync(canvas.index, members(canvas.panes, canvas.indices))

    def draw(self):
        editor = self.editor
        editor.sync()
        editor.canvas.template = self.shapes[self.choices.currentData()]
        editor.canvas.tool = Pane('模板', 0, (0, 0, 500, 500))
        if editor.live.arm_canvas():
            editor.hint.setText('在空白处拖框放置模板，按 Esc 取消。')

    def apply(self, *, whole=False, merge=False):
        editor = self.editor
        page = editor.host.wall.free_page
        selection = set(range(len(page.panes))) if whole else editor.canvas.indices
        if not selection and not whole:
            return
        area = (0, 0, SIZE, SIZE) if whole else bounds([page.panes[i] for i in selection])
        key = '1x1' if merge else self.choices.currentData()
        occupied = {p.number for p, t in zip(page.panes[:page.video_count], editor.host.wall.tiles)
                    if t.room.get('room_id')}
        shape = self.shapes[key]
        result = arrange(page.panes, selection, shape, area, typed=key in self.saved, occupied=occupied)
        self.commit(result, len(shape))

    def commit(self, panes, count):
        editor = self.editor
        try:
            candidate = editor.host.wall.free_page.with_panes(panes)
        except ValueError as error:
            editor.show_save_error(str(error))
            return
        if self._replace(candidate):
            inserted = set(panes[-count:])
            selected = {i for i, pane in enumerate(candidate.panes) if pane in inserted}
            editor.sync(min(selected), selected)
            editor.hint.setText('已调整当前墙，点击撤销可恢复。原预设保持不变。')

    def _replace(self, target, *, undo=None):
        editor = self.editor
        host, wall = editor.host, editor.host.wall
        page = wall.free_page
        if page == target or editor.edit_collapsed:
            return False
        keep = {p.number for p in target.panes[:target.video_count]}
        removed = {p.number: t for p, t in zip(page.panes[:page.video_count], wall.tiles) if p.number not in keep}
        if not host.room_preset_control.confirm_removed_recordings(removed.values(), '调整布局'):
            return False
        if undo is None:
            rooms = {n: (dict(t.room), t.volume, t.audio_channel, t.muted) for n, t in removed.items()}
            editor.history.append(TemplateUndo(page, rooms))
            del editor.history[:-50]
        else:
            editor.history.pop()
        editor.live.set_handle_target(None)
        self.applying = True
        try:
            wall.layout_control.commit_free_page(target, template_rooms=undo.rooms if undo else {})
        finally:
            self.applying = False
        if undo:
            editor.sync()
        return True

    def undo(self, step):
        self._replace(step.page, undo=step)
