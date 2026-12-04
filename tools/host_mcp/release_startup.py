"""Time a real Windows release window using an isolated returning-user profile."""
import ctypes
from ctypes import wintypes
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from ddm.data_paths import location_file
from ddm.update_version import version_key
from ddm.version import DISPLAY_NAME


TIMINGS = re.compile(
    r'\[启动\] 配置加载 (\d+) ms \| 房间占位 (\d+) ms \| '
    r'界面构建 (\d+) ms \| 窗口显示 (\d+) ms')


def release_program(checkout, build):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', build):
        raise ValueError('Expected a local release build directory name')
    if checkout.parent.name == 'work' and (checkout / '.git').is_file():
        checkout = checkout.parent.parent
    base = checkout / 'work' / 'release-builds'
    program = base / build / DISPLAY_NAME
    exe = program / (DISPLAY_NAME + '.exe')
    manifest = program / 'ddm-build.json'
    runtime = program / '_internal'
    for path in (exe, manifest, runtime):
        if not path.resolve().is_relative_to(base.absolute()):
            raise ValueError('Expected a local onedir release in work/release-builds')
    if not (exe.is_file() and manifest.is_file() and runtime.is_dir()):
        raise ValueError('Expected a local onedir release in work/release-builds')
    info = json.loads(manifest.read_text(encoding='utf-8-sig'))
    if (info.get('platform') != 'windows-x64' or not isinstance(info.get('version'), str)
            or info.get('update_protocol') != 1):
        raise ValueError('Expected a Windows DD Monitor release manifest')
    if version_key(info['version']) < version_key('0.6'):
        raise ValueError('Isolated startup measurements require release 0.6 or later')
    return exe, info


def sample_environment(program, sandbox):
    local = sandbox / 'local'
    data = sandbox / 'data'
    settings = data / 'utils' / 'config.json'
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({'version': 1, 'user_notice_accepted': True,
                                    'settings': {'close_behavior': 'exit', 'auto_update': False}}),
                        encoding='utf-8')
    location = location_file(program, local / 'DDMonitorCE')
    location.parent.mkdir(parents=True)
    location.write_text(json.dumps({'root': str(data)}), encoding='utf-8')
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(('DDM_', 'DD_MONITOR_', 'PYTHON', 'QT_', 'QML_'))}
    env.update(LOCALAPPDATA=str(local), APPDATA=str(sandbox / 'roaming'),
               PYINSTALLER_RESET_ENVIRONMENT='1')
    return env, data / 'logs'


def visible_windows(pid):
    user32 = ctypes.windll.user32
    windows = {}
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def visit(handle, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(wintypes.HWND(handle)):
            title = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(wintypes.HWND(handle), title, len(title))
            if title.value:
                windows[title.value] = handle
        return True

    user32.EnumWindows(visit, 0)
    return windows


def log_timings(logs, launch_epoch):
    stages = {}
    for path in sorted(logs.glob('ddm-????-??-??.log')):
        for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
            if '[启动] 日志已开启' in line:
                first = datetime.strptime(line[:23], '%Y-%m-%d %H:%M:%S,%f').timestamp()
                stages['launch_to_log_ms'] = round(1000 * (first - launch_epoch))
            match = TIMINGS.search(line)
            if match:
                keys = ('config_ms', 'rooms_ms', 'ui_build_ms', 'main_to_show_ms')
                stages.update(zip(keys, map(int, match.groups())))
                stamp = datetime.strptime(line[:23], '%Y-%m-%d %H:%M:%S,%f').timestamp()
                stages['launch_to_main_estimate_ms'] = round(1000 * (stamp - launch_epoch)) - stages['main_to_show_ms']
    return stages


def measure(checkout, build):
    exe, info = release_program(checkout, build)
    with tempfile.TemporaryDirectory(prefix='ddm-release-startup-') as temporary:
        env, logs = sample_environment(exe.parent, Path(temporary))
        start = time.perf_counter()
        epoch = time.time()
        proc = subprocess.Popen([str(exe)], cwd=exe.parent, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        result = {'build': build, 'version': info['version'], 'revision': info.get('revision'),
                  'source_commit': info.get('source_commit'), 'pid': proc.pid}
        handle = None
        try:
            while time.perf_counter() - start < 60:
                if proc.poll() is not None:
                    result.update(status='exited_before_main_window', exit_code=proc.returncode)
                    break
                windows = visible_windows(proc.pid)
                if DISPLAY_NAME in windows:
                    handle = windows[DISPLAY_NAME]
                    result.update(status='visible', launch_to_window_ms=round(1000 * (time.perf_counter() - start)))
                    break
                dialogs = ('用户须知 · ' + DISPLAY_NAME, '无法启动软件', '无法打开数据目录', '无法保存配置')
                blocked = next((title for title in dialogs if title in windows), None)
                if blocked:
                    result.update(status='dialog', title=blocked)
                    break
                time.sleep(.02)
            else:
                result['status'] = 'timeout'
            deadline = time.monotonic() + 3
            phases = log_timings(logs, epoch)
            while handle and 'main_to_show_ms' not in phases and time.monotonic() < deadline:
                time.sleep(.05)
                phases = log_timings(logs, epoch)
            result['log_phases'] = phases
        finally:
            if handle and proc.poll() is None and visible_windows(proc.pid).get(DISPLAY_NAME) == handle:
                ctypes.windll.user32.PostMessageW(wintypes.HWND(handle), 0x0010, 0, 0)  # WM_CLOSE
                try:
                    proc.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    pass
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
    return result
