"""Ownership of a wall player's temporary, timestamped subtitle playback source."""
import math
from urllib.parse import urlsplit


_METRICS = frozenset(('speech_pts', 'first_zh_error_ms', 'final_zh_error_ms',
                      'source_error_ms', 'segment_id', 'shown', 'total', 'delay_seconds'))


def _number(value):
    return type(value) in (float, int) and math.isfinite(value)


def begin(context, tile, source, url):
    parts = urlsplit(url)
    if (parts.scheme != 'http' or parts.hostname != '127.0.0.1' or not parts.port
            or parts.username is not None or parts.password is not None):
        raise ValueError('Caption playback requires a loopback HTTP source')
    host = context.window
    player = host.players.get(tile)
    if (not context._active or host._closing or tile not in host.wall.tiles
            or player is None or player._released or not player._play_request
            or str(tile.room.get('room_id') or '') != str(source.room_id)
            or tile.stream_url != source.url or player._play_request[0] != source.url
            or tile.stream_profile != source.channel or tile.stream_headers != source.headers):
        raise RuntimeError('Caption playback source has changed')
    if player.caption_playback is not None:
        raise RuntimeError('Caption playback is already active')

    lease = CaptionPlayback(context, tile, player, url)
    # A retained plugin reader can back both ASR and the ordinary player.
    # Its loopback server must survive while its wall consumer changes.
    relay = player._hls_proxy
    if relay is not None and relay.url == source.url:
        lease.retained = relay
        player._hls_proxy = None
    context._caption_playbacks.add(lease)
    try:
        player._play_media(url, 'caption-delay', {}, player._play_request[3], caption_playback=lease)
        if not lease.active:
            raise RuntimeError('Caption playback was replaced while starting')
        if tile.paused:
            player.set_paused(True)
        lease.observe()
    except Exception:
        if lease.active:
            lease.close()
        elif lease in context._caption_playbacks:
            lease.detach()
        raise
    return lease


class CaptionPlayback:
    def __init__(self, context, tile, player, url):
        self.context = context
        self.tile = tile
        self.player = player
        self.url = url
        self.room_id = tile.room['room_id']
        self.retained = None
        self.metrics = {}
        self._values = {}
        self._observed = []

    @property
    def active(self):
        return (self.player.caption_playback is self and not self.player._released
                and self.context.window.players.get(self.tile) is self.player
                and self.tile.room.get('room_id') == self.room_id)

    def observe(self):
        # mpv's event thread publishes the last value. The GUI subtitle timer
        # reads memory only, including while a slow stream is opening.
        core = self.player.player
        for name in ('path', 'audio-pts', 'demuxer-start-time', 'paused-for-cache', 'eof-reached'):
            core.observe_property(name, self._changed)
            self._observed.append((core, name))

    def _changed(self, name, value):
        self._values[name] = value

    def position(self):
        if not self.active or self.player.paused or self.player.state != 'playing':
            return None
        values = self._values.copy()
        if (values.get('path') != self.url or values.get('paused-for-cache', True)
                or values.get('eof-reached', True)):
            return None
        pts, start = values.get('audio-pts'), values.get('demuxer-start-time')
        return pts + start if _number(pts) and _number(start) else None

    def update_metrics(self, values):
        if self.active:
            self.metrics.update({key: value for key, value in values.items()
                                 if key in _METRICS and _number(value)})

    def detach(self, next_url=None):
        self.context._caption_playbacks.discard(self)
        for core, name in self._observed:
            try:
                core.unobserve_property(name, self._changed)
            except (RuntimeError, ValueError):
                pass  # The native core may already have been retired.
        self._observed.clear()
        if self.retained is not None and self.retained.url != next_url:
            self.retained.stop()
        self.retained = None

    def close(self):
        if not self.active:
            return
        host, player = self.context.window, self.player
        if host._closing:
            player.stop()
            return
        url, profile, headers, options = player._play_request
        if self.retained is not None:
            # The prepared reader and the live connection have already been
            # consumed. Ask the wall's normal resolver for a fresh source.
            player.stop()
            if self.tile not in host._resolvers and host.players.get(self.tile) is player:
                host.start_tile(self.tile)
            return
        player._play_media(url, profile, headers, options)
        if host.players.get(self.tile) is player and self.tile.paused:
            player.set_paused(True)
