"""Install a packaged Windows EXE icon variant after the main process exits."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from .app_icon import normalize_style
from .update_install import destination, retry_file_operation, wait_parent
from .version import DISPLAY_NAME

EXE_NAME = f'{DISPLAY_NAME}.exe'
HELPER_NAME = 'DDMonitorIconHelper.exe'
VARIANT_FILES = {
    'd': 'assets/app-icons/default.bin',
    'b': HELPER_NAME,  # Same onedir runtime as the main EXE. Also serves as the helper.
    'f': 'assets/app-icons/classic.bin',
}
MANIFEST = 'assets/app-icons/executables.json'


def digest(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def _selection(root, style, expected=None):
    manifest = destination(root, MANIFEST).read_bytes()
    if expected is not None and hashlib.sha256(manifest).hexdigest() != expected:
        raise ValueError('安装目录已更新，请重新打开软件。')
    hashes = json.loads(manifest)
    target = destination(root, EXE_NAME)
    current = digest(target)
    if current not in hashes.values():
        raise ValueError('当前 EXE 与本版图标文件不匹配，请重新打开软件。')
    return target, current, hashes[style]


def apply_variant(root, style, expected):
    target, current, wanted = _selection(root, style, expected)
    if current == wanted:
        return False
    source = destination(root, VARIANT_FILES[style])
    descriptor, staging = tempfile.mkstemp(prefix='.ddm-icon-', dir=root)
    os.close(descriptor)
    temporary = Path(staging)
    try:
        shutil.copyfile(source, temporary)
        if digest(temporary) != wanted:
            raise ValueError('本版 EXE 图标文件校验失败。')

        def replace():
            if _selection(root, style, expected)[1] != current:
                raise ValueError('当前 EXE 已变化，请重新打开软件。')
            os.replace(temporary, target)

        retry_file_operation(replace)
    finally:
        temporary.unlink(missing_ok=True)
    from .windows_shortcut_icons import notify_shell_change
    notify_shell_change(target)
    return True


def launch_sync(style, restart_arguments):
    """Return True when the helper owns the icon change and optional restart."""
    if sys.platform != 'win32' or not getattr(sys, 'frozen', False) or os.environ.get('DDM_NO_SAVE'):
        return False
    entry = Path(sys.executable).resolve()
    root = entry.parent
    manifest = root / MANIFEST
    if entry.name != EXE_NAME or not manifest.is_file():
        return False
    style = normalize_style(style)
    expected = digest(manifest)
    _, current, wanted = _selection(root, style, expected)
    if current == wanted:
        return False
    arguments = [str(root / HELPER_NAME), '--sync-exe-icon', style, expected, str(os.getpid())]
    if restart_arguments is not None:
        arguments.extend(['--restart', *restart_arguments])
    subprocess.Popen(arguments, cwd=root)
    return True


def run_helper(arguments):
    if sys.platform != 'win32' or not getattr(sys, 'frozen', False):
        return 1
    helper = Path(sys.executable).resolve()
    if helper.name != HELPER_NAME:
        return 1
    style, expected, mode, *restart = arguments
    root = helper.parent
    from .windows_shortcut_icons import refresh_shortcut_icons
    try:
        if mode == 'elevated':
            apply_variant(root, style, expected)
            refresh_shortcut_icons(root / EXE_NAME, style=style, common_only=True)
            return 0
        wait_parent(int(mode), timeout=30)
        from .data_paths import writable
        if writable(root):
            apply_variant(root, style, expected)
        else:
            from .windows_elevation import run_elevated
            if run_elevated(helper, ['--sync-exe-icon', style, expected, 'elevated'], root):
                return 1  # The elevated helper displayed the failure.
        refresh_shortcut_icons(root / EXE_NAME, style=style)
    except (OSError, ValueError, KeyError) as error:
        ctypes.windll.user32.MessageBoxW(
            None, f'{error}\n下次完全退出软件时会重试。', 'EXE 图标同步未完成', 0x30)
        return 1
    finally:
        if restart[:1] == ['--restart']:
            subprocess.Popen([str(root / EXE_NAME), *restart[1:]], cwd=root)
    return 0
