"""Cards at the dimensions and states of the offline reference fixtures."""
from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ddm import theme
from .bewly_buttons import Tool, WatchLater, glass
from .bewly_inputs import fill
from .bewly_media import frosted, landscape, picture
from .bewly_motion import (Action, BLUE, Reveal, blend, foreground, move, popover_shadow,
                           secondary, tertiary, timing, tween, ui_font)
from .bewly_parts import Item, Surface, icon, label, scroll


class LiftCard(Action):
    def __init__(self, match):
        super().__init__('邀请赛' if match else '云间漫游', kind='card', ms=300)
        self.match = match
        self.setFixedSize(*((266, 166) if match else (456, 102)))
        self.setFocusPolicy(Qt.TabFocus)
        self.face = landscape(90, 90)
        if match:
            self.hover.setEasingCurve(timing('ease'))
            self.lift = self.hover
        else:
            self.lift = tween(self, 300, lambda _: self.update(), 'press')
            self.lift.setEndValue(0.)

    def enterEvent(self, event):
        super().enterEvent(event)
        if not self.match:
            move(self.lift, 1)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if not self.match:
            move(self.lift, 0)

    def shadow(self, p, panel, t):
        if not t:
            return
        p.save()
        p.setOpacity(t)
        if self.match:
            outside = QPainterPath()
            outside.addRect(QRectF(-8, -8, panel.width()+16, panel.height()+16))
            outside.addRoundedRect(panel, 12, 12)
            p.setClipPath(outside, Qt.IntersectClip)
            for spread in range(-6, 7):
                p.setBrush(QColor(0, 0, 0, 2 if abs(spread) < 4 else 1))
                box = panel.translated(0, 2).adjusted(-spread, -spread, spread, spread)
                p.drawRoundedRect(box, 12+spread, 12+spread)
        else:
            popover_shadow(p, panel, 12)
        p.restore()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            t = self.hover.currentValue()
            p.translate(8, 8-2*self.lift.currentValue())
            panel = QRectF(0, 0, self.width()-16, self.height()-16)
            p.setPen(Qt.NoPen)
            self.shadow(p, panel, t)
            hot = QColor('#add9d9d9') if theme.is_light() else QColor('#ad3e4145')
            p.setBrush(glass() if self.match else blend(glass(), hot, t))
            p.drawRoundedRect(panel, 12, 12)
            if self.match:
                self.score(p)
            else:
                picture(p, QRectF(11.25, 11.25, 60, 60), self.face, 30)
                p.setFont(ui_font(15, QFont.Medium))
                p.setPen(QColor(foreground()))
                p.drawText(QRectF(82.5, 11.25, 346.25, 22.5), Qt.AlignVCenter, '云间漫游')
                p.setPen(QColor(secondary()))
                p.setFont(ui_font(13))
                p.drawText(QRectF(82.5, 37.5, 346.25, 18.75), Qt.AlignVCenter, '记录山川与日常')
                p.setFont(ui_font(11))
                p.setPen(QColor(tertiary()))
                p.drawText(QRectF(82.5, 60, 58, 15), Qt.AlignVCenter, '1.2万粉丝')
                p.drawText(QRectF(143.4, 60, 58, 15), Qt.AlignVCenter, '36个投稿')

    def score(self, p):
        p.setBrush(fill(2))
        p.drawRoundedRect(QRectF(183, 12, 55, 20), 4, 4)
        p.setPen(QColor(foreground()))
        p.setFont(ui_font(15, QFont.Bold))
        p.drawText(QRectF(12, 12, 163, 24), Qt.AlignVCenter, '邀请赛')
        p.setPen(QColor(tertiary()))
        p.setFont(ui_font(13, QFont.Medium))
        p.drawText(QRectF(183, 12, 55, 20), Qt.AlignCenter, '已结束')
        p.setFont(ui_font(11))
        p.drawText(QRectF(12, 44, 226, 15), Qt.AlignCenter, '决赛')
        p.setFont(ui_font(20))
        p.drawText(QRectF(115, 97.875, 20, 20), Qt.AlignCenter, ':')
        p.setPen(QColor(foreground()))
        for x, name, dx, score in ((12, '林间', 90.58, '2'), (181, '山海', 135.41, '1')):
            picture(p, QRectF(x, 67, 57, 57), self.face, 12)
            p.setFont(ui_font(13))
            p.drawText(QRectF(x, 130, 57, 19), Qt.AlignCenter, name)
            p.setFont(ui_font(28, QFont.Bold))
            p.drawText(QRectF(dx, 91.875, 24, 32), Qt.AlignCenter, score)


def more_outline(p, trigger, ink):
    if trigger.hasFocus():
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(ink), 2))
        p.drawEllipse(QRectF(trigger.geometry()).adjusted(-3, -3, 3, 3))


class VideoCard(Action):
    def __init__(self, compact):
        super().__init__('日落之前', kind='card', ms=200)
        self.compact = compact
        self.cover = landscape(640, 360)
        self.setFocusPolicy(Qt.TabFocus)
        if compact:
            self.setFixedSize(360, 90)
            self.title = label(self, '日落之前', (175, 0, 185, 20), 14)
            self.title.setAttribute(Qt.WA_TransparentForMouseEvents, False)
            self.title.setTextInteractionFlags(Qt.TextSelectableByMouse)
            selection = '#9bd0ea' if theme.is_light() else '#235d77'
            self.title.setStyleSheet(self.title.styleSheet()+f'selection-color:{foreground()};'
                                    f'selection-background-color:{selection};')
            label(self, '云间漫游', (175, 28, 185, 18), 13, secondary(), QFont.DemiBold)
            return
        self.setFixedSize(322, 293)
        self.hover.setEasingCurve(timing('ease'))
        self.press.setEasingCurve(timing('ease'))
        self.setAttribute(Qt.WA_Hover)
        self.watch = WatchLater(self, 280, 10)
        self.more = Item(self, '', (284, 185, 32, 32), radius=16, ms=300,
                         symbol='mingcute:more-2-line', inset=8)
        self.more.icon_size = 16
        self.more.ink = secondary()
        self.more.highlight = fill(2)
        self.more.hover.setEasingCurve(timing('ease'))
        self.more.setAccessibleName('更多操作')
        label(self, '日落之前', (6, 188, 266, 21))
        label(self, '云间漫游', (6, 241, 310, 19), 13, secondary())
        stamp = label(self, '昨天', (6, 266, 38, 19), 11, tertiary(), align=Qt.AlignCenter)
        stamp.setStyleSheet(stamp.styleSheet()+'background:rgba(131,131,145,26);border-radius:9px;')

    def cover_hover(self, point):
        inside = QRectF(6, 6, 310, 174.375).contains(point)
        if self.watch.reveal.endValue() != float(inside):
            move(self.watch.reveal, inside)

    def event(self, event):
        if event.type() == QEvent.HoverMove and not self.compact:
            self.cover_hover(event.position())
        return super().event(event)

    def mousePressEvent(self, event):
        if not self.compact:
            self.more.clearFocus()
        super().mousePressEvent(event)
        self.held = not self.compact and self.isDown()

    def enterEvent(self, event):
        super().enterEvent(event)
        if not self.compact:
            self.cover_hover(event.position())

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if not self.compact:
            move(self.watch.reveal, 0)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if self.compact:
                picture(p, QRectF(0, 0, 160, 90), self.cover, 8)
                return
            p.setPen(Qt.NoPen)
            hot, down = self.hover.currentValue(), self.press.currentValue()
            spread = 6*max(hot, down)
            p.setBrush(blend(blend(Qt.transparent, fill(2), hot), fill(3), down))
            area = QRectF(6, 6, 310, 280.875).adjusted(-spread, -spread, spread, spread)
            p.drawRoundedRect(area, 12+spread, 12+spread)
            more_outline(p, self.more, QColor(0, 161, 214, 102))
            p.setPen(Qt.NoPen)
            p.translate(6, 6)
            area = QRectF(0, 0, 310, 174.375)
            picture(p, area, self.cover, 12)
            shade = QLinearGradient(0, 143, 0, 174)
            shade.setColorAt(0, Qt.transparent)
            shade.setColorAt(1, QColor(0, 0, 0, 184))
            p.setBrush(shade)
            p.drawRoundedRect(area, 12, 12)
            p.setFont(ui_font(13))
            p.setPen(Qt.white)
            for x, symbol, count in ((8, 'play-circle', '1.2 万'), (69, 'danmaku', '36'), (111, 'thumb-up-2', '128')):
                icon(p, f'mingcute:{symbol}-line', x+8, 159.5, 15.75, Qt.white)
                p.drawText(QRectF(x+20, 151, 45, 18), Qt.AlignVCenter, count)
            p.drawText(QRectF(254, 151, 49, 18), Qt.AlignVCenter | Qt.AlignRight, '12:45')
            p.fillRect(QRectF(12, 172, 92, 2), QColor(BLUE))
            self.watch.paint_overlay(p, 310)


class Moment(Surface):
    def __init__(self):
        super().__init__(480, 172, border=False)
        self.face = landscape(90, 90)
        label(self, '云间漫游', (64, 16, 356, 21), weight=QFont.DemiBold)
        label(self, '刚刚', (64, 41, 356, 17), 12, tertiary())
        label(self, '山巅遇见的日落', (16, 90, 448, 24))
        self.more = Item(self, '', (432, 21, 32, 32), radius=16, inset=6, symbol='mingcute:more-2-line')
        self.more.ink = secondary()
        self.more.hover_ink = foreground()
        self.more.highlight = fill(2)
        self.more.setAccessibleName('更多操作')
        self.actions = []
        for i, (symbol, count, title) in enumerate((('reply', '12', '转发'), ('comment', '36', '评论'),
                                                    ('like', '128', '点赞'))):
            b = Tool(symbol, title, 'footer')
            b.setParent(self)
            b.setFixedWidth(160)
            b.move(i*160, 131)
            b.setText(count)
            self.actions.append(b)
        self.actions[2].setCheckable(False)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            picture(p, QRectF(16, 19, 36, 36), self.face, 18)
            p.setPen(QPen(QColor(131, 131, 145, 16), 1))
            p.drawLine(0, 130, 480, 130)
            more_outline(p, self.more, BLUE)


class CardMenu(QWidget):
    """Card actions stay inside the sample, including links and clipboard commands."""
    def __init__(self, host, video):
        super().__init__(host)
        self.setGeometry(*((76, 8, 240, 397) if video else (224, 61, 240, 90)))
        self.effect = Reveal(self, 150, .95, origin=(1, int(video)), delay=33)
        self.selected = None
        self.keyboard = False
        self.backdrop = None
        groups = ((('收藏到收藏夹', 'star'),),
                  (('新标签页打开', 'square-top-down'), ('后台打开', 'square-top-down'), ('新窗口打开', 'maximize-square-3'),
                   ('当前标签页打开', 'square-top-down'), ('抽屉打开', 'archive-up-minimlistic'), ('弹窗打开', 'window-frame')),
                  (('复制视频链接', 'copy'), ('复制 BV 号', 'copy'), ('复制 AV 号', 'copy')),
                  (('查看封面', 'gallery-minimalistic'),), (('拉黑用户', 'user-block'),), (('自定义菜单', 'settings'),)) if video else (
                      (('新标签页打开', 'square-top-down'), ('复制动态链接', 'copy')),)
        body = QWidget()
        self.entries = []
        y = 0
        for group in groups:
            if y:
                line = QWidget(body)
                line.setGeometry(0, round(y+4), 222, 1)
                line.setStyleSheet('background:rgba(131,131,143,41);')
                y += 12.75
            for title, symbol in group:
                item = Item(body, title, (0, round(y), 222, 34), symbol=f'solar:{symbol}-bold-duotone',
                            size=13, weight=QFont.Medium, ms=200, inset=7)
                item.highlight = fill(2)
                item.icon_size, item.icon_gap = 16, 28
                item.setFocusPolicy(Qt.NoFocus)
                item.clicked.connect(lambda _, s=title: self.finish(s))
                self.entries.append(item)
                y += 37.75
        body.setFixedSize(222, round(y-3.75))
        self.view = scroll(self, body, (9, 9, 222, self.height()-18))
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.view.setFocusPolicy(Qt.NoFocus)
        self.setFocusPolicy(Qt.StrongFocus)
        if video:
            self.bar = self.view.verticalScrollBar()
            self.view.viewport().installEventFilter(self)
            self.slide = tween(self, 200, lambda v: self.bar.setValue(round(v)), 'menu-scroll')
            for top, symbol, title in ((True, 'mingcute:up-line', '滚到顶部'), (False, 'mingcute:down-line', '滚到底部')):
                edge = self.view.y() if top else self.view.y()+self.view.height()
                b = Item(self, '', (108, edge-8, 24, 16), symbol=symbol, inset=4, ms=0)
                b.icon_size = 16
                b.setAccessibleName(title)
                b.clicked.connect(lambda _, top=top: self.scroll_to(0 if top else self.bar.maximum()))
                b.setFocusPolicy(Qt.NoFocus)
                if top:
                    self.top = b
                else:
                    self.bottom = b
            self.bar.valueChanged.connect(self.indicators)
            self.bar.valueChanged.connect(lambda _: self.update())
            self.bar.rangeChanged.connect(self.indicators)
            self.indicators()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Wheel:
            # Only the arrow buttons request smooth scrolling. Wheel input takes over directly.
            self.slide.stop()
            delta = event.pixelDelta().y() or event.angleDelta().y()
            self.bar.setValue(self.bar.value()-delta)
            return True
        return False

    def scroll_to(self, target):
        self.clearFocus()
        self.keyboard = False
        self.update()
        self.slide.stop()
        self.slide.setStartValue(float(self.bar.value()))
        self.slide.setEndValue(float(target))
        self.slide.start()

    def indicators(self):
        self.top.setVisible(self.bar.value() > 0)
        self.bottom.setVisible(self.bar.value() < self.bar.maximum()-5)

    def display(self):
        if self.effect.open:
            self.finish()
            return
        card = self.parentWidget().card
        if isinstance(card, VideoCard):
            self.slide.stop()
            move(card.hover, 0)
            move(card.watch.reveal, 0)
        move(card.more.hover, 0)
        self.index = 0
        self.selected = None
        self.view.verticalScrollBar().setValue(0)
        self.keyboard = False
        if self.isHidden():
            self.backdrop = frosted(self.parentWidget().grab(self.geometry()))
        self.raise_()
        self.effect.show_panel(True)
        self.setFocus(Qt.PopupFocusReason)

    def finish(self, title=None):
        self.selected = title
        self.effect.show_panel(False)
        # The card unmounts the menu when the underlying command closes it.
        self.effect.animation.setCurrentTime(self.effect.animation.duration())
        trigger = self.parentWidget().card.more
        trigger.setFocus(Qt.PopupFocusReason)
        if trigger.underMouse():
            move(trigger.hover, 1)
            if isinstance(trigger.parentWidget(), VideoCard):
                move(trigger.parentWidget().hover, 1)

    def keyPressEvent(self, event):
        key = event.key()
        destinations = {Qt.Key_Home: 0, Qt.Key_End: -1, Qt.Key_Up: self.index-1, Qt.Key_Down: self.index+1}
        if key in destinations:
            self.index = destinations[key] % len(self.entries)
            self.keyboard = True
            self.update()
        elif key in (Qt.Key_Enter, Qt.Key_Return, Qt.Key_Space):
            self.entries[self.index].click()
        elif key == Qt.Key_Escape:
            self.finish()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            path = QPainterPath()
            path.addRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 12, 12)
            p.setClipPath(path)
            if self.backdrop:
                p.drawPixmap(self.rect(), self.backdrop)
            p.fillPath(path, glass())
            p.strokePath(path, QPen(QColor(255, 255, 255, 102 if theme.is_light() else 31), 1))
            if self.keyboard:
                # Outline extends beyond the row. Only the list viewport clips it.
                row = self.entries[self.index]
                box = QRectF(row.geometry()).translated(self.view.x(), self.view.y()-self.view.verticalScrollBar().value())
                p.setClipRect(self.view.geometry(), Qt.IntersectClip)
                p.setPen(QPen(QColor(0, 161, 214, 102), 2))
                p.drawRoundedRect(box.adjusted(-3, -3, 3, 3), 11, 11)


class CardHost(QWidget):
    def __init__(self, video):
        super().__init__()
        self.card = VideoCard(False) if video else Moment()
        self.card.setParent(self)
        self.card.move(0, 228 if video else 0)
        self.setFixedSize(self.card.width(), self.card.y()+self.card.height())
        self.popup = CardMenu(self, video)
        self.card.more.clicked.connect(self.popup.display)
        self.card.installEventFilter(self)
        self.card.more.setProperty('outerFocus', True)
        self.card.more.installEventFilter(self)
        self.popup.effect.animation.valueChanged.connect(lambda _: self.update())

    def paintEvent(self, event):
        if not self.popup.isHidden():
            with QPainter(self) as p:
                p.setRenderHint(QPainter.Antialiasing)
                p.translate(self.popup.pos())
                self.popup.effect.transform(p)
                popover_shadow(p, QRectF(self.popup.rect()), 12)

    def eventFilter(self, obj, event):
        if obj == self.card.more:
            if event.type() in (QEvent.FocusIn, QEvent.FocusOut):
                self.card.update()
        elif event.type() == QEvent.MouseButtonPress and self.popup.effect.open:
            self.popup.finish()
        return False

    def mousePressEvent(self, event):
        if self.popup.effect.open:
            self.popup.finish()
        self.card.more.clearFocus()
        super().mousePressEvent(event)
