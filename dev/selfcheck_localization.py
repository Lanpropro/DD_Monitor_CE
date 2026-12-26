"""实际输入控件的中文默认菜单、右键弹出、编辑功能与翻译生命周期。"""
import gc
import os
from pathlib import Path
import sys

os.environ["DDM_NO_SAVE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QComboBox, QLineEdit, QMenu, QPlainTextEdit,
                               QTextBrowser, QTextEdit)
from ddm.input_menu import _Pin, input_menu_choices
from ddm.dialogs import AddRoomDialog, DanmakuSettingsPage, FollowImportDialog, RecordingSettingsPage
from ddm import theme
from ddm.localization import install_chinese_translations
from ddm.user_notice import UserNoticeDialog


def labels(menu):
    menu.ensurePolished()
    return [b.text() for b in menu.findChildren(_Pin)] + [
        action.text().split("\t")[0] for action in menu.actions() if action.text() and not action.isSeparator()]


def assert_chinese(menu, expected):
    text = labels(menu)
    for word in expected:
        assert any(word in label for label in text), (word, text)
    assert not any(word in label for label in text
                   for word in ("Undo", "Redo", "Cut", "Copy", "Paste", "Delete", "Select All")), text


def main():
    app = QApplication([])
    install_chinese_translations(app)
    translators = list(app._chinese_translators)
    assert len(translators) == 2, "source and frozen environments must contain both Qt Chinese catalogs"
    install_chinese_translations(app)
    assert app._chinese_translators == translators, "installation must not duplicate translators"
    gc.collect()
    theme.apply("dark")

    adding = AddRoomDialog()
    importing = FollowImportDialog([], set())
    recording = RecordingSettingsPage({})
    danmaku = DanmakuSettingsPage({})
    notice = UserNoticeDialog()
    notes = QTextBrowser()
    notes.setHtml('<a href="https://example.com">更新说明</a>')
    combo = QComboBox()
    combo.setEditable(True)
    edits = [QPlainTextEdit(), QTextEdit(), adding.edit, importing.search_edit, recording.directory,
             danmaku.block_edit, combo.lineEdit(), danmaku.size_spin.findChild(QLineEdit)]
    for edit in edits:
        menu = edit.createStandardContextMenu()
        menu.ensurePolished()
        assert menu.property("inputMenu"), type(edit)
        assert labels(menu)[:3] == ["剪切", "复制", "粘贴"]
        assert all("(" not in label for label in labels(menu))
        assert_chinese(menu, ("撤销", "重做", "剪切", "复制", "粘贴", "删除", "全选"))
        menu.deleteLater()
    for browser in (notes, notice.content):
        menu = browser.createStandardContextMenu()
        assert_chinese(menu, ("复制", "全选"))
        menu.deleteLater()

    adding.show()
    app.processEvents()
    failures = []
    inspected = []
    def inspect_popup():
        menu = QApplication.activePopupWidget()
        try:
            assert isinstance(menu, QMenu), "right-click must open the actual standard menu"
            inspected.append(True)
            assert_chinese(menu, ("撤销", "重做", "剪切", "复制", "粘贴", "删除", "全选"))
        except Exception as error:
            failures.append(error)
        finally:
            if menu is not None:
                menu.close()
    QTimer.singleShot(20, inspect_popup)
    point = adding.edit.rect().center()
    event = QContextMenuEvent(QContextMenuEvent.Mouse, point, adding.edit.mapToGlobal(point))
    QApplication.sendEvent(adding.edit, event)
    QTest.qWait(60)
    assert inspected and not failures, failures

    edit = adding.edit
    edit.setText("https://live.bilibili.com/123")
    edit.selectAll()
    def trigger(word):
        menu = edit.createStandardContextMenu()
        menu.ensurePolished()
        button = next((b for b in menu.findChildren(_Pin) if b.text() == word), None)
        if button:
            assert button.isEnabled()
            button.click()
        else:
            action = next(a for a in menu.actions() if word in a.text())
            assert action.isEnabled()
            action.trigger()
        menu.deleteLater()
    trigger("复制")
    assert app.clipboard().text() == edit.text()
    edit.setCursorPosition(len(edit.text()))
    app.clipboard().setText("456")
    trigger("粘贴")
    assert edit.text().endswith("123456")
    trigger("撤销")
    assert edit.text().endswith("123")
    trigger("重做")
    assert edit.text().endswith("123456")
    QTest.keyClick(edit, Qt.Key_Z, Qt.ControlModifier)
    assert edit.text().endswith("123"), "standard shortcuts must keep working"
    edit.setReadOnly(True)
    menu = edit.createStandardContextMenu()
    assert_chinese(menu, ("复制", "全选"))
    assert not any(a.isEnabled() and "粘贴" in a.text() for a in menu.actions())
    assert not any(b.isEnabled() and b.text() in ("剪切", "粘贴") for b in menu.findChildren(_Pin))
    menu.deleteLater()

    secret = QLineEdit("secret")
    secret.setEchoMode(QLineEdit.Password)
    secret.selectAll()
    masked = secret.createStandardContextMenu()
    masked.ensurePolished()
    assert not any(b.isEnabled() and b.text() in ("剪切", "复制") for b in masked.findChildren(_Pin))
    masked.deleteLater()
    other = QMenu(edit)
    custom = other.addAction("复制直播间链接")
    other.ensurePolished()
    assert other.actions() == [custom] and not other.property("inputMenu")

    choices = input_menu_choices(None)
    assert input_menu_choices([None, {"id": []}, {"id": "other"}]) == choices
    assert input_menu_choices(choices * 2) == choices
    assert sum(row["pinned"] for row in input_menu_choices([dict(i, pinned=True) for i in choices])) == 3
    assert any(row["enabled"] for row in input_menu_choices([dict(i, enabled=False) for i in choices]))
    for row in choices:
        row["pinned"] = row["id"] == "select-all"
        row["enabled"] = row["id"] != "edit-cut"
    theme.configure_appearance({"input_context_menu": list(reversed(choices))})
    theme.apply("light")
    edit.setReadOnly(False)
    edit.deselect()
    menu = edit.createStandardContextMenu()
    assert labels(menu) == ["全选", "删除", "粘贴", "复制", "重做", "撤销"], labels(menu)
    assert len(menu.findChildren(_Pin)) == 1
    menu.popup(edit.mapToGlobal(edit.rect().center()))
    QTest.qWait(50)
    button = menu.findChild(_Pin)
    assert button.isVisible() and button.width() > 40
    QTest.keyClick(menu, Qt.Key_Down)
    assert button.parentWidget().current is button
    QTest.mouseClick(button, Qt.LeftButton)
    assert not menu.isVisible() and edit.selectedText() == edit.text()
    menu.deleteLater()
    edit.deselect()
    choices = [dict(i, pinned=False) for i in choices]
    theme.configure_appearance({"input_context_menu": choices})
    menu = edit.createStandardContextMenu()
    assert labels(menu) == ["撤销", "重做", "复制", "粘贴", "删除", "全选"]
    assert not menu.findChildren(_Pin)
    menu.deleteLater()
    theme.configure_appearance({"input_context_menu": None})
    for widget in (adding, importing, recording, danmaku, notice, notes, combo):
        widget.close()
    print("PASS: Chinese standard menus across add/import/settings/text/combo/spin controls, actual right-click, copy/paste/undo/redo, shortcuts and read-only behavior")


if __name__ == "__main__":
    main()
