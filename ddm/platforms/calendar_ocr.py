"""Select the local OCR process without importing native frameworks in Qt."""
from pathlib import Path
import sys


def calendar_ocr_command(path):
    if sys.platform == 'darwin':
        from PySide6.QtCore import QProcessEnvironment
        return (sys.executable,
                [str(Path(__file__).with_name('macos_ocr.py')), str(Path(path).resolve())],
                QProcessEnvironment.systemEnvironment())
    if sys.platform == 'win32':
        from ..windows_calendar_ocr import calendar_ocr_command as windows_command
        return windows_command(path)
    raise OSError('当前系统没有可用的本地图片识别后端')
