"""FFmpeg input/output arguments, file naming and container selection."""
from __future__ import annotations
import errno
from functools import lru_cache
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit
from . import config
from .encoders import gop_args, resolve_encoder, segment_extension, segment_format


SEGMENT_SECONDS = 10


def _shared_program(program: Path) -> bool:
    if program.drive.startswith('\\\\'):
        return True
    for name in ('ProgramFiles', 'ProgramFiles(x86)', 'ProgramW6432', 'ProgramData', 'PUBLIC'):
        root = os.environ.get(name)
        if root and program.is_relative_to(root):
            return True
    if os.name != 'nt':
        return False
    # All-users Setup can also be installed outside Program Files.
    import winreg
    key = r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\DDMonitorCE_is1'
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as install:
            return Path(winreg.QueryValueEx(install, 'InstallLocation')[0]).resolve() == program
    except FileNotFoundError:
        return False
    except OSError:
        return True


@lru_cache(maxsize=1)
def _program_recordings_writable(folder: Path) -> bool:
    # Test directory and file creation without creating the real output folder.
    try:
        if _shared_program(folder.parent) or folder.is_symlink() or folder.is_junction():
            return False
        parent = folder if folder.exists() else folder.parent
        with tempfile.TemporaryDirectory(dir=parent) as probe:
            with tempfile.NamedTemporaryFile(dir=folder if parent == folder else probe):
                pass
        return True
    except OSError as error:
        # A full disk must hit the recording space guard, never silently switch drives.
        return error.errno == errno.ENOSPC


def default_recording_directory(*, refresh=False) -> Path:
    from PySide6.QtCore import QStandardPaths

    program = Path(config.REPO).resolve()
    system = os.environ.get('SystemDrive') or Path(os.environ.get('SystemRoot', 'C:/Windows')).drive
    folder = program / 'recordings'
    # Status polling and plugin options share the probe. Recheck before new writes.
    if refresh:
        _program_recordings_writable.cache_clear()
    if program.drive.casefold() != system.casefold() and _program_recordings_writable(folder):
        return folder
    videos = QStandardPaths.writableLocation(QStandardPaths.MoviesLocation)
    return (Path(videos) if videos else Path.home() / 'Videos') / 'DD监控室CE'


def recording_directory(settings: dict, *, refresh=False) -> str:
    return str(settings.get('recording_dir') or '').strip() or str(default_recording_directory(refresh=refresh))


def ffmpeg_path(settings: dict | None = None) -> str:
    """发布包优先用自带的 FFmpeg；源码运行可从 PATH 找。"""
    name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    adjacent = Path(config.REPO) / name
    return str(adjacent) if adjacent.is_file() else (shutil.which(name) or "")


def clip_export_error(error: Exception) -> str:
    if isinstance(error, (FileExistsError, NotADirectoryError)):
        return '保存路径与文件冲突，请检查录像目录'
    if isinstance(error, PermissionError):
        return '保存回放时访问被拒绝，请检查录像目录权限'
    reason = getattr(error, 'strerror', None) or str(error)
    return f'导出即时回放失败：{reason}'


def safe_name(name: str) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return value[:80] or "直播"


def output_path(folder: Path, name: str, extension: str) -> Path:
    base = (safe_name(name) + "_" + time.strftime("%Y-%m-%d_%H-%M-%S")
            + f"_{time.time_ns() % 1_000_000_000:09d}")
    result = folder / f"{base}.{extension}"
    index = 2
    while result.exists():
        result = folder / f"{base}_{index}.{extension}"
        index += 1
    return result


def input_args(url: str, headers: dict, *, reconnect: bool = True) -> list[str]:
    args = ["-hide_banner", "-loglevel", "warning"]
    if url.lower().startswith(("http://", "https://")):
        if urlsplit(url).path.lower().endswith(".flv"):
            # Live FLV enables FFmpeg's timestamp-discontinuity correction.
            args += ["-f", "live_flv"]
        # 微秒。后台监控由宿主重新查开播状态和取流，避免反复连接过期地址。
        args += ["-rw_timeout", "8000000"]
        if reconnect:
            args += ["-reconnect", "1", "-reconnect_streamed", "1",
                     "-reconnect_delay_max", "5"]
    if headers:
        # 取流器传来的 app/web 请求头必须原样使用，不自行补 Referer。
        args += ["-headers", "".join(f"{key}: {value}\r\n"
                                       for key, value in headers.items())]
    return args + ["-i", url]


def chzzk_recording_input_options(room_id: str, url: str) -> list[str]:
    if not room_id.startswith("chzzk:"):
        return []
    source = urlsplit(url)
    if source.scheme != "https" or not source.path.lower().endswith(".m3u8"):
        return []
    # CHZZK serves fragmented MP4 as .m4v. Keep FFmpeg restricted to network
    # protocols and HLS media demuxers when relaxing the extension check.
    return ["-f", "hls", "-extension_picky", "0",
            "-protocol_whitelist", "http,https,tcp,tls,crypto",
            "-format_whitelist", "hls,mov,mpegts"]


def segment_extension_for(settings: dict, video_codec: str) -> str:
    """按实际输出编码选择能容纳它的格式。"""
    extension = str(settings.get("recording_format") or "mp4")
    if extension not in ("mkv", "mov", "ts"):
        extension = "mp4"
    output_codec = "avc" if settings.get("recording_codec", "copy") == "h264" else video_codec
    return segment_extension(extension, output_codec)


def segment_args(settings: dict, pattern: Path, video_codec: str = "", *,
                 encoder: tuple[str, list[str], str] | None = None,
                 segment_seconds: int = SEGMENT_SECONDS) -> list[str]:
    args = ["-map", "0:v:0", "-map", "0:a?", "-sn", "-dn"]
    if settings.get("recording_codec", "copy") == "h264":
        name, extra, family = encoder if encoder is not None else resolve_encoder(
            settings.get("recording_encoder", "auto"), ffmpeg_path(settings))
        fps = max(1, int(settings.get("recording_fps", 30)))
        bitrate = max(500, int(settings.get("recording_bitrate", 6000)))
        # GOP 参数按编码器族生成：-sc_threshold 是 x264 独有的，塞给硬件编码器
        # 会让 FFmpeg 直接启动失败。
        args += ["-c:v", name, *extra, "-pix_fmt", "yuv420p", "-b:v", f"{bitrate}k",
                 "-r", str(fps), *gop_args(family, fps, segment_seconds),
                 "-c:a", "aac", "-b:a", "160k"]
    else:
        args += ["-c", "copy"]
    fmt = segment_format(segment_extension_for(settings, video_codec))
    return args + ["-f", "segment", "-segment_time", str(segment_seconds),
                   "-reset_timestamps", "1", "-segment_format", fmt, str(pattern)]
