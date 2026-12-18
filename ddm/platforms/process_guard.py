"""Own a media child and stop it when the application's lifetime pipe closes.

This process is the real parent of FFmpeg, so cleanup never signals an unrelated
reused PID. Standard input/output are inherited unchanged, including FFmpeg's q.
No Qt or user configuration is imported here.
"""
import os
import select
import signal
import subprocess
import sys


def main():
    lifetime = int(sys.argv[1])
    stopped = False

    def stop(_signal, _frame):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        os.nice(5)
    except OSError:
        pass
    try:
        child = subprocess.Popen(sys.argv[2:])
    except OSError as error:
        print(str(error), file=sys.stderr)
        return 127
    try:
        while child.poll() is None and not stopped:
            ready, _, _ = select.select([lifetime], [], [], .2)
            if ready and not os.read(lifetime, 1):
                stopped = True
        if stopped and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
        code = child.wait()
        return code if code >= 0 else 128 - code
    finally:
        os.close(lifetime)


if __name__ == '__main__':
    raise SystemExit(main())
