"""Stable identities for the host and plugin actions in a playback tile."""


class TileMenuAction(tuple):
    """Keep the (label, callback) pair used by existing tile integrations."""

    def __new__(cls, key, label, callback, action_id=None, default_off=False):
        action = super().__new__(cls, (label, callback))
        action.key = key
        action.action_id = action_id
        action.default_off = default_off
        return action


def plugin_key(plugin):
    return 'plugin:' + (getattr(plugin.context, 'name', '') or plugin.name)


def menu_baseline(state, installed):
    """Keep pre-upgrade defaults, including installed but disabled plugins."""
    previous = state.get('tile_menu_legacy_plugins')
    if not isinstance(previous, list):
        return set(installed) if state.get('version') else set()
    return installed.intersection(key for key in previous if isinstance(key, str))


def default_off(manager, key):
    baseline = getattr(manager, 'menu_baseline', None)
    return baseline is not None and key.removeprefix('plugin:') not in baseline


def menu_plugins(manager):
    """Send only names and stable IDs to settings, never callbacks or tiles."""
    from .plugin_types import Plugin
    catalog = {plugin_key(plugin): {'name': plugin.name, 'actions': {}}
               for plugin in getattr(manager, 'plugins', ())
               if getattr(type(plugin), 'tile_actions', Plugin.tile_actions) is not Plugin.tile_actions}
    for key, info in catalog.items():
        if default_off(manager, key):
            info['default_off'] = True
    if catalog:
        for tile in tuple(manager._tiles):
            if tile.room.get('room_id'):
                for label, _, key, action_id in manager.tile_actions(tile, by_id=True):
                    if key in catalog:
                        catalog[key]['actions'][action_id] = label
    return catalog
