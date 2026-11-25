"""Decode one local frame on hover without moving the replay player."""
import math

from PySide6.QtCore import QEvent, QObject, QPoint, QProcess, QRect, QTimer, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout

from .wall_replay_timeline import format_time


class ReplayPreview(QObject):
    def __init__(self, slider, tile, source, executable):
        super().__init__(slider)
        self.slider = slider
        self.tile = tile
        self.source = source
        self.executable = executable
        self.card = QFrame(slider, Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowTransparentForInput)
        self.card.setObjectName('ReplayHoverCard')
        self.card.setAttribute(Qt.WA_TranslucentBackground)
        self.card.setAttribute(Qt.WA_ShowWithoutActivating)
        self.card.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.card.setAccessibleName('回看目标画面预览')
        self.card.setStyleSheet('#ReplayHoverCard {background: #14171c; border: 1px solid #585d67; border-radius: 8px;} '
                                '#ReplayHoverCard QLabel {color: #e7ebf0; background: transparent; border: none;}')
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(3)
        self.label = QLabel(self.card, alignment=Qt.AlignCenter)
        policy = self.label.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.label.setSizePolicy(policy)
        self.label.hide()
        self.caption = QLabel(self.card, alignment=Qt.AlignCenter)
        layout.addWidget(self.label)
        layout.addWidget(self.caption)
        self.timer = QTimer(self, interval=120, singleShot=True)
        self.timer.timeout.connect(self._decode)
        self.process = QProcess(self)
        self.process.finished.connect(self._finished)
        self._request = None
        self._running = None
        self._displayed = None
        self._time_text = ''
        self._running_time = self._displayed_time = ''
        slider.setMouseTracking(True)
        slider.installEventFilter(self)
        slider.sliderMoved.connect(self.request)

    def eventFilter(self, target, event):
        if event.type() == QEvent.MouseMove and self.slider.isEnabled():
            self.request(self.slider.value_at(event.position().x()))
        elif event.type() == QEvent.Hide or (event.type() == QEvent.Leave and not self.slider.isSliderDown()):
            self.hide()
        return False

    def request(self, position):
        media = self.source(position)
        if media is None:
            self.hide()
            return
        path, seconds = media
        media = (path, math.floor(seconds * 2) / 2)
        previous = self._request
        self._request = media
        self._time_text = format_time(position - self.slider.minimum())
        if media == self._displayed:
            self.caption.setText(self._time_text)
        else:
            self.caption.setText((self._displayed_time or self._time_text) + ' · 预览中')
        width = max(96, min(180, self.tile.width() - 28))
        self.label.setFixedSize(width, round(width * 9 / 16))
        self.card.adjustSize()
        self._place()
        self.card.show()
        if (media != self._displayed and media != previous and not self.timer.isActive()
                and self.process.state() == QProcess.NotRunning):
            self.timer.start()

    def _decode(self):
        if self._request is None or self.process.state() != QProcess.NotRunning:
            return
        path, seconds = self._running = self._request
        self._running_time = self._time_text
        self.process.start(self.executable, ['-nostdin', '-hide_banner', '-loglevel', 'error',
            '-ss', f'{seconds:.3f}', '-i', str(path), '-frames:v', '1',
            '-vf', 'scale=180:102:force_original_aspect_ratio=decrease', '-threads', '1',
            '-f', 'image2pipe', '-vcodec', 'mjpeg', 'pipe:1'])

    def _finished(self, code, _status):
        data = self.process.readAllStandardOutput()
        self.process.readAllStandardError()
        if self._request is None:
            return
        media = self._request
        if self._running != media and self._displayed == media:
            return
        current = self._running == media
        picture = QPixmap()
        if code == 0 and picture.loadFromData(data):
            self._displayed = self._running
            self._displayed_time = self._time_text if current else self._running_time
            self.label.setPixmap(picture.scaled(self.label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.label.show()
            self.caption.setText(self._displayed_time + ('' if current else ' · 预览中'))
        elif current:
            self.label.hide()
            self.caption.setText(self._time_text + ' · 暂无画面')
        if not current:
            self.timer.start()
        self.card.adjustSize()
        self._place()

    def _place(self):
        area = QRect(self.tile.mapToGlobal(QPoint()), self.tile.size()).intersected(
            self.slider.screen().availableGeometry())
        if not area.isValid():
            area = QRect(self.tile.mapToGlobal(QPoint()), self.tile.size())
        bar_y = self.slider.mapToGlobal(QPoint()).y()
        self.card.move(area.left() + 8, max(area.top(), bar_y - self.card.height() - 6))

    def hide(self):
        self._request = self._displayed = None
        self._displayed_time = ''
        self.timer.stop()
        self.label.hide()
        self.card.hide()

    def stop(self):
        self.hide()
        if self.process.state() != QProcess.NotRunning:
            self.process.kill()
            self.process.waitForFinished(500)
