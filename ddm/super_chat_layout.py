"""Super Chat card measurement, placement and drawing primitives."""
from __future__ import annotations
import math
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QTextCharFormat, QTextCursor, QTextDocument, QTextOption
from .corner_geometry import continuous_path
from . import theme
from .super_chat_model import SC_CONTENT_COLOR, SC_BODY_PADDING, SC_USER_COLOR


MIN_SC_SCALE = .9


def sc_close_button_style(scale):
    return (f'QPushButton {{background:transparent;color:{SC_USER_COLOR};border:0;padding:0;'
            f'font-size:{round(18 * scale)}px;border-radius:{round(10 * scale)}px;}}'
            'QPushButton:hover {background:rgba(0,0,0,32);color:#202124;}'
            'QPushButton:pressed {background:rgba(0,0,0,120);color:white;}')


def sc_compact_viewport(width, height):
    return width < 480 or height < 270


def sc_body_padding(scale):
    return math.ceil((6 if scale < 1 else SC_BODY_PADDING) * scale)


def sc_message_document(event, width, scale=1.0):
    font = QFont(theme.FONT_DEFAULT)
    font.setPixelSize(max(1, round(14 * scale)))
    document = QTextDocument()
    document.setDocumentMargin(0)
    document.setDefaultFont(font)
    option = document.defaultTextOption()
    option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
    document.setDefaultTextOption(option)
    document.setPlainText(str(event.get('message') or event.get('text') or ''))
    cursor = QTextCursor(document)
    cursor.select(QTextCursor.Document)
    style = QTextCharFormat()
    style.setForeground(QColor(SC_CONTENT_COLOR))
    cursor.mergeCharFormat(style)
    document.setTextWidth(max(1, math.floor(width) - 2 * math.ceil(11 * scale)))
    return document


def sc_card_height(event, width, scale=1.0, collapsed=False):
    if collapsed:
        return round(36 * scale)
    document = sc_message_document(event, width, scale)
    padding = round(56 * scale) + 2 * sc_body_padding(scale)
    return math.ceil(max(100 * scale, padding + document.size().height() + 1))


def sc_card_geometry(events, base_width, scale, available_width, available_height,
                     collapsed=False, scroll_stack=False, *, panel=False):
    if not events:
        return 1, 1, scale, []
    scale = max(MIN_SC_SCALE, min(scale, max(1, available_width) / base_width))
    for attempt in range(8):
        width = min(base_width * scale, max(1, available_width))
        heights = [sc_card_height(event, width, scale, collapsed(event) if callable(collapsed) else collapsed) for event in events]
        height = sum(heights) + 8 * scale * (len(heights) - 1)
        if height <= max(1, available_height) or scale == MIN_SC_SCALE or attempt == 7:
            break
        scale = max(MIN_SC_SCALE, scale * max(1, available_height) / height * .98)
    if panel and height > max(1, available_height):
        # Panel cards scroll as a list. Only an oversized single message needs its own scrollbar.
        heights = [min(value, max(1, available_height)) for value in heights]
        height = sum(heights) + 8 * scale * (len(heights) - 1)
    elif height > max(1, available_height):
        # Keep readable type; constrain bodies and let their views scroll instead.
        budget = max(1, available_height - 8 * scale * (len(heights) - 1))
        minimum = round(56 * scale) + 2 * sc_body_padding(scale) + max(12, round(14 * scale)) + 1
        floors = [min(value, minimum) for value in heights]
        floor_total = sum(floors)
        extra = max(0, budget - floor_total)
        flexible = max(1, sum(heights) - floor_total)
        heights = ([floor + extra * (value - floor) / flexible for value, floor in zip(heights, floors)]
                   if budget >= floor_total else floors if scroll_stack else
                   [value * budget / floor_total for value in floors])
        height = sum(heights) + 8 * scale * (len(heights) - 1)
    return width, height, scale, heights


def sc_placement_rects(events, viewport_width, viewport_height, scale=1.0,
                       position=None, panel=False, collapsed=False, scale_with_video=False,
                       scale_strength=35, scale_curve=None):
    rects, scale, _ = sc_stack_layout(events, viewport_width, viewport_height, scale,
                                     position, panel, collapsed, scale_with_video,
                                     scale_strength, scale_curve)
    return rects, scale


def sc_stack_layout(events, viewport_width, viewport_height, scale=1.0,
                    position=None, panel=False, collapsed=False, scale_with_video=False,
                    scale_strength=35, scale_curve=None):
    if not events:
        return [], scale, QRectF()
    # In a short pane, give the outside spacing to the card before clipping its first line.
    margin = min(8, max(0, (viewport_height - round(100 * MIN_SC_SCALE)) // 2)) if panel else 10
    base_width = min(340, max(150 if panel else 168,
                             round(viewport_width * (.46 if panel else .30))))
    if not panel and sc_compact_viewport(viewport_width, viewport_height):
        base_width = 280
    if scale_with_video and not panel:
        base_width = 340
        from .viewport_scale import viewport_scale
        scale *= viewport_scale(viewport_height, scale_strength, scale_curve)
    default_top = margin if panel or viewport_height < 320 else 54
    bottom_margin = margin if isinstance(position, (list, tuple)) and len(position) == 2 else default_top
    available_height = max(1, viewport_height - margin - bottom_margin)
    dense_height = min(available_height, max(180, round(available_height * .60)))
    compact_height = (44 * len(events) - 8) * MIN_SC_SCALE
    if compact_height > dense_height:
        available_height = dense_height
        if panel:
            base_width = max(base_width, min(225, round(viewport_width * .72)))
    width, height, scale, heights = sc_card_geometry(
        events, base_width, scale, viewport_width - 2 * margin,
        available_height, collapsed, scroll_stack=True, panel=panel)
    visible_height = min(height, available_height)
    spans = (max(0, viewport_width - 2 * margin - width),
             max(0, viewport_height - 2 * margin - visible_height))
    if isinstance(position, (list, tuple)) and len(position) == 2:
        try:
            ratios = [max(0.0, min(1.0, float(value))) for value in position]
        except (TypeError, ValueError):
            ratios = [1.0, 0.0]
        left, top = [margin + (round(ratio * span) if panel else ratio * span)
                     for ratio, span in zip(ratios, spans)]
    else:
        left = margin + (round(spans[0]) if panel else spans[0])
        top = default_top
    if panel:
        width = max(1, math.floor(width))
    rects = sc_stack_rects(width, height, len(events), scale=scale, card_heights=heights)
    return [rect.translated(left, top) for rect in rects], scale, QRectF(left, top, width, visible_height)


def sc_stack_rects(width, height, count, card_height=100, scale=1.0, card_heights=None):
    if not count:
        return []
    if card_heights is not None:
        rects = []
        top = 0
        for item_height in card_heights:
            rects.append(QRectF(0, top, width, item_height))
            top += item_height + 8 * scale
        return rects
    card_height = min(card_height * scale, max(1, (height - 8 * scale * (count - 1)) / count))
    return [QRectF(0, i * (card_height + 8 * scale), width, card_height) for i in range(count)]


def paint_sc_background(painter, rect, background, header, header_height, *, accent=None, border=None):
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    outline = QPainterPath()
    outline.addPath(continuous_path(rect, 7))
    painter.setClipPath(outline, Qt.IntersectClip)
    height = min(rect.height(), header_height)
    painter.fillRect(QRectF(rect.x(), rect.y(), rect.width(), height), QColor(header))
    painter.fillRect(QRectF(rect.x(), rect.y() + height, rect.width(), rect.height() - height), QColor(background))
    if accent is not None:
        painter.fillRect(QRectF(rect.x(), rect.y(), 4, rect.height()), QColor(accent))
    painter.setPen(QPen(QColor(border if border is not None else background), 1))
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(outline)
    painter.restore()


def readable_text_color(background) -> QColor:
    """Pick WCAG-friendly text for a Bilibili Super Chat background."""
    color = (QColor(background) if isinstance(background, QColor)
             else QColor(str(background or "")))
    if not color.isValid():
        color = QColor("#f59e0b")
    channels = []
    for value in (color.redF(), color.greenF(), color.blueF()):
        channels.append(value / 12.92 if value <= 0.03928
                        else ((value + 0.055) / 1.055) ** 2.4)
    luminance = 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    dark = QColor("#20242c")
    light = QColor("#ffffff")
    dark_contrast = (luminance + 0.05) / (0.019 + 0.05)
    light_contrast = 1.05 / (luminance + 0.05)
    return dark if dark_contrast >= light_contrast else light
