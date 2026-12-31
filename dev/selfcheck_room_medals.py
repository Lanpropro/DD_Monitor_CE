"""Offline checks for the shared live medal catalog, panel reads and explicit actions."""
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QObject
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from ddm import bili, bili_intimacy as api, bili_intimacy_service as service
from ddm.room_medals import RoomMedals


APP = QApplication.instance() or QApplication([])
COOKIES = {'SESSDATA': 'fixture', 'bili_jct': 'test'}


def medal(i):
    return dict(medal={'medal_id': i, 'target_id': 100 + i, 'medal_name': f'徽章{i}',
                       'level': 4, 'is_lighted': 0, 'intimacy': 100, 'next_intimacy': 200,
                       'today_feed': 0, 'day_limit': 300, 'medal_color_start': 0xC084FC},
                anchor_info={'nick_name': f'主播{i}'}, room_info={'room_id': i})


def panel():
    return {'code': 0, 'data': {'list': [medal(2)], 'special_list': [medal(1)],
                                'wearing': medal(1), 'total_number': 2,
                                'page_info': {'current_page': 1, 'total_page': 1}}}


class RoomMedalTests(unittest.TestCase):
    def setUp(self):
        self.cookies = dict(COOKIES)
        self.enterContext(patch.object(bili, '_cookies', side_effect=self.cookies.copy))
        self.request = self.enterContext(patch.object(api, 'request_json', return_value=panel()))
        self.read = self.enterContext(patch.object(service, 'fetch_progress', return_value=api.parse_medal_info({
            'is_lighted': False, 'today_feed': 22,
            'task_info': [{'jump_type': 'like', 'title': '点赞 30 次', 'is_done': False}]})))
        self.like = self.enterContext(patch.object(service, 'send_likes'))
        self.enterContext(patch.object(bili, 'my_uid', return_value=12))
        host = self.host = QObject()
        host._platform_info_running = set()
        host._closing = False
        self.rooms = [{'room_id': '1', 'uid': 101, 'live': True}]
        host.sidebar = SimpleNamespace(rooms=lambda: self.rooms)
        self.tasks = host.bili_intimacy = service.BiliIntimacyService(host)
        self.medals = RoomMedals(host)

    def until(self, check):
        end = time.monotonic() + 4
        while not check() and time.monotonic() < end:
            APP.processEvents()
            QTest.qWait(5)
        self.assertTrue(check())

    def tearDown(self):
        self.until(lambda: not self.host._platform_info_running)
        self.medals.shutdown()
        self.tasks.configure(False)
        self.host.deleteLater()
        APP.processEvents()

    def opened(self):
        self.medals.detail('1')
        self.until(lambda: not self.medals.busy)
        return self.medals.lookup('1')

    def test_shared_read_and_stale_credentials(self):
        self.medals.ensure()
        self.medals.ensure()
        self.until(lambda: not self.medals.busy)
        self.medals.ensure()
        self.request.assert_called_once()
        self.assertEqual(len(self.medals.all_medals()), 2)
        self.assertEqual(self.medals.worn()['id'], 1)
        self.assertEqual(self.medals.lookup('999', 101)['today'], 0)
        self.assertEqual(self.medals.lookup('1', 999), {})
        self.assertEqual(self.medals.lookup('plugin:1', 101), {})
        self.cookies.clear()
        self.assertEqual(self.medals.lookup('1'), {})
        self.medals.ensure()
        self.request.assert_called_once()
        self.assertEqual(self.medals.all_medals(), [])

    def test_refreshing_same_account_releases_busy_state_and_publishes_changes(self):
        self.medals.ensure()
        self.until(lambda: not self.medals.busy)
        latest = panel()
        latest['data']['list'][0]['medal']['level'] = 7
        self.request.return_value = latest
        updates = []
        self.medals.changed.connect(lambda: updates.append(self.medals.lookup('2')['level']))
        self.medals.ensure(refresh=True)
        self.until(lambda: not self.host._platform_info_running)
        self.assertFalse(self.medals.busy)
        self.assertEqual(updates, [7])

    def test_guard_belongs_to_the_account_medal_for_this_anchor(self):
        data = self.request.return_value['data']
        data['special_list'][0]['medal']['guard_level'] = '3'
        data['list'][0]['room_info']['guard_level'] = 1
        data['list'][0]['anchor_info']['guard_level'] = 2
        self.assertEqual(self.opened()['guard'], 3)
        self.assertEqual(self.medals.worn()['guard'], 3)
        self.assertEqual(self.medals.lookup('2', 102)['guard'], 0)
        self.assertEqual(self.medals.lookup('1', 999), {})
        self.request.assert_called_once()
        data['special_list'][0]['medal']['guard_level'] = 0
        data['list'][0]['medal']['guard_level'] = 2
        self.medals.ensure(refresh=True)
        self.until(lambda: not self.medals.busy)
        self.assertEqual(self.medals.lookup('1')['guard'], 0)
        self.assertEqual(self.medals.lookup('2')['guard'], 2)

    def test_unknown_guard_values_do_not_grant_an_icon(self):
        index = api.MedalIndex({'101': False}, {})
        for value in (True, -1, 4, '9', 'invalid', None):
            index.remember('101', '1', dict(medal(1)['medal'], guard_level=value), '')
            self.assertEqual(index.records['101']['guard'], 0, value)

    def test_read_without_reports_cannot_trigger_a_like(self):
        item = self.opened()
        self.assertEqual((item['today'], item['current'], item['next'], item['limit']), (22, 100, 200, 300))
        self.assertEqual(item['likes'], 30)
        self.assertFalse(item['like_enabled'])
        self.medals.like('1')
        self.like.assert_not_called()
        self.medals.close_detail()
        self.assertFalse(self.tasks.timer.isActive())

    def test_only_explicit_live_like_uses_shared_worker(self):
        self.tasks.configure(True)
        item = self.opened()
        self.assertTrue(item['like_enabled'])
        self.medals.like('2')
        self.rooms[0]['live'] = False
        self.medals.like('1')
        self.like.assert_not_called()
        self.rooms[0]['live'] = True
        self.medals.like('1')
        self.medals.like('1')
        self.until(lambda: not self.medals.busy)
        self.like.assert_called_once_with('1', 101, 12, 'test', 30, COOKIES)
        self.assertFalse(self.medals.lookup('1')['lighted'])

    def test_wear_validates_choice_and_result(self):
        self.opened()
        self.request.reset_mock()
        self.request.return_value = {'code': 0, 'data': {}}
        for key in (0, True, 1, 99):
            self.medals.wear(key)
        self.request.assert_not_called()
        self.medals.wear(2)
        self.medals.wear(2)
        self.until(lambda: not self.medals.busy)
        self.request.assert_called_once()
        call = self.request.call_args
        self.assertTrue(call.args[2].endswith('/fansMedal/wear'))
        self.assertEqual(call.kwargs['data'], dict(medal_id=2, csrf='test', csrf_token='test'))
        self.assertFalse(call.kwargs['allow_redirects'])
        self.assertEqual(self.medals.worn()['id'], 2)
        self.request.return_value = {'code': -111}
        self.medals.wear(1)
        self.until(lambda: not self.medals.busy)
        self.assertIn('校验', self.medals.error)
        self.assertEqual(self.medals.worn()['id'], 2)
        self.assertEqual(self.request.call_count, 2)

    def test_two_rooms_and_manual_wear_share_one_send_lock(self):
        self.opened()
        wear = self.tasks.medals.wear
        log = []
        started = Event()

        def second_room():
            started.set()
            with wear.for_send('1', 101, COOKIES, lambda: True):
                log.append('send 1')

        def record(mid, cookies, **kwargs):
            log.append(f'wear {mid}')

        with patch.object(api, 'wear_medal', side_effect=record), ThreadPoolExecutor(1) as pool:
            with wear.for_send('2', 102, COOKIES, lambda: True):
                pending = pool.submit(second_room)
                self.assertTrue(started.wait(2))
                self.assertTrue(wear.lock.locked())
                log.append('send 2')
            pending.result(timeout=3)
            with wear.for_send('1', 101, COOKIES, lambda: True):
                self.medals.wear(2)
                log.append('send 1')
            self.until(lambda: not self.medals.busy)
        self.assertEqual(log, ['wear 2', 'send 2', 'wear 1', 'send 1', 'send 1', 'wear 2'])
        self.assertEqual(self.medals.worn()['id'], 2)

    def test_auto_wear_rechecks_context_and_never_uses_unknown_medal_id(self):
        self.opened()
        guard = self.tasks.medals.wear.for_send
        cancelled = Event()
        with patch.object(api, 'wear_medal', side_effect=lambda *a, **kw: cancelled.set()) as wear:
            with self.assertRaisesRegex(ValueError, '未发送'):
                with guard('2', 102, dict(COOKIES, buvid3='new'), lambda: not cancelled.is_set()):
                    self.fail('cancelled during wear')
            self.assertEqual(self.medals.worn()['id'], 2)
            self.tasks.medals.rooms.records['101']['id'] = 0
            with self.assertRaisesRegex(ValueError, '编号'):
                with guard('1', 101, COOKIES, lambda: True):
                    self.fail('incomplete medal')
            self.cookies['SESSDATA'] = 'other'
            with self.assertRaisesRegex(ValueError, '登录状态'):
                with guard('2', 102, COOKIES, lambda: True):
                    self.fail('stale credentials')
            wear.assert_called_once()

    def test_failed_refresh_blocks_send_even_with_previous_display(self):
        self.opened()
        self.request.side_effect = TimeoutError()
        self.medals.ensure(refresh=True)
        self.until(lambda: not self.medals.busy)
        self.assertTrue(self.medals.worn())
        results = []
        self.medals.prepare_send(lambda **result: results.append(result))
        self.assertIn('未发送', results[0]['error'])

    def test_change_while_waiting_for_network_slot_prevents_wear_post(self):
        self.opened()
        def admitted(_group, submit, url, **kwargs):
            self.cookies['SESSDATA'] = 'other'
            return submit(url, **kwargs)
        self.request.side_effect = admitted
        with patch.object(api.requests, 'post') as post, self.assertRaisesRegex(ValueError, '登录状态'):
            with self.tasks.medals.wear.for_send('2', 102, COOKIES, lambda: True):
                self.fail('changed account while waiting for network')
        post.assert_not_called()

    def test_changed_account_cannot_apply_stale_action(self):
        self.opened()
        self.cookies['SESSDATA'] = 'different'
        self.medals.wear(2)
        self.medals.like('1')
        self.like.assert_not_called()
        self.request.assert_called_once()
        self.assertFalse(self.medals.worn())

    def test_switch_account_during_catalog_load(self):
        release = Event()

        def load(*args, **kwargs):
            release.wait(2)
            return panel()

        self.request.side_effect = load
        self.medals.ensure()
        self.until(lambda: self.request.called)
        self.cookies.clear()
        self.medals.ensure()
        release.set()
        self.until(lambda: not self.host._platform_info_running)
        self.assertFalse(self.medals.busy)
        self.assertEqual(self.medals.lookup('1'), {})
        self.assertIsNone(self.tasks.medals.rooms)

    def test_new_account_clears_previous_chips_before_read_finishes(self):
        self.opened()
        snapshots = []
        self.medals.changed.connect(lambda: snapshots.append(self.medals.lookup('1')))
        self.cookies['SESSDATA'] = 'next-account'
        self.medals.ensure()
        self.assertEqual(snapshots, [{}])
        self.assertTrue(self.medals.busy)
        self.assertFalse(self.medals.worn())

    def test_late_wear_result_cannot_update_new_account(self):
        self.opened()
        release = Event()
        started = Event()

        def send(*args, **kwargs):
            started.set()
            release.wait(3)

        with patch.object(api, 'wear_medal', side_effect=send) as submitted:
            self.medals.wear(2)
            self.until(started.is_set)
            self.cookies['SESSDATA'] = 'next-account'
            self.medals.ensure()
            self.until(lambda: not self.medals.busy)
            release.set()
            self.until(lambda: not self.host._platform_info_running)
            self.assertEqual(self.medals.worn()['id'], 1)
            self.assertFalse(self.medals.message)
            submitted.assert_called_once()

    def test_switch_rooms_during_detail_read_does_not_replace_active_detail(self):
        release = Event()

        def fetch(uid, cookies):
            if uid == 101:
                release.wait(2)
            return api.parse_medal_info({'is_lighted': uid == 102, 'today_feed': uid})

        self.read.side_effect = fetch
        self.medals.detail('1')
        self.until(lambda: self.read.called)
        self.medals.detail('2')
        self.until(lambda: not self.medals.busy)
        release.set()
        self.until(lambda: not self.tasks._jobs)
        self.assertTrue(self.tasks.medals.rooms.lighted('2', 102))
        self.assertEqual(self.medals.lookup('2')['today'], 102)
        self.assertEqual(self.medals.lookup('1')['today'], 0)
        self.medals.close_detail()
        self.assertFalse(self.tasks.timer.isActive())

    def test_close_then_sign_out_while_loading_stops_detail_timer(self):
        release = Event()
        self.read.side_effect = lambda *_: release.wait(2)
        self.medals.detail('1')
        self.until(lambda: self.read.called)
        self.medals.close_detail()
        self.cookies.clear()
        self.medals.ensure()
        release.set()
        self.until(lambda: not self.tasks.timer.isActive())
        self.assertEqual(self.tasks.entries, {})
        self.assertEqual(self.medals.all_medals(), [])

    def test_panel_reuses_existing_progress_and_leaves_reporting_timer_running(self):
        self.tasks.configure(True)
        self.opened()
        self.medals.close_detail()
        self.medals.detail('1')
        self.read.assert_called_once()
        self.medals.close_detail()
        self.assertTrue(self.tasks.timer.isActive())
        self.like.assert_not_called()

    def test_legacy_medals_use_the_same_fields(self):
        item = dict(medal(2)['medal'], status=1, roomid=2, target_name='主播', guard_level=1)
        self.request.side_effect = [{'code': 0, 'data': {}}, {'code': 0, 'data': {
            'items': [item], 'page_info': {'total_page': 1, 'cur_page': 1}}}]
        self.medals.ensure()
        self.until(lambda: not self.medals.busy)
        self.assertEqual(self.medals.lookup('2')['name'], '徽章2')
        self.assertEqual(self.medals.lookup('2')['guard'], 1)
        self.assertEqual(self.medals.worn()['uname'], '主播')


if __name__ == '__main__':
    unittest.main()
