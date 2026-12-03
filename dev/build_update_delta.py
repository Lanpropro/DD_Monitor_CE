"""Generate a release delta from two complete Windows portable ZIPs."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ddm import update_delta, update_install
from dev.build_setup import PORTABLE_ONLY


def file_hash(archive, entry):
    with archive.open(entry) as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def read_build(archive, files):
    build = json.loads(archive.read(files[update_delta.BUILD]).decode('utf-8-sig'))
    if build.get('platform') != 'windows-x64' or build.get('update_protocol') != 1:
        raise ValueError('差分更新需要使用正式的 Windows x64 便携 ZIP')
    return update_delta.build_identity(build)


def build_delta(previous_zip, target_zip, metadata_path):
    metadata_path = Path(metadata_path)
    metadata = json.loads(metadata_path.read_text(encoding='utf-8-sig'))
    metadata.pop('delta', None)
    with (zipfile.ZipFile(previous_zip) as previous, zipfile.ZipFile(target_zip) as target,
          tempfile.TemporaryDirectory(prefix='ddm-delta-', dir=metadata_path.parent) as temporary):
        previous_files, target_files = update_install.archive_files(previous), update_install.archive_files(target)
        base = read_build(previous, previous_files)
        build = read_build(target, target_files)
        if (build['version'], build['revision']) != (metadata['version'], metadata.get('revision', 0)):
            raise ValueError('目标便携包与更新清单的版本或修订号不一致')
        if update_delta.DELTA_MANIFEST in target_files or update_delta.MAIN_EXE not in target_files:
            raise ValueError('目标便携版缺少固定程序入口或占用了增量清单路径')
        name = (f"DDMonitorCE-v{base['version']}-r{base['revision']}-to-"
                f"v{build['version']}-r{build['revision']}-delta.zip")
        candidate = Path(temporary) / name
        manifest = {'schema': 1, 'base': base, 'files': {}}
        with zipfile.ZipFile(candidate, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for path, item in target_files.items():
                sha = file_hash(target, item)
                manifest['files'][path] = [item.file_size, sha]
                old = previous_files.get(path)
                if (path not in (update_delta.BUILD, update_delta.MAIN_EXE) and path not in PORTABLE_ONLY
                        and old is not None and (old.file_size, old.CRC) == (item.file_size, item.CRC)
                        and file_hash(previous, old) == sha):
                    continue
                with target.open(item) as source, archive.open('program/' + path, 'w') as output:
                    shutil.copyfileobj(source, output)
            manifest_bytes = json.dumps(manifest, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            if len(manifest_bytes) > update_delta.MAX_MANIFEST_BYTES:
                raise ValueError('增量文件清单超过大小限制')
            archive.writestr('program/' + update_delta.DELTA_MANIFEST, manifest_bytes)
        size = candidate.stat().st_size
        result = None
        if size < metadata['size']:
            with candidate.open('rb') as handle:
                digest = hashlib.file_digest(handle, 'sha256').hexdigest()
            metadata['delta'] = {'base': base, 'asset_name': name, 'size': size, 'sha256': digest,
                                 'url': metadata['url'].rsplit('/', 1)[0] + '/' + name}
            update_delta.delta_asset(metadata)
            result = candidate.replace(metadata_path.parent / name)
        metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        return result


def verify_delta(metadata, target_zip, artifact_dir):
    base, asset = update_delta.delta_asset(metadata)
    path = Path(artifact_dir) / asset['name']
    with path.open('rb') as handle:
        if path.stat().st_size != asset['size'] or hashlib.file_digest(handle, 'sha256').hexdigest() != asset['sha256']:
            raise ValueError('增量附件与发布清单不一致')
    with zipfile.ZipFile(path) as delta, zipfile.ZipFile(target_zip) as target:
        files, expected = update_install.archive_files(delta), update_install.archive_files(target)
        manifest = json.loads(delta.read(files.pop(update_delta.DELTA_MANIFEST)))
        if manifest['schema'] != 1 or manifest['base'] != base or manifest['files'].keys() != expected.keys():
            raise ValueError('增量文件清单与完整程序包不一致')
        if not {update_delta.BUILD, update_delta.MAIN_EXE} <= files.keys() <= expected.keys():
            raise ValueError('增量包包含无效的程序文件')
        if not (PORTABLE_ONLY & expected.keys()) <= files.keys():
            raise ValueError('增量包缺少安装版无法复用的便携文件')
        for name, item in expected.items():
            size, sha = manifest['files'][name]
            if (size != item.file_size or sha != file_hash(target, item)
                    or (name in files and sha != file_hash(delta, files[name]))):
                raise ValueError(f'增量文件与完整程序包不一致：{name}')
    return path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('previous_zip', type=Path)
    parser.add_argument('target_zip', type=Path)
    parser.add_argument('app_update_json', type=Path)
    arguments = parser.parse_args()
    print(build_delta(arguments.previous_zip, arguments.target_zip, arguments.app_update_json)
          or '差分包未小于完整包，本次只提供完整包')
