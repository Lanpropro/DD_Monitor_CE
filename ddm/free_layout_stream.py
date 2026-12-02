"""Silent, session-only streams for followed rooms brought onto the drawing board."""
from functools import partial

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QWidget

from .bili import StreamResolver
from .player import TilePlayer


class DrawingStream(QObject):
    statusChanged = Signal(str, str)

    def __init__(self, host, canvas, room):
        super().__init__(canvas)
        self.host = host
        self.room = room
        self.rid = str(room['room_id'])
        self.surface = QWidget(canvas)
        self.surface.resize(160, 90)
        self.surface.hide()
        self.player = None
        self.resolver = None
        self.closed = False

    def start(self):
        platform = self.host.plugins.platform_for(self.rid)
        if not self.rid.isdigit() and (platform is None or platform.playback_mode != 'stream'):
            self.statusChanged.emit(self.rid, '此来源不支持直播流预览')
            return
        if self.room.get('live') in (False, 0):
            self.statusChanged.emit(self.rid, '未开播')
            return
        self.statusChanged.emit(self.rid, '正在连接…')
        worker = StreamResolver(self.rid, int(self.room.get('quality') or 250), self.host,
                                platform=platform, preview=platform is None)
        self.resolver = worker
        worker.resolved.connect(self.resolved)
        worker.failed.connect(self.failed)
        worker.finished.connect(self.finished)
        # The host also drains these threads on shutdown. The editor may close first.
        self.host._resolvers_running.add(worker)
        worker.finished.connect(partial(self.host._resolvers_running.discard, worker))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def finished(self):
        self.resolver = None

    def resolved(self, rid, url, quality, profile, options):
        if self.closed or self.host._closing:
            from .media_sources import discard
            discard(url)
            return
        self.player = TilePlayer(self.surface, self, silent=True)
        self.player.freeze_watch = False
        self.player.stateChanged.connect(self.play_state)
        try:
            self.player.play(url, profile, headers=self.resolver.headers, options=('audio=no',))
        except (OSError, RuntimeError, ValueError):
            self.failed(rid, '预览播放失败')

    def play_state(self, state):
        if not self.closed and state in ('error', 'ended'):
            self.statusChanged.emit(self.rid, '直播预览已中断')

    def failed(self, rid, reason):
        if not self.closed:
            self.statusChanged.emit(self.rid, str(reason) or '暂时无法预览')

    def close(self):
        self.closed = True
        if self.resolver is not None:
            self.resolver.cancel()
        if self.player is not None:
            self.player.release()
        self.surface.deleteLater()
        self.deleteLater()
