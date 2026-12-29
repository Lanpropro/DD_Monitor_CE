"""Isolated interactive BewlyCat studies. All changes live inside the sample."""
from pathlib import Path
from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap, QKeySequence
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout,
                               QLabel, QProgressBar,
                               QVBoxLayout, QWidget)
from .bewly_buttons import (ButtonOutline, Categories, Cover, FilterButton, FolderOption, SelectButton,
                            Swatches, Tool, glass)
from .bewly_inputs import fill, muted
from .bewly_motion import (Action, BLUE, Reveal, foreground, secondary, surface,
                           timing, ui_font, popover_shadow)
from .bewly_surfaces import Amount, Input, ShadowCurve, Shortcut, Slider, Switch
from .index import AUDIT


def text(value, color=None, size=14):
    label = QLabel(value)
    label.setFont(ui_font(size))
    label.setTextFormat(Qt.PlainText)
    label.setStyleSheet(f'color:{color or foreground()};font-size:{size}px;background:transparent;')
    return label


def note(value):
    return text(value, muted(), 12)


def stack(*items, horizontal=False):
    panel = QWidget()
    layout = QHBoxLayout(panel) if horizontal else QVBoxLayout(panel)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(9)
    for item in items:
        layout.addWidget(item)
    return panel


def row(*items):
    return stack(*items, horizontal=True)


def action(title, fn, primary=False, kind='button'):
    b = Action(title, primary, kind=kind)
    b.clicked.connect(lambda: fn())
    return b


def progress(value):
    bar = QProgressBar()
    bar.setFixedSize(235, 6)
    bar.setRange(0, 100)
    bar.setTextVisible(False)
    bar.setValue(value)
    bar.setStyleSheet('QProgressBar{background:rgba(128,128,145,40);border:0;border-radius:3px;}'
                      'QProgressBar::chunk{background:#00aeec;border-radius:3px;}')
    return bar


def card(widget):
    frame = QFrame()
    frame.setObjectName('bewlyCard')
    frame.setStyleSheet(f'QFrame#bewlyCard{{background:{surface()};border:1px solid rgba(131,131,145,36);'
                        'border-radius:12px;}')
    body = QVBoxLayout(frame)
    body.setContentsMargins(16, 16, 16, 16)
    body.addWidget(widget)
    return frame


class Popup(QWidget):
    """Keep both trigger and surface inside the gallery, including their close animation."""
    def __init__(self, n, title, body, *, opened=True):
        super().__init__()
        self.trigger = SelectButton(title) if n == 15 else FilterButton(self, title, body.findChild(Switch))
        self.panel = card(body)
        self.panel.setParent(self)
        self.trigger.setParent(self)
        if n == 15:
            self.panel.layout().setContentsMargins(8, 8, 8, 8)
            self.panel.setFixedSize(180, 132)
        else:
            self.panel.setFixedSize(320, 110)
        self.panel.setStyleSheet(f'QFrame#bewlyCard{{background:{glass().name(QColor.HexArgb)};'
                                 'border:1px solid rgba(255,255,255,31);border-radius:12px;}')
        self.panel.adjustSize()
        w, h = self.panel.width(), self.panel.height()
        width = max(w, self.trigger.sizeHint().width()+18)
        self.setFixedSize(width+(16 if n == 15 else 24), h+80)
        self.panel.move((self.width()-w)//2, 48 if n in (5, 52) else 52)
        if n == 15:
            self.trigger.move((self.width()-184)//2, 6)
        else:
            self.trigger.move(self.width()-38, 10)
        self.trigger.setChecked(opened)
        if n == 15:
            self.effect = Reveal(self.panel, 300, .96, -7.5, curve='ease', origin=(.5, 0), delay=33)
        else:
            QWidget.setTabOrder(self.trigger, self.trigger.filter_switch)
            self.effect = Reveal(self.panel, 150, .9, origin=(1, 0), delay=17)
        self.effect.smooth = True
        self.effect.animation.valueChanged.connect(lambda _: self.update())
        self.trigger.clicked.connect(self.flip)
        self.start_open = opened
        self.setFocusPolicy(Qt.ClickFocus)

    def paintEvent(self, event):
        if isinstance(self.trigger, FilterButton):
            with QPainter(self) as p:
                self.trigger.paint_surface(p)
        if self.effect.animation.currentValue() > 0:
            with QPainter(self) as p:
                p.setRenderHint(QPainter.Antialiasing)
                p.translate(self.panel.pos())
                self.effect.transform(p)
                popover_shadow(p, QRectF(self.panel.rect()), 12)

    def showEvent(self, event):
        if self.start_open:
            self.start_open = False
            self.open_panel()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close_panel()
            self.trigger.setFocus(Qt.TabFocusReason)
            if isinstance(self.trigger, FilterButton):
                # Clicking the trigger can leave it focused without another FocusIn.
                self.trigger.show_focus(True)
        else:
            super().keyPressEvent(event)

    def set_open(self, opened):
        if self.effect.open == opened:
            return
        self.trigger.setChecked(opened)
        animation = self.effect.animation
        if isinstance(self.trigger, FilterButton) and animation.duration():
            # The panel scales from its top right after one enter or two leave frames.
            delay = 17 if opened else 33
            value = animation.currentValue()
            animation.stop()
            animation.setStartValue(value)
            animation.setEndValue(value)
            animation.setDuration(150+delay)
            animation.setEasingCurve(timing('standard', delay/animation.duration()))
        self.effect.show_panel(opened)
        if opened:
            QApplication.instance().installEventFilter(self)
        else:
            QApplication.instance().removeEventFilter(self)

    def open_panel(self):
        self.set_open(True)

    def eventFilter(self, obj, event):
        outside_click = event.type() == QEvent.MouseButtonPress and obj != self.trigger
        outside_scroll = event.type() == QEvent.Wheel and self.trigger.kind == 'select'
        if (outside_click or outside_scroll) and isinstance(obj, QWidget):
            if obj.window() == self.window() and obj != self.panel and not self.panel.isAncestorOf(obj):
                self.close_panel()
        return False

    def hideEvent(self, event):
        self.close_panel()
        super().hideEvent(event)

    def close_panel(self):
        self.set_open(False)

    def flip(self):
        if self.effect.open:
            self.close_panel()
        else:
            self.open_panel()


def compact_board(board):
    # Leave space for a full hex value and three digits per channel at fractional DPI.
    for spin in board.channels:
        spin.setFixedWidth(46)
        spin.setStyleSheet('QSpinBox {padding: 0 1px;} QLineEdit {padding: 0; border: none; background: transparent;}')
    board.hex_edit.setStyleSheet('padding: 0 2px;')


def palette(single):
    from ddm.ui.color_dialog import ColorBoard

    colors = Swatches(single)
    board = ColorBoard(QColor(BLUE), compact=True)
    compact_board(board)
    board.setFixedWidth(320)
    effect = Reveal(board, 150, .96, -4, origin=(1, 0))
    panel = stack(colors, board)
    panel.setFixedSize(344, board.sizeHint().height()+90)
    panel.layout().setAlignment(colors, Qt.AlignRight | Qt.AlignTop)
    panel.layout().addStretch()

    def show_board():
        if not effect.open:
            board.setCurrentColor(QColor(colors.custom.color))
        effect.show_panel(not effect.open)

    colors.pickRequested.connect(show_board)
    board.colorChanged.connect(lambda c: colors.set_color(c.name()))
    for b in colors.group.buttons():
        if not b.custom:
            b.clicked.connect(lambda: effect.show_panel(False))
    return panel


def footer():
    share = Tool('reply', '转发', 'footer')
    comment = Tool('comment', '评论', 'footer')
    like = Tool('like', '点赞', 'footer')
    share.setText('12')
    comment.setText('36')
    like.setText('128')

    def toggle_like(on):
        like.setText('129' if on else '128')
        like.setAccessibleName('取消点赞' if on else '点赞')

    like.toggled.connect(toggle_like)
    bar = row(share, comment, like)
    bar.layout().setSpacing(0)
    bar.layout().setContentsMargins(4, 5, 4, 4)
    bar.setFixedSize(422, 50)
    line = QFrame(bar)
    line.setGeometry(4, 4, 414, 1)
    line.setStyleSheet('background:rgba(131,131,145,16);')
    return bar


def shortcut(default='R'):
    key = Shortcut(QKeySequence(default))
    edit = Tool('mingcute:edit-line', '修改快捷键', 'shortcut')
    reset = Tool('mingcute:refresh-1-line', '恢复默认', 'shortcut')
    enabled = Switch('启用快捷键', checked=True)
    box = row(key, edit, reset, enabled)
    box.layout().setSpacing(0)
    for index, gap in ((1, 4), (3, 3), (5, 8)):
        box.layout().insertSpacing(index, gap)
    box.layout().setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    box.setFixedSize(316, 36)
    box.saved = key.keySequence()

    def record(on):
        # Keep focus in the editor until the cancel click completes.
        keyboard = edit.graphicsEffect().keyboard
        edit.setFocusProxy(key if on else None)
        key.setEnabled(on)
        if on:
            box.saved = key.keySequence()
            key.clear()
            key.setFocus()
            # The focus proxy may already have moved focus before setFocus().
            key.keyboard_focus = keyboard
        else:
            key.setKeySequence(box.saved)
        key.sync_width()
        edit.name = 'mingcute:close-line' if on else 'mingcute:edit-line'
        if not on:
            edit.clearFocus()
        edit.update()
        box.update()

    edit.setCheckable(True)
    edit.toggled.connect(record)
    def reset_key():
        edit.setChecked(False)
        key.setKeySequence(QKeySequence(default))
        enabled.setChecked(True)

    def finish():
        if edit.isChecked() and not key.keySequence().isEmpty():
            box.saved = key.keySequence()
        edit.setChecked(False)

    reset.clicked.connect(reset_key)
    key.editingFinished.connect(finish)
    return box


def inputs(n):
    if n == 1:
        confirm = Action('确定', True)
        confirm.setFixedWidth(50)
        ButtonOutline(confirm, 8)
        frame = row(confirm)
        frame.layout().setContentsMargins(4, 4, 4, 4)
        frame.setFixedSize(58, 42)
        return frame
    if n in (5, 52):
        body = QWidget()
        body.setFixedSize(286, 76)
        title = text('筛选', size=15)
        title.setParent(body)
        title.setStyleSheet(title.styleSheet()+'font-weight:600;')
        title.setGeometry(0, 0, 286, 22)
        label = text('只看未读', size=13)
        label.setParent(body)
        label.setGeometry(0, 34, 286, 18)
        switch = Switch('只看未读')
        switch.setParent(body)
        switch.setFixedWidth(body.width())
        switch.setContentsMargins(0, 6, 0, 6)
        switch.move(0, 46)
        return Popup(n, '筛选', body, opened=n == 52)
    if n == 6:
        return Cover()
    if n == 7:
        refresh = Tool('refresh', '刷新', 'float')
        back = Tool('up', '返回顶部', 'float')
        group = QWidget()
        group.setFixedSize(68, 119)
        for button, y in ((refresh, 12), (back, 59)):
            button.setParent(group)
            button.move(10, y)
        return group
    if n == 42:
        bar = progress(64)
        bar.setFixedWidth(320)
        bar.setStyleSheet('QProgressBar{background:transparent;border:none;}'
                         'QProgressBar::chunk{border-radius:3px;background:#00a1d6;}')
        bar.setCursor(Qt.PointingHandCursor)
        bar.mousePressEvent = lambda e: bar.setValue(round(100*e.position().x()/bar.width()))
        return bar
    if n == 43:
        from .bewly_player import LoadingIcon
        hint = row(LoadingIcon(), text('加载中...', size=15))
        hint.layout().setSpacing(8)
        hint.setFixedHeight(106)
        return hint
    if n == 8:
        return footer()
    if n == 10:
        b = Switch('自动切换', checked=True)
        b.setText(b.accessibleName())
        b.setFixedWidth(121)
        return b
    if n == 11:
        return FolderOption()
    if n in (13, 14):
        return Categories(n == 13)
    if n == 15:
        from .bewly_parts import Item

        names = ('综合排序', '最多播放', '最新发布')

        def change(i):
            popup.trigger.setText(names[i])
            popup.close_panel()

        options = stack()
        options.layout().setSpacing(4)
        for i, title in enumerate(names):
            b = Item(options, title, (0, 0, 163, 36), inset=7)
            b.setFocusPolicy(Qt.NoFocus)
            b.highlight = fill(2)
            b.text_dy = -.5+.25*i
            b.text_font = ui_font()
            b.text_font.setHintingPreference(QFont.PreferVerticalHinting)
            b.hover.setEasingCurve(timing('material'))
            b.clicked.connect(lambda _, index=i: change(index))
            options.layout().addWidget(b)
        popup = Popup(n, names[0], options, opened=False)
        return popup
    if n == 16:
        edit = Input('请输入名称')
        edit.setFixedWidth(284)
        return edit
    if n in (22, 23):
        return palette(n == 22)
    if n == 24:
        def track(label, value):
            slider = Slider(value, compact=True)
            slider.setAccessibleName(label)
            name = text(label, secondary(), 13)
            name.setContentsMargins(0, 1, 0, 0)
            name.setFixedWidth(64)
            number = text(f'{value}%', size=13)
            number.setContentsMargins(0, 1, 0, 0)
            number.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            number.setFixedWidth(40)
            font = ui_font(13)
            font.setHintingPreference(QFont.PreferVerticalHinting)
            name.setFont(font)
            number.setFont(font)
            slider.valueChanged.connect(lambda v: number.setText(f'{v}%'))
            line = row(name, slider, number)
            line.layout().setSpacing(2)
            return line
        panel = stack(track('单列布局', 40), track('双列布局', 50))
        panel.layout().setSpacing(2)
        return panel
    if n == 25:
        scale, number = Slider(), Amount()
        number.setValue(scale.value())
        number.valueChanged.connect(scale.setValue)
        scale.valueChanged.connect(number.setValue)
        line = row(scale, number)
        line.layout().setSpacing(5)
        line.layout().setContentsMargins(0, 0, 2, 0)
        return line
    if n == 26:
        return shortcut()
    if n == 27:
        panel = stack(ShadowCurve(), note('拖拽线条创建控制点，右键删除'))
        panel.layout().setSpacing(8)
        return panel
    if n == 28:
        from .bewly_editor import CodeEditor
        return CodeEditor()
    if n in (29, 30, 72):
        from .bewly_editor import Composer
        return Composer(n != 29, attached=n == 30)
    raise KeyError(n)


def preview(key):
    if key == 'bw-tabs-image':
        sample = QLabel()
        path = Path(__file__).resolve().parents[2] / 'docs/references/bewlycat-controls-tabs.png'
        sample.setPixmap(QPixmap(str(path)))
        sample.setProperty('readOnlySample', True)
        return sample
    n = int(AUDIT[key]['编号'][1:])
    if n in (17, 18, 19):
        from .bewly_search import Search
        return Search(n)
    if n <= 30 or n in (42, 43, 52, 72):
        return inputs(n)
    if n <= 41 or n == 57:
        from .bewly_navigation import navigation
        return navigation(n)
    if n in (46, 48, 49, 50, 51, 53, 79):
        from .bewly_panels import panels
        return panels(n)
    if n == 58:
        from .bewly_rules import Rules
        return Rules()
    if n <= 59:
        from .bewly_lists import listing
        return listing(n)
    if n in (60, 61, 63, 70, 71):
        from .bewly_feeds import feed
        return feed(n)
    if n in (62, 64, 65, 66, 67):
        from .bewly_cards import CardHost, LiftCard, VideoCard
        if n in (64, 66):
            return CardHost(n == 64)
        return VideoCard(True) if n == 65 else LiftCard(n == 67)
    if n in (73, 74, 75, 87, 88):
        from .bewly_viewer import ImageHost, Opus
        return ImageHost(n) if n <= 75 else Opus()
    if n in (77, 78):
        from .bewly_layout import LayoutEditor, CardEditor
        return LayoutEditor() if n == 77 else CardEditor()
    from .bewly_player import player
    return player(n)
