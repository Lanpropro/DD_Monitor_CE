"""Corner selection markers and native loading pills render correctly."""
import math
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['DDM_NO_SAVE'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from ddm import theme
from ddm.widgets import LoadingIndicator, NavSelectionCheck, StreamBadge, WallPaneBorder
from ddm.video_surface import VideoCorner

APP = QApplication.instance() or QApplication([])


def canvas(width, height, scale):
    image = QImage(round(width * scale), round(height * scale), QImage.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(scale)
    image.fill(Qt.transparent)
    return image


class SmoothEdges(unittest.TestCase):
    @unittest.skipUnless(APP.platformName() == 'windows', 'Windows native badge snapshot')
    def test_native_badge_snapshot_before_first_expose(self):
        owner = QWidget()
        owner.move(-8000, -8000)
        badge = StreamBadge(owner)
        badge.setAttribute(Qt.WA_NativeWindow)
        try:
            owner.show()
            self.assertTrue(badge.isVisible())
            self.assertFalse(badge.windowHandle().isExposed())
            image = badge.grab().toImage()
            self.assertFalse(image.isNull())
            self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
            self.assertGreater(image.pixelColor(image.width() // 2, image.height() // 2).alpha(), 0)
        finally:
            owner.close()

    def test_native_upload_is_deferred_and_reentrant_paints_are_coalesced(self):
        if APP.platformName() != 'windows':
            self.skipTest('Windows native alpha upload')
        theme.apply('light')
        try:
            for factory in (StreamBadge, VideoCorner, LoadingIndicator,
                            lambda owner: WallPaneBorder(owner, None)):
                with self.subTest(factory=factory):
                    owner = QWidget()
                    owner.move(-8000, -8000)
                    widget = factory(owner)
                    widget.setAttribute(Qt.WA_NativeWindow)
                    try:
                        with patch.object(widget, '_paint_layered') as upload:
                            owner.show()
                            widget.show()
                            QTest.qWait(30)
                            upload.reset_mock()
                            for _ in range(5):
                                widget.grab()
                            upload.assert_not_called()
                            # An upload may synchronously trigger another paint.
                            upload.side_effect = lambda: widget.grab()
                            APP.processEvents()
                            self.assertEqual(upload.call_count, 1)
                            APP.processEvents()
                            self.assertEqual(upload.call_count, 1)
                            upload.reset_mock()
                            widget.grab()
                            widget.hide()
                            APP.processEvents()
                            upload.assert_not_called()
                    finally:
                        owner.close()
        finally:
            theme.apply('dark')

    def test_static_native_corner_reuses_upload_until_theme_or_size_changes(self):
        if APP.platformName() != 'windows':
            self.skipTest('Windows native alpha upload')
        owner = QWidget()
        owner.move(-8000, -8000)
        corner = VideoCorner(owner)
        owner.show()
        corner.show()
        APP.processEvents()
        try:
            corner.grab()
            APP.processEvents()
            self.assertTrue(corner._alpha_uploaded)
            with patch.object(corner, '_render_badge', wraps=corner._render_badge) as render:
                for _ in range(20):
                    corner.grab()
                    APP.processEvents()
                render.assert_not_called()
                corner.setFixedSize(14, 14)
                corner.grab()
                APP.processEvents()
                self.assertEqual(render.call_count, 1)
                theme.apply('light')
                corner.grab()
                APP.processEvents()
                self.assertEqual(render.call_count, 2)
        finally:
            owner.close()
            theme.apply('dark')

    def test_fitted_corners_blend_the_aligned_backdrop_at_fractional_dpi(self):
        owner = QWidget()
        tile = QWidget(owner)
        tile.video = QWidget(tile)
        tile.video.setGeometry(QRect(23, 41, 320, 180))

        def backdrop(_tile, painter, exposed):
            painter.fillRect(exposed, QColor(exposed.x() % 255, exposed.y() % 255, 137))

        owner.paint_tile_backdrop = backdrop
        try:
            for right, bottom in ((False, False), (True, False), (False, True), (True, True)):
                corner = VideoCorner(tile, right=right, bottom=bottom)
                corner.align_to_video(tile.video.geometry(), fitted=True)
                expected = QColor(corner.x() % 255, corner.y() % 255, 137)
                for scale in (1, 1.25, 1.5, 1.75, 2):
                    with self.subTest(right=right, bottom=bottom, scale=scale):
                        image = canvas(corner.width(), corner.height(), scale)
                        with QPainter(image) as painter:
                            corner._render_badge(painter)
                        x_max, y_max = image.width() - 1, image.height() - 1
                        edge = corner._logical_video_rect()
                        x = math.floor(edge.right() * scale) - 1 if right else math.ceil(edge.left() * scale)
                        y = math.floor(edge.bottom() * scale) - 1 if bottom else math.ceil(edge.top() * scale)
                        self.assertEqual(image.pixelColor(x, y), expected)
                        self.assertEqual(image.pixelColor(x_max if right else 0, y_max if bottom else 0).alpha(), 0)
                        self.assertEqual(image.pixelColor(0 if right else x_max, 0 if bottom else y_max).alpha(), 0)
                        alphas = (image.pixelColor(x, y).alpha()
                                  for y in range(image.height()) for x in range(image.width()))
                        self.assertGreater(sum(0 < alpha < 255 for alpha in alphas), 3)
        finally:
            owner.deleteLater()

    def test_fitted_corners_cover_the_native_edge_after_a_wall_move(self):
        if APP.platformName() != 'windows':
            self.skipTest('Windows native video and corner bounds')
        import ctypes
        from ctypes import wintypes
        from types import SimpleNamespace
        from ddm.wall_widgets import WallGrid

        get_bounds = ctypes.windll.user32.GetWindowRect
        get_bounds.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))

        def bounds(widget):
            rect = wintypes.RECT()
            self.assertTrue(get_bounds(int(widget.winId()), ctypes.byref(rect)))
            return rect

        owner = QWidget(None, Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        owner.setAttribute(Qt.WA_ShowWithoutActivating)
        owner.setGeometry(-3000, -3000, 1850, 850)
        owner.settings = {'windowed_transparent_controls': True, 'windowed_auto_hide_controls': True}
        wall = WallGrid([{'room_id': '15', 'uname': 'Fixture', 'live': True}], '1x1', owner)
        wall.setGeometry(owner.rect())
        tile = wall.tiles[0]
        owner.players = {tile: SimpleNamespace(video_fits_16_9=True)}
        theme.apply('dark')
        try:
            owner.show()
            tile.set_video_active(True)
            APP.processEvents()
            images = {}
            for corner in tile.video_corners:
                transfer = corner._copy_layered_pixels

                def record(image, destination, widget=corner, copy=transfer):
                    images[widget] = image.copy()
                    copy(image, destination)

                corner._copy_layered_pixels = record
            for x in (13, 541, 1081):
                for width in (648, 649, 650, 651, 736, 737):
                    with self.subTest(x=x, width=width, scale=tile.devicePixelRatioF()):
                        tile.setGeometry(x, 19, width, 430)
                        images.clear()
                        wall.refresh_fitted_video_corners()
                        APP.processEvents()
                        video = bounds(tile.video)
                        for corner in tile.video_corners:
                            outside = bounds(corner)
                            x_pixel = video.right - 1 if corner.right else video.left
                            y_pixel = video.bottom - 1 if corner.bottom else video.top
                            point = QPoint(x_pixel - outside.left, y_pixel - outside.top)
                            image = images[corner]
                            self.assertTrue(image.rect().contains(point), 'Uncovered physical video pixel')
                            self.assertEqual(image.pixelColor(point).alpha(), 255)
                            guard = point + QPoint(1 if corner.right else -1, 0)
                            if image.rect().contains(guard):
                                self.assertEqual(image.pixelColor(guard).alpha(), 0)
        finally:
            owner.close()

    def test_corner_marker_has_an_empty_ring_and_fills_when_selected(self):
        marker = NavSelectionCheck()
        marker.setObjectName("NavCheck")
        marker.resize(28, 28)
        try:
            for mode in ('dark', 'light'):
                theme.apply(mode)
                marker.setChecked(False)
                empty = marker.grab().toImage()
                marker.setChecked(True)
                selected = marker.grab().toImage()
                scale = selected.devicePixelRatio()
                accent = theme.qcolor(theme.ACCENT)
                self.assertNotEqual(empty.pixelColor(round(14 * scale), round(14 * scale)), accent)
                rim = empty.pixelColor(round(14 * scale), round(4 * scale))
                self.assertGreater(rim.red(), 200)
                for x, y in ((14, 14), (14, 9), (14, 18), (9, 14), (18, 14)):
                    self.assertEqual(selected.pixelColor(round(x * scale), round(y * scale)), accent)
                marker.setDown(True)
                pressed = marker.grab().toImage()
                marker.setDown(False)
                self.assertNotEqual(pressed.pixelColor(round(5 * scale), round(14 * scale)), accent)
                for x, y in ((1, 14), (26, 14), (2, 2), (0, 0), (27, 27)):
                    self.assertEqual(selected.pixelColor(round(x * scale), round(y * scale)),
                                     empty.pixelColor(round(x * scale), round(y * scale)))
        finally:
            marker.deleteLater()
            theme.apply('dark')

    def test_loading_and_refresh_pills_have_smooth_caps_in_both_themes(self):
        try:
            for mode in ('dark', 'light'):
                theme.apply(mode)
                APP.setStyleSheet(theme.qss())
                for icon, text in ((True, 'Buffering'), (False, 'Refreshing')):
                    indicator = LoadingIndicator(text=text, icon=icon)
                    try:
                        indicator.ensurePolished()
                        indicator._sync_size()
                        self.assertTrue(indicator.mask().isEmpty())
                        for scale in (1, 1.25, 1.75, 2):
                            output = canvas(indicator.width(), indicator.height(), scale)
                            painter = QPainter(output)
                            indicator._render_badge(painter)
                            painter.end()
                            self.assertEqual(output.pixelColor(0, 0).alpha(), 0)
                            fringe = [output.pixelColor(x, y).alpha()
                                      for y in range(round(5 * scale))
                                      for x in range(round(indicator.height() / 2 * scale))]
                            self.assertTrue(any(0 < alpha < 205 for alpha in fringe), (mode, icon, scale))
                    finally:
                        indicator.stop()
                        indicator.deleteLater()
        finally:
            theme.apply('dark')
            APP.setStyleSheet(theme.qss())

    def test_windows_loading_pill_uses_per_pixel_upload_and_animation_updates(self):
        if APP.platformName() != 'windows':
            self.skipTest('Windows native alpha upload')
        parent = QWidget()
        parent.setGeometry(-8000, -8000, 500, 300)
        indicator = LoadingIndicator(parent)
        parent.show()
        try:
            indicator.start()
            QTest.qWait(120)
            indicator.grab()  # Native off-screen windows do not receive expose paints.
            APP.processEvents()
            self.assertTrue(indicator._alpha_uploaded)
            self.assertTrue(indicator.mask().isEmpty())
            self.assertTrue(indicator._movie.isValid())
            self.assertGreater(indicator._movie.currentFrameNumber(), 0)
            import ctypes
            with patch.object(ctypes.windll.user32, 'SetWindowLongW',
                              wraps=ctypes.windll.user32.SetWindowLongW) as set_style:
                for _ in range(3):
                    indicator.grab()
                    APP.processEvents()
                set_style.assert_not_called()
            indicator.stop()
            self.assertTrue(indicator.isHidden())
        finally:
            parent.close()


if __name__ == '__main__':
    unittest.main()
