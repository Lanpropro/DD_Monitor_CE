"""Local BewlyCat comment and rich-text composer samples."""
import re

from PySide6.QtCore import QEvent, QRectF, Qt, QSignalBlocker
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QFrame, QLabel, QTextEdit, QWidget

from ddm import theme
from .bewly_buttons import Attachment, Tool, glass
from .bewly_inputs import fill
from .bewly_media import landscape
from .bewly_motion import (Action, BLUE, Reveal, blend, foreground, move, secondary,
                           tertiary, tween, ui_font)


class Publish(Action):
    def __init__(self, parent):
        super().__init__('发布', True)
        self.setParent(parent)
        self.move(426, 3)
        self.setFixedSize(40, 28)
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


class Forward(Action):
    def __init__(self, parent):
        super().__init__('同时转发到我的动态', kind='forward')
        self.setParent(parent)
        self.setCheckable(True)
        self.setFixedSize(166, 26)
        self.move(104, 4)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            hot, on = self.hover.currentValue(), self.choice.currentValue()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(131, 131, 145, round(32*hot)))
            p.drawRoundedRect(self.rect(), 13, 13)
            p.setBrush(blend(fill(2), BLUE, on))
            p.drawRoundedRect(QRectF(9, 5, 30, 16), 8, 8)
            p.setBrush(Qt.white)
            p.drawEllipse(QRectF(11+14*on, 7, 12, 12))
            p.setPen(blend(secondary(), BLUE, on))
            p.setFont(ui_font(12, QFont.DemiBold))
            p.drawText(self.rect().adjusted(46, 0, 0, 0), Qt.AlignVCenter, self.text())


class EditorOption(Action):
    def __init__(self, parent, title, kind, i):
        super().__init__(title, kind=kind)
        self.setParent(parent)
        self.setFocusPolicy(Qt.NoFocus)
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
            p.setBrush(bg)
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
                inset = 40 if self.kind == '提及' else 8
                p.drawText(self.rect().adjusted(inset, 0, -8, 0), Qt.AlignVCenter, self.text())


class Composer(QWidget):
    choices = {'表情': ('[微笑]', '[点赞]', '[鼓掌]', '[大笑]', '[思考]', '[惊喜]', '[爱心]', '[加油]', '[抱拳]'),
               '提及': ('云间漫游', '林间小川', '晴空摄影', '云朵插画'),
               '话题': ('日落', '摄影', '旅行')}

    def __init__(self, comment, *, attached=False):
        super().__init__()
        self.comment = comment
        self.pictures = []
        self.viewer = None
        self.setFixedSize(494 if comment else 464, 114 if comment else 130)
        self.area = QTextEdit(self)
        self.area.setAcceptRichText(False)
        self.area.setPlaceholderText('说点什么吧…')
        self.area.setFont(ui_font())
        self.area.setStyleSheet(f'QTextEdit{{background:transparent;border:none;color:{foreground()};'
                                'font-size:15px;padding:0;}}')
        self.area.document().setDocumentMargin(0)
        self.tools = QWidget(self)
        self.tools.setFixedWidth(self.width()-28)
        self.current = ''
        self.buttons = []
        self.focus = tween(self, 150, lambda _: self.update())
        self.expand = tween(self, 200, self.arrange)
        self.focus.setEndValue(0.)
        self.picker = QFrame(self)
        self.picker.setObjectName('editorChoices')
        color = glass()
        border = 102 if theme.is_light() else 31
        self.picker.setStyleSheet(f'QFrame#editorChoices{{background:rgba{color.getRgb()};'
                                  f'border:1px solid rgba(255,255,255,{border});border-radius:12px;}}')
        self.caption = QLabel(self.picker)
        self.caption.setAlignment(Qt.AlignCenter)
        self.effect = Reveal(self.picker, 150, .9, delay=33)
        self.actions = {}
        for i, (icon, title) in enumerate(zip(('mood-smile', 'at', 'hash'), self.choices)):
            b = Tool('tabler:'+icon, title, 'composer')
            b.setParent(self.tools)
            b.setFixedSize(20, 20)
            b.move(i*26, 7)
            b.clicked.connect(lambda _, name=title: self.choose(name))
            self.actions[title] = b
        if comment:
            self.add = Tool('tabler:photo', '添加示例图片', 'composer')
            self.add.setParent(self.tools)
            self.add.setFixedSize(20, 20)
            self.add.move(78, 7)
            self.add.clicked.connect(self.attach)
            self.sync = Forward(self.tools)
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
        self.pictures.append(item)
        item.clicked.connect(lambda: self.preview(item))
        item.remove.clicked.connect(lambda: self.discard(item))
        item.installEventFilter(self)
        item.remove.installEventFilter(self)
        item.show()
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
        h = 48 if self.comment else 64
        visible = round(34*progress)
        self.top = 2+(34-visible)//2
        self.area.setGeometry(14, self.top+12, self.width()-28, h)
        for i, item in enumerate(self.pictures):
            item.setAccessibleName(f'查看第 {i+1} 张图片')
            item.move(14+76*(i % 6), self.top+60+76*(i//6))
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

    def refresh(self):
        focused = self.area.hasFocus() or any(b.hasFocus() for b in self.tools.findChildren(Action))
        for item in self.pictures:
            item.reveal()
            focused |= item.hasFocus() or item.remove.hasFocus()
        if self.focus.endValue() != float(focused):
            move(self.focus, focused)
        if self.comment:
            self.add.setEnabled(len(self.pictures) < 9)
            ready = bool(self.area.toPlainText().strip() or self.pictures)
            if self.post.isEnabled() != ready:
                self.post.setEnabled(ready)
                move(self.post.fade, ready)
            opened = bool(focused or self.current or ready)
            self.arrange(self.expand.currentValue())
            if self.expand.endValue() != float(opened):
                move(self.expand, opened)

    def submit(self):
        if self.comment and self.post.isEnabled():
            for item in self.pictures.copy():
                self.discard(item)
            self.area.clear()
            self.close_picker()
            self.area.clearFocus()

    def fit(self):
        if self.viewer is None:
            # The gallery centres its child. Reserve the tallest popup so the editor stays anchored.
            self.setFixedHeight(self.base_height-9+320)

    def close_picker(self):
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
        self.populate('提及' if match[1] == '@' else '话题', query)

    def populate(self, name, query):
        if self.current != name:
            if self.current:
                move(self.actions[self.current].choice, 0)
            self.current = name
            move(self.actions[name].choice, 1)
        for button in self.buttons:
            button.hide()
            button.deleteLater()
        self.buttons.clear()
        items = [s for s in self.choices[name] if query.casefold() in s.casefold()]
        emoji = name == '表情'
        self.caption.setVisible(emoji or not items)
        if emoji:
            self.caption.setGeometry(9, 9, 42, 32)
            self.caption.setText('常用')
            self.caption.setStyleSheet(f'background:rgba{fill(2).getRgb()};color:{foreground()};'
                                       'font-size:13px;border-radius:8px;')
        elif not items:
            self.caption.setGeometry(9, 9, 302, 58)
            self.caption.setText('暂无结果')
            self.caption.setStyleSheet(f'background:transparent;color:{secondary()};font-size:13px;')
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
        height = 320 if emoji else 14+36*len(items) if items else 76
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
            if key in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() & Qt.ControlModifier:
                self.submit()
                return True
            if self.current and key == Qt.Key_Escape:
                self.close_picker()
                self.area.setFocus()
                return True
            if self.current and self.active >= 0:
                if key in (Qt.Key_Up, Qt.Key_Down):
                    self.select((self.active+(1 if key == Qt.Key_Down else -1)) % len(self.buttons))
                    return True
                if key in (Qt.Key_Return, Qt.Key_Enter):
                    self.buttons[self.active].click()
                    return True
        return False
