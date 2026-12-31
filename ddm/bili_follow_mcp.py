"""Read-only Bilibili preview owned by the requesting host, with aggregate diagnostics only."""
import math
import time
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication

from . import bili
from .account_dialog import AccountPlatformDialog


class _Preview(AccountPlatformDialog):
    read_only_preview = True

    def _load_bili(self, **kwargs):
        super()._load_bili(**kwargs)
        # The normal dialog releases its checkpoint when the results page is built.
        self.read = self._bili_read

    def _update_platform_labels(self):
        super()._update_platform_labels()
        self.import_bar.refresh.hide()

    def _set_page(self, page):
        super()._set_page(page)
        if self.kind == 'bilibili':
            page.folder_controls.hide()
            page.import_button.hide()
        else:
            page.setEnabled(False)

    def _bili_needs_login(self):
        super()._bili_needs_login()
        self.retry_button.hide()

    def summary(self):
        read = self.read
        seconds = max(0, math.ceil(read.retry_until - time.monotonic()))
        if self._bili_loader is not None:
            status = 'cooldown' if seconds else 'loading'
        elif self._bili_login_expired:
            status = 'login_required'
        elif self._bili_verification is not None:
            status = 'verification'
        elif self._pending_rooms is None:
            status = 'failed'
        elif read.partial:
            status = 'cooldown' if seconds else 'failed'
        else:
            page = self._follow_pages.get('bilibili')
            status = 'loading' if page is self.page and page._populating else 'ready'
        return dict(status=status, pages=read.page - 1 + int(read.pages_done and bool(read.follows)),
                    follows=len(read.follows), total=read.total, queried=read.offset, rooms=len(read.rooms),
                    percent=read.percent, retry_seconds=seconds)

    def probe_switch(self, platform):
        picker = self.account_bar.platform
        if not picker.isVisible() or QApplication.activeModalWidget() is not self:
            raise ValueError('host-busy')
        if not bili.SESSION_DATA or self.login_revision != bili._LOGIN_REVISION:
            raise ValueError('bili-login-required')
        if platform not in picker.buttons:
            raise ValueError('youtube-unavailable')
        previous = self.kind
        enabled = picker.isEnabled()
        started = time.perf_counter()
        if enabled:
            if picker.buttons[platform].isVisible():
                picker.buttons[platform].click()
            elif picker.more.isVisible() and picker.more.isEnabled() and picker.actions[platform].isVisible():
                picker.actions[platform].trigger()
        return dict(selected=self.kind, enabled=enabled, switched=self.kind != previous,
                    sync_ms=round((time.perf_counter() - started) * 1000, 3), bili=self.summary())


def dispatch(host, operation, platform=None):
    preview = getattr(host, '_bili_follow_preview', None)
    if operation == 'bili_follow_state':
        return preview.summary() if preview is not None else dict(status='closed')
    if operation == 'bili_follow_cancel':
        if preview is not None:
            preview.reject()
        return dict(accepted=preview is not None)
    if operation == 'bili_follow_retry':
        if (preview is None or preview.kind != 'bilibili' or preview.summary()['status'] != 'failed'
                or preview.login_revision != bili._LOGIN_REVISION):
            raise ValueError('bili-retry-unavailable')
        if preview.read.partial:
            preview._follow_pages.pop("bilibili", None)
            preview._bili_read = preview.read
        preview._retry_bili()
        return dict(accepted=True)

    if operation == 'bili_follow_switch':
        if platform not in ('youtube', 'legacy_config', 'bilibili'):
            raise ValueError('invalid-request')
        if preview is not None:
            return preview.probe_switch(platform)
    if (preview is not None or QApplication.activeModalWidget() is not None
            or getattr(host, '_follow_import_timer', None) is not None
            or getattr(host, '_follow_loader', None) is not None):
        raise ValueError('host-busy')
    if not bili.SESSION_DATA:
        raise ValueError('bili-login-required')
    providers = {}
    if platform:
        for provider in host._follow_platforms().values():
            if provider.kind == 'youtube':
                providers['youtube'] = SimpleNamespace(
                    kind=provider.kind, label=provider.label,
                    account_login_notice='YouTube 只读切换检查，不登录或读取订阅。')
        if platform == 'youtube' and not providers:
            raise ValueError('youtube-unavailable')
    preview = _Preview(host, providers, import_follows=True)
    preview.login_revision = bili._LOGIN_REVISION
    host._bili_follow_preview = preview
    if not platform:
        preview.account_bar.platform.hide()

    def release():
        host._bili_follow_preview = None
        preview.deleteLater()

    preview.finished.connect(release)
    preview.open()
    if platform:
        return preview.probe_switch(platform)
    return dict(accepted=True)
