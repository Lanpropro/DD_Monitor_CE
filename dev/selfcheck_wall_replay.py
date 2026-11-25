"""Wall replay acceptance with isolated settings, FFmpeg and libmpv local media."""
from pathlib import Path
import os
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import selfcheck_main_notices as fixtures
from PySide6.QtWidgets import QDialog, QLineEdit
from PySide6.QtTest import QTest

from ddm.player import EMBEDDED_OPTIONS, TilePlayer, mpv
from ddm.plugin_controls import TileControl, TileControls
from ddm.recording import ffmpeg_path
from ddm.wall_replay import _ReplayRecorder
from ddm.wall_replay_dialog import ReplaySelection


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
                window.sidebar.replay_button.click()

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
            tile._plugin_controls = controls = TileControls(tile)
            def composer(context):
                return TileControl(QLineEdit(context.parent), minimum_width=40)

            controls.add('fixture', 'composer', composer, 0, 0)
            controls.entries[0].control.widget.show()
            controls.invalidate()
            self.app.processEvents()
            self.assertTrue(controls.widget.isVisible(),
                            (tile.size(), tile.bottom.isVisible(), controls._panel, controls.widget.size(),
                             len(controls.applicable()), tile._plugin_controls is controls))

            def headless_bind(player):
                if player.player is None:
                    player.player = mpv.MPV(vo='null', ao='null', **EMBEDDED_OPTIONS)

            live = Mock()
            window.players[tile] = live
            native = self.app.platformName() == 'windows'
            if native:
                tile.replay_button.click()
            else:
                with patch.object(TilePlayer, 'bind', headless_bind):
                    tile.replay_button.click()
            view = replay._reviews['1']
            self.wait_for(view.slider.isEnabled)
            if native:
                self.wait_for(lambda: view.player._prop('vo-configured', False))
            self.assertTrue(view.widget.isVisible())
            self.assertTrue(view.surface.isVisible())
            self.assertTrue(controls.widget.isHidden())
            self.assertLessEqual(view.slider.maximum() - view.slider.minimum(), 60)
            replay.sync()
            live.set_replay_muted.assert_called_once_with(True)
            target = 20
            view.slider.setValue(target)
            self.wait_for(lambda: abs((view.player.playback_timing()[0] or 0) - target) < .3)
            view.preview.request(target, view.slider.width() // 2)
            self.wait_for(view.preview.label.isVisible)
            self.assertGreater(view.preview.label.pixmap().width(), 0)
            self.assertAlmostEqual(view.player.playback_timing()[0], target, delta=.3)

            self.assertEqual([event['text'] for _, event in view.comments], ['时间轴历史弹幕'])
            with patch.object(tile.video_danmaku, 'add_event', return_value=True) as emit:
                with patch.dict(window._danmaku_clients, {'1': client}):
                    window._on_danmaku_message(client, {'kind': 'danmaku', 'text': '此刻的直播弹幕'})
                emit.assert_not_called()
                tile.pause_button.click()
                self.wait_for(lambda: emit.called, timeout=4)
                self.assertEqual([call.args[0]['text'] for call in emit.call_args_list], ['时间轴历史弹幕'])
            self.assertTrue(cache._part_leases)
            tile.replay_button.click()
            self.assertFalse(view.preview.label.isVisible())
            self.assertTrue(controls.widget.isVisible())
            self.assertIsNone(tile._replay_view)
            self.assertTrue(all(part.exists() for part in parts))
            if native:
                tile.replay_button.click()
            else:
                with patch.object(TilePlayer, 'bind', headless_bind):
                    tile.replay_button.click()
            self.wait_for(replay._reviews['1'].slider.isEnabled)
            window.players.pop(tile)
            window._clear_tile_room(tile)
            window._refresh_meta()
            self.assertFalse(replay._reviews)
            self.assertFalse(cache._part_leases)
            self.assertTrue(all(not part.exists() for part in parts))
            live.set_replay_muted.assert_called_with(False)


if __name__ == '__main__':
    unittest.main(verbosity=2)
