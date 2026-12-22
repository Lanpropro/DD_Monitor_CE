"""操作提示与刷新旋转：中间帧、打断、结束和关闭动画。"""
import os
from pathlib import Path
import sys
from unittest.mock import patch

os.environ["DDM_NO_SAVE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QAbstractAnimation, QPoint
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget
from ddm import motion, theme
from ddm.dialogs import PluginSettingsPage
from ddm.online_ui import PluginStorePage, show_result
from ddm.widgets import RefreshButton


def main():
    errors = []
    original_hook = sys.excepthook
    def capture_error(kind, error, tb):
        errors.append(error)
        original_hook(kind, error, tb)
    sys.excepthook = capture_error
    app = QApplication([])
    app.setStyleSheet(theme.qss())
    owner = QWidget()
    owner.resize(800, 600)
    layout = QVBoxLayout(owner)
    button = RefreshButton(size=22, object_name="ChipButton")
    layout.addWidget(button)
    with patch.object(PluginStorePage, "open_catalog"), patch.object(motion, "enabled", return_value=True):
        plugins = PluginSettingsPage()
        layout.addWidget(plugins)
        owner.show()
        app.processEvents()
        button.set_refreshing(True)
        assert button._spin.state() == QAbstractAnimation.Running
        button._spin.setCurrentTime(250)
        assert button._angle == 90
        button.set_refreshing(True)
        assert button._angle == 90, "queued refresh must not restart the rotation"
        button.hide()
        assert button._spin.state() != QAbstractAnimation.Running
        button.show()
        assert button._spin.state() == QAbstractAnimation.Running
        button.set_refreshing(False)
        assert button._spin.state() != QAbstractAnimation.Running and button._angle == 0

        rooms = [{"room_id": str(index), "uname": "主播" + str(index), "face": "mock-face"}
                 for index in range(4)]
        face = QPixmap(40, 40)
        face.fill(QColor("red"))
        with patch("ddm.images.load_cached_avatar", return_value=face):
            show_result(owner, "已添加测试主播", rooms=rooms[:1], notice_key="import")
        notice = owner._result_notice
        assert notice.isVisible() and notice.windowOpacity() == 1
        assert notice.timer.interval() == 3000 and notice.timer.isActive()
        assert list(notice._avatars) == ["0"] and notice.avatar_strip.isVisible()
        avatar = notice._avatars["0"]
        assert avatar.pixmap().toImage().pixelColor(14, 14) == QColor("red")
        assert avatar.pixmap().toImage().pixelColor(0, 0).alpha() == 0
        face.fill(QColor("blue"))
        notice.set_room_avatar("0", face)
        assert avatar.pixmap().toImage().pixelColor(14, 14) == QColor("blue")
        notice.set_room_avatar("unknown", face)
        image = notice.grab().toImage()
        assert image.pixelColor(0, 0).alpha() == 0, "rounded notice corners must stay transparent"
        assert image.pixelColor(image.width() // 2, 2).alpha() > 0
        assert image.pixelColor(image.width() // 2, 4) == theme.qcolor(theme.ELEVATED), "notice should use the themed floating background"
        notice._motion.setCurrentTime(notice._motion.duration() // 2)
        assert 0 < notice._progress < 1
        progress = notice._progress
        with patch("ddm.images.load_cached_avatar", return_value=None), patch("ddm.images.load_room_avatar", return_value=None):
            show_result(owner, "导入完成：新增 4 个", rooms=rooms, notice_key="import")
        assert list(notice._avatars) == ["0", "1", "2"]
        assert notice.avatar_layout.count() == 3
        assert all(avatar.text() == "主" for avatar in notice._avatars.values())
        assert owner._result_notice is notice and notice._progress == progress
        notice._motion.setCurrentTime(notice._motion.duration())
        assert notice.pos() == owner.mapToGlobal(QPoint(16, 20))
        owner.resize(900, 650)
        app.processEvents()
        assert notice.pos() == owner.mapToGlobal(QPoint(16, 20))
        notice.timer.timeout.emit()
        notice._motion.setCurrentTime(notice._motion.duration())
        assert not notice.isVisible() and notice.windowOpacity() == 1
        plugins.store_page.installed.disconnect(plugins._store_installed)
        plugins.store_page._installed(("test", False))
        notice = owner._result_notice
        assert "插件已安装" in notice.title.text() and notice.timer.isActive()
        assert not notice._avatars and not notice.avatar_strip.isVisible()
        assert notice.avatar_layout.count() == 0
        notice.set_room_avatar("0", face)
        assert not notice.avatar_strip.isVisible(), "late avatar callbacks must not affect plugin messages"
        owner.hide()
        assert not notice.isVisible() and not notice.timer.isActive()
        assert notice._motion.state() != QAbstractAnimation.Running
        owner.show()
        with patch.object(motion, "enabled", return_value=False):
            button.set_refreshing(True)
            assert button._spin.state() != QAbstractAnimation.Running and button._angle == 0
            show_result(owner, "完成")
            notice = owner._result_notice
            assert notice._progress == 1 and notice._motion.state() != QAbstractAnimation.Running
            notice.dismiss()
            assert not notice.isVisible()
        button.set_refreshing(False)
        owner.close()
        plugins.store_page.stop()
    sys.excepthook = original_hook
    assert not errors, errors
    print("PASS: refresh spin/reentry/stop, notice/avatar cache/callback/reset, result notice reuse/timeout/hide and reduced motion")


if __name__ == "__main__":
    main()
