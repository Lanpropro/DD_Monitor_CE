"""Live instances of the actual application controls, with private example state."""
from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path

from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QVBoxLayout, QWidget)

from ddm import config, theme
from ddm.settings_layout import SettingsSection
from ddm.ui import (ActionButton, AnimatedMenu, BarIconButton, DisclosureButton, ElidedLabel,
                    FontSelectControl, NavigationButton, RoomStrip, ScaleCurveControl,
                    SettingsProgressBar, SettingsStack, SidebarToggleButton, page_header)
from .index import SCENES
from .surfaces import surface


def strip(*controls):
    frame = QFrame()
    box = QHBoxLayout(frame)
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
    from ddm.playback_controls import (DanmakuSettingsButton, DanmakuToggleButton, PauseButton,
        RecordingButton, RefreshButton, TileButton, VolumeButton, VolumeSlider)
    # Never connect these buttons to a real player or recorder.
    if key == 'pause':
        button = PauseButton()
        button.clicked.connect(lambda: button.set_paused(not button.paused))
        items = [button]
    elif key == 'volume':
        speaker = VolumeButton(size=26)
        slider = VolumeSlider(fixed_width=False)
        slider.setRange(0, 100)
        slider.setFixedWidth(86)
        value = QLabel()
        value.setObjectName('TileTitle')
        speaker.setCheckable(True)
        def sync():
            speaker.set_state(speaker.isChecked(), slider.value())
            value.setText(str(slider.value()))
        slider.valueChanged.connect(sync)
        speaker.clicked.connect(sync)
        slider.setValue(40)
        items = [speaker, slider, value]
    elif key == 'danmaku':
        button = DanmakuToggleButton('弹')
        button.setObjectName('TileToggle')
        button.setFixedSize(34, 26)
        button.setCheckable(True)
        button.setChecked(True)
        items = [button, DanmakuSettingsButton()]
    elif key == 'reconnect':
        button = RefreshButton(object_name='TileCtrl')
        def refresh():
            button.set_refreshing(True)
            QTimer.singleShot(1000, button, lambda: button.set_refreshing(False))
        button.clicked.connect(refresh)
        items = [button]
    else:
        text = {'record':'● 录制', 'fullscreen':'⛶', 'quality':'原画', 'close':'×'}[key]
        button = RecordingButton(text) if key == 'record' else TileButton(text)
        button.setObjectName('TileCtrl')
        button.setFixedSize({'record':64,'fullscreen':28,'quality':64,'close':theme.TILE_CONTROL_HEIGHT}[key],
                            theme.TILE_CONTROL_HEIGHT if key in ('quality','close') else 26)
        if key == 'record':
            button.setCheckable(True)
            def record(checked):
                button.setProperty('recording', checked)
                button.setText('■ 停止' if checked else '● 录制')
                button.style().unpolish(button)
                button.style().polish(button)
            button.toggled.connect(record)
        items = [button]
    for item in items:
        if isinstance(item, TileButton):
            item.setProperty('tileButton', True)
    frame = strip(*items)
    frame.setObjectName('TileControls' if key in ('quality','close','reconnect') else 'TileBottom')
    frame.setProperty('sourceClass', type(items[0]).__name__)
    frame.layout().setContentsMargins(10, 5, 10, 5)
    return frame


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
        bar.setFixedWidth(244)
        bar.setValue(64)
        return bar
    if key == 'plugin-disclosure':
        button = DisclosureButton()
        button.setText('详情')
        button.setObjectName('PluginDetailsButton')
        return button
    if key == 'danmaku-font':
        font = FontSelectControl()
        font.setCurrentFont(QFont('Microsoft YaHei UI'))
        return font
    if key == 'danmaku-color':
        from ddm.video_danmaku_settings import VideoDanmakuSettings
        menu = VideoDanmakuSettings()
        menu.apply_settings(deepcopy(config.DEFAULT_SETTINGS))
        return surface(menu.color_button, menu, width=380, height=560)
    if key == 'scale-curve':
        return ScaleCurveControl()
    if key == 'plugin-tabs':
        if find_spec('ddm.plugin_action_ui'):
            from ddm.plugin_action_ui import PluginNavigation, PluginActionButton
            return PluginNavigation(PluginActionButton('装载插件'))
        from ddm.ui import SegmentedControl
        return SegmentedControl([('installed','已安装'), ('store','插件商店')])
    if key == 'settings-nav':
        from ddm.settings_navigation import SettingsNavigation
        container = QWidget()
        layout = QHBoxLayout(container)
        nav = SettingsNavigation([('general','常规'),('appearance','外观')], container)
        nav.search.hide()  # The real dialog puts this field in its title bar.
        layout.addWidget(nav)
        stack = SettingsStack(container)
        for title, hint in [('常规','设置播放与声音'), ('外观','更改主题和颜色')]:
            page = QWidget(stack)
            body = QVBoxLayout(page)
            body.addLayout(page_header(title, hint))
            section = SettingsSection(hint)
            for i, control in enumerate(('preview', 'initial-volume') if title == '常规' else ('theme', 'palette')):
                section.grid.addWidget(QLabel(SCENES[control][1]), i*2, 0, 1, 2)
                section.grid.addWidget(settings(control), i*2+1, 0, 1, 2)
            body.addWidget(section)
            stack.addWidget(page)
        layout.addWidget(stack, 1)
        nav.nav.currentRowChanged.connect(lambda index: stack.show_page(index, True) if index >= 0 else None)
        nav.nav.setCurrentRow(0)
        container.setMinimumSize(590, 344)
        container.setProperty('sourceClass', 'SettingsNavigation')
        return container
    if key == 'sidebar-toggle':
        toggle = SidebarToggleButton()
        toggle.clicked.connect(lambda: toggle.set_orientation(False, not toggle.collapsed))
        return toggle
    if key == 'sidebar-filter':
        group = QButtonGroup()
        buttons = []
        for name, title in [('filter_all','全部直播间'), ('filter_live','仅显示直播中')]:
            button = NavigationButton(title, name)
            group.addButton(button)
            button.setCheckable(True)
            button.setChecked(name == 'filter_all')
            buttons.append(button)
        frame = strip(*buttons)
        group.setParent(frame)
        return frame
    if key == 'sidebar-multi':
        multi = BarIconButton('多选', 'check')
        multi.setObjectName('BarIcon')
        multi.setProperty('sidebarCompact', True)
        multi.set_icon_mode(True)
        multi.setFixedSize(22, 22)
        multi.setCheckable(True)
        return multi
    if key == 'avatar-strip':
        avatars = RoomStrip()
        image = QPixmap(str(Path(config.REPO) / 'assets/logo.svg'))
        avatars.set_rooms([{'room_id': '1','uname':'小岚','live':True,'pinned':True},
                           {'room_id': '2','uname':'阿海','live':True},
                           {'room_id': '3','uname':'星河','live':False}], faces={'3':image})
        return avatars
    if key == 'sidebar-menu':
        menu = AnimatedMenu()
        menu.addAction('多选管理').setCheckable(True)
        menu.addAction('刷新关注状态')
        menu.addSeparator()
        menu.addAction('全部展开文件夹')
        menu.addAction('全部折叠文件夹')
        menu.addSeparator()
        menu.addMenu('默认分组排序')
        return surface(menu, width=210, height=175)
    if key == 'elided-title':
        title = ElidedLabel('直播源与弹幕增强插件 v1.2.0')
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
        entries.append(NavigationButton(name, name))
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
        button.setFixedSize(40,36)
        grid.addWidget(button, i//10, i%10)
    return panel
