"""Tile presentation; mutable state and Qt ownership stay with Tile."""
import sys
from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPainterPath, QPainterPathStroker, QPixmap, QRegion
from PySide6.QtWidgets import QApplication, QBoxLayout, QSizePolicy, QWidget
from . import layouts, theme
from .bili_intimacy_bar import ROW_GAP
from .corner_geometry import continuous_path
from .playback_badges import BADGE_HEIGHT
from .widget_support import TILE_BAR_HEIGHT, _repolish, rounded_pixmap


class TilePresentation:
    def __init__(self, host):
        self.host = host

    def volume_controls_width(self):
        host = self.host
        from .wall_widgets import WallGrid
        wall = host.parentWidget()
        if (not isinstance(wall, WallGrid) or wall.fullscreen_tile is not None
                or wall.picture_in_picture_tiles is not None):
            return host.width()
        spec = layouts.BY_ID.get(wall.layout_id, {}).get('spec')
        if spec is None or layouts.snap_grid_size(wall.layout_id):
            return host.width()
        rows, columns, cells = spec
        ratios = wall._layout_ratios.get(wall.layout_id, {})
        if (cells != layouts.even_cells(rows, columns)
                or any(node.axis == Qt.Horizontal and len(set(ratios.get(node.key, node.weights))) > 1
                       for node in wall._partitions[wall.layout_id].nodes())):
            return host.width()
        # Equal cells may differ by one pixel. Choose the style for the smallest
        # cell from the target wall geometry, not siblings still awaiting resize.
        return (wall._corner_area().width() - wall.grid.spacing() * (columns - 1)) // columns

    def bottom_layout_signature(self):
        """影响底栏布局的输入；没变就不用重排（悬停会频繁触发 _layout_areas）。"""
        host = self.host
        return (host.width(), host._volume_controls_width(),
                host.bottom.width(), host.bottom.timeline_height,
                tuple((e.owner, e.key, e.control.widget.isHidden(),
                       e.control.minimum_width, e.control.preferred_width)
                      for e in getattr(getattr(host, '_plugin_controls', None), 'entries', ())),
                host.isVisible(),
                bool(getattr(host, "_fullscreen_controls_hidden", False)),
                host.recording_time.text(), host.recording_button.width(), host.save_clip_button.isHidden(),
                host.replay_button.isHidden(), host._replay_view is not None,
                bool(getattr(host, "_recording_available", True)),
                host.status_label.text(),
                theme.mode())

    def _timeline_height(self, extensions):
        tile = self.host
        if (getattr(tile._replay_view, 'widget', None) is not None
                and tile.width() < 680 and tile.height() >= 120 and not tile.property('pictureInPicture')):
            return 32
        return extensions.timeline_height() if extensions is not None else 0

    def layout_bottom_controls(self) -> None:
        host = self.host
        width = host.width()
        signature = host._bottom_layout_signature()
        if signature == getattr(host, "_bottom_layout_signature_value", None):
            return
        extensions = getattr(host, '_plugin_controls', None)
        if self._timeline_height(extensions) != host.bottom.timeline_height:
            # A provider can enable a second row without a tile resize.
            return host._layout_areas()
        host._bottom_layout_signature_value = signature
        volume_width = host._volume_controls_width()
        compact = width < 420
        layout = host.bottom.layout()
        margin, spacing = (6, 4) if compact else (10, 8)
        if width < 260:
            margin, spacing = 4, 2
        # 间距不因为输入区而变：底栏原有按钮的位置必须和没有输入区时一模一样。
        layout.setContentsMargins(margin, 4 + host.bottom.timeline_height, margin, 4)
        layout.setSpacing(spacing)
        host.pause_button.setFixedWidth(26 if width < 260 else 34)
        # 弹幕开关只显示「弹」字图标，开关状态由右下角的勾表示（B 站播放器同款），
        # 不再用整块底色区分开/关。
        host.danmaku_button.setFixedWidth(26 if compact else 34)
        host.danmaku_button.setText("弹")
        # 保留原有功能入口；小格子的音量改由向上展开的竖向滑条调整。
        replay = host._replay_view
        progress = getattr(replay, 'widget', None)
        if progress is not None:
            if host.bottom.timeline_height:
                if layout.indexOf(progress) >= 0:
                    layout.removeWidget(progress)
                progress.setGeometry(6, 0, max(1, host.bottom.width() - 12), host.bottom.timeline_height)
            elif layout.indexOf(progress) < 0:
                layout.insertWidget(layout.indexOf(host.status_label) + 1, progress, 1)
        host.volume_label.setVisible(volume_width >= 600)
        host.recording_time.setVisible(bool(host.recording_time.text()) and width >= 360
                                       and getattr(host, "_recording_available", True))
        host.volume_slider.setVisible(volume_width >= 600)
        host.volume_button.compact_popup = volume_width < 600
        host.volume_button._update_tooltip()
        if volume_width >= 600:
            host.volume_menu.hide()
        host.status_label.setVisible(replay is None)
        host.danmaku_settings_button.setVisible(True)
        host.recording_button.setVisible(getattr(host, "_recording_available", True))
        layout.activate()       # 让上面定的固定宽度立刻生效，下面算剩余宽度才准
        others = [host.pause_button, host.volume_button, host.volume_label, host.replay_button,
                  host.danmaku_button, host.danmaku_settings_button,
                  host.save_clip_button, host.recording_button, host.recording_time, host.fullscreen_button]
        visible = [widget for widget in others if not widget.isHidden()]
        fixed = sum(widget.sizeHint().width() if widget is host.recording_time else widget.width()
                    for widget in visible)
        # 原有控件的宽度完全按「没有输入区」时算，按钮位置因此不会变。
        available = width - fixed - margin * 2 - spacing * (len(visible) + 1)
        if extensions is not None and not extensions._disposed:
            extensions.layout_timeline()
            slider_min = 0 if host.volume_slider.isHidden() else 18
            budget = available - slider_min - spacing if replay is None else 0
            fitted = extensions.allocate_recording_group(budget)
            if fitted:
                available -= fitted + spacing
        slider_width = max(18, min(86, available - 8))
        host.volume_slider.setFixedWidth(slider_width)
        host.status_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        host.status_label.setMinimumWidth(0)
        host.status_label.setMaximumWidth(16777215)
        layout.setStretchFactor(host.status_label, 1)
        if replay is not None and extensions is not None and extensions._panel is None:
            extensions.widget.hide()
            extensions.spacer.hide()
        if replay is None and extensions is not None and not extensions._disposed:
            # Existing player actions determine the free interval; extensions
            # share one centered, bounded region without moving those actions.
            extensions.spacer.setFixedWidth(0)
            layout.activate()
            left_controls = [w for w in (host.pause_button, host.volume_button,
                host.volume_slider, host.volume_label) if not w.isHidden()]
            right_controls = [w for w in (host.replay_button, host.danmaku_button, host.danmaku_settings_button,
                extensions.recording_group, host.save_clip_button, host.recording_button, host.recording_time,
                host.fullscreen_button) if not w.isHidden()]
            left = margin + sum(w.width() for w in left_controls) + spacing * len(left_controls)
            right = (host.bottom.width() - margin - sum(w.width() for w in right_controls)
                     - spacing * max(0, len(right_controls) - 1))
            budget = max(0, right - left - 3 * spacing)
            if not host.bottom.timeline_height:
                budget = min(budget, 520, max(300, int(width * 0.45)))
            fitted = extensions.allocate(budget)
            if fitted:
                x = max(left + spacing, min((host.bottom.width() - fitted) // 2,
                                            right - 2 * spacing - fitted))
                host.status_label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
                host.status_label.setFixedWidth(max(0, x - left - spacing))
                layout.setStretchFactor(host.status_label, 0)
                extensions.spacer.setFixedWidth(max(0, right - 2 * spacing - x - fitted))
        layout.activate()
        if host.bottom.property('overVideo'):
            # Shared rounded backings extend beyond the children's dirty rectangles.
            host.bottom.update()

    def raise_overlays(self, *, visible_only=False) -> None:
        """把浮层重新抬到**原生视频窗口**之上。

        画面是原生子窗口（HWND），默认压在所有 Qt 子控件上面；浮层只有也是原生
        窗口、并且被 raise 过，才既画得出来也点得到。所以每次摆完位都要再抬一次
        —— 用户报过「竖屏 1+4 里最下面两个格子的 ✕ 点不动」，就是浮层被视频盖住。
        """
        host = self.host
        if host._interactive_resize:
            # Hover/control callbacks can request a restack as well as resize.
            # Keep clipping live and perform one complete repair on settlement.
            host._resize_raise_pending = True
            host._update_quick_danmaku_mask()
            return
        visible_only = visible_only or host.property('pictureInPicture')
        if host._replay_view is not None:
            host._replay_view.sync_surface()
        ad_preview = host.state_control.ad_preview
        if ad_preview is not None:
            ad_preview.arrange()
        host.video_danmaku.raise_()
        for corner in host.video_corners:
            if not visible_only or corner.isVisible():
                corner.raise_()
        for widget in (host.controls, host.stream_badge, host.title_badge,
                       host.time_badge, host.intimacy_bar, host.spinner,
                       host.pause_overlay, host.bottom):
            if not visible_only or widget.isVisible():
                widget.raise_()
        badge = getattr(host, 'activity_badge', None)
        if badge is not None and badge.isVisible():
            badge.place()
            badge.raise_()
        if host.volume_feedback.isVisible():
            host.volume_feedback.raise_()
        if ad_preview is not None and not ad_preview.button.isHidden():
            ad_preview.button.raise_()
        host._update_quick_danmaku_mask()
        wall = host.parentWidget()
        quick_layer = getattr(wall, "_quick_danmaku_layer", None)
        if quick_layer is not None:
            quick_layer.raise_()
        border = getattr(wall, '_pane_borders', {}).get(host)
        if border is not None and border.isVisible():
            border.raise_()
        if host.video_caption is not None:
            host.video_caption.raise_()
        drawing = self.drawing_controls()
        if drawing is not None:
            drawing.handle.raise_()

    def drawing_controls(self):
        host = self.host
        drawing = getattr(getattr(host.parentWidget(), '_border_interaction', None), 'drawing', None)
        return drawing if drawing is not None and drawing.target is host else None

    def top_control_area(self):
        controls = self.host.controls.layout_rect
        drawing = self.drawing_controls()
        if drawing is not None and drawing.handle.isVisible() and drawing.handle.y() == controls.y():
            controls = controls.united(drawing.handle.geometry())
        return controls

    def update_quick_danmaku_mask(self) -> None:
        host = self.host
        widgets = (host.spinner, host.pause_overlay, host.volume_feedback)
        badge = getattr(host, 'activity_badge', None)
        if badge is not None and badge.isVisible():
            widgets += (badge,)
        drawing = self.drawing_controls()
        if drawing is not None and drawing.handle.isVisible():
            widgets += (drawing.handle,)
        paths, translucent_badges = [], []
        for badge in (host.stream_badge, host.title_badge, host.time_badge):
            if badge.isVisible():
                if badge.property('transparentPlaybackBadge'):
                    translucent_badges.append(badge)
                else:
                    paths.append((badge, badge.badge_path))
        # Qt-composited top buttons sit above the Quick window in native z-order.
        if host.controls.isVisible() and not host.controls.qt_composited:
            paths.extend((host.controls, path) for path in self.top_control_paths())
        if host.intimacy_bar.isVisible():
            paths.append((host.intimacy_bar, host.intimacy_bar.shape_path()))
        if host.state_control.ad_preview is not None:
            widgets += (host.state_control.ad_preview.button,)
        if host.bottom.controls_exposed():
            widgets += (host.bottom,)
        host.video_danmaku.update_quick_mask(widgets, paths=paths, translucent_badges=translucent_badges)

    def set_cover(self, pixmap: QPixmap | None) -> None:
        host = self.host
        host._cover_source = pixmap
        host._layout_cover()

    def set_interactive_resize(self, active: bool, *, queue_moved_repaint=False) -> None:
        host = self.host
        active = bool(active)
        if active == host._interactive_resize:
            return
        host._interactive_resize = active
        # A native video child can keep the blank cursor after its tile moved
        # under it. Restore it at both ends of a resize, then let the normal
        # idle-hover timer hide it again when the pointer really stays still.
        host._restore_normal_cursor()
        if not active:
            if host.isVisible():
                host._layout_cover()
                if host._resize_raise_pending:
                    host.raise_overlays()
                if queue_moved_repaint and (host._move_repaint_pending or host._move_repaint_timer.isActive()):
                    host._refresh_moved_overlays(queued=True)
                elif host._move_repaint_pending:
                    host._move_repaint_timer.start(0)
            host._resize_raise_pending = False
            host._move_repaint_pending = False

    def dismiss_lock(self):
        host = self.host
        if host.lock_banner.isHidden() or host._player_active:
            return
        host.set_status('未开播')
        host.roomLockDismissed.emit(str(host.room.get('room_id')))

    def layout_cover(self, *, render_pixmap) -> None:
        rounded_pixmap = render_pixmap
        host = self.host
        host.cover.setGeometry(host.video.rect())
        source = getattr(host, "_cover_source", None)
        has_cover = bool(source and not source.isNull())
        button = host.add_room_button
        replacing = host.can_replace_room()
        empty = not host.room.get('room_id') and not host._player_active
        button.setVisible(empty and not host.property('pictureInPicture')
                          and not host.property('roomDropOnly'))
        if not button.isHidden():
            button.adjustSize()
            button.move(max(0, (host.video.width() - button.width()) // 2),
                        max(0, (host.video.height() - button.height()) // 2))
            button.raise_()
        actions = host.offline_room_actions
        locked = (not host._player_active and not host._connecting and not host._status_detail
                  and host._status_text.startswith(('直播间临时封禁', '直播间已锁定')))
        banner = getattr(host, 'lock_banner', None)
        if locked:
            if banner is None:
                from .bili_lock_banner import RoomLockBanner
                host.lock_banner = banner = RoomLockBanner(actions)
                banner.close_button.clicked.connect(self.dismiss_lock)
                actions.layout().insertWidget(0, banner, 0, Qt.AlignHCenter)
            actions.layout().setDirection(QBoxLayout.TopToBottom)
            actions.layout().setAlignment(host.replace_room_button, Qt.AlignHCenter)
            host.offline_room_status.hide()
            host.replace_room_button.setVisible(replacing)
            banner.present(host._status_text)
        elif banner is not None and not banner.isHidden():
            banner.hide()
            actions.layout().setDirection(QBoxLayout.LeftToRight)
            actions.layout().setAlignment(host.replace_room_button, Qt.Alignment())
            host.offline_room_status.show()
            host.replace_room_button.show()
        actions.setVisible(replacing or locked)
        if replacing and not locked:
            host.offline_room_status.setText(host._status_text or '未开播')
            actions.adjustSize()
            actions.move(max(0, (host.video.width() - actions.width()) // 2),
                         max(0, (host.video.height() - actions.height()) // 2))
        if replacing or locked:
            actions.raise_()
        if host.cover.isHidden():
            return
        if has_cover:
            radius = 0 if host.wall_seamless or host.property('pictureInPicture') else 8
            key = (source.cacheKey(), host.video.width(), host.video.height(),
                   host.devicePixelRatioF(), bool(host.property("fullscreen")), radius)
            if key == host._cover_key:
                host.cover.setScaledContents(False)
                return
            if host._interactive_resize:
                if not host._cover_cached.isNull():
                    host.cover.setScaledContents(True)
                    host.cover.setPixmap(host._cover_cached)
                return
            host._cover_cached = rounded_pixmap(source, host.video.size(), radius)
            host._cover_key = key
            host.cover.setScaledContents(False)
            host.cover.setPixmap(host._cover_cached)
        else:
            host._cover_key = None
            host._cover_cached = QPixmap()
            host.cover.setScaledContents(False)
            host.cover.setPixmap(QPixmap())
            if host._player_active or host._connecting or host._status_detail or replacing or locked:
                host.cover.setText("")        # 播放中 / 连接中都不显示文字，避免和动画重叠
            else:
                fallback = host.room.get("uname", "") if host.room.get("live") else "未开播"
                host.cover.setText((host._status_text or fallback) if host.room.get("room_id") else "")

    def refresh_moved_overlays(self, *, queued=False) -> None:
        # Native child windows can retain old backing-store text after only their parent moved.
        host = self.host
        host._move_repaint_timer.stop()
        if not host.isVisible():
            return
        # Keep normal Qt paints during native resizing; flushing each native
        # child separately stalls the next size message. Force a final repaint
        # on release so the existing moved-text repair remains in effect.
        host._move_repaint_pending = host._interactive_resize
        queued = queued or host._interactive_resize
        for widget in (host.video_danmaku, host.stream_badge, host.title_badge, host.time_badge,
                       host.controls, host.intimacy_bar, host.spinner,
                       host.pause_overlay, host.volume_feedback, host.bottom):
            if widget.isVisible():
                widget.update() if queued else widget.repaint()
        self.refresh_fitted_corners()
        if host.video_caption is not None and host.video_caption.isVisible():
            host.video_caption.update()
        for widget in host.bottom.findChildren(QWidget):
            if widget.isVisible() and widget.testAttribute(Qt.WA_NativeWindow):
                widget.update() if queued else widget.repaint()
        host.update()

    def windowed_bar_over_video(self) -> bool:
        host = self.host
        return bool(not host.property('pictureInPicture')
                    and getattr(host.window(), 'settings', {}).get('windowed_transparent_controls', False))

    def video_fit_active(self) -> bool:
        host = self.host
        if (not host._player_active or host.property('fullscreen') or host.property('pictureInPicture')
                or host.state_control._showing_replay()):
            return False
        player = getattr(host.window(), 'players', {}).get(host)
        return bool(getattr(player, 'video_fits_16_9', False))

    def sync_video_fit(self) -> None:
        if bool(self.host.property('videoAdapted')) != self.video_fit_active():
            self.host._layout_areas()

    def layout_video_area(self) -> tuple[int, int]:
        host = self.host
        fullscreen = bool(host.property('fullscreen'))
        inset = 0 if fullscreen or (host.wall_seamless and not host.property('dropActive')) else 1
        bar_height = TILE_BAR_HEIGHT + host.bottom.timeline_height
        reserved = inset if fullscreen or self.windowed_bar_over_video() else bar_height
        video_height = max(1, host.height() - reserved)
        area = QRect(inset, inset, max(1, host.width() - inset * 2), max(1, video_height - inset))
        if host.property('videoAdapted'):
            width, height = area.width(), area.height()
            fit_width = min(width, max(1, round(height * 16 / 9)))
            fit_height = min(height, max(1, round(width * 9 / 16)))
            area = QRect(inset + (width - fit_width) // 2, inset + (height - fit_height) // 2,
                         fit_width, fit_height)
        host.video.setGeometry(area)
        if host.volume_feedback.isVisible():
            host.volume_feedback.center_in(host.video.geometry())
        return inset, video_height

    def layout_areas(self, *, visible_overlays_only=False) -> None:
        """统一摆放：视频区、浮标、控制条、信息条。"""
        host = self.host
        if getattr(host, '_presentation_changing', False):
            return
        width, height = host.width(), host.height()
        extensions = getattr(host, '_plugin_controls', None)
        host.bottom.timeline_height = self._timeline_height(extensions)
        bar_height = TILE_BAR_HEIGHT + host.bottom.timeline_height
        adapted = self.video_fit_active()
        if bool(host.property('videoAdapted')) != adapted:
            host.setProperty('videoAdapted', adapted)
            _repolish(host)
        scale = 1.0
        if host._status_detail or host.spinner.ad_waiting:
            natural = host.spinner.natural_size()
            scale = min(1.0, max(1, width - 20) / natural.width(),
                        max(1, height - bar_height - 20) / natural.height())
        if host.property('pictureInPicture'):
            natural = host.spinner.natural_size()
            scale = min(.75, max(1, width - 12) / natural.width(), max(1, height - 12) / natural.height())
        host.spinner.set_presentation_scale(scale)
        if host.property('pictureInPicture'):
            # PiP has no per-tile bar, badges or text controls. Keep their native
            # windows out of the synchronous resize path while retaining video,
            # comments, SC, loading and pause presentation.
            host.bottom.hide()
            if extensions is not None:
                extensions.layout_timeline()
                host._bottom_layout_signature_value = None
            host.controls.hide()
            host.controls.set_fullscreen(False)
            host.intimacy_bar.hide()
            host.intimacy_bar.set_fullscreen(False)
            host.volume_feedback.set_over_video(True)
            host.video.setGeometry(host.rect())
            if host.volume_feedback.isVisible():
                host.volume_feedback.center_in(host.video.geometry())
            host.video_danmaku.setGeometry(host.rect())
            host._round_video()
            host.spinner.move(max(0, (width - host.spinner.width()) // 2),
                              max(8, (height - host.spinner.height()) // 2))
            host.pause_overlay.move(max(0, (width - host.pause_overlay.width()) // 2),
                                    max(8, (height - host.pause_overlay.height()) // 2))
            host._layout_cover()
            if host.video_caption is not None:
                host.video_caption.sync_geometry()
            host.raise_overlays()
            return
        host._update_recording_button(layout=False)
        # 全屏底栏覆盖视频，收起时不改变原生视频尺寸。
        fullscreen = bool(host.property("fullscreen"))
        windowed_overlay = not fullscreen and self.windowed_bar_over_video()
        if not fullscreen and windowed_overlay != host.bottom.windowed_overlay:
            host.bottom.hide()
        host.bottom.set_fullscreen(fullscreen, windowed_overlay=windowed_overlay)
        host.controls.set_fullscreen(fullscreen, windowed_overlay=windowed_overlay)
        host.intimacy_bar.set_fullscreen(fullscreen, windowed_overlay=windowed_overlay)
        overlay = fullscreen or windowed_overlay
        for badge in (host.stream_badge, host.title_badge, host.time_badge):
            if bool(badge.property('transparentPlaybackBadge')) != overlay:
                badge.setProperty('transparentPlaybackBadge', overlay)
                badge.refresh_theme()
        host.volume_feedback.set_over_video(host.bottom.property('overVideo'))
        if not fullscreen:
            host._bar_clock.stop()
            host._bar_animation.stop()
            host._bar_progress = host._bar_target = 0.0
        inset, video_height = self.layout_video_area()
        host._round_video()
        self.layout_hover_badges()
        if adapted:
            area = host.video.geometry()
            for overlay in (host.spinner, host.pause_overlay):
                overlay.move(area.x() + max(0, (area.width() - overlay.width()) // 2),
                             area.y() + max(0, (area.height() - overlay.height()) // 2))
        else:
            host.spinner.move(max(0, (host.video.width() - host.spinner.width()) // 2),
                              max(8, (video_height - host.spinner.height()) // 2))
            host.pause_overlay.move(
                max(0, (host.video.width() - host.pause_overlay.width()) // 2),
                max(8, (video_height - host.pause_overlay.height()) // 2))
        bar_x, bar_width = inset, max(1, width - inset * 2)
        if adapted:
            bar_x, bar_width = area.x(), area.width()
            bottom = area.bottom() + 1
            bar_y = max(area.y(), bottom - bar_height) if windowed_overlay else bottom
            bar_height = min(bar_height, area.height()) if windowed_overlay else max(1, height - video_height - inset)
        elif fullscreen or windowed_overlay:
            bar_y = height - bar_height - inset + round(bar_height * host._bar_progress)
        else:
            bar_y, bar_height = video_height, max(1, height - video_height - inset)
        host.bottom.set_tile_geometry(bar_x, bar_y, bar_width, bar_height)
        host.video_danmaku.setGeometry(host.video.geometry())
        if host.video_caption is not None:
            host.video_caption.sync_geometry()
        host._layout_bottom_controls()
        if windowed_overlay:
            host.bottom.sync_windowed_visibility()
        elif not fullscreen:
            host.bottom.show()
        host._layout_cover()
        wall_layout = getattr(host.parentWidget(), 'layout_control', None)
        if host._interactive_resize:
            # Resizing existing HWNDs preserves their stacking order. Keep the
            # Quick clip current, then restore the complete order on release.
            host._update_quick_danmaku_mask()
            host._resize_raise_pending = True
        elif wall_layout and wall_layout.defer_switch_restack(host):
            host._update_quick_danmaku_mask()
        elif visible_overlays_only:
            # Child state may change while covered. Restore the current overlay
            # order without issuing native raises for hidden controls.
            self.raise_overlays(visible_only=True)
        else:
            host.raise_overlays()

    def layout_hover_badges(self) -> None:
        host = self.host
        origin = host.video.pos() if host.property('videoAdapted') else host.rect().topLeft()
        host.stream_badge.move(origin.x() + 10, origin.y() + 8)
        host._layout_controls()
        self.layout_status_badges()

    def layout_status_badges(self) -> None:
        host = self.host
        video_right = host.video.geometry().right() + 1
        # 第一行要同时站得下「LIVE 浮标」和「控制条」，控制条永远钉在右上角。
        # 以前是让控制条折到第二行去给浮标腾地方，结果它跑出了右上角、还压在
        # 画面中间的封面文字上（用户报的「竖屏格子右上角按钮错位」）。现在反过来
        # 让浮标让位：先收起人数（浮标变短），实在不够再整个收起来。
        # 浮标的宽度和显隐只由 _sync_stream_badge() 决定 —— 别在这里再写一套
        # 「if overlay: setVisible(...)」，那样 overlay 收起来时它就不受控了
        # （放不下的浮标会一直露着，压住右上角控制条）。
        show_stream = host._sync_stream_badge()
        gap = 6
        row_y = host.stream_badge.y()
        controls = self.top_control_area()
        controls_left = video_right - 10 if controls.y() - row_y > 12 else controls.x()
        limit = controls_left - 8
        x = host.stream_badge.x() + (host.stream_badge.width() + gap if show_stream else 0)
        room = limit - x
        min_title_width = 110
        elapsed = host._elapsed_visible()
        show_title = (bool(host.room.get('uname')) and room >= min_title_width
                      and host._overlay_visible and not host.property('pictureInPicture'))
        if show_title:
            alongside_time = room - host.time_badge.width() - gap
            host.title_badge.set_max_width(alongside_time if elapsed and alongside_time >= min_title_width else room)
            host.title_badge.move(x, row_y)
            x += host.title_badge.width() + gap
        host.title_badge.setVisible(show_title)
        show_time = elapsed and x + host.time_badge.width() <= limit
        if show_time:
            host.time_badge.move(x, row_y)
        host.time_badge.setVisible(show_time)
        self.layout_intimacy_bar(row_y, video_right)

    def layout_intimacy_bar(self, row_y, video_right) -> None:
        host = self.host
        bar = host.intimacy_bar
        origin = host.video.pos() if host.property('videoAdapted') else host.rect().topLeft()
        x = origin.x() + 10
        bar.set_max_width(video_right - 10 - x)
        wanted = bool(bar.enabled and host._overlay_visible
                      and not host.property('pictureInPicture')
                      and host.room.get('room_id') and bar.fitted)
        bar.set_tile_geometry(x, row_y + BADGE_HEIGHT + ROW_GAP,
                              bar.width(), BADGE_HEIGHT)
        bar.set_wanted(wanted)

    def sync_stream_badge(self) -> bool:
        """收窄 / 显隐 LIVE 浮标，让它和右上角的控制条在同一行站得下。

        返回「浮标露出来了没有」。

        第一行右边是控制条（画质 / 重连 / 关闭）—— 它是操作入口，必须钉在右上角，
        跑掉了就点不准。所以空间不够时让浮标让位：先收起人数（`set_compact`），
        再不够就整个收起来。

        注意别再用「格子够不够宽放下浮标自己」来判定：浮标放得下、加上控制条就
        不一定放得下，那正是控制条被挤到第二行的原因。

        **可见性只在这里决定**：以前好几处各设各的（`set_room` / `_refresh_badge` /
        `set_controls_visible`），漏一处就会出现「放不下却还露着」；`_layout_areas`
        那句还带了个 `if self._overlay_visible`，overlay 收起来时干脆不设，浮标就
        一直保持默认的可见。
        """
        host = self.host
        width = host.video.width() if host.property('videoAdapted') else host.width()
        room = width - 10 - self.top_control_area().width() - 12 - 10
        host.stream_badge.set_compact(host.stream_badge.full_width() > room)
        visible = (not host.property('pictureInPicture') and host._overlay_visible and bool(host.room.get("room_id"))
                   and host.stream_badge.width() <= room)
        host.stream_badge.setVisible(visible)
        return visible

    def refresh_fitted_corners(self) -> None:
        if self.host.property('videoAdapted'):
            for corner in self.host.video_corners:
                if corner.isVisible():
                    corner.refresh_backdrop()

    def round_video(self) -> None:
        """视频窗口的圆角遮罩。

        **不要**在这里挖掉控制条那一块：挖了就露出格子底色，按钮周围会出现
        一条长方形黑底（用户报过好几次的老问题，`_update_controls_mask()` 那套
        「只留按钮轮廓」的机制才是治它的）。让控制条能点到靠的是
        `raise_overlays()` 把浮层重新抬到原生视频窗口之上。
        """
        host = self.host
        square_corners = bool(host.wall_seamless or host.property('fullscreen') or host.property('pictureInPicture'))
        adapted = bool(host.property('videoAdapted'))
        host.video.square_corners = square_corners
        host.video_danmaku.set_quick_rounded(not square_corners)
        if adapted and not square_corners and len(host.video_corners) == 2:
            from .video_surface import VideoCorner
            host.video_corners += (VideoCorner(host, bottom=True),
                                   VideoCorner(host, right=True, bottom=True))
        area = host.video.geometry()
        for corner in host.video_corners:
            corner.align_to_video(area, fitted=adapted)
            corner.setVisible(not square_corners and (adapted or not corner.bottom))
        round_bottom = adapted or host.bottom.windowed_overlay
        key = (host.video.width(), host.video.height(), host.devicePixelRatioF(),
               square_corners, round_bottom, adapted, int(host.video.internalWinId()))
        if key == host._video_mask_key and not host.video.mask().isEmpty():
            host._update_quick_danmaku_mask()
            return
        host._video_mask_key = key
        path = QPainterPath()
        rect = QRectF(0, 0, max(1, host.video.width()), max(1, host.video.height()))
        if square_corners:
            path.addRect(rect)
        else:
            path.addPath(continuous_path(rect, 9))
            if not round_bottom:
                bottom = QPainterPath()
                bottom.addRect(QRectF(0, max(0, host.video.height() - 9), host.video.width(), 9))
                path = path.united(bottom)
            if not adapted:
                # Leave one physical pixel under the existing corner rim.
                stroke = QPainterPathStroker()
                stroke.setWidth(2 / host.devicePixelRatioF())
                bounds = QPainterPath()
                bounds.addRect(rect)
                path = path.united(stroke.createStroke(path)).intersected(bounds)
        clip = QRegion(path.toFillPolygon().toPolygon())
        host.video.setMask(QRegion(rect.toAlignedRect()) if adapted else clip)
        host.video_danmaku.setMask(clip)
        for corner in host.video_corners:
            corner.update()
        host._update_quick_danmaku_mask()

    def quality_button_width(self) -> int:
        """按画质文字算按钮宽度。

        用样式表里那号字来量，不能拿 button.fontMetrics()：QSS 的 font-size 不会
        改到控件的 QFont，量出来是默认字号的宽度，几个画质档位会算出同一个数，
        按钮就宽得离谱、文字也没居中。
        """
        host = self.host
        font = QFont(theme.FONT_DEFAULT)
        font.setPixelSize(theme.FONT_CAPTION)
        font.setBold(True)                     # #TileCtrl 是 font-weight: 600
        advance = QFontMetrics(font).horizontalAdvance(host.quality_button.text())
        return max(theme.TILE_CONTROL_HEIGHT, advance + 16)

    def layout_controls(self) -> None:
        """控制条浮在画面右上角，只显示按钮本身。

        按文本量宽后直接摆放三个按钮，让原生窗口遮罩和按钮始终使用同一组坐标。
        原生视频窗口上的 Qt 布局可能在显示或缩放后延迟更新子按钮的位置。
        """
        host = self.host
        # 高度统一由代码给：样式表不再写 min-height，交给布局量出来会矮一截
        host.quality_button.setFixedHeight(theme.TILE_CONTROL_HEIGHT)
        host.quality_button.setFixedWidth(host._quality_button_width())
        host.close_button.setFixedSize(theme.TILE_CONTROL_HEIGHT, theme.TILE_CONTROL_HEIGHT)
        x = 0
        for button in (host.quality_button, host.reload_button, host.close_button):
            button.move(x, 0)
            x += button.width() + 6
        width = x - 6
        origin = host.video.pos() if host.property('videoAdapted') else host.rect().topLeft()
        rect = QRect(origin.x() + max(10, host.video.width() + 1 - width - 10), origin.y() + 8,
                     width, theme.TILE_CONTROL_HEIGHT)
        moved = rect != host.controls.layout_rect
        host.controls.set_tile_geometry(*rect.getRect())
        drawing = self.drawing_controls()
        if moved and drawing is not None:
            drawing.position_handle()
        host._update_controls_mask()
        host.controls.sync_windowed_visibility()
        if moved and host._overlay_visible:
            self.layout_status_badges()
            host._update_quick_danmaku_mask()

    def refresh_overlay_masks(self) -> None:
        """所有原生浮层都要重新换算遮罩，文字不变时 Qt 不会自动更新它。"""
        host = self.host
        host._video_mask_key = host._controls_mask_key = host._cover_key = None
        for widget in (host.video, host.video_danmaku, host.controls, host.stream_badge,
                       host.title_badge, host.time_badge, host.intimacy_bar):
            mask = widget.mask()
            widget.clearMask()
            if not mask.isEmpty():
                widget.setMask(mask)
        host._layout_areas()

    def top_control_paths(self):
        host = self.host
        for button in (host.quality_button, host.reload_button, host.close_button):
            rect = QRectF(button.geometry())
            if host.controls.property('overVideo'):
                path = QPainterPath()
                path.addRoundedRect(rect, theme.VIDEO_CONTROL_RADIUS, theme.VIDEO_CONTROL_RADIUS)
                yield path
            else:
                yield continuous_path(rect, rect.height() / 2)

    def update_controls_mask(self) -> None:
        """裁掉原生控制窗口的矩形底，只留下三个圆角按钮的轮廓。"""
        host = self.host
        scale = host.controls.devicePixelRatioF()
        key = (tuple(button.geometry().getRect() for button in
                     (host.quality_button, host.reload_button, host.close_button)), scale,
               int(host.controls.internalWinId()), host.controls.property('overVideo'))
        if key == host._controls_mask_key and not host.controls.mask().isEmpty():
            return
        host._controls_mask_key = key
        if getattr(host, "_controls_mask_scale", None) != scale:
            # 跨屏后逻辑轮廓相同，Qt 会跳过 setMask，留下按旧 DPI 换算的原生区域。
            host.controls.clearMask()
        host._controls_mask_scale = scale
        over_video = host.controls.property('overVideo')
        native = (not over_video and sys.platform == "win32" and QApplication.platformName() == "windows"
                  and host.controls.internalWinId())
        if native or (over_video and host.controls.qt_composited):
            # Native clipping and Qt alpha composition both paint the complete button rectangles.
            region = QRegion()
            for button in (host.quality_button, host.reload_button, host.close_button):
                region |= QRegion(button.geometry())
            if over_video:
                host.controls.set_button_region(region)
                return
            host.controls.setMask(region)
            if host._apply_native_controls_mask(scale):
                return
        # Only the non-composited and fallback paths need a polygon mask.
        region = QRegion()
        for path in self.top_control_paths():
            region = region.united(QRegion(path.toFillPolygon().toPolygon()))
        if over_video:
            host.controls.set_button_region(region)
        else:
            host.controls.setMask(region)

    def apply_native_controls_mask(self, scale: float) -> bool:
        host = self.host
        import ctypes
        from ctypes import wintypes

        gdi32, user32 = ctypes.windll.gdi32, ctypes.windll.user32
        gdi32.CreateRectRgn.argtypes = (ctypes.c_int,) * 4
        gdi32.CreateRectRgn.restype = wintypes.HANDLE
        gdi32.CreateRoundRectRgn.argtypes = (ctypes.c_int,) * 6
        gdi32.CreateRoundRectRgn.restype = wintypes.HANDLE
        gdi32.CombineRgn.argtypes = (wintypes.HANDLE,) * 3 + (ctypes.c_int,)
        gdi32.DeleteObject.argtypes = (wintypes.HANDLE,)
        user32.SetWindowRgn.argtypes = (wintypes.HWND, wintypes.HANDLE, wintypes.BOOL)
        region = gdi32.CreateRectRgn(0, 0, 0, 0)
        if not region:
            return False
        try:
            for button in (host.quality_button, host.reload_button, host.close_button):
                rect = button.geometry()
                diameter = round(rect.height() * scale)
                part = gdi32.CreateRoundRectRgn(
                    round(rect.x() * scale), round(rect.y() * scale),
                    round((rect.x() + rect.width()) * scale),
                    round((rect.y() + rect.height()) * scale), diameter, diameter)
                if not part:
                    return False
                try:
                    if not gdi32.CombineRgn(region, region, part, 2):  # RGN_OR
                        return False
                finally:
                    gdi32.DeleteObject(part)
            if user32.SetWindowRgn(int(host.controls.winId()), region, True):
                region = None          # Windows owns the successfully assigned region.
                return True
            return False
        finally:
            if region:
                gdi32.DeleteObject(region)

    def set_focused(self, focused: bool) -> None:
        host = self.host
        host.setProperty("focused", focused)
        _repolish(host)
