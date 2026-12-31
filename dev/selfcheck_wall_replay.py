"""Wall replay acceptance with isolated settings, FFmpeg and libmpv local media."""
from pathlib import Path
import math
import os
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import selfcheck_main_notices as fixtures
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QLineEdit
from PySide6.QtTest import QTest

from ddm import theme
from ddm.free_layout_adjust import Zoom
from ddm.player import EMBEDDED_OPTIONS, TilePlayer, mpv
from ddm.plugin_controls import TileControl
from ddm.recording import ffmpeg_path
from ddm.wall_replay import _ReplayRecorder
from ddm.wall_replay_timeline import ReplayClip, ReplayTimeline, format_time


class WallReplayTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.MainNoticesTests.setUpClass.__func__)
    setUp = fixtures.MainNoticesTests.setUp
    window = fixtures.MainNoticesTests.window
    close_window = fixtures.MainNoticesTests.close_window

    def wait_for(self, predicate, timeout=8, detail=lambda: None):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(25)
        self.assertTrue(predicate(), detail())

    def test_fast_replay_stalled_one_fragment_behind_live(self):
        from ddm.wall_replay_view import TileReplayView

        window = self.window_with_live_rooms()
        tile = window.wall.tiles[0]
        now = time.time()
        snapshot = ReplayTimeline((ReplayClip('a', 20.82, now - 2), ReplayClip('b', 2, now)))
        view = TileReplayView(tile, snapshot, [], 60, ffmpeg_path(), None, parent=window.wall_replay)
        self.addCleanup(view.stop)
        view.start()
        view._media = snapshot
        view._playlist = Mock(live=True, timeline=snapshot)
        main = Mock(state='playing', paused=False, play_session='live')
        main._prop.side_effect = range(50)
        self.enterContext(patch.dict(window.players, {tile: main}))
        timing = self.enterContext(patch.object(view.player, 'playback_timing', return_value=(20.568, 20.79)))
        flags = {'paused-for-cache': True}
        self.enterContext(patch.object(view.player, '_prop', side_effect=lambda key, default=None: flags.get(key, default)))

        def stays_in_history():
            view.update_position()
            view.update_position()
            self.assertTrue(view.in_history)

        stays_in_history()  # Normal speed.
        view._set_speed(2)
        view.player.paused = True
        stays_in_history()
        view.player.paused = False
        with patch.object(view.slider, 'isSliderDown', return_value=True):
            stays_in_history()
        with patch.object(view, '_playlist', None):
            stays_in_history()  # Standalone recording parts must continue in order.
        with patch.dict(tile.room, live=False):
            stays_in_history()
        with patch.object(main, 'state', 'loading'):
            stays_in_history()
        with patch.object(main, 'paused', True):
            stays_in_history()
        with patch.dict(flags, seeking=True):
            stays_in_history()
        with patch.dict(flags, {'paused-for-cache': False}):
            stays_in_history()
        timing.return_value = (18.568, 18.79)
        stays_in_history()  # End of an older fragment.
        timing.return_value = (20.568, 22.79)
        stays_in_history()  # Still playable within the current fragment.
        timing.return_value = (20.568, 18.79)
        stays_in_history()  # Stale duration.
        timing.return_value = (21.35, 21.57)
        stays_in_history()  # A short read in the middle of a fragment.
        # The playlist and mpv clocks can differ by a few tenths of a second.
        for end in (snapshot.end, snapshot.offsets[-1]):
            with self.subTest(end=end), patch.object(view, '_return_to_live') as go_live:
                timing.return_value = (end - .534, end - .32)
                view.update_position()
                go_live.assert_not_called()
                view.update_position()
                go_live.assert_called_once_with()
        timing.return_value = (20.568, 20.79)
        main._prop.side_effect = [50, 50, 50.1, 50.2]
        stays_in_history()  # Live player has stopped advancing too.
        timing.return_value = (20.67, 20.79)
        view.update_position()
        self.assertTrue(view.in_history)  # Position is still advancing.
        view.update_position()
        self.assertFalse(view.in_history)
        self.assertEqual(view.speed_button.text(), '1×')

    def test_replay_speed_is_local_and_returns_to_live_at_the_edge(self):
        from ddm.wall_replay_view import TileReplayView

        window = self.window_with_live_rooms()
        window.resize(1480, 780)
        snapshot = ReplayTimeline((ReplayClip(Path('test.mp4'), 30, time.time()),))
        views = []
        for tile in window.wall.tiles[:2]:
            view = TileReplayView(tile, snapshot, [], 60, ffmpeg_path(), None, parent=window.wall_replay)
            views.append(view)
            tile._replay_view = view
            self.addCleanup(setattr, tile, '_replay_view', None)
            self.addCleanup(view.stop)
            view.start()
        self.app.processEvents()
        view, other = views
        view.update_position()
        self.assertTrue(view.speed_button.isVisible())
        self.assertEqual(view.speed_button.text(), '1×')
        window.resize(1080, 720)
        self.app.processEvents()
        view.update_position()
        self.assertGreater(view.tile.bottom.timeline_height, 0)
        self.assertGreater(view.slider.width(), 80)
        self.assertTrue(view.speed_button.isVisible())
        self.assertLess(view.widget.geometry().bottom(), view.tile.pause_button.y())
        window.resize(1880, 850)
        self.app.processEvents()
        view.update_position()
        self.assertEqual(view.tile.bottom.timeline_height, 0)
        self.assertGreater(view.slider.width(), 80)
        view.speed_button.click()
        menu = view.speed_menu
        self.assertTrue(menu.isVisible())
        self.assertEqual([a.data() for a in menu.actions()], [1, 1.25, 1.5, 1.75, 2])
        action = next(a for a in menu.actions() if a.data() == 1.5)
        QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())
        self.assertFalse(menu.isVisible())
        self.assertEqual(view.speed_button.text(), '1.5×')
        self.assertEqual([a for a in menu.actions() if a.isChecked()], [action])
        self.assertEqual(other.speed_button.text(), '1×')
        self.assertFalse(view.in_history)
        window.settings['replay_speeds'] = '0.75，1.5 2.5'
        view.speed_button.click()
        self.assertEqual([a.data() for a in menu.actions()], [.75, 1, 1.5, 2.5])
        menu.hide()
        view._media = snapshot
        with patch.object(view.player, 'playback_timing', return_value=(29.8, 30)), \
                patch.object(view.player, '_prop', return_value=False):
            view.player.paused = True
            view.update_position()
            self.assertTrue(view.in_history)
            view.player.paused = False
            view.update_position()
            self.assertFalse(view.in_history)
            self.assertEqual(view.speed_button.text(), '1×')

    def test_memory_capture_starts_between_distant_keyframes(self):
        import socket
        from urllib.parse import urlsplit
        from ddm.recording_memory import _launch
        from ddm.recording_memory_capture import Capture

        # At a constant 800 kbps, dropping the first 100 kB starts the tap
        # about three seconds before the next keyframe and its SPS/PPS.
        media = subprocess.run([
            ffmpeg_path(), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=25',
            '-f', 'lavfi', '-i', 'sine=frequency=440', '-t', '24', '-c:v', 'libx264',
            '-preset', 'ultrafast', '-threads', '1', '-g', '100', '-sc_threshold', '0',
            '-b:v', '300k', '-maxrate', '300k', '-bufsize', '300k', '-c:a', 'aac',
            '-muxrate', '800k', '-f', 'mpegts', 'pipe:1'],
            check=True, stdout=subprocess.PIPE, timeout=20).stdout
        capture = Capture(60, 8_000_000)
        self.addCleanup(capture.close)
        url = urlsplit(capture.start_from_player(_launch))
        with socket.create_connection((url.hostname, url.port), timeout=5) as peer:
            peer.sendall(media[532 * 188:])
            # The tap and HTTP server run on Python threads, independent of Qt.
            deadline = time.monotonic() + 8
            while not capture.ended and len(capture.buffer.history()) < 2 and time.monotonic() < deadline:
                time.sleep(.025)
            self.assertGreaterEqual(len(capture.buffer.history()), 2)
            self.assertFalse(capture.ended, 'segmenter exited before the first keyframe')
            first = capture.buffer.history()[0][0]
            with capture.buffer.read_part(first) as (_, chunks):
                decoded = subprocess.run([
                    ffmpeg_path(), '-v', 'error', '-xerror', '-f', 'mpegts', '-i', 'pipe:0',
                    '-map', '0:v:0', '-frames:v', '1', '-f', 'framemd5', 'pipe:1'],
                    input=b''.join(chunks), check=True, stdout=subprocess.PIPE, timeout=10)
                self.assertTrue(any(line.startswith(b'0,') for line in decoded.stdout.splitlines()))

    def test_reconnected_segments_play_and_export_across_gap(self):
        import socket
        from urllib.parse import urlsplit
        from urllib.request import urlopen
        from ddm.recording_memory import _launch
        from ddm.recording_memory_capture import Capture
        from ddm.recording_memory_export import export_snapshot

        def feed(color):
            data = subprocess.run([
                ffmpeg_path(), '-v', 'error', '-f', 'lavfi', '-i', f'color={color}:s=160x90:r=25',
                '-f', 'lavfi', '-i', 'sine=frequency=440', '-t', '15', '-c:v', 'libx264',
                '-preset', 'ultrafast', '-threads', '1', '-g', '25', '-c:a', 'aac',
                '-f', 'mpegts', 'pipe:1'], stdout=subprocess.PIPE, check=True, timeout=20).stdout
            start = len(capture.buffer.history())
            url = urlsplit(capture.start_from_player(_launch))
            peer = self.enterContext(socket.create_connection((url.hostname, url.port), timeout=5))
            peer.sendall(data)
            deadline = time.monotonic() + 8
            while len(capture.buffer.history()) < start + 3 and time.monotonic() < deadline:
                time.sleep(.025)
            self.assertGreaterEqual(len(capture.buffer.history()), start + 3)
            self.assertTrue(capture.stop_input())

        capture = Capture(60, 8_000_000)
        self.addCleanup(capture.close)
        with patch('ddm.recording_memory_buffer.time', return_value=1000):
            feed('red')
        old = capture.buffer.history()
        self.assertEqual(len(old), len(capture.buffer._parts))
        before = capture.snapshot(old)
        with patch('ddm.recording_memory_buffer.time', return_value=1030):
            feed('blue')
        self.assertIsNone(capture._open_part('1', capture._next_number, None))
        parts = capture.buffer.history()
        self.assertEqual(parts[:len(old)], old)
        new = parts[len(old)]
        self.assertGreater(new[0], old[-1][0])
        self.assertAlmostEqual(new[1], old[-1][2])
        self.assertAlmostEqual(new[3] - (new[2] - new[1]), 1030)
        timeline = ReplayTimeline.from_memory(capture, None, 60)
        self.assertEqual([value for _, value in timeline.comments([
            (1001, 'before'), (1020, 'gap'), (1031, 'after')])], ['before', 'after'])
        with urlopen(before, timeout=3) as response:
            self.assertNotIn(b'#EXT-X-DISCONTINUITY', response.read())
        playlist = timeline.media_url()
        with urlopen(playlist, timeout=3) as response:
            self.assertEqual(response.read().count(b'#EXT-X-DISCONTINUITY'), 1)

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        saved = export_snapshot(capture.buffer.begin_export(60), _launch, folder, '跨连接', 'mp4', 0)
        for source in (playlist, str(saved)):
            with self.subTest(source=source):
                pixels = subprocess.run([
                    ffmpeg_path(), '-v', 'error', '-xerror', '-i', source, '-vf', 'scale=1:1,fps=1',
                    '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'],
                    stdout=subprocess.PIPE, check=True, timeout=15).stdout
                self.assertAlmostEqual(len(pixels) / 3, timeline.end, delta=1)
                self.assertGreater(pixels[0], 200)
                self.assertGreater(pixels[-1], 200)

    def test_memory_seek_accepts_stable_first_frame_after_input_gap(self):
        from ddm.wall_replay_view import TileReplayView

        capture = Mock()
        capture.history_missed.return_value = False
        capture.buffer.history.return_value = ((1, 0, 5.888, 1006), (2, 5.888, 9, 1009),
                                               (3, 9, 14, 1025))
        capture.buffer.discontinuities.return_value = {3}
        media = ReplayTimeline.from_memory(capture, None, 60)
        for target, actual, resume, accepted in (
                (2, 2.888, True, True), (10, 11.2, True, True), (10, 11.2, False, True),
                (6, 7, True, False), (2, 6, True, False), (10, 9.2, True, False)):
            with self.subTest(target=target, actual=actual, resume=resume):
                view = Mock(_media=media, snapshot=media, _pending_seek=target, _seek_started=True,
                            _resume_after_seek=resume, _limit=60, _cursor=0, comments=[])
                view.player.playback_timing.return_value = actual, 14
                view.player.paused = True
                view.player._prop.return_value = True
                TileReplayView.update_position(view)
                view.player._prop.return_value = False
                TileReplayView.update_position(view)
                self.assertEqual(view._pending_seek, target)
                TileReplayView.update_position(view)
                self.assertEqual(view._pending_seek, None if accepted else target)
                if accepted and resume:
                    view.player.set_paused.assert_called_once_with(False)
                else:
                    view.player.set_paused.assert_not_called()

    def test_memory_budget_export_window_and_retained_read(self):
        from io import BytesIO
        from ddm.recording_memory_buffer import ReplayBuffer

        ring = ReplayBuffer(180, 12)
        for number in range(3):
            self.assertTrue(ring.open_part(number))
            self.assertTrue(ring.append(number, bytes([number]) * 4))
            ring.finish_part(number)
            ring.describe(number, number * 40, (number + 1) * 40)
        snapshot = ring.begin_export(60)
        with ring.read_part(0) as (size, chunks):
            ring.configure(60, 8)
            self.assertEqual([part[0] for part in ring.history()], [1, 2])
            self.assertEqual((size, b''.join(chunks)), (4, bytes(4)))
        ring.close()
        data = BytesIO()
        snapshot.write_to(data)
        snapshot.close()
        self.assertEqual(data.getvalue(), bytes([1]) * 4 + bytes([2]) * 4)

    def test_reconnect_keeps_history_until_last_consumer_leaves(self):
        from ddm.recording_memory_capture import Capture

        window = self.window([dict(room_id='1', uname='一', live=True)], offscreen=True)
        wall, tile = window.wall_replay, window.wall.tiles[0]
        window.settings.update(recording_replay_scope='all')
        tile.stream_url = 'http://127.0.0.1/live.flv'
        first = window.players[tile] = Mock(state='playing', play_session='first')
        self.addCleanup(window.players.clear)
        with patch.object(Capture, 'start_from_player', return_value='tcp://127.0.0.1:9') as start:
            wall.configure({'1': 3})
            cache = wall.memory.caches['1']
            ring = cache.capture.buffer
            ring.open_part(0)
            ring.append(0, b'old')
            ring.finish_part(0)
            ring.describe(0, 0, 1)
            window.players.pop(tile)
            tile.stream_url = ''
            wall.sync()
            first.set_replay_capture.assert_called_with('')
            self.assertIs(wall.memory.caches['1'], cache)
            self.assertTrue(wall.memory.has_instant(tile))
            wall.configure({})
            self.assertIs(wall.memory.caches['1'], cache)
            tile.stream_url = 'http://127.0.0.1/new.flv'
            player = window.players[tile] = Mock(state='playing', play_session='second')
            wall.sync()
            wall.sync()
            self.assertEqual(start.call_count, 2)
            self.assertIs(cache.player, player)
            self.assertEqual(len(ring.history()), 1)
            player.play_session = 'third'
            wall.sync()
            self.assertEqual(start.call_count, 3)
            self.assertIs(wall.memory.caches['1'].capture.buffer, ring)
            tile.set_room(dict(room_id='2', uname='二', live=True))
            wall.sync()
            self.assertNotIn('1', wall.memory.caches)
            self.assertFalse(ring.history())

    def test_segmenter_retries_without_replacing_history_or_spinning(self):
        from ddm.recording_memory_capture import Capture

        window = self.window([dict(room_id='1', uname='一', live=True)], offscreen=True)
        wall, tile = window.wall_replay, window.wall.tiles[0]
        tile.stream_url = 'http://127.0.0.1/live.flv'
        player = window.players[tile] = Mock(state='playing', play_session='one')
        self.addCleanup(window.players.clear)

        def connect(capture, launch):
            capture._new_input(Mock())
            return 'tcp://127.0.0.1:9'

        with (patch.object(Capture, 'start_from_player', connect),
              patch('ddm.recording_memory.monotonic', return_value=1) as now):
            wall.configure({'1': 3})
            capture = wall.memory.caches['1'].capture
            source = capture._input
            capture.buffer.open_part(0, source=source.generation)
            capture.buffer.append(0, b'complete')
            capture.buffer.finish_part(0)
            capture.buffer.describe(0, 0, 2)
            capture.buffer.open_part(1, source=source.generation)
            capture.buffer.append(1, b'partial')
            source.offset, source.finished = 0, True
            wall.sync()
            self.assertIsNone(capture._input)
            self.assertEqual(capture.buffer._size, len(b'complete'))
            now.return_value = 4
            wall.sync()
            self.assertEqual(capture._input.generation, 2)
            capture._input.finished = True
            wall.sync()
            now.return_value = 10
            wall.sync()
            self.assertIsNone(capture._input)
            self.assertEqual(len(capture.buffer.history()), 1)
            player.play_session = 'next'
            wall.sync()
            self.assertEqual(capture._input.generation, 3)
            self.assertFalse(wall.memory.failed)
            wall.configure({})

    @unittest.skipUnless(os.name == 'nt', 'Windows Qt plugin loading')
    def test_qt_ffmpeg_backend_for_memory_audio(self):
        import PySide6
        from PySide6.QtCore import QPluginLoader

        path = Path(PySide6.__file__).parent / 'plugins/multimedia/ffmpegmediaplugin.dll'
        loader = QPluginLoader(str(path))
        self.assertTrue(loader.load(), loader.errorString())

    def test_memory_replay_with_clip_only_recorder(self):
        from ddm.recording import RecordingSession
        from ddm.recording_memory_capture import Capture

        class ClipOnly(RecordingSession):
            supports_replay = False

        window = self.window([dict(room_id='1', uname='回放', live=True)], offscreen=True, layout_id='1x1')
        wall, recorder, control = window.wall_replay, window.recorder, window.capture_control
        tile = window.wall.tiles[0]
        window.settings.update(recording_replay_enabled=True, recording_replay_storage='ram',
                               recording_replay_scope='recorded', recording_replay_save_on_stop=False,
                               recording_dir=self.enterContext(tempfile.TemporaryDirectory()))
        recorder.session_factory = ClipOnly
        self.assertFalse(recorder.supports_replay)
        self.assertTrue(window._replay_enabled())
        self.assertFalse(recorder.start(tile, recording=False))
        tile.stream_url = 'http://127.0.0.1/live.flv'
        window.players[tile] = Mock(state='playing', play_session='one')
        self.addCleanup(window.players.clear)
        self.addCleanup(recorder.sessions.clear)
        with patch.object(Capture, 'start_from_player', return_value='tcp://127.0.0.1:9') as start:
            window._sync_replay_scope()
            self.assertFalse(wall.memory.instant)
            recorder.sessions[tile] = session = ClipOnly(tile, window.settings, True, Path(window.settings['recording_dir']))
            recorder.changed.emit(tile)
            self.assertTrue(control.replay_active(tile))
            window.settings['recording_replay_scope'] = 'all'
            window._sync_replay_scope()
            self.assertEqual(start.call_count, 1)
            with patch.object(wall.memory, 'save') as save:
                control.save_clip(tile)
                save.assert_called_once()
                self.assertEqual(save.call_args.args, (tile,))
            window._stop_replay(tile)
            self.assertFalse(control.replay_active(tile))
            self.assertFalse(session.stopping)
            window._start_replay(tile)
            self.assertTrue(control.replay_active(tile))
            self.assertIs(recorder.sessions.pop(tile), session)
            window._sync_replay_scope()
            self.assertTrue(control.replay_active(tile))
            window.settings['recording_replay_enabled'] = False
            window._sync_replay_scope()
            self.assertFalse(wall.memory.instant)
            self.assertFalse(control.replay_actions(tile))
            window.settings.update(recording_replay_enabled=True, recording_replay_storage='disk')
            window._sync_replay_scope()
            self.assertFalse(window._replay_enabled())
            self.assertFalse(recorder.sessions)

    def test_instant_source_survives_history_refresh_until_owner_removes_it(self):
        from ddm.wall_replay import _ReplaySource

        window = self.window([dict(room_id='1', uname='回放', live=True)], offscreen=True)
        wall = window.wall_replay
        rooms = wall._wall_rooms()
        wall.memory.instant.add('1')
        source = _ReplaySource(dict(rooms['1'].room), 3)
        wall.sources['1'] = source
        with patch.object(wall, '_close_review') as close:
            wall._apply_history(rooms)
            self.assertIs(wall.sources['1'], source)
            close.assert_not_called()
            wall._manual_history['1'] = 3
            wall._apply_history(rooms)
            self.assertIsNot(wall.sources['1'], source)
            wall._manual_history.clear()
            wall._apply_history(rooms)
            close.assert_called_once_with('1')
            self.assertNotIn('1', wall.sources)

    def test_profile_cache_on_main_wall(self):
        from ddm.recording_memory_capture import Capture
        window = self.window([dict(room_id=str(i), uname=str(i), live=False) for i in (1, 2)], offscreen=True)
        wall = window.wall_replay
        first, second = window.wall.tiles[:2]
        profile = dict(monitor_live=True, auto_cache='both', instant_minutes=7)
        window.settings.update(streamer_defaults={'1': profile, '2': dict(profile), '99': dict(profile)},
                               recording_replay_max_tiles=1, recording_replay_save_on_stop=False)
        self.addCleanup(window.players.clear)
        with patch.object(Capture, 'start_from_player', return_value='tcp://127.0.0.1:9') as start:
            window._sync_replay_scope()
            self.assertFalse(wall.sources)
            wall.choose()
            wall.dialog.shared_minutes.setValue(11)
            for tile in (first, second):
                tile.room['live'] = True
                tile.stream_url = 'http://127.0.0.1/live.flv'
                window.players[tile] = Mock(state='playing', play_session='one')
            window._sync_replay_scope()
            self.assertEqual(set(wall.sources), {'1', '2'})
            self.assertEqual(wall.memory.instant, {'1', '2'})
            self.assertEqual(start.call_count, 2)
            self.assertEqual(wall.sources['1'].minutes, 7)
            self.assertEqual(wall.memory.caches['1'].capture.buffer._duration, 420)
            self.assertIn('保存最近约 7 分钟', dict(window.capture_control.replay_actions(first)))
            dialog = wall.dialog
            self.assertEqual(dialog.shared_minutes.value(), 11)
            self.assertTrue(dialog.checks['1'].isChecked())
            self.assertFalse(dialog.minutes['1'].isEnabled())
            dialog.shared_minutes.setValue(4)
            self.assertEqual(dialog.selected_durations()['1'], 7)
            dialog.checks['1'].setChecked(False)
            dialog.accept()
            window._stop_replay(first)
            window._sync_replay_scope()
            self.assertNotIn('1', wall.memory.caches)
            first.room['live'] = False
            window._sync_replay_scope()
            first.room['live'] = True
            window.settings['recording_replay_enabled'] = False
            window._sync_replay_scope()
            self.assertEqual(wall.sources['1'].minutes, 7)
            self.assertFalse(wall.memory.instant)
            self.assertFalse(window.capture_control.replay_actions(first))
            profile['monitor_live'] = False
            window._sync_replay_scope()
            self.assertNotIn('1', wall.sources)
            second.setProperty('pictureInPictureTemporary', True)
            wall.sync()
            self.assertFalse(wall.memory.caches)

    def test_profile_inheritance_and_new_live_session(self):
        window = self.window([dict(room_id='1', uname='主播', live=True, live_start_ts=100)], offscreen=True)
        tile = window.wall.tiles[0]
        wall = window.wall_replay
        row = dict(monitor_live=True, auto_cache='history')
        window.settings.update(streamer_defaults={'1': row}, recording_replay_scope='all',
                               recording_replay_minutes=6)
        wall.shared_minutes = 4
        window._sync_replay_scope()
        self.assertEqual(wall.sources['1'].minutes, 4)
        self.assertFalse(wall.memory.instant)
        wall.configure({})
        wall.sync()
        self.assertFalse(wall.sources)
        tile.room['live_start_ts'] = 200
        wall.sync()
        self.assertEqual(wall.sources['1'].minutes, 4)
        row.update(auto_cache='both')
        window._sync_replay_scope()
        self.assertEqual(wall.sources['1'].minutes, 6)
        self.assertIn('1', wall.memory.instant)
        row.update(auto_cache='instant', instant_minutes=10)
        window._sync_replay_scope()
        self.assertFalse(wall.sources)
        self.assertEqual(wall.instant_minutes('1'), 10)

    def test_replay_backing_fits_inside_the_timeline_repaint(self):
        from PySide6.QtGui import QImage, QPainter
        from ddm.wall_replay_view import TileReplayView

        window = self.window([dict(room_id='1', live=True)], offscreen=True, layout_id='1x1')
        window.settings['windowed_transparent_controls'] = True
        tile = window.wall.tiles[0]
        tile.set_video_active(True)
        tile.set_controls_visible(True)
        tile.replay_button.show()
        bar = tile.bottom
        self.assertTrue(bar.property('overVideo'))
        view = tile._replay_view = TileReplayView(tile, ReplayTimeline([]), [], 60, '', None, parent=tile)
        view.start()
        try:
            for width in (1050, 1480):
                window.resize(width, 640)
                QTest.qWait(35)
                rect = view.widget.geometry()
                self.assertGreater(rect.width(), 100)
                for scale in (1, 1.5, 2):
                    image = QImage(round(bar.width() * scale), round(bar.height() * scale),
                                   QImage.Format_ARGB32_Premultiplied)
                    image.setDevicePixelRatio(scale)
                    image.fill(Qt.transparent)
                    with QPainter(image) as painter:
                        bar._render_badge(painter)
                    left, right = round(rect.x() * scale), round((rect.right() + 1) * scale) - 1
                    for y in (round(rect.y() * scale), round((rect.bottom() + 1) * scale) - 1):
                        # Both corners are clear even if only the replay child repaints.
                        background = image.pixelColor(0, y).alpha()
                        self.assertGreater(image.pixelColor((left + right) // 2, y).alpha(), background + 30)
                        for x, step in ((left, 1), (right, -1)):
                            for offset in (0, 3):
                                edge = image.pixelColor(x + step * round(offset * scale), y).alpha()
                                self.assertLessEqual(edge, background + 2)
                            inside = image.pixelColor(x + step * round(10 * scale), y).alpha()
                            self.assertGreater(inside, background + 30)
        finally:
            tile._replay_view = None
            view.stop()

    def test_manual_clip_updates_scissors_and_history_without_popup(self):
        from ddm.recording_memory_capture import Capture

        default_folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'recordings'
        self.enterContext(patch('ddm.recording_output.default_recording_directory', return_value=default_folder))
        window = self.window([dict(room_id='1', live=True)], offscreen=True, layout_id='1x1')
        tile = window.wall.tiles[0]
        tile.stream_url = 'http://127.0.0.1/live.flv'
        window.players[tile] = Mock(state='playing', play_session='one')
        self.addCleanup(window.players.clear)
        window.settings.update(notifications_enabled=True, recording_replay_scope='all', recording_dir='')
        with patch.object(Capture, 'start_from_player', return_value='tcp://127.0.0.1:9'):
            window._sync_replay_scope()
            memory = window.wall_replay.memory
            self.assertTrue(memory.has_instant(tile))
            feedback = tile.volume_feedback
            button = tile.save_clip_button
            history = window.sidebar.notification_button.center.entries
            button.click()
            self.assertTrue(feedback.isVisible())
            self.assertIn('正在缓存', feedback.text)
            self.assertEqual(button.export_state, 'idle')
            self.assertIn('正在缓存', history[-1].message)
            self.assertFalse(getattr(window, '_notices', []))
            self.assertFalse(memory.exports)
            window.settings['recording_dir'] = self.enterContext(tempfile.TemporaryDirectory())
            tile.save_clip_button.click()
            self.assertIn('正在缓存', feedback.text)
            self.assertFalse(memory.exports)
            buffer = memory.caches['1'].capture.buffer
            with patch.object(buffer, 'begin_export', return_value=Mock()), \
                    patch('ddm.recording_memory.export_snapshot', side_effect=OSError('disk')):
                button.click()
                self.assertEqual(button.export_state, 'exporting')
                self.assertFalse(feedback.isVisible())
                pending = history[-1]
                self.assertIn('正在导出', pending.message)
                self.wait_for(lambda: feedback.isVisible() and 'disk' in feedback.text)
                self.assertEqual(button.export_state, 'idle')
                self.assertIs(history[-1], pending)
                self.assertEqual(pending.kind, 'warning')
                self.assertIn('disk', pending.message)
            with patch.object(buffer, 'begin_export', return_value=Mock()), \
                    patch('ddm.recording_memory.export_snapshot', side_effect=FileExistsError('conflict')):
                button.click()
                self.wait_for(lambda: button.export_state == 'idle')
                self.assertIn('录像目录', feedback.text)
                self.assertIn('录像目录', history[-1].message)
            self.assertTrue(memory.has_instant(tile))
            self.assertFalse(getattr(window, '_notices', []))
            masked = []
            feedback.visibilityChanged.connect(lambda: masked.append(feedback.geometry()))
            feedback.display(tile.video.geometry(), 55, False)
            self.assertEqual(masked, [feedback.geometry()])
            self.assertEqual(feedback.text, '55%')
            self.assertEqual(feedback.width(), feedback.WIDTH)
            self.assertEqual(feedback.timer.interval(), 1200)
            with patch.object(buffer, 'begin_export', return_value=Mock()), \
                    patch('ddm.recording_memory.export_snapshot', return_value='clip.mp4'):
                window.capture_control.replay_actions(tile)[0][1]()
                self.assertEqual(button.export_state, 'exporting')
                pending = history[-1]
                self.wait_for(lambda: button.export_state == 'saved')
                self.assertFalse(feedback.isVisible())
                self.assertFalse(getattr(window, '_notices', []))
                self.assertIs(history[-1], pending)
                self.assertEqual(pending.file_path, 'clip.mp4')
                self.assertEqual(pending.action, '打开文件位置')
                self.assertTrue(callable(pending.callback))
            self.assertTrue(memory.has_instant(tile))

    def test_memory_preferences_and_shared_lifetime(self):
        from ddm.settings_recording import RecordingSettingsPage
        from ddm.recording_memory_capture import Capture

        window = self.window([dict(room_id=str(i), uname=str(i), live=True) for i in (1, 2)], offscreen=True)
        page = RecordingSettingsPage(window.settings)
        self.addCleanup(page.deleteLater)
        self.assertEqual(page.values()['recording_replay_storage'], 'ram')
        self.assertTrue(page.replay_fullscreen.isChecked())
        page.replay_storage.setCurrentIndex(page.replay_storage.findData('disk'))
        self.assertFalse(page.replay_budget_stepper.isEnabled())
        self.assertFalse(page.replay_fullscreen.isEnabled())
        page.replay_storage.setCurrentIndex(page.replay_storage.findData('ram'))
        page.replay_budget.setValue(500)
        window.settings.update(page.values())
        wall = window.wall_replay
        memory = wall.memory
        first, second = window.wall.tiles[:2]
        for tile in (first, second):
            tile.stream_url = 'http://127.0.0.1/live.flv'
            window.players[tile] = Mock(state='playing', play_session='one')
        self.addCleanup(window.players.clear)
        with patch.object(Capture, 'start_from_player', return_value='tcp://127.0.0.1:9') as start:
            wall.configure({'1': 5})
            original = memory.caches['1']
            self.assertFalse(memory.has_instant(first))
            window._fill_plugin_menu(first)
            labels = dict(first.plugin_actions)
            self.assertIn('开启即时回放缓存', labels)
            self.assertFalse(any(label.startswith('保存最近') for label in labels))
            window.settings['recording_enabled'] = False
            window._sync_recording_switch()
            default_folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'recordings'
            with patch('ddm.recording_output.default_recording_directory', return_value=default_folder), \
                    patch.object(window, 'open_settings', return_value=False) as settings:
                first.recording_button.click()
                settings.assert_not_called()
            self.assertIn('1', memory.manual)
            self.assertFalse(default_folder.exists())
            window.settings['recording_dir'] = self.enterContext(tempfile.TemporaryDirectory())
            self.assertTrue(first.save_clip_button.isVisible())
            window._fill_plugin_menu(first)
            save_recent = dict(first.plugin_actions)['保存最近约 3 分钟']
            with patch.object(memory, 'save') as save:
                first.save_clip_button.click()
                save.assert_called_once()
                self.assertEqual(save.call_args.args, (first,))
                previous = save.call_args.kwargs['feedback']
                save_recent()
                previous(True, 'first.mp4')
                self.assertEqual(first.save_clip_button.export_state, 'exporting')
                with patch.dict(first.room, room_id='2'):
                    save.call_args.kwargs['feedback'](False, '旧房间结果')
                    self.assertNotEqual(first.volume_feedback.text, '旧房间结果')
                window.settings['recording_replay_save_on_stop'] = False
                first.recording_button.click()
                self.assertTrue(first.save_clip_button.isHidden())
                save_recent()  # A menu opened before stopping must not export wall history.
                self.assertEqual(save.call_count, 2)
                self.assertIs(memory.caches['1'], original)
                self.assertTrue(wall.is_selected(first))
                self.assertEqual([label for label, _ in window.capture_control.replay_actions(first)],
                                 ['开启即时回放缓存'])
                first.recording_button.click()
                window.settings['recording_replay_save_on_stop'] = True
                first.recording_button.click()
                self.assertEqual(save.call_count, 3)
                self.assertNotIn('feedback', save.call_args.kwargs)
                first.recording_button.click()
            window.settings['recording_enabled'] = True
            window._sync_recording_switch()
            self.assertIs(memory.caches['1'], original)
            self.assertEqual(original.capture.buffer._duration, 300)
            start.assert_called_once()
            window._fullscreen_tile = second
            wall.sync()
            self.assertEqual(set(memory.caches), {'1', '2'})
            self.assertEqual(original.capture.buffer._limit, 250_000_000)
            window._fullscreen_tile = None
            wall.sync()
            self.assertEqual(set(memory.caches), {'1'})
            self.assertEqual(original.capture.buffer._limit, 500_000_000)
            wall.configure({})
            self.assertIs(memory.caches['1'], original)
            self.assertEqual(original.capture.buffer._duration, 180)
            wall.configure({'1': 5})
            window.settings['recording_replay_enabled'] = False
            window._sync_replay_scope()
            self.assertIs(memory.caches['1'], original)
            self.assertFalse(memory.instant)
            wall.configure({})
            self.assertFalse(memory.caches)
            window.players[first].set_replay_capture.assert_called_with('')
            window.settings.update(recording_replay_enabled=True, recording_replay_fullscreen=False,
                                   recording_replay_scope='all', recording_replay_max_tiles=1)
            window._sync_replay_scope()
            self.assertEqual(set(memory.caches), {'1'})
            window._stop_replay(first)
            self.assertEqual(set(memory.caches), {'2'})  # The next tile takes the vacant slot.
            window.settings['recording_replay_scope'] = 'recorded'
            window._start_replay(first)
            self.assertIn('1', memory.manual)
            first.room['live'] = False
            wall.sync()
            self.assertFalse(memory.manual)
            self.assertFalse(memory.caches)
            first.room['live'] = True
            window._fullscreen_tile = second
            wall.sync()
            self.assertFalse(memory.caches)
            window._fullscreen_tile = None
            wall.configure({'1': 3})
            window.settings['recording_replay_storage'] = 'disk'
            with patch.object(_ReplayRecorder, '_launch', autospec=True):
                wall.sync()
                self.assertFalse(memory.caches)
                self.assertIn(wall.sources['1'], wall.recorder.sessions)
                window.settings['recording_replay_storage'] = 'ram'
                wall.sync()
                self.assertIsNone(wall.recorder)
                self.assertIn('1', memory.caches)
            wall.configure({})

    def test_shared_memory_live_history_preview_and_save_one_connection(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from threading import Event, Thread

        executable = ffmpeg_path()
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        media = folder / 'live.flv'
        subprocess.run([executable, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25',
                        '-f', 'lavfi', '-i', 'sine=frequency=440', '-t', '35', '-c:v', 'libx264',
                        '-preset', 'ultrafast', '-threads', '1', '-g', '25', '-sc_threshold', '0',
                        '-b:v', '2M', '-minrate', '2M', '-maxrate', '2M', '-bufsize', '2M',
                        '-x264-params', 'nal-hrd=cbr', '-c:a', 'aac', str(media)], check=True, timeout=20)
        calls = []
        stopped = Event()

        class Source(BaseHTTPRequestHandler):
            def do_GET(self):
                calls.append(self.path)
                self.send_response(200)
                self.send_header('Content-Type', 'video/x-flv')
                self.end_headers()
                self.connection.settimeout(2)
                with media.open('rb') as data:
                    try:
                        while block := data.read(16384):
                            self.wfile.write(block)
                            if stopped.wait(.046):
                                break
                    except OSError:
                        pass

        def bind(player):
            if player.player is None:
                player.player = mpv.MPV(vo='null', ao='null', idle=True, keep_open=True, **EMBEDDED_OPTIONS)
            player._bound = True

        server = self.enterContext(ThreadingHTTPServer(('127.0.0.1', 0), Source))
        # server_close must join the handler before Windows can remove live.flv.
        server.daemon_threads = False
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(stopped.set)
        if self.app.platformName() != 'windows':
            self.enterContext(patch.object(TilePlayer, 'bind', bind))
        default_folder = folder / 'recordings'
        self.enterContext(patch('ddm.recording_output.default_recording_directory', return_value=default_folder))
        window = self.window([dict(room_id='1', uname='回放', live=True)], offscreen=True, layout_id='1x1')
        window.settings.update(recording_dir='', recording_replay_minutes=1,
                               streamer_defaults={'1': dict(monitor_live=True, auto_cache='both', instant_minutes=4)})
        tile = window.wall.tiles[0]
        wall = window.wall_replay
        url = f'http://127.0.0.1:{server.server_port}/live.flv'
        window._play_on(tile, url, profile='app', source_codec='avc')
        live = window.players[tile]
        session = live.play_session
        self.assertEqual(wall.sources['1'].minutes, 4)
        self.assertIn('1', wall.memory.instant)
        self.wait_for(lambda: '1' in wall.memory.caches, detail=lambda: (live.state, wall.memory.failed))
        capture = wall.memory.caches['1'].capture
        self.assertEqual(capture.buffer._duration, 240)
        with patch.object(window, 'open_settings', return_value=False) as settings:
            window._start_replay(tile)
            settings.assert_not_called()
        self.assertFalse(default_folder.exists())
        window.settings['streamer_defaults'].clear()
        window._sync_replay_scope()
        wall.configure({'1': 4})
        self.assertIs(wall.memory.caches['1'].capture, capture)
        self.assertIsNone(wall.recorder)
        self.assertNotIn(tile, window.recorder.sessions)
        self.wait_for(lambda: len(capture.buffer.history()) >= 4, timeout=15,
                      detail=lambda: (live.state, capture.ended, capture.buffer.history(), wall.memory.failed))
        stamp = capture.buffer.history()[1][3] - .25
        wall.sources['1'].comments.append((stamp, {'kind': 'danmaku', 'text': '缓存弹幕'}))
        tile.replay_button.click()
        view = wall._reviews['1']
        self.assertTrue(view.comments)
        self.wait_for(view.slider.isEnabled)
        QTest.qWait(200)
        view.slider.setSliderDown(True)
        view.slider.setSliderPosition(1)
        self.wait_for(lambda: view.preview._displayed is not None, detail=lambda: (
            view.preview._request, view.preview._running, view.preview.caption.text(),
            view.preview.process.exitCode(), view.snapshot.frame_source(1)))
        with patch.object(tile.video_danmaku, 'add_event', return_value=True) as emit:
            view.slider.setSliderDown(False)
            self.wait_for(lambda: emit.called, detail=lambda: (
                view.player.state, view.player.playback_timing(), view._pending_seek, view.comments))
            self.assertEqual(emit.call_args.args[0]['text'], '缓存弹幕')
        original_end = view._media.end
        previous_session = view.player.play_session
        self.wait_for(lambda: view.slider.value() > original_end, timeout=12,
                      detail=lambda: (view.player.playback_timing(), view._pending_seek, view.snapshot.end))
        self.assertEqual(view.player.play_session, previous_session)
        view._set_speed(2)
        self.assertAlmostEqual(view.player._prop('speed'), 2)
        view.latest.click()
        self.assertEqual(view.speed_button.text(), '1×')
        self.assertAlmostEqual(view.player._prop('speed'), 1)
        self.assertFalse(view.in_history)
        self.assertFalse(live._replay_muted)
        window._fill_plugin_menu(tile)
        actions = dict(tile.plugin_actions)
        self.assertIn('保存最近约 1 分钟', actions)
        actions['停止即时回放缓存']()
        self.assertFalse(wall.memory.has_instant(tile))
        self.assertIs(wall.memory.caches['1'].capture, capture)
        with patch.object(capture.buffer, 'begin_export', side_effect=AssertionError('history-only export')):
            self.assertFalse(wall.memory.save(tile))
        wall.configure({})
        self.assertFalse(wall.memory.caches)
        self.wait_for(lambda: list((default_folder / 'replays').glob('*.mp4')))
        saved, = (default_folder / 'replays').glob('*.mp4')
        subprocess.run([executable, '-v', 'error', '-xerror', '-i', str(saved), '-f', 'null', '-'],
                       check=True, timeout=10)
        self.wait_for(lambda: capture.ended)
        self.assertEqual(live.play_session, session)
        self.assertEqual(calls, ['/live.flv'])

    def window_with_live_rooms(self):
        window = self.window([dict(room_id='1', uname='测试主播一', live=True),
                              dict(room_id='2', uname='测试主播二', live=True)], offscreen=True)
        window.settings['recording_replay_storage'] = 'disk'
        window._record_notice = Mock()
        self.assertFalse(window.settings.get('recording_dir'))
        return window

    def test_plugin_instant_disk_seek_and_return(self):
        from ddm.plugins import PluginContext
        from ddm.recording import RecordingSession
        window = self.window_with_live_rooms()
        tile = window.wall.tiles[0]
        window.wall_replay.sync_storage()
        def bind(player):
            if player.player is None:
                player.player = mpv.MPV(vo='null', ao='null', idle=True, keep_open=True, **EMBEDDED_OPTIONS)
            player._bound = True
        self.enterContext(patch.object(TilePlayer, 'bind', bind))
        wall = PluginContext(window.plugins, 'disk_test').wall
        recorder = window.recorder
        recorder.timer.stop()
        with tempfile.TemporaryDirectory(prefix='plugin-disk-') as folder:
            path = Path(folder)
            media = path / 'silent.mp4'
            subprocess.run([ffmpeg_path(), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=96x54:r=8',
                            '-t', '12', '-c:v', 'libx264', '-threads', '1', '-preset', 'ultrafast',
                            '-g', '8', str(media)], check=True, timeout=20)
            recorder.settings.update(recording_dir=folder, recording_format='mp4', recording_replay_enabled=True)
            session = RecordingSession(tile, recorder.settings, False, path)
            session.segment_seconds = 4
            recorder.sessions[tile] = session
            row = wall.find('1')
            try:
                recorder._launch(session, str(media), {})
                self.assertEqual(session.process.wait(timeout=15), 0)
                session.process.stdin.close()
                parts = session.finished_parts()
                self.assertEqual(len(parts), 3)
                now = time.time()
                for index, part in enumerate(parts):
                    os.utime(part, (now, now - (2 - index) * 4))
                state = wall.replay(row)
                self.assertTrue(state['available'], state)
                self.assertTrue(wall.replay(row, 'seek', at=now - 7, cache_id=state['cache_id']))
                view = window.wall_replay._reviews['1']
                wall.replay(row, 'pause')
                self.wait_for(lambda: view._pending_seek is None,
                              detail=lambda: (view.player.playback_timing(), view.in_history,
                                              window.wall_replay._reviews, window._record_notice.call_args))
                self.assertAlmostEqual(view.player.playback_timing()[0], 5, delta=.4)
                self.assertEqual(wall.replay(row)['state'], 'paused')
                tile.replay_button.click()
                self.assertNotIn('1', window.wall_replay._reviews)
                self.assertFalse(recorder._part_leases)
            finally:
                window.wall_replay._close_review('1')
                recorder.sessions.pop(tile, None)

    def test_confirmed_selection_owns_cache_by_room_instead_of_slot(self):
        window = self.window_with_live_rooms()
        replay = window.wall_replay
        first, second = window.wall.tiles[:2]
        first.stream_url = 'fixture-one.mkv'
        second.stream_url = 'fixture-two.mkv'
        with patch.object(_ReplayRecorder, '_launch', autospec=True) as launch:
            def select():
                window.sidebar.replay_button.click()
                dialog = replay.dialog
                self.assertIsNotNone(dialog)
                card = dialog.checks['1']
                self.assertIs(card.parentWidget(), dialog.preview)
                self.assertTrue(card.badge.isHidden())
                QTest.mouseClick(card, Qt.LeftButton)
                self.assertEqual(dialog.selected_rooms(), ('1',))
                self.assertTrue(card.badge.isVisible())
                dialog.shared_minutes.setValue(5)
                self.assertIsNone(replay.recorder)
                launch.assert_not_called()
                return dialog

            QTest.mouseClick(select().titlebar.close_button, Qt.LeftButton)
            self.assertIsNone(replay.dialog)
            launch.assert_not_called()
            self.assertFalse(replay.sources)
            QTest.mouseClick(select().confirm, Qt.LeftButton)
            self.assertIsNone(replay.dialog)

            launch.assert_called_once()
            self.assertTrue(replay.is_selected(first))
            self.assertFalse(replay.is_selected(second))
            self.assertTrue(first.replay_button.isVisible())
            self.assertFalse(second.replay_button.isVisible())
            self.assertEqual(set(replay.chat_rooms()), {'1'})
            source = replay.sources['1']
            session = replay.recorder.sessions[source]
            self.assertEqual(session.settings['recording_replay_minutes'], 5)
            self.assertFalse(window.recorder.sessions)
            folder = session.parts_directory()
            folder.mkdir()
            part = folder / '缓存.mkv'
            part.write_bytes(b'fixture')
            session.parts.append(part)

            # No running live players forces the wall's cold move instead of the hot swap.
            window.room_placement.swap_tile_widgets(first, second)
            self.assertTrue(replay.is_selected(second))
            self.assertFalse(replay.is_selected(first))
            self.assertIs(replay.recorder.sessions[source], session)
            self.assertTrue(part.is_file())
            launch.assert_called_once()

            with patch.dict(window.players, {first: Mock(), second: Mock()}):
                self.assertTrue(window._hot_swap(second, first))
                self.assertIs(window.wall.tiles[0], second)
                self.assertIs(replay.recorder.sessions[source], session)
                self.assertTrue(part.is_file())
                launch.assert_called_once()
            window._fill_plugin_menu(second)
            self.assertIn('回看这路直播…', [label for label, _ in second.plugin_actions])

            replay.configure({'1': 2})
            self.assertEqual(session.settings['recording_replay_minutes'], 2)
            window._clear_tile_room(second)
            window._refresh_meta()
            self.assertFalse(replay.sources)
            self.assertFalse(part.exists())
            self.assertFalse(folder.exists())

    def test_durations_are_saved_by_room_and_applied_to_each_session(self):
        window = self.window_with_live_rooms()
        replay = window.wall_replay
        first, second = window.wall.tiles[:2]
        first.stream_url, second.stream_url = 'first.mkv', 'second.mkv'
        window.sidebar.replay_button.click()
        dialog = replay.dialog
        dialog.individual.setChecked(True)
        for room_id, minutes in (('1', 5), ('2', 30)):
            QTest.mouseClick(dialog.checks[room_id], Qt.LeftButton)
            self.assertTrue(dialog.minutes[room_id].isVisible())
            self.assertEqual(dialog.minutes[room_id].maximum(), 60)
            dialog.minutes[room_id].setValue(minutes)
        with patch.object(_ReplayRecorder, '_launch', autospec=True):
            QTest.mouseClick(dialog.confirm, Qt.LeftButton)
        for room_id, minutes in (('1', 5), ('2', 30)):
            source = replay.sources[room_id]
            self.assertEqual(replay.recorder.sessions[source].settings['recording_replay_minutes'], minutes)
            source.comments.append((0, 'same timestamp'))
            replay._trim_comments(source, 7 * 60)
        self.assertFalse(replay.sources['1'].comments)
        self.assertTrue(replay.sources['2'].comments)
        replay.configure({'2': 30})
        saved_ui = window.current_state()['ui']
        saved = saved_ui['wall_replay_minutes']
        self.assertEqual(saved, {'1': 5, '2': 30})

        rooms = [dict(room_id=key, uname=key, live=True) for key in saved]
        reopened = fixtures.MainWindow(rooms, rooms, layout_id='2x2',
            state={'plugins_enabled': [], 'ui': {'wall_replay_minutes': saved,
                                                 'wall_replay_options': saved_ui['wall_replay_options']},
                   'settings': {'close_behavior': 'exit'}})
        self.addCleanup(self.close_window, reopened)
        reopened.move(-10000, -10000)
        reopened.show()
        self.app.processEvents()
        reopened.sidebar.replay_button.click()
        dialog = reopened.wall_replay.dialog
        self.assertEqual(dialog.selected_rooms(), ())
        self.assertTrue(dialog.individual.isChecked())
        self.assertEqual({key: spin.value() for key, spin in dialog.minutes.items()}, saved)

    def test_picker_estimates_disk_use_from_bitrate_duration_and_selection(self):
        window = self.window_with_live_rooms()
        player = Mock()
        player.stream_info.return_value = {'video_bitrate': 4_800_000, 'audio_bitrate': 200_000}
        with patch.dict(window.players, {window.wall.tiles[0]: player}):
            window.sidebar.replay_button.click()
            dialog = window.wall_replay.dialog
            dialog.individual.setChecked(True)
            self.assertEqual(dialog.total_estimate.text(), '缓存存满预计占用 0 MB')
            QTest.mouseClick(dialog.checks['1'], Qt.LeftButton)
            dialog.minutes['1'].setValue(5)
            self.assertEqual(dialog.estimates['1'].text(), '约 187.5 MB')
            self.assertEqual(dialog.total_estimate.text(), '缓存存满预计占用 187.5 MB')
            QTest.mouseClick(dialog.checks['2'], Qt.LeftButton)
            dialog.minutes['2'].setValue(20)
            self.assertEqual(dialog.estimates['2'].text(), '约 900 MB')
            self.assertEqual(dialog.total_estimate.text(), '缓存存满预计占用 1.09 GB · 部分直播按 6 Mbps 估算')
            QTest.mouseClick(dialog.checks['1'], Qt.LeftButton)
            self.assertEqual(dialog.total_estimate.text(), '缓存存满预计占用 900 MB · 每路按 6 Mbps 估算')
            player.stream_info.assert_called_once()
            dialog.reject()

    def test_picker_paints_before_sampling_player_estimates(self):
        from ddm.wall_replay import _ReplaySource

        window = self.window_with_live_rooms()
        tile = window.wall.tiles[0]
        replay = window.wall_replay
        replay.sources['1'] = _ReplaySource(dict(tile.room), 3)
        from ddm.wall_replay_dialog import ReplaySelection
        order = []
        player = Mock()
        player.stream_info.side_effect = lambda: order.append('read') or {}
        paint = ReplaySelection.paintEvent

        def record(dialog, event):
            paint(dialog, event)
            order.append('paint')

        with patch.dict(window.players, {tile: player}), patch.object(ReplaySelection, 'paintEvent', record):
            window.sidebar.replay_button.click()
            dialog = replay.dialog
            self.assertIsNotNone(dialog)
            self.wait_for(lambda: 'read' in order, timeout=1)
            self.assertEqual(order[0], 'paint')
            player.stream_info.assert_called_once()
            dialog.reject()

    def test_replay_animation_cannot_leave_picker_transparent(self):
        from ddm.panel_motion import _Surface
        window = self.window_with_live_rooms()
        window.settings['settings_panel_motion'] = True
        button = window.sidebar.replay_button
        self.assertTrue(button.property('dockRail'))
        with patch('ddm.motion.enabled', return_value=True):
            button.click()
            dialog = window.wall_replay.dialog
            self.assertEqual(dialog.total_estimate.text(), '缓存存满预计占用 0 MB')
            surface = _Surface.active
            self.assertIsNotNone(surface)
            self.assertIs(surface.controller.parent(), dialog)
            surface.animation.pause()
            self.wait_for(lambda: _Surface.active is None, timeout=1)
            self.assertEqual(dialog.windowOpacity(), 1.)
            self.assertTrue(dialog.isVisible())
            QTest.mouseClick(dialog.checks['1'], Qt.LeftButton)
            self.assertTrue(dialog.checks['1'].isChecked())

    def test_shared_duration_preserves_individual_values_and_preview_geometry(self):
        window = self.window_with_live_rooms()
        replay = window.wall_replay
        replay.durations.update({'1': 5, '2': 20})
        window.sidebar.replay_button.click()
        dialog = replay.dialog
        preview_geometry = dialog.preview.geometry()
        cell_sizes = [cell.size() for cell, _rect in dialog.preview.cells]
        self.assertFalse(dialog.individual.isChecked())
        self.assertTrue(dialog.shared_minutes.isVisible())
        for button in dialog.checks.values():
            QTest.mouseClick(button, Qt.LeftButton)
        dialog.shared_minutes.setValue(8)
        self.app.processEvents()
        self.assertEqual(dialog.selected_durations(), {'1': 8, '2': 8})
        self.assertFalse(any(spin.isVisible() for spin in dialog.minutes.values()))
        self.assertEqual(dialog.estimates['2'].text(), '约 360 MB')
        self.assertEqual(dialog.preview.geometry(), preview_geometry)
        self.assertEqual([cell.size() for cell, _rect in dialog.preview.cells], cell_sizes)
        QTest.mouseClick(dialog.confirm, Qt.LeftButton)
        self.assertEqual({key: source.minutes for key, source in replay.sources.items()}, {'1': 8, '2': 8})
        self.assertEqual(replay.durations, {'1': 5, '2': 20})
        self.assertEqual(window.current_state()['ui']['wall_replay_options']['shared_minutes'], 8)

        window.sidebar.replay_button.click()
        dialog = replay.dialog
        self.assertEqual(dialog.shared_minutes.value(), 8)
        dialog.individual.setChecked(True)
        self.app.processEvents()
        self.assertFalse(dialog.shared_minutes.isVisible())
        self.assertTrue(all(spin.isVisible() for spin in dialog.minutes.values()))
        self.assertEqual(dialog.selected_durations(), {'1': 5, '2': 20})
        self.assertEqual(dialog.preview.geometry(), preview_geometry)
        dialog.reject()
        self.assertFalse(replay.individual)

    def test_individual_switch_updates_thumb_on_click(self):
        window = self.window_with_live_rooms()
        window.sidebar.replay_button.click()
        dialog = window.wall_replay.dialog
        self.addCleanup(dialog.reject)
        QTest.mouseClick(dialog.checks['1'], Qt.LeftButton)
        switch = dialog.individual
        with patch('ddm.motion.enabled', return_value=True):
            for checked, durations in ((True, {'1': 5}), (False, {'1': 8})):
                dialog.minutes['1'].setValue(5)
                dialog.shared_minutes.setValue(8)
                QTest.mouseClick(switch, Qt.LeftButton)
                self.assertEqual(switch.isChecked(), checked)
                self.assertEqual(switch._position, float(checked))
                self.assertEqual(dialog.shared_minutes.isVisible(), not checked)
                self.assertEqual(dialog.selected_durations(), durations)

    def test_picker_remembers_dragged_dimensions(self):
        from PySide6.QtCore import QEvent
        from selfcheck_picture_in_picture import pointer

        window = self.window_with_live_rooms()
        anchor = window.sidebar.replay_button
        anchor.click()
        dialog = window.wall_replay.dialog
        original = dialog.size()
        local = QPoint(original.width() - 7, original.height() - 7)
        pressed = dialog.mapToGlobal(local)
        target = pressed + QPoint(45, -39)
        pointer(dialog, QEvent.MouseButtonPress, local, pressed, Qt.LeftButton, Qt.LeftButton)
        pointer(dialog, QEvent.MouseMove, dialog.mapFromGlobal(target), target, Qt.NoButton, Qt.LeftButton)
        pointer(dialog, QEvent.MouseButtonRelease, dialog.mapFromGlobal(target), target, Qt.LeftButton, Qt.NoButton)
        remembered = dialog.size()
        self.assertGreater(remembered.width(), original.width())
        self.assertEqual(remembered.height(), original.height() - 39)
        self.assertEqual(window.current_state()['ui']['wall_replay_options']['picker_size'], remembered.toTuple())
        dialog.reject()
        anchor.click()
        self.assertEqual(window.wall_replay.dialog.size(), remembered)

    def test_picker_anchors_and_uses_the_shape_of_the_current_wall(self):
        window = self.window_with_live_rooms()
        sidebar = window.sidebar
        replay = window.wall_replay
        available = window.screen().availableGeometry()
        window.move(available.topLeft() + QPoint(12, 12))
        window.resize(min(1000, available.width() - 24), min(650, available.height() - 24))
        window.wall.set_layout('corner')
        face = QPixmap(32, 32)
        face.fill(QColor('#b54777'))
        window.sidebar.items()[0].set_room_avatar(face)
        self.app.processEvents()
        anchor = sidebar.replay_button
        QTest.mouseClick(anchor, Qt.LeftButton)
        dialog = replay.dialog
        self.assertIsNotNone(dialog)
        self.assertFalse(dialog.isModal())
        self.assertEqual(dialog.x(), anchor.mapToGlobal(QPoint(anchor.width(), 0)).x() + 8)
        bounds = QRect(window.mapToGlobal(QPoint()), window.size()).intersected(available).adjusted(8, 8, -8, -8)
        self.assertTrue(bounds.contains(dialog.geometry()))
        first, second = dialog.checks['1'], dialog.checks['2']
        self.assertTrue(first.avatar.isVisible())
        self.assertFalse(first.avatar.pixmap().isNull())
        self.assertFalse(first.label.text())
        self.assertGreater(first.width(), second.width())
        self.assertGreater(first.height(), second.height())
        self.assertLess(first.x(), second.x())
        self.assertEqual(len(dialog.preview.cells), 6)
        self.assertEqual(sum(cell.isEnabled() for cell, _rect in dialog.preview.cells), 2)
        QTest.mouseClick(first, Qt.LeftButton)
        QTest.mouseClick(second, Qt.LeftButton)
        self.assertEqual(dialog.selected_rooms(), ('1', '2'))
        QTest.mouseClick(first, Qt.LeftButton)
        self.assertEqual(dialog.selected_rooms(), ('2',))
        QTest.mouseClick(window.windowHandle(), Qt.LeftButton, pos=QPoint(window.width() - 30, 40))
        self.assertIsNone(replay.dialog)
        self.assertFalse(replay.sources)

        window.window_layout.reshape_window(True)
        self.wait_for(lambda: window.orientation == 'portrait')
        self.app.processEvents()
        anchor.click()
        dialog = replay.dialog
        self.assertIsNotNone(dialog)
        self.assertEqual(dialog.y(), anchor.mapToGlobal(QPoint(0, anchor.height())).y() + 8)
        QTest.mouseClick(anchor, Qt.LeftButton)
        self.assertIsNone(replay.dialog)

    def test_replay_hover_keeps_icon(self):
        window = self.window_with_live_rooms()
        tile = window.wall.tiles[0]
        theme.apply('dark')
        button = tile.replay_button
        button.show()
        self.app.processEvents()
        self.assertEqual(button.property('tileButton'), tile.danmaku_settings_button.property('tileButton'))
        for checked in (False, True):
            button.setChecked(checked)
            button.setProperty('hovered', True)
            button.style().unpolish(button)
            button.style().polish(button)
            image = button.grab().toImage()
            bright = sum(image.pixelColor(x, y).red() > 170
                         for x in range(image.width()) for y in range(image.height()))
            self.assertGreater(bright, 10)
            self.assertNotEqual(image.pixelColor(image.width() // 2, 3), QColor(theme.ACCENT))

    def test_expiring_segments_preserve_positions_of_remaining_segments(self):
        first, second, third = [ReplayClip(Path(f'{index}.mkv'), 4, 100 + 4 * index)
                                for index in range(3)]
        before = ReplayTimeline((first, second))
        current = ReplayTimeline((second, third), before)
        self.assertEqual((current.start, current.end), (4, 12))
        self.assertEqual(before.frame_source(5), current.frame_source(5))
        self.assertEqual(current.comments([(106, 'new')]), [(10, 'new')])

    def test_disk_replay_preserves_av1_timestamps_and_preview(self):
        from ddm.wall_replay import _ReplaySession
        from ddm.wall_replay_timeline import completed_clips
        from ddm.wall_replay_playlist import ReplayPlaylist

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        tile = Mock(minutes=5, room={'room_id': '1'})
        session = _ReplaySession(tile, {'recording_format': 'ts'}, False, folder, 'av1')
        pattern = folder / f'回看_1_%05d.{session.extension}'
        exe = ffmpeg_path()
        subprocess.run([exe, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=96x64:r=5',
                        '-t', '9', '-c:v', 'libaom-av1', '-cpu-used', '8', '-g', '5',
                        '-threads', '1', str(folder / 'av1.mkv')], check=True, timeout=20)
        subprocess.run([exe, '-v', 'error', '-i', str(folder / 'av1.mkv'),
                        *session.segment_options(pattern)], check=True, timeout=20)
        parts = sorted(folder.glob('回看_1_*.mp4'))
        timeline = ReplayTimeline(completed_clips(parts))
        self.assertAlmostEqual(timeline.end, 9, delta=.3)
        url, offset = timeline.frame_source(5)
        subprocess.run([exe, '-v', 'error', '-ss', str(offset), '-i', str(url), '-frames:v', '1',
                        '-abort_on', 'empty_output', '-f', 'null', '-'], check=True, timeout=10)
        feed = ReplayPlaylist(timeline)
        self.addCleanup(feed.close)
        feed.update(timeline, False)
        decoded = subprocess.run([exe, '-v', 'error', '-i', feed.url, '-map', '0:v:0',
                                  '-f', 'framemd5', '-'], stdout=subprocess.PIPE, check=True, timeout=10)
        frames = [int(row.split(b',')[2]) for row in decoded.stdout.splitlines() if row.startswith(b'0,')]
        self.assertEqual(frames, list(range(45)))

    def test_local_segments_keep_a_seekable_timeline_and_clear_after_downwall(self):
        window = self.window_with_live_rooms()
        replay = window.wall_replay
        tile = window.wall.tiles[0]
        executable = ffmpeg_path()
        self.assertTrue(executable)
        with tempfile.TemporaryDirectory(prefix='ddm-replay-check-') as folder:
            media = Path(folder) / '输入含标点,;.mkv'
            subprocess.run([executable, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi',
                            '-i', 'testsrc2=s=96x54:r=8', '-t', '76', '-c:v', 'libx264',
                            '-threads', '1', '-preset', 'ultrafast', '-g', '8', str(media)],
                           check=True, timeout=20)
            tile.stream_url = str(media)
            tile.room['uname'] = '测试,主播;一'
            replay.configure({'1': 1})
            cache = replay.recorder
            source = replay.sources['1']
            session = cache.sessions[source]
            process = session.process
            self.wait_for(lambda: process.poll() is not None)
            tile.room['live'] = False
            replay.sync()
            cache._poll()
            process.stdin.close()
            self.assertIs(cache.sessions[source], session)
            parts = session.finished_parts()
            self.assertLessEqual(len(parts), 17)
            self.assertGreater(len(parts), 12)
            self.assertTrue(all(part.is_file() for part in parts))
            session.retry_at = 1
            with patch.object(cache, '_launch', wraps=cache._launch) as launch:
                cache._poll()
            launch.assert_not_called()
            self.assertIs(cache.sessions[source], session)

            anchor = time.time() - len(parts) * 4
            for index, part in enumerate(parts, 1):
                ended = anchor + 4 * index
                os.utime(part, (ended, ended))
            client = Mock()
            with patch.dict(window._danmaku_clients, {'1': client}), \
                    patch('ddm.wall_replay.time.time', return_value=anchor + 21):
                window._on_danmaku_message(client, {'kind': 'danmaku', 'text': '时间轴历史弹幕'})
            self.assertEqual(source.comments[-1][1]['text'], '时间轴历史弹幕')

            window.resize(1480, 780)
            self.app.processEvents()
            tile.danmaku_button.setChecked(True)
            controls = tile._plugin_controls
            def composer(context):
                return TileControl(QLineEdit(context.parent), minimum_width=40)

            controls.add('fixture', 'composer', composer, 0, 0)
            next(entry.control.widget for entry in controls.entries if entry.owner == 'fixture').show()
            controls.invalidate()
            self.app.processEvents()
            self.assertTrue(controls.widget.isVisible(),
                            (tile.size(), tile.bottom.isVisible(), controls._panel, controls.widget.size(),
                             len(controls.applicable()), tile._plugin_controls is controls))

            def headless_bind(player):
                if player.player is None:
                    player.player = mpv.MPV(vo='null', ao='null', idle=True, keep_open=True, **EMBEDDED_OPTIONS)

            live = Mock()
            window.players[tile] = live
            native = self.app.platformName() == 'windows'
            session.parts[:] = parts[:-3]
            tile.room['live'] = True
            tile.stream_url = ''
            tile.replay_button.click()
            view = replay._reviews['1']
            if not native:
                self.enterContext(patch.object(view.player, 'bind', lambda: headless_bind(view.player)))
            self.wait_for(view.slider.isEnabled)
            self.assertTrue(view.widget.isVisible())
            self.assertTrue(view.surface.isHidden())
            self.assertTrue(controls.widget.isHidden())
            self.assertLessEqual(view.slider.maximum() - view.slider.minimum(), 60)
            self.assertEqual(view.slider.value(), view.slider.maximum())
            initial_time = format_time(view.snapshot.end - view.snapshot.start)
            self.assertTrue(view.status.text().endswith(initial_time))
            initial_status = view.status.text()
            self.assertGreater(view.scale.duration, 0)
            self.assertTrue(view.latest.isVisible())
            self.assertEqual(view.latest.text(), '')
            self.assertEqual(view.latest.toolTip(), '回到最新时间')
            self.assertFalse(view.latest.isEnabled())
            live.set_replay_muted.assert_not_called()
            with patch.object(tile.video_danmaku, 'add_event', return_value=True) as emit, \
                    patch.dict(window._danmaku_clients, {'1': client}):
                window._on_danmaku_message(client, {'kind': 'danmaku', 'text': '直播弹幕'})
                self.assertEqual(emit.call_args.args[0]['text'], '直播弹幕')

            target = 20
            self.assertEqual([event['text'] for _, event in view.comments], ['时间轴历史弹幕'])
            with patch.object(tile.video_danmaku, 'add_event', return_value=True) as emit:
                view.slider.setValue(target)
                self.assertTrue(view.surface.isVisible())
                live.set_replay_muted.assert_called_once_with(True)
                with patch.dict(window._danmaku_clients, {'1': client}):
                    window._on_danmaku_message(client, {'kind': 'danmaku', 'text': '此刻的直播弹幕'})
                emit.assert_not_called()
                # A cold libmpv load and exact seek precede the one second of playback.
                def history_state():
                    return (view.player.state, view.player.playback_timing(), view._pending_seek,
                            view.player.paused, view._comment_times, view._cursor)

                self.wait_for(lambda: view._pending_seek is None and not view.player.paused,
                              detail=history_state)
                self.wait_for(lambda: emit.called, timeout=4, detail=history_state)
                self.assertGreaterEqual(view._comment_through, view.comments[0][0])
                self.assertEqual([call.args[0]['text'] for call in emit.call_args_list], ['时间轴历史弹幕'])

            tile.pause_button.click()
            self.assertTrue(view.player.paused)
            # A temporary cover must not stop a review or leak audio before the next poll.
            tile.set_muted(False)
            view.sync_audio()
            zoom = window.wall._border_interaction.zoom
            zoom.layers[1] = Zoom((0, 0, 1000, 1000), frozenset({0}), ())
            zoom.sync({0: tile})
            self.assertTrue(tile.isHidden())
            self.assertTrue(view.player.muted)
            replay.sync()
            self.assertIs(tile._replay_view, view)
            self.assertTrue(view.player.muted)
            zoom.layers.clear()
            zoom.sync({0: tile})
            self.assertFalse(view.player.muted)
            self.assertTrue(view.player.paused)
            live.set_replay_muted.assert_called_once_with(True)
            view._set_speed(1.5)
            self.assertTrue(view.player.paused)
            self.assertAlmostEqual(view.player._prop('speed'), 1.5)
            before = view.player.playback_timing()[0]
            end = view.slider.maximum()
            loaded = view._media
            session.parts[:] = parts
            source.comments.append((anchor + len(parts) * 4 - 2, {'kind': 'danmaku', 'text': '后来缓存的弹幕'}))
            replay.sync()
            self.wait_for(lambda: view.slider.maximum() > end)
            self.assertNotEqual(view.status.text(), initial_status)
            retained = min(60, view.snapshot.end - view.snapshot.start)
            self.assertTrue(view.status.text().endswith(format_time(retained)))
            self.assertIs(view._media, loaded)
            self.assertAlmostEqual(view.player.playback_timing()[0], before, delta=.3)
            self.assertTrue(view.player.paused)
            view.slider.setValue(math.floor(loaded.end) - 1)
            self.wait_for(lambda: view._pending_seek is None)
            previous_session = view.player.play_session
            tile.pause_button.click()
            self.wait_for(lambda: view.slider.value() > loaded.end,
                          detail=lambda: (view.player.playback_timing(), view._pending_seek,
                                          loaded.end, view.snapshot.end))
            self.assertEqual(view.player.play_session, previous_session)
            self.assertFalse(view.player.paused)
            tile.pause_button.click()
            self.assertAlmostEqual(view.player._prop('speed'), 1.5)
            view._set_speed(1)
            self.assertAlmostEqual(view.player._prop('speed'), 1)
            backward_target = math.floor(loaded.end) - 2
            renewed_session = view.player.play_session
            view.slider.setValue(backward_target)
            self.wait_for(lambda: view._pending_seek is None)
            self.assertEqual(view.player.play_session, renewed_session)
            self.assertAlmostEqual(view._media.start + view.player.playback_timing()[0],
                                   backward_target, delta=.3)
            target = math.ceil(loaded.end) + 2
            self.assertGreater(view.slider.width(), 48)
            x = min(range(view.slider.width()), key=lambda pixel: abs(view.slider.value_at(pixel) - target))
            target = view.slider.value_at(x)
            self.assertGreater(target, loaded.end,
                               (view.widget.width(), view.slider.width(), view.slider.minimum(), view.slider.maximum()))
            self.assertLess(target, view.slider.maximum())
            point = QPoint(x, view.slider.height() // 2)
            QTest.mouseMove(view.slider, point)
            self.assertFalse(view.preview.card.isVisible())
            before_scrub = view.player.playback_timing()[0]
            QTest.mousePress(view.slider, Qt.LeftButton, pos=point - QPoint(12, 0))
            self.assertTrue(view.preview.card.isVisible())
            QTest.mouseMove(view.slider, point)
            self.wait_for(lambda: view.preview.label.isVisible() and
                          view.preview.caption.text() == format_time(target - view.slider.minimum()))
            self.assertGreater(view.preview.label.pixmap().width(), 0)
            self.assertAlmostEqual(view.player.playback_timing()[0], before_scrub, delta=.3)
            preview_top = tile.video.mapFromGlobal(view.preview.card.mapToGlobal(QPoint()))
            self.assertEqual(preview_top.x(), 8)
            self.assertLessEqual(preview_top.y() + view.preview.card.height(), tile.video.height())
            self.assertIn('后来缓存的弹幕', [event['text'] for _, event in view.comments])
            QTest.mouseRelease(view.slider, Qt.LeftButton, pos=point)
            self.assertFalse(view.preview.card.isVisible())
            self.assertEqual(view.slider.value(), target)
            self.wait_for(lambda: view._pending_seek is None)
            self.assertTrue(view.player.paused)
            self.assertAlmostEqual(view._media.start + view.player.playback_timing()[0], target, delta=.3)
            self.assertTrue(cache._part_leases)
            self.assertEqual(view.player.play_session, previous_session)
            tile.room['live'] = False
            view.seek(view.slider.maximum() - 2)
            self.wait_for(lambda: view._pending_seek is None)
            tile.pause_button.click()
            self.wait_for(lambda: view.player._prop('eof-reached', False) and view.player.paused)
            tile.pause_button.click()
            self.wait_for(lambda: view.slider.value() <= view.slider.minimum() + 2 and not view.player.paused)
            tile.room['live'] = True
            self.assertTrue(view.latest.isEnabled())
            QTest.mouseClick(view.latest, Qt.LeftButton)
            self.assertFalse(view.in_history)
            self.assertTrue(view.surface.isHidden())
            self.assertFalse(cache._part_leases)
            live.set_replay_muted.assert_called_with(False)
            tile.replay_button.click()
            self.assertFalse(view.preview.label.isVisible())
            self.assertTrue(controls.widget.isVisible())
            self.assertIsNone(tile._replay_view)
            self.assertTrue(all(part.exists() for part in parts))
            tile.replay_button.click()
            reopened = replay._reviews['1']
            if not native:
                self.enterContext(patch.object(reopened.player, 'bind', lambda: headless_bind(reopened.player)))
            reopened.slider.setValue(reopened.slider.minimum())
            self.assertTrue(cache._part_leases)
            window.players.pop(tile)
            window._clear_tile_room(tile)
            window._refresh_meta()
            self.assertFalse(replay._reviews)
            self.assertFalse(cache._part_leases)
            self.assertTrue(all(not part.exists() for part in parts))
            live.set_replay_muted.assert_called_with(False)


if __name__ == '__main__':
    unittest.main(verbosity=2)
