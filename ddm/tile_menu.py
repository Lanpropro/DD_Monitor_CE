"""Built-in playback context menu choices, ordering and settings editor."""
from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from . import motion, theme
from .row_motion import glide_to, advance_row_animations
from .corner_geometry import continuous_path
from .settings_material_paint import draw_control_text, glass_control_tint

from .ui import ActionButton, HintLabel, ToggleSwitch


OPEN_ROOM_BROWSER = 'open_room_browser'
CAPTURE_ITEMS = (
    ('live_review', '直播回看'), ('recording', '开始／停止录制'),
    ('save_replay', '保存最近片段'), ('instant_replay', '开启／停止即时回放缓存'),
)

MENU_ITEMS = (
    ('volume', '音量'), ('quality', '画质'), ('live_catchup', '自动追帧'),
    ('codec', '当前窗口编解码设置'),
    ('stream_info', '直播流信息'), ('audio_channel', '声道'), ('mute', '静音／取消静音'),
    ('danmaku_settings', '弹幕观看设置'), ('danmaku_float', '打开弹幕浮窗'),
    ('reload', '刷新重连'), ('screenshot', '截取直播画面'),
    (OPEN_ROOM_BROWSER, '用默认浏览器打开直播间'), ('fullscreen', '全屏查看'),
    *CAPTURE_ITEMS, ('edit_free_layout', '继续编辑自由布局'),
    ('switch_danmaku', '切换为弹幕'), ('close', '关闭这一路'),
)


MENU_GROUPS = {'volume': 0, 'quality': 1, 'live_catchup': 1, 'codec': 1, 'stream_info': 1, 'audio_channel': 1,
               'mute': 2, 'danmaku_settings': 2, 'danmaku_float': 2, 'reload': 2, 'screenshot': 2,
               OPEN_ROOM_BROWSER: 2, 'fullscreen': 2,
               **dict.fromkeys(dict(CAPTURE_ITEMS), 3),
               'edit_free_layout': 4, 'switch_danmaku': 4, 'close': 4}


def action_choices(saved, keys):
    rows = {}
    for row in saved if isinstance(saved, list) else ():
        if isinstance(row, dict) and isinstance(row.get('id'), str):
            item = {'id': row['id'], 'enabled': bool(row.get('enabled', True))}
            rows.setdefault(row['id'], item)
    for key in keys:
        rows.setdefault(key, {'id': key, 'enabled': True})
    return list(rows.values())


def menu_choices(value, plugin_keys=(), *, default_off=()):
    choices = []
    known = dict(MENU_ITEMS).keys() | set(plugin_keys)
    seen = set()

    def add(key, enabled, actions=None):
        if key in known and key not in seen:
            seen.add(key)
            row = {'id': key, 'enabled': bool(enabled)}
            if key in plugin_keys:
                row['actions'] = action_choices(actions, plugin_keys[key])
            choices.append(row)

    for entry in value if isinstance(value, list) else ():
        if not isinstance(entry, dict) or not isinstance(entry.get('id'), str):
            continue
        key = entry['id']
        if key == 'plugins':
            # Expand the old shared slot in place without hiding host controls.
            for item, _ in CAPTURE_ITEMS:
                add(item, True)
            for item in plugin_keys:
                if item not in default_off:
                    add(item, entry.get('enabled', True))
        else:
            add(key, entry.get('enabled', key != OPEN_ROOM_BROWSER), entry.get('actions'))
    for key, _ in MENU_ITEMS:
        add(key, key != OPEN_ROOM_BROWSER)
        if key == 'instant_replay':
            for item in plugin_keys:
                add(item, item not in default_off)
    return choices


def arrange_menu(menu, choices):
    actions = [action for action in menu.actions() if not action.isSeparator()]
    for action in menu.actions():
        menu.removeAction(action)
    plugins = {}
    for action in actions:
        if action.property('pluginActionId'):
            plugins.setdefault(action.data(), {})[action.property('pluginActionId')] = action
    defaults = {a.data() for a in actions if a.property('defaultOff')}
    rows = menu_choices(choices, plugins, default_off=defaults)
    # Older callers can still supply untagged (label, callback) pairs.
    if any(a.data() == 'plugins' for a in actions) and any(row['enabled'] for row in rows):
        rows.append({'id': 'plugins', 'enabled': all(row.get('enabled', True) for row in choices or ()
                                                    if isinstance(row, dict) and row.get('id') == 'plugins')})
    previous = None
    for entry in rows:
        if not entry['enabled']:
            continue
        key = entry['id']
        group = MENU_GROUPS.get(key, key)
        if key in plugins:
            items = [plugins[key][item['id']] for item in entry['actions']
                     if item['enabled'] and item['id'] in plugins[key]]
        else:
            items = [action for action in actions if action.data() == key]
        for action in items:
            if previous is not None and previous != group:
                menu.addSeparator()
            menu.addAction(action)
            previous = group


class MenuOrderList(QWidget):
    """Editable rows with reversible drag feedback; values change only on release."""
    orderChanged = Signal(str, str)
    selectedChanged = Signal(str)
    enabledChanged = Signal(str, bool)

    _details = {}

    def __init__(self, parent=None, *, items=MENU_ITEMS, row_detail=None):
        super().__init__(parent)
        self._details = row_detail or {}
        if isinstance(row_detail, tuple):
            self._details = dict([row_detail])
        for detail in self._details.values():
            detail.setParent(self)
            detail.hide()
        self.choices = []
        self.selected = ''
        self._labels = dict(items)
        self.checks = {}
        self.setMinimumWidth(200)
        self.setAccessibleName('右键菜单功能；拖动调整顺序，开关控制显示')
        self._init_drag()
        for key, label in items:
            check = ToggleSwitch(label, self)
            check.setToolTip('显示' + label)
            check.toggled.connect(lambda enabled, name=key: self.enabledChanged.emit(name, enabled))
            self.checks[key] = check

    def _init_drag(self):
        self._pressed = self._before = None
        self._dragging = False
        self._drag_order = None
        self._ghost = None
        self._positions = {}
        self._animations = {}
        self._animation_started = {}
        self._animation_clock = QTimer(self)
        self._animation_clock.setInterval(16)
        self._animation_clock.setTimerType(Qt.PreciseTimer)
        self._animation_clock.timeout.connect(self._advance_row_animations)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    def _rects_for(self, keys):
        row_height = max(36, self.fontMetrics().height() + 16)
        rows, y = [], 0
        for key in keys:
            height = row_height
            if self._has_detail(key):
                detail = self._details[key]
                height += detail.height() if isinstance(detail, MenuOrderList) else row_height
            rows.append((key, QRectF(0, y, self.width(), height)))
            y += height
        return rows

    def _has_detail(self, key):
        return isinstance(self._details.get(key), MenuOrderList) or (
            key in self._details and self.checks[key].isChecked())

    def _primary_rect(self, key, rect):
        if self._has_detail(key):
            rect = QRectF(rect)
            rect.setHeight(max(36, self.fontMetrics().height() + 16))
        return rect

    def rows(self):
        return self._rects_for([entry['id'] for entry in self.choices])

    def _display_rows(self):
        return [(key, QRectF(self._positions[key].pos(), rect.size())) for key, rect in self.rows()]

    def _sync_positions(self):
        for key, rect in self.rows():
            if key not in self._positions:
                self._positions[key] = QWidget(self)
                self._positions[key].hide()
            glide_to(self, self._positions[key], round(rect.x()), round(rect.y()), False)
        self._position_switches()
        self.update()

    def set_choices(self, choices):
        self._cancel_drag()
        self.choices = choices
        for key in self.checks.keys() - {row['id'] for row in choices}:
            self.checks[key].hide()
            if key in self._details:
                self._details[key].hide()
        for entry in self.choices:
            check = self.checks[entry['id']]
            check.blockSignals(True)
            check.setChecked(entry['enabled'])
            check.blockSignals(False)
        rows = self.rows()
        self.setFixedHeight(round(rows[-1][1].bottom()) if rows else 0)
        self._sync_positions()

    def _position_switches(self):
        for key, rect in self._display_rows():
            primary = self._primary_rect(key, rect)
            visible = not (self._dragging and key == self._pressed)
            if key in self.checks:
                check = self.checks[key]
                check.move(self.width() - check.width() - 8,
                           round(primary.center().y() - check.height() / 2))
                check.setVisible(visible and not isinstance(self._details.get(key), MenuOrderList))
            if key in self._details:
                detail = self._details[key]
                indent = 22 if isinstance(detail, MenuOrderList) else 0
                bounds = rect.toRect().adjusted(indent, primary.toRect().height(), 0, 0)
                detail.setGeometry(bounds)
                detail.setVisible(visible and not bounds.isEmpty())

    def _advance_row_animations(self, *, finish=False):
        advance_row_animations(self, finish=finish or not motion.enabled())
        self._position_switches()
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._dragging:
            self._cancel_drag()
        self._sync_positions()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.FontChange and self.choices:
            self.set_choices(self.choices)

    def _hit(self, position):
        return next((key for key, rect in self.rows() if self._primary_rect(key, rect).contains(position)), None)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            if any(check.isVisible() and check.geometry().contains(event.position().toPoint())
                   for check in self.checks.values()):
                return
            self.setFocus()
            self._pressed = self._hit(event.position())
            self._start = event.position()
            self._before = None
            if self._pressed:
                self.selected = self._pressed
                self.selectedChanged.emit(self._pressed)
                self.update()

    def _start_drag(self, position):
        rect = dict(self.rows())[self._pressed].toRect()
        snapshot = self.window().grab(QRect(self.mapTo(self.window(), rect.topLeft()), rect.size()))
        pixmap, hotspot = motion.lifted_drag(snapshot, self._start.toPoint() - rect.topLeft())
        self._ghost = QLabel(self.window())
        self._ghost.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._ghost.setPixmap(pixmap)
        self._ghost.resize(round(pixmap.width() / pixmap.devicePixelRatio()),
                           round(pixmap.height() / pixmap.devicePixelRatio()))
        self._ghost_hotspot = hotspot
        self._dragging = True
        self.grabMouse()
        self.setCursor(Qt.ClosedHandCursor)
        self._position_switches()
        self._ghost.show()
        self._ghost.raise_()
        self._move_ghost(position)

    def _move_ghost(self, position):
        self._ghost.move(self.mapTo(self.window(), position.toPoint()) - self._ghost_hotspot)

    def _drop_order(self, y):
        remaining = [(key, rect) for key, rect in self.rows() if key != self._pressed]
        before = next((key for key, rect in remaining if y < rect.center().y()), '')
        keys = [key for key, _rect in remaining]
        keys.insert(keys.index(before) if before else len(keys), self._pressed)
        return before, keys

    def mouseMoveEvent(self, event):
        if self._pressed and (self._dragging or (event.position() - self._start).manhattanLength() >= 4):
            if not self._dragging:
                self._start_drag(event.position())
            self._drag_to(event.position())
        else:
            key = self._hit(event.position())
            self.setCursor(Qt.OpenHandCursor if key else Qt.ArrowCursor)
            self.setToolTip(self._labels.get(key, ''))

    def _drag_to(self, position):
        self._move_ghost(position)
        before, keys = self._drop_order(position.y())
        if before != self._before:
            self._before = before
            self._drag_order = keys
            for key, rect in self._rects_for(keys):
                if key != self._pressed:
                    glide_to(self, self._positions[key], round(rect.x()), round(rect.y()), motion.enabled())
            self._position_switches()
        self.update()

    def _cancel_drag(self):
        self._pressed = self._before = None
        self._dragging = False
        self._drag_order = None
        if self._ghost is not None:
            self._ghost.hide()
            self._ghost.deleteLater()
            self._ghost = None
        if QWidget.mouseGrabber() is self:
            self.releaseMouse()
        for animation in self._animations.values():
            animation.stop()
            animation.deleteLater()
        self._animations.clear()
        self._animation_started.clear()
        self._animation_clock.stop()
        self.setCursor(Qt.ArrowCursor)
        self._sync_positions()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            key, before, order = self._pressed, self._before, self._drag_order
            original = [name for name, _rect in self.rows()]
            self._cancel_drag()
            if key and before is not None and order != original and self.rect().contains(event.position().toPoint()):
                self.orderChanged.emit(key, before)

    def event(self, event):
        if event.type() == QEvent.UngrabMouse and getattr(self, '_pressed', None):
            self._cancel_drag()
        return super().event(event)

    def hideEvent(self, event):
        self._cancel_drag()
        super().hideEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self._pressed:
            self._cancel_drag()
            event.accept()
        elif not self._dragging and event.key() in (Qt.Key_Up, Qt.Key_Down):
            keys = [key for key, _rect in self.rows()]
            if keys:
                index = keys.index(self.selected) if self.selected in keys else 0
                index = max(0, min(len(keys) - 1, index + (-1 if event.key() == Qt.Key_Up else 1)))
                self.selectedChanged.emit(keys[index])
            event.accept()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        tint = glass_control_tint(self)
        for key, rect in self._display_rows():
            if self._dragging and key == self._pressed:
                continue
            plugin = key.startswith('plugin:')
            if plugin:
                painter.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 1))
                painter.setBrush(tint or theme.qcolor(theme.CONTENT))
                painter.drawPath(continuous_path(rect.adjusted(.5, 2, -.5, -2), theme.RADIUS_MD))
                painter.setPen(QPen(theme.qcolor(theme.ACCENT), 2))
                painter.drawLine(QPointF(21, rect.top()+10), QPointF(21, rect.top()+25))
            rect = self._primary_rect(key, rect)
            if key == self.selected:
                painter.setPen(Qt.NoPen)
                painter.setBrush(theme.qcolor(theme.ACCENT_SOFT))
                painter.drawPath(continuous_path(rect.adjusted(0, 2, 0, -2), theme.RADIUS_SM))
            painter.setPen(QPen(theme.qcolor(theme.TEXT3), 1))
            for offset in (-2, 2):
                painter.drawLine(QPointF(8, rect.center().y() + offset),
                                 QPointF(15, rect.center().y() + offset))
            painter.setPen(theme.qcolor(theme.TEXT1 if plugin or self.checks[key].isChecked() else theme.TEXT3))
            font = self.font()
            font.setBold(plugin)
            painter.setFont(font)
            right = 12 if isinstance(self._details.get(key), MenuOrderList) else self.checks[key].width() + 20
            text_rect = rect.adjusted(30 if plugin else 24, 0, -right, 0)
            text = painter.fontMetrics().elidedText(self._labels[key], Qt.ElideRight, int(text_rect.width()))
            draw_control_text(painter, text_rect, Qt.AlignLeft | Qt.AlignVCenter, text, tint)


class MenuPreview(MenuOrderList):
    def __init__(self, parent=None, *, scroll=None):
        QWidget.__init__(self, parent)
        self.choices = []
        self.selected = ''
        self.checks = {}
        self._labels = getattr(parent, '_labels', dict(MENU_ITEMS))
        self.owners = {}
        self._scroll = scroll
        self._edge_timer = QTimer(self)
        self._edge_timer.setInterval(16)
        self._edge_timer.timeout.connect(self._scroll_edge)
        self._init_drag()
        self.setFixedWidth(280)
        self.setAccessibleName('画面右键菜单缩略图；拖动功能行调整顺序')

    def _rects_for(self, keys):
        rows = []
        y = 12
        previous = None
        for key in keys:
            group = self.owners.get(key, MENU_GROUPS.get(key, key))
            if previous is not None and previous != group:
                y += 7
            height = max(27, self.fontMetrics().height() + 10)
            if key == 'volume':
                height += 18
            rows.append((key, QRectF(8, y, self.width()-16, height)))
            y += height
            previous = group
        return rows

    def rows(self):
        return self._rects_for([entry['id'] for entry in self.choices if entry['enabled']])

    def _drag_to(self, position):
        super()._drag_to(position)
        if self._scroll is not None and self._scroll.isAncestorOf(self):
            self._pointer = self.mapToGlobal(position.toPoint())
            if not self._edge_timer.isActive():
                self._edge_timer.start()

    def _cancel_drag(self):
        self._edge_timer.stop()
        super()._cancel_drag()

    def _scroll_edge(self):
        viewport = self._scroll.viewport()
        y = viewport.mapFromGlobal(self._pointer).y()
        top = self.mapTo(viewport, self.rect().topLeft()).y()
        overflow = top + self.height() - viewport.height()
        step = 0
        if y < 32 and top < 0:
            step = max(-10, top)
        elif y >= viewport.height() - 32 and overflow > 0:
            step = min(10, overflow)
        if not step:
            self._edge_timer.stop()
            return
        bar = self._scroll.verticalScrollBar()
        bar.setValue(bar.value() + step)
        super()._drag_to(QPointF(self.mapFromGlobal(self._pointer)))

    def _drop_order(self, y):
        if not self.owners:
            return super()._drop_order(y)
        # Across plugin boundaries, snap to whole blocks. Inside a plugin, sort its actions.
        blocks = {}
        bounds = {}
        for token, rect in self.rows():
            key = self.owners.get(token, token)
            blocks.setdefault(key, []).append(token)
            bounds[key] = bounds[key].united(rect) if key in bounds else rect
        owner = self.owners.get(self._pressed, self._pressed)
        block = blocks[owner]
        if len(block) > 1 and bounds[owner].top() <= y <= bounds[owner].bottom():
            before, keys = super()._drop_order(y)
            return (before if before in block else owner), keys
        groups = [k for k in blocks if k != owner]
        before = next((k for k in groups if y < bounds[k].center().y()), '')
        groups.insert(groups.index(before) if before else len(groups), owner)
        return before, [token for k in groups for token in blocks[k]]

    def set_choices(self, choices):
        self._cancel_drag()
        self.choices = choices
        width = max(260, min(300, self.fontMetrics().horizontalAdvance('当前窗口编解码设置') + 70))
        self.setFixedWidth(width)
        rows = self.rows()
        bottom = int(rows[-1][1].bottom()) if rows else 8
        self.setFixedHeight(max(120, bottom + 12))
        self._sync_positions()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 1))
        tint = glass_control_tint(self)
        painter.setBrush(tint or theme.qcolor(theme.ELEVATED))
        painter.drawPath(continuous_path(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), theme.RADIUS_MD))
        rows = self._display_rows()
        if not rows:
            painter.setPen(theme.qcolor(theme.TEXT3))
            painter.drawText(self.rect(), Qt.AlignCenter, '此处暂无显示项')
        previous = None
        for key, rect in rows:
            if self._dragging and key == self._pressed:
                continue
            group = self.owners.get(key, MENU_GROUPS.get(key, key))
            if previous is not None and group != previous:
                painter.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 1))
                painter.drawLine(QPointF(14, rect.top()-4), QPointF(self.width()-14, rect.top()-4))
            if key == self.selected:
                painter.setPen(Qt.NoPen)
                painter.setBrush(theme.qcolor(theme.ACCENT_SOFT))
                painter.drawPath(continuous_path(rect, theme.RADIUS_SM))
            painter.setPen(theme.qcolor(theme.TEXT1))
            label = '音量 40' if key == 'volume' else self._labels[key]
            text_rect = rect.adjusted(10, 0, -24, 0)
            if key == 'volume':
                text_rect.setHeight(rect.height() - 18)
            text = painter.fontMetrics().elidedText(label, Qt.ElideRight, int(text_rect.width()))
            draw_control_text(painter, text_rect, Qt.AlignLeft | Qt.AlignVCenter, text, tint)
            if key == 'volume':
                y = rect.bottom()-8
                painter.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 3))
                painter.drawLine(QPointF(29, y), QPointF(self.width()-25, y))
                painter.setPen(QPen(theme.qcolor(theme.ACCENT), 3))
                painter.drawLine(QPointF(29, y), QPointF(self.width()*.45, y))
            elif key in ('quality', 'audio_channel'):
                x, y = rect.right() - 10, rect.center().y()
                painter.setPen(QPen(theme.qcolor(theme.TEXT2), 1.5))
                painter.drawLine(QPointF(x - 3, y - 4), QPointF(x + 1, y))
                painter.drawLine(QPointF(x + 1, y), QPointF(x - 3, y + 4))
            previous = group


def _reorder(all_rows, slots, key, before):
    # Keep slots outside the current partition and filter in place.
    if key not in slots:
        return
    ordered = [row for row in all_rows if row['id'] in slots]
    entry = next(entry for entry in ordered if entry['id'] == key)
    ordered.remove(entry)
    index = next((i for i, other in enumerate(ordered) if other['id'] == before), len(ordered))
    ordered.insert(index, entry)
    moved = iter(ordered)
    all_rows[:] = [next(moved) if row['id'] in slots else row for row in all_rows]
    return True


class _OrderEditor(QWidget):
    preview = None
    changed = Signal()
    layoutChanged = Signal()

    def select_item(self, key):
        self.items.selected = key
        self.items.update()
        if self.preview is not None:
            self.preview.selected = key
            self.preview.update()

    def set_enabled(self, key, enabled):
        for entry in self._choices:
            if entry['id'] == key:
                entry['enabled'] = enabled
        self._refresh_rows()
        self.changed.emit()

    def move_before(self, key, before):
        source = self.preview if self.preview is not None and self.sender() is self.preview else self.items
        slots = {row['id'] for row in source.choices}
        if not _reorder(self._choices, slots, key, before):
            return
        self._refresh_rows()
        self.select_item(key)
        self.changed.emit()

    def move_item(self, delta):
        keys = [entry['id'] for entry in self.items.choices]
        if self.items.selected not in keys:
            return
        index = keys.index(self.items.selected)
        target = index + delta
        if 0 <= target < len(keys):
            self.move_before(keys[index], keys[target] if delta < 0 else (
                keys[target + 1] if target + 1 < len(keys) else ''))

    def values(self):
        return [dict(entry) for entry in self._choices]


class TileMenuEditor(_OrderEditor):
    list_type = MenuOrderList
    hint_text = '拖动排序，关掉开关可隐藏菜单项。'

    def __init__(self, choices=None, parent=None, *, items=MENU_ITEMS,
                 normalize=menu_choices, preview_factory=MenuPreview, row_detail=None):
        super().__init__(parent)
        self._normalize = normalize
        self._labels = dict(items)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        hint = QLabel(self.hint_text)
        hint.setObjectName('SettingsHint')
        hint.setWordWrap(True)
        box.addWidget(hint)
        box.setAlignment(Qt.AlignTop)
        self.items = self.list_type(self, items=items, row_detail=row_detail)
        self.items.orderChanged.connect(self.move_before)
        self.items.selectedChanged.connect(self.select_item)
        self.items.enabledChanged.connect(self.set_enabled)
        self.checks = self.items.checks
        self.preview = preview_factory(self)
        if hasattr(self.preview, 'orderChanged'):
            self.preview.orderChanged.connect(self.move_before)
        self.preview.selectedChanged.connect(self.select_item)
        self.columns = QBoxLayout(QBoxLayout.TopToBottom)
        self.columns.setSpacing(16)
        self.columns.addWidget(self.preview, 0, Qt.AlignLeft | Qt.AlignTop)
        self.columns.addWidget(self.items, 1, Qt.AlignTop)
        box.addLayout(self.columns)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row = QHBoxLayout()
        for label, direction in (('上移', -1), ('下移', 1)):
            button = ActionButton(label)
            button.clicked.connect(lambda _checked=False, delta=direction: self.move_item(delta))
            row.addWidget(button)
        reset = ActionButton('恢复默认菜单')
        reset.clicked.connect(lambda: self.set_choices(None))
        row.addWidget(reset)
        row.addStretch(1)
        box.addLayout(row)
        self.set_choices(choices)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        widest = max(self.items.fontMetrics().horizontalAdvance(label) for label in self._labels.values())
        needed = self.preview.width() + max(240, widest + 90) + 16
        direction = QBoxLayout.LeftToRight if self.width() >= needed else QBoxLayout.TopToBottom
        if direction != self.columns.direction():
            self.columns.setDirection(direction)
            self.layout().invalidate()
            self.updateGeometry()
            self.layoutChanged.emit()

    def set_choices(self, choices):
        self._choices = self._normalize(choices)
        self._refresh_rows()
        self.select_item(self.items.choices[0]['id'] if self.items.choices else '')
        self.changed.emit()

    def _refresh_rows(self):
        self.items.set_choices(self._choices)
        self.preview.set_choices(self._choices)


class PlaybackMenuEditor(QWidget):
    """The preview and category switches edit one ordered list of choices."""
    changed = Signal()
    layoutChanged = Signal()

    def __init__(self, choices, plugins, *, scroll=None):
        from .menu_categories import MenuCategories, heading

        super().__init__()
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._plugins = {key: info['actions'] for key, info in plugins.items()}
        self._defaults = {key for key, info in plugins.items() if info.get('default_off')}
        self._labels = dict(MENU_ITEMS)
        names = [info['name'] for info in plugins.values()]
        self._actions = {}
        for key, info in plugins.items():
            name = info['name']
            self._labels[key] = name if names.count(name) == 1 else f'{name} ({key[7:]})'
            for item, label in info['actions'].items():
                token = f'{key}/{item}'
                self._actions[token] = (key, item)
                self._labels[token] = label

        self.preview = MenuPreview(self, scroll=scroll)
        self.preview.owners = {token: key for token, (key, _) in self._actions.items()}
        self.preview.orderChanged.connect(self.move_before)
        self.preview.selectedChanged.connect(self._select)
        self.categories = MenuCategories(self._labels, self._plugins)
        self.categories.toggled.connect(self._toggle)
        self.categories.resized.connect(self.layoutChanged)
        self.columns = QBoxLayout(QBoxLayout.TopToBottom)
        self.columns.setContentsMargins(0, 0, 0, 0)
        self.columns.setSpacing(20)
        left = QVBoxLayout()
        left.setSpacing(8)
        left.setAlignment(Qt.AlignTop)
        left.addWidget(heading('实时预览'))
        left.addWidget(self.preview, 0, Qt.AlignLeft)
        actions = QHBoxLayout()
        self.up = ActionButton('上移')
        self.down = ActionButton('下移')
        self.reset = ActionButton('恢复默认菜单')
        self.up.clicked.connect(lambda: self.move_item(-1))
        self.down.clicked.connect(lambda: self.move_item(1))
        self.reset.clicked.connect(self._reset_menu)
        for button in (self.up, self.down, self.reset):
            actions.addWidget(button)
        actions.addStretch(1)
        left.addLayout(actions)
        self.columns.addLayout(left)
        self.columns.addWidget(self.categories, 1, Qt.AlignTop)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(HintLabel('拖动预览中的菜单项调整顺序。插件内可单独排序，拖出分组可整组移动。'))
        layout.addLayout(self.columns)
        self.set_choices(choices)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        left_width = self.columns.itemAt(0).minimumSize().width()
        wide = self.width() >= left_width + max(270, self.fontMetrics().height()*15) + 20
        direction = QBoxLayout.LeftToRight if wide else QBoxLayout.TopToBottom
        if self.columns.direction() != direction:
            self.columns.setDirection(direction)
            self.layoutChanged.emit()

    def _select(self, key):
        self.preview.selected = key
        self.preview.update()
        keys = [item['id'] for item in self.preview.choices]
        self.up.setEnabled(bool(key) and key != keys[0])
        self.down.setEnabled(bool(key) and key != keys[-1])

    def move_item(self, delta):
        key = self.preview.selected
        keys = [item['id'] for item in self.preview.choices]
        if key not in keys:
            return
        target = keys.index(key) + delta
        if not 0 <= target < len(keys):
            return
        neighbor = keys[target]
        owners = self.preview.owners
        owner = owners.get(key, key)
        adjacent = owners.get(neighbor, neighbor)
        if owner == adjacent:
            # Keep the last position in this plugin distinct from the next block.
            after = keys[target + 1] if target + 1 < len(keys) else ''
            before = neighbor if delta < 0 else (after if owners.get(after) == owner else owner)
        else:
            blocks = list(dict.fromkeys(owners.get(k, k) for k in keys))
            end = blocks.index(adjacent) + 1
            before = adjacent if delta < 0 else (blocks[end] if end < len(blocks) else '')
        self.move_before(key, before)

    def _reset_menu(self):
        self._choices = menu_choices(None, self._plugins, default_off=self._defaults)
        self._refresh_rows()
        self.changed.emit()

    def _toggle(self, group, item, enabled):
        plugin = group in self._plugins
        key = group if plugin else item
        parent = next(row for row in self._choices if row['id'] == key)
        if plugin and self._plugins[key]:
            if not parent['enabled']:
                # Enabling one action must not re-enable its siblings.
                for sibling in parent['actions']:
                    sibling['enabled'] = False
                parent['enabled'] = True
            next(row for row in parent['actions'] if row['id'] == item)['enabled'] = enabled
        else:
            parent['enabled'] = enabled
        self._refresh_rows()
        self.changed.emit()

    def move_before(self, key, before):
        owners = self.preview.owners
        owner = owners.get(key, key)
        if key in owners and owners.get(before, before) == owner:
            # A drop at the end of the current plugin uses the owner as its boundary.
            rows = next(row['actions'] for row in self._choices if row['id'] == owner)
            visible = {self._actions[token][1] for token, _ in self.preview.rows() if owners.get(token) == owner}
            target = '' if before == owner else self._actions[before][1]
            moved = _reorder(rows, visible, self._actions[key][1], target)
        else:
            visible = {owners.get(token, token) for token, _ in self.preview.rows()}
            moved = _reorder(self._choices, visible, owner, owners.get(before, before))
        if moved:
            self._refresh_rows()
            self._select(key)
            self.changed.emit()

    def _refresh_rows(self):
        visible = []
        for row in self._choices:
            if not row['enabled']:
                continue
            key = row['id']
            if self._plugins.get(key):
                visible.extend({'id': f"{key}/{a['id']}", 'enabled': True} for a in row['actions']
                               if a['enabled'] and a['id'] in self._plugins[key])
            else:
                visible.append(row)
        self.preview.set_choices(visible)
        selected = self.preview.selected
        if selected not in {row['id'] for row in visible}:
            selected = visible[0]['id'] if visible else ''
        self._select(selected)
        self.categories.sync(self._choices)
        self.layoutChanged.emit()

    def set_choices(self, choices):
        self._choices = menu_choices(choices, self._plugins, default_off=self._defaults)
        # Keep temporarily absent providers in their saved positions.
        self._unloaded = [(i, row) for i, row in enumerate(choices if isinstance(choices, list) else ())
                          if isinstance(row, dict) and str(row.get('id')).startswith('plugin:')
                          and row['id'] not in self._plugins]
        for group in self.categories.groups.values():
            group.header.setChecked(False)
        self.categories.disclosure.setChecked(False)
        self._refresh_rows()
        self.changed.emit()

    def values(self):
        from copy import deepcopy
        rows = deepcopy(self._choices)
        for index, entry in self._unloaded:
            rows.insert(index, deepcopy(entry))
        return rows
