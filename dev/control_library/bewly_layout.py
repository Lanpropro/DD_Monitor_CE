"""Clickable layout targets and local video-card visibility switches."""
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget
from ddm import theme
from .bewly_buttons import glass
from .bewly_icons import ThemeSymbol
from .bewly_inputs import fill
from .bewly_motion import (Action, BLUE, blend, foreground, move, popover_shadow, secondary, tertiary,
                           timing, tween, ui_font)
from .bewly_parts import Item, Surface, icon, label


class Tag(Action):
    def __init__(self, parent, title, symbol, rect):
        super().__init__(title, kind='tag', ms=180)
        self.setParent(parent)
        self.setGeometry(rect.toAlignedRect())
        self.body = rect.translated(-self.x(), -self.y())
        self.setCheckable(True)
        self.keyboard = False
        self.symbol = symbol
        self.hover.setEasingCurve(timing('ease'))
        self.choice.setEasingCurve(timing('ease'))
        self.setChecked(title != '记录并显示已观看')
        if self.isChecked():
            self.choice.setCurrentTime(self.choice.duration())

    def focusInEvent(self, event):
        self.keyboard = event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        super().focusInEvent(event)

    def keyPressEvent(self, event):
        self.keyboard = True
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            hot, on = self.hover.currentValue(), self.choice.currentValue()
            inactive = blend(fill(), fill(2), hot)
            active = QColor(0, 161, 214, round(37+9*hot))
            p.setPen(Qt.NoPen)
            p.setBrush(blend(inactive, active, on))
            p.drawRoundedRect(self.body, 17, 17)
            border = QColor(131, 131, 145, 31 if theme.is_light() else 28)
            edge = blend(border, QColor(0, 161, 214, round(77+178*hot)), on)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(edge, 1))
            p.drawRoundedRect(self.body.adjusted(.5, .5, -.5, -.5), 16.5, 16.5)
            ink = blend(blend(tertiary(), secondary(), hot), BLUE, on)
            if self.hasFocus() and self.keyboard:
                p.setPen(QPen(ink, 1))
                p.drawRoundedRect(self.body.adjusted(1.5, 1.5, -1.5, -1.5), 15.5, 15.5)
            p.translate(self.body.left(), 0)
            icon(p, 'mingcute:'+self.symbol+'-line', 20.8, 17, 15.6, ink)
            p.setFont(ui_font(13, QFont.DemiBold))
            p.setPen(ink)
            p.drawText(QRectF(32.6, 8.5, self.body.width()-38, 18), Qt.AlignVCenter, self.text())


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
        border = f'rgba(131,131,145,{46 if theme.is_light() else 41})'
        for i, (title, tags) in enumerate(rows):
            y = 20+89*i
            label(self, title, (0, y+24, 56, 24))
            if i:
                Surface(500, 1, 0, border, False, self).move(0, y-9)
            x = 68
            for text, symbol in tags:
                w = 45.6+13*len(text)
                if x+w > self.width():
                    x = 68
                    y += 38
                self.tags.append(Tag(self, text, symbol, QRectF(x, y, w, 34)))
                x += w+4
        Surface(500, 1, 0, border, False, self).move(0, self.height()-1)


class LayoutAction(Action):
    """Editing proxies and shortcuts use :focus-visible only for keyboard navigation."""
    def __init__(self, parent, title, symbol, rect):
        super().__init__(title, kind='target', ms=0)
        self.setParent(parent)
        self.setFixedSize(*rect[2:])
        self.move(*rect[:2])
        self.symbol = symbol
        self.keyboard = False
        self.clicked.connect(lambda: parent.show_target(title))

    def focusInEvent(self, event):
        self.keyboard = event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        self.parentWidget().update()
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.keyboard = False
        self.parentWidget().update()
        super().focusOutEvent(event)

    def mousePressEvent(self, event):
        self.keyboard = False
        self.parentWidget().update()
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)


def border():
    return QColor(131, 131, 145, 46 if theme.is_light() else 41)


class Shortcut(LayoutAction):
    def __init__(self, parent, title, symbol, rect, *, hint=False):
        super().__init__(parent, title, f'mingcute:{symbol}-line', rect)
        self.hint = hint
        if hint:
            self.setFocusPolicy(Qt.NoFocus)
            self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            hot = not self.hint and self.hover.currentValue()
            light = theme.is_light()
            bg = ('#d9e5f3' if light else '#37444d') if hot else ('#eeeef6' if light else '#35383d')
            area = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
            p.setBrush(QColor(bg))
            p.setPen(QPen(border() if self.hint else QColor(0, 161, 214, 153 if hot else 77), 1))
            p.drawRoundedRect(area, 7.5, 7.5)
            p.setBrush(Qt.NoBrush)
            if light:
                for i in range(1, 7):
                    p.setPen(QPen(QColor(255, 255, 255, round(88*(1-i/7))), 1))
                    p.drawRoundedRect(area.adjusted(i, i, -i, -i), 8-i, 8-i)
            ink = BLUE if hot else foreground()
            icon(p, self.symbol, 21, 17, 16, ink)
            p.setFont(ui_font(13, QFont.DemiBold))
            p.setPen(QColor(ink))
            p.drawText(area.adjusted(36.5, 0, -5, 0), Qt.AlignVCenter, self.text())


class Target(LayoutAction):
    def __init__(self, parent, title, symbol, rect):
        super().__init__(parent, title, symbol, rect)
        self.hover.valueChanged.connect(lambda _: parent.update())

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(QColor(0, 161, 214, 26) if self.keyboard or self.hover.currentValue() else Qt.NoBrush)
            p.setPen(QPen(QColor(BLUE), 1))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 7.5, 7.5)


class LayoutEditor(QWidget):
    targetSelected = Signal(str)

    def __init__(self):
        super().__init__()
        self.setFixedSize(870, 526)
        self.editing = True
        self.fade = tween(self, 300, lambda _: self.update(), 'material', delay=33)
        self.fade.setCurrentTime(self.fade.duration())
        self.fade.finished.connect(self.show_edit_tip)
        self.search_shift = tween(self, 200, lambda _: self.update(), 'ease')
        self.search_shift.setEndValue(0.)
        self.sky = ThemeSymbol(self)
        targets = [
            ('亮色模式' if theme.is_light() else '暗色模式', 'moon', (821, 192, 46, 46)),
            ('设置', 'mingcute:settings-3-line', (821, 240, 46, 46)),
            ('首页', 'mingcute:bilibili-line', (13, 6, 52, 52)),
            ('分区', '', (67, 12, 30, 40)),
            ('固定顶栏', 'mingcute:pin-line', (98, 12, 40, 40)),
            ('搜索栏', 'tabler:search', (144, 6, 212, 52)),
        ]
        icons = (('动态', 'tabler:windmill'), ('收藏', 'mingcute:star-line'), ('历史', 'mingcute:time-line'),
                 ('稍后再看', 'mingcute:carplay-line'), ('创作中心', 'mingcute:bulb-line'), ('更多', 'mingcute:menu-line'),
                 ('投稿', 'mingcute:upload-line'), ('通知', 'tabler:bell'), ('用户面板', 'mingcute:user-3-line'),
                 ('刷新', 'mingcute:refresh-2-line'))
        for x, (title, symbol) in zip((460, 498, 536, 574, 611, 649, 700, 738, 776, 813), icons):
            targets.append((title, symbol, (x, 6 if x == 776 else 12, 40, 52 if x == 776 else 40)))
        self.slots = [Target(self, *args) for args in targets]
        self.shortcuts = []
        for i, (title, width, symbol) in enumerate((('如何切换到 Bilibili 顶栏', 189, 'transfer-3'),
                                                   ('如何过滤不想看的推荐', 180, 'list-check-3'),
                                                   ('如何调整个性推荐来源', 180, 'settings-3'),
                                                   ('调整视频卡片列数', 154, 'layout-grid'))):
            self.shortcuts.append(Shortcut(self, title, symbol, (16, 320+38*i, width, 34)))
        self.hint = Shortcut(self, '点击你想要调整的元素', 'cursor-3', (16, 476, 180, 34), hint=True)
        self.login = Item(self, '登录', (370, 15, 90, 34), symbol='solar:user-circle-bold-duotone',
                          radius=17, inset=15, ms=0)
        self.login.normal = self.login.highlight = QColor(0, 161, 214, 26)
        self.login.icon_size = 22.5
        self.login.ink = BLUE
        self.login.setFocusPolicy(Qt.NoFocus)
        self.login.clicked.connect(lambda: self.show_target('用户面板'))
        # The three round actions are painted together so their shadows can extend past the hit areas.
        self.done = Action('完成')
        self.done.setParent(self)
        self.done.setFixedSize(40, 40)
        self.done.move(824, 290)
        self.done.setAccessibleName('完成')
        self.done.clicked.connect(self.finish)
        self.done.installEventFilter(self)
        self.done.hover.valueChanged.connect(lambda _: self.update())
        self.done.press.valueChanged.connect(lambda _: self.update())
        self.tip = tween(self, 300, lambda _: self.update(), 'ease')
        self.tip.setEndValue(0.)
        self.slide = tween(self, 300, self.shift_sidebar, 'ease')
        self.slide.setEndValue(0.)
        self.delay = QTimer(self, singleShot=True)
        self.delay.timeout.connect(self.slide_sidebar)

    def show_target(self, name):
        self.targetSelected.emit(name)

    def shift_sidebar(self, value):
        self.done.move(824+round(26*value), 290)
        self.update()

    def slide_sidebar(self):
        target = not self.editing and not self.done.underMouse()
        if self.slide.currentValue() == target:
            self.slide.stop()
            return
        if self.slide.duration():
            self.slide.setDuration(max(1, round(300*abs(target-self.slide.currentValue()))))
        move(self.slide, target)

    def show_edit_tip(self):
        if not self.editing and self.done.underMouse() and self.tip.endValue() != 1:
            move(self.tip, 1)

    def eventFilter(self, obj, event):
        if obj is self.done:
            if event.type() == QEvent.Paint:
                return True
            if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter):
                self.done.click()
                return True
            if event.type() in (QEvent.Enter, QEvent.Leave):
                hover = event.type() == QEvent.Enter
                move(self.tip, hover)
                if not self.editing:
                    self.delay.start(100 if hover else 600)
        return False

    def finish(self):
        self.editing = not self.editing
        for item in self.slots+self.shortcuts+[self.hint]:
            item.setVisible(self.editing)
        self.login.move(370 if self.editing else 722, 15)
        title = '完成' if self.editing else '编辑模式'
        self.done.setText(title)
        self.done.setAccessibleName(title)
        self.targetSelected.emit('')
        self.delay.stop()
        if not self.editing:
            self.tip.stop()
            self.tip.setStartValue(0.)
            self.tip.setEndValue(0.)
        if self.editing or not self.done.underMouse():
            self.slide_sidebar()
        move(self.fade, self.editing)
        move(self.search_shift, not self.editing)
        self.update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.editing:
            self.finish()
        else:
            super().keyPressEvent(event)

    def paint_header(self, p, light):
        header = QLinearGradient(0, 0, 0, 64)
        header.setColorAt(0, QColor('#fbfcfc' if light else '#1b2d36'))
        header.setColorAt(1, QColor('#f5f6f7' if light else '#222427'))
        p.fillRect(0, 0, 870, 64, header)
        color = foreground()
        glow = QRadialGradient(QPointF(39, 32), 17)
        glow.setColorAt(.4, QColor(0, 161, 214, 47))
        glow.setColorAt(1, Qt.transparent)
        p.fillRect(22, 15, 34, 34, glow)
        p.setPen(QPen(QColor(BLUE), 2, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(29.5, 25.5, 19, 14), 2, 2)
        p.drawLine(35, 23, 37, 25)
        p.drawLine(43, 23, 41, 25)
        p.drawLine(33, 40, 34, 40)
        p.drawLine(44, 40, 45, 40)
        p.setPen(QPen(QColor(BLUE), 1, Qt.SolidLine, Qt.RoundCap))
        for x, sign in ((35, -1), (43, 1)):
            p.drawLine(x-1, 31-sign, x+1, 31)
        p.drawArc(QRectF(37, 33, 2, 2), 180*16, 170*16)
        p.drawArc(QRectF(39, 33, 2, 2), 190*16, 170*16)
        if self.editing:
            p.setPen(QPen(QColor(BLUE), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(.5, .5, 869, 63))
            p.fillRect(QRectF(693.5, 24, 2, 16), border())
            popover_shadow(p, QRectF(101.5, 15, 34, 34), 17)
            p.setPen(Qt.NoPen)
            p.setBrush(glass())
            p.drawEllipse(QPointF(118.5, 32), 17, 17)
            icon(p, self.slots[4].symbol, 118.5, 32, 15.6, color)
        # The width changes with the items in the toolbar, only the offset is animated.
        x = (147.5 if self.editing else 89.5) + 17.25*self.search_shift.currentValue()
        search = QRectF(x, 9, 206.25 if self.editing else 600, 46)
        popover_shadow(p, search, 23)
        p.setBrush(QColor('#66ffffff' if light else '#6634373c'))
        p.setPen(QPen(border(), 1))
        p.drawRoundedRect(search.adjusted(.5, .5, -.5, -.5), 22.5, 22.5)
        icon(p, self.slots[5].symbol, search.right()-23.6, 32, 20.25, color)
        for btn in self.slots[6:] if self.editing else self.slots[-1:]:
            x = btn.x()+20
            ink, size = color, 19.2
            if btn.symbol == 'mingcute:upload-line':
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 161, 214, 51))
                p.drawEllipse(QPointF(x, 32), 17, 17)
                ink = BLUE
            elif btn.symbol == 'mingcute:user-3-line':
                p.setPen(QPen(border(), 1, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(x, 32), 16.5, 22.5)
                ink, size = secondary(), 24
            icon(p, btn.symbol, x, 32, size, ink)

    def paint_sidebar(self, p, light):
        p.save()
        if self.editing:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#f5f6f7' if light else '#222427'))
            p.drawRoundedRect(QRectF(821, 192.5, 46, 141), 10, 10)
        p.translate(26*self.slide.currentValue(), 0)
        p.setOpacity(1-.4*self.slide.currentValue())
        for i, y in enumerate((215.5, 263, 310.5)):
            p.save()
            p.translate(844, y)
            hot = self.done.hover.currentValue() if i == 2 else 0.
            if i == 2:
                scale = 1-.05*self.done.press.currentValue()
                p.scale(scale, scale)
            popover_shadow(p, QRectF(-20, -20, 40, 40), 20)
            p.setBrush(blend(glass(), '#add9d9d9' if light else '#ad3e4146', hot))
            p.setPen(QPen(border(), 1))
            p.drawEllipse(QPointF(), 19.5, 19.5)
            if not i:
                self.sky.paint(p, QPointF(), 20, foreground())
            else:
                symbol = 'mingcute:check-line' if self.editing else 'mingcute:edit-3-line'
                icon(p, self.slots[1].symbol if i == 1 else symbol, 0, 0, 20, foreground())
            p.restore()
        if self.tip.currentValue():
            p.setOpacity(p.opacity()*self.tip.currentValue())
            width = 41 if self.editing else 67
            rect = QRectF(817.5-width, 297.5, width, 26)
            popover_shadow(p, rect, 6)
            p.setPen(Qt.NoPen)
            p.setBrush(Qt.black if light else Qt.white)
            p.drawRoundedRect(rect, 6, 6)
            p.setPen(Qt.white if light else Qt.black)
            p.setFont(ui_font(13, QFont.Medium))
            p.drawText(rect, Qt.AlignCenter, self.done.text())
        p.restore()

    def paintEvent(self, event):
        light = theme.is_light()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.fillRect(self.rect(), blend('#f5f6f7' if light else '#222427',
                                          '#fefefe' if light else '#1d2023', self.fade.currentValue()))
            p.fillRect(0, 64, 870, 3, QColor('#f5f6f7' if light else '#222427'))
            self.paint_header(p, light)
            self.paint_sidebar(p, light)
            if not self.editing:
                return
            p.setBrush(Qt.NoBrush)
            for target in self.slots:
                hot = target.keyboard or target.hover.currentValue()
                p.setPen(QPen(QColor(0, 161, 214, 77 if hot else 51), 4 if hot else 2))
                p.drawRoundedRect(QRectF(target.geometry()), 8, 8)
            popover_shadow(p, QRectF(self.hint.geometry()), 8)
            # The quick actions are inside a clipped, scrollable group.
            p.setClipRect(QRectF(16, 320, 189.375, 148))
            for row in self.shortcuts:
                rect = QRectF(row.geometry())
                popover_shadow(p, rect, 8)
                if row.keyboard:
                    p.setPen(QPen(QColor(BLUE), 2))
                    p.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), 11, 11)
