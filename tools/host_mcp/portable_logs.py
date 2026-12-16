"""Bounded local diagnostic summaries. No path or log text is exposed to MCP callers."""
import ctypes
from ctypes import wintypes
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re

from portable_summary import metrics


def local(path):
    # Reject UNC, device paths, mounted network drives and redirected components.
    if not re.fullmatch(r'[A-Za-z]:\\', path.anchor) or '..' in path.parts:
        raise ValueError
    if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3):
        raise ValueError
    for part in (*reversed(path.parents), path):
        if part.is_symlink() or part.is_junction():
            raise ValueError
    return path


def log_directory(reply):
    # Mirror ddm.data_paths.location_file without running any migrations.
    program = local(Path(reply['root']))
    key = hashlib.sha256(str(program).lower().encode()).hexdigest()[:16]
    location = local(Path(os.environ['LOCALAPPDATA']) / 'DDMonitorCE' / 'locations' / (key + '.json'))
    if location.is_file():
        with location.open('rb') as stream:
            program = Path(json.loads(stream.read(16384))['root'])
    return local(program / 'logs')


def lines(path, limit=5 * 1024 * 1024):
    if not local(path).is_file():
        return []
    with path.open('rb') as stream:
        stream.seek(max(0, stream.seek(0, 2) - limit))
        return stream.read(limit).decode('utf-8', 'replace').splitlines()


def created(pid):
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        raise OSError
    try:
        times = [ctypes.c_ulonglong() for _ in range(4)]
        if not kernel.GetProcessTimes(wintypes.HANDLE(handle), *(ctypes.byref(t) for t in times)):
            raise OSError
        return times[0].value / 10_000_000 - 11644473600
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))


START = re.compile(r'\[启动\] 配置加载 (\d{1,8}) ms \| 房间占位 (\d{1,8}) ms \| '
                   r'界面构建 (\d{1,8}) ms \| 窗口显示 (\d{1,8}) ms')
ENTRY = re.compile(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}) (INFO|WARNING|ERROR|CRITICAL) ')
ERROR = re.compile(r'\b(ValueError|TypeError|AttributeError|KeyError|IndexError|RuntimeError|'
                   r'ImportError|ModuleNotFoundError|FileNotFoundError|PermissionError|OSError|'
                   r'ConnectionError|TimeoutError|AssertionError|MemoryError|ZeroDivisionError):')


def history(rows, epoch):
    startup, errors = {}, []
    starts = traces = total = 0
    last_error = None
    for line in rows:
        match = ENTRY.match(line)
        if not match:
            # logging.exception writes the Python stack on continuation lines.
            if last_error is not None:
                if line.startswith('Traceback (most recent call last):'):
                    traces += 1
                if error := ERROR.match(line):
                    last_error['kind'] = error[1]
            continue
        last_error = None
        try:
            when = datetime.strptime(match[1], '%Y-%m-%d %H:%M:%S,%f').timestamp()
        except ValueError:
            continue
        if when < epoch - .001:
            continue
        if '[启动] 日志已开启' in line:
            starts += 1
            startup['launch_to_log_ms'] = max(0, round((when - epoch) * 1000))
        timing = START.search(line)
        if timing:
            startup.update(zip(('config_ms', 'rooms_ms', 'ui_build_ms', 'main_to_show_ms'),
                               map(int, timing.groups())))
        error = ERROR.search(line)
        if 'Traceback (most recent call last):' in line:
            traces += 1
        if error or match[2] in ('ERROR', 'CRITICAL'):
            total += 1
            last_error = dict(at=match[1], level=match[2], kind=error[1] if error else 'other')
            errors.append(last_error)
    return dict(startup_ms=startup if starts == 1 and 'main_to_show_ms' in startup else None,
                shared_log=starts > 1, traceback_count=traces, error_lines=total, recent=errors[-20:])


def recent(reply, pid):
    try:
        root = log_directory(reply)
        epoch = created(pid)
        # A running host keeps the dated file it opened at startup, even past midnight.
        daily = root / datetime.fromtimestamp(epoch).strftime('ddm-%Y-%m-%d.log')
        report = history(lines(daily), epoch)
        crash = lines(root / f'ddm-crash-{pid}.log', 512 * 1024)
        # A reused PID may have an earlier watchdog session in the same file.
        start = next((i for i in range(len(crash) - 1, -1, -1) if crash[i].startswith('[崩溃] 崩溃转储已开启')), 0)
        report['hang_seconds'] = [float(m[1]) for row in crash[start:]
                                  if (m := re.match(r'^\[卡死\] 界面 (\d{1,7}\.\d) 秒没有响应', row))][-10:]
        return dict(available=daily.is_file(), **report)
    except (OSError, ValueError, KeyError, TypeError):
        return dict(available=False)


STAGES = set(('MainWindow.sync_danmaku MainWindow.refresh_theme MainWindow._refresh_meta '
              'MainWindow._upgrade_fullscreen_quality WallGrid.set_fullscreen_tile WallGrid.relayout '
              'WallGrid.reveal_tiles_staggered WallGrid._sync_danmaku_controls FullscreenPresentation.enter '
              'FullscreenPresentation.leave FullscreenBar.set_fullscreen FullscreenBar.prepare_fullscreen_frame '
              'Tile._layout_areas VideoDanmaku._resize_comments VideoDanmaku._queue_comment_raster '
              'VideoDanmaku._apply_comment_rasters window_fullscreen.enter window_fullscreen.exit').split())


def transitions(rows, session):
    result, keys = [], []
    for line in rows:
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(row, dict) or row.get('session') != session:
            continue
        if row.get('phase') == 'fullscreen-key':
            keys.append(metrics(row, 'queue_ms'))
        elif row.get('phase') == 'fullscreen' and row.get('action') in ('enter', 'exit'):
            stages = {k: metrics(v, 'calls total_ms max_ms') for k, v in row.get('stages', {}).items()
                      if k in STAGES}
            result.append(dict(action=row['action'], **metrics(row, 'duration_ms call_ms'), stages=stages,
                               settled=row.get('reason') == 'settled', failed=row.get('reason') == 'exception'))
    return dict(transitions=result[-30:], keys=keys[-30:])


def fullscreen(reply):
    session = next((r.get('log_session') for r in reply['records'] if r['stage'] == 'specialty-start'), None)
    if not session:
        return dict(available=False)
    try:
        rows = lines(log_directory(reply) / 'fullscreen-on-demand.jsonl')
        return dict(available=bool(rows), **transitions(rows, session))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return dict(available=False)
