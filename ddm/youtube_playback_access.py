"""YouTube playback in the current desktop web session, with legacy room consent."""
import os
import re
from threading import Lock

from PySide6.QtWidgets import QMessageBox

from .account_store import AccountStore
from .browser_account_worker import cookie_jar
from .plugin_credentials import _gui_thread


class YouTubePlaybackAccess:
    def __init__(self, context):
        self._context = context
        window = context.window
        self._uid = window._accounts.get('youtube', {}).get('uid')
        current = getattr(window, '_youtube_playback_identity', None)
        if current is None or current[0] != self._uid:
            current = window._youtube_playback_identity = (self._uid, object())
        self._identity = current

    def valid(self):
        context = self._context
        window = context.window
        if self._identity is None or window is None:
            return False
        account = window._accounts.get('youtube', {})
        session = window._platform_login_sessions.get('youtube')
        valid = (context._active and not getattr(window, '_closing', False)
                    and context._manager._platform_owner.get('youtube') == context.name == 'youtube_live'
                    and window._youtube_playback_identity is self._identity and account.get('uid') == self._uid
                    and str(self._uid).startswith('web-') and not account.get('_login_expired')
                    and (session is None or bool(session.get('cookies') and not session.get('auth'))))
        if not valid:
            self._identity = None
        return valid

    def cookies(self):
        if not self.valid():
            return {}
        memory = self._context.window._platform_login_sessions.get('youtube')
        try:
            if memory is not None:
                records = [] if memory.get('auth') else memory.get('cookies', [])
            elif os.environ.get('DDM_NO_SAVE') != '1':
                records = AccountStore('youtube').load_web_session(self._uid)
            else:
                return {}
            jar = cookie_jar(records, ('youtube.com',))
            scoped = {item.name: item.value for item in jar if item.path == '/' and item.value
                      and item.domain.lstrip('.').lower() in ('youtube.com', 'www.youtube.com')}
        except (OSError, RuntimeError, ValueError):
            return {}
        if not (self.valid() and 'LOGIN_INFO' in scoped and scoped.keys() & {'SAPISID', '__Secure-3PAPISID'}):
            return {}
        return scoped


_lookup_lock = Lock()


def _available(context, room_id):
    return (context._active and context.window is not None and isinstance(room_id, str)
            and context._manager._platform_owner.get('youtube') == context.name == 'youtube_live'
            and re.fullmatch(r'youtube:(?:[A-Za-z0-9_-]{11}|UC[A-Za-z0-9_-]{22}|@[^\s/?#%:\\<>]{1,100})', room_id))


def playback_access(context, room_id):
    """Resolvers share one revocable handle, never a cached copy of the cookies."""
    if not _available(context, room_id):
        return None
    with _lookup_lock:
        access = getattr(context, '_youtube_access', None)
        if access is None or not access.valid():
            if not getattr(context.window, '_accounts', {}).get('youtube'):
                return None
            access = YouTubePlaybackAccess(context)
            context._youtube_access = access
        if not access.cookies():
            access._identity = None
            return None
        return access


def request_access(context, room_id):
    _gui_thread()
    if not _available(context, room_id):
        return None
    access = YouTubePlaybackAccess(context)
    if not access.valid():
        context.request_login('youtube', reauthenticate=True)
        return None
    answer = QMessageBox.question(context.window, '使用 YouTube 账号播放',
        f'允许本机 yt-dlp 使用当前 YouTube 网页登录状态播放这一路吗？\n{room_id}\n\n'
        '仅对本次运行中的该房间生效，包括重连。使用账号取流可能触发验证或导致账号被限制甚至封禁。'
        '可在播放格右键菜单中切回匿名播放。',
        QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
    if answer == QMessageBox.Yes and access.valid():
        if access.cookies():
            return access
        context.request_login('youtube', reauthenticate=True)
    return None
