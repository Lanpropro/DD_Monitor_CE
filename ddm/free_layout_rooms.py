"""Transient room sources and previews for the wall drawing session."""
from itertools import cycle

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRectF, QSizeF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from .pip_geometry import video_aspect
from .free_layout import SIZE
from . import theme
from .corner_geometry import continuous_path


ROOM_MIME = 'application/x-ddm-free-layout-room'


class WallMap(QWidget):
    def __init__(self, preview):
        super().__init__(preview)
        self.preview = preview
        self.press = None
        self.hover_room = None
        self.setAccessibleName('原画面墙，可拖出单路直播')
        self.setToolTip('按住一个直播画面，拖到画板上')
        self.setMouseTracking(True)

    def cell_rect(self, pane):
        l, t, r, b = pane.box
        size = QSizeF(self.preview.aspect, 1).scaled(self.size().toSizeF(), Qt.KeepAspectRatio)
        x, y = (self.width()-size.width())/2, (self.height()-size.height())/2
        return QRectF(x+l*size.width()/SIZE, y+t*size.height()/SIZE,
                      (r-l)*size.width()/SIZE, (b-t)*size.height()/SIZE)

    def cells(self):
        for pane in self.preview.panes:
            if pane.kind == '画面':
                yield self.preview.rooms.get(pane.number), self.cell_rect(pane)

    def room_at(self, pos):
        return next((rid for rid, rect in self.cells() if rect.contains(pos)), None)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        outline = continuous_path(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), theme.RADIUS_MD)
        painter.setClipPath(outline)
        painter.fillRect(self.rect(), Qt.black)
        for rid, area in self.cells():
            rect = area.adjusted(.5, .5, -.5, -.5)
            name, pix = self.preview.canvas.room_previews.get(rid, ('', None))
            if pix is None:
                painter.fillRect(rect, QColor('#23272c' if rid else '#16181b'))
            if pix is not None:
                size = pix.size().toSizeF().scaled(rect.size(), Qt.KeepAspectRatio)
                image = QRectF(QPointF(), size)
                image.moveCenter(rect.center())
                painter.drawPixmap(image, pix, QRectF(pix.rect()))
            if name and (pix is None or rid == self.hover_room) and rect.height() >= 20 and rect.width() >= 36:
                label = rect.adjusted(0, max(0, rect.height()-19), 0, 0)
                painter.fillRect(label, QColor(18, 23, 30, 190))
                painter.setPen(Qt.white)
                painter.drawText(label.adjusted(3, 0, -2, 0), Qt.AlignVCenter,
                                 painter.fontMetrics().elidedText(name, Qt.ElideRight, max(1, int(label.width())-5)))
        for pane in self.preview.panes:
            if pane.kind == '弹幕':
                rect = self.cell_rect(pane)
                painter.fillRect(rect, QColor(25, 34, 38, 155 if pane.overlay else 255))
                if rect.width() >= 36 and rect.height() >= 20:
                    painter.setPen(QColor('#bdd2ce'))
                    painter.drawText(rect, Qt.AlignCenter, '弹幕')
        painter.setClipping(False)
        painter.setPen(QPen(QColor(255, 255, 255, 60), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(outline)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and (rid := self.room_at(event.position())):
            self.press = (rid, event.position().toPoint())

    def mouseReleaseEvent(self, event):
        self.press = None

    def mouseMoveEvent(self, event):
        room = self.room_at(event.position())
        if self.hover_room != room:
            self.hover_room = room
            self.setCursor(Qt.OpenHandCursor if room else Qt.ArrowCursor)
            self.update()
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

    def leaveEvent(self, event):
        self.hover_room = None
        self.update()
        super().leaveEvent(event)


class WallRoomCards(QWidget):
    def __init__(self, host, canvas, panes, rooms):
        super().__init__(canvas)
        self.host = host
        self.canvas = canvas
        self.panes = panes
        self.rooms = rooms
        self.tiles = {}
        self.frame = None
        self.setAccessibleName('原墙画中画预览')
        self.setFocusPolicy(Qt.TabFocus)
        self.hovered = False
        self.map = WallMap(self)
        from .pip_window import PictureInPictureButton
        self.use_layout = PictureInPictureButton('composition', '沿用原墙排布', self)
        self.dismiss = PictureInPictureButton('close', '收起原墙预览', self)
        self.use_layout.hide()
        self.dismiss.hide()
        QApplication.instance().focusChanged.connect(self.focus_changed)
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
            width = min(max(168, area.width() // 4), 288, max(1, area.width()-16))
            height = min(max(72, area.height() // 4), 216, max(1, area.height()-16))
            size = QSizeF(self.aspect, 1).scaled(QSizeF(width, height), Qt.KeepAspectRatio).toSize()
            size.setWidth(max(min(40, width), size.width()))
            size.setHeight(max(min(40, height), size.height()))
            self.setGeometry(8, area.height() - size.height() - 8, size.width(), size.height())
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        self.map.setGeometry(self.rect())
        self.dismiss.move(self.width()-self.dismiss.width()-8, 8)
        x = self.dismiss.x() - self.use_layout.width() - 4
        if x >= 4:
            self.use_layout.move(x, 8)
        else:
            self.use_layout.move(self.dismiss.x(), 36)
        super().resizeEvent(event)

    def update_controls(self):
        visible = self.hovered or QApplication.focusWidget() in (self, self.use_layout, self.dismiss)
        self.use_layout.setVisible(visible)
        self.dismiss.setVisible(visible)

    def enterEvent(self, event):
        self.hovered = True
        self.update_controls()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovered = False
        self.update_controls()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self.hovered = False
        self.use_layout.hide()
        self.dismiss.hide()
        super().hideEvent(event)

    def focus_changed(self, old, new):
        controls = (self, self.use_layout, self.dismiss)
        if old in controls or new in controls:
            self.update_controls()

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
                        # mpv's fourth byte is padding. Drop it on the thumbnail before Qt composites the corners.
                        self.set_preview(rid, QPixmap.fromImage(small.convertToFormat(QImage.Format_RGB888)))
        rid = next(self.queue, None)
        if rid is not None and (rid in self.canvas.placements.values() or self.isVisible()):
            tile = self.tiles[rid]
            player = self.host.players.get(tile)
            if player is not None and str(tile.room.get('room_id') or '') == rid:
                future = player.request_video_frame()
                if future is not None:
                    self.frame = (rid, future)
