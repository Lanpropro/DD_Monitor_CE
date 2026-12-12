"""Image/video background surface independent of live stream players."""
from pathlib import Path
import time
from PySide6.QtCore import QEvent, QPoint, QRunnable, QRectF, Qt, QThreadPool, QUrl, SIGNAL, Signal, Slot
from PySide6.QtGui import QImage, QPainter, QRegion
from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
from PySide6.QtWidgets import QWidget
from . import theme
from .skin_assets import IMAGES, VIDEOS, asset_file, read_image


class _FrameImage(QRunnable):
    def __init__(self, frame, generation, completed):
        super().__init__()
        self.frame, self.generation, self.completed = frame, generation, completed

    def run(self):
        image = self.frame.toImage()
        try:
            self.completed.emit(self.generation, image)
        except RuntimeError:
            pass  # 关闭窗口后，已销毁的接收者不再接收转换结果。


class BackgroundLayer(QWidget):
    failed = Signal(str)
    frameReady = Signal()
    _converted = Signal(int, QImage)

    def __init__(self, root, window):
        super().__init__(root)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self._window = window
        self.image = None
        self.prepared_image = None
        self.mask = 35
        self.video_enabled = True
        self.path = ''
        self._latest_frame = None
        self._generation = 0
        self._awaiting_paint = False
        self._preview_due = 0.
        self._frame_pending = False
        self._converting_generation = None
        self._frame_pool = QThreadPool(self)
        self._frame_pool.setMaxThreadCount(1)
        self._converted.connect(self._frame_converted)
        self.player = None
        self.error = ''
        root.installEventFilter(self)
        window.installEventFilter(self)
        theme.signals().changed.connect(self._theme_changed)
        self.setGeometry(root.rect())
        self.lower()
        self.hide()

    @Slot(str)
    def _theme_changed(self, _mode):
        self.update()

    def load(self, path, *, video_enabled=True):
        # A gallery selection already decoded the matching image off the GUI thread.
        prepared, self.prepared_image = self.prepared_image, None
        if path == self.path and video_enabled == self.video_enabled:
            return
        self._generation += 1
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())
            self.player.setVideoSink(None)
            if self.sink is not None:
                self.sink.deleteLater()
            self.sink = None
        self.image = None
        self.path = path
        self.video_enabled = video_enabled
        self._latest_frame = None
        self.error = ''
        self._awaiting_paint = False
        if path:
            try:
                asset = asset_file(path)
                if asset.suffix.lower() in IMAGES:
                    self.image = (prepared[1] if prepared is not None and prepared[0] == asset.resolve()
                                  else read_image(asset))
                else:
                    if self.player is None:
                        self.player = QMediaPlayer(self)
                        self.player.setAudioOutput(None)
                        self.player.setLoops(QMediaPlayer.Infinite)
                        self.player.errorOccurred.connect(self._error)
                    self.sink = QVideoSink(self)
                    self.player.setVideoSink(self.sink)
                    # A queued frame from the previous source must not become
                    # the new source's frozen first frame.
                    self.sink.videoFrameChanged.connect(lambda frame, source=self.sink:
                        self._frame(frame) if source is self.sink else None)
                    self.player.setSource(QUrl.fromLocalFile(str(asset)))
            except (OSError, ValueError) as error:
                self.error = str(error)
                self.failed.emit(self.error)
        self.setVisible(bool(path))
        self._visibility()
        self.lower()
        self.update()

    def _frame(self, frame):
        if (self.player is None or self.player.source().isEmpty()
                or Path(self.path).suffix.lower() not in VIDEOS
                or (self.mask == 100 and self.video_enabled)
                or (not self.video_enabled and self.image is not None)
                or not self._window.isVisible() or self._window.isMinimized()
                or self.error or not frame.isValid()):
            return
        if self.video_enabled and self._covered_by_video():
            self._awaiting_paint = False
            if not self.receivers(SIGNAL('frameReady()')):
                self._latest_frame = None
                return
        elif (self._awaiting_paint and self.receivers(SIGNAL('frameReady()'))
              and time.monotonic() >= self._preview_due):
            # An occluded/offscreen window may receive no Paint at all while
            # the settings preview still consumes its video.
            self._awaiting_paint = False
        if self._frame_pending or self._awaiting_paint:
            # A disabled new source freezes its first frame even if an old
            # source is finishing a conversion. Animated sources keep the newest.
            if self.video_enabled or (self._converting_generation != self._generation
                                      and self._latest_frame is None):
                self._latest_frame = self._generation, frame
            return
        self._latest_frame = None
        self._frame_pending = True
        self._converting_generation = self._generation
        self._frame_pool.start(_FrameImage(frame, self._generation, self._converted))

    def _frame_converted(self, generation, image):
        self._frame_pending = False
        if (generation != self._generation or self.error or self.player is None
                or self.player.source().isEmpty()
                or not self._window.isVisible() or self._window.isMinimized()
                or (self.video_enabled and self.mask == 100)):
            self._convert_latest()
            return
        if not image.isNull():
            self.image = image
            if not self.video_enabled:
                self.player.pause()
            if not self._covered_by_video():
                self._awaiting_paint = self.isVisible() and self.video_enabled
                self._preview_due = time.monotonic() + 1 / 30
                self.update()
                refresh = getattr(getattr(self._window, 'wall', None), 'refresh_fitted_video_corners', None)
                if refresh is not None:
                    refresh()
            self.frameReady.emit()
        if not self._awaiting_paint:
            self._convert_latest()

    def _convert_latest(self):
        latest, self._latest_frame = self._latest_frame, None
        if latest is not None and latest[0] == self._generation:
            self._frame(latest[1])

    def _covered_by_video(self):
        """Only the same window's mapped, fullscreen mpv output can hide the entire wallpaper."""
        tile = getattr(getattr(self._window, 'wall', None), 'fullscreen_tile', None)
        if tile is None or tile.window() is not self._window:
            return False
        player = self._window.players.get(tile)
        surface = tile.video
        if (not tile._player_active or not surface.isVisible() or not getattr(player, '_bound_hwnd', 0)
                or player._bound_hwnd != int(surface.internalWinId())):
            return False
        opaque = surface.exposed_player_rect()
        if opaque.isEmpty():
            return False
        area = QRegion(opaque) & surface.visibleRegion()
        mask = surface.mask()
        if not mask.isEmpty():
            area &= mask
        area.translate(self.mapFromGlobal(surface.mapToGlobal(QPoint())))
        return (QRegion(self.rect()) - area).isEmpty()

    def _error(self, _code, message):
        if self.player.source().isEmpty() or Path(self.path).suffix.lower() not in VIDEOS:
            return
        self.player.stop()
        self.image = None
        self.update()
        self.error = '视频背景无法播放：' + message
        self._visibility()
        self.failed.emit(self.error)

    def _visibility(self):
        from .continuous_corners import set_wallpaper_animation
        ready = self.player is not None and not self.player.source().isEmpty() and not self.error
        visible = self._window.isVisible() and not self._window.isMinimized()
        animated = bool(ready and visible and self.video_enabled and self.mask < 100)
        set_wallpaper_animation(self._window, animated)
        if not ready:
            return
        needs_frame = not self.video_enabled and self.image is None
        if animated or (visible and needs_frame):
            self.player.play()
        else:
            self.player.pause()

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() == QEvent.Resize:
            self.setGeometry(watched.rect())
        if watched is self._window and event.type() in (QEvent.Show, QEvent.Hide, QEvent.WindowStateChange):
            self._visibility()
        return False

    def paint_background(self, painter, exposed):
        exposed = exposed.intersected(self.rect())
        if exposed.isEmpty():
            return
        painter.save()
        painter.setClipRect(exposed, Qt.IntersectClip)
        painter.fillRect(exposed, theme.qcolor(theme.BG))
        if self.mask < 100 and self.image is not None and not self.image.isNull():
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            scale = max(self.width() / self.image.width(), self.height() / self.image.height())
            width, height = self.image.width() * scale, self.image.height() * scale
            painter.drawImage(QRectF((self.width()-width)/2, (self.height()-height)/2, width, height), self.image)
            veil = theme.qcolor(theme.BG)
            veil.setAlpha(round(255 * self.mask / 100))
            painter.fillRect(exposed, veil)
        painter.restore()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            self.paint_background(painter, event.rect())
        if self._awaiting_paint:
            self._awaiting_paint = False
            self._convert_latest()
