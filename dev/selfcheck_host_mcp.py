"""Exercise the local host pipe and optional real MCP client in an isolated Qt host."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

from selfcheck_main_notices import MainNoticesTests
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtWidgets import QPushButton
from ddm.app import MainWindow
from ddm.bili import StreamResolver
from ddm.on_demand_diagnostics import DiagnosticEndpoint
from ddm.online_ui import UpdateNotice, show_result
from ddm.player import TilePlayer
from ddm.settings_pages import SETTINGS_PAGES


def check_room_lookup(window, call):
    from ddm.bili import StatusPoller
    from ddm.room_configuration import build_rooms

    tile = window.wall.tiles[0]
    original = dict(tile.room)
    try:
        rooms, _ = build_rooms({'rooms': ['101']})
        tile.room.update(rooms[0])
        state = call('state')['result']
        slot = state['slots'][0]
        assert not slot['name_resolved'] and not slot['live_known']
        assert not slot['resolving'] and not slot['has_stream']
        assert not state['room_status']['queued']
        tile.room.update(uname='private-name', live=False, live_known=True)
        slot = call('state')['result']['slots'][0]
        assert slot['name_resolved'] and slot['live_known'] and not slot['live']
        assert 'private-name' not in json.dumps(slot)
    finally:
        tile.room.clear()
        tile.room.update(original)

    platform = SimpleNamespace(label='private-platform', rooms_status=lambda ids: {ids[0]: {'live': True}})
    with patch('ddm.bili._rooms_status_base', return_value=({'101': {'live': False}}, {})), \
            patch('ddm.bili._fill_faces'):
        poller = StatusPoller(['101', '102', 'fixture:3'], platforms={'fixture': platform})
        poller.run()
        result = poller.status_summary
        assert result['requested'] == 3 and result['returned'] == 2 and result['errors'] == 0
        assert result['elapsed_ms'] >= 0
    with patch('ddm.bili._rooms_status_base', side_effect=RuntimeError('private-error')), \
            patch('ddm.bili._fill_faces'):
        poller = StatusPoller(['101'])
        poller.run()
        assert poller.status_summary['errors'] == 1 and poller.status_summary['returned'] == 0
        assert 'private' not in json.dumps(poller.status_summary)


def check_danmaku_floats(window, call):
    panes = window.wall.pane_danmaku
    first, _, third = window.wall.tiles[:3]
    assert call('danmaku_floats')['result'] == dict(floats=[])
    assert call('danmaku_floats', slot=1)['reason'] == 'invalid-request'
    for slot in (0, True, '1', len(window.wall.tiles) + 1):
        assert call('danmaku_float_open', slot=slot)['reason'] == 'invalid-slot'
    assert call('danmaku_float_open', slot=3)['reason'] == 'slot-unavailable'
    assert call('danmaku_float_return', slot=1)['reason'] == 'float-not-found'
    assert call('danmaku_float_open', slot=1, extra=2)['reason'] == 'invalid-request'
    assert call('danmaku_float_move', slot=1, x=12)['reason'] == 'invalid-request'
    assert not panes.floating
    before = panes.state()
    opened = call('danmaku_float_open', slot=1)['result']
    row, = opened['floats']
    assert opened['sync_ms'] >= 0 and row['slots'] == [1] and row['active_slot'] == 1 and row['visible']
    assert call('danmaku_float_open', slot=1)['result']['floats'] == [row]
    panel, = panes.floating
    floating = panes.floating[panel].window
    assert panes.target(panel) is first and panes.floating[panel].cell is None
    for width, height in ((0, 200), (300, False), (300, 1), (2**40, 300)):
        assert call('danmaku_float_resize', slot=1, width=width, height=height)['reason'] == 'invalid-size'
    for x, y in ((0, 1.5), (False, 10), (-2**40, 12)):
        assert call('danmaku_float_move', slot=1, x=x, y=y)['reason'] == 'invalid-position'
    assert call('danmaku_floats')['result']['floats'] == [row]
    resized, = call('danmaku_float_resize', slot=1, width=420, height=320)['result']['floats']
    assert (resized['width'], resized['height']) == (420, 320)
    area = floating.screen().availableGeometry()
    x, y = area.left() + 12, area.top() + 18
    moved, = call('danmaku_float_move', slot=1, x=x, y=y)['result']['floats']
    assert moved == {**resized, 'x': x, 'y': y}
    assert floating.geometry().getRect() == (x, y, 420, 320)

    third.set_room(dict(room_id='202', live=False, supports_live_danmaku=False))
    assert call('danmaku_float_open', slot=3)['reason'] == 'slot-unavailable'
    third.room['supports_live_danmaku'] = True
    assert len(call('danmaku_float_open', slot=3)['result']['floats']) == 2
    other = next(item for item in panes.floating if panes.target(item) is third)
    panes.move_floating_tab(other, floating, 1)
    grouped, = call('danmaku_floats')['result']['floats']
    assert grouped['slots'] == [1, 3] and grouped['active_slot'] == 3
    assert call('danmaku_float_open', slot=1)['result']['floats'] == [grouped]
    with patch.object(panes, 'target', return_value=first):
        assert call('danmaku_float_return', slot=1)['reason'] == 'ambiguous-float'
    remaining, = call('danmaku_float_return', slot=1)['result']['floats']
    assert remaining['slots'] == [3] and floating.tabs.panels() == [other]
    assert not call('danmaku_float_return', slot=3)['result']['floats']
    assert not panes.floating and panes.state() == before
    third.set_room(None)

    window.configure_wall_panes({3: first})
    docked = panes.panels[3]
    assert call('danmaku_float_open', slot=1)['result']['floats'][0]['slots'] == [1]
    assert list(panes.floating) == [docked]
    assert not call('danmaku_float_return', slot=1)['result']['floats']
    assert panes.panels[3] is docked and docked.isVisible()
    panes.reset_preset(window.wall.layout_id)
    window.wall.relayout(force=True)
    assert panes.state() == before


def check_wall_chat(window, call):
    key = 'pane_danmaku_follows_room'
    assert call('setting_switches', keys=['room_id'])['reason'] == 'invalid-switch'
    assert call('setting_switches', keys=key)['reason'] == 'invalid-switch'
    assert call('setting_switches', keys=[key])['result']['switches'] == {key: True}
    assert all(type(value) is bool for value in call('setting_switches', keys=None)['result']['switches'].values())
    assert call('wall_chat_save')['reason'] == 'grid-unavailable'
    assert call('set_layout', layout='custom_grid16')['status'] == 'complete'
    first = window.wall.tiles[0]
    original = first.video_danmaku_overrides
    first.video_danmaku_overrides = {'video_danmaku_size': 43}
    window.sidebar.set_collapsed(True, animate=False)
    saved = call('wall_chat_save')['result']
    assert call('wall_chat_save')['reason'] == 'checkpoint-exists'
    assert call('wall_chat_restore', token='wrong')['reason'] == 'invalid-checkpoint'
    assert call('wall_chat_follow', enabled=1)['reason'] == 'invalid-switch'
    assert call('wall_chat_bind', cell=1, slot=1)['reason'] == 'cell-unavailable'
    assert call('wall_chat_bind', cell=3, slot=True)['reason'] == 'invalid-grid-position'
    assert call('wall_video_drag', slot=1, row=0, column=4)['reason'] == 'invalid-grid-position'
    assert not call('wall_chat_follow', enabled=False)['result']['state']['follows_room']
    assert not call('setting_switches', keys=[key])['result']['switches'][key]
    bound = call('wall_chat_bind', cell=9, slot=1)['result']['state']
    assert bound['panes'][0]['bound_slot'] == 1 and bound['cells'][0]['source'] != '101'
    moved = call('wall_video_drag', slot=1, row=2, column=2)['result']
    assert moved['before'] == bound and moved['state']['cells'][0]['row'] == 2
    assert call('wall_chat_restore', token=saved['token'])['result']['state'] == saved['state']
    assert window.sidebar.collapsed and first.video_danmaku_overrides == {'video_danmaku_size': 43}
    first.video_danmaku_overrides = original
    window.sidebar.set_collapsed(False, animate=False)
    assert call('wall_chat_restore', token=saved['token'])['reason'] == 'invalid-checkpoint'
    assert call('set_layout', layout='2x2')['status'] == 'complete'


def main():
    fixture = MainNoticesTests()
    fixture.setUpClass()
    fixture.setUp()
    try:
        window = fixture.window([{'room_id': str(i), 'live': False} for i in (101, 102)], offscreen=True)
        with tempfile.TemporaryDirectory() as directory:
            endpoint = DiagnosticEndpoint(window, directory, directory)
            try:
                assert endpoint.listening

                def open_request(payload):
                    socket = QLocalSocket()
                    socket.connectToServer(endpoint.server.serverName())
                    assert socket.waitForConnected(1000)
                    socket.write(json.dumps(payload).encode() + b'\n')
                    socket.flush()
                    return socket

                def response(socket):
                    deadline = time.monotonic() + 5
                    while not socket.canReadLine() and time.monotonic() < deadline:
                        fixture.app.processEvents()
                        # Mirror the normal event loop between commands that dispose of floating tabs.
                        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                        time.sleep(.001)
                    assert socket.canReadLine()
                    return json.loads(bytes(socket.readLine()))

                def call(action, **params):
                    return response(open_request(dict(protocol=1, mode='host-mcp', action=action, **params)))

                def capture(mode, seconds=1):
                    return open_request(dict(protocol=1, mode=mode, seconds=seconds))

                def check_specialty(mode, hook, operation, log, seconds=1):
                    original = getattr(*hook)
                    socket = capture(mode, seconds)
                    assert response(socket)['status'] == 'armed', mode
                    assert getattr(*hook) is not original, mode
                    operation()
                    result = response(socket)
                    assert (result['mode'], result['reason']) == (mode, 'timeout'), result
                    assert result['records'][1]['stage'] == 'specialty-start', result
                    contents = (Path(directory) / log).read_text(encoding='utf-8')
                    assert getattr(*hook) is original and endpoint.active is None, mode
                    return contents

                assert call('state')['result']['slots'][0]['occupied']
                check_room_lookup(window, call)
                assert response(capture('douyu', 61))['reason'] == 'invalid-request'
                assert response(capture('notices', True))['reason'] == 'invalid-request'
                assert not any(Path(directory).iterdir())

                assert response(capture('main-window-drag', 1))['reason'] == 'invalid-request'
                assert response(capture('main-window-drag', 24))['reason'] == 'invalid-request'
                for seconds in (1, 24, True):
                    assert response(capture('main-window-drag-maximized', seconds))['reason'] == 'invalid-request'
                assert response(capture('main-window-drag-maximized', 4))['reason'] == 'maximized-idle-window-required'
                original = window.geometry()
                socket = capture('main-window-observe')
                assert response(socket)['status'] == 'armed'
                assert response(capture('main-window-drag', 4))['reason'] == 'capture-busy'
                result = response(socket)
                summary = next(row for row in result['records'] if row['stage'] == 'main-window-summary')
                assert not summary['driven'] and summary['heartbeat_count'] > 0
                assert summary['geometry'][0]['client_dip'] == [window.width(), window.height()]
                assert summary['geometry'][-1]['phase'] == 'end'
                assert summary['resize_count'] == 0 and not summary['geometry_truncated']
                assert window.geometry() == original and endpoint.active is None
                if fixture.app.platformName() == 'offscreen':
                    assert response(capture('main-window-drag', 4))['reason'] == 'normal-idle-window-required'
                    assert endpoint.active is None
                with patch('ddm.main_window_diagnostics.NativeRoute') as route:
                    socket = capture('main-window-drag', 4)
                    assert response(socket)['status'] == 'armed'
                    socket.abort()
                    deadline = time.monotonic() + 2
                    while endpoint.active is not None and time.monotonic() < deadline:
                        fixture.app.processEvents()
                    assert endpoint.active is None
                    route.return_value.restore.assert_called_once_with()
                check_danmaku_floats(window, call)
                check_wall_chat(window, call)

                def toggle_fullscreen():
                    tile = window.wall.tiles[0]
                    tile.fullscreenRequested.emit(tile)
                    assert window._fullscreen_tile is tile
                    window._exit_fullscreen()

                assert '"phase": "fullscreen"' in check_specialty(
                    'fullscreen', (MainWindow, '_on_fullscreen'), toggle_fullscreen,
                    'fullscreen-on-demand.jsonl')

                private_notice = 'PRIVATE_NOTICE_MCP_FIXTURE'
                show_result(window, private_notice, persistent=True)
                close = window._result_notice.findChild(QPushButton, 'NoticeClose')
                notices = check_specialty('notices', (UpdateNotice, 'dismiss'), close.click, 'on-demand.jsonl')
                assert 'button:clicked' in notices and private_notice not in notices

                from PySide6.QtCore import QPoint, Qt
                from PySide6.QtTest import QTest
                from ddm.video_danmaku import VideoDanmaku
                from ddm.video_super_chat import SuperChatOverlay

                def exercise_motion():
                    video = VideoDanmaku(window)
                    video.setGeometry(window.rect())
                    video.active = video.enabled = True
                    video.set_super_chats([dict(kind='super_chat', id=str(i), price=1000,
                                                uname=private_notice, message=private_notice,
                                                end_time=int(time.time()) + 60) for i in range(3)])
                    sc = video.super_chat_overlay
                    QTest.mousePress(sc, Qt.LeftButton, pos=QPoint(70, 18))
                    QTest.mouseMove(sc, QPoint(100, 28))
                    QTest.mouseMove(sc, QPoint(145, 38))
                    QTest.mouseRelease(sc, Qt.LeftButton, pos=QPoint(145, 38))
                    video.set_super_chats([])
                    video.deleteLater()

                    show_result(window, private_notice, kind='live', persistent=True)
                    card = window._result_notice
                    show_result(window, private_notice, kind='live', persistent=True)
                    QTest.qWait(200)
                    card.dismiss()
                    QTest.qWait(400)
                    window._result_notice.dismiss(animate=False)

                with patch('ddm.motion.enabled', return_value=True):
                    motion_log = check_specialty('overlay-motion', (SuperChatOverlay, 'sync'),
                                                 exercise_motion, 'on-demand.jsonl', seconds=2)
                assert private_notice not in motion_log
                summary, = [entry for entry in map(json.loads, motion_log.splitlines())
                            if entry['stage'] == 'overlay-motion']
                stats = summary['timings_ms']
                for metric in ('heartbeat', 'sc.drag', 'sc.drag.gap', 'sc.sync', 'notice.show', 'notice.first_paint',
                               'notice.entry', 'notice.exit', 'notice.dismiss', 'notice.reposition', 'notice.reflow'):
                    assert metric in stats and stats[metric]['calls'] > 0 and stats[metric]['max'] >= 0, stats
                assert stats['notice.show']['calls'] == 2
                assert all(isinstance(value, (int, float)) for row in stats.values() for value in row.values())

                resolver = SimpleNamespace(room_id='douyu:fixture', quality=2, codec='h264', preview=False,
                                           source_offset=0, is_cancelled=lambda: False)
                source = ('https://fixture.invalid/live?token=PRIVATE_TOKEN', 2, 'douyu')
                def resolve_douyu():
                    assert StreamResolver._platform_play_url(resolver) == source

                with patch.object(StreamResolver, '_platform_play_url', return_value=source):
                    douyu = check_specialty('douyu', (StreamResolver, '_platform_play_url'), resolve_douyu,
                                            'douyu-on-demand.jsonl')
                assert all(stage in douyu for stage in ('source.request', 'source.result', 'capture-stop'))
                assert 'fixture.invalid' in douyu and 'PRIVATE_TOKEN' not in douyu
                for mode, owner, name in (('douyu', TilePlayer, '_check'),
                                          ('overlay-motion', SuperChatOverlay, 'sync')):
                    original = getattr(owner, name)
                    socket = capture(mode, seconds=60)
                    assert response(socket)['status'] == 'armed'
                    assert getattr(owner, name) is not original
                    assert response(capture('notices'))['reason'] == 'capture-busy'
                    socket.abort()
                    deadline = time.monotonic() + 2
                    while endpoint.active is not None and time.monotonic() < deadline:
                        fixture.app.processEvents()
                        time.sleep(.001)
                    assert endpoint.active is None and getattr(owner, name) is original

                layer = window.skin_controller.layer
                assert call('state')['result']['background']['kind'] == 'none'
                pages = call('settings_pages')['result']['pages']
                assert call('pip_picker', visible=1)['reason'] == 'invalid-visibility'
                socket = capture('sidebar-performance', seconds=2)
                assert response(socket)['status'] == 'armed'
                window.update()
                layer.grab()
                assert call('pip_picker', visible=True)['result']['visible']
                report = next(row for row in response(socket)['records'] if row['stage'] == 'sidebar-performance')
                assert report['background_start'] == report['background_end']
                assert report['paint']['background-paint']['calls'] > 0
                assert report['paint']['window-update']['calls'] > 0
                assert 'paint_background' not in vars(layer) and 'event' not in vars(window)
                assert len(report['picker_first_paint_ms']) == 1 and report['phases']['picker-choice']['calls'] > 0
                assert not call('pip_picker', visible=False)['result']['visible']
                assert pages == [dict(id=key, label=label) for key, label in SETTINGS_PAGES]
                assert call('settings_state')['result'] == dict(window='closed', visible=False, page=None)
                assert call('settings_open', page=[], entry='sidebar')['reason'] == 'unknown-settings-page'
                assert call('settings_open', page='general', entry='monitor')['reason'] == 'invalid-settings-entry'
                assert call('settings_close')['result']['accepted']
                assert 'portrait_main4' in call('layouts')['result']['builtin']
                assert call('set_layout', layout='INVALID')['status'] == 'error'
                assert call('remove', slot=0)['reason'] == 'invalid-slot'
                assert call('remove', slot=True)['reason'] == 'invalid-slot'
                assert call('remove_slots', slots=[1, 1])['reason'] == 'invalid-slot'
                assert call('undo_remove')['reason'] == 'undo-unavailable'
                assert response(open_request(dict(protocol=1, mode='playback', first_slot=True)))['reason'] == 'invalid-request'
                socket = open_request(dict(protocol=1, mode='playback', first_slot=2, seconds=1))
                assert response(socket)['status'] == 'armed' and response(socket)['status'] == 'complete'
                assert call('remove', slot=1, extra=2)['reason'] == 'invalid-request'
                assert call('open_pip', slots=[1, 1])['reason'] == 'invalid-pip-slots'
                window.sidebar.layoutChosen.emit('1x2')
                assert call('state')['result']['last_layout_change']['layout'] == '1x2'
                state = call('set_layout', layout='portrait_main4')['result']['state']
                assert state['orientation'] == 'portrait' and state['last_layout_change']['sync_ms'] >= 0
                assert call('open_pip', slots=[1])['result']['state']['picture_in_picture']
                assert call('remove', slot=1)['reason'] == 'slot-unavailable'
                assert call('danmaku_float_open', slot=1)['reason'] == 'host-busy'
                socket = capture('sidebar-performance', seconds=2)
                assert response(socket)['status'] == 'armed'
                assert not call('close_pip')['result']['state']['picture_in_picture']
                phases = next(row['phases'] for row in response(socket)['records']
                              if row['stage'] == 'sidebar-performance')
                for phase in ('pip-return', 'pip-return-attach', 'pip-return-layout', 'pip-return-show'):
                    assert phases[phase]['calls'] == 1
                tile = window.wall.tiles[0]
                window._pending_capture[tile] = True
                try:
                    assert call('remove', slot=1)['reason'] == 'slot-recording'
                finally:
                    del window._pending_capture[tile]
                before = [slot.room.get('room_id') for slot in window.wall.tiles]
                assert call('remove_slots', slots=[1, 2])['status'] == 'complete'
                assert not any(slot.room.get('room_id') for slot in window.wall.tiles[:2])
                assert call('undo_remove')['status'] == 'complete'
                assert [slot.room.get('room_id') for slot in window.wall.tiles] == before
                assert not call('remove', slot=1)['result']['state']['slots'][0]['occupied']
                assert window.wall_removal.can_undo() and window.wall_removal.undo()
                if python := os.environ.get('DDM_MCP_PYTHON'):
                    client = Path(__file__).resolve().parents[1] / 'tools/host_mcp/check_client.py'
                    with subprocess.Popen([python, str(client), str(os.getpid())]) as process:
                        deadline = time.monotonic() + 45
                        while process.poll() is None and time.monotonic() < deadline:
                            fixture.app.processEvents()
                            time.sleep(.005)
                        if process.poll() is None:
                            process.kill()
                        assert process.wait() == 0, 'stdio MCP client failed'
            finally:
                endpoint.close()
    finally:
        fixture.doCleanups()


if __name__ == '__main__':
    main()
