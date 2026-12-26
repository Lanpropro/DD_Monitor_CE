"""Interactive toolbar, segment and colour samples for the BewlyCat catalogue."""
from math import pi, sin

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QGraphicsEffect, QWidget

from ddm import motion, theme
from ddm.settings_material import segment_motion_enabled
from .bewly_icons import draw_confirm, draw_icon, draw_up
from .bewly_inputs import fill
from .bewly_media import landscape
from .bewly_motion import (Action, BLUE, blend, dot_shadow, foreground, move, popover_shadow, sample,
                           secondary, timing, tween, ui_font)


def glass():
    return QColor(255, 255, 255, 173) if theme.is_light() else QColor(53, 56, 60, 173)


def glyph(p, name, center, size, color):
    """Draw the local reference icon or a gallery-specific vector."""
    if name.startswith(('mingcute:', 'solar:', 'tabler:', 'channels:')):
        draw_icon(p, name, center, size, color)
        return
    p.save()
    p.translate(center)
    p.scale(size/24, size/24)
    p.translate(-12, -12)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(color), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)

    def line(*coords):
        p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in coords]))

    if name == 'filter':
        for i in range(3):
            p.drawLine(4+3*i, 6+6*i, 20-3*i, 6+6*i)
    elif name == 'arrow':
        line((5, 11), (12, 4), (19, 11))
    elif name == 'refresh':
        p.drawArc(QRectF(3, 3, 18, 18), 40*16, 307*16)
        line((20, 3), (20, 9), (14, 9))
    elif name == 'watch':
        p.drawArc(QRectF(2, 2, 20, 20), 42*16, 276*16)
        line((10, 7), (10, 17), (19, 12), (10, 7))
    elif name == 'search':
        p.drawEllipse(QPointF(10.5, 10.5), 7.5, 7.5)
        p.drawLine(16, 16, 21, 21)
    elif name == 'home':
        line((2, 11), (12, 3), (22, 11))
        line((5, 10), (5, 21), (19, 21), (19, 10))
        p.drawEllipse(10, 12, 4, 4)
    elif name == 'star':
        line((12, 2), (15, 8), (22, 9), (17, 14), (18, 21), (12, 18),
             (6, 21), (7, 14), (2, 9), (9, 8), (12, 2))
    elif name == 'tv':
        line((7, 2), (11, 6), (15, 2))
        p.drawRoundedRect(QRectF(2, 6, 20, 15), 4, 4)
        p.drawLine(8, 12, 8, 15)
        p.drawLine(16, 12, 16, 15)
    elif name == 'pinwheel':
        for i in range(4):
            p.drawArc(QRectF(8, 2, 8, 8), 0, 180*16)
            line((16, 6), (16, 12), (12, 12))
            p.translate(12, 12)
            p.rotate(90)
            p.translate(-12, -12)
    elif name in ('left', 'right', 'down'):
        p.translate(12, 12)
        p.rotate({'left': 180, 'right': 0, 'down': 90}[name])
        line((-3, -6), (3, 0), (-3, 6))
    elif name == 'clock':
        p.drawEllipse(3, 3, 18, 18)
        line((12, 7), (12, 12), (16, 14))
    elif name == 'tick':
        line((4, 12), (10, 18), (20, 6))
    elif name in ('external', 'copy', 'drawer'):
        p.setPen(Qt.NoPen)
        tone = QColor(color)
        tone.setAlpha(115)
        p.setBrush(tone)
        p.drawRoundedRect(QRectF(3, 5, 16, 16), 4, 4)
        p.setPen(QPen(QColor(color), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if name == 'external':
            p.drawLine(11, 11, 19, 3)
            line((14, 3), (19, 3), (19, 8))
        else:
            p.setBrush(QColor(color))
            if name == 'copy':
                p.drawRoundedRect(QRectF(7, 8, 13, 14), 3, 3)
            else:
                p.drawRoundedRect(QRectF(3, 9, 18, 11), 3, 3)
                p.setPen(QPen(tone.darker(220), 2))
                line((10, 15), (12, 13), (14, 15))
    elif name == 'settings':
        for _ in range(8):
            p.drawLine(12, 2, 12, 6)
            p.translate(12, 12)
            p.rotate(45)
            p.translate(-12, -12)
        p.drawEllipse(5, 5, 14, 14)
        p.drawEllipse(10, 10, 4, 4)
    elif name == 'block':
        p.drawEllipse(7, 2, 7, 7)
        p.drawArc(QRectF(3, 13, 15, 10), 45*16, 145*16)
        p.drawEllipse(14, 13, 8, 8)
        p.drawLine(15, 14, 21, 20)
    elif name == 'edit':
        line((11, 4), (4, 4), (4, 20), (20, 20), (20, 13))
        p.drawLine(10, 14, 20, 4)
    elif name == 'close':
        p.drawLine(5, 5, 19, 19)
        p.drawLine(19, 5, 5, 19)
    elif name == 'reply':
        path = QPainterPath(QPointF(3, 19))
        path.cubicTo(5, 11, 7, 8, 14, 8)
        for x, y in [(14, 4), (21, 11), (14, 18), (14, 14)]:
            path.lineTo(x, y)
        path.quadTo(8, 14, 3, 19)
        p.drawPath(path)
    elif name == 'comment':
        path = QPainterPath(QPointF(5, 16))
        path.cubicTo(-2, 1, 22, 0, 21, 12)
        path.cubicTo(21, 18, 15, 22, 8, 19)
        path.lineTo(3, 20)
        path.closeSubpath()
        p.drawPath(path)
    elif name == 'like':
        p.drawRoundedRect(QRectF(3, 11, 5, 9), 1, 1)
        line((8, 11), (11, 8), (12, 4), (15, 4), (16, 6), (15, 10),
             (20, 10), (21, 12), (19, 19), (17, 20), (10, 20), (8, 18))
    elif name == 'trash':
        line((4, 6), (20, 6))
        line((9, 6), (10, 3), (14, 3), (15, 6))
        line((6, 6), (7, 20), (17, 20), (18, 6))
        for x in (10, 14):
            line((x, 10), (x, 16))
    elif name == 'picture':
        p.drawRoundedRect(QRectF(3, 3, 18, 18), 3, 3)
        line((4, 17), (9, 12), (14, 17), (17, 14), (20, 17))
        p.drawEllipse(14, 6, 3, 3)
    elif name == 'smile':
        p.drawEllipse(3, 3, 18, 18)
        p.drawPoint(9, 10)
        p.drawPoint(15, 10)
        p.drawArc(8, 10, 8, 7, 210*16, 120*16)
    else:
        p.setFont(ui_font(19, QFont.Medium))
        p.drawText(QRectF(0, -1, 24, 24), Qt.AlignCenter, name)
    p.restore()


class FloatingShadow(QGraphicsEffect):
    def boundingRectFor(self, rect):
        return rect.adjusted(-10, -5, 10, 16)

    def draw(self, painter):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(24, 24)
        scale = self.parent().zoom()
        painter.scale(scale, scale)
        popover_shadow(painter, QRectF(-20, -20, 40, 40), 20)
        painter.restore()
        self.drawSource(painter)


class Tool(Action):
    def __init__(self, name, title, kind='tool'):
        ms = 300 if kind in ('float', 'dialog') else 200 if kind in ('filter', 'composer') else 150
        super().__init__('', kind=kind, ms=ms)
        self.name = name
        self.setAccessibleName(title)
        self.setFixedSize(*{'float': (48, 48), 'filter': (34, 34),
                            'footer': (138, 41)}.get(kind, (26, 26)))
        if kind == 'shortcut':
            self.hover.setDuration(0)
            self.hover.setEndValue(0.)
        if kind == 'dialog':
            self.hover.setEasingCurve(timing('ease'))
        if kind == 'float':
            self.setGraphicsEffect(FloatingShadow(self))
            self.tint = tween(self, 300, lambda _: self.update(), 'ease')
            self.tint.setEndValue(0.)
            self.hover.setEasingCurve(timing('press'))
            self.pulse = tween(self, 600 if name == 'refresh' else 450, lambda _: self.update(),
                               'both' if name == 'refresh' else 'linear')
            if name == 'up':
                self.stroke = tween(self, 400, lambda _: self.update(), 'linear')
                self.stroke.start()
            self.clicked.connect(self.replay)
        self.setCheckable(kind in ('filter', 'footer'))
        self.setFocusPolicy(Qt.TabFocus)

    def zoom(self):
        return 1+.1*self.hover.currentValue()-.2*self.press.currentValue()

    def enterEvent(self, event):
        super().enterEvent(event)
        if self.kind == 'float':
            move(self.tint, 1)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self.kind == 'float':
            move(self.tint, 0)

    def replay(self):
        self.pulse.stop()
        self.pulse.start()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            center = QRectF(self.rect()).center()
            hot, checked = self.hover.currentValue(), self.choice.currentValue()
            intensity = max(hot, checked)
            ink = blend(secondary(), BLUE, intensity)
            p.setPen(Qt.NoPen)
            if self.kind == 'float':
                p.translate(center)
                k = self.zoom()
                p.scale(k, k)
                p.translate(-center)
                hover_color = '#add9d9d9' if theme.is_light() else '#ad383b3f'
                p.setBrush(blend(glass(), hover_color, self.tint.currentValue()))
                p.setPen(QPen(QColor(131, 131, 145, 41), 1))
                p.drawEllipse(center, 19.5, 19.5)
                if theme.is_light():
                    edge = QRadialGradient(center, 19)
                    edge.setColorAt(.48, Qt.transparent)
                    edge.setColorAt(.8, QColor(255, 255, 255, 30))
                    edge.setColorAt(1., QColor(255, 255, 255, 83))
                    p.setPen(Qt.NoPen)
                    p.setBrush(edge)
                    p.drawEllipse(center, 19, 19)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(255, 255, 255, 61 if theme.is_light() else 15), 1))
                p.drawEllipse(center, 18.5, 18.5)
                t = self.pulse.currentValue()
                p.translate(center)
                if self.name == 'refresh':
                    p.rotate(360*t)
                    glyph(p, 'tabler:reload', QPointF(), 21.25, foreground())
                else:
                    p.translate(0, sample(t, ((0, 0), (.35, -4), (.65, 1), (1, 0)), 'out'))
                    draw_up(p, QPointF(), 21.25, foreground(), 400*self.stroke.currentValue())
            elif self.kind == 'composer':
                bg = fill()
                bg.setAlpha(round(bg.alpha()*hot))
                p.setBrush(blend(bg, QColor(0, 161, 214, 51), checked))
                p.drawEllipse(QRectF(self.rect()))
                glyph(p, self.name, center, 16, blend(blend(secondary(), foreground(), hot), BLUE, checked))
            elif self.kind == 'shortcut':
                bg = fill(2)
                bg.setAlpha(round(bg.alpha()*hot))
                p.setBrush(bg)
                p.drawRoundedRect(self.rect(), 3.75, 3.75)
                glyph(p, self.name, center, 18, foreground())
            elif self.kind == 'dialog':
                light = theme.is_light()
                rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
                # The original blurs and saturates the header under both fills.
                p.setBrush(QColor('#eaeaff' if light else '#303643'))
                p.drawRoundedRect(rect, 8, 8)
                p.setBrush(blend(glass() if light else fill(), QColor(0, 162, 215, 77), hot))
                p.setPen(QPen(QColor(133, 133, 144, 46) if light else QColor(131, 131, 143, 41), 1))
                p.drawRoundedRect(rect, 8, 8)
                p.setBrush(Qt.NoBrush)
                for i in range(1, 8):
                    p.setPen(QPen(QColor(255, 255, 255, 13*(8-i) if light else 8-i), 1))
                    p.drawRoundedRect(rect.adjusted(i, i, -i, -i), 8-i, 8-i)
                p.setPen(QPen(blend(foreground(), BLUE, hot), 1.6, Qt.SolidLine, Qt.FlatCap))
                for dy in (-5, 5):
                    p.drawLine(center-QPointF(5, dy), center+QPointF(5, dy))
            elif self.kind == 'remove':
                p.setOpacity(self.fade.currentValue())
                p.setBrush(QColor(15, 19, 25, round(184+36*hot)))
                p.drawEllipse(center, 12, 12)
                glyph(p, 'tabler:x', center, 19, 'white')
            elif self.kind == 'filter':
                enabled = self.filter_switch.isChecked()
                checked = max(checked, self.filter_switch.color.currentValue())
                p.setBrush(glass())
                p.drawEllipse(center, 17, 17)
                p.setBrush(blend(QColor(131, 131, 145, round(fill().alpha()*hot)),
                                 QColor(0, 161, 214, 51), checked))
                p.drawEllipse(center, 13, 13)
                glyph(p, 'mingcute:filter-2-fill' if enabled else 'mingcute:filter-2-line',
                      center, 16, blend(blend(secondary(), foreground(), hot), BLUE, checked))
            elif self.kind == 'footer':
                p.setBrush(QColor(0, 161, 214, round(26*hot)))
                p.drawRect(self.rect())
                if self.name != 'reply':
                    p.setPen(QPen(QColor(131, 131, 145, 16), 1))
                    p.drawLine(0, 0, 0, self.height())
                p.setFont(ui_font(13))
                w = p.fontMetrics().horizontalAdvance(self.text())
                x = (self.width()-w-21)/2
                glyph(p, self.name, QPointF(x+8, center.y()), 16, ink)
                p.setPen(ink)
                p.drawText(QRectF(x+21, 0, w+2, self.height()), Qt.AlignVCenter, self.text())
            else:
                bg = fill()
                bg.setAlpha(round(bg.alpha()*hot))
                p.setBrush(bg)
                p.drawRoundedRect(self.rect(), 6, 6)
                glyph(p, self.name, center, 19, foreground())
            if self.hasFocus() and not self.underMouse() and self.focusPolicy() != Qt.NoFocus:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(0, 161, 214, 102), 2))
                p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)


class WatchLater(Action):
    """Cover action, with local confirmation only in the signed-in example."""
    def __init__(self, host, x, y, *, signed_in=False):
        super().__init__('', kind='cover', ms=200)
        self.setParent(host)
        self.setFixedSize(32, 32)
        self.move(x, y)
        self.setAccessibleName('添加到稍后再看')
        self.setCheckable(signed_in)
        self.setFocusPolicy(Qt.TabFocus if signed_in else Qt.StrongFocus)
        self.focus_ring = False
        self.reveal = tween(self, 200, lambda _: self.update())
        self.hint = tween(self, 150, lambda _: host.update(), 'ease', delay=33)
        self.reveal.setEndValue(0.)
        self.hint.setEndValue(0.)
        self.stroke = tween(self, 400, lambda _: self.update(), 'linear')
        self.toggled.connect(self.confirm)

    def confirm(self, on):
        self.stroke.stop()
        if on:
            self.stroke.start()
        self.setAccessibleName('已添加到稍后再看' if on else '添加到稍后再看')
        self.parentWidget().update()

    def enterEvent(self, event):
        super().enterEvent(event)
        move(self.hint, 1)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        move(self.hint, 0)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focus_ring = event.reason() != Qt.MouseFocusReason
        self.parentWidget().update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.parentWidget().update()

    def paintEvent(self, event):
        hot = self.hover.currentValue()
        t = max(self.reveal.currentValue(), hot, float(self.isChecked() or self.hasFocus()))
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setOpacity(t)
            p.translate(16, 16)
            p.scale(.78+.22*t, .78+.22*t)
            p.setPen(Qt.NoPen)
            base = QColor(0, 0, 0, 158+round(41*hot))
            p.setBrush(blend(base, blend(BLUE, '#007eaa', hot), self.choice.currentValue()))
            p.drawRoundedRect(QRectF(-16, -16, 32, 32), 8, 8)
            if self.isChecked():
                draw_confirm(p, QPointF(), 24, 'white', 400*self.stroke.currentValue())
            else:
                draw_icon(p, 'mingcute:carplay-line', QPointF(), 24, 'white')

    def paint_overlay(self, p, width):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if self.hasFocus() and self.focus_ring:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(Qt.white, 2))
            p.drawRoundedRect(QRectF(width-39, 1, 38, 38), 11, 11)
        if self.hint.currentValue():
            p.setOpacity(self.hint.currentValue())
            p.setPen(Qt.NoPen)
            p.setBrush(Qt.black)
            w = 120 if self.isChecked() else 107
            tip = QRectF(width-w-4, 44, w, 26)
            p.drawRoundedRect(tip, 6, 6)
            p.setPen(Qt.white)
            p.setFont(ui_font(13, QFont.Medium))
            p.drawText(tip, Qt.AlignCenter, self.accessibleName())
        p.restore()


class Cover(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(360, 203)
        self.picture = landscape(640, 360)
        self.watch = WatchLater(self, 324, 4, signed_in=True)

    def enterEvent(self, e):
        move(self.watch.reveal, 1)

    def leaveEvent(self, e):
        move(self.watch.reveal, 0)

    def paintEvent(self, e):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(self.rect(), self.picture)
            self.watch.paint_overlay(p, 360)


class Tab(Action):
    def __init__(self, label, segmented):
        super().__init__(label, kind='segment' if segmented else 'category', ms=200)
        self.setCheckable(True)
        self.setFixedHeight(26 if segmented else 36)
        if not segmented:
            self.hover.setEasingCurve(timing('material'))
            self.choice.setEasingCurve(timing('material'))

    def paintEvent(self, e):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            hot, active = self.hover.currentValue(), self.choice.currentValue()
            segmented = self.kind == 'segment'
            color = fill()
            color.setAlpha(round(color.alpha()*hot*((1-active) if segmented else 1)))
            p.setBrush(color if segmented else blend(color, QColor(0, 161, 214, 51), active))
            r = 13 if segmented else 6
            p.drawRoundedRect(self.rect(), r, r)
            base = blend(secondary(), foreground(), hot) if segmented else foreground()
            p.setPen(blend(base, BLUE, active))
            p.setFont(ui_font(13, QFont.DemiBold if segmented else QFont.Medium))
            rect = QRectF(self.rect())
            if not segmented:
                rect.translate(-.5, .5)
            p.drawText(rect, Qt.AlignCenter, self.text())


class Categories(QWidget):
    def __init__(self, segmented):
        super().__init__()
        self.segmented = segmented
        self.group = QButtonGroup(self)
        self.setFixedSize(*((288, 34) if segmented else (197, 36)))
        labels = ('全部', '视频投稿', '专栏') if segmented else ('综合', '直播间', '主播')
        for i, title in enumerate(labels):
            b = Tab(title, segmented)
            b.setParent(self)
            x, w = (4+i*94.5, 90.5) if segmented else ((0, 56), (64, 69), (141, 56))[i]
            b.setGeometry(round(x), 4 if segmented else 0, round(w), b.height())
            self.group.addButton(b, i)
        self.group.button(0).setChecked(True)
        self.group.button(0).choice.setCurrentTime(self.group.button(0).choice.duration())
        self.start = self.end = self.indicator = QRectF(self.group.button(0).geometry())
        self.slide = tween(self, 300, self.interpolate, 'linear', delay=16)
        self.group.idToggled.connect(lambda index, checked: self.select(index) if checked else None)

    def select(self, index):
        target = QRectF(self.group.button(index).geometry())
        if self.end == target:
            return
        self.start = self.indicator
        self.end = target
        self.slide.stop()
        if self.segmented and segment_motion_enabled(self) and motion.enabled():
            self.slide.start()
        else:
            self.interpolate(1)

    def interpolate(self, t):
        delta = self.end.center().x()-self.start.center().x()
        center = self.start.center().x()+delta*t*(2-t)
        width = self.start.width()+(self.end.width()-self.start.width())*t*(2-t)
        width += sin(pi*t)*min(abs(delta)*.22, width/2)
        self.indicator = QRectF(center-width/2, 4, width, 26)
        self.update()

    def paintEvent(self, e):
        if self.segmented:
            with QPainter(self) as p:
                p.setRenderHint(QPainter.Antialiasing)
                p.setPen(Qt.NoPen)
                p.setBrush(glass())
                p.drawRoundedRect(self.rect(), 17, 17)
                p.setBrush(QColor(0, 161, 214, 51))
                rect = self.indicator if segment_motion_enabled(self) else QRectF(self.group.checkedButton().geometry())
                p.drawRoundedRect(rect, 13, 13)


class FolderOption(Action):
    """Checkbox as used by the multi-select sidebar in the favourites manager."""
    def __init__(self):
        super().__init__('旅行', kind='folder')
        self.setFixedSize(248, 34)
        self.setCheckable(True)
        self.setAccessibleDescription('公开，12 条')

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            hot, checked = self.hover.currentValue(), self.choice.currentValue()
            t = max(hot, checked)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#b1b1ba' if theme.is_light() else '#0e0f11'))
            p.drawRoundedRect(self.rect(), 8, 8)
            # Hover replaces the selected fill. A click can change both in the same frame.
            p.setBrush(QColor(255, 255, 255, round(41*hot+89*min(checked, 1-hot))))
            p.drawRoundedRect(self.rect(), 8, 8)
            ink = QColor(255, 255, 255, round(209+46*t))
            p.setPen(QPen(ink, 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            glyph(p, 'tabler:checkbox' if self.isChecked() else 'tabler:square', QPointF(20, 17), 16, ink)
            p.setFont(ui_font(13, QFont.Medium))
            p.drawText(QRectF(40, 0, 146, 34), Qt.AlignVCenter, self.text())
            p.setOpacity(.8)
            p.setPen(QPen(ink, 1.25))
            glyph(p, 'tabler:world', QPointF(206, 17), 16, ink)
            p.setFont(ui_font(12, QFont.Medium))
            p.drawText(QRectF(219, 0, 17, 34), Qt.AlignRight | Qt.AlignVCenter, '12')


class Attachment(QAbstractButton):
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(76, 76)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.image = landscape(640, 360)
        self.remove = Tool('close', '移除图片', 'remove')
        self.remove.setParent(self)
        self.remove.setFocusPolicy(Qt.StrongFocus)
        self.remove.setFixedSize(24, 24)
        self.remove.move(52, 0)
        self.remove.fade = tween(self.remove, 150, lambda _: self.remove.update())
        self.remove.fade.setEndValue(0.)

    def reveal(self):
        on = self.underMouse() or self.hasFocus() or self.remove.hasFocus()
        if self.remove.fade.endValue() != float(on):
            move(self.remove.fade, on)

    def enterEvent(self, event):
        self.reveal()

    def leaveEvent(self, event):
        self.reveal()

    def hitButton(self, point):
        return QRectF(0, 12, 64, 64).contains(point)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 12, 64, 64), 8, 8)
            p.setClipPath(path)
            p.drawPixmap(QRectF(0, 12, 64, 64), self.image, QRectF(140, 0, 360, 360))
            p.setPen(QPen(QColor(BLUE), 4) if self.hasFocus() else QPen(QColor(128, 128, 147, 35), 2))
            p.drawPath(path)


class SwatchHalo(QGraphicsEffect):
    def boundingRectFor(self, rect):
        return rect.adjusted(-6, -4, 6, 10)

    def draw(self, p):
        button = self.parent()
        active = button.choice.currentValue()
        r = 10+3*active
        p.save()
        p.translate(button.center)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        if active:
            dot_shadow(p, QPointF(), r, active)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(131, 131, 145, round((46 if theme.is_light() else 41)*active)), r/10))
            p.drawEllipse(QPointF(), r*1.05, r*1.05)
        if button.underMouse():
            p.setBrush(Qt.NoBrush)
            ink = QColor(131, 131, 145, 46 if theme.is_light() else 41)
            p.setPen(QPen(blend(QColor(0, 161, 214, 204), ink, button.hover.currentValue()), r/10))
            p.drawEllipse(QPointF(), r*1.25, r*1.25)
        p.restore()
        self.drawSource(p)


class Swatch(Action):
    def __init__(self, color, *, top=False):
        super().__init__('', kind='color', ms=200)
        self.color = color or BLUE
        self.custom = not color
        self.center = QPointF(14, 14.5 if top else 13.75)
        if self.custom:
            self.edge = tween(self, 200, lambda _: self.update())
            self.edge.setStartValue(QColor(BLUE))
            self.edge.setEndValue(QColor(BLUE))
        self.setAccessibleName(color or '自定义主题色')
        self.setFixedSize(28, 28)
        self.setCheckable(True)
        self.setGraphicsEffect(SwatchHalo(self))

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.translate(self.center)
            active, hot = self.choice.currentValue(), self.hover.currentValue()
            r = 10+3*active
            color = QColor(self.color)
            color = QColor(*(min(255, round(ch*(1+.12*hot))) for ch in color.getRgb()[:3]))
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            if self.custom or active:
                border = self.edge.currentValue() if self.custom else blend(color, Qt.white, active)
                if self.custom and hot:
                    border = QColor(*(min(255, round(c*(1+.12*hot))) for c in border.getRgb()[:3]))
                p.setPen(QPen(border, r/5))
                p.drawEllipse(QPointF(), .9*r, .9*r)
            else:
                p.drawEllipse(QPointF(), r, r)
            if self.custom:
                inner = QColor(255, 255, 255, 60) if theme.is_light() else QColor(0, 0, 0, 44)
                p.setPen(QPen(inner, .5))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(), .8*r, .8*r)
                glyph(p, 'mingcute:color-picker-line', QPointF(), 1.2*r, 'white')


class Swatches(QWidget):
    pickRequested = Signal()

    def __init__(self, single):
        super().__init__()
        self.group = QButtonGroup(self)
        self.setFixedSize(*((48, 48) if single else (340, 76)))
        colors = ('#22c55e', '#34d399', '#14b8a6', '#06b6d4', BLUE, '#60a5fa', '#3b82f6',
                  '#6366f1', '#818cf8', '#a78bfa', '#f46d43', '#fb923c', '#f59e0b',
                  '#eab308', '#f43f5e', '#fb7299', '#fda4af')
        if not single:
            for i, color in enumerate(colors):
                b = Swatch(color, top=i < 11)
                b.setParent(self)
                self.group.addButton(b)
                # The 7.5px column gap rounds half-pixels toward the next column.
                column = i if i < 11 else i-7
                b.move(27+int(column*27.5+.5), 10 if i < 11 else 38)
                b.clicked.connect(lambda _, value=color: self.set_color(value))
                if color == BLUE:
                    b.setChecked(True)
                    b.choice.setCurrentTime(b.choice.duration())
        self.custom = Swatch(None)
        self.custom.setParent(self)
        self.custom.move(10 if single else 302, 10 if single else 38)
        self.group.addButton(self.custom)
        self.custom.setCheckable(False)
        self.custom.clicked.connect(self.pickRequested)

    def set_color(self, color):
        self.custom.color = color
        self.custom.update()
        match = next((b for b in self.group.buttons() if not b.custom and b.color == color), self.custom)
        edge = self.custom.edge
        target = QColor('white' if match is self.custom else color)
        if edge.endValue() != target:
            start = edge.currentValue()
            edge.stop()
            edge.setStartValue(start)
            edge.setEndValue(target)
            edge.start()
        if match is self.custom:
            self.group.setExclusive(False)
            for b in self.group.buttons():
                b.setChecked(False)
            self.group.setExclusive(True)
            move(self.custom.choice, 1)
        else:
            match.setChecked(True)
            move(self.custom.choice, 0)


class SelectButton(Action):
    def __init__(self, title):
        super().__init__(title, kind='select', ms=200)
        self.setFixedSize(184, 40)
        self.setCheckable(True)
        self.toggled.connect(lambda on: move(self.hover, self.underMouse() and not on))

    def enterEvent(self, event):
        # The open dropdown's outside-click layer covers the trigger.
        if not self.isChecked():
            super().enterEvent(event)

    def paintEvent(self, e):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            a, hot = self.choice.currentValue(), self.hover.currentValue()
            p.setBrush(blend(fill(), fill(2), hot))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(2, 2, 180, 36), 8, 8)
            p.setPen(QPen(QColor(0, 161, 214, round(255*a)), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(1, 1, 182, 38), 9, 9)
            p.setFont(ui_font())
            p.setPen(QColor(foreground()))
            p.drawText(self.rect().adjusted(17, 0, -36, 0), Qt.AlignVCenter, self.text())
            p.translate(163, 20)
            p.rotate(180*a)
            p.setPen(QPen(blend(fill(4), BLUE, a), 2))
            p.drawPolyline(QPolygonF([QPointF(-5, -2), QPointF(0, 3), QPointF(5, -2)]))
