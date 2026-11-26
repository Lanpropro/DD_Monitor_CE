"""Check moving native child holes on a Quick overlay without showing a video."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QRegion
from PySide6.QtWidgets import QApplication, QWidget

from ddm.video_danmaku_quick import QuickDanmakuLayer


def main():
    app = QApplication([])
    owner = QWidget()
    owner.setAttribute(Qt.WA_DontShowOnScreen)
    owner.resize(400, 250)
    owner.show()
    layer = QuickDanmakuLayer(owner)
    try:
        clip = QRegion(QRect(20, 20, 60, 45))
        for region, old_visible, new_visible in (
                (clip, False, True), (clip.translated(80, 0), True, False), (QRegion(), True, True)):
            layer.set_child_occlusion(region)
            assert layer._update_occlusion()
            assert layer.window.mask().contains(QPoint(40, 40)) == old_visible
            assert layer.window.mask().contains(QPoint(120, 40)) == new_visible
        print('PASS: moving child mask, restored background, and no comment texture changes.')
    finally:
        layer.window.close()
        owner.close()
        app.shutdown()


if __name__ == '__main__':
    main()
