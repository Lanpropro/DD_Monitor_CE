"""Image viewing inside the gallery. All navigation stays inside this widget."""
from math import isfinite
import re

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QLineEdit, QWidget

from ddm import theme
from .bewly_buttons import ButtonOutline
from .bewly_images import Strip, album
from .bewly_media import picture
from .bewly_motion import Action, BLUE, foreground, move, timing, tween, ui_font
from .bewly_parts import Item, Surface, icon, label


class ViewerButton(Action):
    def __init__(self, parent, name, text, rect, symbol='', radius=17, size=20):
        super().__init__(text, kind='viewer', ms=0)
        self.setParent(parent)
        self.setFixedSize(*rect[2:])
        self.move(*rect[:2])
        self.setAccessibleName(name)
        self.symbol, self.radius, self.icon_size = symbol, radius, size
        self.normal = QColor(0, 0, 0, 122 if self.width() == 44 else 0)
        self.highlight = QColor(0, 0, 0, 184)
        if text:
            font = ui_font(size)
            if text == '↻':
                font.setFamily('Segoe UI Emoji')
            font.setStyleStrategy(QFont.NoSubpixelAntialias)
            self.glyph_font = font

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            area = QRectF(self.rect())
            p.setPen(Qt.NoPen)
            p.setBrush(self.highlight if self.hover.currentValue() else self.normal)
            p.drawRoundedRect(area, self.radius, self.radius)
            if self.symbol:
                icon(p, self.symbol, area.center().x(), area.center().y(), self.icon_size, 'white')
            else:
                p.setPen(Qt.white)
                p.setFont(self.glyph_font)
                p.drawText(area, Qt.AlignCenter, self.text())

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
        elif event.key() in (Qt.Key_Left, Qt.Key_Right):
            event.ignore()
        else:
            super().keyPressEvent(event)


class ZoomField(QLineEdit):
    def __init__(self, parent, opus):
        super().__init__(parent)
        self.setGeometry(121 if opus else 127, 10, 64, 30)
        self.setAlignment(Qt.AlignCenter)
        self.setAccessibleName('缩放比例')
        self.setFont(ui_font(13))
        selected = '111,189,227' if theme.is_light() else '35,119,156'
        self.setStyleSheet('QLineEdit{background:transparent;border:none;padding:0 4px;color:white;font-size:13px;'
                           f'selection-color:white;selection-background-color:rgba({selected},173);}}')
        self.tint = tween(self, 150, lambda _: self.update(), 'ease' if opus else 'standard')
        self.tint.setEndValue(0.)
        self.first_press = False

    def event(self, event):
        if event.type() in (QEvent.Enter, QEvent.Leave, QEvent.FocusIn, QEvent.FocusOut):
            active = (event.type() in (QEvent.Enter, QEvent.FocusIn)
                      or (event.type() == QEvent.Leave and self.hasFocus())
                      or (event.type() == QEvent.FocusOut and self.underMouse()))
            if self.tint.endValue() != active:
                move(self.tint, active)
        return super().event(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.first_press = event.reason() == Qt.MouseFocusReason
        self.selectAll()

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if self.first_press:
            self.first_press = False
            self.selectAll()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, round(36*self.tint.currentValue())))
            p.drawRoundedRect(QRectF(self.rect()), 15, 15)
        super().paintEvent(event)


class Viewer(QWidget):
    closed = Signal()

    def __init__(self, parent, images, opus=False):
        super().__init__(parent)
        self.setFixedSize(parent.size())
        # The viewer takes focus on open but, like tabindex=-1, is not a Tab stop.
        self.setFocusPolicy(Qt.ClickFocus)
        self.images = images
        self.opus = opus
        self.page = 0
        self.pan = QPointF()
        self.rotation = 0
        self.scale = 1.
        self.current = (self.scale, self.rotation, self.pan)
        self.drag = None
        self.transition = tween(self, 120, self.interpolate, 'out')
        # The opus drawer paints the viewer before focusing it on the next frame.
        self.focus_delay = tween(self, 17 if opus else 0, lambda _: self.update(), 'linear')
        self.setCursor(Qt.OpenHandCursor)
        self.exit = ViewerButton(self, '关闭', '×' if opus else '', (20, 20, 44, 44),
                                 '' if opus else 'tabler:x', 22, 28 if opus else 28.8)
        self.exit.clicked.connect(self.dismiss)
        for dx, symbol, title in ((-1, 'left', '上一张'), (1, 'right', '下一张')):
            x = 16 if dx < 0 else self.width()-60
            b = ViewerButton(self, title, '', (x, self.height()//2-28, 44, 56),
                             'tabler:chevron-'+symbol, 10 if opus else 8, 24 if opus else 38.4)
            b.clicked.connect(lambda _, d=dx: self.select(self.page+d))
        self.bar = Surface(317 if opus else 329, 50, 25, f'rgba(0,0,0,{140 if opus else 148})', False, self)
        self.bar.move((self.width()-self.bar.width())//2, self.height()-74)
        self.counter = label(self.bar, '', (12, 16, 48, 18), 13, 'white', align=Qt.AlignCenter)
        Surface(1, 24, 0, 'rgba(255,255,255,61)', False, self.bar).move(70 if opus else 72, 13)
        self.zoom = ZoomField(self.bar, opus)
        self.zoom.installEventFilter(self)
        actions = (('缩小', '−', lambda: self.rescale(self.scale-.25)),
                   ('放大', '+', lambda: self.rescale(self.scale+.25)),
                   ('适应窗口', '1:1', lambda: self.reset()), ('顺时针旋转', '↻', self.rotate))
        self.tools = []
        for x, (title, text, callback) in zip((81, 191, 231, 271) if opus else (85, 199, 241, 283), actions):
            b = ViewerButton(self.bar, title, text, (x, 8, 34, 34))
            b.clicked.connect(callback)
            self.tools.append(b)
        QWidget.setTabOrder(self.tools[0], self.zoom)
        if opus:
            for button in self.findChildren(ViewerButton):
                ButtonOutline(button, button.radius)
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
                with QPainter(bare) as painter:
                    host.draw_stage(painter)
                self.bare = bare.scaled(*reduced)
        self.select(i, animate=False)
        self.show()
        self.raise_()
        self.focus_delay.start()
        self.setFocus()

    def dismiss(self):
        self.transition.stop()
        self.focus_delay.stop()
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
        # Both viewers strip whitespace and percent signs before Number.parseFloat.
        raw = re.sub(r'[%\s]', '', self.zoom.text())
        number = re.match(r'[+]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?', raw)
        value = float(number[0])/100 if number else 0
        self.rescale(value if isfinite(value*100) and value > 0 else self.scale)

    def eventFilter(self, obj, event):
        if obj == self.zoom and event.type() == QEvent.FocusOut:
            if self.zoom.text() != f'{int(self.scale*100+.5)}%':
                self.apply_zoom()
        if obj == self.zoom and event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Enter, Qt.Key_Return):
                self.apply_zoom()
                self.zoom.selectAll()
                return True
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
            p.resetTransform()
            p.setRenderHint(QPainter.Antialiasing)
            if self.hasFocus() and self.focus_delay.currentTime() == self.focus_delay.duration():
                p.setPen(QPen(QColor(0, 161, 214, 204), 2))
                p.drawRect(QRectF(self.rect()))
            p.setPen(Qt.NoPen)
            rect = QRectF(self.bar.geometry())
            exterior = QPainterPath()
            exterior.addRect(QRectF(self.rect()))
            exterior.addRoundedRect(rect, 25, 25)
            p.setClipPath(exterior)
            shadow = rect.translated(0, 8)
            for i in range(-24, 25):
                p.setBrush(QColor(0, 0, 0, 2 if abs(i) < 14 else 1))
                p.drawRoundedRect(shadow.adjusted(-i, -i, i, i), 25+i, 25+i)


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
        self.setFixedSize(44, 44)
        self.setAccessibleName(f'查看第 {i+1} 张')
        self.index = i
        self.clicked.connect(lambda: gallery.select(i))

    def paintEvent(self, event):
        gallery = self.parentWidget()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            active = self.index == gallery.previous
            p.setOpacity(gallery.fade.currentValue() * (1 if active else .88))
            picture(p, QRectF(2, 2, 40, 40), gallery.images[self.index], 6)
            edge = QColor(BLUE) if active else QColor(255, 255, 255, 140)
            p.setPen(QPen(edge, 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(1, 1, 42, 42), 7, 7)


class Opus(QWidget):
    """The strip slides independently of the large viewer."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(720, 476)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.pressed_page = None
        self.images = album()
        self.page = self.previous = 0
        self.direction = 1
        self.wheel_delta = 0
        self.wheel_reset = QTimer(self, singleShot=True, interval=220)
        self.wheel_lock = QTimer(self, singleShot=True, interval=520)
        self.outlined = None
        self.slide = tween(self, 320, lambda _: self.update())
        self.slide.finished.connect(self.settle)
        self.fade = tween(self, 180, self.reveal, 'ease')
        self.arrows = []
        for dx, name in ((-1, '上一张'), (1, '下一张')):
            button = Item(self, '', (10 if dx < 0 else 674, 220, 36, 36), inset=9, radius=18, ms=150,
                          symbol='tabler:chevron-left' if dx < 0 else 'tabler:chevron-right')
            button.icon_size = 18
            button.setFocusPolicy(Qt.StrongFocus)
            button.setProperty('outerFocus', True)
            button.hover.setEasingCurve(timing('ease'))
            button.setAccessibleName(name)
            button.clicked.connect(lambda _, d=dx: self.select(self.page+d))
            self.arrows.append(button)
        self.thumbs = [Thumb(self, i) for i in range(len(self.images))]
        self.viewer = Viewer(self, self.images, True)
        self.viewer.closed.connect(self.restore)
        self.fade.valueChanged.connect(self.viewer.update)
        self.fade.setEndValue(0.)
        self.reveal(0)
        for widget in (self, *self.arrows, *self.thumbs):
            widget.installEventFilter(self)

    def reveal(self, t):
        # Opacity zero still has keyboard targets. Only the modal removes them.
        self.update()
        for i, b in enumerate(self.thumbs):
            b.move(12+i*52, round(428-8*t))
            b.update()
        for b in self.arrows:
            b.normal = QColor(0, 0, 0, round(115*t))
            b.highlight = QColor(0, 0, 0, round(166*t))
            b.ink = QColor(255, 255, 255, round(255*t))
            b.update()

    def update_navigation(self):
        focused = any(w.hasFocus() for w in (self, *self.arrows, *self.thumbs))
        visible = self.viewer.isHidden() and (self.underMouse() or focused)
        if self.fade.endValue() != visible:
            move(self.fade, visible)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.FocusIn, QEvent.FocusOut):
            keyboard = event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
            self.outlined = obj if obj is not self and event.type() == QEvent.FocusIn and keyboard else None
            self.update_navigation()
            self.update()
        elif event.type() == QEvent.MouseButtonPress:
            self.outlined = None
            self.update()
        elif event.type() == QEvent.KeyPress and obj is not self:
            self.outlined = obj
            self.update()
            if event.key() in (Qt.Key_Left, Qt.Key_Right):
                self.keyPressEvent(event)
                return True
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                obj.click()
                return True
        return super().eventFilter(obj, event)

    def enterEvent(self, event):
        if self.viewer.isHidden():
            self.setFocus(Qt.MouseFocusReason)
            self.update_navigation()

    def leaveEvent(self, event):
        # The stage gives up its own focus, but a focused button keeps the rail visible.
        if self.hasFocus():
            self.clearFocus()
        self.update_navigation()

    def select(self, page):
        page %= len(self.images)
        if page == self.page or self.previous != self.page:
            return
        self.wheel_delta = 0
        self.previous, self.page = self.page, page
        self.direction = 1 if page == (self.previous+1) % len(self.images) else -1
        self.slide.start()

    def settle(self):
        self.previous = self.page
        self.update()

    def restore(self):
        self.select(self.viewer.page)
        for button in (*self.arrows, *self.thumbs):
            button.show()
        if self.underMouse():
            self.setFocus(Qt.MouseFocusReason)
        self.update_navigation()

    def open(self, page=None):
        self.slide.stop()
        self.settle()
        move(self.fade, 0)
        self.viewer.show_image(self.page if page is None else page)
        for button in (*self.arrows, *self.thumbs):
            button.hide()

    def page_at(self, point):
        return next((i for i, rect in self.page_rects() if rect.contains(point)), None)

    def mouseMoveEvent(self, event):
        self.setCursor(Qt.PointingHandCursor if self.page_at(event.position()) is not None else Qt.ArrowCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.pressed_page = self.page_at(event.position())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            page, self.pressed_page = self.pressed_page, None
            if page is not None and self.page_at(event.position()) == page:
                self.open(page)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            self.select(self.page+(1 if event.key() == Qt.Key_Right else -1))
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event):
        delta = event.pixelDelta() or event.angleDelta()
        if abs(delta.x()) <= abs(delta.y()):
            super().wheelEvent(event)
            return
        event.accept()
        if self.wheel_lock.isActive() or self.previous != self.page:
            return
        if not self.wheel_reset.isActive():
            self.wheel_delta = 0
        self.wheel_reset.start()
        self.wheel_delta -= delta.x()
        if abs(self.wheel_delta) >= 96:
            self.wheel_lock.start()
            self.select(self.page+(1 if self.wheel_delta > 0 else -1))

    def page_rects(self):
        dx = self.direction*self.width()
        x = -dx*self.slide.currentValue()
        pages = ((self.page, 0),) if self.previous == self.page else ((self.previous, x), (self.page, dx+x))
        for i, offset in pages:
            img = self.images[i]
            k = min(self.width()/img.width(), self.height()/img.height())
            target = QRectF(0, 0, img.width()*k, img.height()*k)
            target.moveCenter(QPointF(self.width()/2+offset, self.height()/2))
            yield i, target

    @staticmethod
    def shadow(p, area, radius):
        # The translucent counter and the thumbnails have a 2px offset and a 10px blur.
        p.save()
        outside = QPainterPath()
        outside.addRect(area.adjusted(-12, -12, 12, 12))
        outside.addRoundedRect(area, radius, radius)
        p.setClipPath(outside, Qt.IntersectClip)
        for spread, alpha in ((-5, 10), (-3, 10), (-1, 11), (1, 11), (3, 10), (5, 7), (7, 4), (9, 2)):
            p.setBrush(QColor(0, 0, 0, alpha))
            p.drawRoundedRect(area.translated(0, 2).adjusted(-spread, -spread, spread, spread),
                              radius+spread, radius+spread)
        p.restore()

    def draw_stage(self, p):
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor('#fff' if theme.is_light() else '#35383d'))
        for i, target in self.page_rects():
            img = self.images[i]
            p.drawPixmap(target, img, QRectF(img.rect()))
        p.setPen(Qt.NoPen)
        area = QRectF(672.8, 441.6, 35.2, 22.4)
        self.shadow(p, area, 11)
        p.setBrush(QColor(0, 0, 0, 107))
        p.drawRoundedRect(area, 11, 11)
        p.setFont(ui_font(12))
        p.setPen(Qt.white)
        p.drawText(area, Qt.AlignCenter, f'{self.previous+1}/{len(self.images)}')

    def paintEvent(self, event):
        with QPainter(self) as p:
            self.draw_stage(p)
            if self.fade.currentValue():
                p.setPen(Qt.NoPen)
                p.setOpacity(self.fade.currentValue())
                if self.outlined in self.arrows:
                    p.setPen(QPen(QColor(0, 161, 214, 102), 2))
                    p.setBrush(Qt.NoBrush)
                    p.drawEllipse(QRectF(self.outlined.geometry()).adjusted(-3, -3, 3, 3))
                    p.setPen(Qt.NoPen)
                p.setClipRect(QRectF(12, self.thumbs[0].y()-2, 644, 50))
                for thumb in self.thumbs:
                    rect = QRectF(thumb.geometry())
                    if thumb.index == self.previous:
                        p.setBrush(QColor(BLUE))
                        p.drawRoundedRect(rect.adjusted(-1, -1, 1, 1), 9, 9)
                    else:
                        self.shadow(p, rect, 8)
                    if thumb is self.outlined:
                        p.setPen(QPen(QColor(0, 161, 214, 102), 2))
                        p.setBrush(Qt.NoBrush)
                        p.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), 11, 11)
                        p.setPen(Qt.NoPen)
