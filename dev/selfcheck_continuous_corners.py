"""Shape, style-state, theme and native content regressions without user data."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ['DDM_NO_SAVE'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QCheckBox, QFontComboBox, QFrame, QLineEdit, QMenu, QPushButton, QStyle,
                              QToolButton, QVBoxLayout, QWidget)
from ddm import theme
from ddm import continuous_corners as corners
from ddm.corner_geometry import continuous_path

APP = QApplication.instance() or QApplication([])


class ContinuousCornersTests(unittest.TestCase):
    def setUp(self):
        theme.apply('dark')
        self.host = QWidget()
        self.host.setAttribute(Qt.WA_DontShowOnScreen)
        self.host.resize(400, 500)
        self.box = QVBoxLayout(self.host)

    def tearDown(self):
        self.host.close()
        self.host.deleteLater()
        APP.processEvents()

    def show(self):
        self.host.show()
        APP.processEvents()

    def test_style_changes_share_one_global_stylesheet_read_until_next_change(self):
        surface = corners.SurfaceFilter(APP)
        button = QPushButton(self.host)
        button.setObjectName('ProbeButton')
        style_event = QEvent(QEvent.StyleChange)
        with patch.object(APP, 'styleSheet', side_effect=[
            '#ProbeButton {border-radius: 3px;}', '#ProbeButton {border-radius: 8px;}'
        ]) as read_style:
            for widget in (self.host, button):
                surface.eventFilter(widget, style_event)
            read_style.assert_not_called()
            self.assertEqual(surface.values(button)['border-radius'], '3px')
            surface.eventFilter(button, QEvent(QEvent.FontChange))
            self.assertEqual(surface.values(button)['border-radius'], '3px')
            read_style.assert_called_once()
            surface.eventFilter(button, style_event)
            self.assertEqual(surface.values(button)['border-radius'], '8px')

    def test_leaf_backdrop_does_not_discard_unrelated_surface_cache(self):
        parent = QWidget(self.host)
        parent.setStyleSheet(corners.stylesheet(
            'QWidget[roomBackdrop="true"] #Child { border-radius: 9px; }'))
        child = QWidget(parent)
        child.setObjectName('Child')
        leaf = QWidget(self.host)
        surface = corners._filter
        before = surface.values(child)
        leaf.setProperty('roomBackdrop', True)
        self.assertIs(surface.values(child), before)
        parent.setProperty('roomBackdrop', True)
        self.assertEqual(surface.values(child)['border-radius'], '9px')

    def test_continuous_curve_differs_from_circle_but_keeps_bounds(self):
        rect = QRectF(0, 0, 100, 60)
        path = continuous_path(rect, 12)
        ordinary = QPainterPath()
        ordinary.addRoundedRect(rect, 12, 12)
        self.assertEqual(path.boundingRect(), rect)
        self.assertNotEqual(path, ordinary)
        self.assertTrue(path.contains(rect.center()))
        self.assertFalse(path.contains(QPointF(0, 0)))
        self.assertTrue(path.contains(QPointF(50, .01)))
        for point in (QPointF(1,20),QPointF(8,8),QPointF(3,3)):
            self.assertEqual(path.contains(point), path.contains(QPointF(100-point.x(),point.y())))

    def test_circles_capsules_and_square_corners_are_preserved(self):
        for width,height in ((32,32),(120,32)):
            rect = QRectF(0,0,width,height)
            circle = QPainterPath()
            circle.addRoundedRect(rect, height/2, height/2)
            self.assertEqual(continuous_path(rect,height/2), circle)
        path = continuous_path(QRectF(0,0,100,60), 10, corners=(0,0,10,10))
        self.assertTrue(path.contains(QPointF(.1,.1)))
        self.assertFalse(path.contains(QPointF(.1,59.9)))

    def test_input_text_editing_and_geometry_survive_custom_surface(self):
        editor = QLineEdit('before',self.host)
        self.box.addWidget(editor)
        self.show()
        size = editor.size()
        editor.selectAll()
        QTest.keyClicks(editor,'after')
        self.assertEqual(editor.text(),'after')
        self.assertEqual(editor.size(),size)
        values = corners._filter.values(editor)
        self.assertEqual(values['border-radius'],'8px')
        self.assertGreater(editor.grab().toImage().pixelColor(editor.width()//2,0).alpha(), 0)

    def test_local_surface_states_update_without_changing_layout(self):
        button = QPushButton('Action',self.host)
        button.setObjectName('CornerFixture')
        button.setCheckable(True)
        button.setStyleSheet('#CornerFixture {background: #123456; border: 1px solid #567890; border-radius: 8px; padding: 5px;} '
                            '#CornerFixture:checked {background: #227744;} '
                            '#CornerFixture[attention="true"] {border-color: #cc3344;}')
        self.box.addWidget(button)
        self.show()
        before = button.size()
        self.assertEqual(corners._filter.values(button)['background'],'#123456')
        button.click()
        self.assertEqual(corners._filter.values(button)['background'],'#227744')
        button.setProperty('attention',True)
        self.assertEqual(corners._filter.values(button)['border-color'],'#cc3344')
        self.assertEqual(button.size(),before)
        self.assertEqual(button.grab().toImage().pixelColor(button.width()//2,4),QColor('#227744'))

    def test_square_send_bar_meets_next_surface_without_a_wallpaper_line(self):
        cache = corners._WallpaperSurfaceCache()
        for scale in (1, 1.25, 1.5, 1.75, 2):
            for draw in (corners._draw_surface, cache.draw):
                with self.subTest(scale=scale, draw=draw.__name__):
                    image = QImage(120, 100, QImage.Format_ARGB32_Premultiplied)
                    image.setDevicePixelRatio(scale)
                    image.fill(QColor('#ff00ff'))
                    with QPainter(image) as painter:
                        draw(painter, QRectF(0, 0, 60, 31), {
                            'border-bottom-left-radius': '0', 'border-bottom-right-radius': '0',
                            'background': 'rgba(10,11,13,0.52)', 'border-top': '1px solid #999999',
                        }, APP.palette())
                        painter.fillRect(QRectF(0, 31, 60, 10), QColor('#109010'))
                    edge = int(31 * scale + .5)
                    self.assertEqual(image.pixelColor(20, edge - 1), image.pixelColor(20, edge - 2))
                    self.assertEqual(image.pixelColor(20, edge), QColor('#109010'))

    def test_animated_wallpaper_surfaces_keep_fractional_edges_and_transparency(self):
        cache = corners._WallpaperSurfaceCache()
        for scale in (1, 1.25, 1.5, 1.75):
            images = []
            for draw in (corners._draw_surface, cache.draw, cache.draw):
                image = QImage(120, 80, QImage.Format_ARGB32_Premultiplied)
                image.setDevicePixelRatio(scale)
                image.fill(QColor('#27252a'))
                with QPainter(image) as painter:
                    painter.translate(3.5, 2)
                    draw(painter, QRectF(5, 4, 52, 30), {
                        'border-radius': '8px', 'background': 'rgba(23,91,190,0.67)',
                        'border': '1px solid #13bc93'}, APP.palette())
                images.append(bytes(image.constBits()))
            self.assertEqual(images[1], images[2])
            # Offscreen premultiplication can round twice on antialiased pixels.
            self.assertLessEqual(max(abs(a-b) for a, b in zip(*images[:2])), 3)
        self.assertEqual(len(cache.images), 4)
        with QPainter(image) as painter, patch.object(corners, 'QPixmap') as allocate:
            self.assertFalse(cache.draw(painter, QRectF(0, 0, 50, 30), {
                'border-radius': '6px', 'background': 'qlineargradient(x1:0,x2:1)'}, APP.palette()))
            allocate.assert_not_called()

    def test_animated_wallpaper_cache_tracks_control_state_and_releases_its_budget(self):
        panel = QPushButton('', self.host)
        panel.setCheckable(True)
        panel.setStyleSheet('QPushButton {background: #345678; border-radius: 6px;} '
                            'QPushButton:checked {background: #227744;}')
        self.box.addWidget(panel)
        self.show()
        corners.set_wallpaper_animation(self.host, True)
        try:
            cache = corners._wallpaper_caches[self.host]
            cache.limit = round(22000 * panel.devicePixelRatioF() ** 2)
            panel.setFixedSize(100, 24)
            for width in range(92, 101):
                panel.setFixedWidth(width)
                panel.grab()
                self.assertLessEqual(cache.bytes, cache.limit)
            self.assertGreater(cache.bytes, 0)
            for checked, ink in ((True, '#227744'), (False, '#345678')):
                panel.setChecked(checked)
                self.assertEqual(panel.grab().toImage().pixelColor(10, 10), QColor(ink))
        finally:
            corners.set_wallpaper_animation(self.host, False)
        self.assertNotIn(self.host, corners._wallpaper_caches)

    def test_video_layer_uses_surface_cache_only_during_visible_animation(self):
        from types import SimpleNamespace
        from PySide6.QtCore import QUrl
        from ddm.skin_background import BackgroundLayer
        layer = BackgroundLayer(self.host, self.host)
        layer.player = SimpleNamespace(source=lambda: QUrl('file:///test.mp4'),
                                       play=lambda: None, pause=lambda: None)
        self.show()
        try:
            for mask, video, active in ((35, True, True), (100, True, False),
                                        (20, False, False), (20, True, True)):
                layer.mask, layer.video_enabled = mask, video
                layer._visibility()
                self.assertEqual(self.host in corners._wallpaper_caches, active)
            self.host.hide()
            self.assertNotIn(self.host, corners._wallpaper_caches)
        finally:
            layer.player = None
            layer._visibility()

    def test_ancestor_state_is_read_only_for_state_selectors(self):
        parent = QFrame(self.host)
        parent.setObjectName('Fixture')
        child = QPushButton(parent)
        with patch.object(corners, '_states', wraps=corners._states) as states:
            self.assertTrue(corners._matches(child, 'QFrame#Fixture > QPushButton', {}))
            states.assert_not_called()
            self.assertFalse(corners._matches(child, 'QFrame#Fixture:disabled > QPushButton', {}))
            parent.setEnabled(False)
            self.assertTrue(corners._matches(child, 'QFrame#Fixture:disabled > QPushButton', {}))
            self.assertFalse(corners._matches(child, 'QFrame#Fixture:!disabled > QPushButton', {}))

    def test_rgba_alpha_accepts_css_and_legacy_byte_forms(self):
        for value, expected in (('rgba(12, 19, 30, 0.82)', 209),
                                ('rgba(12, 19, 30, 209)', 209),
                                ('rgba(12, 19, 30, 230)', 230)):
            self.assertEqual(corners._color(value, None).alpha(), expected)

    def test_identical_native_rules_keep_distinct_local_colors(self):
        widgets = []
        for color in ('#123456','#227744'):
            panel = QFrame(self.host)
            panel.setStyleSheet(f'background: {color}; border-radius: 8px;')
            panel.setFixedHeight(50)
            self.box.addWidget(panel)
            widgets.append(panel)
        self.show()
        for panel,color in zip(widgets,('#123456','#227744')):
            self.assertEqual(panel.grab().toImage().pixelColor(panel.width()//2,10),QColor(color))

    def test_skin_image_uses_the_same_corner_clip(self):
        with tempfile.TemporaryDirectory() as directory:
            image = QImage(8,8,QImage.Format_ARGB32)
            image.fill(QColor('#227744'))
            path = Path(directory)/'skin.png'
            image.save(str(path))
            panel = QFrame(self.host)
            panel.setStyleSheet('border-radius: 12px; border: none; border-image: url("'+path.as_posix()+'") 0 0 0 0 stretch stretch;')
            self.box.addWidget(panel)
            self.show()
            snapshot = panel.grab().toImage()
            self.assertEqual(snapshot.pixelColor(panel.width()//2,20),QColor('#227744'))
            self.assertNotEqual(snapshot.pixelColor(0,0),QColor('#227744'))

    def test_local_rounding_does_not_rewrite_unrelated_widget_styles(self):
        corners.stylesheet('QPushButton {background: #123456; border-radius: 8px;}')
        plain = 'QPushButton {background: #227744; border: none;}'
        self.assertEqual(corners.stylesheet(plain),plain)

    def test_rounded_buttons_keep_their_corners_while_held(self):
        from ddm.tile_widgets import Tile

        tile = Tile({}, self.host)
        self.box.addWidget(tile)
        navigation = QToolButton(self.host)
        navigation.setObjectName('NavigationButton')
        navigation.setText('Navigation')
        self.box.addWidget(navigation)
        buttons = [tile.add_room_button, navigation]
        for name in ('PrimaryButton', 'AppearanceChoice', 'ChipButton', 'DangerButton',
                     'GhostButton', 'ShortcutAction', 'PipRoomChoice'):
            button = QPushButton(name, self.host)
            button.setObjectName(name)
            self.box.addWidget(button)
            buttons.append(button)
        self.show()

        def corner_pixels(image):
            right, bottom = image.width() - 1, image.height() - 1
            return [image.pixelColor(x, y) for x, y in ((0, 0), (right, 0),
                                                         (0, bottom), (right, bottom))]

        for mode in ('dark', 'light'):
            theme.apply(mode)
            for button in buttons:
                with self.subTest(theme=mode, control=button.objectName()):
                    self.assertTrue(button.isVisible())
                    button.setFocus(Qt.TabFocusReason)
                    APP.processEvents()
                    before = button.geometry()
                    idle = button.grab().toImage()
                    for key in (None, Qt.Key_Space):
                        if key is None:
                            QTest.mousePress(button, Qt.LeftButton)
                        else:
                            QTest.keyPress(button, key)
                        try:
                            self.assertTrue(button.isDown())
                            held = button.grab().toImage()
                            self.assertEqual(corner_pixels(held), corner_pixels(idle))
                            self.assertEqual(button.geometry(), before)
                            if button.objectName() in ('IconButton', 'PrimaryButton'):
                                self.assertNotEqual(held, idle)
                        finally:
                            if key is None:
                                QTest.mouseRelease(button, Qt.LeftButton)
                            else:
                                QTest.keyRelease(button, key)

    def test_typed_local_states_keep_the_shared_surface(self):
        button = QPushButton(self.host)
        button.setAccessibleName('Account')
        button.setIcon(button.style().standardIcon(QStyle.SP_DirIcon))
        button.setObjectName('IconButton')
        button.setCheckable(True)
        button.setStyleSheet('QPushButton#IconButton:checked {background: #227744;}')
        self.box.addWidget(button)
        self.show()
        idle = button.grab().toImage()
        button.setChecked(True)
        checked = button.grab().toImage()
        self.assertEqual(checked.pixelColor(0, 0), idle.pixelColor(0, 0))
        self.assertEqual(checked.pixelColor(checked.width() // 2, 4), QColor('#227744'))

    def test_theme_uses_stable_qss_and_current_surface_palette(self):
        button = QPushButton(self.host)
        button.setAccessibleName('Action')
        button.setIcon(button.style().standardIcon(QStyle.SP_DirIcon))
        button.setObjectName('IconButton')
        button.setFocusPolicy(Qt.NoFocus)
        self.box.addWidget(button)
        self.show()
        stable = APP.styleSheet()
        for mode in ('light','dark','light'):
            theme.apply(mode)
            APP.processEvents()
            self.assertEqual(APP.styleSheet(),stable)
            image = button.grab().toImage()
            self.assertEqual(image.pixelColor(image.width()//2,4),theme.qcolor(theme.CONTENT))

    def test_text_action_has_clear_idle_and_accent_checked_surface(self):
        button = QPushButton('Account', self.host)
        button.setObjectName('IconButton')
        button.setCheckable(True)
        button.setFocusPolicy(Qt.NoFocus)
        self.box.addWidget(button)
        self.show()
        for mode in ('light', 'dark'):
            theme.apply(mode)
            button.setChecked(False)
            APP.processEvents()
            idle = button.grab().toImage()
            self.assertEqual(idle.pixelColor(idle.width() // 2, 4).alpha(), 0)
            button.setChecked(True)
            checked = button.grab().toImage()
            self.assertEqual(checked.pixelColor(0, 0), idle.pixelColor(0, 0))
            actual = checked.pixelColor(checked.width() // 2, 4)
            expected = theme.qcolor(theme.ACCENT)
            self.assertAlmostEqual(actual.alphaF(), .14, delta=.01)
            for got, want in zip(actual.getRgb()[:3], expected.getRgb()[:3]):
                self.assertAlmostEqual(got, want, delta=4)

    def test_menu_and_checkbox_keep_original_actions(self):
        check = QCheckBox('Enable',self.host)
        self.box.addWidget(check)
        self.show()
        QTest.keyClick(check,Qt.Key_Space)
        self.assertTrue(check.isChecked())
        self.assertEqual(corners._filter.values(check,'indicator')['border-radius'],'4px')
        menu = QMenu(self.host)
        calls = []
        action = menu.addAction('Open')
        action.triggered.connect(lambda: calls.append('open'))
        action.trigger()
        self.assertEqual(calls,['open'])
        self.assertIn('border-radius',corners._filter.values(menu,'item',{'selected':True}))

    def test_short_menu_rows_reach_the_right_edge(self):
        menu = QMenu(self.host)
        menu.addAction('通过链接播放…')
        child = menu.addMenu('画质')
        child.addAction('720P').setCheckable(True)
        for popup in (menu, child):
            popup.setAttribute(Qt.WA_DontShowOnScreen)
            popup.popup(QPoint(20, 20))
            APP.processEvents()
            for action in popup.actions():
                y = popup.actionGeometry(action).center().y()
                self.assertIs(popup.actionAt(QPoint(popup.width() - 10, y)), action)
            popup.close()

    def test_rounded_popup_windows_clip_corners_on_show_resize_and_reopen(self):
        from ddm.ui import AnimatedMenu, FontSelectControl, SelectControl

        select = SelectControl(self.host)
        select.addItems(['first', 'second'])
        menu = QMenu(self.host)
        child = menu.addMenu('More')
        animated = AnimatedMenu(self.host)
        for item in (child, animated):
            item.addAction('Open')
        panel = QFrame(self.host, Qt.Popup)
        panel.setObjectName('FunctionCenter')
        combos = (select, FontSelectControl(self.host), QFontComboBox(self.host))
        for combo in combos:
            self.box.addWidget(combo)
        self.show()

        def assert_clipped(popup):
            rect = popup.rect()
            mask = popup.mask()
            self.assertEqual(mask.boundingRect(), rect)
            self.assertTrue(mask.contains(rect.center()))
            image = popup.grab().toImage()
            for point in (rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight()):
                self.assertFalse(mask.contains(point))
            for point in (image.rect().topLeft(), image.rect().topRight(),
                          image.rect().bottomLeft(), image.rect().bottomRight()):
                self.assertEqual(image.pixelColor(point).alpha(), 0)
            if APP.platformName() == 'windows':
                self.assertTrue(popup.windowFlags() & Qt.NoDropShadowWindowHint)
                if isinstance(popup, QMenu):
                    self.assertTrue(popup.windowFlags() & Qt.FramelessWindowHint)
                    self.assertTrue(popup.testAttribute(Qt.WA_TranslucentBackground))

        for mode in ('dark', 'light'):
            theme.apply(mode)
            for control in (*combos, menu, animated, child, panel):
                with self.subTest(mode=mode, control=type(control).__name__):
                    combo = control in combos
                    popup = control.view().window() if combo else control
                    popup.setAttribute(Qt.WA_DontShowOnScreen)
                    if combo:
                        control.showPopup()
                    elif isinstance(popup, QMenu):
                        popup.popup(QPoint(0, 0))
                    else:
                        popup.show()
                    APP.processEvents()
                    try:
                        assert_clipped(popup)
                        popup.resize(popup.width() + 27, popup.height() + 13)
                        APP.processEvents()
                        assert_clipped(popup)
                    finally:
                        if combo:
                            control.hidePopup()
                        else:
                            popup.close()

    def test_popup_mask_keeps_antialiased_menu_and_capture_edges(self):
        from PySide6.QtGui import QTransform
        from PySide6.QtWidgets import QWidgetAction
        from ddm.playback_controls import CaptureActionButton

        for capture in (False, True):
            menu = QMenu(self.host)
            menu.setAttribute(Qt.WA_DontShowOnScreen)
            menu.setAttribute(Qt.WA_TranslucentBackground)
            if capture:
                menu.setStyleSheet('QMenu { min-width: 0; background: transparent; border: none; '
                                    'border-radius: 14px; padding: 0; }')
                for code in ('REC', 'IR'):
                    action = QWidgetAction(menu)
                    button = CaptureActionButton(code, False, code, over_video=True)
                    button.setFixedSize(72, 26)
                    action.setDefaultWidget(button)
                    menu.addAction(action)
            else:
                menu.addAction('Open')
            menu.popup(QPoint(30, 30))
            APP.processEvents()
            with self.subTest(capture=capture):
                image = menu.grab().toImage()
                scale = image.devicePixelRatio()
                mask = QTransform.fromScale(scale, scale).map(menu.mask())
                edge = round(18 * scale)
                self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
                self.assertGreater(image.pixelColor(edge, edge).alpha(), 0)
                # grab() alone does not include the native window's binary clipping.
                for x in (*range(edge), *range(image.width() - edge, image.width())):
                    for y in (*range(edge), *range(image.height() - edge, image.height())):
                        if image.pixelColor(x, y).alpha():
                            self.assertTrue(mask.contains(QPoint(x, y)), (x, y))
            menu.close()

    def test_square_popup_releases_the_previous_rounded_mask(self):
        menu = QMenu(self.host)
        menu.addAction('Open')
        menu.setAttribute(Qt.WA_DontShowOnScreen)
        menu.popup(QPoint(0, 0))
        self.assertFalse(menu.mask().isEmpty())
        menu.setStyleSheet('QMenu { border-radius: 0px; }')
        self.assertTrue(menu.mask().isEmpty())
        menu.close()

    def test_switch_drawing_is_not_overlaid_by_the_checkbox_indicator(self):
        from ddm.settings_notifications import NotificationSwitch
        switch = NotificationSwitch('Enable', self.host)
        self.box.addWidget(switch)
        switch.setChecked(True)
        self.show()
        painted = switch.grab().toImage()
        with patch.object(corners, '_paint'):
            owned_only = switch.grab().toImage()
        self.assertEqual(painted, owned_only, 'The switch must own its complete surface, without an extra checkbox indicator')


if __name__ == '__main__':
    unittest.main()
