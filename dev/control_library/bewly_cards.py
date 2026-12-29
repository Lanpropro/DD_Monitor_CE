"""Cards at the dimensions and states of the offline reference fixtures."""
from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QButtonGroup, QGraphicsEffect, QWidget

from ddm import theme
from .bewly_buttons import ButtonOutline, Tool, WatchLater, glass
from .bewly_inputs import fill
from .bewly_media import frosted, landscape, picture
from .bewly_motion import (Action, BLUE, Reveal, blend, foreground, move, popover_shadow,
                           secondary, tertiary, timing, tween, ui_font)
from .bewly_parts import Item, Surface, icon, label, scroll


class LiftCard(Action):
    def __init__(self, match):
        super().__init__('邀请赛' if match else '云间漫游', kind='card', ms=300)
        self.match = match
        self.setFixedSize(*((266, 166) if match else (456, 103)))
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

    def small_font(self, size):
        font = ui_font()
        font.setPointSizeF(size*72/self.logicalDpiY())
        return font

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
            panel = QRectF(0, 0, self.width()-16, 150 if self.match else 86.25)
            p.translate(8, (self.height()-panel.height())/2-2*self.lift.currentValue())
            p.setPen(Qt.NoPen)
            self.shadow(p, panel, t)
            hot = QColor('#add9d9d9') if theme.is_light() else QColor('#ad3e4145')
            p.setBrush(glass() if self.match else blend(glass(), hot, t))
            p.drawRoundedRect(panel, 12, 12)
            if self.hasFocus():
                p.save()
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(0, 161, 214, 102), 2, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin))
                if self.match:
                    p.drawRoundedRect(panel.adjusted(-3, -3, 3, 3), 15, 15)
                else:
                    p.drawRect(QRectF(8.25, 8.25, 66, 69.75))
                p.restore()
            if self.match:
                self.score(p)
            else:
                picture(p, QRectF(11.25, 11.25, 60, 60), self.face, 30)
                p.translate(0, -1)
                p.setFont(ui_font(15, QFont.Medium))
                p.setPen(QColor(foreground()))
                p.drawText(QRectF(82.5, 11.25, 346.25, 22.5), Qt.AlignVCenter, '云间漫游')
                p.setPen(QColor(secondary()))
                p.setFont(self.small_font(13.125))
                p.drawText(QRectF(82.5, 37.5, 346.25, 18.75), Qt.AlignVCenter, '记录山川与日常')
                p.translate(0, .5)
                p.setFont(self.small_font(11.25))
                p.setPen(QColor(tertiary()))
                p.drawText(QRectF(82.5, 60, 58, 15), Qt.AlignVCenter, '1.2万粉丝')
                p.drawText(QRectF(143.4, 60, 58, 15), Qt.AlignVCenter, '36个投稿')

    def score(self, p):
        p.setBrush(fill(2))
        badge = QRectF(183, 12, 55, 19.59375)
        p.drawRoundedRect(badge, 4, 4)
        for x in (12, 181):
            picture(p, QRectF(x, 67, 57, 57), self.face, 12)
        p.translate(0, -1)
        p.setPen(QColor(foreground()))
        p.setFont(ui_font(15, QFont.Bold))
        p.drawText(QRectF(12, 12, 163, 24), Qt.AlignVCenter, '邀请赛')
        p.setPen(QColor(tertiary()))
        p.setFont(ui_font(13, QFont.Medium))
        p.drawText(badge, Qt.AlignCenter, '已结束')
        p.setFont(self.small_font(11.25))
        p.drawText(QRectF(12, 44, 226, 15), Qt.AlignCenter, '决赛')
        p.translate(0, .5)
        p.setFont(ui_font(20))
        p.drawText(QRectF(115, 97.875, 20, 20), Qt.AlignCenter, ':')
        p.setPen(QColor(foreground()))
        for x, name, dx, score in ((12, '林间', 90.58, '2'), (181, '山海', 135.41, '1')):
            p.setFont(self.small_font(13.125))
            p.drawText(QRectF(x, 130, 57, 18.75), Qt.AlignCenter, name)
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


class MomentFold(QWidget):
    """Preview an expanding grid row. Its padding stays until the host unmounts."""
    def __init__(self, card, height, padding):
        super().__init__(card)
        self.setFixedSize(480, 0)
        self.hide()
        self.opened = False
        self.full, self.padding = height, padding
        self.fraction = self.origin = 0.
        self.curve = timing('standard')
        self.slide = tween(self, 233, self.step, 'linear')

    def expand(self, opened):
        if self.opened == opened:
            return
        self.slide.stop()
        self.origin = self.fraction
        self.opened = opened
        if not self.slide.duration():
            self.step(1.)
            return
        self.slide.setDuration(233 if opened else 220)
        self.step(0.)
        self.slide.start()

    def step(self, t):
        # Two requestAnimationFrame callbacks on entry. The 200ms leave has a 20ms hold.
        elapsed = 233*t-33 if self.opened else 220*t
        k = self.curve.valueForProgress(min(1., max(0., elapsed/200)))
        self.fraction = self.origin+(float(self.opened)-self.origin)*k
        mounted = self.opened or t < 1.
        self.setFixedHeight(max(self.padding, round(self.full*self.fraction)) if mounted else 0)
        self.setVisible(mounted)
        self.parentWidget().arrange()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(0, 0, self.width(), 1, QColor(131, 131, 145, 16))


class MomentComments(MomentFold):
    def __init__(self, card):
        super().__init__(card, 204, 1)
        self.order = QButtonGroup(self)
        self.hot, self.latest = [Item(self, name, (16+i*54, 13, 50, 26), checkable=True, radius=13,
                                      size=13, weight=QFont.DemiBold, inset=0, centered=True)
                                 for i, name in enumerate(('最热', '最新'))]
        for option in (self.hot, self.latest):
            self.order.addButton(option)
            option.ink, option.hover_ink = secondary(), foreground()
            option.text_dy = .5
            ButtonOutline(option, 13)
        self.order.buttonToggled.connect(self.select_order)
        self.latest.setChecked(True)
        self.latest.choice.setCurrentTime(self.latest.choice.duration())
        label(self, '登录后才能发表评论', (16, 67, 433, 18), 13, secondary())
        label(self, '暂时无法获取此动态的评论区', (129, 115, 163, 16), 12, tertiary())
        self.retry = Item(self, '重试', (294, 109, 42, 28), size=13, weight=QFont.Medium,
                          inset=0, centered=True, ms=150)
        self.retry.ink = tertiary()
        self.retry.clicked.connect(self.retry_comments)
        self.collapse = Item(self, '收起评论', (12, 166, 456, 34), symbol='tabler:chevron-up',
                             size=13, weight=QFont.Medium, inset=190, ms=150)
        self.collapse.ink = secondary()
        self.collapse.icon_size, self.collapse.icon_gap, self.collapse.right_inset = 19.2, 24, 0
        self.collapse.clicked.connect(self.close_comments)
        for button in (self.retry, self.collapse):
            button.hover_ink = BLUE
            button.highlight = QColor(0, 161, 214, 26)
            ButtonOutline(button, 8)

    def select_order(self, button, checked):
        button.hover_ink = None if checked else foreground()

    def retry_comments(self):
        self.retry.clearFocus()
        # Retry replaces the status row, so a pointer still over it re-enters.
        hover = self.retry.hover
        if hover.endValue():
            hover.stop()
            hover.setStartValue(0.)
            hover.start()

    def close_comments(self):
        comment = self.parentWidget().actions[1]
        comment.setFocus(Qt.OtherFocusReason)
        comment.setChecked(False)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            p.fillRect(0, 161, self.width(), 1, QColor(131, 131, 145, 16))


class MomentRepost(MomentFold):
    def __init__(self, card):
        from .bewly_editor import Composer, Publish
        super().__init__(card, 235, 25)
        self.editor = Composer(False, repost=True)
        self.editor.setParent(self)
        self.editor.move(10, 11)
        self.editor.setFixedWidth(460)
        self.editor.tools.setFixedWidth(432)
        self.editor.area.setPlaceholderText('说点什么吧（可选）')
        self.editor.arrange(1.)
        self.editor.setFixedHeight(130)
        label(self.editor.tools, 'Ctrl / ⌘ + Enter', (296, 7, 90, 18), 12, tertiary())
        self.post = Publish(self.editor.tools)
        self.post.setText('转发')
        self.post.move(392, 3)
        # Keep the offline, signed-out state. Neither retry nor the link calls a service.
        error = '#e5484d'
        self.status = label(self, '请先登录，或刷新页面后重试', (12, 146, 456, 18), 13, error)
        self.retry = Item(self, '重试', (12, 169, 456, 32), size=13, inset=8)
        self.retry.ink, self.retry.highlight = error, fill(2)
        self.retry.clicked.connect(self.retry.clearFocus)
        self.link = Item(self, '新建标签页打开', (12, 204, 456, 18), size=13, inset=0)
        self.link.ink, self.link.highlight = error, QColor(Qt.transparent)
        ButtonOutline(self.retry, 8)
        ButtonOutline(self.link)
        self.editor.picker.installEventFilter(self)
        self.editor.area.textChanged.connect(self.fit_editor)

    def fit_editor(self):
        base = self.editor.base_height
        for widget, offset in ((self.status, 16), (self.retry, 39), (self.link, 74)):
            widget.move(12, base+offset)
        expanded = not self.editor.picker.isHidden()
        height = self.editor.picker.geometry().bottom()+1+self.editor.picker_shadow if expanded else base
        self.editor.setFixedHeight(height)
        if expanded:
            self.editor.raise_()
        self.full = max(base+105, height+23)
        if self.opened:
            self.setFixedHeight(self.full)
            self.parentWidget().arrange()

    def eventFilter(self, obj, event):
        if obj == self.editor.picker and event.type() in (QEvent.Show, QEvent.Hide, QEvent.Resize):
            self.fit_editor()
        return False


class MomentFrame(QGraphicsEffect):
    """Keep the outer focus ring and entrance separate from the child button effects."""
    def __init__(self, host):
        super().__init__(host)
        self.entrance = tween(self, 200, self.show_frame, 'ease')
        self.layer = QWidget(host)
        self.layer.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.layer.setGeometry(host.rect())
        self.layer.setAutoFillBackground(True)
        host.setGraphicsEffect(self)
        host.setFocusPolicy(Qt.StrongFocus)
        host.installEventFilter(self)
        self.layer.hide()
        self.setEnabled(False)

    def play(self):
        if self.entrance.duration():
            self.entrance.stop()
            self.show_frame(0.)
            self.entrance.start()

    def show_frame(self, opacity):
        self.layer.setVisible(opacity < 1.)
        if opacity < 1.:
            # Fade against the stage without compositing the nested button effects twice.
            color = QColor(theme.BG)
            color.setAlphaF(1.-opacity)
            palette = self.layer.palette()
            palette.setColor(QPalette.Window, color)
            self.layer.setPalette(palette)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize:
            self.layer.setGeometry(obj.rect())
        elif event.type() == QEvent.FocusIn:
            self.setEnabled(event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason))
        elif event.type() in (QEvent.FocusOut, QEvent.MouseButtonPress):
            self.setEnabled(False)
        return False

    def boundingRectFor(self, rect):
        return rect.adjusted(-6, -6, 6, 6)

    def draw(self, painter):
        area = QRectF(self.layer.rect())
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(BLUE), 2))
        painter.drawRoundedRect(area.adjusted(-5, -5, 5, 5), 17, 17)
        painter.restore()
        self.drawSource(painter)


class MomentMore(Item):
    def __init__(self, card):
        super().__init__(card, '', (432, 21, 32, 32), radius=16, inset=4, symbol='mingcute:more-2-line')
        self.kind = 'secondary'
        self.icon_size = 24
        self.press.setEasingCurve(timing('standard'))
        self.ink, self.hover_ink = secondary(), foreground()
        self.setAccessibleName('更多操作')
        ButtonOutline(self, 16, alpha=255)

    def paintEvent(self, event):
        # Hover controls the icon independently of :active, which lasts until release.
        press = self.press.currentValue()
        self.normal = blend(Qt.transparent, fill(3), press)
        self.highlight = blend(fill(2), fill(3), press)
        super().paintEvent(event)


class Moment(Surface):
    def __init__(self):
        super().__init__(480, 172, border=False)
        self.setCursor(Qt.PointingHandCursor)
        self.face = landscape(90, 90)
        self.avatar = Item(self, '', (16, 19, 36, 36), ms=0)
        self.avatar.setAccessibleName('云间漫游的头像')
        self.avatar.highlight = QColor(Qt.transparent)
        ButtonOutline(self.avatar, 18, alpha=255)
        self.author = Item(self, '云间漫游', (64, 16, 60, 21), inset=0, radius=0, ms=150, weight=QFont.DemiBold)
        self.author.highlight = QColor(Qt.transparent)
        self.author.hover_ink = BLUE
        ButtonOutline(self.author, alpha=255)
        stamp = label(self, '刚刚', (64, 41, 356, 17), 12, tertiary())
        body = label(self, '山巅遇见的日落', (16, 90, 448, 24), color=secondary())
        stamp.setContentsMargins(0, 0, 0, 2)
        body.setContentsMargins(0, 0, 0, 1)
        self.lines = []
        for line, font in ((self.author, ui_font(15, QFont.DemiBold)), (stamp, ui_font(12)), (body, ui_font(15))):
            metrics = QFontMetricsF(font)
            stops = [line.x()+metrics.horizontalAdvance(line.text()[:i]) for i in range(len(line.text())+1)]
            self.lines.append((line, stops))
        self.anchor = self.caret = (0, 0)
        self.more = MomentMore(self)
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
        for part in (self, self.author, self.avatar, self.more, *self.actions):
            part.installEventFilter(self)
        self.comments = MomentComments(self)
        self.repost = MomentRepost(self)
        self.actions[0].clicked.connect(self.toggle_repost)
        self.actions[1].toggled.connect(self.toggle_comments)

    def text_position(self, point):
        for row, (line, stops) in enumerate(self.lines):
            if point.y() < line.y()+line.height():
                return row, min(range(len(stops)), key=lambda i: abs(stops[i]-point.x()))
        return len(self.lines), 0

    def eventFilter(self, obj, event):
        # The browser lets a drag select across the author, timestamp and body.
        if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            # The menu trigger follows the timestamp in document order.
            point = obj.mapTo(self, event.position())
            self.anchor = self.caret = (2, 0) if obj is self.more else self.text_position(point)
        elif event.type() == QEvent.MouseMove and event.buttons() & Qt.LeftButton:
            self.caret = self.text_position(obj.mapTo(self, event.position()))
        else:
            return False
        self.update()
        return obj is self

    def toggle_comments(self, opened):
        if opened:
            self.repost.expand(False)
        self.comments.expand(opened)

    def toggle_repost(self):
        self.actions[1].setChecked(False)
        self.repost.expand(not self.repost.opened)
        if self.repost.opened:
            self.repost.editor.area.setFocus(Qt.OtherFocusReason)

    def arrange(self):
        self.repost.move(0, 172)
        self.comments.move(0, 172+self.repost.height())
        self.setFixedHeight(172+self.repost.height()+self.comments.height())
        self.parentWidget().setFixedHeight(self.height())

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            picture(p, QRectF(16, 19, 36, 36), self.face, 18)
            start, end = sorted((self.anchor, self.caret))
            if start != end:
                selection = QColor('#9dd2ec' if theme.is_light() else '#27617b')
                for row, (line, stops) in enumerate(self.lines):
                    if start[0] <= row <= end[0]:
                        left = stops[start[1] if row == start[0] else 0]
                        right = stops[end[1] if row == end[0] else -1]
                        p.fillRect(QRectF(left, line.y(), right-left, line.height()), selection)
            p.setPen(QPen(QColor(131, 131, 145, 16), 1))
            p.drawLine(0, 130, 480, 130)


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
        start = self.bar.value()
        if start == target:
            return
        if self.slide.duration():
            # The browser scrolls a quarter of this menu in ~110 ms and the full 172 px in ~200 ms.
            remaining = abs(target-start)/self.bar.maximum()
            self.slide.setDuration(round(20+180*remaining**.5))
        self.slide.setStartValue(float(start))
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
        else:
            card.more.ink = foreground()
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
        if isinstance(trigger, MomentMore):
            trigger.ink = secondary()
        trigger.setFocus(Qt.BacktabFocusReason if isinstance(trigger, MomentMore) and self.keyboard
                         else Qt.PopupFocusReason)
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
            if isinstance(self.parentWidget().card, Moment):
                self.keyboard = True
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
        if not video:
            self.frame = MomentFrame(self)
            self.trigger = Action('演示动态入场')
            self.trigger.setParent(self)
            self.trigger.clicked.connect(self.frame.play)
        self.popup = CardMenu(self, video)
        self.card.more.clicked.connect(self.popup.display)
        self.card.installEventFilter(self)
        if video:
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
