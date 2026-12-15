"""Settings for the Bilibili viewing queue and its ordered priority list."""
from uuid import uuid4

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
    QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from . import theme
from .bili_viewing_queue import priority_ids
from .avatar_widgets import AVATAR_COLORS, circular_pixmap
from .motion import AnimatedDialog
from .room_add_followed import _FollowedRoomDelegate
from .room_artwork import platform_icon
from .settings_streamer_picker import StreamerPicker
from .ui import ActionButton, SegmentedControl, SelectControl


def _medal_state(lit):
    return '已点亮' if lit else '未点亮'


class _MedalCard(_FollowedRoomDelegate):
    def _paint_card(self, painter, option, entry):
        lit = self.parent().medals[entry.room_id]
        super()._paint_card(painter, option, entry, _medal_state(lit))


class PriorityPicker(StreamerPicker):
    medalsRequested = Signal(str)
    loaded = Signal()

    def __init__(self, rooms):
        self.mode = 'all'
        self.medals = None
        self.pending = ''
        self.error = ''
        super().__init__(rooms)
        self.scroll.setItemDelegate(_MedalCard(self))
        self.medal = SelectControl()
        self.medal.setAccessibleName('粉丝牌')
        for key, text in (('all', '全部'), ('lit', '已点亮'), ('unlit', '未点亮')):
            self.medal.addItem(text, key)
        self.medal.currentIndexChanged.connect(self._filter)
        self.filters.insertWidget(1, QLabel('粉丝牌'))
        self.filters.insertWidget(2, self.medal)

    def load(self):
        if not self.pending:
            self.pending = uuid4().hex
            self.error = ''
            self._arrange()
            self.medalsRequested.emit(self.pending)

    def _filter(self):
        self.mode = self.medal.currentData()
        if self.error:
            self.load()
        else:
            self._arrange()

    def receive_medals(self, token, medals, error):
        if token and token == self.pending:
            self.pending = ''
            self.error = error
            self.medals = None if error else medals
            self.loaded.emit()

    def _matches(self, card, query):
        if not self.medals or card.room_id not in self.medals:
            return False
        if self.mode != 'all' and self.medals[card.room_id] != (self.mode == 'lit'):
            return False
        return super()._matches(card, query)

    def _empty_text(self, query):
        if self.pending:
            return '正在读取粉丝牌…'
        return self.error or '没有符合条件的持牌主播'


class _PriorityButton(ActionButton):
    def __init__(self, label, step):
        super().__init__()
        self.step = step
        self.setToolTip(label)
        self.setAccessibleName(label)
        self.setFixedSize(theme.CONTROL_HEIGHT + 2, theme.CONTROL_HEIGHT + 2)
        self.setAutoDefault(False)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        if not self.isEnabled():
            painter.setOpacity(.35)
        painter.setPen(QPen(theme.qcolor(theme.TEXT1), 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if self.step:
            painter.scale(1, self.step)
            painter.drawLine(0, -6, 0, 6)
            painter.drawLine(-5, 1, 0, 6)
            painter.drawLine(5, 1, 0, 6)
        else:
            painter.drawLine(-5, -5, 5, 5)
            painter.drawLine(-5, 5, 5, -5)
        painter.end()


class _PriorityRow(QStyledItemDelegate):
    def __init__(self, listing, rooms):
        super().__init__(listing)
        self.rooms = rooms
        self.platform = platform_icon('bilibili')

    def sizeHint(self, option, index):
        return QSize(0, max(44, option.fontMetrics.height() + 16))

    def paint(self, painter, option, index):
        rid = index.data(Qt.UserRole)
        room = self.rooms.get(rid, {})
        name = room.get('name') or '未关注主播'
        rect = option.rect.adjusted(2, 2, -2, -2)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setFont(option.font)
        selected = option.state & QStyle.State_Selected
        if selected or option.state & QStyle.State_MouseOver:
            painter.setPen(Qt.NoPen)
            painter.setBrush(theme.qcolor(theme.ACCENT_SOFT if selected else theme.CONTENT_HOVER))
            painter.drawRoundedRect(rect, 8, 8)
        painter.setPen(theme.qcolor(theme.ACCENT if selected else theme.TEXT2))
        painter.drawText(rect.adjusted(0, 0, 36 - rect.width(), 0), Qt.AlignCenter, str(index.row() + 1))
        avatar = QRect(rect.left() + 38, rect.center().y() - 14, 28, 28)
        icon = index.data(Qt.DecorationRole)
        if icon:
            icon.paint(painter, avatar)
        else:
            painter.setPen(Qt.NoPen)
            painter.setBrush(theme.qcolor(AVATAR_COLORS[int(rid) % len(AVATAR_COLORS)]))
            painter.drawEllipse(avatar)
            painter.setPen(Qt.white)
            painter.drawText(avatar, Qt.AlignCenter, name[:1])
        self.platform.paint(painter, QRect(avatar.right() + 12, rect.center().y() - 8, 16, 16))
        detail = _medal_state(index.data(Qt.UserRole + 1)) + '    ID ' + rid
        painter.setPen(theme.qcolor(theme.TEXT2))
        painter.drawText(rect.adjusted(0, 0, -12, 0), Qt.AlignVCenter | Qt.AlignRight, detail)
        text = rect.adjusted(104, 0, -28 - option.fontMetrics.horizontalAdvance(detail), 0)
        painter.setPen(theme.qcolor(theme.TEXT1))
        painter.drawText(text, Qt.AlignVCenter | Qt.AlignLeft,
                         option.fontMetrics.elidedText(name, Qt.ElideRight, text.width()))
        painter.restore()


class PriorityDialog(AnimatedDialog):
    def __init__(self, rooms, priority, parent=None):
        super().__init__(parent)
        self.setWindowTitle('优先上报主播')
        self.resize(560, 610)
        self.rooms = {}
        for rid, room in rooms.items():
            if rid.isdigit():
                info = dict(room) if isinstance(room, dict) else {'name': room}
                info['name'] = info.get('name') or rid
                info.setdefault('followed', True)
                info['platform'] = 'B 站'
                self.rooms[rid] = info
        self.priority = list(priority)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addWidget(QLabel('仅显示已拥有粉丝牌的关注主播。未点亮时不参与上报。', objectName='SettingsHint'))
        self.picker = PriorityPicker(self.rooms)
        self.picker.selected.connect(self.add)
        self.picker.loaded.connect(self._refresh)
        self.picker.search.returnPressed.connect(self.picker.select_first)
        layout.addWidget(self.picker)
        tools = QHBoxLayout()
        self.label = QLabel()
        tools.addWidget(self.label, 1)
        self.up = _PriorityButton('上移', -1)
        self.down = _PriorityButton('下移', 1)
        self.remove = _PriorityButton('移除', 0)
        tools.setSpacing(6)
        for button in (self.up, self.down, self.remove):
            button.clicked.connect(self._move_selected)
            tools.addWidget(button)
        layout.addLayout(tools)
        self.listing = QListWidget()
        self.listing.setAccessibleName('优先顺序')
        self.listing.setItemDelegate(_PriorityRow(self.listing, self.rooms))
        self.listing.setMouseTracking(True)
        self.listing.setMinimumHeight(92)
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.empty = QLabel('从上方选择主播，按名单顺序优先上报', self.listing.viewport())
        self.empty.setObjectName('SettingsHint')
        self.empty.setAlignment(Qt.AlignCenter)
        QVBoxLayout(self.listing.viewport()).addWidget(self.empty)
        self.listing.currentRowChanged.connect(self._selection)
        layout.addWidget(self.listing, 1)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = ActionButton('取消')
        self.save = save = QPushButton('确定', objectName='PrimaryButton')
        for button in (cancel, save):
            button.setMinimumWidth(80)
            button.setAutoDefault(False)
            buttons.addWidget(button)
        cancel.clicked.connect(self.reject)
        save.clicked.connect(self.accept)
        layout.addLayout(buttons)
        self._refresh(0)

    def _selection(self, row):
        self.up.setEnabled(row > 0)
        self.down.setEnabled(0 <= row < self.listing.count() - 1)
        self.remove.setEnabled(row >= 0)

    def _refresh(self, row=0):
        medals = self.picker.medals
        self.save.setEnabled(medals is not None)
        self.picker.set_occupied(self.priority)
        self.listing.clear()
        visible = [rid for rid in self.priority if medals and rid in medals and rid in self.rooms
                   and self.rooms[rid]['followed']]
        self.empty.setVisible(not visible and medals is not None)
        self.label.setText(f'优先顺序 · {len(visible)} 人')
        for index, rid in enumerate(visible, 1):
            room = self.rooms.get(rid, {})
            name = room.get('name') or '未关注主播'
            state = _medal_state(medals[rid])
            item = QListWidgetItem(f'{index}.  {name}  ·  B 站  ·  {state}  ·  ID {rid}', self.listing)
            item.setData(Qt.UserRole, rid)
            item.setData(Qt.UserRole + 1, medals[rid])
            item.setToolTip(item.text())
            if room.get('avatar'):
                face = QPixmap(room['avatar'])
                if not face.isNull():
                    item.setIcon(QIcon(circular_pixmap(face, 56)))
        self.listing.setCurrentRow(min(row, len(visible) - 1))
        if self.listing.currentItem() is not None:
            self.listing.scrollToItem(self.listing.currentItem())
        self._selection(self.listing.currentRow())

    def add(self, rid):
        if (rid in (self.picker.medals or {}) and self.rooms.get(rid, {}).get('followed')
                and rid not in self.priority):
            self.priority.append(rid)
            self._refresh(self.listing.count())

    def _move_selected(self):
        self.move_item(self.sender().step)

    def move_item(self, step):
        row = self.listing.currentRow()
        if row < 0 or not 0 <= row + step < self.listing.count():
            return
        # Hidden slots belong to a different account or a no-longer-followed room.
        rid = self.listing.item(row).data(Qt.UserRole)
        if step:
            other = self.listing.item(row + step).data(Qt.UserRole)
            a, b = self.priority.index(rid), self.priority.index(other)
            self.priority[a], self.priority[b] = other, rid
        else:
            self.priority.remove(rid)
        self._refresh(row + step)


class ViewingOptions(QWidget):
    changed = Signal()
    layoutChanged = Signal()
    medalsRequested = Signal(str)
    medalsReady = Signal(str, dict, str)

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
        dialog.picker.medalsRequested.connect(self.medalsRequested)
        self.medalsReady.connect(dialog.picker.receive_medals)
        dialog.picker.load()
        if dialog.exec():
            self._set_priority(dialog.priority)
            self.changed.emit()
        dialog.deleteLater()

    def _set_priority(self, value):
        self.priority = priority_ids(value)
        self.edit.setText('管理优先名单' if self.priority else '添加优先主播')

    def restore(self, settings):
        self.order.setCurrentIndex(max(0, self.order.findData(settings.get('bili_viewing_order'))))
        self.strategy.setValue('round' if settings.get('bili_viewing_strategy') == 'round' else 'single')
        self._set_priority(settings.get('bili_viewing_priority'))
        self._hint()

    def values(self):
        return {'bili_viewing_order': self.order.currentData(),
                'bili_viewing_strategy': self.strategy.value(),
                'bili_viewing_priority': list(self.priority)}
