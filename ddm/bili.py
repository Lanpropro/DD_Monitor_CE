"""B 站直播接口：房间信息与播放地址。

取流优先走 app-room，尝试同通道备用 CDN，并在所有 App 通道失败后退回 web。
保留接口提供的 HTTP/HTTPS 地址，探测与播放使用相同请求头。
"""
from collections.abc import Iterator
import hashlib
import inspect
import json
import logging
from pathlib import Path
import sys
import threading
import time
import urllib.parse

import requests
from PySide6.QtCore import QThread, Signal

from . import bili_room_cache
from .bili_follow import BATCH_SIZE
from .bili_request_policy import RequestPaused, policy, request_json

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Referer": "https://live.bilibili.com/"}

# app-room 接口给出的流地址是给 Android 客户端的：CDN 只认 App UA，
# 而且**不能带 Referer**（带 live.bilibili.com 的 Referer 一律 403）。
APP_UA = ("Mozilla/5.0 BiliDroid/6.25.0 (bbcallen@gmail.com) os/android model/MuMu "
          "mobi_app/android build/6250300 channel/bili innerVer/6250300 osVer/6.0.1 network/2")
STREAM_APP = {"User-Agent": APP_UA}
STREAM_WEB = {"User-Agent": UA, "Referer": "https://live.bilibili.com/"}

# 未登录时接口固定返回 250（超清 720P），其余档位需要登录 cookie，
# 这里先把档位留着，等接入登录后再启用。
QUALITY_CHOICES = [("原画", 10000), ("蓝光", 400), ("超清 720P", 250), ("流畅", 80)]

#: 直播流编码方式：设置值 -> (界面文案, app-room 接口的 codec 参数)。
#: H.264 优先 FLV，HEVC / AV1 使用可稳定解析的 fMP4 HLS 通道。
BILI_CODECS = (
    ("avc", "H.264 / AVC（默认，兼容性最好）", 0),
    ("hevc", "HEVC / H.265（同画质省约一半码率）", 1),
    ("av1", "AV1（仅B站）", 2),
)

#: 设置值 -> 接口 codec 参数。
CODEC_PARAM = {value: param for value, _label, param in BILI_CODECS}

HLS_ONLY_CODECS = ("hevc", "av1")

#: 通道名保留容器及实际编码信息，供播放状态和录像使用。
HLS_SUFFIX = "-hls"
BILI_PROFILES = {"app": ("avc", False), "web": ("avc", False),
                 "app-hls": ("", True), "web-hls": ("", True)}
BILI_PROFILES.update({f"{source}-hls-{codec}": (codec, True)
                      for source in ("app", "web") for codec in CODEC_PARAM})


def is_hls_profile(profile: str) -> bool:
    """只匹配已约定的 B 站通道；插件通道由播放器的平台分支处理。"""
    return BILI_PROFILES.get(str(profile or "").lower(), ("", False))[1]


def codec_from_profile(profile: str) -> str:
    """通道名 -> 这一路流的视频编码（avc / hevc / av1）。

    取流结果只带通道名（``resolved`` 信号的参数个数被很多地方依赖，不能再加一个
    编码），编码就从名字里读：``app`` / ``web`` 是 FLV 直连，只有 H.264；
    ``app-hls-hevc`` / ``app-hls-av1`` 这类 HLS 通道把编码写在名字里。名字里
    查不到编码（没写编码的 HLS 通道、平台插件的 huya / twitch…）返回空串，
    表示「不知道编码，按原来的容器走」。
    """
    return BILI_PROFILES.get(str(profile or "").lower(), ("", False))[0]

# 登录后的 SESSDATA，带上它才能解锁原画、拉取关注列表
SESSION_DATA = ""
BILI_JCT = ""
BUVID3 = ""
_COOKIE_LOCK = threading.RLock()
_BUVID3_LOCK = threading.Lock()
_LOGIN_REVISION = 0
_FOLLOW_IMPORT = threading.Lock()
_FOLLOW_SELECTION_WAITING = threading.Event()
_UID_CACHE: dict = {"uid": None}
_WBI_CACHE: dict = {"key": "", "expires": 0.0}
_WBI_KEY_INDEX = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
]


def set_sessdata(value: str) -> None:
    global SESSION_DATA, BILI_JCT, _LOGIN_REVISION
    with _COOKIE_LOCK:
        if not value or value != SESSION_DATA:
            _LOGIN_REVISION += 1
            policy.forget_voucher()
            BILI_JCT = ""            # CSRF 属于账号，不能跟到另一个会话。
        SESSION_DATA = value or ""
        _UID_CACHE["uid"] = None


def set_login_cookies(sessdata: str, bili_jct: str = "", buvid3: str | None = None) -> None:
    """原子更新登录态；未提供设备 Cookie 时保留本机已有浏览器身份。"""
    global BILI_JCT, BUVID3
    with _COOKIE_LOCK:
        set_sessdata(sessdata)
        BILI_JCT = (bili_jct or "") if SESSION_DATA else ""
        if buvid3 is not None:
            BUVID3 = buvid3 if isinstance(buvid3, str) else ""


def _cookies() -> dict:
    with _COOKIE_LOCK:
        cookies = {"buvid3": BUVID3} if BUVID3 else {}
        if SESSION_DATA:
            cookies["SESSDATA"] = SESSION_DATA
            if BILI_JCT:
                cookies["bili_jct"] = BILI_JCT
        return cookies


def ensure_buvid3() -> str:
    """后台按需补齐设备身份，多直播间共用一次请求；不在此处写配置。"""
    global BUVID3
    with _BUVID3_LOCK:
        cached = _cookies().get("buvid3")
        if cached:
            return cached
        payload = request_json("account", requests.get, "https://api.bilibili.com/x/frontend/finger/spi",
                               headers=HEADERS, timeout=10)
        data = payload.get("data") if isinstance(payload, dict) else None
        value = data.get("b_3") if isinstance(data, dict) else None
        if not isinstance(payload, dict) or payload.get("code") != 0 or not isinstance(value, str) or not value.strip():
            raise ValueError("无法取得 B 站浏览器标识")
        with _COOKIE_LOCK:
            # 获取期间可能已完成登录，优先保留登录页采集的浏览器身份。
            if not BUVID3:
                BUVID3 = value.strip()
            return BUVID3


def remember_buvid3(value: str) -> str:
    """Fill a missing device identity without replacing a later login's value."""
    global BUVID3
    if not isinstance(value, str) or not value.strip():
        raise ValueError('设备 Cookie 不能为空')
    with _COOKIE_LOCK:
        if not BUVID3:
            BUVID3 = value.strip()
        return BUVID3


def _room_live(info: dict) -> bool | None:
    """仅明确的未开播或轮播状态可以结束当前直播。"""
    status = info.get("live_status") if isinstance(info, dict) else None
    return status == 1 if type(status) is int and status in (0, 1, 2) else None


def room_info(room_id: str) -> dict | None:
    """房间基础信息（直播状态、标题、主播、封面）。"""
    room_id = _resolve_room_id(room_id)
    try:
        payload = request_json("rooms", requests.get,
            "https://api.live.bilibili.com/xlive/web-room/v1/index/getRoomBaseInfo",
            params={"req_biz": "web_room_componet", "room_ids": room_id},
            headers=HEADERS, cookies=_cookies(), timeout=10)
        info = payload["data"]["by_room_ids"][str(room_id)]
    except RequestPaused:
        raise
    except Exception:  # noqa: BLE001
        return None
    live = _room_live(info)
    if live is None:
        return None
    online = info.get("online")
    viewers = ""
    if live and isinstance(online, int) and online > 0:
        viewers = f"{online / 10000:.1f}万" if online >= 10000 else str(online)
    result = {
        "room_id": str(room_id),
        "uid": info.get("uid") or 0,
        "uname": info.get("uname") or f"房间 {room_id}",
        "title": info.get("title") or "",
        "live": live,
        "viewers": viewers,
        "face": info.get("face") or "",
        "live_start_ts": _parse_live_time(info.get("live_time")),
        "last_live_ts": _parse_live_time(info.get("last_live_time")),
        "cover_url": (info.get("keyframe") if live else info.get("cover")) or info.get("cover") or "",
    }
    # 同一个坑：getRoomBaseInfo 不给 face，得拿 uid 去另一个接口补
    try:
        uid = int(info.get("uid") or 0)
    except (TypeError, ValueError):
        uid = 0
    if uid:
        bili_room_cache.room_base.put(str(room_id), (uid, online or 0))
        _fill_faces({str(room_id): result}, {str(room_id): uid})
    return result


def _parse_live_time(text) -> int:
    """把直播开始时间转成时间戳，用来算直播时长。

    有的接口给 "2026-09-15 01:23:45"，有的给 Unix 秒数；两种都收。
    """
    try:
        if text is None:
            return 0
        if isinstance(text, (int, float)):
            return int(text)
        text = str(text).strip()
        if text.isdigit():
            return int(text)
        return int(time.mktime(time.strptime(text, "%Y-%m-%d %H:%M:%S")))
    except Exception:  # noqa: BLE001
        return 0


def my_account() -> dict | None:
    """当前登录账号的信息（昵称、头像）。"""
    try:
        payload = request_json("account", requests.get, "https://api.bilibili.com/x/web-interface/nav",
                                headers=HEADERS, cookies=_cookies(), timeout=10)
        data = payload.get("data") or {}
    except Exception:  # noqa: BLE001
        return None
    if not data.get("isLogin"):
        return None
    return {"uid": data.get("mid"), "uname": data.get("uname") or "",
            "face": data.get("face") or ""}


def _resolve_room_id(room_id: str, *, timeout=10) -> str:
    """短号（如 213）先换成真实房间号，getRoomBaseInfo 不认短号。"""
    return _resolve_room_identity(room_id, timeout=timeout)[0]


def _resolve_room_identity(room_id: str, *, timeout=10):
    room_id = str(room_id).strip()
    if not room_id.isdigit():
        return room_id, 0
    try:
        room = _room_init(room_id, timeout=timeout)
        return str(room.get('room_id') or room_id), room.get('uid') or 0
    except RequestPaused:
        raise
    except Exception:  # noqa: BLE001
        return room_id, 0


def _room_init(room_id: str, *, timeout=10) -> dict:
    payload = request_json("rooms", requests.get,
        "https://api.live.bilibili.com/room/v1/Room/room_init",
        params={"id": room_id}, headers=HEADERS, cookies=_cookies(), timeout=timeout)
    return payload.get("data") or {}


def room_is_portrait(room_id: str) -> bool | None:
    try:
        info = _room_init(room_id, timeout=2)
        portrait = info.get("is_portrait")
    except (requests.RequestException, AttributeError, ValueError):
        return None
    return portrait if info.get("live_status") == 1 and isinstance(portrait, bool) else None


def _wbi_key() -> str:
    """从 nav 接口取 WBI 混淆密钥，并缓存到当前进程。"""
    now = time.time()
    if _WBI_CACHE["key"] and now < _WBI_CACHE["expires"]:
        return str(_WBI_CACHE["key"])
    try:
        payload = request_json("account", requests.get, "https://api.bilibili.com/x/web-interface/nav",
                               headers=HEADERS, cookies=_cookies(), timeout=10)
        wbi_img = (payload.get("data") or {}).get("wbi_img") or {}
        img_key = str(wbi_img.get("img_url") or "").rsplit("/", 1)[-1].split(".", 1)[0]
        sub_key = str(wbi_img.get("sub_url") or "").rsplit("/", 1)[-1].split(".", 1)[0]
        source = img_key + sub_key
        key = "".join(source[index] for index in _WBI_KEY_INDEX if index < len(source))
    except RequestPaused:
        raise
    except Exception:  # noqa: BLE001
        return ""
    if key:
        _WBI_CACHE.update(key=key, expires=now + 11 * 60 * 60)
    return key


def _wbi_signed_params(params: dict, key: str) -> dict:
    """给 getDanmuInfo 参数加 wts / w_rid。"""
    signed = {**params, "wts": str(int(time.time()))}
    cleaned = {
        name: "".join(ch for ch in str(signed[name]) if ch not in "!'()*")
        for name in sorted(signed)
    }
    query = urllib.parse.urlencode(cleaned)
    return {**signed, "w_rid": hashlib.md5((query + key).encode("utf-8")).hexdigest()}


# Classic preset IDs from Fresh Space; the catalogue below also covers seasonal/other images.
# https://s1.hdslb.com/bfs/static/shanks/fresh-space/assets/index-c5b07bd7.js
_SPACE_PRESET_BANNER_IDS = frozenset((1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13, 14, 15, 19))
_SPACE_PRESET_BANNER_PATHS = frozenset(
    item['path'] for group in json.loads(
        (Path(__file__).parent / 'assets/bilibili-space-presets.json').read_text(encoding='utf-8')
    )['categories'].values() for item in group)
SPACE_PRESET_BANNER_CACHE_KEY = hashlib.sha256(
    '\n'.join(sorted(_SPACE_PRESET_BANNER_PATHS)).encode('utf-8')).hexdigest()[:12]


def profile_banner(uid: int) -> str:
    """个人空间头图；失败时通知继续使用直播封面。仅在图片工作线程调用。"""
    try:
        key = _wbi_key()
        if not key:
            return ''
        payload = request_json("profile", requests.get, 'https://api.bilibili.com/x/space/wbi/acc/info',
                               params=_wbi_signed_params({'mid': uid}, key),
                               headers=HEADERS, cookies=_cookies(), timeout=10)
        if payload.get('code') != 0:
            return ''
        data = payload.get('data') or {}
        photo = data.get('top_photo_v2') or {}
        if photo.get('sid') in _SPACE_PRESET_BANNER_IDS:
            return ''
        url = str(photo.get('l_200h_img') or photo.get('l_img') or data.get('top_photo') or '')
        path = '/' + urllib.parse.urlsplit(url).path.split('@', 1)[0].lstrip('/')
        if path in _SPACE_PRESET_BANNER_PATHS:
            return ''
        filename = path.rsplit('/', 1)[-1]
        # These are the current activity header and the legacy default space header.
        if filename in ('1sz3p8w2Sk.png', 'cb1c3ef50e22b6096fde67febe863494caefebad.png'):
            return ''
        if url.startswith('//'):
            return 'https:' + url
        if url.startswith('bfs/'):
            return 'https://i0.hdslb.com/' + url
        return url
    except (requests.RequestException, ValueError):
        return ''


def danmaku_conf(room_id: str, *, cookies: dict | None = None, user_agent: str = UA, include_owner=False):
    """弹幕连接要用的东西：(真实房间号, token, 服务器列表)。

    include_owner 开启时在末尾附加主播 UID，未取得时为 0。
    同一房间、会话和请求头只并行查询一次，接口拒绝时保留冷却。
    """
    cookies = dict(_cookies() if cookies is None else cookies)
    key = (str(room_id).strip(), user_agent, tuple(sorted(cookies.items())))

    def lookup():
        with policy.prepare("danmaku"):
            return _lookup_danmaku_conf(room_id, cookies, user_agent)

    configuration = policy.share(key, lookup)
    return configuration if include_owner else configuration[:3]


def _lookup_danmaku_conf(room_id, cookies, user_agent):
    real_id, owner = _resolve_room_identity(room_id)
    if not cookies.get("buvid3"):
        cookies["buvid3"] = ensure_buvid3()
    headers = {**HEADERS, "User-Agent": user_agent}
    data = {}
    key = _wbi_key()
    if key:
        try:
            payload = request_json("danmaku", requests.get,
                "https://api.live.bilibili.com/xlive/web-room/v1/index/getDanmuInfo",
                params=_wbi_signed_params({"id": real_id, "type": 0}, key),
                headers=headers, cookies=cookies, timeout=10)
            if payload.get("code") == 0:
                data = payload.get("data") or {}
        except RequestPaused:
            raise
        except Exception:  # noqa: BLE001
            data = {}
    if not data.get("host_list"):
        try:
            payload = request_json("danmaku", requests.get,
                "https://api.live.bilibili.com/room/v1/Danmu/getConf",
                params={"room_id": real_id, "platform": "pc", "player": "web"},
                headers=headers, cookies=cookies, timeout=10)
            data = payload.get("data") or {}
        except RequestPaused:
            raise
        except Exception:  # noqa: BLE001
            data = {}
    hosts = []
    seen_hosts = set()
    for host in data.get("host_list") or data.get("host_server_list") or []:
        key = (host.get("host"), host.get("wss_port"))
        if not all(key) or key in seen_hosts:
            continue
        seen_hosts.add(key)
        hosts.append(host)
    real = data.get("room_id") or real_id
    return int(real) if str(real).isdigit() else 0, data.get('token') or '', hosts, owner


def _stream_prefix(data: bytes) -> bool:
    """CDN 校验页也会返回 200，只接受已知的直播容器或播放列表。"""
    if data.startswith((b"FLV", b"ID3", b"\x1a\x45\xdf\xa3")):
        return True
    if data.removeprefix(b"\xef\xbb\xbf").lstrip().startswith(b"#EXTM3U"):
        return True
    if data[4:8] in (b"ftyp", b"styp"):
        return True
    # MPEG-TS: check the clear packet header as well as the sync byte ('G').
    return (len(data) >= 4 and data[0] == 0x47 and (data[1] & 0x80) == 0
            and (data[3] & 0xc0) == 0 and (data[3] & 0x30) != 0)


def _fetchable(url: str, headers: dict) -> bool | None:
    """探测 CDN；仅 404/410 返回 None，区分地址已失效和其他连接失败。"""
    try:
        with policy.slot("live-cdn"):
            response = requests.get(url, headers=headers, stream=True, timeout=8)
            try:
                policy.inspect("live-cdn", response.status_code, getattr(response, "headers", None))
                if response.status_code in (404, 410):
                    return None
                if response.status_code != 200:
                    return False
                prefix = b""
                for chunk in response.iter_content(16):
                    prefix += chunk[:16 - len(prefix)]
                    # Reject error pages and GIF placeholders before requesting another chunk.
                    if prefix.lstrip().startswith((b"<", b"{", b"[", b"GIF")):
                        return False
                    if _stream_prefix(prefix):
                        return True
                    if len(prefix) >= 16:
                        break
                return False
            finally:
                response.close()
    except RequestPaused:
        raise
    except Exception:  # noqa: BLE001
        return False


def _app_protocol(codec: str) -> str:
    """这种编码在 app-room 接口里的首选通道。

    H.264 首选 ``http_stream``（FLV），也支持仅提供 HLS 的房间；
    HEVC / AV1 使用 ``http_hls``（fMP4 分片），由 libmpv 原生播放。
    """
    return "http_hls" if codec in HLS_ONLY_CODECS else "http_stream"


def _app_streams(play: dict, codec: str):
    protocols = ("http_stream", "http_hls") if codec == "avc" else (_app_protocol(codec),)
    return (stream for protocol in protocols for stream in play.get("stream") or []
            if stream.get("protocol_name") == protocol)


def _app_codec_entry(stream: dict, codec: str) -> dict | None:
    """从一条 stream 里挑出 ``codec`` 对应的那条 codec 条目。

    同一条通道可能同时列出几种编码；接口没给 ``codec_name`` 时（老响应）沿用
    第一条，H.264 的老行为不变。明确给的是别的编码时返回 None：宁可报错，也
    不能把 H.264 的地址当成 HEVC / AV1 交出去。
    """
    entries = [entry for fmt in stream.get("format") or []
               for entry in fmt.get("codec") or []]
    if not entries:
        return None
    for entry in entries:
        if entry.get("codec_name") == codec:
            return entry
    if codec != "avc":
        return None                   # HEVC / AV1 认不到同名条目就报错，不将就
    return next((entry for entry in entries if not entry.get("codec_name")), None)


def _web_play_urls(room_id: str, quality: int, codec: str = "avc") -> Iterator[tuple[list[str], int, str]]:
    """web 端接口：未登录固定 720P，登录后按 qn 给。

    ``codec`` 只为和 app-room 那边的签名对齐：这个老接口**只有 H.264**，
    HEVC / AV1 不会走到这里（见 :func:`play_url`）。
    """
    data = request_json("streams", requests.get,
        "https://api.live.bilibili.com/room/v1/Room/playUrl",
        params={"cid": room_id, "platform": "web", "qn": quality},
        headers=HEADERS, cookies=_cookies(), timeout=10)
    if data.get("code") != 0:
        raise RuntimeError(f"接口返回 code={data.get('code')} {data.get('message')}")
    payload = data["data"]
    stream = payload["durl"][0]
    urls = [stream["url"], *(stream.get("backup_url") or [])]
    current = int(payload.get("current_qn") or 0)
    yield list(dict.fromkeys(urls)), current, "web"


def _app_play_info(room_id: str, quality: int, codec: str = "avc") -> dict:
    """app-room 的取流信息，包含实际可用档位和流地址。"""
    params = {
        "appkey": "iVGUTjsxvpLeuDCf", "build": 6250300, "c_locale": "zh_CN",
        "channel": "bili", "codec": CODEC_PARAM.get(codec, 0),
        "device": "android", "device_name": "MuMu",
        "dolby": 1, "format": "0,2", "free_type": 0, "http": 1, "mask": 0,
        "mobi_app": "android", "network": "wifi", "no_playurl": 0, "only_audio": 0,
        "only_video": 0, "platform": "android", "play_type": 0, "protocol": "0,1",
        "qn": quality, "room_id": room_id, "s_locale": "zh_CN",
        "statistics": '{"appId":1,"platform":3,"version":"6.25.0","abtest":""}',
        "ts": int(time.time()),
    }
    data = request_json("streams", requests.get,
        "https://api.live.bilibili.com/xlive/app-room/v2/index/getRoomPlayInfo",
        params=params, headers=HEADERS, cookies=_cookies(), timeout=10)
    if data.get("code", 0) != 0:
        raise RuntimeError(f"接口返回 code={data.get('code')} {data.get('message')}")
    return ((data.get("data") or {}).get("playurl_info") or {}).get("playurl") or {}


def _app_profile(codec: str) -> str:
    """这种编码走 app-room 时首选的通道名。

    后缀记录 HLS 容器及实际编码，播放器直接交给 libmpv。
    """
    return f"app{HLS_SUFFIX}-{codec}" if codec in HLS_ONLY_CODECS else "app"


class CodecUnavailable(RuntimeError):
    pass


def _app_play_urls(room_id: str, quality: int, codec: str = "avc") -> Iterator[tuple[list[str], int, str]]:
    """app-room 接口：尊重 qn（登录后能拿到原画）。

    H.264 按 FLV、HLS 的顺序逐组返回 CDN 地址、实际画质和通道名。
    所有地址来自同一次接口响应，由 libmpv 直接读取。
    """
    found = False
    for stream in _app_streams(_app_play_info(room_id, quality, codec), codec):
        entry = _app_codec_entry(stream, codec)
        if entry is None:
            continue
        urls = [info["host"] + entry["base_url"] + info["extra"]
                for info in entry.get("url_info") or []]
        if urls:
            found = True
            profile = (f"app-hls-{codec}" if stream.get("protocol_name") == "http_hls"
                       else _app_profile(codec))
            yield list(dict.fromkeys(urls)), int(entry.get("current_qn") or 0), profile
    if not found:
        error = CodecUnavailable if codec in HLS_ONLY_CODECS else RuntimeError
        raise error(f"app-room 接口没有返回 {_app_protocol(codec)} 地址（{codec}）")


class Cancelled(Exception):
    """这次取流已经被调用方作废（鼠标早就移开了、格子被停掉了）。

    只用它做「安静收尾」的信号，不当成失败上报 —— 见 StreamResolver.cancel()。
    """


class PlaySourcesUnavailable(RuntimeError):
    """All enabled Bilibili playback routes failed."""


class PlaySourcesGone(PlaySourcesUnavailable):
    """Every candidate returned HTTP 404 or 410, without other lookup errors."""


def guard_viewing_message(room_id: str, *, cancelled=None) -> str:
    """Confirm guard-only viewing using the official browser's access check."""
    cookies = _cookies()
    params = {"room_id": room_id, "platform": "pc"}

    def lookup(path):
        response = requests.get(f"https://api.live.bilibili.com{path}", params=params,
                                headers=HEADERS, cookies=cookies, timeout=3)
        response.raise_for_status()
        result = response.json()
        return result if isinstance(result, dict) else {}

    try:
        checked = lookup("/av/v1/PayLive/liveValidate")
        code, data = checked.get("code"), checked.get("data")
        permission = data.get("permission") if isinstance(data, dict) else None
        if code not in (1005, 5001) or type(permission) is not int or permission != 0:
            return ""
        message = checked.get("message") or checked.get("msg")
        guard_terms = ("大航海", "舰长", "提督", "总督")
        guard_only = isinstance(message, str) and "观看" in message and any(word in message for word in guard_terms)
        if not guard_only:
            if cancelled is not None and cancelled():
                return ""
            scope = lookup("/xlive/web-ucenter/v1/payPlay/getInfo")
            info = scope.get("data")
            # The official web client maps these sources to captain, admiral and governor.
            source = info.get("source") if isinstance(info, dict) else None
            if scope.get("code") != code or type(source) is not int or source not in (2, 3, 4):
                return ""
    except (requests.RequestException, ValueError):
        return ""
    if code == 1005:
        return "本场直播为大航海限定，请登录具备观看资格的 B 站账号"
    return "本场直播为大航海限定，当前账号不具备观看资格"


def play_url(room_id: str, quality: int = 250,
             cancelled=None, source_offset: int = 0,
             codec: str = "avc", allow_codec_fallback: bool = True,
             avoid_host: str = "", prefer_requested_quality: bool = False) -> tuple[str, int, str, dict]:
    """取可播放的 http 流地址，附带接口实际给到的画质。

    优先用尊重画质的 app-room 接口（App UA、不带 Referer 拉流）。
    H.264 先尝试 FLV 的 CDN，再尝试同一响应中的 HLS，最后才退回 web 端接口。
    保留 CDN 的 URL 协议。

    返回 ``(地址, 实际画质, 通道名, 请求头)``。请求头必须一起带走：插件要
    拿这个地址去录像，头不对 CDN 直接 403。

    ``codec`` 是要哪种编码（``avc`` / ``hevc`` / ``av1``）。HEVC / AV1 只有
    HLS 通道。接口未提供所选编码时，仅该房间回退 H.264，并返回实际编码对应
    的通道与请求头。网络或 CDN 错误仍由原有重连逻辑处理。
    切换前探测使用 allow_codec_fallback=False，缺少目标格式时抛 CodecUnavailable。

    ``cancelled`` 是个可选回调，返回 True 表示这次取流已经没人要了：每换一条
    通道、每次探测地址之前都会问一次，问到 True 就抛 Cancelled 早点收工，
    不把带宽和连接白耗在后面几条通道上。
    """
    def _cancelled() -> bool:
        return bool(cancelled is not None and cancelled())

    def candidates(groups):
        # Keep normal requests lazy. On reconnect, rank only this response's fresh
        # URLs, keeping the requested quality ahead of a change of CDN.
        pending = []
        quality_order = {quality: 0}
        for urls, current, profile in groups:
            # Preserve the API's fallback tiers if the requested one isn't available.
            quality_order.setdefault(current, len(quality_order))
            offset = source_offset % len(urls) if urls else 0
            for url in urls[offset:] + urls[:offset]:
                if not avoid_host:
                    yield url, current, profile
                else:
                    pending.append((url, current, profile))
        yield from sorted(pending, key=lambda item: (
            quality_order[item[1]], urllib.parse.urlsplit(item[0]).hostname == avoid_host))

    sources = [(_app_play_urls, STREAM_APP)]
    if codec not in HLS_ONLY_CODECS:
        sources.append((_web_play_urls, STREAM_WEB))
    errors = []
    probed = False
    all_gone = True
    fallback = None
    for source, headers in sources:
        if _cancelled():
            raise Cancelled()
        policy.check("live-cdn")
        try:
            for url, current, profile in candidates(source(room_id, quality, codec)):
                if _cancelled():
                    raise Cancelled()
                if fallback is not None and current != quality:
                    continue
                available = _fetchable(url, headers)
                probed = True
                if available is not None:
                    all_gone = False
                if available:
                    if _cancelled():
                        raise Cancelled()
                    # A manual switch may get the old tier on FLV but the chosen one on HLS or Web.
                    if prefer_requested_quality and current != quality:
                        fallback = (url, current, profile, dict(headers))
                        continue
                    print(f"[取流] {room_id} 通道={profile} 请求画质={quality} 实际给到={current}",
                          file=sys.stderr, flush=True)
                    return url, current, profile, dict(headers)
        except (Cancelled, RequestPaused):
            raise
        except CodecUnavailable:
            if _cancelled():
                raise Cancelled()
            if not allow_codec_fallback:
                raise
            print(f"[取流] {room_id} 未提供 {codec.upper()}，改用 H.264",
                  file=sys.stderr, flush=True)
            return play_url(room_id, quality, cancelled=cancelled,
                            source_offset=source_offset, codec="avc", avoid_host=avoid_host,
                            prefer_requested_quality=prefer_requested_quality)
        except Exception as error:  # noqa: BLE001
            all_gone = False
            errors.append(f"{source.__name__}: {error}")
        else:
            errors.append(f"{source.__name__}: 地址不可用（CDN 拒绝）")
    if fallback is not None:
        if _cancelled():
            raise Cancelled()
        return fallback
    detail = "；".join(errors) or "取流失败"
    if codec in HLS_ONLY_CODECS:
        detail = f"{codec.upper()} 流取不到（{detail}）"
    if probed and all_gone:
        raise PlaySourcesGone(detail)
    raise PlaySourcesUnavailable(detail)


from .bili_workers import (StreamResolver, InfoResolver, FollowLoader, StatusPoller, AccountLoader, StatsPoller)


class RoomLookupError(RuntimeError):
    """Only the room metadata stage failed. The follow list can still be used."""


class FollowLoginRequired(RuntimeError):
    """B 站已明确返回未登录，导入页可引导重新登录。"""


def _follow_options(verified, **params):
    cookies = _cookies()
    options = {"cookies": cookies, "allow_redirects": False}
    if verified is not None:
        if not verified.session or verified.session != cookies.get("SESSDATA"):
            raise RuntimeError("B 站账号已切换，请重新读取关注")
        cookies["x-bili-gaia-vtoken"] = verified.token
        params["gaia_vtoken"] = verified.token
    if params:
        options["params"] = params
    return options


def my_uid(force: bool = False, *, for_import=False, verified=None) -> int | None:
    """当前登录账号的 UID，未登录返回 None。"""
    with _COOKIE_LOCK:
        if _UID_CACHE["uid"] and not force:
            return _UID_CACHE["uid"]
        revision = _LOGIN_REVISION

    def send(url, **kwargs):
        response = requests.get(url, **kwargs)
        if revision != _LOGIN_REVISION:
            raise Cancelled()
        return response

    try:
        data = request_json("account", send, "https://api.bilibili.com/x/web-interface/nav",
                            headers=HEADERS, timeout=10, **_follow_options(verified))
    except RequestPaused:
        raise
    except Exception as error:  # noqa: BLE001
        if for_import:
            if revision != _LOGIN_REVISION:
                raise RuntimeError("B 站账号已切换，请重新读取关注") from error
            raise RuntimeError("无法读取 B 站账号信息，请检查网络后重试") from error
        return None
    info = data.get("data") or {}
    if data.get("code") == -101 or info.get("isLogin") is False:
        return None
    if data.get("code") != 0 or not info.get("isLogin") or not info.get("mid"):
        if for_import:
            raise RuntimeError("B 站账号信息读取失败，请稍后重试")
        return None
    uid = int(info["mid"])
    with _COOKIE_LOCK:
        if revision != _LOGIN_REVISION:
            if for_import:
                raise RuntimeError("B 站账号已切换，请重新读取关注")
            return None
        _UID_CACHE["uid"] = uid
    return uid


def _follow_json(group, request, step: str, url: str, *, read=None, **kwargs) -> dict:
    """Retry only the current request. Do not put credentials or response text in diagnostics."""
    status = None

    def send(url, **kwargs):
        nonlocal status
        if read:
            read.check()
        response = request(url, **kwargs)
        if read:
            read.check()
        status = response.status_code
        if read and group == "live-by-uid":
            read.last_http = status if type(status) is int else 0
            kind = str(response.headers.get("Content-Type", "")).lower() if hasattr(response, "headers") else ""
            read.last_type = "JSON" if "json" in kind else "HTML" if "html" in kind else "未知"
        return response

    for attempt in range(3):
        if read:
            read.pace(group)
        try:
            payload = request_json(group, send, url, **kwargs)
        except RequestPaused as error:
            logging.getLogger(__name__).warning("[关注导入] %s 暂停=%s", step, error.reason)
            error.args = (f"{step}：{error}",)
            raise
        except requests.HTTPError:
            reason = f"{step}请求失败（HTTP {status}）"
            retry = status in (502, 503, 504) and attempt == 0
        except ValueError:
            reason = f"{step}未返回有效数据（HTTP {status}）"
            retry = attempt == 0
        except requests.RequestException as error:
            transient = isinstance(error, (requests.Timeout, requests.ConnectionError,
                                          requests.exceptions.ChunkedEncodingError))
            retry = (read is not None and transient and attempt < 2
                     and not isinstance(error, (requests.exceptions.SSLError, requests.exceptions.ProxyError)))
            logging.getLogger(__name__).warning("[关注导入] %s 异常=%s 尝试=%d",
                                                step, type(error).__name__, attempt + 1)
            reason = step + ("请求超时" if isinstance(error, requests.Timeout) else "网络请求失败")
            if not retry:
                raise RuntimeError(f"{reason}，请重新读取") from error
        else:
            if read:
                read.check()
            if not isinstance(payload, dict):
                raise RuntimeError(f"{step}返回的数据格式异常（HTTP {status}）")
            if payload.get("code") == -101:
                raise FollowLoginRequired(payload.get("message") or "B 站登录已失效")
            return payload
        if not retry:
            raise RuntimeError(reason)
        if read:
            read.update(f"{reason}，正在重试（第 {attempt+1} 次）")
            read.wait(.5 if attempt == 0 else 1.5)
        else:
            time.sleep(.5)


def following(uid: int, page_size: int = 50, max_pages: int | None = None, *,
              verified=None, read=None) -> list[dict]:
    """拉取关注列表，只有完整解析一页后才推进进度。"""
    if read and read.pages_done:
        return read.follows
    result = read.follows if read else []
    seen = {item["uid"] for item in result}
    page = read.page if read else 1
    while max_pages is None or page <= max_pages:
        if read:
            total = read.total
            count = f" / {total}" if total else ""
            read.update(f"正在读取 B 站关注，第 {page} 页\n已读取 {len(result)}{count} 人",
                        min(60, len(result) * 60 // total) if total else -1)
        data = _follow_json(
            "following", requests.get, f"B 站关注列表第 {page} 页",
            "https://api.bilibili.com/x/relation/followings",
            headers=HEADERS, timeout=10, read=read,
            **_follow_options(verified, vmid=uid, pn=page, ps=page_size, order="desc"))
        if data.get("code") != 0:
            raise RuntimeError(data.get("message") or "读取 B 站关注失败")
        values = data.get("data") or {}
        items = values.get("list") or []
        total = int(values["total"]) if values.get("total") is not None else None
        if read:
            if total is not None and read.total is not None and total != read.total:
                read.reset()
                raise RuntimeError("B 站关注数量已变化，请重新读取")
            if total is None:
                total = read.total
            read.total = total
        if not items and (not total or len(result) >= total):
            break
        new_items = {int(item["mid"]): item for item in items if int(item["mid"]) not in seen}
        if not new_items or (total and len(items) < page_size and len(result) + len(new_items) < total):
            if read:
                read.reset()
            raise RuntimeError("B 站关注列表未读取完整，请重新读取")
        result.extend({"uid": mid, "uname": item["uname"], "face": item.get("face") or ""}
                      for mid, item in new_items.items())
        seen.update(new_items)
        if len(items) < page_size or (total and len(result) >= total):
            break
        page += 1
        if read:
            read.page = page
    if read:
        read.pages_done = True
    return result


def _live_by_uids(uids: list[int], *, verified=None, read=None) -> dict:
    if not uids:
        return {}
    step = "B 站直播间信息"
    if read:
        total = len(read.follows)
        step += f"第 {read.offset // BATCH_SIZE + 1} 批"
        done = total - len(read.todo) + read.offset
        read.update(f"正在读取 {step}\n已处理 {done} / {total} 人", 60 + done * 40 // total)
        read.batches += 1
        read.last_http, read.last_type = 0, "未知"
    options = _follow_options(verified)
    options.setdefault("params", {})["uids[]"] = uids
    data = _follow_json(
        "live-by-uid", requests.get, step,
        "https://api.live.bilibili.com/room/v1/Room/get_status_info_by_uids",
        headers=HEADERS, timeout=15, read=read, **options)
    values = data.get("data")
    if data.get("code") != 0 or not (isinstance(values, dict) or values == []):
        raise RoomLookupError(f"{step}查询失败，请重新读取")
    return values or {}


def _faces_by_room(uids: list[int]) -> dict[str, str]:
    """按 uid 批量取主播头像；返回 ``room_id -> face``。

    **`getRoomBaseInfo` 不返回 face**（它只给 ``uid``）—— 头像是
    ``get_status_info_by_uids`` 那边的事。以前 `rooms_status()` 直接读
    ``info.get("face")``，拿到的永远是空串，关注栏头像于是一直不显示。
    """
    missing = []
    result: dict[str, str] = {}
    for uid in dict.fromkeys(int(uid) for uid in uids if uid):
        cached = bili_room_cache.faces.get(uid)
        if cached is None:
            missing.append(uid)
        else:
            room_id, face = cached
            result[room_id] = face
    for start in range(0, len(missing), BATCH_SIZE):
        # The next status refresh can fill missing avatars without competing with the import.
        if _FOLLOW_IMPORT.locked() or _FOLLOW_SELECTION_WAITING.is_set():
            break
        batch = missing[start:start + BATCH_SIZE]
        data = _live_by_uids(batch)
        for uid in batch:
            info = data.get(str(uid))
            if not isinstance(info, dict):
                continue
            room_id = str(info.get("room_id") or "")
            face = str(info.get("face") or "")
            if room_id and face:
                bili_room_cache.faces.put(uid, (room_id, face))
                result[room_id] = face
    return result


def _fill_faces(result: dict[str, dict], uids: dict[str, int]) -> None:
    """就地给缺少头像的房间补上 face。"""
    missing = [uid for room_id, uid in uids.items() if uid and not result.get(room_id, {}).get("face")]
    if not missing:
        return
    try:
        faces = _faces_by_room(missing)
    except Exception:  # noqa: BLE001
        return                      # 补头像失败不该影响状态刷新本身
    for room_id, info in result.items():
        if not info.get("face"):
            info["face"] = faces.get(room_id, "")


def follow_rooms(*, verified=None, read=None) -> list[dict]:
    """把关注列表转换成直播间列表（只保留有直播间的账号）。"""
    if read:
        with _FOLLOW_IMPORT:
            return read.run(verified)
    return _follow_rooms(verified, None)


def _follow_rooms(verified, read):
    uid = my_uid(for_import=True, verified=verified)
    if uid is None:
        raise FollowLoginRequired("未登录或登录已失效")
    if read:
        read.check()
        if read.uid is not None and read.uid != uid:
            read.reset()
            raise RuntimeError("B 站账号已切换，请重新读取关注")
        read.uid = uid
    follows = following(uid, verified=verified, read=read)
    infos: dict[int, dict] = {item["uid"]: item for item in follows}
    rooms = read.rooms if read else []
    if read:
        read.prepare_rooms(infos)
    if read and not read.offset and not read.singles and not verified and not read.resumed:
        _resolve_saved_follows(read, infos)
    uids = read.todo if read else list(infos)
    for start in range(read.offset if read else 0, len(uids), BATCH_SIZE):
        batch = uids[start:start + BATCH_SIZE]
        try:
            data = _live_by_uids(batch, verified=verified, read=read)
        except (FollowLoginRequired, Cancelled):
            raise
        except RuntimeError as error:
            if read:
                read.check()
            raise RoomLookupError("直播间信息查询失败") from error
        batch_rooms = []
        for account_uid in batch:
            info = data.get(str(account_uid))
            if info is None:
                continue
            if not isinstance(info, dict) or str(info.get("uid", account_uid)) != str(account_uid):
                raise RoomLookupError("直播间账号与请求不一致")
            room_id = str(info.get("room_id") or "")
            if not room_id or room_id == "0":
                continue
            if not room_id.isascii() or not room_id.isdecimal():
                raise RoomLookupError("直播间号无效")
            live = _room_live(info)
            if face := info.get("face"):
                bili_room_cache.faces.put(account_uid, (str(room_id), face))
            batch_rooms.append({
                "room_id": str(room_id),
                "uid": account_uid,
                "uname": info.get("uname") or infos.get(account_uid, {}).get("uname", ""),
                "title": info.get("title") or "",
                "live": live is True,
                "live_known": live is not None,
                "last_live_ts": _parse_live_time(info.get("last_live_time")),
                "viewers": "",
                "face": info.get("face") or infos[account_uid].get("face", ""),
                "cover_url": (info.get("keyframe") if live else info.get("cover")) or info.get("cover") or "",
            })
        rooms.extend(batch_rooms)
        if read:
            read.offset += len(batch)
            for room in batch_rooms:
                read.cache.rooms[room["uid"]] = [room["room_id"], int(time.time())]
    if read:
        _refresh_cached_follows(read)
        return rooms
    rooms.sort(key=lambda room: (not room["live"], room["uname"]))
    return rooms


def single_follow_room(mid, *, check):
    """One public lookup. Share the batch cooldown and never retry a denied request."""
    def send(url, **options):
        check()
        return requests.get(url, **options)

    payload = request_json("live-by-uid", send,
                           "https://api.live.bilibili.com/room/v1/Room/getRoomInfoOld",
                           headers=HEADERS, params={"mid": mid}, timeout=(3, 8), allow_redirects=False)
    check()
    if isinstance(payload, dict) and payload.get("code") == -101:
        raise FollowLoginRequired("B 站登录已失效")
    if not isinstance(payload, dict) or payload.get("code") != 0:
        raise RoomLookupError("单人查询失败")
    data = payload.get("data")
    if not isinstance(data, dict) or str(data.get("uid", mid)) != str(mid):
        raise RoomLookupError("直播间账号与请求不一致")
    if type(data.get("roomStatus")) is not int:
        raise RoomLookupError("直播间状态无效")
    if data["roomStatus"] == 0:
        return None
    rid = str(data.get("roomid") or "")
    if data["roomStatus"] != 1 or not rid.isascii() or not rid.isdecimal() or not rid.strip("0"):
        raise RoomLookupError("直播间号无效")
    live = _room_live({"live_status": data.get("liveStatus")})
    return dict(room_id=rid.lstrip("0"), live=live is True, live_known=live is not None,
                title=data.get("title") or "", viewers="", cover_url="", last_live_ts=0)


def _resolve_saved_follows(read, infos):
    # Only a small, explicitly saved selection, on a later import and under the same cooldown.
    pending = [mid for mid in read.todo if mid in read.cache.pending]
    if not 0 < len(pending) <= 3:
        return
    for mid in pending:
        read.singles += 1
        try:
            read.pace("live-by-uid")
            room = single_follow_room(mid, check=read.check)
        except RequestPaused:
            raise
        except (RoomLookupError, requests.RequestException, ValueError):
            read.check()
            return
        read.todo.remove(mid)
        if not room:
            read.cache.pending.pop(mid, None)
            continue
        read.rooms.append(dict(infos[mid], **room))
        read.cache.rooms[mid] = [room["room_id"], int(time.time())]


def _refresh_cached_follows(read):
    # Keep confirmed identities visible even when the optional status refresh is unavailable.
    for start in range(0, read.cached, 100):
        batch = read.rooms[start:min(start + 100, read.cached)]
        read.pace("rooms")
        read.status_batches += 1
        try:
            status, uids = _rooms_status_base([row["room_id"] for row in batch], resolve_missing=False)
        except RequestPaused:
            raise
        except (RuntimeError, requests.RequestException, ValueError):
            break
        read.check()
        for row in batch:
            rid = row["room_id"]
            if rid in uids and uids[rid] != row["uid"]:
                read.cache.rooms.pop(row["uid"], None)
                read.stale.add(row["uid"])
                read.partial = "房间归属已变化"
            elif rid in status and uids.get(rid) == row["uid"]:
                row.update(status[rid], face=row.get("face", ""), live_known=True,
                           uname=status[rid].get("uname") or row["uname"])


def _rooms_status_base(room_ids: list[str], *, resolve_missing=True, timeout=15) -> tuple[dict[str, dict], dict[str, int]]:
    """先取开播状态，头像在状态送达后补齐。"""
    ids = [str(room_id) for room_id in room_ids if str(room_id).isdigit()]
    if not ids:
        return {}, {}
    result: dict[str, dict] = {}
    uids: dict[str, int] = {}
    for start in range(0, len(ids), 100):
        batch = ids[start:start + 100]
        payload = request_json("rooms", requests.get,
            "https://api.live.bilibili.com/xlive/web-room/v1/index/getRoomBaseInfo",
            params=[("req_biz", "web_room_componet")]
                   + [("room_ids", room_id) for room_id in batch],
            headers=HEADERS, cookies=_cookies(), timeout=timeout)
        if payload.get("code") != 0:
            raise RuntimeError(f"直播状态接口返回 code={payload.get('code')}")
        by_id = (payload.get("data") or {}).get("by_room_ids") or {}
        for room_id in batch:
            info = by_id.get(room_id)
            if info is None:
                # 短房间号不一定被批量接口识别；单房间接口会先转成长号。
                if resolve_missing:
                    fallback = room_info(room_id)
                    if fallback is not None:
                        result[room_id] = fallback
                continue
            live = _room_live(info)
            if live is None:
                continue
            online = info.get("online") or 0
            result[room_id] = {
                "uid": info.get("uid") or 0,
                "live": live,
                "title": info.get("title") or "",
                "uname": info.get("uname") or "",
                # 这个批量接口**不给 face**，只给 uid；统一在循环外补（见 _fill_faces）
                "face": info.get("face") or "",
                "cover_url": (info.get("keyframe") if live else info.get("cover"))
                              or info.get("cover") or "",
                "viewers": (f"{online / 10000:.1f}万" if online >= 10000 else str(online)) if live else "",
                "live_start_ts": _parse_live_time(info.get("live_time")),
                "last_live_ts": _parse_live_time(info.get("last_live_time")),
            }
            try:
                uid = int(info.get("uid") or 0)
            except (TypeError, ValueError):
                continue
            if uid:
                uids[room_id] = uid
                bili_room_cache.room_base.put(room_id, (uid, online))
    return result, uids


def rooms_status(room_ids: list[str]) -> dict[str, dict]:
    """批量刷新直播状态：room_id -> {live, title, uname, viewers}。"""
    result, uids = _rooms_status_base(room_ids)
    _fill_faces(result, uids)
    return result


_online_ranks = bili_room_cache.RoomMetadataCache(ttl=60)


def room_online_rank(room_id, anchor_uid, *, refresh=False):
    """Share the regular viewer-count request with the on-demand audience list."""
    key = (_LOGIN_REVISION, str(room_id), str(anchor_uid))
    if not refresh:
        cached = _online_ranks.get(key)
        if cached is not None:
            return cached
    rank = request_json("room-stats", requests.get,
        "https://api.live.bilibili.com/xlive/general-interface/v1/rank/getOnlineGoldRank",
        params={"ruid": anchor_uid, "roomId": room_id, "page": 1, "pageSize": 50},
        headers=HEADERS, cookies=_cookies(), timeout=10)
    data = rank.get("data") or {}
    if rank.get("code", 0) != 0 or "onlineNum" not in data:
        raise ValueError("无法获取高能榜，请重试")
    # Don't retain user profiles, the current account's ownInfo or other nested data.
    result = {"onlineNum": data["onlineNum"], "onlineNumText": data.get("onlineNumText")}
    rows = data.get("OnlineRankItem")
    if isinstance(rows, list):
        fields = ("userRank", "name", "face", "score", "guard_level", "wealth_level")
        result["OnlineRankItem"] = [{k: row.get(k) for k in fields} for row in rows[:50]
                                    if isinstance(row, dict)]
        _online_ranks.put(key, result)
    return result


def room_stats(room_id: str) -> dict | None:
    """房间的实时数据：在线人数（高能榜的 onlineNum，和网页一致）与人气值。"""
    try:
        cached = bili_room_cache.room_base.get(str(room_id))
        if cached is None:
            base = request_json("rooms", requests.get,
                "https://api.live.bilibili.com/xlive/web-room/v1/index/getRoomBaseInfo",
                params={"req_biz": "web_room_componet", "room_ids": room_id},
                headers=HEADERS, cookies=_cookies(), timeout=10)
            entry = ((base.get("data") or {}).get("by_room_ids") or {}).get(str(room_id)) or {}
            anchor_uid = entry.get("uid")
            popularity = int(entry.get("online") or 0)
            if not anchor_uid:
                return None
            bili_room_cache.room_base.put(str(room_id), (anchor_uid, popularity))
        else:
            anchor_uid, popularity = cached
            popularity = int(popularity)
        rank_data = room_online_rank(room_id, anchor_uid, refresh=True)
    except Exception:  # noqa: BLE001
        return None
    online = int(rank_data.get("onlineNum") or 0)
    return {
        "online": online,
        "online_text": rank_data.get("onlineNumText") or (str(online) if online else ""),
        "popularity": popularity,
    }


def room_quality_options(room_id: str, codec: str = "avc", *, profile: str = "") -> list[dict]:
    """优先使用实际流的档位，旧 web 接口会漏掉2K等新画质。

    必须跟取流用同一个 ``codec``：同一直播间各编码的可用档位不一样（实测 AV1
    只有 ``[10000, 400]``，按 H.264 的档位列出来就会出现点了 720P 取不到流）。
    已选中 HLS 时只用对应 HLS 通道的 ``accept_qn``。
    HEVC / AV1 取不到就返回空表，旧 web 接口只提供 H.264 的档位。
    """
    hls = is_hls_profile(profile)
    try:
        play = _app_play_info(room_id, 10000, codec)
        for stream in _app_streams(play, codec):
            if hls and stream.get("protocol_name") != "http_hls":
                continue
            entry = _app_codec_entry(stream, codec)
            if entry is None:
                continue
            accepted = set(entry.get("accept_qn") or [])
            standard = {value for _, value in QUALITY_CHOICES}
            result = []
            for item in play.get("g_qn_desc") or []:
                qn = int(item.get("qn") or 0)
                if not qn or qn not in accepted:
                    continue
                names = item.get("media_base_desc") or {}
                desc = (names.get("detail_desc") or {}).get("desc") or item.get("desc") or str(qn)
                option = {"qn": qn, "desc": desc}
                label = (names.get("brief_desc") or {}).get("desc")
                if label and qn in standard:
                    label = item.get("desc") or label
                if label:
                    option["label"] = label
                result.append(option)
            if result:
                return result
            break
    except RequestPaused:
        raise
    except Exception:  # noqa: BLE001
        pass
    if hls or codec in HLS_ONLY_CODECS:
        return []
    try:
        payload = request_json("streams", requests.get,
            "https://api.live.bilibili.com/room/v1/Room/playUrl",
            params={"cid": room_id, "platform": "web", "qn": 10000},
            headers=HEADERS, cookies=_cookies(), timeout=10)
        data = payload.get("data") or {}
    except RequestPaused:
        raise
    except Exception:  # noqa: BLE001
        return []
    result = []
    for item in (data.get("quality_description") or []):
        try:
            qn = int(item.get("qn") or 0)
        except (TypeError, ValueError):
            continue
        if qn:
            result.append({"qn": qn, "desc": item.get("desc") or str(qn)})
    return result
