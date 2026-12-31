"""Offline update-page layout, action and automatic-save regression checks."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtGui import QFontDatabase, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox
from ddm import config, theme, version
from ddm.app_update_ui import AppUpdatePage
from ddm.cache_settings import ImageCachePanel
from ddm.data_settings import DataSettingsPage
from ddm.ui import ActionButton, ToggleSwitch


class GuideUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from ddm import guide_updates, release_history
        self.guide = guide_updates
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='ddm-guide-updates-')))
        self.history = self.root / 'release-history.json'
        self.notes = self.root / 'docs/releases/RELEASE-v8.3.2.md'
        self.notes.parent.mkdir(parents=True)
        stack.enter_context(patch.object(guide_updates, '__file__', str(self.root / 'ddm/guide_updates.py')))
        stack.enter_context(patch.object(sys, 'executable', str(self.root / 'app.exe')))
        stack.enter_context(patch.object(release_history, '_HISTORY', self.history))
        stack.enter_context(patch.object(version, 'VERSION', '8.3.2'))
        stack.enter_context(patch.object(version, 'UPDATE_REVISION', 0))
        stack.enter_context(patch.object(sys, 'frozen', False, create=True))
        self.history.write_text(json.dumps([
            dict(tag='v8.4', published_on='2026-04-01', points=['其他版本']),
            dict(tag='v8.3.2', published_on='2026-03-01', points=['当前摘要']),
        ]), encoding='utf-8')

    def test_current_uses_matching_history_and_source_notes(self):
        text = '# DD监控室CE v8.3.2 更新说明\n\n- 说明正文。'
        self.notes.write_text(text, encoding='utf-8-sig')
        self.assertEqual(self.guide.current_release(), ('v8.3.2', '2026-03-01', ['当前摘要'], text))
        self.notes.write_text('# DD监控室CE v8.4 更新说明\n\n- 错误正文。', encoding='utf-8')
        self.assertEqual(self.guide.current_release(), ('v8.3.2', '2026-03-01', ['当前摘要'], ''))

    def test_broken_history_and_source_fall_back_to_packaged_notes(self):
        self.history.write_text('{', encoding='utf-8')
        self.notes.write_bytes(b'\xff')
        self.assertEqual(self.guide.current_release(), ('v8.3.2', '', [], ''))
        text = '# 当前版本\n\n- 离线摘要。附加细节。'
        (self.root / self.notes.name).write_text(text, encoding='utf-8')
        self.assertEqual(self.guide.current_release(), ('v8.3.2', '', ['离线摘要。'], text))

    def test_cumulative_source_hotfix_and_higher_offer_use_different_notes(self):
        version.UPDATE_REVISION = 2
        self.notes.write_text('累计正文', encoding='utf-8')
        self.assertEqual(self.guide.current_release(), ('v8.3.2-hotfix.2', '2026-03-01', ['当前摘要'], '累计正文'))
        offer = dict(version='8.3.2', revision=3, release_tag='v8.3.2', notes='- 新修复。',
                     published_at='2026-03-01T19:00:00Z')
        self.assertEqual(self.guide.available_release(offer),
                         ('v8.3.2-hotfix.3', '2026-03-02', ['新修复。'], '- 新修复。'))

    def test_packaged_standalone_hotfix_ignores_base_version_summary(self):
        sys.frozen = True
        (self.root / 'ddm-build.json').write_text(json.dumps(dict(version='8.3.2', revision=2)), encoding='utf-8')
        text = '# DD监控室CE v8.3.2-hotfix.2 更新说明\n\n- 独立热修。'
        (self.root / self.notes.name).write_text(text, encoding='utf-8')
        self.assertEqual(self.guide.current_release(), ('v8.3.2-hotfix.2', '', ['独立热修。'], text))
        self.assertIsNone(self.guide.available_release(dict(version='8.3.2', revision=2)))
        self.assertEqual(self.guide.available_release(dict(version='8.3.2', release_tag='v8.3.2-hotfix.10'))[0],
                         'v8.3.2-hotfix.10')

    def test_rejects_old_or_mismatched_or_invalid_offers(self):
        for offer in (None, {}, dict(version='8.3.2'), dict(version='8.3.1', revision=99),
                      dict(version='8.5', release_tag='v8.4'), dict(version='8.5', release_tag=8),
                      dict(version='8.5', revision=2, release_tag='v8.5-hotfix.1'),
                      dict(version='8.5-preview.1'), dict(version=9)):
            with self.subTest(offer=offer):
                self.assertIsNone(self.guide.available_release(offer))
        for invalid in (-1, '3', True, 2.0, {}, None):
            with self.subTest(revision=invalid):
                self.assertIsNone(self.guide.available_release(dict(version='8.5', revision=invalid)))


class UpdateSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        font_id = QFontDatabase.addApplicationFont(str(
            Path(__file__).resolve().parents[1] / 'ddm/assets/fonts/SourceHanSansSC-Regular.otf'))
        cls.font_family = QFontDatabase.applicationFontFamilies(font_id)[0]

    def setUp(self):
        self.stack = ExitStack()
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(prefix='ddm-update-settings-')))
        self.stack.enter_context(patch.object(config, 'REPO', str(self.root)))
        self.stack.enter_context(patch.object(config, 'CONFIG_PATH', str(self.root / 'config.json')))
        self.stack.enter_context(patch.object(config, 'data_root', return_value=str(self.root / 'data')))
        self.stack.enter_context(patch('ddm.app_update_ui.update_install.result_message', return_value=''))
        self.stack.enter_context(patch.object(ImageCachePanel, 'refresh'))
        notes = self.root / 'docs/releases' / f'RELEASE-v{version.VERSION}.md'
        notes.parent.mkdir(parents=True)
        notes.write_text('# 当前版本说明\n\n离线说明夹具。', encoding='utf-8')
        self.pages = []
        self.appearance()

    def tearDown(self):
        for page in self.pages:
            if isinstance(page, AppUpdatePage):
                page.stop()
            page.close()
            page.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.stack.close()
        theme.configure_appearance({'appearance_font': '', 'appearance_font_size': 13})
        theme.apply('dark')

    def appearance(self, mode='dark', size=13):
        theme.configure_appearance({'appearance_font': self.font_family, 'appearance_font_size': size})
        theme.apply(mode)

    def page(self, *, frozen=True, width=1100, height=800):
        self.stack.enter_context(patch.object(sys, 'frozen', frozen, create=True))
        page = AppUpdatePage({'auto_update': True})
        self.pages.append(page)
        page.resize(width, height)
        page.show()
        self.app.processEvents()
        return page

    @staticmethod
    def offer():
        return dict(version='9.9.9', revision=2, size=12 * 1024 * 1024,
                    notes='# 更新内容\n\n下载和进度显示离线夹具。')

    def test_catalog_refresh_allows_restart_but_active_plugin_install_blocks_it(self):
        from ddm.dialogs import SettingsDialog
        dialog = SettingsDialog(config.DEFAULT_SETTINGS, {})
        try:
            plugin = dialog.plugin_page
            plugin._files_changed = True
            store = plugin.store_page
            store._jobs.append(Mock(key=None))  # Automatic catalog query.
            dialog._update_save_button()
            self.assertTrue(dialog.confirm_button.isEnabled())
            store.downloads.jobs.append(Mock(key='fixture'))
            dialog._update_save_button()
            self.assertFalse(dialog.confirm_button.isEnabled())
        finally:
            store._jobs.clear()
            store.downloads.jobs.clear()
            dialog.reject()
            dialog.deleteLater()

    def test_export_and_import_restore_settings_and_merge_followed_cards(self):
        from ddm import state_backup

        source = {
            'settings': {'default_volume': 57, 'appearance_accent': '#3582c4', 'recording_dir': 'private-path',
                         'streamer_defaults': {'1002': {'volume': 31, 'token': 'private-token'}}},
            'ui': {'shortcuts': {'audio_cycle': 'K'}, 'layout': '1x2'},
            'rooms': ['1001', '1002', '1003'], 'pinned': ['1001', '1003'],
            'import_order': ['1003', '1002', '1001'], 'custom_order': ['1002', '1003', '1001'],
            'follow_folders': [dict(id='backup-folder', name='备份分组', rooms=['1001', '1002'])],
            'sessdata': 'source-secret', 'plugins': {'test': {'cookie': 'plugin-secret'}},
            'suspended_platform_rooms': {'fixture': {
                'rooms': [{'room_id': 'fixture:room', 'index': 1}],
                'platform_rooms': {'fixture:room': {'uname': '备份主播', 'platform': 'fixture',
                                                     'playback_mode': 'stream', 'token': 'platform-secret'}}}},
        }
        target = {
            'version': 1, 'sessdata': 'local-secret', 'plugins': {'local': {'active': True}},
            'settings': {'default_volume': 40, 'recording_dir': 'local-path'},
            'ui': {'shortcuts': {'mute': 'N'}, 'layout': '2x2'},
            'rooms': ['1001', '1004'], 'pinned': ['1004'], 'custom_order': ['1004', '1001'],
            'follow_folders': [dict(id='local-folder', name='本机分组', rooms=['1001', '1004'])],
        }
        path = Path(config.CONFIG_PATH)
        path.write_text(json.dumps(target), encoding='utf-8')
        destination = self.root / 'backup.json'
        page = DataSettingsPage(state_provider=lambda: source)
        self.pages.append(page)
        page.resize(760, 650)
        page.show()
        self.app.processEvents()
        backup = page.backup
        page.scroll.ensureWidgetVisible(backup.export_button)
        self.assertTrue(backup.isVisible())
        with patch('ddm.settings_backup_ui.QFileDialog.getSaveFileName',
                   return_value=(str(destination.with_suffix('')), '')):
            backup.export_button.click()
        exported = destination.read_text(encoding='utf-8')
        for private in ('source-secret', 'plugin-secret', 'private-path', 'private-token', 'platform-secret'):
            self.assertNotIn(private, exported)
        self.assertIn('已导出设置和 4 张关注卡片', backup.status.text())

        pending = state_backup.pending_path(path)
        with patch('ddm.settings_backup_ui.QFileDialog.getOpenFileName', return_value=(str(destination), '')):
            with patch('ddm.settings_backup_ui.QMessageBox.question', return_value=QMessageBox.No):
                backup.import_button.click()
            self.assertFalse(pending.exists())
            with patch('ddm.settings_backup_ui.QMessageBox.question', return_value=QMessageBox.Yes):
                backup.import_button.click()
        self.assertTrue(pending.is_file())
        self.assertEqual(json.loads(path.read_text(encoding='utf-8')), target)

        restored = state_backup.restore_pending(path, target)
        self.assertFalse(pending.exists())
        self.assertEqual(json.loads(path.read_text(encoding='utf-8')), restored)
        self.assertEqual(json.loads(path.with_suffix('.json.bak').read_text(encoding='utf-8')), target)
        self.assertEqual(restored['settings']['default_volume'], 57)
        self.assertEqual(restored['settings']['appearance_accent'], '#3582c4')
        self.assertEqual(restored['settings']['recording_dir'], 'local-path')
        self.assertEqual(restored['ui'], {'shortcuts': {'mute': 'N', 'audio_cycle': 'K'}, 'layout': '2x2'})
        self.assertEqual(restored['sessdata'], 'local-secret')
        self.assertEqual(restored['plugins'], target['plugins'])
        self.assertEqual(restored['rooms'], ['1001', '1004', '1002', '1003', 'fixture:room'])
        self.assertEqual(restored['pinned'], ['1004', '1003'])
        self.assertEqual(restored['import_order'], ['1001', '1004', '1003', '1002', 'fixture:room'])
        self.assertEqual(restored['custom_order'], ['1004', '1001', '1002', '1003', 'fixture:room'])
        folders = {folder['id']: folder for folder in restored['follow_folders']}
        self.assertEqual(folders['local-folder']['rooms'], ['1001', '1004'])
        self.assertEqual(folders['backup-folder']['rooms'], ['1002'])
        self.assertEqual(restored['platform_rooms']['fixture:room']['uname'], '备份主播')
        self.assertEqual(state_backup.merge_backup(restored, state_backup.read_backup(destination)), restored)

    def test_failed_restore_can_retry_without_losing_local_configuration(self):
        from ddm import state_backup

        path = Path(config.CONFIG_PATH)
        original = {'version': 1, 'settings': {'default_volume': 40}, 'rooms': ['1001']}
        path.write_text(json.dumps(original), encoding='utf-8')
        source = {'settings': {'default_volume': 51}, 'rooms': ['1002']}
        state_backup.stage_restore(path, state_backup.make_backup(source))
        with patch('ddm.state_backup.os.replace', side_effect=PermissionError('fixture')):
            with self.assertRaises(PermissionError):
                state_backup.restore_pending(path, original)
        self.assertEqual(json.loads(path.read_text(encoding='utf-8')), original)
        self.assertTrue(state_backup.pending_path(path).is_file())
        self.assertEqual(list(path.parent.glob('.ddm-backup-*')), [])
        restored = state_backup.restore_pending(path, original)
        self.assertEqual(restored['rooms'], ['1001', '1002'])
        self.assertEqual(restored['settings']['default_volume'], 51)
        self.assertFalse(state_backup.pending_path(path).is_file())

    def test_invalid_backup_and_protected_export_leave_configuration_unchanged(self):
        from ddm import state_backup

        path = Path(config.CONFIG_PATH)
        path.write_text('{"version": 1}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '正在使用的配置'):
            state_backup.export_backup(path, {}, path)
        bad = self.root / 'invalid.json'
        bad.write_text('{"format": "other", "version": 1}', encoding='utf-8')
        page = DataSettingsPage()
        self.pages.append(page)
        with (patch('ddm.settings_backup_ui.QFileDialog.getOpenFileName', return_value=(str(bad), '')),
              patch('ddm.settings_backup_ui.QMessageBox.question') as confirm):
            page.backup.import_button.click()
        confirm.assert_not_called()
        self.assertIn('导入失败', page.backup.status.text())
        self.assertFalse(state_backup.pending_path(path).exists())
        self.assertEqual(path.read_text(encoding='utf-8'), '{"version": 1}')

    def test_shared_controls_fixed_header_inline_notes_and_no_storage_controls(self):
        page = self.page()
        self.assertIsInstance(page.auto, ToggleSwitch)
        for button in (page.check, page.action, page.release_button):
            self.assertIsInstance(button, ActionButton)
        self.assertTrue(page.auto.isChecked())
        self.assertEqual(page.values(), {'auto_update': True})
        labels = page.version_section.findChildren(QLabel)
        self.assertNotIn('发现新版时提醒，由你决定何时下载和安装。', [label.text() for label in labels])
        self.assertNotIn('接收插件 Preview 更新', [label.text() for label in page.findChildren(QLabel)])
        self.assertEqual(page.auto.toolTip(), '启动时检查，之后每 12 小时检查一次。下载和重启由你确认。')
        label = next(label for label in labels if label.buddy() is page.auto)
        self.assertEqual(label.toolTip(), page.auto.toolTip())
        self.assertEqual(label.text(), '自动检查更新')
        self.assertIsNone(page.findChild(DataSettingsPage))
        self.assertNotIn('导出设置与关注…', [button.text() for button in page.findChildren(ActionButton)])
        self.assertIn('离线说明夹具', page.notes.toPlainText())
        self.assertIs(page.notes_title, page.notes_section.layout().itemAt(0).widget())
        self.assertTrue(page.notes.openExternalLinks())
        self.assertGreaterEqual(page.notes.height(), page.notes.document().size().height())
        self.assertEqual(page.notes.verticalScrollBar().maximum(), 0)
        heading = page.layout().itemAt(0).layout()
        self.assertEqual(heading.count(), 1)
        header = heading.itemAt(0).widget()
        self.assertEqual(header.text(), '软件更新')
        self.assertFalse(page.scroll.isAncestorOf(header))
        top = header.mapTo(page, QPoint())
        page.scroll.verticalScrollBar().setValue(page.scroll.verticalScrollBar().maximum())
        self.app.processEvents()
        self.assertEqual(header.mapTo(page, QPoint()), top)
        with patch('ddm.app_update_ui.QDesktopServices.openUrl') as open_url:
            page.release_button.click()
            self.assertTrue(open_url.call_args.args[0].toString().endswith('/releases'))

    def test_disabled_update_action_is_legible_in_light_theme(self):
        self.appearance('light')

        def check_text(button):
            self.assertFalse(button.isEnabled())
            image = button.grab().toImage()
            # Exclude the rounded border; only the text should darken the white centre.
            ink = sum(image.pixelColor(x, y).lightness() < 160
                      for y in range(image.height() // 4, 3 * image.height() // 4)
                      for x in range(image.width() // 5, 4 * image.width() // 5))
            self.assertGreater(ink, 10, button.text())

        check_text(self.page(frozen=False).action)
        page = self.page()
        check_text(page.action)
        page._busy(True)
        check_text(page.action)
        page._release_ready(None)
        check_text(page.action)
        self.appearance('dark')
        self.appearance('light')
        self.app.processEvents()
        check_text(page.action)

    def test_source_and_exe_idle_busy_and_release_states(self):
        source = self.page(frozen=False)
        self.assertEqual(source.status.text(), '源码版可检查更新，需从仓库获取新版。')
        self.assertFalse(source.action.isEnabled())
        source._release_ready(self.offer())
        self.assertIn('源码', source.status.text())
        self.assertIn('9.9.9', source.notes_title.text())
        with patch.object(source, 'start') as start:
            source.download_update()
            start.assert_not_called()
        exe = self.page()
        self.assertEqual(exe.status.text(), '')
        self.assertFalse(exe.action.isEnabled())
        self.assertTrue(exe.check.isEnabled())
        exe._busy(True)
        self.assertFalse(exe.check.isEnabled())
        self.assertIn('检查中', exe.action.text())
        exe._release_ready(None)
        self.assertIn('最新', exe.action.text())
        self.assertFalse(exe.action.isEnabled())
        exe._release_ready(self.offer())
        self.assertTrue(exe.action.isEnabled())
        self.assertEqual(exe.action.text(), '下载更新')
        self.assertIn('9.9.9', exe.notes_title.text())

    def test_website_current_release_displays_notes_without_another_github_request(self):
        from selfcheck_hotfix_updates import manifest
        from selfcheck_online import Response
        from ddm import online
        page = self.page()
        client = Mock()
        entry = manifest(1, version.VERSION)
        client.get.side_effect = [online.requests.ConnectTimeout(), Response(data=json.dumps(entry).encode())]
        with patch.object(page, 'start') as start:
            page.check_update()
        with patch.object(online, 'session') as session, patch('ddm.app_update_ui.running_revision', return_value=1):
            session.return_value.__enter__.return_value = client
            result = start.call_args.args[0](lambda: False, Mock())
        self.assertEqual(result, (None, entry['notes']))
        self.assertEqual(client.get.call_count, 2)
        page._check_ready(result)
        self.assertFalse(page.action.isEnabled())
        self.assertIn(entry['notes'], page.notes.toPlainText())

    def test_check_download_prepare_retry_and_explicit_restart_keep_business_contract(self):
        page = self.page()
        offer = self.offer()
        operations = []
        with patch.object(page, 'start', side_effect=lambda operation, callback: operations.append((operation, callback))):
            page.check_update()
        with (patch('ddm.app_update_ui.online.session') as session,
              patch('ddm.app_update_ui.online.app_release', return_value=offer) as release,
              patch('ddm.app_update_ui.running_revision', return_value=1)):
            cancelled = Mock(return_value=False)
            result = operations.pop()[0](cancelled, Mock())
            release.assert_called_once_with(session.return_value.__enter__.return_value, version.VERSION, 1,
                                            cancelled=cancelled, include_current=True)
        page._check_ready(result)
        self.assertIs(page.offer, offer)
        with patch.object(page, 'start', side_effect=lambda operation, callback: operations.append((operation, callback))):
            page.download_update()
        state = dict(received=1024, total=4096, speed=512, percent=25, phase='downloading')
        page._transfer_progress(state)
        reason = '下载连接提前中断，文件未接收完整，请检查网络或代理后重试'
        page._failed((None, reason))
        self.assertEqual(page.action.text(), '重试')
        self.assertIn('文件未接收完整', page.download_progress.failure.text())
        self.assertIn('文件未接收完整', page.status.text())
        operation, callback = operations.pop()
        plan = self.root / 'plan.json'
        plan.write_text(json.dumps({'elevate': True}), encoding='utf-8')
        with (patch('ddm.app_update_ui.online.session'),
              patch('ddm.app_update_ui.online.download', return_value=self.root / 'app.zip') as download,
              patch('ddm.app_update_ui.update_install.prepare', return_value=str(plan)) as prepare):
            cancelled, progress = Mock(return_value=False), Mock()
            prepared = operation(cancelled, progress)
            self.assertIs(download.call_args.args[3], cancelled)
            self.assertIs(download.call_args.args[4], progress)
            self.assertEqual(prepare.call_args.kwargs['expected_revision'], 2)
            self.assertEqual(prepare.call_args.kwargs['data_root'], str(self.root / 'data'))
        saved = Mock()
        page.saveRequested.connect(saved)
        callback(prepared)
        page._busy(False)
        self.assertEqual(page.action.text(), '重启并更新')
        self.assertTrue(page.action.property('updateReady'))
        self.assertFalse(page.action.icon().isNull())
        self.assertEqual(page.status.text(), '更新包已就绪。重启前会保存设置并结束录制。'
                         ' 更新程序文件时将请求管理员授权；取消授权会保留原版本。')
        saved.assert_not_called()
        self.assertFalse(page.install_requested)
        page.download_update()
        saved.assert_called_once()
        self.assertTrue(page.install_requested)
        with patch('ddm.app_update_ui.update_install.discard_plan') as discard:
            page.stop()
            discard.assert_not_called()

    def test_closing_discards_unrequested_prepared_plan(self):
        page = self.page()
        page.plan_path = str(self.root / 'prepared.json')
        with patch('ddm.app_update_ui.update_install.discard_plan') as discard:
            page.stop()
            discard.assert_called_once_with(str(self.root / 'prepared.json'), str(self.root))
        self.assertTrue(page.stopping)
        self.assertEqual(page.plan_path, '')

    def test_wide_narrow_large_font_and_progress_keep_left_anchor(self):
        for mode, size, width in (('dark', 13, 1100), ('light', 13, 560),
                                  ('dark', 20, 560), ('dark', 20, 500), ('light', 20, 1100)):
            with self.subTest(mode=mode, size=size, width=width):
                self.appearance(mode, size)
                page = self.page(width=width)
                page._release_ready(self.offer())
                self.app.processEvents()
                anchor = page.action.mapTo(page, QPoint()).x()
                self.assertLess(anchor, page.check.mapTo(page, QPoint()).x())
                self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0)
                self.assertLessEqual(page.version_section.width(), page.scroll.viewport().width())
                self.assertLessEqual(page.notes_section.width(), page.scroll.viewport().width())
                for phase in ('downloading', 'verifying', 'failed', 'ready'):
                    page._transfer_progress(dict(received=1024, total=4096, speed=512,
                                                 percent=25, phase=phase, error='网络连接中断，请检查代理'))
                    self.app.processEvents()
                    control = page.download_progress.bar if phase in ('downloading', 'verifying') else page.action
                    self.assertEqual(control.mapTo(page, QPoint()).x(), anchor)
                    self.assertFalse(page.download_progress.details.toolTip().startswith('0 B'))
                    self.assertLessEqual(page.check.mapTo(page, page.check.rect().topRight()).x(), width)
                plan = self.root / 'preview-plan.json'
                plan.write_text('{}', encoding='utf-8')
                page._prepared(str(plan))
                page._busy(False)
                # A wrapped label posts a second parent-layout request after its width resolves.
                QTest.qWait(30)
                self.assertGreaterEqual(page.status.height(), page.status.heightForWidth(page.status.width()),
                                        'Wrapped ready feedback must not be clipped')
                output = os.environ.get('DDM_UPDATE_SETTINGS_PREVIEW')
                if output:
                    directory = Path(output)
                    directory.mkdir(parents=True, exist_ok=True)
                    image = QImage(page.size(), QImage.Format_ARGB32_Premultiplied)
                    image.fill(theme.qcolor(theme.BG))
                    page.render(image)
                    self.assertTrue(image.save(str(directory / f'{mode}-{size}-{width}.png')))
                page.close()

    def test_history_lists_older_releases_newest_first_and_preserves_current_notes(self):
        from PySide6.QtGui import QTextTable
        from ddm.release_history import history_html
        page = self.page()
        self.assertIn('离线说明夹具', page.notes.toPlainText())
        history = page.history.toPlainText()
        self.assertLess(history.index('v1.0.1'), history.index('v1.0\n'))
        self.assertLess(history.index('v0.7.2 · Hotfix 2'), history.index('v0.7.2\n'))
        self.assertIn('直播格支持独立选择时长并回看直播', history)
        self.assertIn('修复 CHZZK 分段 MP4 录制', history)
        self.assertIn('修复 Qt 退出前未及时结束诊断采集', history)
        self.assertIn('比赛二路配套插件支持自动或手动同步', history)
        self.assertNotIn('v' + version.VERSION, history.splitlines())
        self.assertNotIn('>v1.1<', history_html('1.1'))

        document = page.history.document()
        self.assertTrue(document.find('直播格支持独立选择时长并回看直播').currentList())
        table = document.find('v1.0.1').currentTable()
        self.assertIsInstance(table, QTextTable)
        self.assertEqual(table.rows(), 1)
        self.assertEqual(table.columns(), 2)
        self.assertEqual(table.cellAt(0, 0).firstCursorPosition().block().text(), 'v1.0.1')
        date_cell = table.cellAt(0, 1).firstCursorPosition()
        self.assertEqual(date_cell.block().text().split(), ['发布于', '2026/11/29'])
        self.assertTrue(date_cell.blockFormat().alignment() & Qt.AlignRight)
        self.assertIn('发布于 2026/9/19', history)
        # Qt lays out the long document in increments after the first resize.
        scrollbar = page.history.verticalScrollBar()
        for _ in range(50):
            if scrollbar.maximum() == 0 and page.history.height() >= document.size().height():
                break
            QTest.qWait(20)
        self.assertEqual(scrollbar.maximum(), 0)
        self.assertGreaterEqual(page.history.height(), document.size().height())

        future_history = history_html('2.0')
        self.assertIn('>v1.1.1<', future_history)
        self.assertIn('发布于 2026/12/3', future_history)
        self.assertEqual(history_html('0.1'), '')
        page._release_ready(self.offer())
        self.assertIn('下载和进度显示离线夹具', page.notes.toPlainText())
        self.assertEqual(page.history.toPlainText(), history)
        page._release_ready(None)
        self.assertIn('离线说明夹具', page.notes.toPlainText())

    def test_notes_wrap_and_use_only_the_outer_settings_scroll(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QWheelEvent
        from ddm.settings_focus import SettingsInputFocus
        page = self.page(width=950, height=430)
        text = '这段更新说明在较窄的设置窗口中应自动换行，并显示完整正文。'
        page.notes.setMarkdown('# 发行说明\n\n' + ('- ' + text + ' https://example.invalid/' + 'a' * 120 + '\n') * 24)
        QTest.qWait(60)
        wide_height = page.notes.height()
        self.assertGreater(wide_height, page.scroll.viewport().height())
        page.resize(520, 430)
        QTest.qWait(60)
        self.assertGreater(page.notes.height(), wide_height)
        self.assertGreaterEqual(page.notes.height(), page.notes.document().size().height())
        self.assertEqual(page.notes.verticalScrollBar().maximum(), 0)
        self.assertEqual(page.notes.horizontalScrollBar().maximum(), 0)

        focus = SettingsInputFocus(page)
        try:
            outer = page.scroll.verticalScrollBar()
            for document in (page.notes, page.history):
                view = document.viewport()
                point = QPoint(24, 18)
                page.scroll.ensureVisible(*view.mapTo(page.scroll.widget(), point).toTuple())
                self.app.processEvents()
                start = outer.value()
                event = QWheelEvent(QPointF(point), QPointF(view.mapToGlobal(point)),
                                    QPoint(), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
                self.app.sendEvent(view, event)
                self.assertGreater(outer.value(), start)
                self.assertEqual(document.verticalScrollBar().value(), 0)
        finally:
            self.app.removeEventFilter(focus)
            focus.deleteLater()

    def test_notes_embedded_wheel_delivery_scrolls_the_settings_page(self):
        from ddm.settings_focus import SettingsInputFocus
        from ddm.settings_wheel import deliver
        page = self.page()
        page.notes.setPlainText('\n'.join(f'发行说明 {index}' for index in range(100)))
        QTest.qWait(60)
        focus = SettingsInputFocus(page)
        try:
            point = page.notes.viewport().mapTo(page, QPoint(24, 18))
            self.assertIs(page.childAt(point), page.notes.viewport())
            values = dict(x=point.x(), y=point.y(), delta=-120, buttons=0, modifiers=0)
            inner, outer = page.notes.verticalScrollBar(), page.scroll.verticalScrollBar()
            start = outer.value()
            deliver(page, values)
            self.assertEqual(inner.maximum(), 0)
            self.assertGreater(outer.value(), start)
            values['delta'] = 120
            deliver(page, values)
            self.assertEqual(outer.value(), start)
        finally:
            self.app.removeEventFilter(focus)
            focus.deleteLater()

    def test_idle_and_ready_actions_stay_adjacent_on_the_left(self):
        for frozen in (True, False):
            page = self.page(frozen=frozen)
            for state in (None, self.offer()):
                if state is not None:
                    page._release_ready(state)
                QTest.qWait(30)
                gap = page.check.mapTo(page, QPoint()).x() - page.action.mapTo(
                    page, page.action.rect().topRight()).x()
                self.assertGreater(gap, 0)
                self.assertLessEqual(gap, 20, 'Idle actions must not sit at opposite edges')
            page._transfer_progress(dict(received=4096, total=4096, percent=100, phase='ready'))
            QTest.qWait(30)
            gap = page.check.mapTo(page, QPoint()).x() - page.action.mapTo(
                page, page.action.rect().topRight()).x()
            self.assertLessEqual(gap, 20)

    def test_plugin_preview_is_on_plugin_page_and_saves_the_existing_setting(self):
        from ddm.dialogs import SettingsDialog
        from ddm.plugin_store_ui import PluginStorePage

        label_text = '接收插件 Preview 更新'
        saved = dict(config.DEFAULT_SETTINGS, plugin_preview_updates=True)
        with patch.object(PluginStorePage, 'open_catalog'):
            dialog = SettingsDialog(saved, {})
            try:
                dialog.resize(760, 530)
                dialog.show()
                dialog.auto_save.start()
                self.app.processEvents()
                search = dialog.navigation.search
                search.setFocus()
                search.setText(label_text)
                self.assertEqual(search.results.rowCount(), 1)
                target = search.results.item(0).data(Qt.UserRole)
                self.assertEqual(target[0], dialog.PAGE_INDEX['plugins'])
                search._open(target)
                self.app.processEvents()

                page = dialog.plugin_page
                switch = page.plugin_preview
                label = next(label for label in page.findChildren(QLabel) if label.text() == label_text)
                self.assertIs(label.buddy(), switch)
                self.assertEqual(label.toolTip(), switch.toolTip())
                self.assertIs(dialog.stack.currentWidget(), page)
                for tab in (0, 1):
                    page.tabs.setCurrentIndex(tab)
                    self.app.processEvents()
                    for control in (label, switch):
                        self.assertTrue(control.isVisible())
                        self.assertTrue(page.rect().contains(control.mapTo(page, control.rect().topLeft())))
                        self.assertTrue(page.rect().contains(control.mapTo(page, control.rect().bottomRight())))
                self.assertTrue(switch.isChecked())
                self.assertTrue(page.store_page.include_preview)
                self.assertFalse(dialog.auto_save.changes(dialog.auto_save.snapshot()))

                requested = []
                dialog.auto_save.requested.connect(requested.append)
                QTest.mouseClick(switch, Qt.LeftButton)
                dialog.auto_save.flush()
                self.assertEqual(requested, [{'settings': {'plugin_preview_updates': False}}])
                dialog.auto_save.acknowledge()
                self.assertFalse(dialog.auto_save.confirmed['settings']['plugin_preview_updates'])
                self.assertFalse(dialog.settings()['plugin_preview_updates'])
            finally:
                dialog.close()
                dialog.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_toggle_in_real_settings_dialog_saves_only_after_receipt(self):
        from ddm.dialogs import SettingsDialog
        dialog = SettingsDialog(dict(config.DEFAULT_SETTINGS), {}, preview=True)
        try:
            # Preview mode substitutes an empty update page; load the real page for this check.
            dialog._page_factories[dialog.PAGE_INDEX['updates']] = lambda: AppUpdatePage(dialog._initial_settings)
            dialog._auto_save_enabled = True
            dialog.auto_save.start()
            page = dialog.update_page
            self.assertIsInstance(page.auto, ToggleSwitch)
            requested = []
            dialog.auto_save.requested.connect(requested.append)
            page.auto.setChecked(True)
            dialog.auto_save.flush()
            self.assertEqual(requested, [{'settings': {'auto_update': True}}])
            self.assertFalse(dialog.auto_save.confirmed['settings']['auto_update'])
            self.assertIsNotNone(dialog.auto_save.pending)
            dialog.auto_save.acknowledge()
            self.assertTrue(dialog.auto_save.confirmed['settings']['auto_update'])
            self.assertIsNone(dialog.auto_save.pending)
            self.assertTrue(dialog.settings()['auto_update'])
            page.stop()
        finally:
            dialog.auto_save.stop()
            dialog.close()
            dialog.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


if __name__ == '__main__':
    unittest.main()
