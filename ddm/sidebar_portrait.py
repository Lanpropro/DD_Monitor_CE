"""Portrait toolbar and follow strip; borrow the landscape controls and signals."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLayout, QSizePolicy, QVBoxLayout, QWidget
from shiboken6 import delete
from .dock_feedback import attach


class PortraitBar(QWidget):
    resized = Signal()

    def minimumSizeHint(self):
        size = super().minimumSizeHint()
        size.setWidth(0)
        return size

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()


class PortraitSidebar:
    def __init__(self, host):
        self.host = host

    def ensure(self):
        host = self.host
        if host._bar_row is not None:
            return
        host._bar_row = PortraitBar(host)
        host._bar_row_box = QHBoxLayout(host._bar_row)
        host._bar_row_box.setSizeConstraint(QLayout.SetNoConstraint)
        host._bar_row.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        host._bar_row_box.setContentsMargins(0, 0, 0, 0)
        host._bar_row_box.setSpacing(6)
        host._bar_row.resized.connect(self.sync_density)
        self.follow_group = QWidget(host._bar_row)
        self.follow_box = QHBoxLayout(self.follow_group)
        self.follow_box.setContentsMargins(0, 0, 0, 0)
        self.follow_box.setSpacing(2)
        self.pin_bar = PortraitBar(host._bar_row)
        self.pin_bar.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.pin_box = QHBoxLayout(self.pin_bar)
        self.pin_box.setSizeConstraint(QLayout.SetNoConstraint)
        self.pin_box.setContentsMargins(0, 0, 0, 0)
        self.pin_box.setSpacing(6)
        self.pin_box.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.pin_bar.resized.connect(self.fit_pins)
        self.divider = QFrame(host._bar_row)
        self.divider.setObjectName('NavigationDivider')
        self.divider.setFixedSize(2, 18)
        self.controls = PortraitBar(host)
        self.controls.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.controls_box = QHBoxLayout(self.controls)
        self.controls_box.setSizeConstraint(QLayout.SetNoConstraint)
        self.controls_box.setContentsMargins(0, 0, 0, 0)
        self.controls_box.setSpacing(6)
        host._bar_row2 = QWidget(host)
        host._bar_row2_box = QHBoxLayout(host._bar_row2)
        host._bar_row2_box.setContentsMargins(0, 0, 0, 0)
        # Keep the old selection/spacing delegates valid; there is no right column.
        host._bar_right = QWidget(host._bar_row2)
        host._bar_right_box = QVBoxLayout(host._bar_right)
        host._bar_gaps = ()
        host._bar_right.hide()

    def _detach(self, widget):
        self.host._detach_from_rows(widget)
        self.controls_box.removeWidget(widget)
        self.follow_box.removeWidget(widget)

    def place_launcher(self):
        host = self.host
        launcher = host.workspace_controls.launcher
        if launcher.parentWidget() is not host._bar_row or host._bar_row_box.indexOf(launcher) != 1:
            host._bar_row_box.removeWidget(launcher)
            launcher.setParent(host._bar_row)
            host._bar_row_box.insertWidget(1, launcher)

    def fit_pins(self):
        # 只使用两组常驻按钮间的伸缩空间，放不下的入口仍保留在功能中心。
        remaining = self.pin_bar.width()
        for index in range(self.pin_box.count()):
            button = self.pin_box.itemAt(index).widget()
            remaining -= button.width()
            button.setVisible(remaining >= 0)
            remaining -= self.pin_box.spacing()

    def _animated_buttons(self):
        host, nav = self.host, self.host.navigation
        return (host.layout_button, host.wall_settings_button, host.replay_button, host.picture_in_picture_button,
                host.clear_wall_button, nav.monitor_button, host.notification_button, host.appearance_button,
                host.settings_button, nav.all_button, nav.live_button, nav.folder_toggle_button, host.batch_button,
                host.refresh_button, host.toggle_button, nav.add_button, nav.manage_button,
                nav.collapsed_search_button, nav.collapsed_add_button)

    def adopt(self):
        host, nav = self.host, self.host.navigation
        self.ensure()
        if not host._bar_in_use:
            nav.bottom.removeWidget(host.clear_wall_button)
            nav.filters.layout().removeWidget(nav.folder_toggle_button)
            for widget in (host._header_row, host.search, host._head_scroll, host.batch_bar,
                           host.notification_button, host.appearance_button, host.layout_button,
                           host.wall_settings_button, host.picture_in_picture_button, host.replay_button, host.clear_wall_button,
                           host.settings_button, host.account_row, host.toggle_button, nav.monitor_button,
                           nav.follow_button, nav.filters, nav.folder_toggle_button, nav.add_button, nav.manage_button,
                           nav.collapsed_search_button, host.batch_button, host.refresh_button):
                self._detach(widget)
            while host._bar_row_box.count():
                host._bar_row_box.takeAt(0)
            for widget in (nav.follow_button,):
                self.follow_box.removeWidget(widget)
                self.follow_box.addWidget(widget)
            host._bar_row_box.addWidget(self.follow_group)
            self.place_launcher()
            host._bar_row_box.addWidget(self.pin_bar, 1)
            for widget in (host.layout_button, host.wall_settings_button, host.replay_button,
                           host.picture_in_picture_button, host.clear_wall_button):
                host._bar_row_box.addWidget(widget)
            host._bar_row_box.addWidget(self.divider)
            nav.monitor_button.setProperty('dockRail', False)
            for widget in (nav.monitor_button, host.notification_button, host.appearance_button,
                           host.settings_button, host.account_row):
                host._bar_row_box.addWidget(widget)
            for widget in (host.search, host._head_scroll, host.batch_bar):
                self.controls_box.addWidget(widget, 1)
            for widget in (nav.filters, nav.folder_toggle_button, host.batch_button, host.refresh_button,
                           nav.collapsed_search_button, host.toggle_button, nav.add_button, nav.manage_button):
                self.controls_box.addWidget(widget)
            nav.filters.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            host.search.setMinimumWidth(96)
            self._detach(host.scroll)
            host._layout.insertWidget(0, host._bar_row)
            host._layout.insertWidget(1, self.controls)
            # Keep the entire follow-list subtree under the column. Reparenting
            # hundreds of styled card descendants is expensive on each switch.
            host._layout.insertWidget(2, host.scroll, 1)
            host._bar_in_use = True
            for button in self._animated_buttons():
                attach(button)
                button.setProperty('portraitDockMotion', True)
            self.sync_follow_drawers()
        host._bar_row.show()
        self.controls.show()

    def set_drawing_drawer(self, drawer):
        if drawer is not None and self.host.range_drawer is not None:
            self.host.range_drawer.dismiss(animate=False)
        self.host._drawing_drawer = drawer
        self.sync_follow_drawers()

    def sync_follow_drawers(self):
        host = self.host
        if not host._bar_in_use:
            return
        if host._portrait_follow_row is not None:
            index = self.remove_follow_drawer()
            host._layout.insertWidget(index, host.scroll, 1)
        drawer = host.range_drawer or host._drawing_drawer
        if drawer is None:
            return
        index = host._layout.indexOf(host.scroll)
        host._layout.removeWidget(host.scroll)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        host._layout.insertLayout(index, row, 1)
        row.addWidget(host.scroll, 1)
        host._layout.removeWidget(drawer)
        row.addWidget(drawer)
        host._portrait_follow_row = row

    def remove_follow_drawer(self):
        host = self.host
        row = host._portrait_follow_row
        index = host._layout.indexOf(row)
        row.removeWidget(host.scroll)
        row.takeAt(0)  # The other widget may be either drawer.
        host._layout.removeItem(row)
        host._portrait_follow_row = None
        delete(row)
        return index

    def sync_density(self):
        host = self.host
        if host.side != 'top' or not host._bar_in_use:
            return
        nav = host.navigation
        narrow = host.width() < 420
        for button in (host.layout_button, host.wall_settings_button, host.picture_in_picture_button, host.settings_button,
                       host.replay_button, host.clear_wall_button, nav.monitor_button):
            button.setProperty('dockRail', False)
            button.set_navigation_mode(True, width=30 if narrow else 34)
        replay = host.replay_button
        if narrow:
            if self.controls_box.indexOf(replay) < 0:
                host._bar_row_box.removeWidget(replay)
                self.controls_box.insertWidget(self.controls_box.indexOf(host.toggle_button), replay)
        elif host._bar_row_box.indexOf(replay) < 0:
            self.controls_box.removeWidget(replay)
            host._bar_row_box.insertWidget(host._bar_row_box.indexOf(host.picture_in_picture_button), replay)
        monitor = nav.monitor_button
        if host.width() < 520:
            if self.controls_box.indexOf(monitor) < 0:
                host._bar_row_box.removeWidget(monitor)
                self.controls_box.insertWidget(self.controls_box.indexOf(nav.filters), monitor)
        elif host._bar_row_box.indexOf(monitor) < 0:
            self.controls_box.removeWidget(monitor)
            host._bar_row_box.insertWidget(host._bar_row_box.indexOf(host.notification_button), monitor)
        nav.follow_button.setProperty('dockRail', True)
        header_spacing = max(0, min(6, (host.width() - 420) // 12))
        host._bar_row_box.setSpacing(header_spacing)
        self.controls_box.setSpacing(4 if narrow else 6)
        host.search.setMinimumWidth(0 if narrow else 96)
        for button in (host.notification_button, host.appearance_button):
            button.setObjectName('NavigationButton')
            button.setProperty('sidebarCompact', False)
            button.setFixedSize(30 if host.width() < 440 else 34, 34)
        for button in (nav.follow_button, host.layout_button, host.wall_settings_button,
                       host.picture_in_picture_button, host.replay_button, host.clear_wall_button,
                       nav.monitor_button, host.notification_button, host.appearance_button, host.settings_button,
                       host.workspace_controls.launcher, host.toggle_button):
            button.show()
        follow_controls = not host.collapsed and not host.select_mode
        for widget in (nav.filters, host.batch_button, host.refresh_button, nav.add_button, nav.manage_button):
            widget.setVisible(follow_controls)
        nav.folder_toggle_button.setProperty('horizontalFolderIcon', True)
        nav.folder_toggle_button.setVisible(follow_controls)
        host.account_row.setVisible(not host.select_mode)
        host.toggle_button.setObjectName('BarToggle')
        host.toggle_button.setFixedSize(22, 22)
        host._bar_row.setFixedHeight(max(34, self.follow_group.sizeHint().height(), host.account_row.height()))
        self.controls.setFixedHeight(max(34, host.search.sizeHint().height(), host.batch_bar.sizeHint().height()))

    def sync(self):
        host = self.host
        if host.side != 'top':
            host._sync_appearance_row()
            return
        self.adopt()
        select = host.select_mode
        host._head_scroll.setVisible(host.collapsed and not select)
        host.search.setVisible(not host.collapsed and not select)
        host.batch_bar.setVisible(select)
        host._bar_row2.hide()  # Legacy right-column container is no longer used.
        host.scroll.setVisible(not host.collapsed)
        for widget in (host._header_row, host.status_row, host.normal_bar, host.tool_row):
            widget.hide()
        host._sync_account_row_shape()
        host._sync_account_row_width()
        host._sync_toggle_arrow()
        if host.collapsed:
            host.refresh_strip()
        else:
            host._apply_scroll_axis()
        host._sync_appearance_row()
        self.sync_density()

    def release(self):
        host, nav = self.host, self.host.navigation
        if not host._bar_in_use:
            return
        if host._portrait_follow_row is not None:
            self.remove_follow_drawer()
        for row in (host._bar_row, self.controls, host._bar_row2):
            host._layout.removeWidget(row)
            row.hide()
        for button in self._animated_buttons():
            button.setProperty('portraitDockMotion', False)
        for widget in (nav.follow_button, host.toggle_button, nav.filters, nav.folder_toggle_button, nav.add_button,
                       nav.manage_button, nav.collapsed_search_button, host.batch_button, host.refresh_button, host.clear_wall_button,
                       nav.monitor_button, *host._column_order):
            self._detach(widget)
        for widget in host._column_order:
            host._layout.addWidget(widget)
        nav.follow_button.setParent(nav.rail)
        nav.follow_button.setProperty('dockRail', True)
        nav.top.insertWidget(0, nav.follow_button)
        nav.monitor_button.setParent(nav.rail)
        nav.monitor_button.setProperty('dockRail', True)
        nav.monitor_button.set_navigation_mode(True)
        host._detach_from_rows(host.appearance_button)
        host.appearance_button.setParent(host.status_row)
        for button in (host.layout_button, host.wall_settings_button, host.replay_button, host.picture_in_picture_button,
                       host.settings_button):
            self._detach(button)
            button.setParent(host.tool_row)
            host.tool_row.layout().addWidget(button)
            button.setSizePolicy(host._tool_button_policies[button])
        nav.folder_toggle_button.setParent(nav.filters)
        nav.filters.layout().addWidget(nav.folder_toggle_button)
        nav.folder_toggle_button.setProperty('horizontalFolderIcon', False)
        nav.filters.setParent(host._column)
        nav.filters.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        for button in (nav.add_button, nav.manage_button):
            button.setParent(nav.header)
            nav.header.layout().addWidget(button)
        host.search.setMinimumWidth(0)
        host.account_row.setSizePolicy(host._account_policy)
        host._bar_in_use = False
        host._sync_account_row_shape()
        host._sync_account_row_width()
