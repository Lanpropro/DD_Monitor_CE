"""Startup must not query WMI before importing dependencies or showing a window."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
WMI_TRAP = """
import sys, types, runpy
fake_wmi = types.ModuleType('_wmi')
wmi_calls = []
def query(*args):
    wmi_calls.append(args)
    raise AssertionError('Startup called WMI')
fake_wmi.exec_query = query
sys.modules['_wmi'] = fake_wmi
"""

BOOTSTRAP = WMI_TRAP + """
runpy.run_path('main.py', run_name='startup_check')
import platform
assert platform.system() == 'Windows'
assert platform.win32_ver()[1]
from ddm import danmaku
assert not danmaku.IMPORT_ERROR, danmaku.IMPORT_ERROR
"""


@unittest.skipUnless(sys.platform == "win32", "Windows WMI regression")
class StartupWmiTests(unittest.TestCase):
    def run_child(self, code, *, native=False, windowed=False):
        env = dict(os.environ, DDM_NO_SAVE="1", PYTHONIOENCODING="utf-8",
                   QT_QPA_PLATFORM="windows" if native else "offscreen")
        executable = str(Path(sys.executable).with_name("pythonw.exe")) if windowed else sys.executable
        result = subprocess.run([executable, "-X", "utf8", "-c", code],
                                cwd=ROOT, env=env, capture_output=True,
                                text=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_frozen_streamlink_uses_direct_caller_only_for_verified_source(self):
        self.run_child("""
import inspect, runpy, sys, tempfile, warnings
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import streamlink.compat as installed
hook = runpy.run_path("dev/pyi_hooks/hook-streamlink.compat.py")["hook"]
path = Path(installed.__file__)
original = path.read_bytes()
code = compile(original, str(path), "exec")
node = SimpleNamespace(identifier="streamlink.compat", filename=str(path), code=code)
api = SimpleNamespace(module=node)
with patch("importlib.metadata.version", return_value="8.6.2"):
    hook(api)
    assert node.code is code
with tempfile.TemporaryDirectory() as temp:
    changed = Path(temp) / "compat.py"
    changed.write_bytes(original + b"# changed")
    node.filename = str(changed)
    hook(api)
    assert node.code is code
node.filename = str(path)
hook(api)
assert node.code is not code and path.read_bytes() == original
ns = {"__name__": "streamlink.compat"}
exec(node.code, ns)
def behavior(deprecated):
    caller = {"__name__": "fixture", "__spec__": SimpleNamespace(name="fixture"),
              "deprecated": deprecated, "__getattr__": lambda name: "fallback"}
    with warnings.catch_warnings(record=True) as logs:
        warnings.simplefilter("always")
        exec("deprecated({'foo': (None, 7, 'legacy'), 'alias': ('sys.version', None, 'alias')})", caller)
        assert "deprecated" not in caller
        assert caller["__getattr__"]("foo") == 7
        assert caller["__getattr__"]("alias") == sys.version
        assert caller["__getattr__"]("unknown") == "fallback"
        return [(entry.category, str(entry.message)) for entry in logs]
baseline = behavior(installed.deprecated)
with patch.object(inspect, "stack", side_effect=AssertionError("whole stack")):
    assert behavior(ns["deprecated"]) == baseline
assert installed.deprecated is not ns["deprecated"]
""")

    def test_dependency_import_uses_native_windows_metadata(self):
        self.run_child(BOOTSTRAP)

    def test_frozen_hook_precedes_setuptools_windows_metadata_queries(self):
        self.run_child(WMI_TRAP + """
from pathlib import Path
from importlib.util import find_spec
hooks = Path(find_spec('PyInstaller').origin).parent / 'hooks' / 'rthooks'
sys.frozen = True
runpy.run_path('dev/pyi_rth_pyside6_paths.py')
runpy.run_path(str(hooks / 'pyi_rth_setuptools.py'))
import platform
assert platform.win32_ver()[1]
assert not wmi_calls, wmi_calls
""")

    def test_preimported_platform_uses_native_windows_metadata(self):
        self.run_child(BOOTSTRAP.replace("runpy.run_path", "import platform\nrunpy.run_path", 1))

    def test_native_window_opens_with_isolated_state(self):
        self.check_native_window()

    def test_pythonw_window_opens_with_isolated_state(self):
        self.check_native_window(windowed=True)

    def check_native_window(self, *, windowed=False):
        self.run_child(BOOTSTRAP + """
from contextlib import ExitStack
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from ddm.app import MainWindow
app = QApplication([])
with ExitStack() as stack:
    for method in ('start_tile', 'refresh_status', 'refresh_stats', 'refresh_account',
                   'sync_danmaku', 'load_avatars_for', 'load_room_avatars',
                   'load_cached_covers', 'load_cached_avatars'):
        stack.enter_context(patch.object(MainWindow, method))
    window = MainWindow([], [], layout_id='1x1',
                        state={'settings': {'auto_update': False, 'close_behavior': 'exit'}, 'plugins_enabled': []})
    window.show()
    app.processEvents()
    assert window.isVisible()
    window.close()
    app.processEvents()
""", native=True, windowed=windowed)


if __name__ == "__main__":
    unittest.main()
