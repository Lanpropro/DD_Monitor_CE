"""Developer-only motion lab. Never writes application preferences."""
import time
from importlib.util import find_spec

from PySide6.QtCore import QTimer, Qt, QSize, QSignalBlocker
from PySide6.QtGui import QFont, QIcon, QPen
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QScrollArea, QStackedWidget, QSlider, QSpinBox, QVBoxLayout, QWidget)
from ddm import motion, theme, motion_profile as profile
from ddm.dock_feedback import attach, icon_color
from ddm.sidebar_navigation import NavigationButton
from ddm.sidebar_widgets import AppearanceButton
from ddm.ui import ActionButton, SegmentedControl
from dev.control_library import isolate
from dev.control_library.gallery import Gallery
from dev.control_library.icon_library import IconLibrary
from dev.control_library.index import MOTION, RELATED
from .catalog import GROUPS, NAMES, LABELS, UNITS, CURVE_NAMES, Library, duration, progress
from .samples import Sample
from .view import View


def label(text, kind='caption'):
    item = QLabel(text)
    item.setObjectName(kind)
    return item


def button(text, handler, kind='button', check=False):
    item = ActionButton(text)
    item.setObjectName('PrimaryButton' if kind == 'primary' else 'PickerTab' if check else 'IconButton')
    item.setCheckable(check)
    item.clicked.connect(handler)
    item.setCursor(Qt.PointingHandCursor)
    return item


def line(layout, *items):
    box = QHBoxLayout()
    box.setSpacing(7)
    for item in items:
        if item is None:
            box.addStretch()
        else:
            box.addWidget(item)
    layout.addLayout(box)


def column(kind, margin=16):
    frame = QFrame()
    frame.setObjectName(kind)
    box = QVBoxLayout(frame)
    box.setContentsMargins(margin, margin, margin, margin)
    box.setSpacing(12)
    return frame, box


class WindowAction(NavigationButton):
    def _paint_icon(self, painter):
        painter.setPen(QPen(icon_color(self), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if self.kind == 'minimize':
            painter.drawLine(-6, 0, 6, 0)
        elif self.window().isMaximized():
            painter.drawRoundedRect(-6, -3, 9, 9, 1, 1)
            painter.drawLine(-3, -6, 6, -6)
            painter.drawLine(6, -6, 6, 3)
        else:
            painter.drawRoundedRect(-6, -6, 12, 12, 1, 1)


HAS_CHROME = find_spec('ddm.window_chrome') is not None
if HAS_CHROME:
    from ddm.window_chrome import WindowTitleBar

    class LabTitleBar(WindowTitleBar):
        def __init__(self, window):
            super().__init__(window)
            self.row.removeWidget(self.close_button)
            self.close_button.hide()
            self.close_button.deleteLater()
            self.close_button = NavigationButton('关闭窗口', 'close', self)
            self.close_button.clicked.connect(window.close)
            self.row.addWidget(self.close_button)
            self.row.insertWidget(2, window.theme_button)

        def _button(self, symbol, name, action):
            button = WindowAction(name, 'minimize' if symbol == '−' else 'maximize', self)
            button.clicked.connect(action)
            self.row.insertWidget(self.row.count() - 1, button)
            return button


class Lab(QMainWindow):
    def __init__(self, library=None, *, controls=False):
        super().__init__()
        isolate(QApplication.instance())
        self.library = library or Library()
        self.setWindowTitle('DD监控室CE  ·  控件库、图标库与动效实验室')
        logo = profile.DIRECTORY.parents[1] / 'assets' / 'logo.svg'
        self.setWindowIcon(QIcon(str(logo)))
        self.resize(1340, 826)
        self.setMinimumSize(1010, 660)
        self.light = False
        self.reverse = False
        self.timer = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.drafts = {}
        self.key = None
        self.elapsed = 0.
        self.preview = QWidget(self, Qt.Tool)
        self.preview.setFixedSize(420, 320)
        self.native = None
        root, shell = column('shell', 20)
        self.setCentralWidget(root)
        self.theme_button = AppearanceButton(self)
        self.theme_button.setObjectName('NavigationButton')
        self.theme_button.setFixedSize(34, 34)
        self.theme_button.setAccessibleName('切换深浅色')
        self.theme_button.setProperty('dockMotion', 'appearance')
        attach(self.theme_button)
        self.title_bar = None
        if HAS_CHROME:
            self.setWindowFlag(Qt.FramelessWindowHint)
            self.setProperty('appWindowChrome', True)
            self.title_bar = LabTitleBar(self)
            self.setMenuWidget(self.title_bar)
        self.theme_button.clicked.connect(lambda: self.toggle_theme(not self.light))
        self.ab = button('A / B 对比', self.toggle_ab, check=True)
        brand = label('', 'brand')
        brand.setPixmap(self.windowIcon().pixmap(32, 32))
        self.tabs = SegmentedControl([('controls', '控件库'), ('icons', '图标库'), ('motion', '动效实验室')],
                                     'controls' if controls else 'motion')
        self.tabs.setFixedWidth(348)
        self.related = button('查看对应控件', self.open_control)
        line(shell, brand, label('DD 监控室 CE', 'hero'), self.tabs, None,
             self.related, self.ab)
        if self.title_bar is None:
            shell.itemAt(0).layout().addWidget(self.theme_button)
        self.pages = QStackedWidget()
        shell.addWidget(self.pages, 1)
        self.gallery = Gallery()
        self.sources = {effect: key for key, items in RELATED.items() for effect in items}
        for key, effect in MOTION.items():
            self.sources.setdefault(effect, key)
        self.gallery.motionRequested.connect(self.open_motion)
        self.pages.addWidget(self.gallery)
        self.icons = IconLibrary()
        self.icons.compareRequested.connect(self.open_icon)
        self.pages.addWidget(self.icons)
        self.motion_page = QWidget()
        self.pages.addWidget(self.motion_page)
        body = QHBoxLayout(self.motion_page)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(14)

        left, nav = column('panel', 12)
        left.setFixedWidth(205)
        body.addWidget(left)
        line(nav, label('动效目录', 'h2'), None, label(str(len(NAMES)), 'count'))
        search = QLineEdit()
        self.search = search
        search.setPlaceholderText('搜索动效')
        nav.addWidget(search)
        self.listing = QListWidget()
        self.listing.setObjectName('SettingsNav')
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.listing.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        nav.addWidget(self.listing)
        self.index = {}
        for group, items in GROUPS.items():
            title = QListWidgetItem(group, self.listing)
            title.setFlags(Qt.NoItemFlags)
            title.setSizeHint(QSize(150, 35))
            title.setFont(QFont('Microsoft YaHei UI', 9, QFont.DemiBold))
            for key in items.split()[::2]:
                row = QListWidgetItem(NAMES[key], self.listing)
                row.setSizeHint(QSize(150, 36))
                row.setData(Qt.UserRole, key)
                self.index[key] = row
        search.textChanged.connect(self.filter)
        self.listing.currentItemChanged.connect(self.select)

        center, box = column('panel', 14)
        body.addWidget(center, 1)
        self.heading = label('', 'hero')
        self.state = label('', 'sub')
        line(box, self.heading, None, self.state, button('原尺寸窗口', self.open_native))
        self.a, self.b = View('A    实装默认'), View('B    当前参数')
        self.a.hide()
        lanes = QHBoxLayout()
        lanes.setSpacing(3)
        lanes.addWidget(self.a, 1)
        lanes.addWidget(self.b, 1)
        box.addLayout(lanes, 1)
        self.scrub = QSlider(Qt.Horizontal)
        self.scrub.setRange(0, 1000)
        self.scrub.setAccessibleName('预览时间轴')
        self.scrub.sliderPressed.connect(self.pause)
        self.scrub.valueChanged.connect(self.seek)
        box.addWidget(self.scrub)
        self.play_btn = button('播放', self.play, 'primary')
        self.back = button('反向', self.backwards, check=True)
        self.loop = button('循环', self.enable_loop, check=True)
        self.speed = QComboBox()
        for v in (.1, .25, .5, 1, 2):
            self.speed.addItem(f'{v}×', v)
        self.speed.setCurrentIndex(3)
        self.clock = label('', 'sub')
        line(box, button('起点', self.rewind), self.play_btn, self.back, self.loop, self.speed, None, self.clock)
        self.hint = label('', 'hint')
        self.hint.setWordWrap(True)
        self.hint.setMinimumHeight(54)
        box.addWidget(self.hint)

        right, inspector = column('panel', 16)
        right.setFixedWidth(282)
        body.addWidget(right)
        line(inspector, label('参数', 'h2'), None, button('恢复默认', self.reset))
        self.controls = QScrollArea()
        self.controls.setFrameShape(QFrame.NoFrame)
        self.controls.setWidgetResizable(True)
        self.controls.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inspector.addWidget(self.controls, 1)
        inspector.addWidget(label('场景预设', 'h2'))
        self.presets = QComboBox()
        self.presets.setEditable(True)
        self.presets.lineEdit().setPlaceholderText('输入名称或选择已有预设')
        self.presets.lineEdit().setMaxLength(40)
        self.presets.setInsertPolicy(QComboBox.NoInsert)
        self.presets.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        inspector.addWidget(self.presets)
        self.presets.activated.connect(self.load_preset)
        line(inspector, button('保存预设', self.save), button('载入预设', self.load_preset))
        self.apply_button = button('应用到开发版', self.apply, 'primary')
        inspector.addWidget(self.apply_button)
        self.rollback = button('撤销本场景应用', self.restore)
        inspector.addWidget(self.rollback)
        self.status = label('预览不会改动开发版。应用后请重启根 run.cmd。', 'hint')
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(64)
        inspector.addWidget(self.status)
        self.setStyleSheet(style())
        self.listing.setCurrentItem(self.index['genie'])
        self.tabs.valueChanged.connect(self.switch_page)
        self.switch_page(self.tabs.value())

    def switch_page(self, page):
        playing = page == 'motion'
        self.ab.setVisible(playing)
        self.related.setVisible(playing and self.key in self.sources)
        if playing:
            self.pages.setCurrentWidget(self.motion_page)
            self.restart()
            return
        self.pause()
        self.preview.hide()
        self.pages.setCurrentWidget(self.icons if page == 'icons' else self.gallery)
        if page == 'controls' and self.gallery.stage.widget() is None:
            self.gallery.refresh()

    def open_icon(self, name):
        self.gallery.search.clear()
        if self.gallery.key == 'lucide-bar':
            self.gallery.refresh()
        else:
            self.gallery.show_scene('lucide-bar')
        self.tabs.setValue('controls')
        self.gallery.stage.widget().preview_icon(name)

    def open_motion(self, key):
        self.search.clear()
        if self.key == key:
            self.rebuild()
        else:
            self.listing.setCurrentItem(self.index[key])
        self.tabs.setValue('motion')

    def open_control(self):
        key = self.gallery.key
        if MOTION.get(key) != self.key and self.key not in RELATED.get(key, ()):
            key = self.sources[self.key]
        self.gallery.search.clear()
        self.gallery.show_scene(key)
        self.tabs.setValue('controls')
        self.gallery.effects.setCurrentIndex(self.gallery.effects.findData(self.key))

    def filter(self, query):
        for i in range(self.listing.count()):
            item = self.listing.item(i)
            key = item.data(Qt.UserRole)
            item.setHidden(bool(query) and (not key or query.lower() not in (key+' '+item.text())))

    def select(self, row, previous=None):
        if not row or not row.data(Qt.UserRole):
            return
        self.pause()
        self.key = row.data(Qt.UserRole)
        self.related.setVisible(self.key in self.sources and self.tabs.value() == 'motion')
        self.base = profile.DEFAULTS[self.key]
        self.heading.setText(NAMES[self.key])
        self.reverse = False
        self.back.setChecked(False)
        self.status.setText('只预览当前场景。应用后请重启根 run.cmd。')
        try:
            applied = self.library.applied().get(self.key, {})
            self.values = self.drafts.setdefault(self.key, {**self.base, **applied})
            self.refresh_presets()
            if applied:
                self.status.setText('此场景已有开发版参数，可调整或撤销。')
        except (OSError, ValueError, RecursionError) as exc:
            self.values = self.drafts.setdefault(self.key, dict(self.base))
            self.status.setText(str(exc))
        self.apply_button.setEnabled(self.key != 'swap')
        self.rollback.setEnabled(self.key != 'swap')
        self.hint.setText(HINTS.get(self.key, '使用 Qt 原生控件与示例数据。暂停后拖动时间轴，或开启对比查看同一时刻的差异。'))
        if self.key == 'swap':
            self.status.setText('仅保存为实验预设。播放器仍使用原有秒切。')
        elif self.key == 'refresh':
            if not find_spec('ddm.plugin_action_ui'):
                self.status.setText('此分支未接入插件刷新按钮，仅可试验及保存。')
                self.apply_button.setEnabled(False)
                self.rollback.setEnabled(False)
        self.rebuild()
        self.parameters()
        self.restart()

    def rebuild(self):
        key = self.gallery.key
        self.source = key if MOTION.get(key) == self.key else self.sources.get(self.key)
        self.b.build(self.key, self.light, self.source)
        if self.ab.isChecked():
            self.a.build(self.key, self.light, self.source)
        if self.preview.isVisible():
            self.build_native()

    def build_native(self):
        if self.native:
            self.native.hide()
            self.native.deleteLater()
        self.native = Sample(self.key, self.light, self.source)
        self.native.setParent(self.preview)
        self.preview.setWindowTitle('B  ·  '+NAMES[self.key]+'  /  原尺寸')
        self.native.show()

    def open_native(self):
        self.build_native()
        self.preview.show()
        self.preview.raise_()
        self.restart()

    def toggle_theme(self, light):
        self.light = light
        self.gallery.clear()
        theme.apply('light' if light else 'dark')
        self.theme_button.refresh_theme()
        self.icons.refresh_theme()
        self.setStyleSheet(style())
        if self.tabs.value() == 'controls':
            self.gallery.refresh()
        self.rebuild()
        self.paint_time()

    def toggle_ab(self, checked):
        self.a.setVisible(checked)
        if checked:
            self.a.build(self.key, self.light, self.source)
        self.restart()

    def parameters(self):
        frame, form = column('form', 0)
        form.setSpacing(10)
        self.inputs = {}
        for key, value in self.values.items():
            if key == 'curve':
                form.addWidget(label('运动曲线'))
                combo = QComboBox()
                combo.addItems(CURVE_NAMES)
                combo.setCurrentIndex(value)
                combo.currentIndexChanged.connect(lambda i: self.adjust('curve', i))
                form.addWidget(combo)
                self.inputs[key] = combo
                continue
            slider, number = QSlider(Qt.Horizontal), QSpinBox()
            name = '展开时长' if key == 'ms' and 'close' in self.values else LABELS[key]
            for item in (slider, number):
                item.setRange(*profile.LIMITS[key])
                item.setAccessibleName(name)
                item.setValue(value)
            number.setSuffix(UNITS.get(key, ' ms'))
            number.setFixedWidth(105)
            number.setKeyboardTracking(False)
            slider.valueChanged.connect(number.setValue)
            number.valueChanged.connect(slider.setValue)
            number.valueChanged.connect(lambda v, k=key: self.adjust(k, v))
            line(form, label(name), None, number)
            form.addWidget(slider)
            self.inputs[key] = number
        form.addStretch()
        self.controls.setWidget(frame)

    def adjust(self, key, value):
        fraction = self.elapsed / self.length()
        self.values[key] = value
        self.elapsed = fraction*self.length()
        if not self.timer.isActive() and fraction in (0,1) and motion.enabled():
            self.restart()
        else:
            self.paint_time()

    def length(self):
        length = duration(self.key, self.values, self.reverse)
        if self.ab.isChecked():
            length = max(length, duration(self.key, self.base, self.reverse))
        return length

    def paint_time(self):
        total = self.length()
        if self.ab.isChecked():
            self.a.seek(self.base, self.elapsed, self.reverse)
        self.b.seek(self.values, self.elapsed, self.reverse)
        if self.preview.isVisible() and self.native:
            self.native.seek(progress(self.key, self.values, self.elapsed, self.reverse), self.values)
        with QSignalBlocker(self.scrub):
            self.scrub.setValue(round(1000*self.elapsed/total))
        self.clock.setText(f'{round(self.elapsed)} / {total} ms')
        self.state.setText(('播放中' if self.timer.isActive() else '已暂停') + f'    {round(100*self.elapsed/total)}%')

    def seek(self, value):
        self.pause()
        self.elapsed = self.length()*value/1000
        self.paint_time()

    def pause(self):
        self.timer.stop()
        self.play_btn.setText('播放')

    def rewind(self):
        self.reverse = False
        self.back.setChecked(False)
        self.seek(0)

    def play(self):
        if self.timer.isActive():
            self.pause()
        else:
            if self.elapsed >= self.length():
                self.elapsed = 0.
            self.last = time.monotonic()
            self.play_btn.setText('暂停')
            self.timer.start()
        self.paint_time()

    def restart(self):
        self.pause()
        self.elapsed = 0.
        if motion.enabled():
            self.play()
        else:
            self.seek(500)

    def backwards(self, checked):
        ratio = self.elapsed / self.length()
        self.reverse = checked
        self.elapsed = (1-ratio)*self.length()
        if not self.timer.isActive():
            self.play()
        else:
            self.paint_time()

    def enable_loop(self, checked):
        if checked and not self.timer.isActive():
            self.play()

    def tick(self):
        now = time.monotonic()
        self.elapsed += (now-self.last)*1000*self.speed.currentData()
        self.last = now
        if self.elapsed >= self.length():
            self.elapsed = self.length()
            if self.loop.isChecked():
                self.reverse = not self.reverse
                self.back.setChecked(self.reverse)
                self.elapsed = 0.
            else:
                self.pause()
        self.paint_time()

    def refresh_presets(self, selected=''):
        self.presets.clear()
        self.presets.addItems(self.library.names(self.key))
        self.presets.setCurrentText(selected)

    def save(self):
        name = self.presets.currentText().strip()
        try:
            if name in self.library.names(self.key):
                if QMessageBox.question(self, '保存预设', f'覆盖预设「{name}」？') != QMessageBox.Yes:
                    return
            self.library.save(self.key, name, self.values)
            self.refresh_presets(name)
            self.status.setText('已保存本机预设「'+name+'」。')
        except (OSError, ValueError, RecursionError) as exc:
            self.status.setText(str(exc))

    def load_preset(self):
        try:
            self.replace(self.library.load(self.key, self.presets.currentText()))
            self.status.setText('已载入预设。点击应用后才会改变开发版。')
        except (OSError, ValueError, KeyError, RecursionError):
            self.status.setText('请先选择有效的本机预设。')

    def replace(self, values):
        self.values = self.drafts[self.key] = dict(values)
        self.parameters()
        self.restart()

    def reset(self):
        self.replace(self.base)
        self.status.setText('预览已恢复默认。已应用的参数保持不变。')

    def apply(self):
        try:
            self.library.apply(self.key, self.values)
            self.status.setText('已写入开发版。关闭软件后，重新运行根 run.cmd 生效。')
        except (OSError, ValueError, RecursionError) as exc:
            self.status.setText(str(exc))

    def restore(self):
        self.replace(self.base)
        self.apply()

    def closeEvent(self, event):
        self.pause()
        self.gallery.clear()
        self.preview.close()
        super().closeEvent(event)

HINTS = {
    'genie': '与设置窗口共用神灯分片算法。此处展示展开上限，实装会根据预热耗时缩短。毛玻璃和交接需在日常版核对。',
    'swap': 'Qt 弹簧试样，仅供比较与保存。不会改变实际播放器的位置交换方式。',
    'segment': '使用实际分段控件和弹簧步进。开发版需开启分段滑动动效，时间轴显示两倍响应时间。',
    'refresh': '每步旋转 30°，预览一圈。需要日常版的插件刷新按钮，旧分支使用 Qt 刷新图标试样。',
    'alert': '按真实开播提醒的四段时长同步绘制水滴、涟漪和气泡。拖动时间轴可以停在任意阶段。',
    'theme': '使用实装的波纹裁剪路径。切换使用示例页面，真实视频区域和桌面合成需在日常版核对。',
}


def style():
    # Keep all application control selectors, fonts and paint handlers intact.
    return f"""
    #shell {{background:{theme.BG}}}
    #panel {{background:{theme.SIDEBAR};border:1px solid {theme.BORDER};border-radius:14px}}
    #form {{background:{theme.SIDEBAR}}}
    #stage {{background:{theme.BG};border-radius:10px}}
    #hero {{font-size:20px;font-weight:700}}
    #h2 {{font-size:16px;font-weight:600}}
    #sub, #hint {{color:{theme.TEXT2};font-size:12px}}
    #hint {{background:{theme.CONTENT};border-radius:9px;padding:9px}}
    #count {{color:{theme.ACCENT};background:{theme.ACCENT_SOFT};border-radius:8px;padding:5px 10px}}
    """
