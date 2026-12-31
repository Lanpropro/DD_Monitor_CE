"""Each scene has an owner and a concrete software entry point."""
import csv
from pathlib import Path
from typing import NamedTuple

SCENES = {
    'folder-name': ('添加与关注', '文件夹名称输入', '关注列表 › 新建文件夹', 'folder_icons.py', 'following'),
    'reset-action': ('系统与设置', '恢复默认快捷键', '设置 › 快捷键 › 恢复', 'settings_shortcuts.py', 'settings_sample'),
    'collapse': ('设置页', '全部展开后的收起方式', '关注与监控 › 关注列表', 'settings_general.py', 'settings'),
    'interval': ('设置页', '关注列表刷新间隔', '关注与监控 › 关注列表', 'settings_general.py', 'settings'),
    'preview': ('设置页', '关注栏直播预览', '关注与监控 › 关注卡片与预览', 'settings_general.py', 'settings'),
    'initial-volume': ('设置页', '新建格子的初始音量', '播放与声音 › 默认声音', 'settings_general.py', 'settings'),
    'codec': ('设置页', '直播源格式', '播放与声音 › 播放与解码', 'settings_codec_editor.py', 'settings'),
    'decoder': ('设置页', '本机解码方式', '播放与声音 › 播放与解码', 'settings_codec_editor.py', 'settings'),
    'theme': ('设置页', '界面主题', '外观 › 主题', 'settings_appearance.py', 'settings'),
    'palette': ('设置页', '主题色', '外观 › 主题', 'settings_theme_editor.py', 'settings'),
    'pause': ('播放格', '暂停／继续', '底部信息条', 'tile_widgets.py', 'tile'),
    'volume': ('播放格', '格子音量', '底部信息条 · 宽格子', 'tile_widgets.py', 'tile'),
    'danmaku': ('播放格', '画面弹幕／观看设置', '底部信息条', 'tile_widgets.py', 'tile'),
    'record': ('播放格', '录制', '底部信息条', 'tile_widgets.py', 'tile'),
    'lucide-bar': ('播放格', 'Lucide 控制栏图标', '底部信息条与右上角 › 原版对照', 'lucide_bar.py', 'prototype'),
    'capture-entry': ('播放格', '录制与即时回放', '底部信息条 › 单入口与保存片段', 'capture_entry.py', 'prototype'),
    'fullscreen': ('播放格', '全屏', '底部信息条', 'tile_widgets.py', 'tile'),
    'quality': ('播放格', '画质', '悬停时 · 右上角', 'tile_widgets.py', 'tile'),
    'reconnect': ('播放格', '重新连接', '悬停时 · 右上角', 'tile_widgets.py', 'tile'),
    'close': ('播放格', '关闭这一路', '悬停时 · 右上角', 'tile_widgets.py', 'tile'),
    'cache-action': ('设置与工具', '刷新统计', '数据与存储 › 图片缓存', 'cache_settings.py', 'extra'),
    'update-progress': ('设置与工具', '下载进度', '软件更新 › 下载', 'update_progress_ui.py', 'extra'),
    'loading-placeholder': ('图标与通用控件', '页面加载提示', '独立示例，尚未接入业务页', 'ui/progress.py', 'extra'),
    'plugin-disclosure': ('设置与工具', '插件详情展开条', '插件 › 插件商店', 'plugin_store_ui.py', 'extra'),
    'danmaku-font': ('设置与工具', '弹幕字体', '弹幕 › 弹幕字体与记录', 'settings_danmaku.py', 'extra'),
    'danmaku-color': ('设置与工具', '弹幕颜色', '播放格 › 弹幕观看设置', 'ui/color_dialog.py', 'extra'),
    'scale-curve': ('设置与工具', '弹幕缩放曲线', '弹幕 › 画面弹幕缩放', 'ui/scale_curve.py', 'extra'),
    'plugin-tabs': ('设置与工具', '插件页签', '插件 › 已安装／插件商店', 'settings_plugins.py', 'extra'),
    'settings-nav': ('设置与工具', '设置分类与页头', '设置 › 左侧分类', 'settings_navigation.py', 'extra'),
    'sidebar-toggle': ('关注与导航', '收起／展开关注栏', '关注栏 › 顶部', 'playback_controls.py', 'sidebar'),
    'sidebar-filter': ('关注与导航', '关注直播筛选', '关注栏 › 全部／直播中', 'sidebar_navigation.py', 'sidebar'),
    'sidebar-multi': ('关注与导航', '多选管理按钮', '关注栏 › 工具栏', 'sidebar_widgets.py', 'sidebar'),
    'avatar-strip': ('关注与导航', '关注头像条', '竖屏关注栏 › 收起后的头像条', 'avatar_widgets.py', 'extra'),
    'sidebar-menu': ('关注与导航', '关注管理菜单', '关注栏 › 关注管理', 'sidebar_navigation.py', 'sidebar'),
    'elided-title': ('关注与导航', '长标题省略', '插件商店 › 插件名称', 'plugin_store_ui.py', 'extra'),
    'room-search': ('添加与关注', '关注搜索框', '关注栏 › 搜索主播／房间号／标题', 'sidebar_widgets.py', 'sidebar'),
    'room-add': ('添加与关注', '批量添加直播间', '关注栏 › 添加与导入', 'room_add_panel.py', 'following'),
    'replace-room': ('添加与关注', '格内替换', '画面墙 › 替换直播间', 'room_add_panel.py', 'following'),
    'room-picker': ('添加与关注', '关注直播间选择器', '添加直播间 › 从关注列表选择', 'room_add_followed.py', 'following'),
    'follow-import': ('添加与关注', '导入关注列表', '添加与导入 › 导入关注', 'follow_import_ui.py', 'following'),
    'follow-card': ('添加与关注', '关注卡片多选', '关注列表 › 多选管理', 'sidebar_item.py', 'following'),
    'folder-head': ('添加与关注', '关注文件夹标题', '关注列表 › 文件夹', 'sidebar_folders.py', 'following'),
    'folder-edit': ('添加与关注', '文件夹名称与图标', '关注列表 › 新建／编辑文件夹', 'folder_icons.py', 'following'),
    'function-hub': ('添加与关注', '功能中心', '侧栏 › 功能中心', 'workspace_controls.py', 'following'),
    'account-menu': ('添加与关注', '账号行与账号菜单', '关注栏底部 › 账号', 'account_widgets.py', 'following'),
    'smart-folder': ('添加与关注', '智能分组规则', '关注管理 › 新建智能文件夹', 'sidebar_folders.py', 'extensions'),
    'account-platform': ('添加与关注', '登录平台选择', '关注栏 › 登录', 'follow_import_ui.py', 'extensions'),
    'drawing': ('画面墙与播放', '绘制工具', '自由布局 › 网格工具', 'free_layout_tools.py', 'extensions'),
    'replay-panel': ('画面墙与播放', '直播回放', '功能中心 › 直播回放', 'wall_replay_dialog.py', 'extensions'),
    'tile-bar': ('画面墙与播放', '全屏控制栏', '播放格 › 全屏', 'tile_widgets.py', 'extensions'),
    'layout-picker': ('画面墙与播放', '画面墙布局预设', '画面墙 › 布局预设', 'layout_picker.py', 'playback'),
    'room-preset': ('画面墙与播放', '保存直播间组合', '布局预设 › 我的组合', 'room_presets_ui.py', 'playback'),
    'wall-remove': ('画面墙与播放', '移除画面选择', '画面墙 › 清空画面墙', 'wall_removal.py', 'playback'),
    'wall-quick': ('画面墙与播放', '画面墙全局设置', '画面墙 › 全局设置', 'wall_quick_settings.py', 'playback'),
    'pip-composer': ('画面墙与播放', '画中画组合预览', '画中画 › 选择画面组合', 'pip_preview.py', 'playback'),
    'pip-tools': ('画面墙与播放', '画中画工具栏', '画中画 › 悬停工具栏', 'pip_window.py', 'playback'),
    'pip-audio': ('画面墙与播放', '画中画单路音量', '画中画 › 多路音量', 'picture_in_picture_audio.py', 'playback'),
    'volume-popup': ('画面墙与播放', '窄格音量浮层', '播放格 › 窄幅底栏', 'playback_controls.py', 'playback'),
    'stream-state': ('画面墙与播放', '连接与播放状态', '播放格 › 画面叠层', 'playback_badges.py', 'playback'),
    'stream-info': ('画面墙与播放', '直播流信息', '播放格 › 右键菜单', 'stream_info.py', 'playback'),
    'caption-tools': ('画面墙与播放', '字幕浮动工具栏', '播放格 › 字幕位置工具', 'caption_toolbar.py', 'playback'),
    'danmaku-panel': ('画面墙与播放', '弹幕格消息与工具', '画面墙 › 弹幕格', 'danmaku_widgets.py', 'playback'),
    'super-chat': ('画面墙与播放', '醒目留言卡片', '弹幕格 › 醒目留言', 'super_chat_widgets.py', 'playback'),
    'danmaku-source': ('画面墙与播放', '弹幕来源选择', '弹幕格 › 关联画面', 'pane_danmaku.py', 'extensions'),
    'comment-actions': ('画面墙与播放', '单条弹幕工具条', '弹幕消息 › 点击', 'danmaku_actions.py', 'extensions'),
    'danmaku-float': ('画面墙与播放', '弹幕浮窗与收回', '弹幕格 › 浮动窗口', 'danmaku_float_window.py', 'extensions'),
    'caption-placement': ('画面墙与播放', '字幕位置与大小', '字幕工具 › 宿主位置预览', 'caption_preview.py', 'extensions'),
    'shortcut-edit': ('系统与设置', '快捷键录入', '设置 › 快捷键', 'settings_shortcuts.py', 'settings_sample'),
    'monitor-panel': ('系统与设置', '主播监控', '功能中心 › 主播监控', 'streamer_monitor_panel.py', 'extensions'),
    'appearance-page': ('系统与设置', '外观与视觉效果', '设置 › 外观', 'dialogs.py', 'settings_sample'),
    'settings-caption': ('系统与设置', '设置窗口标题栏', '设置 › 窗口顶部', 'settings_window.py', 'settings_sample'),
    'close-choice': ('系统与设置', '关窗去向选择', '主窗口 › 关闭', 'system_tray.py', 'system'),
    'cache-pie': ('系统与设置', '缓存分类环图', '数据与存储 › 图片缓存', 'cache_settings.py', 'system'),
    'skin-library': ('系统与设置', '本地背景图库', '外观 › 背景素材', 'skin_gallery.py', 'system'),
    'blocked-users': ('系统与设置', '屏蔽用户列表', '弹幕 › 屏蔽用户', 'settings_danmaku_blocking.py', 'settings_sample'),
    'audio-response': ('系统与设置', '音量均衡响应图', '播放与声音 › 音量均衡', 'audio_normalization_ui.py', 'settings_sample'),
    'menu-order': ('系统与设置', '右键菜单顺序', '菜单管理 › 播放格菜单', 'tile_menu.py', 'settings_sample'),
    'notices': ('系统与设置', '通知中心与未读', '侧栏 › 通知', 'notification_center.py', 'system'),
    'update-notice': ('系统与设置', '版本更新提示', '画面墙 › 更新提醒', 'update_notice.py', 'system'),
    'tray-layout': ('系统与设置', '托盘布局示意', '托盘菜单 › 布局预览', 'tray_preview.py', 'system'),
    'record-path': ('系统与设置', '录制保存目录', '设置 › 录制', 'settings_recording.py', 'system'),
    'diagnostic-form': ('系统与设置', '诊断图片与导出', '设置 › 诊断与反馈', 'settings_diagnostics.py', 'system'),
    'plugin-remove': ('系统与设置', '删除插件确认', '设置 › 已安装插件', 'settings_plugins.py', 'system'),
    'theme-editor': ('系统与设置', '主题自定义值', '外观 › 主题', 'settings_theme_editor.py', 'settings_sample'),
    'skin-parts': ('系统与设置', '界面分区预览', '外观 › 界面美化', 'skin_preview.py', 'extensions'),
    'notice-blur': ('系统与设置', '开播通知模糊预览', '通知 › 开播提醒', 'settings_notifications.py', 'extensions'),
    'streamer-profile': ('系统与设置', '主播独立设置卡', '主播设置 › 主播卡片', 'settings_streamer_profiles.py', 'extensions'),
    'startup-notice': ('系统与设置', '首次启动须知', '首次启动 › 用户须知', 'user_notice.py', 'extensions'),
    'settings-material': ('系统与设置', '视觉效果与设置布局', '外观 › 视觉效果', 'settings_material_editor.py', 'settings_sample'),
    'match-launch': ('比赛二路', '比赛二路入口', '功能中心里的入口和固定按钮', 'match_sync', 'match'),
    'match-console': ('比赛二路', '二路播放控制台', '顶栏操作和两路来源列组', 'match_sync', 'match'),
    'match-room': ('比赛二路', '二路来源控制行', '头像、声道、独立播放、弹幕色样、偏移步进和计时器', 'match_sync', 'match'),
    'match-compare': ('比赛二路', '二路画面对照', '主副路对照、对齐状态、放大框选区域和收起', 'match_sync', 'match'),
    'match-float': ('比赛二路', '二路悬浮裁切', '窗口边角和选区、移动、关闭按钮', 'match_sync', 'match'),
    'match-clock': ('比赛二路', '计时器对齐', '两路各自的预览、框选和首帧时间，窗口底部的计算与确认', 'match_sync', 'match'),
    'match-replay': ('比赛二路', '二路回看时间线', '时间刻度、时间输入和返回直播', 'match_sync', 'match'),
    'match-record': ('比赛二路', '二路录制音轨分配', '录制格式和每路 1–6 号音轨矩阵', 'match_sync', 'match'),
    'match-send': ('比赛二路', '二路弹幕发送控制台', '单选目标、平台输入控件、表情礼物和暂存区', 'match_sync', 'match'),
    'match-batch': ('比赛二路', '二路批量发送', '多选目标后的批量输入状态', 'match_sync', 'match'),
    'match-danmaku': ('比赛二路', '二路弹幕观看设置', '区域、透明度、字号、速度、描边和缩放', 'match_sync', 'match'),
    'match-settings': ('比赛二路', '比赛二路设置', '回看预览大小、播放与画质、录制设置', 'match_sync', 'match'),
    'text-buttons': ('图标与通用控件', '文本按钮', 'BewlyCat 刷新提示 › 稍后、刷新全部页面、立即刷新', 'text_buttons.py', 'prototype'),
    'plain-text-buttons': ('图标与通用控件', '纯文本按钮', 'BewlyCat 评论区 › 点击查看、加载全部', 'text_buttons.py', 'prototype'),
    'icons': ('图标与通用控件', '通用图标按钮', '功能栏、设置分类、文件夹与平台', 'sidebar_navigation.py', 'icons'),
}

# key, title, reference, module, preview guidance
BEWLY = {
    'bw-link': ('行内链接', 'ALink · 正文与作者', 'bewly_inputs', '点击或按回车查看本地反馈。修饰键只演示打开方式，不访问网页。'),
    'bw-tag': ('显隐标签开关', 'SettingsToggleTag · 卡片内容', 'bewly_inputs', '点击标签或按空格切换显隐，眼睛图标同步变化。'),
    'bw-choice': ('整行单选卡', 'MomentReportDialog · 举报理由', 'bewly_inputs', '点击整行或用方向键切换单选，仅在试样中生效。'),
    'bw-time': ('时间输入', 'Appearance · 主题时段', 'bewly_dates', '复用录制计划的时分输入。选中时或分后可用方向键调节。'),
    'bw-date': ('日历日期选择', 'DatePicker · 搜索日期', 'bewly_dates', '点击日历、输入日期或按回车确认。Esc 取消，支持今天和清除。'),
    'bw-pages': ('数字分页器', 'Pagination · 搜索结果', 'bewly_inputs', '切换页码可查看加载、首尾禁用与省略号，使用本地示例数据。'),
    'bw-scroll': ('可拖动滚动条', 'FirefoxScrollbar · 长列表', 'bewly_inputs', '拖动滑块、滚轮滚动或点击轨道翻动九成可见高度。'),
    'bw-skeleton': ('骨架屏', 'BangumiCardSkeleton · 加载占位', 'bewly_media', '静态封面和文字占位，按参考保留布局。'),
    'bw-empty': ('插图空状态', 'Empty · 无结果', 'bewly_media', '200 像素宽插图与空状态说明。插图为本地绘制的替代素材。'),
    'bw-watched': ('已看与进度标记', 'VideoWatchedTag · 视频标题', 'bewly_media', '并排对照已观看、已浏览与无标记标题。标签本身不响应点击。'),
    'bw-stats': ('封面角标与统计条', 'VideoCardCover · 视频封面', 'bewly_media', '悬停封面查看预览时隐藏统计条的状态，移出恢复。'),
    'bw-new': ('新内容提示条', 'Moments · 动态更新', 'bewly_inputs', '点击回到最新，加载后可返回上次看到的位置。仅切换示例状态。'),
    'bw-crop': ('竖屏取景位置调节器', 'verticalVideoZoom · 竖屏缩放', 'bewly_media', '拖动右侧取景框或按上下键每次移动 4%。左侧同步显示示例画面。'),
}

for key, (title, reference, module, _) in BEWLY.items():
    SCENES[key] = ('设计试样', title, 'BewlyCat › '+reference, module+'.py', 'prototype')

# Reference key, proposed placement and local trial. No application usage is implied.
CANDIDATES = {
    'candidate-tag': ('bw-tag', '关注卡片 › 显示内容', '点击标签或按空格，分别切换卡片背景、平台图标和开播时长。'),
    'candidate-pages': ('bw-pages', '导入关注 › 批量选择', '切换页码可保留勾选。加载时暂停翻页，不导入任何关注。'),
    'candidate-skeleton': ('bw-skeleton', '关注栏 › 首次加载', '按展开的关注卡片尺寸占位。仅展示加载前的布局，不响应点击。'),
    'candidate-watched': ('bw-watched', '通知与公告 › 历史公告', '按阅读记录展示已查看、已浏览和无标记三种状态。标记不可点击。'),
    'candidate-new': ('bw-new', '弹幕栏 › 查看旧消息', '点提示条跳到最新弹幕，再点一次返回原位置。只使用本地示例。'),
    'candidate-crop': ('bw-crop', '播放格 › 竖屏铺满', '拖动右侧取景框，或按 ↑ ↓ 每次移动 4%。仅改变示例取景，不影响播放或录制。'),
}

MOTION = {
    'collapse':'segment', 'interval':'stepper', 'preview':'switch', 'codec':'segment',
    'theme':'theme', 'palette':'palette', 'pause':'press', 'volume':'press', 'danmaku':'press',
    'reconnect':'reload', 'cache-action':'cache', 'plugin-tabs':'tabs', 'settings-nav':'rail',
    'room-add':'add', 'follow-card':'rows', 'function-hub':'functions', 'layout-picker':'layout',
    'replace-room':'replace', 'monitor-panel':'monitor', 'replay-panel':'replay',
    'tile-bar':'bar', 'drawing':'tools', 'appearance-page':'genie',
    'wall-remove':'remove', 'pip-composer':'pip', 'danmaku-source':'picker', 'super-chat':'sc',
    'notices':'notifications', 'update-notice':'notice', 'settings-caption':'genie',
    'settings-material':'page', 'sidebar-menu':'menu', 'close-choice':'dialog', 'icons':'follow',
}

RELATED = {
    'notices': ('dismiss', 'paper', 'alert'), 'super-chat': ('drawer',),
    'room-add': ('plus',), 'plugin-tabs': ('refresh',),
}


# One row per visual style. Scene keys still identify the exact preview and motion.
STYLES = {
    '选择与输入': {
        '分段选择器': ('collapse', 'codec', 'theme'),
        '下拉选择器': ('decoder',),
        '字体选择器': ('danmaku-font',),
        '开关': ('preview',),
        '数字步进器': ('interval',),
        '数值滑块': ('initial-volume',),
        '颜色选择按钮': ('danmaku-color',),
        '主题色板': ('palette',),
        '搜索框': ('room-search',),
        '快捷键录入框': ('shortcut-edit',),
        '单行输入框': ('folder-name',),
        '文件夹编辑器': ('folder-edit',),
        '目录选择器': ('record-path',),
    },
    '按钮与导航': {
        '纯文本操作': ('reset-action',),
        '播放格控制按钮': ('fullscreen', 'quality', 'close'),
        '暂停与继续按钮': ('pause',),
        '录制按钮': ('record',),
        '弹幕与设置按钮组': ('danmaku',),
        '重连按钮': ('reconnect',),
        '缓存刷新按钮': ('cache-action',),
        '详情展开按钮': ('plugin-disclosure',),
        '侧栏折叠按钮': ('sidebar-toggle',),
        '筛选按钮组': ('sidebar-filter',),
        '多选按钮': ('sidebar-multi',),
        '图标按钮': ('icons',),
        '页签导航': ('plugin-tabs',),
        '侧边导航与页头': ('settings-nav',),
        '窗口标题栏': ('settings-caption',),
        '弹出菜单': ('sidebar-menu',),
    },
    '信息展示': {
        '进度条': ('update-progress',),
        '页面加载提示': ('loading-placeholder',),
        '省略文本': ('elided-title',),
        '头像条': ('avatar-strip',),
        '状态徽标': ('stream-state',),
        '分类环图': ('cache-pie',),
        '缩放曲线': ('scale-curve',),
        '响应曲线': ('audio-response',),
    },
    '卡片与列表': {},
    '工具栏与浮层': {'音量控制组': ('volume',)},
    '面板与对话框': {'直播间输入面板': ('room-add', 'replace-room')},
    '设计试样': {},
    '候选试样': {},
    '插件实拍': {},
}

for group, keys in (
    ('卡片与列表', 'follow-card folder-head account-menu super-chat blocked-users menu-order skin-library streamer-profile'),
    ('工具栏与浮层', 'drawing tile-bar pip-tools pip-audio volume-popup caption-tools comment-actions danmaku-float'),
    ('面板与对话框', 'room-picker follow-import function-hub smart-folder account-platform replay-panel '
                 'layout-picker room-preset wall-remove wall-quick pip-composer stream-info danmaku-panel '
                 'danmaku-source caption-placement monitor-panel appearance-page close-choice notices '
                 'update-notice tray-layout diagnostic-form plugin-remove theme-editor skin-parts '
                 'notice-blur startup-notice settings-material'),
):
    for key in keys.split():
        STYLES[group][SCENES[key][1]] = (key,)

# Keep the source audit as the single list of styles, including those with a DD counterpart.
BEWLY_GROUPS = {}
AUDIT = {}
_existing = {
    'S02': 'text-buttons', 'S03': 'plain-text-buttons', 'S04': 'bw-link', 'S09': 'bw-tag',
    'S12': 'bw-choice', 'S20': 'bw-time', 'S21': 'bw-date', 'S32': 'bw-pages',
    'S37': 'bw-scroll', 'S44': 'bw-skeleton', 'S45': 'bw-empty', 'S68': 'bw-watched',
    'S69': 'bw-stats', 'S76': 'bw-new', 'S86': 'bw-crop',
}
_audit = Path(__file__).resolve().parents[2] / 'docs/references/bewlycat-style-audit.csv'
with _audit.open(encoding='utf-8-sig', newline='') as stream:
    for entry in csv.DictReader(stream):
        code = entry['编号']
        key = _existing.get(code, 'bw-' + code.lower())
        if code == 'S41':
            # The preview uses the search page picture selector within this style family.
            sample = 'src/components/Settings/PluginComponentsAndPages/SearchPage/SearchPage.vue#L73'
            entry['参考源码位置'] = sample + ' ' + entry['参考源码位置']
        AUDIT[key] = entry
        BEWLY_GROUPS.setdefault('参考 · ' + entry['分类'], []).append(key)
        if key not in SCENES:
            SCENES[key] = ('BewlyCat', entry['样式'], f"BewlyCat › {code} · {entry['层级']}",
                           'bewly_catalog.py', 'reference')
BEWLY_GROUPS['截图参考'] = ['bw-tabs-image']
SCENES['bw-tabs-image'] = ('BewlyCat', '短下划线内容切换栏', 'BewlyCat › BC-001 · 用户截图',
                           'bewlycat-controls-tabs.png', 'reference')
BEWLY_KEYS = tuple(key for keys in BEWLY_GROUPS.values() for key in keys)
for key, (ref, place, _) in CANDIDATES.items():
    name = SCENES[ref][1]
    SCENES[key] = ('候选试样', name, place, 'candidates.py', 'candidate')
    STYLES['候选试样'][name] = (key,)
for key, (_, name, _, _, owner) in SCENES.items():
    if owner in ('prototype', 'match') and key not in BEWLY_KEYS:
        STYLES['设计试样' if owner == 'prototype' else '插件实拍'][name] = (key,)
for group, keys in BEWLY_GROUPS.items():
    STYLES[group] = {SCENES[key][1]: (key,) for key in keys}


class Pair(NamedTuple):
    kind: str
    scene: str | None
    note: str


# A searchable font list shares the dropdown pattern, not a dedicated font reference.
def project_links(pairs, keys):
    return [ref for ref, pair in pairs.items()
            if pair.scene in keys or (ref == 'bw-s15' and 'danmaku-font' in keys)]


def review_pairs(content_tabs):
    """One project example per reference. Keep the original source audit intact."""
    pairs = {
        key: Pair(entry['结论'] if entry['场景键'] else '暂无对应',
                  entry['场景键'] or None, entry['判断依据'])
        for key, entry in AUDIT.items()
    }
    # The original audit predates the shared text actions and these example uses.
    pairs.update({
        'bw-s01': Pair('已有同类', 'close-choice', '看「隐藏到托盘」的主题色实底和白字。'),
        'text-buttons': Pair('已有同类', 'cache-action', '对照「稍后」与「刷新统计」，悬停时浮现底色。'),
        'plain-text-buttons': Pair('已有同类', 'reset-action', '单独对照设置页行末的「恢复」操作。'),
        'bw-s16': Pair('部分相近', 'folder-name', '对照单行名称输入和占位提示。'),
        'bw-s07': Pair('部分相近', 'reconnect', '播放格仅采用刷新按钮，返回顶部适用于滚动列表。'),
        'bw-s22': Pair('已有同类', 'danmaku-color', '点击颜色按钮展开选色面板。'),
        'bw-s23': Pair('已有同类', 'palette', '点击彩色圆点展开自定义色板。'),
        'bw-s43': Pair('已有同类', 'stream-state', '播放格连接和缓冲共用加载动画。'),
        'bw-s63': Pair('部分相近', 'avatar-strip', '点击头像查看选中反馈，头像条不含分组筛选。'),
        'bw-link': Pair('部分相近', 'startup-notice', '看正文里的「项目仓库」链接，须知使用带下划线的富文本。'),
        'bw-s06': Pair('部分相近', 'close', '悬停封面查看角落操作。播放格右上角有关闭按钮，没有收藏状态。'),
        'bw-s17': Pair('已有同类', 'room-search', '两边都能输入并清空搜索词。试样定位设置，本项目查找主播或房间。'),
        'bw-s18': Pair('部分相近', 'room-search', '可对照输入和清空操作。关注搜索框没有热搜、历史和联想面板。'),
        'bw-s47': Pair('部分相近', 'notices', '通知中心显示总条数，未读提示用圆点，试样按类别显示数字。'),
        'bw-s53': Pair('部分相近', 'notices', '可对照通知面板的外观。侧滑抽屉另见 ddm/danmaku_drawer.py。'),
        'bw-s73': Pair('部分相近', 'skin-library', '背景图库使用可选网格，未导入图片时仅显示默认背景和导入入口。'),
        'bw-tabs-image': (Pair('截图参考', 'notices', '通知与公告采用了图中的短下划线，见 ContentTabs。')
                          if content_tabs else
                          Pair('截图参考', 'plugin-tabs', '插件页签同样用底线定位，线段长度不同。')),
    })
    # Source evidence alone must never mount a different control as a match.
    for key, note in (
        ('bw-time', '录制计划的起止时间使用 QTimeEdit，见 ddm/recording_schedule_dialog.py。'),
        ('bw-date', '录制计划使用 QDateEdit 和日历弹层，见 ddm/recording_schedule_dialog.py。'),
        ('bw-s34', '侧栏有固定的图标功能栏，见 ddm/sidebar_navigation.py，悬浮与收起行为不同。'),
        ('bw-scroll', '本项目使用 Qt 滚动条，轨道与滑块样式见 ddm/theme.py。'),
        ('bw-s51', '扫码登录和刷新二维码见 ddm/login.py 的 LoginWindow。预览不会发起授权。'),
        ('bw-s81', '关注卡片的悬停播放见 ddm/preview.py 的 HoverPreview。库内只收录了设置开关。'),
    ):
        pairs[key] = Pair('仅有源码对照', None, note)
    for key, (ref, place, _) in CANDIDATES.items():
        pairs[ref] = Pair('候选试样', key, f'拟用于{place}，尚未接入软件。')
    return pairs


STYLE_CLASSES = {
    '页面加载提示': 'LoadingPlaceholder',
    '分段选择器': 'SegmentedControl', '播放格控制按钮': 'TileButton',
    '直播间输入面板': 'RoomAddPanel', '下拉选择器': 'SelectControl',
    '开关': 'ToggleSwitch', '字体选择器': 'FontSelectControl',
    '数字步进器': 'StepperControl', '数值滑块': 'SettingsSlider',
}

# Other direct SegmentedControl uses without standalone gallery previews.
SEGMENT_REFERENCES = (
    ('窗口 › 关闭窗口时', 'settings_categories.close_behavior'),
    ('界面 › 设置卡片布局', 'settings_categories.card_layout'),
    ('播放 › 点击全屏右上角 × 时', 'settings_general.fullscreen_close_action'),
    ('观看时长上报 › 上报范围', 'settings_general.bili_viewing_scope'),
    ('观看时长上报 › 切换方式', 'settings_viewing.strategy'),
    ('弹幕 › 等级规则应用范围', 'settings_danmaku_levels.scope'),
    ('弹幕浮窗 › 原格子用途', 'settings_danmaku.float_cell_mode'),
    ('弹幕拖动 › 未关联主播时', 'settings_danmaku.drag_unlinked'),
    ('弹幕拖动 › 已关联主播时', 'settings_danmaku.drag_linked'),
    ('醒目留言 › 预览布局', 'settings_danmaku.super_chat_layout_control'),
    ('布局预设 › 分类页签', 'layout_picker.tabs'),
    ('自由布局 › 屏幕方向', 'free_layout_editor.views'),
    ('自由布局 › 展开与收起排布', 'free_layout_editor.layout_variant'),
    ('背景 › 视频模式', 'skin_settings.video_mode'),
    ('分区美化 › 场景', 'skin_part_settings.scenes'),
)
