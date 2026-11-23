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


if __name__ == '__main__':
    unittest.main()
