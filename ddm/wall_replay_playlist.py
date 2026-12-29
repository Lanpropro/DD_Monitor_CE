"""Local HLS indexes for a replay that can outlive the original cache window."""
import math
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import shutil
from threading import Thread
from uuid import uuid4

from .wall_replay_timeline import replay_index_path


def playlist_bytes(sequence, entries, live):
    version = 7 if any(location.endswith('.mp4') for _, location, _ in entries) else 3
    lines = ['#EXTM3U', f'#EXT-X-VERSION:{version}',
             f'#EXT-X-TARGETDURATION:{max(1, math.ceil(max(duration for duration, _, _ in entries)))}',
             f'#EXT-X-MEDIA-SEQUENCE:{sequence}',
             '#EXT-X-PLAYLIST-TYPE:EVENT' if live else '#EXT-X-PLAYLIST-TYPE:VOD',
             '#EXT-X-INDEPENDENT-SEGMENTS']
    for index, (duration, location, boundary) in enumerate(entries):
        if boundary:
            if index:
                lines.append('#EXT-X-DISCONTINUITY')
            if location.endswith('.mp4'):
                lines.append(f'#EXT-X-MAP:URI="{location}.init.mp4"')
        lines.extend((f'#EXTINF:{duration:.6f},', location))
    if not live:
        lines.append('#EXT-X-ENDLIST')
    return ('\n'.join(lines) + '\n').encode('utf-8')


class ReplayPlaylist:
    def __init__(self, timeline, *, live=True):
        self.url = None
        self.capture = timeline.capture
        self.sequence = 0
        self.timeline = timeline
        self.update(timeline, live)
        if self.capture is None:
            self._serve_disk()

    def update(self, timeline, live):
        if self.capture is not None:
            self.url = self.capture.snapshot(timeline.parts, live=live, url=self.url)
        else:
            first = timeline.clips[0].path
            if self.timeline.clips[0].path != first:
                self.sequence += next((i for i, clip in enumerate(self.timeline.clips)
                                       if clip.path == first), len(self.timeline.clips))
            files = {}
            entries = []
            previous = None
            for number, clip in enumerate(timeline.clips, self.sequence):
                name = f'part-{number}{clip.path.suffix}'
                files[name] = clip.path
                index = replay_index_path(clip.path)
                if index != previous and clip.path.suffix == '.mp4':
                    files[name + '.init.mp4'] = index.with_suffix('.init.mp4')
                entries.append((clip.duration, name, index != previous))
                previous = index
            self._index = playlist_bytes(self.sequence, entries, live), files
        self.timeline = timeline
        self.live = live

    def _serve_disk(self):
        # A native reader can keep the original index open on Windows. Serve
        # immutable index revisions, never paths supplied by the HTTP client.
        prefix = f'/{uuid4().hex}/'
        source = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 5

            def log_message(self, *_args):
                pass

            def do_GET(self):
                index, files = source._index
                name = self.path.removeprefix(prefix)
                try:
                    if self.path == prefix + 'review.m3u8':
                        self.headers_for('application/vnd.apple.mpegurl', len(index))
                        self.wfile.write(index)
                    elif self.path.startswith(prefix) and name in files:
                        path = files[name]
                        with path.open('rb') as stream:
                            content = 'video/mp4' if path.suffix == '.mp4' else 'video/mp2t'
                            self.headers_for(content, path.stat().st_size)
                            shutil.copyfileobj(stream, self.wfile)
                    else:
                        self.send_error(404)
                except OSError:
                    self.close_connection = True

            def headers_for(self, content_type, size):
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(size))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()

        self._server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self._server.server_port}{prefix}review.m3u8'
        Thread(target=self._server.serve_forever, args=(.1,), daemon=True).start()

    def close(self):
        if self.capture is None:
            def stop():
                self._server.shutdown()
                self._server.server_close()
            Thread(target=stop, daemon=True).start()
