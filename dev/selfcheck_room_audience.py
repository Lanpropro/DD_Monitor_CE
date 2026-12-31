"""Read-only audience API and popup lifecycle with isolated fixtures."""
import os
from concurrent.futures import Future
from pathlib import Path
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['DDM_NO_SAVE'] = '1'

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from ddm import bili, bili_room_cache, theme
from ddm.bili_interaction import audience_api as api
from ddm.bili_interaction import audience_popup as popup
from ddm.bili_interaction.workers import wait_for_requests


def online(count):
    return {'code': 0, 'data': {'onlineNum': 895, 'OnlineRankItem': [
        {'userRank': i, 'name': '星河漫游' + str(i), 'score': 1500 - i, 'guard_level': i % 4,
         'wealth_level': i + 20, 'uinfo': {'unused': True}} for i in range(1, count + 1)]}}


def guards(count):
    rows = [{'rank': i, 'username': '晚风' + str(i), 'guard_level': 3,
             'accompany': 50 - i} for i in range(1, count + 1)]
    return {'code': 0, 'data': {'info': {'num': count}, 'top3': rows[:3], 'list': rows[3:]}}


class TestRankAPI(unittest.TestCase):
    def test_viewer_count_request_is_reused_without_retaining_profiles(self):
        with patch.object(bili, '_online_ranks', bili_room_cache.RoomMetadataCache(60)), \
                patch.object(bili_room_cache.room_base, 'get', return_value=(123, 32)), \
                patch.object(bili, 'request_json', return_value=online(52)) as request:
            self.assertEqual(bili.room_stats('35')['online'], 895)
            count, rows = api.load_board('online', '35', 123, False)
            self.assertEqual((count, len(rows), rows[0].identity), (895, 50, '总督 · 荣耀 21 级'))
            self.assertNotIn('uinfo', bili.room_online_rank('35', 123)['OnlineRankItem'][0])
            self.assertEqual(request.call_count, 1)
            api.load_board('online', '35', 123, True)
            self.assertEqual(request.call_count, 2)
            with patch.object(bili, '_LOGIN_REVISION', bili._LOGIN_REVISION + 1):
                api.load_board('online', '35', 123, False)
                self.assertEqual(request.call_count, 3)

    def test_top_three_are_not_lost(self):
        with patch.object(api, 'request_json', return_value=guards(31)) as request:
            total, rows = api.load_board('guard', '35', 123, True)
            self.assertEqual(total, 31)
            self.assertEqual([entry.rank for entry in rows], list(range(1, 29)))
            self.assertEqual(rows[0].value, '陪伴 49 天')
            self.assertEqual(request.call_args.kwargs['params']['page_size'], 28)
            request.return_value = guards(0)
            self.assertEqual(api.load_board('guard', '35', 123, True), (0, []))
            request.return_value = {'code': -101}
            with self.assertRaises(ValueError):
                api.load_board('guard', '35', 123, True)


class TestAudiencePopup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        theme.apply('dark')

    def setUp(self):
        self.host = QWidget()
        self.host.resize(800, 640)
        self.anchor = QWidget(self.host)
        self.anchor.setGeometry(75, 32, 140, 24)
        self.host.show()
        self.page = popup.AudiencePopup(self.host)
        self.room = dict(room_id='900', uid=333, online='815', uname='电台')
        self.app.processEvents()

    def tearDown(self):
        self.page.shutdown()
        self.host.close()
        wait_for_requests()
        self.app.processEvents()

    def preview(self, name):
        path = os.getenv('DDM_AUDIENCE_PREVIEW')
        if path:
            self.app.processEvents()
            self.assertTrue(self.page.grab().save(str(Path(path) / (name + '.png'))))

    def test_stale_results_and_independent_failure(self):
        with patch.object(popup, 'start_worker'), patch.object(bili, '_resolve_room_identity') as resolve:
            page = self.page
            page.open_at(self.anchor, self.room)
            self.assertEqual(page.tabs.buttons['online'].text(), '在线 815')
            self.assertEqual(page.tabs.buttons['online'].accessibleName(), '在线观众 815')
            self.assertEqual(page.tabs.buttons['guard'].text(), '大航海')
            self.assertTrue(page.testAttribute(Qt.WA_ShowWithoutActivating))
            self.assertFalse(page.refresh.isEnabled())
            old = page._epoch
            page.open_at(self.anchor, dict(self.room, room_id='901'))
            page._received((old, 'online'), (3, []))
            self.assertFalse(page._boards)
            page._received((page._epoch, 'guard'), (0, []))
            page._received((page._epoch, 'online'), None)
            self.assertIn('重试', page.note.text())
            page.tabs.setValue('guard')
            self.assertIn('暂无', page.note.text())
            self.assertEqual(page.tabs.buttons['guard'].text(), '大航海 0')
            page.refresh.click()
            self.assertTrue(page._force)
            page.hide()
            self.assertFalse(page._requests)
            resolve.assert_not_called()

    def test_both_lists_and_scroll(self):
        with patch.object(bili, 'request_json', return_value=online(50)), \
                patch.object(api, 'request_json', return_value=guards(31)):
            page = self.page
            page.open_at(self.anchor, dict(self.room, room_id='902'))
            for _ in range(100):
                if not page._requests:
                    break
                QTest.qWait(20)
            self.assertFalse(page._requests)
            self.assertEqual(page.view.count(), 50)
            self.assertEqual(page.width(), 312)
            self.assertLessEqual(page.height(), 250)
            self.assertEqual(page.view.viewport().height(), 5 * page.view.sizeHintForRow(0))
            self.assertIn('荣耀 21 级', page.view.item(0).toolTip())
            self.assertGreater(page.view.verticalScrollBar().maximum(), 0)
            self.preview('online')
            page.tabs.setValue('guard')
            self.assertEqual(page.view.count(), 28)
            self.assertIn('31', page.note.text())
            self.preview('guard')
            outside = QPoint(self.host.width() - 10, 20)
            self.assertFalse(page.geometry().contains(self.host.mapToGlobal(outside)))
            QTest.mouseClick(self.host, Qt.LeftButton, pos=outside)
            self.assertFalse(page.isVisible())

    def test_compact_translucent_list_prefers_room_below_anchor(self):
        page = self.page
        with patch.object(popup, 'start_worker'):
            screen = self.anchor.screen().availableGeometry()
            self.host.move(screen.left() + 10, screen.top() + 10)
            self.anchor.move(100, screen.height() // 2 - 50)
            page.open_at(self.anchor, self.room)
            rows = [api.AudienceMember(1, '很长的昵称' * 10, '', 1, 25, '1234 贡献')]
            page._received((page._epoch, 'online'), (123456, rows))
            self.app.processEvents()
            self.assertEqual(page.tabs.buttons['online'].text(), '在线 12.3万')
            self.assertEqual(page.tabs.buttons['online'].accessibleName(), '在线观众 123456')
            self.assertIn(rows[0].name, page.view.item(0).toolTip())
            self.assertLess(page.height(), 150)
            self.assertGreater(self.anchor.mapToGlobal(QPoint()).y() - screen.top(), page.height() + 6)
            self.assertEqual(page.y(), self.anchor.mapToGlobal(QPoint(0, self.anchor.height())).y() + 6)
            image = page.grab().toImage()
            alpha = image.pixelColor(image.width() // 2, image.height() - 5).alpha()
            self.assertGreater(alpha, 150)
            self.assertLess(alpha, 255)

    def test_switch_and_close_discard_old_avatar_requests(self):
        page = self.page
        images = page.delegate.images
        pending, active, closing = Future(), Future(), Future()
        active.set_running_or_notify_cancel()
        with patch.object(popup, 'start_worker'), \
                patch('ddm.image_workers.queue_chat_image', side_effect=[pending, active, closing]):
            page.open_at(self.anchor, self.room)
            images.request('queued')
            images.request('in-flight')
            page.open_at(self.anchor, dict(self.room, room_id='903'))
            self.assertTrue(pending.cancelled())
            self.assertFalse(images.pending)
            active.set_result(QImage(8, 8, QImage.Format_RGB32))
            images._collect()
            self.assertFalse(page.delegate.faces)
            images.request('closing')
            page.hide()
            self.assertTrue(closing.cancelled())
            self.assertFalse(images.pending or images.timer.isActive())

    def test_missing_uid_resolves_once_and_unsupported_room_is_ignored(self):
        with patch.object(popup, 'start_worker'), patch.object(bili_room_cache.room_base, 'get', return_value=None):
            page = self.page
            page.open_at(self.anchor, {'room_id': '11'})
            self.assertEqual(list(page._requests), ['room'])
            page._received((page._epoch, 'room'), ('1111', 123))
            self.assertEqual(set(page._requests), {'online', 'guard'})
            self.assertEqual(page._room_id, '1111')
            page.open_at(self.anchor, dict(self.room, platform='other'))
            self.assertFalse(page.isVisible())


if __name__ == '__main__':
    unittest.main()
