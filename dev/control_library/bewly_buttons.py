"""Interactive toolbar, segment and colour samples for the BewlyCat catalogue."""
from math import pi, sin

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient, QRegion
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


def control_shadow(p, rect, radius, *, highlight=False):
    # Both the settings group and the segmented track have translucent interiors.
    outside = QPainterPath()
    outside.addRect(rect.adjusted(-8, -8, 8, 12))
    outside.addRoundedRect(rect, radius, radius)
    color = QColor(BLUE if highlight else Qt.black)
    layers = ((2, 6, 0, 26),) if highlight else ((4, 6, 1, 20), (2, 4, 2, 10 if theme.is_light() else 15))
    p.save()
    p.setClipPath(outside, Qt.IntersectClip)
    p.setPen(Qt.NoPen)
    for dy, blur, inset, alpha in layers:
        for i in range(-blur, blur+1):
            color.setAlpha(round(alpha*(blur+1-abs(i))/(blur+1)**2))
            p.setBrush(color)
            spread = i-inset
            box = rect.translated(0, dy).adjusted(-spread, -spread, spread, spread)
            p.drawRoundedRect(box, radius+spread, radius+spread)
    p.restore()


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


class ButtonOutline(QGraphicsEffect):
    """The browser draws :focus-visible outside the hit area, including on key presses."""
    def __init__(self, button, radius=0, *, alpha=102):
        super().__init__(button)
        self.radius = radius
        self.alpha = alpha
        self.keyboard = False
        button.setProperty('outerFocus', True)
        button.setFocusPolicy(Qt.StrongFocus)
        button.installEventFilter(self)
        button.setGraphicsEffect(self)

    def eventFilter(self, button, event):
        if event.type() == QEvent.FocusIn:
            self.keyboard = event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        elif event.type() in (QEvent.MouseButtonPress, QEvent.FocusOut):
            self.keyboard = False
        elif event.type() == QEvent.KeyPress:
            self.keyboard = True
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                button.click()
                self.update()
                return True
        else:
            return False
        self.update()
        return False

    def boundingRectFor(self, rect):
        return rect.adjusted(-4, -4, 4, 4)

    def draw(self, painter):
        button = self.parent()
        if self.keyboard and button.hasFocus():
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(0, 161, 214, self.alpha), 2, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin))
            area = QRectF(button.rect())
            center = area.center()
            if button.kind == 'float':
                painter.translate(button.float_center())
                area = area.adjusted(4, 4, -4, -4)
                painter.scale(button.zoom(), button.zoom())
            else:
                painter.translate(center)
            if button.kind == 'button':
                scale = 1-.05*button.press.currentValue()
                painter.scale(scale, scale)
            area = area.translated(-center).adjusted(-3, -3, 3, 3)
            r = self.radius+3 if self.radius else 0
            painter.drawRoundedRect(area, r, r)
            painter.restore()
        self.drawSource(painter)


class FloatingShadow(ButtonOutline):
    def boundingRectFor(self, rect):
        return rect.adjusted(-10, -5, 10, 16)

    def draw(self, painter):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(self.parent().float_center())
        scale = self.parent().zoom()
        painter.scale(scale, scale)
        popover_shadow(painter, QRectF(-20, -20, 40, 40), 20)
        painter.restore()
        super().draw(painter)


class Tool(Action):
    def __init__(self, name, title, kind='tool'):
        ms = 300 if kind in ('float', 'dialog') else 150
        super().__init__('', kind=kind, ms=ms)
        self.name = name
        self.setAccessibleName(title)
        self.setFixedSize(*{'float': (48, 48), 'footer': (138, 41)}.get(kind, (26, 26)))
        if kind == 'shortcut':
            ButtonOutline(self, 3.75)
            self.hover.setDuration(0)
            self.hover.setEndValue(0.)
        if kind == 'dialog':
            self.hover.setEasingCurve(timing('ease'))
        if kind == 'float':
            FloatingShadow(self, 20)
            self.tint = tween(self, 300, lambda _: self.update(), 'ease')
            self.tint.setEndValue(0.)
            self.hover.setEasingCurve(timing('press'))
            self.pulse = tween(self, 600 if name == 'refresh' else 450, lambda _: self.update(),
                               'both' if name == 'refresh' else 'linear')
            if name == 'up':
                self.stroke = tween(self, 400, lambda _: self.update(), 'linear')
                self.stroke.start()
            self.clicked.connect(self.replay)
        self.setCheckable(kind == 'footer' and name != 'reply')
        if kind == 'footer':
            ButtonOutline(self)
            self.hover.setEndValue(0.)
            self.tint = tween(self, ms, lambda _: self.update())
            self.tint.setEndValue(0.)
            self.toggled.connect(self.footer_tint)
            if name == 'comment':
                self.setAccessibleName('查看评论')
                self.toggled.connect(self.comment_state)
        elif kind != 'float':
            self.setFocusPolicy(Qt.TabFocus)

    def comment_state(self, expanded):
        self.setText('收起评论' if expanded else '36')
        self.setAccessibleName('收起评论' if expanded else '查看评论')

    def footer_tint(self):
        # Leaving the expanded state while hovering keeps the same CSS color.
        active = self.isChecked() or bool(self.hover.endValue())
        if self.tint.endValue() != active:
            move(self.tint, active)

    def symbol(self):
        if self.name == 'comment':
            return 'tabler:chevron-up' if self.isChecked() else 'tabler:message-circle'
        if self.name == 'like':
            return 'tabler:thumb-up-filled' if self.isChecked() else 'tabler:thumb-up'
        return 'tabler:share-3'

    def float_center(self):
        # The original centres are 46.48px apart inside the rounded widget bounds.
        return QPointF(24.5, 24.52 if self.name == 'refresh' else 24)

    def zoom(self):
        hot = self.hover.currentValue()
        return 1+.1*hot-(.1+.1*hot)*self.press.currentValue()

    def enterEvent(self, event):
        super().enterEvent(event)
        if self.kind == 'float':
            move(self.tint, 1)
        elif self.kind == 'footer':
            self.footer_tint()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self.kind == 'float':
            move(self.tint, 0)
        elif self.kind == 'footer':
            self.footer_tint()

    def replay(self):
        self.pulse.stop()
        self.pulse.start()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            center = QRectF(self.rect()).center()
            hot, checked = self.hover.currentValue(), self.choice.currentValue()
            intensity = self.tint.currentValue() if self.kind == 'footer' else max(hot, checked)
            ink = blend(secondary(), BLUE, intensity)
            p.setPen(Qt.NoPen)
            if self.kind == 'float':
                center = self.float_center()
                p.translate(center)
                k = self.zoom()
                p.scale(k, k)
                p.translate(-center)
                hover_color = '#add9d9d9' if theme.is_light() else '#ad383b3f'
                p.setBrush(blend(glass(), hover_color, self.tint.currentValue()))
                p.setPen(QPen(QColor(131, 131, 145, 46 if theme.is_light() else 41), .89))
                p.drawEllipse(center, 19.48, 19.48)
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
                p.setBrush(QColor(15, 20, 25, round(184+40*hot)))
                p.drawEllipse(center, 12, 12)
                glyph(p, 'tabler:x', center, 19.2, 'white')
            elif self.kind == 'footer':
                bg = intensity if self.name == 'comment' else hot
                p.setBrush(QColor(0, 161, 214, round(26*bg)))
                p.drawRect(self.rect())
                if self.name != 'reply':
                    p.setPen(QPen(QColor(131, 131, 145, 16), 1))
                    p.drawLine(0, 0, 0, self.height())
                p.setFont(ui_font(13))
                w = p.fontMetrics().horizontalAdvance(self.text())
                x = (self.width()-w-19.6+int(self.name != 'reply'))/2
                glyph(p, self.symbol(), QPointF(x+7.8, 20), 15.6, ink)
                p.setPen(ink)
                p.drawText(QRectF(x+19.6, -.5, w+2, self.height()), Qt.AlignVCenter, self.text())
            else:
                bg = fill()
                bg.setAlpha(round(bg.alpha()*hot))
                p.setBrush(bg)
                p.drawRoundedRect(self.rect(), 6, 6)
                glyph(p, self.name, center, 19, foreground())
            # A proxy reports the editor's focus too. Only the editor gets the ring.
            if (self.kind != 'remove' and self.focusProxy() is None and self.hasFocus() and not self.underMouse()
                    and self.focusPolicy() != Qt.NoFocus and not self.property('outerFocus')):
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
        self.focus_reveal = tween(self, 200, lambda _: host.update())
        self.hint = tween(self, 150, lambda _: host.update(), 'ease', delay=33)
        self.reveal.setEndValue(0.)
        self.focus_reveal.setEndValue(0.)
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
        if not self.focus_ring:
            move(self.hint, 0)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focus_ring = event.reason() != Qt.MouseFocusReason
        if self.focus_ring:
            move(self.focus_reveal, 1)
            move(self.hint, 1)
        self.parentWidget().update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if self.focus_ring:
            self.focus_ring = False
            move(self.focus_reveal, 0)
            if not self.underMouse():
                move(self.hint, 0)
        self.parentWidget().update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)

    def visibility(self):
        return max(self.reveal.currentValue(), self.hover.currentValue(),
                   self.focus_reveal.currentValue(), self.choice.currentValue())

    def paintEvent(self, event):
        hot = self.hover.currentValue()
        t = self.visibility()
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
            p.save()
            t = self.visibility()
            p.setOpacity(t)
            p.translate(width-20, 20)
            p.scale(.78+.22*t, .78+.22*t)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(Qt.white, 2))
            p.drawRoundedRect(QRectF(-19, -19, 38, 38), 11, 11)
            p.restore()
        if self.hint.currentValue():
            p.setOpacity(self.hint.currentValue())
            p.setPen(Qt.NoPen)
            p.setBrush(Qt.black)
            w = 120 if self.isChecked() else 107
            tip = QRectF(width-w-4, 44, w, 26)
            popover_shadow(p, tip, 6)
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
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            height = self.width()*9/16
            area = QRectF(0, (self.height()-height)/2, self.width(), height)
            p.drawPixmap(area, self.picture, QRectF(self.picture.rect()))
            self.watch.paint_overlay(p, 360)


class GroupedAction(Action):
    """Independent Tab stops even when a QButtonGroup owns the selection."""
    def focusNextPrevChild(self, forward):
        group = self.group()
        if group is None:
            return super().focusNextPrevChild(forward)
        target = group.button(group.id(self)+(1 if forward else -1))
        if target is not None:
            target.setFocus(Qt.TabFocusReason if forward else Qt.BacktabFocusReason)
            return True
        return super().focusNextPrevChild(forward)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            return
        super().keyPressEvent(event)


class Tab(GroupedAction):
    def __init__(self, parent, label, segmented):
        super().__init__(label, kind='segment' if segmented else 'category', ms=200)
        self.setParent(parent)
        self.setCheckable(True)
        self.setFixedHeight(26 if segmented else 36)
        if segmented:
            self.keyboard_focus = False
            self.focus_fill = tween(self, 200, lambda _: self.parentWidget().update())
            self.focus_fill.setEndValue(0.)
            self.toggled.connect(lambda _: self.show_focus(self.keyboard_focus))
        else:
            ButtonOutline(self, 6)
            self.hover.setEasingCurve(timing('material'))
            self.choice.setEasingCurve(timing('material'))

    def show_focus(self, visible):
        if self.kind == 'segment':
            self.keyboard_focus = visible
            target = float(visible and not self.isChecked())
            if self.focus_fill.endValue() != target:
                move(self.focus_fill, target)
            self.update()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.show_focus(event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason))

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.show_focus(False)

    def mousePressEvent(self, event):
        self.show_focus(False)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if self.kind == 'segment':
            if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
                self.show_focus(True)
                if event.key() != Qt.Key_Space:
                    self.click()
                    return
        super().keyPressEvent(event)

    def paintEvent(self, e):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            hot, active = self.hover.currentValue(), self.choice.currentValue()
            segmented = self.kind == 'segment'
            if segmented:
                active = min(1., active+self.focus_fill.currentValue())
            color = fill()
            color.setAlpha(round(color.alpha()*hot*((1-active) if segmented else 1)))
            p.setBrush(color if segmented else blend(color, QColor(0, 161, 214, 51), active))
            r = 13 if segmented else 6
            p.drawRoundedRect(self.rect(), r, r)
            base = blend(secondary(), foreground(), hot) if segmented else foreground()
            p.setPen(blend(base, BLUE, active))
            font = ui_font(13, QFont.DemiBold if segmented else QFont.Medium)
            if not segmented:
                font.setHintingPreference(QFont.PreferVerticalHinting)
            p.setFont(font)
            rect = QRectF(self.rect())
            if not segmented:
                rect.translate(-.5, .5)
            p.drawText(rect, Qt.AlignCenter, self.text())
            if segmented and self.keyboard_focus and self.isChecked():
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(0, 161, 214, 102), 2))
                p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 12, 12)


def segment_surface(p, track):
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    light = theme.is_light()
    control_shadow(p, track, 17)
    p.setBrush(glass())
    p.drawRoundedRect(track, 17, 17)
    clip = QPainterPath()
    clip.addRoundedRect(track, 17, 17)
    p.setClipPath(clip)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 70 if light else 9), 1))
    p.drawRoundedRect(track.adjusted(.5, .5, -.5, -.5), 16.5, 16.5)
    p.setPen(Qt.NoPen)


def segment_indicator(p, rect):
    p.save()
    control_shadow(p, rect, 13, highlight=True)
    p.setBrush(QColor(0, 161, 214, 51))
    p.drawRoundedRect(rect, 13, 13)
    clip = QPainterPath()
    clip.addRoundedRect(rect, 13, 13)
    p.setClipPath(clip, Qt.IntersectClip)
    p.setPen(QPen(QColor(255, 255, 255, 20), 1))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(rect.translated(0, 1), 13, 13)
    p.restore()


class FilterButton(Tab):
    """The 26px hit area sits inside a 34px segment surface."""
    def __init__(self, parent, title, switch):
        super().__init__(parent, '', True)
        self.setAccessibleName(title)
        self.setFixedSize(26, 26)
        self.setMask(QRegion(self.rect(), QRegion.Ellipse))
        self.filter_switch = switch
        switch.toggled.connect(self.update)
        self.choice.valueChanged.connect(lambda _: parent.update())

    def active(self):
        return min(1., self.choice.currentValue()+self.focus_fill.currentValue())

    def paint_surface(self, p):
        # Compose the faint shadow layers before blending with the dark stage.
        scale = self.devicePixelRatioF()
        layer = QImage(QSize(50, 54)*scale, QImage.Format_ARGB32_Premultiplied)
        layer.setDevicePixelRatio(scale)
        layer.fill(Qt.transparent)
        with QPainter(layer) as brush:
            segment_surface(brush, QRectF(8, 8, 34, 34))
            brush.setOpacity(self.active())
            segment_indicator(brush, QRectF(12, 12, 26, 26))
        p.drawImage(self.pos()-QPoint(12, 12), layer)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            scale = self.devicePixelRatioF()
            midpoint = int(13*scale)/scale
            center = QPointF(midpoint, midpoint)
            hot, active = self.hover.currentValue(), self.active()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(131, 131, 145, round(fill().alpha()*hot*(1-active))))
            p.drawEllipse(center, 13, 13)
            if self.keyboard_focus and self.isChecked():
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(0, 161, 214, 102), 2))
                p.drawEllipse(center, 12, 12)
            glyph(p, 'mingcute:filter-2-fill' if self.filter_switch.isChecked() else 'mingcute:filter-2-line',
                  center, 16, blend(blend(secondary(), foreground(), hot), BLUE, active))


class Categories(QWidget):
    def __init__(self, segmented):
        super().__init__()
        self.segmented = segmented
        self.group = QButtonGroup(self)
        # Reserve 8 px on each side for the surface shadow.
        self.setFixedSize(*((304, 50) if segmented else (205, 44)))
        labels = ('全部', '视频投稿', '专栏') if segmented else ('综合', '直播间', '主播')
        for i, title in enumerate(labels):
            b = Tab(self, title, segmented)
            b.setGeometry(self.option_rect(i).toRect())
            self.group.addButton(b, i)
        self.group.button(0).setChecked(True)
        self.group.button(0).choice.setCurrentTime(self.group.button(0).choice.duration())
        self.start = self.end = self.indicator = self.option_rect(0)
        self.slide = tween(self, 300, self.interpolate, 'linear', delay=16)
        self.group.idToggled.connect(lambda index, checked: self.select(index) if checked else None)

    def option_rect(self, index):
        if self.segmented:
            width = (288-4*4)/3
            return QRectF(12+index*(width+4), 12, width, 26)
        x, width = ((0, 56), (64, 69), (141, 56))[index]
        return QRectF(x+4, 4, width, 36)

    def select(self, index):
        target = self.option_rect(index)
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
        self.indicator = QRectF(center-width/2, self.end.y(), width, self.end.height())
        self.update()

    def paintEvent(self, e):
        if self.segmented:
            with QPainter(self) as p:
                segment_surface(p, QRectF(self.rect()).adjusted(8, 8, -8, -8))
                rect = self.indicator if segment_motion_enabled(self) else self.end
                segment_indicator(p, rect)
                for button in self.group.buttons():
                    opacity = button.focus_fill.currentValue()
                    if opacity:
                        p.setOpacity(opacity)
                        segment_indicator(p, self.option_rect(self.group.id(button)))


class FolderOption(Action):
    """Checkbox as used by the multi-select sidebar in the favourites manager."""
    def __init__(self):
        super().__init__('旅行', kind='folder')
        self.setFixedSize(248, 34)
        self.setCheckable(True)
        self.setAccessibleDescription('公开，12 条')
        self.hover.setEndValue(0.)
        self.background = tween(self, 150, lambda _: self.update())
        self.background.setEndValue(0.)
        self.toggled.connect(self.update_fill)

    def update_fill(self):
        # CSS animates a single background-color. Hover takes priority over selection.
        target = 41 if self.hover.endValue() else 89 if self.isChecked() else 0
        if self.background.endValue() != target:
            move(self.background, target)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update_fill()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update_fill()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            hot, checked = self.hover.currentValue(), self.choice.currentValue()
            t = max(hot, checked)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#b1b1ba' if theme.is_light() else '#0e0f11'))
            p.drawRoundedRect(self.rect(), 8, 8)
            p.setBrush(QColor(255, 255, 255, round(self.background.currentValue())))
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
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.image = landscape(640, 360)
        self.remove = Tool('close', '移除图片', 'remove')
        self.remove.setParent(self)
        self.remove.setFocusPolicy(Qt.StrongFocus)
        # Reserve the three-pixel outline outside the thumbnail and remove button.
        self.setFixedSize(79, 79)
        self.remove.setGeometry(52, 3, 24, 24)
        self.remove.fade = tween(self.remove, 150, lambda _: self.remove.update())
        self.remove.fade.setEndValue(0.)
        self.keyboard = False
        self.remove.installEventFilter(self)
        self.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.FocusIn:
            self.keyboard = event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        elif event.type() in (QEvent.MouseButtonPress, QEvent.KeyPress):
            self.keyboard = event.type() == QEvent.KeyPress
            self.update()
        return False

    def reveal(self):
        self.update()
        on = self.underMouse() or self.hasFocus() or self.remove.hasFocus()
        if self.remove.fade.endValue() != float(on):
            move(self.remove.fade, on)

    def enterEvent(self, event):
        self.reveal()

    def leaveEvent(self, event):
        self.reveal()

    def hitButton(self, point):
        return QRectF(0, 15, 64, 64).contains(point)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.translate(0, 3)
            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 12, 64, 64), 8, 8)
            p.setClipPath(path)
            p.drawPixmap(QRectF(0, 12, 64, 64), self.image, QRectF(140, 0, 360, 360))
            p.setPen(QPen(QColor(BLUE), 4) if self.hasFocus() and self.keyboard else QPen(QColor(128, 128, 147, 35), 2))
            p.drawPath(path)
            if self.remove.hasFocus() and self.keyboard:
                p.setClipping(False)
                p.setPen(QPen(QColor(BLUE), 2))
                p.drawEllipse(QPointF(64, 12), 14, 14)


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
        self.setFocusPolicy(Qt.NoFocus)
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
            p.drawRoundedRect(QRectF(2, 2, self.width()-4, 36), 8, 8)
            p.setPen(QPen(QColor(0, 161, 214, round(255*a)), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(1, 1, self.width()-2, 38), 9, 9)
            p.setFont(ui_font())
            p.setPen(QColor(foreground()))
            p.drawText(self.rect().adjusted(17, 0, -36, 0), Qt.AlignVCenter, self.text())
            p.translate(self.width()-21, 20)
            p.rotate(180*a)
            p.setPen(QPen(blend(fill(4), BLUE, a), 2))
            p.drawPolyline(QPolygonF([QPointF(-5, -2), QPointF(0, 3), QPointF(5, -2)]))
