"""One main application per user, with local window activation messages."""
import hashlib
from pathlib import Path
import sys
import time

from PySide6.QtCore import QLockFile, QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from .data_paths import user_home
from .restart_handoff import update_in_progress


def source_runtime(profile):
    key = hashlib.sha256(str(Path(profile).resolve()).lower().encode()).hexdigest()[:24]
    return user_home() / 'runtime' / 'source' / key


class SingleInstance(QObject):
    def __init__(self, parent=None, *, runtime_dir=None):
        super().__init__(parent)
        root = Path(runtime_dir) if runtime_dir is not None else user_home() / 'runtime'
        root.mkdir(parents=True, exist_ok=True)
        self.runtime = root
        identity = hashlib.sha256(str(root.resolve()).lower().encode()).hexdigest()[:24]
        self.name = 'DDMonitorCE-' + identity
        self.lock = QLockFile(str(root / 'main-instance.lock'))
        self.lock.setStaleLockTime(0)
        self.restart_lock = QLockFile(str(root / 'main-restarting.lock'))
        self.restart_lock.setStaleLockTime(0)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.newConnection.connect(self._accept)
        self._primary = False
        self._restore = None
        self._pending = False
        self._documents = []
        self._open = None

    def start(self, document=None, *, allow_multiple=False):
        """Route document launches to the owner, even for a multi-window dev build."""
        if document:
            document = str(Path(document).absolute())
            if any(c in document for c in '\r\n\0'):
                raise ValueError('无效的文件路径')
        deadline = time.monotonic() + 3
        while True:
            if self.lock.tryLock(0):
                self._primary = True
                if update_in_progress(self.runtime):
                    self.close()
                    return False
                # Only the lock owner may remove an endpoint left by a crash.
                QLocalServer.removeServer(self.name)
                if not self.server.listen(self.name):
                    error = self.server.errorString()
                    self.close()
                    raise RuntimeError('无法创建单实例通信：' + error)
                if document:
                    self._documents.append(document)
                return True
            if allow_multiple and not document:
                return True
            owner_pid = self.lock.getLockInfo()[0]
            if owner_pid and self.restart_lock.getLockInfo()[0] == owner_pid:
                return False
            socket = QLocalSocket()
            socket.connectToServer(self.name)
            if socket.waitForConnected(300):
                info = self.lock.getLockInfo()
                if sys.platform == 'win32' and info:
                    import ctypes
                    ctypes.windll.user32.AllowSetForegroundWindow(int(info[0]))
                socket.write(b'open ' + document.encode('utf-8') + b'\n' if document else b'activate\n')
                socket.flush()
                # A fast peer may have drained the write already. Its reply,
                # rather than waitForBytesWritten(), confirms delivery.
                if not socket.bytesAvailable():
                    socket.waitForReadyRead(15000 if document else 5000)
                if bytes(socket.readAll()) != b'ok\n':
                    if owner_pid and self.restart_lock.getLockInfo()[0] == owner_pid:
                        return False
                    if self.lock.getLockInfo()[0] != owner_pid:
                        continue
                    raise RuntimeError('已运行的软件暂时未响应，请稍后重试。')
                socket.disconnectFromServer()
                return False
            if time.monotonic() >= deadline:
                raise RuntimeError('软件已在启动或退出中，暂时无法唤回窗口，请稍后重试。')
            time.sleep(0.05)

    def begin_restart(self):
        if self._primary and not self.restart_lock.isLocked():
            self.restart_lock.tryLock(0)

    def set_restore(self, callback, open_file=None):
        self._restore = callback
        self._open = open_file
        if open_file:
            for path in self._documents:
                open_file(path)
            self._documents.clear()
        if self._pending:
            self._pending = False
            callback()

    def _accept(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            socket.setReadBufferSize(131072)
            socket.readyRead.connect(lambda socket=socket: self._read(socket))
            socket.disconnected.connect(socket.deleteLater)
            self._read(socket)

    def _read(self, socket):
        if socket.canReadLine():
            line = bytes(socket.readLine())
            if line.startswith(b'open '):
                try:
                    path = line[5:-1].decode('utf-8')
                except UnicodeDecodeError:
                    path = ''
                if Path(path).is_absolute() and not any(c in path for c in '\r\n\0') and len(self._documents) < 32:
                    socket.write(b'ok\n')
                    if self._open is None:
                        self._documents.append(path)
                    else:
                        self._open(path)
            elif line == b'activate\n':
                socket.write(b'ok\n')
                if self._restore is None:
                    self._pending = True
                else:
                    self._restore()
            socket.disconnectFromServer()
        elif socket.bytesAvailable() >= socket.readBufferSize():
            socket.abort()

    def close(self):
        if self._primary:
            self.server.close()
            self.lock.unlock()
            if self.restart_lock.isLocked():
                self.restart_lock.unlock()
            self._primary = False


def open_document(window, filename):
    """Dispatch to a single enabled plugin without broadcasting private paths."""
    if window._closing:
        return
    path = Path(filename)
    try:
        if not path.is_file():
            raise FileNotFoundError(f'文件不存在或无法访问：{path}')
        for plugin in window.plugins.plugins:
            if path.suffix.lower() in getattr(plugin, 'document_suffixes', ()):
                plugin.open_document(path)
                return
        raise ValueError(f'没有已启用的插件可以打开 {path.suffix} 文件。请检查插件是否已安装并启用。')
    except Exception as error:
        QMessageBox.warning(window, '无法打开文件', str(error))


def restore_main_window(window):
    if window._closing:
        return
    window._tray.restore()
    target = QApplication.activeModalWidget() or window
    target.raise_()
    target.activateWindow()
    if sys.platform == 'win32' and QApplication.platformName() == 'windows':
        import ctypes
        ctypes.windll.user32.SetForegroundWindow(ctypes.c_void_p(int(target.winId())))
