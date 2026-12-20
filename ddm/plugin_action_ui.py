"""Plugin action icons and fallback artwork for cards without a package logo."""
from functools import lru_cache

from PySide6.QtCore import QTimer, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from . import theme
from .settings_navigation import ICONS
from .ui import ActionButton


_REFRESH = '<path d="M20 10a8 8 0 1 0-.8 6M20 4v6h-6"/>'
_CLOCK = '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>'
_ACTIONS = {
    '装载插件…': '<path d="M3 17V6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM9 13h6m-3-3v6"/>',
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
def _icon(key, color):
    image = QPixmap(32, 32)
    image.setDevicePixelRatio(2)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        _draw(painter, QRectF(0, 0, 16, 16), _ACTIONS[key], color)
    icon = QIcon(image)
    if key == '已安装':
        icon.addPixmap(image, QIcon.Disabled)
    return icon


def _spinning_icon(key, color, angle):
    image = QPixmap(32, 32)
    image.setDevicePixelRatio(2)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(8, 8)
        painter.rotate(angle)
        painter.translate(-8, -8)
        _draw(painter, QRectF(0, 0, 16, 16), _ACTIONS[key], color)
    return QIcon(image)


class PluginActionButton(ActionButton):
    def __init__(self, text):
        super().__init__(text)
        self.setIconSize(QSize(16, 16))
        self._spinning = False
        self._spin_angle = 0
        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(50)
        self._spin_timer.timeout.connect(self._advance_spin)
        self._sync_style()
        theme.signals().changed.connect(self._sync_style)

    def setText(self, text):
        if self.text() != text:
            super().setText(text)
            self._sync_style()

    def _advance_spin(self):
        if not self._spinning:
            return
        self._spin_angle = (self._spin_angle + 30) % 360
        color = theme.qcolor(theme.ACCENT).name()
        self.setIcon(_spinning_icon('刷新中…', color, self._spin_angle))

    def _sync_style(self):
        key = '账号设置' if self.text().endswith('账号设置') else self.text()
        spinning = key == '刷新中…'
        if spinning != self._spinning:
            self._spinning = spinning
            self._spin_angle = 0
            if spinning:
                self._spin_timer.start()
            else:
                self._spin_timer.stop()
        primary = key in ('装载插件…', '安装', '更新', '重试', '刷新插件商店', '刷新中…')
        color = theme.ACCENT if primary else theme.TEXT2
        if key == '已安装':
            color = theme.SUCCESS
        elif key == '删除':
            color = theme.ERROR
        if key in _ACTIONS and not self.property('updateReady'):
            icon_color = theme.qcolor(color).name()
            self.setIcon(_spinning_icon(key, icon_color, self._spin_angle)
                         if self._spinning else _icon(key, icon_color))
        style = f'#IconButton {{border-radius: {theme.RADIUS_MD}px; padding: 0 9px;}}'
        if primary:
            style += (f'#IconButton:enabled {{background: {theme.ACCENT_SOFT}; color: {theme.TEXT1};}}'
                      f'#IconButton:enabled:hover {{border-color: {theme.ACCENT};}}')
        elif key == '删除':
            style += f'#IconButton:enabled:hover {{border-color: {theme.ERROR}; color: {theme.ERROR};}}'
        self.setStyleSheet(style)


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
