"""Playback controls: imports, Qt ownership and interaction; no media or user data."""
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QAbstractAnimation, QCoreApplication, QEvent, QPoint, QPointF, QRect, QTimer, Qt
from PySide6.QtGui import QContextMenuEvent, QImage, QPainter, QRegion, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QVBoxLayout, QWidget
from shiboken6 import isValid
from ddm import motion, theme, ui


class PlaybackControlTests(unittest.TestCase):
    def setUp(self):
        self.owner = QWidget()
        self.owner.setLayout(QVBoxLayout())
        self.addCleanup(self.dispose_owner)

    def dispose_owner(self):
        if isValid(self.owner):
            self.owner.close()
            self.owner.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_public_controls_import_without_player_or_widgets(self):
        code = '''
import sys
from ddm.ui import (TileButton, VolumeButton, RecordingButton, SidebarToggleButton,
                    PauseButton, RefreshButton, DanmakuToggleButton)
assert not any(name in sys.modules for name in (
    'ddm.widgets', 'ddm.player', 'ddm.app', 'ddm.video_surface',
    'PySide6.QtWebEngineWidgets', 'mpv'))
'''
        result = subprocess.run([sys.executable, '-c', code],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_legacy_exports_are_the_same_classes_and_helpers(self):
        from ddm import playback_controls, widgets
        for name in ('TileButton', 'VolumeButton', 'RecordingButton', 'SidebarToggleButton',
                     'PauseButton', 'RefreshButton', 'DanmakuToggleButton'):
            with self.subTest(name=name):
                self.assertIs(getattr(ui, name), getattr(playback_controls, name))
                self.assertIs(getattr(widgets, name), getattr(playback_controls, name))
        for name in ('VolumePopup', '_icon_color', '_draw_arrow_head'):
            self.assertIs(getattr(widgets, name), getattr(playback_controls, name))

    def test_save_clip_scissors_follow_accent(self):
        from ddm.playback_controls import SaveClipButton

        button = SaveClipButton()
        self.addCleanup(button.deleteLater)
        for accent in ('#0088ff', '#ff4400'):
            with patch.object(theme, 'ACCENT', accent):
                image = button.grab().toImage()
                colors = [image.pixelColor(x, y).name() for x in range(image.width())
                          for y in range(image.height())]
                self.assertIn(accent, colors)

    def test_save_clip_export_feedback(self):
        from ddm.playback_controls import SaveClipButton

        button = SaveClipButton()
        self.owner.layout().addWidget(button)
        button.setToolTip('保存最近约 3 分钟，继续缓存')
        self.owner.show()
        button.show()
        QApplication.processEvents()
        self.assertEqual(button.export_state, 'idle')
        scissors = button.grab().toImage()
        clicked = []
        button.clicked.connect(lambda: clicked.append(True))
        with patch.object(motion, 'enabled', return_value=True):
            button.set_export_state('exporting')
            self.assertIn('导出', button.accessibleName())
            self.assertTrue(button._spin.state() == QAbstractAnimation.Running)
            button.click()
            self.assertEqual(clicked, [True])
            self.owner.hide()
            self.assertEqual(button._spin.state(), QAbstractAnimation.Stopped)
            self.owner.show()
            self.assertEqual(button._spin.state(), QAbstractAnimation.Running)
            self.owner.setWindowOpacity(0)
            self.assertEqual(button._spin.state(), QAbstractAnimation.Stopped)
            self.owner.setWindowOpacity(1)
            self.assertEqual(button._spin.state(), QAbstractAnimation.Running)
            button.set_export_state('saved')
            self.assertEqual(button._spin.state(), QAbstractAnimation.Stopped)
            self.assertIn('已保存', button.accessibleName())
            image = button.grab().toImage()
            self.assertIn(theme.SUCCESS.lower(), {image.pixelColor(x, y).name()
                          for x in range(image.width()) for y in range(image.height())})
        with patch.object(motion, 'enabled', return_value=False):
            button.set_export_state('exporting')
            self.assertEqual(button._spin.state(), QAbstractAnimation.Stopped)
            arc = button.grab().toImage()
            self.assertNotEqual(arc, scissors)
            QTest.qWait(2200)
            self.assertEqual(button.export_state, 'exporting')
            self.assertEqual(button.grab().toImage(), arc)
        button.set_export_state('saved')
        QTest.qWait(2200)
        self.assertEqual(button.export_state, 'idle')
        self.assertEqual(button.accessibleName(), '保存即时回放片段')
        self.assertEqual(button.toolTip(), '保存最近约 3 分钟，继续缓存')
        self.assertEqual((button.width(), button.height()), (26, 26))
        self.assertEqual(button.grab().toImage(), scissors)

    def test_capture_actions_follow_bar_mode_not_glass(self):
        from ddm.playback_controls import RecordingButton
        from ddm.playback_material import sync_controls
        from ddm.tile_widgets import Tile

        tile = Tile({'room_id': '42', 'live': True})
        self.addCleanup(tile.deleteLater)
        tile.settings = {}
        tile.resize(620, 250)
        tile.show()
        self.addCleanup(tile.close)
        tile.set_recording_state('', combined=True)
        for mode in ('normal', 'transparent', 'fullscreen', 'restored'):
            tile.settings['windowed_transparent_controls'] = mode == 'transparent'
            tile.setProperty('fullscreen', mode == 'fullscreen')
            tile._layout_areas()
            tile.set_controls_visible(True)
            QApplication.processEvents()
            tile.recording_button.click()
            QApplication.processEvents()
            menu = QApplication.activePopupWidget()
            self.assertIsInstance(menu, QMenu)
            items = [a.defaultWidget().findChild(RecordingButton) for a in menu.actions()]
            overlay = mode in ('transparent', 'fullscreen')
            expected = theme.VIDEO_CONTROL_BACKING[3] if overlay else 255
            for opacity in (None, 0, 70, 100):
                with self.subTest(mode=mode, opacity=opacity):
                    sync_controls(tile, {'settings_glass_enabled': opacity is not None,
                                         'settings_glass_opacity': opacity or 0})
                    QApplication.processEvents()
                    image = menu.grab().toImage()
                    scale = image.devicePixelRatio()
                    x = image.width() // 2
                    self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
                    self.assertEqual(image.pixelColor(x, image.height() // 2).alpha(), 0)
                    for item in items:
                        y = item.mapTo(menu, QPoint(0, 4)).y()
                        self.assertEqual(image.pixelColor(x, round(y * scale)).alpha(), expected)
                        self.assertEqual(bool(item.property('overVideo')), overlay)
            menu.hide()

    def test_capture_entry_center_material_and_independent_states(self):
        from ddm.tile_widgets import Tile

        tile = Tile({'room_id': '42', 'live': True})
        self.addCleanup(tile.deleteLater)
        tile.resize(620, 220)
        tile.show()
        self.addCleanup(tile.close)
        button = tile.recording_button
        events = []
        tile.recordingRequested.connect(lambda: events.append('record'))
        tile.instantReplayRequested.connect(lambda: events.append('replay'))
        tile.save_clip_button.clicked.connect(lambda: events.append('save'))
        tile.set_recording_state('', combined=True)
        QApplication.processEvents()
        self.assertEqual(button.text().strip(), '● REC')
        self.assertTrue(button.property('captureMenu'))
        self.assertFalse(button.property('recording'))
        self.assertTrue(tile.save_clip_button.isHidden())

        def check_arrow(opened):
            from unittest.mock import Mock

            painter = Mock()
            with patch('ddm.playback_controls.TileButton._paint_button'):
                button._paint_button(painter, None)
            arrow = painter.drawPath.call_args.args[0]
            start, tip, end = (arrow.elementAt(i) for i in range(3))
            if opened:
                self.assertLess(tip.y, min(start.y, end.y))
            else:
                self.assertGreater(tip.x, max(start.x, end.x))
            self.assertLessEqual(arrow.boundingRect().right(), button.width() - 1)

        def choose(index, label):
            check_arrow(False)
            button.click()
            QApplication.processEvents()
            check_arrow(True)
            menu = QApplication.activePopupWidget()
            self.assertIsInstance(menu, QMenu)
            center = button.mapToGlobal(button.rect().center())
            self.assertLessEqual(abs(menu.frameGeometry().center().x() - center.x()), 1)
            self.assertLess(menu.frameGeometry().bottom(), center.y())
            self.assertTrue(menu.testAttribute(Qt.WA_TranslucentBackground))
            action = menu.actions()[index]
            self.assertEqual(action.text(), label)
            from ddm.playback_controls import RecordingButton
            items = [entry.defaultWidget().findChild(RecordingButton) for entry in menu.actions()]
            item = items[index]
            self.assertEqual(item.accessibleName(), label)
            self.assertEqual(item.toolTip(), label)
            active = label.startswith(('取消', '停止', '关闭'))
            self.assertEqual([entry.text() for entry in items], ['● REC', '■ IR'])
            self.assertEqual(item.property('replayOnly' if index else 'recording'), active)
            self.assertGreaterEqual(item.width(), button.width())
            self.assertEqual(item.height(), button.height())
            self.assertLessEqual(abs(item.mapToGlobal(item.rect().center()).x() - center.x()), 1)
            QTest.mouseClick(item, Qt.LeftButton)
            self.assertFalse(menu.isVisible())
            QApplication.processEvents()

        choose(1, '开启即时回放')
        tile.set_recording_state('cache', combined=True, caching=True)
        self.assertIn('● IR', button.text())
        self.assertTrue(button.property('replayOnly'))
        self.assertTrue(tile.save_clip_button.isVisible())
        self.assertEqual(tile.save_clip_button.width(), 26)
        self.assertEqual(tile.save_clip_button.height(), 26)
        tile.save_clip_button.click()
        tile.save_clip_button.click()
        choose(0, '开始录制')
        tile.set_recording_state('record', combined=True, caching=True)
        tile.replay_button.show()
        tile.set_recording_elapsed('02:12')
        for width in (620, 360, 312, 280):
            tile.resize(width, 220)
            QApplication.processEvents()
            self.assertIn('REC', button.text())
            self.assertTrue(button.property('recording'))
            row = [tile.danmaku_settings_button, tile.save_clip_button, button, tile.fullscreen_button]
            for left, right in zip(row, row[1:]):
                self.assertLess(left.geometry().right(), right.x(), width)
        choose(1, '关闭即时回放')
        tile.set_recording_state('', combined=True, pending=True)
        choose(0, '取消录制请求')
        button.click()
        menu = QApplication.activePopupWidget()
        QTest.keyClick(menu, Qt.Key_Down)
        QTest.keyClick(menu, Qt.Key_Escape)
        self.assertFalse(menu.isVisible())
        check_arrow(False)
        button.click()
        menu = QApplication.activePopupWidget()
        QTest.keyClick(menu, Qt.Key_Down)
        check_arrow(True)
        QTest.keyClick(menu, Qt.Key_Return)
        self.assertFalse(menu.isVisible())
        check_arrow(False)
        tile.set_recording_state('record')
        self.assertFalse(button.property('captureMenu'))
        self.assertTrue(tile.save_clip_button.isHidden())
        button.click()
        tile.set_recording_state('', replay_only=True)
        button.click()
        self.assertFalse(button.property('captureMenu'))
        self.assertEqual(events, ['replay', 'save', 'save', 'record', 'replay', 'record', 'record', 'record', 'replay'])

    def test_click_keyboard_disabled_and_qt_parent(self):
        button = ui.TileButton('Play', self.owner)
        self.owner.layout().addWidget(button)
        button.setProperty('tileButton', True)
        self.owner.show()
        clicked = []
        button.clicked.connect(lambda: clicked.append(True))
        button.setFocus(Qt.TabFocusReason)
        QTest.keyClick(button, Qt.Key_Space)
        self.assertEqual(clicked, [True])
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertEqual(clicked, [True, True])
        self.assertFalse(button._keyboard_focus)
        button.setEnabled(False)
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertEqual(clicked, [True, True])
        self.assertIs(button.parentWidget(), self.owner)

    def test_video_fit_uses_playback_area_and_exposes_wall_background(self):
        from ddm.wall_widgets import WallGrid
        from ddm.widget_support import TILE_BAR_HEIGHT

        self.addCleanup(theme.apply, theme.mode())
        theme.apply('dark')
        room = {'room_id': '10', 'uname': 'fixture', 'live': True}
        wall = WallGrid([room], parent=self.owner)
        self.owner.layout().addWidget(wall)
        self.owner.resize(1100, 820)
        self.owner.show()
        self.owner.settings = {}
        tile = wall.tiles[0]
        player = SimpleNamespace(video_fits_16_9=False)
        self.owner.players = {tile: player}
        tile.set_video_active(True)
        app = QApplication.instance()
        app.processEvents()
        for width, height in ((760, 360), (480, 730)):
            with self.subTest(size=(width, height)):
                player.video_fits_16_9 = False
                tile.presentation_control.sync_video_fit()
                cell = QRect(20, 20, width, height)
                tile.setGeometry(cell)
                full = QRect(1, 1, width - 2, height - TILE_BAR_HEIGHT - 1)
                self.assertEqual(tile.video.geometry(), full)
                player.video_fits_16_9 = True
                tile.presentation_control.sync_video_fit()
                fitted = tile.video.geometry()
                self.assertEqual(tile.geometry(), cell)
                self.assertEqual(tile.video_danmaku.geometry(), fitted)
                self.assertIs(self.owner.players[tile], player)
                self.assertEqual((fitted.width() == full.width(), fitted.height() == full.height()),
                                 (width < height, width > height))
                self.assertAlmostEqual(fitted.width() / fitted.height(), 16 / 9, delta=.005)
                self.assertLessEqual((fitted.center() - full.center()).manhattanLength(), 1)
                self.assertEqual(tile.bottom.layout_top, fitted.bottom() + 1)
                self.assertEqual(tile.bottom.layout_rect.width(), fitted.width())
                self.assertEqual(tile.video.mask().boundingRect(), tile.video.rect())
                self.assertFalse(tile.video_danmaku.mask().contains(QPoint()))
                self.assertEqual([c.isVisible() for c in tile.video_corners], [True] * 4)
                edge = QPoint(width // 2, 0) if width < height else QPoint(0, height // 2)
                for mode in ('dark', 'light'):
                    theme.apply(mode)
                    image = tile.grab().toImage()
                    sample = image.pixelColor(round(8 * image.devicePixelRatio()),
                                              round(8 * image.devicePixelRatio()))
                    wall_image = wall.grab().toImage()
                    dpr = wall_image.devicePixelRatio()
                    background = wall_image.pixelColor(round(8 * dpr), round(8 * dpr))
                    self.assertEqual(sample, background)
                    self.assertEqual(image.pixelColor(round(edge.x() * dpr), round(edge.y() * dpr)),
                                     background, 'The old cell border still shows through the fitted area')
                    tile._set_drop_active(True)
                    drop_image = tile.grab().toImage()
                    self.assertNotEqual(drop_image.pixelColor(round(edge.x() * dpr),
                                                              round(edge.y() * dpr)), background)
                    tile._set_drop_active(False)
                tile._replay_view = SimpleNamespace(in_history=True, sync_surface=lambda: None)
                try:
                    tile._layout_areas()
                    self.assertEqual(tile.video.geometry(), full)
                finally:
                    tile._replay_view = None
                tile._layout_areas()
                self.assertEqual(tile.video.geometry(), fitted)
                tile.set_video_active(False)
                self.assertEqual(tile.video.geometry(), full)
                tile.set_video_active(True)
                self.assertEqual(tile.video.geometry(), fitted)
                player.video_fits_16_9 = False
                tile.presentation_control.sync_video_fit()
                self.assertEqual(tile.video.geometry(), full)
                self.assertFalse(tile.property('videoAdapted'))
                self.assertEqual([c.isVisible() for c in tile.video_corners], [True, True, False, False])

    def test_top_overlay_highlight_matches_the_button_backing(self):
        from ddm.tile_widgets import Tile

        def render(widget, scale, paint):
            image = QImage(round(widget.width() * scale), round(widget.height() * scale),
                           QImage.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(scale)
            image.fill(Qt.transparent)
            with QPainter(image) as painter:
                paint(painter)
            return image

        self.addCleanup(theme.apply, theme.mode())
        tile = Tile({'room_id': '10', 'uname': 'fixture', 'live': True}, self.owner)
        self.owner.settings = {'windowed_transparent_controls': True}
        tile.set_video_active(True)
        tile.quality_button.setText('1080P')
        tile._layout_controls()
        bar = tile.controls
        buttons = (tile.quality_button, tile.reload_button, tile.close_button)
        self.assertEqual(tile.reload_button.accessibleName(), '重新连接这一路')
        for fullscreen in (False, True):
            tile.setProperty('fullscreen', fullscreen)
            tile._layout_areas()
            for mode in ('dark', 'light'):
                theme.apply(mode)
                for scale in (1, 1.5):
                    backing = render(bar, scale, bar._render_badge)
                    # This pixel is inside the top backplate and outside a capsule.
                    sample = QPoint(round(5 * scale), round(scale))
                    for button in buttons:
                        with self.subTest(fullscreen=fullscreen, mode=mode, scale=scale,
                                          button=button.toolTip()):
                            button.setAttribute(Qt.WA_UnderMouse, False)
                            tile._set_control_hover(None)
                            base = backing.pixelColor(sample + QPoint(round(button.x() * scale), 0))

                            def paint(painter):
                                button.render(painter, QPoint(), QRegion(), QWidget.DrawChildren)

                            idle = render(button, scale, paint)
                            self.assertGreater(base.alpha(), 90)
                            self.assertEqual(idle.pixelColor(sample).alpha(), 0)
                            tile._sync_control_hover(button.mapToGlobal(button.rect().center()))
                            hovered = render(button, scale, paint)
                            button.setDown(True)
                            pressed = render(button, scale, paint)
                            button.setDown(False)
                            tile._set_control_hover(None)
                            states = [(hovered, .15), (pressed, .27)]
                            if button is tile.quality_button:
                                button.set_popup_open(True)
                                states.append((render(button, scale, paint), .15))
                                button.set_popup_open(False)
                            for image, opacity in states:
                                expected = base.alpha() * 255 * opacity / theme.VIDEO_CONTROL_BACKING[3]
                                self.assertAlmostEqual(image.pixelColor(sample).alpha(), expected, delta=2)
                                self.assertEqual(image.pixelColor(QPoint()).alpha(), 0)


    def test_offline_grid_tile_hides_both_transparent_bars_when_replaced_by_chat(self):
        from ddm.wall_widgets import WallGrid

        self.owner.settings = {'windowed_transparent_controls': True, 'windowed_auto_hide_controls': True}
        room = {'room_id': '10', 'uname': 'fixture', 'live': False}
        wall = WallGrid([room], layout_id='custom_grid16', parent=self.owner)
        self.owner.layout().addWidget(wall)
        self.owner.setAttribute(Qt.WA_ShowWithoutActivating)
        self.owner.setGeometry(-10000, -10000, 1680, 1040)
        self.owner.show()
        QApplication.processEvents()
        tile = wall.tiles[0]
        panes = wall.pane_danmaku
        cell = panes.cell_for_tile(tile)
        wall.paneApplyRequested.connect(panes.apply)
        tile.set_controls_visible(True)
        self.assertTrue(tile.controls.isVisible() and tile.bottom.controls_exposed())
        panes.request(cell, -1)
        self.assertTrue(panes.panels[cell].isVisible())
        self.assertFalse(tile.isVisible())
        self.assertTrue(tile.controls.isHidden())
        self.assertTrue(tile.bottom.isHidden())
        QApplication.processEvents()
        self.assertFalse(tile.controls.isVisible() or tile.bottom.isVisible())
        panes.request(cell, video=True)
        tile.set_controls_visible(True)
        self.assertTrue(tile.controls.isVisible() and tile.bottom.controls_exposed())

    def test_transparent_bottom_repaints_shared_backing_after_button_changes(self):
        from PySide6.QtCore import QObject
        from ddm.tile_widgets import Tile

        class PaintTracker(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Paint:
                    self.dirty |= event.region()
                return False

        self.owner.settings = {'windowed_transparent_controls': True}
        tile = Tile({'room_id': '10', 'uname': 'fixture', 'live': True}, self.owner)
        self.owner.layout().addWidget(tile)
        self.owner.setAttribute(Qt.WA_ShowWithoutActivating)
        self.owner.move(-10000, -10000)
        self.owner.resize(520, 310)
        self.owner.show()
        tile.set_video_active(True)
        tile.set_controls_visible(True)
        tile.set_recording_state('', replay_only=True)
        QTest.qWait(30)
        bar = tile.bottom
        self.assertTrue(bar.windowed_overlay)
        tracker = PaintTracker(bar)
        tracker.dirty = QRegion()
        bar.installEventFilter(tracker)

        def check_edge(button):
            # grab() would force a full repaint and hide stale corners in the gap.
            QTest.qWait(30)
            point = QPoint(button.x() - 3, button.geometry().center().y())
            self.assertTrue(tracker.dirty.contains(point), (point, tracker.dirty))
            tracker.dirty = QRegion()

        tile.replay_button.show()
        tile._layout_bottom_controls()
        check_edge(tile.danmaku_button)
        tile.set_recording_state('cache', replay_only=True, caching=True)
        check_edge(tile.danmaku_button)
        tile.set_recording_state('', replay_only=True)
        check_edge(tile.replay_button)
        tile.replay_button.hide()
        tile._layout_bottom_controls()
        check_edge(tile.danmaku_button)

    def test_fitted_transparent_bars_share_material_and_stay_inside_video(self):
        from ddm.tile_widgets import Tile
        from ddm.widget_support import TILE_BAR_HEIGHT

        tile = Tile({'room_id': '10', 'uname': 'fixture', 'live': True}, self.owner)
        self.owner.layout().addWidget(tile)
        self.owner.settings = {'windowed_transparent_controls': True, 'windowed_auto_hide_controls': True}
        self.owner.players = {tile: SimpleNamespace(video_fits_16_9=True)}
        self.owner.setAttribute(Qt.WA_ShowWithoutActivating)
        self.owner.move(-10000, -10000)
        self.owner.show()
        tile.set_video_active(True)
        tile.set_controls_visible(True)
        for width, height in ((820, 380), (510, 715)):
            self.owner.resize(width, height)
            QApplication.processEvents()
            frame = tile.video.geometry()
            self.assertTrue(tile.controls.windowed_overlay and tile.bottom.windowed_overlay)
            self.assertTrue(frame.contains(tile.controls.layout_rect))
            self.assertEqual(tile.bottom.layout_rect,
                             QRect(frame.x(), frame.bottom() + 1 - TILE_BAR_HEIGHT,
                                   frame.width(), TILE_BAR_HEIGHT))
            self.assertTrue(frame.contains(tile.bottom.layout_rect))
            self.assertTrue(tile.stream_badge.property('transparentPlaybackBadge'))
            self.assertTrue(tile.title_badge.property('transparentPlaybackBadge'))
            self.assertTrue(all(button.property('overVideo') for button in
                                (tile.quality_button, tile.reload_button, tile.close_button)))

            surface = QImage(tile.controls.size(), QImage.Format_ARGB32_Premultiplied)
            surface.fill(Qt.transparent)
            with QPainter(surface) as painter:
                tile.controls._render_badge(painter)
            first, second = tile.quality_button.geometry(), tile.reload_button.geometry()
            self.assertEqual(surface.pixelColor(first.center()).alpha(), theme.VIDEO_CONTROL_BACKING[3])
            self.assertEqual(surface.pixelColor(first.right()+2, second.center().y()).alpha(), 0)
            self.assertTrue(tile.controls.mask().contains(second.center()))
            self.assertFalse(tile.controls.mask().contains(QPoint(first.right()+2, second.center().y())))
            with patch('ddm.tile_controls.QCursor.pos', return_value=tile.mapToGlobal(frame.center())):
                tile.set_controls_visible(False)
                self.assertFalse(tile.controls.isVisible())
                self.assertFalse(tile.bottom.controls_exposed())
                self.assertEqual(tile.video.geometry(), frame)
                tile.set_controls_visible(True)
                self.assertTrue(tile.controls.isVisible())
                self.assertTrue(tile.bottom.controls_exposed())
                mask = tile.bottom.mask()
                self.assertFalse(mask.contains(tile.bottom.rect().bottomLeft()))
                self.assertFalse(mask.contains(tile.bottom.rect().bottomRight()))
                self.assertTrue(mask.contains(QPoint(tile.bottom.width() // 2, tile.bottom.height() - 1)))

        self.owner.setProperty('seamless', True)
        tile._layout_areas()
        tile.set_controls_visible(True)
        self.assertTrue(tile.bottom.mask().contains(tile.bottom.rect().bottomLeft()))
        self.assertTrue(tile.bottom.mask().contains(tile.bottom.rect().bottomRight()))
        self.owner.setProperty('seamless', False)
        tile._layout_areas()

        self.owner.settings['windowed_transparent_controls'] = False
        tile._layout_areas()
        frame = tile.video.geometry()
        self.assertFalse(tile.controls.windowed_overlay or tile.bottom.windowed_overlay)
        self.assertFalse(tile.quality_button.property('overVideo'))
        self.assertFalse(tile.stream_badge.property('transparentPlaybackBadge'))
        self.assertEqual(tile.bottom.layout_rect.topLeft(), QPoint(frame.x(), frame.bottom() + 1))
        self.assertEqual(tile.bottom.layout_rect.width(), frame.width())

        self.owner.players[tile].video_fits_16_9 = False
        tile.presentation_control.sync_video_fit()
        tile.bottom.set_fullscreen(False, windowed_overlay=True)
        tile.set_controls_visible(False)
        tile.set_controls_visible(True)
        self.assertTrue(tile.bottom.controls_exposed())
        self.assertTrue(tile.bottom.mask().contains(tile.bottom.rect().center()))

    def test_zero_volume_draws_mute_icon_without_changing_explicit_mute(self):
        from ddm.tile_widgets import Tile
        tile = Tile({'room_id': 'fixture', 'volume': 40, 'muted': False}, self.owner)
        button = tile.volume_button
        tile.set_volume(0)
        self.assertFalse(tile.muted)
        self.assertFalse(button.muted)
        silent = button.grab().toImage()
        tile.set_muted(True)
        self.assertEqual(button.grab().toImage(), silent)
        tile.set_volume(40)
        self.assertFalse(tile.muted)
        self.assertNotEqual(button.grab().toImage(), silent)

    def test_selected_volume_channels_keep_theme_blue_over_video(self):
        from unittest.mock import Mock

        button = ui.VolumeButton(self.owner)
        button.setProperty('tileButton', True)
        button.setProperty('overVideo', True)
        for hovered in (False, True):
            button.setProperty('hovered', hovered)
            for channel, selected in ((0, (True, True)), (button.CHANNEL_LEFT, (True, False)),
                                      (button.CHANNEL_RIGHT, (False, True))):
                button.set_state(False, 40, channel)
                painter = Mock()
                button._paint_channel(painter, 0, 0)
                colors = tuple(call.args[1] for call in painter.fillPath.call_args_list)
                self.assertEqual(tuple(color == theme.qcolor(theme.ACCENT) for color in colors), selected)

    def test_volume_wheel_clamps_emits_and_keeps_channel(self):
        button = ui.VolumeButton(self.owner)
        changed = []
        button.volumeChanged.connect(changed.append)
        for initial, delta, expected in ((98, 120, 100), (2, -120, 0), (0, 120, 3)):
            button.set_state(False, initial, button.CHANNEL_LEFT)
            event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, delta),
                                Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
            QCoreApplication.sendEvent(button, event)
            self.assertEqual(button.level, expected)
            self.assertEqual(button.muted, expected == 0)
            self.assertEqual(button.audio_channel, button.CHANNEL_LEFT)
            self.assertIn('声道：左', button.toolTip())
        self.assertEqual(changed, [100, 0, 3])
        button.set_state(True, 200, button.CHANNEL_RIGHT)
        self.assertEqual(button.level, 100)
        self.assertIn('声道：右', button.toolTip())
        self.assertIn('取消静音', button.toolTip())

    def test_solo_audio_requires_a_playing_tile_under_the_cursor(self):
        from ddm import snap_grid
        from ddm.app_shortcuts import AppShortcuts
        from ddm.wall_widgets import WallGrid

        owner = self.owner
        owner.settings = {}
        owner._fullscreen_tile = None
        rooms = [dict(room_id=str(i + 1), uname=f'fixture {i}', live=i != 2) for i in range(3)]
        wall = owner.wall = WallGrid(rooms, 'custom_grid16', owner)
        owner.layout().addWidget(wall)
        owner.resize(1400, 850)
        owner.show()
        first, second, offline = wall.tiles[:3]
        wall.pane_danmaku.apply({9: first})
        first.set_video_active(True)
        second.set_video_active(True)
        QApplication.processEvents()
        router = AppShortcuts(owner)
        owner._tile_under_cursor = router.tile_under_cursor
        cells = snap_grid.geometry(wall.snap_grid.size, wall._cells(), wall._corner_area(), wall.grid.spacing())
        gap = QPoint(first.geometry().right() + 1, first.geometry().center().y())
        panel = wall.pane_danmaku.panels[9]
        first.set_muted(False)
        second.set_muted(True)
        changes = []
        for tile in wall.tiles:
            tile.muteToggled.connect(lambda room, muted: changes.append(muted))
        for case, point in [('empty', cells[3].center()), ('gap', gap),
                            ('chat', panel.geometry().center()), ('offline', offline.geometry().center()),
                            ('outside', QPoint(-1, -1))]:
            with self.subTest(case=case), patch('ddm.app_shortcuts.QCursor.pos', return_value=wall.mapToGlobal(point)):
                router.toggle_solo_audio()
                self.assertEqual(changes, [])
                self.assertEqual((first.muted, second.muted), (False, True))

        with patch('ddm.app_shortcuts.QCursor.pos', return_value=second.mapToGlobal(second.rect().center())):
            second.set_video_active(False)
            router.toggle_solo_audio()
            self.assertEqual(changes, [])
            second.set_video_active(True)
            router.toggle_solo_audio()
            self.assertEqual((first.muted, second.muted), (True, False))

    def test_playback_wheel_steps_follow_settings_across_windows(self):
        from ddm.app_shortcuts import AppShortcuts
        from ddm.picture_in_picture_audio import AudioRow
        from ddm.playback_controls import VolumeSlider
        from ddm.tile_widgets import Tile
        from ddm.tray_preview import TrayPreviewAudio
        from ddm.wall_quick_settings import WallQuickSettingsMenu

        owner = self.owner
        tile = Tile({'room_id': 'fixture', 'volume': 40}, owner)
        pip = QWidget(None, Qt.Tool)
        self.addCleanup(pip.deleteLater)
        audio_panel = QWidget(pip, Qt.Tool)
        audio = AudioRow('fixture', 0, lambda *_args, **_kwargs: None, lambda _muted: None, audio_panel)
        tray = TrayPreviewAudio(QMenu(owner))
        quick = WallQuickSettingsMenu(owner)
        menu = tile.build_menu()
        owner.picture_in_picture = SimpleNamespace(floating=pip)
        owner.settings = {}
        owner.shortcuts = {}
        owner._fullscreen_tile = None
        owner.wall = SimpleNamespace(tiles=[])
        owner._tile_under_cursor = lambda: None
        router = AppShortcuts(owner)
        app = QApplication.instance()
        self.addCleanup(app.setWheelScrollLines, app.wheelScrollLines())
        app.setWheelScrollLines(5)
        app.installEventFilter(router)
        self.addCleanup(app.removeEventFilter, router)

        def changes(control, angle, modifier=Qt.NoModifier, pixels=0):
            if isinstance(control, VolumeSlider):
                control.setValue(40)
            else:
                control.set_state(False, 40)
            event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, pixels), QPoint(0, angle),
                                Qt.NoButton, modifier, Qt.NoScrollPhase, False)
            app.sendEvent(control, event)
            return (control.value() if isinstance(control, VolumeSlider) else control.level) - 40

        controls = (tile.volume_button, tile.volume_slider, tile.vertical_volume, menu.findChild(VolumeSlider),
                    audio.mute, audio.slider, tray.mute, tray.slider, quick.volume)
        for control in controls:
            self.assertEqual(changes(control, 120), 3)
            self.assertEqual(changes(control, 120, Qt.ShiftModifier), 10)
        owner.settings.update(hover_wheel_volume_step=4, wheel_volume_step=7)
        owner.shortcuts.update(volume_up='Alt+WheelUp', volume_down='Ctrl+WheelDown')
        for control in controls:
            self.assertEqual(changes(control, 240), 8)
            self.assertEqual(changes(control, 0, pixels=20), 4)
            self.assertEqual(changes(control, 0, pixels=-20), -4)
            self.assertEqual(changes(control, 120, Qt.ShiftModifier), 0)
            self.assertEqual(changes(control, 120, Qt.AltModifier), 7)
            self.assertEqual(changes(control, -120, Qt.ControlModifier), -7)
        for fullscreen in (False, True):
            tile.bottom.set_fullscreen(fullscreen, windowed_overlay=not fullscreen)
            for control in (tile.volume_button, tile.volume_slider):
                self.assertEqual(changes(control, 120), 4)
                self.assertEqual(changes(control, 120, Qt.AltModifier), 7)
        tile.bottom.set_fullscreen(False)

    def test_volume_click_releases_only_its_own_bar_editor_and_keeps_draft(self):
        from PySide6.QtWidgets import QLineEdit
        from ddm.plugins import PluginManager, TileControl
        from ddm.tile_widgets import Tile

        class Composer(TileControl):
            def __init__(self, ctx):
                super().__init__(QLineEdit(ctx.parent), minimum_width=90)

            def focus_input(self):
                self.widget.setFocus(Qt.ShortcutFocusReason)
                return True

        manager = PluginManager()
        self.addCleanup(manager.unload)
        manager.register_tile_control('test', 'composer', Composer)
        tile = Tile({'room_id': '1001', 'muted': False}, self.owner)
        self.owner.layout().addWidget(tile)
        manager.attach_tile(tile)
        edit = tile._plugin_controls.entries[0].control.widget
        edit.setText('unsent draft')
        sent = []
        edit.returnPressed.connect(lambda: sent.append(True))
        other = QLineEdit(self.owner)
        self.owner.layout().addWidget(other)
        self.owner.resize(990, 500)
        self.owner.show()
        self.owner.activateWindow()
        for overlay in (False, True):
            self.owner.settings = {'windowed_transparent_controls': overlay}
            tile._layout_areas()
            tile.set_controls_visible(True)
            QTest.qWait(50)
            for muted in (True, False):
                with self.subTest(overlay=overlay, muted=muted):
                    tile.focus_danmaku_input()
                    QTest.qWait(40)
                    self.assertTrue(edit.hasFocus())
                    if tile.bottom.isWindow():
                        # Activating the tool bar restores its last editor before the click.
                        self.owner.activateWindow()
                        tile.setFocus()
                        QTest.qWait(40)
                        self.assertFalse(edit.hasFocus())
                        tile.bottom.activateWindow()
                        QTest.qWait(40)
                        self.assertTrue(edit.hasFocus())
                    QTest.mouseClick(tile.volume_button, Qt.LeftButton)
                    QTest.qWait(40)
                    self.assertEqual(tile.muted, muted)
                    self.assertIs(QApplication.focusWidget(), tile)
                    self.assertEqual(edit.text(), 'unsent draft')
                    self.assertFalse(sent)
            if not overlay:
                other.setFocus()
                QTest.mouseClick(tile.volume_button, Qt.LeftButton)
                self.assertTrue(other.hasFocus())
                tile.set_muted(False)
        tile.focus_danmaku_input()
        QTest.qWait(40)
        self.assertTrue(edit.hasFocus())
        self.assertFalse(sent)

    def test_volume_icon_right_click_cycles_only_its_tile_without_a_menu(self):
        from ddm.tile_widgets import Tile

        tile = Tile({'room_id': '1001', 'volume': 40, 'muted': True}, self.owner)
        other = Tile({'room_id': '1002', 'volume': 35, 'muted': False}, self.owner)
        for pane in (tile, other):
            self.owner.layout().addWidget(pane)
        self.owner.show()
        button = tile.volume_button
        position = button.rect().center()
        global_position = button.mapToGlobal(position)
        opened = []

        def dismiss_popup():
            if popup := QApplication.activePopupWidget():
                opened.append(True)
                popup.close()

        states = [(False, 0), (False, button.CHANNEL_LEFT),
                  (False, button.CHANNEL_RIGHT), (True, button.CHANNEL_RIGHT), (False, 0)]
        for muted, channel in states:
            with self.subTest(muted=muted, channel=channel):
                QTimer.singleShot(0, self.owner, dismiss_popup)
                event = QContextMenuEvent(QContextMenuEvent.Mouse, position, global_position)
                QCoreApplication.sendEvent(button, event)
                QCoreApplication.processEvents()
                self.assertTrue(event.isAccepted())
                self.assertEqual((tile.muted, tile.audio_channel, tile.volume), (muted, channel, 40))
                self.assertEqual((button.muted, button.audio_channel), (muted, channel))
                self.assertEqual((other.muted, other.audio_channel, other.volume), (False, 0, 35))

        self.assertFalse(opened)
        self.assertIn('右键轮换声道与静音', button.toolTip())
        wheel = QWheelEvent(QPointF(position), QPointF(global_position), QPoint(), QPoint(0, 120),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QCoreApplication.sendEvent(button, wheel)
        self.assertEqual((tile.volume, tile.audio_channel), (43, 0))
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertTrue(tile.muted)

    def test_tile_audio_sync_updates_all_controls_without_audio_signals(self):
        from ddm.tile_widgets import Tile
        tile = Tile({'room_id': 'fixture'}, self.owner)
        self.owner.layout().addWidget(tile)
        signals = []
        tile.muteToggled.connect(lambda *_: signals.append('mute'))
        tile.volumeChanged.connect(lambda *_: signals.append('volume'))
        for muted, volume, channel in ((True, 25, 3), (False, 70, 4)):
            tile.muted, tile.volume, tile.audio_channel = muted, volume, channel
            tile.sync_audio_ui()
            self.assertEqual((tile.volume_button.muted, tile.volume_button.level,
                              tile.volume_button.audio_channel), (muted, volume, channel))
            self.assertEqual(tile.volume_slider.value(), volume)
            self.assertEqual(tile.vertical_volume.value(), volume)
            self.assertEqual(tile.volume_label.text(), str(volume))
        self.assertFalse(signals)

    def test_user_volume_feedback_centers_updates_and_expires(self):
        from ddm.tile_widgets import Tile

        tile = Tile({'room_id': 'fixture', 'volume': 30}, self.owner)
        self.owner.layout().addWidget(tile)
        self.owner.setAttribute(Qt.WA_ShowWithoutActivating)
        self.owner.move(-12000, -12000)
        self.owner.resize(720, 380)
        self.owner.show()
        QApplication.processEvents()
        feedback = tile.volume_feedback
        tile.set_volume(40)
        self.assertTrue(feedback.isHidden())
        self.assertFalse(feedback.timer.isActive())

        tile.adjust_volume(20)
        self.assertTrue(feedback.isVisible())
        self.assertEqual(feedback.text, '20%')
        self.assertTrue(feedback.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertEqual(feedback.focusPolicy(), Qt.NoFocus)
        self.assertTrue(feedback.timer.isActive())
        self.assertEqual(feedback.timer.interval(), 1200)
        if QApplication.platformName() == 'windows':
            import ctypes
            from ctypes import wintypes
            QTest.qWait(65)
            self.assertTrue(feedback._alpha_uploaded)
            send = ctypes.windll.user32.SendMessageW
            send.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
            send.restype = ctypes.c_ssize_t
            self.assertEqual(send(int(feedback.winId()), 0x0084, 0, 0), -1)

        tile.adjust_volume(0)
        self.assertEqual(feedback.text, '0%')
        self.assertTrue(feedback.silent)
        self.owner.resize(540, 360)
        QApplication.processEvents()
        difference = feedback.geometry().center() - tile.video.geometry().center()
        self.assertLessEqual(difference.manhattanLength(), 2)
        self.assertTrue(tile.video.geometry().contains(feedback.geometry()))

        feedback.timer.setInterval(30)
        tile.adjust_volume(100)
        self.assertEqual(feedback.text, '100%')
        QTest.qWait(75)
        self.assertTrue(feedback.isHidden())
        tile.adjust_volume(35)
        tile.set_room({'room_id': 'replacement'})
        self.assertTrue(feedback.isHidden())
        self.assertFalse(feedback.timer.isActive())
        tile.adjust_volume(50)
        tile.hide()
        self.assertTrue(feedback.isHidden())
        self.assertFalse(feedback.timer.isActive())

    def test_direct_volume_sliders_clear_feedback(self):
        from ddm.playback_controls import VolumeSlider
        from ddm.tile_widgets import Tile

        tile = Tile({'room_id': 'fixture', 'volume': 30}, self.owner)
        self.owner.layout().addWidget(tile)
        self.owner.setAttribute(Qt.WA_ShowWithoutActivating)
        self.owner.move(-12000, -12000)
        self.owner.resize(720, 380)
        self.owner.show()
        QApplication.processEvents()
        menu = tile.build_menu()
        self.addCleanup(menu.deleteLater)
        context_slider = menu.findChild(VolumeSlider)
        self.assertIsNotNone(context_slider)
        for slider, value in ((tile.volume_slider, 65), (tile.vertical_volume, 70), (context_slider, 75)):
            tile.adjust_volume(40)
            self.assertTrue(tile.volume_feedback.isVisible())
            slider.setValue(value)
            self.assertEqual(tile.volume, value)
            self.assertEqual(tile.volume_slider.value(), value)
            self.assertEqual(tile.vertical_volume.value(), value)
            self.assertTrue(tile.volume_feedback.isHidden())
            self.assertFalse(tile.volume_feedback.timer.isActive())

    def test_video_masks_only_use_final_geometry_when_switching_presentation(self):
        from ddm.picture_in_picture import _layout_after_transition
        from ddm.tile_widgets import Tile

        tile = Tile({'room_id': 'fixture'}, self.owner)
        self.owner.settings = {}
        self.owner.players = {tile: SimpleNamespace(video_fits_16_9=True)}
        self.owner.layout().addWidget(tile)
        self.owner.resize(720, 480)
        self.owner.show()
        tile.set_video_active(True)
        QApplication.processEvents()
        self.assertTrue(tile.property('videoAdapted'))
        for pip in (True, False):
            with self.subTest(pip=pip), patch.object(tile.video, 'setMask', wraps=tile.video.setMask) as apply:
                tile.hide()
                with _layout_after_transition([tile]):
                    tile.setProperty('pictureInPicture', pip)
                    tile.set_controls_visible(False)
                    tile._layout_areas()
                    tile.show()
                    apply.assert_not_called()
                self.assertFalse(tile._presentation_changing)
                self.assertEqual(apply.call_count, 1)
                self.assertEqual(tile.video.mask().boundingRect(), tile.video.rect())
                self.assertEqual(tile.video_danmaku.geometry(), tile.video.geometry())
                self.assertEqual(tile.property('videoAdapted'), not pip)
                self.assertTrue(all(c.isHidden() == pip for c in tile.video_corners))

        # Smooth switching installs the previous mask before invalidating the key.
        tile._video_mask_key = None
        with patch.object(tile.video, 'clearMask', wraps=tile.video.clearMask) as clear:
            tile._layout_areas()
            clear.assert_not_called()
            with patch.object(tile.video, 'setMask', wraps=tile.video.setMask) as apply:
                tile._refresh_overlay_masks()
            clear.assert_called_once_with()
            self.assertEqual(apply.call_count, 1)
            self.assertEqual(tile.video.mask().boundingRect(), tile.video.rect())
            self.assertEqual(tile.video_danmaku.mask().boundingRect(), tile.video.rect())

    def test_pip_hover_and_move_keep_windowed_bar_hidden_until_restore(self):
        from ddm.tile_widgets import Tile

        self.owner.settings = {'windowed_transparent_controls': True}
        tile = Tile({'room_id': 'fixture'}, self.owner)
        self.owner.layout().addWidget(tile)
        self.owner.setAttribute(Qt.WA_ShowWithoutActivating)
        self.owner.move(-12000, -12000)
        self.owner.resize(720, 380)
        self.owner.show()
        QApplication.processEvents()
        self.assertTrue(tile.bottom.windowed_overlay and tile.bottom.controls_exposed())

        tile.setProperty('pictureInPicture', True)
        tile._layout_areas()
        tile._poll_control_hover()
        self.assertTrue(tile.bottom.isHidden())
        self.owner.move(-12100, -12100)
        tile.bottom.sync_owner_position()
        self.assertTrue(tile.bottom.isHidden())

        tile.setProperty('pictureInPicture', False)
        tile._layout_areas()
        self.assertTrue(tile.bottom.controls_exposed())

    def test_revealing_the_auto_hidden_windowed_bar_clears_feedback(self):
        from ddm.tile_widgets import Tile

        self.owner.settings = {'windowed_transparent_controls': True, 'windowed_auto_hide_controls': True}
        tile = Tile({'room_id': 'fixture'}, self.owner)
        self.owner.layout().addWidget(tile)
        self.owner.setAttribute(Qt.WA_ShowWithoutActivating)
        self.owner.move(-12000, -12000)
        self.owner.resize(720, 380)
        self.owner.show()
        QApplication.processEvents()
        tile.set_controls_visible(False)
        self.assertFalse(tile.bottom.controls_exposed())

        tile.adjust_volume(40)
        self.assertTrue(tile.volume_feedback.isVisible())
        self.assertFalse(tile.bottom.controls_exposed())
        tile.set_controls_visible(True)
        self.assertTrue(tile.bottom.controls_exposed())
        self.assertTrue(tile.volume_feedback.isHidden())
        self.assertFalse(tile.volume_feedback.timer.isActive())

        tile.adjust_volume(50)
        tile.set_controls_visible(True)
        self.assertTrue(tile.volume_feedback.isVisible())
        self.assertEqual(tile.volume_feedback.text, '50%')

        tile.set_controls_visible(False)
        tile.volume_feedback.display_message(tile.video.geometry(), '已保存即时回放')
        tile.set_controls_visible(True)
        self.assertTrue(tile.volume_feedback.isVisible())
        self.assertEqual(tile.volume_feedback.text, '已保存即时回放')
        tile.adjust_volume(50)
        self.owner.settings['windowed_auto_hide_controls'] = False
        tile.set_controls_visible(False)
        self.assertTrue(tile.bottom.controls_exposed())
        tile.set_controls_visible(True)
        self.assertTrue(tile.volume_feedback.isVisible())

    def test_volume_feedback_follows_the_playback_bar_material(self):
        from ddm.tile_widgets import Tile

        self.owner.settings = {'windowed_transparent_controls': False}
        tile = Tile({'room_id': 'fixture', 'volume': 30}, self.owner)
        self.owner.layout().addWidget(tile)
        self.owner.setAttribute(Qt.WA_ShowWithoutActivating)
        self.owner.move(-12000, -12000)
        self.owner.resize(640, 380)
        self.owner.show()
        QApplication.processEvents()
        tile.adjust_volume(60)
        feedback = tile.volume_feedback

        def rendered():
            image = QImage(feedback.size(), QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            painter = QPainter(image)
            feedback._render_badge(painter)
            painter.end()
            return image

        self.assertFalse(feedback.over_video)
        self.assertEqual(rendered().pixelColor(8, 23), theme.qcolor(theme.ELEVATED))
        self.owner.settings['windowed_transparent_controls'] = True
        tile._layout_areas()
        self.assertTrue(tile.bottom.windowed_overlay)
        self.assertTrue(feedback.over_video)
        self.assertTrue(feedback.isVisible())
        self.assertEqual(feedback.text, '60%')
        image = rendered()
        self.assertEqual(image.pixelColor(8, 23).alpha(), theme.VIDEO_CONTROL_BACKING[3])
        self.assertGreater(image.pixelColor(30, 36).alpha(), image.pixelColor(72, 36).alpha())
        if QApplication.platformName() == 'windows':
            QTest.qWait(65)
            self.assertTrue(feedback._alpha_uploaded)
            self.assertEqual(feedback._last_alpha_state[-1], feedback._layered_render_key())

        self.owner.settings['windowed_transparent_controls'] = False
        tile.setProperty('fullscreen', True)
        tile._layout_areas()
        self.assertTrue(feedback.over_video)
        tile.setProperty('fullscreen', False)
        tile.setProperty('pictureInPicture', True)
        tile._layout_areas()
        self.assertTrue(feedback.over_video)
        tile.setProperty('pictureInPicture', False)
        tile._layout_areas()
        self.assertFalse(feedback.over_video)

    def test_host_swap_keeps_actual_volume_icons_in_sync_with_players(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from ddm.tile_widgets import Tile
        from ddm.room_placement import RoomPlacement
        source = Tile({'room_id': 'fixture-live', 'live': True}, self.owner)
        target = Tile({'room_id': 'fixture-vod', 'watchlater_bvid': 'fixture-vod'}, self.owner)
        for tile in (source, target):
            self.owner.layout().addWidget(tile)
        source.set_volume(25)
        source.set_muted(True)
        target.set_volume(70)
        target.set_muted(False)
        players = {tile: SimpleNamespace(volume=tile.volume, muted=tile.muted,
                    set_volume=lambda value, t=tile: setattr(players[t], 'volume', value),
                    set_muted=lambda value, t=tile: setattr(players[t], 'muted', value),
                    set_audio_channel=Mock(), reapply_audio_channel=Mock())
                   for tile in (source, target)}
        host = SimpleNamespace(wall=SimpleNamespace(tiles=[source, target], relayout=Mock()),
                               players=players, _refresh_meta=Mock())
        self.assertTrue(RoomPlacement(host).hot_swap(source, target))
        self.assertFalse(source.muted)
        self.assertTrue(target.muted)
        for tile in (source, target):
            self.assertEqual(tile.muted, players[tile].muted)
            self.assertEqual(tile.volume_button.muted, players[tile].muted)
            self.assertEqual(tile.volume_button.level, players[tile].volume)

    def test_pause_orientation_and_toggle_states(self):
        pause = ui.PauseButton(self.owner)
        pause.set_paused(True)
        self.assertTrue(pause.paused)
        self.assertEqual(pause.toolTip(), '继续播放')
        pause.set_paused(False)
        self.assertEqual(pause.toolTip(), '暂停这一路')
        sidebar = ui.SidebarToggleButton(self.owner)
        sidebar.show()
        for portrait in (False, True):
            sidebar.set_orientation(portrait, False)
            self.assertEqual(sidebar.accessibleName(), '收起关注栏')
            before = sidebar.grab().toImage()
            sidebar.set_orientation(portrait, True)
            self.assertEqual(sidebar.accessibleName(), '展开关注栏')
            self.assertFalse(sidebar.text())
            self.assertNotEqual(sidebar.grab().toImage(), before)
        danmaku = ui.DanmakuToggleButton('弹', self.owner)
        danmaku.setCheckable(True)
        QTest.mouseClick(danmaku, Qt.LeftButton)
        self.assertTrue(danmaku.isChecked())

    def test_settings_gear_is_monochrome_and_keeps_click_behavior(self):
        from ddm.playback_controls import DanmakuSettingsButton
        button = DanmakuSettingsButton(self.owner)
        self.owner.layout().addWidget(button)
        self.owner.show()
        clicked = []
        button.clicked.connect(lambda: clicked.append(True))
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertEqual(clicked, [True])
        self.assertEqual(button.text(), '')
        self.assertEqual(button.accessibleName(), '弹幕观看设置')
        for mode in ('dark', 'light'):
            theme.apply(mode)
            image = QImage(button.size(), QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            button.render(image)
            self.assertFalse(image.isNull())

    def test_tile_uses_pause_glyph_and_settings_button_in_host(self):
        from ddm.tile_widgets import Tile
        from ddm.playback_badges import PauseIndicator
        from ddm.playback_controls import DanmakuSettingsButton
        tile = Tile({'room_id': 'fixture', 'live': False}, self.owner)
        self.owner.layout().addWidget(tile)
        self.owner.show()
        self.assertIsInstance(tile.pause_overlay, PauseIndicator)
        self.assertIsInstance(tile.danmaku_settings_button, DanmakuSettingsButton)
        tile._player_active = True
        tile.set_paused(True)
        self.assertFalse(tile.pause_overlay.isHidden())
        tile.set_paused(False)
        self.assertTrue(tile.pause_overlay.isHidden())
        with patch.object(tile.danmaku_settings_menu, 'open_at') as opened:
            QTest.mouseClick(tile.danmaku_settings_button, Qt.LeftButton)
        opened.assert_called_once()

    def test_reconnect_tile_feedback_tracks_refresh_lifetime(self):
        from ddm.stream_playback import StreamPlayback
        from ddm.tile_widgets import Tile

        tile = Tile({'room_id': '1000', 'live': True}, self.owner)
        self.owner.setAttribute(Qt.WA_DontShowOnScreen)
        self.owner.layout().addWidget(tile)
        self.owner.resize(720, 320)
        self.owner.show()
        tile.set_controls_visible(True)
        tile._control_hover_timer.stop()
        button = tile.reload_button
        original = button.geometry()
        calls = []
        tile.reloadRequested.connect(calls.append)
        with patch.object(motion, 'enabled', return_value=True):
            tile._set_control_hover(button)
            QTest.mousePress(button, Qt.LeftButton)
            animation = button._press_animation
            self.assertIsNotNone(animation)
            animation.setCurrentTime(animation.duration())
            self.assertEqual(button._press_scale, .97)
            QTest.mouseRelease(button, Qt.LeftButton)
            animation.setCurrentTime(animation.duration())
            self.assertEqual(button._press_scale, 1.)
            self.assertEqual(calls, [tile.room])
            spin = button._spin
            self.assertEqual(spin.duration(), 600)
            self.assertEqual(spin.loopCount(), 1)
            StreamPlayback._refreshing(tile, True, keep_quality=True)
            self.assertFalse(button.isEnabled())
            for elapsed in (600, 750, 1350):
                spin.setCurrentTime(elapsed)
                self.assertEqual(spin.state(), QAbstractAnimation.Running)
                self.assertAlmostEqual(spin.currentValue(), (elapsed % 600) * .6, delta=.1)
            button.set_refreshing(True)
            self.assertEqual(spin.currentTime(), 1350)
            button.hide()
            self.assertEqual(spin.state(), QAbstractAnimation.Stopped)
            button.show()
            self.assertEqual(spin.state(), QAbstractAnimation.Running)
            spin.setCurrentTime(1450)
            StreamPlayback._refreshing(tile, False, keep_quality=True)
            self.assertTrue(button.isEnabled())
            spin.setCurrentTime(1800)
            self.assertEqual(spin.state(), QAbstractAnimation.Stopped)
            self.assertEqual(button.geometry(), original)
            button.click()
            button.set_refreshing(True)
            spin.setCurrentTime(50)
            button.set_refreshing(False)
            spin.setCurrentTime(600)
            self.assertEqual(spin.state(), QAbstractAnimation.Stopped)
            button.set_refreshing(True)
            button.hide()
            button.set_refreshing(False)
            button.show()
            self.assertEqual(spin.state(), QAbstractAnimation.Stopped)
        with patch.object(motion, 'enabled', return_value=False):
            button.click()
            button.set_refreshing(True)
            self.assertEqual(spin.state(), QAbstractAnimation.Stopped)
            self.assertEqual(len(calls), 3)

    def test_refresh_animation_hides_resumes_and_dies_with_owner(self):
        button = ui.RefreshButton(self.owner)
        self.owner.layout().addWidget(button)
        animation = button._spin
        self.assertIs(animation.parent(), button)
        with patch.object(motion, 'enabled', return_value=True):
            button.set_refreshing(True)
            self.assertEqual(animation.state(), QAbstractAnimation.Stopped)
            self.owner.show()
            self.assertEqual(animation.state(), QAbstractAnimation.Running)
            animation.setCurrentTime(250)
            self.assertGreater(button._angle, 0)
            button.hide()
            self.assertEqual(animation.state(), QAbstractAnimation.Stopped)
            button.show()
            self.assertEqual(animation.state(), QAbstractAnimation.Running)
            button.set_refreshing(False)
            self.assertEqual(animation.state(), QAbstractAnimation.Stopped)
            self.assertEqual(button._angle, 0)
        with patch.object(motion, 'enabled', return_value=False):
            button.set_refreshing(True)
            self.assertEqual(animation.state(), QAbstractAnimation.Stopped)
        self.owner.close()
        self.owner.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(isValid(button))
        self.assertFalse(isValid(animation))

    def test_live_tile_controls_use_neutral_feedback_without_moving_hit_areas(self):
        from ddm import continuous_corners
        from ddm.tile_widgets import Tile
        self.addCleanup(theme.apply, theme.mode())
        theme.apply('dark')
        self.owner.setAttribute(Qt.WA_DontShowOnScreen)
        self.owner.resize(720, 320)
        tile = Tile({'room_id': '1000', 'live': False}, self.owner)
        self.owner.layout().addWidget(tile)
        self.owner.show()
        tile.set_controls_visible(True)
        tile._control_hover_timer.stop()
        buttons = (tile.pause_button, tile.volume_button, tile.danmaku_button, tile.danmaku_settings_button,
                   tile.recording_button, tile.fullscreen_button, tile.quality_button, tile.reload_button,
                   tile.close_button)
        surfaces = continuous_corners._filter
        for mode in ('light', 'dark'):
            theme.apply(mode)
            QApplication.processEvents()
            for button in buttons:
                with self.subTest(mode=mode, tip=button.toolTip()):
                    button.setProperty('hovered', False)
                    idle = surfaces.values(button, overrides={'hover': False})
                    hover = surfaces.values(button, overrides={'hover': True})
                    pressed = surfaces.values(button, overrides={'hover': True, 'pressed': True})
                    if button.parentWidget() is tile.controls:
                        disabled = surfaces.values(button, overrides={'disabled': True})
                        colors = ('#F0F3F8', '#E7EFF7', '#CFE4F2') if mode == 'light' else (
                            '#15171c', '#282c33', '#1d2026')
                        self.assertEqual(tuple(style['background'] for style in (idle, hover, pressed)), colors)
                        self.assertEqual(button.icon_color().name(), '#202630' if mode == 'light' else '#e7ebf0')
                        self.assertEqual(disabled['background'], idle['background'])
                        for style in (idle, hover, pressed, disabled):
                            self.assertEqual(style['border'], 'none')
                    else:
                        self.assertTrue(hover['background'].endswith(', 0.15)'))
                        self.assertTrue(pressed['background'].endswith(', 0.27)'))
                        self.assertNotEqual(idle['background'], hover['background'])
                        self.assertEqual(pressed['border'], 'none')
                    self.assertEqual(button.cursor().shape(), Qt.PointingHandCursor)
            tile.set_status('播放中')
            self.assertEqual(tile.status_label.text(), '')
        button = tile.pause_button
        geometry = button.geometry()
        button.setProperty('hovered', True)
        point = QPoint(button.width() - 7, button.height() // 2)
        hovered = button.grab().toImage().pixelColor(point)
        with patch.object(motion, 'enabled', return_value=True):
            QTest.mousePress(button, Qt.LeftButton)
            self.assertNotEqual(button.grab().toImage().pixelColor(point), hovered)
            animation = button._press_animation
            animation.setCurrentTime(animation.duration())
            self.assertEqual(button._press_scale, .97)
            QTest.mouseRelease(button, Qt.LeftButton)
            animation.setCurrentTime(animation.duration())
            self.assertEqual(button._press_scale, 1.)
        with patch.object(motion, 'enabled', return_value=False):
            QTest.mousePress(button, Qt.LeftButton)
            self.assertTrue(button.isDown())
            self.assertEqual(button._press_scale, 1.)
            QTest.mouseRelease(button, Qt.LeftButton)
        self.assertEqual(button.geometry(), geometry)

        tile.bottom.set_fullscreen(True)
        theme.apply('light')
        self.assertEqual(surfaces.values(tile.pause_button, overrides={'hover': True})['background'],
                         'rgba(231, 235, 240, 0.15)')
        tile.bottom.set_fullscreen(False)

        menu = tile.danmaku_settings_menu
        menu.setAttribute(Qt.WA_DontShowOnScreen)
        menu.open_at(tile.danmaku_settings_button, tile.video_danmaku.settings)
        self.assertTrue(tile.danmaku_settings_button.property('playbackPopupOpen'))
        menu.hide()
        self.assertFalse(tile.danmaku_settings_button.property('playbackPopupOpen'))
        tile.volume_menu.setAttribute(Qt.WA_DontShowOnScreen)
        tile.volume_menu.show()
        self.assertTrue(tile.volume_button.property('playbackPopupOpen'))
        tile.volume_menu.hide()
        self.assertFalse(tile.volume_button.property('playbackPopupOpen'))

    def test_playback_glass_changes_menus_without_changing_top_buttons(self):
        from ddm.playback_material import sync_controls
        from ddm.tile_widgets import Tile

        self.addCleanup(theme.apply, theme.mode())
        theme.apply('dark')
        self.owner.setAttribute(Qt.WA_DontShowOnScreen)
        self.owner.resize(720, 320)
        tile = Tile({'room_id': '1000', 'live': True}, self.owner)
        self.owner.layout().addWidget(tile)
        tile.set_quality_options([{'qn': 10000, 'desc': '原画'}, {'qn': 400, 'desc': '蓝光'}])
        self.owner.show()
        tile.set_controls_visible(True)
        tile._control_hover_timer.stop()
        buttons = (tile.quality_button, tile.reload_button, tile.close_button)
        sizes = [button.geometry() for button in buttons]
        idle = [button.grab().toImage() for button in buttons]
        for button, before in zip(buttons, idle):
            scale = before.devicePixelRatio()
            x, y = before.width() // 2, round(3 * scale)
            self.assertEqual(before.pixelColor(x, y).name(), '#15171c')
            button.setProperty('hovered', True)
            self.assertEqual(button.grab().toImage().pixelColor(x, y).name(), '#282c33')
            button.setDown(True)
            self.assertEqual(button.grab().toImage().pixelColor(x, y).name(), '#1d2026')
            button.setDown(False)
            button.setProperty('hovered', False)
        sync_controls(tile, {'settings_glass_enabled': True, 'settings_glass_opacity': 0})
        for button, before in zip(buttons, idle):
            self.assertEqual(button.grab().toImage(), before)
        self.assertEqual([button.geometry() for button in buttons], sizes)

        def background_alpha(menu):
            image = menu.grab().toImage()
            self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
            return image.pixelColor(menu.width() // 2, 4).alpha()

        menu = tile.danmaku_settings_menu
        menu.open_at(tile.danmaku_settings_button, tile.video_danmaku.settings)
        frosted = background_alpha(menu)
        sync_controls(tile, {'settings_glass_enabled': True, 'settings_glass_opacity': 100})
        self.assertLess(frosted, background_alpha(menu))
        sync_controls(tile, {'settings_glass_enabled': False})
        self.assertIsNone(tile.controls.property('playbackGlassOpacity'))
        self.assertEqual(background_alpha(menu), 255)
        menu.hide()

        sync_controls(tile, {'settings_glass_enabled': True, 'settings_glass_opacity': 0})
        expected = tile._quality_choices()[0][1]
        seen = []
        def select_quality():
            popup = QApplication.activePopupWidget()
            popup_alpha = popup.grab().toImage().pixelColor(popup.width() // 2, 4).alpha()
            seen.append((popup.testAttribute(Qt.WA_TranslucentBackground), popup_alpha))
            popup.setActiveAction(popup.actions()[0])
            QTest.keyClick(popup, Qt.Key_Enter)
            popup.hide()
        QTimer.singleShot(0, select_quality)
        tile._open_quality_menu()
        self.assertTrue(seen[0][0])
        self.assertLess(seen[0][1], 255)
        self.assertEqual(tile.quality, expected)

    def test_playback_submenu_uses_the_solid_context_menu_surface(self):
        from ddm.playback_material import refresh_plugin_popups

        self.addCleanup(theme.apply, theme.mode())
        theme.apply('dark')
        self.owner.settings = {'settings_glass_enabled': True, 'settings_glass_opacity': 35}
        parent = QMenu(self.owner)
        menu = ui.PlaybackSettingsMenu(parent, settings_owner=self.owner)
        parent.addMenu(menu)
        menu.setAttribute(Qt.WA_DontShowOnScreen)
        menu.addAction('1.25×').setCheckable(True)
        with patch('ddm.playback_material.apply_blur') as blur:
            menu.popup(QPoint(80, 80))
            refresh_plugin_popups(self.owner)
            blur.assert_not_called()
            self.assertFalse(menu.property('settings_glass_enabled'))
            image = menu.grab().toImage()
            self.assertEqual(image.pixelColor(image.width() // 2, round(4 * image.devicePixelRatio())).alpha(), 255)
            menu.hide()

    def test_playback_picker_only_uses_tint_outside_a_context_menu(self):
        self.owner.settings = {'settings_glass_enabled': True, 'settings_glass_opacity': 35}
        parent = QMenu(self.owner)
        for anchor in (parent, self.owner):
            with self.subTest(submenu=anchor is parent):
                picker = QMenu(anchor)
                image = QImage(100, 40, QImage.Format_ARGB32_Premultiplied)
                image.fill(Qt.transparent)
                with QPainter(image) as painter:
                    ui.paint_playback_popup(picker, painter, image.rect().toRectF(), 8)
                center = image.pixelColor(50, 20)
                if anchor is parent:
                    self.assertEqual(center, theme.qcolor(theme.ELEVATED))
                else:
                    self.assertLess(center.alpha(), 255)

    def test_playback_settings_menu_updates_native_material_in_place(self):
        from ddm.playback_material import refresh_plugin_popups

        self.addCleanup(theme.apply, theme.mode())
        theme.apply('dark')
        self.owner.settings = {'settings_glass_enabled': True, 'settings_glass_opacity': 35}
        menu = ui.PlaybackSettingsMenu(self.owner, settings_owner=self.owner)
        menu.setAttribute(Qt.WA_DontShowOnScreen)
        menu.setStyleSheet('QLabel {color: red;}')
        menu.addAction('Settings')

        def alpha():
            image = menu.grab().toImage()
            return image.pixelColor(image.width() // 2, round(4 * image.devicePixelRatio())).alpha()

        with patch('ddm.playback_material.apply_blur', side_effect=lambda widget, enabled: enabled) as blur:
            menu.popup(QPoint(80, 80))
            self.assertTrue(menu.property('settings_glass_enabled'))
            self.assertEqual(menu.property('settings_glass_opacity'), 35)
            self.assertAlmostEqual(alpha(), 89, delta=1)
            hwnd = menu.winId()
            self.owner.settings['settings_glass_opacity'] = 0
            refresh_plugin_popups(self.owner)
            self.assertTrue(menu.isVisible())
            self.assertEqual(menu.winId(), hwnd)
            self.assertEqual(alpha(), 1)
            self.owner.settings['settings_glass_enabled'] = False
            refresh_plugin_popups(self.owner)
            blur.assert_called_with(menu, False)
            self.assertEqual(alpha(), 255)
            self.assertIn('QLabel {color: red;}', menu.styleSheet())
            menu.hide()

        self.owner.settings['settings_glass_enabled'] = True
        with patch('ddm.playback_material.apply_blur', return_value=False):
            menu.popup(QPoint(80, 80))
            self.assertFalse(menu.property('settings_glass_enabled'))
            self.assertEqual(alpha(), 255)
            menu.hide()

    def test_playback_volume_thumbs_enlarge_without_changing_hit_geometry(self):
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QStyle, QStyleOptionSlider
        from ddm.tile_widgets import Tile

        self.addCleanup(theme.apply, theme.mode())
        theme.apply('dark')
        self.owner.setAttribute(Qt.WA_DontShowOnScreen)
        self.owner.resize(720, 320)
        tile = Tile({'room_id': '1000'}, self.owner)
        self.owner.layout().addWidget(tile)
        self.owner.show()
        tile.volume_menu.setAttribute(Qt.WA_DontShowOnScreen)
        tile.volume_menu.show()
        QApplication.processEvents()

        def handle(slider):
            option = QStyleOptionSlider()
            slider.initStyleOption(option)
            return slider.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, slider)

        def white_pixels(slider):
            image = slider.grab().toImage()
            return sum(image.pixelColor(x, y) == QColor('white') for x in range(image.width())
                       for y in range(image.height()))

        for slider in (tile.volume_slider, tile.vertical_volume):
            with self.subTest(orientation=slider.orientation()):
                rect = handle(slider)
                value = slider.value()
                idle = white_pixels(slider)
                QTest.mousePress(slider, Qt.LeftButton, pos=rect.center())
                self.assertTrue(slider.isSliderDown())
                self.assertEqual(handle(slider), rect)
                self.assertGreater(white_pixels(slider), idle)
                QTest.mouseRelease(slider, Qt.LeftButton, pos=rect.center())
                self.assertEqual(slider.value(), value)
                self.assertEqual(white_pixels(slider), idle)

    def test_controls_paint_states_in_both_themes_and_multiple_scales(self):
        from ddm.playback_controls import VolumePopup
        buttons = [ui.VolumeButton(self.owner), ui.PauseButton(self.owner),
                   ui.RecordingButton('REC', self.owner), ui.RefreshButton(self.owner),
                   ui.DanmakuToggleButton('弹', self.owner), ui.SidebarToggleButton(self.owner)]
        for button in buttons:
            self.owner.layout().addWidget(button)
        buttons[0].set_state(True, 0)
        buttons[1].set_paused(True)
        buttons[2].setProperty('replayOnly', True)
        buttons[3].set_refreshing(True)
        buttons[4].setCheckable(True)
        buttons[4].setChecked(True)
        buttons[5].set_orientation(True, False)
        popup = VolumePopup(self.owner, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        popup.setObjectName('TileVolumePopup')
        popup.setFixedSize(180, 38)
        self.assertIs(popup.parentWidget(), self.owner)
        self.assertTrue(popup.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        for mode in ('dark', 'light'):
            theme.apply(mode)
            QApplication.instance().setStyleSheet(theme.qss())
            for button in [*buttons, popup]:
                button.ensurePolished()
                button.resize(button.sizeHint().expandedTo(button.minimumSize()))
                for scale in (1, 1.5, 2):
                    with self.subTest(mode=mode, control=type(button).__name__, scale=scale):
                        image = QImage(round(button.width() * scale), round(button.height() * scale),
                                       QImage.Format_ARGB32_Premultiplied)
                        image.setDevicePixelRatio(scale)
                        image.fill(Qt.transparent)
                        painter = QPainter(image)
                        button.render(painter, QPoint())
                        painter.end()
                        self.assertTrue(any(image.constBits()))


if __name__ == '__main__':
    app = QApplication.instance() or QApplication([])
    unittest.main()
