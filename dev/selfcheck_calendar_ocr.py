"""Local OCR routing plus an opt-in native Mac recognition check."""
from datetime import date
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ddm.platforms import calendar_ocr


class CalendarOcrTests(unittest.TestCase):
    def test_mac_uses_current_python_and_preserves_unicode_path_as_one_argument(self):
        path = Path('/tmp/周表 image; example.png')
        with patch.object(calendar_ocr.sys, 'platform', 'darwin'):
            program, args, environment = calendar_ocr.calendar_ocr_command(path)
        self.assertEqual(program, sys.executable)
        self.assertEqual(args[-1], str(path.resolve()))
        self.assertTrue(Path(args[0]).is_file())
        self.assertTrue(environment.contains('PATH'))

    def test_windows_keeps_original_backend(self):
        with patch.object(calendar_ocr.sys, 'platform', 'win32'), \
                patch('ddm.windows_calendar_ocr.calendar_ocr_command', return_value=('powershell', [], None)) as backend:
            self.assertEqual(calendar_ocr.calendar_ocr_command('fixture'), ('powershell', [], None))
            backend.assert_called_once_with('fixture')

    def test_unknown_platform_reports_manual_entry_available(self):
        with patch.object(calendar_ocr.sys, 'platform', 'linux'):
            with self.assertRaises(OSError):
                calendar_ocr.calendar_ocr_command('fixture')


def native():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont, QImage, QPainter
    from PySide6.QtWidgets import QApplication
    from ddm.recording_calendar import extract_calendar

    assert sys.platform == 'darwin'
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory(prefix='ddm-周表 OCR ') as directory:
        path = Path(directory) / '周一 image.png'
        image = QImage(1000, 400, QImage.Format_RGB32)
        image.fill(Qt.white)
        with QPainter(image) as painter:
            painter.setPen(Qt.black)
            painter.setFont(QFont('PingFang SC', 35))
            painter.drawText(50, 100, '星期一')
            painter.drawText(50, 220, '20:00 - 21:30')
        assert image.save(str(path))
        program, args, _ = calendar_ocr.calendar_ocr_command(path)
        result = subprocess.run([program, *args], capture_output=True, check=True, timeout=20)
        data = json.loads(result.stdout)
        entries = extract_calendar(data['passes'], date(2026, 12, 21))
        assert any(entry.day == 0 and entry.start == 1200 and entry.end == 1290 for entry in entries), entries
        for line in data['passes'][0]['lines']:
            for word in line['words']:
                assert 0 <= word['x'] <= image.width() and 0 <= word['y'] <= image.height(), word
        result = subprocess.run([program, args[0], str(path.with_name('missing.png'))],
                                capture_output=True, check=True, timeout=20)
        assert json.loads(result.stdout)['error'] == 'recognition'
    print('PASS: Mac Vision recognizes Chinese weekday, time range and original image coordinates')


if __name__ == '__main__':
    if sys.argv[1:] == ['--native']:
        native()
    else:
        unittest.main()
