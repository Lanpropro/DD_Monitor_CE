"""Public plugin contracts, platform values and per-plugin context."""
import sys
import weakref
from collections.abc import Callable
from dataclasses import dataclass, field
from .plugin_credentials import CredentialSnapshot


class LoginRequiredError(RuntimeError):
    """The platform explicitly rejected the account's login credentials."""


class StreamCodecUnavailable(RuntimeError):
    """The platform did not offer a stream with the requested video codec."""


@dataclass
class StreamSource:
    """一路直播流的「取流结果」：录像类插件靠它直接拉流。

    ``headers`` 是拉这个地址必须带的请求头。B 站 app-room 通道的地址
    **不能带 Referer**，web 通道的地址**必须带**，弄反了 CDN 直接 403，
    所以这里把通道对应的头一起交出去，插件不要自己猜。
    """

    room_id: str
    url: str
    quality: int = 0
    channel: str = ""
    headers: dict = field(default_factory=dict)
    platform: str = "bilibili"
    uname: str = ""
    title: str = ""


@dataclass
class RoomInfo:
    """统一之后的房间信息。``platform`` 用来区分是哪个站。"""

    room_id: str
    uname: str = ""
    title: str = ""
    live: bool = False
    viewers: str = ""
    cover_url: str = ""
    face: str = ""
    platform: str = "bilibili"
    # 流媒体频道可在 extra 中声明 live_from_playback=True，由原生出画确认直播状态。
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        """本体内沿用普通 dict，转换在这一层做完。"""
        payload = {
            "room_id": self.room_id,
            "uname": self.uname,
            "title": self.title,
            "live": self.live,
            "viewers": self.viewers,
            "cover_url": self.cover_url,
            "face": self.face,
            "platform": self.platform,
        }
        payload.update(self.extra or {})
        return payload


@dataclass
class RoomList:
    """Result of resolving a playlist in the room-entry worker."""

    rooms: list[RoomInfo]
    choose: bool = True
    warning: str = ''
    store: Callable[[list[str]], None] | None = None


class Platform:
    """一个站的接入实现。流模式需要 ``matches`` / ``room_info`` / ``play_url``。

    ``room_info``、``rooms_status``、``play_url`` 在本体工作线程调用，
    请求必须设置超时。``room_url`` 仅提供额外的官方网页菜单入口。

    ``kind`` 是给界面看的短名（例如 ``douyin``）：房间号前面会带上它，
    这样同一个「12345」在 B 站和别的站不会撞车。
    """

    kind = ""
    label = ""
    room_input_hint = ""  # 可选：添加直播间窗口显示的输入支持说明，由插件提供。
    room_input_file_filter = ""  # 可选：添加直播间文件选择的 Qt 文件过滤器。
    room_input_presets = None  # 可选：room_input_presets() -> list[RoomInfo]，只返回本地预设。
    room_list = None  # 可选：room_list(room_id, cancelled) -> RoomList，在后台解析。
    room_card_branding = None  # 可选：返回关注卡片的 avatar_path、badge_path 或 badge_from_avatar，以及 label。
    capture_first_playback_cover = False  # 可选：复用首次上墙的有效画面作为关注卡片封面。
    quality_options_are_exact = False  # 只显示平台实际提供的档位，包括取流失败时。
    playback_mode = "stream"
    follow_login_url = ""
    follow_cookie_domain = ""
    account_login_url = ""  # 可选：独立官方登录页面，未提供时使用关注页面。
    account_cookie_domain = ""  # 仅登录的平台可独立声明 Cookie 域，不代表支持关注导入。
    account_info = None  # 可选：account_info(session, cancelled) 返回 uid/uname/face。
    playback_account = None  # 可选：自管官网播放会话，仅向账号界面公开状态和操作。
    account_login_notice = ""  # 可选：尚未接入登录的平台展示说明，不创建登录浏览器。
    oauth_provider = ""  # 可选：twitch/youtube 使用本体的系统浏览器 OAuth 授权窗口。
    follow_browser_url = ""  # 可选：需要官网浏览器签名的 GET 接口（字符串或元组），包括账号确认。
    follow_browser_script = ""  # 可选：官网请求函数 (url) => Promise<JSON>，只返回接口响应。
    follow_accounts = None  # 可选：完整关注账号列表；待识别账号 room_id 为空，anchor_uid 非空。
    resolve_follow_account = None  # 可选：补充账号的固定房间；返回完整账号字典，不使用登录 Cookie。
    follow_browser_init_script = ""  # 可选：页面创建时安装官网列表响应监听，读取时保持页面可见。

    def follow_rooms(self, session, cancelled) -> list[dict]:
        """可选：后台用授权会话读取关注；每页检查 cancelled，失败抛异常。"""
        raise NotImplementedError

    def matches(self, room_id: str) -> bool:
        """这个房间号是不是本平台的。"""
        return False

    def normalize(self, room_id: str) -> str:
        """把用户输入的房间号/链接整理成平台内部的 id。默认原样返回。"""
        return str(room_id or "")

    def room_info(self, room_id: str) -> RoomInfo | None:
        """拉房间信息；拿不到就返回 None。"""
        return None

    def rooms_status(self, room_ids: list) -> dict:
        """批量查直播状态：``{room_id: {live, title, viewers, cover_url, face}}``。"""
        return {}

    def play_url(self, room_id: str, quality: int = 250) -> tuple:
        """取流，返回 ``(url, 实际画质, 通道名)`` 或 ``(url, 实际画质, 通道名, headers)``。

        平台确认直播结束时可抛出带 ``live_ended=True`` 的异常，使主页按下播处理。
        可在异常的 ``user_message`` 中提供适合公开展示的说明，主页重试时会保留该提示。
        """
        raise NotImplementedError

    def play_url_for_codec(self, room_id: str, quality: int = 250,
                           *, codec: str = "avc", cancelled=None, on_ad_wait=None,
                           on_ad_remaining=None, on_ad_media=None, playback_session=None) -> tuple:
        """Strict selection: (url, quality, channel, headers, actual_codec).

        Implementations must identify the requested codec from source metadata;
        missing formats raise StreamCodecUnavailable, other errors propagate.
        The legacy adapter leaves actual_codec empty because it is unverified.
        """
        if codec != "avc":
            raise StreamCodecUnavailable("旧版平台插件不支持选择 HEVC 直播源")
        import inspect
        parameters = inspect.signature(self.play_url).parameters
        options = {name: callback for name, callback in
                   (('cancelled', cancelled), ('on_ad_wait', on_ad_wait),
                    ('on_ad_remaining', on_ad_remaining), ('on_ad_media', on_ad_media),
                    ('playback_session', playback_session))
                   if callback is not None and name in parameters}
        result = self.play_url(room_id, quality, **options)
        return (*result[:3], dict(result[3]) if len(result) > 3 else {}, "")

    def room_quality_options(self, room_id: str) -> list[dict]:
        """本平台档位 ``{qn, desc, label?}``；qn 是保存标识，label 是按钮短名称。"""
        return []

    def preview_url(self, room_id: str) -> tuple:
        """预览取流；平台可独立选择低码率，避免与手选画质编号混淆。"""
        return self.play_url(room_id, 80)

    def room_url(self, room_id: str) -> str:
        """可选：返回直播间网页地址；空串表示不提供浏览器入口。"""
        return ""

    def danmaku_client(self, room_id: str, parent=None):
        """可选：返回未启动的 QThread（message(dict)/status(str) 信号、stop()）；None 为不支持。"""
        return None


class DanmakuSender:
    """发弹幕的能力，由插件实现。"""

    def available(self) -> tuple:
        """返回 ``(能不能发, 不能发的原因)``。界面据此决定输入框是否可用。"""
        return False, "这个插件不支持发弹幕"

    def send(self, room_id: str, text: str) -> tuple:
        """发一条弹幕，返回 ``(成功?, 给用户看的结果说明)``。"""
        return False, "没有实现"


class PluginContext:
    """交给插件的把手：注册平台 / 菜单项，以及问本体要东西。"""

    def __init__(self, manager: "PluginManager", name: str):
        self._manager = manager
        self.name = name
        self._active = not manager._unloaded
        self._notice_owner = object()
        self._notice_name = name
        self._local_activity = None
        self._recording = None
        self._caption_playbacks = set()
        self._caption_edits = weakref.WeakKeyDictionary()
        self._subscriptions = {}
        self._wall = None
        self._rooms = None
        self._ui = None
        manager._contexts.add(self)

    api_version = 1
    capabilities = frozenset({'events', 'post_gui', 'wall', 'replay', 'highlight', 'rooms', 'danmaku',
                              'ui', 'shortcuts', 'tray', 'notice_groups', 'overlay'})

    @property
    def ui(self):
        self._require_gui()
        if self._ui is None:
            from .plugin_ui import PluginUI
            self._ui = PluginUI(self)
        return self._ui

    @property
    def rooms(self):
        self._require_gui()
        if self._rooms is None:
            from .plugin_rooms import PluginRooms
            self._rooms = PluginRooms(self)
        return self._rooms

    @property
    def wall(self):
        self._require_gui()
        if self._wall is None:
            from .plugin_wall import PluginWall
            self._wall = PluginWall(self)
        return self._wall

    def _clear_services(self):
        self._subscriptions.clear()
        if self._ui is not None:
            self._ui.close()
        if self._rooms is not None:
            self._rooms.close()
        if self._wall is not None:
            self._wall.close()

    def supports(self, capability):
        return self._active and capability in self.capabilities and (
            capability != 'post_gui' or self._manager._notices is not None)

    def _require_gui(self):
        from PySide6.QtCore import QCoreApplication, QThread
        app = QCoreApplication.instance()
        if (not self._active or getattr(self.window, '_closing', False)
                or (app and app.thread() != QThread.currentThread())):
            raise RuntimeError('Plugin context inactive or outside GUI thread')
        return self.window

    def subscribe(self, event, callback, *, room_id=None):
        from .plugins import ALL_EVENTS
        self._require_gui()
        if event not in ALL_EVENTS or not callable(callback) or (
                room_id is not None and (not isinstance(room_id, str) or not room_id)):
            raise ValueError('Invalid event, callback or room filter')
        if event in ('room.changed', 'follows.changed'):
            _ = self.rooms  # Start observing the sidebar before the first update.
        if event == 'theme.changed':
            self._manager.watch_theme()
        handlers = self._subscriptions.setdefault(event, {})
        for token, pair in handlers.items():
            if pair == (callback, room_id):
                return token
        token = object()
        handlers[token] = (callback, room_id)
        return token

    def unsubscribe(self, token):
        if not self._active:
            return False
        self._require_gui()
        return any(handlers.pop(token, None) is not None for handlers in self._subscriptions.values())

    def post_gui(self, callback):
        if not callable(callback):
            raise TypeError('Expected a callable')
        bridge = self._manager._notices
        return bool(bridge and bridge.post(self, callback))

    # ---- 注册 ----
    def register_platform(self, platform: Platform) -> None:
        self._manager.register_platform(self.name, platform)

    def ffmpeg_executable(self) -> str:
        """The same bundled executable used by recording; no user configuration access."""
        from .recording_output import ffmpeg_path
        return ffmpeg_path()

    def account_browser_directory(self):
        """Private browser profiles owned by this plugin, or None for a disposable run."""
        import os
        from pathlib import Path
        from . import config
        from .plugin_manifest import PLUGIN_ID
        if not PLUGIN_ID.fullmatch(self.name):
            raise ValueError("Invalid plugin ID")
        if os.environ.get('DDM_NO_SAVE') == '1':
            return None
        return Path(config.data_root()) / 'utils' / 'accounts' / 'browser-profiles' / self.name

    def youtube_playback_access(self, room_id):
        """Resolve the active YouTube web session without opening login or UI."""
        from .youtube_playback_access import playback_access
        return playback_access(self, room_id)

    def request_youtube_playback(self, room_id):
        """Ask on the GUI thread for one room's non-persistent playback permission."""
        from .youtube_playback_access import request_access
        return request_access(self, room_id)

    def retain_media_source(self, factory, prepared) -> str:
        """Transfer a ready private reader to playback; factory creates recording readers."""
        from .media_sources import retain
        return retain(factory, prepared, self)

    def _clear_media_sources(self):
        for lease in tuple(self._caption_playbacks):
            lease.close()
        from .media_sources import revoke
        revoke(self)

    def begin_caption_playback(self, tile, source, url):
        """Use a local synchronized AV source on this tile until close or replacement."""
        from .caption_playback import begin
        return begin(self, tile, source, url)

    def register_danmaku_sender(self, sender: DanmakuSender) -> None:
        self._manager.register_danmaku_sender(self.name, sender)

    def register_tile_control(self, control_id, factory, *, priority=0) -> None:
        self._manager.register_tile_control(self.name, control_id, factory, priority=priority)

    def register_platform_tile_control(self, platform, control_id, factory, *, priority=0) -> None:
        """Create the control on the first matching room, then keep it for the tile."""
        if not isinstance(platform, str) or not platform:
            raise ValueError('platform must be a non-empty ID')
        self._manager.register_tile_control(self.name, control_id, factory, priority=priority,
                                            platform=platform)

    def set_tile_caption(self, tile, original, translated="", *, style=None, visible=True,
                         on_style_changed=None) -> bool:
        """Show a caption owned by this context on a supported tile."""
        if not self._active:
            raise RuntimeError('Plugin context is inactive')
        setter = getattr(tile, 'set_translation_caption', None)
        if not callable(setter):
            return False
        setter(original, translated, style=style, visible=visible)
        previous = self._manager._caption_owners.get(tile)
        if previous is not None and previous is not self:
            previous._disconnect_caption_handler(tile)
        self._manager._caption_owners[tile] = self
        caption = getattr(tile, 'video_caption', None)
        current = self._caption_edits.get(tile)
        if current is not None and current[0] != on_style_changed:
            self._disconnect_caption_handler(tile)
        if caption is not None and callable(on_style_changed) and tile not in self._caption_edits:
            reference = weakref.ref(tile)
            def changed(value):
                target = reference()
                if self._active and target is not None and self._manager._caption_owners.get(target) is self:
                    on_style_changed(target, dict(value))
            caption.styleChanged.connect(changed)
            self._caption_edits[tile] = (on_style_changed, changed)
        return True

    def _disconnect_caption_handler(self, tile):
        value = self._caption_edits.pop(tile, None)
        caption = getattr(tile, 'video_caption', None)
        if value is not None and caption is not None:
            try:
                caption.styleChanged.disconnect(value[1])
            except (RuntimeError, TypeError):
                pass

    def clear_tile_caption(self, tile) -> bool:
        """Allow an inactive owner to finish cleanup without clearing another owner."""
        self._disconnect_caption_handler(tile)
        if self._manager._caption_owners.get(tile) is not self:
            return False
        self._manager._caption_owners.pop(tile, None)
        clearer = getattr(tile, 'clear_translation_caption', None)
        if not callable(clearer):
            return False
        clearer()
        return True

    def _clear_tile_captions(self):
        for tile in tuple(self._caption_edits):
            self._disconnect_caption_handler(tile)
        for tile, owner in tuple(self._manager._caption_owners.items()):
            if owner is self:
                try:
                    self.clear_tile_caption(tile)
                except RuntimeError:
                    pass  # A destroyed Qt tile no longer has a caption to clear.

    def create_caption_preview(self, parent=None):
        """Return the host caption placement editor without opening a video window."""
        if not self._active:
            raise RuntimeError('Plugin context is inactive')
        from .caption_preview import CaptionPlacementPreview
        return CaptionPlacementPreview(parent)

    def room_presentation(self, tile):
        """Snapshot the same cached room avatar used by the PiP picker; no I/O."""
        if not self._active:
            raise RuntimeError('Plugin context is inactive')
        room = dict(getattr(tile, 'room', None) or {})
        result = {'room_id': str(room.get('room_id') or ''),
                  'name': str(room.get('uname') or room.get('room_id') or ''), 'pixmap': None}
        sidebar = getattr(self.window, 'sidebar', None)
        for item in sidebar.items() if sidebar is not None else ():
            if str(item.room.get('room_id')) == result['room_id']:
                result['pixmap'] = item.thumb.face_pixmap()
                break
        return result

    def register_workspace_control(self, control_id, widget, *, priority=0) -> bool:
        """Place a QToolButton in the host workspace group; False for headless hosts."""
        if not self._active:
            raise RuntimeError('Plugin context is inactive')
        controls = getattr(getattr(self.window, 'sidebar', None), 'workspace_controls', None)
        if controls is None:
            return False
        controls.add(self.name, control_id, widget, priority)
        return True

    def unregister_workspace_control(self, control_id) -> None:
        controls = getattr(getattr(self.window, 'sidebar', None), 'workspace_controls', None)
        if controls is not None:
            controls.remove(self.name, control_id)

    def _clear_workspace_controls(self):
        self.cancel_sidebar_drag()
        pages = getattr(getattr(self.window, 'sidebar', None), 'plugin_pages', None)
        if pages is not None:
            pages.remove_owner(self.name)
        if self._manager._workspace_pages is not None:
            self._manager._workspace_pages.close_owner(self.name)
        controls = getattr(getattr(self.window, 'sidebar', None), 'workspace_controls', None)
        if controls is not None:
            controls.remove_owner(self.name)

    def register_sidebar_page(self, page_id, widget, *, title, icon, on_filter=None, on_refresh=None) -> bool:
        """Add an owner-scoped tab to the expanded follow sidebar; False headlessly.

        Caller owns page shutdown/deletion; the host detaches it on unregister.
        Portrait/collapsed modes return to the host follow list.
        """
        if not self._active:
            raise RuntimeError('Plugin context is inactive')
        pages = getattr(getattr(self.window, 'sidebar', None), 'plugin_pages', None)
        if pages is None:
            return False
        pages.add(self.name, page_id, widget, title, icon, on_filter, on_refresh)
        return True

    def set_sidebar_page_refreshing(self, page_id, busy: bool) -> None:
        """Report progress for this owner's sidebar page, even while it is hidden."""
        pages = getattr(getattr(self.window, 'sidebar', None), 'plugin_pages', None)
        if self._active and pages is not None:
            pages.set_refreshing((self.name, page_id), busy)

    def unregister_sidebar_page(self, page_id):
        self.cancel_sidebar_drag()
        pages = getattr(getattr(self.window, 'sidebar', None), 'plugin_pages', None)
        if pages is not None:
            pages.remove(self.name, page_id)

    def start_sidebar_drag(self, source, mime, pixmap, hotspot, global_pos, *, on_finished):
        """Use the follow-card drag visual for an in-app plugin card; False if busy/headless.

        on_finished runs once after drop/cancel and input release, while source is valid.
        The source retains MIME ownership until completion. No Windows OLE loop is entered.
        """
        if not self._active:
            raise RuntimeError('Plugin context is inactive')
        session = getattr(getattr(self.window, 'sidebar', None), 'drag_session', None)
        if session is None:
            return False
        return session.start(source, mime, pixmap, hotspot, global_pos,
                             plugin_owner=self.name, on_finished=on_finished)

    def cancel_sidebar_drag(self):
        session = getattr(getattr(self.window, 'sidebar', None), 'drag_session', None)
        if session is not None and session.plugin_owner == self.name:
            session.cancel()

    def show_workspace(self, widget, *, manages_content=False, pause_wall_playback=False,
                       supports_portrait=False) -> bool:
        """Show one embedded page, asking before turning a landscape-only page.

        An optional widget.workspace_room_action() returns (label, add_rooms)
        for follow-card activation and live notices, or None for wall placement.
        """
        if not self._active:
            raise RuntimeError('Plugin context is inactive')
        container = getattr(self.window, '_content', None)
        if container is None:
            return False
        from .workspace_pages import host_workspace, prepare_landscape
        pages = host_workspace(self.window, self._manager)
        if not supports_portrait and getattr(self.window, 'orientation', None) == 'portrait':
            if not prepare_landscape(self.window, pages, self.name, widget) or not self._active:
                return False
        return pages.show_page(self.name, widget, manages_content=manages_content,
                               pause_wall_playback=pause_wall_playback)

    @property
    def workspace_revision(self) -> int:
        """Compare before and after deferred work to avoid replacing a newer page."""
        pages = self._manager._workspace_pages
        return pages.revision if pages is not None else 0

    def collapse_workspace_follow(self) -> bool:
        """Collapse the host follow sidebar for the currently embedded plugin."""
        if not self._active:
            raise RuntimeError('Plugin context is inactive')
        pages = self._manager._workspace_pages
        if pages is None or pages.active is None or pages.active[0] != self.name:
            return False
        sidebar = getattr(self.window, 'sidebar', None)
        if sidebar is None:
            return False
        sidebar.set_collapsed(True, animate=False)
        return True

    def workspace_background_mask(self) -> int:
        """Return the effective host background-mask strength as a percentage."""
        controller = getattr(self.window, 'skin_controller', None)
        return controller.layer.mask if controller is not None else 0

    def workspace_background_image(self):
        """Return the current static workspace background as an independent Qt image."""
        from pathlib import Path
        from PySide6.QtGui import QImage
        from .skin_assets import IMAGES
        layer = getattr(getattr(self.window, 'skin_controller', None), 'layer', None)
        if layer is not None and layer.image is not None and Path(layer.path).suffix.lower() in IMAGES:
            return QImage(layer.image)
        return QImage()

    def settings_presentation(self) -> dict:
        """Read the host's settings window material and wheel preferences."""
        from .settings_focus import normalize_wheel_speed
        from .settings_material import normalize
        values = getattr(self.window, 'settings', {})
        presentation = normalize(values)
        presentation.pop('settings_card_layout')
        presentation['settings_wheel_speed'] = normalize_wheel_speed(values.get('settings_wheel_speed'))
        return presentation

    @property
    def workspace_background_changed(self):
        """Host signal for changes to the effective background, if available."""
        controller = getattr(self.window, 'skin_controller', None)
        return controller.changed if controller is not None else None

    def create_workspace_player(self, video_widget, *, live_rewind=False):
        """Create a native player for a plugin workspace video surface on the GUI thread."""
        if not self._active:
            raise RuntimeError('Plugin context is inactive')
        from .player import TilePlayer
        return TilePlayer(video_widget, parent=video_widget, live_rewind=live_rewind)

    def create_plugin_widget(self, plugin_id, capability, parent, **options):
        """Create an embedded widget provided by an enabled plugin on the GUI thread."""
        if not self._active:
            raise RuntimeError('Plugin context is inactive')
        for plugin in self._manager.plugins:
            if plugin.context.name == plugin_id:
                return plugin.create_embedded_widget(capability, parent, self, **options)
        return None

    def local_bili_account(self):
        """Return the verified profile and generation without login credentials."""
        if self._active and self.window is not None:
            return self.window.account_control.local_bili_account()
        return None

    def local_bili_avatars(self, generation):
        """GUI thread only. Return shared, copy-on-write snapshots without network or disk I/O."""
        from PySide6.QtGui import QPixmap
        account = self.local_bili_account()
        if not account or account['generation'] != generation:
            return None, {}
        _, _, profile = self.window.account_control.bili_display_profile(generation)
        rooms = {}
        for item in self.window.sidebar.items():
            room_id = str(item.room.get('room_id') or '')
            if item.room.get('platform', 'bilibili') != 'bilibili' or not room_id.isdecimal():
                continue
            face = item.thumb.face_pixmap()
            if face is not None and not face.isNull():
                rooms[room_id] = QPixmap(face)
        return QPixmap(profile) if profile is not None and not profile.isNull() else None, rooms

    def local_bili_rooms(self):
        """Snapshot of the local follow list and wall, without a network request."""
        from .local_interactions import room_snapshot
        return room_snapshot(self.window) if self._active and self.window is not None else []

    def register_local_interactions(self, callback):
        """Receive confirmed local actions on the GUI thread."""
        if self._active:
            self._local_activity = callback

    def credentials(self, platform) -> CredentialSnapshot | None:
        return self._manager.credentials(platform)

    def update_credentials(self, platform, changes, *, expected_generation) -> bool:
        return self._manager.update_credentials(platform, changes, expected_generation=expected_generation)

    def notify(self, message, *, rooms=(), kind='info', on_click=None) -> bool:
        """Queue a main-window notice; False means this owner/window is unavailable."""
        bridge = self._manager._notices
        return bridge.notify(self, message, rooms=rooms, kind=kind, on_click=on_click) if bridge else False

    def notify_card(self, message, *, title='', subtitle='', rooms=(), kind='info', actions=(),
                    key=None, position='top_left', duration_ms=None, banner=True, history=True,
                    max_visible=3, icon='', background_opacity=1.0, progress=None,
                    group=None, merge=False, on_close=None) -> bool:
        """Queue a native card. Actions are up to two (button text, no-argument callback) pairs."""
        bridge = self._manager._notices
        return bool(bridge and bridge.notify_card(
            self, message, title=title, subtitle=subtitle, rooms=rooms, kind=kind, actions=actions,
            key=key, position=position, duration_ms=duration_ms, banner=banner, history=history,
            max_visible=max_visible, icon=icon, background_opacity=background_opacity,
            progress=progress, group=group, merge=merge, on_close=on_close))

    def dismiss_notification(self, key=None, *, history=True, group=None) -> bool:
        """Withdraw one keyed card or all this plugin's cards, optionally leaving history intact."""
        bridge = self._manager._notices
        return bool(bridge and bridge.dismiss(self, key, history=history, group=group))

    def request_login(self, platform, *, reauthenticate=False) -> bool:
        """Open the host login flow on the GUI thread after the current callback."""
        bridge = self._manager._notices
        return bridge.request_login(self, platform, reauthenticate=reauthenticate) if bridge else False

    def open_platform_account(self, platform) -> bool:
        """Open the host settings for this platform's dedicated playback session."""
        if getattr(self.platform(platform), 'playback_account', None) is None:
            return False
        return self.request_login(platform)

    # ---- 取用 ----
    @property
    def recording(self):
        """Recording service v1; operations require an active GUI-thread context."""
        if self._recording is None:
            from .recording_service import RecordingService
            self._recording = RecordingService(self)
        return self._recording

    def set_recording_settings_managed(self, enabled):
        """Control editing ownership of the native recording preferences page."""
        self._manager.recording_settings_access.set_managed(self, enabled)

    def create_recording_preferences_editor(self, parent):
        """Create a host-bound recording editor for a plugin's own settings UI."""
        from .recording_preferences import PluginRecordingPreferencesEditor
        return PluginRecordingPreferencesEditor(self._manager.recording_settings_access, self, parent)

    @property
    def window(self):
        """主窗口。插件可以直接用它，但优先用下面这些稳定入口。"""
        return self._manager.window

    @property
    def manager(self) -> "PluginManager":
        return self._manager

    def live_translation_model_paths(self) -> dict[str, str]:
        """Return a fresh snapshot of local interpreter paths to the caption editor."""
        if not self._active or self.name != "ddcut_replay":
            return {}
        saved = self._manager.plugin_settings.get("live_translate")
        if not isinstance(saved, dict):
            return {}
        options = saved.get("options")
        paths = {"setup_directory": saved.get("setup_directory")}
        if isinstance(options, dict):
            for key in ("model_dir", "python", "local_model", "local_server"):
                paths[key] = options.get(key)
        return {key: value.strip() for key, value in paths.items()
                if isinstance(value, str) and value.strip() and "\x00" not in value}

    def setting(self, key: str, default=None):
        """读插件自己的配置项（存在 ``utils/config.json`` 的 ``plugins`` 段）。"""
        return ((self._manager.plugin_settings.get(self.name) or {})
                .get(key, default))

    def set_setting(self, key: str, value) -> None:
        """写插件自己的配置项并落盘。"""
        bucket = self._manager.plugin_settings.setdefault(self.name, {})
        bucket[key] = value
        self._manager.save_plugin_settings()

    def platform(self, kind: str) -> Platform | None:
        return self._manager.platforms.get(str(kind))

    def platform_replaced(self, kind: str) -> bool:
        """Installed replacement owns this kind, including when explicitly disabled."""
        return str(kind) in getattr(self._manager, '_platform_replacements', {}).get(self.name, ())

    def log(self, message: str) -> None:
        print(f"[插件 {self.name}] {message}", file=sys.stderr, flush=True)


class Plugin:
    """插件基类。所有钩子都是可选的，只需要覆盖自己关心的那几个。"""

    #: 显示名，缺省用目录名
    name = ""
    #: 一句话说明，插件列表里展示
    description = ""
    version = ""
    skin = None  # Optional declarative skin v1/v2; see docs/features/skins.md.

    def __init__(self) -> None:
        self.context: PluginContext | None = None

    # ---- 生命周期 ----
    def on_load(self, context: PluginContext) -> None:
        """插件被装载时调用。注册平台/菜单一般放这里。"""

    def on_unload(self) -> None:
        """程序退出时调用。要停线程、关文件就放这里。"""

    def on_event(self, event: str, payload: dict) -> None:
        """本体播报事件。只读，别在这里改 ``payload`` 里的对象。"""

    # ---- 界面 ----
    document_suffixes = ()  # Lowercase suffixes including the dot, e.g. ".ddcut".

    def open_document(self, path):
        """Open an existing file of a declared type in the current instance."""
        raise NotImplementedError

    # Optional hook for the shortcut on the host recording page while this plugin manages it.
    open_managed_recording_settings = None

    def create_embedded_widget(self, capability, parent, caller, **options):
        """Optionally supply a child widget to another plugin."""
        return None

    def recording_settings_view(self, parent, controls):
        """Optionally lay out the host-owned inputs in a replacement recording page."""
        return None

    def recording_settings(self, parent):
        """Optional recording-page widget, parent-owned; persist through plugin APIs.

        Called lazily in the host process, also for the isolated settings shell.
        Return None when no recording settings are available. Widgets must stop
        using plugin services on unload; the host owns their Qt lifetime.
        """
        return None

    def tile_actions(self, tile) -> list:
        """往这个格子的右键菜单加项。

        每一项是 ``(显示文字, 回调)``，可追加插件内唯一的稳定动作 ID。
        回调不带参数，被调用时可以从 ``tile.room`` 读这一路的房间信息。
        设置也会查询菜单项，实际操作应只在回调里执行。
        """
        return []
