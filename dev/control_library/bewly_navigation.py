"""Original-sized navigation, settings rows and selection previews."""
from math import pi, sin

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QButtonGroup, QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QWidget

from ddm import theme
from ddm.settings_material import segment_motion_enabled
from .bewly_buttons import ButtonOutline, control_shadow, glass
from .bewly_inputs import fill
from .bewly_media import landscape
from .bewly_motion import (Action, BLUE, Reveal, blend, foreground, move, popover_shadow, secondary,
                           tertiary, timing, tween, ui_font)
from .bewly_parts import HorizontalStrip, Item, Surface, fit_scroll, icon, label, popover_link
from .bewly_surfaces import Switch


class HistoryTab(Action):
    def __init__(self, parent, title, x):
        # HistoryPop transitions the ::after background, not the label color.
        super().__init__(title, kind='tab', ms=0)
        self.setCheckable(True)
        self.setParent(parent)
        self.setFixedSize(43, 30)
        self.setFocusPolicy(Qt.NoFocus)
        self.move(x, 14)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if self.isChecked():
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 161, 214, 102))
                p.drawRect(QRectF(9.5, 15, 24, 12))
            p.setPen(QColor(foreground() if self.isChecked() else secondary()))
            p.setFont(ui_font(15, QFont.DemiBold))
            p.drawText(QRectF(self.rect()).translated(0, 1.25), Qt.AlignCenter, self.text())


class HistoryHeader(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(380, 68)
        self.tabs = QButtonGroup(self)
        for i, title in enumerate(('视频', '直播', '专栏')):
            b = HistoryTab(self, title, 17+i*45)
            self.tabs.addButton(b, i)
            b.setChecked(i == 0)
        link = popover_link(self, '查看更多', (304, 21, 53, 19))
        link.text_dy = -.5
        ButtonOutline(link)

    def paintEvent(self, event):
        # The popover continues below the header without a bottom border.
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(glass())
            p.setPen(QPen(QColor(255, 255, 255, 102 if theme.is_light() else 31), 1))
            p.drawRect(QRectF(.5, .5, self.width()-1, self.height()))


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


class SidebarBrand(QWidget):
    """A small local drawing in the non-interactive brand slot."""
    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor('#514d4b'), 1.5))
            for x in (11, 21):
                p.drawLine(x, 3, x, 8)
            p.setPen(QPen(QColor('#d4d7de'), 1))
            p.setBrush(Qt.white)
            p.drawRoundedRect(QRectF(3, 6, 26, 18), 3, 3)
            for side in (-1, 1):
                p.setPen(QPen(QColor('#383838'), 1.7))
                p.drawLine(16+side*3, 12, 16+side*8, 14)
                p.setPen(QPen(QColor('#ecc1b2'), 2))
                p.drawLine(16+side*5, 18, 16+side*8, 18)
            p.setPen(QPen(QColor('#594338'), 1))
            p.drawLine(14, 18, 16, 17)
            p.drawLine(16, 17, 18, 18)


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
            font = ui_font(15, QFont.DemiBold if self.current else QFont.Medium)
            font.setHintingPreference(QFont.PreferFullHinting)
            p.setFont(font)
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
        bar = self.scroll.verticalScrollBar()
        self.key_scroll = tween(self, 150, lambda y: bar.setValue(round(y)), 'both')
        self.key_scroll.setEndValue(0.)
        bar.sliderPressed.connect(self.key_scroll.stop)
        label(self.body, 'BewlyCat', (64, 20, 154, 32), 24, weight=QFont.Bold)
        SidebarBrand(self.body).setGeometry(24, 20, 32, 32)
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
        for b in self.body.findChildren(Action):
            b.installEventFilter(self)
        self.arrange()
        self.select(self.entries[0][0])
        self.selected.choice.setCurrentTime(self.selected.choice.duration())

    def eventFilter(self, obj, event):
        if event.type() != QEvent.KeyPress:
            return False
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            obj.click()
            return True
        if event.key() in (Qt.Key_Up, Qt.Key_Down):
            bar = self.scroll.verticalScrollBar()
            animation = self.key_scroll
            current = animation.endValue() if animation.state() == animation.State.Running else bar.value()
            target = current + (40 if event.key() == Qt.Key_Down else -40)
            animation.stop()
            animation.setStartValue(float(bar.value()))
            animation.setEndValue(float(max(0, min(bar.maximum(), target))))
            animation.start()
            return True
        return event.key() in (Qt.Key_Left, Qt.Key_Right)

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


class HeaderLogo(Action):
    def __init__(self, header):
        super().__init__('', kind='logo', ms=300)
        self.header = header
        self.setParent(header.layer)
        self.setFixedSize(46, 46)
        self.move(16, 9)
        self.setAccessibleName('首页')
        ButtonOutline(self, 23)

    def leaveEvent(self, event):
        if not self.header.categories.open:
            super().leaveEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            t = self.hover.currentValue()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 161, 214, round(255*t)))
            p.drawEllipse(self.rect())
            p.translate(23, 22.5)
            glow = QRadialGradient(QPointF(), 18)
            glow.setColorAt(.4, QColor(0, 161, 214, round(48*(1-t))))
            glow.setColorAt(1., QColor(0, 161, 214, 0))
            p.setBrush(glow)
            p.drawEllipse(QPointF(), 18, 18)
            ink = blend(BLUE, 'white', t)
            p.setPen(QPen(ink, 2, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(-9.5, -5.5, 19, 13), 2, 2)
            p.setPen(QPen(ink, 1.4, Qt.SolidLine, Qt.RoundCap))
            for sign in (-1, 1):
                p.drawLine(QPointF(sign*4.5, -9), QPointF(sign*1.5, -6))
                p.drawLine(QPointF(sign*6, 0), QPointF(sign*3, -.7))
                p.drawLine(QPointF(sign*6, 8), QPointF(sign*6, 9))
            mouth = QPainterPath(QPointF(-2, 2.5))
            mouth.quadTo(-1, 4, 0, 2.5)
            mouth.quadTo(1, 4, 2, 2.5)
            p.setPen(QPen(ink, .8))
            p.drawPath(mouth)


class HeaderSwitch(Item):
    def leaveEvent(self, event):
        if not self.isDown():
            super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if not self.rect().contains(event.position().toPoint()):
            move(self.hover, 0)
        super().mouseReleaseEvent(event)


class HeaderLayer(QWidget):
    def paintEvent(self, event):
        from .bewly_search import top_bar_background
        with QPainter(self) as p:
            top_bar_background(p, self.width())


class Header(QWidget):
    def __init__(self):
        from .bewly_lists import channels
        from .bewly_search import Search
        super().__init__()
        self.setFixedSize(960, 506)
        self.layer = HeaderLayer(self)
        self.layer.setFixedSize(self.size())
        self.brand = HeaderLogo(self)
        self.search = Search(18, embedded=True)
        self.search.setParent(self.layer)
        self.search.move(157, -3)
        self.login = Item(self.layer, '登录', (813, 15, 90, 34), symbol='solar:user-circle-bold-duotone',
                          radius=17, ms=300, inset=15)
        self.login.icon_gap, self.login.icon_size = 30, 22.5
        self.login.ink, self.login.hover_ink = BLUE, 'white'
        self.login.normal = QColor(0, 161, 214, 26)
        self.login.highlight = QColor(BLUE)
        self.login.hover.setEasingCurve(timing('ease'))
        ButtonOutline(self.login, 17)
        self.switch = HeaderSwitch(self.layer, '', (906, 15, 34, 34), symbol='mingcute:refresh-2-line',
                                   ms=300, inset=7.5, radius=17)
        self.switch.icon_size = 19.2
        self.switch.highlight = fill(2)
        self.switch.setAccessibleName('切换到 Bilibili 顶栏')
        ButtonOutline(self.switch, 17)
        tip = label(self.layer, self.switch.accessibleName(), (815, 56, 125, 26), 13, align=Qt.AlignCenter)
        bg, ink = ('black', 'white') if theme.is_light() else ('white', 'black')
        tip.setStyleSheet(f'background:{bg};color:{ink};border-radius:6px;font-size:13px;font-weight:500;')
        self.tip = Reveal(tip, 300, 1, curve='ease')
        self.menu = channels(embedded=True)
        self.menu.setParent(self.layer)
        self.menu.move(0, 43)
        self.categories = Reveal(self.menu, 250, 1, dy=-10, delay=33)
        self.brand.raise_()
        self.delay = QTimer(self, singleShot=True)
        self.delay.timeout.connect(self.toggle_categories)
        for widget in (self.brand, self.menu, self.switch, self.search.edit):
            widget.installEventFilter(self)
        self.trigger = Action('重新演示')
        self.trigger.setParent(self)
        self.trigger.adjustSize()
        self.trigger.move((self.width()-self.trigger.width())//2, 20)
        self.trigger.hide()
        self.effect = Reveal(self.layer, 300, 1, dy=-80, delay=33)
        self.effect.open = True
        self.effect.animation.setStartValue(1.)
        self.effect.animation.setEndValue(1.)
        self.effect.settle()
        self.effect.animation.finished.connect(lambda: self.trigger.setVisible(not self.effect.open))
        self.switch.clicked.connect(self.alternate)
        self.trigger.clicked.connect(self.alternate)
        self.login.clicked.connect(self.preview_login)

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj == self.switch and kind in (QEvent.Enter, QEvent.Leave):
            self.tip.show_panel(kind == QEvent.Enter)
        elif obj in (self.brand, self.menu) and kind in (QEvent.Enter, QEvent.Leave):
            self.delay.stop()
            if kind == QEvent.Enter and obj == self.brand and not self.categories.open:
                self.delay.start(320)
            elif kind == QEvent.Leave and self.categories.open:
                self.delay.start(520)
        elif obj == self.search.edit and kind == QEvent.FocusIn:
            self.hide_categories()
        return False

    def toggle_categories(self):
        if self.categories.open:
            self.hide_categories()
        else:
            self.categories.show_panel(True)

    def hide_categories(self):
        self.delay.stop()
        if self.categories.open:
            move(self.brand.hover, 0)
            self.categories.show_panel(False)

    def preview_login(self):
        self.hide_categories()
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

    def alternate(self):
        self.hide_categories()
        self.trigger.hide()
        if not self.effect.open:
            self.tip.show_panel(False)
            self.switch.clearFocus()
        self.effect.show_panel(not self.effect.open)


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
    options = QRectF(532.67, 7.5, 372.33, 24)

    def __init__(self, host, title, symbol):
        super().__init__(host, title, (0, 0, 920, 39), symbol=symbol, radius=12, inset=15, checkable=True)
        # The row itself is a div. Only the two checkboxes are tab stops.
        self.setFocusPolicy(Qt.NoFocus)
        self.choice.setDuration(0)
        self.icon_size, self.icon_gap = 18, 25.5
        self.text_dy = -.25
        self.checked_weight = QFont.Normal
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
        self.switches = []
        for text, x, checked in (('使用原版 Bilibili 网页', 675, title == '动态'), ('在新标签页打开', 850, False)):
            switch = Switch(text, checked=checked)
            switch.setParent(self)
            switch.setFixedHeight(self.height())
            switch.setContentsMargins(0, 8, 6, 7)
            switch.move(x, 0)
            self.switches.append(switch)

    def hitButton(self, point):
        # The whole options group stops click propagation, including the gap.
        return not self.options.contains(QPointF(point)) and super().hitButton(point)

    def nextCheckState(self):
        if not self.isChecked() or any(r is not self and r.isChecked() for r in self.parentWidget().rows):
            super().nextCheckState()

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setFont(ui_font())
            p.setPen(self.active_ink if self.isChecked() else self.ink)
            for switch, x in zip(self.switches, (self.options.x(), 744.75)):
                line = QRectF(x, self.text_dy, switch.x()+5-x, self.height())
                p.drawText(line, Qt.AlignVCenter, switch.accessibleName())

    def raise_edge(self, t):
        def bright(color):
            c = QColor(color)
            c.setRgb(*(min(255, round(v*(1+.08*t))) for v in c.getRgb()[:3]), c.alpha())
            return c

        self.move(0, round(self.slot*47-2*t)+2)
        self.ink, self.active_ink = bright(foreground()), bright(BLUE)
        self.normal = self.highlight = bright(fill())
        self.checked_bg = bright(QColor(0, 161, 214, 51))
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
            focused = self.parentWidget().focusWidget()
            if isinstance(focused, Switch) and focused.hasFocus():
                focused.clearFocus()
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
             'mingcute:time-line', 'mingcute:carplay-line', 'tabler:windmill'))]
        self.setFixedSize(920, 47*len(self.rows)-4)
        self.reorder(self.rows[0], 0)

    def reorder(self, row, target):
        if row.slot != target:
            self.rows.remove(row)
            self.rows.insert(target, row)
            controls = [control for item in self.rows for control in item.switches]
            for before, after in zip(controls, controls[1:]):
                QWidget.setTabOrder(before, after)
        for i, item in enumerate(self.rows):
            item.slot = i
            item.raise_edge(item.lift.currentValue())
            # The pointer remains over the drag origin until the browser drops the row.
            if self.drag_slot is not None:
                item.set_lifted(i == self.drag_slot)


class ShortcutHeading(Action):
    def __init__(self, parent):
        super().__init__('播放控制', kind='summary', ms=0)
        self.setParent(parent)
        self.setFixedSize(460, 24)
        self.move(16, 4)
        self.setCheckable(True)
        self.setChecked(True)
        ButtonOutline(self, 8, alpha=255)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setFont(ui_font(15, QFont.Bold))
            p.setPen(QColor(BLUE if self.hover.currentValue() else foreground()))
            p.drawText(self.rect().adjusted(14, -1, 0, -1), Qt.AlignVCenter, self.text())
            p.translate(5 if self.isChecked() else 3, 11)
            if self.isChecked():
                p.rotate(90)
            p.drawText(QRectF(-6, -12, 12, 24), Qt.AlignCenter, '›')


class ShortcutSection(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(492, 74)
        self.heading = ShortcutHeading(self)
        self.control = Action('播放 / 暂停')
        self.control.setParent(self)
        self.control.setFixedWidth(90)
        self.control.move(16, 36)
        ButtonOutline(self.control, 8)
        self.heading.toggled.connect(self.toggle)

    def toggle(self, opened):
        self.control.setVisible(opened)
        self.setFixedHeight(74 if opened else 32)
        self.update()

    def paintEvent(self, event):
        if not self.heading.isChecked():
            return
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            rect = QRectF(1, 35.5, 490, 34)
            control_shadow(p, rect, 12)
            light = theme.is_light()
            p.setBrush(QColor(255, 255, 255, 115) if light else fill())
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(rect, 12, 12)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(255, 255, 255, 87 if light else 15), 1))
            p.drawRoundedRect(rect.adjusted(.5, .5, -.5, -.5), 11.5, 11.5)


class Preview(Action):
    def __init__(self, parent, title, artwork):
        super().__init__(title, kind='art', ms=200)
        self.setParent(parent)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedSize(172, 178)
        self.image = landscape(*artwork) if artwork else None
        self.hover.valueChanged.connect(lambda _: parent.update())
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
            edge = QColor(0, round(161+13*hot), round(214+17*hot), 153 if self.isChecked() else 0)
            p.setPen(QPen(edge, 4))
            p.setBrush(fill().lighter(round(100+8*hot)))
            p.drawRoundedRect(QRectF(2, 2, 168, 168), 10, 10)
            if self.image:
                r = QRectF(self.image.rect())
                k = 164/max(r.width(), r.height())
                s = r.size()*k
                box = QRectF(86-s.width()/2, 86-s.height()/2, s.width(), s.height())
                p.drawPixmap(box, self.image, r)
                if hot:
                    # brightness(1.08) adds a fraction of each original colour channel.
                    p.setCompositionMode(QPainter.CompositionMode_Plus)
                    p.setOpacity(.08*hot)
                    p.drawPixmap(box, self.image, r)
            else:
                icon(p, 'tabler:photo-off', 86, 86, 38.4, QColor(tertiary()).lighter(round(100+8*hot)))


class SelectionCards(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(765, 255)
        label(self, '选择搜索栏聚焦时出现的人物', (16, 20, 300, 24))
        self.group = QButtonGroup(self)
        for i, (title, image) in enumerate((('无', None), ('山谷', (720, 420)),
                                            ('天光', (540, 720)), ('薄暮', (640, 480)))):
            b = Preview(self, title, image)
            self.group.addButton(b, i)
            b.setChecked(i == 0)
            b.move(16+i*187, 57)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            for b in self.group.buttons():
                t = b.hover.currentValue()
                if t:
                    p.setOpacity(t)
                    popover_shadow(p, QRectF(b.x(), b.y()+3-2*t, 172, 172), 12)
                if not b.image or not b.tip.currentValue():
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
        return HistoryHeader()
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
        for line in (label(body, '自动切换', (6, 15, 430, 24)),
                     label(body, '跟随系统切换深浅主题', (6, 43, 430, 18), 13, secondary())):
            font = line.font()
            font.setHintingPreference(QFont.PreferFullHinting)
            line.setFont(font)
        switch = Switch('自动切换', checked=True)
        switch.setParent(body)
        switch.move(481, 20)
        return body
    if n == 40:
        return ShortcutSection()
    if n == 41:
        return SelectionCards()
    if n == 57:
        body = QWidget()
        body.setFixedSize(320, 155)
        for i, title in enumerate(('最近播放', '昨天', '本周', '更早')):
            y = i*39.75
            b = Item(body, title, (0, round(y), 320, 36), ms=300, inset=15)
            b.text_dy = y-round(y)-.25
            b.setFocusPolicy(Qt.NoFocus)
            b.setCursor(Qt.ArrowCursor)
            b.hover.setEasingCurve(timing('ease'))
            if i % 2 == 0:
                b.normal = fill()
            b.highlight = fill(2)
        return body
    raise KeyError(n)
