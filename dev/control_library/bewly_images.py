"""Local image grid and horizontal gallery with shared viewer artwork."""
from PySide6.QtCore import QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QGraphicsDropShadowEffect, QWidget

from .bewly_media import landscape, picture
from .bewly_motion import Action, BLUE, move, timing, tween
from .bewly_parts import icon


def album():
    return [landscape(w, h) for w, h in ((720, 420), (540, 720), (640, 480))]


class ImageButton(QAbstractButton):
    """A tab stop per image. The enclosing strip handles continuous pointer drags."""
    def __init__(self, strip, i, rect):
        super().__init__(strip)
        self.i = i
        self.setAccessibleName(f'查看第 {i+1} 张图片')
        self.setFocusPolicy(Qt.TabFocus)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setGeometry(rect.toAlignedRect())
        self.area = rect.translated(-self.x(), -self.y())
        self.keyboard = False
        self.clicked.connect(lambda: strip.preview.emit(i))

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.keyboard = event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        strip = self.parentWidget()
        strip.index = self.i
        if not strip.grid and not self.geometry().intersects(strip.rect()):
            strip.slide.stop()
            strip.shift(strip.cells[self.i].center().x()-strip.width()/2)
        strip.update_arrows()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.parentWidget().update_arrows()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
        elif event.key() in (Qt.Key_Left, Qt.Key_Right):
            self.parentWidget().keyPressEvent(event)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            if self.hasFocus() and self.keyboard:
                p.setRenderHint(QPainter.Antialiasing)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(BLUE))
                p.drawRoundedRect(self.area, 12, 12)
            picture(p, self.area, self.parentWidget().images[self.i], 12)


class ArrowShadow(QGraphicsDropShadowEffect):
    def draw(self, painter):
        super().draw(painter)
        # The keyboard ring sits outside the button, in its shadow margin.
        if self.parent().hasFocus():
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(Qt.white, 2))
            painter.drawEllipse(self.sourceBoundingRect().adjusted(-3, -3, 3, 3))
            painter.restore()


class Arrow(Action):
    def __init__(self, parent, direction):
        super().__init__('', kind='nav')
        self.setParent(parent)
        self.setFixedSize(32, 32)
        self.setAccessibleName('上一张' if direction < 0 else '下一张')
        self.direction = direction
        self.press.setEasingCurve(timing('standard'))
        shadow = ArrowShadow(self)
        shadow.setOffset(0, 4*self.devicePixelRatioF())
        shadow.setBlurRadius(12*self.devicePixelRatioF())
        shadow.setColor(QColor(0, 0, 0, 71))
        self.setGraphicsEffect(shadow)
        self.move(8 if direction < 0 else parent.width()-40, (parent.height()-32)//2)
        self.setFocusPolicy(Qt.NoFocus)
        self.revealed = False
        self.fade = tween(self, 150, lambda _: self.update())
        self.fade.finished.connect(lambda: self.setVisible(self.fade.currentValue() > 0))
        self.hide()

    def reveal(self, visible, scrolled):
        if self.revealed == visible:
            return
        self.revealed = visible
        if not visible and self.hasFocus():
            self.parentWidget().setFocus()
        self.setFocusPolicy(Qt.TabFocus if visible else Qt.NoFocus)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, not visible)
        if visible:
            self.show()
        if self.fade.duration():
            # A scroll updates arrow availability on the next animation frame.
            delay = 17 if scrolled else 0
            self.fade.setDuration(150+delay)
            self.fade.setEasingCurve(timing('standard', delay/(150+delay)))
        move(self.fade, visible)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            # The arrow can disappear at the end of a scroll. Keep focus on its track.
            self.parentWidget().setFocus(Qt.MouseFocusReason)
        super().mousePressEvent(event)
        self.held = self.isDown()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Enter, Qt.Key_Return):
            self.click()
        elif event.key() in (Qt.Key_Left, Qt.Key_Right):
            self.parentWidget().keyPressEvent(event)
        else:
            super().keyPressEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.parentWidget().update_arrows()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.parentWidget().update_arrows()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setOpacity(self.fade.currentValue())
            p.translate(16, 16)
            scale = 1-.04*self.press.currentValue()
            p.scale(scale, scale)
            p.translate(-16, -16)
            p.setPen(QPen(QColor(255, 255, 255, 31), 1))
            p.setBrush(QColor(15, 20, 25, round(184+40*self.hover.currentValue())))
            p.drawEllipse(QRectF(.5, .5, 31, 31))
            icon(p, 'left' if self.direction < 0 else 'right', 16, 16, 19, Qt.white)


class Strip(QWidget):
    preview = Signal(int)

    def __init__(self, grid):
        super().__init__()
        self.grid = grid
        self.images = album()
        self.setFixedSize(*((360, 115) if grid else (420, 196)))
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setAccessibleName('动态图片网格' if grid else '动态图片横廊')
        self.start = None
        self.offset = 0
        self.dragging = False
        self.hot = False
        self.index = 0
        if grid:
            self.cells = [QRectF(i*368/3, 0, 344/3, 344/3) for i in range(3)]
        else:
            self.cells = [QRectF(0, 0, 336, 196), QRectF(344, 0, 147, 196), QRectF(499, 0, 261, 196)]
        self.items = [ImageButton(self, i, rect) for i, rect in enumerate(self.cells)]
        if not grid:
            self.prev, self.next = Arrow(self, -1), Arrow(self, 1)
            self.prev.clicked.connect(lambda: self.scroll_to(-1))
            self.next.clicked.connect(lambda: self.scroll_to(1))
            self.slide = tween(self, 295, self.shift, 'gallery', delay=5)

    def shift(self, x):
        self.offset = max(0, min(340, round(x)))
        for item, rect in zip(self.items, self.cells):
            item.move(int(rect.x())-self.offset, 0)
        self.update_arrows(scrolled=True)

    def wheelEvent(self, event):
        delta = event.pixelDelta() if not event.pixelDelta().isNull() else event.angleDelta()
        dx = delta.x() or (delta.y() if event.modifiers() & Qt.ShiftModifier else 0)
        if self.grid or not dx:
            event.ignore()
            return
        self.slide.stop()
        self.shift(self.offset-dx)
        event.accept()

    def scroll_to(self, direction):
        if self.grid:
            return
        self.slide.stop()
        target = 340. if direction > 0 else 0.
        if not self.slide.duration():
            self.shift(target)
            return
        # Changing endpoints at the previous playhead can briefly hide the wrong arrow.
        with QSignalBlocker(self.slide):
            self.slide.setStartValue(float(self.offset))
            self.slide.setEndValue(target)
            self.slide.setCurrentTime(0)
        self.slide.start()

    def update_arrows(self, scrolled=False):
        if not self.grid:
            show = self.hot or self.hasFocus() or any(item.hasFocus() for item in (*self.items, self.prev, self.next))
            self.prev.reveal(show and self.offset > 1, scrolled)
            self.next.reveal(show and self.offset < 339, scrolled)

    def restore_focus(self):
        item = self.items[self.index]
        item.setFocus(Qt.TabFocusReason if item.keyboard else Qt.MouseFocusReason)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.update_arrows()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update_arrows()

    def enterEvent(self, event):
        self.hot = True
        self.update_arrows()

    def leaveEvent(self, event):
        self.hot = False
        self.update_arrows()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        if not self.grid:
            self.slide.stop()
        self.start = event.position().x()
        self.initial = self.offset
        self.dragging = False
        for item in self.items:
            if item.geometry().contains(event.position().toPoint()):
                self.index = item.i
                item.keyboard = False
                item.setFocus(Qt.MouseFocusReason)
                break

    def mouseMoveEvent(self, event):
        if self.grid or self.start is None:
            return
        dx = event.position().x()-self.start
        if self.dragging or abs(dx) >= 8:
            self.dragging = True
            self.setCursor(Qt.ClosedHandCursor)
            self.shift(self.initial-dx)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.start is None:
            return
        start, self.start = self.start, None
        self.setCursor(Qt.PointingHandCursor)
        if self.dragging:
            self.dragging = False
            return
        item = self.items[self.index]
        if item.geometry().contains(event.position().toPoint()) and item.x() <= start < item.x()+item.width():
            item.click()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            direction = 1 if event.key() == Qt.Key_Right else -1
            if self.grid:
                self.items[(self.index+direction) % len(self.cells)].setFocus(Qt.TabFocusReason)
            else:
                self.scroll_to(direction)
        elif event.key() in (Qt.Key_Space, Qt.Key_Enter, Qt.Key_Return):
            self.preview.emit(self.index)
        else:
            super().keyPressEvent(event)
