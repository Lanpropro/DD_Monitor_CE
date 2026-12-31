"""Isolated Chrome/Edge processes for explicit login and remembered sessions."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import getproxies

import aiohttp


def default_https_browser():
    if os.name != 'nt':
        return ''
    import winreg
    key = r'Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice'
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as choice:
            return winreg.QueryValueEx(choice, 'ProgId')[0]
    except OSError:
        return ''


def find_browser(*, prefer_default=False, required=None):
    candidates = []
    for base in (os.environ.get('PROGRAMFILES', r'C:\Program Files'),
                 os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)'),
                 os.environ.get('LOCALAPPDATA', '')):
        if not base:
            continue
        for relative in ('Google/Chrome/Application/chrome.exe', 'Microsoft/Edge/Application/msedge.exe'):
            path = Path(base) / relative
            if path.is_file() and (not required or path.stem.lower() == required):
                candidates.append(path)
    if candidates:
        if prefer_default:
            prog_id = default_https_browser().lower()
            preferred = {'msedgehtm': 'msedge.exe', 'chromehtml': 'chrome.exe'}.get(prog_id.split('.')[0])
            for path in candidates:
                if path.name == preferred:
                    return str(path)
        return str(candidates[0])
    raise RuntimeError('未找到 Chrome 或 Edge，请安装其中一个浏览器，或使用 OAuth 授权')


def browser_proxy():
    proxies = getproxies()
    endpoint = proxies.get('https') or proxies.get('all') or proxies.get('http')
    if not endpoint:
        return None
    parts = urlsplit(endpoint if '://' in endpoint else 'http://' + endpoint)
    if parts.scheme not in ('http', 'https', 'socks5') or not parts.hostname or parts.username or parts.password:
        raise RuntimeError('当前代理地址不支持浏览器登录，请使用本机 HTTP/SOCKS5 代理入口')
    return parts.geturl()


class AccountBrowser:
    def __init__(self, url, domains, cancelled, *, profile=None, background=False):
        self.url, self.domains, self.cancelled = url, tuple(domains), cancelled
        self.profile, self.background = profile, background
        self.profile_lock = None
        self.directory = None
        self.process = None
        self.socket_url = ''
        self.login_closed = False
        self.on_login_closed = None

    def __enter__(self):
        self.executable = find_browser(prefer_default=urlsplit(self.url).hostname == 'www.youtube.com',
                                       required=self.profile.name.split('-')[1] if self.profile else None)
        self.proxy = browser_proxy()
        if self.profile is None:
            self.directory = tempfile.TemporaryDirectory(prefix='ddm-account-')
        else:
            from .youtube_browser import lock_profile
            try:
                self.profile_lock = lock_profile(self.profile)
            except OSError:
                raise RuntimeError('专用浏览器正在使用中，请稍后重试') from None
        try:
            self.login_closed = self.background
            self._launch(headless=self.background)
            if self.background and not self.cancelled.is_set():
                asyncio.run(self._wait_for_page())
            return self
        except Exception:
            self.__exit__(None, None, None)
            raise

    def _launch(self, *, headless):
        directory = self.profile or Path(self.directory.name)
        args = [self.executable, '--user-data-dir=' + str(directory),
                '--no-first-run', '--no-default-browser-check', '--disable-sync', '--disable-background-mode']
        if self.profile:
            args.extend(['--disable-extensions', '--disk-cache-size=10485760'])
        if self.proxy:
            # The built-in proxy changes process environment, rather than system browser settings.
            args.extend(['--proxy-server=' + self.proxy, '--proxy-bypass-list=localhost;127.0.0.1;[::1]'])
        if headless:
            active = directory / 'DevToolsActivePort'
            active.unlink(missing_ok=True)
            args.extend(['--headless=new', '--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1',
                         self.url if self.background else 'about:blank'])
        else:
            # User login happens in a normal browser. Read the dedicated profile only after it closes.
            args.extend(['--new-window', self.url])
        self.process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if headless:
            deadline = time.monotonic() + 15
            while not self.cancelled.wait(.1):
                if self.process.poll() is not None:
                    raise RuntimeError('独立登录窗口未能启动，请重试或使用 OAuth 授权')
                if active.is_file():
                    lines = active.read_text(encoding='utf-8').splitlines()
                    if (len(lines) >= 2 and lines[0].isdigit() and 0 < int(lines[0]) < 65536
                            and lines[1].startswith('/devtools/browser/')):
                        self.socket_url = f'ws://127.0.0.1:{lines[0]}{lines[1]}'
                        return
                if time.monotonic() >= deadline:
                    raise RuntimeError('登录窗口启动超时，请重试或使用 OAuth 授权')

    async def _wait_for_page(self):
        port = urlsplit(self.socket_url).port
        host = urlsplit(self.url).hostname
        if host == 'www.youtube.com':
            from .youtube_browser import RESUME_READY
            ready = RESUME_READY
        else:
            ready = f'location.hostname === {json.dumps(host)} && document.readyState === "complete"'
        deadline = time.monotonic() + 12
        async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=3)) as client:
            while not self.cancelled.is_set() and time.monotonic() < deadline:
                async with client.get(f'http://127.0.0.1:{port}/json/list', allow_redirects=False) as reply:
                    pages = await reply.json()
                for page in pages:
                    if page.get('type') != 'page' or urlsplit(page['url']).hostname != host:
                        continue
                    socket = f'ws://127.0.0.1:{port}/devtools/page/{page["id"]}'
                    result = await self._command('Runtime.evaluate', socket, {'expression': ready})
                    if result.get('result', {}).get('value') is True:
                        return
                await asyncio.sleep(.25)
        if not self.cancelled.is_set():
            raise RuntimeError('后台未能确认网页状态，请重试或选择「重新网页登录」')

    async def _command(self, method, socket_url=None, params=None):
        # This control connection must remain local, even when HTTP(S)_PROXY is enabled.
        async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=3)) as client:
            async with client.ws_connect(socket_url or self.socket_url, max_msg_size=4 * 1024 * 1024) as socket:
                await socket.send_json({'id': 1, 'method': method, 'params': params or {}})
                async for message in socket:
                    if message.type == aiohttp.WSMsgType.TEXT:
                        data = json.loads(message.data)
                        if data.get('id') == 1:
                            if data.get('error'):
                                raise RuntimeError('无法读取本次登录窗口，请重试或使用 OAuth 授权')
                            return data.get('result', {})
                    elif message.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        break
        raise RuntimeError('登录窗口已关闭，请重新打开并完成登录')

    def cookies(self):
        if self.cancelled.is_set():
            return []
        if not self.login_closed:
            if self.process.poll() is None:
                return []
            self.login_closed = True
            if self.on_login_closed:
                self.on_login_closed()
            self._launch(headless=True)
        if self.cancelled.is_set():
            return []
        if self.process.poll() is not None:
            raise RuntimeError('登录窗口已关闭，请重新打开并完成登录')
        data = asyncio.run(self._command('Storage.getCookies'))
        return [cookie for cookie in data.get('cookies', []) if
                any(cookie.get('domain', '').lstrip('.') == domain or
                    cookie.get('domain', '').lstrip('.').endswith('.' + domain) for domain in self.domains)
                and (cookie.get('expires', -1) <= 0 or cookie['expires'] > time.time())]

    def __exit__(self, *_args):
        try:
            self._close()
        finally:
            if self.profile_lock:
                self.profile_lock.unlock()

    def _close(self):
        if self.process is not None and self.process.poll() is None:
            if self.socket_url:
                try:
                    asyncio.run(self._command('Browser.close'))
                except (RuntimeError, OSError, TimeoutError, aiohttp.ClientError):
                    pass
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/PID', str(self.process.pid), '/T', '/F'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)
                else:
                    self.process.terminate()
                try:
                    self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=3)
        if self.directory is not None:
            self.directory.cleanup()
