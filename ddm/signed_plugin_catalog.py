"""Authenticated snapshots of the official plugin Releases, shared by the store and updater."""
import base64
import json
import re
import time

import requests

from . import plugin_delta
from .plugin_manifest import PLUGIN_ID, UNLISTED_STORE_PLUGINS
from .release_repository import PLUGIN_REPOSITORY, asset_info
from .update_version import PLUGIN_VERSION_PATTERN, plugin_version_key, version_key


PUBLIC_KEY = 'cMAWXdIEmvgTHkG7Qne4MkpdZeWha6TgcT6yr5BocEQ='
SOURCES = (f'https://raw.githubusercontent.com/{PLUGIN_REPOSITORY}/store-catalog/catalog/',
           'https://ddmonitor.top/catalog/')
MAX_BYTES = 4 * 1024 * 1024
_RELEASES = f'https://github.com/{PLUGIN_REPOSITORY}/releases'


def _offer(release, preview):
    tag = release['tag_name']
    assets = release['assets']
    if (not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', tag) or release.get('draft')
            or release['html_url'] != f'{_RELEASES}/tag/{tag}'
            or not isinstance(release['body'], str) or not isinstance(release['published_at'], str)
            or not isinstance(assets, list) or not 1 <= len(assets) <= 3):
        raise ValueError('插件目录中的发布来源无效')
    full = asset_info(assets[0], PLUGIN_REPOSITORY)
    data = assets[0]['catalog']
    pid, version = data['id'], data['version']
    prerelease = release['prerelease']
    if (not PLUGIN_ID.fullmatch(pid) or not re.fullmatch(PLUGIN_VERSION_PATTERN, version)
            or not re.fullmatch(pid.replace('_', '[-_]') + '-v?' + re.escape(version) + r'\.zip', full['name'])
            or type(prerelease) is not bool or (prerelease and not preview)
            or ('-preview.' in version and not prerelease)):
        raise ValueError('插件身份或发布通道无效')
    for asset in assets:
        if (not isinstance(asset, dict) or type(asset['size']) is not int
                or asset['browser_download_url'] != f"{_RELEASES}/download/{tag}/{asset['name']}"):
            raise ValueError('插件附件与发布地址不一致')
    companions = plugin_delta.companion_assets(full, release)
    details = plugin_delta.catalog_details(data, pid, version, full, companions)
    if len(companions) != len(assets) - 1 or ('delta' in data and 'delta' not in details):
        raise ValueError('插件附属文件与目录不一致')
    return dict(id=pid, version=version, prerelease=prerelease, notes=release['body'],
                release_url=release['html_url'], published_at=release['published_at'],
                url=full['url'], sha256=full['sha256'], size=full['size'], available=True, cached=False, **details)


def verify(envelope, preview):
    # Verify the original bytes before parsing any URLs or plugin metadata.
    from Crypto.Signature import eddsa
    if not isinstance(envelope, dict) or set(envelope) != {'payload', 'signature'}:
        raise ValueError('签名目录封装无效')
    payload = base64.b64decode(envelope['payload'], validate=True)
    signature = base64.b64decode(envelope['signature'], validate=True)
    key = eddsa.import_public_key(base64.b64decode(PUBLIC_KEY, validate=True))
    eddsa.new(key, 'rfc8032').verify(payload, signature)
    doc = json.loads(payload.decode('utf-8'))
    issued = doc['generated_at']
    if (doc['schema'] != 1 or doc['repository'] != PLUGIN_REPOSITORY
            or doc['channel'] != ('preview' if preview else 'stable')
            or type(issued) is not int or issued <= 0 or issued > time.time() + 600
            or not isinstance(doc['releases'], list) or not doc['releases']):
        raise ValueError('插件目录身份或时间无效')
    offers = [_offer(release, preview) for release in doc['releases']]
    if len({(offer['id'], offer['prerelease']) for offer in offers}) != len(offers):
        raise ValueError('插件目录存在重复版本')
    return issued, offers


def select(offers, current_version):
    """An incompatible preview must not hide a compatible stable release."""
    current = version_key(current_version)
    selected = {}
    for offer in offers:
        pid = offer['id']
        if pid in UNLISTED_STORE_PLUGINS:
            continue
        compatible = version_key(offer['min_app_version']) <= current
        rank = (compatible, plugin_version_key(offer['version']), not offer['prerelease'])
        if pid not in selected or rank > selected[pid][0]:
            selected[pid] = rank, offer
    return [offer for _, offer in selected.values()]


def fetch(client, preview, previous, cancelled):
    name = 'preview.json' if preview else 'stable.json'
    failure = None
    for base in SOURCES:
        if cancelled():
            raise InterruptedError('插件目录查询已取消')
        try:
            with client.get(base + name, timeout=(3, 8), stream=True, allow_redirects=False,
                            headers={'Accept': 'application/json'}) as response:
                if response.status_code == 404:
                    continue
                if response.status_code != 200:
                    raise ValueError('静态插件目录暂不可用')
                body = bytearray()
                for chunk in response.iter_content(65536):
                    if cancelled():
                        raise InterruptedError('插件目录查询已取消')
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        raise ValueError('插件目录过大')
            envelope = json.loads(body)
            issued, offers = verify(envelope, preview)
            if (issued < time.time() - 14 * 86400 or issued < previous.get('generated_at', 0)
                    or (issued == previous.get('generated_at') and envelope != previous.get('signed'))):
                raise ValueError('插件目录过期或版本回退')
            return envelope, issued, offers
        except (requests.RequestException, ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError) as error:
            failure = error
    # Only two explicit 404s before first adoption permit legacy Release discovery.
    if failure is not None or 'signed' in previous:
        raise ValueError('无法取得有效的官方签名插件目录') from failure
    return None
