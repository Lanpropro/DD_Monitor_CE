"""Offline public plugin notification/login API and owner lifecycle regressions."""
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr
from io import StringIO

os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QEvent, QThread, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
import shiboken6
from ddm.plugins import PluginContext, PluginManager

APP = QApplication.instance() or QApplication([])


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self._closing = False
        self.notices, self.logins = [], []

    def _show_notice(self, message, **options):
        self.notices.append((message, options, QThread.currentThread()))

    def open_login(self, platform, *, reauthenticate=False):
        self.logins.append((platform, reauthenticate, QThread.currentThread()))


class PluginNoticeTests(unittest.TestCase):
    def setUp(self):
        self.window = Window()
        self.manager = PluginManager(self.window)
        self.context = PluginContext(self.manager, 'demo')

    def tearDown(self):
        self.manager.unload()
        if shiboken6.isValid(self.window):
            self.window.close()
            self.window.deleteLater()
        APP.sendPostedEvents(None, QEvent.DeferredDelete)
        APP.processEvents()

    def flush(self):
        for _ in range(3):
            APP.processEvents()

    def test_gui_dispatch_is_deferred_and_cancelled_on_unload(self):
        result = []
        worker = threading.Thread(target=lambda: self.context.post_gui(
            lambda: result.append(QThread.currentThread())))
        worker.start()
        worker.join()
        self.assertEqual(result, [])
        self.flush()
        self.assertEqual(result, [APP.thread()])
        self.assertTrue(self.context.post_gui(lambda: result.append(None)))
        self.manager.unload()
        self.flush()
        self.assertEqual(result, [APP.thread()])
        self.assertFalse(self.context.post_gui(lambda: None))

    def test_wall_guards_overlay_and_replay_range(self):
        from types import SimpleNamespace as NS
        from unittest.mock import Mock
        from ddm.wall_replay_timeline import ReplayClip, ReplayTimeline
        from ddm.plugin_replay import ranges, locate
        timeline = ReplayTimeline((ReplayClip('a', 3, 100), ReplayClip('b', 4, 107)))
        self.assertEqual(ranges(timeline, 60), ((97, 100), (103, 107)))
        self.assertEqual(locate(timeline, 104), 4)
        with self.assertRaises(ValueError):
            locate(timeline, 101)
        host = self.window
        host.wall = QWidget(host)
        host.wall.layout_id = 'grid'
        tile = QWidget(host.wall)
        tile.room = dict(room_id='12', cookie='private')
        host.wall.tiles = [tile]
        host.players = {}
        host._fullscreen_tile = None
        host._pending_capture = {}
        host.recorder = NS(sessions={})
        host.wall_replay = NS(sources={}, memory=NS(caches={}), _reviews={}, _ram=True)
        host._on_tile_clicked = Mock()
        wall = self.context.wall
        row = wall.find('12')
        self.assertNotIn('cookie', str(row))
        self.assertEqual(wall.snapshot()['tiles'][0], row)
        wall.control(row, 'focus')
        host._on_tile_clicked.assert_called_once()
        self.assertFalse(wall.replay(row)['available'])
        from PySide6.QtWidgets import QLabel
        wall.badge(row, 'test', duration_ms=30)
        wall.overlay(row, '<test>', duration_ms=30)
        wall.highlight(row, duration_ms=30)
        self.assertEqual(len(wall._overlays), 3)
        decoration = wall._overlays[id(tile), 'overlay']
        self.assertTrue(decoration.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertEqual(decoration.findChild(QLabel).textFormat(), Qt.PlainText)
        QTest.qWait(60)
        self.assertFalse(wall._overlays)
        host._pending_capture[tile] = True
        with self.assertRaises(RuntimeError):
            wall.control(row, 'remove')
        host._pending_capture.clear()
        host.recorder.sessions[tile] = NS(recording=True, stopping=False)
        with self.assertRaises(RuntimeError):
            wall.control(row, 'reconnect')
        host.recorder.sessions[tile].recording = False
        host._stop_tile = Mock()
        self.assertTrue(wall.control(row, 'stop'))
        host._stop_tile.assert_called_once_with(tile)
        tile.room = dict(room_id='13')
        with self.assertRaises(RuntimeError):
            wall.control(row, 'play')

    def test_public_api_is_available(self):
        self.assertTrue(callable(getattr(self.context, 'notify', None)),
                        'public plugin notify API is missing')
        self.assertTrue(callable(getattr(self.context, 'request_login', None)),
                        'public plugin login API is missing')

    def test_worker_delivery_uses_gui_thread_and_copies_rooms(self):
        self.test_public_api_is_available()
        rooms = [{'room_id': '120', 'uname': 'synthetic'}]
        accepted = []
        worker = threading.Thread(target=lambda: accepted.append(self.context.notify(
            '发送失败', rooms=rooms, kind='warning')))
        worker.start()
        worker.join()
        rooms[0]['uname'] = 'changed'
        self.assertEqual(self.window.notices, [])
        self.flush()
        self.assertEqual(accepted, [True])
        message, options, thread = self.window.notices[0]
        self.assertEqual(message, '发送失败')
        self.assertEqual(options['rooms'], ({'room_id': '120', 'uname': 'synthetic'},))
        self.assertEqual(options['kind'], 'warning')
        self.assertEqual(thread, APP.thread())

    def test_click_defers_reauthentication_until_after_callback_returns(self):
        self.test_public_api_is_available()
        self.context.notify('登录失效', on_click=lambda: self.context.request_login(
            'demo-platform', reauthenticate=True))
        self.flush()
        callback = self.window.notices[0][1]['on_click']
        callback()
        self.assertEqual(self.window.logins, [])
        self.flush()
        self.assertEqual(self.window.logins, [('demo-platform', True, APP.thread())])

    def test_unload_cancels_pending_delivery_and_retained_actions(self):
        self.test_public_api_is_available()
        actions = []
        self.context.notify('visible', on_click=lambda: actions.append('clicked'))
        self.flush()
        callback = self.window.notices[0][1]['on_click']
        self.context.notify('pending')
        self.context.request_login('demo-platform')
        self.manager.unload()
        callback()
        self.flush()
        self.assertEqual(len(self.window.notices), 1)
        self.assertEqual(self.window.logins, [])
        self.assertEqual(actions, [])
        self.assertFalse(self.context.notify('late'))
        self.assertFalse(self.context.request_login('demo-platform'))

    def test_close_and_qt_deletion_make_queued_calls_and_clicks_inert(self):
        self.test_public_api_is_available()
        self.context.notify('visible', on_click=lambda: self.context.request_login('demo-platform'))
        self.flush()
        callback = self.window.notices[0][1]['on_click']
        self.context.notify('pending')
        self.window._closing = True
        callback()
        self.flush()
        self.assertEqual(len(self.window.notices), 1)
        self.assertEqual(self.window.logins, [])
        self.assertFalse(self.context.notify('closed'))
        self.window.deleteLater()
        APP.sendPostedEvents(None, QEvent.DeferredDelete)
        callback()
        self.assertFalse(self.context.notify('deleted'))

    def test_failed_load_only_revokes_its_own_pending_calls(self):
        self.test_public_api_is_available()
        self.context.notify('other-owner')
        with tempfile.TemporaryDirectory() as root:
            invalid = Path(root) / 'a_invalid_import'
            invalid.mkdir()
            (invalid / 'plugin.py').write_text('this is invalid (', encoding='utf-8')
            folder = Path(root) / 'broken'
            folder.mkdir()
            (folder / 'plugin.py').write_text(
                'from ddm.plugins import Plugin\n'
                'class Broken(Plugin):\n'
                ' def on_load(self, context):\n'
                '  context.notify("must not display")\n'
                '  context.request_login("demo-platform")\n'
                '  raise ValueError("intentional load failure")\n'
                'plugin=Broken()\n', encoding='utf-8')
            self.manager.plugins_dir = root
            with redirect_stderr(StringIO()):
                self.manager.load()
        self.flush()
        self.assertEqual([n[0] for n in self.window.notices], ['other-owner'])
        self.assertEqual(self.window.logins, [])

    def test_window_destroyed_during_payload_capture_returns_false(self):
        self.test_public_api_is_available()
        def rooms():
            self.window.deleteLater()
            APP.sendPostedEvents(None, QEvent.DeferredDelete)
            yield {'room_id': '120'}
        self.assertFalse(self.context.notify('late', rooms=rooms()))

    def test_headless_manager_returns_false(self):
        self.test_public_api_is_available()
        manager = PluginManager()
        context = PluginContext(manager, 'headless')
        self.assertFalse(context.notify('not shown'))
        self.assertFalse(context.notify_card('not shown'))
        self.assertFalse(context.dismiss_notification())
        self.assertFalse(context.request_login('demo-platform'))
        manager.unload()

    def test_invalid_notice_arguments_are_rejected_without_scheduling(self):
        self.test_public_api_is_available()
        with self.assertRaises(ValueError):
            self.context.notify('invalid', kind='unknown')
        with self.assertRaises(ValueError):
            self.context.notify('invalid', on_click='not callable')
        self.flush()
        self.assertEqual(self.window.notices, [])

    def cards(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from ddm import motion
        from ddm.app_notices import AppNotices
        from ddm.notification_center import NotificationButton
        self.enterContext(patch.object(motion, 'enabled', return_value=False))
        host = self.window
        host.resize(960, 760)
        host.settings = {}
        host.notice_control = AppNotices(host)
        host.sidebar = SimpleNamespace(_items=[], pinned=set(), notification_button=NotificationButton(host))
        host._load_room_banners = lambda rooms: None
        host.show()
        self.flush()
        return host.sidebar.notification_button.center

    def test_card_progress_group_merge_and_close(self):
        center = self.cards()
        calls = []
        for value in (10, 75):
            self.context.notify_card('saving', group='clips', key='a', progress=value,
                                     merge=True, on_close=calls.append)
            self.flush()
        self.assertEqual(len(center.entries), 1)
        self.assertIn('75%', self.window._result_notice.description.text())
        self.assertEqual(center.entries[0].card.count, 2)
        self.context.notify_card('other', group='other')
        self.flush()
        self.context.dismiss_notification(group='clips')
        self.flush()
        self.assertEqual([entry.message for entry in center.entries], ['other'])
        self.assertEqual(calls, ['replaced', 'dismissed'])
        with self.assertRaises(ValueError):
            self.context.notify_card('bad', progress=101)

    def test_ui_pages_and_shortcuts_belong_to_context(self):
        from PySide6.QtWidgets import QLabel, QMenu
        self.window.settings = {}
        self.window.shortcuts = {'focus': 'F'}
        ui = self.context.ui
        ui.register_page('stats', '统计', lambda parent: QLabel('hello', parent))
        dialog = ui.open_page('stats')
        self.assertTrue(dialog.isVisible())
        self.assertIs(dialog, ui.open_page('stats'))
        calls = []
        ui.register_shortcut('open', 'Ctrl+Alt+Y', lambda: calls.append('open'))
        peer = PluginContext(self.manager, 'peer')
        for key in ('F', 'Ctrl+Alt+Y'):
            with self.assertRaises(ValueError):
                peer.ui.register_shortcut('conflict', key, print)
        ui.rebind('open', 'Ctrl+Alt+T')
        self.manager.plugin_shortcuts()['Ctrl+Alt+T']()
        self.assertEqual(calls, ['open'])
        ui.register_tray('history', '历史', lambda: calls.append('tray'))
        menu = QMenu()
        self.manager.populate_tray(menu)
        menu.actions()[0].trigger()
        self.assertEqual(calls[-1], 'tray')
        self.manager.unload()
        self.flush()
        self.assertFalse(self.manager.plugin_shortcuts())
        self.assertFalse(shiboken6.isValid(dialog) and dialog.isVisible())

    def test_worker_card_copies_inputs_and_two_actions_survive_in_history(self):
        center = self.cards()
        events = []
        def primary():
            events.append(('primary', QThread.currentThread(), self.window._result_notice))
        actions = [('回看爆点', primary), ('查看详情', lambda: events.append('details'))]
        rooms = [dict(room_id='120', uname='主播')]
        queued = []
        worker = threading.Thread(target=lambda: queued.append(self.context.notify_card(
            '弹幕 × 132\n大家在说「精彩」', title='<b>高能雷达</b>', subtitle='2 号格 · 00:21',
            kind='live', rooms=rooms, actions=actions, position='bottom_right', duration_ms=7500,
            background_opacity=.85)))
        worker.start()
        worker.join()
        self.assertEqual(queued, [True])
        self.assertFalse(center.entries)
        actions.clear()
        rooms[0]['uname'] = 'changed'
        self.flush()
        banner = self.window._result_notice
        self.assertEqual(banner.category.textFormat(), Qt.PlainText)
        self.assertEqual(banner.category.text(), '<b>高能雷达</b>')
        self.assertEqual(banner.description.text(), '2 号格 · 00:21')
        self.assertEqual(banner.timer.interval(), 7500)
        self.assertEqual(banner._notice_position, 'bottom_right')
        self.assertEqual(banner._background_opacity, .85)
        entry, = center.entries
        self.assertEqual(entry.rooms[0]['uname'], '主播')
        center.refresh_live_room_actions('默认开播操作')
        banner.refresh_live_room_action('默认开播操作')
        self.assertEqual(entry.action, '回看爆点')
        self.assertEqual(banner.action.text(), entry.action)
        self.assertEqual(banner.secondary_action.text(), '查看详情')
        banner.action.click()
        self.assertEqual(events, [('primary', APP.thread(), None)])
        center.show()
        self.flush()
        row = center.rows[entry]
        self.assertEqual(row.category.text(), '<b>高能雷达</b>')
        row.secondary_action.click()
        self.assertEqual(events[-1], 'details')

    def test_key_replaces_only_its_owner_and_retires_old_callbacks(self):
        center = self.cards()
        peer = PluginContext(self.manager, 'peer')
        clicked = []
        self.context.notify_card('A', key='one', actions=[('old', lambda: clicked.append('old'))])
        peer.notify_card('B', key='one')
        self.flush()
        first, second = self.window._notices
        obsolete = center.entries[0].callback
        self.context.notify_card('updated', key='one', position='bottom_left',
                                 actions=[('primary', lambda: None), ('other', lambda: clicked.append('other'))])
        self.flush()
        self.assertEqual(self.window._notices, [first, second])
        self.assertEqual([e.message for e in center.entries], ['updated', 'B'])
        self.assertEqual(first.title.text(), 'updated')
        obsolete()
        self.assertEqual(clicked, [])
        first.secondary_action.click()
        self.assertEqual(clicked, ['other'])
        self.context.dismiss_notification('one')
        self.flush()
        self.assertEqual(self.window._notices, [second])
        self.assertEqual([e.message for e in center.entries], ['B'])
        self.assertFalse(center._seen_keys)

    def test_press_then_update_does_not_activate_a_different_event(self):
        center = self.cards()
        clicked = []
        def send(number):
            self.context.notify_card(str(number), key='room', actions=[
                ('Replay', lambda: clicked.append(number)), ('Details', lambda: clicked.append(number))])
            self.flush()
        send(1)
        banner = self.window._result_notice
        for index, target in enumerate((banner.action, banner.secondary_action, banner), start=2):
            QTest.mousePress(target, Qt.LeftButton)
            send(index)
            QTest.mouseRelease(target, Qt.LeftButton)
            self.assertFalse(clicked)
            self.assertTrue(banner.isVisible())
        center.show()
        self.flush()
        old = center.rows[center.entries[0]]
        from ddm.result_notice import show_card
        from dataclasses import replace
        card = replace(banner._card, actions=(('New', lambda: clicked.append(5)),))
        show_card(self.window, card, 'new', (), 'info', False)
        old.action.click()
        old.secondary_action.click()
        self.assertFalse(clicked)
        self.assertTrue(center.isVisible())
        center.rows[center.entries[0]].action.click()
        self.assertEqual(clicked, [5])

    def test_long_notification_keeps_its_actions_in_the_window_and_full_history(self):
        center = self.cards()
        self.window.resize(320, 480)
        text = '这是弹幕片段。' * 100
        self.context.notify_card(text, title='雷达', subtitle='主播', position='bottom_right',
                                 actions=[('回看此处的高能片段' * 2, lambda: None), ('查看详情', lambda: None)])
        self.flush()
        banner = self.window._result_notice
        self.assertLess(banner.height(), self.window.height())
        self.assertLess(banner.action.text().count('片段'), 2)
        self.assertTrue(banner.title.text().endswith('…'))
        self.assertEqual(center.entries[0].message, text)

    def test_channels_persistence_limits_and_withdrawal(self):
        center = self.cards()
        self.context.notify_card('persistent', duration_ms=0, key='keep', position='bottom_right')
        self.context.notify_card('temporary', history=False, max_visible=1)
        self.context.notify_card('replacement', max_visible=1)
        self.flush()
        self.assertEqual([n.title.text() for n in self.window._notices], ['persistent', 'replacement'])
        self.assertFalse(self.window._notices[0].timer.isActive())
        self.assertEqual(len(center.entries), 2)
        self.context.notify_card('history only', key='keep', banner=False)
        self.flush()
        self.assertEqual([n.title.text() for n in self.window._notices], ['replacement'])
        self.assertEqual(center.entries[0].message, 'history only')
        self.context.dismiss_notification(history=False)
        self.flush()
        self.assertFalse(self.window._notices)
        self.assertEqual(len(center.entries), 2)
        self.window.settings['notice_persist_warning'] = True
        self.context.notify_card('banner only', history=False, kind='warning', duration_ms=500, key='keep')
        self.flush()
        self.assertFalse(self.window._result_notice.timer.isActive())
        self.assertEqual([e.message for e in center.entries], ['replacement'])
        self.context.dismiss_notification()
        self.flush()
        self.assertFalse(self.window._notices)
        self.assertFalse(center.entries)

    def test_disabled_fullscreen_and_unload(self):
        center = self.cards()
        clicked = []
        self.window.settings['notifications_enabled'] = False
        self.context.notify_card('muted', actions=[('run', lambda: clicked.append(1))])
        self.flush()
        self.assertFalse(getattr(self.window, '_notices', []))
        self.assertEqual(len(center.entries), 1)
        callback = center.entries[0].callback
        self.window.settings.update(notifications_enabled=True, notice_hide_fullscreen=True)
        self.window._fullscreen_tile = object()
        self.context.notify_card('fullscreen', history=False)
        self.flush()
        self.assertFalse(getattr(self.window, '_notices', []))
        self.window._fullscreen_tile = None
        self.context.notify_card('visible')
        self.flush()
        self.context.notify_card('queued')
        self.manager.unload()
        self.flush()
        callback()
        self.assertEqual(clicked, [])
        self.assertFalse(center.entries)
        self.assertFalse(self.window._notices)
        self.assertFalse(self.context.notify_card('late'))
        self.assertFalse(self.context.dismiss_notification())

    def test_local_icon_is_bounded_and_keyed_card_can_drop_it(self):
        from PySide6.QtGui import QImage
        self.cards()
        with tempfile.TemporaryDirectory() as root:
            self.manager.plugins_dir = root
            folder = Path(root, self.context.name)
            folder.mkdir()
            image = QImage(32, 32, QImage.Format_ARGB32)
            image.fill(Qt.blue)
            self.assertTrue(image.save(str(folder / 'icon.png')))
            self.assertTrue(image.save(str(Path(root, 'other.png'))))
            self.context.notify_card('icon', key='demo', icon='icon.png')
            self.flush()
            banner = self.window._result_notice
            self.assertFalse(banner.indicator.pixmap().isNull())
            self.context.notify_card('fallback', key='demo', icon='../other.png')
            self.flush()
            self.assertEqual(banner.indicator.text(), 'i')
            self.assertFalse(banner._card.icon)

    def test_bad_options_and_callback_errors(self):
        center = self.cards()
        for opts in (dict(banner=False, history=False), dict(duration_ms=1), dict(max_visible=6),
                     dict(kind='announcement'), dict(position='center'), dict(background_opacity=.2),
                     dict(key=''), dict(actions=[('ok', None)]), dict(actions=[('A', print)] * 3)):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.context.notify_card('bad', **opts)
        self.context.notify_card('ok', actions=[('fail', lambda: 1 / 0)])
        self.flush()
        self.assertEqual(len(center.entries), 1)
        with redirect_stderr(StringIO()) as output:
            QTest.mouseClick(self.window._result_notice, Qt.LeftButton)
        self.assertIn('ZeroDivisionError', output.getvalue())
        self.assertFalse(self.window._notices)

    def test_real_notice_click_dismisses_before_deferred_login(self):
        self.test_public_api_is_available()
        from ddm.online_ui import show_result
        self.window._show_notice = lambda message, **options: show_result(self.window, message, **options)
        self.window.resize(800, 600)
        self.window.show()
        self.context.notify('房间 120：登录失效，点击重新登录', kind='warning', on_click=lambda:
                            self.context.request_login('demo-platform', reauthenticate=True))
        self.flush()
        notice = self.window._result_notice
        self.assertIn('120', notice.title.text())
        self.assertTrue(notice.isVisible())
        self.assertNotIn('B 站', notice.toolTip())
        QTest.mouseClick(notice, Qt.LeftButton)
        self.assertFalse(notice.isVisible())
        self.assertEqual(self.window.logins, [])
        self.flush()
        self.assertEqual(self.window.logins, [('demo-platform', True, APP.thread())])


if __name__ == '__main__':
    unittest.main()
