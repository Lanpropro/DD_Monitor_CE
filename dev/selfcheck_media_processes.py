"""Background media lifetime with synthetic children; no accounts or media."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ddm.platforms import processes


class MediaProcessTests(unittest.TestCase):
    def test_other_platforms_preserve_popen_contract(self):
        with patch.object(sys, 'platform', 'win32'), patch.object(subprocess, 'Popen') as launch:
            result = processes.popen(['fixture'], stdin=subprocess.PIPE, creationflags=42)
            launch.assert_called_once_with(['fixture'], stdin=subprocess.PIPE, creationflags=42)
            self.assertIs(result, launch.return_value)

    @unittest.skipUnless(sys.platform == 'darwin', 'Mac process guardian')
    def test_stdin_stdout_and_exit_code_are_preserved(self):
        with processes.popen([sys.executable, '-c',
                'import sys; print(sys.stdin.readline().strip()); sys.exit(7)'],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            output, error = child.communicate(b'q\n', timeout=10)
            self.assertEqual(child.returncode, 7, error)
            self.assertEqual(output, b'q\n')
            self.assertIsNone(child._lifetime_fd)

    @unittest.skipUnless(sys.platform == 'darwin', 'Mac process guardian')
    def test_kill_terminates_the_media_process_group(self):
        with processes.popen([sys.executable, '-u', '-c',
                'import time; print("ready",flush=True); time.sleep(30)'],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as child:
            self.assertEqual(child.stdout.readline(), b'ready\n')
            child.kill()
            self.assertLess(child.wait(timeout=10), 0)
            self.assertIsNone(child._lifetime_fd)

    @unittest.skipUnless(sys.platform == 'darwin', 'Mac process guardian')
    def test_crashed_owner_does_not_leave_an_orphan(self):
        with tempfile.TemporaryDirectory(prefix='ddm-media-owner-') as directory:
            marker = Path(directory) / 'child.pid'
            child_code = 'import os,sys,time; from pathlib import Path; Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(30)'
            parent_code = ('import sys,time,subprocess; from ddm.platforms.processes import popen; '
                           'p=popen([sys.executable,"-c",sys.argv[1],sys.argv[2]],stdin=subprocess.DEVNULL); '
                           'time.sleep(30)')
            owner = subprocess.Popen([sys.executable, '-c', parent_code, child_code, str(marker)],
                                     cwd=str(Path(__file__).resolve().parents[1]))
            try:
                deadline = time.monotonic() + 10
                while not marker.exists() and time.monotonic() < deadline:
                    time.sleep(.05)
                self.assertTrue(marker.exists(), 'Synthetic media child did not start')
                pid = int(marker.read_text())
                owner.kill()
                owner.wait(timeout=5)
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    try:
                        os.kill(pid, 0)
                    except ProcessLookupError:
                        break
                    time.sleep(.05)
                else:
                    self.fail('Guardian failed to reap its media child after the owner was killed')
            finally:
                if owner.poll() is None:
                    owner.kill()
                    owner.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
