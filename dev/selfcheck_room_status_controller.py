"""Status orchestration with synthetic signals; no live requests or application window."""
from base64 import b64decode
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from xml.etree.ElementTree import fromstring

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ddm.room_status import RoomStatus
from ddm.app_notices import AppNotices


class Signal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self, *args):
        for callback in list(self.callbacks):
            callback(*args)


class Poller:
    instances = []

    def __init__(self, room_ids, parent, **kwargs):
        self.room_ids, self.parent, self.kwargs = list(room_ids), parent, kwargs
        self.updated, self.failed, self.finished, self.status_ready = [Signal() for _ in range(4)]
        self.running = self.deleted = False
        self.instances.append(self)

    def isRunning(self):
        return self.running

    def start(self):
        self.running = True

    def deleteLater(self):
        self.deleted = True

    def finish(self):
        self.running = False
        self.finished.emit()


class Host:
    def __init__(self, rooms=None, tiles=None):
        self.settings = {}
        self._closing = self._refresh_queued = self._startup_status_complete = False
        self._poller = self._stats_poller = None
        self.wall = SimpleNamespace(tiles=tiles or [])
        self.sidebar = SimpleNamespace(rooms=lambda: rooms or [], set_refreshing=Mock(),
            refresh_frequent_order=Mock(), count_label=SimpleNamespace(setText=Mock()))
        self.plugins = SimpleNamespace(platforms={'fixture': object()})
        self.load_room_avatars = Mock()
        self._on_status_updated = Mock()
        self._on_status_failed = Mock()
        self.room_status = RoomStatus(self)
        self._on_poller_finished = self.room_status.status_finished
        self._on_stats_finished = self.room_status.stats_finished
        self._on_stats_updated = self.room_status.apply_stats
        self.refresh_status = Mock(side_effect=lambda **kwargs:
            self.room_status.refresh_status(Poller, **kwargs))


class RoomAlertTests(unittest.TestCase):
    def test_room_lock_requires_confirmation_and_future_deadline(self):
        from ddm.bili_room_events import lock_status
        for row in ({}, {'is_locked': False, 'lock_till': 200}, {'is_locked': True, 'lock_till': 90},
                    {'is_locked': 'false'}, {'is_hidden': True}, {'live_status': 0}):
            self.assertEqual(lock_status(row, now=100), '')
        self.assertIn('临时封禁', lock_status({'is_locked': True, 'lock_till': 200}, now=100))
        self.assertEqual(lock_status({'is_locked': True}, now=100), '直播间已锁定')

    def test_room_events_are_local_active_and_read_only(self):
        from ddm.bili_room_events import room_event
        def event(cmd, **data):
            return room_event(cmd, data, 1001, now=100)
        for cmd in ('GUARD_BUY', 'ROOM_BLOCK_MSG', 'ROOM_SILENT_ON', 'WARNING', 'PREPARING',
                    'ROOM_LIVE_FORBID', 'DANMU_MSG', 'POPULARITY_RED_POCKET_V2_NEW'):
            self.assertIsNone(event(cmd, id=1))
        self.assertEqual(event('CUT_OFF')['cmd'], 'CUT_OFF')
        self.assertEqual(event('ROOM_LOCK')['cmd'], 'ROOM_LOCK')
        self.assertIsNone(event('ANCHOR_LOT_START', room_id=1002, id=1, time=30))
        self.assertIsNone(event('ANCHOR_LOT_START', id=1, time=30, lot_status=1))
        self.assertIsNone(event('ANCHOR_LOT_START', id=1, time=0))
        self.assertIsNone(event('ANCHOR_LOT_START', id=1, time='nan'))
        start = event('ANCHOR_LOT_START', room_id=1001, id=12, time=90, current_time=98,
                      lot_status=0, award_name='奖品', danmu='不发送')
        self.assertEqual(start['until'], 188)
        self.assertNotIn('danmu', start)
        end = event('ANCHOR_LOT_END', id=12)
        self.assertEqual((start['key'], end['until']), (end['key'], 0))
        for cmd in ('POPULARITY_RED_POCKET_START', 'POPULARITY_RED_POCKET_V2_START'):
            self.assertIsNone(event(cmd, lot_id=11, end_time=80))
            self.assertIsNone(event(cmd, lot_id=11, end_time=180, lot_status=2))
            for extra, label in (({}, '红包'), ({'rp_type': 3}, '电池红包'), ({'rp_type': 4}, '亲密度红包'),
                                 ({'awards': [{'gift_name': '舰长'}]}, '舰长红包'),
                                 ({'rp_guard_info': {'discount_rent': 80}}, '上舰优惠券')):
                red = event(cmd, lot_id=11, end_time=180, lot_status=1, **extra)
                self.assertEqual(red['label'], label)
                self.assertEqual(red['until'], 180)
                self.assertNotEqual(start['key'], red['key'])
                self.assertEqual(red['key'], event('POPULARITY_RED_POCKET_V2_WINNER_LIST', lot_id=11)['key'])

    def test_lock_probe_ignores_follow_list_and_playing_rooms(self):
        from ddm import bili
        from ddm.bili_workers import StatusPoller
        poller = StatusPoller(['1001', '1002', '1003'])
        poller.check_rooms = {'1001': '', '1002': ''}
        result = Mock()
        poller.interruption.connect(result)
        sample = {'1001': {'live': False}, '1002': {'live': True}, '1003': {'live': False}}
        with patch.object(bili, '_rooms_status_base', return_value=(sample, {})), \
                patch.object(bili, '_room_init', return_value={'is_locked': True}) as get, \
                patch.object(bili, '_fill_faces'):
            poller.run()
            get.assert_called_once_with('1001', timeout=2)
            result.assert_called_once_with('1001', {'is_locked': True}, '')
        poller.prepare_poll(['1002'])
        self.assertFalse(poller.check_rooms)

    def test_dismissing_a_lock_is_shared_with_pip_but_not_another_room(self):
        import time
        tile = Mock(room={'room_id': '1001', 'live': False}, _player_active=False)
        pip = Mock(room={'room_id': '1001', 'live': False}, _player_active=False)
        other = Mock(room={'room_id': '1002', 'live': False}, _player_active=False)
        host = Host(tiles=[tile, other])
        host.picture_in_picture = SimpleNamespace(parallel_tiles=[pip])
        status = host.room_status
        lock = dict(is_locked=True, lock_till=int(time.time()) + 300)
        for rid in ('1001', '1002'):
            status._interruption_result(rid, lock, 'ROOM_LOCK')
        tile._status_text = pip._status_text = other._status_text = status.interruption_text('1001')
        status.dismiss_lock('1001')
        tile.set_status.assert_called_with('未开播')
        pip.set_status.assert_called_with('未开播')
        other.set_status.assert_called_once_with(other._status_text)
        self.assertFalse(status.interruption_text('1001'))
        self.assertTrue(status.interruption_text('1002'))

    def test_only_confirmed_locks_appear_on_interrupted_tiles(self):
        from time import time
        tile = Mock(room={'room_id': '1001', 'live': False}, _player_active=False)
        other = Mock(room={'room_id': '1002', 'live': False}, _player_active=False)
        host = Host(tiles=[other])
        host.picture_in_picture = SimpleNamespace(parallel_tiles=[tile])
        result = host.room_status._interruption_result
        result('1001', {}, 'ROOM_LOCK')
        tile.set_status.assert_not_called()
        result('1001', {}, 'CUT_OFF')
        tile.set_status.assert_called_once_with('直播被管理员切断')
        info = {'is_locked': True, 'lock_till': int(time()) + 300}
        result('1001', info, 'ROOM_LOCK')
        self.assertIn('直播间临时封禁', tile.set_status.call_args.args[0])
        tile.set_status.reset_mock()
        tile._player_active = True
        result('1001', info, 'ROOM_LOCK')
        tile.set_status.assert_not_called()
        other.set_status.assert_not_called()

    def test_activity_snapshot_only_reads_active_entries(self):
        from ddm import bili_room_events as alerts
        data = {'anchor': {'id': 1, 'time': 40, 'lot_status': 0},
                'popularity_red_pocket': {'list': [{'lot_id': 2, 'end_time': 160}, {'lot_id': 3, 'end_time': 80}]}}
        with patch.object(alerts, 'request_json', return_value={'code': 0, 'data': data}) as get, \
                patch.object(alerts.time, 'time', return_value=100):
            self.assertEqual([v['label'] for v in alerts.snapshot(1001)], ['天选时刻', '红包'])
            self.assertEqual(get.call_args.args[1].__name__, 'get')
            self.assertNotIn('cookies', get.call_args.kwargs)
            get.return_value = {'code': -352}
            self.assertEqual(alerts.snapshot(1001), [])


class RoomStatusTests(unittest.TestCase):
    def setUp(self):
        Poller.instances = []

    def test_import_keeps_main_window_and_player_out(self):
        subprocess.run([sys.executable, '-c',
            'import sys; import ddm.room_status; '
            'assert not {"ddm.app", "ddm.widgets", "ddm.player", "mpv"}.intersection(sys.modules)'],
            cwd=ROOT, check=True, timeout=15)

    def test_status_collects_unique_rooms_and_preserves_parent_and_platform_snapshot(self):
        room = {'room_id': '1001'}
        host = Host([room, room, {'room_id': 'douyu:2'}],
                    [SimpleNamespace(room=room), SimpleNamespace(room={'room_id': 'youtube:3'})])
        host.refresh_status()
        poller = host._poller
        self.assertEqual(poller.room_ids, ['1001', 'douyu:2', 'youtube:3'])
        self.assertIs(poller.parent, host)
        self.assertEqual(poller.kwargs['platforms'], host.plugins.platforms)
        self.assertIsNot(poller.kwargs['platforms'], host.plugins.platforms)
        poller.updated.emit({'fixture': {'live': True}})
        host._on_status_updated.assert_called_once_with({'fixture': {'live': True}})

    def test_numeric_rooms_do_not_require_platform_argument(self):
        host = Host([{'room_id': '1001'}])
        host.refresh_status()
        self.assertEqual(host._poller.kwargs, {})
        self.assertIs(host._poller.parent, host)

    def test_monitored_rooms_are_polled_even_without_follow_or_wall_tiles(self):
        host = Host()
        host.auto_recording = SimpleNamespace(watched_rooms=lambda: {'1001': {}, 'fixture:2': {}})
        host.refresh_status()
        self.assertEqual(host._poller.room_ids, ['1001', 'fixture:2'])
        self.assertEqual(host._poller.kwargs['platforms'], host.plugins.platforms)

    def test_windows_opening_reminders_poll_independent_rooms_and_merge_record_start(self):
        host = Host()
        host.sidebar._items = []
        host.hover_preview = SimpleNamespace(_room_id=lambda: '')
        host._load_room_banners = Mock()
        host.settings = {'notice_windows_recording': False, 'notifications_enabled': False,
                         'live_alert': False, 'streamer_defaults': {
                             'fixture:2': {'name': '场外主播', 'windows_live_notice': True},
                             '1001': {'windows_live_notice': True, 'windows_recording_notice': True},
                             '1003': {'windows_recording_notice': True},
                             '1004': {'monitor_live': True},
                             '1005': {'monitor_live': False, 'windows_live_notice': True, 'auto_record': True},
                         }}
        host.notice_control = AppNotices(host)
        host.refresh_status()
        self.assertEqual(host._poller.room_ids, ['fixture:2', '1001', '1004'])
        host._poller.finish()
        host.settings['notice_windows_recording'] = True
        host.refresh_status()
        poller = host._poller
        self.assertEqual(poller.room_ids, ['fixture:2', '1001', '1004'])
        self.assertEqual(poller.kwargs['platforms'], host.plugins.platforms)
        host._on_status_updated.side_effect = host.room_status.apply_status
        both = {'room_id': '1001', 'uname': '同时录制', 'title': '今晚的直播 <上半场>'}
        with patch('ddm.windows_recording_notifications.send_recording_notification') as send:
            # Initial status and unknown offline results must not replay an opening alert.
            poller.updated.emit({'fixture:2': {'live': True}, '1001': {'live': False}})
            poller.finish()
            host.refresh_status()
            poller = host._poller
            poller.updated.emit({'fixture:2': {'live': False, 'live_known': False}})
            poller.updated.emit({'fixture:2': {'live': True}, '1003': {'live': True}})
            send.assert_not_called()

            poller.updated.emit({'fixture:2': {'live': False}, '1001': {**both, 'live': True}})
            tag = send.call_args.kwargs['tag']
            send.assert_called_once_with('同时录制 开播了', both['title'], room_id='1001', tag=tag)
            host.notice_control.background_recording_transition('started', both)
            send.assert_called_with('开播 · 已开启自动录制', '同时录制', room_id='1001',
                                    room_title=both['title'], tag=tag, suppress_popup=True)
            poller.updated.emit({'1001': {'live': True}, 'fixture:2': {'live': True}})
            self.assertEqual(send.call_count, 3)
            self.assertEqual(send.call_args.args, ('场外主播 开播了', ''))
            self.assertEqual(send.call_args.kwargs['room_id'], 'fixture:2')
            host.notice_control.background_recording_transition('stopped_offline', both)
            send.assert_called_with('下播 · 已停止自动录制', '同时录制', room_id='1001',
                                    room_title=both['title'], tag=None, suppress_popup=False)

            poller.updated.emit({'1001': {'live': False}})
            poller.updated.emit({'1001': {'live': True}})
            self.assertNotEqual(send.call_args.kwargs['tag'], tag)
            host.settings['streamer_defaults']['1001']['monitor_live'] = False
            poller.updated.emit({'1001': {'live': False}})
            poller.updated.emit({'1001': {'live': True}})
            self.assertEqual(send.call_count, 5)
            host.settings['notice_windows_recording'] = False
            poller.updated.emit({'fixture:2': {'live': False}})
            poller.updated.emit({'fixture:2': {'live': True}})
            self.assertEqual(send.call_count, 5)

    def test_windows_recording_update_preserves_tag_and_suppresses_second_popup(self):
        from ddm import windows_recording_notifications as windows

        with TemporaryDirectory() as directory, patch.object(windows.subprocess, 'run') as launch, \
                patch.object(windows.subprocess, 'CREATE_NO_WINDOW', 0, create=True):
            avatar = Path(directory, '头像 & 测试.png').resolve()
            avatar.touch()
            with patch('ddm.images.room_avatar_path', return_value=str(avatar)) as cached:
                windows._send('开播 · 已开启自动录制', '示例主播', room_id='fixture:2',
                              room_title='今晚 <游戏> & 聊天', tag='same-opening', suppress_popup=True)
            cached.assert_called_once_with('fixture:2')
            payload = json.loads(b64decode(launch.call_args.kwargs['env']['DDM_RECORDING_TOAST']))
            toast = fromstring(payload['xml'])
            self.assertEqual([node.text for node in toast.iter('text')],
                             ['开播 · 已开启自动录制', '示例主播', '今晚 <游戏> & 聊天'])
            image = toast.find('visual/binding/image')
            self.assertEqual(image.get('src'), avatar.as_uri())
            self.assertEqual(image.get('placement'), 'appLogoOverride')
            self.assertEqual(image.get('hint-crop'), 'circle')
            avatar.unlink()
            fallback = fromstring(windows.toast_xml('示例主播 开播了', '   ', avatar_path=avatar))
            self.assertEqual([node.text for node in fallback.iter('text')], ['示例主播 开播了'])
            self.assertIsNone(fallback.find('visual/binding/image'))
        self.assertEqual(payload['tag'], 'same-opening')
        self.assertIs(payload['suppressPopup'], True)

    def test_repeated_refresh_queues_one_round_and_old_ready_cannot_stop_it(self):
        host = Host([{'room_id': '1001'}])
        host.refresh_status()
        first = host._poller
        host.refresh_status()
        self.assertFalse(host._refresh_queued)
        for _ in range(5):
            host.refresh_status(force=True)
        self.assertEqual(len(Poller.instances), 1)
        self.assertTrue(host._refresh_queued)
        first.status_summary = {'returned': 1}
        first.finish()
        current = host._poller
        self.assertEqual(host.room_status.last_poll, {'returned': 1})
        self.assertIsNot(current, first)
        self.assertEqual(len(Poller.instances), 2)
        self.assertTrue(first.deleted and host._startup_status_complete)
        self.assertFalse(host._refresh_queued)
        host.sidebar.set_refreshing.reset_mock()
        first.status_ready.emit()
        host.sidebar.set_refreshing.assert_not_called()
        current.status_ready.emit()
        host.sidebar.set_refreshing.assert_called_once_with(False)
        self.assertTrue(current.running)

    def test_replaced_room_not_in_running_poll_queues_only_one_new_round(self):
        from ddm.room_status import query_unknown_status
        tile = SimpleNamespace(room=dict(room_id='1001', live_known=False, live=False),
                               set_cover=Mock(), set_status=Mock())
        host = Host(tiles=[tile])
        host.refresh_status()
        first = host._poller
        tile.room = dict(room_id='1002', live_known=False, live=False)
        for _ in range(2):
            self.assertTrue(query_unknown_status(host, tile))
        self.assertTrue(host._refresh_queued)
        first.status_ready.emit()
        first.finish()
        self.assertEqual(len(Poller.instances), 2)
        self.assertEqual(host._poller.room_ids, ['1002'])
        first.status_ready.emit()
        tile.set_status.assert_called_with('正在查询开播状态')
        tile.room = dict(room_id='1003', live_known=True, live=True)
        tile.set_status.reset_mock()
        host._poller.status_ready.emit()
        host._poller.finish()
        tile.set_status.assert_not_called()
        self.assertFalse(query_unknown_status(host, tile))

    def test_stale_finished_deletes_only_its_sender(self):
        host = Host([{'room_id': '1001'}])
        host.refresh_status()
        current = host._poller
        stale = Poller(['old'], host)
        host._refresh_queued = True
        host.room_status.status_finished(stale)
        self.assertTrue(stale.deleted)
        self.assertIs(host._poller, current)
        self.assertFalse(current.deleted)
        self.assertTrue(host._refresh_queued)
        host.sidebar.set_refreshing.assert_not_called()

    def test_stats_filters_sources_and_updates_only_nonempty_watched_text(self):
        tiles = [SimpleNamespace(room={'room_id': rid, 'live': live}, set_watched=Mock())
                 for rid, live in (('1001', True), ('1002', False), ('douyu:3', True), ('', True))]
        host = Host(tiles=tiles)
        host.room_status.refresh_stats(Poller)
        poller = host._stats_poller
        self.assertEqual(poller.room_ids, ['1001'])
        self.assertIs(poller.parent, host)
        host.room_status.refresh_stats(Poller)
        self.assertEqual(len(Poller.instances), 1)
        poller.updated.emit({'1001': {'online_text': '123'}, '1002': {'online_text': ''}})
        tiles[0].set_watched.assert_called_once_with('123')
        tiles[1].set_watched.assert_not_called()
        stale = Poller(['old'], host)
        host.room_status.stats_finished(stale)
        self.assertIs(host._stats_poller, poller)
        self.assertTrue(stale.deleted)
        poller.finish()
        self.assertIsNone(host._stats_poller)
        self.assertTrue(poller.deleted)

    def test_closing_blocks_new_requests_and_discards_finished_round_without_requeue(self):
        host = Host([{'room_id': '1001'}])
        host.refresh_status()
        current = host._poller
        host._closing = host._refresh_queued = True
        current.finish()
        self.assertIsNone(host._poller)
        self.assertTrue(current.deleted)
        host.refresh_status(force=True)
        host.room_status.refresh_stats(Poller)
        self.assertEqual(len(Poller.instances), 1)
        host.sidebar.set_refreshing.assert_not_called()

    def test_closing_discards_queued_poll_results(self):
        tile = Mock(room={'room_id': '1001'})
        host = Host(tiles=[tile])
        host._closing = True
        host.room_status.apply_stats({'1001': {'online_text': '123'}})
        host.room_status.apply_status({'1001': {'live': True}})
        host.room_status.status_failed('timeout')
        tile.set_watched.assert_not_called()
        host.sidebar.count_label.setText.assert_not_called()

    def test_destroyed_worker_reference_is_replaced(self):
        host = Host([{'room_id': '1001'}])
        deleted = Mock()
        deleted.isRunning.side_effect = RuntimeError('deleted fixture')
        host._poller = deleted
        host.refresh_status()
        self.assertIsNot(host._poller, deleted)
        self.assertTrue(host._poller.running)

    def test_verification_only_resumes_after_explicit_confirmation(self):
        from PySide6.QtWidgets import QMessageBox
        from ddm import bili_request_policy as limits
        from ddm import room_status
        host = Host()
        with patch.object(limits, 'policy', limits.RequestPolicy()), patch.object(
                room_status, 'policy', limits.policy):
            with self.assertRaises(limits.RequestPaused):
                limits.policy.inspect('intimacy', payload={'v_voucher': 'fixture'})
            for answer in (QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes):
                with patch.object(QMessageBox, 'question', return_value=answer):
                    host.room_status.refresh_follow()
                self.assertEqual(limits.policy.verification_required(), answer == QMessageBox.StandardButton.No)

    def test_empty_follow_refresh_restores_feedback_and_failure_is_visible(self):
        host = Host()
        host.bili_intimacy = Mock()
        host.room_status.refresh_follow()
        host.bili_intimacy.refresh_queue.assert_called_once_with()
        host.sidebar.refresh_frequent_order.assert_called_once_with()
        host.load_room_avatars.assert_called_once_with()
        host.refresh_status.assert_called_once_with(force=True)
        self.assertEqual([call.args[0] for call in host.sidebar.set_refreshing.call_args_list], [True, False])
        self.assertEqual(Poller.instances, [])
        host.room_status.status_failed('fixture')
        host.sidebar.count_label.setText.assert_called_once_with('状态刷新失败 · 点击重试')

    def test_unchanged_live_status_skips_sidebar_resort_and_sync_work(self):
        room = {'room_id': '1001', 'live': True, 'live_known': True}
        item = Mock(room=room, set_title=Mock(), set_uname=Mock())
        item.set_live = Mock(side_effect=lambda value: room.update(live=value))
        item_was_live = room['live']
        host = Host(rooms=[room])
        host.sidebar._items = [item]
        host.sidebar._folder_pending = set()
        host.sidebar.resort = Mock()
        host._sync_replay_scope = Mock()
        host.sync_danmaku = Mock()
        host._load_room_banners = Mock()
        host._startup_status_complete = True
        host.settings = {}
        host.hover_preview = SimpleNamespace(_room_id=lambda: '', cancel=Mock())
        host._status_avatar_loader = None
        host._aside_cover_loader = None
        host._start_avatar_loader = Mock()
        host.room_status.apply_status({'1001': {
            'live': item_was_live, 'title': '', 'uname': '', 'live_known': True,
        }})
        host.sidebar.resort.assert_not_called()
        host._sync_replay_scope.assert_not_called()
        host.sync_danmaku.assert_not_called()
        host.room_status.apply_status({'1001': {
            'live': False, 'title': '', 'uname': '', 'live_known': True,
        }})
        host.sidebar.resort.assert_called_once_with()
        host._sync_replay_scope.assert_called_once_with()
        host.sync_danmaku.assert_called_once_with()

    def test_wall_only_live_status_change_keeps_sync_work(self):
        sidebar_room = {'room_id': '1001', 'live': True, 'live_known': True}
        wall_room = {'room_id': '2002', 'live': True, 'live_known': True}
        item = Mock(room=sidebar_room, set_title=Mock(), set_uname=Mock())
        tile = Mock(room=wall_room, _status_text='直播中',
                    set_live=Mock(side_effect=lambda value, *_: wall_room.update(live=value)),
                    set_uname_title=Mock(), set_status=Mock(),
                    start_elapsed_timer=Mock())
        host = Host(rooms=[sidebar_room], tiles=[tile])
        host.sidebar._items = [item]
        host.sidebar._folder_pending = set()
        host.sidebar.resort = Mock()
        host._sync_replay_scope = Mock()
        host.sync_danmaku = Mock()
        host._offline_tile = Mock()
        host.players = {}
        host._resolvers = {}
        host._retry_timers = {}
        host.plugins.emit = Mock()
        host._load_room_banners = Mock()
        host._startup_status_complete = True
        host.settings = {}
        host.hover_preview = SimpleNamespace(_room_id=lambda: '', cancel=Mock())
        host._status_avatar_loader = None
        host._aside_cover_loader = None
        host._start_avatar_loader = Mock()
        host.room_status.apply_status({'2002': {
            'live': False, 'viewers': '', 'title': '', 'uname': '', 'live_known': True,
            'uid': 5678,
        }})
        self.assertEqual(wall_room['uid'], 5678)
        host.sidebar.resort.assert_called_once_with()
        host._sync_replay_scope.assert_called_once_with()
        host.sync_danmaku.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
