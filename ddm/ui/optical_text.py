"""Small optical corrections for text in room badges, independent of hit boxes."""
from functools import lru_cache
from math import ceil

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QImage, QPainter


def _shift(profile, scale):
    # Projecting onto one axis lets us smooth the ink with a 5-tap Gaussian
    # approximation. Compress dense strokes so a single bold glyph cannot
    # pull an entire label towards it.
    smooth = [a + 4 * b + 6 * c + 4 * d + e for a, b, c, d, e in
              zip(profile, profile[1:], profile[2:], profile[3:], profile[4:])]
    peak = max(smooth, default=0)
    if not peak:
        return 0.0
    weights = [v / (v + peak * .25) for v in smooth]
    center = sum((i + .5) * v for i, v in enumerate(weights)) / sum(weights)
    return max(-1.0, min(1.0, (len(weights) / 2 - center) / scale))


@lru_cache(maxsize=256)
def ink_offset(font, text, scale):
    """Measure the foreground alone. Keep only two offsets per cached label."""
    if not text.strip():
        return 0.0, 0.0
    metrics = QFontMetricsF(font)
    width = 2 * ceil((metrics.horizontalAdvance(text) + 8) * scale / 2)
    height = 2 * ceil((metrics.height() + 8) * scale / 2)
    mask = QImage(width, height, QImage.Format_Alpha8)
    mask.setDevicePixelRatio(scale)
    mask.fill(0)
    with QPainter(mask) as painter:
        painter.setFont(font)
        painter.drawText(QRectF(0, 0, width / scale, height / scale), Qt.AlignCenter, text)
    data = bytes(mask.constBits())
    stride = mask.bytesPerLine()
    columns = [sum(data[x::stride]) for x in range(width)]
    rows = [sum(data[y:y + width]) for y in range(0, len(data), stride)]
    return _shift(columns, scale), _shift(rows, scale)


def centered_text(painter, bounds, text):
    dx, dy = ink_offset(painter.font(), text, painter.device().devicePixelRatioF())
    painter.drawText(QRectF(bounds).translated(dx, dy), Qt.AlignCenter, text)
