"""Exercise free layout editing, serialization and the preset page entry."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from ddm import theme
from ddm.free_layout import Pane, decode, demo, encode, moved, problem, remove
from ddm.free_layout_editor import FreeLayoutEditor, capture_wall
from ddm.layout_picker import LayoutPicker

APP = QApplication.instance() or QApplication([])
theme.apply('dark')


class LayoutTests(unittest.TestCase):
    def test_geometry_and_identity(self):
        panes = demo()['横屏']
        after = moved(panes, 1, 'l', -100, 0)
        self.assertEqual([p.box[0] for p in after[1:]], [530] * 3)
        self.assertEqual(after[0].box[2], 530)
        self.assertFalse(problem(after))
        self.assertTrue(problem(moved(panes, 1, 'l', -640, 0)))
        self.assertEqual(remove(panes, 0)[-1].source, 0)
        self.assertEqual(remove(panes, 1)[1].number, 3)
        overlap = replace(panes[-1], box=(10, 10, 200, 200))
        self.assertTrue(problem([panes[0], overlap]))
        self.assertFalse(problem([panes[0], replace(overlap, overlay=True)]))
        full = [Pane('画面', i+1, (i*50, 0, i*50+50, 100)) for i in range(16)]
        self.assertFalse(problem(full + [Pane('弹幕', 1, (0, 100, 500, 200), 16)]))
        self.assertTrue(problem(full + [Pane('画面', 17, (0, 100, 500, 200))]))
        self.assertEqual(decode(encode('赛事', demo())), ('赛事', demo()))

    def test_mouse_edit_round_trip(self):
        with TemporaryDirectory() as tmp:
            w = FreeLayoutEditor(directory=Path(tmp))
            w.show()
            APP.processEvents()
            c = w.canvas

            def point(x, y):
                frame = c.frame()
                return QPoint(round(frame.x() + frame.width()*x), round(frame.y() + frame.height()*y))

            def drag(start, end):
                QTest.mousePress(c, Qt.LeftButton, pos=point(*start))
                QTest.mouseMove(c, point(*end))
                QTest.mouseRelease(c, Qt.LeftButton, pos=point(*end))

            def click(button):
                QTest.mouseClick(button, Qt.LeftButton)

            drag((.632, .2), (.5, .2))
            self.assertEqual(w.panes[0].box[2], 500)
            self.assertEqual([p.box[0] for p in w.panes[1:]], [500]*3)
            click(w.undo_button)
            self.assertEqual(w.panes, demo()['横屏'])
            w.library.setCurrentIndex(1)
            w.library.activated.emit(1)
            click(w.add_video)
            drag((.05, .10), (.55, .7))
            self.assertEqual(len(w.panes), 1)
            click(w.add_chat)
            click(w.overlay)
            drag((.12, .45), (.42, .65))
            self.assertEqual([p.kind for p in w.panes], ['画面', '弹幕'])
            click(w.pick)
            QTest.mouseClick(c, Qt.LeftButton, pos=point(.25, .55))
            self.assertEqual(w.panes[1].source, 1)
            before = w.panes
            click(w.preview)
            drag((.28, .55), (.68, .55))
            self.assertEqual(w.panes, before)
            click(w.preview)
            drag((.28, .55), (.68, .55))
            self.assertGreater(w.panes[1].box[0], 500)
            right, bottom = w.panes[1].box[2:]
            drag(((right-3)/1000, (bottom-4)/1000), (.92, .8))
            self.assertGreater(w.panes[1].box[3], 740)
            click(w.duplicate)
            QTest.mouseClick(c, Qt.LeftButton, pos=point(.51, .04))
            self.assertEqual(w.panes[-1].number, 2)
            click(w.delete)
            self.assertEqual(len(w.panes), 2)
            click(w.views.buttons['竖屏'])
            click(w.add_video)
            drag((.1, .1), (.9, .6))
            w.name.setText('上下屏草稿')
            click(w.save_button)
            expected = w.pages
            self.assertEqual(decode(w.path.read_text(encoding='utf-8')), ('上下屏草稿', expected))
            w.close()
            reopened = FreeLayoutEditor(directory=Path(tmp))
            reopened.load_choice(2)
            self.assertEqual(reopened.pages, expected)
            self.assertEqual(reopened.panes[-1].source, 1)
            reopened.delete_selected()
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.No):
                reopened.load_choice(1)
                self.assertEqual(reopened.name.text(), '上下屏草稿')
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
                reopened.cancel()
            self.assertEqual(decode(w.path.read_text(encoding='utf-8'))[1], expected)
            reopened.close()

    def test_wall_snapshot_and_picker_entry(self):
        host = QWidget()
        host.layout_presets = SimpleNamespace(items={}, overrides={})
        host.room_presets = {'version': 1, 'items': []}
        host.room_preset_snapshot = lambda: {}
        wall = QWidget(host)
        host.wall = wall
        wall.resize(600, 300)
        wall._corner_area = wall.rect
        tile, chat = QWidget(wall), QWidget(wall)
        tile.setGeometry(0, 0, 400, 300)
        chat.setGeometry(400, 0, 200, 300)
        wall.tiles = [tile]
        wall.pane_danmaku = SimpleNamespace(rendered=lambda: [chat], wall_widget=lambda p: p,
                                            target=lambda p: tile)
        direction, panes = capture_wall(wall)
        self.assertEqual(direction, '横屏')
        self.assertEqual(panes, [Pane('画面', 1, (0, 0, 667, 1000)),
                                 Pane('弹幕', 1, (667, 0, 1000, 1000), 1)])
        picker = LayoutPicker('corner', host, presets_host=host)
        picker.show()
        QTest.mouseClick(picker.free_layout, Qt.LeftButton)
        self.assertFalse(picker.isVisible())
        editor = host.findChild(FreeLayoutEditor)
        self.assertTrue(editor.isVisible())
        editor.copy_wall.click()
        self.assertEqual(editor.panes, panes)
        editor.undo()
        self.assertEqual(editor.pages, demo())
        editor.close()
        host.close()


if __name__ == '__main__':
    unittest.main()
