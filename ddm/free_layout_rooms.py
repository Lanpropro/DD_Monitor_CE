"""Drag sources and small previews from the players already on the wall."""
from itertools import cycle

from PySide6.QtCore import QMimeData, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem


ROOM_MIME = 'application/x-ddm-free-layout-room'


class WallRoomCards(QListWidget):
    def __init__(self, host, canvas):
        super().__init__()
        self.host = host
        self.canvas = canvas
        self.cards = {}
        self.frame = None
        self.setAccessibleName('墙上房间，拖到画板放置')
        self.setIconSize(QSize(62, 36))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setTextElideMode(Qt.ElideRight)
        for tile in host.wall.tiles:
            rid = str(tile.room.get('room_id') or '')
            if not rid:
                continue
            name = str(tile.room.get('uname') or rid)
            item = QListWidgetItem(name, self)
            item.setData(Qt.UserRole, rid)
            item.setToolTip(f'{name} · {rid}\n拖到空白处创建画面格，或拖入已有画面格')
            item.setSizeHint(QSize(1, 42))
            self.cards[rid] = (tile, name, item)
            cover = tile.room.get('cover')
            canvas.room_previews[rid] = (name, None)
            if isinstance(cover, QPixmap) and not cover.isNull():
                self.set_preview(rid, cover)
        self.setMinimumHeight(min(2, self.count()) * 42 + 4)
        self.setMaximumHeight(self.count() * 42 + 4)
        self.queue = cycle(self.cards)
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.refresh_frame)

    def mimeData(self, items):
        mime = QMimeData()
        if items:
            mime.setData(ROOM_MIME, items[0].data(Qt.UserRole).encode('utf-8'))
        return mime

    def mark_placements(self, mapping):
        numbers = {rid: n for n, rid in mapping.items()}
        for rid, (_, name, item) in self.cards.items():
            item.setText(f'{name} · {numbers[rid]:02}' if rid in numbers else name)

    def set_preview(self, rid, pixmap):
        _, name, item = self.cards[rid]
        small = pixmap.scaled(256, 144, Qt.KeepAspectRatio) if pixmap.width() > 256 or pixmap.height() > 144 else pixmap
        item.setIcon(QIcon(small))
        self.canvas.room_previews[rid] = (name, small)
        if rid in self.canvas.placements.values():
            self.canvas.update()

    def refresh_frame(self):
        # At most one async readback at a time across the wall. Never wait in the UI thread.
        if self.frame is not None:
            rid, future = self.frame
            if not future.done():
                return
            self.frame = None
            if not future.cancelled() and future.exception() is None:
                data = future.result()
                if data and data.get('format') == 'bgr0':
                    width, height, stride = data['w'], data['h'], data['stride']
                    if width > 0 and height > 0 and stride >= width*4 and len(data['data']) >= height*stride:
                        image = QImage(data['data'], width, height, stride, QImage.Format_RGB32)
                        small = image.scaled(256, 144, Qt.KeepAspectRatio, Qt.FastTransformation)
                        self.set_preview(rid, QPixmap.fromImage(small))
        rid = next(self.queue, None)
        if rid is not None:
            tile = self.cards[rid][0]
            player = self.host.players.get(tile)
            if player is not None and str(tile.room.get('room_id') or '') == rid:
                future = player.request_video_frame()
                if future is not None:
                    self.frame = (rid, future)

    def showEvent(self, event):
        super().showEvent(event)
        if self.cards:
            self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        self.frame = None
        super().hideEvent(event)
