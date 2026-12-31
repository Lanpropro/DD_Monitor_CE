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
        tile.resize(620, 340)
        tile.set_controls_visible(True)
        return window, tile

    def status(self, window, *, live=True, start=0):
        window._on_status_updated({'7001': dict(live=live, title='Fixture', uname='Fixture',
            viewers='', face='', cover_url='', live_start_ts=start)})

    def test_follow_activity_survives_offline_without_reusing_elapsed_time(self):
        from ddm.follow_activity import FollowActivity
        window, _ = self.live_window()
        room = window.sidebar.items()[0].room
        self.status(window, live=False)
        self.assertEqual(window.sidebar.follow_activity.recent(room, 7), 'unknown')
        self.status(window, live=True, start=int(time.time()) - 600)
        self.status(window, live=False)
        self.assertNotIn('live_start_ts', room)
        state = window.current_state()['follow_activity']
        self.assertEqual(FollowActivity(state).recent(room, 7), 'recent')

    def test_failed_refresh_cannot_select_stale_offline_and_imported_live_is_remembered(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        window, _ = self.live_window()
        sidebar = window.sidebar
        self.status(window, live=False)
        info = dict(live=False, title='Fixture', viewers='', last_live_ts=int(time.time()) - 100 * 86400)
        window._on_status_updated({'7001': info})
        sidebar.set_select_mode(True)
        sidebar.range_button.click()
        drawer = sidebar.range_drawer
        drawer.checks['activity']['quiet'].click()
        self.assertEqual(drawer.chosen_ids(), {'7001'})
        poller = SimpleNamespace(room_ids=['7001'], missing_room_ids={'7001'})
        with patch.object(window, '_poller', poller):
            window.room_status.status_ready(poller)
        self.assertFalse(drawer.chosen_ids())
        self.assertEqual(drawer.entries['7001']['status'], 'unknown')
        window._on_status_updated({'7001': info})
        self.assertEqual(drawer.chosen_ids(), {'7001'})
        sidebar.set_select_mode(False)
        live = dict(room_id='7002', uname='Imported', live=True, live_known=True)
        sidebar.add_room(live)
        window._finish_follow_import([live], [live], folder_id='', pending_count=0)
        window._on_status_updated({'7002': dict(live=False, title='Fixture')})
        self.assertEqual(sidebar.follow_activity.recent(dict(live, live=False), 7), 'recent')

    def assert_time_beside_title(self, tile):
        self.assertFalse(tile.title_badge.isHidden())
        self.assertFalse(tile.time_badge.isHidden())
        self.assertEqual(tile.time_badge.y(), tile.title_badge.y())
        previous = tile.time_badge
        if not tile.stream_badge.isHidden():
            self.assertEqual(tile.stream_badge.x(), previous.geometry().right() + 1)
            previous = tile.stream_badge
        self.assertEqual(tile.title_badge.x(), previous.geometry().right() + 1)
        origin = tile.info_rail.pos()
        self.assertLess(tile.title_badge.geometry().translated(origin).right(), tile.controls.layout_rect.left())
        elapsed = tile.time_badge.geometry().translated(origin)
        self.assertLess(elapsed.right(), tile.controls.layout_rect.left())
        self.assertTrue(tile.video.geometry().contains(elapsed))

    def test_clock_leads_title_when_a_tile_moves_and_grows_tall(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        window, tile = self.live_window()
        window.settings['windowed_transparent_controls'] = True
        window.players[tile] = SimpleNamespace(video_fits_16_9=True)
        self.addCleanup(window.players.pop, tile, None)
        tile.set_video_active(True)
        start = int(time.time()) - 600
        self.status(window, start=start)
        tile.setGeometry(10, 10, 620, 340)
        tile.set_controls_visible(True)
        self.assert_time_beside_title(tile)

        tile.setGeometry(420, 230, 620, 640)
        self.assert_time_beside_title(tile)
        tile.set_uname_title('Fixture', 'The new stream title')
        self.assert_time_beside_title(tile)
        with patch('ddm.tile_state.time.time', return_value=start + 100 * 3600):
            tile._refresh_elapsed()
        self.assertEqual(tile.time_badge.text, '100:00:00')
        self.assert_time_beside_title(tile)

    def test_long_title_shortens_and_timer_leaves_room_for_controls(self):
        window, tile = self.live_window()
        self.status(window, start=int(time.time()) - 600)
        tile.set_uname_title('Fixture', '直播间标题' * 40)
        tile.resize(850, 440)
        tile.set_controls_visible(True)
        self.assert_time_beside_title(tile)
        wide_title = tile.title_badge.width()
        fixed_width = (tile.width() - tile.controls.layout_rect.left() + 8
                       + tile.title_badge.x())

        tile.resize(fixed_width + 120 + 6 + tile.time_badge.width(), 440)
        self.assert_time_beside_title(tile)
        self.assertLess(tile.title_badge.width(), wide_title)

        tile.resize(365, 440)
        self.assertFalse(tile.title_badge.isHidden())
        self.assertFalse(tile.time_badge.isHidden())
        self.assertGreater(tile.title_badge.y(), tile.time_badge.geometry().bottom())
        self.assertTrue(tile._elapsed_timer.isActive())
        tile.resize(850, 440)
        self.assert_time_beside_title(tile)
        tile.quality_button.setText('Quality' * 9)
        tile._layout_controls()
        for badge in (tile.title_badge, tile.time_badge):
            if not badge.isHidden() and badge.y() == tile.controls.layout_rect.y():
                self.assertLess(badge.geometry().right(), tile.controls.layout_rect.left())

    def test_time_badge_shares_the_top_overlay_material(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage, QPainter
        from ddm import theme

        window, tile = self.live_window()
        self.status(window, start=int(time.time()) - 600)
        tile.resize(620, 340)
        badge = tile.time_badge
        for transparent, alpha in ((True, theme.VIDEO_CONTROL_BACKING[3]), (False, 255)):
            window.settings['windowed_transparent_controls'] = transparent
            tile._layout_areas()
            self.assert_time_beside_title(tile)
            self.assertEqual(badge.property('transparentPlaybackBadge'), transparent)
            image = QImage(badge.size(), QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            with QPainter(image) as painter:
                badge._render_badge(painter)
            self.assertEqual(image.pixelColor(6, badge.height() // 2).alpha(), alpha)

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

    def test_elapsed_badge_follows_hover_without_stopping_the_clock(self):
        window, tile = self.live_window()
        tile.set_controls_visible(False)
        self.status(window, start=int(time.time()) - 600)
        self.assertTrue(tile.time_badge.text)
        self.assertTrue(tile.time_badge.isHidden())
        tile.set_controls_visible(True)
        self.assert_time_beside_title(tile)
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
        tile.resize(620, 340)
        tile.set_controls_visible(True)
        self.assertFalse(tile.time_badge.isHidden())

    def test_lock_close_tracks_this_lock_only_and_keeps_replacement(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        window, tile = self.live_window()
        self.status(window, live=False)
        status = window.room_status
        lock = dict(is_locked=True, lock_till=int(time.time()) + 300)
        status._interruption_result('7001', lock, 'ROOM_LOCK')
        self.assertTrue(tile.lock_banner.isVisible())
        QTest.mouseClick(tile.lock_banner.close_button, Qt.LeftButton)
        self.assertTrue(tile.lock_banner.isHidden())
        self.assertTrue(tile.replace_room_button.isVisible())
        self.status(window, live=False)
        status._interruption_result('7001', {}, 'ROOM_LOCK')
        status._interruption_result('7001', dict(lock), 'ROOM_LOCK')
        self.assertTrue(tile.lock_banner.isHidden())
        lock['lock_till'] += 60
        status._interruption_result('7001', lock, 'ROOM_LOCK')
        self.assertTrue(tile.lock_banner.isVisible())
        tile.lock_banner.close_button.click()
        self.status(window, live=True)
        self.status(window, live=False)
        status._interruption_result('7001', lock, 'ROOM_LOCK')
        self.assertTrue(tile.lock_banner.isVisible())
        self.status(window, live=True)
        self.assertTrue(tile.lock_banner.isHidden())
        self.assertNotIn('封禁', tile._status_text)

    def test_lock_does_not_return_after_playback_and_late_result(self):
        window, tile = self.live_window()
        self.status(window, live=False)
        status = window.room_status
        lock = dict(is_locked=True, lock_till=int(time.time()) + 300)
        status._interruption_result('7001', lock, 'ROOM_LOCK')
        self.assertTrue(tile.lock_banner.isVisible())
        tile.room['live'] = True
        window._on_player_state(tile, 'playing')
        self.assertTrue(tile.lock_banner.isHidden())
        self.assertFalse(status.interruption_text('7001'))
        status._interruption_result('7001', lock, 'ROOM_LOCK')
        self.assertFalse(status.interruption_text('7001'))
        self.status(window, live=False)
        self.assertTrue(tile.lock_banner.isHidden())

    def test_hot_swap_keeps_lock_on_offline_tile_only(self):
        from unittest.mock import Mock, patch
        window, tile = self.live_window()
        self.status(window, live=False)
        other = window.wall.tiles[1]
        other.set_room(dict(room_id='7002', uname='Other', live=True))
        other.set_video_active(True)
        status = window.room_status
        lock = dict(is_locked=True, lock_till=int(time.time()) + 300)
        status._interruption_result('7001', lock, 'ROOM_LOCK')
        with patch.dict(window.players, {other: Mock(video_fits_16_9=False)}):
            self.assertTrue(window._hot_swap(tile, other))
            self.assertIs(window.wall.tiles[0], other)
            self.assertTrue(other._player_active)
            self.assertFalse(other.offline_room_actions.isVisible())
            self.assertIs(window.wall.tiles[1], tile)
            self.assertTrue(tile.lock_banner.isVisible())
            status._interruption_result('7001', dict(is_locked=False), 'ROOM_LOCK')
            self.assertTrue(tile.lock_banner.isHidden())

    def test_lock_stays_with_offline_room_when_tiles_swap(self):
        window, tile = self.live_window()
        self.status(window, live=False)
        other = window.wall.tiles[1]
        other.set_room(dict(room_id='7002', uname='Other', live=False))
        lock = dict(is_locked=True, lock_till=int(time.time()) + 300)
        status = window.room_status
        status._interruption_result('7001', lock, 'ROOM_LOCK')
        window.start_tile.side_effect = lambda t: window.stream_playback.start_tile(t, resolver_type=None)
        window._on_grid_tile_swap(tile, other)
        self.assertEqual(tile.room['room_id'], '7002')
        self.assertEqual(other.room['room_id'], '7001')
        self.assertTrue(tile.lock_banner.isHidden())
        self.assertIn('临时封禁', other._status_text)
        other.lock_banner.close_button.click()
        window._on_grid_tile_swap(other, tile)
        self.status(window, live=False)
        self.assertTrue(tile.lock_banner.isHidden())
        self.assertTrue(other.lock_banner.isHidden())
        tile.set_room(dict(room_id='7003', uname='New', live=True))
        status._interruption_result('7001', lock, 'ROOM_LOCK')
        self.assertTrue(tile.lock_banner.isHidden())
        self.assertEqual(tile._status_text, '')

    def test_lock_banner_enters_once_above_replace_and_resets(self):
        from unittest.mock import patch
        window, tile = self.live_window()
        self.status(window, live=False)
        with patch('ddm.motion.enabled', return_value=True):
            tile.set_status('直播间临时封禁\n至 12-30 20:00')
        banner = tile.lock_banner
        actions = tile.offline_room_actions
        start = actions.y()
        banner.animation.setCurrentTime(banner.animation.duration())
        self.assertGreater(actions.y(), start)
        self.assertFalse(banner.isHidden())
        self.assertTrue(tile.offline_room_status.isHidden())
        self.assertGreater(tile.replace_room_button.y(), banner.geometry().bottom())
        self.assertLessEqual(abs(tile.replace_room_button.geometry().center().x() - banner.geometry().center().x()), 1)
        end = actions.pos()
        tile._layout_cover()
        self.assertEqual(actions.pos(), end)
        tile.set_status('未开播')
        self.assertTrue(banner.isHidden())
        self.assertFalse(tile.offline_room_status.isHidden())
        with patch('ddm.motion.enabled', return_value=False):
            tile.set_status('直播间已锁定')
        self.assertGreaterEqual(actions.y(), 0)
        tile.set_video_active(True)
        self.assertTrue(actions.isHidden())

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
