"""Migrate default Windows shortcuts after updating the installed executable."""
from base64 import b64encode
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys

from .app_icon import ICON_FILES, normalize_style
from .version import DISPLAY_NAME


_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$data = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($env:DDM_SHORTCUT_ICONS)) | ConvertFrom-Json
$shell = New-Object -ComObject WScript.Shell
foreach ($path in $data.paths) {
    try {
        if (-not [IO.File]::Exists($path)) { continue }
        $link = $shell.CreateShortcut($path)
        if ($link.TargetPath -ne $data.target) { continue }
        $location = $link.IconLocation
        $desired = $data.icon + ',0'
        if ($location -eq $desired) { continue }
        # WScript uses ",0" when there is no explicit icon.
        if ($location -and $location -ne ',0' -and $location -ne ($data.target + ',0') -and
            $location -notin $data.managed) { continue }
        $link.IconLocation = $desired
        $link.Save()
        Write-Output $path
    } catch {
        [Console]::Error.WriteLine($_.Exception.Message)
    }
}
"""


def _shortcut_paths(common_only):
    shell = ctypes.windll.shell32
    get_folder = shell.SHGetFolderPathW
    get_folder.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR)
    get_folder.restype = ctypes.c_long
    # CSIDL_COMMON_DESKTOPDIRECTORY / COMMON_PROGRAMS, then the current user's folders.
    folders = [(0x19, ()), (0x17, ('DDMonitorCE',))]
    if not common_only:
        folders.extend(((0x10, ()), (0x02, ('DDMonitorCE',))))
    for folder_id, subfolders in folders:
        path = ctypes.create_unicode_buffer(260)
        if get_folder(None, folder_id, None, 0, path) == 0 and path.value:
            yield Path(path.value, *subfolders, f'{DISPLAY_NAME}.lnk')


def _refresh_links(executable, icon, paths, *, managed=()):
    paths = [str(path) for path in paths if path.is_file()]
    if not paths:
        return []
    data = json.dumps(dict(target=str(executable), icon=str(icon), paths=paths,
                           managed=[f'{path},0' for path in managed])).encode('utf-8')
    env = dict(os.environ, DDM_SHORTCUT_ICONS=b64encode(data).decode('ascii'))
    program = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    command = b64encode(_SCRIPT.encode('utf-16-le')).decode('ascii')
    result = subprocess.run([str(program), '-NoProfile', '-NonInteractive', '-EncodedCommand', command],
                            env=env, capture_output=True, check=True, timeout=15, encoding='utf-8',
                            errors='replace', creationflags=subprocess.CREATE_NO_WINDOW)
    if result.stderr.strip():
        print('[快捷方式图标] ' + result.stderr.strip(), file=sys.stderr)
    changed = result.stdout.splitlines()
    for path in changed:
        notify_shell_change(path)
    return changed


def notify_shell_change(path):
    notify = ctypes.windll.shell32.SHChangeNotify
    notify.argtypes = (ctypes.c_long, wintypes.UINT, wintypes.LPCWSTR, wintypes.LPCWSTR)
    notify.restype = None
    notify(0x2000, 0x0005, str(path), None)  # SHCNE_UPDATEITEM, SHCNF_PATHW


def refresh_shortcut_icons(executable, *, style=None, common_only=False):
    if sys.platform != 'win32' or not getattr(sys, 'frozen', False):
        return
    try:
        executable = Path(executable).resolve()
        assets = executable.with_name('assets')
        icon = assets / ICON_FILES[normalize_style(style)]
        if executable.name == f'{DISPLAY_NAME}.exe' and icon.is_file():
            managed = [assets / name for name in ICON_FILES.values()] if style is not None else ()
            _refresh_links(executable, icon, _shortcut_paths(common_only), managed=managed)
    except (OSError, subprocess.SubprocessError) as error:
        print(f'[快捷方式图标] 更新未完成：{type(error).__name__}', file=sys.stderr)
