"""离线自检：关注卡片多选、整组移动和置顶边界。"""
import os
import sys

from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from ddm import theme  # noqa: E402
from ddm.follow_folders import UNCLASSIFIED
from ddm.widgets import Sidebar  # noqa: E402


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyleSheet(theme.qss())
    rooms = [{"room_id": room_id, "uname": room_id.upper()} for room_id in
             ("p1", "p2", "a", "b", "c", "d")]
    sidebar = Sidebar(rooms)
    sidebar.rename_folder(UNCLASSIFIED, "Items")
    sidebar.setGeometry(-8000, -8000, 248, 600)
    sidebar.show()
    app.processEvents()
    assert not hasattr(sidebar, 'sort_button')
    for width in (248, 280, 360):
        sidebar.resize(width, 600)
        sidebar.navigation.count.setText('101')
        app.processEvents()
        label = sidebar.navigation.count
        assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
        for button in (sidebar.navigation.add_button, sidebar.navigation.manage_button, sidebar.toggle_button):
            assert not label.geometry().intersects(button.geometry())
    sidebar.resize(248, 600)
    for folder in sidebar.folders:
        menu = sidebar._folder_buttons[folder['id']]._context_menu()
        sort_action = next(action for action in menu.actions() if action.text() == '排序')
        actions = sort_action.menu().actions()
        assert [action.text() for action in actions if action.isCheckable()] == [
            text for _mode, text in sidebar.SORT_MODES]
        assert sum(action.isChecked() for action in actions) == 1
        assert any(action.text() == '固定当前显示顺序' for action in actions)
        menu.deleteLater()
    for side in ("left", "top", "left", "top", "left"):
        sidebar.set_side(side)
        app.processEvents()
        button = sidebar.batch_button
        assert button.text() == "" and button.kind == 'multiselect' and button.isVisible()
        assert button.accessibleName() == "多选直播间"
        if side == "left":
            assert button.parentWidget() is sidebar.navigation.filters
            box = sidebar.navigation.filters.layout()
            assert box.indexOf(button) == box.indexOf(sidebar.refresh_button) - 1
            assert sidebar._header_row.layout().indexOf(button) == -1
            assert button.width() == button.height() == 26
        QTest.mouseClick(button, Qt.LeftButton)
        assert sidebar.select_mode and button.isChecked()
        assert sidebar.account_row.isHidden() and sidebar.tool_row.isHidden()
        assert sidebar.normal_bar.isHidden() and not sidebar.batch_bar.isHidden()
        card = sidebar.items()[0]
        assert card._layout.indexOf(card.check) == -1
        assert card.check.parentWidget() is card.thumb
        assert card.check.y() == 2
        assert card.check.x() == card.thumb.width() - card.check.width() - 2
        assert card.thumb.rect().contains(card.check.geometry())
        assert card.mask().isEmpty() and card.graphicsEffect() is None
        QTest.mouseClick(card.check, Qt.LeftButton)
        assert card.is_checked()
        if side == 'left':
            sidebar.navigation.follow_button.click()
            assert not sidebar.batch_bar.isVisible() and not card.isVisible()
            sidebar.navigation.follow_button.click()
            assert sidebar.batch_bar.isVisible() and card.isVisible() and card.is_checked()
        assert not card.property('sortSelected'), '多选仅用角标标记，不增加卡片描边'
        sidebar.set_select_mode(False)
        assert not button.isChecked()
        assert not sidebar.account_row.isHidden()
        assert sidebar.tool_row.isHidden()
        assert sidebar.settings_button.isVisible() and sidebar.wall_settings_button.isVisible()
        assert card.mask().isEmpty() and card.check.isHidden() and not card.is_checked()
    sidebar.set_select_mode(True)
    for side in ('top', 'left', 'top', 'left'):
        sidebar.set_side(side)
        app.processEvents()
        assert sidebar.select_mode and sidebar.account_row.isHidden()
        assert sidebar.tool_row.isHidden() and sidebar.normal_bar.isHidden()
        assert not sidebar.batch_bar.isHidden()
        for card in sidebar.items():
            assert card.mask().isEmpty() and card.graphicsEffect() is None
            assert card.check.y() == 2 and card.thumb.rect().contains(card.check.geometry())
    for card_mode in (False, True):
        sidebar.set_card_mode(card_mode)
        app.processEvents()
        for card in sidebar.items():
            assert card.thumb.rect().contains(card.check.geometry())
            check_rect = QRect(card.check.mapTo(card, QPoint()), card.check.size())
            assert not card.name_label.geometry().intersects(check_rect)
            if not card_mode:
                assert not card.platform_badge.geometry().intersects(check_rect)
    sidebar.set_select_mode(False)
    sidebar.apply_pins(["p1", "p2"])

    def order() -> list[str]:
        return [str(item.room["room_id"]) for item in sidebar.items()]

    def item(room_id: str):
        return next(entry for entry in sidebar.items()
                    if str(entry.room["room_id"]) == room_id)

    for room_id in ("p2", "b", "d"):
        QTest.mouseClick(item(room_id), Qt.LeftButton, Qt.ControlModifier)
    assert sidebar.selected_sort_ids() == ["p2", "b", "d"]
    assert all(item(room_id).property("sortSelected") for room_id in ("p2", "b", "d"))
    menu = item("b")._context_menu()
    next(action for action in menu.actions() if action.text() == "将选中的 3 张移到最前").trigger()
    assert order() == ["p2", "p1", "b", "d", "a", "c"]
    assert sidebar.pinned == ["p2", "p1"]
    assert sidebar.custom_order == order()
    next(action for action in item("b")._context_menu().actions()
         if action.text() == "将选中的 3 张移到最后").trigger()
    assert order() == ["p1", "p2", "a", "c", "b", "d"]

    QTest.mouseClick(item("a"), Qt.LeftButton)
    assert sidebar.selected_sort_ids() == []
    QTest.mouseClick(item("a"), Qt.LeftButton, Qt.ControlModifier)
    QTest.mouseClick(item("b"), Qt.LeftButton, Qt.ShiftModifier)
    assert sidebar.selected_sort_ids() == ["a", "c", "b"]
    sidebar.clear_sort_selection()

    QTest.mouseClick(item("b"), Qt.LeftButton, Qt.ControlModifier)
    QTest.mouseClick(item("d"), Qt.LeftButton, Qt.ControlModifier)
    assert sidebar.dragged_room_ids("b") == ["b", "d"]
    sidebar.show_drop_indicator("b", 2)
    assert item("b").isHidden() and item("d").isHidden()
    sidebar.finish_drag("b", sidebar.list_box.mapToGlobal(QPoint(10, item("p1").y())))
    assert order() == ["p1", "p2", "b", "d", "a", "c"]
    assert not item("b").isHidden() and not item("d").isHidden()
    assert sidebar.selected_sort_ids() == ["b", "d"]

    sidebar.clear_sort_selection()
    QTest.mouseClick(item("p2"), Qt.LeftButton, Qt.ControlModifier)
    QTest.mouseClick(item("b"), Qt.LeftButton, Qt.ControlModifier)
    assert sidebar.reorder_items(sidebar.selected_sort_ids(), 0)
    assert order() == ["p2", "p1", "b", "d", "a", "c"]
    assert sidebar.pinned == ["p2", "p1"]

    sidebar.search.setText("P")
    assert sidebar.selected_sort_ids() == []
    assert not any(action.text() == "管理排序…"
                   for action in sidebar._folder_buttons[sidebar.folders[0]["id"]]._context_menu().actions())

    sidebar.search.clear()
    sidebar.set_select_mode(True)
    QTest.mouseClick(item("a"), Qt.LeftButton)
    QTest.mouseClick(item("c"), Qt.LeftButton)
    assert sidebar.selected_sort_ids() == ["a", "c"]
    assert sidebar.dragged_room_ids("a") == ["a", "c"]
    assert not item("a").property("sortSelected") and not item("c").property("sortSelected")
    next(action for action in item("a")._context_menu().actions()
         if action.text() == "将选中的 2 张移到最前").trigger()
    assert order() == ["p2", "p1", "a", "c", "b", "d"]
    assert sidebar.selected_sort_ids() == ["a", "c"]
    sidebar.search.setText("A")
    assert sidebar.selected_sort_ids() == ["a"], "隐藏的勾选卡片不能被拖动"
    assert not item('c').check.isVisible(), '筛选隐藏卡片时，角标也必须隐藏'
    sidebar.search.clear()
    assert sidebar.selected_sort_ids() == ["a", "c"]
    sidebar.set_select_mode(False)
    assert sidebar.selected_sort_ids() == []
    sidebar.set_select_mode(True)
    removed = item('d')
    check = removed.check
    sidebar.remove_room(removed.room)
    assert not check.isVisible()
    app.sendPostedEvents(None, QEvent.DeferredDelete)
    app.sendPostedEvents(None, QEvent.DeferredDelete)
    from shiboken6 import isValid
    assert not isValid(check), '删除卡片不能遗留独立勾选控件'
    sidebar.close()
    print("关注卡片多选、整组拖动、右键移动与置顶边界通过")


if __name__ == "__main__":
    main()
