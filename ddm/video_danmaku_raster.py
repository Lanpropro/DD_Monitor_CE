"""video danmaku raster; VideoDanmaku retains comment state, timers and Qt ownership."""
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QRect, QRectF, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetricsF, QImage, QPainter, QPen, QPixmap, QRegion
from PySide6.QtWidgets import QApplication, QPushButton, QWidget
from .danmaku_content import has_unicode_emoji, uses_emoji_scale
from .danmaku_raster import CommentRaster, CommentRasterJob


def _repaint_pool():
    # Avoid nine simultaneous batches competing with the GUI for the GIL.
    app = QCoreApplication.instance()
    pool = getattr(app, '_danmaku_repaint_pool', None)
    if pool is None:
        pool = app._danmaku_repaint_pool = QThreadPool(app)
        pool.setMaxThreadCount(1)
        app.aboutToQuit.connect(pool.clear)
        app.aboutToQuit.connect(pool.waitForDone)
    return pool


def _warn_missing_outline(renderer):
    if not renderer.outline_unavailable:
        return
    app = QApplication.instance()
    if getattr(app, '_danmaku_outline_warned', False):
        return
    for window in app.topLevelWidgets():
        notify = getattr(window, '_show_notice', None)
        if notify is not None:
            app._danmaku_outline_warned = True
            notify('无法加载弹幕描边组件（cv2 或 NumPy），已临时关闭描边。修复依赖并重启后将恢复原设置。', kind='warning')
            break


class VideoDanmakuRaster:
    def __init__(self, host):
        self.host = host
        self.motion_flush_timer = None
        self.pending_motion_damage = None
        self.joined_motion_updates = 0
        self.standalone_motion_updates = 0

    def enable_motion_coalescing(self):
        if self.motion_flush_timer is None:
            self.motion_flush_timer = QTimer(self.host)
            self.motion_flush_timer.setSingleShot(True)
            self.motion_flush_timer.setTimerType(Qt.PreciseTimer)
            self.motion_flush_timer.setInterval(4)
            self.motion_flush_timer.timeout.connect(self.flush_motion_update)
        return self.flush_motion_with_video

    def uses_video_motion_updates(self):
        return self.motion_flush_timer is not None and not self.host.native_video

    def queue_motion_update(self, damage):
        if not self.uses_video_motion_updates():
            self.host.update(damage)
            return
        if self.pending_motion_damage is None:
            self.pending_motion_damage = damage
            self.motion_flush_timer.start()
        else:
            self.pending_motion_damage = self.pending_motion_damage.united(damage)

    def flush_motion_with_video(self):
        self.flush_motion_update(joined=True)

    def flush_motion_update(self, *, joined=False):
        damage, self.pending_motion_damage = self.pending_motion_damage, None
        if damage is None:
            return
        if joined:
            self.motion_flush_timer.stop()
            self.joined_motion_updates += 1
        else:
            self.standalone_motion_updates += 1
        self.host.update(damage)

    def ensure_emoticon(self, url: str) -> None:
        host = self.host
        if url not in host._images and len(host.emoticons.pending) < 16:
            host.emoticons.request(url)

    def on_emoticon_loaded(self, url: str, pixmap) -> None:
        host = self.host
        if pixmap.isNull():
            return
        if len(host._images) >= 128 and url not in host._images:
            host._images.pop(next(iter(host._images)))
        host._images[url] = pixmap if isinstance(pixmap, QImage) else pixmap.toImage()
        if any(url == image_url for comment in host.comments for _, image_url in comment.runs):
            host._queue_comment_raster()

    def comment_renderer(self):
        host = self.host
        font = host._font()
        return CommentRaster(font, host.outline_width(),
            host.devicePixelRatioF() * host.TEXT_SAMPLE_SCALE,
            max(128, host.width() * 2), host._images, emoticon_scales=host._emoticon_scales(font, QFontMetricsF(font)))

    def render_content(self, text, color, runs, self_sent=False, *, official=False) -> QPixmap:
        host = self.host
        if not has_unicode_emoji(text) and not any(url in host._images for _, url in runs if url):
            return host._render_text(text, color, self_sent)
        renderer = host._comment_renderer()
        image = renderer._render_content(text, color, runs, self_sent, official=official)
        _warn_missing_outline(renderer)
        return QPixmap.fromImage(image)

    def render_text(self, text, color, self_sent=False) -> QPixmap:
        renderer = self.host._comment_renderer()
        image = renderer._render_text(text, color, self_sent)
        _warn_missing_outline(renderer)
        return QPixmap.fromImage(image)

    def waiting_for_style(self):
        timer = self.host._comment_resize_timer
        return timer.isActive() and timer.interval() > 0

    def queue_comment_raster(self):
        host = self.host
        if host._comment_raster_job is not None:
            return  # The active batch will request the latest geometry when it returns.
        # New arrivals and late image callbacks must not flush a pending style drag.
        comments = () if self.waiting_for_style() else host.comments
        if not comments and not host._pending_comments:
            return
        renderer = host._comment_renderer()
        cached, rows = [], []
        for comment in comments:
            official = uses_emoji_scale(comment.event)
            key = renderer.key(comment.text, comment.color, comment.runs, comment.self_sent, official=official)
            if key == comment.raster_key:
                continue
            if key in comment.rasters:
                cached.append((id(comment), key, comment.rasters[key]))
            else:
                rows.append((id(comment), key, comment.text, QColor(comment.color),
                             tuple(comment.runs), comment.self_sent, official))
        repainting = bool(rows)
        for identifier, (text, color, runs, self_sent, event) in host._pending_comments.items():
            rows.append((identifier, None, text, QColor(color), tuple(runs), self_sent, uses_emoji_scale(event)))
        host._apply_comment_rasters(cached)
        if rows:
            job = host._comment_raster_job = CommentRasterJob(renderer, rows)
            job.signals.finished.connect(host._finish_comment_raster, Qt.QueuedConnection)
            pool = _repaint_pool() if repainting else QThreadPool.globalInstance()
            pool.start(job)

    def finish_comment_raster(self, images):
        host = self.host
        job = host._comment_raster_job
        host._comment_raster_job = None
        _warn_missing_outline(job.renderer)
        if images is None:
            for identifier, *_ in job.rows:
                host._pending_comments.pop(identifier, None)
            return
        host._apply_comment_rasters(images)
        host._queue_comment_raster()

    def apply_comment_rasters(self, images):
        host = self.host
        if not images:
            return
        renderer = host._comment_renderer()
        images = {identifier: (key, image) for identifier, key, image in images}
        if host._quick_animated() and host.timer.isActive():
            host._tick()
        reflowed = False
        lane_height = None
        for comment in host.comments:
            result = images.get(id(comment))
            if result is None or result[0] == comment.raster_key:
                continue
            key, image = result
            if key != renderer.key(comment.text, comment.color, comment.runs, comment.self_sent,
                                   official=uses_emoji_scale(comment.event)):
                continue  # Ignore an old size, changed settings or newly loaded emoticons.
            reflowed = True
            distance = host.width() + comment.image.width() / comment.image.devicePixelRatioF()
            progress = (host.width() - comment.x) / max(1, distance)
            comment.image = QPixmap.fromImage(image)
            comment.raster_key = key
            if len(comment.rasters) == 2 and key not in comment.rasters:
                comment.rasters.pop(next(iter(comment.rasters)))
            comment.rasters[key] = image
            width = comment.image.width() / comment.image.devicePixelRatioF()
            comment.x = host.width() - progress * (host.width() + width)
            comment.speed = (host.width() + width) / 8 * int(host.settings.get('video_danmaku_speed') or 100) / 100
            if host._quick_layer is not None and host._quick_group is not None:
                if lane_height is None:
                    lane_height = host.lane_height()
                host._quick_layer.update(comment.render_id, image, comment.x,
                    comment.lane * lane_height, width,
                    comment.image.height() / comment.image.devicePixelRatioF(), comment.motion_speed)
        if reflowed:
            host._prune_lanes()
        # Results are admitted in arrival order, only with the current font/images.
        # Cleared tokens are absent, so late jobs cannot revive old room messages.
        for identifier, pending in list(host._pending_comments.items()):
            result = images.get(identifier)
            if result is None:
                break
            text, color, runs, self_sent, event = pending
            key, image = result
            if key != renderer.key(text, color, runs, self_sent, official=uses_emoji_scale(event)):
                break
            host._pending_comments.pop(identifier)
            host._admit_comment(image, key, text, color, runs, self_sent, event)
        # A newly admitted comment starts outside the right edge. The motion
        # timer will paint it when it enters; changed existing pixels need an update now.
        if host._quick_layer is None and (reflowed or not self.uses_video_motion_updates()):
            host.update()

    def resize_comments(self, *, redraw=True) -> None:
        host = self.host
        if redraw:
            host._comment_resize_timer.stop()
        if host._quick_animated() and host.timer.isActive():
            host._tick()
        for comment in host.comments:
            old_distance = host._comment_width + comment.image.width() / comment.image.devicePixelRatioF()
            progress = (host._comment_width - comment.x) / max(1, old_distance)
            if redraw:
                official = uses_emoji_scale(comment.event)
                comment.image = host._render_content(comment.text, comment.color, comment.runs,
                                                     comment.self_sent, official=official)
                comment.raster_key = host._comment_renderer().key(
                    comment.text, comment.color, comment.runs, comment.self_sent, official=official)
                comment.rasters = {comment.raster_key: comment.image.toImage()}
            distance = host.width() + comment.image.width() / comment.image.devicePixelRatioF()
            comment.x = host.width() - progress * distance
            comment.speed = distance / 8 * int(host.settings.get("video_danmaku_speed") or 100) / 100
        host._comment_width = host.width()
        host._prune_lanes()
        if host._quick_layer is not None and host._quick_group is not None:
            for comment in host.comments:
                if redraw:
                    host._quick_layer.update(
                        comment.render_id, comment.image.toImage(), comment.x,
                        comment.lane * host.lane_height(),
                        comment.image.width() / comment.image.devicePixelRatioF(),
                        comment.image.height() / comment.image.devicePixelRatioF(), comment.motion_speed)
                else:
                    host._quick_layer.move(comment.render_id, comment.x,
                        comment.lane * host.lane_height(), comment.motion_speed)
        else:
            host.update()
        if redraw and host._pending_comments:
            host._comment_resize_timer.start(0)
