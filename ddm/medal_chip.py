"""Compact Bilibili medal artwork shared by the video, sidebar and detail panel."""
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QAbstractButton

from . import theme
from .danmaku_format import _brightness, _paint_guard
from .ui.optical_text import centered_text


CHIP_HEIGHT = 16
GUARD_WIDTH = CHIP_HEIGHT + 3


def _chip_text(medal):
    font = QFont(theme.FONT_DEFAULT)
    font.setPixelSize(11)
    font.setWeight(QFont.DemiBold)
    metrics = QFontMetrics(font)
    name = metrics.elidedText(medal['name'], Qt.ElideRight, metrics.horizontalAdvance('粉丝徽章'))
    text = f"{name} {medal['level']}" if medal.get('level') else name
    return font, text, metrics.horizontalAdvance(text) + 10


def chip_width(medal):
    return _chip_text(medal)[2] + (GUARD_WIDTH if medal.get('guard') in (1, 2, 3) else 0)


def paint_medal_chip(painter, rect, medal):
    font, text, width = _chip_text(medal)
    color = medal.get('color')
    fill = QColor.fromRgb(color) if isinstance(color, int) and 0 < color <= 0xFFFFFF else QColor('#357595')
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    bounds = QRectF(rect)
    bounds.setHeight(CHIP_HEIGHT)
    bounds.moveCenter(QRectF(rect).center())
    if medal.get('guard') in (1, 2, 3) and bounds.width() >= width + GUARD_WIDTH:
        painter.translate(bounds.topLeft())
        _paint_guard(painter, CHIP_HEIGHT, medal['guard'])
        bounds.moveTo(GUARD_WIDTH, 0)
        bounds.setWidth(width)
    painter.setPen(Qt.NoPen)
    painter.setBrush(fill)
    painter.drawRoundedRect(bounds, theme.RADIUS_SM, theme.RADIUS_SM)
    painter.setFont(font)
    painter.setPen(QColor('#14161a' if _brightness(fill.name()) > 150 else '#ffffff'))
    centered_text(painter, bounds, text)
    painter.restore()


class MedalChip(QAbstractButton):
    hovered = Signal()

    def __init__(self, parent=None, *, sidebar=False):
        super().__init__(parent)
        self.medal = {}
        self._sidebar = sidebar
        self.setProperty('customControlSurface', True)
        if sidebar:
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.setFocusPolicy(Qt.NoFocus)

    def set_medal(self, medal):
        self.medal = dict(medal)
        if medal:
            self._full_width = chip_width(medal)
            self.setFixedSize(self._full_width, CHIP_HEIGHT)
            label = f"粉丝牌 {medal['name']} Lv.{medal['level']}"
            if medal.get('guard') in (1, 2, 3):
                from .bili_interaction.audience_api import GUARD_TITLES
                label += ' · ' + GUARD_TITLES[medal['guard']]
            self.setAccessibleName(label)
            if self._sidebar:
                self.setToolTip(self.accessibleName())
        self.setVisible(bool(medal))
        self.update()

    def fit_sidebar(self, available):
        # Keep the medal clickable when the status leaves no room for its fleet icon.
        width = self._full_width
        if width > available and self.medal.get('guard') in (1, 2, 3):
            width -= GUARD_WIDTH
        if self.width() != width:
            self.setFixedWidth(width)
        return width <= available

    def enterEvent(self, event):
        self.hovered.emit()
        super().enterEvent(event)

    def paintEvent(self, event):
        if self.medal:
            with QPainter(self) as painter:
                paint_medal_chip(painter, self.rect(), self.medal)
