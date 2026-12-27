"""关注导入：名称搜索、跨搜索勾选、目标文件夹与宿主保存链路。"""
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

os.environ["DDM_NO_SAVE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QCursor, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton
from ddm import bili, theme
from ddm.account_dialog import AccountPlatformDialog
from ddm.app import MainWindow
from ddm.dialogs import FollowImportDialog
from ddm.folder_icons import FolderIconDialog
from ddm.follow_folders import UNCLASSIFIED
from ddm.login import LoginWindow


ROOMS = [
    {"room_id": "1001", "uname": "测试主播", "live": True, "title": "Apex"},
    {"room_id": "huya:1002", "uname": "Apex Alice", "live": False, "title": "测试主播"},
    {"room_id": "douyu:1003", "uname": "APEX Bob", "live": True, "title": "赛事"},
]


def select_folder(dialog, folder_id):
    next(a for a in dialog.folder_button.menu().actions() if a.data() == folder_id).trigger()
    assert dialog.folder_id == folder_id
    assert sum(a.isChecked() for a in dialog.folder_button.menu().actions()) == 1


def click_button(dialog, text):
    button = next(b for b in dialog.findChildren(QPushButton) if b.text() == text)
    QTest.mouseClick(button, Qt.LeftButton)


def edit_folder(text, accepted=True):
    def execute(editor):
        assert editor.windowTitle() == '新建文件夹'
        editor.name_edit.setText(text)
        editor.select_builtin('star')
        editor.set_color('blue')
        editor.accept() if accepted else editor.reject()
        return editor.result()
    return execute


def main():
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(theme.qss())
    check_import_folder_scope()
    check_import_folder_scope(existing_count=33)
    check_import_undo()
    check_bulk_import(app)
    folders = [{"id": "games", "name": "赛事", "type": "normal"},
               {"id": "smart", "name": "直播中", "type": "smart"},
               {"id": UNCLASSIFIED, "name": "未分类", "type": "unclassified"}]
    dialog = FollowImportDialog(ROOMS, {"1001"}, folders=folders)
    dialog.show()
    app.processEvents()
    assert dialog.list.item(0).data(Qt.AccessibleDescriptionRole) == "已添加"
    assert not dialog.selected() and not dialog.import_button.isEnabled()
    assert [a.text() for a in dialog.folder_button.menu().actions() if a.isCheckable()] == ["未分类", "赛事"]
    assert dialog.folder_id == ""
    select_folder(dialog, "games")
    assert dialog.folder_button.text() == "赛事"

    dialog.search_edit.setText("测试主播")
    assert [dialog.list.item(i).isHidden() for i in range(3)] == [False, True, True]
    # 实际点击整行；只按名称匹配，不按直播标题匹配。
    app.processEvents()
    rect = dialog.list.visualItemRect(dialog.list.item(0))
    position = QPoint(120, rect.center().y())
    with patch.object(QCursor, 'pos', return_value=dialog.list.viewport().mapToGlobal(position)):
        QTest.mouseClick(dialog.list.viewport(), Qt.LeftButton, pos=position)
    assert not dialog.selected(), "已添加的主播不参与勾选"
    dialog.search_edit.setText("  apex  ")
    assert [dialog.list.item(i).isHidden() for i in range(3)] == [True, False, False]
    click_button(dialog, "全选结果")
    assert dialog.selected() == ROOMS[1:]
    click_button(dialog, "清除勾选")
    assert not dialog.selected()
    click_button(dialog, "勾选直播中")
    assert dialog.selected() == [ROOMS[2]]
    assert "当前显示 2 个" in dialog.header.toolTip() and "已选 1" in dialog.header.text()
    dialog.search_edit.setText("不存在")
    click_button(dialog, "全选结果")
    assert all(dialog.list.item(i).isHidden() for i in range(3))
    assert dialog.selected() == [ROOMS[2]] and "当前显示 0 个" in dialog.header.toolTip()
    avatar = QPixmap(32, 32)
    avatar.fill(Qt.red)
    dialog.set_avatar("douyu:1003", avatar)
    assert not dialog.list.item(2).icon().isNull()
    dialog.search_edit.setFocus()
    QTest.keyClick(dialog.search_edit, Qt.Key_Return)
    assert dialog.isVisible() and dialog.result() == QDialog.Rejected, "搜索回车不能直接导入"
    dialog.search_edit.clear()
    assert all(not dialog.list.item(i).isHidden() for i in range(3))
    click_button(dialog, "清除勾选")
    assert not dialog.selected()
    select_folder(dialog, "")
    assert dialog.folder_button.text() == "未分类"
    dialog.close()
    empty = FollowImportDialog([], set())
    empty.search_edit.setText("主播")
    empty._check_all(True)
    assert not empty.selected() and len([a for a in empty.folder_button.menu().actions() if a.isCheckable()]) == 1
    empty.close()
    print("PASS: name-only search, case folding, visible-only bulk actions, retained checks/avatars, Enter and empty list")

    with patch("ddm.app.QTimer.singleShot"):
        window = MainWindow([], [], state={"plugins_enabled": []})
    first = window.sidebar.create_folder("已有分类")
    target = window.sidebar.create_folder("导入分类")
    window.sidebar.create_folder("直播中", rule={"status": "live", "platforms": []})
    window.sidebar.add_room(ROOMS[0])
    window.sidebar.move_to_folder(["1001"], first)
    window.sidebar.toggle_folder(target)
    def confirm(account):
        account._show_rooms(ROOMS)
        page = account.page
        assert not page.selected()
        assert [a.text() for a in page.folder_button.menu().actions() if a.isCheckable()] == ["默认关注", "已有分类", "导入分类"]
        select_folder(page, target)
        page.search_edit.setText("测试主播")
        page._check_all(True)
        page.search_edit.setText("apex")
        page._check_all(True)
        page.accept()
        assert account.rooms == ROOMS[1:] and account.folder_id == target
        return account.result()
    with patch.object(bili, "SESSION_DATA", ""), \
            patch.object(LoginWindow, "start_login"), \
            patch.object(window, "_start_avatar_loader"), \
            patch.object(window, "load_avatars_for"), patch.object(window, "_refresh_meta"):
        window._import_selected_follows([ROOMS[0]])
        assert window.sidebar.folder_for('1001') == first, 'no folder change must preserve existing ownership'
        with patch.object(AccountPlatformDialog, "exec", confirm):
            window.open_import_follows()
        assert len(window.sidebar.rooms()) == 3
        assert window.sidebar.folder_for("1001") == first, "目标文件夹只用于本次新增"
        assert window.sidebar.folder_for("huya:1002") == target
        assert window.sidebar.folder_for("douyu:1003") == target
        assert window.sidebar.get_folder(target)["collapsed"]
        assert window._save_timer.isActive()
        saved = next(f for f in window.current_state()["follow_folders"] if f["id"] == target)
        assert set(saved["rooms"]) == {"huya:1002", "douyu:1003"}
        new = dict(ROOMS[0], room_id="1004")
        window._import_selected_follows([new])
        assert window.sidebar.folder_for("1004") == UNCLASSIFIED
        gone = window.sidebar.create_folder("已删除")
        window.sidebar.delete_folder(gone)
        window._import_selected_follows([dict(new, room_id="1005")], folder_id=gone)
        assert window.sidebar.folder_for("1005") == UNCLASSIFIED
        tile = window.wall.add_room(ROOMS[0])
        def existing_only(account):
            account._show_rooms(ROOMS)
            page = account.page
            page._check_all(True)
            select_folder(page, '')
            assert not page.selected() and not page.import_button.isEnabled()
            page.accept()
            assert account.rooms == []
            return account.result()
        with patch.object(AccountPlatformDialog, 'exec', existing_only), \
                patch.object(window, '_import_selected_follows') as imported:
            window.open_import_follows()
            imported.assert_not_called()
        assert str(tile.room['room_id']) == '1001'
        assert window.sidebar.folder_for('1001') == first
        assert window.sidebar.folder_for('huya:1002') == target
        assert {'1004', '1005'} <= {str(room['room_id']) for room in window.sidebar.rooms()}, \
            'rooms outside the loaded list must remain untouched'
        def confirm_empty(account):
            account._show_rooms([])
            account.page.accept()
            return account.result()
        before = window.sidebar.folder_state()
        with patch.object(AccountPlatformDialog, 'exec', confirm_empty):
            window.open_import_follows()
        assert window.sidebar.folder_state() == before, 'empty loaded lists must not remove local follows'
        def cancel_edits(account):
            account._show_rooms([ROOMS[2]])
            account.page._check_all(False)
            select_folder(account.page, first)
            account.page.reject()
            return account.result()
        with patch.object(AccountPlatformDialog, "exec", cancel_edits), \
                patch.object(window, "_import_selected_follows") as imported:
            window.open_import_follows()
            imported.assert_not_called()
        assert window.sidebar.folder_state() == before
        created = []
        fresh = dict(ROOMS[0], room_id="1006")
        def create_folder_and_import(account):
            account._show_rooms([*ROOMS, fresh])
            page = account.page
            page._check_all(True)
            page.search_edit.setText('测试主播')
            checked = [page.list.item(i).checkState() for i in range(page.list.count())]
            hidden = [page.list.item(i).isHidden() for i in range(page.list.count())]
            assert page.new_folder_action.isEnabled()
            for name, accepted in (('取消', False), ('  ', True), ('已有分类', True)):
                before_folders = window.sidebar.folder_state()
                with patch.object(FolderIconDialog, 'exec', edit_folder(name, accepted)), \
                        patch('ddm.dialogs.QMessageBox.warning'):
                    page.new_folder_action.trigger()
                assert window.sidebar.folder_state() == before_folders
                assert not page.folder_changed
            with patch.object(FolderIconDialog, 'exec', edit_folder('新导入分组')):
                page.new_folder_action.trigger()
            assert window.sidebar.get_folder(page.folder_id)['icon'] == {'type': 'builtin', 'name': 'star', 'color': 'blue'}
            created.append(page.folder_id)
            assert page.folder_changed and page.folder_button.text() == '新导入分组'
            assert sum(a.isChecked() for a in page.folder_button.menu().actions()) == 1
            assert page.search_edit.text() == '测试主播'
            assert [page.list.item(i).checkState() for i in range(page.list.count())] == checked
            assert [page.list.item(i).isHidden() for i in range(page.list.count())] == hidden
            page.accept()
            assert account.folder_id == created[0] and account.rooms == [fresh]
            return account.result()
        with patch.object(AccountPlatformDialog, 'exec', create_folder_and_import):
            window.open_import_follows()
        assert window.sidebar.folder_for('1001') == first
        assert all(window.sidebar.folder_for(room['room_id']) == target for room in ROOMS[1:])
        saved = next(f for f in window.current_state()['follow_folders'] if f['id'] == created[0])
        assert saved['rooms'] == [fresh['room_id']]
    window.close()
    print("PASS: shared account page passes target, cross-platform import, dedup, collapse, persistence, fallback and cancel")


def check_import_folder_scope(existing_count=32):
    rooms = [dict(room_id=str(30000 + index), uname=f'Existing {index}', live=False)
             for index in range(existing_count)]
    new = dict(room_id='40000', uname='New anchor', live=True)
    with patch('ddm.app.QTimer.singleShot'):
        window = MainWindow([], [], state={'plugins_enabled': []})
    window.sidebar.add_rooms(rooms)
    target = window.sidebar.create_folder('New imports')

    def confirm(account):
        account._show_rooms(rooms + [new])
        page = account.page
        assert not page.selected()
        avatar = QPixmap(16, 16)
        avatar.fill(Qt.red)
        page.set_avatar(rooms[0]['room_id'], avatar)
        page.list.item(0).setText('Refreshed name')
        assert not page.selected(), 'Avatar and label updates must not count as selection'
        page.search_edit.setText('New anchor')
        page._check_all(True)
        select_folder(page, target)
        page.accept()
        return account.result()

    try:
        with patch.object(bili, 'SESSION_DATA', ''), patch.object(LoginWindow, 'start_login'), \
                patch.object(window, '_start_avatar_loader'), patch.object(window, 'load_avatars_for'), \
                patch.object(window, '_refresh_meta'), patch('ddm.online_ui.show_result') as result:
            with patch.object(AccountPlatformDialog, 'exec', confirm):
                window.open_import_follows()
            assert window._follow_import_timer is None
            assert len(window.sidebar.rooms()) == existing_count + 1
            assert all(window.sidebar.folder_for(room['room_id']) == UNCLASSIFIED
                       for room in rooms), 'Importing one anchor must preserve existing folders'
            assert window.sidebar.folder_for(new['room_id']) == target
            undo = result.call_args.kwargs['on_click']
            assert callable(undo)
            result.assert_called_once_with(window, '导入完成：新增 1 个', rooms=[new],
                                           action_text='撤销本次导入', on_click=undo)
            result.reset_mock()
            # A room may be added by another entry while the import window is open.
            window._import_selected_follows([rooms[0]], folder_id=target)
            assert window.sidebar.folder_for(rooms[0]['room_id']) == UNCLASSIFIED
            result.assert_called_once_with(window, '导入完成：新增 0 个', rooms=[])
            result.reset_mock()
            saved = next(f for f in window.current_state()['follow_folders'] if f['id'] == target)
            assert saved['rooms'] == [new['room_id']]
            window._import_selected_follows([], pending_count=2)
            result.assert_called_once_with(window,
                '导入完成：新增 0 个，另保存 2 个待识别账号', rooms=[])
    finally:
        window.close()
    print(f'PASS: {existing_count} existing + 1 new follow, result counts, folder preservation and duplicate race')


def check_import_undo():
    with patch('ddm.app.QTimer.singleShot'):
        window = MainWindow([], [], state={'plugins_enabled': []})
    sidebar = window.sidebar
    existing, first, second = [dict(room_id=str(i), uname=f'Anchor {i}', live=False)
                               for i in range(501, 504)]
    try:
        sidebar.add_rooms([existing])
        folder = sidebar.create_folder('Imported')
        with patch.object(window, 'load_avatars_for'), patch.object(window, '_refresh_meta'), \
                patch('ddm.online_ui.show_result') as result, \
                patch('ddm.follow_cleanup.ConfirmRemoval.exec', return_value=QDialog.Accepted):
            window._import_selected_follows([existing, first], folder_id=folder)
            undo_first = result.call_args.kwargs['on_click']
            window._import_selected_follows([first, second], folder_id=folder)
            undo_second = result.call_args.kwargs['on_click']
            sidebar.set_custom_order(['503', '502', '501'])
            before = window.current_state()
            undo_first()
            assert set(window.current_state()['rooms']) == {'501', '503'}
            assert result.call_args.kwargs['action_text'] == '撤销移除'
            restore_first = result.call_args.kwargs['on_click']
            restore_first()
            restored = window.current_state()
            for key in ('import_order', 'custom_order', 'follow_folders'):
                assert restored[key] == before[key], key
            assert sidebar.folder_for('502') == folder
            undo_second()
            restore_first()  # an old notice must not undo the latest removal
            assert set(window.current_state()['rooms']) == {'501', '502'}

            window._import_selected_follows([second])
            stale = result.call_args.kwargs['on_click']
            sidebar.remove_room(second)
            sidebar.add_rooms([dict(second)])
            result.reset_mock()
            stale()
            assert set(window.current_state()['rooms']) == {'501', '502', '503'}
            assert not result.call_args.kwargs.get('action_text')
    finally:
        window.close()


def check_bulk_import(app):
    rooms = [dict(room_id=str(20000 + index), uname=f'Bulk {index}', live=index % 3 != 0,
                  face='https://example.invalid/' + str(index))
             for index in range(784)]
    started = time.perf_counter()
    dialog = FollowImportDialog(rooms, set())
    construction_ms = (time.perf_counter() - started) * 1000
    ticks = []
    heartbeat = QTimer()
    heartbeat.timeout.connect(lambda: ticks.append(time.perf_counter()))
    heartbeat.start(5)
    assert dialog.list.count() < len(rooms) and not dialog.import_button.isEnabled()
    requests = []
    dialog.avatarRequested.connect(requests.append)
    dialog.show()
    from PySide6.QtTest import QTest
    for _ in range(50):
        if requests:
            break
        QTest.qWait(10)
    assert 0 < sum(len(batch) for batch in requests) < 60, 'Only visible avatars should be requested'
    dialog.hide()
    count = dialog.list.count()
    QTest.qWait(40)
    assert dialog.list.count() == count, 'Hidden follow pages must pause population'
    dialog.show()
    for _ in range(500):
        if not dialog._populating:
            break
        QTest.qWait(10)
    assert dialog.list.count() == len(rooms) and not dialog.import_button.isEnabled()
    heartbeat.stop()
    assert len(ticks) > 2, 'Population must yield to the event loop'
    gap = max(b - a for a, b in zip(ticks, ticks[1:])) * 1000
    print(f'Follow page: {len(rooms)} rows, initial {construction_ms:.1f} ms, GUI heartbeat max gap {gap:.1f} ms, initial avatar requests {sum(map(len, requests))}')
    dialog.list.scrollToBottom()
    QTest.qWait(80)
    assert any(rooms[-1]['room_id'] in batch for batch in requests), 'Scrolling loads newly visible avatars'
    dialog._check_live()
    selected = dialog.selected()
    assert len(selected) == sum(room['live'] for room in rooms)
    assert dialog.import_button.isEnabled()
    with patch('ddm.app.QTimer.singleShot'):
        window = MainWindow([], [], state={'plugins_enabled': []})
    try:
        with patch.object(window, 'load_avatars_for'), patch.object(window, '_refresh_meta'), \
                patch('ddm.online_ui.show_result') as result:
            for batch in (selected, rooms):
                ticks = []
                heartbeat = QTimer()
                heartbeat.timeout.connect(lambda: ticks.append(len(window.sidebar.rooms())))
                heartbeat.start(0)
                window._import_selected_follows(batch)
                assert window._follow_import_timer is not None
                with patch.object(window, '_open_account_dialog') as opened:
                    window.open_import_follows()
                    opened.assert_not_called()
                for _ in range(200):
                    app.processEvents()
                    if window._follow_import_timer is None:
                        break
                heartbeat.stop()
                assert window._follow_import_timer is None, 'Bulk import did not finish'
                assert len(ticks) > 1, 'Import must yield to GUI events between batches'
                expected = {room['room_id'] for room in batch}
                assert {room['room_id'] for room in window.sidebar.rooms()} == expected
                assert set(window.current_state()['rooms']) == expected
            assert result.call_count == 2
            sidebar = window.sidebar
            sidebar.set_select_mode(True)
            sidebar.selection_control.select_ids({r['room_id'] for r in rooms[:18]})
            sidebar.apply_pins([rooms[0]['room_id']])
            original_order = list(sidebar.custom_order)
            with patch('ddm.follow_cleanup.ConfirmRemoval.exec', return_value=QDialog.Accepted), \
                    patch.object(sidebar, 'refresh_filter', wraps=sidebar.refresh_filter) as refresh:
                sidebar.delete_button.click()
                assert refresh.call_count == 1
            assert len(sidebar.rooms()) == len(rooms) - 17
            sidebar.undo_follow_removal()
            assert window._follow_import_timer is not None
            for _ in range(10):
                app.processEvents()
                if window._follow_import_timer is None:
                    break
            assert window._follow_import_timer is None
            assert sidebar.custom_order == original_order and sidebar.pinned == [rooms[0]['room_id']]
    finally:
        dialog.close()
        window.close()


if __name__ == "__main__":
    main()
