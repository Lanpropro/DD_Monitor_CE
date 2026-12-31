"""Shared page order for the settings dialog and its worker session."""

MENU_MANAGEMENT_PAGE_TITLE = '菜单管理'

SETTINGS_PAGES = (
    ('general', '常规'), ('appearance', '外观'),
    ('playback', '播放与声音'), ('wall', '画面墙'), ('danmaku', '弹幕'), ('recording', '录制'),
    ('streamer_defaults', '关注与监控'), ('notifications', '通知'),
    ('shortcuts', '快捷键'), ('tray', MENU_MANAGEMENT_PAGE_TITLE),
    ('plugins', '插件'), ('storage', '数据与存储'), ('updates', '软件更新'), ('diagnostics', '诊断与反馈'),
    ('guide', '使用指南'),
)
PAGE_INDEX = {key: index for index, (key, _label) in enumerate(SETTINGS_PAGES)}


RECORDING_HISTORY = 'recording_history'


def select_recording_history(dialog, target):
    """Use the existing host-page routing so a cold settings worker waits for attachment."""
    section, _, record_id = (target or '').partition(':')
    if section != RECORDING_HISTORY or not record_id:
        return False
    dialog._open_search_result(PAGE_INDEX['recording'], section, record_id)
    return True
