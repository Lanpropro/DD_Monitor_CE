"""Keep the two native video surfaces covered during an unequal wall swap."""
from concurrent.futures import wait

from PySide6.QtCore import QRect, Qt, QTimer
from shiboken6 import isValid

from .badge_surface import BadgeSurface
from .free_layout_rooms import frame_pixmap


class SwapFrame(BadgeSurface):
    _layered_direct_copy = True

    def __init__(self, wall, tile, destination, frame):
        super().__init__(wall)
        self.tile = tile
        self.frame = frame
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setAttribute(Qt.WA_NativeWindow)
        self.setGeometry(destination.video.geometry().translated(destination.pos()))
        self.setMask(destination.video.mask())
        # Upload the complete native layer while hidden. A regular QWidget
        # backing store is still blank when its sibling video HWND moves.
        self._paint_layered()

    def present(self):
        if not getattr(self, '_alpha_uploaded', False):
            self.deleteLater()
            return
        self.show()
        self.raise_()
        QTimer.singleShot(0, self, self.reveal)

    def _layered_render_key(self):
        return self.frame.cacheKey()

    def _render_badge(self, painter):
        painter.fillRect(self.rect(), Qt.black)
        rect = QRect(self.rect())
        rect.setSize(self.frame.size().scaled(self.size(), Qt.KeepAspectRatio))
        rect.moveCenter(self.rect().center())
        painter.drawPixmap(rect, self.frame)

    def reveal(self, retries=10):
        tile = self.tile
        if (not self.isVisible() or not isValid(tile) or not tile.isVisible() or not tile._player_active
                or tile.property('fullscreen') or not tile.geometry().contains(self.geometry().center())):
            self.dismiss()
            return
        # mpv's child HWND follows Qt asynchronously. Its swapchain can still
        # show the small buffer for a few frames after the child has grown.
        video = tile.video
        if retries and not video.exposed_player_rect().contains(video.rect().adjusted(1, 1, -1, -1)):
            QTimer.singleShot(16, self, lambda: self.reveal(retries - 1))
        else:
            QTimer.singleShot(80, self, self.dismiss)

    def dismiss(self):
        self.hide()
        self.deleteLater()


def show_swap_frames(wall, requests):
    # Share one deadline, even if a player stalls. Prepare both layers
    # before showing either one so the same stream doesn't appear twice.
    pending = [f for _, _, f in requests if f is not None and not f.done()]
    if pending:
        wait(pending, timeout=.04)
    covers = []
    for tile, destination, future in requests:
        if future is None or not future.done() or future.cancelled() or future.exception() is not None:
            continue
        frame = frame_pixmap(future.result(), destination.video.size() * destination.devicePixelRatioF())
        if frame is not None:
            covers.append(SwapFrame(wall, tile, destination, frame))
    for tile, destination, _ in requests:
        if tile.video_danmaku.isVisible() and (tile.width() < destination.width()
                                               or tile.height() < destination.height()):
            tile.video_danmaku.surface_control.prepare_fullscreen()
    for cover in covers:
        cover.present()
