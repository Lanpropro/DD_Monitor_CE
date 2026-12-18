"""Segment a copy of the current mpv stream. Only loopback media is served."""
# Adapted from Soraray, DD_Monitor_Plugins PR #172 (4779aea), LGPL-2.1.
from collections import OrderedDict
from contextlib import suppress
import csv
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import math
import re
from socket import SHUT_RDWR
import subprocess
from threading import BoundedSemaphore, Lock, Thread
import uuid

from .recording_memory_buffer import ReplayBuffer, ReplayReadBusy
from .recording_memory_tap import PacketTap


PART = re.compile(r'part-(\d{5,})\.ts')
BLOCK = 64 * 1024


@dataclass
class Playlist:
    body: bytes
    missed: bool = False


class Capture:
    def __init__(self, duration, limit):
        self.buffer = ReplayBuffer(duration, limit)
        self._manifests = OrderedDict()
        self._lock = Lock()
        self._reader_sockets = set()
        self._closed = False
        self._process = None
        self._tap = None
        self._start_failed = False
        self.token = uuid.uuid4().hex
        collectors = self
        readers = BoundedSemaphore(4)

        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                self.request.settimeout(10)
                super().setup()

            def log_message(self, *args):
                pass

            def address(self, kind):
                prefix = f'/{collectors.token}/{kind}/'
                return self.path[len(prefix):] if self.path.startswith(prefix) else ''

            def do_POST(self):
                match = PART.fullmatch(self.address('input'))
                if match is None or self.headers.get('Transfer-Encoding', '').lower() != 'chunked':
                    self.send_error(400)
                    return
                number = int(match[1])
                if not collectors.buffer.open_part(number):
                    self.send_error(409)
                    return
                try:
                    while True:
                        line = self.rfile.readline(128)
                        size = int(line.split(b';', 1)[0], 16)
                        if size < 0:
                            raise ValueError
                        if size == 0:
                            self.rfile.readline(128)
                            break
                        while size:
                            count = min(size, BLOCK)
                            data = self.rfile.read(count)
                            if len(data) != count or not collectors.buffer.append(number, data):
                                raise ValueError
                            size -= count
                        if self.rfile.read(2) != b'\r\n':
                            raise ValueError
                except OSError:
                    return
                except ValueError:
                    with suppress(OSError):
                        self.send_error(400)
                    return
                collectors.buffer.finish_part(number)
                with suppress(OSError):
                    self.send_response(200)
                    self.end_headers()

            def do_GET(self):
                if not readers.acquire(blocking=False):
                    self.send_error(503)
                    return
                try:
                    with collectors._lock:
                        if collectors._closed:
                            return
                        collectors._reader_sockets.add(self.connection)
                    self.read_media()
                except OSError:
                    pass
                finally:
                    with collectors._lock:
                        collectors._reader_sockets.discard(self.connection)
                    readers.release()

            def read_media(self):
                target = self.address('play')
                playlist_name, _, filename = target.rpartition('/')
                match = PART.fullmatch(filename)
                if target == 'packets.ts' and collectors._tap is not None:
                    self.respond('video/mp2t')
                    chunks = collectors._tap.chunks()
                elif match:
                    self.read_part(playlist_name, int(match[1]))
                    return
                else:
                    with collectors._lock:
                        playlist = collectors._manifests.get(target)
                    if playlist is None:
                        self.send_error(404)
                        return
                    self.respond('application/vnd.apple.mpegurl', len(playlist.body))
                    chunks = (playlist.body,)
                for data in chunks:
                    self.wfile.write(data)

            def read_part(self, playlist_name, number):
                with collectors._lock:
                    playlist = collectors._manifests.get(playlist_name)
                if playlist_name and playlist is None:
                    self.send_error(410)
                    return
                try:
                    with collectors.buffer.read_part(number) as (length, chunks):
                        self.respond('video/mp2t', length)
                        for data in chunks:
                            self.wfile.write(data)
                except FileNotFoundError:
                    if playlist is not None:
                        with collectors._lock:
                            playlist.missed = True
                    self.send_error(410)
                except ReplayReadBusy:
                    self.send_error(503)

            def respond(self, content_type, length=None):
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Cache-Control', 'no-store')
                if length is not None:
                    self.send_header('Content-Length', str(length))
                self.end_headers()

        self._server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self._base = f'http://127.0.0.1:{self._server.server_port}/{self.token}'
        self._server_thread = Thread(target=self._server.serve_forever, kwargs={'poll_interval': .1},
                                     name='ddm-replay-media', daemon=True)
        self._server_thread.start()

    def part_url(self, number):
        return f'{self._base}/play/part-{number:05d}.ts'

    @property
    def ended(self):
        return self._start_failed or (self._process is not None and self._process.poll() is not None)

    def start_from_player(self, launch):
        tap = self._tap = PacketTap()

        def start_segmenter():
            try:
                self._start(launch)
            except (OSError, RuntimeError, ValueError):
                self._start_failed = True
                tap.close()

        Thread(target=start_segmenter, name='ddm-replay-segmenter-start', daemon=True).start()
        return tap.url

    def _start(self, launch):
        url = f'{self._base}/play/packets.ts'
        # A live tap can start mid-GOP. Keep FFmpeg's MPEG-TS probe window
        # so it can read the next keyframe's codec parameters before muxing.
        command = ['-nostdin', '-hide_banner', '-loglevel', 'error', '-rw_timeout', '8000000',
                   '-f', 'mpegts', '-fpsprobesize', '0']
        command += ['-i', url, '-map', '0:v:0', '-map', '0:a:0?', '-c', 'copy',
                    '-f', 'segment', '-segment_format', 'mpegts', '-segment_time', '1',
                    '-segment_format_options', 'mpegts_flags=+resend_headers+initial_discontinuity',
                    '-flush_packets', '1', '-segment_list', 'pipe:1', '-segment_list_type', 'csv',
                    f'{self._base}/input/part-%05d.ts']
        with self._lock:
            if self._closed:
                return
        process = launch(command, stdout=subprocess.PIPE)
        with self._lock:
            if not self._closed:
                self._process = process
                Thread(target=self._read_index, name='ddm-replay-index', daemon=True).start()
                return
        if process.poll() is None:
            process.kill()
        process.wait()
        process.stdout.close()

    def _read_index(self):
        with self._process.stdout as output:
            for line in output:
                fields = next(csv.reader([line.decode('ascii', errors='replace')]))
                if len(fields) != 3 or not (match := PART.fullmatch(fields[0])):
                    continue
                try:
                    start, end = map(float, fields[1:])
                except ValueError:
                    continue
                if math.isfinite(start) and math.isfinite(end):
                    self.buffer.describe(int(match[1]), start, end)

    def snapshot(self, parts):
        durations = [end - start for _, start, end, _ in parts]
        name = f'{uuid.uuid4().hex}.m3u8'
        lines = ['#EXTM3U', '#EXT-X-VERSION:3',
                 f'#EXT-X-TARGETDURATION:{max(1, math.ceil(max(durations)))}',
                 f'#EXT-X-MEDIA-SEQUENCE:{parts[0][0]}', '#EXT-X-PLAYLIST-TYPE:VOD',
                 '#EXT-X-INDEPENDENT-SEGMENTS']
        for (number, _, _, _), duration in zip(parts, durations):
            lines.extend((f'#EXTINF:{duration:.6f},', f'{name}/part-{number:05d}.ts'))
        lines.extend(('#EXT-X-ENDLIST', ''))
        with self._lock:
            if self._closed:
                raise RuntimeError('回放缓存已经关闭')
            self.buffer.set_history_open(True)
            self._manifests[name] = Playlist('\n'.join(lines).encode('ascii'))
            while len(self._manifests) > 2:
                self._manifests.popitem(last=False)
        return f'{self._base}/play/{name}'

    def history_missed(self, url):
        with self._lock:
            playlist = self._manifests.get(url.rsplit('/', 1)[-1])
            return playlist is not None and playlist.missed

    def clear_history(self):
        with self._lock:
            self._manifests.clear()
            self.buffer.set_history_open(False)

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._manifests.clear()
            readers = tuple(self._reader_sockets)
        detached_parts = self.buffer.close()
        if self._tap is not None:
            self._tap.close()
        for reader in readers:
            with suppress(OSError):
                reader.shutdown(SHUT_RDWR)
        if self._process is not None and self._process.poll() is None:
            self._process.kill()
        Thread(target=self._finish, args=(detached_parts,), name='ddm-replay-close', daemon=True).start()

    def _finish(self, detached_parts):
        for parts in detached_parts:
            while parts:
                parts.popitem(last=False)
        self._server.shutdown()
        self._server.server_close()
        if self._process is not None:
            self._process.wait()
