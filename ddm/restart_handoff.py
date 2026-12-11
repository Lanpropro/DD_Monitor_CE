"""Keep manual launches out of a Windows update until file replacement finishes."""
import json
import os
from pathlib import Path


def reserve_update(runtime, pid, executable, result_path):
    # Written while the old host still owns the main lock. The staged helper
    # waits for that host to exit and writes its result before launching the EXE.
    path = runtime / 'update-handoff.json'
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps([pid, str(executable), str(result_path)]), encoding='utf-8')
    temporary.replace(path)


def _process_image(pid):
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x101000, False, pid)  # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        if kernel.WaitForSingleObject(handle, 0) != 258:  # WAIT_TIMEOUT means still running.
            return None
        kernel.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        size = wintypes.DWORD(32768)
        image = ctypes.create_unicode_buffer(size.value)
        if kernel.QueryFullProcessImageNameW(handle, 0, image, ctypes.byref(size)):
            return Path(image.value)
    finally:
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle(handle)


def update_in_progress(runtime):
    if os.name != 'nt':
        return False
    try:
        pid, executable, result_path = json.loads((runtime / 'update-handoff.json').read_text(encoding='utf-8'))
        executable = Path(executable)
        if not isinstance(pid, int) or pid <= 0 or _process_image(pid) != executable:
            return False
    except (OSError, TypeError, ValueError):
        return False
    try:
        result = json.loads(Path(result_path).read_text(encoding='utf-8'))
        return not (isinstance(result, dict) and result.get('helper_pid') == pid
                    and result.get('stage') == str(executable.parent))
    except (OSError, TypeError, ValueError):
        return True


def exit_after_cleanup(code):
    """Leave only after settings, players, diagnostics and restart handoff have finished."""
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        # The CRT's _exit still runs DLL detach callbacks. Shiboken can access
        # a released wrapper there after Qt's GUI loop has already ended.
        terminate = ctypes.windll.kernel32.TerminateProcess
        terminate.argtypes = [wintypes.HANDLE, wintypes.UINT]
        terminate(wintypes.HANDLE(-1), code)  # Current process pseudo-handle only.
    os._exit(code)
