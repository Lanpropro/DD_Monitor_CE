"""Ephemeral coverage for the live wall. Never write projected boxes or mute states to presets."""
from dataclasses import replace

from .free_layout_adjust import intersects, projected


def is_wall_covered(tile):
    return getattr(tile, '_wall_covered', False) is True


class WallZoom:
    def __init__(self, wall):
        self.wall = wall
        self.layers = {}
        self.covered = set()

    def conflicts(self, page):
        for i, layer in self.layers.items():
            if (any(k >= len(page.panes) or page.panes[k] != pane for k, pane in layer.signature)
                    or any(j != i and j not in layer.covered and not p.overlay and intersects(layer.box, p.box)
                           for j, p in enumerate(page.panes))):
                yield i

    def project(self, page, *, crossing=False):
        if not crossing:
            for i in tuple(self.conflicts(page)):
                del self.layers[i]
        return replace(page, panes=projected(page.panes, self.layers)) if self.layers else page

    def sync(self, widgets):
        if not self.layers and not self.covered:
            return
        hidden = {widgets[i] for layer in self.layers.values() for i in layer.covered if widgets.get(i)}
        host = self.wall.window()
        for widget in hidden ^ self.covered:
            covered = widget in hidden
            widget._wall_covered = covered
            player = host.players.get(widget)
            if player is not None:
                player.set_muted(covered or widget.muted or bool(getattr(host, '_match_sync_active', False)))
            if review := getattr(widget, '_replay_view', None):
                review.sync_audio()
            if not covered and widget in widgets.values():
                widget.show()
        for widget in hidden:
            widget.hide()
        self.covered = hidden

    def owner_at(self, point):
        widgets = self.wall._preset_widgets()
        for i in self.layers:
            if widgets.get(i) and widgets[i].geometry().contains(point):
                return i
        return None

    def reset(self, cell=None):
        if not self.layers and not self.covered:
            return
        if cell is None:
            self.layers.clear()
        else:
            del self.layers[cell]
        wall = self.wall
        if wall.free_page and wall.fullscreen_tile is None and wall.picture_in_picture_tiles is None:
            wall.layout_control.relayout_free()
        else:
            self.sync({})
