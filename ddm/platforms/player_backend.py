"""Create the native playback backend behind one replaceable factory."""
import sys


def create_mpv(**options):
    from .runtime import prepare_mpv_runtime
    prepare_mpv_runtime()
    if sys.platform == 'darwin':
        from .macos_mpv import MacMpv
        return MacMpv(**options)
    import mpv
    return mpv.MPV(**options)
