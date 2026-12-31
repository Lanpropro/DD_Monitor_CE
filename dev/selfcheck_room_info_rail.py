"""Room rail and host routing with isolated rooms, no credentials or live traffic."""
import os
from pathlib import Path
import time
import unittest
from unittest.mock import patch

import selfcheck_main_notices as fixtures
from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest


class RailTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.MainNoticesTests.setUpClass.__func__)
    window = fixtures.MainNoticesTests.window
    close_window = fixtures.MainNoticesTests.close_window

    def setUp(self):
        fixtures.MainNoticesTests.setUp(self)
        self.room = dict(room_id='135', uid=5001, uname='小月亮', title='晚间电台 · 一起听雨',
                         live=True, live_start_ts=int(time.time()) - 16750, online='895')
        self.host = self.window([self.room], offscreen=True)
        self.info = self.host.room_info
        self.tile = tile = self.host.wall.tiles[0]
        self.rail = tile.info_rail
        self.medals = {
            '135': dict(name='月亮', id=1, uid=5001, level=25, lighted=True, color=0x257392,
                        current=98, next=120, today=24, limit=100),
            '250': dict(name='星空', id=2, uid=5010, level=12, lighted=False, color=0x8F52B7),
        }
        for method in ('ensure', 'detail', 'close_detail', 'wear', 'like'):
            self.stack.enter_context(patch.object(self.info.medals, method))
        self.stack.enter_context(patch.object(self.info.medals, 'lookup',
                                              side_effect=lambda rid, uid=0: self.medals.get(str(rid), {})))
        self.stack.enter_context(patch('ddm.bili_interaction.audience_popup.start_worker'))
        tile.set_room(self.room)
        tile.set_watched('895')
        self.show_rail(780)

    def show_rail(self, width):
        # Settle the wall's queued positioning before simulating a stationary hover.
        self.app.processEvents()
        self.tile.resize(width, 280)
        self.tile.set_controls_visible(True)
        self.tile._control_hover_timer.stop()
        self.assertTrue(self.tile._overlay_visible)
        self.assertEqual(self.tile.width(), max(self.tile.minimumWidth(), width))

    def preview(self, widget, name):
        if dest := os.getenv('DDM_RAIL_PREVIEW'):
            Path(dest).mkdir(exist_ok=True, parents=True)
            self.assertTrue(widget.grab().save(str(Path(dest) / (name + '.png'))))

    def test_order_narrow_rows_and_collapse(self):
        rail = self.rail
        ordered = rail.clock, rail.status, rail.title, rail.medal
        for widget in ordered:
            self.assertTrue(widget.isVisible(), (widget, self.tile.geometry(), self.tile.controls.layout_rect))
            self.assertLess(widget.geometry().right(), self.tile.controls.layout_rect.x())
        for before, after in zip(ordered, ordered[1:]):
            self.assertEqual(before.y(), after.y())
            self.assertEqual(before.geometry().right() + 1, after.x())
        # A parent snapshot includes the half-pixel offset of the first
        # section at 125% and 175%. Individual HWND snapshots do not.
        image = self.tile.grab().toImage()
        scale = image.devicePixelRatio()
        for part in (rail.status, rail.title):
            x = int(part.x() * scale)
            y = round((part.y() + 3) * scale)
            for dx in (-1, 0, 1):
                self.assertEqual(image.pixelColor(x + dx, y), image.pixelColor(x - 3, y))
        self.preview(self.tile, 'wide')
        self.show_rail(390)
        self.assertGreater(rail.title.y(), rail.clock.geometry().bottom())
        self.assertEqual(rail.title.y(), rail.medal.y())
        self.assertLessEqual(rail.medal.geometry().right(), self.tile.video.geometry().right())
        self.preview(self.tile, 'narrow')
        QTest.mouseClick(rail.title, Qt.LeftButton)
        self.assertFalse(rail.collapsed)
        QTest.mouseClick(rail.clock, Qt.LeftButton)
        self.assertEqual(rail.status.width(), 24)
        self.assertTrue(rail.status.isVisible() and rail.status.dot_only)
        self.assertTrue(all(w.isHidden() for w in (rail.clock, rail.medal, rail.title)))
        self.preview(self.tile, 'dot')
        QTest.mouseClick(rail.status, Qt.LeftButton)
        self.assertTrue(rail.clock.isVisible())
        self.assertFalse(rail.collapsed)
        self.tile.set_controls_visible(False)
        self.assertTrue(all(w.isHidden() for w in rail.sections))

    def test_timer_never_resizes_an_unchanged_clock_or_collapsed_dot(self):
        rail = self.rail
        sizes = []

        class Changes(QObject):
            def eventFilter(self, widget, event):
                if event.type() == QEvent.Resize:
                    sizes.append((type(widget).__name__, widget.width()))
                return False

        changes = Changes()
        rail.clock.set_text('1:00:02')
        rail.clock.installEventFilter(changes)
        rail.status.installEventFilter(changes)
        rail.clock.set_text('1:00:03')
        with self.subTest('clock'):
            self.assertEqual(sizes, [])
        QTest.mouseClick(rail.clock, Qt.LeftButton)
        sizes.clear()
        for _ in range(3):
            self.tile._refresh_elapsed()
            self.tile.presentation_control.layout_status_badges()
        self.assertEqual(sizes, [])
        self.assertEqual(rail.status.width(), 24)
        QTest.mouseClick(rail.status, Qt.LeftButton)
        self.assertTrue(rail.clock.isVisible())

    def test_digit_changes_keep_neighbouring_sections_and_icons_still(self):
        from ddm.ui.optical_text import ink_offset

        rail = self.rail
        samples = []
        for clock, viewers in (('1:11:11', '111'), ('8:08:08', '888')):
            rail.clock.set_text(clock)
            self.tile.set_watched(viewers)
            self.tile.presentation_control.layout_status_badges()
            self.assertTrue(rail.clock.isVisible() and rail.status.isVisible())
            samples.append(([part.geometry() for part in rail.sections],
                            rail.status.viewers_rect,
                            rail.clock.grab(QRect(0, 0, 19, rail.clock.height())).toImage(),
                            rail.status.grab(QRect(0, 0, 17, rail.status.height())).toImage()))
            if len(samples) == 1:
                misses = ink_offset.cache_info().misses
            else:
                self.assertEqual(ink_offset.cache_info().misses, misses)
        self.assertEqual(samples[0], samples[1])

    def test_toggle_only_uploads_complete_frames_to_one_native_window(self):
        if self.app.platformName() != 'windows':
            self.skipTest('Windows layered windows')
        rail = self.rail
        hwnd = rail.internalWinId()
        self.assertTrue(hwnd)
        frames = []
        copy = rail._copy_layered_pixels

        def capture(image, dest):
            frames.append(image.copy())
            copy(image, dest)

        for viewers in ('895', ''):
            rail.status.set_state(True, viewers)
            self.tile.presentation_control.layout_status_badges()
            QTest.qWait(30)
            self.assertEqual(rail.status.isVisible(), bool(viewers))
            bounds = rail.geometry()
            for button in (rail.clock, rail.status):
                frames.clear()
                rail._alpha_uploaded = False
                with patch.object(rail, '_copy_layered_pixels', side_effect=capture):
                    QTest.mouseClick(button, Qt.LeftButton)
                    self.assertTrue(rail._alpha_uploaded)
                    QTest.qWait(30)
                self.assertEqual(rail.internalWinId(), hwnd)
                self.assertFalse(any(part.internalWinId() for part in rail.sections))
                self.assertEqual(rail.geometry(), bounds)
                folded = button is rail.clock
                self.assertEqual(rail.status.dot_only, folded)
                self.assertTrue(frames)
                for image in frames:
                    scale = image.devicePixelRatio()
                    y = round((rail.clock.y() + 12) * scale)
                    dot = image.pixelColor(round((rail.clock.x() + 12) * scale), y)
                    self.assertGreater(dot.red(), dot.green() + 40)
                    # Neither a stale dot in the viewer slot nor an orphaned
                    # title can appear between the two complete states.
                    for part in (rail.clock, rail.status, rail.title, rail.medal):
                        if part is rail.status and not viewers:
                            continue
                        x = round((part.x() + part.width() // 2) * scale)
                        row = round((part.y() + 3) * scale)
                        if folded and part is rail.status:
                            continue
                        self.assertEqual(image.pixelColor(x, row).alpha() > 0, not folded)

    def test_translucent_joins_match_at_fractional_dpi(self):
        from ddm import theme

        rail = self.rail
        self.host.settings['windowed_transparent_controls'] = True
        self.tile._layout_areas()
        for viewers in ('631', '1099', '3.4万'):
            self.tile.set_watched(viewers)
            self.tile.set_uname_title('花礼', '晚间电台 ' + viewers)
            for scale in (1.25, 1.5, 1.75):
                for part in (rail.clock, rail.status, rail.title, rail.medal):
                    self.assertTrue(part.isVisible())
                    if not part.ends[1]:
                        self.assertTrue((part.width() * scale).is_integer(), (part, scale, part.width()))
                    image = QImage(round(part.width() * scale), round(part.height() * scale),
                                   QImage.Format_ARGB32_Premultiplied)
                    image.setDevicePixelRatio(scale)
                    image.fill(Qt.transparent)
                    with QPainter(image) as painter:
                        part._render_badge(painter)
                    for end, x in zip(part.ends, (0, image.width() - 1)):
                        if not end:
                            self.assertEqual(image.pixelColor(x, image.height() // 2).alpha(),
                                             theme.VIDEO_CONTROL_BACKING[-1], (part, scale, x))

    def test_resizing_never_covers_controls_or_other_rows(self):
        rail = self.rail
        for width in (920, 460, 420, 390, 320, 290, 256, 235, 220, 200, 180):
            self.show_rail(width)
            visible = [w for w in rail.sections if w.isVisible()]
            if width == 200:
                self.assertEqual(visible, [rail.status])
                self.assertTrue(rail.status.dot_only)
            for i, widget in enumerate(visible):
                self.assertTrue(self.tile.video.geometry().contains(widget.geometry()))
                self.assertFalse(widget.geometry().intersects(self.tile.controls.layout_rect))
                for other in visible[i + 1:]:
                    self.assertFalse(widget.geometry().intersects(other.geometry()))
            if rail.status.isVisible() and rail.status.dot_only:
                QTest.mouseClick(rail.status, Qt.LeftButton)
                self.assertTrue(rail.clock.isVisible())
                self.assertFalse(rail.clock.geometry().intersects(self.tile.controls.layout_rect))
                self.tile.set_controls_visible(False)

    def test_fullscreen_hover_keeps_all_rail_targets_visible(self):
        cursor = self.host._fullscreen_cursor
        with patch.object(self.host, '_fullscreen_tile', self.tile), \
                patch.object(self.host, 'isActiveWindow', return_value=True), \
                patch('ddm.fullscreen_cursor.QCursor.pos') as position:
            for widget in self.rail.sections:
                self.assertTrue(widget.isVisible())
                cursor._position = position.return_value = widget.mapToGlobal(widget.rect().center())
                cursor._last_move = 0
                cursor.update_cursor()
                self.assertFalse(cursor.hidden)
                self.assertGreater(cursor._last_move, 0)
                self.assertTrue(widget.isVisible())

    def test_font_change_refits_visible_clock_without_waiting_for_a_tick(self):
        from ddm import theme
        from ddm.playback_badges import _badge_font
        from PySide6.QtGui import QFontMetrics

        original = theme.FONT_CONTROL
        try:
            self.rail.clock.set_text('4:57:16')
            for size in (11, 20, 13):
                theme.configure_appearance({'appearance_font_size': size})
                theme.apply(theme.mode())
                clock = self.rail.clock
                required = QFontMetrics(_badge_font()).horizontalAdvance(clock.text) + 30
                self.assertEqual(clock.width(), (required + 3) // 4 * 4)
                self.assertEqual(clock.geometry().right() + 1, self.rail.status.x())
        finally:
            theme.configure_appearance({'appearance_font_size': original})
            theme.apply(theme.mode())

    def test_fleet_icon_is_inside_the_medal_hit_target(self):
        rail = self.rail
        original = rail.medal.width()
        self.medals['135']['guard'] = 3
        self.info.medals.changed.emit()
        self.assertEqual(rail.medal.width(), original + 19)
        QTest.mouseClick(rail.medal, Qt.LeftButton, pos=QRect(4, 4, 16, 16).center())
        self.assertTrue(self.info.panel.isVisible())
        self.assertEqual(rail.medal.width(), self.info.panel.chip.width() + 12)
        self.assertIn('舰长', self.info.panel.chip.accessibleName())
        self.info.medals.wear.assert_not_called()

    def test_open_toggle_and_switch_room(self):
        rail = self.rail
        for shown in (True, False, True):
            QTest.mouseClick(rail.status, Qt.LeftButton, pos=rail.status.viewers_rect.center())
            self.assertEqual(self.info.audience.isVisible(), shown)
        self.assertEqual(self.info.audience._room_id, '135')
        self.assertTrue(self.info.audience.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        QTest.mouseClick(rail.medal, Qt.LeftButton)
        self.assertFalse(self.info.audience.isVisible())
        self.assertEqual(self.info.panel.room_id, '135')
        self.assertTrue(self.info.panel.isVisible())
        self.preview(self.info.panel, 'medal')
        self.tile.set_room(dict(self.room, room_id='250', uid=5010))
        self.assertEqual(self.info.panel.room_id, '250')
        self.assertEqual(rail.medal.medal['id'], 2)
        self.info.medals.wear.assert_not_called()
        self.info.medals.like.assert_not_called()
        self.show_rail(730)
        QTest.mouseClick(rail.medal, Qt.LeftButton)
        self.assertFalse(self.info.panel.isVisible())
        QTest.mouseClick(rail.status, Qt.LeftButton, pos=rail.status.viewers_rect.center())
        self.assertTrue(self.info.audience.isVisible())
        self.tile.set_room(None)
        self.assertFalse(self.info.audience.isVisible())
        self.assertFalse(rail.medal.medal)

    def test_only_manual_follow_refresh_forces_a_medal_read(self):
        with patch('ddm.bili.SESSION_DATA', 'fixture'), patch.object(self.host, 'load_room_avatars'):
            self.info.load_medals()
            self.info.medals.ensure.assert_called_once_with(refresh=False)
            self.info.medals.ensure.reset_mock()
            self.host.refresh_follow()
            self.info.medals.ensure.assert_called_once_with(refresh=True)
        self.info.medals.ensure.reset_mock()
        with patch('ddm.bili.SESSION_DATA', ''):
            self.info.load_medals()
            self.info.medals.ensure.assert_not_called()

    def test_no_medal_and_non_bili(self):
        self.medals.clear()
        self.info.medals.changed.emit()
        self.assertTrue(self.rail.medal.isHidden())
        self.tile.set_room(dict(room_id='test:999', uname='测试', title='测试标题', live=True))
        self.show_rail(660)
        self.assertTrue(self.rail.status.viewers_rect.isEmpty())
        self.assertTrue(self.rail.title.isVisible(), (self.tile.room, self.tile.video.geometry()))
        self.assertTrue(self.rail.medal.isHidden())
        self.tile.set_live(False, '')
        self.assertFalse(self.rail.clock.isVisible())
        self.assertTrue(self.rail.status.viewers_rect.isEmpty())


if __name__ == '__main__':
    unittest.main()
