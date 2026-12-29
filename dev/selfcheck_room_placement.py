"""Room placement and audio ownership with local fakes; no Qt, media or network."""
from pathlib import Path
from contextlib import redirect_stderr
import io
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ddm.room_placement import RoomPlacement


class Tile:
    def __init__(self, room_id='', *, volume=40, muted=False, audio_channel=0, **room):
        self.volume, self.muted, self.audio_channel = volume, muted, audio_channel
        self.video_danmaku_overrides = None
        self.apply_video_danmaku_settings = Mock()
        self.room = dict(room_id=room_id, uname=room_id, live=True, **room)
        self.danmaku_button = SimpleNamespace(
            isChecked=lambda: bool(self.room.get('video_danmaku_enabled')),
            setChecked=lambda value: self.room.update(video_danmaku_enabled=value))
        self.state_control = SimpleNamespace(restore_video_danmaku=self.danmaku_button.setChecked,
                                             live_catchup_override=None)
        self.sync_audio_ui = Mock()
        self.raise_overlays = Mock()
        self._refresh_moved_overlays = Mock()
        self.bottom = Mock()
        self.bottom.updatesEnabled.return_value = True

    def set_room(self, room, *, danmaku_enabled=None):
        self.room = dict(room or {})
        self.state_control.live_catchup_override = None
        if danmaku_enabled is not None:
            self.room["video_danmaku_enabled"] = danmaku_enabled
        self.volume = self.room.pop('_streamer_initial_volume', self.volume)
        self.room.update(volume=self.volume, muted=self.muted, audio_channel=self.audio_channel)


class Host:
    def __init__(self, *tiles):
        self.wall = SimpleNamespace(tiles=list(tiles), relayout=Mock(), pane_danmaku=Mock(),
                                    entry_quality_role=Mock(return_value='entry_quality'))
        self.players = {}
        self.settings = {}
        self.rooms = {tile.room['room_id']: dict(tile.room) for tile in tiles if tile.room['room_id']}
        self.sidebar = SimpleNamespace(watch_history=Mock())
        self.recorder = SimpleNamespace(stop=Mock())
        self._room_dict = Mock(side_effect=lambda rid: self.rooms.get(str(rid)))
        self._tile_of = lambda rid: next((tile for tile in self.wall.tiles
                                         if str(tile.room.get('room_id') or '') == str(rid)), None)
        self._prepare_room = Mock()
        self._stop_tile = Mock()
        self._wire_tile = Mock()
        self.plugins = Mock()
        self.start_tile = Mock()
        self._refresh_meta = Mock()
        self.placement = RoomPlacement(self)
        self._hot_swap = self.placement.hot_swap


class RoomPlacementTests(unittest.TestCase):
    def test_controller_import_does_not_load_ui_or_player(self):
        subprocess.run([sys.executable, '-c',
            'import sys; import ddm.room_placement; '
            'assert not {"PySide6", "mpv", "ddm.app", "ddm.widgets", "ddm.player"}.intersection(sys.modules)'],
            cwd=ROOT, check=True, timeout=15)

    def test_hot_swap_keeps_independent_danmaku_at_slot_and_applies_after_layout(self):
        source, target = Tile('first'), Tile('second')
        source.video_danmaku_overrides = {'video_danmaku_size': 42}
        host = Host(source, target)
        host.players.update({source: Mock(), target: Mock()})
        order = []
        host.wall.relayout.side_effect = lambda **_: order.append('layout')
        for tile in (source, target):
            tile.apply_video_danmaku_settings.side_effect = lambda: order.append('appearance')
        self.assertTrue(host.placement.hot_swap(source, target))
        self.assertIsNone(source.video_danmaku_overrides)
        self.assertEqual(target.video_danmaku_overrides, {'video_danmaku_size': 42})
        self.assertEqual(order, ['layout', 'appearance', 'appearance'])
        source.apply_video_danmaku_settings.assert_called_once_with()

    def test_new_room_stops_old_room_before_assignment_and_starts_once(self):
        target = Tile('old')
        host = Host(target)
        host.rooms['new'] = dict(room_id='new', uname='New', live=True)
        observed = []
        host._stop_tile.side_effect = lambda tile, **kw: observed.append(('stop', tile.room['room_id']))
        host.start_tile.side_effect = lambda tile: observed.append(('start', tile.room['room_id']))
        host.placement.drop_room(target, 'new')
        host._stop_tile.assert_called_once_with(target, replacing=True)
        self.assertEqual(observed, [('stop', 'old'), ('start', 'new')])
        host.recorder.stop.assert_called_once_with(target)
        host.sidebar.watch_history.select.assert_called_once_with('new')
        host._refresh_meta.assert_called_once_with()

    def test_quick_drops_only_start_the_changed_slots(self):
        existing, first, second = Tile('1001'), Tile(), Tile()
        host = Host(existing, first, second)
        host.rooms.update({rid: dict(room_id=rid, live=True) for rid in ('1002', '1003')})

        host.placement.drop_room(first, '1002')
        host.placement.drop_room(second, '1003')
        self.assertEqual([call.args[0] for call in host.start_tile.call_args_list], [first, second])
        self.assertEqual([call.args[0] for call in host._stop_tile.call_args_list], [first, second])

    def test_entry_defaults_apply_only_to_the_new_room_and_use_the_destination_role(self):
        main, secondary, ordinary = Tile(), Tile('1001', quality=80), Tile()
        host = Host(main, secondary, ordinary)
        host.wall.entry_quality_role.side_effect = ['main_entry_quality', 'secondary_entry_quality',
                                                   'entry_quality', 'secondary_entry_quality']
        for target, room_id, height in ((main, '1002', 0), (secondary, 'fixture:1003', 720),
                                         (ordinary, '1004', None)):
            with self.subTest(room=room_id):
                host.placement.drop_room(target, room_id, room=dict(room_id=room_id, live=True))
                self.assertEqual(target.room.get('_entry_pending_height'), height)
        self.assertEqual([call.args[0] for call in host.start_tile.call_args_list], [main, secondary, ordinary])
        host.settings.update(entry_quality=1080, secondary_entry_quality='inherit')
        host.placement.drop_room(secondary, '1005', room=dict(room_id='1005', live=True))
        self.assertEqual(secondary.room['_entry_pending_height'], 1080)
        host.settings['auto_quality'] = False
        host.placement.drop_room(main, '1006', room=dict(room_id='1006', live=True))
        self.assertEqual(main.room['_entry_pending_height'], 1080)
        self.assertEqual([call.args[0] for call in host.wall.entry_quality_role.call_args_list], [0, 1, 2, 1])

    def test_sidebar_entry_uses_actual_slot_and_preserves_streamer_priority(self):
        occupied, secondary, main = Tile('1000'), Tile(), Tile()
        host = Host(occupied, secondary, main)
        host.wall.snap_grid = Mock(size=0)
        host.wall.video_slots = lambda: [secondary, main]
        host.wall.entry_quality_role.return_value = 'secondary_entry_quality'
        host.settings.update(secondary_entry_quality=480, streamer_defaults={'1002': {'playback': 720}})
        host.placement.add_to_wall(dict(room_id='1001'), max_tiles=4)
        self.assertEqual(secondary.room.get('_entry_pending_height'), 480)
        host.wall.entry_quality_role.assert_called_once_with(1)
        host.placement.add_to_wall(dict(room_id='1002'), max_tiles=4)
        self.assertEqual(main.room['_streamer_pending_height'], 720)
        self.assertNotIn('_entry_pending_height', main.room)
        host.start_tile.assert_called_with(main)

    def test_sidebar_append_inherits_default_but_restore_keeps_saved_quality(self):
        host = Host(Tile('1000'))
        host.wall.snap_grid = Mock(size=0)
        host.wall.video_slots = lambda: host.wall.tiles
        host.wall._capacity = lambda: 0
        host.wall.free_page = None
        host.wall.add_room = Mock(return_value=Tile('1001'))
        host.settings.update(entry_quality=1080, secondary_entry_quality='inherit')
        host.wall.entry_quality_role.return_value = 'secondary_entry_quality'
        room = dict(room_id='1001', quality=250)
        host.placement.add_to_wall(room, max_tiles=4)
        self.assertEqual(host.wall.add_room.call_args.args[0].get('_entry_pending_height'), 1080)
        host.wall.entry_quality_role.assert_called_once_with(1)
        restored = host.placement.prepare_wall_entry(room)
        self.assertNotIn('_entry_pending_height', restored)
        self.assertEqual(restored['quality'], 250)

    def test_streamer_overrides_apply_on_entry_without_changing_catalog_or_swap(self):
        target, other = Tile('old'), Tile('other')
        host = Host(target, other)
        chosen = dict(room_id='new', uname='New', live=True)
        host.rooms['new'] = chosen
        values = {'volume': 71, 'playback': 1440, 'recording': 1080}
        host.settings.update(streamer_defaults={'new': dict(values)}, entry_quality=720)
        host.placement.drop_room(target, 'new')
        self.assertEqual((target.volume, target.room['_streamer_pending_height'],
                          target.room['_streamer_recording_height']), (71, 1440, 1080))
        self.assertNotIn('_entry_pending_height', target.room)
        self.assertEqual(chosen, dict(room_id='new', uname='New', live=True))
        target.volume = 23
        target.room.pop('_streamer_pending_height')
        host.placement.drop_room(target, 'new')
        self.assertEqual(target.volume, 23)
        host.placement.drop_room(other, 'new')
        self.assertNotIn('_streamer_pending_height', other.room)
        self.assertEqual(host.settings['streamer_defaults']['new'], values)
        host.placement.drop_room(other, 'old')
        host.placement.drop_room(other, 'new')
        self.assertEqual(other.volume, 71)

    def test_streamer_native_tiers_keep_platform_ids_with_no_resolution_mapping(self):
        target = Tile('old')
        host = Host(target)
        room_id = 'fixture:42'
        host.rooms[room_id] = dict(room_id=room_id, uname='Platform', live=True)
        host.settings['streamer_defaults'] = {room_id: {
            'playback': {'qn': 2000, 'label': '蓝光'},
            'recording': {'qn': 1, 'label': '原画'}, 'volume': 0}}
        host.placement.drop_room(target, room_id)
        self.assertEqual(target.room['quality'], 2000)
        self.assertNotIn('_streamer_pending_height', target.room)
        self.assertEqual(target.room['_streamer_recording_choice'], {'qn': 1, 'label': '原画'})
        self.assertEqual(target.volume, 0)

    def test_missing_room_and_same_room_do_not_restart(self):
        target = Tile('same')
        host = Host(target)
        host.placement.drop_room(target, 'missing')
        host.placement.drop_room(target, 'same')
        self.assertEqual(target.room['room_id'], 'same')
        host.recorder.stop.assert_not_called()
        host._stop_tile.assert_not_called()
        host.start_tile.assert_not_called()
        host._refresh_meta.assert_not_called()

    def test_existing_room_fallback_copies_room_switches_and_avoids_double_start(self):
        source, target = Tile('first', quality=80, video_danmaku_enabled=True), Tile('second', quality=400)
        host = Host(source, target)
        host.settings['entry_quality'] = 2160
        host._hot_swap = Mock(return_value=False)
        host.settings['danmaku_follows_room'] = True
        original = source.room
        host.placement.drop_room(target, 'first')
        self.assertEqual([source.room['room_id'], target.room['room_id']], ['second', 'first'])
        self.assertTrue(target.room['video_danmaku_enabled'])
        self.assertIsNot(target.room, original)
        self.assertNotIn('video_danmaku_enabled', host.rooms['second'])
        self.assertEqual([call.args[0] for call in host.start_tile.call_args_list], [source, target])
        self.assertEqual([source.room['quality'], target.room['quality']], [400, 80])
        host.wall.entry_quality_role.assert_not_called()
        self.assertEqual([call.args[0] for call in host.recorder.stop.call_args_list], [source, target])
        host._hot_swap.assert_called_once_with(source, target)

    def test_drop_of_playing_room_swaps_tiles_without_recreating_players(self):
        source = Tile('first', volume=20, muted=True, audio_channel=1)
        target = Tile('second', volume=70, audio_channel=4)
        host = Host(source, target)
        del host.settings
        first_player, second_player = Mock(), Mock()
        host.players.update({source: first_player, target: second_player})
        host.placement.drop_room(target, 'first')
        self.assertEqual(host.wall.tiles, [target, source])
        self.assertEqual([(t.volume, t.muted, t.audio_channel) for t in host.wall.tiles],
                         [(20, True, 1), (70, False, 4)])
        self.assertEqual(host.players, {source: first_player, target: second_player})
        first_player.set_volume.assert_called_once_with(70)
        second_player.set_muted.assert_called_once_with(True)
        first_player.set_audio_channel.assert_called_once_with(4)
        first_player.reapply_audio_channel.assert_called_once_with()
        source.sync_audio_ui.assert_called_once_with()
        host.recorder.stop.assert_not_called()
        host._stop_tile.assert_not_called()
        host.start_tile.assert_not_called()
        first_player.release.assert_not_called()
        second_player.release.assert_not_called()
        host.wall.relayout.assert_called_once_with(force=True)

    def test_drop_keeps_destination_position_when_swap_refresh_replaces_target(self):
        source, target, replacement = Tile('first'), Tile('second'), Tile('replacement')
        host = Host(source, target)
        first_player, second_player = Mock(), Mock()
        host.players.update({source: first_player, target: second_player})
        host._refresh_meta.side_effect = lambda: host.wall.tiles.__setitem__(0, replacement)
        output = io.StringIO()
        with redirect_stderr(output):
            host.placement.drop_room(target, 'first')
        self.assertEqual(host.wall.tiles, [replacement, source])
        self.assertIn('第 2 个格子', output.getvalue())
        self.assertEqual(host.players, {source: first_player, target: second_player})
        host.recorder.stop.assert_not_called()
        host._stop_tile.assert_not_called()
        host.start_tile.assert_not_called()
        first_player.release.assert_not_called()
        second_player.release.assert_not_called()

    def test_drop_ignores_a_target_removed_before_delivery(self):
        source, removed = Tile('first'), Tile('old')
        host = Host(source)
        host.placement.drop_room(removed, 'first')
        host._room_dict.assert_not_called()
        host._prepare_room.assert_not_called()
        host.sidebar.watch_history.select.assert_not_called()
        host.recorder.stop.assert_not_called()
        host._stop_tile.assert_not_called()
        host.start_tile.assert_not_called()
        host._refresh_meta.assert_not_called()

    def test_live_tile_swapped_with_empty_slot_preserves_position_audio(self):
        source = Tile('first', volume=10, muted=True, audio_channel=2)
        empty = Tile(volume=80, audio_channel=3)
        host = Host(source, empty)
        player = host.players[source] = Mock()
        self.assertTrue(host.placement.hot_swap(source, empty))
        self.assertEqual(host.wall.tiles, [empty, source])
        self.assertEqual([(t.volume, t.muted, t.audio_channel) for t in host.wall.tiles],
                         [(10, True, 2), (80, False, 3)])
        self.assertIs(host.players[source], player)
        host.start_tile.assert_not_called()

    def test_room_audio_follows_hot_swap_without_reconfiguring_players(self):
        source = Tile('first', volume=10, muted=True, audio_channel=3)
        target = Tile('second', volume=80, muted=False, audio_channel=4)
        host = Host(source, target)
        host.settings['audio_follows_room'] = True
        host.players = {source: Mock(), target: Mock()}
        host.placement.swap_tiles('first', target)
        self.assertEqual([target, source], host.wall.tiles)
        self.assertEqual([(80, False, 4), (10, True, 3)],
                         [(t.volume, t.muted, t.audio_channel) for t in host.wall.tiles])
        for player in host.players.values():
            self.assertEqual(player.mock_calls, [])
        host.start_tile.assert_not_called()

    def test_room_audio_follows_both_fallback_swap_paths(self):
        for action in ('drop', 'swap'):
            for target_id in ('second', ''):
                with self.subTest(action=action, target_id=target_id):
                    source = Tile('first', volume=10, muted=True, audio_channel=3)
                    target = Tile(target_id, volume=80, muted=False, audio_channel=4)
                    host = Host(source, target)
                    host.settings['audio_follows_room'] = True
                    if action == 'drop':
                        host.placement.drop_room(target, 'first')
                    else:
                        host.placement.swap_tiles('first', target)
                    self.assertEqual([target_id, 'first'], [t.room.get('room_id', '') for t in host.wall.tiles])
                    self.assertEqual([(80, False, 4), (10, True, 3)],
                                     [(t.volume, t.muted, t.audio_channel) for t in host.wall.tiles])
                    self.assertEqual((10, True, 3),
                                     tuple(target.room[key] for key in ('volume', 'muted', 'audio_channel')))
                    for tile in host.wall.tiles:
                        tile.sync_audio_ui.assert_called_once_with()

    def test_fallback_swap_keeps_catchup_choice_with_the_moved_stream(self):
        first = Tile('1001')
        second = Tile('1002')
        first.state_control.live_catchup_override = True
        second.state_control.live_catchup_override = False
        host = Host(first, second)
        host.placement.swap_tiles('1001', second)
        self.assertEqual(first.room['room_id'], '1002')
        self.assertIs(first.state_control.live_catchup_override, False)
        self.assertEqual(second.room['room_id'], '1001')
        self.assertIs(second.state_control.live_catchup_override, True)

    def test_hot_swap_rejects_unready_offline_or_removed_tiles(self):
        for reason in ('unready', 'offline', 'removed'):
            with self.subTest(reason=reason):
                first, second = Tile('first'), Tile('second')
                host = Host(first, second)
                if reason == 'offline':
                    first.room['live'] = second.room['live'] = False
                elif reason == 'removed':
                    host.players.update({first: Mock(), second: Mock()})
                    host.wall.tiles.remove(second)
                before = list(host.wall.tiles)
                self.assertFalse(host.placement.hot_swap(first, second))
                self.assertEqual(host.wall.tiles, before)
                host.wall.relayout.assert_not_called()

    def test_swap_to_empty_slot_fallback_starts_only_the_filled_slot(self):
        source, empty = Tile('first'), Tile()
        host = Host(source, empty)
        host._hot_swap = Mock(return_value=False)
        host.placement.swap_tiles('first', empty)
        self.assertFalse(source.room.get('room_id'))
        self.assertEqual(empty.room['room_id'], 'first')
        host.start_tile.assert_called_once_with(empty)
        host.wall.entry_quality_role.assert_not_called()
        self.assertIsNot(empty.room, host.rooms['first'])

    def test_swap_of_missing_or_same_source_is_noop(self):
        target = Tile('first')
        host = Host(target)
        host.placement.swap_tiles('missing', target)
        host.placement.swap_tiles('first', target)
        host.recorder.stop.assert_not_called()
        host.start_tile.assert_not_called()


if __name__ == '__main__':
    unittest.main()
