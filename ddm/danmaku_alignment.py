"""Vertical alignment shared by chat documents and single-line video comments."""
from PySide6.QtCore import QPointF, QSizeF
from PySide6.QtGui import (QFontMetricsF, QImage, QPixmap, QPyTextObject, QTextCharFormat,
                           QTextCursor, QTextFormat)

from .danmaku_content import EMOJI_FONT


HISTORY_LABEL = '以上为历史弹幕'
HISTORY_LINES = ('history-divider:left', 'history-divider:right')


def text_ink_center(font):
    return QFontMetricsF(font).tightBoundingRect('弹幕').center().y()


class InlineImageHandler(QPyTextObject):
    """Align pictures to the chat text while retaining Qt's sizing and wrapping."""

    def __init__(self, layout, *, rolling=False):
        super().__init__(layout)
        self._rolling = rolling
        self._image_handler = layout.handlerForObject(QTextFormat.ImageObject)
        self._font = None
        self._ink_center = 0.0
        self._image_centers = {}
        layout.registerHandler(QTextFormat.ImageObject, self)

    def intrinsicSize(self, document, position, fmt):
        image_format = fmt.toImageFormat()
        if image_format.name() in HISTORY_LINES:
            # Qt recalculates inline sizes on reflow. Leave one pixel for rounding.
            metrics = QFontMetricsF(image_format.font())
            width = document.textWidth() - 2 * document.documentMargin()
            side = (width - metrics.horizontalAdvance(HISTORY_LABEL)) / 2
            return QSizeF(max(0, side - 0.5), metrics.ascent())
        return self._image_handler.intrinsicSize(document, position, fmt)

    def drawObject(self, painter, rect, document, position, fmt):
        image_format = fmt.toImageFormat()
        name = image_format.name()
        if name in HISTORY_LINES:
            if rect.width() > 6:
                y = rect.bottom() + text_ink_center(image_format.font())
                left = name == HISTORY_LINES[0]
                painter.save()
                painter.setPen(fmt.foreground().color())
                painter.drawLine(QPointF(rect.left() + (0 if left else 6), y),
                                 QPointF(rect.right() - (6 if left else 0), y))
                painter.restore()
            return
        if ((self._rolling or image_format.verticalAlignment() == QTextCharFormat.AlignMiddle)
                and not name.startswith('chat-source:')):
            block = document.findBlock(position)
            layout = block.layout()
            line = layout.lineForTextPosition(position - block.position())
            if line.isValid():
                font = document.defaultFont()
                if self._font != font:
                    self._font = font
                    self._ink_center = text_ink_center(font)
                baseline = layout.position().y() + line.y() + line.ascent()
                _, ink = self._image_centers.get(name, (None, .5))
                rect = rect.translated(0, baseline + self._ink_center - rect.top() - ink * rect.height())
        self._image_handler.drawObject(painter, rect, document, position, fmt)

    def register_image(self, name, image):
        if name.startswith(('medal:', 'chat-source:')):
            return
        key = image.cacheKey()
        if name in self._image_centers and self._image_centers[name][0] == key:
            return
        center = .5
        if image.hasAlphaChannel():
            source = image.toImage() if isinstance(image, QPixmap) else image
            alpha = source.convertToFormat(QImage.Format_Alpha8)
            data = alpha.constBits()
            stride, width = alpha.bytesPerLine(), alpha.width()
            rows = [row for row in range(alpha.height())
                    if any(data[row * stride:row * stride + width])]
            if rows:
                center = (rows[0] + rows[-1] + 1) / (2 * alpha.height())
        self._image_centers[name] = key, center


def align_unicode_emoji(document, first_block, count=None):
    block = document.findBlockByNumber(first_block)
    end = document.blockCount() if count is None else first_block + count
    fragments = []
    while block.isValid() and block.blockNumber() < end:
        for item in block:
            fragment = item.fragment()
            fmt = fragment.charFormat()
            if fmt.fontFamilies() and fmt.fontFamilies()[0] == EMOJI_FONT:
                fragments.append((fragment.position(), fragment.length(), fmt.font()))
        block = block.next()
    if not fragments:
        return
    text_center = text_ink_center(document.defaultFont())
    offsets = {}
    cursor = QTextCursor(document)
    cursor.beginEditBlock()
    for position, length, font in fragments:
        if font not in offsets:
            metrics = QFontMetricsF(font)
            # Qt expresses a positive baseline offset as a percentage
            # of the emoji font height, moving the glyph up.
            style = QTextCharFormat()
            emoji_center = metrics.tightBoundingRect('😀').center().y()
            style.setBaselineOffset(100 * (emoji_center - text_center) / metrics.height())
            offsets[font] = style
        cursor.setPosition(position)
        cursor.setPosition(position + length, QTextCursor.KeepAnchor)
        cursor.mergeCharFormat(offsets[font])
    cursor.endEditBlock()
