"""Picture adjustment and local loudness previews. No audio or preferences are accessed."""
from math import sin

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QAbstractButton, QApplication, QWidget

from .bewly_media import landscape, picture
from .bewly_motion import BLUE, timing, tween, ui_font
from .bewly_surfaces import Slider


class Knobs(QAbstractButton):
    def __init__(self, owner):
        super().__init__(owner)
        self.setGeometry(252, 486, 36, 36)
        self.setAccessibleName('画面和音量均衡')
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.slide = tween(self, 840, lambda _: self.update(), 'linear')
        self.curve = timing('both')

    def knob_offsets(self):
        elapsed = self.slide.currentValue()*840
        offsets = []
        for delay, distance in ((0, 26), (70, -24), (140, 18)):
            t = min(1., max(0., (elapsed-delay)/700))
            progress = t/.45 if t < .45 else (1-t)/.55
            offsets.append(distance*self.curve.valueForProgress(progress))
        return tuple(offsets)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(Qt.white)
            p.save()
            p.scale(36/88, 36/88)
            for (x, y), offset in zip(((20, 32), (44, 54), (68, 40)), self.knob_offsets()):
                y += offset
                # The moving mask cuts a square gap out of a round-ended rail.
                cut = QPainterPath()
                cut.addRect(QRectF(0, 0, 88, 88))
                cut.addRect(QRectF(x-10, y-10, 20, 20))
                p.save()
                p.setClipPath(cut)
                p.drawRoundedRect(QRectF(x-4, 16, 8, 56), 2, 2)
                p.restore()
                p.drawRoundedRect(QRectF(x-10, y-6, 20, 12), 3, 3)
            p.restore()
            if self.parentWidget().adjusted():
                p.setBrush(QColor(BLUE))
                p.drawEllipse(26, 6, 6, 6)


class PanelButton(QAbstractButton):
    def __init__(self, parent, title, rect, kind='mirror'):
        super().__init__(parent)
        self.kind = kind
        self.setText(title)
        self.setAccessibleName(title)
        self.setCheckable(kind != 'reset')
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setGeometry(*rect)
        self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setFont(ui_font(12))
            p.setPen(Qt.NoPen)
            on = self.isChecked()
            if self.kind == 'mirror':
                p.setBrush(QColor(BLUE) if on else QColor(255, 255, 255, 51 if self.underMouse() else 26))
                p.drawRoundedRect(self.rect(), 2, 2)
            elif self.kind == 'switch':
                p.setPen(QPen(QColor(BLUE) if on else QColor(255, 255, 255, 128), 1))
                p.setBrush(QColor(BLUE) if on else Qt.NoBrush)
                p.drawRoundedRect(QRectF(218.5, 2.5, 29, 15), 7.5, 7.5)
                p.setPen(Qt.NoPen)
                p.setBrush(Qt.white if on else QColor('#aaa'))
                p.drawEllipse(235 if on else 221, 5, 10, 10)
            p.setPen(QColor(BLUE) if self.kind == 'reset' else Qt.white)
            p.drawText(QRectF(self.rect()).translated(0, -.5),
                       Qt.AlignVCenter if self.kind == 'switch' else Qt.AlignCenter, self.text())


class Parameter(Slider):
    def __init__(self, panel, name, y, low, high, value):
        super().__init__(compact=True)
        self.setParent(panel)
        self.setRange(low, high)
        self.setSingleStep(1)
        self.setPageStep((high-low)//10)
        self.margin = 0
        self.radius = 6
        self.track_width = 248
        self.setAccessibleName(name)
        self.setValue(value)
        # Accept the press directly so focus never detours to the gallery scroll area.
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedSize(self.track_width, 16)
        self.move(20, y-8)
        self.valueChanged.connect(panel.update)

    def wheelEvent(self, event):
        event.accept()

    def paintEvent(self, event):
        ratio = (self.value()-self.minimum())/(self.maximum()-self.minimum())
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 77))
            p.drawRoundedRect(0, 6, 248, 4, 2, 2)
            p.setBrush(QColor(BLUE))
            p.drawRoundedRect(QRectF(0, 6, 248*ratio, 4), 2, 2)
            p.setBrush(Qt.white)
            p.drawEllipse(QRectF(self.thumb_x()-self.radius, 2, 12, 12))


class Panel(QWidget):
    def paintEvent(self, event):
        host = self.parentWidget()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(20, 20, 20, 230))
            p.drawRoundedRect(self.rect(), 2, 2)
            p.setFont(ui_font(12))
            for y in (92, 285):
                p.fillRect(20, y, 248, 1, QColor(255, 255, 255, 51))
            p.save()
            p.translate(0, -.5)
            p.setPen(Qt.white)
            for y, name in ((16, '画面'), (105, '音量均衡'), (173, '目标响度'), (229, '均衡强度')):
                p.drawText(20, y, 248, 20, Qt.AlignVCenter, name)
            pale = QColor(255, 255, 255, 204)
            p.setPen(pale)
            for y, value in ((173, f'{host.target.value()} LUFS'), (229, f'{host.strength.value()}%'),
                             (298, '-3.0 dB' if host.history else '')):
                p.drawText(20, y, 248, 20, Qt.AlignVCenter | Qt.AlignRight, value)
            p.drawText(20, 298, 248, 20, Qt.AlignVCenter, '运行状态')
            status = '等待视频播放；仅处理视频播放器的声音。'
            if not host.enabled.isChecked():
                status = '已关闭'
            elif host.active:
                status = '正在进行局部音量均衡'
            p.drawText(20, 450, 248, 20, Qt.AlignVCenter, status)
            p.setPen(QColor(255, 255, 255, 128))
            p.drawText(20, 422, 248, 20, Qt.AlignVCenter, '均衡增益变化 · 近 60 秒')
            p.restore()
            p.setPen(QColor(255, 255, 255, 128))
            self.chart(p, host.history)
            focus = QApplication.focusWidget()
            if focus and focus.parentWidget() == self and focus.property('keyboard'):
                rect = QRectF(focus.geometry())
                if isinstance(focus, Parameter):
                    rect.adjust(0, 6, 0, -6)
                elif focus == host.enabled:
                    rect.adjust(218, 2, 0, -2)
                p.setPen(QPen(Qt.white, 2))
                p.setBrush(Qt.NoBrush)
                radius = 11 if focus == host.enabled else 5
                p.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), radius, radius)

    @staticmethod
    def chart(p, history):
        p.save()
        p.translate(20, 326)
        p.scale(248/264, 248/264)
        p.setFont(ui_font(10))
        for x, y, text in ((0, 12, '+6'), (0, 30, '0'), (0, 84, '−18'), (30, 96, '−60 s'), (240, 96, 'dB')):
            p.drawText(x, y, text)
        pen = QPen(QColor(255, 255, 255, 38), 1)
        pen.setDashPattern([3, 3])
        p.setPen(pen)
        for y in (8, 26, 80):
            p.drawLine(30, y, 256, y)
        if history:
            path = QPainterPath()
            for i, db in enumerate(history):
                draw = path.lineTo if i else path.moveTo
                draw(round(30+i*226/60, 1), round(26-3*db, 1))
            p.strokePath(path, QPen(Qt.white, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.restore()


class Loudness(QWidget):
    def __init__(self, with_history):
        super().__init__()
        self.setFixedSize(288, 522)
        self.with_history = with_history
        self.active = False
        self.hovered = self.knobs_active = False
        self.history = []
        self.demo = QTimer(self, interval=550, singleShot=True)
        self.demo.timeout.connect(self.show_history)
        self.trigger = Knobs(self)
        self.trigger.clicked.connect(self.toggle)
        self.panel = Panel(self)
        self.panel.setGeometry(0, 0, 288, 486)
        self.panel.hide()
        self.setMask(QRegion(self.trigger.geometry()))
        self.reset = PanelButton(self.panel, '重置', (244, 16, 24, 20), 'reset')
        self.reset.hide()
        self.reset.clicked.connect(self.clear_picture)
        self.mirrors = [PanelButton(self.panel, name, (20+128*i, 48, 120, 28))
                        for i, name in enumerate(('水平镜像', '垂直镜像'))]
        for button in self.mirrors:
            button.toggled.connect(self.picture_changed)
        self.enabled = PanelButton(self.panel, '启用局部音量均衡', (20, 137, 248, 20), 'switch')
        self.enabled.setChecked(True)
        self.enabled.toggled.connect(self.balance)
        self.target = Parameter(self.panel, '目标响度', 207, -24, -14, -18)
        self.strength = Parameter(self.panel, '均衡强度', 263, 40, 100, 75)
        for item in (self.trigger, self.reset, *self.mirrors, self.enabled, self.target, self.strength):
            item.installEventFilter(self)
        QApplication.instance().focusChanged.connect(self.focus_changed)

    def adjusted(self):
        return any(b.isChecked() for b in self.mirrors)

    def picture_changed(self):
        self.reset.setVisible(self.adjusted())
        self.trigger.update()
        self.parentWidget().update()

    def clear_picture(self):
        for b in self.mirrors:
            b.setChecked(False)
        self.close_panel()

    def balance(self, checked):
        self.demo.stop()
        self.history.clear()
        self.panel.update()
        if checked and self.with_history:
            self.demo.start()

    def show_history(self):
        if self.enabled.isChecked() and self.panel.isVisible():
            self.active = True
            self.history = [-3+sin(i/3)*2.5 for i in range(61)]
            self.panel.update()

    def open(self):
        if self.panel.isHidden():
            self.setMask(QRegion(self.panel.geometry()) | QRegion(self.trigger.geometry()))
            self.panel.show()
            if self.with_history and self.enabled.isChecked() and not self.history:
                self.demo.start()

    def close_panel(self):
        self.demo.stop()
        self.panel.hide()
        self.setMask(QRegion(self.trigger.geometry()))

    def toggle(self):
        if self.panel.isHidden():
            self.open()
        else:
            self.close_panel()

    def update_knobs(self):
        self.parentWidget().update()
        active = self.hovered or (self.trigger.hasFocus() and bool(self.trigger.property('keyboard')))
        if active != self.knobs_active:
            self.knobs_active = active
            if active:
                self.trigger.slide.start()
            else:
                self.trigger.slide.stop()
                self.trigger.slide.setCurrentTime(0)

    def leaveEvent(self, event):
        focus = QApplication.focusWidget()
        if not focus or not self.isAncestorOf(focus):
            self.close_panel()
        super().leaveEvent(event)

    def focus_changed(self, old, new):
        if self.trigger in (old, new):
            self.update_knobs()
        if old and self.isAncestorOf(old) and (not new or not self.isAncestorOf(new)):
            self.close_panel()

    def eventFilter(self, obj, event):
        if obj == self.trigger and event.type() in (QEvent.Enter, QEvent.Leave):
            self.hovered = event.type() == QEvent.Enter
            if self.hovered:
                self.open()
            self.update_knobs()
        elif event.type() == QEvent.FocusIn:
            keyboard = event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason)
            obj.setProperty('keyboard', keyboard)
            if keyboard and obj == self.trigger:
                self.open()
            self.panel.update()
        elif event.type() == QEvent.MouseButtonPress:
            if not isinstance(obj, Parameter) or not obj.hasFocus():
                obj.setProperty('keyboard', False)
            if obj == self.trigger:
                self.update_knobs()
            self.panel.update()
        elif event.type() == QEvent.KeyPress:
            obj.setProperty('keyboard', True)
            self.panel.update()
            if event.key() == Qt.Key_Escape:
                self.trigger.setFocus(Qt.OtherFocusReason)
                self.trigger.setProperty('keyboard', True)
                self.close_panel()
                self.update_knobs()
                return True
            if obj == self.trigger and event.key() == Qt.Key_Down:
                self.open()
                (self.reset if self.adjusted() else self.mirrors[0]).setFocus(Qt.TabFocusReason)
                return True
            if isinstance(obj, QAbstractButton) and event.key() in (Qt.Key_Enter, Qt.Key_Return):
                if obj != self.enabled:
                    obj.click()
                return True
        return False


class PlayerFrame(QWidget):
    """Anchor the white player control over the same local frame in either theme."""
    def __init__(self, with_history):
        super().__init__()
        self.setFixedSize(360, 526)
        self.image = landscape(640, 360)
        self.controls = Loudness(with_history)
        self.controls.setParent(self)
        self.controls.move(60, 0)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.save()
            p.translate(180, 420.5)
            x, y = self.controls.mirrors
            p.scale(-1 if x.isChecked() else 1, -1 if y.isChecked() else 1)
            picture(p, QRectF(-180, -101.5, 360, 203), self.image)
            p.restore()
            shade = QLinearGradient(0, 458, 0, 522)
            shade.setColorAt(0, QColor(0, 0, 0, 0))
            shade.setColorAt(1, QColor(0, 0, 0, 184))
            p.fillRect(0, 458, 360, 64, shade)
            trigger = self.controls.trigger
            if trigger.hasFocus() and trigger.property('keyboard'):
                p.setPen(QPen(Qt.white, 2, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin))
                rect = QRectF(trigger.geometry().translated(self.controls.pos()))
                p.drawRect(rect.adjusted(-3, -3, 3, 3))
