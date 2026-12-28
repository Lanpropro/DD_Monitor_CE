"""In-gallery surfaces with no real dialogs, credentials or navigation."""
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QWidget
from ddm import motion, theme
from .bewly_buttons import ButtonOutline, Tool
from .bewly_media import landscape
from .bewly_motion import Action, BLUE, Reveal, blend, foreground, move, popover_shadow, secondary, timing, tween, ui_font
from .bewly_inputs import fill
from .bewly_parts import Item, PreviewScrollBar, Surface, icon, label, scroll
from .bewly_player import WindowButton


class ModalBackdrop(QWidget):
    """Composite the panel and its mask before fading the entire dialog."""
    def __init__(self, parent):
        super().__init__(parent)
        self.pressed = False

    def on_mask(self, event):
        point = event.position().toPoint()
        return self.rect().contains(point) and not self.parentWidget().panel.geometry().contains(point)

    def mousePressEvent(self, event):
        self.pressed = event.button() == Qt.LeftButton and self.on_mask(event)

    def mouseReleaseEvent(self, event):
        pressed, self.pressed = self.pressed, False
        if pressed and event.button() == Qt.LeftButton and self.on_mask(event):
            self.parentWidget().close_panel()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor(0, 0, 0, 102))
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 4 if theme.is_light() else 5))
            rect = QRectF(self.parentWidget().panel.geometry())
            outside = QPainterPath()
            outside.addRect(QRectF(self.rect()))
            outside.addRoundedRect(rect, 24, 24)
            p.setClipPath(outside)
            # The three original shadows are offset down by 30–34 px with negative spread.
            for i in range(24):
                spread = (i-17)*2.25
                radius = max(1, 24+spread)
                p.drawRoundedRect(rect.adjusted(-spread, 32-spread, spread, 32+spread), radius, radius)


class Overlay(QWidget):
    def __init__(self, title, panel, *, duration=300, delay=17, scale=1, dx=0, dy=0, backdrop=False):
        super().__init__()
        self.setFixedSize(panel.width()+32, panel.height()+32)
        self.panel = panel
        if backdrop:
            layer = ModalBackdrop(self)
            layer.setGeometry(self.rect())
            panel.setParent(layer)
        else:
            panel.setParent(self)
            layer = panel
        panel.move(16, 16)
        self.effect = Reveal(layer, duration, scale, dy, dx, delay=delay)
        self.trigger = Action(title)
        self.trigger.setParent(self)
        self.trigger.adjustSize()
        self.trigger.move((self.width()-self.trigger.width())//2, (self.height()-self.trigger.height())//2)
        self.trigger.clicked.connect(self.flip)
        self.effect.animation.finished.connect(self.settled)
        self.setFocusPolicy(Qt.StrongFocus)
        self.started = False

    def settled(self):
        self.trigger.setVisible(not self.effect.open)

    def showEvent(self, event):
        if not self.started:
            self.started = True
            self.open_panel()

    def flip(self):
        if self.effect.open:
            self.close_panel()
        else:
            self.open_panel()

    def open_panel(self):
        self.trigger.hide()
        self.effect.show_panel(True)

    def close_panel(self):
        self.effect.show_panel(False)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close_panel()
        elif event.key() in (Qt.Key_Enter, Qt.Key_Return) and not self.effect.open:
            self.open_panel()
        else:
            super().keyPressEvent(event)


class LocalCode(QWidget):
    """Preview a non-functional code pointing at a reserved, invalid domain."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setGeometry(196, 160, 158, 158)
        self.revision = 0
        self.refresh()

    def refresh(self):
        import qrcode

        url = 'https://example.invalid/offline'
        # Match QRCodeVue's mask for this fixed, non-routable sample address.
        code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, border=0,
                             mask_pattern=4 if not self.revision else None)
        code.add_data(url+(f'?sample={self.revision}' if self.revision else ''))
        self.matrix = code.get_matrix()
        # Fill adjacent cells as one shape, without seams at fractional scale.
        self.modules = QPainterPath()
        self.modules.setFillRule(Qt.WindingFill)
        step = 150/len(self.matrix)
        for y, row in enumerate(self.matrix):
            for x, bit in enumerate(row):
                if bit:
                    self.modules.addRect(QRectF(x*step, y*step, step, step))
        self.revision += 1
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(self.rect(), Qt.white)
            # The code starts at 163.5 px in the centered panel. QWidget.move
            # rounds its origin down by half a pixel for odd panel heights.
            p.translate(4, 3.5+(self.parentWidget().height()%2)/2)
            p.setRenderHint(QPainter.Antialiasing)
            p.fillPath(self.modules, Qt.black)


class ModalSurface(QWidget):
    def track_focus(self):
        self.focus_item = None
        self.outline = tween(self, 300, lambda _: self.update(), 'ease')
        for button in self.findChildren(Action):
            button.setProperty('outerFocus', True)
            button.setFocusPolicy(Qt.StrongFocus)
            button.installEventFilter(self)

    def eventFilter(self, obj, event):
        # Keep pointer focus invisible until the next key, including Esc during dismissal.
        kind = event.type()
        if kind == QEvent.FocusIn:
            target = obj if event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason) else None
        elif kind == QEvent.KeyPress and obj.hasFocus():
            target = obj
        elif kind in (QEvent.FocusOut, QEvent.MouseButtonPress):
            target = None
        else:
            return False
        if target is not self.focus_item:
            self.focus_item = target
            self.outline.stop()
            if target and target.kind == 'dialog':
                self.outline.start()
            self.update()
        return False

    def focus_rect(self):
        rect = QRectF(self.focus_item.geometry())
        if isinstance(self.focus_item, Folder):
            return self.focus_item.box.translated(rect.topLeft())
        return rect

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            light = theme.is_light()
            gradient = QLinearGradient(0, 0, 0, 70)
            # Approximate the two saturation filters over the preview's neutral backdrop.
            header = QColor('#e6e6f0' if light else '#31343b')
            glass = QColor('#adeff0f7' if light else '#ad34383e')
            # The browser isolates backdrop blur while the enclosing layer fades.
            effect = self.parentWidget().graphicsEffect()
            if effect.isEnabled() and effect.animation.currentTime() >= Dialog.DELAY:
                header, glass = header.darker(102), glass.darker(114 if light else 107)
            gradient.setColorAt(.6, header)
            gradient.setColorAt(1., glass)
            p.setBrush(gradient)
            p.setPen(QPen(QColor(131, 131, 145, 41), 1))
            frame = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
            p.drawRoundedRect(frame, 24, 24)
            p.setBrush(Qt.NoBrush)
            for border in range(1, 14):
                glow = (1-border/14)**2
                p.setPen(QPen(QColor(255, 255, 255, round((92 if light else 6)*glow)), 1))
                p.drawRoundedRect(frame.adjusted(border, border, -border, -border), 24-border, 24-border)
            popover_shadow(p, QRectF(self.width()-63, 20, 32, 32), 8)
            if self.focus_item:
                t = self.outline.currentValue() if self.focus_item.kind == 'dialog' else 1.
                if t > 0:
                    d = 3*t
                    radius = 0 if isinstance(self.focus_item, Folder) else 8+d
                    p.setPen(QPen(QColor(0, 161, 214, 102), 2*t))
                    p.drawRoundedRect(self.focus_rect().adjusted(-d, -d, d, d), radius, radius)


class Folder(Item):
    box = QRectF(12, 12, 24, 24)

    def __init__(self, parent, title, count, y):
        super().__init__(parent, title, (31, y, 378, 48), inset=48, checkable=True, ms=0)
        self.count = count
        self.checked_bg = QColor(Qt.transparent)
        self.checked_weight = self.weight

    def paintEvent(self, event):
        self.highlight = fill(2) if self.isDown() else fill()
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            checked = self.isChecked()
            p.setPen(Qt.NoPen if checked else QPen(QColor('#929292'), 1))
            p.setBrush(QColor(BLUE if checked else 'white' if theme.is_light() else '#3b3b3b'))
            p.drawRoundedRect(self.box, 2, 2)
            if checked:
                icon(p, 'tick', 24, 24, 21, '#15181e')
            p.setPen(QColor(secondary()))
            p.setFont(ui_font(12))
            p.drawText(self.rect().adjusted(0, 0, -12, 0), Qt.AlignVCenter | Qt.AlignRight, self.count)


class Dialog(Overlay):
    DELAY = 33

    def __init__(self, n):
        w, h, title = {
            50: (420, 173, '确认删除'),
            51: (550, 407, '授权 BewlyCat 使用 access key'),
            79: (440, 366, '收藏到收藏夹'),
        }[n]
        panel = ModalSurface()
        panel.setFixedSize(w, h)
        super().__init__({50: '确认删除', 51: '预览授权框', 79: '添加收藏'}[n], panel, delay=self.DELAY, backdrop=True)
        self.n = n
        self.confirmed = False
        heading = label(panel, title, (31, 23 if n == 51 else 24, w-124, 22), weight=QFont.DemiBold,
                        align=Qt.AlignCenter if n == 51 else Qt.AlignVCenter)
        close = Tool('close', '关闭', 'dialog')
        close.setParent(panel)
        close.setFixedSize(32, 32)
        close.move(w-63, 20)
        close.clicked.connect(self.close_panel)
        if n == 51:
            lead = label(panel, '使用 Bilibili 移动应用程序扫描此二维码，以授权获取 access key。',
                         (31, 79, 488, 21), align=Qt.AlignCenter)
            desc = label(panel, '授权使用后能在首页推送 bilibili App 端算法的推荐视频，授权 key 有效期约为一个月，'
                                '过后记得重新授权获取 access key。', (31, 106, 488, 38), 13, secondary())
            # The original uses 0.875rem at a 15px root. Keep its 13.125px CJK advance.
            font = desc.font()
            font.setLetterSpacing(QFont.AbsoluteSpacing, .125)
            desc.setFont(font)
            desc.setTextFormat(Qt.RichText)
            desc.setText(f'<p style="margin:0;line-height:18.75px">{desc.text()}</p>')
            desc.setWordWrap(True)
            self.code = LocalCode(panel)
            self.refresh = Action('刷新', kind='secondary')
            self.refresh.setParent(panel)
            self.refresh.setFixedWidth(50)
            self.refresh.move(250, 348)
            self.note = label(panel, '离线示例，不可登录', (31, 333, 488, 21), align=Qt.AlignCenter)
            self.centered_labels = (heading, lead, self.note)
            self.poll = QTimer(self, singleShot=True, interval=3000)
            self.poll.timeout.connect(lambda: self.status(True))
            self.setFixedHeight(460)
            self.effect.widget.setGeometry(self.rect())
            self.status(False)
            self.refresh.clicked.connect(self.code.refresh)
            self.refresh.clicked.connect(self.restart)
            panel.track_focus()
            return
        if n == 50:
            label(panel, '确认删除这条记录吗？', (31, 79, 358, 21))
        else:
            self.folders()
        self.cancel = Item(panel, '取消', (w-139, h-58, 50, 34), size=13, weight=QFont.DemiBold,
                           inset=0, centered=True, ms=150)
        self.cancel.clicked.connect(self.close_panel)
        self.accept = Action('确定', True)
        self.accept.setParent(panel)
        self.accept.setFixedWidth(50)
        self.accept.move(w-81, h-58)
        self.accept.clicked.connect(self.confirm)
        panel.track_focus()

    def open_panel(self):
        if self.n == 51:
            self.restart()
        super().open_panel()

    def close_panel(self):
        if self.n == 51:
            self.poll.stop()
        super().close_panel()

    def restart(self):
        self.status(False)
        self.poll.start()

    def status(self, received):
        self.note.setVisible(received)
        self.panel.setFixedHeight(428 if received else 407)
        self.panel.move(16, (self.height()-self.panel.height())//2)
        # The additional 21 px line shifts the centered content by 10.5 px.
        for text in self.centered_labels:
            text.setContentsMargins(0, 0, 0, int(received))
        self.code.update()
        self.refresh.move(250, 369 if received else 348)

    def folders(self):
        label(self.panel, '日落之前', (31, 78, 378, 24), weight=QFont.DemiBold)
        label(self.panel, '选择收藏夹，可多选，取消勾选可移出收藏夹。', (31, 114, 378, 24))
        folders = (('默认收藏夹', '36'), ('旅行', '12'), ('音乐', '8'))
        self.options = [Folder(self.panel, name, count, 150+48*i) for i, (name, count) in enumerate(folders)]

    def confirm(self):
        self.confirmed = True
        self.close_panel()

    def keyPressEvent(self, event):
        if self.effect.open and self.n != 51 and event.key() in (Qt.Key_Enter, Qt.Key_Return):
            self.confirm()
        else:
            super().keyPressEvent(event)


class TooltipBubble(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setGeometry(24, 13, 68, 27)
        self.box = QRectF(.5, .5, 67, 26)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(Qt.black if theme.is_light() else Qt.white)
            p.drawRoundedRect(self.box, 6, 6)
            p.setPen(Qt.white if theme.is_light() else Qt.black)
            font = ui_font(13, QFont.Medium)
            font.setHintingPreference(QFont.PreferVerticalHinting)
            p.setFont(font)
            p.drawText(self.box.translated(0, .5), Qt.AlignCenter, self.parentWidget().trigger.text())


class Tooltip(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(116, 86)
        self.trigger = Action('稍后再看')
        self.trigger.setParent(self)
        self.trigger.setFixedWidth(76)
        ButtonOutline(self.trigger, 8)
        self.trigger.move(20, 46)
        self.tip = TooltipBubble(self)
        self.effect = Reveal(self.tip, 300, 1, curve='ease')
        self.effect.animation.valueChanged.connect(lambda _: self.update())
        self.trigger.installEventFilter(self)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if not self.tip.isHidden():
                p.setOpacity(self.effect.animation.currentValue())
                popover_shadow(p, self.tip.box.translated(self.tip.pos()), 6)
                p.setOpacity(1.)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Enter:
            self.effect.show_panel(True)
        elif event.type() == QEvent.Leave:
            self.effect.show_panel(False)
        return False


class ToastAction(Action):
    def __init__(self, panel, *, dismiss=False):
        super().__init__('关闭' if dismiss else '撤销')
        self.setParent(panel)
        self.dismiss = dismiss
        if dismiss:
            self.setFixedSize(24, 24)
            self.move(325, 11)
        else:
            self.setFixedSize(26, 18)
            self.move(39, 41)
        self.keyboard = False

    def set_keyboard_focus(self, visible):
        if visible == self.keyboard:
            return
        self.keyboard = visible
        if self.dismiss:
            move(self.hover, visible or self.underMouse())
        self.parentWidget().update()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.set_keyboard_focus(event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason))

    def focusOutEvent(self, event):
        self.set_keyboard_focus(False)
        super().focusOutEvent(event)

    def leaveEvent(self, event):
        if not self.keyboard:
            super().leaveEvent(event)

    def mousePressEvent(self, event):
        self.set_keyboard_focus(False)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        self.set_keyboard_focus(True)
        if event.key() in (Qt.Key_Enter, Qt.Key_Return):
            self.click()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            r = QRectF(self.rect())
            hot = self.hover.currentValue()
            if self.dismiss:
                p.translate(r.center())
                scale = 1-.08*self.press.currentValue()
                p.scale(scale, scale)
                p.translate(-r.center())
                p.setPen(Qt.NoPen)
                p.setBrush(blend(fill(), fill(2), hot))
                p.drawRoundedRect(r, 6, 6)
                p.translate(0, .65)
                width = 1.5 if theme.is_light() else 1.75
                p.setPen(QPen(blend(secondary(), foreground(), hot), width, Qt.SolidLine, Qt.FlatCap))
                p.drawLine(8, 8, 16, 16)
                p.drawLine(8, 16, 16, 8)
            else:
                p.setPen(QColor(BLUE))
                font = ui_font(13, QFont.DemiBold)
                font.setUnderline(self.underMouse() or self.keyboard)
                p.setFont(font)
                p.drawText(r.translated(0, .5), Qt.AlignVCenter, self.text())


class ToastSurface(Surface):
    def __init__(self, warning):
        super().__init__(360, 50 if warning else 72)
        self.warning = warning
        self.accent = QColor('#f59e0b' if warning else '#3abff8')
        self.remaining = 1.

    def elapsed(self, value):
        self.remaining = 1-value
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 11, 11)
            p.setClipPath(clip)
            p.fillRect(QRectF(1, self.height()-3, 358*self.remaining, 2), self.accent)
            p.setPen(Qt.NoPen)
            circle = QRectF(13, 14, 18, 18)
            halo = QColor(self.accent)
            halo.setAlpha(3)
            p.setBrush(halo)
            for i in range(1, 9):
                p.drawEllipse(circle.translated(0, 2).adjusted(-i, -i, i, i))
            p.setBrush(self.accent)
            p.drawEllipse(circle.adjusted(.3, .3, -.3, -.3))
            # These marks are part of the icon and do not use the system font.
            p.setBrush(QColor('#ffffff' if theme.is_light() else '#303338'))
            if self.warning:
                p.drawRoundedRect(QRectF(20.6, 18.35, 2.8, 5.7), .6, .6)
                p.drawEllipse(QRectF(20.5, 24.65, 3, 3))
            else:
                p.drawEllipse(QRectF(20.5, 18.35, 3, 3))
                p.drawRoundedRect(QRectF(20.3, 22, 2.8, 1.4), .35, .35)
                p.drawRect(QRectF(21, 23, 2.1, 3.5))
                p.drawRoundedRect(QRectF(20, 26, 4, 1.5), .3, .3)
            action = self.focusWidget()
            if isinstance(action, ToastAction) and not action.dismiss and action.keyboard:
                box = QRectF(action.geometry()).translated(0, .25)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(Qt.white if theme.is_light() else Qt.black, 4))
                p.drawRoundedRect(box, 3, 3)
                p.setPen(QPen(QColor(BLUE), 2))
                p.drawRoundedRect(box, 3, 3)


class Toast(Overlay):
    dismissed = Signal()

    def __init__(self, *, warning=''):
        panel = ToastSurface(bool(warning))
        super().__init__('添加至稍后再看', panel, duration=300, delay=0, scale=.98, dx=18, dy=-4)
        self.effect.enter_blur = 3.
        self.warning = bool(warning)
        message = warning or '已添加至稍后再看'
        label(panel, message, (39, 13, 278, 22), weight=QFont.Medium)
        if not warning:
            self.undo = ToastAction(panel)
            self.undo.clicked.connect(self.close_panel)
            self.undo.installEventFilter(self)
        self.dismiss = ToastAction(panel, dismiss=True)
        self.dismiss.clicked.connect(self.close_panel)
        self.dismiss.installEventFilter(self)
        self.effect.animation.valueChanged.connect(lambda _: self.update())
        duration = 5000 if warning else 4000
        self.expiry = tween(self, duration, panel.elapsed, 'linear')
        self.expiry.setDuration(duration)
        self.expiry.finished.connect(self.close_panel)
        self.drag_start = None
        self.drag_offset = 0
        self.recover = tween(self, 200, self.translate, 'ease')
        self.recover.setEndValue(0.)
        panel.installEventFilter(self)

    def paintEvent(self, event):
        if self.effect.animation.currentValue() > 0:
            with QPainter(self) as p:
                p.setRenderHint(QPainter.Antialiasing)
                p.translate(self.panel.pos())
                self.effect.transform(p)
                popover_shadow(p, QRectF(self.panel.rect()), 12)

    def settled(self):
        if self.warning:
            if not self.effect.open:
                self.hide()
                self.dismissed.emit()
        else:
            super().settled()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self.recover.stop()
            self.drag_start = event.globalPosition().x()-self.drag_offset
            # The timeout resumes outside the pre-drag bounds, even mid-snapback.
            self.drag_bounds = QRectF(self.panel.rect()).translated(self.drag_offset, 0)
            return obj is self.panel
        if event.type() == QEvent.MouseMove and self.drag_start is not None:
            if self.expiry.state() == self.expiry.State.Running:
                self.expiry.pause()
            self.translate(event.globalPosition().x()-self.drag_start)
            return True
        if event.type() == QEvent.MouseButtonRelease and self.drag_start is not None:
            self.drag_start = None
            if self.effect.opacity <= 0:
                if isinstance(obj, ToastAction):
                    obj.setDown(False)
                    obj.held = False
                    move(obj.press, 0)
                self.close_panel()
                return True
            # Global screen coordinates can round an exact edge out at fractional DPI.
            pos = obj.mapTo(self.panel, event.position()) + QPointF(self.drag_offset, 0)
            if self.drag_offset:
                if self.recover.duration():
                    self.recover.setStartValue(float(self.drag_offset))
                    self.recover.start()
                else:
                    self.translate(0.)
            if not self.drag_bounds.contains(pos) and self.expiry.state() == self.expiry.State.Paused:
                self.expiry.resume()
            return obj is self.panel
        if obj is not self.panel:
            return False
        if event.type() == QEvent.Enter and self.expiry.state() == self.expiry.State.Running:
            self.expiry.pause()
        elif event.type() == QEvent.Leave and self.drag_start is None and self.expiry.state() == self.expiry.State.Paused:
            self.expiry.resume()
        return False

    def translate(self, value):
        # Swiping 60% of the toast width dismisses it without another leave transition.
        offset = round(value)
        self.move(self.x()+offset-self.drag_offset, self.y())
        self.drag_offset = offset
        self.effect.opacity = max(0., 1-abs(value)/(.6*self.panel.width()))
        self.effect.setEnabled(bool(offset) or self.effect.animation.state() != self.effect.animation.State.Stopped)
        self.effect.update()
        self.update()

    def open_panel(self):
        self.effect.dx, self.effect.dy = 18, -4
        if self.panel.isHidden():
            # Restoring a duration after a swipe would revive the old start value (1).
            self.effect.animation.setStartValue(0.)
        self.effect.animation.setEasingCurve(timing('press'))
        self.effect.animation.setDuration(300 if motion.enabled() else 0)
        super().open_panel()
        self.expiry.start()

    def close_panel(self):
        self.expiry.stop()
        self.drag_start = None
        self.recover.stop()
        swiped = self.effect.opacity <= 0
        self.effect.dx, self.effect.dy = 12, 0
        self.effect.animation.setEasingCurve(timing('standard'))
        self.effect.animation.setDuration(200 if motion.enabled() and not swiped else 0)
        super().close_panel()
        if self.drag_offset:
            self.translate(0.)


class WarningHost(QWidget):
    """Own the sample's warning queue while drawing its toasts above the stage."""
    def __init__(self, message):
        super().__init__()
        self.warning_message = message
        self.warnings = []
        self.queued = 0

    def eventFilter(self, obj, event):
        if obj is self.parentWidget() and event.type() == QEvent.Resize:
            self.place_warnings()
        return super().eventFilter(obj, event)

    def show_warning(self):
        # The reference displays four newest-first toasts, then queues the next one.
        if len(self.warnings) >= 4:
            self.queued += 1
            return
        stage = self.parentWidget() or self
        if not self.warnings and stage is not self:
            stage.installEventFilter(self)
        toast = Toast(warning=self.warning_message)
        toast.setParent(stage)
        toast.shift = tween(toast, 300, lambda y: toast.move(toast.x(), round(y)))
        toast.dismissed.connect(self.remove_warning)
        self.warnings.insert(0, toast)
        self.place_warnings()
        toast.show()
        toast.raise_()

    def place_warnings(self):
        stage = self.parentWidget() or self
        x = max(0, stage.width()-388)
        top = min(60, max(0, stage.height()-82))
        for i, toast in enumerate(self.warnings):
            y = top+58*i
            toast.shift.stop()
            if toast.isHidden() or not toast.shift.duration():
                toast.move(x, y)
            else:
                toast.move(x, toast.y())
                toast.shift.setStartValue(float(toast.y()))
                toast.shift.setEndValue(float(y))
                toast.shift.start()

    def remove_warning(self):
        toast = self.sender()
        self.warnings.remove(toast)
        toast.deleteLater()
        if self.queued:
            self.queued -= 1
            self.show_warning()
        elif self.warnings:
            self.place_warnings()
        elif self.parentWidget():
            self.parentWidget().removeEventFilter(self)

    def hideEvent(self, event):
        if self.parentWidget():
            self.parentWidget().removeEventFilter(self)
        for toast in self.warnings:
            toast.dismissed.disconnect(self.remove_warning)
            toast.hide()
            toast.deleteLater()
        self.warnings.clear()
        self.queued = 0
        super().hideEvent(event)


class ContextMenu(Overlay):
    def __init__(self, titles=('稍后再看', '添加收藏', '不感兴趣'), *, danger=2):
        panel = Surface(220, 120+round((len(titles)-3)*37.75), 16)
        super().__init__('更多操作', panel, duration=0, delay=0)
        self.active_fill = QColor(131, 131, 145, 77 if theme.is_light() else 51)
        self.pressed_fill = QColor(131, 131, 145, 115 if theme.is_light() else 77)
        self.entries = []
        self.index = 0
        self.selected = None
        for i, name in enumerate(titles):
            row = Item(panel, name, (5, 5+round(i*37.75), 210, 34), size=13, ms=0,
                       symbol='tabler:x' if i == danger else '', inset=8 if i == danger else 32, weight=QFont.Medium)
            row.icon_size, row.icon_gap = 16, 24
            row.text_dy = .5
            row.highlight = self.active_fill
            row.focus_ink = QColor(0, 161, 214, 102)
            row.setProperty('outerFocus', True)
            row.setFocusPolicy(Qt.StrongFocus)
            if i == danger:
                row.ink = '#e5484d'
            row.installEventFilter(self)
            row.clicked.connect(lambda _, j=i: self.select(j))
            self.entries.append(row)
        self.highlight(0, False)

    def open_panel(self):
        super().open_panel()
        self.highlight(0)

    def highlight(self, i, focus=True):
        self.index = i % len(self.entries)
        for j, entry in enumerate(self.entries):
            entry.normal = entry.highlight if j == self.index else QColor(Qt.transparent)
            # Hover changes the active option without moving keyboard focus.
            if focus:
                entry.setProperty('focusRing', j == self.index)
            entry.update()
        if focus:
            self.entries[self.index].setFocus(Qt.TabFocusReason)

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Enter:
            self.highlight(self.entries.index(obj), False)
        elif kind == QEvent.FocusIn:
            obj.setProperty('focusRing', event.reason() != Qt.MouseFocusReason)
            self.highlight(self.entries.index(obj), False)
        elif kind == QEvent.FocusOut:
            obj.setProperty('focusRing', False)
        elif kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease) and event.button() == Qt.LeftButton:
            obj.setProperty('focusRing', False)
            pressed = kind == QEvent.MouseButtonPress
            obj.highlight = self.pressed_fill if pressed else self.active_fill
            self.highlight(self.entries.index(obj) if pressed else self.index, False)
        elif kind == QEvent.KeyPress:
            if event.key() in (Qt.Key_Tab, Qt.Key_Backtab):
                self.close_panel()
                return True
            if event.key() in (Qt.Key_Home, Qt.Key_End, Qt.Key_Up, Qt.Key_Down,
                               Qt.Key_Enter, Qt.Key_Return, Qt.Key_Space, Qt.Key_Escape):
                self.keyPressEvent(event)
                return True
        return False

    def paintEvent(self, event):
        if not self.effect.open:
            return
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            frame = QRectF(self.panel.geometry())
            outside = QPainterPath()
            outside.addRect(QRectF(self.rect()))
            outside.addRoundedRect(frame, 16, 16)
            p.setClipPath(outside)
            p.setPen(Qt.NoPen)
            for dy, blur, inset, alpha in ((4, 6, 1, 20), (2, 4, 2, 10 if theme.is_light() else 15)):
                for i in range(-blur, blur+1):
                    spread = i-inset
                    p.setBrush(QColor(0, 0, 0, round(alpha*(blur-abs(i))/blur**2)))
                    box = frame.translated(0, dy).adjusted(-spread, -spread, spread, spread)
                    p.drawRoundedRect(box, 16+spread, 16+spread)

    def settled(self):
        # With no caller in the gallery the menu can be reopened on the empty canvas.
        self.trigger.hide()
        self.update()

    def mousePressEvent(self, event):
        if not self.effect.open:
            self.open_panel()
        elif not self.panel.geometry().contains(event.position().toPoint()):
            self.close_panel()

    def select(self, i):
        self.selected = self.entries[i].text()
        self.close_panel()

    def keyPressEvent(self, event):
        destinations = {Qt.Key_Home: 0, Qt.Key_End: -1, Qt.Key_Up: self.index-1, Qt.Key_Down: self.index+1}
        key = event.key()
        if self.effect.open and key in destinations:
            self.highlight(destinations[key])
        elif self.effect.open and key in (Qt.Key_Enter, Qt.Key_Return, Qt.Key_Space):
            self.select(self.index)
        else:
            super().keyPressEvent(event)


class Drawer(Overlay):
    def __init__(self):
        panel = Surface(680, 440, 0, 'rgba(0,0,0,153)', False)
        super().__init__('打开抽屉', panel, delay=33)
        self.effect.animation.setEasingCurve(timing('material', 33/333))
        self.external = WindowButton(panel, '在新标签页打开', (396, 15, 139, 34))
        self.exit = WindowButton(panel, '关闭', (542, 15, 123, 34), shortcut=True)
        # A second graphics effect inside Reveal offsets the header in the captured pixmap.
        self.effect.enabledChanged.connect(self.header_effects)
        self.header_effects(self.effect.isEnabled())
        # The preview shows the drawer closing, without opening a browser.
        self.external.clicked.connect(self.close_panel)
        self.exit.clicked.connect(self.close_panel)
        self.pending_escape = QTimer(self, singleShot=True)
        self.pending_escape.timeout.connect(self.on_escape)
        self.confirm = QTimer(self, singleShot=True, interval=1300)
        self.confirm.timeout.connect(self.reset_close)

        # The mask and header stay in place. Only the clipped page slides.
        self.clip = QWidget(self)
        self.clip.setGeometry(16, 80, 680, 376)
        self.page = Surface(680, 376, 0, 'white', False, self.clip)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, 680, 388), 12, 12)
        self.page.setMask(QRegion(path.toFillPolygon().toPolygon()))
        self.slide = tween(self, 300, self.position, 'ease', delay=33)
        self.slide.setEndValue(0.)
        self.position(0)
        image = label(None, '', (0, 0, 665, 379))
        image.setStyleSheet('background:black;')
        image.setPixmap(landscape(640, 360).scaled(665, 374, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        image.setAlignment(Qt.AlignTop)
        self.view = scroll(self.page, image, (0, 0, 680, 376))
        self.view.setVerticalScrollBar(PreviewScrollBar(Qt.Vertical))
        self.view.verticalScrollBar().setProperty('thumbColor', QColor('#8b8b8b'))
        self.view.setStyleSheet('QScrollArea{border:none;background:white;}'
                                'QScrollBar:vertical{width:15px;margin:16px 0;}')

    def header_effects(self, fading):
        for button in (self.external, self.exit):
            button.graphicsEffect().setEnabled(not fading)

    def position(self, t):
        self.page.move(0, round(self.page.height()*(1-t)))

    def reset_close(self):
        self.confirm.stop()
        self.external.move(396, 15)
        self.exit.setText('关闭')
        self.exit.setAccessibleName('关闭')
        self.exit.primary = False
        self.exit.setFixedWidth(123)
        self.exit.move(542, 15)

    def keyPressEvent(self, event):
        if self.effect.open and event.key() == Qt.Key_Escape:
            if not event.isAutoRepeat():
                self.pending_escape.start(0)
            return
        super().keyPressEvent(event)

    def on_escape(self):
        if self.confirm.isActive():
            self.close_panel()
        elif self.effect.open:
            self.confirm.start()
            self.external.move(316, 15)
            self.exit.setText('再次按下 Esc 关闭')
            self.exit.setAccessibleName(self.exit.text())
            self.exit.primary = True
            self.exit.setFixedWidth(203)
            self.exit.move(462, 15)

    def mouseReleaseEvent(self, event):
        if (event.button() == Qt.LeftButton and self.effect.open and event.position().y() < self.clip.y()
                and self.panel.geometry().contains(event.position().toPoint())):
            self.close_panel()
        else:
            super().mouseReleaseEvent(event)

    def open_panel(self):
        self.reset_close()
        self.clip.show()
        self.view.verticalScrollBar().setValue(0)
        self.view.show()
        move(self.slide, 1)
        super().open_panel()

    def close_panel(self):
        self.pending_escape.stop()
        self.confirm.stop()
        self.view.hide()
        move(self.slide, 0)
        super().close_panel()

    def settled(self):
        self.clip.setVisible(self.effect.open)
        super().settled()


def panels(n):
    if n in (50, 51, 79):
        return Dialog(n)
    return {46: Tooltip, 48: Toast, 49: ContextMenu, 53: Drawer}[n]()
