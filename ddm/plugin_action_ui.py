"""Plugin action icons and fallback artwork for cards without a package logo."""
from functools import lru_cache

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from . import theme
from .settings_navigation import ICONS
from .ui import ActionButton, ElidedLabel


_REFRESH = '<path d="M20 10a8 8 0 1 0-.8 6M20 4v6h-6"/>'
_CLOCK = '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>'
_ACTIONS = {
    'upload': '<path d="M12 16V3m-5 5 5-5 5 5M3 15v4a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-4"/>',
    'official': '<path d="M12 2 3 6v5q0 7 9 11 9-4 9-11V6ZM8 12l3 3 5-6"/>',
    'author': '<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 6 0 0 1 16 0v2"/>',
    '刷新插件商店': _REFRESH,
    '刷新中…': _REFRESH,
    '打开发布页面': '<path d="M13 4h7v7M20 4l-10 10M9 5H4v15h15v-5"/>',
    '安装': ICONS['tray'],
    '更新': ICONS['updates'],
    '已安装': '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
    '删除': '<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/>',
    '账号设置': ICONS['streamer_defaults'],
    '重试': _REFRESH,
    '待重启': _CLOCK,
    '待重启卸载': _CLOCK,
    '暂不可安装': '<circle cx="12" cy="12" r="9"/><path d="M6 6l12 12"/>',
}


def _draw(painter, rect, path, color):
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
           f'fill="none" stroke="{color}" stroke-width="1.9" stroke-linecap="round" '
           f'stroke-linejoin="round">{path}</svg>')
    QSvgRenderer(svg.encode()).render(painter, rect)


@lru_cache(maxsize=64)
def _icon(key, color, angle=0):
    image = QPixmap(32, 32)
    image.setDevicePixelRatio(2)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        if angle:
            painter.translate(8, 8)
            painter.rotate(angle)
            painter.translate(-8, -8)
        _draw(painter, QRectF(0, 0, 16, 16), _ACTIONS[key], color)
    icon = QIcon(image)
    if key in ('已安装', '刷新中…'):
        icon.addPixmap(image, QIcon.Disabled)
    return icon


class PluginDropButton(ActionButton):
    def __init__(self):
        super().__init__()
        self.setAccessibleName('装载插件…')
        self.setToolTip('支持 ZIP 插件包及内含插件 ZIP 的 EXE，可拖入此页安装。')
        self.setIconSize(QSize(18, 18))
        self.setFixedHeight(48)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self._dragging = False
        self._sync_style()
        theme.signals().changed.connect(self._sync_style)

    def set_dragging(self, active):
        if active != self._dragging:
            self._dragging = active
            self._sync_style()

    def _sync_style(self):
        self.setText('松开鼠标安装插件包' if self._dragging else '拖入插件包或点击选择  ·  ZIP / EXE')
        self.setIcon(_icon('upload', theme.qcolor(theme.ACCENT).name()))
        edge = theme.ACCENT if self._dragging else theme.TEXT3
        fill = theme.ACCENT_SOFT if self._dragging else theme.CONTENT
        self.setStyleSheet(
            f'#IconButton {{border: 1px dashed {edge}; border-radius: {theme.RADIUS_MD}px; '
            f'background: {fill}; color: {theme.TEXT1}; min-height: 46px; padding: 0 6px;}}'
            f'#IconButton:hover, #IconButton:focus {{border-color: {theme.ACCENT}; background: {theme.ACCENT_SOFT};}}')


class PluginByline(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.mark = QLabel(self)
        self.label = ElidedLabel(parent=self)
        self.label.setObjectName('PluginAuthor')
        self.label.setTextFormat(Qt.PlainText)
        row.addWidget(self.mark)
        row.addWidget(self.label, 1)
        self.official = False
        theme.signals().changed.connect(self._sync_style)

    def set_credit(self, entry, offer):
        # Only catalog metadata identifies the publisher. A local name alone is not proof.
        def author(data):
            value = data.get('author')
            return value.strip().lstrip('@') if isinstance(value, str) else ''

        local = author(entry)
        published = author(offer) if offer is not None else ''
        name = local or published
        self.official = (offer is not None and published.casefold() in ('', 'lanpropro')
                         and name.casefold() in ('', 'lanpropro'))
        text = 'DD 监控室 CE 官方' if self.official else ('@' + name if name else '作者未知')
        self.label.setText(text)
        self.setToolTip(text)
        self.label.setAccessibleName('插件作者：' + text)
        self._sync_style()

    def _sync_style(self):
        color = theme.SUCCESS if self.official else theme.TEXT2
        icon = _icon('official' if self.official else 'author', theme.qcolor(color).name())
        self.mark.setStyleSheet(f'font-size: {theme.FONT_CAPTION}px;')
        self.mark.setPixmap(icon.pixmap(QSize(14, 14), self.devicePixelRatioF()))
        self.label.setStyleSheet(f'color: {color}; font-size: {theme.FONT_CAPTION}px;')


class PluginActionButton(ActionButton):
    def __init__(self, text):
        super().__init__(text)
        self.setIconSize(QSize(16, 16))
        self._sync_style()
        theme.signals().changed.connect(self._sync_style)

    def setText(self, text):
        if self.text() != text:
            super().setText(text)
            self._sync_style()

    def _sync_style(self):
        key = '账号设置' if self.text().endswith('账号设置') else self.text()
        primary = key in ('安装', '更新', '重试', '刷新插件商店', '刷新中…')
        color = theme.ACCENT if primary else theme.TEXT2
        if key == '已安装':
            color = theme.SUCCESS
        elif key == '删除':
            color = theme.ERROR
        if key in _ACTIONS and not self.property('updateReady'):
            self.setIcon(_icon(key, theme.qcolor(color).name()))
        style = f'#IconButton {{border-radius: {theme.RADIUS_MD}px; padding: 0 9px;}}'
        if primary:
            style += (f'#IconButton:enabled {{background: {theme.ACCENT_SOFT}; color: {theme.TEXT1};}}'
                      f'#IconButton:enabled:hover {{border-color: {theme.ACCENT};}}')
        elif key == '删除':
            style += f'#IconButton:enabled:hover {{border-color: {theme.ERROR}; color: {theme.ERROR};}}'
        self.setStyleSheet(style)


class PluginRefreshButton(PluginActionButton):
    def __init__(self):
        super().__init__('刷新插件商店')
        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(50)
        self._spin_timer.timeout.connect(self._advance_spin)
        self._reserve_width()

    def _reserve_width(self):
        self.setFixedWidth(self.fontMetrics().horizontalAdvance('刷新插件商店') + 54)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.FontChange:
            self._reserve_width()

    def is_refreshing(self):
        return self._spin_timer.isActive()

    def set_refreshing(self, active):
        if active == self.is_refreshing():
            return
        if active:
            self._spin_angle = 0
            self.setText('刷新中…')
            self._spin_timer.start()
        else:
            self._spin_timer.stop()
            self.setText('刷新插件商店')

    def _advance_spin(self):
        self._spin_angle = (self._spin_angle + 30) % 360
        self.setIcon(_icon('刷新中…', theme.qcolor(theme.ACCENT).name(), self._spin_angle))


def paint_placeholder(painter, offer):
    if offer.get('id') == 'ddcut_replay' or offer.get('name') == '录制与切片':
        color = '#CA4561'
        path = ('<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/>'
                '<path d="M8 8l12 12M8 16 20 4"/>')
    elif '稍后再看' in offer.get('name', ''):
        color, path = '#4277D3', _CLOCK
    else:
        color, path = '#7161C8', ICONS['plugins']
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(theme.qcolor(color))
    painter.drawRoundedRect(QRectF(2, 2, 32, 32), 8, 8)
    _draw(painter, QRectF(8, 8, 20, 20), path, '#ffffff')
