"""Wall replay acceptance with isolated settings, FFmpeg and libmpv local media."""
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import selfcheck_main_notices as fixtures
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog
from PySide6.QtTest import QTest

from ddm.player import EMBEDDED_OPTIONS, TilePlayer, mpv
from ddm.recording import ffmpeg_path
from ddm.wall_replay import _ReplayRecorder
from ddm.wall_replay_dialog import ReplaySelection, TileReplayDialog


class WallReplayTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.MainNoticesTests.setUpClass.__func__)
    setUp = fixtures.MainNoticesTests.setUp
    window = fixtures.MainNoticesTests.window
    close_window = fixtures.MainNoticesTests.close_window

    def wait_for(self, predicate, timeout=8):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(25)
        self.assertTrue(predicate())

    def window_with_live_rooms(self):
        window = self.window([dict(room_id='1', uname='测试主播一', live=True),
                              dict(room_id='2', uname='测试主播二', live=True)], offscreen=True)
        window._record_notice = Mock()
        self.assertFalse(window.settings.get('recording_dir'))
        return window

    def test_confirmed_selection_owns_cache_by_room_instead_of_slot(self):
        window = self.window_with_live_rooms()
        replay = window.wall_replay
        first, second = window.wall.tiles[:2]
        first.stream_url = 'fixture-one.mkv'
        second.stream_url = 'fixture-two.mkv'
        with patch.object(_ReplayRecorder, '_launch', autospec=True) as launch:
            def select(dialog, result):
                dialog.checks['1'].setChecked(True)
                dialog.minutes.setValue(5)
                self.assertIsNone(replay.recorder)
                launch.assert_not_called()
                return result

            with patch.object(ReplaySelection, 'exec', lambda dialog: select(dialog, QDialog.Rejected)):
                replay.choose()
            launch.assert_not_called()
            self.assertFalse(replay.sources)
            with patch.object(ReplaySelection, 'exec', lambda dialog: select(dialog, QDialog.Accepted)):
                window.wall_quick_settings.open()
                window.wall_quick_settings.menu.replay.click()

            launch.assert_called_once()
            self.assertTrue(replay.is_selected(first))
            self.assertFalse(replay.is_selected(second))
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

            replay.configure(['1'], 2)
            self.assertEqual(session.settings['recording_replay_minutes'], 2)
            window._clear_tile_room(second)
            window._refresh_meta()
            self.assertFalse(replay.sources)
            self.assertFalse(part.exists())
            self.assertFalse(folder.exists())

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
            replay.configure(['1'], 1)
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

            def headless_bind(player):
                if player.player is None:
                    player.player = mpv.MPV(vo='null', ao='null', **EMBEDDED_OPTIONS)

            def background_show(dialog):
                dialog.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
                dialog.setAttribute(Qt.WA_ShowWithoutActivating)
                dialog.move(-14000, 0)
                QDialog.show(dialog)

            live = Mock()
            window.players[tile] = live
            native = self.app.platformName() == 'windows'
            setup = (patch.object(TileReplayDialog, 'show', background_show) if native
                     else patch.object(TilePlayer, 'bind', headless_bind))
            with setup:
                replay.open_review(tile)
            dialog = replay._reviews['1']
            self.wait_for(dialog.timeline.isEnabled)
            if native:
                self.wait_for(lambda: dialog.player._prop('vo-configured', False))
            self.assertLessEqual(dialog.timeline.maximum() - dialog.timeline.minimum(), 60)
            replay.sync()
            live.set_replay_muted.assert_called_once_with(True)
            target = dialog.timeline.maximum() - 10
            dialog.timeline.setValue(target)
            self.wait_for(lambda: abs((dialog.player.playback_timing()[0] or 0) - target) < .3)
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
