"""Verify plugin details retain update notes through a staged update and restart."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch
import zipfile

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
os.environ['DDM_NO_SAVE'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication, QPushButton
from ddm import config, online, plugin_updates
from ddm.dialogs import PluginSettingsPage
from ddm.plugins import PluginManager


def main():
    app = QApplication([])
    with tempfile.TemporaryDirectory() as temporary, patch.object(config, 'REPO', temporary):
        root = Path(temporary)
        manager = PluginManager(plugins_dir=str(root / 'plugins'), enabled=[])
        folder = root / 'plugins/match_sync'
        folder.mkdir(parents=True)
        manifest = dict(id='match_sync', name='比赛二路同步', version='1.0',
                        description='原插件说明', min_app_version='0.3')
        (folder / 'plugin.json').write_text(json.dumps(manifest), encoding='utf-8')
        (folder / 'plugin.py').write_text('', encoding='utf-8')
        page = PluginSettingsPage(manager)
        offer = dict(manifest, version='1.1', available=True, notes='批量混音\n减少整帧复制')
        page.store_page._catalog_ready([offer])
        description, status, normal = page.card_details['match_sync']
        assert normal == '原插件说明' and description.toolTip() == normal
        assert not status.isHidden()
        button = page.update_buttons['match_sync']
        assert button.isEnabled() and not button.isHidden()
        card = page._installed_cards['match_sync']
        remove = next(b for b in card.findChildren(QPushButton) if b.text() == '删除')
        assert remove is not button and remove.isEnabled()
        details = page._show_installed_details('match_sync')
        store_details = page.store_page.show_details(offer)

        def check_notes():
            for panel in (details, store_details):
                assert '更新日志 · v1.1' in panel.document.text()
                assert offer['notes'] in panel.document.text()

        check_notes()
        # Failure leaves notes visible and the update remains retryable.
        page.store_page._failed((None, 'download failed'))
        check_notes()
        assert page.store_page.buttons['match_sync'].isEnabled()
        archive = root / 'match_sync-1.1.zip'
        with zipfile.ZipFile(archive, 'w') as package:
            package.writestr('match_sync/plugin.json', json.dumps(dict(manifest, version='1.1')))
            package.writestr('match_sync/plugin.py', '')
        gate = threading.Event()
        def download(_offer, _path, _client, _cancelled, progress):
            progress(50, 100)
            assert gate.wait(5)
            return str(archive)
        with patch.object(online, 'download', side_effect=download), patch('ddm.online_ui.show_result'):
            try:
                page.update_buttons['match_sync'].click()
                deadline = time.monotonic() + 5
                progress = page._installed_progress['match_sync']
                while progress.bar.value() != 50 and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(.01)
                assert progress.bar.value() == 50
                assert page.store_page.downloads.states['match_sync']['percent'] == 50
                assert page.store_page.buttons['match_sync'].text() == '下载中…'
                assert not page.update_buttons['match_sync'].isEnabled()
                check_notes()
            finally:
                gate.set()
                deadline = time.monotonic() + 5
                while page.store_page.jobs and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(.01)
            assert not page.store_page.jobs
        description, status, normal = page.card_details['match_sync']
        assert description.toolTip() == normal == '原插件说明'
        assert not status.isHidden()
        assert page.store_page.buttons['match_sync'].text() == '待重启'
        assert page.update_buttons['match_sync'].text() == '待重启'
        assert not page.update_buttons['match_sync'].isEnabled()
        assert plugin_updates.pending_versions(manager)['match_sync'] == '1.1'
        plugin_updates.apply_pending(manager)
        page.store_page.show_offers([offer])
        page._store_installed('match_sync')
        page._show_update_notes([offer])
        assert page.store_page.buttons['match_sync'].text() == '已安装'
        assert page.card_details['match_sync'][0].toolTip() == normal
        assert page.update_buttons['match_sync'].isHidden()
        page.close()
        app.processEvents()
    print('PASS: update notes in both tabs, failure preservation, staging and restart restoration')


if __name__ == '__main__':
    main()
