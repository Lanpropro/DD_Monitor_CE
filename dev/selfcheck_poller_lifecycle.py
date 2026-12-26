"""Exercise reusable polling threads and delayed completion of one-shot workers."""
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DDM_NO_SAVE", "1")

from PySide6.QtCore import (QCoreApplication, QEvent, QObject, QThread, Signal,
                           qInstallMessageHandler)
from shiboken6 import isValid
from ddm import app as app_module
from ddm.room_status import RoomStatus


class ControlledPoller(QThread):
    updated = Signal(dict)
    failed = Signal(str)
    instances = []

    def __init__(self, room_ids, parent=None, **kwargs):
        super().__init__(parent)
        self.room_ids = room_ids
        self.entered = threading.Event()
        self.release = threading.Event()
        if len(self.instances) % 2 == 0:
            self.release.set()
        self.instances.append(self)

    def run(self):
        self.entered.set()
        self.release.wait(5)


class Window(QObject):
    refresh_stats = app_module.MainWindow.refresh_stats
    refresh_status = app_module.MainWindow.refresh_status
    _on_stats_finished = app_module.MainWindow._on_stats_finished
    _on_poller_finished = app_module.MainWindow._on_poller_finished

    def __init__(self):
        super().__init__()
        self.settings = {}
        self._closing = False
        self._stats_poller = None
        self._poller = None
        self._refresh_queued = False
        self.plugins = SimpleNamespace(platforms={})
        self.room_status = RoomStatus(self)
        room = {"room_id": "7001", "live": True}
        self.wall = SimpleNamespace(tiles=[SimpleNamespace(room=room)])
        self.refreshing = True
        self.sidebar = SimpleNamespace(rooms=lambda: [room],
                                       set_refreshing=self.set_refreshing)

    def set_refreshing(self, value):
        self.refreshing = value

    def _on_stats_updated(self, _stats):
        pass

    def _on_status_updated(self, _status):
        pass

    def _on_status_failed(self, _reason):
        pass


def drain(app):
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def child(kind):
    qInstallMessageHandler(lambda _kind, _context, message: print(message, flush=True))
    app = QCoreApplication([])
    attribute = "_stats_poller" if kind == "stats" else "_poller"
    with patch.object(app_module, "StatsPoller", ControlledPoller), \
            patch.object(app_module, "StatusPoller", ControlledPoller):
        for _ in range(6):
            window = Window()
            refresh = window.refresh_stats if kind == "stats" else window.refresh_status
            refresh()
            first = getattr(window, attribute)
            assert first.wait(1000), "First round must finish before its queued callback"
            refresh()  # Main thread has not delivered first.finished yet.
            current = getattr(window, attribute)
            assert current is not first and current.entered.wait(1)
            if kind == "status":
                window._refresh_queued = True
            try:
                drain(app)  # Old code deletes the running current thread here (Qt fatal).
                assert not isValid(first), "Finished round must be deleted"
                assert isValid(current) and current.isRunning()
                assert getattr(window, attribute) is current
                if kind == "status":
                    assert window.refreshing, "Old completion must not end the new refresh UI"
                    assert window._refresh_queued, "Old completion must not consume the queued refresh"
                count = len(ControlledPoller.instances)
                refresh()
                assert len(ControlledPoller.instances) == count, "No overlapping third round"
                window._closing = True
                window._refresh_queued = True
            finally:
                current.release.set()
                assert current.wait(1000)
            drain(app)
            assert getattr(window, attribute) is None
            assert not isValid(current)
            refresh()
            assert len(ControlledPoller.instances) == count, "Closing must not start another round"
    print(f"PASS: {kind} delayed completion, next-round ownership and closing (six rounds)")


def reuse(rounds):
    from ddm import bili, bili_workers

    app = QCoreApplication([])
    window = Window()
    results = []
    window._on_status_updated = lambda status: results.append(('status', list(status)))
    window._on_stats_updated = lambda stats: results.append(('stats', list(stats)))
    clock = SimpleNamespace(monotonic=time.monotonic, sleep=lambda _: None)
    process = None
    if rounds >= 1000:
        import psutil
        process = psutil.Process()

    def sample(index):
        if process:
            print(index, 'rss', process.memory_info().rss, 'threads', process.num_threads(),
                  'children', len(window.children()), flush=True)

    def finish():
        deadline = time.monotonic() + 5
        while window._poller is not None or window._stats_poller is not None:
            assert time.monotonic() < deadline, 'missing finished delivery'
            drain(app)
            time.sleep(0)

    with patch.object(bili, '_rooms_status_base', lambda ids: ({rid: {'live': True} for rid in ids}, {})), \
            patch.object(bili, '_fill_faces', lambda *_: None), \
            patch.object(bili, 'room_stats', lambda _: {'online_text': '1'}), \
            patch.object(bili_workers, 'time', clock):
        sample(0)
        for index in range(rounds):
            room = str(7001 + index % 2)
            window.wall.tiles[0].room['room_id'] = room
            window.refresh_status()
            window.refresh_stats()
            if not index:
                status, stats = window._poller, window._stats_poller
            assert window._poller is status and window._stats_poller is stats, 'poller replaced'
            assert status.wait(3000) and stats.wait(3000)
            if index == 0:
                # The native threads have stopped, but GUI completion is still queued.
                window.refresh_stats()
                window.refresh_status(force=True)
                window.refresh_status(force=True)
                if window._poller is not status or window._stats_poller is not stats:
                    finish()
                    raise AssertionError('replacement before queued completion')
                window.wall.tiles[0].room['room_id'] = '7003'
            finish()
            assert sorted(results) == sorted([('status', [room]), ('stats', [room])] +
                                             ([('status', ['7003'])] if not index else [])), results
            results.clear()
            assert len(window.findChildren(QThread)) == 2
            if index == 0 or (index + 1) % 1000 == 0:
                sample(index + 1)

        platform = SimpleNamespace(rooms_status=lambda ids: {ids[0]: {'live': True}})
        window.plugins.platforms = {'demo': platform}
        window.wall.tiles[0].room['room_id'] = 'demo:1'
        window.refresh_status()
        assert window._poller is status and status.platforms == {'demo': platform}
        finish()
        assert results == [('status', ['demo:1'])] and not status.platforms
        # Closing with both workers in flight must skip remaining work and a forced refresh.
        entered = threading.Barrier(3)
        release = threading.Event()
        def pending(*args):
            entered.wait(timeout=5)
            release.wait(timeout=5)
            return {}, {}

        window.wall.tiles[0].room['room_id'] = '7001'
        with patch.object(bili, '_rooms_status_base', pending), patch.object(bili, 'room_stats', pending):
            window.refresh_status()
            window.refresh_stats()
            window.refresh_status(force=True)
            entered.wait(timeout=5)
            window._closing = True
            status.requestInterruption()
            stats.requestInterruption()
            release.set()
            finish()
        window.refresh_status()
        window.refresh_stats()
        assert window._poller is window._stats_poller is None
        window.deleteLater()
        drain(app)
        assert not isValid(status) and not isValid(stats)
    print(f'PASS: {rounds} paired polls, queued refresh, room/platform changes and destruction')


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--child":
        child(sys.argv[2])
        return
    reuse(int(sys.argv[2]) if sys.argv[1:2] == ['--rounds'] else 32)
    for kind in ("stats", "status"):
        result = subprocess.run([sys.executable, "-X", "utf8", __file__, "--child", kind],
                                cwd=ROOT, capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, (kind, result.returncode, result.stdout, result.stderr)
        print(result.stdout.strip())


if __name__ == "__main__":
    main()
