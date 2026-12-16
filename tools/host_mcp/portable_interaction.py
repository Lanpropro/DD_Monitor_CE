"""Explicitly enabled, fixed host operations. No generic dispatcher is exposed."""
from typing import Literal

from pydantic import StrictBool, StrictInt

import host_pipe
import portable_summary as summary


async def change(pid, operation, **args):
    try:
        data = await host_pipe.request(pid, operation, **args)
    except host_pipe.UnsupportedAction as exc:
        raise ValueError('本体不支持此操作。v1.1.3 仅支持单格移除，请在软件内撤销。') from exc
    return dict(accepted=True, **summary.metrics(data, 'visible sync_ms'))


async def set_layout(pid: StrictInt, layout: str) -> dict:
    """切换内置布局，可能改变现有画面。先用 list_layouts 查询。"""
    if layout not in (await host_pipe.request(pid, 'layouts'))['builtin']:
        raise ValueError('请选择内置布局。')
    return await change(pid, 'set_layout', layout=layout)


async def settings_window(pid: StrictInt, page: str | None = None) -> dict:
    """打开设置并选择指定分类。省略 page 表示正常关闭设置，可能保存改动。"""
    if page is None:
        return await change(pid, 'settings_close')
    return await change(pid, 'settings_open', page=page, entry='sidebar')


async def picture_in_picture(pid: StrictInt, action: Literal['open', 'close', 'show_picker', 'hide_picker'],
                             slots: list[StrictInt] | None = None) -> dict:
    """打开画中画时传入格号列表，其余操作不传 slots。"""
    if action == 'open':
        if not slots:
            raise ValueError('请指定格号。')
        return await change(pid, 'open_pip', slots=slots)
    if slots is not None:
        raise ValueError('仅打开画中画时使用 slots。')
    if action == 'close':
        return await change(pid, 'close_pip')
    return await change(pid, 'pip_picker', visible=action == 'show_picker')


async def danmaku_float(pid: StrictInt, slot: StrictInt, action: Literal['open', 'return', 'move', 'resize'],
                        x: StrictInt | None = None, y: StrictInt | None = None,
                        width: StrictInt | None = None, height: StrictInt | None = None) -> dict:
    """弹幕浮窗。move 指定 x/y，resize 指定 width/height，单位为 Qt 逻辑像素。"""
    values = {k: v for k, v in dict(x=x, y=y, width=width, height=height).items() if v is not None}
    if values.keys() != {'move': {'x', 'y'}, 'resize': {'width', 'height'}}.get(action, set()):
        raise ValueError('请检查浮窗操作和参数。')
    return await change(pid, 'danmaku_float_' + action, slot=slot, **values)


async def remove_wall_slots(pid: StrictInt, slots: list[StrictInt]) -> dict:
    """移除指定画面，会停止播放。v1.1.3 仅支持单格，撤销需要手动点击。禁止通过多次单格操作模拟批量。"""
    if not slots or min(slots) < 1 or len(set(slots)) != len(slots):
        raise ValueError('请提供从 1 开始且不重复的格号。')
    if len(slots) == 1:
        return await change(pid, 'remove', slot=slots[0])
    return await change(pid, 'remove_slots', slots=slots)


async def undo_wall_removal(pid: StrictInt) -> dict:
    """撤销本体最近一次移除，可能包含手动移除。仅在画面墙仍匹配时可用，需新版接口。"""
    return await change(pid, 'undo_remove')


async def save_wall_chat_state(pid: StrictInt) -> dict:
    """日常版自定义网格，调试前保存一次内存快照。不要跨实例使用，不能用于恢复已移除的直播。"""
    data = await host_pipe.request(pid, 'wall_chat_save')
    return {'token': data['token']}


async def restore_wall_chat_state(pid: StrictInt, token: str) -> dict:
    """恢复同一实例、同一布局和相同房间集合的网格快照及跟随开关。成功后令牌失效。"""
    return await change(pid, 'wall_chat_restore', token=token)


async def set_wall_chat_follow(pid: StrictInt, enabled: StrictBool) -> dict:
    """日常版修改并保存弹幕栏跟随主播开关。建议先保存网格快照。"""
    return await change(pid, 'wall_chat_follow', enabled=enabled)


async def bind_wall_chat(pid: StrictInt, cell: StrictInt, slot: StrictInt) -> dict:
    """日常版在自定义网格把空格或弹幕格 cell 绑定到画面 slot。"""
    return await change(pid, 'wall_chat_bind', cell=cell, slot=slot)


async def drag_wall_video(pid: StrictInt, slot: StrictInt, row: StrictInt, column: StrictInt) -> dict:
    """日常版将画面拖到指定网格位置，行列从 1 开始。"""
    return await change(pid, 'wall_video_drag', slot=slot, row=row, column=column)


TOOLS = (set_layout, settings_window, picture_in_picture, danmaku_float, remove_wall_slots,
         undo_wall_removal, save_wall_chat_state, restore_wall_chat_state, set_wall_chat_follow,
         bind_wall_chat, drag_wall_video)
