"""Sidebar item implementation; shared sidebar state stays with its owner."""
from functools import cached_property
from PySide6.QtCore import QEasingCurve, QEvent, QMimeData, QPoint, QRect, QRectF, QTimer, Qt, Signal, QVariantAnimation
from PySide6.QtGui import QColor, QCursor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QRegion
from PySide6.QtWidgets import QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QMenu, QWidget
from . import motion, theme
from .corner_geometry import continuous_path
from .room_artwork import fit_station_avatar, platform_icon, room_platform
from .sidebar_drag import NAV_MIME, ROOM_MIME
from .ui.labels import ElidedLabel
from .ui.optical_text import centered_text
from .widget_support import (
    NAV_COMPACT_ITEM_HEIGHT, NAV_ITEM_HEIGHT, NAV_LIST_ITEM_HEIGHT,
    PORTRAIT_LIST_HEIGHT, _allow_shrink, _ignore_mouse, _repolish
)
from .live_alert import LiveAlert
from .sidebar_thumbnail import NavThumb


class NavSelectionCheck(QCheckBox):
    """卡片右上角的选择位，保留复选框的键盘和无障碍行为。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty('customControlSurface', True)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor('#ffffff'), 1.5) if not self.isChecked() else Qt.NoPen)
        painter.setBrush(theme.qcolor(theme.ACCENT) if self.isChecked() else QColor(12, 15, 20, 170))
        circle = QRectF(4, 4, 20, 20)
        if self.isDown():
            circle.adjust(3, 3, -3, -3)
        elif self.underMouse() and self.isEnabled():
            circle.adjust(-1, -1, 1, 1)
        painter.drawEllipse(circle)

    def hitButton(self, pos):
        return self.rect().contains(pos)


class _LiveLabel(QLabel):
    def paintEvent(self, event):
        if not self.property('cardMode'):
            return super().paintEvent(event)
        with QPainter(self) as painter:
            self.drawFrame(painter)
            painter.setPen(self.palette().color(self.foregroundRole()))
            centered_text(painter, self.rect(), self.text())


class NavItem(QFrame):
    """侧栏里的一个直播间条目。"""

    clicked = Signal(dict)
    openRequested = Signal(dict)
    addRequested = Signal(dict)
    removeRequested = Signal(dict)
    openBrowserRequested = Signal(str)
    checkedChanged = Signal()
    pinToggled = Signal(dict)
    hovered = Signal(dict)             # 鼠标停在条目上（给悬停预览用）
    unhovered = Signal(dict)

    def __init__(self, room: dict, index: int, parent=None, *, platform_icons=None, card_mode=True,
                 banner_files=None):
        super().__init__(parent)
        self.setObjectName("NavItem")
        self.room = room
        self.setProperty("selected", room.get("selected", False))
        self.setProperty("sortSelected", False)
        self.setProperty("hovered", False)
        self.setProperty("onWall", False)
        self.setProperty("portraitStrip", False)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(NAV_ITEM_HEIGHT if card_mode else NAV_LIST_ITEM_HEIGHT)
        self._compact = False
        self._card_mode = card_mode
        self._lift = None
        self._compact_spacers = False
        self._portrait_strip = False
        self.select_mode = False
        self._drag_started = False
        self.filtered_out = False        # 搜索过滤：不匹配就藏起来
        self._pinned = bool(room.get("pinned"))
        self.drop_host = None            # 侧栏：拖动排序时由它来排
        self._alert: LiveAlert | None = None
        self.setAcceptDrops(True)

        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(8, 6, 10, 6)
        self._layout.setSpacing(10)

        self.thumb = NavThumb(self, card_mode=card_mode)
        self._check = None
        self.medal_chip = None

        from .images import load_room_banner
        from .room_artwork import supports_banner
        room_id = str(room.get('room_id', ''))
        if banner_files is not None and banner_files.get(room_id) is not None:
            self.thumb.defer_banner(room_id, banner_files[room_id])
        elif (room_id in banner_files if banner_files is not None else supports_banner(room)):
            banner = load_room_banner(room_id)
            if banner is not None:
                self.thumb.set_banner(banner)
        self._layout.addWidget(self.thumb, 1)

        self.name_label = ElidedLabel(room.get("uname") or room.get("room_id", ""), self.thumb)
        self.name_label.setObjectName("NavName")
        self.name_label.setProperty("cardMode", card_mode)
        self.sub = ElidedLabel(self._subtitle(), self.thumb)
        self.sub.setObjectName("NavSub")
        self.sub.setProperty("cardMode", card_mode)
        _ignore_mouse(self.name_label)
        _allow_shrink(self.name_label)
        _ignore_mouse(self.sub)
        _allow_shrink(self.sub)
        self.badge = _LiveLabel(self._live_text(), self.thumb)
        self.badge.setProperty("cardMode", card_mode)
        if (not self._awaiting_room() and room.get("platform") in ("huya", "douyu", "douyin", "twitch")
                and not room.get("live_known", True)):
            self.badge.setText("待刷新")
        self.badge.setObjectName("BadgeLive" if room.get("live") else "BadgeOff")
        if not room.get("live"):
            self.badge.setProperty("appearanceLight", theme.is_light())
        _ignore_mouse(self.badge)
        platform = room_platform(room)
        labels = {"huya": "虎牙", "douyu": "斗鱼", "douyin": "抖音", "twitch": "Twitch", "youtube": "YouTube", "chzzk": "CHZZK"}
        label = "B站" if str(room.get("room_id", "")).isdigit() else labels.get(platform, platform)
        self.platform_badge = QLabel(self)
        # Reuse the decoded built-in icon, but allow per-room branding to detach.
        if platform_icons is None:
            platform_icons = {}
        if platform not in platform_icons:
            platform_icons[platform] = platform_icon(platform)
        self.platform_badge.icon = QIcon(platform_icons[platform])
        self._branded_avatar = None
        self._badge_from_avatar = False
        self.has_station_badge = False
        self.platform_badge.setObjectName("NavPlatformBadge")
        self.platform_badge.setAlignment(Qt.AlignCenter)
        self.platform_badge.setToolTip(label)
        self.platform_badge.setAccessibleName(label)
        self.platform_badge.setStyleSheet(
            "background: transparent; border: none;")
        _ignore_mouse(self.platform_badge)
        self.thumb.set_overlay_widgets(self.name_label, self.sub, self.badge, self.platform_badge)
        self.setToolTip("等待开播确认房间" if self._awaiting_room() else "")

    def set_room_info(self, info):
        room_id = str(self.room.get('room_id') or '')
        if not room_id.isdecimal():
            return
        medal = info.medals.lookup(room_id, self.room.get('uid') or 0)
        if self.medal_chip is None:
            if not medal:
                return
            from .medal_chip import MedalChip
            self.medal_chip = MedalChip(self.thumb, sidebar=True)
            self.medal_chip.hovered.connect(lambda: self.unhovered.emit(self.room))
            self.medal_chip.clicked.connect(lambda: info.toggle_medal(self.medal_chip, self.room))
        if self.medal_chip.medal != medal:
            self.medal_chip.set_medal(medal)
            self._layout_medal()

    def _layout_medal(self):
        chip = self.medal_chip
        if chip is None:
            return
        thumb = self.thumb
        platform = self.platform_badge
        origin = thumb.mapFrom(self, platform.pos())
        x = origin.x()
        if platform.property('showPlatform') is not False:
            x += platform.width() + 4
        visible = (bool(chip.medal) and self._card_mode and not self._compact and not self._portrait_strip
                   and not self.select_mode and not thumb.preview_visible()
                   and chip.fit_sidebar(self.badge.x() - x - 6))
        if visible:
            chip.move(x, origin.y() + (platform.height() - chip.height()) // 2)
        chip.setVisible(visible)

    @cached_property
    def _hover_leave_timer(self):
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(60)
        timer.timeout.connect(self._clear_hover_if_outside)
        return timer

    @property
    def check(self):
        if self._check is None:
            self._check = NavSelectionCheck(self.thumb)
            self._check.setObjectName("NavCheck")
            self._check.setFixedSize(28, 28)
            self._check.setAccessibleName("选择直播间")
            self._check.setVisible(False)
            self._check.clicked.connect(lambda: self.checkedChanged.emit())
        return self._check

    @cached_property
    def live_dot(self):
        # 收起关注栏时不再有文字徽标，用头像右下角的小圆点提示正在直播。
        dot = QWidget(self.thumb.face)
        dot.setObjectName("NavLiveDot")
        dot.setAttribute(Qt.WA_StyledBackground, True)
        dot.setFixedSize(12, 12)
        # Avatar 会用内联样式切换占位色/透明背景；圆点也用内联样式，避免被父级覆盖。
        dot.setStyleSheet(
            f"background: {theme.PINK}; border: 2px solid palette(alternate-base); border-radius: 6px;")
        dot.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        dot.setVisible(False)
        return dot

    def set_room_card_branding(self, branding):
        self._badge_from_avatar = bool(branding.get('badge_from_avatar'))
        avatar_path = branding.get('avatar_path')
        if avatar_path:
            avatar = QPixmap(avatar_path)
            if not avatar.isNull():
                self._branded_avatar = fit_station_avatar(avatar)
                self.thumb.set_face(self._branded_avatar)
        badge_path = branding.get('badge_path')
        if badge_path:
            self._set_station_badge(QIcon(badge_path))
        label = branding.get('label')
        if label:
            self.platform_badge.setToolTip(label)
            self.platform_badge.setAccessibleName(label)

    def set_room_avatar(self, pixmap):
        avatar = pixmap if self._badge_from_avatar else self._branded_avatar or pixmap
        if self._badge_from_avatar and avatar is not None and not avatar.isNull():
            self._set_station_badge(QIcon(avatar))
            avatar = fit_station_avatar(avatar)
        self.thumb.set_face(avatar)
        return avatar

    def _set_station_badge(self, icon):
        if icon.isNull():
            return
        self.has_station_badge = True
        self.platform_badge.icon = icon
        size = 12 if self.thumb._compact_thumb() else 20
        self.platform_badge.setPixmap(icon.pixmap(size, size))

    def set_on_wall(self, on_wall: bool) -> None:
        """标出这一路已经在画面墙中；蓝色与粉色开播状态互不混淆。"""
        on_wall = bool(on_wall)
        if self.property("onWall") is on_wall:
            return
        self.setProperty("onWall", on_wall)
        _repolish(self)
        if not self.isVisible():
            # The root no longer sends StyleChange to all descendants on first show.
            # Sync just this frame's border margins before the first layout.
            QApplication.sendEvent(self, QEvent(QEvent.StyleChange))

    def set_recording_state(self, state: str) -> None:
        self.thumb.set_recording_state(state)
        self._sync_live_dot()

    def set_portrait_strip(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._portrait_strip:
            return
        if self._lift is not None:
            self._lift.stop()
        self._portrait_strip = enabled
        self.setProperty("portraitStrip", enabled)
        _repolish(self)
        self.thumb.set_portrait_strip(enabled)
        self._sync_live_dot()
        if not self._compact:
            self.setFixedHeight(PORTRAIT_LIST_HEIGHT if enabled else
                                (NAV_ITEM_HEIGHT if self._card_mode else NAV_LIST_ITEM_HEIGHT))
        self._layout.setContentsMargins(8, 6, 10, 6)

    def _sync_live_dot(self) -> None:
        if not (self._compact or self._portrait_strip) and 'live_dot' not in self.__dict__:
            return
        size = self.live_dot.width()
        self.live_dot.move(max(0, self.thumb.face.width() - size),
                           max(0, self.thumb.face.height() - size))
        self.live_dot.setVisible((self._compact or self._portrait_strip)
                                 and bool(self.room.get("live")))
        self.live_dot.raise_()

    def set_compact(self, compact: bool) -> None:
        if compact == self._compact:
            return
        if self._lift is not None:
            self._lift.stop()
        self._compact = compact
        expanded_height = (PORTRAIT_LIST_HEIGHT if self._portrait_strip else
                           NAV_ITEM_HEIGHT if self._card_mode else NAV_LIST_ITEM_HEIGHT)
        self.setFixedHeight(NAV_COMPACT_ITEM_HEIGHT if compact else expanded_height)
        for widget in (self.name_label, self.sub, self.badge, self.platform_badge):
            widget.setVisible(not compact and (widget is not self.platform_badge or
                              self.platform_badge.property("showPlatform") is not False))
        self.thumb.set_thumb_size(compact)
        if not compact and self._portrait_strip:
            self.thumb._layout_overlay()
        self._sync_live_dot()
        # 收起成窄条时把头像单独夹在中间，否则会被挤到右边、右侧还被裁掉
        if compact and not self._compact_spacers:
            self._layout.insertStretch(0, 1)
            self._layout.addStretch(1)
            self._compact_spacers = True
        elif not compact and self._compact_spacers:
            item = self._layout.takeAt(self._layout.count() - 1)
            del item
            item = self._layout.takeAt(0)
            del item
            self._compact_spacers = False
        self._layout.setContentsMargins(0 if compact else 8, 6,
                                        0 if compact else 10, 6)
        self._layout.setSpacing(0 if compact else 10)   # 收起时别留间距，头像才真正居中

    def set_card_mode(self, enabled: bool) -> None:
        """展开侧栏时在大封面卡片和头像＋文字列表之间切换。"""
        enabled = bool(enabled)
        if enabled == self._card_mode:
            return
        if self._lift is not None:
            self._lift.stop()
            if not self._compact:
                self._lift_frame(0)
        self._card_mode = enabled
        self.thumb.set_card_mode(enabled)
        for label in (self.name_label, self.sub, self.badge):
            label.setProperty("cardMode", enabled)
            _repolish(label)
        if not self._compact:
            self.setFixedHeight(NAV_ITEM_HEIGHT if enabled else
                                (PORTRAIT_LIST_HEIGHT if self._portrait_strip else NAV_LIST_ITEM_HEIGHT))

    def set_filtered_out(self, hidden: bool) -> None:
        """搜索不匹配就藏起来。只动可见性 —— 排序、置顶、多选态都不碰。"""
        hidden = bool(hidden)
        if hidden == self.filtered_out:
            return
        self.filtered_out = hidden
        self.setVisible(not hidden)

    def set_select_mode(self, enabled: bool) -> None:
        self.select_mode = enabled
        self.check.setVisible(enabled)
        if not enabled:
            self.check.setChecked(False)
        else:
            self.thumb.stop()
        self.thumb._layout_overlay()
        self.setCursor(Qt.PointingHandCursor)

    def _layout_selection_marker(self):
        if not self.select_mode:
            return
        self.check.move(max(0, self.thumb.width() - self.check.width() - 2), 2)
        self.check.raise_()

    def is_checked(self) -> bool:
        return self._check is not None and self._check.isChecked()

    def set_selected(self, selected: bool) -> None:
        if self.property("selected") == selected:
            return
        self.setProperty("selected", selected)
        _repolish(self)

    def set_sort_selected(self, selected: bool) -> None:
        if self.property("sortSelected") == selected:
            return
        self.setProperty("sortSelected", selected)
        _repolish(self)

    def _awaiting_room(self) -> bool:
        return bool(self.room.get("follow_account_ref") and not self.room.get("resolved_room_id"))

    def _subtitle(self) -> str:
        if self._awaiting_room():
            return "等待开播确认房间"
        return self.room.get("title") or self._live_text()

    def _live_text(self) -> str:
        if self._awaiting_room():
            return "待确认"
        if self.room.get("live_from_playback") and not self.room.get("live_known", False):
            return "待检测"
        if room_platform(self.room) == "youtube":
            if not self.room.get("live_known", True):
                return "待刷新"
            if self.room.get("live") and self.room.get("is_premiere"):
                return "首映中"
        return "直播中" if self.room.get("live") else "未开播"

    def set_live(self, live: bool) -> None:
        self.room["live"] = live
        text = self._live_text()
        name = "BadgeLive" if live else "BadgeOff"
        changed = self.badge.text() != text or self.badge.objectName() != name
        self.badge.setText(text)
        subtitle = self._subtitle()
        if self.sub._full_text != subtitle:
            self.sub.setText(subtitle)
            changed = True
        self.setToolTip("等待开播确认房间" if self._awaiting_room() else "")
        if self.badge.objectName() != name:
            self.badge.setObjectName(name)
            theme.refresh_theme_properties(self.badge)
            _repolish(self.badge)
        if changed:
            self._sync_live_dot()
            self.thumb._layout_overlay()

    def set_title(self, title: str) -> None:
        """更新卡片上的直播间名，并同步悬停时的完整提示。"""
        self.room["title"] = title or ""
        text = self._subtitle()
        if self.sub._full_text != text:
            # Text is elided within the existing label bounds. Only a badge or size change needs layout.
            self.sub.setText(text)

    def set_uname(self, uname: str) -> None:
        """补上主播名：启动时占位条目只有「房间 X」，状态刷新后才拿到真名。"""
        self.room["uname"] = uname or ""
        text = self.room["uname"] or str(self.room.get("room_id") or "")
        if self.name_label._full_text != text:
            self.name_label.setText(text)

    def set_pinned(self, pinned: bool) -> None:
        self._pinned = bool(pinned)
        self.room["pinned"] = self._pinned
        self.update()

    @property
    def is_pinned(self) -> bool:
        return self._pinned

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._pinned:
            return
        # 左上角的置顶角标：顺着卡片圆角（QSS 里 #NavItem 用的 RADIUS_MD）
        # 画一段弧，而不是原来那个直角三角 —— 这样标记是贴着圆角边框走的
        thickness = 3.0
        corner = float(theme.RADIUS_MD)
        radius = corner - thickness / 2
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(QColor(theme.ACCENT), thickness)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawArc(QRectF(corner - radius, corner - radius, radius * 2, radius * 2),
                        90 * 16, 90 * 16)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.LeftButton:
            return
        if self._drag_started:
            self._drag_started = False
            return
        if self.select_mode:
            self.check.setChecked(not self.check.isChecked())
            self.checkedChanged.emit()
            return
        if self.drop_host is not None:
            self.drop_host.select_sort_item(str(self.room.get("room_id")), event.modifiers())
            if event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
                return
        self.clicked.emit(self.room)

    def mousePressEvent(self, event) -> None:
        self._press_pos = event.pos()
        self._drag_started = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        """拖动 = 在关注列表里上下排序；拖到画面墙上就是在那个格子里播放。"""
        if not (event.buttons() & Qt.LeftButton):
            return
        start = getattr(self, "_press_pos", None)
        if start is None:
            return
        if (event.pos() - start).manhattanLength() < QApplication.startDragDistance():
            return
        host = self.drop_host
        if host is None or self._drag_started:
            return
        self._press_pos = None
        mime = QMimeData()
        room_id = str(self.room.get("room_id"))
        mime.setData(ROOM_MIME, room_id.encode("utf-8"))     # 落到画面墙：播放这一路
        mime.setData(NAV_MIME, room_id.encode("utf-8"))      # 落在列表里：排序
        mime.setText(room_id)
        drag_ids = host.dragged_room_ids(room_id)
        self._drag_started = True
        pixmap, hotspot = motion.lifted_drag(
            self._drag_pixmap(len(drag_ids)),
            QPoint(max(0, min(event.pos().x(), self.width() - 1)),
                   max(0, min(event.pos().y(), self.height() - 1))))
        host.drag_session.start(self, mime, pixmap, hotspot, self.mapToGlobal(event.pos()))

    def _index_in_host(self) -> int:
        if self.drop_host is None:
            return 0
        items = self.drop_host.visible_items()
        for index, item in enumerate(items):
            if item is self:
                return index
        return 0

    def prepare_drag_resize(self, pixel, region):
        # A visible target flushes the entire window. Hidden children can
        # settle their own layouts without revealing a card or saving pixels.
        for widget in (self.thumb, self.thumb.cover, self.thumb.face, self._check):
            if (widget is not None and not widget.isVisible()
                    and widget.testAttribute(Qt.WA_PendingResizeEvent)):
                widget.render(pixel, QPoint(), region, QWidget.RenderFlag(0))

    def _drag_pixmap(self, count: int = 1) -> QPixmap:
        """把这张卡片抽出来当拖动时跟着鼠标的"影子"（补一层卡片底色，看着是被抓起来）。"""
        pixmap = QPixmap(self.size())
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing, True)
        path = QPainterPath()
        path.addPath(continuous_path(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), theme.RADIUS_MD))
        painter.fillPath(path, QColor(theme.ELEVATED))
        painter.setPen(QPen(QColor(theme.ACCENT), 1))
        painter.drawPath(path)
        painter.end()
        self.render(pixmap, QPoint(), QRegion(), QWidget.DrawChildren)
        if count > 1:
            painter = QPainter(pixmap)
            badge = QRect(max(0, pixmap.width() - 39), 4, 35, 24)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.ACCENT))
            painter.drawPath(continuous_path(badge, 12))
            painter.setPen(QColor(theme.BG))
            painter.drawText(badge, Qt.AlignCenter, str(count))
            painter.end()
        return pixmap

    def mouseDoubleClickEvent(self, event) -> None:
        if not self.select_mode and not (event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)):
            (self.openRequested if self.drop_host is not None else self.addRequested).emit(self.room)

    # ---- 悬停（给预览用）----
    def _lift_frame(self, offset):
        if not self._compact:
            self._layout.setContentsMargins(8, 6-round(offset), 10, 6+round(offset))

    def _set_hovered(self, hovered: bool) -> None:
        hovered = bool(hovered)
        if self.property("hovered") is hovered:
            return
        self.setProperty("hovered", hovered)
        if self._card_mode and not self._compact and not self._portrait_strip and motion.enabled():
            if self._lift is None:
                self._lift = QVariantAnimation(self)
                self._lift.setDuration(300)
                self._lift.setEasingCurve(QEasingCurve.OutCubic)
                self._lift.valueChanged.connect(self._lift_frame)
            self._lift.stop()
            self._lift.setStartValue(float(6 - self._layout.contentsMargins().top()))
            self._lift.setEndValue(2. if hovered else 0.)
            self._lift.start()
        _repolish(self)
        self.update()

    def _clear_hover_if_outside(self) -> None:
        if self.rect().contains(self.mapFromGlobal(QCursor.pos())):
            return
        self._set_hovered(False)
        if self.room.get("room_id"):
            self.unhovered.emit(self.room)

    def play_live_alert(self) -> None:
        """刚从「未开播」变成「直播中」：先落一滴粉色水滴，砸中徽标再把它切成「直播中」。"""
        self.room["live"] = True          # 状态先记下（排序要用），徽标等砸中再换
        host = self.parentWidget()
        if host is None or not self.badge.isVisible():     # 收起侧栏时徽标是隐藏的
            self.set_live(True)
            return
        if self._alert is None or self._alert.parentWidget() is not host:
            self._alert = LiveAlert(host)      # 画在列表容器上，气泡才能盖住上面一行
        badge_origin = self.badge.mapTo(host, QPoint(0, 0))
        self._alert.play(QRect(badge_origin, self.badge.size()),
                         on_impact=self._on_live_impact, list_mode=not self._card_mode)

    def drop_live_alert(self) -> None:
        """条目被移除时把动效一起收掉。"""
        if self._alert is not None:
            self._alert.stop()
            self._alert.deleteLater()
            self._alert = None

    def _on_live_impact(self) -> None:
        """水滴砸中的那一刻：徽标变成粉色的「直播中」+ 直播中该有的提示。"""
        self.set_live(True)

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self._hover_leave_timer.stop()
        self._set_hovered(True)
        if self.room.get("room_id"):
            self.hovered.emit(self.room)

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        # 头像、封面都是子控件，从上往下跨过它们时 Qt 可能短暂发出 leave。
        # 延迟后按全局坐标确认，避免收起模式的悬停底色一闪即灭。
        self._hover_leave_timer.start()

    # ---- 拖动排序（列表内部）----
    def _nav_room_id(self, event) -> str:
        return bytes(event.mimeData().data(NAV_MIME)).decode("utf-8", "ignore")

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(NAV_MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        if not event.mimeData().hasFormat(NAV_MIME) or self.drop_host is None:
            return
        event.acceptProposedAction()
        self.drop_host.hover_drag(self._nav_room_id(event),
                                  self.mapToGlobal(event.position().toPoint()))

    def dragLeaveEvent(self, event) -> None:
        pass                              # 离开某一格不等于拖动结束

    def dropEvent(self, event) -> None:
        if not event.mimeData().hasFormat(NAV_MIME) or self.drop_host is None:
            return
        event.acceptProposedAction()
        self.drop_host.finish_drag(self._nav_room_id(event),
                                   self.mapToGlobal(event.position().toPoint()))

    def _context_menu(self) -> QMenu:
        """卡片右键菜单。

        内容单独一个方法，好处是自检可以直接看有哪些项、并触发某一项验证接线，
        不用真的把菜单弹出来（弹出来会挡住自检、也没法断言）。
        """
        menu = motion.AnimatedMenu(self)
        if not self.select_mode:
            menu.addAction("取消置顶" if self._pinned else "置顶").triggered.connect(
                lambda _checked=False: self.pinToggled.emit(self.room))
        if self.drop_host is not None:
            room_id = str(self.room.get("room_id"))
            selected = self.drop_host.selected_sort_ids()
            count = len(selected) if room_id in selected else 1
            prefix = f"将选中的 {count} 张" if count > 1 else ""
            menu.addAction(f"{prefix}移到最前").triggered.connect(
                lambda _checked=False: self.drop_host.move_sort_selection(room_id, True))
            menu.addAction(f"{prefix}移到最后").triggered.connect(
                lambda _checked=False: self.drop_host.move_sort_selection(room_id, False))
            folders = menu.addMenu("移入文件夹")
            for folder in self.drop_host.folders:
                if folder["type"] == "smart":
                    continue
                folders.addAction(folder["name"]).triggered.connect(
                    lambda _checked=False, fid=folder["id"]:
                    self.drop_host.move_to_folder(self.drop_host.dragged_room_ids(room_id), fid))
            folders.addSeparator()
            folders.addAction("新建文件夹…").triggered.connect(
                lambda: self.drop_host.prompt_folder(self.drop_host.dragged_room_ids(room_id)))
        if self.select_mode:
            return menu
        menu.addSeparator()
        menu.addAction("加入画面墙").triggered.connect(
            lambda _checked=False: self.addRequested.emit(self.room))
        url = (self.drop_host.browser_url_resolver(self.room)
               if self.drop_host is not None else "")
        if url:
            menu.addAction("用默认浏览器打开直播间").triggered.connect(
                lambda _checked=False: self.openBrowserRequested.emit(url))
        menu.addSeparator()
        menu.addAction("移除关注").triggered.connect(
            lambda _checked=False: self.removeRequested.emit(self.room))
        return menu

    def contextMenuEvent(self, event) -> None:
        room_id = str(self.room.get("room_id"))
        if (not self.select_mode and self.drop_host is not None
                and room_id not in self.drop_host.selected_sort_ids()):
            self.drop_host.clear_sort_selection()
        self._context_menu().exec_context(event)
