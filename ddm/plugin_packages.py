"""Plugin package installation, removal and catalog; runtime manager owns loaded instances and settings."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile
from .plugin_manifest import (PLUGIN_ID, PLUGIN_INVENTORY, RETIRED_BUNDLED_PLUGINS, RENAMED_PLUGINS, read_manifest)
from .plugin_icons import package_icon


def _valid_plugin_name(plugin_id):
    return (isinstance(plugin_id, str) and bool(plugin_id) and not plugin_id.startswith(('.', '_'))
            and not plugin_id.endswith(('.', ' ')) and not any(c in plugin_id for c in '/\\:\0'))


def _child_directory(parent, name):
    path = parent / name
    if path.is_symlink() or path.is_junction() or path.resolve().parent != parent:
        raise ValueError('插件目录不能使用目录链接')
    return path


def pending_removals(plugins_dir):
    root = Path(plugins_dir).resolve()
    queue = root / '.uninstall'
    if not queue.is_dir() or queue.is_symlink() or queue.is_junction():
        return set()
    return {job.name for job in queue.iterdir() if _valid_plugin_name(job.name)
            and job.is_dir() and not job.is_symlink() and not job.is_junction()}


def wait_for_removal_restart(argv):
    if argv[1:2] != ['--wait-plugin-uninstall']:
        return
    arguments = argv[2:3]
    del argv[1:3]
    from .update_install import wait_parent
    try:
        wait_parent(int(arguments[0]), timeout=15)
    except (IndexError, ValueError, OSError) as error:
        print(f'[插件] 等待上一进程退出失败：{error}', file=sys.stderr, flush=True)


class PluginPackages:
    def __init__(self, host):
        self.host = host

    def install_zip(self, archive: str, *, manifest_reader, directory_replace) -> str:
        """安装单插件 ZIP；本次进程不执行新插件代码。"""
        host = self.host
        read_manifest = manifest_reader
        replace_directory = directory_replace
        with zipfile.ZipFile(archive) as package:
            files = [item for item in package.infolist() if not item.is_dir()]
            if not files or len(files) > 256 or sum(item.file_size for item in files) > 100 * 1024 * 1024:
                raise ValueError("插件包为空或超过大小限制")
            if len({item.filename for item in files}) != len(files):
                raise ValueError("插件包包含重复文件")
            names = [item.filename.split("/") for item in files]
            plugin_id = names[0][0]
            if not PLUGIN_ID.fullmatch(plugin_id):
                raise ValueError("插件目录名须为小写英文字母开头，只能包含字母、数字和下划线")
            if plugin_id in RETIRED_BUNDLED_PLUGINS:
                raise ValueError("此旧版内置插件的功能已由本体提供，无需装载")
            for item, parts in zip(files, names):
                if (len(parts) < 2 or parts[0] != plugin_id or
                        any(part in ("", ".", "..") for part in parts) or
                        "\\" in item.filename or ":" in item.filename or
                        '\n' in item.filename or '\r' in item.filename or
                        (item.external_attr >> 16) & 0o170000 == 0o120000):
                    raise ValueError("插件包包含不安全路径或多个顶层目录")
            if f"{plugin_id}/plugin.py" not in package.namelist() or \
                    f"{plugin_id}/plugin.json" not in package.namelist():
                raise ValueError("插件包必须包含 plugin.py 和 plugin.json")
            os.makedirs(host.plugins_dir, exist_ok=True)
            target = os.path.join(host.plugins_dir, plugin_id)
            if plugin_id in pending_removals(host.plugins_dir):
                raise ValueError('插件正在等待卸载，请先重启软件')
            if os.path.exists(target):
                raise ValueError(f"插件 {plugin_id} 已存在")
            with tempfile.TemporaryDirectory(prefix="_import_", dir=host.plugins_dir) as staging:
                for item, parts in zip(files, names):
                    destination = os.path.join(staging, *parts)
                    os.makedirs(os.path.dirname(destination), exist_ok=True)
                    with package.open(item) as source, open(destination, "wb") as output:
                        shutil.copyfileobj(source, output)
                read_manifest(os.path.join(staging, plugin_id), plugin_id)
                inventory = os.path.join(staging, plugin_id, PLUGIN_INVENTORY)
                with open(inventory, 'w', encoding='utf-8-sig') as output:
                    output.write('\n'.join(sorted('/'.join(parts[1:]) for parts in names)) + '\n')
                replace_directory(os.path.join(staging, plugin_id), target)
        from .plugin_replacements import inherit_settings
        inherit_settings(host, plugin_id, read_manifest(target, plugin_id))
        if host.enabled is not None:
            host.enabled.add(plugin_id)
            host.save_plugin_settings()
        return plugin_id

    def remove_plugin(self, plugin_id: str) -> bool:
        """Return False when deletion must be retried at startup."""
        host = self.host
        if not _valid_plugin_name(plugin_id):
            raise ValueError("只能删除插件目录中的有效插件")
        root = Path(host.plugins_dir).resolve()
        target = _child_directory(root, plugin_id)
        if not (target / 'plugin.py').is_file():
            raise ValueError("只能删除插件目录中的有效插件")
        queue = _child_directory(root, '.uninstall')
        queue.mkdir(exist_ok=True)
        job = _child_directory(queue, plugin_id)
        try:
            job.mkdir()
        except FileExistsError:
            if job.is_dir():
                return False
            raise
        try:
            self._finish_removal(root, job)
        except OSError as error:
            # A failed directory move leaves the original plugin intact. A
            # later cleanup failure leaves the package isolated from loading.
            package = job / 'package'
            if (getattr(error, 'winerror', None) not in (5, 32, 33)
                    and target.is_dir() and not package.exists()):
                job.rmdir()
                raise
            return False
        host._removed.add(plugin_id)
        refresh = getattr(host.window, 'refresh_skin', None)
        if callable(refresh):
            refresh()
        return True

    def _finish_removal(self, root, job):
        host = self.host
        plugin_id = job.name
        target = _child_directory(root, plugin_id)
        package = _child_directory(job, 'package')
        try:
            updates = _child_directory(root, '.updates')
            pending = _child_directory(updates, plugin_id)
        except ValueError:
            pending = None
        if target.exists():
            if package.exists() or not (target / 'plugin.py').is_file():
                raise ValueError('原插件位置已有其他文件，请移走这些文件后重启软件')
            os.rename(target, package)
        for path in (pending, package):
            if path is not None and path.is_dir():
                shutil.rmtree(path)
        if host.enabled is not None:
            host.enabled.discard(plugin_id)
        host.plugin_settings.pop(plugin_id, None)
        host.save_plugin_settings()
        try:
            job.rmdir()
        except FileNotFoundError:
            pass

    def finish_pending_removals(self):
        root = Path(self.host.plugins_dir).resolve()
        for plugin_id in pending_removals(root):
            try:
                queue = _child_directory(root, '.uninstall')
                self._finish_removal(root, _child_directory(queue, plugin_id))
            except (OSError, ValueError) as error:
                self.host.skipped.append((plugin_id, f'卸载尚未完成：{error}'))
        return pending_removals(root)

    def catalog(self, *, manifest_reader, include_icons=True) -> list[dict]:
        """设置页使用的插件目录、元数据和本次启动状态。"""
        host = self.host
        read_manifest = manifest_reader
        if not os.path.isdir(host.plugins_dir):
            return []
        loaded = {plugin.context.name: plugin for plugin in host.plugins
                  if plugin.context is not None and plugin.context.name not in host._removed}
        skipped = dict(host.skipped)
        pending = pending_removals(host.plugins_dir)
        entries = []
        root = Path(host.plugins_dir)
        for folder in sorted(set(os.listdir(root)) | pending):
            removing = folder in pending
            location = root / folder
            if not removing and (folder.startswith((".", "_")) or folder in RETIRED_BUNDLED_PLUGINS
                                 or folder in getattr(host, '_replaced_plugins', ())):
                continue
            try:
                if removing and not location.is_dir():
                    location = root / '.uninstall' / folder / 'package'
                if not removing and not (location / 'plugin.py').is_file():
                    continue
            except OSError:
                # Match the loader's per-plugin isolation when refreshing the catalog.
                continue
            if not removing and folder in RENAMED_PLUGINS and os.path.isfile(os.path.join(
                    host.plugins_dir, RENAMED_PLUGINS[folder], "plugin.py")):
                continue
            plugin = loaded.get(folder)
            try:
                manifest = read_manifest(str(location), folder)
                manifest_error = ""
            except (OSError, ValueError, json.JSONDecodeError) as error:
                manifest = None
                manifest_error = f"plugin.json 无效：{error}"
            reason = skipped.get(folder, manifest_error)
            entries.append({
                "id": folder,
                "name": manifest["name"] if manifest else (str(plugin.name or folder) if plugin else folder),
                "description": manifest["description"] if manifest else (str(plugin.description or "") if plugin else ""),
                "version": manifest["version"] if manifest else (str(plugin.version or "") if plugin else ""),
                "icon_png": package_icon(location, manifest.get("icon")) if include_icons and manifest else "",
                "enabled": host.enabled is None or folder in host.enabled,
                "status": "已加载" if plugin else (
                    "已禁用" if reason == "配置里没有启用" else
                    "加载失败" if reason else "待重启"),
                "reason": "" if plugin else reason,
            })
            if manifest and isinstance(manifest.get('author'), str) and manifest['author'].strip():
                entries[-1]['author'] = manifest['author'].strip()
            if manifest and 'repository' in manifest:
                entries[-1]['repository'] = manifest['repository']
            if removing:
                entries[-1].update(enabled=False, pending_removal=True, status='待重启卸载',
                                   reason=skipped.get(folder, '将在下次启动时继续卸载'))
        return entries
