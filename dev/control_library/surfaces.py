"""Construct the application's own surfaces with local example data only."""
from types import SimpleNamespace

from PySide6.QtCore import QObject, QPoint, QRect, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QScrollArea, QWidget
from ddm import config, layouts, theme
from ddm.account_widgets import AccountRow
from ddm.audio_normalization_ui import AudioNormalizationEditor
from ddm.cache_settings import CachePie
from ddm.caption_toolbar import CaptionToolbar
from ddm.danmaku_widgets import DanmakuPanel
from ddm.follow_import_ui import FollowImportDelegate, FollowImportItem, FollowImportList
from ddm.folder_icons import FolderIconDialog
from ddm.layout_picker import LayoutPicker
from ddm.notification_center import NotificationButton
from ddm.picture_in_picture_audio import AudioRow
from ddm.pip_preview import CompositionPreview
from ddm.pip_window import PictureInPictureTools
from ddm.playback_badges import LoadingIndicator
from ddm.room_add_followed import FollowedRoomPicker
from ddm.room_add_panel import RoomAddPanel
from ddm.room_presets_ui import RoomPresetsPage
from ddm.settings_danmaku_blocking import BlockedUsersEditor
from ddm.settings_diagnostics import DiagnosticsPage
from ddm.settings_plugins import PluginRemovePrompt
from ddm.settings_recording import RecordingSettingsPage
from ddm.settings_shortcuts import ShortcutSettingsPage
from ddm.settings_window import SettingsWindow
from ddm.sidebar_folders import FollowFolderButton
from ddm.sidebar_item import NavItem
from ddm.skin_gallery import SkinGallery
from ddm.stream_info import StreamInfoDialog
from ddm.super_chat_widgets import SuperChatCard
from ddm.system_tray import CloseWindowDialog
from ddm.tile_menu import MenuOrderList, MENU_ITEMS
from ddm.tile_widgets import Tile
from ddm.tray_preview import TrayLayoutPreview
from ddm.update_notice import UpdateNotice
from ddm.wall_quick_settings import WallQuickSettingsMenu
from ddm.wall_removal import RemovalMenu
from ddm.workspace_controls import WorkspaceControls

from ddm.caption_preview import CaptionPlacementPreview
from ddm.danmaku_actions import CommentToolbar
from ddm.danmaku_float_window import DanmakuFloatSlot
from ddm.pane_source_picker import SourcePicker
from ddm.settings_notifications import NoticeBlurPreview
from ddm.settings_streamer_profiles import StreamerProfileCard
from ddm.settings_theme_editor import SettingsThemeEditor
from ddm.sidebar_folders import SmartFolderDialog
from ddm.skin_preview import SkinPreview
from ddm.user_notice import UserNoticeDialog

ROOM = dict(room_id='10001', uname='小岚', title='午后直播', live=True)
SECOND = dict(room_id='10002', uname='阿海', title='聊天', live=False)
FOLDER = dict(id='local', name='默认分组', type='normal', color='', icon='')
NOTHING = lambda *args, **kwargs: None


class SidebarFixture(QWidget):
    folders = [FOLDER]
    side = 'left'

    def __init__(self):
        super().__init__()
        self.list_box = QWidget(self)
        self.search = QLineEdit(self)
        self.scroll = QScrollArea(self)

    def default_folder(self):
        return FOLDER

    def folder_for(self, room_id):
        return FOLDER['id']

    def get_folder(self, folder_id):
        return FOLDER

    def items(self):
        return [SimpleNamespace(room=room, thumb=SimpleNamespace(face_pixmap=QPixmap)) for room in (ROOM, SECOND)]

    create_folder = toggle_folder = NOTHING


class EmbeddedLayoutPicker(LayoutPicker):
    """An embedded picker must not intercept clicks outside the preview."""
    def showEvent(self, event):
        super().showEvent(event)
        QApplication.instance().removeEventFilter(self)
        # The popup's original mask predates the layout's final size.
        self.clearMask()

    def closeEvent(self, event):
        event.ignore()


class RemovalFixture(QObject):
    def __init__(self, host):
        super().__init__(host)
        self.host = host

    select = undo = remove_selected = sync = NOTHING


def surface(widget, root=None, *, width, height, live=False):
    owner = root or widget
    owner.setAttribute(Qt.WA_DontShowOnScreen)
    owner.setAttribute(Qt.WA_ShowWithoutActivating)
    owner.resize(width, height)
    if live:
        widget.setMinimumSize(widget.minimumSize().expandedTo(widget.minimumSizeHint()))
        if root is None:
            widget.setMinimumWidth(max(width, widget.minimumWidth()))
            widget.setMinimumHeight(max(height, widget.minimumHeight()))
        widget.resize(width if root is None else widget.sizeHint().width(),
                      height if root is None else widget.sizeHint().height())
        if root is not None:
            widget.setParent(None)
            widget._gallery_owner = root
        return widget
    # Keep popups, account, file and playback actions out of the live host.
    if isinstance(widget, LoadingIndicator):
        pixels = QPixmap(widget.size())
        pixels.fill(Qt.transparent)
        with QPainter(pixels) as painter:
            widget._render_badge(painter)
    else:
        owner.show()
        if owner.layout():
            owner.layout().activate()
        targets = getattr(widget, '_capture_controls', None)
        if targets:
            rect = QRect()
            for target in targets:
                rect = rect.united(QRect(target.mapTo(widget, QPoint()), target.size()))
            pixels = widget.grab(rect.adjusted(-5,-4,5,4).intersected(widget.rect()))
        else:
            pixels = widget.grab()
    owner.hide()
    while owner.parentWidget() is not None:
        owner = owner.parentWidget()
    owner.deleteLater()
    image = QLabel()
    image.setPixmap(pixels)
    image.setProperty('readOnlySample', True)
    image.setProperty('sourceClass', type(widget).__name__)
    return image


def following(key):
    if key == 'room-search':
        sidebar = SidebarFixture()
        followed = FollowedRoomPicker(sidebar, None)
        followed.load(set())
        return surface(followed.search, followed, width=300, height=150, live=True)
    if key in ('room-add', 'replace-room'):
        sidebar = SidebarFixture()
        from ddm.sidebar_navigation import AddRoomButton
        sidebar.navigation = SimpleNamespace(add_button=AddRoomButton(sidebar))
        sidebar.collapsed = False
        inline = RoomAddPanel(sidebar)
        QApplication.instance().removeEventFilter(inline)
        inline.folder_button.setText('默认分组')
        inline.entry.setPlainText('10001')
        if key == 'replace-room':
            anchor = QWidget(sidebar)
            anchor.resize(320, 240)
            anchor.room = SECOND
            anchor.wall_seamless = False
            inline._replacing = True
            inline._set_replacement_tile(anchor)
        return surface(inline, width=300, height=140 if key == 'replace-room' else 94)
    if key == 'room-picker':
        sidebar = SidebarFixture()
        followed = FollowedRoomPicker(sidebar, None)
        followed.load(set())
        return surface(followed, width=382, height=184)
    if key == 'follow-import':
        import_list = FollowImportList()
        import_list.setItemDelegate(FollowImportDelegate(set(), import_list))
        for row, room in enumerate((ROOM, SECOND)):
            item = FollowImportItem(room['uname'])
            item.setData(Qt.UserRole, room)
            item.setData(Qt.UserRole + 1, room['room_id'])
            item.setData(Qt.UserRole + 3, row)
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if row == 0 else Qt.Unchecked)
            import_list.addItem(item)
        return surface(import_list, width=270, height=156, live=True)
    if key == 'follow-card':
        nav = NavItem(dict(ROOM), 0)
        nav.set_select_mode(True)
        nav.set_selected(True)
        return surface(nav, width=260, height=58, live=True)
    if key == 'folder-head':
        folder_sidebar = SidebarFixture()
        folder = FollowFolderButton(folder_sidebar, FOLDER['id'])
        folder.setText('默认分组')
        return surface(folder, folder_sidebar, width=235, height=42)
    if key == 'folder-edit':
        return surface(FolderIconDialog(FOLDER), width=430, height=360)
    if key == 'function-hub':
        workspace = WorkspaceControls(SidebarFixture())
        workspace.sidebar.removeEventFilter(workspace)
        workspace.popup.removeEventFilter(workspace)
        return surface(workspace.popup, width=294, height=160)
    if key == 'account-menu':
        account = AccountRow()
        account.set_account('示例账号', uid='10001')
        return surface(account, width=245, height=34)
    raise KeyError(key)


def playback(key):
    if key == 'layout-picker':
        picker = EmbeddedLayoutPicker(layouts.DEFAULT_LAYOUT)
        picker.setProperty('sourceClass', 'LayoutPicker')
        return surface(picker, width=480, height=490, live=True)
    if key == 'room-preset':
        host = SimpleNamespace(room_presets={'version': 1, 'items': []}, room_preset_snapshot=lambda: {})
        parent = QWidget()
        presets = RoomPresetsPage(host, parent)
        presets.name_form.show()
        return surface(presets, parent, width=390, height=156)
    if key == 'wall-remove':
        host = QWidget()
        removal = RemovalMenu(RemovalFixture(host))
        removal.layout_name.setText('当前布局 · 双画面')
        removal.remove_button.setText('移除所选')
        return surface(removal, width=370, height=168)
    if key == 'wall-quick':
        wall_owner = QWidget()
        wall = WallQuickSettingsMenu(wall_owner)
        wall.volume.setValue(48)
        wall.volume_value.setText('48')
        wall.ensurePolished()
        size = wall.sizeHint()
        return surface(wall, width=size.width(), height=size.height())
    if key == 'pip-composer':
        composition = CompositionPreview()
        composition.set_panes(['小岚', '阿海'], 2, [16 / 9, 16 / 9])
        return surface(composition, width=250, height=126, live=True)
    if key == 'pip-tools':
        owner = QWidget()
        owner.controller = SimpleNamespace(pinned=False, manage=NOTHING)
        owner._set_reordering = owner._pin = owner.return_to_monitor = NOTHING
        return surface(PictureInPictureTools(owner), width=136, height=24)
    if key == 'pip-audio':
        audio = AudioRow('小岚', 0, NOTHING, NOTHING, None)
        audio.sync(40, False, 0)
        return surface(audio, width=190, height=36, live=True)
    if key == 'volume-popup':
        tile = Tile({'room_id':'10001','muted':False,'volume':40, 'quality':10000})
        tile.vertical_volume.setValue(40)
        tile.volume_menu.adjustSize()
        return surface(tile.volume_menu, width=55, height=130)
    if key == 'stream-state':
        return surface(LoadingIndicator(text='连接中…'), width=180, height=58)
    if key == 'stream-info':
        info = StreamInfoDialog(lambda: dict(room='示例直播间', width=1920, height=1080, fps=60, codec='h264'))
        return surface(info, width=480, height=390)
    if key == 'caption-tools':
        from ddm.video_caption import CaptionStyle
        caption_owner = QWidget()
        caption_owner._owner = caption_owner
        caption_owner._style = CaptionStyle()
        caption_owner.qt_composited = False
        toolbar = CaptionToolbar(SimpleNamespace(caption=caption_owner))
        toolbar.show()
        return surface(toolbar, caption_owner, width=220, height=38)
    if key == 'danmaku-panel':
        panel = DanmakuPanel()
        panel.body.setPlainText('小岚：晚上好\n阿海：欢迎来到直播间')
        return surface(panel, width=270, height=114)
    if key == 'super-chat':
        card = SuperChatCard()
        card.resize(250, 118)
        card.set_event(dict(id='1', uname='小岚', price=30, end_time=4102444800, message='感谢直播，今天也很开心！'))
        return surface(card, width=250, height=118, live=True)
    raise KeyError(key)


def system(key):
    if key == 'shortcut-edit':
        shortcut = ShortcutSettingsPage({})
        return surface(shortcut._rows['mute'], shortcut, width=850, height=700, live=True)
    if key == 'settings-caption':
        shell = SettingsWindow()
        return surface(shell.window_header, shell, width=480, height=270)
    if key == 'close-choice':
        return surface(CloseWindowDialog(), width=420, height=170)
    if key == 'cache-pie':
        pie = CachePie()
        kinds = list(pie.values)
        pie.values[kinds[0]] = {'bytes': 75 * 1024 * 1024, 'files': 64}
        if len(kinds) > 1:
            pie.values[kinds[1]] = {'bytes': 25 * 1024 * 1024, 'files': 12}
        return surface(pie, width=214, height=214, live=True)
    if key == 'skin-library':
        skin = SkinGallery()
        skin.refresh()
        return surface(skin, width=320, height=126)
    if key == 'blocked-users':
        return surface(BlockedUsersEditor([]), width=380, height=182, live=True)
    if key == 'audio-response':
        audio_editor = AudioNormalizationEditor()
        return surface(audio_editor.preview_panel, audio_editor, width=680, height=350, live=True)
    if key == 'menu-order':
        menu_order = MenuOrderList(items=MENU_ITEMS[:3])
        menu_order.set_choices([dict(id=key, enabled=True) for key, _ in MENU_ITEMS[:3]])
        return surface(menu_order, width=290, height=135, live=True)
    if key == 'notices':
        notice_owner = QWidget()
        notice_button = NotificationButton(notice_owner)
        notices = notice_button.center
        notices.add('示例直播间开播了', kind='live', callback=NOTHING)
        return surface(notices, width=320, height=170)
    if key == 'update-notice':
        update_owner = QWidget()
        update = UpdateNotice(update_owner)
        update.title.setText('发现新版本')
        return surface(update, width=320, height=116)
    if key == 'tray-layout':
        tray = TrayLayoutPreview()
        tray.set_snapshot(dict(aspect=16 / 9, panes=[
            dict(rect=(0, 0, .5, 1), kind='video', title='小岚', occupied=True),
            dict(rect=(.5, 0, .5, 1), kind='danmaku', title='弹幕', occupied=True),
        ]))
        return surface(tray, width=260, height=160, live=True)
    if key == 'record-path':
        recording = RecordingSettingsPage(dict(config.DEFAULT_SETTINGS))
        recording.directory.setText('C:/示例/录制')
        storage = recording.directory.parentWidget()
        storage._capture_controls = [recording.directory, recording.browse]
        return surface(storage, recording, width=790, height=680)
    if key == 'diagnostic-form':
        diagnostic = DiagnosticsPage(dict(config.DEFAULT_SETTINGS))
        diagnostic.images.addItem('示例截图.png')
        attachment = diagnostic.images.parentWidget()
        attachment._capture_controls = [diagnostic.images, diagnostic.add_images, diagnostic.remove_image]
        return surface(attachment, diagnostic, width=790, height=680)
    if key == 'plugin-remove':
        return surface(PluginRemovePrompt('示例插件'), width=440, height=145)
    raise KeyError(key)


def extensions(key):
    if key == 'appearance-page':
        from ddm.settings_material_editor import SettingsMaterialEditor
        from ddm.settings_navigation import SettingsNavigation
        window = SettingsWindow()
        nav = SettingsNavigation([('general','常规'), ('appearance','外观'), ('danmaku','弹幕')], window)
        nav.nav.setCurrentRow(1)
        window.window_header.set_search(nav.search)
        window.body_layout.addWidget(nav)
        window.body_layout.addWidget(SettingsMaterialEditor(dict(config.DEFAULT_SETTINGS)), 1)
        return surface(window, width=724, height=422)
    if key == 'drawing':
        from ddm.free_layout_tools import GridOptions
        return surface(GridOptions(), width=335, height=140, live=True)
    if key == 'monitor-panel':
        from ddm.streamer_monitor_panel import StreamerMonitorPanel
        monitor = StreamerMonitorPanel()
        entries = [SimpleNamespace(room_id=r['room_id'], name=r['uname'], live=r['live'],
                   state='monitoring', platform='bilibili', schedule_hint='', account_id='',
                   display_room_id='', started_at=None) for r in (ROOM, SECOND)]
        monitor.read_rows = lambda: entries
        monitor.refresh()
        return surface(monitor, width=316, height=150, live=True)
    if key == 'replay-panel':
        from ddm.wall_replay_dialog import ReplaySelection
        host = QWidget()
        host.sidebar = SidebarFixture()
        host.wall = SimpleNamespace(tiles=[], pane_danmaku=SimpleNamespace(wall_widgets=list))
        host.settings = dict(config.DEFAULT_SETTINGS)
        replay = ReplaySelection(host, {}, set(), {}, individual=False, shared_minutes=5)
        return surface(replay, width=430, height=360)
    if key == 'tile-bar':
        tile = Tile(dict(ROOM, muted=False, volume=40, quality=10000))
        tile.bottom.setFixedSize(680, 36)
        return surface(tile.bottom, tile, width=680, height=360)
    if key == 'smart-folder':
        sidebar = SidebarFixture()
        sidebar.SORT_MODES = [('custom', '自定义'), ('frequent', '常看优先')]
        sidebar.rooms = lambda: [ROOM, SECOND]
        smart = SmartFolderDialog(sidebar, dict(FOLDER, rule={'status': 'live'}))
        return surface(smart, width=480, height=410)
    if key == 'account-platform':
        from ddm.follow_import_ui import ImportPlatformTabs
        tabs = ImportPlatformTabs([('bilibili','B站'),('douyin','抖音'),('douyu','斗鱼'),
                                   ('huya','虎牙'),('twitch','Twitch'),('youtube','YouTube')])
        tabs.set_current('bilibili')
        tabs.selectionRequested.connect(tabs.set_current)
        return surface(tabs, width=550, height=40, live=True)
    if key == 'danmaku-source':
        panel = DanmakuPanel()
        wall = QWidget()
        class Entry:
            def __init__(self, room):
                self.room = dict(room, platform='bilibili')
        one, two = Entry(ROOM), Entry(dict(SECOND, live=True))
        local_faces = []
        for room, color in ((ROOM,'#4c6ef5'),(SECOND,'#158669')):
            face = QPixmap(24, 24)
            face.fill(theme.qcolor(color))
            local_faces.append(SimpleNamespace(room=room, thumb=SimpleNamespace(face_pixmap=lambda pixmap=face: pixmap)))
        wall.sidebar = SimpleNamespace(items=lambda: local_faces)
        source = SourcePicker(panel, SimpleNamespace(cell_tiles=lambda: {0:one,1:two}, bindings=dict,
            wall=wall, target=lambda _: one, send_target=lambda _: one, cell_for_tile=lambda _: 0, floating={}))
        from ddm.ui import NavigationButton
        panel.float_button = NavigationButton('弹出弹幕栏', 'pip', panel.header)
        panel.header.layout().insertWidget(panel.header.layout().indexOf(source), panel.float_button)
        source.refresh()
        source.set_expanded(True, animate=False)
        return surface(panel.header, panel, width=310, height=130)
    if key == 'comment-actions':
        return surface(CommentToolbar(), width=320, height=44)
    if key == 'danmaku-float':
        float_owner = QWidget()
        float_slot = DanmakuFloatSlot(float_owner, NOTHING)
        float_slot.resize(256, 105)
        float_slot.setVisible(True)
        return surface(float_slot, float_owner, width=256, height=105)
    if key == 'caption-placement':
        return surface(CaptionPlacementPreview(), width=335, height=190, live=True)
    if key == 'theme-editor':
        return surface(SettingsThemeEditor(dict(config.DEFAULT_SETTINGS)), width=395, height=194, live=True)
    if key == 'skin-parts':
        return surface(SkinPreview(), width=450, height=320, live=True)
    if key == 'notice-blur':
        return surface(NoticeBlurPreview(), width=260, height=100, live=True)
    if key == 'streamer-profile':
        profile = StreamerProfileCard(SimpleNamespace(
            clip_recording_available=False, windows_notice_available=False,
            rooms={'10001': {'name': '小岚'}, '10002': {'name': '阿海'}},
            entries={'10001': {'volume': 40}, '10002': {}}, expanded=set(),
            requests={}, qualities={}), ['10001','10002'], None)
        return surface(profile, width=365, height=94)
    if key == 'startup-notice':
        notice = UserNoticeDialog()
        notice._capture_controls = [notice.content, notice.confirm_button]
        return surface(notice, width=640, height=620)
    if key == 'settings-material':
        from ddm.settings_material_editor import SettingsMaterialEditor
        material = SettingsMaterialEditor(dict(config.DEFAULT_SETTINGS, settings_glass_enabled=True))
        return surface(material, width=580, height=331, live=True)
    raise KeyError(key)
