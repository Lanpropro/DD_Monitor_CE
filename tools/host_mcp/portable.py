"""Portable stdio server for DD Monitor CE. No host imports or automatic attachment."""
import argparse
import asyncio
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import sys
from typing import Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import StrictInt

import host_pipe
import portable_summary as summary


VERSION = '1.0.0-rc.1'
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


async def get_setting_switches(pid: StrictInt) -> dict:
    """读取已生效的布尔开关。需支持此扩展的日常版，不含设置草稿。"""
    data = await optional(pid, 'setting_switches', keys=None)
    if data is None:
        return dict(supported=False, message=UNSUPPORTED)
    return dict(supported=True, switches={k: v for k, v in data['switches'].items() if type(v) is bool})


async def get_wall_chat_state(pid: StrictInt) -> dict:
    """核对弹幕格与画面绑定、跟随状态和来源一致性。需支持此扩展的日常版。"""
    data = await optional(pid, 'wall_chat')
    if data is None:
        return dict(supported=False, message=UNSUPPORTED)
    return dict(supported=True, **summary.chat(data))


async def capture_diagnostics(pid: StrictInt,
                              mode: Literal['playback', 'sidebar', 'danmaku-float', 'overlay-motion'],
                              seconds: StrictInt = 10, first_slot: StrictInt | None = None) -> dict:
    """后台采集 1–60 秒播放缓冲、侧栏、弹幕浮窗或醒目留言与通知耗时。一次一项。本体会写本地诊断日志。
    playback 默认最多四路。first_slot 从 1 开始，仅支持扩展的日常版可指定起始格。
    """
    if not 1 <= seconds <= 60:
        raise ValueError('采集时间应为 1–60 秒。')
    payload = dict(protocol=1, mode='sidebar-performance' if mode == 'sidebar' else mode, seconds=seconds)
    if first_slot is not None:
        if mode != 'playback' or first_slot < 1:
            raise ValueError('仅播放采集可指定起始格，格号从 1 开始。')
        payload['first_slot'] = first_slot
    try:
        reply = await host_pipe.pipe_request(pid, payload, seconds + 15)
    except host_pipe.UnsupportedAction as exc:
        if first_slot is not None:
            raise ValueError('本体不支持指定起始格或格号越界。可省略 first_slot 采集默认四路。') from exc
        raise
    return dict(mode=mode, seconds=seconds, **summary.capture(mode, reply))


def build_server(mode):
    server = FastMCP('DD Monitor CE', instructions='先用 list_instances 选择 PID，再用 get_state 检查。'
                     '当前授权模式为 ' + mode + '。仅根据实际返回的数据判断问题。')
    for fn in (list_instances, get_state, list_layouts, list_settings_pages, get_setting_switches, get_wall_chat_state):
        server.add_tool(fn, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    if mode in MODES[1:]:
        server.add_tool(capture_diagnostics, annotations=ToolAnnotations(destructiveHint=False, openWorldHint=False))
    if mode == 'interactive':
        from portable_interaction import TOOLS
        for fn in TOOLS:
            server.add_tool(fn, annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False))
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
    args = parser.parse_args()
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
                print('没有连接到本体，请先启动 DD监控室CE v1.1.3 或兼容版本。')
                return 1
            return 0
        raise SystemExit(asyncio.run(check()))
    else:
        # The SDK wraps stdout.buffer and closes it on EOF. Keep the bootloader's
        # stdout open for its final flush, even if the client only probes startup.
        with os.fdopen(os.dup(sys.stdout.fileno()), 'w', encoding='utf-8') as stream, redirect_stdout(stream):
            build_server(args.mode).run(transport='stdio')


if __name__ == '__main__':
    main()
