"""Hover and press feedback for the vertical BewlyCat dock preview."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from ddm import theme
from .bewly_icons import ThemeSymbol
from .bewly_motion import (Action, blend, dot_shadow, foreground, move, popover_shadow, sample,
                           timing, tween, ui_font)
from .bewly_parts import icon


class DockButton(Action):
    def __init__(self, parent, title, name, duration, y):
        super().__init__('', kind='dock', ms=300)
        self.setParent(parent)
        self.name = name
        self.sky = ThemeSymbol(self) if name == 'moon' else None
        self.setAccessibleName(title)
        self.setFixedSize(48, 48)
        self.setFocusPolicy(Qt.TabFocus)
        self.move(parent.left+3, round(y))
        self.center = QPointF(24.45, 24+y-round(y))
        self.hover.setEasingCurve(timing('press'))
        self.tint = tween(self, 300, lambda _: parent.update(), 'ease')
        self.tint.setEndValue(0.)
        self.hover.valueChanged.connect(lambda _: parent.update())
        self.press.valueChanged.connect(lambda _: parent.update())
        self.tip = tween(self, 600, lambda _: parent.update(), 'ease')
        self.tip.setEndValue(0.)
        self.pulse = tween(self, duration, lambda _: self.update(), 'linear')
        if name == 'general':
            self.pulse.setEasingCurve(timing('out'))
            self.pulse.setEndValue(0.)
        self.rebound = tween(self, 320, lambda _: self.update(), 'linear')
        self.clicked.connect(self.replay)

    def replay(self):
        self.pulse.stop()
        self.rebound.stop()
        self.rebound.start()

    def show_tip(self, show):
        # The tooltip waits before entering. Leaving interrupts the wait immediately.
        if self.tip.duration():
            value = self.tip.currentValue()
            self.tip.stop()
            self.tip.setStartValue(value)
            self.tip.setEndValue(value)
            self.tip.setDuration(600 if show else 300)
            self.tip.setEasingCurve(timing('ease', .5 if show else 0))
        move(self.tip, show)

    def enterEvent(self, event):
        super().enterEvent(event)
        move(self.tint, 1)
        self.show_tip(True)
        if self.sky:
            self.sky.hover(True)
            if not theme.is_light():
                move(self.parentWidget().glow, 1)
        elif self.name == 'general':
            move(self.pulse, 1)
        else:
            self.pulse.stop()
            self.pulse.start()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        move(self.tint, 0)
        if self.sky:
            self.sky.hover(False)
            move(self.parentWidget().glow, 0)
        if self.name == 'general':
            move(self.pulse, 0)
        else:
            self.pulse.stop()
        self.show_tip(False)

    def hideEvent(self, event):
        if self.sky:
            self.sky.hover(False)
        super().hideEvent(event)

    def zoom(self):
        hot = 0 if self.sky and not theme.is_light() else self.hover.currentValue()
        return 1+.1*hot-(.1+.1*hot)*self.press.currentValue()

    def shadow(self, p, light):
        # Paint on the parent so the halo can extend beyond the pointer target.
        p.save()
        p.translate(QPointF(self.pos())+self.center)
        p.scale(self.zoom(), self.zoom())
        hot = self.tint.currentValue() if not self.sky or light else 0
        p.setPen(Qt.NoPen)
        circle = QRectF(-19.92, -19.92, 39.84, 39.84)
        outside = QPainterPath()
        outside.addRect(circle.adjusted(-16, -16, 16, 18))
        outside.addEllipse(circle)
        p.setClipPath(outside, Qt.IntersectClip)
        dot_shadow(p, QPointF(), 19.92, 1-hot)
        if hot:
            p.setOpacity(hot)
            popover_shadow(p, circle, 19.92)
            p.setBrush(QColor(131, 131, 145, 77 if light else 51))
            p.drawEllipse(QPointF(), 21.69, 21.69)
        p.restore()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            light = theme.is_light()
            glow = self.parentWidget().glow.currentValue()
            p.translate(self.center)
            hot = self.tint.currentValue()
            if self.sky and not light:
                hot = 0
            if not self.sky:
                p.setOpacity(1-.2*glow)
            scale = self.zoom()
            p.scale(scale, scale)
            p.setPen(Qt.NoPen)
            bg = blend('#73ffffff', '#4d848492', hot) if light else blend('#1a808093', '#66828291', hot)
            if self.sky and glow:
                p.setBrush(QColor(255, 255, 255, round(255*glow)))
                p.drawEllipse(QPointF(-3.54*glow, 1.77*glow), 19.92, 19.92)
                bg = blend(bg, '#1c1f22', glow)
            p.setBrush(bg)
            p.drawEllipse(QPointF(), 19.92, 19.92)
            if self.sky and glow:
                rim = QRadialGradient(3.54, -1.77, 24)
                rim.setColorAt(.5, Qt.transparent)
                rim.setColorAt(1, QColor(144, 168, 246, round(230*glow)))
                p.setBrush(rim)
                p.drawEllipse(QPointF(), 19.92, 19.92)
            else:
                edge = QRadialGradient(0, 0, 19.92)
                edge.setColorAt(.48, Qt.transparent)
                edge.setColorAt(.8, QColor(255, 255, 255, 30 if light else 1))
                edge.setColorAt(1, QColor(255, 255, 255, 98 if light else 12))
                p.setBrush(edge)
                p.drawEllipse(QPointF(), 19.92, 19.92)
            p.setPen(Qt.NoPen)
            t = self.pulse.currentValue() if self.pulse.state() != self.pulse.State.Stopped else 1
            if self.rebound.state() != self.rebound.State.Stopped:
                s = sample(self.rebound.currentValue(), ((0, 1), (.35, .9), (.7, 1.04), (1, 1)), 'press')
                p.scale(s, s)
            if self.name == 'home':
                offset = sample(t, ((0, 0), (.18, 1.5), (.48, -5), (.68, 1.5), (.84, -1.5), (1, 0)))
                p.translate(0, offset)
                sx = sample(t, ((0, 1), (.18, 1.06), (.48, .96), (.68, 1.05), (.84, .99), (1, 1)))
                sy = sample(t, ((0, 1), (.18, .92), (.48, 1.04), (.68, .95), (.84, 1.01), (1, 1)))
                p.scale(sx, sy)
            elif self.name == 'search':
                p.translate(sample(t, ((0, 0), (.2, -2.5), (.45, 2.5), (.7, 3), (1, 0))),
                            sample(t, ((0, 0), (.2, 1.5), (.45, -1.5), (.7, 1), (1, 0))))
                p.rotate(sample(t, ((0, 0), (.2, -10), (.45, 6), (.7, 8), (1, 0))))
            elif self.name == 'tv':
                self.television(p, t)
                return
            elif self.name == 'star':
                p.save()
                spark = sample(t, ((0, 0), (.25, 1), (.55, 1), (.8, .8), (1, 0)), 'out')
                p.setOpacity(p.opacity()*spark)
                p.translate(8, -8)
                size = sample(t, ((0, 0), (.25, 1.1), (.55, 1), (.8, .8), (1, 0)), 'out')
                p.scale(size, size)
                p.rotate(sample(t, ((0, 0), (.25, 45), (.55, 65), (.8, 80), (1, 90)), 'out'))
                p.setPen(QPen(QColor(foreground()), 1.3))
                p.drawLine(-3, 0, 3, 0)
                p.drawLine(0, -3, 0, 3)
                p.restore()
                a = min(1, t*700/550)
                p.rotate(sample(a, ((0, 0), (.3, 10), (.62, -5), (1, 0))))
                s = sample(a, ((0, 1), (.3, 1.2), (.62, .96), (1, 1)))
                p.scale(s, s)
            elif self.name == 'clock':
                p.setPen(QPen(QColor(foreground()), 1.7, Qt.SolidLine, Qt.RoundCap))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(), 7.5, 7.5)
                p.rotate(-360*timing('both').valueForProgress(t))
                p.drawLine(0, -4, 0, 0)
                p.drawLine(0, 0, 3, 2)
                return
            elif self.name == 'watch':
                s = sample(t, ((0, 1), (.4, 1.22), (.7, .96), (1, 1)), 'press')
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(foreground()), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawArc(QRectF(-7.5, -7.5, 15, 15), 42*16, 276*16)
                p.scale(s, s)
                p.drawLine(-2, -3, 4, 0)
                p.drawLine(4, 0, -2, 3)
                p.drawLine(-2, 3, -2, -3)
                return
            elif self.name == 'general':
                p.rotate(180*self.pulse.currentValue())
            elif self.name == 'pinwheel':
                p.rotate(360*timing('both').valueForProgress(t))
            elif self.sky:
                self.sky.paint(p, QPointF(), 19.5, foreground())
                return
            elif self.name == 'edit':
                p.rotate(sample(t, ((0, 0), (.22, -10), (.48, 8), (.72, -4), (1, 0))))
            symbol = {'home': 'mingcute:home-5-line', 'search': 'mingcute:search-2-line',
                      'star': 'mingcute:star-line', 'pinwheel': 'tabler:windmill',
                      'general': 'mingcute:settings-3-line', 'edit': 'mingcute:edit-3-line'}.get(self.name, self.name)
            icon(p, symbol, 0, 0, 19.7, foreground())

    @staticmethod
    def television(p, t):
        c = QColor(foreground())
        p.setPen(QPen(c, 1.6, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(-8, -4, 16, 12), 3, 3)
        p.drawLine(-4, -8, -1, -4)
        p.drawLine(4, -8, 1, -4)
        blink = sample(min(1, t*920/600), ((0, 1), (.55, 1), (.62, .12), (.7, 1), (1, 1)), 'out')
        for x in (-3, 3):
            p.drawLine(QPointF(x, 2-1.5*blink), QPointF(x, 2+1.5*blink))
        for delay, width in ((0, 5), (120, 10)):
            phase = max(0, min(1, (920*t-delay)/800))
            p.setOpacity(sample(phase, ((0, 0), (.3, 1), (1, 0)), 'out'))
            p.drawArc(QRectF(7-width/2, -8-width/2, width, width), -25*16, 84*16)


class Dock(QWidget):
    def __init__(self):
        super().__init__()
        self.left = 100
        self.setFixedSize(173, 528)
        self.glow = tween(self, 300, lambda _: self.update(), 'ease')
        self.glow.setEndValue(0.)
        self.entries = []
        for i, (title, name, ms) in enumerate((
            ('首页', 'home', 600), ('搜索', 'search', 650), ('番剧', 'tv', 920),
            ('收藏', 'star', 700), ('观看历史', 'clock', 650), ('稍后再看', 'watch', 500),
            ('动态', 'pinwheel', 650), ('亮色模式' if theme.is_light() else '暗色模式', 'moon', 400), ('设置', 'general', 400),
            ('编辑 Dock', 'edit', 520),
        )):
            self.entries.append(DockButton(self, title, name, ms, 23.44+46.48*i+(15.04 if i > 6 else 0)))

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            light = theme.is_light()
            sheet = QRectF(self.left, 19.88, 54.89, 488.24)
            popover_shadow(p, sheet, 27.45)
            edge = QColor(131, 131, 145, 46 if light else 41)
            p.setPen(QPen(edge, .89))
            p.setBrush(QColor('#adededf6' if light else '#ad35383c'))
            p.drawRoundedRect(sheet.adjusted(.44, .44, -.44, -.44), 27, 27)
            p.setPen(Qt.NoPen)
            p.setBrush(edge)
            p.drawRoundedRect(QRectF(self.left+17.49, 356.07, 19.92, 1.77), .88, .88)
            for entry in self.entries:
                entry.shadow(p, light)
            p.setFont(ui_font(12, QFont.Medium))
            for entry in self.entries:
                t = entry.tip.currentValue()
                if t > 0:
                    title = entry.accessibleName()
                    w = p.fontMetrics().horizontalAdvance(title)+12
                    rect = QRectF(self.left+1.77-w, entry.y()+entry.center.y()-11.51, w, 23.02)
                    p.setOpacity(t)
                    popover_shadow(p, rect, 6)
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(Qt.black if light else Qt.white))
                    p.drawRoundedRect(rect, 6, 6)
                    p.setPen(QColor('white' if light else 'black'))
                    p.drawText(rect, Qt.AlignCenter, title)
