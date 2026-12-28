"""Episode selection, timeline, creator filters and local feed interactions."""
from PySide6.QtCore import QDateTime, QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter,
                           QPainterPath, QPainterPathStroker, QPen, QRegion)
from PySide6.QtWidgets import QButtonGroup, QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QWidget

from ddm import theme
from .bewly_buttons import ButtonOutline, GroupedAction
from .bewly_inputs import fill
from .bewly_media import landscape, picture
from .bewly_motion import (Action, BLUE, blend, foreground, move, secondary, surface,
                           tertiary, timing, tween, ui_font)
from .bewly_panels import WarningHost
from .bewly_parts import HorizontalStrip, Item, Surface, icon, label


class Episodes(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(368, 40)
        self.buttons = []
        for i in (1, 2, 3, 4, 5, 12):
            b = Item(self, str(i), (304 if i == 12 else 4+(i-1)*52, 4, 44, 32),
                     inset=0, centered=True, size=13, weight=QFont.Medium)
            b.normal, b.highlight = fill(), fill(2)
            b.text_dy = .5
            ButtonOutline(b, 8)
            self.buttons.append(b)
        label(self, '…', (264, 4, 32, 32), color=tertiary(), align=Qt.AlignCenter)


def draw_day_icon(p, day, ink):
    """Draw the seven weekday expressions without shipping the extension's sprite."""
    p.save()
    if day == 1:
        p.translate(34, 42)
        p.rotate(-9)
        p.scale(1.22, 1.22)
    else:
        p.translate(26.5, 48)
    p.translate(-19, -18)
    p.setPen(QPen(ink, 4, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(12, 3, 15, 8)
    p.drawLine(25, 3, 22, 8)
    p.setPen(QPen(ink, 2))
    p.drawRoundedRect(QRectF(1.5, 7, 35, 25), 4.5, 4.5)
    p.setPen(QPen(ink, 1.25, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawRoundedRect(QRectF(4.5, 10, 29, 19), 3, 3)
    for x in (11, 26):
        p.drawArc(QRectF(x-2, 29, 5, 6), 180*16, 180*16)
        if day == 6:
            p.drawEllipse(QPointF(x+.5, 18), 1.9, 1.9)
            p.drawLine(x, 14, x+(2 if x == 11 else -2), 15)
        else:
            p.save()
            p.translate(x+.5, 18)
            if day in (3, 5):
                p.rotate((1 if x == 11 else -1)*(10 if day == 5 else -10))
            p.setBrush(ink)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(-4.35, -1.45, 8.7, 2.9), 1.45, 1.45)
            p.restore()
    if day == 2:
        for x in (26, 28, 30):
            p.drawLine(x, 21, x, 24)
    mouths = ('3', '∀', 'ω', '⌑', '×', '⌃', '∆')
    p.setFont(ui_font(8, QFont.Bold))
    p.drawText(QRectF(13, 19, 12, 10), Qt.AlignCenter, mouths[day])
    p.restore()


class Day(Action):
    def __init__(self, schedule, i, cover):
        super().__init__('云端之旅  第 %d 集' % (6+i), kind='day', ms=300)
        self.hover.setEasingCurve(timing('ease'))
        self.setParent(schedule.widget())
        self.setFocusPolicy(Qt.TabFocus)
        self.setFixedSize(168, 226)
        self.move(40+168*i, 20)
        self.schedule = schedule
        self.day = i
        self.image = cover
        self.lines = []

        # Keep the text in the same reading order for painting and selection.
        def line(x, y, text, color, title=False):
            font = ui_font(24, QFont.Bold) if title else ui_font()
            metrics = QFontMetricsF(font)
            stops = [metrics.horizontalAdvance(text[:k]) for k in range(len(text)+1)]
            self.lines.append((QRectF(x, y, stops[-1], 32 if title else 21), text, font, color, stops))

        today = i == 1
        line(69.38 if today else 60.5, 11.5 if today else 34, '周'+'五六日一二三四'[i],
             foreground() if today else tertiary(), True)
        if today:
            line(124.88, 20.5, '12-', secondary())
            line(69.38, 43, '26', secondary())
        else:
            line(116, 43, f'12-{25+i}', tertiary())
        line(28.25, 96.25, '18:00', BLUE if today else tertiary())
        line(103.25, 128.5, '云端之', foreground())
        line(103.25, 149.5, '旅', foreground())
        line(103.25, 175, f'第 {6+i} 集', BLUE)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.schedule.select(self, event.position(), start=True)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self.schedule.select(self, event.position())
        super().mouseMoveEvent(event)

    def paintEvent(self, event):
        today = self.day == 1
        line = QColor(BLUE) if today else fill(3)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if today:
                p.fillRect(self.rect(), QColor(0, 161, 214, 26))
            else:
                p.fillRect(self.rect(), blend(Qt.transparent, fill(), self.hover.currentValue()))
            draw_day_icon(p, self.day, QColor(foreground() if today else tertiary()))
            p.setPen(Qt.NoPen)
            p.setBrush(line)
            p.drawRoundedRect(QRectF(7.5, 77.25, 153, 4), 2, 2)
            p.drawEllipse(QPointF(8.5, 106.75), 3.75, 3.75)
            p.setPen(QPen(QColor(0, 161, 214, 102) if today else fill(2), 2, Qt.DashLine))
            p.drawLine(QPointF(8.5, 81.25), QPointF(8.5, 196))
            p.setBrush(QColor(0, 161, 214, 26) if today else fill())
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(20.75, 92.5, 53.8, 28.5), 6, 6)
            picture(p, QRectF(20.75, 128.5, 67.5, 67.5), self.image, 6)
            tint = QColor(113, 190, 228, 173) if theme.is_light() else QColor(35, 120, 157, 173)
            for j, (rect, text, font, color, stops) in enumerate(self.lines):
                start, end = self.schedule.highlight(self.day, j, len(text))
                if start < end:
                    p.fillRect(rect.adjusted(stops[start], 0, stops[end]-rect.width(), 0), tint)
                p.setFont(font)
                p.setPen(QColor(color))
                p.drawText(rect, Qt.AlignVCenter | Qt.TextDontClip, text)


class Schedule(HorizontalStrip):
    def __init__(self):
        super().__init__(920, 281, 168*7+40, 204)
        self.anchor = self.edge = (0, 0, 0)
        # The source uses an ordinary square img with no object-fit crop.
        cover = landscape(640, 360).scaled(136, 136, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self.days = [Day(self, i, cover) for i in range(7)]

    def select(self, origin, point, start=False):
        index = min(len(self.days)-1, max(0, origin.day+int(point.x()//origin.width())))
        day = self.days[index]
        x, y = origin.x()+point.x()-day.x(), point.y()
        if x < 89 and y >= 128:
            # A drag ending on the cover stops at the start of that episode's title.
            pos = (index, len(day.lines)-3, 0)
        else:
            def distance(j):
                rect = day.lines[j][0]
                return abs(rect.center().y()-y)+max(0, rect.left()-x, x-rect.right())*.35
            j = min(range(len(day.lines)), key=distance)
            rect, _, _, _, stops = day.lines[j]
            k = min(range(len(stops)), key=lambda k: abs(rect.x()+stops[k]-x))
            pos = (index, j, k)
        self.edge = pos
        if start:
            self.anchor = pos
        for col in self.days:
            col.update()

    def highlight(self, day, line, length):
        a, b = sorted((self.anchor, self.edge))
        key = (day, line)
        if not a[:2] <= key <= b[:2]:
            return 0, 0
        return a[2] if key == a[:2] else 0, b[2] if key == b[:2] else length


class Author(Action):
    def __init__(self, parent, i, title):
        super().__init__(title, kind='author')
        self.setParent(parent)
        self.index = i
        self.setFixedSize(72, 76)
        self.setCheckable(True)
        self.face = landscape(90, 90) if i >= 2 else None
        self.unread = i in (2, 5)
        self.reset_wanted = False
        if i == 1:
            self.pressed.connect(self.remember_wanted)
        self.clicked.connect(self.read)

    def remember_wanted(self):
        self.reset_wanted = self.isChecked()

    def read(self):
        if self.reset_wanted:
            self.group().button(0).setChecked(True)
        self.unread = False
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            hot, on = self.hover.currentValue(), self.choice.currentValue()
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(0, 161, 214, round(255*max(hot, on))), 2))
            p.drawEllipse(QPointF(36, 28), 27, 27)
            p.setPen(Qt.NoPen)
            if self.face:
                picture(p, QRectF(12, 4, 48, 48), self.face, 24)
                if self.unread:
                    p.setBrush(QColor('#fb7299'))
                    p.setPen(QPen(QColor('#35383c' if not theme.is_light() else '#fff'), 2))
                    p.drawEllipse(QPointF(56, 8), 5, 5)
            else:
                p.setBrush(blend(QColor(0, 161, 214, 51), BLUE, max(hot, on)))
                p.drawEllipse(QPointF(36, 28), 24, 24)
                symbol = 'tabler:star' if self.index else 'tabler:windmill'
                if self.isChecked():
                    symbol += '-filled'
                icon(p, symbol, 36, 28, 22, blend(BLUE, 'white', max(hot, on)))
            p.setPen(blend(secondary(), BLUE, max(hot, on)))
            p.setFont(ui_font(12, QFont.Medium))
            p.drawText(QRectF(0, 56, 72, 16), Qt.AlignCenter, self.text())
            if self.property('focusRing'):
                p.setPen(QPen(QColor(BLUE), 2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(QRectF(1, 1, 70, 74), 8, 8)


class Authors(Surface):
    def __init__(self):
        super().__init__(456, 108, border=False)
        self.group = QButtonGroup(self)
        self.window_area = QWidget(self)
        self.window_area.setGeometry(172, 16, 268, 76)
        self.strip = QWidget(self.window_area)
        self.strip.setFixedSize(300, 76)
        self.edge = QGraphicsOpacityEffect(self.window_area)
        self.edge.setOpacity(1.)
        self.edge.setEnabled(False)
        self.window_area.setGraphicsEffect(self.edge)
        self.shade = tween(self, 150, self.shade_left)
        self.shade.setEndValue(0.)
        for i, name in enumerate(('全部动态', '想看', '云间漫游', '林间小川', '晴空摄影', '云朵插画')):
            b = Author(self if i < 2 else self.strip, i, name)
            b.move(16+76*i if i < 2 else 76*(i-2), 16 if i < 2 else 0)
            self.group.addButton(b, i)
        self.group.button(0).setChecked(True)
        self.scroll = tween(self, 77, self.position, 'scroll', delay=3)
        self.fade = tween(self, 150, self.reveal)
        self.hovered = False
        self.arrows = []
        for x, direction, name in ((176, 'left', '向左'), (408, 'right', '向右')):
            b = Item(self, '', (x, 40, 28, 28), symbol=direction, radius=14, inset=4, ms=150)
            b.setAccessibleName(name)
            b.setFocusPolicy(Qt.StrongFocus)
            b.setProperty('outerFocus', True)
            b.highlight = QColor('#c5c6c8' if theme.is_light() else '#5a5c61')
            shadow = QGraphicsDropShadowEffect(b)
            shadow.setOffset(0, 2)
            shadow.setBlurRadius(8)
            shadow.setColor(QColor(0, 0, 0, 31))
            b.setGraphicsEffect(shadow)
            b.clicked.connect(lambda _, end=direction == 'right': move(self.scroll, end))
            self.arrows.append(b)
        for b in self.group.buttons()+self.arrows:
            b.installEventFilter(self)
        self.scroll.setEndValue(0.)
        self.fade.setEndValue(0.)
        self.reveal(0)

    def position(self, t):
        self.strip.move(-round(32*t), 0)
        if self.shade.endValue() != (self.strip.x() < -1):
            move(self.shade, self.strip.x() < -1)
        self.reveal(self.fade.currentValue())

    def shade_left(self, t):
        # Even a fully opaque gradient re-rasterizes the avatar labels at fractional DPI.
        self.edge.setEnabled(t > 0)
        if not t:
            return
        mask = QLinearGradient(0, 0, 32, 0)
        mask.setColorAt(0, QColor(0, 0, 0, round(255*(1-t))))
        mask.setColorAt(1, Qt.black)
        self.edge.setOpacityMask(QBrush(mask))

    def reveal(self, t):
        for i, b in enumerate(self.arrows):
            b.setVisible(t > 0 and (self.strip.x() > -31 if i else self.strip.x() < -1))
            b.normal = blend(Qt.transparent, '#dfe0e1' if theme.is_light() else '#484b50', t)
            b.ink = blend(Qt.transparent, foreground(), t)
            b.update()

    def enterEvent(self, event):
        self.hovered = True
        move(self.fade, 1)

    def leaveEvent(self, event):
        self.hovered = False
        if not any(b.hasFocus() for b in self.group.buttons()+self.arrows):
            move(self.fade, 0)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.FocusIn, QEvent.FocusOut):
            focused = event.type() == QEvent.FocusIn
            obj.setProperty('focusRing', focused and event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason))
            obj.update()
            if not self.hovered:
                move(self.fade, focused)
        return super().eventFilter(obj, event)

    def wheelEvent(self, event):
        move(self.scroll, event.angleDelta().y() < 0)
        event.accept()


class VoteOption(GroupedAction):
    def __init__(self, parent, title, y):
        super().__init__(title, kind='vote', ms=200)
        self.setParent(parent)
        self.setCheckable(True)
        ButtonOutline(self, 8, alpha=255)
        self.setFixedSize(346, 40)
        self.move(16, y)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            t = max(self.hover.currentValue(), self.choice.currentValue())
            bg = QColor('white' if theme.is_light() else '#1c1f22')
            p.setPen(QPen(blend(Qt.transparent, BLUE, t), 1))
            p.setBrush(blend(bg, QColor(0, 161, 214, 26), t))
            p.drawRoundedRect(QRectF(.5, .5, 345, 39), 8, 8)
            p.setPen(QColor(foreground()))
            p.setFont(ui_font(13))
            p.drawText(QRectF(13, .5, 296, 40), Qt.AlignVCenter, self.text())
            chosen = self.isChecked()
            p.setPen(QPen(QColor(BLUE) if chosen else fill(2), 4 if chosen else 1))
            p.setBrush(bg)
            r = 6 if chosen else 7.5
            p.drawEllipse(QPointF(325, 20), r, r)


class Vote(WarningHost):
    def __init__(self):
        super().__init__('登录后才能参与投票')
        self.setFixedSize(378, 356)
        self.panel = Surface(378, 228, 12, fill().name(QColor.HexArgb), False, self)
        self.panel.move(0, 64)
        label(self.panel, '下一期想看什么？', (16, 16, 346, 21), weight=QFont.Medium)
        self.group = QButtonGroup(self)
        for i, name in enumerate(('雪山', '海岸')):
            self.group.addButton(VoteOption(self.panel, name, 50+48*i), i)
        self.deadline = label(self.panel, '', (16, 150, 286, 15), 12, tertiary())
        self.clock = QTimer(self, interval=60000)
        self.clock.timeout.connect(self.countdown)
        self.countdown()
        self.clock.start()
        label(self.panel, '进行中', (320, 150, 42, 15), 12, tertiary(), align=Qt.AlignVCenter | Qt.AlignRight)
        self.submit = Action('投票', True)
        self.submit.setParent(self.panel)
        self.submit.setFixedWidth(346)
        self.submit.move(16, 178)
        ButtonOutline(self.submit, 8, alpha=255)
        self.submit.setEnabled(False)
        self.group.buttonClicked.connect(lambda _: self.submit.setEnabled(True))
        self.submit.clicked.connect(self.show_warning)

    def countdown(self):
        minutes = max(0, (2140000000-QDateTime.currentSecsSinceEpoch()+59)//60)
        days, rest = divmod(minutes, 1440)
        hours, minutes = divmod(rest, 60)
        remaining = ''.join(f'{n}{unit}' for n, unit in ((days, '天'), (hours, '小时'), (minutes, '分钟')) if n)
        self.deadline.setText('100 人参与'+(f' · {remaining}后截止' if remaining else ''))


class BranchToggle(Action):
    def __init__(self, parent):
        super().__init__('', kind='branch')
        self.setParent(parent)
        self.setCheckable(True)
        self.move(27, 30)
        self.keyboard_focus = False
        self.set_branch(False)

    def set_branch(self, hidden):
        self.setAccessibleName('展开此评论及回复' if hidden else '收起此评论及回复')
        self.setFixedSize(24, 24 if hidden else 109)
        self.path = QPainterPath(QPointF(12, 0))
        self.path.lineTo(12, 24 if hidden else 88)
        if not hidden:
            for y in (32, 88):
                self.path.moveTo(12, y)
                self.path.arcTo(QRectF(12, y-9, 18, 18), 180, 90)
        # The original SVG uses a transparent 24 px hit stroke along the entire branch.
        stroke = QPainterPathStroker()
        stroke.setWidth(24)
        stroke.setCapStyle(Qt.FlatCap)
        self.setMask(QRegion(stroke.createStroke(self.path).toFillPolygon().toPolygon(), Qt.WindingFill))
        self.update()

    def focusInEvent(self, event):
        self.keyboard_focus = event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        super().focusInEvent(event)

    def mousePressEvent(self, event):
        self.keyboard_focus = False
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.keyboard_focus = True
            self.click()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            ink = blend(QColor(148, 153, 160, 71), BLUE, self.hover.currentValue())
            p.setPen(QPen(ink, 2, Qt.SolidLine, Qt.FlatCap, Qt.RoundJoin))
            p.drawPath(self.path)
            if self.hasFocus() and self.keyboard_focus:
                p.setPen(QPen(QColor(BLUE), 2))
                p.drawEllipse(QPointF(12, 12), 10, 10)
            p.setPen(QPen(ink, 2, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(QColor(surface()))
            p.drawEllipse(QPointF(12, 12), 6, 6)
            p.drawLine(9, 12, 15, 12)
            if self.isChecked():
                p.drawLine(12, 9, 12, 15)


class Comments(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(470, 168)
        self.face = landscape(90, 90)
        self.toggle = BranchToggle(self)
        self.toggle.toggled.connect(self.collapse)

    def collapse(self, hidden):
        self.toggle.set_branch(hidden)
        self.setFixedHeight(56 if hidden else 168)
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setFont(ui_font())
            p.setPen(QColor(foreground()))
            for i, text in enumerate(('云间漫游 风景真好', '林间小川 谢谢', '晴空摄影 喜欢')):
                x, y = (48 if i else 24), i*56
                picture(p, QRectF(x, y, 30, 30), self.face, 15)
                p.drawText(QRectF(x+30, y-1.5, 348, 30), Qt.AlignVCenter, text)


def feed(n):
    return {60: Episodes, 61: Schedule, 63: Authors, 70: Vote, 71: Comments}[n]()
