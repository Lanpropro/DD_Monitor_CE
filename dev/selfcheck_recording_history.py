"""Only local media and explicit, isolated recording journals."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from PySide6.QtWidgets import QApplication

from ddm.config import DEFAULT_SETTINGS
from ddm.recording import RecordingManager, _Session, ffmpeg_path
from ddm.recording_history import RecordingHistory
from selfcheck_recording import FakeTile


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.parts = self.folder / '.ddm-parts'
        self.parts.mkdir()
        self.path = self.folder / 'history.json'
        self.settings = dict(DEFAULT_SETTINGS, recording_dir=str(self.folder), recording_min_free_mb=256,
                             recording_name_template='{{name}}/{{seq}} {{title}}', recording_danmaku_xml=True)
        self.tile = FakeTile('主播', '123', 'https://invalid.invalid/?secret')
        self.tile.room.update(title='节目', headers={'Cookie': 'private'})
        self.host = self.manager()

    def manager(self):
        host = RecordingManager(self.settings, history_path=self.path)
        host.timer.stop()
        self.addCleanup(host.shutdown)
        return host

    def tracked(self):
        session = _Session(self.tile, self.settings, True, self.folder)
        session.active_pattern = self.parts / '主播_1700000000000000000_1_%05d.mp4'
        self.host.history.track(session)
        return session

    def clip(self, name='主播_1700000000000000000_1_00000.mp4'):
        path = self.parts / name
        subprocess.run([ffmpeg_path(), '-v', 'error', '-f', 'lavfi', '-i', 'color=size=160x90:rate=10',
                        '-t', '1', '-c:v', 'mpeg4', str(path)], check=True)
        return path

    def test_active_crash_recovery_is_scoped_and_does_not_replace_files(self):
        session = self.tracked()
        part = self.clip()
        tail = self.parts / '主播_1700000000000000000_1_00001.mp4'
        tail.write_bytes(b'unfinished')
        other = self.parts / '主播_1700000000000000001_1_00000.mp4'
        other.write_bytes(b'other')
        xml = session._current_xml()
        xml.append({'text': '第一条'}, 1)
        xml.finish(None)
        target = self.folder / '主播' / '1 节目.mp4'
        target.parent.mkdir()
        target.write_bytes(b'existing')
        self.assertNotIn('secret', self.path.read_text(encoding='utf-8'))
        self.assertNotIn('private', self.path.read_text(encoding='utf-8'))
        self.host.history.close()
        host = self.manager()
        row, = host.history.entries()
        self.assertEqual(row['status'], 'interrupted')
        self.assertTrue(row['retryable'])
        self.assertEqual(host.retry_recording(row['id']), '')
        self.assertTrue(host.retry_recording(row['id']))
        host.shutdown()
        saved, = host.history.entries()
        self.assertEqual(saved['status'], 'saved', saved)
        result = Path(saved['path'])
        self.assertEqual(result.name, '1 节目_2.mp4')
        self.assertEqual(ElementTree.parse(result.with_suffix('.xml')).getroot()[0].text, '第一条')
        self.assertEqual(target.read_bytes(), b'existing')
        self.assertEqual(other.read_bytes(), b'other')
        self.assertTrue(tail.is_file())
        self.assertFalse(part.exists())
        self.assertFalse(host.history.entries()[0]['retryable'])
        self.assertEqual(self.manager().history.entries(), [saved])

    def test_space_failure_retry_and_protected_replay(self):
        session = self.tracked()
        part = self.clip()
        token = self.host.pin_parts([part])
        with patch('ddm.recording_replay.shutil.disk_usage') as usage:
            usage.return_value.free = 0
            self.assertFalse(self.host._export(session, [part], full=True))
        row, = self.host.history.entries()
        self.assertIn('空间', row['error'])
        self.assertEqual(row['status'], 'failed')
        self.assertTrue(part.is_file())
        self.assertFalse(self.host.retry_recording(row['id']))
        self.host.shutdown()
        self.assertEqual(self.host.history.entries()[0]['status'], 'saved')
        self.assertTrue(part.is_file())
        self.host.release_parts(token)
        self.assertFalse(part.exists())

    def test_recovery_rejects_untrusted_names_and_missing_parts(self):
        victim = self.folder / 'do-not-touch.mp4'
        victim.write_bytes(b'keep')
        session = self.tracked()
        self.host.history.seal(session, [self.clip()])
        self.host.history.close()
        data = json.loads(self.path.read_text(encoding='utf8'))
        for bad in ('../do-not-touch.mp4', str(victim), 'missing.mp4', '主播_1700000000000000000_1_00099.mp4'):
            with self.subTest(part=bad):
                data[0]['parts'] = [bad]
                self.path.write_text(json.dumps(data), encoding='utf8')
                host = self.manager()
                host.retry_recording(session.history_id)
                host.shutdown()
                row, = host.history.entries()
                self.assertEqual(row['status'], 'failed')
                self.assertTrue(row['error'])
                self.assertEqual(victim.read_bytes(), b'keep')

    def test_no_replay_or_plugin_and_no_concurrent_writer(self):
        class Plugin(_Session):
            pass
        for session in (_Session(self.tile, self.settings, False, self.folder),
                        Plugin(self.tile, self.settings, True, self.folder)):
            self.host.history.track(session)
        self.assertEqual(self.host.history.entries(), [])
        self.tracked()
        second = self.manager()
        self.assertEqual(second.history.entries(), [])
        self.assertTrue(second.history.warning)

    def test_history_cap_keeps_incomplete_work(self):
        original = self.tracked()
        for i in range(201):
            row = dict(self.host.history.rows[original.history_id], id=f'{i:032x}', status='saved', pattern='')
            self.host.history.rows[row['id']] = row
        self.host.history.save()
        self.assertEqual(len(self.host.history.entries()), 201)
        self.assertNotIn('0' * 32, self.host.history.rows)
        self.assertIn(original.history_id, self.host.history.rows)

    def test_missing_first_part_and_changed_codec(self):
        from ddm.recording_recovery import _sources
        session = self.tracked()
        session.extension = 'ts'
        session.active_pattern = session.active_pattern.with_suffix('.ts')
        part = self.parts / '主播_1700000000000000000_1_00006.ts'
        part.write_bytes(b'cache')
        self.host.history.track(session)
        row = self.host.history.rows[session.history_id]
        self.assertEqual(row['extension'], 'ts')
        with self.assertRaisesRegex(ValueError, '缺失'):
            _sources(row)
        self.host.history.track(session, promotion=True)
        self.assertEqual(_sources(row), [part])

    def test_replaced_part_is_protected_even_after_replay_lease(self):
        session = self.tracked()
        part = self.clip()
        token = self.host.pin_parts([part])
        key = self.host.history.seal(session, [part])
        self.host.history.finish(key, error='模拟导出失败')
        self.assertFalse(self.host.retry_recording(key))
        self.host.shutdown()
        self.assertEqual(self.host.history.entries()[0]['status'], 'saved')
        self.assertTrue(part.is_file())
        part.write_bytes(b'replaced')
        self.host.release_parts(token)
        self.assertEqual(part.read_bytes(), b'replaced')

    def test_unwritable_journal_preserves_sources_after_success(self):
        session = self.tracked()
        part = self.clip()
        with patch('ddm.recording_history.QSaveFile') as file, self.assertLogs(level='WARNING'):
            file.return_value.open.return_value = False
            self.assertTrue(self.host._export(session, [part], full=True))
            self.host.shutdown()
        self.assertTrue(self.host.history.warning)
        self.assertTrue(part.is_file())
        self.assertTrue(Path(self.host.history.entries()[0]['path']).is_file())

    def test_broken_storage_is_not_overwritten(self):
        self.host.history.close()
        self.path.write_bytes(b'bad')
        with self.assertLogs(level='WARNING'):
            history = RecordingHistory(self.path)
        self.addCleanup(history.close)
        history.track(_Session(self.tile, self.settings, True, self.folder))
        self.assertTrue(history.warning)
        self.assertEqual(self.path.read_bytes(), b'bad')

    def test_start_failure_is_visible_without_spurious_retries(self):
        with patch.object(self.host, '_free_enough', return_value=False):
            self.assertFalse(self.host.start(self.tile, recording=True))
            self.assertFalse(self.host.start(self.tile, recording=False))
        row, = self.host.history.entries()
        self.assertEqual(row['status'], 'failed')
        self.assertFalse(row['retryable'])
        self.assertIn('空间', row['error'])
        self.assertEqual(row['room_id'], '123')
        self.assertNotIn('private', self.path.read_text(encoding='utf8'))

    def test_interrupted_notice_survives_restart_until_displayed(self):
        first = self.tracked().history_id
        second = self.tracked().history_id
        self.host.history.start_failed(self.tile.room, '未启动')
        self.host.history.close()
        for _ in range(2):
            history = self.manager().history
            self.assertEqual(history.startup_ids, [first, second])
            history.close()
        history = self.manager().history
        history.acknowledge_startup()
        history.close()
        history = self.manager().history
        self.assertEqual(history.startup_ids, [])
        self.assertEqual([row['status'] for row in history.entries()], ['failed', 'interrupted', 'interrupted'])

    def test_space_stop_keeps_warning_even_when_existing_parts_are_saved(self):
        session = self.tracked()
        session.active_pattern = None
        session.parts.append(self.clip())
        key = session.history_id
        self.host.sessions[self.tile] = session
        self.host._stop_for_space(session)
        self.host.shutdown()
        history = self.manager().history
        row, = history.entries()
        self.assertEqual(history.startup_ids, [key])
        self.assertEqual(row['status'], 'saved')
        self.assertIn('空间不足', row['error'])
        self.assertFalse(row['retryable'])

    def test_reconnect_is_not_a_stop_but_a_terminal_resume_error_is(self):
        session = self.tracked()
        self.host.sessions[self.tile] = session
        self.host.source_failed(session, '暂时无法连接')
        self.assertFalse(self.host.history.rows[session.history_id].get('notify'))
        key = session.history_id
        with patch.object(self.host, '_launch', side_effect=OSError('device unavailable')):
            self.host.on_resolved(self.tile)
        self.host.shutdown()
        history = self.manager().history
        self.assertEqual(history.startup_ids, [key])
        self.assertIn('续录失败', history.entries()[0]['error'])
        self.assertFalse(history.entries()[0]['retryable'])

    def test_normal_stop_after_reconnect_does_not_notify(self):
        session = self.tracked()
        self.host.sessions[self.tile] = session
        self.host.source_failed(session, '暂时无法连接')
        session.parts.append(self.clip())
        session.active_pattern = None
        self.host.stop(self.tile, confirmed_offline=True)
        self.host.shutdown()
        history = self.manager().history
        self.assertEqual(history.entries()[0]['status'], 'saved')
        self.assertEqual(history.startup_ids, [])

    def test_export_failure_notifies_once_and_successful_retry_cancels_it(self):
        session = self.tracked()
        key = session.history_id
        part = self.clip()
        with patch('ddm.recording_replay.shutil.disk_usage') as usage:
            usage.return_value.free = 0
            self.assertFalse(self.host._export(session, [part], full=True))
        self.host.history.close()
        host = self.manager()
        self.assertEqual(host.history.startup_ids, [key])
        self.assertEqual(host.retry_recording(key), '')
        host.shutdown()
        history = self.manager().history
        self.assertFalse(history.startup_ids)
        self.assertEqual(history.entries()[0]['status'], 'saved')

    def test_export_failure_and_next_output_are_independent(self):
        session = self.tracked()
        part = self.parts / '主播_1700000000000000000_1_00000.mp4'
        part.write_bytes(b'broken media')
        session._current_xml().append({'text': '保留此段'}, 1)
        self.assertTrue(self.host._export(session, [part], full=True))
        session.output_sequence += 1
        session.active_pattern = self.parts / '主播_1700000000000000001_2_%05d.mp4'
        second = self.clip('主播_1700000000000000001_2_00000.mp4')
        self.host.history.track(session)
        self.assertTrue(self.host._export(session, [second], full=True))
        self.host.shutdown()
        saved, failed = self.host.history.entries()
        self.assertEqual(saved['status'], 'saved')
        self.assertAlmostEqual(saved['duration'], 1, delta=.3)
        self.assertEqual(failed['status'], 'failed')
        self.assertTrue(failed['retryable'])
        self.assertIn('FFmpeg', failed['error'])
        self.assertTrue((self.parts / (failed['id'] + '.xml.part')).is_file())
        self.assertEqual(part.read_bytes(), b'broken media')
        self.assertFalse(second.exists())


if __name__ == '__main__':
    unittest.main()
