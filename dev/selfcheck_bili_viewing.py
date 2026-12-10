"""Offline protocol and native playback regressions for Bilibili viewing reports."""

import json
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QObject

from ddm import bili_viewing_playback as playback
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

    def test_report_loop_updates_delay_and_does_not_retry_errors(self):
        clock = Mock(stopped=self.stop)
        clock.wait.side_effect = [False, True]
        with patch.object(playback, 'ViewingClient') as factory:
            client = factory.return_value
            client.enter.return_value = (101, 'secret', (2,), 30)
            client.heartbeat.return_value = (102, 'next', (3,), 60)
            playback.report_session('101', COOKIES, clock)
            self.assertEqual([call.args for call in clock.wait.call_args_list], [(30,), (60,)])
            client.heartbeat.assert_called_once_with(1, client.enter.return_value)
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
        self.host._is_bili_tile = lambda tile: tile.room['room_id'].isdigit()
        self.viewing = playback.BiliViewingPlayback(self.host)
        self.addCleanup(self.viewing.set_enabled, False)
        self.thread = self.enterContext(patch.object(playback, 'Thread'))
        self.thread.return_value.is_alive.return_value = False
        self.cookies = self.enterContext(patch.object(playback.bili, '_cookies', return_value=COOKIES))

    def tile(self, rid='101', *, state='playing'):
        tile = Mock(room={'room_id': rid, 'live': True}, paused=False, _replay_view=None)
        tile.isVisible.return_value = True
        tile.window.return_value.isMinimized.return_value = False
        player = Mock(state=state, paused=False)
        player._prop.return_value = False
        self.host.players[tile] = player
        return tile, player

    def test_requires_opt_in_login_and_native_picture(self):
        self.tile('douyu:100')
        self.tile('101', state='buffering')
        self.assertFalse(self.viewing.timer.isActive())
        self.viewing.tick()
        self.cookies.assert_not_called()
        self.viewing.set_enabled(True)
        self.assertTrue(self.viewing.timer.isActive())
        self.viewing.tick()
        self.thread.assert_not_called()
        self.tile('102')
        self.cookies.return_value = {'SESSDATA': 'legacy'}
        self.viewing.tick()
        self.thread.assert_not_called()
        self.cookies.return_value = COOKIES
        self.viewing.tick()
        self.assertEqual(self.viewing.room_id, '102')
        self.thread.assert_called_once()
        clock = self.viewing.clock
        self.viewing.set_enabled(False)
        self.assertFalse(self.viewing.timer.isActive())
        self.assertTrue(clock.stopped.is_set())

    def test_buffers_count_no_time_and_other_tiles_do_not_duplicate_the_session(self):
        self.viewing.set_enabled(True)
        tile, player = self.tile()
        self.tile('102')
        with patch.object(playback, 'monotonic', side_effect=[1, 2, 3, 4, 5, 6, 15, 16]):
            self.viewing.tick()
            clock = self.viewing.clock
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
        self.assertEqual(self.viewing.room_id, '101')
        self.assertEqual(clock.seconds, 4)

    def test_pause_hide_minimize_replay_and_offline_end_selected_session(self):
        self.viewing.set_enabled(True)
        for reason in ('pause', 'hide', 'minimize', 'replay', 'offline', 'close', 'switch', 'logout'):
            with self.subTest(reason=reason):
                self.viewing.stop_session()
                self.cookies.return_value = COOKIES
                self.host.players.clear()
                tile, player = self.tile()
                self.viewing.tick()
                clock = self.viewing.clock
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
                self.assertEqual(self.viewing.room_id, '102' if reason == 'switch' else None)

    def test_switching_accounts_waits_until_the_old_request_finishes(self):
        self.viewing.set_enabled(True)
        self.tile()
        self.viewing.tick()
        clock = self.viewing.clock
        self.thread.return_value.is_alive.return_value = True
        self.cookies.return_value = dict(COOKIES, SESSDATA='other')
        self.viewing.tick()
        self.thread.assert_called_once()
        self.assertTrue(clock.stopped.is_set())
        self.assertIsNone(self.viewing.room_id)
        self.thread.return_value.is_alive.return_value = False
        self.viewing.tick()
        self.assertEqual(self.thread.call_count, 2)
        self.assertEqual(self.thread.call_args.kwargs['args'][1]['SESSDATA'], 'other')


if __name__ == '__main__':
    unittest.main()
