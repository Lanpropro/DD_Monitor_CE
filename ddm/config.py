"""配置读写。

状态（关注了哪些房间、画面墙上有哪些、每格的静音/音量/画质、界面状态）
写在数据目录的 utils/config.json。安装版使用用户目录，便携版默认保存在程序旁。
"""
import io
from copy import deepcopy
import json
import os
import shutil
import sys

from .data_paths import ensure_directory
from .wall_replay_settings import DEFAULT_SPEEDS

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if getattr(sys, "frozen", False):
    # Resources stay beside the executable; initialize_paths selects user data separately.
    REPO = os.path.dirname(os.path.abspath(sys.executable))
CONFIG_PATH = os.path.join(REPO, "utils", "config.json")
DATA_ROOT = None
DATA_MIGRATION_ERROR = ''


def data_root():
    return DATA_ROOT or REPO


def initialize_paths():
    global DATA_ROOT, CONFIG_PATH, DATA_MIGRATION_ERROR
    if os.environ.get('DDM_NO_SAVE'):
        return
    from .data_paths import resolve, writable
    root, migration_error = resolve(REPO)
    directory = root / 'utils'
    ensure_directory(directory)
    if not writable(directory):
        raise PermissionError(f'当前用户无法写入配置目录：{directory}。'
                              '请检查 Windows 文件夹权限，确认当前登录用户可以写入后再启动。')
    DATA_MIGRATION_ERROR = migration_error
    DATA_ROOT = str(root)
    CONFIG_PATH = os.path.join(DATA_ROOT, 'utils', 'config.json')


DEFAULT_VOLUME = 40

# 全局设置默认值（设置菜单里可改，存在配置文件的 settings 段）
from .settings_material import DEFAULTS as MATERIAL_DEFAULTS
from .appearance_preferences import DEFAULTS as APPEARANCE_DEFAULTS
from .app_icon import DEFAULT_STYLE as DEFAULT_APP_ICON_STYLE
from .shortcut_actions import DEFAULT_HOVER_WHEEL_VOLUME_STEP, DEFAULT_WHEEL_VOLUME_STEP
from .super_chat_model import (
    DEFAULT_COLLAPSE_DELAY, DEFAULT_DRAWER_COLUMNS, DEFAULT_DRAWER_COLUMN_WIDTH, DEFAULT_DRAWER_ENTRY_LIMIT,
)

DEFAULT_SETTINGS = {
    **MATERIAL_DEFAULTS,
    **APPEARANCE_DEFAULTS,
    "settings_wheel_speed": 1,
    "tile_context_menu": None,
    "screenshot_dir": "",
    "screenshot_clipboard": False,
    "screenshot_save_file": True,
    "tray_context_menu": None,
    "input_context_menu": None,
    "tray_preview_audio": False,
    "native_crash_dump": False,
    "close_behavior": "ask",  # 首次关闭时选择，可记住隐藏到托盘或退出。
    "tray_pause_playback": True,
    "appearance_mode": "dark",
    "app_icon_style": DEFAULT_APP_ICON_STYLE,
    "feature_marks": {},
    "skin_background": "",
    "skin_sidebar": True,
    "skin_video_enabled": True,
    "skin_video_mode": "compat",
    "skin_mask": 35,
    "skin_mask_enabled": True,
    "skin_parts": {},
    "skin_package_owner": "",
    "skin_background_override": False,
    "skin_mask_override": False,
    "skin_sidebar_override": False,
    "auto_update": False,     # 后台检查本体新版，用户确认下载与安装
    "plugin_preview_updates": False,
    "poll_minutes": 1,        # 关注列表直播状态轮询间隔（分钟）
    "auto_quality": True,     # 新拖入的直播按主副画面分别选择起播画质
    "entry_quality": "platform",
    "main_entry_quality": 0,
    "secondary_entry_quality": 720,
    "freeze_watch": True,     # 画面卡死检测（可能对静止画面误报）
    #: 选项定义见 DECODE_MODES；默认自动，兼容已有配置。
    "decode_mode": "auto",
    #: B 站直播流的编码方式。H.264 兼容性最好（默认）；HEVC 同画质码率约省一半；
    #: AV1 使用 HLS 通道，由 libmpv 原生播放。
    "bili_codec": "avc",
    "bili_viewing_report": False,
    "bili_viewing_scope": "main",
    "bili_viewing_stop_at_limit": True,
    "bili_viewing_order": "wall",
    "bili_viewing_strategy": "single",
    "bili_viewing_priority": [],
    "default_muted": True,    # 只用于新建格子；已有格子换主播沿用自己的静音状态
    "fullscreen_solo_audio": True,  # 全屏独占声音，退出恢复原静音状态
    "fullscreen_auto_hide_controls": True,  # 鼠标静止后向下收起全屏底栏
    "fullscreen_close_action": "close_room",
    "windowed_transparent_controls": False,
    "windowed_auto_hide_controls": False,
    "keep_screen_awake": False,
    "wall_seamless": False,
    "wall_outer_seamless": False,
    "in_tile_replacement": True,
    "follow_dropped_room": False,
    "video_fit": False,
    "inherit_custom_grid_layout": False,
    "show_custom_grid_drag_dashes": True,
    "free_layout_zoom_keep_ratio": True,
    "pane_danmaku_follows_room": True,
    "default_volume": DEFAULT_VOLUME,
    "streamer_defaults": {},
    "streamer_defaults_merge_identical": False,
    "audio_follows_room": False,
    "danmaku_follows_room": False,
    "hover_wheel_volume": False,
    "hover_wheel_volume_step": DEFAULT_HOVER_WHEEL_VOLUME_STEP,
    "wheel_volume_step": DEFAULT_WHEEL_VOLUME_STEP,
    "volume_normalization": False,  # 播放时减小不同直播间与片段的音量差异。
    "bili_live_catchup": False,
    "bili_smooth_switch": True,
    "replay_speeds": DEFAULT_SPEEDS,
    "volume_normalization_curve": None,  # 缺省使用平缓时间响应；编辑后保存独立参数。
    "sidebar_card_mode": True,  # 关注列表用大封面卡片；关闭后恢复头像 + 文字列表
    "sidebar_auto_compact": True,  # 关注较多时自动切换为头像 + 文字列表
    "sidebar_compact_threshold": 18,  # 自动切换紧凑列表的关注数量
    "sidebar_compact_background": True,  # 紧凑关注卡片显示主播背景图
    "folder_collapse_mode": "all",  # 全部展开后再次点击时，收起全部或仅还原此前收起的文件夹。
    "preview_on_hover": True,   # 鼠标停在关注列表的直播上 0.5 秒，缩略图里播静音预览
    "sidebar_platform_logos": True,
    "sidebar_bilibili_logo": True,
    "live_alert": True,         # 启动状态读取完成后的开播：顶部提示与关注栏动效
    "notifications_enabled": True,  # 浮动通知总开关；关闭后仍保留通知中心历史
    "notice_hide_fullscreen": False,
    "notice_windows_recording": False,
    "bili_activity_alerts": False,
    "notice_banner_enabled": True,
    "notice_banner_blur": 16,
    "notice_persist_updates": True,
    "notice_persist_pinned_live": True,
    "notice_persist_live": False,
    "notice_persist_warning": False,
    "notice_persist_info": False,
    #: 录制功能总开关。关掉之后：
    #:   1) 每格底栏不再有「● 录制」按钮，右键菜单里也没有开始/停止录制；
    #:   2) 正在录制的会话会**正常收尾并导出**（已经录到的部分不丢）；
    #:   3) 录制参数（保存目录 / 格式 / 编码 / 码率 / 帧率 / 警戒线 / 锁定原画）置灰。
    #: 即时回放是**另一个开关**（recording_replay_enabled），两者互不影响。
    "recording_enabled": True,
    "recording_dir": "",         # 留空时按程序位置选择默认目录
    "recording_format": "mp4",
    "recording_codec": "copy",    # 不重编码；选 h264 时才使用码率/帧率
    #: 重编码时用哪个编码器：auto 优先显卡、不可用回退 CPU；也可以手动指定。
    "recording_encoder": "auto",
    "recording_bitrate": 6000,    # kbps
    "recording_fps": 30,
    "recording_segment_enabled": True,
    "recording_name_template": "",
    "recording_segment_size_mb": 0,
    "recording_segment_by_title": False,
    "recording_skip_title": "",
    "recording_danmaku_xml": False,
    "recording_segment_minutes": 60,  # 自动保存为独立文件的时长（分钟）
    "recording_replay_minutes": 3,
    "recording_replay_storage": "ram",
    "recording_replay_memory_mb": 700,  # 每个窗口共享的压缩媒体预算，另有播放器和在途读写开销
    "recording_replay_fullscreen": True,
    #: 即时回放（右键「保存最近 N 分钟」）总开关。关掉之后：
    #:   1) 停止即时缓存，侧栏选择的直播回放继续工作；
    #:   2) 右键菜单里不再出现「保存最近约 N 分钟」；
    #:   3) 结束录制时不再顺手存一份回放。
    #: 录制本身不受影响，照常写完整文件。
    "recording_replay_enabled": True,
    "recording_replay_save_on_stop": True,
    #: 即时回放缓存的启动方式：手动开启或随直播自动开启，录制均提供回放。
    #:   "all"      —— 所有播放中的格子都开缓存，随时都能回放。
    #:   "recorded" —— 手动开启（默认）：控制栏或右键可独立开启缓存，录制时自动提供回放。
    #:                 手动开启直接取当前画质；录制与回放共用分段。
    #: 缓存是**临时**的：没点「保存」的话，这一格停播/下播/关软件时就把分段清掉，
    #: 不会在保存目录里留下垃圾。
    #:
    #: RAM 模式复用播放器，磁盘模式为每个纯缓存额外拉流。
    "recording_replay_scope": "recorded",
    #: 自动缓存格子上限，0 表示不限制。手动选择和临时全屏独立。
    "recording_replay_max_tiles": 3,
    "recording_min_free_mb": 2048,
    "recording_lock_quality": True,  # 录制期间锁定原画，结束后恢复画质
    "danmaku_font": "",       # 空 = 弹幕栏使用微软雅黑 UI，画面弹幕使用内置思源黑体
    "danmaku_font_size": 13,  # 弹幕字号（面板上也能拖滑块实时改）
    "danmaku_font_slider_visible": False,
    "danmaku_show_guard_badges": True,
    "danmaku_obs_capture": False,
    "danmaku_emoticon_scale": 100,
    "danmaku_official_emoticon_scale": 100,
    "danmaku_emoticon_scales_linked": True,
    "danmaku_mix_show_avatar": True,
    "danmaku_mix_color_names": True,
    "danmaku_float_reuse_cell": False,
    "danmaku_float_keep_video_slots": False,
    "danmaku_float_glass_enabled": False,
    "danmaku_float_glass_opacity": 75,
    "danmaku_float_send_bar": False,
    "danmaku_drag_unlinked_swap": False,
    "danmaku_drag_linked_swap": False,
    "danmaku_max_blocks": 3000,  # 弹幕最多留多少条（超了就从最早的开始丢）
    "danmaku_retention_version": 1,  # 旧版默认 300 条的一次性升级标记
    "danmaku_block_words": [],  # 屏蔽词：弹幕里包含这些词就不显示
    "danmaku_blocked_users": [],  # 本体统一屏蔽：{platform, uid, uname}，无ID时按昵称匹配
    "bili_auto_wear_medal": False,
    "bili_danmaku_history_enabled": True,
    "bili_danmaku_history_count": 20,
    "bili_danmaku_history_divider": True,
    "bili_danmaku_levels": {},
    "bili_danmaku_focus": {},
    "video_danmaku_size": 28,
    "video_danmaku_speed": 100,
    "video_danmaku_opacity": 80,
    "video_danmaku_color_mode": "original",
    "video_danmaku_color": "#ffffff",
    "super_chat_enabled": True,
    "super_chat_drawer_enabled": True,
    "super_chat_drawer_keep_expired_only_open": False,
    "super_chat_drawer_columns": DEFAULT_DRAWER_COLUMNS,
    "super_chat_drawer_column_width": DEFAULT_DRAWER_COLUMN_WIDTH,
    "super_chat_drawer_entry_limit": DEFAULT_DRAWER_ENTRY_LIMIT,
    "super_chat_duration_overrides": {},
    "super_chat_opacity": 80,
    "super_chat_collapse_delay": DEFAULT_COLLAPSE_DELAY,
    "super_chat_scale": 100,
    "super_chat_scale_with_video": False,
    "super_chat_scale_strength": 35,
    "super_chat_scale_curve": None,
    "super_chat_position": None,
    "super_chat_panel_position": None,
    "super_chat_position_sync": True,
    "video_danmaku_area": 50,
    "video_danmaku_scale": True,
    "video_danmaku_scale_strength": 35,
    "video_danmaku_scale_curve": None,
    "video_danmaku_outline_width": 0,
}

STATE_VERSION = 1

FLOAT_GLASS_KEYS = {'danmaku_float_glass_enabled', 'danmaku_float_glass_opacity'}
DANMAKU_EMOTICON_SCALE_KEYS = ('danmaku_emoticon_scale', 'danmaku_official_emoticon_scale')
DANMAKU_EMOTICON_SCALE_RANGE = (25, 400)
BILI_DANMAKU_HISTORY_COUNTS = (10, 20, 30, 0)  # 0 表示接口返回的全部记录


def bili_danmaku_history_count(settings):
    count = settings.get('bili_danmaku_history_count')
    if type(count) is int and count in BILI_DANMAKU_HISTORY_COUNTS:
        return count
    return DEFAULT_SETTINGS['bili_danmaku_history_count']


def danmaku_emoticon_scale_values(settings):
    low, high = DANMAKU_EMOTICON_SCALE_RANGE
    scales = []
    for key in DANMAKU_EMOTICON_SCALE_KEYS:
        value = settings.get(key)
        scales.append(max(low, min(high, value)) if type(value) is int else DEFAULT_SETTINGS[key])
    return tuple(scales)


def danmaku_emoticon_scales(settings):
    general, emoji = danmaku_emoticon_scale_values(settings)
    if settings.get('danmaku_emoticon_scales_linked', True) is True:
        emoji = general
    return general, emoji


def danmaku_float_material(settings):
    enabled = settings.get('danmaku_float_glass_enabled') is True
    opacity = settings.get('danmaku_float_glass_opacity')
    if type(opacity) is not int:
        opacity = DEFAULT_SETTINGS['danmaku_float_glass_opacity']
    return enabled, max(0, min(100, opacity))


VIDEO_DANMAKU_SETTING_KEYS = ('danmaku_font', *(
    key for key in DEFAULT_SETTINGS if key.startswith('video_danmaku_')))


def video_danmaku_overrides(values):
    if not isinstance(values, dict):
        return None
    return {key: values.get(key, DEFAULT_SETTINGS[key]) for key in VIDEO_DANMAKU_SETTING_KEYS}


DECODE_MODES = (
    ("自动解码（推荐）", "auto"),
    ("兼容硬解（回传内存）", "d3d11va-copy"),
    ("软件解码（CPU）", "none"),
    ("D3D11VA 显卡解码", "d3d11va"),
    ("DXVA2 显卡解码（旧设备）", "dxva2"),
)
DECODE_LABELS = {value: label for label, value in DECODE_MODES}
DECODE_HWDEC = {value: "no" if value == "none" else value for _, value in DECODE_MODES}
DECODE_HINTS = {
    "auto": "优先使用可用的显卡解码方式；不可用或解码异常时回退 CPU。多窗观看推荐使用。",
    "d3d11va-copy": "显卡解码后回传系统内存再显示，可排查黑屏或画面互操作问题；CPU、内存与传输开销较高。",
    "none": "由 CPU 解码，显卡仍负责画面显示；适合硬解异常或显卡不支持该编码时使用。",
    "d3d11va": "手动指定 Windows D3D11VA 硬解；解码异常时回退 CPU。通常优先使用自动。",
    "dxva2": "旧设备的手动兼容选项；部分驱动可能出现颜色异常，正常播放优先使用自动。",
}
CODEC_SETTING_VALUES = {"bili_codec": ("avc", "hevc", "av1"),
                        "decode_mode": tuple(DECODE_LABELS)}


def codec_overrides(values) -> dict:
    if not isinstance(values, dict):
        return {}
    return {key: values[key] for key, choices in CODEC_SETTING_VALUES.items()
            if values.get(key) in choices}


def codec_settings(settings: dict, overrides=None) -> dict:
    values = {key: DEFAULT_SETTINGS[key] for key in CODEC_SETTING_VALUES}
    if "decode_mode" not in settings and settings.get("hw_decode") is False:
        values["decode_mode"] = "none"
    return {**values, **codec_overrides(settings), **codec_overrides(overrides)}


def _read_json(path: str) -> dict:
    try:
        with io.open(path, "r", encoding="utf-8", errors="ignore") as handle:
            return json.loads(handle.read()) or {}
    except Exception as error:  # noqa: BLE001
        print(f"配置读取失败 {path}: {error}")
        return {}


from .room_configuration import (_unique, sync_platform_rooms, build_rooms, room_danmaku_switches)


def load() -> dict:
    """读取配置；没有配置文件就是全新的空状态。"""
    if os.path.isfile(CONFIG_PATH):
        state = _read_json(CONFIG_PATH)
        if state.get("version"):
            return state
    backup = CONFIG_PATH + ".bak"
    if os.path.isfile(backup):          # 主配置坏了就回退到上一次的备份
        state = _read_json(backup)
        if state.get("version"):
            print(f"主配置不可用，已回退到备份 {backup}")
            return state
    return {}


def save(state: dict, *, raise_errors=False) -> None:
    if os.environ.get("DDM_NO_SAVE"):   # 自检/预览脚本用这个开关，避免动到真实配置
        return
    try:
        ensure_directory(os.path.dirname(CONFIG_PATH))
        if os.path.isfile(CONFIG_PATH):
            shutil.copyfile(CONFIG_PATH, CONFIG_PATH + ".bak")   # 先留一份上一次的配置
        with io.open(CONFIG_PATH, "w", encoding="utf-8", errors="ignore") as handle:
            handle.write(json.dumps(state, ensure_ascii=False, indent=2))
    except Exception as error:  # noqa: BLE001
        print(f"配置写入失败: {error}")
        if raise_errors:
            raise
