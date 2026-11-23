"""Recording plugin hooks are lazy, parent-owned and available to the worker shell."""
import os
from types import SimpleNamespace
import unittest

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
os.environ['DDM_NO_SAVE'] = '1'

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget
from ddm.config import DEFAULT_SETTINGS
from ddm.dialogs import SettingsDialog
from ddm.plugin_types import Plugin
from ddm.settings_process import HOST_PAGES
from ddm.settings_host import SettingsHost

APP = QApplication.instance() or QApplication([])


class RecordingPluginSettingsTests(unittest.TestCase):
    def test_full_view_keeps_host_controls_and_skips_legacy_extensions(self):
        class FullView(Plugin):
            def recording_settings_view(self, parent, controls):
                widget = QWidget(parent)
                layout = QVBoxLayout(widget)
                for control in controls.values():
                    layout.addWidget(control)
                return widget

            def recording_settings(self, parent):
                raise AssertionError('A replacement must not load extensions')

        dialog = SettingsDialog(dict(DEFAULT_SETTINGS), {}, preview=True,
                                plugin_manager=SimpleNamespace(plugins=[FullView()]))
        try:
            page = dialog.recording_page
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            self.assertIs(page.layout().itemAt(0).widget().findChild(type(page.directory)), page.directory)
            page.directory.setText('replacement-output')
            page.bitrate.setValue(7300)
            self.assertEqual(dialog.settings()['recording_dir'], 'replacement-output')
            self.assertEqual(dialog.settings()['recording_bitrate'], 7300)
            self.assertEqual(page.codec.currentData(), 'h264')
            page.reset()
            self.assertEqual(page.values()['recording_dir'], DEFAULT_SETTINGS['recording_dir'])
        finally:
            dialog.deleteLater()

    def test_lazy_hook_and_host_recording_values(self):
        class Extra(Plugin):
            name = 'Extra recording'
            context = SimpleNamespace(name='extra')

            def recording_settings(self, parent):
                calls.append(parent)
                return QLabel('Extra options', parent)

        calls = []
        extra = Extra()
        extra.context = SimpleNamespace(name='extra')
        dialog = SettingsDialog(dict(DEFAULT_SETTINGS), {}, preview=True,
            plugin_manager=SimpleNamespace(plugins=[Plugin(), extra]))
        try:
            self.assertFalse(calls)
            page = dialog.recording_page
            self.assertEqual(calls, [page])
            self.assertIs(page, dialog.recording_page)
            card = page.sections.section('plugin_extra')
            self.assertEqual(page.sections.entries[-1][0], 'plugin_extra')
            self.assertEqual(card.findChildren(QLabel)[-1].text(), 'Extra options')
            page.directory.setText('offline-recording-target')
            values = SettingsHost.values(SimpleNamespace(dialog=dialog))
            self.assertEqual(values['recording_dir'], 'offline-recording-target')
            self.assertEqual(HOST_PAGES[3], 'recording')
        finally:
            dialog.deleteLater()

    def test_without_plugins_has_only_host_sections(self):
        dialog = SettingsDialog(dict(DEFAULT_SETTINGS), {}, preview=True)
        try:
            self.assertEqual(len(dialog.recording_page.sections.entries), 3)
        finally:
            dialog.deleteLater()

    def test_refresh_rebuilds_presentation_with_unsaved_values_and_keeps_autosave(self):
        class SwitchableView(Plugin):
            enabled = True

            def recording_settings_view(self, parent, controls):
                if not self.enabled:
                    return None
                view = QWidget(parent)
                layout = QVBoxLayout(view)
                for control in controls.values():
                    layout.addWidget(control)
                return view

        plugin = SwitchableView()
        dialog = SettingsDialog(dict(DEFAULT_SETTINGS), {}, preview=True,
                                plugin_manager=SimpleNamespace(plugins=[plugin], enabled=None))
        requests = []
        dialog.auto_save.requested.connect(requests.append)
        try:
            dialog.nav.setCurrentRow(dialog.PAGE_INDEX['recording'])
            previous = dialog.recording_page
            dialog.auto_save.start()
            previous.bitrate.setValue(7100)
            plugin.enabled = False
            previous.presentation_refresh_requested.emit()
            previous.presentation_refresh_requested.emit()
            QCoreApplication.sendPostedEvents(None, QEvent.MetaCall)
            page = dialog.recording_page
            self.assertIsNot(page, previous)
            self.assertIs(dialog.stack.currentWidget(), page)
            self.assertIs(page.layout().itemAt(0).widget(), page.scroll)
            self.assertTrue(page.scroll.isAncestorOf(page.directory))
            self.assertEqual(page.bitrate.value(), 7100)
            self.assertEqual(page.codec.currentData(), 'h264')

            page.segment_minutes.setValue(25)
            dialog.auto_save.flush()
            self.assertEqual(requests[-1]['settings']['recording_bitrate'], 7100)
            self.assertEqual(requests[-1]['settings']['recording_segment_minutes'], 25)
            dialog.auto_save.acknowledge()
            page.bitrate.setValue(7900)
            self.assertTrue(dialog.auto_save.timer.isActive())
            plugin.enabled = True
            page.presentation_refresh_requested.emit()
            QCoreApplication.sendPostedEvents(None, QEvent.MetaCall)
            replaced = dialog.recording_page
            self.assertIsNot(replaced, page)
            self.assertEqual(replaced.values()['recording_bitrate'], 7900)
            self.assertEqual(dialog.settings()['recording_segment_minutes'], 25)
            self.assertIs(dialog.stack.currentWidget(), replaced)
        finally:
            dialog.auto_save.stop()
            dialog.deleteLater()


if __name__ == '__main__':
    unittest.main()
