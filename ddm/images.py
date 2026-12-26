"""图片（头像）异步下载与本地缓存。"""
import hashlib
import os
import re
import threading
from collections import OrderedDict
from concurrent.futures import Future
from urllib.parse import urlsplit

import requests
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QThread, QThreadPool, Qt, Signal
from PySide6.QtGui import QImage, QPixmap

from . import bili
from . import config as config_module
from . import image_cache

#: Installed builds use the user's data folder; portable builds keep adjacent data.
REPO = config_module.data_root()
CACHE_DIR = os.path.join(REPO, "cache", "avatars")

# Shared decoded images complement the persistent cache, including across rooms.
_EMOTICON_IMAGES = OrderedDict()
_EMOTICON_PENDING = {}
_EMOTICON_LOCK = threading.Lock()
_EMOTICON_BYTES = 0
_EMOTICON_CACHE_LIMIT = 16 * 1024 * 1024
_COVER_STORAGE_KEY = 'ddm_cover_storage_v1'
_AVATAR_STORAGE_KEY = 'ddm_avatar_storage_v1'
MAX_AVATAR_EDGE = 256


def _cache_path(url: str, subdir: str = "avatars") -> str:
    name = hashlib.md5(url.encode("utf-8")).hexdigest() + ".png"
    return os.path.join(REPO, "cache", subdir, name)


def _safe_name(name: str) -> str:
    """房间号可以带平台前缀（``douyin:123``），冒号这些不能进文件名。"""
    return re.sub(r"[^0-9A-Za-z_.-]", "_", str(name))


#: B 站图片 CDN 支持尺寸后缀，可卡片只有 206x116 —— 下原图纯属浪费。
#: 实测同一张关键帧：原图 52.8 KB，``@412w_232h.webp`` 只要 8.1 KB，还够 200% 缩放看。
#: 小了一个数量级，封面自然就快；留档下来的也是小图，不占用户磁盘。
CDN_SIZE = "@412w_232h.webp"
CDN_HOSTS = ("hdslb.com",)


def _cdn_url(url: str, size: str = "") -> str:
    """给 B 站图片 URL 挂上 CDN 缩放后缀；别的站、已经挂过、没给尺寸的都原样返回。"""
    if not url or not size or not any(host in url for host in CDN_HOSTS):
        return url
    head, sep, tail = url.partition("?")
    if "@" in head.rsplit("/", 1)[-1]:
        return url                              # 人家自带尺寸了，别叠加
    return f"{head}{size}{sep}{tail}"


def _cdn_size_for(subdir: str) -> str:
    """封面请求 CDN 小图；头像保持原 URL，在后台本地缩小。"""
    return CDN_SIZE if subdir == "covers" else ""


def room_cover_path(room_id: str) -> str:
    """这个房间「最后用过的封面」在缓存里的位置（按房间号，不按 URL）。"""
    return os.path.join(REPO, "cache", "covers", "room", _safe_name(room_id) + ".png")


def load_room_cover(room_id: str) -> QPixmap | None:
    """读「这个房间上次那张封面」；没有就 None。

    启动时状态还没拉、主播没开播时接口也不给封面 —— 但只要以前显示过一张，
    这里就能立刻把它拿回来，卡片不至于空着等网络。
    """
    path = room_cover_path(room_id)
    if not os.path.isfile(path):
        return None
    pixmap = QPixmap(path)
    return pixmap if not pixmap.isNull() else None


def room_banner_path(room_id: str) -> str:
    # Revalidate earlier images when the known preset catalogue changes.
    return os.path.join(REPO, 'cache', 'banners', 'personal-room-' + bili.SPACE_PRESET_BANNER_CACHE_KEY,
                        _safe_name(room_id) + '.png')


def room_banner_files() -> set[str] | None:
    """Only for one initial sidebar batch. Later additions read the current cache."""
    directory = os.path.dirname(room_banner_path(''))
    try:
        return {os.path.normcase(name) for name in os.listdir(directory)}
    except FileNotFoundError:
        return set()
    except OSError:
        return None


def prepare_room_banners(rooms):
    """Decode distant cached banners in one worker. The GUI never waits for it."""
    from .room_artwork import supports_banner
    files = room_banner_files()
    if files is None:
        return None
    plans = {}
    jobs = []
    for index, room in enumerate(rooms):
        if not supports_banner(room):
            continue
        key = str(room.get('room_id', ''))
        path = room_banner_path(key)
        if os.path.normcase(os.path.basename(path)) not in files:
            continue
        plans[key] = None
        if index >= 12:
            plans[key] = future = Future()
            jobs.append((path, future))

    def decode():
        for path, future in jobs:
            if future.set_running_or_notify_cancel():
                future.set_result(QImage(path))

    if jobs:
        QThreadPool.globalInstance().start(decode)
    return plans


def load_room_banner(room_id: str, *, files=None) -> QPixmap | None:
    path = room_banner_path(room_id)
    if files is not None:
        if os.path.normcase(os.path.basename(path)) not in files:
            return None
    elif not os.path.isfile(path):
        return None
    pixmap = QPixmap(path)
    return pixmap if not pixmap.isNull() else None


def load_cached_image(url: str, subdir: str) -> QPixmap | None:
    if not url:
        return None
    for candidate in (_cdn_url(url, _cdn_size_for(subdir)), url):
        pixmap = QPixmap(_cache_path(candidate, subdir))
        if not pixmap.isNull():
            return pixmap
    return None


def load_banner(room: dict, *, stamp=None) -> QPixmap | None:
    from .room_artwork import room_platform, supports_banner
    if not supports_banner(room):
        return None
    stamp = image_cache.ticket() if stamp is None else stamp
    url = room.get('banner_url') or ''
    if not url and room_platform(room) == 'bilibili' and room.get('uid'):
        url = bili.profile_banner(room['uid'])
    path = room_banner_path(str(room['room_id']))
    pixmap = load_pixmap(url, 'banners', cdn_size='@960w.webp', stamp=stamp) if url else None
    if pixmap is not None:
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.WriteOnly)
        pixmap.save(buffer, 'PNG')
        buffer.close()
        if not image_cache.store(REPO, 'banners', path, bytes(data), stamp):
            return None
    else:
        try:
            os.remove(path)
        except OSError:
            pass
    return pixmap


def room_avatar_path(room_id: str) -> str:
    """这个房间「最后用过的头像」在缓存里的位置（按房间号，不按 URL）。"""
    return os.path.join(REPO, "cache", "avatars", "room", _safe_name(room_id) + ".png")


def load_cached_avatar(url: str) -> QPixmap | None:
    """这张头像 URL 以前下过就直接读出来（不联网）。

    有了它，状态一刷到 ``face`` 就能立刻把头像摆上，不用等这一轮下载回来 ——
    下载慢或者干脆失败（CDN 抽风、图片防盗链变化）时，条目也不会一直空着。
    """
    if not url:
        return None
    path = _cache_path(url, "avatars")
    if not os.path.isfile(path):
        return None
    pixmap = QPixmap(path)
    return pixmap if not pixmap.isNull() else None


def load_cached_emoticon(url: str) -> QPixmap | None:
    """分类封面直接读取本地缓存，避免每次打开时由文字变成图标。"""
    pixmap = QPixmap(_cache_path(url, "emoticons"))
    return pixmap if not pixmap.isNull() else None


def load_room_avatar(room_id: str) -> QPixmap | None:
    """读「这个房间上次那张头像」；没有就 None。

    和封面同理，但头像更急：收起的关注栏**只有头像这一样东西**，启动后到状态
    拉回来（默认 1.2 秒）之前，没有这张图那一条就是空的。
    """
    path = room_avatar_path(room_id)
    if not os.path.isfile(path):
        return None
    pixmap = QPixmap(path)
    return pixmap if not pixmap.isNull() else None


def remember_room_avatar(room_id: str, url: str, stamp=None) -> bool:
    """把 URL 那张头像留一份到「按房间号」的位置，供下次启动时直接回填。"""
    source = _cache_path(url, "avatars") if room_id and url else ""
    if not source or not os.path.isfile(source):
        return False
    target = room_avatar_path(room_id)
    try:
        return _remember_image(room_id, url, 'avatars', source, target, stamp)
    except OSError:
        return False


def remember_room_cover(room_id: str, url: str, subdir: str = "covers", stamp=None) -> bool:
    """把 URL 那张封面留一份到「按房间号」的位置，供下次启动 / 未开播时用。"""
    if not room_id or not url:
        return False
    source = ""
    # 缩放版和原图都找一遍：万一 CDN 不认后缀、回退下载了原图，也得留得下档
    for candidate in (_cdn_url(url, _cdn_size_for(subdir)), url):
        path = _cache_path(candidate, subdir) if candidate else ""
        if path and os.path.isfile(path):
            source = path
            break
    if not source:
        return False
    target = room_cover_path(room_id)
    try:
        return _remember_image(room_id, url, subdir, source, target, stamp)
    except Exception:  # noqa: BLE001
        return False


def _image_candidates(url, kind):
    return list(dict.fromkeys(os.path.relpath(_cache_path(candidate, kind), REPO).replace('\\', '/')
                             for candidate in (_cdn_url(url, _cdn_size_for(kind)), url)))


def _remember_image(room_id, url, kind, source, target, stamp):
    if stamp is None:
        stamp = image_cache.ticket()
        image_cache.begin(REPO, kind, {str(room_id): _image_candidates(url, kind)}, stamp)
    return image_cache.remember(REPO, kind, room_id, source, target, stamp)


def _store_image(pixmap, path, kind, stamp, room=None):
    image = pixmap.toImage()
    image.setText(_COVER_STORAGE_KEY if kind == 'covers' else _AVATAR_STORAGE_KEY, '1')
    encoded = []
    for format, quality in (('PNG', -1), ('JPEG', 85)):
        if format == 'JPEG' and image.hasAlphaChannel():
            continue
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.WriteOnly)
        if image.save(buffer, format, quality):
            encoded.append(bytes(data))
    if not encoded:
        return False
    # Cache paths historically end in .png even for downloaded JPEG/WebP bytes.
    # Qt detects the encoded format; both PNG and JPEG retain our face metadata.
    return image_cache.store(REPO, kind, path, min(encoded, key=len), stamp, room=room)


def _prepare_avatar(pixmap):
    if max(pixmap.width(), pixmap.height()) > MAX_AVATAR_EDGE:
        return pixmap.scaled(MAX_AVATAR_EDGE, MAX_AVATAR_EDGE,
                             Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return pixmap


def _prepare_cached_avatar(pixmap):
    prepared = _prepare_avatar(pixmap)
    needs_write = prepared.cacheKey() != pixmap.cacheKey() or not pixmap.toImage().text(_AVATAR_STORAGE_KEY)
    return prepared, needs_write


def _compact_avatar(pixmap, path, stamp, room=None):
    prepared, needs_write = _prepare_cached_avatar(pixmap)
    if needs_write:
        _store_image(prepared, path, 'avatars', stamp, room)
    return prepared


def _load_one(url: str, subdir: str, stamp=None, room=None, *, image_type=QPixmap) -> QPixmap | QImage | None:
    """单个 URL 的「读缓存，没有就下载并缓存」。"""
    path = _cache_path(url, subdir)
    stamp = image_cache.ticket() if stamp is None else stamp
    if os.path.isfile(path):
        pixmap = image_type(path)
        if not pixmap.isNull():
            if subdir == 'avatars':
                return _compact_avatar(pixmap, path, stamp, room)
            return pixmap
    try:
        headers = dict(bili.HEADERS)
        host = urlsplit(url).hostname or ""
        if host == "msstatic.com" or host.endswith(".msstatic.com"):
            headers["Referer"] = "https://www.huya.com/"
        elif host == "douyucdn.cn" or host.endswith(".douyucdn.cn"):
            headers["Referer"] = "https://www.douyu.com/"
        elif any(host == domain or host.endswith("." + domain)
                 for domain in ("douyinpic.com", "byteimg.com", "ibytedtos.com", "douyincdn.com")):
            headers["Referer"] = "https://live.douyin.com/"
        elif host == "jtvnw.net" or host.endswith(".jtvnw.net"):
            headers["Referer"] = "https://www.twitch.tv/"
        elif any(host == domain or host.endswith("." + domain)
                 for domain in ("ytimg.com", "ggpht.com", "googleusercontent.com")):
            headers["Referer"] = "https://www.youtube.com/"
        response = requests.get(url, headers=headers, timeout=10)
        if response.status_code != 200 or not response.content:
            return None
        pixmap = image_type()
        if not pixmap.loadFromData(response.content) or pixmap.isNull():
            return None                    # 解不开就别写缓存，省得下次读到一个坏文件
        if subdir == 'avatars':
            pixmap = _prepare_avatar(pixmap)
            if not _store_image(pixmap, path, subdir, stamp, room):
                return None
        elif subdir in image_cache.CACHE_KINDS:
            if not image_cache.store(REPO, subdir, path, response.content, stamp, room=room):
                return None
        else:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(response.content)
        return pixmap
    except Exception:  # noqa: BLE001
        return None


def load_chat_image(url: str, subdir: str, *, stamp=None) -> QImage | None:
    """Decode chat artwork without creating a GUI pixmap on a pool thread."""
    if subdir == 'sc-avatars':
        return _load_one(url, subdir, stamp, image_type=QImage)
    assert subdir == "emoticons"
    global _EMOTICON_BYTES
    with _EMOTICON_LOCK:
        cached = _EMOTICON_IMAGES.get(url)
        if cached is not None:
            _EMOTICON_IMAGES.move_to_end(url)
            return cached
        pending = _EMOTICON_PENDING.get(url)
        owner = pending is None
        if owner:
            pending = _EMOTICON_PENDING[url] = Future()
    if not owner:
        return pending.result()
    decoded = None
    try:
        decoded = _load_one(url, subdir, stamp, image_type=QImage)
        if decoded is not None:
            size = decoded.sizeInBytes()
            if size <= _EMOTICON_CACHE_LIMIT:
                with _EMOTICON_LOCK:
                    _EMOTICON_IMAGES[url] = decoded
                    _EMOTICON_BYTES += size
                    while _EMOTICON_BYTES > _EMOTICON_CACHE_LIMIT or len(_EMOTICON_IMAGES) > 256:
                        _, evicted = _EMOTICON_IMAGES.popitem(last=False)
                        _EMOTICON_BYTES -= evicted.sizeInBytes()
        return decoded
    finally:
        with _EMOTICON_LOCK:
            _EMOTICON_PENDING.pop(url, None)
            pending.set_result(decoded)


def load_pixmap(url: str, subdir: str = "avatars",
                cdn_size: str | None = None, *, stamp=None, room=None) -> QPixmap | None:
    """先从本地缓存读，没有就下载并缓存。封面默认走 CDN 缩放，只有几 KB。

    ``subdir="covers"`` 自动套 :data:`CDN_SIZE`；显式传 ``cdn_size=""`` 可关掉。
    缩放版取不到（CDN 不认后缀，或本机缺 webp 解码插件）会自动退回原图 ——
    拿到哪张算哪张，不会因为抠尺寸把封面弄没。
    """
    if not url:
        return None
    if cdn_size is None:
        cdn_size = _cdn_size_for(subdir)
    candidates: list[str] = []
    for candidate in (_cdn_url(url, cdn_size), url):
        if candidate and candidate not in candidates:
            candidates.append(candidate)
    for candidate in candidates:
        if subdir == "emoticons":
            image = load_chat_image(candidate, subdir, stamp=stamp)
            pixmap = QPixmap.fromImage(image) if image is not None else None
        elif stamp is None:
            pixmap = _load_one(candidate, subdir)
        else:
            pixmap = _load_one(candidate, subdir, stamp, room)
        if pixmap is not None:
            return pixmap
    return None


def load_cover(url: str, *, stamp=None, room=None) -> QPixmap | None:
    from .cover_focus import prepare_cover
    stamp = image_cache.ticket() if stamp is None else stamp
    pixmap = load_pixmap(url, 'covers', stamp=stamp, room=room)
    if pixmap is None:
        return None
    prepared = prepare_cover(pixmap)
    if prepared.cacheKey() != pixmap.cacheKey() or not pixmap.toImage().text(_COVER_STORAGE_KEY):
        for candidate in (_cdn_url(url, _cdn_size_for('covers')), url):
            path = _cache_path(candidate, 'covers')
            if os.path.isfile(path):
                _store_image(prepared, path, 'covers', stamp, room)
                break
    return prepared


from .image_workers import (CachedCoverLoader, CachedAvatarLoader, AvatarLoader)
