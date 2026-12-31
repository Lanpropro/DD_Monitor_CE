"""Durable output-level bookkeeping for native recordings, owned by the GUI thread."""
import json
import logging
import os
from pathlib import Path
import re
import time
import uuid

from PySide6.QtCore import QLockFile, QSaveFile, QIODevice

from . import config
from .encoders import SEGMENT_FORMATS
from .recording_recovery import Recovery
from .recording_session import _Session


_ACTIVE = {'recording', 'exporting', 'retrying'}
_FIELDS = ('id', 'name', 'room_id', 'title', 'status', 'path', 'folder', 'error',
           'extension', 'pattern', 'template', 'default_name')


def _valid(row):
    return (isinstance(row, dict) and all(isinstance(row.get(k), str) for k in _FIELDS)
            and re.fullmatch('[a-f0-9]{32}', row['id']) and row['extension'] in SEGMENT_FORMATS
            and row['status'] in _ACTIVE | {'saved', 'failed', 'interrupted'}
            and isinstance(row.get('parts'), list) and all(isinstance(p, str) for p in row['parts'])
            and all(isinstance(row.get(k), (float, int)) and 0 <= row[k] < 1e12
                    for k in ('started_at', 'duration'))
            and isinstance(row.get('seq'), int) and isinstance(row.get('xml'), bool)
            and isinstance(row.get('first'), int) and row['first'] >= 0
            and isinstance(row.get('tag_title'), bool))


class RecordingHistory:
    """Keep recent outputs and never evict live or recoverable jobs to meet the limit."""
    def __init__(self, path=None):
        self.rows = {}
        self.jobs = {}
        self.lock = None
        self.path = None
        self.warning = ''
        self.startup_ids = []
        if path is None:
            if os.environ.get('DDM_NO_SAVE') or not config.DATA_ROOT:
                return
            path = Path(config.data_root()) / 'utils' / 'recording-history.json'
        try:
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            self.lock = QLockFile(str(path) + '.lock')
            self.lock.setStaleLockTime(0)
            if not self.lock.tryLock(0):
                self.warning = '录制历史已被占用或不可写，本次运行不记录。'
                return
            records = json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
            if not isinstance(records, list) or not all(_valid(r) for r in records):
                raise ValueError('invalid recording history')
            self.path = path
            changed = False
            for row in records:
                if row['status'] in _ACTIVE:
                    row.update(status='interrupted', error=row['error'] or '上次未收尾，恢复前将检查现有分段。', notify=True)
                    changed = True
                if row.get('notify') is True:
                    self.startup_ids.append(row['id'])
                self.rows[row['id']] = row
            if changed:
                self.save()
        except (ValueError, OSError, RecursionError):
            self.warning = '无法读取录制历史，已保留原文件。本次运行不记录。'
            logging.warning(self.warning, exc_info=True)

    def close(self):
        if self.lock and self.lock.isLocked():
            self.lock.unlock()
        self.path = None

    def acknowledge_startup(self):
        for key in self.startup_ids:
            if key in self.rows:
                self.rows[key].pop('notify', None)
        self.startup_ids.clear()
        self.save()

    def entries(self):
        result = []
        for row in reversed(self.rows.values()):
            item = {k: row[k] for k in ('id', 'name', 'room_id', 'title', 'status', 'path', 'folder',
                                        'error', 'started_at', 'duration')}
            if row['status'] == 'recording':
                item['duration'] = max(0, time.time() - row['started_at'])
            item['retryable'] = bool(row['status'] in ('failed', 'interrupted')
                                     and (row['parts'] or row['pattern']))
            result.append(item)
        return result

    def save(self):
        if self.path is None:
            return
        finished = [k for k, row in self.rows.items() if row['status'] not in _ACTIVE
                    and not row['parts'] and not row['pattern']]
        for key in finished[:-200]:
            del self.rows[key]
        try:
            data = json.dumps(list(self.rows.values()), ensure_ascii=False).encode('utf-8')
            file = QSaveFile(str(self.path))
            if (not file.open(QIODevice.WriteOnly) or file.write(data) != len(data)
                    or not file.commit()):
                raise OSError(file.errorString())
            self.warning = ''
        except (OSError, ValueError):
            self.warning = '录制历史写入失败，请检查数据目录权限或可用空间。'
            logging.warning(self.warning, exc_info=True)

    def start_failed(self, room, reason):
        if self.path is None:
            return
        key = uuid.uuid4().hex
        self.rows[key] = dict(id=key, name=str(room.get('uname') or '直播'), room_id=str(room.get('room_id') or ''),
                              title=str(room.get('title') or ''), started_at=time.time(), duration=0,
                              status='failed', error=reason, folder='', path='', parts=[], pattern='',
                              first=0, extension='mp4', template='', default_name='', seq=1, xml=False, tag_title=False)
        self.save()

    def track(self, session, *, promotion=False):
        if self.path is None or type(session) is not _Session or not session.recording:
            return
        if not session.history_id:
            key = session.history_id = uuid.uuid4().hex
            self.rows[key] = dict(id=key, name=session.name, room_id=session.room_id,
                                  folder=str(session.folder),
                                  started_at=session.output_timestamp or time.time(), duration=0,
                                  status='recording', error='', path='', seq=session.output_sequence,
                                  template=str(session.settings.get('recording_name_template') or ''),
                                  default_name=session.name, xml=session.wants_xml,
                                  tag_title=bool(session.settings.get('recording_segment_by_title')))
            if session.wants_xml:
                session._current_xml().recovery_path = session.parts_directory() / (key + '.xml.part')
        row = self.rows[session.history_id]
        # Only a promoted replay can have pruned the beginning of this sequence.
        first = 0
        if promotion:
            try:
                if active := session.active_parts():
                    first = int(active[0].stem.rsplit('_', 1)[-1])
            except (ValueError, OSError):
                logging.warning('无法核对缓存首段编号', exc_info=True)
        row.update(first=first, extension=session.extension, parts=[p.name for p in session.parts],
                   title=str(session.room.get('title') or ''),
                   pattern=session.active_pattern.name if session.active_pattern else '')
        self.save()

    def abnormal_stop(self, session, reason):
        if type(session) is not _Session or not session.recording:
            return
        if not session.history_id and session.started_at:
            self.track(session)
        if session.history_id:
            row = self.rows[session.history_id]
            row.update(error=row['error'] or reason, notify=True)
            self.save()

    def seal(self, session, parts):
        if not session.history_id:
            self.track(session)
        key = session.history_id
        if key:
            row = self.rows[key]
            row.update(parts=[p.name for p in parts], pattern='', title=str(session.room.get('title') or ''),
                       status='exporting', duration=max(0, time.time() - row['started_at']))
            self.save()
        return key

    def exporting(self, key, result, name):
        if key:
            self.rows[key].update(path=str(result), default_name=name)
            self.save()

    def finish(self, key, *, saved=None, error=''):
        if not key:
            return
        row = self.rows[key]
        if row['status'] == 'retrying':
            if saved is not None:
                row.pop('notify', None)
        else:
            if saved is None and row['parts']:
                row['notify'] = True
            error = '。'.join(filter(None, (row['error'], error)))
        if saved is None:
            row.update(status='failed', error=error)
        else:
            # Use the final media timestamp, excluding reconnects and stop polling.
            try:
                with saved.with_suffix('.ffmpeg.log').open('rb') as progress:
                    progress.seek(max(0, progress.seek(0, 2) - 4096))
                    times = re.findall(rb'out_time_us=(\d+)', progress.read())
                    if times:
                        row['duration'] = int(times[-1]) / 1_000_000
            except OSError:
                pass
            row.update(status='saved', path=str(saved), error=error, parts=[], pattern='')
        self.save()

    def retry(self, key, ffmpeg, reserve):
        row = self.rows.get(key)
        if not self.path or not row or row['status'] not in ('failed', 'interrupted'):
            return '任务已变化或正在处理，请刷新后重试'
        if not row['parts'] and not row['pattern']:
            return '没有可重试的分段'
        if not ffmpeg:
            return '找不到 FFmpeg'
        job = Recovery(dict(row), ffmpeg, reserve)
        try:
            job.start()
        except RuntimeError:
            return '无法启动恢复任务，请稍后再试'
        self.jobs[key] = job
        row.update(status='retrying', error='')
        self.save()
        return ''

    def completed(self):
        for key, job in tuple(self.jobs.items()):
            if job.is_alive():
                continue
            del self.jobs[key]
            if job.duration:
                self.rows[key]['duration'] = job.duration
            self.finish(key, saved=job.task.path if job.task.result else None, error=job.error)
            yield job
