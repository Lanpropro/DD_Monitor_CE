"""Original-sized navigation, settings rows and selection previews."""
from math import pi, sin

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QButtonGroup, QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QWidget

from ddm import theme
from ddm.settings_material import segment_motion_enabled
from .bewly_buttons import Tool
from .bewly_inputs import fill
from .bewly_media import landscape
from .bewly_motion import Action, BLUE, blend, foreground, move, secondary, tertiary, tween, ui_font
from .bewly_parts import HorizontalStrip, Item, Surface, fit_scroll, icon, label, popover_link
from .bewly_surfaces import Switch


class HistoryTab(Action):
    def __init__(self, parent, title, x):
        # HistoryPop transitions the ::after background, not the label color.
        super().__init__(title, kind='tab', ms=0)
        self.setCheckable(True)
        self.setParent(parent)
        self.setFixedSize(43, 30)
        self.setFocusPolicy(Qt.TabFocus)
        self.move(x, 14)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if self.isChecked():
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 161, 214, 102))
                p.drawRect(QRectF(9.5, 14.5, 24, 12))
            p.setPen(QColor(foreground() if self.isChecked() else secondary()))
            p.setFont(ui_font(15, QFont.DemiBold))
            p.drawText(QRectF(self.rect()).translated(0, .75), Qt.AlignCenter, self.text())


def history():
    bar = Surface(380, 60, 0)
    bar.tabs = QButtonGroup(bar)
    for i, title in enumerate(('视频', '直播', '专栏')):
        b = HistoryTab(bar, title, 17+i*45)
        bar.tabs.addButton(b, i)
        b.setChecked(i == 0)
    popover_link(bar, '查看更多', (304, 21, 54, 19))
    return bar


class Indicator(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.slide = tween(self, 300, self.interpolate, 'linear', delay=16)
        self.end = QRectF()

    def go(self, button):
        target = QRectF(button.geometry())
        target.moveTopLeft(button.mapTo(self.parentWidget(), QPoint()).toPointF())
        if self.end == target:
            return
        self.slide.stop()
        self.start, self.end = QRectF(self.geometry()), target
        if self.parentWidget().isVisible() and segment_motion_enabled(self):
            self.slide.start()
        else:
            self.interpolate(1)

    def interpolate(self, t):
        start, end = self.start, self.end
        center = start.center()+(end.center()-start.center())*(t*(2-t))
        w = start.width()+(end.width()-start.width())*(t*(2-t))
        h = start.height()+(end.height()-start.height())*(t*(2-t))
        h += sin(pi*t)*min(abs(end.center().y()-start.center().y())*.22, max(w, h)*.5)
        rect = QRectF(0, 0, w, h)
        rect.moveCenter(center)
        self.setGeometry(rect.toRect())

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 161, 214, 51))
            p.drawRoundedRect(self.rect(), 8, 8)


class SidebarEntry(Action):
    def __init__(self, parent, title, name, child=False):
        super().__init__(title, kind='row', ms=200)
        self.setParent(parent)
        self.setCheckable(True)
        self.setFixedSize(197 if child else 213, 36 if child else 40)
        self.symbol, self.child = name, child
        self.current = False
        self.sliding = False
        self.setFocusPolicy(Qt.TabFocus)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            hot, on = self.hover.currentValue(), self.choice.currentValue()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 161, 214, round(26*hot*(1-on)+(0 if self.sliding else 51*on))))
            p.drawRoundedRect(self.rect(), 8, 8)
            if self.hasFocus():
                p.setPen(QPen(QColor(0, 161, 214, 102), 2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 7, 7)
            active = self.current or self.isChecked()
            ink = secondary() if self.symbol == 'question' else foreground()
            icon(p, 'mingcute:'+self.symbol+('-fill' if active else '-line'), 22, self.height()/2,
                 20, BLUE if active else ink)
            p.setFont(ui_font(15, QFont.DemiBold if self.current else QFont.Medium))
            p.setPen(QColor(ink))
            p.drawText(self.rect().adjusted(40 if self.child else 44, 0, -8, 0), Qt.AlignVCenter, self.text())


class SidebarToggle(Action):
    """The arrow collapses a clipped group. Clicking its title selects a page."""
    def __init__(self, parent, title):
        super().__init__('', kind='toggle', ms=200)
        self.setParent(parent)
        self.setFixedSize(32, 32)
        self.setAccessibleName('展开或收起'+title)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCheckable(True)
        self.group = QWidget(parent)
        self.opacity = QGraphicsOpacityEffect(self.group)
        self.group.setGraphicsEffect(self.opacity)
        self.opacity.setOpacity(1.)
        self.fade = tween(self, 150, self.opacity.setOpacity)
        self.fade.setStartValue(1.)
        self.setChecked(True)
        self.choice.setCurrentTime(self.choice.duration())
        self.toggled.connect(self.expand)

    def expand(self, opened):
        self.group.setEnabled(opened)
        self.group.setAttribute(Qt.WA_TransparentForMouseEvents, not opened)
        move(self.fade, opened)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            hot = self.hover.currentValue()
            p.setBrush(QColor(0, 161, 214, round(26*hot)))
            p.setPen(QPen(QColor(0, 161, 214, 102), 2) if self.hasFocus() else Qt.NoPen)
            p.drawRoundedRect(self.rect(), 8, 8)
            p.translate(16, 16)
            p.rotate(-90*(1-self.choice.currentValue()))
            icon(p, 'mingcute:down-line', 0, 0, 16, blend(secondary(), foreground(), hot))


class Sidebar(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(240, 630)
        self.body = QWidget()
        self.body.resize(229, 1264)
        self.scroll = fit_scroll(self, self.body, compact=True)
        label(self.body, 'BewlyCat', (64, 20, 154, 32), 24, weight=QFont.Bold)
        mark = Item(self.body, '', (19, 18, 40, 36), symbol='tv', inset=10)
        mark.setAccessibleName('BewlyCat')
        self.indicator = Indicator(self.body)
        self.indicator.hide()
        self.slide = self.indicator.slide
        self.entries = []
        self.toggles = {}
        self.lines = {s: Surface(189, 1, 0, 'rgba(131,131,145,41)', False, self.body)
                      for s in ('Bilibili', '快捷键', '数据与同步', '使用帮助')}
        for title, symbol, children in (
            ('通用', 'settings-3', ()),
            ('Bewly 页面', 'web', (('首页', 'home-5'), ('动态页', 'moment'), ('搜索页', 'search-2'))),
            ('Bewly 组件', 'tool', (('视频卡片', 'video-camera'), ('顶栏', 'layout-top'), ('Dock栏', 'navigation'),
                                  ('交互行为', 'cursor'))),
            ('Bilibili', 'sparkles-2', (('播放器', 'play-circle'), ('听视频', 'headphone'), ('音量均衡', 'volume'),
                                      ('视频环境光', 'light'), ('播放行为', 'list-check'), ('评论', 'comment'),
                                      ('动态增强', 'moment'), ('大会员', 'vip-1'), ('收藏夹整理', 'folder'),
                                      ('净化与兼容', 'shield'))),
            ('外观', 'paint-brush', ()), ('快捷键', 'keyboard', ()), ('数据与同步', 'save-2', ()),
            ('关于', 'information', ()), ('使用帮助', 'question', ()),
        ):
            head = SidebarEntry(self.body, title, symbol)
            subs = []
            self.entries.append((head, subs))
            if children:
                toggle = SidebarToggle(self.body, title)
                self.toggles[head] = toggle
                offset = 4
                for name, key in children:
                    if name in ('播放器', '评论'):
                        caption = '播放' if name == '播放器' else '站内功能'
                        label(toggle.group, caption, (28, offset+2, 180, 22), 13, tertiary(), QFont.DemiBold)
                        offset += 26
                    sub = SidebarEntry(toggle.group, name, key, child=True)
                    sub.move(16, offset)
                    subs.append(sub)
                    offset += 40
                toggle.full_height = offset
                toggle.page = subs[0]
                toggle.choice.valueChanged.connect(self.arrange)
                toggle.toggled.connect(self.highlight)
            for b in [head, *subs]:
                b.clicked.connect(lambda _, item=b: self.select(item))
        self.arrange()
        self.select(self.entries[0][0])
        self.selected.choice.setCurrentTime(self.selected.choice.duration())

    def arrange(self):
        y = 68
        for head, subs in self.entries:
            if head.text() in self.lines:
                self.lines[head.text()].move(24, y+4)
                y += 12
            head.move(12, y)
            if subs:
                toggle = self.toggles[head]
                toggle.move(189, y+4)
                height = round(toggle.full_height*toggle.choice.currentValue())
                toggle.group.setGeometry(12, y+40, 213, height)
                y += height
            y += 44
        self.body.setFixedHeight(y+8)

    def select(self, item):
        if item in self.toggles:
            toggle = self.toggles[item]
            toggle.setChecked(True)
            item = toggle.page
        self.selected = item
        self.highlight()

    def highlight(self):
        target = self.selected
        for head, subs in self.entries:
            head.current = self.selected == head or self.selected in subs
            if self.selected in subs:
                toggle = self.toggles[head]
                toggle.page = self.selected
                if not toggle.isChecked():
                    target = head
            head.setChecked(head == target)
            head.update()
            for sub in subs:
                sub.setChecked(sub == self.selected)
        if not self.indicator.isHidden():
            self.indicator.go(target)

    def set_slide(self, enabled):
        self.slide.stop()
        self.indicator.setVisible(enabled)
        for head, subs in self.entries:
            for item in [head, *subs]:
                item.sliding = enabled
                item.update()
        self.highlight()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor('#fff' if theme.is_light() else '#2f3237'))


class Header(QWidget):
    def __init__(self):
        from .bewly_search import Search
        super().__init__()
        self.setFixedSize(960, 506)
        self.brand = Item(self, '', (16, 9, 46, 46), symbol='tv', inset=13)
        self.brand.ink = BLUE
        self.brand.setAccessibleName('首页')
        self.search = Search(18, embedded=True)
        self.search.setParent(self)
        self.search.move(157, -3)
        self.login = Item(self, '登录', (812, 15, 90, 34), symbol='streamer_defaults', radius=17)
        self.login.ink = BLUE
        self.login.normal = QColor(0, 161, 214, 26)
        self.login.highlight = QColor(0, 161, 214, 51)
        self.switch = Tool('mingcute:refresh-2-line', '切换到 Bilibili 顶栏')
        self.switch.setParent(self)
        self.switch.setFixedSize(34, 34)
        self.switch.move(906, 15)
        self.switch.setCheckable(True)
        self.switch.toggled.connect(self.alternate)
        self.brand.clicked.connect(self.search.clear)
        self.login.clicked.connect(self.preview_login)

    def preview_login(self):
        from .bewly_panels import Dialog
        if not hasattr(self, 'dialog'):
            self.dialog = Dialog(51)
            self.dialog.setParent(self)
            self.dialog.move((self.width()-self.dialog.width())//2, 0)
            self.dialog.effect.animation.finished.connect(
                lambda: self.dialog.setVisible(self.dialog.effect.open))
        self.dialog.show()
        self.dialog.open_panel()
        self.dialog.raise_()

    def alternate(self, on):
        self.switch.setAccessibleName('切换到 Bewly 顶栏' if on else '切换到 Bilibili 顶栏')
        self.brand.setText('主页' if on else '')
        self.brand.setFixedWidth(96 if on else 46)
        self.brand.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(0, 0, self.width(), 64, QColor('#fff' if theme.is_light() else '#1b1d20'))


class ScrollStrip(HorizontalStrip):
    def __init__(self):
        super().__init__(390, 89, 478, 145)
        self.buttons = []
        for i, name in enumerate(('推荐', '热门', '直播', '动画', '游戏', '生活', '电影')):
            b = Action(name)
            b.setParent(self.widget())
            b.setFixedWidth(50)
            b.move(40+i*58, 20)
            b.clicked.connect(lambda _, item=b: self.ensureWidgetVisible(item, 40, 0))
            self.buttons.append(b)


class SortRow(Item):
    def __init__(self, host, title, symbol):
        super().__init__(host, title, (0, 0, 920, 39), symbol=symbol, radius=12, inset=15, checkable=True)
        self.icon_size, self.icon_gap = 18, 26
        self.checked_weight = QFont.Normal
        self.normal = fill()
        self.shadow = QGraphicsDropShadowEffect(self)
        self.shadow.setBlurRadius(16)
        self.shadow.setOffset(0, 8)
        self.shadow.setColor(Qt.transparent)
        self.setGraphicsEffect(self.shadow)
        self.setChecked(True)
        self.slot = 0
        self.lift = tween(self, 200, self.raise_edge)
        self.lift.setEndValue(0.)
        self.origin = None
        self.fields = []
        for text, x, end in (('使用原版 Bilibili 网页', 533, 686), ('在新标签页打开', 745, 861)):
            child = label(self, text, (x, 7, end-x, 24), 15, BLUE)
            self.fields.append(child)
            switch = Switch(text)
            switch.setParent(self)
            switch.move(end-6, 2)
        self.toggled.connect(self.change_color)

    def change_color(self, on):
        for field in self.fields:
            field.setStyleSheet(f'background:transparent;font-size:15px;color:{BLUE if on else foreground()};')

    def raise_edge(self, t):
        self.move(0, round(self.slot*47-2*t)+2)
        self.checked_bg = QColor(0, round(161+13*t), round(214+17*t), 51)
        self.shadow.setColor(QColor(0, 0, 0, round(32*t)))
        self.update()

    def set_lifted(self, on):
        if self.lift.endValue() != float(on):
            move(self.lift, on)

    def enterEvent(self, event):
        super().enterEvent(event)
        if self.parentWidget().drag_slot is None:
            self.set_lifted(True)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self.parentWidget().drag_slot is None:
            self.set_lifted(False)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.origin = event.globalPosition()
            self.dragging = False
            self.start_y = self.y()
            self.raise_()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.origin is None:
            return
        dy = event.globalPosition().y()-self.origin.y()
        if self.dragging or abs(dy) >= 5:
            if not self.dragging:
                self.parentWidget().drag_slot = self.slot
                self.dragging = True
            self.setCursor(Qt.ClosedHandCursor)
            y = max(0, min(self.parentWidget().height()-self.height(), round(self.start_y+dy)))
            self.parentWidget().reorder(self, round(y/47))

    def mouseReleaseEvent(self, event):
        if self.origin is not None:
            self.origin = None
            self.setCursor(Qt.PointingHandCursor)
            self.raise_edge(self.lift.currentValue())
            if self.dragging:
                self.parentWidget().drag_slot = None
                for item in self.parentWidget().rows:
                    item.set_lifted(item is self and self.rect().contains(event.position().toPoint()))
                self.setDown(False)
                self.released.emit()
                return
        super().mouseReleaseEvent(event)


class SortList(QWidget):
    def __init__(self):
        super().__init__()
        self.drag_slot = None
        self.rows = [SortRow(self, title, symbol) for title, symbol in zip(
            ('首页', '搜索', '番剧', '收藏', '观看历史', '稍后再看', '动态'),
            ('mingcute:home-5-line', 'mingcute:search-2-line', 'mingcute:bilibili-line', 'mingcute:star-line',
             'mingcute:time-line', 'watch', 'tabler:windmill'))]
        self.setFixedSize(920, 47*len(self.rows)-4)
        self.reorder(self.rows[0], 0)

    def reorder(self, row, target):
        self.rows.remove(row)
        self.rows.insert(target, row)
        for i, item in enumerate(self.rows):
            item.slot = i
            item.raise_edge(item.lift.currentValue())
            # The pointer remains over the drag origin until the browser drops the row.
            if self.drag_slot is not None:
                item.set_lifted(i == self.drag_slot)


class Preview(Action):
    def __init__(self, parent, title, artwork):
        super().__init__(title, kind='art', ms=200)
        self.setParent(parent)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.setFixedSize(172, 178)
        self.image = landscape(*artwork) if artwork else None
        self.tip = tween(self, 300, lambda _: parent.update(), 'ease')
        self.tip.setEndValue(0.)

    def enterEvent(self, event):
        super().enterEvent(event)
        move(self.tip, 1)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        move(self.tip, 0)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            hot = self.hover.currentValue()
            p.translate(0, 3-2*hot)
            edge = QColor(0, 161, 214, 153 if self.isChecked() else 0)
            p.setPen(QPen(edge, 4))
            p.setBrush(fill())
            p.drawRoundedRect(QRectF(2, 2, 168, 168), 10, 10)
            if self.image:
                r = QRectF(self.image.rect())
                k = 164/max(r.width(), r.height())
                s = r.size()*k
                p.drawPixmap(QRectF(86-s.width()/2, 86-s.height()/2, s.width(), s.height()), self.image, r)
            else:
                icon(p, 'picture', 86, 86, 36, tertiary())
                p.setPen(QPen(QColor(tertiary()), 3))
                p.drawLine(70, 70, 102, 102)


class SelectionCards(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(733, 235)
        label(self, '选择搜索栏聚焦时出现的人物', (0, 18, 300, 24))
        self.group = QButtonGroup(self)
        for i, (title, image) in enumerate((('无', None), ('山谷', (720, 420)),
                                            ('天光', (540, 720)), ('薄暮', (640, 480)))):
            b = Preview(self, title, image)
            self.group.addButton(b, i)
            b.setChecked(i == 0)
            b.move(i*187, 57)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            for b in self.group.buttons()[1:]:
                if not b.tip.currentValue():
                    continue
                p.setOpacity(b.tip.currentValue())
                p.setPen(Qt.NoPen)
                p.setBrush(Qt.black if theme.is_light() else Qt.white)
                r = QRectF(b.x()+65, 27, 41, 26)
                p.drawRoundedRect(r, 6, 6)
                p.setPen(Qt.white if theme.is_light() else Qt.black)
                p.setFont(ui_font(13))
                p.drawText(r, Qt.AlignCenter, b.text())


def navigation(n):
    if n == 31:
        return history()
    if n == 33:
        return Sidebar()
    if n == 34:
        from .bewly_dock import Dock
        return Dock()
    if n == 35:
        return Header()
    if n == 36:
        return ScrollStrip()
    if n == 38:
        return SortList()
    if n == 39:
        body = QWidget()
        body.setFixedSize(542, 76)
        label(body, '自动切换', (6, 15, 430, 24))
        label(body, '跟随系统切换深浅主题', (6, 43, 430, 18), 13, secondary())
        switch = Switch('自动切换', checked=True)
        switch.setParent(body)
        switch.move(486, 20)
        return body
    if n == 40:
        body = QWidget()
        body.setFixedSize(490, 66)
        head = Item(body, '播放控制', (15, 0, 460, 24), symbol='down', inset=0, weight=QFont.Bold, ms=0)
        head.highlight = head.checked_bg = QColor(Qt.transparent)
        head.active_ink = foreground()
        head.hover_ink, head.icon_gap = BLUE, 20
        head.setCheckable(True)
        head.setChecked(True)
        tint = 'rgba(255,255,255,115)' if theme.is_light() else fill().name(QColor.HexArgb)
        strip = Surface(490, 34, 12, tint, False, body)
        strip.move(0, 32)
        control = Action('播放 / 暂停')
        control.setParent(strip)
        control.setFixedWidth(90)
        control.move(15, 0)

        def toggle(opened):
            strip.setVisible(opened)
            body.setFixedHeight(66 if opened else 24)
            head.symbol = 'down' if opened else 'right'
            head.update()

        head.toggled.connect(toggle)
        return body
    if n == 41:
        return SelectionCards()
    if n == 57:
        body = QWidget()
        body.setFixedSize(320, 155)
        for i, title in enumerate(('最近播放', '昨天', '本周', '更早')):
            b = Item(body, title, (0, round(i*39.75), 320, 36), ms=300, inset=15)
            if i % 2 == 0:
                b.normal = fill()
            b.highlight = fill(2)
        return body
    raise KeyError(n)
