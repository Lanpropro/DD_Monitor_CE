"""Check repository cleanup without reading user settings or media."""
import fnmatch
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
LOCAL_ONLY = (
    "PROJECT_STATE.md", "HANDOFF-*.md", "docs/HANDOFF-*.md", "docs/local/*", "videos/*",
    "docs/VIDEO-*.md", "docs/PROMO-*.md", "dev/*promo*",
    "dev/*highlight*", "dev/*videotogether*", "dev/test_video_*.py",
    "dev/preview_*.py", "dev/watch_layout_preview.py", "dev/run-preview.cmd", "dev/make_shots.py",
    "dev/thumb_sheet.py", "dev/mock_portrait2.py",
    "docs/local/archive/prototypes/portrait-bar.png", "docs/local/archive/prototypes/portrait-current.png", "docs/local/archive/prototypes/portrait-mock.png",
    "dev/mock_portrait.py", "dev/portrait_mock.html", "console.log*",
    "utils/*", "plugins_user/.updates/*", "plugins_user/match_sync/*",
    "plugins_user/domestic_live/*", "plugins_user/global_live/*",
    "plugins_user/huya_live/*", "plugins_user/douyu_live/*", "plugins_user/douyin_live/*",
    "plugins_user/twitch_live/*", "plugins_user/youtube_live/*", "plugins_user/chzzk_live/*",
    "plugins_user/huya_watch/*", "plugins_user/_danmaku_log/*",
    "work/test-artifacts/*", "work/records/*",
)
REQUIRED = (
    "main.py", "requirements.txt", "run.cmd", "run-console.cmd",
    "LICENSE", "docs/NOTICE.md", "favicon.ico", "assets/logo.png",
    "CONTRIBUTING.md", ".github/PULL_REQUEST_TEMPLATE.md", ".github/workflows/repository-checks.yml",
    ".gitattributes",
    "dev/README.md", "dev/run_checks.py", "dev/checks/suites.json", "dev/checks/bootstrap.py",
    "dev/checks/README.md", "docs/development/testing.md",
    "ddm/app.py", "ddm/widgets.py", "blivedm/clients/web.py", "blivedm/LICENSE",
    "dev/build_release.ps1", "dev/build_windows_version.py",
    "dev/pyi_rth_pyside6_paths.py", "dev/selfcheck_video_danmaku.py",
    "docs/assets/screenshots/overview1_Landscape_mode.png", "docs/assets/screenshots/overview2_Landscape_mode.png",
    "docs/assets/screenshots/overview1_Portrait_Mode.png", "README.md",
)


class RepositoryFilesTests(unittest.TestCase):
    def test_website_cleanup_keeps_only_readme_overviews(self):
        self.assertFalse((ROOT / 'publish.cmd').exists())
        self.assertFalse((ROOT / 'docs/website-plan.md').exists())
        tracked = subprocess.check_output(['git', 'ls-files', 'website-prototype'], cwd=ROOT)
        self.assertFalse(tracked)
        self.assertFalse((ROOT / 'docs/archive/website-screenshots').exists())
        self.assertEqual(len(list((ROOT / 'docs/assets/screenshots').glob('overview*.png'))), 7)

    def test_local_material_is_not_in_source_manifest(self):
        tracked = subprocess.check_output(
            ["git", "ls-files", "-z"], cwd=ROOT).decode("utf-8").split("\0")
        leaks = [path for path in tracked if path and any(
            fnmatch.fnmatchcase(path, pattern) for pattern in LOCAL_ONLY)]
        self.assertEqual(leaks, [], "Local material would enter the source manifest")

    def test_local_material_cannot_be_accidentally_added(self):
        paths = [pattern.replace("*", "cleanup-fixture") for pattern in LOCAL_ONLY]
        result = subprocess.run(
            ["git", "check-ignore", "--no-index", "--stdin", "-z"], cwd=ROOT,
            input=("\0".join(paths) + "\0").encode("utf-8"),
            capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(set(result.stdout.decode("utf-8").rstrip("\0").split("\0")),
                         set(paths))

    def test_runtime_build_licenses_and_readme_images_remain(self):
        for path in REQUIRED:
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).is_file(), path)

    def test_plugin_source_roots_and_documented_install_boundaries(self):
        tracked = subprocess.check_output(
            ['git', 'ls-files', 'plugins_user'], cwd=ROOT, text=True).splitlines()
        self.assertEqual({Path(path).parts[1] for path in tracked},
                         {'_template_platform'})
        doc = (ROOT / 'docs/plugins.md').read_text(encoding='utf-8')
        for path in ('plugins_user/_template_platform/',
                     'plugins_user/match_sync/', 'plugins_user/.updates/',
                     'plugins_user/domestic_live/'):
            self.assertIn(path, doc)
        self.assertIn('DD_Monitor_Plugins', doc)
        build = (ROOT / 'dev/build_release.ps1').read_text(encoding='utf-8')
        export = build.split("$extractSource = @'\n", 1)[1].split("\n'@", 1)[0]
        with tempfile.TemporaryDirectory() as temp:
            snapshot = Path(temp) / 'snapshot.zip'
            output = Path(temp) / 'portable'
            with zipfile.ZipFile(snapshot, 'w') as archive:
                for name in ('ddm/plugin_types.py', 'plugins_user/_template_platform/plugin.py',
                             'plugins_user/match_sync/plugin.py', 'plugins_user/.updates/package.zip'):
                    archive.writestr(name, b'test')
            subprocess.run([sys.executable, '-c', export, str(snapshot), str(output),
                            'v1.1.1', 'v1.1.1'], check=True)
            self.assertTrue((output / 'ddm/plugin_types.py').is_file())
            self.assertFalse((output / 'plugins_user').exists())
        self.assertIn('archive --format=zip --output=$snapshot HEAD', build)
        self.assertIn('Join-Path $exeDir "plugins_user"', build)


if __name__ == "__main__":
    unittest.main()
