"""Read-only room leaderboard data. Counts are totals, not the number of rows."""
from dataclasses import dataclass
from urllib.parse import urlsplit

import requests

from .. import bili, bili_room_cache
from ..bili_request_policy import request_json


_guards = bili_room_cache.RoomMetadataCache(ttl=60)
GUARD_TITLES = {1: '总督', 2: '提督', 3: '舰长'}


@dataclass(frozen=True)
class AudienceMember:
    rank: int
    name: str
    avatar: str
    guard: int
    wealth: int
    value: str

    @property
    def identity(self):
        labels = []
        if self.guard in GUARD_TITLES:
            labels.append(GUARD_TITLES[self.guard])
        if self.wealth:
            labels.append(f'荣耀 {self.wealth} 级')
        return ' · '.join(labels)


def _face(url):
    url = str(url or '')
    if url.startswith('//'):
        url = 'https:' + url
    parts = urlsplit(url)
    if parts.scheme in ('https', 'http') and (parts.hostname or '').endswith('.hdslb.com'):
        return url
    return ''


def _members(items, *, online):
    if not isinstance(items, list):
        raise ValueError('榜单数据不完整，请刷新重试')
    result = {}
    for item in items:
        rank = int(item.get('userRank' if online else 'rank') or 0)
        if rank < 1 or rank > (50 if online else 28):
            continue
        name = item.get('name' if online else 'username') or '匿名观众'
        value = item.get('score' if online else 'accompany')
        text = '—' if value is None else (f'{value} 贡献' if online else f'陪伴 {value} 天')
        result[rank] = AudienceMember(rank, str(name), _face(item.get('face')),
                                      int(item.get('guard_level') or 0),
                                      int(item.get('wealth_level') or 0), text)
    return [result[key] for key in sorted(result)]


def load_board(board, room_id, uid, refresh):
    if board == 'online':
        data = bili.room_online_rank(room_id, uid, refresh=refresh)
        count = int(data['onlineNum'])
        rows = data.get('OnlineRankItem')
        return count, _members([] if rows is None and not count else rows, online=True)

    key = (bili._LOGIN_REVISION, str(room_id), str(uid))
    if not refresh:
        cached = _guards.get(key)
        if cached is not None:
            return cached
    response = request_json('room-guards', requests.get,
        'https://api.live.bilibili.com/xlive/app-room/v2/guardTab/topList',
        params={'ruid': uid, 'roomid': room_id, 'page': 1, 'page_size': 28},
        headers=bili.HEADERS, cookies=bili._cookies(), timeout=10)
    data = response.get('data') or {}
    if response.get('code') != 0 or 'num' not in (data.get('info') or {}):
        raise ValueError('无法获取大航海，请重试')
    # top3 contains ranks 1–3. The regular list can start at rank 4.
    rows = (data.get('top3') or []) + (data.get('list') or [])
    result = int(data['info']['num']), _members(rows, online=False)
    _guards.put(key, result)
    return result
