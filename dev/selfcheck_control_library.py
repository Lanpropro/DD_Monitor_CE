"""Exercise the unified gallery with local fixtures only."""
import sys
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication
from ddm import theme
from dev.control_library.index import MOTION, SCENES
from dev.motion_lab.catalog import Library, NAMES
from dev.motion_lab.window import Lab


class ControlLibraryChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        theme.apply('dark')

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.lab = Lab(Library(Path(directory.name)), controls=True)
        self.lab.setAttribute(Qt.WA_DontShowOnScreen)
        self.lab.show()
        self.gallery = self.lab.gallery
        self.errors = []
        previous = sys.excepthook
        self.addCleanup(setattr, sys, 'excepthook', previous)
        sys.excepthook = lambda *args: (self.errors.append(args[1]), previous(*args))
        self.flush()

    def flush(self):
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        if self.errors:
            raise self.errors.pop(0)

    def tearDown(self):
        self.lab.close()
        self.lab.deleteLater()
        self.flush()

    def test_catalog(self):
        gallery = self.gallery
        self.assertTrue(set(MOTION) <= SCENES.keys())
        self.assertTrue(set(MOTION.values()) <= NAMES.keys())
        self.assertEqual(set(self.lab.sources), set(NAMES) - {'swap'})
        self.assertGreaterEqual(len(SCENES), 97)
        for light in (False, True):
            if self.lab.light != light:
                self.lab.theme_button.click()
            for key in SCENES:
                with self.subTest(key=key, light=light):
                    gallery.listing.setCurrentItem(gallery.index[key])
                    self.flush()
                    sample = gallery.stage.widget()
                    self.assertEqual(gallery.title.text(), SCENES[key][1])
                    self.assertTrue(sample.isVisible())
                    self.assertFalse(sample.grab().isNull())
                    self.assertEqual(gallery.jump.isVisible(), key in MOTION)
                    if sample.property('readOnlySample'):
                        self.assertFalse(sample.pixmap().isNull())
        self.assertFalse(self.lab.library.active.exists())

    def test_cross_navigation(self):
        lab, gallery = self.lab, self.gallery
        self.assertFalse(lab.timer.isActive())
        gallery.search.setText('关注栏直播预览')
        self.assertFalse(gallery.index['preview'].isHidden())
        self.assertTrue(gallery.index['close'].isHidden())
        gallery.listing.setCurrentItem(gallery.index['preview'])
        self.flush()
        switch = gallery.stage.widget().layout().itemAt(0).widget()
        initial = switch.isChecked()
        switch.click()
        self.assertNotEqual(initial, switch.isChecked())
        gallery.jump.click()
        self.flush()
        self.assertEqual(lab.key, 'switch')
        self.assertTrue(lab.motion_page.isVisible())
        lab.ab.click()
        lab.inputs['ms'].setValue(467)
        lab.related.click()
        self.flush()
        self.assertTrue(gallery.isVisible())
        self.assertFalse(lab.timer.isActive())
        self.assertEqual(gallery.key, 'preview')
        gallery.jump.click()
        self.assertEqual(lab.values['ms'], 467)
        self.assertTrue(lab.ab.isChecked())
        lab.listing.setCurrentItem(lab.index['swap'])
        self.assertFalse(lab.apply_button.isEnabled())
        self.assertFalse(lab.related.isVisible())
        self.assertFalse(lab.library.active.exists())

    def test_related_effects(self):
        lab, gallery = self.lab, self.gallery
        for key in ('paper', 'alert', 'dismiss', 'drawer', 'plus', 'refresh', 'genie'):
            lab.open_motion(key)
            lab.related.click()
            self.flush()
            self.assertEqual(gallery.effects.currentData(), key)
            gallery.jump.click()
            self.assertEqual(lab.key, key)
            self.assertTrue(lab.motion_page.isVisible())

    def test_embedded_picker(self):
        gallery = self.gallery
        gallery.listing.setCurrentItem(gallery.index['layout-picker'])
        self.flush()
        picker = gallery.stage.widget()
        self.assertTrue(picker.mask().isEmpty() or picker.mask().boundingRect() == picker.rect())
        picker.close()
        self.assertTrue(picker.isVisible())
        from PySide6.QtTest import QTest
        QTest.mouseClick(gallery.jump, Qt.LeftButton)
        self.assertEqual(self.lab.key, 'layout')
        self.assertTrue(self.lab.motion_page.isVisible())

    def test_shared_effect_keeps_selected_widget(self):
        lab, gallery = self.lab, self.gallery
        lab.ab.click()
        for key in ('collapse', 'codec', 'volume', 'danmaku', 'pause', 'palette', 'interval'):
            gallery.listing.setCurrentItem(gallery.index[key])
            self.flush()
            original = gallery.stage.widget().layout().itemAt(0).widget()
            gallery.jump.click()
            lab.seek(350)
            self.flush()
            for lane in (lab.a, lab.b):
                subject = lane.sample.subject
                self.assertIs(type(subject), type(original))
                self.assertIsNot(subject, original)
                if key in ('collapse', 'codec', 'palette'):
                    self.assertEqual(list(subject.buttons), list(original.buttons))
            lab.related.click()
            self.assertEqual(gallery.key, key)


if __name__ == '__main__':
    unittest.main(verbosity=2)
