"""Offline regression checks for Bilibili live playback catch-up."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DDM_NO_SAVE", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QWidget

from ddm import config
from ddm.app import MainWindow
from ddm.bili import BILI_PROFILES
from ddm.pip_parallel import ParallelPictureInPicture
from ddm.player import TilePlayer
from ddm.plugins import PluginManager


def fake_core(commands):
    return SimpleNamespace(
        speed=1.0, time_pos=10.0,
        demuxer_cache_state={"cache-end": 14.0}, vo_configured=True,
        paused_for_cache=False, seeking=False, eof_reached=False, idle_active=False,
        command=lambda *args: commands.append(args), terminate=lambda: None,
    )


class BilibiliCatchupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.widget = QWidget()
        self.player = TilePlayer(self.widget)
        self.commands = []
        self.core = fake_core(self.commands)
        self.player.player = self.core
        self.binding = patch.object(self.player, "bind")
        self.binding.start()

    def tearDown(self):
        self.player.release()
        self.binding.stop()
        self.widget.close()
        self.widget.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def play(self, profile="app", url="https://cdn.example.test/live.flv"):
        self.player.play(url, profile)
        self.player._check()

    def tick(self, buffered):
        self.core.demuxer_cache_state = {"cache-end": self.core.time_pos + buffered}
        timer = getattr(self.player, "_catchup_watch", None)
        if timer is not None:
            timer.timeout.emit()

    def catchup_timer_active(self):
        timer = getattr(self.player, "_catchup_watch", None)
        return timer is not None and timer.isActive()

    def test_live_bilibili_stream_catches_up_without_seeking_or_reloading(self):
        self.play()
        loop = QEventLoop()
        QTimer.singleShot(650, loop.quit)
        loop.exec()
        self.assertEqual(self.core.speed, 1.3)
        self.assertEqual([command for command in self.commands if command[0] != "stop"], [
            ("loadfile", "https://cdn.example.test/live.flv", "replace")
        ])

    def test_speed_tiers_follow_forward_buffer_and_return_to_realtime(self):
        self.play()
        for buffered, expected in (
            (4.0, 1.3), (3.5, 1.2), (2.6, 1.2), (2.5, 1.1),
            (1.6, 1.1), (1.5, 1.0), (0.1, 1.0), (0.0, 1.0),
        ):
            with self.subTest(buffered=buffered):
                self.tick(buffered)
                self.assertEqual(self.core.speed, expected)

    def test_every_bilibili_profile_can_catch_up(self):
        for profile in BILI_PROFILES:
            with self.subTest(profile=profile):
                self.play(profile)
                self.tick(4.0)
                self.assertEqual(self.core.speed, 1.3)

    def test_other_platforms_and_local_media_are_excluded(self):
        for profile in ("douyu", "douyin", "custom", "web-plugin"):
            with self.subTest(profile=profile):
                self.play(profile, "https://cdn.example.test/live.m3u8")
                self.core.speed = 0.9
                self.tick(8.0)
                self.assertEqual(self.core.speed, 0.9)
                self.assertFalse(self.catchup_timer_active())
        self.play("web", "sample.flv")
        self.core.speed = 0.9
        self.tick(8.0)
        self.assertEqual(self.core.speed, 0.9)

        self.player.silent = True
        self.play()
        self.tick(8.0)
        self.assertEqual(self.core.speed, 0.9)
        self.assertFalse(self.catchup_timer_active())

    def test_pause_restores_normal_speed_and_resume_rechecks_buffer(self):
        self.play()
        self.tick(4.0)
        self.assertEqual(self.core.speed, 1.3)
        self.player.set_paused(True)
        self.assertEqual(self.core.speed, 1.0)
        self.tick(8.0)
        self.assertTrue(self.core.pause)
        self.assertEqual(self.core.speed, 1.0)
        self.player.set_paused(False)
        self.tick(4.0)
        self.assertEqual(self.core.speed, 1.3)

    def test_buffer_wait_seek_and_end_restore_normal_speed(self):
        self.play()
        for flag in ("paused_for_cache", "seeking", "eof_reached", "idle_active"):
            with self.subTest(flag=flag):
                self.tick(4.0)
                self.assertEqual(self.core.speed, 1.3)
                setattr(self.core, flag, True)
                self.tick(4.0)
                self.assertEqual(self.core.speed, 1.0)
                setattr(self.core, flag, False)
        self.tick(4.0)
        self.core.vo_configured = False
        self.tick(4.0)
        self.assertEqual(self.core.speed, 1.0)

    def test_nonplaying_states_do_not_accelerate(self):
        self.play()
        for state in ("connecting", "frozen", "buffering", "error"):
            with self.subTest(state=state):
                self.player._set_state("playing")
                self.tick(4.0)
                self.assertEqual(self.core.speed, 1.3)
                self.player._set_state(state)
                self.tick(4.0)
                self.assertEqual(self.core.speed, 1.0)

    def test_invalid_or_discontinuous_timestamps_restore_normal_speed(self):
        self.play()
        for position, cache in (
            (None, {"cache-end": 20.0}),
            (10.0, {}),
            (10.0, None),
            (10.0, {"cache-end": None}),
            (10.0, {"cache-end": 8.0}),
            (float("nan"), {"cache-end": 20.0}),
            (10.0, {"cache-end": float("inf")}),
            ("invalid", {"cache-end": 20.0}),
            (True, {"cache-end": 20.0}),
            (10.0, []),
        ):
            with self.subTest(position=position, cache=cache):
                self.tick(4.0)
                self.assertEqual(self.core.speed, 1.3)
                self.core.time_pos = position
                self.core.demuxer_cache_state = cache
                timer = getattr(self.player, "_catchup_watch", None)
                if timer is not None:
                    timer.timeout.emit()
                self.assertEqual(self.core.speed, 1.0)
                self.core.time_pos = 10.0

    def test_failed_speed_write_is_retried_and_unchanged_speed_is_not_rewritten(self):
        self.play()
        original_set = self.player._set
        with patch.object(self.player, "_set", side_effect=RuntimeError("media switching")):
            self.tick(4.0)
        self.assertEqual(self.core.speed, 1.0)
        self.tick(4.0)
        self.assertEqual(self.core.speed, 1.3)
        with patch.object(self.player, "_set", wraps=original_set) as set_property:
            self.tick(4.0)
            self.assertEqual(set_property.call_count, 0)

    def test_disabling_retries_a_failed_normal_speed_write(self):
        self.play()
        self.tick(4.0)
        self.assertEqual(self.core.speed, 1.3)
        with patch.object(self.player, "_set", side_effect=RuntimeError("media switching")):
            self.player.set_live_catchup_enabled(False)
        self.assertTrue(self.catchup_timer_active())
        self.tick(4.0)
        self.assertEqual(self.core.speed, 1.0)
        self.assertFalse(self.catchup_timer_active())

    def test_stop_channel_switch_and_release_restore_speed_and_stop_timer(self):
        self.play()
        self.tick(4.0)
        self.assertEqual(self.core.speed, 1.3)
        self.player.stop()
        self.assertEqual(self.core.speed, 1.0)
        self.assertFalse(self.catchup_timer_active())

        self.play()
        self.tick(4.0)
        self.assertEqual(self.core.speed, 1.3)
        self.play("douyu")
        self.assertEqual(self.core.speed, 1.0)
        self.assertFalse(self.catchup_timer_active())

        self.play("app")
        self.tick(4.0)
        self.player.release()
        self.assertEqual(self.core.speed, 1.0)
        self.assertFalse(self.catchup_timer_active())

    def test_workspace_slowdown_and_player_lifecycle(self):
        self.player._live_rewind = True
        self.play("m3u")
        self.assertTrue(self.player.set_sync_slowdown(True))
        self.assertEqual(self.core.speed, .98)
        self.assertTrue(self.player.set_sync_slowdown(False))
        self.assertEqual(self.core.speed, 1.0)

        self.assertTrue(self.player.set_sync_slowdown(True))
        self.player._set_state("buffering")
        self.assertEqual(self.core.speed, 1.0)
        self.assertFalse(self.player.set_sync_slowdown(True))
        self.player._set_state("playing")
        with patch.object(self.player, "_set", side_effect=RuntimeError("switching media")):
            self.assertFalse(self.player.set_sync_slowdown(True))
        self.assertTrue(self.player.set_sync_slowdown(True))
        self.player.set_paused(True)
        self.assertEqual(self.core.speed, 1.0)
        self.assertFalse(self.player.set_sync_slowdown(True))
        self.player.set_paused(False)
        self.assertEqual(self.core.speed, 1.0)
        self.assertTrue(self.player.set_sync_slowdown(True))
        self.play("m3u", "https://cdn.example.test/other.ts")
        self.assertEqual(self.core.speed, 1.0)
        self.assertTrue(self.player.set_sync_slowdown(True))
        self.player.stop()
        self.assertEqual(self.core.speed, 1.0)
        self.assertFalse(self.player.set_sync_slowdown(True))
        self.play("m3u")
        self.assertTrue(self.player.set_sync_slowdown(True))
        self.player.release()
        self.assertEqual(self.core.speed, 1.0)
        self.assertFalse(self.player.set_sync_slowdown(True))

    def test_workspace_slowdown_preserves_wall_and_bilibili_catchup(self):
        self.play("m3u")
        self.assertFalse(self.player.set_sync_slowdown(True))
        self.assertEqual(self.core.speed, 1.0)
        self.player._live_rewind = True
        self.play()
        self.tick(4.0)
        for enabled in (True, False):
            self.assertFalse(self.player.set_sync_slowdown(enabled))
            self.assertEqual(self.core.speed, 1.3)


class BilibiliCatchupMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        room = {"room_id": "1001", "uname": "fixture", "live": True}
        with patch.object(PluginManager, "load"), patch.object(PluginManager, "catalog", return_value=[]), \
                patch("ddm.app.QTimer.singleShot"):
            self.window = MainWindow([room], [dict(room)], layout_id="1x1",
                state={"plugins_enabled": [], "settings": {"close_behavior": "exit"}})
        self.tile = self.window.wall.tiles[0]
        self.commands = []

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def catchup_action(self):
        menu = self.tile.build_menu()
        return next((action for action in menu.actions() if action.data() == "live_catchup"), None)

    def play(self):
        def bind(player):
            if player.player is None:
                player.player = fake_core(self.commands)

        with patch.object(TilePlayer, "bind", bind):
            self.window._play_on(self.tile, "https://cdn.example.test/live.flv", profile="app")
        player = self.window.players[self.tile]
        player._check()
        return player

    def test_menu_toggles_the_playing_stream_without_reloading(self):
        player = self.play()
        player._check_live_catchup()
        self.assertEqual(player.player.speed, 1.0)
        action = self.catchup_action()
        self.assertIsNotNone(action)
        self.assertTrue(action.isCheckable())
        self.assertFalse(action.isChecked())

        commands_before_toggle = list(self.commands)
        action.trigger()
        self.assertTrue(player._catchup_watch.isActive())
        player._check_live_catchup()
        self.assertEqual(player.player.speed, 1.3)
        action = self.catchup_action()
        self.assertTrue(action.isChecked())
        action.trigger()
        self.assertEqual(player.player.speed, 1.0)
        self.assertFalse(player._catchup_watch.isActive())
        self.assertEqual(self.commands, commands_before_toggle)

    def test_hover_button_and_menu_share_the_live_switch(self):
        player = self.play()
        button = self.tile.live_catchup_button
        self.tile.set_controls_visible(True)
        self.assertTrue(button.isVisibleTo(self.tile))
        self.assertFalse(button.isChecked())
        self.assertIn("关", button.text())

        commands_before_toggle = list(self.commands)
        button.click()
        self.assertTrue(self.catchup_action().isChecked())
        self.assertIn("开", button.text())
        player._check_live_catchup()
        self.assertEqual(player.player.speed, 1.3)

        self.catchup_action().trigger()
        self.assertFalse(button.isChecked())
        self.assertIn("关", button.text())
        self.assertEqual(player.player.speed, 1.0)
        self.assertFalse(player._catchup_watch.isActive())
        self.catchup_action().trigger()
        button.click()
        self.assertFalse(self.catchup_action().isChecked())
        self.assertFalse(player._catchup_watch.isActive())
        self.assertEqual(self.commands, commands_before_toggle)

    def test_hover_button_leaves_room_for_neighboring_controls_in_a_small_tile(self):
        self.tile.resize(*self.tile.WALL_MINIMUM)
        self.tile.set_controls_visible(True)
        self.tile.quality_button.setText("1080P · 60FPS")
        self.tile._layout_areas()
        button = self.tile.live_catchup_button
        self.assertTrue(button.isVisibleTo(self.tile))
        self.assertLess(button.geometry().right(), self.tile.quality_button.x())
        self.assertLess(self.tile.close_button.mapTo(self.tile, self.tile.close_button.rect().topRight()).x(),
                        self.tile.width())
        self.assertTrue(self.tile.controls.mask().contains(button.geometry().center()))
        self.tile.set_offline()
        self.assertTrue(button.isHidden())
        self.tile.set_live(True)
        self.assertFalse(button.isHidden())

    def test_session_choice_survives_refresh_quality_change_and_retry(self):
        self.catchup_action().trigger()

        def reconnect(tile):
            self.window._stop_tile(tile)
            self.play()

        with patch.object(self.window, "start_tile", side_effect=reconnect) as start:
            for restart in (lambda: self.tile.reloadRequested.emit(self.tile.room),
                            lambda: self.tile.set_quality(400),
                            lambda: self.window.playback_recovery.retry_now(self.tile)):
                start.reset_mock()
                restart()
                start.assert_called_once_with(self.tile)
                player = self.window.players[self.tile]
                player._check_live_catchup()
                self.assertEqual(player.player.speed, 1.3)
                self.assertTrue(self.catchup_action().isChecked())
                self.assertTrue(self.tile.live_catchup_button.isChecked())

    def test_session_choice_ends_at_offline_close_and_room_switch(self):
        for default in (False, True):
            self.window.settings["bili_live_catchup"] = default
            room = {"room_id": "1001", "uname": "fixture", "live": True}
            for end in ("offline", "close", "switch"):
                with self.subTest(default=default, end=end):
                    self.tile.set_room(room)
                    self.catchup_action().trigger()
                    self.assertEqual(self.catchup_action().isChecked(), not default)
                    if end == "offline":
                        self.window._offline_tile(self.tile)
                        self.assertFalse(self.catchup_action().isEnabled())
                        self.tile.set_live(True)
                    elif end == "close":
                        self.tile.closeRequested.emit(self.tile.room)
                        self.assertFalse(self.tile.room.get("room_id"))
                        self.tile.set_room(room)
                    else:
                        self.tile.set_room(dict(room, room_id="1002"))
                    self.assertEqual(self.catchup_action().isChecked(), default)
                    self.assertEqual(self.tile.live_catchup_button.isChecked(), default)
                    player = self.play()
                    self.assertEqual(player._live_catchup_enabled, default)
                    self.window._stop_tile(self.tile)

    def test_global_setting_applies_live_and_persists_without_the_right_click_choice(self):
        player = self.play()
        self.assertFalse(player._live_catchup_enabled)
        commands_before_save = list(self.commands)
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(config, "CONFIG_PATH", str(Path(directory) / "config.json")), \
                patch.dict(os.environ, {"DDM_NO_SAVE": ""}):
            self.window._remote_settings_saved({"settings": {"bili_live_catchup": True}})
            self.assertTrue(self.catchup_action().isChecked())
            self.assertTrue(player._live_catchup_enabled)
            self.assertTrue(self.tile.live_catchup_button.isChecked())
            self.tile.live_catchup_button.click()
            self.assertFalse(player._live_catchup_enabled)
            config.save(self.window.current_state(), raise_errors=True)
            saved = config.load()

        self.assertEqual(self.commands, commands_before_save)
        self.assertIs(saved["settings"]["bili_live_catchup"], True)
        rooms, wall = config.build_rooms(saved)
        with patch.object(PluginManager, "load"), patch.object(PluginManager, "catalog", return_value=[]), \
                patch("ddm.app.QTimer.singleShot"):
            reopened = MainWindow(rooms, wall, layout_id="1x1", state=saved)
        self.addCleanup(reopened.deleteLater)
        self.addCleanup(reopened.close)
        self.tile = reopened.wall.tiles[0]
        self.assertTrue(self.catchup_action().isChecked())
        self.assertTrue(self.tile.live_catchup_button.isChecked())

    def test_button_uses_the_updated_default_before_the_stream_resolves(self):
        self.assertFalse(self.window.players)
        self.window.settings["bili_live_catchup"] = True
        self.window.stream_playback.apply_live_catchup_default()
        self.assertTrue(self.tile.live_catchup_button.isChecked())
        self.tile.live_catchup_button.click()
        self.assertFalse(self.play()._live_catchup_enabled)

    def test_menu_item_is_exclusive_to_bilibili_rooms(self):
        self.assertIsNotNone(self.catchup_action())
        for room_id in ("douyu:1001", "youtube:channel", ""):
            with self.subTest(room_id=room_id):
                self.tile.set_room({"room_id": room_id, "live": bool(room_id)})
                self.assertIsNone(self.catchup_action())
                self.assertTrue(self.tile.live_catchup_button.isHidden())

    def test_independent_picture_in_picture_menu_controls_its_own_stream(self):
        parallel = ParallelPictureInPicture(self.window, self.window)
        pip_window = SimpleNamespace(track_tiles=lambda tiles: None, forget_tile=lambda tile: None)
        wall_tile = self.tile
        self.catchup_action().trigger()
        self.tile, = parallel.update(
            {"1001": wall_tile.room}, "1001", pip_window, wall_sources={}, move_wall_streams=False)
        try:
            player = self.play()
            player._check_live_catchup()
            self.assertEqual(player.player.speed, 1.0)
            self.assertFalse(self.catchup_action().isChecked())
            self.catchup_action().trigger()
            player._check_live_catchup()
            self.assertEqual(player.player.speed, 1.3)
            self.tile = wall_tile
            self.assertTrue(self.catchup_action().isChecked())
            self.assertNotIn(wall_tile, self.window.players)
        finally:
            parallel.close(pip_window)

    def test_moved_picture_in_picture_keeps_the_same_catchup_choice_on_return(self):
        parallel = ParallelPictureInPicture(self.window, self.window)
        pip_window = SimpleNamespace(track_tiles=lambda tiles: None, forget_tile=lambda tile: None)
        wall_tile = self.tile
        self.window.settings["bili_live_catchup"] = True
        self.catchup_action().trigger()
        self.tile, = parallel.update(
            {"1001": wall_tile.room}, "1001", pip_window,
            wall_sources={"1001": wall_tile}, move_wall_streams=True)
        try:
            self.assertIs(self.tile, wall_tile)
            self.assertFalse(self.catchup_action().isChecked())
            player = self.play()
            self.assertFalse(player._catchup_watch.isActive())
            self.catchup_action().trigger()
            player._check_live_catchup()
            self.assertEqual(player.player.speed, 1.3)
        finally:
            with patch("ddm.pip_parallel.QTimer.singleShot"):
                parallel.close(pip_window)
        self.assertIs(self.window.wall.tiles[0], wall_tile)
        self.assertTrue(self.catchup_action().isChecked())
        player = self.play()
        player._check_live_catchup()
        self.assertEqual(player.player.speed, 1.3)


if __name__ == "__main__":
    unittest.main()
