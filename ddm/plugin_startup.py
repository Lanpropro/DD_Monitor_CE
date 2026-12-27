"""在窗口构建期间准备本体随附的依赖，插件仍由 PluginManager 在主线程加载。"""
from importlib import import_module
from pathlib import Path
import sys
from threading import Lock, Thread
import time

from . import startup_timing


# Only host-supplied modules. Never construct an import name from plugin data.
_DOMESTIC = ('douyin', 'douyu', 'huya')
_GLOBAL = ('chzzk', 'twitch', 'youtube')
_PROVIDERS = {**{f'{kind}_live': (kind,) for kind in (*_DOMESTIC, *_GLOBAL)},
              'domestic_live': _DOMESTIC, 'global_live': _GLOBAL}


_root_lock = Lock()


def _prepare_root():
    # Serialize only the required root import and rollback, never plugin code or
    # the adapter loop. A normal import after a transient error gets a clean root.
    with _root_lock:
        if 'streamlink' in sys.modules:
            return True, 0
        initial = {k for k in tuple(sys.modules) if k.startswith('streamlink.')}
        try:
            import_module('streamlink')
        except Exception as error:
            startup_timing.import_issue(0, error)
            cleared = 0
            # Importlib removes the failed parent only. Cached children are not
            # reattached to a fresh parent, e.g. streamlink.utils.args.
            for key, value in sys.modules.copy().items():
                if 'streamlink' in sys.modules:
                    break
                if (key.startswith('streamlink.') and key not in initial
                        and value is not None and sys.modules.get(key) is value):
                    del sys.modules[key]
                    cleared += 1
            return False, cleared
        return True, 0


def prepare_provider(name):
    # The enabled set may change during migration. Do not re-execute an entry
    # module or its registration hooks to retry a dependency.
    if name in _PROVIDERS:
        _prepare_root()


def warm_dependencies(directory, enabled):
    selected = [key for key in _PROVIDERS if enabled is None or key in enabled]
    if not selected:
        return None

    def prepare():
        root = Path(directory)
        adapters = set()
        for key in selected:
            try:
                if ((root / '.uninstall' / key).is_dir() or (root / '.updates' / key).is_dir()
                        or not (root / key / 'plugin.py').is_file()):
                    continue
            except OSError:
                continue
            adapters.update(_PROVIDERS[key])
        if not adapters:
            return
        start = time.perf_counter()
        ok, cleared = _prepare_root()
        failed = int(not ok)
        if ok:
            for adapter in sorted(adapters):
                try:
                    import_module('streamlink.plugins.' + adapter)
                except Exception as error:
                    failed += 1
                    startup_timing.import_issue(0, error)
        startup_timing.response('preload selected=%d failed=%d cleared=%d elapsed_ms=%.1f',
                                len(adapters), failed, cleared, (time.perf_counter() - start) * 1000)

    worker = Thread(target=prepare, name='plugin-dependencies', daemon=True)
    worker.start()
    return worker
