"""Write a replay snapshot using the host's recording directory and container."""
# Adapted from Soraray, DD_Monitor_Plugins PR #172 (4779aea), LGPL-2.1.
from pathlib import Path
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic

from .recording_output import output_path


def _remux(snapshot, launch, result, suffix):
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        listener.settimeout(.25)
        source = f'tcp://127.0.0.1:{listener.getsockname()[1]}'
        command = ['-nostdin', '-hide_banner', '-loglevel', 'error', '-f', 'mpegts', '-i', source,
                   '-map', '0:v:0', '-map', '0:a:0?', '-c', 'copy']
        if suffix in ('mp4', 'mov'):
            command.extend(['-movflags', '+faststart'])
        child = launch([*command, str(result)], stdout=subprocess.DEVNULL)
        try:
            # FFmpeg waits for input until the host assigns its process to the
            # job. Even a short clip cannot finish before registration.
            deadline = monotonic() + 10
            while True:
                try:
                    connection, _ = listener.accept()
                    break
                except TimeoutError:
                    if child.poll() is not None or monotonic() >= deadline:
                        raise OSError('无法连接回放导出进程')
            with connection:
                connection.settimeout(30)
                with connection.makefile('wb') as output:
                    snapshot.write_to(output)
            snapshot.close()
            if child.wait(timeout=60) != 0 or not result.is_file() or not result.stat().st_size:
                raise OSError(f'无法保存为 {suffix.upper()}，可在录像设置中改用 TS 或 MKV')
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()


def export_snapshot(snapshot, launch, directory, name, format, min_free_bytes, *, task=None):
    folder = Path(directory).expanduser()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        suffix = format if format in ('mp4', 'mkv', 'mov', 'ts') else 'mp4'
        if shutil.disk_usage(folder).free < snapshot.size + min_free_bytes:
            raise OSError('录像目录可用空间不足')
        destination = output_path(folder, f'{name} 即时回放', suffix)
        with TemporaryDirectory(dir=folder, prefix='.ddm-replay-export-') as temporary:
            result = Path(temporary) / f'output.{suffix}'
            if task is not None:
                task.start(result, snapshot.size)
            if suffix == 'ts':
                with result.open('wb') as stream:
                    snapshot.write_to(stream)
            else:
                _remux(snapshot, launch, result, suffix)
            # Both locations use the configured destination volume. Publish only
            # the finished file and let a later export choose a fresh name.
            result.rename(destination)
        return destination
    finally:
        snapshot.close()
