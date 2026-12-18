"""Background media subprocesses with a parent-owned lifetime on macOS."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading


class _MacProcess(subprocess.Popen):
    def __init__(self, command, **options):
        self._lifetime_lock = threading.Lock()
        read_fd, write_fd = os.pipe()
        self._lifetime_fd = write_fd
        try:
            super().__init__([sys.executable, str(Path(__file__).with_name('process_guard.py')),
                              str(read_fd), *command], pass_fds=(read_fd,),
                             start_new_session=True, **options)
        except BaseException:
            self._close_lifetime()
            raise
        finally:
            os.close(read_fd)

    def _close_lifetime(self):
        with self._lifetime_lock:
            fd = getattr(self, '_lifetime_fd', None)
            if fd is not None:
                self._lifetime_fd = None
                os.close(fd)

    def poll(self):
        result = super().poll()
        if result is not None:
            self._close_lifetime()
        return result

    def wait(self, timeout=None):
        try:
            return super().wait(timeout=timeout)
        finally:
            if self.returncode is not None:
                self._close_lifetime()

    def send_signal(self, sig):
        if self.poll() is None:
            try:
                os.killpg(self.pid, sig)
            except ProcessLookupError:
                pass

    def terminate(self):
        self.send_signal(signal.SIGTERM)

    def kill(self):
        self.send_signal(signal.SIGKILL)

    def __del__(self):
        self._close_lifetime()
        super().__del__()


def popen(command, **options):
    if sys.platform == 'darwin':
        return _MacProcess(command, **options)
    return subprocess.Popen(command, **options)
