"""Image/video background surface independent of live stream players."""
from math import ceil
from pathlib import Path
import time
from PySide6.QtCore import QEvent, QPoint, QRunnable, QRectF, Qt, QThreadPool, QTimer, QUrl, SIGNAL, Signal, Slot
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QRegion
from PySide6.QtWidgets import QWidget
from . import theme
from .skin_video_load import WallpaperLoad
from .skin_assets import IMAGES, VIDEOS, asset_file, read_image


def _draw_image(painter, exposed, image, size, mask, color):
    painter.fillRect(exposed, color)
    if mask == 100 or image is None or image.isNull():
        return
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    scale = max(size.width() / image.width(), size.height() / image.height())
    width, height = image.width() * scale, image.height() * scale
    painter.drawImage(QRectF((size.width()-width)/2, (size.height()-height)/2, width, height), image)
    if mask:
        veil = color.toRgb()
        veil.setAlpha(round(255 * mask / 100))
        painter.fillRect(exposed, veil)


class _FrameImage(QRunnable):
    def __init__(self, frame, generation, completed, target):
        super().__init__()
        self.frame, self.generation, self.completed = frame, generation, completed
        self.target = target

    def run(self):
        image = self.frame.toImage()
        prepared = None
        if self.target and not image.isNull():
            (size, dpr, mask, color), region, scale = self.target
            dpr *= scale
            prepared = QImage(size * dpr, QImage.Format_RGB32)
            if not prepared.isNull():
                prepared.setDevicePixelRatio(dpr)
                if scale < 1:
                    prepared.fill(color)  # Fractional clip edges can share an output pixel.
                with QPainter(prepared) as painter:
                    painter.setClipRegion(region)
                    _draw_image(painter, region.boundingRect(), image, size, mask, color)
            else:
                prepared = None
        try:
            self.completed.emit(self.generation, image, self.target, prepared)
        except RuntimeError:
            pass  # 关闭窗口后，已销毁的接收者不再接收转换结果。


class BackgroundLayer(QWidget):
    failed = Signal(str)
    frameReady = Signal()
    gpuFallback = Signal()
    _converted = Signal(int, QImage, object, object)

    def __init__(self, root, window):
        super().__init__(root)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self._window = window
        self._load = WallpaperLoad(self)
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
        self._prepared = self._prepared_for = None
        self._last_frame = self._pause_until = self._scroll_until = self._drag_until = 0.
        self._settings_open = False
        self._frame_timer = QTimer(self, singleShot=True, timerType=Qt.PreciseTimer)
        self._frame_timer.timeout.connect(self._resume_frame)
        self._yield_until = 0.
        scroll = getattr(getattr(window, 'sidebar', None), 'scroll', None)
        if scroll is not None:
            for bar in (scroll.verticalScrollBar(), scroll.horizontalScrollBar()):
                bar.valueChanged.connect(self._scrolling)
        wall = getattr(window, 'wall', None)
        if wall is not None:
            for name in ('layoutChanged', 'layoutRatiosChanged', 'cornerRatiosChanged'):
                signal = getattr(wall, name, None)
                if signal is not None:
                    signal.connect(self._layout_changed)
        self.player = None
        self.gpu = None
        self.video_mode = 'compat'
        self.gpu_error = ''
        self.error = ''
        root.installEventFilter(self)
        window.installEventFilter(self)
        theme.signals().changed.connect(self._theme_changed)
        self.setGeometry(root.rect())
        self.lower()
        self.hide()

    @Slot(str)
    def _theme_changed(self, _mode):
        if self.gpu:
            self.gpu.sync()
        self.update()

    def load(self, path, *, video_enabled=True, video_mode='compat'):
        # A gallery selection already decoded the matching image off the GUI thread.
        prepared, self.prepared_image = self.prepared_image, None
        if path == self.path and video_enabled == self.video_enabled and video_mode == self.video_mode:
            return
        self.stop_rendering()
        self.video_mode = video_mode
        self.gpu_error = ''
        self._generation += 1
        self._frame_timer.stop()
        self._last_frame = self._pause_until = self._yield_until = 0.
        self._prepared = self._prepared_for = None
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
                    from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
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
                    self._video_source = QUrl.fromLocalFile(str(asset))
                    self.player.setSource(self._video_source)
            except (OSError, ValueError) as error:
                self.error = str(error)
                self.failed.emit(self.error)
        self.setVisible(bool(path))
        self._visibility()
        self.lower()
        self.update()

    def stop_rendering(self):
        self._load.set_active(False)
        gpu, self.gpu = self.gpu, None
        if gpu is not None:
            gpu.close_player()

    def fallback(self, error):
        self.stop_rendering()
        self.gpu_error = str(error) or type(error).__name__
        self.player.setSource(self._video_source)
        self._visibility()
        self.gpuFallback.emit()

    def _start_gpu(self):
        from .skin_video_gpu import VideoWallpaper
        # Keep the first frame for previews and areas outside the native surface.
        self._latest_frame = None
        self.player.stop()
        self.player.setSource(QUrl())
        self.gpu = VideoWallpaper(self)
        try:
            self.gpu.start(self._video_source.toLocalFile(), self.video_mode)
        except (OSError, RuntimeError, ValueError, ImportError) as error:
            self.fallback(error)

    def _load_pause_changed(self):
        if self._load.paused:
            self._frame_timer.stop()
            self._latest_frame = None
            self._awaiting_paint = False
            self.player.pause()
        else:
            self.player.play()

    def _scrolling(self):
        self._scroll_until = time.perf_counter() + .3

    def _layout_changed(self):
        self._drag_until = time.perf_counter() + .3

    def _frame_rate(self, now):
        window = self._window
        client = getattr(window, '_settings_process', None)
        opened = (getattr(window, '_local_settings_dialog', None) is not None
                  or (client is not None and (client.visible or client.pending is not None)))
        if opened != self._settings_open or getattr(window, '_interactive_resize', False):
            self._settings_open = opened
            self._pause_until = now + .3
        if now < self._pause_until:
            return 0
        sidebar = getattr(window, 'sidebar', None)
        session = getattr(sidebar, 'drag_session', None)
        pages = getattr(getattr(sidebar, 'workspace_controls', None), 'pages', None)
        canvas = getattr(pages.active[1], 'canvas', None) if pages and pages.active else None
        wall = getattr(window, 'wall', None)
        if ((session is not None and session.active) or getattr(wall, '_border_drag', None) is not None
                or getattr(canvas, 'drag', None) is not None):
            self._drag_until = now + .3
        limit = self._load.rates[self._load.level]
        if now < self._drag_until:
            return min(limit, 10)
        return min(limit, 15) if now < self._scroll_until else limit

    def _target(self):
        return self.size(), self.devicePixelRatioF(), self.mask, theme.qcolor(theme.BG)

    def _frame(self, frame):
        if (self._load.paused or self.player is None or self.player.source().isEmpty()
                or Path(self.path).suffix.lower() not in VIDEOS
                or (self.mask == 100 and self.video_enabled)
                or (not self.video_enabled and self.image is not None)
                or not self._window.isVisible() or self._window.isMinimized()
                or self.error or not frame.isValid()):
            return
        if not self.video_enabled:
            # Hold the first delivered frame even when the worker is still busy.
            self.player.pause()
        covered = self.video_enabled and self._covered_by_video()
        if covered:
            self._awaiting_paint = False
            if not self.receivers(SIGNAL('frameReady()')):
                self._latest_frame = None
                return
        elif (self._awaiting_paint and self.receivers(SIGNAL('frameReady()'))
              and time.perf_counter() >= self._preview_due):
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
        now = time.perf_counter()
        if self.video_enabled and self.image is not None:
            rate = self._frame_rate(now)
            due = max(self._yield_until, self._last_frame + 1 / rate) if rate else self._pause_until
            if now < due:
                self._latest_frame = self._generation, frame
                if not self._frame_timer.isActive():
                    self._frame_timer.start(ceil((due - now) * 1000))
                return
        self._frame_timer.stop()
        self._last_frame = now
        self._latest_frame = None
        target = None
        if (self.video_enabled and not covered and
                (self.video_mode == 'compat' or self.gpu_error or QGuiApplication.platformName() != 'windows')):
            # Take the Qt visibility snapshot on the GUI thread. Transparent
            # controls and mask cutouts still need the wallpaper underneath.
            region = self.visibleRegion()
            if not region.isEmpty():
                target = self._target(), region, self._load.scales[self._load.level]
            elif self.isVisible() and self.image is not None and not self.receivers(SIGNAL('frameReady()')):
                return
        self._frame_pending = True
        self._converting_generation = self._generation
        self._frame_pool.start(_FrameImage(frame, self._generation, self._converted, target))

    def _frame_converted(self, generation, image, target, prepared):
        self._frame_pending = False
        if (generation != self._generation or self._load.paused or self.error or self.player is None
                or self.player.source().isEmpty()
                or not self._window.isVisible() or self._window.isMinimized()
                or (self.video_enabled and self.mask == 100)):
            self._convert_latest()
            return
        if not image.isNull():
            self.image = image
            self._prepared_for, self._prepared = target, prepared
            # Layout may have changed while the worker was composing.
            region = QRegion() if self._covered_by_video() else self.visibleRegion()
            if not region.isEmpty():
                self._awaiting_paint = self.video_enabled
                self._preview_due = time.perf_counter() + 1 / 30
                self.update(region)
                refresh = getattr(getattr(self._window, 'wall', None), 'refresh_fitted_video_corners', None)
                if refresh is not None:
                    refresh()
            if (self.video_enabled and self.video_mode in ('eco', 'smooth') and not self.gpu_error
                    and QGuiApplication.platformName() == 'windows'):
                self._start_gpu()
            self.frameReady.emit()
        elif not self.video_enabled:
            self._visibility()  # A failed conversion needs another frame.
        if not self._awaiting_paint:
            self._convert_latest()

    def _resume_frame(self):
        if self._awaiting_paint:
            # The parent and translucent children finish painting after this layer.
            # Give input a turn before starting another frame.
            self._awaiting_paint = False
            self._yield_until = time.perf_counter() + .008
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
        self._prepared = self._prepared_for = None
        self.update()
        self.error = '视频背景无法播放：' + message
        self._visibility()
        self.failed.emit(self.error)

    def _visibility(self):
        from .continuous_corners import set_wallpaper_animation
        if self.gpu:
            self.gpu.sync()
            return
        ready = self.player is not None and not self.player.source().isEmpty() and not self.error
        visible = self._window.isVisible() and not self._window.isMinimized()
        animated = bool(ready and visible and self.video_enabled and self.mask < 100)
        self._load.set_active(animated and (self.video_mode == 'compat' or bool(self.gpu_error)
                                           or QGuiApplication.platformName() != 'windows'))
        set_wallpaper_animation(self._window, animated)
        if not ready:
            return
        needs_frame = not self.video_enabled and self.image is None
        if (animated and not self._load.paused) or (visible and needs_frame):
            self.player.play()
        else:
            self.player.pause()

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() == QEvent.Resize:
            self.setGeometry(watched.rect())
            if self._prepared is not None:
                self._pause_until = time.perf_counter() + .3
        if watched is self._window and event.type() in (QEvent.Show, QEvent.Hide, QEvent.WindowStateChange):
            self._visibility()
        return False

    def paint_background(self, painter, exposed, region=None):
        exposed = exposed.intersected(self.rect())
        if exposed.isEmpty():
            return
        painter.save()
        painter.setClipRect(exposed, Qt.IntersectClip)
        # A moved player or an independent corner paint can expose pixels
        # outside the worker's clip. Draw those requests from the original.
        if (self._prepared is not None and self._prepared_for[0] == self._target()
                and ((region if region is not None else QRegion(exposed)) - self._prepared_for[1]).isEmpty()):
            if self._prepared_for[2] < 1:
                painter.drawImage(QRectF(self.rect()), self._prepared)
            else:
                painter.drawImage(QPoint(), self._prepared)
        else:
            _draw_image(painter, exposed, self.image, self.size(), self.mask, theme.qcolor(theme.BG))
        painter.restore()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            self.paint_background(painter, event.rect(), event.region())
        if self._awaiting_paint:
            self._frame_timer.start(0)
