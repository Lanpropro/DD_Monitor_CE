"""Save the current mpv video frame from a tile."""
from concurrent.futures import CancelledError
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QIODevice, QObject, QPoint, QSaveFile, QStandardPaths, QThreadPool, Signal, Slot
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QToolTip


def screenshot_directory(configured=''):
    if configured:
        return Path(configured)
    pictures = QStandardPaths.writableLocation(QStandardPaths.PicturesLocation)
    return (Path(pictures) if pictures else Path.home() / 'Pictures') / 'DD 监控室 CE'


def _frame_image(frame):
    if not frame or frame.get('format') != 'bgr0':
        return QImage()
    width, height, stride = frame['w'], frame['h'], frame['stride']
    data = frame['data']
    if width <= 0 or height <= 0 or stride < 4 * width or len(data) < stride * height:
        return QImage()
    # Own the pixels beyond the mpv callback and discard the unused alpha byte.
    return QImage(data, width, height, stride, QImage.Format_RGB32).convertToFormat(QImage.Format_RGB888)


class TileScreenshot(QObject):
    frame_ready = Signal(QImage, str, dict)
    finished = Signal(str, str, dict, object)

    def __init__(self, tile, players, settings, notices):
        super().__init__(tile)
        self.tile = tile
        self.players = players
        self.settings = settings
        self.notices = notices
        self.frame_ready.connect(self._copy)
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
        copying = self.settings.get('screenshot_clipboard') is True
        path = None
        if not copying or self.settings.get('screenshot_save_file') is not False:
            directory = screenshot_directory(self.settings.get('screenshot_dir'))
            stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
            path = directory / f'{stamp}-{uuid4().hex[:8]}.png'
        if copying:
            future = self.players[self.tile].request_video_frame()
            if future is None:
                self.notify('截图失败，请检查当前画面。', '', room)
            else:
                future.add_done_callback(lambda result: self._frame(result, path, room))
            return
        try:
            directory.mkdir(parents=True, exist_ok=True)
            future = core.command_async('screenshot-to-file', str(path), 'video')
        except (OSError, RuntimeError, ValueError):
            self.notify('截图失败，请检查保存目录或当前画面。', '', room)
            return
        future.add_done_callback(lambda result: self._complete(result, path, room))

    def _frame(self, future, path, room):
        try:
            image = _frame_image(future.result())
        except (CancelledError, KeyError, OSError, RuntimeError, TypeError, ValueError):
            image = QImage()
        try:
            self.frame_ready.emit(image, str(path) if path else '', room)
        except RuntimeError:
            pass  # The tile was closed during capture.

    @Slot(QImage, str, dict)
    def _copy(self, image, path, room):
        if image.isNull():
            self.finished.emit('截图失败，请检查当前画面。', '', room, None)
            return
        clipboard = QApplication.clipboard()
        try:
            clipboard.setImage(image)
            copied = QApplication.platformName() != 'windows' or clipboard.ownsClipboard()
        except RuntimeError:
            copied = False
        if path:
            QThreadPool.globalInstance().start(lambda: self._save(image, path, room, copied))
        else:
            self.finished.emit('' if copied else '复制截图到剪贴板失败。', '', room, copied)

    def _save(self, image, path, room, copied):
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            output = QSaveFile(path)
            saved = output.open(QIODevice.WriteOnly) and image.save(output, 'PNG') and output.commit()
        except OSError:
            saved = False
        try:
            if saved:
                self.finished.emit('', path, room, copied)
            else:
                message = '截图已复制到剪贴板，但文件保存失败。' if copied else '截图复制和保存均失败。'
                self.finished.emit(message, '', room, copied)
        except RuntimeError:
            pass  # The tile was closed while encoding the PNG.

    def _complete(self, future, path, room):
        try:
            saved = future.exception() is None and path.is_file()
        except (CancelledError, OSError):
            saved = False
        try:
            if saved:
                self.finished.emit('', str(path), room, None)
            else:
                self.finished.emit('截图失败，未能保存当前画面。', '', room, None)
        except RuntimeError:
            # The tile may have been closed while mpv was saving the frame.
            pass

    @Slot(str, str, dict, object)
    def notify(self, message, path, room, copied=None):
        if message:
            self.notices.show_notice(message, kind='warning')
        else:
            message = self.notices.screenshot_saved(room, path, copied=copied)
        if message and self.tile.property('pictureInPicture') and self.tile.isVisible():
            QToolTip.showText(self.tile.mapToGlobal(QPoint(12, 32)), message, self.tile)
