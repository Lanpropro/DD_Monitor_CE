"""Offline recovery of one native recording. No live source or credentials are needed."""
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from threading import Thread

from .recording_names import recording_path
from .recording_output import safe_name
from .recording_process import _adopt_process, _FFMPEG_FLAGS
from .recording_session import SaveTask, concat_input
from .recording_xml import recover_xml


def _linked(path):
    return any(p.is_symlink() or p.is_junction() for p in (path, *path.parents))


def remove_recovered(path, original):
    """A replay lease can delay deletion well past the export. Reject changed paths."""
    try:
        current = path.lstat()
        if (not _linked(path) and os.path.samestat(original, current)
                and current.st_size == original.st_size and current.st_mtime_ns == original.st_mtime_ns):
            path.unlink()
    except OSError:
        logging.warning('未能清理已恢复的分段', exc_info=True)


def _sources(row):
    folder = Path(row['folder'])
    directory = folder / '.ddm-parts'
    if not folder.is_absolute() or '..' in folder.parts or _linked(directory) or not directory.is_dir():
        raise ValueError('找不到原始分段目录或目录已被替换')
    # Only use the sealed parts in the journal and this exact FFmpeg sequence.
    # Never glob a user-supplied streamer name or join streams by display name.
    base = re.escape(safe_name(row['name'])) + r'_\d{15,21}_\d+_'
    suffix = r'\.' + re.escape(row['extension'])
    names = list(row['parts'])
    pattern = row['pattern']
    if pattern:
        if not re.fullmatch(base + '%05d' + suffix, pattern):
            raise ValueError('分段记录无效')
        active = re.compile(re.escape(pattern.rsplit('%05d', 1)[0]) + r'(\d{5,})' + suffix)
        matches = sorted((int(m[1]), p.name) for p in directory.iterdir() if (m := active.fullmatch(p.name)))
        if any(number != i for i, (number, _) in enumerate(matches, row['first'])):
            raise ValueError('录制分段缺失，请检查分段目录')
        names.extend(name for _, name in matches)
    if len(set(names)) != len(names):
        raise ValueError('分段记录重复')
    parts = []
    for name in names:
        if not re.fullmatch(base + r'\d{5,}' + suffix, name) or any(c in name for c in '/\\:\r\n'):
            raise ValueError('分段文件名无效')
        path = directory / name
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError('分段丢失或被替换：' + name)
        parts.append(path)
    return parts


class Recovery(Thread):
    def __init__(self, row, ffmpeg, reserve):
        super().__init__(daemon=True)
        self.row = row
        self.ffmpeg = ffmpeg
        self.reserve = reserve
        self.task = SaveTask(dict(uname=row['name'], room_id=row['room_id'], title=row['title']), True)
        self.error = ''
        self.cleanup = {}
        self.duration = 0

    def _run(self, args):
        with subprocess.Popen([self.ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-abort_on',
                               'empty_output', '-protocol_whitelist', 'file', *args],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              creationflags=_FFMPEG_FLAGS) as process:
            _adopt_process(process)
            output, _ = process.communicate()
            return process.returncode, output

    def run(self):
        try:
            self._recover()
        except Exception as error:
            # Do not remove sources or old results on any failure.
            logging.warning('重新导出录制失败', exc_info=True)
            self.error = str(error) or '重新导出失败'
            self.task.result = False

    def _recover(self):
        row = self.row
        folder = Path(row['folder'])
        parts = _sources(row)
        if len(parts) > len(row['parts']):
            # The container being written during the crash may not have its index.
            code, _ = self._run(['-i', str(parts[-1]), '-map', '0:v:0', '-c', 'copy', '-f', 'null', '-'])
            if code:
                parts.pop()
                self.error = '已跳过未写完的尾段，原文件仍保留。'
        if not parts:
            raise ValueError('没有可恢复的完整分段，已保留原文件')
        originals = {part: part.stat() for part in parts}
        needed = sum(stat.st_size for stat in originals.values())
        if shutil.disk_usage(folder).free < needed + self.reserve:
            raise ValueError('导出空间不足，清理磁盘后可重新导出')
        target = recording_path(folder, row['template'] or '{{default}}', name=row['name'],
                                room_id=row['room_id'], title=row['title'], started_at=row['started_at'],
                                seq=row['seq'], extension=row['extension'], default_name=row['default_name'])
        self.task.start(target, needed)
        try:
            with tempfile.TemporaryDirectory(dir=parts[0].parent) as work:
                args = concat_input(parts, Path(work) / 'parts.txt')
                args.extend(['-map', '0:v:0', '-map', '0:a?', '-c', 'copy', '-progress', 'pipe:1'])
                if row['tag_title'] and row['title']:
                    args.extend(['-metadata', 'title=' + row['title'].replace('\x00', '')])
                if row['extension'] in ('mov', 'mp4'):
                    args.extend(['-movflags', '+faststart'])
                code, output = self._run([*args, '-y', str(target)])
                if code or not target.stat().st_size:
                    raise ValueError('FFmpeg 重新导出失败，已保留原始分段')
                times = re.findall(rb'out_time_us=(\d+)', output)
                if times:
                    self.duration = int(times[-1]) / 1_000_000
        except Exception:
            target.unlink(missing_ok=True)
            raise
        self.cleanup = originals
        self.task.result = True
        if row['xml']:
            xml = parts[0].parent / (row['id'] + '.xml.part')
            if xml.exists():
                try:
                    original = xml.stat()
                    if recover_xml(xml, target):
                        self.cleanup[xml] = original
                        return
                except OSError:
                    logging.warning('无法读取弹幕临时文件', exc_info=True)
                self.error += '弹幕未能恢复，已保留临时文件。'
