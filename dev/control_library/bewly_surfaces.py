"""Self-contained input surfaces for the BewlyCat gallery."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QPalette, QColor, QPainter, QPen, QPainterPath, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QWidget, QSlider, QLineEdit, QSpinBox, QKeySequenceEdit
from ddm import theme
from .bewly_inputs import fill, muted
from .bewly_motion import BLUE, blend, dot_shadow, foreground, secondary, tertiary, tween, move, ui_font


class Switch(QAbstractButton):
    def __init__(self, name, *, checked=False):
        super().__init__()
        self.setCheckable(True)
        self.keyboard_focus = False
        self.setAccessibleName(name)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(56, 36)
        self.slide = tween(self, 250, lambda _: self.update(), 'press')
        self.hover = tween(self, 250, lambda _: self.update(), 'ease')
        self.color = tween(self, 250, lambda _: self.update(), 'ease')
        self.press = tween(self, 250, lambda _: self.update(), 'press')
        for effect in self.slide, self.color, self.hover, self.press:
            if not effect.duration():
                effect.setEndValue(float(checked and effect in (self.slide, self.color)))
            elif checked and effect in (self.slide, self.color):
                effect.setCurrentTime(effect.duration())
        self.toggled.connect(lambda on: move(self.slide, on))
        self.toggled.connect(lambda on: move(self.color, on))
        self.pressed.connect(lambda: move(self.press, 1))
        self.released.connect(lambda: move(self.press, 0))

    def enterEvent(self, e):
        move(self.hover, 1)

    def leaveEvent(self, e):
        move(self.hover, 0)

    def focusInEvent(self, e):
        self.keyboard_focus = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        super().focusInEvent(e)

    def mousePressEvent(self, e):
        self.keyboard_focus = False
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Space:
            self.keyboard_focus = True
        super().keyPressEvent(e)

    def paintEvent(self, event):
        t = self.slide.currentValue()
        u = self.color.currentValue()
        h = self.hover.currentValue()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            r = QRectF(6, 6, 44, 24)
            if not self.isEnabled():
                p.setOpacity(.5)
            if self.text():
                p.setPen(QColor(foreground()))
                p.setFont(ui_font())
                p.drawText(QRectF(0, 0, self.width()-56, 36), Qt.AlignVCenter, self.text())
                p.translate(self.width()-56, 0)
            for i in range(1, 7):
                p.setPen(QPen(QColor(0, 161, 214, int((7-i)*5*h*u)), i*2))
                p.drawRoundedRect(r, 12, 12)
            p.setPen(QPen(blend(QColor(131, 131, 145, 42), BLUE, u), 1))
            p.setBrush(blend(blend(fill(), fill(2), h), QColor(0, 161, 214, round(153+51*h)), u))
            p.drawRoundedRect(r.adjusted(.5, .5, -.5, -.5), 12, 12)
            if self.hasFocus() and self.keyboard_focus:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(0, 161, 214, 102), 2))
                p.drawRoundedRect(r.adjusted(-3, -3, 3, 3), 15, 15)
            p.setPen(Qt.NoPen)
            p.setBrush(Qt.white)
            radius = 10-self.press.currentValue()
            p.drawEllipse(QPointF(18+t*20, 18), radius, radius)


class Slider(QSlider):
    def __init__(self, value=48, *, compact=False):
        super().__init__(Qt.Horizontal)
        self.compact = compact
        self.keyboard_focus = False
        self.pointer = None
        self.setRange(*(30, 70) if compact else (0, 100))
        self.setSingleStep(5 if compact else 1)
        self.setValue(value)
        # The compact track has a 4px gap and a 2px keyboard outline on each side.
        self.margin = 6 if compact else 0
        self.radius = 8 if compact else 9
        self.setFixedWidth(141 if compact else 239)
        self.setFixedHeight(28)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.ring = tween(self, 300, lambda _: self.update(), 'ease')
        self.ring.setEndValue(0.)
        self.valueChanged.connect(self.update_ring)

    def thumb_x(self):
        edge = self.margin + self.radius
        ratio = (self.value()-self.minimum())/(self.maximum()-self.minimum())
        return edge + (self.width()-2*edge)*ratio

    def on_thumb(self, pos):
        return (abs(pos.x()-self.thumb_x()) <= self.radius
                and abs(pos.y()-self.height()/2) <= self.radius)

    def update_ring(self):
        hot = self.pointer is not None and self.on_thumb(self.pointer)
        if not self.compact and self.ring.endValue() != hot:
            move(self.ring, hot)

    def seek(self, e):
        edge = self.margin + self.radius
        ratio = (e.position().x()-edge)/(self.width()-2*edge)
        units = (self.maximum()-self.minimum())/self.singleStep()
        self.setValue(self.minimum()+int(units*ratio+.5)*self.singleStep())

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.keyboard_focus = False
            self.setSliderDown(True)
            self.pointer = e.position()
            if not self.on_thumb(self.pointer):
                self.seek(e)
            self.update_ring()
            self.update()

    def mouseMoveEvent(self, e):
        self.pointer = e.position()
        if self.isSliderDown():
            self.seek(e)
        self.update_ring()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.setSliderDown(False)

    def leaveEvent(self, e):
        self.pointer = None
        self.update_ring()
        super().leaveEvent(e)

    def focusInEvent(self, e):
        self.keyboard_focus = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        super().focusInEvent(e)

    def focusOutEvent(self, e):
        self.keyboard_focus = False
        super().focusOutEvent(e)

    def keyPressEvent(self, e):
        self.keyboard_focus = True
        super().keyPressEvent(e)
        self.update()

    def paintEvent(self, e):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            ratio = (self.value()-self.minimum())/(self.maximum()-self.minimum())
            y, x = self.height()/2, self.thumb_x()
            h = 4 if self.compact else 10
            track = QRectF(self.margin, y-h/2, self.width()-2*self.margin, h)
            path = QPainterPath()
            path.addRoundedRect(track, h/2, h/2)
            p.fillPath(path, fill(2 if self.compact else 1))
            p.save()
            p.setClipPath(path)
            p.fillRect(QRectF(track.x(), track.y(), track.width()*ratio, h), QColor(BLUE))
            if not self.compact:
                p.setPen(QPen(QColor(131, 131, 145, 41), 4))
                p.drawPath(path)
            p.restore()
            if self.compact:
                p.setPen(Qt.NoPen)
                dot_shadow(p, QPointF(x, y), self.radius)
                p.setPen(QPen(QColor('#ffffff' if theme.is_light() else '#34373c'), 2))
                p.setBrush(QColor(BLUE))
                p.drawEllipse(QPointF(x, y), 7, 7)
                if self.keyboard_focus:
                    p.setPen(QPen(QColor(BLUE), 2))
                    p.setBrush(Qt.NoBrush)
                    p.drawRoundedRect(track.adjusted(-5, -5, 5, 5), 7, 7)
            else:
                edge = blend(QColor(131, 131, 145, 41), BLUE, self.ring.currentValue())
                p.setPen(Qt.NoPen)
                p.setBrush(Qt.white)
                p.drawEllipse(QPointF(x, y), 9, 9)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(edge, 2))
                p.drawEllipse(QPointF(x, y), 10, 10)


class Amount(QSpinBox):
    def __init__(self):
        super().__init__()
        self.setButtonSymbols(QSpinBox.NoButtons)
        self.setFixedSize(94, 32)
        self.setRange(0, 100)
        self.setAlignment(Qt.AlignRight)
        self.setStyleSheet(f'QSpinBox{{background:transparent;border:none;padding:2px;color:{foreground()};}}'
                           f'QLineEdit{{background:transparent;border:none;color:{foreground()};'
                           'font-size:13px;padding:0;}}')
        self.ring = tween(self, 300, lambda _: self.update(), 'material')
        self.ring.setEndValue(0.)

    def keyPressEvent(self, event):
        super().keyPressEvent(event)
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.lineEdit().deselect()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            body = QRectF(self.rect()).adjusted(2, 2, -2, -2)
            p.setBrush(fill())
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(body, 8, 8)
            width = 2*self.ring.currentValue()
            if width:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(0, 161, 214, round(255*self.ring.currentValue())), width))
                r = width/2
                p.drawRoundedRect(body.adjusted(-r, -r, r, r), 8+r, 8+r)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        move(self.ring, 1)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        move(self.ring, 0)


class Shortcut(QKeySequenceEdit):
    def __init__(self, sequence):
        super().__init__(sequence)
        self.setMaximumSequenceLength(1)
        self.setFixedSize(64, 32)
        self.findChild(QLineEdit).hide()
        self.setFocusPolicy(Qt.StrongFocus)
        self.setEnabled(False)
        self.keySequenceChanged.connect(self.sync_width)

    def sync_width(self):
        width = QFontMetricsF(ui_font(13)).horizontalAdvance(self.keySequence().toString())+29
        self.setFixedWidth(min(184, max(124 if self.isEnabled() else 64, round(width))))
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            editing = self.isEnabled()
            p.setPen(QPen(QColor('#e5e7eb'), 1))
            p.setBrush(QColor('#ffffff' if theme.is_light() else '#35383d'))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5), 3.75, 3.75)
            if editing:
                p.setPen(QPen(QColor(BLUE), 2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 4.75, 4.75)
            p.setFont(ui_font(13))
            p.setPen(QColor(foreground()))
            text = self.keySequence().toString() or '请按下快捷键'
            p.drawText(self.rect(), Qt.AlignCenter, p.fontMetrics().elidedText(text, Qt.ElideRight, self.width()-10))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.clear()
            self.editingFinished.emit()
            return
        super().keyPressEvent(event)


class Input(QLineEdit):
    def __init__(self, placeholder):
        super().__init__()
        self.setPlaceholderText(placeholder)
        self.setFont(ui_font())
        self.setMinimumWidth(190)
        self.setFixedHeight(38)
        self.setTextMargins(12, 0, 12, 1)
        self.setStyleSheet(f'QLineEdit{{padding:0;background:transparent;border:none;color:{foreground()};font-size:15px;}}')
        palette = self.palette()
        palette.setColor(QPalette.PlaceholderText, QColor(tertiary()))
        self.setPalette(palette)
        self.focus = tween(self, 300, lambda _: self.update(), 'material')
        self.focus.setEndValue(0.)

    def paintEvent(self, e):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor(0, 161, 214, round(255*self.focus.currentValue())), 2))
            p.setBrush(fill())
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 9, 9)
        super().paintEvent(e)

    def focusInEvent(self, e):
        super().focusInEvent(e)
        move(self.focus, 1)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        move(self.focus, 0)


class ShadowCurve(QWidget):
    """A piecewise-linear opacity curve with movable, independent stops."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(280, 160)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.stops = [[0, 0], [30, 18], [70, 72], [100, 92]]
        self.selected = None
        self.dragging = False
        self.setAccessibleName('阴影曲线')

    @staticmethod
    def point(stop):
        return QPointF(16+stop[0]*2.48, 144-stop[1]*1.28)

    def hit(self, pos):
        for stop in self.stops:
            d = pos-self.point(stop)
            if d.x()**2+d.y()**2 <= 100:
                return stop
        return None

    def opacity(self, x):
        stops = sorted(self.stops)
        for a, b in zip(stops, stops[1:]):
            if a[0] <= x <= b[0]:
                return a[1]+(b[1]-a[1])*(x-a[0])/(b[0]-a[0])
        return None

    def add(self, x, y):
        if 0 < x < 100 and not any(s[0] == x for s in self.stops):
            self.selected = [x, min(100, max(0, y))]
            self.stops.append(self.selected)

    def remove(self, stop):
        if stop and 0 < stop[0] < 100:
            self.stops.remove(stop)
            self.selected = None
            self.dragging = False

    def change(self, x, y):
        if self.selected[0] not in (0, 100):
            x = min(99, max(1, x))
            if not any(s[0] == x for s in self.stops):
                self.selected[0] = x
        self.selected[1] = min(100, max(0, y))
        self.update()

    def mousePressEvent(self, event):
        pos = event.position()
        stop = self.hit(pos)
        if event.button() == Qt.RightButton:
            self.remove(stop)
        elif event.button() == Qt.LeftButton:
            self.selected = stop
            if not stop:
                x = round((pos.x()-16)/2.48)
                v = self.opacity(x)
                if v is not None and abs(self.point((x, v)).y()-pos.y()) <= 8:
                    self.add(x, round((144-pos.y())/1.28))
            self.dragging = self.selected is not None
        self.update()

    def mouseMoveEvent(self, event):
        pos = event.position()
        x = round((pos.x()-16)/2.48)
        if self.dragging:
            self.change(x, round((144-pos.y())/1.28))
            return
        v = self.opacity(x)
        self.setCursor(Qt.OpenHandCursor if self.hit(pos) else Qt.CrossCursor
                       if v is not None and abs(self.point((x, v)).y()-pos.y()) <= 8 else Qt.ArrowCursor)

    def mouseReleaseEvent(self, e):
        self.dragging = False

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Enter, Qt.Key_Return) and not self.selected:
            self.add(50, round(self.opacity(50)))
        elif key in (Qt.Key_Delete, Qt.Key_Backspace):
            self.remove(self.selected)
        elif self.selected and key in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Left, Qt.Key_Right):
            x, y = self.selected
            self.change(x+(key == Qt.Key_Right)-(key == Qt.Key_Left), y+(key == Qt.Key_Up)-(key == Qt.Key_Down))
        else:
            return super().keyPressEvent(event)
        self.update()

    def paintEvent(self, e):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(fill())
            p.drawRoundedRect(self.rect(), 12, 12)
            p.setPen(QPen(QColor(131, 131, 145, 42), 1))
            for i in range(11):
                p.drawLine(self.point((10*i, 0)), self.point((10*i, 100)))
                p.drawLine(self.point((0, 10*i)), self.point((100, 10*i)))
            points = [self.point(s) for s in sorted(self.stops)]
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 38))
            p.drawPolygon(QPolygonF([self.point((0, 0)), *points, self.point((100, 0))]))
            p.setPen(QPen(QColor(BLUE), 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPolyline(QPolygonF(points))
            for stop in self.stops:
                selected = stop is self.selected
                end = stop[0] in (0, 100)
                p.setPen(QPen(QColor('white' if selected or end else BLUE), 2))
                p.setBrush(QColor(BLUE if selected else '#cc808080' if end else 'white'))
                r = 6 if selected else 5
                p.drawEllipse(self.point(stop), r, r)
            p.setFont(ui_font(10))
            p.setPen(QColor(secondary()))
            p.drawText(2, 20, '100')
            p.drawText(2, 144, '0')
            p.drawText(8, 158, '0%')
            p.drawText(250, 158, '100%')
