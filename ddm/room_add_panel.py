"""In-window room entry anchored to the sidebar or replacement tile; never replaces search or follow content."""
from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QLayout, QMenu,
    QPlainTextEdit, QVBoxLayout, QWidget)
from shiboken6 import isValid
from . import theme
from .avatar_widgets import Avatar
from .corner_geometry import continuous_path
from .follow_folders import default_folder
from .room_add_followed import FollowedRoomPicker, PresetRoomPicker
from .room_folder_controls import _add_folder_option, _create_folder_for_dialog
from .sidebar_navigation import NavigationButton
from .ui import ActionButton
from .ui.labels import ElidedLabel


class RoomAddPanel(QFrame):
    submitted = Signal(str, str)
    cancel_requested = Signal()
    dismissed = Signal()
    followed_requested = Signal()
    followed_selected = Signal(str)
    followed_filter_changed = Signal(bool)
    preset_selected = Signal(dict, str)

    def __init__(self, sidebar, *, followed_live_only=False):
        windows = QApplication.platformName() == 'windows'
        flags = Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint if windows else Qt.Widget
        super().__init__(sidebar.window(), flags)
        self.sidebar = sidebar
        sidebar.room_add_panel = self
        self._header_add_button = sidebar.navigation.add_button
        self._header_add_button.closeRequested.connect(self.close_editor)
        self.dismissed.connect(self._header_add_button.panel_dismissed)
        self.busy = False
        self._replacing = False
        self._replacement_tile = None
        self._focus_on_close = None
        self.folder_id = ''
        self.folder_names = set()
        self.folder_creator = sidebar.create_folder
        self.setObjectName('InlineRoomAdd')
        self.setProperty('customControlSurface', True)
        if windows:
            # A child HWND shares the owner's backing store and can expose overlapping video first.
            self.setAttribute(Qt.WA_TranslucentBackground)
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 8, 10, 10)
        box.setSpacing(6)
        self._top = top = QHBoxLayout()
        top.setSpacing(4)
        self.entry = QPlainTextEdit()
        self.entry.setObjectName('InlineRoomInput')
        self.entry.setPlaceholderText('房间号或链接，每行一个')
        self.entry.setMinimumHeight(32)
        self.entry.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.entry.textChanged.connect(self._update_count)
        self.entry.installEventFilter(self)
        top.addWidget(self.entry, 1)
        self.replacement_prefix = QLabel('替换 ·')
        self.replacement_prefix.hide()
        top.addWidget(self.replacement_prefix)
        self.replacement_avatar = None
        self.replacement_title = ElidedLabel()
        self.replacement_title.setTextFormat(Qt.PlainText)
        self.replacement_title.hide()
        top.addWidget(self.replacement_title, 1)
        self.manual_button = NavigationButton('输入房间号或链接', 'rename')
        self.manual_button.setFixedSize(24, 24)
        self.manual_button.hide()
        self.manual_button.clicked.connect(lambda: self.followed_toggle.setChecked(False))
        top.addWidget(self.manual_button)
        self.close_button = NavigationButton('关闭添加', 'close')
        self.close_button.setFixedSize(24, 24)
        self.close_button.clicked.connect(self.close_editor)
        top.addWidget(self.close_button, 0, Qt.AlignTop)
        box.addLayout(top, 1)
        self.error = ElidedLabel('')
        self.error.setToolTip('')
        self.error.hide()
        box.addWidget(self.error)
        self.footer = QWidget(self)
        footer = QHBoxLayout(self.footer)
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(6)
        self.folder_button = ActionButton()
        self.folder_button.setMaximumWidth(120)
        self.folder_button.setToolTip('添加到文件夹')
        menu = QMenu(self.folder_button)
        menu.aboutToShow.connect(self._populate_folders)
        self.folder_button.setMenu(menu)
        footer.addWidget(self.folder_button)
        self.import_button = NavigationButton('从平台账号导入关注', 'import_follows')
        self.import_button.setFixedSize(24, 24)
        self.import_button.clicked.connect(self._import)
        footer.addWidget(self.import_button)
        self.followed_toggle = NavigationButton('从关注列表选择', 'follow')
        self.followed_toggle.setFixedSize(24, 24)
        self.followed_toggle.setCheckable(True)
        self.followed_toggle.hide()
        footer.addWidget(self.followed_toggle)
        self.preset_button = NavigationButton('频道预设', 'tv')
        self.preset_button.setFixedSize(24, 24)
        self.preset_button.setCheckable(True)
        self.preset_button.hide()
        footer.addWidget(self.preset_button)
        self._file_filters = []
        footer.addStretch(1)
        self.cancel_button = ActionButton('取消解析')
        self.cancel_button.hide()
        self.cancel_button.clicked.connect(self.cancel_requested)
        footer.addWidget(self.cancel_button)
        self.submit_button = ActionButton('添加')
        self.submit_button.setObjectName('PrimaryButton')
        self.submit_button.clicked.connect(lambda: self.submitted.emit(self.entry.toPlainText(), self.folder_id))
        footer.addWidget(self.submit_button)
        box.addWidget(self.footer)
        self.followed = None
        self._initial_live_only = followed_live_only
        self.followed_toggle.toggled.connect(self._toggle_followed)
        self.presets = None
        self._initial_presets = []
        self.preset_button.toggled.connect(self._toggle_presets)
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.timeout.connect(self.fit_to_search)
        theme.signals().changed.connect(self._theme)
        self._theme()
        self.hide()
        self._update_count()

    def _theme(self):
        if self._replacement_tile is None:
            self.entry.setStyleSheet(f'background:transparent; border:none; padding:0; color:{theme.TEXT1};')
        else:
            self.entry.setStyleSheet(
                f'QPlainTextEdit {{background:{theme.BG}; color:{theme.TEXT1}; border:1px solid {theme.BORDER_STRONG};'
                f'border-radius:8px; padding:5px 7px;}} QPlainTextEdit:focus {{border-color:{theme.ACCENT};}}')
        self.error.setStyleSheet(f'color:{theme.ERROR};')
        self.update()

    def _set_replacement_tile(self, tile):
        if self.replacement_avatar is not None:
            self._top.removeWidget(self.replacement_avatar)
            self.replacement_avatar.hide()
            self.replacement_avatar.deleteLater()
            self.replacement_avatar = None
        previous = self._replacement_tile
        self._replacement_tile = tile
        if (tile is None) != (previous is None):
            # The sidebar shares the input row with Close. In a tile, keep a
            # separate header above both the picker and the manual input.
            if tile is None:
                self.layout().removeWidget(self.entry)
                self._top.insertWidget(0, self.entry, 1)
            else:
                self._top.removeWidget(self.entry)
                self.layout().insertWidget(1, self.entry, 1)
            self.layout().setStretch(0, 1 if tile is None else 0)
            self._top.setAlignment(self.close_button, Qt.AlignTop if tile is None else Qt.AlignVCenter)
            self.replacement_prefix.setVisible(tile is not None)
            self.replacement_title.setVisible(tile is not None)
            label = '关闭添加' if tile is None else '关闭替换'
            self.close_button.setToolTip(label)
            self.close_button.setAccessibleName(label)
            self._theme()
        if tile is not None:
            room = tile.room
            name = str(room.get('uname') or room['room_id'])
            self.replacement_title.setText(name)
            avatar = self.replacement_avatar = Avatar(name, 0, size=28, parent=self)
            face = next((item.thumb.face_pixmap() for item in self.sidebar.items()
                         if str(item.room['room_id']) == str(room['room_id'])), None)
            avatar.set_pixmap_image(face)
            self._top.insertWidget(self._top.indexOf(self.replacement_title), avatar)
            avatar.show()

    def _embedded(self):
        tile = self._replacement_tile
        # Smaller tiles cannot fit the search controls and one complete row.
        return tile is not None and isValid(tile) and tile.width() >= 280 and tile.height() >= 190

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(theme.qcolor(theme.CONTENT))
        if self._embedded():
            painter.setPen(Qt.NoPen)
            radius = 0 if self._replacement_tile.wall_seamless else 8
            painter.drawPath(continuous_path(QRectF(self.rect()), radius))
        else:
            painter.setPen(QPen(theme.qcolor(theme.ACCENT), 1))
            painter.drawPath(continuous_path(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 11.5))

    def _sidebar_add_button(self):
        navigation = self.sidebar.navigation
        return navigation.collapsed_add_button if self.sidebar.collapsed else navigation.add_button

    def open(self, *, can_choose_followed=False, focus_on_close=None, replacing=False, replacement_tile=None):
        self._focus_on_close = self._sidebar_add_button() if focus_on_close is None else focus_on_close
        if not self.busy:
            self._replacing = replacing
            self.entry.setPlaceholderText('输入要替换到此格的房间号或链接' if replacing else '房间号或链接，每行一个')
            self._update_count()
            self.followed_toggle.setChecked(False)
            self._set_replacement_tile(replacement_tile)
            self.followed_toggle.setVisible(can_choose_followed)
            if self.followed is not None:
                self.followed.search.clear()
            self.preset_button.setChecked(False)
            if self.presets is not None:
                self.presets.search.clear()
            selected = self.sidebar.get_folder(self.folder_id)
            if selected is None or selected.get('type', 'normal') != 'normal':
                self.folder_id = ''
                selected = self.sidebar.default_folder()
            self._set_folder_label(selected['name'])
            if replacement_tile is not None:
                self.followed_toggle.setChecked(True)
                if not self.followed.groups:
                    self.followed_toggle.setChecked(False)
        self.fit_to_search()
        self.ensurePolished()
        self.layout().activate()
        from .panel_motion import show_panel
        if self._embedded():
            show_panel(self, self._replacement_tile, 'replace')
        else:
            show_panel(self, self._focus_on_close, 'add')
        self.raise_()
        if self.isWindow():
            self.activateWindow()
        focus = self.followed.search if self.followed_toggle.isChecked() else self.entry
        focus.setFocus(Qt.OtherFocusReason)

    def _toggle_followed(self, expanded):
        if expanded:
            self.preset_button.setChecked(False)
            if self.followed is None:
                self.followed = FollowedRoomPicker(self.sidebar, self)
                self.followed.live_only.setChecked(self._initial_live_only)
                self.followed.live_only.toggled.connect(self.followed_filter_changed)
                self.followed.selected.connect(self.followed_selected)
                self.layout().addWidget(self.followed)
            self.followed_requested.emit()
        if self._replacement_tile is not None:
            self.entry.setVisible(not expanded)
            self.footer.setVisible(not expanded)
            self.manual_button.setVisible(expanded)
        self.followed.setVisible(expanded)
        if self.isVisible():
            self.fit_to_search()
        if expanded:
            self.followed.search.setFocus(Qt.OtherFocusReason)
        elif self.isVisible():
            focus = self.entry if self._replacement_tile is not None else self.followed_toggle
            focus.setFocus(Qt.OtherFocusReason)

    def _toggle_presets(self, expanded):
        if expanded:
            self.followed_toggle.setChecked(False)
            if self.presets is None:
                self.presets = PresetRoomPicker(self)
                self.presets.selected.connect(lambda key: self.preset_selected.emit(self.presets.rooms[key], self.folder_id))
                self.presets.file_button.clicked.connect(self._choose_files)
                self.layout().addWidget(self.presets)
                self.presets.load(self._initial_presets, bool(self._file_filters))
                self._initial_presets = []
        self.presets.setVisible(expanded)
        if self.isVisible():
            self.fit_to_search()
            if expanded:
                first_control = self.presets.search if self.presets.rooms else self.presets.file_button
                first_control.setFocus(Qt.OtherFocusReason)
            else:
                self.preset_button.setFocus(Qt.OtherFocusReason)

    def _populate_folders(self):
        menu = self.folder_button.menu()
        menu.clear()
        folders = self.sidebar.folder_state()
        self.folder_names = {folder['name'] for folder in folders}
        selected = _add_folder_option(self, menu, '', default_folder(folders)['name'])
        for folder in folders:
            if folder.get('type', 'normal') == 'normal':
                action = _add_folder_option(self, menu, folder['id'], folder['name'])
                if folder['id'] == self.folder_id:
                    selected = action
        self._select_folder(selected)
        menu.addSeparator()
        menu.addAction('新建文件夹…').triggered.connect(lambda: _create_folder_for_dialog(self, self.folder_creator))

    def _set_folder_label(self, name):
        self._folder_name = name
        self.folder_button.setText(name)
        self.folder_button.setToolTip('添加到：' + name)

    def _select_folder(self, action):
        self.folder_id = action.data()
        self._set_folder_label(action.text())
        for option in self.folder_button.menu().actions():
            if option.isCheckable():
                option.setChecked(option is action)

    def _update_count(self):
        count = len({line.strip() for line in self.entry.toPlainText().splitlines() if line.strip()})
        if self._replacing:
            self.submit_button.setText('替换中…' if self.busy else '替换')
        else:
            self.submit_button.setText('添加中…' if self.busy else (f'添加 {count} 个' if count else '添加'))
        self.submit_button.setEnabled(bool(count) and not self.busy)
        if not self.busy:
            self.error.hide()
        if self.isVisible() and self.sidebar.side == 'left':
            self._fit_timer.start(0)

    def set_busy(self, busy):
        self.busy = busy
        self.cancel_button.setVisible(busy)
        self.entry.setReadOnly(busy)
        self.folder_button.setEnabled(not busy)
        self.import_button.setEnabled(not busy)
        self.followed_toggle.setEnabled(not busy)
        if self.followed is not None:
            self.followed.setEnabled(not busy)
        self.preset_button.setEnabled(not busy)
        if self.presets is not None:
            self.presets.setEnabled(not busy)
        self._update_count()

    def show_error(self, message):
        self.error.setText(message)
        self.error.setToolTip(message)
        self.error.show()
        self.fit_to_search()

    def close_editor(self, *, click_target=None):
        if self.isHidden():
            return
        owner = self.parentWidget()
        restore_owner = self.isWindow() and (self.isActiveWindow() or click_target is not None)
        focus_target, self._focus_on_close = self._focus_on_close, None
        focused = QApplication.focusWidget()
        if (restore_owner and click_target is not None and click_target.isEnabled()
                and click_target.focusPolicy() & Qt.ClickFocus):
            click_target.setFocus(Qt.MouseFocusReason)
        elif focus_target is not None and focused is not None and self.isAncestorOf(focused):
            if not isValid(focus_target) or not focus_target.isVisible() or not focus_target.isEnabled():
                focus_target = owner
            focus_target.setFocus(Qt.OtherFocusReason)
        self._fit_timer.stop()
        self.hide()
        if restore_owner and owner.isVisible():
            owner.activateWindow()
        self.followed_toggle.setChecked(False)
        self.preset_button.setChecked(False)
        self._set_replacement_tile(None)
        self.dismissed.emit()

    def _close_if_owner_hidden(self):
        owner = self.parentWidget()
        if owner.isHidden() or owner.isMinimized():
            self.close_editor()

    def closeEvent(self, event):
        self.close_editor()
        super().closeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        QApplication.instance().installEventFilter(self)
        if self._embedded():
            self._fit_timer.start(0)

    def hideEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(event)

    def _import(self):
        self.close_editor()
        self.sidebar.import_button.click()

    def set_presets(self, rooms, filters):
        self._file_filters = list(dict.fromkeys(filters))
        if self.presets is None:
            self._initial_presets = rooms
        else:
            self.presets.load(rooms, bool(self._file_filters))
        available = bool(rooms or self._file_filters)
        if not available:
            self.preset_button.setChecked(False)
        self.preset_button.setVisible(available)

    def _choose_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, '选择播放列表', '', ';;'.join(self._file_filters))
        if paths:
            text = self.entry.toPlainText().strip()
            self.entry.setPlainText('\n'.join([text, *paths] if text else paths))
            self.preset_button.setChecked(False)
            self.entry.setFocus(Qt.OtherFocusReason)

    def _cover_tile(self, tile):
        # The video and controls have their own HWNDs. Match the tile in physical
        # pixels even when Windows gives this surface a different monitor DPI.
        if self.isWindow() and self.isVisible() and tile.internalWinId():
            import ctypes
            from ctypes import wintypes

            rect = wintypes.RECT()
            user32 = ctypes.windll.user32
            if user32.GetWindowRect(wintypes.HWND(int(tile.internalWinId())), ctypes.byref(rect)):
                if user32.SetWindowPos(wintypes.HWND(int(self.winId())), None, rect.left, rect.top,
                                       rect.right - rect.left, rect.bottom - rect.top, 0x14):  # no Z-order or focus change
                    return
        origin = tile.mapToGlobal(QPoint()) if self.isWindow() else tile.mapTo(self.parentWidget(), QPoint())
        self.setGeometry(QRect(origin, tile.size()))

    def fit_to_search(self):
        sidebar = self.sidebar
        parent = self.parentWidget()
        width = max(160, min(400, parent.width() - 16))
        tile = self._replacement_tile
        if tile is not None and not isValid(tile):
            self.close_editor()
            return
        embedded = self._embedded()
        quick = tile is not None and self.followed_toggle.isChecked()
        self.layout().setSizeConstraint(QLayout.SetNoConstraint if embedded else QLayout.SetDefaultConstraint)
        if embedded:
            self.setMinimumSize(0, 0)
            self._cover_tile(tile)
            width = self.width()
            inset = max(10, min(32, width // 40), (width - (960 if quick else 560) + 1) // 2)
        else:
            inset = 10
        height = 18 if quick else 132
        if tile is not None:
            height += self._top.sizeHint().height() + (0 if quick else self.layout().spacing())
        if not self.error.isHidden():
            height += 24
        expanded = self.presets if self.preset_button.isChecked() else self.followed
        if expanded is not None and not expanded.isHidden():
            desired_height = 280 if expanded is self.followed or self.presets.rooms else expanded.sizeHint().height()
            if embedded and quick:
                desired_height = 580
            available = self.height() if embedded else parent.height()
            expanded_height = max(0, min(desired_height, available - height - 6))
            expanded.setFixedHeight(expanded_height)
            height += expanded_height + 6
        padding = max(0, (self.height() - height) // 2) if embedded else 0
        self.layout().setContentsMargins(inset, 8 + padding, inset, 10 + padding)
        if tile is not None:
            point = tile.mapTo(parent, QPoint((tile.width() - width) // 2, (tile.height() - height) // 2))
        elif sidebar.side == 'left':
            point = sidebar.mapTo(parent, QPoint(sidebar.width() + 4, 12))
        else:
            button = self._sidebar_add_button()
            point = button.mapTo(parent, QPoint(button.width() - width, button.height() + 6))
        icon_space = self.import_button.width() + (self.followed_toggle.width() + 6
                                                 if not self.followed_toggle.isHidden() else 0)
        preset_width = self.preset_button.width() + 6 if not self.preset_button.isHidden() else 0
        cancel_width = self.cancel_button.sizeHint().width() + 6 if not self.cancel_button.isHidden() else 0
        used = 38 + icon_space + preset_width + self.submit_button.sizeHint().width() + cancel_width
        folder_width = max(52, min(120, width - 2 * (inset - 10) - used))
        self.folder_button.setMaximumWidth(folder_width)
        if hasattr(self, '_folder_name'):
            self.folder_button.setText(self.folder_button.fontMetrics().elidedText(
                self._folder_name, Qt.ElideRight, max(20, folder_width - 30)))
        if embedded:
            return
        point.setX(max(8, min(point.x(), parent.width() - width - 8)))
        point.setY(max(0, min(point.y(), parent.height() - height)))
        if self.isWindow():
            point = parent.mapToGlobal(point)
            # Hiding a picker invalidates the layout, but the native window still
            # enforces its previous minimum size until the layout is activated.
            self.layout().activate()
        self.setGeometry(QRect(point, QSize(width, height)))
        if self.isVisible() and not self.isWindow():
            self.raise_()

    def eventFilter(self, watched, event):
        # A tool window shares the host's Esc shortcut for leaving fullscreen.
        if (event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress)
                and event.key() == Qt.Key_Escape and not event.modifiers()
                and isinstance(watched, QWidget) and watched.window() is self.window()
                and (watched is self or self.isAncestorOf(watched)) and self.isVisible()
                and QApplication.activePopupWidget() is None):
            event.accept()
            if event.type() == QEvent.KeyPress:
                self.close_editor()
            return True
        if watched is self.entry and event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() & Qt.ControlModifier:
                if self.submit_button.isEnabled():
                    self.submit_button.click()
                return True
        if self.isVisible():
            owner = self.parentWidget()
            if watched is owner and event.type() == QEvent.Hide:
                # WebEngine can temporarily hide the owner while creating native windows.
                QTimer.singleShot(0, self, self._close_if_owner_hidden)
            elif watched is owner and event.type() in (QEvent.Resize, QEvent.Move) and self.isWindow():
                self.fit_to_search()
            elif watched is self and event.type() in (QEvent.Resize, QEvent.DevicePixelRatioChange) and self._embedded():
                self._fit_timer.start(0)
            elif watched is self._replacement_tile and event.type() == QEvent.Hide:
                self.close_editor()
            elif watched is self._replacement_tile and event.type() in (QEvent.Move, QEvent.Resize):
                self._fit_timer.start(0)
            elif watched in (self.sidebar, self.sidebar.search, self.sidebar.scroll, owner) and event.type() in (
                    QEvent.Resize, QEvent.Move, QEvent.LayoutRequest, QEvent.Show):
                self._fit_timer.start(0)
            elif (event.type() == QEvent.MouseButtonPress and isinstance(watched, QWidget)
                  and watched.window() is owner and watched is not self
                  and not self.isAncestorOf(watched)):
                if watched is not self._header_add_button or not self._header_add_button.panel_open:
                    self.close_editor(click_target=watched)
        return super().eventFilter(watched, event)
