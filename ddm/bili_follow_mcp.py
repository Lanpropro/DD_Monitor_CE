"""Read-only Bilibili preview owned by the requesting host, with aggregate diagnostics only."""
import math
import time

from PySide6.QtWidgets import QApplication

from . import bili
from .account_dialog import AccountPlatformDialog


class _Preview(AccountPlatformDialog):
    read_only_preview = True

    def _load_bili(self, **kwargs):
        super()._load_bili(**kwargs)
        # The normal dialog releases its checkpoint when the results page is built.
        self.read = self._bili_read

    def _set_page(self, page):
        super()._set_page(page)
        page.folder_controls.hide()
        page.import_button.hide()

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
            status = 'loading' if self.page._populating else 'ready'
        return dict(status=status, pages=read.page - 1 + int(read.pages_done and bool(read.follows)),
                    follows=len(read.follows), total=read.total, queried=read.offset, rooms=len(read.rooms),
                    percent=read.percent, retry_seconds=seconds)


def dispatch(host, operation):
    preview = getattr(host, '_bili_follow_preview', None)
    if operation == 'bili_follow_state':
        return preview.summary() if preview is not None else dict(status='closed')
    if operation == 'bili_follow_cancel':
        if preview is not None:
            preview.reject()
        return dict(accepted=preview is not None)
    if operation == 'bili_follow_retry':
        if (preview is None or preview.summary()['status'] != 'failed'
                or preview.login_revision != bili._LOGIN_REVISION):
            raise ValueError('bili-retry-unavailable')
        if preview.read.partial:
            preview._follow_pages.pop("bilibili", None)
            preview._bili_read = preview.read
        preview._retry_bili()
        return dict(accepted=True)

    if (preview is not None or QApplication.activeModalWidget() is not None
            or getattr(host, '_follow_import_timer', None) is not None
            or getattr(host, '_follow_loader', None) is not None):
        raise ValueError('host-busy')
    if not bili.SESSION_DATA:
        raise ValueError('bili-login-required')
    preview = _Preview(host, {}, import_follows=True)
    preview.login_revision = bili._LOGIN_REVISION
    host._bili_follow_preview = preview
    preview.account_bar.platform.hide()
    preview.import_bar.refresh.hide()

    def release():
        host._bili_follow_preview = None
        preview.deleteLater()

    preview.finished.connect(release)
    preview.open()
    return dict(accepted=True)
