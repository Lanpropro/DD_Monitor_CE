"""Offline Bilibili intimacy task parsing, service state and top-row UI checks."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QCoreApplication, QObject, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from ddm import bili
from ddm import bili_intimacy as intimacy
from ddm import bili_intimacy_service as service_module
from ddm.bili_intimacy import (
    IntimacyDanmakuTask, IntimacyError, IntimacyLikeTask, IntimacyProgress,
    IntimacyWatchTask,
    parse_medal_info, send_likes,
)
from ddm.bili_intimacy_bar import (
    CONTENT_GAP, IntimacyBar, IntimacyRowView, ROW_GAP, TEXT_PADDING,
)
from ddm.bili_intimacy_service import (
    ACTION_REFRESH_SECONDS, SHOW_REFRESH_MIN_SECONDS, RETRY_SECONDS,
    BiliIntimacyService,
    summarize_progress,
)
from ddm.playback_badges import BADGE_HEIGHT, _badge_font
from ddm.tile_widgets import Tile


COOKIES = {'SESSDATA': 'session-fixture', 'bili_jct': 'csrf-fixture',
           'buvid3': 'buvid-fixture'}


def lit_progress(current=7, limit=10, watch_current=3, watch_limit=10,
                 danmaku_current=4, danmaku_limit=10):
    return IntimacyProgress(
        is_lighted=True,
        like=IntimacyLikeTask(
            done=False, current=current, limit=limit,
            amount=max(0, limit - current) * 30),
        watch=IntimacyWatchTask(
            done=watch_current >= watch_limit,
            current=watch_current, limit=watch_limit),
        danmaku=IntimacyDanmakuTask(
            done=danmaku_current >= danmaku_limit,
            current=danmaku_current, limit=danmaku_limit),
    )


DONE_PROGRESS = IntimacyProgress(
    is_lighted=True,
    like=IntimacyLikeTask(done=True, current=10, limit=10, amount=None),
    watch=IntimacyWatchTask(done=True, current=10, limit=10),
    danmaku=IntimacyDanmakuTask(done=True, current=10, limit=10),
)
UNLIT_PROGRESS = IntimacyProgress(
    is_lighted=False,
    like=IntimacyLikeTask(done=False, current=None, limit=30, amount=30,
                          lighting=True),
    danmaku=IntimacyDanmakuTask(done=False, current=None, limit=10,
                                lighting=True),
)


class IntimacyParsingTests(unittest.TestCase):
    def test_free_limit_requires_explicit_boolean(self):
        for flag in (True, False, None, 1, 'false', 'true'):
            info = parse_medal_info({'is_lighted': True, 'reach_free_intimacy_limit': flag})
            self.assertIs(info.reach_free_intimacy_limit, flag is True)
        self.assertFalse(parse_medal_info({'is_lighted': True}).reach_free_intimacy_limit)

    def test_my_medals_reads_pages_and_preserves_unlit_members(self):
        def page(number, items):
            return dict(code=0, data=dict(items=items, page_info=dict(cur_page=number, total_page=2)))
        pages = [page(1, [dict(roomid=101, is_lighted=0)]),
                 page(2, [dict(roomid='102', is_lighted='1'), dict(roomid=0, is_lighted=1)])]
        with patch.object(intimacy, 'request_json', side_effect=pages) as request:
            self.assertEqual(intimacy._fetch_legacy_medals({'SESSDATA': 'fixture'}, lambda: False),
                             intimacy.MedalIndex({}, {'101': ('', False), '102': ('', True)}))
            self.assertEqual([call.kwargs['params']['page'] for call in request.call_args_list], [1, 2])
        with patch.object(intimacy, 'request_json', side_effect=[pages[0], dict(code=-101)]):
            with self.assertRaises(intimacy.LoginRequired):
                intimacy._fetch_legacy_medals({'SESSDATA': 'fixture'}, lambda: False)
        with patch.object(intimacy, 'request_json', return_value=dict(code=0, data={})):
            with self.assertRaises(IntimacyError):
                intimacy._fetch_legacy_medals({'SESSDATA': 'fixture'}, lambda: False)
        with patch.object(intimacy, 'request_json') as request:
            self.assertEqual(intimacy._fetch_legacy_medals({'SESSDATA': 'fixture'}, lambda: True), intimacy.MedalIndex({}, {}))
            request.assert_not_called()

    @staticmethod
    def medal_pages(count, *, last_page=None):
        items = [dict(roomid=100000+i, target_id=str(200000+i), is_lighted=i % 2)
                 for i in range(count)]
        total = (count + 9) // 10
        return [dict(code=0, data=dict(count=count, items=items[start:start+10],
                                      page_info=dict(cur_page=start//10+1, total_page=last_page or total)))
                for start in range(0, count, 10)]

    def test_large_medal_lists_read_past_page_ten_and_match_by_uid(self):
        for count in (102, 200):
            with self.subTest(count=count):
                pages = self.medal_pages(count, last_page=10)
                pages[-1]['data']['items'][0]['roomid'] = 0
                with patch.object(intimacy, 'request_json', side_effect=pages) as request:
                    medals = intimacy._fetch_legacy_medals({}, lambda: False)
                self.assertEqual([call.kwargs['params']['page'] for call in request.call_args_list],
                                 list(range(1, len(pages)+1)))
                for i in range(count):
                    self.assertEqual(medals.lighted('123', 200000+i), bool(i % 2))
                self.assertIsNone(medals.lighted('100000', 999))
                self.assertIsNone(medals.lighted('other:123', 200000))
                self.assertIs(medals.lighted('100000', None), False)

    def test_missing_page_without_count_restarts_and_cancellation_stops_fetching(self):
        pages = self.medal_pages(12)
        for page in pages:
            del page['data']['count']
        empty = dict(code=0, data=dict(items=[], page_info=dict(cur_page=1, total_page=2)))
        with patch.object(intimacy, 'request_json', side_effect=[empty, *pages]) as req:
            medals = intimacy._fetch_legacy_medals({}, lambda: False)
            self.assertEqual([call.kwargs['params']['page'] for call in req.call_args_list], [1, 1, 2])
            self.assertEqual(len(medals.by_uid), 12)
        with patch.object(intimacy, 'request_json', side_effect=pages) as req:
            medals = intimacy._fetch_legacy_medals({}, lambda: req.call_count == 1)
            self.assertFalse(medals.by_uid)
            self.assertEqual(req.call_count, 1)

    def test_duplicate_or_incomplete_medal_list_retries_only_once(self):
        for issue in ('duplicate', 'short'):
            with self.subTest(issue=issue):
                pages = self.medal_pages(102)
                tail = pages[-1]['data']['items']
                if issue == 'duplicate':
                    tail[0] = pages[-2]['data']['items'][-1]
                else:
                    tail.pop()
                with patch.object(intimacy, 'request_json', side_effect=pages + self.medal_pages(102)) as req:
                    medals = intimacy._fetch_legacy_medals({}, lambda: False)
                self.assertEqual(req.call_count, 22)
                self.assertIs(medals.lighted('100100', 200100), False)
                with patch.object(intimacy, 'request_json', side_effect=pages * 2) as req:
                    with self.assertRaisesRegex(IntimacyError, '未读取完整'):
                        intimacy._fetch_legacy_medals({}, lambda: False)
                self.assertEqual(req.call_count, 22)

    @staticmethod
    def panel_pages(count):
        items = [dict(medal=dict(target_id=80000+i, is_lighted=i % 2), room_info=dict(room_id=70000+i))
                 for i in range(count)]
        pages = []
        for start in range(0, count, 50):
            page = start // 50 + 1
            info = dict(current_page=page, total_page=(count+49)//50, has_more=True, next_page=page+1)
            batch = items[start:start+50]
            data = dict(total_number=count, page_info=info, special_list=[batch.pop(0)] if page == 1 else None,
                        list=batch)
            pages.append(dict(code=0, data=data))
        return pages

    def test_panel_combines_special_and_regular_and_stops_at_unique_total(self):
        for count in (1, 50, 99, 102, 200):
            with self.subTest(count=count):
                pages = self.panel_pages(count)
                if len(pages) > 1:
                    pages[1]['data']['special_list'] = pages[0]['data']['special_list']
                with patch.object(intimacy, 'request_json', side_effect=pages) as req:
                    index = intimacy.fetch_my_medals({}, lambda: False)
                self.assertEqual([c.kwargs['params'] for c in req.call_args_list],
                                 [dict(page=p+1, page_size=50) for p in range(len(pages))])
                self.assertTrue(all(c.args[2].endswith('/fansMedal/panel') for c in req.call_args_list))
                self.assertEqual(len(index.by_uid), count)
                self.assertEqual(len(index.by_room), count)
                self.assertIs(index.lighted('123', 80000), False)
                self.assertIs(index.lighted(str(69999+count), None), bool((count-1) % 2))

    def test_incomplete_panel_discards_partial_result_before_legacy_read(self):
        for issue in ('missing', 'duplicate', 'empty', 'null', 'wrong_page', 'changed_count', 'bad_light'):
            with self.subTest(issue=issue):
                pages = self.panel_pages(52)
                data = pages[-1]['data']
                if issue == 'missing':
                    data['list'].pop()
                elif issue == 'duplicate':
                    data['list'][0] = data['list'][1]
                elif issue == 'empty':
                    pages = [dict(code=0, data=dict(total_number=0, page_info={}, list=[]))]
                elif issue == 'null':
                    pages = [dict(code=0, data=None)]
                elif issue == 'wrong_page':
                    data['page_info']['current_page'] = 1
                elif issue == 'changed_count':
                    data['total_number'] = 51
                else:
                    data['list'][0]['medal'].pop('is_lighted')
                with patch.object(intimacy, 'request_json', side_effect=pages+self.medal_pages(2)) as req:
                    result = intimacy.fetch_my_medals({}, lambda: False)
                self.assertTrue(req.call_args.args[2].endswith('/GetMyMedals'))
                self.assertEqual(req.call_args.kwargs['params'], dict(page=1, page_size=10))
                self.assertEqual(result.by_uid, {'200000': False, '200001': True})

    def test_panel_does_not_fall_back_after_login_errors_rate_limits_or_cancellation(self):
        first = self.panel_pages(99)[0]
        for code in (-101, -111, -352, -412, 429):
            with self.subTest(code=code), patch.object(intimacy, 'request_json',
                                                       side_effect=[first, dict(code=code)]) as req:
                with self.assertRaises(intimacy.LoginRequired if code == -101 else IntimacyError):
                    intimacy.fetch_my_medals({}, lambda: False)
                self.assertEqual(req.call_count, 2)
        with patch.object(intimacy, 'request_json', return_value=first) as req:
            result = intimacy.fetch_my_medals({}, lambda: req.call_count > 0)
            self.assertFalse(result.by_uid)
            self.assertEqual(req.call_count, 1)

    def test_watch_duration_parses_minutes_not_rounds(self):
        for title, expected in [('观看直播满 8 分钟', 8), ('每日 5 轮', 15), ('0分钟', 15)]:
            info = parse_medal_info({'is_lighted': 1, 'task_info': [
                {'jump_type': 'watchLive', 'title': title, 'sub_title': '3/5'}]})
            self.assertEqual(info.watch.minutes, expected)

    def test_lit_progress_keeps_round_counts_and_computes_remaining_likes(self):
        progress = parse_medal_info({
            'is_lighted': 1,
            'task_info': [
                {'jump_type': 'watchLive', 'title': '观看直播满15分钟',
                 'sub_title': '每日上限 3/10', 'is_done': False},
                {'jump_type': 'like', 'title': '点赞30次',
                 'sub_title': '每日上限 7/10', 'is_done': False},
                {'jump_type': 'sendDanmu', 'title': '发送弹幕',
                 'sub_title': '每日上限 2/10', 'is_done': False},
            ],
        })
        self.assertTrue(progress.is_lighted)
        self.assertEqual((progress.watch.current, progress.watch.limit), (3, 10))
        self.assertEqual((progress.danmaku.current, progress.danmaku.limit), (2, 10))
        self.assertFalse(progress.danmaku.done)
        self.assertFalse(progress.danmaku.lighting)
        self.assertEqual((progress.like.current, progress.like.limit), (7, 10))
        self.assertEqual(progress.like.amount, 90)
        self.assertTrue(progress.like.actionable)
        self.assertFalse(progress.like.lighting)
        full, compact, tight = summarize_progress(progress)
        self.assertEqual(
            full, '亲密度任务  观看 3/10 · 弹幕 2/10 · 点赞 7/10 未完成')
        self.assertEqual(
            compact, '观看 3/10 · 弹幕 2/10 · 点赞 7/10 未完成')
        self.assertEqual(tight, '观看 3/10 · 弹幕 2/10 · 点赞 未完成')

    def test_viewing_timer_follows_watch_and_keeps_other_states(self):
        full, compact, tight = summarize_progress(lit_progress(), viewing_seconds=65.9)
        self.assertEqual(
            full, '亲密度任务  观看 3/10 · 计时 01:05 · 弹幕 4/10 · 点赞 7/10 未完成')
        self.assertEqual(
            compact, '观看 3/10 · 计时 01:05 · 弹幕 4/10 · 点赞 7/10 未完成')
        self.assertEqual(tight, '观看 3/10 · 计时 01:05 · 弹幕 4/10 · 点赞 未完成')
        self.assertEqual(
            summarize_progress(lit_progress(), viewing_seconds=None)[0],
            '亲密度任务  观看 3/10 · 弹幕 4/10 · 点赞 7/10 未完成')
        self.assertEqual(
            summarize_progress(lit_progress(), viewing_seconds=0)[0],
            '亲密度任务  观看 3/10 · 计时 00:00 · 弹幕 4/10 · 点赞 7/10 未完成')
        self.assertEqual(
            summarize_progress(lit_progress(), viewing_seconds=3661.9)[0],
            '亲密度任务  观看 3/10 · 计时 1:01:01 · 弹幕 4/10 · 点赞 7/10 未完成')
        done = summarize_progress(DONE_PROGRESS, viewing_seconds=12.0)
        self.assertEqual(done, ('', '', ''))
        for text in summarize_progress(UNLIT_PROGRESS, viewing_seconds=65.9):
            self.assertNotIn('计时', text)

    def test_lit_done_and_full_round_do_not_offer_more_likes(self):
        done = parse_medal_info({
            'is_lighted': True,
            'task_info': [
                {'jump_type': 'watchLive', 'sub_title': '每日上限 10/10',
                 'is_done': True},
                {'jump_type': 'like', 'title': '点赞30次',
                 'sub_title': '每日上限 10/10', 'is_done': True},
                {'jump_type': 'sendDanmu', 'title': '发弹幕',
                 'sub_title': '每日上限 10/10', 'is_done': True},
            ],
        })
        self.assertTrue(done.like.complete)
        self.assertFalse(done.like.actionable)
        self.assertTrue(done.watch.complete)
        self.assertTrue(done.danmaku.complete)
        self.assertTrue(done.danmaku.done)
        full, compact, tight = summarize_progress(done)
        self.assertEqual((full, compact, tight), ('', '', ''))

        full_round = parse_medal_info({
            'is_lighted': True,
            'task_info': [{'jump_type': 'like', 'title': '点赞30次',
                           'sub_title': '每日上限 10/10', 'is_done': False}],
        })
        self.assertTrue(full_round.like.complete)
        self.assertEqual(full_round.like.amount, 0)
        self.assertFalse(full_round.like.actionable)

    def test_full_round_counts_without_done_flag_also_hide_the_row(self):
        progress = parse_medal_info({
            'is_lighted': True,
            'task_info': [
                {'jump_type': 'watchLive', 'sub_title': '每日上限 2/2',
                 'is_done': False},
                {'jump_type': 'sendDanmu', 'title': '发弹幕',
                 'sub_title': '每日上限 2/2', 'is_done': False},
                {'jump_type': 'like', 'title': '点赞30次',
                 'sub_title': '每日上限 10/10', 'is_done': False},
            ],
        })
        self.assertFalse(progress.watch.done)
        self.assertFalse(progress.danmaku.done)
        self.assertTrue(progress.watch.complete)
        self.assertTrue(progress.danmaku.complete)
        full, compact, tight = summarize_progress(progress)
        self.assertEqual((full, compact, tight), ('', '', ''))

    def test_each_finished_task_is_omitted(self):
        watch_done = parse_medal_info({
            'is_lighted': True,
            'task_info': [
                {'jump_type': 'watchLive', 'sub_title': '每日上限 10/10',
                 'is_done': True},
                {'jump_type': 'sendDanmu', 'title': '发弹幕',
                 'sub_title': '每日上限 4/10', 'is_done': False},
                {'jump_type': 'like', 'title': '点赞30次',
                 'sub_title': '每日上限 7/10', 'is_done': False},
            ],
        })
        full, compact, tight = summarize_progress(watch_done)
        self.assertEqual(
            full, '亲密度任务  弹幕 4/10 · 点赞 7/10 未完成')
        self.assertEqual(compact, '弹幕 4/10 · 点赞 7/10 未完成')
        self.assertEqual(tight, '弹幕 4/10 · 点赞 未完成')
        self.assertNotIn('轮', full + compact + tight)

        danmaku_done = parse_medal_info({
            'is_lighted': True,
            'task_info': [
                {'jump_type': 'watchLive', 'sub_title': '每日上限 3/10',
                 'is_done': False},
                {'jump_type': 'sendDanmu', 'title': '发弹幕',
                 'sub_title': '每日上限 10/10', 'is_done': True},
                {'jump_type': 'like', 'title': '点赞30次',
                 'sub_title': '每日上限 7/10', 'is_done': False},
            ],
        })
        self.assertEqual(
            summarize_progress(danmaku_done)[0],
            '亲密度任务  观看 3/10 · 点赞 7/10 未完成')

    def test_unlit_medal_uses_like_title_count_for_lighting(self):
        progress = parse_medal_info({
            'is_lighted': False,
            'task_info': [
                {'jump_type': 'sendDanmu', 'title': '发弹幕10次',
                 'sub_title': '仅点亮', 'is_done': False},
                {'jump_type': 'like', 'title': '点赞30次',
                 'sub_title': '仅点亮', 'is_done': False},
            ],
        })
        self.assertFalse(progress.is_lighted)
        self.assertIsNone(progress.watch)
        self.assertTrue(progress.like.lighting)
        self.assertEqual(progress.like.limit, 30)
        self.assertEqual(progress.like.amount, 30)
        self.assertTrue(progress.like.actionable)
        self.assertTrue(progress.danmaku.lighting)
        self.assertFalse(progress.danmaku.done)
        self.assertEqual(progress.danmaku.limit, 10)
        full, compact, tight = summarize_progress(progress)
        self.assertEqual(
            full, '亲密度任务  粉丝牌未点亮 · 点赞 30 次或发弹幕 10 次可点亮')
        self.assertEqual(compact, '未点亮 · 点赞 30 次或发弹幕 10 次可点亮')
        self.assertEqual(tight, '未点亮 · 点赞30次或发弹幕10次可点亮')

    def test_unlit_danmaku_only_is_displayed_without_any_send_action(self):
        progress = parse_medal_info({
            'is_lighted': False,
            'task_info': [{'jump_type': 'sendDanmu', 'title': '发弹幕5次',
                           'sub_title': '仅点亮', 'is_done': False}],
        })
        self.assertIsNone(progress.like)
        self.assertEqual(progress.danmaku.limit, 5)
        self.assertTrue(progress.danmaku.lighting)
        full, compact, tight = summarize_progress(progress)
        self.assertEqual(full, '亲密度任务  粉丝牌未点亮 · 发弹幕 5 次可点亮')
        self.assertEqual(compact, '未点亮 · 发弹幕 5 次可点亮')
        self.assertEqual(tight, compact)

    def test_missing_done_and_malformed_values_are_safe(self):
        self.assertTrue(parse_medal_info({'is_lighted': True,
                                           'task_info': None}).like is None)
        missing = parse_medal_info({
            'is_lighted': True,
            'task_info': [{'jump_type': 'like', 'title': '点赞',
                           'sub_title': '暂无进度', 'is_done': False}, None],
        })
        self.assertIsNone(missing.like.current)
        self.assertIsNone(missing.like.amount)
        self.assertFalse(missing.like.actionable)
        self.assertEqual(summarize_progress(missing)[0],
                         '亲密度任务  点赞 未完成')
        unlit_done = parse_medal_info({
            'is_lighted': False,
            'task_info': [{'jump_type': 'like', 'title': '点赞30次',
                           'sub_title': '仅点亮', 'is_done': True}],
        })
        self.assertTrue(unlit_done.like.complete)
        self.assertFalse(unlit_done.like.actionable)
        with self.assertRaises(IntimacyError):
            parse_medal_info([])
        with self.assertRaises(IntimacyError):
            parse_medal_info({})

    def test_daily_intimacy_reads_share_the_request_cooldown(self):
        from ddm import bili_request_policy as limits
        response = Mock(status_code=429, headers={'Retry-After': '60'}, json=lambda: {})
        with patch.object(limits, 'policy', limits.RequestPolicy()), \
                patch.object(intimacy.requests, 'get', return_value=response) as request:
            for _ in range(2):
                with self.assertRaises(limits.RequestPaused):
                    intimacy.fetch_progress(34, dict(COOKIES))
            request.assert_called_once()

    def test_fetch_uses_login_cookies_and_medal_query(self):
        payload = {'code': 0, 'data': {'is_lighted': 1, 'task_info': [
            {'jump_type': 'like', 'title': '点赞30次',
             'sub_title': '每日上限 0/10', 'is_done': False}]}}
        with patch.object(intimacy, 'request_json', return_value=payload) as request:
            progress = intimacy.fetch_progress(34, dict(COOKIES))
        self.assertEqual(progress.like.amount, 300)
        args, kwargs = request.call_args
        self.assertEqual(args[0], 'intimacy')
        self.assertIs(args[1], intimacy.requests.get)
        self.assertEqual(args[2], intimacy.MEDAL_INFO_URL)
        self.assertEqual(kwargs['params'], {
            'platform': 'pc', 'target_id': 34, 'web_location': '444.260'})
        self.assertEqual(kwargs['cookies'], COOKIES)
        self.assertEqual(kwargs['headers']['Referer'], 'https://live.bilibili.com/')
        self.assertEqual(kwargs['timeout'], 10)

    def test_fetch_maps_login_and_api_errors(self):
        with patch.object(intimacy, 'request_json',
                          return_value={'code': -101, 'message': 'not logged'}):
            with self.assertRaisesRegex(IntimacyError, '登录已失效'):
                intimacy.fetch_progress(34, dict(COOKIES))
        with patch.object(intimacy, 'request_json',
                          return_value={'code': -400, 'message': '参数错误'}):
            with self.assertRaisesRegex(IntimacyError, '参数错误'):
                intimacy.fetch_progress(34, dict(COOKIES))
        with self.assertRaisesRegex(IntimacyError, 'UID'):
            intimacy.fetch_progress(0, dict(COOKIES))
        with patch.object(intimacy, 'request_json', return_value={'code': 0,
                                                                 'data': []}):
            with self.assertRaises(IntimacyError):
                intimacy.fetch_progress(34, dict(COOKIES))

    def test_send_likes_is_one_request_for_the_entire_remaining_amount(self):
        with patch.object(intimacy, 'request_json',
                          return_value={'code': 0, 'data': {}}) as request:
            send_likes('101', 34, 42, 'csrf-fixture', 300, dict(COOKIES))
        request.assert_called_once()
        args, kwargs = request.call_args
        self.assertEqual(args[:3], ('intimacy-like', intimacy.requests.post,
                                    intimacy.LIKE_REPORT_URL))
        self.assertEqual(kwargs['data'], {
            'click_time': 300, 'room_id': 101, 'uid': 42,
            'anchor_id': 34, 'csrf_token': 'csrf-fixture',
            'csrf': 'csrf-fixture',
        })
        self.assertEqual(kwargs['cookies'], COOKIES)
        self.assertEqual(kwargs['headers']['Content-Type'],
                         'application/x-www-form-urlencoded')

    def test_send_likes_rejects_bad_input_and_reports_refusals(self):
        with patch.object(intimacy, 'request_json') as request:
            for amount in (0, -1, True, 1.5, None):
                with self.subTest(amount=amount):
                    with self.assertRaises(IntimacyError):
                        send_likes('101', 34, 42, 'csrf', amount)
            with self.assertRaises(IntimacyError):
                send_likes('101', 34, 42, '', 30)
            request.assert_not_called()
        with patch.object(intimacy, 'request_json',
                          return_value={'code': -403, 'message': '账号异常'}):
            with self.assertRaisesRegex(IntimacyError, '账号异常'):
                send_likes('101', 34, 42, 'csrf', 30, dict(COOKIES))


class FakeBar:
    def __init__(self):
        self.enabled = False
        self.view = IntimacyRowView()
        self.views = []

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)

    def set_view(self, view):
        if view == self.view:
            return False
        self.view = view
        self.views.append(view)
        return True


class IntimacyServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.cookies = dict(COOKIES)
        self.now = 1000.0
        cookies = patch.object(bili, '_cookies',
                               side_effect=lambda: dict(self.cookies))
        cookies.start()
        self.addCleanup(cookies.stop)
        clock = patch.object(service_module, 'time',
                             SimpleNamespace(monotonic=lambda: self.now))
        clock.start()
        self.addCleanup(clock.stop)
        self.threads = []
        thread = patch.object(service_module, 'Thread',
                              side_effect=self._fake_thread)
        thread.start()
        self.addCleanup(thread.stop)
        self.host = QObject()
        self.host.wall = SimpleNamespace(tiles=[])
        self.host._is_bili_tile = lambda tile: tile.bili
        self.host.isVisible = lambda: True
        self.host.isMinimized = lambda: False
        self.service = BiliIntimacyService(self.host)
        self.service.medals = Mock(rooms=intimacy.MedalIndex({}, {'101': ('', True)}))
        self.addCleanup(self.service.configure, False)

    def _fake_thread(self, target, args, daemon=False):
        thread = SimpleNamespace(target=target, args=args, daemon=daemon,
                                 start=lambda: None)
        self.threads.append(thread)
        return thread

    def add_tile(self, room_id='101', uid=34, *, live=True, bili_tile=True,
                 visible=True, overlay=True, pip=False):
        tile = SimpleNamespace(
            room={'room_id': room_id, 'uid': uid, 'live': live},
            bili=bili_tile, visible=visible, _overlay_visible=overlay, pip=pip,
            intimacy_bar=FakeBar(),
            presentation_control=SimpleNamespace(layout_status_badges=Mock()),
        )
        tile.isVisible = lambda: tile.visible
        tile.property = lambda name: tile.pip if name == 'pictureInPicture' else None
        self.host.wall.tiles.append(tile)
        return tile

    def finish(self, index=-1):
        thread = self.threads[index]
        thread.target(*thread.args)

    def test_limit_keeps_manual_actions_and_survives_failed_refresh_until_day_changes(self):
        tile = self.add_tile()
        self.host.settings = {}
        progress = lit_progress()
        capped = IntimacyProgress(True, progress.like, progress.watch, progress.danmaku,
                                  reach_free_intimacy_limit=True)
        with patch.object(self.service, 'day', return_value=1) as day:
            self.service.configure(True)
            with patch.object(service_module, 'fetch_progress', return_value=capped):
                self.finish()
            self.service.tick()
            view = tile.intimacy_bar.view
            self.assertEqual(view.text, '免费亲密度已达上限 · 点赞 7/10 未完成')
            self.assertEqual(view.short_text, '免费亲密度已达上限')
            self.assertEqual(view.tight_text, view.short_text)
            self.assertEqual(view.action, '点赞')
            self.assertTrue(view.action_enabled)
            self.now += 31
            self.assertEqual(self.service.watch_tasks(['101'], None, self.cookies)['101'], capped)
            self.assertEqual(len(self.threads), 1)
            self.service.watch_tasks(['101'], '101', self.cookies, {'101'})
            with patch.object(service_module, 'fetch_progress', side_effect=ValueError('offline')):
                self.finish()
            self.assertTrue(self.service.watch_tasks(['101'], '101', self.cookies)['101'].reach_free_intimacy_limit)
            day.return_value = 2
            self.assertEqual(self.service.watch_tasks(['101'], '101', self.cookies), {})

    def test_limit_without_pending_like_only_shows_the_limit_when_stop_is_enabled(self):
        tile = self.add_tile()
        self.host.settings = {'bili_viewing_stop_at_limit': True}
        self.host.bili_viewing = SimpleNamespace(queue_status=lambda rid: '上报中',
                                                 elapsed_seconds=lambda rid: 32)
        progress = lit_progress(current=10, watch_current=0, danmaku_current=0)
        capped = IntimacyProgress(True, progress.like, progress.watch, progress.danmaku,
                                  reach_free_intimacy_limit=True)
        self.service.configure(True)
        with patch.object(service_module, 'fetch_progress', return_value=capped):
            self.finish()
        self.service.tick()
        view = tile.intimacy_bar.view
        self.assertEqual(view.text, '免费亲密度已达上限')
        self.assertEqual(view.short_text, view.text)
        self.assertEqual(view.tight_text, view.text)
        self.assertEqual(view.tooltip, view.text)
        self.assertFalse(view.action)

        self.host.settings['bili_viewing_stop_at_limit'] = False
        self.service.tick()
        self.assertEqual(tile.intimacy_bar.view.text, '上报中 · 观看 0/10 · 计时 00:32 · 弹幕 0/10')

    def test_queue_reuses_hidden_progress_and_invalidates_old_account_and_day(self):
        tile = self.add_tile(overlay=False)
        self.host.bili_viewing = SimpleNamespace(queue_status=lambda rid: '上报中',
                                                 elapsed_seconds=lambda rid: 32)
        self.service.configure(True)
        def snapshot():
            return self.service.watch_tasks(['101'], '101', self.cookies)
        with patch.object(service_module, 'fetch_progress', return_value=lit_progress()):
            self.assertEqual(snapshot(), {})
            self.finish()
            self.assertEqual(snapshot()['101'], lit_progress())
            tile._overlay_visible = True
            self.service.tick()
            self.assertEqual(len(self.threads), 1)
            view = tile.intimacy_bar.view
            self.assertEqual(view.tight_text, '上报中 · 观看 3/10')
            self.assertEqual(view.short_text, '上报中 · 观看 3/10 · 计时 00:32')
            self.host.bili_viewing.report_count = lambda rid: 2
            self.service.tick()
            self.assertIn('已上报 2 次', tile.intimacy_bar.view.short_text)
            self.host.bili_viewing = SimpleNamespace(queue_status=lambda rid: '排队第 2',
                                                     elapsed_seconds=lambda rid: None)
            self.service.tick()
            self.assertEqual(tile.intimacy_bar.view.short_text, '排队第 2 · 观看 3/10')
            tile._overlay_visible = False
            self.now += 31
            snapshot()
            self.assertEqual(len(self.threads), 1)
            self.service.watch_tasks(['101'], '101', self.cookies, {'101'})
            self.assertEqual(len(self.threads), 2)
            self.cookies['SESSDATA'] = 'another'
            self.finish()
            self.assertEqual(snapshot(), {})
            self.finish()
            self.assertEqual(snapshot()['101'], lit_progress())
            with patch.object(self.service, 'day', return_value='tomorrow'):
                self.assertEqual(snapshot(), {})

    def test_invalid_login_stops_all_queries_until_account_changes(self):
        tile = self.add_tile()
        self.service.configure(True)
        with patch.object(service_module, 'fetch_progress', side_effect=intimacy.LoginRequired('expired')):
            self.finish()
        self.service.tick()
        self.assertTrue(self.service.login_required)
        self.assertFalse(tile.intimacy_bar.enabled)
        self.now += 500
        self.service.refresh_queue()
        self.service.watch_tasks(['101'], None, self.cookies)
        self.service.tick()
        self.assertEqual(len(self.threads), 1)
        self.cookies['SESSDATA'] = 'new'
        self.service.tick()
        self.assertEqual(len(self.threads), 2)

    def test_verification_stops_reads_and_manual_resume_reloads(self):
        tile = self.add_tile()
        limits = service_module.bili_request_policy
        with patch.object(limits, 'policy', limits.RequestPolicy()):
            with self.assertRaises(limits.RequestPaused):
                limits.policy.inspect('intimacy', payload={'v_voucher': 'fixture'})
            self.service.configure(True)
            self.assertFalse(self.threads)
            self.assertFalse(tile.intimacy_bar.enabled)
            limits.policy.resume_verified()
            self.service.tick()
            self.assertEqual(len(self.threads), 1)

    def test_waiting_snapshots_are_unavailable_throughout_batched_manual_refresh(self):
        order = ['101', '102', '103', '104']
        for rid in order:
            self.add_tile(rid, int(rid), overlay=False)
        self.service.configure(True)
        def poll():
            return self.service.watch_tasks(order, '101', self.cookies)
        with patch.object(service_module, 'fetch_progress', return_value=lit_progress()):
            for n in (0, 2):
                poll()
                self.finish(n)
                self.finish(n + 1)
            self.assertEqual(set(poll()), set(order))
        self.service.refresh_queue()
        with patch.object(service_module, 'fetch_progress', return_value=DONE_PROGRESS):
            self.assertEqual(set(poll()), {'101'})
            self.finish(4)
            self.finish(5)
            self.assertEqual(set(poll()), {'101', '102'})
            self.finish(6)
            self.finish(7)
            self.assertTrue(all(p.watch.complete for p in poll().values()))

    def test_unlit_rechecks_end_then_sidebar_refresh_wakes_idle_queue(self):
        self.add_tile(overlay=False)
        self.service.configure(True)
        with patch.object(service_module, 'fetch_progress', return_value=UNLIT_PROGRESS):
            for _ in range(6):
                self.service.watch_tasks(['101'], None, self.cookies)
                if self.service.entries[('101', 34)].loading:
                    self.finish()
                    self.service.tick()
                self.now += 310
            self.assertEqual(len(self.threads), 3)
            self.service.refresh_queue()
            self.service.watch_tasks(['101'], None, self.cookies)
            self.assertEqual(len(self.threads), 4)

    def test_completed_idle_wall_does_not_poll_and_cross_day_rechecks_are_bounded(self):
        self.add_tile(overlay=False)
        self.service.configure(True)
        def collect():
            self.service.watch_tasks(['101'], None, self.cookies)
            if self.service.entries[('101', 34)].loading:
                self.finish()
                self.service.tick()
        with patch.object(service_module, 'fetch_progress', return_value=DONE_PROGRESS):
            collect()
            self.now += 1200
            collect()
            self.assertEqual(len(self.threads), 1)
            with patch.object(self.service, 'day', return_value='tomorrow'):
                collect()
                for _ in range(10):
                    self.now += 61
                    collect()
                self.assertEqual(len(self.threads), 4)
            with patch.object(self.service, 'day', return_value='after_sleep'):
                collect()
                self.now += 3700
                collect()
                collect()
                self.assertEqual(len(self.threads), 6)

    def test_stale_waiting_room_is_rechecked_before_handoff(self):
        self.add_tile(overlay=False)
        self.service.configure(True)
        with patch.object(service_module, 'fetch_progress', side_effect=[lit_progress(), DONE_PROGRESS]):
            self.service.watch_tasks(['101'], '102', self.cookies)
            self.finish()
            self.service.tick()
            self.now += 31
            self.assertIn('101', self.service.watch_tasks(['101'], '102', self.cookies))
            self.assertNotIn('101', self.service.watch_tasks(['101'], None, self.cookies))
            self.finish()
            self.assertTrue(self.service.watch_tasks(['101'], None, self.cookies)['101'].watch.complete)

    def test_hidden_wall_limits_background_loads_and_skips_missing_uid(self):
        for n in range(5):
            self.add_tile(str(n), n, overlay=False)
        self.service.configure(True)
        order = ['0', '1', '2', '3', '4']
        self.assertEqual(self.service.watch_tasks(order, None, self.cookies), {'0': None})
        self.assertEqual(len(self.threads), 2)
        with patch.object(service_module, 'fetch_progress', side_effect=ValueError('offline')):
            self.finish(0)
        self.assertIsNone(self.service.watch_tasks(order, None, self.cookies)['1'])
        self.assertEqual(len(self.threads), 3)

    def test_disabled_setting_keeps_rows_disabled_and_makes_no_requests(self):
        tile = self.add_tile()
        with patch.object(service_module, 'fetch_progress') as fetch:
            self.service.tick()
        fetch.assert_not_called()
        self.assertFalse(tile.intimacy_bar.enabled)
        self.assertFalse(self.service.timer.isActive())
        self.assertEqual(self.threads, [])

    def test_only_owned_rooms_get_rows_even_for_identical_unlit_tasks(self):
        member = self.add_tile()
        unknown = self.add_tile('102', 35)
        self.service.medals = Mock(rooms=intimacy.MedalIndex({'34': False}, {'99001': ('34', False)}))
        self.service.configure(True)
        self.assertFalse(unknown.intimacy_bar.enabled)
        self.assertEqual(len(self.threads), 1)
        with patch.object(service_module, 'fetch_progress', return_value=UNLIT_PROGRESS):
            self.finish()
            self.service.tick()
        self.assertTrue(member.intimacy_bar.enabled)
        self.assertIn('粉丝牌未点亮', member.intimacy_bar.view.text)
        self.assertEqual(member.intimacy_bar.view.action, '点赞点亮')
        self.assertFalse(unknown.intimacy_bar.enabled)
        self.service.medals.rooms = intimacy.MedalIndex({}, {})
        self.service.tick()
        self.assertFalse(member.intimacy_bar.enabled)
        self.service.request_like(member)
        self.assertEqual(len(self.threads), 1)

    def test_no_completed_or_missing_tasks_in_active_queue_row(self):
        tile = self.add_tile()
        self.host.bili_viewing = SimpleNamespace(queue_status=lambda rid: '上报中',
                                                 elapsed_seconds=lambda rid: 120)
        with patch.object(service_module, 'fetch_progress',
                          return_value=lit_progress(current=10, watch_current=10)):
            self.service.configure(True)
            self.finish()
            self.service.tick()
        self.assertTrue(tile.intimacy_bar.enabled)
        self.assertEqual(tile.intimacy_bar.view.text, '亲密度任务  弹幕 4/10')
        self.service.entries[('101', 34)].progress = DONE_PROGRESS
        self.service.tick()
        self.assertFalse(tile.intimacy_bar.enabled)

    def test_enabled_tile_loads_then_shows_progress_and_action(self):
        tile = self.add_tile()
        with patch.object(service_module, 'fetch_progress',
                          return_value=lit_progress()) as fetch:
            self.service.configure(True)
            self.assertTrue(self.service.timer.isActive())
            self.assertFalse(tile.intimacy_bar.enabled)
            self.assertEqual(len(self.threads), 1)
            self.assertEqual(tile.intimacy_bar.view, IntimacyRowView())
            self.service.tick()
            self.assertEqual(len(self.threads), 1)
            self.finish()
            self.service.tick()
        fetch.assert_called_once()
        view = tile.intimacy_bar.view
        self.assertEqual(view.text, '亲密度任务  观看 3/10 · 弹幕 4/10 · 点赞 7/10 未完成')
        self.assertEqual(view.action, '点赞')
        self.assertTrue(view.action_enabled)
        self.assertIn('90', view.action_tip)

    def test_row_displays_local_eligibility_clock_after_watch_task(self):
        tile = self.add_tile()
        seconds = {'101': 65.0}
        self.host.bili_viewing = SimpleNamespace(
            elapsed_seconds=lambda room_id: seconds.get(room_id))
        with patch.object(service_module, 'fetch_progress',
                          return_value=lit_progress()) as fetch:
            self.service.configure(True)
            self.finish()
            self.service.tick()
            view = tile.intimacy_bar.view
            self.assertEqual(
                view.text, '亲密度任务  观看 3/10 · 计时 01:05 · 弹幕 4/10 · 点赞 7/10 未完成')
            self.assertEqual(
                view.short_text, '观看 3/10 · 计时 01:05 · 弹幕 4/10 · 点赞 7/10 未完成')
            self.assertEqual(
                view.tight_text, '观看 3/10 · 计时 01:05 · 弹幕 4/10 · 点赞 未完成')
            seconds['101'] = 66.2
            self.service.tick()
            self.assertIn('计时 01:06', tile.intimacy_bar.view.text)
            seconds.clear()
            self.service.tick()
            self.assertNotIn('计时', tile.intimacy_bar.view.text)
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(len(self.threads), 1)

    def test_unfinished_danmaku_progress_never_adds_a_send_action(self):
        tile = self.add_tile()
        progress = IntimacyProgress(
            is_lighted=True,
            like=IntimacyLikeTask(done=True, current=10, limit=10, amount=None),
            watch=IntimacyWatchTask(done=True, current=10, limit=10),
            danmaku=IntimacyDanmakuTask(done=False, current=4, limit=10),
        )
        with patch.object(service_module, 'fetch_progress', return_value=progress):
            self.service.configure(True)
            self.finish()
            self.service.tick()
        view = tile.intimacy_bar.view
        self.assertIn('弹幕 4/10', view.text)
        self.assertIn('弹幕 4/10', view.tight_text)
        self.assertEqual(view.text, '亲密度任务  弹幕 4/10')
        self.assertEqual(view.action, '')
        self.assertFalse(view.action_enabled)

    def test_each_show_refreshes_without_periodic_polling(self):
        tile = self.add_tile(overlay=False)
        with patch.object(service_module, 'fetch_progress',
                          return_value=lit_progress()) as fetch:
            self.service.configure(True)
            self.assertFalse(tile.intimacy_bar.enabled)
            self.assertEqual(self.threads, [])
            tile._overlay_visible = True
            self.service.tick()
            self.assertEqual(len(self.threads), 1)
            self.finish()
            self.service.tick()
            self.assertEqual(fetch.call_count, 1)
            self.now += SHOW_REFRESH_MIN_SECONDS + 25
            self.service.tick()
            self.assertEqual(len(self.threads), 1)
            tile._overlay_visible = False
            self.service.tick()
            tile._overlay_visible = True
            self.service.tick()
            self.assertEqual(len(self.threads), 2)
            self.finish()
            self.service.tick()
            self.assertEqual(fetch.call_count, 2)
            tile.pip = True
            self.service.tick()
            self.now += SHOW_REFRESH_MIN_SECONDS + 1
            self.service.tick()
            self.assertEqual(len(self.threads), 2)
            tile.pip = False
            self.service.tick()
            self.assertEqual(len(self.threads), 3)
            self.finish()
            self.service.tick()
            self.assertEqual(fetch.call_count, 3)

    def test_reshow_within_five_seconds_waits_for_minimum_interval(self):
        tile = self.add_tile()
        with patch.object(service_module, 'fetch_progress',
                          return_value=lit_progress()) as fetch:
            self.service.configure(True)
            self.finish()
            self.service.tick()
            self.assertEqual(fetch.call_count, 1)
            self.now += 2
            tile._overlay_visible = False
            self.service.tick()
            tile._overlay_visible = True
            self.service.tick()
            self.assertEqual(len(self.threads), 1)
            self.now += SHOW_REFRESH_MIN_SECONDS - 2 - 0.1
            self.service.tick()
            self.assertEqual(len(self.threads), 1)
            self.now += 0.11
            self.service.tick()
            self.assertEqual(len(self.threads), 2)
            self.finish()
            self.service.tick()
            self.assertEqual(fetch.call_count, 2)
            self.now += SHOW_REFRESH_MIN_SECONDS * 10
            self.service.tick()
            self.assertEqual(len(self.threads), 2)

    def test_hidden_reshow_cancels_pending_refresh_until_shown_again(self):
        tile = self.add_tile()
        with patch.object(service_module, 'fetch_progress',
                          return_value=lit_progress()) as fetch:
            self.service.configure(True)
            self.finish()
            self.service.tick()
            self.now += 2
            tile._overlay_visible = False
            self.service.tick()
            tile._overlay_visible = True
            self.service.tick()
            self.assertEqual(len(self.threads), 1)
            self.now += 1
            tile._overlay_visible = False
            self.service.tick()
            self.now += SHOW_REFRESH_MIN_SECONDS
            self.service.tick()
            self.assertEqual(len(self.threads), 1)
            self.now += 1
            tile._overlay_visible = True
            self.service.tick()
            self.assertEqual(len(self.threads), 2)
            self.finish()
            self.service.tick()
            self.assertEqual(fetch.call_count, 2)

    def test_reshow_during_in_flight_load_refreshes_when_old_result_arrives(self):
        tile = self.add_tile()
        with patch.object(service_module, 'fetch_progress',
                          return_value=lit_progress()) as fetch:
            self.service.configure(True)
            self.assertEqual(len(self.threads), 1)
            self.now += 2
            tile._overlay_visible = False
            self.service.tick()
            tile._overlay_visible = True
            self.service.tick()
            self.assertEqual(len(self.threads), 1)
            self.now += SHOW_REFRESH_MIN_SECONDS - 2 + 0.1
            self.service.tick()
            self.assertEqual(len(self.threads), 1)
            self.finish(0)
            self.service.tick()
            self.assertEqual(len(self.threads), 2)
            self.finish(1)
            self.service.tick()
            self.assertEqual(fetch.call_count, 2)

    def test_not_logged_in_hides_row_then_loads_after_login(self):
        tile = self.add_tile()
        self.cookies = {'buvid3': 'buvid-fixture'}
        with patch.object(service_module, 'fetch_progress') as fetch:
            self.service.configure(True)
            self.assertEqual(self.threads, [])
            self.assertFalse(tile.intimacy_bar.enabled)
            self.assertEqual(tile.intimacy_bar.view.action, '')
            self.cookies = dict(COOKIES)
            fetch.return_value = lit_progress()
            self.service.tick()
            self.assertEqual(len(self.threads), 1)
            self.finish()
            self.service.tick()
            self.assertEqual(tile.intimacy_bar.view.action, '点赞')

    def test_account_change_discards_old_result_and_refetches(self):
        tile = self.add_tile()
        with patch.object(service_module, 'fetch_progress',
                          return_value=lit_progress()) as fetch:
            self.service.configure(True)
            old = self.threads[0]
            self.cookies = {'SESSDATA': 'other-session', 'bili_jct': 'other-csrf',
                            'buvid3': 'other-buvid'}
            self.service.tick()
            self.assertEqual(len(self.threads), 2)
            old.target(*old.args)
            self.service.tick()
            self.assertEqual(tile.intimacy_bar.view, IntimacyRowView())
            self.assertEqual(self.threads[-1].args[2], self.cookies)
            self.finish()
            self.service.tick()
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(tile.intimacy_bar.view.action, '点赞')

    def test_load_error_hides_row_and_retries_later(self):
        tile = self.add_tile()
        with patch.object(service_module, 'fetch_progress',
                          side_effect=RuntimeError('fixture network down')) as fetch:
            self.service.configure(True)
            self.finish()
            self.service.tick()
            self.assertFalse(tile.intimacy_bar.enabled)
            self.assertIn('fixture network down', self.service.entries[('101', 34)].error)
            self.assertEqual(fetch.call_count, 1)
            self.now += RETRY_SECONDS
            self.service.tick()
            self.finish()
            self.service.tick()
            self.assertEqual(fetch.call_count, 2)

    def test_non_bili_and_missing_uid_tiles_stay_disabled(self):
        other = self.add_tile(room_id='huya:1', bili_tile=False)
        missing = self.add_tile(room_id='102', uid=0)
        with patch.object(service_module, 'fetch_progress') as fetch:
            self.service.configure(True)
        fetch.assert_not_called()
        self.assertFalse(other.intimacy_bar.enabled)
        self.assertFalse(missing.intimacy_bar.enabled)
        self.assertEqual(self.threads, [])

    def test_like_submits_all_remaining_in_one_request_and_shows_done(self):
        tile = self.add_tile()
        with patch.object(service_module, 'fetch_progress',
                          side_effect=[lit_progress(), lit_progress(), DONE_PROGRESS]) as fetch, \
                patch.object(service_module, 'send_likes') as like, \
                patch.object(bili, 'my_uid', return_value=42):
            self.service.configure(True)
            self.finish()
            self.service.tick()
            self.service.request_like(tile)
            self.assertEqual(len(self.threads), 2)
            self.assertEqual(tile.intimacy_bar.view.text, '亲密度任务  正在点赞…')
            self.service.request_like(tile)  # ignored while in flight
            self.assertEqual(len(self.threads), 2)
            self.finish()
            self.service.tick()
            like.assert_called_once()
            self.assertEqual(like.call_args.args[:5],
                             ('101', 34, 42, 'csrf-fixture', 90))
            self.assertEqual(like.call_args.args[5], self.cookies)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(tile.intimacy_bar.view.text,
                             '亲密度任务  点赞已发送，等待 B 站刷新')
            self.assertEqual(tile.intimacy_bar.view.action, '')
            self.now += ACTION_REFRESH_SECONDS - 0.1
            self.service.tick()
            self.assertEqual(len(self.threads), 2)
            self.now += 0.11
            self.service.tick()
            self.assertEqual(len(self.threads), 3)
            self.finish()
            self.service.tick()
            self.assertEqual(fetch.call_count, 3)
            self.assertFalse(tile.intimacy_bar.enabled)
            self.assertEqual(tile.intimacy_bar.view, IntimacyRowView())
            self.assertEqual(tile.intimacy_bar.view.action, '')

    def test_unlit_medal_like_completes_lighting_in_one_request(self):
        tile = self.add_tile()
        with patch.object(service_module, 'fetch_progress',
                          side_effect=[UNLIT_PROGRESS, UNLIT_PROGRESS,
                                       DONE_PROGRESS]), \
                patch.object(service_module, 'send_likes') as like, \
                patch.object(bili, 'my_uid', return_value=42):
            self.service.configure(True)
            self.finish()
            self.service.tick()
            self.assertEqual(tile.intimacy_bar.view.action, '点赞点亮')
            self.assertIn('点赞 30 次或发弹幕 10 次可点亮',
                          tile.intimacy_bar.view.text)
            self.service.request_like(tile)
            self.finish()
            self.service.tick()
            like.assert_called_once()
            self.assertEqual(like.call_args.args[4], 30)
            self.assertEqual(like.call_args.args[1], 34)
            self.assertEqual(tile.intimacy_bar.view.text,
                             '亲密度任务  点赞已发送，等待 B 站刷新')
            self.now += ACTION_REFRESH_SECONDS + 0.1
            self.service.tick()
            self.finish()
            self.service.tick()
            self.assertFalse(tile.intimacy_bar.enabled)
            self.assertEqual(tile.intimacy_bar.view, IntimacyRowView())

    def test_offline_tile_disables_like_and_never_spawns_like_worker(self):
        tile = self.add_tile(live=False)
        with patch.object(service_module, 'fetch_progress',
                          return_value=lit_progress()):
            self.service.configure(True)
            self.finish()
            self.service.tick()
            self.assertEqual(tile.intimacy_bar.view.action, '点赞')
            self.assertFalse(tile.intimacy_bar.view.action_enabled)
            self.service.request_like(tile)
            self.assertEqual(len(self.threads), 1)
            self.assertEqual(tile.intimacy_bar.view.text,
                             '亲密度任务  观看 3/10 · 弹幕 4/10 · 点赞 7/10 未完成')

    def test_like_failure_offers_manual_retry_and_never_auto_sends_again(self):
        tile = self.add_tile()
        with patch.object(service_module, 'fetch_progress',
                          side_effect=[lit_progress(), lit_progress(), lit_progress()]), \
                patch.object(service_module, 'send_likes',
                             side_effect=IntimacyError('点赞失败：账号异常（-403）')) as like, \
                patch.object(bili, 'my_uid', return_value=42):
            self.service.configure(True)
            self.finish()
            self.service.tick()
            self.service.request_like(tile)
            self.finish()
            self.service.tick()
            self.assertEqual(tile.intimacy_bar.view.action, '重试')
            self.assertIn('点赞失败', tile.intimacy_bar.view.text)
            like.assert_called_once()
            self.now += RETRY_SECONDS + 1
            self.service.tick()
            self.finish()
            self.service.tick()
            like.assert_called_once()
            self.assertEqual(tile.intimacy_bar.view.action, '重试')
            self.service.request_like(tile)
            self.assertEqual(len(self.threads), 4)
            self.assertEqual(tile.intimacy_bar.view.text, '亲密度任务  正在点赞…')

    def test_disabling_before_post_cancels_in_flight_like_work(self):
        tile = self.add_tile()
        with patch.object(service_module, 'fetch_progress',
                          side_effect=[lit_progress(), lit_progress()]), \
                patch.object(service_module, 'send_likes') as like, \
                patch.object(bili, 'my_uid', return_value=42):
            self.service.configure(True)
            self.finish()
            self.service.tick()
            self.service.request_like(tile)
            self.service.configure(False)
            self.finish()
            like.assert_not_called()

    def test_sent_like_waits_for_server_refresh_before_showing_action_again(self):
        tile = self.add_tile()
        with patch.object(service_module, 'fetch_progress',
                          side_effect=[lit_progress(), lit_progress(),
                                       DONE_PROGRESS]), \
                patch.object(service_module, 'send_likes') as like, \
                patch.object(bili, 'my_uid', return_value=42):
            self.service.configure(True)
            self.finish()
            self.service.tick()
            self.service.request_like(tile)
            self.finish()
            self.service.tick()
            like.assert_called_once()
            self.assertEqual(tile.intimacy_bar.view.text,
                             '亲密度任务  点赞已发送，等待 B 站刷新')
            self.assertEqual(tile.intimacy_bar.view.action, '')
            self.service.request_like(tile)
            self.assertEqual(len(self.threads), 2)
            self.now += ACTION_REFRESH_SECONDS - 0.1
            self.service.tick()
            self.assertEqual(len(self.threads), 2)
            self.now += 0.11
            self.service.tick()
            self.assertEqual(len(self.threads), 3)
            self.finish()
            self.service.tick()
            self.assertFalse(tile.intimacy_bar.enabled)
            self.assertEqual(tile.intimacy_bar.view, IntimacyRowView())

    def test_danmaku_sent_refreshes_once_after_one_second_even_when_hidden(self):
        tile = self.add_tile()
        with patch.object(service_module, 'fetch_progress',
                          return_value=lit_progress(danmaku_current=4)) as fetch:
            self.service.configure(True)
            self.finish()
            self.service.tick()
            tile._overlay_visible = False
            self.service.note_danmaku_sent('101')
            entry = self.service.entries[('101', 34)]
            self.assertAlmostEqual(entry.action_refresh_at,
                                   self.now + ACTION_REFRESH_SECONDS)
            self.now += ACTION_REFRESH_SECONDS - 0.1
            self.service.tick()
            self.assertEqual(len(self.threads), 1)
            fetch.return_value = lit_progress(danmaku_current=5)
            self.now += 0.11
            self.service.tick()
            self.assertEqual(len(self.threads), 2)
            self.assertIsNone(entry.action_refresh_at)
            self.finish()
            self.service.tick()
            self.assertIn('弹幕 5/10', tile.intimacy_bar.view.text)
            self.service.tick()
            self.assertEqual(len(self.threads), 2)

    def test_repeated_danmaku_sends_keep_one_debounced_refresh(self):
        tile = self.add_tile()
        with patch.object(service_module, 'fetch_progress',
                          return_value=lit_progress()):
            self.service.configure(True)
            self.finish()
            self.service.tick()
            self.service.note_danmaku_sent('101')
            self.now += 0.6
            self.service.note_danmaku_sent('101')
            self.now += 0.6
            self.service.tick()
            self.assertEqual(len(self.threads), 1)
            self.now += 0.6
            self.service.tick()
            self.assertEqual(len(self.threads), 2)


class IntimacyUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.owner = QWidget()
        self.owner.settings = {'windowed_transparent_controls': False}
        self.owner.resize(640, 360)
        self.owner.show()
        self.addCleanup(self.owner.close)
        self.tile = Tile({'room_id': '1001', 'uid': 34, 'uname': 'Fixture',
                          'title': 'Fixture', 'live': True}, self.owner)
        self.tile.resize(620, 340)
        self.tile.show()
        self.tile._control_hover_timer.stop()
        self.tile._overlay_visible = False
        self.bar = self.tile.intimacy_bar
        self.bar.set_enabled(True)
        self.view = IntimacyRowView(
            text='亲密度任务  观看 3/10 · 弹幕 4/10 · 点赞 7/10 未完成',
            short_text='观看 3/10 · 弹幕 4/10 · 点赞 7/10 未完成',
            tight_text='观看 3/10 · 弹幕 4/10 · 点赞 未完成',
            action='点赞', action_tip='一次补齐剩余 90 个赞',
            action_enabled=True,
            tooltip='观看 3/10 · 弹幕 4/10 · 点赞 7/10 未完成；'
                    '一次补齐剩余 90 个赞')
        self.assertTrue(self.bar.set_view(self.view))
        self.tile._layout_areas()
        self.tile._control_hover_timer.stop()

    def test_visible_tile_hides_unowned_and_completed_rows_and_keeps_manual_lighting(self):
        self.owner.wall = SimpleNamespace(tiles=[self.tile])
        self.owner._is_bili_tile = lambda tile: True
        service = BiliIntimacyService(self.owner)
        service.medals = Mock(rooms=intimacy.MedalIndex({}, {}))
        self.tile.set_controls_visible(True)
        self.tile._control_hover_timer.stop()
        with patch.object(bili, '_cookies', return_value=dict(COOKIES)), patch.object(service, '_start_load'):
            service.configure(True)
            self.addCleanup(service.configure, False)
            self.assertFalse(self.bar.isVisible())
            service.medals.rooms = intimacy.MedalIndex({}, {'1001': ('', False)})
            service.tick()
            entry = service.entries[('1001', 34)]
            entry.progress = UNLIT_PROGRESS
            service.tick()
            self.assertTrue(self.bar.isVisible() and self.bar.like_button.isVisible())
            self.assertEqual(self.bar.like_button.text(), '点赞点亮')
            entry.progress = lit_progress(current=10, watch_current=10)
            service.tick()
            self.assertIn('弹幕 4/10', self.bar._shown_text)
            self.assertNotIn('观看', self.bar._shown_text)
            self.assertFalse(self.bar.like_button.isVisible())
            entry.progress = DONE_PROGRESS
            service.tick()
            self.assertFalse(self.bar.isVisible())

    def test_row_sits_under_top_info_and_keeps_button_inside_the_row(self):
        self.assertTrue(self.bar.isHidden())
        self.tile.set_controls_visible(True)
        self.tile._control_hover_timer.stop()
        self.assertTrue(self.bar.isVisible())
        self.assertEqual(self.bar.x(), self.tile.stream_badge.x())
        self.assertEqual(self.bar.y(),
                         self.tile.stream_badge.y() + BADGE_HEIGHT + ROW_GAP)
        self.assertIn(self.bar._shown_text, (self.view.text, self.view.short_text))
        for label in ('观看', '弹幕', '点赞'):
            self.assertIn(label, self.bar._shown_text)
        self.assertEqual(self.bar.height(), BADGE_HEIGHT)
        self.assertTrue(self.bar.like_button.isVisible())
        self.assertTrue(self.bar.like_button.isEnabled())
        self.assertLessEqual(self.bar.like_button.geometry().right(),
                             self.bar.width() - TEXT_PADDING)
        self.assertLessEqual(self.bar.width(), self.bar._max_width)
        self.assertLessEqual(self.bar.geometry().right(),
                             self.tile.video.geometry().right())

    def test_narrow_tile_drops_prefix_before_eliding_progress(self):
        self.tile.set_controls_visible(True)
        self.tile._control_hover_timer.stop()
        self.tile.resize(200, 150)
        self.tile._layout_areas()
        self.tile._control_hover_timer.stop()
        self.assertTrue(self.bar.fitted)
        self.assertFalse(self.bar._shown_text.startswith('亲密度任务'))
        self.assertTrue(self.bar._shown_text.startswith('观看'))
        self.assertTrue(self.bar.like_button.isVisible())
        self.tile.resize(620, 340)
        self.tile._layout_areas()
        self.tile._control_hover_timer.stop()
        self.assertIn(self.bar._shown_text, (self.view.text, self.view.short_text))

    def test_text_variants_keep_all_three_tasks_at_tight_widths(self):
        self.tile.set_controls_visible(True)
        self.tile._control_hover_timer.stop()
        metrics = QFontMetrics(_badge_font())
        action_space = (self.bar._button_width_for(self.view.action)
                        + CONTENT_GAP + 2 * TEXT_PADDING)
        self.bar.set_max_width(
            metrics.horizontalAdvance(self.view.short_text) + action_space + 2)
        self.assertEqual(self.bar._shown_text, self.view.short_text)
        self.bar.set_max_width(
            metrics.horizontalAdvance(self.view.tight_text) + action_space + 2)
        self.assertEqual(self.bar._shown_text, self.view.tight_text)
        for label in ('观看', '弹幕', '点赞'):
            self.assertIn(label, self.bar._shown_text)
        self.assertTrue(self.bar.like_button.isVisible())

    def test_row_follows_overlay_visibility_and_hide_show(self):
        self.tile.set_controls_visible(True)
        self.tile._control_hover_timer.stop()
        self.assertTrue(self.bar.isVisible())
        self.tile.set_controls_visible(False)
        self.assertTrue(self.bar.isHidden())
        self.tile.set_controls_visible(True)
        self.tile._control_hover_timer.stop()
        self.assertTrue(self.bar.isVisible())
        self.tile.hide()
        self.assertTrue(self.bar.isHidden())
        self.tile.show()
        self.assertTrue(self.bar.isVisible())
        self.tile.setProperty('pictureInPicture', True)
        self.tile._layout_areas()
        self.assertTrue(self.bar.isHidden())
        self.tile.setProperty('pictureInPicture', False)
        self.tile._layout_areas()
        self.assertTrue(self.bar.isVisible())

    def test_disabled_setting_hides_row_and_button_emits_tile_request(self):
        self.tile.set_controls_visible(True)
        self.tile._control_hover_timer.stop()
        self.assertTrue(self.bar.isVisible())
        self.bar.set_enabled(False)
        self.assertTrue(self.bar.isHidden())
        self.bar.set_enabled(True)
        self.tile._layout_areas()
        self.assertTrue(self.bar.isVisible())
        service = Mock()
        self.owner.bili_intimacy = service
        emitted = []
        self.bar.likeRequested.connect(lambda: emitted.append(True))
        self.bar.like_button.click()
        self.assertEqual(emitted, [True])
        service.request_like.assert_called_once_with(self.tile)
        self.bar.like_button.setEnabled(False)
        self.bar.like_button.click()
        self.assertEqual(emitted, [True])

    def test_disabled_action_button_does_not_emit(self):
        view = IntimacyRowView(text='亲密度任务  点赞 0/10 未完成',
                               short_text='点赞 0/10 未完成', action='点赞',
                               action_enabled=False)
        self.bar.set_view(view)
        self.tile.set_controls_visible(True)
        self.tile._control_hover_timer.stop()
        self.assertTrue(self.bar.like_button.isVisible())
        self.assertFalse(self.bar.like_button.isEnabled())
        emitted = []
        self.bar.likeRequested.connect(lambda: emitted.append(True))
        self.bar.like_button.click()
        self.assertEqual(emitted, [])

    def test_room_change_clears_previous_progress_immediately(self):
        self.tile.set_controls_visible(True)
        self.tile._control_hover_timer.stop()
        self.assertIn(self.bar._shown_text, (self.view.text, self.view.short_text))
        self.tile.set_room({'room_id': '1002', 'uid': 35, 'uname': 'Other',
                            'title': 'Other title', 'live': True})
        self.assertEqual(self.bar._view, IntimacyRowView())
        self.assertEqual(self.bar._shown_text, '')
        self.assertTrue(self.bar.isHidden())

    def test_windowed_transparent_controls_keep_the_row_and_button_visible(self):
        self.owner.settings['windowed_transparent_controls'] = True
        self.tile._layout_areas()
        self.tile._control_hover_timer.stop()
        self.tile.set_controls_visible(True)
        self.tile._control_hover_timer.stop()
        self.assertTrue(self.bar.windowed_overlay)
        self.assertTrue(self.bar.isVisible())
        self.assertGreater(self.bar.width(), 0)
        self.assertTrue(self.bar.like_button.isVisible())
        self.assertTrue(self.bar.like_button.geometry().right() < self.bar.width())

    def test_cold_start_status_restores_uid_but_needs_medal_to_enable_row(self):
        import os
        import tempfile
        from ddm import config
        from ddm import app as app_module

        state = {
            'version': config.STATE_VERSION,
            'plugins_enabled': [],
            'settings': {'close_behavior': 'exit', 'bili_viewing_report': True},
            'rooms': ['1001'],
            'wall': [{'room_id': '1001'}],
        }
        with tempfile.TemporaryDirectory(prefix='ddm-cold-intimacy-') as directory, \
                patch.object(config, 'CONFIG_PATH', str(Path(directory) / 'config.json')), \
                patch.dict(os.environ, {'DDM_NO_SAVE': ''}), \
                patch.object(app_module.QTimer, 'singleShot'):
            rooms, wall = config.build_rooms(state)
            self.assertNotIn('uid', wall[0])
            window = app_module.MainWindow(rooms, wall, layout_id='1x1', state=state)
            try:
                window._load_room_banners = Mock()
                window._start_avatar_loader = Mock()
                tile = window.wall.tiles[0]
                self.assertFalse(tile.intimacy_bar.enabled)
                window.room_status.apply_status({'1001': {
                    'live': False, 'live_known': False, 'viewers': '',
                    'title': '', 'uname': '', 'face': '', 'uid': 34,
                }})
                self.assertEqual(tile.room.get('uid'), 34)
                window.bili_intimacy.tick()
                self.assertFalse(tile.intimacy_bar.enabled)
            finally:
                window._closing = True
                window.bili_intimacy.configure(False)
                window.close()
            QApplication.processEvents()

    def test_existing_composer_signal_is_forwarded_to_intimacy_service(self):
        import weakref
        from ddm import bili_interaction as interaction_module
        from ddm.bili_interaction import BiliInteraction

        service = Mock()
        host_window = SimpleNamespace(bili_intimacy=service)
        parent = SimpleNamespace(window=lambda: host_window)
        created = []

        class FakeSignal:
            def __init__(self):
                self.callbacks = []

            def connect(self, callback):
                self.callbacks.append(callback)

            def emit(self, room_id):
                for callback in list(self.callbacks):
                    callback(room_id)

        class FakeComposer:
            def __init__(self, session, parent_widget, **kwargs):
                self.danmakuSent = FakeSignal()
                self.localSent = FakeSignal()
                created.append(self)

        interaction = BiliInteraction.__new__(BiliInteraction)
        interaction.session = object()
        interaction.coordinator = object()
        interaction.context = object()
        interaction.recent = object()
        interaction.controls = weakref.WeakSet()
        interaction._host_window = lambda: host_window
        with patch.object(interaction_module, 'DanmakuComposer', FakeComposer), \
                patch.object(interaction_module, 'NotificationReporter'):
            interaction._make_control(SimpleNamespace(
                parent=parent, invalidate_layout=lambda: None))
        self.assertEqual(len(created), 1)
        self.assertEqual(len(created[0].localSent.callbacks), 1)
        created[0].danmakuSent.emit('101')
        service.note_danmaku_sent.assert_called_once_with('101')


if __name__ == '__main__':
    unittest.main(verbosity=2)
