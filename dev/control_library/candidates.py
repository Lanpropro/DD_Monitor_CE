"""Local project design candidates. The reference samples keep their own state and styling."""
from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QVBoxLayout,
                               QWidget)

from ddm import theme
from ddm.danmaku_widgets import DanmakuBottomButton
from ddm.follow_import_ui import FollowImportDelegate, FollowImportItem, FollowImportList
from ddm.sidebar_item import NavItem
from ddm.sidebar_navigation import PATHS
from ddm.ui import ActionButton
from ddm.widget_support import NAV_ITEM_HEIGHT
from .bewly_media import Viewfinder, landscape, picture


def eye_icon(shown):
    color = theme.qcolor(theme.ACCENT if shown else theme.TEXT3).name()
    path = PATHS['eye'] + ('' if shown else '<path d="M3 3l18 18"/>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="{color}" stroke-width="2" stroke-linecap="round">{path}</svg>')
    image = QPixmap(48, 48)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        QSvgRenderer(svg.encode()).render(painter)
    return QIcon(image)


class VisibilityTags(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        self.card = NavItem(dict(room_id='10001', uname='小岚', title='山间日落', live=True),
                            0, banner_files={})
        self.card.setFixedWidth(theme.SIDEBAR_WIDTH - 24)
        self.card.setAttribute(Qt.WA_TransparentForMouseEvents)
        # Reuse the native text rules that respond to roomBackdrop in both themes.
        self.card.name_label.setProperty('cardMode', False)
        self.card.sub.setProperty('cardMode', False)
        self.card.thumb.setStyleSheet(f'#NavThumb {{background:{theme.CONTENT};border-radius:6px;}}')
        self.cover = landscape(640, 360)
        self.card.thumb.set_face(landscape(96, 96))
        layout.addWidget(self.card, 0, Qt.AlignHCenter)
        row = QHBoxLayout()
        row.setSpacing(8)
        layout.addLayout(row)
        self.tags = []
        for title, checked in (('背景图', True), ('平台图标', False), ('开播时长', True)):
            tag = ActionButton(title)
            tag.setCheckable(True)
            tag.setChecked(checked)
            tag.setIconSize(QSize(16, 16))
            tag.toggled.connect(self.sync_card)
            self.tags.append(tag)
            row.addWidget(tag)
        self.sync_card()

    def sync_card(self):
        for tag in self.tags:
            tag.setIcon(eye_icon(tag.isChecked()))
            tag.setAccessibleDescription('显示' if tag.isChecked() else '隐藏')
        background, platform, duration = (tag.isChecked() for tag in self.tags)
        self.card.platform_badge.setProperty('showPlatform', platform)
        self.card.badge.setText('直播中 · 12:36' if duration else '直播中')
        thumb = self.card.thumb
        if background:
            thumb.set_cover(self.cover)
        else:
            # set_cover ignores null pixmaps. Clear only the local fixture.
            thumb._cover_source = None
            thumb._render_cover()
        thumb._layout_overlay()


class FollowPages(QWidget):
    """Keep the selection by room ID while paging through local rows."""
    def __init__(self):
        super().__init__()
        self.setFixedWidth(382)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(6)
        self.summary = QLabel()
        self.summary.setObjectName('SettingsHint')
        layout.addWidget(self.summary)
        self.rooms = FollowImportList()
        self.rooms.setObjectName('FollowList')
        self.rooms.setMouseTracking(True)
        self.rooms.setItemDelegate(FollowImportDelegate(set(), self.rooms))
        self.rooms.setFixedHeight(2 * (self.rooms.row_height() + 8) + 12)
        self.rooms.itemChanged.connect(self.select_room)
        layout.addWidget(self.rooms)
        row = QHBoxLayout()
        row.setAlignment(Qt.AlignCenter)
        row.setSpacing(5)
        layout.addLayout(row)
        self.buttons = []
        for _ in range(9):
            button = ActionButton()
            button.setFixedSize(34, 34)
            button.setObjectName('PickerTab')
            button.setAutoExclusive(True)
            button.setStyleSheet(f'#PickerTab {{padding:0;border-radius:{theme.RADIUS_MD}px;}}'
                                  f'#PickerTab:checked {{background:{theme.ACCENT_SOFT};color:{theme.ACCENT};}}'
                                  f'#PickerTab:disabled {{color:{theme.TEXT3};background:transparent;border:0;}}')
            button.clicked.connect(lambda checked, b=button: self.load(b.property('page')))
            self.buttons.append(button)
            row.addWidget(button)
        self.finish = QTimer(self, singleShot=True, interval=550)
        self.finish.timeout.connect(self.populate)
        self.selected = set()
        self.current = 1
        self.populate()

    def select_room(self, item):
        key = item.data(Qt.UserRole + 1)
        if item.checkState() == Qt.Checked:
            self.selected.add(key)
        else:
            self.selected.discard(key)
        self.update_summary()

    def update_summary(self):
        self.summary.setText(f'第 {self.current} / 24 页     ·     已选 {len(self.selected)} 个直播间')

    def load(self, page):
        if page == self.current or self.finish.isActive():
            return
        self.current = page
        self.summary.setText(f'正在加载第 {page} 页…')
        self.rooms.setEnabled(False)
        for button in self.buttons:
            button.setEnabled(False)
        self.finish.start()

    def populate(self):
        self.rooms.clear()
        n = self.current
        for i, title in enumerate(('小岚', '海风')):
            number = (n - 1) * 2 + i + 1
            room = dict(room_id=str(10000 + number), uname=f'{title}的直播间 {number:02}', live=i == 0)
            item = FollowImportItem(room['uname'])
            item.setData(Qt.UserRole, room)
            item.setData(Qt.UserRole + 1, room['room_id'])
            item.setData(Qt.UserRole + 3, i)
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if room['room_id'] in self.selected else Qt.Unchecked)
            self.rooms.addItem(item)
        self.rooms.setEnabled(True)
        self.update_summary()
        middle = [2, 3, 4, 5, 0] if n <= 4 else [0, 20, 21, 22, 23] if n >= 21 else [0, n-1, n, n+1, 0]
        for i, (button, page) in enumerate(zip(self.buttons, [n-1, 1, *middle, 24, n+1])):
            arrow = i in (0, 8)
            button.setText('‹' if i == 0 else '›' if i == 8 else str(page) if page else '…')
            button.setAccessibleName('上一页' if i == 0 else '下一页' if i == 8 else
                                     f'第 {page} 页' if page else '省略页码')
            button.setProperty('page', page)
            button.setCheckable(not arrow and bool(page))
            button.setChecked(not arrow and page == n)
            button.setEnabled(1 <= page <= 24)
            button.setCursor(Qt.PointingHandCursor if button.isEnabled() else Qt.ArrowCursor)


class CardSkeleton(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(theme.SIDEBAR_WIDTH - 24, NAV_ITEM_HEIGHT)
        self.setProperty('displayOnly', True)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(theme.qcolor(theme.CONTENT))
            rect = QRectF(self.rect()).adjusted(8, 6, -10, -6)
            painter.drawRoundedRect(rect, theme.RADIUS_LG, theme.RADIUS_LG)
            painter.translate(rect.topLeft())
            painter.setBrush(theme.qcolor(theme.BORDER))
            painter.drawEllipse(QRectF(8, 10, 32, 32))
            painter.drawRoundedRect(QRectF(48, 11, 78, 12), 5, 5)
            painter.drawRoundedRect(QRectF(48, 33, rect.width()-68, 9), 4, 4)
            painter.drawRoundedRect(QRectF(rect.width()-62, rect.height()-24, 54, 17), 6, 6)


class ReadingMarks(QWidget):
    def __init__(self):
        super().__init__()
        self.setProperty('displayOnly', True)
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        for status, title in (('已查看', '关于版本更新的说明'), ('已浏览', '直播预览功能调整'),
                              ('', '近期服务维护安排')):
            row = QHBoxLayout()
            row.setSpacing(8)
            if status:
                badge = QLabel(status)
                strong = status == '已查看'
                color = theme.ACCENT if strong else theme.TEXT3
                fill = theme.ACCENT_SOFT if strong else theme.CONTENT
                badge.setStyleSheet(f'color:{color};background:{fill};font-size:{theme.FONT_CAPTION}px;'
                                    'padding:2px 7px;border-radius:5px;')
                row.addWidget(badge)
            row.addWidget(QLabel(title))
            row.addStretch()
            layout.addLayout(row)


class NewMessages(QWidget):
    """The floating action stays outside the layout of the sample messages."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(324, 216)
        self.messages = QListWidget(self)
        self.messages.setGeometry(self.rect())
        self.messages.setSelectionMode(QListWidget.NoSelection)
        self.messages.setVerticalScrollMode(QListWidget.ScrollPerItem)
        self.messages.setStyleSheet(f'QListWidget {{background:{theme.SIDEBAR};border:0;'
                                    f'border-radius:{theme.RADIUS_LG}px;padding:6px;}}')
        lines = ('晚霞开始了', '刚好赶上', '今天的云真好看', '山顶有点风', '太阳出来了', '想再看一次',
                 '是云海吗', '这边也看到了', '光线变了', '好漂亮', '还有几分钟', '快看山顶',
                 '太阳下山啦', '那边有只鸟', '拍到了', '天边变紫了', '明天见', '晚安')
        for i, text in enumerate(lines):
            item = QListWidgetItem(f'  18:{30+i:02}     {text}', self.messages)
            item.setSizeHint(QSize(260, 34))
        self.jump = ActionButton(parent=self)
        self.jump.setFixedSize(134, 36)
        self.jump.setObjectName('PickerTab')
        self.arrow = DanmakuBottomButton(self.jump)
        self.arrow.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.arrow.setFocusPolicy(Qt.NoFocus)
        self.arrow.setProperty('customControlSurface', True)
        self.arrow.move(96, 2)
        self.finish = QTimer(self, singleShot=True, interval=550)
        self.finish.timeout.connect(self.latest)
        self.previous = 0
        self.jump.clicked.connect(self.toggle_position)
        self.messages.verticalScrollBar().valueChanged.connect(self.sync)
        self.messages.verticalScrollBar().rangeChanged.connect(self.sync)
        self.sync()

    def sync(self):
        bar = self.messages.verticalScrollBar()
        remaining = bar.maximum() - bar.value()
        busy = self.finish.isActive()
        self.jump.move(self.width()-self.jump.width()-22, self.height()-46 if remaining else 10)
        self.arrow.setVisible(bool(remaining) and not busy)
        self.jump.setStyleSheet(f'#PickerTab {{background:{theme.ELEVATED};border-radius:18px;'
                                f'padding-right:{34 if remaining and not busy else 14}px;}}'
                                f'#PickerTab:hover {{background:{theme.CONTENT_HOVER};}}'
                                f'#PickerTab:pressed {{background:{theme.CONTENT};}}')
        self.jump.setText('正在加载…' if busy else f'{remaining} 条新弹幕' if remaining else '↑  返回上次位置')
        self.jump.setEnabled(not busy)

    def toggle_position(self):
        bar = self.messages.verticalScrollBar()
        if bar.value() == bar.maximum():
            bar.setValue(self.previous)
        else:
            self.previous = bar.value()
            self.finish.start()
            self.sync()

    def latest(self):
        self.messages.scrollToBottom()
        self.sync()


class VerticalCrop(Viewfinder):
    """Use the original drag and keyboard mapping with a compact player preview."""
    def __init__(self):
        super().__init__()
        self.setMinimumSize(208, 248)
        self.setMaximumSize(362, 248)
        self.setProperty('fitGalleryHeight', True)
        self.value = QLabel(self, alignment=Qt.AlignCenter)
        self.center = ActionButton('居中', self)
        self.center.setObjectName('PickerTab')
        self.center.setStyleSheet(f'#PickerTab:disabled {{color:{theme.TEXT3};}}')
        self.center.clicked.connect(lambda: self.change(50))
        self.change(50)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.frame.moveTo(self.width()-98, 36)
        self.value.setGeometry(self.width()-102, 2, 98, 26)
        self.center.setGeometry(self.width()-92, 208, 78, 36)

    def change(self, value):
        super().change(value)
        self.value.setText(f'取景 {self.position}%')
        self.center.setEnabled(self.position != 50)

    def paintEvent(self, event):
        offset = 280 * self.position / 100
        with QPainter(self) as painter:
            painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            side = self.width()-114
            area = QRectF(0, (self.height()-side)/2, side, side)
            path = QPainterPath()
            path.addRoundedRect(area, theme.RADIUS_LG, theme.RADIUS_LG)
            painter.save()
            painter.setClipPath(path)
            painter.drawPixmap(area, self.image, QRectF(0, offset, 360, 360))
            painter.restore()
            picture(painter, self.frame, self.image, theme.RADIUS_MD)
            window = QRectF(self.frame.x(), self.frame.y()+offset/4, 90, 90)
            mask = QPainterPath()
            mask.addRoundedRect(self.frame, theme.RADIUS_MD, theme.RADIUS_MD)
            hole = QPainterPath()
            hole.addRect(window)
            painter.fillPath(mask.subtracted(hole), QColor(0, 0, 0, 130))
            painter.setPen(QPen(theme.qcolor(theme.ACCENT), 2))
            painter.drawRoundedRect(window.adjusted(1, 1, -1, -1), 6, 6)
            if self.hasFocus():
                painter.setPen(QPen(theme.qcolor(theme.ACCENT), 1, Qt.DotLine))
                painter.drawRoundedRect(self.frame.adjusted(-3, -3, 3, 3), 9, 9)


def build_candidate(key):
    return {
        'candidate-tag': VisibilityTags, 'candidate-pages': FollowPages,
        'candidate-skeleton': CardSkeleton, 'candidate-watched': ReadingMarks,
        'candidate-new': NewMessages, 'candidate-crop': VerticalCrop,
    }[key]()
