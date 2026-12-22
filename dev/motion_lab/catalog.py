"""Scene identifiers match the offline gallery. Presets contain only numeric controls."""
import json
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QSaveFile, QIODevice
from ddm import motion, motion_profile as profile

GROUPS = {
    '窗口与页面': 'genie 设置神灯 theme 主题波纹 page 设置切页 tabs 标签切换 dialog 对话框上移 menu 菜单入场 rail 设置侧栏 tools 绘制工具抽屉',
    '交互反馈': 'switch 开关回弹 segment 滑动分段 rows 关注卡片重排 swap 画面换位试样 follow 关注图标 refresh 插件刷新 palette 色板选中环 stepper 步进器悬停 plus 添加按钮旋转 press 播放控件按压 picker 弹幕来源展开 bar 全屏控制栏 reload 画面刷新 cache 缓存清理进度',
    '消息与提醒': 'drawer 醒目留言抽屉 alert 开播水滴 sc 醒目留言 dismiss 消息移除 paper 纸张收起 notice 更新通知',
    '面板开合': 'layout 布局预设 functions 功能中心 notifications 消息中心 monitor 主播监控 add 添加关注 remove 移除画面 replace 格内替换 pip 画中画 replay 直播回放',
}
NAMES = {}
for _items in GROUPS.values():
    _parts = _items.split()
    NAMES.update(zip(_parts[::2], _parts[1::2]))

LABELS = {
    'ms':'时长', 'close':'收起时长', 'bend':'弯曲强度', 'lag':'边缘延迟',
    'width':'起始宽度', 'height':'起始高度', 'distance':'位移', 'response':'响应时间',
    'damping':'阻尼比', 'scale':'按下缩放', 'interval':'每步间隔', 'arc':'圆弧角度',
    'drop':'下落', 'pop':'弹出', 'hold':'停留', 'fade':'淡出',
}
UNITS = dict(bend='%', lag='%', width='%', height='%', distance=' px', damping='%', scale='%', arc='°')
CURVE_NAMES = ['实装曲线', '线性', '减速 · 三次', '缓入缓出 · 三次', '减速 · 二次', '缓入缓出 · 正弦']
CUBIC = {'page', 'tabs', 'dialog', 'menu', 'rows', 'bar', 'drawer', 'notice'}


def duration(scene, values, reverse=False):
    if scene == 'alert':
        return sum(values.values())
    if scene == 'refresh':
        return 12 * values['interval']
    if 'response' in values:
        return values['response'] * 2
    if reverse and 'close' in values:
        return values['close']
    return values['ms']


def progress(scene, values, elapsed, reverse):
    length = duration(scene, values, reverse)
    t = min(1., max(0., elapsed / length))
    if reverse and scene != 'notice':
        t = 1. - t
    if 'response' in values:
        if t == 0. or t == 1.:
            return t
        state = (0., 0.)
        left = t*length / 1000
        params = profile.spring(scene, values)
        while left > 0:
            step = min(left, .016)
            state = motion.spring_step(*state, 1., step, **params)
            left -= step
        result = state[0]
    elif 'curve' in values:
        native = QEasingCurve.OutCubic if scene in CUBIC else motion.THEME_WAVE_EASING
        if scene == 'switch':
            native = motion.SWITCH_TRANSITION_EASING
        result = QEasingCurve(profile.CURVES[values['curve']] or native).valueForProgress(t)
    else:
        result = t
    return 1. - result if reverse and scene == 'notice' else result


def read_presets(path):
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('无法读取预设')
    for scene, group in data.items():
        if not isinstance(group, dict):
            raise ValueError('无效预设')
        for name, values in group.items():
            if not name:
                raise ValueError('缺少名称')
            profile.validate({scene: values})
    return data


def write_json(path: Path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    content = json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8')
    target = QSaveFile(str(path))
    if not target.open(QIODevice.WriteOnly) or target.write(content) != len(content) or not target.commit():
        raise OSError(target.errorString())


class Library:
    def __init__(self, directory=profile.DIRECTORY):
        self.presets = directory / 'presets.json'
        self.active = directory / 'development.json'

    def applied(self):
        if not self.active.exists():
            return {}
        return profile.validate(json.loads(self.active.read_text(encoding='utf-8')), development=True)

    def names(self, scene):
        return list(read_presets(self.presets).get(scene, {}))

    def load(self, scene, name):
        values = read_presets(self.presets)[scene][name]
        return {**profile.DEFAULTS[scene], **values}

    def save(self, scene, name, values):
        name = name.strip()
        if not name or len(name) > 40:
            raise ValueError('名称需为 1–40 个字符')
        data = read_presets(self.presets)
        data.setdefault(scene, {})[name] = profile.validate({scene: values})[scene]
        write_json(self.presets, data)

    def apply(self, scene, values):
        profile.validate({scene: values}, development=True)
        current = self.applied()
        if values == profile.DEFAULTS[scene]:
            current.pop(scene, None)
        else:
            current[scene] = dict(values)
        write_json(self.active, current)
