"""Image viewing inside the gallery. All navigation stays inside this widget."""
from math import isfinite

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QLineEdit, QWidget

from ddm import theme
from .bewly_images import Strip, album
from .bewly_media import picture
from .bewly_motion import Action, BLUE, blend, foreground, move, tween, ui_font
from .bewly_parts import Item, Surface, icon, label


def control(parent, name, text, rect, symbol='', radius=17, color=0):
    button = Item(parent, text, rect, symbol=symbol, centered=not symbol, inset=0 if not symbol else 12,
                  radius=radius, ms=0, size=20)
    button.setAccessibleName(name)
    button.ink = 'white'
    button.normal = QColor(0, 0, 0, color)
    button.highlight = QColor(255, 255, 255, 35) if not color else QColor(0, 0, 0, 178)
    return button


class Viewer(QWidget):
    closed = Signal()

    def __init__(self, parent, images, opus=False):
        super().__init__(parent)
        self.setFixedSize(parent.size())
        self.setFocusPolicy(Qt.StrongFocus)
        self.images = images
        self.opus = opus
        self.page = 0
        self.pan = QPointF()
        self.rotation = 0
        self.scale = 1.
        self.current = (self.scale, self.rotation, self.pan)
        self.drag = None
        self.transition = tween(self, 120, self.interpolate, 'out')
        self.setCursor(Qt.OpenHandCursor)
        self.exit = control(self, '关闭', '', (20, 20, 44, 44), 'close', 22, 122)
        self.exit.clicked.connect(self.dismiss)
        for dx, symbol, title in ((-1, 'left', '上一张'), (1, 'right', '下一张')):
            x = 16 if dx < 0 else self.width()-60
            b = control(self, title, '', (x, self.height()//2-28, 44, 56), symbol, 8, 122)
            b.clicked.connect(lambda _, d=dx: self.select(self.page+d))
        self.bar = Surface(317 if opus else 329, 50, 25, 'rgba(0,0,0,145)', False, self)
        self.bar.move((self.width()-self.bar.width())//2, self.height()-74)
        self.counter = label(self.bar, '', (12, 16, 48, 18), 13, 'white', align=Qt.AlignCenter)
        Surface(1, 24, 0, 'rgba(255,255,255,61)', False, self.bar).move(70 if opus else 72, 13)
        self.zoom = QLineEdit(self.bar)
        self.zoom.setGeometry(120 if opus else 128, 10, 64, 30)
        self.zoom.setAlignment(Qt.AlignCenter)
        self.zoom.setAccessibleName('缩放比例')
        self.zoom.setStyleSheet('QLineEdit{background:transparent;border:none;border-radius:6px;'
                                'padding:0;color:white;font-size:13px;}'
                                'QLineEdit:hover,QLineEdit:focus{background:rgba(255,255,255,28);}')
        self.zoom.editingFinished.connect(self.apply_zoom)
        self.zoom.installEventFilter(self)
        actions = (('缩小', '−', lambda: self.rescale(self.scale-.25)),
                   ('放大', '+', lambda: self.rescale(self.scale+.25)),
                   ('适应窗口', '1:1', lambda: self.reset()), ('顺时针旋转', '↻', self.rotate))
        self.tools = []
        for x, (title, text, callback) in zip((80, 190, 230, 270) if opus else (86, 200, 242, 284), actions):
            b = control(self.bar, title, text, (x, 8, 34, 34))
            b.clicked.connect(callback)
            self.tools.append(b)
        self.hide()

    def show_image(self, i):
        # Only the live sample behind the modal is reduced for the frosted backdrop.
        host = self.parentWidget()
        reduced = (self.width()//28, self.height()//28, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self.backdrop = host.grab().scaled(*reduced)
        if self.opus:
            self.initial_fade = host.fade.currentValue()
            if self.initial_fade:
                # The thumbnail rail continues fading behind the open viewer.
                bare = QPixmap(host.size())
                host.render(bare, renderFlags=QWidget.DrawWindowBackground)
                self.bare = bare.scaled(*reduced)
        self.select(i, animate=False)
        self.show()
        self.raise_()
        self.setFocus()

    def dismiss(self):
        self.transition.stop()
        self.hide()
        self.closed.emit()

    def select(self, i, animate=True):
        self.page = i % len(self.images)
        self.counter.setText(f'{self.page+1}/{len(self.images)}')
        self.reset(animate)

    def reset(self, animate=True):
        self.rotation = 0
        self.rescale(1., animate)

    def rotate(self):
        self.rotation = (self.rotation+90) % 360
        self.transform()

    def rescale(self, value, animate=True):
        self.scale = max(.25, value)
        if self.scale <= 1:
            self.pan = QPointF()
        self.transform(animate)

    def transform(self, animate=True):
        self.transition.stop()
        self.drag = None
        self.setCursor(Qt.OpenHandCursor if self.scale > 1 else Qt.PointingHandCursor)
        self.zoom.setText(f'{int(self.scale*100+.5)}%')
        self.start = self.current
        if animate and self.start != (self.scale, self.rotation, self.pan):
            self.transition.start()
        else:
            self.interpolate(1)

    def interpolate(self, t):
        a, b, c = self.start
        self.current = (a+(self.scale-a)*t, b+(self.rotation-b)*t, c+(self.pan-c)*t)
        self.update()

    def apply_zoom(self):
        try:
            value = float(self.zoom.text().replace('%', '').strip())/100
        except ValueError:
            value = 0
        self.rescale(value if isfinite(value*100) and value > 0 else self.scale)

    def eventFilter(self, obj, event):
        if obj == self.zoom and event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Escape, Qt.Key_Enter, Qt.Key_Return):
                if event.key() == Qt.Key_Escape:
                    self.zoom.setText(f'{int(self.scale*100+.5)}%')
                self.setFocus()
                return True
        return False

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape:
            self.dismiss()
        elif key in (Qt.Key_Left, Qt.Key_Right):
            self.select(self.page+(1 if key == Qt.Key_Right else -1))
        elif key in (Qt.Key_Plus, Qt.Key_Equal, Qt.Key_Minus, Qt.Key_Underscore):
            self.rescale(self.scale+(.25 if key in (Qt.Key_Plus, Qt.Key_Equal) else -.25))
        elif key == Qt.Key_0:
            self.reset()
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.angleDelta().x()
        if delta:
            self.rescale(self.scale*(1.15 if delta > 0 else .87))
        event.accept()

    def placement(self):
        scale, angle, pan = self.current
        img = self.images[self.page]
        fit = min(1, (self.width()-144)/img.width(), (self.height()-120)/img.height())
        transform = QTransform()
        transform.translate(self.width()/2+pan.x(), self.height()/2-36+pan.y())
        transform.scale(fit*scale, fit*scale)
        transform.rotate(angle)
        transform.translate(-img.width()/2, -img.height()/2)
        return transform

    def hits_image(self, point):
        local = self.placement().inverted()[0].map(point)
        return QRectF(self.images[self.page].rect()).contains(local)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.hits_image(event.position()):
            if self.scale > 1:
                self.reset()
            else:
                self.rescale(2.)

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        if not self.hits_image(event.position()) and not self.bar.geometry().contains(event.position().toPoint()):
            self.dismiss()
        elif self.scale > 1:
            self.transition.stop()
            self.drag = event.position()-self.pan
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            self.pan = event.position()-self.drag
            self.current = (self.scale, self.rotation, self.pan)
            self.update()

    def mouseReleaseEvent(self, event):
        if self.drag is not None:
            self.drag = None
            self.setCursor(Qt.OpenHandCursor)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(self.rect(), self.backdrop)
            if self.opus and self.initial_fade:
                p.setOpacity(1-self.parentWidget().fade.currentValue()/self.initial_fade)
                p.drawPixmap(self.rect(), self.bare)
                p.setOpacity(1.)
            p.fillRect(self.rect(), QColor(18, 18, 18, 184 if self.opus else 194))
            p.setTransform(self.placement())
            p.drawPixmap(0, 0, self.images[self.page])


class ImageHost(QWidget):
    """The standalone grid emits a preview request. The parent owns the enlarged image."""
    def __init__(self, n):
        super().__init__()
        self.setFixedSize(710, 466)
        if n in (73, 74):
            self.strip = Strip(n == 73)
            self.strip.setParent(self)
            self.strip.move((710-self.strip.width())//2, (466-self.strip.height())//2)
            self.viewer = Viewer(self, self.strip.images)
            self.strip.preview.connect(self.viewer.show_image)
            self.viewer.closed.connect(self.strip.restore_focus)
        else:
            self.background = QPixmap(self.size())
            self.background.fill(QColor('#f5f6f7' if theme.is_light() else '#222427'))
            with QPainter(self.background) as p:
                p.setFont(ui_font())
                p.setPen(QColor(foreground()))
                p.drawText(QRectF(45, 104, 192, 168), Qt.AlignCenter, '云间漫游\n\n关注   粉丝   动态\n\n发布动态')
                p.drawText(QRectF(322, 118, 328, 144), Qt.AlignCenter, '暂时没有可展示的动态\n\n重新加载')
                for i in range(5):
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(BLUE if not i else foreground()))
                    p.drawEllipse(QPointF(332+i*76, 12), 22, 22)
            self.trigger = Action('查看大图')
            self.trigger.setParent(self)
            self.trigger.adjustSize()
            self.trigger.move((710-self.trigger.width())//2, (466-self.trigger.height())//2)
            self.viewer = Viewer(self, album())
            self.trigger.clicked.connect(self.open)
            self.viewer.closed.connect(self.trigger.show)
            self.viewer.closed.connect(lambda: self.update())
            self.open()

    def paintEvent(self, event):
        if hasattr(self, 'background') and self.trigger.isHidden():
            with QPainter(self) as p:
                p.drawPixmap(0, 0, self.background)

    def open(self):
        self.trigger.hide()
        self.viewer.show_image(0)


class Thumb(Action):
    def __init__(self, gallery, i):
        super().__init__('', kind='thumb', ms=180)
        self.setParent(gallery)
        self.setFocusPolicy(Qt.TabFocus)
        self.setFixedSize(44, 44)
        self.setAccessibleName(f'第 {i+1} 张')
        self.index = i
        self.clicked.connect(lambda: gallery.select(i))

    def paintEvent(self, event):
        gallery = self.parentWidget()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setOpacity(gallery.fade.currentValue())
            picture(p, QRectF(2, 2, 40, 40), gallery.images[self.index], 6)
            active = self.index == gallery.page
            edge = QColor(BLUE) if active else blend(QColor(255, 255, 255, 140), Qt.white,
                                                     self.hover.currentValue())
            p.setPen(QPen(edge, 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(1, 1, 42, 42), 7, 7)


class Opus(QWidget):
    """The strip slides independently of the large viewer."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(720, 476)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.images = album()
        self.page = self.previous = 0
        self.direction = 1
        self.slide = tween(self, 320, lambda _: self.update())
        self.slide.finished.connect(self.settle)
        self.fade = tween(self, 180, self.reveal, 'ease')
        self.thumbs = [Thumb(self, i) for i in range(len(self.images))]
        self.arrows = []
        for dx, name in ((-1, '上一张'), (1, '下一张')):
            button = Item(self, '', (10 if dx < 0 else 674, 220, 36, 36), inset=8, radius=18,
                          symbol='tabler:chevron-left' if dx < 0 else 'tabler:chevron-right')
            button.setAccessibleName(name)
            button.clicked.connect(lambda _, d=dx: self.select(self.page+d))
            self.arrows.append(button)
        self.viewer = Viewer(self, self.images, True)
        self.viewer.closed.connect(self.restore)
        self.fade.valueChanged.connect(self.viewer.update)
        self.fade.setEndValue(0.)
        self.reveal(0)

    def reveal(self, t):
        for i, b in enumerate(self.thumbs):
            b.setVisible(t > 0)
            b.move(12+i*52, round(428-8*t))
            b.update()
        for b in self.arrows:
            b.setVisible(t > 0)
            b.normal = QColor(0, 0, 0, round(115*t))
            b.highlight = QColor(0, 0, 0, round(166*t))
            b.ink = QColor(255, 255, 255, round(255*t))
            b.update()

    def enterEvent(self, event):
        if self.viewer.isHidden():
            move(self.fade, 1)

    def leaveEvent(self, event):
        move(self.fade, 0)

    def select(self, page):
        page %= len(self.images)
        if page == self.page:
            return
        self.slide.stop()
        self.previous, self.page = self.page, page
        self.direction = 1 if page == (self.previous+1) % len(self.images) else -1
        for b in self.thumbs:
            b.update()
        self.slide.start()

    def settle(self):
        self.previous = self.page
        self.update()

    def restore(self):
        self.slide.stop()
        self.page = self.viewer.page
        self.settle()
        self.setFocus()
        move(self.fade, self.underMouse())

    def open(self):
        self.slide.stop()
        self.settle()
        move(self.fade, 0)
        self.viewer.show_image(self.page)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.open()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            self.select(self.page+(1 if event.key() == Qt.Key_Right else -1))
        elif event.key() in (Qt.Key_Space, Qt.Key_Enter, Qt.Key_Return):
            self.open()
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta()
        if abs(delta.x()) > abs(delta.y()) and abs(delta.x()) >= 24:
            self.select(self.page+(1 if delta.x() < 0 else -1))
            event.accept()
        else:
            super().wheelEvent(event)

    def draw_page(self, p, i, offset):
        img = self.images[i]
        k = min(self.width()/img.width(), self.height()/img.height())
        target = QRectF(0, 0, img.width()*k, img.height()*k)
        target.moveCenter(QPointF(self.width()/2+offset, self.height()/2))
        p.drawPixmap(target, img, QRectF(img.rect()))

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            p.fillRect(self.rect(), QColor('#fff' if theme.is_light() else '#35383d'))
            if self.previous != self.page:
                dx = self.direction*self.width()
                x = -dx*self.slide.currentValue()
                self.draw_page(p, self.previous, x)
                self.draw_page(p, self.page, dx+x)
            else:
                self.draw_page(p, self.page, 0)
            p.setBrush(QColor(0, 0, 0, 107))
            p.setPen(Qt.NoPen)
            area = QRectF(673, 442, 35, 22)
            p.drawRoundedRect(area, 11, 11)
            p.setFont(ui_font(12))
            p.setPen(Qt.white)
            p.drawText(area, Qt.AlignCenter, f'{self.page+1}/{len(self.images)}')
