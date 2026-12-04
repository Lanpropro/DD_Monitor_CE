"""短时保留清流已公布的 HLS 分片地址，供读取慢片的播放器接续原序号。"""
from dataclasses import dataclass
import math
import threading
import time
from urllib.parse import urljoin, urlsplit

import requests


def read_playlist(response):
    data = bytearray()
    for chunk in response.iter_content(65536):
        data.extend(chunk)
        if len(data) > 1024 * 1024:
            raise ValueError("HLS playlist too large")
    text = data.decode("utf-8-sig")
    if not text.startswith("#EXTM3U"):
        raise ValueError("Invalid HLS playlist")
    return text


@dataclass
class Window:
    header: tuple
    first: int
    segments: list
    target: int

    @classmethod
    def parse(cls, text, base):
        # Only the clear feed's plain, complete EXTINF/URI pairs can be retained.
        # All other playlists keep the origin's exact window and tag semantics.
        lines = text.splitlines()
        if not lines or lines[0] != "#EXTM3U" or len(lines) > 40 or len(text) > 65536:
            return None
        header = [lines[0]]
        segments = []
        seq = target = duration = None
        try:
            for line in lines[1:]:
                if not line:
                    continue
                if duration is not None:
                    if line.startswith("#"):
                        return None
                    url = urljoin(base, line)
                    if urlsplit(url).scheme not in ("http", "https") or len(url) > 4096:
                        return None
                    segments.append((duration, url, seconds))
                    duration = None
                elif line.startswith("#EXTINF:"):
                    seconds = float(line[8:].partition(",")[0])
                    if not math.isfinite(seconds) or not 0 < seconds <= 48 or len(line) > 512:
                        return None
                    duration = line
                elif not segments and line.startswith("#EXT-X-MEDIA-SEQUENCE:") and seq is None:
                    seq = int(line.partition(":")[2])
                elif not segments and line.startswith("#EXT-X-TARGETDURATION:") and target is None:
                    target = int(line.partition(":")[2])
                    header.append(line)
                elif not segments and line.startswith("#EXT-X-VERSION:"):
                    header.append(line)
                else:
                    return None
        except ValueError:
            return None
        if (seq is None or seq < 0 or not target or target < 1 or duration is not None
                or not 1 <= len(segments) <= 16 or sum(item[2] for item in segments) > 48):
            return None
        return cls(tuple(header), seq, segments, target)

    def with_history(self, previous):
        # The shared range must agree. Never guess a skipped sequence, keep expired
        # signatures across replacements, or join timelines after an origin reset.
        offset = self.first - previous.first
        shared = len(previous.segments) - offset
        if (self.header != previous.header or offset <= 0 or not 0 < shared <= len(self.segments)
                or previous.segments[offset:] != self.segments[:shared]):
            return self
        count = len(self.segments)
        seconds = sum(item[2] for item in self.segments)
        while offset and count < 16:
            seconds += previous.segments[offset - 1][2]
            if seconds > 48:
                break
            offset -= 1
            count += 1
        prefix = previous.segments[offset:self.first - previous.first]
        return Window(self.header, self.first - len(prefix), prefix + self.segments, self.target)

    def render(self):
        lines = [*self.header, f"#EXT-X-MEDIA-SEQUENCE:{self.first}"]
        for duration, url, _ in self.segments:
            lines.extend((duration, url))
        return "\n".join(lines) + "\n"


@dataclass
class Watched:
    window: Window
    updated: float
    requested: float


class ClearHlsPlaylists:
    def __init__(self, stopped, headers):
        self.stopped = stopped
        self.headers = headers
        self.lock = threading.Lock()
        self.playlists = {}

    def discard(self, url):
        with self.lock:
            self.playlists.pop(url, None)

    def observe(self, url, base, text, started):
        window = Window.parse(text, base)
        if window is None:
            self.discard(url)
            return text
        with self.lock:
            if self.stopped.is_set():
                return text
            watched = self.playlists.get(url)
            if watched is None:
                # The first response remains at the origin's live edge. Only follow
                # renditions the player actually opened, with a per-session bound.
                if len(self.playlists) < 4:
                    watched = self.playlists[url] = Watched(window, started, time.monotonic())
                    threading.Thread(target=self._poll, args=(url, watched),
                                     name="clear-hls-playlist", daemon=True).start()
                return text
            watched.requested = time.monotonic()
            if started >= watched.updated:
                watched.window = window.with_history(watched.window)
                watched.updated = started
            return watched.window.render()

    def _poll(self, url, watched):
        try:
            with requests.Session() as session:
                while not self.stopped.wait(min(3, max(1, watched.window.target / 2))):
                    with self.lock:
                        if self.playlists.get(url) is not watched or time.monotonic() - watched.requested > 48:
                            break
                        started = time.monotonic()
                        if started - watched.updated < 1:
                            continue
                    try:
                        with session.get(url, headers=self.headers, timeout=(3, 5), stream=True) as response:
                            if response.status_code in (401, 403, 404, 410):
                                break
                            response.raise_for_status()
                            window = Window.parse(read_playlist(response), response.url)
                    except requests.RequestException:
                        continue
                    except (UnicodeError, ValueError):
                        break
                    if window is None:
                        break
                    with self.lock:
                        if self.playlists.get(url) is not watched or self.stopped.is_set():
                            break
                        if started >= watched.updated:
                            watched.window = window.with_history(watched.window)
                            watched.updated = started
        finally:
            with self.lock:
                if self.playlists.get(url) is watched:
                    del self.playlists[url]
