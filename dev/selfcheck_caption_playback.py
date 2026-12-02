"""Exercise synchronized playback ownership through the public plugin context."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QCoreApplication
from ddm.host_mcp import wall_state
from ddm.player import TilePlayer
from ddm.plugin_types import PluginContext, StreamSource


class CaptionPlaybackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.source = StreamSource('123', 'https://fixture.invalid/live', channel='app',
                                   headers={'User-Agent': 'fixture'})
        self.url = 'http://127.0.0.1:31000/fixture.ts'
        self.tile = Mock(room={'room_id': '123'}, paused=False, stream_url=self.source.url,
                         stream_profile='app', stream_headers=self.source.headers)
        self.player = TilePlayer(Mock())
        self.core = self.player.player = Mock()
        self.player.bind = Mock()
        self.player.play(self.source.url, self.source.channel, self.source.headers)
        self.host = SimpleNamespace(players={self.tile: self.player}, _closing=False,
                                    wall=SimpleNamespace(layout_id='1x1', tiles=[self.tile]),
                                    _resolvers={}, start_tile=Mock(), last_layout_change=None,
                                    picture_in_picture=SimpleNamespace(active=False), orientation='landscape')
        self.context = PluginContext(SimpleNamespace(window=self.host, _unloaded=False, _contexts=set()), 'lt')

    def tearDown(self):
        self.player.stop()

    def begin(self):
        return self.context.begin_caption_playback(self.tile, self.source, self.url)

    def test_clock_is_bound_to_current_audio_and_mcp_only_returns_safe_numbers(self):
        lease = self.begin()
        self.assertEqual(self.player._media, self.url)
        self.assertFalse(self.player._live_catchup)
        self.assertEqual(self.player._play_request[0], self.source.url)
        self.assertNotIn('fixture', str(self.core.http_header_fields))
        self.assertIsNone(lease.position())
        self.player._set_state('playing')
        observers = dict(call.args for call in self.core.observe_property.call_args_list)
        def publish(**values):
            for name, value in values.items():
                observers[name](name, value)
        publish(**{'path': self.source.url, 'demuxer-start-time': 300.0, 'audio-pts': 1.25,
                   'eof-reached': False, 'paused-for-cache': False})
        self.assertIsNone(lease.position())
        publish(path=self.url)
        self.assertEqual(lease.position(), 301.25)
        lease.update_metrics({'first_zh_error_ms': 35, 'content': 'private', 'shown': float('nan')})
        self.assertEqual(wall_state(self.host)['slots'][0]['caption_playback'],
                         {'position': 301.25, 'first_zh_error_ms': 35})
        publish(**{'paused-for-cache': True})
        self.assertIsNone(lease.position())
        publish(**{'paused-for-cache': False})
        self.player.set_paused(True)
        self.tile.paused = True
        self.assertIsNone(lease.position())
        self.player.set_live_catchup_enabled(False)
        lease.close()
        self.assertFalse(lease.active)
        self.assertTrue(self.player.paused)
        self.assertEqual(self.player._media, self.source.url)
        self.assertFalse(self.player._live_catchup_enabled)
        self.assertEqual(self.core.unobserve_property.call_count, len(observers))
        self.assertNotIn('caption_playback', wall_state(self.host)['slots'][0])

    def test_invalid_or_stale_source_cannot_replace_or_restore_playback(self):
        with self.assertRaises(ValueError):
            self.context.begin_caption_playback(self.tile, self.source, self.source.url)
        self.tile.stream_url = 'https://fixture.invalid/changed'
        with self.assertRaises(RuntimeError):
            self.begin()
        self.tile.stream_url = self.source.url
        lease = self.begin()
        with self.assertRaises(RuntimeError):
            self.begin()
        self.player.play('https://fixture.invalid/new-room', 'app')
        self.assertFalse(lease.active)
        lease.close()
        self.assertEqual(self.player._media, 'https://fixture.invalid/new-room')
        self.assertFalse(self.context._caption_playbacks)

    def test_decoder_fallback_keeps_the_loaded_relay_and_its_audio_clock(self):
        lease = self.begin()
        self.player._log('error', 'ffmpeg/video', 'decoder failed on caption stream')
        self.core.command.reset_mock()
        with patch.object(self.player, '_prop', return_value=None):
            self.assertTrue(self.player._recover_decoder())
        self.assertTrue(lease.active)
        self.assertEqual(self.core.hwdec, 'no')
        self.assertEqual(self.player._media, self.url)
        self.core.command.assert_not_called()
        self.core.unobserve_property.assert_not_called()
        self.assertFalse(self.player._recover_decoder())

    def test_one_time_reader_survives_switch_and_uses_wall_resolver_on_close(self):
        retained = Mock(url='http://127.0.0.1:32000/media/fixture')
        self.source.url = self.tile.stream_url = retained.url
        with patch('ddm.media_sources.take', return_value=retained):
            self.player.play(retained.url, 'app')
        lease = self.begin()
        retained.stop.assert_not_called()
        self.context._clear_media_sources()
        self.assertFalse(lease.active)
        retained.stop.assert_called_once()
        self.host.start_tile.assert_called_once_with(self.tile)
        self.assertFalse(self.context._caption_playbacks)

    def test_stop_during_switch_does_not_restart_old_or_new_media(self):
        self.player._set_state('playing')
        self.player.stateChanged.connect(lambda state: self.player.stop() if state == 'connecting' else None)
        with self.assertRaises(RuntimeError):
            self.begin()
        self.assertIsNone(self.player._media)
        self.assertFalse(self.context._caption_playbacks)
        self.assertFalse(self.player._watch.isActive())
        self.host.start_tile.assert_not_called()


if __name__ == '__main__':
    unittest.main()
