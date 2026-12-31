"""Stream coordination with Qt signals and fake media; no threads, network or accounts."""
from contextlib import ExitStack
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Signal
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid
from ddm import app as app_module
from ddm.auto_quality import AUTO_QUALITY
from ddm.codec_control import CodecControl
from ddm.bili_workers import StreamResolver
from ddm.stream_playback import StreamPlayback
from ddm.wall_quality import WallQualityRequest, allows_wall_quality, wall_quality_request


class Resolver(QObject):
    resolved = Signal(str, str, int, str, list)
    failed = Signal(str, str)
    ad_wait_changed = Signal(bool)
    ad_remaining_changed = Signal(object)
    ad_media_changed = Signal(object)
    finished = Signal()

    def __init__(self, room_id, quality, parent, **options):
        super().__init__(parent)
        self.room_id, self.quality, self.options = room_id, quality, options
        self.headers = {'X-Fixture': 'stream'}
        self.cancelled = False
        self.login_required = self.codec_unavailable = False
        self.start = Mock()

    def cancel(self):
        self.cancelled = True

    def is_cancelled(self):
        return self.cancelled


class Player(QObject):
    stateChanged = Signal(str)
    pictureActivity = Signal()
    videoResolutionChanged = Signal(str)
    videoFitChanged = Signal()
    autoQualityRequested = Signal(int)
    decoderFallback = Signal(str)
    PROFILE_HEADERS = {'web': {'Referer': 'fixture'}}

    def __init__(self, video, parent):
        super().__init__(parent)
        self.video, self.stream_codec = video, ''
        self.state, self._bound_hwnd = 'connecting', 0
        self.audio_channel, self.volume_normalization, self.volume = 0, False, 0
        self.muted, self._released, self._replay_muted = False, False, False
        self.reapply_audio_channel = Mock()
        self.set_switch_gain = Mock()
        self.fade_switch_audio = Mock(side_effect=lambda value, done=None, **kw: done() if done else None)
        self._prop = lambda name, default=None: default
        self.release_for_replacement = Mock(return_value=None)
        self.auto_quality, self._decode_key = None, None
        self.paused = False
        for name in ('set_volume_normalization', 'set_volume', 'set_audio_channel', 'set_muted',
                     'set_paused', 'set_live_catchup_enabled', 'set_video_fit_tracking',
                     'configure_auto_quality', 'play'):
            setattr(self, name, Mock())


class Tile(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.room = {'room_id': '1001', 'live': True, 'uname': 'fixture'}
        self.quality, self.volume, self.audio_channel = 250, 31, -1
        self.actual_quality, self._player_active = 0, False
        self.paused, self.muted = False, False
        self.codec_overrides, self.codec_probe_note = {}, ''
        self.stream_url, self.stream_profile, self.stream_codec = '', 'web', ''
        self.quality_options, self.stream_headers = [], {}
        self.video = QObject(self)
        self.set_status, self.set_buffering, self.set_live = Mock(), Mock(), Mock()
        self.set_actual_quality, self.set_quality_options = Mock(), Mock()
        self.reload_button, self.quality_button = Mock(), Mock()
        self.state_control = Mock()
        self.presentation_control = Mock()
        self._quality_text = Mock(return_value='自动 · 720p')
        self._layout_controls = Mock()
        self.isHidden = Mock(return_value=False)

    def set_paused(self, value):
        self.paused = value

    def set_quality(self, value):
        self.quality = value


class Host(QObject):
    def __init__(self):
        super().__init__()
        self.tile = Tile(self)
        self.wall = SimpleNamespace(tiles=[self.tile], main_index=lambda: 0)
        self.players, self._resolvers, self._stream_attempts = {}, {}, {}
        self._resolvers_running, self._freeze_refreshed = set(), set()
        self._capture_quality, self._pending_capture, self._codec_dialogs = {}, {}, {}
        self._accounts, self._match_sync_saved = {}, {}
        self.settings = {'bili_codec': 'avc', 'decode_mode': 'auto', 'auto_quality': True}
        self._closing, self._fullscreen_tile = False, None
        self._audio_devices = None
        self._audio_device_timer = Mock()
        self.plugins = SimpleNamespace(platform_for=Mock(return_value=None), emit=Mock())
        self.playback_recovery, self.recorder = Mock(), Mock()
        self._save_timer, self._stats_refresh_timer = Mock(), Mock()
        for name in ('_offline_tile', '_sync_replay_scope', '_finish_pending_capture',
                     '_on_player_state', '_on_picture_activity', '_on_decoder_fallback',
                     '_on_picture_frozen', '_stop_tile', '_render_account', '_show_notice',
                     'refresh_status', '_schedule_retry', '_restore_capture_quality', '_record_notice'):
            setattr(self, name, Mock())
        self._match_sync_holds = Mock(return_value=False)
        self.stream_playback = StreamPlayback(self)
        self.codec_control = CodecControl(self)

    def _tile_of_player(self, player):
        return next((tile for tile, current in self.players.items() if current is player), None)


for name in ('_start_startup_tiles', 'start_all', 'start_tile',
             '_on_resolver_finished', '_play_on', '_on_auto_quality', '_emit_stream_resolved',
             '_on_resolve_failed', '_codec_settings', '_is_bili_tile', '_keep_tile_codec', 'media_options'):
    setattr(Host, name, getattr(app_module.MainWindow, name))


class StreamPlaybackTests(unittest.TestCase):
    def test_native_workspace_seek_stays_in_the_current_cache(self):
        from ddm.player import TilePlayer

        player = SimpleNamespace(player=object(), _media='fixture',
            _prop=lambda *_args: {'seekable-ranges': [
                {'start': 20., 'end': 26.}, {'start': 1., 'end': 10.},
                {'start': 11., 'end': float('inf')}]}, seek_to=Mock(return_value=True))
        player.cached_seek_ranges = lambda: TilePlayer.cached_seek_ranges(player)
        self.assertEqual(player.cached_seek_ranges(), ((1., 10.), (20., 26.)))
        self.assertFalse(TilePlayer.seek_cached(player, 15.))
        player.seek_to.assert_not_called()
        self.assertTrue(TilePlayer.seek_cached(player, 22.))
        player.seek_to.assert_called_once_with(22.)

    def test_resolution_snapshot_precedes_playing_callbacks_but_signal_follows_them(self):
        from ddm.player import TilePlayer

        def play(change=None, *, report=True):
            order = []
            props = {'time-pos': 1, 'vo-configured': True, 'video-params': {'w': 640, 'h': 360}}

            def read(name, default=None):
                if name == 'video-params':
                    order.append(name)
                return props.get(name, default)

            player = TilePlayer(self.tile.video, self.host)
            player._media = 'fixture'
            player.play_session = 'first'
            player.report_video_resolution = report
            player._recover_decoder = lambda: False
            player._prop = read
            player.stateChanged.connect(order.append)
            if change:
                player.stateChanged.connect(lambda state: setattr(player, *change))
            player.videoResolutionChanged.connect(order.append)
            player._check()
            return order

        self.assertEqual(play(), ['video-params', 'playing', '640×360'])
        self.assertEqual(play(report=False), ['playing'])
        for change in (('_media', None), ('play_session', 'next'), ('report_video_resolution', False)):
            with self.subTest(change=change):
                self.assertEqual(play(change), ['video-params', 'playing'])

    def test_source_resolution_is_reported_only_to_the_active_tile(self):
        self.tile.room['room_id'] = 'm3u:preset:fixture'
        self.tile.quality_options = [{'qn': 0, 'desc': '源自适应'}]
        self.host._play_on(self.tile, 'https://cdn.test/live.m3u8', 0, 'm3u')
        player = self.host.players[self.tile]
        self.assertTrue(player.report_video_resolution)
        self.tile.state_control.set_source_resolution.assert_called_once_with('')
        player.videoResolutionChanged.emit('1920×1080')
        self.tile.state_control.set_source_resolution.assert_called_with('1920×1080')
        self.host.players.pop(self.tile)
        player.videoResolutionChanged.emit('1280×720')
        self.tile.state_control.set_source_resolution.assert_called_with('1920×1080')

    def test_video_fit_setting_updates_only_current_wall_player_without_replay(self):
        self.host._play_on(self.tile, 'fixture:live')
        player = self.host.players[self.tile]
        player.set_video_fit_tracking.assert_called_once_with(False)
        other = Tile(self.host)
        other_player = Player(other.video, self.host)
        self.host.players[other] = other_player
        self.host.settings['video_fit'] = True
        self.host.stream_playback.apply_video_fit_setting()
        player.set_video_fit_tracking.assert_called_with(True)
        other_player.set_video_fit_tracking.assert_not_called()
        player.play.assert_called_once()
        player.videoFitChanged.emit()
        self.tile.presentation_control.sync_video_fit.assert_called_once()
        self.host.players.pop(self.tile)
        player.videoFitChanged.emit()
        self.tile.presentation_control.sync_video_fit.assert_called_once()

    def test_wall_fit_updates_once_per_turn_and_ignores_retired_players(self):
        host = self.host
        host.settings['video_fit'] = True
        tiles = [self.tile, Tile(host), Tile(host), Tile(host)]
        host.wall.tiles = tiles
        players = [Player(tile.video, host) for tile in tiles]
        host.players.update(zip(tiles, players))
        pending = []
        with patch('ddm.stream_playback.QTimer.singleShot',
                   side_effect=lambda delay, owner, callback: pending.append(callback)):
            for player in players:
                player.video_fits_16_9 = True
                host.stream_playback.on_video_fit_changed(player)
            host.stream_playback.on_video_fit_changed(players[0])
            self.assertEqual(len(pending), 1)
            for tile in tiles:
                tile.presentation_control.sync_video_fit.assert_not_called()
            pending.pop(0)()
            tiles[0].presentation_control.sync_video_fit.assert_called_once()
            tiles[1].presentation_control.sync_video_fit.assert_not_called()
            host.players[tiles[1]] = Player(tiles[1].video, host)
            while pending and not tiles[2].presentation_control.sync_video_fit.called:
                pending.pop(0)()
            tiles[1].presentation_control.sync_video_fit.assert_not_called()
            tiles[2].presentation_control.sync_video_fit.assert_called_once()
            host._closing = True
            pending.pop(0)()
            tiles[3].presentation_control.sync_video_fit.assert_not_called()
            self.assertFalse(pending)

    def test_video_fit_uses_display_aspect_even_for_paused_players(self):
        from ddm.player import TilePlayer

        player = TilePlayer(self.tile.video, silent=True)
        self.addCleanup(player.release)
        changes = []
        player.videoFitChanged.connect(lambda: changes.append(player.video_fits_16_9))
        player.state, player.paused, player._media = 'playing', True, 'fixture'
        params = {'w': 1440, 'h': 1080, 'dw': 1920, 'dh': 1080}
        with patch.object(player, '_prop', return_value=params):
            player.set_video_fit_tracking(True)
            player._update_video_fit()
            params['rotate'] = 90
            player._update_video_fit()
            params.update(w=1280, h=720, dw=1280, dh=720, rotate=0)
            player._update_video_fit()
            player.set_video_fit_tracking(False)
        self.assertEqual(changes, [True, False, True, False])
        self.assertFalse(player.report_video_resolution)
        player._media = None

    def test_bili_original_reports_one_resolution_for_each_play(self):
        self.tile.quality = 10000
        self.host._play_on(self.tile, 'fixture:original', 10000)
        player = self.host.players[self.tile]
        self.assertTrue(player.report_video_resolution)
        self.tile.state_control.set_source_resolution.assert_called_once_with('')
        player.videoResolutionChanged.emit('1920×1080')
        self.tile.state_control.set_source_resolution.assert_called_with('1920×1080')
        self.assertFalse(player.report_video_resolution)
        self.host._play_on(self.tile, 'fixture:reconnected', 10000)
        self.assertTrue(player.report_video_resolution)
        self.tile.state_control.set_source_resolution.assert_called_with('')

    def test_chzzk_uses_overseas_proxy_and_stops_relay(self):
        from ddm.player import TilePlayer
        from ddm.follow_folders import PLATFORM_NAMES
        from ddm.auto_quality import OVERSEAS_PLATFORMS
        self.assertIn('chzzk', OVERSEAS_PLATFORMS)
        self.assertEqual(PLATFORM_NAMES['chzzk'], 'CHZZK')
        player = Mock(decode_mode='auto', silent=False, diagnostic_room='chzzk:' + 'a' * 32)
        relay = Mock(url='http://127.0.0.1:12345/fixture.m3u8')
        headers = {'User-Agent': 'fixture', 'Referer': 'https://chzzk.naver.com/'}
        with patch('ddm.hls_proxy.HlsProxy', return_value=relay) as factory, \
                patch('ddm.global_danmaku.request_proxy', return_value='http://127.0.0.1:7890'):
            TilePlayer._play_media(player, 'https://cdn.test/live.m3u8', 'chzzk', headers, [])
        self.assertEqual(factory.call_args.args[:3],
                         ('https://cdn.test/live.m3u8', headers, 'http://127.0.0.1:7890'))
        self.assertEqual(player._media, relay.url)
        self.assertEqual((player._buffer_limit, player._picture_limit), (20, 20))
        TilePlayer._stop_media(player)
        relay.stop.assert_called_once()
        self.assertIsNone(player._hls_proxy)

    def test_qie_hls_uses_relay_that_can_request_a_fresh_source(self):
        from ddm.player import TilePlayer
        player = Mock(decode_mode='auto', silent=False, diagnostic_room='qie:10210732')
        relay = Mock(url='http://127.0.0.1:12345/live.m3u8')
        url = 'https://cdn.test/live/10210732Mobile.m3u8?fixture=issued'
        headers = {'User-Agent': 'fixture', 'Referer': 'https://m.qie.tv/10210732'}
        with patch('ddm.hls_proxy.HlsProxy', return_value=relay) as factory, \
                patch('ddm.global_danmaku.request_proxy', return_value=None):
            TilePlayer._play_media(player, url, 'qie', headers, [])
        self.assertEqual(factory.call_args.args[:3], (url, headers, None))
        self.assertIs(player._hls_proxy, relay)
        self.assertEqual(player._media, relay.url)

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.host = Host()
        self.tile = self.host.tile
        self.stack = ExitStack()
        self.stack.enter_context(patch.object(app_module, 'StreamResolver', Resolver))
        self.stack.enter_context(patch.object(app_module, 'TilePlayer', Player))
        self.stack.enter_context(patch('builtins.print'))

    def tearDown(self):
        self.host.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.stack.close()

    def live_bili_tile(self):
        from ddm.tile_widgets import Tile as LiveTile
        host = self.host
        tile = self.tile = LiveTile(dict(room_id='1001', live=True, quality=250, uname='Fixture'))
        self.addCleanup(lambda: isValid(tile) and tile.close())
        host.wall.tiles = [tile]
        host._sender_tile = lambda: tile
        host._clear_freeze_recovery = Mock()
        host._audio_devices = []
        host._replay_suppressed = {}
        host.recorder.sessions = {}
        host.plugins.platforms = {}
        tile.resize(480, 270)
        tile.show()
        tile.set_video_active(True)
        tile.set_actual_quality(250)
        player = host.players[tile] = Player(tile.video, host)
        player.state, player.stream_codec = 'playing', 'avc'
        player.stream_url = tile.stream_url = 'https://old.invalid/'
        player.actual_quality, player.diagnostic_room, player.stream_profile = 250, '1001', 'web'
        player.release_for_replacement = Mock(return_value=None)
        tile.qualityChanged.connect(host.stream_playback.on_quality_changed)
        return player

    def test_smooth_switch_keeps_live_until_video_advances_and_publishes_once(self):
        old = self.live_bili_tile()
        host, tile = self.host, self.tile
        host.settings['bili_live_catchup'] = True
        tile.state_control.live_catchup_override = False
        label = tile.quality_button.text()
        tile.set_quality(400)
        self.assertEqual(tile.quality_button.text(), label)
        self.assertEqual(tile.actual_quality, 250)
        self.assertFalse(tile._connecting)
        host._resolvers[tile].resolved.emit('1001', 'https://new.invalid/', 400, 'web', [])
        switch = host.stream_playback.switches[tile]
        candidate = switch.player
        candidate.set_muted.assert_called_with(True)
        candidate.set_live_catchup_enabled.assert_called_once_with(False)
        candidate.play.assert_called_once()
        self.assertIs(host.players[tile], old)
        self.assertEqual(tile.stream_url, 'https://old.invalid/')
        host.recorder.on_resolved.assert_not_called()
        host.plugins.emit.assert_not_called()
        props = {'time-pos': 1., 'vo-configured': True, 'video-out-params': {'w': 1280, 'h': 720}}
        candidate._prop = props.get
        candidate.state = 'playing'
        switch.poll()
        switch.poll()
        self.assertIs(host.players[tile], old)
        props['time-pos'] = 1.1
        props['paused-for-cache'] = True
        switch.poll()
        self.assertIs(host.players[tile], old)
        tile.volume, tile.muted = 54, False
        props['paused-for-cache'] = False
        props['demuxer-cache-duration'] = 1.2
        for i in range(24):
            props['time-pos'] += .1
            switch.poll()
        self.assertIs(host.players[tile], candidate)
        self.assertIs(tile.video, candidate.video)
        for child in (tile.cover, tile.add_room_button, tile.offline_room_actions):
            self.assertIs(child.parentWidget(), tile.video)
        self.assertEqual((tile.actual_quality, tile.stream_url), (400, 'https://new.invalid/'))
        candidate.play.assert_called_once()
        candidate.set_muted.assert_called_with(False)
        candidate.set_volume.assert_called_with(54)
        old.set_muted.assert_called_with(True)
        old.release_for_replacement.assert_called_once()
        host.recorder.on_resolved.assert_called_once_with(tile)
        self.assertEqual([call.args[0] for call in host.plugins.emit.call_args_list],
                         [app_module.plugin_api.EVENT_STREAM_RESOLVED, app_module.plugin_api.EVENT_TILE_PLAYING])
        candidate.set_audio_channel.assert_called_once()
        candidate.reapply_audio_channel.assert_not_called()
        self.assertNotIn(tile, host.stream_playback.switches)
        self.assertTrue(tile.reload_button.isEnabled())

    def test_manual_quality_rejected_by_platform_keeps_live_stream_and_audio(self):
        old = self.live_bili_tile()
        host, tile = self.host, self.tile
        tile.set_quality(400)
        resolver = host._resolvers[tile]
        pending = host.stream_playback.switches[tile]
        resolver.resolved.emit('1001', 'same-tier', 250, 'app', [])
        self.assertIsNone(pending.player)
        self.assertNotIn(tile, host.stream_playback.switches)
        self.assertIs(host.players[tile], old)
        self.assertEqual((tile.quality, tile.actual_quality, tile.room['quality']), (250, 250, 250))
        old.fade_switch_audio.assert_not_called()
        old.release_for_replacement.assert_not_called()
        host._show_notice.assert_called_once()
        self.assertTrue(resolver.prefer_requested_quality)
        host.stream_playback.on_reload(tile.room)
        refresh = host._resolvers[tile]
        refresh.resolved.emit('1001', 'refreshed', 250, 'app', [])
        self.assertIsNotNone(host.stream_playback.switches[tile].player)
        host.stream_playback.cancel_switches()

    def test_selecting_active_quality_cancels_other_request_without_restarting(self):
        old = self.live_bili_tile()
        host, tile = self.host, self.tile
        tile.set_quality(400)
        stale = host._resolvers[tile]
        tile.set_quality(250)
        self.assertNotIn(tile, host._resolvers)
        stale.resolved.emit('1001', 'stale', 400, 'web', [])
        self.assertNotIn(tile, host.stream_playback.switches)
        self.assertIs(host.players[tile], old)
        self.assertEqual((tile.actual_quality, tile.room['quality']), (250, 250))
        old.release_for_replacement.assert_not_called()

    def test_smooth_switch_failure_supersession_and_recording_keep_source(self):
        old = self.live_bili_tile()
        host, tile = self.host, self.tile
        tile.set_quality(400)
        host._resolvers[tile].failed.emit('1001', 'failed')
        self.assertEqual((tile.quality, tile.room['quality'], tile.actual_quality), (250, 250, 250))
        host._schedule_retry.assert_not_called()
        tile.set_quality(400)
        first = host._resolvers[tile]
        tile.set_quality(10000)
        self.assertTrue(first.cancelled)
        host.settings['bili_live_catchup'] = True
        first.resolved.emit('1001', 'stale', 400, 'web', [])
        host._resolvers[tile].resolved.emit('1001', 'new', 10000, 'web', [])
        pending = host.stream_playback.switches[tile]
        failed = pending.player
        failed.set_live_catchup_enabled.assert_called_once_with(True)
        failed.state = 'error'
        pending.poll()
        self.assertEqual(tile.quality, 250)
        failed.release_for_replacement.assert_called_once()
        host.stream_playback.on_reload(tile.room)
        host._resolvers[tile].resolved.emit('1001', 'refresh', 250, 'web', [])
        pending = host.stream_playback.switches[tile]
        host.recorder.sessions[tile] = object()
        pending.poll()
        self.assertNotIn(tile, host.stream_playback.switches)
        self.assertIs(host.players[tile], old)
        self.assertEqual(tile.stream_url, 'https://old.invalid/')
        old.play.assert_not_called()
        old.release_for_replacement.assert_not_called()
        host.plugins.emit.assert_not_called()

    def test_fullscreen_switch_waits_for_visible_resized_output(self):
        from ddm.fullscreen_control import FullscreenControl
        old = self.live_bili_tile()
        host, tile = self.host, self.tile
        tile.quality_options = [{'qn': 400, 'desc': '高清'}, {'qn': 250, 'desc': '流畅'}]
        self.assertTrue(FullscreenControl(host).upgrade_fullscreen_quality(tile))
        host._resolvers[tile].resolved.emit('1001', 'upgraded', 400, 'web', [])
        switch = host.stream_playback.switches[tile]
        player = switch.player
        player.state = 'playing'
        props = {'time-pos': 1., 'vo-configured': True, 'video-out-params': {'w': 960}}
        player._prop = props.get
        old._prop = {'audio-pts': 1.}.get
        tile.muted = False

        def advance():
            props['time-pos'] += .1
            if 'audio-pts' in props:
                props['audio-pts'] += .1
            switch.poll()

        advance()
        advance()
        self.assertTrue(switch.surface.isHidden())
        props['audio-pts'] = 1.
        advance()
        advance()
        self.assertFalse(switch.surface.isHidden())
        tile._interactive_resize = True
        tile.resize(640, 400)
        advance()
        tile._interactive_resize = False
        advance()
        self.assertEqual(switch.surface.geometry(), tile.video.geometry())
        props['demuxer-cache-duration'] = 2.
        with patch('ddm.smooth_switch.QGuiApplication') as gui:
            gui.platformName.return_value = 'windows'
            rect = switch.surface.rect()
            switch.surface.exposed_player_rect = Mock(return_value=rect.adjusted(0, 0, -50, 0))
            for _ in range(24):
                advance()
            switch.surface.exposed_player_rect.return_value = rect
            self.assertIs(host.players[tile], old)
            advance()
        self.assertIs(host.players[tile], player)
        old.fade_switch_audio.assert_called_once()
        self.assertIs(old.fade_switch_audio.call_args.kwargs['incoming'], player)
        player.fade_switch_audio.assert_not_called()

    def test_switch_cancel_during_fade_restores_current_stream(self):
        old = self.live_bili_tile()
        host, tile = self.host, self.tile
        old._prop = {'audio-pts': 2.}.get
        old.fade_switch_audio.side_effect = None
        tile.muted, tile.volume = False, 46
        previous = tile.quality_button.text()
        host.stream_playback.on_reload(tile.room)
        self.assertEqual(tile.quality_button.text(), previous)
        host._resolvers[tile].resolved.emit('1001', 'refresh', 250, 'web', [])
        switch = host.stream_playback.switches[tile]
        stream = switch.player
        stream.audio_channel = 2
        props = {'vo-configured': True, 'video-out-params': {'w': 1280}, 'audio-pts': 1.}
        stream._prop = props.get
        for pos in (1., 1.1, 1.2):
            props['time-pos'] = pos
            switch.poll()
        old.fade_switch_audio.assert_not_called()
        props['demuxer-cache-duration'] = 1.5
        for pos in (i / 10 for i in range(13, 38)):
            props['audio-pts'] = props['time-pos'] = pos
            switch.poll()
        stream.reapply_audio_channel.assert_called_once()
        old.fade_switch_audio.assert_called_once()
        finish = old.fade_switch_audio.call_args.args[1]
        switch.cancel()
        old.fade_switch_audio.assert_called_with(1.)
        finish()
        self.assertIs(host.players[tile], old)
        stream.set_muted.assert_called_with(True)
        old.release_for_replacement.assert_not_called()

    def test_slow_resolver_leaves_time_for_preloading_but_each_phase_can_expire(self):
        old = self.live_bili_tile()
        host, tile = self.host, self.tile
        tile.set_quality(400)
        switch = host.stream_playback.switches[tile]
        switch.started -= 16
        switch.poll()
        self.assertNotIn(tile, host._resolvers)
        self.assertNotIn(tile, host.stream_playback.switches)
        tile.set_quality(400)
        switch = host.stream_playback.switches[tile]
        switch.started -= 11
        host._resolvers[tile].resolved.emit('1001', 'new', 400, 'web', [])
        switch.started -= 5
        switch.poll()
        self.assertIs(host.stream_playback.switches.get(tile), switch)
        self.assertIs(host.players[tile], old)
        switch.started -= 11
        switch.poll()
        self.assertNotIn(tile, host.stream_playback.switches)
        self.assertIs(host.players[tile], old)

    def test_switch_cancellation_stops_only_candidate(self):
        old = self.live_bili_tile()
        host, tile = self.host, self.tile
        for action in ('timeout', 'pause', 'room', 'close'):
            with self.subTest(action=action):
                tile.set_quality(400)
                host._resolvers[tile].resolved.emit('1001', 'new', 400, 'web', [])
                switch = host.stream_playback.switches[tile]
                if action == 'pause':
                    host.stream_playback.on_pause_toggled(tile.room)
                    old.set_paused.assert_called_with(True)
                    tile.set_paused(False)
                elif action == 'close':
                    host._closing = True
                    host.stream_playback.cancel_switches()
                else:
                    if action == 'room':
                        tile.room['room_id'] = '1002'
                    else:
                        switch.started -= 16
                    switch.poll()
                self.assertNotIn(tile, host.stream_playback.switches)
                self.assertFalse(switch.timer.isActive())
                switch.player.release_for_replacement.assert_called_once()
                self.assertIs(host.players[tile], old)
                old.release_for_replacement.assert_not_called()
                if action == 'room':
                    self.assertEqual(tile.quality, 400)
                    tile.room['room_id'] = '1001'
                    tile.quality = tile.room['quality'] = 250
                elif action != 'close':
                    self.assertEqual(tile.quality, 250)

    def test_drop_waits_for_switch_outputs_to_retire(self):
        from ddm.wall_widgets import WallGrid
        self.live_bili_tile()
        host, tile = self.host, self.tile
        callbacks = []
        for _ in range(2):
            host.stream_playback.on_reload(tile.room)
            host._resolvers[tile].resolved.emit('1001', 'refresh', 250, 'web', [])
            switch = host.stream_playback.switches[tile]
            switch.player.release_for_replacement.side_effect = lambda cb: callbacks.append(cb) or object()
            switch.cancel()
        host.wall.grid = Mock()
        host.wall._pane_borders = {}
        host.wall._quick_danmaku_layer = None
        WallGrid._drop_tile(host.wall, tile)
        callbacks[0]()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertTrue(isValid(tile))
        callbacks[1]()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(isValid(tile))

    def test_switch_rejects_a_draining_head_start_then_accepts_refill(self):
        old = self.live_bili_tile()
        host, tile = self.host, self.tile
        tile.set_quality(400)
        host._resolvers[tile].resolved.emit('1001', 'https://new.invalid/', 400, 'web', [])
        switch = host.stream_playback.switches[tile]
        switch.player.state = 'playing'
        props = {'vo-configured': True, 'video-out-params': {'w': 960}}
        switch.player._prop = props.get
        for i in range(40):
            props['time-pos'] = i / 10
            props['demuxer-cache-duration'] = 8.6 - max(0, i - 12) / 10
            switch.poll()
            self.assertIs(host.players[tile], old)
        props['paused-for-cache'] = True
        switch.poll()
        props['paused-for-cache'] = False
        for i in range(35):
            props['time-pos'] += .1
            props['demuxer-cache-duration'] = 1.5
            switch.poll()
        self.assertIs(host.players[tile], switch.player)
        old.release_for_replacement.assert_called_once()

    def test_switch_audio_has_no_shared_silence_and_obeys_mute(self):
        from ddm.player import TilePlayer
        from ddm.audio_output import linear_volume
        old, new = (TilePlayer(self.tile.video, self.host) for _ in range(2))
        for player in (old, new):
            player.player = Mock(mute=False)
            player.set_volume(60)
        new.set_muted(True)
        done = Mock()
        old.fade_switch_audio(0., done, incoming=new)
        self.assertEqual(new.player.volume, 0)
        self.assertFalse(new.player.mute)
        for i in range(8):
            if i == 2:
                old.set_muted(True)
                self.assertTrue(new.player.mute)
                old.set_volume(25)
            if i == 4:
                old.set_muted(False)
            old._switch_fade.timeout.emit()
            self.assertEqual(new.player.mute, old.player.mute)
            self.assertEqual(new.volume, old.volume)
            # mpv applies the cube of its volume control.
            total = sum((p.player.volume / linear_volume(old.volume)) ** 3 for p in (old, new))
            self.assertAlmostEqual(total, 1.)
        done.assert_called_once()
        self.assertEqual(old.player.volume, 0)
        old.set_muted(True)
        self.assertFalse(new.player.mute)

    def test_switch_gain_respects_volume_audit_and_player_stop(self):
        from ddm.player import TilePlayer
        from ddm.audio_output import linear_volume
        player = TilePlayer(self.tile.video, self.host)
        core = player.player = Mock(mute=False)
        player.set_volume(80)
        player.set_switch_gain(.5)
        self.assertAlmostEqual(core.volume, linear_volume(80) * .5)
        player.sync_audio(60, False, 0)
        self.assertAlmostEqual(core.volume, linear_volume(60) * .5)
        self.assertEqual(player.volume, 60)
        complete = Mock()
        player.fade_switch_audio(0., complete)
        for _ in range(4):
            player._switch_fade.timeout.emit()
        player.set_muted(True)
        player.sync_audio(40, True, 0)
        self.assertAlmostEqual(core.volume, linear_volume(40) * .25)
        for _ in range(4):
            player._switch_fade.timeout.emit()
        complete.assert_called_once()
        self.assertEqual(core.volume, 0.)
        self.assertTrue(core.mute)
        complete.reset_mock()
        player.fade_switch_audio(1., complete)
        player.stop()
        self.assertIsNone(player._switch_fade)
        self.assertEqual(player._switch_gain, 1.)
        complete.assert_not_called()

    def test_disabled_smooth_switch_uses_regular_player(self):
        old = self.live_bili_tile()
        self.host.settings['bili_smooth_switch'] = False
        self.tile.set_quality(400)
        self.assertEqual(self.tile.quality_button.text(), '获取画质…')
        self.host._resolvers[self.tile].resolved.emit('1001', 'direct', 400, 'web', [])
        old.play.assert_called_once()
        self.assertIs(self.host.players[self.tile], old)

    def test_replacement_waits_for_old_output_without_blocking_or_restarting_stale_rooms(self):
        from ddm.player import TilePlayer
        host, tile = self.host, self.tile
        host._replay_suppressed = {}
        for action in ('replace', 'stop', 'close'):
            with self.subTest(action=action), patch('ddm.player.QThreadPool') as pool:
                player = host.players[tile] = TilePlayer(tile.video, host)
                core = player.player = Mock()
                host.stream_playback.stop_tile(tile, replacing=True)
                self.assertTrue(player._released)
                self.assertIsNone(player.player)
                core.command.assert_not_called()
                core.terminate.assert_not_called()
                tile.room = dict(room_id='2002', live=True)
                host.start_tile(tile)
                host.stream_playback.stop_tile(tile)
                tile.room = dict(room_id='3003', live=True)
                host.start_tile(tile)
                self.assertNotIn(tile, host._resolvers)
                if action == 'stop':
                    host.stream_playback.stop_tile(tile)
                elif action == 'close':
                    host._closing = True
                pool.globalInstance.return_value.start.call_args.args[0]()
                self.app.processEvents()
                core.terminate.assert_called_once_with()
                if action == 'replace':
                    self.assertEqual(host._resolvers[tile].room_id, '3003')
                    host.stream_playback.stop_tile(tile)
                self.assertNotIn(tile, host._resolvers)

    def test_first_stream_uses_selected_resolution_and_manual_change_removes_pending(self):
        self.tile.room.update(_streamer_playback=True, _streamer_pending_height=1440)
        self.host.start_tile(self.tile)
        resolver = self.host._resolvers[self.tile]
        self.assertEqual(resolver.streamer_height, 1440)
        resolver.applied_streamer_quality = True
        resolver.resolved.emit('1001', 'preferred', 15000, 'web', [])
        self.assertEqual(self.tile.quality, 15000)
        self.assertNotIn('_streamer_pending_height', self.tile.room)
        self.tile.room['_streamer_pending_height'] = 1440
        self.host._sender_tile = lambda: self.tile
        self.host.stream_playback.on_quality_changed(self.tile.room, 250)
        self.assertIsNone(self.host._resolvers[self.tile].streamer_height)
        self.assertEqual(self.tile.quality, 250)

    def test_initial_quality_fallback_and_manual_choice_are_kept_on_reload(self):
        self.tile.room['_entry_pending_height'] = 1080
        self.host._sender_tile = lambda: self.tile
        self.host._clear_freeze_recovery = Mock()
        self.host.start_tile(self.tile)
        resolver = self.host._resolvers[self.tile]
        self.assertEqual(resolver.streamer_height, 1080)
        resolver.resolved.emit('1001', 'fallback', 80, 'web', [])
        self.assertEqual((self.tile.quality, self.tile.room['quality']), (80, 80))
        self.assertNotIn('_entry_pending_height', self.tile.room)
        self.host.stream_playback.on_reload(self.tile.room)
        resolver = self.host._resolvers[self.tile]
        self.assertEqual(resolver.quality, 80)
        self.assertIsNone(resolver.streamer_height)
        self.tile.room['_entry_pending_height'] = 720
        self.host.stream_playback.on_quality_changed(self.tile.room, 400)
        self.assertNotIn('_entry_pending_height', self.tile.room)
        self.host.stream_playback.on_reload(self.tile.room)
        resolver = self.host._resolvers[self.tile]
        self.assertEqual(resolver.quality, 400)
        self.assertIsNone(resolver.streamer_height)

    def test_pending_recording_cannot_follow_a_replaced_room(self):
        self.host._capture_quality[self.tile] = ('previous', 250)
        self.host._pending_capture[self.tile] = True
        self.host._restore_capture_quality.side_effect = self.host._capture_quality.pop
        self.tile.room.update(_streamer_playback=True, _streamer_pending_height=1440)
        self.host.start_tile(self.tile)
        self.host._restore_capture_quality.assert_called_once_with(self.tile)
        self.assertNotIn(self.tile, self.host._pending_capture)
        self.assertEqual(self.host._resolvers[self.tile].streamer_height, 1440)

    def test_resolver_tries_configured_resolution_then_lower_if_unavailable(self):
        resolver = StreamResolver('test:1001', 1, self.host, platform=object())
        resolver.streamer_height = 2160
        tiers = [{'desc': '3840x2160', 'qn': 4}, {'desc': '2560x1440', 'qn': 3},
                 {'desc': '1920x1080', 'qn': 1}]
        attempted = []
        def play():
            attempted.append(resolver.quality)
            if resolver.quality == 4:
                raise ValueError('4K unavailable')
            return 'preferred', 3, 'test', {}
        with patch.object(resolver, '_platform_play_url', side_effect=play):
            actual = resolver._prefer_streamer_resolution(('fallback', 1, 'test', {}), tiers)
        self.assertEqual(attempted, [4, 3])
        self.assertEqual(actual[:2], ('preferred', 3))
        self.assertTrue(resolver.applied_streamer_quality)

    def test_highest_entry_quality_uses_the_first_native_tier_and_keeps_fixed_sources(self):
        resolver = StreamResolver('fixture:1001', 80, self.host, platform=object())
        resolver.streamer_height = 0
        fallback = ('fallback', 80, 'fixture', {})
        options = [{'qn': 10000, 'desc': '最高可用'}, {'qn': 4, 'desc': '2160P'},
                   {'qn': 80, 'desc': '720P'}]
        with patch.object(resolver, '_platform_play_url', return_value=('highest', 4, 'fixture', {})) as play:
            self.assertIs(resolver._prefer_streamer_resolution(fallback, [{'qn': 0, 'desc': '源自适应'}]), fallback)
            play.assert_not_called()
            self.assertEqual(resolver._prefer_streamer_resolution(fallback, options)[:2], ('highest', 4))
            play.assert_called_once_with()

    def test_wall_quality_command_supersedes_first_streamer_request(self):
        self.tile.room.update(_streamer_playback=True, _streamer_pending_height=1440)
        self.host.start_tile(self.tile)
        previous = self.host._resolvers[self.tile]
        self.host.start_tile(self.tile, wall_quality=WallQualityRequest(720, (250, 80)))
        self.assertTrue(previous.cancelled)
        self.assertNotIn('_streamer_pending_height', self.tile.room)
        self.assertIsNone(getattr(self.host._resolvers[self.tile], 'streamer_height', None))

    def test_module_import_does_not_load_host_widgets_or_player(self):
        result = subprocess.run([sys.executable, '-c', "import sys; import ddm.stream_playback; "
            "assert not {'ddm.app','ddm.widgets','ddm.player','mpv'}.intersection(sys.modules)"],
            cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(vars(self.host.stream_playback), {'host': self.host})

    def test_idle_host_import_defers_media_libraries(self):
        result = subprocess.run([sys.executable, '-c', "import sys; import ddm.app; "
            "assert 'mpv' not in sys.modules and 'PySide6.QtMultimedia' not in sys.modules; "
            "from ddm.player import mpv; assert mpv is sys.modules['mpv']"],
            cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_audio_baseline_pending_never_blocks_playback_or_reads_a_dead_window(self):
        playback = self.host.stream_playback
        pending = self.host._audio_reload = Mock()
        with patch('ddm.stream_playback.QThreadPool') as pool:
            self.host._play_on(self.tile, 'fixture:first')
            pool.globalInstance.return_value.start.assert_called_once()
            query = pool.globalInstance.return_value.start.call_args.args[0]
        self.host.players[self.tile].play.assert_called_once()
        with patch('PySide6.QtMultimedia.QMediaDevices.defaultAudioOutput') as audio:
            audio.return_value.id.return_value = b'first'
            playback.check_audio_output_device()
            audio.assert_not_called()
            query()
            audio.return_value.id.return_value = b'next'
            playback.check_audio_output_device()
            self.assertEqual(self.host._default_audio_output_id, b'first')
            pending.check.assert_called_once_with(self.host, b'next')
            self.host._closing = True
            playback.check_audio_output_device()
            self.assertEqual(audio.call_count, 2)

    def test_audio_change_during_first_query_or_failed_query_forces_an_audit(self):
        playback = self.host.stream_playback
        reload = self.host._audio_reload = Mock()
        with patch('ddm.stream_playback.QThreadPool') as pool, \
                patch('PySide6.QtMultimedia.QMediaDevices.defaultAudioOutput') as audio:
            for failed in (False, True):
                playback._start_audio_monitor()
                if not failed:
                    self.host._audio_devices.audioOutputsChanged.emit()
                audio.side_effect = OSError() if failed else None
                audio.return_value.id.return_value = b'next'
                pool.globalInstance.return_value.start.call_args.args[0]()
                audio.side_effect = None
                playback.check_audio_output_device()
                self.assertIsNone(self.host._default_audio_output_id)
                reload.check.assert_called_once_with(self.host, b'next')
                reload.reset_mock()

    def test_audio_monitor_starts_once_at_first_accepted_stream(self):
        self.host._play_on(self.tile, 'fixture:stale', room_id='different')
        self.assertIsNone(self.host._audio_devices)
        self.host._play_on(self.tile, 'fixture:first')
        monitor = self.host._audio_devices
        self.assertIsNotNone(monitor)
        self.assertIs(monitor.parent(), self.host)
        self.host._play_on(self.tile, 'fixture:second')
        self.assertIs(self.host._audio_devices, monitor)
        self.host._audio_device_timer.start.assert_called_once_with()

    def test_bili_reconnect_passes_only_failed_host_and_preserves_quality(self):
        self.tile.quality = self.tile.room['quality'] = 10000
        self.tile.stream_url = 'https://old.test/path?token=fixture'
        player = self.host.players[self.tile] = SimpleNamespace(
            diagnostic_room='1001', stream_url=self.tile.stream_url, state='error', stream_codec='avc')
        self.host.start_tile(self.tile)
        resolver = self.host._resolvers[self.tile]
        self.assertEqual(resolver.avoid_host, 'old.test')
        self.assertEqual(resolver.quality, 10000)
        self.assertEqual(self.tile.room['quality'], 10000)
        for player.state, player.diagnostic_room in (('playing', '1001'), ('error', '2002')):
            self.host.start_tile(self.tile)
            self.assertFalse(getattr(self.host._resolvers[self.tile], 'avoid_host', ''))

    def test_request_gates_and_platform_offline_handling(self):
        for state in ('closing', 'empty', 'offline', 'missing-plugin', 'tray', 'sync'):
            with self.subTest(state=state):
                self.host._closing = state == 'closing'
                self.tile.room = {'room_id': '' if state == 'empty' else '1001', 'live': state != 'offline'}
                if state == 'missing-plugin':
                    self.tile.room['room_id'] = 'fixture:1'
                self.host._tray = SimpleNamespace(hold_playback=lambda tile: state == 'tray')
                self.host._match_sync_holds.return_value = state == 'sync'
                self.host.start_tile(self.tile)
                self.assertEqual(self.host._resolvers, {})
        self.assertIn(self.tile, self.host._match_sync_saved)
        self.host._offline_tile.assert_called_once_with(self.tile)

    def test_explicit_menu_restores_a_legacy_auto_selection_to_the_actual_tier(self):
        room_id = 'tencent_video:fixture'
        self.tile.room.update(room_id=room_id, quality=AUTO_QUALITY)
        self.tile.quality = AUTO_QUALITY
        self.host.plugins.platform_for.return_value = SimpleNamespace(kind='tencent_video', quality_options_are_exact=True)
        self.host._play_on = Mock()
        self.host.start_tile(self.tile)
        resolver = self.host._resolvers[self.tile]
        resolver.resolved.emit(room_id, 'fixture:program', 720, 'tencent_video', [{'qn': 720, 'desc': '720P'}])
        self.assertEqual((self.tile.quality, self.tile.room['quality']), (720, 720))
        self.assertEqual(self.host._play_on.call_args.kwargs['requested_quality'], 720)

    def test_platform_session_survives_quality_change_but_not_stop_or_room_change(self):
        class Provider:
            kind = 'tencent_video'
            def release_playback_session(self, owner):
                released.append(owner)
        released = []
        self.host.plugins.platform_for.return_value = Provider()
        self.tile.room['room_id'] = 'tencent_video:1'
        self.host.start_tile(self.tile)
        original = self.host._resolvers[self.tile].playback_session
        self.tile.quality = 720
        self.host.start_tile(self.tile)
        self.assertEqual(self.host._resolvers[self.tile].playback_session, original)
        self.tile.room['room_id'] = 'tencent_video:2'
        self.host.start_tile(self.tile)
        other = self.host._resolvers[self.tile].playback_session
        self.assertNotEqual(other, original)
        self.host._replay_suppressed = {}
        self.host.stream_playback.stop_tile(self.tile)
        self.assertEqual(released, [original, other])

    def test_resolver_forwards_owner_through_platform_codec_adapter(self):
        from ddm.plugin_types import Platform

        class PlatformWithOwner(Platform):
            def play_url(self, room_id, quality, *, playback_session):
                self.received = playback_session
                return 'fixture:stream', quality, 'fixture'

        provider = PlatformWithOwner()
        resolver = StreamResolver('fixture:room', 720, self.host, platform=provider)
        resolver.playback_session = 'tile-owner'
        self.assertEqual(resolver._platform_play_url()[0], 'fixture:stream')
        self.assertEqual(provider.received, 'tile-owner')

    def test_browser_profile_location_follows_plugin_and_disposable_mode(self):
        import os
        from ddm.plugin_types import PluginContext

        context = SimpleNamespace(name='fixture')
        with patch.dict(os.environ, DDM_NO_SAVE='1'):
            self.assertIsNone(PluginContext.account_browser_directory(context))
        with patch.dict(os.environ, DDM_NO_SAVE='0'), patch('ddm.config.data_root', return_value='sandbox'):
            self.assertEqual(PluginContext.account_browser_directory(context),
                             Path('sandbox/utils/accounts/browser-profiles/fixture'))
            context.name = '../another_plugin'
            with self.assertRaises(ValueError):
                PluginContext.account_browser_directory(context)

    def test_account_change_reopens_active_tile_and_leaves_paused_tile_paused(self):
        self.tile.room['room_id'] = 'tencent_video:fixture'
        self.host.plugins.platform_for.return_value = SimpleNamespace(kind='tencent_video')
        self.host._retry_timers = {}
        self.tile.set_video_active = Mock()
        stream = self.host.stream_playback
        self.host.start_tile(self.tile)
        self.host.start_tile = Mock()
        stream.platform_account_changed('unrelated')
        self.host.start_tile.assert_not_called()
        stream.platform_account_changed('tencent_video')
        self.host.start_tile.assert_called_once_with(self.tile)
        self.assertEqual(self.tile.stream_url, '')
        self.assertEqual(self.tile.quality, 250)
        self.host.start_tile.reset_mock()
        self.tile.set_paused(True)
        stream.platform_account_changed('tencent_video')
        self.host.start_tile.assert_not_called()
        self.assertTrue(self.tile.codec_reconnect_pending)

    def test_account_rotation_restarts_an_interrupted_first_request_only_for_its_tile(self):
        class Provider:
            kind = 'tencent_video'

            def release_playback_session(self, owner):
                pass

        provider = Provider()
        stream = self.host.stream_playback
        self.host.plugins.platform_for.return_value = provider
        self.host._retry_timers = {}
        self.host._replay_suppressed = {}
        self.host._stop_tile.side_effect = stream.stop_tile
        self.tile.room['room_id'] = 'tencent_video:one'
        self.tile.set_video_active = Mock()
        self.host.start_tile(self.tile)
        resolver = self.host._resolvers[self.tile]
        first_owner = resolver.playback_session
        resolver.finished.emit()  # The account closed the browser before its change reached Qt.
        self.assertNotIn(self.tile, self.host._resolvers)

        self.tile.room['room_id'] = 'tencent_video:another'
        stream.platform_account_changed(provider.kind)
        self.assertNotIn(self.tile, self.host._resolvers)
        self.tile.room['room_id'] = 'tencent_video:one'
        self.tile.isHidden.return_value = True
        stream.platform_account_changed(provider.kind)
        self.assertNotIn(self.tile, self.host._resolvers)
        self.tile.isHidden.return_value = False
        stream.platform_account_changed(provider.kind)
        self.assertIn(self.tile, self.host._resolvers)
        self.assertNotEqual(self.host._resolvers[self.tile].playback_session, first_owner)

        stream.stop_tile(self.tile)
        stream.platform_account_changed(provider.kind)
        self.assertNotIn(self.tile, self.host._resolvers)

    def test_confirmed_end_marks_current_room_offline_without_retry(self):
        key = 'tencent_video:fixture'
        self.tile.room.update(room_id=key, live=True)
        self.host.plugins.platform_for.return_value = SimpleNamespace(kind='tencent_video')
        self.host._on_status_updated = Mock()
        self.host.start_tile(self.tile)
        retired = self.host._resolvers[self.tile]
        self.host.start_tile(self.tile)
        current = self.host._resolvers[self.tile]
        retired.live_ended = current.live_ended = True
        retired.failed.emit(key, "赛事已结束")
        self.host._on_status_updated.assert_not_called()
        current.failed.emit(key, "赛事已结束")
        self.host._on_status_updated.assert_called_once()
        info = self.host._on_status_updated.call_args.args[0][key]
        self.assertEqual((info['live'], info['live_known']), (False, True))
        self.host._schedule_retry.assert_not_called()

    def test_only_current_plugin_failure_shows_public_message_and_keeps_retry(self):
        key = 'tencent_video:fixture'
        self.tile.room.update(room_id=key, live=True)
        self.host.plugins.platform_for.return_value = SimpleNamespace(kind='tencent_video')
        self.host.start_tile(self.tile)
        old = self.host._resolvers[self.tile]
        self.host.start_tile(self.tile)
        current = self.host._resolvers[self.tile]
        old.failure_user_message = '已作废的提示'
        old.failed.emit(key, 'stale diagnostic')
        self.host.playback_recovery.record_failure.assert_not_called()
        current.failure_user_message = '正在等待腾讯视频访客播放器，请稍后重试。'
        current.failed.emit(key, 'private diagnostic')
        self.tile.set_status.assert_called_with('连接失败', detail=current.failure_user_message)
        self.host.playback_recovery.record_failure.assert_called_once_with(
            self.tile, reason='private diagnostic', user_message=current.failure_user_message)
        self.host._schedule_retry.assert_called_once_with(self.tile)

    def test_replacement_and_finished_preserve_request_identity_and_parent(self):
        self.host.start_tile(self.tile)
        first = self.host._resolvers[self.tile]
        self.host.start_tile(self.tile, stream_quality=80)
        second = self.host._resolvers[self.tile]
        self.assertTrue(first.is_cancelled())
        self.assertIs(first.parent(), self.host)
        self.assertIs(second.parent(), self.host)
        self.assertEqual((first.options['source_offset'], second.options['source_offset']), (0, 1))
        self.assertEqual(second.quality, 80)
        self.assertEqual(second.options['codec'], 'avc')
        first.finished.emit()
        self.assertIs(self.host._resolvers[self.tile], second)
        self.assertNotIn(first, self.host._resolvers_running)
        second.finished.emit()
        self.assertEqual(self.host._resolvers, {})
        self.assertEqual(self.host._resolvers_running, set())
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(isValid(first))
        self.assertFalse(isValid(second))

    def test_wall_resolution_candidates_use_only_the_requested_size_or_lower(self):
        self.tile.quality_options = [
            {'qn': 400, 'desc': '1080P'}, {'qn': 20000, 'desc': '4K'},
            {'qn': 15000, 'desc': '2K'}, {'qn': 250, 'desc': '超清'}]
        self.assertEqual(wall_quality_request(self.tile, 2160).tiers, (20000, 15000, 400, 250))
        self.assertFalse(allows_wall_quality(self.tile, wall_quality_request(self.tile, 2160), 250, []))
        self.assertTrue(allows_wall_quality(self.tile, WallQualityRequest(2160, (400, 250)), 250, []))
        self.assertEqual(wall_quality_request(self.tile, 1440).tiers, (15000, 400, 250))
        self.assertEqual(wall_quality_request(self.tile, 480).tiers, ())
        self.tile.room['room_id'] = 'fixture:1'
        self.tile.quality_options = [
            {'qn': 23, 'desc': '1080x1920'}, {'qn': 9, 'desc': '720x1280'},
            {'qn': 70, 'desc': '960x1706'}]
        self.assertEqual(wall_quality_request(self.tile, 1020).tiers, (70, 9))

    def test_wall_resolution_retries_lower_and_rejects_a_higher_returned_stream(self):
        self.host._play_on = Mock()
        self.tile.quality = self.tile.actual_quality = self.tile.room['quality'] = 80
        self.tile._player_active = True
        self.host.players[self.tile] = Player(self.tile.video, self.host)
        request = WallQualityRequest(2160, (20000, 15000, 250))
        self.host.start_tile(self.tile, wall_quality=request)
        first = self.host._resolvers[self.tile]
        self.assertEqual(first.quality, 20000)
        first.login_required = True
        first.failed.emit('1001', '4K requires login')
        second = self.host._resolvers[self.tile]
        self.assertEqual(second.quality, 15000)
        with patch('ddm.media_sources.discard') as discard:
            second.resolved.emit('1001', 'fixture:rejected', 20000, 'web', [])
            discard.assert_called_once_with('fixture:rejected')
        third = self.host._resolvers[self.tile]
        self.assertEqual(third.quality, 250)
        self.assertEqual(self.tile.room['quality'], 80)
        self.host._play_on.assert_not_called()
        third.resolved.emit('1001', 'fixture:720p', 250, 'web', [])
        self.assertEqual(self.tile.room['quality'], 250)
        self.assertEqual(self.host._play_on.call_args.args[1:3], ('fixture:720p', 250))
        self.assertEqual(self.host._play_on.call_args.kwargs['requested_quality'], 250)

    def test_wall_resolution_exhaustion_keeps_a_playing_picture(self):
        self.host._play_on = Mock()
        self.tile.quality = self.tile.actual_quality = self.tile.room['quality'] = 400
        self.tile._player_active = True
        self.tile.paused = True
        player = self.host.players[self.tile] = Player(self.tile.video, self.host)
        self.host.start_tile(self.tile, wall_quality=WallQualityRequest(720, (250, 80)))
        for quality in (250, 80):
            resolver = self.host._resolvers[self.tile]
            self.assertEqual(resolver.quality, quality)
            resolver.failed.emit('1001', 'fixture unavailable')
        self.assertFalse(self.host._resolvers)
        self.assertEqual((self.tile.quality, self.tile.actual_quality, self.tile.room['quality']), (400, 400, 400))
        self.assertIs(self.host.players[self.tile], player)
        self.assertTrue(self.tile.paused)
        self.assertIn('继续播放原画面', self.tile.codec_probe_note)
        self.tile.set_status.assert_not_called()
        self.host._play_on.assert_not_called()
        self.host._schedule_retry.assert_not_called()

    def test_wall_resolution_exhaustion_without_a_picture_reports_failure(self):
        for login_required in (False, True):
            with self.subTest(login_required=login_required):
                self.host.start_tile(self.tile, wall_quality=WallQualityRequest(720, (250, 80)))
                for quality in (250, 80):
                    resolver = self.host._resolvers[self.tile]
                    self.assertEqual(resolver.quality, quality)
                    resolver.login_required = login_required and quality == 80
                    resolver.failed.emit('1001', 'fixture unavailable')
                self.assertFalse(self.host._resolvers)
                self.tile.set_status.assert_called_with(
                    '连接失败', detail='fixture unavailable' if login_required else '')
        self.host._schedule_retry.assert_not_called()

    def test_wall_resolution_respects_a_recording_lock_set_during_the_request(self):
        self.host._play_on = Mock()
        self.host.start_tile(self.tile, wall_quality=WallQualityRequest(2160, (20000, 15000)))
        resolver = self.host._resolvers[self.tile]
        self.host._capture_quality[self.tile] = 250
        with patch('ddm.media_sources.discard') as discard:
            resolver.resolved.emit('1001', 'fixture:late', 20000, 'web', [])
            discard.assert_called_once_with('fixture:late')
        resolver.finished.emit()
        self.assertFalse(self.host._resolvers)
        self.assertEqual(self.tile.quality, 250)
        self.host._play_on.assert_not_called()

    def test_late_results_reject_changed_room_quality_codec_cancel_close_and_removal(self):
        self.host._play_on = Mock()
        for change in ('room', 'quality', 'codec', 'cancel', 'close', 'removed', 'superseded'):
            with self.subTest(change=change):
                self.tile.room['room_id'], self.tile.quality = '1001', 250
                self.host.settings['bili_codec'], self.host._closing = 'avc', False
                self.host.wall.tiles = [self.tile]
                self.host.start_tile(self.tile)
                pending = self.host._resolvers[self.tile]
                if change == 'room': self.tile.room['room_id'] = '1002'
                elif change == 'quality': self.tile.quality = 80
                elif change == 'codec': self.host.settings['bili_codec'] = 'av1'
                elif change == 'cancel': pending.cancel()
                elif change == 'close': self.host._closing = True
                elif change == 'removed': self.host.wall.tiles = []
                else: self.host.start_tile(self.tile)
                pending.resolved.emit('1001', 'fixture:stream', 250, 'web', [])
                pending.failed.emit('1001', 'fixture failure')
        self.host._play_on.assert_not_called()
        self.host.refresh_status.assert_not_called()

    def test_indicator_updates_only_for_the_current_resolver(self):
        from threading import Thread

        self.host.start_tile(self.tile)
        first = self.host._resolvers[self.tile]
        worker = Thread(target=lambda: first.ad_wait_changed.emit(True))
        worker.start()
        worker.join()
        self.tile.state_control.set_ad_waiting.assert_called_once_with(False)
        self.app.processEvents()
        self.tile.state_control.set_ad_waiting.assert_called_with(True)

        self.host.start_tile(self.tile)
        second = self.host._resolvers[self.tile]
        first.ad_wait_changed.emit(True)
        first.ad_remaining_changed.emit(999)
        first.ad_media_changed.emit({'url': 'stale', 'position': 9})
        second.ad_wait_changed.emit(True)
        media = {'url': 'https://media.invalid/ad.mp4', 'position': 3}
        second.ad_media_changed.emit(media)
        second.ad_remaining_changed.emit(18)
        second.ad_remaining_changed.emit(0)
        second.ad_remaining_changed.emit(None)
        second.ad_wait_changed.emit(False)
        self.tile.state_control.set_ad_waiting.reset_mock()
        self.app.processEvents()
        self.assertEqual([call.args for call in self.tile.state_control.set_ad_waiting.call_args_list],
                         [(True,), (False,)])
        self.assertEqual([call.args for call in self.tile.state_control.set_ad_remaining.call_args_list],
                         [(18,), (0,), (None,)])
        self.tile.state_control.set_ad_media.assert_called_once_with(media)

        second.ad_wait_changed.emit(True)
        self.app.processEvents()
        second.finished.emit()
        self.tile.state_control.set_ad_waiting.assert_called_with(False)

    def test_platform_ad_callback_reaches_the_worker_signal(self):
        from ddm.plugins import Platform

        class GuestPlatform(Platform):
            def play_url(self, room_id, quality, *, cancelled, on_ad_wait):
                self.cancelled = cancelled()
                on_ad_wait(True)
                on_ad_wait(False)
                return "fixture:stream", 0, "guest"

        platform = GuestPlatform()
        resolver = StreamResolver("guest:1", platform=platform, codec="hevc")
        states = []
        resolver.ad_wait_changed.connect(states.append)
        self.assertEqual(resolver._platform_play_url(), ("fixture:stream", 0, "guest", {}))
        self.assertFalse(platform.cancelled)
        self.assertEqual(states, [True, False])

    def test_optional_ad_seconds_reach_the_worker_without_ending_ad_at_zero(self):
        from ddm.plugins import Platform

        class CountdownPlatform(Platform):
            def play_url(self, room_id, quality, *, on_ad_wait, on_ad_remaining, on_ad_media):
                on_ad_wait(True)
                on_ad_media({'url': 'https://media.invalid/ad.mp4', 'position': 3.0})
                for value in (18, 0, None):
                    on_ad_remaining(value)
                on_ad_wait(False)
                return 'fixture:stream', quality, 'guest'

        resolver = StreamResolver('guest:1', platform=CountdownPlatform())
        events = []
        resolver.ad_wait_changed.connect(lambda active: events.append(('waiting', active)))
        resolver.ad_remaining_changed.connect(lambda seconds: events.append(('seconds', seconds)))
        resolver.ad_media_changed.connect(lambda media: events.append(('media', media['position'])))
        resolver._platform_play_url()
        self.assertEqual(events, [('waiting', True), ('media', 3.0), ('seconds', 18), ('seconds', 0),
                                  ('seconds', None), ('waiting', False)])

    def test_resolving_feedback_stays_until_current_request_finishes(self):
        self.host._play_on = Mock()
        self.host.start_tile(self.tile)
        first = self.host._resolvers[self.tile]
        self.tile.reload_button.set_refreshing.assert_called_with(True)
        self.tile.reload_button.setEnabled.assert_called_with(False)
        self.tile.quality_button.setText.assert_called_with('获取画质…')
        self.host.start_tile(self.tile)
        second = self.host._resolvers[self.tile]
        first.finished.emit()
        self.tile.reload_button.set_refreshing.assert_called_with(True)
        self.tile.reload_button.setEnabled.assert_called_with(False)
        second.resolved.emit('1001', 'fixture:stream', 250, 'web', [])
        self.tile.reload_button.set_refreshing.assert_called_with(False)
        self.tile.reload_button.setEnabled.assert_called_with(True)
        self.tile.quality_button.setText.assert_called_with('自动 · 720p')

    def test_resolving_failure_and_unexpected_finish_clear_feedback(self):
        self.host.start_tile(self.tile)
        current = self.host._resolvers[self.tile]
        current.failed.emit('1001', 'fixture failure')
        self.tile.reload_button.set_refreshing.assert_called_with(False)
        self.tile.reload_button.setEnabled.assert_called_with(True)
        self.host.start_tile(self.tile)
        self.host._resolvers[self.tile].finished.emit()
        self.tile.reload_button.set_refreshing.assert_called_with(False)
        self.tile.reload_button.setEnabled.assert_called_with(True)

    def test_resolved_pause_then_normal_result_uses_old_factory_and_headers(self):
        self.host._play_on = Mock()
        self.host.start_tile(self.tile)
        pending = self.host._resolvers[self.tile]
        self.tile.paused = True
        pending.resolved.emit('1001', 'fixture:stream', 250, 'web', [])
        self.assertTrue(self.tile.codec_reconnect_pending)
        self.host._play_on.assert_not_called()
        self.host.start_tile(self.tile)
        pending = self.host._resolvers[self.tile]
        pending.resolved.emit('1001', 'fixture:stream', 250, 'web', [])
        self.assertNotIn(self.tile, self.host._resolvers)
        self.assertIs(self.host._play_on.call_args.kwargs['headers'], pending.headers)
        self.assertEqual(self.host._play_on.call_args.kwargs['room_id'], '1001')

    def test_play_creates_owned_player_once_and_routes_callbacks_after_move(self):
        self.host._play_on(self.tile, 'fixture:first', 250, headers={'X-Fixture': 'copy'})
        player = self.host.players[self.tile]
        self.assertIs(player.parent(), self.host)
        self.assertIs(player.video, self.tile.video)
        self.assertEqual(player.stream_headers, {'X-Fixture': 'copy'})
        self.assertIsNot(player.stream_headers, self.tile.stream_headers)
        player.set_muted.assert_called_with(False)
        player.set_volume.assert_called_with(31)
        self.host.recorder.on_resolved.assert_called_once_with(self.tile)
        self.host.plugins.emit.assert_called_once()
        self.host._play_on(self.tile, 'fixture:second')
        self.assertIs(self.host.players[self.tile], player)
        replacement = Tile(self.host)
        self.host.players = {replacement: player}
        player.stateChanged.emit('playing')
        player.pictureActivity.emit()
        self.host._on_player_state.assert_called_once_with(replacement, 'playing')
        self.host._on_picture_activity.assert_called_once_with(replacement)
        player.decoderFallback.emit('none')
        self.host._on_decoder_fallback.assert_called_once_with(player, 'none')

    def test_play_rejects_stale_callbacks_and_does_not_emit_after_failure(self):
        self.host._play_on(self.tile, 'fixture:ignored', room_id='1002')
        self.host._play_on(self.tile, 'fixture:ignored', requested_quality=80)
        self.assertEqual(self.host.players, {})
        self.host._play_on(self.tile, 'fixture:first')
        player = self.host.players[self.tile]
        self.host.recorder.reset_mock()
        self.host.plugins.emit.reset_mock()
        player.play.side_effect = RuntimeError('fixture media failure')
        self.host._play_on(self.tile, 'fixture:failed')
        self.tile.set_status.assert_called_with('fixture media failure')
        self.host.recorder.on_resolved.assert_not_called()
        self.host.plugins.emit.assert_not_called()

    def test_auto_quality_uses_current_player_tile_and_pending_request_guard(self):
        player = Player(self.tile.video, self.host)
        self.host.players[self.tile] = player
        self.tile.quality = AUTO_QUALITY
        player.auto_quality = SimpleNamespace(room_id='1001')
        self.host.start_tile = Mock()
        self.host._on_auto_quality(player, 80)
        self.host.start_tile.assert_called_once_with(self.tile, stream_quality=80)
        self.host._resolvers[self.tile] = object()
        self.host._on_auto_quality(player, 250)
        self.host.start_tile.assert_called_once()

    def test_login_failure_and_capture_cleanup_keep_existing_decisions(self):
        self.tile.room['room_id'] = 'fixture:1'
        self.host._accounts['fixture'] = {}
        self.host._pending_capture[self.tile] = object()
        self.host._on_resolve_failed(self.tile, 'login fixture', login_required=True)
        self.assertNotIn(self.tile, self.host._pending_capture)
        self.host._restore_capture_quality.assert_called_once_with(self.tile)
        self.assertTrue(self.host._accounts['fixture']['_login_expired'])
        self.host._on_resolve_failed(self.tile, 'login fixture', login_required=True)
        self.host._show_notice.assert_called_once_with('login fixture', kind='warning')
        self.host._schedule_retry.assert_not_called()
        self.host.refresh_status.assert_not_called()

    def test_window_deletion_owns_requests_and_players_without_extra_qobjects(self):
        self.host.start_tile(self.tile)
        request = self.host._resolvers[self.tile]
        self.host._play_on(self.tile, 'fixture:first')
        player = self.host.players[self.tile]
        self.assertEqual(vars(self.host.stream_playback), {'host': self.host})
        self.host.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(isValid(request))
        self.assertFalse(isValid(player))
        # tearDown must not queue deletion on an already deleted Qt object.
        self.host = QObject()


if __name__ == '__main__':
    unittest.main()
