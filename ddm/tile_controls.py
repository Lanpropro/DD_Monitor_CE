"""Tile controls; mutable state and Qt ownership stay with Tile."""
import time
from PySide6.QtCore import QEvent, QObject, QPoint, QTimer, Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton
from . import motion
from .fullscreen_cursor import set_native_cursor
from .widget_support import TILE_BAR_HEIGHT, _repolish


class WallControlHover(QObject):
    """Start the existing per-tile hover handling when native Enter arrives late."""

    def __init__(self, wall):
        super().__init__(wall)
        self.wall = wall
        self.timer = QTimer(self)
        # Native video can miss Enter during a quick pass across a tile.
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setInterval(8)
        self.timer.timeout.connect(self.sync)
        wall.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Show:
            self.timer.start()
        elif event.type() == QEvent.Hide:
            self.timer.stop()
        return False

    def sync(self):
        wall = self.wall
        if not wall.window().isActiveWindow() and not any(
                tile.bottom.windowed_overlay and tile.bottom.isActiveWindow() for tile in wall.tiles):
            return
        point = QCursor.pos()
        if not wall.rect().contains(wall.mapFromGlobal(point)):
            return
        for tile in wall.tiles:
            if not tile.isVisible() or not tile.rect().contains(tile.mapFromGlobal(point)):
                continue
            if (not tile.property('fullscreen') and not tile.property('pictureInPicture')
                    and (not tile._control_hover_timer.isActive()
                         or (not tile._overlay_visible and tile._control_pointer != point))):
                tile._poll_control_hover()
            return


class TileControls:
    def __init__(self, host):
        self.host = host

    def plugin_interaction_active(self) -> bool:
        host = self.host
        controls = getattr(host, '_plugin_controls', None)
        return controls.interaction_active() if controls is not None else False

    def volume_clicked(self) -> None:
        host = self.host
        # Windows can restore the bar's last editor when its tool window activates.
        focus = QApplication.focusWidget()
        if isinstance(focus, QLineEdit) and host.bottom.isAncestorOf(focus):
            host.setFocus(Qt.MouseFocusReason)
            if host.bottom.isWindow():
                host.activateWindow()
        host._toggle_mute()

    def _fullscreen_close_keeps_room(self) -> bool:
        parent = self.host.parentWidget()
        settings = getattr(parent.window(), 'settings', {}) if parent is not None else {}
        return settings.get('fullscreen_close_action') == 'exit_fullscreen'

    def sync_close_button_tooltip(self) -> None:
        host = self.host
        label = "关闭这一路"
        if host.property('fullscreen'):
            label = "退出全屏" if self._fullscreen_close_keeps_room() else "关闭直播格并退出全屏"
        host.close_button.setToolTip(label)

    def close_from_button(self) -> None:
        host = self.host
        if not host.property('fullscreen'):
            host.closeRequested.emit(host.room)
            return
        if host.room.get('room_id') and not self._fullscreen_close_keeps_room():
            host.closeRequested.emit(host.room)
        if host.property('fullscreen'):
            host.fullscreenRequested.emit(host)

    def show_volume_popup(self) -> None:
        host = self.host
        if not host.volume_button.isVisible() or not host.volume_slider.isHidden():
            return
        host._volume_hide_timer.stop()
        host.volume_menu.ensurePolished()
        host.volume_menu.adjustSize()
        anchor = host.volume_button.mapToGlobal(QPoint(host.volume_button.width() // 2, 0))
        screen = host.screen().availableGeometry()
        x = max(screen.left(), min(anchor.x() - host.volume_menu.width() // 2,
                                  screen.right() - host.volume_menu.width() + 1))
        host.volume_menu.move(x, max(screen.top(), anchor.y() - host.volume_menu.height() - 4))
        host.volume_menu.show()
        host.volume_menu.raise_()

    def hide_volume_popup_if_outside(self) -> None:
        host = self.host
        if host.vertical_volume.isSliderDown():
            host._volume_hide_timer.start()
            return
        point = QCursor.pos()
        if any(widget.rect().contains(widget.mapFromGlobal(point))
               for widget in (host.volume_button, host.volume_menu)):
            return
        host.volume_menu.hide()

    def set_fullscreen_controls_hidden(self, hidden: bool, *, hide_bar: bool = True) -> None:
        host = self.host
        target = 1.0 if hidden and hide_bar and host.property("fullscreen") else 0.0
        if hidden == getattr(host, "_fullscreen_controls_hidden", False) and target == host._bar_target:
            return
        if target == 0.0 and host._bar_target == 1.0:
            host.volume_feedback.hide_volume()
        host._bar_clock.stop()
        host._bar_animation.stop()
        host._fullscreen_controls_hidden = hidden
        host._bar_target = target
        host.set_controls_visible(not hidden)
        if host.property("fullscreen") and motion.enabled():
            host.bottom.show()
            host._layout_areas()
            host._bar_animation.blockSignals(True)
            host._bar_animation.setCurrentTime(0)
            host._bar_animation.setStartValue(host._bar_progress)
            host._bar_animation.setEndValue(target)
            host._bar_animation.blockSignals(False)
            host._bar_animation.start()
            # Advance this QWidget slide independently of Quick's shared
            # animation clock, which stopped ticking in captured re-entries.
            host._bar_animation.pause()
            host._bar_started = time.monotonic()
            host._bar_clock.start()
        else:
            host._slide_fullscreen_bar(target)
            host._layout_areas()

    def advance_bar_animation(self) -> None:
        host = self.host
        duration = host._bar_animation.duration()
        elapsed = min(duration, round((time.monotonic() - host._bar_started) * 1000))
        host._bar_animation.setCurrentTime(elapsed)
        if elapsed >= duration:
            host._bar_clock.stop()
            host._bar_animation.stop()

    def slide_fullscreen_bar(self, progress) -> None:
        host = self.host
        host._bar_progress = float(progress)
        height = TILE_BAR_HEIGHT + host.bottom.timeline_height
        offset = round(height * host._bar_progress)
        host.bottom.set_tile_geometry(0, host.height() - height + offset,
                                      host.bottom.width(), host.bottom.height())
        if host.bottom.qt_composited:
            host.bottom.setWindowOpacity(1.0 - host._bar_progress)
        host.bottom.setVisible(host._bar_progress < 1.0 or host._bar_target == 0.0)
        badge = getattr(host, 'activity_badge', None)
        if badge is not None:
            badge.place()
        if host.video_caption is not None:
            host.video_caption.sync_geometry()
        host.bottom.raise_()

    def set_controls_visible(self, visible: bool) -> None:
        host = self.host
        visible = (visible and not host.property('pictureInPicture')
                   and not getattr(host, "_fullscreen_controls_hidden", False))
        visible = bool(visible)
        host._overlay_visible = visible
        if host.controls.windowed_overlay:
            host.controls.sync_windowed_visibility()
        else:
            host.controls.setVisible(visible)
        bar = getattr(host, 'intimacy_bar', None)
        if bar is not None:
            bar.sync_overlay_visibility()
        ready = getattr(host, "_overlay_ready", False)
        if visible and ready and host.bottom.windowed_overlay:
            # Windowed hover only reveals the existing bar and badges. Video,
            # covers and the native player keep their current geometry.
            was_exposed = host.bottom.controls_exposed()
            host.bottom.sync_windowed_visibility()
            if (not was_exposed and host.bottom.controls_exposed()
                    and getattr(host.window(), 'settings', {}).get('windowed_auto_hide_controls', False)):
                host.volume_feedback.hide_volume()
            host.presentation_control.layout_hover_badges()
            host.raise_overlays()
        elif visible and ready:
            host._layout_areas()
        else:
            host.bottom.sync_windowed_visibility()
            host.presentation_control.layout_status_badges()
            if visible:
                host._layout_controls()
                host.raise_overlays()
                host._round_video()
        badge = getattr(host, 'activity_badge', None)
        if badge is not None:
            badge.place()
        if visible:
            host._controls_hide_timer.stop()
            host._sync_control_hover()
            host._control_hover_timer.start()
        else:
            if host.property("fullscreen") or not host._normal_hover_active:
                host._control_hover_timer.stop()
            host._set_control_hover(None)
            host._round_video()                  # 收起来就把视频遮罩补回圆角

    def set_control_hover(self, hovered: QPushButton | None) -> None:
        """同步一份不依赖原生窗口 enter/leave 的悬停状态。"""
        host = self.host
        for button in (host.quality_button, host.reload_button, host.close_button):
            active = button is hovered
            if button.property("hovered") is active:
                continue
            button.setProperty("hovered", active)
            _repolish(button)
            button.update()

    def sync_control_hover(self, global_pos: QPoint | None = None) -> None:
        host = self.host
        global_pos = global_pos or QCursor.pos()
        hovered = None
        for button in (host.quality_button, host.reload_button, host.close_button):
            local = button.mapFromGlobal(global_pos)
            if button.rect().contains(local):
                hovered = button
                break
        host._set_control_hover(hovered)

    def poll_control_hover(self, *, native_cursor) -> None:
        set_native_cursor = native_cursor
        host = self.host
        if host.property('pictureInPicture'):
            host._restore_normal_cursor()
            host._normal_hover_active = False
            host.set_controls_visible(False)
            host._control_hover_timer.stop()
            return
        if not host.isVisible():
            host._restore_normal_cursor()
            host._normal_hover_active = False
            host._control_hover_timer.stop()
            return
        if host.property("fullscreen"):
            host._restore_normal_cursor()
            host._normal_hover_active = False
            host._sync_control_hover()
            return
        position, now = QCursor.pos(), time.monotonic()
        protected = (host.plugin_interaction_active() or QApplication.activePopupWidget() is not None
                     or QApplication.activeModalWidget() is not None or bool(QApplication.mouseButtons())
                     or QApplication.overrideCursor() is not None
                     or (host.bottom.windowed_overlay and host.volume_menu.isVisible()))
        if protected:
            host._restore_normal_cursor()
            host._control_last_move = now
            return
        local = host.mapFromGlobal(position)
        if not host.rect().contains(local):
            host._restore_normal_cursor()
            host._normal_hover_active = False
            host.set_controls_visible(False)
            return
        moved = not host._normal_hover_active or position != host._control_pointer
        host._normal_hover_active = True
        host._control_pointer = position
        hover_widgets = (host.controls, *host.info_rail.sections, host.bottom)
        bar = getattr(host, 'intimacy_bar', None)
        if bar is not None:
            hover_widgets += (bar,)
        over_controls = any(widget.isVisible() and widget.rect().contains(widget.mapFromGlobal(position))
                            for widget in hover_widgets
                            if widget is not host.bottom or host.bottom.controls_exposed())
        over_video = not over_controls and host.childAt(local) in (host.video, host.info_rail)
        if moved or over_controls:
            self.restore_normal_cursor(native_cursor=native_cursor, moving=moved and over_video)
            host._control_last_move = now
            if not host._overlay_visible:
                host.set_controls_visible(True)
        elif now - host._control_last_move >= host.CONTROL_IDLE_SECONDS:
            if host._overlay_visible:
                host.set_controls_visible(False)
            if (over_video and host._player_active and not host.paused
                    and not host._interactive_resize and host.window().isActiveWindow()
                    and not host.property('keepWindowedVideoCursor')):
                if not host._normal_cursor_hidden:
                    host._normal_cursor = host.video.cursor() if host.video.testAttribute(Qt.WA_SetCursor) else None
                    host.video.setCursor(Qt.BlankCursor)
                    host._normal_cursor_hidden = True
                set_native_cursor(Qt.BlankCursor, host.video)
            else:
                host._restore_normal_cursor()
        if host._overlay_visible:
            host._sync_control_hover(position)

    def restore_normal_cursor(self, *, native_cursor, moving=False) -> None:
        host = self.host
        if host._normal_cursor_hidden:
            if host._normal_cursor is None:
                host.video.unsetCursor()
            else:
                host.video.setCursor(host._normal_cursor)
            host._normal_cursor_hidden = False
            host._normal_cursor = None
        elif not moving or host.property('keepWindowedVideoCursor'):
            return
        # Leaving a tile resets its Qt state outside its HWND. Reapply the cursor
        # on movement over the video itself, never over its buttons or editors.
        if (host.isVisible() and QApplication.overrideCursor() is None
                and (moving or host.childAt(host.mapFromGlobal(QCursor.pos())) is host.video)):
            native_cursor(host.video.cursor().shape(), host.video)

    def hide_controls_if_outside(self) -> None:
        host = self.host
        if (host.plugin_interaction_active() or QApplication.activePopupWidget() is not None
                or QApplication.activeModalWidget() is not None or QApplication.mouseButtons()
                or (host.bottom.windowed_overlay and host.volume_menu.isVisible())):
            return
        local = host.mapFromGlobal(QCursor.pos())
        if host.rect().contains(local):
            return
        host.set_controls_visible(False)

    def show_danmaku_actions(self, text, position):
        host = self.host
        from .danmaku_actions import show_comment_menu
        room_id = str(host.room.get('room_id') or '')
        host.video_danmaku._menu_open = True
        def finished():
            host.video_danmaku._menu_open = False
            host.video_danmaku._poll_hover()

        def restore():
            if isinstance(text, dict) and str(host.room.get('room_id') or '') == room_id:
                host.video_danmaku.add_event(text)

        show_comment_menu(host, text, getattr(host, '_plugin_controls', None), position, finished, restore)

    def open_clicked_danmaku(self, event):
        host = self.host
        start = getattr(host, '_press_pos', None)
        if event.button() == Qt.LeftButton:
            host._press_pos = None
        position = event.globalPosition().toPoint()
        return (event.button() == Qt.LeftButton and start is not None
                and (host.mapFromGlobal(position) - start).manhattanLength() < QApplication.startDragDistance()
                and host.video_danmaku.open_actions_at(position))

    def focus_danmaku_input(self) -> None:
        host = self.host
        controls = getattr(host, '_plugin_controls', None)
        if controls is not None:
            if host.bottom.windowed_overlay and not host.bottom.controls_exposed():
                host._control_last_move = time.monotonic()
                host.set_controls_visible(True)
            # The overlaid bar is a separate tool window. setFocus alone
            # only records a pending focus child while the video stays active.
            if host.bottom.isWindow() and controls.widget.isVisible():
                host.bottom.activateWindow()
            controls.focus_input()
