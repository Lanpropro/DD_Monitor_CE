"""Offline recording service ownership, tail safety and segment lease regression."""
import errno
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from xml.etree.ElementTree import fromstring

from requests.exceptions import Timeout
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ddm.recording import RecordingManager, RecordingSession, _Session
from ddm.recording_output import default_recording_directory
from ddm.recording_service import RecordingService
from ddm.auto_recording import AutoRecording
from ddm.app_notices import AppNotices
from ddm.bili_workers import RecordingStreamResolver, StreamResolver
from ddm.capture_control import CaptureControl
from ddm.recording_session import BackgroundRecordingSource
from ddm.tile_widgets import Tile
from ddm.windows_recording_notifications import toast_xml
from ddm.plugins import PluginContext, PluginManager

APP = QApplication.instance() or QApplication([])


class RecordingServiceTests(unittest.TestCase):
    def test_default_directory_follows_program_drive_access_and_redirected_videos(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        app = root / 'program'
        app.mkdir()
        videos = root / '用户视频'
        target = videos / 'DD监控室CE'
        output = app / 'recordings'
        self.enterContext(patch('ddm.config.REPO', str(app)))
        self.enterContext(patch('PySide6.QtCore.QStandardPaths.writableLocation', return_value=str(videos)))
        with patch.dict(os.environ, SystemDrive=app.drive or 'C:'):
            if app.drive:
                self.assertEqual(default_recording_directory(), target)
        with patch.dict(os.environ, SystemDrive='Z:' if app.drive != 'Z:' else 'Y:'):
            self.assertEqual(default_recording_directory(refresh=True), output)
            self.assertFalse(output.exists())
            with patch.dict(os.environ, PUBLIC=str(root)):
                self.assertEqual(default_recording_directory(refresh=True), target)
            if os.name == 'nt':
                with patch('winreg.OpenKey'), patch('winreg.QueryValueEx', return_value=(str(app), 1)):
                    self.assertEqual(default_recording_directory(refresh=True), target)
            with patch('ddm.recording_output.tempfile.TemporaryDirectory', side_effect=PermissionError):
                self.assertEqual(default_recording_directory(refresh=True), target)
            with patch('ddm.recording_output.tempfile.TemporaryDirectory', side_effect=OSError(errno.ENOSPC, 'full')):
                self.assertEqual(default_recording_directory(refresh=True), output)
            with patch('ddm.recording_output.tempfile.TemporaryDirectory') as probe:
                self.assertEqual(default_recording_directory(), output)
                probe.assert_not_called()
            output.mkdir()
            with patch('ddm.recording_output.tempfile.NamedTemporaryFile', side_effect=PermissionError):
                self.assertEqual(default_recording_directory(refresh=True), target)
            self.assertEqual(list(output.iterdir()), [])
            output.rmdir()
            output.touch()
            self.assertEqual(default_recording_directory(refresh=True), target)
        self.assertFalse(videos.exists())

    def test_automatic_recording_uses_default_and_announces_actual_directory_once(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / 'recordings'
        settings = {'recording_dir': '  '}
        recorder = RecordingManager(settings, source_resolver=Mock())
        recorder.timer.stop()
        host = SimpleNamespace(settings=settings, recorder=recorder, _closing=False, capture_control=Mock())
        service = RecordingService(SimpleNamespace(window=host, _active=True))
        notices = AppNotices(host)
        notices.show_notice = Mock()
        host._show_notice = Mock()
        recorder.noticeWithRoom.connect(notices.record_notice)
        source = BackgroundRecordingSource(dict(room_id='1', uname='测试'), None)
        with patch('ddm.recording_output.default_recording_directory', return_value=folder), \
                patch('ddm.recording.ffmpeg_path', return_value='fixture-ffmpeg'), \
                patch.object(recorder, '_free_enough', return_value=True):
            self.assertEqual(service.options()['directory'], str(folder))
            self.assertFalse(folder.exists())
            self.assertTrue(recorder.start_background(source))
            session = recorder.sessions[source]
            self.assertEqual(session.folder, folder)
            self.assertTrue(folder.is_dir())
            notices.show_notice.assert_not_called()
            with patch('ddm.recording.subprocess.Popen'), patch('ddm.recording._adopt_process'):
                recorder._launch(session, 'https://example.invalid/test.flv', {})
            self.assertNotIn('_recording_folder', session.room)
            recorder._announce_start(session, '再次开始自动录制')
            notices.show_notice.assert_called_once()
            args, action = notices.show_notice.call_args
            self.assertIn(str(folder), args[0])
            self.assertEqual(action['action_text'], '打开文件夹')
            with patch('PySide6.QtGui.QDesktopServices.openUrl', return_value=True) as opened:
                action['on_click']()
                self.assertEqual(Path(opened.call_args.args[0].toLocalFile()), folder)
            recorder.sessions.clear()
            settings['recording_dir'] = str(folder.parent / '自定义')
            self.assertEqual(service.options()['directory'], settings['recording_dir'])
            self.assertEqual(recorder.background_directory('normal'), settings['recording_dir'])

    def test_default_directory_errors_do_not_start_background_or_redirect_explicit_paths(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        occupied = root / 'blocked'
        occupied.touch()
        recorder = RecordingManager({}, source_resolver=Mock())
        recorder.timer.stop()
        messages = []
        recorder.notice.connect(messages.append)
        source = BackgroundRecordingSource(dict(room_id='1'), None)
        with patch('ddm.recording.ffmpeg_path', return_value='fixture-ffmpeg'), \
                patch('ddm.recording_output.default_recording_directory', return_value=occupied):
            self.assertFalse(recorder.start_background(source))
            self.assertIn('选择可写的保存目录', messages[-1])
            recorder.settings['recording_dir'] = str(root)
            with patch.object(recorder, '_free_enough', return_value=False):
                self.assertFalse(recorder.start_background(source))
            self.assertIn('剩余空间不足', messages[-1])
            recorder.source_resolver.assert_not_called()

    def test_manual_cache_waits_for_same_room_quality_switch_after_clean_eof(self):
        with tempfile.TemporaryDirectory() as folder:
            tile = Mock(room={'room_id': '1', 'live': True}, stream_codec='avc',
                        stream_url='https://example.invalid/old', stream_headers={})
            recorder = RecordingManager({}, source_resolver=Mock())
            recorder.timer.stop()
            pending = {tile}
            recorder.playback_pending = pending.__contains__
            session = RecordingSession(tile, {}, False, Path(folder), 'avc')
            recorder.sessions[tile] = session
            session.manual_replay = True
            session.url = tile.stream_url
            session.chunk = 1
            session.process = Mock(returncode=0, **{'poll.return_value': 0})
            with patch.object(recorder, '_free_enough', return_value=True):
                recorder._poll()
            self.assertIs(recorder.sessions.get(tile), session)
            self.assertTrue(session.manual_replay)
            self.assertIsNone(session.process)
            self.assertGreater(session.retry_at, 0)
            session.retry_at = 1
            recorder._poll()
            recorder.source_resolver.assert_not_called()
            pending.clear()
            tile.stream_url = 'https://example.invalid/new'
            def resume(cache, url, headers):
                cache.process = Mock()
                cache.retry_at = 0

            with patch.object(recorder, '_launch', side_effect=resume) as launch, patch.object(recorder, '_say') as say:
                recorder.on_resolved(tile)
                launch.assert_called_once_with(session, tile.stream_url, {})
                say.assert_not_called()
            session.process = None
            recorder.stop(tile)
            self.assertNotIn(tile, recorder.sessions)

    def test_pending_cache_retries_after_failure_but_not_after_manual_stop(self):
        for stop in (True, False):
            with self.subTest(stop=stop):
                tile = Mock(room={'room_id': '1', 'live': True}, stream_url='https://example.invalid/old',
                            stream_headers={})
                recorder = RecordingManager({}, source_resolver=Mock())
                recorder.timer.stop()
                recorder.playback_pending = Mock(return_value=True)
                session = RecordingSession(tile, {}, False, Path('unused'))
                recorder.sessions[tile] = session
                session.manual_replay = True
                session.retry_at = 1
                if stop:
                    recorder.stop(tile)
                recorder.playback_pending.return_value = False
                recorder._poll()
                if stop:
                    recorder.on_resolved(tile)
                    recorder.source_resolver.assert_not_called()
                    self.assertNotIn(tile, recorder.sessions)
                else:
                    recorder.source_resolver.assert_called_once_with(session)
                    self.assertTrue(session.refreshing)

    def test_new_stream_with_same_url_only_restarts_a_finished_cache(self):
        tile = Mock(room={'room_id': '1', 'live': True}, stream_url='https://example.invalid/live',
                    stream_headers={}, stream_codec='avc')
        recorder = RecordingManager({})
        recorder.timer.stop()
        session = RecordingSession(tile, {}, False, Path('unused'), 'avc')
        recorder.sessions[tile] = session
        session.manual_replay = True
        session.url = tile.stream_url
        session.process = Mock(**{'poll.return_value': None})
        recorder.on_resolved(tile)
        self.assertFalse(session.next_url)
        session.process.poll.return_value = 0
        recorder.on_resolved(tile)
        self.assertEqual(session.next_url, tile.stream_url)

    def test_clean_eof_only_waits_for_a_pending_manual_cache_on_the_same_live_room(self):
        for manual, pending, room, live in ((True, False, '1', True), (False, True, '1', True),
                                             (True, True, '2', True), (True, True, '1', False)):
            with self.subTest(manual=manual, pending=pending, room=room, live=live):
                tile = Mock(room={'room_id': '1', 'live': True})
                recorder = RecordingManager({})
                recorder.timer.stop()
                recorder.playback_pending = Mock(return_value=pending)
                session = RecordingSession(tile, {}, False, Path('unused'))
                recorder.sessions[tile] = session
                session.manual_replay = manual
                session.process = Mock(returncode=0, **{'poll.return_value': 0})
                tile.room.update(room_id=room, live=live)
                recorder._poll()
                self.assertNotIn(tile, recorder.sessions)

    def test_background_retry_only_skips_stream_lookup_when_offline_is_confirmed(self):
        for status in (0, 2, 1, None, False):
            with self.subTest(status=status):
                resolver = RecordingStreamResolver('1001', check_status=True)
                offline = Mock()
                resolver.offline.connect(offline)
                with patch('ddm.bili._room_init', return_value={'live_status': status}) as check, \
                        patch.object(StreamResolver, 'run') as resolve:
                    resolver.run()
                check.assert_called_once_with('1001', timeout=2)
                if type(status) is int and status in (0, 2):
                    offline.assert_called_once_with()
                    resolve.assert_not_called()
                else:
                    offline.assert_not_called()
                    resolve.assert_called_once_with()

        with patch('ddm.bili._room_init', side_effect=Timeout) as check, \
                patch.object(StreamResolver, 'run') as resolve:
            RecordingStreamResolver('1001').run()
            check.assert_not_called()
            resolve.assert_called_once_with()
            resolve.reset_mock()
            RecordingStreamResolver('1001', check_status=True).run()
            check.assert_called_once_with('1001', timeout=2)
            resolve.assert_called_once_with()

        platform = SimpleNamespace(rooms_status=Mock(return_value={'fixture:1001': {
            'live': False, 'live_known': False}}))
        resolver = RecordingStreamResolver('fixture:1001', platform=platform, check_status=True)
        offline = Mock()
        resolver.offline.connect(offline)
        with patch.object(StreamResolver, 'run') as resolve:
            resolver.run()
        platform.rooms_status.assert_called_once_with(['fixture:1001'])
        offline.assert_not_called()
        resolve.assert_called_once_with()

    def test_background_recording_uses_the_recording_center_and_waits_for_next_live(self):
        with tempfile.TemporaryDirectory() as directory:
            occupied = Path(directory) / 'blocked'
            occupied.touch()
            settings = {'recording_dir': str(occupied), 'streamer_defaults': {
                '1001': {'name': '示例主播', 'recording': 720, 'auto_record': True},
                '1002': {'name': '旧配置'},
            }}
            resolve = Mock()
            recorder = RecordingManager(settings, source_resolver=resolve)
            recorder.timer.stop()
            host = SimpleNamespace(settings=settings, recorder=recorder, _closing=False,
                                   wall=SimpleNamespace(tiles=[]), _pending_capture={},
                                   refresh_status=Mock(), capture_control=Mock())
            auto = host.auto_recording = AutoRecording(host)
            service = RecordingService(SimpleNamespace(window=host, _active=True))
            transitions = []
            recorder.backgroundTransition.connect(lambda event, _room: transitions.append(event))
            live = {'1001': {'live': True, 'live_start_ts': 100}, '1002': {'live': True}}
            with patch('ddm.recording.ffmpeg_path', return_value='fixture-ffmpeg'), \
                    patch.object(recorder, '_free_enough', return_value=True):
                auto.apply_status(live)
                resolve.assert_not_called()
                settings['recording_dir'] = directory
                auto.settings_changed()
                host.refresh_status.assert_called_once_with(force=True)
                auto.apply_status(live)
                auto.apply_status(live)
                resolve.assert_called_once()
                source = auto.source_for('1001')
                self.assertEqual(source.quality, 720)
                self.assertEqual(source.room['uname'], '示例主播')
                self.assertIsNone(auto.source_for('1002'))
                row, = service.sources()
                self.assertEqual(row['state'], 'reconnecting')
                self.assertEqual(row['room']['room_id'], '1001')
                auto.apply_status({'1001': {'live': False, 'live_known': False}})
                self.assertIs(auto.source_for('1001'), source)
                recorder.sessions[source].started_at = 1
                with self.assertRaisesRegex(RuntimeError, '主播监控'):
                    service.control(row['source_id'], 'stop', session_id=row['session_id'])
                self.assertIs(auto.source_for('1001'), source)
                profile = settings['streamer_defaults']['1001']
                profile.pop('auto_record')
                auto.settings_changed()
                self.assertFalse(service.sources())
                self.assertFalse(transitions, '关闭监控不会被当作下播')
                auto.apply_status(live)
                self.assertFalse(service.sources())
                profile['auto_record'] = True
                auto.settings_changed()
                auto.apply_status({'1001': {'live': True, 'live_start_ts': 200}})
                self.assertEqual(resolve.call_count, 2)
                self.assertIsNot(auto.source_for('1001'), source)
                auto.apply_status({'1001': {'live': False}})
                self.assertFalse(service.sources())
                self.assertFalse(transitions, '尚未开录的任务下播时也不发送停止通知')
                auto.apply_status({'1001': {'live': True, 'live_start_ts': 300}})
                self.assertEqual(resolve.call_count, 3)
                session = recorder.sessions[auto.source_for('1001')]
                session.started_at = 1
                process = session.process = Mock(returncode=0)
                process.poll.return_value = None
                auto.apply_status({'1001': {'live': False}})
                self.assertFalse(transitions, '录制进程仍在收尾时不会提前通知')
                process.stdin.write.assert_called_once_with(b'q\n')
                process.poll.return_value = 0
                recorder._poll()
                auto.apply_status({'1001': {'live': False}})
                self.assertEqual(transitions, ['stopped_offline'])
                auto.apply_status({'1001': {'live': True, 'live_start_ts': 400}})
                settings['recording_enabled'] = False
                auto.settings_changed()
                self.assertFalse(service.sources())
                self.assertFalse(auto.monitored_rooms())

    def test_monitor_only_refreshes_status_and_pause_lets_an_existing_recording_finish(self):
        watched = {'name': '仅监控', 'monitor_live': True}
        recording = {'name': '自动录制', 'auto_record': True, 'windows_recording_notice': True}
        settings = {'recording_enabled': False, 'streamer_defaults': {
            '1001': watched, '1002': recording, '1003': {'name': '仅播放', 'playback': 720}}}
        recorder = SimpleNamespace(sessions={}, background_directory=Mock(return_value='capture'),
                                   start_background=Mock(return_value=True), stop=Mock())
        host = SimpleNamespace(settings=settings, recorder=recorder, _closing=False, _pending_capture={},
                               sidebar=SimpleNamespace(rooms=list), refresh_status=Mock())
        auto = host.auto_recording = AutoRecording(host)
        live = {'1001': {'live': True, 'face': 'fixture-avatar'}, '1002': {'live': True}}
        auto.settings_changed()
        self.assertEqual(set(auto.watched_rooms()), {'1001', '1002'})
        self.assertEqual(auto.apply_status(live), {'1001': 'fixture-avatar'})
        self.assertEqual([row.live for row in CaptureControl(host).monitor_rows()], [True, True])
        host.capture_control = CaptureControl(host)
        service = RecordingService(SimpleNamespace(window=host, _active=True))
        self.assertEqual({row['room_id']: row['live'] for row in service.monitoring_status()},
                         {'1001': True, '1002': True})
        auto.apply_status({'1002': {'live': False}})
        self.assertEqual({row['room_id']: row['live'] for row in service.monitoring_status()},
                         {'1001': True, '1002': False})
        recorder.start_background.assert_not_called()
        auto.apply_status({'1001': {'live': False, 'live_known': False}})
        self.assertTrue(auto.room_details['1001']['live'])

        settings['recording_enabled'] = True
        auto.settings_changed()
        auto.apply_status(live)
        source = recorder.start_background.call_args.args[0]
        self.assertIsInstance(source, BackgroundRecordingSource)
        self.assertEqual(source.room['room_id'], '1002')
        recorder.sessions[source] = SimpleNamespace(room_id='1002', recording_started_at=10, stopping=False)
        recording['monitor_live'] = False
        auto.settings_changed()
        self.assertIn('1002', auto.watched_rooms())
        self.assertTrue(auto.controls_room('1002'))
        recorder.stop.assert_not_called()
        auto.apply_status({'1002': {'live': False}})
        recorder.stop.assert_called_once_with(source, confirmed_offline=True)
        recorder.sessions.clear()
        auto.apply_status(live)
        self.assertFalse(auto.controls_room('1002'))
        self.assertNotIn('1002', auto.room_details)
        recorder.start_background.assert_called_once()

    def test_only_opted_in_recording_transitions_use_windows(self):
        host = SimpleNamespace(settings={}, _closing=False, _show_notice=Mock())
        notices = AppNotices(host)
        room = {'room_id': '1001', 'uname': '示例主播'}
        with patch('ddm.windows_recording_notifications.send_recording_notification') as send:
            notices.record_notice('示例主播 开始自动录制', room)
            send.assert_not_called()
            notices.background_recording_transition('started', room)
            send.assert_not_called()
            host.settings.update(notice_windows_recording=True, notifications_enabled=False)
            notices.background_recording_transition('started', room)
            send.assert_not_called()
            host.settings['streamer_defaults'] = {'1001': {'auto_record': True, 'windows_recording_notice': True}}
            notices.background_recording_transition('started', {'room_id': '1002', 'uname': '未开启通知'})
            send.assert_not_called()
            notices.background_recording_transition('started', room)
            notices.record_notice('示例主播 重新获取录制地址失败：网络断开；稍后重试', room)
            notices.record_notice('已保存录制：C:/fixture/示例.mp4', room)
            notices.background_recording_transition('stopped_offline', room)
            notices.record_notice('导出录制失败（原始分段保留）：C:/fixture/示例.mp4', room)
            self.assertEqual([call.args for call in send.call_args_list], [
                ('开播 · 已开启自动录制', '示例主播'),
                ('下播 · 已停止自动录制', '示例主播'),
            ])
            self.assertEqual(host._show_notice.call_count, 4)
            host.settings['notice_windows_recording'] = False
            notices.background_recording_transition('started', room)
            self.assertEqual(send.call_count, 2)
        xml = fromstring(toast_xml('测试 <A>', '文件 & 目录'))
        self.assertEqual(xml.get('activationType'), 'protocol')
        self.assertEqual([node.text for node in xml.iter('text')], ['测试 <A>', '文件 & 目录'])

    def test_streamer_modes_override_global_backend_and_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            native_dir, clip_dir = root / 'native', root / 'clip'

            class ClipSession(RecordingSession):
                supports_replay = False
                recording_directory = str(clip_dir)

            class DualSession(RecordingSession):
                pass

            profiles = dict(normal={'auto_record': True, 'auto_record_mode': 'normal'},
                            clip={'auto_record': True, 'auto_record_mode': 'clip'},
                            inherited={'auto_record': True})
            settings = {'recording_dir': str(native_dir), 'streamer_defaults': profiles}
            host = SimpleNamespace(settings=settings, _pending_capture={}, capture_control=Mock(), _closing=False)
            recorder = host.recorder = RecordingManager(settings, source_resolver=Mock())
            recorder.timer.stop()
            service = RecordingService(SimpleNamespace(window=host, name='DDCut_Replay', _active=True))
            auto = AutoRecording(host)
            notices = []
            recorder.notice.connect(notices.append)
            live = {room_id: {'live': True} for room_id in profiles}
            service.register_backend(ClipSession, enabled=False)
            self.assertIs(recorder.background_clip_factory, ClipSession)
            service.register_backend(DualSession)
            with patch('ddm.recording.ffmpeg_path', return_value='fixture-ffmpeg'), \
                    patch.object(recorder, '_free_enough', return_value=True):
                auto.apply_status(live)
                self.assertIsNone(auto.source_for('clip'))
                self.assertTrue(any('DDCut 切片录制不可用' in message for message in notices))
                service.register_background_clip_backend(ClipSession)
                auto.apply_status(live)
                for room_id, factory, folder in (('normal', RecordingSession, native_dir),
                                                 ('clip', ClipSession, clip_dir),
                                                 ('inherited', DualSession, native_dir)):
                    session = recorder.sessions[auto.source_for(room_id)]
                    self.assertIs(type(session), factory)
                    self.assertEqual(session.folder, folder)
                    self.assertTrue(folder.is_dir())
                profiles['clip']['auto_record_mode'] = 'normal'
                auto.apply_status(live)
                current = recorder.sessions[auto.source_for('clip')]
                self.assertIsInstance(current, ClipSession)
                auto.apply_status({'clip': {'live': False}})
                auto.apply_status({'clip': {'live': True}})
                self.assertIs(type(recorder.sessions[auto.source_for('clip')]), RecordingSession)
                self.assertIs(recorder.session_factory, DualSession)
            recorder.shutdown()
            service.close()

    def test_wall_tile_displays_background_recording_and_rejects_manual_control(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = {'auto_record': True}
            settings = {'recording_dir': directory, 'streamer_defaults': {'1001': profile}}
            tile = Tile({})
            self.addCleanup(tile.deleteLater)
            host = SimpleNamespace(settings=settings, wall=SimpleNamespace(tiles=[tile]), _closing=False,
                                   _recording_since={}, _pending_capture={}, _preset_retired_tiles=set())
            recorder = host.recorder = RecordingManager(settings, source_resolver=Mock())
            recorder.timer.stop()
            auto = host.auto_recording = AutoRecording(host)
            capture = host.capture_control = CaptureControl(host)
            service = RecordingService(SimpleNamespace(window=host, _active=True))
            recorder.changed.connect(capture.record_state_changed)
            tile.roomChanged.connect(lambda: capture.sync_tile_recording(tile))
            tile.recordingRequested.connect(lambda: capture.toggle_recording(tile))
            live = {'1001': {'live': True}}
            with patch('ddm.recording.ffmpeg_path', return_value='fixture-ffmpeg'), \
                    patch.object(recorder, '_free_enough', return_value=True):
                auto.apply_status(live)
                source = auto.source_for('1001')
                session = recorder.sessions[source]
                tile.set_room({'room_id': '1001'})
                self.assertFalse(tile.recording_button.isEnabled())
                self.assertNotIn('REC', tile.recording_button.text())
                session.started_at = 10
                recorder.changed.emit(source)
                self.assertIn('REC', tile.recording_button.text())
                self.assertEqual(host._recording_since[tile], 10)
                tile.recording_button.click()
                capture.toggle_recording(tile)
                capture.start_capture(tile, recording=True)
                for action in ('record', 'stop'):
                    with self.assertRaisesRegex(RuntimeError, '主播监控'):
                        service.control(str(id(tile)), action)
                self.assertEqual(list(recorder.sessions), [source])
                self.assertFalse(session.stopping)
                tile.set_room({'room_id': '1002'})
                self.assertTrue(tile.recording_button.isEnabled())
                self.assertIn('REC', tile.recording_button.text())
                self.assertFalse(tile.recording_button.property('recording'))
                tile.set_room({'room_id': '1001'})
                self.assertIn('REC', tile.recording_button.text())
                auto.apply_status({'1001': {'live': False}})
                self.assertFalse(tile.recording_button.isEnabled())
                self.assertNotIn('REC', tile.recording_button.text())
                profile.pop('auto_record')
                capture.sync_tile_recording(tile)
                self.assertTrue(tile.recording_button.isEnabled())
            recorder.shutdown()

    def test_public_backend_selection_and_chat_delivery(self):
        class DualSession(RecordingSession):
            pass
        recorder = RecordingManager({})
        recorder.timer.stop()
        service = RecordingService(SimpleNamespace(window=SimpleNamespace(recorder=recorder, capture_control=Mock()), _active=True))
        service.register_backend(DualSession, enabled=False)
        service.select_backend(DualSession)
        self.assertTrue(recorder.supports_replay)
        tile = Mock(room={'room_id': 'offline'})
        session = DualSession(tile, {}, True, Path('unused'))
        session.record_danmaku = Mock()
        recorder.sessions[tile] = session
        service.record_danmaku('offline', {'text': 'test'})
        session.record_danmaku.assert_called_once_with({'text': 'test'})
        service.record_danmaku('other', {'text': 'ignored'})
        with self.assertRaisesRegex(RuntimeError, '请先停止'):
            service.select_backend()
        recorder.sessions.clear()
        service.select_backend()
        self.assertIs(recorder.session_factory, RecordingSession)
        service.close()

    def test_capture_modes_are_exclusive_and_running_captures_block_switch(self):
        class ClipSession(RecordingSession):
            supports_replay = False
        recorder = RecordingManager({})
        recorder.timer.stop()
        host = SimpleNamespace(recorder=recorder, capture_control=Mock())
        service = RecordingService(SimpleNamespace(window=host, _active=True))
        service.register_backend(ClipSession)
        self.assertFalse(recorder.supports_replay)
        self.assertFalse(recorder.start(Mock(), recording=False))
        self.assertFalse(recorder.save_replay(Mock()))
        service.set_backend_enabled(False)
        self.assertIs(recorder.session_factory, RecordingSession)
        self.assertTrue(recorder.supports_replay)
        recorder.sessions['running'] = object()
        with self.assertRaisesRegex(RuntimeError, '请先停止'):
            service.set_backend_enabled(True)
        self.assertIs(recorder.session_factory, RecordingSession)
        recorder.sessions.clear()
        service.set_backend_enabled(True)
        self.assertIs(recorder.session_factory, ClipSession)
        service.close()
        self.assertIs(recorder.session_factory, RecordingSession)

    def test_switch_for_new_sessions_retires_only_incompatible_replay_caches(self):
        class DualSession(RecordingSession):
            recording_mode = 'both'

        recorder = RecordingManager({})
        recorder.timer.stop()
        active_tile = Mock(room={'room_id': 'active'})
        old_cache = Mock(room={'room_id': 'old-cache'})
        native_cache = Mock(room={'room_id': 'native-cache'})
        tiles = [active_tile, old_cache, native_cache]
        host = SimpleNamespace(recorder=recorder, capture_control=Mock(), wall=SimpleNamespace(tiles=tiles))
        service = RecordingService(SimpleNamespace(window=host, _active=True))
        service.register_backend(DualSession)
        active = DualSession(active_tile, {}, True, Path('unused'))
        cache = RecordingSession(native_cache, {}, False, Path('unused'))
        recorder.sessions.update({active_tile: active, old_cache: DualSession(old_cache, {}, False, Path('unused')),
                                  native_cache: cache})
        try:
            service.select_backend_for_new_sessions()
            self.assertIs(recorder.session_factory, RecordingSession)
            self.assertEqual(recorder.sessions, {active_tile: active, native_cache: cache})
            self.assertFalse(active.stopping)
            self.assertFalse(cache.stopping)
            modes = {row['room']['room_id']: row.get('active_recording_mode') for row in service.sources()}
            self.assertEqual(modes, {'active': 'both', 'old-cache': None, 'native-cache': 'normal'})
        finally:
            recorder.sessions.clear()
            service.close()

    def test_backend_snapshot_preserves_init_map_and_pins_both_files(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            media, init = folder / 'part.mp4', folder / 'init.mp4'
            media.write_bytes(b'closed fragment')
            init.write_bytes(b'fragment initialization')

            class HlsSession(RecordingSession):
                def snapshot_info(self, parts):
                    return {'index_format': 'hls', 'segments': [
                        {'path': str(parts[0]), 'duration': 2, 'init': str(init)}]}

            tile = Mock(room={'room_id': 'test'})
            recorder = RecordingManager({})
            recorder.timer.stop()
            session = HlsSession(tile, {}, True, folder)
            session.parts = [media]
            recorder.sessions[tile] = session
            host = SimpleNamespace(recorder=recorder, capture_control=Mock(), wall=SimpleNamespace(tiles=[tile]))
            service = RecordingService(SimpleNamespace(window=host, _active=True))
            snapshot = service.snapshot(str(id(tile)), session.session_id)
            self.assertEqual(snapshot['index_format'], 'hls')
            self.assertEqual(snapshot['segments'][0]['init'], str(init))
            recorder._delete_after_exports.update((media, init))
            recorder._cleanup_parts()
            self.assertTrue(media.exists() and init.exists())
            service.release(snapshot['lease'])
            self.assertFalse(media.exists() or init.exists())

    def test_backend_ownership_unload_and_running_session_are_independent(self):
        class PluginSession(RecordingSession):
            pass

        recorder = RecordingManager({})
        recorder.timer.stop()
        tile = Mock(room={'room_id': 'test'})
        session = PluginSession(tile, {}, True, Path('unused'))
        recorder.sessions[tile] = session
        host = SimpleNamespace(recorder=recorder, capture_control=Mock())
        first = RecordingService(SimpleNamespace(window=host, _active=True))
        second = RecordingService(SimpleNamespace(window=host, _active=True))
        first.register_backend(PluginSession)
        self.assertIs(recorder.session_factory, PluginSession)
        with self.assertRaises(RuntimeError):
            second.register_backend(PluginSession)
        with self.assertRaises(TypeError):
            first.register_backend(object)
        second.close()
        self.assertIs(recorder.session_factory, PluginSession)
        first.close()
        self.assertIs(recorder.session_factory, RecordingSession)
        self.assertIs(recorder.sessions[tile], session)
        self.assertFalse(session.stopping)

    def test_live_recording_rejects_old_sessions_and_unavailable_indexes(self):
        tile = Mock(room={'room_id': 'test'})
        session = RecordingSession(tile, {}, True, Path('unused'))
        recorder = SimpleNamespace(sessions={tile: session})
        host = SimpleNamespace(recorder=recorder, capture_control=Mock(), wall=SimpleNamespace(tiles=[tile]))
        service = RecordingService(SimpleNamespace(window=host, _active=True))
        with self.assertRaisesRegex(RuntimeError, '会话已变化'):
            service.live_recording(str(id(tile)), 'old')
        with self.assertRaisesRegex(RuntimeError, '尚无可回看'):
            service.live_recording(str(id(tile)), session.session_id)

    def test_snapshot_excludes_writing_tail_and_lease_protects_pruning(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            tile = Mock(room={'room_id': 'test', 'uname': '测试'})
            recorder = RecordingManager({'recording_replay_minutes': 1})
            recorder.timer.stop()
            session = _Session(tile, {'recording_replay_minutes': 1}, False, folder)
            session.process = Mock()
            session.process.poll.return_value = None
            session.active_pattern = folder / 'part-%05d.ts'
            parts = []
            for index in range(12):
                path = folder / f'part-{index:05d}.ts'
                path.write_bytes(b'completed-test-segment')
                parts.append(path)
            recorder.sessions[tile] = session
            host = SimpleNamespace(recorder=recorder, capture_control=Mock(),
                                   wall=SimpleNamespace(tiles=[tile]), settings={})
            context = SimpleNamespace(window=host, _active=True)
            service = RecordingService(context)
            source = service.sources()[0]
            snapshot = service.snapshot(source['source_id'], source['session_id'])
            self.assertEqual(snapshot['parts'], list(map(str, parts[:-1])))
            recorder._prune_cache(session)
            self.assertTrue(all(path.exists() for path in parts))
            recorder._delete_after_exports.update(parts[:-1])
            recorder._cleanup_parts()
            self.assertTrue(parts[0].exists())
            context._active = False
            with self.assertRaises(RuntimeError):
                service.snapshot(source['source_id'], source['session_id'])
            service.release(snapshot['lease'])
            self.assertFalse(any(path.exists() for path in parts[:-1]))
            self.assertTrue(parts[-1].exists())
            self.assertFalse(recorder._part_leases)

    def test_stale_session_and_unknown_action_are_rejected(self):
        tile = Mock(room={'room_id': 'test'})
        session = SimpleNamespace(session_id='new', stopping=False, retry_at=0,
                                  recording=True, created_at=1)
        host = SimpleNamespace(recorder=SimpleNamespace(sessions={tile: session}),
                               capture_control=Mock(), wall=SimpleNamespace(tiles=[tile]))
        service = RecordingService(SimpleNamespace(window=host, _active=True))
        with self.assertRaises(RuntimeError):
            service.control(str(id(tile)), 'stop', session_id='old')
        with self.assertRaises(ValueError):
            service.control(str(id(tile)), 'unknown', session_id='new')
        service.control(str(id(tile)), 'record', session_id='new')
        host.capture_control.start_capture.assert_called_once_with(tile, recording=True)

    def test_manager_unload_releases_owned_service_even_without_plugin_cleanup(self):
        recorder = Mock()
        manager = PluginManager(plugins_dir='unused', enabled=[])
        manager.window = SimpleNamespace(recorder=recorder)
        context = PluginContext(manager, 'test')
        context.recording._leases.add('lease')
        manager.unload()
        recorder.release_parts.assert_called_once_with('lease')
        self.assertFalse(context._active)


if __name__ == '__main__':
    unittest.main()
