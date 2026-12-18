"""Check the auxiliary inventory against Git without reading user data."""
import ast
from pathlib import Path
import re
import subprocess
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]


class RepositoryMapTests(unittest.TestCase):
    def test_final_artifacts_and_handoffs_are_not_tracked(self):
        tracked = subprocess.check_output(
            ["git", "ls-files", "-z"], cwd=ROOT).decode("utf-8").split("\0")
        self.assertEqual([path for path in tracked if path.startswith("results/")],
                         ["results/.gitignore"])
        self.assertFalse([path for path in tracked if path.startswith("docs/HANDOFF-")])

    def test_flutter_sources_live_in_the_standalone_repository(self):
        tracked = subprocess.check_output(
            ["git", "ls-files", "-z", "--", "mobile", ":(glob)**/*.dart"], cwd=ROOT)
        self.assertEqual(tracked, b"")

    def test_all_tracked_auxiliary_files_are_documented(self):
        tracked = subprocess.check_output(
            ["git", "ls-files", "-z"], cwd=ROOT).decode("utf-8").split("\0")
        runtime_roots = ("ddm/", "blivedm/", "assets/", "plugins_user/")
        runtime_files = {"main.py", "requirements.txt", "run.cmd",
                         "run-console.cmd", "favicon.ico"}
        expected = {p for p in tracked if p and
                    not p.startswith(runtime_roots) and p not in runtime_files}
        content = (ROOT / "docs/repository-map.md").read_text(encoding="utf-8")
        inventory = content.split("## 已跟踪的其他文件：逐项标注", 1)[1]
        inventory = inventory.split("## 仅本机存在的其他资料", 1)[0]
        listed = re.findall(r"^- `([^`]+)`$", inventory, re.MULTILINE)
        self.assertEqual(set(listed), expected)
        self.assertEqual(len(listed), len(set(listed)), "Duplicate inventory path")

    def test_document_index_links_resolve(self):
        for name in ("docs/README.md", "docs/releases/UNRELEASED.md", "docs/bug-cases.md", "docs/archive/repository-cleanup-review.md", "README.md",
                     "docs/plugins.md", "dev/README.md", "dev/checks/README.md",
                     "docs/development/testing.md", "CONTRIBUTING.md",
                     "docs/development/workspace-maintenance.md",
                     "docs/references/README.md",
                     "docs/references/bililive-danmaku.md",
                     "docs/references/bililive-recorder.md",
                     "docs/references/biliup-recording.md",
                     "docs/archive/appearance-implementation-202610.md",
                     "docs/archive/skins-implementation-202610.md",
                     "docs/archive/resize-performance-202611.md",
                     "docs/archive/liveaquarium-learning.md",
                     "docs/archive/bili-shadowreplay-learning.md",
                     "docs/archive/pr11-pr12-integration-testing.md",
                     "docs/archive/repository-integration-20261019.md",
                     "docs/archive/README.md", "dev/benchmarks/README.md",
                     "dev/tools/README.md", "docs/archive/pr6-pr7-layout-testing.md",
                     "docs/archive/BUG-STATUS-2026-10-02.md"):
            path = ROOT / name
            content = path.read_text(encoding="utf-8")
            for target in re.findall(r"\]\(([^)]+)\)", content):
                if "://" in target or target.startswith("#"):
                    continue
                with self.subTest(document=name, target=target):
                    destination = path.parent / target.split("#", 1)[0]
                    if not destination.exists():
                        # Local notes are intentionally absent from clean clones.
                        ignored = subprocess.run(
                            ["git", "check-ignore", "--", str(destination)], cwd=ROOT,
                            capture_output=True)
                        self.assertEqual(ignored.returncode, 0, target)

    def test_bug_case_catalog_keeps_unique_ids_and_explicit_states(self):
        content = (ROOT / 'docs/bug-cases.md').read_text(encoding='utf-8')
        cases = re.findall(r'^(?:### (BUG-\d{3})[：:]|\| (BUG-\d{3}) \|)', content, re.MULTILINE)
        ids = [first or second for first, second in cases]
        self.assertTrue(ids)
        self.assertEqual(ids, [f'BUG-{number:03d}' for number in range(1, len(ids) + 1)])
        for section in re.split(r'^### BUG-\d{3}[：:]', content, flags=re.MULTILINE)[1:]:
            self.assertRegex(section.split('\n### ', 1)[0], r'\*\*状态(?:\*\*)?[：:]\s*\S')
        for path in re.findall(r'\]\((archive/[^)#]+\.md)(?:#[^)]*)?\)', content):
            self.assertTrue((ROOT / 'docs' / path).is_file(), path)
        states = {'已验收', '已修复待验收', '部分修复待验收', '已实现待合并', '历史修复待复核',
                  '待定位', '待复现', '测试或环境记录'}
        for line in content.splitlines():
            if re.match(r'^\| BUG-\d{3} \|', line):
                self.assertIn(line.split('|')[3].strip(), states)
        for private in ('C:\\Users\\Lan', 'F:\\CodexAppManager', 'SESSDATA=', 'bili_jct='):
            self.assertNotIn(private, content)
        self.assertIn('(bug-cases.md)', (ROOT / 'docs/README.md').read_text(encoding='utf-8'))

    def test_guide_links_to_historical_failures(self):
        self.assertTrue((ROOT / 'docs/archive/testing-isolation-202611.md').is_file())
        guide = (ROOT / 'docs/development/testing.md').read_text(encoding='utf-8')
        self.assertIn('(../archive/testing-isolation-202611.md#ci-总超时的旧失败)', guide)
        self.assertIn('(../archive/testing-isolation-202611.md#关注栏展示专项的原生退出)', guide)
        self.assertIn('(../archive/testing-isolation-202611.md#画中画选择器的原生退出)', guide)

    def test_current_notes_source_and_portable_layouts(self):
        # Exercise the real UI method with label doubles; no QApplication,
        # plugin loading, network or real config is needed for file resolution.
        tree = ast.parse((ROOT / "ddm/app_update_ui.py").read_text(encoding="utf-8"))
        page = next(node for node in tree.body
                    if isinstance(node, ast.ClassDef) and node.name == "AppUpdatePage")
        method = next(node for node in page.body
                      if isinstance(node, ast.FunctionDef) and node.name == "show_current_notes")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scope = {"Path": Path, "config": SimpleNamespace(REPO=directory),
                     "version": SimpleNamespace(VERSION="test")}
            exec(compile(ast.Module(body=[method], type_ignores=[]), "app_update_ui.py", "exec"), scope)
            ui = SimpleNamespace(notes_title=Mock(), notes=Mock())
            show = scope["show_current_notes"]
            show(ui)
            ui.notes.setMarkdown.assert_called_with("本地无更新说明，可打开发布页面查看。")
            portable = root / "RELEASE-vtest.md"
            portable.write_text("# Portable notes", encoding="utf-8-sig")
            show(ui)
            ui.notes.setMarkdown.assert_called_with("# Portable notes")
            source = root / "docs/releases/RELEASE-vtest.md"
            source.parent.mkdir(parents=True)
            source.write_text("# Source notes", encoding="utf-8")
            show(ui)
            ui.notes.setMarkdown.assert_called_with("# Source notes")
            portable.unlink()
            show(ui)
            ui.notes.setMarkdown.assert_called_with("# Source notes")

    @unittest.skipUnless(shutil.which("powershell") or shutil.which("pwsh"), "Windows release document copy requires PowerShell")
    def test_portable_build_copies_relocated_documents(self):
        source = (ROOT / "dev/build_release.ps1").read_text(encoding="utf-8")
        start = source.index('    foreach ($file in @("LICENSE", "docs/NOTICE.md"')
        stop = source.index('    $exeReadme =', start)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docs/releases").mkdir(parents=True)
            for path, content in (("LICENSE", "License"), ("docs/NOTICE.md", "Notice"),
                                  ("docs/releases/RELEASE-vtest.md", "Release"),
                                  ("docs/releases/RELEASE-vtest-hotfix.1.md", "Hotfix")):
                (root / path).write_text(content, encoding="utf-8")
            script = root / "copy-documents.ps1"
            script.write_text('param($repo, $exeDir, $version, $ReleaseTag)\n$ErrorActionPreference = "Stop"\n'
                              + source[start:stop], encoding="utf-8-sig")
            for tag, notes in (("vtest", "Release"), ("vtest-hotfix.1", "Hotfix")):
                with self.subTest(tag=tag):
                    output = root / tag
                    output.mkdir()
                    result = subprocess.run([shutil.which("powershell") or shutil.which("pwsh"), "-NoProfile", "-File", str(script),
                                             "-repo", str(root), "-exeDir", str(output),
                                             "-version", "vtest", "-ReleaseTag", tag], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual({p.name: p.read_text(encoding="utf-8")
                                      for p in output.iterdir()},
                                     {"LICENSE": "License", "NOTICE.md": "Notice", "RELEASE-vtest.md": notes})


if __name__ == "__main__":
    unittest.main()
