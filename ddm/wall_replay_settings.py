"""Replay speed presets and rolling cache limits."""

import re

DEFAULT_SPEEDS = '1, 1.25, 1.5, 1.75, 2'


def replay_speeds(text):
    """Reject a partial edit as a whole. Normal speed is always available."""
    if not isinstance(text, str) or len(text) > 120:
        return ()
    rates = {1.0}
    for part in re.split(r'[,，\s]+', text.strip()):
        if not re.fullmatch(r'[0-4](?:\.[0-9]{1,2})?', part):
            return ()
        rate = float(part)
        if not .25 <= rate <= 4:
            return ()
        rates.add(rate)
    return tuple(sorted(rates)) if 2 <= len(rates) <= 10 else ()


DEFAULT_MINUTES = 3
MAX_MINUTES = 60


def cache_minutes(value):
    return max(1, min(MAX_MINUTES, value)) if type(value) is int else DEFAULT_MINUTES


def use_memory(settings):
    return settings.get('recording_replay_storage') != 'disk'


def memory_budget_mb(settings):
    value = settings.get('recording_replay_memory_mb')
    return max(128, min(8192, value)) if type(value) is int else 700
