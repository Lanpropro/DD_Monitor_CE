"""隔离验收版的实际控件坐标和气泡避让。"""
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtWidgets import QWidget

from .qt_stage import GROUPS


def guide_panel(host, page):
    bar = host.sidebar
    if page in ('layout', 'split'):
        # 侧栏在 show() 返回后才记录选择器，首帧直接取正在显示的子窗口。
        pickers = bar.findChildren(QWidget, 'LayoutPicker', Qt.FindDirectChildrenOnly)
        return next((picker for picker in pickers if picker.isVisible()), None)
    return {
        'functions': bar.workspace_controls.popup,
        'clear': host.wall_removal.menu,
        'global': host.wall_quick_settings.menu,
        'replay': host.wall_replay.dialog,
        'pip': host.picture_in_picture.dialog,
        'monitor': bar.navigation.monitor_menu,
        'notice': bar.notification_button.center,
        'add': getattr(bar, 'room_add_panel', None),
    }.get(page)


def host_anchors(host, page, practice=None):
    area, bar, wall = host.centralWidget(), host.sidebar, host.wall
    nav = bar.navigation

    def bounds(widget, *, clip=True):
        if not widget.isVisible():
            return QRect()
        origin = area.mapFromGlobal(widget.mapToGlobal(QPoint()))
        rect = QRect(origin, widget.size())
        return rect.intersected(area.rect()) if clip else rect

    controls = dict(rail=nav.rail, follow=nav.follow_button, functions=bar.workspace_controls.launcher,
                    layout=bar.layout_button, clear=bar.clear_wall_button, replay=bar.replay_button,
                    pip=bar.picture_in_picture_button, monitor=nav.monitor_button,
                    notice=bar.notification_button, theme=bar.appearance_button, settings=bar.settings_button,
                    add=nav.collapsed_add_button if bar.collapsed else nav.add_button, wall=wall)
    controls['global'] = bar.wall_settings_button
    r = {key: bounds(widget) for key, widget in controls.items()}
    panel = guide_panel(host, page)
    if panel is not None and panel.isVisible():
        r['flyout'] = bounds(panel)
        if page == 'functions':
            center = bar.workspace_controls
            if center.entries:
                r['search'] = bounds(center.search)
            else:
                r['store'] = bounds(center.store_button)
        elif page == 'add':
            r['import'] = bounds(panel.import_button)
        elif page == 'clear':
            if host.wall_removal.selected:
                r['selected'] = bounds(panel.remove_button, clip=False)
            elif panel.undo_button.isEnabled():
                r['undo'] = bounds(panel.undo_button, clip=False)
            else:
                r['select'] = bounds(panel.preview, clip=False)
    r['list'] = bounds(bar)
    if bar.side == 'left':
        r['list'].setLeft(r['rail'].right() + 1)
    for i, group in enumerate(GROUPS, 1):
        region = QRect()
        for key in group:
            region |= r[key]
        r[f'area{i}'] = region

    tiles = wall.visible_tiles()
    if practice:
        tiles = [practice.players.get(tile, tile) for tile in practice.slots()]
        if practice.zoom:
            tiles = [practice.zoom]
    playing = [tile for tile in tiles if tile.room.get('room_id')]
    empty = [tile for tile in tiles if not tile.room.get('room_id')]
    order = empty + playing if page in ('double', 'drag') else playing + empty
    r['tile0'] = bounds(order[0]) if order else r['wall']
    r['tile1'] = bounds(order[1]) if len(order) > 1 else r['tile0']
    if practice and not tiles:
        r['tile0'] = r['tile1'] = QRect()
    if page == 'panel' and not practice:
        # 视频格切换后会从 visible_tiles 消失，接下来跟踪弹幕格自己的选择器。
        panes = wall.pane_danmaku
        panels = [p for p in panes.panels.values() if p.isVisible() and p not in panes.floating]
        if panels:
            panel = max(panels, key=lambda p: (p.source_picker.expanded, panes.target(p) is None))
            picker = panel.source_picker
            if not picker.wall_sources() and panes.target(panel) is None:
                r['noSource'] = r['list']
            elif picker.expanded:
                r['choices'] = QRect()
                for button in picker.buttons.values():
                    r['choices'] |= bounds(button).intersected(bounds(picker.scroll.viewport()))
                r['tray'] = bounds(picker.tray)
            elif panes.target(panel) is None:
                r['source'] = bounds(picker.anchor)
            else:
                r['linked'] = bounds(picker.anchor)
        elif empty:
            r['tile1'] = bounds(empty[0])
    if practice and page == 'panel':
        r['tile1'] = bounds(empty[0]) if empty else QRect()
    if page in ('double', 'drag') or (practice and page in ('swap', 'volume', 'pause', 'chat', 'full')):
        items = practice.cards if practice else bar.items()
        cards = [item for item in items if item.room.get('live') and item.isVisible()
                 and not item.visibleRegion().isEmpty()]
        cards.sort(key=lambda item: bool(item.property('onWall')))
        for i, item in enumerate(cards):
            r[f'live{i}'] = bounds(item).intersected(r['list'])
        r['room0'] = r['room1'] = r.get('live0', r['list'])
        if practice and page == 'double' and practice.players:
            r['tile0'] = bounds(playing[0])
            r['room0'] = bounds(playing[0].card)
        if page == 'drag':
            r['tile1'] = r['tile0']
            for i, tile in enumerate(empty):
                r[f'drop{i}'] = bounds(tile)
    if page == 'divider':
        line = next(iter(wall._divider_rects.values()), QRect())
        r['divide'] = line.translated(wall.mapTo(area, QPoint())) if line.isValid() else r['wall']
    if page in ('volume', 'pause', 'chat', 'full'):
        r[page] = r['tile0']
        if playing:
            r['player'] = bounds(playing[0])
            tile = playing[0]
            controls = dict(volume=[tile.volume_button, tile.volume_slider],
                            pause=[tile.pause_button, tile.reload_button], chat=[tile.danmaku_button],
                            full=[tile.fullscreen_button, tile.close_button])
            for i, control in enumerate(controls[page]):
                if control.isVisible():
                    r[page if i == 0 else 'extra'] = bounds(control)
    return r


def card_position(stage, size, previous):
    """气泡靠近当前目标。同组相邻按钮只做小范围移动时保留原位。"""
    w, h = size.width(), size.height()
    right, bottom = max(12, stage.width() - w - 18), max(12, stage.height() - h - 18)

    def clamp(x, y):
        return QPoint(max(12, min(right, x)), max(12, min(bottom, y)))

    if stage.page == 'overview':
        return clamp((stage.width() - w) // 2, int(stage.height() * .61))
    r = stage.r
    targets = [r[key] for key in stage.highlights()]
    anchor = r.get('flyout') or (targets[0] if targets else r['wall'])
    if stage.page == 'follow' and not r['list'].isEmpty():
        anchor = r['list']
    if stage.page in ('double', 'drag') and len(targets) > 1:
        anchor = targets[-1]
    gap = 20
    x = anchor.center().x() - w // 2
    y = anchor.center().y() - h // 2
    if stage.page == 'follow':
        y = 18
    cue = stage.cue()
    if cue:
        anchor = anchor.united(cue[0])
    candidates = [clamp(anchor.right() + gap, y), clamp(anchor.left() - w - gap, y),
                  clamp(x, anchor.bottom() + gap), clamp(x, anchor.top() - h - gap)]
    if 'player' in r:
        tile = r['player']
        candidates.extend([clamp(tile.right() + gap, y), clamp(x, tile.bottom() + gap),
                           clamp(tile.left() - w - gap, y), clamp(x, tile.top() - h - gap)])
    if previous is not None:
        candidates.insert(0, clamp(previous.x(), previous.y()))

    def score(pos):
        box = QRect(pos, size).adjusted(-10, -10, 10, 10)
        overlap = sum(box.intersects(rect) for rect in targets)
        obstruct = 'player' in r and box.intersects(r['player'])
        covered = box.intersected(r.get('flyout', QRect()))
        if cue and box.intersects(cue[0]):
            overlap += 1
        # 对齐目标边缘时距离最小，允许上一个位置在 90 像素内保持不变。
        center = box.center()
        dx = max(abs(center.x() - anchor.center().x()) - (anchor.width() + w) // 2, 0)
        dy = max(abs(center.y() - anchor.center().y()) - (anchor.height() + h) // 2, 0)
        return covered.width() * covered.height(), overlap, obstruct, dx + dy - (90 if previous == pos else 0)

    return min(candidates, key=score)
