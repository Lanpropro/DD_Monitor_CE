"""Decode local gallery thumbnails without accessing widgets on worker threads."""
import subprocess
from threading import Event

from PySide6.QtCore import QRunnable, Qt
from PySide6.QtGui import QImage, QImageReader

from .skin_assets import VIDEOS


def _video_cover(path):
    from .recording_output import ffmpeg_path
    executable = ffmpeg_path()
    if not executable:
        return QImage()
    # Decode only the first video frame, skipping embedded album artwork.
    try:
        result = subprocess.run([
            executable, '-nostdin', '-loglevel', 'error', '-protocol_whitelist', 'file',
            '-f', 'mov' if path.suffix.lower() in ('.mp4', '.mov') else 'matroska',
            '-threads', '1', '-i', str(path), '-map', '0:V:0', '-frames:v', '1',
            '-vf', 'scale=288:180:force_original_aspect_ratio=decrease',
            '-f', 'image2pipe', '-c:v', 'png', 'pipe:1',
        ], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5,
           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired):
        return QImage()
    return QImage.fromData(result.stdout, 'PNG') if result.returncode == 0 else QImage()


def read_thumbnail(path):
    if path.suffix.lower() in VIDEOS:
        return _video_cover(path)
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid():
        reader.setScaledSize(size.scaled(288, 180, Qt.KeepAspectRatio))
    return reader.read()


class ThumbnailBatch(QRunnable):
    def __init__(self, files, generation, ready):
        super().__init__()
        self.files, self.generation, self.ready = files, generation, ready
        self.cancelled = Event()

    def run(self):
        for path, relative in self.files:
            if self.cancelled.is_set():
                return
            image = read_thumbnail(path)
            if self.cancelled.is_set():
                return
            if not image.isNull():
                try:
                    self.ready.emit(self.generation, relative, image)
                except RuntimeError:
                    return  # The settings gallery has already been destroyed.
