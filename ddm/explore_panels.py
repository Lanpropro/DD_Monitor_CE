"""Read-only navigation surfaces used by free exploration."""
from copy import deepcopy

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QLabel, QScrollArea, QVBoxLayout, QWidget

from .explore_ui import _Surface
from .guide_content import articles
from .settings_pages import PAGE_INDEX
from .ui import ActionButton


def settings_preview(host):
    from .dialogs import SettingsDialog
    from .settings_layout import SettingsSection

    # Do not create an autosaving session or run plugin and update workers.
    dialog = SettingsDialog(dict(deepcopy(host.settings), feature_marks={}), host.shortcuts, preview=True)
    dialog.setParent(host, dialog.windowFlags())
    dialog.setProperty('exploring', True)
    dialog.guide_offer = host._available_update
    dialog.navigation.add_guide_entry(dialog)
    dialog.setWindowTitle('自由探索 · 设置')
    dialog.setWindowModality(Qt.NonModal)

    def introduction(key):
        article = articles().get(key)
        section = SettingsSection(article.title if article else '自由探索')
        if article:
            text = QLabel(article.summary + '\n\n' + article.body)
            text.setWordWrap(True)
            section.grid.addWidget(text, 0, 0, 1, 2)
        return section

    for page, article in (('updates', 'check-updates'), ('plugins', 'install-plugins')):
        dialog._page_factories[PAGE_INDEX[page]] = lambda k=article: introduction(k)
    return dialog


def show_at(panel, anchor):
    area = anchor.screen().availableGeometry().adjusted(8, 8, -8, -8)
    origin = anchor.mapToGlobal(QPoint())
    x = origin.x() + anchor.width() + 6
    if x + panel.width() > area.right():
        x = origin.x() - panel.width() - 6
    panel.move(max(area.left(), x), max(area.top(), min(origin.y(), area.bottom()-panel.height())))
    panel.show()
    panel.raise_()
    return panel


def layout_preview(host):
    from .layout_picker import LayoutPicker
    bar = host.sidebar
    picker = LayoutPicker(bar._layout_id, bar, portrait=bar.side == 'top',
                          available=bar.layout_button.screen().availableGeometry())
    picker.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
    picker.setAttribute(Qt.WA_DeleteOnClose)
    return show_at(picker, bar.layout_button)


class ReadMenu(_Surface):
    """Menu without live QAction connections, account information or editable values."""
    def __init__(self, host, title, choices):
        super().__init__(host)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.items = {}
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.addWidget(QLabel(title, objectName='SettingsSectionTitle'))
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        rows = QVBoxLayout(body)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(4)
        for label, article in choices:
            button = ActionButton(label)
            button.setFocusPolicy(Qt.NoFocus)
            rows.addWidget(button)
            self.items[button] = article
        scroll.setWidget(body)
        box.addWidget(scroll)
        self.resize(262, min(430, 60 + rows.sizeHint().height()))

    def describe(self, button):
        article = articles().get(self.items.get(button))
        if article:
            return button, button.text(), article.summary, article.id, article.shortcuts


def sidebar_choices(bar):
    nav = bar.navigation
    add = ('添加与导入', [('添加直播间', 'add-room'), ('导入关注', 'import-follows')])
    unread = sum(e.unread for e in bar.notification_button.center.entries)
    return {
        nav.add_button: add, nav.collapsed_add_button: add,
        nav.manage_button: ('关注管理', [('切换列表与封面', 'find-follow'), ('展开或折叠文件夹', 'find-follow'),
                                        ('分组排序', 'find-follow')]),
        bar.picture_in_picture_button: ('画中画', [('选择直播与排列', 'start-pip'), ('小窗声音', 'pip-sound')]),
        bar.notification_button: (f'通知中心   ·   {unread} 条未读',
                                  [('开播提醒', 'live-alerts'), ('接收通知', 'missed-alert'),
                                   ('更新通知', 'check-updates')]),
    }


def tile_actions(host):
    from .tile_menu import MENU_ITEMS, menu_choices
    labels = dict(MENU_ITEMS)
    related = dict(volume='control-sound', quality='quality', codec='troubleshoot-playback',
                   reload='troubleshoot-playback', live_catchup='troubleshoot-playback',
                   mute='control-sound', audio_channel='control-sound', danmaku_settings='chat-overlay',
                   danmaku_float='chat-pane', screenshot='take-snapshot', fullscreen='fullscreen',
                   plugins='install-plugins', edit_free_layout='choose-layout', switch_danmaku='chat-pane')
    return [(labels[item['id']], related.get(item['id'], 'start-watching'))
            for item in menu_choices(host.settings.get('tile_context_menu')) if item['enabled']]
