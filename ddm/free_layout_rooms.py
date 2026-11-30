"""Transient room sources and previews for the wall drawing session."""
from time import monotonic

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRectF, QSizeF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from .pip_geometry import video_aspect
from .free_layout import SIZE
from . import theme
from .corner_geometry import continuous_path


ROOM_MIME = 'application/x-ddm-free-layout-room'


def paint_room_identity(painter, rect, name, avatar):
    if rect.width() < 104 or rect.height() < 44:
        return
    from .super_chat_avatar import paint_sc_avatar
    painter.save()
    font = QFont(painter.font())
    font.setPixelSize(13)
    font.setBold(True)
    painter.setFont(font)
    nick = painter.fontMetrics().elidedText(name, Qt.ElideRight, int(rect.width() - 51))
    badge = QRectF(rect.x() + 7, rect.y() + 7, painter.fontMetrics().horizontalAdvance(nick) + 37, 26)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(16, 20, 26, 200))
    painter.drawRoundedRect(badge, 13, 13)
    paint_sc_avatar(painter, QRectF(badge.x() + 3, badge.y() + 3, 20, 20), avatar, name)
    painter.setPen(Qt.white)
    painter.drawText(badge.adjusted(28, 0, -5, 0), Qt.AlignVCenter | Qt.AlignLeft, nick)
    painter.restore()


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
            if name and (pix is None or rid == self.hover_room):
                paint_room_identity(painter, rect, name, self.preview.canvas.room_avatars.get(rid))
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
        self.streams = {}
        self.pending = {}
        self.last_request = {}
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
        self.canvas.room_avatars.update({str(item.room['room_id']): item.thumb.face_pixmap()
                                         for item in host.sidebar.items() if item.thumb.face_pixmap() is not None})
        self.timer = QTimer(self, interval=8, timerType=Qt.PreciseTimer)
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

    def wall_player(self, rid):
        tile = self.tiles.get(rid)
        if tile is not None and str(tile.room.get('room_id') or '') == rid:
            return self.host.players.get(tile)
        return None

    def room_info(self, rid):
        tile = self.tiles.get(rid)
        item = next((i for i in self.host.sidebar.items() if str(i.room['room_id']) == rid), None)
        room = tile.room if tile is not None and str(tile.room.get('room_id') or '') == rid else (
            item.room if item is not None else None)
        if room is None:
            return None
        if item is not None and item.thumb.face_pixmap() is not None:
            self.canvas.room_avatars[rid] = item.thumb.face_pixmap()
        elif rid not in self.canvas.room_avatars:
            from .images import load_room_avatar
            self.canvas.room_avatars[rid] = load_room_avatar(rid)
        name, pix = self.canvas.room_previews.get(rid, (room.get('uname') or rid, room.get('cover')))
        self.canvas.room_previews[rid] = (name, pix if isinstance(pix, QPixmap) else None)
        stream = self.streams.get(rid)
        player = self.wall_player(rid) or (stream.player if stream else None)
        return name, self.canvas.room_previews[rid][1], video_aspect(player)

    def sync_sources(self):
        placed = set(self.canvas.placements.values())
        for rid in self.streams.keys() - placed:
            self.streams.pop(rid).close()
            self.pending.pop(rid, None)
            self.last_request.pop(rid, None)
            self.canvas.room_status.pop(rid, None)
            self.canvas.room_previews.pop(rid, None)
        for rid in placed:
            tile = self.tiles.get(rid)
            if rid in self.streams or (tile is not None and str(tile.room.get('room_id') or '') == rid):
                continue
            room = next((r for r in self.host.sidebar.rooms() if str(r['room_id']) == rid), None)
            if room is not None:
                from .free_layout_stream import DrawingStream
                self.room_info(rid)
                stream = DrawingStream(self.host, self.canvas, room)
                self.streams[rid] = stream
                stream.statusChanged.connect(self.set_status)
                stream.start()
        if self.tiles or self.streams:
            if not self.timer.isActive():
                self.timer.start()
        else:
            self.timer.stop()

    def stop(self):
        self.timer.stop()
        self.pending.clear()
        self.last_request.clear()
        for stream in self.streams.values():
            stream.close()
        self.streams.clear()

    def set_status(self, rid, text):
        self.canvas.room_status[rid] = text
        self.canvas.update()

    def set_preview(self, rid, pixmap):
        name = self.canvas.room_previews[rid][0]
        self.canvas.room_previews[rid] = (name, pixmap)
        self.canvas.room_status.pop(rid, None)
        for pane in self.canvas.panes:
            if pane.kind == '画面' and self.canvas.placements.get(pane.number) == rid:
                self.canvas.update(self.canvas.tile_rect(pane.box).toAlignedRect())
        if self.isVisible():
            for key, rect in self.map.cells():
                if key == rid:
                    self.map.update(rect.toAlignedRect())

    def target_sizes(self):
        sizes = {rid: rect.size() for rid, rect in self.map.cells() if rid} if self.isVisible() else {}
        for pane in self.canvas.panes:
            rid = self.canvas.placements.get(pane.number) if pane.kind == '画面' else None
            if rid:
                rect = self.canvas.tile_rect(pane.box)
                sizes[rid] = rect.size().expandedTo(sizes.get(rid, QSizeF()))
        dpr = self.canvas.devicePixelRatioF()
        return {key: (size * dpr).toSize() for key, size in sizes.items()}

    def refresh_frame(self):
        sizes = self.target_sizes()
        for rid, queue in tuple(self.pending.items()):
            frame = None
            while queue and queue[0].done():
                future = queue.pop(0)
                if not future.cancelled() and future.exception() is None:
                    frame = future.result()
            if not queue:
                del self.pending[rid]
            if frame and rid in sizes:
                pix = frame_pixmap(frame, sizes[rid])
                if pix is not None:
                    self.set_preview(rid, pix)
        # Pace each source separately. One slow stream cannot hold up the others.
        now = monotonic()
        playing = {}
        for rid in sizes:
            stream = self.streams.get(rid)
            player = stream.player if stream else self.wall_player(rid)
            if player is not None and player.state in ('connecting', 'buffering', 'playing'):
                playing[rid] = player
        # On a GPU stream readback can take longer than one video frame. Allow
        # two overlapping requests for a small wall, within the same four-transfer budget.
        depth = 2 if len(playing) <= 2 else 1
        total = sum(map(len, self.pending.values()))
        for rid in sorted(playing, key=lambda r: self.last_request.get(r, 0)):
            if total >= 4:
                break
            # Media can deliver its first frame before the player's state poll.
            period = .028 if playing[rid].state == 'playing' else .100
            if len(self.pending.get(rid, ())) >= depth or now - self.last_request.get(rid, 0) < period:
                continue
            future = playing[rid].request_video_frame()
            if future is not None:
                self.pending.setdefault(rid, []).append(future)
                self.last_request[rid] = now
                break  # At most one new transfer per tick across the wall.
        delay = 8 if self.pending or playing else 100
        if self.timer.interval() != delay:
            self.timer.setInterval(delay)


def frame_pixmap(data, size):
    if not data or data.get('format') != 'bgr0' or size.isEmpty():
        return None
    width, height, stride = data['w'], data['h'], data['stride']
    if width <= 0 or height <= 0 or stride < width * 4 or len(data['data']) < height * stride:
        return None
    image = QImage(data['data'], width, height, stride, QImage.Format_RGB32)
    if width > size.width() or height > size.height():
        image = image.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    # mpv supplies padding in the fourth byte. It must not become Qt opacity.
    return QPixmap.fromImage(image.convertToFormat(QImage.Format_RGB888))
