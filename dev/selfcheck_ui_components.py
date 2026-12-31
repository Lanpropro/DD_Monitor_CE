"""Shared component imports, original identities and settings integration; no user data."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget
from ddm import config, theme, ui


class ComponentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_lightweight_imports_do_not_load_player_browser_or_app(self):
        code = '''
import sys
from ddm.ui import (ActionButton, Avatar, AnimatedDialog, TileButton, VolumeButton,
                    RecordingButton, SidebarToggleButton, PauseButton, RefreshButton,
                    DanmakuToggleButton, ElidedLabel, BarIconButton, NavigationButton, ToggleSwitch,
                    SegmentedControl, SelectControl, SettingsSurface, DisclosureButton, SettingsProgressBar,
                    LoadingPlaceholder)
assert not any(name in sys.modules for name in (
    'ddm.widgets', 'ddm.player', 'ddm.app', 'ddm.dialogs',
    'PySide6.QtWebEngineWidgets', 'mpv'))
'''
        result = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_loading_placeholder_is_centered_and_only_animates_while_visible(self):
        from PySide6.QtCore import QTimeLine
        from PySide6.QtWidgets import QStackedWidget

        stack = QStackedWidget()
        self.addCleanup(stack.close)
        loading = ui.LoadingPlaceholder('正在加载外观…')
        stack.addWidget(loading)
        stack.addWidget(QWidget())
        clock = loading.ring.timeline
        self.assertEqual(clock.state(), QTimeLine.NotRunning)
        with patch('ddm.motion.enabled', return_value=True):
            stack.show()
            for width in (640, 180):
                stack.resize(width, 240)
                self.app.processEvents()
                self.assertTrue(loading.label.isVisible())
                self.assertLessEqual(abs(loading.ring.geometry().center().x() - loading.rect().center().x()), 1)
                bounds = loading.ring.geometry().united(loading.label.geometry())
                self.assertLessEqual(abs(bounds.center().y() - loading.rect().center().y()), 1)
            self.assertEqual(clock.state(), QTimeLine.Running)
            before = loading.ring.grab().toImage()
            clock.setCurrentTime(clock.duration() // 2)
            self.assertNotEqual(before, loading.ring.grab().toImage())
            stack.setCurrentIndex(1)
            self.assertEqual(clock.state(), QTimeLine.NotRunning)
        with patch('ddm.motion.enabled', return_value=False):
            stack.setCurrentWidget(loading)
            loading.setText('正在加载 <B>…')
            self.assertEqual(loading.label.textFormat(), Qt.PlainText)
            self.assertEqual(loading.accessibleName(), loading.label.text())
            self.assertEqual(clock.state(), QTimeLine.NotRunning)

    def test_settings_base_colors_match_light_and_dark_video_reference(self):
        from PySide6.QtWidgets import QLineEdit, QSpinBox
        from ddm.settings_window import SettingsWindow
        references = {
            'light': ('#eeedf4', '#ffffff', '#edecef'),
            'dark': ('#33373b', '#3c4044', '#43444b'),
        }
        try:
            for mode, (background, card_color, control_color) in references.items():
                theme.apply(mode)
                for embedded in (False, True):
                    with self.subTest(mode=mode, embedded=embedded):
                        window = QWidget() if embedded else SettingsWindow()
                        if embedded:
                            window.setProperty('settingsGlassContent', True)
                            window.setProperty('settings_glass_enabled', False)
                            box = QVBoxLayout(window)
                            theme.refresh_theme_properties(window)
                        else:
                            window.set_material({'settings_glass_enabled': False})
                            box = window.body_layout
                        window.setAttribute(Qt.WA_DontShowOnScreen)
                        card = ui.SettingsSurface(window)
                        layout = QVBoxLayout(card)
                        layout.setContentsMargins(18, 24, 18, 24)
                        select = ui.SelectControl(card)
                        select.addItem('自动解码')
                        disclosure = ui.DisclosureButton(card)
                        disclosure.setText('编解码')
                        controls = [select, disclosure, QLineEdit('示例', card), QSpinBox(card)]
                        for control in controls:
                            control.setFocusPolicy(Qt.NoFocus)
                            control.setFixedHeight(theme.CONTROL_HEIGHT)
                            layout.addWidget(control)
                        segment = ui.SegmentedControl((('a', 'A'), ('b', 'B')), parent=card)
                        layout.addWidget(segment)
                        box.addWidget(card)
                        window.resize(480, 420)
                        window.show()
                        for _ in range(4):
                            self.app.processEvents()
                        def pixel(widget, x, y):
                            image = widget.grab().toImage()
                            scale = image.devicePixelRatio()
                            return image.pixelColor(round(x * scale), round(y * scale)).name()
                        if not embedded:
                            self.assertEqual(pixel(window, 4, window.height() // 2), background)
                        self.assertEqual(pixel(card, 10, 10), card_color)
                        for control in controls:
                            self.assertEqual(pixel(control, 5, control.height() // 2), control_color,
                                             type(control).__name__)
                        self.assertEqual(pixel(segment, segment.width() // 2, 2), control_color)
                        before = (window.size(), card.geometry())
                        select.showPopup()
                        select._reveal.setCurrentTime(select._reveal.duration())
                        self.app.processEvents()
                        popup = select.view().window()
                        self.assertEqual(pixel(popup, popup.width() // 2, popup.height() - 6), card_color)
                        self.assertEqual((window.size(), card.geometry()), before)
                        select.hidePopup()
                        outside = QLineEdit('设置外的输入框')
                        outside.resize(240, theme.CONTROL_HEIGHT)
                        app_style = QApplication.instance().styleSheet()
                        self.assertIn('QLineEdit', app_style)
                        self.assertIn('background:transparent', app_style)
                        outside.deleteLater()
                        window.close()
                        window.deleteLater()
                        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        finally:
            theme.apply('dark')

    def test_live_card_shadow_does_not_tint_its_translucent_fill(self):
        from ddm.settings_window import SettingsWindow
        window = SettingsWindow()
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': 0})
        window.resize(360, 270)
        card = ui.SettingsSurface(window)
        card.setGeometry(24, 80, 300, 160)
        try:
            with patch('ddm.settings_window.apply_blur', return_value=True):
                window.show()
                self.app.processEvents()
                colors = []
                for disabled in (False, True):
                    window.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': 0,
                                         'settings_no_shadows': disabled})
                    surface = card.grab().toImage()
                    colors.append(surface.pixelColor(surface.width() // 2, surface.height() // 2))
                self.assertEqual(colors[0], colors[1], 'Only the outside shadow changes')
                self.assertTrue(window._native_glass)
        finally:
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_glass_controls_and_navigation_keep_the_backdrop_visible(self):
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtWidgets import QStyle, QStyleOptionViewItem
        from ddm.settings_navigation import SettingsNavigation
        from ddm.settings_window import SettingsWindow
        from ddm.settings_material import set_segment_motion

        root = SettingsWindow()
        root.setAttribute(Qt.WA_DontShowOnScreen)
        self.addCleanup(theme.apply, theme.mode())
        self.addCleanup(root.deleteLater)
        self.addCleanup(root.close)
        root.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': 0})
        group = ui.DisclosureButton(root)
        group.setText('播放与画质')
        select = ui.SelectControl(root)
        select.addItem('自动')
        segment = ui.SegmentedControl((('a', 'A'), ('b', 'B')), parent=root)
        nav = SettingsNavigation([('general', '常规')], root)
        for control in (group, select, segment, nav):
            root.body_layout.addWidget(control)
        root.resize(500, 560)

        def nav_alpha():
            image = QImage(220, 44, QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            option = QStyleOptionViewItem()
            option.rect = image.rect()
            option.state = QStyle.State_MouseOver | QStyle.State_Enabled
            with QPainter(image) as painter:
                nav.nav.itemDelegate().paint_entry(painter, option, 'general', '常规')
            return image.pixelColor(180, 22).alpha()

        def alpha(widget, x, y):
            image = root.grab().toImage()
            pos = widget.mapTo(root, widget.rect().topLeft())
            scale = image.devicePixelRatio()
            return image.pixelColor(round((pos.x()+x)*scale), round((pos.y()+y)*scale)).alpha()

        with patch('ddm.settings_window.apply_blur', return_value=True):
            root.show()
            for mode in ('dark', 'light'):
                theme.apply(mode)
                self.app.processEvents()
                for control in (group, select):
                    control.setAttribute(Qt.WA_UnderMouse, False)
                    idle = alpha(control, 7, control.height() // 2)
                    control.setAttribute(Qt.WA_UnderMouse, True)
                    hover = alpha(control, 7, control.height() // 2)
                    self.assertTrue(0 < idle < hover < 128, (mode, control, idle, hover))
                self.assertTrue(0 < nav_alpha() < 128)
                for sliding in (False, True):
                    set_segment_motion(root, sliding)
                    self.app.processEvents()
                    self.assertTrue(0 < alpha(segment, segment.width() // 2, 2) < 128)
                    # Sample inside the pill, clear of the centered glyph.
                    self.assertTrue(0 < alpha(segment.buttons['a'], 6, segment.buttons['a'].height() // 2) < 200)
                root._native_glass = False
                self.assertEqual(nav_alpha(), 255)
                self.assertEqual(alpha(select, 7, select.height() // 2), 255)
                root._native_glass = True

    def test_glass_native_fields_and_menu_previews_follow_live_blur(self):
        from PySide6.QtWidgets import (QComboBox, QKeySequenceEdit, QLineEdit, QListWidget,
                                       QPlainTextEdit, QSpinBox, QStyle)
        from ddm.input_menu import InputMenuPreview
        from ddm.settings_window import SettingsWindow
        from ddm.tray_menu import TrayMenuPreview
        from ddm.ui.stepper import StepperControl

        self.addCleanup(theme.apply, theme.mode())
        for mode in ('dark', 'light'):
            theme.apply(mode)
            root = SettingsWindow()
            self.addCleanup(root.deleteLater)
            self.addCleanup(root.close)
            root.setAttribute(Qt.WA_DontShowOnScreen)
            root.setStyleSheet(theme.qss())
            root.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': 0})
            icon = QComboBox()
            icon.addItem(root.style().standardIcon(QStyle.SP_DirIcon), 'A · DD娘1')
            search = QLineEdit()
            search.setObjectName('Search')
            shortcut = QKeySequenceEdit()
            shortcut.setObjectName('ShortcutEdit')
            blocked = QListWidget()
            blocked.setObjectName('BlockedUsersList')
            group = ui.DisclosureButton()
            group.setText('播放与画质')
            group.set_summary('7 / 7')
            controls = (icon, search, shortcut, blocked, QPlainTextEdit(), StepperControl(QSpinBox()),
                        group, TrayMenuPreview(), InputMenuPreview())
            for control in controls:
                control.setFocusPolicy(Qt.NoFocus)
                if isinstance(control, (QListWidget, QPlainTextEdit)):
                    control.setFixedHeight(55)
                root.body_layout.addWidget(control)
            with patch('ddm.settings_window.apply_blur', return_value=True) as blur:
                root.show()
                for active in (True, False, True):
                    blur.return_value = active
                    root._sync_frame()
                    self.app.processEvents()
                    image = root.grab().toImage()
                    scale = image.devicePixelRatio()
                    if active:
                        # Both the category and its count use primary ink over glass.
                        origin = group.mapTo(root, group.rect().topLeft())
                        for start in (10, group.width() - 80):
                            pixels = [image.pixelColor(x, y)
                                      for x in range(round((origin.x()+start)*scale), round((origin.x()+start+44)*scale))
                                      for y in range(round((origin.y()+5)*scale), round((origin.y()+group.height()-5)*scale))]
                            ink = theme.qcolor(theme.TEXT1)
                            self.assertTrue(any(c.alpha() > 220 and abs(c.red()-ink.red()) < 15 for c in pixels))
                    for control in controls:
                        # Avoid icons, rounded corners and the menu's selected row.
                        pos = control.mapTo(root, control.rect().topLeft())
                        x = 5 if isinstance(control, (TrayMenuPreview, InputMenuPreview)) else control.width() // 2
                        alpha = image.pixelColor(round((pos.x()+x)*scale), round((pos.y()+8)*scale)).alpha()
                        with self.subTest(mode=mode, active=active, control=type(control).__name__):
                            if active:
                                self.assertTrue(0 < alpha < 128, alpha)
                            else:
                                self.assertEqual(alpha, 255)
            root.close()

    def test_glass_groups_follow_reference_surface_contrast_in_both_themes(self):
        from PySide6.QtGui import QColor, QImage, QPainter
        from ddm.settings_window import SettingsWindow
        window = SettingsWindow()
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': 68})
        window.resize(360, 270)
        card = ui.SettingsSurface(window)
        card.setGeometry(24, 80, 300, 160)
        try:
            with patch('ddm.settings_window.apply_blur', return_value=True):
                window.show()
                for mode in ('dark', 'light'):
                    theme.apply(mode)
                    self.app.processEvents()
                    surface = window.grab().toImage()
                    composed = QImage(surface.size(), QImage.Format_ARGB32_Premultiplied)
                    composed.fill(QColor('#65686c'))
                    painter = QPainter(composed)
                    painter.drawImage(0, 0, surface)
                    painter.end()
                    ratio = surface.devicePixelRatio()
                    shell = composed.pixelColor(round(12*ratio), round(150*ratio))
                    inside = composed.pixelColor(round(174*ratio), round(150*ratio))
                    if mode == 'dark':
                        self.assertGreater(inside.lightnessF(), shell.lightnessF(),
                                           'The glass group should lift the dark shell, not darken it')
                    else:
                        self.assertLess(inside.lightnessF(), shell.lightnessF())
                    edge = [composed.pixelColor(round(174*ratio), round(y*ratio))
                            for y in (81, 82, 83, 84)]
                    self.assertGreater(max(color.lightnessF() for color in edge), inside.lightnessF(),
                                       'The group retains a fine highlight along its top edge')
                    self.assertEqual(window.property('settings_glass_opacity'), 68)
        finally:
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            theme.apply('dark')

    def test_switch_restores_silent_values_without_emitting_business_signals(self):
        from PySide6.QtTest import QSignalSpy
        switch = ui.ToggleSwitch('Fixture')
        spy = QSignalSpy(switch.toggled)
        try:
            for checked in (True, False, True):
                previous = switch.blockSignals(True)
                switch.setChecked(checked)
                switch.blockSignals(previous)
                self.assertEqual(switch.isChecked(), checked)
                self.assertEqual(switch._position, float(checked))
            self.assertEqual(spy.count(), 0)
            switch.setChecked(False)
            self.assertEqual(spy.count(), 1)
            self.assertEqual(switch._position, 0.)
        finally:
            switch.deleteLater()

    def test_wall_danmaku_switch_paints_confirmed_state_during_same_click(self):
        from PySide6.QtCore import QAbstractAnimation
        from ddm import motion
        from ddm.wall_quick_settings import WallQuickSettingsMenu

        menu = WallQuickSettingsMenu(None)
        menu.setAttribute(Qt.WA_DontShowOnScreen)
        menu.sync_danmaku([False, False])
        menu.show()
        self.app.processEvents()
        switch = menu.danmaku
        applied = []

        def apply(enabled):
            applied.append(enabled)
            menu.sync_danmaku([enabled, enabled])

        menu.danmakuChanged.connect(apply)
        try:
            with patch.object(motion, 'enabled', return_value=True):
                for enabled in (True, False, True, False):
                    before = switch.grab().toImage()
                    QTest.mouseClick(switch, Qt.LeftButton)
                    self.assertEqual(switch.isChecked(), enabled)
                    self.assertEqual(switch._position, float(enabled))
                    self.assertEqual(switch._transition.state(), QAbstractAnimation.Stopped)
                    self.assertNotEqual(switch.grab().toImage(), before)
            self.assertEqual(applied, [True, False, True, False])
        finally:
            menu.close()
            menu.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_live_glass_text_contrast_is_local_and_follows_mode(self):
        from PySide6.QtWidgets import QLabel, QGraphicsDropShadowEffect
        from ddm.settings_window import SettingsWindow
        window = SettingsWindow()
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.resize(400, 280)
        card = ui.SettingsSurface(window)
        card.setGeometry(20, 70, 360, 190)
        layout = QVBoxLayout(card)
        label = QLabel('Bright video behind white text')
        label.setObjectName('SettingsHint')
        layout.addWidget(label)
        original = label.sizeHint()
        try:
            with patch('ddm.settings_backdrop.blur_available', return_value=True), \
                    patch('ddm.settings_window.apply_blur', return_value=True):
                theme.apply('dark')
                window.set_material({'settings_glass_enabled': True})
                window.show()
                self.app.processEvents()
                effect = label.graphicsEffect()
                self.assertIsInstance(effect, QGraphicsDropShadowEffect)
                self.assertEqual(effect.objectName(), 'SettingsTextContrast')
                from PySide6.QtGui import QPalette
                self.assertEqual(label.palette().color(QPalette.WindowText).name(), '#d9dde4')
                protected = window.grab().toImage()
                effect.setEnabled(False)
                unprotected = window.grab().toImage()
                effect.setEnabled(True)
                self.assertNotEqual(protected, unprotected, 'The local text halo must actually render')
                self.assertIsNone(card.graphicsEffect())
                self.assertIsNone(window.graphicsEffect())
                self.assertEqual(label.sizeHint(), original)
                theme.apply('light')
                self.assertIsNone(label.graphicsEffect())
                theme.apply('dark')
                self.assertIsInstance(label.graphicsEffect(), QGraphicsDropShadowEffect)
                window.set_material({'settings_glass_enabled': False})
                self.assertIsNone(label.graphicsEffect())
        finally:
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            theme.apply('dark')

    def test_settings_cards_keep_uniform_fill_and_separate_outer_shadow(self):
        from ddm.settings_window import SettingsWindow
        window = SettingsWindow()
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.set_material({'settings_glass_enabled': False, 'settings_glass_opacity': 0})
        card = ui.SettingsSurface(window)
        card.setGeometry(24, 80, 300, 160)
        window.resize(360, 270)
        window.show()
        try:
            for mode, expected in (('dark', '#3c4044'), ('light', '#ffffff')):
                theme.apply(mode)
                for _ in range(4):
                    self.app.processEvents()
                window.set_material({'settings_no_shadows': False})
                shadow = card.grab().toImage()
                scale = shadow.devicePixelRatio()
                x = shadow.width() // 2
                top = shadow.pixelColor(x, round(12 * scale))
                bottom = shadow.pixelColor(x, shadow.height() - round(14 * scale))
                self.assertEqual(top.name(), expected)
                self.assertEqual(bottom, top, 'A shadow must not fade the card fill from top to bottom')
                under_card = shadow.pixelColor(x, shadow.height() - round(4 * scale))
                window.set_material({'settings_no_shadows': True})
                plain = card.grab().toImage()
                self.assertLess(under_card.lightnessF(),
                                plain.pixelColor(x, plain.height() - round(4 * scale)).lightnessF())
                self.assertEqual(plain.pixelColor(x, round(12 * scale)), top)
                self.assertIsNone(card.graphicsEffect(), 'Draw the shadow without capturing controls')
        finally:
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            theme.apply('dark')

    def test_exports_reuse_original_classes_and_keep_old_imports(self):
        from ddm import avatar_widgets, motion, sidebar_navigation, widgets
        from ddm.ui import labels, toolbar
        self.assertIs(widgets.ElidedLabel, labels.ElidedLabel)
        self.assertIs(widgets.BarIconButton, toolbar.BarIconButton)
        for module, names in (
                (avatar_widgets, ('Avatar', 'RoomStrip', 'PinnedArc', 'circular_pixmap')),
                (motion, ('AnimatedDialog', 'AnimatedMenu', 'SlidingTabs', 'SettingsStack')),
                (sidebar_navigation, ('NavigationButton',)),
                (widgets, ('TileButton', 'VolumeButton', 'RecordingButton', 'SidebarToggleButton',
                           'PauseButton', 'RefreshButton', 'DanmakuToggleButton', 'ElidedLabel', 'BarIconButton'))):
            for name in names:
                with self.subTest(name=name):
                    self.assertIs(getattr(ui, name), getattr(module, name))
                    self.assertIn(name, dir(ui))
        with self.assertRaises(AttributeError):
            getattr(ui, 'UnknownComponent')

    def test_aggregate_keeps_original_qt_subclass_loading_order(self):
        code = '''
import builtins
seen = []
original = builtins.__build_class__
def record(function, name, *bases, **keywords):
    seen.append(name)
    return original(function, name, *bases, **keywords)
builtins.__build_class__ = record
try:
    import ddm.widgets
finally:
    builtins.__build_class__ = original
for before, component, after in (
        ('DanmakuPanel', 'ElidedLabel', 'AccountPopupMenu'),
        ('CarouselScroll', 'BarIconButton', 'AppearanceButton')):
    assert seen.index(before) < seen.index(component) < seen.index(after), seen
'''
        result = subprocess.run([sys.executable, '-c', code], cwd=ROOT,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_action_button_keeps_qt_signals_parent_and_style_role(self):
        parent = QWidget()
        button = ui.ActionButton('继续', parent)
        self.assertIs(button.parentWidget(), parent)
        self.assertIsInstance(button, QPushButton)
        self.assertEqual(button.objectName(), 'IconButton')
        clicked = []
        button.clicked.connect(lambda: clicked.append(True))
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertEqual(clicked, [True])
        button.setEnabled(False)
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertEqual(clicked, [True])
        parent.close()

    def test_action_button_keeps_hover_feedback_when_entered_programmatically(self):
        parent = QWidget()
        button = QPushButton('继续', parent)
        button.setObjectName('IconButton')
        theme.apply('dark')
        theme.signals()
        QApplication.sendEvent(button, QEvent(QEvent.Enter))
        self.assertTrue(button.property('hovered'))
        QApplication.sendEvent(button, QEvent(QEvent.Leave))
        self.assertFalse(button.property('hovered'))
        parent.close()

    def test_elided_label_recovers_full_text_after_resize_and_update(self):
        parent = QWidget()
        label = ui.ElidedLabel('一段用于验证标签缩放后恢复的完整标题', parent)
        parent.show()
        label.resize(65, 25)
        label.show()
        self.app.processEvents()
        hint = label.sizeHint()
        self.assertNotEqual(label.text(), label._full_text)
        label.resize(hint.width() + 20, 25)
        self.app.processEvents()
        self.assertEqual(label.text(), label._full_text)
        label.setText('更新标题')
        self.assertEqual(label.text(), '更新标题')
        label.setText('')
        self.assertEqual(label.text(), '')
        self.assertIs(label.parentWidget(), parent)
        parent.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_bar_icon_button_preserves_mode_click_and_parent_lifetime(self):
        parent = QWidget()
        destroyed = []
        for kind in ('check', 'sort'):
            button = ui.BarIconButton('操作', kind, parent)
            self.assertIs(button.parentWidget(), parent)
            button.destroyed.connect(lambda: destroyed.append(True))
            clicked = []
            button.clicked.connect(lambda: clicked.append(True))
            button.set_icon_mode(True)
            self.assertEqual(button.text(), '')
            button.resize(32, 32)
            for mode in ('dark', 'light', 'dark'):
                theme.apply(mode)
                self.assertFalse(button.grab().isNull())
            QTest.mouseClick(button, Qt.LeftButton)
            self.assertEqual(clicked, [True])
            button.set_icon_mode(False)
            self.assertEqual(button.text(), '操作')
        parent.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(len(destroyed), 2)

    def test_headers_and_step_buttons_keep_existing_settings_contract(self):
        from ddm import dialogs
        self.assertIs(dialogs._page_head, ui.page_header)
        self.assertIs(dialogs._step_button, ui.step_button)
        page = QWidget()
        header = ui.page_header('标题', '说明')
        page.setLayout(header)
        self.assertIsInstance(header.itemAt(0).widget(), ui.TitleLabel)
        self.assertEqual(header.itemAt(0).widget().objectName(), 'SettingsTitle')
        self.assertEqual(header.itemAt(1).widget().objectName(), 'SettingsHint')
        self.assertTrue(header.itemAt(1).widget().wordWrap())
        empty = QWidget()
        empty.setLayout(ui.page_header('只有标题', ''))
        self.assertEqual(empty.layout().count(), 1)
        changes = []
        button = ui.step_button('+', '增加', lambda: changes.append(1))
        header.addWidget(button)
        button.click()
        self.assertEqual(changes, [1])
        self.assertEqual(button.objectName(), 'StepButton')
        self.assertEqual((button.width(), button.height()), (28, 28))
        page.close()
        empty.close()

    def test_real_pages_use_shared_controls_and_follow_theme(self):
        from ddm.data_settings import DataSettingsPage
        with tempfile.TemporaryDirectory(prefix='ddm-ui-components-') as root, \
                patch.object(config, 'DATA_ROOT', root):
            page = DataSettingsPage()
            self.assertIsInstance(page.open_button, ui.ActionButton)
            self.assertIsInstance(page.move_button, ui.ActionButton)
            self.assertIsInstance(page.status, ui.HintLabel)
            self.assertIsInstance(page.image_cache.selected_button, ui.ActionButton)
            self.assertIsInstance(page.image_cache.status, ui.HintLabel)
            for mode in ('dark', 'light', 'dark'):
                theme.apply(mode)
                page.ensurePolished()
                self.assertEqual(page.open_button.objectName(), 'IconButton')
                self.assertEqual(page.image_cache.status.objectName(), 'SettingsHint')
                self.assertEqual(page.image_cache.root, root)
            page.close()


    def test_switch_preserves_mouse_keyboard_disabled_and_legacy_behavior(self):
        from ddm.settings_notifications import NotificationSwitch
        parent = QWidget()
        box = QVBoxLayout(parent)
        switch = ui.ToggleSwitch('Enable', parent)
        old = NotificationSwitch('Legacy', parent)
        box.addWidget(switch)
        box.addWidget(old)
        parent.show()
        self.app.processEvents()
        try:
            self.assertIsInstance(old, ui.ToggleSwitch)
            self.assertIs(switch.parentWidget(), parent)
            self.assertEqual(switch.accessibleName(), 'Enable')
            events = []
            switch.toggled.connect(events.append)
            QTest.mouseClick(switch, Qt.LeftButton)
            QTest.keyClick(switch, Qt.Key_Space)
            self.assertEqual(events, [True, False])
            switch.setEnabled(False)
            QTest.mouseClick(switch, Qt.LeftButton)
            QTest.keyClick(switch, Qt.Key_Space)
            self.assertEqual(events, [True, False])
            old.setChecked(True)
            for mode in ('dark', 'light', 'dark'):
                theme.apply(mode)
                self.app.processEvents()
                self.assertTrue(old.isChecked())
                self.assertEqual(old.size(), switch.size())
                self.assertFalse(old.grab().isNull())
        finally:
            parent.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_switch_mouse_feedback_is_immediate_reversible_and_respects_motion(self):
        from PySide6.QtCore import QAbstractAnimation
        from ddm import motion
        switch = ui.ToggleSwitch('Enable')
        switch.show()
        self.app.processEvents()
        events = []
        switch.toggled.connect(events.append)
        try:
            with patch.object(motion, 'enabled', return_value=True):
                size = switch.size()
                QTest.mouseClick(switch, Qt.LeftButton)
                self.assertTrue(switch.isChecked())
                self.assertEqual(events, [True])
                self.assertEqual(switch._transition.state(), QAbstractAnimation.Running)
                switch._transition.setCurrentTime(80)
                halfway = switch._position
                self.assertNotEqual(halfway, 0.)
                self.assertNotEqual(halfway, 1.)
                QTest.mouseClick(switch, Qt.LeftButton)
                self.assertFalse(switch.isChecked())
                self.assertAlmostEqual(switch._transition.startValue(), halfway)
                switch._transition.setCurrentTime(motion.SWITCH_TRANSITION_MS)
                self.assertEqual(switch._position, 0.)
                QTest.keyClick(switch, Qt.Key_Space)
                self.assertEqual(switch._position, 1.)
                self.assertEqual(switch._transition.state(), QAbstractAnimation.Stopped)
                self.assertEqual(switch.size(), size)
            with patch.object(motion, 'enabled', return_value=False):
                QTest.mouseClick(switch, Qt.LeftButton)
                self.assertEqual(switch._position, 0.)
                self.assertEqual(switch._transition.state(), QAbstractAnimation.Stopped)
            with patch.object(motion, 'enabled', return_value=True):
                QTest.mouseClick(switch, Qt.LeftButton)
                switch.hide()
                self.assertEqual(switch._position, 1.)
                self.assertEqual(switch._transition.state(), QAbstractAnimation.Stopped)
        finally:
            switch.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_segmented_control_exclusivity_keyboard_signals_and_disabled_options(self):
        parent = QWidget()
        box = QVBoxLayout(parent)
        control = ui.SegmentedControl((('a', 'First'), ('b', 'Second'), ('c', 'Third')), parent=parent)
        box.addWidget(control)
        parent.resize(400, 80)
        parent.show()
        self.app.processEvents()
        try:
            events = []
            control.valueChanged.connect(events.append)
            QTest.mouseClick(control.buttons['b'], Qt.LeftButton)
            QTest.mouseClick(control.buttons['b'], Qt.LeftButton)
            self.assertEqual(events, ['b'])
            self.assertEqual(control.value(), 'b')
            QTest.keyClick(control.buttons['b'], Qt.Key_Right)
            self.assertEqual(control.value(), 'c')
            control.setValue('a')
            control.setValue('a')
            self.assertEqual(events, ['b', 'c', 'a'])
            control.buttons['b'].setEnabled(False)
            QTest.mouseClick(control.buttons['b'], Qt.LeftButton)
            self.assertEqual(control.value(), 'a')
            control.buttons['a'].setFocus(Qt.TabFocusReason)
            self.app.processEvents()
            QTest.keyClick(control.buttons['a'], Qt.Key_Right)
            self.assertEqual(control.value(), 'c')
            self.assertEqual(sum(button.isChecked() for button in control.buttons.values()), 1)
            self.assertTrue(control.buttons['a'].isVisible())
            self.assertEqual(control.height(), theme.CONTROL_HEIGHT)
            for width in (240, 460):
                parent.resize(width, 80)
                self.app.processEvents()
                self.assertEqual(control.value(), 'c')
                for button in control.buttons.values():
                    self.assertLessEqual(button.geometry().right(), control.width())
                    self.assertGreaterEqual(button.height(), 24)
        finally:
            parent.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_segmented_surface_and_selection_follow_theme_without_extra_paint(self):
        from ddm import continuous_corners
        control = ui.SegmentedControl((('a', 'First'), ('b', 'Second')))
        control.resize(320, theme.CONTROL_HEIGHT)
        control.show()
        destroyed = []
        snapshots = []
        control.destroyed.connect(lambda: destroyed.append(True))
        try:
            for mode in ('dark', 'light', 'dark'):
                theme.apply(mode)
                self.app.processEvents()
                image = control.grab().toImage()
                with patch.object(continuous_corners, '_paint'):
                    self.assertEqual(image, control.grab().toImage())
                snapshots.append(image)
                self.assertEqual(control.value(), 'a')
        finally:
            control.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(destroyed, [True])
        self.assertNotEqual(snapshots[0], snapshots[1])
        self.assertEqual(snapshots[0], snapshots[2])

    def test_segment_indicator_follows_drag_and_commits_only_on_release(self):
        from ddm import motion
        from ddm.settings_material import set_segment_motion
        owner = QWidget()
        self.addCleanup(owner.close)
        control = ui.SegmentedControl((('a', 'First'), ('b', 'Second'), ('c', 'Third')), parent=owner)
        control.setFixedWidth(300)
        owner.resize(360, 80)
        owner.show()
        control.show()
        set_segment_motion(owner, True)
        events = []
        control.valueChanged.connect(events.append)
        first, last = control.buttons['a'], control.buttons['c']
        finish = first.mapFromGlobal(last.mapToGlobal(last.rect().center()))
        selection = control._selection
        with patch.object(motion, 'enabled', return_value=True):
            start = selection.rect
            QTest.mousePress(first, Qt.LeftButton)
            QTest.mouseMove(first, finish)
            self.assertGreater(selection.rect.left(), start.left())
            self.assertEqual(control.value(), 'a')
            self.assertFalse(events)
            QTest.mouseRelease(first, Qt.LeftButton, pos=finish)
            self.assertEqual(events, ['c'])
            self.assertEqual(control.value(), 'c')
            self.assertTrue(selection._timer.isActive())
            QTest.qWait(900)
            self.assertEqual(selection.rect, control._segment_rects()['c'])
            self.assertFalse(selection._timer.isActive())
        with patch.object(motion, 'enabled', return_value=False):
            QTest.mouseClick(first, Qt.LeftButton)
            self.assertEqual(selection.rect, control._segment_rects()['a'])
            self.assertFalse(selection._timer.isActive())

    def test_layout_picker_hover_stays_behind_moving_selection(self):
        from PySide6.QtGui import QColor
        from ddm.layout_picker import LayoutPicker
        from ddm.settings_material import set_segment_motion

        self.addCleanup(theme.apply, theme.mode())
        for mode in ('dark', 'light'):
            with self.subTest(mode=mode):
                theme.apply(mode)
                picker = LayoutPicker('2x2')
                picker.setAttribute(Qt.WA_DontShowOnScreen)
                self.addCleanup(picker.close)
                picker.show()
                set_segment_motion(picker, True)
                self.app.processEvents()
                tabs = picker.tabs
                previous = tabs.buttons['普通布局']
                next_tab = tabs.buttons['竖屏布局']
                selection = tabs._selection
                start = selection.rect
                with patch('ddm.motion.enabled', return_value=True):
                    QTest.mouseClick(next_tab, Qt.LeftButton)
                    self.assertEqual(picker.group(), '竖屏布局')
                    self.assertTrue(selection._timer.isActive())
                    selection._timer.stop()
                destination = tabs._segment_rects()['竖屏布局']
                selection._draw(start.translated((destination.left() - start.left()) / 2, 0))

                def samples(hovered):
                    previous.setAttribute(Qt.WA_UnderMouse, hovered)
                    image = tabs.grab().toImage()
                    ratio = image.devicePixelRatio()
                    # Sample the empty padding on either side of the label.
                    return tuple(image.pixelColor(round(x * ratio), round(start.center().y() * ratio))
                                 for x in (start.left() + 6, start.right() - 6))

                normal, selected = samples(False)
                hover, overlap = samples(True)
                self.assertNotEqual(normal, hover)
                self.assertNotEqual(normal, selected)
                self.assertEqual(hover, QColor(theme.CONTENT_HOVER))
                self.assertEqual(selected, overlap)
                picker.close()

    def test_settings_preview_switch_does_not_draw_mouse_focus_ring(self):
        from PySide6.QtGui import QColor
        from ddm.settings_general import GeneralSettingsPage
        self.addCleanup(theme.apply, theme.mode())
        theme.apply('dark')
        page = GeneralSettingsPage({})

        def dispose_page():
            # Retire the window filters before the following theme change repaints switches.
            from shiboken6 import isValid
            page.close()
            page.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            self.assertFalse(isValid(page))

        self.addCleanup(dispose_page)
        page.show()
        page.activateWindow()
        self.app.processEvents()
        switch = page._checks['preview_on_hover']
        def edge_has_accent():
            image = switch.grab().toImage()
            return any(image.pixelColor(x, y) == QColor(theme.ACCENT)
                       for x in range(image.width()) for y in range(round(2 * image.devicePixelRatio())))
        QTest.mousePress(switch, Qt.LeftButton)
        self.assertTrue(switch.isDown())
        self.assertFalse(edge_has_accent())
        QTest.mouseRelease(switch, Qt.LeftButton)
        switch.clearFocus()
        switch.setFocus(Qt.TabFocusReason)
        self.assertTrue(edge_has_accent())

    def test_selected_segment_has_a_raised_surface_in_both_themes(self):
        control = ui.SegmentedControl((('a', 'First'), ('b', 'Second')), 'b')
        control.resize(320, theme.CONTROL_HEIGHT)
        control.show()
        try:
            for mode in ('dark', 'light'):
                theme.apply(mode)
                self.app.processEvents()
                image = control.buttons['b'].grab().toImage()
                scale = image.devicePixelRatio()
                top = image.pixelColor(image.width() // 2, round(4 * scale))
                bottom = image.pixelColor(image.width() // 2, image.height() - round(4 * scale))
                self.assertGreater(top.lightnessF(), bottom.lightnessF())
                self.assertEqual(control.value(), 'b')
        finally:
            control.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_stepper_creates_one_animation_only_for_visible_animated_hover(self):
        from PySide6.QtWidgets import QSpinBox

        control = ui.StepperControl(QSpinBox())
        self.addCleanup(control.deleteLater)
        control.setAttribute(Qt.WA_DontShowOnScreen)
        control._transition_hover(0.)
        with patch('ddm.motion.enabled', return_value=False):
            control.show()
            control._transition_hover(1.)
            self.assertEqual(control._hover, 1.)
            self.assertIsNone(control._hover_animation)
        with patch('ddm.motion.enabled', return_value=True):
            control._transition_hover(0.)
            animation = control._hover_animation
            self.assertIsNotNone(animation)
            control._transition_hover(1.)
            self.assertIs(control._hover_animation, animation)
            control.hide()
            self.assertEqual(control._hover, 0.)
            self.assertEqual(animation.state(), animation.State.Stopped)

    def test_stepper_applies_local_style_before_attaching_children(self):
        from PySide6.QtWidgets import QSpinBox

        child_counts = []

        class Stepper(ui.StepperControl):
            def setStyleSheet(self, sheet):
                if '#CompactStepper QSpinBox#StepperValue' in sheet:
                    child_counts.append(len(self.findChildren(QWidget)))
                super().setStyleSheet(sheet)

        spin = QSpinBox()
        control = Stepper(spin)
        self.addCleanup(control.deleteLater)
        self.assertTrue(child_counts)
        self.assertFalse(any(child_counts), child_counts)
        self.assertIs(control.spin, spin)
        self.assertIs(spin.parentWidget(), control)
        control.ensurePolished()
        self.assertTrue(spin.lineEdit().font().bold())

    def test_stepper_keeps_native_numeric_input_limits_and_disabled_state(self):
        from PySide6.QtWidgets import QDoubleSpinBox, QSpinBox
        for factory in (QSpinBox, QDoubleSpinBox):
            spin = factory()
            spin.setRange(1, 3)
            spin.setValue(2)
            spin.setSuffix(' s')
            control = ui.StepperControl(spin)
            control.show()
            self.app.processEvents()
            events = []
            spin.valueChanged.connect(events.append)
            try:
                QTest.mouseClick(control.plus, Qt.LeftButton)
                self.assertEqual(spin.value(), 3)
                self.assertFalse(control.plus.isEnabled())
                QTest.mouseClick(control.minus, Qt.LeftButton)
                spin.setFocus()
                QTest.keyClick(spin, Qt.Key_Down)
                self.assertEqual(spin.value(), 1)
                self.assertFalse(control.minus.isEnabled())
                spin.lineEdit().selectAll()
                QTest.keyClicks(spin.lineEdit(), '2')
                QTest.keyClick(spin, Qt.Key_Return)
                self.assertEqual(spin.value(), 2)
                self.assertTrue(control.minus.isEnabled())
                self.assertEqual(events[:3], [3, 2, 1])
                self.assertTrue(events[3:])
                self.assertTrue(all(value == 2 for value in events[3:]))
                control.setEnabled(False)
                QTest.mouseClick(control.plus, Qt.LeftButton)
                self.assertEqual(spin.value(), 2)
                self.assertFalse(spin.isEnabled())
                for mode in ('light', 'dark'):
                    theme.apply(mode)
                    self.assertFalse(control.grab().isNull())
                    self.assertEqual(spin.value(), 2)
            finally:
                control.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_slider_thumb_stays_neutral_on_hover_and_grows_on_press(self):
        from PySide6.QtCore import QPointF, QRect
        from PySide6.QtGui import QColor, QEnterEvent
        from PySide6.QtWidgets import QStyle, QStyleOptionSlider
        self.addCleanup(theme.apply, theme.mode())
        for mode in ('light', 'dark'):
            with self.subTest(mode=mode):
                theme.apply(mode)
                slider = ui.SettingsSlider()
                slider.setAttribute(Qt.WA_DontShowOnScreen)
                slider.setValue(40)
                slider.show()
                self.app.processEvents()
                option = QStyleOptionSlider()
                slider.initStyleOption(option)
                handle = slider.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, slider)
                point = handle.center()
                def paint_sample():
                    image = slider.grab().toImage()
                    scale = image.devicePixelRatio()
                    crop = QRect(round((point.x() - 10) * scale), 0, round(21 * scale), round(6 * scale))
                    return image.copy(crop), image.pixelColor(round(20 * scale), round((point.y() + .5) * scale))
                def white_pixels():
                    image = slider.grab().toImage()
                    return sum(image.pixelColor(x, y) == QColor('white') for y in range(image.height())
                               for x in range(image.width()))
                thumb, track = paint_sample()
                initial = white_pixels()
                self.assertGreater(initial, 0)
                slider.setAttribute(Qt.WA_UnderMouse)
                position = QPointF(point)
                self.app.sendEvent(slider, QEnterEvent(position, position, QPointF(slider.mapToGlobal(point))))
                hovered, hovered_track = paint_sample()
                self.assertEqual(hovered, thumb, 'Hover may recolor the track only')
                self.assertNotEqual(hovered_track, track)
                self.assertEqual(white_pixels(), initial)
                QTest.mousePress(slider, Qt.LeftButton, pos=point)
                self.assertTrue(slider.isSliderDown())
                slider.initStyleOption(option)
                self.assertEqual(slider.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, slider),
                                 handle, 'Visual enlargement must not move the drag hit box')
                self.assertGreater(white_pixels(), initial)
                QTest.mouseRelease(slider, Qt.LeftButton, pos=point)
                self.assertEqual(white_pixels(), initial)
                self.assertEqual(slider.value(), 40)
                slider.close()

    def test_standard_confirmation_buttons_and_combo_cursor_use_common_roles(self):
        from PySide6.QtWidgets import QComboBox, QDialogButtonBox
        theme.apply(theme.mode())
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.addCleanup(box.close)
        box.ensurePolished()
        for option, role in ((QDialogButtonBox.Ok, 'PrimaryButton'), (QDialogButtonBox.Cancel, 'IconButton')):
            button = box.button(option)
            button.ensurePolished()
            self.assertEqual(button.objectName(), role)
            self.assertEqual(button.cursor().shape(), Qt.PointingHandCursor)
        combo = QComboBox()
        combo.ensurePolished()
        self.assertEqual(combo.cursor().shape(), Qt.PointingHandCursor)

    def test_stepper_hold_accelerates_and_release_stops(self):
        from PySide6.QtWidgets import QSpinBox
        spin = QSpinBox()
        spin.setRange(0, 99)
        control = ui.StepperControl(spin)
        self.addCleanup(control.close)
        control.show()
        QTest.mousePress(control.plus, Qt.LeftButton)
        QTest.qWait(870)
        self.assertEqual(control.plus.autoRepeatInterval(), 80)
        self.assertGreaterEqual(spin.value(), 4)
        QTest.qWait(390)
        self.assertEqual(control.plus.autoRepeatInterval(), 45)
        QTest.mouseRelease(control.plus, Qt.LeftButton)
        released = spin.value()
        QTest.qWait(180)
        self.assertEqual(spin.value(), released)
        QTest.mouseClick(control.minus, Qt.LeftButton)
        self.assertEqual(spin.value(), released - 1)

    def test_theme_ring_moves_only_with_segment_motion_and_can_reverse(self):
        from ddm.settings_material import set_segment_motion
        from ddm.settings_theme_editor import SettingsThemeEditor
        editor = SettingsThemeEditor({})
        owner = QWidget()
        editor.setParent(owner)
        self.addCleanup(owner.close)
        owner.show()
        editor.show()
        self.app.processEvents()
        palette = editor.swatch_palette
        with patch('ddm.motion.enabled', return_value=True):
            QTest.mouseClick(palette.buttons['#20b976'], Qt.LeftButton)
            self.assertEqual(palette.ring.offset, palette._center('#20b976'))
            set_segment_motion(owner, True)
            QTest.mouseClick(palette.buttons['#f58b32'], Qt.LeftButton)
            self.assertNotEqual(palette.ring.offset, palette._center('#f58b32'))
            QTest.qWait(30)
            current = palette.ring.offset
            QTest.mouseClick(palette.buttons[''], Qt.LeftButton)
            self.assertAlmostEqual(palette.ring.offset, current)
            QTest.qWait(180)
            self.assertEqual(palette.ring.offset, palette._center(''))
            QTest.mouseClick(palette.buttons['#f58b32'], Qt.LeftButton)
            set_segment_motion(owner, False)
            self.assertEqual(palette.ring.offset, palette._center('#f58b32'))
        set_segment_motion(owner, True)
        with patch('ddm.motion.enabled', return_value=False):
            QTest.mouseClick(palette.buttons[''], Qt.LeftButton)
            self.assertEqual(palette.ring.offset, palette._center(''))

    def test_stepper_selection_is_limited_to_active_edit_and_shadow_is_optional(self):
        from PySide6.QtWidgets import QDoubleSpinBox, QLabel
        from ddm.settings_focus import SettingsInputFocus
        self.addCleanup(theme.apply, theme.mode())
        theme.apply('dark')
        root = QWidget()
        root.setStyleSheet(theme.qss())
        focus = SettingsInputFocus(root)
        layout = QVBoxLayout(root)
        spin = QDoubleSpinBox()
        spin.setRange(-30, -10)
        spin.setValue(-18)
        spin.setSuffix(' LUFS')
        control = ui.StepperControl(spin)
        blank = QLabel('Outside the editor')
        layout.addWidget(control)
        layout.addWidget(blank)
        root.show()
        self.app.processEvents()
        try:
            spin.setFocus()
            spin.lineEdit().selectAll()
            self.assertTrue(spin.lineEdit().hasSelectedText())
            QTest.mouseClick(blank, Qt.LeftButton)
            self.assertFalse(spin.lineEdit().hasSelectedText())
            self.assertFalse(spin.hasFocus())
            spin.lineEdit().selectAll()
            self.assertFalse(spin.lineEdit().hasSelectedText())
            spin.setFocus()
            spin.lineEdit().selectAll()
            QTest.mouseClick(control.plus, Qt.LeftButton)
            self.assertEqual(spin.value(), -17)
            self.assertFalse(spin.lineEdit().hasSelectedText())
            self.assertTrue(spin.lineEdit().font().bold())
            self.assertEqual(spin.lineEdit().palette().text().color().name(), theme.qcolor(theme.TEXT1).name())
            first = control.grab().toImage()
            root.setProperty('settings_no_shadows', True)
            second = control.grab().toImage()
            self.assertNotEqual(first, second)
            self.assertEqual(first.size(), second.size())
            with patch('ddm.motion.enabled', return_value=False):
                control._transition_hover(1.)
                self.assertEqual(control._hover, 1.)
            control.hide()
            self.assertEqual(control._hover, 0.)
        finally:
            root.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_solid_settings_material_is_local_and_tracks_theme(self):
        from ddm.settings_material import BASE_COLORS, base_color
        from PySide6.QtGui import QPixmap
        self.addCleanup(theme.apply, theme.mode())
        root = QWidget()
        self.addCleanup(root.deleteLater)
        card = ui.SettingsSurface(root)
        card.setProperty('settingsSolid', True)
        card.resize(210, 130)
        control = ui.SelectControl(card)
        control.setProperty('settingsSolid', True)
        control.hide()
        for mode in ('dark', 'light'):
            theme.apply(mode)
            palette = BASE_COLORS[mode == 'light']
            self.assertEqual(ui.settings_color('background'), palette['background'])
            self.assertEqual(base_color(root, 'control', 'unchanged'), 'unchanged')
            self.assertEqual(base_color(control, 'control', ''), palette['control'])
            self.assertEqual(card.grab().toImage().pixelColor(100, 60).name(), palette['card'])
        self.assertTrue(ui.frosted_pixmap(QPixmap()).isNull())
        source = QPixmap(1500, 900)
        source.fill(Qt.red)
        self.assertEqual(ui.frosted_pixmap(source, 32).width(), 960)
        self.assertEqual(source.width(), 1500)

    def test_curve_editor_has_distinct_panel_plot_grid_and_white_nodes(self):
        from ddm.settings_material import BASE_COLORS
        root = QWidget()
        root.setProperty('settingsGlassWindow', True)
        curve = ui.ScaleCurveControl(parent=root)
        QVBoxLayout(root).addWidget(curve)
        root.resize(400, 310)
        root.show()
        self.app.processEvents()
        before = curve.curve()
        self.addCleanup(theme.apply, theme.mode())
        try:
            for mode in ('dark', 'light'):
                theme.apply(mode)
                self.app.processEvents()
                graph = curve.graph
                picture = graph.grab().toImage()
                scale = picture.devicePixelRatio()
                def pixel(x, y):
                    return picture.pixelColor(round(x * scale), round(y * scale)).name()
                colors = BASE_COLORS[mode == 'light']
                self.assertEqual(pixel(2, 30), colors['control'])
                plot = graph.plot_rect()
                self.assertEqual(pixel(plot.left() + 3, plot.top() + 3), colors['card'])
                self.assertNotEqual(pixel(plot.left() + plot.width()/2, plot.top() + 3), colors['card'])
                point = graph.point_position(graph.points[0])
                self.assertEqual(pixel(point.x(), point.y()), '#ffffff')
                self.assertEqual(curve.curve(), before)
        finally:
            root.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_search_select_filters_items_and_preserves_selection_on_escape(self):
        control = ui.SearchSelectControl(placeholder='搜索主播', empty_text='没有匹配的主播', show_icons=True)
        control.addItem('山茶 123', 123)
        control.addItem('山猫 456', 456)
        control.show()
        try:
            self.assertTrue(control.view().itemDelegate().show_icons)
            control.showPopup()
            self.app.processEvents()
            self.assertEqual(control.search.accessibleName(), '搜索主播')
            control.search.setText('789')
            self.assertTrue(control.empty.isVisible())
            control.search.setText('猫')
            self.assertTrue(control.view().isRowHidden(0))
            self.assertFalse(control.view().isRowHidden(1))
            QTest.keyClick(control.search, Qt.Key_Escape)
            self.assertEqual(control.currentData(), 123)
            control.showPopup()
            self.app.processEvents()
            view = control.view()
            self.assertEqual(view.currentIndex().row(), 0)
            self.assertFalse(view.isRowHidden(0))
            self.assertGreaterEqual(view.viewport().height(), 2 * view.sizeHintForRow(0))
            control.search.setText('456')
            QTest.keyClick(control.search, Qt.Key_Return)
            self.assertEqual(control.currentData(), 456)
        finally:
            control.close()
            control.deleteLater()

    def test_font_selector_preserves_family_api_and_emits_edits(self):
        from PySide6.QtGui import QFont
        from PySide6.QtTest import QSignalSpy
        from ddm.ui import FontSelectControl, SelectControl
        with patch('ddm.ui.select.QFontDatabase.families', return_value=['Arial', 'Consolas']):
            control = FontSelectControl()
        try:
            self.assertIsInstance(control, SelectControl)
            self.assertGreater(control.count(), 0)
            spy = QSignalSpy(control.currentFontChanged)
            family = control.itemText(control.count() - 1)
            control.setCurrentFont(QFont(family))
            self.assertEqual(control.currentFont().family(), family)
            self.assertGreater(spy.count(), 0)
        finally:
            control.deleteLater()

    def test_font_search_filters_without_committing_and_reopens_at_current_family(self):
        from PySide6.QtGui import QFont
        from PySide6.QtTest import QSignalSpy
        parent = QWidget()
        box = QVBoxLayout(parent)
        with patch('ddm.ui.select.QFontDatabase.families', return_value=['Arial', 'Mono Alpha', 'Mono Beta', '宋体']):
            control = ui.FontSelectControl(parent)
        box.addWidget(control)
        parent.resize(360, 100)
        parent.show()
        self.app.processEvents()
        changed = QSignalSpy(control.currentFontChanged)
        indices = QSignalSpy(control.currentIndexChanged)
        try:
            control.showPopup()
            self.app.processEvents()
            self.assertTrue(control.search.isVisible())
            self.assertTrue(control.search.hasFocus())
            self.assertEqual(control.search.accessibleName(), '搜索字体名称')
            self.assertLessEqual(control.search.parentWidget().height(), control.search.height() + 16)
            self.assertLess(control.search.mapTo(control.view().window(), control.search.rect().bottomLeft()).y(),
                            control.view().mapTo(control.view().window(), control.view().rect().topLeft()).y())
            QTest.keyClicks(control.search, 'mOnO bE')
            self.assertEqual([control.itemText(row) for row in range(control.count())
                              if not control.view().isRowHidden(row)], ['Mono Beta'])
            self.assertEqual(control.currentFont().family(), 'Arial')
            self.assertEqual(changed.count(), 0)
            self.assertEqual(indices.count(), 0)
            control.search.setText('没有这种字体')
            self.assertTrue(control.empty.isVisible())
            QTest.keyClick(control.search, Qt.Key_Return)
            self.assertTrue(control.view().isVisible())
            self.assertEqual(changed.count(), 0)
            QTest.keyClick(control.search, Qt.Key_Escape)
            self.assertFalse(control.view().isVisible())
            self.assertEqual(control.currentFont().family(), 'Arial')
            control.setCurrentFont(QFont('Consolas'))
            self.assertEqual(control.currentFont().family(), 'Consolas')
            control.showPopup()
            self.app.processEvents()
            self.assertEqual(control.search.text(), '')
            self.assertFalse(control.empty.isVisible())
            self.assertTrue(all(not control.view().isRowHidden(row) for row in range(control.count())))
            self.assertEqual(control.view().currentIndex().row(), control.currentIndex())
        finally:
            control.hidePopup()
            parent.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_font_search_supports_chinese_pinyin_initials_and_multiple_terms(self):
        from PySide6.QtTest import QSignalSpy
        parent = QWidget()
        box = QVBoxLayout(parent)
        with patch('ddm.ui.select.QFontDatabase.families', return_value=['思源黑体 SC', '微软雅黑', 'Example 42']):
            control = ui.FontSelectControl(parent)
        box.addWidget(control)
        parent.show()
        self.app.processEvents()
        changed = QSignalSpy(control.currentFontChanged)
        try:
            control.showPopup()
            cases = [('思源', ['思源黑体 SC']), ('siyuanheiti', ['思源黑体 SC']),
                     ('SYHT', ['思源黑体 SC']), ('SC syht', ['思源黑体 SC']),
                     ('微软雅黑', ['微软雅黑']), ('weiruanyahei', ['微软雅黑']), ('WRYH', ['微软雅黑']),
                     ('42', ['Example 42']), ('EXAMPLE', ['Example 42']), ('syht 42', [])]
            for query, expected in cases:
                control.search.setText(query)
                self.app.processEvents()
                self.assertEqual([control.itemText(row) for row in range(control.count())
                                  if not control.view().isRowHidden(row)], expected, query)
            self.assertEqual(control.count(), 3)
            self.assertEqual(changed.count(), 0)
            self.assertEqual(control.currentFont().family(), '思源黑体 SC')
        finally:
            control.hidePopup()
            parent.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_font_search_keeps_native_keyboard_and_mouse_selection(self):
        from PySide6.QtTest import QSignalSpy
        parent = QWidget()
        box = QVBoxLayout(parent)
        with patch('ddm.ui.select.QFontDatabase.families', return_value=['Arial', 'Mono Alpha', 'Mono Beta', 'Serif']):
            control = ui.FontSelectControl(parent)
        box.addWidget(control)
        parent.resize(360, 100)
        parent.show()
        self.app.processEvents()
        changes = QSignalSpy(control.currentFontChanged)
        try:
            control.showPopup()
            control.search.setText('mono')
            self.app.processEvents()
            QTest.keyClick(control.search, Qt.Key_Down)
            QTest.keyClick(control.view(), Qt.Key_Down)
            QTest.keyClick(control.view(), Qt.Key_Return)
            self.app.processEvents()
            self.assertEqual(control.currentFont().family(), 'Mono Beta')
            self.assertEqual(changes.count(), 1)
            self.assertFalse(control.view().isVisible())
            control.showPopup()
            control.search.setText('arial')
            self.app.processEvents()
            index = control.model().index(0, 0)
            QTest.mouseClick(control.view().viewport(), Qt.LeftButton,
                             pos=control.view().visualRect(index).center())
            self.app.processEvents()
            self.assertEqual(control.currentFont().family(), 'Arial')
            self.assertEqual(changes.count(), 2)
            self.assertFalse(control.view().isVisible())
            control.showPopup()
            control.search.setText('mono')
            QTest.keyClick(control.search, Qt.Key_Return)
            self.app.processEvents()
            self.assertEqual(control.currentFont().family(), 'Mono Alpha')
            self.assertEqual(changes.count(), 3)
            self.assertFalse(control.view().isVisible())
        finally:
            control.hidePopup()
            parent.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_font_search_only_saves_the_confirmed_family(self):
        from PySide6.QtGui import QFont
        from ddm.dialogs import SettingsDialog
        with tempfile.TemporaryDirectory(prefix='ddm-font-search-') as directory, \
                patch.object(config, 'REPO', directory), \
                patch('ddm.ui.select.QFontDatabase.families', return_value=['Arial', 'Consolas']):
            dialog = SettingsDialog({'danmaku_font': 'Arial'}, {}, preview=True)
            try:
                dialog.nav.setCurrentRow(dialog.PAGE_INDEX['danmaku'])
                control = dialog.danmaku_page.font_box
                control.setCurrentFont(QFont('Arial'))
                dialog.show()
                self.app.processEvents()
                requests = []
                dialog.auto_save.requested.connect(requests.append)
                dialog.auto_save.start()
                control.showPopup()
                QTest.keyClicks(control.search, 'consolas')
                self.app.processEvents()
                dialog.auto_save.flush()
                self.assertEqual(requests, [])
                self.assertEqual(dialog.settings()['danmaku_font'], 'Arial')
                control.search.setText('not-an-installed-font')
                QTest.keyClick(control.search, Qt.Key_Return)
                self.assertTrue(dialog.isVisible())
                self.assertTrue(control.view().isVisible())
                self.assertEqual(dialog.settings()['danmaku_font'], 'Arial')
                control.search.setText('consolas')
                QTest.keyClick(control.search, Qt.Key_Return)
                self.app.processEvents()
                dialog.auto_save.flush()
                self.assertTrue(dialog.isVisible())
                self.assertEqual(requests[-1]['settings']['danmaku_font'], 'Consolas')
                self.assertEqual(dialog.settings()['danmaku_font'], 'Consolas')
            finally:
                dialog.auto_save.stop()
                dialog.close()
                dialog.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_font_popup_includes_a_clickable_single_family_below_search(self):
        from PySide6.QtTest import QSignalSpy
        parent = QWidget()
        box = QVBoxLayout(parent)
        with patch('ddm.ui.select.QFontDatabase.families', return_value=['Source Han Sans SC']):
            control = ui.FontSelectControl(parent)
        control.setFixedWidth(180)
        control.setCurrentIndex(-1)
        box.addWidget(control)
        parent.resize(260, 100)
        parent.show()
        self.app.processEvents()
        selected = QSignalSpy(control.activated)
        try:
            control.showPopup()
            self.app.processEvents()
            view = control.view()
            index = control.model().index(0, 0)
            row = view.visualRect(index)
            self.assertGreaterEqual(view.viewport().height(), view.sizeHintForRow(0))
            self.assertTrue(view.viewport().rect().contains(row), (view.viewport().rect(), row))
            initial_height = view.window().height()
            control.search.setText('no such font')
            self.app.processEvents()
            self.assertTrue(control.empty.isVisible())
            control.search.setText('Source')
            self.app.processEvents()
            self.assertFalse(control.empty.isVisible())
            self.assertEqual(view.window().height(), initial_height)
            row = view.visualRect(index)
            self.assertTrue(view.viewport().rect().contains(row))
            QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=row.center())
            self.app.processEvents()
            self.assertEqual(selected.count(), 1)
            self.assertEqual(control.currentFont().family(), 'Source Han Sans SC')
            self.assertFalse(view.isVisible())
        finally:
            control.hidePopup()
            parent.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_font_popup_caps_list_at_eight_rows_and_stays_on_screen(self):
        parent = QWidget()
        box = QVBoxLayout(parent)
        with patch('ddm.ui.select.QFontDatabase.families', return_value=[f'Font {n:02d}' for n in range(20)]):
            control = ui.FontSelectControl(parent)
        control.setFixedWidth(180)
        box.addWidget(control)
        parent.resize(260, 100)
        bounds = parent.screen().availableGeometry()
        parent.move(bounds.right() - 280, bounds.bottom() - 120)
        parent.show()
        self.app.processEvents()
        try:
            control.showPopup()
            self.app.processEvents()
            view = control.view()
            row_height = view.sizeHintForRow(0)
            self.assertGreaterEqual(view.viewport().height(), row_height)
            self.assertLessEqual(view.viewport().height(), row_height * 8)
            self.assertTrue(view.viewport().rect().contains(view.visualRect(control.model().index(0, 0))))
            self.assertFalse(view.viewport().rect().intersects(view.visualRect(control.model().index(8, 0))))
            self.assertTrue(bounds.contains(view.window().frameGeometry()), (bounds, view.window().frameGeometry()))
            initial_height = view.window().height()
            control.search.setText('Font 19')
            self.app.processEvents()
            self.assertGreaterEqual(view.viewport().height(), row_height)
            self.assertLess(view.window().height(), initial_height)
            self.assertTrue(view.viewport().rect().contains(view.visualRect(control.model().index(19, 0))))
            control.search.clear()
            self.app.processEvents()
            self.assertEqual(view.window().height(), initial_height)
            self.assertTrue(bounds.contains(view.window().frameGeometry()))
        finally:
            control.hidePopup()
            parent.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_select_room_icons_opt_in_for_field_and_popup(self):
        from PySide6.QtGui import QIcon, QPixmap
        face = QPixmap(20, 20)
        face.fill(Qt.magenta)
        for enabled in (False, True):
            control = ui.SelectControl()
            control.setProperty('showItemIcons', enabled)
            control.addItem(QIcon(face), 'Room', 12)
            control.resize(180, control.height())
            control.show()
            try:
                self.app.processEvents()
                color = control.grab().toImage().pixelColor(18, control.height() // 2)
                self.assertEqual(color.name() == '#ff00ff', enabled)
                control.showPopup()
                self.app.processEvents()
                view = control.view()
                rect = view.visualRect(control.model().index(0, 0))
                pixel = view.viewport().grab().toImage().pixelColor(rect.left() + 18, rect.center().y())
                self.assertEqual(pixel.name() == '#ff00ff', enabled)
            finally:
                control.hidePopup()
                control.close()

    def test_select_popup_keeps_layout_and_native_keyboard_commit_cancel(self):
        parent = QWidget()
        box = QVBoxLayout(parent)
        select = ui.SelectControl(parent)
        select.setAccessibleName('Decode mode')
        for label, value in (('Automatic', 'auto'), ('Compatible', 'copy'), ('CPU', 'cpu')):
            select.addItem(label, value)
        box.addWidget(select)
        parent.resize(300, 100)
        parent.show()
        self.app.processEvents()
        events = []
        select.currentIndexChanged.connect(events.append)
        try:
            before = parent.size()
            select.showPopup()
            self.app.processEvents()
            self.assertTrue(select.view().isVisible())
            self.assertIsNot(select.view().window(), parent)
            self.assertEqual(parent.size(), before)
            self.assertEqual(select.height(), theme.CONTROL_HEIGHT)
            QTest.keyClick(select.view(), Qt.Key_Down)
            QTest.keyClick(select.view(), Qt.Key_Return)
            self.app.processEvents()
            self.assertEqual(select.currentData(), 'copy')
            self.assertEqual(events, [1])
            self.assertFalse(select.view().isVisible())
            select.showPopup()
            QTest.keyClick(select.view(), Qt.Key_Down)
            QTest.keyClick(select.view(), Qt.Key_Escape)
            self.app.processEvents()
            self.assertEqual(select.currentData(), 'copy')
            self.assertEqual(events, [1])
            select.setEnabled(False)
            QTest.mouseClick(select, Qt.LeftButton)
            self.assertFalse(select.view().isVisible())
            for mode in ('dark', 'light', 'dark'):
                theme.apply(mode)
                self.assertEqual(select.currentData(), 'copy')
                self.assertFalse(select.grab().isNull())
            select.setEnabled(True)
            select.showPopup()
            self.app.processEvents()
            self.assertTrue(select.view().isVisible())
        finally:
            parent.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertIsNone(QApplication.activePopupWidget())

    def test_fixed_select_skips_measurement_until_width_is_unlocked(self):
        from PySide6.QtGui import QStandardItem, QStandardItemModel

        control = ui.SelectControl()
        self.addCleanup(control.deleteLater)
        control.setFixedWidth(180)
        control.addItems(['default', 'a very long font family name'])
        self.assertEqual(control.sizeHint().width(), 180)
        self.assertIsNone(control._size_model)
        model = QStandardItemModel(control)
        model.appendRow(QStandardItem('short'))
        control.setModel(model)
        self.assertEqual(control.minimumSizeHint().width(), 180)
        self.assertIsNone(control._size_model)
        control.setMinimumWidth(0)
        control.setMaximumWidth(16777215)
        width = control.sizeHint().width()
        self.assertLess(width, 180)
        model.item(0).setText('longer than the previous model entry')
        self.assertGreater(control.sizeHint().width(), width)

    def test_selectors_keep_content_width_in_wide_layouts(self):
        parent = QWidget()
        box = QVBoxLayout(parent)
        segments = ui.SegmentedControl((('a', 'H.264'), ('b', 'HEVC'), ('c', 'AV1')))
        select = ui.SelectControl()
        for label, value in config.DECODE_MODES:
            select.addItem(label, value)
        box.addWidget(segments)
        box.addWidget(select)
        parent.show()
        try:
            widths = []
            for width in (640, 900):
                parent.resize(width, 150)
                self.app.processEvents()
                widths.append((segments.width(), select.width()))
                self.assertLess(segments.width(), 320)
                self.assertLess(select.width(), 340)
                for button in segments.buttons.values():
                    self.assertGreaterEqual(button.width(), button.sizeHint().width())
                self.assertGreaterEqual(select.width() - 46, max(
                    select.fontMetrics().horizontalAdvance(select.itemText(i)) for i in range(select.count())))
            self.assertEqual(widths[0], widths[1])
        finally:
            parent.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_disclosure_keeps_rounded_corners_during_focus_and_press(self):
        parent = QWidget()
        box = QVBoxLayout(parent)
        button = ui.DisclosureButton()
        button.setObjectName('IconButton')
        button.setText('编解码设置')
        box.addWidget(button)
        parent.resize(360, 100)
        parent.show()
        try:
            for mode in ('dark', 'light'):
                theme.apply(mode)
                button.setFocus()
                self.app.processEvents()
                before = button.geometry()
                idle = button.grab().toImage()
                QTest.mousePress(button, Qt.LeftButton)
                self.app.processEvents()
                held = button.grab().toImage()
                self.assertEqual(button.geometry(), before)
                scale = held.devicePixelRatio()
                self.assertEqual(held.pixelColor(round(scale), round(scale)),
                                 idle.pixelColor(round(scale), round(scale)))
                QTest.mouseRelease(button, Qt.LeftButton)
                self.assertEqual(button.height(), theme.CONTROL_HEIGHT)
                self.assertTrue(button.property('customControlSurface'))
                self.assertFalse(button.autoDefault())
                button.setChecked(False)
        finally:
            parent.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_settings_material_uses_cached_backdrop_and_keeps_children_sharp(self):
        from PySide6.QtGui import QColor, QImage
        from PySide6.QtWidgets import QLabel
        from ddm.ui.settings_surface import _frosted_image
        from ddm import skin_parts
        with tempfile.TemporaryDirectory(prefix='ddm-settings-glass-') as root:
            image = QImage(400, 240, QImage.Format_RGB32)
            image.fill(QColor('#cc573c'))
            for x in range(200, 400):
                for y in range(240):
                    image.setPixelColor(x, y, QColor('#287ecb'))
            path = str(Path(root) / 'background.png')
            image.save(path)
            parent = QWidget()
            parent.setProperty('skinPart', 'settings.content')
            parent.resize(400, 240)
            card = ui.SettingsSurface(parent)
            card.setGeometry(20, 20, 360, 200)
            label = QLabel('Clear text', card)
            label.move(20, 70)
            parent.show()
            _frosted_image.cache_clear()
            try:
                with patch.object(skin_parts, 'values_for', return_value={'image': path}):
                    for mode in ('dark', 'light'):
                        theme.apply(mode)
                        self.app.processEvents()
                        before = _frosted_image.cache_info().misses
                        first = card.grab().toImage()
                        self.assertEqual(first, card.grab().toImage())
                        self.assertEqual(_frosted_image.cache_info().misses, before)
                        scale = first.devicePixelRatio()
                        left = first.pixelColor(round(60 * scale), round(150 * scale))
                        right = first.pixelColor(round(300 * scale), round(150 * scale))
                        self.assertGreater(left.red(), right.red())
                        self.assertGreater(right.blue(), left.blue())
                        self.assertIsNone(card.graphicsEffect())
                        self.assertIsNone(label.graphicsEffect())
                    with patch.object(card, 'update') as refresh:
                        parent.resize(440, 240)
                        self.app.processEvents()
                        refresh.assert_called()
                    self.assertEqual(_frosted_image.cache_info().misses, 1)
                    # A separate opaque content background blocks the outer wallpaper.
                    with patch.object(skin_parts, 'values_for', return_value={'background': '#333333'}):
                        self.assertIsNone(card._backdrop())
                        parent._settings_material_preview = ({'settings.content': {'image': path}}, theme.is_light())
                        self.assertIs(card._backdrop()[0], parent)
                        del parent._settings_material_preview
            finally:
                parent.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                _frosted_image.cache_clear()


if __name__ == '__main__':
    unittest.main()
