"""Chat document text escaping and medal image formatting."""
from math import ceil

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from . import theme


def _brightness(color: str) -> int:
    """这个颜色够不够亮（用来决定徽章上写黑字还是白字）。"""
    text = str(color).lstrip("#")
    if len(text) != 6:
        return 0
    try:
        red, green, blue = (int(text[index:index + 2], 16) for index in (0, 2, 4))
    except ValueError:
        return 0
    return (red * 299 + green * 587 + blue * 114) // 1000


def _medal_css_color(value: str, fallback: QColor) -> QColor:
    # Bilibili sends CSS #RRGGBBAA, while QColor parses #AARRGGBB.
    if len(value) == 9 and value.startswith("#"):
        value = "#" + value[-2:] + value[1:-2]
    parsed = QColor(value)
    return parsed if parsed.isValid() else fallback


# Current-room Bilibili fleet ranks: governor, admiral, captain.
_GUARD_COLORS = {
    1: ('#dc274a', '#ff9452', '#ffd36b'),
    2: ('#752cdb', '#e292ff', '#efbbff'),
    3: ('#0755ee', '#46cafa', '#addefe'),
}


def _paint_guard(painter, height, guard):
    painter.save()
    painter.scale(height / 24, height / 24)
    top, bottom, rim = _GUARD_COLORS[guard]
    gradient = QLinearGradient(0, 1, 0, 23)
    gradient.setColorAt(0, QColor(top))
    gradient.setColorAt(1, QColor(bottom))
    painter.setBrush(gradient)
    painter.setPen(QPen(QColor(rim), 1.2))
    painter.drawEllipse(QRectF(0.75, 0.75, 22.5, 22.5))
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(Qt.white, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawEllipse(QRectF(10, 3.8, 4, 4))
    anchor = QPainterPath()
    anchor.moveTo(12, 8)
    anchor.lineTo(12, 20)
    anchor.moveTo(8, 10.5)
    anchor.lineTo(16, 10.5)
    anchor.moveTo(5, 13)
    anchor.quadTo(5, 18, 12, 20)
    anchor.quadTo(19, 18, 19, 13)
    painter.drawPath(anchor)
    painter.restore()


def _medal_chip(name: str, level: str, color: str, font_size: int, *,
                font_family: str = '', dpr: float = 1.0, palette: tuple = (), guard: int = 0) -> QPixmap:
    """粉丝牌底：圆角小色块 + 名字和等级。

    QTextDocument 的富文本不支持圆角，所以直接把牌子画成图片贴进弹幕行里。
    """
    name_font = theme.danmaku_font(font_family, max(8, round(font_size * 0.76)))
    name_font.setWeight(QFont.Weight.Bold)
    level_font = QFont(name_font)
    level_font.setFamilies(["Segoe UI", *name_font.families()])
    level_font.setPixelSize(max(9, round(font_size * 0.92)))
    level_font.setWeight(QFont.Weight.Black)
    name_metrics = QFontMetricsF(name_font)
    level_metrics = QFontMetricsF(level_font)
    name = name_metrics.elidedText(name, Qt.ElideRight, ceil(name_metrics.horizontalAdvance("粉丝徽章")))
    level = level_metrics.elidedText(level, Qt.ElideLeft, ceil(level_metrics.horizontalAdvance("9999")))
    name_width = ceil(name_metrics.horizontalAdvance(name))
    level_width = ceil(level_metrics.horizontalAdvance(level))
    gap = max(2, round(font_size * 0.14)) if level else 0
    padding = max(3, round(font_size * 0.33))
    height = max(12, round(font_size * 1.2))
    # Shift by whole device pixels so toggling the icon leaves the badge intact.
    inset = round((height + 3) * dpr) if guard in _GUARD_COLORS else 0
    width = padding * 2 + name_width + gap + level_width
    pixmap = QPixmap(inset + round(width * dpr), round(height * dpr))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.TextAntialiasing, True)
    if inset:
        _paint_guard(painter, height, guard)
        painter.translate(inset / dpr, 0)
    rect = QRectF(0, 0, width, height)
    radius = theme.RADIUS_SM
    if palette:
        start, end, border, text_color = palette
        fallback = QColor(151, 158, 189, 204)
        # CSS 45 degrees points up and right, even for a wide badge.
        reach = (width + height) / 4
        gradient = QLinearGradient(width / 2 - reach, height / 2 + reach,
                                   width / 2 + reach, height / 2 - reach)
        gradient.setColorAt(0, _medal_css_color(start, fallback))
        gradient.setColorAt(1, _medal_css_color(end, fallback))
        outline = rect.adjusted(.25, .25, -.25, -.25)
        path = QPainterPath()
        path.addRoundedRect(outline, radius, radius)
        # The web badge paints its gradient on the fill and the border layer.
        painter.fillPath(path, gradient)
        painter.fillPath(path, gradient)
        painter.setPen(QPen(_medal_css_color(border, fallback), .5))
        painter.drawPath(path)
        painter.setPen(_medal_css_color(text_color, QColor("#ffffff")))
    else:
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(rect, radius, radius)
        painter.setPen(QColor("#14161a" if _brightness(color) > 150 else "#ffffff"))
    painter.setFont(name_font)
    painter.drawText(QRectF(padding, 0, name_width, height), Qt.AlignCenter, name)
    if level:
        # Center the visible digits, excluding the font's ascent and descent margins.
        ink = QPainterPath()
        ink.addText(0, 0, level_font, level)
        center = ink.boundingRect().center()
        ink.translate(padding + name_width + gap + level_width / 2 - center.x(),
                      pixmap.deviceIndependentSize().height() / 2 - center.y())
        painter.fillPath(ink, painter.pen().color())
    painter.end()
    return pixmap


def _escape(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
