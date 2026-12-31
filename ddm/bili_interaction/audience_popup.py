"""On-demand, non-activating audience and guard rankings for one Bilibili room."""
from functools import partial
from html import escape

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import (QHBoxLayout, QListWidget, QListWidgetItem, QSizePolicy,
                               QStyledItemDelegate, QVBoxLayout)

from .. import bili, bili_room_cache, theme
from ..danmaku_format import _paint_guard
from ..image_workers import ChatImageRequests
from ..super_chat_avatar import paint_sc_avatar
from ..ui import HintLabel, RefreshButton, TileButton, paint_playback_popup
from ..ui.selection import ContentTabs
from .audience_api import load_board
from .popup import AnchoredPopup
from .workers import Request, start_worker


class _MemberRow(QStyledItemDelegate):
    """Only the rows actually painted may enqueue an avatar request."""
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.faces = {}
        self.images = ChatImageRequests(view, 'sc-avatars', self._loaded)

    def _loaded(self, url, image):
        self.faces[url] = QPixmap.fromImage(image)
        self.view.viewport().update()

    def clear(self):
        self.images.cancel()
        self.faces.clear()

    def paint(self, painter, option, index):
        member = index.data(Qt.UserRole)
        rect = option.rect
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setClipRect(rect)
        painter.setFont(option.font)
        painter.setPen(theme.qcolor(theme.ACCENT if member.rank <= 3 else theme.TEXT3))
        painter.drawText(rect.left(), rect.y(), 20, rect.height(), Qt.AlignCenter, str(member.rank))
        face = member.avatar
        if face and face not in self.faces:
            self.faces[face] = None
            self.images.request(face)
        x, y = rect.left() + 24, rect.center().y()
        paint_sc_avatar(painter, QRectF(x, y - 11, 22, 22), self.faces.get(face), member.name)
        if member.guard in (1, 2, 3):
            painter.save()
            painter.translate(x + 14, y + 2)
            _paint_guard(painter, 12, member.guard)
            painter.restore()
        x += 32
        align = Qt.AlignVCenter | Qt.AlignLeft
        metrics = option.fontMetrics
        right = rect.right() - 5
        value_width = min((right - x) // 2, metrics.horizontalAdvance(member.value) + 2)
        painter.setPen(theme.qcolor(theme.TEXT2))
        painter.drawText(right - value_width, rect.y(), value_width, rect.height(),
                         Qt.AlignVCenter | Qt.AlignRight,
                         metrics.elidedText(member.value, Qt.ElideRight, value_width))
        width = max(0, right - x - value_width - 8)
        painter.setPen(theme.qcolor(theme.TEXT1))
        painter.drawText(x, rect.y(), width, rect.height(), align,
                         metrics.elidedText(member.name, Qt.ElideRight, width))
        painter.restore()


class AudiencePopup(AnchoredPopup):
    prefer_below = True

    def __init__(self, host):
        super().__init__(host)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
        self.setAccessibleName('直播间观众')
        self._epoch = 0
        self._requests = {}
        self._boards = {}
        self._errors = {}
        body = QVBoxLayout(self)
        body.setContentsMargins(9, 6, 9, 8)
        body.setSpacing(4)
        header = QHBoxLayout()
        header.setSpacing(3)
        self.tabs = ContentTabs([('online', '在线'), ('guard', '大航海')], item_padding=3)
        self.tabs.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.tabs.valueChanged.connect(self._render)
        header.addWidget(self.tabs, 1)
        self.refresh = RefreshButton(object_name='BarIcon')
        self.refresh.clicked.connect(lambda: self.reload(True))
        close = TileButton('×')
        close.setObjectName('BarIcon')
        close.setAccessibleName('关闭观众列表')
        close.setToolTip('关闭')
        close.setCursor(Qt.PointingHandCursor)
        close.clicked.connect(self.hide)
        for button in (self.refresh, close):
            button.setFixedSize(26, 26)
            button.setStyleSheet('QPushButton#BarIcon {background:transparent; border:0; '
                                 'min-width:0; min-height:0; font-size:18px;}'
                                 'QPushButton#BarIcon:hover {background:rgba(128,128,128,0.22); border-radius:6px;}')
            header.addWidget(button)
        body.addLayout(header)
        self.view = QListWidget(self)
        self.view.setSelectionMode(QListWidget.NoSelection)
        self.view.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.view.setStyleSheet('QListWidget {background: transparent; border: none; padding: 0;}'
                                'QScrollBar:vertical {width:4px;}'
                                'QScrollBar::handle:vertical {border-radius:2px; min-height:20px;}')
        self.view.setUniformItemSizes(True)
        self.view.setMinimumHeight(0)
        self.view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.delegate = _MemberRow(self.view)
        self.view.setItemDelegate(self.delegate)
        body.addWidget(self.view, 1)
        self.note = HintLabel()
        self.note.setTextFormat(Qt.PlainText)
        self.note.setAlignment(Qt.AlignCenter)
        body.addWidget(self.note)
        self.view.hide()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setOpacity(.90 if theme.is_light() else .84)
            paint_playback_popup(self, painter, QRectF(self.rect()).adjusted(.5, .5, -.5, -.5),
                                 theme.RADIUS_MD)

    def open_at(self, anchor, room):
        room_id = str(room.get('room_id') or '')
        if (room.get('platform', 'bilibili') != 'bilibili' or not room_id.isdecimal()
                or not int(room_id)):
            self.hide()
            return
        self._room_id = room_id
        self._uid = room.get('uid')
        self._hint = str(room.get('online') or '')
        self.setAccessibleName('直播间观众 · ' + str(room.get('uname') or room_id))
        self._anchor = anchor
        self.tabs.blockSignals(True)
        self.tabs.setValue('online')
        self.tabs.blockSignals(False)
        self.reload()
        super().open_at(anchor)

    def _cancel(self):
        self._epoch += 1
        for worker in self._requests.values():
            worker.cancel()
        self._requests.clear()
        self.delegate.clear()

    def hideEvent(self, event):
        self._cancel()
        super().hideEvent(event)

    def reload(self, force=False):
        self._cancel()
        self._boards.clear()
        self._errors.clear()
        self._revision = bili._LOGIN_REVISION
        self._force = force
        self._render()
        self.refresh.setEnabled(False)
        cached = bili_room_cache.room_base.get(self._room_id)
        if not self._uid and cached:
            self._uid = cached[0]
        if self._uid:
            self._load_boards()
        else:
            self._start('room', partial(bili._resolve_room_identity, self._room_id))

    def _start(self, key, operation):
        request = Request((self._epoch, key), lambda cookies: operation(),
                          cookies={}, account_generation=self._revision)
        request.completed.connect(self._received)
        request.failed.connect(self._failed)
        self._requests[key] = request
        start_worker(request)

    def _load_boards(self):
        for board in self.tabs.buttons:
            self._start(board, partial(load_board, board, self._room_id, self._uid, self._force))

    def _failed(self, context, error):
        self._received(context, None)

    def _received(self, context, result):
        epoch, key = context
        if epoch != self._epoch:
            return
        if self._revision != bili._LOGIN_REVISION or not self._event_targets_alive():
            self.hide()
            return
        self._requests.pop(key, None)
        if key == 'room':
            if result and result[1]:
                self._room_id, self._uid = result
                self._load_boards()
                return
            self._errors.update(dict.fromkeys(self.tabs.buttons, '无法获取房间信息'))
        elif result is None:
            self._errors[key] = '高能榜获取失败' if key == 'online' else '大航海获取失败'
        else:
            self._boards[key] = result
        if key in ('room', self.tabs.value()):
            self._render()
        else:
            self._update_labels()

    def _update_labels(self):
        for key, label in (('online', '在线观众'), ('guard', '大航海')):
            total = self._boards[key][0] if key in self._boards else self._hint if key == 'online' else ''
            text = f'{label} {total}'.strip()
            button = self.tabs.buttons[key]
            count = f'{int(total) / 10000:.1f}万' if str(total).isdecimal() and int(total) >= 10000 else total
            caption = '在线' if key == 'online' else label
            button.setText(f'{caption} {count}'.strip())
            button.setToolTip(text)
            button.setAccessibleName(text)
        self.refresh.setEnabled(not self._requests)

    def _render(self):
        self._update_labels()
        key = self.tabs.value()
        self.view.clear()
        action = '重试' if key in self._errors else '刷新'
        self.refresh.setToolTip(action)
        self.refresh.setAccessibleName(action)
        height = max(32, self.view.fontMetrics().height() + 8)
        if key in self._boards:
            total, rows = self._boards[key]
            for row in rows:
                item = QListWidgetItem()
                item.setData(Qt.UserRole, row)
                item.setText(f'{row.rank}  {row.name}  {row.identity}  {row.value}')
                item.setData(Qt.AccessibleTextRole, item.text())
                item.setToolTip(f'<qt>{escape(item.text())}</qt>')
                item.setSizeHint(QSize(1, height))
                self.view.addItem(item)
            if key == 'online':
                text = f'高能榜 · 显示前 {len(rows)} 位' if rows else '当前暂无高能榜记录'
            else:
                text = f'共 {total} 位大航海 · 显示前 {len(rows)} 位' if rows else '当前暂无大航海'
        elif key in self._errors:
            text = self._errors[key] + '，请点击重试'
        else:
            text = '正在读取高能榜…' if key == 'online' else '正在读取大航海…'
        self.note.setText(text)
        self.view.setVisible(self.view.count() > 0)
        self.layout().activate()
        screen = self._anchor.screen().availableGeometry()
        desired = self.layout().minimumSize().height() + min(5, self.view.count()) * height
        self.resize(min(312, screen.width()), min(screen.height(), desired))
        if self.isVisible():
            self.place_at(self._anchor)
