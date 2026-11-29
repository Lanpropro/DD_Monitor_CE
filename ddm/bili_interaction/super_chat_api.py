"""Bilibili room offers and single-attempt Super Chat purchases with batteries."""
from dataclasses import dataclass
import json
from urllib.parse import urlsplit

import requests

from .bili_api import HEADERS, api_result
from .gift_api import BASE, GiftSendError, get_wallet

ORDER_PATH = '/xlive/revenue/v1/order/createOrder'
UNCERTAIN = 'B 站尚未确认结果，请先核对直播间和电池余额，避免重复购买。'
MAX_CUSTOM_BATTERIES = 1_000_000


@dataclass(frozen=True)
class SuperChatTier:
    id: int
    level: int
    price: int
    seconds: int
    limit: int
    disabled_reason: str = ''

    @property
    def cost(self):
        return self.price * 1000


@dataclass(frozen=True)
class SuperChatOffer:
    room_id: int
    anchor_id: int
    goods_id: int
    tiers: tuple[SuperChatTier, ...]
    wallet: int
    display_name: str = ''
    avatar_url: str = ''
    custom_amount: bool = False


@dataclass(frozen=True)
class SuperChatReceipt:
    order_id: str
    pending: bool


def _credentials(cookies):
    if not cookies.get('SESSDATA') or not cookies.get('bili_jct'):
        raise GiftSendError('请重新登录 B 站后发送醒目留言', login_required=True)


def _read(path, referer_room, cookies, **params):
    response = requests.get(BASE + path, params=params, cookies=dict(cookies), timeout=10,
                            headers={**HEADERS, 'Referer': f'https://live.bilibili.com/{referer_room}'})
    data = api_result(response).get('data')
    if not isinstance(data, dict):
        raise ValueError('B 站返回的醒目留言资料有误')
    return data


def _profile(data):
    base = data.get('uinfo')
    base = base.get('base') if isinstance(base, dict) else None
    user = data.get('user_info')
    base = base if isinstance(base, dict) else {}
    user = user if isinstance(user, dict) else {}
    name = base.get('name') or user.get('uname')
    url = base.get('face') or user.get('face')
    if isinstance(url, str):
        url = 'https:' + url if url.startswith('//') else url
        try:
            host = urlsplit(url).hostname or ''
        except ValueError:
            host = ''
        if url.startswith('https://') and (host == 'hdslb.com' or host.endswith('.hdslb.com')):
            return str(name or ''), url
    return str(name or ''), ''


def _tier_disabled_reason(row, data, anchor):
    detail = row.get('type_detail')
    if isinstance(detail, dict):
        if detail.get('can_buy') in (True, 1):
            return ''
        reason = detail.get('not_buy_desc')
        if isinstance(reason, str) and reason.strip():
            return reason.strip()
        return '需要当前直播间已点亮的粉丝牌' if row['price'] == 2 else '当前账号无法购买此档位'
    if row['price'] == 2:
        medal = data.get('medal_info')
        if not isinstance(medal, dict) or medal.get('target_id') != anchor or not medal.get('medal_level'):
            return '需要当前直播间已点亮的粉丝牌'
        if medal.get('is_lighted', medal.get('is_light')) in (True, 1):
            return ''
        return '当前直播间的粉丝牌未点亮或状态未确认，请刷新'
    return ''


def load_offer(room_id, *, cookies):
    _credentials(cookies)
    room_id = str(room_id)
    if not room_id.isascii() or not room_id.isdigit() or int(room_id) <= 0:
        raise ValueError('仅支持有效的 B 站直播间')
    room = _read('/room/v1/Room/get_info', room_id, cookies, room_id=room_id)
    if room.get('live_status') != 1:
        raise ValueError('直播间当前未开播')
    room_data = tuple(room.get(key) for key in ('room_id', 'uid', 'parent_area_id', 'area_id'))
    if any(type(value) is not int or value <= 0 for value in room_data):
        raise ValueError('无法确认 B 站直播间或主播')
    actual_room, anchor, parent_area, area = room_data
    data = _read('/av/v1/SuperChat/config', actual_room, cookies, room_id=actual_room,
                 ruid=anchor, parent_area_id=parent_area, area_id=area)
    rows = data.get('price_configs')
    if not isinstance(rows, list) or not rows:
        raise ValueError('该直播间当前没有可用的醒目留言档位')
    goods = data.get('goods_id') or 12
    tiers = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('B 站返回的醒目留言档位有误')
        fields = tuple(row.get(key) for key in ('id', 'level', 'price', 'second', 'limit'))
        if (any(type(value) is not int for value in fields) or min(fields[:2]) < 0
                or min(fields[2:]) <= 0):
            raise ValueError('B 站返回的醒目留言档位有误')
        tiers.append(SuperChatTier(*fields, _tier_disabled_reason(row, data, anchor)))
    if type(goods) is not int or goods <= 0 or len({tier.price for tier in tiers}) != len(tiers):
        raise ValueError('B 站返回的醒目留言商品有误')
    ban = data.get('user_ban_info')
    if isinstance(ban, dict) and ban.get('limited'):
        raise ValueError(str(ban.get('limited_tip') or 'B 站限制了该账号发送醒目留言'))
    return SuperChatOffer(actual_room, anchor, goods, tuple(sorted(tiers, key=lambda tier: tier.price)),
                          get_wallet(cookies=cookies), *_profile(data),
                          custom_amount=data.get('custom_gold', True) not in (0, False))


def message_length(message):
    # The web editor counts JavaScript string units, including emoji surrogate pairs.
    return len(message.encode('utf-16-le')) // 2


def custom_tier(offer, battery_amount):
    if not offer.custom_amount:
        raise ValueError('当前直播间未开放自定义金额')
    if not offer.tiers:
        raise ValueError('当前直播间没有可用的展示档位')
    minimum = offer.tiers[0].price * 10
    if (type(battery_amount) is not int or not minimum <= battery_amount <= MAX_CUSTOM_BATTERIES
            or battery_amount % 10):
        raise ValueError(f'请输入 {minimum}–{MAX_CUSTOM_BATTERIES:,} 电池，金额须为 10 的整数倍')
    return next(tier for tier in reversed(offer.tiers) if tier.price * 10 <= battery_amount)


def validate_purchase(offer, tier, message, *, battery_amount=None):
    if tier not in offer.tiers:
        raise ValueError('请重新选择醒目留言档位')
    if battery_amount is not None and custom_tier(offer, battery_amount) != tier:
        raise ValueError('自定义金额对应的展示档位已变化')
    if tier.disabled_reason:
        raise ValueError(tier.disabled_reason)
    if not message.strip() or message_length(message) > tier.limit:
        raise ValueError(f'请输入 1 至 {tier.limit} 字的留言')
    cost = tier.cost if battery_amount is None else battery_amount * 100
    if offer.wallet < cost:
        raise ValueError('电池余额不足')
    return cost


def send_super_chat(room_id, offer, tier, message, *, cookies, still_current, battery_amount=None):
    validate_purchase(offer, tier, message, battery_amount=battery_amount)
    try:
        current = load_offer(room_id, cookies=cookies)
    except requests.RequestException as error:
        raise ValueError('无法重新确认直播间或余额，订单未提交') from error
    if (current.room_id, current.anchor_id, current.goods_id) != (offer.room_id, offer.anchor_id, offer.goods_id):
        raise ValueError('直播间或醒目留言档位已变化，请刷新后重新确认')
    current_tier = next((candidate for candidate in current.tiers if candidate.price == tier.price), None)
    if current_tier is not None and current_tier.disabled_reason:
        raise ValueError(current_tier.disabled_reason)
    if tier != current_tier:
        raise ValueError('直播间或醒目留言档位已变化，请刷新后重新确认')
    cost = validate_purchase(current, tier, message, battery_amount=battery_amount)
    if not still_current():
        raise ValueError('房间或账号已改变，已取消发送')

    csrf = cookies['bili_jct']
    form = {
        'context_id': current.room_id, 'context_type': 1, 'ruid': current.anchor_id,
        'goods_id': current.goods_id, 'goods_num': 1, 'pay_gold': cost, 'platform': 'pc',
        'biz_extra': json.dumps({'msg': message, 'level': tier.level, 'trans_key': '',
                                 'biz_id': tier.id, 'sc_image_id': 0}, ensure_ascii=False),
        'csrf': csrf, 'csrf_token': csrf, 'visit_id': '',
    }
    try:
        response = requests.post(BASE + ORDER_PATH, data=form, cookies=dict(cookies),
                                 headers={**HEADERS, 'Origin': 'https://live.bilibili.com',
                                          'Referer': f'https://live.bilibili.com/{current.room_id}'},
                                 timeout=10, allow_redirects=False)
        if not 200 <= response.status_code < 300:
            raise ValueError('unexpected SC order HTTP status')
        payload = response.json()
    except (requests.RequestException, ValueError) as error:
        raise GiftSendError(UNCERTAIN, uncertain=True) from error
    if not isinstance(payload, dict) or type(payload.get('code')) is not int:
        raise GiftSendError(UNCERTAIN, uncertain=True)
    code = payload['code']
    if code:
        message = '电池余额不足' if code == 1300012 else payload.get('message') or payload.get('msg')
        raise GiftSendError(str(message or 'B 站未接受醒目留言订单'), login_required=code in (3, -101, -111))
    data = payload.get('data')
    status = data.get('status') if isinstance(data, dict) else None
    if status in (3, 12):
        raise GiftSendError('B 站返回支付失败')
    order_id = data.get('order_id') if isinstance(data, dict) else None
    if (type(status) is not int or status not in (2, 4, 5)
            or type(order_id) not in (str, int) or not str(order_id).strip()):
        raise GiftSendError(UNCERTAIN, uncertain=True)
    return SuperChatReceipt(str(order_id), pending=status != 5)
