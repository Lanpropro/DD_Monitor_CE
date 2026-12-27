"""Release marker checks use a synthetic version and never require local release drafts."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dev import check_feature_marks as marks


NOTES = """# DD监控室CE v2.3 更新说明

## 更新内容

### 快照

- 复制到剪贴板。

## 修复内容

### 快照

- 修复保存位置。

## 优化内容

### 快照

- 优化复制反馈。
"""
CATALOG = """VERSION = '2.3'
REVISION = 1
PAGES = {'general': {'copy': 'new'}}
ENTRIES = {'shot': 'improved'}
LABELS = {'copy': '复制快照'}
REVIEW = {
    ('更新内容', '快照'): ('copy', 'shot'),
    ('修复内容', '快照'): (),
    ('优化内容', '快照'): ('shot',),
}
"""


class FeatureMarkReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / 'ddm').mkdir()
        self.notes = self.root / 'docs/releases/RELEASE-v2.3.md'
        self.notes.parent.mkdir(parents=True)
        self.notes.write_text(NOTES, encoding='utf-8')
        self.catalog = self.root / 'ddm/feature_mark_catalog.py'
        self.catalog.write_text(CATALOG, encoding='utf-8')
        self.enterContext(patch.multiple(marks.version, VERSION='2.3', VERSION_TAG='v2.3', UPDATE_REVISION=1))

    def check(self, tag='v2.3', revision=1):
        report, errors = marks.review(self.root, tag, revision)
        self.assertTrue(report.is_relative_to(self.root / 'work'))
        return report.read_text(encoding='utf-8'), errors

    def test_shared_marks_and_explicit_notes_only(self):
        report, errors = self.check()
        self.assertEqual(errors, [])
        for text in ('常规', '复制快照', '新增', '优化', '仅说明', 'shot'):
            self.assertIn(text, report)
        self.assertEqual(report.count('| 快照 |'), 4)

    def test_missing_inputs_do_not_leave_a_stale_success(self):
        self.check()
        self.catalog.unlink()
        report, errors = self.check()
        self.assertTrue(errors)
        self.assertIn('未核对', report)
        self.notes.unlink()
        self.assertTrue(self.check()[1])

    def test_missing_or_repeated_blocks(self):
        for suffix in ('\n### 新功能\n', '\n### 快照\n', '\n## 空分组\n'):
            with self.subTest(suffix=suffix):
                self.notes.write_text(NOTES + suffix, encoding='utf-8')
                self.assertTrue(self.check()[1])

    def test_target_and_revision(self):
        self.assertTrue(self.check(revision=0)[1])
        self.assertTrue(self.check(tag='v2.4')[1])
        tag = 'v2.3-hotfix.2'
        self.notes.with_name('RELEASE-' + tag + '.md').write_text(NOTES.replace('v2.3', tag), encoding='utf-8')
        self.assertTrue(self.check(tag)[1])

    def test_invalid_catalogs(self):
        for old, new in [('2.3', '2.2'), ('REVISION = 1', 'REVISION = 0'),
                         ("'new'", "'wrong'"), ("'general'", "'missing_page'"),
                         ("'copy', 'shot'", "'copy', 'unknown'"),
                         ("'shot':", "'orphan': 'new', 'shot':"),
                         ("'shot':", "'copy': 'changed', 'shot':"),
                         ("'修复内容'", "'旧分类'"), (': (),', ": ('shot',),"),
                         ("'shot':", "'shot': 'new', 'shot':"),
                         ("'copy', 'shot'", "'copy', 'copy', 'shot'"),
                         ('LABELS =', 'LABELS = []\nBAD_LABELS ='),
                         (': (),', ': None,')]:
            with self.subTest(replacement=new):
                self.catalog.write_text(CATALOG.replace(old, new), encoding='utf-8')
                self.assertTrue(self.check()[1])

    def test_build_rejects_missing_or_edited_git_inputs(self):
        for failure in ([1], [0, 1], [0, 0]):
            with self.subTest(codes=failure), patch.object(marks.subprocess, 'run') as run:
                run.side_effect = [marks.subprocess.CompletedProcess([], code) for code in failure]
                _, errors = marks.review(self.root, 'v2.3', 1, build=True)
                self.assertEqual(bool(errors), any(failure))

    def test_build_checks_before_payload_removal(self):
        script = (marks.ROOT / 'dev/build_release.ps1').read_text(encoding='utf-8-sig')
        call = script.index('check_feature_marks.py')
        self.assertGreater(call, script.index('$display ='))
        self.assertLess(call, script.index('Remove-Item -LiteralPath $app'))
        self.assertIn('--build --tag $ReleaseTag --revision $UpdateRevision', script[call:call + 160])
        self.assertIn('if ($LASTEXITCODE)', script[call:call + 220])


if __name__ == '__main__':
    unittest.main()
