"""Transient room sources and previews for the wall drawing session."""
from itertools import cycle

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRectF, QSizeF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .pip_geometry import video_aspect
from .free_layout import SIZE
from .ui import ActionButton


ROOM_MIME = 'application/x-ddm-free-layout-room'


class WallMap(QWidget):
    def __init__(self, preview):
        super().__init__(preview)
        self.preview = preview
        self.press = None
        self.setAccessibleName('原画面墙，可拖出单路直播')
        self.setToolTip('按住一个直播画面，拖到画板上')
        self.setMouseTracking(True)

    def cells(self):
        size = QSizeF(self.preview.aspect, 1).scaled(self.size().toSizeF(), Qt.KeepAspectRatio)
        board = QRectF(QPointF(), size)
        board.moveCenter(QRectF(self.rect()).center())
        for pane in self.preview.panes:
            if pane.kind == '画面':
                l, t, r, b = pane.box
                yield self.preview.rooms.get(pane.number), QRectF(
                    board.left()+l*board.width()/SIZE, board.top()+t*board.height()/SIZE,
                    (r-l)*board.width()/SIZE, (b-t)*board.height()/SIZE)

    def room_at(self, pos):
        return next((rid for rid, rect in self.cells() if rect.contains(pos)), None)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('#192127'))
        for rid, area in self.cells():
            rect = area.adjusted(1, 1, -1, -1)
            name, pix = self.preview.canvas.room_previews.get(rid, ('', None))
            painter.fillRect(rect, QColor('#334853' if rid else '#293037'))
            if pix is not None:
                size = pix.size().toSizeF().scaled(rect.size(), Qt.KeepAspectRatio)
                image = QRectF(QPointF(), size)
                image.moveCenter(rect.center())
                painter.drawPixmap(image, pix, QRectF(pix.rect()))
            if name and rect.height() >= 20 and rect.width() >= 36:
                label = rect.adjusted(0, max(0, rect.height()-19), 0, 0)
                painter.fillRect(label, QColor(18, 23, 30, 190))
                painter.setPen(Qt.white)
                painter.drawText(label.adjusted(3, 0, -2, 0), Qt.AlignVCenter,
                                 painter.fontMetrics().elidedText(name, Qt.ElideRight, max(1, int(label.width())-5)))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and (rid := self.room_at(event.position())):
            self.press = (rid, event.position().toPoint())

    def mouseReleaseEvent(self, event):
        self.press = None

    def mouseMoveEvent(self, event):
        self.setCursor(Qt.OpenHandCursor if self.room_at(event.position()) else Qt.ArrowCursor)
        if self.press and event.buttons() & Qt.LeftButton:
            rid, start = self.press
            if (event.position().toPoint() - start).manhattanLength() >= QApplication.startDragDistance():
                self.press = None
                mime = QMimeData()
                mime.setData(ROOM_MIME, rid.encode())
                pix = self.preview.canvas.room_previews[rid][1]
                if pix is None:
                    rect = next(rect for key, rect in self.cells() if key == rid)
                    pix = self.grab(rect.toAlignedRect())
                self.preview.host.sidebar.drag_session.start(self, mime,
                    pix.scaled(96, 64, Qt.KeepAspectRatio), QPoint(6, 6), event.globalPosition().toPoint())


class WallRoomCards(QFrame):
    def __init__(self, host, canvas, panes, rooms):
        super().__init__(canvas, objectName='PluginCard')
        self.host = host
        self.canvas = canvas
        self.panes = panes
        self.rooms = rooms
        self.tiles = {}
        self.frame = None
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 4, 6, 6)
        box.setSpacing(2)
        header = QHBoxLayout()
        header.addWidget(QLabel('原墙预览'), 1)
        self.use_layout = ActionButton('沿用原墙排布')
        self.use_layout.setAutoDefault(False)
        header.addWidget(self.use_layout)
        box.addLayout(header)
        self.map = WallMap(self)
        box.addWidget(self.map, 1)
        area = host.wall._corner_area()
        self.aspect = max(1, area.width()) / max(1, area.height())
        canvas.installEventFilter(self)
        for tile in host.wall.tiles:
            rid = str(tile.room.get('room_id') or '')
            if not rid:
                continue
            name = str(tile.room.get('uname') or rid)
            self.tiles[rid] = tile
            cover = tile.room.get('cover')
            canvas.room_previews[rid] = (name, None)
            if isinstance(cover, QPixmap) and not cover.isNull():
                self.set_preview(rid, cover)
        self.queue = cycle(self.tiles)
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.refresh_frame)

    def eventFilter(self, watched, event):
        if watched is self.canvas and event.type() in (QEvent.Show, QEvent.Resize):
            area = self.canvas.contentsRect()
            width = min(max(185, area.width() // 4), 288, area.width())
            height = min(round(width / self.aspect), max(48, area.height() // 4)) + self.use_layout.sizeHint().height() + 12
            self.setGeometry(6, max(0, area.height() - height - 6), width, height)
        return super().eventFilter(watched, event)

    def room_info(self, rid):
        """Resolve one drag. Only the existing stream can supply a measured display aspect."""
        tile = self.tiles.get(rid)
        if tile is not None and str(tile.room.get('room_id') or '') == rid:
            name, cover = self.canvas.room_previews[rid]
            return name, cover, video_aspect(self.host.players.get(tile))
        room = next((r for r in self.host.sidebar.rooms() if str(r['room_id']) == rid), None)
        if room is not None:
            cover = room.get('cover')
            return str(room.get('uname') or rid), cover if isinstance(cover, QPixmap) else None, None
        return None

    def set_preview(self, rid, pixmap):
        name = self.canvas.room_previews[rid][0]
        small = pixmap.scaled(256, 144, Qt.KeepAspectRatio) if pixmap.width() > 256 or pixmap.height() > 144 else pixmap
        self.canvas.room_previews[rid] = (name, small)
        if self.isVisible():
            self.map.update()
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
        if rid is not None and (rid in self.canvas.placements.values() or self.isVisible()):
            tile = self.tiles[rid]
            player = self.host.players.get(tile)
            if player is not None and str(tile.room.get('room_id') or '') == rid:
                future = player.request_video_frame()
                if future is not None:
                    self.frame = (rid, future)
