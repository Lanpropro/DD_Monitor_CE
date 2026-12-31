"""设计令牌与全局样式。

配色与尺度参考 BewlyCat（暗色体系）：基色 #2a2d32 派生背景/卡片/浮层，
主题色取 B 站蓝，强调色取 B 站粉。

玻璃表面使用半透明叠加与细描边；设置卡片和通知仅对静态背景图缓存模糊，
不对文字、控件或实时画面施加模糊效果。
"""


import os
import re
import sys
from functools import lru_cache
from weakref import WeakKeyDictionary

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QPalette
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QDialogButtonBox,
                               QLineEdit, QMenu, QPushButton, QSlider, QToolButton, QWidget)


def qcolor(value, fallback: str = "#000000") -> QColor:
    """把主题里的颜色变成 QColor。

    主题常量有两种写法：`#rrggbb` 和 CSS 的 `rgba(r, g, b, a)`。注意
    **`QColor("rgba(...)")` 解析不了**，它不抛错、直接给出无效色（画出来是黑的）——
    以前 `QColor(theme.TEXT3)` 这类调用就踩了这个坑（布局缩略图里的占位格子、
    描边全是黑的）。要画主题色一律走这里。
    """
    text = str(value or "").strip()
    if text.lower().startswith("rgba(") and text.endswith(")"):
        parts = [item.strip() for item in text[5:-1].split(",")]
        if len(parts) == 4:
            try:
                red, green, blue = (int(round(float(item))) for item in parts[:3])
                alpha = int(round(float(parts[3]) * 255))
            except ValueError:
                return QColor(fallback)
            clamp = lambda item: max(0, min(255, item))       # noqa: E731
            return QColor(clamp(red), clamp(green), clamp(blue), clamp(alpha))
    colour = QColor(text)
    return colour if colour.isValid() else QColor(fallback)


ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


def _clamp(value: float) -> int:
    return max(0, min(255, round(value)))


def _rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


def mix(color_a: str, color_b: str, ratio: float) -> str:
    """按比例把 color_a 向 color_b 混合，ratio=0 返回 color_a。"""
    a = _rgb(color_a)
    b = _rgb(color_b)
    return "#%02x%02x%02x" % tuple(_clamp(x + (y - x) * ratio) for x, y in zip(a, b))


def asset(name: str) -> str:
    """QSS 里引用图片用的路径（必须用正斜杠，Windows 的反斜杠 Qt 认不出来）。"""
    return os.path.join(ASSETS_DIR, name).replace("\\", "/")


BASE = "#2a2d32"
TILE_FULLSCREEN_STYLE = '''
#Tile[fullscreen="true"],
#Tile[fullscreen="true"]:hover,
#Tile[fullscreen="true"][focused="true"],
#Tile[pictureInPicture="true"],
#Tile[pictureInPicture="true"]:hover,
#Tile[pictureInPicture="true"][focused="true"],
#Tile[pictureInPicture="true"][empty="true"] {
    border: none;
    border-radius: 0px;
}
'''
WALL_TILE_SEAMLESS_STYLE = '''
#WallGrid[seamless="true"] > #Tile { border-radius: 0; }
#WallGrid[seamless="true"] > #Tile[dropActive="false"] { border: none; }
'''
WALL_BAR_SEAMLESS_STYLE = '''
#WallGrid[seamless="true"] #TileBottom {
    border-bottom-left-radius: 0;
    border-bottom-right-radius: 0;
}
'''
WALL_PANE_SEAMLESS_STYLE = '''
#WallGrid[seamless="true"] #TileVideo,
#WallGrid[seamless="true"] > #DanmakuPanel {
    border-radius: 0;
}
#WallGrid[seamless="true"] > #DanmakuPanel #DanmakuHeader {
    border-top-left-radius: 0;
    border-top-right-radius: 0;
}
#WallGrid[seamless="true"] > #DanmakuPanel #DanmakuBody,
#WallGrid[seamless="true"] > #DanmakuPanel #DanmakuBar {
    border-bottom-left-radius: 0;
    border-bottom-right-radius: 0;
}
'''

VIDEO_CONTROL_BACKING = (13, 17, 23, 118)
VIDEO_TITLE_BACKING = (*VIDEO_CONTROL_BACKING[:3], 150)
VIDEO_CONTROL_RADIUS = 9

FULLSCREEN_BAR_STYLE = '''
#TileBottom[overVideo="true"] {
    background: transparent;
    border: none;
    border-radius: 0px;
}
#TileBottom[overVideo="true"] QLabel,
#TileBottom[overVideo="true"] #TileCtrl,
#TileBottom[overVideo="true"] #TileToggle {
    color: #ffffff;
    background: transparent;
    border: none;
}
#TileBottom[overVideo="true"] #TileCtrl:!disabled:hover,
#TileBottom[overVideo="true"] #TileCtrl[hovered="true"]:!disabled,
#TileBottom[overVideo="true"] #TileToggle:!disabled:hover,
#TileBottom[overVideo="true"] #TileToggle[hovered="true"]:!disabled,
#TileBottom[overVideo="true"] #BiliVolumeButton:!disabled:hover,
#TileBottom[overVideo="true"] #BiliVolumeButton[hovered="true"]:!disabled {
    background: palette(highlight);
    color: #04161f;
}
#TileBottom[overVideo="true"] #TileCtrl:!disabled:pressed,
#TileBottom[overVideo="true"] #TileToggle:!disabled:pressed,
#TileBottom[overVideo="true"] #BiliVolumeButton:!disabled:pressed {
    background: palette(link-visited);
    color: #04161f;
}
#TileBottom[overVideo="true"] #TileCtrl[recording="true"] {
    color: #fb7299;
}
#TileBottom[overVideo="true"] #DanmakuComposer {
    background: rgba%s;
    border: none;
    border-radius: %dpx;
}
#TileBottom[overVideo="true"] #DanmakuComposer QLineEdit {
    background: transparent;
    color: #ffffff;
    placeholder-text-color: #e7ebf0;
    border-color: transparent;
    border-radius: %dpx;
}
#TileBottom[overVideo="true"] #DanmakuComposer QLineEdit:focus {
    background: transparent;
    border-color: palette(highlight);
}
#TileBottom[overVideo="true"] #DanmakuComposer QPushButton#TileCtrl,
#TileBottom[overVideo="true"] #DanmakuSendButton {
    background: transparent;
    border-radius: 12px;
    color: #ffffff;
    font-weight: 600;
}
#TileBottom[overVideo="true"] #DanmakuComposer QPushButton#TileCtrl:disabled,
#TileBottom[overVideo="true"] #DanmakuSendButton:disabled {
    color: #cbd2da;
}
#TileBottom[overVideo="true"] #DanmakuComposer QPushButton#TileCtrl:!disabled:hover,
#TileBottom[overVideo="true"] #DanmakuComposer QPushButton#TileCtrl[hovered="true"]:!disabled,
#TileBottom[overVideo="true"] #DanmakuSendButton:!disabled:hover,
#TileBottom[overVideo="true"] #DanmakuSendButton[hovered="true"]:!disabled {
    background: rgba(231, 235, 240, 0.78);
    color: #202630;
}
#TileBottom[overVideo="true"] #DanmakuComposer QPushButton#TileCtrl:!disabled:pressed,
#TileBottom[overVideo="true"] #DanmakuSendButton:!disabled:pressed {
    background: rgba(231, 235, 240, 0.66);
    color: #202630;
}
''' % ((*VIDEO_CONTROL_BACKING[:3], 150), VIDEO_CONTROL_RADIUS, VIDEO_CONTROL_RADIUS)

BG = mix(BASE, "#000000", 0.20)
SIDEBAR = mix(BASE, "#000000", 0.30)
CONTENT = mix(BASE, "#ffffff", 0.03)
CONTENT_HOVER = mix(BASE, "#ffffff", 0.08)
ELEVATED = mix(BASE, "#ffffff", 0.06)
TILE_BG = "#101114"

ACCENT = "#00a1d6"
ACCENT_SOFT = "rgba(0, 161, 214, 0.16)"
PINK = "#fb7299"
LIGHT_INDICATOR_PINK = "#b83d65"
SUCCESS = "#29a383"
WARNING = "#f59e0b"
ERROR = "#e5484d"

TEXT1 = "#f1f2f5"
TEXT2 = "rgba(214, 218, 224, 0.90)"
TEXT3 = "rgba(184, 189, 197, 0.75)"
TEXT4 = "rgba(170, 175, 184, 0.55)"

BORDER = "rgba(131, 131, 145, 0.16)"
BORDER_STRONG = "rgba(255, 255, 255, 0.12)"

FONT_DEFAULT = "Microsoft YaHei UI"
FONT_DANMAKU = "Source Han Sans SC"
DANMAKU_FALLBACK_FAMILIES = ("Segoe UI Historic",)
DANMAKU_FALLBACK_RANGES = ((0x12000, 0x123FF), (0x12400, 0x1247F))


def _control_font_family(primary: str) -> str:
    """Keep the historic-Unicode fallback available to every Qt text control."""
    families = [primary, "Microsoft YaHei", "Segoe UI", *DANMAKU_FALLBACK_FAMILIES, "sans-serif"]
    return ", ".join(f'"{family}"' if family != "sans-serif" else family
                      for family in dict.fromkeys(families) if family)


FONT_FAMILY = _control_font_family(FONT_DEFAULT)


def danmaku_font(font_family: str = "", pixel_size: int | None = None) -> QFont:
    """Create a text font with a system fallback for historic Unicode blocks."""
    font = QFont(font_family or danmaku_font_family())
    families = list(font.families())
    for family in DANMAKU_FALLBACK_FAMILIES:
        if family not in families:
            families.append(family)
    font.setFamilies(families)
    if pixel_size is not None:
        font.setPixelSize(int(pixel_size))
    return font


def danmaku_font_runs(text: str, font: QFont) -> list[tuple[str, QFont]]:
    """Split text into runs whose selected font contains each Unicode glyph."""
    candidates = [QFont(font)]
    for family in DANMAKU_FALLBACK_FAMILIES:
        fallback = QFont(font)
        fallback.setFamilies([family])
        candidates.append(fallback)
    runs: list[tuple[str, QFont]] = []
    for char in str(text):
        codepoint = ord(char)
        historic = any(start <= codepoint <= end for start, end in DANMAKU_FALLBACK_RANGES)
        pool = candidates[1:] if historic else candidates
        selected = next((candidate for candidate in pool
                         if QFontMetricsF(candidate).inFontUcs4(codepoint)), candidates[0])
        if runs and runs[-1][1].families() == selected.families():
            runs[-1] = (runs[-1][0] + char, runs[-1][1])
        else:
            runs.append((char, selected))
    return runs


@lru_cache(maxsize=1)
def danmaku_font_family() -> str:
    """仅向当前应用注册内置弹幕字体，不依赖系统安装。"""
    font_id = QFontDatabase.addApplicationFont(asset("fonts/SourceHanSansSC-Regular.otf"))
    if font_id < 0:
        raise RuntimeError("Cannot load bundled Source Han Sans SC font")
    return FONT_DANMAKU

FONT_CAPTION = 12
FONT_CONTROL = 13
FONT_BODY = 15
FONT_HEADING = 20

RADIUS_SM = 4
RADIUS_MD = 8
RADIUS_LG = 12
RADIUS_XL = 16
RADIUS_MENU = 14

SIDEBAR_WIDTH = 248
SIDEBAR_RAIL_WIDTH = 60
CONTROL_HEIGHT = 34
SETTINGS_SLIDER_WIDTH = 160
SETTINGS_STEPPER_WIDTH = 180
SWITCH_WIDTH = 44
SWITCH_HEIGHT = 26
SWITCH_TRACK_HEIGHT = 22
SWITCH_THUMB_SIZE = 18
SEGMENT_PADDING = 4
SEGMENT_GAP = 4
SEGMENT_ITEM_PADDING = 12
TILE_CONTROL_HEIGHT = 26
AVATAR_SIZE = 32              # 关注列表里的头像尺寸（收起侧栏后账号头像也用这个）
SCROLLBAR_SIZE = 8            # 滚动条粗细（两轴同一个值；横排列表要按它留高度）


_DARK = {name: globals()[name] for name in (
    "BG", "SIDEBAR", "CONTENT", "CONTENT_HOVER", "ELEVATED", "TEXT1", "TEXT2",
    "TEXT3", "TEXT4", "BORDER", "BORDER_STRONG", "ACCENT", "ACCENT_SOFT")}
_LIGHT = dict(BG="#F4F6F9", SIDEBAR="#EBEEF3", CONTENT="#FFFFFF",
    CONTENT_HOVER="#E7EFF7", ELEVATED="#FFFFFF", TEXT1="#202630", TEXT2="#4A5565",
    TEXT3="#5E6A7D", TEXT4="#7A8596", BORDER="#D7DDE7", BORDER_STRONG="#BCC6D5",
    ACCENT="#007BA8", ACCENT_SOFT="rgba(0, 123, 168, 0.12)")
_mode = "dark"
_light = False
_styles = WeakKeyDictionary()
_pending_palette = WeakKeyDictionary()
_THUMB_TEXT_SELECTORS = ('NavThumbCover', 'NavThumbHint')
_THEME_SELECTORS = frozenset((*_THUMB_TEXT_SELECTORS, 'NavigationButton', 'BadgeOff', 'Search',
    'DanmakuInput', 'PrimaryButton', 'Sidebar', 'Tile', 'TileVideo', 'DanmakuPanel', 'TileBottom',
    'TilePlaceholder', 'TileVolumePopup', 'PauseOverlay', 'DanmakuHeader', 'DanmakuCount',
    'DanmakuBody', 'DanmakuBar', 'TileCtrl', 'TileToggle', 'BiliVolumeButton', 'WallGrid', 'HistoryNoticeGlyph'))
_signals = None
_preferences = {'appearance_accent': '', 'appearance_font': '', 'appearance_font_size': 13}
_applied_typography = None
_input_menu_choices = None


def configure_appearance(values):
    """Store validated tokens; callers decide when to refresh the palette."""
    global FONT_FAMILY, FONT_CONTROL, FONT_CAPTION, FONT_BODY, FONT_HEADING, _preferences
    global _input_menu_choices
    from .appearance_preferences import normalize
    if 'input_context_menu' in values:
        _input_menu_choices = values['input_context_menu']
    current = normalize({**_preferences, **values})
    if current == _preferences:
        return False
    _preferences = current
    family = current['appearance_font'] or FONT_DEFAULT
    FONT_FAMILY = _control_font_family(family)
    FONT_CONTROL = current['appearance_font_size']
    FONT_CAPTION, FONT_BODY, FONT_HEADING = FONT_CONTROL - 1, FONT_CONTROL + 2, FONT_CONTROL + 7
    return True
_skin_active = False
_skin_sidebar = False
_SKIN_COLORS = {'Sidebar': 'SIDEBAR', 'Tile': 'BG', 'TileBottom': 'BG', 'DanmakuPanel': 'CONTENT'}
_SKIN_SURFACES = _SKIN_COLORS.keys() | {'Root', 'WallGrid', 'TileVideo'}


def set_skin_active(active, sidebar=False):
    global _skin_active, _skin_sidebar
    active, sidebar = bool(active), bool(sidebar)
    if (_skin_active, _skin_sidebar) != (active, sidebar):
        _skin_active, _skin_sidebar = active, sidebar
        # Changing an ancestor's stylesheet would re-polish its whole subtree.
        for widget in QApplication.allWidgets():
            if _set_skin_property(widget):
                _refresh_widget_palette(widget, invalidate=True)
                widget.update()


def _set_skin_property(widget):
    name = widget.objectName()
    if name not in _SKIN_SURFACES:
        return False
    mode = None
    if _skin_active and (name != 'Sidebar' or _skin_sidebar):
        mode = 'light' if _light else 'dark'
    if widget.property('skinBackground') == mode:
        return False
    widget.setProperty('skinBackground', mode)
    return True


def _skin_style(widget):
    name = widget.objectName()
    if name in ('WallGrid', 'TileVideo'):
        return (f'#{name}[skinBackground="dark"], #{name}[skinBackground="light"] '
                '{background: transparent;}')
    if name not in _SKIN_COLORS:
        return ''
    opacity = .84 if name in ('Sidebar', 'Tile') else .88
    rules = []
    for mode, palette in (('dark', _DARK), ('light', _LIGHT)):
        color = qcolor(palette[_SKIN_COLORS[name]])
        selector = '#' + name + f'[skinBackground="{mode}"]'
        if name == 'Tile':
            selector += ', ' + selector + '[empty="true"]'
        rules.append(f'{selector} {{background: rgba({color.red()}, {color.green()}, {color.blue()}, {opacity});}}')
    if name == 'Tile':
        rules.append('#Tile[videoAdapted="true"][dropActive="false"] '
                     '{background: transparent; border: none; border-radius: 0;}')
    return ''.join(rules)


# Stable QSS reads colours from the palette; switching no longer re-polishes
# every widget's fonts, metrics and layout through QApplication.setStyleSheet.
_PALETTE_ROLES = dict(zip(_DARK, (
    'window', 'alternate-base', 'base', 'button', 'tooltip-base',
    'window-text', 'text', 'button-text', 'tooltip-text', 'mid', 'dark',
    'highlight', 'light')))
_MIX_ROLES = {('ACCENT', '#ffffff', .35): 'midlight',
    ('CONTENT', '#000000', .12): 'shadow',
    ('ACCENT', '#ffffff', .12): 'link',
    ('ACCENT', '#000000', .16): 'link-visited'}


def _apply_palette(app, colors):
    palette = QPalette()
    roles = {name.lower().replace('_', '').replace('-', ''): role
        for name, role in QPalette.ColorRole.__members__.items()}
    values = {role: colors[name] for name, role in _PALETTE_ROLES.items()}
    values.update({role: mix(colors[name], other, ratio)
        for (name, other, ratio), role in _MIX_ROLES.items()})
    for name, color in values.items():
        parsed = qcolor(color)
        if color.startswith('rgba('):
            parsed.setAlpha(int(float(color[5:-1].split(',')[-1]) * 255))
        palette.setColor(roles[name.replace('-', '')], parsed)
    palette.setColor(QPalette.PlaceholderText, qcolor(colors['TEXT3']))
    app.setPalette(palette.resolve(app.palette()))
    # Qt propagates this palette; local QSS and explicit widget roles take
    # precedence (e.g. SC close colours and custom placeholder text).
    # Clear cached palette-dependent paint rules once, without re-polishing
    # every widget or resetting its geometry and fonts.
    app.style().unpolish(app)
    app.style().polish(app)


def _refresh_widget_palette(widget, *, invalidate=False, defer=False):
    if defer and widget.visibleRegion().isEmpty():
        _pending_palette[widget] = invalidate or _pending_palette.get(widget, False)
        return
    invalidate = _pending_palette.pop(widget, False) or invalidate
    if invalidate:
        widget.style().unpolish(widget)
    widget.style().polish(widget)


def _set_theme_properties(widget, *, defer_thumb_text=False):
    """Set the light selector, or return None when the first paint should set it."""
    name = widget.objectName()
    if name not in _THEME_SELECTORS and not (widget.property('settingsGlassWindow')
                                             or widget.property('settingsGlassContent')):
        return False
    if widget.property('appearanceLight') != _light:
        if (defer_thumb_text and name in _THUMB_TEXT_SELECTORS
                and widget.visibleRegion().isEmpty()):
            # Only their text colour changes. Qt can pick it up at first paint.
            _pending_palette.setdefault(widget, False)
            return None
        widget.setProperty('appearanceLight', _light)
        return True
    return False


def refresh_theme_properties(widget, *, defer=False):
    if _set_theme_properties(widget):
        _refresh_widget_palette(widget, invalidate=True, defer=defer)
        return True
    return False


@lru_cache(maxsize=32)
def _conditional_light_style(style):
    # Restrict matching to selectors so hexadecimal colour values stay intact.
    rules = []
    for selector, body in re.findall(r'([^{}]+)\{([^{}]*)\}', style):
        selector = re.sub(r'#[A-Za-z]\w*', lambda match:
            match.group() + '[appearanceLight="true"]', selector)
        rules.append(selector + '{' + body + '}')
    return ''.join(rules)


@lru_cache(maxsize=32)
def _tile_button_style(selector, overlay, light):
    ink = '#202630' if light else '#e7ebf0'
    rgb = '32, 38, 48' if light else '231, 235, 240'
    idle = ('#F0F3F8' if light else '#15171c') if overlay else 'transparent'
    hover = ('#E7EFF7' if light else '#282c33') if overlay else f'rgba({rgb}, 0.15)'
    pressed = ('#CFE4F2' if light else '#1d2026') if overlay else f'rgba({rgb}, 0.27)'
    return f'''
        {selector}, {selector}:checked {{background: {idle}; color: {ink}; border: none;}}
        {selector}:!disabled:hover, {selector}[hovered="true"]:!disabled,
        {selector}[playbackPopupOpen="true"]:!disabled {{
            background: {hover}; color: {ink};
        }}
        {selector}:!disabled:pressed {{background: {pressed}; color: {ink};}}
        {selector}[overVideo="true"] {{background: transparent; color: #ffffff;}}
        {selector}[overVideo="true"]:!disabled:hover, {selector}[overVideo="true"][hovered="true"]:!disabled,
        {selector}[overVideo="true"][playbackPopupOpen="true"]:!disabled {{
            background: rgba(231, 235, 240, 0.15); color: #ffffff;
        }}
        {selector}[overVideo="true"]:!disabled:pressed {{
            background: rgba(231, 235, 240, 0.27); color: #ffffff;
        }}
        {selector}[recording="true"]:!disabled {{color: #e5484d;}}
        {selector}[overVideo="true"][recording="true"]:!disabled {{color: #fb7299;}}
        {selector}:disabled {{background: {idle}; color: palette(placeholder-text);}}
        {selector}[refreshing="true"]:disabled {{background: {idle if overlay else hover};}}
        {selector}[overVideo="true"]:disabled {{background: transparent;}}
    '''


def _light_style(widget):
    name = widget.objectName()
    if widget.property('tileButton'):
        selector = f'#{name}[tileButton="true"]'
        parent = widget.parentWidget()
        if parent is not None and parent.objectName() == 'TileControls':
            return (_tile_button_style(selector + '[appearanceLight="false"]', True, False) +
                    _tile_button_style(selector + '[appearanceLight="true"]', True, True))
        return (_tile_button_style(selector + '[appearanceLight="false"]', False, False) +
                _tile_button_style(selector + '[appearanceLight="true"]', False, True))
    if name == 'TileToggle':
        return _conditional_light_style('#TileToggle {background: transparent; color: #4A5565; border: none;} #TileToggle:hover, #TileToggle[hovered="true"] {background: #E7EFF7; color: #007BA8;} #TileToggle:!disabled:pressed {background: #CFE4F2; color: #007BA8;}') + FULLSCREEN_BAR_STYLE
    if name == 'DanmakuComposer':
        # The plugin gives the composer and its editor local styles of their own.
        return FULLSCREEN_BAR_STYLE
    if name == 'TileCtrl':
        parent = widget.parentWidget()
        while parent is not None and parent.objectName() != 'TileBottom':
            parent = parent.parentWidget()
        if parent is not None:
            return _conditional_light_style('#TileCtrl {background: transparent; color: #4A5565; border: none;} #TileCtrl:hover, #TileCtrl[hovered="true"] {background: #E7EFF7; color: #007BA8;} #TileCtrl:checked {background: #DDF3FB; color: #007BA8;} #TileCtrl:!disabled:pressed {background: #CFE4F2; color: #007BA8;} #TileCtrl[recording="true"] {color: #E5484D;}') + FULLSCREEN_BAR_STYLE
        return _conditional_light_style('#TileCtrl {background: #F7F9FC; color: #202630; border: 1px solid #D7DDE7;} #TileCtrl:hover, #TileCtrl[hovered="true"] {background: #E7EFF7; color: #007BA8;} #TileCtrl:!disabled:pressed {background: #CFE4F2; color: #007BA8;} #TileCtrl[recording="true"] {color: #E5484D;}')
    return _conditional_light_style({
        'Search': '#Search {color: #202630; placeholder-text-color: #5E6A7D;}',
        'DanmakuInput': '#DanmakuInput {color: #202630; placeholder-text-color: #5E6A7D;}',
        'PrimaryButton': '#PrimaryButton {color: #FFFFFF;} '
                         '#PrimaryButton[updateAction="true"]:disabled {color: #5E6A7D;} '
                         '#PrimaryButton[updateReady="true"] {color: palette(window-text);} #PrimaryButton[addRoom="true"] {background: #FB7299; color: #202630;} #PrimaryButton[addRoom="true"]:hover {background: #FC87A8;} #PrimaryButton[addRoom="true"]:pressed {background: #EC6089;}',
        'WallGrid': '#WallGrid {background: #E6EBF2;}',
        'Tile': '#Tile, #Tile[empty="true"] {background: #FFFFFF; border: 1px solid #BCC8D8; border-radius: 10px;} #Tile:hover {border-color: #95A7BE;}' + TILE_FULLSCREEN_STYLE,
        'TileVideo': '#TileVideo {background: #FFFFFF;}',
        'DanmakuPanel': '#DanmakuPanel {background: #FFFFFF;}',
        'TileBottom': '#TileBottom {background: #F0F3F8; border: none; border-top: 1px solid #D7DDE7; border-top-left-radius: 0; border-top-right-radius: 0; border-bottom-left-radius: 9px; border-bottom-right-radius: 9px;} #TileBottom QLabel {color: #4A5565;}',
        'TilePlaceholder': '#TilePlaceholder {color: #4A5565;}',
        'PauseOverlay': '#PauseOverlay QLabel {color: #F1F2F5;}',
        'DanmakuHeader': '#DanmakuHeader {background: #EBEEF3; border-bottom: 1px solid #D7DDE7;}',
        'DanmakuBar': '#DanmakuBar {background: #EBEEF3; border-top: 1px solid #D7DDE7;}',
        'DanmakuBody': '#DanmakuBody QScrollBar::handle:vertical {background: #BCC6D5;}',
    }.get(name, '')) + {
        'Tile': WALL_TILE_SEAMLESS_STYLE,
        'TileBottom': FULLSCREEN_BAR_STYLE + WALL_BAR_SEAMLESS_STYLE,
    }.get(name, '')


_THEME_EVENTS = frozenset((QEvent.Polish, QEvent.ParentChange, QEvent.MouseButtonPress,
                           QEvent.Enter, QEvent.Leave, QEvent.HoverEnter, QEvent.HoverLeave, QEvent.Paint))


class ThemeSignals(QObject):
    changed = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self._repairing_palette = False

    def palette_changed(self, _palette):
        if self._repairing_palette:
            return
        app = QApplication.instance()
        colors = _LIGHT if _light else _DARK
        expected = {QPalette.Window: colors['BG'], QPalette.Base: colors['CONTENT'],
                    QPalette.Button: colors['CONTENT_HOVER'], QPalette.WindowText: colors['TEXT1']}
        if all(app.palette().color(group, role) == qcolor(color)
               for group in (QPalette.Active, QPalette.Inactive, QPalette.Disabled)
               for role, color in expected.items()):
            return
        self._repairing_palette = True
        try:
            # Restore synchronously: deferring until the next event-loop turn
            # allows palette-based QSS to paint one frame in the platform colour.
            _apply_palette(app, colors)
            print('[主题] 已拦截外部调色板重置，保持当前模式：' + _mode,
                  file=sys.stderr, flush=True)
        finally:
            self._repairing_palette = False

    def eventFilter(self, widget, event):
        kind = event.type()
        if kind not in _THEME_EVENTS:
            return False
        if (kind in (QEvent.Polish, QEvent.ParentChange) and isinstance(widget, QWidget)
                and widget.isWindow() and (kind == QEvent.Polish or widget.testAttribute(Qt.WA_WState_Polished))):
            from .window_chrome import install_window_chrome
            install_window_chrome(widget)
        if kind == QEvent.MouseButtonPress and isinstance(widget, QWidget) and event.button() == Qt.LeftButton:
            from .window_chrome import start_edge_resize
            if start_edge_resize(widget, event):
                return True
        if kind in (QEvent.Enter, QEvent.Leave, QEvent.HoverEnter, QEvent.HoverLeave) and isinstance(widget, (QPushButton, QToolButton)):
            hovered = kind in (QEvent.Enter, QEvent.HoverEnter)
            if widget.property('hovered') != hovered:
                widget.setProperty('hovered', hovered)
                widget.style().unpolish(widget)
                widget.style().polish(widget)
                widget.update()
        if kind == QEvent.Polish and isinstance(widget, QMenu):
            from .input_menu import style_input_menu
            style_input_menu(widget, _input_menu_choices)
        if kind == QEvent.Polish and isinstance(widget, (QPushButton, QToolButton)):
            widget.setMouseTracking(True)
            widget.setAttribute(Qt.WA_Hover, True)
            box = widget.parentWidget()
            if isinstance(box, QDialogButtonBox) and not widget.objectName():
                role = box.buttonRole(widget)
                if role in (QDialogButtonBox.AcceptRole, QDialogButtonBox.YesRole, QDialogButtonBox.ApplyRole):
                    widget.setObjectName('PrimaryButton')
                elif role in (QDialogButtonBox.RejectRole, QDialogButtonBox.NoRole):
                    widget.setObjectName('IconButton')
            if isinstance(widget, QPushButton):
                from .ui.text_button import install_text_action
                install_text_action(widget)
        if (kind == QEvent.Polish and isinstance(widget, (QAbstractButton, QComboBox, QSlider))
                and not widget.testAttribute(Qt.WA_SetCursor)):
            widget.setCursor(Qt.PointingHandCursor)
        if kind == QEvent.Paint and isinstance(widget, QWidget):
            if widget in _pending_palette:
                _set_theme_properties(widget)
                _refresh_widget_palette(widget)
            from .skin_parts import paint_button
            if paint_button(widget):
                return True
        # Newly opened settings/popups need the same exceptions as existing UI.
        if kind == QEvent.Polish and isinstance(widget, QWidget):
            _install_widget_style(widget)
        return False


def prepare_composer_style(composer):
    # Apply the normal local rules before Qt polishes the editor subtree.
    # Changing the parent stylesheet later would repolish every child.
    for widget in (composer, *composer.findChildren(QAbstractButton, 'TileCtrl')):
        if widget not in _styles and not widget.testAttribute(Qt.WA_WState_Polished):
            _install_widget_style(widget)


def _install_widget_style(widget):
    _set_skin_property(widget)
    changed = _set_theme_properties(widget)
    from .skin_parts import style_for
    extra = _light_style(widget) + _skin_style(widget) + style_for(widget)
    if extra and widget not in _styles:
        from .continuous_corners import source_stylesheet, stylesheet
        source = source_stylesheet(widget.styleSheet())
        styled = stylesheet(source + '\n' + extra)
        _styles[widget] = (source, {name: globals()[name] for name in _DARK}, styled)
        widget.setStyleSheet(styled)
    elif changed:
        # Installing local QSS above already polishes with the new properties.
        _refresh_widget_palette(widget, invalidate=True)


def signals():
    global _signals
    if _signals is None:
        app = QApplication.instance()
        _signals = ThemeSignals(app)
        app.installEventFilter(_signals)
        app.paletteChanged.connect(_signals.palette_changed)
        app.styleHints().colorSchemeChanged.connect(_system_changed)
    return _signals


def normalize_mode(value):
    return value if value in ("dark", "light", "system") else "dark"


def mode():
    return _mode


def is_light():
    return _light


def overlay_color(dark, light):
    return QColor(light if _light else dark)


def _system_changed(_scheme):
    if _mode == "system":
        apply("system")


def _local_styles(palette):
    from .continuous_corners import stylesheet

    # Cards with identical source QSS share their palette translation.
    @lru_cache(maxsize=None)
    def palette_pattern(colors):
        replacements = {old: palette[name] for name, old in colors}
        pattern = re.compile("|".join(re.escape(color) for color in sorted(replacements, key=len, reverse=True)))
        return pattern, replacements

    @lru_cache(maxsize=None)
    def local_style(source, colors, extra):
        if source:
            pattern, replacements = palette_pattern(colors)
            source = pattern.sub(lambda match: replacements[match.group()], source)
        return stylesheet(source + '\n' + extra if extra else source)

    return local_style


def apply(value):
    """重绘主题，不重建控件、播放器或视频窗口。"""
    global _mode, _light, _applied_typography
    app = QApplication.instance()
    signals()
    value = normalize_mode(value)
    light = value == "light" or (value == "system" and
        app.styleHints().colorScheme() == Qt.ColorScheme.Light)
    previous = {name: globals()[name] for name in _DARK}
    _mode = value
    _light = light
    palette = dict(_LIGHT if light else _DARK)
    if _preferences['appearance_accent']:
        accent = QColor(_preferences['appearance_accent'])
        # Keep the accent readable against either control surface.
        def luminance(color):
            channels = [channel / 12.92 if channel <= .04045 else
                        ((channel + .055) / 1.055) ** 2.4 for channel in color.getRgbF()[:3]]
            return sum(a * b for a, b in zip(channels, (.2126, .7152, .0722)))
        surface = QColor('#ffffff' if light else '#3c4044')
        for _ in range(40):
            a, b = sorted((luminance(accent), luminance(surface)))
            if (b + .05) / (a + .05) >= 3:
                break
            accent = accent.darker(110) if light else QColor(mix(accent.name(), '#ffffff', .12))
        palette['ACCENT'] = accent.name()
        palette['ACCENT_SOFT'] = f'rgba({accent.red()}, {accent.green()}, {accent.blue()}, 0.16)'
    widgets = list(app.allWidgets())
    typography = (FONT_FAMILY, FONT_CONTROL, FONT_CAPTION, FONT_BODY, FONT_HEADING)
    typography_changed = typography != _applied_typography
    from .continuous_corners import source_stylesheet
    from .skin_parts import style_for
    # Keep the source palette of local QSS, so identical light backgrounds can
    # return to their distinct original dark colours without lossy replacement.
    for widget in widgets:
        style = widget.styleSheet()
        saved = _styles.get(widget)
        if not saved or style != saved[2]:
            _styles[widget] = (source_stylesheet(style), previous, style)
    globals().update(palette)
    _apply_palette(app, palette)
    stable_style = qss(palette_roles=True)
    if app.styleSheet() != stable_style:
        app.setStyleSheet(stable_style)

    local_style = _local_styles(palette)
    for widget in widgets:
        source, colors, _last = _styles[widget]
        extra = _light_style(widget) + _skin_style(widget) + style_for(widget)
        styled = local_style(source, tuple(colors.items()) if source else (), extra)
        style_changed = styled != widget.styleSheet()
        skin_changed = _set_skin_property(widget)
        properties_changed = _set_theme_properties(widget, defer_thumb_text=not (style_changed or typography_changed))
        if style_changed:
            # Replacing local QSS already polishes the widget with its new properties.
            widget.setStyleSheet(styled)
            _pending_palette.pop(widget, None)
        elif properties_changed is not None and not typography_changed:
            editor = isinstance(widget, QLineEdit)
            if properties_changed or skin_changed or styled or editor:
                # Qt's stylesheet polish invalidates the render rules and rebuilds the palette.
                _refresh_widget_palette(widget, invalidate=editor or skin_changed, defer=True)
        _styles[widget] = (source, colors, styled)
        if typography_changed:
            _refresh_widget_palette(widget, invalidate=True)
        refresh = getattr(widget, "refresh_theme", None)
        if callable(refresh):
            refresh()
        QWidget.update(widget)
    _applied_typography = typography
    signals().changed.emit(value)


def qss(palette_roles=False) -> str:
    """全局样式表。"""
    colors = {name: globals()[name] for name in _DARK}
    if palette_roles:
        colors = {name: f'palette({role})' for name, role in _PALETTE_ROLES.items()}
    BG, SIDEBAR, CONTENT, CONTENT_HOVER, ELEVATED, TEXT1, TEXT2, TEXT3, TEXT4, BORDER, BORDER_STRONG, ACCENT, ACCENT_SOFT = colors.values()
    def style_mix(name, other, ratio):
        return (f'palette({_MIX_ROLES[name, other, ratio]})' if palette_roles
            else mix(colors[name], other, ratio))
    badge_bg = 'rgba(16, 20, 28, 0.78)' if _light and not palette_roles else 'rgba(131, 131, 145, 0.28)'
    badge_text = '#F1F2F5' if _light and not palette_roles else TEXT2
    cover_text = '#F1F2F5' if _light and not palette_roles else TEXT4
    hint_text = '#F1F2F5' if _light and not palette_roles else TEXT2
    volume_dark = qcolor(_DARK['BG'])
    volume_light = qcolor(_LIGHT['BG'])
    success_red, success_green, success_blue = _rgb(SUCCESS)
    style = f"""
QPushButton#AppearanceChoice {{
    background: {CONTENT}; color: {TEXT2}; border: 1px solid {BORDER}; border-radius: 16px;
}}
QPushButton#AppearanceChoice:checked {{
    background: {ACCENT_SOFT}; color: {ACCENT}; border: 1px solid {ACCENT};
}}
* {{
    font-family: {FONT_FAMILY};
    font-size: {FONT_CONTROL}px;
}}
QWidget {{
    color: {TEXT1};
}}
QMainWindow, #Root {{
    background: {BG};
}}
#Root[skinBackground="dark"], #Root[skinBackground="light"] {{
    background: transparent;
}}
QDialog {{
    background: {BG};
}}
QDialog QLabel {{
    color: {TEXT1};
}}
QLineEdit {{
    background: transparent;
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD}px;
    padding: 6px 10px;
    color: {TEXT1};
    selection-background-color: {ACCENT};
}}
#Search {{
    placeholder-text-color: {TEXT3};
    color: {TEXT1};
}}
QLineEdit:focus {{
    border: 1px solid {ACCENT};
    background: {CONTENT_HOVER};
}}
QCheckBox {{
    color: {TEXT2};
    spacing: 8px;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {BORDER_STRONG};
    background: {CONTENT};
}}
QCheckBox::indicator:hover {{
    border: 1px solid {ACCENT};
}}
QCheckBox::indicator:checked {{
    background: {ACCENT};
    border: 1px solid {ACCENT};
}}
QSpinBox, QDoubleSpinBox, QTimeEdit, QDateEdit {{
    background: {CONTENT};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD}px;
    padding: 5px 8px;
    color: {TEXT1};
}}
QSpinBox:focus, QDoubleSpinBox:focus, QTimeEdit:focus, QDateEdit:focus {{
    border: 1px solid {ACCENT};
    background: {CONTENT_HOVER};
}}
QTimeEdit QLineEdit, QTimeEdit QLineEdit:focus, QDateEdit QLineEdit, QDateEdit QLineEdit:focus {{
    background: transparent;
    border: none;
    padding: 0;
}}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    width: 18px;
    border: none;
    background: transparent;
}}
QComboBox, QFontComboBox {{
    background: {CONTENT};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD}px;
    padding: 5px 8px;
    color: {TEXT1};
}}
QComboBox:hover, QFontComboBox:hover {{
    background: {CONTENT_HOVER};
}}
QComboBox:focus, QFontComboBox:focus {{
    border: 1px solid {ACCENT};
}}
QComboBox::drop-down, QFontComboBox::drop-down {{
    width: 20px;
    border: none;
    background: transparent;
}}
QComboBox::down-arrow, QFontComboBox::down-arrow {{
    image: url({asset("arrow_down.png")});
    width: 11px;
    height: 7px;
}}
QComboBox QAbstractItemView, QFontComboBox QAbstractItemView {{
    background: {ELEVATED};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_SM}px;
    color: {TEXT1};
    selection-background-color: {ACCENT_SOFT};
    selection-color: {ACCENT};
    outline: none;
}}
QPlainTextEdit {{
    background: {CONTENT};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD}px;
    padding: 6px 8px;
    color: {TEXT1};
    selection-background-color: {ACCENT};
}}
QPlainTextEdit:focus {{
    border: 1px solid {ACCENT};
    background: {CONTENT_HOVER};
}}
#StepButton {{
    background: {CONTENT};
    border: 1px solid {BORDER};
    border-radius: 14px;
    color: {TEXT2};
    font-size: {FONT_BODY}px;
    font-weight: 600;
}}
#StepButton:hover {{
    background: {ACCENT_SOFT};
    border: 1px solid rgba(0, 161, 214, 0.45);
    color: {ACCENT};
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: rgba(131, 131, 145, 0.30);
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {ACCENT};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    width: 14px;
    margin: -5px 0;
    border-radius: 7px;
    background: #ffffff;
    border: 1px solid rgba(105, 116, 130, 0.50);
}}
QSlider::handle:horizontal:pressed {{
    width: 17px;
    margin: -7px 0;
    border-radius: 8px;
    background: #ffffff;
}}
QSlider[settingsSlider="true"]::handle:horizontal,
QSlider[settingsSlider="true"]::handle:horizontal:pressed {{
    width: 16px;
    margin: -5px 0;
}}
QSlider::groove:horizontal:hover {{
    background: {BORDER_STRONG};
}}
QSlider::sub-page:horizontal:hover {{
    background: {style_mix("ACCENT", "#ffffff", 0.35)};
}}

/* ---------- 设置窗口（左侧选类别，右侧改内容） ---------- */

QDialog[settingsGlassWindow="true"] {{background: transparent; border: none;}}
QDialog[settingsGlassWindow="true"] #SettingsNavigation,
QDialog[settingsGlassWindow="true"] #SettingsNav {{background: transparent;}}
#SettingsTextButton {{background: transparent; border: none; color: {TEXT3}; padding: 4px 6px;}}
#SettingsTextButton:hover {{color: {TEXT1}; background: {CONTENT_HOVER};}}
#SettingsBreadcrumb {{font-size: 16px; font-weight: 600; background: transparent;}}
QDialog[settingsGlassWindow="true"] #Search {{border-radius: 17px;}}

#SettingsNavigation {{
    background: {SIDEBAR};
    border-right: 1px solid {BORDER};
}}
#SettingsNavigationTitle {{font-size: 22px; font-weight: 700; padding: 8px;}}
#SettingsNav {{
    background: {SIDEBAR};
    border: none;
    padding: 0;
    outline: none;
}}
#SettingsNav::item {{
    height: 34px;
    padding: 0 10px;
    border-radius: {CONTROL_HEIGHT // 2}px;
    color: {TEXT2};
}}
#SettingsNav::item:hover {{
    background: {CONTENT_HOVER};
    color: {TEXT1};
}}
#SettingsNav::item:selected {{
    background: {ACCENT_SOFT};
    color: {ACCENT};
    font-weight: 600;
}}
#SettingsStack, #SettingsPage {{
    background: transparent;
}}
#SettingsStack[embeddedSettings="true"] {{
    background: {BG};
}}
#SettingsStack[embeddedSettings="true"][settingsGlassContent="true"] {{
    background: transparent;
}}
#SettingsTitle {{
    font-size: {FONT_HEADING}px;
    font-weight: 700;
}}
#SettingsHint {{
    color: {TEXT3};
    font-size: {FONT_CAPTION}px;
}}
QLabel#SettingsHint[settingsTextContrast="true"] {{color: #d9dde4;}}
#SettingsValue {{
    color: {TEXT1};
    font-size: {FONT_CONTROL}px;
    font-weight: 700;
}}
#SettingsSection {{
    background: transparent;
    border: none;
    border-radius: {RADIUS_LG}px;
}}
#SettingsSectionTitle {{
    color: {TEXT1};
    font-size: {FONT_CONTROL}px;
    font-weight: 600;
}}
#SettingsRelatedDivider {{
    background: {BORDER};
}}
#SettingsRelatedAction {{
    background: {BORDER};
    color: {TEXT1};
    border: 1px solid transparent;
    border-radius: {RADIUS_MD}px;
    padding: 0 12px;
    min-height: {CONTROL_HEIGHT - 2}px;
}}
#SettingsRelatedAction:hover, #SettingsRelatedAction[hovered="true"] {{
    background: rgba(131, 131, 145, 0.30);
}}
#SettingsRelatedAction:focus {{
    border-color: {ACCENT};
}}
#SettingsRelatedAction:pressed {{
    background: {ACCENT_SOFT};
}}
#NotificationSettingsGroup {{
    background: transparent;
    border: none;
    border-radius: {RADIUS_MD}px;
}}
#NotificationSettingsHeading {{
    color: {TEXT2};
    font-weight: 600;
}}
#NotificationSettingsState {{
    color: {TEXT3};
    font-size: {FONT_CAPTION}px;
    padding: 3px 6px;
    background: {BG};
    border-radius: 6px;
}}
#NotificationSettingsDivider {{
    background: {BORDER};
}}
#PluginCard {{
    background: transparent;
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD}px;
}}
#PluginCard:hover {{
    border-color: {BORDER_STRONG};
}}
QFrame#RecordingKeywordTag {{
    background: {CONTENT};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD}px;
}}
QPushButton#CalendarImageDrop {{
    background: {CONTENT};
    color: {TEXT2};
    border: 1px dashed {BORDER_STRONG};
    border-radius: {RADIUS_MD}px;
    padding: 6px 10px;
}}
QPushButton#CalendarImageDrop:hover, QPushButton#CalendarImageDrop:focus,
QPushButton#CalendarImageDrop[dropActive="true"] {{
    background: {CONTENT_HOVER};
    border: 1px dashed {ACCENT};
    color: {TEXT1};
}}
QPushButton#CalendarImagePreview {{
    background: {CONTENT};
    border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS_MD}px;
    padding: 0;
}}
QPushButton#CalendarImagePreview:focus, QPushButton#CalendarImagePreview[dropActive="true"] {{
    border-color: {ACCENT};
}}
QPushButton#CalendarImageRemove {{
    background: {BG};
    border: 1px solid {BORDER_STRONG};
    border-radius: 13px;
}}
QPushButton#CalendarImageRemove:hover, QPushButton#CalendarImageRemove:focus {{
    background: {CONTENT_HOVER};
    border-color: {ACCENT};
}}
#PluginScroll, #PluginScroll > QWidget > QWidget {{
    background: transparent;
}}
#PluginTabs::pane {{
    border: none;
    background: transparent;
}}
#LoginPlatformSegments {{
    background: {CONTENT};
    border-radius: 17px;
}}
#LoginPlatformSegment:!checked:!disabled:hover {{
    background: {CONTENT_HOVER};
    color: {TEXT1};
}}
#LoginPlatformSegment:checked {{
    background: transparent;
    color: {ACCENT};
}}
#LoginPlatformSegment {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 14px;
    color: {TEXT2};
    padding: 0 4px;
}}
#LoginPlatformSegment[loggedIn="true"]:!checked {{
    border-bottom-color: {PINK};
}}
#LoginPlatformSegment:!disabled:pressed {{
    background: {BORDER};
}}
#LoginPlatformSegment:disabled {{
    color: {TEXT4};
}}
#PluginName {{
    font-weight: 600;
    color: {TEXT1};
}}
#PluginDetailsButton {{
    border: none;
    background: transparent;
    color: {ACCENT};
    padding: 2px 6px;
    border-radius: {RADIUS_SM}px;
}}
#PluginDetailsButton:hover, #PluginDetailsButton:focus {{
    background: {ACCENT_SOFT};
}}
#UpdateNotes, #UpdateNotes:focus {{
    background: transparent;
    border: none;
    padding: 0;
    color: {TEXT1};
}}
#UpdateNotice {{
    background: transparent;
    border: none;
}}
#NotificationCenter, #NotificationScroll, #NotificationViewport, #NotificationList {{
    background: transparent;
    border: none;
}}
#NotificationHeader {{
    background: transparent; border-bottom: 1px solid {BORDER};
}}
#NotificationTitle {{color: {TEXT1}; font-size: {FONT_HEADING}px; font-weight: 600;}}
#NotificationSummary {{color: {TEXT3}; font-size: {FONT_CAPTION}px;}}
#NotificationEmpty {{
    color: {TEXT2}; padding: 8px 12px;
}}
#HistoryNotice {{
    background: transparent;
    border: none;
}}
#HistoryNotice #NoticeHeading {{color: {TEXT1}; font-weight: 600;}}
#HistoryNotice #NoticeText {{color: {TEXT2}; font-weight: 400;}}
#HistoryNotice #NoticeDescription {{color: {TEXT3}; font-size: {FONT_CAPTION}px;}}
#HistoryNoticeGlyph {{
    color: {ACCENT}; background: {ACCENT_SOFT}; border-radius: {RADIUS_MD}px; font-weight: 600;
}}
#HistoryNoticeGlyph[noticeKind="live"] {{
    color: {PINK}; background: rgba(251, 114, 153, 0.14);
}}
#HistoryNoticeGlyph[noticeKind="warning"] {{
    color: #F2B15F; background: rgba(242, 177, 95, 0.16);
}}
#HistoryNoticeGlyph[noticeKind="error"] {{
    color: #FF9297; background: rgba(238, 99, 108, 0.15);
}}
#HistoryNoticeGlyph[noticeKind="live"][appearanceLight="true"] {{color: #A62955;}}
#HistoryNoticeGlyph[noticeKind="warning"][appearanceLight="true"] {{color: #8A5100;}}
#HistoryNoticeGlyph[noticeKind="error"][appearanceLight="true"] {{color: #A32332;}}
#HistoryNotice #PrimaryButton {{
    padding: 5px 14px; min-height: 22px; border-radius: {RADIUS_MD}px;
}}
#NoticeText {{
    color: {TEXT2};
    font-weight: 400;
}}
#NoticeHeading {{
    color: {TEXT1};
    font-weight: 600;
}}
#NoticeText[updateHeadline="true"] {{
    color: {TEXT1};
    font-size: {FONT_BODY}px;
    font-weight: 600;
}}
#NoticeDescription {{
    color: {TEXT3};
    font-size: {FONT_CAPTION}px;
}}
#UpdateNotice[roomBackdrop="true"] #NoticeHeading,
#UpdateNotice[roomBackdrop="true"] #NoticeText,
#HistoryNotice[roomBackdrop="true"] #NoticeHeading,
#HistoryNotice[roomBackdrop="true"] #NoticeText {{color: #ffffff; background: transparent;}}
#UpdateNotice[roomBackdrop="true"] #NoticeDescription,
#HistoryNotice[roomBackdrop="true"] #NoticeDescription {{color: #e5eaf3; background: transparent;}}
#UpdateNotice[roomBackdrop="true"] #NoticeClose,
#HistoryNotice[roomBackdrop="true"] #NoticeClose {{color: #ffffff; background: rgba(12, 19, 30, 0.4); border-radius: 6px;}}
#NoticeIcon {{
    color: {ACCENT};
    background: {ACCENT_SOFT};
    border-radius: {RADIUS_MD}px;
    font-weight: 600;
}}
#UpdateNotice #PrimaryButton {{
    padding: 5px 14px;
    min-height: 22px;
    border-radius: {RADIUS_MD}px;
}}
#NoticeClose {{
    background: transparent;
    border: none;
    color: {TEXT3};
}}
#NoticeClose:hover {{
    color: {TEXT1};
    background: {CONTENT_HOVER};
    border-radius: {RADIUS_SM}px;
}}
#HistoryNotice #NoticeClose:pressed {{
    color: #ffffff;
    background: rgba(12, 19, 30, 0.72);
    border-radius: 6px;
}}

/* ---------- 侧栏 ---------- */
#Sidebar {{
    background: {SIDEBAR};
    border-right: 1px solid {BORDER};
}}
#SidebarRail {{
    background: {SIDEBAR};
    border-right: 1px solid {BORDER};
}}
#NavigationDivider {{background: {BORDER_STRONG}; border: none;}}
#NavigationButton {{
    background: transparent;
    color: {TEXT2};
    border: none;
    border-radius: {RADIUS_MD}px;
    padding: 0;
}}
#NavigationButton:hover {{background: {CONTENT_HOVER}; color: {ACCENT};}}
#NavigationButton:checked {{background: {ACCENT_SOFT}; color: {ACCENT};}}
#NavigationButton:focus {{outline: none;}}
#NavigationButton[keyboardFocus="true"]:focus {{border: 1px solid {ACCENT};}}
#NavigationButton[dockRail="true"]:checked,
#NavigationButton[dockRail="true"][dockActive="true"] {{background: {TEXT1}; color: {BG};}}
#NavigationButton[dockRail="true"][appearanceLight="true"]:checked,
#NavigationButton[dockRail="true"][appearanceLight="true"][dockActive="true"] {{background: {LIGHT_INDICATOR_PINK}; color: #ffffff;}}
#NavigationButton[dockRail="true"][dockActive="false"]:checked {{background: transparent; color: {TEXT2};}}
#NavigationButton[dockRail="true"][dockActive="false"]:checked:hover {{background: {CONTENT_HOVER}; color: {ACCENT};}}
#NavigationButton[dockRail="true"][appearanceLight="true"][keyboardFocus="true"]:focus {{border: 1px solid {LIGHT_INDICATOR_PINK};}}
#SidebarFilter {{
    background: transparent;
    color: {TEXT2};
    border: none;
    border-radius: {RADIUS_SM}px;
    padding: 4px 8px;
    min-height: 22px;
}}
#SidebarFilter:hover {{background: {CONTENT_HOVER};}}
#SidebarFilter:checked {{background: {ACCENT_SOFT}; color: {ACCENT};}}
#SidebarFilter:focus {{border: 1px solid {ACCENT};}}
#FunctionCenter, #StreamerMonitorMenu {{
    background: {SIDEBAR};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_LG}px;
}}
#FunctionEntry {{
    text-align: left;
    background: transparent;
    color: {TEXT1};
    border: none;
    border-radius: {RADIUS_MD}px;
    padding: 9px;
    min-height: 28px;
}}
#FunctionEntry:hover {{background: {CONTENT_HOVER};}}
#FunctionEntry:checked {{background: {ACCENT_SOFT}; color: {ACCENT};}}
#FunctionEntry:focus {{border: 1px solid {ACCENT};}}
#WorkspacePanel, #WorkspaceEntries {{
    background: {SIDEBAR};
    border: none;
}}
#AppTitle {{
    font-size: {FONT_BODY + 1}px;
    font-weight: 600;
}}
#AppSubtitle {{
    color: {TEXT3};
    font-size: {FONT_CAPTION}px;
}}
#SectionLabel {{
    color: {TEXT3};
    font-size: {FONT_CAPTION}px;
    font-weight: 600;
}}
#Search {{
    background: {CONTENT};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD}px;
    padding: 6px 10px;
    color: {TEXT1};
}}
#Search:focus {{
    border: 1px solid {ACCENT};
    background: {CONTENT_HOVER};
}}
#Search[roomSearch="true"] {{
    padding: 0 8px 0 32px;
    border-radius: 17px;
    background: {CONTENT};
}}
#Search[roomSearch="true"]:hover {{background: {CONTENT_HOVER};}}
#Search[roomSearch="true"]:focus {{
    border: 2px solid {ACCENT};
    border-radius: 12px;
    padding: 0 7px 0 31px;
    background: {ELEVATED};
}}
#MenuPlacement {{
    color: {TEXT2}; background: transparent; border: 1px solid {BORDER_STRONG};
    border-radius: 7px; padding: 0; min-height: 0;
}}
#MenuPlacement:hover, #MenuPlacement:checked {{color: {ACCENT}; background: {ACCENT_SOFT}; border-color: {ACCENT};}}
#MenuPlacement:disabled {{color: {TEXT3}; border-color: {BORDER};}}
#Search[inSettingsHeader="true"]:hover {{background: {CONTENT_HOVER};}}
#Search[inSettingsHeader="true"]:focus:hover {{background: {ACCENT_SOFT};}}
/* 搜索没有匹配（或关注列表本来就空）时顶在列表位置上的提示 */
#FilterHint {{
    color: {TEXT3};
    font-size: {FONT_CAPTION}px;
    padding: 20px 10px;
}}

/* 房间条目 */
#NavItem {{
    border-radius: {RADIUS_MD}px;
    background: transparent;
}}
#NavItem[portraitStrip="true"] {{
    background: {CONTENT};
}}
#NavItem:hover, #NavItem[hovered="true"] {{
    background: {CONTENT_HOVER};
}}
#NavItem[selected="true"] {{
    background: {ACCENT_SOFT};
}}
#NavItem[selected="true"]:hover, #NavItem[selected="true"][hovered="true"] {{
    background: rgba(0, 161, 214, 0.24);
}}
#NavItem[onWall="true"] {{
    border: 1px solid rgba(0, 161, 214, 0.62);
}}
#NavItem[sortSelected="true"] {{
    background: rgba(0, 161, 214, 0.24);
    border: 2px solid {ACCENT};
}}
#NavName {{
    color: #ffffff;
    font-size: {FONT_CONTROL}px;
    font-weight: 700;
    background: transparent;
}}
#NavSub {{
    color: rgba(238, 241, 246, 0.88);
    font-size: {FONT_CAPTION}px;
    background: transparent;
}}
#NavName[cardMode="false"] {{
    color: {TEXT1};
}}
#NavSub[cardMode="false"] {{
    color: {TEXT2};
}}
#NavName[cardMode="false"][roomBackdrop="true"] {{color: #ffffff;}}
#NavSub[cardMode="false"][roomBackdrop="true"] {{color: #eef1f6;}}
#NavAvatar {{
    color: {TEXT1};
    font-size: {FONT_CONTROL}px;
    font-weight: 600;
    border-radius: 16px;
}}

/* 徽标 */
#BadgeLive {{
    background: {PINK};
    color: #3a0d1c;
    border-radius: {RADIUS_MD}px;
    padding: 1px 6px;
    font-size: 11px;
    font-weight: 700;
}}
#BadgeOff {{
    background: {badge_bg};
    color: {badge_text};
    border-radius: {RADIUS_MD}px;
    padding: 1px 6px;
    font-size: 11px;
    font-weight: 600;
}}
#BadgeLive[cardMode="true"], #BadgeOff[cardMode="true"] {{
    border-radius: {RADIUS_SM}px;
}}
#BadgeGhost {{
    background: rgba(12, 13, 16, 0.66);
    color: {TEXT2};
    border-radius: {RADIUS_MD}px;
    padding: 1px 6px;
    font-size: 11px;
}}
#BadgePin {{
    background: rgba(0, 161, 214, 0.18);
    color: {ACCENT};
    border-radius: {RADIUS_MD}px;
    padding: 1px 6px;
    font-size: 11px;
    font-weight: 600;
}}
#IconButton {{
    background: {CONTENT};
    border: 1px solid {BORDER};
    border-radius: {CONTROL_HEIGHT // 2}px;
    padding: 0 12px;
    min-height: {CONTROL_HEIGHT}px;
    color: {TEXT2};
}}
#IconButton, #PrimaryButton, #PickerTab {{
    outline: none;
}}
#IconButton:focus, #PickerTab:focus {{
    border: 1px solid {ACCENT};
}}
#PrimaryButton:focus {{
    border: 1px solid #04161f;
}}
#IconButton:hover, #IconButton[hovered="true"] {{
    background: {CONTENT_HOVER};
    color: {TEXT1};
}}
#LoginWindow #IconButton:pressed {{
    background: {style_mix("CONTENT", "#000000", 0.12)};
    border: 1px solid {BORDER};
    color: {TEXT1};
}}
#IconButton:checked {{
    background: {ACCENT_SOFT};
    border: 1px solid rgba(0, 161, 214, 0.45);
    color: {ACCENT};
}}
#IconButton[followFolderSelect="true"] {{
    border-radius: {RADIUS_MD}px;
    text-align: left;
    min-height: {CONTROL_HEIGHT - 2}px;
    color: {TEXT1};
}}
QPushButton#IconButton:pressed {{
    background: {style_mix("CONTENT", "#000000", 0.12)};
    border: 1px solid {BORDER};
    color: {TEXT1};
}}
QPushButton#IconButton[text="取消"], QDialogButtonBox QPushButton#IconButton {{
    background: transparent;
    border: 1px solid {BORDER_STRONG};
    color: {TEXT1};
}}
QPushButton#IconButton[text="取消"]:hover:!disabled, QDialogButtonBox QPushButton#IconButton:hover:!disabled {{
    background: {CONTENT_HOVER};
}}
QPushButton#IconButton[text="取消"]:focus, QDialogButtonBox QPushButton#IconButton:focus {{
    border-color: {ACCENT};
}}
QPushButton#IconButton[text="取消"]:pressed, QDialogButtonBox QPushButton#IconButton:pressed {{
    background: {style_mix("CONTENT", "#000000", 0.12)};
    border: 1px solid {BORDER_STRONG};
}}
QPushButton#IconButton[cacheRefreshing="true"]:disabled {{
    background: {CONTENT}; border: 1px solid {BORDER}; color: {TEXT2}; padding-right: 32px;
}}
#IconButton[noticePrimary="true"][updateReady="false"]:!disabled {{
    background: {ACCENT_SOFT};
    border: 1px solid {ACCENT};
    color: {ACCENT};
    font-weight: 600;
}}
#IconButton[noticePrimary="true"][updateReady="false"]:!disabled:hover {{
    background: {CONTENT_HOVER};
}}
#PrimaryButton {{
    background: {ACCENT};
    border: none;
    border-radius: {CONTROL_HEIGHT // 2}px;
    min-height: {CONTROL_HEIGHT}px;
    padding: 0 14px;
    color: #04161f;
    font-weight: 700;
}}
#RecordingScheduleDialog #PrimaryButton:disabled {{
    background: {CONTENT}; color: {TEXT3}; border: 1px solid {BORDER_STRONG};
}}
#PrimaryButton:hover {{
    background: {style_mix("ACCENT", "#ffffff", 0.12)};
}}
#PrimaryButton[updateAction="true"]:disabled, #FollowImportPage #PrimaryButton:disabled {{
    background: {CONTENT}; color: {TEXT3}; border: 1px solid {BORDER_STRONG};
}}
QPushButton#PrimaryButton:pressed {{
    background: {style_mix("ACCENT", "#000000", 0.16)};
}}
#IconButton[updateReady="true"], #PrimaryButton[updateReady="true"],
#IconButton[updateReady="true"]:disabled, #PrimaryButton[updateReady="true"]:disabled {{
    background: rgba({success_red}, {success_green}, {success_blue}, 0.18);
    border: 1px solid {SUCCESS};
    color: {TEXT1};
}}
#IconButton[updateReady="true"]:enabled:hover, #PrimaryButton[updateReady="true"]:enabled:hover {{
    background: rgba({success_red}, {success_green}, {success_blue}, 0.28);
}}
#GhostButton {{
    background: transparent;
    border: 1px dashed {BORDER_STRONG};
    border-radius: {RADIUS_MD}px;
    min-height: {CONTROL_HEIGHT}px;
    color: {TEXT3};
}}
#GhostButton:hover {{
    background: {CONTENT};
    color: {TEXT1};
}}

/* ---------- 侧栏折叠按钮 ---------- */
#SidebarToggle {{
    background: transparent;
    border: none;
    color: {TEXT3};
    font-size: 14px;
    min-width: 24px;
    min-height: 24px;
    border-radius: 12px;
}}
#SidebarToggle:hover {{
    background: {CONTENT_HOVER};
    color: {TEXT1};
}}
#SidebarToggle:checked {{
    background: {ACCENT_SOFT};
    color: {ACCENT};
}}
/* 竖屏顶部横栏右上角的收起/展开：比侧栏那个更紧凑，别把横栏撑高 */
#BarToggle {{
    background: transparent;
    border: none;
    color: {TEXT3};
    font-size: 12px;
    min-width: 18px;
    max-width: 26px;
    min-height: 18px;
    max-height: 22px;
    border-radius: 11px;
}}
#BarToggle:hover {{
    background: {CONTENT_HOVER};
    color: {TEXT1};
}}
#DangerButton {{
    background: rgba(229, 72, 77, 0.18);
    border: 1px solid rgba(229, 72, 77, 0.45);
    border-radius: {CONTROL_HEIGHT // 2}px;
    min-height: {CONTROL_HEIGHT}px;
    padding: 0 14px;
    color: {ERROR};
    font-weight: 600;
}}
#DangerButton:hover {{
    background: rgba(229, 72, 77, 0.32);
}}
#ChipButton {{
    background: {CONTENT};
    border: 1px solid {BORDER};
    border-radius: 11px;
    padding: 2px 10px;
    color: {TEXT3};
    font-size: {FONT_CAPTION}px;
    font-weight: 600;
}}
#ChipButton:hover {{
    background: {CONTENT_HOVER};
    color: {TEXT1};
}}
#ChipButton:checked {{
    background: {ACCENT_SOFT};
    border: 1px solid rgba(0, 161, 214, 0.45);
    color: {ACCENT};
}}
/* 竖屏顶部横栏里的小图标按钮（多选 / 排序 / 刷新）：方形、无内边距，
   不然 ChipButton 那 10px 左右内边距会把图标字形挤掉一半 */
#BarIcon {{
    background: {CONTENT};
    border: 1px solid {BORDER};
    border-radius: 15px;
    padding: 0;
    min-width: 28px;
    min-height: 28px;
    color: {TEXT2};
    font-size: 14px;
}}
#BarIcon:hover {{
    background: {CONTENT_HOVER};
    color: {TEXT1};
}}
#BarIcon[sidebarCompact="true"] {{min-width: 20px; min-height: 20px; border-radius: 11px;}}
#BarIcon:checked {{
    background: {ACCENT_SOFT};
    border: 1px solid rgba(0, 161, 214, 0.45);
    color: {ACCENT};
}}
/* 「排序」带着菜单，Qt 会在按钮里再画一个下拉小三角；横栏里那个图标是自绘的，
   多出来的小三角就叠在箭头上（用户报的「图案下面还藏了一个图案」），去掉它，
   顺便别让它占掉内容宽度把图标挤偏。横屏的「排序」是 ChipButton，不受影响。 */
#BarIcon::menu-indicator {{
    image: none;
    width: 0;
}}
/* 竖屏关心栏右侧那一块里，三个按钮之间的分割线 */
#BarDivider {{
}}
#LoadingIndicator {{
    background: transparent;         /* 圆角与半透明由逐像素浮层绘制 */
}}
#LoadingText {{
    color: {TEXT2};
    font-size: {FONT_CAPTION}px;
    font-weight: 600;
}}
#FloatChrome {{
    background: #15171c;
}}
#FloatTitle {{
    color: {TEXT1};
    font-size: {FONT_CAPTION}px;
    font-weight: 600;
}}
#FloatClose {{
    background: transparent;
    border: none;
    color: {TEXT3};
    min-width: 22px;
    min-height: 22px;
    border-radius: 11px;
    font-size: 14px;
}}
#FloatClose:hover {{
    background: rgba(229, 72, 77, 0.4);
    color: #ffffff;
}}
#FloatVideo {{
    background: #000000;
}}
#ShortcutEdit {{
    background: {CONTENT};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_SM + 2}px;
    padding: 4px 8px;
    color: {TEXT1};
}}
#ShortcutEdit:focus {{
    border: 1px solid {ACCENT};
}}
QLineEdit#ShortcutEdit[mouseShortcut="true"] {{
    background: {CONTENT};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_SM + 2}px;
    padding: 4px 8px;
    color: {TEXT1};
}}
QLineEdit#ShortcutEdit[mouseShortcut="true"]:focus {{
    border: 1px solid {ACCENT};
}}
#ShortcutGroupTitle {{
    color: {TEXT1};
    font-size: {FONT_HEADING}px;
    font-weight: 700;
    padding: 2px 0 8px;
}}
#ShortcutRowTitle {{
    color: {TEXT1};
    font-size: {FONT_CONTROL}px;
    font-weight: 700;
}}
#ShortcutDivider {{
    background: {BORDER};
}}
#ShortcutAction, #ShortcutIconButton {{
    background: {CONTENT_HOVER};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_SM + 2}px;
    color: {TEXT1};
    min-height: {CONTROL_HEIGHT}px;
}}
#ShortcutAction {{ padding: 0; min-height: 0; background: transparent; border: none; }}
#ShortcutIconButton {{ min-width: 30px; padding: 0; font-size: 16px; }}
#ShortcutAction:hover, #ShortcutIconButton:hover {{
    background: {ACCENT_SOFT};
    border-color: {ACCENT};
    color: {ACCENT};
}}
#ShortcutAction:pressed, #ShortcutIconButton:pressed {{
    background: {style_mix("CONTENT", "#000000", 0.12)};
}}
#AccountId {{
    color: {TEXT3}; background: transparent;
}}
#AccountName {{
    color: {TEXT1}; font-size: {FONT_CONTROL}px; font-weight: 700; background: transparent;
}}
#AccountRow {{
    background: {CONTENT};
    border: 1px solid {BORDER};
    border-radius: {CONTROL_HEIGHT // 2}px;
}}
#AccountRow:hover {{
    background: {CONTENT_HOVER};
    border: 1px solid {BORDER_STRONG};
}}
#Tile[empty="true"] {{
    background: rgba(16, 17, 20, 0.55);
    border: 1px dashed {BORDER_STRONG};
}}
#Tile[dropActive="true"] {{
    border: 1px dashed {ACCENT};
    background: rgba(0, 161, 214, 0.10);
}}

/* 布局选择弹层 */
#LayoutPicker {{
    background: {BG};
    border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS_LG}px;
}}
#LayoutCard {{
    background: {CONTENT};
    border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS_MD}px;
    padding: 6px 4px 4px 4px;
    color: {TEXT1};
    font-size: {FONT_CAPTION}px;
}}
#LayoutCard:hover {{
    background: {CONTENT_HOVER};
    color: {TEXT1};
}}
#LayoutCard:checked {{
    background: {CONTENT_HOVER};
    border: 1px solid {ACCENT};
    color: {TEXT1};
}}
#LayoutPresetScroll, #LayoutPresetScroll > QWidget, #LayoutPresetBoard {{
    background: transparent; border: none;
}}
#LayoutPresetBoard #LayoutCard {{
    border-color: {BORDER};
    border-radius: {RADIUS_LG}px;
}}
#LayoutPresetBoard #LayoutCard:checked {{
    border-color: {ACCENT};
}}
#LayoutPresetBoard #LayoutCard:focus {{border-color: {ACCENT};}}
#PictureInPicture {{background: #000;}}
#PipRoomChoice {{
    background: {CONTENT}; color: {TEXT1}; border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS_MD}px; padding: 0;
}}
#PipRoomChoice:hover, #PipRoomChoice:checked {{background: {CONTENT_HOVER};}}
#PipRoomChoice:checked, #PipRoomChoice:focus {{border: 1px solid {ACCENT}; outline: none;}}
#LayoutCard:checked:hover, #PipRoomChoice:checked:hover {{background: {ACCENT_SOFT};}}
#LayoutCard:pressed, #LayoutCard:checked:pressed,
#PipRoomChoice:pressed, #PipRoomChoice:checked:pressed {{
    background: {style_mix("CONTENT", "#000000", .12)};
}}
#PipChoiceBadge {{background: {ACCENT}; color: white; border: none; border-radius: 8px;}}
#PluginCard[pipDropTarget="true"] {{border: 1px solid {ACCENT};}}
#LayoutCard:focus {{
    border: 1px solid {ACCENT};
    outline: none;
}}
#PickerTab {{
    background: {CONTENT};
    border: 1px solid {BORDER};
    border-radius: 11px;
    padding: 3px 14px;
    color: {TEXT2};
    font-size: {FONT_CAPTION}px;
    font-weight: 600;
}}
#PickerTab:hover {{
    background: {CONTENT_HOVER};
    color: {TEXT1};
}}
#PickerTab:checked {{
    background: {CONTENT_HOVER};
    border: 1px solid {ACCENT};
    color: {TEXT1};
}}
#LayoutPicker #SectionLabel {{
    color: {TEXT1}; background: {CONTENT}; border-radius: 6px; padding: 4px 8px;
}}
#PresetManageButton {{
    background: {CONTENT}; color: {TEXT2}; border: 1px solid {BORDER_STRONG};
    border-radius: 8px; min-height: 28px; padding: 2px 10px;
}}
#PresetManageButton:hover {{
    background: {CONTENT_HOVER}; color: {TEXT1}; border-color: {ACCENT};
}}
#PresetManageButton:focus {{border-color: {ACCENT}; outline: none;}}
#RoomPresetEntry {{
    background: {CONTENT}; border: 1px solid {BORDER_STRONG}; border-radius: 10px;
}}
#RoomPresetEntry[current="true"] {{border-color: {ACCENT}; background: {CONTENT_HOVER};}}
#RoomPresetName {{color: {TEXT1}; font-weight: 600;}}
#RoomPresetEntry #PrimaryButton[deleteConfirm="true"] {{background: #b52b32; color: #ffffff;}}
#RoomPresetEntry #PrimaryButton[deleteConfirm="true"]:hover {{background: #c3333c;}}
#RoomPresetEntry #PrimaryButton[deleteConfirm="true"]:pressed {{background: #99232b;}}
#RoomPresetEntry #LayoutCard {{
    background: transparent; border: none; padding: 0; color: {TEXT2};
}}
#RoomPresetEntry #LayoutCard:hover, #RoomPresetEntry #LayoutCard:checked {{color: {TEXT1};}}
#RoomPresetEntry #LayoutCard:focus {{border: 1px solid {ACCENT};}}
#PresetManageButton {{min-height: 24px; padding: 0;}}
#LayoutPicker #RoomPresetNameForm {{
    background: {CONTENT}; border: 1px solid {BORDER_STRONG}; border-radius: 10px;
}}

/* ---------- 画面墙 ---------- */
#Tile {{
    background: {TILE_BG};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
#Tile:hover {{
    border: 1px solid {BORDER_STRONG};
}}
#TileVideo {{
    background: {TILE_BG};
    border-radius: 10px;
}}
#TileName {{
    font-size: {FONT_CONTROL}px;
    font-weight: 600;
}}
#TileTitle {{
    color: {TEXT3};
    font-size: {FONT_CAPTION}px;
}}
#TileBottom {{
    background: rgba(10, 11, 13, 0.24);
    border-radius: {RADIUS_MD}px;
}}
#TilePlaceholder {{
    color: {TEXT3};
    font-size: {FONT_CONTROL}px;
}}
#TileStatus {{
    color: {TEXT3};
    font-size: {FONT_CAPTION}px;
}}

/* 格子内的独立控制（画质 / 静音 / 刷新 / 全屏 / 关闭） */
/* 这里不写 min-width / padding：宽度由 widgets._layout_controls 按文本算好并
   固定，样式表再加 offset 会把「×」这类短文本按钮撑成和画质按钮一样宽。 */
#TileCtrl {{
    background: rgba(12, 13, 16, 0.78);   /* 每个按钮各自一个底，靠间距分开 */
    color: {TEXT2};
    border: none;
    border-radius: {TILE_CONTROL_HEIGHT // 2}px;
    font-size: {FONT_CAPTION}px;
    font-weight: 600;
}}
#TileCtrl:hover, #TileCtrl[hovered="true"] {{
    background: {ACCENT};
    color: #04161f;
}}
#TileCtrl:checked {{
    background: rgba(0, 161, 214, 0.85);
    color: #04161f;
}}
#TileCtrl[recording="true"] {{
    color: {ERROR};
}}
/* 画面弹幕开关：开启状态用右下角的勾表示，不靠整块底色区分（对齐 B 站播放器）。 */
#TileToggle {{
    background: rgba(12, 13, 16, 0.78);
    color: {TEXT2};
    border: none;
    border-radius: {TILE_CONTROL_HEIGHT // 2}px;
    font-size: {FONT_CAPTION}px;
    font-weight: 600;
}}
#TileToggle:hover {{
    background: {ACCENT};
    color: #04161f;
}}
#TileToggle:checked {{
    background: rgba(12, 13, 16, 0.78);
    color: {TEXT2};
}}
#TileToggle:checked:hover {{
    background: {ACCENT};
    color: #04161f;
}}
#TileCtrl:disabled {{
    background: transparent;
    color: {TEXT4};
}}
#TileCtrl:focus, #TileToggle:focus, #BiliVolumeButton:focus {{
    outline: none;
}}
#TileCtrl:!disabled:pressed, #TileToggle:!disabled:pressed {{
    background: {style_mix("ACCENT", "#000000", 0.16)};
    color: #04161f;
}}
#BiliVolumeButton {{
    background: transparent;
    border: none;
    border-radius: 13px;
    padding: 0;
}}
#BiliVolumeButton:hover {{
    background: rgba(0, 174, 236, 0.14);
}}
#BiliVolumeButton:pressed {{
    background: rgba(0, 174, 236, 0.24);
}}
#TileCtrlStrip {{
    background: transparent;
}}
#DanmakuSendButton {{
    background: transparent; color: {TEXT3}; border: 1px solid {BORDER};
    border-radius: {TILE_CONTROL_HEIGHT // 2}px; padding: 0;
    font-size: {FONT_CAPTION}px; font-weight: 600;
}}
#DanmakuSendButton[hasText="true"] {{
    background: {ACCENT}; color: #ffffff; border-color: {ACCENT};
}}
#DanmakuSendButton[hasText="true"]:hover {{background: {CONTENT_HOVER}; color: {ACCENT};}}
#DanmakuSendButton:disabled {{background: transparent; color: {TEXT4}; border-color: {BORDER};}}
#DanmakuSendButton:focus {{outline: none;}}
#DanmakuComposer {{background: transparent; border: none;}}
#DanmakuComposer QLineEdit {{
    padding: 2px 8px; font-size: {FONT_CAPTION}px;
    border-radius: {TILE_CONTROL_HEIGHT // 2}px; placeholder-text-color: {TEXT3};
}}
#TileVolumePopup QSlider::groove:vertical {{
    width: 4px; background: {BORDER_STRONG}; border-radius: 2px;
}}
#TileVolumePopup {{
    background: rgba({volume_dark.red()}, {volume_dark.green()}, {volume_dark.blue()}, 0.84);
    border: 1px solid {BORDER}; border-radius: {RADIUS_LG}px; padding: 2px;
}}
#TileVolumePopup[appearanceLight="true"] {{
    background: rgba({volume_light.red()}, {volume_light.green()}, {volume_light.blue()}, 0.84);
}}
#TileVolumePopup QLabel {{
    background: transparent; border: none; color: {TEXT2}; font-size: {FONT_CAPTION}px;
}}
#TileVolumePopup QSlider::sub-page:vertical {{background: {BORDER_STRONG}; border-radius: 2px;}}
#TileVolumePopup QSlider::add-page:vertical {{background: {ACCENT}; border-radius: 2px;}}
#TileVolumePopup QSlider::handle:vertical {{
    height: 12px; margin: 0 -4px; border-radius: 6px;
    background: {TEXT1}; border: 1px solid {BORDER};
}}
#TileVolumePopup QSlider[settingsSlider="true"]::handle:vertical {{
    height: 16px;
}}

/* 弹幕格：占画面墙里的一整格，和别的格子同一套规格 */
#DanmakuPanel {{
    background: rgba(18, 20, 25, 0.96);
    border: none;
    border-radius: 10px;
}}
*[danmakuFloatGlass="true"] #DanmakuPanel {{background: transparent;}}
#DanmakuHeader {{
    background: rgba(255, 255, 255, 0.025);
    border-bottom: 1px solid rgba(255, 255, 255, 0.07);
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
}}
#DanmakuDot {{
    color: {ACCENT};
    font-size: 8px;
    background: transparent;
}}
#DanmakuTitle {{
    color: {TEXT1};
    font-size: {FONT_CAPTION}px;
    font-weight: 700;
}}
#DanmakuCount {{
    color: {TEXT3};
    background: transparent;
}}
#DanmakuCount[state="connected"] {{
    color: {PINK};
}}
#DanmakuBody {{
    background: transparent;
    border: none;
    border-bottom-left-radius: 10px;
    border-bottom-right-radius: 10px;
    color: {TEXT2};
    font-size: {FONT_CAPTION}px;
}}
#DanmakuBody QScrollBar:vertical {{
    background: transparent;
    width: 6px;
    margin: 2px 0;
}}
#DanmakuBody QScrollBar::handle:vertical {{
    background: rgba(255, 255, 255, 0.18);
    border-radius: 3px;
    min-height: 24px;
}}
#DanmakuBody QScrollBar::add-line:vertical, #DanmakuBody QScrollBar::sub-line:vertical,
#DanmakuBody QScrollBar::add-page:vertical, #DanmakuBody QScrollBar::sub-page:vertical {{
    background: transparent;
    height: 0;
}}
#DanmakuBar {{
    background: rgba(10, 11, 13, 0.52);
    border-top: 1px solid rgba(255, 255, 255, 0.06);
    border-bottom-left-radius: 10px;
    border-bottom-right-radius: 10px;
}}
#DanmakuBarLabel {{
    color: {TEXT3};
    font-size: {FONT_CAPTION}px;
}}
#DanmakuBarValue {{
    color: {TEXT2};
    font-size: {FONT_CAPTION}px;
}}
#PauseOverlay {{
    background: rgba(26, 29, 35, 0.92);
}}

/* ---------- 关注列表的封面卡片 ---------- */
#NavThumb {{
    background: transparent;
}}
#NavThumbCover {{
    background: rgba(18, 20, 25, 0.82);
    color: {cover_text};
    font-size: {FONT_CAPTION}px;
    border-radius: 6px;
}}
#NavThumbVideo {{
    background: #000000;
}}
#NavPreviewPopup {{
    background: {CONTENT};
    border: 2px solid {ACCENT};
    border-radius: 7px;
}}
#NavPreviewPopupVideo {{
    background: {TILE_BG};
}}
#NavThumbHint {{
    background: rgba(10, 11, 13, 0.66);
    color: {hint_text};
    font-size: {FONT_CAPTION}px;
    border-radius: 6px;
}}
#NavThumbFace {{
    border-radius: 14px;          /* 没头像时的字母底色也保持圆形 */
}}
#PauseOverlay QLabel {{
    color: {TEXT1};
    font-size: {FONT_CONTROL}px;
    font-weight: 600;
    letter-spacing: 1px;
}}

/* 弹出菜单 */
QListWidget#FollowList, QListWidget#BlockedUsersList {{
    background: {CONTENT};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MD}px;
    padding: 4px;
    outline: none;
}}
QListWidget#FollowList::item, QListWidget#BlockedUsersList::item {{
    padding: 6px 4px;
    border-radius: {RADIUS_SM + 2}px;
    color: {TEXT2};
}}
QListWidget#FollowList::item:hover, QListWidget#BlockedUsersList::item:hover {{
    background: {CONTENT_HOVER};
    color: {TEXT1};
}}
QListWidget#FollowList::item:selected, QListWidget#BlockedUsersList::item:selected {{
    background: {ACCENT_SOFT};
    color: {ACCENT};
}}
QListWidget#FollowList::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {BORDER_STRONG};
    background: {CONTENT_HOVER};
    margin-right: 6px;
}}
QListWidget#FollowList::indicator:hover {{
    border: 1px solid {ACCENT};
}}
QListWidget#FollowList::indicator:checked {{
    background: {ACCENT};
    border: 1px solid {ACCENT};
}}
#EmptyHint {{
    color: {TEXT3};
    font-size: {FONT_BODY}px;
    line-height: 24px;
}}
#NavCheck::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {BORDER_STRONG};
    background: {CONTENT};
}}
#NavCheck::indicator:checked {{
    background: {ACCENT};
    border: 1px solid {ACCENT};
}}

QMenu {{
    background: {ELEVATED};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_MENU}px;
    padding: 5px;
}}
QMenu::item {{
    padding: 8px 24px 8px 16px;
    border-radius: 8px;
    color: {TEXT1};
}}
QMenu::item:selected {{
    background: rgba(131, 131, 145, 0.18);
    color: {TEXT1};
}}
QMenu::item:disabled {{color: {TEXT4};}}
QMenu[inputMenu="true"]::item {{
    padding: 8px 12px;
}}
QMenu[inputMenu="true"]::item:disabled {{
    color: {TEXT4};
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER};
    margin: 4px 8px;
}}

/* ---------- 滚动条 ---------- */
QScrollArea, QScrollArea > QWidget > QWidget {{
    background: transparent;
    border: none;
}}
QScrollBar:vertical, #NotificationCenter QScrollBar:vertical {{
    background: transparent;
    width: {SCROLLBAR_SIZE}px;
    margin: 2px 0;
}}
QScrollBar::handle:vertical, #NotificationCenter QScrollBar::handle:vertical {{
    background: rgba(131, 131, 145, 0.35);
    border-radius: 4px;
    min-height: 32px;
}}
QScrollBar::handle:vertical:hover, #NotificationCenter QScrollBar::handle:vertical:hover {{
    background: rgba(131, 131, 145, 0.55);
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical,
#NotificationCenter QScrollBar::add-line:vertical, #NotificationCenter QScrollBar::sub-line:vertical,
#NotificationCenter QScrollBar::add-page:vertical, #NotificationCenter QScrollBar::sub-page:vertical {{
    background: none;
    height: 0;
}}
/* ---------- 滚动条：横向 ----------
   竖屏顶部横栏的横向卡片条靠它滚。样式和上面的竖向条一一对应（同一组颜色、
   同粗、同样去掉两端箭头），否则会掉回系统原生那条灰底带箭头的滚动条。 */
QScrollBar:horizontal {{
    background: transparent;
    height: {SCROLLBAR_SIZE}px;
    margin: 0 2px;
}}
QScrollBar::handle:horizontal {{
    background: rgba(131, 131, 145, 0.35);
    border-radius: 4px;
    min-width: 32px;
}}
QScrollBar::handle:horizontal:hover {{
    background: rgba(131, 131, 145, 0.55);
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: none;
    width: 0;
}}
"""
    if palette_roles:
        style += '''
        #BadgeOff[appearanceLight="true"] {background: rgba(16, 20, 28, 0.78); color: #F1F2F5; border: 1px solid rgba(255, 255, 255, 0.16);}
        #NavThumbCover[appearanceLight="true"], #NavThumbHint[appearanceLight="true"] {color: #F1F2F5;}
        '''
    if _light and not palette_roles:
        style += '#BadgeOff {border: 1px solid rgba(255, 255, 255, 0.16);}'
        style += """
        #PrimaryButton {color: #FFFFFF;}
        #PrimaryButton[addRoom="true"] {background: #FB7299; color: #202630;}
        #PrimaryButton[addRoom="true"]:hover {background: #FC87A8;}
        #PrimaryButton[addRoom="true"]:pressed {background: #EC6089;}
        #WallGrid {background: #E6EBF2;}
        #Tile, #Tile[empty="true"] {background: #FFFFFF; border: 1px solid #BCC8D8; border-radius: 10px;}
        #Tile:hover {border-color: #95A7BE;}
        #DanmakuPanel, #TileVideo {background: #FFFFFF;}
        #TileCtrl {background: #F7F9FC; color: #202630; border: 1px solid #D7DDE7;}
        #TileCtrl:hover, #TileCtrl[hovered="true"] {background: #E7EFF7; color: #007BA8;}
        #TileBottom {background: #F0F3F8; border: none; border-top: 1px solid #D7DDE7; border-top-left-radius: 0; border-top-right-radius: 0; border-bottom-left-radius: 9px; border-bottom-right-radius: 9px;}
        #TileBottom #TileCtrl {background: transparent; color: #4A5565; border: none;}
        #TileBottom #TileCtrl:hover, #TileBottom #TileCtrl[hovered="true"] {background: #E7EFF7; color: #007BA8;}
        #TileBottom #TileCtrl:checked {background: #DDF3FB; color: #007BA8;}
        #TileBottom QLabel {color: #4A5565;}
        #TileBottom #TileCtrl[recording="true"] {color: #E5484D;}
        #TileBottom #TileToggle {background: transparent; color: #4A5565;}
        #TileBottom #TileToggle:hover {background: #E7EFF7; color: #007BA8;}
        #TilePlaceholder {color: #4A5565;}
        #NavThumbCover, #NavThumbHint, #PauseOverlay QLabel {color: #F1F2F5;}
        #DanmakuHeader {background: #EBEEF3; border-bottom: 1px solid #D7DDE7;}
        #DanmakuBar {background: #EBEEF3; border-top: 1px solid #D7DDE7;}
        #DanmakuBody QScrollBar::handle:vertical {background: #BCC6D5;}
        """
    from .continuous_corners import stylesheet
    from .settings_material import control_stylesheet
    return stylesheet(style + control_stylesheet() + TILE_FULLSCREEN_STYLE + FULLSCREEN_BAR_STYLE
                      + WALL_TILE_SEAMLESS_STYLE + WALL_BAR_SEAMLESS_STYLE + WALL_PANE_SEAMLESS_STYLE,
                      application=True)
