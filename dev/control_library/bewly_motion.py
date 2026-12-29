"""Motion primitives for isolated BewlyCat studies. No application settings are written."""
from PySide6.QtCore import QEasingCurve, QPointF, Qt, QVariantAnimation, QRectF, QSize, QPoint
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QGraphicsBlurEffect, QPushButton, QAbstractButton
from ddm import motion, theme
from .bewly_inputs import fill


BLUE = '#00a1d6'


def ui_font(size=15, weight=QFont.Normal):
    font = QFont('Microsoft YaHei UI')
    font.setPixelSize(size)
    font.setWeight(weight)
    font.setHintingPreference(QFont.PreferNoHinting)
    return font


def secondary():
    return '#cc303944' if theme.is_light() else '#e6d4d7de'


def tertiary():
    return '#993a4555' if theme.is_light() else '#bfb7bcc8'


def foreground():
    return '#15181e' if theme.is_light() else '#f1f2f4'


def selection_color():
    return QColor(111, 189, 227, 173) if theme.is_light() else QColor(35, 119, 156, 173)


def surface():
    return '#ffffff' if theme.is_light() else '#292b30'


def blend(first, second, t):
    a, b = QColor(first), QColor(second)
    # CSS transitions interpolate premultiplied colors. Straight RGB makes a
    # transparent blue border turn black halfway through a fade.
    t = min(1, max(0, t))
    alpha = (1-t)*a.alphaF()+t*b.alphaF()
    if not alpha:
        return QColor(Qt.transparent)
    fraction = t*b.alphaF()/alpha
    return QColor.fromRgbF(*(x+(y-x)*fraction for x, y in zip(a.getRgbF()[:3], b.getRgbF()[:3])), alpha)


def blend_oklab(start, end, t, opacity=1.):
    """Interpolate CSS Oklab coordinates, then convert through linear RGB to sRGB."""
    lightness, a, b = (lo+(hi-lo)*t for lo, hi in zip(start, end))
    long_wave = (lightness+.39633778*a+.21580376*b)**3
    medium_wave = (lightness-.10556135*a-.06385417*b)**3
    short_wave = (lightness-.08948418*a-1.29148555*b)**3

    def channel(value):
        encoded = 12.92*value if value <= .0031308 else 1.055*value**(1/2.4)-.055
        return round(255*encoded)

    return QColor(channel(4.07674166*long_wave-3.30771159*medium_wave+.23096993*short_wave),
                  channel(-1.268438*long_wave+2.6097574*medium_wave-.3413194*short_wave),
                  channel(-.00419609*long_wave-.70341861*medium_wave+1.7076147*short_wave),
                  round(255*opacity))


def timing(curve, delay=0.):
    easing = QEasingCurve(QEasingCurve.BezierSpline)
    x, y, u, v = {'standard': (.22, .61, .36, 1), 'press': (.34, 1.3, .64, 1),
                  'settings': (.16, 1, .3, 1), 'material': (.4, 0, .2, 1), 'both': (.42, 0, .58, 1),
                  'ease': (.25, .1, .25, 1), 'out': (0, 0, .58, 1),
                  'scroll': (.354, 0, .023, 1), 'menu-scroll': (.39, 0, .08, 1),
                  'gallery': (.376, 0, .01, 1),
                  'linear': (0, 0, 1, 1), 'glow': (.22, 1, .36, 1)}[curve]
    if delay:
        # Vue schedules the entering classes on the next pair of animation frames.
        easing.addCubicBezierSegment(QPointF(0, 0), QPointF(delay, 0), QPointF(delay, 0))
        x, u = delay+x*(1-delay), delay+u*(1-delay)
    easing.addCubicBezierSegment(QPointF(x, y), QPointF(u, v), QPointF(1, 1))
    return easing


def sample(t, points, curve='standard'):
    for (x, a), (y, b) in zip(points, points[1:]):
        if x <= t <= y:
            return a+(b-a)*timing(curve).valueForProgress((t-x)/(y-x))
    return points[-1][1]


def tween(parent, ms, update, curve='standard', *, delay=0):
    a = QVariantAnimation(parent)
    a.setDuration(ms+delay if motion.enabled() else 0)
    a.setEasingCurve(timing(curve, delay/(ms+delay) if delay else 0))
    a.setStartValue(0.)
    a.setEndValue(1.)
    a.valueChanged.connect(update)
    return a


def move(a, target):
    value = a.currentValue()
    a.stop()
    a.setStartValue(value)
    a.setEndValue(float(target))
    a.start()


def dot_shadow(p, center, radius, opacity=1.):
    """Two small outside shadows shared by the palette and the compact range thumb."""
    for dy, blur, inset, alpha in ((4, 6, 1, 20), (2, 4, 2, 10 if theme.is_light() else 15)):
        reach = radius-inset+blur
        shadow = QRadialGradient(center+QPointF(0, dy), reach)
        shadow.setColorAt(0, QColor(0, 0, 0, round(alpha*opacity)))
        shadow.setColorAt(1-blur/reach, QColor(0, 0, 0, round(alpha*opacity/2)))
        shadow.setColorAt(1, Qt.transparent)
        p.setBrush(shadow)
        p.drawEllipse(shadow.center(), reach, reach)


def popover_shadow(p, rect, radius):
    # The drop shadows fade outside the glass. Leave the translucent interior clear.
    outside = QPainterPath()
    outside.addRect(rect.adjusted(-16, -16, 16, 18))
    outside.addRoundedRect(rect, radius, radius)
    p.save()
    p.setClipPath(outside, Qt.IntersectClip)
    p.setPen(Qt.NoPen)
    for i in range(-8, 9):
        spread = i-3
        p.setBrush(QColor(0, 0, 0, 2 if -4 <= i <= 4 else 1))
        p.drawRoundedRect(rect.translated(0, 10).adjusted(-spread, -spread, spread, spread),
                          radius+spread, radius+spread)
    for i in range(1, 6):
        p.setBrush(QColor(0, 0, 0, 3))
        p.drawRoundedRect(rect.translated(0, 4).adjusted(i, i, -i, -i), radius-i, radius-i)
    p.restore()


class Reveal(QGraphicsBlurEffect):
    """Transform one live panel, without resizing siblings or taking focus."""
    def __init__(self, widget, ms=150, scale=.9, dy=0, dx=0, curve='standard', *, origin=(.5, .5), delay=0):
        super().__init__(widget)
        self.setBlurRadius(0.)
        self.enter_blur = 0.
        self.smooth = False
        self.widget = widget
        self.origin = origin
        self.opacity = 1.
        self.scale, self.dy, self.dx = scale, dy, dx
        self.animation = tween(self, ms, self.frame, curve, delay=delay)
        if not self.animation.duration():
            self.animation.setEndValue(0.)
        self.animation.finished.connect(self.settle)
        self.open = False
        widget.setGraphicsEffect(self)
        widget.hide()

    def frame(self, t):
        if self.enter_blur:
            # CSS specifies a logical standard deviation. Qt uses a device-pixel radius.
            radius = self.enter_blur * 1.5 * self.widget.devicePixelRatioF() * (1-t)
            self.setBlurRadius(radius if self.open and radius >= 1 else 0.)
        self.update()

    def boundingRectFor(self, rect):
        # The blur effect otherwise pads even sharp frames and shifts them at fractional DPI.
        return super().boundingRectFor(rect) if self.blurRadius() else rect

    def show_panel(self, visible):
        if self.open == visible:
            return
        self.open = visible
        self.setEnabled(True)
        self.widget.setAttribute(Qt.WA_TransparentForMouseEvents, not visible)
        self.widget.show()
        move(self.animation, visible)

    def settle(self):
        self.widget.setVisible(self.open)
        self.setEnabled(self.open and self.opacity < 1.)

    def transform(self, painter):
        t = self.animation.currentValue()
        p = QPointF(self.origin[0]*self.widget.width(), self.origin[1]*self.widget.height())
        painter.setOpacity(t*self.opacity)
        painter.translate(p.x()+self.dx*(1-t), p.y()+self.dy*(1-t))
        s = self.scale+(1-self.scale)*t
        painter.scale(s, s)
        painter.translate(-p)

    def draw(self, painter):
        t = self.animation.currentValue()
        if t <= 0:
            return
        painter.save()
        self.transform(painter)
        if self.smooth or self.enter_blur:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
        if self.blurRadius():
            super().draw(painter)
        else:
            offset = QPoint()
            image = self.sourcePixmap(Qt.LogicalCoordinates, offset)
            painter.drawPixmap(offset, image)
        painter.restore()


class Action(QPushButton):
    def __init__(self, title, primary=False, *, kind='button', ms=150):
        super().__init__(title)
        self.primary, self.kind = primary, kind
        self.setProperty('customControlSurface', True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAutoDefault(False)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedHeight(114 if kind == 'preview' else 34)
        self.swatch = None
        self.setFont(ui_font(13, QFont.DemiBold))
        self.hover = tween(self, ms, lambda _: self.update())
        self.press = tween(self, ms, lambda _: self.update(), 'press')
        self.choice = tween(self, ms, lambda _: self.update())
        # A zero-duration QVariantAnimation starts at its end value, even before enter/toggle.
        for effect in (self.hover, self.press, self.choice):
            if effect.duration() == 0:
                effect.setEndValue(0.)
        self.held = False
        self.pressed.connect(lambda: move(self.press, 1))
        self.released.connect(lambda: move(self.press, 0) if not self.held else None)
        self.toggled.connect(lambda on: move(self.choice, on))

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        self.held = self.isDown() and self.kind in ('button', 'secondary', 'dock', 'float')

    def mouseReleaseEvent(self, event):
        # CSS :active lasts until release even when dragging out of a pressed button.
        if self.held:
            self.held = False
            if not self.isDown() or not self.hitButton(event.position().toPoint()):
                move(self.press, 0)
        super().mouseReleaseEvent(event)

    def sizeHint(self):
        pad = 24 if self.kind == 'button' else 26
        return QSize(max(150 if self.kind == 'preview' else 34, self.fontMetrics().horizontalAdvance(self.text())+pad), self.height())

    def enterEvent(self, event):
        move(self.hover, 1)
        super().enterEvent(event)

    def leaveEvent(self, event):
        move(self.hover, 0)
        super().leaveEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            rect = QRectF(self.rect())
            c = rect.center()
            p.translate(c)
            k = 1-.05*self.press.currentValue() if self.kind in ('button', 'dock', 'secondary') else 1
            if self.kind == 'dock':
                k += .15*self.hover.currentValue()-.05*self.press.currentValue()
            p.scale(k, k)
            p.translate(-c)
            active = self.choice.currentValue()
            hot = self.hover.currentValue()
            if not self.isEnabled():
                p.setOpacity(.5)
            p.setPen(Qt.NoPen)
            radius = {'chip': 6, 'pill': 17, 'row': 10, 'icon': 16}.get(self.kind, 8)
            if self.swatch:
                p.setBrush(QColor(self.swatch))
                p.drawEllipse(rect)
                p.setPen(Qt.white)
                p.drawText(rect, Qt.AlignCenter, self.text())
                return
            if self.primary:
                p.setBrush(QColor('#e5484d' if self.property('danger') else BLUE))
            elif self.kind == 'secondary':
                p.setBrush(blend(fill(), fill(2), hot))
            elif self.kind == 'button':
                p.setBrush(blend('#ffffff' if theme.is_light() else '#2f3237',
                                 '#d9d9d9' if theme.is_light() else '#383b40', hot))
            else:
                bg = fill()
                bg.setAlpha(round(bg.alpha()*((0 if self.kind in ('row', 'link', 'icon', 'tab', 'hot') else 1)+hot)))
                p.setBrush(bg)
            p.drawRoundedRect(rect, radius, radius)
            if active:
                p.setBrush(QColor(0, 161, 214, round(58*active)))
                if self.kind == 'tab':
                    p.drawRoundedRect(rect.adjusted(2, rect.height()-12, -2, 0), 4, 4)
                else:
                    p.drawRoundedRect(rect, radius, radius)
            if self.hasFocus() and self.focusPolicy() != Qt.NoFocus and not self.underMouse() and not self.property('outerFocus'):
                p.setPen(QPen(QColor(0, 161, 214, 130), 2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(rect, radius, radius)
            if not self.icon().isNull():
                self.icon().paint(p, self.rect().adjusted(5, 5, -5, -5), Qt.AlignCenter)
                return
            if self.kind == 'preview':
                from .bewly_media import landscape
                p.drawPixmap(8, 6, landscape(self.width()-16, 74))
                rect.adjust(0, 78, 0, 0)
            font = self.font()
            font.setPixelSize(22 if self.kind == 'dock' else 13 if self.kind in ('button', 'secondary') else 14)
            if hasattr(self, 'pulse') and self.pulse.state() == self.pulse.State.Running:
                t = self.pulse.currentValue()
                if self.text() == '↑':
                    p.translate(0, -4*t/.35 if t < .35 else -4+5*(t-.35)/.3 if t < .65 else (1-t)/.35)
                else:
                    p.translate(c)
                    p.rotate(360*t)
                    p.translate(-c)
            font.setWeight(font.Weight.DemiBold if self.kind in ('button', 'secondary') else font.Weight.Medium)
            p.setFont(font)
            p.setPen(QColor('white' if self.primary else BLUE if active > .5 or
                            (hot > .5 and self.kind in ('link', 'chip', 'tab')) else foreground()))
            if self.primary and self.kind == 'button':
                # Keep the scaled primary label from rounding down a full device pixel.
                rect.translate(0, -.125)
            p.drawText(rect, Qt.AlignCenter, self.text())


class Check(QAbstractButton):
    def __init__(self, title, checked=False):
        super().__init__()
        self.setText(title)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.fade = tween(self, 150, lambda _: self.update())
        self.toggled.connect(lambda on: move(self.fade, on))
        self.setChecked(checked)
        self.setFixedHeight(30)

    def sizeHint(self):
        return QSize(32+self.fontMetrics().horizontalAdvance(self.text()), 30)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            active = self.fade.currentValue()
            p.setPen(QPen(QColor(BLUE if active or self.underMouse() or self.hasFocus() else foreground()), 1.6))
            p.drawRoundedRect(QRectF(2, 7, 16, 16), 3, 3)
            if active:
                p.setOpacity(active)
                p.drawLine(5, 15, 9, 19)
                p.drawLine(9, 19, 15, 11)
                p.setOpacity(1)
            p.setPen(QColor(foreground()))
            p.drawText(self.rect().adjusted(26, 0, 0, 0), Qt.AlignVCenter, self.text())
