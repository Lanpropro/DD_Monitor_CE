"""退出只保存完整录制；主动保存的回放完成导出，未保存的缓存清理。"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QTextEdit, QWidget

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
os.environ.setdefault("DDM_NO_SAVE", "1")

from ddm.app import MainWindow  # noqa: E402
from ddm.config import DEFAULT_SETTINGS  # noqa: E402
from ddm.recording import STOP_TIMEOUT_SECONDS, RecordingManager, _Session, ffmpeg_path  # noqa: E402
from selfcheck_recording import FakeTile, until, isolated_window_tasks  # noqa: E402


def verify_outputs(folder, *, saved):
    files = list(folder.glob("*.mp4"))
    assert len(files) == 2, f"正在录制及等待重连的录制都应保存：{files}"
    assert all(path.stat().st_size > 500 for path in files)
    replays = list((folder / "replays").glob("*.mp4"))
    assert len(replays) == int(saved), f"退出不应额外保存即时回放：{replays}"
    assert all(path.stat().st_size > 500 for path in replays)
    assert not list(folder.glob('*.concat.txt')) and not list(folder.glob('*.ffmpeg.log'))
    assert not list((folder / 'replays').glob('*.concat.txt'))
    assert not list((folder / 'replays').glob('*.ffmpeg.log'))
    assert not list((folder / ".ddm-parts").glob("*.mp4")), "已导出的分段及缓存应清理"
    probe = shutil.which("ffprobe")
    if probe:
        for path in files + replays:
            result = subprocess.run([probe, "-v", "error", "-show_entries",
                                     "stream=codec_type", "-of", "csv=p=0", str(path)],
                                    check=True, capture_output=True, text=True)
            assert "video" in result.stdout and "audio" in result.stdout


def check_interrupted_tail(root, source, ffmpeg):
    for damaged in (True, False):
        folder = root / ('broken' if damaged else 'intact')
        folder.mkdir()
        manager = RecordingManager(dict(DEFAULT_SETTINGS, recording_format='mp4', recording_min_free_mb=256))
        manager.timer.stop()
        tile = FakeTile('异常收尾', '1', '')
        session = _Session(tile, manager.settings, True, folder)
        session.supports_replay = False
        manager.sessions[tile] = session
        session.active_pattern = folder / 'input_%05d.mp4'
        first, tail = folder / 'input_00000.mp4', folder / 'input_00001.mp4'
        shutil.copyfile(source, first)
        tail.write_bytes(source.read_bytes()[:200] if damaged else source.read_bytes())
        session.process = SimpleNamespace(poll=lambda: 1, returncode=1)
        manager.stop(tile)
        deadline = time.monotonic() + 10
        while (manager.sessions or manager.exports) and time.monotonic() < deadline:
            manager._poll()
            time.sleep(.02)
        assert not manager.sessions and not manager.exports
        assert tail.exists() == damaged and not first.exists()
        result, = folder.glob('异常收尾*.mp4')
        frames = subprocess.check_output([ffmpeg, '-v', 'error', '-xerror', '-i', str(result),
                                          '-map', '0:v', '-f', 'framemd5', '-'])
        assert sum(not row.startswith(b'#') for row in frames.splitlines()) == (20 if damaged else 40)
        manager.shutdown()


def main():
    app = QApplication(sys.argv)
    from ddm.recording_session import SaveTask
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'writing.mp4'
        task = SaveTask({'room_id': '42', 'uname': '同名主播'})
        task.start(path, 10000)
        assert task.remaining(task.started + 1) is None
        path.write_bytes(b'x' * 2500)
        assert task.remaining(task.started + 2) == 6
        assert task.remaining(task.started + 12) is None
        path.write_bytes(b'x' * 10000)
        assert task.remaining(task.started + 14) is None
        assert task.result is None

    with tempfile.TemporaryDirectory() as directory:
        manager = RecordingManager(dict(DEFAULT_SETTINGS))
        result = Path(directory) / 'long.mp4'
        process = Mock(returncode=None)
        process.poll.side_effect = lambda: process.returncode

        def finish(timeout=None):
            if timeout is not None:
                raise subprocess.TimeoutExpired('ffmpeg', timeout)
            result.write_bytes(b'complete')
            process.returncode = 0

        process.wait.side_effect = finish
        manager.exports.append((process, result, [], True))
        manager.shutdown()
        assert not manager.exports and result.is_file(), '退出不能放弃仍在运行的导出'

    from ddm.recording_exit import RecordingExitDialog, RecordingProgress, TaskList, handle_close, wait_for_recordings
    from ddm.ui.text_button import TextButton
    with tempfile.TemporaryDirectory() as directory:
        parent = QWidget()
        parent._tray = SimpleNamespace(icon=None)
        parent.recorder = RecordingManager(dict(DEFAULT_SETTINGS))
        parent.wall_replay = SimpleNamespace(memory=SimpleNamespace(exports=set(), saveFailed=parent.recorder.notice))
        room = dict(uname='同一主播', room_id='1234')
        tasks = [SaveTask(room, i != 6) for i in range(7)]
        t = time.monotonic()
        for i, task in enumerate(tasks):
            path = Path(directory) / f'writing-{i}.mp4'
            path.write_bytes(b'x' * 100)
            task.start(path, 200 + 100 * i)
            task.started = t - 2
            parent.recorder.export_tasks[path] = task
        active = _Session(FakeTile('录制中的主播', '43', ''), parent.recorder.settings, True, Path(directory))
        parent.recorder.sessions[active.tile] = active
        preview = TaskList(parent)
        assert preview.box.itemAt(0).widget() is preview.rows[tasks[0]][0]
        assert preview.box.itemAt(7).widget() is preview.rows[active.save_task][0]
        parent.recorder.sessions.clear()
        preview.deleteLater()
        progress = RecordingProgress(parent)
        assert not hasattr(progress, 'bar') and not hasattr(progress, 'status'), '保存页不显示总进度'
        rows = progress.tasks
        for task in tasks[:5]:
            task.result = True
            parent.recorder.export_tasks.pop(task.path)
        with patch('ddm.recording_exit.time.monotonic', return_value=t):
            rows.sync(parent)
        assert len(rows.rows[tasks[5]]) == 4, '每个导出任务应拥有独立进度条'
        assert rows.rows[tasks[5]][3].value() == 14
        assert rows.rows[tasks[6]][3].value() == 12
        assert rows.rows[tasks[5]][1].text() == '正在导出 14%'
        assert rows.rows[tasks[6]][1].text() == '正在导出 12%'
        assert rows.rows[tasks[0]][3].isHidden()
        assert rows.rows[tasks[5]][2].text() == '约 12 秒'
        tasks[6].path.write_bytes(b'x' * 900)
        rows.sync(parent)
        assert rows.rows[tasks[6]][3].value() == 99
        assert rows.rows[tasks[6]][1].text() == '正在导出 99%'
        assert rows.rows[tasks[5]][3].value() == 14
        assert len(rows.rows) == 7 and rows.box.itemAt(0).widget() is rows.rows[tasks[5]][0]
        assert rows.rows[tasks[0]][1].text() == '已保存'
        tasks[5].result = False
        rows.sync(parent)
        assert rows.rows[tasks[5]][1].text() == '保存失败'
        assert rows.rows[tasks[5]][3].isHidden()
        parent.recorder.export_tasks.clear()
        progress.deleteLater()
        part = Path(directory) / 'original.ts'
        part.write_bytes(b'original')
        failed = SimpleNamespace(returncode=1, poll=lambda: 1)
        parent.recorder.exports.append((failed, Path(directory) / 'failed.mp4', [part], True))
        errors = []

        def acknowledge():
            dialog = app.activeModalWidget()
            if isinstance(dialog, RecordingProgress):
                detail = dialog.findChild(QTextEdit)
                if detail is not None:
                    errors.append(detail.toPlainText())
                dialog.accept()

        QTimer.singleShot(450, acknowledge)
        wait_for_recordings(parent)
        assert errors and directory in errors[0] and part.is_file()
        parent.recorder.shutdown()
        parent.close()

    for mode in ('normal', 'clip', 'both'):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manager = RecordingManager(dict(DEFAULT_SETTINGS))
            tile = FakeTile('停止录制', mode, '')
            session = _Session(tile, manager.settings, True, root)
            session.recording_mode = mode
            session.supports_replay = False
            part = root / 'sealed.ts'
            part.write_bytes(b'sealed segment')
            session.parts.append(part)
            process = Mock()
            process.poll.return_value = None
            session.process = process
            manager.sessions[tile] = session
            with patch('ddm.recording.time.monotonic', return_value=100) as now, patch.object(
                    manager, '_export') as export:
                manager.stop(tile)
                process.stdin.write.assert_called_once_with(b'q\n')
                now.return_value += STOP_TIMEOUT_SECONDS - .1
                manager._poll()
                process.kill.assert_not_called()
                now.return_value += .2
                manager._poll()
                process.kill.assert_called_once()
                process.poll.return_value = process.returncode = 1
                manager._poll()
                export.assert_called_once_with(session, [part], full=True)
                assert tile not in manager.sessions and part.is_file()
            manager.shutdown()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        manager = RecordingManager(dict(DEFAULT_SETTINGS))
        for full in (True, False):
            for code in (0, 1):
                result = root / ('recording' if full else 'replay') / f'test-{code}.mp4'
                result.parent.mkdir(exist_ok=True)
                result.write_bytes(b'completed video')
                part = root / 'part.ts'
                part.write_bytes(b'original segment')
                for suffix in ('.concat.txt', '.ffmpeg.log'):
                    result.with_suffix(suffix).write_text('diagnostic', encoding='utf-8')
                process = SimpleNamespace(returncode=code, poll=lambda value=code: value)
                manager.exports.append((process, result, [part], full))
                manager._poll()
                assert result.exists()
                for suffix in ('.concat.txt', '.ffmpeg.log'):
                    assert result.with_suffix(suffix).exists() == bool(code)
                assert part.exists() == (not full or bool(code))
        manager.shutdown()
    # Stopping a cache selects recent parts and preserves them if export fails.
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        manager = RecordingManager(dict(DEFAULT_SETTINGS, recording_replay_minutes=1))
        tile = FakeTile('停止缓存', 'cache-stop', '')
        session = _Session(tile, manager.settings, False, root)
        parts = [root / f'part-{index}.mp4' for index in range(3)]
        for part in parts:
            part.write_bytes(b'cache part')
        session.parts.extend(parts)
        manager.sessions[tile] = session
        with patch.object(session, 'segment_seconds', 30), \
                patch.object(manager, '_export', return_value=False) as export:
            manager.stop(tile, save_cache=True)
            export.assert_called_once_with(session, parts[-2:], full=False)
        assert all(part.exists() for part in parts), 'Failed cache export must retain source parts'
        manager.shutdown()
    ffmpeg = ffmpeg_path(DEFAULT_SETTINGS)
    assert ffmpeg, "本机需有 FFmpeg"
    with tempfile.TemporaryDirectory(prefix="ddm-shutdown-check-") as temp:
        root = Path(temp)
        source = root / "source.mp4"
        subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-f", "lavfi", "-i", "color=c=blue:s=160x90:r=10",
                        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
                        "-t", "2", "-c:v", "mpeg4", "-c:a", "aac", str(source)],
                       check=True, stdout=subprocess.DEVNULL)
        check_interrupted_tail(root, source, ffmpeg)
        for saved in (False, True):
            folder = root / ("requested" if saved else "unrequested")
            settings = dict(DEFAULT_SETTINGS, recording_dir=str(folder),
                            recording_replay_enabled=True, recording_min_free_mb=256)
            manager = RecordingManager(settings)
            notices = []
            manager.noticeWithRoom.connect(lambda message, room: notices.append((message, room)))
            record = FakeTile("完整录制", "1", str(source))
            cache = FakeTile("纯缓存", "2", str(source))
            try:
                with patch("ddm.recording.SEGMENT_SECONDS", 1), patch(
                        "ddm.recording.input_args", side_effect=lambda url, _headers:
                        ["-re", "-stream_loop", "-1", "-i", url]):
                    assert manager.start(record, recording=True)
                    assert manager.start(cache, recording=False)
                assert until(app, lambda: all(session.finished_parts()
                                             for session in manager.sessions.values()), 8)
                # 断流等待重连：进程已结束，但之前录到的分段仍需要保存。
                waiting = _Session(FakeTile("等待重连", "3", str(source)),
                                   settings, True, folder)
                part = folder / ".ddm-parts" / "waiting.mp4"
                shutil.copyfile(source, part)
                waiting.parts.append(part)
                manager.sessions[waiting.tile] = waiting
                if saved:
                    assert manager.save_replay(record)
                    assert any(not full for _p, _r, _parts, full in manager.exports)
                # 不再处理事件：验证关闭时会等待刚刚主动发起的导出完成。
                record.room = {'room_id': 'replacement', 'uname': '后来放入的主播'}
                manager.shutdown()
                assert not manager.sessions and not manager.exports
                verify_outputs(folder, saved=saved)
                completed = [room for message, room in notices
                             if message.startswith('已保存录制') and '完整录制' in message]
                assert completed and completed[0]['room_id'] == '1', "导出应保留原主播头像上下文"
            finally:
                manager.shutdown()

        folder = root / 'manual-cache-stop'
        settings = dict(DEFAULT_SETTINGS, recording_dir=str(folder), recording_min_free_mb=256)
        manager = RecordingManager(settings)
        cache = FakeTile('明确停止缓存', 'manual-cache', str(source))
        with patch('ddm.recording.SEGMENT_SECONDS', 1), patch(
                'ddm.recording.input_args', side_effect=lambda url, _headers:
                ['-re', '-stream_loop', '-1', '-i', url]):
            assert manager.start(cache, recording=False)
        assert until(app, lambda: bool(manager.sessions[cache].finished_parts()), 8)
        manager.stop(cache, save_cache=True)
        manager.shutdown()
        assert not manager.sessions and not manager.exports
        assert len(list((folder / 'replays').glob('*.mp4'))) == 1
        assert not list(folder.glob('*.mp4')) and not list((folder / '.ddm-parts').glob('*.mp4'))

        # 真正走主窗口关闭事件，检查正在录制时不会额外保存回放。
        folder = root / "window"
        with patch.object(MainWindow, "refresh_status"), patch.object(MainWindow, "refresh_stats"):
            window = MainWindow([], [], layout_id="1x1", state={"plugins_enabled": []})
        try:
            window.setGeometry(-9000, -9000, 900, 600)
            window.show()
            app.processEvents()
            window.settings.update(dict(DEFAULT_SETTINGS, recording_dir=str(folder),
                                        recording_min_free_mb=256))
            window.settings['close_behavior'] = 'exit'
            with patch.object(window._tray, 'available', return_value=True), \
                    patch('ddm.recording_exit.RecordingExitDialog') as confirm, \
                    patch('ddm.recording_exit.RecordingProgress') as progress:
                assert not handle_close(window, Mock())
                wait_for_recordings(window)
                confirm.assert_not_called()
                progress.assert_not_called()
            tile = window.wall.tiles[0]
            tile.set_room({"uname": "关窗录制", "room_id": "4", "live": False})
            tile.room["live"] = True
            tile.stream_url = str(source)
            tile.stream_headers = {}
            with patch("ddm.recording.SEGMENT_SECONDS", 1), patch(
                    "ddm.recording.input_args", side_effect=lambda url, _headers:
                    ["-re", "-stream_loop", "-1", "-i", url]):
                assert window.recorder.start(tile, recording=True)
            assert until(app, lambda: bool(window.recorder.sessions[tile].finished_parts()), 8)
            actions = []
            roles = []

            def click(name):
                dialog = app.activeModalWidget()
                if isinstance(dialog, RecordingExitDialog):
                    button = getattr(dialog, name)
                    roles.append((isinstance(button, TextButton), button.property("textActionKind")))
                    actions.append(name)
                    assert tuple(dialog.tasks.rows) == (window.recorder.sessions[tile].save_task,)
                    getattr(dialog, name).click()

            window._tray.exit_requested = True
            QTimer.singleShot(0, lambda: click('cancel'))
            window.close()
            assert actions == ['cancel'] and window.isVisible() and not window._tray.exit_requested
            assert not window.recorder.sessions[tile].stopping
            with patch.object(window._tray, 'available', return_value=True), patch.object(window._tray, 'hide') as hide:
                QTimer.singleShot(0, lambda: click('tray'))
                window.close()
                hide.assert_called_once()
            assert not window.recorder.sessions[tile].stopping

            def save():
                click('save')
                QTimer.singleShot(50, check_progress)

            icon = QSystemTrayIcon(window)

            def check_progress():
                dialog = app.activeModalWidget()
                if isinstance(dialog, RecordingProgress):
                    roles.append((isinstance(dialog.hide_button, TextButton),
                                  dialog.hide_button.property('textActionKind')))
                    dialog.hide_button.click()
                    if not dialog.isVisible() and dialog.timer.isActive():
                        actions.append('hidden')
                    icon.activated.emit(QSystemTrayIcon.DoubleClick)
                    if dialog.isVisible():
                        actions.append('restored')
                    dialog.reject()

            QTimer.singleShot(0, save)
            with patch.object(window._tray, 'icon', icon), patch.object(window._tray, 'shutdown'):
                window.close()
            assert actions == ['cancel', 'tray', 'save', 'hidden', 'restored'], actions
            assert roles == [(True, kind) for kind in ('text', 'text', 'primary', 'text')], roles
            assert not icon.isVisible()
            assert len(list(folder.glob("*.mp4"))) == 1
            assert not list((folder / "replays").glob("*.mp4"))
            assert not window.recorder.sessions and not window.recorder.exports
        finally:
            window.close()
    print("退出仅保存录制、断流收尾、主动回放导出与缓存清理：通过")


if __name__ == "__main__":
    with isolated_window_tasks():
        main()
