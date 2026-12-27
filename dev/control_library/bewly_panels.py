"""In-gallery surfaces with no real dialogs, credentials or navigation."""
from PySide6.QtCore import QEvent, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QWidget
from ddm import motion, theme
from .bewly_buttons import Tool
from .bewly_media import landscape
from .bewly_motion import Action, BLUE, Reveal, foreground, move, popover_shadow, secondary, timing, tween
from .bewly_parts import Item, PreviewScrollBar, Surface, icon, label, scroll
from .bewly_player import WindowButton


class ModalBackdrop(QWidget):
    """Composite the panel and its mask before fading the entire dialog."""
    def mouseReleaseEvent(self, event):
        owner = self.parentWidget()
        if event.button() == Qt.LeftButton and not owner.panel.geometry().contains(event.position().toPoint()):
            owner.close_panel()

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
        self.revision += 1
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(self.rect(), Qt.white)
            step = 150/len(self.matrix)
            for y, row in enumerate(self.matrix):
                for x, bit in enumerate(row):
                    if bit:
                        p.fillRect(QRectF(4+x*step, 4+y*step, step, step), Qt.black)


class ModalSurface(QWidget):
    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            light = theme.is_light()
            gradient = QLinearGradient(0, 0, 0, 70)
            header = QColor('#ececf6' if light else '#32363e')
            glass = QColor('#adededf6' if light else '#ad35383c')
            # The browser isolates backdrop blur while the enclosing layer fades.
            effect = self.parentWidget().graphicsEffect()
            if effect.isEnabled() and effect.animation.currentTime() >= Dialog.DELAY:
                header, glass = header.darker(104), glass.darker(111)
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


class Folder(Item):
    def __init__(self, parent, title, count, y):
        super().__init__(parent, title, (31, y, 378, 48), inset=48, checkable=True, ms=0)
        self.count = count
        self.checked_bg = QColor(Qt.transparent)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            checked = self.isChecked()
            p.setPen(Qt.NoPen if checked else QPen(QColor('#929292'), 1))
            p.setBrush(QColor(BLUE if checked else 'white' if theme.is_light() else '#3b3b3b'))
            p.drawRoundedRect(QRectF(12, 12, 24, 24), 2, 2)
            if checked:
                icon(p, 'tick', 24, 24, 21, '#15181e')
            p.setPen(QColor(secondary()))
            p.setFont(self.font())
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
        label(panel, title, (31, 23 if n == 51 else 24, w-124, 22), weight=QFont.DemiBold,
              align=Qt.AlignCenter if n == 51 else Qt.AlignVCenter)
        close = Tool('close', '关闭', 'dialog')
        close.setParent(panel)
        close.setFixedSize(32, 32)
        close.move(w-63, 20)
        close.clicked.connect(self.close_panel)
        if n == 51:
            label(panel, '使用 Bilibili 移动应用程序扫描此二维码，以授权获取 access key。',
                  (31, 79, 488, 21), align=Qt.AlignCenter)
            desc = label(panel, '授权使用后能在首页推送 bilibili App 端算法的推荐视频，授权 key 有效期约为一个月，'
                                '过后记得重新授权获取 access key。', (31, 106, 488, 38), 13, secondary())
            # The original uses 0.875rem at a 15px root. Keep its 13.125px CJK advance.
            font = desc.font()
            font.setLetterSpacing(QFont.AbsoluteSpacing, .125)
            desc.setFont(font)
            desc.setWordWrap(True)
            self.code = LocalCode(panel)
            self.refresh = Action('刷新', kind='secondary')
            self.refresh.setParent(panel)
            self.refresh.setFixedWidth(50)
            self.refresh.setFocusPolicy(Qt.TabFocus)
            self.refresh.move(250, 348)
            self.note = label(panel, '离线示例，不可登录', (31, 333, 488, 21), align=Qt.AlignCenter)
            self.poll = QTimer(self, singleShot=True, interval=3000)
            self.poll.timeout.connect(lambda: self.status(True))
            self.setFixedHeight(460)
            self.effect.widget.setGeometry(self.rect())
            self.status(False)
            self.refresh.clicked.connect(self.code.refresh)
            self.refresh.clicked.connect(self.restart)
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


class Tooltip(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(116, 86)
        self.trigger = Action('稍后再看')
        self.trigger.setParent(self)
        self.trigger.setFixedWidth(76)
        self.trigger.setProperty('outerFocus', True)
        self.trigger.move(20, 46)
        self.tip = Surface(67, 26, 6, 'black' if theme.is_light() else 'white', False, self)
        self.tip.move(24, 14)
        label(self.tip, '稍后再看', (0, 0, 67, 26), 13, 'white' if theme.is_light() else 'black',
              QFont.Medium, Qt.AlignCenter)
        self.effect = Reveal(self.tip, 300, 1, curve='ease')
        self.effect.animation.valueChanged.connect(lambda _: self.update())
        self.trigger.installEventFilter(self)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if not self.tip.isHidden():
                p.setOpacity(self.effect.animation.currentValue())
                popover_shadow(p, QRectF(self.tip.geometry()), 6)
                p.setOpacity(1.)
            if self.trigger.hasFocus() and not self.trigger.underMouse():
                p.setPen(QPen(QColor(0, 161, 214, 102), 2))
                p.drawRoundedRect(QRectF(self.trigger.geometry()).adjusted(-3, -3, 3, 3), 11, 11)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Enter:
            self.effect.show_panel(True)
        elif event.type() == QEvent.Leave:
            self.effect.show_panel(False)
        if event.type() in (QEvent.FocusIn, QEvent.FocusOut, QEvent.Leave, QEvent.Enter):
            self.update()
        return False


class Toast(Overlay):
    def __init__(self):
        panel = Surface(360, 72)
        super().__init__('添加至稍后再看', panel, duration=300, delay=0, scale=.98, dx=18, dy=-4)
        Surface(18, 18, 9, '#3abff8', False, panel).move(13, 14)
        label(panel, 'i', (13, 14, 18, 18), 12, '#222427', QFont.Bold, Qt.AlignCenter)
        label(panel, '已添加至稍后再看', (39, 13, 278, 22), weight=QFont.Medium)
        self.undo = Item(panel, '撤销', (39, 41, 32, 18), size=13, weight=QFont.DemiBold, inset=0, ms=0)
        self.undo.ink = BLUE
        self.undo.clicked.connect(self.close_panel)
        close = Tool('close', '关闭')
        close.setParent(panel)
        close.setFixedSize(24, 24)
        close.move(325, 11)
        close.clicked.connect(self.close_panel)
        self.progress = Surface(358, 2, 0, '#3abff8', False, panel)
        self.progress.move(1, 69)
        self.expiry = tween(self, 4000, lambda t: self.progress.setFixedWidth(round(358*(1-t))), 'linear')
        self.expiry.setDuration(4000)
        self.expiry.finished.connect(self.close_panel)
        panel.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Enter and self.expiry.state() == self.expiry.State.Running:
            self.expiry.pause()
        elif event.type() == QEvent.Leave and self.expiry.state() == self.expiry.State.Paused:
            self.expiry.resume()
        return False

    def open_panel(self):
        self.effect.dx, self.effect.dy = 18, -4
        self.effect.animation.setEasingCurve(timing('press'))
        self.effect.animation.setDuration(300 if motion.enabled() else 0)
        super().open_panel()
        self.expiry.start()

    def close_panel(self):
        self.expiry.stop()
        self.effect.dx, self.effect.dy = 12, 0
        self.effect.animation.setEasingCurve(timing('standard'))
        self.effect.animation.setDuration(200 if motion.enabled() else 0)
        super().close_panel()



class ContextMenu(Overlay):
    def __init__(self):
        panel = Surface(220, 120, 16)
        super().__init__('更多操作', panel, duration=150, scale=.95)
        self.entries = []
        self.index = 0
        self.selected = None
        for i, name in enumerate(('稍后再看', '添加收藏', '不感兴趣')):
            row = Item(panel, name, (5, 5+round(i*37.75), 210, 34), size=13, ms=0,
                       symbol='tabler:x' if i == 2 else '', inset=6 if i == 2 else 32, weight=QFont.Medium)
            row.icon_size, row.icon_gap = 16, 26
            row.highlight = QColor(131, 131, 145, 77 if theme.is_light() else 51)
            if i == 2:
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
            entry.setProperty('focusRing', focus and j == self.index)
            entry.update()
        if focus:
            self.entries[self.index].setFocus(Qt.TabFocusReason)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Enter:
            self.highlight(self.entries.index(obj), False)
        elif event.type() == QEvent.FocusIn and obj in self.entries and obj != self.entries[self.index]:
            self.highlight(self.entries.index(obj), False)
        return False

    def settled(self):
        # With no caller in the gallery the menu can be reopened on the empty canvas.
        self.trigger.hide()

    def close_panel(self):
        # The original menu is unmounted as soon as its owner receives close.
        super().close_panel()
        self.effect.animation.setCurrentTime(self.effect.animation.duration())

    def mousePressEvent(self, event):
        if self.effect.open:
            self.close_panel()
        else:
            self.open_panel()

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
