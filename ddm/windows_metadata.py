"""Use Python's native Windows version fallback during application startup."""
import platform


def use_native_windows_metadata():
    if hasattr(platform, "_wmi_query"):
        platform._wmi_query = _skip_wmi_query


def _skip_wmi_query(*_args):
    raise OSError("WMI metadata queries are disabled in the app process")
