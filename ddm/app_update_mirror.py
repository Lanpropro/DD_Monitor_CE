"""Resolve the website's public 307 for official app and plugin download files."""
import logging
import re
from urllib.parse import urlsplit

import requests

from .release_repository import APP_REPOSITORY, PLUGIN_REPOSITORY


_HOSTS = ('.ctcontents.com', '.ctfile.com', '.ctfile.net', '.ctfile.cn')
_APP_ASSET = re.compile(r'DDMonitorCE-[0-9A-Za-z.-]+-(?:exe|delta)\.zip')
_PLUGIN_ASSET = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.+-]*(?:\.zip|\.meta\.json)')


def gateway_url(offer):
    name = offer.get('name')
    if not isinstance(name, str):
        return None
    if _APP_ASSET.fullmatch(name):
        repository = APP_REPOSITORY
    elif _PLUGIN_ASSET.fullmatch(name):
        repository = PLUGIN_REPOSITORY
    else:
        return None
    prefix = f'https://github.com/{repository}/releases/download/'
    url = offer.get('url')
    if not isinstance(url, str) or not url.startswith(prefix) or not re.fullmatch(
            r'[0-9A-Za-z.-]+/' + re.escape(name), url[len(prefix):]):
        return None
    return 'https://ddmonitor.top/dl/' + name


def open_mirror(stack, client, gateway, offset, size, cancelled):
    """A missing mapping or a gateway redirect back to GitHub is not a switch."""
    try:
        with client.get(gateway, stream=True, allow_redirects=False, timeout=(4, 5)) as reply:
            if reply.status_code != 307:
                return None
            url = reply.headers.get('Location', '')
            parts = urlsplit(url)
            if (parts.scheme != 'https' or not (parts.hostname or '').endswith(_HOSTS)
                    or parts.username is not None or parts.port not in (None, 443)):
                return None
        if cancelled():
            raise InterruptedError('下载已取消')
        headers = {'Accept': 'application/octet-stream', 'Accept-Encoding': 'identity'}
        if offset:
            headers['Range'] = f'bytes={offset}-'
        response = stack.enter_context(client.get(url, stream=True, headers=headers,
                                                  allow_redirects=False, timeout=(5, 10)))
        if response.headers.get('Content-Type', '').lower().startswith(('text/', 'application/json')):
            return None
        if response.status_code == 206 and offset:
            if response.headers.get('Content-Range') != f'bytes {offset}-{size-1}/{size}':
                return None
        elif response.status_code == 200:
            offset = 0
        else:
            return None
        length = response.headers.get('Content-Length')
        if length is not None and int(length) != size - offset:
            return None
        return response
    except (requests.RequestException, ValueError) as error:
        logging.getLogger(__name__).info('Mirror unavailable: error=%s', type(error).__name__)
        return None
