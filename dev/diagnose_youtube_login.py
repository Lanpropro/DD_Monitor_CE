"""One source run only. Never serialize browser data, request data or exceptions."""
from itertools import count
import json
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

import requests


def install(root, request_id):
    from ddm.browser_account_worker import BrowserAccountLoader
    from ddm.oauth_worker import OAuthLoader

    if not isinstance(request_id, str) or len(request_id) != 32 or not all(c in '0123456789abcdef' for c in request_id):
        raise RuntimeError('Invalid diagnostic request ID')
    folder = root / 'work' / 'youtube-login'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (request_id + '.jsonl')
    with path.open('x', encoding='utf-8') as output:
        output.write('{"stage":"armed"}\n')
    attempts = count(1)
    deadline = monotonic() + 1800

    def start(worker, session):
        if worker.platform.kind != 'youtube' or monotonic() > deadline:
            return None
        number = next(attempts)
        if number > 10:
            return None
        trace = LoginTrace(path, number)
        trace.start(session, isinstance(worker, OAuthLoader), worker.login_only, bool(worker.saved))
        return trace

    BrowserAccountLoader.trace_factory = OAuthLoader.trace_factory = start


class LoginTrace:
    def __init__(self, path: Path, attempt):
        self.path = path
        self.attempt = attempt
        self.started = monotonic()
        self.remaining = 120
        self.browser_proxy = None
        self.opened = False

    def mark(self, stage, **flags):
        if self.remaining <= 0:
            return
        self.remaining -= 1
        row = dict(attempt=self.attempt, ms=round((monotonic() - self.started) * 1000), stage=stage, **flags)
        try:
            with self.path.open('a', encoding='utf-8') as output:
                output.write(json.dumps(row) + '\n')
        except OSError:
            self.remaining = 0

    def start(self, session, oauth, login_only, saved):
        self.mark('begin', oauth=oauth, login_only=login_only, saved=saved)
        # Observe only the session created for this one login. No extra requests.
        send = session.send

        def timed_send(request, **kwargs):
            url = urlsplit(request.url)
            endpoint = {
                ('www.youtube.com', '/feed/channels'): 'channels',
                ('www.youtube.com', '/youtubei/v1/account/account_menu'): 'account_menu',
                ('www.youtube.com', '/youtubei/v1/browse'): 'subscriptions',
                ('oauth2.googleapis.com', '/token'): 'oauth_token',
            }.get((url.hostname, url.path), 'other')
            proxy = requests.utils.select_proxy(request.url, kwargs.get('proxies') or {})
            self.mark('http_start', endpoint=endpoint, proxy=bool(proxy),
                      same_proxy=(proxy or None) == self.browser_proxy if self.opened else None)
            response = send(request, **kwargs)
            self.mark('http_end', endpoint=endpoint, status=response.status_code)
            return response

        session.send = timed_send

    def finish(self, session, cancelled):
        del session.send
        self.browser_proxy = None
        self.mark('cancelled' if cancelled else 'worker_end')

    def browser(self, browser):
        self.opened = True
        self.browser_proxy = browser.proxy or None
        self.mark('browser_open', edge=Path(browser.executable).name.lower() == 'msedge.exe',
                  proxy=bool(self.browser_proxy))

    def eligibility(self, ready, has_login, has_session):
        self.mark('browser_result', ready=ready, login_marker=has_login, session_marker=has_session)

    def validation(self, jar):
        domains = {item.domain.lstrip('.').lower() for item in jar
                   if item.name in ('SAPISID', '__Secure-3PAPISID') and not item.is_expired()}
        self.mark('validate', root_domain='youtube.com' in domains,
                  subdomain=any(name.endswith('.youtube.com') for name in domains))

    def failure(self, error):
        from ddm.plugins import LoginRequiredError
        for kind, label in ((requests.exceptions.ProxyError, 'proxy'), (requests.exceptions.SSLError, 'tls'),
                            (requests.Timeout, 'timeout'), (requests.ConnectionError, 'connection'),
                            (requests.HTTPError, 'http'), (LoginRequiredError, 'identity_rejected'),
                            (ValueError, 'parse'), (OSError, 'io'), (RuntimeError, 'platform')):
            if isinstance(error, kind):
                break
        else:
            label = 'other'
        # Only fixed labels can enter the log, even if the website provides the error.
        known = {
            '请先在 YouTube 官方页面完成登录': 'website_signed_out',
            'YouTube 登录状态不完整，请重新打开网页登录': 'domain_mismatch',
            '未确认 YouTube 登录身份，请在官方页面完成登录': 'account_menu_missing',
            'YouTube 未返回稳定账号身份，可使用 OAuth 授权': 'identity_missing',
            '窗口已关闭，但未读取到完整登录状态，请重新打开并完成登录': 'missing_markers',
            '网页登录等待超时，请重新打开登录窗口': 'browser_timeout',
        }
        cause = error.__context__ if isinstance(error.__context__, LoginRequiredError) else error
        if isinstance(cause, RuntimeError) and len(cause.args) == 1 and type(cause.args[0]) is str:
            label = known.get(cause.args[0], label)
        self.mark('failure', category=label)
