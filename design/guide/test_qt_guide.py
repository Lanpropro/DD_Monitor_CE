"""原生窗口回归。使用真实 Qt 布局和事件，不读取用户数据。"""
import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton

from qt_guide import Guide


class GuideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = Guide()
        self.window.setAttribute(Qt.WA_DontShowOnScreen)
        self.window.show()
        self.stage = self.window.stage
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.assertFalse(self.stage.timer.isActive())
        self.window.deleteLater()
        self.app.processEvents()

    def click(self, label, container=None):
        control = next(b for b in (container or self.window.card).findChildren(QPushButton)
                       if label in b.text())
        self.assertTrue(control.isVisible())
        QTest.mouseClick(control, Qt.LeftButton)
        self.app.processEvents()

    def test_import_and_tour(self):
        w = self.window
        self.assertEqual(w.page, 'welcome')
        self.click('快速设置')
        self.click('模拟登录')
        checks = w.card.findChildren(QCheckBox)
        self.assertEqual(len(checks), 3)
        checks[1].click()
        self.click('导入已选')
        self.click('开始导览')
        self.assertEqual(len(w.steps), 26)
        self.assertEqual(len(w.chapters), 7)
        for key, step in w.steps.items():
            self.assertEqual(w.page, key)
            self.assertEqual(w.card.findChild(QLabel, 'heading').text(), step['title'])
            self.assertEqual(len(w.card.findChildren(QLabel, 'dot')), step['chapter'])
            self.click('完成' if key == 'panel' else '下一步')
        self.assertEqual(w.page, 'end')
        self.assertEqual(len(w.card.findChildren(QPushButton)), 1)
        self.click('开始使用')
        self.assertIsNone(w.card)
        self.assertEqual(self.stage.imported, [0])
        w.reset()
        self.click('跳过设置')
        self.click('自己探索')
        self.assertEqual(self.stage.imported, [])

    def test_positions_and_paint(self):
        w, s = self.window, self.stage
        for width, height in [(840, 620), (1230, 795)]:
            w.resize(width, height)
            self.app.processEvents()
            for key in w.steps:
                w.go(key)
                s.timer.stop()
                self.app.processEvents()
                tag = w.card.findChild(QLabel, 'section')
                dots = [c for c in w.card.findChildren(QLabel) if c.objectName() in ('dot', 'future')]
                self.assertEqual(len(dots), 7)
                self.assertGreater(dots[0].x(), tag.geometry().right())
                self.assertLess(abs(dots[0].geometry().center().y() - tag.geometry().center().y()), 2)
                self.assertTrue(s.rect().contains(w.card.geometry()), (key, w.card.geometry(), s.rect()))
                for t in [0, 1490, 2390, 2950, 3400, 4900, 7010]:
                    s.seek(t)
                    for target in s.highlights():
                        self.assertTrue(s.rect().contains(s.r[target]), (key, target, t))
                    if s.opened:
                        self.assertFalse(s.r['popup'].intersects(w.card.geometry()), (key, t))
                    if key == 'full':
                        self.assertFalse(w.card.geometry().contains(s.r['tile0'].center()))
                    if key in ('drag', 'double', 'swap', 'divider', 'panel', 'pause', 'volume', 'chat'):
                        for target in s.highlights():
                            self.assertFalse(w.card.geometry().contains(s.r[target].center()), (key, target))
                    if t in (2390, 4900):
                        self.assertFalse(w.grab().isNull())

    def test_center_replay_resize_skip(self):
        w, s = self.window, self.stage
        w.go('functions')
        s.timer.stop()
        origin = w.card.geometry()
        s.seek(2299)
        self.assertFalse(s.opened)
        s.seek(2780)
        self.assertTrue(s.opened)
        self.assertEqual(origin, w.card.geometry())
        for size in [(1100, 750), (860, 640)]:
            w.resize(*size)
            self.app.processEvents()
            popup, anchor = s.r['popup'], s.r['functions']
            self.assertEqual(popup.x() - anchor.right() - 1, 7)
            self.assertEqual(popup.y(), anchor.y())
            self.assertGreater(w.card.x(), popup.right())
        self.click('重看')
        self.assertFalse(s.opened)
        self.click('‹')
        self.assertEqual(w.page, 'follow')
        self.click('跳过')
        self.click('跳过当前章节', w.menu)
        self.assertEqual(w.page, 'add')
        QTest.keyClick(w, Qt.Key_Left)
        self.assertEqual(w.page, 'settings')
        QTest.keyClick(w, Qt.Key_Right)
        self.click('跳过')
        self.click('结束全部导览', w.menu)
        self.assertEqual(w.page, 'home')

    def test_animations_and_cancellation(self):
        w, s = self.window, self.stage
        w.go('drag')
        self.assertEqual(s.streams(), [0])
        s.seek(2940)
        self.assertEqual(s.streams(), [0, 1])
        QTest.keyClick(w, Qt.Key_Space)
        self.assertEqual(s.streams(), [0])
        w.go('swap')
        s.seek(2940)
        self.assertEqual(s.streams(), [1, 0])
        w.go('divider')
        before = s.r['divide'].x()
        s.seek(2250)
        self.assertGreater(s.r['divide'].x(), before)
        w.go('pip')
        s.seek(4600)
        self.assertTrue(s.opened)
        w.go('panel')
        self.assertFalse(s.opened)
        s.seek(3300)
        self.assertNotIn('popup', s.r)
        w.go('theme')
        initial = s.bg
        s.seek(1400)
        self.assertNotEqual(s.bg, initial)
        QTest.keyClick(w, Qt.Key_Escape)
        self.assertEqual(s.bg, initial)
        self.assertEqual(w.page, 'home')
        w.change_theme()
        w.go('functions')
        QTest.qWait(100)
        self.assertGreater(s.ms, 0)
        QTest.keyClick(w, Qt.Key_Right)
        QTest.qWait(2400)
        self.assertEqual(w.page, 'area2')
        self.assertFalse(s.opened)


if __name__ == '__main__':
    unittest.main(verbosity=2)
