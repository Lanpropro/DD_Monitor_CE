"""Recording output boundaries, saved files and paired XML. No live accounts or network."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from PySide6.QtWidgets import QApplication

from ddm.config import DEFAULT_SETTINGS
from ddm.recording import RecordingManager, _Session, ffmpeg_path
from ddm.recording_segments import size_limit_reached, title_changed
from selfcheck_recording import FakeTile, FakeProcess


class OutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = dict(DEFAULT_SETTINGS, recording_dir=str(self.folder),
                             recording_segment_enabled=False, recording_replay_enabled=False,
                             recording_min_free_mb=256, recording_name_template='{{name}}/{{seq}}-{{title}}',
                             recording_segment_by_title=True, recording_danmaku_xml=True)
        self.host = RecordingManager(self.settings)
        self.host.timer.stop()
        self.addCleanup(self.host.shutdown)
        self.tile = FakeTile('主播', '1001', 'fixture')
        self.tile.room['title'] = '开场'

    def test_size_counts_active_and_reconnected_parts_without_replay(self):
        session = _Session(self.tile, dict(self.settings, recording_segment_size_mb=1), True, self.folder)
        session.active_pattern = self.folder / 'clip_%05d.mp4'
        def part(index, kb):
            path = self.folder / f'clip_{index:05d}.mp4'
            with path.open('wb') as stream:
                stream.truncate(kb * 1024)
            return path
        session.replay_parts = [part(0, 1024).rename(self.folder/'previous.mp4')]
        part(3, 512)  # Cache was pruned before promotion.
        self.assertFalse(size_limit_reached(session))
        part(4, 511)
        self.assertFalse(size_limit_reached(session))
        part(4, 512)
        self.assertTrue(size_limit_reached(session))
        session.close_chunk()
        session.active_pattern = self.folder / 'next_%05d.mp4'
        self.assertTrue(size_limit_reached(session))
        session.settings['recording_segment_size_mb'] = 0
        self.assertFalse(size_limit_reached(session))

    def test_title_only_rotates_after_stable_change_and_preserves_old_title(self):
        self.tile.room['title'] = ''
        session = _Session(self.tile, self.settings, True, self.folder)
        def change(value, now, enabled=True):
            self.tile.room['title'] = value
            return title_changed(session, now, enabled)
        self.assertFalse(change('开场', 0))
        self.assertFalse(change('', 1))
        self.assertFalse(change('游戏', 2))
        self.assertFalse(change('聊天', 9))
        self.assertFalse(change('聊天', 18))
        self.assertTrue(change('聊天', 19))
        self.assertEqual(session.room['title'], '开场')
        self.assertFalse(change('聊天', 20, False))
        self.assertFalse(change('聊天', 40))
        self.assertEqual(session.room['title'], '聊天')

    def test_time_trigger_and_title_do_not_request_two_stops(self):
        session = _Session(self.tile, dict(self.settings, recording_segment_enabled=True,
                                           recording_segment_minutes=1), True, self.folder)
        session.started_at = session.output_started_at = 10
        session.process = FakeProcess()
        self.host.sessions[self.tile] = session
        self.addCleanup(self.host.sessions.clear)
        self.tile.room['title'] = '新标题'
        with patch.object(self.host, '_end_process') as end, patch('ddm.recording.time.monotonic') as clock:
            clock.return_value = 50
            self.host._poll()
            clock.return_value = 71
            self.host._poll()
            self.host._poll()
            end.assert_called_once_with(session)

    def test_folder_only_keeps_catalog_filename_and_plain_streamer_folder(self):
        session = _Session(self.tile, self.settings, True, self.folder)
        session.catalog_metadata = True
        session.room['platform'] = 'bilibili'
        session.settings['recording_name_template'] = '{{name}}/{{default}}'
        part = self.folder / 'part.mp4'
        part.write_bytes(b'preserve')
        with patch('ddm.recording_replay.subprocess.Popen', side_effect=OSError('failed')) as launch:
            self.assertFalse(self.host._export(session, [part], full=True))
            target = Path(launch.call_args.args[0][-1])
        self.assertEqual(target.parent, self.folder / '主播')
        self.assertTrue(target.name.startswith('主播_bilibili_开场_1001_'), target)
        self.assertFalse(target.exists())

    def test_bad_template_falls_back_and_failed_launch_releases_reserved_name(self):
        session = _Session(self.tile, self.settings, True, self.folder)
        part = self.folder / 'part.mp4'
        part.write_bytes(b'preserve')
        with patch('ddm.recording_replay.subprocess.Popen', side_effect=OSError('failed')) as launch:
            self.assertFalse(self.host._export(session, [part], full=True))
            self.assertFalse((self.folder/'主播'/'1-开场.mp4').exists())
            session.settings['recording_name_template'] = '../bad'
            self.assertFalse(self.host._export(session, [part], full=True))
            target = Path(launch.call_args.args[0][-1])
            self.assertEqual(target.parent, self.folder)
            self.assertTrue(target.name.startswith('主播_'))
            self.assertTrue(part.is_file())

    def test_real_ffmpeg_rotation_metadata_and_xml_pairing(self):
        ffmpeg = ffmpeg_path()
        self.assertTrue(ffmpeg)
        source = self.folder/'source.mp4'
        subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
                        'testsrc2=size=160x90:rate=15', '-t', '2', '-c:v', 'mpeg4', str(source)], check=True)
        self.tile.stream_url = str(source)
        # Use a local real-time stream and shorten the title debounce only in this test.
        self.enterContext(patch('ddm.recording.input_args',
                                side_effect=lambda url, headers: ['-re', '-stream_loop', '-1', '-i', url]))
        self.enterContext(patch('ddm.recording_segments.TITLE_STABLE_SECONDS', 0))
        def wait_for(check):
            deadline = time.monotonic() + 12
            while not check() and time.monotonic() < deadline:
                time.sleep(.05)
                self.host._poll()
            self.assertTrue(check())
        self.settings['recording_segment_by_title'] = False
        self.assertTrue(self.host.start(self.tile, recording=True))
        session = self.host.sessions[self.tile]
        self.settings['recording_segment_by_title'] = True
        time.sleep(1)
        session.record_xml({'text': '一 & <二>'})
        self.tile.room['title'] = '下半场'
        self.host._poll()
        wait_for(lambda: session.chunk == 2 and not self.host.exports)
        time.sleep(1)
        session.record_xml({'text': '三'})
        self.host.stop(self.tile)
        wait_for(lambda: not self.host.sessions and not self.host.exports)
        files = sorted((self.folder/'主播').glob('*.mp4'))
        self.assertEqual([p.stem for p in files], ['1-开场', '2-下半场'])
        for path, text in zip(files, ['一 & <二>', '三']):
            subprocess.run([ffmpeg, '-v', 'error', '-xerror', '-i', str(path), '-f', 'null', '-'], check=True)
            if probe := shutil.which('ffprobe'):
                title = subprocess.check_output([probe, '-v', 'error', '-show_entries', 'format_tags=title',
                                                 '-of', 'default=nw=1:nk=1', str(path)], encoding='utf8').strip()
                self.assertEqual(title, path.stem[2:])
            node, = ElementTree.parse(path.with_suffix('.xml')).getroot()
            self.assertEqual(node.text, text)
            self.assertGreaterEqual(float(node.attrib['p'].split(',')[0]), 0)
        self.assertFalse(list(self.folder.rglob('*.xml.part')))


if __name__ == '__main__':
    unittest.main()
