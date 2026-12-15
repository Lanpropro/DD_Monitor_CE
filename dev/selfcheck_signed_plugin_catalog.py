"""Signed store transport and offline/legacy behavior, without any live credentials."""
import base64
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from Crypto.PublicKey import ECC
from Crypto.Signature import eddsa

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ddm import online, signed_plugin_catalog as signed
from selfcheck_online import Response, asset
from selfcheck_plugin_cache import Client, published


def entry(version='1.0', minimum='0.8'):
    tag = 'example-v' + version
    archive = asset('example-' + version + '.zip', b'zip', tag=tag)
    archive['catalog'] = dict(schema=1, id='example', version=version, name='示例', description='说明',
                              author='作者', icon_png='', min_app_version=minimum, full_sha256=archive['digest'][7:])
    return dict(tag_name=tag, html_url=f'https://github.com/{online.PLUGIN_REPOSITORY}/releases/tag/{tag}',
                published_at='2026-01-01T00:00:00Z', body='发行说明', prerelease='-preview.' in version, assets=[archive])


class SignedStoreTests(unittest.TestCase):
    def setUp(self):
        self.key = ECC.generate(curve='Ed25519')
        public = base64.b64encode(self.key.public_key().export_key(format='raw')).decode()
        self.enterContext(patch.object(signed, 'PUBLIC_KEY', public))
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'catalog.json'
        self.now = int(time.time())

    def feed(self, entries=None, **changes):
        data = dict(schema=1, repository=online.PLUGIN_REPOSITORY, channel='stable', generated_at=self.now,
                    releases=[entry()] if entries is None else entries)
        data.update(changes)
        payload = json.dumps(data).encode()
        signature = eddsa.new(self.key, 'rfc8032').sign(payload)
        return json.dumps(dict(payload=base64.b64encode(payload).decode(),
                               signature=base64.b64encode(signature).decode())).encode()

    def test_one_static_request_and_cache_reverification(self):
        client = Client([Response(self.feed())])
        offer, = online.cached_plugin_catalog(client, '1.0', self.path)
        self.assertEqual((offer['name'], offer['notes'], offer['available']), ('示例', '发行说明', True))
        self.assertEqual([url for url, _ in client.calls], [signed.SOURCES[0] + 'stable.json'])
        self.assertEqual(online.cached_plugin_catalog(Client([]), '1.0', self.path), [offer])
        with patch.object(signed, 'PUBLIC_KEY', base64.b64encode(ECC.generate(curve='Ed25519')
                                                               .public_key().export_key(format='raw')).decode()):
            self.assertFalse(online.load_plugin_cache(self.path))
            missing = Response(status_code=404)
            with self.assertRaises(ValueError):
                online.cached_plugin_catalog(Client([missing, missing]), '1.0', self.path, force=True)

    def test_signed_mirror_and_no_unsigned_downgrade(self):
        body = json.loads(self.feed())
        body['payload'] = base64.b64encode(b'{}').decode()
        tampered = json.dumps(body).encode()
        client = Client([Response(tampered), Response(self.feed())])
        online.cached_plugin_catalog(client, '1.0', self.path)
        self.assertEqual(client.calls[-1][0], 'https://ddmonitor.top/catalog/stable.json')
        original = self.path.read_bytes()
        for first, second in ((Response(tampered), Response(self.feed(generated_at=self.now - 60))),
                              (Response(status_code=404), Response(status_code=404)),
                              (online.requests.ConnectionError(), Response(b'broken'))):
            client = Client([first, second])
            offer, = online.cached_plugin_catalog(client, '1.0', self.path, force=True)
            self.assertTrue(offer['cached'])
            self.assertEqual(self.path.read_bytes(), original)
            self.assertEqual(len(client.calls), 2)

    def test_invalid_cold_feeds_never_silently_downgrade_to_api(self):
        wrong = entry()
        wrong['assets'][0]['browser_download_url'] = 'https://example.org/other.zip'
        bad_hash = entry()
        bad_hash['assets'][0]['catalog']['full_sha256'] = '0' * 64
        for data in (self.feed([]), self.feed(channel='preview'), self.feed(repository='other/repo'),
                     self.feed(generated_at=self.now - 15 * 86400), self.feed(generated_at=self.now + 650),
                     self.feed([entry('1.1-preview.2')]), self.feed([wrong]), self.feed([bad_hash]),
                     self.feed([dict(entry(), draft=True)]), b'!' * (4 * 1024 * 1024 + 1)):
            client = Client([Response(data), Response(status_code=404)])
            with self.assertRaises(ValueError):
                online.cached_plugin_catalog(client, '1.0', self.path)
            self.assertFalse(self.path.exists())
            self.assertEqual(len(client.calls), 2)

    def test_late_result_cannot_overwrite_newer_signed_cache(self):
        def newer_refresh():
            online.cached_plugin_catalog(Client([Response(self.feed([entry('2.0')]))]), '1.0', self.path)
            yield self.feed(generated_at=self.now - 1)

        slow = Client([Response(chunks=newer_refresh())])
        offer, = online.cached_plugin_catalog(slow, '1.0', self.path)
        self.assertEqual(offer['version'], '2.0')
        self.assertEqual(online.load_plugin_cache(self.path)['offers'][0]['version'], '2.0')

    def test_late_release_discovery_never_replaces_signed_data(self):
        def old_discovery(*args, **kwargs):
            online.cached_plugin_catalog(Client([Response(self.feed())]), '1.0', self.path)
            return []

        missing = Response(status_code=404)
        with patch.object(online, 'plugin_catalog', side_effect=old_discovery):
            actual = online.cached_plugin_catalog(Client([missing, missing]), '1.0', self.path)
        self.assertEqual([offer['version'] for offer in actual], ['1.0'])
        self.assertIn('signed', online.load_plugin_cache(self.path))

    def test_signed_preview_chooses_compatible_version_and_keeps_delta(self):
        preview = entry('1.1-preview.2', '1.1')
        full = preview['assets'][0]
        delta = asset('example-1.1-preview.2.delta.zip', b'd', tag=preview['tag_name'])
        full['catalog']['delta'] = dict(name=delta['name'], size=1, sha256=delta['digest'][7:], from_version='1.0')
        preview['assets'].append(delta)
        client = Client([Response(self.feed([entry(), preview], channel='preview'))])
        result, = online.cached_plugin_catalog(client, '1.0', self.path, include_preview=True)
        self.assertEqual(result['version'], '1.0')
        self.assertEqual(client.calls[0][0], signed.SOURCES[0] + 'preview.json')
        updated, = online.cached_plugin_catalog(Client([]), '1.1', self.path, include_preview=True)
        self.assertEqual(updated['version'], '1.1-preview.2')
        self.assertEqual(updated['delta']['url'], delta['browser_download_url'])

    def test_signed_catalog_bypasses_legacy_cooldown(self):
        missing = Response(status_code=404)
        limited = Response(status_code=429)
        limited.headers = {'Retry-After': '80'}
        with self.assertRaises(online.requests.HTTPError):
            online.cached_plugin_catalog(Client([missing, missing, limited]), '1.0', self.path)
        self.assertGreater(online.load_plugin_cache(self.path)['retry_at'], time.time())
        result, = online.cached_plugin_catalog(Client([Response(self.feed())]), '1.0', self.path)
        self.assertTrue(result['available'])
        self.assertNotIn('retry_at', online.load_plugin_cache(self.path))

    def test_both_unpublished_keep_legacy_discovery_and_cancellation(self):
        client = Client([Response(status_code=404), Response(status_code=404), published([])])
        self.assertEqual(online.cached_plugin_catalog(client, '1.0', self.path), [])
        self.assertIn('api.github.com', client.calls[-1][0])
        original = self.path.read_bytes()
        client = Client([Response(self.feed())])
        with self.assertRaises(InterruptedError):
            online.cached_plugin_catalog(client, '1.0', self.path, force=True, cancelled=lambda: bool(client.calls))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(len(client.calls), 1)


if __name__ == '__main__':
    unittest.main()
