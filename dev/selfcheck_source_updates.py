"""Mac source release discovery and review actions; never install a binary."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ddm import online
from ddm.platforms.source_updates import latest_release


class SourceUpdateTests(unittest.TestCase):
    def test_only_published_newer_versions_are_offered_without_asset_metadata(self):
        releases = [
            dict(tag_name='v1.1.3-hotfix.2', body='Hotfix', assets=[dict(name='Windows.exe')]),
            dict(tag_name='v1.1.3-hotfix.1'), dict(tag_name='v1.1.2'),
            dict(tag_name='v9.0', draft=True), dict(tag_name='v8.0', prerelease=True),
            dict(tag_name='../../outside'),
        ]
        with patch.object(online, 'releases', return_value=releases), \
                patch.object(online, 'manifest_offer') as manifest:
            offer = latest_release(None, '1.1.3', 1)
            self.assertEqual((offer['version'], offer['revision']), ('1.1.3', 2))
            self.assertTrue(offer['source_only'])
            self.assertNotIn('url', offer)
            self.assertNotIn('sha256', offer)
            self.assertEqual(offer['release_url'], f'https://github.com/{online.APP_REPOSITORY}/releases/tag/v1.1.3-hotfix.2')
            self.assertIsNone(latest_release(None, '1.1.3', 2))
            manifest.assert_not_called()

    def test_read_source_update_action_opens_release_without_download_or_install(self):
        from PySide6.QtWidgets import QApplication
        from ddm.app_update_ui import AppUpdatePage
        app = QApplication.instance() or QApplication([])
        offer = dict(version='1.2', revision=0, release_tag='v1.2', source_only=True,
                     release_url=f'https://github.com/{online.APP_REPOSITORY}/releases/tag/v1.2', notes='Changes')
        with patch('ddm.update_install.result_message', return_value=''):
            page = AppUpdatePage({})
        try:
            page._release_ready(offer)
            self.assertTrue(page.action.isEnabled())
            self.assertEqual(page.action.text(), '查看源码更新')
            self.assertIn('Git', page.status.text())
            with patch('ddm.app_update_ui.QDesktopServices.openUrl') as open_url, \
                    patch.object(page, 'start') as download:
                page.action.click()
                self.assertEqual(open_url.call_args.args[0].toString(), offer['release_url'])
                download.assert_not_called()
                self.assertEqual(page.plan_path, '')
        finally:
            page.stop()
            page.close()
            page.deleteLater()
            app.processEvents()


if __name__ == '__main__':
    unittest.main()
