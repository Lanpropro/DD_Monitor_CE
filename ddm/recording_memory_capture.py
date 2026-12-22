"""Segment a copy of the current mpv stream. Only loopback media is served."""
# Adapted from Soraray, DD_Monitor_Plugins PR #172 (4779aea and d16849d), LGPL-2.1.
from collections import OrderedDict
from contextlib import suppress
import csv
from dataclasses import dataclass, field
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


@dataclass
class SegmentInput:
    generation: int
    first_number: int
    start_time: float
    tap: PacketTap
    process: subprocess.Popen | None = None
    finished: bool = False
    offset: float | None = None
    writers: set = field(default_factory=set)


class Capture:
    def __init__(self, duration, limit):
        self.buffer = ReplayBuffer(duration, limit)
        self._manifests = OrderedDict()
        self._lock = Lock()
        self._reader_sockets = set()
        self._closed = False
        self._input = None
        self._generation = 0
        self._next_number = 0
        self.token = uuid.uuid4().hex
        collectors = self
        readers = BoundedSemaphore(4)

        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                self.request.settimeout(10)
                super().setup()

            def handle(self):
                # A retired producer may disconnect before sending the request line.
                with suppress(ConnectionError):
                    super().handle()

            def log_message(self, *args):
                pass

            def address(self, kind):
                prefix = f'/{collectors.token}/{kind}/'
                return self.path[len(prefix):] if self.path.startswith(prefix) else ''

            def do_POST(self):
                generation, _, filename = self.address('input').partition('/')
                match = PART.fullmatch(filename)
                if match is None or self.headers.get('Transfer-Encoding', '').lower() != 'chunked':
                    self.send_error(400)
                    return
                number = int(match[1])
                source = collectors._open_part(generation, number, self.connection)
                if source is None:
                    self.send_error(409)
                    return
                # The local producer can pause between chunks while the live source stalls.
                self.connection.settimeout(None)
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
                    collectors.buffer.finish_part(number)
                    self.send_response(200)
                    self.end_headers()
                except OSError:
                    pass
                except ValueError:
                    with suppress(OSError):
                        self.send_error(400)
                finally:
                    with collectors._lock:
                        source.writers.discard(self.connection)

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
                if tap := collectors._packet_input(target):
                    self.respond('video/mp2t')
                    chunks = tap.chunks()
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
        with self._lock:
            return self._closed or (self._input is not None and self._input.finished)

    def _open_part(self, generation, number, connection):
        with self._lock:
            source = self._input
            if (source is None or str(source.generation) != generation or number < self._next_number
                    or not self.buffer.open_part(number, source=source.generation)):
                return None
            self._next_number = number + 1
            source.writers.add(connection)
            return source

    def _packet_input(self, target):
        with self._lock:
            source = self._input
            if source is not None and target == f'packets-{source.generation}.ts':
                return source.tap
            return None

    def _new_input(self, tap):
        with self._lock:
            if self._closed or self._input is not None:
                raise RuntimeError('回放采集已开启或已关闭')
            self._generation += 1
            source = SegmentInput(self._generation, self._next_number, self.buffer.begin_input(), tap)
            self._input = source
            return source

    def start_from_player(self, launch):
        tap = PacketTap()
        try:
            source = self._new_input(tap)
        except RuntimeError:
            tap.close()
            raise

        def start_segmenter():
            try:
                self._start(source, launch)
            except (OSError, RuntimeError, ValueError):
                with self._lock:
                    source.finished = True
                tap.close()

        Thread(target=start_segmenter, name='ddm-replay-segmenter-start', daemon=True).start()
        return tap.url

    def _start(self, source, launch):
        url = f'{self._base}/play/packets-{source.generation}.ts'
        # A live tap can start mid-GOP. Keep FFmpeg's MPEG-TS probe window
        # so it can read the next keyframe's codec parameters before muxing.
        command = ['-nostdin', '-hide_banner', '-loglevel', 'error', '-rw_timeout', '8000000',
                   '-f', 'mpegts', '-fpsprobesize', '0']
        command += ['-i', url, '-map', '0:v:0', '-map', '0:a:0?', '-c', 'copy',
                    '-f', 'segment', '-segment_format', 'mpegts', '-segment_time', '1',
                    '-segment_start_number', str(source.first_number),
                    '-segment_format_options',
                    f'mpegts_flags=+resend_headers+initial_discontinuity:output_ts_offset={source.start_time:.6f}',
                    '-flush_packets', '1', '-segment_list', 'pipe:1', '-segment_list_type', 'csv',
                    f'{self._base}/input/{source.generation}/part-%05d.ts']
        with self._lock:
            if self._input is not source:
                return
        process = launch(command, stdout=subprocess.PIPE)
        with self._lock:
            if self._input is source:
                source.process = process
                Thread(target=self._read_index, args=(source,), name='ddm-replay-index', daemon=True).start()
                return
        if process.poll() is None:
            process.kill()
        process.wait()
        process.stdout.close()

    def _read_index(self, source):
        try:
            with source.process.stdout as output:
                for line in output:
                    fields = next(csv.reader([line.decode('ascii', errors='replace')]))
                    if len(fields) != 3 or not (match := PART.fullmatch(fields[0])):
                        continue
                    try:
                        start, end = map(float, fields[1:])
                    except ValueError:
                        continue
                    if math.isfinite(start) and math.isfinite(end) and end > start:
                        with self._lock:
                            if self._input is not source:
                                return
                            if source.offset is None:
                                source.offset = source.start_time - start
                            self.buffer.describe(int(match[1]), start + source.offset, end + source.offset)
        finally:
            with self._lock:
                source.finished = True

    def snapshot(self, parts):
        durations = [end - start for _, start, end, _ in parts]
        discontinuities = self.buffer.discontinuities(number for number, *_ in parts)
        name = f'{uuid.uuid4().hex}.m3u8'
        lines = ['#EXTM3U', '#EXT-X-VERSION:3',
                 f'#EXT-X-TARGETDURATION:{max(1, math.ceil(max(durations)))}',
                 f'#EXT-X-MEDIA-SEQUENCE:{parts[0][0]}', '#EXT-X-PLAYLIST-TYPE:VOD',
                 '#EXT-X-INDEPENDENT-SEGMENTS']
        for (number, _, _, _), duration in zip(parts, durations):
            if number in discontinuities:
                lines.append('#EXT-X-DISCONTINUITY')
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

    def stop_input(self):
        """Retire this producer and report whether it indexed any segments."""
        with self._lock:
            source, self._input = self._input, None
            if source is None:
                return False
            writers = tuple(source.writers)
            self.buffer.discard_incomplete()
        source.tap.close()
        for writer in writers:
            with suppress(OSError):
                writer.shutdown(SHUT_RDWR)
        if source.process is not None:
            with suppress(ProcessLookupError):
                if source.process.poll() is None:
                    source.process.kill()
            Thread(target=source.process.wait, name='ddm-replay-input-close', daemon=True).start()
        return source.offset is not None

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._manifests.clear()
            readers = tuple(self._reader_sockets)
        self.stop_input()
        detached_parts = self.buffer.close()
        for reader in readers:
            with suppress(OSError):
                reader.shutdown(SHUT_RDWR)
        Thread(target=self._finish, args=(detached_parts,), name='ddm-replay-close', daemon=True).start()

    def _finish(self, detached_parts):
        for parts in detached_parts:
            while parts:
                parts.popitem(last=False)
        self._server.shutdown()
        self._server.server_close()
