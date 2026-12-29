"""用户须知：确认或关闭后持久化、后续启动跳过、主窗口保存保留状态。"""
from contextlib import ExitStack
from copy import deepcopy
import os
from pathlib import Path
import sys
import tempfile
from threading import Thread
from unittest.mock import patch

os.environ["DDM_NO_SAVE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from ddm import app as app_module, config, theme, user_notice


def main():
    app = QApplication([])
    app.setStyleSheet(theme.qss())
    real_dialog = user_notice.UserNoticeDialog
    real_save = config.save
    with tempfile.TemporaryDirectory(prefix="ddm-user-notice-") as temporary, \
            patch.object(config, "CONFIG_PATH", str(Path(temporary) / "config.json")):
        state = {"version": 1, "rooms": ["123"], "settings": {"default_volume": 30}}
        original = deepcopy(state)
        rejected = real_dialog()
        QTimer.singleShot(0, rejected.window_header.close_button.click)
        dismissed = deepcopy(state)
        with patch.object(user_notice, "UserNoticeDialog", return_value=rejected), \
                patch.dict(os.environ):
            os.environ.pop("DDM_NO_SAVE", None)
            assert user_notice.confirm_user_notice(dismissed)
        assert config.load() == dict(original, user_notice_accepted=True)
        with patch.object(user_notice, "UserNoticeDialog") as dialog:
            assert user_notice.confirm_user_notice(config.load())
            dialog.assert_not_called()

        accepted = real_dialog()
        assert accepted.content.isReadOnly() and accepted.content.openExternalLinks()
        area = accepted.screen().availableGeometry()
        assert accepted.width() == min(640, area.width() - 24)
        assert accepted.height() == min(620, area.height() - 24)
        accepted.show()
        app.processEvents()
        assert accepted.confirm_button.isVisible()
        assert accepted.confirm_button.mapTo(accepted, accepted.confirm_button.rect().bottomRight()).y() < accepted.height()
        accepted.hide()
        text = accepted.content.toPlainText()
        for content in ("开源与免费", "GNU LGPL 2.1", "不收取", "第三方平台与插件", "使用与反馈"):
            assert content in text
        html = accepted.content.toHtml()
        assert "B站主页" not in text
        for label in ("我个人", "B站私信"):
            assert f'<a href="https://space.bilibili.com/193559518">{label}</a>' in user_notice.NOTICE_HTML
        for url in ("https://github.com/Lanpropro/DD_Monitor_CE/releases",
                    "https://github.com/Lanpropro/DD_Monitor_CE/issues",
                    "https://space.bilibili.com/193559518"):
            assert url in html
        QTimer.singleShot(0, lambda: QTest.mouseClick(accepted.confirm_button, Qt.LeftButton))
        with patch.object(user_notice, "UserNoticeDialog", return_value=accepted), \
                patch.dict(os.environ):
            os.environ.pop("DDM_NO_SAVE", None)
            assert user_notice.confirm_user_notice(state)
        loaded = config.load()
        assert loaded == dict(original, user_notice_accepted=True)
        with patch.object(user_notice, "UserNoticeDialog") as dialog:
            assert user_notice.confirm_user_notice(loaded)
            dialog.assert_not_called()

        # 全新空配置也必须带配置版本号，才能在下一次 load 时识别。
        first = real_dialog()
        QTimer.singleShot(0, first.confirm_button.click)
        fresh = {}
        with patch.object(user_notice, "UserNoticeDialog", return_value=first), \
                patch.dict(os.environ):
            os.environ.pop("DDM_NO_SAVE", None)
            assert user_notice.confirm_user_notice(fresh)
        assert config.load()["user_notice_accepted"] is True

    with ExitStack() as stack:
        data_root = stack.enter_context(tempfile.TemporaryDirectory(prefix="ddm-user-notice-main-"))
        stack.enter_context(patch.object(config, "DATA_ROOT", data_root))
        stack.enter_context(patch("ddm.plugins.DEFAULT_PLUGINS_DIR", data_root))
        stack.enter_context(patch.object(app_module, "SystemTray"))
        for method in ("refresh_status", "refresh_stats", "refresh_account", "load_room_avatars",
                       "load_cached_covers", "load_cached_avatars", "start_all"):
            stack.enter_context(patch.object(app_module.MainWindow, method))
        window = app_module.MainWindow([], [], state={"plugins_enabled": [], "user_notice_accepted": True,
                                                     "official_announcement_id": "notice-1",
                                                     "official_announcement_progress": 0.4,
                                                     "official_announcements": {"deleted": ["old-id"]}})
        assert window.current_state()["user_notice_accepted"] is True
        assert window.current_state()["official_announcement_id"] == "notice-1"
        assert window.current_state()["official_announcement_progress"] == 0.4
        assert window.current_state()["official_announcements"]["deleted"] == ["old-id"]
        window.close()

    # 真正的启动入口：关闭须知正常构建、显示主窗口，并记住已显示。
    closing = real_dialog()
    QTimer.singleShot(0, closing.reject)
    unconfirmed = {}
    with patch.object(app_module, "QApplication", return_value=app), \
            patch.object(app_module, "setup_file_log", return_value=""), \
            patch.object(config, "load", return_value=unconfirmed), \
            patch.object(config, "save") as save, \
            patch.object(user_notice, "UserNoticeDialog", return_value=closing), \
            patch("ddm.update_install.clean_previous"), \
            patch("ddm.legacy_cleanup.start_legacy_cleanup") as start_cleanup, \
            patch("ddm.on_demand_diagnostics.DiagnosticEndpoint"), \
            patch.dict(os.environ), \
            patch.object(app_module.overlay, "module_paths", return_value=[]), \
            patch.object(app_module, "QTimer"), \
            patch.object(app_module.watchdog, "start"), \
            patch.object(app_module.watchdog, "stop"), \
            patch.object(app, "exec", return_value=0), \
            patch("ddm.restart_handoff.exit_after_cleanup", side_effect=SystemExit(0)), \
            patch.object(app_module, "MainWindow") as window, \
            patch.object(app_module.TilePlayer, "backend_version", return_value="test"):
        os.environ.pop("DDM_NO_SAVE", None)
        with ExitStack() as startup:
            warmups = []
            start = Thread.start

            def record_start(worker):
                if worker.name == "pinyin-warmup":
                    warmups.append(worker.name)
                    return
                return start(worker)

            startup.enter_context(patch.object(Thread, "start", record_start))
            startup.enter_context(patch("ddm.feature_mark_ui.install"))
            startup.enter_context(patch("ddm.windows_exe_icons.launch_sync"))
            startup.enter_context(patch("ddm.state_backup.restore_pending", side_effect=lambda path, state: state))
            window.return_value.show_initial_maximized.side_effect = start_cleanup.assert_not_called
            window.return_value._update_plan = ""
            window.return_value._restart_requested = False
            try:
                app_module.main([])
            except SystemExit as result:
                assert result.code == 0
            else:
                raise AssertionError("main must complete its normal event loop and shutdown")
        window.assert_called_once()
        window.return_value.show_initial_maximized.assert_called_once()
        start_cleanup.assert_called_once_with(config.REPO)
        host = window.return_value
        # Only the callbacks bound to this startup window belong to this assertion.
        assert not warmups, 'Do not load search dictionaries during main window startup'
        welcome, announce = [
            call for call in app_module.QTimer.singleShot.call_args_list
            if len(call.args) == 3 and call.args[1] is host
        ]
        assert welcome.args == (0, host, host.open_guide)
        assert announce.args[:2] == (0, host)
        check = host.notice_control.check_official_announcement
        announce.args[2]()
        check.assert_not_called()
        host.guide.destroyed.connect.assert_called_once_with(check)
        host.guide = None
        announce.args[2]()
        check.assert_called_once_with()
        save.assert_called_once_with(unconfirmed, raise_errors=True)
        assert unconfirmed["user_notice_accepted"] is True

        # The path can become unavailable after bootstrap and before confirmation.
        with tempfile.TemporaryDirectory(prefix="ddm-user-notice-conflict-") as temporary:
            obstruction = Path(temporary) / "data"
            obstruction.write_bytes(b"keep")
            unconfirmed.clear()
            blocked_notice = real_dialog()
            QTimer.singleShot(0, blocked_notice.confirm_button.click)
            with ExitStack() as failure:
                failure.enter_context(patch.object(user_notice, "UserNoticeDialog", return_value=blocked_notice))
                failure.enter_context(patch.object(config, "CONFIG_PATH", str(obstruction / "utils" / "config.json")))
                failure.enter_context(patch.object(config, "save", real_save))
                error_dialog = failure.enter_context(patch.object(app_module.QMessageBox, "critical"))
                window.reset_mock()
                assert app_module.main([]) == 1
                window.assert_not_called()
                start_cleanup.assert_called_once_with(config.REPO)
                error_dialog.assert_called_once()
                assert error_dialog.call_args.args[1] == "无法保存配置"
                assert str(obstruction) in error_dialog.call_args.args[2]
            assert obstruction.read_bytes() == b"keep"
    print("PASS: notice content, confirmation persistence, repeated launch and normal startup after dismissal")


if __name__ == "__main__":
    main()
