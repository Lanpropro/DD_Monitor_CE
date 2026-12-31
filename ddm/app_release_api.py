"""Application release selection, revision matching and published notes."""
from pathlib import Path
import json
import logging
import tempfile
import requests
from .app_update_mirror import website_offer
from .update_version import app_tag, update_key, version_key
from .release_repository import APP_REPOSITORY, releases, asset_info, latest_manifest, manifest_offer


def _repair_manifest_asset(client, offer):
    """Resolve a renamed EXE asset while preserving manifest hash/size checks."""
    tag = offer.get('release_tag')
    if not tag:
        return offer
    try:
        with client.get(f'https://api.github.com/repos/{APP_REPOSITORY}/releases/tags/{tag}',
                        timeout=(5, 15)) as response:
            response.raise_for_status()
            release = response.json()
    except (requests.RequestException, IndexError):
        return offer
    assets = release.get('assets', []) if isinstance(release, dict) else []
    if (isinstance(release, dict) and release.get('tag_name') == tag and
            not release.get('draft') and not release.get('prerelease')):
        offer['published_at'] = release.get('published_at', '')
    if any(asset.get('name') == offer.get('name') and
           asset.get('browser_download_url') == offer.get('url') for asset in assets):
        return offer
    matches = [asset for asset in assets
               if asset.get('name', '').lower().endswith('-exe.zip')
               and asset.get('size') == offer.get('size')
               and asset.get('digest') == 'sha256:' + offer.get('sha256', '')]
    if len(matches) == 1:
        offer.update(asset_info(matches[0], APP_REPOSITORY))
    return offer


def release_notes(client, release_version, release_tag=None):
    from . import online as api
    version_key(release_version)
    tag = release_tag or 'v' + release_version.removeprefix('v')
    if version_key(app_tag(tag)[0]) != version_key(release_version):
        raise ValueError('发布说明标签与版本不一致')
    with client.get(f'https://api.github.com/repos/{api.APP_REPOSITORY}/releases/tags/{tag}',
                    timeout=(5, 15)) as response:
        response.raise_for_status()
        release = response.json()
    if (release.get('tag_name') != tag or release.get('draft') or release.get('prerelease')
            or not isinstance(release.get('body'), str) or not release['body'].strip()):
        raise ValueError('正式版本的在线发布说明无效')
    return release['body'].replace('\r\n', '\n').rstrip() + '\n'


def app_release(client, current_version, current_revision=0, *, cancelled=lambda: False, include_current=False):
    from . import online as api
    current = update_key(current_version, current_revision)

    def check_cancelled():
        if cancelled():
            raise InterruptedError('版本查询已取消')

    check_cancelled()
    try:
        manifest = api.latest_manifest(client, api.APP_REPOSITORY, 'app-update.json')
    except (requests.RequestException, json.JSONDecodeError, UnicodeDecodeError):
        manifest = None
    check_cancelled()
    if manifest is not None:
        offer = api.manifest_offer(manifest, api.APP_REPOSITORY)
        offer.pop('_prefer_mirror', None)
        offer = _repair_manifest_asset(client, offer)
        key = update_key(offer['version'], offer['revision'])
        if key < current or (key == current and not include_current):
            return None
        check_cancelled()
        offer.setdefault('notes', '暂无更新说明')
        try:
            offer['notes'] = api.release_notes(client, offer['version'], offer['release_tag'])
        except (requests.RequestException, ValueError):
            pass
        return offer
    # The website mirrors the release notes too. Do not call GitHub for repairs or notes here.
    try:
        offer = website_offer(client, cancelled)
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        logging.getLogger(__name__).info('Website update manifest unavailable: error=%s', type(error).__name__)
        offer = None
    check_cancelled()
    if offer is not None:
        key = update_key(offer['version'], offer['revision'])
        return offer if key > current or (include_current and key == current) else None
    candidates = []
    for release in api.releases(api.APP_REPOSITORY, client):
        try:
            base, number = app_tag(release.get('tag_name', ''))
            key = version_key(base)
        except ValueError:
            continue
        if key >= current[0]:
            candidates.append((key, base, number, release))
    if not candidates:
        return None
    latest_base = max(candidate[0] for candidate in candidates)
    best, best_offer = current, None
    for key, base, number, release in sorted(candidates, key=lambda entry: (entry[0], entry[2]), reverse=True):
        if key != latest_base:
            continue
        if number and (key, number) <= best:
            continue
        metadata = next((asset for asset in release.get('assets', []) if asset.get('name') == 'app-update.json'), None)
        if metadata is not None:
            info = api.asset_info(metadata, api.APP_REPOSITORY)
            if info['size'] > 1024 * 1024:
                raise ValueError('本体更新清单超过大小限制')
            with tempfile.TemporaryDirectory(prefix='ddm-app-manifest-') as temporary:
                path = api.download(info, Path(temporary)/'app-update.json', client, cancelled)
                data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
            data.setdefault('release_tag', release['tag_name'])
            offer = api.manifest_offer(data, api.APP_REPOSITORY)
            offer.pop('_prefer_mirror', None)
            if version_key(offer['version']) != key or (number and offer['revision'] != number):
                raise ValueError('更新清单与正式发布记录不一致')
        else:
            if (key, number) <= best:
                continue
            offer = {'version': base, 'revision': number, 'release_tag': release['tag_name']}
            assets = [asset for asset in release.get('assets', [])
                      if asset.get('name', '').lower().endswith('-exe.zip')]
            if len(assets) != 1:
                raise ValueError('新版尚未提供唯一的 Windows EXE 更新包')
            offer.update(api.asset_info(assets[0], api.APP_REPOSITORY))
        offer.update(notes=release.get('body') or offer.get('notes') or '暂无更新说明',
                     release_url=release.get('html_url', ''), published_at=release.get('published_at', ''))
        candidate = update_key(offer['version'], offer['revision'])
        if candidate > best:
            best, best_offer = candidate, offer
    return best_offer
