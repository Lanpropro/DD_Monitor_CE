"""Settings for the Bilibili viewing queue and its ordered priority list."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout, QHBoxLayout, QLabel, QListWidget, QPushButton, QVBoxLayout, QWidget,
)

from . import theme
from .bili_viewing_queue import priority_ids
from .motion import AnimatedDialog
from .settings_streamer_picker import StreamerPicker
from .ui import ActionButton, SegmentedControl, SelectControl


class PriorityDialog(AnimatedDialog):
    def __init__(self, rooms, priority, parent=None):
        super().__init__(parent)
        self.setWindowTitle('优先上报主播')
        self.resize(520, 560)
        self.rooms = {rid: {**room, 'name': room.get('name') or rid,
                            'followed': room.get('followed', True)}
                      for rid, room in rooms.items() if rid.isdigit()}
        self.priority = list(priority)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addWidget(QLabel('点击关注主播加入名单，名单外按基础顺序继续排队。', objectName='SettingsHint'))
        self.picker = StreamerPicker(self.rooms)
        self.picker.selected.connect(self.add)
        self.picker.search.returnPressed.connect(self.picker.select_first)
        layout.addWidget(self.picker)
        tools = QHBoxLayout()
        self.label = QLabel()
        tools.addWidget(self.label, 1)
        self.up = ActionButton('上移')
        self.down = ActionButton('下移')
        self.remove = ActionButton('移除')
        for button in (self.up, self.down, self.remove):
            button.setAutoDefault(False)
            tools.addWidget(button)
        self.up.clicked.connect(lambda: self.move_item(-1))
        self.down.clicked.connect(lambda: self.move_item(1))
        self.remove.clicked.connect(lambda: self.move_item(0))
        layout.addLayout(tools)
        self.listing = QListWidget()
        self.listing.setAccessibleName('优先顺序')
        self.listing.currentRowChanged.connect(self._selection)
        layout.addWidget(self.listing, 1)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = ActionButton('取消')
        save = QPushButton('确定', objectName='PrimaryButton')
        for button in (cancel, save):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        cancel.clicked.connect(self.reject)
        save.clicked.connect(self.accept)
        layout.addLayout(buttons)
        self._refresh(0)

    def _selection(self, row):
        self.up.setEnabled(row > 0)
        self.down.setEnabled(0 <= row < len(self.priority) - 1)
        self.remove.setEnabled(row >= 0)

    def _refresh(self, row):
        self.picker.set_occupied(self.priority)
        self.listing.clear()
        self.label.setText(f'优先顺序 · {len(self.priority)} 人')
        for index, rid in enumerate(self.priority, 1):
            name = self.rooms.get(rid, {}).get('name')
            self.listing.addItem(f'{index}.  {name}  ·  {rid}' if name else f'{index}.  {rid}')
        self.listing.setCurrentRow(min(row, len(self.priority) - 1))
        self._selection(self.listing.currentRow())

    def add(self, rid):
        if rid in self.rooms and rid not in self.priority:
            self.priority.append(rid)
            self._refresh(len(self.priority) - 1)

    def move_item(self, step):
        row = self.listing.currentRow()
        if row < 0 or not 0 <= row + step < len(self.priority):
            return
        rid = self.priority.pop(row)
        if step:
            self.priority.insert(row + step, rid)
        self._refresh(row + step)


class ViewingOptions(QWidget):
    changed = Signal()
    layoutChanged = Signal()

    def __init__(self, settings, rooms):
        super().__init__()
        self.rooms = rooms
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setVerticalSpacing(12)
        self.order = SelectControl()
        for key, text in (('wall', '上墙先后'), ('frequent', '常看优先'), ('remaining', '即将完成优先')):
            self.order.addItem(text, key)
        self.strategy = SegmentedControl([('single', '单个完成'), ('round', '轮次完成')])
        self.edit = ActionButton()
        self.edit.clicked.connect(self._edit)
        for row, (title, widget) in enumerate((
                ('基础顺序', self.order), ('切换方式', self.strategy), ('优先上报主播', self.edit))):
            widget.setAccessibleName(title)
            widget.setMinimumWidth(theme.SETTINGS_STEPPER_WIDTH)
            layout.addWidget(QLabel(title), row, 0)
            layout.addWidget(widget, row, 1, Qt.AlignRight)
        self.hint = QLabel(objectName='SettingsHint')
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint, 3, 0, 1, 2)
        self.order.currentIndexChanged.connect(self._hint)
        self.strategy.valueChanged.connect(self._hint)
        self.restore(settings)

    def set_scope(self, value):
        self.setVisible(value == 'all')
        self.layoutChanged.emit()

    def _hint(self):
        when = ('每间观看进度增加一次就换下一间，轮完再从头开始。'
                if self.strategy.value() == 'round' else '当前房间今日观看任务完成后再切换。')
        order = {'frequent': '常看沿用本机记录，同分按上墙先后。',
                 'remaining': '剩余轮数少的先上报，同轮数时开播早的优先。'
                 }.get(self.order.currentData(), '交换格子不影响上墙顺序。')
        self.hint.setText('只排已点亮粉丝牌且观看任务未满的在播房间。'
                          '名单内优先。' + order + when)
        self.layoutChanged.emit()

    def _edit(self):
        dialog = PriorityDialog(self.rooms, self.priority, self)
        if dialog.exec():
            self._set_priority(dialog.priority)
            self.changed.emit()
        dialog.deleteLater()

    def _set_priority(self, value):
        self.priority = priority_ids(value)
        self.edit.setText(f'管理名单（{len(self.priority)}）' if self.priority else '添加优先主播')

    def restore(self, settings):
        self.order.setCurrentIndex(max(0, self.order.findData(settings.get('bili_viewing_order'))))
        self.strategy.setValue('round' if settings.get('bili_viewing_strategy') == 'round' else 'single')
        self._set_priority(settings.get('bili_viewing_priority'))
        self._hint()

    def values(self):
        return {'bili_viewing_order': self.order.currentData(),
                'bili_viewing_strategy': self.strategy.value(),
                'bili_viewing_priority': list(self.priority)}
