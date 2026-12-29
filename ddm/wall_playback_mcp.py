"""Single-slot host operations. Read cached state only, never forward plugin or player text."""
import math
import re

from .free_layout_zoom import is_wall_covered
from .media_sources import MediaSource


def _tile(host, slot):
    if type(slot) is not int or not 1 <= slot <= len(host.wall.tiles):
        raise ValueError('invalid-slot')
    tile = host.wall.tiles[slot - 1]
    if not tile.room.get('room_id'):
        raise ValueError('slot-unavailable')
    return tile


def _recording(host, tile):
    return tile in host.recorder.sessions or tile in host._pending_capture or tile in host._capture_quality


def _youtube_status(host, rid):
    result = dict(mode='unknown', stage='unknown')
    provider = host.plugins.platforms.get('youtube')
    try:
        status = getattr(provider, 'playback_status', None)
        values = status(rid) if callable(status) else None
    except Exception:
        return result
    if type(values) is dict:
        for name, allowed in (('mode', ('account', 'anonymous')),
                              ('stage', ('resolving', 'ready', 'failed', 'verification_required'))):
            value = values.get(name)
            if type(value) is str and value in allowed:
                result[name] = value
    return result


def _failure(player, recovery, tile):
    reason = getattr(player, 'source_failure', '')
    if type(reason) is str and (reason in ('LIVE_EOF', 'STALL', 'TIMEOUT') or re.fullmatch('HTTP_[45][0-9]{2}', reason)):
        return reason
    if reason or getattr(player, '_source_read_error', False):
        return 'source-error'
    if getattr(player, '_decoder_error', False):
        return 'decoder-error'
    if tile in recovery.failure_details or getattr(player, 'state', '') in ('error', 'frozen'):
        return 'playback-error'
    return 'none'


def playback_status(host, slot):
    tile = _tile(host, slot)
    room = tile.room
    player = host.players.get(tile)
    state = getattr(player, 'state', 'idle')
    if type(state) is not str or state not in ('idle', 'connecting', 'buffering', 'playing', 'frozen', 'error'):
        state = 'unknown'
    relay = getattr(player, '_hls_proxy', None)
    active = getattr(player, '_media', None) is not None and not getattr(player, '_released', False)
    route = ('media-source' if isinstance(relay, MediaSource) else 'relay' if relay is not None
             else 'direct' if active else 'none')
    # TilePlayer samples time-pos on its own watchdog. Never block the GUI on an mpv getter.
    position = getattr(player, '_last_time', None)
    if not active or type(position) not in (int, float) or not math.isfinite(position) or position < 0:
        position = None
    recovery = host.playback_recovery
    result = dict(slot=slot, live_known=bool(room.get('live_known', 'live' in room)),
                  live=bool(room.get('live')), recording=_recording(host, tile),
                  resolving=tile in host._resolvers, has_stream=bool(tile.stream_url),
                  has_player=player is not None, state=state, paused=bool(tile.paused or getattr(player, 'paused', False)),
                  retry_pending=tile in recovery.retry_timers, failure=_failure(player, recovery, tile),
                  mpv=dict(active=active, route=route, position_seconds=position))
    rid = str(room['room_id'])
    if rid.startswith('youtube:'):
        result['youtube'] = _youtube_status(host, rid)
    return result


def reconnect(host, slot):
    tile = _tile(host, slot)
    if _recording(host, tile):
        raise ValueError('slot-recording')
    if (host.picture_in_picture.active or not tile.isVisible() or is_wall_covered(tile)
            or tile not in host.wall.video_slots() or host._match_sync_holds(tile)
            or getattr(host._tray, 'playback_suspended', False)):
        raise ValueError('slot-unavailable')
    rid = str(tile.room['room_id'])
    # on_reload can fall back to a room lookup if its Qt sender is missing.
    if sum(str(other.room.get('room_id')) == rid for other in host.wall.tiles) != 1:
        raise ValueError('ambiguous-slot')
    if not tile.room.get('live'):
        if tile.room.get('live_known', True):
            raise ValueError('slot-offline')
        if rid.isdigit():  # Bilibili's ordinary reload would trigger a wall-wide status query.
            raise ValueError('slot-status-unknown')
    kind = rid.partition(':')[0]
    if ':' in rid and kind not in host.plugins.platforms:
        raise ValueError('slot-unavailable')
    previous = host._resolvers.get(tile)
    if rid.startswith('youtube:'):
        try:
            invalidate = getattr(host.plugins.platforms[kind], 'invalidate_playback_cache', None)
            if callable(invalidate):
                invalidate(rid)
        except Exception:
            raise ValueError('cache-unavailable') from None
    tile.reloadRequested.emit(tile.room)
    resolver = host._resolvers.get(tile)
    if resolver is None or resolver is previous:
        raise ValueError('reconnect-not-started')
    return dict(slot=slot, accepted=True)
