"""Offline regressions for Bilibili cooldown, in-flight lookup reuse and playback."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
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
        host = Mock()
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
        with patch.object(bili.requests, "post", return_value=response({"code": -412})) as post:
            with self.assertRaises(limits.RequestPaused):
                bili._faces_by_room(list(range(1, 251)))
            post.assert_called_once()
            with self.assertRaises(limits.RequestPaused):
                bili._live_by_uids([8000])
            post.assert_called_once()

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
