"""DD监控室CE（重写版界面）启动入口。

    python main.py       # 带控制台，日志直接看
    pythonw main.py      # 不带控制台（run.cmd 用这个）

"""
import os
import sys

# Explorer invokes pythonw directly so the document path never passes through cmd.exe.
if __name__ == '__main__' and not getattr(sys, 'frozen', False) and sys.argv[1:2] == ['--open-file']:
    from pathlib import Path
    deps = Path(__file__).resolve().parent / 'work' / 'deps'
    if (deps / 'PySide6' / 'QtCore.pyd').is_file():
        sys.path.insert(0, str(deps))
    os.environ.setdefault('DDM_SETTINGS_PROCESS', '1')
    os.environ.setdefault('DDM_QTQUICK_DANMAKU', '1')
    os.environ.setdefault('DDM_MATCH_QUICK_DANMAKU', '1')
    os.environ.setdefault('DDM_MATCH_MONITOR', '0')

# Python 3.12 的 WMI 查询可能在导入 aiohttp 时卡住，使用系统版本接口回退。
if sys.platform == "win32" and not getattr(sys, "frozen", False):
    from pathlib import Path
    from ddm.windows_metadata import use_native_windows_metadata

    use_native_windows_metadata()
    # Qt searches PATH for OpenSSL. Prefer the pair shipped with Python.
    openssl_dir = Path(sys.base_prefix) / "DLLs"
    if all((openssl_dir / name).is_file() for name in ("libcrypto-3-x64.dll", "libssl-3-x64.dll")):
        dll_path = os.environ.get("PATH", "")
        if dll_path.split(os.pathsep, 1)[0] != str(openssl_dir):
            os.environ["PATH"] = str(openssl_dir) + os.pathsep + dll_path

# 旧0.3更新器要求带版本号的入口；该入口只转交到固定名称主程序。
if __name__ == "__main__" and getattr(sys, "frozen", False):
    from pathlib import Path
    entry = Path(sys.executable)
    if entry.name == "DDMonitorIconHelper.exe":
        if len(sys.argv) >= 5 and sys.argv[1] == "--sync-exe-icon":
            from ddm.windows_exe_icons import run_helper
            raise SystemExit(run_helper(sys.argv[2:]))
        raise SystemExit(1)
    fixed = entry.with_name("DD监控室CE.exe")
    if entry.name.startswith("DD监控室CE-v") and fixed.is_file():
        import subprocess
        command = [str(fixed), *sys.argv[1:]]
        if len(sys.argv) == 3 and sys.argv[1] in ("--apply-update", "--apply-update-elevated"):
            raise SystemExit(subprocess.call(command, cwd=entry.parent))
        subprocess.Popen(command, cwd=entry.parent)
        raise SystemExit(0)

if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--apply-update":
    from ddm.update_install import run_helper
    raise SystemExit(run_helper(sys.argv[2]))

if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--apply-update-elevated":
    from ddm.update_install import run_elevated_helper
    raise SystemExit(run_elevated_helper(sys.argv[2]))

if __name__ == "__main__" and sys.argv[1:] in (["--refresh-shortcut-icons"], ["--refresh-shortcut-icons", "common"]):
    from ddm.windows_shortcut_icons import refresh_shortcut_icons
    refresh_shortcut_icons(sys.executable, common_only=len(sys.argv) == 3)
    raise SystemExit(0)

if __name__ == "__main__" and sys.argv[1:] == ["--settings-worker"]:
    from ddm.native_diagnostics import start_worker
    start_worker(os.environ.get('DDM_DIAGNOSTIC_LOG_DIR'))
    from ddm.settings_process import run_worker
    raise SystemExit(run_worker())

if __name__ == "__main__" and sys.argv[1:2] == ["--plugin-worker"]:
    if len(sys.argv) != 4:
        raise SystemExit('Usage: --plugin-worker DIRECTORY MODULE')
    from ddm.plugin_worker import run_worker
    raise SystemExit(run_worker(sys.argv[2], sys.argv[3]))

if __name__ == "__main__" and sys.platform == 'win32' and getattr(sys, "frozen", False):
    from ddm.data_paths import user_home
    from ddm.restart_handoff import update_in_progress
    if update_in_progress(user_home() / 'runtime'):
        raise SystemExit(0)

PROJ = os.path.dirname(os.path.abspath(__file__))
os.chdir(PROJ)                       # 配置、日志、头像缓存都按这个目录算
if PROJ not in sys.path:
    sys.path.insert(0, PROJ)

if __name__ == "__main__":
    from ddm import startup_timing
    startup_timing.begin()

from ddm import config           # noqa: E402

try:
    if not getattr(sys, 'frozen', False) and '--guide-accept' in sys.argv:
        # 验收数据不经过日常版的位置登记与迁移，也不交给普通设置进程。
        os.environ.pop('DDM_SETTINGS_PROCESS', None)
        config.DATA_ROOT = os.path.join(PROJ, 'work', 'guide-profile')
        config.CONFIG_PATH = os.path.join(config.DATA_ROOT, 'utils', 'config.json')
        os.makedirs(os.path.dirname(config.CONFIG_PATH), exist_ok=True)
    else:
        config.initialize_paths()
except (OSError, ValueError) as error:
    if __name__ == "__main__":
        import tempfile
        import traceback
        from ddm import diagnostics
        diagnostics.start(os.path.join(tempfile.gettempdir(), 'DDMonitorCE-startup-logs'))
        traceback.print_exc()
    from PySide6.QtWidgets import QApplication, QMessageBox
    _error_app = QApplication(sys.argv)
    QMessageBox.critical(None, '无法打开数据目录', str(error))
    raise SystemExit(1)

if __name__ == "__main__":
    from ddm import diagnostics
    diagnostics.start(os.path.join(config.data_root(), 'logs'))
    startup_timing.phase('imports')
    if sys.argv[1:2] == ['--wait-plugin-uninstall']:
        from ddm.plugin_packages import wait_for_removal_restart
        wait_for_removal_restart(sys.argv)

from ddm.app import main         # noqa: E402


if __name__ == "__main__":
    startup_diagnostics = None
    if not getattr(sys, 'frozen', False) and not sys.argv[1:]:
        from pathlib import Path
        from ddm.diagnostic_startup_request import consume
        try:
            request = consume(Path(PROJ))
        except OSError as error:
            print(f"[MCP 诊断] 无法读取启动请求：{error}", file=sys.stderr, flush=True)
        else:
            if request is not None:
                from importlib import import_module
                try:
                    install = import_module('dev.startup_diagnostics').install
                    startup_diagnostics = install(Path(PROJ), Path(config.data_root()) / 'logs', request)
                except (ImportError, OSError, RuntimeError) as error:
                    print(f"[MCP 诊断] 无法启用 {request['mode']}：{error}", file=sys.stderr, flush=True)
                else:
                    print(f"[MCP 诊断] 已启用 {request['mode']}，请求 {request['request_id']}",
                          file=sys.stderr, flush=True)
    raise SystemExit(main(startup_diagnostics=startup_diagnostics))
