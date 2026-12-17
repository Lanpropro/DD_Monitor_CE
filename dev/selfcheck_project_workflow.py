"""Repository workflow checks; no Qt, credentials, installed plugins or network."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import unquote


ROOT = Path(__file__).resolve().parents[1]


class ProjectWorkflowTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'Windows batch exit codes')
    def test_pip_check_propagates_native_crash_before_next_stage(self):
        runner = (ROOT / 'run.cmd').read_text(encoding='utf-8')
        block = runner.split('\n:pictureInPictureCheck\n', 1)[1].split('\n:', 1)[0]
        commands = [line for line in block.splitlines() if line.startswith('"%CHECK_PY%"')]
        self.assertEqual(len(commands), 3)
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'check.cmd'
            for stage in (0, 1):
                stub = block
                for index, command in enumerate(commands):
                    code = -1073741819 if index == stage else 0
                    stub = stub.replace(command, f'cmd.exe /d /c exit {code}')
                script.write_text('@echo off\n' + stub, encoding='ascii')
                result = subprocess.run(['cmd.exe', '/d', '/c', 'check.cmd'], cwd=tmp)
                self.assertEqual(result.returncode, 0xC0000005, stage)

    def test_issue_forms_classify_feedback_without_claiming_a_fix(self):
        folder = ROOT / '.github/ISSUE_TEMPLATE'
        for filename, category in (('1-bug.yml', 'bug'), ('2-feature.yml', 'enhancement'), ('3-question.yml', 'question')):
            source = (folder / filename).read_text(encoding='utf-8')
            with self.subTest(filename=filename):
                self.assertRegex(source, r'(?m)^name: .{4,}$')
                self.assertRegex(source, r'(?m)^description: .+$')
                self.assertIn(f'labels: ["{category}", "待确认"]', source)
                self.assertNotIn('assignees:', source)
                ids = re.findall(r'^    id: ([a-z0-9_-]+)$', source, re.MULTILINE)
                self.assertEqual(len(ids), len(set(ids)))
                self.assertEqual(len(ids), len(re.findall(r'^  - type: (?:input|textarea|dropdown)$', source, re.MULTILINE)))
        bug = (folder / '1-bug.yml').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r'^    id: ([a-z0-9_-]+)$', bug, re.MULTILINE), ['actual', 'reproducibility', 'attachments'])
        actual = bug.split('    id: actual\n', 1)[1].split('  - type:', 1)[0]
        self.assertIn('required: true', actual)
        attachments = bug.split('    id: attachments\n', 1)[1]
        self.assertIn('required: false', attachments)
        self.assertIn('无需重复填写', bug)
        self.assertIn('没有诊断包时', bug)
        self.assertIn('暂时无法复现', bug)
        self.assertIn('一般反馈无需启动专项', bug)
        selection = bug.split('    id: reproducibility\n', 1)[1].split('  - type:', 1)[0]
        self.assertIn('required: true', selection)
        self.assertEqual(re.findall(r'^        - (.+)$', selection, re.MULTILINE), ['稳定复现', '偶发', '尚不确定'])
        self.assertIn('blank_issues_enabled: true', (folder / 'config.yml').read_text(encoding='utf-8'))

    def test_announcement_expiry_checks_id_and_blob_before_withdrawal(self):
        import base64
        source = (ROOT / '.github/workflows/announcement-expiry.yml').read_text(encoding='utf-8')
        self.assertIn("cron: '17 * * * *'", source)
        self.assertIn("github.ref == 'refs/heads/main'", source)
        self.assertNotIn('checkout@', source)
        code = compile(textwrap.dedent(source.split('        run: |\n', 1)[1]), 'announcement-expiry', 'exec')
        endpoint = 'repos/Lanpropro/DD_Monitor_CE/contents/docs/releases/announcement.json'

        def blob(item, sha='old'):
            return json.dumps(dict(sha=sha, content=base64.b64encode(json.dumps(item).encode()).decode()))

        expired = dict(id='demo', expires_at='2000-01-01T00:00:00Z')
        for item in (None, dict(id='legacy'), dict(expired, expires_at='2999-01-01T00:00:00Z')):
            with patch('subprocess.check_output', return_value=blob(item)) as api:
                exec(code, {})
                api.assert_called_once_with(['gh', 'api', endpoint + '?ref=main'])
        with patch('subprocess.check_output', return_value=blob(dict(expired, expires_at='bad'))) as api:
            with self.assertRaises(ValueError):
                exec(code, {})
            self.assertEqual(api.call_count, 1)
        for replacement in (blob(None), blob(dict(expired, id='other')), blob(expired, 'edited')):
            with patch('subprocess.check_output', side_effect=[blob(expired), replacement]) as api:
                exec(code, {})
                self.assertEqual(api.call_count, 2)
        with patch('subprocess.check_output', side_effect=[blob(expired), blob(expired), b'{}']) as api:
            exec(code, {})
            self.assertEqual(api.call_args.args[0], ['gh', 'api', '--method', 'PUT', endpoint, '--input', '-'])
            payload = json.loads(api.call_args.kwargs['input'])
            self.assertEqual((payload['branch'], payload['sha']), ('main', 'old'))
            self.assertEqual(base64.b64decode(payload['content']), b'null\n')

    def test_issue_reproducibility_sync_changes_only_the_selected_label(self):
        source = (ROOT / '.github/workflows/issue-reproducibility.yml').read_text(encoding='utf-8')
        self.assertIn('types: [opened, edited]', source)
        self.assertIn('issues: write', source)
        self.assertNotIn('contents: write', source)
        self.assertNotIn('checkout@', source)
        code = compile(textwrap.dedent(source.split('        run: |\n', 1)[1]), 'issue-label-workflow', 'exec')
        cases = [
            ('### 复现情况\n\n稳定复现\n', [], '复现：稳定', []),
            ('### 复现情况\r\n\r\n偶发\r\n', [], '复现：偶发', []),
            ('### 复现情况\n\n尚不确定\n', [], '复现：不确定', []),
            ('### 复现情况\n\n稳定复现\n', ['复现：稳定', '复现：偶发'], None, ['复现：偶发']),
            ('### 复现情况\n\n偶发\n', ['复现：稳定'], '复现：偶发', ['复现：稳定']),
            ('旧反馈：偶发，目前无法复现', ['复现：稳定'], None, []),
            ('### 复现情况\n\n_No response_\n', ['复现：偶发'], None, []),
            ('### 复现情况\n\n处理中\n', [], None, []),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            event = Path(tmp) / 'event.json'
            event.write_text(json.dumps({'issue': {'number': 7, 'body': 'stale event body'}}), encoding='utf-8')
            for body, labels, added, removed in cases:
                with self.subTest(body=body, labels=labels):
                    calls = []
                    issue = {'body': body, 'labels': [{'name': x} for x in ['bug', '待验收'] + labels]}

                    def response(request, timeout):
                        calls.append(request)
                        result = MagicMock()
                        result.__enter__.return_value.read.return_value = json.dumps(issue).encode() if request.method == 'GET' else b''
                        return result

                    with patch.dict(os.environ, {'GITHUB_EVENT_PATH': str(event), 'GITHUB_API_URL': 'https://api.github.invalid',
                                                 'GITHUB_REPOSITORY': 'fixture/repo', 'GH_TOKEN': 'fixture-token'}), \
                            patch('urllib.request.urlopen', side_effect=response):
                        exec(code, {})
                    self.assertEqual(calls[0].method, 'GET')
                    posts = [json.loads(r.data) for r in calls if r.method == 'POST']
                    self.assertEqual(posts, [{'labels': [added]}] if added else [])
                    deletes = [unquote(r.full_url.rsplit('/', 1)[1]) for r in calls if r.method == 'DELETE']
                    self.assertEqual(deletes, removed)
                    self.assertFalse(any(r.method == 'PUT' for r in calls))

    def test_contribution_rules_use_develop_and_function_branches(self):
        source = (ROOT / 'CONTRIBUTING.md').read_text(encoding='utf-8')
        for text in ('`main`', '`develop`', 'function/', 'Draft PR'):
            self.assertIn(text, source)
        self.assertNotIn('当前主要开发分支是 `main`', source)
        readme = (ROOT / 'docs/README.md').read_text(encoding='utf-8')
        self.assertIn('../CONTRIBUTING.md', readme)

    def test_existing_agent_rules_keep_basic_repository_conventions(self):
        source = (ROOT / 'AGENTS.md').read_text(encoding='utf-8')
        for text in ('`main`', 'function/', 'Draft PR'):
            self.assertIn(text, source)

    def test_contribution_guide_preserves_shared_history_and_snapshot_scope(self):
        source = (ROOT / 'CONTRIBUTING.md').read_text(encoding='utf-8')
        for text in ('Squash and merge', '--force-with-lease', 'git revert',
                     'release/', 'archive/',
                     'git pull --ff-only origin develop'):
            self.assertIn(text, source)

    def test_daily_entry_and_release_use_the_same_development_source(self):
        source = (ROOT / 'CONTRIBUTING.md').read_text(encoding='utf-8')
        for text in ('根目录 `run.cmd`', '集成回根目录', '完整开发源码', 'PySide6 6.11.2'):
            self.assertIn(text, source)
        self.assertFalse((ROOT / 'dev/restart-client.ps1').exists())

    def test_development_integration_precedes_user_acceptance_and_packaging(self):
        agents = (ROOT / 'AGENTS.md').read_text(encoding='utf-8')
        contributing = (ROOT / 'CONTRIBUTING.md').read_text(encoding='utf-8')
        release = (ROOT / 'docs/releases/README.md').read_text(encoding='utf-8')
        template = (ROOT / '.github/PULL_REQUEST_TEMPLATE.md').read_text(encoding='utf-8')

        for source in (agents, contributing):
            with self.subTest(guide=source.splitlines()[0]):
                self.assertIn('先集成到日常开发版', source)
                self.assertIn('待集成', source)
                self.assertIn('根目录 `run.cmd`', source)
        self.assertNotIn('人工验收通过后，将对应改动纳入日常开发版', contributing)
        self.assertIn('开发版提交 SHA', template)
        self.assertIn('冻结候选源码前', release)
        self.assertIn('本轮遗漏核对', release)
        self.assertIn('集成提交 SHA', release)
        self.assertIn('按实际文件差异核对', release)
        self.assertIn('git log --right-only --cherry-pick --no-merges --oneline <上游>...<日常>', release)
        self.assertIn('git diff --name-status <上游> <日常>', release)
        self.assertIn('业务代码与回归测试', release)
        self.assertIn('docs/releases/README.md#本轮遗漏核对', template)
        for guide in (agents, contributing, template):
            self.assertIn('仅进日常版或 PR 未合并时标为「待集成」', guide)
            self.assertIn('远端合入 SHA', guide)
        self.assertIn('git worktree list', release)
        self.assertIn('import_follows=True', release)
        runner = (ROOT / 'run.cmd').read_text(encoding='utf-8')
        follow = runner.split('\n:followImportCheck\n', 1)[1].split('\n:', 1)[0]
        self.assertLess(follow.index('QT_QPA_PLATFORM=windows'),
                        follow.index('selfcheck_platform_reauthentication.py'))

    def test_results_keep_only_final_deliverables(self):
        source = (ROOT / 'docs/development/workspace-maintenance.md').read_text(encoding='utf-8')
        for text in ('同一版本号只保留最终修订', '一个可直接运行的解压入口',
                     '每个插件 ID 最新正式版本的 ZIP', '宣传片最终成片',
                     '除此之外', 'ZIP 外的运行配置和日志',
                     '正式 ZIP 直接平铺在 `results/archive/` 顶层',
                     '解压副本归入 `work/release-archives/`'):
            self.assertIn(text, source)

    def test_release_build_rejects_results_as_staging_output(self):
        build = ROOT / 'dev/build_release.ps1'
        self.assertIn('Join-Path $repo "work\\release-builds"', build.read_text(encoding='utf-8-sig'))
        package_check = (ROOT / 'dev/check_release_package.py').read_text(encoding='utf-8')
        self.assertIn('default=repo / "work" / "release-builds"', package_check)

        shell = shutil.which('powershell.exe') or shutil.which('pwsh')
        if os.name != 'nt' or not shell:
            self.skipTest('PowerShell on Windows is needed for the staging guard')
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            script = root / 'dev' / build.name
            script.parent.mkdir()
            shutil.copyfile(build, script)
            for output in (root / 'results', root / 'RESULTS' / 'candidate'):
                with self.subTest(output=output):
                    result = subprocess.run(
                        [shell, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(script),
                         '-OutDir', str(output), '-SourceOnly'],
                        cwd=root, capture_output=True, timeout=40,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b'work\\release-builds', result.stdout + result.stderr)
            self.assertFalse((root / 'results').exists())

    def test_release_completion_documents_version_and_artifact_checks(self):
        release = (ROOT / 'docs/releases/README.md').read_text(encoding='utf-8')
        maintenance = (ROOT / 'docs/development/workspace-maintenance.md').read_text(encoding='utf-8')
        for field in ('`VERSION`', '`UPDATE_REVISION`', '`origin/develop`', '`origin/main`',
                      '`ddm-build.json`', '`run.cmd`', '尚未同步'):
            self.assertIn(field, release)
        for location in ('`work/release-builds/`', '`results/release-v<版本>/attachments/`',
                         '`results/plugins/`', '原路径、现路径及校验结果'):
            self.assertIn(location, maintenance)

    def test_release_requires_human_review_of_changes_and_notes(self):
        release = (ROOT / 'docs/releases/README.md').read_text(encoding='utf-8')
        contributing = (ROOT / 'CONTRIBUTING.md').read_text(encoding='utf-8')
        for text in ('上一正式构建至本次候选提交', 'docs/local/release-drafts/v<版本>.md',
                     'git diff <上一正式构建SHA> <本次候选SHA>', 'source_commit',
                     '本版实际包含的全部新增、修改、修复和优化', '已合入 PR 和验收记录',
                     '维护者人工验收改动', '确认发布说明', '发布成功', '删除本机临时审核单'):
            self.assertIn(text, release)
        self.assertIn('人工验收前不得发布', release)
        self.assertIn('才可创建版本标签和 GitHub Release', contributing)

    def test_diagnostics_release_archives_the_previous_release_before_deleting_it(self):
        release = (ROOT / 'docs/releases/README.md').read_text(encoding='utf-8')
        diagnostics = release.split('### 独立诊断工具发布\n', 1)[1]
        archive = diagnostics.index('results/archive/diagnostics-v<旧版本>/')
        verify = diagnostics.index('从公开下载地址核对新版附件')
        delete = diagnostics.index('删除上一版 GitHub Release')
        self.assertLess(archive, verify)
        self.assertLess(verify, delete)
        self.assertIn('保留旧版 Git 标签', diagnostics)

    def test_cleanup_rules_require_usage_and_replacement_review(self):
        source = (ROOT / 'docs/standards/documentation.md').read_text(encoding='utf-8')
        for text in ('dev/checks/suites.json', 'dev/checks/README.md',
                     '无断言或未进入套件只表示需要复核', '替代检查须覆盖原脚本的具体行为和验证层次',
                     '按一批候选单独提交删除及引用修正'):
            self.assertIn(text, source)

    def test_validation_guide_uses_existing_check_entry(self):
        guide = (ROOT / 'docs/development/testing.md').read_text(encoding='utf-8')
        readme = (ROOT / 'dev/README.md').read_text(encoding='utf-8')
        self.assertIn('dev\\run-checks.cmd --suite repository', guide)
        self.assertIn('dev\\run-checks.cmd --script selfcheck_documents', readme)
        self.assertTrue((ROOT / 'dev/selfcheck_documents.py').is_file())

    def test_pr_template_documents_target_validation_and_dependencies(self):
        source = (ROOT / '.github/PULL_REQUEST_TEMPLATE.md').read_text(encoding='utf-8')
        self.assertIn('目标分支为 `develop`', source)
        self.assertIn('由 `develop` 创建面向 `main` 的发布 PR', source)
        self.assertNotIn('目标分支为 `main`', source)
        self.assertGreaterEqual(source.count('- [ ]'), 4)
        self.assertIn('PR', source)

    def test_release_keeps_regression_and_native_while_pr_uses_changed_scope(self):
        source = (ROOT / '.github/workflows/repository-checks.yml').read_text(encoding='utf-8')
        for token in ("'workflow_dispatch'", "'main'", "'refs/heads/main'", "$tier = 'release'",
                      "needs.repository.outputs.tier != 'none'", "needs.repository.outputs.tier != 'pr'",
                      '--suite smoke --changed $env:BASE_SHA', '--suite regression --timeout 300',
                      'libmpv-SOURCE.json', '$source.sha256', '$source.dll_sha256',
                      'selfcheck_pip_picker', 'selfcheck_danmaku_render_thread',
                      'selfcheck_wall_border.py', 'QT_SCALE_FACTOR', 'QSG_RENDER_LOOP: basic'):
            self.assertIn(token, source)
        self.assertEqual(source.count('fetch-depth: 2'), 2)

    def test_ci_is_read_only_and_pins_actions_to_commits(self):
        source = (ROOT / '.github/workflows/repository-checks.yml').read_text(encoding='utf-8')
        self.assertIn('pull_request:', source)
        self.assertIn('contents: read', source)
        self.assertIn('persist-credentials: false', source)
        self.assertNotIn('function/**', source)
        self.assertIn('pull_request:\n    branches: [main, develop]', source)
        self.assertIn('push:\n    branches: [main, develop]', source)
        self.assertIn('github.event.pull_request.number || github.run_id', source)
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'pull_request' }}", source)
        self.assertIn('git diff --check $env:BASE_SHA HEAD', source)
        self.assertNotIn('if: always()', source)
        self.assertIn('Where-Object exit_code -ne 0', source)
        self.assertNotIn('pull_request_target:', source)
        self.assertNotIn('secrets.', source)
        for action in re.findall(r'uses:\s*(\S+)', source):
            self.assertRegex(action, r'^[\w/-]+@[0-9a-f]{40}$')
        self.assertIn('python dev/run_checks.py --suite repository', source)
        self.assertIn('python -m compileall -q ddm blivedm main.py', source)


if __name__ == '__main__':
    unittest.main()
