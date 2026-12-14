"""Shared shortcut action keys, labels and defaults for the shell and settings."""
import sys


SHORTCUT_ACTIONS = [
    ("focus", "全屏查看鼠标所在的格子", "F"),
    ("restore", "退出全屏", "Esc"),
    ("close_tile", "关闭直播、移除弹幕格或关闭浮窗当前标签", "Del"),
    ("danmaku_input", "显示播放栏／聚焦鼠标所在格子的弹幕输入框", "Return"),
    ("toggle_folders", "展开／折叠全部关注文件夹", "Ctrl+Shift+F"),
    ("mute", "静音鼠标所在那一路（再按一次取消）", "M"),
    ("audio_cycle", "轮换声道与静音", "E"),
    ("record", "开始／停止鼠标所在格子的录制", "R"),
    ("screenshot", "将鼠标所在格子的直播画面保存为 PNG", "Q"),
    ("video_danmaku", "切换鼠标所在格子的画面弹幕", "B"),
    ("solo", "只保留鼠标所在那一路的声音", "Alt+M"),
    ("volume_up", "按住设定的修饰键向上滚动以提高音量", "Shift+WheelUp"),
    ("volume_down", "按住设定的修饰键向下滚动以降低音量", "Shift+WheelDown"),
    ("fullscreen_volume_up", "主窗口全屏时提高当前画面音量", "Up"),
    ("fullscreen_volume_down", "主窗口全屏时降低当前画面音量", "Down"),
    ("pip_volume_up", "提高当前画面的音量", "Up"),
    ("pip_volume_down", "降低当前画面的音量", "Down"),
    ("pip_mute", "切换鼠标所在画面的静音状态", "M"),
    ("pip_solo", "只播放鼠标所在画面的声音", "Alt+M"),
    ("pip_exit", "退出画中画并返回监控室", "Esc"),
    ("layout_grow", "等比放大鼠标所在的自定义布局直播格", "Ctrl+WheelUp"),
    ("layout_shrink", "等比缩小鼠标所在的自定义布局直播格", "Ctrl+WheelDown"),
    ("layout_portrait_tall", "增加鼠标所在竖屏直播格或弹幕格的高度，宽度不变。自由绘制中也支持横屏直播格。", "Alt+WheelUp"),
    ("layout_portrait_short", "减少鼠标所在竖屏直播格或弹幕格的高度，宽度不变。自由绘制中也支持横屏直播格。", "Alt+WheelDown"),
    ("drawing_delete", "移除画板上选中的格子", "Del"),
    ("drawing_delete_alt", "移除选中格子的第二个按键", "Backspace"),
    ("drawing_copy", "复制画板上选中的格子", "Ctrl+C"),
    ("drawing_paste", "粘贴已复制的格子到画板", "Ctrl+V"),
    ("drawing_group", "将选中的格子组合在一起", "Ctrl+G"),
    ("drawing_ungroup", "取消选中格子的组合", "Ctrl+Shift+G"),
    ("drawing_cancel", "取消当前绘制操作或清除选区", "Esc"),
]

DEFAULT_SHORTCUTS = {key: default for key, _description, default in SHORTCUT_ACTIONS}
DRAWING_SHORTCUTS = tuple(key for key in DEFAULT_SHORTCUTS if key.startswith('drawing_'))
VOLUME_WHEEL_SHORTCUTS = ('volume_up', 'volume_down')
LAYOUT_RESIZE_SHORTCUTS = ('layout_grow', 'layout_shrink')
LAYOUT_HEIGHT_SHORTCUTS = ('layout_portrait_tall', 'layout_portrait_short')
LAYOUT_WHEEL_SHORTCUTS = LAYOUT_RESIZE_SHORTCUTS + LAYOUT_HEIGHT_SHORTCUTS
WHEEL_SHORTCUTS = VOLUME_WHEEL_SHORTCUTS + LAYOUT_WHEEL_SHORTCUTS
FULLSCREEN_VOLUME_SHORTCUTS = ('fullscreen_volume_up', 'fullscreen_volume_down')
DEFAULT_WHEEL_VOLUME_STEP = 10
DEFAULT_HOVER_WHEEL_VOLUME_STEP = 3


def matches_wheel(shortcut, pressed, delta):
    if not pressed or not delta or not isinstance(shortcut, str):
        return False
    parts = [part for part in shortcut.split('+') if part]
    if not parts or parts[-1] != ('WheelUp' if delta > 0 else 'WheelDown'):
        return False
    from PySide6.QtCore import Qt

    modifiers = Qt.NoModifier
    keys = {'Shift': Qt.ShiftModifier, 'Ctrl': Qt.ControlModifier,
            'Alt': Qt.AltModifier, 'Meta': Qt.MetaModifier}
    for part in parts[:-1]:
        if part not in keys:
            return False
        modifiers |= keys[part]
    return pressed == modifiers


def wheel_action_step(shortcuts, actions, pressed, delta):
    for step, action in zip((1, -1), actions):
        if matches_wheel(shortcuts.get(action, DEFAULT_SHORTCUTS[action]), pressed, delta):
            return step
    return 0


def layout_wheel_delta(event):
    angle = event.angleDelta()
    delta = angle.y() or event.pixelDelta().y()
    if not delta and sys.platform == 'win32':
        from PySide6.QtCore import Qt

        # Qt on Windows reports Alt + vertical wheel on the horizontal axis.
        if event.modifiers() & Qt.AltModifier:
            return angle.x()
    return delta


def wheel_volume_step(value, default=DEFAULT_WHEEL_VOLUME_STEP):
    return value if type(value) is int and 1 <= value <= 100 else default


def volume_wheel_delta(event, settings=None, shortcuts=None):
    angle = event.angleDelta().y()
    delta = angle or event.pixelDelta().y()
    if not delta:
        return 0
    settings = settings or {}
    modifiers = event.modifiers()
    if modifiers:
        action = 'volume_up' if delta > 0 else 'volume_down'
        binding = (shortcuts or {}).get(action, DEFAULT_SHORTCUTS[action])
        if not matches_wheel(binding, modifiers, delta):
            return 0
        step = wheel_volume_step(settings.get('wheel_volume_step'))
    else:
        step = wheel_volume_step(settings.get('hover_wheel_volume_step'), DEFAULT_HOVER_WHEEL_VOLUME_STEP)
    return (step if delta > 0 else -step) * max(1, abs(angle) // 120)


def configured_shortcuts(saved, *, migrate_screenshot=False):
    """Load defaults and migrate bindings saved by earlier versions."""
    bindings = {**DEFAULT_SHORTCUTS, **saved}
    if migrate_screenshot and saved.get('screenshot') == 'Ctrl+Shift+S':
        bindings['screenshot'] = DEFAULT_SHORTCUTS['screenshot']
    for key, previous in (('fullscreen_volume_up', 'pip_volume_up'),
                          ('fullscreen_volume_down', 'pip_volume_down'),
                          ('pip_mute', 'mute'), ('pip_solo', 'solo')):
        if key not in saved and previous in saved:
            bindings[key] = saved[previous]
    return bindings
