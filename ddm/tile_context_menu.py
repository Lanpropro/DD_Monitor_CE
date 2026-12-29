"""Tile context menu; mutable state and Qt ownership stay with Tile."""
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QLabel, QMenu, QVBoxLayout, QWidget, QWidgetAction
from .streamer_defaults import source_quality_option
from .tile_screenshot import TileScreenshot
from .playback_controls import VolumeSlider


class TileContextMenu:
    def __init__(self, host):
        self.host = host
        self._settings = None
        self._room_navigation = None
        self.screenshot = None

    def bind_room_navigation(self, settings, navigation):
        self._settings = settings
        self._room_navigation = navigation

    def bind_screenshot(self, players, settings, notices):
        self.screenshot = TileScreenshot(self.host, players, settings, notices)

    def capture_screenshot(self):
        if self.screenshot is not None:
            self.screenshot.capture()

    def add_layout_action(self, menu):
        tile = self.host
        wall = tile.parentWidget()
        if (not getattr(wall, 'free_page', None) or wall._border_interaction.drawing_active
                or wall.fullscreen_tile is not None or wall.picture_in_picture_tiles is not None):
            return

        def edit():
            from .free_layout_editor import FreeLayoutEditor
            if wall.free_page and tile in wall.tiles:
                editor = FreeLayoutEditor.open_on_wall(wall.window(), live=True)
                if editor is not None:
                    editor.sync(wall.tiles.index(tile))

        menu.addAction('继续编辑自由布局', lambda: QTimer.singleShot(0, tile, edit)).setData('edit_free_layout')

    def build_menu(self, *, menu_type, float_position=None) -> QMenu:
        QMenu = menu_type
        """右键菜单：音量滑条 + 画质 + 声道 + 常规操作。"""
        host = self.host
        settings = host._video_danmaku_global_settings if self._settings is None else self._settings
        independent = host.property('pictureInPictureIndependent')
        menu = QMenu(host)

        # 音量（菜单里嵌滑条）
        holder = QWidget()
        holder_layout = QVBoxLayout(holder)
        holder_layout.setContentsMargins(10, 6, 10, 4)
        holder_layout.setSpacing(4)
        volume_label = QLabel(f"音量 {host.volume}")
        volume_label.setObjectName("AppSubtitle")
        holder_layout.addWidget(volume_label)
        slider = VolumeSlider(holder, fixed_width=False)
        slider.setRange(0, 100)
        slider.setValue(host.volume)
        slider.setFixedWidth(170)
        slider.valueChanged.connect(lambda value: (
            volume_label.setText(f"音量 {value}"), host.set_volume_from_slider(value)))
        holder_layout.addWidget(slider)
        wrapper = QWidgetAction(menu)
        wrapper.setDefaultWidget(holder)
        wrapper.setData('volume')
        menu.addAction(wrapper)
        menu.addSeparator()

        if source_quality_option(host.quality_options) is not None:
            quality = menu.addAction(f"画质 · {host._quality_text()}")
            quality.setData('quality')
            quality.setEnabled(False)
        elif host.room.get('room_id'):
            quality_menu = menu.addMenu("画质")
            quality_menu.setStyleSheet('QMenu { min-width: 0; }')
            quality_menu.setToolTipsVisible(True)
            quality_menu.menuAction().setData('quality')
            for name, value in host._quality_choices():
                action = quality_menu.addAction(name)
                action.setToolTip(host._quality_name(value))
                action.setCheckable(True)
                action.setChecked(value == host.quality)
                action.triggered.connect(lambda _checked=False, v=value: host.set_quality(v))

        if str(host.room.get('room_id') or '').isdigit():
            catchup = menu.addAction('自动追帧（本场直播）')
            catchup.setData('live_catchup')
            catchup.setCheckable(True)
            catchup.setChecked(host.state_control.live_catchup_enabled(settings))
            catchup.setEnabled(bool(host.room.get('live')))
            catchup.triggered.connect(lambda checked: host.liveCatchupToggled.emit(checked))

        menu.addAction("当前窗口编解码设置…", host.codecSettingsRequested.emit).setData('codec')
        info = menu.addAction("直播流信息…", lambda: QTimer.singleShot(0, host, host.streamInfoRequested.emit))
        info.setEnabled(bool(host.room.get('room_id')))
        info.setData('stream_info')

        # 声道：0 默认、3 只左、4 只右、2 反向立体声、5 杜比。
        # 只有「只左 / 只右」能把两路画面分到两只耳朵，其余是原程序的音效档。
        audio_menu = menu.addMenu("声道")
        audio_menu.menuAction().setData('audio_channel')
        for name, value in (("默认（跟随片源）", 0), ("只播左声道", 3),
                            ("只播右声道", 4), ("反向立体声", 2), ("杜比矩阵下混（多声道源）", 5)):
            action = audio_menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(value == host.audio_channel)
            action.triggered.connect(lambda _checked=False, v=value: host.set_audio_channel(v))
        menu.addSeparator()
        menu.addAction("取消静音" if host.muted else "静音", host._toggle_mute).setData('mute')
        if not independent:
            menu.addAction("弹幕观看设置…", lambda: QTimer.singleShot(0, host,
                lambda: host.danmaku_settings_menu.open_at(
                    host.danmaku_button, host.video_danmaku.settings))).setData('danmaku_settings')
            if (host.open_danmaku_float is not None and not host.property('pictureInPicture')
                    and host.room.get('room_id')
                    and host.room.get('supports_live_danmaku') is not False):
                menu.addAction("打开弹幕浮窗",
                               lambda: host.open_danmaku_float(float_position)).setData('danmaku_float')
        menu.addAction("刷新重连", lambda: host.reloadRequested.emit(host.room)).setData('reload')
        if self.screenshot is not None and host.room.get('room_id'):
            capture = menu.addAction("截取直播画面", self.capture_screenshot)
            capture.setData('screenshot')
            capture.setEnabled(self.screenshot.playing_core() is not None)
        if not independent:
            menu.addAction("全屏查看", lambda: host.fullscreenRequested.emit(host)).setData('fullscreen')
        if host.plugin_actions:
            menu.addSeparator()
            for item in host.plugin_actions:
                label, callback = item
                action = menu.addAction(label, callback)
                action.setData(getattr(item, 'key', 'plugins'))
                if getattr(item, 'action_id', None):
                    action.setProperty('pluginActionId', item.action_id)
                    action.setProperty('defaultOff', getattr(item, 'default_off', False))
        if not independent:
            menu.addSeparator()
            if not (host.property("pictureInPicture") or host.property("fullscreen")):
                self.add_layout_action(menu)
                menu.addAction("切换为弹幕", host.paneEditRequested.emit).setData('switch_danmaku')
            menu.addAction("关闭这一路", lambda: host.closeRequested.emit(host.room)).setData('close')
        from .tile_menu import OPEN_ROOM_BROWSER, arrange_menu, menu_choices
        choices = settings.get('tile_context_menu')
        navigation = self._room_navigation
        if navigation is not None and any(entry['enabled'] and entry['id'] == OPEN_ROOM_BROWSER
                                          for entry in menu_choices(choices)):
            url = navigation.room_browser_url(host.room)
            if url:
                menu.addAction("用默认浏览器打开直播间",
                               lambda: navigation.open_room_browser(url)).setData(OPEN_ROOM_BROWSER)
        arrange_menu(menu, choices)
        return menu
