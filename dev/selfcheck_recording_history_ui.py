"""Offscreen checks for recording settings and their embedded history page."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['DDM_NO_SAVE'] = '1'

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QPushButton, QScrollArea, QVBoxLayout, QWidget
from ddm import config, theme
from ddm.dialogs import SettingsDialog
from ddm.plugin_types import Plugin
from ddm.recording_history_page import RecordingHistoryPage
from ddm.settings_navigation import SettingsLinkButton
from ddm.settings_search import CATALOG, reveal_setting
from ddm.sidebar_monitor_menu import StreamerMonitorMenu

APP = QApplication.instance() or QApplication([])


def entry(key, state, **values):
    item = dict(id=str(key), name='晚风电台', room_id='986752', title='周末音乐分享会',
                started_at=1798704000 - key * 3600, duration=3754, status=state,
                path='', folder='D:/直播录像', error='', retryable=state in ('failed', 'interrupted'))
    return {**item, **values}


class RecordingHistoryTests(unittest.TestCase):
    def setUp(self):
        theme.configure_appearance({'appearance_font_size': 13})
        theme.apply('dark')
        self.entries = []
        self.history = SimpleNamespace(entries=lambda: [dict(e) for e in self.entries])
        self.host = QMainWindow()
        self.host.settings = dict(config.DEFAULT_SETTINGS, settings_panel_motion=False)
        self.host.recorder = SimpleNamespace(history=self.history, settings=self.host.settings, retry_recording=Mock())
        self.host.show()

    def tearDown(self):
        self.host.close()
        self.host.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def open_settings(self):
        settings = SettingsDialog(self.host.settings, {}, self.host, preview=True)
        settings.nav.setCurrentRow(settings.PAGE_INDEX['recording'])
        settings.resize(980, 720)
        settings.show()
        settings.stack.finish_transition()
        APP.processEvents()
        return settings

    def open_history(self):
        page = RecordingHistoryPage(self.host, self.host.recorder)
        self.host.setCentralWidget(page)
        APP.processEvents()
        self.assertTrue(page.isVisible())
        self.assertFalse(page.isWindow())
        return page

    def preview(self, widget, name):
        folder = os.environ.get('DDM_RECORDING_PREVIEW')
        if folder:
            Path(folder).mkdir(parents=True, exist_ok=True)
            self.assertTrue(widget.grab().save(str(Path(folder) / f'history-{name}.png')))

    def test_entry_in_recording_settings_only(self):
        menu = StreamerMonitorMenu(QPushButton(self.host))
        self.assertNotIn('录制历史', [button.text() for button in menu.findChildren(QPushButton)])
        self.entries.extend([entry(1, 'saved', path='D:/直播录像/晚风.mp4'),
                             entry(2, 'interrupted', name='小满的日常', title='一起看日落')])
        settings = self.open_settings()
        page = settings.recording_page
        self.assertIsNone(page.history_page)
        button = page.history_button
        self.assertIn('录制历史', dict(CATALOG['recording'])['保存与空间'].split('|'))
        storage = page.sections.section('storage')
        labels = {label.text(): label for label in storage.findChildren(QLabel)}
        caption, snapshot = labels['录制历史'], labels['截图保存目录']
        self.assertIs(caption.buddy(), button)
        self.assertIsInstance(button, SettingsLinkButton)
        self.assertEqual(button.text(), '查看记录')
        self.assertEqual(button.objectName(), 'SettingsRelatedAction')
        self.assertFalse(button.property('settingsLink'))

        def bounds(widget):
            return QRect(widget.mapTo(storage, QPoint()), widget.size())

        self.assertEqual(bounds(caption).left(), bounds(snapshot).left())
        self.assertEqual(bounds(button).right(), bounds(snapshot.buddy()).right())
        self.assertFalse(bounds(caption).intersects(bounds(snapshot)))
        self.assertTrue(button.isVisible())
        page.scroll.ensureWidgetVisible(snapshot.buddy(), 0, 18)
        APP.processEvents()
        self.preview(settings, 'settings')
        page.directory.setText('D:/临时录制目录')
        page.recording_enabled.setChecked(False)
        page.replay_enabled.setChecked(False)
        draft = page.values()
        reveal_setting(page, '保存与空间', '录制历史')
        self.assertIs(settings.focusWidget(), button)
        windows = {w for w in APP.topLevelWidgets() if w.isVisible()}
        QTest.mouseClick(button, Qt.LeftButton)
        APP.processEvents()
        history = page.history_page
        self.assertIsInstance(history, RecordingHistoryPage)
        self.assertEqual(settings.nav.currentRow(), settings.PAGE_INDEX['recording'])
        self.assertTrue(settings.nav.isVisible())
        self.assertIs(settings.stack.currentWidget(), page)
        self.assertTrue(history.isVisible() and history.back_button.isVisible())
        self.assertTrue(page.isAncestorOf(history))
        self.assertTrue(page.scroll.isHidden())
        self.assertEqual(history.geometry(), page.contentsRect())
        self.assertIs(history.window(), settings)
        self.assertEqual({w for w in APP.topLevelWidgets() if w.isVisible()}, windows)
        self.assertIs(history.recorder, self.host.recorder)
        self.preview(settings, 'embedded')
        back = Mock()
        history.backRequested.connect(back)
        QTest.mouseClick(history.back_button, Qt.LeftButton)
        APP.processEvents()
        back.assert_called_once_with()
        self.assertFalse(history.isVisible() or history.timer.isActive())
        self.assertTrue(page.scroll.isVisible() and button.isVisible())
        self.assertIs(settings.recording_page, page)
        self.assertEqual(page.values(), draft)
        page.recording_enabled.click()
        self.assertTrue(page.directory.isEnabled())
        page.show_history(record_id='2')
        self.assertIs(page.history_page, history)
        self.assertTrue(history.timer.isActive())
        self.assertEqual(history._current()['id'], '2')
        page.show_settings()
        self.assertTrue(page.scroll.isVisible())

    def test_leaving_recording_stops_history_even_when_worker_keeps_stack_visible(self):
        settings = self.open_settings()
        page = settings.recording_page
        index = settings.PAGE_INDEX['recording']
        for other in (-1, settings.PAGE_INDEX['general']):
            page.show_history()
            self.assertTrue(page.history_page.timer.isActive())
            settings.nav.setCurrentRow(other)
            APP.processEvents()
            self.assertFalse(page.history_page.timer.isActive())
            settings.nav.setCurrentRow(index)
            settings.stack.finish_transition()
            APP.processEvents()
            self.assertTrue(page.scroll.isVisible())
            self.assertFalse(page.history_page.isVisible())

    def test_search_returns_from_history_to_recording_controls(self):
        settings = self.open_settings()
        page = settings.recording_page
        for label, control in (('录制历史', page.history_button), ('保存目录', page.directory)):
            page.show_history()
            self.assertTrue(page.history_page.isVisible())
            settings._open_search_result(settings.PAGE_INDEX['recording'], '保存与空间', label)
            APP.processEvents()
            self.assertFalse(page.history_page.isVisible())
            self.assertTrue(control.isVisible())
            self.assertIs(settings.focusWidget(), control)

    def test_plugin_management_keeps_history_accessible(self):
        settings = self.open_settings()
        page = settings.recording_page
        page.set_managed(True, '录制插件', shortcut=True)
        APP.processEvents()
        button = page.history_button
        self.assertTrue(button.isEnabled() and button.isVisible())
        self.assertTrue(page.management_card.isAncestorOf(button))
        self.assertFalse(page.directory.isEnabled())
        button.click()
        self.assertTrue(page.history_page.isVisible())
        page.history_page.back_button.click()
        self.assertTrue(page.management_button.isVisible() and button.isEnabled())
        self.assertFalse(page.directory.isEnabled())

    def test_detached_host_stack_and_legacy_plugin_view(self):
        class LegacyView(Plugin):
            def recording_settings_view(self, parent, controls):
                scroll = QScrollArea(parent)
                body = QWidget()
                QVBoxLayout(body).addWidget(controls['segment_stepper'])
                scroll.setWidget(body)
                return scroll

        settings = SettingsDialog(self.host.settings, {}, self.host, preview=True, hosted=True,
                                  plugin_manager=SimpleNamespace(plugins=[LegacyView()]))
        stack = settings.stack
        stack.setParent(None, Qt.FramelessWindowHint)
        try:
            stack.setProperty('embeddedSettings', True)
            settings.nav.setCurrentRow(settings.PAGE_INDEX['recording'])
            stack.show()
            stack.finish_transition()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            APP.processEvents()
            page = settings.recording_page
            self.assertIs(page.scroll.widget().layout().itemAt(0).widget(), page.segment_field)
            self.assertTrue(page.history_button.isVisible())
            page.history_button.click()
            APP.processEvents()
            history = page.history_page
            self.assertIsInstance(history, RecordingHistoryPage)
            self.assertIs(history.recorder, self.host.recorder)
            self.assertIs(history.window(), stack)
            self.assertFalse(history.isWindow() or page.scroll.isVisible() or page.history_button.isVisible())
            self.assertTrue(history.isVisible())
            self.assertTrue(stack.isVisible())
            history.back_button.click()
            self.assertTrue(page.scroll.isVisible() and page.history_button.isVisible())
            self.assertIs(page.scroll.widget().layout().itemAt(0).widget(), page.segment_field)
        finally:
            stack.setParent(settings)

    def test_empty_and_storage_warning(self):
        dialog = self.open_history()
        self.assertTrue(dialog.timer.isActive())
        self.assertTrue(dialog.empty.isVisible())
        self.assertTrue(dialog.details.isHidden() and dialog.retry.isHidden() and dialog.locate.isHidden())
        self.assertTrue(dialog.warning.isHidden())
        self.preview(dialog, 'empty')
        self.history.warning = '历史目录不可写 <b>只读</b>'
        dialog.timer.timeout.emit()
        self.assertTrue(dialog.warning.isVisible())
        self.assertEqual(dialog.warning.textFormat(), Qt.PlainText)
        self.history.warning = ''
        dialog.refresh()
        self.assertTrue(dialog.warning.isHidden())
        dialog.hide()
        self.assertFalse(dialog.timer.isActive())

    def test_unresolved_entries_survive_refresh_and_keep_selection(self):
        self.entries.extend(entry(i, 'saved') for i in range(200))
        self.entries.append(entry(200, 'interrupted', title='<b>中断</b>'))
        dialog = self.open_history()
        self.assertEqual(dialog.list.count(), 201)
        dialog.list.setCurrentRow(200)
        self.assertIn('<b>中断</b>', dialog.details.toPlainText())
        self.assertEqual(dialog.retry.text(), '尝试恢复')
        self.entries.insert(0, entry(-1, 'recording'))
        dialog.timer.timeout.emit()
        self.assertEqual(dialog.list.currentRow(), 201)
        self.assertIn('01:02:34', dialog.list.item(201).text())
        self.entries[-1].update(duration=0)
        dialog.refresh()
        self.assertIn('时长待确认', dialog.list.item(201).text())
        self.entries[-1].update(retryable=False, error='原始分段已丢失')
        dialog.refresh()
        self.assertTrue(dialog.retry.isHidden())
        self.assertIn('原始分段已丢失', dialog.details.toPlainText())
        dialog.list.setCurrentRow(0)
        dialog.details.selectAll()
        self.entries[0]['duration'] += 2
        dialog.refresh()
        self.assertIn('01:02:36', dialog.list.item(0).text())
        self.assertTrue(dialog.details.textCursor().hasSelection())
        self.entries.clear()
        dialog.refresh()
        self.assertTrue(dialog.empty.isVisible())

    def test_retry_and_reveal(self):
        with TemporaryDirectory() as folder:
            parts = Path(folder) / '.ddm-parts'
            parts.mkdir()
            video = Path(folder) / 'video.mp4'
            video.touch()
            row = entry(1, 'failed', folder=folder, error='导出失败', path=str(video))
            self.entries.append(row)
            dialog = self.open_history()
            self.assertEqual(dialog.retry.text(), '重新导出')
            self.assertIn(str(video), dialog.details.toPlainText())
            self.assertIn(str(parts), dialog.details.toPlainText())
            with patch('ddm.recording_history_page.QDesktopServices.openUrl', return_value=True) as opened:
                dialog.locate.click()
                self.assertEqual(Path(opened.call_args.args[0].toLocalFile()), parts)
            retry = self.host.recorder.retry_recording
            retry.return_value = '<b>空间不足</b>'
            dialog.retry.click()
            self.assertIn(retry.return_value, dialog.details.toPlainText())
            self.assertTrue(dialog.retry.isEnabled())
            retry.reset_mock()

            def submit(key):
                self.assertFalse(dialog.retry.isEnabled())
                row.update(status='retrying', retryable=False, error='')
                return ''

            retry.side_effect = submit
            dialog.retry.click()
            dialog.retry.click()
            retry.assert_called_once_with('1')
            self.assertTrue(dialog.retry.isHidden())
            row.update(status='saved', path=str(video), error='已跳过未写完的尾段')
            dialog.refresh()
            self.assertIn(str(video), dialog.details.toPlainText())
            self.assertIn('说明  已跳过未写完的尾段', dialog.details.toPlainText())
            with patch('ddm.recording_history_page.reveal_file') as reveal:
                dialog.locate.click()
                reveal.assert_called_once_with(video)

    def test_history_layout(self):
        self.entries.extend([
            entry(0, 'recording', name='蓝鲸观察室', title='海底世界与珊瑚礁'),
            entry(1, 'exporting', name='时光剧场', title='夜场特别节目'),
            entry(2, 'failed', error='保存目录空间不足，已保留原始分段。'),
            entry(3, 'interrupted', name='小满的日常', title='一起看日落'),
            entry(4, 'saved', name='星野', title='星空摄影入门', path='D:/直播录像/星空.mp4'),
            entry(5, 'retrying', name='山海之间', title='直播标题' * 80),
        ])
        dialog = self.open_history()
        dialog.list.setCurrentRow(2)
        for mode, size, width in (('dark', 13, 680), ('light', 20, 390)):
            theme.configure_appearance({'appearance_font_size': size})
            theme.apply(mode)
            self.host.resize(width, 600)
            APP.processEvents()
            self.assertEqual(dialog.width(), width)
            self.assertEqual(dialog.list.horizontalScrollBar().maximum(), 0)
            self.assertGreaterEqual(dialog.list.sizeHintForRow(0), dialog.list.fontMetrics().height() * 2)
            for control in (dialog.back_button, dialog.locate, dialog.retry):
                self.assertTrue(control.isVisible())
                self.assertGreaterEqual(control.width(), control.fontMetrics().horizontalAdvance(control.text()))
                self.assertTrue(dialog.rect().contains(control.geometry()))
            self.preview(dialog, f'{mode}-{width}')


if __name__ == '__main__':
    unittest.main()
