"""Feature markers reviewed for this release. Keys also identify shared read receipts."""

VERSION = '1.1.6'
REVISION = 1

PAGES = {
    'general': {'snapshot': 'new'},
    'appearance': {'appearance': 'improved'},
    'danmaku': {'focus': 'new', 'video_danmaku': 'improved'},
    'recording': {'record_entry': 'changed', 'save_on_stop': 'changed'},
    'streamer_defaults': {'auto_cache': 'new'},
    'tray': {'input_menu': 'new'},
    'plugins': {'repository': 'new'},
    'guide': {'explore': 'new'},
}
ENTRIES = {'batch_follow': 'new', 'import_follow': 'improved'}

LABELS = {
    'snapshot': '直播快照 · 自动复制到剪贴板',
    'appearance': '外观页加载',
    'focus': '特看筛选',
    'video_danmaku': '画面弹幕调节',
    'record_entry': '录制与即时回放 · REC / IR',
    'save_on_stop': '关闭即时回放时自动保存',
    'auto_cache': '开播自动缓存',
    'input_menu': '输入框右键菜单',
    'repository': '插件详情 · 打开对应仓库',
    'explore': '自由探索',
    'batch_follow': '关注 · 多选',
    'import_follow': '关注 · 添加与导入',
}

# Each section is reviewed explicitly. An empty tuple means release notes only.
REVIEW = {
    ('更新内容', '批量整理关注'): ('batch_follow',),
    ('更新内容', '录制与即时回放'): ('record_entry', 'save_on_stop', 'auto_cache'),
    ('更新内容', 'B 站弹幕特看'): ('focus',),
    ('更新内容', '直播快照'): ('snapshot',),
    ('更新内容', '使用指南与自由探索'): ('explore',),
    ('更新内容', '登录与导入关注'): ('import_follow',),
    ('更新内容', '输入框右键菜单'): ('input_menu',),
    ('更新内容', '插件'): ('repository',),
    ('修复内容', '关注与画面墙'): (),
    ('修复内容', '弹幕与醒目留言'): (),
    ('修复内容', '设置与插件'): (),
    ('优化内容', '录制与保存'): (),
    ('优化内容', '弹幕显示'): ('video_danmaku',),
    ('优化内容', '界面与启动'): ('appearance',),
    ('优化内容', '状态刷新与下载'): (),
}
