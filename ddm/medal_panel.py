"""Room medal details and explicit Bilibili account actions."""
from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QStyle,
                               QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout, QWidget)

from .bili_interaction.popup import AnchoredPopup
from .medal_chip import CHIP_HEIGHT, MedalChip, chip_width, paint_medal_chip
from .ui import ActionButton, HintLabel, SettingsProgressBar


class _MedalRow(QStyledItemDelegate):
    def paint(self, painter, option, index):
        # Keep the searchable, accessible item text and Qt's selection background.
        style = QStyleOptionViewItem(option)
        self.initStyleOption(style, index)
        style.text = ''
        option.widget.style().drawControl(QStyle.CE_ItemViewItem, style, painter, option.widget)
        medal = index.data(Qt.UserRole + 1)
        area = option.rect.adjusted(8, 0, -8, 0)
        chip = QRect(area.left(), area.y() + (area.height() - CHIP_HEIGHT) // 2,
                     chip_width(medal), CHIP_HEIGHT)
        painter.save()
        painter.setClipRect(area, Qt.IntersectClip)
        paint_medal_chip(painter, chip, medal)
        area.setLeft(chip.right() + 9)
        selected = option.state & QStyle.State_Selected
        painter.setPen(option.palette.highlightedText().color() if selected else option.palette.text().color())
        name = option.fontMetrics.elidedText(medal.get('uname') or '', Qt.ElideRight, area.width())
        painter.drawText(area, Qt.AlignLeft | Qt.AlignVCenter, name)
        painter.restore()


class MedalProgress(QWidget):
    def __init__(self, label):
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(5)
        line = QHBoxLayout()
        line.addWidget(QLabel(label))
        line.addStretch()
        self.values = QLabel()
        line.addWidget(self.values)
        column.addLayout(line)
        self.bar = SettingsProgressBar()
        self.bar.setAccessibleName(label)
        column.addWidget(self.bar)

    def set_progress(self, current, limit):
        self.values.setText(f"{current if current is not None else '—'} / {limit or '—'}")
        self.bar.setValue(min(100, round(100 * current / limit)) if current and limit else 0)


class MedalPanel(AnchoredPopup):
    def __init__(self, host, medals):
        super().__init__(host)
        self.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAccessibleName('粉丝牌详情')
        self.host = host
        self.medals = medals
        self.room = {}
        self.setFixedWidth(346)
        body = QVBoxLayout(self)
        body.setContentsMargins(16, 12, 16, 14)
        body.setSpacing(12)
        header = QHBoxLayout()
        self.chip = MedalChip()
        self.state = QLabel()
        close = ActionButton('关闭')
        close.setAccessibleName('关闭粉丝牌面板')
        close.clicked.connect(self.hide)
        header.addWidget(self.chip)
        header.addWidget(self.state)
        header.addStretch()
        header.addWidget(close)
        body.addLayout(header)
        self.stats = QWidget()
        stats = QVBoxLayout(self.stats)
        stats.setContentsMargins(0, 0, 0, 0)
        stats.setSpacing(8)
        self.progress = MedalProgress('亲密度')
        self.next_level = HintLabel()
        self.today = MedalProgress('今日已获得')
        stats.addWidget(self.progress)
        stats.addWidget(self.next_level)
        stats.addWidget(self.today)
        body.addWidget(self.stats)
        wearing = QHBoxLayout()
        wearing.addWidget(QLabel('当前佩戴'))
        self.worn = MedalChip()
        wearing.addWidget(self.worn)
        self.no_worn = HintLabel('未佩戴')
        wearing.addWidget(self.no_worn)
        wearing.addStretch()
        self.switch = ActionButton('切换佩戴')
        self.switch.clicked.connect(self._choose)
        wearing.addWidget(self.switch)
        body.addLayout(wearing)
        self.picker = QWidget()
        picker = QVBoxLayout(self.picker)
        picker.setContentsMargins(0, 0, 0, 0)
        self.options = QListWidget()
        self.options.setItemDelegate(_MedalRow(self.options))
        self.options.setObjectName('FollowList')
        self.options.setAccessibleName('选择要佩戴的粉丝牌')
        self.options.setFixedHeight(144)
        self.options.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.options.currentItemChanged.connect(self._check_choice)
        picker.addWidget(self.options)
        picker.addWidget(HintLabel('切换后，此账号在所有直播间都会佩戴新粉丝牌。'))
        self.confirm = ActionButton('确认佩戴')
        self.confirm.setProperty('textActionKind', 'primary')
        self.confirm.clicked.connect(self._wear)
        picker.addWidget(self.confirm)
        body.addWidget(self.picker)
        self.status = HintLabel()
        self.status.setTextFormat(Qt.PlainText)
        body.addWidget(self.status)
        actions = QHBoxLayout()
        self.visit = ActionButton('去直播间')
        self.visit.clicked.connect(self._visit)
        actions.addWidget(self.visit)
        actions.addStretch()
        self.retry = ActionButton('重试')
        self.retry.clicked.connect(self._retry)
        actions.addWidget(self.retry)
        self.like = ActionButton()
        self.like.setProperty('textActionKind', 'primary')
        self.like.clicked.connect(self._like)
        actions.addWidget(self.like)
        body.addLayout(actions)
        self.medals.changed.connect(self._refresh)

    def open_at(self, anchor, room):
        if self.isVisible():
            self.medals.close_detail()
        self.room = dict(room)
        self.room_id = str(room['room_id'])
        self.uid = room.get('uid') or 0
        self.picker.hide()
        self.medals.detail(self.room_id, self.uid)
        self._refresh()
        super().open_at(anchor)

    def hideEvent(self, event):
        self.room = {}
        self.medals.close_detail()
        super().hideEvent(event)

    def _refresh(self):
        if not self.room:
            return
        service = self.medals
        item = service.lookup(self.room_id, self.uid)
        self.chip.set_medal(item)
        if item:
            self.state.setText('已点亮' if item['lighted'] else '未点亮')
        else:
            self.state.setText('正在读取粉丝牌…' if service.busy else '暂无本房间的粉丝牌')
        current, target = item.get('current'), item.get('next')
        self.progress.set_progress(current, target)
        self.today.set_progress(item.get('today'), item.get('limit'))
        if current is not None and target and target > current:
            self.next_level.setText(f'距下一级还差 {target - current} 亲密度')
            self.next_level.show()
        else:
            self.next_level.hide()
        worn = service.worn()
        self.worn.set_medal(worn or {})
        self.no_worn.setText('佩戴状态待确认' if worn is None else '未佩戴')
        self.no_worn.setVisible(not worn)
        if not item:
            self.picker.hide()
            self.options.clear()
        choosing = not self.picker.isHidden()
        self.stats.setVisible(bool(item) and not choosing)
        self.switch.setText('取消' if choosing else '切换佩戴')
        self.switch.setEnabled(bool(item) and not service.busy)
        if choosing:
            self._check_choice()
        count = item.get('likes')
        self.like.setText(f'点赞 {count} 次' if count else '点赞')
        self.like.setVisible(not choosing and bool(count))
        self.like.setEnabled(bool(item.get('like_enabled')) and not service.busy)
        self.retry.setVisible(bool(service.error) and not choosing)
        self.retry.setEnabled(not service.busy)
        text = service.error or service.message
        if not text and not choosing:
            text = item.get('like_hint') or ''
        if not text and service.busy:
            text = '正在读取…'
        self.status.setText(text)
        self.status.setVisible(bool(text))
        self.adjustSize()
        if self.isVisible():
            self._schedule_placement()

    def _choose(self):
        if self.picker.isHidden():
            self.options.clear()
            for medal in self.medals.all_medals():
                if not medal.get('id'):
                    continue
                label = f"{medal['name']} {medal['level']}    {medal.get('uname') or ''}"
                row = QListWidgetItem(label, self.options)
                row.setData(Qt.UserRole, medal['id'])
                row.setData(Qt.UserRole + 1, medal)
            self.picker.show()
        else:
            self.picker.hide()
        self._refresh()

    def _check_choice(self):
        selected = self.options.currentItem()
        self.confirm.setEnabled(not self.medals.busy and selected is not None
                                and selected.data(Qt.UserRole) != (self.medals.worn() or {}).get('id'))

    def _wear(self):
        selected = self.options.currentItem()
        if selected is not None and self.confirm.isEnabled():
            self.picker.hide()
            self.medals.wear(selected.data(Qt.UserRole))
            self._refresh()

    def _like(self):
        self.medals.like(self.room_id, self.uid)

    def _retry(self):
        self.medals.detail(self.room_id, self.uid, refresh=True)

    def _visit(self):
        placement = self.host.room_placement
        url = placement.room_browser_url(self.room)
        if url:
            self.hide()
            placement.open_room_browser(url)
