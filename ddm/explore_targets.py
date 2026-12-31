"""Host-owned controls explained by Free Explore. Never echo live widget content."""
from PySide6.QtWidgets import (QAbstractButton, QAbstractSlider, QAbstractSpinBox, QComboBox,
                               QKeySequenceEdit, QLabel, QLineEdit, QMenu, QPlainTextEdit, QTextEdit)

from .guide_content import articles
from .settings_pages import SETTINGS_PAGES


# Field identity also works when controls are moved between portrait and landscape bars.
_ADD = ('添加直播间', '粘贴房间号或链接，也可以从平台账号导入关注。一次可粘贴多条。', 'add-room')
_IMPORT = ('导入关注', '从平台账号读取关注后，先勾选需要的主播，再选择目标文件夹。', 'import-follows')
_FIND = ('搜索关注', '可以搜主播名、房间号、标题、全拼或首字母。多个关键词用空格隔开。', 'find-follow')
_PLUGIN = ('插件入口', '这是插件提供的功能。可在功能中心固定入口，或到设置中管理插件。', 'install-plugins')
_CAPTURE = ('录制与即时回放', '录制会从现在开始保存整场。即时回放只保留最近一段，需要提前开启缓存。', 'manual-record', 'record')
_CLIP = ('保存即时回放', '将最近的缓存导出成片段，保存后继续缓存。实际长度取决于已缓存的内容。', 'save-replay')
_PIP = ('画中画', '选择一路或多路直播，预览排列后打开小窗。小窗可独立置顶。', 'start-pip')
_CHAT = ('独立弹幕栏', '点击顶部头像选择弹幕来源。右键弹幕栏可以调整这块区域的用途。', 'chat-pane')
_NOTICE = ('通知中心', '查看本次运行的提醒和操作结果。全屏时隐藏的弹窗也可以在这里查找。', 'missed-alert')
_LAYOUT = ('布局预设', '按观看路数选择布局。支持调整比例的布局可以拖动格子间的分隔线。', 'choose-layout')
_GUIDE = ('使用指南', '按分类浏览教程，也可搜索操作步骤、别名或当前快捷键。', 'add-room')

_FIELDS = {
    'SidebarNavigation': {
        'follow_button': ('关注直播', '回到关注列表。在左侧栏再次点击爱心可暂时隐藏列表。', 'find-follow'),
        'add_button': _ADD,
        'collapsed_add_button': _ADD,
        'collapsed_search_button': _FIND,
        'manage_button': ('关注管理', '管理文件夹、排序和卡片显示方式。想单独排序时，右键文件夹标题。', 'find-follow'),
        'all_button': ('全部直播间', '同时列出开播和未开播的主播，仍会应用当前搜索条件。', 'find-follow'),
        'live_button': ('仅显示直播中', '只看正在直播的主播。找不到离线主播时切回全部直播间。', 'find-follow'),
        'folder_toggle_button': ('展开或折叠文件夹', '一次切换全部关注文件夹，收起方式可在关注与监控中调整。', 'find-follow', 'toggle_folders'),
        'monitor_button': ('主播监控', '查看已配置主播的监控和录制状态。可为指定主播单独安排开播提醒和自动录制。', 'live-alerts'),
    },
    'Sidebar': {
        'search': _FIND,
        'add_button': _ADD,
        'import_button': _IMPORT,
        'toggle_button': ('收起或展开关注栏', '收起后仍可从紧凑列表选择主播，展开可查看完整卡片。', 'find-follow'),
        'refresh_button': ('刷新关注状态', '重新检查关注主播是否开播。自动检查的间隔在关注与监控里设置。', 'find-follow'),
        'batch_button': ('多选直播间', '勾选多位主播后可一起拖动，也可批量移除本机关注。', 'find-follow'),
        'range_button': ('选择范围', '按开播记录、平台或文件夹筛选。同组满足任一项，不同组要同时满足。', 'follow-range'),
        'layout_button': _LAYOUT,
        'clear_wall_button': ('清空画面墙', '选择要从墙上移除的直播，关注列表会保留。撤回移除不会自动重启录制。', 'start-watching'),
        'wall_settings_button': ('画面墙全局设置', '集中调节多路画面的音量、画质和弹幕。只改一路时用对应格子的控制栏。', 'control-sound'),
        'picture_in_picture_button': _PIP,
        'replay_button': ('直播回放', '选择要回看的直播和缓存时长，缓存积累后可在时间轴上回看。', 'live-replay'),
        'settings_button': ('设置', '搜索设置项可直接定位。左下角的使用指南包含操作步骤和当前快捷键。', 'custom-shortcuts'),
        'notification_button': _NOTICE,
        'appearance_button': ('切换外观', '快速切换深浅主题。要跟随系统或自定义主题色，打开设置中的外观。', 'theme-color'),
        'account_row': ('平台账号', '从这里选择平台并管理登录。按平台要求登录后才能导入关注或发送弹幕。', 'import-follows'),
    },
    'WorkspaceControls': {
        'launcher': ('功能中心', '在这里查找已安装的功能。用图钉将常用入口固定到功能栏。', 'install-plugins'),
        'search': ('搜索功能', '输入功能名或拼音筛选入口。找不到所需插件时，去插件商店查看。', 'install-plugins'),
        'store_button': ('插件商店', '查看可安装的插件，或在已安装列表里管理已有插件。', 'install-plugins'),
    },
    'RoomAddPanel': {
        'entry': _ADD,
        'manual_button': _ADD,
        'import_button': _IMPORT,
        'followed_toggle': ('从关注列表选择', '选择已关注的主播，直接放到指定格子。', 'start-watching'),
        'folder_button': ('目标文件夹', '选择新增关注的存放位置，方便以后一起查找。', 'add-room'),
    },
    'StreamerMonitorMenu': {
        'settings_button': ('主播监控设置', '选择要监控的主播，分别设置开播提醒和自动录制策略。', 'auto-record'),
    },
    'Tile': {
        'add_room_button': ('添加到空格', '为这个空位选择直播间，也可以从关注列表直接拖入。', 'start-watching'),
        'replace_room_button': ('替换直播间', '给这一格换一位主播，其他格子保持原位。', 'start-watching'),
        'quality_button': ('选择画质', '只调整这一路。可用画质取决于直播间、平台和登录状态。', 'quality'),
        'reload_button': ('重新连接', '只重新连接这一路。多路一起卡顿时，可以先降低副画面的画质。', 'troubleshoot-playback'),
        'close_button': ('关闭这一路', '从画面墙移除这一路，保留对主播的关注。', 'start-watching', 'close_tile'),
        'pause_button': ('暂停或继续', '控制当前格子的播放。需要回看错过的片段时，先开启直播回放。', 'live-replay'),
        'volume_button': ('声音与声道', '点击切换静音，滚轮调节音量。右键可轮换声道与静音。', 'control-sound', 'mute', 'audio_cycle', 'solo'),
        'volume_slider': ('单格音量', '拖动调节当前格子的音量。想只听这一路，也可以使用单路声音快捷键。', 'control-sound', 'solo'),
        'vertical_volume': ('单格音量', '上下拖动调整当前格子的音量。', 'control-sound'),
        'fullscreen_button': ('全屏观看', '放大这一路，退出后回到原来的布局。可在播放与声音里开启全屏独享声音。', 'fullscreen', 'focus', 'restore'),
        'recording_button': _CAPTURE,
        'recording_time': ('录制时长', '这里显示当前录制已经持续了多久。结束后等待文件保存完成。', 'manual-record', 'record'),
        'save_clip_button': _CLIP,
        'replay_button': ('回看这路直播', '拖动时间轴回看已缓存的片段，回到最新时间可继续看直播。', 'live-replay'),
        'danmaku_button': ('画面弹幕', '打开或关闭当前画面上的滚动弹幕。旁边的齿轮可以调整显示效果。', 'chat-overlay', 'video_danmaku'),
        'danmaku_settings_button': ('弹幕观看设置', '调节字号、速度、不透明度和显示区域，减少对画面的遮挡。', 'chat-overlay'),
        'intimacy_bar': ('亲密度任务', '查看本场任务进度。观看时长上报范围和自动停止上报可在常规设置中调整。', 'live-alerts'),
        'bottom': ('播放控制栏', '每格可以单独控制播放和声音。透明样式与自动收起方式在外观中设置。', 'control-bar'),
    },
    'DanmakuPanel': {
        'bottom_button': ('回到最新弹幕', '向上翻阅消息后，可从这里回到底部继续跟随新弹幕。', 'chat-pane'),
        'font_controls': ('弹幕栏字号', '拖动滑块改变阅读字号。画面上的滚动弹幕有独立的字号设置。', 'chat-pane'),
        'count': ('弹幕连接状态', '查看弹幕来源是否已连接。没有接入时，先检查顶部关联的主播。', 'chat-pane'),
        'float_button': ('弹出或收回弹幕栏', '将弹幕放到独立窗口，可以拖到另一块屏幕上阅读。', 'chat-pane'),
        'body': ('弹幕记录', '向上滚动查看较早的消息。点击单条弹幕可以查看屏蔽等操作。', 'chat-filter'),
    },
    'DanmakuComposer': {
        'edit': ('弹幕输入', '发言前先核对发送目标。混合弹幕栏可以单独选择要发送到的房间。', 'chat-overlay', 'danmaku_input'),
        'emote_button': ('直播间表情', '普通表情可插入输入框，大表情点击后会直接发送。', 'chat-overlay'),
        'gift_button': ('赠送礼物', '选择礼物后先确认目标直播间、数量和费用。', 'chat-overlay'),
        'send_button': ('发送弹幕', '把输入内容发往选定的直播间。本机屏蔽词不会代替平台的发送审核。', 'chat-filter'),
    },
    'LayoutPicker': {
        'tabs': ('布局分类', '切换分类浏览预设。选中布局后，画面墙会按预览重新排列。', 'choose-layout'),
        'live_edit': ('自由绘制', '在画面墙上直接编辑格子。退出绘制后保留当前排布。', 'choose-layout'),
        'free_layout': ('新建自由布局', '自己绘制需要的直播格和弹幕格，再保存布局。', 'choose-layout'),
    },
    'PictureInPictureDialog': {
        'parallel': ('与主窗口同时播放', '让画面墙继续播放。为避免同一路出现回声，小窗默认静音。', 'pip-sound'),
        'move_wall_streams': ('移走所选直播', '选中的直播只在小窗播放。关闭小窗时，原来的格子仍为空才会放回去。', 'start-pip'),
        'preview': ('画中画预览', '选择直播间和排列方式后，在这里检查各路画面的位置。', 'start-pip'),
        'search': ('搜索画中画直播间', '筛选要放进小窗的直播间，可以同时选择多路。', 'start-pip'),
        'start': _PIP,
    },
    'PictureInPictureTools': {
        'reorder': ('调整小窗位置', '开启调整后，将一路画面拖到另一格交换位置。再次点击结束调整。', 'start-pip'),
        'pin': ('小窗置顶', '决定画中画是否保持在其他窗口上方。', 'start-pip'),
        'back': ('返回监控室', '关闭画中画并回到主窗口。', 'start-pip', 'pip_exit'),
        'close_only': ('仅关闭小窗', '关闭画中画，保持主窗口当前状态。', 'start-pip'),
    },
    'WallQuickSettingsMenu': {
        'volume': ('整体音量', '同时调整画面墙各路音量。单独调节某一路请用该格的音量滑块。', 'control-sound'),
        'quality': ('全局画质', '为画面墙统一选择画质。每一路实际可用的档位可能不同。', 'quality'),
        'danmaku': ('全局画面弹幕', '统一切换直播画面上的弹幕，独立弹幕栏仍可单独阅读。', 'chat-overlay'),
    },
    'NotificationCenter': {
        'clear_button': ('清空通知', '清空通知中心的记录。需要查看的结果请先核对。', 'missed-alert'),
        'close_button': ('收起通知', '隐藏通知面板，不会清空已有记录。', 'missed-alert'),
    },
    'NoticeRow': {
        'remove_button': ('删除通知', '只从通知中心移除这一条记录。', 'missed-alert'),
    },
}

_AREAS = {
    'CollapsedSearch': _FIND,
    'RoomListBox': ('关注列表', '双击卡片快速播放，也可拖入指定格子。搜索和筛选可以一起使用。', 'find-follow'),
    'NavItem': ('主播卡片', '双击加入画面墙，拖到指定格子可选位置。右键可置顶或移入文件夹。', 'start-watching'),
    'NavSelectionCheck': ('选择直播间', '勾选卡片后可以一起拖动，或从本机关注中批量移除。', 'find-follow'),
    'FollowFolderButton': ('关注文件夹', '点击展开或折叠，右键管理文件夹和排序。把主播卡片拖到这里即可归类。', 'find-follow', 'toggle_folders'),
    'SelectionRange': ('筛选关注', '开播历史不完整时会单列为记录不足。先看匹配数量，再核对选中的主播。', 'follow-range'),
    'StreamerMonitorMenu': ('主播监控', '查看指定主播的监控和录制状态，在主播监控设置中调整计划。', 'auto-record'),
    'RoomAddPanel': _ADD,
    'WallGrid': ('画面墙', '拖入主播开始播放。格子之间的空隙和外圈留白可以分别去掉。', 'wall-edges'),
    'WallPaneBorder': ('调整格子比例', '拖动边框调整大小，拖动角落等比缩放。双击可恢复相邻区域的比例。', 'choose-layout'),
    'RemovalMenu': ('移除墙上直播', '先从预览确认要清除的格子。可以撤回上次移除，但已停止的录制不会重启。', 'start-watching'),
    'LayoutPicker': _LAYOUT,
    '_LayoutCard': ('选择布局', '预览图代表格子的位置和大小。可调整比例的布局再次点击可恢复默认比例。', 'choose-layout'),
    'LayoutCanvas': ('自由布局画板', '在画板上安排直播格和弹幕格，选中格子后可以调整大小与位置。', 'choose-layout'),
    'ReplaySelection': ('直播回放设置', '选择要回看的直播，可以统一设置缓存时长，也可以逐路调整。', 'live-replay'),
    'ReplaySlider': ('回放时间轴', '在已缓存的时段内拖动，定位要回看的画面。', 'live-replay'),
    'ReplayLatestButton': ('回到最新时间', '跳过尚未看完的回放，回到最新画面。', 'live-replay'),
    'VideoDanmakuSettings': ('弹幕观看设置', '为当前直播调整字号、速度、透明度和显示区域。', 'chat-overlay'),
    'DanmakuPanel': _CHAT,
    'SourcePicker': ('选择弹幕来源', '点击头像更换来源。按住已关联的头像拖到另一个弹幕栏，可让它显示同一路消息。', 'chat-pane'),
    'SendTargets': ('选择发送目标', '在多个弹幕来源中选择这条消息实际发往的房间。', 'chat-overlay'),
    'SuperChatStack': ('醒目留言', '在弹幕设置里调整醒目留言的显示时长、位置和大小。', 'chat-pane'),
    'PictureInPictureDialog': _PIP,
    'PictureInPictureWindow': ('画中画小窗', '将鼠标移到一路画面上，单独控制这一路的声音。', 'pip-sound', 'pip_mute', 'pip_solo'),
    'NotificationCenter': _NOTICE,
    'NoticeRow': ('通知记录', '这里会保留本次运行的提醒。部分通知还提供查看详情或撤销操作的入口。', 'missed-alert'),
}

_PAGES = {
    'general': ('设置关闭窗口后的行为、托盘选项和 B 站亲密度任务。', 'custom-shortcuts'),
    'appearance': ('切换主题色和字号，也可以调整透明控制栏与背景。', 'theme-color'),
    'playback': ('设置起播画质、默认声音、音量均衡和本机解码方式。', 'quality'),
    'wall': ('调整格子间距、交换行为和全屏退出方式。', 'wall-edges'),
    'danmaku': ('分别调整画面弹幕和弹幕栏，管理屏蔽词与醒目留言。', 'chat-overlay'),
    'recording': ('选择保存目录，设置录制分段和即时回放缓存。', 'manual-record'),
    'streamer_defaults': ('设置关注列表的显示方式，为指定主播配置提醒或自动录制。', 'live-alerts'),
    'notifications': ('分别调整应用内弹窗、开播提醒和 Windows 通知。', 'missed-alert'),
    'shortcuts': ('搜索动作或按键，修改、禁用或恢复默认快捷键。', 'custom-shortcuts'),
    'tray': ('选择在画面右键菜单和托盘菜单中显示哪些操作。', 'custom-shortcuts'),
    'plugins': ('管理已安装的插件，在商店中查找其他平台和扩展功能。', 'install-plugins'),
    'storage': ('导出设置与关注、指定快照目录或查看缓存占用。', 'backup-settings'),
    'updates': ('检查本体版本和更新说明，插件更新在插件页单独管理。', 'check-updates'),
    'diagnostics': ('记录问题发生时间与操作步骤，导出后检查内容再分享。', 'report-problem'),
    'guide': _GUIDE[1:],
}


def _info(anchor, hint):
    title, detail, key, *shortcuts = hint
    return anchor, title, detail, key, tuple(shortcuts)


def _field(owner, path):
    for field, hint in _FIELDS.get(type(owner).__name__, {}).items():
        control = vars(owner).get(field)
        if control in path:
            return _info(control, hint)


# Only names from the built-in settings catalog may be displayed as option titles.
_EFFECTS = {
    '关闭窗口时': '决定点击主窗口关闭按钮时，是每次询问、隐藏到托盘，还是退出程序。',
    '隐藏后暂停播放': '隐藏到托盘后暂停播放，恢复窗口后继续。正在进行的录制不受影响。',
    '防熄屏': '在 Windows 上，软件运行期间保持屏幕亮起，阻止因空闲进入睡眠。',
    '设置卡片布局': '选择自动、单列或双列。即使选了双列，窗口太窄时也会改用单列。',
    '设置页滚轮灵敏度': '决定滚轮每滚一格时设置页移动的距离，不改变画面上的音量步长。',
    'B站亲密度任务': '登录后按实际播放时长上报观看进度。任务由 B 站结算，点赞仍需手动操作。',
    '观看时长上报范围': '「主画面」只上报主画面。「全部」会在符合条件的播放中主播之间逐一轮换。',
    '自动停止上报': 'B 站确认免费亲密度达上限后，停止上报该主播的观看时长。「全部」会轮到下一位，播放不受影响。',
    '基础顺序': '选择按上墙先后、常看优先或即将完成优先排列上报顺序。优先名单排在前面。',
    '切换方式': '「单个完成」等当前主播的观看任务完成再换人。「轮次完成」每次观看进度增加就换人。',
    '优先上报主播': '「全部」模式优先按名单顺序上报符合条件的主播，再按基础顺序轮换。',
    '界面主题': '选择深色、浅色或跟随系统。界面主题决定底色，按钮和选中项可以另选主题色。',
    '应用图标': '更换应用窗口和托盘使用的图标。',
    '主题色': '调整按钮、开关和选中项的强调色，也可以选择自定义颜色。',
    '自定义主题色': '在正式设置中选好颜色并点击「应用」后，新颜色会成为界面强调色。',
    '界面字体': '更换主界面、设置、按钮和列表的字体。弹幕和视频内文字单独设置。',
    '界面字号': '调整主界面、设置、按钮和列表的文字大小，不改变弹幕字号。',
    '毛玻璃效果': '在设置窗口、公告详情和直播流信息等区域使用系统模糊。',
    '底色不透明度': '数值越大，面板底色越实，背后的画面越不明显。透明播放控制栏有单独的开关。',
    '功能栏视觉效果': '控制设置窗口动画和功能栏面板的展开、收起效果。关闭系统动画后直接切换。',
    '滑动分段指示器': '决定切换分段按钮时，选中标记是否滑到新位置。',
    '禁用卡片与控件阴影': '去掉卡片和控件边缘的阴影，保留原有布局。',
    '使用透明控制栏': '让普通窗口里的控制栏叠在画面上，减少底栏对画面空间的占用。',
    '非全屏时自动收起控制栏': '使用透明控制栏时，鼠标移开后收起控制栏，移回画面可再次显示。',
    '全屏时自动收起控制栏': '全屏时暂时隐藏闲置的控制栏。普通窗口是否收起可单独设置。',
    '格子录制按钮': '控制直播格里的完整录制入口。即时回放有单独的开关。',
    '录制时锁定可用最高分辨率': '录制期间使用直播源和账号允许的最高分辨率，结束后恢复原画质。',
    '按时长分段': '新开始的普通录制会按设定时长分段保存，保存一段后继续录制。',
    '按大小分段': '录像达到设定大小后保存当前段。与按时长分段同时开启时，先达到的条件生效。',
    '文件夹层级': '按点选顺序建立最多三级文件夹，文件名字段可单独选择。',
    '文件名字段': '按点选顺序组合文件名，留空时沿用默认文件名。',
    '保存目录': '选择录制文件和导出片段的存放位置。开始前请检查目标磁盘的可用空间。',
    '磁盘空间警戒线': '为磁盘预留空间。剩余空间不足时会阻止开录或停止正在进行的录制。',
    '输出格式': '选择录制文件的封装格式。后续剪辑前可先确认剪辑软件支持哪些格式。',
    '编码方式': '原始流直存的负载较低。选择重编码后，编码器、码率和帧率设置才会生效。',
    '编码器': '重编码时可选择显卡或 CPU。自动模式优先使用可用的显卡编码器。',
    '视频码率': '控制重编码时每秒写入的视频数据量。码率越高，通常越占用磁盘空间。',
    '帧率': '指定重编码后的视频每秒包含多少帧。原始流直存保留源帧率。',
    '回放缓存方式': '内存模式可复用播放器数据，磁盘模式可能需要额外取流。切换前先保存需要的片段。',
    '共享媒体缓存': '各路共享这部分内存。达到容量上限后会淘汰较早的分段。',
    '全屏临时缓存': '全屏观看时临时开启内存缓存。退出全屏后，原本已开启的缓存会保留。',
    '启用即时回放': '提前缓存最近一段直播，精彩瞬间发生后才能保存。完整录制可以单独开启。',
    '关闭即时回放时自动保存': '手动关闭缓存或结束随录制开启的回放时，自动保存最近一段。关闭此项后仍可用剪刀保存。',
    '缓存范围': '选择为所有播放格子缓存，或仅在手动开启和录制时缓存。',
    '缓存格子上限': '限制自动缓存的格子数量。只在「所有播放格子」模式下生效，设为零时不限制。',
    '保留最近': '指定回放尽量保留的分钟数。实际时长还取决于已播放时长、码率和缓存容量。',
    '格子初始音量': '设置新建格子的起始音量。已在播放的格子仍可单独调节。',
    '新建格子初始静音': '让新建的直播格默认静音，避免多路刚开始播放时声音叠在一起。',
    '全屏时独享声音': '全屏观看一路直播时只保留这一路的声音。',
    '内部无边界': '去掉相邻格子之间的缝隙，画面墙外圈的留白由外部无边界控制。',
    '外部无边界': '去掉画面墙四周的留白，让最外侧的格子贴近窗口和侧栏。',
    '全屏时隐藏弹窗': '全屏观看时隐藏通知弹窗，仍可在通知中心查看本次运行的记录。',
}

_SETTING_CONTROLS = (QAbstractButton, QAbstractSlider, QAbstractSpinBox, QComboBox, QLabel,
                     QKeySequenceEdit, QLineEdit, QPlainTextEdit, QTextEdit)


def _option(path, section, labels, pos):
    for w in path:
        name = w.accessibleName()
        if name in labels:
            return name
        if isinstance(w, (QLabel, QAbstractButton)) and w.text() in labels:
            return w.text()
    if section is None:
        return ''
    # Some segmented controls and sliders have only a caption in the same row.
    nearest = None
    for label in section.findChildren(QLabel):
        if not label.isVisible() or label.text() not in labels:
            continue
        if label.buddy() in path:
            return label.text()
        point = label.mapFromGlobal(pos)
        if 0 <= point.y() < label.height() and point.x() >= label.width():
            distance = point.x() - label.width()
            if nearest is None or distance < nearest[0]:
                nearest = distance, label.text()
    return nearest[1] if nearest else ''


def _settings(dialog, path, pos):
    nav = dialog.nav
    if dialog.navigation.search in path:
        return _info(dialog.navigation.search, ('搜索设置', '退出探索后，可用选项名称或拼音查找设置，选择结果后直接定位。', 'custom-shortcuts'))
    if dialog.navigation.rail_button in path:
        return _info(dialog.navigation.rail_button, ('收起或展开分类', '收起分类后仍可通过左侧图标切换页面。', 'theme-color'))
    if any(type(w).__name__ == 'HelpButton' for w in path):
        return _info(path[0], _GUIDE)
    if nav in path:
        index = nav.indexAt(nav.viewport().mapFromGlobal(pos)).row()
        if index < 0:
            return None
        key, title = SETTINGS_PAGES[index]
        return _info(nav, (title, *_PAGES[key]))
    if dialog.stack not in path or nav.currentRow() < 0:
        return None
    from .settings_search import CATALOG
    from .ui import SettingsSurface

    key, title = SETTINGS_PAGES[nav.currentRow()]
    if key == 'guide':
        # Leave the article and its navigation unobstructed while reading.
        return None
    section = next((w for w in path if isinstance(w, SettingsSurface)), None)
    anchor = next((w for w in path if isinstance(w, _SETTING_CONTROLS)), section or path[0])
    link = anchor.property('settingsLink')
    if link and link[0] in _PAGES:
        return _info(anchor, (dict(SETTINGS_PAGES)[link[0]], *_PAGES[link[0]]))
    groups = dict(CATALOG.get(key, ()))
    heading = section.findChild(QLabel, 'SettingsSectionTitle') if section else None
    group = heading.text() if heading and heading.text() in groups else ''
    labels = {name: area for area, names in groups.items() for name in names.split('|') if name}
    label = _option(path, section, labels, pos)
    group = labels.get(label, group)
    candidates = [a for a in articles().values() if a.target and a.target[:2] == (key, group)]
    exact = next((a for a in candidates if a.target[2] == label), None)
    related = exact or (candidates[0] if candidates else None)
    detail, article_id = _PAGES[key]
    if related:
        article_id = related.id
        if exact or not label:
            detail = related.summary
    if label and not exact and label not in _EFFECTS and label != group:
        detail = f'「{group}」{detail}'
    # Never use the current value, tooltip, path, account or other dynamic copy.
    return (anchor, label or group or title, _EFFECTS.get(label, detail), article_id,
            exact.shortcuts if exact else ())


def describe(window, widget, pos):
    """Return a stable anchor, safe copy, guide id and shortcut keys, or no host target."""
    if widget is None:
        return None
    path = []
    while widget is not None and widget is not window:
        path.append(widget)
        widget = widget.parentWidget()
    if not path:
        return None
    sidebar = window.sidebar
    controls = sidebar.workspace_controls
    pages = controls.pages
    if pages is not None and pages.active and pages.active[1] in path:
        return None
    for content, button, *_ in sidebar.plugin_pages.entries.values():
        if content in path:
            return None
        if button in path:
            return _info(button, _PLUGIN)
    for _, entry in controls.entries.values():
        if entry in path:
            return _info(entry, _PLUGIN)
    settings = getattr(getattr(window, 'exploration', None), 'settings', None)
    if settings in path:
        return _settings(settings, path, pos)
    if controls.popup in path:
        for row, launch, pin in controls._rows.values():
            if pin in path:
                return _info(pin, ('固定为常用', '把功能固定到功能栏。再次点击图钉可以取消固定。', 'install-plugins'))
            if row in path:
                return _info(launch, _PLUGIN)
        return _field(controls, path) or _info(controls.popup, _FIELDS['WorkspaceControls']['launcher'])
    for owner in path:
        if owner is sidebar:
            return _field(sidebar.navigation, path) or _field(controls, path) or _field(sidebar, path)
        kind = type(owner).__name__
        if isinstance(owner, QMenu) and kind not in ('VideoDanmakuSettings', 'WallQuickSettingsMenu'):
            return None
        if not type(owner).__module__.startswith('ddm.'):
            continue
        if kind == 'LayoutPicker':
            for button in owner.tabs.buttons.values():
                if button in path:
                    return _info(button, ('切换布局分组', '浏览这一组的布局预设，不会改变当前画面。', 'choose-layout'))
        hint = _field(owner, path)
        if hint:
            return hint
        if kind == 'WallQuickSettingsMenu':
            return _info(owner, _FIELDS['Sidebar']['wall_settings_button'])
        if kind == 'Tile':
            if owner.property('empty'):
                return _info(owner, ('空格', '拖入主播卡片或直播链接即可播放。右键可把空格切换成独立弹幕栏。', 'start-watching'))
            return _info(owner, ('直播画面', '拖到另一格可交换两路直播。鼠标停在画面上时，快捷键只控制这一路。', 'swap-rooms', 'focus', 'screenshot'))
        if kind == 'CaptureActionButton':
            if owner.text().endswith('IR'):
                return _info(owner, ('即时回放', '开启后保留最近一段直播，点击剪刀可保存片段。', 'save-replay'))
            return _info(owner, ('完整录制', '开始或停止连续录制。即时回放开关可以单独控制。', 'manual-record', 'record'))
        if kind == 'DanmakuPanel' and getattr(getattr(owner, 'source_picker', None), 'mix_button', None) in path:
            return _info(owner.source_picker.mix_button, ('混合弹幕', '选择多个来源，在这一栏同时查看不同直播间的消息。', 'chat-pane'))
        if kind in _AREAS:
            return _info(owner, _AREAS[kind])
