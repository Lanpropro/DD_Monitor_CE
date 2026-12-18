"""检查分类入口、失败退出码、隔离进程、超时和工具目录；不启动 Qt 或联网。"""
import ast
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dev import run_checks as runner
from dev.checks import bootstrap
from dev.checks.widget_cases import run_widget_cases
from ddm import check_diagnostics


class CheckRunnerTests(unittest.TestCase):
    def test_native_pip_lifecycle_checks_are_not_run_with_offscreen_backend(self):
        suites = runner.load_suites()
        workflow = (runner.ROOT / '.github/workflows/repository-checks.yml').read_text(encoding='utf-8')
        for name, timeout in (('selfcheck_picture_in_picture', 180), ('selfcheck_pip_picker', 240)):
            self.assertIn(name, suites['native']['scripts'])
            self.assertNotIn(name, suites['smoke']['scripts'])
            self.assertNotIn(name, suites['offline']['scripts'])
            self.assertIn(f'--script {name} --timeout {timeout}', workflow)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows CMD exit status')
    def test_memory_entry_preserves_negative_native_exit_status(self):
        entry = (runner.ROOT / 'run.cmd').read_text(encoding='utf-8-sig').split(':nativeMemoryCheck\n', 1)[1].split(':diagnosticsCheck', 1)[0]
        checks = [line for line in entry.splitlines() if line.startswith('if ')]
        self.assertEqual(len(checks), 5)
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / 'exit-status.cmd'
            for code in (7, -1073741819):
                for check in checks:
                    script.write_text('@echo off\ncmd /d /c exit /b ' + str(code) + '\n' + check + '\nexit /b 0\n')
                    result = subprocess.run(['cmd', '/d', '/c', str(script)], capture_output=True, timeout=10)
                    self.assertEqual(result.returncode & 0xffffffff, code & 0xffffffff)

    def test_native_stack_capture_default_disable_and_load_errors(self):
        with patch.dict(os.environ, {'DDM_CHECK_NATIVE_CAPTURE': '0'}, clear=True):
            self.assertIsNone(bootstrap.install_native_stack())
        if sys.platform == 'win32':
            with patch.dict(os.environ, {}, clear=True), patch.object(check_diagnostics, '_stack', None), \
                    patch.object(check_diagnostics.ctypes, 'CDLL') as load, \
                    patch.object(Path, 'is_file', return_value=True):
                self.assertIs(bootstrap.install_native_stack(), load.return_value)
                load.assert_called_once_with(str(check_diagnostics.DEFAULT_NATIVE_STACK.resolve()))
            with patch.dict(os.environ, {'DDM_CHECK_NATIVE_STACK_DLL': 'missing-native-capture.dll'}):
                with self.assertRaises(OSError):
                    bootstrap.install_native_stack()

    @unittest.skipUnless(sys.platform == 'win32' and check_diagnostics.DEFAULT_NATIVE_STACK.is_file(),
                         'Requires the optional Windows x64 native capture helper')
    def test_native_stack_capture_preserves_exception_and_exit_code(self):
        # Raise a synthetic first-chance AV which ctypes normally reports as
        # OSError. Both runs must keep that behavior and the intentional exit 23.
        source = '''
import ctypes, sys
parameters = (ctypes.c_size_t * 2)(0, 1)
try:
    ctypes.windll.kernel32.RaiseException(0xC0000005, 0, 2, parameters)
except OSError:
    print('ORIGINAL_EXCEPTION_REACHED_CALLER', flush=True)
    sys.exit(23)
sys.exit(99)
'''
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / 'exception_case.py'
            script.write_text(source, encoding='utf-8')
            command = [sys.executable, '-u', str(Path(bootstrap.__file__)), str(script)]
            env = dict(os.environ)
            env.pop('DDM_CHECK_NATIVE_STACK_DLL', None)
            env['DDM_CHECK_NATIVE_CAPTURE'] = '0'
            baseline = subprocess.run(command, env=env, capture_output=True, timeout=30)
            env['DDM_CHECK_NATIVE_CAPTURE'] = '1'
            env['DDM_CHECK_MODE'] = 'offline'
            env['DDM_CHECK_EVIDENCE_DIR'] = directory
            captured = subprocess.run(command, env=env, capture_output=True, timeout=30)
        self.assertEqual(baseline.returncode, 23, baseline.stderr.decode(errors='replace'))
        self.assertEqual(captured.returncode, baseline.returncode, captured.stderr.decode(errors='replace'))
        self.assertEqual(captured.stdout, baseline.stdout)
        self.assertIn(b'ORIGINAL_EXCEPTION_REACHED_CALLER', captured.stdout)
        self.assertNotIn(b'NATIVE_ACCESS_VIOLATION', baseline.stderr)
        self.assertIn(b'NATIVE_ACCESS_VIOLATION', captured.stderr)
        self.assertIn(b'kernelbase.dll+', captured.stderr.lower())
        self.assertIn(b'python312.dll+', captured.stderr.lower())

    def test_check_evidence_tracks_failure_without_arguments_or_messages(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            script = directory / 'failure.py'
            script.write_text("raise ValueError('PRIVATE_MESSAGE')\n", encoding='utf-8')
            env = dict(os.environ, DDM_CHECK_MODE='offline', DDM_CHECK_NATIVE_CAPTURE='1',
                       DDM_CHECK_EVIDENCE_DIR=temp)
            result = subprocess.run([sys.executable, str(runner.BOOTSTRAP), str(script),
                                     'PRIVATE_ARGUMENT', 'Cases.test_failure'],
                                    env=env, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 1, result.stderr)
            content = next(directory.glob('check-process-*.jsonl')).read_text(encoding='utf-8')
            rows = [json.loads(line) for line in content.splitlines()]
            self.assertEqual(rows[0]['cases'], ['Cases.test_failure'])
            self.assertEqual(rows[0]['script'], 'failure.py')
            self.assertIn('script.exit', [row['stage'] for row in rows])
            self.assertIn('cleanup.end', [row['stage'] for row in rows])
            self.assertEqual(rows[-1]['stage'], 'atexit')
            self.assertNotIn('PRIVATE', content)
            self.assertEqual(list(directory.glob('native-crash-*.json')), [])

    @unittest.skipUnless(sys.platform == 'win32' and
                         (runner.ROOT / 'work/native-diagnostics/DDMonitorNativeCapture.dll').is_file(),
                         'Requires Windows native diagnostics binaries')
    def test_fatal_check_capture_keeps_exit_code_pid_and_optional_dump(self):
        # A deliberately invalid thread entry is outside ctypes' SEH boundary.
        # This validates evidence plumbing, not the intermittent Qt failure.
        source = '''
import ctypes
k = ctypes.windll.kernel32
k.GetErrorMode.restype = ctypes.c_uint
k.SetErrorMode(k.GetErrorMode() | 2)
k.CreateThread.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
                          ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
k.CreateThread.restype = ctypes.c_void_p
k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
thread = k.CreateThread(None, 0, 0x3bb, None, 0, None)
assert thread
k.WaitForSingleObject(thread, 10000)
'''
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            script = directory / 'fatal.py'
            script.write_text(source, encoding='utf-8')
            for mode in ('disabled', 'text', 'dump'):
                output = directory / mode
                env = dict(os.environ, DDM_CHECK_MODE='offline',
                           DDM_CHECK_NATIVE_CAPTURE='0' if mode == 'disabled' else '1',
                           DDM_CHECK_EVIDENCE_DIR=str(output),
                           DDM_CHECK_MINIDUMP='1' if mode == 'dump' else '0')
                env.pop('DDM_CHECK_NATIVE_STACK_DLL', None)
                process = subprocess.Popen([sys.executable, str(runner.BOOTSTRAP), str(script)],
                                           env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                stdout, stderr = process.communicate(timeout=30)
                self.assertEqual(process.returncode & 0xffffffff, 0xc0000005, stderr)
                if mode == 'disabled':
                    self.assertFalse(output.exists())
                    continue
                report = json.loads(next(output.glob('native-crash-*.json')).read_text())
                self.assertEqual(report['access_type'], 'execute')
                self.assertEqual(int(report['access_address'], 16), 0x3bb)
                rows = [json.loads(line) for line in (output / f"check-process-{report['pid']}.jsonl").read_text().splitlines()]
                # Windows venv's python.exe may be a redirector parent process.
                self.assertIn(process.pid, (rows[0]['pid'], rows[0]['parent_pid']))
                self.assertEqual(rows[-1]['stage'], 'script.begin')
                self.assertEqual(report['dump_saved'], mode == 'dump', report)
                dumps = list(output.glob('*.dmp'))
                self.assertEqual(len(dumps), int(mode == 'dump'))
                if dumps:
                    self.assertEqual(dumps[0].read_bytes()[:4], b'MDMP')

    def test_widget_case_processes_keep_all_cases_and_propagate_failure(self):
        class Cases(unittest.TestCase):
            def test_first(self):
                pass
            def test_second(self):
                pass

        class Passing(unittest.TestCase):
            def test_ok(self):
                pass

        source = '''
import sys, unittest
if '--native' in sys.argv:
    print('NATIVE flag forwarded', flush=True)
    sys.argv.remove('--native')
class Cases(unittest.TestCase):
    def test_first(self):
        print('FIRST executed', flush=True)
        self.fail('intentional child failure')
    def test_second(self):
        print('SECOND executed', flush=True)
class Passing(unittest.TestCase):
    def test_ok(self):
        pass
if __name__ == '__main__':
    unittest.main(verbosity=2)
'''
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / 'cases.py'
            script.write_text(source, encoding='utf-8')
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = run_widget_cases(Cases, script)
            self.assertEqual(result, 1)
            self.assertIn('FIRST executed', output.getvalue())
            self.assertIn('SECOND executed', output.getvalue())
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(run_widget_cases(Passing, script), 0)
            native_output = io.StringIO()
            with contextlib.redirect_stdout(native_output):
                self.assertEqual(run_widget_cases(Passing, script, ('--native',)), 0)
            self.assertIn('NATIVE flag forwarded', native_output.getvalue())

    def test_widget_case_timeout_is_a_failure(self):
        class Timed(unittest.TestCase):
            def test_timeout(self):
                pass

        error = subprocess.TimeoutExpired('fixture', 60, output=b'partial diagnostic')
        output = io.StringIO()
        with patch('dev.checks.widget_cases.subprocess.run', side_effect=error), \
                contextlib.redirect_stdout(output):
            self.assertEqual(run_widget_cases(Timed, 'fixture.py'), 1)
        self.assertIn('partial diagnostic', output.getvalue())
        self.assertIn('TIMEOUT', output.getvalue())

    def test_catalog_has_explicit_modes_and_a_dependency_free_default(self):
        suites = runner.load_suites()
        self.assertEqual(set(suites), {'repository', 'smoke', 'regression', 'offline', 'native', 'live'})
        self.assertEqual(suites['repository']['scripts'], [
            'selfcheck_repository_files', 'selfcheck_project_workflow',
            'selfcheck_repository_map', 'selfcheck_check_runner',
            'selfcheck_readme', 'selfcheck_appearance_design',
            'selfcheck_customization_plan', 'selfcheck_documents'])
        for name in suites['repository']['scripts']:
            source = (runner.ROOT / 'dev' / (name + '.py')).read_text(encoding='utf-8')
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Import):
                    self.assertTrue(all(not item.name.startswith('PySide6') for item in node.names))
                elif isinstance(node, ast.ImportFrom):
                    self.assertFalse((node.module or '').startswith('PySide6'))

    def test_registered_checks_do_not_force_successful_process_exit(self):
        scripts = {name for suite in runner.load_suites().values() for name in suite['scripts']}
        for script in sorted(scripts):
            with self.subTest(script=script):
                tree = ast.parse((runner.ROOT / 'dev' / (script + '.py')).read_text(encoding='utf-8-sig'))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                        self.assertNotEqual(ast.unparse(node.func), 'os._exit', script)

    def test_smoke_covers_core_areas_with_offline_isolation(self):
        suite = runner.load_suites()['smoke']
        self.assertEqual(suite['mode'], 'offline')
        core = set(suite['scripts'])
        full = set(runner.load_suites()['regression']['scripts'])
        self.assertTrue({'selfcheck_stream_playback', 'selfcheck_window_layout',
                         'selfcheck_plugin_contract', 'selfcheck_general_settings'} <= core < full)
        self.assertLessEqual(len(core), 12)
        self.assertTrue({'selfcheck_main_notices', 'selfcheck_startup_scroll_diagnostics',
                         'selfcheck_appearance_options', 'selfcheck_pane_danmaku',
                         'selfcheck_signed_plugin_catalog'} <= full - core)
        self.assertEqual(runner.load_suites()['regression']['mode'], 'offline')

    def test_changed_scope_and_combined_suites(self):
        suites = runner.load_suites()
        def plan(*args):
            with contextlib.redirect_stdout(io.StringIO()) as output, patch.object(runner, 'run_script') as run:
                self.assertEqual(runner.main([*args, '--plan']), 0)
                run.assert_not_called()
                return json.loads(output.getvalue())
        with patch.object(runner, 'changed_paths', return_value=['docs/guide.md']):
            self.assertEqual(plan('--changed', 'base')['scripts'], [])
        with patch.object(runner, 'changed_paths', return_value=['ddm/bili_viewing.py', 'ddm/system_tray.py']):
            result = plan('--changed', 'base', '--suite', 'smoke')
            self.assertIn('selfcheck_system_tray', result['scripts'])
            self.assertEqual(result['scripts'].count('selfcheck_bili_viewing'), 1)
            self.assertNotIn('selfcheck_pane_danmaku', result['scripts'])
            self.assertFalse(result['native'])
        result = plan('--suite', 'smoke', '--suite', 'regression', '--suite', 'offline')
        expected = set(suites['offline']['scripts']) | set(suites['regression']['scripts'])
        self.assertCountEqual(result['scripts'], expected)
        for paths in (['dev/run_checks.py'], ['unknown.py'], ['ddm/app.py'], ['.github/workflows/repository-checks.yml']):
            with patch.object(runner, 'changed_paths', return_value=paths):
                result = plan('--changed', 'base')
                self.assertTrue(result['native'])
                self.assertEqual(result['scripts'], suites['regression']['scripts'])

    def test_changed_paths_include_working_tree_and_both_sides_of_renames(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def git(*args):
                subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)

            git('init', '-q')
            (root / 'old.py').write_text('pass')
            (root / 'edit.py').write_text('pass')
            git('add', 'old.py', 'edit.py')
            git('-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                '-c', 'commit.gpgSign=false', 'commit', '-qm', 'base')
            git('mv', 'old.py', 'new.md')
            (root / 'edit.py').write_text('changed')
            (root / 'new file.py').write_text('new')
            self.assertCountEqual(runner.changed_paths(root, 'HEAD'),
                                  ['old.py', 'new.md', 'edit.py', 'new file.py'])

    def test_selection_rules_reference_only_registered_offline_checks(self):
        from dev.checks.selection import AREAS, select_checks
        suites = runner.load_suites()
        for prefixes, checks, native in AREAS:
            for prefix in prefixes.split():
                result, windows = select_checks(suites, ['ddm/' + prefix + '_fixture.py'])
                self.assertTrue({'selfcheck_' + s for s in checks.split()} <= set(result))
                self.assertEqual(native, windows)
        result, _ = select_checks(suites, ['ddm/recording.py', 'requirements.txt'])
        self.assertIn('selfcheck_recording_service', result)
        self.assertTrue(set(suites['regression']['scripts']) <= set(result))

    def test_changed_tests_respect_isolation(self):
        with patch.object(runner, 'changed_paths', return_value=[
                'dev/selfcheck_video_danmaku.py', 'dev/selfcheck_pip_picker.py']), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(runner.main(['--changed', 'base', '--plan']), 0)
            result = json.loads(output.getvalue())
            self.assertTrue(result['native'])
            self.assertIn('selfcheck_video_danmaku', result['scripts'])
            self.assertNotIn('selfcheck_pip_picker', result['scripts'])

    def test_shared_scripts_require_the_same_isolation_mode(self):
        with tempfile.TemporaryDirectory() as temp:
            catalog = Path(temp) / 'suites.json'
            suites = {'a': {'mode': 'offline', 'scripts': ['selfcheck_bili_plugin_boundary']},
                      'b': {'mode': 'offline', 'scripts': ['selfcheck_bili_plugin_boundary']}}
            with patch.object(runner, 'CATALOG', catalog):
                catalog.write_text(json.dumps(suites), encoding='utf-8')
                self.assertEqual(len(runner.load_suites()), 2)
                suites['b']['mode'] = 'live'
                catalog.write_text(json.dumps(suites), encoding='utf-8')
                with self.assertRaises(ValueError):
                    runner.load_suites()
                suites['b'] = {'mode': 'offline', 'scripts': ['selfcheck_bili_plugin_boundary'] * 2}
                catalog.write_text(json.dumps(suites), encoding='utf-8')
                with self.assertRaises(ValueError):
                    runner.load_suites()

    def test_contribution_matrix_uses_registered_or_existing_checks(self):
        source = (runner.ROOT / 'CONTRIBUTING.md').read_text(encoding='utf-8')
        matrix = source.split('### 改动区域 → 必跑测试', 1)[1].split('## 本机资料与发布', 1)[0]
        registered = {script for suite in runner.load_suites().values() for script in suite['scripts']}
        for script in re.findall(r'--script\s+(\w+)', matrix):
            self.assertIn(script, registered)
        for script in re.findall(r'python dev/(\w+\.py)', matrix):
            self.assertTrue((runner.ROOT / 'dev' / script).is_file(), script)
        for area in ('设置', '通知', '布局', '弹幕', '插件', '录制', '播放器'):
            self.assertIn('| ' + area, matrix)

    def test_offline_network_guard_allows_only_loopback(self):
        denied = []
        for host in ('localhost', '127.0.0.1', '::1'):
            bootstrap.require_local_network('socket.getaddrinfo', (host,), denied)
            bootstrap.require_local_network('socket.connect', (None, (host, 80)), denied)
        self.assertFalse(denied)
        for event, arguments in (('socket.getaddrinfo', ('example.invalid',)),
                                  ('socket.gethostbyname', ('example.invalid',)),
                                  ('socket.gethostbyaddr', ('203.0.113.1',)),
                                  ('socket.getnameinfo', (('203.0.113.1', 80),)),
                                  ('socket.connect', (None, ('203.0.113.1', 80))),
                                  ('socket.sendto', (None, ('203.0.113.1', 80))),
                                  ('socket.sendmsg', (None, ('203.0.113.1', 80)))):
            with self.assertRaises(RuntimeError):
                bootstrap.require_local_network(event, arguments, denied)
        self.assertEqual(len(denied), 7)

    def test_caught_external_network_attempt_still_fails_offline_process(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'dev').mkdir()
            (root / 'dev/fixture.py').write_text(
                "import socket\ntry:\n    socket.getaddrinfo('example.invalid', 80)\nexcept RuntimeError:\n    pass\n",
                encoding='utf-8')
            with patch.object(runner, 'ROOT', root):
                result = runner.run_script('fixture', 'offline', [], root, 10)
            self.assertNotEqual(result['exit_code'], 0)
            self.assertIn('external network access', Path(result['log']).read_text(encoding='utf-8'))

    def test_bootstrap_preserves_arguments_imports_and_failure_code(self):
        with tempfile.TemporaryDirectory(prefix='ddm check runner ') as temp:
            directory = Path(temp)
            (directory / 'sibling.py').write_text('VALUE = 17\n', encoding='utf-8')
            script = directory / 'check.py'
            script.write_text("import sibling, sys\nprint(sibling.VALUE, sys.argv[1])\nraise SystemExit(19)\n", encoding='utf-8')
            result = subprocess.run([sys.executable, str(runner.BOOTSTRAP), str(script), 'two words'],
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 19, result.stderr)
            self.assertIn('17 two words', result.stdout)

    def test_script_gets_isolated_environment_and_logs_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'dev').mkdir()
            (root / 'dev/fixture.py').write_text(
                "import os,sys\nprint(os.environ['DDM_NO_SAVE'], os.environ['QT_QPA_PLATFORM'], sys.argv[1])\nraise SystemExit(7)\n",
                encoding='utf-8')
            with patch.object(runner, 'ROOT', root):
                result = runner.run_script('fixture', 'offline', ['payload'], root, 10)
            self.assertEqual(result['exit_code'], 7)
            self.assertIn('1 offscreen payload', Path(result['log']).read_text(encoding='utf-8'))

    def test_timeout_is_a_failure(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
                runner.subprocess, 'run', side_effect=subprocess.TimeoutExpired('fixture', 1)):
            result = runner.run_script('fixture', 'repository', [], Path(temp), 1)
        self.assertEqual(result['exit_code'], 'timeout')

    def test_default_continues_after_failure_and_writes_summary(self):
        suites = {'repository': {'mode': 'repository', 'scripts': ['first', 'second']}}
        with tempfile.TemporaryDirectory() as temp, patch.object(runner, 'ROOT', Path(temp)), \
                patch.object(runner, 'load_suites', return_value=suites), \
                patch.object(runner, 'run_script', side_effect=[
                    {'script': 'first', 'exit_code': 3}, {'script': 'second', 'exit_code': 0}]) as run, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(runner.main([]), 1)
            self.assertEqual(run.call_count, 2)
            summary = next(Path(temp).glob('work/checks/*/summary.json'))
            self.assertEqual([item['exit_code'] for item in json.loads(summary.read_text())], [3, 0])

    def test_invalid_or_implicit_live_selection_never_runs(self):
        for arguments in (['--suite', 'missing'], ['--suite', 'smoke', '--suite', 'live'], ['--script', 'missing'],
                          ['--suite', 'live'], ['--script', 'check_live_restore'],
                          ['--timeout', '0'], ['--suite', 'offline', '--', 'extra']):
            with self.subTest(arguments=arguments), patch.object(runner.sys, 'platform', 'win32'), \
                    patch.object(runner, 'run_script') as run, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    runner.main(arguments)
                self.assertEqual(raised.exception.code, 2)
                run.assert_not_called()

    def test_listing_never_starts_processes(self):
        with patch.object(runner, 'run_script') as run, contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(runner.main(['--list']), 0)
            self.assertIn('native:', output.getvalue())
            run.assert_not_called()

    def test_entrypoint_outputs_utf8_with_a_legacy_console_encoding(self):
        env = dict(os.environ, PYTHONIOENCODING='cp1252')
        result = subprocess.run([sys.executable, str(runner.ROOT / 'dev/run_checks.py'), '--list'],
                                env=env, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('仓库规范', result.stdout.decode('utf-8'))

    def test_explicit_live_arguments_are_forwarded(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(runner, 'ROOT', Path(temp)), \
                patch.object(runner.sys, 'platform', 'win32'), \
                patch.object(runner, 'run_script', return_value={'exit_code': 0}) as run, \
                contextlib.redirect_stdout(io.StringIO()):
            # Load catalog paths before replacing the repository root with a fixture.
            with patch.object(runner, 'load_suites', return_value={
                    'live': {'mode': 'live', 'scripts': ['check_live_restore']}}):
                self.assertEqual(runner.main(['--script', 'check_live_restore', '--', '6']), 0)
            self.assertEqual(run.call_args.args[:3], ('check_live_restore', 'live', ['6']))

    def test_cmd_delegates_and_propagates_exit_status(self):
        source = (runner.ROOT / 'dev/run-checks.cmd').read_text(encoding='utf-8-sig')
        self.assertIn('run_checks.py" %*', source)
        self.assertIn('exit /b %errorlevel%', source)
        self.assertNotIn('selfcheck_*.py', source)
        self.assertNotIn('pause', source)
        self.assertNotIn('libvlc.dll', source)
        self.assertIn('*.cmd text eol=crlf', (runner.ROOT / '.gitattributes').read_text())

    def test_every_tracked_check_has_a_topic_index(self):
        tracked = subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard', 'dev'], cwd=runner.ROOT, text=True).splitlines()
        checks = {Path(path).name for path in tracked if Path(path).name.startswith(('selfcheck_', 'check_'))
                  and path.endswith('.py')}
        index = (runner.ROOT / 'dev/checks/README.md').read_text(encoding='utf-8')
        listed = re.findall(r'\]\(\.\./((?:selfcheck_|check_)[^/)]+\.py)\)', index)
        self.assertEqual(set(listed), checks)
        self.assertEqual(len(listed), len(set(listed)))
        rows = dict(re.findall(r'\[([^]]+)\]\(\.\./(?:selfcheck_|check_)[^/)]+\.py\) \| ([^\n]+)', index))
        for suite, settings in runner.load_suites().items():
            for script in settings['scripts']:
                self.assertIn(f'`{suite}`', rows[script])

    @unittest.skipUnless(sys.platform == 'win32', 'Windows CMD wrapper')
    def test_real_cmd_handles_spaced_paths_and_failure_status(self):
        with tempfile.TemporaryDirectory(prefix='ddm runner spaces ') as temp:
            root = Path(temp)
            (root / 'dev/checks').mkdir(parents=True)
            for name in ('run-checks.cmd', 'run_checks.py', 'checks/selection.py'):
                shutil.copyfile(runner.ROOT / 'dev' / name, root / 'dev' / name)
            (root / 'dev/checks/suites.json').write_text(json.dumps({
                'repository': {'mode': 'repository', 'description': 'fixture', 'scripts': []}}), encoding='utf-8')
            env = dict(os.environ, PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ['PATH'])
            for arguments, expected in ((['--list'], 0), (['--suite', 'missing'], 2)):
                result = subprocess.run(['cmd', '/d', '/c', 'dev\\run-checks.cmd', *arguments],
                                        cwd=root, env=env, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
