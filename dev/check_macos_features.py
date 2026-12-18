"""Mac native feature audit with synthetic data; --live-room adds anonymous receive-only checks."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'dev')]
os.environ['DDM_NO_SAVE'] = '1'
os.environ['DDM_SETTINGS_PROCESS'] = '0'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--live-room')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    if sys.platform != 'darwin':
        raise SystemExit('macOS required')
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from ddm.app import MainWindow
    from ddm import config, theme, bili
    from ddm.recording_output import ffmpeg_path
    from selfcheck_recording import isolated_window_tasks
    app = QApplication.instance() or QApplication([])
    assert app.platformName() == 'cocoa'
    errors, results = [], []
    original_hook = sys.excepthook

    def hook(kind, value, tb):
        errors.append(f'{kind.__name__}: {value}')
        original_hook(kind, value, tb)
    sys.excepthook = hook

    def settle(seconds=.2):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            QTest.qWait(25)

    def wait(predicate, seconds=20):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            settle(.05)
            if predicate():
                return True
        return False

    def check(name, operation):
        before = len(errors)
        try:
            detail = operation()
            assert len(errors) == before, errors[before:]
            row = dict(feature=name, status='passed', detail=detail or '')
        except Exception as error:
            traceback.print_exc()
            row = dict(feature=name, status='failed', detail=f'{type(error).__name__}: {error}')
        results.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)

    with tempfile.TemporaryDirectory(prefix='ddm-mac-audit-') as directory, isolated_window_tasks():
        root = Path(directory)
        source = root / 'synthetic.mp4'
        ffmpeg = ffmpeg_path(config.DEFAULT_SETTINGS)
        subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
                        'testsrc2=size=320x180:rate=24', '-f', 'lavfi', '-i',
                        'sine=frequency=440:sample_rate=48000', '-t', '8', '-c:v', 'libx264',
                        '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(source)], check=True, timeout=30)
        rooms = [dict(room_id=str(990001+i), uname=f'合成直播间{i+1}', live=True) for i in range(16)]
        settings = dict(config.DEFAULT_SETTINGS, close_behavior='exit', auto_update=False,
                        preview_on_hover=False, danmaku_enabled=False, freeze_watch=False,
                        auto_quality=False, default_muted=True, fullscreen_solo_audio=False, recording_enabled=False,
                        recording_replay_enabled=False)
        window = MainWindow(rooms, [dict(room) for room in rooms], layout_id='2x2',
                            state={'plugins_enabled': [], 'settings': settings})
        window.resize(1100, 760)
        window.show()
        settle(.4)

        def start_visible():
            for tile in window.wall.visible_tiles():
                if not tile.room.get('room_id'):
                    continue
                if tile not in window.players:
                    window._play_on(tile, str(source), 80, 'web')
                player = window.players[tile]
                player.player.loop_file = 'inf'
                player.set_muted(True)
            players = [window.players[t] for t in window.wall.visible_tiles() if t in window.players]
            assert players and wait(lambda: all(p._prop('vo-configured', False) for p in players), 40)
            return players

        def playback():
            players = start_visible()
            assert len(players) == 4
            return '4 个真实 libmpv 核心与视频输出'
        check('四路主画面墙播放', playback)

        def controls():
            tile = window.wall.visible_tiles()[0]
            player = window.players[tile]
            player.set_paused(True)
            assert wait(lambda: player._prop('pause') is True)
            player.set_paused(False)
            assert wait(lambda: player._prop('pause') is False)
            tile.volume = tile.room['volume'] = 23
            window._on_volume_changed(tile.room, 23)
            assert wait(lambda: abs((player._prop('volume') or 0) - __import__('ddm.audio_output', fromlist=['linear_volume']).linear_volume(23)) < 1)
            player.set_muted(True)
            assert wait(lambda: player._prop('mute') is True)
            player.set_audio_channel(3)
            player.set_audio_channel(4)
            player.set_audio_channel(0)
            return '暂停/恢复、音量、静音、左右声道参数；无扬声器听感结论'
        check('逐路播放与声音控制', controls)

        def fullscreen():
            tile = window.wall.visible_tiles()[0]
            window._on_fullscreen(tile)
            settle(.5)
            assert window._fullscreen_tile is tile
            assert window.players[tile]._prop('vo-configured', False)
            window._exit_fullscreen()
            settle(.5)
            assert window._fullscreen_tile is None
            return '主程序播放格全屏及恢复'
        check('播放格全屏', fullscreen)

        def pip():
            controller = window.picture_in_picture
            try:
                assert controller.start([0, 1])
                settle(.6)
                assert controller.active and controller.floating.isVisible()
                assert all(window.players[t]._prop('vo-configured', False) for t in window.wall.tiles[:2])
                controller.floating.resize(700, 320)
                settle(.2)
            finally:
                controller.restore(activate=True)
                settle(.4)
            assert not controller.active and window.wall.isVisible()
            return '双路画中画、缩放和返回主墙'
        check('画中画', pip)

        def appearance():
            for mode in ('light', 'dark'):
                theme.apply(mode)
                app.setStyleSheet(theme.qss())
                settle(.2)
                assert theme.mode() == mode
            return '播放中切换深浅主题'
        check('主题切换', appearance)

        def overlay():
            tile = window.wall.visible_tiles()[0]
            panel = tile.video_danmaku
            panel.set_enabled(True)
            panel.set_active(True)
            panel.set_paused(False)
            settle(.2)
            assert panel.add_event(dict(kind='danmaku', uname='合成用户', text='Mac 离线滚动弹幕测试', color='#ffffff'))
            assert wait(lambda: bool(panel.comments))
            first = panel.comments[0]
            x = first.x
            settle(.4)
            assert first.x < x, '弹幕未移动'
            panel.set_enabled(False)
            return '合成弹幕进入真实绘制队列并移动；不等于屏幕合成像素验收'
        check('滚动弹幕绘制', overlay)

        def screenshot():
            target = root / 'screenshots'
            window.settings['screenshot_dir'] = str(target)
            tile = window.wall.visible_tiles()[0]
            tile.menu_control.capture_screenshot()
            assert wait(lambda: bool(list(target.glob('*.png')))), '截图未保存'
            from PySide6.QtGui import QImage
            image = QImage(str(next(target.glob('*.png'))))
            assert not image.isNull() and image.width() == 320
            return '通过正式截图动作保存并读取 PNG'
        check('视频截图', screenshot)

        def backup():
            from ddm.state_backup import export_backup, read_backup, stage_restore, restore_pending
            path, configuration = root / 'backup.json', root / 'config.json'
            state = window.current_state()
            export_backup(path, state, configuration)
            saved = read_backup(path)
            stage_restore(configuration, saved)
            restored = restore_pending(configuration, {})
            assert configuration.is_file() and restored
            return '设置与关注导出、读取、暂存及恢复；只使用临时目录'
        check('设置关注备份与恢复', backup)

        def presets():
            before = window.room_preset_snapshot()
            identifier = window.save_room_preset('Mac 合成组合')
            assert identifier
            window.rename_room_preset(identifier, 'Mac 合成组合重命名')
            assert window.apply_room_preset(identifier)
            assert window.room_preset_snapshot()['layout']['id'] == before['layout']['id']
            window.delete_room_preset(identifier)
            return '组合保存、重命名、应用与删除'
        check('直播间组合', presets)

        def tray():
            controller = window._tray
            assert controller.available(), '当前桌面无系统托盘服务'
            window.settings['tray_pause_playback'] = False
            window._tray_hint_shown = True
            controller.hide()
            settle(.2)
            assert not window.isVisible()
            controller.restore()
            settle(.3)
            assert window.isVisible()
            return 'macOS 菜单栏托盘服务、隐藏与恢复；未验证真实鼠标菜单点击'
        check('托盘隐藏与恢复', tray)

        def material():
            from PySide6.QtWidgets import QWidget
            from ddm.settings_backdrop import apply_blur, apply_frame, blur_available
            panel = QWidget(window, Qt.Tool | Qt.FramelessWindowHint)
            panel.setAttribute(Qt.WA_TranslucentBackground)
            panel.resize(400, 300)
            panel.show()
            try:
                settle(.1)
                assert blur_available() and apply_frame(panel, False)
                for index in range(3):
                    assert apply_blur(panel, True)
                    effect = panel._mac_blur_view
                    assert effect.superview() is not None and effect.hitTest_((20, 20)) is None
                    panel.resize(430 + 10 * index, 320)
                    settle(.05)
                    assert round(effect.frame().size.width) == panel.width()
                    assert not apply_blur(panel, False) and panel._mac_blur_view is None
            finally:
                panel.close()
                panel.deleteLater()
            return 'AppKit 原生材质、圆角、缩放、鼠标穿透与移除；模糊强度由系统控制'
        check('系统窗口材质', material)


        def settings_worker():
            from ddm.settings_process import SettingsProcess
            client = SettingsProcess()
            failures = []
            client.failed.connect(failures.append)
            try:
                client.open(window.settings, window.shortcuts, page='general')
                assert wait(lambda: client.visible or bool(failures), 15)
                assert client.visible and not failures, failures
            finally:
                assert client.finish(3000), '独立设置进程未退出'
            return '真实独立设置工作进程显示、协议回执和退出；无账号'
        check('独立设置进程', settings_worker)

        def scale16():
            window._on_layout_changed('4x4')
            settle(.4)
            for index, tile in enumerate(window.wall.visible_tiles()):
                if not tile.room.get('room_id'):
                    tile.set_room(rooms[index])
            players = start_visible()
            assert len(players) == 16, len(players)
            snapshot = [p._prop('time-pos') for p in players]
            settle(.8)
            assert all(p._prop('vo-configured', False) for p in players)
            window._on_layout_changed('2x2')
            settle(.4)
            assert len(window.wall.visible_tiles()) == 4
            return '16 个视频输出初始化后缩回四格；短时测试，不是长时间稳定性测试'
        check('十六路与布局缩容', scale16)

        if args.live_room:
            def live():
                assert not bili.SESSION_DATA and not bili.BILI_JCT
                info = bili.room_info(args.live_room)
                assert info and info['live'], '公开房间未开播'
                url, quality, profile, headers = bili.play_url(args.live_room, 80)
                tile = window.wall.visible_tiles()[0]
                window._play_on(tile, url, quality, profile, headers=headers)
                player = window.players[tile]
                assert wait(lambda: player._prop('vo-configured', False) and (player._prop('time-pos', 0) or 0) > 0, 35)
                return f'匿名公开房间 {args.live_room} 实际解码，画质 {quality}；无账号、无发送'
            check('在线匿名直播播放', live)

            def danmaku_receive():
                from ddm.danmaku import DanmakuClient
                assert not bili.SESSION_DATA
                counts, statuses = [], []
                client = DanmakuClient(args.live_room)
                client.message.connect(lambda event: counts.append(event.get('kind', 'unknown')))
                client.status.connect(statuses.append)
                try:
                    client.start()
                    received = wait(lambda: bool(counts), 30)
                finally:
                    client.stop()
                    assert wait(lambda: not client.isRunning(), 20), '弹幕线程未停止'
                assert received, f'30 秒未收到事件；连接状态 {statuses[-2:]}'
                return f'匿名只读收到 {len(counts)} 个事件，后台线程已停止'
            check('在线匿名弹幕接收', danmaku_receive)

        window.close()
        settle(.3)
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({'results': results, 'qt_errors': errors}, ensure_ascii=False, indent=2))
    return int(any(row['status'] != 'passed' for row in results) or bool(errors))


if __name__ == '__main__':
    raise SystemExit(main())
