"""Portable stdio server for DD Monitor CE. No host imports or automatic attachment."""
import argparse
import asyncio
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import sys
from typing import Literal, get_args

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import StrictInt

import host_pipe
import portable_logs
import portable_summary as summary


VERSION = '1.1'
MODES = ('read', 'diagnose', 'interactive')
UNSUPPORTED = '当前本体不支持这项诊断。请检查版本，不要重复尝试。'


async def optional(pid, action, **args):
    try:
        return await host_pipe.request(pid, action, **args)
    except host_pipe.UnsupportedAction:
        return None


def list_instances() -> dict:
    """列出本机诊断管道的 PID。多个实例时先让用户选定，后续固定使用同一 PID。"""
    return host_pipe.instances()


async def get_state(pid: StrictInt) -> dict:
    """后台读取画面墙、播放状态、设置页和浮窗。格号从 1 开始，多个读数按顺序获取。"""
    state = await host_pipe.request(pid, 'state')
    layouts = await host_pipe.request(pid, 'layouts')
    settings = await host_pipe.request(pid, 'settings_state')
    result = summary.wall(state, layouts['builtin'])
    result['settings'] = {k: settings[k] for k in ('window', 'visible', 'page')}
    result['floats'] = summary.floats(await host_pipe.request(pid, 'danmaku_floats'))
    return result


async def list_layouts(pid: StrictInt) -> dict:
    """查看内置布局 ID 和已保存的布局数量。省略个人预设名。"""
    row = await host_pipe.request(pid, 'layouts')
    return dict(builtin=row['builtin'], saved_count=len(row['saved']))


async def list_settings_pages(pid: StrictInt) -> dict:
    """查看当前本体支持的设置分类。"""
    pages = (await host_pipe.request(pid, 'settings_pages'))['pages']
    return dict(pages=[dict(id=p['id'], label=p['label']) for p in pages])


async def get_setting_switches(pid: StrictInt, keys: list[str] | None = None) -> dict:
    """读取已生效的布尔开关。可传 keys 筛选，不含设置草稿。"""
    data = await optional(pid, 'setting_switches', keys=keys)
    if data is None:
        return dict(supported=False, message=UNSUPPORTED)
    return dict(supported=True, switches={k: v for k, v in data['switches'].items() if type(v) is bool})


async def get_wall_chat_state(pid: StrictInt) -> dict:
    """核对弹幕格与画面绑定、跟随状态和来源一致性。需本体支持网格扩展。"""
    data = await optional(pid, 'wall_chat')
    if data is None:
        return dict(supported=False, message=UNSUPPORTED)
    return dict(supported=True, **summary.chat(data))


async def get_wall_playback_status(pid: StrictInt, slot: StrictInt) -> dict:
    """从本体缓存读取指定画面取流、录制、缓冲、解码与重试状态。格号从 1 开始，不触发重连。"""
    if slot < 1:
        raise ValueError('格号从 1 开始。')
    data = await optional(pid, 'wall_playback_status', slot=slot)
    if data is None:
        return dict(supported=False, message=UNSUPPORTED)
    return dict(supported=True, **summary.slot_status(data))


CaptureMode = Literal['playback', 'sidebar', 'danmaku-float', 'overlay-motion', 'fullscreen',
                      'notices', 'folders', 'drag', 'dock-hover', 'main-window-observe']


async def probe(pid: StrictInt) -> dict:
    """只读探测本体接口。修改能力根据已知本体版本的接口组合推断，不试做移除或撤销。"""
    await host_pipe.request(pid, 'state')
    switches = await optional(pid, 'setting_switches', keys=None) is not None
    grid = await optional(pid, 'wall_chat') is not None
    return dict(probed=dict(state=True, setting_switches=switches, wall_chat=grid),
                inferred=dict(batch_removal=switches and grid, undo=switches and grid,
                              playback_first_slot=switches and grid, grid_actions=grid))


async def recent_diagnostics(pid: StrictInt) -> dict:
    """查看本次启动各阶段毫秒数、异常类别及卡死秒数。触发一次侧栏快照以定位本机日志。
    同目录多开可能共用日志。启动记录不完整或冲突时返回空值，不返回日志原文。
    """
    reply = await host_pipe.pipe_request(pid, dict(protocol=1, mode='folders'))
    if reply['reason'] != 'snapshot-finished':
        raise ValueError('无法定位本体日志。')
    return await asyncio.to_thread(portable_logs.recent, reply, pid)


async def capture_diagnostics(pid: StrictInt, mode: CaptureMode,
                              seconds: StrictInt | None = None, first_slot: StrictInt | None = None) -> dict:
    """采集播放、侧栏、弹幕浮窗、叠层、全屏、通知或手动主窗口拖动，默认 10 秒，可选 1–60 秒。采集期间执行对应动作。
    folders 即时快照，drag 等待一次拖放，dock-hover 等待悬停异常，后两项最多 60 秒，三项均不传 seconds。
    本体会写本地诊断日志。playback 默认最多四路。first_slot 从 1 开始，仅扩展版支持。
    """
    fixed = mode in ('folders', 'drag', 'dock-hover')
    if fixed and seconds is not None:
        raise ValueError('此项由本体决定时长，请省略 seconds。')
    payload = dict(protocol=1, mode='sidebar-performance' if mode == 'sidebar' else mode)
    if not fixed:
        seconds = 10 if seconds is None else seconds
        if not 1 <= seconds <= 60:
            raise ValueError('采集时间应为 1–60 秒。')
        payload['seconds'] = seconds
    if first_slot is not None:
        if mode != 'playback' or first_slot < 1:
            raise ValueError('仅播放采集可指定起始格，格号从 1 开始。')
        payload['first_slot'] = first_slot
    try:
        reply = await host_pipe.pipe_request(pid, payload, (seconds or 60) + 15)
    except host_pipe.UnsupportedAction as exc:
        if first_slot is not None:
            raise ValueError('本体不支持指定起始格或格号越界。可省略 first_slot 采集默认四路。') from exc
        raise
    if reply['reason'] == 'capture-error':
        if mode == 'drag' and any(r.get('stage') == 'capture-error' and r.get('error_type') == 'AttributeError'
                                  for r in reply['records']):
            return dict(mode=mode, supported=False, reason='drag-observer-unavailable',
                        message='本体无法启动拖放采集，v1.1.7 有此兼容问题。请勿重复尝试。主窗口拖动请用 main-window-observe。')
        raise ValueError('本体未能启动采集，请检查当前状态。')
    if mode == 'main-window-observe':
        report = summary.window_drag(reply)
    elif mode == 'fullscreen':
        report = await asyncio.to_thread(portable_logs.fullscreen, reply)
    elif fixed or mode == 'notices':
        report = summary.interactions(mode, reply['records'])
        report['timed_out'] = reply['reason'] == 'timeout' and fixed
    else:
        report = summary.capture(mode, reply)
    return dict(mode=mode, seconds=seconds, **report)


def build_server(mode, *, allow_reconnect=False, allow_follow_preview=False):
    if mode not in MODES or (mode != 'interactive' and (allow_reconnect or allow_follow_preview)):
        raise ValueError('额外授权仅适用于 interactive 模式。')
    server = FastMCP('DD Monitor CE', instructions='先用 list_instances 选择 PID，再用 capabilities 和 get_state 检查。'
                     '当前授权模式为 ' + mode + '。仅根据实际返回的数据判断问题。')
    async def capabilities(pid: StrictInt) -> dict:
        """检查当前权限和本体接口。probed 为实测，inferred 为按已知版本推断的结果，不试做修改。"""
        return dict(mode=mode, allow_reconnect=allow_reconnect, allow_follow_preview=allow_follow_preview,
                    capture_modes=[] if mode == 'read' else list(get_args(CaptureMode)),
                    **await probe(pid))

    for fn in (list_instances, capabilities, get_state, list_layouts, list_settings_pages,
               get_setting_switches, get_wall_chat_state, get_wall_playback_status):
        server.add_tool(fn, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    if mode in MODES[1:]:
        for fn in (capture_diagnostics, recent_diagnostics):
            server.add_tool(fn, annotations=ToolAnnotations(destructiveHint=False, openWorldHint=False))
    if mode == 'interactive':
        import portable_interaction as actions
        for fn in actions.TOOLS:
            server.add_tool(fn, annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False))
        network = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)
        if allow_reconnect:
            server.add_tool(actions.reconnect_wall_slot, annotations=network)
        if allow_follow_preview:
            server.add_tool(actions.open_bili_follow_import, annotations=network)
            server.add_tool(actions.retry_bili_follow_import, annotations=network)
            server.add_tool(actions.get_bili_follow_import_state,
                            annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
            server.add_tool(actions.cancel_bili_follow_import,
                            annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False))
    return server


def configs(exe, mode):
    command = str(exe)
    args = ['--mode', mode]
    record = dict(command=command, args=args)
    toml = ('[mcp_servers.dd-monitor-ce]\ncommand = ' + json.dumps(command, ensure_ascii=False)
            + '\nargs = ' + json.dumps(args) + '\nstartup_timeout_sec = 30\ntool_timeout_sec = 100\n')
    raw = json.dumps({'mcpServers': {'dd-monitor-ce': record}}, ensure_ascii=False, indent=2) + '\n'
    return {'codex.toml': toml, 'claude.json': raw, 'cursor.json': raw}


def main():
    parser = argparse.ArgumentParser(description='DD监控室CE MCP · 默认只读')
    parser.add_argument('--mode', choices=MODES, default='read')
    parser.add_argument('--config', action='store_true', help='在程序旁生成配置示例，不修改客户端')
    parser.add_argument('--check', action='store_true', help='检查本机程序连接，不触发采集或操作')
    parser.add_argument('--version', action='version', version=VERSION)
    parser.add_argument('--allow-reconnect', action='store_true', help='允许单格联网重连，仅 interactive')
    parser.add_argument('--allow-follow-preview', action='store_true', help='允许联网读取 B 站关注预览，仅 interactive')
    args = parser.parse_args()
    if (args.allow_reconnect or args.allow_follow_preview) and (args.mode != 'interactive' or args.config or args.check):
        parser.error('额外授权仅适用于启动 interactive 服务，不能用于检查或生成配置。')
    if args.config:
        exe = Path(sys.executable).resolve()
        if not getattr(sys, 'frozen', False):
            parser.error('请从独立 EXE 生成配置。')
        folder = exe.parent / 'configs' / args.mode
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in configs(exe, args.mode).items():
            (folder / name).write_text(text, encoding='utf-8')
        print(f'已生成配置示例 {folder}，未更改客户端。')
    elif args.check:
        print('DD监控室CE MCP', VERSION)
        async def check():
            connected = 0
            for pid in list_instances()['pids']:
                try:
                    state = await get_state(pid)
                except (ValueError, KeyError, TypeError):
                    print(f'PID {pid} 连接失败，请检查进程版本和 Windows 用户。')
                else:
                    connected += 1
                    print(f"PID {pid} 已连接，画面格 {len(state['slots'])}，播放中 {state['playing']}。")
            if not connected:
                print('没有连接到本体，请先启动 DD监控室CE v1.1.7 或兼容版本。')
                return 1
            return 0
        raise SystemExit(asyncio.run(check()))
    else:
        # The SDK wraps stdout.buffer and closes it on EOF. Keep the bootloader's
        # stdout open for its final flush, even if the client only probes startup.
        with os.fdopen(os.dup(sys.stdout.fileno()), 'w', encoding='utf-8') as stream, redirect_stdout(stream):
            server = build_server(args.mode, allow_reconnect=args.allow_reconnect,
                                  allow_follow_preview=args.allow_follow_preview)
            server.run(transport='stdio')


if __name__ == '__main__':
    main()
