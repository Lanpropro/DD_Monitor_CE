"""Build a Windows x64 standalone MCP zip using an isolated build venv."""
import argparse
import hashlib
from importlib import metadata
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

from portable import VERSION

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NAME = 'DDMonitorMCP'


def build(out):
    if sys.platform != 'win32' or sys.maxsize <= 2**32:
        raise SystemExit('Windows x64 required')
    out.mkdir(parents=True, exist_ok=True)
    target = out / f'DDMonitorCE-MCP-v{VERSION}-win64'
    target.mkdir()
    temp = out / 'build'
    temp.mkdir(exist_ok=True)
    subprocess.run([sys.executable, '-m', 'PyInstaller', '--onefile', '--console', '--noupx',
                    '--icon', str(ROOT / 'assets/app-icons/badge.ico'),
                    '--name', NAME, '--specpath', str(temp), '--workpath', str(temp),
                    '--distpath', str(target), '--copy-metadata', 'mcp', str(HERE / 'portable.py')], check=True)
    shutil.copyfile(HERE / 'PORTABLE.md', target / 'README.md')
    shutil.copyfile(ROOT / 'LICENSE', target / 'LICENSE')
    for filename, arg in [('检查连接', '--check'), ('生成配置', '--config')]:
        lines = ['@echo off', 'cd /d "%~dp0"']
        if arg == '--config':
            lines += ['for %%m in (read diagnose interactive) do "%~dp0DDMonitorMCP.exe" --config --mode %%m']
        else:
            lines += ['"%~dp0DDMonitorMCP.exe" --check']
        (target / (filename + '.cmd')).write_bytes(('\r\n'.join(lines + ['pause', ''])).encode('ascii'))
    licenses = target / 'licenses'
    licenses.mkdir()
    versions = {}
    for dist in metadata.distributions():
        name = dist.metadata['Name']
        if name.lower() in ('pip', 'setuptools', 'wheel'):
            continue
        versions[name] = dist.version
        for file in dist.files or ():
            if '.dist-info/' in str(file) and file.name.lower().startswith(('license', 'copying', 'notice')):
                dest = licenses / name / file.name
                dest.parent.mkdir(exist_ok=True)
                shutil.copyfile(dist.locate_file(file), dest)
    shutil.copyfile(Path(sys.base_prefix) / 'LICENSE.txt', licenses / 'Python.txt')
    build_info = dict(version=VERSION, python=sys.version.split()[0], environment=versions,
                      source_commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip())
    (target / 'build.json').write_text(json.dumps(build_info, indent=2), encoding='utf-8')
    sums = ''.join(f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(target).as_posix()}\n'
                   for p in sorted(target.rglob('*')) if p.is_file())
    (target / 'SHA256SUMS.txt').write_text(sums, encoding='utf-8')
    archive = out / (target.name + '.zip')
    with zipfile.ZipFile(archive, 'x', zipfile.ZIP_DEFLATED) as z:
        for path in sorted(target.rglob('*')):
            if path.is_file():
                z.write(path, path.relative_to(out))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (out / (archive.name + '.sha256')).write_text(f'{digest}  {archive.name}\n', encoding='ascii')
    print(archive, digest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    build(parser.parse_args().out.resolve())
