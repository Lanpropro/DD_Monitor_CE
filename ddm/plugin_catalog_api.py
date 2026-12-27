"""Discover official Release ZIPs, inspect their manifests and cache verified offers."""
from pathlib import Path
import math
import re
import json
import tempfile
import time
import zipfile
from types import SimpleNamespace
import requests
from . import image_cache, plugin_delta, signed_plugin_catalog
from .cache_cleanup import store_catalog
from .update_version import PLUGIN_VERSION_PATTERN, plugin_version_key, version_key
from .plugin_manifest import PLUGIN_ID, UNLISTED_STORE_PLUGINS, read_manifest
from .plugin_icons import package_icon
from .plugin_packages import PluginPackages
from .file_ops import replace_directory
from .release_repository import GitHubRateLimit


CATALOG_CHECK_SECONDS = 15 * 60
CATALOG_CACHE_VERSION = 2
PLUGIN_ARCHIVE = re.compile(r'([a-z][a-z0-9_-]*)-v?(' + PLUGIN_VERSION_PATTERN + r')\.zip')
_PACKAGE_METADATA = ('name', 'description', 'min_app_version', 'author', 'icon_png')
_retry_deadlines = {}


def _package_metadata(path, plugin_id, plugin_version):
    # Reuse the installer's package/path limits without loading plugin code.
    with tempfile.TemporaryDirectory(prefix='ddm-catalog-check-') as temporary:
        host = SimpleNamespace(plugins_dir=temporary, enabled=None, plugin_settings={})
        installed = PluginPackages(host).install_zip(
            path, manifest_reader=read_manifest, directory_replace=replace_directory)
        if installed != plugin_id:
            raise ValueError('安装包 ID 与附件文件名不一致')
        folder = Path(temporary) / installed
        manifest = read_manifest(str(folder), installed)
        if manifest['version'] != plugin_version:
            raise ValueError('安装包版本与附件文件名不一致')
        plugin_version_key(manifest['version'])
        minimum = manifest.get('min_app_version', '0.3')
        version_key(minimum)
        author = manifest.get('author', '')
        if not isinstance(author, str):
            raise ValueError('插件作者必须是字符串')
        return {key: manifest[key] for key in ('name', 'description', 'repository') if key in manifest} | {
            'min_app_version': minimum, 'author': author,
            'icon_png': package_icon(folder, manifest.get('icon'))}


def plugin_catalog(client, current_version, cache=None, *, include_preview=False, cancelled=lambda: False):
    from . import online as api
    try:
        published = api.releases(api.PLUGIN_REPOSITORY, client, cache=cache,
                                 include_preview=include_preview, cancelled=cancelled)
    except requests.RequestException as error:
        if isinstance(error, GitHubRateLimit) and cache is not None:
            cache['retry_at'] = error.retry_at
        saved = [offer for offer in (cache or {}).get('offers', []) if include_preview or not offer.get('prerelease')]
        saved = _compatible_offers(saved, current_version)
        if not saved:
            raise
        return [dict(offer, cached=True) for offer in saved]
    candidates = {}
    for release in published:
        if release.get('draft') or (release.get('prerelease') and not include_preview):
            continue
        for asset in release.get('assets', []):
            match = PLUGIN_ARCHIVE.fullmatch(asset.get('name', ''))
            if not match:
                continue
            plugin_id, plugin_version = match.groups()
            plugin_id = plugin_id.replace('-', '_')
            prerelease = bool(release.get('prerelease') or '-preview.' in plugin_version)
            if prerelease and not include_preview:
                continue
            if plugin_id in UNLISTED_STORE_PLUGINS:
                continue
            channels = candidates.setdefault(plugin_id, {})
            previous = channels.get(prerelease)
            if previous is None or plugin_version_key(plugin_version) > plugin_version_key(previous[0]):
                channels[prerelease] = (plugin_version, asset, release, prerelease)
    saved = {offer['id']: offer for offer in (cache or {}).get('offers', [])}
    offers = []
    for plugin_id, channels in candidates.items():
        if cancelled():
            raise InterruptedError('插件目录查询已取消')
        primary = max(channels.values(), key=lambda item: (plugin_version_key(item[0]), not item[3]))
        offer = _verified_offer(client, current_version, plugin_id, primary, saved.get(plugin_id, {}), cancelled)
        if offer['prerelease'] and not offer['available'] and False in channels:
            stable = _verified_offer(client, current_version, plugin_id, channels[False], saved.get(plugin_id, {}), cancelled)
            if stable['available']:
                offer = stable
        offers.append(offer)
    if cache is not None:
        cache['source'] = 'releases'
    return offers


def _verified_offer(client, current_version, plugin_id, candidate, previous, cancelled):
    from . import online as api
    plugin_version, asset, release, prerelease = candidate
    offer = {'id': plugin_id, 'name': plugin_id, 'description': '',
             'version': plugin_version, 'min_app_version': '0.3',
             'notes': release.get('body') or '', 'author': '', 'icon_png': '',
             'release_url': release.get('html_url', ''), 'published_at': release.get('published_at', ''),
             'available': True, 'cached': False,
             'prerelease': prerelease}
    try:
        info = api.asset_info(asset, api.PLUGIN_REPOSITORY)
        companions = plugin_delta.companion_assets(info, release)
        if (previous.get('version') == plugin_version and
                all(previous.get(key) == info[key] for key in ('url', 'sha256', 'size')) and
                previous.get('companions', {}) == companions and
                all(key in previous for key in _PACKAGE_METADATA) and
                (previous.get('available') or previous.get('reason', '').startswith('请先更新本体至 '))):
            offer.update({key: previous[key] for key in _PACKAGE_METADATA})
            if 'repository' in previous:
                offer['repository'] = previous['repository']
            if companions:
                offer['companions'] = companions
                if previous.get('delta'):
                    offer['delta'] = previous['delta']
        else:
            with tempfile.TemporaryDirectory(prefix='ddm-catalog-') as temporary:
                details = None
                if 'metadata' in companions:
                    try:
                        path = api.download(companions['metadata'], Path(temporary) / 'plugin.json', client, cancelled)
                        data = json.loads(Path(path).read_bytes())
                        details = plugin_delta.catalog_details(data, plugin_id, plugin_version, info, companions)
                    except InterruptedError:
                        raise
                    except plugin_delta.COMPANION_ERRORS:
                        pass
                if details is None:
                    path = api.download(info, Path(temporary) / 'plugin.zip', client, cancelled)
                    details = _package_metadata(path, plugin_id, plugin_version)
                else:
                    offer['companions'] = companions
                offer.update(details)
        # Asset names are filenames, not the plugin's display name.
        offer.update({key: info[key] for key in ('url', 'sha256', 'size')})
        if version_key(current_version) < version_key(offer['min_app_version']):
            offer.update(available=False, reason='请先更新本体至 ' + offer['min_app_version'])
    except InterruptedError:
        raise
    except (requests.RequestException, OSError, ValueError, zipfile.BadZipFile, KeyError, TypeError) as error:
        offer.update(available=False, reason='插件包核验失败：' + str(error))
    return offer


def _compatible_offers(offers, current_version):
    result = []
    for offer in offers:
        if offer['id'] in UNLISTED_STORE_PLUGINS:
            continue
        offer = dict(offer)
        minimum = offer.get('min_app_version', '0.3')
        if offer.get('reason', '').startswith('请先更新本体至 '):
            offer.pop('reason')
            offer['available'] = True
        if offer.get('available') and version_key(current_version) < version_key(minimum):
            offer.update(available=False, reason='请先更新本体至 ' + minimum)
        result.append(offer)
    return result


def load_plugin_cache(path, *, current_version=None, remember_signed=False):
    from . import online as api
    data = None
    try:
        path = Path(path)
        if path.stat().st_size > signed_plugin_catalog.MAX_BYTES + 1024:
            return {}
        data = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(data, dict) and 'signed' in data:
            from .version import VERSION
            preview = data['include_preview']
            if type(preview) is not bool or not isinstance(data['checked_at'], (int, float)):
                raise ValueError('签名目录缓存时间或通道无效')
            issued, entries = signed_plugin_catalog.verify(data['signed'], preview)
            current = current_version or VERSION
            offers = _compatible_offers(signed_plugin_catalog.select(entries, current), current)
            return dict(signed=data['signed'], generated_at=issued, include_preview=preview,
                        checked_at=data['checked_at'], offers=offers)
        if (not isinstance(data, dict) or data.get('repository') != api.PLUGIN_REPOSITORY
                or data.get('catalog_version') != CATALOG_CACHE_VERSION
                or not isinstance(data['checked_at'], (int, float)) or not isinstance(data['offers'], list)):
            return {}
        for offer in data['offers']:
            if (not isinstance(offer, dict) or not isinstance(offer.get('id'), str) or not PLUGIN_ID.fullmatch(offer['id'])
                    or not isinstance(offer['name'], str) or not isinstance(offer['description'], str)):
                return {}
            version_key(offer.get('min_app_version', '0.3'))
            if offer.get('version'):
                plugin_version_key(offer['version'])
            if offer.get('available') or offer.get('url'):
                api.asset_info({'browser_download_url': offer['url'], 'digest': 'sha256:' + offer['sha256'],
                            'size': offer['size'], 'name': offer['name']}, api.PLUGIN_REPOSITORY)
        for key, kind in (('manifest', dict), ('releases', list)):
            if key in data and (not isinstance(data[key], dict) or not isinstance(data[key].get('data'), kind)
                                or not isinstance(data[key].get('etag', ''), str)):
                return {}
        return data
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError):
        if remember_signed and isinstance(data, dict) and 'signed' in data:
            return {'signed': None}
        return {}


def plugin_catalog_path(root, include_preview=False):
    filename = 'plugin-catalog-preview.json' if include_preview else 'plugin-catalog.json'
    return Path(root) / 'cache' / filename


def plugin_catalog_retry_at(path, cache):
    if 'signed' in cache:
        return 0
    saved = cache.get('retry_at', 0)
    if not isinstance(saved, (int, float)) or not math.isfinite(saved):
        saved = 0
    return max(saved, _retry_deadlines.get(Path(path).absolute().parent, 0))


def _save_catalog(path, snapshot, stamp, current_version, issued=0):
    # A settings refresh and a background check can run in separate processes.
    # Recheck the winner under the same SQLite write lock as the atomic replacement.
    winner = None

    def accept():
        nonlocal winner
        current = load_plugin_cache(path, current_version=current_version, remember_signed=True)
        if 'signed' in current and (not issued or current.get('generated_at', 0) > issued
                or (current.get('generated_at') == issued and current['signed'] != snapshot['signed'])):
            winner = current.get('offers')
            return False
        return True

    try:
        store_catalog(path, json.dumps(snapshot, ensure_ascii=False, separators=(',', ':')).encode(),
                      stamp, accept=accept)
    except OSError:
        pass
    return winner


def cached_plugin_catalog(client, current_version, path, force=False, *, include_preview=False, cancelled=lambda: False):
    from . import online as api
    stamp = image_cache.ticket()
    cache = api.load_plugin_cache(path, current_version=current_version, remember_signed=True)
    if 'offers' in cache and cache.get('include_preview', False) != include_preview:
        cache = {'signed': None} if 'signed' in cache else {}
    now = time.time()
    if (not force and 'checked_at' in cache and not cache.get('retry_at')
            and 0 <= now - cache['checked_at'] < api.CATALOG_CHECK_SECONDS):
        return api._compatible_offers(cache['offers'], current_version)
    try:
        signed = signed_plugin_catalog.fetch(client, include_preview, cache, cancelled)
    except ValueError:
        if not cache.get('offers'):
            raise
        return [dict(offer, cached=True) for offer in _compatible_offers(cache['offers'], current_version)]
    if signed is not None:
        envelope, issued, entries = signed
        if cancelled():
            raise InterruptedError('插件目录查询已取消')
        snapshot = dict(signed=envelope, include_preview=include_preview, checked_at=now)
        winner = _save_catalog(path, snapshot, stamp, current_version, issued)
        if winner is not None:
            return winner
        return _compatible_offers(signed_plugin_catalog.select(entries, current_version), current_version)

    # Before initial publication only, the old API and its rate limit still apply.
    retry_at = plugin_catalog_retry_at(path, cache)
    if retry_at > now:
        saved = [offer for offer in cache.get('offers', []) if include_preview or not offer.get('prerelease')]
        saved = _compatible_offers(saved, current_version)
        if not saved:
            raise GitHubRateLimit(retry_at)
        return [dict(offer, cached=True) for offer in saved]
    cache.pop('retry_at', None)
    offers = None
    try:
        offers = api.plugin_catalog(client, current_version, cache=cache,
                                    include_preview=include_preview, cancelled=cancelled)
        if not cache.get('retry_at'):
            cache.update(offers=offers, checked_at=now)
    finally:
        if not cancelled() and (cache.get('retry_at') or offers is not None):
            if cache.get('retry_at'):
                _retry_deadlines[Path(path).absolute().parent] = cache['retry_at']
            cache.update(repository=api.PLUGIN_REPOSITORY, catalog_version=CATALOG_CACHE_VERSION,
                         include_preview=include_preview)
            cache.setdefault('checked_at', 0)
            cache.setdefault('offers', [])
            winner = _save_catalog(path, cache, stamp, current_version)
            if winner is not None:
                offers = winner
    return offers
