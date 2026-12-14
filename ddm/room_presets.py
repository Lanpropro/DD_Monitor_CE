"""Named wall snapshots: validate only the fields belonging to a room combination."""
from copy import deepcopy

from . import layouts, resize_layout, snap_grid


def collection(value):
    if not isinstance(value, dict):
        return {"version": 1, "items": []}
    items = value.get("items", [])
    result = [deepcopy(item) for item in items if isinstance(item, dict)] if isinstance(items, list) else []
    from uuid import uuid4
    seen = set()
    for item in result:
        key = item.get("id")
        if not isinstance(key, str) or not key or key in seen:
            item["id"] = uuid4().hex
        seen.add(item["id"])
    return {"version": value.get("version", 1), "items": result}


def partition(identifier):
    preset = layouts.BY_ID[identifier]
    if layouts.is_portrait_layout(identifier):
        small = len(preset["spec"][2]) - 1 - int(preset.get("danmaku") is not None)
        return resize_layout.portrait_partition(small, preset.get("danmaku") is not None,
                                               layouts.PORTRAIT_SMALL_COLUMNS)
    return resize_layout.build_partition(preset["spec"][2])


def validate_ratios(identifier, ratios):
    if not isinstance(ratios, dict):
        raise ValueError("布局比例无效")
    if size := layouts.snap_grid_size(identifier):
        if not ratios:
            return {}
        return {'grid': snap_grid.validate(size, ratios.get('grid'))}
    if identifier == "corner":
        keys = ("width", "height", "right")
        values = [ratios.get(key) for key in keys]
        bottom = ratios.get("bottom")
        if (not isinstance(bottom, (list, tuple)) or len(bottom) != 2
                or not all(type(v) in (int, float) and 0 < v < 1 for v in values + list(bottom))
                or bottom[0] >= bottom[1]):
            raise ValueError("布局比例无效")
        return dict(zip(keys, values), bottom=list(bottom))
    weights = resize_layout.validated_weights(ratios, partition(identifier))
    if weights.keys() != ratios.keys():
        raise ValueError("布局比例无效")
    return weights


def snapshot_ratios(wall):
    if wall.layout_id == 'corner':
        return wall.corner_ratios()
    if layouts.snap_grid_size(wall.layout_id):
        cells = wall.snap_grid.cells()
        return {'grid': cells} if cells != wall._cells() else {}
    ratios = {key: list(values) for key, values in wall._layout_ratios.get(wall.layout_id, {}).items()}
    # Freeze viewport-dependent defaults, such as the portrait main pane's 16:9 ratio.
    for (key, _), (_, _, sizes) in wall._preset_dividers.items():
        ratios.setdefault(key, [size / sum(sizes) for size in sizes])
    return ratios


def validate(snapshot):
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("layout"), dict):
        raise ValueError("组合数据不完整")
    source = snapshot["layout"]
    identifier = source.get("id")
    if not isinstance(identifier, str):
        raise ValueError("该组合使用的布局暂不支持")
    free_page = None
    if identifier.startswith('free:'):
        from .free_layout_wall import FreePage, PAGE_KEY
        if not PAGE_KEY.fullmatch(identifier):
            raise ValueError("自由布局标识无效")
        free_page = FreePage.from_state(source.get('free'))
    elif identifier not in layouts.BY_ID:
        raise ValueError("该组合使用的布局暂不支持")
    count = free_page.video_count if free_page else layouts.capacity(identifier)
    default_dm = layouts.danmaku_cell(identifier)
    panels = None
    if "panels" in source:
        if free_page:
            raise ValueError('自由布局的弹幕来源应保存在格子中')
        from .pane_danmaku import validate_panels
        panels = validate_panels(source["panels"], count)
        if any(item["source"] is not None and (item["source"] >= count or
                item["source"] in {panel["cell"] for panel in panels}) for item in panels):
            raise ValueError("弹幕来源越界")
    dm = source.get("danmaku_cell")
    if panels is not None:
        dm = None
    elif default_dm is None:
        if dm is not None:
            raise ValueError("当前布局不能放置弹幕格")
    elif type(dm) is not int or not 0 <= dm < count or (
            layouts.is_portrait_layout(identifier) and dm != default_dm):
        raise ValueError("弹幕格位置无效")
    ratios = {} if free_page else validate_ratios(identifier, source.get("ratios"))
    slots = snapshot.get("slots")
    cells = set(range(count)) - {dm}
    if not isinstance(slots, list) or len(slots) != len(cells):
        raise ValueError("直播格子数量与布局不一致")
    result, seen, rooms = [], set(), set()
    for slot in slots:
        if not isinstance(slot, dict):
            raise ValueError("直播格子数据无效")
        cell, rid = slot.get("cell"), slot.get("room_id")
        if type(cell) is not int or cell not in cells or cell in seen:
            raise ValueError("直播格子位置重复或越界")
        if not isinstance(rid, str) or (rid and rid in rooms):
            raise ValueError("直播间标识无效或重复")
        volume, channel, muted = slot.get("volume"), slot.get("audio_channel"), slot.get("muted")
        if type(volume) is not int or not 0 <= volume <= 100:
            raise ValueError("音量必须在 0～100 之间")
        if type(channel) is not int or channel not in range(6) or type(muted) is not bool:
            raise ValueError("声道或静音状态无效")
        seen.add(cell)
        if rid:
            rooms.add(rid)
        label = slot.get("label")
        result.append(dict(cell=cell, room_id=rid, volume=volume, muted=muted,
                           audio_channel=channel, label=label if isinstance(label, str) else rid))
    layout = dict(id=identifier, ratios=deepcopy(ratios), danmaku_cell=dm)
    if free_page:
        layout['free'] = free_page.state()
    if panels is not None:
        layout["panels"] = panels
    return {"layout": layout,
            "slots": sorted(result, key=lambda slot: slot["cell"])}


def same(first, second):
    """Names and cached labels are presentation; compare the saved wall state only."""
    def canonical(value):
        if isinstance(value, dict):
            return {k: canonical(v) for k, v in value.items() if k not in ("label", "name", "id")}
        if isinstance(value, list):
            return [canonical(v) for v in value]
        return round(value, 10) if isinstance(value, float) else value
    # The layout ID must participate even though collection item IDs do not.
    return (first["layout"]["id"] == second["layout"]["id"]
            and canonical(first) == canonical(second))


def default_layout_ratios(identifier):
    if identifier == 'corner':
        return dict(width=2 / 3, height=2 / 3, right=1 / 2, bottom=[1 / 3, 2 / 3])
    return {}


def partition_weights(identifier, ratios):
    if identifier != 'corner':
        return ratios
    first, second = ratios['bottom']
    return {'root': [ratios['height'], 1 - ratios['height']],
            'root/0': [ratios['width'], 1 - ratios['width']],
            'root/0/1': [ratios['right'], 1 - ratios['right']],
            'root/1': [first, second - first, 1 - second]}


def corner_ratios_from_weights(weights):
    bottom = weights['root/1']
    return dict(width=weights['root/0'][0], height=weights['root'][0],
                right=weights['root/0/1'][0], bottom=[bottom[0], sum(bottom[:2])])


def partition_defaults(identifier, node, rect, gap):
    if node.key != 'root' or not layouts.is_portrait_layout(identifier):
        return node.weights
    main = max(80, int(rect.width() * 9 / 16))
    dm = max(140, int(rect.height() * .22)) if layouts.danmaku_cell(identifier) is not None else 0
    small = max(1, rect.height() - main - dm - gap * (len(node.children) - 1))
    return [main, small, dm] if dm else [main, small]


def thumbnail_geometry(snapshot, area):
    """Use the same partition geometry as playback; no screenshot or player is created."""
    from PySide6.QtCore import QSize
    identifier = snapshot["layout"]["id"]
    if 'free' in snapshot['layout']:
        from .free_layout_wall import FreePage
        return FreePage.from_state(snapshot['layout']['free']).geometry(area, layouts.is_portrait_layout(identifier))
    if size := layouts.snap_grid_size(identifier):
        occupied = {slot['cell'] for slot in snapshot['slots'] if slot['room_id']}
        chat = {panel['cell'] for panel in snapshot['layout'].get('panels', ())}
        occupied.update(chat)
        cells = snapshot['layout']['ratios'].get('grid', layouts.even_cells(size, size))
        cells = snap_grid.with_occupied(cells, occupied)
        aspect = snap_grid.aspect_tracks(cells, occupied, chat) if identifier == layouts.ASPECT_GRID else None
        rectangles = snap_grid.geometry(size, cells, area, 3, aspect=aspect)
        return {cell: rect for cell, rect in rectangles.items() if cell in occupied}
    ratios = partition_weights(identifier, snapshot['layout']['ratios'])
    def defaults(node, rect):
        if node.key != "root" or not layouts.is_portrait_layout(identifier):
            return node.weights
        main = rect.width() * 9 / 16
        dm = rect.height() * .22 if layouts.danmaku_cell(identifier) is not None else 0
        small = max(1, rect.height() - main - dm - 3 * (len(node.children) - 1))
        return [main, small, dm] if dm else [main, small]
    return resize_layout.geometry(partition(identifier), area, 3, lambda _: QSize(1, 1),
                                  ratios, defaults)[0]
