"""Offline protocol and native playback regressions for Bilibili viewing reports."""

import json
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QObject

from ddm import bili_viewing_playback as playback
from ddm.bili_intimacy import IntimacyProgress, IntimacyWatchTask
from ddm.bili_viewing import TRACE, ViewingClient, ViewingError


COOKIES = {'SESSDATA': 'fixture', 'bili_jct': 'csrf-fixture'}
ROOM = {'parent_area_id': 9, 'area_id': 15, 'room_id': 101, 'uid': 34, 'live_status': 1}
REPLY = {'timestamp': 101, 'secret_key': 'secret', 'secret_rule': [2, 0], 'heartbeat_interval': 30}


class ViewingReportTests(unittest.TestCase):
    def setUp(self):
        self.stop = Event()
        self.client = ViewingClient('101', COOKIES, self.stop)
        self.addCleanup(self.client.http.close)

    def test_heartbeat_uses_room_device_and_server_state(self):
        self.client.http.cookies.set('LIVE_BUVID', 'device')
        next_reply = dict(REPLY, timestamp=102, heartbeat_interval=60)
        with patch.object(self.client, 'request', side_effect=[ROOM, {}, REPLY, next_reply]) as request:
            entered = self.client.enter()
            with patch('ddm.bili_viewing.bili._wbi_key', return_value='key_' * 16):
                continued = self.client.heartbeat(1, entered)
        enter, heartbeat = request.call_args_list[-2:]
        self.assertEqual(enter.args, ('POST', f'{TRACE}/E'))
        self.assertEqual(heartbeat.args, ('POST', f'{TRACE}/X'))
        enter_data, heartbeat_params = enter.kwargs['data'], heartbeat.kwargs['params']
        self.assertEqual(enter_data['device'], heartbeat_params['device'])
        self.assertEqual(json.loads(enter_data['id']), [9, 15, 0, 101])
        self.assertEqual(json.loads(heartbeat_params['id']), [9, 15, 1, 101])
        self.assertEqual((heartbeat_params['ets'], heartbeat_params['time']), (101, 30))
        self.assertIn('w_rid', heartbeat_params)
        self.assertEqual(continued, (102, 'secret', (2, 0), 60))

    def test_stop_offline_and_redirect_prevent_viewing_requests(self):
        self.stop.set()
        with patch.object(self.client.http, 'request') as request:
            with self.assertRaises(ViewingError):
                self.client.enter()
            request.assert_not_called()
        self.stop.clear()
        with patch.object(self.client, 'request', return_value=dict(ROOM, live_status=0)) as request:
            with self.assertRaises(ViewingError):
                self.client.enter()
            request.assert_called_once()
        with patch.object(self.client.http, 'request', return_value=Mock(status_code=302)) as request:
            with self.assertRaisesRegex(ViewingError, 'HTTP 302'):
                self.client.request('POST', f'{TRACE}/E')
            self.assertIs(request.call_args.kwargs['allow_redirects'], False)

    def test_viewing_respects_retry_after_and_explicit_login_rejection(self):
        limits = playback.bili_request_policy
        reply = Mock(status_code=429, headers={'Retry-After': '120'})
        with patch.object(limits, 'policy', limits.RequestPolicy()), \
                patch.object(self.client.http, 'request', return_value=reply) as send:
            for _ in range(2):
                with self.assertRaises(limits.RequestPaused) as caught:
                    self.client.request('POST', TRACE)
                self.assertGreater(caught.exception.remaining, 100)
            send.assert_called_once()
        with patch.object(self.client.http, 'request', return_value=Mock(
                status_code=200, json=lambda: {'code': -101})):
            with self.assertRaises(playback.ViewingLoginRequired):
                self.client.request('POST', TRACE)

    def test_report_loop_updates_delay_and_does_not_retry_errors(self):
        clock = Mock(stopped=self.stop, reports=0)
        clock.wait.side_effect = [False, True]
        with patch.object(playback, 'ViewingClient') as factory:
            client = factory.return_value
            client.enter.return_value = (101, 'secret', (2,), 30)
            client.heartbeat.return_value = (102, 'next', (3,), 60)
            playback.report_session('101', COOKIES, clock)
            self.assertEqual([call.args for call in clock.wait.call_args_list], [(30,), (60,)])
            client.heartbeat.assert_called_once_with(1, client.enter.return_value)
            self.assertEqual(clock.reports, 2)
            client.http.close.assert_called_once()
            client.reset_mock()
            client.enter.side_effect = ViewingError('B站状态码 -101')
            with self.assertLogs(playback.__name__, 'INFO') as messages:
                playback.report_session('101', COOKIES, clock)
            self.assertIn('-101', messages.output[0])
            client.heartbeat.assert_not_called()

    def test_clock_waits_for_playback_or_stops(self):
        clock = playback.PlaybackClock()
        clock.advance(8)

        def advance_in_steps(ready):
            clock.advance(59)
            self.assertFalse(ready())
            clock.advance(1)
            self.assertTrue(ready())

        with patch.object(clock.changed, 'wait_for', side_effect=advance_in_steps):
            self.assertFalse(clock.wait(60))
        clock.stop()
        self.assertTrue(clock.wait(60))


class ViewingPlaybackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.host = QObject()
        self.host.players = {}
        self.host.wall = SimpleNamespace(tiles=[], main_index=lambda: None)
        self.host._fullscreen_tile = None
        self.host.picture_in_picture = SimpleNamespace(moves_main_wall=False)
        self.host._is_bili_tile = lambda tile: tile.room['room_id'].isdigit()
        self.host.settings = {}
        self.tasks = {rid: self.watch(0) for rid in ('101', '102', '103')}
        self.enterContext(patch.object(playback, 'SETTLE_SECONDS', 0, create=True))
        self.host.bili_intimacy = SimpleNamespace(day=lambda: 1, watch_tasks=lambda *args: self.tasks,
                                                   login_required=False, sync_account=lambda cookies: None)
        self.viewing = playback.BiliViewingPlayback(self.host)
        self.addCleanup(self.viewing.configure, False)
        self.thread = self.enterContext(patch.object(playback, 'Thread'))
        self.thread.return_value.is_alive.return_value = False
        self.cookies = self.enterContext(patch.object(playback.bili, '_cookies', return_value=COOKIES))

    @staticmethod
    def watch(current):
        return IntimacyProgress(True, watch=IntimacyWatchTask(False, current, 10))

    def test_all_requires_lit_medal_and_valid_unfinished_platform_task(self):
        self.tile()
        self.viewing.configure(True, 'all')
        for rejected in (None, IntimacyProgress(False, watch=self.watch(2).watch),
                         IntimacyProgress(True), self.watch(None), self.watch(10),
                         IntimacyProgress(True, watch=IntimacyWatchTask(True, 1, 10))):
            self.tasks['101'] = rejected
            self.viewing.tick()
            self.thread.assert_not_called()
        self.viewing.configure(True, 'main')
        self.assertIn('101', self.viewing.sessions)

    def test_priority_and_frequent_ties_do_not_preempt_active_or_reorder_swaps(self):
        self.host.settings.update(bili_viewing_order='frequent', bili_viewing_priority=['103', '101'])
        self.host.sidebar = SimpleNamespace(watch_history=Mock())
        self.host.sidebar.watch_history.scores.return_value = {'102': 3, '101': 1}
        first, _ = self.tile()
        self.tile('102')
        self.viewing.configure(True, 'all')
        self.viewing.tick()
        self.tile('103')
        self.host.players[first] = self.host.players.pop(first)
        self.host.wall.tiles.reverse()
        self.viewing.tick()
        self.assertEqual(list(self.viewing.sessions), ['101'])
        self.assertEqual(self.viewing.queue.position('103'), 2)
        self.host.settings['bili_viewing_priority'] = []
        self.tasks['101'] = self.watch(1)
        self.viewing.tick()
        self.assertEqual(list(self.viewing.sessions), ['101'])
        self.tasks['101'] = self.watch(10)
        self.viewing.tick()
        self.assertEqual(list(self.viewing.sessions), ['102'])
        self.host.sidebar.watch_history.scores.return_value = {}
        self.tasks['101'] = self.watch(0)
        self.tasks['102'] = self.watch(10)
        self.viewing.tick()
        self.assertEqual(list(self.viewing.sessions), ['101'])

    def test_round_waits_for_platform_and_previous_worker_then_repeats(self):
        self.host.settings['bili_viewing_strategy'] = 'round'
        self.tile()
        self.tile('102')
        self.viewing.configure(True, 'all')
        del self.tasks['101']
        self.viewing.tick()
        self.thread.assert_not_called()
        self.tasks['101'] = self.watch(4)
        self.viewing.tick()
        old = self.viewing.sessions['101']
        old.clock.advance(1800)
        self.viewing.tick()
        self.assertIs(self.viewing.sessions['101'], old)
        old.worker.is_alive.return_value = True
        self.tasks['101'] = self.watch(5)
        self.viewing.tick()
        self.assertTrue(old.clock.stopped.is_set())
        self.assertFalse(self.viewing.sessions)
        old.worker.is_alive.return_value = False
        self.viewing.tick()
        self.assertEqual(list(self.viewing.sessions), ['102'])
        self.tasks['102'] = self.watch(1)
        self.viewing.tick()
        self.assertEqual(list(self.viewing.sessions), ['101'])
        self.tasks['101'] = IntimacyProgress(False)
        self.viewing.tick()
        self.assertEqual(list(self.viewing.sessions), ['102'])

    def test_account_queue_waits_for_cold_start_and_orders_by_remaining_then_start(self):
        self.host.settings['bili_viewing_order'] = 'remaining'
        self.host.bili_intimacy.watch_tasks = Mock(return_value=self.tasks)
        self.tile()[0].room['live_start_ts'] = 10
        self.viewing.configure(True, 'all')
        with patch.object(playback, 'SETTLE_SECONDS', 5), patch.object(playback, 'monotonic') as now:
            now.return_value = 0
            self.viewing.tick()
            now.return_value = 4
            self.tile('102')[0].room['live_start_ts'] = 20
            self.tile('103')[0].room['live_start_ts'] = 15
            self.tasks.update({'102': self.watch(9), '103': self.watch(9)})
            self.viewing.tick()
            now.return_value = 8
            self.viewing.tick()
            self.host.bili_intimacy.watch_tasks.assert_not_called()
            now.return_value = 9
            self.viewing.tick()
            self.assertEqual(list(self.viewing.sessions), ['103'])
            self.host.settings['bili_viewing_priority'] = ['101']
            self.viewing.tick()
            self.assertIn('103', self.viewing.sessions)
            self.tasks['103'] = self.watch(10)
            self.viewing.tick()
            self.assertIn('101', self.viewing.sessions)

    def test_transient_read_failure_does_not_release_current_or_complete_round(self):
        self.tile()
        self.tile('102')
        self.host.settings['bili_viewing_strategy'] = 'round'
        self.viewing.configure(True, 'all')
        self.viewing.tick()
        old = self.viewing.sessions['101']
        for value in (None, IntimacyProgress(True), self.watch(None)):
            self.tasks['101'] = value
            self.viewing.tick()
            self.assertIs(self.viewing.sessions['101'], old)
        self.tasks['101'] = self.watch(1)
        self.viewing.tick()
        self.assertIn('102', self.viewing.sessions)

    def test_five_failed_first_heartbeats_back_off_then_release_for_ten_minutes(self):
        self.tile()
        self.tile('102')
        self.viewing.configure(True, 'all')
        with patch.object(playback, 'monotonic') as now:
            now.return_value = 1
            self.viewing.tick()
            for delay in (5, 10, 20, 40):
                clock = self.viewing.sessions['101'].clock
                self.assertEqual(clock.reports, 0)
                clock.reports = 1
                clock.failed.set()
                self.viewing.tick()
                self.assertFalse(self.viewing.sessions)
                self.assertIn('重试', self.viewing.queue_status('101'))
                now.return_value += delay - 1
                self.viewing.tick()
                self.assertFalse(self.viewing.sessions)
                now.return_value += 1
                self.viewing.tick()
            self.viewing.sessions['101'].clock.failed.set()
            self.viewing.tick()
            self.assertEqual(list(self.viewing.sessions), ['102'])
            self.assertIn('暂停上报', self.viewing.queue_status('101'))
            now.return_value += 600
            self.viewing.tick()
            self.assertEqual(list(self.viewing.sessions), ['102'])
            self.assertEqual(self.viewing.queue.position('101'), 2)

    def test_heartbeat_refresh_and_stall_need_a_new_snapshot_before_reentry(self):
        self.tile()
        self.tile('102')
        self.viewing.configure(True, 'all')
        service = self.host.bili_intimacy
        service.watch_tasks = Mock(return_value=self.tasks)
        service.confirmed_since = Mock(return_value=False)
        self.viewing.tick()
        for attempt in range(2):
            clock = self.viewing.sessions['101'].clock
            clock.reports = 2
            clock.entered.set()
            self.viewing.tick()
            self.assertIn('101', service.watch_tasks.call_args.args[3])
            clock.advance(1200)
            self.viewing.tick()
            self.assertIn('确认', self.viewing.queue_status('101'))
            self.viewing.tick()
            self.assertFalse(clock.stopped.is_set())
            service.confirmed_since.return_value = True
            self.viewing.tick()
            self.assertTrue(clock.stopped.is_set())
            service.confirmed_since.return_value = False
        self.assertIn('102', self.viewing.sessions)
        self.assertIn('暂停上报', self.viewing.queue_status('101'))

    def test_successful_heartbeat_resets_backoff_and_stale_progress_timer(self):
        self.tile()
        self.viewing.configure(True, 'all')
        with patch.object(playback, 'monotonic') as now:
            now.return_value = 5
            self.viewing.tick()
            clock = self.viewing.sessions['101'].clock
            clock.failed.set()
            self.viewing.tick()
            now.return_value = 10
            self.viewing.tick()
            clock = self.viewing.sessions['101'].clock
            clock.reports = 2
            clock.advance(1201)
            self.tasks['101'] = self.watch(1)
            self.viewing.tick()
            self.assertIsNone(self.viewing.sessions['101'].confirm_after)
            self.assertEqual(self.viewing.report_count('101'), 2)
            clock.failed.set()
            self.viewing.tick()
            self.assertEqual(self.viewing.recovery.retry_at, 15)

    def test_completed_cooldown_does_not_wake_an_idle_queue(self):
        self.tile()
        self.tasks['101'] = self.watch(10)
        self.viewing.configure(True, 'all')
        self.viewing.tick()
        self.viewing.queue.retry_after['101'] = playback.monotonic() + 600
        self.viewing.tick()
        self.assertNotIn('101', self.viewing.queue.retry_after)
        self.thread.assert_not_called()

    def test_remaining_order_waits_for_refresh_when_current_finishes(self):
        self.host.settings['bili_viewing_order'] = 'remaining'
        for rid in self.tasks:
            self.tile(rid)
        self.viewing.configure(True, 'all')
        self.viewing.tick()
        self.assertIn('101', self.viewing.sessions)
        self.tasks['101'] = self.watch(10)
        del self.tasks['103']
        self.viewing.tick()
        self.assertFalse(self.viewing.sessions)
        self.tasks['103'] = self.watch(9)
        self.viewing.tick()
        self.assertIn('103', self.viewing.sessions)

    def test_main_checks_free_limit_before_entry_and_stops_after_refresh(self):
        tile, _ = self.tile()
        self.tile('102')
        capped = IntimacyProgress(True, reach_free_intimacy_limit=True)
        self.viewing.configure(True, 'main')
        self.tasks.clear()
        self.viewing.tick()
        self.tasks['101'] = capped
        self.viewing.tick()
        self.thread.assert_not_called()
        self.tasks['101'] = None  # No medal data must not disable ordinary viewing.
        self.viewing.tick()
        clock = self.viewing.sessions['101'].clock
        clock.reports = 2
        self.tasks['101'] = capped
        self.viewing.tick()
        self.assertTrue(clock.stopped.is_set())
        self.assertFalse(self.viewing.sessions)
        self.assertFalse(tile.paused)
        self.host.settings['bili_viewing_stop_at_limit'] = False
        self.viewing.tick()
        self.assertIn('101', self.viewing.sessions)
        self.host.settings['bili_viewing_stop_at_limit'] = True
        self.viewing.tick()
        self.assertFalse(self.viewing.sessions)
        self.tasks['101'] = self.watch(0)
        self.viewing.tick()
        self.assertIn('101', self.viewing.sessions)

    def test_limit_removes_active_and_waiting_rooms_in_both_strategies(self):
        for rid in ('101', '102', '103'):
            self.tile(rid)
        self.host.settings['bili_viewing_priority'] = ['101', '102']
        capped = IntimacyProgress(True, watch=self.watch(1).watch, reach_free_intimacy_limit=True)
        for strategy in ('single', 'round'):
            with self.subTest(strategy=strategy):
                self.viewing.configure(False)
                self.host.settings.update(bili_viewing_strategy=strategy, bili_viewing_stop_at_limit=True)
                self.tasks.update({'101': self.watch(0), '102': capped, '103': self.watch(0)})
                self.viewing.configure(True, 'all')
                self.viewing.tick()
                clock = self.viewing.sessions['101'].clock
                self.assertEqual(self.viewing.queue.waiting, ['103'])
                self.tasks['101'] = capped
                self.viewing.tick()
                self.assertTrue(clock.stopped.is_set())
                self.assertEqual(list(self.viewing.sessions), ['103'])
                self.tasks['103'] = capped
                self.viewing.tick()
                self.assertFalse(self.viewing.sessions)
                self.assertFalse(self.viewing.queue.waiting)
                self.host.settings['bili_viewing_stop_at_limit'] = False
                self.viewing.tick()
                self.assertIn('101', self.viewing.sessions)

    def test_main_skips_queue_but_refreshes_on_heartbeat(self):
        self.host.settings['bili_viewing_stop_at_limit'] = False
        self.tile()
        self.host.bili_intimacy.watch_tasks = Mock()
        self.viewing.configure(True, 'main')
        self.viewing.tick()
        self.host.bili_intimacy.watch_tasks.assert_not_called()
        self.viewing.sessions['101'].clock.reports = 2
        self.viewing.tick()
        self.viewing.tick()
        self.host.bili_intimacy.watch_tasks.assert_called_once_with(['101'], '101', COOKIES, {'101'})

    def test_auth_failure_stops_until_credentials_change(self):
        self.tile()
        self.tile('102')
        self.viewing.configure(True, 'all')
        self.viewing.tick()
        clock = self.viewing.sessions['101'].clock
        clock.auth_failed = True
        clock.failed.set()
        self.viewing.tick()
        self.viewing.tick()
        self.assertFalse(self.viewing.sessions)
        self.assertTrue(self.host.bili_intimacy.login_required)
        self.cookies.return_value = dict(COOKIES, SESSDATA='other')
        self.host.bili_intimacy.login_required = False
        self.viewing.tick()
        self.assertIn('101', self.viewing.sessions)

    def tile(self, rid='101', *, state='playing'):
        tile = Mock(room={'room_id': rid, 'live': True}, paused=False, _replay_view=None)
        tile.isVisible.return_value = True
        tile.window.return_value.isMinimized.return_value = False
        player = Mock(state=state, paused=False)
        player._prop.return_value = False
        self.host.players[tile] = player
        self.host.wall.tiles.append(tile)
        return tile, player

    def test_requires_opt_in_login_and_native_picture(self):
        self.tile('douyu:100')
        self.tile('101', state='buffering')
        self.assertFalse(self.viewing.timer.isActive())
        self.viewing.tick()
        self.cookies.assert_not_called()
        self.viewing.configure(True, 'all')
        self.assertTrue(self.viewing.timer.isActive())
        self.viewing.tick()
        self.thread.assert_not_called()
        self.tile('102')
        self.cookies.return_value = {'SESSDATA': 'legacy'}
        self.viewing.tick()
        self.thread.assert_not_called()
        self.cookies.return_value = COOKIES
        self.viewing.tick()
        self.assertEqual(set(self.viewing.sessions), {'102'})
        self.thread.assert_called_once()
        clock = self.viewing.sessions['102'].clock
        self.viewing.configure(False)
        self.assertFalse(self.viewing.timer.isActive())
        self.assertTrue(clock.stopped.is_set())

    def test_buffers_count_no_time_and_other_tiles_do_not_duplicate_the_session(self):
        self.viewing.configure(True, 'all')
        tile, player = self.tile()
        self.tile('102')
        with patch.object(playback, 'monotonic', side_effect=[1, 2, 3, 4, 5, 6, 15, 16]):
            self.viewing.tick()
            clock = self.viewing.sessions['101'].clock
            self.assertIsNone(self.viewing.elapsed_seconds('102'))
            self.viewing.tick()
            player._prop.return_value = True
            self.viewing.tick()
            player._prop.return_value = False
            self.viewing.tick()
            self.viewing.tick()
            self.tile()
            self.host.players.pop(tile)
            self.viewing.tick()
            self.viewing.tick()
            self.viewing.tick()
        self.thread.assert_called_once()
        self.assertEqual(set(self.viewing.sessions), {'101'})
        self.assertEqual(clock.seconds, 4)

    def test_accumulated_clock_seconds_are_exposed_for_the_ui(self):
        self.viewing.configure(True, 'all')
        self.tile()
        with patch.object(playback, 'monotonic', side_effect=[1, 2, 3]):
            self.viewing.tick()
            self.assertEqual(self.viewing.elapsed_seconds('101'), 0.0)
            self.assertIsNone(self.viewing.elapsed_seconds('202'))
            self.viewing.tick()
            self.assertEqual(self.viewing.elapsed_seconds('101'), 1.0)
            self.viewing.tick()
            self.assertEqual(self.viewing.elapsed_seconds('101'), 2.0)
        self.viewing.configure(False)
        self.assertIsNone(self.viewing.elapsed_seconds('101'))

    def test_main_follows_layout_fullscreen_and_moved_pip(self):
        first, _ = self.tile()
        main, _ = self.tile('102')
        self.host.wall.main_index = lambda: 1
        self.viewing.configure(True)
        self.viewing.tick()
        self.assertEqual(set(self.viewing.sessions), {'102'})
        self.host._fullscreen_tile = first
        self.viewing.tick()
        self.assertEqual(set(self.viewing.sessions), {'101'})
        self.host._fullscreen_tile = None
        self.host.wall.main_index = lambda: None
        self.assertIs(playback.primary_tile(self.host), first)
        self.host.picture_in_picture = SimpleNamespace(moves_main_wall=True, display_wall=SimpleNamespace(
            picture_in_picture_tiles=[first, main], picture_in_picture_primary=1))
        self.viewing.tick()
        self.assertEqual(set(self.viewing.sessions), {'102'})
        main.paused = True
        self.viewing.tick()
        self.assertFalse(self.viewing.sessions)

    def test_switching_scope_keeps_the_main_session_and_stops_others(self):
        self.tile()
        self.tile('102')
        self.viewing.configure(True, 'all')
        self.viewing.tick()
        main = self.viewing.sessions['101']
        self.assertNotIn('102', self.viewing.sessions)
        self.viewing.configure(True, 'main')
        self.assertEqual(self.viewing.sessions, {'101': main})
        self.assertFalse(main.clock.stopped.is_set())
        self.host.settings['bili_viewing_priority'] = ['102']
        self.viewing.configure(True, 'all')
        secondary = self.viewing.sessions['102']
        self.viewing.configure(True, 'main')
        self.assertTrue(secondary.clock.stopped.is_set())
        self.assertEqual(list(self.viewing.sessions), ['101'])

    def test_duplicate_cannot_restart_until_its_previous_worker_returns(self):
        tile, _ = self.tile()
        self.viewing.configure(True, 'all')
        self.viewing.tick()
        session = self.viewing.sessions['101']
        session.worker.is_alive.return_value = True
        self.host.players.pop(tile)
        self.viewing.tick()
        self.tile()
        self.viewing.tick()
        self.thread.assert_called_once()
        self.assertTrue(session.clock.stopped.is_set())
        session.worker.is_alive.return_value = False
        self.viewing.tick()
        self.assertEqual(self.thread.call_count, 2)

    def test_pause_hide_minimize_replay_and_offline_end_selected_session(self):
        self.viewing.configure(True, 'all')
        for reason in ('pause', 'hide', 'minimize', 'replay', 'offline', 'close', 'switch', 'logout'):
            with self.subTest(reason=reason):
                self.viewing.stop_sessions()
                self.cookies.return_value = COOKIES
                self.host.players.clear()
                tile, player = self.tile()
                self.viewing.tick()
                clock = self.viewing.sessions['101'].clock
                if reason == 'pause':
                    player.paused = True
                elif reason == 'hide':
                    tile.isVisible.return_value = False
                elif reason == 'minimize':
                    tile.window.return_value.isMinimized.return_value = True
                elif reason == 'replay':
                    tile._replay_view = SimpleNamespace(in_history=True)
                elif reason == 'offline':
                    tile.room['live'] = False
                elif reason == 'close':
                    self.host.players.clear()
                elif reason == 'switch':
                    tile.room['room_id'] = '102'
                else:
                    self.cookies.return_value = {}
                self.viewing.tick()
                self.assertTrue(clock.stopped.is_set())
                self.assertEqual(set(self.viewing.sessions), {'102'} if reason == 'switch' else set())

    def test_switching_accounts_waits_until_the_old_request_finishes(self):
        self.viewing.configure(True)
        self.tile()
        self.viewing.tick()
        clock = self.viewing.sessions['101'].clock
        self.thread.return_value.is_alive.return_value = True
        self.cookies.return_value = dict(COOKIES, SESSDATA='other')
        self.viewing.tick()
        self.thread.assert_called_once()
        self.assertTrue(clock.stopped.is_set())
        self.assertFalse(self.viewing.sessions)
        self.thread.return_value.is_alive.return_value = False
        self.viewing.tick()
        self.assertEqual(self.thread.call_count, 2)
        self.assertEqual(self.thread.call_args.kwargs['args'][1]['SESSDATA'], 'other')


if __name__ == '__main__':
    unittest.main()
