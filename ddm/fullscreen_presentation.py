"""Present the existing video in an owned window or in the main capture window."""
import os

from PySide6.QtCore import QByteArray, QEvent, QObject, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QRegion
from PySide6.QtWidgets import QApplication

from . import window_fullscreen
from .widget_support import _repolish


class FullscreenPresentation(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.tile = None
        self._owner_hidden = False
        self._windowed_state = None
        self._windowed_geometry = QByteArray()
        self._maximized_frame = None
        self._content_geometry = None
        self._restore_update_held = False
        self._restore_update_timer = QTimer(self, singleShot=True, timerType=Qt.PreciseTimer)
        self._restore_update_timer.timeout.connect(self._resume_restore_when_ready)
        window.installEventFilter(self)

    def restore_window_geometry(self, geometry):
        if not self.window.restoreGeometry(geometry):
            return False
        # A playback session never resumes from the main window's geometry.
        if self.window.isFullScreen():
            self.window.setWindowState(self.window.windowState() & ~Qt.WindowFullScreen)
        self.save_window_geometry()
        return True

    def save_window_geometry(self):
        # Native frame restoration can finish after leave(). Keep the last
        # windowed snapshot until both the presentation and Qt have exited.
        if self._windowed_state is None and not self.window.isFullScreen():
            self._windowed_geometry = self.window.saveGeometry()
        return self._windowed_geometry

    def _skip_covered_sidebar(self, _previous, focused):
        sidebar = self.window.sidebar
        if (focused is not None and focused.window() is self.window
                and (focused is sidebar or sidebar.isAncestorOf(focused))):
            self.tile.setFocus(Qt.OtherFocusReason)

    def _set_comments_changing(self, active):
        wall = self.window.wall
        if wall._quick_danmaku_layer is not None:
            wall._quick_danmaku_layer.set_presentation_changing(active)
        for pane in wall.tiles:
            pane.video_danmaku.super_chat_overlay.set_presentation_changing(active)

    def _hide_wall(self, tile):
        for pane, visible in self._visible:
            if pane is not tile and visible:
                pane.hide()
        for border in self._borders:
            border.hide()

    def _restore_wall(self, tile, *, repaint_covered_bars=False):
        for pane, visible in self._visible:
            if pane is not tile:
                pane.setVisible(visible)
                if repaint_covered_bars and visible and pane in self.window.wall.tiles:
                    # Paint native bars before the independent fullscreen window uncovers them.
                    pane.bottom.repaint()
        for border in self._borders:
            border.show()

    def _hold_restore_update(self):
        if self.window.updatesEnabled():
            self._restore_update_held = True
            # A native frame change can paint before the Qt Resize, even if an
            # UpdateRequest was deferred. Hold the shared backing store itself.
            self.window.setUpdatesEnabled(False)

    def _resume_restore_when_ready(self):
        window = self.window
        if not window.isVisible() or window.isMinimized() or window_fullscreen.client_size_matches(window):
            self._finish_restore_update()
        else:
            self._restore_update_timer.start(16)

    def _finish_restore_update(self):
        self._restore_update_timer.stop()
        if self._restore_update_held:
            self._restore_update_held = False
            self.window.setUpdatesEnabled(True)

    def enter(self, tile, geometry=None):
        self._finish_restore_update()
        wall = self.window.wall
        in_main_window = (geometry is None and QApplication.platformName() == 'windows'
                          and os.environ.get('DDM_FULLSCREEN_WINDOW_CAPTURE') != '0')
        geometry = QRect(geometry if geometry is not None else self.window.screen().geometry())
        self.tile = tile
        self._flags, self._geometry = tile.windowFlags(), QRect(tile.geometry())
        self._show_without_activating = tile.testAttribute(Qt.WA_ShowWithoutActivating)
        self._grid_enabled = wall.grid.isEnabled()
        panes = wall.pane_danmaku
        # A covered docked chat can stay in the wall's backing store throughout
        # fullscreen, so its text has no deferred first paint on return.
        panels = set(panes.all_panels())
        wall_widgets = [widget for widget in panes.wall_widgets() if in_main_window
                        or widget not in panels
                        or not geometry.contains(QRect(widget.mapToGlobal(QPoint()), widget.size()))]
        if in_main_window:
            self.save_window_geometry()
            self._windowed_state = self.window.windowState() & ~Qt.WindowFullScreen
            root = self.window.centralWidget()
            self._root_layout_enabled = root.layout().isEnabled()
            self._content_geometry = QRect(self.window._content.geometry())
            root.layout().setEnabled(False)
            sidebar_search = self.window.sidebar.find_shortcut
            self._sidebar_search_enabled = sidebar_search.isEnabled()
            sidebar_search.setEnabled(False)
            application = QApplication.instance()
            application.focusChanged.connect(self._skip_covered_sidebar)
            self._skip_covered_sidebar(None, application.focusWidget())
            wall_widgets.append(self.window.empty_hint)
        self._visible = [(pane, pane.isVisible()) for pane in (*wall.tiles, *wall_widgets)]
        # Embedded peers can change visibility behind the selected video. Tool
        # windows have their own stacking order and must leave before expansion.
        self._covered_tiles = [pane for pane in wall.tiles if in_main_window and pane is not tile
                               and pane.isVisible() and not pane.isWindow()]
        self._visible = [(pane, visible) for pane, visible in self._visible if pane not in self._covered_tiles]
        # Borders parented to covered peers already follow their owner's visibility.
        self._borders = [border for border in wall._pane_borders.values()
                         if border.parentWidget() not in self._covered_tiles and border.isVisible()]
        self._owner_hidden = False
        wall._fullscreen_layout_pending = True
        wall.grid.setEnabled(False)
        wall._relayout_timer.stop()
        wall._resize_timer.stop()
        wall.fullscreen_tile = tile
        self._set_comments_changing(True)
        wall._sync_danmaku_controls()
        tile.installEventFilter(self)
        bar = tile.bottom
        bar_visible = bar.windowed_overlay or not bar.isHidden()
        tile._presentation_changing = True
        try:
            bar.hide()
            if in_main_window:
                for peer in self._covered_tiles:
                    if peer.bottom.windowed_overlay:
                        peer.bottom.hide()
                if bar_visible and not bar.qt_composited:
                    # Flush the strip the native child bar used to cover before
                    # Windows can expose it at a different client origin.
                    tile.repaint(bar.geometry())
                # Keep the video in its original HWND hierarchy for window capture.
                geometry = QRect(QPoint(), geometry.size())
            else:
                flags = Qt.Window | Qt.FramelessWindowHint
                background = (self._show_without_activating
                              or self.window.testAttribute(Qt.WA_ShowWithoutActivating)
                              or self.window.windowFlags() & Qt.WindowDoesNotAcceptFocus)
                tile.setAttribute(Qt.WA_ShowWithoutActivating, bool(background))
                if background:
                    flags |= Qt.WindowDoesNotAcceptFocus
                tile.hide()
                tile.setWindowFlags(flags)
            tile.setProperty('fullscreen', True)
            _repolish(tile)
            if not in_main_window:
                tile.winId()
            if in_main_window:
                tile.raise_()
            # A rounded native window region stays at the old pixel size when
            # its HWND grows. Fullscreen is rectangular from its first resize.
            fullscreen_region = QRegion(QRect(QPoint(), geometry.size()))
            tile.video_danmaku.surface_control.prepare_fullscreen()
            tile.video.setMask(fullscreen_region)
            tile.video_danmaku.setMask(fullscreen_region)
            if in_main_window:
                self._hide_wall(tile)
            tile.setGeometry(geometry)
            # Expose the existing video HWND before rebuilding the native bar.
            tile.presentation_control.layout_video_area()
            tile.show()
            for peer in self._covered_tiles:
                peer.hide()
            if in_main_window:
                # The sidebar stays laid out at its normal size under the wall.
                # Moving the content preserves the native ancestry of every video.
                content = self.window._content
                content.raise_()
                content.setGeometry(geometry)
                content.layout().activate()
                if self._windowed_state & Qt.WindowMaximized:
                    self._maximized_frame = window_fullscreen.enter(self.window)
                else:
                    self.window.setWindowState(Qt.WindowFullScreen)
            else:
                tile.raise_()
        finally:
            tile._presentation_changing = False
        tile._layout_areas()
        if bar.qt_composited:
            bar.setWindowOpacity(0.0)
        bar.setVisible(bar_visible)
        # Exposing a new native bar can dispatch the owner's old native resize.
        if bar.qt_composited and bar_visible:
            bar.prepare_fullscreen_frame()
            if tile.geometry() != geometry:
                size_changed = tile.size() != geometry.size()
                tile.setGeometry(geometry)
                if size_changed:
                    tile._layout_areas()
                else:
                    bar.sync_owner_position()
                bar.prepare_fullscreen_frame()
            bar.setWindowOpacity(1.0)
        if not tile.window().testAttribute(Qt.WA_ShowWithoutActivating):
            tile.activateWindow()
        for notice in tuple(getattr(self.window, '_notices', ())):
            notice.set_presentation_owner(tile.window())
        dialog = getattr(self.window, '_stream_info_dialogs', {}).get(tile)
        if dialog is not None:
            dialog.set_presentation_owner(tile.window())
            if dialog.isVisible():
                dialog.raise_()
        panes.set_floating_fullscreen_owner(tile.window())
        if not in_main_window:
            # Keep the wall visible until the independent video covers it.
            self._hide_wall(tile)
        layer = wall._quick_danmaku_layer
        if layer is not None:
            if not wall.free_overlay_region.isEmpty():
                layer.set_child_occlusion(QRegion())
            if in_main_window:
                layer.resize()
            else:
                layer.set_presentation_window(tile)
        self._set_comments_changing(False)

    def leave(self):
        tile = self.tile
        if tile is None:
            return
        native_bar = tile.bottom.qt_composited
        in_main_window = self._windowed_state is not None
        wall = self.window.wall
        layer = wall._quick_danmaku_layer
        self._set_comments_changing(True)
        if in_main_window:
            # Rebuild the hidden bar while the existing video still fills the
            # main window, so the restored video needn't wait for its controls.
            tile._presentation_changing = True
            try:
                tile._bar_clock.stop()
                tile._bar_animation.stop()
                tile.bottom.hide()
                tile.bottom.set_fullscreen(False,
                    windowed_overlay=tile.presentation_control.windowed_bar_over_video())
            finally:
                tile._presentation_changing = False
            self._hold_restore_update()
            if self._maximized_frame is not None:
                window_fullscreen.exit(self.window, self._maximized_frame)
                self._maximized_frame = None
            else:
                self.window.setWindowState(self._windowed_state)
            self._windowed_state = None
            # Prepare the peers while the fullscreen video still covers them.
            for peer in self._covered_tiles:
                peer.show()
        else:
            wall.pane_danmaku.set_floating_fullscreen_owner(None)
            self._restore_wall(tile, repaint_covered_bars=native_bar)
        dialog = getattr(self.window, '_stream_info_dialogs', {}).get(tile)
        if dialog is not None:
            # Detach before changing the tile's native window flags on exit.
            dialog.set_presentation_owner(self.window)
        if not in_main_window and layer is not None:
            layer.set_presentation_window(None)
        tile.removeEventFilter(self)
        if in_main_window:
            QApplication.instance().focusChanged.disconnect(self._skip_covered_sidebar)
            self.window.sidebar.find_shortcut.setEnabled(self._sidebar_search_enabled)
        self.tile = None
        for notice in tuple(getattr(self.window, '_notices', ())):
            notice.set_presentation_owner(self.window)
        tile._presentation_changing = True
        try:
            tile.bottom.hide()
            if not in_main_window:
                tile.hide()
            tile.setProperty('fullscreen', False)
            _repolish(tile)
            if not in_main_window:
                tile.setWindowFlags(self._flags)
                tile.setAttribute(Qt.WA_ShowWithoutActivating, self._show_without_activating)
            tile.setGeometry(self._geometry)
            tile.presentation_control.layout_video_area()
            if in_main_window:
                content = self.window._content
                content.setGeometry(self._content_geometry)
                content.layout().activate()
                self._content_geometry = None
                # Qt can still report the fullscreen height for the central
                # widget after the native client has returned to maximized size.
                # Keep the restored controls inside the client before peers show.
                root = self.window.centralWidget()
                size = root.size().boundedTo(self.window.contentsRect().size())
                if root.size() != size:
                    root.resize(size)
                root.layout().setEnabled(self._root_layout_enabled)
            for pane, visible in self._visible:
                if pane is tile:
                    pane.setVisible(visible)
                    break
        finally:
            tile._presentation_changing = False
        if in_main_window:
            # The normal wall can now show without the fullscreen-sized video.
            self._restore_wall(tile)
            if layer is not None:
                layer.resize()
            wall.update()
            wall.pane_danmaku.set_floating_fullscreen_owner(None)
        wall.fullscreen_tile = None
        for peer in self._covered_tiles:
            peer.bottom.sync_windowed_visibility()
            peer.controls.sync_windowed_visibility()
        wall._sync_danmaku_controls()
        tile._layout_areas()
        tile.bottom.setUpdatesEnabled(True)
        if in_main_window and tile._move_repaint_timer.isActive():
            # The restored children already have a pending frame. Include the
            # moved-text repair in it instead of flushing each HWND separately.
            tile._refresh_moved_overlays(queued=True)
        if native_bar and (not in_main_window or tile.bottom.qt_composited):
            tile.bottom.repaint()
        wall._fullscreen_layout_pending = False
        wall.grid.setEnabled(self._grid_enabled)
        if layer is not None and not wall.free_overlay_region.isEmpty():
            layer.set_child_occlusion(wall.free_overlay_region)
        self._visible = self._borders = self._covered_tiles = []
        if self.window.isVisible() and not self.window.testAttribute(Qt.WA_ShowWithoutActivating):
            self.window.activateWindow()
        if dialog is not None and dialog.isVisible():
            dialog.raise_()
        self._set_comments_changing(False)
        if self._restore_update_held:
            self._resume_restore_when_ready()

    def eventFilter(self, watched, event):
        if watched is self.window and event.type() == QEvent.Resize and self._restore_update_timer.isActive():
            # Let QWidget finish handling the new size before releasing the paint hold.
            self._restore_update_timer.start(0)
        tile = self.tile
        if tile is not None:
            if watched is tile and event.type() == QEvent.Close:
                event.ignore()
                self.window.close()
                return True
            if watched is self.window and tile.isWindow():
                if event.type() == QEvent.Hide:
                    self._owner_hidden = tile.isVisible()
                    tile.hide()
                elif event.type() == QEvent.Show and self._owner_hidden:
                    tile.show()
                    self._owner_hidden = False
        return super().eventFilter(watched, event)
