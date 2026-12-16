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


async def client(pid, exe, extended):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    for mode, count in [('read', 6), ('diagnose', 7), ('interactive', 18)]:
        args = [] if mode == 'read' else ['--mode', mode]
        params = StdioServerParameters(command=exe, args=args)
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            tools = {t.name for t in (await session.list_tools()).tools}
            assert len(tools) == count and not any('startup' in name for name in tools), tools

            async def call(name, error=False, **args):
                result = await session.call_tool(name, {} if name == 'list_instances' else dict(pid=pid, **args))
                assert result.isError == error, (name, result.content)
                if not error:
                    return json.loads(result.content[0].text)

            assert pid in (await call('list_instances'))['pids']
            assert (await call('get_state'))['slots'][0]['occupied']
            assert 'saved' not in await call('list_layouts')
            assert (await call('list_settings_pages'))['pages']
            for name in ('get_setting_switches', 'get_wall_chat_state'):
                assert (await call(name))['supported'] == extended
            if mode != 'interactive':
                await call('remove_wall_slots', slots=[1], error=True)
                assert (await call('get_state'))['slots'][0]['occupied']
            if mode == 'read':
                await call('capture_diagnostics', mode='playback', error=True)
            elif mode == 'diagnose':
                for scene in ('playback', 'sidebar', 'danmaku-float', 'overlay-motion'):
                    record = await call('capture_diagnostics', mode=scene, seconds=1)
                    assert record['mode'] == scene and 'root' not in record
                await call('capture_diagnostics', mode='playback', first_slot=1, seconds=1, error=not extended)
                await call('capture_diagnostics', mode='playback', seconds=61, error=True)
            else:
                await call('set_layout', layout='2x2')
                await call('remove_wall_slots', slots=[1, 1], error=True)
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
    sys.path.insert(0, str(HERE.parents[1] / 'dev'))
    from selfcheck_main_notices import MainNoticesTests
    from ddm.on_demand_diagnostics import DiagnosticEndpoint
    from PySide6.QtCore import QCoreApplication, QEvent

    test = MainNoticesTests()
    test.setUpClass()
    test.setUp()
    try:
        window = test.window([dict(room_id=str(i), live=False) for i in (101, 102)], offscreen=True)
        with tempfile.TemporaryDirectory() as directory:
            endpoint = DiagnosticEndpoint(window, directory, directory)
            try:
                assert endpoint.listening
                cmd = [os.environ['DDM_MCP_PYTHON'], str(Path(__file__).resolve()), '--client', str(os.getpid()), exe,
                       str(int((HERE.parents[1] / 'ddm/pane_danmaku_mcp.py').exists()))]
                with subprocess.Popen(cmd, cwd=directory) as proc:
                    deadline = time.monotonic() + 100
                    while proc.poll() is None and time.monotonic() < deadline:
                        test.app.processEvents()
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
    if sys.argv[1] == '--client':
        probe = subprocess.run([sys.argv[3]], input=b'', capture_output=True, timeout=30)
        assert probe.returncode == 0 and not probe.stdout and not probe.stderr, probe.stderr
        check_reports()
        asyncio.run(client(int(sys.argv[2]), sys.argv[3], bool(int(sys.argv[4]))))
    else:
        fixture(str(Path(sys.argv[1]).resolve(strict=True)))
