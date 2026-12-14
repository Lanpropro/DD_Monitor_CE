"""Saved divider geometry and shortcuts for layout-only presets."""
from copy import deepcopy

from PySide6.QtGui import QKeySequence

from . import layouts
from .free_layout_wall import FreeLayouts
from .room_presets import validate_ratios
from .shortcut_actions import WHEEL_SHORTCUTS


def _shortcut(text):
    sequence = QKeySequence(text) if isinstance(text, str) else QKeySequence()
    return sequence.toString() if sequence.count() == 1 else ''


class LayoutPresets:
    def __init__(self, host, saved, overrides=None, free_pages=None):
        self.host = host
        self.free = FreeLayouts(free_pages)
        self._closing_drawing = None
        self.overrides = {}
        for base, record in (overrides.items() if isinstance(overrides, dict) else ()):
            if base not in layouts.BY_ID or not isinstance(record, dict):
                continue
            try:
                self.overrides[base] = dict(shortcut=_shortcut(record.get('shortcut')))
                if 'ratios' in record:
                    self.overrides[base]['ratios'] = validate_ratios(base, record['ratios'])
                if layouts.snap_grid_size(base):
                    if 'ratios' in record:
                        self.overrides[base]['grid_edited'] = True
                    elif isinstance(record.get('grid_edited'), bool):
                        self.overrides[base]['grid_edited'] = record['grid_edited']
            except ValueError:
                self.overrides.pop(base, None)
        self.items = {}
        for item in saved if isinstance(saved, list) else ():
            if not isinstance(item, dict):
                continue
            key, name, base = (item.get(field) for field in ('id', 'name', 'base'))
            if (not all(isinstance(value, str) and value.strip() for value in (key, name, base))
                    or key in self.items or base not in layouts.BY_ID):
                continue
            try:
                ratios = validate_ratios(base, item.get('ratios'))
            except ValueError:
                continue
            self.items[key] = dict(id=key, name=name, base=base, ratios=ratios,
                                   shortcut=_shortcut(item.get('shortcut')))

    def state(self):
        return deepcopy(list(self.items.values()))

    def live_editor(self):
        workspace = getattr(getattr(self.host, 'plugins', None), '_workspace_pages', None)
        if workspace and workspace.active and workspace.active[0] == '自由布局':
            editor = workspace.active[1]
            if getattr(editor, 'live', None):
                return editor
        return None

    def drawing_session(self):
        if self._closing_drawing is not None:
            return self._closing_drawing
        editor = self.live_editor()
        if editor is None or self.host.wall.free_page is None:
            return {}
        drawer = editor.drawer
        return dict(layout=self.host.wall.layout_id, expanded=drawer.toggle.isChecked(),
                    full=drawer.fully_open, extent=drawer.manual_extent)

    def close_drawing(self):
        editor = self.live_editor()
        if editor is None:
            return True
        # Closing the workspace detaches the drawer before the final config save.
        snapshot = self.drawing_session()
        if not self.host.plugins._workspace_pages.close_active():
            return False
        self._closing_drawing = snapshot
        return True

    def restore_drawing(self):
        host = self.host
        session = (host.state.get('ui') or {}).get('drawing_session')
        workspace = getattr(host.plugins, '_workspace_pages', None)
        if (host._closing or not isinstance(session, dict) or session.get('layout') != host.wall.layout_id
                or host.wall.free_page is None or workspace and workspace.active):
            return
        from .free_layout_editor import FreeLayoutEditor
        collapsed = host.sidebar.collapsed
        editor = FreeLayoutEditor.open_on_wall(host, live=True)
        if editor is None:
            return
        drawer = editor.drawer
        drawer.toggle.setChecked(session.get('expanded') is not False)
        drawer.fully_open = session.get('full') is True
        extent = session.get('extent')
        if type(extent) is int and extent > 0:
            drawer.manual_extent = min(extent, drawer.full_extent())
        if collapsed:
            host.sidebar.set_collapsed(True, animate=False)
        drawer.sync()

    def override_state(self):
        state = deepcopy(self.overrides)
        for base, ratios in self.host.wall.layout_ratios().items():
            if layouts.snap_grid_size(base) and 'grid' in ratios:
                state.setdefault(base, {'shortcut': ''}).setdefault('grid_edited', False)
        return state

    def restore_wall_ratios(self, saved):
        ratios = dict(saved) if isinstance(saved, dict) else {}
        for base, record in self.overrides.items():
            if layouts.snap_grid_size(base) and 'ratios' in record:
                old = record.pop('ratios')
                ratios.setdefault(base, old)
        for base, record in ratios.items():
            if layouts.snap_grid_size(base) and isinstance(record, dict) and 'grid' in record:
                # Older saves cannot distinguish editor changes from runtime geometry.
                self.overrides.setdefault(base, {'shortcut': ''}).setdefault('grid_edited', True)
        return ratios

    def save_override(self, base, ratios):
        ratios = validate_ratios(base, ratios)
        if layouts.snap_grid_size(base):
            wall = self.host.wall
            wall.snap_grid.cancel_aspect_requests(base)
            wall.layout_control.set_preset_ratios(base, ratios)
            self.overrides.setdefault(base, {'shortcut': ''})['grid_edited'] = bool(ratios)
        else:
            self.overrides.setdefault(base, {'shortcut': ''})['ratios'] = ratios
        if base == self.host.wall.layout_id:
            self.apply(base)
        self.host._save_timer.start()

    def edit(self, base):
        host = self.host
        wall = host.wall
        if host._closing or host._fullscreen_tile is not None or wall.picture_in_picture_tiles is not None:
            return None
        from .layout_preset_editor import LayoutPresetEditor
        ratios = (self.overrides.get(base, {}).get('ratios')
                  if base != wall.layout_id and not layouts.snap_grid_size(base) else None)
        if ratios is None:
            ratios = wall.corner_ratios() if base == 'corner' else wall.layout_ratios().get(base, {})
        editor = LayoutPresetEditor(host, base, ratios)
        editor.accepted.connect(lambda: self.save_override(base, editor.ratios()))
        editor.show()
        return editor

    def select_builtin(self, base):
        if layouts.snap_grid_size(base) or 'ratios' in self.overrides.get(base, {}):
            return self.apply(base)
        self.host._on_layout_changed(base)

    def delete(self, key):
        del self.items[key]
        self.host._refresh_shortcuts()
        self.host._save_timer.start()

    def _reserved_shortcuts(self):
        shortcuts = self.host.shortcuts
        reserved = set()
        for key, binding in shortcuts.items():
            if binding and key not in WHEEL_SHORTCUTS and not key.startswith('pip_'):
                sequence = QKeySequence(binding)
                if not sequence.isEmpty():
                    reserved.add(QKeySequence(sequence[0]).toString())
        if shortcuts.get('danmaku_input') == 'Return':
            reserved.add('Enter')
        return reserved

    def shortcuts(self):
        reserved = self._reserved_shortcuts()
        result = {}
        for key, item in (self.items | self.overrides).items():
            shortcut = item['shortcut']
            if shortcut and shortcut not in reserved:
                result.setdefault(shortcut, key)
        return result

    def bind(self, key, text):
        shortcut = _shortcut(text)
        if shortcut and (shortcut in self._reserved_shortcuts() or any(
                item['shortcut'] == shortcut and other != key
                for other, item in (self.items | self.overrides).items())):
            raise ValueError('此快捷键已被占用')
        record = (self.overrides.setdefault(key, {}) if key in layouts.BY_ID else self.items[key])
        record['shortcut'] = shortcut
        self.host._refresh_shortcuts()
        self.host._save_timer.start()

    def wall_signature(self):
        wall = self.host.wall
        return wall.layout_id, tuple(str(t.room.get('room_id') or '') for t in wall.tiles)

    def apply_drawing(self, key, page, placement):
        from .room_presets import validate
        host = self.host
        current = {str(tile.room['room_id']): dict(room_id=str(tile.room['room_id']),
                   label=tile.room.get('uname') or str(tile.room['room_id']), volume=int(tile.volume),
                   audio_channel=int(tile.audio_channel), muted=bool(tile.muted))
                   for tile in host.wall.tiles if tile.room.get('room_id')}
        empty = host.room_placement.prepare_room(dict(room_id='', label='空位', audio_channel=0))
        # First application can include a followed room that has never been on this wall.
        for rid in placement.values():
            if rid not in current:
                current[rid] = dict(empty, room_id=rid, label=rid)
        slots = [dict(current.get(placement.get(p.number), empty), cell=i)
                 for i, p in enumerate(page.panes[:page.video_count])]
        snapshot = validate(dict(layout=dict(id=key, free=page.state()), slots=slots))
        return host.room_preset_control.apply_snapshot(snapshot)

    def apply(self, key, *, drawing=None):
        host = self.host
        if host._fullscreen_tile is not None or host._closing:
            return False
        if key.startswith('free:'):
            pair = self.free.read_pair(key)
            if key not in pair:
                return False
            if drawing is not None:
                original, page, placement = drawing
                if host.picture_in_picture.moves_main_wall:
                    host.picture_in_picture.restore()
                if original == self.wall_signature() and pair[key] == page:
                    if not self.apply_drawing(key, page, placement):
                        return False
                    self.free.select(key, pair)
                    return True
            self.free.select(key, pair)
            host.window_layout.on_layout_changed(key)
            host._save_timer.start()
            return True
        item = self.overrides.get(key, {}) if key in layouts.BY_ID else self.items[key]
        if host.picture_in_picture.moves_main_wall:
            host.picture_in_picture.restore()
        host.wall._cancel_border_drag()
        base = item.get('base', key)
        if 'ratios' in item:
            host.wall.layout_control.set_preset_ratios(base, item['ratios'])
        host.window_layout.on_layout_changed(base, preserve_rooms=True, preserve_grid='ratios' in item)
        host._save_timer.start()
        return True
