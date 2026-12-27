"""Local list, navigation popover and collection studies."""
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QButtonGroup, QVBoxLayout, QWidget

from ddm import theme
from .bewly_inputs import fill
from .bewly_media import landscape, picture
from .bewly_motion import BLUE, blend, foreground, secondary, tertiary, timing, ui_font
from .bewly_parts import Item, Surface, fit_scroll, icon, label, popover_link
from .bewly_search import HOT, Result


class TopPopover(QWidget):
    """Reserve space for the two outside shadows of a navigation popover."""
    def __init__(self, width, height, radius=0, color=None):
        super().__init__()
        self.radius = radius
        self.setFixedSize(width+32, height+48)
        self.sheet = Surface(width, height, radius, color, parent=self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 24, 16, 24)
        layout.addWidget(self.sheet)

    def paintEvent(self, event):
        box = QRectF(self.sheet.geometry())
        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        outside.addRoundedRect(box, self.radius, self.radius)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setClipPath(outside)
            p.setPen(Qt.NoPen)
            for dy, blur, inset, alpha in ((20, 25, 5, 31), (8, 10, 6, 20 if theme.is_light() else 26)):
                # Sample across the blur, with more of the ink close to its edge.
                for i, weight in enumerate((1, 2, 3, 4, 5, 4, 3, 2, 1)):
                    d = (i-4)*blur/4-inset
                    p.setBrush(QColor(0, 0, 0, round(alpha*weight/25)))
                    radius = max(0, self.radius+d)
                    p.drawRoundedRect(box.translated(0, dy).adjusted(-d, -d, d, d), radius, radius)


def notifications():
    panel = TopPopover(270, 213)
    messages = (('回复我的', 'reply-2', 3), ('提到我的', 'mention-circle', 1), ('收到的赞', 'like', 9),
                ('系统消息', 'chat-line', 2), ('我的消息', 'chat-round', 6))
    for i, (title, symbol, count) in enumerate(messages):
        row = Item(panel.sheet, title, (9, 9+round(39.75*i), 252, 36),
                   symbol=f'solar:{symbol}-bold-duotone', inset=19)
        row.icon_size, row.icon_gap, row.icon_ink = 18, 25, secondary()
        row.highlight = fill(2)
        row.hover.setEasingCurve(timing('material'))
        badge = label(row, str(count), (206, 10, 16, 16), 11, 'white', align=Qt.AlignCenter)
        badge.setStyleSheet('background:#00a1d6;color:white;font-size:11px;border-radius:8px;')
        row.clicked.connect(badge.hide)
    return panel


class Channel(Item):
    icons = {'游戏中心': ('game-2', '#69b1dd'), '漫展和周边': ('store', '#e4c081'),
             '漫画': ('cat', '#ffc1cc'), '游戏赛事': ('sword', '#c8d3df')}

    def __init__(self, parent, title, column, index):
        rect = (9+round(column*163.75), 9+round(41.75*index), 160, 38)
        super().__init__(parent, title, rect, ms=300, size=13, inset=59 if column == 4 else 52)
        self.other = column == 4
        self.right_inset = 12
        self.highlight = QColor(131, 131, 145, 51)
        self.hover.setEasingCurve(timing('ease'))

    def paintEvent(self, event):
        super().paintEvent(event)
        title = self.text()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if self.other:
                p.setPen(QPen(QColor(131, 131, 145, 41), 1))
                p.setBrush(QColor('#fff' if theme.is_light() else '#2f3237'))
                p.drawEllipse(QPointF(31.4, 19), 16, 16)
            if title in self.icons:
                key, ink = self.icons[title]
                icon(p, f'mingcute:{key}-fill', 31.4, 19, 19.7, ink)
            else:
                icon(p, 'channels:'+title, 31.4 if self.other else 28.1, 19,
                     20.5 if self.other else 26.25, foreground())


def channels():
    panel = TopPopover(833, 432, 0, 'rgba(237,237,246,173)' if theme.is_light() else None)
    columns = ('番剧 电影 国创 电视剧 综艺 纪录片 动画 游戏 鬼畜 音乐',
               '舞蹈 影视 娱乐 知识 科技数码 资讯 美食 小剧场 汽车 时尚美妆',
               '体育运动 动物圈 VLOG 绘画 AI 家居 户外 健身 手工 旅游',
               '三农 亲子 健康 情感 生活 生活记录 公益',
               '专栏 直播 活动 课堂 社区中心 新歌热榜 游戏中心 漫展和周边 漫画 游戏赛事')
    for i, column in enumerate(columns):
        for j, title in enumerate(column.split()):
            Channel(panel.sheet, title, i, j)
    return panel


class AccountStat(Item):
    """The count and its caption share a colour transition on a clear surface."""
    def __init__(self, parent, x, name, count):
        super().__init__(parent, '', (x, 137, 74, 53))
        self.setAccessibleName(name)
        self.count = count
        self.highlight = QColor(Qt.transparent)
        self.hover.setEasingCurve(timing('material'))

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            hot = self.hover.currentValue()
            p.setFont(ui_font(19, QFont.DemiBold))
            p.setPen(blend(foreground(), BLUE, hot))
            p.drawText(QRectF(0, 4, 74, 26.25), Qt.AlignCenter, self.count)
            p.setFont(ui_font(11, QFont.DemiBold))
            p.setPen(blend(secondary(), BLUE, hot))
            p.drawText(QRectF(0, 33.75, 74, 15), Qt.AlignCenter, self.accessibleName())


def account():
    panel = TopPopover(300, 620, 16)
    panel.setMinimumHeight(188)
    panel.setProperty('fitGalleryHeight', True)
    body = QWidget()
    body.setFixedSize(282, 620)
    panel.scroll = fit_scroll(panel.sheet, body)
    label(body, '云间漫游', (23, 23, 244, 26), 19, weight=QFont.Medium)
    for title, x, w in (('硬币：36', 8, 77), ('B币：8', 89, 66)):
        row = Item(body, title, (x, 60, w, 22), size=11, centered=True, inset=0)
        row.ink = secondary()
        row.hover.setEasingCurve(timing('ease'))
    growth = Item(body, '', (8, 83, 267, 46), radius=16)
    growth.setAccessibleName('成长进度')
    growth.hover.setEasingCurve(timing('ease'))
    for x, text, color in ((9, 'LV5', '#ff7219'), (236, 'LV6', '#c9ccd0')):
        badge = label(growth, text, (x, 11, 23, 11), 10, 'white', QFont.Bold, Qt.AlignCenter)
        badge.setStyleSheet(f'background:{color};font-size:10px;color:white;border-radius:1px;')
    for width, color in ((187, 'rgba(131,131,145,77)'), (164, '#f59e0b')):
        bar = Surface(width, 2, 1, color, False, growth)
        bar.move(40, 15)
        bar.setAttribute(Qt.WA_TransparentForMouseEvents)
    label(growth, '当前成长 7000，升级到 LV 6 还需要 1000', (8, 23, 252, 15), 11, tertiary())
    for j, (name, count) in enumerate((('关注', '32'), ('粉丝', '106'), ('动态', '28'))):
        AccountStat(body, 23+round(j*81.5), name, count)
    for x in (101, 182):
        Surface(1, 36, 0, 'rgba(131,131,145,41)', False, body).move(x, 146)
    for y in (133, 197, 289):
        Surface(267, 1, 0, 'rgba(131,131,145,41)', False, body).move(8, y)
    items = (('投稿管理', 'video-library'), ('账号设置', 'user-circle'), ('Bilibili 大会员', 'accessibility'),
             ('大会员福利领取', 'accessibility'), ('B币钱包', 'wallet-money'), ('订单中心', 'clipboard-list'),
             ('我的工房', 'garage'), ('直播中心', 'videocamera-record'), ('我的课程', 'notebook-bookmark'),
             ('退出登录', 'logout-2'))
    for i, (title, key) in enumerate(items):
        y = round(206+39.75*i+(12.25 if i >= 2 else 0))
        row = Item(body, title, (8, y, 267, 36), symbol=f'solar:{key}-bold-duotone', inset=15, ms=300,
                   value='mingcute:arrow-right-line' if i < 9 else '')
        row.icon_size, row.icon_gap = 18, 18+11.25
        row.hover.setEasingCurve(timing('ease'))
        if i == 9:
            row.ink = '#e5484d'
        row.icon_ink = secondary() if i < 9 else row.ink
    return panel


class FavoriteCard(Item):
    def __init__(self, parent, y, title, cover):
        super().__init__(parent, '', (141, y, 297, 82), radius=16)
        self.setAccessibleName(title)
        self.cover = cover
        self.highlight = fill(2)
        self.hover.setEasingCurve(timing('material'))
        label(self, title, (143, 7, 147, 20), 14)
        popover_link(self, '云间漫游', (143, 34, 52, 18), author=True)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            picture(p, QRectF(7.5, 7, 120, 67.5), self.cover, 8)
            p.setRenderHint(QPainter.Antialiasing)
            pill = QRectF(79.6, 48.25, 44.1, 22.5)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 153))
            p.drawRoundedRect(pill, 11.25, 11.25)
            p.setFont(ui_font(11))
            p.setPen(Qt.white)
            p.drawText(pill, Qt.AlignCenter, '12:45')


class Favorites(TopPopover):
    def __init__(self):
        super().__init__(450, 500, 0)
        self.title = label(self.sheet, '默认收藏夹', (24, 20, 256, 21), weight=QFont.DemiBold)
        self.group = QButtonGroup(self)
        for i, name in enumerate(('默认收藏夹', '旅行', '音乐')):
            row = Item(self.sheet, name, (8, 67+round(i*39.75), 125, 36), ms=0, checkable=True, inset=15)
            row.checked_bg = QColor(BLUE)
            row.highlight = fill(2)
            row.active_ink = 'white'
            row.checked_weight = QFont.Normal
            self.group.addButton(row, i)
        self.group.button(0).setChecked(True)
        self.group.buttonClicked.connect(lambda row: self.title.setText(row.text()))
        cover = landscape(640, 360)
        self.items = [FavoriteCard(self.sheet, 60+90*i, title, cover)
                      for i, title in enumerate(('日落之前', '穿越山脊', '傍晚的歌'))]
        popover_link(self.sheet, '播放全部', (307, 21, 54, 19))
        popover_link(self.sheet, '查看更多', (374, 21, 54, 19))


class Trending(Surface):
    def __init__(self):
        super().__init__(350, 422, border=False)
        self.outline = None
        label(self, '热搜', (42, 16, 100, 21), weight=QFont.DemiBold)
        for i, name in enumerate(HOT):
            row = Result(name, 'hot', i)
            row.setParent(self)
            row.setFixedSize(318, 32)
            row.move(16, 50+i*36)
            row.setFocusPolicy(Qt.StrongFocus)
            row.installEventFilter(self)
            row.setProperty('compact', True)
            if row.hover.duration():
                row.hover.setDuration(150)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.FocusIn, QEvent.FocusOut, QEvent.MouseButtonPress):
            keyboard = event.type() == QEvent.FocusIn and event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
            self.outline = obj.geometry().adjusted(-3, -3, 3, 3) if keyboard else None
            self.update()
        return super().eventFilter(obj, event)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            icon(p, 'tabler:flame', 25, 27, 18, foreground())
            if self.outline:
                p.setPen(QPen(QColor(BLUE), 2))
                p.drawRoundedRect(self.outline, 11, 11)


def listing(n):
    return {47: notifications, 54: channels, 55: account, 56: Favorites, 59: Trending}[n]()
