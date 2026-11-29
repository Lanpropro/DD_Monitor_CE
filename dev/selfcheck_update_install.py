"""本体更新解压、用户数据保护、过期文件清理和失败回滚。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from unittest.mock import Mock, patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ddm import update_install as updater


def package(path, version='0.3.1', extra=None):
    prefix = 'DD监控室CE-v' + version + '-exe/'
    files = {'DD监控室CE-v' + version + '.exe': b'new-executable',
             '_internal/runtime.dll': b'new-runtime', 'assets/logo.txt': b'new-logo',
             'ddm-build.json': json.dumps({'version': version, 'update_protocol': 1,
                                          'platform': 'windows-x64'}).encode()}
    files.update(extra or {})
    with zipfile.ZipFile(path, 'w') as archive:
        for name, data in files.items():
            archive.writestr(prefix + name, data)


def check_exe_icon_variants():
    from ddm import windows_exe_icons as icons

    with tempfile.TemporaryDirectory(prefix='ddm-exe-icons-') as temporary:
        root = Path(temporary)
        target = root / icons.EXE_NAME
        sources = {style: root / filename for style, filename in icons.VARIANT_FILES.items()}
        for style, source in sources.items():
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_bytes(f'same build, icon {style}'.encode())
        manifest = root / icons.MANIFEST
        manifest.write_text(json.dumps({style: icons.digest(source) for style, source in sources.items()}),
                            encoding='utf-8')
        generation = icons.digest(manifest)
        target.write_bytes(sources['d'].read_bytes())
        with patch('ddm.windows_shortcut_icons.notify_shell_change') as notify:
            for style in ('b', 'f', 'd'):
                assert icons.apply_variant(root, style, generation)
                assert target.read_bytes() == sources[style].read_bytes()
                assert not icons.apply_variant(root, style, generation)
            assert notify.call_count == 3
            notify.assert_called_with(target)

            before = target.read_bytes()
            sources['b'].write_bytes(b'corrupt variant')
            try:
                icons.apply_variant(root, 'b', generation)
                raise AssertionError('a corrupted icon executable must be rejected')
            except ValueError:
                assert target.read_bytes() == before
            assert not list(root.glob('.ddm-icon-*'))
            manifest.write_bytes(manifest.read_bytes() + b' ')
            try:
                icons.apply_variant(root, 'f', generation)
                raise AssertionError('an icon helper from an older build must be rejected')
            except ValueError:
                assert target.read_bytes() == before
            assert notify.call_count == 3


def check_replacement_failures():
    def denied():
        error = PermissionError('access denied')
        error.winerror = 5
        return error

    with patch.object(updater.time, 'sleep') as pause:
        operation = Mock(side_effect=[denied(), denied(), 'done'])
        assert updater.retry_file_operation(operation) == 'done'
        assert operation.call_count == 3 and pause.call_count == 2
        operation = Mock(side_effect=denied())
        try:
            updater.retry_file_operation(operation, timeout=0)
            raise AssertionError('persistent denial must propagate')
        except PermissionError:
            assert operation.call_count == 1
        operation = Mock(side_effect=OSError('disk failure'))
        try:
            updater.retry_file_operation(operation)
            raise AssertionError('unrelated I/O errors must not be retried')
        except OSError:
            assert operation.call_count == 1

    if os.name != 'nt':
        return
    try:
        updater.check_replaceable(Path(getattr(sys, '_base_executable', sys.executable)))
        raise AssertionError('a running executable image must be refused')
    except OSError as error:
        assert error.winerror in (5, 32, 33)
    import ctypes
    with tempfile.TemporaryDirectory(prefix='ddm-replace-check-') as temporary:
        root = Path(temporary)
        old = root / 'DD监控室CE.exe'
        old.write_bytes(b'old')
        font = root / '_internal/font.otf'
        font.parent.mkdir()
        font.write_bytes(b'unchanged font')
        archive = root / 'update.zip'
        package(archive, extra={old.name: b'new', '_internal/font.otf': font.read_bytes()})
        plan = updater.prepare(archive, root, old)
        try:
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong,
                                          ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
            kernel.CreateFileW.restype = ctypes.c_void_p
            kernel.CloseHandle.argtypes = [ctypes.c_void_p]
            handle = kernel.CreateFileW(str(old), 0x80000000, 1, None, 3, 0x80, None)
            assert handle != ctypes.c_void_p(-1).value
            release = None
            try:
                retry = updater.retry_file_operation
                with patch.object(updater, 'retry_file_operation', side_effect=lambda op: retry(op, timeout=0)):
                    try:
                        updater.apply_plan(plan)
                        raise AssertionError('locked original must block before any replacement')
                    except OSError as error:
                        assert error.winerror == 32 and error.filename == str(old)
                assert old.read_bytes() == b'old'
                assert not (root / '_internal/runtime.dll').exists(), 'preflight must precede all payload writes'
                release = threading.Timer(.3, lambda: kernel.CloseHandle(handle))
                release.start()
                updater.apply_plan(plan)
            finally:
                if release is None:
                    kernel.CloseHandle(handle)
                else:
                    release.join(timeout=2)
            assert old.read_bytes() == b'new'
            handle = kernel.CreateFileW(str(font), 0x80000000, 1, None, 3, 0x80, None)
            assert handle != ctypes.c_void_p(-1).value
            try:
                # A system font cache can hold an unchanged font without delete sharing.
                updater.apply_plan(plan)
                assert font.read_bytes() == b'unchanged font'
                assert not (Path(plan).parent / 'backup/_internal/font.otf').exists()
            finally:
                kernel.CloseHandle(handle)
        finally:
            shutil.rmtree(Path(plan).parent)


def check_result_identity():
    with tempfile.TemporaryDirectory(prefix='ddm-update-result-') as temporary:
        root = Path(temporary)
        result_path = root / updater.RESULT
        failure = {'ok': False, 'message': 'old failure', 'target_version': '0.7.2', 'target_revision': 1}
        result_path.write_text(json.dumps(failure), encoding='utf-8')
        assert updater.result_message(root, root, '0.7.1') == 'old failure'
        assert updater.result_message(root, root, '0.7.2') == 'old failure', 'pending hotfix must remain visible'
        (root / 'ddm-build.json').write_text(json.dumps({'version': '0.7.2', 'revision': 1}), encoding='utf-8')
        assert updater.result_message(root, root, '0.7.2') == ''
        assert updater.result_message(root, root, '0.7.3') == ''
        assert json.loads(result_path.read_text()) == failure, 'keep diagnostic evidence'
        result_path.write_text(json.dumps({'ok': False, 'message': 'legacy failure'}), encoding='utf-8')
        assert updater.result_message(root, root, '0.7.2') == ''
        result_path.write_text(json.dumps({'ok': True, 'message': 'updated'}), encoding='utf-8')
        assert updater.result_message(root, root, '0.7.2') == 'updated'


def main():
    check_replacement_failures()
    check_exe_icon_variants()
    check_result_identity()
    stages = []
    # Match the published 0.5 fixed EXE name and the 0.5.1 documentation layout.
    with tempfile.TemporaryDirectory(prefix='ddm-upgrade-051-') as temporary:
        root = Path(temporary)
        install = root / 'installed-0.5'
        install.mkdir()
        old = install / 'DD监控室CE.exe'
        old.write_bytes(b'old-0.5-executable')
        (install / 'ddm-build.json').write_text(json.dumps({'version': '0.5'}), encoding='utf-8')
        (install / 'RELEASE-v0.5.md').write_text('old notes', encoding='utf-8')
        (install / 'my-notes.md').write_text('personal notes', encoding='utf-8')
        archive = root / '0.5.1.zip'
        package(archive, version='0.5.1', extra={
            old.name: b'new-0.5.1-executable',
            'docs/releases/RELEASE-v0.5.1.md': 'new 0.5.1 notes'.encode()})
        plan_path = updater.prepare(archive, install, old, expected_version='0.5.1')
        stages.append(Path(plan_path).parent)
        assert json.loads(Path(plan_path).read_text())['new_exe'] == old.name
        entry = updater.apply_plan(plan_path)
        assert Path(entry) == old and old.read_bytes() == b'new-0.5.1-executable'
        assert json.loads((install / 'ddm-build.json').read_text())['version'] == '0.5.1'
        assert (install / 'docs/releases/RELEASE-v0.5.1.md').read_text() == 'new 0.5.1 notes'
        assert (install / 'my-notes.md').read_text() == 'personal notes'
    with tempfile.TemporaryDirectory(prefix='ddm-update-test with spaces-') as temporary:
        root = Path(temporary)
        install = root / '软件目录'
        install.mkdir()
        old = install / 'DD监控室CE-v0.3.exe'
        old.write_bytes(b'old-executable')
        (install / '_internal').mkdir()
        (install / '_internal' / 'runtime.dll').write_bytes(b'old-runtime')
        (install / '_internal' / 'obsolete.dll').write_bytes(b'obsolete')
        (install / updater.MANIFEST).write_text(json.dumps([
            old.name, '_internal/runtime.dll', '_internal/obsolete.dll']))
        preserved = {'utils/config.json': b'folders/settings', 'utils/accounts/session.bin': b'login',
                     'plugins_user/custom/plugin.py': b'custom-plugin', 'plugins_user/custom/data.bin': b'plugin-data',
                     'recordings/recording.mp4': b'recording', 'cache/custom.txt': b'cache'}
        for name, data in preserved.items():
            path = install / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        archive = root / 'update.zip'
        package(archive)
        plan_path = updater.prepare(archive, install, old, expected_version='0.3.1')
        stage = Path(plan_path).parent
        stages.append(stage)
        before = {path.relative_to(install).as_posix(): path.read_bytes() for path in install.rglob('*') if path.is_file()}
        replace = os.replace
        def fail_runtime(source, target):
            if str(target).endswith('runtime.dll'):
                raise OSError('simulated file lock')
            return replace(source, target)
        with patch.object(updater.os, 'replace', side_effect=fail_runtime):
            try:
                updater.apply_plan(plan_path)
                raise AssertionError('must fail')
            except OSError:
                pass
        after = {path.relative_to(install).as_posix(): path.read_bytes() for path in install.rglob('*') if path.is_file()}
        assert before == after, 'partial replacement must restore all program and user files'
        entry = updater.apply_plan(plan_path)
        assert Path(entry).read_bytes() == b'new-executable'
        assert not old.exists() and not (install / '_internal' / 'obsolete.dll').exists()
        assert (install / '_internal' / 'runtime.dll').read_bytes() == b'new-runtime'
        for name, data in preserved.items():
            assert (install / name).read_bytes() == data
        cancelled_plan = updater.prepare(archive, install, entry, expected_version='0.3.1')
        updater.discard_plan(cancelled_plan, install)
        assert not Path(cancelled_plan).parent.exists()
        # 第二轮更新从持久化程序清单判断旧文件，不删除第三方或用户文件。
        package(archive, '0.3.2')
        next_plan = updater.prepare(archive, install, entry, expected_version='0.3.2')
        stages.append(Path(next_plan).parent)
        next_entry = updater.apply_plan(next_plan)
        assert Path(next_entry).is_file() and not Path(entry).exists()
        for name, data in preserved.items():
            assert (install / name).read_bytes() == data
        for extra in ({'utils/config.json': b'bad'}, {'../../escaped.txt': b'bad'}, {'plugins_user/custom/plugin.py': b'bad'}):
            package(archive, extra=extra)
            try:
                updater.prepare(archive, install, next_entry)
                raise AssertionError('unsafe update must be refused')
            except ValueError:
                pass
        package(archive)
        try:
            updater.prepare(archive, install, next_entry, expected_version='9.0')
            raise AssertionError('wrong build version must be refused')
        except ValueError:
            pass
        # 助手等待确切的父 PID，实际检查 Windows 进程句柄。
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(0.2)'])
        updater.wait_parent(child.pid, timeout=5)
        child.wait(timeout=5)
        plan = json.loads(Path(next_plan).read_text(encoding='utf-8'))
        plan['parent_pid'] = child.pid
        Path(next_plan).write_text(json.dumps(plan), encoding='utf-8')
        with patch.object(updater.subprocess, 'Popen') as launch, \
                patch('ddm.windows_shortcut_icons.refresh_shortcut_icons') as icons:
            assert updater.run_helper(next_plan) == 0
            launch.assert_called_once_with([next_entry], cwd=install.resolve())
            icons.assert_called_once_with(next_entry)
        result = json.loads((install / updater.RESULT).read_text(encoding='utf-8'))
        assert result['ok']
        assert result['target_version'] == '0.3.2' and result['target_revision'] == 0
        assert result['completed_at'] >= result['started_at']
        updater.clean_previous(install)
        assert Path(next_plan).parent.exists(), 'running helper must not have its runtime removed'
        result['helper_pid'] = child.pid
        (install / updater.RESULT).write_text(json.dumps(result), encoding='utf-8')
        updater.clean_previous(install)
        assert not Path(next_plan).parent.exists()
        # 实际从 main.py 进入助手，损坏计划也写出结果；不导入 Qt 或播放运行库。
        bootstrap_stage = root / 'bootstrap'
        bootstrap_stage.mkdir()
        bootstrap = bootstrap_stage / 'update-plan.json'
        bootstrap.write_text(json.dumps({'root': str(install), 'stage': str(bootstrap_stage),
            'parent_pid': child.pid, 'old_exe': 'missing.exe', 'new_exe': 'new.exe', 'files': ['missing.dll']}), encoding='utf-8')
        helper_code = """
import runpy, sys
sys.argv = ['main.py', '--apply-update', sys.argv[1]]
try:
    runpy.run_path('main.py', run_name='__main__')
finally:
    assert not {'PySide6', 'mpv', 'vlc', 'ddm.player'}.intersection(sys.modules)
    print('PASS: update helper bypassed GUI and media imports', flush=True)
"""
        helper = subprocess.run([sys.executable, '-c', helper_code, str(bootstrap)],
                                capture_output=True, timeout=10)
        assert helper.returncode == 1
        assert b'PASS: update helper bypassed GUI and media imports' in helper.stdout, helper.stderr
        assert not json.loads((install / updater.RESULT).read_text(encoding='utf-8'))['ok']
    for stage in stages:
        if stage.exists():
            shutil.rmtree(stage)
    print('PASS: EXE update staging, build protocol, user data, rollback, managed files, PID wait, helper restart and EXE icon variants')


if __name__ == '__main__':
    main()
