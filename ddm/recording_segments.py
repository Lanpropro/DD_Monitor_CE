"""Ordinary recording output boundaries. Cache parts keep their own FFmpeg cadence."""
from pathlib import Path


TITLE_STABLE_SECONDS = 10


class OutputSize:
    """Keep only the active segment cursor. Sealed parts no longer change size."""

    def __init__(self, session):
        self.pattern = session.active_pattern
        # Promotion may have pruned the beginning of the current sequence.
        active = session.active_parts()
        self.sealed = sum(path.stat().st_size for path in session.parts + active[:-1])
        self.index = int(active[-1].stem.rsplit('_', 1)[-1]) if active else 0

    def _part(self, index) -> Path:
        prefix, suffix = self.pattern.name.rsplit('%05d', 1)
        return self.pattern.with_name(f'{prefix}{index:05d}{suffix}')

    def current(self):
        while self._part(self.index + 1).is_file():
            self.sealed += self._part(self.index).stat().st_size
            self.index += 1
        path = self._part(self.index)
        return self.sealed + (path.stat().st_size if path.is_file() else 0)


def size_limit_reached(session):
    limit = session.settings.get('recording_segment_size_mb', 0)
    if type(limit) is not int or limit <= 0 or not session.active_pattern:
        return False
    try:
        if session.output_size is None or session.output_size.pattern != session.active_pattern:
            session.output_size = OutputSize(session)
        return session.output_size.current() >= limit * 1024 * 1024
    except (OSError, ValueError):
        # A disappearing part must not interrupt recording or disable time rotation.
        session.output_size = None
        return False


def title_changed(session, now, enabled):
    source = session.tile.room
    if str(source.get('room_id')) != session.room_id:
        return False
    title = str(source.get('title') or '').strip()
    previous = str(session.room.get('title') or '').strip()
    if not enabled or not previous or not title or title == previous:
        if title:
            session.room['title'] = title
        session.next_title = ''
        return False
    if title != session.next_title:
        session.next_title = title
        session.title_changed_at = now
    return now - session.title_changed_at >= TITLE_STABLE_SECONDS


def next_output(session):
    if session.next_title:
        session.room['title'] = session.next_title
    session.next_title = ''
    session.output_sequence += 1
    session.output_timestamp = 0.0
    session.output_size = None
