"""Thread-local image painting for video comments; no QWidget or QPixmap access."""
from functools import cache
import logging
import math

from PySide6.QtCore import QObject, QPointF, QRectF, QRunnable, Qt, QUrl, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QFontMetricsF, QImage, QPainter, QPainterPath,
                          QPen, QTextDocument)
from shiboken6 import delete

from .danmaku_alignment import InlineImageHandler, align_unicode_emoji, text_ink_center
from .danmaku_content import content_html, has_unicode_emoji, scaled_emoticon_height
from .corner_geometry import continuous_path
from . import theme


@cache
def _outline_modules():
    # Load only when painting an outline. Don't retry a missing DLL for every comment.
    try:
        import cv2
        import numpy as np
    except (ImportError, OSError) as error:
        logging.getLogger(__name__).warning('Danmaku outline unavailable: %s', type(error).__name__)
        return None
    return cv2, np


class CommentRaster:
    def __init__(self, font, outline, scale, limit, images, *, emoticon_scales=(100, 100)):
        self.font, self.outline = theme.danmaku_font(str(font.family())), outline
        self.outline_unavailable = False
        self.font.setPixelSize(font.pixelSize())
        self.scale, self.limit = scale, limit
        self._images = {url: QImage(image) for url, image in images.items()}
        self._image_heights = tuple(scaled_emoticon_height(self.font.pixelSize(), percent)
                                    for percent in emoticon_scales)
        self._emoji_pixels = self._image_heights[1]

    def key(self, text, color, runs, self_sent, *, official=False):
        loaded = tuple((url, self._images[url].cacheKey()) for _, url in runs if url in self._images)
        emoji_pixels = self._emoji_pixels if has_unicode_emoji(text) else None
        if loaded or emoji_pixels is not None:
            content = (text, tuple(runs), loaded, self.limit,
                       self._image_heights[official] if loaded else None, emoji_pixels)
        else:
            content = (QFontMetrics(self.font).elidedText(text, Qt.ElideRight, self.limit),)
        return self.font.toString(), self.outline, self.scale, color.rgba(), self_sent, content

    def _effective_outline(self):
        if self.outline and _outline_modules() is None:
            self.outline_unavailable = True
            return 0
        return self.outline

    def _expand_outline(self, image):
        # Dilate the glyph coverage once instead of stroking every contour.
        cv2, np = _outline_modules()
        # ARGB32 in physical pixels, independent of the device pixel ratio.
        pixels = np.frombuffer(image.bits(), np.uint32).reshape(image.height(), image.width())
        alpha = (pixels >> 24).astype(np.uint8)
        radius = max(1, round(self.outline * self.scale))
        size = 2 * radius + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
        np.left_shift(cv2.dilate(alpha, kernel), 24, dtype=np.uint32, out=pixels)

    def _render_content(self, text, color, runs, self_sent=False, *, official=False) -> QImage:
        has_images = any(url in self._images for _, url in runs if url)
        if not has_images and not has_unicode_emoji(text):
            return self._render_text(text, color, self_sent)
        document = QTextDocument()
        document.setDefaultFont(self.font)
        document.setDocumentMargin(0)
        handler = InlineImageHandler(document.documentLayout(), rolling=True) if has_images else None
        try:
            return self._render_document(document, handler, text, color, runs, self_sent, official)
        finally:
            # Otherwise layout teardown calls the Python handler's disconnectNotify
            # under Qt's connection mutex while the GUI can hold the GIL waiting for it.
            if handler is not None:
                delete(handler)

    def _render_document(self, document, handler, text, color, runs, self_sent, official):
        outline = self._effective_outline()
        pad = (9 if self_sent else 4) + math.ceil(outline)
        for _, url in runs:
            if url and url in self._images:
                handler.register_image(url, self._images[url])
                document.addResource(QTextDocument.ImageResource, QUrl(url), self._images[url])
        body = content_html(runs or [(text, '')], self._images, self._image_heights[official],
                            emoji_pixels=self._emoji_pixels)
        document.setHtml(f'<span style="color:{color.name()}">{body}</span>')
        if has_unicode_emoji(text):
            align_unicode_emoji(document, 0)
        if outline:
            transparent = QImage(1, 1, QImage.Format_ARGB32_Premultiplied)
            transparent.fill(Qt.transparent)
            for _, url in runs:
                if url in self._images:
                    document.addResource(QTextDocument.ImageResource, QUrl(url), transparent)
        document.adjustSize()
        document.setTextWidth(-1)  # A rolling comment stays on one line.
        scale = self.scale
        width = min(document.idealWidth(), self.limit) + pad * 2
        image = QImage(math.ceil(width * scale), math.ceil((document.size().height() + pad * 2) * scale), QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(scale)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        painter.save()
        # Keep the aligned ink inside the bitmap even when an emote dominates the line.
        line = document.firstBlock().layout().lineAt(0)
        center = line.ascent() + text_ink_center(self.font)
        painter.translate(pad, pad + document.size().height() / 2 - center)
        document.drawContents(painter)
        if outline:
            # Only text contributes to the mask. Draw translucent emotes once.
            transform = painter.transform()
            painter.restore()
            painter.end()
            self._expand_outline(image)
            painter = QPainter(image)
            painter.save()
            painter.setTransform(transform)
            for _, url in runs:
                if url in self._images:
                    document.addResource(QTextDocument.ImageResource, QUrl(url), self._images[url])
            document.drawContents(painter)
        painter.restore()
        if self_sent:
            self._draw_self_sent_box(painter, image)
        painter.end()
        return image

    @staticmethod
    def _draw_self_sent_box(painter, image):
        scale = image.devicePixelRatioF()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(255, 255, 255, 225), 1.6))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(continuous_path(QRectF(1.6, 1.6, image.width() / scale - 3.2,
                                              image.height() / scale - 3.2), 6))

    def _render_text(self, text: str, color: QColor, self_sent=False) -> QImage:
        font = self.font
        metrics = QFontMetrics(font)
        text = metrics.elidedText(text, Qt.ElideRight, self.limit)
        runs = theme.danmaku_font_runs(text, font)
        paths = []
        advance = 0.0
        bounds = QRectF()
        descent = 0
        for run_text, run_font in runs:
            path = QPainterPath()
            path.addText(advance, 0, run_font, run_text)
            paths.append((advance, run_text, run_font, path))
            bounds = path.boundingRect() if bounds.isNull() else bounds.united(path.boundingRect())
            advance += QFontMetricsF(run_font).horizontalAdvance(run_text)
            descent = max(descent, QFontMetrics(run_font).descent())
        left = min(0, bounds.left())
        top = min(-metrics.ascent(), bounds.top())
        outline = self._effective_outline()
        pad = (9 if self_sent else 4) + math.ceil(outline)
        width = max(advance, bounds.right()) - left + pad * 2
        height = max(descent, bounds.bottom()) - top + pad * 2
        # 字形四周留出边距，避免默认字体的下沿、英文下伸部被裁切。
        scale = self.scale
        image = QImage(math.ceil(width * scale), math.ceil(height * scale), QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(scale)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        if outline:
            painter.translate(pad - left, pad - top)
            for _, _, _, path in paths:
                painter.fillPath(path, Qt.black)
            painter.end()
            self._expand_outline(image)
            painter = QPainter(image)
        # Draw each glyph run with a font that contains the codepoint.
        painter.setPen(color)
        for x, run_text, run_font, _ in paths:
            painter.setFont(run_font)
            painter.drawText(QPointF(pad - left + x, pad - top), run_text)
        if self_sent:
            self._draw_self_sent_box(painter, image)
        painter.end()
        return image


class _RasterSignals(QObject):
    finished = Signal(object)


class CommentRasterJob(QRunnable):
    def __init__(self, renderer, rows):
        super().__init__()
        self.renderer, self.rows = renderer, rows
        self.signals = _RasterSignals()

    def run(self):
        result = None
        try:
            images = []
            for identifier, key, text, color, runs, self_sent, official in self.rows:
                if key is None:
                    key = self.renderer.key(text, color, runs, self_sent, official=official)
                images.append((identifier, key, self.renderer._render_content(
                    text, color, runs, self_sent, official=official)))
            result = images
        except Exception as error:
            # Don't let PySide retain the failed job's traceback and Qt objects.
            logging.getLogger(__name__).warning('Danmaku raster failed: %s', type(error).__name__)
        finally:
            self.signals.finished.emit(result)
