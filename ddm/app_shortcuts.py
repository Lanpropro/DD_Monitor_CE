"""Main window app shortcuts; window remains the only state and Qt lifetime owner."""
import sys
from shiboken6 import isValid
from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QCursor, QKeySequence, QShortcut, QWindow
from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QTextEdit, QWidget
from . import window_fullscreen
from .playback_controls import VolumeButton, VolumeSlider, apply_volume_wheel
from .sidebar_hit_test import widget_at
from .shortcut_actions import (
    DEFAULT_SHORTCUTS, DRAWING_SHORTCUTS, FULLSCREEN_VOLUME_SHORTCUTS,
    LAYOUT_HEIGHT_SHORTCUTS, LAYOUT_RESIZE_SHORTCUTS, WHEEL_SHORTCUTS,
    layout_wheel_delta, volume_wheel_delta, wheel_action_step
)
from .video_surface import VideoSurface


_SHORTCUT_EVENTS = frozenset((QEvent.ShortcutOverride, QEvent.KeyPress, QEvent.Wheel))
_LIVE_CURSOR = object()
_CLOSE_KEY_QUEUE_LIMIT_MS = 150


FLOAT_PLAYBACK_ACTIONS = ('focus', 'mute', 'audio_cycle', 'record', 'screenshot', 'video_danmaku', 'solo', 'danmaku_input')


class AppShortcuts(QObject):
    bindingsChanged = Signal(dict)

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.navigation = None
        self.panels = None
        self._fullscreen_toggle_finished = None
        self._queued_fullscreen_toggle = False
        self._close_key = None
        self._shortcut_fullscreen_tile = None
        self._close_layout_changed = None

    def start_listening(self) -> None:
        if not hasattr(self.host, '_shortcut_wheel_filter'):
            QApplication.instance().installEventFilter(self)
            self.host._shortcut_wheel_filter = True

    def refresh_shortcuts(self) -> None:
        host = self.host
        if not hasattr(host, "_shortcut_focus_connected"):
            application = QApplication.instance()
            assert isinstance(application, QApplication)
            application.focusChanged.connect(host._sync_input_shortcuts)
            host._shortcut_focus_connected = True
        for shortcut in getattr(host, "_window_shortcuts", []):
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        host._window_shortcuts = []
        self._close_key = None
        fullscreen_volume = (
            {host.shortcuts.get(key, DEFAULT_SHORTCUTS[key]) for key in FULLSCREEN_VOLUME_SHORTCUTS}
            if host._fullscreen_tile is not None else set()
        )
        sequences = [value for key, value in host.shortcuts.items()
                     if key not in WHEEL_SHORTCUTS + FULLSCREEN_VOLUME_SHORTCUTS + DRAWING_SHORTCUTS
                     and not key.startswith('pip_')]
        sequences.extend(fullscreen_volume)
        if host.shortcuts.get("danmaku_input") == "Return":
            sequences.append("Enter")
        presets = getattr(host, 'layout_presets', None)
        layout_sequences = presets.shortcuts() if presets is not None else {}
        sequences.extend(layout_sequences)
        plugins = getattr(host, 'plugins', None)
        plugin_keys = plugins.plugin_shortcuts() if hasattr(plugins, 'plugin_shortcuts') else {}
        sequences.extend(plugin_keys)
        tile = host._fullscreen_tile
        if tile is not self._shortcut_fullscreen_tile:
            self._shortcut_fullscreen_tile = tile
            if sys.platform == 'win32' and QApplication.platformName() == 'windows':
                self._close_layout_changed = window_fullscreen.keyboard_tick_ms()
        owners = (tile or host,)
        if tile is not None and tile.bottom.windowType() == Qt.Dialog:
            owners += (tile.bottom,)
        for sequence in dict.fromkeys(sequences):
            if not sequence:
                continue
            for owner in owners:
                shortcut = QShortcut(QKeySequence(sequence), owner)
                shortcut.setContext(Qt.WindowShortcut)
                shortcut.setAutoRepeat(False)
                shortcut.setProperty('folderToggle', sequence == host.shortcuts.get('toggle_folders'))
                shortcut.setProperty('videoScreenshot', sequence == host.shortcuts.get('screenshot'))
                shortcut.setProperty('fullscreenVolume', sequence in fullscreen_volume)
                shortcut.setProperty('layoutPreset', sequence in layout_sequences)
                shortcut.setProperty('pluginShortcut', sequence in plugin_keys)
                shortcut.setProperty("danmakuInput", sequence in (
                    host.shortcuts.get("danmaku_input"),
                    "Enter" if host.shortcuts.get("danmaku_input") == "Return" else ""))
                shortcut.activated.connect(lambda key=sequence: self._activate_shortcut(key))
                host._window_shortcuts.append(shortcut)
        for floating in host.wall.pane_danmaku.floating_windows():
            self.refresh_floating_shortcuts(floating)
        host._sync_input_shortcuts()
        self.bindingsChanged.emit(host.shortcuts)

    def refresh_floating_shortcuts(self, floating):
        shortcuts = getattr(self.host, 'shortcuts', DEFAULT_SHORTCUTS)
        actions = FLOAT_PLAYBACK_ACTIONS
        if self.host._fullscreen_tile is not None:
            actions += ('restore',) + FULLSCREEN_VOLUME_SHORTCUTS
        sequences = [shortcuts.get(action, DEFAULT_SHORTCUTS[action]) for action in actions]
        if shortcuts.get('danmaku_input') == 'Return':
            sequences.append('Enter')
        floating.configure_shortcuts(shortcuts.get('close_tile', DEFAULT_SHORTCUTS['close_tile']),
                                     sequences, self._forward_floating_shortcut)

    def _floating_shortcuts_target_tile(self):
        focused = QApplication.focusWidget()
        if (isinstance(focused, (QLineEdit, QPlainTextEdit, QTextEdit)) and not focused.isReadOnly()
                or QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None):
            return False
        tile = self.host._tile_under_cursor()
        if tile is None or not tile.room.get('room_id'):
            return False
        # A video rectangle can be underneath the chat itself or another app.
        hit = widget_at(QCursor.pos())
        return hit is not None and hit.window() in (tile.window(), tile.bottom)

    def _forward_floating_shortcut(self, sequence):
        if not self._floating_shortcuts_target_tile():
            return False
        self._activate_shortcut(sequence)
        return True

    def eventFilter(self, watched, event):
        # Share the application filter so polish, layout and paint events
        # cross the Qt/Python boundary only once for these three observers.
        event_type = event.type()
        if event_type in _SHORTCUT_EVENTS and self._shortcut_event(watched, event, event_type):
            return True
        panels = self.panels
        if panels is not None and event_type in panels.PANEL_EVENTS and isValid(panels):
            panels.eventFilter(watched, event)
        nav = self.navigation
        if (nav is not None and (event_type in nav.INPUT_EVENTS or nav.icon_drag.source is not None)
                and isValid(nav)):
            return nav.eventFilter(watched, event)
        return False

    def _shortcut_event(self, watched, event, event_type):
        if event_type in (QEvent.ShortcutOverride, QEvent.KeyPress) and self._tile_plugin_shortcut(watched, event):
            return True
        if event_type == QEvent.ShortcutOverride:
            if isinstance(watched, QWindow):
                self._queued_fullscreen_toggle = self._is_queued_fullscreen_toggle(watched, event)
            if isinstance(watched, (QWindow, QWidget)):
                close_key = QKeySequence(self.host.shortcuts.get('close_tile', ''))
                if close_key.count() == 1 and close_key[0] == event.keyCombination():
                    timestamp = event.timestamp()
                    if self._close_key is None or self._close_key[0] != timestamp:
                        receiver = watched if isinstance(watched, QWindow) else watched.window().windowHandle()
                        self._close_key = timestamp, self._close_key_point(receiver, event)
                else:
                    self._close_key = None
            floating = QApplication.activeWindow()
            if (floating is not None and floating.property('floatingDanmaku')
                    and floating.parentWidget() is self.host):
                # Leave keys such as arrows to the floating widgets before Qt matches them.
                floating.enable_playback_shortcuts(self._floating_shortcuts_target_tile())
        if event_type != QEvent.Wheel or not isinstance(watched, QWidget):
            return False
        host = self.host
        pip_window = host.picture_in_picture.floating
        if isinstance(watched, (VolumeButton, VolumeSlider)):
            owner = watched.parentWidget()
            while owner is not None:
                if owner is host or owner is pip_window:
                    apply_volume_wheel(watched, event, host.settings, host.shortcuts)
                    return True
                owner = owner.parentWidget()
            return False
        window = watched.window()
        in_pip = pip_window is not None and window is pip_window
        if not in_pip and window is not host and window is not host._fullscreen_tile:
            return False
        delta = layout_wheel_delta(event)
        if not delta:
            return False
        modifiers = event.modifiers()
        snap_grid = getattr(host.wall, 'snap_grid', None)
        free = getattr(host.wall, 'free_page', None) is not None
        if (not in_pip and modifiers and (free or snap_grid is not None and snap_grid.interactive())
                and QApplication.activePopupWidget() is None):
            height_step = wheel_action_step(host.shortcuts, LAYOUT_HEIGHT_SHORTCUTS, modifiers, delta)
            step = height_step or wheel_action_step(host.shortcuts, LAYOUT_RESIZE_SHORTCUTS, modifiers, delta)
            if step:
                point = host.wall.mapFromGlobal(event.globalPosition().toPoint())
                if free:
                    handled = (not event.buttons() and
                               self._free_wheel(watched, point, step, bool(height_step)))
                elif height_step and snap_grid.resize_danmaku_at(point, -height_step):
                    handled = True
                else:
                    tile = next((tile for tile in host.wall.visible_tiles() if tile.geometry().contains(point)), None)
                    handled = tile is not None and snap_grid.resize_tile(tile, step, height_only=bool(height_step))
                if handled:
                    event.accept()
                    return True
        change = volume_wheel_delta(event, host.settings, host.shortcuts)
        if not change:
            return False
        if not modifiers:
            if (not host.settings.get('hover_wheel_volume', False)
                    or not isinstance(watched, VideoSurface)
                    or not watched.rect().contains(event.position().toPoint())
                    or QApplication.activePopupWidget() is not None):
                return False
            tile = watched.parentWidget()
            if (not tile.room.get('room_id')
                    or in_pip and pip_window._tile_at(event.globalPosition().toPoint()) is not tile):
                return False
        else:
            tile = pip_window._tile_at(event.globalPosition().toPoint()) if in_pip else host._tile_under_cursor()
            if tile is None or (in_pip and not tile.room.get('room_id')):
                return False
        tile.adjust_volume(tile.volume + change)
        event.accept()
        return True

    def _free_wheel(self, watched, point, step, height_only):
        wall = self.host.wall
        if (not wall._border_interaction.drawing_active
                or wall.fullscreen_tile is not None or wall._fullscreen_layout_pending
                or wall.picture_in_picture_tiles is not None or wall._border_drag is not None
                or QWidget.mouseGrabber() is not None or QApplication.activeModalWidget() is not None
                or not (watched is wall or wall.isAncestorOf(watched))):
            return False
        return wall.layout_control.wheel_free_at(point, step, height_only)

    def _tile_plugin_shortcut(self, watched, event):
        active = QApplication.activeWindow()
        if active is None or QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return False
        if isinstance(QApplication.focusWidget(), (QLineEdit, QPlainTextEdit, QTextEdit)):
            return False
        fullscreen = self.host._fullscreen_tile
        tile = fullscreen or self.host._tile_under_cursor()
        if tile is None or not tile.isVisible() or tile.property('pictureInPicture'):
            return False
        windows = (tile.window(), tile.bottom.window())
        if active not in windows:
            return False
        if isinstance(watched, QWidget):
            if watched.window() not in windows:
                return False
        elif event.type() != QEvent.ShortcutOverride or not isinstance(watched, QWindow) or not any(
                watched is window.windowHandle() for window in windows):
            return False
        controls = getattr(tile, '_plugin_controls', None)
        target = controls.shortcut_target(event.keyCombination()) if controls is not None else None
        if target is None:
            return False
        event.accept()
        if event.type() == QEvent.KeyPress and not event.isAutoRepeat():
            if fullscreen is not None:
                tile.set_fullscreen_controls_hidden(False)
            else:
                tile.set_controls_visible(True)
            target.activate_shortcut()
        return True

    def _is_queued_fullscreen_toggle(self, receiver, event):
        finished = self._fullscreen_toggle_finished
        if finished is None or event.isAutoRepeat():
            return False
        host = self.host
        shortcut = QKeySequence(host.shortcuts.get('focus', ''))
        if shortcut.count() != 1 or shortcut[0] != event.keyCombination():
            return False
        now = window_fullscreen.keyboard_tick_ms()
        age = window_fullscreen.key_message_age_ms(event.timestamp(), now)
        if age is None or now - age >= finished:
            return False
        return receiver is host.windowHandle() or any(
            receiver is tile.windowHandle() or receiver is tile.bottom.windowHandle()
            for tile in host.wall.tiles) or any(
            receiver is floating.windowHandle() for floating in host.wall.pane_danmaku.floating_windows())

    def _close_key_point(self, receiver, event):
        if event.isAutoRepeat():
            return None
        timestamp = event.timestamp()
        if not timestamp or sys.platform != 'win32' or QApplication.platformName() != 'windows':
            return _LIVE_CURSOR
        now = window_fullscreen.keyboard_tick_ms()
        age = window_fullscreen.key_message_age_ms(timestamp, now)
        # Once the key is stale or crosses a fullscreen handoff, its old
        # screen position can refer to a different layout.
        if (age is None or age >= _CLOSE_KEY_QUEUE_LIMIT_MS
                or (self._close_layout_changed is not None and now - age < self._close_layout_changed)):
            return None
        return window_fullscreen.key_message_point(receiver, timestamp)

    def handle_key_press(self, sequence, event):
        if sequence and sequence == self.host.shortcuts.get('screenshot') and event.isAutoRepeat():
            return True
        if not sequence or sequence != self.host.shortcuts.get('close_tile'):
            return self.host._handle_shortcut(sequence)
        snapshot, self._close_key = self._close_key, None
        point = (snapshot[1] if snapshot is not None and snapshot[0] == event.timestamp()
                 else self._close_key_point(self.host.windowHandle(), event))
        return self.handle_shortcut(sequence, close_point=point)

    def _activate_shortcut(self, sequence):
        # Qt can match the shortcut again when it forwards the key to a QWidget.
        queued, self._queued_fullscreen_toggle = self._queued_fullscreen_toggle, False
        snapshot, self._close_key = self._close_key, None
        if sequence == self.host.shortcuts.get('close_tile'):
            if snapshot is not None:
                self.handle_shortcut(sequence, close_point=snapshot[1])
            elif sys.platform != 'win32' or QApplication.platformName() != 'windows':
                self.host._handle_shortcut(sequence)
        elif not queued or sequence != self.host.shortcuts.get('focus'):
            self.host._handle_shortcut(sequence)

    def sync_input_shortcuts(self, *_args) -> None:
        host = self.host
        editing = isinstance(QApplication.focusWidget(), (QLineEdit, QPlainTextEdit, QTextEdit))
        for shortcut in host._window_shortcuts:
            sequence = shortcut.key().toString()
            if shortcut.property('layoutPreset'):
                shortcut.setEnabled(not editing and host._fullscreen_tile is None)
            elif (shortcut.property('pluginShortcut') or sequence in ("Up", "Down") or shortcut.property("fullscreenVolume")
                    or shortcut.property("danmakuInput") or shortcut.property('folderToggle')
                    or shortcut.property('videoScreenshot')):
                shortcut.setEnabled(not editing)

    def tile_under_cursor(self, point=None):
        """鼠标现在压在哪一格的画面上（没有就 None）。

        **不能用 QApplication.widgetAt**：格子的画面区是 播放器 的原生窗口，不是 Qt
        控件；鼠标停在画面上时 widgetAt 拿不到那一格（顶多给回主窗口），
        于是 F（全屏）/ M / Alt+M 全都按不动 —— 用户报的「切换画布完全失效」
        就是这个。改成拿光标全局坐标和每个格子的矩形比，跟画面是不是原生窗口无关。
        """
        host = self.host
        if point is None:
            point = QCursor.pos()
        tiles = ([host._fullscreen_tile] if host._fullscreen_tile is not None else
                 host.wall.tiles if hasattr(host, "wall") else [])
        for tile in tiles:
            if not tile.isVisible():
                continue
            if tile.rect().contains(tile.mapFromGlobal(point)):
                return tile
        return None

    def handle_shortcut(self, pressed: str, *, close_point=_LIVE_CURSOR) -> bool:
        host = self.host
        if any(tile.plugin_interaction_active() for tile in host.wall.tiles if tile.isVisible()):
            return False
        shortcuts = host.shortcuts
        volume_up, volume_down = (shortcuts.get(key, DEFAULT_SHORTCUTS[key]) for key in FULLSCREEN_VOLUME_SHORTCUTS)
        if pressed and pressed == shortcuts.get('toggle_folders'):
            if isinstance(QApplication.focusWidget(), (QLineEdit, QPlainTextEdit, QTextEdit)):
                return False
            host.sidebar.toggle_all_folders()
        elif pressed and pressed in (volume_up, volume_down) and host._fullscreen_tile is not None:
            if isinstance(QApplication.focusWidget(), (QLineEdit, QPlainTextEdit, QTextEdit)):
                return False
            tile = host._fullscreen_tile
            tile.adjust_volume(tile.volume + (10 if pressed == volume_up else -10))
        elif pressed and pressed == shortcuts.get("focus"):
            if host._fullscreen_tile is not None:
                host._exit_fullscreen()
            else:
                tile = host._tile_under_cursor()
                if tile is None or not tile.room.get("room_id"):
                    return True
                host._on_fullscreen(tile)
            if sys.platform == 'win32' and QApplication.platformName() == 'windows':
                self._fullscreen_toggle_finished = window_fullscreen.keyboard_tick_ms()
        elif pressed and pressed == shortcuts.get("mute"):
            host._toggle_mute_under_cursor()
        elif pressed and pressed == shortcuts.get("audio_cycle"):
            host._cycle_audio_under_cursor()
        elif pressed and pressed == shortcuts.get("record"):
            tile = host._tile_under_cursor()
            if tile is not None and tile.room.get("room_id"):
                host._toggle_recording(tile)
        elif pressed and pressed == shortcuts.get('screenshot'):
            if isinstance(QApplication.focusWidget(), (QLineEdit, QPlainTextEdit, QTextEdit)):
                return False
            tile = host._tile_under_cursor()
            if tile is not None:
                tile.menu_control.capture_screenshot()
        elif pressed and pressed == shortcuts.get("video_danmaku"):
            tile = host._tile_under_cursor()
            if tile is not None:
                tile.danmaku_button.toggle()
        elif pressed and pressed == shortcuts.get("close_tile"):
            if close_point is None:
                return True
            point = QCursor.pos() if close_point is _LIVE_CURSOR else close_point
            panes = host.wall.pane_danmaku
            floats = panes.floating_windows()
            if floats and (widget := widget_at(point)) is not None and widget.window() in floats:
                return widget.window().close_selected_tab()
            if panes.remove_at(point):
                return True
            tile = (host._tile_under_cursor() if close_point is _LIVE_CURSOR
                    else self.tile_under_cursor(point))
            if tile is not None and tile.room.get("room_id"):
                tile.closeRequested.emit(tile.room)
        elif pressed and (pressed == shortcuts.get("danmaku_input") or (
                pressed == "Enter" and shortcuts.get("danmaku_input") == "Return")):
            for panel in host.wall.pane_danmaku.all_panels():
                if panel.isVisible() and panel.rect().contains(panel.mapFromGlobal(QCursor.pos())):
                    controls = getattr(panel, "_linked_controls", None) or panel._tile_controls
                    if controls is not None:
                        controls.focus_input()
                    return True
            tile = host._fullscreen_tile or host._tile_under_cursor()
            if tile is not None and tile.room.get("room_id"):
                if tile is host._fullscreen_tile:
                    host._fullscreen_cursor.start()
                    tile.set_fullscreen_controls_hidden(False)
                tile.focus_danmaku_input()
        elif pressed and pressed == shortcuts.get("solo"):
            host._toggle_solo_audio()
        elif pressed and pressed == shortcuts.get("restore") and host._fullscreen_tile:
            host._exit_fullscreen()
        else:
            presets = getattr(host, 'layout_presets', None)
            if pressed and presets is not None and (key := presets.shortcuts().get(pressed)):
                if isinstance(QApplication.focusWidget(), (QLineEdit, QPlainTextEdit, QTextEdit)):
                    return False
                return presets.apply(key)
            plugins = getattr(host, 'plugins', None)
            if pressed and hasattr(plugins, 'plugin_shortcuts'):
                callback = plugins.plugin_shortcuts().get(pressed)
                if callback and not isinstance(QApplication.focusWidget(), (QLineEdit, QPlainTextEdit, QTextEdit)):
                    callback()
                    return True
            return False
        return True

    def toggle_mute_under_cursor(self) -> None:
        """M：静音 / 取消静音鼠标所在的那一路（只动这一路，别的格子不变）。"""
        host = self.host
        target = host._tile_under_cursor()
        if target is None:
            return
        target.set_muted(not target.muted)
        target.show_audio_feedback()
        print(f"[快捷键] {target.room.get('uname')} "
              f"{'已静音' if target.muted else '已取消静音'}",
              file=sys.stderr, flush=True)

    def cycle_audio_under_cursor(self) -> None:
        """E：鼠标所在格子依次启用双声道、左声道、右声道、静音。"""
        target = self.host._tile_under_cursor()
        if target is not None:
            target.cycle_audio()

    def toggle_solo_audio(self) -> None:
        """Alt+M 只保留指针下画面的声音。没有画面时保留各路原有状态。"""
        host = self.host
        target = host._tile_under_cursor()
        if target is None or not target.room.get("room_id") or not target._player_active:
            return
        for tile in host.wall.tiles:
            tile.set_muted(tile is not target)
        print(f"[快捷键] 只保留 {target.room.get('uname')} 的声音",
              file=sys.stderr, flush=True)
