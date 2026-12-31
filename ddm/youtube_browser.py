"""Application-owned YouTube browser directories. Never use a system profile."""
import logging
from pathlib import Path
import re
import shutil
from urllib.parse import urlsplit
from uuid import uuid4

from PySide6.QtCore import QLockFile

# The server can report a signed-in session before the homepage finishes loading.
# This only gates reading browser data. The worker still verifies the account and UID.
RESUME_READY = """location.origin === "https://www.youtube.com" && (
    document.readyState === "complete" ||
    (window.ytcfg && typeof window.ytcfg.get === "function" && window.ytcfg.get("LOGGED_IN") === true)
)"""


def profile_path(root, name):
    if not isinstance(name, str) or not re.fullmatch(r'youtube-(chrome|msedge)-[a-f0-9]{32}', name):
        return None
    path = root / name
    if path.is_dir() and not path.is_symlink() and not path.is_junction() and path.resolve().parent == root.resolve():
        return path
    return None


def create_profile(root, executable):
    browser = Path(executable).stem.lower()
    if browser not in ('chrome', 'msedge'):
        raise RuntimeError('请使用 Chrome 或 Edge 登录 YouTube')
    path = root / f'youtube-{browser}-{uuid4().hex}'
    path.mkdir(parents=True)
    return path


def lock_profile(path):
    lock = QLockFile(str(path) + '.lock')
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        raise OSError('YouTube browser already in use')
    return lock


def discard_profile(path, *, committed=False):
    try:
        if path and profile_path(path.parent, path.name) == path:
            lock = lock_profile(path)
            try:
                shutil.rmtree(path)
            finally:
                lock.unlock()
    except OSError:
        if not committed:
            raise
        # Never roll back a successful replacement because the old folder was locked.
        logging.getLogger(__name__).warning('Unable to remove the previous YouTube browser profile')


def check_signin_redirect(response, **_kwargs):
    # The channels page can end on a Google sign-in form with HTTP 200.
    from .plugins import LoginRequiredError
    url = urlsplit(response.url)
    if (url.hostname == 'accounts.google.com' and response.status_code == 200
            and url.path.lower().startswith(('/signin', '/v3/signin', '/servicelogin'))):
        response.close()
        raise LoginRequiredError('Google 要求重新确认身份，请选择「重新网页登录」')
