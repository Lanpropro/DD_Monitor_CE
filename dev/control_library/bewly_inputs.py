"""Local BewlyCat control studies. Only fixture state changes here."""
from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QGraphicsDropShadowEffect,
                               QGridLayout, QHBoxLayout,
                               QLabel, QScrollArea, QScrollBar, QVBoxLayout, QWidget)

from ddm import motion, theme

BLUE = '#00aeec'


def ink():
    return '#313b49' if theme.is_light() else '#d2d6de'


def muted():
    return '#757d8a' if theme.is_light() else '#969daa'


def fill(level=1):
    return QColor(131, 131, 145, (38 if theme.is_light() else 26) * level)


def transition(widget, duration):
    animation = QVariantAnimation(widget)
    animation.setStartValue(0.)
    animation.setEndValue(1.)
    animation.setDuration(duration if motion.enabled() else 0)
    animation.setEasingCurve(QEasingCurve.OutCubic)
    animation.valueChanged.connect(lambda _: widget.update())
    return animation


def fade(animation, target):
    animation.stop()
    animation.setStartValue(animation.currentValue())
    animation.setEndValue(float(target))
    animation.start()


class Button(QAbstractButton):
    """Shared focus, hover and pressed states for the compact text controls."""
    def __init__(self, text, kind, width, height):
        super().__init__()
        self.kind = kind
        self.setAttribute(Qt.WA_Hover)
        self.setText(text)
        self.setAccessibleName(text)
        self.setFixedSize(width, height)
        self.setProperty('customControlSurface', True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.hover = transition(self, {'tag': 180, 'page': 300}.get(kind, 150))
        self.active = transition(self, 180 if kind == 'tag' else 150)
        self.toggled.connect(lambda on: fade(self.active, on))
        self.busy = False
        self.angle = 0

    def enterEvent(self, event):
        fade(self.hover, True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        fade(self.hover, False)
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        if self.kind == 'choice' and event.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            step = -1 if event.key() in (Qt.Key_Left, Qt.Key_Up) else 1
            group = self.group()
            target = group.button((group.id(self)+step) % len(group.buttons()))
            target.setFocus(Qt.TabFocusReason)
            target.click()
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        hover = self.hover.currentValue() if self.isEnabled() else 0
        active = self.active.currentValue()
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        tag, page = self.kind == 'tag', self.kind == 'page'
        radius = rect.height()/2 if tag or self.kind == 'news' else 8
        color = QColor(ink())
        bg = fill()
        edge = QColor(Qt.transparent)
        if self.kind == 'link':
            bg = QColor(Qt.transparent)
            color = QColor(theme.mix(ink(), BLUE, hover))
        elif page or self.kind == 'news':
            bg = QColor('#ffffff' if theme.is_light() else '#303239')
            edge = fill(1)
            if self.isChecked():
                bg, edge, color = QColor(BLUE), QColor(BLUE), QColor('white')
            elif page:
                edge = QColor(theme.mix('#bfc3cb' if theme.is_light() else '#4c5058', BLUE, hover))
                bg = QColor(theme.mix(bg.name(), '#f3f5f7' if theme.is_light() else '#393b42', hover))
            elif hover:
                bg = QColor(theme.mix(bg.name(), '#dadbe0' if theme.is_light() else '#35353a', hover))
        else:
            bg.setAlpha(round(bg.alpha() * (1 + hover)))
            if tag:
                edge = fill()
                color = QColor(theme.mix(muted(), ink(), hover))
            if active:
                color = QColor(theme.mix(color.name(), BLUE, active))
                bg = QColor(BLUE)
                bg.setAlpha(round((37 + 9*hover if tag else 51) * active))
                if tag:
                    edge = QColor(BLUE)
                    edge.setAlpha(round(77 + 178 * hover))
        if page and self.text() == '…':
            bg = edge = QColor(Qt.transparent)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if not self.isEnabled() and page:
                p.setOpacity(.4)
            if self.isDown():
                p.setOpacity(.76)
            p.setBrush(bg)
            p.setPen(QPen(QColor(BLUE) if self.hasFocus() else edge, 1.5 if self.hasFocus() else 1))
            p.drawRoundedRect(rect, radius, radius)
            p.setPen(color)
            font = self.font()
            font.setPixelSize(15 if page or self.kind == 'link' else 12 if self.kind == 'news' else 13)
            font.setWeight(font.Weight.DemiBold if tag else font.Weight.Medium)
            p.setFont(font)
            if self.busy:
                p.setPen(QPen(color, 2))
                p.drawArc(QRectF(13, rect.center().y()-7, 14, 14), -self.angle * 16, 260 * 16)
                if page:
                    return
            if tag:
                x, y = rect.right()-19, rect.center().y()
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(color, 1.4))
                p.drawEllipse(QPointF(x, y), 7, 4.6)
                p.drawEllipse(QPointF(x, y), 1.7, 1.7)
                if not self.isChecked():
                    p.drawLine(QPointF(x-7, y-7), QPointF(x+7, y+7))
                rect.adjust(0, 0, -20, 0)
            left = self.kind == 'choice'
            if left:
                rect.adjust(12, 0, -12, 0)
            if self.busy:
                rect.adjust(24, 0, 0, 0)
            p.drawText(rect, Qt.AlignVCenter | (Qt.AlignLeft if left else Qt.AlignHCenter), self.text())


class LoadingRow(QWidget):
    def __init__(self, pages):
        super().__init__()
        self.pages = pages
        self.row = QHBoxLayout(self)
        self.row.setSpacing(8)
        self.row.setAlignment(Qt.AlignCenter)
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.spin)
        self.finish = QTimer(self)
        self.finish.setSingleShot(True)
        self.finish.timeout.connect(self.ready)
        self.current = 1
        self.buttons = []
        if pages:
            self.setFixedSize(560, 64)
            for i in range(11):
                button = Button('', 'page', 40, 40)
                button.setCheckable(True)
                button.clicked.connect(lambda _, b=button: self.load(b.target))
                self.buttons.append(button)
                self.row.addWidget(button)
        else:
            self.setFixedSize(248, 54)
            button = Button('', 'news', 208, 28)
            shadow = QGraphicsDropShadowEffect(button)
            shadow.setBlurRadius(12)
            shadow.setColor(QColor(0, 0, 0, 36))
            shadow.setOffset(0, 2)
            button.setGraphicsEffect(shadow)
            button.clicked.connect(lambda: self.load(3-self.current))
            self.buttons.append(button)
            self.row.addWidget(button)
        self.ready()

    def spin(self):
        for b in self.buttons:
            if b.busy:
                b.angle = (b.angle + 15) % 360
                b.update()

    def load(self, target):
        if self.finish.isActive():
            return
        if target == self.current:
            self.ready()
            return
        self.current = target
        if not self.pages and target == 1:
            self.ready()
            return
        self.update_buttons(True)
        self.finish.start(550)
        if motion.enabled():
            self.timer.start()

    def ready(self):
        self.timer.stop()
        self.update_buttons(False)

    def update_buttons(self, busy):
        if not self.pages:
            b = self.buttons[0]
            b.busy = busy
            text = '上方还有更新的动态 · 回到最新' if self.current == 1 else '跳到上次看到的位置'
            b.setText('上方还有更新的动态 · 回到最新' if busy else ('↑  ' if self.current == 1 else '↓  ') + text)
            b.setFixedWidth(208 if self.current == 1 or busy else 166)
            b.setAccessibleName(b.text())
            b.setEnabled(not busy)
            b.update()
            return
        n = self.current
        start, end = (2, 5) if n <= 4 else (20, 23) if n >= 21 else (n-2, n+2)
        items = [1] + ([0] if start > 2 else []) + list(range(start, end+1)) + ([0] if end < 23 else []) + [24]
        slots = [('‹', n-1)] + [(str(i) if i else '…', i) for i in items] + [('›', n+1)]
        for i, b in enumerate(self.buttons):
            b.setVisible(i < len(slots))
            if i >= len(slots):
                continue
            text, target = slots[i]
            b.target = target
            b.setText(text)
            b.setFixedWidth(44 if len(text) == 2 else 40)
            b.setAccessibleName({'‹': '上一页', '›': '下一页'}.get(text, text))
            b.setChecked(text == str(n))
            b.setCursor(Qt.PointingHandCursor if target and not busy else Qt.ArrowCursor)
            b.busy = busy and (b.isChecked() or text in ('‹', '›'))
            b.setEnabled(not busy and 1 <= target <= 24)
            b.update()


class Rail(QScrollBar):
    def __init__(self):
        super().__init__(Qt.Vertical)
        self.setFixedWidth(12)
        self.hover = transition(self, 150)
        self.scroll = QVariantAnimation(self)
        self.scroll.setDuration(180)
        self.scroll.valueChanged.connect(self.setValue)
        self.grip = None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName('列表滚动位置')

    def thumb(self):
        h = self.height()-4
        size = min(h, max(32, h*self.pageStep()/max(1, self.maximum()+self.pageStep())))
        y = 2+(h-size)*self.value()/max(1, self.maximum())
        width = 6+2*self.hover.currentValue()
        return QRectF(9-width, y, width, size)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(120, 120, 140, round(112+51*self.hover.currentValue())))
            p.drawRoundedRect(self.thumb(), 4, 4)

    def enterEvent(self, event):
        fade(self.hover, True)

    def leaveEvent(self, event):
        if self.grip is None:
            fade(self.hover, False)

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        self.scroll.stop()
        y = event.position().y()
        r = self.thumb()
        if r.top() <= y <= r.bottom():
            self.grip = y-r.top()
        else:
            target = self.value()+round(self.pageStep()*(.9 if y > r.bottom() else -.9))
            if motion.enabled():
                self.scroll.setStartValue(self.value())
                self.scroll.setEndValue(max(0, min(self.maximum(), target)))
                self.scroll.start()
            else:
                self.setValue(target)

    def mouseMoveEvent(self, event):
        if self.grip is not None:
            ratio = (event.position().y()-2-self.grip)/max(1, self.height()-4-self.thumb().height())
            self.setValue(round(ratio*self.maximum()))

    def mouseReleaseEvent(self, event):
        self.grip = None
        fade(self.hover, self.rect().contains(event.position().toPoint()))


def build(key):
    if key in ('bw-pages', 'bw-new'):
        return LoadingRow(key == 'bw-pages')
    if key == 'bw-scroll':
        area = QScrollArea()
        area.setFixedSize(310, 240)
        area.setFrameShape(QScrollArea.NoFrame)
        area.setVerticalScrollBar(Rail())
        area.setWidgetResizable(True)
        lines = QWidget()
        layout = QVBoxLayout(lines)
        for i in range(32):
            label = QLabel(f'{i+1:02}    '+('最新动态', '视频投稿', '追番追剧', '专栏')[i % 4])
            label.setFixedHeight(30)
            layout.addWidget(label)
        area.setWidget(lines)
        return area
    panel = QWidget()
    if key == 'bw-link':
        layout = QVBoxLayout(panel)
        button = Button('查看作者主页', 'link', 142, 34)
        feedback = QLabel('在此预览链接', alignment=Qt.AlignCenter)
        feedback.setStyleSheet(f'color:{muted()};font-size:12px')
        layout.addWidget(button, 0, Qt.AlignCenter)
        layout.addWidget(feedback)
        panel.setFixedWidth(238)
        button.clicked.connect(lambda: feedback.setText(
            '新标签页预览' if QApplication.keyboardModifiers() else '已打开本地预览'))
    elif key == 'bw-choice':
        layout = QGridLayout(panel)
        layout.setSpacing(8)
        panel.group = QButtonGroup(panel)
        reasons = ('垃圾广告', '引战', '色情', '人身攻击', '违法信息', '涉政谣言',
                   '涉社会事件谣言', '虚假不实信息', '违法信息外链', '其他')
        for i, text in enumerate(reasons):
            button = Button(text, 'choice', 188, 36)
            button.setCheckable(True)
            panel.group.addButton(button, i)
            layout.addWidget(button, i//2, i%2)
    else:
        layout = QHBoxLayout(panel)
        for i, text in enumerate(('标题', '播放量', '时长')):
            button = Button(text, 'tag', 74 if i != 1 else 87, 34)
            button.setCheckable(True)
            button.setChecked(i != 1)
            if button.isChecked():
                button.active.setCurrentTime(button.active.duration())
            layout.addWidget(button)
    return panel
