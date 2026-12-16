"""Wall chat inspection and custom-grid gestures for the local host pipe."""
from copy import deepcopy
from hashlib import blake2s
import secrets
from time import perf_counter

from PySide6.QtCore import QMimeData

from . import config, room_presets
from .danmaku_sources import is_live_danmaku_source
from .pane_danmaku import decode_panels
from .sidebar_drag import TILE_MIME

FIELDS = {
    'setting_switches': ('keys',), 'wall_chat': (), 'wall_chat_save': (),
    'wall_chat_restore': ('token',), 'wall_chat_follow': ('enabled',),
    'wall_chat_bind': ('cell', 'slot'), 'wall_video_drag': ('slot', 'row', 'column'),
}
_KEY = secrets.token_bytes(16)


def switches(host, keys):
    values = {key: host.settings.get(key, default) for key, default in config.DEFAULT_SETTINGS.items()
              if type(default) is bool and type(host.settings.get(key, default)) is bool}
    if keys is not None:
        if not isinstance(keys, list) or any(type(k) is not str or k not in values for k in keys):
            raise ValueError('invalid-switch')
        values = {k: values[k] for k in keys}
    return dict(switches=values)


def _source(room_id):
    if room_id:
        return blake2s(str(room_id).encode(), key=_KEY, digest_size=8).hexdigest()


def state(host):
    wall = host.wall
    panes = wall.pane_danmaku
    grid = wall.snap_grid
    cells = grid.cells() if grid.size else ()
    slots = {tile: i for i, tile in enumerate(wall.tiles, 1)}
    main = panes.sources.main_cells()
    rows = []
    for cell, tile in panes.cell_tiles().items():
        row = dict(cell=cell + 1, slot=slots[tile], source=_source(tile.room.get('room_id')))
        if cells and cells[cell] is not None:
            y, x, h, w = cells[cell]
            row.update(row=y + 1, column=x + 1, height=h, width=w)
        rows.append(row)
    chats = []
    for cell, source in panes.bindings().items():
        panel = panes.panels.get(panes.cells_for(cell)[0])
        chats.append(dict(cell=cell + 1, follow_main=cell in main, bound_slot=slots.get(source),
                          target_slot=slots.get(panes.target(panel)) if panel else None,
                          linked_source=_source(getattr(panel, '_linked_room_id', ''))))
    return dict(layout=wall.layout_id, size=grid.size, follows_room=panes.sources.follows_room,
                cells=rows, panes=chats)


def _follow(host, enabled):
    if type(enabled) is not bool:
        raise ValueError('invalid-switch')
    if host.wall.pane_danmaku.sources.follows_room != enabled:
        host._remote_settings_saved({'settings': {'pane_danmaku_follows_room': enabled}})


def _index(value, length):
    if type(value) is not int or not 1 <= value <= length:
        raise ValueError('invalid-grid-position')
    return value - 1


def change(host, request):
    wall = host.wall
    panes, grid = wall.pane_danmaku, wall.snap_grid
    if (not grid.interactive() or host.picture_in_picture.active or panes.floating
            or host.recorder.sessions or host.sidebar.drag_session.active):
        raise ValueError('grid-unavailable')
    action = request['action']
    before = state(host)
    saved = getattr(host, '_wall_chat_checkpoint', None)
    if action == 'wall_chat_save':
        if saved is not None:
            raise ValueError('checkpoint-exists')
        if any(panel.source_picker.mix.selected for panel in panes.rendered()):
            raise ValueError('mixed-sources')
        token = secrets.token_hex(16)
        # A room preset omits per-video overlay settings and bindings for inactive layouts.
        host._wall_chat_checkpoint = dict(
            token=token, snapshot=host.room_preset_snapshot(), preset=host._active_room_preset_id,
            follows=before['follows_room'], collapsed=host.sidebar.collapsed, bindings=panes.state(),
            overlays=[(tile.danmaku_button.isChecked(), deepcopy(tile.video_danmaku_overrides))
                      for tile in wall.tiles])
        return dict(token=token, state=before)
    started = perf_counter()
    if action == 'wall_chat_restore':
        if saved is None or request['token'] != saved['token']:
            raise ValueError('invalid-checkpoint')
        snapshot = saved['snapshot']
        current = host.room_preset_snapshot()

        def rooms(record):
            return sorted(s['room_id'] for s in record['slots'] if s['room_id'])

        if rooms(current) != rooms(snapshot) or snapshot['layout']['id'] != wall.layout_id:
            raise ValueError('wall-changed')
        _follow(host, saved['follows'])
        if not host.room_preset_control.apply_snapshot(snapshot, saved['preset']):
            raise ValueError('restore-failed')
        host.sidebar.set_collapsed(saved['collapsed'], animate=False)
        for tile, (enabled, overrides) in zip(wall.tiles, saved['overlays']):
            if tile.video_danmaku_overrides != overrides or tile.danmaku_button.isChecked() != enabled:
                tile.video_danmaku_overrides = deepcopy(overrides)
                tile.state_control.restore_video_danmaku(enabled)
                tile.apply_video_danmaku_settings()
        for layout, entries in saved['bindings'].items():
            if layout != wall.layout_id:
                panes.settings[layout] = decode_panels(entries, lambda i: wall.tiles[i] if i >= 0 else -1)
        host.sync_danmaku()
        if not room_presets.same(snapshot, host.room_preset_snapshot()):
            raise ValueError('restore-mismatch')
        host._wall_chat_checkpoint = None
    elif action == 'wall_chat_follow':
        _follow(host, request['enabled'])
    else:
        tile = wall.tiles[_index(request['slot'], len(wall.tiles))]
        if tile.isHidden() or not tile.room.get('room_id') or panes.cell_for_tile(tile) in panes.bindings():
            raise ValueError('slot-unavailable')
        if action == 'wall_chat_bind':
            cell = _index(request['cell'], len(grid.cells()))
            if (grid.cells()[cell] is None or not is_live_danmaku_source(tile.room)
                    or panes.cell_tiles()[cell].room.get('room_id')):
                raise ValueError('cell-unavailable')
            if cell in panes.bindings():
                panes.choose_source(panes.panels[panes.cells_for(cell)[0]], tile)
            else:
                host.configure_wall_panes({**panes.bindings(), cell: tile})
        else:
            unit = (_index(request['row'], grid.size), _index(request['column'], grid.size), 1, 1)
            point = grid.geometry([unit])[0].center()
            mime = QMimeData()
            mime.setData(TILE_MIME, str(tile.room['room_id']).encode())
            if not grid.mark_drag(mime, tile, tile.rect().center()) or not grid.drop(mime, point):
                raise ValueError('drop-rejected')
    return dict(before=before, sync_ms=round((perf_counter() - started) * 1000, 3), state=state(host))
