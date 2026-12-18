"""在独立进程运行专项脚本，保留相邻导入与 Windows Qt 清理顺序。"""
from contextlib import nullcontext
from importlib.util import find_spec
import ipaddress
import os
from pathlib import Path
import platform
import runpy
import sys


def require_local_network(event, arguments, denied):
    if event in ('socket.getaddrinfo', 'socket.gethostbyname', 'socket.gethostbyaddr'):
        host = arguments[0]
    elif event == 'socket.getnameinfo':
        host = arguments[0][0]
    elif event in ('socket.connect', 'socket.sendto', 'socket.sendmsg'):
        host = arguments[1][0]
    else:
        return
    if host is None or host in ('localhost', 'localhost.', b'localhost'):
        return
    try:
        if ipaddress.ip_address(host).is_loopback:
            return
    except ValueError:
        pass
    denied.append(event)
    raise RuntimeError('Offline check attempted external network access')


def install_native_stack():
    from ddm.check_diagnostics import install_native_stack as install
    return install()


def native_qt_dll_directory():
    if sys.platform == 'win32' and os.environ.get('QT_QPA_PLATFORM') == 'windows':
        binding = find_spec('PySide6')
        if binding is not None and binding.origin:
            # The QML plugin loader also needs the binding's sibling Qt DLLs.
            return os.add_dll_directory(str(Path(binding.origin).parent))
    return nullcontext()


def main():
    path = Path(sys.argv.pop(1)).resolve()
    sys.argv[0] = str(path)
    sys.path[:0] = [str(path.parent), str(Path(__file__).resolve().parents[2])]
    from ddm.platforms.runtime import prepare_gui_runtime
    prepare_gui_runtime()
    from ddm.check_diagnostics import start
    evidence = start(path.name)
    native_stack = evidence.native_stack if evidence is not None else install_native_stack()
    denied = []
    if os.environ.get('DDM_CHECK_MODE') == 'offline':
        sys.addaudithook(lambda event, arguments: require_local_network(event, arguments, denied))
    if sys.platform == 'win32':
        # 与主程序一致，避免平台信息查询进入 WMI 慢路径。
        platform._wmi_query = lambda *args: (_ for _ in ()).throw(OSError('Check process'))
        import ctypes
        cookie = ctypes.c_void_p()
        ctypes.windll.ole32.CoIncrementMTAUsage(ctypes.byref(cookie))
    try:
        if evidence is not None:
            evidence.record('script.begin')
        runpy.run_path(str(path), run_name='__main__')
    except BaseException as error:
        if evidence is not None:
            evidence.error('script.exit', type(error), error.__traceback__)
            if isinstance(error, SystemExit):
                evidence.record('exit-code', code=error.code if isinstance(error.code, (int, type(None))) else 1)
        raise
    finally:
        if evidence is not None:
            evidence.record('qt.shutdown.begin')
        widgets = sys.modules.get('PySide6.QtWidgets')
        app = widgets.QApplication.instance() if widgets is not None else None
        if app is not None:
            app.shutdown()
        if evidence is not None:
            evidence.record('qt.shutdown.end')
        if sys.platform == 'win32':
            ctypes.windll.ole32.CoDecrementMTAUsage(cookie)
        if evidence is not None:
            evidence.record('cleanup.end')
        if denied:
            raise RuntimeError(f'Offline check attempted external network access {len(denied)} time(s)')


if __name__ == '__main__':
    with native_qt_dll_directory():
        main()
