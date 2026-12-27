"""Embedded page routing restores the host, including after unload and window hiding."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ['DDM_NO_SAVE'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget
from ddm.plugins import Plugin, PluginContext, PluginManager

APP = QApplication.instance() or QApplication([])


def settle():
    for _ in range(4):
        APP.processEvents()


class WorkspacePageTests(unittest.TestCase):
    def setUp(self):
        self.host = QWidget()
        self.host._content = QWidget(self.host)
        QVBoxLayout(self.host).addWidget(self.host._content)
        self.wall = QLabel('original wall', self.host._content)
        self.hint = QLabel('empty state', self.host._content)
        layout = QVBoxLayout(self.host._content)
        layout.addWidget(self.wall)
        layout.addWidget(self.hint)
        self.hint.hide()
        self.manager = PluginManager(plugins_dir='unused', enabled=[])
        self.manager.window = self.host
        self.record = PluginContext(self.manager, 'record')
        self.match = PluginContext(self.manager, 'match')
        self.host.resize(1000, 700)
        self.host.show()
        settle()

    def test_deferred_open_can_detect_a_newer_page_even_after_it_closes(self):
        stamp = self.match.workspace_revision
        self.assertIsNone(self.manager._workspace_pages)
        page = QWidget()
        self.assertTrue(self.record.show_workspace(page))
        opened = self.match.workspace_revision
        self.assertNotEqual(opened, stamp)
        self.assertEqual(opened, self.record.workspace_revision)
        page.close()
        settle()
        self.assertIsNone(self.manager._workspace_pages.active)
        self.assertNotEqual(self.match.workspace_revision, stamp)

    def tearDown(self):
        self.manager.unload()
        self.host.close()
        self.host.deleteLater()
        settle()

    def test_embedded_page_replaces_content_and_restores_visibility(self):
        page = QWidget()
        self.assertTrue(self.record.show_workspace(page))
        settle()
        self.assertFalse(page.isWindow())
        self.assertIs(page.parentWidget(), self.host._content)
        self.assertTrue(page.isVisible())
        self.assertTrue(self.wall.isHidden())
        self.host.resize(1200, 780)
        settle()
        self.assertEqual(page.geometry(), self.host._content.rect())
        page.close()
        settle()
        self.assertTrue(self.wall.isVisible())
        self.assertTrue(self.hint.isHidden())

    def test_portrait_plugin_page_confirms_before_switching(self):
        self.host.orientation = 'portrait'
        self.host._reshape_window = Mock()
        self.host._apply_orientation = Mock(side_effect=lambda value: setattr(self.host, 'orientation', value))
        page = QWidget()
        with patch('ddm.workspace_pages.confirm_landscape', return_value=False) as ask:
            self.assertFalse(self.record.show_workspace(page))
            ask.assert_called_once()
        self.host._reshape_window.assert_not_called()
        self.assertTrue(self.wall.isVisible())
        self.assertTrue(page.isHidden())
        with patch('ddm.workspace_pages.confirm_landscape', return_value=True):
            self.assertTrue(self.record.show_workspace(page, manages_content=True))
        self.host._reshape_window.assert_called_once_with(False)
        self.host._apply_orientation.assert_called_once_with('landscape')
        self.assertTrue(page.isVisible())

    def test_portrait_ready_page_and_cancel_preserve_current_page(self):
        self.host.orientation = 'portrait'
        current = QWidget()
        with patch('ddm.workspace_pages.confirm_landscape', return_value=False) as ask:
            self.assertTrue(self.match.show_workspace(current, supports_portrait=True))
            ask.assert_not_called()
            self.assertFalse(self.record.show_workspace(QWidget()))
            ask.assert_called_once()
        self.assertTrue(current.isVisible())
        self.assertIs(self.manager._workspace_pages.active[1], current)

    def test_switching_closes_previous_page_in_both_directions(self):
        record = QWidget()
        match = QWidget(self.host._content)
        self.record.show_workspace(record)
        self.match.show_workspace(match, manages_content=True)
        settle()
        self.assertTrue(record.isHidden())
        self.assertTrue(match.isVisible())
        self.record.show_workspace(record)
        settle()
        self.assertTrue(match.isHidden())
        self.assertTrue(record.isVisible())
        self.assertEqual(self.manager._workspace_pages.active[0], 'record')
        record.close()
        self.assertTrue(self.wall.isVisible())

    def test_playback_workspace_suspends_once_and_resumes_after_wall_is_restored(self):
        transitions = []
        self.host.set_match_sync_playback = lambda active: transitions.append((active, self.wall.isVisible()))
        race, other = QWidget(), QWidget()
        self.assertTrue(self.match.show_workspace(race, pause_wall_playback=True))
        self.assertTrue(self.match.show_workspace(race, pause_wall_playback=True))
        self.host.hide()
        settle()
        self.host.show()
        settle()
        self.assertEqual(transitions, [(True, False)])
        self.assertTrue(self.record.show_workspace(other))
        other.close()
        self.assertEqual(transitions, [(True, False), (False, True)])

    def test_playback_workspace_releases_wall_when_owner_unloads(self):
        self.host.set_match_sync_playback = Mock()
        self.assertTrue(self.match.show_workspace(QWidget(), pause_wall_playback=True))
        self.manager.unload()
        self.assertEqual(
            [call.args for call in self.host.set_match_sync_playback.call_args_list],
            [(True,), (False,)])
        self.assertTrue(self.wall.isVisible())

    def test_parent_hide_preserves_active_page_and_unload_restores_base(self):
        page = QWidget()
        self.record.show_workspace(page)
        self.host.hide()
        settle()
        self.assertIsNotNone(self.manager._workspace_pages.active)
        self.host.show()
        settle()
        self.assertTrue(page.isVisible())
        self.host.hide()
        self.manager.unload()
        settle()
        self.assertTrue(page.isHidden())
        self.assertIsNone(self.manager._workspace_pages.active)
        self.host.show()
        settle()
        self.assertTrue(self.wall.isVisible())
        with self.assertRaises(RuntimeError):
            self.record.show_workspace(page)

    def test_workspace_background_mask_uses_effective_host_value(self):
        self.assertEqual(self.record.workspace_background_mask(), 0)
        layer = SimpleNamespace(mask=65)
        self.host.skin_controller = SimpleNamespace(layer=layer)
        self.assertEqual(self.record.workspace_background_mask(), 65)
        layer.mask = 0
        self.assertEqual(self.record.workspace_background_mask(), 0)

    def test_workspace_player_belongs_to_its_video_surface(self):
        video = QWidget()
        player = self.record.create_workspace_player(video)
        self.assertIs(player.parent(), video)
        self.assertIs(player.video_widget, video)
        player.release()
        self.manager.unload()
        with self.assertRaises(RuntimeError):
            self.record.create_workspace_player(video)

    def test_enabled_plugin_supplies_widget_with_callers_context(self):
        class Provider(Plugin):
            def create_embedded_widget(self, capability, parent, caller, **options):
                if capability == 'sample_v1':
                    return QLabel(f"{caller.name}: {options['title']}", parent)

        provider = Provider()
        provider.context = self.match
        self.manager.plugins.append(provider)
        self.assertIsNone(self.record.create_plugin_widget('missing', 'sample_v1', self.host))
        self.assertIsNone(self.record.create_plugin_widget('match', 'missing', self.host))
        widget = self.record.create_plugin_widget('match', 'sample_v1', self.host, title='Example')
        self.assertIs(widget.parent(), self.host)
        self.assertEqual(widget.text(), 'record: Example')

    def test_workspace_timing_honours_seekability(self):
        player = self.record.create_workspace_player(QWidget(self.host))
        core = Mock()
        player.player = core
        fields = {'time-pos': 12.0, 'duration': 62.5, 'seekable': False}
        try:
            with patch.object(player, '_prop', side_effect=lambda name, default=None: fields.get(name, default)):
                self.assertEqual(player.playback_timing(), (12.0, None))
                self.assertFalse(player.seek_to(19.2))
                core.command.assert_not_called()
                fields['seekable'] = True
                self.assertEqual(player.playback_timing(), (12.0, 62.5))
                self.assertTrue(player.seek_to(19.2))
                core.command.assert_called_once_with('seek', 19.2, 'absolute+exact')
        finally:
            player.player = None
            player.release()

    def test_danmaku_settings_menu_can_be_replaced_by_an_embedded_player(self):
        from ddm.tile_widgets import Tile

        tile = Tile({})
        original = tile.danmaku_settings_menu
        replacement = QWidget(tile)
        tile.danmaku_settings_menu = replacement
        self.assertIs(tile.danmaku_settings_menu, replacement)
        original.deleteLater()
        tile.deleteLater()


if __name__ == '__main__':
    unittest.main()
