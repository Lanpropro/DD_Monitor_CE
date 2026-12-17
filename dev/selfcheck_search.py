"""回归自检：关注列表的搜索框（以前只有外壳，输入什么都不起作用）。

要钉住的：
  1. 按主播名 / 房间号 / 直播标题搜索，大小写不敏感；
  2. 多个词（空格分开）要全部命中才算匹配；
  3. 过滤只「藏起来」：条目顺序、置顶、多选态都不动；
  4. 藏起来的条目**不占位**（下面的卡片要顶上来的位置连续）；
  5. 一条都不匹配时给一句空态提示，不留一片空白；
  6. 清空搜索（清空按钮 / search.clear()）之后全部恢复；
  7. 过滤中收到状态刷新（resort）后过滤依然生效，新标题也参与搜索；
  8. 竖屏顶部那排头像跟着过滤；
  9. 进多选态会把搜索清掉（免得批量删除选中看不见的条目）。
 10. Ctrl+F 保持侧栏收放状态并聚焦搜索框；
 11. 18 个关注起自动切换紧凑列表，阈值与开关均可调整；
 12. 画面墙中的房间在卡片和竖屏头像条都有蓝色标记。
"""
import os
import sys
import time
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("DDM_NO_SAVE", "1")

from ddm import theme  # noqa: E402
from ddm.app import MainWindow  # noqa: E402
from ddm.widgets import NAV_ITEM_GAP, PORTRAIT_LIST_HEIGHT, PORTRAIT_LIST_WIDTH  # noqa: E402

ROOMS = [
    {"room_id": "9101", "uname": "小明的直播间", "title": "今晚打游戏",
     "live": True, "muted": True, "volume": 40, "quality": 250},
    {"room_id": "9102", "uname": "Alice", "title": "Morning Coffee",
     "live": False, "muted": True, "volume": 40, "quality": 250},
    {"room_id": "9103", "uname": "老张", "title": "钓鱼直播",
     "live": True, "muted": True, "volume": 40, "quality": 250},
    {"room_id": "9104", "uname": "Bob", "title": "深夜电台",
     "live": False, "muted": True, "volume": 40, "quality": 250},
]


def settle(app, seconds: float = 0.15) -> None:
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def ids(items) -> list:
    return [str(item.room.get("room_id")) for item in items]


@patch.object(MainWindow, 'sync_danmaku', lambda *args, **kwargs: None)
@patch.object(MainWindow, 'start_tile', lambda *args, **kwargs: None)
@patch.object(MainWindow, 'refresh_status', lambda *args, **kwargs: None)
@patch.object(MainWindow, 'refresh_account', lambda *args, **kwargs: None)
@patch.object(MainWindow, 'refresh_stats', lambda *args, **kwargs: None)
@patch.object(MainWindow, '_check_startup_update', lambda *args, **kwargs: None)
def main() -> None:
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:  # noqa: BLE001
        pass
    app = QApplication(sys.argv)
    app.setStyleSheet(theme.qss())
    window = MainWindow([dict(room) for room in ROOMS], [], state={})
    window.setGeometry(-9000, -9000, 1200, 700)
    window.show()
    settle(app, 0.4)
    sidebar = window.sidebar
    box = sidebar.list_box
    try:
        print("=== 1. 按主播名搜（中文子串）===")
        sidebar.search.setText("小明")
        settle(app)
        print(f"  「小明」-> {ids(sidebar.visible_items())}")
        assert ids(sidebar.visible_items()) == ["9101"]

        print("\n=== 2. 按房间号搜 ===")
        sidebar.search.setText("910")
        settle(app)
        print(f"  「910」-> {ids(sidebar.visible_items())}")
        assert ids(sidebar.visible_items()) == ["9101", "9102", "9103", "9104"]

        print("\n=== 3. 匹配直播标题 + 名称大小写不敏感 ===")
        sidebar.search.setText("morning")
        settle(app)
        print(f"  「morning」-> {ids(sidebar.visible_items())}")
        assert ids(sidebar.visible_items()) == ["9102"]
        sidebar.search.setText("ALICE")
        settle(app)
        print(f"  「ALICE」-> {ids(sidebar.visible_items())}")
        assert ids(sidebar.visible_items()) == ["9102"]

        print("\n=== 4. 多个词要全部命中（空格分开）===")
        sidebar.search.setText("Bob 9104")
        settle(app)
        print(f"  「Bob 9104」-> {ids(sidebar.visible_items())}")
        assert ids(sidebar.visible_items()) == ["9104"]
        sidebar.search.setText("深夜 钓鱼")
        settle(app)
        print(f"  「深夜 钓鱼」-> {ids(sidebar.visible_items())}（互斥词就该是空）")
        assert ids(sidebar.visible_items()) == []

        print("\n=== 5. 一条不匹配：空态提示顶上来，而且真的看得见 ===")
        hint = box.empty_hint
        print(f"  提示文字={hint.text()!r} 可见={hint.isVisible()}"
              f" 位置={hint.pos().x()},{hint.pos().y()} 高={hint.height()}")
        assert hint.isVisible(), "该显示空态提示"
        assert "深夜" in hint.text() and "钓鱼" in hint.text()
        assert box.height() >= box.EMPTY_HINT_HEIGHT, \
            "内容高度要容得下提示，否则它会被压没"

        print("\n=== 6. 清空搜索：全部回来，提示收掉 ===")
        sidebar.search.clear()
        settle(app)
        print(f"  清空后 -> {ids(sidebar.visible_items())}　提示可见={hint.isVisible()}")
        assert ids(sidebar.visible_items()) == ["9101", "9102", "9103", "9104"]
        assert not hint.isVisible()

        print("\n=== 7. 过滤只藏不排：条目顺序和置顶都不动 ===")
        before = ids(sidebar._items)                       # noqa: SLF001
        sidebar.toggle_pin({"room_id": "9103"})
        sidebar.apply_pins(["9103"])
        sidebar.sort_mode = "live"
        sidebar.resort(animate=False)
        settle(app)
        ordered = ids(sidebar._items)                      # noqa: SLF001
        print(f"  排序前 {before} -> 置顶 9103 + 开播优先 {ordered}")
        pinned_visible = [rid for rid in ordered if rid == "9103"]
        assert pinned_visible and ordered.index("9103") == 0, "置顶该在最前"
        sidebar.search.setText("老张")
        settle(app)
        print(f"  过滤「老张」后：可见 {ids(sidebar.visible_items())}，"
              f"内部顺序仍是 {ids(sidebar._items)}")
        assert ids(sidebar.visible_items()) == ["9103"]
        assert ids(sidebar._items) == ordered, "过滤不该改变条目顺序"
        # 藏起来的不能还占着位置：留下的那张要顶到最上面，
        # 而且内容该多高要按可见数算（控件本身被 QScrollArea 拉到视口高，看 minimumHeight）
        shown = sidebar.visible_items()
        print(f"  第一张 y={shown[0].y()}；内容高 {box.minimumHeight()}，"
              f"一张 {box.slot_height()}px（共 {len(shown)} 张可见）")
        header = sidebar._folder_buttons[sidebar.folder_for(shown[0].room["room_id"])]
        first_y = header.geometry().bottom() + 1 + NAV_ITEM_GAP
        assert shown[0].y() == first_y, "首张可见卡片应紧接当前文件夹标题"
        assert box.minimumHeight() <= first_y + len(shown) * box.slot_height() + 1, \
            f"内容高度该只算可见的那 {len(shown)} 张，实际 {box.minimumHeight()}"

        print("\n=== 8. 过滤中收到状态刷新：过滤保留，新标题参与搜索 ===")
        sidebar.search.setText("小明")
        settle(app)
        item = next(entry for entry in sidebar._items
                    if str(entry.room.get("room_id")) == "9101")
        item.room["title"] = "改成了新标题 ABC"
        sidebar.resort(animate=False)                      # 状态刷新的出口
        settle(app)
        print(f"  刷新后「小明」仍可见 {ids(sidebar.visible_items())}")
        assert ids(sidebar.visible_items()) == ["9101"], "状态刷新不该把过滤弄丢"
        sidebar.search.setText("abc")
        settle(app)
        print(f"  用新标题「abc」搜 -> {ids(sidebar.visible_items())}")
        assert ids(sidebar.visible_items()) == ["9101"], "刷新后的直播标题也应参与搜索"

        print("\n=== 9. 竖屏顶部头像排跟着过滤 ===")
        sidebar.search.clear()
        window.setGeometry(-9000, -9000, 500, 1000)        # 转竖屏
        window._apply_orientation("portrait")
        settle(app, 0.35)
        assert window.orientation == "portrait", window.orientation
        print(f"  竖屏　侧栏 side={sidebar.side}")
        sidebar.set_collapsed(True, animate=False)
        sidebar.search.setText("老张")
        settle(app)
        strip_rooms = [str(room.get("room_id")) for room in sidebar._head_strip._rooms]  # noqa: SLF001
        print(f"  过滤「老张」后头像排={strip_rooms}")
        assert strip_rooms == ["9103"], "竖屏头像排也该只剩匹配的那几个"

        print("\n=== 10. 进多选态会把搜索清掉 ===")
        sidebar.search.setText("老张")
        settle(app)
        sidebar.set_select_mode(True)
        settle(app)
        print(f"  进多选后 搜索框={sidebar.search.text()!r}"
              f" 过滤词={sidebar.filter_text!r} 可见={len(sidebar.visible_items())}")
        assert sidebar.search.text() == "" and sidebar.filter_text == ""
        assert len(sidebar.visible_items()) == len(sidebar._items)   # noqa: SLF001

        print("\n=== 11. Ctrl+F：保留收起状态并聚焦搜索 ===")
        sidebar.set_select_mode(False)
        sidebar.set_collapsed(True, animate=False)
        sidebar.search.setText("Alice")
        sidebar.find_shortcut.activated.emit()
        settle(app)
        popup = sidebar.navigation.search_popup
        assert sidebar.collapsed
        assert popup.input.hasFocus(), "Ctrl+F 后焦点应在搜索框"
        assert popup.input.selectedText() == "Alice", "已有搜索词应全选，方便直接替换"
        popup.close_button.click()
        assert not sidebar.filter_text
        sidebar.set_collapsed(False, animate=False)

        print("\n=== 12. 自动紧凑：默认 18 个，阈值和开关可调 ===")
        window.setGeometry(-9000, -9000, 1200, 700)
        window._apply_orientation("landscape")
        settle(app, 0.35)
        assert window.orientation == "landscape" and sidebar.side == "left"
        for index in range(14):
            room_id = str(9200 + index)
            sidebar.add_room({"room_id": room_id, "uname": f"测试{index}",
                              "title": "", "live": False})
        assert len(sidebar.items()) == 18
        sidebar.set_compact_policy(True, True, 18)
        print(f"  18 个关注：card_mode={sidebar.card_mode}")
        assert sidebar.card_mode is False
        sidebar.remove_room({"room_id": "9213"})
        assert len(sidebar.items()) == 17 and sidebar.card_mode is True
        sidebar.set_compact_policy(True, True, 17)
        assert sidebar.card_mode is False, "调整阈值后应立即重算"
        sidebar.set_compact_policy(True, False, 2)
        assert sidebar.card_mode is True, "关闭自动紧凑后应保留大卡片偏好"

        print("\n=== 13. 在墙标记：上墙出现、清空格子后消失 ===")
        marked = next(item for item in sidebar.items()
                      if str(item.room.get("room_id")) == "9101")
        tile = window.wall.tiles[0]
        tile.set_room(marked.room)
        window._refresh_meta()                           # noqa: SLF001
        settle(app)
        print(f"  上墙后 property={marked.property('onWall')}"
              f" strip={sidebar._head_strip._on_wall_ids}")  # noqa: SLF001
        assert marked.property("onWall") is True
        assert not hasattr(marked, "wall_badge"), "只保留蓝框，不显示『在墙』文字"
        window._apply_orientation("portrait")
        sidebar.set_collapsed(True, animate=False)
        settle(app)
        assert "9101" in sidebar._head_strip._on_wall_ids     # noqa: SLF001
        tile.set_room(None)
        window._refresh_meta()                           # noqa: SLF001
        settle(app)
        assert marked.property("onWall") is False

        print("\n=== 14. 竖屏紧凑横栏：按钮不溢出，往返后模式保持 ===")
        sidebar.set_compact_policy(True, True, 17)
        window.setGeometry(-9000, -9000, 500, 1000)
        window._apply_orientation("portrait")
        settle(app, 0.4)
        assert sidebar.side == "top" and not sidebar.card_mode
        sidebar.set_collapsed(False, animate=False)
        settle(app)
        first = sidebar.items()[0]
        print(f"  横栏={sidebar.height()} 卡片={first.width()}x{first.height()} "
              f"滚动区高={sidebar.scroll.height()} 右侧={sidebar._bar_right.width()}x"
              f"{sidebar._bar_right.height()}")  # noqa: SLF001
        assert (first.width(), first.height()) == (PORTRAIT_LIST_WIDTH, PORTRAIT_LIST_HEIGHT)
        assert sidebar.list_box.horizontal
        assert first.thumb._preview_rect() == first.thumb.rect()
        assert sidebar.scroll.viewport().height() >= first.height()
        # The current portrait header arranges these controls horizontally.
        header = sidebar._bar_row
        controls = sidebar.layout_button, sidebar.settings_button, sidebar.account_row
        def positions():
            return tuple(widget.mapTo(header, widget.rect().center()).x() for widget in controls)

        height = sidebar.height()
        assert all(widget.isVisible() and header.isAncestorOf(widget) for widget in controls)
        compact_positions = positions()
        assert 0 < compact_positions[0] < compact_positions[1] < compact_positions[2] < header.width()
        sidebar.set_layout_name(window.wall.layout_id)
        assert sidebar.layout_button.accessibleName() == "布局预设"
        sidebar.set_compact_policy(True, False, 18)
        settle(app)
        assert sidebar.card_mode and first.height() == 128
        assert sidebar.height() == height and positions() == compact_positions, "切换卡片密度不应移动顶部按钮"
        sidebar.set_compact_policy(True, True, 18)
        sidebar.add_room({"room_id": "9213", "uname": "第18个关注", "live": False})
        settle(app)
        assert len(sidebar.items()) == 18 and not sidebar.card_mode
        assert first.height() == PORTRAIT_LIST_HEIGHT, "达到默认阈值时竖屏也应自动紧凑"
        window.setGeometry(-9000, -9000, 1200, 700)
        window._apply_orientation("landscape")
        settle(app, 0.4)
        assert sidebar.side == "left" and not sidebar.card_mode
        assert sidebar.layout_button.accessibleName() == "布局预设"
        sidebar.set_compact_policy(True, False, 18)
        assert sidebar.card_mode, "关闭自动紧凑后应立即恢复大卡片"
    finally:
        window.close()
        settle(app, 0.2)
    print("\n全部通过")


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)
