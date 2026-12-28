"""Room/session checked wall commands and plugin-owned tile decorations."""
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QLabel, QMessageBox, QVBoxLayout
from shiboken6 import isValid

from .plugin_replay import replay


class Decoration(QLabel):
    def __init__(self, tile, remove):
        super().__init__(tile)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setTextFormat(Qt.PlainText)
        self.setAlignment(Qt.AlignTop | Qt.AlignRight)
        self.setGeometry(tile.rect())
        tile.installEventFilter(self)
        self.timeout = QTimer(self, singleShot=True)
        self.timeout.timeout.connect(remove)
        if hasattr(tile, 'roomChanged'):
            tile.roomChanged.connect(remove)
        self.destroyed.connect(remove)

    def eventFilter(self, tile, event):
        if event.type() == QEvent.Resize:
            self.setGeometry(tile.rect())
        return False


class PluginWall:
    def __init__(self, context):
        self.context = context
        self._overlays = {}

    def _host(self):
        host = self.context._require_gui()
        if not hasattr(host, 'wall') or getattr(host, '_closing', False):
            raise RuntimeError('Wall unavailable')
        return host

    @staticmethod
    def _row(host, tile):
        player = host.players.get(tile)
        return dict(source_id=str(id(tile)), room_id=str(tile.room.get('room_id') or ''),
                    session_id=getattr(player, 'play_session', ''), rect=tile.geometry().getRect(),
                    visible=tile.isVisible(), fullscreen=tile is host._fullscreen_tile,
                    state=getattr(player, 'state', 'stopped'), muted=getattr(tile, 'muted', False),
                    channel=getattr(tile, 'audio_channel', None))

    def snapshot(self):
        host = self._host()
        return dict(layout_id=host.wall.layout_id, size=host.wall.size().toTuple(),
                    tiles=tuple(self._row(host, tile) for tile in host.wall.tiles))

    def find(self, room_id):
        return next((row for row in self.snapshot()['tiles']
                     if row['room_id'] and row['room_id'] == str(room_id)), None)

    def _resolve(self, row):
        host = self._host()
        for tile in host.wall.tiles:
            if str(id(tile)) == row['source_id']:
                current = self._row(host, tile)
                if current['room_id'] and all(row[k] == current[k] for k in ('room_id', 'session_id')):
                    return host, tile
        raise RuntimeError('Tile or playback session changed')

    def place(self, room_id):
        host = self._host()
        from .plugin_types import RoomInfo
        from .plugin_rooms import valid_room_id
        resolved = room_id if isinstance(room_id, RoomInfo) else None
        if resolved:
            room_id = resolved.room_id
        if current := self.find(room_id):
            return current
        room = next((item for item in host.sidebar.rooms()
                     if str(item.get('room_id')) == str(room_id)), None)
        if not room and resolved and valid_room_id(self.context.manager, str(room_id)):
            room = resolved.as_dict()
            if str(room['room_id']) != str(room_id):
                raise ValueError('Conflicting room id')
        if not room:
            raise ValueError('Unknown room')
        host.add_to_wall(room, empty_only=True)
        return self.find(room_id)

    @staticmethod
    def _check_capture(host, tile):
        session = host.recorder.sessions.get(tile)
        if tile in host._pending_capture or session and (session.recording or session.stopping):
            raise RuntimeError('Recording or capture in progress')

    def control(self, row, action):
        host, tile = self._resolve(row)
        if action == 'focus':
            host._on_tile_clicked(tile.room)
            return True
        if action not in ('play', 'stop', 'reconnect', 'remove'):
            raise ValueError('Unknown wall action')
        if action == 'play' and tile in host.players:
            return False
        self._check_capture(host, tile)
        if action == 'remove':
            if QMessageBox.question(host, self.context.name, f"从画面墙移除 {row['room_id']}？",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return False
            host, tile = self._resolve(row)
            self._check_capture(host, tile)
            host._clear_tile_room(tile)
            host._refresh_meta()
            host.plugins.emit('tile.removed', tile=tile, room={'room_id': row['room_id']})
        elif action == 'stop':
            host._stop_tile(tile)
        else:
            host.start_tile(tile)
        return True

    def replay(self, row, action='status', **options):
        host, tile = self._resolve(row)
        return replay(host, tile, action, **options)

    def highlight(self, row, *, color='#FFB340', duration_ms=3000):
        self._decorate(row, 'highlight', '', color, duration_ms)

    def badge(self, row, text, *, color='#FFB340', duration_ms=3000):
        self._decorate(row, 'badge', str(text), color, duration_ms)

    def overlay(self, row, text, *, color='#FFFFFF', duration_ms=3000):
        self._decorate(row, 'overlay', str(text), color, duration_ms)

    def _decorate(self, row, key, text, color, duration_ms):
        _, tile = self._resolve(row)
        if type(duration_ms) is not int or not QColor.isValidColorName(color) or not 0 <= duration_ms <= 60000:
            raise ValueError('Invalid color or duration')
        identity = (id(tile), key)
        self._remove(identity)
        if duration_ms == 0:
            return
        label = Decoration(tile, lambda: self._remove(identity, label))
        self._overlays[identity] = label
        color = QColor(color).name()
        if key == 'highlight':
            label.setStyleSheet(f'background: transparent; border: 3px solid {color};')
        else:
            label.setStyleSheet('background: transparent;')
            body = QLabel(label)
            body.setTextFormat(Qt.PlainText)
            body.setText(text)
            body.setWordWrap(True)
            body.setAlignment(Qt.AlignCenter)
            body.setStyleSheet(f'background: rgba(16, 20, 28, 215); color: {color};'
                               'border-radius: 6px; padding: 4px 9px; font-weight: bold;')
            layout = QVBoxLayout(label)
            layout.setContentsMargins(12, 12, 12, 12)
            layout.addWidget(body, 0, Qt.AlignTop | (Qt.AlignHCenter if key == 'overlay' else Qt.AlignRight))
        label.show()
        label.raise_()
        label.timeout.start(duration_ms)

    def _remove(self, key, label=None):
        current = self._overlays.get(key)
        if current is not None and (label is None or current is label):
            self._overlays.pop(key)
            if isValid(current):
                current.hide()
                current.deleteLater()

    def close(self):
        for key in tuple(self._overlays):
            self._remove(key)
