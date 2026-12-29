"""插件接口：把「不属于本体」的功能放到外面去。

公共接口见 docs/plugins.md。以下是基础扩展入口及其
使用场景（录像、接抖音/YouTube/Twitch、发弹幕、给格子加菜单项）：

1. **事件**（``Plugin.on_event``）—— 本体在关键时刻把状态播出去，插件只读。
   例：``stream.resolved`` 给出这一路的真实流地址和请求头，插件拿去喂 ffmpeg
   就能录像，既不用二次取流、也不用碰本体的播放器。

2. **平台**（``PluginContext.register_platform``）—— 让本体认识 B 站以外的站。
   平台负责「房间信息」和「取流地址」，取流之后照旧交给播放器播放，
   所以「支持抖音/Twitch」这种扩展不需要改播放器和界面。

3. **格子菜单**（``Plugin.tile_actions``）—— 往画面格右键菜单里加一项，
   例如「开始录制 / 停止录制」。

4. **弹幕发送**（``PluginContext.register_danmaku_sender``）—— 由插件实现怎么发，
   本体只在需要时调用。各家平台差异太大，塞进本体不划算。

5. **皮肤美化**（``Plugin.skin`` / 清单 ``skin``）—— 背景、分区样式及按钮图标；
   v2 支持个人覆盖，v1 保留背景接管行为，详见 docs/features/skins.md。

运行时插件放 ``plugins_user/<插件ID>/plugin.py``，里面必须有一个名为 ``plugin`` 的
``Plugin`` 实例；开发模板见 ``plugins_user/_template_platform/plugin.py``，源码与安装副本边界见
``docs/plugins.md``。插件是**受信任的代码**，
它在主进程里跑，能拿到窗口对象，能力和本体代码等价——只装自己看过源码的插件。

插件里的异常不会拖垮本体：事件回调、平台回调、菜单回调都被包住并打印到 stderr，
让一个坏插件只坏它自己。
"""
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import traceback
import zipfile
import weakref
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Any, Callable

from . import config as config_module
from . import startup_timing
from .danmaku_sources import ROOM_SUPPORTS_LIVE_DANMAKU
from .plugin_worker import worker_command
from .file_ops import replace_directory
from .plugin_controls import TileControl, TileControlContext, TileControls
from .plugin_credentials import (CredentialSnapshot, CredentialStore,
                                 EVENT_ACCOUNT_CHANGED, EVENT_CREDENTIALS_UPDATED)

#: User-installed plugins follow the data folder, separate from bundled resources.
REPO = config_module.data_root()
DEFAULT_PLUGINS_DIR = os.path.join(REPO, "plugins_user")
from .plugin_manifest import (PLUGIN_ID, PLUGIN_INVENTORY, RENAMED_PLUGINS, read_manifest)
# 旧发布包的记录插件已由本体接管；覆盖升级保留文件，但不再执行或展示。


# ---- 事件名（字符串常量，插件里直接用字面量也行） ----
EVENT_STARTED = "app.started"
EVENT_CLOSING = "app.closing"
EVENT_STREAM_RESOLVED = "stream.resolved"
EVENT_STREAM_FAILED = "stream.failed"
EVENT_TILE_PLAYING = "tile.playing"
EVENT_TILE_STOPPED = "tile.stopped"
EVENT_TILE_ADDED = "tile.added"
EVENT_TILE_REMOVED = "tile.removed"
EVENT_DANMAKU = "danmaku.message"
EVENT_DANMAKU_STATUS = "danmaku.status"
EVENT_ROOM_LIVE = "room.live"
EVENT_ROOM_OFFLINE = "room.offline"
EVENT_ROOM_CHANGED = "room.changed"
EVENT_FOLLOWS = "follows.changed"
EVENT_THEME = "theme.changed"
EVENT_LAYOUT = "wall.changed"
EVENT_SETTINGS = "settings.changed"

ALL_EVENTS = (
    EVENT_STARTED, EVENT_CLOSING, EVENT_STREAM_RESOLVED, EVENT_STREAM_FAILED,
    EVENT_TILE_PLAYING, EVENT_TILE_STOPPED, EVENT_TILE_ADDED, EVENT_TILE_REMOVED,
    EVENT_DANMAKU, EVENT_DANMAKU_STATUS, EVENT_ROOM_LIVE, EVENT_ROOM_OFFLINE,
    EVENT_SETTINGS, EVENT_LAYOUT, EVENT_THEME, EVENT_ROOM_CHANGED, EVENT_FOLLOWS,
    EVENT_ACCOUNT_CHANGED, EVENT_CREDENTIALS_UPDATED,
)


from .plugin_types import (LoginRequiredError, StreamCodecUnavailable, StreamSource, RoomInfo, RoomList, Platform, DanmakuSender, PluginContext, Plugin)
from .plugin_packages import PluginPackages


class PluginManager:
    """装载插件、转发事件、维护平台与菜单项。"""

    def __init__(self, window=None, plugins_dir: str | None = None,
                 enabled: list | None = None):
        self.package_control = PluginPackages(self)
        self.window = window
        self.plugins_dir = plugins_dir or DEFAULT_PLUGINS_DIR
        self.enabled = None if enabled is None else {str(name) for name in enabled}
        self.plugins: list = []
        self._bili_interaction = None
        self.skipped: list = []                  # [(目录名, 原因)]
        self.platforms: dict = {}                # kind -> Platform
        self._platform_owner: dict = {}          # kind -> 插件名
        self._sender: DanmakuSender | None = None
        self._sender_owner = ""
        self._removed: set[str] = set()
        self.plugin_settings: dict = {}
        self._save_settings: Callable | None = None
        self._tiles = weakref.WeakSet()
        self._tile_providers = {}
        self._loading_owner = None
        self._provider_order = 0
        self._credentials = CredentialStore(self.emit)
        self._contexts = weakref.WeakSet()
        self._caption_owners = weakref.WeakKeyDictionary()
        self._workspace_pages = None
        self._recording_settings_access = None
        self._unloaded = False
        self._notices = None
        self._room_feed = None
        self._plugin_ui = {}
        self._theme_connection = None
        if window is not None:
            from PySide6.QtCore import QObject
            if isinstance(window, QObject):
                from .plugin_notices import PluginNotices
                self._notices = PluginNotices(window)
                wall = getattr(window, 'wall', None)
                for signal in ('layoutChanged', 'layoutRatiosChanged', 'cornerRatiosChanged'):
                    if hasattr(wall, signal):
                        getattr(wall, signal).connect(self.wall_changed)

    def watch_theme(self):
        if self._theme_connection is None:
            from . import theme
            self._theme_connection = theme.signals().changed.connect(
                lambda mode: self.emit(EVENT_THEME, mode=mode, light=theme.is_light()))

    def plugin_shortcuts(self):
        if not self._plugin_ui:
            return {}
        from .plugin_ui import reserved
        blocked = reserved(self.window)
        return {sequence: callback for ui in self._plugin_ui.values()
                for sequence, callback in ui.shortcuts.values() if sequence not in blocked}

    def populate_tray(self, menu):
        for ui in self._plugin_ui.values():
            for action in ui.tray.values():
                menu.addAction(action)

    def wall_changed(self):
        self.emit(EVENT_LAYOUT, layout_id=self.window.wall.layout_id)

    def register_credentials(self, platform, read, **options):
        self._credentials.register(platform, read, **options)

    def notify_credentials(self, platform):
        self._credentials.notify(platform)

    def credentials(self, platform):
        return self._credentials.snapshot(platform)

    def update_credentials(self, platform, changes, *, expected_generation):
        return self._credentials.update(platform, changes, expected_generation=expected_generation)

    # ---- 装载 ----
    def load_bili_interaction(self):
        with startup_timing.plugin_step('bili_live', 'import'):
            from .bili_interaction import BiliInteraction
        if self._bili_interaction is None:
            with startup_timing.plugin_step('bili_live', 'load'):
                self._bili_interaction = BiliInteraction(self)

    def _runtime_components(self):
        if self._bili_interaction is not None:
            yield self._bili_interaction
        yield from self.plugins

    @property
    def recording_settings_access(self):
        from PySide6.QtCore import QObject
        if self._recording_settings_access is None and isinstance(self.window, QObject):
            from .recording_preferences import RecordingSettingsAccess
            self._recording_settings_access = RecordingSettingsAccess(self.window)
        return self._recording_settings_access

    def load(self) -> None:
        if not os.path.isdir(self.plugins_dir):
            self.menu_baseline = set()
            return
        removing = self.package_control.finish_pending_removals()
        from .plugin_updates import apply_pending
        apply_pending(self)
        for old, new in RENAMED_PLUGINS.items():
            if not os.path.isfile(os.path.join(self.plugins_dir, new, "plugin.py")):
                continue
            if self.enabled is not None and old in self.enabled:
                self.enabled.discard(old)
                self.enabled.add(new)
            if old in self.plugin_settings:
                previous = self.plugin_settings.pop(old)
                self.plugin_settings[new] = {**previous, **self.plugin_settings.get(new, {})}
        from .plugin_replacements import prepare
        entries = prepare(self, read_manifest, removing=removing)
        from .tile_menu_sources import menu_baseline
        self.menu_baseline = menu_baseline(getattr(self.window, 'state', {}), {entry for entry, _ in entries})
        for entry, manifest in entries:
            if entry in self._replaced_plugins:
                continue
            if entry in RENAMED_PLUGINS and os.path.isfile(os.path.join(
                    self.plugins_dir, RENAMED_PLUGINS[entry], "plugin.py")):
                continue                  # 新旧目录共存时只装载新插件
            folder = os.path.join(self.plugins_dir, entry)
            module_path = os.path.join(folder, "plugin.py")
            if self.enabled is not None and entry not in self.enabled:
                self.skipped.append((entry, "配置里没有启用"))
                continue
            if entry in self._blocked_replacements:
                self.skipped.append((entry, "请先更新旧组合插件，或安装该组合的全部独立平台插件"))
                continue
            try:
                if manifest is None:  # Report invalid manifests through the existing failure path.
                    manifest = read_manifest(folder, entry)
                with startup_timing.plugin_step(entry, 'import'):
                    plugin = self._load_module(entry, module_path)
            except Exception as error:           # noqa: BLE001
                self.skipped.append((entry, f"装载失败：{error}"))
                traceback.print_exc()
                continue
            if plugin is None:
                startup_timing.plugin_failure(entry, "entry")
                self.skipped.append((entry, "没有找到名为 plugin 的 Plugin 实例"))
                continue
            if manifest:
                plugin.name = manifest["name"]
                plugin.description = manifest["description"]
                plugin.version = manifest["version"]
                plugin.skin = manifest.get("skin", plugin.skin)
            context = PluginContext(self, entry)
            context._notice_name = getattr(plugin, 'name', '') or entry
            plugin.context = context
            try:
                self._loading_owner = entry
                with startup_timing.plugin_step(entry, 'load'):
                    plugin.on_load(context)
                    if plugin.skin is not None:
                        from .skins import plugin_skin
                        plugin_skin(plugin, folder)
            except Exception as error:           # noqa: BLE001
                context._active = False
                context._clear_services()
                if self._notices is not None:
                    self._notices.discard(context)
                for kind in [kind for kind, owner in self._platform_owner.items() if owner == entry]:
                    self.platforms.pop(kind, None)
                    self._platform_owner.pop(kind, None)
                context._clear_tile_captions()
                context._clear_media_sources()
                self._remove_tile_owner(entry)
                context._clear_workspace_controls()
                try:
                    plugin.on_unload()
                except Exception:
                    traceback.print_exc()
                if context._recording is not None:
                    context._recording.close()
                self.skipped.append((entry, f"on_load 出错：{error}"))
                traceback.print_exc()
                continue
            finally:
                self._loading_owner = None
            if not plugin.name:
                plugin.name = entry
            self.plugins.append(plugin)
            for tile in tuple(self._tiles):
                self.attach_tile(tile)
            print(f"[插件] 已装载 {plugin.name}"
                  f"{' v' + plugin.version if plugin.version else ''}",
                  file=sys.stderr, flush=True)

    def _load_module(self, name: str, path: str) -> Plugin | None:
        from .plugin_startup import prepare_provider
        prepare_provider(name)
        spec = importlib.util.spec_from_file_location(f"ddm_plugin_{name}", path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            # Match importlib: a failed execution must not publish a partial module.
            if sys.modules.get(spec.name) is module:
                del sys.modules[spec.name]
            raise
        plugin = getattr(module, "plugin", None)
        return plugin if isinstance(plugin, Plugin) else None

    def unload(self) -> None:
        self._unloaded = True
        if self._theme_connection is not None:
            from PySide6.QtCore import QObject
            QObject.disconnect(self._theme_connection)
            self._theme_connection = None
        for context in tuple(self._contexts):
            context._active = False
            context._clear_services()
            if self._notices is not None:
                self._notices.discard(context)
            context._clear_media_sources()
        for tile in tuple(self._tiles):
            self.detach_tile(tile)
        self._tile_providers.clear()
        for plugin in self._runtime_components():
            try:
                plugin.on_unload()
            except Exception:                    # noqa: BLE001
                traceback.print_exc()
        for context in tuple(self._contexts):
            context._clear_workspace_controls()
            context._clear_tile_captions()
            if self._recording_settings_access is not None:
                self._recording_settings_access.set_managed(context, False)
            if context._recording is not None:
                context._recording.close()

    def register_tile_control(self, owner, control_id, factory, *, priority=0, platform=None):
        key = (owner, str(control_id))
        if not control_id or key in self._tile_providers or not callable(factory):
            raise ValueError('tile control needs a unique ID and callable factory')
        self._provider_order += 1
        self._tile_providers[key] = (factory, int(priority), self._provider_order, platform)
        if self._loading_owner != owner:
            for tile in tuple(self._tiles):
                self.attach_tile(tile)

    def attach_tile(self, tile, *, startup=False):
        self._tiles.add(tile)
        controls = getattr(tile, '_plugin_controls', None)
        if controls is None or controls._disposed:
            controls = tile._plugin_controls = TileControls(tile, on_shutdown=self._tiles.discard)
            tile.destroyed.connect(controls.shutdown)
        with controls.batch_bottom_layout() if startup else nullcontext():
            for (owner, key), provider in self._tile_providers.items():
                if self._loading_owner != owner:
                    with startup_timing.plugin_step(owner, 'controls') if startup else nullcontext():
                        controls.add(owner, key, *provider)

    def detach_tile(self, tile):
        self._tiles.discard(tile)
        controls = getattr(tile, '_plugin_controls', None)
        if controls is not None:
            controls.shutdown()

    def _remove_tile_owner(self, owner):
        for key in tuple(self._tile_providers):
            if key[0] == owner:
                del self._tile_providers[key]
        for tile in tuple(self._tiles):
            tile._plugin_controls.remove_owner(owner)

    def active_skin(self):
        from .skins import plugin_skin
        for plugin in reversed(self.plugins):
            owner = plugin.context.name
            if (owner not in self._removed and plugin.skin is not None
                    and (self.enabled is None or owner in self.enabled)):
                try:
                    return plugin_skin(plugin, os.path.join(self.plugins_dir, owner))
                except (OSError, ValueError) as error:
                    print(f"[插件 {owner}] 皮肤无效：{error}", file=sys.stderr, flush=True)
        return None

    def save_plugin_settings(self) -> None:
        """插件改了自己的配置项；交给本体去落盘（没接回调就只留在内存里）。"""
        if self._save_settings is not None:
            try:
                self._save_settings()
            except Exception:                    # noqa: BLE001
                traceback.print_exc()

    def install_zip(self, archive: str) -> str:
        """安装单插件 ZIP；本次进程不执行新插件代码。"""
        return self.package_control.install_zip(archive, manifest_reader=read_manifest, directory_replace=replace_directory)

    def remove_plugin(self, plugin_id: str) -> bool:
        """删除插件目录；返回 False 表示将在下次启动时继续卸载。"""
        return self.package_control.remove_plugin(plugin_id)

    def catalog(self, *, include_icons=True) -> list[dict]:
        """设置页使用的插件目录、元数据和本次启动状态。"""
        return self.package_control.catalog(manifest_reader=read_manifest, include_icons=include_icons)

    # ---- 事件 ----
    def settings_changed(self, keys):
        from .settings_material import DEFAULTS as material
        from .appearance_preferences import DEFAULTS as appearance
        public = material.keys() | appearance.keys() | {
            'appearance_mode', 'settings_wheel_speed', 'video_fit', 'wall_seamless',
            'wall_outer_seamless', 'notice_banner_enabled', 'pane_danmaku_follows_room'}
        changed = tuple(sorted(public.intersection(keys)))
        if changed:
            from shiboken6 import isValid
            for ui in self._plugin_ui.values():
                for window in ui.windows.values():
                    if isValid(window):
                        window.set_material(self.window.settings)
            self.emit(EVENT_SETTINGS, keys=changed)

    def emit(self, event: str, **payload) -> None:
        if self._unloaded:
            return
        if self._room_feed is not None and event in (
                EVENT_STARTED, EVENT_TILE_ADDED, EVENT_TILE_REMOVED, EVENT_TILE_PLAYING, EVENT_TILE_STOPPED,
                EVENT_SETTINGS, EVENT_LAYOUT):
            self._room_feed.refresh()
        if event == EVENT_DANMAKU and self._room_feed is not None:
            self._room_feed.record(payload['room_id'], payload['message'])
        for plugin in self._runtime_components():
            context = getattr(plugin, 'context', None)
            handlers = getattr(context, '_subscriptions', {}).get(event)
            if handlers is None:
                if callback := getattr(plugin, 'on_event', None):
                    self._deliver(callback, event, payload)
                continue
            room = payload.get('room_id') or (payload.get('room') or {}).get('room_id')
            for token, (callback, target) in tuple(handlers.items()):
                if context._active and token in handlers and (target is None or room is not None and target == str(room)):
                    self._deliver(callback, event, payload)

    @staticmethod
    def _deliver(callback, event, payload):
        try:
            callback(event, {key: value.copy() if isinstance(value, dict) else value
                             for key, value in payload.items()})
        except Exception:
            traceback.print_exc()

    # ---- 注册 ----
    def register_platform(self, owner: str, platform: Platform) -> None:
        kind = str(getattr(platform, "kind", "") or "").strip()
        if not kind:
            raise ValueError("平台必须有 kind")
        if kind in self.platforms:
            # 注册冲突是配置错误，直接报出来，别悄悄覆盖
            raise ValueError(
                f"平台 {kind} 已被 {self._platform_owner.get(kind)} 注册，"
                f"{owner} 又注册了一次")
        self.platforms[kind] = platform
        self._platform_owner[kind] = owner
        print(f"[插件] {owner} 注册平台 {kind}"
              f"{'（' + platform.label + '）' if platform.label else ''}",
              file=sys.stderr, flush=True)

    def register_danmaku_sender(self, owner: str, sender: DanmakuSender) -> None:
        if self._sender is not None:
            raise ValueError(f"发弹幕的能力已被 {self._sender_owner} 注册")
        self._sender = sender
        self._sender_owner = owner

    # ---- 给本体用的查询 ----
    def platform_for(self, room_id: str) -> Platform | None:
        """按房间号找平台；B 站自己那套不在插件里，返回 None 表示走本体。"""
        for platform in self.platforms.values():
            try:
                if platform.matches(room_id):
                    return platform
            except Exception:                    # noqa: BLE001
                traceback.print_exc()
        return None

    @property
    def danmaku_sender(self) -> DanmakuSender | None:
        return self._sender

    def tile_actions(self, tile, *, by_id=False) -> list:
        """按插件收集菜单项。by_id 模式用插件键与动作 ID 代替显示名。"""
        from .tile_menu_sources import plugin_key
        actions = []
        for plugin in self.plugins:
            try:
                occurrences = {}
                for item in plugin.tile_actions(tile) or []:
                    label, callback = str(item[0]), item[1]
                    if not by_id:
                        actions.append((label, callback, plugin.name))
                        continue
                    key = plugin_key(plugin)
                    identity = f'id:{item[2]}' if len(item) > 2 and item[2] else f'label:{label}'
                    occurrences[identity] = occurrences.get(identity, 0) + 1
                    action_id = f'{occurrences[identity]}:{identity}'
                    actions.append((label, callback, key, action_id))
            except Exception as error:           # noqa: BLE001
                print(f"[插件 {plugin.name}] 生成菜单项出错：{error}",
                      file=sys.stderr, flush=True)
        return actions

    def run_action(self, callback) -> None:
        """执行插件菜单回调，异常不许冒到界面线程。"""
        try:
            callback()
        except Exception as error:               # noqa: BLE001
            print(f"[插件] 菜单动作出错：{error}", file=sys.stderr, flush=True)
            traceback.print_exc()

    @property
    def summary(self) -> str:
        """给日志/设置页用的一行摘要。"""
        parts = [f"{len(self.plugins)} 个插件"]
        if self.platforms:
            parts.append("平台：" + "、".join(sorted(self.platforms)))
        if self._sender is not None:
            parts.append(f"发弹幕：{self._sender_owner}")
        if self.skipped:
            parts.append(f"跳过 {len(self.skipped)} 个")
        return "，".join(parts)


_MANAGER: PluginManager | None = None


def manager() -> PluginManager | None:
    """全局管理器；没装载过就是 None（插件相关代码要容忍这个）。"""
    return _MANAGER


def set_manager(value: PluginManager | None) -> None:
    global _MANAGER
    _MANAGER = value


def emit(event: str, **payload) -> None:
    """本体播报事件。没装插件时是空操作。"""
    if _MANAGER is not None:
        _MANAGER.emit(event, **payload)
