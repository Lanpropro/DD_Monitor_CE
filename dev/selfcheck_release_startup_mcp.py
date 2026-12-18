"""Regression checks for the external packaged window timing probe."""
from datetime import datetime
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.host_mcp import release_startup as probe


class ReleaseStartupTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.program = self.root / 'work' / 'release-builds' / 'v1.1.1' / probe.DISPLAY_NAME
        (self.program / '_internal').mkdir(parents=True)
        self.exe = self.program / (probe.DISPLAY_NAME + '.exe')
        self.exe.touch()
        self.manifest = self.program / 'ddm-build.json'
        self.manifest.write_text(json.dumps(
            {'platform': 'windows-x64', 'update_protocol': 1, 'version': '1.1.1'}), encoding='utf-8')

    def test_only_named_local_release_can_launch(self):
        self.assertEqual(probe.release_program(self.root, 'v1.1.1')[0], self.exe)
        tree = self.root / 'work' / 'source'
        tree.mkdir()
        (tree / '.git').touch()
        self.assertEqual(probe.release_program(tree, 'v1.1.1')[0], self.exe)
        for name in ('../outside', str(self.exe), 'missing', '..', 'v1.1.1/extra'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                probe.release_program(self.root, name)

    def test_versions_without_data_location_support_never_launch(self):
        metadata = {'platform': 'windows-x64', 'update_protocol': 1, 'version': '0.5.2'}
        with patch.object(probe.subprocess, 'Popen') as launch:
            for extra in ({}, {'diagnostics_protocol': 1}):
                self.manifest.write_text(json.dumps(metadata | extra), encoding='utf-8')
                with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, '0.6'):
                    probe.measure(self.root, 'v1.1.1')
            launch.assert_not_called()
        self.manifest.write_text(json.dumps(metadata | {'version': '0.6'}), encoding='utf-8')
        self.assertEqual(probe.release_program(self.root, 'v1.1.1')[0], self.exe)

    def test_private_profile_uses_release_data_mapping(self):
        from ddm.data_paths import resolve
        with patch.dict(os.environ, {'DDM_NO_SAVE': '1', 'QT_QPA_PLATFORM': 'offscreen'}):
            env, logs = probe.sample_environment(self.program, self.root / 'sample')
        self.assertNotIn('DDM_NO_SAVE', env)
        self.assertNotIn('QT_QPA_PLATFORM', env)
        data, error = resolve(self.program, Path(env['LOCALAPPDATA']) / 'DDMonitorCE')
        self.assertEqual(error, '')
        self.assertEqual(data, logs.parent)
        state = json.loads((data / 'utils/config.json').read_text(encoding='utf-8'))
        self.assertIs(state['user_notice_accepted'], True)
        self.assertFalse((self.program / 'utils').exists())

    def test_same_run_timestamp_and_application_phases(self):
        logs = self.root / 'logs'
        logs.mkdir()
        (logs / 'ddm-2026-12-04.log').write_text(
            '2026-12-04 10:00:01,500 INFO ddm.output: [启动] 日志已开启\n'
            '2026-12-04 10:00:05,000 INFO ddm.output: [启动] 配置加载 50 ms | '
            '房间占位 30 ms | 界面构建 700 ms | 窗口显示 1000 ms\n', encoding='utf-8')
        self.assertEqual(probe.log_timings(logs, datetime(2026, 12, 4, 10).timestamp()), {
            'launch_to_log_ms': 1500, 'config_ms': 50, 'rooms_ms': 30, 'ui_build_ms': 700,
            'main_to_show_ms': 1000, 'launch_to_main_estimate_ms': 4000})

    def test_early_exit_is_not_a_visible_window_or_a_cleanup_target(self):
        with patch.object(probe.subprocess, 'Popen') as launch, patch.object(probe, 'visible_windows') as windows:
            proc = launch.return_value
            proc.poll.return_value = proc.returncode = 0
            result = probe.measure(self.root, 'v1.1.1')
            self.assertEqual(result['status'], 'exited_before_main_window')
            windows.assert_not_called()
            proc.terminate.assert_not_called()

    def test_notice_is_reported_without_accepting_it(self):
        with patch.object(probe.subprocess, 'Popen') as launch, patch.object(
                probe, 'visible_windows', return_value={'用户须知 · ' + probe.DISPLAY_NAME: 123}) as windows:
            proc = launch.return_value
            proc.poll.return_value = None
            result = probe.measure(self.root, 'v1.1.1')
            self.assertEqual(result['status'], 'dialog')
            windows.assert_called_once_with(proc.pid)
            proc.terminate.assert_called_once()


if __name__ == '__main__':
    unittest.main()
