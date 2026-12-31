"""Fixed host operations executed in the main Qt thread by DiagnosticEndpoint."""
import time

from . import layouts, pane_danmaku_mcp
from .danmaku_float_mcp import change_float, float_state
from .settings_pages import PAGE_INDEX, SETTINGS_PAGES


def background_state(host):
    # Report the renderer actually in use, without exposing local asset names or errors.
    from pathlib import Path
    from .skin_assets import VIDEOS
    controller = getattr(host, 'skin_controller', None)
    if controller is None:
        return None
    layer = controller.layer
    kind = 'none' if not layer.path else 'video' if Path(layer.path).suffix.lower() in VIDEOS else 'image'
    mode = layer.video_mode if layer.video_mode in ('compat', 'eco', 'smooth') else 'compat'
    result = dict(kind=kind, mode=mode, renderer='none', playing=False,
                  mask=layer.mask, fallback=bool(layer.gpu_error), error=bool(layer.error))
    if layer.error or kind == 'none':
        return result
    if kind == 'image' or not layer.video_enabled:
        result['renderer'] = 'static'
    elif layer.gpu is not None:
        gpu = layer.gpu
        result.update(renderer='dcomp' if gpu.ready else 'starting',
                      playing=gpu.ready and gpu.active, covered=gpu.covered)
        if gpu.surface:
            result['output_px'] = list(gpu.surface[1].toTuple())
    elif layer.player is not None:
        result.update(renderer='qt', playing=layer.player.isPlaying())
        load = layer._load
        result.update(load_level=load.level, load_paused=load.paused,
                      load_fps_cap=load.rates[load.level])
        if layer._prepared is not None:
            result['output_px'] = list(layer._prepared.size().toTuple())
        if layer.image is not None:
            result['frame_px'] = list(layer.image.size().toTuple())
    return result


def wall_state(host):
    slots = []
    for index, tile in enumerate(host.wall.tiles, 1):
        player = host.players.get(tile)
        slots.append(dict(slot=index, occupied=bool(tile.room.get('room_id')),
                          visible=tile.isVisible(), state=getattr(player, 'state', 'idle'),
                          paused=bool(tile.paused or getattr(player, 'paused', False))))
        if slots[-1]['occupied']:
            room = tile.room
            rid = str(room['room_id'])
            name = str(room.get('uname') or '').strip()
            slots[-1].update(name_resolved=name not in ('', rid, f'房间 {rid}'),
                             live_known=bool(room.get('live_known', 'live' in room)),
                             live=bool(room.get('live')), resolving=tile in getattr(host, '_resolvers', ()),
                             has_stream=bool(getattr(tile, 'stream_url', '')), has_player=player is not None)
        lease = getattr(player, 'caption_playback', None)
        if lease is not None and lease.active:
            slots[-1]['caption_playback'] = dict(lease.metrics, position=lease.position())
    poller = getattr(host, '_poller', None)
    status = dict(polling=poller is not None, queued=bool(getattr(host, '_refresh_queued', False)),
                  current=getattr(poller, 'status_summary', None),
                  last=getattr(getattr(host, 'room_status', None), 'last_poll', None))
    return dict(layout=host.wall.layout_id, orientation=host.orientation, slots=slots,
                room_status=status,
                playing=sum(row['state'] == 'playing' and not row['paused'] for row in slots),
                picture_in_picture=host.picture_in_picture.active,
                background=background_state(host), last_layout_change=host.last_layout_change,
                startup_diagnostics=getattr(host, 'startup_diagnostics', None))


def settings_state(host):
    dialog = getattr(host, '_local_settings_dialog', None)
    if dialog is not None:
        index = dialog.nav.currentRow()
        return dict(window='local', visible=dialog.isVisible() and not dialog.isMinimized(),
                    page=SETTINGS_PAGES[index][0] if 0 <= index < len(SETTINGS_PAGES) else None)
    client = getattr(host, '_settings_process', None)
    if client is not None and (client.visible or client.pending is not None):
        state = dict(window='worker', visible=not client.occlusion.isEmpty(), page=client.current_page)
        opening = getattr(client, 'opening_metrics', None)
        if isinstance(opening, dict) and opening:
            state['opening'] = dict(opening)
        return state
    return dict(window='closed', visible=False, page=None)


def dispatch(host, request):
    operation = request.get('action')
    fields = {**pane_danmaku_mcp.FIELDS, 'state': (), 'layouts': (), 'set_layout': ('layout',),
              'wall_playback_status': ('slot',), 'wall_reconnect': ('slot',),
              'bili_follow_state': (), 'bili_follow_open': (), 'bili_follow_retry': (), 'bili_follow_cancel': (),
              'bili_follow_switch': ('platform',),
              'settings_state': (), 'settings_pages': (), 'settings_open': ('page', 'entry'),
              'settings_close': (), 'pip_picker': ('visible',), 'open_pip': ('slots',),
              'danmaku_floats': (), 'danmaku_float_open': ('slot',), 'danmaku_float_return': ('slot',),
              'danmaku_float_move': ('slot', 'x', 'y'), 'danmaku_float_resize': ('slot', 'width', 'height'),
              'close_pip': (), 'remove': ('slot',), 'remove_slots': ('slots',), 'undo_remove': ()}
    if (type(operation) is not str or operation not in fields
            or request.keys() != {'protocol', 'mode', 'action', *fields[operation]}):
        raise ValueError('invalid-request')
    if operation == 'state':
        return wall_state(host)
    if operation == 'wall_playback_status':
        from .wall_playback_mcp import playback_status
        return playback_status(host, request['slot'])
    if operation == 'setting_switches':
        return pane_danmaku_mcp.switches(host, request['keys'])
    if operation == 'wall_chat':
        return pane_danmaku_mcp.state(host)
    if operation == 'danmaku_floats':
        return float_state(host.wall)
    if operation == 'settings_state':
        state = settings_state(host)
        if state['page'] in ('plugins', 'appearance', 'recording'):
            session = getattr(host, '_settings_host', None)
            dialog = getattr(host, '_local_settings_dialog', None) or getattr(session, 'dialog', None)
            page = dialog._loaded_pages.get(PAGE_INDEX[state['page']]) if dialog is not None else None
            if state['page'] != 'plugins':
                state['editor_visible'] = (state['visible'] and page is not None and page.isVisible()
                                           and (session is None or session.pending_request is None))
            elif page is not None:
                state['plugin_tab'] = 'store' if page.tabs.currentIndex() else 'installed'
                state['installed_visible'] = page.installed_scroll.isVisible()
        return state
    if operation == 'settings_pages':
        return dict(pages=[dict(id=key, label=label) for key, label in SETTINGS_PAGES])
    presets = host.layout_presets
    if operation == 'layouts':
        return dict(builtin=list(layouts.BY_ID), saved=[*presets.items, *presets.free.available()])
    if host._closing or host._fullscreen_tile is not None:
        raise ValueError('host-busy')
    if operation == 'wall_reconnect':
        from .wall_playback_mcp import reconnect
        return reconnect(host, request['slot'])
    if operation.startswith('bili_follow_'):
        from . import bili_follow_mcp
        return bili_follow_mcp.dispatch(host, operation, request.get('platform'))
    if operation == 'settings_open':
        from PySide6.QtCore import QTimer
        page, entry = request['page'], request['entry']
        if type(page) is not str or page not in PAGE_INDEX:
            raise ValueError('unknown-settings-page')
        if entry == 'category' and page == 'plugins':
            # Select the navigation row without the sidebar shortcut's jump to the store.
            page, entry = 'plugins_category', 'sidebar'
        if (entry not in ('sidebar', 'monitor', 'gear') or (entry == 'monitor' and page != 'streamer_defaults')
                or (entry == 'gear' and page != 'general')):
            raise ValueError('invalid-settings-entry')
        # The monitor entry can run a local dialog.exec(). Reply before entering its event loop.
        def open_page():
            if not host._closing:
                if entry == 'monitor':
                    host.sidebar.navigation.monitor_menu.settingsRequested.emit()
                elif entry == 'gear':
                    host.sidebar.settingsRequested.emit()
                else:
                    host._open_sidebar_settings(page)
        QTimer.singleShot(0, host, open_page)
        return dict(accepted=True)
    if operation == 'settings_close':
        dialog = getattr(host, '_local_settings_dialog', None)
        client = getattr(host, '_settings_process', None)
        if dialog is not None:
            dialog.close()
        elif client is not None:
            client.dismiss()
        return dict(accepted=True)
    started = time.perf_counter()
    pip = host.picture_in_picture
    if operation in pane_danmaku_mcp.FIELDS:
        if settings_state(host)['window'] != 'closed':
            raise ValueError('settings-open')
        return pane_danmaku_mcp.change(host, request)
    if operation.startswith('danmaku_float_'):
        if pip.active:
            raise ValueError('host-busy')
        return change_float(host.wall, request)
    if operation == 'pip_picker':
        visible = request['visible']
        if type(visible) is not bool:
            raise ValueError('invalid-visibility')
        if pip.dialog is not None and pip.dialog.toolbar_panel is None:
            raise ValueError('another-picker-open')
        if visible and pip.dialog is None:
            button = host.sidebar.picture_in_picture_button
            if not button.isVisible() or not button.isEnabled():
                raise ValueError('picker-button-unavailable')
            button.click()
        elif not visible and pip.dialog is not None:
            pip.dialog.reject()
        return dict(visible=pip.dialog is not None and pip.dialog.isVisible(),
                    sync_ms=round((time.perf_counter() - started) * 1000, 3))
    if operation == 'set_layout':
        key = request['layout']
        if type(key) is str and key.startswith('free:'):
            if not presets.apply(key):
                raise ValueError('unknown-layout')
        elif type(key) is not str or key not in layouts.BY_ID and key not in presets.items:
            raise ValueError('unknown-layout')
        elif key in layouts.BY_ID:
            presets.select_builtin(key)
        else:
            presets.apply(key)
    elif operation == 'open_pip':
        slots = request['slots']
        if (not isinstance(slots, list) or not slots
                or any(type(slot) is not int or not 1 <= slot <= len(host.wall.tiles) for slot in slots)
                or len(set(slots)) != len(slots)
                or not pip.start([slot - 1 for slot in slots])):
            raise ValueError('invalid-pip-slots')
    elif operation == 'close_pip':
        if pip.active:
            pip.restore()
    elif operation == 'undo_remove':
        removal = host.wall_removal
        if pip.active or not removal.can_undo() or not removal.undo():
            raise ValueError('undo-unavailable')
    elif operation in ('remove', 'remove_slots'):
        slots = [request['slot']] if operation == 'remove' else request['slots']
        if (not isinstance(slots, list) or not slots or
                any(type(slot) is not int or not 1 <= slot <= len(host.wall.tiles) for slot in slots)
                or len(slots) != len(set(slots))):
            raise ValueError('invalid-slot')
        tiles = [host.wall.tiles[slot - 1] for slot in slots]
        if pip.active or any(not tile.room.get('room_id') for tile in tiles):
            raise ValueError('slot-unavailable')
        if any(tile in host.recorder.sessions or tile in host._pending_capture for tile in tiles):
            raise ValueError('slot-recording')
        removal = host.wall_removal
        opened = removal.menu is None or not removal.menu.isVisible()
        if opened:
            removal.toggle_menu()
        try:
            removal.sync()
            removal.select('none')
            for tile in tiles:
                removal.toggle_selection(tile, True)
            if not removal.remove_selected():
                raise ValueError('wall-changed')
        finally:
            if opened:
                removal.menu.hide()
    elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
    return dict(sync_ms=elapsed_ms, state=wall_state(host))
