"""Live instances of the actual application controls, with private example state."""
from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path

from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QVBoxLayout, QWidget)

from ddm import config, theme
from ddm.settings_layout import SettingsSection
from ddm.ui import (ActionButton, AnimatedMenu, DisclosureButton, ElidedLabel,
                    NavigationButton, RoomStrip,
                    SettingsProgressBar, SettingsStack, page_header)
from .index import SCENES
from .surfaces import ROOM, Tile, surface


def strip(*controls, name=None, spacing=None):
    frame = QFrame()
    if name:
        frame.setObjectName(name)
    box = QHBoxLayout(frame)
    if spacing is not None:
        box.setSpacing(spacing)
    box.setContentsMargins(0, 0, 0, 0)
    for control in controls:
        box.addWidget(control)
        control.show()
    frame.adjustSize()
    return frame


def settings(key):
    from ddm.settings_appearance import AppearanceSettingsPage
    from ddm.settings_general import GeneralSettingsPage
    values = deepcopy(config.DEFAULT_SETTINGS)
    values['appearance_mode'] = 'light' if theme.is_light() else 'dark'
    if key in ('theme', 'palette'):
        page = AppearanceSettingsPage(values)
        items = [page.mode_control] if key == 'theme' else [page.theme_editor.swatch_palette]
        page.theme_editor.changed.disconnect(page._preferences_changed)
    else:
        page = GeneralSettingsPage(values)
        items = {
            'collapse': [page.folder_collapse_mode],
            'interval': [page.poll_stepper],
            'preview': [page._checks['preview_on_hover']],
            'initial-volume': [page.volume_slider, page.volume_label],
            'codec': [page.codec_editor.source_control],
            'decoder': [page.codec_editor.decode_control],
        }[key]
    sample = strip(*items)
    sample._gallery_owner = page
    sample.setProperty('sourceClass', type(items[0]).__name__)
    return sample


def tile(key):
    # The isolated tile owns state and geometry. No player or recorder is attached.
    owner = Tile(dict(ROOM, muted=False, volume=40, quality=10000))
    owner.resize(680, 360)
    owner._layout_areas()
    owner._layout_controls()
    top = key in ('quality', 'close', 'reconnect')
    items = {
        'pause': [owner.pause_button],
        'volume': [owner.volume_button, owner.volume_slider, owner.volume_label],
        'danmaku': [owner.danmaku_button, owner.danmaku_settings_button],
        'record': [owner.recording_button],
        'fullscreen': [owner.fullscreen_button],
        'quality': [owner.quality_button],
        'reconnect': [owner.reload_button],
        'close': [owner.close_button],
    }[key]
    button = items[0]
    if key == 'pause':
        button.clicked.connect(lambda: button.set_paused(not button.paused))
    elif key == 'volume':
        button.clicked.disconnect(owner._volume_clicked)
        button.clicked.connect(lambda: owner.set_muted(not owner.muted))
    elif key == 'danmaku':
        owner.danmaku_settings_button.clicked.disconnect()
    elif key == 'record':
        button.setCheckable(True)
        button.toggled.connect(lambda checked: owner.set_recording_state('record' if checked else ''))
    elif key == 'quality':
        button.clicked.disconnect(owner._open_quality_menu)
    elif key == 'close':
        button.clicked.disconnect(owner.controls_control.close_from_button)
    elif key == 'reconnect':
        button.clicked.disconnect()
        def refresh():
            button.set_refreshing(True)
            QTimer.singleShot(1000, button, lambda: button.set_refreshing(False))
        button.clicked.connect(refresh)
    frame = strip(*items, name='TileControls' if top else 'TileBottom',
                  spacing=6 if top else owner.bottom.layout().spacing())
    frame.layout().setContentsMargins(owner.bottom.layout().contentsMargins())
    if top:
        # The tile positions the top buttons absolutely on every resize.
        owner.deleteLater()
    else:
        frame._gallery_owner = owner
    frame.setProperty('sourceClass', type(button).__name__)
    return frame


def sidebar(key):
    from ddm.sidebar_widgets import Sidebar
    owner = Sidebar([])
    nav = owner.navigation
    if key == 'sidebar-menu':
        # Use the native menu builder without opening a desktop popup.
        class PreviewMenu(AnimatedMenu):
            def popup(self, *args):
                self.ensurePolished()

        nav._menu = lambda button: PreviewMenu(owner)
        nav.open_manage_menu()
        menu = nav.menu
        size = menu.sizeHint()
        return surface(menu, width=size.width(), height=size.height())
    if key == 'sidebar-filter':
        group = QButtonGroup()
        for button in (nav.all_button, nav.live_button):
            button.clicked.disconnect()
            group.addButton(button)
        sample = strip(nav.all_button, nav.live_button, spacing=nav.filters.layout().spacing())
        group.setParent(sample)
    elif key == 'sidebar-multi':
        sample = owner.batch_button
        sample.clicked.disconnect()
    elif key == 'sidebar-toggle':
        sample = owner.toggle_button
        sample.clicked.disconnect()
        sample.ensurePolished()
        sample.setProperty('gallerySize', nav.manage_button.size())
        sample.clicked.connect(lambda: sample.set_orientation(False, not sample.collapsed))
    else:
        sample = owner.search
        sample.textChanged.disconnect(owner.apply_filter)
        margins = owner._column.layout().contentsMargins()
        sample.setFixedWidth(theme.SIDEBAR_WIDTH - margins.left() - margins.right())
    sample.setParent(None)
    sample._gallery_owner = owner
    return sample


def extra(key):
    if key == 'cache-action':
        from ddm.cache_settings import CacheRefreshButton
        button = CacheRefreshButton()
        def spin():
            button.set_refreshing(True)
            QTimer.singleShot(1200, button, lambda: button.set_refreshing(False))
        button.clicked.connect(spin)
        return button
    if key == 'update-progress':
        bar = SettingsProgressBar()
        bar.setFixedWidth(410)
        bar.setValue(64)
        return bar
    if key == 'loading-placeholder':
        from ddm.ui import LoadingPlaceholder
        sample = LoadingPlaceholder('正在加载…')
        sample.setFixedSize(360, 200)
        sample.setProperty('displayOnly', True)
        return sample
    if key == 'plugin-disclosure':
        button = DisclosureButton()
        button.setText('详情')
        button.setObjectName('PluginDetailsButton')
        return button
    if key in ('danmaku-font', 'scale-curve'):
        from ddm.settings_danmaku import DanmakuSettingsPage
        page = DanmakuSettingsPage(deepcopy(config.DEFAULT_SETTINGS))
        if key == 'danmaku-font':
            sample = page.font_box
        else:
            sample = page.sections.section('danmaku_curve')
            sample.setFixedWidth(792)
        sample.setParent(None)
        sample._gallery_owner = page
        return sample
    if key == 'danmaku-color':
        from ddm.video_danmaku_settings import VideoDanmakuSettings
        menu = VideoDanmakuSettings()
        menu.apply_settings(deepcopy(config.DEFAULT_SETTINGS))
        return surface(menu.color_button, menu, width=380, height=560)
    if key == 'plugin-tabs':
        if find_spec('ddm.plugin_action_ui'):
            from ddm.plugin_action_ui import PluginNavigation, PluginActionButton
            tabs = PluginNavigation(PluginActionButton('装载插件'))
            tabs.setFixedWidth(720)
            return tabs
        from ddm.ui import SegmentedControl
        return SegmentedControl([('installed','已安装'), ('store','插件商店')])
    if key == 'settings-nav':
        from ddm.settings_categories import WindowPreferences
        from ddm.settings_navigation import SettingsNavigation
        from ddm.settings_pages import SETTINGS_PAGES
        container = QDialog()
        container.setProperty('settingsGlassWindow', True)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(9, 9, 9, 9)

        class PreviewNavigation(SettingsNavigation):
            # The native row delegate asks its navigation for the settings window.
            def window(self):
                return self.parentWidget() or super().window()

        nav = PreviewNavigation(SETTINGS_PAGES, container)
        nav.set_footer_icon(config.DEFAULT_SETTINGS.get('app_icon_style'))
        nav.search.hide()  # The real dialog puts this field in its title bar.
        layout.addWidget(nav)
        stack = SettingsStack(container)
        examples = {
            'appearance': ('主题与颜色', ('theme', 'palette')),
            'playback': ('编解码', ('codec', 'decoder')),
            'streamer_defaults': ('关注与预览', ('interval', 'preview')),
        }
        for name, title in SETTINGS_PAGES:
            hint, keys = examples.get(name, ('', ()))
            page = QWidget(stack)
            body = QVBoxLayout(page)
            body.addLayout(page_header(title, hint))
            if not hint:
                if name == 'general':
                    body.addWidget(WindowPreferences(dict(config.DEFAULT_SETTINGS)))
                body.addStretch()
                stack.addWidget(page)
                continue
            section = SettingsSection(hint)
            for i, control in enumerate(keys):
                section.grid.addWidget(QLabel(SCENES[control][1]), i*2, 0, 1, 2)
                item = settings(control)
                item._gallery_owner.setParent(item)
                item._gallery_owner.hide()
                section.grid.addWidget(item, i*2+1, 0, 1, 2)
            body.addWidget(section)
            stack.addWidget(page)
        layout.addWidget(stack, 1)
        nav.nav.currentRowChanged.connect(lambda index: stack.show_page(index, True) if index >= 0 else None)
        nav.nav.setCurrentRow(0)
        container.setMinimumSize(640, 752)
        container.setProperty('sourceClass', 'SettingsNavigation')
        return container
    if key == 'avatar-strip':
        avatars = RoomStrip()
        avatars.setFixedWidth(theme.SIDEBAR_WIDTH - 24)
        image = QPixmap(str(Path(config.REPO) / 'assets/logo.svg'))
        avatars.set_rooms([{'room_id': '1','uname':'小岚','live':True,'pinned':True},
                           {'room_id': '2','uname':'阿海','live':True},
                           {'room_id': '3','uname':'星河','live':False}], faces={'3':image})
        return avatars
    if key == 'elided-title':
        title = ElidedLabel('直播源与弹幕增强插件 v1.2.0')
        title.setObjectName('PluginName')
        title.setTextFormat(Qt.PlainText)
        title.setToolTip(title.text())
        title.setFixedWidth(132)
        return title
    raise KeyError(key)


def icons(key):
    from ddm import settings_navigation, folder_icons, sidebar_navigation
    panel = QWidget()
    grid = QGridLayout(panel)
    entries = []
    for name in sidebar_navigation.PATHS:
        button = NavigationButton(name, name)
        if name in ('more', 'plus', 'filter_all', 'filter_live', 'multiselect'):
            button.setFixedSize(26, 26)
        entries.append(button)
    for name in settings_navigation.ICONS:
        image = QPixmap(40, 40)
        image.fill(Qt.transparent)
        with QPainter(image) as painter:
            settings_navigation._icon(painter, name, QRectF(0,0,40,40), theme.qcolor(theme.TEXT1))
        button = ActionButton()
        button.setIcon(QIcon(image))
        button.setToolTip(name)
        entries.append(button)
    for name, title in zip(folder_icons.ICON_NAMES, folder_icons.NAMES):
        button = ActionButton()
        folder = dict(type='normal', icon=dict(type='builtin', name=name, color=''))
        button.setIcon(folder_icons.folder_icon(folder, panel))
        button.setToolTip(title)
        entries.append(button)
    assets = Path(config.REPO)/'assets'
    for path in [assets/'logo.svg', *sorted((assets/'platforms').glob('*'))]:
        if path.suffix in ('.ico','.svg','.png'):
            button = ActionButton()
            button.setIcon(QIcon(str(path)))
            button.setToolTip(path.stem)
            entries.append(button)
    for i, button in enumerate(entries):
        if not isinstance(button, NavigationButton):
            button.setFixedSize(40, 36)
        grid.addWidget(button, i//10, i%10)
    return panel
