"""One buffered XML sidecar per native full recording, published only on export success."""
from html import escape
import logging
import os
from pathlib import Path
import re
import tempfile
import time
from xml.etree import ElementTree

from .wall_replay_timeline import completed_clips


_INVALID_XML = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
_HEADER = b'<?xml version="1.0" encoding="UTF-8"?>\n<i>\n'


def _number(value, fallback):
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    return number if number >= 0 else fallback


def _line(event, seconds):
    text = _INVALID_XML.sub('', str(event.get('text') or event.get('message') or '')).strip()
    if not text:
        return ''
    style = event.get('recording_style')
    if isinstance(style, (tuple, list)) and len(style) == 3:
        mode, size, color = style
    else:
        mode, size, color = event.get('mode'), event.get('size'), event.get('color')
    if isinstance(color, str) and re.fullmatch('#[a-fA-F0-9]{6}', color):
        color = int(color[1:], 16)
    stamp = _number(event.get('timestamp'), 0) or int(time.time())
    if stamp >= 100_000_000_000:
        stamp //= 1000
    fields = (f"{seconds:.2f}", _number(mode, 1) or 1, _number(size, 25) or 25,
              _number(color, 0xffffff) & 0xffffff, stamp, 0, _number(event.get('uid'), 0), 0)
    return f'<d p="{",".join(map(str, fields))}">{escape(text, quote=False)}</d>\n'


class RecordingXML:
    def __init__(self, directory):
        self.directory = directory
        self.recovery_path: Path | None = None
        self.file = None
        self.failed = False
        self.offset = 0.0
        self.trimmed = 0.0
        self.checkpoints = []

    def include_cache(self, session):
        # Promoting an existing cache keeps its remaining video but has no past chat.
        try:
            active = session.active_parts()
            prior = session.parts
            retained = prior + active[:-1]
            durations = {clip.path: clip.duration for clip in completed_clips(retained)}
            self.offset = sum(durations.get(p, session.segment_seconds) for p in prior)
            if active and not active[0].stem.endswith('_00000'):
                elapsed = time.monotonic() - session.started_at
                first = active[0]
                retained_seconds = time.time() - first.stat().st_mtime + durations.get(first, session.segment_seconds)
                self.trimmed = max(0, elapsed - retained_seconds)
        except (OSError, UnicodeError):
            logging.warning('无法读取回放缓存时间，弹幕将按录制进程计时', exc_info=True)

    def include_chunk(self, parts, started_at, *, rejected=False):
        # Once FFmpeg stops, a reconnect may take much longer than a polling interval.
        # Use the saved segment durations or the last write, excluding the wait.
        elapsed = max(0, time.monotonic() - started_at - self.trimmed)
        self.trimmed = 0.0
        try:
            clips = completed_clips(parts)
            if len(clips) == len(parts):
                elapsed = sum(clip.duration for clip in clips)
            else:
                elapsed = max(0, elapsed - max(0, time.time() - parts[-1].stat().st_mtime))
        except (OSError, UnicodeError):
            logging.warning('无法读取录制分片时间，弹幕将按录制进程计时', exc_info=True)
        self.offset += elapsed
        if self.file is not None and self.checkpoints and (rejected or not parts):
            try:
                self._drop_tail()
            except (OSError, ValueError):
                self.failed = True
                logging.warning('无法移除损坏分片的弹幕，本段录像将不附带弹幕', exc_info=True)
                self.finish(None)
        self.checkpoints.clear()

    def _drop_tail(self):
        # Only scan near the cut, even for a long broadcast. Text in <d> is escaped.
        while self.checkpoints:
            seconds, position = self.checkpoints.pop()
            if seconds < self.offset:
                break
        self.file.seek(position)
        while line := self.file.readline():
            if line.startswith(b'<d p="') and float(line[6:].split(b',', 1)[0]) >= self.offset:
                self.file.seek(-len(line), os.SEEK_CUR)
                self.file.truncate()
                break

    def _open(self):
        if self.file is None:
            if self.recovery_path is not None:
                self.file = self.recovery_path.open('x+b', buffering=65536)
            else:
                self.file = tempfile.NamedTemporaryFile(mode='w+b', buffering=65536,
                                                        dir=self.directory, suffix='.xml.part', delete=False)
            self.file.write(_HEADER)
        return self.file

    def checkpoint(self):
        if self.file is not None:
            try:
                self.file.flush()
            except OSError:
                self.failed = True
                logging.warning('弹幕 XML 暂存失败，本段录像将不附带弹幕', exc_info=True)
                self.finish(None)

    def append(self, event, started_at):
        if self.failed:
            return
        seconds = self.offset + max(0, time.monotonic() - started_at - self.trimmed)
        line = _line(event, seconds)
        if line:
            try:
                handle = self._open()
                if not self.checkpoints or seconds - self.checkpoints[-1][0] >= 30:
                    self.checkpoints.append((seconds, handle.tell()))
                handle.write(line.encode('utf-8'))
            except OSError:
                self.failed = True
                logging.warning('弹幕 XML 写入失败，本段录像将不附带弹幕', exc_info=True)
                self.finish(None)

    def finish(self, video):
        try:
            if video is None or self.failed:
                if self.file is not None and self.recovery_path is not None and not self.failed:
                    self.file.close()
                    self.file = None  # The history entry owns this unfinished file.
                return False
            handle = self._open()
            handle.write(b'</i>\n')
            handle.close()
            source, target = Path(handle.name), video.with_suffix('.xml')
            if os.name == 'nt':
                source.rename(target)  # Windows rename refuses to overwrite an existing file.
            else:
                os.link(source, target)
            return True
        except OSError:
            logging.warning('弹幕 XML 保存失败', exc_info=True)
            return False
        finally:
            if self.file is not None:
                try:
                    try:
                        self.file.close()
                    finally:
                        Path(self.file.name).unlink(missing_ok=True)
                except OSError:
                    logging.warning('弹幕 XML 临时文件清理失败', exc_info=True)
                self.file = None


def recover_xml(source: Path, video: Path) -> bool:
    """Copy complete comments only. The history owner retains the original until commit."""
    writer = RecordingXML(video.parent)
    try:
        if (os.path.lexists(video.with_suffix('.xml')) or video.is_symlink()
                or any(p.is_symlink() or p.is_junction() for p in (*source.parents, *video.parents))
                or source.is_symlink() or not source.is_file() or source.stat().st_nlink != 1):
            return False
        with source.open('rb') as handle:
            if not os.path.samestat(source.lstat(), os.fstat(handle.fileno())) or handle.read(len(_HEADER)) != _HEADER:
                return False
            parser = ElementTree.XMLPullParser(events=('start', 'end'))
            parser.feed(_HEADER)
            _, root = next(parser.read_events())
            output = writer._open()
            # Never finalize the parser: a crash can interrupt a comment or a UTF-8 character.
            while block := handle.read(65536):
                parser.feed(block)
                for state, node in parser.read_events():
                    if node is root or state == 'start':
                        continue
                    fields = node.get('p', '')
                    if node.tag != 'd' or len(node) or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?(?:,[0-9]+){7}', fields):
                        return False
                    text = escape(node.text or '', quote=False)
                    output.write(f'<d p="{fields}">{text}</d>\n'.encode('utf-8'))
                root.clear()
        return writer.finish(video)
    except (OSError, ValueError, ElementTree.ParseError):
        return False
    finally:
        if writer.file is not None:
            writer.finish(None)
