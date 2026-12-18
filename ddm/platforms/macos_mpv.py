"""Keep Cocoa's main queue free while libmpv initializes/destroys its NSView.

mpv's macvk output uses dispatch_sync(main). GUI-thread synchronous property
reads and commands can deadlock against that dispatch. Observe properties and
queue writes/commands; only shutdown waits, while servicing the Qt event loop.
"""
import ctypes
from concurrent.futures import Future
import threading

import mpv


class MacMpv:
    def __init__(self, **options):
        from .runtime import prepare_mpv_runtime
        prepare_mpv_runtime()
        object.__setattr__(self, '_core', mpv.MPV(**options))
        object.__setattr__(self, '_cache', {})
        object.__setattr__(self, '_observed', set())
        object.__setattr__(self, '_closed', False)

    def __getattr__(self, name):
        if self._closed:
            return None
        prop = name.replace('_', '-')
        if prop not in self._observed:
            self._observed.add(prop)
            try:
                self._core.observe_property(prop, lambda key, value: self._cache.__setitem__(key, value))
            except Exception:
                self._observed.discard(prop)
                raise
        return self._cache.get(prop)

    def __setattr__(self, name, value):
        if name.startswith('_'):
            object.__setattr__(self, name, value)
            return
        if self._closed:
            return
        prop = name.replace('_', '-').encode('utf-8')
        # python-mpv 1.0.8 exposes libmpv's asynchronous property API. libmpv
        # copies input nodes before returning, so temporaries stay alive here.
        if isinstance(value, dict):
            owners = mpv._make_node_str_map(value)
            fmt, pointer = mpv.MpvFormat.NODE, owners[3]
        elif isinstance(value, (list, set)):
            owners = mpv._make_node_str_list(value)
            fmt, pointer = mpv.MpvFormat.NODE, owners[3]
        else:
            owners = ctypes.c_char_p(mpv._mpv_coax_proptype(value))
            fmt, pointer = mpv.MpvFormat.STRING, ctypes.byref(owners)
        mpv._mpv_set_property_async(self._core._event_handle, 0, prop, fmt, pointer)

    def command(self, *args, **kwargs):
        return self.command_async(*args, **kwargs)

    def command_async(self, *args, **kwargs):
        if not self._closed:
            return self._core.command_async(*args, **kwargs)
        future = Future()
        future.set_exception(RuntimeError('Player has been released'))
        return future

    def terminate(self):
        if self._closed:
            return
        self._closed = True
        from PySide6.QtCore import QEventLoop, QTimer
        completed = threading.Event()
        errors = []

        def destroy():
            try:
                self._core.terminate()
            except Exception as error:
                errors.append(error)
            finally:
                completed.set()

        worker = threading.Thread(target=destroy, name='ddm-mac-mpv-close', daemon=True)
        worker.start()
        loop = QEventLoop()
        timer = QTimer(loop)
        timer.setInterval(10)
        timer.timeout.connect(lambda: loop.quit() if completed.is_set() else None)
        timer.start()
        if not completed.is_set():
            loop.exec(QEventLoop.ExcludeUserInputEvents)
        timer.stop()
        worker.join()
        self._cache.clear()
        if errors:
            raise errors[0]
