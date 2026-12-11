"""Live-duration metadata delivery with isolated Qt windows and no live requests."""
import time
import unittest

import selfcheck_main_notices as fixtures


class LiveElapsedTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.MainNoticesTests.setUpClass.__func__)
    setUp = fixtures.MainNoticesTests.setUp
    window = fixtures.MainNoticesTests.window
    close_window = fixtures.MainNoticesTests.close_window

    def live_window(self):
        window = self.window([dict(room_id='7001', uname='Fixture', live=True)], offscreen=True)
        tile = window.wall.tiles[0]
        tile.set_controls_visible(True)
        return window, tile

    def status(self, window, *, live=True, start=0):
        window._on_status_updated({'7001': dict(live=live, title='Fixture', uname='Fixture',
            viewers='', face='', cover_url='', live_start_ts=start)})

    def test_badge_stays_above_the_bar_when_a_tile_moves_and_grows_tall(self):
        from unittest.mock import patch
        from PySide6.QtCore import QPoint
        from ddm.widget_support import TILE_BAR_HEIGHT

        window, tile = self.live_window()
        window.settings['windowed_transparent_controls'] = True
        self.status(window, start=int(time.time()) - 600)
        tile.setGeometry(10, 10, 360, 215)
        tile.set_controls_visible(True)
        self.assertFalse(tile.time_badge.isHidden())
        # Mirror the transient old HWND origin during a combined move/resize.
        old_origin = tile.bottom.mapToGlobal(QPoint())
        with patch.object(tile.bottom, 'mapToGlobal', return_value=old_origin):
            tile.setGeometry(420, 230, 360, 640)

        bar_top = tile.height() - TILE_BAR_HEIGHT - 1
        self.assertEqual(tile.bottom.tile_y(), bar_top)
        self.assertEqual(bar_top - tile.time_badge.geometry().bottom() - 1, 10)
        self.assertEqual(tile.video.geometry().right() - tile.time_badge.geometry().right(), 10)

    def test_late_start_time_starts_visible_clock_without_another_playing_event(self):
        window, tile = self.live_window()
        window._on_player_state(tile, 'playing')
        self.assertFalse(tile._elapsed_timer.isActive())
        start = int(time.time()) - 600
        self.status(window, start=start)
        self.assertEqual(tile.room['live_start_ts'], start)
        self.assertTrue(tile._elapsed_timer.isActive())
        self.assertFalse(tile.time_badge.isHidden())
        window.start_tile.assert_not_called()
        self.status(window)  # Partial follow-up data must not erase a valid clock.
        self.assertEqual(tile.room['live_start_ts'], start)
        self.assertTrue(tile._elapsed_timer.isActive())
        tile.set_controls_visible(False)
        self.assertTrue(tile.time_badge.isHidden())
        self.assertTrue(tile._elapsed_timer.isActive())

    def test_valid_start_time_does_not_wait_for_the_first_playing_callback(self):
        window, tile = self.live_window()
        self.assertFalse(tile._player_active)
        self.status(window, start=int(time.time()) - 600)
        self.assertTrue(tile._elapsed_timer.isActive())
        self.assertFalse(tile.time_badge.isHidden())

    def test_sidebar_start_time_is_reused_when_the_room_is_put_on_wall(self):
        window, tile = self.live_window()
        tile.set_room(None)
        start = int(time.time()) - 600
        self.status(window, start=start)
        item = window.sidebar._items[0]
        self.assertEqual(item.room.get('live_start_ts'), start)
        window.add_to_wall(dict(item.room))
        self.assertIs(window._tile_of('7001'), tile)
        self.assertEqual(tile.room['live_start_ts'], start)
        self.assertTrue(tile._elapsed_timer.isActive())
        tile.set_controls_visible(True)
        self.assertFalse(tile.time_badge.isHidden())

    def test_offline_clears_previous_session_time_from_tile_and_sidebar(self):
        window, tile = self.live_window()
        self.status(window, start=int(time.time()) - 600)
        self.status(window, live=False)
        self.assertFalse(tile._elapsed_timer.isActive())
        self.assertEqual(tile.offline_room_status.text(), '已下播')
        self.assertFalse(tile.offline_room_actions.isHidden())
        self.assertFalse(tile.room.get('live_start_ts'))
        self.assertFalse(window.sidebar._items[0].room.get('live_start_ts'))
        self.assertNotIn('last_live_end_ts', tile.room)
        self.assertNotIn('last_live_ends', window.current_state())
        self.assertTrue(tile.time_badge.isHidden())
        self.status(window)
        self.assertFalse(tile._elapsed_timer.isActive())
        self.assertFalse(tile.room.get('live_start_ts'))
        self.status(window, start=int(time.time()) - 30)
        self.assertTrue(tile._elapsed_timer.isActive())

    def test_missing_start_time_keeps_the_badge_hidden(self):
        window, tile = self.live_window()
        self.status(window)
        self.assertFalse(tile._elapsed_timer.isActive())
        self.assertTrue(tile.time_badge.isHidden())

    def test_existing_end_time_metadata_is_ignored_on_startup(self):
        from ddm import config
        rooms, wall = config.build_rooms({'rooms': ['7001'], 'wall': [{'room_id': '7001'}],
                                          'last_live_ends': {'7001': 1_700_000_000}})
        self.assertNotIn('last_live_end_ts', rooms[0])
        self.assertNotIn('last_live_end_ts', wall[0])
        window = self.window(wall, offscreen=True)
        self.status(window, live=False)
        tile = window.wall.tiles[0]
        self.assertEqual(tile.offline_room_status.text(), '未开播')
        self.assertFalse(tile.offline_room_actions.isHidden())
        self.assertNotIn('last_live_ends', window.current_state())


if __name__ == '__main__':
    unittest.main(verbosity=2)
