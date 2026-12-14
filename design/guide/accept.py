"""仅在隔离验收入口装配真实监控室和新手导览。"""
from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer
from PySide6.QtWidgets import QMessageBox, QPushButton

from ddm import bili
from ddm.app import MainWindow
from .qt_guide import Guide, SCREENS


class HelpButton(QPushButton):
    def resizeEvent(self, event):
        self.setText('?' if self.width() < 90 else '使用指南')
        super().resizeEvent(event)


class AcceptanceWindow(MainWindow):
    guide = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setWindowTitle(self.windowTitle() + '  ·  引导验收版')

    def current_state(self):
        state = super().current_state()
        state['guide_step'] = self.state.get('guide_step', '')
        return state

    def _create_settings_dialog(self, *args, **kwargs):
        dialog = super()._create_settings_dialog(*args, **kwargs)
        nav = dialog.navigation
        entry = HelpButton(nav)
        entry.setAccessibleName('使用指南')
        entry.setToolTip('使用指南 · 重看新手导览')
        entry.setAutoDefault(False)
        entry.setObjectName('IconButton')
        nav.layout().insertWidget(nav.layout().indexOf(nav.footer), entry)

        def request():
            dialog.setProperty('guideRequested', True)
            dialog.reject()

        def finished():
            if dialog.property('guideRequested'):
                QTimer.singleShot(0, self, lambda: self.open_guide(replay=True))

        entry.clicked.connect(request)
        dialog.finished.connect(finished)
        return dialog

    def open_guide(self, replay=False):
        if self._closing or self.guide is not None:
            return
        self.hover_preview.stop()
        self.guide = HostedGuide(self, replay)
        self.guide.align_to_host()
        self.guide.show()
        self.guide.raise_()
        self.guide.activateWindow()
        self.guide.setFocus()


class HostedGuide(Guide):
    def __init__(self, host, replay):
        self.suspended = False
        self.original_title = host.windowTitle()
        self.screens = dict(SCREENS)
        self.screens.update({
            'login': ('快速设置 · 1 / 2', '登录 B 站账号',
                      '登录后可以导入关注。登录状态仅保存在验收版，日常版不受影响。',
                      [('connect', '登录 B 站'), ('invite', '暂不登录')]),
            'import': ('快速设置 · 2 / 2', '导入关注',
                       '打开关注列表，勾选想添加的主播。只有确认导入后，才会加入验收版。',
                       [('choose', '选择关注'), ('invite', '跳过')]),
            'invite': ('准备就绪', '要看看怎么用吗？',
                       '七章教学会自动演示常用操作。观看期间暂时停止播放，退出后恢复。随时可以跳过。',
                       [('overview', '开始导览  ›'), ('home', '自己探索')]),
        })
        if replay:
            actions = [('overview', '从头观看'), ('login', '快速设置'), ('home', '关闭')]
            self.screens['welcome'] = ('使用指南', '新手导览',
                                       '使用示例直播演示。教学期间暂停观看，结束后恢复到实时画面，已暂停的直播保持暂停。',
                                       actions)
        super().__init__(host)
        if replay:
            last = host.state.get('guide_step')
            if last in self.steps:
                actions.insert(0, (last, '继续上次'))
                self.go('welcome')
        host.installEventFilter(self)
        host.centralWidget().installEventFilter(self)

    def align_to_host(self):
        area = self.host.centralWidget()
        self.setGeometry(QRect(area.mapToGlobal(QPoint()), area.size()))
        if self.stage.step.get('chapter') in (1, 2):
            self.stage.sync_sidebar()
            self.stage.arrange()
            self.position()
            self.stage.update()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Resize, QEvent.Move, QEvent.Show):
            self.align_to_host()
        return False

    def sidebar_anchors(self):
        bar = self.host.sidebar
        nav = bar.navigation
        items = dict(rail=nav.rail, follow=nav.follow_button, functions=bar.workspace_controls.launcher,
                     layout=bar.layout_button, clear=bar.clear_wall_button,
                     replay=bar.replay_button, pip=bar.picture_in_picture_button, monitor=nav.monitor_button,
                     notice=bar.notification_button, theme=bar.appearance_button, settings=bar.settings_button,
                     add=nav.add_button)
        items['global'] = bar.wall_settings_button
        if (bar.side != 'left' or bar.collapsed or nav.order_state() or
                any(not widget.isVisible() for widget in items.values())):
            return {}
        area = self.host.centralWidget()
        anchors = {key: QRect(widget.mapTo(area, QPoint()), widget.size()) for key, widget in items.items()}
        left = anchors['rail'].right() + 1
        anchors['list'] = QRect(left, 0, bar.mapTo(area, QPoint(bar.width(), 0)).x() - left, area.height())
        return anchors

    def playback(self, pause):
        if pause == self.suspended:
            return
        if pause and getattr(self.host, '_match_sync_active', False):
            QMessageBox.information(self, '使用指南', '当前有其他功能正在接管播放，请退出该功能后再开始导览。')
            return
        # 与隐藏画面墙时复用同一套暂停、保留录制和实时恢复逻辑。
        self.host.set_match_sync_playback(pause)
        self.suspended = pause
        self.host.setWindowTitle(self.original_title + ('  ·  教学演示 · 示例数据' if pause else ''))

    def go(self, page):
        if page == 'home':
            self.close()
            return
        if page == 'login' and bili.SESSION_DATA:
            page = 'import'
        if page in ('connect', 'choose'):
            self.hide()
            try:
                if page == 'connect':
                    self.host.open_login('bilibili')
                    page = 'import' if bili.SESSION_DATA else 'login'
                else:
                    self.host.open_import_follows()
                    page = 'invite'
            finally:
                if not self.host._closing:
                    self.align_to_host()
                    self.show()
                    self.activateWindow()
            if self.host._closing:
                return
        teaching = page in self.steps
        self.playback(teaching)
        if teaching and not self.suspended:
            return
        if teaching or page == 'end':
            self.host.state['guide_step'] = page if teaching else ''
            self.host._save_timer.start()
        super().go(page)

    def closeEvent(self, event):
        self.host.removeEventFilter(self)
        self.host.centralWidget().removeEventFilter(self)
        self.playback(False)
        self.host.guide = None
        super().closeEvent(event)
