"""Offline checks for weekly windows, folder inheritance and recording ownership."""
from datetime import datetime
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from ddm.app_notices import AppNotices
from ddm.auto_recording import AutoRecording
from ddm.follow_folders import normalize_folders
from ddm.recording_schedule import normalize_schedule, window_at_or_after


def at(day, hour, minute=0):
    return datetime(2026, 11, day, hour, minute)


class Recorder:
    def __init__(self):
        self.sessions = {}
        self.started = []
        self.stopped = []

    def background_directory(self, _mode):
        return ''

    def start_background(self, tile):
        self.started.append(tile)
        self.sessions[tile] = SimpleNamespace(tile=tile, room_id=tile.room['room_id'],
                                              recording=True, stopping=False, recording_started_at=1)
        return True

    def stop(self, tile, **kwargs):
        self.sessions.pop(tile)
        self.stopped.append((tile, kwargs))


class RecordingScheduleTests(unittest.TestCase):
    def setUp(self):
        self.recorder = Recorder()
        rooms = [{'room_id': '1001', 'uname': '计划主播'}, {'room_id': '1002', 'uname': '例外主播'}]
        folders = normalize_folders([
            {'id': 'event', 'name': '赛事', 'rooms': ['1001', '1002'],
             'recording_schedule': [[4, 23 * 60, 60], [5, 60, 75], [5, 120, 150]]},
            {'id': 'smart', 'name': '直播中', 'type': 'smart',
             'rule': {'display': 'move', 'status': 'live'},
             'recording_schedule': [[0, 0, 60]]},
        ])
        self.assertNotIn('recording_schedule', folders[1])
        self.refreshes = []
        self.host = SimpleNamespace(
            settings={'streamer_defaults': {'1002': {'recording_policy': 'off'}}},
            sidebar=SimpleNamespace(rooms=lambda: rooms, folders=folders),
            recorder=self.recorder, _closing=False, _pending_capture={},
            refresh_status=lambda **options: self.refreshes.append(options))
        self.auto = AutoRecording(self.host)

    def test_cross_midnight_merges_adjoining_windows_and_finds_next_week(self):
        schedule = normalize_schedule([[5, 60, 75], [4, 1380, 60], [4, 1380, 60], [5, 500, 500]])
        self.assertEqual(len(schedule), 2)
        self.assertEqual(window_at_or_after(schedule, at(28, 0, 40)), (at(27, 23), at(28, 1, 15)))
        self.assertEqual(window_at_or_after(schedule, at(28, 1, 15))[0], datetime(2026, 12, 4, 23))
        all_days = normalize_schedule([(day, start, end) for day in range(7)
                                       for start, end in ((0, 720), (720, 0))])
        self.assertEqual(window_at_or_after(all_days, at(28, 3)), (datetime.min, datetime.max))

    def test_inherited_plan_startup_cross_midnight_and_second_window_without_rebroadcast(self):
        live = {room_id: {'live': True, 'live_start_ts': 10} for room_id in ('1001', '1002')}
        self.auto.apply_status(live, now=at(27, 22))
        self.assertFalse(self.recorder.started)
        self.auto.tick(now=at(27, 23))
        self.assertEqual(self.refreshes, [{'force': True}])
        self.auto.apply_status(live, now=at(28, 0))
        first, = self.recorder.started
        self.assertEqual(first.room['room_id'], '1001')
        self.assertEqual(first.scheduled_end, at(28, 1, 15))
        self.auto.apply_status({'1001': {'live_known': False, 'live': False}}, now=at(28, 1))
        self.assertIn(first, self.recorder.sessions)
        self.auto.tick(now=at(28, 1, 15))
        self.assertTrue(first.schedule_completed)
        self.assertEqual(self.recorder.stopped, [(first, {})])
        self.auto.apply_status(live, now=at(28, 2))
        self.assertEqual(len(self.recorder.started), 2)

    def test_manual_recording_is_preserved_and_confirmed_rebroadcast_can_restart(self):
        manual = object()
        self.recorder.sessions[manual] = SimpleNamespace(tile=manual, room_id='1001', recording=True, stopping=False)
        live = {'1001': {'live': True, 'live_start_ts': 10}}
        self.auto.apply_status(live, now=at(27, 23))
        self.auto.tick(now=at(28, 1, 15))
        self.assertIn(manual, self.recorder.sessions)
        self.assertFalse(self.recorder.started)
        self.recorder.sessions.pop(manual)
        self.auto.apply_status({'1001': {'live': False}}, now=at(28, 2))
        self.assertFalse(self.recorder.started)
        self.auto.apply_status(live, now=at(28, 2, 4))
        first, = self.recorder.started
        self.auto.apply_status({'1001': {'live': False}}, now=at(28, 2, 5))
        self.assertEqual(self.recorder.stopped, [(first, {'confirmed_offline': True})])
        self.auto.apply_status(live, now=at(28, 2, 6))
        self.assertEqual(len(self.recorder.started), 2)
        self.host.settings['streamer_defaults']['1001'] = {'monitor_live': False}
        self.auto.tick(now=at(28, 2, 7), config_changed=True)
        self.assertIn(self.recorder.started[-1], self.recorder.sessions)
        self.auto.tick(now=at(28, 2, 30))
        self.assertFalse(self.recorder.sessions)

    def test_scheduled_windows_notification_has_its_own_tag(self):
        notices = AppNotices(self.host)
        self.host.settings.update(notice_windows_recording=True,
                                  streamer_defaults={'1001': {'windows_recording_notice': True}})
        notices._windows_live['1001'] = True, 'old-live-reminder'
        room = {'room_id': '1001', 'scheduled_recording': True}
        with patch('ddm.windows_recording_notifications.send_recording_notification') as send:
            notices.background_recording_transition('started', room)
            self.assertIsNone(send.call_args.kwargs['tag'])
            self.assertFalse(send.call_args.kwargs['suppress_popup'])
            notices.background_recording_transition('stopped_schedule', room)
            self.assertIn('时段已结束', send.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
