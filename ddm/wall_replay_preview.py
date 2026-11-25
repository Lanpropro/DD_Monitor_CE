"""Decode one local frame on hover without moving the replay player."""
from PySide6.QtCore import QEvent, QObject, QPoint, QProcess, QTimer, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel, QStyle, QStyleOptionSlider


class ReplayPreview(QObject):
    def __init__(self, slider, source, executable):
        super().__init__(slider)
        self.slider = slider
        self.source = source
        self.executable = executable
        self.label = QLabel(slider, Qt.ToolTip | Qt.FramelessWindowHint)
        self.label.setAttribute(Qt.WA_ShowWithoutActivating)
        self.label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.label.setStyleSheet('background: #14171c; border: 1px solid #666; padding: 2px;')
        self.timer = QTimer(self, interval=120, singleShot=True)
        self.timer.timeout.connect(self._decode)
        self.process = QProcess(self)
        self.process.finished.connect(self._finished)
        self._request = None
        self._running = None
        self._displayed = None
        slider.setMouseTracking(True)
        slider.installEventFilter(self)

    def eventFilter(self, target, event):
        if event.type() == QEvent.MouseMove and self.slider.isEnabled():
            option = QStyleOptionSlider()
            self.slider.initStyleOption(option)
            size = self.slider.style().pixelMetric(QStyle.PM_SliderLength, option, self.slider)
            x = round(event.position().x())
            position = QStyle.sliderValueFromPosition(self.slider.minimum(), self.slider.maximum(),
                x - size // 2, max(1, self.slider.width() - size), option.upsideDown)
            self.request(position, x)
        elif event.type() in (QEvent.Leave, QEvent.Hide):
            self.hide()
        return False

    def request(self, position, x):
        media = self.source(position)
        if media is None:
            self.hide()
            return
        previous = self._request[0] if self._request is not None else None
        self._request = (media, x)
        if media == self._displayed and self.label.isVisible():
            self._place(x)
        elif media != previous:
            self.label.hide()
            self.timer.start()

    def _decode(self):
        if self._request is None or self.process.state() != QProcess.NotRunning:
            return
        path, seconds = self._running = self._request[0]
        self.process.start(self.executable, ['-nostdin', '-hide_banner', '-loglevel', 'error',
            '-ss', f'{seconds:.3f}', '-i', str(path), '-frames:v', '1',
            '-vf', 'scale=160:90:force_original_aspect_ratio=decrease', '-threads', '1',
            '-f', 'image2pipe', '-vcodec', 'mjpeg', 'pipe:1'])

    def _finished(self, code, _status):
        data = self.process.readAllStandardOutput()
        self.process.readAllStandardError()
        if self._request is None:
            return
        media, x = self._request
        if self._running != media:
            self.timer.start()
            return
        picture = QPixmap()
        if code == 0 and picture.loadFromData(data):
            self._displayed = media
            self.label.setPixmap(picture)
            self.label.adjustSize()
            self._place(x)
            self.label.show()

    def _place(self, x):
        anchor = self.slider.mapToGlobal(QPoint(x, 0))
        screen = self.slider.screen().availableGeometry()
        self.label.move(max(screen.left(), min(anchor.x() - self.label.width() // 2,
            screen.right() - self.label.width() + 1)), max(screen.top(), anchor.y() - self.label.height() - 6))

    def hide(self):
        self._request = self._displayed = None
        self.timer.stop()
        self.label.hide()

    def stop(self):
        self.hide()
        if self.process.state() != QProcess.NotRunning:
            self.process.kill()
            self.process.waitForFinished(500)
