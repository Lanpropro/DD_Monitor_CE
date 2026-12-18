"""Native macOS playback check: local synthetic media, muted audio, no account/network."""
import os
import faulthandler
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DDM_NO_SAVE'] = '1'


def main():
    if sys.platform != 'darwin':
        raise SystemExit('此专项需要 macOS 原生桌面。')
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QHBoxLayout, QWidget
    from ddm.player import TilePlayer
    from ddm.video_surface import VideoSurface
    from ddm.recording_output import ffmpeg_path
    from ddm.config import DEFAULT_SETTINGS

    faulthandler.dump_traceback_later(20, repeat=True)
    app = QApplication.instance() or QApplication([])
    if app.platformName() != 'cocoa':
        raise SystemExit('需要 Qt cocoa 原生平台；请取消 QT_QPA_PLATFORM=offscreen。')
    ffmpeg = ffmpeg_path(DEFAULT_SETTINGS)
    if not ffmpeg:
        raise SystemExit('请先执行 brew install ffmpeg。')

    def pump():
        loop = QEventLoop()
        QTimer.singleShot(30, loop.quit)
        loop.exec()

    window = QWidget()
    window.setWindowTitle('DD监控室CE · Mac 本地播放验证')
    window.resize(720, 260)
    layout = QHBoxLayout(window)
    surfaces = [VideoSurface(window), VideoSurface(window)]
    for surface in surfaces:
        layout.addWidget(surface)
    players = []
    try:
        with tempfile.TemporaryDirectory(prefix='ddm-mac-playback-') as temporary:
            source = Path(temporary) / 'local-test.mp4'
            subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error',
                            '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=30',
                            '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
                            '-t', '3', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                            '-c:a', 'aac', str(source)], check=True, timeout=30)
            print("阶段：创建双路原生播放器", flush=True)
            window.show()
            pump()
            for silent, surface in zip((False, True), surfaces):
                player = TilePlayer(surface, silent=silent)
                players.append(player)
                player.set_muted(True)
                player.play(str(source))
                player._prop('video-params')
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                pump()
                if all(p._prop('vo-configured', False) for p in players):
                    break
            print("阶段：检查视频帧", flush=True)
            for index, player in enumerate(players):
                assert player._prop('vo-configured', False), f'播放位 {index + 1} 未初始化输出'
                assert (player._prop('video-params') or {}).get('w') == 320, '未解码本地视频'
                screenshot = Path(temporary) / f'frame-{index}.png'
                request = player.player.command_async('screenshot-to-file', str(screenshot), 'video')
                deadline = time.monotonic() + 10
                while not request.done() and time.monotonic() < deadline:
                    pump()
                request.result(timeout=0)
                image = QImage(str(screenshot))
                assert not image.isNull() and image.width() == 320, '视频帧读取失败'
            print("阶段：缩放与全屏恢复", flush=True)
            window.resize(880, 320)
            pump()
            window.showFullScreen()
            pump()
            window.showNormal()
            pump()
            print("阶段：换流复用", flush=True)
            for player in players:
                core = player.player
                player.stop(keep_core=True)
                player.play(str(source))
                assert player.player is core, '换流意外重建播放器'
            pump()
            print('PASS: FFmpeg 本地文件、双路嵌入、静音音轨、视频帧、缩放、全屏恢复、核心复用。')
            from unittest.mock import patch
            from ddm.app import MainWindow
            from ddm.dialogs import SettingsDialog
            with patch.object(MainWindow, 'refresh_status'), patch.object(MainWindow, 'refresh_stats'), patch('ddm.app.QTimer.singleShot', lambda *args: None):
                shell = MainWindow([], [], state={'plugins_enabled': [], 'settings': {
                    'auto_update': False, 'preview_on_hover': False, 'danmaku_enabled': False,
                    'recording_enabled': False, 'recording_replay_enabled': False, 'close_behavior': 'exit'}})
            shell.show()
            pump()
            dialog = SettingsDialog(shell.settings, {}, parent=shell)
            dialog.show()
            pump()
            assert dialog.isVisible(), '设置窗口未显示'
            dialog.reject()
            assert shell.close(), '主窗口退出被阻止'
            print('PASS: 完整主窗口、设置窗口与退出收尾。', flush=True)

    finally:
        print("阶段：释放播放器", flush=True)
        for player in players:
            player.release()
        window.close()
        app.processEvents()
    faulthandler.cancel_dump_traceback_later()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
