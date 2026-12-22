"""Native gallery regression, with isolated local presets and no application account."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication
from ddm import theme, motion_profile as profile
from dev.motion_lab.catalog import Library, NAMES, duration, progress
from dev.motion_lab.window import Lab


class MotionLabChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        theme.apply('dark')

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.library = Library(Path(work.name))
        self.lab = Lab(self.library)
        self.lab.setAttribute(Qt.WA_DontShowOnScreen)
        self.lab.preview.setAttribute(Qt.WA_DontShowOnScreen)
        self.lab.show()
        self.app.processEvents()

    def tearDown(self):
        self.lab.close()
        self.lab.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_scenes(self):
        lab = self.lab
        self.assertEqual(len(NAMES), 37)
        self.assertEqual(set(profile.DEFAULTS), set(NAMES))
        lab.ab.click()
        for key in NAMES:
            with self.subTest(key=key):
                lab.listing.setCurrentItem(lab.index[key])
                self.app.processEvents()
                self.assertEqual(key, lab.b.sample.scene)
                self.assertIsNot(lab.a.sample, lab.b.sample)
                self.assertEqual(set(lab.inputs), set(profile.DEFAULTS[key]))
                lab.seek(45)
                self.app.processEvents()
                first = lab.b.sample.grab().toImage()
                lab.seek(207 if key == 'alert' else 370)
                self.app.processEvents()
                self.assertNotEqual(first, lab.b.sample.grab().toImage())
                lab.seek(0)
                lab.seek(1000)
                for name, control in lab.inputs.items():
                    alternate = profile.LIMITS[name][1]
                    if alternate == lab.values[name]:
                        alternate = profile.LIMITS[name][0]
                    if name == 'curve':
                        control.setCurrentIndex(alternate)
                    else:
                        control.setValue(alternate)
                    self.assertEqual(lab.values[name], alternate)
                self.assertNotEqual(lab.base, lab.values)
                lab.seek(455)
                self.app.processEvents()
                lab.b.grab()
                lab.reset()
                self.assertEqual(lab.values, profile.DEFAULTS[key])
        self.assertFalse(self.library.active.exists())

    def test_ab_and_window(self):
        lab = self.lab
        lab.ab.click()
        lab.inputs['ms'].setValue(660)
        lab.seek(400)
        self.assertAlmostEqual(lab.a.sample.t, 1.)
        self.assertAlmostEqual(lab.b.sample.t, .4)
        lab.open_native()
        lab.seek(360)
        self.assertAlmostEqual(lab.native.t, lab.b.sample.t)
        lab.theme_button.click()
        self.assertTrue(lab.a.sample.light and lab.native.light)
        lab.listing.setCurrentItem(lab.index['switch'])
        lab.seek(300)
        self.assertEqual(lab.native.subject._position, lab.b.sample.subject._position)
        lab.back.click()
        self.assertTrue(lab.reverse)
        lab.loop.click()
        lab.last -= 2
        lab.tick()
        self.assertFalse(lab.reverse)
        lab.rewind()
        self.assertFalse(lab.timer.isActive())
        self.assertEqual(lab.scrub.value(), 0)
        lab.preview.close()
        lab.theme_button.click()

    def test_preset_and_rollback(self):
        lab = self.lab
        lab.inputs['lag'].setValue(35)
        lab.presets.setEditText('测试方案')
        lab.save()
        lab.reset()
        lab.load_preset()
        self.assertEqual(lab.values['lag'], 35)
        self.assertFalse(self.library.active.exists())
        lab.apply_button.click()
        self.assertEqual(self.library.applied()['genie']['lag'], 35)
        lab.listing.setCurrentItem(lab.index['switch'])
        lab.inputs['ms'].setValue(470)
        lab.apply_button.click()
        lab.listing.setCurrentItem(lab.index['genie'])
        lab.rollback.click()
        self.assertEqual(set(self.library.applied()), {'switch'})
        lab.listing.setCurrentItem(lab.index['swap'])
        self.assertFalse(lab.apply_button.isEnabled())
        with self.assertRaises(ValueError):
            self.library.apply('swap', lab.values)
        self.assertEqual(set(self.library.applied()), {'switch'})

    def test_invalid_inputs_and_isolation(self):
        for data in ({'switch':{'ms':0}}, {'x':{}}, {'alert':{'pop':True}},
                     {'genie':{'lag':100}}, {'notice':{'curve':99}}, {'layout':{'angle':2}}):
            with self.assertRaises(ValueError):
                profile.validate(data)
        self.library.active.write_text('{', encoding='utf-8')
        with patch.object(profile, 'ACTIVE', self.library.active):
            self.assertEqual(profile.load_active(), {})
        self.assertRaises(ValueError, self.library.apply, 'switch', {'ms':300})
        self.assertEqual(self.library.active.read_text(encoding='utf-8'), '{')
        for scene, values in profile.DEFAULTS.items():
            for reverse in [False, True]:
                length = duration(scene, values, reverse)
                self.assertGreater(length, 0)
                self.assertAlmostEqual(progress(scene, values, 0, reverse), float(reverse))

    def test_development_startup(self):
        for scene, settings in profile.DEFAULTS.items():
            if scene != 'swap':
                changed = {k: (v+1 if v<profile.LIMITS[k][1] else v-1) for k,v in settings.items()}
                self.library.apply(scene, changed)
        env = dict(os.environ, DDM_DEV_MOTION='1', QT_QPA_PLATFORM='offscreen')
        # Redirect the development file before importing any application widgets.
        program = """
import sys, os
from pathlib import Path
os.environ.pop('DDM_DEV_MOTION')
from ddm import motion_profile as p
assert not p._active
p.ACTIVE = Path(sys.argv[1])
os.environ['DDM_DEV_MOTION']='1'
p._active = p._development()
assert len(p._active)==36
from PySide6.QtWidgets import QApplication
app=QApplication([])
from ddm import motion, panel_motion, settings_genie
from ddm.ui.selection import ToggleSwitch
from ddm.live_alert import LiveAlert
from ddm.cache_settings import CacheRefreshButton
from ddm.notification_center import NoticeRow
from ddm.update_notice import UpdateNotice
from ddm.playback_controls import RefreshButton
from ddm.super_chat_drawer import SuperChatDrawer
from dev.motion_lab.samples import Sample
from dev.motion_lab.catalog import NAMES
switch = ToggleSwitch()
assert switch._transition.duration()==251
stack = motion.SettingsStack()
assert stack._fade.duration()==151
menu = motion.AnimatedMenu()
assert menu._entrance.duration()==161
assert motion.PAPER_DISMISS_MS==241
assert LiveAlert.DROP_MS==461 and LiveAlert.TOTAL_MS==3124
assert settings_genie._CLOSE_MS==209 and NoticeRow.DISMISS_MS==181
assert panel_motion._PROFILES['layout']==(201,161,.49,.35)
assert UpdateNotice._slide_distance==25
refresh = RefreshButton()
assert CacheRefreshButton().arc==261 and refresh._spin.duration()==1001
for key in NAMES:
    sample = Sample(key, False)
    if key=='refresh' and hasattr(sample.subject,'_spin_timer'):
        assert sample.subject._spin_timer.interval()==51
    sample.deleteLater()
"""
        subprocess.run([sys.executable, '-B', '-c', program, str(self.library.active)],
                       env=env, check=True, timeout=60)


if __name__ == '__main__':
    unittest.main(verbosity=2)
