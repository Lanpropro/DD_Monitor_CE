"""Avoid a full traceback and realpath scan in the pinned frozen Streamlink only."""
from hashlib import sha256
from importlib import metadata
from pathlib import Path


def hook(hook_api):
    module = hook_api.module
    if module.identifier != 'streamlink.compat' or not module.filename or not module.code:
        return
    try:
        if metadata.version('streamlink') != '8.6.1':
            return
        source = Path(module.filename).read_bytes()
    except (metadata.PackageNotFoundError, OSError):
        return
    if sha256(source).hexdigest() != '7b4944078beb23bb894af0d249808779fac5fba23448b75e09f659c6fb8b3fd6':
        return
    # deprecated() only uses its direct caller's module globals. Keep the
    # function, warning stack level and installed package source intact.
    lookup = b'inspect.stack()[1].frame.f_globals'
    if source.count(lookup) == 1:
        module.code = compile(source.replace(lookup, b'sys._getframe(1).f_globals'),
                              module.code.co_filename, 'exec', dont_inherit=True)
