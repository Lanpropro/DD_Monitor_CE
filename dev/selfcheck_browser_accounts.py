"""Offline application-owned browser, proxy routing, stored sessions and cancellation."""
import os
from pathlib import Path
import sys
import threading
import time
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QWidget
from ddm.account_store import AccountStore
from ddm import account_browser as browser
from ddm.browser_account_worker import BrowserAccountLoader, cookie_jar, cookie_records
from ddm.browser_account_dialog import BrowserAccountDialog, prefer_browser_login
from ddm.plugins import LoginRequiredError


COOKIES = [{'name': 'auth-token', 'value': 'fixture-only', 'domain': '.twitch.tv',
            'path': '/', 'secure': True, 'httpOnly': True, 'expires': -1}]


class YouTubePlaybackAccessTests(unittest.TestCase):
    def setUp(self):
        from ddm.plugin_types import PluginContext
        self.host = QWidget()
        self.addCleanup(self.host.deleteLater)
        self.host._accounts = {'youtube': {'uid': 'web-fixture'}}
        self.records = ['LOGIN_INFO=sample; Domain=.youtube.com; Path=/; Secure',
                        'SAPISID=sample; Domain=.youtube.com; Path=/; Secure']
        self.host._platform_login_sessions = {'youtube': {'cookies': self.records}}
        self.manager = SimpleNamespace(_unloaded=False, window=self.host, _contexts=set(),
                                       _platform_owner={'youtube': 'youtube_live'})
        self.context = PluginContext(self.manager, 'youtube_live')
        self.room = 'youtube:aaaaaaaaaaa'

    def request(self, accepted=True):
        from PySide6.QtWidgets import QMessageBox
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes if accepted else QMessageBox.No):
            return self.context.request_youtube_playback(self.room)

    def test_automatic_access_is_shared_across_resolvers_without_prompting(self):
        from concurrent.futures import ThreadPoolExecutor
        from PySide6.QtWidgets import QMessageBox
        self.records.append('unrelated=1; Domain=.google.com; Path=/; Secure')
        rooms = [self.room, 'youtube:@example', 'youtube:UC' + 'X' * 22]
        with patch.object(QMessageBox, 'question', side_effect=AssertionError('no dialog')), \
             patch.object(self.context, 'request_login', side_effect=AssertionError('no login')), \
             patch.object(AccountStore, '_load', side_effect=AssertionError('no disk reads')), \
             ThreadPoolExecutor(max_workers=3) as pool:
            grants = list(pool.map(self.context.youtube_playback_access, rooms))
            self.assertIsNotNone(grants[0])
            self.assertTrue(all(grant is grants[0] for grant in grants))
            self.assertEqual(set(grants[0].cookies()), {'LOGIN_INFO', 'SAPISID'})
            self.assertIsNone(pool.submit(self.context.youtube_playback_access, 'twitch:fixture').result())
            self.host._accounts.clear()
            self.assertIsNone(pool.submit(self.context.youtube_playback_access, self.room).result())
            self.assertFalse(grants[0].valid())
        self.host._accounts['youtube'] = {'uid': 'web-fixture'}
        self.assertIsNone(self.request(False))  # Older plugins still require manual approval.

    def test_automatic_access_requires_usable_web_login_and_active_owner(self):
        lookup = self.context.youtube_playback_access
        with patch.object(self.context, 'request_login', side_effect=AssertionError('no login')), \
             patch.object(AccountStore, '_load', side_effect=AssertionError('no disk reads')):
            for session in ({'auth': {'access_token': 'fixture'}, 'cookies': self.records},
                            {'cookies': []}, {'cookies': self.records[:1]}, {'cookies': ['bad']}):
                self.host._platform_login_sessions['youtube'] = session
                self.assertIsNone(lookup(self.room))
            self.host._platform_login_sessions.clear()
            self.assertIsNone(lookup(self.room))
            self.host._platform_login_sessions['youtube'] = {'cookies': self.records}
            self.host._accounts['youtube'] = {'uid': 'oauth-fixture'}
            self.assertIsNone(lookup(self.room))
            self.host._accounts['youtube'] = {'uid': 'web-fixture', '_login_expired': True}
            self.assertIsNone(lookup(self.room))
            self.host._accounts['youtube'] = {'uid': 'web-fixture'}
            self.manager._platform_owner.clear()
            self.assertIsNone(lookup(self.room))
            self.manager._platform_owner['youtube'] = 'youtube_live'
            self.context.name = 'other'
            self.assertIsNone(lookup(self.room))
            self.context.name = 'youtube_live'
            grant = lookup(self.room)
            self.host._closing = True
            self.assertIsNone(lookup(self.room))
            self.assertFalse(grant.valid())
            self.host._closing = False
            self.context._active = False
            self.assertIsNone(lookup(self.room))

    def test_automatic_access_expires_on_logout_switch_or_stored_identity_mismatch(self):
        from ddm.app_accounts import AppAccounts
        self.host._closing = False
        self.host.sidebar = Mock()
        self.host.sidebar.account_row = QWidget(self.host)
        self.host._login_choices = Mock(return_value=[])
        self.host._account_platforms = Mock(return_value={})
        accounts = AppAccounts(self.host)
        self.host._render_account = lambda: accounts.render_account(cached_avatar=Mock())
        lookup = self.context.youtube_playback_access
        grant = lookup(self.room)
        self.host._accounts['youtube'] = {'uid': 'web-fixture'}
        self.host._platform_login_sessions['youtube'] = {'cookies': self.records.copy()}
        self.host._render_account()
        self.assertIs(lookup(self.room), grant)
        accounts.clear_platform_account('youtube')
        self.host._accounts['youtube'] = {'uid': 'web-fixture'}
        data = {'account': {'uid': 'web-fixture'}, 'cookies': self.records}
        with patch.dict(os.environ, DDM_NO_SAVE='0'), patch.object(AccountStore, '_load', return_value=data):
            fresh = lookup(self.room)
            self.assertIsNotNone(fresh)
            self.assertIsNot(fresh, grant)
            self.assertFalse(grant.valid())
            self.assertIs(lookup(self.room), fresh)
            data['account']['uid'] = 'web-other'
            self.assertIsNone(lookup(self.room))
            self.assertFalse(fresh.valid())
            self.host._accounts['youtube'] = {'uid': 'web-other'}
            switched = lookup(self.room)
            self.assertIsNotNone(switched)
            self.assertIsNot(switched, fresh)
            self.host._accounts['youtube']['uid'] = 'web-next'
            self.assertFalse(switched.valid())

    def test_fresh_web_login_rotates_same_account_but_subscription_refresh_does_not(self):
        self.host._render_account = Mock()
        page = SimpleNamespace(platform=SimpleNamespace(kind='youtube'), _owner=self.host,
            _read_cancelled=False, _pending_done=None, remember=Mock(), _worker=SimpleNamespace(fresh_login=False))
        lookup = self.context.youtube_playback_access
        grant = lookup(self.room)
        for fresh in (False, True):
            page._worker.fresh_login = fresh
            BrowserAccountDialog._identity(page, {'uid': 'web-fixture'}, self.records)
            current = lookup(self.room)
            self.assertIsNotNone(current)
            self.assertEqual(grant is current, not fresh)
            self.assertEqual(grant.valid(), not fresh)

    def test_explicit_consent_active_owner_and_web_identity_required(self):
        with patch.object(AccountStore, '_load', side_effect=AssertionError('no disk reads')):
            self.assertIsNone(self.request(False))
            self.manager._platform_owner.clear()
            self.assertIsNone(self.request())
            self.manager._platform_owner['youtube'] = 'youtube_live'
            self.context.name = 'other'
            self.assertIsNone(self.request())
            self.context.name = 'youtube_live'
            self.host._platform_login_sessions['youtube'] = {'auth': {'access_token': 'dummy'}, 'cookies': []}
            with patch.object(self.context, 'request_login', return_value=True) as login:
                self.assertIsNone(self.request())
                login.assert_called_once_with('youtube', reauthenticate=True)

    def test_domain_expiry_and_logout_revoke_access(self):
        self.records.extend(['unrelated=1; Domain=.google.com; Path=/; Secure',
                             'other=1; Domain=.youtube.com.example; Path=/',
                             'sub=1; Domain=studio.youtube.com; Path=/',
                             'private=1; Domain=.youtube.com; Path=/private',
                             'old=1; Domain=.youtube.com; Max-Age=0'])
        grant = self.request()
        self.assertEqual(set(grant.cookies()), {'LOGIN_INFO', 'SAPISID'})
        self.assertNotIn('sample', repr(grant))
        self.host._accounts['youtube']['_login_expired'] = True
        self.assertFalse(grant.valid())
        self.host._accounts['youtube'] = {'uid': 'web-fixture'}
        self.assertFalse(grant.valid())
        self.assertEqual(grant.cookies(), {})
        fresh = self.request()
        self.host._accounts.clear()
        self.assertFalse(fresh.valid())

    def test_refresh_preserves_access_but_logout_and_switch_revoke_it(self):
        from ddm.app_accounts import AppAccounts
        self.host._closing = False
        self.host.sidebar = Mock()
        self.host.sidebar.account_row = QWidget(self.host)
        self.host._login_choices = Mock(return_value=[])
        self.host._account_platforms = Mock(return_value={})
        accounts = AppAccounts(self.host)
        grant = self.request()
        self.host._accounts['youtube'] = {'uid': 'web-fixture'}
        self.host._platform_login_sessions['youtube'] = {'cookies': self.records.copy()}
        accounts.render_account(cached_avatar=Mock())
        self.assertTrue(grant.valid())
        self.host._accounts.clear()
        accounts.render_account(cached_avatar=Mock())
        self.host._accounts['youtube'] = {'uid': 'web-fixture'}
        self.assertFalse(grant.valid())
        fresh = self.request()
        self.host._accounts['youtube'] = {'uid': 'web-other'}
        self.assertFalse(fresh.valid())

    def test_saved_login_must_match_and_never_override_memory(self):
        self.host._platform_login_sessions.clear()
        data = {'account': {'uid': 'web-fixture'}, 'cookies': self.records}
        with patch.dict(os.environ, DDM_NO_SAVE='0'), patch.object(AccountStore, '_load', return_value=data):
            grant = self.request()
            self.assertEqual(grant.cookies()['LOGIN_INFO'], 'sample')
            data['account']['uid'] = 'web-other'
            self.assertEqual(grant.cookies(), {})
            self.host._platform_login_sessions['youtube'] = {'auth': {}, 'cookies': []}
            self.assertFalse(grant.valid())
            data['account']['uid'] = 'web-fixture'
            self.assertEqual(grant.cookies(), {})
            self.context._active = False
            self.assertFalse(grant.valid())


class BrowserAccountTests(unittest.TestCase):
    def platform(self):
        return SimpleNamespace(kind='twitch', browser_login_url='https://www.twitch.tv/login',
            browser_cookie_domains=('twitch.tv',), browser_account_info=Mock(return_value={'uid': '123', 'uname': 'Fixture'}),
            browser_follow_rooms=Mock(return_value=[{'room_id': 'twitch:fixture'}]))

    def test_youtube_guides_login_and_recovers_from_closed_window(self):
        platform = self.platform()
        platform.kind = 'youtube'
        page = BrowserAccountDialog(platform, login_only=True)
        self.addCleanup(page.close)
        page.show()
        app.processEvents()
        self.assertTrue(page.forget_button.isHidden())
        self.assertTrue(page.read_button.primary)
        self.assertTrue(page.oauth_button.plain)
        self.assertEqual(page.oauth_button.height(), 24)
        self.assertEqual(page.read_button.height(), 34)
        self.assertFalse(page.guide.cancel.primary)
        self.assertFalse(page.guide.cancel.plain)
        self.assertEqual(page.read_button.width(), page.read_button.fontMetrics().horizontalAdvance(page.read_button.text()) + 24)
        browser = Mock(login_closed=True)
        browser.__enter__ = Mock(return_value=browser)
        browser.__exit__ = Mock(return_value=False)
        browser.cookies.return_value = []
        with patch('ddm.browser_account_worker.AccountBrowser', return_value=browser):
            page.read_button.click()
            self.assertTrue(page.oauth_button.isHidden())
            self.assertFalse(page.read_button.primary)
            self.assertTrue(page._worker.wait(3000))
            app.processEvents()
        self.assertIsNone(page._worker)
        self.assertEqual(page.guide.step, 1)
        self.assertIn('窗口已关闭', page.status.text())
        self.assertEqual(page.read_button.text(), '重新登录')
        self.assertTrue(page.read_button.primary)
        self.assertTrue(page.oauth_button.isVisible())
        platform.browser_account_info.assert_not_called()

    def test_youtube_saved_login_subscription_retry_and_logout(self):
        owner = QWidget()
        self.addCleanup(owner.close)
        owner._platform_login_sessions = {'youtube': {'cookies': ['fixture']}}
        owner._accounts = {'youtube': {'uid': '123'}}
        owner._render_account = Mock()
        platform = self.platform()
        platform.kind = 'youtube'
        platform.browser_follow_rooms.side_effect = RuntimeError('读取失败')
        page = BrowserAccountDialog(platform, owner=owner)
        self.addCleanup(page.close)
        page.show()
        self.assertTrue(page.forget_button.isVisible())
        self.assertEqual(page.read_button.text(), '读取订阅')
        with patch('ddm.browser_account_worker.AccountBrowser', side_effect=AssertionError('Unexpected login')):
            page.read_button.click()
            self.assertTrue(page._worker.wait(3000))
            app.processEvents()
        self.assertEqual(page.read_button.text(), '重试读取订阅')
        self.assertEqual(page.guide.step, 2)
        self.assertIn('youtube', owner._accounts)
        page.forget_button.click()
        self.assertEqual(page.guide.step, 0)
        self.assertTrue(page.forget_button.isHidden())
        self.assertNotIn('youtube', owner._accounts)

    def test_youtube_relogin_preserves_previous_account_until_confirmed(self):
        owner = QWidget()
        self.addCleanup(owner.close)
        owner._platform_login_sessions = {'youtube': {'cookies': ['old']}}
        owner._accounts = {'youtube': {'uid': 'old'}}
        owner._render_account = Mock()
        platform = self.platform()
        platform.kind = 'youtube'
        platform.browser_cookie_domains = ('youtube.com',)
        error = RuntimeError('无法解析 YouTube 登录配置，请重试或使用 OAuth 授权')
        platform.browser_account_info.side_effect = [error, error, {'uid': 'new'}, {'uid': 'new'}]
        platform.browser_follow_rooms.side_effect = [error, [{'room_id': 'youtube:fixture'}]]
        page = BrowserAccountDialog(platform, owner=owner)
        self.addCleanup(page.close)
        page.show()
        app.processEvents()

        def click(button):
            button.click()
            self.assertTrue(page.guide.relogin.isHidden())
            self.assertTrue(page._worker.wait(3000))
            app.processEvents()
            self.assertIsNone(page._worker)

        browser = Mock(login_closed=True)
        browser.__enter__ = Mock(return_value=browser)
        browser.__exit__ = Mock(return_value=False)
        browser.cookies.side_effect = [[], [
            dict(name=name, value='fixture', domain='.youtube.com', secure=True)
            for name in ('LOGIN_INFO', 'SAPISID')]]
        with patch('ddm.browser_account_worker.AccountBrowser', return_value=browser) as opened:
            self.assertTrue(page.guide.relogin.isHidden())
            click(page.read_button)
            self.assertIn('无法解析', page.status.text())
            self.assertTrue(page.guide.relogin.isVisible())
            self.assertEqual(page.guide.relogin.text(), '重新网页登录')
            self.assertEqual(page.read_button.text(), '重试当前账号')
            click(page.read_button)
            opened.assert_not_called()
            click(page.guide.relogin)
            self.assertEqual(opened.call_count, 1)
            self.assertEqual(owner._accounts['youtube']['uid'], 'old')
            self.assertEqual(page._cookies, ['old'])
            self.assertEqual(owner._platform_login_sessions['youtube']['cookies'], ['old'])
            self.assertTrue(page.guide.relogin.isVisible())
            click(page.guide.relogin)
            self.assertEqual(owner._accounts['youtube']['uid'], 'new')
            self.assertNotEqual(page._cookies, ['old'])
            self.assertEqual(page._cookies, owner._platform_login_sessions['youtube']['cookies'])
            self.assertEqual(page.read_button.text(), '重试读取订阅')
            self.assertTrue(page.guide.relogin.isVisible())
            click(page.read_button)
            self.assertEqual(opened.call_count, 2)
            self.assertEqual(page.rooms, [{'room_id': 'youtube:fixture'}])

    def test_youtube_cancel_relogin_keeps_saved_account(self):
        owner = QWidget()
        self.addCleanup(owner.close)
        owner._platform_login_sessions = {'youtube': {'cookies': ['old']}}
        owner._accounts = {'youtube': {'uid': 'old'}}
        owner._render_account = Mock()
        platform = self.platform()
        platform.kind = 'youtube'
        page = BrowserAccountDialog(platform, owner=owner, login_only=True)
        self.addCleanup(page.close)
        page.show()
        page._failed('无法解析 YouTube 登录配置，请重试或使用 OAuth 授权')
        app.processEvents()
        with patch('ddm.browser_account_worker.AccountBrowser'):
            page.guide.relogin.click()
            self.assertEqual(page._worker.saved, [])
            self.assertEqual(page.guide.step, 0)
            self.assertTrue(page.guide.relogin.isHidden())
            page.read_button.click()
            self.assertTrue(page._worker.wait(3000))
            app.processEvents()
        self.assertEqual(owner._accounts['youtube']['uid'], 'old')
        self.assertEqual(page._cookies, ['old'])
        self.assertEqual(page.read_button.text(), '确认账号')
        self.assertTrue(page.guide.relogin.isHidden())
        page._failed('网络连接失败')
        page.forget_button.click()
        self.assertTrue(page.guide.relogin.isHidden())
        self.assertEqual(page.read_button.text(), '打开浏览器登录')

    def test_youtube_trace_is_scoped_and_redacted(self):
        import json
        import requests
        from ddm.oauth_worker import OAuthLoader
        from dev.diagnose_youtube_login import install
        marker = 'private-fixture'
        with TemporaryDirectory() as folder, patch.object(BrowserAccountLoader, 'trace_factory', None), \
                patch.object(OAuthLoader, 'trace_factory', None):
            root = Path(folder)
            request_id = 'a' * 32
            install(root, request_id)
            path = root / 'work/youtube-login' / (request_id + '.jsonl')
            self.run_loader(self.platform(), cookie_records(COOKIES))
            self.assertEqual(len(path.read_text().splitlines()), 1)
            platform = self.platform()
            platform.kind = 'youtube'
            platform.browser_cookie_domains = ('youtube.com', 'google.com')
            native = Mock(login_closed=True, executable='msedge.exe', proxy='http://' + marker)
            native.__enter__ = Mock(return_value=native)
            native.__exit__ = Mock(return_value=False)
            native.cookies.side_effect = lambda: native.on_login_closed() or [
                dict(name=name, value=marker, domain='www.youtube.com', secure=True)
                for name in ('LOGIN_INFO', 'SAPISID')]

            def validate(session, cancelled):
                session.trust_env = False
                session.get('https://www.youtube.com/feed/channels?q=' + marker)
                raise LoginRequiredError('YouTube 登录状态不完整，请重新打开网页登录')

            platform.browser_account_info = validate
            with patch('ddm.browser_account_worker.AccountBrowser', return_value=native), \
                    patch.object(requests.Session, 'send', return_value=Mock(status_code=200)):
                _, identities, _, errors = self.run_loader(platform, [])
            self.assertTrue(errors)
            self.assertFalse(identities)
            platform.browser_account_info = Mock(side_effect=requests.exceptions.ProxyError(marker))
            self.run_loader(platform, cookie_records(COOKIES))
            text = path.read_text()
            for secret in (marker, 'LOGIN_INFO', 'SAPISID', 'youtube.com', 'https:', 'fixture-only'):
                self.assertNotIn(secret, text)
            rows = [json.loads(line) for line in text.splitlines()]
            first = {r['stage']: r for r in rows if r.get('attempt') == 1}
            self.assertIn('browser_closed', first)
            self.assertTrue(first['browser_result']['ready'])
            self.assertFalse(first['validate']['root_domain'])
            self.assertTrue(first['validate']['subdomain'])
            self.assertFalse(first['http_start']['same_proxy'])
            self.assertEqual(first['http_end']['status'], 200)
            self.assertEqual(first['failure']['category'], 'domain_mismatch')
            self.assertEqual(rows[-2]['category'], 'proxy')
            platform.account_info = Mock(return_value={'uid': marker})
            worker = OAuthLoader(platform, {}, {}, login_only=True)
            with patch('ddm.oauth_login.authorize', return_value={'access_token': marker}):
                worker.run()
            text = path.read_text()
            self.assertNotIn(marker, text)
            oauth = [json.loads(line) for line in text.splitlines() if json.loads(line).get('attempt') == 3]
            self.assertTrue(oauth[0]['oauth'])
            self.assertEqual([item['stage'] for item in oauth],
                             ['begin', 'account_confirmed', 'login_complete', 'worker_end'])

    def test_youtube_prefers_default_supported_browser_across_install_roots(self):
        with patch.dict(os.environ, {'PROGRAMFILES': 'one', 'PROGRAMFILES(X86)': 'two'}), \
                patch.object(Path, 'is_file', lambda p: p.as_posix() in {
                    'one/Google/Chrome/Application/chrome.exe', 'two/Microsoft/Edge/Application/msedge.exe'}):
            with patch.object(browser, 'default_https_browser', return_value='MSEdgeHTM'):
                self.assertEqual(Path(browser.find_browser(prefer_default=True)).name, 'msedge.exe')
                self.assertEqual(Path(browser.find_browser()).name, 'chrome.exe')
            for association in ('ChromeHTML', 'FirefoxURL', ''):
                with patch.object(browser, 'default_https_browser', return_value=association):
                    self.assertEqual(Path(browser.find_browser(prefer_default=True)).name, 'chrome.exe')

    def test_proxy_is_explicit_and_credentials_not_put_on_command_line(self):
        with patch.object(browser, 'getproxies', return_value={'https': 'http://127.0.0.1:1234'}):
            self.assertEqual(browser.browser_proxy(), 'http://127.0.0.1:1234')
        with patch.object(browser, 'getproxies', return_value={'https': 'http://user:secret@host:80'}):
            with self.assertRaisesRegex(RuntimeError, '本机') as error:
                browser.browser_proxy()
            self.assertNotIn('secret', str(error.exception))

    def test_cookie_roundtrip_preserves_secure_domain_and_discards_other_sites(self):
        records = cookie_records(COOKIES + [{**COOKIES[0], 'domain': '.example.com'}])
        jar = cookie_jar(records, ('twitch.tv',))
        self.assertEqual(len(jar), 1)
        cookie = next(iter(jar))
        self.assertEqual(cookie.domain, '.twitch.tv')
        self.assertTrue(cookie.secure)
        self.assertEqual(cookie.value, 'fixture-only')

    def test_youtube_resume_uses_explicit_login_signal_only_on_official_page(self):
        from PySide6.QtQml import QJSEngine
        url = 'https://www.youtube.com/'
        operation = browser.AccountBrowser(url, ('youtube.com',), threading.Event(), background=True)
        operation.socket_url = 'ws://127.0.0.1:12345/devtools/browser/fixture'
        operation._command = AsyncMock(return_value={'result': {'value': True}})
        with patch.object(browser.aiohttp, 'ClientSession') as session:
            client = session.return_value.__aenter__.return_value
            client.get = Mock(return_value=AsyncMock())
            reply = client.get.return_value.__aenter__.return_value
            reply.json = AsyncMock(return_value=[{'type': 'page', 'url': url, 'id': 'fixture'}])
            browser.asyncio.run(operation._wait_for_page())
        expression = operation._command.await_args.args[2]['expression']
        engine = QJSEngine()

        def ready(state, config, origin='https://www.youtube.com'):
            script = (f'var location = {{origin:"{origin}", hostname:"{origin.split("//")[1]}"}};'
                      f'var document = {{readyState:"{state}"}}; var window = {{ytcfg:{config}}};')
            result = engine.evaluate(script + expression)
            self.assertFalse(result.isError(), result.toString())
            return result.toBool()

        signed_in = '{get:function(key){return key === "LOGGED_IN";}}'
        self.assertTrue(ready('loading', signed_in))
        self.assertTrue(ready('interactive', signed_in))
        for config in ('undefined', '{}', '{get:function(){return false;}}', '{get:function(){return "true";}}'):
            self.assertFalse(ready('interactive', config))
            self.assertTrue(ready('complete', config))
        for origin in ('http://www.youtube.com', 'https://accounts.google.com', 'https://www.youtube.com.example'):
            self.assertFalse(ready('complete', signed_in, origin))

    def test_background_page_timeout_and_cancellation_do_not_read_cookies(self):
        stop = threading.Event()
        operation = browser.AccountBrowser('https://www.youtube.com/', ('youtube.com',), stop, background=True)
        operation.socket_url = 'ws://127.0.0.1:12345/devtools/browser/fixture'
        operation._command = AsyncMock()
        with patch.object(browser, 'time') as clock:
            clock.monotonic.side_effect = [0, 13, 14]
            with self.assertRaisesRegex(RuntimeError, '后台未能确认网页状态'):
                browser.asyncio.run(operation._wait_for_page())
            stop.set()
            browser.asyncio.run(operation._wait_for_page())
            self.assertEqual(operation.cookies(), [])
        operation._command.assert_not_awaited()

    def test_browser_uses_fresh_profile_proxy_and_closes_only_its_process(self):
        process = Mock()
        process.poll.side_effect = [0, None, None, None]
        def spawn(args, **_kwargs):
            profile = next(arg.split('=', 1)[1] for arg in args if arg.startswith('--user-data-dir='))
            Path(profile, 'DevToolsActivePort').write_text('12345\n/devtools/browser/fixture\n', encoding='utf-8')
            return process
        operation = browser.AccountBrowser('https://www.twitch.tv/login', ('twitch.tv',), threading.Event())
        operation._command = AsyncMock(return_value={})
        with patch.object(browser, 'find_browser', return_value='fixture-browser.exe'), \
                patch.object(browser, 'browser_proxy', return_value='http://127.0.0.1:1234'), \
                patch.object(browser.subprocess, 'Popen', side_effect=spawn) as launched:
            with operation:
                directory = operation.directory.name
                self.assertTrue(Path(directory).is_dir())
                self.assertEqual(operation.cookies(), [])
                self.assertEqual(operation.socket_url, 'ws://127.0.0.1:12345/devtools/browser/fixture')
        args = launched.call_args.args[0]
        self.assertIn('--proxy-server=http://127.0.0.1:1234', args)
        self.assertIn('--remote-debugging-address=127.0.0.1', args)
        first_args = launched.call_args_list[0].args[0]
        self.assertFalse(any(arg.startswith('--remote-debugging') for arg in first_args))
        self.assertNotIn('--profile-directory=Default', args)
        self.assertFalse(Path(directory).exists())
        self.assertEqual([call.args[0] for call in operation._command.await_args_list],
                         ['Storage.getCookies', 'Browser.close'])
        process.terminate.assert_not_called()

    def run_loader(self, platform, saved, *, login_only=False):
        loader = BrowserAccountLoader(platform, saved, login_only=login_only)
        identity, loaded, failed = [], [], []
        loader.identity.connect(lambda *args: identity.append(args))
        loader.loaded.connect(loaded.append)
        loader.failed.connect(failed.append)
        loader.run()
        return loader, identity, loaded, failed

    def test_saved_session_loads_follows_without_browser(self):
        platform = self.platform()
        with patch('ddm.browser_account_worker.AccountBrowser', side_effect=AssertionError('Unexpected browser')):
            _worker, identity, loaded, failed = self.run_loader(platform, cookie_records(COOKIES))
        self.assertFalse(failed)
        self.assertFalse(_worker.fresh_login)
        self.assertEqual(identity[0][0]['uid'], '123')
        self.assertEqual(loaded[0][0]['room_id'], 'twitch:fixture')

    def test_youtube_signin_redirect_does_not_open_a_window(self):
        platform = self.platform()
        platform.kind = 'youtube'
        platform.browser_account_info.side_effect = LoginRequiredError('signed out')
        with patch('ddm.browser_account_worker.AccountBrowser', side_effect=AssertionError('Unexpected browser')) as opened:
            _, identity, loaded, failed = self.run_loader(platform, ['saved'])
        opened.assert_not_called()
        self.assertFalse(identity or loaded)
        self.assertIn('重新网页登录', failed[0])

    def test_youtube_google_redirect_is_distinct_from_an_unparseable_page(self):
        from ddm.youtube_browser import check_signin_redirect
        response = Mock(status_code=200, url='https://www.youtube.com/feed/channels')
        check_signin_redirect(response)
        response.close.assert_not_called()
        response.url = 'https://accounts.google.com/v3/signin/identifier'
        with self.assertRaisesRegex(LoginRequiredError, '重新网页登录'):
            check_signin_redirect(response)
        response.close.assert_called_once()

    def test_youtube_profile_is_private_to_its_store_and_locked_while_active(self):
        from ddm.youtube_browser import create_profile, lock_profile, profile_path
        with TemporaryDirectory() as root:
            store = AccountStore('youtube', root)
            profile = create_profile(Path(root), 'chrome.exe')
            sibling = create_profile(Path(root), 'chrome.exe')
            self.assertIsNone(profile_path(Path(root), '../' + profile.name))
            store.save(['fixture'], {'uid': 'first'}, youtube_profile=profile)
            lock = lock_profile(profile)
            try:
                with self.assertRaises(OSError):
                    store.clear()
                self.assertTrue(store.path.exists())
            finally:
                lock.unlock()
            store.clear()
            self.assertFalse(profile.exists())
            self.assertTrue(sibling.exists())

    def test_youtube_saved_browser_reuse_and_cleanup(self):
        platform = self.platform()
        platform.kind = 'youtube'
        platform.browser_cookie_domains = ('youtube.com',)
        current = [dict(COOKIES[0], name=name, domain='.youtube.com') for name in ('LOGIN_INFO', 'SAPISID')]
        with TemporaryDirectory() as root, patch.dict(os.environ, DDM_NO_SAVE='0'), \
                patch('ddm.browser_account_dialog.AccountStore', return_value=AccountStore('youtube', root)), \
                patch('ddm.browser_account_worker.find_browser', return_value='msedge.exe'), \
                patch('ddm.browser_account_worker.AccountBrowser') as opened:
            store = AccountStore('youtube', root)
            native = opened.return_value.__enter__.return_value
            native.cookies.return_value = current
            native.executable = 'msedge.exe'

            def attempt(*, fresh=False, remember=True):
                page = BrowserAccountDialog(platform, login_only=True)
                self.addCleanup(page.close)
                page.remember.setChecked(remember)
                page._read(fresh_login=fresh)
                self.assertTrue(page._worker.wait(4000))
                app.processEvents()
                return page

            attempt()
            original = store.load()
            profile, uid = store.youtube_profile(original)
            self.assertEqual(uid, '123')
            self.assertTrue(profile.is_dir())
            self.assertFalse(opened.call_args.kwargs.get('background'))
            current[0]['value'] = 'updated'
            attempt()
            self.assertTrue(opened.call_args.kwargs['background'])
            self.assertEqual(opened.call_args.kwargs['profile'], profile)
            self.assertNotEqual(store.load(), original)
            self.assertEqual(store.youtube_profile(original), (None, None))
            platform.browser_account_info.return_value = {'uid': 'different'}
            mismatch = attempt()
            self.assertIn('账号不一致', mismatch.status.text())
            self.assertEqual(store.load_account()['uid'], '123')
            with patch.object(AccountStore, 'save', side_effect=OSError):
                attempt(fresh=True)
            self.assertEqual([p for p in Path(root).iterdir() if p.is_dir()], [profile])
            attempt(fresh=True)
            self.assertFalse(profile.exists())
            next_profile, _ = store.youtube_profile(store.load())
            self.assertTrue(next_profile.is_dir())
            attempt(remember=False)
            self.assertFalse(next_profile.exists())
            self.assertFalse(store.path.exists())
            attempt(remember=False)
            self.assertFalse(list(Path(root).iterdir()))
            page = attempt()
            page._forget()
            self.assertFalse(list(Path(root).iterdir()))
            attempt()
            store.save([], {'uid': 'oauth'}, auth={'access_token': 'fixture'})
            self.assertFalse([p for p in Path(root).iterdir() if p.is_dir()])

    def test_existing_oauth_session_keeps_its_original_flow(self):
        owner = SimpleNamespace(_platform_login_sessions={'twitch': {'auth': {'access_token': 'fixture'}}})
        self.assertFalse(prefer_browser_login(self.platform(), owner))
        owner._platform_login_sessions = {'twitch': {'cookies': cookie_records(COOKIES)}}
        self.assertTrue(prefer_browser_login(self.platform(), owner))

    def test_first_login_needs_no_oauth_configuration(self):
        native = Mock()
        native.__enter__ = Mock(return_value=native)
        native.__exit__ = Mock()
        native.cookies.return_value = COOKIES
        with patch('ddm.browser_account_worker.AccountBrowser', return_value=native):
            _worker, identity, loaded, failed = self.run_loader(self.platform(), [], login_only=True)
        self.assertFalse(failed)
        self.assertTrue(_worker.fresh_login)
        self.assertTrue(identity and loaded == [[]])
        native.__exit__.assert_called_once()

    def test_configured_client_only_selects_oauth_by_default_for_twitch(self):
        owner = SimpleNamespace(_platform_login_sessions={}, _accounts={})
        with TemporaryDirectory() as root, patch.dict(os.environ, {'DDM_NO_SAVE': '0'}), \
                patch('ddm.browser_account_dialog.AccountStore',
                      side_effect=lambda kind: AccountStore(kind, root=root)):
            for kind in ('youtube', 'twitch'):
                platform = self.platform()
                platform.kind = kind
                platform.oauth_provider = kind
                self.assertTrue(prefer_browser_login(platform, owner))
                AccountStore(kind + '_oauth_client', root=root).save([], {'client_id': 'fixture'})
                self.assertEqual(prefer_browser_login(platform, owner), kind == 'youtube')
                owner._platform_login_sessions[kind] = {'cookies': cookie_records(COOKIES)}
                self.assertTrue(prefer_browser_login(platform, owner))
                owner._platform_login_sessions.clear()
                AccountStore(kind + '_oauth_client', root=root).path.write_bytes(b'invalid-fixture')
                self.assertTrue(prefer_browser_login(platform, owner))

    def test_youtube_config_is_not_an_account_and_expiry_requires_login(self):
        from ddm.account_dialog import AccountPlatformDialog
        from ddm.account_widgets import AccountRow
        owner = QWidget()
        self.addCleanup(owner.close)
        owner._accounts, owner._platform_login_sessions = {}, {}
        owner._closing, owner._follow_loader = False, None
        owner.plugins = SimpleNamespace(_platform_owner={'youtube': 'youtube_live'})
        owner._clear_platform_account = Mock()
        platform = self.platform()
        platform.kind = platform.oauth_provider = 'youtube'
        platform.label = 'YouTube'
        store = Mock()
        store.load_account.return_value = {'client_id': 'fixture.apps.googleusercontent.com'}
        store.load.return_value = []
        store.load_auth.return_value = {}
        with patch.dict(os.environ, DDM_NO_SAVE='0'), patch('ddm.browser_account_dialog.AccountStore', return_value=store), \
                patch('ddm.oauth_login.AccountStore', return_value=store), patch.object(BrowserAccountDialog, '_read') as read:
            def open_page(**options):
                dialog = AccountPlatformDialog(owner, {'YouTube': platform}, platform_kind='youtube', **options)
                self.addCleanup(dialog.close)
                return dialog.page

            for importing in (False, True):
                page = open_page(import_follows=importing)
                self.assertIsInstance(page, BrowserAccountDialog)
                self.assertEqual(page.guide.step, 0)
                self.assertFalse(page.oauth_button.isHidden())
            owner._accounts['youtube'] = {'uid': '123', 'uname': 'Fixture'}
            owner._platform_login_sessions['youtube'] = {'auth': {'access_token': 'fixture'}}
            self.assertEqual(open_page().findChild(AccountRow).uname, 'Fixture')
            self.assertFalse(prefer_browser_login(platform, owner))
            self.assertIsInstance(open_page(reauthenticate=True), BrowserAccountDialog)
            owner._accounts['youtube']['_login_expired'] = True
            for importing in (False, True):
                page = open_page(import_follows=importing)
                self.assertIsInstance(page, BrowserAccountDialog)
                self.assertEqual(page.guide.step, 0)
            read.assert_not_called()
            store.clear.assert_not_called()

    def test_offline_login_selection_does_not_read_client_configuration(self):
        platform = self.platform()
        platform.oauth_provider = 'twitch'
        with patch('ddm.browser_account_dialog.AccountStore', side_effect=AssertionError('Real client read')):
            self.assertTrue(prefer_browser_login(platform, SimpleNamespace()))

    def test_network_failure_does_not_discard_saved_session_or_open_browser(self):
        platform = self.platform()
        platform.browser_account_info.side_effect = RuntimeError('Fixture network error')
        with patch('ddm.browser_account_worker.AccountBrowser', side_effect=AssertionError('Unexpected browser')):
            _worker, identity, loaded, failed = self.run_loader(platform, cookie_records(COOKIES))
        self.assertFalse(identity or loaded)
        self.assertEqual(failed, ['Fixture network error'])

    def test_rejected_session_reopens_browser_and_cancel_discards_late_identity(self):
        platform = self.platform()
        platform.browser_account_info.side_effect = LoginRequiredError('expired')
        loader = BrowserAccountLoader(platform, cookie_records(COOKIES))
        native = Mock()
        def opened():
            loader.cancel()
            return native
        native.__enter__ = Mock(side_effect=opened)
        native.__exit__ = Mock()
        identity, loaded = [], []
        loader.identity.connect(lambda *args: identity.append(args))
        loader.loaded.connect(loaded.append)
        with patch('ddm.browser_account_worker.AccountBrowser', return_value=native):
            loader.run()
        self.assertFalse(identity or loaded)
        platform.browser_follow_rooms.assert_not_called()
        native.__exit__.assert_called_once()

    def test_dialog_cancelled_results_do_not_change_owner_and_logout_is_separate(self):
        owner = QWidget()
        owner._accounts = {'youtube': {'uid': 'keep'}}
        owner._platform_login_sessions = {'youtube': {'cookies': []}}
        owner._render_account = Mock()
        page = BrowserAccountDialog(self.platform(), owner=owner)
        try:
            page._read_cancelled = True
            page._identity({'uid': 'late'}, ['fixture'])
            self.assertNotIn('twitch', owner._accounts)
            page._read_cancelled = False
            page._identity({'uid': '123'}, cookie_records(COOKIES))
            self.assertEqual(owner._accounts['twitch']['uid'], '123')
            self.assertNotIn('auth', owner._platform_login_sessions['twitch'])
            page._forget()
            self.assertEqual(page._cookies, [])
            self.assertNotIn('twitch', owner._accounts)
            self.assertEqual(owner._accounts['youtube'], {'uid': 'keep'})
        finally:
            page.deleteLater()
            owner.deleteLater()

    def test_remembered_session_is_encrypted_and_restores_without_oauth_client(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, DDM_NO_SAVE='0'), \
                patch('ddm.browser_account_dialog.AccountStore',
                      side_effect=lambda kind: AccountStore(kind, root=directory)):
            page = BrowserAccountDialog(self.platform())
            try:
                records = cookie_records(COOKIES)
                page._identity({'uid': '123', 'uname': 'Fixture'}, records)
                stored = AccountStore('twitch', root=directory)
                self.assertNotIn(b'fixture-only', stored.path.read_bytes())
                self.assertEqual(stored.load(), records)
                restored = BrowserAccountDialog(self.platform())
                self.assertEqual(restored._cookies, records)
                restored.deleteLater()
            finally:
                page.deleteLater()

    def test_platform_menu_login_import_and_reread_use_native_list(self):
        from ddm.account_dialog import AccountPlatformDialog
        from ddm.dialogs import FollowImportDialog
        owner = QWidget()
        owner._accounts, owner._platform_login_sessions = {}, {}
        owner._closing, owner._follow_loader = False, None
        owner.plugins = SimpleNamespace(_platform_owner={'twitch': 'global_live'})
        owner.sidebar = SimpleNamespace(rooms=lambda: [], folder_state=lambda: {}, create_folder=Mock())
        owner._render_account, owner._start_avatar_loader, owner._wait_background = Mock(), Mock(), Mock()
        owner._clear_platform_account = Mock()
        platform = self.platform()
        platform.label, platform.oauth_provider = 'Twitch', 'twitch'
        platform.browser_follow_rooms.return_value = [
            {'room_id': 'twitch:fixture', 'platform': 'twitch', 'uname': 'Fixture', 'live': False}]
        dialog = AccountPlatformDialog(owner, {'Twitch': platform}, import_follows=True, platform_kind='twitch')
        native = Mock()
        native.__enter__ = Mock(return_value=native)
        native.__exit__ = Mock()
        native.cookies.return_value = COOKIES
        def wait_for_list():
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                app.processEvents()
                if isinstance(dialog.page, FollowImportDialog) and owner._follow_loader is None:
                    return
                time.sleep(.01)
            self.fail('Native login did not return to the follow-selection list')
        try:
            self.assertIsInstance(dialog.page, BrowserAccountDialog)
            with patch('ddm.browser_account_worker.AccountBrowser', return_value=native) as launched:
                dialog.page._read()
                wait_for_list()
                self.assertEqual([room['room_id'] for room in dialog.page.rooms], ['twitch:fixture'])
                self.assertEqual(dialog.import_bar.account.uname, owner._accounts['twitch']['uname'])
                platform.browser_follow_rooms.return_value = [
                    {'room_id': 'twitch:newfixture', 'platform': 'twitch', 'uname': 'New fixture', 'live': False}]
                dialog.import_bar.refresh.click()
                wait_for_list()
                self.assertEqual(launched.call_count, 1)
                self.assertEqual(platform.browser_follow_rooms.call_count, 2)
                self.assertEqual([room['room_id'] for room in dialog.page.rooms], ['twitch:newfixture'])
        finally:
            dialog.reject()
            dialog.deleteLater()
            owner.deleteLater()


if __name__ == '__main__':
    app = QApplication.instance() or QApplication([])
    unittest.main()
