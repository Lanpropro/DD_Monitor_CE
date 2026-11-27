"""Time windows and title filters for automatic recording plans."""
from datetime import datetime, timedelta
import re


WEEKDAYS = ('周一', '周二', '周三', '周四', '周五', '周六', '周日')
DAY_MINUTES = 1440
ALL_WEEK = datetime.min, datetime.max


def normalize_title_keywords(value):
    if isinstance(value, str):
        value = re.split(r'[,，、;；\n]', value)
    if not isinstance(value, (tuple, list)):
        return ()
    return tuple(sorted({word.strip().casefold() for word in value if isinstance(word, str) and word.strip()}))


def matches_recording_title(title, keywords):
    folded_title = title.casefold() if isinstance(title, str) else ''
    return not keywords or any(word in folded_title for word in keywords)


def normalize_schedule(rows):
    if not isinstance(rows, (list, tuple)):
        return ()
    return tuple(sorted({tuple(row) for row in rows
                         if isinstance(row, (list, tuple)) and len(row) == 3
                         and all(type(value) is int for value in row)
                         and 0 <= row[0] < 7 and 0 <= row[1] < DAY_MINUTES
                         and 0 <= row[2] < DAY_MINUTES and row[1] != row[2]}))


def window_at_or_after(schedule, now):
    """Return the current or next merged interval, with an exclusive end."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    monday = midnight - timedelta(days=midnight.weekday())
    windows = []
    for week in (-1, 0, 1, 2):
        for day, start, end in schedule:
            anchor = monday + timedelta(days=7 * week + day)
            opening = anchor + timedelta(minutes=start)
            closing = anchor + timedelta(minutes=end + (DAY_MINUTES if end < start else 0))
            if windows and opening <= windows[-1][1]:
                windows[-1] = windows[-1][0], max(windows[-1][1], closing)
            else:
                windows.append((opening, closing))
    window = next((window for window in windows if now < window[1]), None)
    if window and window[1] - window[0] >= timedelta(days=7):
        return ALL_WEEK
    return window


def plan_hint(schedule, *, now=None, keywords=()):
    if not schedule and keywords:
        return '按标题匹配'
    window = window_at_or_after(schedule, now := now or datetime.now())
    if window is None:
        return '未设置录制条件'
    suffix = ' · 标题匹配' if keywords else ''
    if window[1] == datetime.max:
        return '每周全天' + suffix
    if window[0] <= now:
        return f'当前时段至 {WEEKDAYS[window[1].weekday()]} {window[1]:%H:%M}' + suffix
    return f'下次计划 {WEEKDAYS[window[0].weekday()]} {window[0]:%H:%M}' + suffix
