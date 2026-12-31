"""Manual settings navigation, search, interruption and lifetime regressions."""
from copy import deepcopy
from datetime import date
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DDM_NO_SAVE'] = '1'
from PySide6.QtCore import QAbstractAnimation, QCoreApplication, QDeadlineTimer, QEvent, QMimeData, QPoint, QPointF, QUrl, Qt
from PySide6.QtGui import QColor, QContextMenuEvent, QCursor, QDragEnterEvent, QDropEvent, QImage, QPainter, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QWidget
from shiboken6 import isValid
from ddm.settings_pages import PAGE_INDEX
from ddm import config, theme
from ddm.dialogs import SettingsDialog
from ddm.recording_schedule_dialog import RecordingScheduleDialog
from ddm.settings_material_paint import glass_tint, window_background_tint
from ddm.settings_navigation import SettingsNavigation
from ddm.settings_streamer_defaults import StreamerDefaultsPage
from ddm.ui import SettingsSurface

APP = QApplication.instance() or QApplication([])


class GuideTests(unittest.TestCase):
    def test_local_catalog_and_full_text_search(self):
        from importlib.util import find_spec
        from ddm.guide_content import articles, search_articles
        from ddm.settings_guide import _ICONS
        from ddm.settings_search import CATALOG
        from ddm.shortcut_actions import DEFAULT_SHORTCUTS
        catalog = articles()
        self.assertEqual(len(_ICONS), 12)
        self.assertEqual(set(a.category for a in catalog.values()), set(_ICONS))
        self.assertEqual('follow-range' in catalog, find_spec('ddm.follow_activity') is not None)
        for article in catalog.values():
            self.assertTrue(article.title and article.body and article.summary)
            self.assertFalse(set(article.related) - catalog.keys())
            self.assertFalse(set(article.shortcuts) - DEFAULT_SHORTCUTS.keys())
            if article.target:
                page, section, label = article.target
                self.assertIn(label, dict(CATALOG[page])[section].split('|'))
        for query in ('加人', '目标文件夹', '关注 房间号', 'tianjia', 'tjdyg'):
            self.assertIn(catalog['add-room'], search_articles(query, {}), query)
        self.assertIn(catalog['fullscreen'], search_articles('Ctrl+K', {'focus': 'Ctrl+K'}))
        self.assertIn('已禁用', ' '.join(catalog['fullscreen'].bindings({'focus': ''})))
        self.assertEqual(search_articles('不存在的教程ZZ123', {}), [])

    def open_guide(self):
        from ddm.feature_marks import FeatureMarks
        settings = dict(config.DEFAULT_SETTINGS, feature_marks=FeatureMarks(None, {}).snapshot())
        dialog = SettingsDialog(settings, {'focus': 'Ctrl+K'}, preview=True)
        self.addCleanup(dialog.deleteLater)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.navigation.add_guide_entry(dialog)
        dialog.resize(1200, 800)
        dialog.show()
        dialog.nav.setCurrentRow(PAGE_INDEX['guide'])
        dialog.stack.finish_transition()
        QTest.qWait(80)
        return dialog, dialog.stack.currentWidget()

    def test_browse_search_return_and_locate_without_editing(self):
        from ddm.settings_guide import GuideEntry
        from ddm.settings_search import _SettingHighlight
        dialog, guide = self.open_guide()
        original = dialog.settings()
        self.assertEqual(len(guide.categories.buttons), 12)
        self.assertEqual(guide.categories.columns, 3)
        guide.categories.buttons[0].click()
        self.assertEqual(guide.view, ('category', '快速入门'))
        guide.detail.findChildren(GuideEntry)[0].click()
        self.assertEqual(guide.view, ('article', 'add-room'))
        guide.back.click()
        self.assertEqual(guide.view, ('category', '快速入门'))
        guide.search.setText('全屏观看')
        guide.search.returnPressed.emit()
        self.assertEqual(guide.view, ('article', 'fullscreen'))
        self.assertIn('Ctrl+K', ' '.join(w.text() for w in guide.detail.findChildren(QLabel)))
        related = next(b for b in guide.detail.findChildren(QPushButton)
                       if b.objectName() == 'SettingsRelatedAction')
        related.click()
        self.assertEqual(guide.view, ('article', 'control-sound'))
        guide.back.click()
        jump = next(b for b in guide.detail.findChildren(QPushButton) if b.text() == '定位到设置')
        jump.click()
        QTest.qWait(100)
        self.assertEqual(dialog.nav.currentRow(), PAGE_INDEX['playback'])
        page = dialog.stack.currentWidget()
        glow = page.findChild(_SettingHighlight)
        self.assertIsNotNone(glow)
        self.assertTrue(glow.testAttribute(Qt.WA_TransparentForMouseEvents))
        label = next(w for w in page.findChildren(QLabel) if w.text() == '全屏时独享声音')
        self.assertTrue(glow.geometry().contains(label.geometry()))
        self.assertEqual(dialog.settings(), original)
        QTest.qWait(2600)
        self.assertFalse(isValid(glow))
        dialog.nav.setCurrentRow(PAGE_INDEX['guide'])
        guide.back.click()
        self.assertEqual(guide.search.text(), '全屏观看')
        guide.search.setText('不存在的教程ZZ123')
        self.assertEqual(guide.results, [])
        guide.search.clear()
        self.assertEqual(guide.view, ('home', ''))
        dialog.resize(760, 850)
        QTest.qWait(100)
        self.assertEqual(guide.sections.columns, 1)
        self.assertLess(guide.categories.columns, 3)
        self.assertEqual(guide.scroll.horizontalScrollBar().maximum(), 0)

    def test_article_reflects_shortcut_changes_after_navigation(self):
        dialog, guide = self.open_guide()
        guide._open('article', 'fullscreen')
        dialog.nav.setCurrentRow(PAGE_INDEX['shortcuts'])
        dialog.stack.finish_transition()
        dialog.shortcut_page._row_toggles['focus'].setChecked(False)
        dialog.nav.setCurrentRow(PAGE_INDEX['guide'])
        dialog.stack.finish_transition()
        QTest.qWait(80)
        text = ' '.join(label.text() for label in guide.detail.findChildren(QLabel))
        self.assertIn('已禁用', text)
        self.assertNotIn('Ctrl+K', text)

    def test_missing_articles_keep_tour_and_updates_available(self):
        with patch('ddm.settings_guide.articles', return_value={}):
            dialog, guide = self.open_guide()
            self.assertFalse(guide.categories.buttons)
            self.assertTrue(guide.actions['overview'].isVisible())
            self.assertTrue(guide.version.isVisible())

    def test_update_sync_and_global_search_into_marks(self):
        dialog, guide = self.open_guide()
        tag = guide.version.text()
        dialog.set_guide_offer({'version': '98.6.0', 'notes': '- 新版演示内容'})
        self.assertIn('98.6.0', guide.summary.text())
        self.assertEqual(guide.version.text(), tag)
        guide._open('release')
        self.assertIn('新版演示内容', ' '.join(w.text() for w in guide.detail.findChildren(QLabel)))
        dialog.set_guide_offer(None)
        self.assertNotIn('新版演示内容', ' '.join(w.text() for w in guide.detail.findChildren(QLabel)))
        dialog.navigationRequested.emit('guide', '功能标记', '重置已读')
        QTest.qWait(80)
        self.assertTrue(guide.mark_options.isVisible())
        dialog.navigationRequested.emit('guide', '新手导览', '快速设置')
        QTest.qWait(80)
        self.assertTrue(guide.sections.isVisible())
        self.assertFalse(guide.mark_options.isVisible())


class CurrentReleaseMarks(unittest.TestCase):
    @patch.dict('ddm.feature_marks.FEATURES', announcement='improved')
    def test_announcement_and_import_share_parent_receipts(self):
        from types import SimpleNamespace
        from PySide6.QtCore import Signal
        from ddm.feature_mark_ui import MarksOverlay, install, mark_notice
        from ddm.notification_center import NotificationButton

        class Host(QWidget):
            importFollowsClicked = Signal()
            tileCreated = Signal()

        host = Host()
        self.addCleanup(host.deleteLater)
        host.settings = {}
        host._save_timer = SimpleNamespace(start=lambda: None)
        host.sidebar = host.wall = host
        host.navigation = SimpleNamespace(follow_button=QPushButton(host), add_button=QPushButton(host),
                                          collapsed_add_button=QPushButton(host))
        host.batch_button, host.settings_button, host.import_button = [QPushButton(host) for _ in range(3)]
        host.notification_button = NotificationButton(host)
        host.tiles = []
        host.danmaku_lifecycle = SimpleNamespace(panels=lambda: [])
        install(host)
        action = QPushButton(host)
        mark_notice(action, host, 'announcement')
        tab = host.notification_button.center.tabs.buttons['announcements']
        self.assertTrue(tab.findChild(MarksOverlay).colors)
        action.click()
        self.assertFalse(tab.findChild(MarksOverlay).colors)
        self.assertFalse(host.notification_button.findChild(MarksOverlay).colors)
        parent = host.navigation.follow_button.findChild(MarksOverlay)
        self.assertTrue(parent.colors)
        host.importFollowsClicked.emit()
        self.assertFalse(parent.colors)
        self.assertEqual(host.feature_marks.read, {'announcement', 'import_follow'})

    def test_shared_receipts_and_lazy_labels(self):
        from ddm.feature_mark_ui import MarksOverlay
        from ddm.feature_marks import FeatureMarks, PAGES, FEATURES, BATCH
        self.assertEqual(BATCH, 'v1.1.8-r0')
        from types import SimpleNamespace
        host = QWidget()
        self.addCleanup(host.deleteLater)
        host.recorder = SimpleNamespace(history=object())
        settings = dict(config.DEFAULT_SETTINGS, feature_marks=FeatureMarks(None, {}).snapshot())
        dialog = SettingsDialog(settings, {}, host, preview=True)
        self.addCleanup(dialog.deleteLater)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        plugins = QWidget(dialog)
        plugins.segments = SimpleNamespace(buttons={'installed': QPushButton(plugins)})
        updates = QWidget(dialog)
        updates.check = QPushButton(updates)
        dialog._page_factories[PAGE_INDEX['plugins']] = lambda: plugins
        dialog._page_factories[PAGE_INDEX['updates']] = lambda: updates
        dialog.show()
        marks = dialog.navigation.feature_marks
        for page in ('recording', 'danmaku', 'notifications', 'plugins', 'updates'):
            dialog.nav.setCurrentRow(PAGE_INDEX[page])
            labels = {x.entries[0]: x for x in dialog.stack.currentWidget().findChildren(MarksOverlay)}
            self.assertEqual(set(labels), set(PAGES[page]), page)
            self.assertTrue(all(x.colors for x in labels.values()))
            for key, item in labels.items():
                self.assertTrue(item.parentWidget().rect().contains(item.geometry()), key)
                marks.seen(key)
                self.assertFalse(item.colors)
            self.assertFalse(marks.dots(PAGES[page]))
        self.assertEqual(FEATURES.keys() - marks.read, {'import_follow'})
        dialog.close()

    def test_embedded_recording_replacement_and_shared_update_page(self):
        from ddm.feature_mark_ui import MarksOverlay, bind_page_marks
        from ddm.feature_marks import FeatureMarks, PAGES
        host = QWidget()
        self.addCleanup(host.deleteLater)
        marks = FeatureMarks(host, {})
        dialog = SettingsDialog(dict(config.DEFAULT_SETTINGS), {}, host, preview=True, hosted=True)
        bind_page_marks(dialog, marks)
        first = dialog.recording_page
        expected = set(PAGES['recording']) - {'recording_history'}
        self.assertEqual({x.entries[0] for x in first.findChildren(MarksOverlay)}, expected)
        dialog._replace_recording_settings_page(first, first.values())
        labels = {x.entries[0]: x for x in dialog.recording_page.findChildren(MarksOverlay)}
        self.assertEqual(set(labels), expected)
        marks.seen('recording_files')
        self.assertFalse(labels['recording_files'].colors)
        updates = QWidget(host)
        updates.check = QPushButton(updates)
        for _ in range(2):
            dialog.pageCreated.emit(PAGE_INDEX['updates'], updates)
        self.assertEqual(len(updates.check.findChildren(MarksOverlay)), 1)


class FeatureMarkTests(unittest.TestCase):
    def setUp(self):
        # Keep the previous release's interaction cases independent of this release's catalog.
        from ddm.feature_marks import PAGES, SETTINGS, FEATURES
        pages = {'general': {'snapshot': 'new'}, 'appearance': {'appearance': 'improved'},
                 'danmaku': {'focus': 'new', 'video_danmaku': 'improved'},
                 'recording': {'record_entry': 'changed', 'save_on_stop': 'changed'},
                 'streamer_defaults': {'auto_cache': 'new'}, 'tray': {'input_menu': 'new'},
                 'plugins': {'repository': 'new'}, 'guide': {'explore': 'new'}}
        settings = {key: kind for row in pages.values() for key, kind in row.items()}
        self.enterContext(patch.dict(PAGES, pages, clear=True))
        self.enterContext(patch.dict(SETTINGS, settings, clear=True))
        self.enterContext(patch.dict(FEATURES, dict(settings, batch_follow='new', import_follow='improved'), clear=True))

    def test_upgrade_from_legacy_batch_keeps_preferences_but_renews_five_days(self):
        from ddm.feature_marks import BATCH, FEATURES, LIFETIME, FeatureMarks
        now = 2000000
        self.assertNotEqual(BATCH, 'after-1.1.2')
        legacy = dict(batch='after-1.1.2', start=now - LIFETIME, read=list(FEATURES),
                      hidden=['improved'], colors={'new': '#234567'})
        with patch('ddm.feature_marks.time', return_value=now):
            marks = FeatureMarks(None, legacy)
            self.assertEqual(marks.start, now)
            self.assertFalse(marks.read)
            self.assertEqual(marks.colors['new'], '#234567')
            self.assertEqual(marks.hidden, {'improved'})
            self.assertTrue(marks.visible('snapshot'))
            self.assertFalse(marks.visible('appearance'))
            self.assertFalse(marks.visible('wall_outer_seamless'))
            marks.seen('snapshot')
            saved = marks.snapshot()
        with patch('ddm.feature_marks.time', return_value=now + 1):
            resumed = FeatureMarks(None, saved)
            self.assertFalse(resumed.visible('snapshot'))
            self.assertEqual(resumed.start, now)
        with patch('ddm.feature_marks.time', return_value=now + LIFETIME):
            expired = FeatureMarks(None, saved)
            expired.set_all(False)
            self.assertFalse(expired.dots(FEATURES))

    def test_release_dots_share_read_receipts_across_entry_points(self):
        from types import SimpleNamespace
        from PySide6.QtCore import Signal
        from ddm.feature_mark_ui import install, MarksOverlay
        from ddm.feature_marks import BATCH, PAGES, TYPES

        class Host(QWidget):
            tileCreated = Signal(object)
            importFollowsClicked = Signal()

        host = Host()
        self.addCleanup(host.deleteLater)
        host.settings = {}
        host._save_timer = SimpleNamespace(start=lambda: None)
        host.sidebar = host.wall = host
        host.navigation = SimpleNamespace(follow_button=QPushButton(host), add_button=QPushButton(host),
                                          collapsed_add_button=QPushButton(host))
        host.batch_button = QPushButton(host)
        host.settings_button = QPushButton(host)
        host.import_button = QPushButton(host)
        trigger = QPushButton(host)
        panel = SimpleNamespace(focus_drawer=SimpleNamespace(trigger=trigger))
        host.danmaku_lifecycle = SimpleNamespace(panels=lambda: [panel])
        host.tiles = [SimpleNamespace(recording_button=QPushButton(host), danmaku_settings_button=QPushButton(host))]
        install(host)
        marks = host.feature_marks
        self.assertEqual(host.settings['feature_marks']['batch'], BATCH)
        parent = host.navigation.follow_button.findChild(MarksOverlay)
        host.navigation.follow_button.click()
        self.assertEqual(len(parent.colors), 2)
        host.batch_button.click()
        self.assertEqual(parent.colors, [TYPES['improved'][1]])
        host.importFollowsClicked.emit()
        self.assertFalse(parent.colors)
        second = SimpleNamespace(recording_button=QPushButton(host), danmaku_settings_button=QPushButton(host))
        host.tileCreated.emit(second)
        self.assertTrue(second.recording_button.findChild(MarksOverlay).colors)
        host.tiles[0].recording_button.click()
        self.assertFalse(second.recording_button.findChild(MarksOverlay).colors)
        self.assertEqual(marks.dots(PAGES['recording']), [TYPES['changed'][1]])
        marks.seen('save_on_stop')
        self.assertFalse(marks.dots(PAGES['recording']))
        self.assertIn('record_entry', host.settings['feature_marks']['read'])
        trigger.click()
        self.assertEqual(marks.dots(PAGES['danmaku']), [TYPES['improved'][1]])
        second.danmaku_settings_button.click()
        self.assertFalse(marks.dots(PAGES['danmaku']))
        self.assertFalse(host.tiles[0].danmaku_settings_button.findChild(MarksOverlay).colors)

    def test_release_labels_on_lazy_and_rebuilt_controls(self):
        from ddm.feature_marks import FeatureMarks
        from ddm.feature_mark_ui import MarksOverlay
        settings = dict(config.DEFAULT_SETTINGS, feature_marks=FeatureMarks(None, {}).snapshot())
        dialog = SettingsDialog(settings, {}, preview=True,
                                streamer_rooms={'101': {'name': '示例', 'followed': True, 'platform': 'B 站'}})
        self.addCleanup(dialog.deleteLater)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.show()
        self.assertFalse(dialog._loaded_pages)
        for page, expected in [('general', {'snapshot'}), ('recording', {'record_entry', 'save_on_stop'}),
                               ('tray', {'input_menu'}), ('guide', {'explore'})]:
            dialog.nav.setCurrentRow(PAGE_INDEX[page])
            self.assertEqual({x.entries[0] for x in dialog.stack.currentWidget().findChildren(MarksOverlay)}, expected)
        dialog.nav.setCurrentRow(PAGE_INDEX['streamer_defaults'])
        profiles = dialog._loaded_pages[PAGE_INDEX['streamer_defaults']]
        profiles.add('101')
        card = next(iter(profiles.cards.values()))
        self.assertEqual(card.findChild(MarksOverlay).entries, ('auto_cache',))
        card.auto_cache.activated.emit(1)
        dialog.nav.setCurrentRow(PAGE_INDEX['wall'])
        self.assertIn('auto_cache', dialog.navigation.feature_marks.read)
        self.assertFalse(dialog.navigation.feature_marks.visible('grouping'))
        dialog.close()

    def test_plugin_repository_buttons_share_the_plugin_page_marker(self):
        from PySide6.QtCore import Signal
        from ddm.feature_marks import FeatureMarks
        from ddm.feature_mark_ui import MarksOverlay
        from ddm.plugin_details_ui import PluginDetailsPanel

        class TestPage(QWidget):
            controlsChanged = Signal()
            changed = Signal()

        settings = dict(config.DEFAULT_SETTINGS, feature_marks=FeatureMarks(None, {}).snapshot())
        dialog = SettingsDialog(settings, {}, preview=True)
        self.addCleanup(dialog.deleteLater)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        page = TestPage()
        page.store_page = TestPage(page)
        dialog._page_factories[PAGE_INDEX['plugins']] = lambda: page
        dialog.show()
        dialog.nav.setCurrentRow(PAGE_INDEX['plugins'])
        entry = dict(id='example', name='示例')
        with patch.object(PluginDetailsPanel, 'refresh_action'), \
                patch('ddm.plugin_details_ui.plugin_repository_url', return_value='https://github.com/example/repo'), \
                patch('ddm.plugin_details_ui.QDesktopServices.openUrl') as launch:
            installed = PluginDetailsPanel(page, entry, installed_entry=entry)
            store = PluginDetailsPanel(page.store_page, entry)
            badge = installed.findChild(MarksOverlay)
            self.assertEqual(badge.entries, ('repository',))
            self.assertTrue(store.findChild(MarksOverlay).colors)
            badge.parentWidget().click()
            launch.assert_called_once()
            dialog.nav.setCurrentRow(PAGE_INDEX['wall'])
            self.assertFalse(store.findChild(MarksOverlay).colors)
        dialog.close()

    def test_read_scope_expiry_and_color_preferences(self):
        from ddm.feature_marks import FeatureMarks, PAGES, TYPES, LIFETIME, BATCH
        with patch('ddm.feature_marks.time', return_value=2000000):
            marks = FeatureMarks(None, {})
            self.assertEqual(marks.dots(PAGES['danmaku']), [TYPES['new'][1], TYPES['improved'][1]])
            self.assertEqual(marks.dots(PAGES['general']), [TYPES['new'][1]])
            self.assertNotIn('playback', PAGES)
            self.assertIn('streamer_defaults', PAGES)
            self.assertNotIn('wall', PAGES)
            marks.seen('video_danmaku')
            self.assertEqual(marks.dots(PAGES['danmaku']), [TYPES['new'][1]])
            marks.hidden.add('new')
            marks.colors['changed'] = '#123456'
            self.assertEqual(marks.dots(PAGES['danmaku']), [])
            saved = marks.snapshot()
            self.assertEqual(FeatureMarks(None, saved).snapshot(), saved)
            old = FeatureMarks(None, dict(saved, batch='previous'))
            self.assertFalse(old.read)
            self.assertEqual(old.colors['changed'], '#123456')
            self.assertEqual(old.hidden, {'new'})
            self.assertEqual(old.snapshot()['batch'], BATCH)
        with patch('ddm.feature_marks.time', return_value=2000000 + LIFETIME):
            expired = FeatureMarks(None, saved)
            self.assertFalse(expired.visible('focus'))
            expired.set_all(False)
            self.assertFalse(expired.visible('focus'))

    def test_settings_labels_read_actions_and_autosave(self):
        from ddm.feature_mark_ui import MarksOverlay
        from ddm.feature_marks import FeatureMarks, PAGES
        from ddm.settings_navigation import HelpButton
        settings = dict(config.DEFAULT_SETTINGS, feature_marks=FeatureMarks(None, {}).snapshot(),
                        bili_viewing_report=True, bili_viewing_scope='all')
        dialog = SettingsDialog(settings, {}, preview=True)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.navigation.add_guide_entry(dialog)
        self.addCleanup(dialog.deleteLater)
        dialog.resize(1200, 800)
        dialog.show()
        APP.processEvents()
        marks = dialog.navigation.feature_marks
        changes = []
        dialog.auto_save.requested.connect(changes.append)
        dialog.auto_save.start()
        self.assertFalse(marks.read)
        dialog.nav.setCurrentRow(PAGE_INDEX['wall'])
        self.assertFalse(marks.read)
        dialog.nav.setCurrentRow(PAGE_INDEX['danmaku'])
        labels = {item.entries[0]: item for item in dialog.findChildren(MarksOverlay)}
        self.assertEqual(set(labels), {'snapshot', 'focus', 'video_danmaku'})
        self.assertEqual(labels['snapshot'].parentWidget().text(), '自动复制到剪贴板')
        for overlay in labels.values():
            self.assertTrue(overlay.testAttribute(Qt.WA_TransparentForMouseEvents))
        dialog.danmaku_page.focus_rules.enabled_switch.click()
        self.assertFalse(labels['focus'].isHidden())
        self.assertFalse(marks.read)
        dialog.nav.setCurrentRow(PAGE_INDEX['appearance'])
        self.assertEqual(marks.read, {'focus'})
        dialog.nav.setCurrentRow(PAGE_INDEX['danmaku'])
        self.assertTrue(labels['focus'].isHidden())
        self.assertFalse(labels['video_danmaku'].isHidden())
        dialog.danmaku_page.video_danmaku_scale.click()
        self.assertTrue(marks.dots(PAGES['danmaku']))
        dialog.nav.setCurrentRow(PAGE_INDEX['appearance'])
        self.assertFalse(marks.dots(PAGES['danmaku']))
        self.assertFalse(any(b.text() == '全部已读' for b in dialog.appearance_page.findChildren(QPushButton)))
        dialog.guide_progress = {'step': 'drag'}
        dialog.findChild(HelpButton).click()
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.nav.currentRow(), PAGE_INDEX['guide'])
        self.assertNotIn('explore', marks.read)
        self.assertTrue(marks.dots(PAGES['general']))
        from ddm.guide_updates import current_release
        tag, date, points, _ = current_release()
        guide = dialog.stack.currentWidget()
        self.assertIn(tag, guide.version.text())
        self.assertIn(date, guide.version.text())
        if points:
            self.assertEqual(guide.summary.text(), points[0])
        actions = {b.text(): b for b in dialog.stack.currentWidget().findChildren(QPushButton)}
        self.assertTrue({'继续上次', '从头观看', '快速设置'} <= set(actions))
        from ddm.ui import ToggleSwitch
        actions['功能标记'].click()
        self.assertTrue(guide.mark_options.isVisible())
        switch = guide.findChildren(ToggleSwitch)[0]
        switch.click()
        self.assertIn('new', marks.hidden)
        self.assertTrue(labels['snapshot'].isHidden())
        actions['恢复默认'].click()
        self.assertNotIn('new', marks.hidden)
        self.assertTrue(switch.isChecked())
        self.assertTrue(labels['focus'].isHidden())
        actions['全部已读'].click()
        self.assertFalse(marks.dots(PAGES['general']))
        QTest.qWait(2100)
        dialog.auto_save.acknowledge()
        actions['重置已读'].click()
        self.assertTrue(marks.dots(PAGES['general']))
        dialog.auto_save.flush()
        dialog.auto_save.acknowledge()
        dialog.nav.setCurrentRow(PAGE_INDEX['wall'])
        self.assertFalse(marks.read)
        dialog.findChild(HelpButton).click()
        QTest.qWait(2100)
        self.assertNotIn('explore', marks.read)
        dialog.reject()
        self.assertTrue(dialog.isVisible())
        self.assertNotIn('explore', marks.read)
        self.assertIn('explore', changes[-1]['settings']['feature_marks']['read'])
        dialog.auto_save.acknowledge()
        self.assertFalse(dialog.isVisible())
        self.assertIn('explore', marks.read)
        self.assertNotIn('explore', settings['feature_marks']['read'])

    def test_settings_dwell_only_reads_the_current_visible_page(self):
        from ddm.feature_marks import FeatureMarks, PAGES
        from ddm.feature_mark_ui import MarksOverlay
        settings = dict(config.DEFAULT_SETTINGS, feature_marks=FeatureMarks(None, {}).snapshot(),
                        bili_viewing_report=True, bili_viewing_scope='all')
        dialog = SettingsDialog(settings, {}, preview=True)
        self.addCleanup(dialog.deleteLater)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.show()
        marks = dialog.navigation.feature_marks
        self.assertTrue(marks.dots(PAGES['general']))
        dialog.nav.setCurrentRow(PAGE_INDEX['recording'])
        dialog.hide()
        QTest.qWait(2100)
        self.assertFalse(marks.read)
        dialog.nav.setCurrentRow(PAGE_INDEX['general'])
        dialog.show()
        before = dialog.settings()
        QTest.qWait(2100)
        self.assertEqual(dialog.settings(), before)
        self.assertFalse(marks.read)
        self.assertTrue(all(not b.isHidden() for b in dialog.general_page.findChildren(MarksOverlay)
                            if b.entries[0] in PAGES['general']))
        dialog.nav.setCurrentRow(PAGE_INDEX['recording'])
        self.assertEqual(marks.read, set(PAGES['general']))
        self.assertFalse(marks.dots(PAGES['general']))
        self.assertTrue(marks.dots(PAGES['recording']))
        self.assertTrue(all(b.isHidden() for b in dialog.general_page.findChildren(MarksOverlay)
                            if b.entries[0] in PAGES['general']))
        self.assertEqual(dialog.settings(), dict(before, feature_marks=marks.snapshot()))
        dialog.recording_page.replay_save_on_stop.click()
        self.assertTrue(marks.visible('save_on_stop'))
        dialog.nav.setCurrentRow(PAGE_INDEX['playback'])
        self.assertFalse(marks.visible('save_on_stop'))
        self.assertTrue(marks.visible('record_entry'))
        dialog.nav.setCurrentRow(PAGE_INDEX['recording'])
        QTest.qWait(2100)
        self.assertTrue(marks.dots(PAGES['recording']))
        dialog.close()
        self.assertFalse(marks.dots(PAGES['recording']))
        self.assertTrue(marks.dots(PAGES['danmaku']))

    def test_quick_click_close_excludes_time_waiting_for_save(self):
        from ddm.feature_marks import FeatureMarks
        settings = dict(config.DEFAULT_SETTINGS, feature_marks=FeatureMarks(None, {}).snapshot())
        dialog = SettingsDialog(settings, {}, preview=True)
        self.addCleanup(dialog.deleteLater)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.show()
        dialog.nav.setCurrentRow(PAGE_INDEX['danmaku'])
        dialog.auto_save.start()
        changes = []
        dialog.auto_save.requested.connect(changes.append)
        dialog.danmaku_page.focus_rules.enabled_switch.click()
        dialog.auto_save.flush()
        self.assertNotIn('feature_marks', changes[0]['settings'])
        dialog.reject()
        QTest.qWait(2100)
        dialog.auto_save.acknowledge()
        self.assertEqual(changes[-1]['settings']['feature_marks']['read'], ['focus'])
        self.assertFalse(dialog.navigation.feature_marks.read)
        dialog.auto_save.acknowledge()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(dialog.navigation.feature_marks.read, {'focus'})

    @patch.dict('ddm.feature_marks.LAYOUTS', custom_grid16_169='new', grouping='changed')
    @patch.dict('ddm.feature_marks.FEATURES', custom_grid16_169='new', grouping='changed')
    def test_layout_dwell_does_not_apply_a_preset(self):
        from ddm.feature_mark_ui import mark_layout
        from ddm.feature_marks import FeatureMarks, LAYOUTS
        from ddm.layout_picker import LayoutPicker
        from ddm.layouts import CUSTOM_GRID_GROUP
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        marks = FeatureMarks(parent, {})
        picker = LayoutPicker('1x1', parent)
        picker.setAttribute(Qt.WA_DontShowOnScreen)
        chosen = []
        picker.chosen.connect(chosen.append)
        mark_layout(picker, marks)
        picker.show()
        normal = picker.group()
        picker.set_group(CUSTOM_GRID_GROUP)
        picker.set_group(normal)
        QTest.qWait(1100)
        self.assertFalse(marks.read)
        picker.set_group(CUSTOM_GRID_GROUP)
        self.assertEqual(marks.read, {'grouping'})
        QTest.qWait(1100)
        self.assertTrue(marks.dots(LAYOUTS))
        picker.set_group(normal)
        self.assertFalse(marks.dots(LAYOUTS))
        self.assertFalse(chosen)
        marks.set_all(False)
        picker.set_group(CUSTOM_GRID_GROUP)
        other = next(key for key in picker.card_ids() if key.startswith('custom_grid') and key != 'custom_grid16_169')
        picker.chosen.emit(other)
        self.assertFalse(marks.read)
        picker.close()
        self.assertFalse(marks.dots(LAYOUTS))

    @patch.dict('ddm.feature_marks.LAYOUTS', custom_grid16_169='new', grouping='changed')
    @patch.dict('ddm.feature_marks.FEATURES', custom_grid16_169='new', grouping='changed',
                announcement='new', replace='improved')
    def test_wall_entry_marks_do_not_consume_clicks(self):
        from ddm.feature_mark_ui import MarksOverlay, mark_layout, mark_notice
        from ddm.feature_marks import FeatureMarks, LAYOUTS
        from ddm.layout_picker import LayoutPicker
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        marks = parent.feature_marks = FeatureMarks(parent, {})
        picker = LayoutPicker('1x1', parent)
        mark_layout(picker, marks)
        cards = {o.entries[0]: o.parentWidget() for o in picker.findChildren(MarksOverlay)}
        self.assertEqual(set(cards), {'custom_grid16_169'})
        self.assertNotIn('grouping', marks.read)
        chosen = []
        picker.chosen.connect(chosen.append)
        picker.setAttribute(Qt.WA_DontShowOnScreen)
        from ddm.layouts import CUSTOM_GRID_GROUP
        picker.set_group(CUSTOM_GRID_GROUP)
        picker.show()
        cards['custom_grid16_169'].click()
        self.assertEqual(chosen, ['custom_grid16_169'])
        self.assertTrue({'custom_grid16_169', 'grouping'} <= marks.read)
        self.assertFalse(marks.dots(LAYOUTS))
        action = QPushButton('替换', parent)
        mark_notice(action, parent, 'live')
        mark_notice(action, parent, 'announcement')
        action.click()
        self.assertIn('announcement', marks.read)
        self.assertNotIn('replace', marks.read)


class SettingsNavigationTests(unittest.TestCase):
    def setUp(self):
        self.dialog = SettingsDialog(dict(config.DEFAULT_SETTINGS), {}, preview=True)
        self.dialog.setAttribute(Qt.WA_ShowWithoutActivating)
        self.dialog.resize(1000, 750)
        self.dialog.show()
        APP.processEvents()
        self.navigation = self.dialog.navigation
        self.position = self.dialog.content.mapToGlobal(QPoint(250, 160))
        self.patches = [patch.object(QCursor, 'pos', side_effect=lambda: QPoint(self.position)),
                        patch.object(self.dialog, 'isActiveWindow', return_value=True),
                        patch('ddm.settings_navigation.motion.enabled', return_value=False)]
        for item in self.patches:
            item.start()
        self.addCleanup(self.dispose)

    def dispose(self):
        for item in reversed(self.patches):
            item.stop()
        self.dialog.close()
        self.dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_search_lists_settings_and_keeps_categories_and_pages_lazy(self):
        nav = self.dialog.nav
        self.assertEqual(nav.count(), 15)
        self.assertTrue(nav.item(PAGE_INDEX['guide']).isHidden())
        self.assertEqual(nav.item(PAGE_INDEX['diagnostics']).data(Qt.UserRole), "diagnostics")
        self.assertFalse(self.dialog._loaded_pages)
        self.assertEqual([nav.item(i).data(Qt.UserRole) for i in range(nav.count())],
                         [key for key, _label in self.dialog.PAGES])
        search = self.navigation.search
        search.setFocus()
        for term in ('功能栏视觉效果', '神灯', '面板动效'):
            search.setText(term)
            self.assertEqual(search.results.item(0).data(Qt.UserRole),
                             (PAGE_INDEX['appearance'], '视觉效果', '功能栏视觉效果'))
        search.setText('功能标记')
        self.assertEqual(search.results.item(0).data(Qt.UserRole), (PAGE_INDEX['guide'], '功能标记', '功能标记'))
        search.setText('防')
        self.assertEqual(search.results.item(0).data(Qt.UserRole),
                         (PAGE_INDEX['general'], '窗口与托盘', '防熄屏'))
        search.setText('无边界布局')
        self.assertEqual([search.results.item(i).data(Qt.UserRole) for i in range(2)],
                         [(PAGE_INDEX['wall'], '画面显示', label) for label in ('内部无边界', '外部无边界')])
        search.setText('视频适应')
        self.assertEqual(search.results.item(0).data(Qt.UserRole),
                         (PAGE_INDEX['wall'], '画面显示', '视频适应'))
        for term in ('B 站观看时长上报', 'B站亲密度任务'):
            search.setText(term)
            self.assertEqual(search.results.item(0).data(Qt.UserRole),
                             (PAGE_INDEX['general'], 'B 站直播', 'B站亲密度任务'))
        search.setText('即将完成优先')
        self.assertEqual(search.results.item(0).data(Qt.UserRole),
                         (PAGE_INDEX['general'], 'B 站直播', '基础顺序'))
        search.setText('观看时长上报范围')
        self.assertEqual(search.results.item(0).data(Qt.UserRole),
                         (PAGE_INDEX['general'], 'B 站直播', '观看时长上报范围'))
        search.setText('发送栏')
        self.assertEqual(search.results.item(0).data(Qt.UserRole),
                         (PAGE_INDEX['danmaku'], '弹幕浮窗', '浮窗弹幕发送栏'))
        for term in ('自动佩戴', '自动换牌', '切换粉丝牌'):
            search.setText(term)
            self.assertEqual(search.results.item(0).data(Qt.UserRole),
                             (PAGE_INDEX['danmaku'], 'B 站弹幕发送', '发送前自动佩戴本房粉丝牌'))
        search.setText('最低直播荣耀等级')
        self.assertEqual(search.results.item(0).data(Qt.UserRole),
                         (PAGE_INDEX['danmaku'], '屏蔽管理', '最低直播荣耀等级'))
        search.setText('外观')
        self.assertEqual(search.results.item(0).text(), '没有匹配的设置项')
        search.setText('shi pin ma lv')
        self.assertIn('视频码率', search.results.item(0).text())
        self.assertIn('录制 › 本体录制与编码', search.results.item(0).text())
        self.assertFalse(self.dialog._loaded_pages)
        self.assertEqual([i for i in range(nav.count()) if nav.isRowHidden(i)], [PAGE_INDEX['guide']])
        QTest.keyClick(search.completer().popup(), Qt.Key_Return)
        APP.processEvents()
        self.assertEqual(nav.currentRow(), PAGE_INDEX['recording'])
        self.assertEqual(self.dialog.stack.currentIndex(), PAGE_INDEX['recording'])
        self.assertEqual(list(self.dialog._loaded_pages), [PAGE_INDEX['recording']])
        self.assertEqual(search.text(), '')
        search.setFocus()
        search.setText('no-such-setting')
        self.assertEqual(search.results.item(0).text(), '没有匹配的设置项')
        self.assertFalse(search.results.item(0).isEnabled())
        QTest.keyClick(search.completer().popup(), Qt.Key_Escape)
        QTest.mouseClick(self.navigation.rail_button, Qt.LeftButton)
        self.assertTrue(self.navigation.search.isVisible())
        self.assertEqual([i for i in range(nav.count()) if nav.isRowHidden(i)], [PAGE_INDEX['guide']])
        self.assertEqual(self.navigation.width(), SettingsNavigation.COMPACT_WIDTH)
        self.assertEqual(nav.item(PAGE_INDEX['recording']).toolTip(), '录制')
        nav.item(PAGE_INDEX['updates']).setData(Qt.UserRole+1, True)
        self.assertTrue(nav.item(PAGE_INDEX['updates']).data(Qt.UserRole+1))
        self.assertFalse(self.navigation.grab().isNull())
        nav.setCurrentRow(PAGE_INDEX['danmaku'])
        self.assertEqual(self.dialog.stack.currentWidget(), self.dialog.danmaku_page)
        self.assertTrue(self.navigation.collapsed)

    def test_category_links_search_and_audio_edits(self):
        from ddm.settings_navigation import LINKS, SettingsLinkButton
        from ddm.ui import ActionButton
        dialog = self.dialog
        dialog.auto_save.start()
        changes = []
        dialog.auto_save.requested.connect(changes.append)
        for source, links in LINKS.items():
            for card, caption, destination, _section, _label in links:
                dialog.nav.setCurrentRow(PAGE_INDEX[source])
                page = dialog.general_page if source == 'general' else dialog.stack.currentWidget()
                section = page.sections.section(card)
                button = section.findChild(ActionButton, 'SettingsRelatedAction')
                self.assertIsInstance(button, SettingsLinkButton)
                title = next(item for item in section.findChildren(QLabel) if item.buddy() is button)
                action = '管理菜单' if destination == 'tray' else '前往' + dialog.PAGES[PAGE_INDEX[destination]][1]
                self.assertEqual(title.text(), caption)
                self.assertEqual(button.text(), action)
                self.assertEqual(button.accessibleName(), f'{caption}，{action}')
                dialog.stack.finish_transition()
                for width in (780, 1320):
                    dialog.resize(width, 780)
                    APP.processEvents()
                    divider = section.findChild(QWidget, 'SettingsRelatedDivider')
                    self.assertTrue(button.isVisible() and title.isVisible())
                    self.assertLess(divider.geometry().bottom(), title.y())
                    self.assertEqual(title.x(), divider.x())
                    self.assertLess(title.geometry().right(), button.x())
                    self.assertEqual(button.geometry().right(), divider.geometry().right())
                    self.assertTrue(section.rect().contains(button.geometry()))
                    self.assertGreaterEqual(button.width(), button.sizeHint().width())
                    self.assertGreaterEqual(button.width() - button.fontMetrics().horizontalAdvance(action), 56)
                button.click()
                APP.processEvents()
                self.assertEqual(dialog.nav.currentRow(), PAGE_INDEX[destination])
        dialog.auto_save.flush()
        self.assertFalse(changes)
        dialog.nav.setCurrentRow(PAGE_INDEX['playback'])
        dialog.general_page.normalization_editor.controls['hold'].setValue(4.5)
        dialog.auto_save.flush()
        self.assertEqual(changes[-1]['settings']['volume_normalization_curve']['hold'], 4.5)
        self.assertTrue(dialog.general_page.normalization_editor.isVisible())
        dialog.nav.setCurrentRow(PAGE_INDEX['general'])
        dialog._reset_current()
        self.assertEqual(dialog.settings()['volume_normalization_curve']['hold'], 4.5)

    def test_search_legacy_audio_name(self):
        search = self.navigation.search
        search.setFocus()
        search.setText('全屏独享')
        self.assertEqual(search.results.item(0).data(Qt.UserRole),
                         (PAGE_INDEX['playback'], '默认声音', '全屏时独享声音'))

    def test_search_scrolls_to_the_item_on_the_current_page(self):
        search = self.navigation.search
        scroll = self.dialog.general_scroll
        self.dialog.resize(760, 530)
        APP.processEvents()
        search.setFocus()
        search.setText('隐藏后暂停播放')
        self.assertEqual(search.results.rowCount(), 1)
        result = search.results.item(0)
        self.assertIn('常规 › 窗口与托盘', result.text())
        menu_target = result.data(Qt.UserRole)
        for query in ('导入备份', '导出设置与关注'):
            search.setText(query)
            self.assertEqual(search.results.rowCount(), 1)
            self.assertIn('数据与存储 › 设置与关注备份', search.results.item(0).text())
        self.assertFalse(self.dialog._loaded_pages)
        search.setText('剪贴板')
        self.assertIn('常规 › 直播快照', search.results.item(0).text())
        search.setText('截图保存目录')
        self.assertEqual(search.results.rowCount(), 1)
        self.assertIn('数据与存储 › 直播快照', search.results.item(0).text())
        popup = search.completer().popup()
        with patch('ddm.cache_settings.CacheUsagePanel.refresh'):
            QTest.mouseClick(popup.viewport(), Qt.LeftButton,
                             pos=popup.visualRect(popup.model().index(0, 0)).center())
            deadline = QDeadlineTimer(1500)
            while self.dialog.nav.currentRow() != PAGE_INDEX['storage'] and not deadline.hasExpired():
                QTest.qWait(20)
            self.assertEqual(self.dialog.nav.currentRow(), PAGE_INDEX['storage'])
            page = self.dialog.data_page
            directory = page.screenshot_directory
            viewport = page.scroll.viewport()

            def directory_visible():
                return viewport.rect().contains(directory.mapTo(viewport, directory.rect().center()))

            while not directory_visible() and not deadline.hasExpired():
                QTest.qWait(20)
        self.assertTrue(directory_visible())
        self.assertFalse(page.scroll.horizontalScrollBar().isVisible())
        self.assertEqual(list(self.dialog._loaded_pages), [PAGE_INDEX['storage']])

        self.dialog.nav.setCurrentRow(PAGE_INDEX['general'])
        search.setFocus()
        search.setText('zi dong zhui zhen')
        row = next(search.results.item(i) for i in range(search.results.rowCount())
                   if search.results.item(i).text().startswith('B 站直播默认开启自动追帧'))
        self.assertIn('播放与声音 › 播放与解码', row.text())
        search.completer().popup().setCurrentIndex(search.completer().completionModel().index(row.row(), 0))
        QTest.keyClick(search.completer().popup(), Qt.Key_Return)
        deadline = QDeadlineTimer(1500)
        catchup = self.dialog.general_page._checks['bili_live_catchup']
        viewport = self.dialog.general_page.playback.viewport()
        while not deadline.hasExpired():
            if catchup.isVisible() and viewport.rect().contains(catchup.mapTo(viewport, catchup.rect().center())):
                break
            QTest.qWait(20)
        self.assertEqual(self.dialog.nav.currentRow(), PAGE_INDEX['playback'])
        self.assertTrue(viewport.rect().contains(catchup.mapTo(viewport, catchup.rect().center())))
        self.assertFalse(catchup.isChecked())

        self.dialog._open_search_result(PAGE_INDEX['general'], '窗口与托盘', '防熄屏')
        QTest.qWait(80)
        toggle = self.dialog.general_page._checks['keep_screen_awake']
        viewport = scroll.viewport()
        self.assertTrue(viewport.rect().contains(toggle.mapTo(viewport, toggle.rect().center())))

        self.dialog._open_search_result(*menu_target)
        QTest.qWait(80)
        self.assertEqual(self.dialog.nav.currentItem().text(), '常规')
        viewport = scroll.viewport()
        toggle = self.dialog.general_page.window_options.pause_playback
        self.assertTrue(viewport.rect().contains(toggle.mapTo(viewport, toggle.rect().center())))

    def test_streamer_cards_keep_two_native_configs_and_split_display_groups(self):
        rooms = {'1001': {'name': '主播甲', 'followed': True, 'platform': 'B 站',
                          'folder_id': 'later', 'folder': '音乐', 'folder_order': 1, 'clip_recording_available': True},
                 'huya:1001': {'name': '主播乙', 'followed': True, 'platform': '虎牙',
                               'folder_id': 'first', 'folder': '游戏', 'folder_order': 0}}
        dialog = SettingsDialog(dict(config.DEFAULT_SETTINGS, notice_windows_recording=True), {},
                                preview=True, streamer_rooms=rooms)
        self.addCleanup(dialog.deleteLater)
        dialog.auto_save.start()
        sent = []

        def receive_save(changes):
            sent.append(changes)
            dialog.auto_save.acknowledge()

        dialog.auto_save.requested.connect(receive_save)
        options = {'1001': [{'qn': 400, 'label': '蓝光'}, {'qn': 10000, 'label': '原画'}, {'qn': 15000, 'label': '2K'}],
                   'huya:1001': [{'qn': 2000, 'label': '蓝光'}, {'qn': 1, 'label': '原画'}]}
        dialog.streamerQualityRequested.connect(
            lambda key, token: dialog.receive_streamer_quality(key, token, options[key], ''))
        page_index = PAGE_INDEX['streamer_defaults']
        self.assertEqual(page_index, PAGE_INDEX['recording'] + 1)
        self.assertEqual(dialog.nav.item(page_index).text(), '关注与监控')
        self.assertEqual(dialog.navigation.heading(PAGE_INDEX['playback']), '观看体验')
        self.assertLess(PAGE_INDEX['danmaku'], page_index)
        self.assertLess(page_index, PAGE_INDEX['tray'])
        self.assertEqual(dialog.navigation.heading(page_index), '管理与操作')
        dialog.nav.setCurrentRow(page_index)
        page = dialog.stack.currentWidget()
        self.assertFalse(page.cards)
        from ddm.room_choice import RoomChoice
        picker = page.picker
        model = picker.model
        self.assertEqual(model.index(1, 0).data(Qt.UserRole), 'huya:1001')
        self.assertEqual(model.index(3, 0).data(Qt.UserRole), '1001')
        self.assertIn(rooms['huya:1001']['platform'], model.index(1, 0).data(Qt.AccessibleTextRole))
        self.assertFalse(picker.findChildren(RoomChoice))
        picker.search.setText('zby')
        self.assertEqual(model.rowCount(), 2)
        self.assertEqual(model.index(1, 0).data(Qt.UserRole), 'huya:1001')
        picker.scroll.clicked.emit(model.index(1, 0))
        picker.search.clear()
        self.assertEqual(model.index(1, 0).data(Qt.UserRole), '1001')
        picker.scroll.clicked.emit(model.index(1, 0))
        self.assertEqual(list(page.cards), [('huya:1001',), ('1001',)])
        for room_id in page.entries:
            card = page.cards[(room_id,)]
            self.assertFalse(card.details.isHidden())
            self.assertIn(rooms[room_id]['platform'], card.name.text())
            card.playback.setCurrentIndex(card.playback.findData({room_id: options[room_id][0]}))
            card.recording.setCurrentIndex(card.recording.findData({room_id: options[room_id][1]}))
            card.volume.setValue(0)
        page.merge.click()
        group = ('huya:1001', '1001')
        self.assertEqual(list(page.cards), [group])
        card = page.cards[group]
        self.assertLess(card.avatars['1001'].x() - card.avatars['huya:1001'].x(),
                        card.avatars['1001'].width())
        self.assertTrue(card.avatars['1001'].findChild(QWidget, 'StreamerAvatarPlatform'))
        self.assertIsNone(card.room_id)
        self.assertFalse(any(avatar.isChecked() for avatar in card.avatars.values()))
        self.assertEqual(card.playback.findText('2K'), -1)
        card.playback.setCurrentIndex(card.playback.findText('原画'))
        card.recording.setCurrentIndex(card.recording.findText('蓝光'))
        card.volume.setValue(61)
        APP.processEvents()
        self.assertEqual(list(page.cards), [group])
        self.assertEqual(page.entries['1001']['playback']['qn'], 10000)
        self.assertEqual(page.entries['huya:1001']['playback']['qn'], 1)
        self.assertEqual(page.entries['1001']['recording']['qn'], 400)
        self.assertEqual(page.entries['huya:1001']['recording']['qn'], 2000)
        self.assertEqual({row['volume'] for row in page.entries.values()}, {61})
        card.avatars['1001'].click()
        self.assertGreaterEqual(card.playback.findText('2K'), 0)
        card.avatars['1001'].click()
        self.assertIsNone(card.room_id)
        card.avatars['huya:1001'].click()
        card.volume.setValue(57)
        APP.processEvents()
        self.assertEqual(list(page.cards), [('huya:1001',), ('1001',)])
        self.assertEqual(page.entries['huya:1001']['volume'], 57)
        self.assertEqual(page.entries['1001']['volume'], 61)
        card = page.cards[('huya:1001',)]
        card.toggle.click()
        self.assertTrue(card.details.isHidden())
        self.assertTrue(card.remove_button.isVisibleTo(card))
        self.assertEqual(card.remove_button.accessibleName(), '移除设置')
        self.assertFalse(card.remove_button.text())
        self.assertFalse(any(widget.accessibleName() == '刷新画质' for widget in card.findChildren(QWidget)))
        self.assertIn('57%', card.summary_values['volume'].text())
        self.assertEqual(card.auto_record.currentData(), 'off')
        card.auto_record.setCurrentIndex(card.auto_record.findData('live'))
        APP.processEvents()
        card = page.cards[('huya:1001',)]
        card.windows_notice.click()
        card.auto_record_mode.setCurrentIndex(card.auto_record_mode.findData('clip'))
        APP.processEvents()
        card = page.cards[('huya:1001',)]
        self.assertFalse(card.auto_record_summary.isHidden())
        self.assertTrue(dialog.auto_save.flush())
        saved = sent[-1]['settings']['streamer_defaults']
        self.assertEqual(set(saved), {'1001', 'huya:1001'})
        self.assertEqual(saved['1001']['playback']['qn'], 10000)
        self.assertEqual(saved['huya:1001']['playback']['qn'], 1)
        self.assertEqual(saved['huya:1001']['recording_policy'], 'live')
        self.assertIs(saved['huya:1001']['windows_recording_notice'], True)
        self.assertEqual(saved['huya:1001']['auto_record_mode'], 'clip')
        self.assertNotIn('auto_record', saved['1001'])
        self.assertNotIn('windows_recording_notice', saved['1001'])
        self.assertNotIn('auto_record_mode', saved['1001'])
        saved_page = type(page)(dialog.settings(), {})
        self.addCleanup(saved_page.deleteLater)
        self.assertEqual(saved_page.values()['streamer_defaults'], saved)
        self.assertIsNone(saved_page.cards[('huya:1001',)].auto_record_mode)
        card.remove_button.click()
        self.assertTrue(dialog.auto_save.flush())
        self.assertEqual(set(sent[-1]['settings']['streamer_defaults']), {'1001'})
        self.assertEqual(page.undo_notice.undo_button.text(), '撤回')
        page.undo_notice.undo_button.click()
        self.assertTrue(dialog.auto_save.flush())
        self.assertEqual(sent[-1]['settings']['streamer_defaults'], saved)
        self.assertEqual(list(page.entries), ['huya:1001', '1001'])

    def test_streamer_recording_options_independently_split_merged_cards(self):
        rooms = {key: {'name': key, 'followed': True, 'clip_recording_available': True}
                 for key in ('1001', '1002')}
        rows = {key: {'name': key, 'auto_record': True} for key in rooms}
        dialog = SettingsDialog(dict(config.DEFAULT_SETTINGS, streamer_defaults=rows,
                                     streamer_defaults_merge_identical=True, notice_windows_recording=True), {},
                                preview=True, streamer_rooms=rooms)
        self.addCleanup(dialog.deleteLater)
        dialog.nav.setCurrentRow(PAGE_INDEX['streamer_defaults'])
        page = dialog.stack.currentWidget()
        group = ('1001', '1002')
        for field, change in (
                ('monitor_live', lambda card: card.monitor_live.click()),
                ('windows_live_notice', lambda card: card.live_notice.click()),
                ('windows_recording_notice', lambda card: card.windows_notice.click()),
                ('auto_record_mode', lambda card: card.auto_record_mode.setCurrentIndex(
                    card.auto_record_mode.findData('normal')))):
            page.cards[group].avatars['1002'].click()
            change(page.cards[group])
            APP.processEvents()
            self.assertEqual(list(page.cards), [('1001',), ('1002',)])
            if field == 'monitor_live':
                self.assertIs(page.entries['1001'][field], True)
                self.assertIs(page.entries['1002'][field], False)
                page.edit(field, {'1002': True})
                APP.processEvents()
                continue
            self.assertNotIn(field, page.entries['1001'])
            self.assertIn(field, page.entries['1002'])
            page.edit(field, {'1002': None})
            APP.processEvents()

    def test_streamer_windows_notice_tracks_total_switch_in_both_page_orders(self):
        streamer = PAGE_INDEX['streamer_defaults']
        notifications = PAGE_INDEX['notifications']
        rows = {'1001': {'name': '主播', 'auto_record': True, 'auto_record_mode': 'clip'}}
        for first, second in ((streamer, notifications), (notifications, streamer)):
            dialog = SettingsDialog(dict(config.DEFAULT_SETTINGS, streamer_defaults=rows), {}, preview=True)
            self.addCleanup(dialog.deleteLater)
            dialog.nav.setCurrentRow(first)
            if first == notifications:
                dialog.notification_page.windows_recording_notice.click()
            dialog.nav.setCurrentRow(second)
            page = dialog._loaded_pages[streamer]
            card = page.cards[('1001',)]
            self.assertEqual(card.windows_notice.isEnabled(), first == notifications)
            self.assertEqual(page.windows_notice_hint.text(), '在「通知」开启 Windows 通知。')
            self.assertEqual(page.windows_notice_hint.isHidden(), first == notifications)
            self.assertEqual(card.mode_summary_value.text(), '切片')
            self.assertFalse(card.auto_record_summary.isHidden())
            self.assertTrue(card.windows_notice_summary.isHidden())
            switch = dialog.notification_page.windows_recording_notice
            if first == streamer:
                card.windows_notice.click()
                self.assertNotIn('windows_recording_notice', page.entries['1001'])
                switch.click()
            self.assertTrue(card.windows_notice.isEnabled())
            self.assertTrue(page.windows_notice_hint.isHidden())
            self.assertFalse(card.live_notice.isChecked())
            card.live_notice.click()
            APP.processEvents()
            card.windows_notice.click()
            APP.processEvents()
            self.assertFalse(card.windows_notice_summary.isHidden())
            self.assertTrue(card.windows_notice_summary.isEnabled())
            dialog.notification_page.reset()
            self.assertFalse(card.windows_notice.isEnabled())
            self.assertFalse(page.windows_notice_hint.isHidden())
            self.assertFalse(card.windows_notice_summary.isEnabled())
            self.assertTrue(card.windows_notice.isChecked())
            saved = dialog.settings()['streamer_defaults']['1001']
            self.assertTrue(saved['windows_recording_notice'])
            self.assertIs(saved['windows_live_notice'], True)
            switch.click()
            self.assertTrue(card.windows_notice.isEnabled())
            self.assertTrue(card.windows_notice.isChecked())
            self.assertTrue(card.live_notice.isChecked())
            card.live_notice.click()
            self.assertNotIn('windows_live_notice', dialog.settings()['streamer_defaults']['1001'])

    def test_streamer_auto_cache_minutes(self):
        settings = dict(config.DEFAULT_SETTINGS, streamer_defaults={'1001': dict(name='主播', monitor_live=True)})
        dialog = SettingsDialog(settings, {}, preview=True)
        self.addCleanup(dialog.deleteLater)
        dialog.nav.setCurrentRow(PAGE_INDEX['streamer_defaults'])
        page = dialog.stack.currentWidget()
        card = page.cards[('1001',)]
        self.assertEqual(card.auto_cache.currentData(), 'off')
        card.auto_cache.setCurrentIndex(card.auto_cache.findData('history'))
        card.history_minutes.setValue(4)
        card.auto_cache.setCurrentIndex(card.auto_cache.findData('both'))
        card.instant_minutes.setValue(9)
        self.assertEqual(card.history_minutes.value(), 9)
        self.assertFalse(card.history_minutes.isEnabled())
        saved = dialog.settings()
        reopened = type(page)(saved, {})
        self.addCleanup(reopened.deleteLater)
        card = reopened.cards[('1001',)]
        self.assertEqual(card.history_minutes.value(), 9)
        card.instant_minutes.setValue(0)
        self.assertEqual(card.history_minutes.value(), 0)
        card.auto_cache.setCurrentIndex(card.auto_cache.findData('history'))
        self.assertEqual(card.history_minutes.value(), 4)
        self.assertTrue(card.history_minutes.isEnabled())

    def test_streamer_monitor_pause_preserves_both_notification_and_recording_preferences(self):
        rows = {'1001': {'name': '主播', 'auto_record': True, 'windows_live_notice': True,
                         'windows_recording_notice': True, 'recording': 720}}
        dialog = SettingsDialog(dict(config.DEFAULT_SETTINGS, streamer_defaults=rows,
                                     notice_windows_recording=True), {}, preview=True)
        self.addCleanup(dialog.deleteLater)
        dialog.nav.setCurrentRow(PAGE_INDEX['streamer_defaults'])
        page = dialog.stack.currentWidget()
        card = page.cards[('1001',)]
        self.assertTrue(card.monitor_live.isChecked())
        self.assertTrue(card.live_notice.isEnabled() and card.windows_notice.isEnabled())
        card.monitor_live.click()
        APP.processEvents()
        self.assertEqual(card.auto_record_summary.text(), '自动录制已暂停')
        self.assertFalse(card.auto_record.isEnabled())
        self.assertEqual(card.auto_record.currentData(), 'live')
        for toggle in (card.live_notice, card.windows_notice):
            self.assertFalse(toggle.isEnabled())
            self.assertTrue(toggle.isChecked())
        paused = dialog.settings()['streamer_defaults']['1001']
        self.assertEqual(paused, {**rows['1001'], 'monitor_live': False})
        reopened = type(page)(dict(config.DEFAULT_SETTINGS, streamer_defaults={'1001': paused},
                                   notice_windows_recording=True), {})
        self.addCleanup(reopened.deleteLater)
        card = reopened.cards[('1001',)]
        self.assertFalse(card.monitor_live.isChecked())
        card.monitor_live.click()
        APP.processEvents()
        self.assertTrue(card.live_notice.isEnabled() and card.windows_notice.isEnabled())
        self.assertEqual(card.auto_record_summary.text(), '自动录制')

    def test_merged_card_edits_recording_conditions_for_group_or_selected_room(self):
        ids = ('1001', '1002')
        page = StreamerDefaultsPage(
            {'streamer_defaults_merge_identical': True,
             'streamer_defaults': {room_id: {'monitor_live': True} for room_id in ids}},
            {room_id: {'name': room_id, 'followed': True} for room_id in ids})
        self.addCleanup(page.deleteLater)
        card = page.cards[ids]
        self.assertEqual(card.auto_record.findData('inherit'), -1)
        self.assertTrue(card.schedule_edit.isHidden())
        card.auto_record.setCurrentIndex(card.auto_record.findData('schedule'))
        self.assertFalse(card.schedule_edit.isHidden())
        self.assertEqual(card.schedule_edit.text(), '')
        self.assertEqual(card.schedule_edit.toolTip(), '编辑计划')
        strategy = card.auto_record.parentWidget().layout()
        self.assertEqual(strategy.indexOf(card.schedule_edit), strategy.indexOf(card.auto_record) + 1)
        changes = []
        page.changed.connect(lambda: changes.append(page.values()['streamer_defaults']))

        def edit_group(dialog):
            dialog.add_row(6, 60, 180)
            dialog.keyword_input.setText('BO3，赛事复盘、bo3')
            return QDialog.Accepted

        with patch.object(RecordingScheduleDialog, 'exec', new=edit_group):
            card.schedule_edit.click()
        APP.processEvents()
        self.assertEqual(len(changes), 1)
        for row in changes[0].values():
            self.assertEqual(row['recording_policy'], 'schedule')
            self.assertEqual(row['recording_schedule'], ((6, 60, 180),))
            self.assertEqual(row['recording_title_keywords'], ('bo3', '赛事复盘'))

        card = page.cards[ids]
        card.avatars['1002'].click()

        def edit_selected(dialog):
            dialog._remove(dialog.rows[0])
            for tag, remove in tuple(dialog.keyword_tags.tags.values()):
                tag.customContextMenuRequested.emit(tag.rect().center())
                remove.click()
            dialog.keyword_input.setText('决赛')
            return QDialog.Accepted

        with patch.object(RecordingScheduleDialog, 'exec', new=edit_selected):
            card.schedule_edit.click()
        APP.processEvents()
        profiles = page.values()['streamer_defaults']
        self.assertEqual(profiles['1001'], changes[0]['1001'])
        self.assertNotIn('recording_schedule', profiles['1002'])
        self.assertEqual(profiles['1002']['recording_title_keywords'], ('决赛',))
        self.assertEqual(page.cards[('1002',)].schedule_hint.text(), '按标题匹配')
        selected = page.cards[('1002',)]
        selected.auto_record.setCurrentIndex(selected.auto_record.findData('live'))
        self.assertTrue(selected.schedule_edit.isHidden())

    def test_recording_plan_editor_uses_settings_controls_and_marks_only_overnight_rows(self):
        from ddm.settings_window import SettingsTitleBar
        from ddm.ui import NavigationButton

        dialog = RecordingScheduleDialog(None, ((4, 1200, 1320), (5, 1380, 60)), ('决赛',))
        self.addCleanup(dialog.deleteLater)
        dialog.setAttribute(Qt.WA_ShowWithoutActivating)
        accepted = []
        dialog.accepted.connect(lambda: accepted.append(dialog.schedule()))
        dialog.show()
        APP.processEvents()
        self.assertIsInstance(dialog.titlebar, SettingsTitleBar)
        self.assertTrue(dialog.windowFlags() & Qt.FramelessWindowHint)
        self.assertEqual(dialog.save.objectName(), 'PrimaryButton')
        self.assertEqual(dialog.keyword_input.accessibleName(), '直播间标题关键词')
        same_day, overnight = dialog.rows
        self.assertEqual(same_day[-1].text(), '')
        self.assertEqual(overnight[-1].text(), '次日')
        self.assertEqual(same_day[1].height(), same_day[2].height())
        same_day[3].setTime(same_day[2].time())
        self.assertFalse(dialog.save.isEnabled())
        self.assertTrue(dialog.error.isVisible())
        same_day[0].findChild(NavigationButton).click()
        self.assertTrue(dialog.save.isEnabled())
        self.assertFalse(dialog.error.isVisible())
        dialog.save.click()
        self.assertEqual(accepted, [((5, 1380, 60),)])

    @unittest.skipUnless(sys.platform == 'win32', 'Windows OCR entry')
    def test_calendar_import_reviews_and_saves_selected_rows(self):
        from ddm.recording_calendar import CalendarEntry

        editor = RecordingScheduleDialog(None, ((0, 600, 720),), ('123',))
        self.addCleanup(editor.deleteLater)
        editor.setAttribute(Qt.WA_ShowWithoutActivating)
        editor.show()
        tags = editor.keyword_tags
        self.assertEqual(editor.import_calendar.text(), '周表识别')
        self.assertTrue(editor.calendar.isHidden())
        editor.import_calendar.click()
        APP.processEvents()
        self.assertEqual(editor.import_calendar.text(), '收起周表识别')
        self.assertEqual(tags.tag_area.height(), tags.tags['123'][0].height())
        for word in ('recording title A ' * 3, 'recording title B ' * 3, 'recording title C ' * 3):
            tags.input.setText(word)
            QTest.keyClick(tags.input, Qt.Key_Return)
        for expanded in (True, False, True):
            editor.import_calendar.setChecked(expanded)
            APP.processEvents()
            last_tag_bottom = max(tag.geometry().bottom() + 1 for tag, _ in tags.tags.values())
            self.assertGreater(last_tag_bottom, tags.tags['123'][0].height())
            self.assertEqual(tags.tag_area.height(), last_tag_bottom)
        calendar = editor.calendar
        self.assertTrue(calendar.isVisible())
        self.assertIs(calendar.window(), editor)
        self.assertTrue(calendar.drop_area.isVisible())
        self.assertGreater(editor.height(), editor.compact_height)
        image = QImage(100, 140, QImage.Format_RGB32)
        image.fill(Qt.white)
        with patch.object(calendar.process, 'start'):
            calendar.load_image(image)
        APP.processEvents()
        self.assertTrue(calendar.drop_area.isHidden())
        self.assertTrue(calendar.preview.isVisible())
        self.assertTrue(calendar.remove_image.isVisible())
        self.assertEqual(calendar.remove_image.geometry().topRight(), calendar.preview.geometry().topRight())
        calendar.today = date(2026, 11, 28)
        calendar._add_row(CalendarEntry(date(2026, 11, 25), 900, None, '15:00'))
        calendar._add_row(CalendarEntry(date(2026, 12, 1), 1200, None, '20:00'))
        calendar.review.show()
        past, chosen = calendar.rows
        self.assertFalse(calendar.confirm.isEnabled())
        past[0].setChecked(True)
        self.assertFalse(calendar.confirm.isEnabled())
        calendar.frequency.setCurrentIndex(1)
        self.assertEqual(calendar.schedule(), ((2, 900, None),))
        past[0].setChecked(False)
        calendar.frequency.setCurrentIndex(0)
        chosen[0].setChecked(True)
        self.assertTrue(calendar.confirm.isEnabled())
        calendar.confirm.click()
        self.assertEqual(editor.schedule(), ((0, 600, 720), ('2026-12-01', 1200, None)))
        calendar.rows[0][0].setChecked(True)
        calendar.remove_image.click()
        self.assertTrue(calendar.drop_area.isVisible())
        self.assertFalse(calendar.preview.isVisible())
        self.assertFalse(calendar.rows)
        editor.save.click()
        self.assertEqual(editor.result(), QDialog.Accepted)
        self.assertEqual(editor.schedule(), ((0, 600, 720), ('2026-12-01', 1200, None)))
        reopened = RecordingScheduleDialog(None, editor.schedule())
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.schedule(), editor.schedule())
        self.assertEqual(reopened.rows[1][3].text(), '至下播')

    @unittest.skipUnless(sys.platform == 'win32', 'Windows OCR entry')
    def test_calendar_accepts_image_drops_from_file_and_browser(self):
        editor = RecordingScheduleDialog(None, ())
        self.addCleanup(editor.deleteLater)
        editor.setAttribute(Qt.WA_ShowWithoutActivating)
        editor.show()
        APP.processEvents()

        def drop(widget, mime):
            pos = widget.rect().center()
            enter = QDragEnterEvent(pos, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            APP.sendEvent(widget, enter)
            self.assertTrue(enter.isAccepted())
            event = QDropEvent(QPointF(pos), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            APP.sendEvent(widget, event)
            self.assertTrue(event.isAccepted())

        with tempfile.TemporaryDirectory() as workspace, patch.object(editor.calendar.loader, 'load') as load:
            file = QUrl.fromLocalFile(str(Path(workspace) / '周表.png'))
            image = QImage(10, 10, QImage.Format_RGB32)
            image.fill(Qt.white)
            self.assertTrue(image.save(file.toLocalFile()))
            local = QMimeData()
            local.setUrls([file])
            drop(editor, local)
            self.assertTrue(editor.calendar.isVisible())
            load.assert_called_with(file)

            web = QMimeData()
            web.setUrls([QUrl('https://example.com/dynamic/1')])
            web.setHtml('<a href="/dynamic/1"><img src="//cdn.example.com/calendar.webp"></a>')
            drop(editor.calendar.drop_area, web)
            load.assert_called_with(QUrl('https://cdn.example.com/calendar.webp'))
            bitmap = QMimeData()
            bitmap.setImageData(image)
            drop(editor.calendar.drop_area, bitmap)
            self.assertEqual(load.call_args.args[0].size(), image.size())

            thumbnail = 'https://i1.hdslb.com/bfs/new_dyn/calendar.png@264w_264h_1e_1c.avif'
            web.setHtml(f'<img src="{thumbnail}">')
            web.setImageData(image)
            drop(editor.calendar.drop_area, web)
            load.assert_called_with(QUrl(thumbnail))

            enlarged = QMimeData()
            enlarged.setHtml('<img src="//i1.hdslb.com/bfs/new_dyn/calendar.png@1052w_!web-dynamic.avif">')
            drop(editor.calendar.drop_area, enlarged)
            load.assert_called_with(QUrl('https://i1.hdslb.com/bfs/new_dyn/calendar.png@1052w_!web-dynamic.avif'))

        loader = editor.calendar.loader
        with patch.object(loader, '_get') as get:
            loader.load(QUrl(thumbnail))
            get.assert_called_once_with(QUrl('https://i1.hdslb.com/bfs/new_dyn/calendar.png@2560w.webp'),
                                        QUrl('https://i1.hdslb.com/bfs/new_dyn/calendar.png'))
            get.reset_mock()
            direct = QUrl('https://example.com/calendar@256w.webp')
            loader.load(direct)
            get.assert_called_once_with(direct)

    def test_recording_keywords_add_with_enter_and_save_pending_text(self):
        editor = RecordingScheduleDialog(None, (), ('existing',))
        self.addCleanup(editor.deleteLater)
        editor.setAttribute(Qt.WA_ShowWithoutActivating)
        editor.show()
        editor.keyword_input.setText('BO3')
        QTest.keyClick(editor.keyword_input, Qt.Key_Return)
        self.assertTrue(editor.isVisible())
        self.assertEqual(editor.keyword_input.text(), '')
        tag, remove = editor.keyword_tags.tags['bo3']
        self.assertTrue(remove.isHidden())
        pos = tag.rect().center()
        APP.sendEvent(tag, QContextMenuEvent(QContextMenuEvent.Mouse, pos, tag.mapToGlobal(pos)))
        self.assertTrue(remove.isVisible())
        remove.click()
        self.assertEqual(editor.title_keywords(), ('existing',))
        editor.keyword_input.setText('决赛复盘')
        editor.save.click()
        self.assertEqual(editor.result(), QDialog.Accepted)
        self.assertEqual(editor.title_keywords(), ('existing', '决赛复盘'))
        self.assertIn('决赛复盘', editor.keyword_tags.tags)

    def test_streamer_monitor_card_groups_and_fits_wide_and_narrow_windows(self):
        settings = {'notice_windows_recording': True, 'streamer_defaults': {
            '1001': {'name': '布局示例', 'monitor_live': True, 'auto_record': True}}}
        page = StreamerDefaultsPage(settings, {'1001': {
            'name': '布局示例', 'followed': True, 'clip_recording_available': True}})
        self.addCleanup(page.deleteLater)
        page.setAttribute(Qt.WA_ShowWithoutActivating)
        page.show()
        card = page.cards[('1001',)]
        header = page.scroll.widget().layout().itemAt(0).layout()
        self.assertEqual([header.itemAt(i).widget().text() for i in range(header.count())], ['关注与监控'])
        self.assertEqual(page.merge.toolTip(), '未选头像时编辑整组，选中后单独编辑。')
        self.assertEqual(card.monitor_live.toolTip(), '关闭后暂停 Windows 开播通知、自动缓存及后续自动录制，保留设置。')
        self.assertEqual(card.windows_notice.toolTip(), '自动开录、确认下播或计划结束时通知。')
        self.assertEqual(card.windows_notice.accessibleDescription(), card.windows_notice.toolTip())
        card.toggle.click()
        left, right = card.details.section('playback'), card.details.section('capture')
        strategy = card.auto_record.parentWidget()
        capture_fields = (strategy, card.recording, card.auto_record_mode, card.windows_notice,
                          card.auto_cache, card.instant_minutes.parentWidget(), card.history_minutes.parentWidget())
        for size, columns in (((1040, 700), 2), ((480, 760), 1)):
            page.resize(*size)
            # Resizing the outer scroll area and switching the column layout
            # can post separate layout requests.
            for _ in range(50):
                QCoreApplication.sendPostedEvents(None, QEvent.LayoutRequest)
                if card.details.columns == columns and all(
                        control.isVisible() and right.rect().contains(control.geometry())
                        for control in capture_fields):
                    break
                QTest.qWait(20)
            self.assertEqual(card.details.columns, columns)
            self.assertIs(card.monitor_live.parentWidget(), left)
            self.assertIs(card.live_notice.parentWidget(), left)
            live_label = left.layout().labelForField(card.live_notice)
            recording_label = right.layout().labelForField(card.windows_notice)
            if columns == 2:
                self.assertEqual(live_label.mapTo(card.details, live_label.rect().center()).y(),
                                 recording_label.mapTo(card.details, recording_label.rect().center()).y())
            self.assertEqual(live_label.text(), '开播时发送 Windows 通知')
            self.assertEqual(recording_label.text(), '录制时发送 Windows 通知')
            self.assertLess(strategy.y(), card.windows_notice.y())
            self.assertLess(card.windows_notice.y(), card.recording.y())
            for control in capture_fields:
                self.assertIs(control.parentWidget(), right)
                self.assertTrue(right.rect().contains(control.geometry()),
                                (size, control.accessibleName(), right.rect(), control.geometry()))
                label = right.layout().labelForField(control)
                self.assertTrue(right.rect().contains(label.geometry()))
                self.assertFalse(label.geometry().intersects(control.geometry()))

    def test_streamer_quality_stays_editable_without_common_platform_tiers(self):
        rooms = {'1001': '主播甲', '1002': '主播乙'}
        rows = {key: {'name': name} for key, name in rooms.items()}
        dialog = SettingsDialog(dict(config.DEFAULT_SETTINGS, streamer_defaults=rows,
                                     streamer_defaults_merge_identical=True), {}, preview=True, streamer_rooms=rooms)
        self.addCleanup(dialog.deleteLater)
        requests = {}
        dialog.streamerQualityRequested.connect(lambda key, token: requests.update({key: token}))
        dialog.nav.setCurrentRow(PAGE_INDEX['streamer_defaults'])
        page = dialog.stack.currentWidget()
        card = page.cards[('1001', '1002')]
        card.toggle.click()
        self.assertTrue(card.playback.isEnabled() and card.recording.isEnabled())
        self.assertIn('正在读取', card.status.text())
        dialog.receive_streamer_quality('1001', requests['1001'], [{'qn': 400, 'label': '蓝光'}], '')
        dialog.receive_streamer_quality('1002', requests['1002'], [], '')
        self.assertEqual(card.status.text(), '无共有档位。点头像查看。')
        self.assertEqual(card.remove_button.toolTip(), '移除整组主播设置')
        for control in (card.playback, card.recording):
            self.assertEqual([control.itemText(index) for index in range(control.count())], ['继承', '最高可用'])
            control.setCurrentIndex(control.findText('最高可用'))
        APP.processEvents()
        self.assertEqual({(row['playback'], row['recording']) for row in page.entries.values()}, {(0, 0)})
        stale = requests['1002']
        card.toggle.click()
        card.toggle.click()
        self.assertNotEqual(requests['1002'], stale)
        self.assertEqual(card.recording.currentText(), '最高可用')
        dialog.receive_streamer_quality('1002', requests['1002'], [
            {'qn': 250, 'label': '超清'}, {'qn': 400, 'label': '1080p 常规画质'}], '')
        self.assertEqual(card.playback.itemData(card.playback.findText('1080P')), {
            '1001': {'qn': 400, 'label': '蓝光'}, '1002': {'qn': 400, 'label': '1080p 常规画质'}})
        card.avatars['1001'].click()
        self.assertEqual(card.playback.currentText(), '最高可用')
        self.assertIn('1080P', [card.playback.itemText(index) for index in range(card.playback.count())])
        card.playback.setCurrentIndex(card.playback.findText('继承'))
        APP.processEvents()
        self.assertNotIn('playback', page.entries['1001'])
        self.assertEqual(page.entries['1002']['playback'], 0)

    def test_collapsed_group_removal_and_undo_respect_avatar_selection(self):
        rows = {'1001': {'name': '甲', 'volume': 20}, 'huya:1002': {'name': '乙', 'volume': 20},
                '1003': {'name': '丙', 'volume': 30}}
        dialog = SettingsDialog(dict(config.DEFAULT_SETTINGS, streamer_defaults=rows,
                                     streamer_defaults_merge_identical=True), {}, preview=True,
                                streamer_rooms={key: row['name'] for key, row in rows.items()})
        self.addCleanup(dialog.deleteLater)
        dialog.nav.setCurrentRow(PAGE_INDEX['streamer_defaults'])
        page = dialog.stack.currentWidget()
        group = ('1001', 'huya:1002')
        card = page.cards[group]
        self.assertTrue(card.details.isHidden())
        self.assertIsNone(card.room_id)
        self.assertTrue(card.remove_button.isEnabled())
        card.remove_button.click()
        self.assertEqual(list(page.entries), ['1003'])
        self.assertEqual(page.undo_notice.undo_button.text(), '全部撤回')
        self.assertEqual(page.undo_notice.timer.interval(), 10000)
        page.undo_notice.undo_button.click()
        self.assertEqual(list(page.entries), list(rows))
        self.assertEqual(page.entries, rows)
        self.assertTrue(page.undo_notice.undo_button.isHidden())

        card = page.cards[group]
        card.avatars['huya:1002'].click()
        card.toggle.click()
        self.assertTrue(card.details.isHidden())
        card.remove_button.click()
        self.assertEqual(list(page.entries), ['1001', '1003'])
        self.assertFalse(page.undo_notice.pile.isHidden())
        self.assertEqual(page.undo_notice.undo_button.text(), '撤回')
        page.add('huya:1002')
        page.cards[('huya:1002',)].volume.setValue(88)
        page.undo_notice.undo_button.click()
        self.assertEqual(page.entries['huya:1002']['volume'], 88)
        self.assertEqual(page.entries['1001']['volume'], 20)

        page.cards[('1003',)].remove_button.click()
        page.undo_notice._expire()
        page.undo_removal()
        self.assertNotIn('1003', page.entries)

    def test_separate_removals_share_notice_with_selective_and_remaining_undo(self):
        rows = {str(number): {'name': f'主播 {number}', 'volume': number - 1000}
                for number in range(1001, 1007)}
        dialog = SettingsDialog(dict(config.DEFAULT_SETTINGS, streamer_defaults=rows), {}, preview=True,
                                streamer_rooms={key: row['name'] for key, row in rows.items()})
        self.addCleanup(dialog.deleteLater)
        dialog.resize(920, 660)
        dialog.nav.setCurrentRow(PAGE_INDEX['streamer_defaults'])
        dialog.show()
        APP.processEvents()
        page = dialog.stack.currentWidget()
        notice = page.undo_notice
        for room_id in ('1004', '1002', '1006', '1001'):
            page.cards[(room_id,)].remove_button.click()
        self.assertEqual(list(notice.rooms), ['1004', '1002', '1006', '1001'])
        self.assertEqual(notice.undo_button.text(), '全部撤回')
        self.assertFalse(notice.expand_button.isHidden())
        self.assertTrue(notice.details.isHidden())
        bottom = notice.geometry().bottom()
        scroll_size = page.scroll.size()
        notice.expand_button.click()
        APP.processEvents()
        self.assertFalse(notice.details.isHidden())
        self.assertEqual(notice.geometry().bottom(), bottom)
        self.assertEqual(page.scroll.size(), scroll_size)
        self.assertEqual(list(notice.detail_rows), list(notice.rooms))
        notice.detail_rows['1002'].findChild(QPushButton).click()
        self.assertEqual(list(page.entries), ['1002', '1003', '1005'])
        self.assertEqual(list(notice.detail_rows), ['1004', '1006', '1001'])
        self.assertFalse(notice.details.isHidden())
        page.add('1004')
        page.cards[('1004',)].volume.setValue(88)
        self.assertEqual(list(notice.detail_rows), ['1006', '1001'])
        notice.undo_button.click()
        self.assertEqual(list(page.entries), ['1001', '1002', '1003', '1005', '1006', '1004'])
        self.assertEqual(page.entries['1004']['volume'], 88)
        self.assertEqual(page.entries['1006'], rows['1006'])
        self.assertFalse(page.removed_profiles)
        self.assertTrue(notice.expand_button.isHidden())
        self.assertTrue(notice.details.isHidden())

    @patch('ddm.settings_window.apply_blur', return_value=False)
    def test_streamer_removal_notice_matches_settings_card_material(self, native_blur):
        self.dialog.nav.setCurrentRow(PAGE_INDEX['streamer_defaults'])
        page = self.dialog.stack.currentWidget()
        # Compare the material over an empty backdrop before adding the blur marker.
        self.dialog.general_page.following.hide()
        notice = page.undo_notice
        notice.present({'1001': {'name': '主播甲'}, '1002': {'name': '主播乙'}})
        reference = SettingsSurface(page)

        def surface_pixels(widget, backdrop):
            image = QImage(widget.size(), QImage.Format_ARGB32_Premultiplied)
            image.fill(backdrop)
            with QPainter(image) as painter:
                widget.render(painter, QPoint(), QRegion(), QWidget.RenderFlag(0))
            return image

        for expanded in (False, True):
            if expanded:
                notice.expand_button.click()
                self.assertTrue(notice.details.isVisible())
            for enabled, native, no_shadows in ((False, False, False), (True, False, False),
                                                (True, True, False), (True, True, True)):
                with self.subTest(expanded=expanded, enabled=enabled, native=native, no_shadows=no_shadows):
                    native_blur.return_value = native
                    self.dialog.set_material({'settings_glass_enabled': enabled, 'settings_no_shadows': no_shadows})
                    self.dialog._sync_frame()
                    APP.processEvents()
                    reference.resize(notice.size())
                    backdrop = glass_tint(notice, window_background_tint(notice)) if native else Qt.transparent
                    actual = surface_pixels(notice, backdrop)
                    expected = surface_pixels(reference, backdrop)
                    if native:
                        for sample in (actual.rect().center(), QPoint(10, 10), QPoint(1, 1)):
                            for channel, target in zip(actual.pixelColor(sample).getRgb(),
                                                       expected.pixelColor(sample).getRgb()):
                                self.assertAlmostEqual(channel, target, delta=2)
                    else:
                        self.assertEqual(actual, expected)

        class Marker(QWidget):
            def paintEvent(self, _event):
                with QPainter(self) as painter:
                    for x in range(0, self.width(), 8):
                        painter.fillRect(x, 0, 4, self.height(), QColor('#ff0000'))

        # Text-sized edges should disappear while the broad tint remains visible.
        marker = Marker(page.scroll.viewport())
        marker.resize(128, 48)
        marker.move(page.scroll.viewport().mapFrom(page, notice.mapTo(page, QPoint(200, -12))))
        inside = notice.mapTo(self.dialog, QPoint(249, 8))
        outside = notice.mapTo(self.dialog, QPoint(249, -6))
        before = self.dialog.grab().toImage()
        marker.show()
        after = self.dialog.grab().toImage()
        gap = QPoint(4, 0)
        self.assertGreater(after.pixelColor(outside).red() - after.pixelColor(outside + gap).red(), 100)
        self.assertGreater(after.pixelColor(inside).red() - before.pixelColor(inside).red(), 8)
        self.assertLessEqual(abs(after.pixelColor(inside).red() - after.pixelColor(inside + gap).red()), 6)

    def test_header_button_collapses_and_expands_without_changing_edits_or_page(self):
        button = self.navigation.rail_button
        self.assertTrue(button.isVisible())
        self.assertEqual(button.accessibleName(), '收起设置分类')
        self.dialog.nav.setCurrentRow(PAGE_INDEX['recording'])
        page = self.dialog.recording_page
        page.directory.setText('offline-recording-draft')
        before = page.values()
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertTrue(self.navigation.collapsed)
        self.assertTrue(button.isVisible())
        self.assertEqual(button.kind, 'expand')
        self.assertEqual(button.accessibleName(), '展开设置分类')
        self.assertEqual(self.dialog.nav.currentRow(), PAGE_INDEX['recording'])
        self.assertEqual(page.values(), before)
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertFalse(self.navigation.collapsed)
        self.assertEqual(button.kind, 'collapse')
        self.assertTrue(self.navigation.search.isVisible())
        self.assertEqual(self.navigation.width(), SettingsNavigation.EXPANDED_WIDTH)
        self.assertIs(self.dialog.recording_page, page)
        self.assertEqual(page.values(), before)

    def test_pointer_dwell_and_return_never_change_the_manual_state(self):
        QApplication.sendEvent(self.dialog.content, QEvent(QEvent.Enter))
        QTest.qWait(2250)
        self.assertFalse(self.navigation.collapsed)
        QTest.mouseClick(self.navigation.rail_button, Qt.LeftButton)
        self.position = self.navigation.mapToGlobal(QPoint(20, 140))
        QApplication.sendEvent(self.navigation, QEvent(QEvent.Enter))
        QTest.qWait(250)
        self.assertTrue(self.navigation.collapsed)
        self.assertEqual(self.navigation.width(), SettingsNavigation.COMPACT_WIDTH)

    def test_keyboard_button_and_category_navigation_keep_manual_state(self):
        button = self.navigation.rail_button
        self.assertFalse(button.autoDefault())
        button.setFocus()
        QTest.keyClick(button, Qt.Key_Space)
        self.assertTrue(self.navigation.collapsed)
        QTest.keyClick(self.dialog.nav, Qt.Key_Down)
        self.assertTrue(self.navigation.collapsed)
        QTest.keyClick(button, Qt.Key_Space)
        self.assertFalse(self.navigation.collapsed)

    def test_interrupted_transition_and_reduced_motion(self):
        button = self.navigation.rail_button
        with patch('ddm.settings_navigation.motion.enabled', return_value=True):
            QTest.mouseClick(button, Qt.LeftButton)
            self.navigation.animation.setCurrentTime(70)
            width = self.navigation.width()
            QTest.mouseClick(button, Qt.LeftButton)
            self.assertEqual(self.navigation.animation.startValue(), width)
            self.navigation.animation.setCurrentTime(200)
            self.assertEqual(self.navigation.width(), SettingsNavigation.EXPANDED_WIDTH)
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertEqual(self.navigation.animation.state(), QAbstractAnimation.Stopped)
        self.assertEqual(self.navigation.width(), SettingsNavigation.COMPACT_WIDTH)

    def test_hide_stops_transition_and_reopen_keeps_the_manual_choice(self):
        with patch('ddm.settings_navigation.motion.enabled', return_value=True):
            self.navigation.rail_button.click()
            self.navigation.animation.setCurrentTime(70)
            self.dialog.hide()
        self.assertEqual(self.navigation.animation.state(), QAbstractAnimation.Stopped)
        self.assertEqual(self.navigation.width(), SettingsNavigation.COMPACT_WIDTH)
        self.dialog.show()
        APP.processEvents()
        self.assertTrue(self.navigation.collapsed)
        self.assertTrue(self.navigation.rail_button.isVisible())

    def test_dialog_has_no_pointer_controller_and_releases_its_animation(self):
        self.assertFalse(hasattr(self.dialog, 'pointer_navigation'))
        probe = SettingsDialog(dict(config.DEFAULT_SETTINGS), {}, preview=True)
        probe.setAttribute(Qt.WA_ShowWithoutActivating)
        probe.show()
        APP.processEvents()
        animation = probe.navigation.animation
        probe.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(isValid(animation))

    def test_solid_navigation_keeps_legacy_glass_artwork_behind_the_opaque_base(self):
        from ddm import skin_parts
        package, personal = deepcopy(skin_parts._package), deepcopy(skin_parts._personal)
        try:
            with tempfile.TemporaryDirectory() as directory:
                image = QImage(24, 24, QImage.Format_ARGB32)
                image.fill(QColor('#ff8800'))
                path = Path(directory)/'background.png'
                image.save(str(path))
                skin_parts.configure({}, {'settings': {'image': path.as_posix()},
                                          'settings.navigation': {'background': '#00000000'}})
                self.dialog.set_material({'settings_glass_enabled': True, 'settings_glass_opacity': 0})
                APP.processEvents()
                capture = self.dialog.grab().toImage()
                point = self.dialog.nav.mapTo(self.dialog, QPoint(5, 5))
                colour = capture.pixelColor(point)
                self.assertEqual(colour.name(), '#eeedf4' if theme.is_light() else '#33373b')
                self.assertEqual(colour.alpha(), 255)
                self.assertNotEqual(colour, theme.qcolor(theme.SIDEBAR))
        finally:
            skin_parts.configure(package, personal)


if __name__ == '__main__':
    APP.setStyleSheet(theme.qss())
    unittest.main()
