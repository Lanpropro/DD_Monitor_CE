"""Platform contract checks with synthetic credentials and no external writes."""
import base64
from pathlib import Path
import subprocess
import os
import tempfile
import sys
import types
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ddm.platforms import runtime
from ddm.platforms.macos_awake import ScreenAwake


class PlatformTests(unittest.TestCase):
    def test_mac_launcher_handles_spaced_paths_arguments_and_exit_codes(self):
        with tempfile.TemporaryDirectory(prefix='DDM Mac 启动 ') as directory:
            root = Path(directory)
            (root / '.venv/bin').mkdir(parents=True)
            script = root / 'run.command'
            script.write_text((Path(__file__).resolve().parents[1] / 'run.command').read_text())
            python = root / '.venv/bin/python'
            python.write_text('''#!/bin/bash
if [[ $1 == - ]]; then
    cat >/dev/null
    exit "${DDM_FIXTURE_PREFLIGHT_CODE:-0}"
fi
printf '%s\\n' "$@" > "$DDM_FIXTURE_TRACE"
exit 7
''')
            python.chmod(0o755)
            trace = root / 'args.txt'
            env = dict(os.environ, DDM_FIXTURE_TRACE=str(trace))
            result = subprocess.run(['bash', str(script), 'a b', '中文'], env=env, capture_output=True)
            self.assertEqual(result.returncode, 7, result.stderr)
            self.assertEqual(trace.read_text().splitlines(), ['main.py', 'a b', '中文'])
            result = subprocess.run(['bash', str(script), '--check'], env=env, capture_output=True)
            self.assertEqual(result.returncode, 0)
            trace.unlink()
            env['DDM_FIXTURE_PREFLIGHT_CODE'] = '9'
            result = subprocess.run(['bash', str(script)], env=env, capture_output=True)
            self.assertEqual(result.returncode, 9)
            self.assertFalse(trace.exists(), 'Preflight failure must prevent application launch')

    def test_macos_mpv_uses_observed_properties_and_async_writes(self):
        try:
            from ddm.platforms.macos_mpv import MacMpv
            import mpv
        except (ImportError, OSError):
            self.skipTest('libmpv unavailable')
        with patch.object(mpv, 'MPV') as create, patch.object(mpv, '_mpv_set_property_async') as write:
            adapter = MacMpv(vo='gpu')
            core = create.return_value
            self.assertIsNone(adapter.volume)
            core.observe_property.assert_called_once()
            name, callback = core.observe_property.call_args.args
            callback(name, 37)
            self.assertEqual(adapter.volume, 37)
            self.assertEqual(core.observe_property.call_count, 1)
            adapter.mute = True
            self.assertEqual(write.call_args.args[2], b'mute')
            adapter.http_header_fields = ['Referer: https://example.test/']
            self.assertEqual(write.call_args.args[3], mpv.MpvFormat.NODE)
            adapter.command('stop')
            core.command_async.assert_called_once_with('stop')
            adapter._closed = True
            self.assertIsNone(adapter.volume)

    def test_macos_mpv_shutdown_services_gui_events(self):
        try:
            from ddm.platforms.macos_mpv import MacMpv
            import mpv
            from PySide6.QtCore import QTimer
            from PySide6.QtWidgets import QApplication
        except (ImportError, OSError):
            self.skipTest('Qt/libmpv unavailable')
        import threading
        app = QApplication.instance() or QApplication([])
        ready = threading.Event()
        with patch.object(mpv, 'MPV') as create:
            create.return_value.terminate.side_effect = lambda: ready.wait(2)
            adapter = MacMpv()
            QTimer.singleShot(20, ready.set)
            adapter.terminate()
            self.assertTrue(ready.is_set(), 'Shutdown blocked the GUI event loop')
            adapter.terminate()
            create.return_value.terminate.assert_called_once()

    def test_numeric_locale_is_restored_after_qt_for_version_and_playback(self):
        import locale
        from PySide6.QtWidgets import QApplication
        from ddm.player import TilePlayer
        from ddm.platforms.player_backend import create_mpv
        app = QApplication.instance() or QApplication([])
        previous = locale.setlocale(locale.LC_NUMERIC)
        original_version = TilePlayer._version
        try:
            selected = None
            for candidate in ('de_DE.UTF-8', 'fr_FR.UTF-8', 'de_DE', 'fr_FR'):
                try:
                    locale.setlocale(locale.LC_NUMERIC, candidate)
                    if locale.localeconv()['decimal_point'] == ',':
                        selected = candidate
                        break
                except locale.Error:
                    pass
            if selected is None:
                self.skipTest('No decimal-comma locale installed')
            TilePlayer._version = '?'
            self.assertTrue(TilePlayer.backend_version())
            self.assertEqual(locale.localeconv()['decimal_point'], '.')
            locale.setlocale(locale.LC_NUMERIC, selected)
            core = create_mpv(vo='null', ao='null', config=False, load_scripts=False)
            try:
                self.assertEqual(locale.localeconv()['decimal_point'], '.')
            finally:
                core.terminate()
        finally:
            TilePlayer._version = original_version
            locale.setlocale(locale.LC_NUMERIC, previous)

    def test_network_context_keeps_tls_validation_and_has_public_roots(self):
        import ssl
        from ddm.platforms.network import tls_context
        context = tls_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertGreater(context.cert_store_stats()['x509_ca'], 0)

    def test_posix_log_clear_retains_busy_or_uninspectable_files(self):
        from ddm.platforms.files import delete_inactive_log
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'historical.log'
            path.write_text('synthetic log')
            for code, output, error in ((0, b'123', b''), (2, b'', b'denied')):
                with patch('ddm.platforms.files.subprocess.run', return_value=types.SimpleNamespace(
                        returncode=code, stdout=output, stderr=error)):
                    with self.assertRaises(OSError):
                        delete_inactive_log(path)
                    self.assertTrue(path.exists())
            with patch('ddm.platforms.files.subprocess.run', return_value=types.SimpleNamespace(
                    returncode=1, stdout=b'', stderr=b'')):
                delete_inactive_log(path)
            self.assertFalse(path.exists())

    def test_windows_policy_preserves_existing_backends(self):
        with patch.object(sys, 'platform', 'win32'):
            self.assertEqual(runtime.playback_options(), dict(vo='gpu', gpu_api='d3d11', gpu_context='d3d11', ao='wasapi'))
            self.assertEqual([mode for _, mode in runtime.decode_modes()], ['auto', 'd3d11va-copy', 'none', 'd3d11va', 'dxva2'])
            self.assertTrue(runtime.native_app_updates_supported())

    def test_macos_policy_does_not_leak_windows_options(self):
        with patch.object(sys, 'platform', 'darwin'):
            self.assertEqual(runtime.playback_options()['ao'], 'coreaudio')
            self.assertEqual(runtime.playback_options(True)['ao'], 'null')
            self.assertEqual(runtime.playback_options()['gpu_context'], 'macvk')
            self.assertEqual(runtime.playback_options()['macos_render_timer'], 'system')
            self.assertEqual([mode for _, mode in runtime.decode_modes()], ['auto', 'videotoolbox-copy', 'none', 'videotoolbox'])
            self.assertFalse(runtime.native_app_updates_supported())
            self.assertEqual(runtime.user_data_home(), Path.home() / 'Library/Application Support/DDMonitorCE')

    def test_caffeinate_is_idempotent_and_reaped(self):
        process = Mock()
        process.poll.return_value = None
        with patch('ddm.platforms.macos_awake.subprocess.Popen', return_value=process) as launch:
            awake = ScreenAwake()
            awake.set_enabled(True)
            awake.set_enabled(True)
            self.assertEqual(launch.call_count, 1)
            self.assertEqual(launch.call_args.args[0][:3], ['/usr/bin/caffeinate', '-di', '-w'])
            awake.set_enabled(False)
            awake.set_enabled(False)
            process.terminate.assert_called_once()
            process.wait.assert_called_once_with(timeout=2)

    def test_caffeinate_recovers_from_dead_child_and_forces_stuck_child(self):
        process = Mock()
        process.poll.return_value = 1
        with patch('ddm.platforms.macos_awake.subprocess.Popen', return_value=process) as launch:
            awake = ScreenAwake()
            awake.set_enabled(True)
            awake.set_enabled(True)
            self.assertEqual(launch.call_count, 2)
            process.poll.return_value = None
            process.wait.side_effect = [subprocess.TimeoutExpired('caffeinate', 2), 0]
            awake.set_enabled(False)
            process.kill.assert_called_once()

    def test_macos_credential_roundtrip_and_tamper_rejection(self):
        try:
            from Crypto.Cipher import AES
        except ImportError:
            self.skipTest('pycryptodome unavailable')
        from ddm.platforms.credentials import crypt
        keychain = Mock()
        keychain.get_password.return_value = base64.b64encode(b'x' * 32).decode()
        module = types.ModuleType('keyring.backends.macOS')
        module.Keyring = Mock(return_value=keychain)
        with patch.dict(sys.modules, {'keyring.backends.macOS': module}), patch.object(sys, 'platform', 'darwin'):
            encrypted = crypt(b'synthetic-cookie')
            self.assertNotIn(b'synthetic-cookie', encrypted)
            self.assertEqual(crypt(encrypted, decrypt=True), b'synthetic-cookie')
            with self.assertRaises(ValueError):
                crypt(encrypted[:-1] + bytes([encrypted[-1] ^ 1]), decrypt=True)
            keychain.get_password.return_value = None
            with self.assertRaises(RuntimeError):
                crypt(encrypted, decrypt=True)
            keychain.set_password.assert_not_called()
            crypt(b'new-account')
            keychain.set_password.assert_called_once()

    def test_macos_browser_search_includes_user_applications(self):
        from ddm.platforms.browser import find_browser
        wanted = Path.home() / 'Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
        with patch.object(sys, 'platform', 'darwin'), patch.object(Path, 'is_file', lambda path: path == wanted):
            self.assertEqual(find_browser(), str(wanted))

    def test_mac_update_reads_source_release_without_windows_manifest(self):
        from ddm.app_release_api import app_release
        from ddm import online
        client = Mock()
        with patch.object(sys, 'platform', 'darwin'), \
                patch.object(online, 'releases', return_value=[
                    {'tag_name': 'v1.1.4', 'body': 'Source notes', 'assets': [{'name': 'windows.exe'}]},
                    {'tag_name': 'v9.0', 'draft': True},
                    {'tag_name': 'v8.0', 'prerelease': True}]), \
                patch.object(online, 'latest_manifest') as manifest:
            offer = app_release(client, '1.1.3')
            self.assertEqual(offer['version'], '1.1.4')
            self.assertTrue(offer['source_only'])
            self.assertNotIn('sha256', offer)
            self.assertNotIn('url', offer)
            self.assertIsNone(app_release(client, '1.1.4'))
            manifest.assert_not_called()
        client.get.assert_not_called()

    def test_macos_decoder_settings_reject_imported_windows_modes(self):
        from ddm import config
        if sys.platform != 'darwin':
            self.skipTest('macOS policy test')
        self.assertEqual(config.codec_settings({'decode_mode': 'd3d11va'})['decode_mode'], 'auto')
        self.assertEqual(config.codec_settings({'decode_mode': 'videotoolbox'})['decode_mode'], 'videotoolbox')

    def test_mac_gui_defaults_are_process_local_and_preserve_existing_arguments(self):
        defaults = Mock()
        defaults.volatileDomainForName_.return_value = {'keep': 'fixture'}
        foundation = types.SimpleNamespace(NSArgumentDomain='arguments', NSUserDefaults=Mock())
        foundation.NSUserDefaults.standardUserDefaults.return_value = defaults
        with patch.object(sys, 'platform', 'darwin'), patch.dict(sys.modules, Foundation=foundation):
            runtime.prepare_gui_runtime()
        defaults.setVolatileDomain_forName_.assert_called_once_with(
            {'keep': 'fixture', 'ApplePersistenceIgnoreState': True, 'NSQuitAlwaysKeepsWindows': False}, 'arguments')
        defaults.setBool_forKey_.assert_not_called()

    def test_mac_reveals_output_file_in_finder(self):
        from ddm.platforms import files
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '中文 output.png'
            path.touch()
            with patch.object(sys, 'platform', 'darwin'), patch.object(files.subprocess, 'Popen') as launch:
                files.reveal_file(path)
            launch.assert_called_once_with(['/usr/bin/open', '-R', str(path.absolute())])

    def test_qt_window_fallback_never_imports_windows_backend(self):
        try:
            from PySide6.QtWidgets import QApplication, QWidget
        except ImportError:
            self.skipTest('PySide6 unavailable')
        from ddm import window_fullscreen
        app = QApplication.instance() or QApplication([])
        widget = QWidget()
        with patch.object(sys, 'platform', 'darwin'):
            self.assertTrue(window_fullscreen.client_size_matches(widget))
            self.assertIsNone(window_fullscreen.key_message_age_ms(5, 8))
            self.assertIsNone(window_fullscreen.key_message_point(widget, 1))
            self.assertFalse(window_fullscreen.raise_below_native_windows(widget, []))
            self.assertTrue(window_fullscreen.caption_snapshot(widget).isNull())
            self.assertIsInstance(window_fullscreen.keyboard_tick_ms(), int)
            window_fullscreen.sync_titlebar(widget)
        widget.close()


if __name__ == '__main__':
    unittest.main()
