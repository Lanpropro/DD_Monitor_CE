"""Bounded request lifetime independent of transient popup/tile widgets."""
import threading
import weakref
import requests
from PySide6.QtCore import QCoreApplication, QThread, QThreadPool, Signal, Slot, Qt
from shiboken6 import isValid
from .. import qt_lifecycle
from . import bili_api

_active_requests = set()

def start_worker(worker, priority=QThread.InheritPriority):
    _active_requests.add(worker)
    def retire():
        # finished precedes native thread_local destruction. Join before
        # dropping our last reference or allowing QApplication to shut down.
        worker.wait()
        _active_requests.discard(worker)
    worker.finished.connect(retire, Qt.QueuedConnection)
    worker.finished.connect(worker.deleteLater)
    worker.start(priority)

def wait_for_requests():
    pool = getattr(QCoreApplication.instance(), '_bili_composer_pool', None)
    if pool is not None:
        for worker in tuple(_active_requests):
            if isinstance(worker, ComposerTask):
                worker.cancel()
                _active_requests.discard(worker)
        pool.waitForDone()
    for worker in tuple(_active_requests):
        worker.wait()
        _active_requests.discard(worker)

def request_message(error, *, sending=False):
    if isinstance(error, requests.Timeout):
        return '发送请求超时，结果可能未确认，请确认后再试' if sending else '请求超时，请稍后重试'
    if isinstance(error, requests.HTTPError) and error.response is not None:
        return f'B 站接口返回 HTTP {error.response.status_code}，请稍后重试'
    if isinstance(error, requests.RequestException):
        return '网络请求失败，请检查网络后重试'
    return str(error) or '请求失败，请重试'

class _ComposerPool(QThreadPool):
    """One GUI-owned completion signal, independent of transient tile widgets."""
    ready = Signal(object)

    @qt_lifecycle.construction
    def __init__(self, parent):
        super().__init__(parent)
        self.setMaxThreadCount(4)
        self.ready.connect(self._deliver)

    @Slot(object)
    def _deliver(self, task):
        if task not in _active_requests:
            return
        _active_requests.discard(task)
        owner = task.owner()
        if owner is None or not isValid(owner):
            return
        owner._requests.discard(task)
        if not task.still_current():
            return
        if task.device:
            owner.session.publish_device(task.account_generation, task.device)
        if task.still_current() and isValid(owner):
            owner._request_done(task)


def composer_pool():
    app = QCoreApplication.instance()
    pool = getattr(app, '_bili_composer_pool', None)
    if pool is None:
        pool = app._bili_composer_pool = _ComposerPool(app)
    return pool


class ComposerTask:
    """A plain job. Never create a Qt wrapper in the send/returnPressed path."""
    def __init__(self, owner, context, operation, cookies, *, catalog=False):
        self.owner = weakref.ref(owner)
        self.pool = owner._request_pool
        self.context, self.operation = context, operation
        self.cookies = dict(cookies)
        self.account_generation = owner._account_generation()
        self.catalog = catalog
        self.cancelled = threading.Event()
        self.result = self.error = self.device = None
        qt_lifecycle.task_created(self, 'catalog' if catalog else 'send')

    def cancel(self):
        self.cancelled.set()

    def still_current(self):
        return not self.cancelled.is_set()

    def start(self):
        _active_requests.add(self)
        self.pool.start(self.run)

    @qt_lifecycle.running
    def run(self):
        try:
            if not self.still_current():
                return
            cookies = bili_api.prepare_cookies(self.cookies)
            if cookies.get('buvid3') != self.cookies.get('buvid3'):
                self.device = cookies.get('buvid3')
            if self.still_current():
                self.result = self.operation(cookies, self.still_current)
        except Exception as error:
            self.error = error
        finally:
            self.pool.ready.emit(self)


class Request(QThread):
    completed = Signal(object, object)
    failed = Signal(object, object)
    deviceReady = Signal(int, str)

    @qt_lifecycle.construction
    def __init__(self, context, operation, *, cookies, account_generation, require_device=False):
        super().__init__()
        self.context, self.operation = context, operation
        self.cookies = dict(cookies)
        self.account_generation = account_generation
        self.require_device = require_device
        self.cancelled = threading.Event()

    def cancel(self):
        self.cancelled.set()

    def still_current(self):
        return not self.cancelled.is_set()

    @qt_lifecycle.running
    def run(self):
        try:
            if not self.still_current():
                return
            cookies = bili_api.prepare_cookies(self.cookies) if self.require_device else dict(self.cookies)
            if cookies.get('buvid3') and cookies.get('buvid3') != self.cookies.get('buvid3'):
                self.deviceReady.emit(self.account_generation, cookies['buvid3'])
            if not self.still_current():
                return
            result = self.operation(cookies)
        except Exception as error:
            self.failed.emit(self.context, error)
        else:
            self.completed.emit(self.context, result)
