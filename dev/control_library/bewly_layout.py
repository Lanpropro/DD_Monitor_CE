"""Clickable layout targets and local video-card visibility switches."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget
from ddm import theme
from .bewly_icons import ThemeSymbol
from .bewly_inputs import fill
from .bewly_motion import Action, BLUE, blend, foreground, secondary, tertiary, timing, ui_font
from .bewly_parts import Item, Surface, icon, label


class Tag(Action):
    def __init__(self, parent, title, symbol, x, y):
        super().__init__(title, kind='tag', ms=180)
        self.setParent(parent)
        self.setFixedSize(round(45.6+13*len(title)), 34)
        self.move(round(x), y)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.symbol = symbol
        self.hover.setEasingCurve(timing('ease'))
        self.choice.setEasingCurve(timing('ease'))
        self.setChecked(title != '记录并显示已观看')
        if self.isChecked():
            self.choice.setCurrentTime(self.choice.duration())

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            hot, on = self.hover.currentValue(), self.choice.currentValue()
            inactive = blend(fill(), fill(2), hot)
            active = QColor(0, 161, 214, round(37+9*hot))
            p.setBrush(blend(inactive, active, on))
            edge = blend(QColor(128, 128, 146, 28), QColor(0, 161, 214, round(77+178*hot)), on)
            p.setPen(QPen(QColor(BLUE) if self.hasFocus() else edge, 1))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 16.5, 16.5)
            ink = blend(blend(tertiary(), secondary(), hot), BLUE, on)
            icon(p, 'mingcute:'+self.symbol+'-line', 20.5, 17, 16, ink)
            p.setFont(ui_font(13, QFont.DemiBold))
            p.setPen(ink)
            p.drawText(QRectF(33, 0, self.width()-38, 34), Qt.AlignVCenter, self.text())


class CardEditor(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(500, 291)
        self.tags = []
        rows = (('数据', (('显示播放量', 'play-circle'), ('显示弹幕数', 'danmaku'),
                         ('显示点赞数', 'thumb-up-2'), ('显示视频时长', 'time'))),
                ('标签', (('显示发布时间', 'calendar-time-add'), ('显示视频分区', 'classify-2'),
                         ('显示推荐理由与搜索标签', 'tag'), ('显示插件计算标签', 'sparkles'))),
                ('其它', (('显示用户头像', 'user-4'), ('显示用户昵称', 'edit-3'),
                         ('记录并显示已观看', 'eye-2'), ('显示稍后再看按钮', 'carplay'), ('显示更多菜单按钮', 'more-2'))))
        for i, (title, tags) in enumerate(rows):
            y = 20+89*i
            label(self, title, (0, y+24, 56, 24))
            Surface(500, 1, 0, 'rgba(131,131,145,41)', False, self).move(0, y+80)
            x = 68
            for text, symbol in tags:
                w = 45.6+13*len(text)
                if x+w > self.width():
                    x = 68
                    y += 38
                self.tags.append(Tag(self, text, symbol, x, y))
                x += w+4


class Target(Action):
    def __init__(self, parent, rect, title, symbol):
        super().__init__(title, kind='target', ms=0)
        self.setParent(parent)
        self.setFixedSize(*rect[2:])
        self.move(*rect[:2])
        self.symbol = symbol
        self.sky = ThemeSymbol(self) if symbol == 'moon' else None
        self.setFocusPolicy(Qt.TabFocus)
        self.clicked.connect(lambda: parent.show_target(title))

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
            color = foreground()
            x, y = rect.center().x(), rect.center().y()
            p.setPen(Qt.NoPen)
            p.setBrush(fill())
            if self.symbol == 'search':
                p.drawRoundedRect(rect.adjusted(3, 3, -3, -3), 12, 12)
                x = rect.right()-26
            elif self.symbol in ('moon', 'general', 'pinwheel'):
                p.drawEllipse(rect.center(), 19, 19)
            if self.symbol in ('tv', 'tray'):
                color = BLUE
            if self.sky:
                self.sky.paint(p, QPointF(x, y), 20, color)
            elif self.symbol == 'general':
                icon(p, 'mingcute:settings-3-line', x, y, 20, color)
            elif self.symbol:
                icon(p, self.symbol, x, y, 24 if self.symbol == 'tv' else 19, color)
            active = max(float(self.hasFocus()), self.hover.currentValue())
            p.setBrush(QColor(0, 161, 214, round(26*active)))
            p.setPen(QPen(QColor(BLUE), 1))
            p.drawRoundedRect(rect, 8, 8)


class LayoutEditor(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(870, 526)
        self.editing = True
        self.slots = []
        targets = [((821, 192, 46, 46), '亮色模式' if theme.is_light() else '暗色模式', 'moon'), ((821, 240, 46, 46), '设置', 'general'),
                   ((13, 6, 52, 52), '首页', 'tv'), ((67, 12, 30, 40), '分区', ''),
                   ((98, 12, 40, 40), '固定顶栏', 'pinwheel'), ((144, 6, 212, 52), '搜索栏', 'search')]
        icons = (('动态', 'pinwheel'), ('收藏', 'star'), ('历史', 'clock'), ('稍后再看', 'watch'),
                 ('创作中心', '☼'), ('更多', '☰'), ('投稿', 'tray'), ('通知', 'notifications'),
                 ('用户面板', 'streamer_defaults'), ('刷新', 'refresh'))
        for x, (title, symbol) in zip((460, 498, 536, 574, 611, 649, 700, 738, 776, 813), icons):
            targets.append(((x, 6 if x == 776 else 12, 40, 52 if x == 776 else 40), title, symbol))
        for rect, title, symbol in targets:
            self.slots.append(Target(self, rect, title, symbol))
        self.login = Item(self, '登录', (369, 15, 86, 34), symbol='streamer_defaults', radius=17)
        self.login.normal = QColor(0, 161, 214, 26)
        self.login.ink = BLUE
        self.login.clicked.connect(lambda: self.show_target('用户面板'))
        self.done = Item(self, '', (824, 290, 40, 40), symbol='mingcute:check-line', inset=10, radius=20)
        self.done.setAccessibleName('完成')
        self.done.normal, self.done.highlight = fill(), fill(2)
        self.done.clicked.connect(self.finish)
        self.shortcuts = []
        for i, (title, width, symbol) in enumerate((('如何切换到 Bilibili 顶栏', 189, 'transfer-3'),
                                                   ('如何过滤不想看的推荐', 180, 'list-check-3'),
                                                   ('如何调整个性推荐来源', 180, 'settings-3'),
                                                   ('调整视频卡片列数', 154, 'layout-grid'))):
            row = Item(self, title, (16, 320+38*i, width, 34), size=13,
                       symbol=f'mingcute:{symbol}-line', inset=12)
            row.icon_size = 16
            row.icon_gap = 27
            row.normal = QColor('#eeeef6' if theme.is_light() else '#35383d')
            row.clicked.connect(lambda _, name=title: self.show_target(name))
            self.shortcuts.append(row)
        self.hint = label(self, '  ↖  点击你想要调整的元素', (16, 476, 180, 34), 13)
        self.hint.setStyleSheet(self.hint.styleSheet()+f'background:{row.normal.name()};border-radius:8px;')

    def show_target(self, name):
        self.hint.setText('  ↖  '+name)
        self.hint.setFixedWidth(max(180, self.hint.fontMetrics().horizontalAdvance(self.hint.text())+22))

    def finish(self):
        self.editing = not self.editing
        for item in self.slots+self.shortcuts+[self.login]:
            item.setVisible(self.editing)
        self.show_target('点击你想要调整的元素' if self.editing else '再次点击进入布局编辑')
        self.done.symbol = 'mingcute:check-line' if self.editing else 'mingcute:edit-line'
        self.done.setAccessibleName('完成' if self.editing else '编辑布局')
        self.update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.editing:
            self.finish()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor('#fefefe' if theme.is_light() else '#1d2023'))
            if self.editing:
                p.fillRect(0, 0, 870, 64, QColor('#f8f9fa' if theme.is_light() else '#1f272b'))
                p.setPen(QPen(QColor(BLUE), 1))
                p.drawRect(0, 0, 869, 63)
