"""仅在隔离验收入口装配真实监控室和新手导览。"""
from PySide6.QtCore import QEasingCurve, QElapsedTimer, QEvent, QPoint, QPropertyAnimation, QRect, Qt, QTimer
from PySide6.QtGui import QPainter, QRegion
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton, QStyleOptionViewItem, QWidget
from shiboken6 import isValid

from ddm import bili, theme
from ddm.app import MainWindow
from .divider import GuideDivider
from .host_targets import card_position, guide_panel, host_anchors
from .practice import PracticeRooms
from .qt_guide import Guide, SCREENS
from .qt_stage import PANEL_TARGETS


IMPORT_HINT = '勾选喜欢的主播，点击「添加」后继续。没人开播时，可以用临时的虚拟主播练习。'
PRACTICE = {
    'overview': '先看看功能栏、关注列表和画面墙。接下来可以点亮框里的按钮试一试，也可以直接点「下一步」。',
    'functions': '点击左上角爱心下方的四格按钮，打开功能中心。这里集中显示插件提供的功能，也可以进入插件商店。',
    'add': '点击关注列表上方的「＋」，打开添加面板。你可以粘贴房间号或直播间链接，每行一个。',
    'layout': '点这里查看布局预设，选择后会改变当前画面墙。只想看看，点菜单外即可收起。',
    'area2': '这一组可以调整布局、移除选中的画面、统一设置音量和画质，也能打开直播回放与画中画。',
    'clear': '点击垃圾桶图标，打开「移除画面」。打开面板不会关闭直播。只想看看时，点面板外收起即可。',
    'theme': '点这里切换深浅色，试试哪一种看得更舒服。验收版会保留你的选择，再点一次可以切回。',
    'settings': '可以打开设置查看播放、画面墙和弹幕选项。关掉设置继续导览，之后也能从「使用指南」重看。',
    'double': '试着双击一张正在直播的主播卡片，直播会在空格中播放。也可以直接点「下一步」。',
    'drag': '把正在直播的主播卡片拖到想看的空格里，松开鼠标即可。也可以直接点「下一步」。',
    'split': '点布局按钮，试试「左右两分」。不想改变现在的布局，可以直接点「下一步」。',
    'swap': '有两路直播时，把其中一路拖到另一格，松开后交换位置。也可以直接点「下一步」。',
    'divider': '按住蓝色分隔线中间的双向箭头，沿箭头方向拖动。松开鼠标后，两边的画面会一起调整大小。',
    'volume': '将鼠标移到直播画面上，拖动音量滑块，或点扬声器静音。还没播放时可以直接下一步。',
    'pause': '将鼠标移到直播上，点暂停可以停住画面，再点一次继续。播放异常时可点刷新重新连接。',
    'chat': '将鼠标移到直播上，点控制栏的「弹」打开画面弹幕，再点一次即可关闭。',
    'panel': '右键点击高亮的格子，选择「切换为弹幕」。建议用空格练习，切换有直播的格子会停止该路播放。',
}

OPEN_CONTROLS = {
    'select': '点击有主播的格子来勾选或取消。下方也可批量选择未开播或全部直播。点「移除所选」才会移除。',
    'selected': '核对带勾的格子。点「取消选择」可全部取消。点「移除所选」会停止所选画面，之后可撤回上次移除。',
    'undo': '点击「撤回上次移除」可恢复上次移除的画面和位置，录制不会自动重启。点面板外收起。',
    'store': '这里还没有可用功能。以后可以从下方的「插件商店 / 管理插件」安装插件。现在直接点「下一步」即可。',
    'search': '输入功能或插件名可以筛选已安装的功能。常用功能可以固定到侧栏。点「下一步」继续导览。',
    'import': '看左下方分组旁的人形箭头按钮。点击「导入关注」，可以从已登录的平台勾选主播，确认后才会添加。',
    'choices': '点击弹幕格上方的主播头像，选择要看的弹幕。这里列出的是画面墙上的直播间。',
    'source': '点击弹幕格右上方的头像，展开主播列表，再点击一位主播的头像来关联弹幕。',
    'linked': '已关联主播。想换一路弹幕时，点击右上方的头像重新选择。也可以点「完成」结束导览。',
    'noSource': '墙上还没有可关联的直播间。可以先双击关注列表里的在播主播，再点击弹幕格上方的头像。',
}

PANEL_HINTS = {
    'layout': '点击预设会立即更换布局。只想看看时，点面板外收起。',
    'split': '找到「左右两分」并点击即可切换布局。想保留现在的布局，点面板外收起。',
    'global': '在这里统一调整音量、画质和弹幕。更改会应用到画面墙，点菜单外收起。',
    'replay': '选择要回看的直播，设置缓存时长。积累缓存后才能回看。只想了解功能时，直接点「下一步」。',
    'pip': '勾选要放入小窗的直播，再选择排列方式。只想看看时，直接点「下一步」。',
    'monitor': '查看主播的监控和录制状态。进入「主播监控设置」可调整规则。',
    'notice': '这里保留本次启动收到的提醒。错过开播消息时，可以来这里查看。',
}


class HelpButton(QPushButton):
    def __init__(self, nav):
        super().__init__(nav)
        self.setProperty('customControlSurface', True)
        self.setFixedHeight(44)
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, event):
        view = self.parentWidget().nav
        option = QStyleOptionViewItem()
        option.initFrom(self)
        option.font = view.font()
        option.rect.setWidth(view.viewport().width())
        with QPainter(self) as painter:
            view.itemDelegate().paint_entry(painter, option, 'guide', self.accessibleName())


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
        divider = QFrame(nav)
        divider.setObjectName('SettingsRelatedDivider')
        divider.setFixedHeight(1)
        nav.layout().insertWidget(nav.layout().indexOf(nav.footer), divider)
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
        self.practice = None
        self.destination = None
        self.motion = None
        self.opening_panel = None
        self.travelling = None
        self.panel_ring = None
        self.screens = dict(SCREENS)
        self.screens.update({
            'login': ('快速设置 · 1 / 2', '登录 B 站账号',
                      '登录后可以导入关注。登录状态仅保存在验收版，日常版不受影响。',
                      [('connect', '登录 B 站'), ('invite', '暂不登录')]),
            'import': ('快速设置 · 2 / 2', '导入关注',
                       '可以选几位喜欢的主播放到关注列表里。没人开播时，关注栏会临时显示两位虚拟主播，供你练习。',
                       [('choose', '选择关注'), ('invite', '跳过')]),
            'invite': ('准备就绪', '要看看怎么用吗？',
                       '可以亲手试试高亮的功能，也可以直接下一步。操作会在验收版生效。没人开播时，可以用虚拟主播练习。',
                       [('overview', '开始导览  ›'), ('home', '自己探索')]),
        })
        if replay:
            actions = [('overview', '从头观看'), ('login', '快速设置'), ('home', '关闭')]
            self.screens['welcome'] = ('使用指南', '新手导览',
                                       '可以试用高亮的真实功能，也可以直接下一步。操作会在验收版生效。没人开播时，可以用虚拟主播练习。',
                                       actions)
        super().__init__(host)
        self.divider = GuideDivider(self)
        self.motion_elapsed = QElapsedTimer()
        self.motion_clock = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self.motion_clock.timeout.connect(self.advance_motion)
        self.steps['clear']['title'] = '移除画面'
        self.original_steps = self.steps.copy()
        theme.signals().changed.connect(self.sync_theme)
        self.tracker = QTimer(self, interval=250)
        self.tracker.timeout.connect(self.refresh_targets)
        if replay:
            last = host.state.get('guide_step')
            if last in self.steps:
                actions.insert(0, (last, '继续上次'))
                self.go('welcome')
        QApplication.instance().installEventFilter(self)

    def align_to_host(self):
        area = self.host.centralWidget()
        self.setGeometry(QRect(area.mapToGlobal(QPoint()), area.size()))
        self.refresh_targets()

    def sync_theme(self):
        self.dark = not theme.is_light()
        self.palette_for_demo(False)
        self.stage.overlay.update()

    def refresh_targets(self):
        if not self.stage.step:
            return
        anchors = self.host_anchors()
        if anchors != self.stage.anchors:
            self.stage.anchors = anchors
            self.stage.arrange()
            self.stage.overlay.update()
            self.position()

    def host_anchors(self):
        if self.practice:
            self.practice.sync()
        anchors = host_anchors(self.host, self.page, self.practice)
        if self.page == 'divider':
            anchors['divide'] = self.divider.sync()
        return anchors

    def sync_instruction(self):
        anchors = self.stage.anchors
        default = self.stage.step['body']
        if self.page == 'divider' and anchors['divide'].isEmpty():
            default = '当前布局没有可调整的分隔线。可以返回布局预设选择「左右两分」，或直接点「下一步」。'
        if self.practice:
            default = self.practice.instruction(self.page, default)
        if 'flyout' in anchors:
            default = PANEL_HINTS.get(self.page, default)
        body = next((text for key, text in OPEN_CONTROLS.items() if key in anchors),
                    default)
        copy = self.card.findChild(QLabel, 'copy')
        content = f'<div style="line-height:155%">{body}</div>'
        if copy.text() != content:
            copy.setText(content)
            self.card.adjustSize()
        # 独立工具窗和菜单在主遮罩上方，描边跟随面板内的操作位置。
        target = next((anchors[k] for k in PANEL_TARGETS if k in anchors), None)
        if not target:
            self.remove_panel_ring()
            return
        panel = guide_panel(self.host, self.page)
        if self.panel_ring is None:
            self.panel_ring = QFrame(panel)
            self.panel_ring.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.panel_ring.setStyleSheet('QFrame {background: transparent; border: 2px solid #00ade5; border-radius: 9px;}')
        origin = panel.mapFromGlobal(self.host.centralWidget().mapToGlobal(target.topLeft()))
        self.panel_ring.setGeometry(QRect(origin, target.size()).adjusted(-3, -3, 3, 3))
        self.panel_ring.show()
        self.panel_ring.raise_()

    def remove_panel_ring(self):
        if self.panel_ring is not None:
            self.panel_ring.hide()
            self.panel_ring.deleteLater()
            self.panel_ring = None

    def panel_click(self, event):
        # Qt.Popup 会把面板外的按下事件交给弹窗，工具窗也可能吞掉它。
        # 只接管落在当前可见导览按钮上的一次左击，其他点击照常处理。
        card = self.travelling or self.card
        if event.button() != Qt.LeftButton or not card or self.menu.isVisible():
            return False
        button = card.childAt(card.mapFromGlobal(event.globalPosition().toPoint()))
        if not isinstance(button, QPushButton) or not button.isEnabled():
            return False
        panel = guide_panel(self.host, self.page)
        if not panel or not panel.isVisible() or self.page == 'add':
            return False
        if panel.windowType() == Qt.Popup:
            panel.setAttribute(Qt.WA_NoMouseReplay)
        panel.close()
        button.click()
        return True

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.MouseButtonPress and 'flyout' in self.stage.anchors:
            return self.panel_click(event)
        if (kind == QEvent.ShowToParent and isinstance(watched, QWidget) and watched.isWindow()
                and watched is guide_panel(self.host, self.page)):
            # 布局面板等在 showEvent 中注册了自己的外部点击过滤器。
            QApplication.instance().installEventFilter(self)
            if watched is self.opening_panel:
                # 系统主题在 Show 时重新应用弹窗圆角。
                self.update_mask()
        if kind not in (QEvent.Resize, QEvent.Move, QEvent.Show, QEvent.Hide, QEvent.EnabledChange):
            return False
        if watched is self.menu:
            if kind in (QEvent.Show, QEvent.Hide):
                self.update_mask()
        elif watched is self.host or watched is self.host.centralWidget():
            if kind in (QEvent.Resize, QEvent.Move, QEvent.Show):
                self.align_to_host()
        elif self.stage.transparent and self.stage.step and isinstance(watched, QWidget):
            if kind == QEvent.EnabledChange and self.page == 'clear':
                menu = self.host.wall_removal.menu
                if menu and watched in (menu.remove_button, menu.undo_button):
                    self.refresh_targets()
            elif watched.isWindow():
                if self.page in ('layout', 'split'):
                    if watched.objectName() == 'LayoutPicker':
                        self.refresh_targets()
                elif watched is guide_panel(self.host, self.page):
                    self.refresh_targets()
        return False

    def reveal_panel(self, bounds):
        # 沿气泡离开的方向展开弹窗，避免首帧跳到远端或压住按钮。
        panel = self.opening_panel
        if not isValid(panel):
            return bounds
        card = self.card.geometry().adjusted(-12, -12, 12, 12)
        dest = QRect(self.destination, self.card.size())
        visible = QRect(bounds)
        if dest.left() > bounds.right():
            visible.setRight(min(bounds.right(), card.left() - 1))
        elif dest.right() < bounds.left():
            visible.setLeft(max(bounds.left(), card.right() + 1))
        elif dest.top() > bounds.bottom():
            visible.setBottom(min(bounds.bottom(), card.top() - 1))
        else:
            visible.setTop(max(bounds.top(), card.bottom() + 1))
        if visible == bounds:
            self.restore_panel()
        else:
            origin = self.stage.mapFromGlobal(panel.mapToGlobal(QPoint()))
            # Qt 将空蒙版解释为整个窗口可见。
            clip = QRegion(visible.translated(-origin))
            if not self.panel_shape.isEmpty():
                clip &= self.panel_shape
            panel.setMask(clip if not clip.isEmpty() else QRegion(-2, -2, 1, 1))
        return visible

    def restore_panel(self):
        panel, self.opening_panel = self.opening_panel, None
        if panel is not None and isValid(panel):
            panel.setMask(self.panel_shape)

    def update_mask(self):
        # 让高亮区域的鼠标、滚轮和拖放直接交给下方的原生控件。
        if not self.stage.step or self.page == 'overview':
            self.clearMask()
            return
        mask = QRegion(self.rect())
        # 放行可选卡片、悬停唤出的控制栏、来源选择器和原生弹窗。
        for key, rect in self.stage.r.items():
            if key == 'flyout' and self.opening_panel is not None:
                rect = self.reveal_panel(rect)
            if key.startswith(('live', 'drop')) or key in ('flyout', 'tray', 'player'):
                mask -= QRegion(rect)
        # 保留描边，避免整块放行时连按钮的高亮一起裁掉。
        for key in self.stage.overlay_highlights():
            rect = self.stage.r[key]
            if 'player' in self.stage.r or key == 'choices':
                mask |= QRegion(rect.adjusted(-5, -5, 5, 5))
            mask -= QRegion(rect.adjusted(2, 2, -2, -2))
        mask |= QRegion(self.card.geometry().adjusted(-16, -12, 16, 18))
        if self.menu.isVisible():
            mask |= QRegion(self.menu.geometry())
        if mask != self.mask():
            self.setMask(mask)

    def reveal_card(self):
        if self.travelling:
            self.travelling.hide()
            self.travelling.deleteLater()
            self.travelling = None
            self.card.show()

    def move_frame(self, point):
        # 旧页跟着移动。接近目标才换文字，连点时始终只保留屏幕上的这一张。
        if self.travelling:
            if (self.destination - point).manhattanLength() <= 36:
                self.reveal_card()
            else:
                self.travelling.move(point)
        self.update_mask()

    def stop_motion(self):
        self.restore_panel()
        if self.motion:
            self.motion_clock.stop()
            self.motion.stop()
            self.motion.deleteLater()
            self.motion = None

    def advance_motion(self):
        # 与画面控制栏一样，用界面定时器推进，避免共享动画时钟停住时一直显示旧页。
        duration = self.motion.duration()
        elapsed = self.motion_elapsed.elapsed() + self.motion_clock.interval()
        self.motion.setCurrentTime(min(elapsed, duration))
        if elapsed >= duration:
            self.stop_motion()

    def position(self):
        if not self.card:
            return
        if not self.stage.step:
            self.destination = None
            super().position()
            self.update_mask()
            return
        previous = self.destination
        self.sync_instruction()
        dest = card_position(self.stage, self.card.size(), previous)
        turning = self.start_point is not None
        start = self.start_point if turning else self.card.pos()
        self.start_point = None
        panel = self.stage.r.get('flyout', QRect())
        path = QRect(start, self.card.size()).united(QRect(dest, self.card.size()))
        blocked = path.intersects(panel)
        if self.motion:
            if dest == previous and (not blocked or self.opening_panel is not None):
                self.update_mask()
                return
            self.stop_motion()
        self.destination = dest
        if blocked and start != dest and not QRect(dest, self.card.size()).intersects(panel):
            popup = guide_panel(self.host, self.page)
            if popup is not None:
                self.opening_panel = popup
                self.panel_shape = popup.mask()
        if (blocked and self.opening_panel is None) or (turning and dest == start):
            start = dest
            for dy in (14, -14):
                box = QRect(dest + QPoint(0, dy), self.card.size())
                if self.stage.rect().contains(box) and not box.intersects(panel):
                    start = box.topLeft()
                    break
        if not turning or (dest - start).manhattanLength() <= 36:
            self.reveal_card()
        if dest == start:
            self.card.move(dest)
        else:
            self.card.move(start)
            self.motion = QPropertyAnimation(self.card, b'pos', self.card)
            opening = self.opening_panel is not None
            duration = 196 if turning and not blocked else 104
            self.motion.setDuration(160 if opening else duration)
            self.motion.setEasingCurve(QEasingCurve.InOutQuad if opening else QEasingCurve.OutQuad)
            self.motion.setStartValue(start)
            self.motion.setEndValue(dest)
            self.motion.valueChanged.connect(self.move_frame)
            self.motion.start()
            self.motion.pause()
            self.motion_elapsed.start()
            self.motion_clock.start()
            self.advance_motion()
        self.update_mask()

    def finish_motion(self):
        if self.motion:
            self.motion.setCurrentTime(self.motion.duration())
            self.stop_motion()

    def toggle_menu(self):
        self.finish_motion()
        super().toggle_menu()

    def go(self, page):
        if self.page == 'divider':
            self.divider.cancel()
            self.divider.hide()
        if self.page == 'add' and page != 'add':
            self.close_add_hint()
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
        self.menu.hide()
        self.stop_motion()
        self.start_point = self.card.pos() if self.card else None
        if teaching and self.page in self.steps and not self.travelling:
            self.travelling, self.card = self.card, None
        elif not teaching:
            self.reveal_card()
        self.remove_panel_ring()
        if not teaching or self.steps[page]['chapter'] < 3:
            self.end_practice()
        if teaching:
            step = self.original_steps[page]
            if page in ('double', 'drag') or self.practice:
                live = any(room.get('live') for room in self.host.sidebar.rooms())
                if live or any(t.room.get('live') or t._player_active for t in self.host.wall.visible_tiles()):
                    self.end_practice()
                elif not self.practice:
                    self.practice = PracticeRooms(self)
            if self.practice and page != 'full':
                self.practice.zoom = None
            self.steps[page] = dict(step, body=PRACTICE.get(page, step['body']))
            self.tracker.start()
        elif self.page in self.steps:
            self.tracker.stop()
        if teaching or page == 'end':
            self.host.state['guide_step'] = page if teaching else ''
            self.host._save_timer.start()
        super().go(page)
        if self.travelling:
            self.card.hide()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.divider.drag:
            self.divider.cancel()
            return
        if event.key() == Qt.Key_Escape and self.practice and self.practice.zoom and not self.menu.isVisible():
            self.practice.toggle_zoom(self.practice.zoom)
            return
        if (event.key() == Qt.Key_Escape and self.page == 'full' and
                not self.menu.isVisible() and self.host._fullscreen_tile is not None):
            self.host._exit_fullscreen()
            return
        super().keyPressEvent(event)

    def end_practice(self):
        if self.practice:
            self.practice.dispose()
            self.practice = None

    def close_add_hint(self):
        self.remove_panel_ring()
        editor = getattr(self.host.sidebar, 'room_add_panel', None)
        if editor is not None and editor.isVisible() and not editor.busy and not editor.entry.toPlainText():
            editor.close_editor()

    def closeEvent(self, event):
        self.divider.cancel()
        if self.page == 'add':
            self.close_add_hint()
        QApplication.instance().removeEventFilter(self)
        self.end_practice()
        self.stop_motion()
        self.remove_panel_ring()
        self.tracker.stop()
        self.host.guide = None
        super().closeEvent(event)
