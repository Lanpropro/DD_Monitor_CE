"""Room image requests and delivery; the host owns Qt workers and UI lifetimes."""


from collections import OrderedDict
import time

from PySide6.QtCore import QObject, QTimer, Slot
from PySide6.QtGui import QPixmap

from . import startup_timing


class RoomImages(QObject):
    _BATCH_SIZE = 12

    def __init__(self, host):
        super().__init__(host)
        self._pending = OrderedDict()
        self._waiting = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._flush_cache)
        self.host = host
        self._first_frame_jobs = {}

    def load_cached_covers(self, loader_type) -> None:
        """先把「上次那张封面」摆上（纯本地读文件，不联网、不等状态轮询）。

        启动时 ``build_rooms`` 只给占位条目、主播没开播时接口也不给封面；靠
        ``cache/covers/room/<房间号>.png`` 里留的那张，卡片一出来就有图。等状态
        刷新拿到真 URL，``load_room_avatars`` / ``_on_status_updated`` 会换成最新的。
        """
        self._load_cache(loader_type, 'cover')

    def load_cached_avatars(self, loader_type) -> None:
        """先把「上次那张头像」摆上（纯本地读文件，不联网、不等状态轮询）。

        头像比封面更等不得：收起的关注栏**整条只剩一个头像**（封面本来就不显示），
        而真实头像要等状态轮询（默认 1.2 秒）拿到 ``face`` 才开始下。这段空窗期
        以前就是一条空白 —— 现在先用 ``cache/avatars/room/<房间号>.png`` 顶住。
        """
        self._load_cache(loader_type, 'avatar')

    def _load_cache(self, loader_type, kind):
        host = self.host
        room_ids = [str(room.get("room_id")) for room in host.sidebar.rooms()
                    if room.get("room_id")]
        if not room_ids:
            return
        # 文件夹、排序和滚动会让首屏与关注顺序不同。只在主线程查询控件位置。
        sidebar = host.sidebar
        visible = {str(item.room.get('room_id')) for item in (*sidebar._items, *sidebar._smart_cards.values())
                   if not item.visibleRegion().isEmpty()}
        visible.update(rid for rid, avatar in sidebar._head_strip._avatars.items()
                       if not avatar.visibleRegion().isEmpty())
        room_ids.sort(key=lambda rid: rid not in visible)
        loader = loader_type(room_ids, host)
        if len(room_ids) > self._BATCH_SIZE:
            # Online replies can overtake disk reads as well as queued GUI work.
            self._waiting[kind] = set(room_ids)
            loader.finished.connect(self._cache_finished)
            loader.loaded.connect(self._cached_avatar if kind == 'avatar' else self._cached_cover)
        else:
            loader.loaded.connect(host._on_room_avatar if kind == 'avatar' else host._on_room_cover)
        loader.finished.connect(loader.deleteLater)
        if kind == 'avatar':
            host._avatar_cache_loader = loader
        else:
            host._cover_cache_loader = loader
        loader.start()

    @Slot()
    def _cache_finished(self):
        worker = self.sender()
        for kind in ('cover', 'avatar'):
            if worker is getattr(self.host, f'_{kind}_cache_loader', None):
                self._waiting.pop(kind, None)

    @Slot(str, QPixmap)
    def _cached_cover(self, room_id, pixmap):
        self._enqueue('cover', room_id, pixmap)

    @Slot(str, QPixmap)
    def _cached_avatar(self, room_id, pixmap):
        self._enqueue('avatar', room_id, pixmap)

    def _enqueue(self, kind, room_id, pixmap):
        if self.host._closing or room_id not in self._waiting.get(kind, ()):
            return
        self._waiting[kind].discard(room_id)
        self._pending[kind, room_id] = pixmap
        if not self._timer.isActive():
            self._timer.start(1)

    def _supersede(self, kind, room_id):
        if kind in self._waiting:
            self._waiting[kind].discard(room_id)
        self._pending.pop((kind, room_id), None)

    def _flush_cache(self):
        with startup_timing.step('cache_batch'):
            self._deliver_batch()

    def _deliver_batch(self):
        # Resolve current cards once per turn. Never keep widget references across turns.
        host = self.host
        if host._closing:
            self._pending.clear()
            return
        deadline = time.perf_counter() + .004
        cards = {str(item.room.get('room_id')): item for item in reversed(host.sidebar._items)}
        avatars = set()
        for _ in range(self._BATCH_SIZE):
            if not self._pending or host._closing:
                break
            (kind, room_id), pixmap = self._pending.popitem(last=False)
            item = cards.get(room_id)
            if kind == 'avatar':
                self._deliver_avatar(room_id, pixmap, item)
                if item is not None:
                    avatars.add(room_id)
            else:
                self._deliver_cover(room_id, pixmap, item)
            if time.perf_counter() >= deadline:
                break
        if avatars:
            host.wall.pane_danmaku.refresh_sources(avatar_rooms=avatars)
        if self._pending:
            # On a busy startup let queued input and paints run between batches.
            self._timer.start(12 if time.perf_counter() >= deadline else 1)

    def load_room_avatars(self) -> None:
        """把关注列表里的主播头像和封面缩略图换成真实的。"""
        host = self.host
        rooms = host.sidebar.rooms()
        faces = {str(room.get("room_id")): room.get("face")
                 for room in rooms if room.get("face")}
        covers = {str(room.get("room_id")): room.get("cover_url")
                  for room in rooms if room.get("cover_url")}
        # AvatarLoader already reads the URL cache before trying the network.
        # Keep that file I/O and decoding off the GUI thread during startup.
        host._room_avatar_loader = host._start_avatar_loader(faces, host._on_room_avatar)
        host._cover_loader = host._start_avatar_loader(covers, host._on_room_cover,
                                                       subdir="covers")
        host._load_room_banners(rooms)

    def load_avatars_for(self, rooms: list) -> None:
        """刚加进来的房间立刻取头像和封面，不用等下一轮状态刷新。"""
        host = self.host
        faces = {str(room.get("room_id")): room.get("face")
                 for room in rooms if room.get("face")}
        covers = {str(room.get("room_id")): room.get("cover_url")
                  for room in rooms if room.get("cover_url")}
        host._start_avatar_loader(faces, host._on_room_avatar)
        host._start_avatar_loader(covers, host._on_room_cover, subdir="covers")
        host._load_room_banners(rooms)

    def capture_first_frame(self, room, player):
        """Save the first available playback frame to the usual room cover cache."""
        from pathlib import Path
        from .images import room_cover_path
        from .image_workers import FirstFrameCover

        host = self.host
        room_id = str(room['room_id'])
        if (host._closing or room_id in self._first_frame_jobs
                or not any(str(entry['room_id']) == room_id for entry in host.sidebar.rooms())
                or Path(room_cover_path(room_id)).is_file()):
            return
        frame = player.request_video_frame()
        if frame is None:
            return
        job = FirstFrameCover(room_id, frame, host)
        job.loaded.connect(host._on_room_cover)
        job.finished.connect(lambda: self._first_frame_jobs.pop(room_id, None))
        job.finished.connect(job.deleteLater)
        self._first_frame_jobs[room_id] = job
        host._avatar_loaders = [worker for worker in host._avatar_loaders if host._loader_running(worker)]
        host._avatar_loaders.append(job)
        job.start()

    def load_banners(self, rooms):
        host = self.host
        from .room_artwork import supports_banner
        requested = getattr(host, '_banner_requested', set())
        host._banner_requested = requested
        items = {}
        for room in rooms:
            identity = room.get('banner_url') or room.get('uid')
            key = (str(room.get('room_id', '')), str(identity))
            if identity and supports_banner(room) and key not in requested:
                requested.add(key)
                items[key[0]] = dict(room)
        if items:
            host._start_avatar_loader(items, host._on_room_banner, subdir='banners')

    def apply_banner(self, room_id, pixmap):
        host = self.host
        host._on_room_artwork(room_id, pixmap, 'banners')

    def apply_artwork(self, room_id, pixmap, kind):
        host = self.host
        for notice in getattr(host, '_notices', []):
            if hasattr(notice, 'set_room_artwork'):
                notice.set_room_artwork(room_id, pixmap, kind)
        center = host.sidebar.notification_button.center
        for row in center.rows.values():
            row.set_room_artwork(room_id, pixmap, kind)
        if kind == 'banners':
            for item in host.sidebar._items:
                if str(item.room.get('room_id')) == str(room_id):
                    item.thumb.set_banner(pixmap)

    def start_loader(self, items: dict, slot, loader_type, subdir: str = "avatars"):
        """统一的头像下载：线程都留个引用，关窗时好等它们收尾。"""
        host = self.host
        if not items:
            return None
        loader = loader_type(items, host, subdir=subdir)
        loader.loaded.connect(slot)
        loader.finished.connect(loader.deleteLater)
        host._avatar_loaders = [item for item in host._avatar_loaders
                                if host._loader_running(item)]
        host._avatar_loaders.append(loader)
        loader.start()
        return loader

    def _card(self, room_id):
        return next((item for item in self.host.sidebar._items
                     if str(item.room.get('room_id')) == room_id), None)

    def apply_avatar(self, room_id: str, pixmap) -> None:
        self._supersede('avatar', str(room_id))
        item = self._card(str(room_id))
        self._deliver_avatar(room_id, pixmap, item)
        if item is not None:
            self.host.wall.pane_danmaku.refresh_sources(avatar_rooms={str(room_id)})

    def _deliver_avatar(self, room_id, pixmap, item):
        host = self.host
        host.sidebar.navigation.monitor_menu.panel.set_room_avatar(room_id, pixmap)
        tray = getattr(host, '_tray', None)
        if tray is not None and tray.monitor_panel is not None:
            tray.monitor_panel.set_room_avatar(room_id, pixmap)
        for notice in getattr(host, '_notices', []):
            if hasattr(notice, 'set_room_avatar'):
                notice.set_room_avatar(room_id, pixmap)
        if item is not None:
            avatar = item.set_room_avatar(pixmap)
            # 竖屏顶部横栏的头像排用的是同一张图（那边不走 NavItem）
            host.sidebar.set_room_face(room_id, avatar)

    def apply_cover(self, room_id: str, pixmap) -> None:
        self._supersede('cover', str(room_id))
        self._deliver_cover(room_id, pixmap, self._card(str(room_id)))

    def _deliver_cover(self, room_id, pixmap, item):
        self.host._on_room_artwork(room_id, pixmap, 'covers')
        if item is not None:
            item.thumb.set_cover(pixmap)
