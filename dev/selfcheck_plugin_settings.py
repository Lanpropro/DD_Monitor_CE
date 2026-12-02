"""设置里的插件卡片使用实际插件接口，启用选择自动保存。"""
import os
import subprocess
import sys
import tempfile
import zipfile
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QPushButton

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from ddm import plugins as plugin_api  # noqa: E402
from ddm.dialogs import PluginRemovePrompt, SettingsDialog  # noqa: E402
from ddm.plugin_packages import pending_removals  # noqa: E402
from ddm.plugin_store_ui import PluginStoreLogo  # noqa: E402
from ddm.plugin_updates import pending_versions  # noqa: E402


def write_plugin(root, folder, source):
    path = os.path.join(root, folder)
    os.makedirs(path)
    with open(os.path.join(path, "plugin.py"), "w", encoding="utf-8") as handle:
        handle.write(source)


def check_locked_removal():
    with tempfile.TemporaryDirectory(prefix='ddm_plugin_removal_') as temporary:
        root = Path(temporary)
        source = 'from ddm.plugins import Plugin\nplugin = Plugin()\n'
        write_plugin(root, 'locked', source)
        write_plugin(root, 'other', source)
        update = root / '.updates' / 'locked'
        payload = root / 'locked' / 'payload.dll'
        payload.write_bytes(b'fixture')
        manager = plugin_api.PluginManager(plugins_dir=root, enabled=['locked', 'other'])
        manager.plugin_settings['locked'] = {'fixture': True}
        manager.load()
        assert 'locked' in {item.context.name for item in manager.plugins}
        write_plugin(root / '.updates', 'locked', source)
        (update / 'plugin.json').write_text(
            '{"id":"locked","name":"Locked","description":"Test","version":"2.0"}', encoding='utf-8')
        assert pending_versions(manager) == {'locked': '2.0'}

        # On Windows a normal open file handle denies delete sharing. Use a
        # synthetic sharing violation only on platforms without that behavior.
        sharing_error = PermissionError('fixture sharing violation')
        sharing_error.winerror = 32
        simulate_lock = (nullcontext() if sys.platform == 'win32'
                         else patch('ddm.plugin_packages.os.rename', side_effect=sharing_error))
        dialog = SettingsDialog({}, {}, plugin_manager=manager)
        dialog.nav.setCurrentRow(SettingsDialog.PAGE_INDEX['plugins'])
        card = dialog.plugin_page.checks['locked'].parentWidget()
        delete = next(button for button in card.findChildren(QPushButton) if button.text() == '删除')
        with payload.open('rb'), simulate_lock, \
                patch.object(PluginRemovePrompt, 'exec', return_value=PluginRemovePrompt.Accepted):
            delete.click()
            assert pending_removals(root) == {'locked'}
            check = dialog.plugin_page.checks['locked']
            assert not check.isEnabled() and not check.isChecked()
            assert dialog.confirm_button.text() == '重启以应用'
            assert not dialog.confirm_button.isHidden()
            assert pending_versions(manager) == {} and update.is_dir()
            restarted = plugin_api.PluginManager(plugins_dir=root, enabled=manager.enabled)
            restarted.plugin_settings = manager.plugin_settings.copy()
            restarted.load()
            assert {item.context.name for item in restarted.plugins} == {'other'}
            pending = next(item for item in restarted.catalog() if item['id'] == 'locked')
            assert pending['status'] == '待重启卸载' and '卸载尚未完成' in pending['reason']

        finished = plugin_api.PluginManager(plugins_dir=root, enabled=restarted.enabled)
        finished.plugin_settings = restarted.plugin_settings.copy()
        finished.load()
        assert not pending_removals(root) and not (root / 'locked').exists() and not update.exists()
        assert 'locked' not in finished.enabled and 'locked' not in finished.plugin_settings
        assert {item['id'] for item in finished.catalog()} == {'other'}
        after_restart = SettingsDialog({}, {}, plugin_manager=finished)
        assert not after_restart.plugin_page.needs_restart()
        for window in (dialog, after_restart):
            window.deleteLater()


def check_restart_waits_for_lock_owner():
    if sys.platform != 'win32':
        return
    from ddm import app as host

    with tempfile.TemporaryDirectory(prefix='ddm_plugin_restart_') as temporary:
        root = Path(temporary)
        write_plugin(root, 'locked', 'raise AssertionError("pending plugin must not load")\n')
        owner_script = '''import sys
from pathlib import Path
from ddm.plugins import PluginManager
root = Path(sys.argv[1])
with (root / 'locked' / 'plugin.py').open('rb'):
    assert not PluginManager(plugins_dir=root).remove_plugin('locked')
    print('queued', flush=True)
    sys.stdin.read(1)
'''
        restart_script = '''import sys
from pathlib import Path
from ddm.plugin_packages import pending_removals, wait_for_removal_restart
from ddm.plugins import PluginManager
print('waiting', flush=True)
wait_for_removal_restart(sys.argv)
root = Path(sys.argv[1])
PluginManager(plugins_dir=root).load()
assert not pending_removals(root) and not (root / 'locked').exists()
'''
        with subprocess.Popen([sys.executable, '-c', owner_script, temporary],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=REPO) as owner:
            assert owner.stdout.readline().strip() == 'queued'
            with patch.object(host.QProcess, 'startDetached', return_value=(True, 123)) as launch, \
                    patch.object(sys, 'argv', ['main.py', temporary]), \
                    patch.object(host.os, 'getpid', return_value=owner.pid):
                assert host._launch_restart(pending_plugin_removal=True)
            restart_args = launch.call_args.args[1][1:]
            with subprocess.Popen([sys.executable, '-c', restart_script, *restart_args],
                                  stdout=subprocess.PIPE, text=True, cwd=REPO) as restarted:
                assert restarted.stdout.readline().strip() == 'waiting'
                try:
                    restarted.wait(timeout=0.25)
                except subprocess.TimeoutExpired:
                    pass
                else:
                    raise AssertionError('Restart must wait while the old process still holds the file')
                owner.stdin.close()
                assert owner.wait(timeout=5) == 0 and restarted.wait(timeout=5) == 0


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    with tempfile.TemporaryDirectory(prefix="ddm_plugin_settings_") as root, \
            patch('ddm.online_ui.PluginStorePage.refresh_catalog'):
        write_plugin(root, "active", "from ddm.plugins import Plugin\n"
                     "class Example(Plugin):\n"
                     "    name = '示例插件'\n"
                     "    description = '用于测试卡片'\n"
                     "    version = '1.2'\n"
                     "plugin = Example()\n")
        write_plugin(root, "disabled", "from ddm.plugins import Plugin\nplugin = Plugin()\n")
        write_plugin(root, "broken", "this is not python (\n")
        manager = plugin_api.PluginManager(plugins_dir=root,
                                           enabled=["active", "broken"])
        manager.load()
        catalog = {entry["id"]: entry for entry in manager.catalog()}
        assert catalog["active"]["name"] == "示例插件"
        assert catalog["active"]["description"] == "用于测试卡片"
        assert catalog["active"]["version"] == "1.2"
        assert catalog["active"]["status"] == "已加载"
        assert catalog["disabled"]["status"] == "已禁用"
        assert catalog["broken"]["status"] == "加载失败"

        dialog = SettingsDialog({}, {}, plugin_manager=manager)
        assert not dialog.update_page.plugin_preview.isChecked()
        assert not dialog.plugin_page.store_page.include_preview
        dialog.update_page.plugin_preview.setChecked(True)
        with_preview = SettingsDialog(dialog.settings(), {}, plugin_manager=manager)
        assert with_preview.update_page.plugin_preview.isChecked()
        assert with_preview.plugin_page.store_page.include_preview
        assert with_preview.plugin_page.store_page.cache_path != dialog.plugin_page.store_page.cache_path
        with_preview.close()
        dialog.update_page.plugin_preview.setChecked(False)
        assert dialog.nav.item(SettingsDialog.PAGE_INDEX['plugins']).text() == "插件"
        for index in (6, 0, 6, 1, 2, 3, 4, 5):
            dialog.nav.setCurrentRow(index)
            assert dialog.reset_button.isHidden(), "当前设置窗口默认隐藏恢复按钮"
        dialog.nav.setCurrentRow(SettingsDialog.PAGE_INDEX['plugins'])
        assert len(dialog.plugin_page.checks) == 3
        assert not hasattr(dialog.plugin_page, "restart_button")
        assert dialog.confirm_button.isHidden()
        dialog.plugin_page.checks["disabled"].setChecked(True)
        assert dialog.confirm_button.text() == "重启以应用"
        assert not dialog.confirm_button.isHidden()
        dialog.plugin_page.checks["disabled"].setChecked(False)
        assert dialog.confirm_button.isHidden(), "撤回启用修改应隐藏重启按钮"
        assert dialog.enabled_plugins() == ["active", "broken"]
        dialog.plugin_page.checks["disabled"].setChecked(True)
        assert dialog.enabled_plugins() is None
        assert manager.enabled == {"active", "broken"}, "对话框编辑期间不能更改管理器"
        dialog.plugin_page.checks["broken"].setChecked(False)
        assert dialog.enabled_plugins() == ["active", "disabled"]

        archive = os.path.join(root, "new_plugin.zip")
        sentinel = os.path.join(root, "loaded.txt")
        icon_path = Path(root) / "icon.png"
        image = QImage(16, 16, QImage.Format_ARGB32)
        image.fill(QColor("#1e80ff"))
        assert image.save(str(icon_path))
        with zipfile.ZipFile(archive, "w") as package:
            package.writestr("new_plugin/plugin.json", '{"id":"new_plugin",'
                             '"name":"新插件","description":"来自清单",'
                             '"version":"2.0","icon":"icon.png"}')
            package.write(icon_path, "new_plugin/icon.png")
            package.writestr("new_plugin/plugin.py", "from ddm.plugins import Plugin\n"
                             f"open({sentinel!r}, 'w').write('loaded')\n"
                             "plugin = Plugin()\n")
        dialog.move(-10000, -10000)
        dialog.show()
        app.processEvents()
        # Invoke directly so notification exceptions fail this check, not a Qt slot.
        with patch("ddm.settings_plugins.QFileDialog.getOpenFileName", return_value=(archive, "")), \
                patch("ddm.dialogs.QMessageBox.information"):
            dialog.plugin_page._install()
        assert dialog._result_notice.isVisible(), "安装成功后应显示重启提示"
        dialog._result_notice.dismiss(animate=False)
        assert not os.path.exists(sentinel), "导入 ZIP 时不应执行插件代码"
        assert dialog.confirm_button.text() == "重启以应用"
        assert not dialog.confirm_button.isHidden()
        assert dialog.plugin_page.checks["new_plugin"].isChecked()
        installed = next(item for item in manager.catalog() if item["id"] == "new_plugin")
        assert installed.pop("icon_png")
        assert installed == {
            "id": "new_plugin", "name": "新插件", "description": "来自清单",
            "version": "2.0", "enabled": True, "status": "待重启", "reason": ""}
        assert "new_plugin" in manager.enabled
        restarted = plugin_api.PluginManager(plugins_dir=root, enabled=manager.enabled)
        restarted.load()
        assert os.path.exists(sentinel), "重启加载时才执行 plugin.py"
        assert any(plugin.name == "新插件" for plugin in restarted.plugins)

        unsafe = os.path.join(root, "unsafe.zip")
        with zipfile.ZipFile(unsafe, "w") as package:
            package.writestr("evil/plugin.json", '{"id":"evil","name":"X",'
                             '"description":"X","version":"1"}')
            package.writestr("evil/plugin.py", "")
            package.writestr("evil/../../escaped.txt", "bad")
        try:
            manager.install_zip(unsafe)
            assert False, "含有路径穿越的 ZIP 必须拒绝"
        except ValueError:
            pass
        assert not os.path.exists(os.path.join(root, "evil"))
        malformed = os.path.join(root, "malformed.zip")
        with zipfile.ZipFile(malformed, "w") as package:
            package.writestr("wrong/plugin.json", '{"id":"different",'
                             '"name":"X","description":"X","version":"1"}')
            package.writestr("wrong/plugin.py", "plugin = None\n")
        try:
            manager.install_zip(malformed)
            assert False, "清单 ID 与目录不一致必须拒绝"
        except ValueError:
            pass
        assert not os.path.exists(os.path.join(root, "wrong"))
        try:
            manager.install_zip(archive)
            assert False, "相同 ID 不能覆盖已有插件"
        except ValueError:
            pass

        card = dialog.plugin_page.checks["new_plugin"].parentWidget()
        delete = next(button for button in card.findChildren(QPushButton)
                      if button.text() == "删除")
        def cancel_with_icon(prompt):
            assert prompt.plugin_title.text() == '新插件'
            icon = prompt.identity.findChild(PluginStoreLogo)
            assert icon is not None and not icon.isHidden()
            assert icon.pixmap.toImage().pixelColor(0, 0) == QColor("#1e80ff")
            return PluginRemovePrompt.Rejected

        with patch.object(PluginRemovePrompt, 'exec', cancel_with_icon):
            delete.click()
        assert os.path.isdir(os.path.join(root, "new_plugin")), "取消删除应保留插件"
        with patch.object(PluginRemovePrompt, 'exec', return_value=PluginRemovePrompt.Accepted) as execute, \
                patch.object(manager, 'remove_plugin', side_effect=OSError('文件被占用')):
            delete.click()
            assert execute.call_count == 2
            prompt = next(prompt for prompt in dialog.plugin_page.findChildren(PluginRemovePrompt)
                          if prompt.windowTitle() == '删除插件失败')
            assert prompt.detail.text() == '文件被占用'
            assert prompt.identity.isHidden()
            assert prompt.delete_button.isHidden() and prompt.cancel_button.text() == '关闭'
        assert 'new_plugin' in dialog.plugin_page.checks
        assert os.path.isdir(os.path.join(root, 'new_plugin'))
        with patch.object(PluginRemovePrompt, 'exec', return_value=PluginRemovePrompt.Accepted):
            delete.click()
        assert not os.path.exists(os.path.join(root, "new_plugin"))
        assert "new_plugin" not in manager.enabled
        assert "new_plugin" not in dialog.plugin_page.checks
        assert dialog.confirm_button.text() == "重启以应用"
        assert not dialog.confirm_button.isHidden()
        assert os.path.exists(sentinel), "删除插件不能删除目录外的文件"

        manager.plugin_settings["active"] = {"token": "old"}
        active_card = dialog.plugin_page.checks["active"].parentWidget()
        active_delete = next(button for button in active_card.findChildren(QPushButton)
                             if button.text() == "删除")
        with patch.object(PluginRemovePrompt, 'exec', return_value=PluginRemovePrompt.Accepted):
            active_delete.click()
        assert "active" not in manager.enabled and "active" not in manager.plugin_settings
        assert "active" not in {item["id"] for item in manager.catalog()}
        assert any(plugin.context.name == "active" for plugin in manager.plugins), \
            "已加载的插件应在本次进程结束前保留"
        try:
            manager.remove_plugin("../outside")
            assert False, "不能删除插件目录之外的路径"
        except ValueError:
            pass
        # 覆盖升级不会删除旧包文件；旧内置记录插件必须保持不执行、不展示。
        write_plugin(root, "danmaku_log", "raise RuntimeError('retired plugin executed')\n")
        legacy_data = os.path.join(root, "danmaku_log", "saved.txt")
        with open(legacy_data, "w", encoding="utf-8") as handle:
            handle.write("keep")
        upgraded = plugin_api.PluginManager(plugins_dir=root)
        upgraded.load()
        assert "danmaku_log" not in {entry["id"] for entry in upgraded.catalog()}
        assert "danmaku_log" not in {entry for entry, _reason in upgraded.skipped}
        assert open(legacy_data, encoding="utf-8").read() == "keep"
        retired_zip = os.path.join(root, "retired.zip")
        with zipfile.ZipFile(retired_zip, "w") as package:
            package.writestr("danmaku_log/plugin.py", "plugin = None\n")
        try:
            upgraded.install_zip(retired_zip)
            assert False, "不应重新安装已移入本体的旧记录插件"
        except ValueError:
            pass
        dialog.deleteLater()
    with patch('ddm.online_ui.PluginStorePage.refresh_catalog'):
        check_locked_removal()
    check_restart_waits_for_lock_owner()
    app.processEvents()
    print("插件卡片、状态、启用选择和占用后的自动卸载：通过")


if __name__ == "__main__":
    main()
