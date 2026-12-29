"""Admission and cooldown for the host's Bilibili API requests."""
import asyncio
from concurrent.futures import Future
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
import logging
import math
from threading import Lock
import time
from urllib.parse import urlsplit

import requests


@dataclass(frozen=True)
class Verification:
    group: str
    endpoint: str
    started: str


class RequestPaused(requests.RequestException):
    def __init__(self, reason: str, remaining: float = 0, *, verification: Verification | None = None):
        self.reason = reason
        self.remaining = max(0.0, remaining)
        self.verification = verification
        if verification:
            message = "B 站要求完成网页验证，请在官网验证后点击侧栏刷新"
        else:
            message = f"B 站限制请求（{reason}），约 {max(1, math.ceil(remaining))} 秒后重试"
        super().__init__(message)


@dataclass
class Cooldown:
    reason: str
    until: float
    probing: bool = False
    preparing: bool = False


def _retry_after(headers):
    value = (headers or {}).get("Retry-After")
    if not isinstance(value, str):
        return None
    try:
        seconds = float(int(value))
    except OverflowError:
        return None
    except ValueError:
        try:
            seconds = parsedate_to_datetime(value).timestamp() - time.time()
        except (TypeError, ValueError, OverflowError, OSError):
            return None
    return max(0.0, seconds)


class RequestPolicy:
    def __init__(self, max_concurrent=12):
        self._limit = max_concurrent
        self._active = 0
        self._lock = Lock()
        self._cooldowns: dict[str, Cooldown] = {}
        self._verification: Verification | None = None
        self._voucher = ""
        self._shared: dict[tuple, Future] = {}

    def _check(self, group):
        if self._verification:
            raise RequestPaused("验证", verification=self._verification)
        cooldown = self._cooldowns.get(group)
        if cooldown:
            remaining = cooldown.until - time.monotonic()
            if remaining > 0 or cooldown.probing:
                raise RequestPaused(cooldown.reason, remaining)
        return cooldown

    def check(self, group):
        """Check before an operation that prepares several API requests."""
        with self._lock:
            self._check(group)

    @contextmanager
    def prepare(self, group):
        """Only one recovering operation may load prerequisites before its probe."""
        with self._lock:
            cooldown = self._check(group)
            if cooldown:
                if cooldown.preparing:
                    raise RequestPaused(cooldown.reason)
                cooldown.preparing = True
        try:
            yield
        finally:
            if cooldown:
                with self._lock:
                    cooldown.preparing = False

    def _admit(self, group):
        with self._lock:
            cooldown = self._check(group)
            if self._active >= self._limit:
                return None
            self._active += 1
            if cooldown:
                cooldown.probing = True
            return (cooldown,)

    def _finish(self, group, ticket, replied):
        probe, = ticket
        with self._lock:
            self._active -= 1
            if probe is not None and self._cooldowns.get(group) is probe:
                if replied:
                    del self._cooldowns[group]
                else:
                    probe.probing = False
                    probe.until = time.monotonic() + 5

    @contextmanager
    def slot(self, group):
        while (ticket := self._admit(group)) is None:
            time.sleep(0.025)
        replied = False
        try:
            yield
            replied = True
        finally:
            self._finish(group, ticket, replied)

    @asynccontextmanager
    async def async_slot(self, group):
        while (ticket := self._admit(group)) is None:
            await asyncio.sleep(0.025)
        replied = False
        try:
            yield
            replied = True
        finally:
            self._finish(group, ticket, replied)

    def inspect(self, group, status=None, headers=None, payload=None, *, url=""):
        payload = payload if isinstance(payload, dict) else {}
        data = payload.get("data")
        challenge = payload.get("v_voucher") or (isinstance(data, dict) and data.get("v_voucher"))
        code = payload.get("code")
        if challenge:
            with self._lock:
                if self._verification:
                    raise RequestPaused("验证", verification=self._verification)
                # Keep the ticket out of exception objects, diagnostics and URLs.
                self._voucher = challenge if isinstance(challenge, str) else ""
                verification = self._verification = Verification(
                    group, urlsplit(url).path or group, datetime.now().isoformat(timespec="seconds"))
            logging.getLogger(__name__).warning(
                "[B站网页验证] 首次触发时间=%s 分组=%s 接口=%s",
                verification.started, verification.group, verification.endpoint)
            raise RequestPaused("验证", verification=verification)
        if status in (412, 429):
            reason = f"HTTP {status}"
        elif code in (-412, -352, -509):
            reason = str(code)
        else:
            return
        retry_after = _retry_after(headers)
        delay = 60 if retry_after is None else max(1, retry_after)
        with self._lock:
            until = time.monotonic() + delay
            previous = self._cooldowns.get(group)
            if previous:
                until = max(previous.until, until)
            self._cooldowns[group] = Cooldown(reason, until)
        raise RequestPaused(reason, until - time.monotonic())

    def verification_required(self):
        with self._lock:
            return self._verification is not None

    def voucher_for(self, expected):
        with self._lock:
            return self._voucher if expected is self._verification else ""

    def forget_voucher(self):
        with self._lock:
            self._voucher = ""

    def resume_verified(self, expected=None):
        with self._lock:
            # A dialog may still show a previous challenge after a sidebar refresh.
            if expected is not None and self._verification is not expected:
                return False
            self._verification = None
            self._voucher = ""
            return True

    def share(self, key, fetch):
        """Join an identical in-flight lookup. Completed credentials are never cached here."""
        with self._lock:
            existing = self._shared.get(key)
            if existing is None:
                self._shared[key] = result = Future()
        if existing is not None:
            return existing.result()
        try:
            value = fetch()
            result.set_result(value)
            return value
        except BaseException as error:
            result.set_exception(error)
            raise
        finally:
            with self._lock:
                del self._shared[key]


policy = RequestPolicy()


def request_json(group, send, url, **kwargs):
    with policy.slot(group):
        response = send(url, **kwargs)
        status = getattr(response, "status_code", None)
        headers = getattr(response, "headers", None)
        http_error = isinstance(status, int) and status >= 400
        try:
            payload = response.json()
        except ValueError:
            policy.inspect(group, status, headers)
            if http_error:
                response.raise_for_status()
            raise
        policy.inspect(group, status, headers, payload, url=url)
        if http_error:
            response.raise_for_status()
        return payload
