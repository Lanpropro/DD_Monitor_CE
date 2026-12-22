"""Exercise application logging with temporary data and fake startup imports only."""
import io
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ddm import diagnostics


class LoggingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.addCleanup(diagnostics.close)

    def test_fatal_trace_keeps_faulting_thread_when_watchdog_takes_over(self):
        from ddm import watchdog
        with patch("faulthandler.enable") as enable:
            session = diagnostics.start(self.directory)
            guard = watchdog.UiWatchdog(session.crash_path)
            try:
                guard.start()
                self.assertEqual(len(enable.call_args_list), 2)
                for call in enable.call_args_list:
                    self.assertIs(call.kwargs["all_threads"], False)
            finally:
                guard.stop()

    def test_streams_logging_tracebacks_and_disk_redaction(self):
        console = io.StringIO()
        with patch.object(sys, "stdout", console), patch.object(sys, "stderr", None):
            session = diagnostics.start(self.directory)
            print("[平台诊断] 阶段=source_request")
            sys.stdout.write("partial ")
            sys.stdout.write('{"token": "SECRET_JSON"}\n')
            print("Authorization: Bearer SECRET_AUTH", file=sys.stderr)
            print("Cookie: SESSDATA=SECRET_COOKIE; bili_jct=SECRET_CSRF", file=sys.stderr)
            print("wss://example.com/live?sign=SECRET_URL")
            logging.getLogger("platform").info("[取流失败] fixture")
            try:
                raise RuntimeError("password=SECRET_EXCEPTION")
            except RuntimeError:
                logging.getLogger("platform").exception("test exception")
            sys.stderr.write("without newline")
            session.close()
        contents = Path(session.path).read_text(encoding="utf-8")
        self.assertNotIn("SECRET_", contents)
        for message in ("阶段=source_request", "partial", "[取流失败]", "Traceback", "without newline"):
            self.assertIn(message, contents)
        self.assertIn("SECRET_JSON", console.getvalue())

    def test_rotation_retention_and_stable_crash_descriptor(self):
        old = self.directory / "ddm-2000-01-01.log.1"
        old.write_text("expired")
        os.utime(old, (0, 0))
        unrelated = self.directory / "other.log"
        unrelated.write_text("keep")
        os.utime(unrelated, (0, 0))
        crash_path = self.directory / f"ddm-crash-{os.getpid()}.log"
        crash_path.write_text("previous crash\n" * 50)
        with patch.object(diagnostics, "MAX_BYTES", 256):
            session = diagnostics.start(self.directory)
            descriptor = session.crash_handle.fileno()
            for _ in range(25):
                session.logger.info("x" * 120)
            session.crash_handle.write("crash descriptor still open\n")
            session.close()
        self.assertFalse(old.exists())
        self.assertTrue(unrelated.exists())
        self.assertTrue(Path(session.path + ".1").exists())
        self.assertLessEqual(len(list(self.directory.glob(Path(session.path).name + "*"))), 6)
        self.assertGreaterEqual(descriptor, 0)
        self.assertEqual(Path(session.crash_path), crash_path)
        self.assertIn("still open", Path(session.crash_path).read_text())
        self.assertIn("previous crash", Path(session.crash_path + ".1").read_text())

    def test_rotation_error_does_not_deadlock_concurrent_stderr(self):
        # Reproduce GUI stderr -> handler versus decoder handler -> stderr.
        # A child process bounds a failure without leaving blocked test threads.
        program = """
import io, logging, os, sys, threading
from logging.handlers import RotatingFileHandler
sys.path.insert(0, sys.argv[1])
from ddm.diagnostics import _StreamMirror

handler_entered = threading.Event()
gui_logging = threading.Event()
errors = []
class FailingRotation(RotatingFileHandler):
    def shouldRollover(self, record):
        if record.getMessage() == 'decoder warning':
            handler_entered.set()
            if not gui_logging.wait(2):
                raise RuntimeError('GUI did not enter logging')
            raise PermissionError('fixture rotation denied')
        return False

logger = logging.getLogger('mirror-lock-regression')
logger.setLevel(logging.INFO)
logger.propagate = False
handler = FailingRotation(sys.argv[2], encoding='utf-8')
logger.addHandler(handler)
def observe_gui(record):
    if record.getMessage() == 'qt warning':
        gui_logging.set()
    return True
logger.addFilter(observe_gui)
console = io.StringIO()
mirror = _StreamMirror(console, logger, 'stderr')
sys.stderr = mirror
def run(action):
    try:
        action()
    except BaseException as error:
        errors.append(repr(error))
decoder = threading.Thread(target=run, args=(lambda: logger.warning('decoder warning'),), daemon=True)
gui = threading.Thread(target=run, args=(lambda: mirror.write('qt warning\\n'),), daemon=True)
decoder.start()
assert handler_entered.wait(2), 'decoder did not acquire handler'
gui.start()
decoder.join(2)
gui.join(2)
if decoder.is_alive() or gui.is_alive():
    os._exit(2)
sys.stderr = sys.__stderr__
assert not errors, errors
assert gui_logging.is_set()
assert 'fixture rotation denied' in console.getvalue()
logger.warning('logging still usable')
handler.close()
"""
        logfile = self.directory / 'rotation-error.log'
        result = subprocess.run([sys.executable, "-c", program, str(ROOT), str(logfile)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        contents = logfile.read_text(encoding='utf-8')
        self.assertIn('qt warning', contents)
        self.assertIn('logging still usable', contents)

    def test_stream_mirror_keeps_partial_lines_and_reentrant_output(self):
        console = io.StringIO()
        lines = []
        class ReentrantLogger:
            def log(self, level, message, line, **kwargs):
                lines.append((level, line))
                if line != 'tail':
                    mirror.write('nested output\n')
        mirror = diagnostics._StreamMirror(console, ReentrantLogger(), 'stderr')
        self.assertEqual(mirror.write('first'), 5)
        mirror.write(' line\nsecond\ntail')
        mirror.flush()
        self.assertEqual(lines, [(logging.WARNING, 'first line'),
                                 (logging.WARNING, 'second'), (logging.WARNING, 'tail')])
        self.assertIn('nested output', console.getvalue())

    def test_unwritable_destination_falls_back_without_changing_config(self):
        blocked = self.directory / "file"
        blocked.write_text("not a directory")
        with patch.object(diagnostics.tempfile, "gettempdir", return_value=str(self.directory)):
            session = diagnostics.start(blocked / "logs")
        self.assertEqual(session.directory, self.directory / "DDMonitorCE-startup-logs")

    def test_early_import_failure_and_uncaught_thread_exception(self):
        # Execute the real entry point; replace config/app imports before Qt or accounts load.
        program = """
import importlib.util, runpy, sys, threading, types
from pathlib import Path
root, data = sys.argv[1:]
sys.path.insert(0, root)
config = types.ModuleType('ddm.config')
config.initialize_paths = lambda: None
config.data_root = lambda: data
sys.modules['ddm.config'] = config
class FailApp:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'ddm.app':
            return importlib.util.spec_from_loader(fullname, self)
    def create_module(self, spec):
        return None
    def exec_module(self, module):
        # The finder holds Python's import lock; run the thread in the loader.
        thread = threading.Thread(target=fail)
        thread.start()
        thread.join()
        raise ImportError('fixture Qt import failure token=SECRET_IMPORT')
def fail():
    raise RuntimeError('fixture thread failure token=SECRET_THREAD')
sys.meta_path.insert(0, FailApp())
runpy.run_path(str(Path(root) / 'main.py'), run_name='__main__')
"""
        result = subprocess.run([sys.executable, "-c", program, str(ROOT), str(self.directory)],
                                capture_output=True, text=True, timeout=20)
        self.assertNotEqual(result.returncode, 0)
        contents = next((self.directory / "logs").glob("ddm-20*.log")).read_text(encoding="utf-8")
        self.assertIn("fixture Qt import failure", contents)
        self.assertIn("fixture thread failure", contents)
        self.assertNotIn("SECRET_", contents)

    def test_helper_entries_do_not_initialize_main_log_or_read_config(self):
        program = """
import runpy, sys, types
root, option = sys.argv[1:]
sys.path.insert(0, root)
module = types.ModuleType('ddm.settings_process' if option == '--settings-worker' else 'ddm.update_install')
def helper(*args):
    assert 'ddm.config' not in sys.modules
    assert 'ddm.diagnostics' not in sys.modules
    return 17
module.run_worker = module.run_helper = module.run_elevated_helper = helper
sys.modules[module.__name__] = module
sys.argv = ['main.py', option] + ([] if option == '--settings-worker' else ['fixture'])
runpy.run_path(root + '/main.py', run_name='__main__')
"""
        for option in ("--settings-worker", "--apply-update", "--apply-update-elevated"):
            with self.subTest(option=option):
                result = subprocess.run([sys.executable, "-c", program, str(ROOT), option],
                                        capture_output=True, timeout=20)
                self.assertEqual(result.returncode, 17, result.stderr)

    @unittest.skipUnless(sys.platform == "win32", "Windows OpenSSL DLL search order")
    def test_source_startup_prefers_the_python_openssl_pair(self):
        program = """
import os, runpy, sys, types
from pathlib import Path
root, fixture = map(Path, sys.argv[1:])
sys.path.insert(0, str(root))
sys.base_prefix = str(fixture)
python_dlls = fixture / 'DLLs'
python_dlls.mkdir()
foreign_path = str(fixture / 'foreign-runtime') + os.pathsep + os.environ['PATH']
os.environ['PATH'] = foreign_path

config = types.ModuleType('ddm.config')
config.initialize_paths = lambda: None
sys.modules['ddm.config'] = config
app = types.ModuleType('ddm.app')
app.main = lambda: None
sys.modules['ddm.app'] = app
entry = str(root / 'main.py')

(python_dlls / 'libssl-3-x64.dll').touch()
runpy.run_path(entry, run_name='bootstrap')
assert os.environ['PATH'] == foreign_path

(python_dlls / 'libcrypto-3-x64.dll').touch()
for _ in range(2):
    runpy.run_path(entry, run_name='bootstrap')
    assert os.environ['PATH'] == str(python_dlls) + os.pathsep + foreign_path
"""
        result = subprocess.run([sys.executable, "-c", program, str(ROOT), str(self.directory)],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_bad_data_location_keeps_error_and_writes_fallback_log(self):
        program = """
import runpy, sys, tempfile, types
root, data = sys.argv[1:]
sys.path.insert(0, root)
tempfile.tempdir = data
config = types.ModuleType('ddm.config')
def initialize():
    raise OSError('fixture missing data folder')
config.initialize_paths = initialize
sys.modules['ddm.config'] = config
widgets = types.ModuleType('PySide6.QtWidgets')
widgets.QApplication = lambda args: None
widgets.QMessageBox = types.SimpleNamespace(critical=lambda *args: None)
sys.modules['PySide6'] = types.ModuleType('PySide6')
sys.modules['PySide6.QtWidgets'] = widgets
runpy.run_path(root + '/main.py', run_name='__main__')
"""
        result = subprocess.run([sys.executable, "-c", program, str(ROOT), str(self.directory)],
                                capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 1, result.stderr)
        contents = next((self.directory / "DDMonitorCE-startup-logs").glob("ddm-20*.log")).read_text(encoding="utf-8")
        self.assertIn("fixture missing data folder", contents)


if __name__ == "__main__":
    unittest.main()
