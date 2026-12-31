"""Bilibili fan-medal intimacy tasks: task progress and likes."""
from dataclasses import dataclass, field
import re

import requests

from . import bili
from .bili_request_policy import request_json


MEDAL_INFO_URL = (
    'https://api.live.bilibili.com/xlive/app-ucenter/v1/fansMedal/GetActivatedMedalInfo'
)
LIKE_REPORT_URL = (
    'https://api.live.bilibili.com/xlive/app-ucenter/v1/like_info_v3/like/likeReportV3'
)
DEFAULT_LIKES_PER_ROUND = 30
LIVE_ORIGIN = 'https://live.bilibili.com'


class IntimacyError(ValueError):
    """The task response is invalid, or Bilibili refused the operation."""


class LoginRequired(IntimacyError):
    """An explicit invalid login response requires new credentials."""


@dataclass(frozen=True)
class IntimacyLikeTask:
    done: bool
    current: int | None
    limit: int | None
    amount: int | None
    lighting: bool = False

    @property
    def complete(self) -> bool:
        if self.done:
            return True
        if self.lighting:
            return False
        return (self.current is not None and self.limit is not None
                and self.current >= self.limit)

    @property
    def actionable(self) -> bool:
        return (not self.complete and isinstance(self.amount, int)
                and self.amount > 0)


@dataclass(frozen=True)
class IntimacyWatchTask:
    done: bool
    current: int | None
    limit: int | None
    minutes: int = 15

    @property
    def complete(self) -> bool:
        return self.done or (self.current is not None and self.limit is not None
                             and self.current >= self.limit)


@dataclass(frozen=True)
class IntimacyDanmakuTask:
    done: bool
    current: int | None
    limit: int | None
    lighting: bool = False

    @property
    def complete(self) -> bool:
        return self.done or (self.current is not None and self.limit is not None
                             and self.current >= self.limit)


@dataclass(frozen=True)
class IntimacyProgress:
    is_lighted: bool
    like: IntimacyLikeTask | None = None
    watch: IntimacyWatchTask | None = None
    danmaku: IntimacyDanmakuTask | None = None
    reach_free_intimacy_limit: bool = False
    medal_stats: dict = field(default_factory=dict, compare=False)


def _number(value):
    if isinstance(value, int) and value >= 0:
        return value
    if isinstance(value, str) and value.isdecimal() and len(value) < 20:
        return int(value)
    return None


def _medal_stats(data):
    return {key: number for key, field_name in (
        ('current', 'intimacy'), ('next', 'next_intimacy'),
        ('today', 'today_feed'), ('limit', 'day_limit'),
    ) if (number := _number(data.get(field_name))) is not None}


def _flag(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {'1', 'true'}
    return bool(value)


def _first_int(text) -> int | None:
    match = re.search(r'\d+', str(text or ''))
    return int(match.group()) if match else None


def _fraction(text) -> tuple[int, int] | None:
    match = re.search(r'(\d+)\s*/\s*(\d+)', str(text or ''))
    if not match:
        return None
    current, limit = int(match.group(1)), int(match.group(2))
    return current, limit


def _parse_like(item: dict, lighted: bool) -> IntimacyLikeTask:
    title = str(item.get('title') or '')
    subtitle = str(item.get('sub_title') or '')
    done = _flag(item.get('is_done'))
    if not lighted:
        # An unlit medal exposes "仅点亮" tasks: the title carries the
        # required like count, while sub_title has no current/limit pair.
        needed = _first_int(title)
        return IntimacyLikeTask(
            done=done, current=None, limit=needed,
            amount=(needed if not done and needed and needed > 0 else None),
            lighting=True,
        )
    progress = _fraction(subtitle)
    per_round = _first_int(title) or DEFAULT_LIKES_PER_ROUND
    if progress is None:
        return IntimacyLikeTask(done=done, current=None, limit=None, amount=None)
    current, limit = progress
    amount = None if done else max(0, limit - current) * per_round
    return IntimacyLikeTask(done=done, current=current, limit=limit, amount=amount)


def _parse_watch(item: dict) -> IntimacyWatchTask:
    progress = _fraction(item.get('sub_title'))
    done = _flag(item.get('is_done'))
    if progress is None:
        return IntimacyWatchTask(done=done, current=None, limit=None)
    duration = re.search(r'(\d+)\s*分钟', str(item.get('title') or ''))
    minutes = int(duration.group(1)) if duration else 15
    return IntimacyWatchTask(done, *progress, minutes=minutes or 15)


def _parse_danmaku(item: dict, lighted: bool) -> IntimacyDanmakuTask:
    done = _flag(item.get('is_done'))
    if not lighted:
        needed = _first_int(item.get('title'))
        return IntimacyDanmakuTask(done=done, current=None, limit=needed,
                                   lighting=True)
    progress = _fraction(item.get('sub_title'))
    if progress is None:
        return IntimacyDanmakuTask(done=done, current=None, limit=None)
    return IntimacyDanmakuTask(done=done, current=progress[0], limit=progress[1])


def parse_medal_info(data: dict) -> IntimacyProgress:
    """Parse GetActivatedMedalInfo's data into watch, danmaku and like tasks."""
    if not isinstance(data, dict):
        raise IntimacyError('亲密度任务数据格式异常')
    if data.get('is_lighted') is None:
        raise IntimacyError('无法确认粉丝牌状态')
    lighted = _flag(data.get('is_lighted'))
    raw_tasks = data.get('task_info')
    tasks = raw_tasks if isinstance(raw_tasks, list) else []
    like = watch = danmaku = None
    for item in tasks:
        if not isinstance(item, dict):
            continue
        kind = str(item.get('jump_type') or '')
        if kind == 'like' and like is None:
            like = _parse_like(item, lighted)
        elif kind == 'watchLive' and watch is None:
            watch = _parse_watch(item)
        elif kind == 'sendDanmu' and danmaku is None:
            danmaku = _parse_danmaku(item, lighted)
    stats = _medal_stats(data)
    if isinstance(data.get('medal_info'), dict):
        stats.update(_medal_stats(data['medal_info']))
    return IntimacyProgress(is_lighted=lighted, like=like, watch=watch, medal_stats=stats,
                            danmaku=danmaku,
                            reach_free_intimacy_limit=data.get('reach_free_intimacy_limit') is True)


def _checked_data(payload, action: str) -> dict:
    if not isinstance(payload, dict):
        raise IntimacyError(f'{action}返回的数据格式异常')
    code = payload.get('code')
    if code != 0:
        message = str(payload.get('message') or '').strip()
        if code == -101:
            raise LoginRequired('B 站登录已失效，请重新登录')
        if code == -111:
            raise IntimacyError('B 站登录校验失败，请重新登录')
        raise IntimacyError(
            f'{action}失败：{message or "B 站拒绝了请求"}（{code}）')
    data = payload.get('data')
    if not isinstance(data, dict):
        raise IntimacyError(f'{action}返回的数据格式异常')
    return data


def _live_headers(room_id=None) -> dict:
    referer = LIVE_ORIGIN + '/' if room_id is None else f'{LIVE_ORIGIN}/{room_id}'
    return {**bili.HEADERS, 'Origin': LIVE_ORIGIN, 'Referer': referer}


@dataclass
class MedalIndex:
    """Only the host keeps anchor IDs. Settings receives local followed room IDs."""
    by_uid: dict[str, bool]
    by_room: dict[str, tuple[str, bool]]
    records: dict = field(default_factory=dict, compare=False)
    worn_id: int | None = field(default=0, compare=False)  # None if a wear request was inconclusive.

    def remember(self, uid, rid, medal, uname):
        name = medal.get('medal_name')
        if not uid or not isinstance(name, str) or not name.strip():
            return
        guard = _number(medal.get('guard_level'))
        item = dict(name=name.strip(), level=_number(medal.get('level')) or 0,
                    id=_number(medal.get('medal_id')) or 0, uid=int(uid),
                    room_id=rid, uname=str(uname or ''), lighted=self.by_uid[uid],
                    color=_number(medal.get('medal_color_start')),
                    guard=guard if type(guard) is int and guard in (1, 2, 3) else 0)
        item.update(_medal_stats(medal))
        self.records[uid] = item
        if _flag(medal.get('status')):
            self.worn_id = item['id']

    def lighted(self, room_id, uid):
        """False is an owned, unlit medal. None means no matching medal."""
        rid, uid = str(room_id), str(uid or '')
        if not rid.isdigit():
            return None
        if uid in self.by_uid:
            return self.by_uid[uid]
        owner, lit = self.by_room.get(rid, ('', None))
        if owner and uid.isdigit() and int(uid) > 0:
            return None  # The known owner differs, even if the room number matches.
        return lit


def fetch_my_medals(cookies, cancelled):
    """Use the panel first. Only retry incomplete data, never refused requests."""
    index = _read_medal_panel(cookies, cancelled)
    if index is not None:
        return index
    return _fetch_legacy_medals(cookies, cancelled)


def _read_medal_panel(cookies, cancelled):
    index = MedalIndex({}, {})
    expected = None
    for page in range(1, 101):
        if cancelled():
            return MedalIndex({}, {})
        payload = request_json(
            'intimacy', requests.get, 'https://api.live.bilibili.com/xlive/app-ucenter/v1/fansMedal/panel',
            params={'page': page, 'page_size': 50}, headers=_live_headers(), cookies=cookies, timeout=10)
        if isinstance(payload, dict) and payload.get('code') == 0 and not isinstance(payload.get('data'), dict):
            return None
        data = _checked_data(payload, '读取粉丝牌')
        worn = data.get('wearing') or data.get('wear')
        if isinstance(worn, dict):
            worn = worn.get('medal') or worn
            if isinstance(worn, dict):
                index.worn_id = _number(worn.get('medal_id')) or index.worn_id
        info = data.get('page_info')
        regular, special = data.get('list'), data.get('special_list')
        if regular is None:
            regular = []
        if special is None:
            special = []
        if not isinstance(info, dict) or not isinstance(regular, list) or not isinstance(special, list):
            return None
        try:
            count = int(data['total_number'])
            current, pages = int(info['current_page']), int(info['total_page'])
        except (KeyError, TypeError, ValueError):
            return None
        # An unsupported page size can also return a successful, all-zero response.
        if current != page or not page <= pages <= 100 or not 0 < count <= 1000:
            return None
        if expected is not None and count != expected:
            return None
        expected = count
        before = len(index.by_uid)
        for item in special + regular:
            if not isinstance(item, dict) or not isinstance(item.get('medal'), dict):
                return None
            medal = item['medal']
            uid = str(medal.get('target_id') or '')
            if not uid.isdecimal() or int(uid) == 0 or medal.get('is_lighted') not in (0, 1, '0', '1'):
                return None
            lit = _flag(medal['is_lighted'])
            if uid in index.by_uid and index.by_uid[uid] != lit:
                return None
            index.by_uid[uid] = lit
            room = item.get('room_info')
            rid = str(room.get('room_id') or '') if isinstance(room, dict) else ''
            if rid.isdecimal() and int(rid) > 0:
                if rid in index.by_room and index.by_room[rid][0] != uid:
                    return None
                index.by_room[rid] = uid, lit
            anchor = item.get('anchor_info')
            index.remember(uid, rid, medal, anchor.get('nick_name') if isinstance(anchor, dict) else '')
        # The final page can still have has_more=True. Special medals count towards the total.
        if len(index.by_uid) == expected:
            return index
        if page == pages or len(index.by_uid) <= before or len(index.by_uid) > expected:
            return None
    return None


def _fetch_legacy_medals(cookies, cancelled):
    for _ in range(2):
        index = _read_medal_pages(cookies, cancelled)
        if index is not None:
            return index
    raise IntimacyError('粉丝牌列表未读取完整，请重新打开名单')


def _read_medal_pages(cookies, cancelled):
    index = MedalIndex({}, {})
    size = 10
    expected = None
    last_page = 1
    received = 0
    for page in range(1, 101):
        if cancelled():
            return MedalIndex({}, {})
        payload = request_json(
            'intimacy', requests.get, 'https://api.live.bilibili.com/xlive/app-ucenter/v1/user/GetMyMedals',
            params={'page': page, 'page_size': size}, headers=_live_headers(), cookies=cookies, timeout=10)
        data = _checked_data(payload, '读取粉丝牌')
        items, info = data.get('items'), data.get('page_info')
        if not isinstance(items, list) or not isinstance(info, dict):
            raise IntimacyError('粉丝牌列表格式异常')
        total_pages = int(info['total_page'])
        if total_pages < 0 or total_pages > 100:
            raise IntimacyError('粉丝牌页码异常')
        if int(info['cur_page']) != page or (not items and page < total_pages):
            return None
        last_page = max(last_page, total_pages)
        if data.get('count') is not None:
            count = int(data['count'])
            if not 0 <= count <= size * 100 or (expected is not None and count != expected):
                return None
            expected = count
            last_page = max(last_page, (count + size - 1) // size)
        for item in items:
            rid = str(item.get('roomid') or '')
            uid = str(item.get('target_id') or '')
            if not uid.isdigit() or int(uid) == 0:
                uid = ''
            valid_room = rid.isdigit() and int(rid) > 0
            if not uid and not valid_room:
                continue
            if uid in index.by_uid or rid in index.by_room:
                return None
            if item.get('is_lighted') not in (0, 1, '0', '1'):
                raise IntimacyError('无法确认粉丝牌状态')
            lit = _flag(item['is_lighted'])
            if uid:
                index.by_uid[uid] = lit
            if valid_room:
                index.by_room[rid] = uid, lit
            index.remember(uid, rid, item, item.get('target_name') or item.get('uname'))
            received += 1
        if page >= last_page:
            return index if expected is None or received == expected else None
    raise IntimacyError('粉丝牌列表未读取完整')


def fetch_progress(target_uid: int, cookies: dict | None = None, *,
                   timeout: float = 10) -> IntimacyProgress:
    """Read the logged-in account's current daily intimacy tasks for an anchor."""
    try:
        target_uid = int(target_uid)
    except (TypeError, ValueError) as error:
        raise IntimacyError('主播 UID 无效') from error
    if target_uid <= 0:
        raise IntimacyError('主播 UID 无效')
    payload = request_json(
        'intimacy', requests.get, MEDAL_INFO_URL,
        params={'platform': 'pc', 'target_id': target_uid,
                'web_location': '444.260'},
        headers=_live_headers(),
        cookies=dict(bili._cookies() if cookies is None else cookies),
        timeout=timeout,
    )
    return parse_medal_info(_checked_data(payload, '读取亲密度任务'))


def wear_medal(medal_id: int, cookies: dict, *, before_post) -> None:
    """Recheck the account and room after admission to the network request slot."""
    csrf = cookies.get('bili_jct')
    if not csrf or not cookies.get('SESSDATA'):
        raise LoginRequired('B 站登录信息不足，请重新登录')
    if type(medal_id) is not int or medal_id <= 0:
        raise IntimacyError('粉丝牌编号无效')

    def submit(url, **kwargs):
        before_post()
        return requests.post(url, **kwargs)

    payload = request_json(
        'intimacy-wear', submit,
        'https://api.live.bilibili.com/xlive/web-room/v1/fansMedal/wear',
        data={'medal_id': medal_id, 'csrf': csrf, 'csrf_token': csrf},
        headers=_live_headers(), cookies=cookies, timeout=10, allow_redirects=False)
    if not isinstance(payload, dict) or payload.get('code') != 0:
        _checked_data(payload, '切换佩戴')


def send_likes(room_id, anchor_uid, account_uid, csrf: str, amount: int,
               cookies: dict | None = None, *, timeout: float = 15) -> None:
    """Submit all remaining likes for one round in a single report request."""
    if type(amount) is not int or amount <= 0:
        raise IntimacyError('点赞数量无效')
    if not csrf:
        raise IntimacyError('B 站登录校验信息不足，请重新登录')
    try:
        room_id, anchor_uid, account_uid = (
            int(room_id), int(anchor_uid), int(account_uid))
    except (TypeError, ValueError) as error:
        raise IntimacyError('点赞参数无效') from error
    if not all(value > 0 for value in (room_id, anchor_uid, account_uid)):
        raise IntimacyError('点赞参数无效')
    payload = request_json(
        'intimacy-like', requests.post, LIKE_REPORT_URL,
        data={
            'click_time': amount, 'room_id': room_id, 'uid': account_uid,
            'anchor_id': anchor_uid, 'csrf_token': csrf, 'csrf': csrf,
        },
        headers={
            **_live_headers(room_id),
            'Content-Type': 'application/x-www-form-urlencoded',
        },
        cookies=dict(bili._cookies() if cookies is None else cookies),
        timeout=timeout,
    )
    _checked_data(payload, '点赞')
