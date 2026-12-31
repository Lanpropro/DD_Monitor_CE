"""Official website backup manifest and 307 gateway for application ZIPs."""
import json
import logging
import re
from urllib.parse import urlsplit

import requests

from .release_repository import APP_REPOSITORY, manifest_offer


_HOSTS = ('.ctcontents.com', '.ctfile.com', '.ctfile.net', '.ctfile.cn')
MANIFEST_URL = 'https://ddmonitor.top/app-update.json'


def website_offer(client, cancelled):
    with client.get(MANIFEST_URL, stream=True, allow_redirects=False, timeout=(4, 8),
                    headers={'Accept': 'application/json'}) as response:
        if response.status_code != 200:
            return None
        body = bytearray()
        for chunk in response.iter_content(65536):
            if cancelled():
                raise InterruptedError('版本查询已取消')
            body.extend(chunk)
            if len(body) > 1024 * 1024:
                raise ValueError('本体更新清单超过大小限制')
    entry = json.loads(body.decode('utf-8-sig'))
    if not isinstance(entry, dict) or type(entry.get('size')) is not int:
        raise ValueError('官网更新清单格式无效')
    offer = manifest_offer(entry, APP_REPOSITORY)
    tag = offer['release_tag']
    releases = f'https://github.com/{APP_REPOSITORY}/releases'
    if (not gateway_url(offer) or offer['url'] != f"{releases}/download/{tag}/{offer['name']}"
            or not isinstance(offer.get('notes', ''), str)):
        raise ValueError('官网更新清单与正式发布不一致')
    offer.update(release_url=f'{releases}/tag/{tag}', _prefer_mirror=True)
    offer.setdefault('notes', '暂无更新说明')
    return offer


def gateway_url(offer):
    name = offer.get('name')
    if not isinstance(name, str) or not re.fullmatch(r'DDMonitorCE-[0-9A-Za-z.-]+-(?:exe|delta)\.zip', name):
        return None
    prefix = f'https://github.com/{APP_REPOSITORY}/releases/download/'
    if not offer['url'].startswith(prefix) or not re.fullmatch(
            r'[0-9A-Za-z.-]+/' + re.escape(name), offer['url'][len(prefix):]):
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
