"""Layout presets and saved room combinations in one anchored popup."""
from PySide6.QtCore import QEvent, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QIcon, QWindow
from PySide6.QtWidgets import (
    QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QScrollArea, QSizePolicy, QStyle,
    QStyleOptionToolButton, QStylePainter, QToolButton, QVBoxLayout, QWidget
)

from . import layouts, theme
from .free_layout_draft import DRAFT_CARD, DrawingDraft
from .panel_resize import resize_edges, resized_rect, set_resize_cursor
from .ui import ActionButton, ElidedLabel, NavigationButton, SegmentedControl, TitleLabel


class _LayoutCard(QToolButton):
    def paintEvent(self, event):
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.text = self.fontMetrics().elidedText(option.text, Qt.ElideRight, max(0, self.width() - 16))
        QStylePainter(self).drawComplexControl(QStyle.CC_ToolButton, option)


class LayoutPicker(QFrame):
    chosen = Signal(str)
    groupChanged = Signal()
    sizeChanged = Signal(QSize)

    COLUMNS = 4
    DEFAULT_SIZE = QSize(456, 360)
    _icon_size = QSize(76, 42)
    _portrait_icon_size = QSize(74, 120)
    _portrait_group = '竖屏布局'
    _presets_key = '直播间组合'
    custom_layouts_key = '已保存布局'

    def __init__(self, current: str, parent=None, portrait: bool = False, *,
                 presets_host=None, preferred_size=None, available=None):
        super().__init__(parent, Qt.Popup)
        self.setObjectName('LayoutPicker')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._cards = {}
        self._sections = {}
        self._grid_arrangement = None
        self._resize_gesture = None
        self._resize_area = (available or self.screen().availableGeometry()).adjusted(6, 6, -6, -6)
        self.setMouseTracking(True)
        self._choosing_edit = False
        self._drawing = {}
        self._card_actions = None
        self.presets_page = None
        self.custom_layouts_page = None
        self.layout_presets = getattr(presets_host, 'layout_presets', None)
        self.drawing_draft = None
        if self.layout_presets is not None:
            try:
                self.drawing_draft = DrawingDraft.load(self.layout_presets.free.directory)
            except (ValueError, OSError):
                pass
        self.edit_button = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)
        self.header = QHBoxLayout()
        self.header.addWidget(TitleLabel('布局预设'))
        active_layout = layouts.BY_ID.get(current, layouts.BY_ID[layouts.DEFAULT_LAYOUT])
        library = getattr(self.layout_presets, 'free', None)
        self._free_pages = library.available() if library else {}
        current_free = library.applied.get(current) if library else None
        self.current_label = ElidedLabel('当前 · ' + (current_free.name if current_free else active_layout['name']))
        self.current_label.setObjectName('SettingsHint')
        self.current_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.header.addWidget(self.current_label, 1)
        if self.layout_presets is not None:
            editing = self.layout_presets.live_editor() is not None
            self.live_edit = ActionButton('退出绘制' if editing else '自由绘制', self)
            self.live_edit.setToolTip('保留当前排布，回到普通观看。' if editing else
                                      '在当前画面墙上移动、缩放或绘制格子，保留正在看的房间。')
            self.live_edit.clicked.connect(self._open_free_live_tools)
            self.header.addWidget(self.live_edit)
        outer.addLayout(self.header)

        groups = [(name, group) for name, group in layouts.GROUPS if group]
        # A saved shortcut or divider edit must remain reachable after removing
        # the separate chat category. A fresh installation shows only shapes.
        saved = self.layout_presets.overrides if self.layout_presets else {}
        for name, legacy in (('普通布局', layouts.DANMAKU_LAYOUTS),
                             ('竖屏布局', layouts.PORTRAIT_DANMAKU_LAYOUTS)):
            extra = [item for item in legacy if item['id'] in saved or item['id'] == current]
            if extra:
                groups = [(tab, group + extra if tab == name else group) for tab, group in groups]
        active = next((name for name, group in groups if any(item['id'] == current for item in group)), groups[0][0])
        keys = [name for name, _group in groups]
        if current_free:
            active = layouts.CUSTOM_GRID_GROUP
        if self.layout_presets is not None and self.layout_presets.items:
            keys.append(self.custom_layouts_key)
        if presets_host is not None:
            keys.append(self._presets_key)
        tab_labels = {self.custom_layouts_key: '已保存'}
        self.tabs = SegmentedControl([(name, tab_labels.get(name, name)) for name in keys], active, self)
        self.tabs.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._tabs = self.tabs.buttons
        self._tabs[layouts.CUSTOM_GRID_GROUP].setSizePolicy(QSizePolicy.MinimumExpanding, QSizePolicy.Fixed)
        for name in keys:
            if name in tab_labels:
                self._tabs[name].setToolTip(name)
                self._tabs[name].setAccessibleName(name)
        self.tabs.valueChanged.connect(self.set_group)
        outer.addWidget(self.tabs)

        self.scroll = QScrollArea(self)
        self.scroll.setObjectName('LayoutPresetScroll')
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidgetResizable(True)
        self._reflow_timer = QTimer(self, singleShot=True)
        self._reflow_timer.timeout.connect(self._reflow)
        self.scroll.viewport().installEventFilter(self)
        board = QWidget()
        board.setObjectName('LayoutPresetBoard')
        board_layout = QVBoxLayout(board)
        board_layout.setContentsMargins(0, 0, 0, 0)
        board_layout.setSpacing(8)
        board_layout.setAlignment(Qt.AlignTop)
        self._grid = QGridLayout()
        board_layout.addLayout(self._grid)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(8)
        self._grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.scroll.setWidget(board)
        outer.addWidget(self.scroll, 1)

        if presets_host is not None:
            from .room_presets_ui import RoomPresetsPage
            self._cards[self._presets_key] = []
            self._sections[self._presets_key] = []
            self.presets_page = RoomPresetsPage(presets_host, self)
            outer.addWidget(self.presets_page, 1)
        if self.custom_layouts_key in keys:
            from .layout_presets_ui import LayoutPresetsPage
            self._cards[self.custom_layouts_key] = []
            self._sections[self.custom_layouts_key] = []
            self.custom_layouts_page = LayoutPresetsPage(self, presets_host)
            outer.addWidget(self.custom_layouts_page, 1)
        if self.layout_presets is not None:
            self.drawn_header = QWidget(board)
            row = QHBoxLayout(self.drawn_header)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(4)
            row.addWidget(QLabel('我绘制的布局', objectName='SectionLabel'))
            self.free_layout = NavigationButton('新建自由布局', 'plus', self.drawn_header)
            self.free_layout.setFixedSize(28, 28)
            self.free_layout.clicked.connect(self._open_free_layout)
            row.addWidget(self.free_layout)
            board_layout.addWidget(self.drawn_header, 0, Qt.AlignLeft)
            self._drawn_grid = QGridLayout()
            self._drawn_grid.setSpacing(self._grid.spacing())
            self._drawn_grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            board_layout.addLayout(self._drawn_grid)
            footer = QHBoxLayout()
            footer.addStretch(1)
            self.edit_button = ActionButton('修改布局', self)
            self.edit_button.clicked.connect(self._request_edit)
            footer.addWidget(self.edit_button)
            outer.addLayout(footer)

        for name, group in groups:
            self._add_group(board, name, group, current)
        self._refresh_icons()
        theme.signals().changed.connect(self._refresh_icons)
        self.set_group(active)
        self.setMinimumSize(QSize(320, 245).boundedTo(self._resize_area.size()))
        size = (preferred_size or self.DEFAULT_SIZE).expandedTo(self.minimumSize()).boundedTo(self._resize_area.size())
        self.resize(size)
        self._reflow()

    @staticmethod
    def _section(name, index, item):
        return item.get('section') or ('均分' if name == '普通布局' and index == 0 else '')

    def _add_group(self, board, name, group, current):
        cards, sections = [], []
        if name == layouts.CUSTOM_GRID_GROUP:
            group = list(group)
            if self.layout_presets is not None:
                group.append(dict(id=DRAFT_CARD, name='继续绘制', hint='恢复上次绘制的草稿和房间。只调整当前墙请使用顶部的编辑按钮。'))
            for key, page in self._free_pages.items():
                direction = '竖屏' if layouts.is_portrait_layout(key) else '横屏'
                group.append(dict(id=key, name=f'{page.name} · {direction}',
                                  hint=f'{page.name} · {direction}\n{page.video_count} 个画面格，{len(page.sources)} 个弹幕格\n右键显示编辑和删除按钮'))
        for index, item in enumerate(group):
            section = self._section(name, index, item)
            if section:
                heading = QLabel(section, board)
                heading.setObjectName('SectionLabel')
                sections.append(heading)
            button = _LayoutCard(board)
            button.setObjectName('LayoutCard')
            button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            button.setIconSize(self._portrait_icon_size if item.get('portrait') else self._icon_size)
            button.setText(item['name'])
            button.setCheckable(item['id'] != DRAFT_CARD)
            button.setChecked(item['id'] == current)
            button.setProperty('layoutId', item['id'])
            button.setProperty('layoutSection', section)
            button.setToolTip(item.get('hint') or item['name'])
            if (item['id'] == current and layouts.capacity(current) > 1 and not layouts.snap_grid_size(current)
                    and not self._has_override(current)):
                button.setToolTip(button.toolTip() + '\n再次点击恢复默认比例')
            if self.layout_presets is not None and item['id'] != DRAFT_CARD:
                shortcut = self.layout_presets.overrides.get(item['id'], {}).get('shortcut')
                if shortcut and self.layout_presets.shortcuts().get(shortcut) == item['id']:
                    button.setToolTip(button.toolTip() + '\n快捷键：' + shortcut)
                button.setContextMenuPolicy(Qt.CustomContextMenu)
                button.customContextMenuRequested.connect(lambda point, card=button: self._layout_menu(card, point))
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _checked, lid=item['id']: self._choose(lid))
            cards.append(button)
        self._cards[name] = cards
        self._sections[name] = sections

    def _reflow(self):
        margins = self.layout().contentsMargins()
        width = max(1, min(self.scroll.viewport().width(),
                           self.width() - margins.left() - margins.right()
                           - self.style().pixelMetric(QStyle.PM_ScrollBarExtent)))
        spacing = self._grid.spacing()
        cards = self._cards[self._group]
        portrait = self._group == self._portrait_group
        min_width = 122
        if portrait:
            min_width = max(min_width, max(card.fontMetrics().horizontalAdvance(card.text()) + 16 for card in cards))
        columns = min(3 if portrait else self.COLUMNS, max(1, (width + spacing) // (min_width + spacing)))
        cell_width = max(1, (width - (columns - 1) * spacing) // columns)
        height = self._icon_size.height() + QFontMetrics(self.font()).height() + 14
        if portrait:
            cell_width = min(cell_width, max(152, min_width))
            height = max(self._portrait_icon_size.height() + cards[0].fontMetrics().height() + 30, cell_width + 12)
        for card in cards:
            card.setFixedSize(cell_width, height)
        arrangement = self._group, columns
        if arrangement == self._grid_arrangement:
            self._fit_board()
            return
        self._grid_arrangement = arrangement
        while self._grid.count():
            self._grid.takeAt(self._grid.count() - 1)
        headings = iter(self._sections[self._group])
        row = column = 0
        drawn = 0
        for card in cards:
            if card.property('layoutId') == DRAFT_CARD or card.property('layoutId') in self._free_pages:
                self._drawn_grid.addWidget(card, drawn // columns, drawn % columns)
                drawn += 1
                continue
            if card.property('layoutSection'):
                if column:
                    row, column = row + 1, 0
                self._grid.addWidget(next(headings), row, 0, 1, columns, Qt.AlignLeft)
                row += 1
            self._grid.addWidget(card, row, column)
            column += 1
            if column == columns:
                row, column = row + 1, 0

        self._fit_board()

    def _fit_board(self):
        board = self.scroll.widget()
        board.layout().invalidate()
        board.layout().activate()
        board.resize(self.scroll.viewport().width(), board.height())
        self._grid.activate()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._reflow()

    def mousePressEvent(self, event):
        point = event.position().toPoint()
        if (event.button() == Qt.LeftButton and self.rect().contains(point)
                and (edges := resize_edges(self, point))):
            self._resize_gesture = (edges, event.globalPosition().toPoint(), self.geometry())
            event.accept()
            return
        super().mousePressEvent(event)

    def _drag_resize(self, point):
        edges, pressed, original = self._resize_gesture
        self.setGeometry(resized_rect(original, edges, point - pressed, self._resize_area, self.minimumSize()))

    def mouseMoveEvent(self, event):
        if self._resize_gesture is not None and event.buttons() & Qt.LeftButton:
            self._drag_resize(event.globalPosition().toPoint())
            event.accept()
            return
        set_resize_cursor(self, resize_edges(self, event.position().toPoint()))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._resize_gesture is not None and event.button() == Qt.LeftButton:
            original = self._resize_gesture[2]
            self._drag_resize(event.globalPosition().toPoint())
            self._resize_gesture = None
            if self.size() != original.size():
                self.sizeChanged.emit(self.size())
            set_resize_cursor(self, resize_edges(self, event.position().toPoint()))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event):
        if self._resize_gesture is None:
            self.unsetCursor()
        super().leaveEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        QApplication.instance().installEventFilter(self)
        self.layout().activate()
        self._reflow()

    def hideEvent(self, event):
        self._hide_card_actions()
        QApplication.instance().removeEventFilter(self)
        self._drawing.clear()
        self._resize_gesture = None
        self._choosing_edit = False
        self._update_edit_button()
        self.unsetCursor()
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() == QEvent.Resize:
            self._reflow_timer.start(0)
        if event.type() in (QEvent.MouseButtonPress, QEvent.NonClientAreaMouseButtonPress):
            # A popup grab can deliver clicks outside its bounds to the picker itself.
            if (self._resize_gesture is None
                    and not self.frameGeometry().contains(event.globalPosition().toPoint())
                    and not self._owns_click_target(watched)):
                self.close()
                return True
        return super().eventFilter(watched, event)

    def _owns_click_target(self, watched):
        # Rename and error dialogs can extend past the picker.
        if isinstance(watched, QWindow):
            window = watched.transientParent()
            while window is not None:
                if window is self.windowHandle():
                    return True
                window = window.transientParent()
        elif isinstance(watched, QWidget):
            return watched is not self and self.isAncestorOf(watched)
        return False

    def _refresh_icons(self, *_args):
        for cards in self._cards.values():
            for card in cards:
                key = card.property('layoutId')
                if key == DRAFT_CARD:
                    from .free_layout_editor import thumbnail
                    draft = self.drawing_draft
                    direction = draft.direction if draft else '横屏'
                    page = draft.pages[direction] if draft else []
                    if draft and draft.collapsed:
                        page = draft.compact_pages.get(direction, page)
                    card.setIcon(thumbnail(page, direction == '竖屏', draft=True))
                    continue
                if key in self._free_pages:
                    from .free_layout_editor import thumbnail
                    host = self.layout_presets.host
                    page = self._free_pages[key]
                    portrait = layouts.is_portrait_layout(key)
                    area = host.wall._corner_area()
                    aspect = page.default_aspect(portrait)
                    if not area.isEmpty() and portrait == (host.sidebar.side == 'top'):
                        size = area.width(), area.height()
                        aspect = size[0] / size[1]
                        if host.sidebar.collapsed:
                            expanded = host.sidebar.presentation_control.collapse.wall_size_for(size, False)
                            page = page.for_collapsed(*size, portrait, expanded[0] / expanded[1])
                    card.setIcon(thumbnail(page.panes, portrait, (page.aspect or page.default_aspect(portrait))
                                           if page.fitted else aspect))
                    continue
                item = layouts.BY_ID[key]
                size = card.iconSize().toTuple()
                card.setIcon(QIcon(layouts.thumbnail(item['spec'], size=size, danmaku=item.get('danmaku'),
                                                     preset=True, aspect_grid=key == layouts.ASPECT_GRID)))

    def set_group(self, name: str) -> None:
        if name not in self._cards:
            return
        self._hide_card_actions()
        changed = getattr(self, '_group', None) != name
        self._group = name
        self._choosing_edit = False
        with QSignalBlocker(self.tabs):
            self.tabs.setValue(name)
        showing_presets = name == self._presets_key
        showing_custom = name == self.custom_layouts_key
        self.scroll.setVisible(not (showing_presets or showing_custom))
        if self.custom_layouts_page is not None:
            self.custom_layouts_page.setVisible(showing_custom)
            if showing_custom:
                self.custom_layouts_page.refresh()
        if self.presets_page is not None:
            self.presets_page.setVisible(showing_presets)
            if showing_presets:
                self.presets_page.refresh()
        for key, cards in self._cards.items():
            for card in cards:
                card.setVisible(key == name)
            for heading in self._sections[key]:
                heading.setVisible(key == name)
        self._reflow()
        self._update_edit_button()
        self.scroll.verticalScrollBar().setValue(0)
        if changed:
            self.groupChanged.emit()

    def _update_edit_button(self):
        if self.edit_button is None:
            return
        self.drawn_header.setVisible(self._group == layouts.CUSTOM_GRID_GROUP)
        self.edit_button.setText('选择要修改的布局' if self._choosing_edit else '修改布局')
        self.edit_button.setVisible(any(layouts.capacity(key) > 1 for key in self.card_ids()))

    def _request_edit(self):
        self._choosing_edit = not self._choosing_edit
        self._update_edit_button()

    def _open_free_layout(self, *, key=None, draft=False):
        from .free_layout_editor import FreeLayoutEditor
        host = self.layout_presets.host
        self.close()
        FreeLayoutEditor.open_on_wall(host, key, draft=draft)

    def _open_free_live_tools(self):
        from .free_layout_editor import FreeLayoutEditor
        self.close()
        editor = self.layout_presets.live_editor()
        if editor is not None:
            editor.cancel()
        else:
            FreeLayoutEditor.open_on_wall(self.layout_presets.host, live=True)

    def group(self) -> str:
        return self._group

    def offer_drawing(self, path, original_wall, placements, current_direction):
        # Only this directly returned picker may place the draft's live rooms.
        chosen = None
        self.set_group(layouts.CUSTOM_GRID_GROUP)
        for card in self._cards[self.group()]:
            key = card.property('layoutId')
            if key in self._free_pages and key.split(':')[1] == path.stem:
                page = self._free_pages[key]
                direction = '竖屏' if layouts.is_portrait_layout(key) else '横屏'
                if any(original_wall[1]) or placements[direction]:
                    self._drawing[key] = (original_wall, page, placements[direction].copy())
                if chosen is None or direction == current_direction:
                    chosen = card
        if chosen is not None:
            self.current_label.setText('已保存 · 点选卡片上墙')
            self._grid.activate()
            chosen.setFocus(Qt.OtherFocusReason)
            self.scroll.ensureWidgetVisible(chosen, 0, 4)

    def card_ids(self) -> list:
        return [card.property('layoutId') for card in self._cards[self.group()]]

    def _choose(self, layout_id: str) -> None:
        if layout_id == DRAFT_CARD:
            self._open_free_layout(draft=True)
            return
        if layout_id in self._free_pages:
            if self._choosing_edit:
                self._open_free_layout(key=layout_id)
            elif self.layout_presets.apply(layout_id, drawing=self._drawing.get(layout_id)):
                self.close()
            return
        if self._choosing_edit:
            if layouts.capacity(layout_id) > 1:
                self._edit_layout(layout_id)
            return
        self.chosen.emit(layout_id)
        self.close()

    def _has_override(self, layout_id):
        return self.layout_presets is not None and 'ratios' in self.layout_presets.overrides.get(layout_id, {})

    def _edit_layout(self, layout_id):
        self.close()
        self.layout_presets.edit(layout_id)

    def _hide_card_actions(self):
        if self._card_actions is not None:
            self._card_actions.hide()
            self._card_actions = None

    def _show_card_actions(self, card, key):
        self._hide_card_actions()
        if card.layout() is None:
            overlay = QVBoxLayout(card)
            overlay.setContentsMargins(3, 3, 3, 3)
            actions = QWidget(card)
            row = QHBoxLayout(actions)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(2)
            edit = NavigationButton('编辑自由布局', 'rename', actions)
            remove = NavigationButton('删除' + card.text(), 'close', actions)
            edit.clicked.connect(lambda: self._open_free_layout(key=key))
            remove.clicked.connect(lambda: self._delete_free(key))
            for button in (edit, remove):
                button.setFixedSize(24, 24)
                row.addWidget(button)
            overlay.addWidget(actions, 0, Qt.AlignTop | Qt.AlignRight)
        self._card_actions = card.layout().itemAt(0).widget()
        self._card_actions.show()

    def _layout_menu(self, card, point):
        from .layout_presets_ui import edit_shortcut
        base = card.property('layoutId')
        if base in self._free_pages:
            self._show_card_actions(card, base)
            return
        self._hide_card_actions()
        menu = QMenu(card)
        menu.aboutToHide.connect(menu.deleteLater)
        if layouts.capacity(base) > 1:
            menu.addAction('修改布局', lambda: self._edit_layout(base))
        menu.addAction('设置快捷键', lambda: edit_shortcut(self, self.layout_presets, base))
        menu.popup(card.mapToGlobal(point))

    def _delete_free(self, key):
        library = self.layout_presets.free
        try:
            library.delete(key)
        except (OSError, ValueError) as error:
            self.current_label.setText(f'删除布局失败 · {error}')
            return
        self._hide_card_actions()
        pair = library.read_pair(key)
        prefix = key.rsplit(':', 1)[0] + ':'
        group = layouts.CUSTOM_GRID_GROUP
        cards = self._cards[group]
        for card in cards[:]:
            lid = card.property('layoutId')
            if lid.startswith(prefix) and lid not in pair:
                self._drawing.pop(lid, None)
                self._free_pages.pop(lid)
                cards.remove(card)
                self._drawn_grid.removeWidget(card)
                card.hide()
                card.deleteLater()
        self._grid_arrangement = None
        self._reflow()
