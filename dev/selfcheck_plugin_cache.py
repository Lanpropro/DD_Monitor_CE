"""Release ZIP discovery and verified catalog caching; synthetic requests and temporary packages only."""
import base64
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ddm import online
from ddm.plugin_icons import ICON_MAX_BYTES, decode_catalog_icon
from ddm.release_repository import GitHubRateLimit
from selfcheck_online import Response, asset


CATALOG_LOGO = ('iVBORw0KGgoAAAANSUhEUgAAACgAAAAUCAYAAAD/Rn+7AAAANElEQVR4nO3OMQ0AAAjAMLyg'
                'A/9OsAEqyDh29G901nwWdMCgQTpg0CAdMGiQDhg0SAcMXlugKBgKZpq8swAAAABJRU5ErkJggg==')


def package(plugin_id='new_plugin', version='1.0', *, files=None, **changes):
    manifest = dict(id=plugin_id, name='新插件', description='来自包内清单', version=version,
                    min_app_version='0.7.3', author='community-author')
    manifest.update(changes)
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        archive.writestr(f'{plugin_id}/plugin.json', json.dumps(manifest))
        archive.writestr(f'{plugin_id}/plugin.py', "raise RuntimeError('must not execute')")
        for name, content in (files or {}).items():
            archive.writestr(f'{plugin_id}/{name}', content)
    return output.getvalue()


def release(plugin_id='new_plugin', version='1.0', content=None, **changes):
    item = dict(tag_name=f'{plugin_id}-v{version}', body='公开更新说明',
                html_url=f'https://github.com/{online.PLUGIN_REPOSITORY}/releases/tag/{plugin_id}-v{version}',
                assets=[asset(f'{plugin_id}-{version}.zip', content or package(plugin_id, version))])
    item.update(changes)
    return item


class Client:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def published(items, etag='first'):
    response = Response(payload=items)
    response.headers = {'ETag': etag}
    return response


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        # Exercise pre-publication Release discovery in isolation.
        self.enterContext(patch('ddm.signed_plugin_catalog.fetch', return_value=None))

    def test_cancel_during_package_read_stops_before_next_offer_and_preserves_cache(self):
        cancelled = False
        def chunks():
            nonlocal cancelled
            cancelled = True
            yield b'partial'

        client = Client([published([release(), release('second')]), Response(chunks=chunks())])
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'catalog.json'
            before = b'{}'
            path.write_bytes(before)
            with self.assertRaises(InterruptedError):
                online.cached_plugin_catalog(client, '1.1', path, force=True, cancelled=lambda: cancelled)
            self.assertEqual(len(client.calls), 2)
            self.assertEqual(path.read_bytes(), before)

    def test_incremental_metadata_cache_and_upgrade(self):
        from ddm import plugin_delta, plugin_updates
        from ddm.plugins import PluginManager

        plugin_id, version = 'new_plugin', '1.1'
        native = b'unchanged binary' * 8192
        content = package(version=version, files={'runtime.exe': native})
        patch_data = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(content)) as target, zipfile.ZipFile(patch_data, 'w') as delta:
            records = {}
            for name in ('plugin.json', 'plugin.py', 'runtime.exe'):
                payload = target.read(plugin_id + '/' + name)
                records[name] = [len(payload), hashlib.sha256(payload).hexdigest()]
                if name == 'plugin.json':
                    delta.writestr(plugin_id + '/' + name, payload)
            delta.writestr(plugin_id + '/.ddm-delta.json', json.dumps(
                dict(schema=1, id=plugin_id, from_version='1.0', version=version, files=records)))
        full = asset('new_plugin-1.1.zip', content)
        patch_asset = asset('new_plugin-1.1.delta.zip', patch_data.getvalue())
        metadata = dict(schema=1, id=plugin_id, version=version, name='新插件', description='来自发布元数据',
                        min_app_version='0.7.3', author='community-author', icon_png=CATALOG_LOGO,
                        full_sha256=full['digest'][7:], delta=dict(name=patch_asset['name'], from_version='1.0',
                                                                  sha256=patch_asset['digest'][7:],
                                                                  size=patch_asset['size']))
        body = json.dumps(metadata).encode()
        sidecar = asset('new_plugin-1.1.meta.json', body)
        item = release(version=version, assets=[full, patch_asset, sidecar])
        client = Client([published([item]), Response(body)])
        offer, = online.plugin_catalog(client, '0.8')
        self.assertEqual(offer['description'], '来自发布元数据')
        self.assertEqual(offer['icon_png'], CATALOG_LOGO)
        self.assertEqual([url for url, _ in client.calls[1:]], [sidecar['browser_download_url']])
        cached = Client([published([item])])
        self.assertEqual(online.plugin_catalog(cached, '0.8', cache={'offers': [offer]}), [offer])
        without_patch = dict(item, assets=[full, sidecar])
        fresh, = online.plugin_catalog(Client([published([without_patch]), Response(body)]), '0.8',
                                       cache={'offers': [offer]})
        self.assertNotIn('delta', fresh)
        stale = json.dumps(dict(metadata, full_sha256='0' * 64)).encode()
        wrong = dict(item, assets=[full, patch_asset, asset(sidecar['name'], stale)])
        legacy, = online.plugin_catalog(Client([published([wrong]), Response(stale), Response(content)]), '0.8')
        self.assertTrue(legacy['available'])
        self.assertNotIn('delta', legacy)

        with tempfile.TemporaryDirectory() as directory:
            # Windows TEMP may contain an 8.3 alias. The delta baseline requires a canonical path.
            root = Path(directory).resolve()
            manager = PluginManager(plugins_dir=str(root / 'plugins'), enabled=[])
            initial = root / 'old.zip'
            initial.write_bytes(package(files={'runtime.exe': native}))
            manager.install_zip(str(initial))
            installed = Path(manager.plugins_dir) / plugin_id
            (installed / 'personal.txt').write_bytes(b'user data')

            def download(client, installed_offer, cancelled=lambda: False):
                return plugin_delta.download_package(offer, installed_offer, root, client, cancelled,
                                                      lambda *_: None, plugins_root=manager.plugins_dir)

            before, = manager.catalog()
            new_install = Client([Response(content)])
            self.assertEqual(Path(download(new_install, None)).read_bytes(), content)
            self.assertEqual(new_install.calls[0][0], full['browser_download_url'])
            mismatch = Client([Response(content)])
            self.assertEqual(Path(download(mismatch, dict(before, version='0.9'))).read_bytes(), content)
            # A failed delta check consults the mirror before falling back to the full ZIP.
            corrupt = Client([Response(b'wrong delta'), Response(status_code=404), Response(content)])
            self.assertEqual(Path(download(corrupt, before)).read_bytes(), content)
            self.assertEqual([url for url, _ in corrupt.calls],
                             [patch_asset['browser_download_url'], 'https://ddmonitor.top/dl/' + patch_asset['name'],
                              full['browser_download_url']])
            self.assertFalse(corrupt.calls[1][1]['allow_redirects'])
            (installed / 'runtime.exe').write_bytes(b'\0' * len(native))
            damaged = Client([Response(patch_data.getvalue()), Response(content)])
            self.assertEqual(Path(download(damaged, before)).read_bytes(), content)
            self.assertEqual([url for url, _ in damaged.calls],
                             [patch_asset['browser_download_url'], full['browser_download_url']])
            (installed / 'runtime.exe').write_bytes(native)
            cancelled = Client([])
            with self.assertRaises(InterruptedError):
                download(cancelled, before, lambda: True)
            self.assertFalse(cancelled.calls)

            incremental = Client([Response(patch_data.getvalue())])
            archive = download(incremental, before)
            self.assertEqual([url for url, _ in incremental.calls], [patch_asset['browser_download_url']])
            with zipfile.ZipFile(archive) as actual, zipfile.ZipFile(io.BytesIO(content)) as expected:
                self.assertEqual(set(actual.namelist()), set(expected.namelist()))
                self.assertTrue(all(actual.read(name) == expected.read(name) for name in expected.namelist()))
            self.assertEqual(plugin_updates.install(manager, archive, offer), plugin_id)
            self.assertEqual(plugin_updates.pending_versions(manager), {plugin_id: version})
            self.assertEqual(manager.catalog()[0]['version'], '1.0')
            (installed / 'late-data.txt').write_bytes(b'written after download')
            from ddm.file_ops import replace_directory

            def fail_replace(source, destination):
                if Path(source).parent.name.startswith('.merge-'):
                    raise OSError('simulated replacement failure')
                return replace_directory(source, destination)

            with patch.object(plugin_updates, 'replace_directory', side_effect=fail_replace):
                plugin_updates.apply_pending(manager)
            self.assertEqual(manager.catalog()[0]['version'], '1.0')
            self.assertEqual(plugin_updates.pending_versions(manager), {plugin_id: version})
            plugin_updates.apply_pending(manager)
            self.assertEqual(manager.catalog()[0]['version'], version)
            self.assertEqual((installed / 'personal.txt').read_bytes(), b'user data')
            self.assertEqual((installed / 'late-data.txt').read_bytes(), b'written after download')

    def test_unlisted_domestic_bundle_is_skipped_in_live_and_cached_catalogs(self):
        retired = release('domestic_live', '2.0')
        for preview in (False, True):
            with self.subTest(preview=preview):
                content = package()
                client = Client([published([retired, release(content=content)]), Response(content)])
                offers = online.plugin_catalog(client, '1.0', include_preview=preview)
                self.assertEqual([offer['id'] for offer in offers], ['new_plugin'])
                self.assertEqual(len(client.calls), 2)
                old_offer = dict(offers[0], id='domestic_live', name='国内直播平台')
                cache = {'offers': [old_offer, *offers], 'checked_at': 100, 'include_preview': preview}
                with tempfile.TemporaryDirectory() as folder, patch('time.time', return_value=105):
                    path = Path(folder) / 'catalog.json'
                    with patch.object(online, 'load_plugin_cache', return_value=cache):
                        live = online.cached_plugin_catalog(Client([]), '1.0', path, include_preview=preview)
                        self.assertEqual(live, offers)
                        cache['retry_at'] = 200
                        stale = online.cached_plugin_catalog(Client([]), '1.0', path, include_preview=preview)
                        self.assertEqual(stale, [dict(offers[0], cached=True)])
                        cache['offers'] = [old_offer]
                        with self.assertRaises(GitHubRateLimit):
                            online.cached_plugin_catalog(Client([]), '1.0', path, include_preview=preview)

    def test_preview_is_opt_in_and_stable_wins_at_the_same_base(self):
        versions = ('2.0.3', '2.1-preview.2', '2.1-preview.10')
        items = [release(version=value, prerelease=index > 0) for index, value in enumerate(versions)]
        for include_preview, expected in ((False, versions[0]), (True, versions[-1])):
            with self.subTest(include_preview=include_preview):
                content = package(version=expected)
                client = Client([published(items), Response(content)])
                offer, = online.plugin_catalog(client, '0.9.1', include_preview=include_preview)
                self.assertEqual(offer['version'], expected)
                self.assertEqual(offer['prerelease'], include_preview)
        final_version = '2.1'
        client = Client([published([*items, release(version=final_version)]), Response(package(version=final_version))])
        offer, = online.plugin_catalog(client, '0.9.1', include_preview=True)
        self.assertEqual(offer['version'], final_version)
        self.assertFalse(offer['prerelease'])

    def test_preview_cache_and_install_then_upgrade_to_stable(self):
        from ddm import plugin_updates
        from ddm.plugin_catalog_api import plugin_catalog_path
        from ddm.plugins import PluginManager
        from ddm.update_offers import plugin_update_offers

        preview, stable = '2.1-preview.10', '2.1'
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cache = plugin_catalog_path(root, True)
            stable_cache = plugin_catalog_path(root)
            self.assertNotEqual(cache, stable_cache)
            client = Client([published([release(version=preview, prerelease=True)]), Response(package(version=preview))])
            offer, = online.cached_plugin_catalog(client, '0.9.1', cache, include_preview=True)
            self.assertEqual(offer['version'], preview)
            self.assertEqual(online.load_plugin_cache(stable_cache), {})
            self.assertEqual(online.cached_plugin_catalog(Client([]), '0.9.1', cache, include_preview=True), [offer])

            manager = PluginManager(plugins_dir=str(root / 'plugins'))
            initial = root / 'preview.zip'
            initial.write_bytes(package(version=preview))
            manager.install_zip(str(initial))
            candidate = root / 'stable.zip'
            candidate.write_bytes(package(version=stable))
            update = {'id': 'new_plugin', 'version': stable, 'available': True}
            self.assertEqual(plugin_update_offers(manager, [update]), [update])
            with patch.object(plugin_updates, 'VERSION', '0.9.1'):
                plugin_updates.stage(manager, candidate, 'new_plugin', stable)
                plugin_updates.apply_pending(manager)
            self.assertEqual(manager.catalog()[0]['version'], stable)

    def test_incompatible_preview_keeps_compatible_stable_update(self):
        preview = package(version='2.1-preview.1', min_app_version='9.0')
        stable = package(version='2.0.3')
        client = Client([published([release(version='2.1-preview.1', content=preview, prerelease=True),
                                    release(version='2.0.3', content=stable)]),
                         Response(preview), Response(stable)])
        offer, = online.plugin_catalog(client, '0.9.1', include_preview=True)
        self.assertEqual(offer['version'], '2.0.3')
        self.assertTrue(offer['available'])

    def test_new_plugin_metadata_and_compatibility_without_execution(self):
        content = package()
        offer, = online.plugin_catalog(Client([published([release(content=content)]), Response(content)]), '0.7.2')
        self.assertEqual((offer['id'], offer['name'], offer['description'], offer['author']),
                         ('new_plugin', '新插件', '来自包内清单', 'community-author'))
        self.assertFalse(offer['available'])
        self.assertIn('0.7.3', offer['reason'])
        self.assertTrue(online._compatible_offers([offer], '0.7.3')[0]['available'])

    def test_highest_version_ignores_manifest_attachments_drafts_and_previews(self):
        content = package(version='1.10')
        latest = release(version='1.10', content=content)
        latest['assets'] += [asset('plugin-catalog.json', b'invalid'), asset('source.zip')]
        client = Client([published([release(version='1.9'), latest,
                                   release(version='2.0', draft=True), release(version='3.0', prerelease=True)]),
                         Response(content)])
        offer, = online.plugin_catalog(client, '0.7.3')
        self.assertEqual(offer['version'], '1.10')
        self.assertTrue(offer['available'])
        self.assertEqual(len(client.calls), 2)

    def test_discover_a_plugin_that_replaces_a_bundle(self):
        content = package('youtube_live', version='0.1', min_app_version='0.8',
                          replaces='global_live', platforms=['youtube'],
                          inherit_settings=['show_platform_logo'])
        item = release('youtube_live', version='0.1', content=content)
        client = Client([published([item]), Response(content)])
        offer, = online.plugin_catalog(client, '0.8')
        self.assertEqual(offer['id'], 'youtube_live')
        self.assertEqual(offer['min_app_version'], '0.8')
        self.assertTrue(offer['available'])

    def test_optional_logo_comes_from_the_verified_zip(self):
        png = base64.b64decode(CATALOG_LOGO)
        logo = 'assets/logo.png'
        oversized = png + b'\x00' * ICON_MAX_BYTES
        dimensions = png[:16] + (4096).to_bytes(4, 'big') + png[20:]
        for path, image, expected in ((logo, png, CATALOG_LOGO),
                ('../assets/logo.png', png, ''), ('https://example.com/logo.png', png, ''),
                ('missing.png', png, ''), (logo, b'not an image', ''),
                (logo, oversized, ''), (logo, dimensions, ''), (None, png, '')):
            with self.subTest(icon=path, size=len(image)):
                content = package(files={logo: image}, icon=path)
                offer, = online.plugin_catalog(Client([published([release(content=content)]), Response(content)]), '0.8')
                self.assertTrue(offer['available'])
                self.assertEqual(offer['icon_png'], expected)
        self.assertEqual(decode_catalog_icon(CATALOG_LOGO), png)
        self.assertEqual(decode_catalog_icon(base64.b64encode(dimensions).decode('ascii')), b'')
        self.assertEqual(decode_catalog_icon('not base64!'), b'')

    def test_bad_candidate_does_not_hide_other_plugins(self):
        wrong = package('other_id')
        valid = package('valid_plugin')
        offers = online.plugin_catalog(Client([published([
            release(content=wrong), release('valid_plugin', content=valid)]), Response(wrong), Response(valid)]), '0.7.3')
        self.assertFalse(offers[0]['available'])
        self.assertIn('ID', offers[0]['reason'])
        self.assertTrue(offers[1]['available'])

    def test_invalid_hash_url_version_and_package_are_unavailable(self):
        cases = []
        missing = release()
        missing['assets'][0].pop('digest')
        cases.append((missing, []))
        external = release()
        external['assets'][0]['browser_download_url'] = 'https://example.com/plugin.zip'
        cases.append((external, []))
        cases.append((release(), [Response(b'bad'), Response(status_code=404)]))
        content = package(version='2.0')
        cases.append((release(content=content), [Response(content)]))
        broken = b'not a ZIP'
        cases.append((release(content=broken), [Response(broken)]))
        for item, downloads in cases:
            with self.subTest(item=item):
                client = Client([published([item]), *downloads])
                offer, = online.plugin_catalog(client, '9.0')
                self.assertFalse(client.responses)
                self.assertFalse(offer['available'])
                self.assertIn('核验失败', offer['reason'])

    def test_path_validation_reuses_installer(self):
        content = io.BytesIO(package())
        with zipfile.ZipFile(content, 'a') as archive:
            archive.writestr('new_plugin/../../escape.py', 'unsafe')
        data = content.getvalue()
        offer, = online.plugin_catalog(Client([published([release(content=data)]), Response(data)]), '0.7.3')
        self.assertFalse(offer['available'])
        self.assertIn('不安全路径', offer['reason'])

    def test_plugins_beyond_first_release_page_are_discovered(self):
        pages = [release(version='0.9')] * 30
        content = package()
        client = Client([published(pages), published([release(content=content)]), Response(content)])
        cache = {}
        offer, = online.plugin_catalog(client, '0.7.3', cache=cache)
        self.assertEqual(offer['version'], '1.0')
        self.assertEqual(client.calls[1][1]['params']['page'], 2)
        self.assertTrue(cache['releases']['paginated'])

    def test_no_offline_builtin_catalog_or_placeholders(self):
        with self.assertRaises(online.requests.ConnectionError):
            online.plugin_catalog(Client([online.requests.ConnectionError('offline')]), '0.7.3')
        self.assertEqual(online.plugin_catalog(Client([published([])]), '0.7.3'), [])

    def test_integrated_bili_interaction_is_hidden_from_live_and_cached_offers(self):
        client = Client([published([release('bili_live')])])
        self.assertEqual(online.plugin_catalog(client, '0.8'), [])
        self.assertEqual(len(client.calls), 1)
        cached = {'offers': [{'id': 'bili_live', 'available': True},
                             {'id': 'other_plugin', 'available': True}]}
        offline = Client([online.requests.ConnectionError('offline')])
        self.assertEqual([offer['id'] for offer in online.plugin_catalog(offline, '0.8', cache=cached)],
                         ['other_plugin'])


class CacheTests(unittest.TestCase):
    def setUp(self):
        # Exercise pre-publication Release discovery in isolation.
        self.enterContext(patch('ddm.signed_plugin_catalog.fetch', return_value=None))

    def test_rate_limit_preserves_verified_cache_and_waits_until_reset(self):
        content = package()
        with tempfile.TemporaryDirectory() as temporary, patch('time.time', return_value=1_000) as clock:
            path = Path(temporary) / 'catalog.json'
            client = Client([published([release(content=content)]), Response(content)])
            offers = online.cached_plugin_catalog(client, '0.7.3', path)
            limited = Response(status_code=403)
            limited.headers = {'X-RateLimit-Remaining': '0', 'X-RateLimit-Reset': '1120'}
            clock.return_value = 1_010
            self.assertTrue(online.cached_plugin_catalog(Client([limited]), '0.7.3', path, force=True)[0]['cached'])
            saved = online.load_plugin_cache(path)
            self.assertEqual(saved['checked_at'], 1_000)
            self.assertEqual(saved['offers'], offers)
            self.assertEqual(saved['retry_at'], 1_120)

            clock.return_value = 1_119
            idle = Client([])
            with patch('ddm.plugin_catalog_api._retry_deadlines', {}):
                self.assertTrue(online.cached_plugin_catalog(idle, '0.7.3', path, force=True)[0]['cached'])
            self.assertFalse(idle.calls)
            clock.return_value = 1_120
            refreshed = Client([Response(status_code=304)])
            self.assertEqual(online.cached_plugin_catalog(refreshed, '0.7.3', path), offers)
            self.assertEqual(len(refreshed.calls), 1)
            self.assertNotIn('retry_at', online.load_plugin_cache(path))

    def test_cold_rate_limit_honors_retry_after_across_opens(self):
        with tempfile.TemporaryDirectory() as temporary, patch('time.time', return_value=1_000):
            path = Path(temporary) / 'catalog.json'
            limited = Response(status_code=429)
            limited.headers = {'Retry-After': '90'}
            with self.assertRaises(GitHubRateLimit) as caught:
                online.cached_plugin_catalog(Client([limited]), '0.7.3', path)
            self.assertEqual(caught.exception.retry_at, 1_090)
            self.assertEqual(online.load_plugin_cache(path)['offers'], [])
            idle = Client([])
            with patch('ddm.plugin_catalog_api._retry_deadlines', {}), self.assertRaises(GitHubRateLimit):
                online.cached_plugin_catalog(idle, '0.7.3', path, force=True)
            self.assertFalse(idle.calls)

    def test_old_cache_backfills_logo_and_keeps_it_offline(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'catalog.json'
            content = package(icon='icon.png', files={'icon.png': base64.b64decode(CATALOG_LOGO)})
            online.cached_plugin_catalog(Client([published([release(content=content)]), Response(content)]), '0.8', path)
            old = json.loads(path.read_text(encoding='utf-8'))
            old['offers'][0].pop('icon_png')
            path.write_text(json.dumps(old), encoding='utf-8')
            self.assertNotIn('icon_png', online.load_plugin_cache(path)['offers'][0])
            client = Client([Response(status_code=304), Response(content)])
            offer, = online.cached_plugin_catalog(client, '0.8', path, force=True)
            self.assertEqual(offer['icon_png'], CATALOG_LOGO)
            self.assertEqual(len(client.calls), 2)
            offline = Client([online.requests.ConnectionError('offline')])
            offer, = online.cached_plugin_catalog(offline, '0.8', path, force=True)
            self.assertEqual(offer['icon_png'], CATALOG_LOGO)

    def test_fresh_conditional_cache_and_offline_reuse(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'catalog.json'
            content = package()
            first = Client([published([release(content=content)]), Response(content)])
            offers = online.cached_plugin_catalog(first, '0.7.2', path)
            fresh = Client([])
            self.assertEqual(online.cached_plugin_catalog(fresh, '0.7.2', path), offers)
            self.assertFalse(fresh.calls)
            conditional = Client([Response(status_code=304)])
            self.assertEqual(online.cached_plugin_catalog(conditional, '0.7.2', path, force=True), offers)
            self.assertEqual(conditional.calls[0][1]['headers'], {'If-None-Match': 'first'})
            refreshed = Client([published([release(
                content=content, body='修正后的发布说明', published_at='2026-12-02T19:35:35Z')])])
            updated = online.cached_plugin_catalog(refreshed, '0.7.2', path, force=True)
            self.assertEqual(updated[0]['notes'], '修正后的发布说明')
            self.assertEqual(updated[0]['published_at'], '2026-12-02T19:35:35Z')
            self.assertEqual(online.load_plugin_cache(path)['offers'][0]['published_at'], updated[0]['published_at'])
            self.assertEqual(len(refreshed.calls), 1, 'Unchanged ZIPs must not be downloaded again')
            self.assertTrue(online.cached_plugin_catalog(Client([]), '0.7.3', path)[0]['available'])
            offline = Client([online.requests.ConnectionError('offline')])
            cached = online.cached_plugin_catalog(offline, '0.7.2', path, force=True)
            self.assertTrue(cached[0]['cached'])
            self.assertEqual(cached[0]['version'], '1.0')
            removed = online.cached_plugin_catalog(Client([published([])]), '0.7.3', path, force=True)
            self.assertEqual(removed, [])

    def test_changed_package_reverified_and_old_cache_migrates(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'catalog.json'
            content = package()
            online.cached_plugin_catalog(Client([published([release(content=content)]), Response(content)]), '0.7.3', path)
            changed = package(name='修改后的包名')
            offer, = online.cached_plugin_catalog(Client([published([release(content=changed)]), Response(changed)]),
                                                    '0.7.3', path, force=True)
            self.assertEqual(offer['name'], '修改后的包名')
            data = json.loads(path.read_text(encoding='utf-8'))
            data.pop('catalog_version')
            path.write_text(json.dumps(data), encoding='utf-8')
            self.assertEqual(online.load_plugin_cache(path), {})

    def test_untrusted_or_corrupt_cache_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'catalog.json'
            content = package()
            online.cached_plugin_catalog(Client([published([release(content=content)]), Response(content)]), '0.7.3', path)
            data = json.loads(path.read_text(encoding='utf-8'))
            data['offers'][0]['url'] = 'https://example.com/plugin.zip'
            path.write_text(json.dumps(data), encoding='utf-8')
            self.assertEqual(online.load_plugin_cache(path), {})
            path.write_text('broken', encoding='utf-8')
            self.assertEqual(online.load_plugin_cache(path), {})


def check_discovery():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(DiscoveryTests)
    if not unittest.TextTestRunner().run(suite).wasSuccessful():
        raise AssertionError('Release catalog discovery checks failed')


if __name__ == '__main__':
    unittest.main()
