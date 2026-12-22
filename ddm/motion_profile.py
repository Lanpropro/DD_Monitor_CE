"""Native motion settings. Only the source launcher opts into local overrides."""
import json
import os
from pathlib import Path
import sys

from PySide6.QtCore import QEasingCurve


# Durations in ms, ratios in percent. The swap spring belongs to the gallery only.
DEFAULTS = {
    'genie': dict(ms=220, close=208, lag=20, bend=32),
    'theme': dict(ms=360), 'page': dict(ms=150, distance=8),
    'tabs': dict(ms=160, distance=16), 'dialog': dict(ms=160, distance=20),
    'menu': dict(ms=160, distance=8), 'rail': dict(ms=200), 'tools': dict(ms=250),
    'switch': dict(ms=250), 'segment': dict(response=500, damping=84),
    'rows': dict(ms=150), 'swap': dict(response=500, damping=92),
    'follow': dict(ms=280), 'refresh': dict(interval=50),
    'palette': dict(ms=150), 'stepper': dict(ms=160), 'plus': dict(ms=160),
    'press': dict(ms=120, scale=97), 'picker': dict(ms=180), 'bar': dict(ms=180),
    'reload': dict(ms=1000), 'cache': dict(ms=850, arc=260),
    'drawer': dict(ms=200), 'alert': dict(drop=460, pop=340, hold=2000, fade=320),
    'sc': dict(ms=180), 'dismiss': dict(ms=180), 'paper': dict(ms=240),
    'notice': dict(ms=240, close=180, distance=24),
}
PANELS = {
    'layout': (200, 160, 48, 34), 'functions': (160, 120, 100, 100),
    'notifications': (180, 140, 88, 88), 'monitor': (180, 140, 88, 88),
    'add': (160, 120, 96, 96), 'remove': (160, 120, 89, 89),
    'replace': (140, 100, 100, 100), 'pip': (180, 140, 78, 78),
    'replay': (180, 140, 78, 78),
}
for _key, (_ms, _close, _width, _height) in PANELS.items():
    DEFAULTS[_key] = dict(ms=_ms, close=_close, width=_width, height=_height)

CURVES = (None, QEasingCurve.Linear, QEasingCurve.OutCubic, QEasingCurve.InOutCubic,
          QEasingCurve.OutQuad, QEasingCurve.InOutSine)
for _key in ('theme', 'page', 'tabs', 'dialog', 'menu', 'rail', 'tools', 'switch',
             'rows', 'palette', 'stepper', 'plus', 'press', 'picker', 'bar', 'drawer',
             'sc', 'dismiss', 'paper', 'notice'):
    DEFAULTS[_key]['curve'] = 0

LIMITS = {
    'ms': (40, 1600), 'close': (40, 1600), 'distance': (0, 60),
    'lag': (0, 75), 'bend': (0, 100), 'interval': (16, 200),
    'scale': (60, 100), 'arc': (30, 350), 'width': (10, 100), 'height': (10, 100),
    'response': (150, 1000), 'damping': (30, 140), 'curve': (0, len(CURVES)-1),
    'drop': (40, 1600), 'pop': (40, 1600), 'hold': (0, 5000), 'fade': (40, 1600),
}
DIRECTORY = Path(__file__).resolve().parents[1] / 'work' / 'motion-lab'
ACTIVE = DIRECTORY / 'development.json'


def validate(data, *, development=False):
    if not isinstance(data, dict):
        raise ValueError('预设格式错误')
    for scene, values in data.items():
        if scene not in DEFAULTS or not isinstance(values, dict) or (development and scene == 'swap'):
            raise ValueError('该场景不能应用')
        for key, value in values.items():
            if key not in DEFAULTS[scene] or type(value) is not int:
                raise ValueError('不支持的参数')
            low, high = LIMITS[key]
            if not low <= value <= high:
                raise ValueError('参数超出范围')
    return data


def load_active():
    try:
        return validate(json.loads(ACTIVE.read_text(encoding='utf-8')), development=True)
    except (OSError, ValueError, RecursionError):
        return {}


def _development():
    if (os.getenv('DDM_DEV_MOTION') == '1' and not getattr(sys, 'frozen', False)
            and '__compiled__' not in globals()):
        return load_active()
    return {}


_active = _development()


def value(scene, key='ms'):
    return _active.get(scene, {}).get(key, DEFAULTS[scene][key])


def curve(scene, original):
    return CURVES[value(scene, 'curve')] or original


def spring(scene, values=None):
    values = values or {**DEFAULTS[scene], **_active.get(scene, {})}
    return dict(response=values['response']/1000, damping_ratio=values['damping']/100)
