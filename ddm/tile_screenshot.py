"""Save the current mpv video frame from a tile."""
from concurrent.futures import CancelledError
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QObject, QPoint, QStandardPaths, Signal, Slot
from PySide6.QtWidgets import QToolTip


def screenshot_directory(configured=''):
    if configured:
        return Path(configured)
    pictures = QStandardPaths.writableLocation(QStandardPaths.PicturesLocation)
    return (Path(pictures) if pictures else Path.home() / 'Pictures') / 'DD 监控室 CE'


class TileScreenshot(QObject):
    finished = Signal(str, str, dict)

    def __init__(self, tile, players, settings, notices):
        super().__init__(tile)
        self.tile = tile
        self.players = players
        self.settings = settings
        self.notices = notices
        self.finished.connect(self.notify)

    def playing_core(self):
        player = self.players.get(self.tile)
        if player is not None and self.tile._player_active and self.tile._replay_view is None:
            return player.player
        return None

    def capture(self):
        core = self.playing_core()
        if core is None:
            return
        room = dict(self.tile.room)
        directory = screenshot_directory(self.settings.get('screenshot_dir'))
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        path = directory / f'{stamp}-{uuid4().hex[:8]}.png'
        try:
            directory.mkdir(parents=True, exist_ok=True)
            future = core.command_async('screenshot-to-file', str(path), 'video')
        except (OSError, RuntimeError, ValueError):
            self.notify('截图失败，请检查保存目录或当前画面。', '', room)
            return
        future.add_done_callback(lambda result: self._complete(result, path, room))

    def _complete(self, future, path, room):
        try:
            saved = future.exception() is None and path.is_file()
        except (CancelledError, OSError):
            saved = False
        try:
            if saved:
                self.finished.emit('', str(path), room)
            else:
                self.finished.emit('截图失败，未能保存当前画面。', '', room)
        except RuntimeError:
            # The tile may have been closed while mpv was saving the frame.
            pass

    @Slot(str, str, dict)
    def notify(self, message, path, room):
        if path:
            message = self.notices.screenshot_saved(room, path)
        else:
            self.notices.show_notice(message, kind='warning')
        if message and self.tile.property('pictureInPicture') and self.tile.isVisible():
            QToolTip.showText(self.tile.mapToGlobal(QPoint(12, 32)), message, self.tile)
