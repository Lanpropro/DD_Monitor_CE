"""Super Chat avatar resource selection, lifetime and painting."""
from __future__ import annotations
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPixmap, QTransform
from .image_workers import ChatImageRequests


class SuperChatAvatar(QObject):
    changed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.url = ''
        self.pixmap = None
        self._images = ChatImageRequests(self, 'sc-avatars', self._loaded)
        self._requested_url = ''

    def set_url(self, url, *, cached_only=False, pixmap=None):
        # Keep the established replaceable image providers on the public entry point.
        from .super_chat import load_cached_image
        url = str(url or '')
        if url != self.url:
            self._images.cancel()
            self.url = url
            self._requested_url = ''
            self.pixmap = pixmap if pixmap is not None else (load_cached_image(url, 'sc-avatars') if url else None)
        elif pixmap is not None and pixmap is not self.pixmap:
            self.pixmap = pixmap
        else:
            return
        self.changed.emit()
        if not cached_only:
            self.load_if_missing()

    def load_if_missing(self):
        """Request an uncached avatar once when its card needs to display it."""
        url = self.url
        if not url or self.pixmap is not None or url == self._requested_url:
            return
        self._requested_url = url
        self._images.request(url)

    def _loaded(self, url, image):
        if url == self.url and self.pixmap is None:
            self.pixmap = QPixmap.fromImage(image)
            self.changed.emit()


def paint_sc_avatar(painter, rect, pixmap, name):
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.setPen(Qt.NoPen)
    if pixmap is not None:
        brush = QBrush(pixmap)
        factor = max(rect.width() / pixmap.width(), rect.height() / pixmap.height())
        transform = QTransform()
        transform.translate(rect.center().x() - pixmap.width() * factor / 2,
                            rect.center().y() - pixmap.height() * factor / 2)
        transform.scale(factor, factor)
        brush.setTransform(transform)
        painter.setBrush(brush)
    else:
        painter.setBrush(QColor('#64748b'))
    painter.drawEllipse(rect)
    if pixmap is None:
        painter.setPen(QColor('white'))
        painter.drawText(rect, Qt.AlignCenter, (name or '?')[0])
    painter.restore()
