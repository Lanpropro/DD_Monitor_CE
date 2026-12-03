"""Play the current official ad on demand, separately from the tile's live player."""
import math

from PySide6.QtCore import QObject, Qt, QUrl
from PySide6.QtWidgets import QPushButton


class AdPreview(QObject):
    def __init__(self, tile):
        super().__init__(tile)
        self.tile = tile
        self.url = ""
        self.position = 0
        self.requested = False
        self.player = self.video = self.audio = None
        self.button = QPushButton("正常播放", tile)
        self.button.setObjectName("IconButton")
        self.button.setStyleSheet("#IconButton {padding: 0 8px; min-height: 22px; border-radius: 12px; font-size: 11px;}")
        self.button.setCursor(Qt.PointingHandCursor)
        self.button.setAttribute(Qt.WA_NativeWindow)
        self.button.clicked.connect(self.play)
        tile.volumeChanged.connect(self.sync_audio)
        tile.muteToggled.connect(self.sync_audio)

    @staticmethod
    def media_url(source):
        if not isinstance(source, dict) or not isinstance(source.get("url"), str):
            return ""
        url = QUrl(source["url"], QUrl.StrictMode)
        position = source.get("position")
        if (not url.isValid() or url.scheme() != "https" or not url.host() or url.userInfo()
                or type(position) not in (int, float) or not math.isfinite(position) or position < 0):
            return ""
        return source["url"]

    def set_source(self, url, position):
        self.position = position
        if self.url == url:
            return
        self.url = url
        self._release_player()
        if self.requested and url:
            self.play()
        else:
            self.tile.spinner.start()
            self.tile._layout_areas()

    def arrange(self):
        tile = self.tile
        bounds = tile.video.geometry()
        if self.video is not None:
            self.video.setGeometry(bounds)
            self.video.raise_()
            tile.spinner.hide()
        self.button.setVisible(bool(self.url) and self.player is None and not tile.spinner.isHidden())
        if not self.button.isHidden():
            size = self.button.sizeHint().boundedTo(bounds.size())
            badge = tile.spinner
            gap = 4
            top = max(bounds.y(), bounds.y() + (bounds.height() - badge.height() - gap - size.height()) // 2)
            badge.move(badge.x(), top)
            self.button.setGeometry(bounds.x() + (bounds.width() - size.width()) // 2, top + badge.height() + gap,
                                    size.width(), size.height())
            self.button.raise_()

    def sync_audio(self):
        if self.audio is not None:
            self.audio.setVolume(self.tile.volume / 100)
            self.audio.setMuted(self.tile.muted)

    def play(self):
        if not self.url or self.player is not None:
            return
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        from PySide6.QtMultimediaWidgets import QVideoWidget

        self.requested = True
        self.video = QVideoWidget(self.tile)
        self.video.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.video.setGeometry(self.tile.video.geometry())
        self.player = player = QMediaPlayer(self)
        self.audio = QAudioOutput(player)
        self.sync_audio()
        player.setAudioOutput(self.audio)
        player.setVideoOutput(self.video)
        self.video.show()
        self.arrange()
        seek_pending = True

        def status_changed(status):
            nonlocal seek_pending
            if self.player is not player:
                return
            if status in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia):
                if seek_pending and player.isSeekable():
                    seek_pending = False
                    player.setPosition(round(self.position * 1000))
            elif status in (QMediaPlayer.InvalidMedia, QMediaPlayer.EndOfMedia):
                self.requested = status == QMediaPlayer.EndOfMedia
                self._release_player()
                self.tile.spinner.start()
                self.tile._layout_areas()

        player.mediaStatusChanged.connect(status_changed)
        player.setSource(QUrl(self.url))
        player.play()

    def _release_player(self):
        if self.player is not None:
            player = self.player
            self.player = self.audio = None
            player.stop()
            player.setVideoOutput(None)
            self.video.hide()
            self.video.deleteLater()
            self.video = None
            player.deleteLater()

    def close(self):
        self._release_player()
        self.button.hide()
        self.button.deleteLater()
        self.deleteLater()
