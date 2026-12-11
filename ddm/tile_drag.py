"""Room-card drag visuals shared by wall gestures and native fallback windows."""
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QFont, QPainter, QPixmap

from . import motion, theme
from .corner_geometry import continuous_path


def tile_drag_visual(tile, position):
    sidebar = getattr(tile.window(), 'sidebar', None)
    room_id = str(tile.room.get('room_id') or '')
    item = next((item for item in sidebar.items()
                 if str(item.room.get('room_id')) == room_id), None) if sidebar is not None else None
    width, height = sidebar.list_box.item_size() if item is not None else (240, 104)
    if width <= 0:
        width, height = 240, 104
    # A filtered card can still have the previous sidebar layout's dimensions.
    if item is not None and (item.width(), item.height()) == (width, height):
        snapshot = item._drag_pixmap()
    else:
        ratio = tile.devicePixelRatioF() if item is None else 1
        snapshot = QPixmap(round(width * ratio), round(height * ratio))
        snapshot.setDevicePixelRatio(ratio)
        snapshot.fill(Qt.transparent)
        painter = QPainter(snapshot)
        painter.setRenderHint(QPainter.Antialiasing)
        bounds = QRectF(0, 0, width, height)
        painter.setClipPath(continuous_path(bounds, theme.RADIUS_MD))
        painter.fillRect(bounds, theme.qcolor(theme.ELEVATED))
        cover = getattr(tile, '_cover_source', None)
        if isinstance(cover, QPixmap) and not cover.isNull():
            painter.drawPixmap(bounds, cover, QRectF(cover.rect()))
            painter.fillRect(bounds, theme.qcolor('#a0101114'))
        painter.setPen(theme.qcolor(theme.TEXT1))
        font = QFont(painter.font())
        font.setBold(True)
        painter.setFont(font)
        text_width = max(1, width - 28)
        line_scale = height / 104
        painter.drawText(QRectF(14, 15 * line_scale, text_width, 28 * line_scale), Qt.AlignVCenter,
                         painter.fontMetrics().elidedText(str(tile.room.get('uname') or room_id),
                                                           Qt.ElideRight, text_width))
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(theme.qcolor(theme.TEXT2))
        painter.drawText(QRectF(14, 48 * line_scale, text_width, 40 * line_scale), Qt.TextWordWrap,
                         painter.fontMetrics().elidedText(str(tile.room.get('title') or ''),
                                                           Qt.ElideRight, 2 * text_width))
        painter.end()
    size = snapshot.deviceIndependentSize()
    hotspot = QPoint(round(size.width() * min(1, max(0, position.x() / max(1, tile.width())))),
                     round(size.height() * min(1, max(0, position.y() / max(1, tile.height())))))
    snapshot, hotspot = motion.lifted_drag(snapshot, hotspot)
    return getattr(sidebar, 'drag_session', None), snapshot, hotspot
