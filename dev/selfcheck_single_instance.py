"""Offline process-level instance ownership and window activation checks."""
from contextlib import ExitStack
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['DDM_NO_SAVE'] = '1'
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from ddm.single_instance import SingleInstance


def child(root, path=None):
    app = QApplication([])
    instance = SingleInstance(app, runtime_dir=root)
    if not instance.start(path):
        print('secondary', flush=True)
        return 0
    with (Path(root) / 'owners.txt').open('a') as handle:
        handle.write(str(os.getpid()) + '\n')
    print('primary', flush=True)
    timer = QTimer()
    timer.timeout.connect(lambda: app.quit() if (Path(root) / 'stop').exists() else None)
    timer.start(20)
    QTimer.singleShot(15000, app.quit)
    result = app.exec()
    instance.close()
    return result


class SingleInstanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(prefix='ddm-instance-')))
        self.instances = []
        self.children = []

    def tearDown(self):
        for process in self.children:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=5)
        for instance in self.instances:
            instance.close()
            instance.deleteLater()
        self.app.processEvents()

    def instance(self):
        instance = SingleInstance(self.app, runtime_dir=self.root)
        self.instances.append(instance)
        return instance

    def spawn(self, *args):
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--claim', str(self.root), *args],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   encoding='utf-8', errors='replace')
        self.children.append(process)
        return process

    def wait(self, condition):
        deadline = time.monotonic() + 10
        while not condition() and time.monotonic() < deadline:
            QTest.qWait(20)
        self.assertTrue(condition(), 'Timed out waiting for instance fixture')

    def test_file_launches_queue_until_ready_then_reuse_the_owner(self):
        first = str(self.root / '模板 one.ddcut')
        second = str(self.root / ('直播切片 & 100% ' * 12 + '.ddcut'))
        owner = self.instance()
        self.assertTrue(owner.start(first))
        duplicate = self.spawn(second)
        self.wait(lambda: duplicate.poll() is not None)
        self.assertEqual(duplicate.returncode, 0, duplicate.communicate()[1])
        opened = []
        restore = Mock()
        owner.set_restore(restore, opened.append)
        self.assertEqual(opened, [first, second])
        another = self.spawn(first)
        self.wait(lambda: another.poll() is not None)
        self.assertEqual(opened, [first, second, first])
        self.assertFalse((self.root / 'owners.txt').exists())
        self.assertTrue(self.instance().start(allow_multiple=True))
        self.assertEqual(opened, [first, second, first])

    def test_only_matching_plugin_receives_file(self):
        from ddm.single_instance import open_document
        window = Mock(_closing=False)
        other = Mock(document_suffixes=('.other',))
        editor = Mock(document_suffixes=('.ddcut',))
        window.plugins.plugins = [other, editor]
        path = self.root / '切片.DDCUT'
        path.touch()
        with patch('ddm.single_instance.QMessageBox.warning') as warning:
            open_document(window, str(path))
            editor.open_document.assert_called_once_with(path)
            other.open_document.assert_not_called()
            warning.assert_not_called()
            open_document(window, str(self.root / '不存在.ddcut'))
            unknown = path.with_suffix('.json')
            unknown.touch()
            open_document(window, str(unknown))
            self.assertEqual(warning.call_count, 2)
            window.plugins.plugins = []
            open_document(window, str(path))
            self.assertEqual(warning.call_count, 3)

    def test_repeated_launch_notifies_owner_and_exits(self):
        owner = self.instance()
        self.assertTrue(owner.start())
        restore = Mock()
        owner.set_restore(restore)
        for count in range(1, 4):
            process = self.spawn()
            self.wait(lambda: process.poll() is not None)
            output, errors = process.communicate(timeout=8)
            self.assertEqual(process.returncode, 0, errors)
            self.assertEqual(output.strip(), 'secondary')
            self.wait(lambda: restore.call_count == count)
        self.assertFalse((self.root / 'owners.txt').exists())

    def test_launch_during_startup_restores_after_window_is_ready(self):
        owner = self.instance()
        self.assertTrue(owner.start())
        process = self.spawn()
        self.wait(lambda: process.poll() is not None)
        output, errors = process.communicate(timeout=8)
        self.assertEqual(process.returncode, 0, errors)
        self.assertEqual(output.strip(), 'secondary')
        self.wait(lambda: owner._pending)
        restore = Mock()
        owner.set_restore(restore)
        restore.assert_called_once()

    def test_fast_peer_acknowledges_repeated_requests(self):
        process = self.spawn()
        self.wait(lambda: (self.root / 'owners.txt').exists())
        for _ in range(10):
            self.assertFalse(self.instance().start())
        self.assertIsNone(process.poll())
        (self.root / 'stop').touch()
        output, errors = process.communicate(timeout=8)
        self.assertEqual(process.returncode, 0, errors)
        self.assertEqual(output.strip(), 'primary')

    def test_release_allows_restart_before_old_process_exits(self):
        previous = self.instance()
        self.assertTrue(previous.start())
        previous.close()
        restarted = self.instance()
        self.assertTrue(restarted.start())
        previous.close()  # Closing the former owner cannot unlock its successor.
        restore = Mock()
        restarted.set_restore(restore)
        process = self.spawn()
        self.wait(lambda: process.poll() is not None)
        process.communicate(timeout=8)
        self.wait(lambda: restore.called)

    def test_duplicate_during_restart_needs_no_gui_dispatch(self):
        owner = self.instance()
        self.assertTrue(owner.start())
        owner.begin_restart()
        duplicate = self.spawn()
        output, errors = duplicate.communicate(timeout=4)  # Keep the owner's GUI loop blocked.
        self.assertEqual(duplicate.returncode, 0, errors)
        self.assertEqual(output.strip(), 'secondary')
        owner.close()
        self.assertTrue(self.instance().start())

    def test_unresponsive_running_window_still_reports_timeout(self):
        owner = self.instance()
        self.assertTrue(owner.start())
        owner.set_restore(Mock())
        duplicate = self.spawn()
        _, errors = duplicate.communicate(timeout=9)
        self.assertNotEqual(duplicate.returncode, 0)
        self.assertIn('已运行的软件暂时未响应', errors)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows release updater')
    def test_staged_helper_owns_gap_until_its_result_or_exit(self):
        import json
        from ddm.app import _launch_update
        from ddm import app as host
        from ddm.restart_handoff import reserve_update
        owner = self.instance()
        self.assertTrue(owner.start())
        helper = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(15)'])
        self.children.append(helper)
        # A venv launcher may spawn the actual interpreter. The reservation is
        # for the executable returned by the detached launch.
        result = self.root / '.ddm-update-result.json'
        stage = Path(sys.executable).parent
        plan = self.root / 'plan.json'
        plan.write_text(json.dumps({'root': str(self.root), 'stage': str(stage),
                                    'new_exe': Path(sys.executable).name}), encoding='utf-8')
        with patch.object(host.QProcess, 'startDetached', return_value=(True, helper.pid)) as launch:
            self.assertTrue(_launch_update(str(plan), owner))
            launch.assert_called_once_with(sys.executable, ['--apply-update', str(plan)], str(stage))
        owner.close()
        for previous in ({}, {'stage': str(stage), 'helper_pid': helper.pid + 1}):
            result.write_text(json.dumps(previous))
            self.assertFalse(self.instance().start())
        result.write_text(json.dumps({'stage': str(stage), 'helper_pid': helper.pid, 'ok': True}))
        resumed = self.instance()
        self.assertTrue(resumed.start())
        resumed.close()
        reserve_update(self.root, helper.pid, sys.executable, result)
        result.unlink()
        helper.terminate()
        helper.wait(5)
        self.assertTrue(self.instance().start())

    def test_crashed_owner_does_not_block_next_launch(self):
        process = self.spawn()
        self.wait(lambda: (self.root / 'owners.txt').exists())
        process.kill()
        process.communicate(timeout=5)
        recovered = self.instance()
        self.assertTrue(recovered.start())

    def test_simultaneous_launches_create_exactly_one_owner(self):
        processes = [self.spawn() for _ in range(4)]
        self.wait(lambda: sum(process.poll() is not None for process in processes) == 3)
        owners = (self.root / 'owners.txt').read_text().splitlines()
        self.assertEqual(len(owners), 1)
        (self.root / 'stop').touch()
        for process in processes:
            output, errors = process.communicate(timeout=8)
            self.assertEqual(process.returncode, 0, errors)
        self.assertEqual(len((self.root / 'owners.txt').read_text().splitlines()), 1)

    def test_secondary_main_does_not_load_state_or_create_window(self):
        from ddm import app as host
        with (patch.object(sys, 'frozen', True, create=True),
              patch.object(host, 'QApplication', return_value=self.app),
              patch.object(host, 'SingleInstance') as guard,
              patch.object(host.config_module, 'load') as load,
              patch.object(host, 'MainWindow') as window,
              patch.object(host, 'setup_file_log') as log):
            guard.return_value.start.return_value = False
            self.assertEqual(host.main(['main.py']), 0)
            load.assert_not_called()
            window.assert_not_called()
            log.assert_not_called()

    def test_source_main_allows_repeated_startup_without_an_instance_lock(self):
        from ddm import app as host

        class ReachedStateLoad(Exception):
            pass

        with (patch.object(sys, 'frozen', False, create=True),
              patch.object(host, 'QApplication', return_value=self.app),
              patch.object(host, 'SingleInstance') as guard,
              patch.object(host, 'setup_file_log'),
              patch.object(host.config_module, 'load', side_effect=ReachedStateLoad) as load):
            # Stop at synthetic state loading, before any user data or windows.
            for _ in range(2):
                with self.assertRaises(ReachedStateLoad):
                    host.main(['main.py'])
            self.assertEqual(load.call_count, 2)
            guard.assert_not_called()


if __name__ == '__main__':
    if sys.argv[1:2] == ['--claim']:
        raise SystemExit(child(*sys.argv[2:]))
    unittest.main()
