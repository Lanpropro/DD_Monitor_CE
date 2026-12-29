"""Cancellable file download with size/hash verification and bounded transport retries."""
from contextlib import ExitStack
import hashlib
import logging
import os
from pathlib import Path
import time
import requests

from .app_update_mirror import gateway_url, open_mirror
from .download_progress import DownloadSample


_LOG = logging.getLogger(__name__)
_RETRYABLE = (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError)
_WINDOW = 10
_MIN_RATE = 512 * 1024


class _BadPackage(ValueError):
    pass


def _check_cancelled(cancelled):
    if cancelled():
        raise InterruptedError('下载已取消')


def download(offer, destination, client, cancelled=lambda: False, progress=lambda *_: None):
    """完整下载并校验后才交付文件；取消或失败清理半成品。"""
    destination = Path(destination)
    partial = destination.with_suffix(destination.suffix + '.part')
    destination.parent.mkdir(parents=True, exist_ok=True)
    total = offer['size']
    gateway = gateway_url(offer)
    primary = 'GitHub' if gateway else ''
    received = 0

    def report_source(source):
        if isinstance(progress, DownloadSample):
            progress.set_source(source, received)
        progress(received, total)

    def receive(response, output, stack):
        nonlocal received, gateway
        sampled, previous = time.monotonic(), received
        for chunk in response.iter_content(32 * 1024 if gateway else 128 * 1024):
            _check_cancelled(cancelled)
            if not chunk:
                continue
            received += len(chunk)
            if received > total:
                raise _BadPackage('下载大小超过发布包记录')
            output.write(chunk)
            digest.update(chunk)
            progress(received, total)
            if not gateway or received == total:
                continue
            now = time.monotonic()
            elapsed = now - sampled
            if elapsed < _WINDOW:
                continue
            speed = (received - previous) / elapsed
            sampled, previous = now, received
            if speed < _MIN_RATE:
                # Keep the primary open until the mirror accepts this offset.
                _check_cancelled(cancelled)
                other = open_mirror(stack, client, gateway, received, total, cancelled)
                gateway = None
                _LOG.info('Update download slow: bytes_per_second=%d mirror=%s', speed, other is not None)
                if other is not None:
                    return other
        _check_cancelled(cancelled)
        if received != total or digest.hexdigest() != offer['sha256']:
            raise _BadPackage('安装包完整性校验失败，请重新下载')
        return None

    try:
        for attempt in range(3):
            _check_cancelled(cancelled)
            started = time.monotonic()
            received, digest = 0, hashlib.sha256()
            source = '城通' if gateway and offer.get('_prefer_mirror') else primary
            report_source(source)
            try:
                with ExitStack() as stack, partial.open('wb') as output:
                    other = None
                    if source == '城通':
                        other = open_mirror(stack, client, gateway, 0, total, cancelled)
                        gateway = None
                        _check_cancelled(cancelled)
                        if other is None:
                            source = primary
                            report_source(source)
                    try:
                        if other is None:
                            with client.get(offer['url'], stream=True, timeout=(5, 10 if gateway else 15)) as response:
                                response.raise_for_status()
                                _LOG.info('Update download connected: attempt=%s connect_seconds=%.3f bytes=%s',
                                          attempt + 1, time.monotonic() - started, total)
                                other = receive(response, output, stack)
                    except (requests.RequestException, _BadPackage) as error:
                        _check_cancelled(cancelled)
                        if not gateway:
                            raise
                        _LOG.info('GitHub package unavailable: error=%s', type(error).__name__)
                        offset = received if isinstance(error, requests.RequestException) and received < total else 0
                        other = open_mirror(stack, client, gateway, offset, total, cancelled)
                        gateway = None
                        if other is None:
                            raise
                    if other is not None:
                        _check_cancelled(cancelled)
                        if received and other.status_code == 200:
                            output.seek(0)
                            output.truncate()
                            received, digest = 0, hashlib.sha256()
                        if source != '城通':
                            source = '城通'
                            report_source(source)
                        receive(other, output, stack)
                _check_cancelled(cancelled)
                os.replace(partial, destination)
                _LOG.info('Update download verified: source=%s bytes=%s seconds=%.3f attempts=%s',
                          source or 'primary', received, time.monotonic() - started, attempt + 1)
                return str(destination)
            except (requests.RequestException, _BadPackage) as error:
                _LOG.warning('Update download interrupted: source=%s attempt=%s bytes=%s seconds=%.3f error=%s',
                             source or 'primary', attempt + 1, received, time.monotonic() - started, type(error).__name__)
                partial.unlink(missing_ok=True)
                _check_cancelled(cancelled)
                if attempt == 2 or (source == primary and not isinstance(error, _RETRYABLE)):
                    raise
                for _ in range(10 * (attempt + 1)):
                    _check_cancelled(cancelled)
                    time.sleep(0.05)
    finally:
        partial.unlink(missing_ok=True)
