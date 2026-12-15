"""Measure native notification events with isolated fixtures, optionally saturating the GUI thread."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

os.environ['DDM_NO_SAVE'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from ddm import motion, theme
from ddm.result_notice import ResultNotice
from ddm.video_danmaku import VideoDanmaku


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def run_batch(owner, rows):
    class Probe(ResultNotice):
        def paintEvent(self, event):
            super().paintEvent(event)
            self.row.setdefault('first_paint', elapsed())

        def _motion_frame(self, value):
            super()._motion_frame(value)
            self.row['exit' if self._leaving else 'entry'].append((elapsed(), round(value, 3)))

        def moveEvent(self, event):
            super().moveEvent(event)
            if self.isVisible():
                self.row['positions'].append((elapsed(), self.x(), self.y()))

        def hideEvent(self, event):
            self.row['hidden'] = elapsed()
            super().hideEvent(event)

    def elapsed():
        return round((time.perf_counter() - start) * 1000, 2)

    start = time.perf_counter()
    items = []
    for index in range(3):
        row = dict(request=elapsed(), entry=[], exit=[], positions=[])
        notice = Probe(owner)
        notice.row = row
        notice.show_message('本地通知测试', rooms=[dict(room_id=str(100 + index), uname='Fixture')],
                            kind='live', persistent=True)
        row['shown'] = elapsed()
        items.append(notice)
        rows.append(row)
    wait(370)
    for group in (items[:1], items[1:]):
        for notice in group:
            notice.row['dismiss'] = elapsed()
            notice.dismiss()
        wait(430 if len(group) == 1 else 340)
    if owner._notices:
        raise RuntimeError('Notice still visible after close')


def software_load(owner):
    video = VideoDanmaku(owner)
    video.setGeometry(owner.rect())
    video.enabled = video.active = True
    video.settings = dict(super_chat_collapse_delay=60)
    now = int(time.time())
    video.set_super_chats([dict(kind='super_chat', id=str(i), price=1000, uname='Fixture',
                                message='本地弹幕绘制负载' * 3, start_time=now, end_time=now + 60)
                           for i in range(3)])
    timer = QTimer(video)

    def paint():
        # Keep the queue busy but yield between short batches of real SC draws.
        until = time.perf_counter() + .005
        while time.perf_counter() < until:
            video.super_chat_overlay.render_image()

    timer.timeout.connect(paint)
    timer.start(0)
    return timer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--software-load', action='store_true')
    args = parser.parse_args()
    app = QApplication([])
    if app.platformName() != 'windows' or not motion.enabled():
        parser.error('Windows with system animations enabled is required')
    app.setStyleSheet(theme.qss())
    owner = QWidget()
    owner.setAttribute(Qt.WA_ShowWithoutActivating)
    owner.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
    owner.setGeometry(-14000, -14000, 1400, 900)
    owner.settings = dict(notice_banner_enabled=True, notice_banner_blur=16)
    owner.show()
    banner = QPixmap(960, 540)
    banner.fill(QColor('#246482'))
    rows = []
    timer = software_load(owner) if args.software_load else None
    try:
        with patch('ddm.images.load_room_banner', return_value=banner), \
                patch('ddm.images.load_room_avatar', return_value=None), \
                patch('ddm.images.load_cached_image', return_value=None), \
                patch('ddm.images.load_room_cover', return_value=None):
            wait(250)
            start = time.perf_counter()
            cpu = time.thread_time()
            for _ in range(3):
                run_batch(owner, rows)
            seconds = time.perf_counter() - start
            load = (time.thread_time() - cpu) / seconds
            print(json.dumps(dict(software_load=args.software_load, start=start, seconds=round(seconds, 3),
                                  gui_cpu_percent=round(load * 100, 1), cards=rows)))
    finally:
        if timer:
            timer.stop()
        owner.close()


if __name__ == '__main__':
    main()
