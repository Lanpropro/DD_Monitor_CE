"""Built-in text edit menu layout, shared by Qt popups and the settings preview."""
from functools import lru_cache
import re

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QFont, QIcon, QPainter, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QHBoxLayout, QLineEdit,
                               QPlainTextEdit, QTextEdit, QWidget, QWidgetAction)

from . import theme
from .corner_geometry import continuous_path
from .settings_material_paint import draw_control_text, glass_control_tint


INPUT_ITEMS = (
    ('edit-undo', '撤销'), ('edit-redo', '重做'), ('edit-cut', '剪切'),
    ('edit-copy', '复制'), ('edit-paste', '粘贴'), ('edit-delete', '删除'), ('select-all', '全选'),
)
MAX_PINNED = 3
_LABELS = dict(INPUT_ITEMS)
_DEFAULT_PINS = ('edit-cut', 'edit-copy', 'edit-paste')
_SHORTCUTS = dict(zip(_LABELS, ('Ctrl+Z', 'Ctrl+Y', 'Ctrl+X', 'Ctrl+C', 'Ctrl+V', '', 'Ctrl+A')))


def input_menu_choices(value):
    rows = []
    seen = set()
    pins = 0
    for entry in (value if isinstance(value, list) else []) + [{'id': key} for key in _LABELS]:
        key = entry.get('id') if isinstance(entry, dict) else None
        if not isinstance(key, str) or key not in _LABELS or key in seen:
            continue
        seen.add(key)
        enabled = entry.get('enabled') is not False
        pinned = enabled and pins < MAX_PINNED and entry.get('pinned', key in _DEFAULT_PINS) is True
        pins += pinned
        rows.append({'id': key, 'enabled': enabled, 'pinned': pinned})
    if not any(row['enabled'] for row in rows):
        next(row for row in rows if row['id'] == 'edit-copy')['enabled'] = True
    return rows


def _group(key):
    return key in ('edit-undo', 'edit-redo')


def _parts(choices, available):
    rows = [row for row in choices if row['enabled'] and row['id'] in available]
    return ([row['id'] for row in rows if row['pinned']],
            [row['id'] for row in rows if not row['pinned']])


@lru_cache(maxsize=1)
def _symbols():
    from .sidebar_navigation import PATHS, _clear_path
    return {
        'edit-undo': PATHS['undo'],
        'edit-redo': '<g transform="translate(24 0) scale(-1 1)">' + PATHS['undo'] + '</g>',
        'edit-cut': '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/>'
                    '<path d="M8 8l12 12M8 16 20 4"/>',
        'edit-copy': PATHS['copy'],
        'edit-paste': '<rect x="8" y="2" width="8" height="5" rx="1.5"/>'
                      '<path d="M8 4H6a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2h-2M8 12h8M8 16h6"/>',
        'edit-delete': _clear_path(0),
        'select-all': '<path d="M3 8V5a2 2 0 0 1 2-2h3m8 0h3a2 2 0 0 1 2 2v3M3 16v3a2 2 0 0 0 2 2h3'
                      'm8 0h3a2 2 0 0 0 2-2v-3M3 12h.1M12 3h.1M21 12h.1M12 21h.1"/>'
                      '<rect x="8" y="8" width="8" height="8" rx="1.5"/>',
    }


def _dimensions():
    size = theme.FONT_CONTROL
    return max(208, size*16), max(74, size*5+9)


def _paint_pin(p, rect, key, shortcut, hot, enabled, *, glass=False):
    p.save()
    ink = theme.qcolor(theme.ACCENT if hot and not glass else theme.TEXT1 if enabled else theme.TEXT4)
    if hot:
        p.fillPath(continuous_path(rect, theme.RADIUS_MD), theme.qcolor(theme.ACCENT_SOFT))
    x, y = rect.center().x(), rect.top()
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="{ink.name()}" stroke-opacity="{ink.alphaF()}" stroke-width="1.8" '
           f'stroke-linejoin="round" stroke-linecap="round">{_symbols()[key]}</svg>')
    size = theme.FONT_CONTROL
    icon = size + 7
    top = y+8 if shortcut else y+14
    QSvgRenderer(svg.encode()).render(p, QRectF(x-icon/2, top, icon, icon))
    font = QFont(theme.FONT_FAMILY)
    font.setPixelSize(size+1)
    p.setFont(font)
    p.setPen(ink)
    draw_control_text(p, QRectF(rect.left(), top+icon, rect.width(), size+10), Qt.AlignCenter, _LABELS[key], glass)
    if shortcut:
        font.setPixelSize(max(10, size-2))
        p.setFont(font)
        if enabled and not hot and not glass:
            p.setPen(theme.qcolor(theme.TEXT3))
        draw_control_text(p, QRectF(rect.left(), top+icon+size+8, rect.width(), size+6), Qt.AlignCenter, shortcut, glass)
    p.restore()


class InputMenuPreview(QWidget):
    selectedChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAccessibleName('输入框右键菜单预览')
        self.selected = ''
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.set_choices(input_menu_choices(None))

    def set_choices(self, choices):
        self.pins, rest = _parts(choices, _LABELS)
        width, height = _dimensions()
        self.cells = {}
        self.lines = []
        for i, key in enumerate(self.pins):
            span = (width+2) / len(self.pins)
            self.cells[key] = QRectF(7+i*span, 7, span-2, height)
        y = 7 + (height if self.pins else 0)
        previous = None
        for key in rest:
            if self.cells and previous != _group(key):
                self.lines.append(y+5)
                y += 11
            previous = _group(key)
            row = max(32, theme.FONT_CONTROL+19)
            self.cells[key] = QRectF(7, y, width, row)
            y += row
        self.setFixedSize(width+14, y+7)
        self.update()

    def set_selected(self, key):
        self.selected = key
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            for key, rect in self.cells.items():
                if rect.contains(event.position()):
                    self.selectedChanged.emit(key)
                    break

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 1))
            tint = glass_control_tint(self)
            p.setBrush(tint or theme.qcolor(theme.ELEVATED))
            p.drawPath(continuous_path(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), theme.RADIUS_MD))
            for y in self.lines:
                p.fillRect(QRectF(15, y, self.width()-30, 1), theme.qcolor(theme.BORDER))
            for key, rect in self.cells.items():
                hot = self.selected == key
                if key in self.pins:
                    _paint_pin(p, rect, key, _SHORTCUTS[key], hot, True, glass=bool(tint))
                    continue
                if hot:
                    p.fillPath(continuous_path(rect, theme.RADIUS_MD), theme.qcolor(theme.ACCENT_SOFT))
                area = rect.adjusted(12, 0, -14, 0)
                p.setPen(theme.qcolor(theme.TEXT1 if tint else theme.ACCENT if hot else theme.TEXT2))
                draw_control_text(p, area, Qt.AlignVCenter | Qt.AlignLeft, _LABELS[key], tint)
                draw_control_text(p, area, Qt.AlignVCenter | Qt.AlignRight, _SHORTCUTS[key], tint)


class _Pin(QAbstractButton):
    def __init__(self, action, key, parent):
        super().__init__(parent)
        self.setText(_LABELS[key])
        self.key = key
        self.binding = action.text().partition('\t')[2]
        self.setAccessibleName(self.text())
        self.setAccessibleDescription(self.binding)
        self.setEnabled(action.isEnabled())
        self.setFocusPolicy(Qt.NoFocus)
        # With a single button there is no layout spacing. Qt skips a zero-width menu row.
        self.setMinimumWidth(40)
        self.setFixedHeight(_dimensions()[1])
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.clicked.connect(self.window().close)
        self.clicked.connect(action.trigger)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            current = self.parentWidget().current
            hot = self.isEnabled() and (current is self if current else self.underMouse() or self.isDown())
            _paint_pin(p, QRectF(self.rect()), self.key, self.binding, hot, self.isEnabled())


class _PinnedRow(QWidget):
    def __init__(self, menu, actions, keys):
        super().__init__(menu)
        self.current = None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self.buttons = [_Pin(actions[key], key, self) for key in keys]
        for button in self.buttons:
            button.setMouseTracking(True)
            button.installEventFilter(self)
            row.addWidget(button, 1)
        self.setFixedHeight(_dimensions()[1])
        self.entry = QWidgetAction(menu)
        self.entry.setDefaultWidget(self)
        self.entry.setEnabled(any(button.isEnabled() for button in self.buttons))
        menu.addAction(self.entry)
        menu.installEventFilter(self)

    def paintEvent(self, event):
        # Only the hovered action receives an accent, never the entire row.
        with QPainter(self) as p:
            p.fillRect(self.rect(), theme.qcolor(theme.ELEVATED))

    def eventFilter(self, menu, event):
        if isinstance(menu, _Pin):
            if self.current and event.type() == QEvent.MouseMove:
                self.current = None
                self.update()
            return False
        if (event.type() == QEvent.KeyRelease and event.key() in (Qt.Key_Up, Qt.Key_Down)
                and menu.activeAction() is self.entry):
            self.current = next((b for b in self.buttons if b.isEnabled()), None)
            self.update()
        if event.type() == QEvent.KeyPress and menu.activeAction() is self.entry:
            buttons = [b for b in self.buttons if b.isEnabled()]
            if buttons and event.key() in (Qt.Key_Left, Qt.Key_Right):
                step = 1 if event.key() == Qt.Key_Right else -1
                i = buttons.index(self.current) + step if self.current in buttons else (0 if step == 1 else -1)
                self.current = buttons[i % len(buttons)]
                self.update()
                return True
            if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and buttons:
                (self.current or buttons[0]).click()
                return True
        if self.current and event.type() in (QEvent.MouseMove, QEvent.KeyPress):
            self.current = None
            self.update()
        return False


def style_input_menu(menu, choices):
    editor = menu.parentWidget()
    if not editor or menu.property('inputMenu'):
        return
    line = isinstance(editor, QLineEdit)
    if not line and not isinstance(editor, (QTextEdit, QPlainTextEdit)) and not isinstance(
            editor.parentWidget(), (QTextEdit, QPlainTextEdit)):
        return
    original = menu.actions()
    actions = {a.objectName(): a for a in original if a.objectName() in _LABELS}
    if 'edit-copy' not in actions:
        return
    # QAbstractSpinBox replaces select-all with an unnamed action, followed by step actions.
    if line and isinstance(editor.parentWidget(), QAbstractSpinBox) and 'select-all' not in actions:
        select = next((a for a in original if a.text().startswith('全选')), None)
        if select:
            actions['select-all'] = select
    local = editor.window().property('inputMenuChoices')
    pins, rest = _parts(input_menu_choices(choices if local is None else local), actions)
    menu.setProperty('inputMenu', True)
    menu.setMinimumWidth(_dimensions()[0]+14)
    extras = [a for a in original if a not in actions.values() and not a.isSeparator()]
    for action in original:
        menu.removeAction(action)
    if pins:
        _PinnedRow(menu, actions, pins)
    previous = None
    for key in rest:
        if menu.actions() and previous != _group(key):
            menu.addSeparator()
        previous = _group(key)
        action = actions[key]
        action.setIcon(QIcon())
        suffix = action.text().partition('\t')[2]
        action.setText(_LABELS[key] + ('\t' + suffix if suffix else ''))
        menu.addAction(action)
    if extras:
        for action in extras:
            action.setText(re.sub(r'\(&[A-Za-z]\)', '', action.text()))
        menu.addSeparator()
        menu.addActions(extras)
    if not menu.actions():
        menu.addAction('没有可用的操作').setEnabled(False)
