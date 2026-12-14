"""按已审查的套件运行检查；默认只运行无需第三方依赖的仓库检查。"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys

if __package__:
    from .checks.selection import changed_paths, select_checks
else:
    from checks.selection import changed_paths, select_checks

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / 'dev/checks/suites.json'
BOOTSTRAP = ROOT / 'dev/checks/bootstrap.py'


def load_suites():
    suites = json.loads(CATALOG.read_text(encoding='utf-8'))
    seen = {}
    for name, suite in suites.items():
        if suite['mode'] not in ('repository', 'offline', 'native', 'live'):
            raise ValueError(f'Unknown check mode: {name}')
        if len(suite['scripts']) != len(set(suite['scripts'])):
            raise ValueError(f'Duplicate check in suite: {name}')
        for script in suite['scripts']:
            if (Path(script).name != script or
                    (script in seen and seen[script] != suite['mode']) or
                    not (ROOT / 'dev' / (script + '.py')).is_file()):
                raise ValueError(f'Invalid or duplicate check: {script}')
            seen[script] = suite['mode']
    return suites


def run_script(script, mode, arguments, directory, timeout):
    env = dict(os.environ, DDM_NO_SAVE='1', PYTHONUTF8='1', PYTHONIOENCODING='utf-8',
               DDM_CHECK_MODE=mode)
    env['QT_QPA_PLATFORM'] = 'windows' if mode in ('native', 'live') else 'offscreen'
    env['DDM_CHECK_LOG_DIR'] = str(directory.resolve())
    logfile = directory / (script + '.log')
    command = [sys.executable, '-u', str(BOOTSTRAP), str(ROOT / 'dev' / (script + '.py')), *arguments]
    with logfile.open('w', encoding='utf-8') as output:
        try:
            result = subprocess.run(command, cwd=ROOT, env=env, stdout=output,
                                    stderr=subprocess.STDOUT, timeout=timeout)
            code = result.returncode
        except subprocess.TimeoutExpired:
            code = 'timeout'
    return {'script': script, 'exit_code': code, 'log': str(logfile)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', action='append', help='可重复指定，同模式去重执行')
    parser.add_argument('--changed', metavar='BASE', help='按与基线的差异追加离屏专项')
    parser.add_argument('--plan', action='store_true', help='只列出选中的脚本和原生验收要求')
    parser.add_argument('--script', help='套件中某个脚本的文件名，不含 .py')
    parser.add_argument('--list', action='store_true', help='只显示分类，不运行检查')
    parser.add_argument('--timeout', type=float, default=300, help='每个脚本的超时秒数')
    parser.add_argument('arguments', nargs=argparse.REMAINDER, help='-- 后的参数传给单项脚本')
    args = parser.parse_args(argv)
    suites = load_suites()
    if args.list:
        for name, suite in suites.items():
            print(f"{name}: {suite['description']}")
            for script in suite['scripts']:
                print(f'  {script}')
        print('其他专项脚本见 dev/checks/README.md，未纳入批量套件。')
        return 0
    if args.timeout <= 0:
        parser.error('--timeout 必须大于 0')
    arguments = args.arguments[1:] if args.arguments[:1] == ['--'] else args.arguments
    if arguments and not args.script:
        parser.error('脚本参数只能与 --script 一起使用')
    native = False
    if args.script:
        if args.suite or args.changed:
            parser.error('--script 必须单独使用')
        selected = next((suite for suite in suites.values() if args.script in suite['scripts']), None)
        if selected is None:
            parser.error('脚本未纳入套件，请先检查分类说明')
        mode = selected['mode']
        scripts = [args.script]
    else:
        names = args.suite or ([] if args.changed else ['repository'])
        if any(name not in suites for name in names):
            parser.error('未知套件；使用 --list 查看可用分类')
        modes = {suites[name]['mode'] for name in names}
        if args.changed:
            modes.add('offline')
        if len(modes) != 1:
            parser.error('不同隔离模式必须分开执行')
        mode = modes.pop()
        scripts = [script for name in names for script in suites[name]['scripts']]
        if args.changed:
            try:
                extra, native = select_checks(suites, changed_paths(ROOT, args.changed))
            except subprocess.CalledProcessError:
                parser.error('无法计算基线差异，请刷新基线或显式运行 regression')
            scripts.extend(extra)
        scripts = list(dict.fromkeys(scripts))
    if mode in ('native', 'live') and sys.platform != 'win32':
        parser.error('该套件需要 Windows 原生窗口')
    if mode == 'live' and not args.script:
        parser.error('真实直播请使用 --script 并明确传入房间参数，见分类说明')
    if mode == 'live' and not arguments:
        parser.error('真实直播检查必须显式提供房间参数')
    if args.plan:
        print(json.dumps({'scripts': scripts, 'native': native or mode == 'native'}))
        return 0
    if native:
        print('还需按贡献指南核对 Windows 原生专项，本命令仅执行离屏检查。')
    if not scripts:
        print('没有需要追加的离屏专项。')
        return 0
    directory = ROOT / 'work/checks' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    directory.mkdir(parents=True)
    results = []
    for script in scripts:
        result = run_script(script, mode, arguments, directory, args.timeout)
        results.append(result)
        if result['exit_code'] != 0:
            print(f"FAIL {script}: {result['exit_code']}，单项复查 --script {script}", flush=True)
        (directory / 'summary.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
    failed = sum(result['exit_code'] != 0 for result in results)
    print(f'通过 {len(results) - failed}/{len(results)}；日志：{directory}', flush=True)
    return int(failed > 0)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    raise SystemExit(main())
