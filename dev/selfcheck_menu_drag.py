"""Offline Qt menu drag feedback, cancellation and commit boundaries."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from ddm import motion, theme
from ddm.tile_menu import MenuOrderList, TileMenuEditor

APP = QApplication.instance() or QApplication([])


class MenuDragTests(unittest.TestCase):
    def test_upgrade_tracks_disabled_plugins_before_loading_actions(self):
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from ddm.plugins import PluginManager

        with TemporaryDirectory() as directory:
            host = SimpleNamespace(state={'version': 1})
            for key in ('old', 'new'):
                folder = Path(directory) / key
                folder.mkdir()
                (folder / 'plugin.py').write_text('raise AssertionError', encoding='utf-8')
                manager = PluginManager(window=host, plugins_dir=directory, enabled=[])
                manager.load()
                self.assertEqual(manager.menu_baseline, {'old'})
                host.state['tile_menu_legacy_plugins'] = sorted(manager.menu_baseline)
                self.assertFalse(manager.plugins)

    def test_switches_keep_hidden_and_absent_plugin_slots(self):
        from ddm.tile_menu import PlaybackMenuEditor

        offline = {'id': 'plugin:offline', 'enabled': False,
                   'actions': [{'id': 'saved', 'enabled': True}]}
        plugins = {'plugin:p': {'name': '测试', 'actions': {'a': '甲', 'b': '乙'}},
                   'plugin:q': {'name': '暂不可用', 'actions': {}, 'default_off': True}}
        editor = PlaybackMenuEditor([offline], plugins)
        self.addCleanup(editor.deleteLater)
        changes = []
        editor.changed.connect(lambda: changes.append(editor.values()))
        groups = editor.categories.groups
        groups['plugin:p'].header.click()
        self.assertFalse(changes)
        groups['plugin:p'].checks['a'].click()
        groups['plugin:p'].checks['b'].click()
        self.assertFalse(groups['plugin:p'].header.isChecked())
        self.assertTrue(groups['plugin:p'].isHidden())
        editor.categories.disclosure.click()
        groups['plugin:p'].header.click()
        groups['plugin:p'].checks['b'].click()
        self.assertEqual(len(changes), 3)
        self.assertEqual(changes[-1][0], offline)
        self.assertIn('plugin:p/b', dict(editor.preview.rows()))
        self.assertNotIn('plugin:p/a', dict(editor.preview.rows()))
        restored = PlaybackMenuEditor(changes[-1], plugins)
        self.addCleanup(restored.deleteLater)
        self.assertEqual(restored.values(), changes[-1])
        self.assertTrue(restored.categories.groups['plugin:q'].isHidden())
        restored.categories.groups['plugin:p'].checks['a'].click()
        self.assertIn('plugin:p/a', dict(restored.preview.rows()))

    def test_new_plugin_is_off_until_explicitly_enabled(self):
        from types import SimpleNamespace
        from PySide6.QtWidgets import QMenu
        from ddm.tile_menu import PlaybackMenuEditor, arrange_menu, menu_choices
        from ddm.tile_menu_sources import default_off, menu_baseline, menu_plugins
        from ddm.plugin_types import Plugin

        class Provider(Plugin):
            name = '同名'
            def tile_actions(self, tile):
                return []

        installed = {'old', 'disabled'}
        # First upgrade captures the complete installation, not only loaded providers.
        self.assertEqual(menu_baseline({}, installed), set())
        state = {'tile_menu_legacy_plugins': sorted(menu_baseline({'version': 1}, installed))}
        baseline = menu_baseline(state, installed | {'new'})
        manager = SimpleNamespace(menu_baseline=baseline, plugins=[], _tiles=[])
        for name in ('old', 'new', 'disabled'):
            plug = Provider()
            plug.context = SimpleNamespace(name=name)
            manager.plugins.append(plug)
        plugins = menu_plugins(manager)
        self.assertFalse(default_off(manager, 'plugin:disabled'))
        self.assertTrue(plugins['plugin:new']['default_off'])
        for info in plugins.values():
            info['actions'] = {'a': '查看', 'b': '执行'}
        editor = PlaybackMenuEditor(None, plugins)
        self.addCleanup(editor.deleteLater)
        groups = editor.categories.groups
        self.assertTrue(groups['plugin:new'].isHidden())
        self.assertIn('plugin:old/a', dict(editor.preview.rows()))
        self.assertNotEqual(groups['plugin:new'].header.text(), groups['plugin:old'].header.text())
        saved = editor.values()
        editor.categories.disclosure.click()
        self.assertEqual(editor.values(), saved)
        self.assertFalse(groups['plugin:new'].isHidden())
        groups['plugin:new'].header.click()
        groups['plugin:new'].checks['a'].click()
        moved = editor.values()
        row = next(r for r in moved if r['id'] == 'plugin:new')
        self.assertTrue(row['enabled'])
        self.assertFalse(row['actions'][1]['enabled'])
        editor.set_choices(moved)
        self.assertEqual(editor.values(), moved)
        self.assertIn('plugin:new/a', dict(editor.preview.rows()))
        self.assertNotIn('plugin:new/b', dict(editor.preview.rows()))
        for settings, expected in ((None, []), (moved, ['a'])):
            menu = QMenu()
            self.addCleanup(menu.deleteLater)
            for key in ('a', 'b'):
                action = menu.addAction(key)
                action.setData('plugin:new')
                action.setProperty('pluginActionId', key)
                action.setProperty('defaultOff', True)
            arrange_menu(menu, settings)
            self.assertEqual([a.text() for a in menu.actions() if not a.isSeparator()], expected)
        legacy = menu_choices([{'id': 'plugins', 'enabled': False}], plugins, default_off={'plugin:new'})
        self.assertFalse(next(r for r in legacy if r['id'] == 'plugin:old')['enabled'])
        self.assertFalse(next(r for r in legacy if r['id'] == 'plugin:new')['enabled'])

    def test_legacy_flags_preserve_enabled_order_submenus_and_callbacks(self):
        from PySide6.QtWidgets import QMenu
        from ddm.tile_menu import PlaybackMenuEditor, arrange_menu
        settings = [{'id': 'quality', 'enabled': True, 'more': True},
                    {'id': 'plugin:p', 'enabled': True, 'more': True,
                     'actions': [{'id': 'b', 'enabled': False}, {'id': 'a', 'enabled': True, 'more': True}]}]
        plugins = {'plugin:p': {'name': '示例', 'actions': {'a': '甲', 'b': '乙'}}}
        editor = PlaybackMenuEditor(settings, plugins)
        self.addCleanup(editor.deleteLater)
        self.assertEqual(list(dict(editor.preview.rows()))[:2], ['quality', 'plugin:p/a'])
        self.assertNotIn('more', editor.values()[0])
        self.assertFalse(editor.categories.groups['plugin:p'].checks['b'].isChecked())
        menu = QMenu()
        self.addCleanup(menu.deleteLater)
        quality = menu.addMenu('画质')
        quality.menuAction().setData('quality')
        quality.addAction('原画')
        called = []
        for key in ('a', 'b'):
            action = menu.addAction(key)
            action.setData('plugin:p')
            action.setProperty('pluginActionId', key)
            action.triggered.connect(lambda checked=False, k=key: called.append(k))
        arrange_menu(menu, settings)
        self.assertEqual([a.text() for a in menu.actions() if not a.isSeparator()], ['画质', 'a'])
        self.assertIs(menu.actions()[0].menu(), quality)
        menu.actions()[-1].trigger()
        self.assertEqual(called, ['a'])

    def test_split_plugin_reorders_only_visible_actions(self):
        from ddm.tile_menu import PlaybackMenuEditor
        plugin = 'plugin:test'
        editor = PlaybackMenuEditor(None, {plugin: {'name': '示例', 'actions': dict(a='甲', b='乙', c='丙')}})
        self.addCleanup(editor.deleteLater)
        editor.resize(800, 900)
        editor.show()
        APP.processEvents()
        group = editor.categories.groups[plugin]
        group.header.click()
        group.checks['b'].click()
        self.drag_preview(editor, 'plugin:test/c', 'plugin:test/a')
        actions = next(row['actions'] for row in editor.values() if row['id'] == plugin)
        self.assertEqual([a['id'] for a in actions], ['c', 'b', 'a'])
        group.checks['b'].click()
        self.assertEqual([k for k, _ in editor.preview.rows() if k.startswith(plugin)],
                         ['plugin:test/c', 'plugin:test/b', 'plugin:test/a'])
        self.drag_preview(editor, 'plugin:test/c', 'plugin:test/a', bottom=True)
        self.assertEqual([k for k, _ in editor.preview.rows() if k.startswith(plugin)],
                         ['plugin:test/b', 'plugin:test/a', 'plugin:test/c'])

    def drag_preview(self, editor, source, target, *, bottom=False):
        view = editor.preview
        rows = dict(view.rows())
        start = rows[source].center().toPoint()
        end = QPoint(start.x(), int(rows[target].bottom()-2 if bottom else rows[target].top()+2))
        before = editor.values()
        QTest.mousePress(view, Qt.LeftButton, pos=start)
        QTest.mouseMove(view, end)
        self.assertTrue(view._dragging)
        self.assertEqual(editor.values(), before)
        QTest.mouseRelease(view, Qt.LeftButton, pos=end)

    def test_plugin_drag_moves_whole_group_and_preserves_disabled_slots(self):
        from ddm.tile_menu import PlaybackMenuEditor
        plugin = 'plugin:test'
        editor = PlaybackMenuEditor([{'id': 'volume'}, {'id': 'mute', 'enabled': False}, {'id': plugin}],
                                    {plugin: {'name': '示例', 'actions': dict(a='甲', b='乙')}})
        self.addCleanup(editor.deleteLater)
        editor.resize(820, 920)
        editor.show()
        APP.processEvents()
        self.drag_preview(editor, 'plugin:test/b', 'volume')
        self.assertEqual([r['id'] for r in editor.values()][:3], [plugin, 'mute', 'volume'])
        self.assertEqual(list(dict(editor.preview.rows()))[:3], ['plugin:test/a', 'plugin:test/b', 'volume'])
        self.drag_preview(editor, 'volume', 'plugin:test/a')
        self.assertEqual(list(dict(editor.preview.rows()))[:3], ['volume', 'plugin:test/a', 'plugin:test/b'])

    def test_long_preview_scrolls_at_viewport_edge_and_stops_on_cancel(self):
        from ddm.settings_general import TraySettingsPage
        page = TraySettingsPage({})
        self.addCleanup(page.close)
        page.resize(960, 410)
        page.show()
        QTest.qWait(40)
        preview = page.tile_menu.preview
        bar = page.scroll.verticalScrollBar()
        viewport = page.scroll.viewport()
        before = page.values()
        changed = []
        page.tile_menu.changed.connect(lambda: changed.append(True))
        start = preview.rows()[0][1].center().toPoint()
        end = preview.mapFromGlobal(viewport.mapToGlobal(QPoint(0, viewport.height() - 6)))
        end.setX(start.x())
        QTest.mousePress(preview, Qt.LeftButton, pos=start)
        QTest.mouseMove(preview, end)
        QTest.qWait(120)
        self.assertGreater(bar.value(), 0)
        QTest.keyClick(preview, Qt.Key_Escape)
        stopped = bar.value()
        QTest.mouseRelease(preview, Qt.LeftButton, pos=end)
        QTest.qWait(60)
        self.assertEqual(bar.value(), stopped)
        self.assertEqual(page.values(), before)
        self.assertEqual(changed, [])

    def test_preview_buttons_use_visible_slots_and_reset_only_playback(self):
        from ddm.settings_general import TraySettingsPage
        offline = {'id': 'plugin:absent', 'enabled': False}
        saved = [{'id': 'quality'}, {'id': 'mute', 'enabled': False}, {'id': 'plugin:p'}, offline]
        page = TraySettingsPage({'tile_context_menu': saved}, menu_plugins={
            'plugin:p': {'name': '示例', 'actions': {'a': '甲', 'b': '乙'}},
            'plugin:new': {'name': '新增', 'actions': {'c': '丙'}, 'default_off': True}})
        self.addCleanup(page.deleteLater)
        menu = page.tile_menu
        original = page.values()
        events = []
        menu.changed.connect(lambda: events.append(menu.values()))
        self.assertFalse(menu.up.isEnabled())
        menu.down.click()
        self.assertEqual([r['id'] for r in events[-1][:4]], ['plugin:p', 'mute', 'quality', 'plugin:absent'])
        menu.preview.selectedChanged.emit('plugin:p/a')
        menu.down.click()
        self.assertEqual(list(dict(menu.preview.rows()))[:3], ['plugin:p/b', 'plugin:p/a', 'quality'])
        menu.up.click()
        self.assertEqual(list(dict(menu.preview.rows()))[:3], ['plugin:p/a', 'plugin:p/b', 'quality'])
        menu.down.click()
        menu.down.click()
        self.assertEqual(list(dict(menu.preview.rows()))[:3], ['quality', 'plugin:p/b', 'plugin:p/a'])
        menu.preview.selectedChanged.emit('close')
        self.assertFalse(menu.down.isEnabled())
        menu.reset.click()
        self.assertEqual(len(events), 6)
        self.assertEqual(events[-1][3], offline)
        self.assertEqual(list(dict(menu.preview.rows()))[:2], ['volume', 'quality'])
        self.assertNotIn('plugin:new/c', dict(menu.preview.rows()))
        self.assertIn('mute', dict(menu.preview.rows()))
        for key in ('tray_context_menu', 'input_context_menu'):
            self.assertEqual(page.values()[key], original[key])

    def test_quality_uses_content_width(self):
        from ddm.tile_widgets import Tile

        tile = Tile({'room_id': '123'})
        self.addCleanup(tile.deleteLater)
        menu = tile.build_menu()
        self.addCleanup(menu.deleteLater)
        menu.setStyleSheet(theme.qss())
        quality = next(a.menu() for a in menu.actions() if a.data() == 'quality')
        quality.ensurePolished()
        self.assertLess(quality.sizeHint().width(), 188)

    def test_tile_menu_sources_are_independent(self):
        from types import SimpleNamespace
        from ddm.app import MainWindow
        from ddm.capture_control import CaptureControl
        from ddm.plugins import Plugin, PluginManager
        from ddm.tile_menu_sources import menu_plugins
        from ddm.settings_general import TraySettingsPage
        from ddm.tile_widgets import Tile

        called = []

        class Provider(Plugin):
            name = 'Fixture'

            def tile_actions(self, tile):
                return [('共享名称', lambda: called.append(self.context.name)),
                        ('更多', lambda: called.append('more'), 'more')]

        host = QWidget()
        self.addCleanup(host.deleteLater)
        host.plugins = PluginManager()
        for key in ('first', 'second'):
            plugin = Provider()
            plugin.context = SimpleNamespace(name=key)
            host.plugins.plugins.append(plugin)
        host.plugins.plugins.append(Plugin())
        host.recorder = SimpleNamespace(sessions={})
        host._recording_enabled = host._replay_enabled = lambda: True
        host.wall_replay = SimpleNamespace(is_selected=lambda t: True)
        host.capture_control = SimpleNamespace(monitors_recording=lambda t: False,
                                               replay_active=lambda t: True, _replay_minutes=lambda t: 3,
                                               host=host, save_clip=lambda t: called.append('save'))
        host.capture_control.replay_actions = lambda t: CaptureControl.replay_actions(host.capture_control, t)
        tile = Tile({'room_id': '1'})
        self.addCleanup(tile.deleteLater)
        MainWindow._fill_plugin_menu(host, tile)
        legacy = [{'id': 'plugins', 'enabled': False}, {'id': 'volume'}]
        tile.apply_video_danmaku_settings({'tile_context_menu': legacy})
        menu = tile.build_menu()
        self.addCleanup(menu.deleteLater)
        ids = [a.data() for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(ids[:5], ['live_review', 'recording', 'save_replay', 'instant_replay', 'volume'])
        self.assertNotIn('共享名称', [a.text() for a in menu.actions()])
        host.plugins._tiles.add(tile)
        catalog = menu_plugins(host.plugins)
        self.assertEqual(set(catalog), {'plugin:first', 'plugin:second'})
        page = TraySettingsPage({'tile_context_menu': legacy}, menu_plugins=catalog)
        self.addCleanup(page.deleteLater)
        editor = page.tile_menu
        groups = editor.categories.groups
        self.assertTrue(groups['plugin:second'].isHidden())
        editor.categories.disclosure.click()
        disabled = groups['plugin:second']
        disabled.header.click()
        for check in disabled.checks.values():
            check.click()
        groups['录制与回放'].checks['instant_replay'].click()
        editor.preview.orderChanged.emit(
            next(k for k, _ in editor.preview.rows() if k.startswith('plugin:second/')), 'live_review')
        saved = page.values()
        tile.apply_video_danmaku_settings(saved)
        menu = tile.build_menu()
        self.addCleanup(menu.deleteLater)
        actions = [a for a in menu.actions() if not a.isSeparator()]
        self.assertEqual([a.data() for a in actions[:5]],
                         ['plugin:second', 'plugin:second', 'live_review', 'recording', 'save_replay'])
        self.assertNotIn('instant_replay', [a.data() for a in actions])
        actions[0].trigger()
        actions[4].trigger()
        self.assertEqual(called, ['second', 'save'])
        child = groups['plugin:second']
        other = groups['plugin:first']
        first, second = list(child.checks)
        page.resize(920, 720)
        page.show()
        APP.processEvents()
        self.assertTrue(child.body.isVisible())
        self.assertFalse(other.body.isVisible())
        editor.categories.disclosure.click()
        self.assertTrue(child.body.isVisible())
        self.assertFalse(other.isVisible())
        self.assertEqual(page.values(), saved)
        self.drag_preview(editor, 'plugin:second/' + second, 'plugin:second/' + first)
        self.assertEqual([k for k, _ in editor.preview.rows()][:2],
                         ['plugin:second/' + second, 'plugin:second/' + first])
        child.checks[first].click()
        self.assertFalse(other.checks[first].isChecked())
        self.assertNotIn('plugin:second/' + first, dict(editor.preview.rows()))
        self.assertTrue(saved['tile_context_menu'][0]['actions'][0]['enabled'])
        saved = page.values()
        self.assertEqual(saved['tile_context_menu'][0]['actions'][0]['id'], second)
        tile.apply_video_danmaku_settings(saved)
        menu = tile.build_menu()
        self.addCleanup(menu.deleteLater)
        self.assertEqual(menu.actions()[0].text(), '更多')
        self.assertNotIn('共享名称', [action.text() for action in menu.actions()])
        menu.actions()[0].trigger()
        self.assertEqual(called[-1], 'more')
        catalog['plugin:second']['actions'][second] = '新标题'
        catalog.pop('plugin:first')
        reopened = TraySettingsPage(saved, menu_plugins=catalog)
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.tile_menu.preview._labels['plugin:second/' + second], '新标题')
        self.assertEqual(reopened.values()['tile_context_menu'], saved['tile_context_menu'])
        page.reset()
        self.assertTrue(child.checks[first].isChecked())
        self.assertIn('plugin:first/' + first, dict(editor.preview.rows()))
        self.assertTrue(groups['录制与回放'].checks['instant_replay'].isChecked())

        host.plugins.menu_baseline = {'first'}
        MainWindow._fill_plugin_menu(host, tile)
        tile.apply_video_danmaku_settings({'tile_context_menu': None})
        menu = tile.build_menu()
        self.addCleanup(menu.deleteLater)
        ids = [a.data() for a in menu.actions()]
        self.assertIn('plugin:first', ids)
        self.assertNotIn('plugin:second', ids)
        self.assertNotIn('更多操作', [a.text() for a in menu.actions()])
        tile.apply_video_danmaku_settings(saved)
        menu = tile.build_menu()
        self.addCleanup(menu.deleteLater)
        next(a for a in menu.actions() if a.data() == 'plugin:second').trigger()
        self.assertEqual(called[-1], 'more')

    def setUp(self):
        self.editor = TileMenuEditor()
        self.editor.setStyleSheet(theme.qss())
        self.editor.resize(850, 650)
        self.editor.show()
        APP.processEvents()
        self.changed = []
        self.editor.changed.connect(lambda: self.changed.append(self.editor.values()))

    def tearDown(self):
        self.editor.close()
        self.editor.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def start(self, surface):
        rows = dict(surface.rows())
        start = rows['reload'].center().toPoint()
        end = rows['quality'].topLeft().toPoint() + QPoint(25, 1)
        QTest.mousePress(surface, Qt.LeftButton, pos=start)
        QTest.mouseMove(surface, end)
        self.assertTrue(surface._dragging)
        self.assertIsNotNone(surface._ghost)
        self.assertTrue(surface._ghost.isVisible())
        self.assertTrue(surface._ghost.testAttribute(Qt.WA_TransparentForMouseEvents))
        return end

    def test_both_surfaces_show_ghost_and_neighbors_then_commit_only_on_release(self):
        for name in ('items', 'preview'):
            self.editor.set_choices(None)
            self.changed.clear()
            surface = getattr(self.editor, name)
            before = self.editor.values()
            with patch.object(motion, 'enabled', return_value=True):
                end = self.start(surface)
                self.assertEqual(self.editor.values(), before)
                self.assertEqual(self.changed, [])
                self.assertTrue(surface._animation_started)
                QTest.qWait(250)
                self.assertFalse(surface._animation_clock.isActive())
                self.assertTrue(any(surface._positions[key].y() != round(rect.y())
                                    for key, rect in surface.rows() if key != 'reload'))
                QTest.mouseRelease(surface, Qt.LeftButton, pos=end)
            self.assertEqual(len(self.changed), 1)
            ids = [entry['id'] for entry in self.editor.values()]
            self.assertLess(ids.index('reload'), ids.index('quality'))
            self.assertIsNone(surface._ghost)
            self.assertFalse(surface._animation_clock.isActive())
            self.assertEqual(surface._animations, {})

    def test_esc_hide_and_lost_capture_cancel_without_saving(self):
        for name in ('items', 'preview'):
            surface = getattr(self.editor, name)
            for cancel in ('escape', 'hide', 'ungrab'):
                before = self.editor.values()
                self.changed.clear()
                self.start(surface)
                if cancel == 'escape':
                    QTest.keyClick(surface, Qt.Key_Escape)
                elif cancel == 'hide':
                    surface.hide()
                else:
                    APP.sendEvent(surface, QEvent(QEvent.UngrabMouse))
                self.assertEqual(self.editor.values(), before)
                self.assertEqual(self.changed, [])
                self.assertIsNone(surface._pressed)
                self.assertIsNone(surface._ghost)
                self.assertFalse(surface._animation_clock.isActive())
                self.assertIsNot(QWidget.mouseGrabber(), surface)
                QTest.mouseRelease(surface, Qt.LeftButton, pos=QPoint(20, 20))
                self.assertEqual(self.changed, [])
                surface.show()
                APP.processEvents()

    def test_same_target_preserves_shared_animation_and_gui_clock_finishes_it(self):
        surface = self.editor.items
        with patch.object(motion, 'enabled', return_value=True):
            end = self.start(surface)
            target = next(iter(surface._animations))
            animation = surface._animations[target]
            animation.setCurrentTime(70)
            started = surface._animation_started[animation]
            for _ in range(6):
                QTest.mouseMove(surface, end)
                self.assertIs(surface._animations[target], animation)
                self.assertEqual(surface._animation_started[animation], started)
            QTest.qWait(250)
            self.assertEqual(target.pos(), animation.endValue())
            self.assertFalse(surface._animation_clock.isActive())
            QTest.keyClick(surface, Qt.Key_Escape)

    def test_animation_disabled_moves_neighbors_immediately_and_return_to_origin_is_noop(self):
        for name in ('items', 'preview'):
            surface = getattr(self.editor, name)
            before = self.editor.values()
            self.changed.clear()
            with patch.object(motion, 'enabled', return_value=False):
                self.start(surface)
                self.assertFalse(surface._animation_clock.isActive())
                self.assertEqual(surface._animations, {})
                self.assertTrue(any(surface._positions[key].y() != round(rect.y())
                                    for key, rect in surface.rows() if key != 'reload'))
                original = dict(surface.rows())['reload'].center().toPoint()
                QTest.mouseMove(surface, original)
                QTest.mouseRelease(surface, Qt.LeftButton, pos=original)
            self.assertEqual(self.editor.values(), before)
            self.assertEqual(self.changed, [])

    def test_categories_cover_every_builtin_and_expand_without_saving(self):
        from ddm.tile_menu import MENU_ITEMS, PlaybackMenuEditor
        editor = PlaybackMenuEditor(None, {})
        self.addCleanup(editor.deleteLater)
        editor.resize(860, 900)
        editor.show()
        APP.processEvents()
        changes = []
        editor.changed.connect(lambda: changes.append(editor.values()))
        groups = editor.categories.groups
        self.assertCountEqual([key for group in groups.values() for key in group.checks], dict(MENU_ITEMS))
        self.assertTrue(all(group.body.isHidden() for group in groups.values()))
        self.assertTrue(editor.categories.disclosure.isHidden())
        before = editor.values()
        sound = groups['声音']
        sound.header.click()
        self.assertTrue(sound.body.isVisible())
        self.assertEqual(editor.values(), before)
        self.assertFalse(changes)
        sound.checks['volume'].click()
        self.assertNotIn('volume', dict(editor.preview.rows()))
        self.assertEqual(sound.header.accessibleDescription(), '2 / 3')
        sound.checks['volume'].click()
        self.assertEqual(len(changes), 2)
        self.assertEqual(editor.values(), before)
        editor.set_choices(before)
        self.assertTrue(all(group.body.isHidden() for group in groups.values()))

    def test_switch_click_never_starts_drag_and_custom_menu_labels_are_supported(self):
        surface = self.editor.items
        check = surface.checks['reload']
        before = check.isChecked()
        QTest.mouseClick(check, Qt.LeftButton)
        self.assertEqual(check.isChecked(), not before)
        self.assertFalse(surface._dragging)
        self.assertIsNone(surface._ghost)
        self.assertEqual(len(self.changed), 1)
        rows = MenuOrderList(items=(('show', '显示主窗口'), ('quit', '退出程序')))
        try:
            choices = [{'id': 'show', 'enabled': True}, {'id': 'quit', 'enabled': False}]
            rows.set_choices(choices)
            rows.show()
            APP.processEvents()
            self.assertIs(rows.choices, choices)
            self.assertEqual(set(rows.checks), {'show', 'quit'})
            self.assertEqual([key for key, _rect in rows.rows()], ['show', 'quit'])
            self.assertFalse(rows.grab().isNull())
        finally:
            rows.close()
            rows.deleteLater()

    def test_drag_outside_then_release_or_escape_cancels_without_changing_order(self):
        for name in ('items', 'preview'):
            surface = getattr(self.editor, name)
            for cancel in ('release', 'escape'):
                before = self.editor.values()
                self.changed.clear()
                self.start(surface)
                outside = QPoint(surface.width() + 40, -20)
                QTest.mouseMove(surface, outside)
                self.assertTrue(surface._dragging)
                self.assertEqual(self.editor.values(), before)
                if cancel == 'escape':
                    QTest.keyClick(surface, Qt.Key_Escape)
                QTest.mouseRelease(surface, Qt.LeftButton, pos=outside)
                self.assertEqual(self.editor.values(), before)
                self.assertEqual(self.changed, [])
                self.assertIsNone(surface._ghost)
                self.assertFalse(surface._animation_clock.isActive())
                self.assertIsNot(QWidget.mouseGrabber(), surface)


if __name__ == '__main__':
    if len(sys.argv) == 1:
        from checks.widget_cases import run_widget_cases
        raise SystemExit(run_widget_cases(MenuDragTests, __file__))
    else:
        unittest.main()
