"""Bilibili native playback's viewing session requests."""

import hashlib
import hmac
import json
import time
from uuid import uuid4

import requests

from . import bili, bili_request_policy


LIVE = 'https://live.bilibili.com'
API = 'https://api.live.bilibili.com'
TRACE = 'https://live-trace.bilibili.com/xlive/data-interface/v1/x25Kn'
SIGNATURES = (hashlib.md5, hashlib.sha1, hashlib.sha256, hashlib.sha224,
              hashlib.sha512, hashlib.sha384)


class ViewingError(ValueError):
    pass


class ViewingLoginRequired(ViewingError):
    """The server explicitly rejected the current session."""


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


class ViewingClient:
    def __init__(self, room_id, cookies, stopped):
        self.room_id = int(room_id)
        self.stopped = stopped
        self.http = requests.Session()
        self.http.cookies.update(cookies)
        self.http.headers.update({
            'User-Agent': bili.UA, 'Origin': LIVE, 'Referer': f'{LIVE}/{room_id}'})
        self.csrf = cookies['bili_jct']
        self.session_id = str(uuid4())
        self.device = ''
        self.room = None

    def request(self, method, url, **kwargs):
        if self.stopped.is_set():
            raise ViewingError('停止')
        policy = bili_request_policy.policy
        with policy.slot('viewing'):
            response = self.http.request(method, url, timeout=8, allow_redirects=False, **kwargs)
            if response.status_code != 200:
                policy.inspect('viewing', response.status_code, response.headers)
                raise ViewingError(f'HTTP {response.status_code}')
            reply = response.json()
            policy.inspect('viewing', payload=reply, url=url)
        code = reply.get('code') if isinstance(reply, dict) else None
        if code == -101:
            raise ViewingLoginRequired('B 站登录已失效')
        if code != 0:
            raise ViewingError(f'B站状态码 {code}' if type(code) is int else '响应缺少状态码')
        return reply.get('data') or {}

    def load_room(self):
        self.room = self.request('GET', f'{API}/room/v1/Room/get_info',
                                 params={'room_id': self.room_id, 'from': 'room'})

    def packet(self, seq):
        return [int(self.room['parent_area_id']), int(self.room['area_id']), seq,
                int(self.room['room_id'])]

    def enter(self):
        self.load_room()
        if self.room.get('live_status') != 1:
            raise ViewingError('直播已结束')
        self.request('GET', f'{API}/news/v1/notice/recom', params={'product': 'live'})
        self.device = self.http.cookies.get('LIVE_BUVID')
        if not self.device:
            raise ViewingError('缺少直播设备标识')
        return self.heartbeat_reply(self.request('POST', f'{TRACE}/E', data={
            'id': compact(self.packet(0)), 'device': compact([self.device, self.session_id]),
            'ts': time.time_ns() // 1_000_000, 'is_patch': 0, 'heart_beat': '[]',
            'ua': bili.UA, 'csrf_token': self.csrf, 'csrf': self.csrf, 'visit_id': '',
            'ruid': int(self.room['uid']),
        }))

    @staticmethod
    def heartbeat_reply(data):
        timestamp = int(data['timestamp'])
        secret = data['secret_key']
        rules = tuple(map(int, data['secret_rule']))
        interval = int(data['heartbeat_interval'])
        if (timestamp <= 0 or not isinstance(secret, str) or not secret or not rules
                or any(not 0 <= rule < len(SIGNATURES) for rule in rules) or interval <= 0):
            raise ViewingError('心跳响应字段无效')
        return timestamp, secret, rules, interval

    def heartbeat(self, seq, reply):
        timestamp, secret, rules, interval = reply
        parent_id, area_id, _, room_id = self.packet(seq)
        now = time.time_ns() // 1_000_000
        signed = compact(dict(platform='web', parent_id=parent_id, area_id=area_id,
                              seq_id=seq, room_id=room_id, buvid=self.device, uuid=self.session_id,
                              ets=timestamp, time=interval, ts=now)).encode('utf-8')
        for rule in rules:
            signed = hmac.new(secret.encode('utf-8'), signed, SIGNATURES[rule]).hexdigest().encode('ascii')
        key = bili._wbi_key()
        if len(key) < 32:
            raise ViewingError('无法取得 WBI 密钥')
        params = bili._wbi_signed_params({
            's': signed.decode('ascii'), 'id': compact(self.packet(seq)),
            'device': compact([self.device, self.session_id]), 'ruid': int(self.room['uid']),
            'ets': timestamp, 'benchmark': secret, 'time': interval, 'ts': now,
            'ua': bili.UA, 'trackid': -99998, 'web_location': '444.8', 'csrf': self.csrf,
        }, key[:32])
        return self.heartbeat_reply(self.request('POST', f'{TRACE}/X', params=params))
