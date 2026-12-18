"""caffeinate assertions are owned by a child process, released on app exit."""
import os
import subprocess


class ScreenAwake:
    def __init__(self):
        self._process = None

    def set_enabled(self, enabled):
        process = self._process
        if enabled:
            if process is None or process.poll() is not None:
                self._process = subprocess.Popen(
                    ["/usr/bin/caffeinate", "-di", "-w", str(os.getpid())],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL)
        elif process is not None:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            self._process = None
