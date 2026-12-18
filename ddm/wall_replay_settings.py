"""Duration limits shared by the room picker and rolling cache."""

DEFAULT_MINUTES = 3
MAX_MINUTES = 60


def cache_minutes(value):
    return max(1, min(MAX_MINUTES, value)) if type(value) is int else DEFAULT_MINUTES


def use_memory(settings):
    return settings.get('recording_replay_storage') != 'disk'


def memory_budget_mb(settings):
    value = settings.get('recording_replay_memory_mb')
    return max(128, min(8192, value)) if type(value) is int else 700
