"""Select and reconstruct a complete Windows update from a file delta."""
import hashlib
import json
import logging
from pathlib import Path
import re
import zipfile

import requests

from . import update_install
from .release_repository import APP_REPOSITORY, asset_info
from .update_version import revision, update_key
from .version import DISPLAY_NAME


BUILD = 'ddm-build.json'
DELTA_MANIFEST = 'ddm-delta.json'
MAIN_EXE = f'{DISPLAY_NAME}.exe'
MAX_MANIFEST_BYTES = 8 * 1024 ** 2
_SHA256 = re.compile(r'[0-9a-f]{64}')
_COMMIT = re.compile(r'[0-9a-f]{40}')


def build_identity(build):
    version, number, commit = build['version'], revision(build.get('revision', 0)), build['source_commit']
    if not isinstance(version, str):
        raise ValueError('增量更新的版本无效')
    update_key(version, number)
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        raise ValueError('增量更新的源码提交无效')
    return {'version': version, 'revision': number, 'source_commit': commit}


def installed_base(root):
    with update_install.destination(root, BUILD).open(encoding='utf-8-sig') as handle:
        build = json.load(handle)
    if build.get('platform') != 'windows-x64' or build.get('update_protocol') != 1:
        raise ValueError('增量更新的本机平台或协议不匹配')
    return build_identity(build)


def delta_asset(offer):
    delta = offer['delta']
    base = build_identity(delta['base'])
    if update_key(base['version'], base['revision']) >= update_key(offer['version'], offer.get('revision', 0)):
        raise ValueError('增量更新的来源版本无效')
    name = delta['asset_name']
    if not isinstance(name, str) or not re.fullmatch(r'DDMonitorCE-[0-9A-Za-z.\-]+-delta\.zip', name):
        raise ValueError('增量更新附件名无效')
    url = f"https://github.com/{APP_REPOSITORY}/releases/download/{offer['release_tag']}/{name}"
    if delta['url'] != url:
        raise ValueError('增量更新必须来自同一正式发布')
    asset = asset_info({'browser_download_url': url, 'name': name, 'size': delta['size'],
                        'digest': 'sha256:' + delta['sha256']}, APP_REPOSITORY)
    if asset['size'] >= offer['size']:
        raise ValueError('增量附件没有比完整包更小')
    if offer.get('_prefer_mirror'):
        asset['_prefer_mirror'] = True
    return base, asset


def select_delta(offer, root):
    if not offer.get('delta'):
        return None
    try:
        base, asset = delta_asset(offer)
        if installed_base(Path(root).resolve()) == base:
            return base, asset
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        pass
    return None


def stage_delta(package, files, root, stage, base, cancelled):
    entry = files.pop(DELTA_MANIFEST, None)
    if entry is None or entry.file_size > MAX_MANIFEST_BYTES:
        raise ValueError('增量包缺少有效的文件清单')
    manifest = json.loads(package.read(entry))
    if not isinstance(manifest, dict) or manifest.get('schema') != 1 or manifest.get('base') != base:
        raise ValueError('增量包的来源构建不匹配')
    try:
        local_base = installed_base(root)
    except (AttributeError, KeyError, OSError, TypeError) as error:
        raise ValueError('无法读取本机的增量更新基线') from error
    if local_base != base:
        raise ValueError('增量更新基线已变化')
    targets = manifest.get('files')
    if (not isinstance(targets, dict) or not {BUILD, MAIN_EXE} <= files.keys()
            or not files.keys() <= targets.keys() or len({name.casefold() for name in targets}) != len(targets)):
        raise ValueError('增量包的文件清单不完整或重复')
    size = 0
    for name, expected in targets.items():
        update_install.relative_path(name)
        if (not isinstance(expected, list) or len(expected) != 2 or type(expected[0]) is not int
                or expected[0] < 0 or not isinstance(expected[1], str) or not _SHA256.fullmatch(expected[1])
                or (name in files and files[name].file_size != expected[0])):
            raise ValueError('增量包的文件大小或摘要无效')
        size += expected[0]
    update_install.check_staging_space(root, stage, len(targets), size)
    for name, (length, expected_sha) in targets.items():
        if cancelled():
            raise InterruptedError('更新准备已取消')
        installed = update_install.destination(root, name)
        target = update_install.destination(stage, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        if name in files:
            source = package.open(files[name])
        else:
            try:
                if installed.stat().st_size != length:
                    raise ValueError('本机程序文件与增量包基线不一致')
                source = installed.open('rb')
            except OSError as error:
                raise ValueError('无法复用本机程序文件') from error
        sha = hashlib.sha256()
        with source, target.open('wb') as output:
            copied = 0
            while chunk := source.read(1024 * 1024):
                if cancelled():
                    raise InterruptedError('更新准备已取消')
                copied += len(chunk)
                if copied > length:
                    raise ValueError('增量文件大小与预期不一致')
                sha.update(chunk)
                output.write(chunk)
        if copied != length or sha.hexdigest() != expected_sha:
            raise ValueError('增量文件 SHA-256 校验失败')
    return list(targets)


def download_and_prepare(offer, target, client, cancelled, progress, *, root, executable, data_root):
    from . import online

    def prepare(asset, **kwargs):
        archive = online.download(asset, target, client, cancelled, progress)
        return update_install.prepare(archive, root, executable, cancelled, offer['version'],
                                      data_root=data_root, expected_revision=offer.get('revision', 0), **kwargs)

    delta = select_delta(offer, root)
    if delta:
        base, asset = delta
        try:
            return prepare(asset, delta_base=base)
        except (requests.RequestException, ValueError, zipfile.BadZipFile) as error:
            logging.getLogger(__name__).info('Incremental update unavailable, using full package: %s',
                                             type(error).__name__)
            Path(target).unlink(missing_ok=True)
    return prepare(offer)
