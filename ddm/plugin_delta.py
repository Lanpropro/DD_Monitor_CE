"""Release companions and reconstruction for single-plugin updates."""
import hashlib
import json
from pathlib import Path
import re
import zipfile

from .plugin_manifest import PLUGIN_ID, PLUGIN_INVENTORY, read_manifest
from .plugin_icons import decode_catalog_icon
from .release_repository import PLUGIN_REPOSITORY, asset_info
from .update_version import plugin_version_key, version_key


DELTA_MANIFEST = '.ddm-delta.json'
METADATA_LIMIT = 192 * 1024
SHA256 = re.compile(r'[0-9a-f]{64}')
COMPANION_ERRORS = (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile)


def companion_assets(full, release):
    stem = full['name'].removesuffix('.zip')
    names = {stem + suffix: key for suffix, key in (('.meta.json', 'metadata'), ('.delta.zip', 'delta'))}
    companions = {}
    for asset in release.get('assets', []):
        key = names.get(asset.get('name'))
        if not key:
            continue
        try:
            info = asset_info(asset, PLUGIN_REPOSITORY)
            if info['url'] != full['url'].rsplit('/', 1)[0] + '/' + info['name']:
                continue
            admissible = info['size'] <= METADATA_LIMIT if key == 'metadata' else info['size'] < full['size']
            if admissible:
                companions[key] = info
        except (KeyError, TypeError, ValueError):
            continue
    return companions


def catalog_details(data, plugin_id, version, full, companions):
    if (data['schema'], data['id'], data['version'], data['full_sha256']) != (1, plugin_id, version, full['sha256']):
        raise ValueError('插件商店元数据与正式附件不一致')
    details = {key: data[key] for key in ('name', 'description', 'min_app_version', 'author', 'icon_png')}
    if (not all(isinstance(value, str) for value in details.values())
            or not all(details[key].strip() for key in ('name', 'description'))
            or (details['icon_png'] and not decode_catalog_icon(details['icon_png']))):
        raise ValueError('插件商店元数据无效')
    if 'repository' in data:
        details['repository'] = data['repository']
    version_key(details['min_app_version'])
    declared, delta = data.get('delta'), companions.get('delta')
    if (isinstance(declared, dict) and delta
            and all(declared.get(key) == delta[key] for key in ('name', 'sha256', 'size'))):
        try:
            source = declared['from_version']
            if isinstance(source, str) and plugin_version_key(source) < plugin_version_key(version):
                details['delta'] = dict(delta, from_version=source)
        except (KeyError, ValueError):
            pass
    return details


def _relative_file(name):
    parts = name.split('/')
    if (any(part in ('', '.', '..') or part.endswith(('.', ' ')) for part in parts)
            or any(char in name for char in ('\\', ':', '\x00', '\r', '\n'))
            or name.casefold() in (PLUGIN_INVENTORY, DELTA_MANIFEST)):
        raise ValueError('插件增量包包含无效路径')
    return parts


def _installed_file(path):
    if path.resolve() != path or not path.is_file():
        raise ValueError('本机插件文件缺失或路径已变化')
    return path


def reconstruct(archive, output, root, plugin_id, source_version, version, cancelled):
    root = Path(root).absolute()
    if root.resolve() != root or not root.is_dir():
        raise ValueError('待更新插件目录无效')
    installed = read_manifest(str(root), plugin_id)
    if not installed or installed['version'] != source_version:
        raise ValueError('插件增量基线已变化')
    inventory = _installed_file(root / PLUGIN_INVENTORY)
    if inventory.stat().st_size > METADATA_LIMIT:
        raise ValueError('本机插件文件清单过大')
    owned = set(inventory.read_text(encoding='utf-8-sig').splitlines())
    with zipfile.ZipFile(archive) as patch:
        prefix = plugin_id + '/'
        files = [item for item in patch.infolist() if not item.is_dir()]
        if (not 1 < len(files) <= 257 or any(not item.filename.startswith(prefix)
                or item.flag_bits & 1 or (item.external_attr >> 16) & 0o170000 == 0o120000 for item in files)
                or len({item.filename.casefold() for item in files}) != len(files)):
            raise ValueError('插件增量包结构无效')
        pieces = {item.filename[len(prefix):]: item for item in files}
        metadata = pieces.pop(DELTA_MANIFEST)
        if metadata.file_size > METADATA_LIMIT:
            raise ValueError('插件增量文件清单过大')
        manifest = json.loads(patch.read(metadata))
        if (manifest['schema'], manifest['id'], manifest['from_version'], manifest['version']) != (
                1, plugin_id, source_version, version):
            raise ValueError('插件增量包的 ID 或版本不匹配')
        targets = manifest['files']
        if (not isinstance(targets, dict) or not 0 < len(targets) <= 256
                or not {'plugin.py', 'plugin.json'} <= targets.keys() or 'plugin.json' not in pieces
                or not pieces.keys() <= targets.keys()
                or len({name.casefold() for name in targets}) != len(targets)):
            raise ValueError('插件增量文件清单不完整')
        total = 0
        for name, record in targets.items():
            _relative_file(name)
            if (not isinstance(record, list) or len(record) != 2 or type(record[0]) is not int or record[0] < 0
                    or not isinstance(record[1], str) or not SHA256.fullmatch(record[1])
                    or (name in pieces and pieces[name].file_size != record[0])):
                raise ValueError('插件增量文件大小或摘要无效')
            total += record[0]
        if total > 100 * 1024 * 1024:
            raise ValueError('插件增量重建超过安装大小限制')
        with zipfile.ZipFile(output, 'w') as assembled:
            for name, (size, expected) in targets.items():
                if cancelled():
                    raise InterruptedError('插件更新已取消')
                if name not in pieces and name not in owned:
                    raise ValueError('本机缺少已登记的插件文件')
                source = patch.open(pieces[name]) if name in pieces else _installed_file(root / name).open('rb')
                digest, received = hashlib.sha256(), 0
                with source, assembled.open(prefix + name, 'w') as target:
                    while chunk := source.read(128 * 1024):
                        if cancelled():
                            raise InterruptedError('插件更新已取消')
                        received += len(chunk)
                        if received > size:
                            raise ValueError('插件增量文件大小不一致')
                        digest.update(chunk)
                        target.write(chunk)
                if received != size or digest.hexdigest() != expected:
                    raise ValueError('插件增量文件校验失败')
    return output


def download_package(offer, installed, temporary, client, cancelled, progress, *, plugins_root):
    from . import online

    delta = offer.get('delta')
    plugin_id = offer['id']
    if (installed and isinstance(delta, dict) and PLUGIN_ID.fullmatch(plugin_id)
            and installed['version'] == delta.get('from_version')):
        try:
            full_url = offer['url']
            url = full_url.removesuffix('.zip') + '.delta.zip'
            if full_url.endswith('.zip') and delta['url'] == url:
                asset = asset_info({'name': url.rsplit('/', 1)[-1], 'browser_download_url': url,
                                    'digest': 'sha256:' + delta['sha256'], 'size': delta['size']}, PLUGIN_REPOSITORY)
                if asset['size'] < offer['size']:
                    archive = online.download(asset, temporary / 'delta.zip', client, cancelled, progress)
                    return reconstruct(archive, temporary / 'rebuilt.zip', Path(plugins_root) / plugin_id,
                                       plugin_id, installed['version'], offer['version'], cancelled)
        except InterruptedError:
            raise
        except COMPANION_ERRORS:
            pass
    return online.download(offer, temporary / 'plugin.zip', client, cancelled, progress)
