"""Offline contracts for recovery policy, QObject ownership and MainWindow integration."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DDM_NO_SAVE'] = '1'

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid
from ddm.playback_recovery import PlaybackRecovery


class RecoveryTests(unittest.TestCase):
    def test_clear_feed_cache_pause_after_start_has_bounded_grace(self):
        from ddm.player import TilePlayer
        from ddm.live_buffering import RefillWatch

        for case, ticks in (('refill', RefillWatch.MAX_REFILL_TICKS), ('first-open', 6),
                            ('preview', 6), ('ordinary-m3u', 6), ('http-error', 6),
                            ('read-error', 6), ('no-cache-pause', 6), ('eof', 3), ('idle', 3)):
            with self.subTest(case=case):
                props = {'time-pos': 5., 'vo-configured': True, 'paused-for-cache': case != 'no-cache-pause',
                         'eof-reached': case == 'eof', 'idle-active': case == 'idle'}
                player = SimpleNamespace(paused=False, _released=False, _media='input', _hls_proxy=None,
                    _recover_decoder=lambda: False, _last_time=5., _buffer_limit=6, _stall_ticks=0,
                    _set_state=Mock(), _prop=props.get, _startup_buffering=case == 'first-open',
                    stream_profile='m3u' if case == 'ordinary-m3u' else 'm3u_cctv_clear',
                    silent=case == 'preview', _source_read_error=case == 'read-error',
                    source_failure='HTTP_403' if case == 'http-error' else '',
                    report_video_resolution=False, _track_video_fit=False, state='buffering')
                for _ in range(ticks - 1):
                    TilePlayer._check(player)
                self.assertNotIn(('error',), [call.args for call in player._set_state.call_args_list])
                TilePlayer._check(player)
                player._set_state.assert_called_with('error')
                if case == 'refill':
                    props.update({'time-pos': 5.5, 'paused-for-cache': False})
                    TilePlayer._check(player)
                    player._set_state.assert_called_with('playing')
                    self.assertEqual(player._stall_ticks, 0)
                    player.paused = True
                    for _ in range(ticks):
                        TilePlayer._check(player)
                    self.assertEqual(player._stall_ticks, 0)

    def test_failure_descriptions_follow_evidence_and_hide_raw_errors(self):
        from ddm.playback_feedback import failure_detail
        for evidence, expected in (
            ({'reason': 'ConnectionError: private URL/token'}, '网络'),
            ({'reason': 'fixture failure private URL/token'}, '暂未确定'),
            ({'source_failure': 'HTTP_403', 'decoder_error': True}, 'HTTP 403'),
            ({'source_failure': 'LIVE_EOF', 'decoder_error': True}, '连接已结束'),
            ({'transport_error': True, 'decoder_error': True}, '传输中断'),
            ({'decoder_error': True}, '解码异常'),
            ({}, '暂未确定'),
        ):
            with self.subTest(evidence=evidence):
                text = failure_detail(**evidence)
                self.assertIn(expected, text)
                self.assertNotIn('private', text)
                self.assertNotIn('token', text)

    def test_repeated_failures_keep_current_reason_until_playback_recovers(self):
        self.recovery.record_failure(self.tile, reason='ConnectionError')
        self.recovery.schedule_retry(self.tile)
        self.assertEqual(self.recovery.feedback_detail(self.tile), '')
        self.recovery.retry_timers[self.tile].timeout.emit()
        self.recovery.record_failure(self.tile, reason='ConnectionError')
        self.recovery.schedule_retry(self.tile)
        detail = self.recovery.feedback_detail(self.tile)
        self.assertIn('网络', detail)
        self.tile.set_status.assert_called_with('断流，5 秒后重连（第 2 次）', detail=detail)
        self.recovery.cancel_retry(self.tile)
        self.assertEqual(self.recovery.feedback_detail(self.tile), detail)
        self.recovery.record_failure(self.tile, reason='unknown failure')
        self.assertIn('暂未确定', self.recovery.feedback_detail(self.tile))
        self.recovery.reset_retry_after_playing(self.tile)
        self.assertNotIn(self.tile, self.recovery.failure_details)
        self.assertEqual(self.recovery.feedback_detail(self.tile), '')
        self.recovery.record_failure(self.tile, reason='ConnectionError')
        self.recovery.clear_tile(self.tile)
        self.assertNotIn(self.tile, self.recovery.failure_details)


    def test_public_platform_message_survives_retry_and_is_replaced_by_next_failure(self):
        self.tile.room['room_id'] = 'tencent_video_live:fixture'
        message = '腾讯视频访客播放器暂未提供直播流，请稍后重试。'
        self.recovery.record_failure(self.tile, reason='private diagnostic', user_message=message)
        self.recovery.schedule_retry(self.tile)
        self.tile.set_status.assert_called_with('断流，5 秒后重连（第 1 次）', detail=message)
        self.recovery.retry_timers[self.tile].timeout.emit()
        self.assertEqual(self.recovery.feedback_detail(self.tile), message)
        self.recovery.record_failure(self.tile, reason='ConnectionError: private URL/token')
        self.recovery.schedule_retry(self.tile)
        detail = self.recovery.feedback_detail(self.tile)
        self.assertIn('网络', detail)
        self.assertNotIn('token', detail)
        self.assertNotIn(message, detail)

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.host = QObject()
        self.host._resolvers, self.host.players = {}, {}
        self.host._closing = False
        self.host.start_tile, self.host.refresh_status = Mock(), Mock()
        self.recovery = PlaybackRecovery(self.host)
        self.tile = Mock(room={'room_id': '1001', 'uname': 'fixture', 'live': True}, paused=False)
        self.output = patch('builtins.print')
        self.output.start()

    def tearDown(self):
        self.recovery.shutdown()
        self.host.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.output.stop()

    def test_bilibili_backoff_and_success_reset(self):
        delays = (1000, 5000, 10000, 20000, 40000, 60000, 60000)
        for delay in delays:
            self.recovery.schedule_retry(self.tile)
            timer = self.recovery.retry_timers[self.tile]
            self.assertIs(timer.parent(), self.recovery)
            self.assertEqual(timer.interval(), delay)
            timer.timeout.emit()
        self.assertEqual(self.host.start_tile.call_count, len(delays))
        player = SimpleNamespace(state='playing', state_generation=1, paused=False)
        self.host.players[self.tile] = player
        with patch('ddm.playback_recovery.QTimer.singleShot') as schedule:
            self.recovery.reset_retry_after_playing(self.tile)
            delay, context, stale = schedule.call_args.args
            self.assertEqual(delay, 15000)
            self.assertIs(context, self.recovery)
            player.state_generation += 2  # buffering, playing
            stale()
            self.assertEqual(self.recovery.retry_count[self.tile], len(delays))
            self.recovery.reset_retry_after_playing(self.tile)
            schedule.call_args.args[-1]()
        self.recovery.schedule_retry(self.tile)
        self.assertEqual(self.recovery.retry_timers[self.tile].interval(), 1000)

    def test_bili_pause_excludes_paused_time_from_stable_playback(self):
        from ddm.player import TilePlayer
        from ddm.stream_playback import StreamPlayback
        player = self.host.players[self.tile] = TilePlayer(Mock())
        self.addCleanup(player.release)
        player.state, player.stream_profile = 'playing', 'app'
        self.host._sender_tile = lambda: self.tile
        self.host.playback_recovery = self.recovery
        self.tile._replay_view = None
        self.tile.codec_reconnect_pending = False
        self.tile.set_paused.side_effect = lambda value: setattr(self.tile, 'paused', value)
        self.recovery.retry_count[self.tile] = 2
        playback = StreamPlayback(self.host)
        with patch('ddm.playback_recovery.QTimer.singleShot') as schedule:
            self.recovery.reset_retry_after_playing(self.tile)
            stale = schedule.call_args.args[-1]
            playback.on_pause_toggled(self.tile.room)
            playback.on_pause_toggled(self.tile.room)
            stale()
            self.assertEqual(self.recovery.retry_count[self.tile], 2)
            schedule.call_args.args[-1]()
            self.assertNotIn(self.tile, self.recovery.retry_count)

    def test_other_platforms_keep_existing_backoff(self):
        self.tile.room['room_id'] = 'youtube:fixture'
        for delay in (5000, 10000, 20000, 40000, 60000, 60000):
            self.recovery.schedule_retry(self.tile)
            timer = self.recovery.retry_timers[self.tile]
            self.assertEqual(timer.interval(), delay)
            timer.timeout.emit()

    def test_huya_eof_and_stable_playback_generation(self):
        self.tile.room['room_id'] = 'huya:fixture'
        player = SimpleNamespace(source_failure='LIVE_EOF', state='playing', state_generation=3)
        self.host.players[self.tile] = player
        self.recovery.retry_count[self.tile] = 8
        self.recovery.schedule_retry(self.tile)
        self.assertEqual(self.recovery.retry_timers[self.tile].interval(), 5000)
        self.recovery.cancel_retry(self.tile)
        player.source_failure = 'HTTP_403'
        self.recovery.schedule_retry(self.tile)
        self.assertEqual(self.recovery.retry_timers[self.tile].interval(), 60000)
        with patch('ddm.playback_recovery.QTimer.singleShot') as schedule:
            self.recovery.reset_retry_after_playing(self.tile)
        delay, context, callback = schedule.call_args.args
        self.assertEqual(delay, 15000)
        self.assertIs(context, self.recovery)
        player.state_generation += 1
        callback()
        self.assertIn(self.tile, self.recovery.retry_count)
        player.state_generation -= 1
        self.host._closing = True
        callback()
        self.assertIn(self.tile, self.recovery.retry_count)
        self.host._closing = False
        callback()
        self.assertNotIn(self.tile, self.recovery.retry_count)

    def test_frozen_refresh_then_one_pending_timer_and_activity_cancellation(self):
        self.recovery.picture_frozen(self.tile)
        self.host.start_tile.assert_called_once_with(self.tile)
        self.host.refresh_status.assert_called_once()
        self.recovery.picture_frozen(self.tile)
        timer = self.recovery.freeze_retry_timers[self.tile]
        self.recovery.picture_frozen(self.tile)
        self.assertIs(self.recovery.freeze_retry_timers[self.tile], timer)
        self.assertEqual(timer.interval(), 5000)
        timer.start(0)
        self.recovery.picture_activity(self.tile)
        self.app.processEvents()
        self.assertEqual(self.host.start_tile.call_count, 1)
        self.assertNotIn(self.tile, self.recovery.freeze_refreshed)
        self.assertFalse(self.recovery.freeze_retry_timers)
        self.tile.set_status.assert_called_with('')

    def test_queued_retry_does_not_restart_a_cleared_room(self):
        self.recovery.schedule_retry(self.tile)
        self.tile.room.clear()
        self.recovery.retry_timers[self.tile].timeout.emit()
        self.host.start_tile.assert_not_called()
        self.assertFalse(self.recovery.retry_timers)

    def test_paused_picture_does_not_schedule_or_refresh(self):
        self.tile.paused = True
        self.recovery.picture_frozen(self.tile)
        self.assertFalse(self.recovery.freeze_refreshed)
        self.assertFalse(self.recovery.freeze_retry_timers)
        self.host.start_tile.assert_not_called()

    def test_shutdown_cancels_both_timer_families(self):
        frozen = Mock(room={'room_id': '2001'}, paused=False)
        self.recovery.schedule_retry(self.tile)
        self.recovery.freeze_refreshed.add(frozen)
        self.recovery.picture_frozen(frozen)
        timers = [*self.recovery.retry_timers.values(), *self.recovery.freeze_retry_timers.values()]
        for timer in timers:
            timer.start(0)
        self.recovery.shutdown()
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.host.start_tile.assert_not_called()
        self.assertTrue(all(not isValid(timer) for timer in timers))
        self.assertFalse(self.recovery.retry_count)
        self.assertFalse(self.recovery.freeze_refreshed)
        self.assertFalse(self.recovery.retry_timers)
        self.assertFalse(self.recovery.freeze_retry_timers)

    def test_bili_missing_sources_recheck_until_recovery_or_confirmed_end(self):
        from ddm.app import MainWindow, StreamResolver
        from ddm.plugins import PluginManager, RoomInfo

        room = RoomInfo('1001', uname='fixture', live=True).as_dict()
        with patch.object(PluginManager, 'load'), patch('ddm.app.QTimer.singleShot'), \
                patch.object(StreamResolver, 'start'), patch.object(MainWindow, 'refresh_status'):
            window = MainWindow([room], [dict(room)], layout_id='1x1',
                state={'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
            self.addCleanup(window.close)
            tile = window.wall.tiles[0]

            def fail(gone):
                resolver = window._resolvers[tile]
                resolver.sources_gone = gone
                resolver.failed.emit('1001', 'unavailable')
                resolver.finished.emit()
                return window._retry_timers[tile]

            window.start_tile(tile)
            for gone in (True, False, True):
                timer = fail(gone)
                self.assertNotIn('疑似已下播', tile._status_text)
                timer.timeout.emit()
            timer = fail(True)
            self.assertIn('疑似已下播', tile._status_text)
            self.assertEqual(timer.interval(), 60000)
            self.assertTrue(tile.room['live'])
            self.assertTrue(window.sidebar.items()[0].room['live'])
            timer.timeout.emit()
            resolver = window._resolvers[tile]
            with patch.object(window, '_play_on') as play:
                resolver.resolved.emit('1001', 'restored', 250, 'web', [])
                resolver.finished.emit()
                play.assert_called_once()
            window._on_player_state(tile, 'playing')
            self.assertFalse(window._retry_timers)
            self.assertEqual(tile._status_text, '')

            tile.stream_url = 'previous'
            window.start_tile(tile)
            timer = fail(True)
            self.assertNotIn('疑似已下播', tile._status_text)
            timer.timeout.emit()
            timer = fail(True)
            self.assertIn('疑似已下播', tile._status_text)
            window._on_status_updated({'1001': dict(room, live=False, live_known=True)})
            self.assertFalse(timer.isActive())
            self.assertFalse(window._retry_timers)
            self.assertFalse(tile.room['live'])
            with patch.object(window, 'start_tile') as restart:
                window._on_status_updated({'1001': dict(room, live=True, live_known=True)})
                restart.assert_called_once_with(tile)

    def test_main_window_compatibility_views_and_playing_event(self):
        from ddm.app import MainWindow
        from ddm.plugins import EVENT_TILE_PLAYING, PluginManager
        room = {'room_id': '1001', 'uname': 'fixture', 'live': True}
        with patch.object(PluginManager, 'load'), patch('ddm.app.QTimer.singleShot'):
            window = MainWindow([room], [dict(room)], layout_id='1x1',
                state={'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
        try:
            recovery = window.playback_recovery
            self.assertIs(recovery.parent(), window)
            for old, new in (('_retry_timers', 'retry_timers'), ('_retry_count', 'retry_count'),
                             ('_freeze_retry_timers', 'freeze_retry_timers'),
                             ('_freeze_refreshed', 'freeze_refreshed')):
                self.assertIs(getattr(window, old), getattr(recovery, new))
            tile = window.wall.tiles[0]
            window._schedule_retry(tile)
            timer = window._retry_timers[tile]
            self.assertEqual(timer.interval(), 1000)
            player = Mock()
            window.players[tile] = player
            with patch.object(window.plugins, 'emit') as emit:
                window._on_player_state(tile, 'playing')
            self.assertFalse(window._retry_timers)
            self.assertEqual(window._retry_count[tile], 1)
            self.assertFalse(timer.isActive())
            player.reapply_audio_channel.assert_called_once()
            emit.assert_called_once_with(EVENT_TILE_PLAYING, tile=tile, room=dict(tile.room))
            window._schedule_retry(tile)
            window.close()
            self.assertFalse(window._retry_timers)
        finally:
            window.close()


if __name__ == '__main__':
    unittest.main()
