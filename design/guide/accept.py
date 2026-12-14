"""仅在隔离验收入口装配真实监控室和新手导览。"""
from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPropertyAnimation, QRect, Qt, QTimer
from PySide6.QtGui import QRegion
from PySide6.QtWidgets import QPushButton

from ddm import bili, theme
from ddm.app import MainWindow
from .host_targets import card_position, host_anchors
from .qt_guide import Guide, SCREENS


IMPORT_HINT = '试着勾选几位喜欢的主播，点击「添加」后继续。要是没人开播，我们会用虚拟主播演示。'
PRACTICE = {
    'overview': '先看看功能栏、关注列表和画面墙。接下来可以点亮框里的按钮试一试，也可以直接点「下一步」。',
    'functions': '点四格图标打开功能中心，试着搜索功能或插件。点窗口外收起，常用插件还可以固定到侧栏。',
    'layout': '点这里查看布局预设，选择后会改变当前画面墙。只想看看，点菜单外即可收起。',
    'clear': '点击会关闭墙上的所有直播，保留关注列表。如果想继续观看，直接点「下一步」。',
    'theme': '点这里切换深浅色，试试哪一种看得更舒服。验收版会保留你的选择，再点一次可以切回。',
    'settings': '可以打开设置查看播放、画面墙和弹幕选项。关掉设置继续导览，之后也能从「使用指南」重看。',
    'double': '试着双击一张正在直播的主播卡片，直播会在空格中播放。也可以直接点「下一步」。',
    'drag': '把正在直播的主播卡片拖到想看的空格里，松开鼠标即可。也可以直接点「下一步」。',
    'split': '点布局按钮，试试「左右两分」。不想改变现在的布局，可以直接点「下一步」。',
    'swap': '有两路直播时，把其中一路拖到另一格，松开后交换位置。也可以直接点「下一步」。',
    'divider': '试着拖动两格之间的分隔线，给其中一路留出更多空间。单格布局可以直接跳过。',
    'volume': '将鼠标移到直播画面上，拖动音量滑块，或点扬声器静音。还没播放时可以直接下一步。',
    'pause': '将鼠标移到直播上，点暂停可以停住画面，再点一次继续。播放异常时可点刷新重新连接。',
    'chat': '将鼠标移到直播上，点控制栏的「弹」打开画面弹幕，再点一次即可关闭。',
}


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
        self.demo = False
        self.destination = None
        self.motion = None
        self.screens = dict(SCREENS)
        self.screens.update({
            'login': ('快速设置 · 1 / 2', '登录 B 站账号',
                      '登录后可以导入关注。登录状态仅保存在验收版，日常版不受影响。',
                      [('connect', '登录 B 站'), ('invite', '暂不登录')]),
            'import': ('快速设置 · 2 / 2', '导入关注',
                       '可以选几位喜欢的主播放到关注列表里，跟着导览试试。没人开播也没关系，我们会用虚拟主播演示。',
                       [('choose', '选择关注'), ('invite', '跳过')]),
            'invite': ('准备就绪', '要看看怎么用吗？',
                       '可以亲手试试高亮的功能，也可以直接下一步。操作会在验收版生效。没人开播时，用虚拟主播演示观看操作。',
                       [('overview', '开始导览  ›'), ('home', '自己探索')]),
        })
        if replay:
            actions = [('overview', '从头观看'), ('login', '快速设置'), ('home', '关闭')]
            self.screens['welcome'] = ('使用指南', '新手导览',
                                       '可以试用高亮的真实功能，也可以直接下一步。操作会在验收版生效。没人开播时，用虚拟主播演示观看操作。',
                                       actions)
        super().__init__(host)
        self.original_steps = self.steps.copy()
        self.menu.installEventFilter(self)
        theme.signals().changed.connect(self.sync_theme)
        self.tracker = QTimer(self, interval=250)
        self.tracker.timeout.connect(self.refresh_targets)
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
        self.refresh_targets()

    def sync_theme(self):
        self.dark = not theme.is_light()
        self.palette_for_demo(False)
        self.stage.overlay.update()

    def refresh_targets(self):
        if not self.stage.step or self.demo:
            return
        anchors = self.host_anchors()
        if anchors != self.stage.anchors:
            self.stage.anchors = anchors
            self.stage.arrange()
            self.stage.overlay.update()
            self.position()

    def host_anchors(self):
        return host_anchors(self.host, self.page)

    def eventFilter(self, watched, event):
        if watched is self.menu:
            if event.type() in (QEvent.Show, QEvent.Hide):
                self.update_mask()
        elif event.type() in (QEvent.Resize, QEvent.Move, QEvent.Show):
            self.align_to_host()
        return False

    def update_mask(self):
        # 让高亮区域的鼠标、滚轮和拖放直接交给下方的原生控件。
        if self.demo or not self.stage.step or self.page == 'overview':
            self.clearMask()
            return
        mask = QRegion(self.rect())
        # 引导框只推荐一个目标，也允许选择其他在播卡片和空格。
        keys = self.stage.highlights()
        keys.extend(k for k in self.stage.r if k.startswith(('live', 'drop')))
        for key in keys:
            rect = self.stage.r[key]
            mask -= QRegion(rect if key == 'divide' else rect.adjusted(2, 2, -2, -2))
        mask |= QRegion(self.card.geometry().adjusted(-16, -12, 16, 18))
        if self.menu.isVisible():
            mask |= QRegion(self.menu.geometry())
        self.setMask(mask)

    def position(self):
        if not self.card:
            return
        if not self.stage.step:
            self.destination = None
            super().position()
            self.update_mask()
            return
        previous = self.destination
        # 总览居中，进入第一组后再靠近功能栏。
        keep = None if self.page == 'area1' else previous
        dest = card_position(self.stage, self.card.size(), keep)
        start = self.start_point if self.start_point is not None else self.card.pos()
        self.start_point = None
        if self.motion:
            if dest == previous:
                self.update_mask()
                return
            self.motion.stop()
            self.motion.deleteLater()
            self.motion = None
        self.destination = dest
        if previous is None or dest == start:
            self.card.move(dest)
        else:
            self.card.move(start)
            self.motion = QPropertyAnimation(self.card, b'pos', self.card)
            self.motion.setDuration(340)
            self.motion.setEasingCurve(QEasingCurve.InOutCubic)
            self.motion.setStartValue(start)
            self.motion.setEndValue(dest)
            self.motion.valueChanged.connect(self.update_mask)
            self.motion.start()
        self.update_mask()

    def toggle_menu(self):
        if self.motion:
            self.motion.setCurrentTime(self.motion.duration())
        super().toggle_menu()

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
                    self.host.setProperty('guideImportHint', IMPORT_HINT)
                    try:
                        self.host.open_import_follows()
                    finally:
                        self.host.setProperty('guideImportHint', None)
                    page = 'invite'
            finally:
                if not self.host._closing:
                    self.align_to_host()
                    self.show()
                    self.activateWindow()
            if self.host._closing:
                return
        teaching = page in self.steps
        if self.motion:
            self.motion.stop()
            self.motion = None
        self.start_point = self.card.pos() if self.card else None
        self.demo = False
        if teaching:
            step = self.original_steps[page]
            self.demo = (step['chapter'] in (3, 5, 6, 7) and page not in ('divider', 'panel')
                         and not any(t.room.get('room_id') for t in self.host.wall.visible_tiles())
                         and not any(room.get('live') for room in self.host.sidebar.rooms()))
            body = ('虚拟主播演示 · ' + step['body'] if self.demo
                    else PRACTICE.get(page, step['body']))
            self.steps[page] = dict(step, body=body)
        if teaching and not self.demo:
            self.tracker.start()
        elif self.page in self.steps:
            self.tracker.stop()
        if teaching or page == 'end':
            self.host.state['guide_step'] = page if teaching else ''
            self.host._save_timer.start()
        super().go(page)

    def closeEvent(self, event):
        self.host.removeEventFilter(self)
        self.host.centralWidget().removeEventFilter(self)
        self.tracker.stop()
        self.host.guide = None
        super().closeEvent(event)
