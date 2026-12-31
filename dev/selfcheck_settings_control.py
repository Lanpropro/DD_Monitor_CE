"""Settings coordination with Qt signals and fake pages; no worker, window or accounts."""
from contextlib import ExitStack
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from threading import get_ident
from types import SimpleNamespace
import unittest
from unittest.mock import ANY, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid
from ddm import app as app_module
from ddm.settings_control import SettingsControl


class AutoSave(QObject):
    requested = Signal(dict)

    def __init__(self, parent):
        super().__init__(parent)
        self.acknowledge = Mock()


class Dialog(QObject):
    Accepted, Rejected = 1, 0
    finished = Signal(int)
    PAGES = (('general', ''), ('plugins', ''), ('updates', ''), ('danmaku', ''),
             ('streamer_defaults', ''), ('recording', ''))
    PAGE_INDEX = {key: index for index, (key, _) in enumerate(PAGES)}
    pageCreated = Signal(int, object)
    streamerQualityRequested = Signal(str, str)
    medalsRequested = Signal(str)
    updatesViewed = Signal(dict)
    appearanceChanged = Signal(str)
    occlusionChanged = Signal()

    def __init__(self, settings, shortcuts, parent, **options):
        super().__init__(parent)
        self.initial_settings, self.initial_shortcuts, self.options = settings, shortcuts, options
        self.seen_versions, self._loaded_pages = {}, {}
        self.navigation = Mock()
        self.nav, self.plugin_page, self._mark_update_page = Mock(), Mock(), Mock()
        self.set_host_layout = Mock()
        self.exec = Mock(return_value=self.Rejected)
        self.show, self.raise_, self.activateWindow = Mock(), Mock(), Mock()
        self.isMinimized = Mock(return_value=False)
        self.winId = Mock(return_value=0)
        self.settings = Mock(return_value={})
        self.shortcuts = Mock(return_value=shortcuts)
        self.enabled_plugins = Mock(return_value={'alpha'})
        self.restart_requested = False
        self.auto_save = AutoSave(self)
        self.general_page = SimpleNamespace(findChildren=lambda _type: [])


class Process(QObject):
    saved = Signal(dict)
    guideRequested = Signal(str)
    autoSaveRequested = Signal(dict)
    hostRequest = Signal(dict)
    closed = Signal()
    occlusionChanged = Signal()
    failed = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.open = Mock()
        self.focus = Mock(return_value=False)
        self.reopenRequested = Mock()
        self._send = Mock()


class UpdatePage(QObject):
    releaseChecked = Signal(object)
    transferChanged = Signal(object)

    def __init__(self, settings, parent):
        super().__init__(parent)
        self.auto = Mock()


class Host(QObject):
    def __init__(self):
        super().__init__()
        self.settings = {'appearance_mode': 'dark', 'auto_update': False}
        self.shortcuts, self.state = {'focus': 'F'}, {}
        self.plugins = SimpleNamespace(enabled={'alpha'}, _platform_owner={'p': 'alpha'}, _removed=set())
        self.sidebar = SimpleNamespace(rooms=lambda: [{'room_id': '1001', 'uname': '主播'}])
        self.wall = SimpleNamespace(tiles=[], _quick_danmaku_layer=Mock())
        self.players, self._codec_dialogs = {}, {}
        self._available_update, self._update_notice = None, Mock()
        self._plugin_update_offers, self._plugin_catalog_offers = [], []
        self._closing, self._fullscreen_tile = False, None
        self._restart_requested, self._update_plan = False, ''
        for name in ('_startup_update_timer', '_poll_timer', '_sync_fullscreen_audio',
                     '_refresh_shortcuts', 'refresh_skin', '_sync_platform_rooms',
                     '_sync_recording_switch', '_sync_replay_scope', 'apply_danmaku_settings',
                     'apply_preview_settings', '_show_notice', '_set_app_update', '_set_plugin_updates',
                     '_remember_updates', '_mark_updates', 'set_appearance', 'close'):
            setattr(self, name, Mock())
        self.poll_interval_ms = lambda: 60000
        self.current_state = lambda: deepcopy(self.state)
        self.settings_control = SettingsControl(self)
        self.app_updates = SimpleNamespace(app_transfer_changed=Mock(), plugin_downloads=Mock(),
                                           sync_app_check_setting=Mock())


for name in ('_open_sidebar_settings', '_sc_preview_context', '_get_settings_process',
             '_remote_settings_saved', '_settings_host_request', '_close_settings_host',
             '_get_update_page', '_create_settings_dialog', 'open_settings', '_apply_settings_dialog'):
    setattr(Host, name, getattr(app_module.MainWindow, name))


class SettingsControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.host, self.stack = Host(), ExitStack()
        self.save = self.stack.enter_context(patch('ddm.settings_control.config_module.save'))
        self.stack.enter_context(patch.object(app_module, 'SettingsDialog', Dialog))

    def tearDown(self):
        children = self.host.children()
        self.host.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.stack.close()
        self.assertTrue(all(not isValid(child) for child in children))

    def test_module_import_does_not_load_qt_app_dialogs_or_player(self):
        subprocess.run([sys.executable, '-c',
            "import sys; import ddm.settings_control; "
            "assert not {'PySide6','ddm.app','ddm.dialogs','ddm.player','mpv'}.intersection(sys.modules)"],
            cwd=ROOT, check=True, timeout=15)

    def test_guide_replay_after_settings_close(self):
        host = self.host
        host.open_guide = Mock()
        dialog = host._create_settings_dialog()
        dialog.navigation.add_guide_entry.assert_called_once_with(dialog)
        dialog.finished.emit(Dialog.Rejected)
        self.app.processEvents()
        host.open_guide.assert_not_called()
        dialog.setProperty('guideRequested', 'login')
        dialog.finished.emit(Dialog.Rejected)
        self.app.processEvents()
        host.open_guide.assert_called_once_with(replay=True, action='login')
        host.open_guide.reset_mock()
        with patch('ddm.settings_process.SettingsProcess', Process):
            host._get_settings_process().guideRequested.emit('login')
        self.app.processEvents()
        host.open_guide.assert_called_once_with(replay=True, action='login')

    def test_sidebar_entry_preserves_normal_and_process_modes(self):
        host = self.host
        self.assertFalse(host.settings_control.streamer_rooms()['1001']['clip_recording_available'])
        host.recorder = SimpleNamespace(background_clip_factory=object())
        dialog = host._create_settings_dialog()
        dialog.exec.return_value = Dialog.Accepted
        with patch.object(host, '_create_settings_dialog', return_value=dialog) as normal, \
                patch.object(host, '_apply_settings_dialog', return_value=True), \
                patch.dict('os.environ', {'DDM_SETTINGS_PROCESS': '0'}):
            self.assertTrue(host._open_sidebar_settings())
            normal.assert_called_once_with()
        with patch('ddm.settings_process.SettingsProcess', Process), \
                patch.object(host, '_sc_preview_context', return_value={'fixture': True}), \
                patch.dict('os.environ', {'DDM_SETTINGS_PROCESS': '1'}):
            self.assertFalse(host._open_sidebar_settings())
        host._settings_process.open.assert_called_once_with(
            host.settings, host.shortcuts, {'fixture': True}, streamer_rooms=host.settings_control.streamer_rooms(),
            requested_at=ANY)
        room = host._settings_process.open.call_args.kwargs['streamer_rooms']['1001']
        self.assertEqual((room['name'], room['followed']), ('主播', True))
        self.assertTrue(room['clip_recording_available'])

    def test_update_and_monitor_entries_open_the_requested_worker_page(self):
        host = self.host
        with patch('ddm.settings_process.SettingsProcess', Process), \
                patch.object(host, '_create_settings_dialog') as modal, \
                patch.object(host, '_sc_preview_context', return_value={}), \
                patch.dict('os.environ', {'DDM_SETTINGS_PROCESS': '1'}):
            for page in ('updates', 'streamer_defaults'):
                self.assertFalse(host.open_settings(page))
                self.assertEqual(host._settings_process.open.call_args.kwargs['page'], page)
        modal.assert_not_called()

    def test_all_entries_reuse_the_local_settings_window(self):
        host = self.host
        for process_mode in ('0', '1'):
            with self.subTest(process_mode=process_mode), \
                    patch.dict('os.environ', {'DDM_SETTINGS_PROCESS': process_mode}), \
                    patch.object(host, '_get_settings_process') as worker:
                dialog = host._create_settings_dialog()

                def open_from_other_entries():
                    self.assertEqual(dialog.exec.call_count, 1)
                    for page in ('streamer_defaults', 'danmaku', 'recording', 'updates', 'plugins'):
                        self.assertFalse(host.open_settings(page))
                        dialog.nav.setCurrentRow.assert_called_with(Dialog.PAGE_INDEX[page])
                    self.assertFalse(host._open_sidebar_settings())
                    dialog.nav.setCurrentRow.assert_called_with(Dialog.PAGE_INDEX['plugins'])
                    self.assertEqual(dialog.activateWindow.call_count, 6)
                    return Dialog.Rejected

                dialog.exec.side_effect = open_from_other_entries
                with patch.object(host, '_create_settings_dialog', return_value=dialog) as create:
                    self.assertFalse(host.open_settings('general'))
                create.assert_called_once()
                worker.assert_not_called()
                dialog.exec.assert_called_once()

    def test_sidebar_and_monitor_reuse_worker_without_building_another_snapshot(self):
        host = self.host
        process = host._settings_process = Process(host)
        process.focus.return_value = True
        with patch.dict('os.environ', {'DDM_SETTINGS_PROCESS': '1'}), \
                patch.object(host, '_create_settings_dialog', side_effect=AssertionError('Second dialog')) as local, \
                patch.object(host, '_sc_preview_context') as snapshot:
            self.assertFalse(host.open_settings('streamer_defaults'))
            self.assertFalse(host.open_settings('danmaku'))
            self.assertFalse(host._open_sidebar_settings())
        self.assertEqual([call.args for call in process.focus.call_args_list],
                         [('streamer_defaults',), ('danmaku',), (None,)])
        local.assert_not_called()
        snapshot.assert_not_called()
        process.open.assert_not_called()

    def test_late_focus_reply_does_not_override_newer_local_request(self):
        from ddm.settings_process import PREFIX, SettingsProcess

        client = SettingsProcess(self.host)
        reopen = Mock()
        client.reopenRequested.connect(reopen)
        client.visible = True
        with patch.object(client, '_send') as send:
            self.assertTrue(client.focus('streamer_defaults'))
        request = send.call_args.args[0]
        client.visible = False
        self.assertFalse(client.focus('danmaku'))
        reply = {'kind': 'focus-missed', 'serial': request['serial'], 'page': request['page']}
        wire = (PREFIX + json.dumps(reply) + '\n').encode('utf-8')
        with patch.object(client.process, 'readAllStandardOutput', return_value=wire):
            client._read()
        reopen.assert_not_called()

    def test_streamer_snapshot_includes_sidebar_folder_order_and_default_membership(self):
        sidebar = self.host.sidebar
        sidebar.folders = [{'id': 'music', 'name': '音乐'}, {'id': 'default', 'name': '关注'}]
        sidebar.default_folder = lambda: sidebar.folders[1]
        sidebar.folder_for = lambda room_id: 'music' if room_id == '1002' else ''
        sidebar.rooms = lambda: [{'room_id': '1001'}, {'room_id': '1002'}]
        rooms = self.host.settings_control.streamer_rooms()
        self.assertEqual((rooms['1002']['folder_id'], rooms['1002']['folder_order']), ('music', 0))
        self.assertEqual((rooms['1001']['folder'], rooms['1001']['folder_order']), ('关注', 1))

    def test_priority_picker_searches_and_adds_last_two_of_102_owned_rooms(self):
        from ddm.bili_intimacy import fetch_my_medals
        from ddm.settings_viewing import PriorityDialog

        items = [dict(room_info=dict(room_id=70000+i), medal=dict(target_id=80000+i, is_lighted=i % 2))
                 for i in range(102)]
        pages = [dict(code=0, data=dict(total_number=102, list=items[start:start+50],
                                      page_info=dict(current_page=start//50+1, total_page=3)))
                 for start in range(0, 102, 50)]
        with patch('ddm.bili_intimacy.request_json', side_effect=pages):
            medals = fetch_my_medals({}, lambda: False)
        rooms = [dict(room_id=str(1000+i), uid=80000+i) for i in range(103)]
        self.host.sidebar.rooms = lambda: rooms
        self.host.bili_intimacy = SimpleNamespace(request_medals=lambda reply: reply(medals, ''))
        dialog = PriorityDialog({r['room_id']: '示例主播' for r in rooms}, [])
        self.addCleanup(dialog.deleteLater)
        cards = dialog.picker
        cards.load()
        self.host.settings_control._request_medals(
            lambda data, error: cards.receive_medals(cards.pending, data, error))
        self.assertEqual(sum(len(row) for row in cards.model.rows if isinstance(row, list)), 102)
        for rid in ('1100', '1101'):
            cards.search.setText(rid)
            cards.select_first()
        self.assertEqual(dialog.priority, ['1100', '1101'])
        self.assertIn('未点亮', dialog.listing.item(0).text())
        self.assertIn('已点亮', dialog.listing.item(1).text())

    def test_medals_read_on_demand_without_passing_account_to_settings(self):
        host = self.host
        host._platform_info_running = set()
        from ddm.bili_intimacy_service import BiliIntimacyService
        host.bili_intimacy = BiliIntimacyService(host)
        client = host._settings_process = Mock(visible=True, closing=False)
        from ddm.bili_intimacy import MedalIndex
        medals = MedalIndex({'501': False, '502': True}, {'999': ('501', False), '111': ('502', True)})
        host.sidebar.rooms = lambda: [{'room_id': '101', 'uid': 501}, {'room_id': '102'},
                                      {'room_id': 'other:111', 'uid': 502}]
        message = {'kind': 'viewing-medals', 'token': 'fixture'}
        with patch('ddm.bili._cookies', return_value={}):
            host.settings_control.settings_host_request(message)
        self.assertIn('登录', client._send.call_args.args[0]['error'])
        with patch('ddm.bili._cookies', return_value={'SESSDATA': 'secret'}), \
                patch('ddm.bili_intimacy.fetch_my_medals', return_value=medals) as fetch:
            service = host.bili_intimacy
            cookies = {'SESSDATA': 'secret'}
            service.sync_account(cookies)
            service.medals.request(cookies)
            host.settings_control.settings_host_request(message)
            for _ in range(100):
                if not host._platform_info_running:
                    break
                QTest.qWait(10)
            self.assertEqual(service.medals.rooms, medals)
            service.medals.request(cookies)
            fetch.assert_called_once()
            service.sync_account({'SESSDATA': 'different'})
            self.assertIsNone(service.medals.rooms)
        self.assertFalse(host._platform_info_running)
        self.assertEqual(client._send.call_args.args[0], {
            'kind': 'viewing-medals-result', 'token': 'fixture', 'medals': {'101': False}, 'error': ''})

    def test_streamer_quality_reads_platform_in_worker_and_reuses_visible_tiers(self):
        host = self.host
        host._platform_info_running = set()
        host._tile_of = Mock(return_value=None)
        worker_threads = []
        replies = []

        def options(room_id):
            worker_threads.append(get_ident())
            self.assertEqual(room_id, 'fixture:7')
            return [{'qn': 8, 'desc': '原画'}, {'qn': 2, 'desc': '流畅'}]

        plugin = SimpleNamespace(room_quality_options=Mock(side_effect=options), label='测试平台')
        host.plugins.platform_for = Mock(return_value=plugin)
        host.plugins.platforms = {'fixture': plugin}
        host.sidebar.rooms = lambda: [{'room_id': 'fixture:7', 'uname': '主播'}]
        self.assertEqual(host.settings_control.streamer_rooms()['fixture:7']['platform'], '测试平台')
        host.settings_control.request_streamer_quality('fixture:7', lambda values, error: replies.append((values, error)))
        host.settings_control.request_streamer_quality('fixture:7', lambda values, error: replies.append((values, error)))
        for _ in range(100):
            if not host._platform_info_running:
                break
            QTest.qWait(10)
        self.assertFalse(host._platform_info_running)
        self.assertEqual(len(replies), 2)
        self.assertEqual(replies[0], ([{'qn': 8, 'label': '原画'}, {'qn': 2, 'label': '流畅'}], ''))
        self.assertEqual(replies[1], replies[0])
        self.assertEqual(len(worker_threads), 1)
        self.assertNotEqual(worker_threads[0], get_ident())
        host._tile_of.return_value = SimpleNamespace(quality_options=[{'qn': 13, 'desc': '当前可用'}])
        host.settings_control.request_streamer_quality('fixture:7', lambda values, error: replies.append((values, error)))
        self.assertEqual(replies[-1], ([{'qn': 13, 'label': '当前可用'}], ''))
        plugin.room_quality_options.assert_called_once_with('fixture:7')

    def test_process_is_reused_and_old_signal_entries_keep_host_parent(self):
        host = self.host
        with patch('ddm.settings_process.SettingsProcess', Process):
            process = host._get_settings_process()
            self.assertIs(host._get_settings_process(), process)
        self.assertIs(process.parent(), host)
        with patch.object(host, '_apply_settings_dialog') as apply:
            process.saved.emit({'shortcuts': {'focus': 'G'}})
            self.assertEqual(apply.call_args.args[0].shortcuts()['focus'], 'G')
        process.occlusionChanged.emit()
        host.wall._quick_danmaku_layer.show.assert_called_once_with()
        process.failed.emit('fixture error')
        self.assertEqual(host._show_notice.call_args.kwargs['on_click'], host.open_settings)
        session = host._settings_host = Mock()
        process.closed.emit()
        self.assertIsNone(host._settings_host)
        session.close.assert_called_once_with()

    def test_autosave_signals_apply_and_acknowledge_without_closing(self):
        host = self.host
        dialog = host._create_settings_dialog()
        with patch.object(host, '_apply_settings_dialog') as apply:
            dialog.auto_save.requested.emit({'settings': {'default_volume': 17}})
            adapter = apply.call_args.args[0]
            self.assertEqual(adapter.settings(), {'default_volume': 17})
            self.assertTrue(adapter.auto_saving)
            self.assertFalse(adapter.restart_requested)
            dialog.auto_save.acknowledge.assert_called_once_with()
            apply.side_effect = PermissionError('fixture write failure')
            dialog.auto_save.requested.emit({'settings': {'default_volume': 19}})
            dialog.auto_save.acknowledge.assert_called_with('fixture write failure')
        with patch('ddm.settings_process.SettingsProcess', Process):
            process = host._get_settings_process()
        with patch.object(host, '_apply_settings_dialog') as apply:
            process.autoSaveRequested.emit({'changes': {'settings': {'default_volume': 21}}})
            self.assertEqual(apply.call_args.args[0].settings(), {'default_volume': 21})
            process._send.assert_called_once_with({'kind': 'auto-saved', 'error': ''})
        host.close.assert_not_called()

    def test_worker_auto_wear_medal_round_trips_without_refreshing_danmaku(self):
        from ddm.settings_process import SettingsProcess

        host = self.host
        key = 'bili_auto_wear_medal'
        self.assertIs(SettingsProcess._snapshot(host.settings, {}, {})['settings'][key], False)
        with patch('ddm.settings_process.SettingsProcess', Process):
            process = host._get_settings_process()
        for enabled in (True, False):
            process.autoSaveRequested.emit({'changes': {'settings': {key: enabled}}})
            process._send.assert_called_with({'kind': 'auto-saved', 'error': ''})
            self.assertIs(host.settings[key], enabled)
            saved = self.save.call_args.args[0]['settings']
            self.assertIs(SettingsProcess._snapshot(saved, {}, {})['settings'][key], enabled)
        host.apply_danmaku_settings.assert_not_called()

    def test_remote_save_merges_current_shortcuts_and_ignores_empty_or_closing(self):
        host = self.host
        with patch.object(host, '_apply_settings_dialog') as apply:
            host._remote_settings_saved({'settings': {}})
            apply.assert_not_called()
            host._remote_settings_saved({'settings': {'freeze_watch': False}, 'shortcuts': {'mute': 'N'}})
            dialog, before = apply.call_args.args
            self.assertEqual(before, ({'alpha'}, {'p': 'alpha'}, set()))
            self.assertEqual(dialog.settings(), {'freeze_watch': False})
            host.shortcuts['focus'] = 'H'
            self.assertEqual(dialog.shortcuts(), {'focus': 'H', 'mute': 'N'})
            host._closing = True
            host._remote_settings_saved({'settings': {'freeze_watch': True}})
            self.assertEqual(apply.call_count, 1)

    def test_host_session_creation_gate_and_close_clear_before_callback(self):
        host = self.host
        host._settings_process = Mock()
        with patch('ddm.settings_host.SettingsHost') as factory:
            host._settings_host_request({'kind': 'host-save'})
            factory.assert_not_called()
            message = {'kind': 'host-page', 'page': 'plugins'}
            host._settings_host_request(message)
            session = factory.return_value
            factory.assert_called_once_with(host, host._settings_process, message)
            host._settings_host_request({'kind': 'host-save'})
            self.assertEqual(session.handle.call_count, 2)
            session.close.side_effect = lambda: self.assertIsNone(host._settings_host)
            host._close_settings_host()
            host._close_settings_host()
            session.close.assert_called_once_with()
            host._closing = True
            host._settings_host_request(message)
            self.assertEqual(factory.call_count, 1)

    def test_settings_shutdown_does_not_reshow_the_quick_surface(self):
        host = self.host
        with patch('ddm.settings_process.SettingsProcess', Process):
            process = host._get_settings_process()
        host.wall._quick_danmaku_layer.show.reset_mock()
        host._closing = True
        process.occlusionChanged.emit()
        host.wall._quick_danmaku_layer.show.assert_not_called()
        host._closing = False
        process.occlusionChanged.emit()
        host.wall._quick_danmaku_layer.show.assert_called_once_with()

    def test_update_page_is_reused_and_release_signal_keeps_old_target(self):
        host = self.host
        with patch('ddm.online_ui.AppUpdatePage', UpdatePage):
            page = host._get_update_page({'auto_update': True})
            self.assertIs(page.parent(), host)
            page.auto.setChecked.assert_called_with(True)
            self.assertIs(host._get_update_page({'auto_update': False}), page)
            page.auto.setChecked.assert_called_with(False)
            page.releaseChecked.emit({'version': 'fixture'})
            host._set_app_update.assert_called_once_with({'version': 'fixture'})

    def test_dialog_factory_compatibility_entry_and_page_wiring(self):
        host = self.host
        host._available_update = {'version': '9.0'}
        host._plugin_update_offers = [{'id': 'alpha', 'version': '2'}]
        host._plugin_catalog_offers = [{'id': 'beta', 'version': '1'}]
        dialog = host._create_settings_dialog({'auto_update': True}, {'focus': 'G'})
        self.assertIsInstance(dialog, Dialog)
        self.assertIs(dialog.parent(), host)
        self.assertEqual(dialog.initial_shortcuts, {'focus': 'G'})
        self.assertEqual(dialog.options['streamer_rooms']['1001']['name'], '主播')
        self.assertEqual(host.settings['seen_update_entry_versions'], {'app': '9.0', 'alpha': '2'})
        self.save.assert_called_once()
        preview = Mock()
        with patch.object(host, '_sc_preview_context', return_value={'fixture': True}):
            dialog.pageCreated.emit(3, SimpleNamespace(sync_blocking=Mock(), super_chat_placement=preview))
        preview.set_preview_context.assert_called_once_with({'fixture': True})
        class Store(QObject):
            offersChanged = Signal(object)
        store = Store(host)
        store.set_downloads = Mock()
        store._catalog_ready = Mock()
        dialog.pageCreated.emit(1, SimpleNamespace(store_page=store))
        store.set_downloads.assert_called_once_with(host.app_updates.plugin_downloads.return_value)
        store._catalog_ready.assert_called_once_with(host._plugin_catalog_offers)
        store.offersChanged.emit([])
        host._set_plugin_updates.assert_called_once_with([])
        update = SimpleNamespace(jobs=[], plan_path='', _checked=False, offer=None,
                                 _release_ready=Mock(), _busy=Mock())
        dialog.pageCreated.emit(2, update)
        update._release_ready.assert_called_once_with(host._available_update)
        update.jobs = [object()]
        dialog.pageCreated.emit(2, update)
        self.assertEqual(update._release_ready.call_count, 1)
        dialog.updatesViewed.emit({'alpha': '2'})
        host._remember_updates.assert_called_once_with({'alpha': '2'})

    def test_hidden_host_factory_requests_contribution_only_general_page(self):
        dialog = self.host._create_settings_dialog({'default_volume': 17}, {}, hosted=True)
        self.assertIsInstance(dialog, Dialog)
        self.assertTrue(dialog.options['hosted'])
        dialog.set_host_layout.assert_called_once_with(portrait=False)
        self.assertEqual(dialog.initial_settings['default_volume'], 17)

    def test_accept_cancel_and_failure_always_release_dialog(self):
        host = self.host
        for outcome in ('cancel', 'accept', 'error'):
            with self.subTest(outcome=outcome):
                dialog = host._create_settings_dialog()
                dialog.exec.return_value = Dialog.Accepted if outcome == 'accept' else Dialog.Rejected
                if outcome == 'error':
                    dialog.exec.side_effect = RuntimeError('fixture error')
                with patch.object(host, '_create_settings_dialog', return_value=dialog), \
                        patch.object(host, '_apply_settings_dialog', return_value=True) as apply:
                    if outcome == 'error':
                        with self.assertRaisesRegex(RuntimeError, 'fixture error'):
                            host.open_settings('plugins')
                    else:
                        self.assertEqual(host.open_settings('plugins'), outcome == 'accept')
                    self.assertEqual(apply.call_count, int(outcome == 'accept'))
                    dialog.nav.setCurrentRow.assert_called_with(1)
                    dialog.plugin_page.tabs.setCurrentIndex.assert_called_with(1)
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                self.assertFalse(isValid(dialog))

    def test_apply_preserves_state_save_and_runtime_application_order(self):
        host = self.host
        dialog = host._create_settings_dialog()
        dialog.settings.return_value = {'freeze_watch': False, 'volume_normalization': True,
                                        'volume_normalization_curve': {'preset': 'spotify'}}
        dialog.shortcuts.return_value = {'focus': 'G'}
        player = Mock()
        host.players['fixture'] = player
        order = []
        self.save.side_effect = lambda _: order.append('save')
        for name in ('_sync_recording_switch', '_sync_replay_scope', 'apply_danmaku_settings', 'apply_preview_settings'):
            getattr(host, name).side_effect = lambda name=name: order.append(name)
        before = ({'alpha'}, {'p': 'alpha'}, set())
        self.assertTrue(host._apply_settings_dialog(dialog, before))
        self.assertEqual(order, ['save', '_sync_recording_switch', '_sync_replay_scope',
                                 'apply_danmaku_settings', 'apply_preview_settings'])
        self.assertFalse(player.freeze_watch)
        player.set_volume_normalization.assert_called_once_with(True, {'preset': 'spotify'})
        self.assertEqual(host.state['ui']['shortcuts'], {'focus': 'G'})
        host.refresh_skin.assert_not_called()
        host._sync_platform_rooms.assert_not_called()
        host.app_updates.sync_app_check_setting.assert_not_called()
        host._update_notice.dismiss.assert_called_once_with()
        self.assertEqual(vars(host.settings_control), {'host': host})

    def test_saving_auto_update_changes_the_running_schedule(self):
        host = self.host
        from ddm.settings_autosave_apply import apply_changes
        updates = []
        host.app_updates.sync_app_check_setting.side_effect = lambda: updates.append(host.settings['auto_update'])
        apply_changes(host, {'settings': {'auto_update': True}})
        apply_changes(host, {'settings': {'auto_update': False}})
        self.assertEqual(updates, [True, False])
        self.assertFalse(host.state['settings']['auto_update'])

    def test_apply_plugin_change_and_restart_or_update_plan_keep_original_precedence(self):
        host = self.host
        dialog = host._create_settings_dialog()
        dialog.enabled_plugins.return_value = None
        dialog.restart_requested = True
        dialog._loaded_pages[2] = SimpleNamespace(install_requested=True)
        dialog.update_page = SimpleNamespace(plan_path='fixture-plan')
        host._apply_settings_dialog(dialog, ({'alpha'}, {'p': 'alpha'}, set()))
        self.assertIsNone(host.plugins.enabled)
        host.refresh_skin.assert_called_once_with()
        host._sync_platform_rooms.assert_called_once_with()
        self.assertEqual(host._update_plan, 'fixture-plan')
        self.assertFalse(host._restart_requested)
        host.close.assert_called_once_with()
        host.close.reset_mock()
        dialog._loaded_pages.clear()
        host._apply_settings_dialog(dialog, (None, {'p': 'alpha'}, set()))
        self.assertTrue(host._restart_requested)
        host.close.assert_called_once_with()

    def test_presentation_only_save_does_not_reapply_danmaku_styles(self):
        host = self.host
        host.settings['settings_segment_motion'] = False
        dialog = host._create_settings_dialog()
        dialog.settings.return_value = {'settings_segment_motion': True}
        host._apply_settings_dialog(dialog, ({'alpha'}, {'p': 'alpha'}, set()))
        host.apply_danmaku_settings.assert_not_called()
        self.assertTrue(host.settings['settings_segment_motion'])
        self.save.assert_called()
        dialog.settings.return_value = {'danmaku_font_size': 17}
        host._apply_settings_dialog(dialog, ({'alpha'}, {'p': 'alpha'}, set()))
        host.apply_danmaku_settings.assert_called_once_with()

    def test_app_icon_autosave_updates_the_host_and_worker(self):
        from ddm.settings_autosave_apply import apply_changes

        host = self.host
        host._settings_process = Mock()
        with patch('ddm.app_icon.apply_icon') as apply_icon:
            apply_changes(host, {'settings': {'app_icon_style': 'b'}})
        self.assertEqual(host.settings['app_icon_style'], 'b')
        self.assertEqual(self.save.call_args.args[0]['settings']['app_icon_style'], 'b')
        apply_icon.assert_called_once_with('b', host)
        host._settings_process.push_settings.assert_called_once_with({'app_icon_style': 'b'})
        host.apply_danmaku_settings.assert_not_called()

    def test_glass_autosave_updates_open_announcement(self):
        from ddm.notice_dialog import NoticeDialog
        from ddm.settings_autosave_apply import apply_changes

        host = self.host
        announcement = NoticeDialog('官方公告', '维护通知', '我知道了', settings=host.settings)
        self.addCleanup(announcement.deleteLater)
        host.notice_control = SimpleNamespace(official_announcement=SimpleNamespace(reader=announcement))
        apply_changes(host, {'settings': {'settings_glass_enabled': True, 'settings_glass_opacity': 48}})
        self.assertIs(announcement.property('settings_glass_enabled'), True)
        self.assertEqual(announcement.property('settings_glass_opacity'), 48)
        apply_changes(host, {'settings': {'settings_glass_enabled': False}})
        self.assertIs(announcement.property('settings_glass_enabled'), False)

    def test_plugin_selection_autosave_only_updates_affected_features(self):
        from ddm.settings_autosave_apply import apply_changes

        host = self.host
        host.plugins.plugins = [SimpleNamespace(skin={}, context=SimpleNamespace(name='artwork'))]
        host.plugins.enabled = None
        for enabled in (['alpha', 'artwork'], None):
            apply_changes(host, {'enabled_plugins': enabled})
            self.assertEqual(host.plugins.enabled, None if enabled is None else set(enabled))
        host.refresh_skin.assert_not_called()
        host._sync_platform_rooms.assert_not_called()
        for name in ('_refresh_shortcuts', '_sync_recording_switch', 'apply_danmaku_settings', 'apply_preview_settings'):
            getattr(host, name).assert_not_called()
        self.assertEqual(self.save.call_count, 2)
        self.assertEqual(self.save.call_args.kwargs, {'raise_errors': True})

        apply_changes(host, {'enabled_plugins': ['artwork']})
        host._sync_platform_rooms.assert_called_once_with()
        host.refresh_skin.assert_not_called()
        host.refresh_skin.side_effect = lambda: host.settings.update(skin_package_owner='')
        apply_changes(host, {'enabled_plugins': []})
        host.refresh_skin.assert_called_once_with()
        host._sync_platform_rooms.assert_called_once_with()
        self.assertEqual(self.save.call_args.args[0]['settings']['skin_package_owner'], '')

    def test_mixed_settings_and_plugin_removal_keep_full_save(self):
        from ddm.settings_autosave_apply import apply_changes

        host = self.host
        apply_changes(host, {'enabled_plugins': [], 'settings': {'default_volume': 50}})
        self.assertEqual(host.settings['default_volume'], 50)
        host.apply_danmaku_settings.assert_called_once_with()
        host.plugins._removed.add('alpha')
        apply_changes(host, {'enabled_plugins': None})
        self.assertIsNone(host.plugins.enabled)
        self.assertEqual(host.apply_danmaku_settings.call_count, 2)

    def test_banner_only_save_restyles_existing_notices_without_reapplying_danmaku(self):
        from ddm.notification_center import NoticeRow
        host = self.host
        dialog = host._create_settings_dialog()
        dialog.settings.return_value = {'notice_banner_enabled': False}
        card = SimpleNamespace(artwork=object(), update=Mock())
        with patch.object(host, 'findChildren', side_effect=lambda cls: [card] if cls is NoticeRow else []), \
                patch('ddm.room_artwork.style_room_notice') as restyle:
            host._apply_settings_dialog(dialog, ({'alpha'}, {'p': 'alpha'}, set()))
        restyle.assert_called_once_with(card, card.artwork)
        card.update.assert_not_called()
        self.assertFalse(host.settings['notice_banner_enabled'])
        host.apply_danmaku_settings.assert_not_called()
        self.save.assert_called_once()

    def test_tray_menu_only_save_is_persisted_without_reapplying_danmaku(self):
        from ddm.tray_menu import tray_menu_choices
        host = self.host
        dialog = host._create_settings_dialog()
        choices = tray_menu_choices(None)
        choices[0]['enabled'] = False
        dialog.settings.return_value = {'tray_context_menu': choices}
        host._apply_settings_dialog(dialog, ({'alpha'}, {'p': 'alpha'}, set()))
        self.assertEqual(host.settings['tray_context_menu'], choices)
        host.apply_danmaku_settings.assert_not_called()
        self.save.assert_called_once()

    def test_sc_preview_context_uses_current_surface_and_fullscreen_source(self):
        host = self.host
        viewport = Mock()
        viewport.width.return_value, viewport.height.return_value = 0, 80
        viewport.mapTo.return_value = QPoint(2, 3)
        panel = Mock()
        panel.body.viewport.return_value = viewport
        panel.width.return_value, panel.height.return_value = 100, 90
        panel.super_chats._events = []
        host.wall.danmaku = panel
        host.wall.danmaku_target_tile = Mock(return_value=None)
        context = host._sc_preview_context()
        self.assertEqual(context['panel'], {'size': [1, 80], 'cards': [{'message': '', 'collapsed': False}],
            'outer_size': [100, 90], 'viewport_rect': [2, 3, 0, 80]})
        video = Mock()
        video.width.return_value, video.height.return_value = 160, 90
        video.super_chat_overlay.chats = [{'text': 'fixture'}]
        video.super_chat_overlay.presentation.is_collapsed.return_value = True
        host._fullscreen_tile = SimpleNamespace(video_danmaku=video)
        self.assertEqual(host._sc_preview_context()['video']['cards'], [{'message': 'fixture', 'collapsed': True}])


if __name__ == '__main__':
    unittest.main()
