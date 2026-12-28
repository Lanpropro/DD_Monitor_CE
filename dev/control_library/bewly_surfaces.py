"""Self-contained input surfaces for the BewlyCat gallery."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QKeySequence, QColor, QPainter, QPen, QPainterPath, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QWidget, QSlider, QLineEdit, QSpinBox, QKeySequenceEdit
from ddm import theme
from .bewly_inputs import fill, muted
from .bewly_motion import (BLUE, blend, blend_oklab, dot_shadow, foreground, secondary,
                           selection_color, tertiary, tween, move, ui_font)


class Switch(QAbstractButton):
    def __init__(self, name, *, checked=False):
        super().__init__()
        self.setCheckable(True)
        self.keyboard_focus = False
        self.setAccessibleName(name)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        # The original checkbox spans the label including the 11px gap before
        # the track, even without a caption. The extra margin is for the glow.
        self.setFixedSize(61, 36)
        self.setContentsMargins(0, 6, 6, 6)
        self.slide = tween(self, 250, lambda _: self.update(), 'press')
        self.hover = tween(self, 250, lambda _: self.update(), 'ease')
        self.glow = tween(self, 250, lambda _: self.update(), 'ease')
        self.color = tween(self, 250, lambda _: self.update(), 'ease')
        self.press = tween(self, 250, lambda _: self.update(), 'press')
        self.hover.setEndValue(0.)
        self.glow.setEndValue(0.)
        self.press.setEndValue(0.)
        for effect in self.slide, self.color, self.hover, self.press:
            if not effect.duration():
                effect.setEndValue(float(checked and effect in (self.slide, self.color)))
            elif checked and effect in (self.slide, self.color):
                effect.setCurrentTime(effect.duration())
        self.toggled.connect(lambda on: move(self.slide, on))
        self.toggled.connect(lambda on: move(self.color, on))
        self.toggled.connect(self.update_glow)
        self.pressed.connect(lambda: move(self.press, 1))
        self.released.connect(lambda: move(self.press, 0))

    def update_glow(self):
        # :checked:hover has its own transition when a click also starts hover.
        active = self.isChecked() and bool(self.hover.endValue())
        if active != self.glow.endValue():
            move(self.glow, active)

    def hitButton(self, point):
        return self.contentsRect().contains(point)

    def update_hover(self, pos):
        inside = self.hitButton(pos)
        self.setCursor(Qt.PointingHandCursor if inside else Qt.ArrowCursor)
        if inside != self.hover.endValue():
            move(self.hover, inside)
            self.update_glow()

    def enterEvent(self, e):
        self.update_hover(e.position().toPoint())

    def mouseMoveEvent(self, e):
        # A pressed checkbox stays active outside until pointer release.
        self.update_hover(e.position().toPoint())

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if e.button() == Qt.LeftButton and self.press.endValue():
            move(self.press, 0)

    def leaveEvent(self, e):
        move(self.hover, 0)
        self.update_glow()

    def focusInEvent(self, e):
        self.keyboard_focus = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        super().focusInEvent(e)

    def focusOutEvent(self, e):
        self.keyboard_focus = False
        super().focusOutEvent(e)

    def mousePressEvent(self, e):
        if not self.hitButton(e.position().toPoint()):
            self.clearFocus()
            e.ignore()
            return
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Space:
            self.keyboard_focus = True
        super().keyPressEvent(e)

    def paintEvent(self, event):
        t = self.slide.currentValue()
        u = self.color.currentValue()
        h = self.hover.currentValue()
        glow = self.glow.currentValue()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            r = QRectF(6, 6, 44, 24)
            if not self.isEnabled():
                p.setOpacity(.5)
            if self.text():
                p.setPen(QColor(foreground()))
                p.setFont(ui_font())
                # Center the 21px line box on the track, retaining its fractional baseline.
                p.drawText(QRectF(0, 7.75, self.width()-56, 21), Qt.AlignVCenter, self.text())
                p.translate(self.width()-56+.25, 0)
            else:
                middle = self.height()/2
                if self.height() % 2:
                    # Snap an odd-height row to a device pixel, not a whole logical pixel.
                    scale = p.device().devicePixelRatioF()
                    middle = round(middle*scale)/scale
                p.translate(5, middle-18)
            if glow:
                for i, alpha in enumerate((17, 18, 16, 12, 9, 8), 1):
                    p.setPen(QPen(QColor(0, 161, 214, round(alpha*glow)), i*2))
                    p.drawRoundedRect(r, 12, 12)
            p.setPen(Qt.NoPen)
            # Premultiply the neutral fill and --bew-theme-color-60/80 before
            # mixing. Hover doubles the neutral alpha or adds 20% of the accent.
            neutral = (.15 if theme.is_light() else .10)*(1-u+max(0., h-glow))
            accent = .6*u+.2*glow
            opacity = neutral+accent
            p.setBrush(blend_oklab((.61465858, .00569017, -.02015214), (.66399, -.0840722, -.104439),
                                    accent/opacity, opacity))
            p.drawRoundedRect(r, 12, 12)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(blend(QColor(131, 131, 145, 46 if theme.is_light() else 41), BLUE, u), 1))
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
        self.setPageStep(5 if compact else 10)
        self.setFocusPolicy(Qt.TabFocus)
        self.setValue(value)
        # The two focus outlines use a 4px and a 2px gap respectively.
        self.margin = 6 if compact else 4
        self.radius = 8 if compact else 9
        self.track_width = 129 if compact else 238.75
        self.setFixedWidth(round(self.track_width)+2*self.margin)
        self.setFixedHeight(28)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.ring = tween(self, 300, lambda _: self.update(), 'ease')
        self.ring.setEndValue(0.)
        self.valueChanged.connect(self.update_ring)

    def thumb_x(self):
        ratio = (self.value()-self.minimum())/(self.maximum()-self.minimum())
        # Blink lays out the range thumb in 1/64 CSS pixel units.
        travel = int((self.track_width-2*self.radius)*ratio*64)/64
        return self.margin+self.radius+travel

    def on_thumb(self, pos):
        # The pointer pixel must overlap the thumb and its snapped hit bounds.
        left = self.thumb_x()-self.radius
        right = left+2*self.radius
        return (pos.x()+1 > left and pos.x() < right
                and int(left+.5)-1 <= pos.x() <= int(right+.5)
                and abs(pos.y()-self.height()/2) <= self.radius)

    def update_ring(self):
        hot = self.pointer is not None and self.on_thumb(self.pointer)
        if not self.compact and self.ring.endValue() != hot:
            move(self.ring, hot)

    def seek(self, e):
        edge = self.margin + self.radius
        ratio = (e.position().x()-edge)/(self.track_width-2*self.radius)
        units = (self.maximum()-self.minimum())/self.singleStep()
        self.setValue(self.minimum()+int(units*ratio+.5)*self.singleStep())

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            pos = e.position()
            on_track = (self.margin <= pos.x() < self.margin+self.track_width
                        and abs(pos.y()-self.height()/2) <= (2 if self.compact else 5))
            if not (on_track or self.on_thumb(pos)):
                e.ignore()
                return
            self.setFocus(Qt.MouseFocusReason)
            self.setSliderDown(True)
            self.pointer = pos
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

    def wheelEvent(self, e):
        e.ignore()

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
            track = QRectF(self.margin, y-h/2, self.track_width, h)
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
                if self.keyboard_focus:
                    p.setPen(QPen(QColor(0, 161, 214, 102), 2))
                    p.drawRect(track.adjusted(-3, -3, 3, 3))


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
    # Simulate the other enabled bindings in the preview, without global shortcuts.
    RESERVED = frozenset('B C G H I J K L P T + - 0 , . Shift+D Shift+J Shift+L Shift+M '
                         'Shift+S Shift+T Shift+W Shift+Backspace'.split())

    def __init__(self, sequence):
        super().__init__(sequence)
        self.setMaximumSequenceLength(1)
        self.setFinishingKeyCombinations([])
        self.setFixedSize(68, 36)
        self.keyboard_focus = False
        self.intercepted = None
        self.findChild(QLineEdit).hide()
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.IBeamCursor)
        self.setEnabled(False)
        self.keySequenceChanged.connect(self.sync_width)

    def display_text(self):
        text = self.keySequence().toString() or '请按下快捷键'
        prefix, sep, name = text.rpartition('+')
        return prefix+sep+{'Left': '←', 'Right': '→', 'Up': '↑', 'Down': '↓', 'Return': 'Enter'}.get(name, name)

    def sync_width(self):
        width = QFontMetricsF(ui_font(13)).horizontalAdvance(self.display_text())+25
        self.setFixedWidth(8+min(180, max(120 if self.isEnabled() else 60, round(width))))
        self.update()

    def field_rect(self):
        # The 28.25 px line box straddles two CSS pixel boundaries.
        return QRectF(self.rect()).adjusted(3.75, 3.5, -4.25, -3.5)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            editing = self.isEnabled()
            body = self.field_rect()
            p.setPen(QPen(QColor('#e5e7eb'), 1))
            p.setBrush(QColor('#ffffff' if theme.is_light() else '#35383d'))
            p.drawRoundedRect(body.adjusted(.5, .5, -.5, -.5), 3.25, 3.25)
            if editing:
                p.setPen(QPen(QColor(BLUE), 2))
                p.setBrush(Qt.NoBrush)
                gap = 3 if self.keyboard_focus else 1
                p.drawRoundedRect(body.adjusted(-gap, -gap, gap, gap), 3.75+gap, 3.75+gap)
            p.setFont(ui_font(13))
            p.setPen(QColor(foreground()))
            text = p.fontMetrics().elidedText(self.display_text(), Qt.ElideRight, self.width()-32)
            p.drawText(body, Qt.AlignCenter, text)

    def focusInEvent(self, event):
        self.keyboard_focus = event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        self.intercepted = None
        super().focusInEvent(event)

    def keyPressEvent(self, event):
        if not event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            self.keyboard_focus = True
            self.update()
        if QKeySequence(event.keyCombination()).toString() in self.RESERVED:
            self.intercepted = event.key()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == self.intercepted:
            self.intercepted = None
            return
        if event.key() == Qt.Key_Escape or (event.key() == Qt.Key_Backspace and not event.modifiers()):
            self.clear()
            self.editingFinished.emit()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        # QKeySequenceEdit finishes on blur. Discard the draft before that signal.
        self.keyboard_focus = False
        if self.isEnabled():
            self.clear()
        super().focusOutEvent(event)


class TextField(QLineEdit):
    """Shared text, selection and keyboard behavior for the single-line previews."""
    def __init__(self, parent=None, *, size=15, line_height=0, themed_hint=False):
        super().__init__(parent)
        self.setFont(ui_font(size))
        self.line_height = line_height
        self.selected_from_home = False
        self.selectionChanged.connect(self.reset_selection_origin)
        self.selection_color = selection_color()
        selected = 'transparent' if line_height else f'rgba{self.selection_color.getRgb()}'
        hint = f'rgba{QColor(tertiary()).getRgb()}' if themed_hint else '#9ca3af'
        self.setStyleSheet(f'QLineEdit{{background:transparent;border:none;padding:0;'
                           f'color:{foreground()};font-size:{size}px;placeholder-text-color:{hint};'
                           f'selection-color:{foreground()};selection-background-color:{selected};}}')

    def paintEvent(self, event):
        if self.line_height and self.hasFocus() and self.hasSelectedText():
            # The explicit CSS line box can be taller than the native font selection.
            # Anchor to the actual caret so dragging backwards and horizontal scrolling work.
            width = QFontMetricsF(self.font()).horizontalAdvance(self.selectedText())
            left = QRectF(self.cursorRect()).center().x()
            if self.cursorPosition() == self.selectionEnd():
                left -= width
            margins = self.textMargins()
            with QPainter(self) as painter:
                painter.setClipRect(self.rect().adjusted(margins.left()+2, 0, -margins.right()-2, 0))
                painter.fillRect(QRectF(left, (self.height()-self.line_height)/2, width, self.line_height),
                                 self.selection_color)
        super().paintEvent(event)

    def reset_selection_origin(self):
        self.selected_from_home = False

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.SelectAll) and self.cursorPosition() == 0 and self.text():
            # Keep the beginning visible instead of scrolling to the far end on Ctrl+A.
            self.end(False)
            self.home(True)
            self.selected_from_home = True
            return
        if (self.selected_from_home and event.modifiers() & Qt.ShiftModifier and
                event.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Home, Qt.Key_End)):
            if event.key() == Qt.Key_Right:
                return
            # Browser selection stays forward when the viewport is at the beginning.
            self.selectAll()
        # A plain arrow collapses the browser selection without skipping another character.
        if (self.hasSelectedText() and not event.modifiers() and
                event.key() in (Qt.Key_Left, Qt.Key_Right)):
            self.setCursorPosition(self.selectionStart() if event.key() == Qt.Key_Left else self.selectionEnd())
            event.accept()
            return
        super().keyPressEvent(event)


class Input(TextField):
    def __init__(self, placeholder, *, size=15, line_height=34):
        super().__init__(size=size, line_height=line_height)
        self.setPlaceholderText(placeholder)
        self.setMinimumWidth(190)
        self.setFixedHeight(line_height+4)
        self.setTextMargins(12, 0, 12, 1)
        self.focus = tween(self, 300, lambda _: self.update(), 'material')
        self.focus.setEndValue(0.)

    def paintEvent(self, e):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            t = self.focus.currentValue()
            ring = QColor(0, 161, 214, round(255*t))
            field = QRectF(self.rect()).adjusted(2, 2, -2, -2)
            p.setPen(Qt.NoPen)
            p.setBrush(fill())
            p.drawRoundedRect(field, 8, 8)
            if t:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(ring, 2*t))
                p.drawRoundedRect(field.adjusted(-t, -t, t, t), 8+t, 8+t)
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
