"""Feature markers reviewed for this release. Keys also identify shared read receipts."""

VERSION = '1.1.8'
REVISION = 0

PAGES = {
    'recording': {'recording_dir': 'changed', 'recording_files': 'new',
                  'recording_xml': 'new', 'recording_history': 'new'},
    'danmaku': {'bili_auto_wear_medal': 'new'},
    'notifications': {'notice_countdown': 'improved'},
    'plugins': {'plugin_list': 'improved'},
    'updates': {'update_source': 'changed'},
}
ENTRIES = {'import_follow': 'improved'}

LABELS = {
    'recording_dir': '保存目录',
    'recording_files': '录像文件与分段',
    'recording_xml': '保存弹幕 XML',
    'recording_history': '录制历史',
    'bili_auto_wear_medal': '发送前自动佩戴本房粉丝牌',
    'notice_countdown': '停留方式',
    'plugin_list': '已安装',
    'update_source': '检查更新',
    'import_follow': '关注 · 添加与导入',
}

REVIEW = {
    ('更新内容', '录像保存位置'): ('recording_dir',),
    ('更新内容', '录像命名、分段与弹幕文件'): ('recording_files', 'recording_xml'),
    ('更新内容', '录制历史与异常恢复'): ('recording_history',),
    ('更新内容', '直播信息与粉丝牌'): ('bili_auto_wear_medal',),
    ('更新内容', '通知与播放控件'): ('notice_countdown',),
    ('更新内容', '关注导入与账号恢复'): ('import_follow',),
    ('更新内容', '设置与插件列表'): ('plugin_list',),
    ('更新内容', '本体更新备线'): ('update_source',),
    ('更新内容', '问题诊断'): (),
    ('修复内容', '直播播放与即时回放'): (),
    ('修复内容', '多画面与画中画'): (),
    ('修复内容', '通知、菜单与窗口'): (),
}
