"""Tray menu choices and a media-free settings preview."""
from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QWidget

from . import theme
from .corner_geometry import continuous_path


TRAY_MENU_ITEMS = (
    ('layout_preview', '布局示意'), ('streamer_monitor', '主播监控'), ('toggle', '显示/隐藏窗口'),
    ('layout_pip', '当前布局画中画'), ('pip', '画中画'), ('exit', '退出'),
)
_OPTIONAL_ITEMS = {'streamer_monitor', 'layout_pip'}


def tray_menu_choices(value):
    choices, seen = [], set()
    known = dict(TRAY_MENU_ITEMS)
    for entry in value if isinstance(value, list) else ():
        if isinstance(entry, dict) and entry.get('id') in known and entry['id'] not in seen:
            key = entry['id']
            seen.add(key)
            choices.append({'id': key, 'enabled': bool(entry.get('enabled', key not in _OPTIONAL_ITEMS))})
    choices.extend({'id': key, 'enabled': True} for key, _label in TRAY_MENU_ITEMS
                   if key not in seen and key not in _OPTIONAL_ITEMS)
    for key, anchor, offset in (('streamer_monitor', 'layout_preview', 1), ('layout_pip', 'pip', 0)):
        if key not in seen:
            index = next(index for index, entry in enumerate(choices) if entry['id'] == anchor)
            choices.insert(index + offset, {'id': key, 'enabled': False})
    return choices


class TrayMenuPreview(QWidget):
    orderChanged = Signal(str, str)
    selectedChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.selected = ''
        self.setFixedWidth(260)
        self.setAccessibleName('托盘菜单示意，点击选择功能')
        self.set_choices(tray_menu_choices(None))

    def rows(self):
        rows, y = [], 12
        for entry in self.choices:
            if not entry['enabled']:
                continue
            key = entry['id']
            height = max(30, self.fontMetrics().height() + 10)
            if key == 'layout_preview':
                height = 112
            elif key == 'streamer_monitor':
                height *= 2
            rows.append((key, QRectF(8, y, self.width() - 16, height)))
            y += height + 4
        return rows

    def set_choices(self, choices):
        self.choices = choices
        rows = self.rows()
        self.setFixedHeight(max(100, int(rows[-1][1].bottom()) + 12 if rows else 100))
        self.update()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.FontChange and hasattr(self, 'choices'):
            self.set_choices(self.choices)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            key = next((key for key, rect in self.rows() if rect.contains(event.position())), '')
            if key:
                self.selected = key
                self.selectedChanged.emit(key)
                self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 1))
        from .settings_material_paint import draw_control_text, glass_control_tint
        tint = glass_control_tint(self)
        painter.setBrush(tint or theme.qcolor(theme.ELEVATED))
        painter.drawPath(continuous_path(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), theme.RADIUS_MD))
        rows = self.rows()
        if not rows:
            painter.setPen(theme.qcolor(theme.TEXT3))
            painter.drawText(self.rect(), Qt.AlignCenter, '开启要显示的功能')
        labels = dict(TRAY_MENU_ITEMS)
        for key, rect in rows:
            if key == self.selected:
                painter.fillPath(continuous_path(rect, theme.RADIUS_SM), theme.qcolor(theme.ACCENT_SOFT))
            if key == 'layout_preview':
                canvas = rect.adjusted(8, 7, -8, -7)
                for x, y, w, h, color, label in (
                        (0, 0, .65, 1, theme.ACCENT_SOFT, '视频格'),
                        (.65, 0, .35, .5, theme.CONTENT, '空格'),
                        (.65, .5, .35, .5, theme.PINK, '弹幕格')):
                    pane = QRectF(canvas.x() + x * canvas.width(), canvas.y() + y * canvas.height(),
                                  w * canvas.width(), h * canvas.height()).adjusted(1, 1, -1, -1)
                    fill = tint if tint and color == theme.CONTENT else theme.qcolor(color)
                    if color == theme.PINK:
                        fill.setAlpha(65)
                    painter.fillRect(pane, fill)
                    painter.setPen(theme.qcolor(theme.TEXT1))
                    text = painter.fontMetrics().elidedText(label, Qt.ElideRight, int(pane.width()) - 6)
                    draw_control_text(painter, pane, Qt.AlignCenter, text, tint)
            elif key == 'streamer_monitor':
                height = rect.height() / 2
                for i, (label, count, color) in enumerate((('录制', '1 位', theme.PINK),
                                                           ('监控', '5 位', theme.ACCENT))):
                    line = QRectF(rect.left() + 10, rect.top() + i * height, rect.width() - 20, height)
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(theme.qcolor(color))
                    painter.drawEllipse(QRectF(line.left(), line.center().y() - 3, 6, 6))
                    painter.setPen(theme.qcolor(theme.TEXT1))
                    draw_control_text(painter, line.adjusted(14, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, label, tint)
                    painter.setPen(theme.qcolor(theme.TEXT1 if tint else theme.TEXT3))
                    draw_control_text(painter, line, Qt.AlignRight | Qt.AlignVCenter, count, tint)
            else:
                painter.setPen(theme.qcolor(theme.TEXT1))
                label_rect = rect.adjusted(10, 0, -10, 0)
                text = painter.fontMetrics().elidedText(labels[key], Qt.ElideRight, int(label_rect.width()))
                draw_control_text(painter, label_rect, Qt.AlignLeft | Qt.AlignVCenter, text, tint)
