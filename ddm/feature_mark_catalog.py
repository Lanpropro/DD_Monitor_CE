"""Feature markers reviewed for this release. Keys also identify shared read receipts."""

VERSION = '1.1.7'
REVISION = 0

PAGES = {
    'playback': {'smooth_switch': 'new', 'replay_speeds': 'new'},
    'danmaku': {'entry_history': 'new'},
    'notifications': {'activity_alerts': 'new'},
    'tray': {'tile_menu': 'changed'},
}
ENTRIES = {'import_follow': 'improved', 'announcement': 'improved'}

LABELS = {
    'smooth_switch': '播放与声音 · 无感切换',
    'replay_speeds': '播放与声音 · 回放倍速档位',
    'entry_history': '弹幕 · 进入直播间时加载历史弹幕',
    'activity_alerts': '通知 · B 站天选与红包提醒',
    'tile_menu': '菜单管理 · 画面右键菜单',
    'import_follow': '关注 · 添加与导入',
    'announcement': '通知 · 公告阅读',
}

REVIEW = {
    ('更新内容', 'B 站直播无感切换'): ('smooth_switch',),
    ('更新内容', '即时回放倍速'): ('replay_speeds',),
    ('更新内容', '进房历史弹幕'): ('entry_history',),
    ('更新内容', 'B 站活动与封禁提示'): ('activity_alerts',),
    ('更新内容', '插件与本体协作'): (),
    ('修复内容', '播放与画面墙'): (),
    ('修复内容', '录制与回放'): (),
    ('修复内容', '弹幕与设置窗口'): (),
    ('优化内容', '添加主播与导入关注'): ('import_follow',),
    ('优化内容', '通知与公告阅读'): ('announcement',),
    ('优化内容', '画面右键菜单与设置'): ('tile_menu',),
}
