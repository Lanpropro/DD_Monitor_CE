"""Check the public release notes against the versioned feature marker inventory."""
import argparse
import ast
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ddm import version
from ddm.settings_pages import SETTINGS_PAGES
from ddm.update_version import app_tag

KINDS = {'new': '新增', 'improved': '优化', 'changed': '变更'}


def load_catalog(path, errors):
    # The release inventory contains only literals. Catch keys lost by dict construction.
    try:
        tree = ast.parse(path.read_text(encoding='utf-8-sig'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict) and len(ast.literal_eval(node)) != len(node.keys):
                errors.append(f'功能清单第 {node.lineno} 行有重复定义')
        data = {}
        for node in tree.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                continue  # module docstring
            if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)):
                errors.append(f'功能清单第 {node.lineno} 行应为纯数据定义')
                continue
            name = node.targets[0].id
            if name in data:
                errors.append(f'功能清单重复定义 {name}')
            data[name] = ast.literal_eval(node.value)
        return data
    except (OSError, SyntaxError, ValueError, TypeError) as exc:
        errors.append(f'缺少或无法读取功能标记清单 {path.name}，{exc}')
        return {}


def sections(notes, errors):
    blocks = []
    group = None
    groups = set()
    for line in notes.splitlines():
        match = re.fullmatch(r'(##|###)\s+(.+?)\s*', line)
        if not match:
            continue
        level, title = match.groups()
        if level == '##':
            if group and (not blocks or blocks[-1][0] != group):
                errors.append(f'没有功能块的分类 {group}')
            if title in groups:
                errors.append(f'重复分类 {title}')
            groups.add(title)
            group = title
        elif not group:
            errors.append(f'功能块缺少分类 {title}')
        elif (group, title) in blocks:
            errors.append(f'重复功能块 {group} / {title}')
        else:
            blocks.append((group, title))
    if not blocks:
        errors.append('未找到二级分类和三级功能块')
    elif group != blocks[-1][0]:
        errors.append(f'没有功能块的分类 {group}')
    return blocks


def review(root, tag, revision, *, build=False):
    errors = []
    public_version, hotfix = app_tag(tag)
    notes_path = root / 'docs/releases' / f'RELEASE-{tag}.md'
    path = root / 'ddm/feature_mark_catalog.py'
    if build:
        # Both archives use HEAD. Do not approve untracked or edited inputs.
        inputs = [str(notes_path.relative_to(root)), str(path.relative_to(root)),
                  'ddm/version.py', 'ddm/settings_pages.py', 'dev/check_feature_marks.py']
        if (subprocess.run(['git', 'ls-files', '--error-unmatch', '--', *inputs],
                           cwd=root, stdout=subprocess.DEVNULL).returncode or
                subprocess.run(['git', 'diff', '--quiet', 'HEAD', '--', *inputs], cwd=root).returncode):
            errors.append('发布说明、功能清单及检查文件必须与 HEAD 一致')
    if ((public_version, revision) != (version.VERSION, version.UPDATE_REVISION)
            or hotfix and hotfix != revision):
        errors.append('打包目标与源码版本或修订号不一致')
    try:
        notes = notes_path.read_text(encoding='utf-8-sig')
    except OSError:
        errors.append(f'缺少发布说明 {notes_path.name}')
        notes = ''
    if notes.partition('\n')[0] != f'# {version.DISPLAY_NAME} {tag} 更新说明':
        errors.append('发布说明标题与打包目标不一致')
    blocks = sections(notes, errors)
    catalog = load_catalog(path, errors)
    if (catalog.get('VERSION') != public_version or type(catalog.get('REVISION')) is not int
            or catalog.get('REVISION') != revision):
        errors.append('清单版本或修订号与打包目标不一致')
    catalog.setdefault('LABELS', {})
    for name in ('PAGES', 'ENTRIES', 'REVIEW', 'LABELS'):
        if not isinstance(catalog.get(name), dict):
            errors.append(f'清单缺少有效的 {name}')
            catalog[name] = {}

    pages = dict(SETTINGS_PAGES)
    markers = {}
    labels = catalog['LABELS']
    for page in catalog['PAGES']:
        if page not in pages:
            errors.append(f'未知设置页 {page}')
    for page, values in [*catalog['PAGES'].items(), (None, catalog['ENTRIES'])]:
        if not isinstance(values, dict):
            errors.append(f'设置页 {page} 的标记格式无效')
            continue
        for key, kind in values.items():
            if key in markers:
                errors.append(f'重复标记 {key}')
            if not isinstance(key, str) or not key.strip() or not isinstance(kind, str) or kind not in KINDS:
                errors.append(f'无效入口或标记类别 {key} / {kind}')
                continue
            prefix = f'设置 → {pages[page]} → ' if page in pages else ''
            markers[key] = (prefix + str(labels.get(key, key)), KINDS[kind])

    review_map = catalog['REVIEW']
    rows = [f'# {tag} 修订 {revision} 功能标记核对单', '',
            '| 分类 | 功能块 | 入口 | 标记 |', '| --- | --- | --- | --- |']
    used = set()
    for block in blocks:
        group, title = block
        keys = review_map.get(block)
        if (not isinstance(keys, tuple) or not all(isinstance(k, str) for k in keys)
                or len(set(keys)) != len(keys) or (group == '修复内容' and keys)):
            errors.append(f'{group} / {title} 未核对或选择无效，普通修复只写说明')
            rows.append(f'| {group} | {title} | 未核对 | — |')
            continue
        if not keys:
            rows.append(f'| {group} | {title} | 仅说明 | — |')
        for key in keys:
            if key not in markers:
                errors.append(f'{group} / {title} 引用了未知入口 {key}')
            label, kind = markers.get(key, ('未核对', '—'))
            rows.append(f'| {group} | {title} | {label} (`{key}`) | {kind} |')
            used.add(key)
    errors.extend(f'说明中不存在的功能块 {b}' for b in review_map if b not in blocks)
    errors.extend(f'未归入说明的标记 {k}' for k in markers if k not in used)
    rows += ['', '## 待处理' if errors else '结构核对通过，请人工确认标记位置与类型。']
    rows.extend(f'- {error}' for error in errors)
    report = root / 'work' / f'feature-marks-{tag}-r{revision}.md'
    report.parent.mkdir(exist_ok=True)
    report.write_text('\n'.join(rows) + '\n', encoding='utf-8')
    return report, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tag', default=version.VERSION_TAG)
    parser.add_argument('--revision', type=int, default=version.UPDATE_REVISION)
    parser.add_argument('--build', action='store_true', help='Also check the inputs against HEAD')
    args = parser.parse_args()
    report, errors = review(ROOT, args.tag, args.revision, build=args.build)
    print('功能标记核对单', report)
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == '__main__':
    raise SystemExit(main())
