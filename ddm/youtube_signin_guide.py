"""YouTube website sign-in guide. The dialog owns the session and worker."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QFrame

from . import theme
from .ui.text_button import TextButton


class YouTubeSignInGuide:
    def __init__(self, page):
        self.page = page
        self.step = 0
        self.reading_subscriptions = False
        layout = QVBoxLayout(page)
        layout.setSpacing(12)
        steps = QHBoxLayout()
        self.steps = []
        for index, title in enumerate(('打开浏览器', '登录 YouTube', '确认账号' if page.login_only else '读取订阅')):
            if index:
                line = QFrame()
                line.setFixedHeight(1)
                line.setStyleSheet(f'background: {theme.BORDER};')
                steps.addWidget(line, 1)
            number = QLabel(str(index + 1))
            number.setFixedSize(24, 24)
            number.setAlignment(Qt.AlignCenter)
            label = QLabel(title)
            self.steps.append((number, label))
            steps.addWidget(number)
            steps.addWidget(label)
        layout.addLayout(steps)
        layout.addStretch()
        self.title = QLabel()
        self.title.setStyleSheet(f'font-size: {theme.FONT_HEADING}px; font-weight: 700;')
        layout.addWidget(self.title)
        page.status.setTextFormat(Qt.PlainText)
        layout.addWidget(page.status)
        self.relogin = TextButton('重新网页登录', kind='text')
        layout.addWidget(self.relogin, 0, Qt.AlignLeft)
        layout.addStretch()
        page.remember.setText('记住登录（保留专用浏览器数据）')
        page.remember.setToolTip('仅供本软件使用。退出 YouTube 账号时清除，取消勾选后下次成功登录时清除。')
        layout.addWidget(page.remember)
        page.oauth_button = TextButton('OAuth 授权（高级）', kind='plain')
        page.forget_button = TextButton('退出账号', kind='plain')
        self.cancel = TextButton('取消', kind='text')
        page.read_button = TextButton('打开浏览器登录', kind='primary')
        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addWidget(page.oauth_button)
        footer.addSpacing(16)
        footer.addWidget(page.forget_button)
        footer.addStretch()
        footer.addWidget(self.cancel)
        footer.addWidget(page.read_button)
        layout.addLayout(footer)

    def show_step(self, step, title, description):
        self.step = step
        self.title.setText(title)
        self.page.status.setText(description)
        for index, (number, label) in enumerate(self.steps):
            active = index == step
            background = theme.ACCENT if active else theme.ACCENT_SOFT if index < step else theme.BORDER
            color = 'color: #04161f;' if active else ''
            number.setStyleSheet(f'background: {background}; border-radius: 12px; font-weight: bold; {color}')
            label.setStyleSheet('font-weight: 700;' if active else '')

    def ready(self):
        self.relogin.hide()
        page = self.page
        self.reading_subscriptions = False
        if page._cookies:
            self.show_step(2, '使用已保存的 YouTube 登录',
                           '在后台确认登录状态。需要本人验证时，请选择「重新网页登录」。')
            page.read_button.setText('确认账号' if page.login_only else '读取订阅')
        else:
            self.show_step(0, '使用 Google 账号登录 YouTube',
                           '软件会打开独立的 Chrome 或 Edge 窗口，无需配置开发者账号。\n'
                           '登录后，看到 YouTube 右上角的账号头像，再关闭该窗口。')
            page.read_button.setText('打开浏览器登录')
        self.actions(False)

    def actions(self, busy):
        page = self.page
        if busy:
            self.relogin.hide()
        page.oauth_button.setVisible(not busy)
        page.forget_button.setVisible(not busy and bool(page._cookies or
                                     'youtube' in getattr(page._owner, '_accounts', {})))
        self.cancel.setVisible(not busy)
        page.read_button.primary = not busy
        page.read_button.update()

    def progress(self, stage):
        self.reading_subscriptions = stage == 'subscriptions'
        self.page.read_button.setText('停止登录' if self.page.login_only else '停止读取')
        if stage == 'opening':
            self.show_step(0, '正在打开浏览器…', '请保留此页面，等待独立登录窗口打开。')
        elif stage == 'browser':
            self.show_step(1, '登录后，请关闭独立浏览器窗口',
                           '在独立窗口完成 Google 登录，等待返回 YouTube。\n'
                           '看到账号头像后关闭该窗口，软件会自动确认账号。')
        elif stage == 'checking':
            self.show_step(2, '正在确认 YouTube 账号…', '请稍候，无需再次打开浏览器。')
        elif stage == 'subscriptions':
            self.show_step(2, '账号已确认，正在读取订阅…', '读取完成后即可选择要导入的频道。')

    def failed(self, reason, *, save_failed=False):
        page = self.page
        if save_failed:
            title, action = '登录状态未保存', '重试登录'
        elif self.reading_subscriptions:
            title, action = '订阅读取失败', '重试读取订阅'
        elif self.step == 0:
            title, action = '无法打开浏览器', '重试打开浏览器'
        elif self.step == 1:
            title, action = '登录未完成', '重新登录'
        else:
            title, action = '未能确认 YouTube 账号', '重试'
        if page._cookies:
            if not self.reading_subscriptions:
                action = '重试当前账号'
            self.relogin.show()
        self.show_step(self.step, title, reason)
        page.read_button.setText(action)
