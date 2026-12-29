"""Local BewlyCat comment and rich-text composer samples."""
import re

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QSignalBlocker, QVariantAnimation
from PySide6.QtGui import (QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QTextBlockFormat,
                           QTextCharFormat, QTextCursor)
from PySide6.QtWidgets import QFrame, QLabel, QTextEdit, QWidget

from ddm import motion, theme
from .bewly_buttons import Attachment, ButtonOutline, glass, glyph, segment_indicator
from .bewly_icons import draw_loading
from .bewly_inputs import fill
from .bewly_media import frosted, landscape
from .bewly_motion import (Action, BLUE, Reveal, blend, blend_oklab, foreground, move, popover_shadow,
                           secondary, selection_color, tertiary, tween, ui_font)
from .bewly_parts import PreviewScrollBar


class EditorArea(QTextEdit):
    scrollbar = 'QScrollBar:vertical{background:transparent;width:15px;margin:18px 0;}'

    def __init__(self, parent, *, code=False):
        super().__init__(parent)
        self.code = code
        self.setAcceptRichText(False)
        self.setTabChangesFocus(True)
        self.setVerticalScrollBar(PreviewScrollBar(Qt.Vertical))
        if code:
            self.setViewportMargins(0, 0, 0, -1)
        else:
            self.setViewportMargins(0, 2, 0, -2)

    def event(self, event):
        if event.type() not in (QEvent.KeyPress, QEvent.InputMethod):
            return super().event(event)
        bar = self.verticalScrollBar()
        before = bar.value()
        handled = super().event(event)
        # Chromium reveals the text run, not the entire Qt caret. The composer
        # also has a 2px inset above its 20px font box. Leave manual scroll alone.
        caret = self.cursorRect()
        if bar.value() > before and caret.bottom() >= self.viewport().height()-1:
            bar.setValue(bar.value()+(-2 if self.code else 1))
        elif bar.value() < before and not self.code and caret.top() == 0:
            bar.setValue(bar.value()+2)
        return handled


class CodeEditor(QWidget):
    """Plain textarea with a vertical resize handle confined to this preview."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(368, 508)  # 360 × 500 plus the offset focus outline.
        self.area = EditorArea(self, code=True)
        self.setFocusProxy(self.area)
        self.area.setAccessibleName('多行文本编辑')
        self.area.setStyleSheet('QTextEdit{background:transparent;border:none;padding:0;'
                                'font-family:"Consolas","NSimSun",monospace;font-size:15px;'
                                f'color:{foreground()};selection-color:{foreground()};'
                                f'selection-background-color:rgba{selection_color().getRgb()};}}'
                                'QTextEdit:!focus{selection-background-color:transparent;}' + self.area.scrollbar)
        font = QFont(['Consolas', 'NSimSun', 'monospace'])
        font.setPixelSize(15)
        font.setHintingPreference(QFont.PreferFullHinting)
        self.area.setFont(font)
        self.area.document().setDocumentMargin(7.5)
        line = QTextBlockFormat()
        line.setLineHeight(21, QTextBlockFormat.FixedHeight.value)
        self.area.textCursor().setBlockFormat(line)
        self.area.insertPlainText('示例文本')
        self.grip = QWidget(self)
        self.grip.setFixedSize(14, 14)
        self.grip.setCursor(Qt.SizeVerCursor)
        self.area.installEventFilter(self)
        self.grip.installEventFilter(self)
        self.drag = None

    def resizeEvent(self, event):
        self.area.setGeometry(self.rect().adjusted(5, 5, -5, -5))
        self.grip.move(self.width()-18, self.height()-18)

    def eventFilter(self, obj, event):
        if obj is self.area and event.type() in (QEvent.FocusIn, QEvent.FocusOut):
            self.update()
        elif obj is self.grip:
            if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                self.drag = self.height()-event.globalPosition().y()
                return True
            if event.type() == QEvent.MouseMove and self.drag is not None:
                # Two borders and 2 × 7.5 px padding are the minimum text box.
                self.setFixedHeight(max(17+8, round(self.drag+event.globalPosition().y())))
                return True
            if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
                self.drag = None
                return True
        return super().eventFilter(obj, event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            area = QRectF(self.rect()).adjusted(4, 4, -4, -4)
            if self.area.hasFocus():
                p.setPen(QPen(QColor(0, 161, 214, 102), 2))
                p.drawRoundedRect(area.adjusted(-3, -3, 3, 3), 7, 7)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(131, 131, 145, 38 if theme.is_light() else 25))
            p.drawRoundedRect(area, 4, 4)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(131, 131, 145, 46 if theme.is_light() else 41)))
            p.drawRoundedRect(area.adjusted(.5, .5, -.5, -.5), 3.5, 3.5)
            p.translate(area.bottomRight())
            for offset, color in ((-1, '#4f4f4f' if theme.is_light() else '#171717'),
                                  (0, '#ffffff' if theme.is_light() else '#b6b6b6')):
                p.setPen(QPen(QColor(color)))
                for d in (4, 8):
                    p.drawLine(-d+offset, -2+offset, -2+offset, -d+offset)


class Publish(Action):
    def __init__(self, parent):
        super().__init__('发布', True)
        self.setParent(parent)
        self.move(426, 3)
        self.setFixedSize(40, 28)
        ButtonOutline(self, 8)
        self.fade = tween(self, 150, lambda _: self.update())
        self.fade.setEndValue(0.)
        self.setEnabled(False)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setOpacity(.5+.5*self.fade.currentValue())
            p.translate(20, 14)
            scale = 1-.05*self.press.currentValue()
            p.scale(scale, scale)
            p.translate(-20, -14)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(BLUE))
            p.drawRoundedRect(self.rect(), 8, 8)
            p.setPen(Qt.white)
            p.setFont(ui_font(12, QFont.DemiBold))
            p.drawText(self.rect(), Qt.AlignCenter, self.text())


def repost_track(progress):
    if theme.is_light():
        return blend('#e3e5e7', BLUE, progress)
    # --bew-switch-bg and the Oklab coordinates of #00a1d6.
    return blend_oklab((.419682, -.00131126, -.00814272), (.66474226, -.08446268, -.10369188), progress)


class EditorTool(Action):
    """The editor's static segment group has separate focus, selection and switch states."""
    def __init__(self, parent, title, icon=None):
        super().__init__(title, kind='composer' if icon else 'forward', ms=200)
        self.setParent(parent)
        self.setAccessibleName(title)
        self.setFocusPolicy(Qt.TabFocus)
        self.symbol = icon
        self.focus_fill = tween(self, 200, lambda _: self.update())
        self.focus_fill.setEndValue(0.)
        if icon:
            self.setFixedSize(20, 20)
        else:
            self.setCheckable(True)
            self.setFixedSize(166, 26)
            if self.choice.duration():
                self.choice.setDuration(150)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        move(self.focus_fill, event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason))

    def focusOutEvent(self, event):
        move(self.focus_fill, 0)
        super().focusOutEvent(event)

    def mousePressEvent(self, event):
        move(self.focus_fill, 0)
        super().mousePressEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            hot, on = self.hover.currentValue(), self.choice.currentValue()
            if not self.isEnabled():
                hot = 0
            active = max(self.focus_fill.currentValue(), on if self.symbol else 0)
            p.setPen(Qt.NoPen)
            bg = fill()
            bg.setAlpha(round(bg.alpha()*hot*(1-active)))
            p.setBrush(bg)
            rect = QRectF(self.rect())
            p.drawRoundedRect(rect, 13, 13)
            if active:
                p.setOpacity(active)
                segment_indicator(p, rect)
                p.setOpacity(1.)
            ink = blend(blend(secondary(), foreground(), hot), BLUE, active)
            if self.symbol:
                if not self.isEnabled():
                    ink = tertiary()
                    p.setOpacity(.45)
                # UnoCSS renders the icon at 1.2 em inside a 20px button.
                glyph(p, self.symbol, rect.center()-QPointF(.5, 1), 19.2, ink)
                return
            p.setBrush(repost_track(on))
            p.drawRoundedRect(QRectF(12, 5, 28, 16), 8, 8)
            p.setBrush(Qt.white)
            p.drawEllipse(QRectF(14+12*on, 7, 12, 12))
            p.setPen(ink)
            p.setFont(ui_font(12, QFont.DemiBold))
            p.drawText(self.rect().adjusted(46, 0, 0, 0), Qt.AlignVCenter, self.text())


class LookupHint(QWidget):
    def __init__(self, parent, pending):
        super().__init__(parent)
        self.setGeometry(9, 9, 287, 58)
        self.setAccessibleName('加载中...')
        self.pending = pending
        if motion.enabled():
            pending.valueChanged.connect(lambda _: self.update())
        self.hide()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            ink = QColor(tertiary())
            draw_loading(p, QPointF(143.5, 18), 12, ink, self.pending.currentTime() if motion.enabled() else 720)
            p.setPen(ink)
            p.setFont(ui_font(12))
            p.drawText(QRectF(0, 28, 287, 18), Qt.AlignCenter, self.accessibleName())


class EditorOption(Action):
    def __init__(self, parent, title, kind, i):
        super().__init__(title, kind=kind)
        self.setParent(parent)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedHeight(32)
        self.press.setEasingCurve(self.hover.easingCurve())
        if kind == '表情':
            self.setGeometry(9+round(i % 2*145.5), 49+36*(i//2), 142, 32)
        else:
            self.setGeometry(9, 9+36*i, 287, 32)
        if kind == '提及':
            self.avatar = landscape(90, 90)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            bg = fill(2)
            bg.setAlpha(round(bg.alpha()*max(self.hover.currentValue(), self.choice.currentValue())))
            p.setBrush(blend(bg, fill(3), self.press.currentValue()))
            p.drawRoundedRect(self.rect(), 8, 8)
            if self.kind == '提及':
                p.save()
                path = QPainterPath()
                path.addEllipse(QRectF(8, 4, 24, 24))
                p.setClipPath(path)
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawPixmap(QRectF(8, 4, 24, 24), self.avatar, QRectF(self.avatar.rect()))
                p.restore()
            p.setPen(QColor(foreground()))
            p.setFont(ui_font(13))
            if self.kind == '表情':
                p.drawText(self.rect(), Qt.AlignCenter, self.text())
            else:
                inset = 36 if self.kind == '提及' else 8
                p.drawText(self.rect().adjusted(inset, 0, -8, 0), Qt.AlignVCenter, self.text())


class Composer(QWidget):
    picker_shadow = 16
    choices = {'表情': ('[微笑]', '[点赞]', '[鼓掌]', '[大笑]', '[思考]', '[惊喜]', '[爱心]', '[加油]', '[抱拳]'),
               '提及': ('云间漫游', '林间小川', '晴空摄影', '云朵插画'),
               '话题': ('日落', '摄影', '旅行')}

    def __init__(self, comment, *, attached=False, repost=False):
        super().__init__()
        self.comment = comment
        self.repost = repost
        self.limit = 1000 if comment or repost else 500
        self.input_height = 48 if comment else 64
        self.pictures = []
        self.viewer = None
        self.setFixedSize(494 if comment else 464, 114 if comment else 130)
        self.area = EditorArea(self)
        # Keep toolbar clicks in the editor without inserting the toolbar in the Tab chain.
        self.setFocusPolicy(Qt.ClickFocus)
        self.setFocusProxy(self.area)
        self.area.setPlaceholderText('说点什么吧…')
        self.area.setFont(ui_font())
        self.area.setStyleSheet(f'QTextEdit{{background:transparent;border:none;color:{foreground()};'
                                f'selection-color:{foreground()};selection-background-color:transparent;'
                                f'placeholder-text-color:rgba{QColor(tertiary()).getRgb()};'
                                'font-size:15px;padding:0;}' + self.area.scrollbar)
        self.area.document().setDocumentMargin(0)
        self.line = QTextBlockFormat()
        # Split the 24px line box around the 20px Qt font box instead of bottom-aligning it.
        self.line.setLineHeight(4, QTextBlockFormat.LineDistanceHeight.value)
        self.area.textCursor().setBlockFormat(self.line)
        self.area.selectionChanged.connect(self.update)
        self.area.verticalScrollBar().valueChanged.connect(self.update)
        self.tools = QWidget(self)
        self.tools.setFixedWidth(self.width()-28)
        self.current = ''
        self.buttons = []
        self.focus = tween(self, 150, lambda _: self.update())
        self.expand = tween(self, 200, self.arrange)
        self.focus.setEndValue(0.)
        self.picker = QFrame(self)
        self.picker.setObjectName('editorChoices')
        # Only the horizontal focus line crosses behind the popup. Blur its
        # profile once, with room on both sides of the 2px stroke.
        strip = QPixmap(1, 108)
        strip.fill(QColor('#f5f6f7' if theme.is_light() else '#222427'))
        with QPainter(strip) as p:
            p.fillRect(0, 53, 1, 2, QColor(0, 161, 214, 102))
        self.backdrop = QBrush(frosted(strip).copy(0, 46, 1, 58))
        color = glass()
        border = 102 if theme.is_light() else 31
        self.picker.setStyleSheet(f'QFrame#editorChoices{{background:rgba{color.getRgb()};'
                                  f'border:1px solid rgba(255,255,255,{border});border-radius:12px;}}')
        self.caption = QLabel(self.picker)
        self.caption.setAlignment(Qt.AlignCenter)
        # The original waits for 250ms of quiet input, also with reduced motion.
        self.query = ''
        self.pending = QVariantAnimation(self)
        self.pending.setDuration(250)
        self.pending.setStartValue(0)
        self.pending.setEndValue(250)
        self.pending.finished.connect(lambda: self.populate(self.current, self.query))
        self.loading = LookupHint(self.picker, self.pending)
        self.effect = Reveal(self.picker, 150, .9, origin=(0., 0.), delay=33)
        self.effect.animation.valueChanged.connect(lambda _: self.update())
        self.counter = QLabel(self.tools)
        self.counter.setGeometry(282 if comment else 84, 0, 46, 34)
        self.counter.setAccessibleName('剩余字数')
        self.counter.hide()
        self.actions = {}
        for i, (icon, title) in enumerate(zip(('mood-smile', 'at', 'hash'), self.choices)):
            b = EditorTool(self.tools, title, 'tabler:'+icon)
            b.move(i*26, 7)
            b.clicked.connect(lambda _, name=title: self.choose(name))
            self.actions[title] = b
        if comment:
            self.add = EditorTool(self.tools, '添加示例图片', 'tabler:photo')
            self.add.move(78, 7)
            self.add.clicked.connect(self.attach)
            self.sync = EditorTool(self.tools, '同时转发到我的动态')
            self.sync.move(104, 4)
            label = QLabel('Ctrl / ⌘ + Enter', self.tools)
            label.setStyleSheet(f'color:{tertiary()};font-size:12px;background:transparent;')
            label.setGeometry(330, 0, 96, 34)
            self.post = Publish(self.tools)
            self.post.clicked.connect(self.submit)
        self.area.textChanged.connect(self.refresh)
        self.area.textChanged.connect(self.complete)
        for widget in [self.area, *self.tools.findChildren(Action)]:
            widget.installEventFilter(self)
        # Zero-duration animations can call arrange as soon as the end value changes.
        self.expand.setEndValue(0.)
        if attached:
            self.expand.setStartValue(1.)
            self.expand.setEndValue(1.)
            self.attach()
        else:
            self.arrange(0 if comment else 1)

    def attach(self):
        item = Attachment(self)
        QWidget.setTabOrder(self.pictures[-1].remove if self.pictures else self.area, item)
        QWidget.setTabOrder(item, item.remove)
        self.pictures.append(item)
        item.clicked.connect(lambda: self.preview(item))
        item.remove.clicked.connect(lambda: self.discard(item))
        item.installEventFilter(self)
        item.remove.installEventFilter(self)
        item.show()
        if self.isVisible():
            self.area.setFocus()
        self.refresh()

    def discard(self, item):
        self.pictures.remove(item)
        item.remove.clearFocus()
        item.hide()
        item.deleteLater()
        self.refresh()

    def preview(self, item):
        from .bewly_viewer import Viewer
        self.setFixedSize(710, 466)
        self.viewer = Viewer(self, [p.image for p in self.pictures])
        self.viewer.closed.connect(self.restore)
        self.viewer.show_image(self.pictures.index(item))

    def restore(self):
        item = self.pictures[self.viewer.page]
        self.viewer.deleteLater()
        self.viewer = None
        self.setFixedWidth(494)
        self.fit()
        item.setFocus()

    def arrange(self, progress):
        h = self.input_height
        visible = round(34*progress)
        self.top = 2+(34-visible)//2
        self.area.setGeometry(14, self.top+12+int(self.repost), self.width()-28, h)
        for i, item in enumerate(self.pictures):
            item.setAccessibleName(f'查看第 {i+1} 张图片')
            item.move(14+76*(i % 6), self.top+h+9+76*(i//6))
        extra = 76*((len(self.pictures)+5)//6)
        self.tools.setGeometry(14, self.top+20+h+extra, self.width()-28, visible)
        self.base_height = h+66+extra
        self.picker.move(self.picker.x(), self.base_height-9)
        self.fit()
        self.tools.setVisible(visible > 0)
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            t = self.focus.currentValue()
            bg = fill()
            bg.setAlpha(round(bg.alpha()*(1-t)))
            p.setPen(QPen(QColor(0, 161, 214, round(102*t)), 2))
            p.setBrush(bg)
            height = self.tools.y()+self.tools.height()+8-self.top
            p.drawRoundedRect(QRectF(1, self.top-1, self.width()-2, height+2), 9, 9)
            if self.area.textCursor().hasSelection():
                p.save()
                self.paint_selection(p)
                p.restore()
            if not self.picker.isHidden():
                p.translate(self.picker.pos())
                self.effect.transform(p)
                popover_shadow(p, QRectF(self.picker.rect()), 12)
                p.setPen(Qt.NoPen)
                p.setBrush(self.backdrop)
                p.drawRoundedRect(QRectF(0, 0, self.picker.width(), 58), 12, 12)

    def paint_selection(self, p):
        # The browser fills the complete 24px line, including 2px above and below
        # the Qt font box. Use Qt's own layout for wrapping and UTF-16 offsets.
        area = self.area
        cursor = area.textCursor()
        first, last = cursor.selectionStart(), cursor.selectionEnd()
        block = area.document().findBlock(first)
        p.setClipRect(area.geometry())
        p.translate(area.x(), area.y()-area.verticalScrollBar().value())
        color = selection_color()
        while block.isValid() and block.position() < last:
            layout = block.layout()
            for i in range(layout.lineCount()):
                line = layout.lineAt(i)
                start = max(first-block.position(), line.textStart())
                end = min(last-block.position(), line.textStart()+line.textLength())
                newline = end == block.length()-1 and last > block.position()+end
                if start < end or (start == end and newline):
                    left, right = line.cursorToX(start)[0], line.cursorToX(end)[0]
                    if newline:
                        right += area.fontMetrics().horizontalAdvance(' ')
                    p.fillRect(QRectF(left, layout.position().y()+line.y(), right-left, 24).normalized(), color)
            block = block.next()

    def refresh(self):
        # QTextDocument includes a final paragraph separator. Both it and JS count UTF-16 units.
        doc = self.area.document()
        if doc.isEmpty() and self.area.textCursor().blockFormat().lineHeight() != self.line.lineHeight():
            with QSignalBlocker(self.area):
                self.area.textCursor().setBlockFormat(self.line)
        remaining = self.limit-(doc.characterCount()-1)
        self.counter.setVisible(remaining <= 100)
        if remaining <= 100:
            color = '#e5484d' if remaining < 0 else tertiary()
            self.counter.setStyleSheet(f'color:{color};font-size:12px;background:transparent;')
            self.counter.setText(str(remaining))
        height = round(doc.size().height())
        self.input_height = max(48 if self.comment else 64, min(240, height))
        focused = self.area.hasFocus() or any(b.hasFocus() for b in self.tools.findChildren(Action))
        for item in self.pictures:
            item.reveal()
            focused |= item.hasFocus() or item.remove.hasFocus()
        if self.focus.endValue() != float(focused):
            move(self.focus, focused)
        if self.comment:
            self.add.setEnabled(len(self.pictures) < 9)
            draft = bool(self.area.toPlainText().strip() or self.pictures)
            ready = draft and remaining >= 0
            if self.post.isEnabled() != ready:
                self.post.setEnabled(ready)
                move(self.post.fade, ready)
            opened = bool(focused or self.current or draft)
            self.arrange(self.expand.currentValue())
            if self.expand.endValue() != float(opened):
                move(self.expand, opened)
        elif self.input_height != self.area.height():
            self.arrange(1.)

    def submit(self):
        if self.comment and self.post.isEnabled():
            for item in self.pictures.copy():
                self.discard(item)
            self.area.clear()
            self.sync.setChecked(False)
            self.close_picker()
            self.area.clearFocus()

    def fit(self):
        if self.viewer is None and not self.repost:
            # The gallery centres its child. Reserve the tallest popup so the editor stays anchored.
            self.setFixedHeight(self.base_height-9+320+self.picker_shadow)

    def close_picker(self):
        self.pending.stop()
        if self.current:
            move(self.actions[self.current].choice, 0)
        self.current = ''
        self.effect.show_panel(False)
        self.refresh()

    def select(self, index):
        self.active = index
        for i, button in enumerate(self.buttons):
            if button.choice.endValue() != float(i == index):
                move(button.choice, i == index)

    def insert(self, value):
        self.area.setFocus()
        if self.current == '表情':
            self.area.insertPlainText(value)
            return
        cursor = self.area.textCursor()
        if not self.current or cursor.position() < self.start:
            return
        cursor.setPosition(self.start, QTextCursor.KeepAnchor)
        name = '@'+value if self.current == '提及' else '#'+value+'#'
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(BLUE))
        with QSignalBlocker(self.area):
            cursor.beginEditBlock()
            cursor.insertText(name, fmt)
            cursor.insertText(' ', QTextCharFormat())
            cursor.endEditBlock()
            self.area.setTextCursor(cursor)
        self.close_picker()

    def choose(self, name):
        if self.current == name:
            self.close_picker()
            return
        self.area.setFocus()
        if self.current:
            self.close_picker()
        if name == '表情':
            self.populate(name, '')
            return
        cursor = self.area.textCursor()
        before = self.area.document().characterAt(cursor.selectionStart()-1) if cursor.selectionStart() else ''
        after = self.area.document().characterAt(cursor.selectionEnd())
        left = ' ' if before and not before.isspace() else ''
        right = ' ' if after and not after.isspace() else ''
        with QSignalBlocker(self.area):
            cursor.insertText(left+('@' if name == '提及' else '#')+right)
            if right:
                cursor.movePosition(QTextCursor.Left)
            self.area.setTextCursor(cursor)
        self.refresh()
        self.complete()

    def complete(self):
        if self.current == '表情':
            return
        cursor = self.area.textCursor()
        cursor.movePosition(QTextCursor.StartOfBlock, QTextCursor.KeepAnchor)
        match = re.search(r'(?:^|\s)([@#])([^\s@#]*)$', cursor.selectedText())
        if not match:
            if self.current:
                self.close_picker()
            return
        query = match[2]
        self.start = self.area.textCursor().position()-1-len(query.encode('utf-16-le'))//2
        name = '提及' if match[1] == '@' else '话题'
        if name != self.current or query != self.query:
            self.populate(name, query, waiting=True)

    def populate(self, name, query, *, waiting=False):
        self.pending.stop()
        self.query = query
        if self.current != name:
            if self.current:
                move(self.actions[self.current].choice, 0)
            self.current = name
            move(self.actions[name].choice, 1)
        for button in self.buttons:
            button.hide()
            button.deleteLater()
        self.buttons.clear()
        items = [] if waiting else [s for s in self.choices[name] if query.casefold() in s.casefold()]
        emoji = name == '表情'
        self.loading.setVisible(waiting)
        self.caption.setVisible(not waiting and (emoji or not items))
        if waiting:
            self.pending.start()
        elif emoji:
            self.caption.setGeometry(9, 9, 42, 32)
            self.caption.setText('常用')
            self.caption.setStyleSheet(f'background:rgba{fill(2).getRgb()};color:{foreground()};'
                                       'font-size:13px;border-radius:8px;')
        elif not items:
            self.caption.setGeometry(9, 9, 287, 40)
            self.caption.setText('暂无结果')
            self.caption.setStyleSheet(f'background:transparent;color:{tertiary()};font-size:12px;')
        for i, value in enumerate(items):
            b = EditorOption(self.picker, value, name, i)
            b.clicked.connect(lambda _, text=value: self.insert(text))
            b.installEventFilter(self)
            b.show()
            self.buttons.append(b)
        self.active = -1 if emoji or not items else 0
        for i, button in enumerate(self.buttons):
            selected = float(i == self.active)
            button.choice.setStartValue(selected)
            button.choice.setEndValue(selected)
        height = 320 if emoji else 14+36*len(items)
        if not items:
            height = 76 if waiting else 58
        self.picker.setGeometry(14+self.actions[name].x(), self.base_height-9, 320, height)
        self.picker.raise_()
        self.effect.show_panel(True)
        self.refresh()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Enter and obj in self.buttons and self.current in ('提及', '话题'):
            self.select(self.buttons.index(obj))
        if event.type() in (QEvent.FocusIn, QEvent.FocusOut):
            if event.type() == QEvent.FocusOut and obj is self.area and self.current:
                self.close_picker()
            self.refresh()
        if event.type() == QEvent.KeyPress:
            key = event.key()
            if key in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() & (Qt.ControlModifier | Qt.MetaModifier):
                self.submit()
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter) and obj is not self.area:
                obj.click()
                return True
            if self.current and key == Qt.Key_Escape:
                self.close_picker()
                self.area.setFocus()
                return True
            if self.current and self.active >= 0 and not event.modifiers():
                if key in (Qt.Key_Up, Qt.Key_Down):
                    self.select((self.active+(1 if key == Qt.Key_Down else -1)) % len(self.buttons))
                    return True
                if key in (Qt.Key_Return, Qt.Key_Enter):
                    self.buttons[self.active].click()
                    return True
        return False
