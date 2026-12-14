"""隔离验收版的实际控件坐标和气泡避让。"""
from PySide6.QtCore import QPoint, QRect

from .qt_stage import GROUPS


def host_anchors(host, page):
    area, bar, wall = host.centralWidget(), host.sidebar, host.wall
    nav = bar.navigation

    def bounds(widget):
        if not widget.isVisible():
            return QRect()
        return QRect(widget.mapTo(area, QPoint()), widget.size()).intersected(area.rect())

    controls = dict(rail=nav.rail, follow=nav.follow_button, functions=bar.workspace_controls.launcher,
                    layout=bar.layout_button, clear=bar.clear_wall_button, replay=bar.replay_button,
                    pip=bar.picture_in_picture_button, monitor=nav.monitor_button,
                    notice=bar.notification_button, theme=bar.appearance_button, settings=bar.settings_button,
                    add=nav.add_button, wall=wall)
    controls['global'] = bar.wall_settings_button
    r = {key: bounds(widget) for key, widget in controls.items()}
    r['list'] = bounds(bar)
    if bar.side == 'left':
        r['list'].setLeft(r['rail'].right() + 1)
    for i, group in enumerate(GROUPS, 1):
        region = QRect()
        for key in group:
            region |= r[key]
        r[f'area{i}'] = region

    tiles = wall.visible_tiles()
    playing = [tile for tile in tiles if tile.room.get('room_id')]
    empty = [tile for tile in tiles if not tile.room.get('room_id')]
    order = empty + playing if page in ('double', 'drag') else playing + empty
    r['tile0'] = bounds(order[0]) if order else r['wall']
    r['tile1'] = bounds(order[1]) if len(order) > 1 else r['tile0']
    if page in ('double', 'drag'):
        cards = [item for item in bar.items() if item.room.get('live') and item.isVisible()
                 and not item.visibleRegion().isEmpty()]
        cards.sort(key=lambda item: bool(item.property('onWall')))
        for i, item in enumerate(cards):
            r[f'live{i}'] = bounds(item).intersected(r['list'])
        r['room0'] = r['room1'] = r.get('live0', r['list'])
        if page == 'drag':
            r['tile1'] = r['tile0']
            for i, tile in enumerate(empty):
                r[f'drop{i}'] = bounds(tile)
    if page == 'divider':
        line = next(iter(wall._divider_rects.values()), QRect())
        r['divide'] = line.translated(wall.mapTo(area, QPoint())) if line.isValid() else r['wall']
    if page in ('volume', 'pause', 'chat', 'full'):
        r[page] = r['tile0']
        if playing and page != 'full':
            tile = playing[0]
            controls = dict(volume=[tile.volume_button, tile.volume_slider],
                            pause=[tile.pause_button, tile.reload_button], chat=[tile.danmaku_button])
            for i, control in enumerate(controls[page]):
                if control.isVisible():
                    r[page if i == 0 else 'extra'] = bounds(control)
    return r


def card_position(stage, size, previous):
    """留在同一位置，除非遮住当前目标或越过窗边。"""
    w, h = size.width(), size.height()
    right, bottom = max(12, stage.width() - w - 18), max(12, stage.height() - h - 18)
    if stage.page == 'overview':
        return QPoint(right // 2, min(bottom, int(stage.height() * .61)))
    avoid = []
    for key in stage.highlights():
        rect = stage.r[key]
        if key.startswith('tile') or key == 'wall' or rect == stage.r.get('tile0'):
            rect = QRect(rect.center() - QPoint(42, 35), rect.center() + QPoint(42, 35))
        avoid.append(rect.adjusted(-12, -12, 12, 12))
    dock = QPoint(min(right, max(424, stage.r['list'].right() + 24)), max(12, bottom // 2))
    candidates = [dock, QPoint(right, bottom), QPoint(right, 18), QPoint(18, bottom), QPoint(18, 18)]
    if previous is not None:
        candidates.insert(0, QPoint(min(previous.x(), right), min(previous.y(), bottom)))
    return min(candidates, key=lambda p: sum(QRect(p, size).intersects(rect) for rect in avoid))
