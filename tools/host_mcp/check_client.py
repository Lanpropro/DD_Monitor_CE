"""End-to-end client used by the isolated host regression."""
import asyncio
import json
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


BILI_FOLLOW_ACTIONS = {
    'open_bili_follow_import': 'bili_follow_open',
    'get_bili_follow_import_state': 'bili_follow_state',
    'retry_bili_follow_import': 'bili_follow_retry',
    'cancel_bili_follow_import': 'bili_follow_cancel',
}


async def check_bili_follow_tools():
    """Exercise the preview protocol without opening a window or reading a real account."""
    from server import server
    for name, action in BILI_FOLLOW_ACTIONS.items():
        result = {'status': 'loading', 'pages': 2} if action == 'bili_follow_state' else {'accepted': True}
        with patch('server.pipe_request', return_value={'result': result}) as pipe:
            response = await server.call_tool(name, {'pid': 42, 'import': True})
            pipe.assert_awaited_once_with(42, dict(protocol=1, mode='host-mcp', action=action))
            assert json.loads(response[0].text) == result
    with patch('server.pipe_request', return_value={'result': {'selected': 'youtube'}}) as pipe:
        response = await server.call_tool('probe_follow_import_switch', {'pid': 42, 'platform': 'youtube'})
        pipe.assert_awaited_once_with(42, dict(protocol=1, mode='host-mcp', action='bili_follow_switch',
                                               platform='youtube'))
        assert json.loads(response[0].text) == {'selected': 'youtube'}


async def check(pid):
    from server import pipe_request, request
    await check_bili_follow_tools()
    loop = asyncio.get_running_loop()
    with patch.object(loop, 'create_pipe_connection', side_effect=PermissionError()):
        try:
            await request(pid, 'state')
        except ValueError as error:
            assert 'denied access' in str(error)
        else:
            raise AssertionError('Missing pipe permission error')
    async def disconnected(factory, _address):
        protocol = factory()
        protocol.data_received(b'{"status":"armed"}\n')
        protocol.eof_received()
        return type('Transport', (), {'write': lambda *_args: None, 'close': lambda *_args: None})(), protocol

    with patch.object(loop, 'create_pipe_connection', side_effect=disconnected):
        try:
            await pipe_request(pid, dict(protocol=1, mode='playback'))
        except ValueError as error:
            assert 'disconnected before replying' in str(error)
        else:
            raise AssertionError('Missing interrupted capture error')

    with tempfile.TemporaryDirectory(prefix='ddm-mcp-client-') as temporary:
        root = Path(temporary)
        checkout = Path(__file__).resolve().parents[2]
        for name in ('tools/host_mcp/server.py', 'tools/host_mcp/release_startup.py', 'ddm/__init__.py',
                     'ddm/data_paths.py', 'ddm/update_version.py', 'ddm/version.py', 'ddm/diagnostic_startup_request.py'):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(checkout / name, path)
        await check_tools(pid, root)


async def check_tools(pid, root):
    from ddm.diagnostic_startup_request import consume

    params = StdioServerParameters(command=sys.executable, args=[str(root / 'tools/host_mcp/server.py')])
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        tools = await session.list_tools()
        assert {'list_settings_pages', 'get_settings_state', 'open_settings_page', 'close_settings',
                'measure_sidebar_interactions', 'measure_gift_panel_interactions',
                'capture_diagnostics', 'capture_wall_buffers',
                'get_wall_playback_status', 'reconnect_wall_slot',
                'remove_wall_slots', 'undo_wall_removal',
                'list_startup_diagnostics', 'prepare_startup_diagnostics', 'measure_release_startup'} <= {
            tool.name for tool in tools.tools}

        async def call(name, **arguments):
            result = await session.call_tool(name, arguments)
            assert not result.isError, result.content
            return json.loads(result.content[0].text)

        assert pid in (await call('list_instances'))['pids']
        schemas = {tool.name: tool.inputSchema for tool in tools.tools}
        for name in BILI_FOLLOW_ACTIONS:
            assert set(schemas[name]['properties']) == {'pid'} and schemas[name]['required'] == ['pid']
            assert schemas[name]['properties']['pid']['type'] == 'integer'
        switch = schemas['probe_follow_import_switch']
        assert set(switch['required']) == {'pid', 'platform'}
        assert set(switch['properties']['platform']['enum']) == {'youtube', 'legacy_config', 'bilibili'}
        assert (await session.call_tool('probe_follow_import_switch', {'pid': pid, 'platform': 'other'})).isError
        invalid_build = await session.call_tool('measure_release_startup', {'build': '../outside'})
        assert invalid_build.isError and 'directory name' in invalid_build.content[0].text
        modes = (await call('list_startup_diagnostics'))['modes']
        assert {'window-resize', 'settings-scroll', 'douyu-deep'} <= set(modes)
        assert (await session.call_tool('prepare_startup_diagnostics', {'mode': 'unknown'})).isError
        assert consume(root) is None
        startup = await call('prepare_startup_diagnostics', mode='window-resize')
        assert consume(root) == startup and consume(root) is None

        folders = await call('capture_diagnostics', pid=pid, mode='folders')
        assert folders['reason'] == 'snapshot-finished' and folders['records'][1]['stage'] == 'folder-snapshot'
        playback = await call('capture_diagnostics', pid=pid, mode='playback', seconds=1)
        assert playback['reason'] == 'limit' and playback['records'][1]['limit_seconds'] == 1
        for mode in ('douyu', 'fullscreen', 'notices', 'overlay-motion'):
            capture = await call('capture_diagnostics', pid=pid, mode=mode, seconds=1)
            assert capture['mode'] == mode and capture['reason'] == 'timeout'
            assert capture['records'][1]['stage'] == 'specialty-start'
            if mode == 'overlay-motion':
                summary = next(row for row in capture['records'] if row['stage'] == mode)
                assert summary['timings_ms']['heartbeat']['calls'] > 0
        drag = await call('measure_main_window_drag', pid=pid, seconds=1)
        assert not drag['driven'] and drag['heartbeat_count'] > 0 and drag['restored'] is None
        assert drag['geometry'][0]['phase'] == 'start' and drag['geometry'][-1]['phase'] == 'end'
        denied = await session.call_tool('drag_main_window', {'pid': pid, 'from_maximized': True})
        assert denied.isError and 'maximized-idle-window-required' in denied.content[0].text
        assert (await session.call_tool('drag_main_window', {'pid': pid, 'from_maximized': 1})).isError
        for trips in (0, 6, True):
            assert (await session.call_tool('drag_main_window', {'pid': pid, 'round_trips': trips})).isError
        sidebar = await call('measure_sidebar_interactions', pid=pid, seconds=1)
        for seconds in (0, 61, True):
            assert (await session.call_tool('measure_gift_panel_interactions',
                                            {'pid': pid, 'seconds': seconds})).isError
        gifts = await call('measure_gift_panel_interactions', pid=pid, seconds=1)
        assert gifts['stage'] == 'gift-panel-summary' and not gifts['selections']
        assert sidebar['pid'] == pid and sidebar['heartbeat']['idle']['intervals'] > 0
        assert sidebar['background_start'] == sidebar['background_end'] == (await call('get_state', pid=pid))['background']
        assert sidebar['duration_ms'] > 0 and sidebar['heartbeat']['idle']['total_ms'] > 0
        assert not sidebar['phases'] and not sidebar['scroll'] and not any(sidebar['drag_outcomes'].values())
        assert (await call('set_pip_picker_visible', pid=pid, visible=True))['visible']
        assert (await call('set_pip_picker_visible', pid=pid, visible=True))['visible']
        assert not (await call('set_pip_picker_visible', pid=pid, visible=False))['visible']
        assert not (await call('get_state', pid=pid))['picture_in_picture']
        state = await call('get_state', pid=pid)
        assert state['slots'][0]['occupied'] and 'live_known' in state['slots'][0]
        assert 'polling' in state['room_status']
        playback = await call('get_wall_playback_status', pid=pid, slot=1)
        assert playback['slot'] == 1 and not playback['resolving'] and 'mpv' in playback
        for name in ('get_wall_playback_status', 'reconnect_wall_slot'):
            assert (await session.call_tool(name, {'pid': pid, 'slot': True})).isError
        empty = await session.call_tool('reconnect_wall_slot', {'pid': pid, 'slot': 3})
        assert empty.isError and 'slot-unavailable' in empty.content[0].text
        assert '2x2' in (await call('list_layouts', pid=pid))['builtin']
        key = 'pane_danmaku_follows_room'
        assert (await call('get_setting_switches', pid=pid, keys=[key]))['switches'][key]
        assert (await session.call_tool('set_wall_chat_follow', {'pid': pid, 'enabled': 1})).isError
        await call('set_layout', pid=pid, layout='custom_grid16')
        saved = await call('save_wall_chat_state', pid=pid)
        try:
            await call('set_wall_chat_follow', pid=pid, enabled=False)
            await call('bind_wall_chat', pid=pid, cell=9, slot=1)
            moved = await call('drag_wall_video', pid=pid, slot=1, row=2, column=2)
            assert moved['state'] == await call('get_wall_chat_state', pid=pid)
        finally:
            restored = await call('restore_wall_chat_state', pid=pid, token=saved['token'])
            assert restored['state'] == saved['state']
        assert (await call('set_layout', pid=pid, layout='2x2'))['state']['orientation'] == 'landscape'
        assert not (await call('list_danmaku_floats', pid=pid))['floats']
        assert (await session.call_tool('open_danmaku_float', {'pid': pid, 'slot': True})).isError
        opened = await call('open_danmaku_float', pid=pid, slot=1)
        try:
            floating, = opened['floats']
            assert opened['sync_ms'] >= 0 and floating['visible']
            assert floating['slots'] == [1] and floating['active_slot'] == 1
            moved = await call('move_danmaku_float', pid=pid, slot=1, x=64, y=80)
            assert (moved['floats'][0]['x'], moved['floats'][0]['y']) == (64, 80)
            resized = await call('resize_danmaku_float', pid=pid, slot=1, width=330, height=245)
            current = await call('list_danmaku_floats', pid=pid)
            assert current['floats'] == resized['floats']
            assert (current['floats'][0]['width'], current['floats'][0]['height']) == (330, 245)
            for seconds in (0, 61):
                assert (await session.call_tool('measure_danmaku_float_interactions',
                                                {'pid': pid, 'seconds': seconds})).isError
            report = await call('measure_danmaku_float_interactions', pid=pid, seconds=1)
            assert report['pid'] == pid and report['stage'] == 'danmaku-float-summary'
            assert report['windows_seen'] == 1
        finally:
            assert not (await call('return_danmaku_float', pid=pid, slot=1))['floats']
        assert (await call('open_picture_in_picture', pid=pid, slots=[1]))['state']['picture_in_picture']
        assert not (await call('close_picture_in_picture', pid=pid))['state']['picture_in_picture']
        assert not (await call('remove_wall_slot', pid=pid, slot=1))['state']['slots'][0]['occupied']
        pages = (await call('list_settings_pages', pid=pid))['pages']
        assert any(row['id'] == 'general' for row in pages)
        invalid = await session.call_tool('open_settings_page', {'pid': pid, 'entry': 'gear', 'page': 'shortcuts'})
        assert invalid.isError and 'invalid-settings-entry' in invalid.content[0].text

        async def wait_for(window, page):
            async with asyncio.timeout(12):
                while True:
                    state = await call('get_settings_state', pid=pid)
                    if (state['window'], state['page'], state['visible']) == (window, page, page is not None):
                        return
                    await asyncio.sleep(.05)

        for entry, window, page in (('monitor', 'worker', 'streamer_defaults'), ('sidebar', 'worker', 'general')):
            try:
                assert (await call('open_settings_page', pid=pid, page=page, entry=entry))['accepted']
                await wait_for(window, page)
                await call('open_settings_page', pid=pid, page='shortcuts')
                await wait_for(window, 'shortcuts')
            finally:
                await call('close_settings', pid=pid)
            await wait_for('closed', None)
        print('PASS stdio discovery, on-demand diagnostics, wall controls and settings navigation', flush=True)


if __name__ == '__main__':
    asyncio.run(check(int(sys.argv[1])))
