"""Check the auxiliary inventory against Git without reading user data."""
import ast
from pathlib import Path
import re
import subprocess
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
        self.assertEqual(ids, [f'BUG-{number:03d}' for number in range(1, 78)])
        memory_case = next(line for line in content.splitlines() if line.startswith('| BUG-074 |'))
        self.assertEqual(memory_case.split('|')[3].strip(), '部分修复待验收')
        douyu_case = content.split('### BUG-071：', 1)[1].split('## 新案例记录规则', 1)[0]
        self.assertIn('**状态**：暂缓定位。', douyu_case)
        self.assertIn('(archive/douyu-playback-202611.md#2026-11-02-起播停顿与线路对照原-bug-案例)', douyu_case)
        douyu_history = (ROOT / 'docs/archive/douyu-playback-202611.md').read_text(encoding='utf-8')
        for evidence in ('暂时无法复现', '6657', '6979222', 'hwdec=no',
                         'Packet corrupt', '2018d1d', '不是播放故障修复',
                         '普通开发入口和诊断入口均已复现', '12:53:22', 'ReadTimeout',
                         '6988a31e', '12:58:04', '此前 FLV/H.264 错误不是本次复发的已确认必要条件',
                         '75b5a61c976d', '3183ms', '4167ms', '没有中间视频 tag', '采集开销证据',
                         '14:43:42', 'not JSON serializable', '这修复的是采集器',
                         'c88cff8d', '2350ms', 'douyu-control.json',
                         '1a0f6b2802cb', 'AES256-GCM-SHA384', '不禁用证书或主机名校验'):
            self.assertIn(evidence, douyu_history)
        long_run = content.split('### BUG-070：', 1)[1].split('## 新案例记录规则', 1)[0]
        self.assertIn('**状态**：待定位。', long_run)
        self.assertIn('不构成长时间使用性能的验收', long_run)
        drop_case = content.split('### BUG-069：', 1)[1].split('## 新案例记录规则', 1)[0]
        self.assertIn('**状态**：已验收。', drop_case)
        self.assertIn('根因仍未全部确认', drop_case)
        self.assertIn('sidebar_drop', drop_case)
        speed_case = content.split('### BUG-068：', 1)[1].split('## 新案例记录规则', 1)[0]
        self.assertIn('**状态**：已验收。', speed_case)
        self.assertIn('2026-10-31', speed_case)
        self.assertIn('具体启动方式未另行说明', speed_case)
        tile_swap = next(line for line in content.splitlines() if line.startswith('| BUG-067 |'))
        self.assertEqual(tile_swap.split('|')[3].strip(), '已修复待验收')
        for feature in ('等大', '共享', '坐标'):
            self.assertIn(feature, tile_swap)
        self.assertIn('(archive/window-interaction-investigations-202610.md#格子换位与共享弹幕位置)', tile_swap)
        window_history = (ROOT / 'docs/archive/window-interaction-investigations-202610.md').read_text(encoding='utf-8')
        self.assertIn('旧清单', window_history)
        cross_screen = next(line for line in content.splitlines() if line.startswith('| BUG-066 |'))
        self.assertEqual(cross_screen.split('|')[3].strip(), '已验收')
        for feature in ('画面黑屏', '只有弹幕', '关注栏完好', '基本确认修复'):
            self.assertIn(feature, cross_screen)
        states = {'已验收', '已修复待验收', '部分修复待验收', '已实现待合并', '历史修复待复核',
                  '待定位', '待复现', '测试或环境记录'}
        for line in content.splitlines():
            if re.match(r'^\| BUG-\d{3} \|', line):
                self.assertIn(line.split('|')[3].strip(), states)
        for text in ('gapless_audio=False', 'CoUninitialize', 'Windhawk', '单路播放',
                     '0x80010012', '0xC0000005', 'PR30', '重启', '各 30 轮'):
            self.assertIn(text, content)
        for private in ('C:\\Users\\Lan', 'F:\\CodexAppManager', 'SESSDATA=', 'bili_jct='):
            self.assertNotIn(private, content)
        self.assertIn('(bug-cases.md)', (ROOT / 'docs/README.md').read_text(encoding='utf-8'))

    def test_archived_records_keep_original_states_and_failures(self):
        current = (ROOT / 'docs/bug-cases.md').read_text(encoding='utf-8')
        history = (ROOT / 'docs/archive/window-interaction-investigations-202610.md').read_text(encoding='utf-8')
        for number, state, commit in ((30, '已修复待验收', 'c203c11d'),
                                      (31, '已修复待验收', '5f3f71e3'),
                                      (54, '已修复待验收', 'b70f4feb'),
                                      (63, '已验收', 'bd537cdb'),
                                      (65, '已修复待验收', 'bd537cdb')):
            with self.subTest(case=number):
                prefix = f'| BUG-{number:03d} |'
                row = next(line for line in current.splitlines() if line.startswith(prefix))
                old = next(line for line in history.splitlines() if line.startswith(prefix))
                self.assertEqual(row.split('|')[3].strip(), state)
                self.assertIn(commit, row)
                self.assertEqual(old.split('|')[3].strip(), '已实现待合并')
        verification = (ROOT / 'docs/archive/testing-isolation-202611.md').read_text(encoding='utf-8')
        for evidence in ('旧120秒', '74个', '第8个', '3221225477', '不解释或修复产品Qt原生崩溃'):
            self.assertIn(evidence, verification)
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
                    result = subprocess.run(["powershell", "-NoProfile", "-File", str(script),
                                             "-repo", str(root), "-exeDir", str(output),
                                             "-version", "vtest", "-ReleaseTag", tag], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual({p.name: p.read_text(encoding="utf-8")
                                      for p in output.iterdir()},
                                     {"LICENSE": "License", "NOTICE.md": "Notice", "RELEASE-vtest.md": notes})


if __name__ == "__main__":
    unittest.main()
