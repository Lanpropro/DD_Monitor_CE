"""Small Iconify subset for BewlyCat previews. See bewly_icons/NOTICE.md."""
from functools import lru_cache
import json
from math import cos, pi, sin
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF, QTransform
from PySide6.QtSvg import QSvgRenderer

from ddm import theme
from .bewly_motion import sample, tween


@lru_cache(maxsize=4)
def symbols(collection):
    file = Path(__file__).with_name('bewly_icons') / (collection+'.json')
    return json.loads(file.read_text(encoding='utf-8'))


@lru_cache(maxsize=256)
def renderer(name, rgb):
    collection, key = name.split(':')
    body = symbols(collection)[key].replace('currentColor', rgb)
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{body}</svg>'
    return QSvgRenderer(svg.encode())


def draw_icon(painter, name, center, size, color):
    ink = QColor(color)
    rect = QRectF(0, 0, size, size)
    rect.moveCenter(center)
    painter.save()
    painter.setOpacity(painter.opacity()*ink.alphaF())
    svg = renderer(name, ink.name())
    scale = painter.device().devicePixelRatioF()
    collection, key = name.split(':')
    if scale > 1 and 0 < painter.opacity() < 1 and symbols(collection)[key].startswith('<g'):
        # Qt flattens translucent groups at logical resolution. Composite once at
        # device resolution, retaining the fractional origin and overlapping strokes.
        target = QTransform.fromScale(scale, scale).mapRect(rect)
        bounds = target.toAlignedRect()
        layer = QImage(bounds.size(), QImage.Format_ARGB32_Premultiplied)
        layer.fill(Qt.transparent)
        with QPainter(layer) as brush:
            svg.render(brush, target.translated(-bounds.x(), -bounds.y()))
        layer.setDevicePixelRatio(scale)
        painter.drawImage(QPointF(bounds.topLeft())/scale, layer)
    else:
        svg.render(painter, rect)
    painter.restore()


def progress(ms, start, duration):
    return max(0., min(1., (ms-start)/duration))


def draw_loading(p, center, size, color, ms):
    """Ring resize runs a 1.5 s dash cycle inside a 2 s clockwise rotation."""
    t = ms % 1500 / 1500
    length = sample(t, ((0, 0), (.475, 42), (1, 42)), 'both')
    offset = sample(t, ((0, 0), (.475, 16), (.95, 59), (1, 59)), 'both')
    p.save()
    p.translate(center)
    p.scale(size/24, size/24)
    length = min(length, 19*pi-offset)
    p.rotate(ms*.18 + offset*180/(9.5*pi))
    p.setPen(QPen(QColor(color), 3, Qt.SolidLine, Qt.RoundCap))
    if length < .01:
        p.drawPoint(QPointF(9.5, 0))
    else:
        p.drawArc(QRectF(-9.5, -9.5, 19, 19), 0, round(-length*16*180/(9.5*pi)))
    p.restore()


def draw_confirm(p, center, size, color, ms):
    """Line MD confirm draws a 24-unit dash over 400 ms."""
    if ms <= 0:
        return
    p.save()
    p.translate(center)
    p.scale(size/24, size/24)
    pen = QPen(QColor(color), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    pen.setDashPattern([12, 12])
    pen.setDashOffset(12*(1-progress(ms, 0, 400)))
    p.setPen(pen)
    p.drawPolyline(QPolygonF([QPointF(-7, -1), QPointF(-1, 5), QPointF(9, -5)]))
    p.restore()


def draw_up(p, center, size, color, ms):
    """Line MD arrow-small-up draws the stem, then the two halves of the head."""
    p.save()
    p.translate(center)
    p.scale(size/24, size/24)
    p.setPen(QPen(QColor(color), 2, Qt.SolidLine, Qt.RoundCap))
    if ms > 0:
        p.drawLine(QPointF(0, 7), QPointF(0, 7-min(13.5, ms*.08)))
    if ms > 200:
        d = min(5., (ms-200)*.05/2**.5)
        for side in (-1, 1):
            p.drawLine(QPointF(0, -7), QPointF(side*d, -7+d))
    p.restore()


def disk(x, y, r):
    path = QPainterPath()
    path.addEllipse(QPointF(8*x, 8*y), 8*r, 8*r)
    return path


def draw_sky(p, center, size, color, ms, light, loop):
    """Line MD sun/moon transitions. The moving circular mask exposes the crescent."""
    p.save()
    p.translate(center)
    p.scale(size/24, size/24)
    ink = QColor(color)
    large, small = (1.5, -6.53, 4.47), (6.5, -.11, 2.89)
    extra = ()
    if light:
        t = 1-progress(ms, 0 if loop else 600, 400)
        stars = (0, 0) if loop else (1-progress(ms, 0, 400), 1-progress(ms, 200, 400))
    else:
        t = progress(ms, 100, 400)
        if loop and ms >= 600:
            phase = (ms-600) % 6000
            stars = (progress(phase, 0, 400)-progress(phase, 2200, 400),
                     progress(phase, 400, 400)-progress(phase, 2800, 400))
            extra = ((progress(phase, 3000, 400)-progress(phase, 5200, 400), .5, -7.11, 2.89),
                     (progress(phase, 3400, 400)-progress(phase, 5600, 400), 7.55, -2.68, 3.32))
        else:
            stars = (progress(ms, 600, 400), progress(ms, 1000, 400))
    if t == 1:
        # The settled crescent uses a round join between two circular arcs.
        arc = QPainterPath()
        arc.arcMoveTo(QRectF(-5, -17, 22, 22), 171.84)
        arc.arcTo(QRectF(-5, -17, 22, 22), 171.84, 106.32)
        arc.arcTo(QRectF(-9, -9, 18, 18), -32.91, -204.18)
        arc.closeSubpath()
        p.setPen(QPen(ink, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(arc)
    else:
        x = 10-4*t
        inner = disk(0, 0, 4+4*t).subtracted(disk(x, -x, 3+9*t))
        shape = disk(0, 0, 6+4*t).subtracted(inner).subtracted(disk(x, -x, 1+9*t))
        # Boolean path operations flatten the circles. Subdivide before scaling to icon size.
        p.save()
        p.scale(.125, .125)
        p.fillPath(shape, ink)
        p.restore()
    p.setPen(Qt.NoPen)
    for alpha, x, y, radius in ((stars[0], *large), (stars[1], *small), *extra):
        if not alpha:
            continue
        star = QPolygonF()
        for i in range(10):
            length = radius*(.41 if i % 2 else 1.)
            star.append(QPointF(x+length*sin(i*pi/5), y-length*cos(i*pi/5)))
        paint = QColor(ink)
        paint.setAlphaF(alpha*ink.alphaF())
        p.setBrush(paint)
        p.drawPolygon(star)
    if loop and light:
        p.rotate(ms*.012)
    p.setPen(QPen(ink, 2, Qt.SolidLine, Qt.RoundCap))
    for i in range(2):
        if light:
            a = progress(ms, (600 if loop else 1200)+200*i, 200)
            r = (5+1.5*a)*2**.5 if i else 7+2*a
            begin, end = r, r+min(2*a, .5*2**.5 if i else 1.)
        else:
            r = 6.5*2**.5 if i else 9.
            begin, end = r, r+(.5*2**.5 if i else 1.)-2*progress(ms, 200*i, 200)
        if end > begin:
            for _ in range(4):
                p.drawLine(QPointF(begin, 0), QPointF(end, 0))
                p.rotate(90)
        p.rotate(45)
    p.restore()


class ThemeSymbol:
    def __init__(self, owner):
        self.light = theme.is_light()
        self.loop = False
        self.end = 1600 if self.light else 1400
        self.clock = tween(owner, self.end, lambda _: owner.update(), 'linear')
        self.clock.start()

    def hover(self, on):
        if on == self.loop or not self.clock.duration():
            return
        self.loop = on
        self.clock.stop()
        if on:
            self.clock.setDuration(30000 if self.light else 6000)
            self.clock.setLoopCount(-1)
            self.clock.start()
        else:
            self.clock.setLoopCount(1)
            self.clock.setDuration(self.end)
            self.clock.setCurrentTime(self.end)

    def paint(self, painter, center, size, color):
        ms = self.clock.currentTime() if self.clock.duration() else self.end
        draw_sky(painter, center, size, color, ms, self.light, self.loop)
