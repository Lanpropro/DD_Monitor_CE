"""独立的 PySide6 导览评审窗口，不创建监控室实例。"""
from pathlib import Path
import sys

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QIcon
from PySide6.QtQml import QJSEngine
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame,
                               QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)

HERE = Path(__file__).resolve().parent
if not __package__:
    sys.path.insert(0, str(HERE.parents[1]))
from ddm import theme
if __package__:
    from .qt_stage import Stage
else:
    from qt_stage import Stage


SCREENS = {
    'welcome': ('新手导览', '欢迎来到 DD 监控室 CE', '把喜欢的主播放在同一面画面墙上。先添加关注，或直接看看怎么用。',
                [('login', '快速设置  ›'), ('invite', '跳过设置')]),
    'login': ('快速设置 · 1 / 2', '登录 B 站账号', '登录后可以选择要导入的关注。这里仅模拟流程，不需要扫码或填写账号。',
              [('import', '模拟登录'), ('invite', '暂不登录')]),
    'import': ('快速设置 · 2 / 2', '导入关注', '勾选想添加的示例主播，稍后也可以自己添加。',
               [('save', '导入已选'), ('invite', '跳过')]),
    'invite': ('准备就绪', '要看看怎么用吗？', '七个小章节带你认识监控室。用示例直播演示，不需要跟着操作，随时可以跳过。',
               [('overview', '开始导览  ›'), ('home', '自己探索')]),
    'end': ('新手导览 · 完成', '准备好开始观看了！', '更多进阶教学和实用技巧，可以随时在「设置 → 使用指南」中查看。',
            [('home', '开始使用')]),
    'home': ('', '退出后的示例画面', '', []),
}


def lessons():
    # 只读取随原型一起提交的本地脚本，不向脚本注入 Python 对象。
    engine = QJSEngine()
    source = (HERE / 'steps.js').read_text(encoding='utf-8')
    result = engine.evaluate(source + '\n;[chapters, lessons]', 'steps.js')
    if result.isError():
        raise ValueError(result.toString())
    titles, steps = result.toVariant()
    return titles, {s['id']: s for s in steps}


def button(title, callback, name=''):
    b = QPushButton(title)
    b.setObjectName(name)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda: callback())
    return b


def styles(dark):
    base, fg, muted, soft, accent, glass = (
        ('#393e45', '#f1f2f5', '#c2cada', '#484e57', '#63d6ff', '57,62,69') if dark else
        ('#ffffff', '#202630', '#5c6c83', '#edf2f7', '#007ba8', '255,255,255'))
    return f"""
    QWidget {{color:{fg};font:14px "Microsoft YaHei UI";}}
    QFrame#header, QFrame#skipMenu {{background:{base};border:none;}}
    QFrame#skipMenu {{border:1px solid #8395a8;border-radius:12px;}}
    QFrame#card {{background:rgba({glass},240);border:1px solid rgba(132,143,160,75);border-radius:18px;}}
    QLabel, QCheckBox {{background:transparent;border:none;padding:0;}}
    QLabel#section {{color:{accent};font-size:13px;font-weight:bold;}}
    QLabel#heading {{font-size:19px;font-weight:bold;}}
    QLabel#intro {{font-size:25px;font-weight:bold;}}
    QLabel#copy {{color:{muted};}}
    QLabel#dot {{background:{accent};border-radius:4px;}}
    QLabel#future {{background:rgba(141,148,162,56);border-radius:4px;}}
    QComboBox, QPushButton, QCheckBox {{background:{soft};border:1px solid transparent;
        border-radius:9px;padding:6px 10px;min-height:20px;font-size:13px;}}
    QComboBox {{padding-right:20px;}}
    QAbstractItemView {{background:{base};color:{fg};selection-background-color:#007fae;selection-color:white;}}
    QPushButton#flat {{background:transparent;color:{muted};padding:6px;border-radius:9px;}}
    QPushButton#back {{color:{accent};font-size:18px;min-height:20px;max-height:20px;
        min-width:20px;padding:0;border-radius:6px;}}
    QPushButton:hover, QPushButton#flat:hover, QCheckBox:hover {{background:rgba(0,155,211,38);color:{accent};}}
    QPushButton#primary {{background:#007fae;color:white;font-weight:bold;padding:7px 14px;border-radius:9px;}}
    QPushButton#primary:hover {{background:#0093c6;}}
    QPushButton#NavigationButton {{background:transparent;padding:0;border:none;}}
    QPushButton#NavigationButton:checked {{background:rgba(0,155,211,44);}}
    QPushButton:focus,QComboBox:focus,QCheckBox:focus {{border:1px solid {accent};}}
    """


class SkipMenu(QFrame):
    def showEvent(self, event):
        QApplication.instance().installEventFilter(self)
        super().showEvent(event)

    def hideEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.ApplicationDeactivate:
            self.hide()
        elif event.type() == QEvent.MouseButtonPress and isinstance(watched, QWidget):
            if watched is not self and not self.isAncestorOf(watched) and watched is not self.trigger:
                self.hide()
                return True
        return False


class Guide(QWidget):
    screens = SCREENS

    def __init__(self, host=None):
        super().__init__(host)
        self.host = host
        if host is not None:
            self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setAttribute(Qt.WA_DeleteOnClose)
        self.chapters, self.steps = lessons()
        self.pages = ['welcome', 'login', 'import', 'invite', *self.steps, 'end', 'home']
        self.setWindowTitle('DD 监控室 CE · 新手导览 · Qt 原型')
        self.setWindowIcon(QIcon(str(HERE.parents[1] / 'favicon.ico')))
        if host is None:
            self.setMinimumSize(840, 620)
        screen = self.screen().availableGeometry()
        self.resize(min(1230, screen.width() - 50), min(795, screen.height() - 80))
        self.dark = not theme.is_light() if host else False
        self.card = None
        self.chosen = {0, 1}
        self.page = 'welcome'
        self.setFocusPolicy(Qt.StrongFocus)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        header = QFrame()
        header.setObjectName('header')
        header.setFixedHeight(50)
        bar = QHBoxLayout(header)
        bar.setContentsMargins(14, 6, 12, 6)
        mark = QLabel()
        mark.setPixmap(self.windowIcon().pixmap(24))
        bar.addWidget(mark)
        bar.addWidget(QLabel('<b>DD 监控室 CE</b>'))
        self.mode = QLabel()
        self.mode.setObjectName('section')
        bar.addWidget(self.mode)
        bar.addStretch()
        self.jump = QComboBox()
        self.jump.setFixedWidth(210)
        self.jump.setAccessibleName('预览位置')
        for key in self.pages:
            if key in self.steps:
                step = self.steps[key]
                title = f"{step['chapter']}  ·  {step['title']}"
            else:
                title = SCREENS[key][1]
            self.jump.addItem(title, key)
        self.jump.activated.connect(lambda i: self.go(self.pages[i]))
        bar.addWidget(self.jump)
        self.speed = QComboBox()
        self.speed.setAccessibleName('演示速度')
        for speed in (.5, 1, 1.5):
            self.speed.addItem(f'{speed}×', speed)
        self.speed.setCurrentIndex(1)
        self.speed.activated.connect(lambda: self.go(self.page))
        bar.addWidget(self.speed)
        self.toggle = button('深色', self.change_theme)
        bar.addWidget(self.toggle)
        bar.addWidget(button('重新体验', self.reset))
        layout.addWidget(header)
        header.setVisible(host is None)
        self.stage = Stage(self)
        layout.addWidget(self.stage, 1)
        self.stage.resized.connect(self.position)
        self.stage.switchTheme.connect(self.palette_for_demo)
        self.menu = SkipMenu(self.stage)
        self.menu.setObjectName('skipMenu')
        options = QVBoxLayout(self.menu)
        options.setContentsMargins(6, 6, 6, 6)
        options.addWidget(button('跳过当前章节', self.skip_chapter))
        options.addWidget(button('结束全部导览', lambda: self.go('home')))
        self.menu.hide()
        self.palette_for_demo(False)
        self.go('welcome')

    def change_theme(self):
        self.dark = not self.dark
        self.palette_for_demo(self.page == 'theme' and 1270 <= self.stage.ms < 3200)

    def palette_for_demo(self, invert):
        dark = self.dark != invert
        if self.host is None and theme.is_light() == dark:
            theme.apply('dark' if dark else 'light')
        self.setStyleSheet(styles(dark))
        self.toggle.setText('浅色' if self.dark else '深色')
        self.stage.colors(dark)

    def reset(self):
        self.chosen = {0, 1}
        self.stage.imported = []
        self.go('welcome')

    def skip_chapter(self):
        chapter = self.steps[self.page]['chapter']
        self.go(next((key for key, s in self.steps.items() if s['chapter'] > chapter), 'end'))

    def toggle_menu(self):
        if self.menu.isVisible():
            self.menu.hide()
        else:
            self.menu.adjustSize()
            self.menu.move(self.card.x() + 12, self.card.y() + self.card.height() - 63 - self.menu.height())
            self.menu.raise_()
            self.menu.show()

    def position(self):
        if not self.card:
            return
        if self.page in self.steps:
            x, y = self.stage.tip_position(self.card.width(), self.card.height())
        else:
            x = (self.stage.width() - self.card.width()) // 2
            y = (self.stage.height() - self.card.height()) // 2
        self.card.move(x, y)
        self.menu.hide()

    def go(self, page):
        if page == 'save':
            self.stage.imported = sorted(self.chosen)
            page = 'invite'
        self.menu.hide()
        if self.card:
            self.card.hide()
            self.card.deleteLater()
            self.card = None
        if self.page == 'theme':
            self.palette_for_demo(False)
        self.page = page
        self.jump.setCurrentIndex(self.pages.index(page))
        step = self.steps.get(page)
        self.mode.setText('教学演示 · 示例数据' if step else '已退出 · 示例数据' if page == 'home' else '首次使用预览')
        self.stage.start(page, step or {}, self.speed.currentData())
        self.setFocus()
        if page == 'home':
            return
        self.card = QFrame(self.stage)
        self.card.setObjectName('card')
        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setColor(QColor(5, 14, 31, 62))
        shadow.setBlurRadius(34)
        shadow.setOffset(0, 6)
        self.card.setGraphicsEffect(shadow)
        width = 348 if step else 448
        self.card.setFixedWidth(width)
        box = QVBoxLayout(self.card)
        pad = 21 if step else 30
        box.setContentsMargins(pad, pad, pad, pad)
        box.setSpacing(12)
        row = QHBoxLayout()
        row.setSpacing(6)
        box.addLayout(row)
        if step:
            previous = button('‹', lambda: self.advance(-1), 'back')
            previous.setAccessibleName('上一步')
            row.addWidget(previous)
            n = step['chapter']
            group = [k for k, s in self.steps.items() if s['chapter'] == n]
            tag = self.chapters[n - 1]
            if len(group) > 1:
                tag += f' · {group.index(page) + 1}/{len(group)}'
            title, body = step['title'], step['body']
        else:
            tag, title, body, actions = self.screens[page]
        label = QLabel(tag)
        label.setObjectName('section')
        row.addWidget(label)
        row.addStretch()
        if step:
            for index in range(len(self.chapters)):
                dot = QLabel()
                dot.setFixedSize(8, 8)
                dot.setObjectName('dot' if index < n else 'future')
                row.addWidget(dot)
        heading = QLabel(title)
        heading.setObjectName('heading' if step else 'intro')
        box.addWidget(heading)
        copy = QLabel(f'<div style="line-height:155%">{body}</div>')
        copy.setObjectName('copy')
        copy.setWordWrap(True)
        copy.setFixedWidth(width - 2 * pad - 2)
        if step and self.host is not None:
            # 两行与三行正文翻页时，下方的「下一步」留在同一位置。
            copy.setMinimumHeight(84)
        box.addWidget(copy)
        if page == 'import' and self.host is None:
            for i in range(3):
                check = QCheckBox('主播 ' + chr(65 + i))
                check.setChecked(i in self.chosen)
                check.toggled.connect(lambda state, j=i: (self.chosen.add if state else self.chosen.discard)(j))
                box.addWidget(check)
        box.addSpacing(3)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        box.addLayout(buttons)
        if step:
            self.menu.trigger = button('跳过 ﹀', self.toggle_menu, 'flat')
            buttons.addWidget(self.menu.trigger)
            buttons.addStretch()
            buttons.addWidget(button('↻  重看', lambda: self.go(self.page), 'flat'))
            buttons.addWidget(button('完成' if page == self.pages[-3] else '下一步',
                                     lambda: self.advance(1), 'primary'))
        else:
            for i, (target, caption) in enumerate(actions):
                buttons.addWidget(button(caption, lambda dest=target: self.go(dest), 'flat' if i else 'primary'))
            buttons.addStretch()
        self.card.ensurePolished()
        self.card.adjustSize()
        self.position()
        self.card.show()

    def advance(self, offset):
        self.go(self.pages[self.pages.index(self.page) + offset])

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape:
            if self.menu.isVisible():
                self.menu.hide()
            else:
                self.go('home')
        elif self.page in self.steps and not event.modifiers() and not self.menu.isVisible():
            if key in (Qt.Key_Right, Qt.Key_Return, Qt.Key_Enter):
                self.advance(1)
            elif key == Qt.Key_Left:
                self.advance(-1)
            elif key == Qt.Key_Space:
                self.go(self.page)
            else:
                super().keyPressEvent(event)
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.stage.timer.stop()
        super().closeEvent(event)


if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = Guide()
    window.show()
    sys.exit(app.exec())
