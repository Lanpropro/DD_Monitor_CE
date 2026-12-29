"""Translate bounded host caches into plugin-visible wall-clock intervals."""
from copy import copy
from pathlib import Path

from .wall_replay_timeline import ReplayTimeline, completed_clips


def timeline_for(host, tile, previous=None):
    wall = host.wall_replay
    room = str(tile.room['room_id'])
    source = wall.sources.get(room)
    cache = wall.memory.caches.get(room)
    if source:
        seconds = source.minutes * 60
        session = None if wall._ram else wall.recorder.sessions.get(source)
        owner = cache.capture if wall._ram and cache else session
        return wall._timeline(room, previous), seconds, session, id(owner)
    if cache and wall.memory.has_instant(tile):
        seconds = wall.instant_minutes(room) * 60
        return ReplayTimeline.from_memory(cache.capture, previous, seconds), seconds, None, id(cache.capture)
    session = host.recorder.sessions.get(tile)
    if (session and session.supports_replay and not session.replay_disabled and host._replay_enabled()
            and session.room_id == room and not session.stopping):
        seconds = wall.instant_minutes(room) * 60
        count = seconds // session.segment_seconds + 2
        clips = completed_clips(session.review_parts()[-count:])
        timeline = previous if previous and previous.clips == clips else ReplayTimeline(clips, previous)
        return timeline, seconds, session, id(session)
    return ReplayTimeline(()), 0, None, None


def ranges(timeline, seconds):
    result = []
    for offset, clip in zip(timeline.offsets, timeline.clips):
        start = clip.captured_until - clip.duration + max(0, timeline.end - seconds - offset)
        end = clip.captured_until
        if end <= start:
            continue
        if result and start <= result[-1][1] + 1e-6:
            result[-1] = result[-1][0], max(result[-1][1], end)
        else:
            result.append((start, end))
    return tuple(result)


def locate(timeline, stamp):
    for offset, clip in zip(timeline.offsets, timeline.clips):
        start = clip.captured_until - clip.duration
        if start <= stamp < clip.captured_until:
            return offset + stamp - start
    raise ValueError('Time outside replay cache or in a gap')


def paused(view):
    return not view._resume_after_seek if view._pending_seek is not None else view.player.paused


def replay(host, tile, action, *, at=None, offset=None, end=None, cache_id=None):
    room = str(tile.room['room_id'])
    wall = host.wall_replay
    view = wall._reviews.get(room)
    if view and view.tile is not tile:
        raise RuntimeError('Replay tile changed')
    timeline, seconds, session, owner = timeline_for(host, tile, view.snapshot if view else None)
    if cache_id is not None and cache_id != owner:
        raise RuntimeError('Replay cache changed')
    if action == 'live':
        wall._close_review(room)
        return True
    spans = ranges(timeline, seconds)
    if action == 'status':
        reason = '' if spans else ('buffering' if seconds else 'no_cache')
        if not spans and room in getattr(wall.memory, 'failed', {}):
            reason = 'capture_failed'
        if not spans and session and not getattr(session, 'replay_indexes', ()) and room not in wall.sources:
            reason = 'unindexed'
        return dict(available=bool(spans), reason=reason, ranges=spans, cache_id=owner,
                    gaps=tuple((a[1], b[0]) for a, b in zip(spans, spans[1:])),
                    state=('live' if not view or not view.in_history else
                           'paused' if paused(view) else 'playing'))
    if not spans:
        raise RuntimeError('No completed replay segments')
    if action in ('pause', 'resume'):
        if not view or not view.in_history:
            raise RuntimeError('Not reviewing')
        if paused(view) != (action == 'pause'):
            view.toggle_pause()
        return True
    if (offset is None) == (at is None):
        raise ValueError('Specify either at or offset')
    stamp = at if at is not None else spans[-1][1] + offset
    if not any(left <= stamp < right for left, right in spans):
        raise ValueError('Time outside replay cache or in a gap')
    if action == 'export':
        if end is None or not any(left <= stamp < end <= right for left, right in spans):
            raise ValueError('Expected a continuous interval')
        indexes = [i for i, clip in enumerate(timeline.clips)
                   if clip.captured_until > stamp and clip.captured_until - clip.duration < end]
        if timeline.capture:
            return wall.memory.save(tile, numbers=tuple(timeline.parts[i][0] for i in indexes))
        if not host.recorder.directory_setting:
            raise RuntimeError('Recording directory unavailable')
        recorder = wall.recorder if room in wall.sources else host.recorder
        output = copy(session)
        output.folder = Path(host.recorder.directory_setting)
        return recorder._export(output, [timeline.clips[i].path for i in indexes], full=False)
    if action != 'seek':
        raise ValueError('Unknown replay action')
    if not tile.isVisible() or tile.property('pictureInPicture'):
        raise RuntimeError('Replay tile not visible')
    if not view:
        if room in wall.sources:
            wall.toggle_review(tile)
        else:
            wall.open_review(tile, timeline, (), seconds, host.recorder if session else None, owner)
            wall._timer.start()
        view = wall._reviews.get(room)
        if not view:
            return False
    elif timeline is not view.snapshot:
        source = wall.sources.get(room)
        view.update_timeline(timeline, source.comments if source else ())
    view._seek(locate(view.snapshot, stamp))
    return view.in_history
