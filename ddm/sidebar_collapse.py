"""Sidebar collapse and expansion coordination; original Sidebar owns animation and timers."""
from PySide6.QtCore import Qt
from . import theme
from .sidebar_navigation import RAIL_WIDTH
from .widget_support import NAV_ITEM_GAP
from PySide6.QtCore import QPoint, QRect, QRectF, QTimer, Qt, Signal
from . import follow_folders, layouts, motion, theme, version as version_module


class SidebarCollapse:
    def __init__(self, host):
        self.host = host
        self._portrait_extents = {}

    def wall_size_for(self, size, collapsed):
        host = self.host
        width, height = size
        if host.side == 'left' and host._column.isHidden():
            target = theme.SIDEBAR_RAIL_WIDTH if collapsed else theme.SIDEBAR_WIDTH
            return max(1, width - target), height
        if host.collapsed == collapsed:
            return width, height
        if host.side != 'top':
            difference = theme.SIDEBAR_WIDTH - theme.SIDEBAR_RAIL_WIDTH
            return max(1, width + (difference if collapsed else -difference)), height
        extent = self._portrait_extents.get(collapsed)
        if extent is None:
            difference = max(0, host.scroll.minimumHeight() + host._layout.spacing())
            extent = host.height() + (-difference if collapsed else difference)
        return width, max(1, height + host.height() - extent)

    def toggle_collapsed(self) -> None:
        host = self.host
        host.set_collapsed(not host.collapsed)

    def sync_toggle_arrow(self) -> None:
        """收起键的箭头方向：横屏左右、竖屏上下（用户要求）。"""
        host = self.host
        toggle = getattr(host, "toggle_button", None)
        if toggle is None:
            return
        if hasattr(toggle, "set_orientation"):
            toggle.set_orientation(host.side == "top", host.collapsed)

    def set_follow_hidden(self, hidden: bool) -> None:
        host = self.host
        if host.side != 'left' or hidden == host._column.isHidden():
            return
        editor = getattr(host, 'room_add_panel', None)
        if hidden and editor is not None:
            editor.close_editor()
        self._set_left_column(host.collapsed, hidden)
        host.navigation.activate(host.navigation.follow_button)
        host.followHiddenChanged.emit(hidden)

    def set_collapsed(self, collapsed: bool, animate: bool = True) -> None:
        """一次提交完整布局；保留 animate 参数供既有调用方使用。"""
        host = self.host
        if collapsed == host.collapsed:
            return
        editor = getattr(host, 'room_add_panel', None)
        if editor is not None:
            editor.close_editor()
        if host.side == "top":
            if host.isVisible():
                self._portrait_extents[host.collapsed] = host.height()
            host.collapsed = collapsed
            # 竖屏：宽度始终撑满，收起/展开只影响露出哪些控件。
            host._layout.setContentsMargins(10, 8, 10, 8)
            host._sync_top_mode()
            if not collapsed:
                for item in host._items:
                    item.set_compact(False)
                host.list_box.relayout(animate=False)
            host.collapsedChanged.emit(collapsed)
            return

        self._set_left_column(collapsed, host._column.isHidden())
        host.collapsedChanged.emit(collapsed)

    def _center_entry(self):
        host = self.host
        viewport = host.scroll.viewport()
        y = host.list_box.mapFrom(viewport, viewport.rect().center()).y()
        # 同一主播可能在智能文件夹中另有副本，保留当前显示的那一行。
        for entry in (*host._items, *host._smart_cards.values(), *host._folder_buttons.values()):
            if entry.isVisible() and entry.y() <= y < entry.y() + entry.height() + NAV_ITEM_GAP:
                return entry
        return None

    def _set_left_column(self, collapsed, hidden):
        host = self.host
        updates_enabled = host.updatesEnabled()
        items = host._items
        bar = host.scroll.verticalScrollBar()
        viewport = host.scroll.viewport()
        reposition = host.collapsed != collapsed and host.scroll.isVisible() and bar.value() > 0
        # 连续收放时滚动条最大值可能还没更新，按实际排版高度判断是否贴底。
        at_bottom = reposition and bar.value() + viewport.height() >= host.list_box.minimumHeight()
        anchor = self._center_entry() if reposition and not at_bottom else None
        host.setUpdatesEnabled(False)
        host._collapse_animating = True
        try:
            try:
                host.collapseAnimationChanged.emit(True)
                for item in items:
                    item.thumb.stop()
                    item.thumb.set_cover_hold(True)
                if host.collapsed != collapsed:
                    host.collapsed = collapsed
                    host._apply_collapsed_controls()
                host._column.setVisible(not hidden)
                width = theme.SIDEBAR_RAIL_WIDTH if collapsed else theme.SIDEBAR_WIDTH
                host._finish_collapse(RAIL_WIDTH if hidden else RAIL_WIDTH + width)
            finally:
                # 宽度确定后先重排画面墙，再准备可见封面并释放侧栏绘制。
                host._collapse_animating = False
                host.collapseAnimationChanged.emit(False)
            if hidden:
                return
            host._outer_layout.activate()
            host._layout.activate()
            host.list_box.relayout(animate=False)
            if at_bottom or anchor is not None:
                end = host.list_box.minimumHeight() - viewport.height()
                target = end if at_bottom else anchor.geometry().center().y() - viewport.rect().center().y()
                bar.setValue(min(target, end))
            for item in items:
                item.layout().activate()
                item.thumb.set_cover_hold(False)
                if not item.thumb.visibleRegion().isEmpty():
                    item.thumb.refresh_cover()
                item.thumb.update()
            for card in host._smart_cards.values():
                card.update()
        finally:
            for item in items:
                item.thumb.set_cover_hold(False)
            host.setUpdatesEnabled(updates_enabled)

    def apply_collapsed_controls(self) -> None:
        """在暂停绘制期间对齐控件与条目的最终显示状态。"""
        host = self.host
        collapsed = host.collapsed
        for widget in (host.search, host.status_row, host.normal_bar, host.batch_bar,
                       host.logo_label, host.batch_button, host.tool_row):
            widget.setVisible(not collapsed and (widget is not host.batch_bar or host.select_mode))
        host._sync_account_row_shape()
        host.account_row.setVisible(host._account_row_should_show())
        # 窄条里列表一出现滚动条就会把内容挤窄，上下两排头像就对不齐了；
        # 收起时干脆不显示滚动条，滚轮照样能滚
        host.scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff if collapsed else Qt.ScrollBarAlwaysOn)
        for index in range(host.title_box.count()):
            widget = host.title_box.itemAt(index).widget()
            if widget:
                widget.setVisible(not collapsed)
        host._layout.setContentsMargins(8 if collapsed else 12, 14, 8 if collapsed else 12, 12)
        host._sync_toggle_arrow()
        host._sync_appearance_row()
        for item in host._items:
            item.set_compact(collapsed)
        host.list_box.relayout(animate=False)

    def finish_collapse(self, target: int) -> None:
        """把最终宽度提交到关注栏和画面墙的共用布局。"""
        host = self.host
        host.setFixedWidth(target)
        if host.parentWidget() is not None:
            layout = host.parentWidget().layout()
            if layout is not None:
                layout.activate()
