"""Platform policy without Qt, account data or native library side effects."""
from pathlib import Path
import os
import sys


def user_data_home():
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/DDMonitorCE"
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "DDMonitorCE"


def playback_options(silent=False):
    if sys.platform == "win32":
        return dict(vo="gpu", gpu_api="d3d11", gpu_context="d3d11",
                    ao="null" if silent else "wasapi")
    if sys.platform == "darwin":
        # libmpv interprets Qt's native ID as an NSView pointer. macvk embeds
        # its Metal layer in that view; never launch a separate mpv process.
        return dict(vo="gpu", gpu_api="vulkan", gpu_context="macvk", macos_render_timer="system",
                    ao="null" if silent else "coreaudio")
    return dict(vo="gpu", ao="null" if silent else "auto")


def decode_modes():
    common = (("自动解码（推荐）", "auto"), ("软件解码（CPU）", "none"))
    if sys.platform == "darwin":
        return (common[0], ("兼容硬解（回传内存）", "videotoolbox-copy"),
                common[1], ("VideoToolbox 硬件解码", "videotoolbox"))
    if sys.platform == "win32":
        return (common[0], ("兼容硬解（回传内存）", "d3d11va-copy"), common[1],
                ("D3D11VA 显卡解码", "d3d11va"), ("DXVA2 显卡解码（旧设备）", "dxva2"))
    return common


def screen_awake_supported():
    return sys.platform in ("win32", "darwin")


def native_app_updates_supported():
    # Published app manifests and installers currently contain Windows binaries.
    return sys.platform == "win32"


def prepare_gui_runtime():
    """Let the application restore its own layout, without Cocoa Resume dialogs.

    Use the volatile argument domain only: never change the user's Python or
    system preferences. A crashed test/older build must not block the next
    launch with Apple's saved-window recovery modal.
    """
    if sys.platform == 'darwin':
        from .qt_browser_lifetime import install
        install()
        from Foundation import NSArgumentDomain, NSUserDefaults
        defaults = NSUserDefaults.standardUserDefaults()
        values = dict(defaults.volatileDomainForName_(NSArgumentDomain) or {})
        values.update(ApplePersistenceIgnoreState=True, NSQuitAlwaysKeepsWindows=False)
        defaults.setVolatileDomain_forName_(values, NSArgumentDomain)


def prepare_mpv_runtime():
    """libmpv requires decimal dots, even after Qt adopts the system locale.

    Change only numeric parsing; keep messages, dates and text localization.
    Call immediately before each core creation because QApplication can reset it.
    """
    import locale
    locale.setlocale(locale.LC_NUMERIC, 'C')
