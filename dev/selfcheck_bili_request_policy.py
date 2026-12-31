"""Offline regressions for Bilibili cooldown, in-flight lookup reuse and playback."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
import json
import sys
from threading import Event
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ddm import bili, bili_request_policy as limits, bili_room_cache
from ddm import room_status


def response(payload, status=200, headers=None):
    return Mock(status_code=status, headers=headers or {}, json=lambda: payload)


class RequestPolicyTests(unittest.TestCase):
    def setUp(self):
        self.patches = ExitStack()
        self.addCleanup(self.patches.close)
        self.now = 100.0
        self.policy = limits.RequestPolicy()
        self.patches.enter_context(patch.object(limits, "policy", self.policy))
        self.patches.enter_context(patch.object(bili, "policy", self.policy))
        self.patches.enter_context(patch.object(room_status, "policy", self.policy))
        self.patches.enter_context(patch.object(limits, "time", SimpleNamespace(
            monotonic=lambda: self.now, time=lambda: 1000, sleep=time.sleep)))
        self.patches.enter_context(patch.object(bili_room_cache, "faces", bili_room_cache.RoomMetadataCache(30)))

    def test_danmaku_denial_stops_fallback_and_nine_rooms_during_cooldown(self):
        def fetch(url, **kwargs):
            if url.endswith("/room_init"):
                return response({"code": 0, "data": {"room_id": kwargs["params"]["id"]}})
            if url.endswith("/getDanmuInfo"):
                return response({"code": -352})
            self.fail("Request should have stopped before the legacy endpoint")

        with patch.object(bili, "_wbi_key", return_value="fixture-key"), \
                patch.object(bili.requests, "get", side_effect=fetch) as get:
            with self.assertRaisesRegex(limits.RequestPaused, "-352"):
                bili.danmaku_conf("1", cookies={"buvid3": "test"})
            self.assertEqual(get.call_count, 2)
            with ThreadPoolExecutor(max_workers=9) as pool:
                blocked = [pool.submit(bili.danmaku_conf, str(n), cookies={"buvid3": "test"})
                           for n in range(1, 10)]
                for task in blocked:
                    with self.assertRaises(limits.RequestPaused):
                        task.result(timeout=2)
            self.assertEqual(get.call_count, 2)

    def test_retry_after_only_one_probe_and_other_group_keeps_running(self):
        waiting, release = Event(), Event()
        retry_date = format_datetime(datetime.fromtimestamp(1005, timezone.utc), usegmt=True)
        denied = response({}, 429, {"Retry-After": retry_date})
        denied.json = Mock(side_effect=ValueError("HTML response"))

        def reply(*args, **kwargs):
            waiting.set()
            self.assertTrue(release.wait(3), "Recovery probe was not released")
            return response({"code": 0})

        send = Mock(side_effect=[denied, response({"code": 0})])
        with self.assertRaises(limits.RequestPaused) as caught:
            limits.request_json("rooms", send, "https://test.invalid")
        self.assertEqual(caught.exception.remaining, 5)
        self.assertEqual(limits.request_json("streams", send, "https://test.invalid"), {"code": 0})
        self.now += 4
        with self.assertRaises(limits.RequestPaused):
            limits.request_json("rooms", send, "https://test.invalid")
        self.assertEqual(send.call_count, 2)
        self.now += 1
        probe = Mock(side_effect=reply)
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(limits.request_json, "rooms", probe, "https://test.invalid")
            try:
                self.assertTrue(waiting.wait(2))
                with self.assertRaises(limits.RequestPaused):
                    limits.request_json("rooms", probe, "https://test.invalid")
                self.assertEqual(probe.call_count, 1)
            finally:
                release.set()
            self.assertEqual(first.result(timeout=2), {"code": 0})
        self.assertEqual(limits.request_json("rooms", probe, "https://test.invalid"), {"code": 0})

    def test_only_one_danmaku_recovery_can_prepare_api_prerequisites(self):
        preparing, release = Event(), Event()
        with self.assertRaises(limits.RequestPaused):
            self.policy.inspect("danmaku", 412)
        self.now += 61

        def fetch(*args):
            preparing.set()
            self.assertTrue(release.wait(3))
            return (123, "fixture-token", [], 456)

        with patch.object(bili, "_lookup_danmaku_conf", side_effect=fetch) as lookup, \
                ThreadPoolExecutor(2) as pool:
            first = pool.submit(bili.danmaku_conf, "123", cookies={"buvid3": "test"})
            try:
                self.assertTrue(preparing.wait(2))
                with self.assertRaises(limits.RequestPaused):
                    bili.danmaku_conf("124", cookies={"buvid3": "test"})
                self.assertEqual(lookup.call_count, 1)
            finally:
                release.set()
            self.assertEqual(first.result(timeout=2)[0], 123)

    def test_first_challenge_is_scoped_to_one_confirmation_and_redacted(self):
        send = Mock(return_value=response({"code": -352, "v_voucher": "private-ticket"}))
        with self.assertLogs(limits.__name__, level="WARNING") as log:
            with self.assertRaises(limits.RequestPaused) as first:
                limits.request_json("streams", send, "https://test.invalid/room/play?token=private-query",
                                    cookies={"SESSDATA": "private-cookie"})
            with self.assertRaises(limits.RequestPaused) as other:
                self.policy.inspect("rooms", payload={"data": {"v_voucher": "second-ticket"}})
            with self.assertRaises(limits.RequestPaused) as blocked:
                self.policy.check("following")
        challenge = first.exception.verification
        self.assertEqual((challenge.group, challenge.endpoint), ("streams", "/room/play"))
        self.assertIs(challenge, other.exception.verification)
        self.assertIs(challenge, blocked.exception.verification)
        self.assertEqual(self.policy.voucher_for(challenge), "private-ticket")
        self.assertEqual(len(log.output), 1)
        for field in (challenge.endpoint, challenge.group, challenge.started):
            self.assertIn(field, log.output[0])
        self.assertNotIn("private", log.output[0] + repr(challenge))
        self.assertTrue(self.policy.resume_verified(challenge))
        self.assertFalse(self.policy.voucher_for(challenge))
        with self.assertRaises(limits.RequestPaused) as again:
            self.policy.inspect("danmaku", payload={"v_voucher": "new"}, url="AUTH_REPLY")
        self.assertFalse(self.policy.resume_verified(challenge))
        self.assertFalse(self.policy.voucher_for(challenge))
        self.assertTrue(self.policy.verification_required(), "An old page cannot acknowledge a new challenge")
        with patch.object(bili, "SESSION_DATA", "old-login"), patch.object(bili, "BILI_JCT", ""), \
                patch.object(bili, "_UID_CACHE", {"uid": None}):
            bili.set_sessdata("new-login")
        self.assertFalse(self.policy.voucher_for(again.exception.verification))
        self.assertTrue(self.policy.verification_required())
        self.policy.resume_verified(again.exception.verification)
        self.assertFalse(self.policy.verification_required())

    def test_verified_import_is_local_to_one_read_and_one_session(self):
        from ddm.bili_verification import VerifiedRead, validated_token
        for data in ({}, {"is_valid": 0, "grisk_id": "value"}, {"is_valid": 1},
                     {"is_valid": "0", "grisk_id": "value"}, {"is_valid": 1, "grisk_id": "v; x=y"}):
            self.assertFalse(validated_token(data))
        permit = VerifiedRead("test-login", validated_token({"is_valid": 1, "grisk_id": "passed-check"}))
        self.assertNotIn("passed-check", repr(permit))
        with patch.object(bili, "SESSION_DATA", "test-login"), patch.object(bili, "_UID_CACHE", {"uid": None}), \
                patch.object(bili.requests, "get") as get, patch.object(bili.requests, "post") as post:
            page = response({"code": 0, "data": {"list": [{"mid": 12, "uname": "Fixture"}], "total": 1}})
            rooms = response({"code": 0, "data": {"12": {"room_id": 42}}})
            get.side_effect = [response({"code": 0, "data": {"isLogin": True, "mid": 123}}), page, rooms, page, rooms]
            self.assertEqual(bili.follow_rooms(verified=permit)[0]["room_id"], "42")
            post.assert_not_called()
            for call in get.call_args_list:
                self.assertEqual(call.kwargs["cookies"]["x-bili-gaia-vtoken"], "passed-check")
                self.assertEqual(call.kwargs["params"]["gaia_vtoken"], "passed-check")
                self.assertFalse(call.kwargs["allow_redirects"])
            self.assertEqual(get.call_args_list[1].kwargs["params"]["vmid"], 123)
            self.assertEqual(get.call_args.kwargs["params"]["uids[]"], [12])
            bili.follow_rooms()
            self.assertNotIn("x-bili-gaia-vtoken", get.call_args.kwargs["cookies"])
            self.assertNotIn("gaia_vtoken", get.call_args.kwargs["params"])
            with patch.object(bili, "SESSION_DATA", "another-login"):
                with self.assertRaises(RuntimeError):
                    bili.follow_rooms(verified=permit)
            self.assertEqual(get.call_count, 5)

    def follow_read(self):
        from ddm import bili_follow
        clock = SimpleNamespace(monotonic=lambda: self.now,
                                sleep=lambda delay: setattr(self, 'now', self.now + delay))
        self.patches.enter_context(patch.object(bili_follow, 'time', clock))
        self.patches.enter_context(patch.object(bili, 'my_uid', return_value=42))
        return bili_follow.FollowRead()

    def test_follow_resume_same_page_and_room_batch(self):
        read = self.follow_read()
        pages, batches, progress = [], [], []
        read.progress = lambda msg, value: progress.append((msg, value))
        def get(url, **kw):
            if url.endswith('get_status_info_by_uids'):
                return lookup(url, **kw)
            page = kw['params']['pn']
            pages.append(page)
            if page == 24 and pages.count(24) <= 3:
                raise bili.requests.ReadTimeout('private-data')
            items = [dict(mid=i, uname=str(i)) for i in range((page-1)*50+1, page*50+1)]
            return response(dict(code=0, data=dict(list=items, total=1200)))
        def lookup(url, **kw):
            ids = kw['params']['uids[]']
            batches.append(ids[0])
            if ids[0] == 301 and batches.count(301) == 1:
                return response({}, 412, {'Retry-After': '3'})
            return response(dict(code=0, data={str(i): dict(room_id=i) for i in ids}))
        with patch.object(bili.requests, 'get', side_effect=get), patch.object(bili.requests, 'post', side_effect=AssertionError):
            with self.assertLogs('ddm.bili', level='WARNING') as logs:
                with self.assertRaisesRegex(RuntimeError, '第 24 页.*超时'):
                    bili.follow_rooms(read=read)
            self.assertNotIn('private-data', str(logs.output))
            self.assertEqual(pages, list(range(1, 25)) + [24, 24])
            self.assertFalse(batches)
            partial = bili.follow_rooms(read=read)
            self.assertEqual(len(partial), 1200)
            self.assertEqual(sum(bool(row['room_id']) for row in partial), 300)
            self.assertEqual(read.partial, 'HTTP 412')
            self.assertEqual(read.offset, 300)
            self.now += 4
            rooms = bili.follow_rooms(read=read)
        self.assertEqual(len(rooms), 1200)
        self.assertEqual(len({r['room_id'] for r in rooms}), 1200)
        self.assertEqual(len(pages), 27)
        self.assertEqual(batches, [*range(1, 302, 50), *range(301, 1201, 50)])
        self.assertEqual(progress[-1][1], 100)

    def test_first_denial_keeps_every_follow_without_probing_or_restarting(self):
        read = self.follow_read()
        page = response(dict(code=0, data=dict(list=[dict(mid=1, uname='test', face='img')], total=1)))
        with patch.object(bili.requests, 'get', side_effect=[page, response({}, 429), response({}, 412),
                                                           response(dict(code=0, data={}))]) as get:
            row, = bili.follow_rooms(read=read)
            self.assertEqual((row['room_id'], row['face'], read.partial), ('', 'img', 'HTTP 429'))
            self.assertEqual(bili.follow_rooms(read=read), [row])
            self.assertEqual(get.call_count, 2)
            self.now += 61
            self.assertEqual(bili.follow_rooms(read=read), [row])
            self.assertEqual(read.partial, 'HTTP 412')
            self.now += 61
            self.assertEqual(bili.follow_rooms(read=read), [])
            self.assertEqual(get.call_count, 4)

    def test_selected_follow_shares_batch_cooldown_and_validates_identity(self):
        with self.assertRaises(limits.RequestPaused):
            self.policy.inspect("live-by-uid", 412, {"Retry-After": "12"})
        wrong = response(dict(code=0, data=dict(roomStatus=1, roomid=45, uid=99)))
        valid = response(dict(code=0, data=dict(roomStatus=1, roomid=45, uid=17, liveStatus=0)))
        with patch.object(bili.requests, "get", side_effect=[wrong, valid, response({}, 412)]) as get:
            self.now += 11
            with self.assertRaises(limits.RequestPaused):
                bili.single_follow_room(17, check=Mock())
            get.assert_not_called()
            self.now += 2
            with self.assertRaises(bili.RoomLookupError):
                bili.single_follow_room(17, check=Mock())
            with self.assertRaises(bili.Cancelled):
                bili.single_follow_room(17, check=Mock(side_effect=bili.Cancelled))
            room = bili.single_follow_room(17, check=Mock())
            self.assertEqual((room["room_id"], room["live_known"], room["live"]), ("45", True, False))
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            with self.assertRaises(limits.RequestPaused):
                bili.single_follow_room(17, check=Mock())
            with self.assertRaises(limits.RequestPaused):
                bili.single_follow_room(18, check=Mock())
            self.assertEqual(get.call_count, 3)

    def test_confirmed_no_room_is_not_requeued_in_the_batch(self):
        read = self.follow_read()
        store = Mock()
        store.load_account.return_value = {"owner": "42", "pending": {"17": "folder"}}
        read.cache.store = store
        page = response(dict(code=0, data=dict(list=[dict(mid=17, uname="test")], total=1)))
        with patch.object(bili.requests, "get", side_effect=[
                page, response(dict(code=0, data=dict(roomStatus=0)))]) as get:
            self.assertEqual(bili.follow_rooms(read=read), [])
            self.assertEqual(get.call_count, 2)
            self.assertFalse(store.save.call_args.args[1]["pending"])

    def test_saved_selection_cache_isolation_and_expiry(self):
        from ddm.bili_follow_cache import FollowCache
        from ddm.bili_follow import FollowRead
        self.follow_read()
        state = {}
        store = Mock(load_account=lambda: state, save=lambda _, data: state.update(json.loads(json.dumps(data))))
        items = [dict(mid=i, uname=str(i), face='private') for i in (12, 13)]
        page = response(dict(code=0, data=dict(list=items, total=2)))
        first = FollowRead(cache=FollowCache(store), known={12: '123'})
        with patch.object(bili.requests, 'get', side_effect=[page, response({}, 412)]) as get:
            rows = bili.follow_rooms(read=first)
            self.assertEqual(get.call_args.kwargs['params']['uids[]'], [13])
            self.assertEqual(len(rows), 2)
            first.cache.confirm([rows[1]], 'folder')
        self.assertNotIn('private', str(state))
        self.now += 61
        second = FollowRead(cache=FollowCache(store))
        with patch.object(bili.requests, 'get', side_effect=[
                page, response(dict(code=0, data=dict(roomStatus=1, roomid=130, liveStatus=1))),
                response(dict(code=0, data={'12': dict(room_id=123)}))]) as get:
            resolved = bili.follow_rooms(read=second)
            self.assertTrue(get.call_args_list[1].args[0].endswith('getRoomInfoOld'))
            self.assertEqual(resolved[0]['pending_folder_id'], 'folder')
            self.assertTrue(resolved[0]['bili_checked'])
            second.cache.confirm(resolved, '')
        self.assertFalse(state['pending'])
        warm = FollowRead(cache=FollowCache(store))
        with patch.object(bili.requests, 'get', side_effect=[page, response(dict(code=0, data={
                'by_room_ids': {'123': dict(uid=12, live_status=1)}}))]) as get:
            result = bili.follow_rooms(read=warm)
            self.assertTrue(get.call_args.args[0].endswith('getRoomBaseInfo'))
            self.assertEqual((warm.cached, warm.batches), (2, 0))
            self.assertTrue(result[0]['live'])
            self.assertFalse(result[1]['live_known'])
        cache = FollowCache(store)
        cache.load(99, [12, 13])
        self.assertFalse(cache.rooms)
        state['rooms']['12'][1] -= 86401
        cache.load(42, [12, 13])
        self.assertEqual(list(cache.rooms), [13])

    def test_cached_room_owner_mismatch_never_offers_wrong_room(self):
        from ddm.bili_follow import FollowRead
        self.follow_read()
        read = FollowRead(known={12: "123"})
        page = response(dict(code=0, data=dict(list=[dict(mid=12, uname="test")], total=1)))
        with patch.object(bili.requests, "get", side_effect=[
                page, response(dict(code=0, data={"by_room_ids": {"123": dict(uid=13, live_status=1)}}))]):
            row, = bili.follow_rooms(read=read)
            self.assertEqual(row["room_id"], "")
            self.assertFalse(row["live_known"])
            self.assertNotIn(12, read.cache.rooms)

    def test_incomplete_empty_page_restarts_after_duplicates(self):
        read = self.follow_read()
        def page(start, size=50):
            items = [dict(mid=i, uname=str(i)) for i in range(start, start + size)]
            return response(dict(code=0, data=dict(list=items, total=100)))
        with patch.object(bili.requests, 'get', side_effect=[
                page(1), page(50), page(100, 0), page(1), page(51),
                response(dict(code=0, data={})), response(dict(code=0, data={}))]) as get:
            with self.assertRaisesRegex(RuntimeError, "未读取完整"):
                bili.follow_rooms(read=read)
            bili.follow_rooms(read=read)
        self.assertEqual([c.kwargs['params']['pn'] for c in get.call_args_list[:5]], [1, 2, 3, 1, 2])
        self.assertEqual(read.offset, 100)

    def test_changed_total_resets_cursor_and_background_faces_yield(self):
        read = self.follow_read()
        def page(url, **options):
            self.assertEqual(bili._faces_by_room([8]), {})
            if options['params']['pn'] == 1:
                items = [dict(mid=i, uname=str(i)) for i in range(1, 51)]
                return response(dict(code=0, data=dict(list=items, total=51)))
            return response(dict(code=0, data=dict(list=[], total=0)))
        with patch.object(bili.requests, 'get', side_effect=page), patch.object(bili.requests, 'post') as post:
            with self.assertRaisesRegex(RuntimeError, '数量已变化'):
                bili.follow_rooms(read=read)
            self.assertEqual(read.page, 1)
            self.assertEqual(read.follows, [])
            post.assert_not_called()

    def test_stale_nav_response_must_not_repopulate_uid_cache_or_challenge(self):
        def changed(url, **options):
            bili.set_sessdata("changed")
            return response(dict(code=0, data=dict(mid=99, isLogin=True), v_voucher="stale"))
        with patch.object(bili, '_UID_CACHE', {'uid': None}), patch.object(bili, 'SESSION_DATA', 'old'), \
                patch.object(bili, 'BILI_JCT', ''), patch.object(bili, '_LOGIN_REVISION', 0), \
                patch.object(bili.requests, 'get', side_effect=changed):
            with self.assertRaisesRegex(RuntimeError, '切换'):
                bili.my_uid(for_import=True)
            self.assertIsNone(bili._UID_CACHE['uid'])
            self.assertFalse(self.policy.verification_required())

    def test_follow_pause_cancellation_and_session_isolation(self):
        read = self.follow_read()
        items = [dict(mid=i, uname=str(i)) for i in range(1, 51)]
        with patch.object(bili.requests, 'get') as get, patch.object(bili.requests, 'post') as post:
            get.side_effect = [response(dict(code=0, data=dict(list=items, total=51))),
                               response({}, 412), response(dict(code=0, data=dict(list=[], total=0)))]
            read.cancelled = lambda: self.now > 101
            with self.assertRaises(bili.Cancelled):
                bili.follow_rooms(read=read)
            self.assertLess(self.now, 102)
            self.assertEqual(get.call_count, 2)
            self.now += 65
            read.cancelled = lambda: False
            with patch.object(bili, '_LOGIN_REVISION', bili._LOGIN_REVISION + 1):
                self.assertEqual(bili.follow_rooms(read=read), [])
            self.assertEqual(get.call_args.kwargs['params']['pn'], 1)
            post.assert_not_called()

    def test_follow_verification_never_auto_retries_or_swallows_room_errors(self):
        read = self.follow_read()
        page = response(dict(code=0, data=dict(list=[dict(mid=1, uname='test')], total=1)))
        with patch.object(bili.requests, 'get', side_effect=[
                page, response(dict(code=-400)), response(dict(code=-352, v_voucher='private'), 412)]) as get:
            self.assertFalse(bili.follow_rooms(read=read)[0]['room_id'])
            self.assertTrue(read.partial)
            with self.assertRaises(limits.RequestPaused) as stopped:
                bili.follow_rooms(read=read)
            self.assertIsNotNone(stopped.exception.verification)
            self.assertEqual(get.call_count, 3)

    def test_follow_errors_distinguish_expiration_from_network_and_cooldown(self):
        with patch.object(bili, "_UID_CACHE", {"uid": None}), patch.object(bili.requests, "get") as get:
            get.side_effect = bili.requests.Timeout("offline")
            with self.assertRaisesRegex(RuntimeError, "网络"):
                bili.follow_rooms()
            get.side_effect = None
            for payload in ({"code": -101}, {"code": 0, "data": {"isLogin": False}}):
                get.return_value = response(payload)
                with self.assertRaises(bili.FollowLoginRequired):
                    bili.follow_rooms()
            get.return_value = response({"code": -101, "message": "expired"})
            with self.assertRaisesRegex(bili.FollowLoginRequired, "expired"):
                bili.following(42)
            with patch.object(bili.requests, "get", return_value=response({"code": -101})):
                with self.assertRaises(bili.FollowLoginRequired):
                    bili._live_by_uids([42])
            get.return_value = response({"code": -352})
            with self.assertRaises(limits.RequestPaused) as cooldown:
                bili.follow_rooms()
            self.assertFalse(cooldown.exception.verification)
            self.assertFalse(self.policy.verification_required())

    def test_verification_blocks_all_host_api_groups_until_confirmation(self):
        send = Mock(return_value=response({"code": 0, "data": {"v_voucher": "fixture"}}))
        with self.assertRaises(limits.RequestPaused) as caught:
            limits.request_json("rooms", send, "https://test.invalid")
        self.assertTrue(caught.exception.verification)
        self.now += 1000
        with self.assertRaises(limits.RequestPaused):
            limits.request_json("streams", send, "https://test.invalid")
        send.assert_called_once()
        self.policy.resume_verified()
        send.return_value = response({"code": 0})
        self.assertEqual(limits.request_json("streams", send, "https://test.invalid"), {"code": 0})

    def test_sidebar_honors_cooldown_and_exposes_verification_confirmation(self):
        host = Mock(_closing=False)
        controller = room_status.RoomStatus(host)
        with self.assertRaises(limits.RequestPaused) as caught:
            self.policy.inspect("rooms", 412)
        controller.status_failed(str(caught.exception))
        self.assertIn("已保留上次状态", host.sidebar.count_label.setText.call_args.args[0])
        with self.assertRaises(limits.RequestPaused):
            self.policy.inspect("rooms", payload={"v_voucher": "fixture"})
        with patch.object(room_status.QMessageBox, "question",
                          return_value=room_status.QMessageBox.StandardButton.No):
            controller.refresh_follow()
        self.assertTrue(self.policy.verification_required())
        with patch.object(room_status.QMessageBox, "question",
                          return_value=room_status.QMessageBox.StandardButton.Yes):
            controller.refresh_follow()
        self.assertFalse(self.policy.verification_required())
        host.refresh_status.assert_called_with(force=True)

    def test_avatar_batch_stops_at_first_denial(self):
        with patch.object(bili.requests, "get", return_value=response({"code": -412})) as get:
            with self.assertRaises(limits.RequestPaused):
                bili._faces_by_room(list(range(1, 251)))
            get.assert_called_once()
            with self.assertRaises(limits.RequestPaused):
                bili._live_by_uids([8000])
            get.assert_called_once()

    def test_playback_does_not_try_web_after_explicit_denial(self):
        with patch.object(bili.requests, "get", return_value=response({}, 412)) as get:
            with self.assertRaises(limits.RequestPaused):
                bili.play_url("123")
            get.assert_called_once()
            self.assertIn("app-room", get.call_args.args[0])
            with self.assertRaises(limits.RequestPaused):
                bili.room_quality_options("123")
            get.assert_called_once()

    def test_already_resolved_stream_survives_optional_quality_denial(self):
        resolver = bili.StreamResolver("123", codec="hevc")
        got, failed = [], []
        resolver.resolved.connect(lambda *args: got.append(args))
        resolver.failed.connect(lambda *args: failed.append(args))
        url = "https://test.invalid/live.m3u8"
        with patch.object(bili, "play_url", return_value=(url, 10000, "hevc-hls", {})) as play, \
                patch.object(bili, "room_quality_options", side_effect=limits.RequestPaused("HTTP 412", 60)):
            resolver.run()
        play.assert_called_once()
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][1], url)
        self.assertEqual(failed, [])

    def test_identical_credential_lookup_is_joined_only_while_running(self):
        fetching, joined, release = Event(), Event(), Event()
        actual = limits.Future.result

        def fetch(*args):
            fetching.set()
            self.assertTrue(release.wait(3))
            return (123, "fixture-token", [], 456)

        def wait_for_shared(future, *args, **kwargs):
            joined.set()
            return actual(future, *args, **kwargs)

        cookies = {"buvid3": "test"}
        with patch.object(bili, "_lookup_danmaku_conf", side_effect=fetch) as lookup, \
                patch.object(limits.Future, "result", wait_for_shared), ThreadPoolExecutor(2) as pool:
            first = pool.submit(bili.danmaku_conf, "123", cookies=cookies)
            try:
                self.assertTrue(fetching.wait(2))
                second = pool.submit(bili.danmaku_conf, "123", cookies=cookies, include_owner=True)
                self.assertTrue(joined.wait(2))
                self.assertEqual(lookup.call_count, 1)
            finally:
                release.set()
            self.assertEqual(first.result(timeout=2), (123, "fixture-token", []))
            self.assertEqual(second.result(timeout=2), (123, "fixture-token", [], 456))
            bili.danmaku_conf("123", cookies=cookies)
            self.assertEqual(lookup.call_count, 2)


if __name__ == "__main__":
    unittest.main()
