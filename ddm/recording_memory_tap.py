"""Bounded loopback handoff from libmpv's recorder to the segmenter."""
# Adapted from Soraray, DD_Monitor_Plugins PR #172 (4779aea), LGPL-2.1.
from collections import deque
from contextlib import suppress
import socket
from threading import Condition, Thread


class PacketTap:
    MAX_BYTES = 8_000_000

    def __init__(self):
        self._condition = Condition()
        self._chunks = deque()
        self._bytes = 0
        self._peer = None
        self._closed = self._finished = False
        self._listener = socket.socket()
        try:
            self._listener.bind(('127.0.0.1', 0))
            self._listener.listen(1)
            self._listener.settimeout(.25)
        except OSError:
            self._listener.close()
            raise
        self.url = f'tcp://127.0.0.1:{self._listener.getsockname()[1]}/replay.ts'
        Thread(target=self._receive, name='ddm-replay-packet-tap', daemon=True).start()

    def _accept(self):
        while not self._closed:
            try:
                return self._listener.accept()[0]
            except socket.timeout:
                continue

    def _receive(self):
        try:
            with self._listener:
                peer = self._accept()
            if peer is None:
                return
            with peer:
                with self._condition:
                    if self._closed:
                        return
                    self._peer = peer
                while data := peer.recv(64 * 1024):
                    with self._condition:
                        # End capture on backpressure rather than blocking the live demuxer.
                        if self._closed or self._bytes + len(data) > self.MAX_BYTES:
                            return
                        self._chunks.append(data)
                        self._bytes += len(data)
                        self._condition.notify()
        except OSError:
            pass
        finally:
            with self._condition:
                self._peer = None
                self._finished = True
                self._condition.notify_all()

    def chunks(self):
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._chunks or self._finished or self._closed)
                if not self._chunks:
                    return
                data = self._chunks.popleft()
                self._bytes -= len(data)
            yield data

    def close(self):
        with self._condition:
            self._closed = True
            self._chunks.clear()
            self._bytes = 0
            peer = self._peer
            self._condition.notify_all()
        self._listener.close()
        if peer is not None:
            with suppress(OSError):
                peer.shutdown(socket.SHUT_RDWR)
