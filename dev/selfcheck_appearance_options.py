"""Appearance preferences, saved card layout, static glass and local gallery; isolated data."""
from copy import deepcopy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QFontDatabase, QImage, QPainter, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget
from ddm import config, theme
from ddm.dialogs import SettingsDialog
from ddm.settings_layout import SettingsColumns, SettingsSection
from ddm.settings_window import SettingsWindow
from ddm.ui import SegmentedControl

APP = QApplication.instance() or QApplication([])
for filename in ('C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/segoeui.ttf'):
    if Path(filename).is_file():
        QFontDatabase.addApplicationFont(filename)


def settle():
    for _ in range(8):
        APP.processEvents()


def wait_for_gallery_image(editor):
    for _ in range(100):
        if not editor._reading_image:
            return
        QTest.qWait(20)
    raise AssertionError('Background image read did not finish')


def dispose(widget):
    widget.close()
    widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


class AppearanceOptionsTests(unittest.TestCase):
    def test_glass_popup_reveals_from_the_field_without_fading(self):
        from ddm.ui import SelectControl, SearchSelectControl

        window = SettingsWindow()
        self.addCleanup(dispose, window)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.set_material({'settings_glass_enabled': True})
        window.setStyleSheet(theme.qss())
        combo = SelectControl(window)
        search = SearchSelectControl(window)
        for field in (combo, search):
            field.addItems(['A', 'B', 'C', 'D'])
            field.view().window().setAttribute(Qt.WA_DontShowOnScreen)
            window.body_layout.addWidget(field)
        with patch('ddm.settings_window.apply_blur', return_value=True), \
                patch('ddm.settings_backdrop.apply_blur', return_value=True), \
                patch('ddm.motion.enabled', return_value=True):
            window.show()
            settle()
            popup = combo.view().window()
            for above in (False, True):
                combo.showPopup()
                combo._reveal.pause()
                full, minimum = combo._reveal_geometry
                full.moveTop(combo.mapToGlobal(QPoint(0, -full.height() if above else combo.height())).y())
                combo._reveal.setCurrentTime(30)
                settle()
                height = popup.height()
                self.assertTrue(0 < height < full.height())
                self.assertEqual(popup.y(), full.bottom() + 1 - height if above else full.top())
                combo._reveal.setCurrentTime(80)
                self.assertGreater(popup.height(), height)
                self.assertEqual(popup.windowOpacity(), 1.)
                if above:
                    combo._reveal.setCurrentTime(combo._reveal.duration())
                    self.assertEqual(popup.geometry(), full)
                combo.hidePopup()
                self.assertTrue(popup.layout().isEnabled())
                self.assertEqual(popup.minimumHeight(), minimum)
                self.assertEqual(popup.size(), full.size())
            with patch('ddm.motion.enabled', return_value=False):
                combo.showPopup()
                self.assertEqual(popup.size(), full.size())
                combo.hidePopup()
            search.showPopup()
            search._reveal.pause()
            settle()
            search.search.setText('B')
            filtered = search.view().window()
            self.assertTrue(filtered.layout().isEnabled())
            self.assertEqual(search.view().currentIndex().row(), 1)
            self.assertGreaterEqual(filtered.height(), search.search.height() + search.view().height())
            search.hidePopup()

    def test_glass_popup_collapses_after_native_dismissal(self):
        from ddm.ui import SelectControl

        window = SettingsWindow()
        self.addCleanup(dispose, window)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.set_material({'settings_glass_enabled': True})
        window.setStyleSheet(theme.qss())
        combo = SelectControl(window)
        combo.addItems(['A', 'B', 'C'])
        window.body_layout.addWidget(combo)
        view = combo.view()
        popup = view.window()
        popup.setAttribute(Qt.WA_DontShowOnScreen)
        with patch('ddm.settings_window.apply_blur', return_value=True), \
                patch('ddm.settings_backdrop.apply_blur', return_value=True), \
                patch('ddm.motion.enabled', return_value=True):
            window.show()
            settle()
            for above in (False, True):
                combo.showPopup()
                combo._reveal.setCurrentTime(combo._reveal.duration())
                popup.move(combo.mapToGlobal(QPoint(0, -popup.height() if above else combo.height())))
                full = popup.geometry()
                if above:
                    QTest.keyClick(view, Qt.Key_Down)
                    QTest.keyClick(view, Qt.Key_Return)
                else:
                    QTest.keyClick(view, Qt.Key_Escape)
                self.assertFalse(popup.isVisible())
                self.assertEqual(combo.currentIndex(), int(above))
                closing = combo._closing
                self.assertTrue(closing.isVisible())
                self.assertTrue(closing.windowFlags() & Qt.WindowTransparentForInput)
                self.assertEqual(closing.windowOpacity(), 1.)
                self.assertEqual(closing.geometry(), full)
                combo._reveal.setCurrentTime(100)
                edge = closing.geometry().bottom() if above else closing.y()
                self.assertEqual(edge, full.bottom() if above else full.top())
                self.assertTrue(0 < closing.height() < full.height() / 2)
                combo._reveal.setCurrentTime(0)
                self.assertIsNone(combo._closing)
            combo.showPopup()
            combo._reveal.setCurrentTime(combo._reveal.duration())
            QTest.mouseClick(popup, Qt.LeftButton, Qt.NoModifier, QPoint(-30, -10))
            self.assertFalse(popup.isVisible())
            self.assertTrue(combo._closing.isVisible())
            combo._reveal.setCurrentTime(0)
            combo.showPopup()
            combo._reveal.setCurrentTime(40)
            partial = popup.height()
            combo.hidePopup()
            self.assertEqual(combo._closing.height(), partial)
            combo.showPopup()
            self.assertIsNone(combo._closing)
            self.assertEqual(popup.height(), partial)
            with patch('ddm.motion.enabled', return_value=False):
                combo.hidePopup()
                self.assertIsNone(combo._closing)

    def test_settings_lists_reveal_and_collapse_without_native_blur(self):
        from ddm.settings_categories import InterfacePreferences
        from ddm.settings_general import CodecSettingsDialog
        from ddm.ui import SearchSelectControl, SelectControl

        window = SettingsWindow()
        dialog = CodecSettingsDialog(dict(config.DEFAULT_SETTINGS))
        embedded = QWidget()
        embedded.setProperty('settingsGlassContent', True)
        search = SearchSelectControl(embedded)
        search.addItems(['A', 'B', 'C'])
        QVBoxLayout(embedded).addWidget(search)
        section = InterfacePreferences(config.DEFAULT_SETTINGS)
        window.body_layout.addWidget(section)
        for host in (window, embedded, dialog):
            self.addCleanup(dispose, host)
            host.setAttribute(Qt.WA_DontShowOnScreen)
            host.show()
        settle()
        with patch('ddm.motion.enabled', return_value=True), \
                patch('ddm.settings_backdrop.apply_blur', return_value=False):
            for field in (section.wheel_speed, search, dialog.controls.bili_codec, dialog.controls.decode_mode):
                with self.subTest(name=field.accessibleName()):
                    self.assertIsInstance(field, SelectControl)
                    popup = field.view().window()
                    popup.setAttribute(Qt.WA_DontShowOnScreen)
                    original = field.currentIndex()
                    field.showPopup()
                    field._reveal.pause()
                    settle()
                    field._reveal.setCurrentTime(30)
                    partial = popup.height()
                    field._reveal.setCurrentTime(150)
                    self.assertLess(partial, popup.height())
                    self.assertEqual(popup.windowOpacity(), 1.)
                    if field is search:
                        search.search.setText('B')
                        self.assertEqual(field.view().currentIndex().row(), 1)
                    full = popup.height()
                    field.hidePopup()
                    self.assertFalse(popup.isVisible())
                    self.assertEqual(field.currentIndex(), original)
                    self.assertEqual(field._closing.height(), full)
                    field._reveal.setCurrentTime(100)
                    self.assertLess(field._closing.height(), full)
                    field._reveal.setCurrentTime(0)
                    self.assertIsNone(field._closing)

    def test_settings_dropdown_replaces_only_the_native_roll_during_open(self):
        from PySide6.QtWidgets import QComboBox
        from ddm.ui import SelectControl

        window = SettingsWindow()
        self.addCleanup(dispose, window)
        window.set_material({'settings_glass_enabled': True})
        window._native_glass = True
        combo = SelectControl(window)
        combo.addItem('A')
        combo.view().window().setAttribute(Qt.WA_DontShowOnScreen)
        # The offscreen platform disables all effects by default.
        self.addCleanup(APP.setEffectEnabled, Qt.UI_General, APP.isEffectEnabled(Qt.UI_General))
        APP.setEffectEnabled(Qt.UI_General, True)
        effect = Qt.UI_AnimateCombo
        previous = APP.isEffectEnabled(effect)
        self.addCleanup(APP.setEffectEnabled, effect, previous)
        for glass, roll in ((True, True), (True, False), (False, True)):
            with self.subTest(glass=glass, roll=roll), \
                    patch('ddm.settings_backdrop.apply_blur', return_value=glass):
                APP.setEffectEnabled(effect, roll)
                observed = []
                with patch.object(QComboBox, 'showPopup', side_effect=lambda: observed.append(APP.isEffectEnabled(effect))):
                    combo.showPopup()
                self.assertEqual(observed, [False])
                self.assertEqual(APP.isEffectEnabled(effect), roll)

    def test_delayed_windows_popup_and_glass_rows_never_start_faded(self):
        from PySide6.QtWidgets import QComboBox
        from ddm.ui import SelectControl

        window = SettingsWindow()
        self.addCleanup(dispose, window)
        combo = SelectControl(window)
        combo.addItems(['A', 'B'])
        popup = combo.view().window()
        with patch('ddm.ui.select.QApplication') as app, patch('ddm.motion.enabled', return_value=True), \
                patch('ddm.settings_backdrop.apply_blur', return_value=True), patch.object(QComboBox, 'showPopup'):
            app.platformName.return_value = 'windows'
            # Windows can finish QComboBox.showPopup before the native list becomes visible.
            for glass, visible in ((False, False), (True, False), (True, True)):
                window.set_material({'settings_glass_enabled': glass})
                window._native_glass = glass
                with self.subTest(glass=glass, visible=visible), patch.object(popup, 'isVisible', return_value=visible):
                    combo.showPopup()
                    try:
                        self.assertEqual(popup.windowOpacity(), 1.)
                        if visible:
                            combo._reveal.setCurrentTime(60)
                            self.assertEqual(popup.windowOpacity(), 1.)
                    finally:
                        combo.hidePopup()

    def test_open_settings_lists_use_their_own_blur_and_keep_text_opaque(self):
        from ddm.settings_appearance import AppearanceSettingsPage

        self.addCleanup(theme.apply, theme.mode())
        window = SettingsWindow()
        self.addCleanup(dispose, window)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': 50})
        page = AppearanceSettingsPage(deepcopy(config.DEFAULT_SETTINGS))
        window.body_layout.addWidget(page)
        window.resize(1200, 800)
        window.setStyleSheet(theme.qss())
        with patch('ddm.settings_window.apply_blur', return_value=True):
            window.show()
            for mode in ('dark', 'light'):
                theme.apply(mode)
                settle()
                for combo in (page.app_icon_control, page.theme_editor.font):
                    original = combo.currentData()
                    view = combo.view()
                    popup = view.window()
                    popup.setAttribute(Qt.WA_DontShowOnScreen)
                    for enabled, available in ((True, True), (False, False), (True, False)):
                        window.set_material({'settings_glass_enabled': enabled, 'settings_glass_opacity': 50})
                        with self.subTest(mode=mode, combo=combo.accessibleName(), enabled=enabled, blur=available), \
                                patch('ddm.settings_backdrop.apply_blur', return_value=available) as blur:
                            combo.showPopup()
                            try:
                                settle()
                                self.assertTrue(popup.isVisible())
                                combo._reveal.setCurrentTime(combo._reveal.duration())
                                image = popup.grab().toImage()
                                scale = image.devicePixelRatio()
                                for row in (0, 1):
                                    rect = view.visualRect(combo.model().index(row, 0))
                                    point = view.viewport().mapTo(popup, rect.topRight() + QPoint(-10, rect.height()//2))
                                    alpha = image.pixelColor(round(point.x()*scale), round(point.y()*scale)).alpha()
                                    if available:
                                        self.assertTrue(120 <= alpha < 255, alpha)
                                    else:
                                        self.assertEqual(alpha, 255)
                                self.assertEqual(popup.windowOpacity(), 1.)
                                blur.assert_called_with(popup, enabled)
                            finally:
                                combo.hidePopup()
                            self.assertEqual(combo.currentData(), original)

    def test_app_icon_popup_tracks_text_and_selection_across_theme_changes(self):
        from PySide6.QtGui import QPalette
        from ddm.settings_appearance import AppearanceSettingsPage

        previous = theme.mode()
        self.addCleanup(theme.apply, previous)
        theme.apply('dark')
        page = AppearanceSettingsPage(dict(config.DEFAULT_SETTINGS))
        self.addCleanup(dispose, page)
        page.setAttribute(Qt.WA_DontShowOnScreen)
        page.resize(650, 800)
        page.show()
        settle()
        combo = page.app_icon_control
        combo.setCurrentIndex(2)
        self.assertIsNone(combo.findChild(QWidget, 'SelectPopup'))
        theme.apply('light')
        settle()
        self.assertIsNone(combo.findChild(QWidget, 'SelectPopup'))
        popup = combo.view().window()
        popup.setAttribute(Qt.WA_DontShowOnScreen)
        for mode in ('dark', 'light', 'dark', 'light'):
            theme.apply(mode)
            combo.showPopup()
            try:
                settle()
                view = combo.view()
                self.assertEqual(view.palette().color(QPalette.Text), theme.qcolor(theme.TEXT1))
                self.assertEqual(view.palette().color(QPalette.HighlightedText), theme.qcolor(theme.ACCENT))
                self.assertEqual(combo.currentData(), 'f')
                self.assertTrue(all(not combo.itemIcon(i).isNull() for i in range(3)))
            finally:
                combo.hidePopup()

    def test_embedded_native_wheels_reach_appearance_and_update_pages_repeatedly(self):
        if sys.platform != 'win32':
            self.skipTest('Windows native messages')
        import ctypes
        from ctypes import wintypes
        from ddm.settings_appearance import AppearanceSettingsPage
        from ddm.app_update_ui import AppUpdatePage
        from ddm.settings_wheel import EmbeddedSettingsWheel, deliver
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(config, 'REPO', temporary), patch.object(config, 'DATA_ROOT', temporary):
            for page_type in (AppearanceSettingsPage, AppUpdatePage):
                window = SettingsWindow()
                window.resize(620, 280)
                page = page_type(deepcopy(config.DEFAULT_SETTINGS))
                window.body_layout.addWidget(page)
                received = []
                with patch.object(page, 'winId', side_effect=AssertionError('Extra native page window')):
                    bridge = EmbeddedSettingsWheel(page, lambda values: received.append(values))
                window.show()
                settle()
                get_bounds = None
                try:
                    scroll = page.scroll
                    bar = scroll.verticalScrollBar()
                    self.assertGreater(bar.maximum(), 0)
                    # Native wheel landing on the foreign container never became a
                    # QWheelEvent in the captured failure; deliver via each endpoint.
                    local = scroll.viewport().mapTo(page, QPoint(8, 8))
                    # Offscreen Qt has no HWND; supply native bounds at an offset
                    # monitor origin and verify the same physical-to-local conversion.
                    def bounds(hwnd, output):
                        rect = ctypes.cast(output, ctypes.POINTER(wintypes.RECT)).contents
                        rect.left, rect.top = -12000, -10000
                        return True
                    get_bounds = patch.object(ctypes.windll.user32, 'GetWindowRect', side_effect=bounds)
                    get_bounds.start()
                    offset = page.mapTo(bridge.native, QPoint())
                    native = (QPointF(-12000, -10000)
                              + QPointF(local + offset) * page.devicePixelRatioF()).toPoint()
                    message = wintypes.MSG()
                    message.message = 0x20A
                    message.wParam = 0xff88 << 16
                    message.lParam = ((native.y() & 0xffff) << 16) | (native.x() & 0xffff)
                    for _ in range(6):
                        bar.setValue(0)
                        self.assertEqual(bridge.nativeEventFilter(b'windows_generic_MSG',
                            ctypes.addressof(message)), (True, 0))
                        self.assertEqual(len(received), 1)
                        deliver(page, received.pop())  # Same payload delivered by host-wheel IPC.
                        settle()
                        self.assertGreater(bar.value(), 0, page_type.__name__)
                    message.message = 0x200
                    self.assertEqual(bridge.nativeEventFilter(b'windows_generic_MSG',
                        ctypes.addressof(message)), (False, 0))
                    window.hide()
                    message.message = 0x20A
                    self.assertEqual(bridge.nativeEventFilter(b'windows_generic_MSG',
                        ctypes.addressof(message)), (False, 0))
                    self.assertEqual(received, [])
                finally:
                    if get_bounds is not None:
                        get_bounds.stop()
                    bridge.stop()
                    dispose(window)

    def test_scroll_capture_is_bounded_and_does_not_consume_wheel_or_record_text(self):
        import ctypes
        from ctypes import wintypes
        import json
        from PySide6.QtWidgets import QScrollArea, QLineEdit
        from ddm.settings_scroll_diagnostics import SettingsScrollCapture, install
        with patch.dict(os.environ, DDM_SETTINGS_SCROLL_CAPTURE='0'):
            install()
            self.assertIsNone(getattr(APP, '_settings_scroll_capture', None))
        with tempfile.TemporaryDirectory() as temporary:
            # The worker changes config.REPO to a disposable directory; retain
            # evidence in the host's log root or the explicit diagnostic session.
            for directory in ('', str(Path(temporary) / 'session')):
                with patch.dict(os.environ, DDM_SETTINGS_SCROLL_CAPTURE='1',
                                DDM_DIAGNOSTIC_APP_ROOT=temporary,
                                DDM_DIAGNOSTIC_LOG_DIR=directory), \
                        patch('ddm.settings_scroll_diagnostics.SettingsScrollCapture') as factory:
                    try:
                        install()
                        expected = Path(directory) if directory else Path(temporary) / 'logs'
                        factory.assert_called_once_with(APP, expected / f'settings-scroll-{os.getpid()}.jsonl')
                    finally:
                        del APP._settings_scroll_capture
            path = Path(temporary) / 'wheel.jsonl'
            capture = SettingsScrollCapture(APP, path)
            area = QScrollArea()
            editor = QLineEdit('private draft')
            area.setWidget(editor)
            event = QWheelEvent(QPointF(), QPointF(), QPoint(), QPoint(0, -120),
                                Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
            try:
                self.assertFalse(capture.eventFilter(editor, event))
                if sys.platform == 'win32':
                    message = wintypes.MSG()
                    message.message = 0x20A
                    message.wParam = (0xff88 << 16)
                    self.assertEqual(capture.nativeEventFilter(b'windows_generic_MSG',
                                                              ctypes.addressof(message)), (False, 0))
                for _ in range(1300):
                    capture.eventFilter(editor, event)
                records = [json.loads(line) for line in path.read_text().splitlines()]
                self.assertEqual(len(records), 1200)
                self.assertEqual(records[1]['areas'][0]['kind'], 'QScrollArea')
                self.assertNotIn('private draft', path.read_text())
                if sys.platform == 'win32':
                    self.assertEqual(records[2]['delta'], -120)
            finally:
                APP.removeEventFilter(capture)
                APP.removeNativeEventFilter(capture)
                capture.deleteLater()
                dispose(area)

    def tearDown(self):
        theme.configure_appearance({**config.DEFAULT_SETTINGS})
        theme.set_skin_active(False)
        theme.apply('dark')

    def test_preferences_validation_and_accent_survive_mode_changes(self):
        from ddm.appearance_preferences import DEFAULTS, normalize
        from ddm.settings_focus import normalize_wheel_speed
        self.assertEqual(normalize({'appearance_accent': 'red; color: black',
                                    'appearance_font': 'font"; color:red'}), DEFAULTS)
        for invalid in (0, 5, True, '3'):
            self.assertEqual(normalize_wheel_speed(invalid), 1)
        theme.configure_appearance({'appearance_accent': '#fff000', 'appearance_font': 'Segoe UI'})
        for mode in ('dark', 'light', 'system', 'dark'):
            theme.apply(mode)
            self.assertNotEqual(theme.ACCENT, '#007BA8' if theme.is_light() else '#00a1d6')
            self.assertIn('"Segoe UI"', theme.FONT_FAMILY)
            self.assertTrue(QColor(theme.ACCENT).isValid())

    def test_palette_header_stays_in_place_during_layout_and_reversal(self):
        from ddm.settings_appearance import AppearanceSettingsPage

        page = AppearanceSettingsPage(deepcopy(config.DEFAULT_SETTINGS))
        self.addCleanup(dispose, page)
        editor = page.theme_editor
        label = next(w for w in editor.findChildren(QLabel) if w.text() == '主题色')
        button = editor.swatch_palette.buttons['custom']

        class Watch(QObject):
            def eventFilter(self, obj, event):
                if event.type() in (QEvent.Move, QEvent.Resize, QEvent.Paint):
                    centers.add(tuple(w.mapTo(page, w.rect().center()).y() for w in (label, button)))
                return False

        watch = Watch()
        page.show()
        for width in (520, 1040):
            page.resize(width, 650)
            settle()
            centers = {tuple(w.mapTo(page, w.rect().center()).y() for w in (label, button))}
            for widget in (label, button):
                widget.installEventFilter(watch)
            with patch('ddm.motion.enabled', return_value=True):
                for duration in (150, 150, 42, 38, 150, 150):
                    button.click()
                    editor._reveal.setCurrentTime(duration)
                    settle()
            for widget in (label, button):
                widget.removeEventFilter(watch)
            self.assertEqual(len(centers), 1, (width, centers))

    def test_custom_accent_board_is_created_on_demand_and_reused_after_reset(self):
        from ddm.settings_theme_editor import SettingsThemeEditor
        from ddm.ui.color_dialog import ColorBoard

        editor = SettingsThemeEditor({})
        self.addCleanup(dispose, editor)
        editor.swatch_palette.buttons['#20b976'].click()
        editor.set_values({'appearance_accent': '#3582c4'})
        self.assertIsNone(editor.findChild(ColorBoard))
        # The control library can request the board before the swatch is clicked.
        board = editor.color_board
        self.assertTrue(editor.custom_controls.isHidden())
        editor.swatch_palette.buttons['custom'].click()
        self.assertEqual(board.currentColor().name(), '#3582c4')
        editor.set_values({})
        self.assertTrue(editor.custom_controls.isHidden())
        editor.swatch_palette.buttons['custom'].click()
        self.assertIs(editor.color_board, board)
        self.assertEqual(board.currentColor(), QColor(theme.ACCENT))

    def test_palette_reverses_without_resizing_the_color_field(self):
        from ddm.settings_theme_editor import SettingsThemeEditor

        editor = SettingsThemeEditor({})
        self.addCleanup(dispose, editor)
        editor.show()
        settle()
        button = editor.swatch_palette.buttons['custom']
        with patch('ddm.motion.enabled', return_value=True):
            button.click()
            editor._reveal.setCurrentTime(42)
            settle()
            height = editor.custom_controls.maximumHeight()
            self.assertGreater(height, 0)
            self.assertLess(height, editor._board.height())
            self.assertEqual(editor._board.height(), editor._board.sizeHint().height())
            self.assertAlmostEqual(editor._effect.progress, .643, places=2)
            button.click()
            self.assertEqual(editor.custom_controls.maximumHeight(), height)
            editor._reveal.setCurrentTime(42)
            self.assertLess(editor.custom_controls.maximumHeight(), height)
            editor._reveal.setCurrentTime(150)
            self.assertTrue(editor.custom_controls.isHidden())
        with patch('ddm.motion.enabled', return_value=False):
            button.click()
            self.assertFalse(editor.custom_controls.isHidden())
            self.assertFalse(editor._effect.isEnabled())
            button.click()
            self.assertTrue(editor.custom_controls.isHidden())

    def test_rainbow_accent_swatch_applies_valid_color_and_restores_saved_selection(self):
        from ddm.settings_search import reveal_setting
        from ddm.ui.color_dialog import ColorBoard

        settings = deepcopy(config.DEFAULT_SETTINGS)
        dialog = SettingsDialog(settings, {}, preview=True)
        dialog._auto_save_enabled = True
        dialog.resize(760, 530)
        dialog.show()
        dialog.nav.setCurrentRow(dialog.PAGE_INDEX['appearance'])
        settle()

        def save(changes):
            settings.update(changes.get('settings', {}))
            dialog.auto_save.acknowledge()

        dialog.auto_save.requested.connect(save)
        try:
            page = dialog.appearance_page
            editor = page.theme_editor
            palette = editor.swatch_palette
            rainbow = palette.buttons['custom']
            self.assertEqual(list(palette.buttons)[-1], 'custom')
            self.assertEqual(rainbow.accessibleName(), '自定义主题色')
            self.assertNotIn('自定义色值', [label.text() for label in editor.findChildren(QLabel)])
            self.assertTrue(editor.custom_controls.isHidden())
            reveal_setting(page, '主题', '自定义主题色')
            self.assertIsNone(editor.findChild(ColorBoard))

            rainbow.click()
            settle()
            self.assertTrue(rainbow.isChecked())
            self.assertTrue(editor.color_board.isVisible())
            self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0)
            hex_edit = editor.color_board.hex_edit
            hex_edit.setText('#12345Z')
            self.assertFalse(editor.apply_color.isEnabled())
            hex_edit.setText('#3582C4')
            self.assertTrue(editor.apply_color.isEnabled())
            dialog.auto_save.flush()
            self.assertEqual(settings['appearance_accent'], '')
            self.assertEqual(editor.values()['appearance_accent'], '')

            editor.apply_color.click()
            QTest.qWait(190)
            dialog.auto_save.flush()
            self.assertEqual(settings['appearance_accent'], '#3582c4')
            self.assertTrue(editor.custom_controls.isHidden())
            self.assertTrue(rainbow.isChecked())
        finally:
            dispose(dialog)

        reopened = SettingsDialog(settings, {}, preview=True)
        try:
            editor = reopened.appearance_page.theme_editor
            palette = editor.swatch_palette
            self.assertTrue(palette.buttons['custom'].isChecked())
            palette.buttons['custom'].click()
            self.assertEqual(editor.color_board.currentColor().name(), '#3582c4')
            palette.buttons[''].click()
            self.assertEqual(editor.values()['appearance_accent'], '')
            self.assertTrue(editor.custom_controls.isHidden())
            self.assertTrue(palette.buttons[''].isChecked())
        finally:
            dispose(reopened)

    def test_auto_save_and_reopen_theme_material_and_card_layout(self):
        settings = deepcopy(config.DEFAULT_SETTINGS)
        dialog = SettingsDialog(settings, {}, preview=True)
        dialog._auto_save_enabled = True
        dialog.resize(1400, 850)
        dialog.show()
        settle()
        def save(changes):
            settings.update(changes.get('settings', {}))
            dialog.auto_save.acknowledge()
        dialog.auto_save.requested.connect(save)
        try:
            dialog.nav.setCurrentRow(1)
            settle()
            page = dialog.appearance_page
            hwnd = int(dialog.winId())
            palette = page.theme_editor.swatch_palette
            palette.buttons['#8866ee'].click()
            self.assertTrue(palette.buttons['#8866ee'].isChecked())
            blue = palette.buttons['']
            default_blue = QColor('#007ba8' if theme.is_light() else '#00a1d6')
            if blue.underMouse():
                default_blue = default_blue.lighter(110)
            image = blue.grab().toImage()
            point = blue.rect().center() * image.devicePixelRatio()
            self.assertEqual(image.pixelColor(point), default_blue)
            fonts = QFontDatabase.families()
            family = 'Segoe UI' if 'Segoe UI' in fonts else fonts[0]
            page.theme_editor.font.setCurrentIndex(page.theme_editor.font.findData(family))
            page.theme_editor.font_size.setValue(17)
            material = page.material_editor
            material.controls['settings_glass_enabled'].setChecked(True)
            material.controls['settings_segment_motion'].setChecked(True)
            material.set_values({**material.values(), 'settings_glass_blur': 13})
            material.sliders['settings_glass_opacity'][0].setValue(52)
            layout = dialog.general_page.interface.card_layout
            layout.buttons['vertical'].click()
            settle()
            self.assertEqual(int(dialog.winId()), hwnd)
            self.assertTrue(dialog.isVisible())
            for index in (0, 1, 2, 3, 4, 5, 6):
                dialog.nav.setCurrentRow(index)
                settle()
                current = dialog.general_page if index == 0 else dialog._loaded_pages[index]
                if hasattr(current, 'sections'):
                    self.assertEqual(current.sections.columns, 1)
            dialog.auto_save.flush()
            self.assertEqual(settings['settings_card_layout'], 'vertical')
            self.assertEqual(settings['appearance_accent'], '#8866ee')
            self.assertEqual(settings['appearance_font'], family)
            self.assertEqual(settings['appearance_font_size'], 17)
            self.assertTrue(settings['settings_segment_motion'])
            self.assertTrue(settings['settings_glass_enabled'])
        finally:
            dispose(dialog)
        reopened = SettingsDialog(settings, {}, preview=True)
        reopened.set_host_layout(False, (0, 0, 1600, 1000))
        reopened.resize(1400, 850)
        reopened.show()
        try:
            reopened.nav.setCurrentRow(1)
            settle()
            page = reopened.appearance_page
            self.assertEqual(page.sections.columns, 1)
            self.assertEqual(page.theme_editor.values()['appearance_accent'], '#8866ee')
            self.assertEqual(page.theme_editor.values()['appearance_font'], family)
            self.assertEqual(page.theme_editor.font_size.value(), 17)
            for key in ('settings_glass_enabled', 'settings_segment_motion'):
                switch = page.material_editor.controls[key]
                self.assertTrue(switch.isChecked())
                self.assertEqual(switch._position, 1., 'Reloaded enabled values must also paint as enabled')
            self.assertEqual(page.material_editor.values()['settings_glass_blur'], 13)
            self.assertEqual(page.material_editor.sliders['settings_glass_opacity'][0].value(), 52)
            card_layout = reopened.general_page.interface.card_layout
            card_layout.buttons['auto'].click()
            settle()
            self.assertEqual(reopened.property('settings_card_layout'), 'auto')
            self.assertEqual(page.sections.columns, 2)
        finally:
            dispose(reopened)

    def test_live_glass_uses_alpha_not_wallpaper_and_keeps_window_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'wallpaper.png'
            image = QImage(200, 200, QImage.Format_RGB32)
            image.fill(QColor('red'))
            image.save(str(path))
            window = SettingsWindow()
            window.resize(400, 240)
            window.show()
            try:
                hwnd = int(window.winId())
                for mode in ('dark', 'light'):
                    theme.apply(mode)
                    with patch('ddm.settings_window.apply_blur', return_value=True):
                        window.set_material(dict(settings_glass_enabled=True, settings_glass_opacity=20,
                                                 settings_backdrop_path=str(path)))
                        surface = window.grab().toImage()
                        color = surface.pixelColor(surface.width() // 2, surface.height() // 2)
                        self.assertAlmostEqual(color.alpha(), 51, delta=1)
                        self.assertNotEqual(color.name(), '#ff0000')
                        window.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': 80})
                        opaque = window.grab().toImage()
                        self.assertGreater(opaque.pixelColor(200, 180).alpha(), color.alpha())
                    with patch('ddm.settings_window.apply_blur', return_value=False):
                        window.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': 0})
                        self.assertEqual(window.grab().toImage().pixelColor(200, 180).alpha(), 255)
                    self.assertEqual(int(window.winId()), hwnd)
                    self.assertTrue(window.isVisible())
                    self.assertEqual(window.windowOpacity(), 1)
            finally:
                dispose(window)

    def test_segment_motion_interrupts_and_keyboard_reduced_motion_snap(self):
        root = QWidget()
        root.setProperty('settings_segment_motion', True)
        row = QVBoxLayout(root)
        control = SegmentedControl((('a', '甲'), ('b', '乙'), ('c', '丙')))
        control.setFixedWidth(260)
        row.addWidget(control)
        root.show()
        settle()
        try:
            selection = control._selection
            with patch('ddm.motion.enabled', return_value=True):
                QTest.mouseClick(control.buttons['c'], Qt.LeftButton)
                self.assertTrue(control.buttons['c']._pointer_focus)
                self.assertEqual(control.value(), 'c')
                self.assertTrue(selection._timer.isActive())
                # Deliver a deterministic frame before interrupting the transition.
                start = selection.rect
                with patch.object(selection, '_frame_clock') as clock:
                    clock.restart.return_value = 16
                    selection._timer.timeout.emit()
                self.assertNotEqual(selection.rect, start)
                self.assertNotEqual(selection.rect, control._segment_rects()['c'])
                interrupted = selection.rect
                QTest.mousePress(control.buttons['a'], Qt.LeftButton)
                self.assertEqual(selection.rect, interrupted)
                self.assertFalse(selection._timer.isActive())
                QTest.mouseRelease(control.buttons['a'], Qt.LeftButton)
                self.assertEqual(control.value(), 'a')
                self.assertTrue(selection._timer.isActive())
                control.buttons['b'].setFocus()
                QTest.keyClick(control.buttons['b'], Qt.Key_Space)
                self.assertEqual(control.value(), 'b')
                self.assertFalse(control.buttons['b']._pointer_focus)
                self.assertEqual(selection.rect, control._segment_rects()['b'])
                self.assertFalse(selection._timer.isActive())
                control.setValue('c')
                self.assertEqual(selection.rect, control._segment_rects()['c'])
            with patch('ddm.motion.enabled', return_value=False):
                QTest.mouseClick(control.buttons['a'], Qt.LeftButton)
                self.assertEqual(selection.rect, control._segment_rects()['a'])
            root.hide()
            self.assertFalse(selection._timer.isActive())
        finally:
            dispose(root)

    def test_saved_segment_motion_reaches_layout_picker(self):
        from ddm.app import MainWindow
        from ddm.settings_autosave_apply import apply_changes

        state = {'plugins_enabled': [], 'settings': {'settings_segment_motion': True, 'close_behavior': 'exit'}}
        with tempfile.TemporaryDirectory() as directory, \
                patch('ddm.plugins.DEFAULT_PLUGINS_DIR', directory), \
                patch('ddm.app.QTimer.singleShot'), patch.object(MainWindow, 'sync_danmaku'):
            window = MainWindow([], layout_id='2x2', state=state)
            self.addCleanup(dispose, window)
            window.resize(1280, 800)
            window.show()
            settle()
            window.sidebar.presentation_control.layout_picker.open_layout_picker()
            picker = window.sidebar._picker
            tabs = picker.tabs
            selection = tabs._selection
            self.assertIs(tabs.window(), picker)
            self.assertIn('直播间组合', tabs.buttons)
            with patch('ddm.motion.enabled', return_value=True):
                QTest.mouseClick(tabs.buttons['自定义布局'], Qt.LeftButton)
                self.assertEqual(picker.group(), '自定义布局')
                self.assertTrue(selection._timer.isActive())
                apply_changes(window, {'settings': {'settings_segment_motion': False}})
                self.assertEqual(selection.rect, tabs._segment_rects()['自定义布局'])
                self.assertFalse(selection._timer.isActive())
                QTest.mouseClick(tabs.buttons['竖屏布局'], Qt.LeftButton)
                self.assertEqual(picker.group(), '竖屏布局')
                self.assertEqual(selection.rect, tabs._segment_rects()['竖屏布局'])
                apply_changes(window, {'settings': {'settings_segment_motion': True}})
                QTest.mouseClick(tabs.buttons['普通布局'], Qt.LeftButton)
                self.assertTrue(selection._timer.isActive())
            picker.close()

    def test_local_gallery_selection_and_mask_keep_saved_strength(self):
        from types import SimpleNamespace
        from ddm.skin_settings import SkinSettings
        from ddm.skins import SkinController
        with tempfile.TemporaryDirectory() as directory, patch.object(config, 'REPO', directory):
            folder = Path(directory) / 'utils/skins'
            folder.mkdir(parents=True)
            image = QImage(100, 60, QImage.Format_RGB32)
            image.fill(QColor('#cc8855'))
            image.save(str(folder / 'fixture.png'))
            owner = QMainWindow()
            owner.settings = deepcopy(config.DEFAULT_SETTINGS)
            owner.settings['skin_mask'] = 47
            owner.setCentralWidget(QWidget())
            owner.sidebar = SimpleNamespace(**{name: QPushButton() for name in (
                'refresh_button', 'appearance_button', 'toggle_button', 'settings_button',
                'layout_button', 'import_button', 'add_button')})
            controller = owner.skin_controller = SkinController(owner)
            def set_skin(values):
                owner.settings.update(values)
                controller.refresh()
            owner.set_skin = set_skin
            controller.refresh()
            editor = SkinSettings(owner.settings, controller)
            editor.show()
            settle()
            try:
                self.assertIn('背景图库', [label.text() for label in editor.findChildren(QLabel)])
                self.assertIn('重复导入会保留副本。', editor.choose.toolTip())
                self.assertEqual(editor.gallery.count(), 3)
                item = editor.gallery.item(1)
                self.assertEqual(editor.gallery.visualItemRect(editor.gallery.item(0)).size(),
                                 editor.gallery.visualItemRect(item).size())
                self.assertIs(editor.choose, editor.gallery.import_button)
                self.assertIs(editor.choose.parentWidget(), editor.gallery.viewport())
                self.assertIs(editor.video_mode.parentWidget(), editor.video_mode_row)
                self.assertIs(editor.video_toggle.parentWidget(), editor.video_row)
                self.assertEqual(editor.gallery.visualItemRect(item).size(), editor.choose.size())
                self.assertGreater(editor.gallery.gridSize().width(), editor.gallery.gridSize().height())
                self.assertIn('默认背景', editor.gallery.item(0).toolTip())
                self.assertIn(str(folder.resolve()), editor.gallery_folder.toolTip())
                self.assertIn('类型：图片', item.toolTip())
                self.assertIn(str((folder / 'fixture.png').resolve()), item.toolTip())
                with patch('PySide6.QtGui.QDesktopServices.openUrl', return_value=True) as open_folder:
                    editor.gallery_folder.click()
                    self.assertEqual(Path(open_folder.call_args.args[0].toLocalFile()), folder.resolve())
                QTest.mouseClick(editor.gallery.viewport(), Qt.LeftButton,
                                 pos=editor.gallery.visualItemRect(item).center())
                wait_for_gallery_image(editor)
                self.assertEqual(owner.settings['skin_background'], 'utils/skins/fixture.png')
                self.assertEqual(editor.status.text(), '当前背景')
                self.assertTrue(editor.background_name.isVisible())
                self.assertEqual(editor.background_name.toolTip(), 'fixture.png')
                self.assertEqual(len(list(folder.iterdir())), 1)
                self.assertIsNotNone(controller.layer.image)
                with patch('ddm.skin_settings.QFileDialog.getOpenFileName', return_value=('', '')) as picker:
                    QTest.mouseClick(editor.choose, Qt.LeftButton)
                    self.assertEqual(picker.call_count, 1)
                    self.assertFalse(editor.choose.hasFocus())
                self.assertEqual(owner.settings['skin_background'], 'utils/skins/fixture.png')
                choose = editor.choose
                editor.gallery.refresh()
                settle()
                self.assertIs(editor.gallery.import_button, choose)
                self.assertTrue(choose.isVisible())
                self.assertEqual(editor.gallery.currentItem().data(Qt.UserRole), 'utils/skins/fixture.png')
                with patch('ddm.skin_settings.QFileDialog.getOpenFileName', return_value=(str(folder / 'fixture.png'), '')):
                    QTest.mouseClick(choose, Qt.LeftButton)
                    for _ in range(100):
                        if editor.job is None:
                            break
                        QTest.qWait(20)
                self.assertIsNone(editor.job)
                self.assertEqual(editor.gallery.count(), 4)
                self.assertIs(editor.gallery.import_button, choose)
                self.assertNotEqual(owner.settings['skin_background'], 'utils/skins/fixture.png')
                self.assertTrue((Path(directory) / owner.settings['skin_background']).is_file())
                self.assertEqual(editor.gallery.currentItem().data(Qt.UserRole), owner.settings['skin_background'])
                editor._select_background('utils/skins/fixture.png')
                wait_for_gallery_image(editor)
                editor.mask_toggle.click()
                self.assertFalse(owner.settings['skin_mask_enabled'])
                self.assertEqual(owner.settings['skin_mask'], 47)
                self.assertEqual(controller.layer.mask, 0)
                self.assertFalse(editor.mask_slider.isEnabled())
                editor.mask_toggle.click()
                self.assertEqual(controller.layer.mask, 47)
                self.assertTrue(editor.mask_slider.isEnabled())
                editor._select_background('utils/skins/missing.png')
                wait_for_gallery_image(editor)
                self.assertEqual(owner.settings['skin_background'], 'utils/skins/fixture.png')
                self.assertTrue(editor.background_name.isHidden())
                package = dict(version=1, owner='fixture', name='Fixture', mask=22,
                               path=str(folder / 'fixture.png'), parts={})
                owner.plugins = SimpleNamespace(active_skin=lambda: package)
                controller.refresh()
                self.assertEqual(editor.mask_slider.value(), 22)
                self.assertFalse(editor.gallery.isEnabled())
                self.assertFalse(editor.mask_toggle.isEnabled())
                self.assertFalse(choose.isEnabled())
                self.assertTrue(editor.background_name.isHidden())
                editor._select_background('')
                self.assertEqual(owner.settings['skin_background'], 'utils/skins/fixture.png')
            finally:
                dispose(editor)
                controller.stop()
                dispose(owner)

    def test_background_filename_is_emphasized_with_full_tooltip_at_narrow_width(self):
        from ddm.skin_settings import SkinSettings

        filename = '雨夜港湾-' + 'BackgroundName' * 5 + '.png'
        stored_name = 'a' * 32 + '_' + filename
        with tempfile.TemporaryDirectory() as directory, patch.object(config, 'DATA_ROOT', directory):
            editor = SkinSettings({'skin_background': 'utils/skins/' + stored_name})
            editor.setStyleSheet(theme.qss())
            editor.show()
            try:
                editor.resize(350, 520)
                settle()
                name = editor.background_name
                self.assertTrue(name.isVisible())
                self.assertEqual(editor.status.text(), '当前背景')
                self.assertGreater(name.font().pixelSize(), editor.status.font().pixelSize())
                self.assertTrue(name.font().bold())
                self.assertLess(editor.status.geometry().right(), name.x())
                self.assertEqual(editor.status.geometry().center().y(), name.geometry().center().y())
                self.assertTrue(name.text().endswith('…'))
                self.assertEqual(name.toolTip(), filename)
                self.assertEqual(name.accessibleName(), filename)
                self.assertEqual(editor.width(), 350)
                editor.resize(1500, 520)
                settle()
                self.assertEqual(name.text(), filename)
                editor.reset()
                self.assertTrue(name.isHidden())
                self.assertEqual(editor.status.text(), '当前：默认背景')
            finally:
                dispose(editor)

    def test_gallery_decodes_off_thread_and_default_wins_over_an_inflight_image(self):
        from threading import Event, get_ident
        from ddm import skin_assets
        from ddm.skin_background import BackgroundLayer
        from ddm.skin_settings import SkinSettings
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as directory, patch.object(config, 'REPO', directory):
            root = QWidget()
            root.setObjectName('Root')
            sidebar = QWidget(root)
            sidebar.setObjectName('Sidebar')
            layer = BackgroundLayer(root, root)
            theme.apply('dark')
            root_style = root.styleSheet()
            sidebar_style = sidebar.styleSheet()
            folder = Path(directory) / 'utils/skins'
            folder.mkdir(parents=True)
            path = folder / 'slow.png'
            image = QImage(60, 40, QImage.Format_RGB32)
            image.fill(QColor('#be7040'))
            self.assertTrue(image.save(str(path)))
            settings = {'skin_mask': 47}
            applied = []

            def apply(values):
                applied.append(values)
                settings.update(values)
                selected = values['skin_background']
                theme.set_skin_active(bool(selected), True)
                # The gallery resolves the path before decoding. The layer may
                # receive a different spelling of the same managed file.
                layer.load(str(Path(directory) / 'utils' / '..' / selected) if selected else '')

            owner = SimpleNamespace(settings=settings, set_skin=apply)
            editor = SkinSettings(settings)
            editor.controller = SimpleNamespace(window=owner, layer=layer, override=None, error='')
            editor.changed.connect(apply)
            editor.show()
            relative = 'utils/skins/slow.png'
            entered, release = Event(), Event()
            threads = []
            read = skin_assets.read_image

            def slow_read(filename):
                threads.append(get_ident())
                entered.set()
                release.wait(2)
                return read(filename)

            try:
                with patch.object(skin_assets, 'read_image', side_effect=slow_read), \
                        patch('ddm.skin_background.read_image', side_effect=AssertionError('Image decoded again')), \
                        patch.object(theme, 'apply', side_effect=AssertionError('Global theme reapplied')), \
                        patch.object(root, 'setStyleSheet', side_effect=AssertionError('Root stylesheet replaced')), \
                        patch.object(sidebar, 'setStyleSheet', side_effect=AssertionError('Sidebar stylesheet replaced')):
                    editor._select_background(relative)
                    self.assertTrue(entered.wait(1))
                    self.assertNotEqual(threads[0], get_ident())
                    self.assertEqual(applied, [])
                    editor.clear.click()
                    self.assertEqual([state['skin_background'] for state in applied], [''])
                    release.set()
                    wait_for_gallery_image(editor)
                    self.assertIsNone(layer.image)
                    editor._select_background(relative)
                    wait_for_gallery_image(editor)
                    self.assertEqual(layer.image.pixelColor(0, 0), QColor('#be7040'))
                    self.assertEqual(root.property('skinBackground'), 'dark')
                    self.assertEqual(sidebar.property('skinBackground'), 'dark')
                    self.assertEqual(root.styleSheet(), root_style)
                    self.assertEqual(sidebar.styleSheet(), sidebar_style)
                    editor._select_background('')
                    self.assertIsNone(layer.image)
                    self.assertIsNone(root.property('skinBackground'))
                    self.assertIsNone(sidebar.property('skinBackground'))
                    self.assertEqual(root.styleSheet(), root_style)
                    self.assertEqual(sidebar.styleSheet(), sidebar_style)
                    self.assertEqual([state['skin_background'] for state in applied], ['', relative, ''])
            finally:
                release.set()
                wait_for_gallery_image(editor)
                dispose(editor)
                dispose(root)
                theme.set_skin_active(False)

    def test_gallery_keeps_managed_paths_and_file_metadata_on_first_show(self):
        from datetime import datetime
        from ddm.skin_gallery import SkinGallery

        with tempfile.TemporaryDirectory() as directory, patch.object(config, 'REPO', directory), \
                patch('ddm.skin_gallery.QThreadPool'):
            folder = Path(directory) / 'utils/skins'
            folder.mkdir(parents=True)
            asset = folder / ('a' * 32 + '_wall.PNG')
            asset.touch()
            (folder / 'b.png').touch()
            (folder / 'other.png').mkdir()
            (folder / 'ignored.txt').touch()
            gallery = SkinGallery()
            try:
                self.assertTrue(gallery.gridSize().isEmpty())
                relative = asset.relative_to(directory).as_posix()
                gallery.set_current(relative)
                gallery.resize(480, gallery.height())
                gallery.show()
                width = (gallery.width() - gallery.verticalScrollBar().sizeHint().width() - 1) // 3
                self.assertEqual(gallery.gridSize().toTuple(), (width, gallery.ROW_HEIGHT))
                self.assertEqual(gallery.count(), 4)
                item = gallery.currentItem()
                self.assertIs(item, gallery.item(1))
                self.assertEqual(item.text(), 'wall.PNG')
                self.assertEqual(item.data(Qt.UserRole), relative)
                modified = datetime.fromtimestamp(asset.stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S')
                self.assertIn('导入时间：' + modified, item.toolTip())
                self.assertIn('位置：' + str(asset.resolve()), item.toolTip())
                gallery.set_current('')
                self.assertIs(gallery.currentItem(), gallery.item(0))
            finally:
                dispose(gallery)

    def test_gallery_covers_thumbnail_and_keeps_import_drop_contract(self):
        from PySide6.QtCore import QMimeData, QUrl
        from PySide6.QtGui import QDragEnterEvent, QDropEvent
        from PySide6.QtTest import QSignalSpy
        from ddm.skin_gallery import SkinGallery
        with tempfile.TemporaryDirectory() as directory, patch.object(config, 'REPO', directory):
            folder = Path(directory) / 'utils/skins'
            folder.mkdir(parents=True)
            image = QImage(100, 300, QImage.Format_RGB32)
            image.fill(QColor('#cc2222'))
            painter = QPainter(image)
            painter.fillRect(0, 100, 100, 100, QColor('#229944'))
            painter.end()
            source = folder / 'portrait.png'
            image.save(str(source))
            (folder / 'video.mp4').write_bytes(b'gallery listing fixture')
            gallery = SkinGallery()
            gallery.resize(480, gallery.height())
            gallery.show()
            settle()
            try:
                for _ in range(200):
                    if gallery.item(1).data(Qt.UserRole + 2) is not None:
                        break
                    QTest.qWait(10)
                self.assertIsNotNone(gallery.item(1).data(Qt.UserRole + 2))
                self.assertEqual(gallery.count(), 4)
                for width, columns in ((424, 3), (320, 2), (600, 4), (480, 3)):
                    gallery.resize(width, gallery.height())
                    settle()
                    first_row = [gallery.visualItemRect(gallery.item(i)) for i in range(columns)]
                    self.assertEqual(len({rect.y() for rect in first_row}), 1)
                    self.assertLessEqual(gallery.viewport().width() - first_row[-1].right() - 1,
                                         gallery.verticalScrollBar().sizeHint().width() + columns)
                    self.assertEqual(gallery.horizontalScrollBar().maximum(), 0)
                self.assertEqual(gallery.item(2).data(Qt.UserRole + 1), '视频')
                gallery.item(2).setData(Qt.UserRole + 2, gallery.item(1).data(Qt.UserRole + 2))
                self.assertEqual(gallery.visualItemRect(gallery.item(2)).size(), gallery.import_button.size())
                for mode in ('dark', 'light'):
                    theme.apply(mode)
                    gallery.setStyleSheet(theme.qss())
                    settle()
                    rect = gallery.visualItemRect(gallery.item(1))
                    rendered = gallery.viewport().grab().toImage()
                    dpr = rendered.devicePixelRatio()
                    for point in (rect.topLeft() + QPoint(12, 12), rect.bottomRight() - QPoint(12, 12)):
                        self.assertEqual(rendered.pixelColor(round(point.x() * dpr), round(point.y() * dpr)).name(), '#229944')
                    video = gallery.visualItemRect(gallery.item(2))
                    # Identical cover, with a dark label and white text only on the video.
                    badge = [rendered.pixelColor(round((video.left() + x) * dpr),
                                                 round((video.top() + y) * dpr))
                             for x in range(12, 42) for y in range(12, 26)]
                    self.assertTrue(any(c.green() < 100 for c in badge))
                    self.assertTrue(any(c.red() > 180 for c in badge))
                    play = video.bottomRight() - QPoint(19, 19)
                    self.assertGreater(rendered.pixelColor(round(play.x() * dpr), round(play.y() * dpr)).red(), 200)
                    QTest.mouseClick(gallery.viewport(), Qt.LeftButton, pos=rect.center())
                    rendered = gallery.viewport().grab().toImage()
                    self.assertEqual(rendered.pixelColor(round((rect.left() + 4) * dpr),
                                                        round(rect.center().y() * dpr)).name(), theme.qcolor(theme.ACCENT).name())
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(str(source))])
                enter = QDragEnterEvent(QPoint(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
                gallery.import_button.dragEnterEvent(enter)
                self.assertTrue(enter.isAccepted())
                dropped = QSignalSpy(gallery.import_button.fileDropped)
                selected = QSignalSpy(gallery.selected)
                drop = QDropEvent(QPointF(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
                gallery.import_button.dropEvent(drop)
                self.assertTrue(drop.isAccepted())
                self.assertEqual(dropped.count(), 1)
                self.assertEqual(Path(dropped.at(0)[0]), source)
                self.assertEqual(selected.count(), 0)
                self.assertFalse(gallery.import_button.property('dragging'))
                mime.setUrls([QUrl('https://example.invalid/image.png')])
                enter = QDragEnterEvent(QPoint(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
                gallery.import_button.dragEnterEvent(enter)
                self.assertFalse(enter.isAccepted())
            finally:
                dispose(gallery)

    def test_normalization_switch_stays_next_to_its_label(self):
        from PySide6.QtWidgets import QLabel
        dialog = SettingsDialog(deepcopy(config.DEFAULT_SETTINGS), {}, preview=True)
        dialog.resize(1500, 850)
        dialog.show()
        dialog.nav.setCurrentRow(dialog.PAGE_INDEX['playback'])
        settle()
        try:
            card = dialog.general_page.playback.sections.section('normalization')
            switch = dialog.general_page._checks['volume_normalization']
            label = next(label for label in card.findChildren(QLabel) if label.buddy() is switch)
            gap = switch.mapTo(card, QPoint()).x() - label.mapTo(card, QPoint(label.width(), 0)).x()
            self.assertLessEqual(gap, 16)
            self.assertGreaterEqual(gap, 0)
        finally:
            dispose(dialog)

    def test_font_sizes_default_button_and_glass_group_are_readable(self):
        dialog = SettingsDialog(deepcopy(config.DEFAULT_SETTINGS), {}, preview=True)
        dialog.resize(760, 900)
        dialog.show()
        dialog.nav.setCurrentRow(1)
        settle()
        try:
            page = dialog.appearance_page
            header = page.scroll.widget().layout().itemAt(0).layout()
            self.assertEqual([header.itemAt(i).widget().text() for i in range(header.count())], ['外观'])
            size_hint = '字体与字号用于主界面、设置、按钮和列表；弹幕及视频内文字仍由各自设置控制。'
            theme_labels = page.sections.section('fonts').findChildren(QLabel)
            size_label = next(label for label in theme_labels if label.text() == '界面字号')
            self.assertEqual(size_label.toolTip(), size_hint)
            self.assertEqual(page.theme_editor.font_size.toolTip(), size_hint)
            self.assertNotIn(size_hint, [label.text() for label in theme_labels])
            for size in (11, 13, 20):
                page.theme_editor.font_size.setValue(size)
                settle()
                self.assertEqual(theme.FONT_CONTROL, size)
                heading = page.sections.section('theme').layout().itemAt(0).widget()
                self.assertEqual(heading.font().pixelSize(), size)
                palette = page.theme_editor.swatch_palette
                button = palette.buttons['']
                self.assertEqual(button.accessibleName(), '默认蓝色')
                self.assertTrue(button.isChecked())
                self.assertTrue(all(palette.rect().contains(swatch.geometry())
                                    for swatch in palette.buttons.values()))
                self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0)
                self.assertEqual(dialog.width(), 760)
            editor = page.material_editor
            material_labels = [label.text() for label in editor.findChildren(QLabel)]
            self.assertIn('毛玻璃效果', material_labels)
            self.assertNotIn('启用毛玻璃效果', material_labels)
            for key, hint in (
                    ('settings_glass_enabled', '设置窗口、公告详情和直播流信息使用系统模糊。'
                     '通知菜单和播放弹窗跟随底色不透明度。'),
                    ('settings_segment_motion', '点选或拖动时滑动切换。关闭系统动画后直接切换。')):
                control = editor.controls[key]
                name = next(label for label in editor.findChildren(QLabel) if label.buddy() is control)
                self.assertNotIn(hint, material_labels)
                self.assertEqual(name.toolTip(), hint)
                self.assertEqual(control.toolTip(), hint)
                self.assertEqual(control.accessibleDescription(), hint)
            self.assertNotIn('关闭卡片外投影与选择控件的阴影。', material_labels)
            for slider, _label in editor.sliders.values():
                self.assertTrue(editor.glass_parameters.isAncestorOf(slider))
                self.assertFalse(slider.isEnabled())
            self.assertNotIn('settings_glass_blur', editor.sliders)
            self.assertIn('当前平台不支持', editor.glass_heading.toolTip())
            editor.controls['settings_glass_enabled'].setChecked(True)
            self.assertTrue(all(slider.isEnabled() for slider, _label in editor.sliders.values()))
            with patch('ddm.settings_backdrop.blur_available', return_value=True):
                editor._sync_enabled()
                self.assertIn('由 Windows 控制', editor.glass_heading.toolTip())
        finally:
            dispose(dialog)

    def test_header_status_is_quiet_and_vertical_window_is_narrower(self):
        dialog = SettingsDialog(deepcopy(config.DEFAULT_SETTINGS), {}, preview=True)
        dialog.resize(1400, 900)
        dialog.show()
        try:
            for index in (0, 1, 2, 3, 4, 5, 6):
                dialog.nav.setCurrentRow(index)
                settle()
                self.assertTrue(dialog.reset_button.isHidden())
            for state in ('saving', 'saved'):
                dialog._auto_save_status(state, '')
                self.assertTrue(dialog.save_status.isHidden())
            dialog._auto_save_status('error', 'fixture failure')
            self.assertTrue(dialog.save_status.isVisible())
            self.assertTrue(dialog.retry_button.isVisible())
            dialog._auto_save_status('saved', '')
            self.assertTrue(dialog.save_status.isHidden())
            dialog.nav.setCurrentRow(1)
            dialog.general_page.interface.card_layout.buttons['vertical'].click()
            settle()
            self.assertLessEqual(dialog.width(), 1040)
            self.assertEqual(dialog.appearance_page.sections.columns, 1)
        finally:
            dispose(dialog)

    def test_wheel_changes_only_horizontal_sliders_and_chains_nested_lists(self):
        from PySide6.QtWidgets import QComboBox, QLabel, QListWidget, QScrollArea, QSlider, QSpinBox
        window = SettingsWindow()
        window.resize(620, 450)
        window.input_focus.set_wheel_speed(3)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        layout = QVBoxLayout(content)
        combo = QComboBox()
        combo.addItems(['甲', '乙', '丙'])
        spin = QSpinBox()
        spin.setRange(0, 100)
        spin.setValue(50)
        horizontal, vertical = QSlider(Qt.Horizontal), QSlider(Qt.Vertical)
        for slider in (horizontal, vertical):
            slider.setRange(0, 100)
            slider.setValue(50)
        nested = QListWidget()
        nested.addItems([str(index) for index in range(30)])
        nested.setFixedHeight(90)
        local_scroll = QScrollArea()
        local_scroll.setFixedHeight(90)
        local_content = QLabel('嵌套滚动区')
        local_content.setFixedHeight(400)
        local_scroll.setWidget(local_content)
        for widget in (combo, spin, horizontal, vertical, nested, local_scroll):
            layout.addWidget(widget)
        blank = QLabel('页面末尾')
        blank.setMinimumHeight(900)
        layout.addWidget(blank)
        scroll.setWidget(content)
        window.body_layout.addWidget(scroll)
        window.show()
        settle()
        def wheel(widget, delta=-120, pixels=0):
            point = widget.rect().center()
            event = QWheelEvent(QPointF(point), QPointF(widget.mapToGlobal(point)), QPoint(0, pixels),
                                QPoint(0, delta), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
            APP.sendEvent(widget, event)
            settle()
        try:
            for widget in (combo, spin, spin.lineEdit(), vertical):
                scroll.verticalScrollBar().setValue(0)
                wheel(widget)
                self.assertEqual(scroll.verticalScrollBar().value(), 3 * scroll.verticalScrollBar().singleStep())
                self.assertEqual(combo.currentIndex(), 0)
                self.assertEqual(spin.value(), 50)
                self.assertEqual(vertical.value(), 50)
            scroll.verticalScrollBar().setValue(0)
            wheel(horizontal)
            self.assertNotEqual(horizontal.value(), 50)
            self.assertEqual(scroll.verticalScrollBar().value(), 0)
            nested.verticalScrollBar().setValue(nested.verticalScrollBar().maximum())
            wheel(nested.viewport())
            self.assertGreater(scroll.verticalScrollBar().value(), 0)
            scroll.verticalScrollBar().setValue(0)
            nested.verticalScrollBar().setValue(0)
            wheel(nested.viewport())
            self.assertGreater(nested.verticalScrollBar().value(), 0)
            self.assertEqual(scroll.verticalScrollBar().value(), 0)
            wheel(local_scroll.viewport())
            self.assertEqual(local_scroll.verticalScrollBar().value(), local_scroll.verticalScrollBar().singleStep())
            self.assertEqual(scroll.verticalScrollBar().value(), 0)
            wheel(scroll.viewport(), pixels=-10)
            self.assertEqual(scroll.verticalScrollBar().value(), scroll.verticalScrollBar().singleStep())
        finally:
            dispose(window)

    def test_appearance_page_wheel_moves_its_outer_scroll_area(self):
        dialog = SettingsDialog(deepcopy(config.DEFAULT_SETTINGS), {}, preview=True)
        dialog.resize(1200, 500)
        dialog.show()
        dialog.nav.setCurrentRow(1)
        settle()
        try:
            page = dialog.appearance_page
            scroll = page.scroll
            scroll.widget().setMinimumHeight(1200)
            scroll.widget().updateGeometry()
            settle()
            self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
            scroll.verticalScrollBar().setValue(0)
            point = scroll.viewport().rect().center()
            values = []
            for _ in range(6):
                event = QWheelEvent(QPointF(point), QPointF(scroll.viewport().mapToGlobal(point)), QPoint(),
                                    QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
                APP.sendEvent(scroll.viewport(), event)
                settle()
                values.append(scroll.verticalScrollBar().value())
            self.assertEqual(values, sorted(values))
            self.assertGreater(values[-1], values[0])
            speed = dialog.general_page.interface.wheel_speed
            speed.setCurrentIndex(speed.findData(4))
            scroll.verticalScrollBar().setValue(0)
            APP.sendEvent(scroll.viewport(), QWheelEvent(
                QPointF(point), QPointF(scroll.viewport().mapToGlobal(point)), QPoint(), QPoint(0, -120),
                Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
            self.assertEqual(scroll.verticalScrollBar().value(), 4 * values[0])
            dialog.general_page.interface.reset()
            self.assertEqual(speed.currentData(), 1)
            self.assertEqual(dialog.property('settings_wheel_speed'), 1)
        finally:
            dispose(dialog)

    def test_settings_wheel_speed_auto_saves_and_reopens(self):
        settings = deepcopy(config.DEFAULT_SETTINGS)
        dialog = SettingsDialog(settings, {}, preview=True)
        dialog.auto_save.start()
        saved = []
        dialog.auto_save.requested.connect(saved.append)
        try:
            control = dialog.general_page.interface.wheel_speed
            self.assertEqual(control.currentData(), 1)
            self.assertTrue(dialog.general_page.isAncestorOf(control))
            self.assertFalse(hasattr(dialog.appearance_page.material_editor, 'wheel_speed'))
            control.setCurrentIndex(control.findData(3))
            dialog.auto_save.flush()
            self.assertEqual(saved, [{'settings': {'settings_wheel_speed': 3}}])
            settings.update(saved[0]['settings'])
            dialog.auto_save.acknowledge()
        finally:
            dispose(dialog)
        reopened = SettingsDialog(settings, {}, preview=True)
        try:
            self.assertEqual(reopened.property('settings_wheel_speed'), 3)
            self.assertEqual(reopened.general_page.interface.wheel_speed.currentData(), 3)
        finally:
            dispose(reopened)


if __name__ == '__main__':
    unittest.main()
