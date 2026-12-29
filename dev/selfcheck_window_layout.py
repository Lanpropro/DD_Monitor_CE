"""Window layout coordination and Qt ownership with synthetic panes; no media or accounts."""
from pathlib import Path
import os
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QCoreApplication, QEvent, QRect
from PySide6.QtWidgets import QApplication, QBoxLayout, QWidget
from shiboken6 import isValid
from ddm import layouts
from ddm.app import MainWindow
from ddm.window_layout import WindowLayout


class Tile:
    def __init__(self, room_id, live, volume=40, muted=True, audio_channel=0):
        self.room = dict(room_id=room_id, live=live)
        self.volume, self.muted, self.audio_channel = volume, muted, audio_channel
        self.sync_audio_ui = Mock()


class Host:
    _layout_fits = staticmethod(MainWindow._layout_fits)

    def __init__(self):
        self.orientation, self._layout_by_orientation, self._pending_layout = 'landscape', {}, ''
        self.state, self._applying_room_preset, self._settling_resize = {}, False, False
        self.settings = {}
        self.layout_presets = SimpleNamespace(overrides={}, free=SimpleNamespace(applied={}))
        self.picture_in_picture = Mock(active=False, moves_main_wall=False)
        self._root_layout, self._content, self.sidebar = Mock(), Mock(), Mock()
        self._root_layout.isEnabled.return_value = True
        self._root_layout.indexOf.side_effect = lambda widget: 0 if widget is self.sidebar else 1
        self.wall = SimpleNamespace(layout_id='2x2', free_page=None, tiles=[], _capacity=lambda: 4,
            pane_danmaku=SimpleNamespace(settings={}, bindings=lambda: {}, reset_preset=Mock(return_value=False)),
            _cell_order=lambda: list(range(len(self.wall.tiles))),
            relayout=Mock(), reset_layout_ratios=Mock(), setMinimumSize=Mock(),
            set_interactive_resize=Mock())
        self.wall.set_layout = Mock(side_effect=lambda identifier, **_: setattr(self.wall, 'layout_id', identifier))
        self.players, self.hover_preview = {}, Mock()
        for name in ('_cancel_interactive_resize', '_sync_tile_playback',
                     '_refresh_meta', '_save_timer', '_resize_idle_timer', '_clear_tile_room'):
            setattr(self, name, Mock())
        self.is_portrait = Mock(return_value=False)
        self._resize_orientation = Mock(return_value='landscape')
        self.window_layout = WindowLayout(self)


for name in ('_build_arrangement', '_saved_layout', '_apply_orientation',
             '_prioritize_live_tiles', '_on_layout_changed', '_reshape_window'):
    setattr(Host, name, getattr(MainWindow, name))


class WindowLayoutTests(unittest.TestCase):
    def test_entry_roles_use_explicit_layout_slots_including_both_main_slots(self):
        from ddm.wall_widgets import WallGrid

        main, secondary, default = 'main_entry_quality', 'secondary_entry_quality', 'entry_quality'
        for layout, order, free_page, expected in (
                ('two_rows', (0, 1, 2, 3, 4, 5), None, [main, main, secondary, secondary, secondary, secondary]),
                ('left2_right1', (0, 1, 2), None, [secondary, secondary, main]),
                ('dm_left', (1, 2, 3), None, [main, secondary, secondary]),
                ('dm_pair', (0,), None, [main]),
                ('portrait_dm2', (0, 1, 2), None, [main, secondary, secondary]),
                ('2x2', (0, 1, 2, 3), None, [default] * 4),
                ('custom_grid9', (0, 1), None, [default] * 2),
                ('two_rows', (0, 1), object(), [default] * 2)):
            with self.subTest(layout=layout, free=free_page):
                wall = SimpleNamespace(layout_id=layout, _cell_order=lambda: order, free_page=free_page)
                self.assertEqual([WallGrid.entry_quality_role(wall, index) for index in range(len(order))],
                                 expected)
                self.assertEqual(WallGrid.entry_quality_role(wall, len(order)), default)

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_import_does_not_load_main_window_player_or_owned_widgets(self):
        subprocess.run([sys.executable, '-c',
            "import sys; import ddm.window_layout; "
            "assert not {'ddm.app','ddm.widgets','ddm.wall_widgets','ddm.tile_widgets','ddm.player','mpv'}.intersection(sys.modules)"],
            cwd=ROOT, check=True, timeout=15)

    def test_saved_layout_defaults_invalid_value_and_current_host_state(self):
        host = Host()
        self.assertEqual(host._saved_layout('landscape'), layouts.FIRST_LAYOUT)
        self.assertEqual(host._saved_layout('portrait'), layouts.PORTRAIT_AUTO)
        host.state = {'ui': {'layout_landscape': 'auto', 'layout_portrait': 'portrait_dm4'}}
        self.assertEqual(host._saved_layout('landscape'), layouts.DEFAULT_LAYOUT)
        self.assertEqual(host._saved_layout('portrait'), 'portrait_dm4')
        self.assertEqual(vars(host.window_layout), {'host': host})
        self.assertIsNone(host.last_layout_change)

    def test_arrangement_keeps_qt_parents_and_native_child_identity(self):
        root = QWidget()
        root.setGeometry(-20000, -20000, 1200, 800)
        sidebar, content = QWidget(root), QWidget(root)
        video = QWidget(content)
        layout = QBoxLayout(QBoxLayout.LeftToRight, root)
        layout.addWidget(sidebar)
        layout.addWidget(content)
        sidebar.set_side, sidebar._sync_top_mode = Mock(), Mock()
        host = Host()
        host._root_layout, host.sidebar, host._content = layout, sidebar, content
        handle = int(video.winId())
        try:
            for orientation, direction in (('portrait', QBoxLayout.TopToBottom),
                                            ('landscape', QBoxLayout.LeftToRight)):
                host._build_arrangement(orientation)
                self.assertEqual(layout.direction(), direction)
                self.assertEqual(layout.count(), 2)
                self.assertIs(sidebar.parentWidget(), root)
                self.assertIs(content.parentWidget(), root)
                self.assertIs(video.parentWidget(), content)
                self.assertEqual(int(video.winId()), handle)
        finally:
            root.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(isValid(video))

    def test_pending_first_choice_and_orientation_memory_preserve_selection(self):
        host = Host()
        host.orientation = ''
        host._pending_layout = 'corner'
        host._apply_orientation('landscape')
        self.assertEqual(host.wall.layout_id, 'corner')
        self.assertEqual(host._pending_layout, '')
        host._apply_orientation('portrait')
        self.assertEqual(host._layout_by_orientation['landscape'], 'corner')
        portrait = host.wall.layout_id
        self.assertTrue(layouts.is_portrait_layout(portrait))
        host._apply_orientation('landscape')
        self.assertEqual(host.wall.layout_id, 'corner')
        self.assertEqual(host._layout_by_orientation['portrait'], portrait)
        host.sidebar.set_collapsed.assert_called_with(False, animate=False)

    def test_guard_and_exception_restore_root_layout_enabled_state(self):
        host = Host()
        for applying, pip in ((True, False), (False, True)):
            host._applying_room_preset, host.picture_in_picture.moves_main_wall = applying, pip
            host._apply_orientation('portrait')
            host._root_layout.setEnabled.assert_not_called()
        host._applying_room_preset = host.picture_in_picture.moves_main_wall = False
        for enabled in (True, False):
            host.orientation = 'landscape'
            host._root_layout.isEnabled.return_value = enabled
            host._root_layout.setEnabled.reset_mock()
            with patch.object(host, '_build_arrangement', side_effect=RuntimeError('fixture layout error')):
                with self.assertRaisesRegex(RuntimeError, 'fixture layout error'):
                    host._apply_orientation('portrait')
            self.assertEqual(host._root_layout.setEnabled.call_args.args, (enabled,))
        host.wall.relayout.assert_not_called()

    def test_mapped_layout_is_saved_and_repeated_orientation_keeps_new_choice(self):
        host = Host()
        host.orientation = ''
        host.state = {'ui': {'layout_landscape': 'main3', 'layout_portrait': 'portrait_main2'}}
        host._apply_orientation('portrait')
        host._save_timer.start.assert_not_called()
        host.plugins = Mock()
        host._apply_orientation('landscape')
        self.assertEqual(host.wall.layout_id, 'main2')
        self.assertEqual(host._saved_layout('landscape'), 'main2')
        self.assertEqual(host._saved_layout('portrait'), 'portrait_main2')
        host._save_timer.start.assert_called_once_with()
        host._apply_orientation('portrait')
        host._apply_orientation('landscape')
        host._on_layout_changed('2x2')
        host._apply_orientation('landscape')
        self.assertEqual(host.wall.layout_id, '2x2')
        self.assertEqual(host._saved_layout('landscape'), '2x2')
        self.assertEqual(host._saved_layout('portrait'), 'portrait_main2')

    def test_overflow_clears_wall_assignments_and_retires_tiles_with_recordings(self):
        host = Host()
        current, hidden, empty = Tile('current', True), Tile('hidden', True), Tile('', False)
        hidden.hide = Mock()
        host.wall.tiles, host.wall._capacity = [current, hidden, empty], lambda: 1
        host.wall._drop_tile = Mock(side_effect=lambda tile, *, stagger: host.wall.tiles.remove(tile))
        host._fullscreen_tile = None
        host.plugins = Mock()
        host.recorder = SimpleNamespace(sessions={hidden: object()})
        host._preset_retired_tiles = set()
        host.window_layout.clear_layout_overflow()
        host._clear_tile_room.assert_called_once_with(hidden)
        host.wall._drop_tile.assert_called_once_with(empty, stagger=False)
        hidden.hide.assert_called_once_with()
        self.assertEqual(host.wall.tiles, [current])
        self.assertEqual(host._preset_retired_tiles, {hidden})

    def test_free_layout_requests_all_discarded_decoders_to_stop_before_releasing_any(self):
        host = Host()
        kept, first, second, recording = [Tile(str(i), True) for i in range(4)]
        host.wall.tiles, host.wall._capacity, host.wall.free_page = [kept, first, second, recording], lambda: 1, object()
        host.wall._drop_tile = Mock(side_effect=lambda tile, *, stagger: host.wall.tiles.remove(tile))
        host._fullscreen_tile, host.plugins, host._pending_capture = None, Mock(), {}
        host.recorder, host._preset_retired_tiles = SimpleNamespace(sessions={recording: object()}), set()
        host.players = {tile: Mock() for tile in host.wall.tiles}
        order = []
        for tile in host.wall.tiles:
            tile.hide = Mock()
            host.players[tile].request_stop.side_effect = lambda t=tile: order.append(('stop', t))
        host._clear_tile_room.side_effect = lambda tile: order.append(('clear', tile))
        host.window_layout.clear_layout_overflow()
        self.assertEqual(order, [('stop', first), ('stop', second), ('clear', first),
                                 ('clear', second), ('clear', recording)])
        recording.hide.assert_called_once_with()
        self.assertEqual(host.wall.tiles, [kept])
        self.assertEqual(host._preset_retired_tiles, {recording})

    def test_shrink_keeps_right_main_and_top_left_before_bottom_left(self):
        host = Host()
        host.wall.layout_id = 'left2_right1'
        top, bottom, main = [Tile(str(i), True) for i in range(3)]
        host.wall.tiles = [top, bottom, main]
        host._prioritize_live_tiles('1x2')
        self.assertEqual(host.wall.tiles[:2], [main, top])

    def test_shrink_skips_chat_and_places_first_room_in_mirrored_main(self):
        host = Host()
        chat, first, second, third = [Tile(str(i), True) for i in range(4)]
        host.wall.tiles = [chat, first, second, third]
        host.wall.pane_danmaku.bindings = lambda: {0: first}
        host._prioritize_live_tiles('left2_right1')
        self.assertEqual(host.wall.tiles, [second, third, first, chat])

    def test_legacy_left_chat_does_not_shift_video_indices_on_shrink(self):
        host = Host()
        host.wall.layout_id = 'dm_left'
        host.wall._cell_order = lambda: [1, 2, 3]
        host.wall.pane_danmaku.bindings = lambda: {0: None}
        main, top, bottom = [Tile(str(i), True) for i in range(3)]
        host.wall.tiles = [main, top, bottom]
        host._prioritize_live_tiles('1x2')
        self.assertEqual(host.wall.tiles[:2], [main, top])

    def test_shrinking_keeps_sound_at_position_and_preserves_player_identity(self):
        host = Host()
        offline, live, other = Tile('off', False, 20, True, 3), Tile('live', True, 75, False, 0), Tile('other', True)
        host.wall.tiles, host.wall._capacity = [offline, live, other], lambda: 3
        first_player, live_player = Mock(), Mock()
        host.players = {offline: first_player, live: live_player}
        host._prioritize_live_tiles('1x1')
        self.assertEqual(host.wall.tiles, [live, offline, other])
        self.assertIs(host.players[live], live_player)
        self.assertEqual((live.volume, live.muted, live.audio_channel), (20, True, 3))
        self.assertEqual((offline.volume, offline.muted, offline.audio_channel), (75, False, 0))
        live_player.set_volume.assert_called_once_with(20)
        first_player.set_volume.assert_called_once_with(75)
        live_player.reapply_audio_channel.assert_called_once_with()
        live_player.release.assert_not_called()
        self.assertEqual(live.room['audio_channel'], 3)

    def test_shrinking_moves_audio_with_promoted_room_when_enabled(self):
        host = Host()
        host.settings['audio_follows_room'] = True
        offline, live = Tile('off', False, 20, True, 3), Tile('live', True, 75, False, 4)
        host.wall.tiles, host.wall._capacity = [offline, live], lambda: 2
        player = host.players[live] = Mock()
        host._prioritize_live_tiles('1x1')
        self.assertEqual(host.wall.tiles, [live, offline])
        self.assertEqual((live.volume, live.muted, live.audio_channel), (75, False, 4))
        self.assertEqual(player.mock_calls, [])

    def test_current_layout_reset_only_refreshes_playback_when_panes_changed(self):
        host = Host()
        host._on_layout_changed('2x2')
        host.wall.reset_layout_ratios.assert_called_once_with()
        host.wall.relayout.assert_not_called()
        host.wall.pane_danmaku.reset_preset.return_value = True
        host._on_layout_changed('2x2')
        host.wall.relayout.assert_called_once_with(force=True)
        host._sync_tile_playback.assert_called_once_with(start_visible=True)
        host._save_timer.start.assert_called_once_with()

    def test_explicit_cross_orientation_layout_survives_reshape_and_old_memory(self):
        host = Host()
        host._layout_by_orientation['portrait'] = 'portrait_main2'
        with patch.object(host, '_reshape_window') as reshape, \
                patch.object(host, '_apply_orientation') as apply:
            reshape.side_effect = lambda portrait: self.assertEqual(host.wall.layout_id, 'portrait_dm4')
            apply.side_effect = lambda direction: setattr(host, 'orientation', direction)
            host._on_layout_changed('portrait_dm4')
        reshape.assert_called_once_with(True)
        self.assertEqual(host._layout_by_orientation['landscape'], '2x2')
        self.assertEqual(host.state['ui']['layout_portrait'], 'portrait_dm4')
        self.assertEqual(host.wall.layout_id, 'portrait_dm4')
        self.assertEqual(host._pending_layout, 'portrait_dm4')
        host._resize_idle_timer.stop.assert_called_once_with()

    def test_reshape_clamps_to_screen_and_releases_old_minimum_before_resize(self):
        host = Host()
        host.isMaximized, host.showNormal = Mock(return_value=True), Mock()
        host.screen = Mock(return_value=SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 1920, 1080)))
        host.width, host.height = Mock(return_value=1600), Mock(return_value=900)
        host.x, host.y = Mock(return_value=1900), Mock(return_value=1070)
        host.move, host.resize = Mock(), Mock()
        order = []
        host.wall.setMinimumSize.side_effect = lambda *_: order.append('minimum')
        host.resize.side_effect = lambda *_: order.append('resize')
        with patch.object(host, '_build_arrangement') as arrange:
            arrange.side_effect = lambda _: order.append('arrange')
            host._reshape_window(True)
        host.showNormal.assert_called_once_with()
        host.move.assert_called_once_with(1312, 0)
        host.resize.assert_called_once_with(607, 1080)
        self.assertEqual(order, ['minimum', 'arrange', 'resize'])


if __name__ == '__main__':
    unittest.main()
