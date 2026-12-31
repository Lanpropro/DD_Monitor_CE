"""Same-version update ordering, release feeds, package revision and rollback."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

os.environ['DDM_NO_SAVE'] = '1'
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ddm import online, update_install, version
from ddm.update_version import app_tag, installed_revision, release_label, revision, running_revision, update_identity, update_key
from selfcheck_online import Client, Response, asset


def manifest(number=1, version='0.7.1', tag=None):
    tag = tag or 'v'+version
    return {'version': version, 'revision': number, 'release_tag': tag,
            'asset_name': f'DDMonitorCE-v{version}-exe.zip',
            'url': f'https://github.com/{online.APP_REPOSITORY}/releases/download/{tag}/DDMonitorCE-v{version}-exe.zip',
            'sha256': hashlib.sha256(b'zip').hexdigest(), 'size': 3, 'notes': 'Hotfix notes'}


class HotfixTests(unittest.TestCase):
    def check(self, entry, current='0.7.1', number=0):
        with patch.object(online, 'latest_manifest', return_value=entry), \
                patch.object(online, 'release_notes', return_value='Published notes'):
            return online.app_release(Client([Response(payload={'assets': []})]), current, number)

    def test_revision_orders_within_version_and_normal_upgrade_wins(self):
        self.assertIsNotNone(self.check(manifest(1)))
        self.assertIsNone(self.check(manifest(1), number=1))
        self.assertIsNone(self.check(manifest(1), number=2))
        self.assertIsNotNone(self.check(manifest(2), number=1))
        self.assertIsNotNone(self.check(manifest(0, '0.7.2'), number=99))
        self.assertIsNone(self.check(manifest(99, '0.7.0')))
        entry = manifest(1)
        entry.update(notes='Edited notes', sha256='a'*64)
        self.assertIsNone(self.check(entry, number=1), 'Body or asset edits alone are not a new revision')
        self.assertGreater(update_key('0.7.2'), update_key('0.7.1', 999))

    def test_legacy_metadata_is_revision_zero_and_public_version_is_unchanged(self):
        entry = manifest(0)
        entry.pop('revision')
        self.assertIsNone(self.check(entry))
        offer = self.check(manifest(1))
        self.assertEqual(offer['version'], '0.7.1')
        self.assertEqual(release_label(offer), '0.7.1 热修复')
        self.assertEqual(update_identity(entry), '0.7.1')
        self.assertNotEqual(update_identity(entry), update_identity(offer))
        self.assertNotEqual(update_identity(offer), update_identity(manifest(2)))

    def test_tag_revisions_and_invalid_metadata(self):
        self.assertEqual(app_tag('v0.7.1'), ('0.7.1', 0))
        self.assertEqual(app_tag('v0.7.1-hotfix'), ('0.7.1', 1))
        self.assertEqual(app_tag('v0.7.1-hotfix.10'), ('0.7.1', 10))
        for tag in ('v0.7.1-rc1', 'v0.7.1-hotfix.0', 'v0.7.1-hotfix.x'):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                app_tag(tag)
        for value in (-1, True, '1', 1.5, None):
            with self.subTest(revision=value), self.assertRaises(ValueError):
                revision(value)
        with self.assertRaises(ValueError):
            self.check(manifest(2, tag='v0.7.1-hotfix.1'))
        entry = manifest(1, tag='v0.7.1-hotfix.1')
        client = Client([Response(payload={'assets': []})])
        with patch.object(online, 'latest_manifest', return_value=entry), \
                patch.object(online, 'release_notes', return_value='Hotfix page') as notes:
            self.assertEqual(online.app_release(client, '0.7.1')['notes'], 'Hotfix page')
            notes.assert_called_once_with(client, '0.7.1', 'v0.7.1-hotfix.1')

    def test_api_fallback_recognizes_hotfix_tags_and_excludes_drafts(self):
        package = asset('DDMonitorCE-v0.7.1-exe.zip', repository=online.APP_REPOSITORY)
        published = [{'tag_name': tag, 'assets': [package], **flags} for tag, flags in (
            ('v0.7.1-hotfix.2', {}), ('v0.7.1-hotfix.10', {}), ('v0.7.2', {'prerelease': True}),
            ('v0.8', {'draft': True}), ('v0.7.1-rc1', {}))]
        published.insert(0, {'tag_name': 'v0.7.1-hotfix.1', 'assets': []})
        offer = online.app_release(Client([Response(payload=published)]), '0.7.1', 0)
        self.assertEqual((offer['version'], offer['revision']), ('0.7.1', 10))
        self.assertIsNone(online.app_release(Client([Response(payload=published)]), '0.7.1', 10))

    def test_website_manifest_after_github_timeout_skips_tag_and_notes_requests(self):
        entry = manifest(2)
        for failure in (online.requests.ConnectTimeout(), Response(status_code=404)):
            client = Mock()
            client.get.side_effect = [failure, Response(data=json.dumps(entry).encode('utf-8-sig'))]
            offer = online.app_release(client, '0.7.1', 1)
            self.assertEqual([call.args[0] for call in client.get.call_args_list], [
                f'https://github.com/{online.APP_REPOSITORY}/releases/latest/download/app-update.json',
                'https://ddmonitor.top/app-update.json'])
            self.assertFalse(client.get.call_args.kwargs['allow_redirects'])
            self.assertTrue(offer['_prefer_mirror'])
            self.assertEqual((offer['url'], offer['notes'], offer['revision']), (entry['url'], entry['notes'], 2))
        for current in (2, 3):
            client.get.side_effect = [online.requests.Timeout(), Response(data=json.dumps(entry).encode())]
            self.assertIsNone(online.app_release(client, '0.7.1', current))
        # Release metadata cannot opt into the website route by itself.
        self.assertNotIn('_prefer_mirror', self.check(dict(entry, _prefer_mirror=True)))

    def test_unusable_website_manifest_falls_back_to_official_api(self):
        entry = manifest(2)
        invalid = [dict(entry, sha256='bad'), dict(entry, size=True), dict(entry, release_tag='v0.7.2'),
                   dict(entry, url=entry['url'].replace('/v0.7.1/', '/v0.7.0/')),
                   dict(entry, url='https://example.com/app.zip'), dict(entry, notes=[])]
        failures = [online.requests.Timeout(), Response(status_code=307), Response(data=b'<html>'),
                    Response(chunks=[b' ' * (1024 * 1024), b'{}'])]
        failures.extend(Response(data=json.dumps(item).encode()) for item in invalid)
        for failure in failures:
            client = Mock()
            client.get.side_effect = [online.requests.ConnectionError(), failure, Response(payload=[])]
            self.assertIsNone(online.app_release(client, '0.7.1', 1))
            self.assertEqual(client.get.call_args.args[0],
                             f'https://api.github.com/repos/{online.APP_REPOSITORY}/releases')
        client.get.side_effect = [online.requests.ConnectTimeout()] * 3
        with self.assertRaises(online.requests.ConnectTimeout):
            online.app_release(client, '0.7.1', 1)

    def test_cancelled_check_does_not_open_another_source(self):
        client = Mock()
        client.get.side_effect = [online.requests.ConnectTimeout()]
        with self.assertRaises(InterruptedError):
            online.app_release(client, '0.7.1', cancelled=lambda: client.get.call_count == 1)
        self.assertEqual(client.get.call_count, 1)
        client.reset_mock()

        def chunks():
            yield b'{'
            self.fail('cancelled manifest was still read')

        client.get.side_effect = [online.requests.ConnectTimeout(), Response(chunks=chunks())]
        with self.assertRaises(InterruptedError):
            online.app_release(client, '0.7.1', cancelled=lambda: client.get.call_count == 2)
        self.assertEqual(client.get.call_count, 2)

    def test_api_reads_replaced_release_manifest_with_hash_validation(self):
        entry = manifest(2)
        body = json.dumps(entry).encode()
        metadata = asset('app-update.json', body, online.APP_REPOSITORY)
        release = {'tag_name': 'v0.7.1', 'body': 'Release notes', 'assets': [metadata]}
        with patch.object(online, 'latest_manifest', return_value=None), \
                patch.object(online, 'releases', return_value=[release]):
            offer = online.app_release(Client([Response(data=body)]), '0.7.1', 1)
            self.assertEqual(offer['revision'], 2)
            self.assertEqual(offer['notes'], 'Release notes')
            with self.assertRaises(ValueError):
                online.app_release(Client([Response(data=b'bad')]), '0.7.1', 1)

    def test_installed_revision_uses_the_matching_build(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'ddm-build.json'
            self.assertEqual(installed_revision(temporary, '0.7.1'), 0)
            for build, expected in (({'version': '0.7.1'}, 0), ({'version': '0.7.1', 'revision': 2}, 2),
                                    ({'version': '0.7.0', 'revision': 99}, 0)):
                path.write_text(json.dumps(build), encoding='utf-8-sig')
                self.assertEqual(installed_revision(temporary, '0.7.1'), expected)

    def test_running_source_and_frozen_update_use_their_own_revision(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(version, 'UPDATE_REVISION', 1):
            published = manifest(1, version.VERSION)
            with patch.object(sys, 'frozen', False, create=True):
                self.assertEqual(running_revision(temporary), version.UPDATE_REVISION)
                self.assertIsNone(self.check(published, version.VERSION, running_revision(temporary)))
                self.assertIsNotNone(self.check(manifest(2, version.VERSION), version.VERSION, running_revision(temporary)))
            with patch.object(sys, 'frozen', True, create=True):
                self.assertEqual(running_revision(temporary), 0)
                self.assertIsNotNone(self.check(published, version.VERSION, running_revision(temporary)))
                (Path(temporary)/'ddm-build.json').write_text(json.dumps({
                    'version': version.VERSION, 'revision': version.UPDATE_REVISION,
                }), encoding='utf-8')
                self.assertIsNone(self.check(published, version.VERSION, running_revision(temporary)))

    def test_same_version_install_stops_offering_and_rollback_restores_revision(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            old = root/'DD监控室CE.exe'
            old.write_bytes(b'old')
            build_path = root/'ddm-build.json'
            original = json.dumps({'version': '0.7.1', 'revision': 0}).encode()
            build_path.write_bytes(original)
            archive = root/'update.zip'
            build = {'version': '0.7.1', 'revision': 1, 'platform': 'windows-x64', 'update_protocol': 1}
            with zipfile.ZipFile(archive, 'w') as package:
                package.writestr('app/ddm-build.json', json.dumps(build))
                package.writestr('app/DD监控室CE.exe', b'new')
                package.writestr('app/_internal/runtime.dll', b'runtime')
            with self.assertRaisesRegex(ValueError, '修订号'):
                update_install.prepare(archive, root, old, expected_version='0.7.1', expected_revision=2)
            plan = update_install.prepare(archive, root, old, expected_version='0.7.1', expected_revision=1)
            self.addCleanup(shutil.rmtree, Path(plan).parent)
            replace = os.replace
            def fail_exe(source, target):
                if Path(target).resolve() == old.resolve():
                    raise OSError('fixture file lock')
                return replace(source, target)
            with patch.object(update_install.os, 'replace', side_effect=fail_exe), self.assertRaises(OSError):
                update_install.apply_plan(plan)
            self.assertEqual(build_path.read_bytes(), original)
            self.assertIsNotNone(self.check(manifest(1), number=installed_revision(root, '0.7.1')))
            update_install.apply_plan(plan)
            self.assertEqual(old.read_bytes(), b'new')
            self.assertEqual(installed_revision(root, '0.7.1'), 1)
            self.assertIsNone(self.check(manifest(1), number=installed_revision(root, '0.7.1')))

    @unittest.skipUnless(shutil.which('powershell'), 'Windows release parameter validation')
    def test_release_parameters_resolve_revision_and_tag_together(self):
        source = (ROOT/'dev/build_release.ps1').read_text(encoding='utf-8-sig')
        parameters = source[source.index('param('):source.index('$ErrorActionPreference')]
        logic = source[source.index('$sourceIdentity ='):source.index('$display =')]
        quote = lambda value: "'"+str(value).replace("'", "''")+"'"
        probe = parameters + "\n$ErrorActionPreference='Stop'\n$repo="+quote(ROOT)+"\n$py="+quote(sys.executable)
        probe += "\n"+logic+"\n@{revision=$UpdateRevision;tag=$ReleaseTag} | ConvertTo-Json"
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'parameters.ps1'
            path.write_text(probe, encoding='utf-8-sig')
            for arguments, expected in (([], version.UPDATE_REVISION), (['-UpdateRevision', '0'], 0),
                                        (['-UpdateRevision', '2'], 2),
                                        (['-ReleaseTag', version.VERSION_TAG+'-hotfix.3'], 3)):
                result = subprocess.run(['powershell', '-NoProfile', '-File', str(path), *arguments],
                                        capture_output=True, encoding='utf-8')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)['revision'], expected)
            bad = subprocess.run(['powershell', '-NoProfile', '-File', str(path), '-ReleaseTag',
                                  version.VERSION_TAG+'-hotfix.2', '-UpdateRevision', '1'], capture_output=True)
            self.assertNotEqual(bad.returncode, 0)


if __name__ == '__main__':
    unittest.main()
