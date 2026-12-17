"""Isolated image replacement, shared references, clearing and interactive pie checks."""
import os
import json
import random
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QThreadPool, Qt
from PySide6.QtGui import QFont, QImage, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from ddm import config, image_cache, images, qt_lifecycle, theme
from ddm.cache_settings import ImageCachePanel


class CacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='ddm-image-cache-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.patch = patch.object(images, 'REPO', str(self.root))
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.network = patch.object(images.requests, 'get', side_effect=AssertionError('Unexpected network'))
        self.network.start()
        self.addCleanup(self.network.stop)

    def file(self, name, data=b'fixture'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def image(self, url, kind='avatars', color=Qt.red):
        path = Path(images._cache_path(url, kind))
        path.parent.mkdir(parents=True, exist_ok=True)
        picture = QPixmap(24, 24)
        picture.fill(color)
        self.assertTrue(picture.save(str(path), 'PNG'))
        return path

    def commit(self, room, url, kind='avatars'):
        return (images.remember_room_avatar(room, url) if kind == 'avatars'
                else images.remember_room_cover(room, url))

    def test_new_avatar_removes_old_and_keeps_cover_and_last_snapshot(self):
        old = self.image('old')
        self.assertTrue(self.commit('bilibili:1', 'old'))
        cover = self.image('cover', 'covers')
        self.assertTrue(self.commit('bilibili:1', 'cover', 'covers'))
        new = self.image('new', color=Qt.blue)
        self.assertTrue(self.commit('bilibili:1', 'new'))
        self.assertFalse(old.exists())
        self.assertTrue(cover.exists())
        self.assertEqual(Path(images.room_avatar_path('bilibili:1')).read_bytes(), new.read_bytes())
        self.assertIsNotNone(images.load_room_cover('bilibili:1'))

    def test_failed_or_empty_download_keeps_old_and_unknown_history(self):
        old = self.image('old')
        unknown = self.image('unknown-history')
        self.assertTrue(self.commit('1', 'old'))
        for url in ('failed', ''):
            worker = images.AvatarLoader({'1': url})
            delivered = []
            worker.loaded.connect(lambda *_args: delivered.append(True))
            worker.run()
            self.assertEqual(delivered, [])
        self.assertTrue(old.exists())
        self.assertTrue(unknown.exists())
        self.assertIsNotNone(images.load_room_avatar('1'))

    def test_avatar_lifecycle_records_source_and_threads_without_asset_data(self):
        from threading import get_native_id
        from PySide6.QtCore import QObject

        owner = QObject()
        qt_lifecycle.start(self.root)
        self.addCleanup(qt_lifecycle.close)
        with patch.object(images, 'load_pixmap', return_value=None):
            for source, subdir in (('video-emoticon', 'emoticons'), ('sc-avatar', 'sc-avatars'),
                                   ('account-avatar', 'avatars'), ('private-source', 'avatars')):
                worker = images.AvatarLoader({'private-room': 'https://example.invalid/private-avatar'}, owner,
                                             subdir=subdir, diagnostic_source=source)
                worker.finished.connect(worker.deleteLater)
                worker.start()
                self.assertTrue(worker.wait(5000))
                self.app.processEvents()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        path = self.root / f'qt-lifecycle-{os.getpid()}.jsonl'
        raw = path.read_text(encoding='utf-8')
        self.assertNotIn('private-', raw)
        rows = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual({row['kind'] for row in rows}, {'AvatarLoader'})
        self.assertEqual({row['pid'] for row in rows}, {os.getpid()})
        groups = {}
        for row in rows:
            groups.setdefault(row['object'], []).append(row)
        self.assertEqual(len(groups), 4)
        for source, group in zip(('video-emoticon', 'sc-avatar', 'account-avatar', None), groups.values()):
            self.assertEqual({row.get('source') for row in group}, {source})
            self.assertEqual([row['stage'] for row in group],
                             ['construct.request', 'construct.ready', 'run.begin', 'run.end', 'destroyed'])
            self.assertEqual(group[0]['thread'], get_native_id())
            self.assertEqual(group[-1]['thread'], get_native_id())
            self.assertNotEqual(group[2]['thread'], get_native_id())
            self.assertEqual(group[2]['thread'], group[3]['thread'])

    def test_shared_image_removed_only_after_last_room_replaces_it(self):
        shared = self.image('shared')
        self.assertTrue(self.commit('1', 'shared'))
        self.assertTrue(self.commit('huya:1', 'shared'))
        self.image('one')
        self.assertTrue(self.commit('1', 'one'))
        self.assertTrue(shared.exists())
        self.image('two')
        self.assertTrue(self.commit('huya:1', 'two'))
        self.assertFalse(shared.exists())
        self.assertIsNotNone(images.load_room_avatar('huya:1'))

    def test_invalid_download_does_not_replace_or_delete_usable_image(self):
        old = self.image('old')
        self.commit('1', 'old')
        before = Path(images.room_avatar_path('1')).read_bytes()
        with patch.object(images.requests, 'get', return_value=SimpleNamespace(
                status_code=200, content=b'not an image')):
            images.AvatarLoader({'1': 'broken-image'}).run()
        self.assertTrue(old.exists())
        self.assertFalse(Path(images._cache_path('broken-image')).exists())
        self.assertEqual(Path(images.room_avatar_path('1')).read_bytes(), before)

    def test_same_source_is_not_deleted(self):
        source = self.image('same')
        for _ in range(3):
            self.assertTrue(self.commit('1', 'same'))
        self.assertTrue(source.exists())

    def test_large_cached_avatar_compacts_locally_and_keeps_shared_snapshots(self):
        path = Path(images._cache_path('large-avatar'))
        path.parent.mkdir(parents=True)
        pixels = random.Random(178).randbytes(1024 * 512 * 3)
        image = QImage(pixels, 1024, 512, 1024 * 3, QImage.Format_RGB888).copy()
        self.assertTrue(image.save(str(path), 'PNG'))
        original_size = path.stat().st_size
        avatar = images.load_pixmap('large-avatar')
        self.assertEqual((avatar.width(), avatar.height()), (256, 128))
        self.assertLess(path.stat().st_size, original_size / 4)
        for room in ('1', '2'):
            self.assertTrue(self.commit(room, 'large-avatar'))
            cached = images.load_room_avatar(room)
            self.assertEqual((cached.width(), cached.height()), (256, 128))
        saved = path.read_bytes()
        images.load_pixmap('large-avatar')
        self.assertEqual(path.read_bytes(), saved, 'Do not repeatedly recompress stored avatars')
        self.image('replacement')
        self.assertTrue(self.commit('1', 'replacement'))
        self.assertTrue(path.exists(), 'The second room still references the shared avatar')

    def test_downloaded_avatar_is_compacted_before_source_and_snapshot_are_saved(self):
        fixture = self.image('download-fixture')
        image = QPixmap(800, 400)
        image.fill(Qt.blue)
        self.assertTrue(image.save(str(fixture), 'PNG'))
        with patch.object(images.requests, 'get', return_value=SimpleNamespace(
                status_code=200, content=fixture.read_bytes())) as request:
            worker = images.AvatarLoader({'1': 'https://example.invalid/avatar.png'})
            seen = []
            worker.loaded.connect(lambda room, pixmap: seen.append((room, pixmap.size())))
            worker.run()
        self.assertEqual(request.call_count, 1)
        self.assertEqual((seen[0][0], seen[0][1].width(), seen[0][1].height()), ('1', 256, 128))
        source = Path(images._cache_path('https://example.invalid/avatar.png'))
        self.assertEqual(source.read_bytes(), Path(images.room_avatar_path('1')).read_bytes())
        self.assertLess(source.stat().st_size, fixture.stat().st_size)

    def test_avatar_transparency_and_small_image_dimensions_are_preserved(self):
        large = Path(images._cache_path('transparent-avatar'))
        large.parent.mkdir(parents=True)
        image = QImage(768, 512, QImage.Format_ARGB32)
        image.fill(0x7f3366ff)
        self.assertTrue(image.save(str(large), 'PNG'))
        images.load_pixmap('transparent-avatar')
        decoded = QImage(str(large))
        self.assertEqual((decoded.width(), decoded.height()), (256, 170))
        self.assertEqual(decoded.pixelColor(0, 0).alpha(), 127)
        self.assertTrue(large.read_bytes().startswith(b'\x89PNG'))
        small = self.image('small-avatar', color=Qt.transparent)
        avatar = images.load_pixmap('small-avatar')
        self.assertEqual((avatar.width(), avatar.height()), (24, 24))
        self.assertEqual(QImage(str(small)).pixelColor(0, 0).alpha(), 0)

    def test_legacy_room_avatar_compacts_without_url_or_network_only_once(self):
        path = Path(images.room_avatar_path('offline'))
        path.parent.mkdir(parents=True)
        image = QImage(1024, 1024, QImage.Format_RGB32)
        image.fill(Qt.blue)
        self.assertTrue(image.save(str(path), 'PNG'))
        worker = images.CachedAvatarLoader(['offline'])
        seen = []
        worker.loaded.connect(lambda room, pixmap: seen.append((room, pixmap.size())))
        worker.run()
        self.assertEqual((seen[0][0], seen[0][1].width(), seen[0][1].height()), ('offline', 256, 256))
        self.assertEqual(images.load_room_avatar('offline').width(), 256)
        before = path.read_bytes()
        images.CachedAvatarLoader(['offline']).run()
        self.assertEqual(path.read_bytes(), before)

    def test_cached_avatars_deliver_before_legacy_writes_even_on_storage_failure(self):
        self.image('legacy')
        for room in ('first', 'last'):
            self.assertTrue(self.commit(room, 'legacy'))
        self.file('cache/avatars/room/broken.png', b'broken')
        for error in (PermissionError(), sqlite3.OperationalError('database is locked')):
            with self.subTest(error=type(error).__name__):
                worker = images.CachedAvatarLoader(['first', 'missing', 'broken', 'last'])
                events = []
                worker.loaded.connect(lambda room, pixmap: events.append(room))
                def fail(*args):
                    events.append('write')
                    raise error
                with patch.object(images, '_store_image', side_effect=fail):
                    worker.run()
                self.assertEqual(events[:3], ['first', 'last', 'write'])

    def test_cached_avatar_compaction_cannot_restore_files_after_manual_clear(self):
        self.image('old-avatar')
        self.assertTrue(self.commit('1', 'old-avatar'))
        cached = images.load_room_avatar('1')
        worker = images.CachedAvatarLoader(['1'])
        image_cache.clear(self.root, ['avatars'])
        with patch.object(images, 'load_room_avatar', return_value=cached):
            worker.run()
        self.assertEqual(image_cache.usage(self.root)['avatars']['files'], 0)

    def test_new_cover_records_actual_cdn_fallback_path(self):
        url = 'https://i0.hdslb.com/cover.jpg'
        old = self.image(url, 'covers')
        self.assertTrue(self.commit('1', url, 'covers'))
        next_url = 'https://i0.hdslb.com/next.jpg'
        new = self.image(images._cdn_url(next_url, images.CDN_SIZE), 'covers')
        self.assertTrue(self.commit('1', next_url, 'covers'))
        self.assertFalse(old.exists())
        self.assertEqual(Path(images.room_cover_path('1')).read_bytes(), new.read_bytes())

    def test_large_cached_cover_is_compacted_locally_and_keeps_focus_metadata(self):
        from ddm import cover_focus
        url = 'https://example.invalid/large-cover.jpg'
        path = Path(images._cache_path(url, 'covers'))
        path.parent.mkdir(parents=True)
        pixels = random.Random(178).randbytes(2560 * 1440 * 3)
        image = QImage(pixels, 2560, 1440, 2560 * 3, QImage.Format_RGB888).copy()
        boxes = [[.7, .1, .15, .3]]
        image.setText(cover_focus._KEY, json.dumps(boxes))
        self.assertTrue(image.save(str(path), 'PNG'))
        old_size = path.stat().st_size
        with patch.object(cover_focus, '_detect_faces', side_effect=AssertionError('Cached faces must be reused')):
            cover = images.load_cover(url)
        self.assertEqual(cover.size().width(), 640)
        self.assertEqual(cover.size().height(), 360)
        self.assertLess(path.stat().st_size, old_size / 4)
        self.assertEqual(cover_focus.faces_for(QPixmap(str(path))), boxes)
        self.assertTrue(images.remember_room_cover('1', url))
        self.assertEqual(cover_focus.faces_for(images.load_room_cover('1')), boxes)
        saved = path.read_bytes()
        images.load_cover(url)
        self.assertEqual(path.read_bytes(), saved, 'Already compacted images must not accumulate lossy recompression')

    def test_small_transparent_cover_and_shared_room_snapshots_survive_compaction(self):
        from ddm import cover_focus
        path = self.image('transparent', 'covers', Qt.transparent)
        with patch.object(cover_focus, '_detect_faces', return_value=[]):
            images.load_cover('transparent')
        self.assertEqual(QImage(str(path)).pixelColor(0, 0).alpha(), 0)
        self.assertTrue(self.commit('1', 'transparent', 'covers'))
        self.assertTrue(self.commit('2', 'transparent', 'covers'))
        for room in ('1', '2'):
            worker = images.CachedCoverLoader([room])
            worker.run()
            self.assertIsNotNone(images.load_room_cover(room))
            self.assertEqual(QImage(images.room_cover_path(room)).pixelColor(0, 0).alpha(), 0)

    def test_legacy_room_cover_compacts_without_url_or_network_and_stays_readable(self):
        from ddm import cover_focus
        path = Path(images.room_cover_path('offline'))
        path.parent.mkdir(parents=True)
        image = QImage(1920, 1080, QImage.Format_RGB32)
        image.fill(Qt.blue)
        image.setText(cover_focus._KEY, '[]')
        self.assertTrue(image.save(str(path), 'PNG'))
        worker = images.CachedCoverLoader(['offline'])
        seen = []
        worker.loaded.connect(lambda room, cover: seen.append((room, cover.size())))
        worker.run()
        self.assertEqual(seen[0][0], 'offline')
        self.assertEqual((seen[0][1].width(), seen[0][1].height()), (640, 360))
        cached = images.load_room_cover('offline')
        self.assertIsNotNone(cached)
        self.assertEqual(cover_focus.faces_for(cached), [])
        before = path.read_bytes()
        images.CachedCoverLoader(['offline']).run()
        self.assertEqual(path.read_bytes(), before)

    def test_late_result_cannot_overwrite_newer_room_image(self):
        first, second = images.AvatarLoader({'1': 'first'}), images.AvatarLoader({'1': 'second'})
        for worker in (first, second):
            image_cache.begin(self.root, 'avatars', {'1': images._image_candidates(worker.items['1'], 'avatars')}, worker._stamp)
            self.image(worker.items['1'], color=Qt.blue if worker is second else Qt.red)
        self.assertTrue(images.remember_room_avatar('1', 'second', stamp=second._stamp))
        self.assertFalse(images.remember_room_avatar('1', 'first', stamp=first._stamp))
        self.assertEqual(Path(images.room_avatar_path('1')).read_bytes(), Path(images._cache_path('second')).read_bytes())
        old_path = Path(images._cache_path('first'))
        old_path.unlink()
        self.assertFalse(image_cache.store(self.root, 'avatars', old_path, b'late download',
                                           first._stamp, room='1'))
        self.assertFalse(old_path.exists())

    def test_save_failure_preserves_previous_snapshot_and_source(self):
        old = self.image('old')
        self.commit('1', 'old')
        original = Path(images.room_avatar_path('1')).read_bytes()
        self.image('new')
        with patch.object(image_cache.os, 'replace', side_effect=OSError('disk full')):
            self.assertFalse(self.commit('1', 'new'))
        self.assertEqual(Path(images.room_avatar_path('1')).read_bytes(), original)
        self.assertTrue(old.exists())

    def test_loader_commits_local_image_and_cleans_old(self):
        old = self.image('old')
        self.commit('1', 'old')
        self.image('new')
        worker = images.AvatarLoader({'1': 'new'})
        delivered = []
        worker.loaded.connect(lambda room, _pixmap: delivered.append(room))
        worker.run()
        self.assertEqual(delivered, ['1'])
        self.assertFalse(old.exists())

    def test_selective_clear_reports_actual_bytes_and_preserves_personal_files(self):
        avatar = self.file('cache/avatars/a.png', b'aaa')
        self.file('cache/avatars/room/1.png', b'aa')
        protected = [self.file(name) for name in ('cache/covers/c.png', 'cache/banners/b.png',
            'cache/emoticons/e.png', 'utils/config.json', 'utils/accounts/bilibili.bin',
            'utils/skins/custom.png', 'plugins_user/.updates/p/state.json', 'recordings/video.mp4',
            'recordings/.ddm-parts/recover.mkv', 'cache/avatars/unrelated.txt')]
        self.assertEqual(image_cache.usage(self.root)['avatars'], {'bytes': 5, 'files': 2})
        self.assertEqual(image_cache.clear(self.root, ['avatars']), {'bytes': 5, 'files': 2, 'skipped': 0})
        self.assertFalse(avatar.exists())
        self.assertTrue(all(path.exists() for path in protected))
        with self.assertRaises(ValueError):
            image_cache.clear(self.root, ['../utils'])
        with self.assertRaises(ValueError):
            image_cache.store(self.root, 'avatars', self.root / 'cache/avatars/../../../outside.png',
                              b'outside', image_cache.ticket())

    def test_manual_clear_invalidates_inflight_writes_across_processes(self):
        worker = images.AvatarLoader({'1': 'old-request'})
        path = self.image('old-request')
        code = 'from ddm.image_cache import clear; import sys; clear(sys.argv[1], ["avatars"])'
        subprocess.run([sys.executable, '-c', code, str(self.root)], cwd=ROOT, check=True)
        self.assertFalse(path.exists())
        self.assertFalse(image_cache.store(self.root, 'avatars', path, b'late', worker._stamp))
        worker.run()
        self.assertFalse(path.exists())
        self.assertTrue(image_cache.store(self.root, 'avatars', path, b'new-request', image_cache.ticket()))

    def test_cached_cover_preparation_cannot_write_back_after_clear(self):
        self.image('cover', 'covers')
        self.commit('1', 'cover', 'covers')
        cached = images.load_room_cover('1')
        worker = images.CachedCoverLoader(['1'])
        image_cache.clear(self.root, ['covers'])
        prepared = QPixmap(24, 24)
        prepared.fill(Qt.blue)
        with patch.object(images, 'load_room_cover', return_value=cached), \
                patch('ddm.cover_focus.prepare_cover', return_value=prepared):
            worker.run()
        self.assertEqual(image_cache.usage(self.root)['covers']['files'], 0)

    def test_in_use_file_is_skipped_and_retained(self):
        path = self.file('cache/covers/a.png')
        original = Path.unlink
        def unlink(candidate, *args, **kwargs):
            if candidate == path:
                raise PermissionError('in use')
            return original(candidate, *args, **kwargs)
        with patch.object(Path, 'unlink', unlink):
            result = image_cache.clear(self.root, ['covers'])
        self.assertEqual(result, {'bytes': 0, 'files': 0, 'skipped': 1})
        self.assertTrue(path.exists())

    def test_cache_link_does_not_delete_external_files(self):
        outside = self.root / 'outside'
        outside.mkdir()
        keep = outside / 'keep.png'
        keep.write_bytes(b'keep')
        (self.root / 'cache').mkdir()
        link = self.root / 'cache/avatars'
        with patch.object(Path, 'is_symlink', autospec=True, side_effect=lambda path: path == link):
            with self.assertRaises(ValueError):
                image_cache.clear(self.root, ['avatars'])
        self.assertEqual(keep.read_bytes(), b'keep')

    def settle(self, panel):
        deadline = time.monotonic() + 5
        while panel._task is not None and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.app.processEvents()
        self.assertIsNone(panel._task, 'Background cache task did not finish')

    def test_pie_selection_clears_only_clicked_category(self):
        self.file('cache/avatars/a.png', b'a' * 100)
        cover = self.file('cache/covers/c.png', b'c' * 300)
        panel = ImageCachePanel(root=str(self.root))
        panel.show()
        self.addCleanup(panel.close)
        self.settle(panel)
        self.assertFalse(panel.selected_button.isEnabled())
        self.assertIn('25.0%', panel.details['avatars'].text())
        self.assertIn('75.0%', panel.details['covers'].text())
        QTest.mouseClick(panel.pie, Qt.LeftButton, pos=QPoint(158, 43))
        self.assertEqual(panel.selected(), {'avatars'})
        self.assertTrue(panel.selected_button.isEnabled())
        QTest.mouseClick(panel.selected_button, Qt.LeftButton)
        self.settle(panel)
        self.assertTrue(cover.exists())
        self.assertEqual(panel.values['avatars']['files'], 0)
        self.assertIn('100 B', panel.status.text())
        self.assertEqual(panel.pie.segment_at(QPointF(107, 30)), 'covers')
        QTest.mouseClick(panel.select_all_button, Qt.LeftButton)
        self.assertTrue(cover.exists())
        self.assertEqual(panel.selected(), {'avatars', 'covers'})
        QTest.mouseClick(panel.selected_button, Qt.LeftButton)
        self.settle(panel)
        self.assertFalse(cover.exists())
        self.assertFalse(panel.selected_button.isEnabled())

    def test_empty_single_category_and_theme_switch(self):
        panel = ImageCachePanel(root=str(self.root))
        panel.show()
        self.addCleanup(panel.close)
        self.settle(panel)
        self.assertIsNone(panel.pie.segment_at(QPointF(107, 30)))
        self.assertFalse(panel.selected_button.isEnabled())
        self.file('cache/avatars/zero.png', b'')
        panel.refresh()
        self.settle(panel)
        panel.select_all_button.click()
        self.assertTrue(panel.selected_button.isEnabled())
        for mode in ('light', 'dark'):
            theme.apply(mode)
            panel.grab()
        QTest.mouseClick(panel.selected_button, Qt.LeftButton)
        self.settle(panel)
        self.assertEqual(panel.values['avatars']['files'], 0)

    def test_refresh_button_keeps_label_and_reports_real_completion(self):
        self.file('cache/avatars/a.png', b'a' * 100)
        panel = ImageCachePanel(root=str(self.root))
        self.addCleanup(panel.close)
        panel.show()
        self.settle(panel)
        QTest.mousePress(panel.refresh_button, Qt.LeftButton)
        self.assertIsNone(panel._task)
        QTest.mouseRelease(panel.refresh_button, Qt.LeftButton)
        self.assertEqual(panel.refresh_button.text(), '刷新统计')
        self.assertTrue(panel.refresh_button.property('cacheRefreshing'))
        self.assertFalse(panel.refresh_button.isEnabled())
        self.assertEqual(panel.status.text(), '正在统计…')
        panel.refresh_button.grab()
        self.settle(panel)
        self.assertTrue(panel.refresh_button.isEnabled())
        self.assertFalse(panel.refresh_button.property('cacheRefreshing'))
        self.assertRegex(panel.status.text(), r'统计完成 · 100 B · 耗时 \d+\.\d+ 秒')

    def test_chart_and_legend_adapt_to_both_themes_without_losing_selection(self):
        self.file('cache/avatars/a.png', b'a' * 100)
        self.file('cache/covers/c.png', b'c' * 300)
        panel = ImageCachePanel(root=str(self.root))
        panel.show()
        self.addCleanup(panel.close)
        self.settle(panel)
        panel.checks['covers'].setChecked(True)
        dark_pixel = None
        for mode in ('dark', 'light', 'dark'):
            theme.apply(mode)
            self.app.processEvents()
            expected = theme.SUCCESS
            picture = panel.pie.grab().toImage()
            self.assertNotEqual(picture.pixelColor(107, 182), picture.pixelColor(33, 107))
            self.assertAlmostEqual(picture.pixelColor(107, 182).hue(), theme.qcolor(expected).hue(), delta=2)
            self.assertIn(expected, panel.dots['covers'].styleSheet())
            self.assertIn(theme.ACCENT, panel.dots['avatars'].styleSheet())
            self.assertEqual(panel.selected(), {'covers'})
            self.assertTrue(panel.selected_button.isEnabled())
            if mode == 'dark':
                if dark_pixel is not None:
                    self.assertEqual(picture.pixelColor(107, 182), dark_pixel)
                dark_pixel = picture.pixelColor(107, 182)

    def test_settings_data_root_is_used_and_closing_during_task_is_safe(self):
        from ddm.data_settings import DataSettingsPage
        with patch.object(config, 'DATA_ROOT', str(self.root)):
            page = DataSettingsPage()
        self.assertEqual(page.image_cache.root, str(self.root))
        page.image_cache.refresh()
        page.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QThreadPool.globalInstance().waitForDone(5000)
        self.app.processEvents()


def snapshots(directory):
    directory.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    family = theme.danmaku_font_family()
    app.setFont(QFont(family, 10))
    theme.FONT_FAMILY = f'"{family}"'
    with tempfile.TemporaryDirectory(prefix='ddm-cache-preview-') as root:
        for kind, size in (('avatars', 2300000), ('covers', 6700000)):
            path = Path(root) / 'cache' / kind / 'preview.png'
            path.parent.mkdir(parents=True)
            path.write_bytes(b'0' * size)
        with patch.object(config, 'DATA_ROOT', root):
            from ddm.data_settings import DataSettingsPage
            page = DataSettingsPage()
        page.resize(640, 710)
        page.show()
        deadline = time.monotonic() + 5
        while page.image_cache._task is not None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        page.image_cache.checks['covers'].setChecked(True)
        for mode in ('dark', 'light'):
            theme.apply(mode)
            app.setStyleSheet(theme.qss())
            page.setStyleSheet(f'QWidget#SettingsPage {{ background: {theme.BG}; }}')
            app.processEvents()
            page.grab().save(str(directory / f'image-cache-{mode}.png'))
            page.image_cache.grab().save(str(directory / f'image-cache-panel-{mode}.png'))
        page.close()
        app.processEvents()


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--snapshots':
        snapshots(Path(sys.argv[2]))
    else:
        unittest.main()
