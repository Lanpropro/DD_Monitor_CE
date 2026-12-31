"""Short-lived, muted second output for a live Bilibili tile."""
from collections import deque
from math import isfinite
from time import monotonic

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication, QRegion
from shiboken6 import isValid

from . import bili
from .playback_properties import poll_reader
from .video_surface import VideoSurface


def can_switch(host, tile, player):
    if (not host.settings.get('bili_smooth_switch', True) or not player
            or not tile._player_active or player.state != 'playing' or player.paused or tile.paused
            or not tile.stream_url or not tile.room.get('live') or not host._is_bili_tile(tile)
            or player.diagnostic_room != str(tile.room['room_id'])
            or tile not in host.wall.tiles or not tile.isVisible()
            or tile.property('pictureInPicture') or tile.property('pictureInPictureIndependent')
            or getattr(host, '_match_sync_active', False) or getattr(player, 'caption_playback', None)
            or getattr(tile, 'quality_locked', False) or tile in host._pending_capture
            or tile in host._capture_quality or tile in host.recorder.sessions):
        return False
    view = getattr(tile, '_replay_view', None)
    return view is None or not view.in_history


def _retire(player, surface):
    # Keep the output HWND alive until libmpv finishes terminating on its worker.
    if not isValid(surface):
        player.release()
        return
    surface.hide()
    tile = surface.parentWidget()
    tile._retiring_streams = getattr(tile, '_retiring_streams', 0) + 1

    def finished():
        if isValid(surface):
            surface._retiring = None
            surface.deleteLater()
        if isValid(tile):
            tile._retiring_streams -= 1
            if not tile._retiring_streams and getattr(tile, '_delete_after_streams', False):
                tile.deleteLater()

    surface._retiring = player.release_for_replacement(finished)
    if surface._retiring is None:
        finished()


class SmoothSwitch:
    def __init__(self, control, tile, original, previous_quality):
        self.control = control
        self.tile = tile
        self.original = original
        self.previous_quality = previous_quality
        self.room = str(tile.room['room_id'])
        self.target = tile.quality
        self.player = self.surface = None
        self.last_position = self.last_audio = None
        self.buffer_samples = deque(maxlen=32)
        self.fading = False
        self.started = monotonic()
        self.timer = QTimer(control.host)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)

    def prepare(self, url, profile, headers, commit):
        host, tile = self.control.host, self.tile
        # Resolving the URL and quality list can consume most of the first timeout.
        self.started = monotonic()
        self.commit = commit
        self.surface = VideoSurface(tile)
        self.surface.setObjectName('TileVideo')
        self.surface.setAttribute(Qt.WA_StyledBackground)
        self.surface.setGeometry(tile.video.geometry())
        self.surface.setMask(tile.video.mask())
        self.surface.stackUnder(tile.video)
        try:
            # Preview players disable the audio track. Keep a real, muted output instead.
            player = self.player = type(self.original)(self.surface, host)
            player.stream_url = url
            player.stream_headers = dict(headers or {})
            player.stream_codec = bili.codec_from_profile(profile)
            player.diagnostic_room = self.room
            player.set_muted(True)
            player.set_volume(int(tile.volume))
            player.set_audio_channel(int(tile.audio_channel))
            player.set_volume_normalization(bool(host.settings.get('volume_normalization', False)),
                                            host.settings.get('volume_normalization_curve'))
            # Avoid a speed change and audio resync at handoff when live catch-up is disabled.
            player.set_live_catchup_enabled(tile.state_control.live_catchup_enabled(host.settings))
            player.play(url, profile, headers, options=host.media_options(tile))
        except (OSError, RuntimeError, ValueError):
            self.cancel('无法加载新直播流')

    def _current(self):
        host, tile = self.control.host, self.tile
        return (not host._closing and isValid(tile) and host.players.get(tile) is self.original
                and str(tile.room.get('room_id')) == self.room and tile.quality == self.target)

    def _refilling(self, position, duration):
        # A new CDN can send a few seconds at once, then stop delivering packets.
        # Require the buffered end to keep pace over ~2 s, not just a large initial cache.
        samples = self.buffer_samples
        if (not isinstance(duration, (int, float)) or not isfinite(duration) or duration < .4):
            samples.clear()
            return False
        if samples and position <= samples[-1][0]:
            samples.clear()
        samples.append((position, duration))
        while len(samples) > 1 and position - samples[1][0] >= 1.8:
            samples.popleft()
        start, initial = samples[0]
        # Allow jitter from the demuxer's periodic cache updates.
        return position - start >= 1.8 and duration >= initial - .3

    def poll(self):
        host, tile = self.control.host, self.tile
        if self.control.switches.get(tile) is not self:
            return
        if not self._current() or not can_switch(host, tile, self.original):
            self.cancel()
            return
        if monotonic() - self.started >= 15:
            self.cancel('加载超时')
            return
        player = self.player
        if player is None or tile._interactive_resize or getattr(tile, '_presentation_changing', False):
            return
        if player.state in ('error', 'frozen'):
            self.cancel('新直播流无法播放')
            return
        if self.fading:
            return
        read = poll_reader(player)
        if (not read('vo-configured', False) or not read('video-out-params')
                or read('paused-for-cache', False) or read('eof-reached', False)):
            self.last_position = self.last_audio = None
            self.buffer_samples.clear()
            return
        audio = read('audio-pts')
        audible = not tile.muted and poll_reader(self.original)('audio-pts') is not None
        if audible and audio is None:
            self.last_position = self.last_audio = None
            return
        if audio is not None and self.last_audio is None and (player.audio_channel or player.volume_normalization):
            # Some outputs reset channel routing at startup. Reapply while still muted.
            player.reapply_audio_channel()
        position = read('time-pos')
        previous, self.last_position = self.last_position, position
        previous_audio, self.last_audio = self.last_audio, audio
        if (position is None or previous is None or position <= previous
                or (audible and (previous_audio is None or audio <= previous_audio))):
            return
        refilling = self._refilling(position, read('demuxer-cache-duration'))
        # Present underneath the live HWND for one tick before handing off the audio.
        surface, current = self.surface, tile.video
        mask = current.mask()
        if mask.isEmpty():
            # The native clipping timer also locates the mpv child HWND.
            mask = QRegion(current.rect())
        if surface.isHidden() or surface.geometry() != current.geometry() or surface.mask() != mask:
            surface.setGeometry(current.geometry())
            surface.setMask(mask)
            surface.stackUnder(current)
            surface.show()
            surface.stackUnder(current)
            return
        if player._bound_hwnd and int(surface.internalWinId()) != player._bound_hwnd:
            self.cancel('播放窗口已改变')
            return
        if QGuiApplication.platformName() == 'windows':
            # Allow for inward rounding of fractional-DPI client coordinates.
            if not surface.exposed_player_rect().contains(surface.rect().adjusted(2, 2, -2, -2)):
                return
        if not refilling:
            return
        if audible and tile.volume and not self.original.muted and not self.original._replay_muted:
            self.fading = True
            self.original.fade_switch_audio(0., self._handoff, incoming=player)
        else:
            self._handoff()

    def _handoff(self):
        tile = self.tile
        if self.control.switches.get(tile) is not self:
            return
        if (not self._current() or not can_switch(self.control.host, tile, self.original)
                or self.player.state in ('error', 'frozen') or self.player._prop('paused-for-cache', False)
                or self.player._prop('eof-reached', False) or tile._interactive_resize
                or getattr(tile, '_presentation_changing', False)
                or self.surface.geometry() != tile.video.geometry()
                or (self.player._bound_hwnd and int(self.surface.internalWinId()) != self.player._bound_hwnd)):
            self.cancel()
            return
        self.commit(prepared=self)
        if self.control.switches.get(tile) is self:
            self.cancel()

    def _finish(self):
        self.timer.stop()
        self.timer.deleteLater()
        self.control.switches.pop(self.tile)
        if isValid(self.tile):
            self.control._refreshing(self.tile, False, keep_quality=True)

    def cancel(self, reason='', *, restore=True):
        if self.control.switches.get(self.tile) is not self:
            return
        host, tile = self.control.host, self.tile
        self._finish()
        if self.fading:
            self.player.set_muted(True)
            if isValid(self.original) and not self.original._released:
                self.original.fade_switch_audio(1.)
        resolver = host._resolvers.pop(tile, None)
        if resolver is not None:
            resolver.cancel()
        if self.player is not None:
            _retire(self.player, self.surface)
        elif self.surface is not None and isValid(self.surface):
            self.surface.deleteLater()
        if restore and self._current():
            tile.quality = tile.room['quality'] = self.previous_quality
            tile.set_actual_quality(self.original.actual_quality)
            host._save_timer.start()
            if reason:
                tile.quality_button.setToolTip(f'切换失败，保留原画面：{reason}')

    def activate(self):
        tile, surface = self.tile, self.surface
        old = tile.video
        self._finish()
        surface.setGeometry(old.geometry())
        surface.setMask(old.mask())
        surface.setMouseTracking(True)
        surface.installEventFilter(tile)
        old.removeEventFilter(tile)
        tile._restore_normal_cursor()
        for child in (tile.cover, tile.add_room_button, tile.offline_room_actions):
            child.setParent(surface)
        self.original.set_muted(True)
        tile.video = surface
        tile._video_mask_key = tile._cover_key = None
        self.control.host.players[tile] = self.player
        tile._layout_areas()
        tile.video_danmaku.surface_control.sync_composition()
        tile.raise_overlays()
        _retire(self.original, old)
