"""Reusable rows and surfaces for isolated navigation, popovers and cards."""
from PySide6.QtCore import QAbstractAnimation, QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QAbstractSlider, QLabel, QFrame, QGraphicsOpacityEffect, QScrollArea, QScrollBar,
                               QStyle, QStyleOptionSlider, QVBoxLayout, QWidget)

from ddm import settings_navigation, theme
from .bewly_buttons import glass, glyph
from .bewly_inputs import fill
from .bewly_motion import Action, BLUE, blend, foreground, secondary, tween, ui_font


def label(parent, title, rect, size=15, color=None, weight=QFont.Normal, align=Qt.AlignVCenter):
    text = QLabel(parent)
    text.setTextFormat(Qt.PlainText)
    text.setText(title)
    text.setFont(ui_font(size, weight))
    text.setAlignment(align)
    text.setGeometry(*rect)
    text.setStyleSheet(f'background:transparent;color:{color or foreground()};font-size:{size}px;')
    text.setAttribute(Qt.WA_TransparentForMouseEvents)
    return text


def icon(painter, name, x, y, size, color):
    if name in settings_navigation.ICONS:
        painter.save()
        settings_navigation._icon(painter, name, QRectF(x-size/2, y-size/2, size, size), QColor(color))
        painter.restore()
    else:
        glyph(painter, name, QPointF(x, y), size, color)


class Surface(QFrame):
    def __init__(self, width, height, radius=12, color=None, border=True, parent=None):
        super().__init__(parent)
        self.setFixedSize(width, height)
        self.setObjectName('bewlySheet')
        if color is None:
            color = glass().name(QColor.HexArgb)
        ink = 'rgba(255,255,255,102)' if theme.is_light() else 'rgba(255,255,255,31)'
        edge = '1px solid '+ink if border else 'none'
        self.setStyleSheet(f'QFrame#bewlySheet{{background:{color};border:{edge};'
                           f'border-radius:{radius}px;}}')


class PreviewScrollBar(QScrollBar):
    pointer = -1

    def event(self, event):
        if (event.type() in (QEvent.Enter, QEvent.HoverMove, QEvent.MouseButtonPress)
                and self.orientation() == Qt.Horizontal):
            self.pointer = event.position().x()
            self.update()
        return super().event(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            option = QStyleOptionSlider()
            self.initStyleOption(option)
            handle = self.style().subControlRect(QStyle.CC_ScrollBar, option, QStyle.SC_ScrollBarSlider, self)
            if self.orientation() == Qt.Horizontal:
                p.translate(0, self.height())
                p.rotate(-90)
                start, length, extent = handle.x(), handle.width(), self.width()
                inset, radius = 3, 4.5
                hot = self.underMouse() and start <= self.pointer < start+length
                ink = QColor('#a7a7b4') if hot or self.isSliderDown() else QColor(120, 120, 140, 112)
            else:
                start, length, extent = handle.y(), handle.height(), self.height()
                inset, radius = 2, 3 if self.width() == 11 else 4.5
                ink = self.property('thumbColor') or QColor(120, 120, 140, 175 if self.underMouse() else 112)
            p.setBrush(ink)
            p.drawRoundedRect(QRectF(inset, start, 2*radius, length), radius, radius)
            for cy, dy in [(2*radius, -.78*radius), (extent-2*radius, .78*radius)]:
                if self.orientation() == Qt.Horizontal:
                    hot = self.underMouse() and abs(self.pointer-cy) <= 9
                    p.setBrush(QColor('#a7a7b4') if hot else QColor(120, 120, 140, 112))
                p.drawPolygon(QPolygonF([QPointF(inset+radius, cy+dy), QPointF(inset, cy-dy*.8),
                                          QPointF(inset+2*radius, cy-dy*.8)]))


def scroll(parent, body, rect):
    view = QScrollArea(parent)
    view.setFrameShape(QFrame.NoFrame)
    view.setGeometry(*rect)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    view.setStyleSheet('QScrollArea,QScrollArea>QWidget>QWidget{background:transparent;border:none;}'
                      'QScrollBar:vertical{background:transparent;width:15px;}'
                      'QScrollBar::handle:vertical{background:rgba(131,131,145,95);'
                      'border-radius:4px;margin:2px 3px;min-height:24px;}')
    view.setWidget(body)
    view.viewport().setAutoFillBackground(False)
    body.setAutoFillBackground(False)
    return view


def fit_scroll(panel, body, inset=0, *, compact=False):
    """Keep one vertical scrollbar when the gallery is shorter than the original panel."""
    panel.setMinimumHeight(140)
    panel.setProperty('fitGalleryHeight', True)
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(inset, inset, inset, inset)
    view = scroll(panel, body, (0, 0, panel.width()-2*inset, panel.height()-2*inset))
    view.setVerticalScrollBar(PreviewScrollBar(Qt.Vertical))
    width, margin = (11, 12) if compact else (15, 18)
    view.verticalScrollBar().setStyleSheet(f'QScrollBar:vertical{{width:{width}px;margin:{margin}px 0;}}')
    layout.addWidget(view)
    return view


class HorizontalStrip(QScrollArea):
    def __init__(self, width, height, length, duration):
        super().__init__()
        self.setFixedSize(width, height)
        self.setFrameShape(QFrame.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBar(PreviewScrollBar(Qt.Horizontal))
        self.setStyleSheet('QScrollArea,QScrollArea>QWidget>QWidget{background:transparent;border:none;}'
                           'QScrollBar:horizontal{background:transparent;height:15px;margin:0 18px;}'
                           'QScrollBar::sub-line:horizontal{width:18px;subcontrol-origin:margin;subcontrol-position:left;}'
                           'QScrollBar::add-line:horizontal{width:18px;subcontrol-origin:margin;subcontrol-position:right;}')
        body = QWidget()
        body.setFixedSize(length, height-15)
        self.setWidget(body)
        body.setAutoFillBackground(False)
        self.viewport().setAutoFillBackground(False)
        edges = QLinearGradient(0, 0, width, 0)
        for stop, ink in ((0, Qt.transparent), (40/width, Qt.black),
                          (1-40/width, Qt.black), (1, Qt.transparent)):
            edges.setColorAt(stop, ink)
        mask = QGraphicsOpacityEffect(self)
        mask.setOpacity(1.)
        mask.setOpacityMask(QBrush(edges))
        self.setGraphicsEffect(mask)
        bar = self.horizontalScrollBar()
        bar.setSingleStep(40)
        self.slide = tween(self, duration, lambda x: bar.setValue(round(x)), 'scroll', delay=5)
        self.arrow = tween(self, 200, lambda x: bar.setValue(round(x)), 'both')
        bar.actionTriggered.connect(self.bar_action)

    def bar_action(self, action):
        bar = self.horizontalScrollBar()
        self.slide.stop()
        step_action = QAbstractSlider.SliderAction(action)
        if step_action not in (QAbstractSlider.SliderSingleStepAdd, QAbstractSlider.SliderSingleStepSub):
            self.arrow.stop()
            return
        # Native arrow clicks step by 40px, including repeated clicks while moving.
        step = bar.singleStep() if step_action == QAbstractSlider.SliderSingleStepAdd else -bar.singleStep()
        start = bar.value()
        base = self.arrow.endValue() if self.arrow.state() == QAbstractAnimation.Running else start
        self.arrow.stop()
        bar.setSliderPosition(start)
        self.arrow.setStartValue(float(start))
        self.arrow.setEndValue(float(min(bar.maximum(), max(0, base+step))))
        self.arrow.start()

    def scroll_by(self, amount):
        bar = self.horizontalScrollBar()
        self.arrow.stop()
        self.slide.stop()
        self.slide.setStartValue(float(bar.value()))
        self.slide.setEndValue(float(min(bar.maximum(), max(0, bar.value()+amount))))
        self.slide.start()

    def wheelEvent(self, event):
        delta = event.pixelDelta() if not event.pixelDelta().isNull() else event.angleDelta()
        dx = delta.x() or (delta.y() if event.modifiers() & Qt.ShiftModifier else 0)
        if not dx:
            event.ignore()
            return
        self.arrow.stop()
        self.slide.stop()
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value()-dx)
        event.accept()


def popover_link(parent, text, rect, *, author=False):
    """Top bar links change only their text colour. Preview actions stay local."""
    link = Item(parent, text, rect, size=13, inset=0, ms=150, radius=0,
                weight=QFont.DemiBold if author else QFont.Normal)
    link.ink = secondary() if author else foreground()
    link.hover_ink = BLUE
    link.highlight = QColor(Qt.transparent)
    return link


class Item(Action):
    """A keyboard-operable row with optional leading icon and trailing value."""
    def __init__(self, parent, title, rect, *, symbol='', value='', ms=200, size=15,
                 weight=QFont.Normal, inset=12, centered=False, radius=8, checkable=False):
        super().__init__(title, kind='row', ms=ms)
        self.setParent(parent)
        self.setFixedSize(*rect[2:])
        self.move(*rect[:2])
        self.symbol, self.value = symbol, value
        self.font_size, self.weight = size, weight
        self.text_font = None
        self.checked_weight = max(QFont.DemiBold, weight)
        self.inset, self.centered, self.radius = inset, centered, radius
        self.ink, self.active_ink = foreground(), BLUE
        self.hover_ink = None
        self.right_inset = inset
        self.icon_gap = 30
        self.icon_size = 20
        self.icon_ink = None
        self.normal, self.highlight = QColor(Qt.transparent), fill()
        self.focus_ink = QColor(0, 161, 214, 150)
        self.text_dy = 0
        self.checked_bg = QColor(0, 161, 214, 51)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCheckable(checkable)
        self.setAccessibleName(title)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            hot, on = self.hover.currentValue(), self.choice.currentValue()
            area = QRectF(self.rect())
            p.setPen(Qt.NoPen)
            p.setBrush(blend(blend(self.normal, self.highlight, hot), self.checked_bg, on if self.checked_bg.alpha() else 0))
            p.drawRoundedRect(area, self.radius, self.radius)
            if (self.hasFocus() and not self.property('outerFocus')) or self.property('focusRing'):
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(self.focus_ink, 2))
                p.drawRoundedRect(area.adjusted(1, 1, -1, -1), self.radius, self.radius)
            c = blend(self.ink, self.active_ink, on)
            if self.hover_ink:
                c = blend(c, self.hover_ink, hot)
            start = self.inset
            if self.symbol:
                icon(p, self.symbol, start+self.icon_size/2, area.height()/2, self.icon_size, self.icon_ink or c)
                start += self.icon_gap
            p.setFont(self.text_font or ui_font(self.font_size, self.checked_weight if self.isChecked() else self.weight))
            p.setPen(c)
            align = Qt.AlignCenter if self.centered else Qt.AlignVCenter
            p.drawText(area.adjusted(start, self.text_dy, -self.right_inset, self.text_dy), align, self.text())
            if self.value.startswith('mingcute:'):
                icon(p, self.value, area.width()-24, area.height()/2, 18, c)
            elif self.value:
                p.setPen(QColor(secondary()))
                p.drawText(area.adjusted(0, 0, -self.inset, 0), Qt.AlignRight | Qt.AlignVCenter, self.value)
