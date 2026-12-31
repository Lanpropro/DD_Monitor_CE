"""Windows stdio MCP server for the DD Monitor CE host."""
import asyncio
import json
import os
from pathlib import Path
import sys
from typing import Literal

from mcp.server.fastmcp import FastMCP
from pydantic import StrictBool, StrictInt

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ddm import diagnostic_startup_request

server = FastMCP('DD Monitor CE host')
PREFIX = 'DDMonitorCE-diagnostics-'


async def request(pid, action, **args):
    response = await pipe_request(pid, dict(protocol=1, mode='host-mcp', action=action, **args))
    return response['result']


async def pipe_request(pid, payload, timeout=15):
    if type(pid) is not int or pid <= 0:
        raise ValueError('Invalid host PID')
    reader = asyncio.StreamReader(limit=1024 * 1024)
    protocol = asyncio.StreamReaderProtocol(reader)
    loop = asyncio.get_running_loop()
    try:
        async with asyncio.timeout(timeout):
            transport, _ = await loop.create_pipe_connection(lambda: protocol, rf'\\.\pipe\{PREFIX}{pid}')
            try:
                transport.write(json.dumps(payload).encode('utf-8') + b'\n')
                line = await reader.readline()
                if line and json.loads(line).get('status') == 'armed':
                    line = await reader.readline()
            finally:
                transport.close()
    except TimeoutError as error:
        raise ValueError('Host timed out. Read state before retrying an action.') from error
    except PermissionError as error:
        raise ValueError('Windows denied access to the host pipe. Check the host and client user contexts.') from error
    except OSError as error:
        raise ValueError('Host pipe unavailable. Refresh list_instances.') from error
    if not line:
        raise ValueError('Host disconnected before replying')
    response = json.loads(line)
    if response.get('status') != 'complete':
        reason = response.get('reason', 'unknown-error')
        if reason == 'invalid-request':
            raise ValueError('Host rejected the request. Restart an updated host for MCP support.')
        raise ValueError(reason)
    return response


@server.tool()
async def capture_diagnostics(
    pid: int,
    mode: Literal['folders', 'drag', 'playback', 'dock-hover', 'douyu', 'fullscreen', 'notices', 'overlay-motion'],
    seconds: int | None = None,
) -> dict:
    """Capture an already-running host. Douyu, fullscreen, notices, overlay-motion and playback accept 1–60 seconds.

    Folders is an immediate snapshot and drag observes one attempt. Drag and dock-hover are limited to 60 seconds.
    Douyu samples the current route and upcoming requests without replacing the transport.
    Overlay-motion aggregates numeric SC drag and live toast timings only, without text or screenshots.
    """
    if seconds is not None and not 1 <= seconds <= 60:
        raise ValueError('Capture duration must be 1–60 seconds')
    payload = dict(protocol=1, mode=mode)
    if mode in ('douyu', 'fullscreen', 'notices', 'overlay-motion'):
        payload['seconds'] = seconds = 30 if seconds is None else seconds
    elif mode == 'playback':
        payload['seconds'] = seconds = 60 if seconds is None else seconds
    else:
        seconds = 60
    reply = await pipe_request(pid, payload, seconds + 15)
    if reply['reason'] == 'capture-error':
        raise ValueError('Host could not start the capture')
    return reply


@server.tool()
def list_startup_diagnostics() -> dict:
    """List source-checkout diagnostics that must be armed before the next normal launch."""
    return {'modes': diagnostic_startup_request.available_modes(ROOT)}


@server.tool()
def measure_release_startup(build: str) -> dict:
    """Time launch to the first visible main window of a local packaged build, using a clean private profile."""
    from release_startup import measure
    return measure(ROOT, build)


@server.tool()
def prepare_startup_diagnostics(mode: str) -> dict:
    """Arm a single source startup capture for ten minutes. The user exits normally and runs run.cmd.

    A newer request replaces the pending one. This tool neither launches nor closes the application.
    The started host reports the matching request_id through get_state.
    """
    return diagnostic_startup_request.prepare(ROOT, mode)


async def measure_interactions(pid, seconds, mode, stage):
    if not 1 <= seconds <= 60:
        raise ValueError('Capture duration must be 1–60 seconds')
    reply = await pipe_request(pid, dict(protocol=1, mode=mode, seconds=seconds), seconds + 15)
    for row in reply['records']:
        if row['stage'] == stage:
            return row
    raise ValueError(reply['reason'])


@server.tool()
async def measure_main_window_drag(pid: StrictInt, seconds: StrictInt = 15) -> dict:
    """Observe manual main-window dragging for 1–60 seconds. Does not move windows or read chat text."""
    return await measure_interactions(pid, seconds, 'main-window-observe', 'main-window-summary')


@server.tool()
async def drag_main_window(pid: StrictInt, round_trips: StrictInt = 2, from_maximized: StrictBool = False) -> dict:
    """Move an idle visible host to another screen and back 1–5 times (4 s each), without mouse input.
    Default requires a normal window. With from_maximized=True, require a maximized host, temporarily
    restore it and maximize again after the route. This does not emulate a physical title-bar gesture.
    Reports size changes, crossing delays, heartbeat, playback continuity and visible overlay samples.
    """
    if not 1 <= round_trips <= 5:
        raise ValueError('round_trips must be 1–5')
    mode = 'main-window-drag-maximized' if from_maximized else 'main-window-drag'
    return await measure_interactions(pid, round_trips * 4, mode, 'main-window-summary')


@server.tool()
async def measure_sidebar_interactions(pid: int, seconds: int = 30) -> dict:
    """Measure UI heartbeats, background painting, window updates and sidebar gestures for 1–60 seconds."""
    return await measure_interactions(pid, seconds, 'sidebar-performance', 'sidebar-performance')


@server.tool()
async def measure_danmaku_float_interactions(pid: StrictInt, seconds: StrictInt = 30) -> dict:
    """Observe floating chat moves, resizing and rendering for 1–60 seconds without collecting chat text."""
    return await measure_interactions(pid, seconds, 'danmaku-float', 'danmaku-float-summary')


@server.tool()
async def measure_gift_panel_interactions(pid: StrictInt, seconds: StrictInt = 30) -> dict:
    """Observe gift panel selection, card construction and first paint for 1–60 seconds. Read-only."""
    return await measure_interactions(pid, seconds, 'gift-panel', 'gift-panel-summary')


@server.tool()
async def get_setting_switches(pid: StrictInt, keys: list[str] | None = None) -> dict:
    """Read effective host boolean settings. Omit keys for all declared switches."""
    return await request(pid, 'setting_switches', keys=keys)


@server.tool()
async def get_wall_chat_state(pid: StrictInt) -> dict:
    """Read one-based cells, slots, grid positions, chat bindings and process-local source IDs."""
    return await request(pid, 'wall_chat')


@server.tool()
async def save_wall_chat_state(pid: StrictInt) -> dict:
    """Checkpoint the current custom grid, chat bindings and follow switch in this process."""
    return await request(pid, 'wall_chat_save')


@server.tool()
async def restore_wall_chat_state(pid: StrictInt, token: str) -> dict:
    """Restore the checkpoint on the same custom grid with the same rooms."""
    return await request(pid, 'wall_chat_restore', token=token)


@server.tool()
async def set_wall_chat_follow(pid: StrictInt, enabled: StrictBool) -> dict:
    """Set independent chat following on a custom grid. False keeps the original position."""
    return await request(pid, 'wall_chat_follow', enabled=enabled)


@server.tool()
async def bind_wall_chat(pid: StrictInt, cell: StrictInt, slot: StrictInt) -> dict:
    """Link a docked chat or an empty grid cell to a video slot. Both indexes start at one."""
    return await request(pid, 'wall_chat_bind', cell=cell, slot=slot)


@server.tool()
async def drag_wall_video(pid: StrictInt, slot: StrictInt, row: StrictInt, column: StrictInt) -> dict:
    """Drop a video at the center of a custom-grid unit. All indexes start at one."""
    return await request(pid, 'wall_video_drag', slot=slot, row=row, column=column)


@server.tool()
async def get_wall_playback_status(pid: StrictInt, slot: StrictInt) -> dict:
    """Read one occupied main-wall slot's cached resolver, MPV and failure state. Slots start at one."""
    return await request(pid, 'wall_playback_status', slot=slot)


@server.tool()
async def reconnect_wall_slot(pid: StrictInt, slot: StrictInt) -> dict:
    """Request a fresh stream and reconnect one visible, non-recording main-wall slot. Slots start at one."""
    return await request(pid, 'wall_reconnect', slot=slot)


@server.tool()
async def list_danmaku_floats(pid: StrictInt) -> dict:
    """List floating chat tabs by one-based wall slot and window geometry in Qt logical pixels."""
    return await request(pid, 'danmaku_floats')


@server.tool()
async def open_danmaku_float(pid: StrictInt, slot: StrictInt) -> dict:
    """Open floating chat for an occupied one-based video slot."""
    return await request(pid, 'danmaku_float_open', slot=slot)


@server.tool()
async def move_danmaku_float(pid: StrictInt, slot: StrictInt, x: StrictInt, y: StrictInt) -> dict:
    """Move the chat window containing this one-based slot to global logical coordinates (top left)."""
    return await request(pid, 'danmaku_float_move', slot=slot, x=x, y=y)


@server.tool()
async def resize_danmaku_float(pid: StrictInt, slot: StrictInt, width: StrictInt, height: StrictInt) -> dict:
    """Resize the chat window containing this one-based slot in Qt logical pixels."""
    return await request(pid, 'danmaku_float_resize', slot=slot, width=width, height=height)


@server.tool()
async def return_danmaku_float(pid: StrictInt, slot: StrictInt) -> dict:
    """Return only the floating chat tab belonging to this one-based video slot."""
    return await request(pid, 'danmaku_float_return', slot=slot)


@server.tool()
def list_instances() -> dict:
    """List Windows host diagnostic pipe PIDs. Use get_state to check MCP support."""
    return {'pids': sorted(int(name[len(PREFIX):]) for name in os.listdir('//./pipe/')
                           if name.startswith(PREFIX) and name[len(PREFIX):].isdigit())}


@server.tool()
async def get_state(pid: int) -> dict:
    """Read room status polling, slot name/live/stream flags, PiP, layout timing and background mode, renderer, playback and fallback."""
    return await request(pid, 'state')


@server.tool()
async def list_layouts(pid: int) -> dict:
    """List builtin and saved layout IDs offered by this host."""
    return await request(pid, 'layouts')


@server.tool()
async def set_layout(pid: int, layout: str) -> dict:
    """Select a layout through the normal handler. Portrait layouts switch orientation."""
    return await request(pid, 'set_layout', layout=layout)


@server.tool()
async def set_pip_picker_visible(pid: int, visible: bool) -> dict:
    """Open or dismiss the sidebar composition picker without starting or changing PiP playback."""
    return await request(pid, 'pip_picker', visible=visible)


@server.tool()
async def open_picture_in_picture(pid: int, slots: list[int]) -> dict:
    """Open the selected occupied one-based wall slots in a PiP window."""
    return await request(pid, 'open_pip', slots=slots)


@server.tool()
async def close_picture_in_picture(pid: int) -> dict:
    """Close the floating PiP and restore the wall."""
    return await request(pid, 'close_pip')


@server.tool()
async def capture_wall_buffers(pid: int, first_slot: int, seconds: int = 10) -> dict:
    """Measure up to four consecutive wall slots, starting at a one-based slot. Player records use zero-based slots."""
    if first_slot < 1 or not 1 <= seconds <= 60:
        raise ValueError('Invalid slot or duration')
    return await pipe_request(pid, dict(protocol=1, mode='playback', first_slot=first_slot, seconds=seconds), seconds + 15)


@server.tool()
async def remove_wall_slots(pid: int, slots: list[int]) -> dict:
    """Remove the selected one-based slots as one undoable wall operation."""
    return await request(pid, 'remove_slots', slots=slots)


@server.tool()
async def undo_wall_removal(pid: int) -> dict:
    """Restore the most recent removal if the wall still matches its post-removal state."""
    return await request(pid, 'undo_remove')


@server.tool()
async def remove_wall_slot(pid: int, slot: int) -> dict:
    """Remove one occupied one-based slot using wall removal. UI undo stays available."""
    return await request(pid, 'remove', slot=slot)


@server.tool()
async def list_settings_pages(pid: int) -> dict:
    """List the settings page IDs and labels supported by this host."""
    return await request(pid, 'settings_pages')


@server.tool()
async def get_settings_state(pid: int) -> dict:
    """Read settings window type, visibility, selected page and optional worker opening timings.
    opening.ready_ms marks completion of the measured opening."""
    return await request(pid, 'settings_state')


@server.tool()
async def open_settings_page(pid: int, page: str, entry: str = 'sidebar') -> dict:
    """Open or select a settings page. Use entry=gear with page=general to emit the sidebar gear signal
    without requesting a specific page. Use entry=monitor for streamer_defaults via the monitor panel.
    With page=plugins, entry=category selects the row without switching to the store.
    Poll get_settings_state for page, plugin_tab and installed_visible, or editor_visible for appearance
    and recording. Visibility does not measure first paint."""
    return await request(pid, 'settings_open', page=page, entry=entry)


@server.tool()
async def close_settings(pid: int) -> dict:
    """Request normal settings dismissal. Poll get_settings_state for completion."""
    return await request(pid, 'settings_close')


@server.tool()
async def open_bili_follow_import(pid: StrictInt) -> dict:
    """Open a read-only Bilibili follow preview with an existing login. No login prompt or import."""
    return await request(pid, 'bili_follow_open')


@server.tool()
async def probe_follow_import_switch(pid: StrictInt, platform: Literal['youtube', 'legacy_config', 'bilibili']) -> dict:
    """Open or reuse a read-only MCP switch preview and try its platform control during Bilibili loading.
    YouTube shows a notice only. No third-party sign-in, subscription read, file selection or import.
    Poll get_bili_follow_import_state and close with cancel_bili_follow_import."""
    return await request(pid, 'bili_follow_switch', platform=platform)


@server.tool()
async def get_bili_follow_import_state(pid: StrictInt) -> dict:
    """Read the MCP preview status, progress, counts and retry delay without account or room details."""
    return await request(pid, 'bili_follow_state')


@server.tool()
async def retry_bili_follow_import(pid: StrictInt) -> dict:
    """Retry the MCP preview from its checkpoint. Complete any required verification manually."""
    return await request(pid, 'bili_follow_retry')


@server.tool()
async def cancel_bili_follow_import(pid: StrictInt) -> dict:
    """Cancel and close only the Bilibili follow preview opened by MCP."""
    return await request(pid, 'bili_follow_cancel')


if __name__ == '__main__':
    server.run(transport='stdio')
