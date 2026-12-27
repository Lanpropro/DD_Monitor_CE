"""Original offline gallery artwork for BewlyCat media control studies."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QWidget

from ddm import theme
from .bewly_inputs import BLUE, fill, ink, muted


def frosted(wall):
    """Approximate blur(20px) saturate(1.8) once, in logical pixels."""
    size = wall.deviceIndependentSize().toSize()
    w, h = max(1, round(size.width()/18)), max(1, round(size.height()/18))
    small = QPixmap(w, h)
    small.fill(QColor('#f5f6f7' if theme.is_light() else '#222427'))
    with QPainter(small) as p:
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(small.rect(), wall.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
    image = small.toImage()

    def soften(row):
        row = [row[0]]*2+list(row)+[row[-1]]*2
        return [tuple((a+4*b+6*c+4*d+e)/16 for a, b, c, d, e in zip(*row[i:i+5]))
                for i in range(len(row)-4)]

    rows = [soften([image.pixelColor(x, y).getRgb()[:3] for x in range(w)]) for y in range(h)]
    for x, column in enumerate(zip(*rows)):
        for y, (r, g, b) in enumerate(soften(column)):
            lum = .213*r+.715*g+.072*b
            image.setPixelColor(x, y, QColor(*(max(0, min(255, round(lum+1.8*(c-lum))))
                                              for c in (r, g, b))))
    return QPixmap.fromImage(image).scaled(size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def landscape(width, height):
    """The cover and viewfinder use one local scene, never a stream."""
    picture = QPixmap(width, height)
    with QPainter(picture) as p:
        p.setRenderHint(QPainter.Antialiasing)
        sky = QLinearGradient(0, 0, 0, height)
        for at, color in [(0, '#274787'), (.35, '#8dc7de'), (.52, '#ffcb9b'), (1, '#134462')]:
            sky.setColorAt(at, color)
        p.fillRect(picture.rect(), sky)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#fff1c7'))
        p.drawEllipse(QPointF(width*.69, height*.32), width*.074, width*.074)
        for i, color in enumerate(('#9b89a3', '#545476', '#2a3c60', '#142f48')):
            y = height*(.49+i*.15)
            h = height*.23
            p.setBrush(QColor(color))
            points = [(0, y), (.18, y-h*.4), (.34, y-h), (.55, y-h*.23),
                      (.76, y-h*.5), (1, y-h*.1), (1, height), (0, height)]
            p.drawPolygon(QPolygonF([QPointF(width*(1-x if i%2 else x), v) for x, v in points]))
    return picture


class Viewfinder(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(436, 320)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName('竖屏取景位置')
        self.image = landscape(360, 640)
        self.frame = QRectF(338, 80, 90, 160)
        self.position = 50
        self.setAccessibleDescription('50%')
        self.setMouseTracking(True)
        self.dragging = False

    def change(self, value):
        self.position = max(0, min(100, round(value)))
        self.setAccessibleDescription(f'{self.position}%')
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.frame.contains(event.position()):
            self.dragging = True
            self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        self.setCursor(Qt.SizeVerCursor if self.frame.contains(event.position()) else Qt.ArrowCursor)
        if self.dragging:
            self.change((event.position().y()-self.frame.y()-45)*100/70)

    def mouseReleaseEvent(self, event):
        self.dragging = False

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Up, Qt.Key_Down):
            self.change(self.position + (4 if event.key() == Qt.Key_Down else -4))
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        offset = 280*self.position/100
        with QPainter(self) as p:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF(0, 0, 320, 320), self.image, QRectF(0, offset, 360, 360))
            p.save()
            clip = QPainterPath()
            clip.addRoundedRect(self.frame, 4, 4)
            p.setClipPath(clip)
            p.drawPixmap(self.frame, self.image, QRectF(self.image.rect()))
            p.restore()
            if self.hasFocus():
                p.setPen(QPen(QColor(BLUE), 1, Qt.DotLine))
                p.drawRect(self.frame.adjusted(-3, -3, 3, 3))
            p.setPen(QPen(QColor(BLUE), 2))
            p.drawRect(QRectF(339, 81+offset/4, 88, 88))


class Media(QWidget):
    def __init__(self, key):
        super().__init__()
        self.key = key
        self.setFixedSize(*{'bw-empty': (240, 260), 'bw-stats': (352, 198),
                            'bw-watched': (266, 120), 'bw-skeleton': (410, 228)}[key])
        if key == 'bw-stats':
            self.cover = landscape(704, 396)
            self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            font = self.font()
            font.setPixelSize(15)
            p.setFont(font)
            if self.key == 'bw-skeleton':
                p.setBrush(fill(2))
                p.drawRoundedRect(QRectF(0, 0, 170, 227), 12, 12)
                for r in [(186, 8, 224, 20), (186, 40, 44, 24), (238, 41, 134, 22)]:
                    p.drawRoundedRect(QRectF(*r), 4, 4)
            elif self.key == 'bw-empty':
                self.empty(p)
            elif self.key == 'bw-watched':
                for i, text in enumerate(('已观看', '已浏览', '')):
                    y = 12+40*i
                    if text:
                        font.setPixelSize(12)
                        p.setFont(font)
                        p.setBrush(fill(2-i))
                        p.setPen(QPen(fill() if i else QColor(muted()), 1))
                        p.drawRoundedRect(QRectF(.5, y+.5, 45, 15), 4, 4)
                        p.setPen(QColor(muted() if i else ink()))
                        p.drawText(QRectF(0, y, 46, 16), Qt.AlignCenter, text)
                    font.setPixelSize(16)
                    p.setFont(font)
                    p.setPen(QColor(ink()))
                    p.drawText(QRectF(50 if text else 0, y-4, 210, 24),
                               Qt.AlignVCenter, ('山野漫游 · 云海', '山野漫游 · 日出', '山野漫游 · 远峰')[i])
            else:
                clip = QPainterPath()
                clip.addRoundedRect(QRectF(self.rect()), 12, 12)
                p.setClipPath(clip)
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawPixmap(self.rect(), self.cover)
                if self.underMouse():
                    return
                shade = QLinearGradient(0, 150, 0, 198)
                shade.setColorAt(0, QColor(0, 0, 0, 0))
                shade.setColorAt(1, QColor(0, 0, 0, 175))
                p.fillRect(self.rect(), shade)
                p.setBrush(QColor(0, 0, 0, 140))
                p.drawRoundedRect(QRectF(9, 9, 48, 22), 5, 5)
                font.setPixelSize(12)
                p.setFont(font)
                p.setPen(Qt.white)
                p.drawText(QRectF(9, 9, 48, 22), Qt.AlignCenter, '第 1 集')
                p.setBrush(Qt.NoBrush)
                for x in (10, 88):
                    p.drawRoundedRect(QRectF(x, 178, 15, 11), 2, 2)
                p.drawText(13, 188, '▸')
                p.drawLine(91, 182, 100, 182)
                p.drawLine(91, 185, 97, 185)
                p.drawText(30, 188, '12.8万')
                p.drawText(108, 188, '326')
                p.drawText(306, 188, '08:42')

    def empty(self, p):
        # Open inbox and a paper plane, in a 200 px illustration area.
        p.translate(20, 42)
        p.setBrush(fill())
        p.drawEllipse(QRectF(12, 111, 176, 15))
        p.setPen(QPen(QColor(BLUE), 2))
        p.setBrush(QColor('#b5e6f4'))
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in
                                 [(40, 87), (60, 54), (140, 54), (160, 87), (160, 115), (40, 115)]]))
        p.setBrush(QColor('#f2fcff'))
        p.drawRoundedRect(QRectF(67, 40, 66, 61), 6, 6)
        p.drawLine(78, 56, 110, 56)
        p.drawLine(78, 65, 119, 65)
        p.setBrush(QColor('#67c7e7'))
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in
                                 [(40, 85), (80, 85), (88, 95), (112, 95), (120, 85),
                                  (160, 85), (160, 115), (40, 115)]]))
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in [(122, 23), (165, 9), (151, 43), (142, 31)]]))
        p.drawLine(142, 31, 165, 9)
        p.setPen(QColor(muted()))
        p.drawText(QRectF(0, 188, 200, 24), Qt.AlignCenter, '暂时没有内容')


def build(key):
    return Viewfinder() if key == 'bw-crop' else Media(key)


def picture(p, area, image, radius=0):
    """Match object-fit: cover, trimming the middle of the original aspect ratio."""
    area = QRectF(area)
    view = QRectF(image.rect())
    ratio = max(area.width()/view.width(), area.height()/view.height())
    source = QRectF(0, 0, area.width()/ratio, area.height()/ratio)
    source.moveCenter(view.center())
    p.save()
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    if radius:
        path = QPainterPath()
        path.addRoundedRect(area, radius, radius)
        p.setClipPath(path, Qt.IntersectClip)
    p.drawPixmap(area, image, source)
    p.restore()
