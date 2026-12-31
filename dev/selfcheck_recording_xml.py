"""Offline full-recording chat, file publication and time-axis checks."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ddm.danmaku_lifecycle import DanmakuLifecycle
from ddm.recording_session import BackgroundRecordingSource, SaveTask, _Session
from ddm.recording_xml import recover_xml
from ddm.wall_replay_timeline import replay_index_path


class RecordingXMLTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = BackgroundRecordingSource({'room_id': '77', 'live': True}, None)
        self.session = _Session(source, {'recording_danmaku_xml': True}, True, self.folder)
        self.parts = self.session.parts_directory()
        self.parts.mkdir()
        self.session.started_at = 10
        self.session.process = Mock()
        self.session.process.poll.return_value = None
        self.addCleanup(self.session.discard_xml)

    def task(self, name='output'):
        return SaveTask({}, path=self.folder / (name + '.mp4'), xml=self.session.take_xml())

    def test_history_checkpoint_and_interrupted_multiline_recovery(self):
        writer = self.session._current_xml()
        source = writer.recovery_path = self.parts / ('a' * 32 + '.xml.part')
        writer.checkpoint()
        self.assertFalse(source.exists())
        self.session.record_xml({'text': '正文 <&>\n换行'})
        writer.checkpoint()
        self.assertIn(b'</d>', source.read_bytes())
        long_message = '字' * 25000
        self.session.record_xml({'text': long_message})
        self.task().finish_xml(False)
        self.assertIsNone(writer.file)
        with source.open('ab') as handle:
            handle.write(b'<d p="4.00,1,25,16777215,1700000000,0,1,0">\xe4\xb8')
        size = source.stat().st_size
        video = self.folder / 'retry.mp4'
        self.assertTrue(recover_xml(source, video))
        root = ElementTree.parse(video.with_suffix('.xml')).getroot()
        self.assertEqual([row.text for row in root], ['正文 <&>\n换行', long_message])
        self.assertEqual(source.stat().st_size, size)
        self.assertFalse(recover_xml(source, video))

    def test_history_exclusive_creation_and_successful_publication(self):
        source = self.parts / ('b' * 32 + '.xml.part')
        source.write_bytes(b'previous')
        self.session._current_xml().recovery_path = source
        with self.assertLogs(level='WARNING'):
            self.session.record_xml({'text': '冲突'})
        self.task().finish_xml(False)
        self.assertEqual(source.read_bytes(), b'previous')
        target = self.parts / ('c' * 32 + '.xml.part')
        self.session._current_xml().recovery_path = target
        self.session.record_xml({'text': '正常保存'})
        self.task().finish_xml(True)
        self.assertFalse(target.exists())
        self.assertEqual(ElementTree.parse(self.folder / 'output.xml').getroot()[0].text, '正常保存')

    def test_history_flush_failure_discards_only_its_own_file(self):
        writer = self.session._current_xml()
        source = writer.recovery_path = self.parts / ('d' * 32 + '.xml.part')
        self.session.record_xml({'text': '写盘错误'})
        handle = writer.file
        writer.file = Mock(wraps=handle)
        writer.file.name = handle.name
        writer.file.flush.side_effect = OSError
        with self.assertLogs(level='WARNING'):
            writer.checkpoint()
        self.assertTrue(writer.failed)
        self.task().finish_xml(False)
        self.assertFalse(source.exists())

    def test_recovery_refuses_invalid_files_and_links(self):
        source = self.parts / ('e' * 32 + '.xml.part')
        video = self.folder / 'retry.mp4'
        self.assertFalse(recover_xml(source, video))
        source.write_bytes(b'not XML')
        self.assertFalse(recover_xml(source, video))
        self.session.record_xml({'text': '已封口'})
        self.task().finish_xml(True)
        original = self.folder / 'output.xml'
        source.write_bytes(original.read_bytes())
        link = self.parts / 'link.xml.part'
        os.link(source, link)
        self.assertFalse(recover_xml(link, video))
        link.unlink()
        self.assertFalse(video.with_suffix('.xml').exists())
        self.assertTrue(recover_xml(source, video))
        self.assertEqual(ElementTree.parse(video.with_suffix('.xml')).getroot()[0].text, '已封口')
        self.assertEqual(source.read_bytes(), original.read_bytes())

    def test_background_subscription_and_remote_only(self):
        panes = MagicMock()
        panes.sources.refresh.return_value = False
        panes.rendered.return_value = panes.all_panels.return_value = []
        panes.floating = []
        clients = {}
        host = SimpleNamespace(_closing=False, plugins=SimpleNamespace(emit=Mock()), settings={},
            _danmaku_room='', _danmaku_clients=clients, _super_chats={},
            _ensure_danmaku_client=lambda rid: clients.setdefault(rid, object()),
            _stop_danmaku_client=clients.pop,
            wall=SimpleNamespace(tiles=[], pane_danmaku=panes, has_danmaku=False,
                                 danmaku=object(), sync_sc_placement=Mock()),
            recorder=SimpleNamespace(sessions={'recording': self.session}))
        lifecycle = DanmakuLifecycle(host)
        self.session.settings['recording_danmaku_xml'] = False
        lifecycle.capture_changed()
        self.assertFalse(clients)
        self.assertIsNone(self.session.take_xml())
        self.session.settings['recording_danmaku_xml'] = True
        lifecycle.capture_changed()
        client = clients['77']
        lifecycle.sync_danmaku()
        self.assertIs(clients['77'], client)
        event = dict(text='你好 <&>\x00\ud800', uid='1122', message_id='a', self_sent=True,
                     timestamp=1712345678000, recording_style=(4, 18, 0x010203))
        with patch('time.monotonic', return_value=12.5):
            lifecycle.on_danmaku_message(client, event, local_echo=True)
            lifecycle.on_danmaku_message(client, dict(event, kind='gift'))
            lifecycle.on_danmaku_message(client, dict(event, history=True))
            lifecycle.on_danmaku_message(object(), event)
            lifecycle.on_danmaku_message(client, event)
        self.session.stopping = True
        lifecycle.capture_changed()
        self.assertFalse(clients)
        task = self.task()
        path = self.folder / 'output.xml'
        self.assertFalse(path.exists())
        task.finish_xml(True)
        root = ElementTree.parse(path).getroot()
        self.assertEqual(root.tag, 'i')
        self.assertEqual([item.text for item in root.findall('d')], ['你好 <&>'])
        self.assertEqual(root[0].get('p'), '2.50,4,18,66051,1712345678,0,1122,0')

    def test_reconnect_uses_saved_duration_and_export_has_independent_clock(self):
        session = self.session
        session.active_pattern = self.parts / 'chunk_%05d.ts'
        part = self.parts / 'chunk_00000.ts'
        part.touch()
        replay_index_path(part).write_text('#EXTINF:7.25,\nchunk_00000.ts\n', encoding='utf-8')
        with patch('time.monotonic', return_value=20):
            session.close_chunk()
        session.record_xml({'text': '断流中'})
        session.started_at = 100
        session.process = Mock()
        session.process.poll.return_value = None
        with patch('time.monotonic', return_value=101.5):
            session.record_xml({'text': '续录', 'uid': 'anonymous', 'color': '#ff0000'})
        first = self.task('first')
        session.started_at = 125
        with patch('time.monotonic', return_value=125.5):
            session.record_xml({'text': '新段'})
        self.task('second').finish_xml(True)
        first.finish_xml(True)
        first_rows = ElementTree.parse(self.folder / 'first.xml').getroot()
        self.assertEqual([item.text for item in first_rows], ['续录'])
        self.assertTrue(first_rows[0].get('p').startswith('8.75,1,25,16711680,'))
        self.assertTrue(first_rows[0].get('p').endswith(',0,0,0'))
        second = ElementTree.parse(self.folder / 'second.xml').getroot()
        self.assertEqual(second[0].text, '新段')
        self.assertTrue(second[0].get('p').startswith('0.50,'))

    def test_rejected_tail_and_fully_rejected_input_do_not_advance_chat(self):
        session = self.session
        session.active_pattern = self.parts / 'chunk_%05d.ts'
        kept = self.parts / 'chunk_00000.ts'
        rejected = self.parts / 'chunk_00001.ts'
        kept.write_bytes(b'valid')
        rejected.write_bytes(b'invalid')
        replay_index_path(kept).write_text(
            '#EXTINF:3.5,\nchunk_00000.ts\n#EXTINF:8,\nchunk_00001.ts\n', encoding='utf-8')
        with patch('time.monotonic', return_value=11):
            session.record_xml({'text': '有效'})
        with patch('time.monotonic', return_value=16):
            session.record_xml({'text': '坏段内'})
        session.close_chunk(rejected_tail=rejected)
        self.assertEqual(session.parts, [kept, rejected])
        session.parts.remove(rejected)
        session.active_pattern = self.parts / 'failed_%05d.ts'
        only = self.parts / 'failed_00000.ts'
        only.write_bytes(b'invalid')
        replay_index_path(only).write_text('#EXTINF:9,\nfailed_00000.ts\n', encoding='utf-8')
        session.started_at = 40
        session.process = Mock()
        session.process.poll.return_value = None
        with patch('time.monotonic', return_value=41):
            session.record_xml({'text': '整次无效'})
        session.close_chunk(rejected_tail=only)
        self.assertTrue(only.is_file())
        session.started_at = 100
        session.process = Mock()
        session.process.poll.return_value = None
        with patch('time.monotonic', return_value=101):
            session.record_xml({'text': '续录'})
        self.task().finish_xml(True)
        root = ElementTree.parse(self.folder / 'output.xml').getroot()
        self.assertEqual([item.text for item in root], ['有效', '续录'])
        self.assertTrue(root[1].get('p').startswith('4.50,'))

    def test_rejected_tail_at_stop_keeps_earlier_multiline_chat(self):
        session = self.session
        session.active_pattern = self.parts / 'end_%05d.ts'
        first = self.parts / 'end_00000.ts'
        tail = self.parts / 'end_00001.ts'
        first.touch()
        tail.touch()
        replay_index_path(first).write_text('#EXTINF:33,\nend_00000.ts\n', encoding='utf-8')
        for second in (1, 32, 34, 65):
            with patch('time.monotonic', return_value=session.started_at + second):
                session.record_xml({'text': f'{second}\n<d p="内容">'})
        session.stopping = True
        session.close_chunk(rejected_tail=tail)
        self.task().finish_xml(True)
        root = ElementTree.parse(self.folder / 'output.xml').getroot()
        self.assertEqual([item.text.splitlines()[0] for item in root], ['1', '32'])

    def test_cached_prefix_excludes_pruned_files(self):
        session = self.session
        session.recording = False
        session.record_xml({'text': '缓存'})
        self.assertIsNone(session.take_xml())
        session.active_pattern = self.parts / 'buffer_%05d.ts'
        for index in (5, 6):
            part = self.parts / f'buffer_{index:05}.ts'
            part.touch()
            os.utime(part, (1060, 1060))
        session.recording = True
        with patch('time.time', return_value=1062), patch('time.monotonic', return_value=72):
            self.assertFalse(session.recording_started())
            session.record_xml({'text': '录制'})
        self.task().finish_xml(True)
        root = ElementTree.parse(self.folder / 'output.xml').getroot()
        self.assertEqual([item.text for item in root], ['录制'])
        self.assertTrue(root[0].get('p').startswith('12.00,'))

    def test_background_reconnect_without_index_excludes_wait_for_poll(self):
        session = self.session
        session.active_pattern = self.parts / 'abrupt_%05d.ts'
        part = self.parts / 'abrupt_00000.ts'
        part.write_bytes(b'valid')
        os.utime(part, (1016, 1016))
        with patch('time.time', return_value=1020), patch('time.monotonic', return_value=20):
            session.close_chunk()
        session.started_at = 90
        session.process = Mock()
        session.process.poll.return_value = None
        with patch('time.monotonic', return_value=91.5):
            session.record_xml({'text': '新流'})
        self.task().finish_xml(True)
        root = ElementTree.parse(self.folder / 'output.xml').getroot()
        self.assertTrue(root[0].get('p').startswith('7.50,'))

    def test_empty_failed_export_and_write_failure_never_overwrite(self):
        self.task().finish_xml(True)
        path = self.folder / 'output.xml'
        self.assertEqual(len(ElementTree.parse(path).getroot()), 0)
        path.write_bytes(b'previous')
        with self.assertLogs(level='WARNING'):
            self.task().finish_xml(True)
        self.assertEqual(path.read_bytes(), b'previous')
        self.session.record_xml({'text': '丢弃'})
        self.task('failed').finish_xml(False)
        self.assertFalse((self.folder / 'failed.xml').exists())
        with patch('ddm.recording_xml.tempfile.NamedTemporaryFile', side_effect=PermissionError), \
                self.assertLogs(level='WARNING') as log:
            self.session.record_xml({'text': '不能写入'})
            self.session.record_xml({'text': '不要反复重试'})
            self.task('failed').finish_xml(True)
        self.assertEqual(len(log.records), 1)
        self.assertFalse((self.folder / 'failed.xml').exists())
        self.assertFalse(list(self.parts.iterdir()))

    def test_backend_owned_session_keeps_its_own_capture(self):
        class Plugin(_Session):
            wants_danmaku = True

        plugin = Plugin(self.session.tile, self.session.settings, True, self.folder)
        self.assertTrue(plugin.wants_danmaku)
        self.assertFalse(plugin.wants_xml)
        self.assertIsNone(plugin.take_xml())


if __name__ == '__main__':
    unittest.main()
