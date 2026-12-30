"""End-to-end tests against our own offline Qt fixture, never a selected user instance."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import tomllib

HERE = Path(__file__).resolve().parent


def check_reports():
    import portable_summary as reports
    from portable import configs
    from unittest.mock import AsyncMock, patch
    from portable_interaction import remove_wall_slots

    path = Path('C:/测试 MCP/DDMonitorMCP.exe')
    conf = configs(path, 'diagnose')
    entry = tomllib.loads(conf['codex.toml'])['mcp_servers']['dd-monitor-ce']
    for name in ('cursor.json', 'claude.json'):
        client = json.loads(conf[name])['mcpServers']['dd-monitor-ce']
        assert client['command'] == entry['command'] == str(path)
        assert client['args'] == entry['args'] == ['--mode', 'diagnose']
    secret = 'private-fixture'
    row = dict(slot=0, state='playing', source=secret, room_id=secret, failure=secret,
               properties={'cache-speed': 500, 'time-pos': secret, 'url': secret})
    data = dict(root=secret, reason='limit', records=[dict(stage='playback-sample', players=[row])])
    result = reports.capture('playback', data)
    assert result['samples'][0]['players'][0]['slot'] == 1
    assert result['samples'][0]['players'][0]['properties'] == {'cache-speed': 500}
    assert secret not in json.dumps(result)
    state = reports.wall(dict(layout=secret, orientation='portrait', slots=[row]), [])
    assert state['layout'] == 'custom' and secret not in json.dumps(state)
    with patch('host_pipe.request', new_callable=AsyncMock, return_value={}) as request:
        asyncio.run(remove_wall_slots(1, [1, 2]))
        request.assert_awaited_once_with(1, 'remove_slots', slots=[1, 2])

    sample = dict(row, mpv={'route': secret, 'position_seconds': 3, 'path': secret}, youtube={'id': secret})
    assert reports.slot_status(sample)['mpv'] == {'position_seconds': 3}
    assert reports.follow_progress(dict(status=secret, uid=secret, pages=1)) == {'status': 'unknown', 'pages': 1}
    observation = reports.window_drag(dict(records=[dict(stage='main-window-summary', players=[sample],
        geometry=[secret], heartbeat_ms={'p95': 10, 'screen': secret})]))
    assert observation['heartbeat_ms'] == {'p95': 10}
    for data in (reports.slot_status(sample), observation,
                 reports.wall(dict(layout=secret, orientation='unknown', slots=[row],
                                   background=dict(renderer=secret), room_status=dict(last=dict(uid=secret))), [])):
        assert secret not in json.dumps(data)

    import portable_logs as logs
    rows = ['2026-12-17 02:00:00,001 INFO ddm.output: [启动] 日志已开启',
            '2026-12-17 02:00:00,002 WARNING ddm.output: [启动] 配置加载 5 ms | 房间占位 6 ms | 界面构建 7 ms | 窗口显示 20 ms',
            '2026-12-17 02:00:00,003 ERROR ddm.output: ValueError: ' + secret,
            '2026-12-17 02:00:00,004 WARNING ddm.output: Traceback (most recent call last):']
    recent = logs.history(rows, logs.datetime(2026, 12, 17, 2).timestamp())
    assert recent['startup_ms']['main_to_show_ms'] == 20 and recent['traceback_count'] == 1
    assert recent['recent'][0]['kind'] == 'ValueError' and secret not in json.dumps(recent)
    assert logs.history(rows + rows, 0)['startup_ms'] is None
    stack = logs.history(['2026-12-17 02:00:00,003 ERROR root: failed', 'Traceback (most recent call last):',
                          '  File ' + secret, 'TimeoutError: ' + secret], 0)
    assert stack['recent'][0]['kind'] == 'TimeoutError' and secret not in json.dumps(stack)
    assert logs.history(rows, time.time() + 10**10)['error_lines'] == 0
    for path in [r'\\example.invalid\logs', r'\\?\C:\logs', r'C:\logs\..\other', 'relative']:
        try:
            logs.local(Path(path))
        except ValueError:
            pass
        else:
            raise AssertionError(path)
    data = dict(phase='fullscreen', session='new', action='enter', call_ms=3, functions=[secret],
                stages={secret: {}, 'WallGrid.relayout': {'max_ms': 2, 'source': secret}})
    result = logs.transitions(['broken', json.dumps(dict(data, session='old')), json.dumps(data)], 'new')
    assert len(result['transitions']) == 1 and secret not in json.dumps(result)
    assert result['transitions'][0]['stages']['WallGrid.relayout'] == {'max_ms': 2}
    for mode, stage in [('drag', 'drag-event'), ('notices', 'sample'), ('dock-hover', 'dock-hover-mismatch')]:
        row = dict(stage=stage, event=secret, reason=secret, text=secret, position=secret, nativeHit=secret)
        assert secret not in json.dumps(reports.interactions(mode, [row]))


async def compare(pid, call, expect_drag_unavailable):
    """Compare protocol evidence from the development server and the packaged client."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    params = StdioServerParameters(command=sys.executable, args=[str(HERE / 'server.py')])
    async with stdio_client(params) as streams, ClientSession(*streams) as dev:
        await dev.initialize()

        async def raw(name, **args):
            result = await dev.call_tool(name, dict(pid=pid, **args))
            assert not result.isError, result.content
            return json.loads(result.content[0].text)

        wall = await call('get_state')
        other = await raw('get_state')
        assert all(wall[k] == other[k] for k in ('layout', 'playing', 'picture_in_picture'))
        assert [s['occupied'] for s in wall['slots']] == [s['occupied'] for s in other['slots']]
        for mode, tool, field in [('sidebar', 'measure_sidebar_interactions', 'phases'),
                                  ('danmaku-float', 'measure_danmaku_float_interactions', 'windows_seen')]:
            ref = await raw(tool, seconds=1)
            actual = await call('capture_diagnostics', mode=mode, seconds=1)
            assert field in ref and field in actual
            if mode == 'danmaku-float':
                assert ref[field] == actual[field]
            print('PASS developer vs exe', mode, flush=True)
        for mode in ('playback', 'overlay-motion', 'folders', 'notices', 'fullscreen', 'drag', 'dock-hover'):
            args = {} if mode in ('folders', 'drag', 'dock-hover') else {'seconds': 2}
            if mode == 'drag' and expect_drag_unavailable:
                result = await call('capture_diagnostics', mode=mode)
                assert result['supported'] is False and result['reason'] == 'drag-observer-unavailable', result
                print('PASS unsupported drag reported (v1.1.7)', flush=True)
                continue
            source = await raw('capture_diagnostics', mode=mode, **args)
            rows = source['records']
            result = await call('capture_diagnostics', mode=mode, **args)
            assert 'root' not in result and 'session' not in result
            if mode == 'playback':
                assert any(r['stage'] == 'playback-sample' for r in rows) and result['samples']
            elif mode == 'overlay-motion':
                assert any(r['stage'] == 'overlay-motion' for r in rows) and 'timings_ms' in result
            elif mode == 'folders':
                ref = next(r['state'] for r in rows if r['stage'] == 'folder-snapshot')
                assert result['mismatches'] == ref['mismatches']
            elif mode == 'notices':
                assert 'UpdateNotice.dismiss:after' in {r['stage'] for r in rows} & {r['stage'] for r in result['events']}
            elif mode == 'fullscreen':
                from portable_logs import fullscreen
                expected = ['enter', 'exit']
                assert [r['action'] for r in fullscreen(source)['transitions']] == expected
                assert [r['action'] for r in result['transitions']] == expected
                assert all(t['call_ms'] >= 0 and t['stages'] for t in result['transitions'])
            elif mode == 'drag':
                assert 'internal-drag-ended' in {r['stage'] for r in rows} & {r['stage'] for r in result['events']}
            else:
                assert source['reason'] == 'timeout' and result['timed_out']
                assert result['pointer_changes'] >= 1 and result['mismatch'] is None
            print('PASS developer vs exe', mode, flush=True)


def exercise(window, observer):
    from PySide6.QtCore import QMimeData, QPoint, QTimer
    from PySide6.QtGui import QPixmap
    from ddm.online_ui import ResultNotice
    if getattr(observer, 'mode', None) == 'fullscreen':
        window._on_fullscreen(window.wall.tiles[0])
        QTimer.singleShot(750, window, window._exit_fullscreen)
    elif getattr(observer, 'mode', None) == 'notices':
        notice = ResultNotice(window)
        notice.show_message('fixture')
        QTimer.singleShot(200, notice, notice.dismiss)
    elif type(observer).__name__ == 'OneDrag':
        drag = window.sidebar.drag_session
        drag.start(window.sidebar, QMimeData(), QPixmap(), QPoint(), QPoint())
        drag.cancel()
    elif type(observer).__name__ == 'DockHoverTrace':
        # Exercise the native timeout branch without two minutes of idle waiting in the fixture.
        observer.sample_pointer()
        observer.started -= 61


async def verify_grants(exe):
    from unittest.mock import AsyncMock, patch
    import portable_interaction as actions
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    with patch('host_pipe.request', new_callable=AsyncMock, return_value={'accepted': True}) as request:
        assert await actions.reconnect_wall_slot(42, 3) == {'accepted': True}
        request.assert_awaited_once_with(42, 'wall_reconnect', slot=3)
        await actions.open_bili_follow_import(42)
        request.assert_awaited_with(42, 'bili_follow_open')
        await actions.retry_bili_follow_import(42)
        request.assert_awaited_with(42, 'bili_follow_retry')
        request.return_value = {'accepted': False}
        assert await actions.cancel_bili_follow_import(42) == {'accepted': False}
        request.assert_awaited_with(42, 'bili_follow_cancel')
        request.return_value = {'status': 'cooldown', 'retry_seconds': 8, 'user': 'private-fixture'}
        assert await actions.get_bili_follow_import_state(42) == {'status': 'cooldown', 'retry_seconds': 8}
        request.assert_awaited_with(42, 'bili_follow_state')

    reconnect = {'reconnect_wall_slot'}
    preview = {'open_bili_follow_import', 'get_bili_follow_import_state',
               'retry_bili_follow_import', 'cancel_bili_follow_import'}
    for flags, expected in [(['--allow-reconnect'], reconnect), (['--allow-follow-preview'], preview),
                            (['--allow-reconnect', '--allow-follow-preview'], reconnect | preview)]:
        denied = subprocess.run([exe, '--mode', 'diagnose', *flags], input=b'', capture_output=True, timeout=30)
        assert denied.returncode == 2, denied.stderr
        params = StdioServerParameters(command=exe, args=['--mode', 'interactive', *flags])
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            tools = {t.name: t for t in (await session.list_tools()).tools}
            assert tools.keys() & (preview | reconnect) == expected
            for name in expected & (reconnect | {'open_bili_follow_import', 'retry_bili_follow_import'}):
                assert tools[name].annotations.openWorldHint
    print('PASS independent grants, combined grants and invalid modes', flush=True)


async def client(pid, exe, extended, current, expect_drag_unavailable):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    counts = {'read': 8, 'diagnose': 10, 'interactive': 22}
    # A fresh host per permission level keeps playback and window state independent.
    # Leave this unset for the full sequence, including the known host teardown case.
    selected = os.environ.get('DDM_MCP_TEST_MODE')
    if selected is not None:
        counts = {selected: counts[selected]}
    for mode, count in counts.items():
        args = [] if mode == 'read' else ['--mode', mode]
        params = StdioServerParameters(command=exe, args=args)
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            tools = {t.name for t in (await session.list_tools()).tools}
            assert 'reconnect_wall_slot' not in tools and not any('bili_follow' in name for name in tools)
            assert ('drag_main_window' in tools) == (mode == 'interactive')
            assert len(tools) == count and not any('startup' in name for name in tools), tools

            async def call(name, error=False, **args):
                result = await session.call_tool(name, {} if name == 'list_instances' else dict(pid=pid, **args))
                assert result.isError == error, (name, result.content)
                if not error:
                    return json.loads(result.content[0].text)

            features = await call('capabilities')
            assert features['inferred']['undo'] == features['inferred']['batch_removal'] == extended
            assert not features['allow_reconnect'] and not features['allow_follow_preview']
            assert features['mode'] == mode and 'douyu' not in features['capture_modes']
            assert len(features['capture_modes']) == (0 if mode == 'read' else 10)
            assert pid in (await call('list_instances'))['pids']
            assert (await call('get_state'))['slots'][0]['occupied']
            status = await call('get_wall_playback_status', slot=1)
            assert status['supported'] == current, status
            if current:
                assert status['slot'] == 1 and not status['live'] and 'mpv' in status
            await call('get_wall_playback_status', slot=0, error=True)
            assert 'saved' not in await call('list_layouts')
            assert (await call('list_settings_pages'))['pages']
            for name in ('get_setting_switches', 'get_wall_chat_state'):
                assert (await call(name))['supported'] == extended
            if mode != 'interactive':
                await call('remove_wall_slots', slots=[1], error=True)
                assert (await call('get_state'))['slots'][0]['occupied']
            if mode == 'read':
                await call('capture_diagnostics', mode='playback', error=True)
                await call('recent_diagnostics', error=True)
            elif mode == 'diagnose':
                await call('capture_diagnostics', mode='douyu', error=True)
                await call('capture_diagnostics', mode='drag', seconds=1, error=True)
                log = await call('recent_diagnostics')
                assert log['available'] and log['recent'][0]['kind'] == 'RuntimeError' and 'private-fixture' not in json.dumps(log)
                await compare(pid, call, expect_drag_unavailable)
                if current:
                    report = await call('capture_diagnostics', mode='main-window-observe', seconds=1)
                    assert not report['driven'] and 'heartbeat_count' in report and 'geometry' not in report
                await call('capture_diagnostics', mode='playback', first_slot=1, seconds=1, error=not extended)
                await call('capture_diagnostics', mode='playback', seconds=61, error=True)
            else:
                await call('drag_main_window', round_trips=6, error=True)
                await call('set_layout', layout='2x2')
                await call('remove_wall_slots', slots=[1, 1], error=True)
                await call('danmaku_float', action='open', slot=1)
                await call('danmaku_float', action='move', slot=1, x=64, y=80)
                await call('danmaku_float', action='resize', slot=1, width=330, height=245)
                floating, = (await call('get_state'))['floats']
                assert floating['width'] == 330 and floating['active_slot'] == 1
                await call('danmaku_float', action='return', slot=1)
                assert not (await call('get_state'))['floats']
                await call('picture_in_picture', action='open', slots=[1])
                assert (await call('get_state'))['picture_in_picture']
                await call('picture_in_picture', action='close')
                assert not (await call('get_state'))['picture_in_picture']
                try:
                    await call('settings_window', page='general')
                    async with asyncio.timeout(12):
                        while (await call('get_state'))['settings']['page'] != 'general':
                            await asyncio.sleep(.05)
                finally:
                    await call('settings_window')
                async with asyncio.timeout(12):
                    while (await call('get_state'))['settings']['window'] != 'closed':
                        await asyncio.sleep(.05)
                print('PASS settings, floating chat and PiP', flush=True)
                if extended:
                    await call('set_layout', layout='custom_grid16')
                    saved = await call('save_wall_chat_state')
                    await call('set_wall_chat_follow', enabled=False)
                    await call('bind_wall_chat', cell=9, slot=1)
                    await call('drag_wall_video', slot=1, row=2, column=2)
                    await call('restore_wall_chat_state', token=saved['token'])
                    await call('set_layout', layout='2x2')
                await call('remove_wall_slots', slots=[1, 2], error=not extended)
                slots = (await call('get_state'))['slots'][:2]
                assert all(s['occupied'] == (not extended) for s in slots)
                if extended:
                    await call('undo_wall_removal')
                    assert all(s['occupied'] for s in (await call('get_state'))['slots'][:2])
                await call('remove_wall_slots', slots=[1])
                assert not (await call('get_state'))['slots'][0]['occupied']
                await call('undo_wall_removal', error=not extended)
                assert (await call('get_state'))['slots'][0]['occupied'] == extended
            print('PASS', mode, len(tools), 'extended', extended, flush=True)


def fixture(exe):
    root = Path(os.environ.get('DDM_MCP_TEST_HOST', HERE.parents[1])).resolve()
    sys.path[:0] = [str(root / 'dev'), str(root)]
    from selfcheck_main_notices import MainNoticesTests
    from ddm.on_demand_diagnostics import DiagnosticEndpoint
    from PySide6.QtCore import QCoreApplication, QEvent, QTimer

    test = MainNoticesTests()
    test.setUpClass()
    test.setUp()
    try:
        window = test.window([dict(room_id=str(i), live=False) for i in (101, 102)], offscreen=True)
        with tempfile.TemporaryDirectory() as directory:
            logs = Path(directory) / 'logs'
            logs.mkdir()
            stamp = time.strftime('%Y-%m-%d %H:%M:%S') + ',999'
            (logs / f'ddm-{stamp[:10]}.log').write_text(stamp + ' ERROR ddm: RuntimeError: private-fixture')
            endpoint = DiagnosticEndpoint(window, logs, directory)
            observed = None
            try:
                assert endpoint.listening
                cmd = [os.environ['DDM_MCP_PYTHON'], str(Path(__file__).resolve()), '--client', str(os.getpid()), exe,
                       str(int((root / 'ddm/pane_danmaku_mcp.py').exists())),
                       str(int((root / 'ddm/wall_playback_mcp.py').exists())),
                       str(int('--expect-drag-unavailable' in sys.argv[2:]))]
                QTimer.singleShot(85000, window, lambda: endpoint.window._local_settings_dialog.reject()
                                  if getattr(endpoint.window, '_local_settings_dialog', None) else None)
                with subprocess.Popen(cmd, cwd=directory) as proc:
                    deadline = time.monotonic() + 100
                    while proc.poll() is None and time.monotonic() < deadline:
                        test.app.processEvents()
                        active = endpoint.active
                        if active and active['identity'] != observed and active['observer'] is not None:
                            observed = active['identity']
                            exercise(window, active['observer'])
                        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                        time.sleep(.005)
                    if proc.poll() is None:
                        proc.kill()
                    assert proc.wait() == 0
            finally:
                endpoint.close()
    finally:
        test.doCleanups()


if __name__ == '__main__':
    if sys.argv[1] == '--grants':
        check_reports()
        asyncio.run(verify_grants(str(Path(sys.argv[2]).resolve(strict=True))))
    elif sys.argv[1] == '--client':
        from portable import VERSION
        exe = Path(sys.argv[3])
        actual = subprocess.check_output([str(exe), '--version'], timeout=30).decode().strip()
        assert actual == VERSION == json.loads((exe.parent / 'build.json').read_text('utf8'))['version']
        assert (exe.parent / 'README.md').read_text('utf8').startswith(f'# DD监控室CE MCP {VERSION} ')
        probe = subprocess.run([sys.argv[3]], input=b'', capture_output=True, timeout=30)
        assert probe.returncode == 0 and not probe.stdout and not probe.stderr, probe.stderr
        check_reports()
        asyncio.run(client(int(sys.argv[2]), sys.argv[3], *(bool(int(v)) for v in sys.argv[4:7])))
    else:
        fixture(str(Path(sys.argv[1]).resolve(strict=True)))
