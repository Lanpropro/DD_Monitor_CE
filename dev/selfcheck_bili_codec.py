"""离线自检：B站取流按设置的编码要流（H.264 优先 FLV，也支持原生 HLS）。

全部打桩，不联网。
"""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock, call, patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
os.environ["DDM_NO_SAVE"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QWidget

from ddm import bili
from ddm import player as player_module

AVC_ACCEPT = [10000, 400, 250]
HEVC_ACCEPT = [10000, 400, 250]
#: AV1 实测就是比 H.264 少一档（720P 取不到），档位必须跟编码走。
AV1_ACCEPT = [10000, 400]


def response(data):
    return Mock(json=Mock(return_value=data))


def _stream(protocol: str, codec: str, accepted: list, base_url: str, host: str) -> dict:
    return {"protocol_name": protocol, "format": [{"codec": [{
        "codec_name": codec, "accept_qn": list(accepted), "current_qn": 10000,
        "base_url": base_url, "url_info": [{"host": host, "extra": ""}],
    }]}]}


def app_payload(avc=AVC_ACCEPT, hevc=HEVC_ACCEPT, av1=AV1_ACCEPT) -> dict:
    """H.264 给 FLV + HLS 两条通道，HEVC / AV1 只有 HLS（和真实接口一致）。"""
    streams = [_stream("http_stream", "avc", avc, "/avc.flv", "https://cdn-avc")]
    if hevc:
        streams.append(_stream("http_hls", "hevc", hevc, "/hevc.m3u8", "https://cdn-hevc"))
    if av1:
        streams.append(_stream("http_hls", "av1", av1, "/av1.m3u8", "https://cdn-av1"))
    return {"code": 0, "data": {"playurl_info": {"playurl": {
        "g_qn_desc": [{"qn": 10000, "desc": "原画"}, {"qn": 400, "desc": "蓝光"},
                      {"qn": 250, "desc": "超清"}],
        "stream": streams,
    }}}}


def check_codec_param() -> None:
    """接口的 codec 参数：0/1/2，默认必须是 avc（老调用点行为不变）。"""
    for codec, param in (("avc", 0), ("hevc", 1), ("av1", 2)):
        with patch.object(bili.requests, "get", return_value=response(app_payload())) as get:
            bili._app_play_info("1001", 10000, codec)
        assert get.call_args.kwargs["params"]["codec"] == param, codec
        assert "getRoomPlayInfo" in get.call_args.args[0]
    with patch.object(bili.requests, "get", return_value=response(app_payload())) as get:
        bili._app_play_info("1001", 10000)
    assert get.call_args.kwargs["params"]["codec"] == 0, "默认必须是 H.264"


def check_channel_name() -> None:
    """通道名：H.264 是 app（直连），HEVC / AV1 带 -hls 后缀（要转封装）。"""
    assert bili.is_hls_profile("app") is False
    assert bili.is_hls_profile("web") is False
    for codec in ("hevc", "av1"):
        profile = bili._app_profile(codec)
        assert profile == f"app-hls-{codec}", profile
        assert bili.HLS_SUFFIX in profile and bili.is_hls_profile(profile)
    assert bili._app_profile("avc") == "app"
    # 平台插件的通道名由插件作者定，可能凑巧带 hls —— 不归 B 站这条规则管。
    for profile in ("huya-hls", "my-hls-1", "douyu", "huya"):
        assert bili.is_hls_profile(profile) is False, profile
    for profile in ("app-plugin-hls-hevc", "web-custom-av1", "app-hls-unknown"):
        assert not bili.is_hls_profile(profile) and bili.codec_from_profile(profile) == ""


def check_codec_from_profile() -> None:
    """通道名 -> 编码：录制和播放器都靠它挑容器。"""
    assert bili.codec_from_profile("app-hls-hevc") == "hevc"
    assert bili.codec_from_profile("app-hls-av1") == "av1"
    assert bili.codec_from_profile("app") == "avc"
    assert bili.codec_from_profile("web") == "avc"
    assert bili.codec_from_profile("web-hls") == "", "没写编码的 HLS 通道不猜"
    assert bili.codec_from_profile("huya") == "", "平台插件的通道不是 B 站流"
    for profile in ("huya-av1", "douyu-hevc", "hevc", "av1", "huya-hls-av1"):
        assert bili.codec_from_profile(profile) == "", profile
    assert bili.codec_from_profile("") == ""


def check_app_urls() -> None:
    """取地址：avc 挑 FLV，hevc / av1 挑 HLS，绝不串味。"""
    payload = response(app_payload())
    with patch.object(bili.requests, "get", return_value=payload):
        assert list(bili._app_play_urls("1001", 10000, "avc")) == [(["https://cdn-avc/avc.flv"], 10000, "app")]
        assert list(bili._app_play_urls("1001", 10000, "hevc")) == [(["https://cdn-hevc/hevc.m3u8"], 10000, "app-hls-hevc")]
        assert list(bili._app_play_urls("1001", 10000, "av1")) == [(["https://cdn-av1/av1.m3u8"], 10000, "app-hls-av1")]
    mismatched = _stream("http_stream", "hevc", HEVC_ACCEPT, "/hevc.flv", "https://cdn-hevc")
    assert bili._app_codec_entry(mismatched, "avc") is None
    legacy = _stream("http_stream", "avc", AVC_ACCEPT, "/avc.flv", "https://cdn-avc")
    del legacy["format"][0]["codec"][0]["codec_name"]
    entry = bili._app_codec_entry(legacy, "avc")
    assert entry is not None and entry["base_url"] == "/avc.flv"
    # 底层严格选编码，由 play_url 负责回退并标记实际通道。
    with patch.object(bili.requests, "get", return_value=response(app_payload(hevc=[], av1=[]))):
        try:
            list(bili._app_play_urls("1001", 10000, "hevc"))
        except bili.CodecUnavailable as error:
            assert "hevc" in str(error)
        else:
            raise AssertionError("没有 HEVC 通道时必须报错")


def check_reconnect_cdn() -> None:
    old = "https://old.test/live.flv?new=1"
    backup = "https://backup.test/live.flv"
    hls = "https://other.test/live.m3u8"
    # A new response can put the failed host at the rotated offset.
    for groups, outcomes, expected, actual in (
        ([([backup, old], 10000, "app")], [True], [backup], 10000),
        ([([backup, old], 10000, "app")], [False, True], [backup, old], 10000),
        ([([old], 10000, "app"), ([hls], 10000, "app-hls-avc")], [True], [hls], 10000),
        ([([old], 10000, "app"), ([hls], 400, "app-hls-avc")], [True], [old], 10000),
        ([([backup], 400, "app"), ([hls], 10000, "app-hls-avc")], [True], [hls], 10000),
        ([([old], 400, "app"), ([hls], 250, "app-hls-avc")], [True], [old], 400),
    ):
        resolver = bili.StreamResolver("1001", 10000, source_offset=1)
        resolver.avoid_host = "old.test"
        results = []
        resolver.resolved.connect(lambda *values: results.append(values))
        with patch.object(bili, "_app_play_urls", return_value=groups) as app, \
                patch.object(bili, "_fetchable", side_effect=outcomes) as fetch, \
                patch.object(bili, "room_quality_options", return_value=[]):
            resolver.run()
        app.assert_called_once_with("1001", 10000, "avc")
        assert [c.args[0] for c in fetch.call_args_list] == expected
        assert results[0][1:3] == (expected[-1], actual)
        assert resolver.quality == 10000


def check_play_url() -> None:
    """支持所选编码时保留原通道和请求头。"""
    # A usable current tier must not mask the requested tier on another route.
    lower = (['https://app/low'], 250, 'app')
    higher = (['https://app/high'], 400, 'app-hls-avc')
    with patch.object(bili, '_app_play_urls', autospec=True, return_value=[lower, higher]) as app, \
            patch.object(bili, '_web_play_urls', autospec=True, return_value=[(['https://web/high'], 400, 'web')]) as web, \
            patch.object(bili, '_fetchable', return_value=True):
        assert bili.play_url('1001', 400)[1:3] == (250, 'app')
        assert bili.play_url('1001', 400, prefer_requested_quality=True)[1:3] == (400, 'app-hls-avc')
        web.assert_not_called()
        app.return_value = [lower]
        resolver = bili.StreamResolver('1001', 400)
        resolver.prefer_requested_quality = True
        results = []
        resolver.resolved.connect(lambda *values: results.append(values))
        with patch.object(bili, 'room_quality_options', return_value=[]):
            resolver.run()
        assert results[0][1:4] == ('https://web/high', 400, 'web')
        web.return_value = []
        assert bili.play_url('1001', 400, prefer_requested_quality=True)[1:3] == (250, 'app')
    payload = response(app_payload())
    no_web = patch.object(bili, "_web_play_urls",
                          side_effect=AssertionError("HEVC/AV1 不得退回 web 接口"))
    with patch.object(bili.requests, "get", return_value=payload), \
            patch.object(bili, "_fetchable", return_value=True), no_web:
        hevc = bili.play_url("1001", 10000, codec="hevc")
        av1 = bili.play_url("1001", 10000, codec="av1")
        avc = bili.play_url("1001", 10000, codec="avc")
    assert hevc[0] == "https://cdn-hevc/hevc.m3u8" and hevc[2] == "app-hls-hevc"
    assert av1[0] == "https://cdn-av1/av1.m3u8" and av1[2] == "app-hls-av1"
    assert bili.is_hls_profile(hevc[2]) and bili.is_hls_profile(av1[2])
    assert avc[0] == "https://cdn-avc/avc.flv" and avc[2] == "app"
    assert not bili.is_hls_profile(avc[2])

    # 默认值（不传 codec）就是老行为：H.264 的 FLV 通道。
    with patch.object(bili.requests, "get", return_value=payload), \
            patch.object(bili, "_fetchable", return_value=True) as fetch:
        default = bili.play_url("1001", 10000)
        assert fetch.called
    assert default[0] == "https://cdn-avc/avc.flv" and default[2] == "app"
    assert default[3] == bili.STREAM_APP, "FLV 通道的请求头不能变"


def check_avc_hls_only_room() -> None:
    # 22833739 exposes AVC and HEVC on fMP4 HLS, with no http_stream.
    # Protocol metadata is authoritative even when a URL has no .m3u8 suffix.
    hls = _stream('http_hls', 'avc', [10000, 250], '/playlist?token=fixture', 'https://cdn-avc')
    hevc = _stream('http_hls', 'hevc', [10000, 250], '/hevc.m3u8', 'https://cdn-hevc')
    play = {'g_qn_desc': [{'qn': 10000, 'desc': '原画'}, {'qn': 250, 'desc': '超清'}],
            'stream': [hevc, hls]}
    with patch.object(bili, '_app_play_info', return_value=play), \
            patch.object(bili, '_fetchable', return_value=True), \
            patch.object(bili, '_web_play_urls', side_effect=AssertionError('Do not fall back to legacy web')):
        result = bili.play_url('22833739', 250, codec='avc')
        assert result == ('https://cdn-avc/playlist?token=fixture', 10000, 'app-hls-avc', bili.STREAM_APP)
        assert bili.is_hls_profile(result[2]) and bili.codec_from_profile(result[2]) == 'avc'
        assert [option['qn'] for option in bili.room_quality_options('22833739', 'avc')] == [10000, 250]
        resolver = bili.StreamResolver('22833739', 250, codec='avc')
        resolved, failed = [], []
        resolver.resolved.connect(lambda *args: resolved.append(args))
        resolver.failed.connect(lambda *args: failed.append(args))
        resolver.run()
        assert len(resolved) == 1 and not failed and resolved[0][3] == 'app-hls-avc'
        assert resolver.source_codec == 'avc'
        assert [option['qn'] for option in resolved[0][4]] == [10000, 250]
        play['stream'].append(_stream('http_stream', 'avc', [250], '/preferred.flv', 'https://cdn-flv'))
        assert bili.play_url('22833739', 250, codec='avc')[2] == 'app', 'FLV remains preferred regardless of API order'
        assert [option['qn'] for option in bili.room_quality_options('22833739', 'avc')] == [250]


def check_avc_hls_fallback() -> None:
    flv_a = 'https://flv-a/live.flv'
    flv_b = 'https://flv-b/live.flv'
    hls_url = 'https://hls-avc/playlist'
    web_url = 'https://web/live.flv'
    flv = _stream('http_stream', 'avc', [250], '/live.flv', 'https://flv-a')
    flv_entry = flv['format'][0]['codec'][0]
    flv_entry['current_qn'] = 250
    flv_entry['url_info'].append({'host': 'https://flv-b', 'extra': ''})
    hls = _stream('http_hls', 'avc', [400], '/playlist', 'https://hls-avc')
    hls['format'][0]['codec'][0]['current_qn'] = 400
    hevc = _stream('http_hls', 'hevc', [10000], '/playlist', 'https://hls-hevc')
    play = {'g_qn_desc': [{'qn': 400, 'desc': '蓝光'}, {'qn': 250, 'desc': '超清'}],
            'stream': [hevc, hls, flv]}
    app_attempts = [call(url, bili.STREAM_APP) for url in (flv_b, flv_a, hls_url)]
    with patch.object(bili, '_app_play_info', return_value=play) as app, \
            patch.object(bili, '_web_play_urls', autospec=True,
                         side_effect=AssertionError('不应退回 web')) as web, \
            patch.object(bili, '_fetchable', side_effect=[False, False, True]) as fetch:
        result = bili.play_url('1001', 250, source_offset=1)
    assert result == (hls_url, 400, 'app-hls-avc', bili.STREAM_APP)
    assert fetch.call_args_list == app_attempts
    app.assert_called_once_with('1001', 250, 'avc')
    web.assert_not_called()

    with patch.object(bili, '_app_play_info', return_value=play), \
            patch.object(bili, '_web_play_urls', return_value=[([web_url], 250, 'web')]) as web, \
            patch.object(bili, '_fetchable', side_effect=[False, False, False, True]) as fetch:
        assert bili.play_url('1001', 250, source_offset=1) == (web_url, 250, 'web', bili.STREAM_WEB)
    assert fetch.call_args_list == app_attempts + [call(web_url, bili.STREAM_WEB)]
    web.assert_called_once_with('1001', 250, 'avc')

    cancelled = False

    def cancel_on_last_flv(url, _headers):
        nonlocal cancelled
        cancelled = url == flv_a
        return False

    with patch.object(bili, '_app_play_info', return_value=play), \
            patch.object(bili, '_web_play_urls') as web, \
            patch.object(bili, '_fetchable', side_effect=cancel_on_last_flv) as fetch:
        try:
            bili.play_url('1001', 250, cancelled=lambda: cancelled, source_offset=1)
        except bili.Cancelled:
            pass
        else:
            raise AssertionError('FLV 探测期间取消后不应尝试 HLS')
    assert fetch.call_args_list == app_attempts[:2]
    web.assert_not_called()

    resolver = bili.StreamResolver('1001', 250)
    resolved, failed = [], []
    resolver.resolved.connect(lambda *args: resolved.append(args))
    resolver.failed.connect(lambda *args: failed.append(args))
    with patch.object(bili, '_app_play_info', return_value=play), \
            patch.object(bili, '_fetchable', side_effect=lambda url, _headers: url == hls_url):
        resolver.run()
    assert not failed and len(resolved) == 1
    assert resolved[0][1:4] == (hls_url, 400, 'app-hls-avc')
    assert [option['qn'] for option in resolved[0][4]] == [400]

    # 主播偏好档位重新取流后也可能切到 HLS，菜单应跟随最终通道。
    flv_entry['accept_qn'] = [400, 250]
    resolved.clear()
    resolver.streamer_height = 0
    with patch.object(bili, '_app_play_info', return_value=play), \
            patch.object(bili, '_fetchable', side_effect=[True, False, False, True]):
        resolver.run()
    assert not failed and len(resolved) == 1 and resolver.applied_streamer_quality
    assert resolved[0][1:4] == (hls_url, 400, 'app-hls-avc')
    assert [option['qn'] for option in resolved[0][4]] == [400]


def check_codec_fallback() -> None:
    for codec in ("hevc", "av1"):
        with patch.object(bili.requests, "get",
                          return_value=response(app_payload(hevc=[], av1=[]))) as get, \
                patch.object(bili, "_fetchable", return_value=True) as fetch:
            result = bili.play_url("1001", 10000, codec=codec)
        assert result == ("https://cdn-avc/avc.flv", 10000, "app", bili.STREAM_APP)
        assert [call.kwargs["params"]["codec"] for call in get.call_args_list] == [
            bili.CODEC_PARAM[codec], 0]
        assert fetch.call_args.args[1] == bili.STREAM_APP
        assert not bili.is_hls_profile(result[2])

    # 同时测试空流响应，以及另一个支持 AV1 的房间不受回退影响。
    with patch.object(bili.requests, "get", side_effect=[
            response({"code": 0, "data": {}}), response(app_payload()),
            response(app_payload())]) as get, \
            patch.object(bili, "_fetchable", return_value=True):
        missing = bili.play_url("1001", 10000, codec="av1")
        supported = bili.play_url("1002", 10000, codec="av1")
    assert missing[2] == "app" and supported[2] == "app-hls-av1"
    assert [call.kwargs["params"]["codec"] for call in get.call_args_list] == [2, 0, 2]

    # H.264 的 app 接口也不可用时，仍可走原有 web 备用通道与对应请求头。
    with patch.object(bili, "_app_play_info", return_value={}), \
            patch.object(bili, "_web_play_urls", return_value=[
                (["https://web-a/live.flv", "https://web-b/live.flv"], 250, "web")]) as web, \
            patch.object(bili, "_fetchable", return_value=True) as fetch:
        result = bili.play_url("1001", 400, codec="av1", source_offset=1)
    assert result == ("https://web-b/live.flv", 250, "web", bili.STREAM_WEB)
    assert web.call_args.args == ("1001", 400, "avc")
    assert fetch.call_args.args[1] == bili.STREAM_WEB

    for failure in (bili.requests.Timeout("timeout"),
                    response({"code": -400, "message": "bad request"})):
        with patch.object(bili.requests, "get", side_effect=[failure]) as get, \
                patch.object(bili, "_fetchable") as fetch:
            try:
                bili.play_url("1001", 10000, codec="av1")
            except RuntimeError as error:
                assert "AV1" in str(error)
            else:
                raise AssertionError("网络或 API 错误应保留原重连处理")
        assert get.call_count == 1
        fetch.assert_not_called()

    with patch.object(bili.requests, "get", return_value=response(app_payload())) as get, \
            patch.object(bili, "_fetchable", return_value=False):
        try:
            bili.play_url("1001", 10000, codec="av1")
        except RuntimeError as error:
            assert "CDN" in str(error)
        else:
            raise AssertionError("CDN 错误不能改变编码")
    assert get.call_count == 1

    with patch.object(bili, "_app_play_info", return_value={}) as app, \
            patch.object(bili, "_web_play_urls", autospec=True,
                         side_effect=RuntimeError("offline")) as web:
        try:
            bili.play_url("1001", 10000, codec="av1")
        except RuntimeError:
            pass
        else:
            raise AssertionError("所有通道都不可用时应报错收尾")
    assert app.call_count == 2 and web.call_count == 1, "回退必须有限，不循环请求"

    cancelled = Mock(side_effect=[False, True])
    with patch.object(bili, "_app_play_info", return_value={}) as app:
        try:
            bili.play_url("1001", 10000, codec="av1", cancelled=cancelled)
        except bili.Cancelled:
            pass
        else:
            raise AssertionError("取消后不能启动回退请求")
    assert app.call_count == 1


def check_quality_options() -> None:
    """档位必须跟同一个编码走，且 HEVC/AV1 不许拿 web 接口（只有 H.264）的档位。"""
    payload = response(app_payload())
    with patch.object(bili.requests, "get", return_value=payload) as get:
        avc = bili.room_quality_options("1001", "avc")
        hevc = bili.room_quality_options("1001", "hevc")
        av1 = bili.room_quality_options("1001", "av1")
    assert [item["qn"] for item in avc] == [10000, 400, 250]
    assert [item["qn"] for item in hevc] == HEVC_ACCEPT
    assert [item["qn"] for item in av1] == AV1_ACCEPT, "AV1 只能列出自己的档位"
    assert 250 not in [item["qn"] for item in av1], "AV1 没有 720P"
    assert get.call_count == 3
    assert all("getRoomPlayInfo" in call.args[0] for call in get.call_args_list), \
        "HEVC/AV1 不能回退到 web 老接口"
    assert [call.kwargs["params"]["codec"] for call in get.call_args_list] == [0, 1, 2]

    # 房间完全没有 AV1 时返回空表（不回退），默认仍是 H.264 的老行为。
    with patch.object(bili.requests, "get",
                      return_value=response(app_payload(av1=[]))) as get:
        assert bili.room_quality_options("1001", "av1") == []
    assert get.call_count == 1 and "getRoomPlayInfo" in get.call_args.args[0]
    with patch.object(bili.requests, "get", return_value=response(app_payload())) as get:
        assert [item["qn"] for item in bili.room_quality_options("1001")] == [10000, 400, 250]
    assert get.call_args.kwargs["params"]["codec"] == 0


def check_4k_quality() -> None:
    from ddm.widgets import Tile

    for codec, protocol in (('avc', 'http_stream'), ('hevc', 'http_hls'), ('av1', 'http_hls')):
        info = {'g_qn_desc': [{'qn': 20000, 'desc': '4K'}, {'qn': 10000, 'desc': '原画'}],
                'stream': [_stream(protocol, codec, [20000], '/4k', 'https://fixture.invalid')]}
        info['stream'][0]['format'][0]['codec'][0]['current_qn'] = 20000
        with patch.object(bili, '_app_play_info', return_value=info) as lookup, \
                patch.object(bili, '_fetchable', return_value=True):
            options = bili.room_quality_options('24', codec)
            assert options == [{'qn': 20000, 'desc': '4K'}]
            resolver = bili.StreamResolver('24', 20000, codec=codec, strict_codec=True)
            resolved, failed = [], []
            resolver.resolved.connect(lambda *args, target=resolved: target.append(args))
            resolver.failed.connect(lambda *args, target=failed: target.append(args))
            resolver.run()
            assert resolved and not failed, 'A verified 4K tier must satisfy the original-or-higher gate'
            assert resolved[0][2] == 20000 and resolved[0][4] == options
            assert any(call.args[1:3] == (20000, codec) for call in lookup.call_args_list)
        # Descriptions alone are not capabilities: anonymous responses can list 4K but omit its stream.
        info['stream'][0]['format'][0]['codec'][0]['accept_qn'] = [10000]
        with patch.object(bili, '_app_play_info', return_value=info):
            assert all(option['qn'] != 20000 for option in bili.room_quality_options('24', codec))
    tile = Tile({'room_id': '24', 'live': True})
    try:
        tile.set_quality(20000)
        assert tile._quality_name(20000) == '4K', 'Do not display the quality ID as 20000P'
        tile.set_actual_quality(250)
        assert '4K' in tile.quality_button.toolTip() and '720' in tile.quality_button.toolTip()
    finally:
        tile.close()


def check_resolver() -> None:
    """取流线程要把 codec 透传给取流和档位两处。"""
    for codec, profile in (("avc", "app"), ("hevc", "app-hls-hevc"), ("av1", "app-hls-av1")):
        resolved = []
        resolver = bili.StreamResolver("1001", 10000, codec=codec)
        resolver.resolved.connect(lambda *args, results=resolved: results.append(args))
        with patch.object(bili, "play_url", return_value=(
                "http://cdn/x", 10000, profile, bili.STREAM_APP)) as play, \
                patch.object(bili, "room_quality_options",
                             return_value=[{"qn": 10000, "desc": "原画"}]) as options:
            resolver.run()
        assert play.call_args.kwargs["codec"] == codec
        assert options.call_args.args[1] == codec
        assert resolved[0][3] == profile, "通道名要带出去（信号参数个数不变）"
        assert len(resolved[0]) == 5
    assert bili.StreamResolver("1001").codec == "avc", "默认必须是 avc"
    assert bili.StreamResolver("1001", codec="garbage").codec == "avc"

    resolver = bili.StreamResolver("1001", 10000, codec="av1")
    resolved = []
    failed = []
    resolver.resolved.connect(lambda *args, results=resolved: results.append(args))
    resolver.failed.connect(lambda *args: failed.append(args))
    with patch.object(bili.requests, "get",
                      return_value=response(app_payload(hevc=[], av1=[]))), \
            patch.object(bili, "_fetchable", return_value=True):
        resolver.run()
    assert not failed and len(resolved) == 1, "缺少 AV1 必须直接成功，不能触发失败重连"
    assert resolved[0][3] == "app" and resolver.headers == bili.STREAM_APP
    assert [option["qn"] for option in resolved[0][4]] == AVC_ACCEPT, "档位必须跟实际 H.264 走"
    assert resolver.codec == "av1", "回退不能改写用户的首选编码"

    preview = bili.StreamResolver("1001", 10000, codec="av1", preview=True)
    with patch.object(bili.requests, "get",
                      return_value=response(app_payload(hevc=[], av1=[]))), \
            patch.object(bili, "_fetchable", return_value=True), \
            patch.object(bili, "room_quality_options") as options:
        preview.run()
    options.assert_not_called()


def check_player_container(application) -> None:
    """编码交给 libmpv；虎牙沿用 HTTP 入口代理，不引入 FFmpeg 播放中继。"""
    video = QWidget()
    core = Mock()
    with patch.object(player_module.TilePlayer, "bind"):
        tile_player = player_module.TilePlayer(video)
        tile_player.player = core
        try:
            for profile in ("app", "app-hls-avc", "app-hls-hevc", "app-hls-av1", "web-hls", "huya", "douyu", "douyin"):
                tile_player.play("https://cdn.test/live.m3u8", profile, {"User-Agent": "test"})
                if profile == "huya":
                    assert tile_player._hls_proxy is not None
                    playback_url = tile_player._hls_proxy.url
                    assert playback_url.startswith("http://127.0.0.1:")
                else:
                    assert tile_player._hls_proxy is None
                    playback_url = "https://cdn.test/live.m3u8"
                assert tile_player._media == playback_url
                core.command.assert_called_with("loadfile", playback_url, "replace")
                assert core.http_header_fields == ["User-Agent: test"]
        finally:
            tile_player.release()
            video.close()


def check_app_wiring(application) -> None:
    """主窗口接线：设置里的编码进 StreamResolver，取回后写回格子和播放器。"""
    from PySide6.QtCore import QThread, Signal

    from ddm import app as app_module
    from ddm.app import MainWindow

    seen = []

    class Resolver(QThread):
        resolved = Signal(str, str, int, str, list)
        failed = Signal(str, str)

        def __init__(self, room_id, quality, parent=None, **kwargs):
            super().__init__(parent)
            seen.append(kwargs)
            self.headers = {}

        def is_cancelled(self):
            return True              # 不真的启动线程

        def cancel(self):
            pass

        def start(self):
            pass

    room = {"room_id": "1001", "uname": "测试", "title": "", "live": True, "quality": 10000}
    state = {"plugins_enabled": [], "settings": {"bili_codec": "av1",
             "recording_enabled": False, "recording_replay_enabled": False,
             "preview_on_hover": False, "danmaku_enabled": False, "auto_quality": False}}
    with patch("ddm.app.QTimer.singleShot"), patch.object(MainWindow, "sync_danmaku"), \
            patch.object(MainWindow, "refresh_status"), patch.object(MainWindow, "refresh_stats"), \
            patch.object(app_module, "StreamResolver", Resolver):
        window = MainWindow([dict(room)], [dict(room)], layout_id="1x1", state=state)
        window.show()
        application.processEvents()
        try:
            tile = window.wall.tiles[0]
            window.start_tile(tile)
            assert seen and seen[-1]["codec"] == "av1", "内置取流要带上设置里的编码"
            plugin = Mock(kind="huya")
            with patch.object(window.plugins, "platform_for", return_value=plugin):
                window.start_tile(tile)
            assert seen[-1]["codec"] == "av1", "平台插件也应接收全局偏好并由取流层映射"

            # 取流回来：格子和播放器都要记下这一路的编码（录像靠它挑容器）。
            with patch.object(player_module.TilePlayer, "play"), \
                    patch.object(MainWindow, "_sync_replay_scope"), \
                    patch.object(window.recorder, "on_resolved"):
                window._play_on(tile, "http://127.0.0.1:9/hevc.m3u8", 10000, "app-hls-hevc",
                                [], headers=bili.STREAM_APP, room_id="1001",
                                requested_quality=10000)
            assert tile.stream_codec == "hevc" and window.players[tile].stream_codec == "hevc"
            assert tile.stream_profile == "app-hls-hevc"
            assert window.current_state() is not None
        finally:
            window.close()
            application.processEvents()

    # 设置里改了编码要重新取流（改的是流的编码，不重取不生效）。
    from ddm.dialogs import SettingsDialog as RealSettingsDialog
    restarted = []
    state = dict(state)
    state["settings"] = {"bili_codec": "avc"}
    with patch("ddm.app.QTimer.singleShot"), patch.object(MainWindow, "sync_danmaku"), \
            patch.object(MainWindow, "refresh_status"), patch.object(MainWindow, "refresh_stats"):
        window = MainWindow([dict(room)], [dict(room)], layout_id="1x1", state=state)
        try:
            window.plugins.enabled = set()
            with patch.object(window, "start_tile", side_effect=restarted.append), \
                    patch.object(app_module, "SettingsDialog") as dialog:
                # 假对话框的 Accepted 要跟真的一样是 1，open_settings 拿它比对 exec()
                dialog.Accepted = dialog.return_value.Accepted = int(RealSettingsDialog.DialogCode.Accepted)
                dialog.return_value.exec.return_value = int(RealSettingsDialog.DialogCode.Accepted)
                dialog.return_value.settings.return_value = {"bili_codec": "hevc"}
                dialog.return_value.shortcuts.return_value = {}
                dialog.return_value.enabled_plugins.return_value = []
                dialog.return_value.restart_requested = False
                dialog.return_value.update_page.install_requested = False
                dialog.return_value._loaded_pages = {}
                with patch.object(app_module.config_module, "save"):
                    window.open_settings()
            assert window.settings["bili_codec"] == "hevc"
            assert restarted == [window.wall.tiles[0]], "编码改了要重新取流"
        finally:
            window.close()
            application.processEvents()


def check_guard_viewing_access() -> None:
    denied = {"code": 1005, "data": {"permission": 0}, "message": "请先登录"}
    rights = dict(denied, code=5001, message="当前账号不具备观看权限")
    anonymous_guard = dict(denied, message="本场直播需要登录后开通大航海观看")
    scenarios = (
        ([anonymous_guard], "请登录具备观看资格"),
        ([rights, {"code": 5001, "data": {"source": 3}}], "当前账号不具备观看资格"),
        ([denied, {"code": 1005, "data": {"source": 1}}], ""),
        ([denied, {"code": 0, "data": {"source": 2}}], ""),
        ([{"code": 1005, "message": "请先登录"}], ""),
        ([{"code": 0, "data": {"permission": 1}, "message": "大航海限定观看"}], ""),
        ([{"code": 1005, "data": {"permission": False}}], ""),
        ([{"code": -352, "message": "请求受限"}], ""),
        ([["not an object"]], ""),
    )
    for payloads, expected in scenarios:
        with (
            patch.object(bili, "_cookies", return_value={"SESSDATA": "offline-fixture"}),
            patch.object(bili.requests, "get", side_effect=[response(item) for item in payloads]) as get,
        ):
            actual = bili.guard_viewing_message("1001")
        assert (expected in actual and "大航海限定" in actual) if expected else actual == ""
        assert get.call_count == len(payloads)
        assert get.call_args_list[0].args[0].endswith("/av/v1/PayLive/liveValidate")
        if len(payloads) == 2:
            assert get.call_args_list[1].args[0].endswith("/xlive/web-ucenter/v1/payPlay/getInfo")
        for request in get.call_args_list:
            assert request.kwargs["params"] == {"room_id": "1001", "platform": "pc"}
            assert request.kwargs["cookies"] == {"SESSDATA": "offline-fixture"}
    with patch.object(bili.requests, "get", side_effect=bili.requests.Timeout):
        assert bili.guard_viewing_message("1001") == ""
    with patch.object(bili.requests, "get", return_value=response(denied)) as get:
        assert bili.guard_viewing_message("1001", cancelled=lambda: True) == ""
        get.assert_called_once()


def check_guard_resolver() -> None:
    # Exhaust both normal playback routes, then run the same worker the wall uses.
    payloads = (
        {"code": 0, "data": {"playurl_info": None}},
        {"code": 0, "data": {"durl": [{"url": "https://offline.invalid/flv"}]}},
        {"code": 1005, "message": "本场直播需要登录后开通大航海观看", "data": {"permission": 0}},
    )
    worker = bili.StreamResolver("1001")
    failures = []
    worker.failed.connect(lambda *args: failures.append(args))
    with (
        patch.object(bili.requests, "get", side_effect=[response(item) for item in payloads]) as get,
        patch.object(bili, "_fetchable", return_value=False),
    ):
        worker.run()
    assert [call.args[0].rsplit("/", 1)[1] for call in get.call_args_list] == [
        "getRoomPlayInfo", "playUrl", "liveValidate"]
    assert "大航海限定" in worker.failure_user_message and not worker.login_required
    assert len(failures) == 1 and "地址不可用" in failures[0][1]

    for strict in (False, True):
        worker = bili.StreamResolver("1001", strict_codec=strict)
        error = bili.PlaySourcesUnavailable("普通取流失败")
        with (
            patch.object(bili, "play_url", side_effect=error),
            patch.object(bili, "guard_viewing_message", return_value="") as check,
        ):
            worker.run()
        assert check.call_count == (0 if strict else 1)
        assert worker.failure_user_message == ""


def check_missing_live_sources() -> None:
    for statuses, guard, expected in (
        ((404, 410, 404), '', True),
        ((404, 403, 404), '', False),
        ((404, 500, 404), '', False),
        ((404, 404, 404), '大航海限定', False),
    ):
        replies = [Mock(status_code=status, iter_content=lambda _: iter(())) for status in statuses]
        worker = bili.StreamResolver('1001')
        with (
            patch.object(bili, '_app_play_urls', lambda *_: [(['a', 'b'], 250, 'app')]),
            patch.object(bili, '_web_play_urls', lambda *_: [(['c'], 250, 'web')]),
            patch.object(bili.requests, 'get', side_effect=replies),
            patch.object(bili, 'guard_viewing_message', return_value=guard),
        ):
            worker.run()
        assert worker.sources_gone is expected and not worker.live_ended, (statuses, guard)
        assert worker.failure_user_message == guard
        for reply in replies:
            reply.close.assert_called_once()


def check_guard_preview_feedback() -> None:
    from types import SimpleNamespace
    from ddm.preview import HoverPreview

    set_hint = Mock()
    preview = SimpleNamespace(_generation=2, _ready_to_show=False, sidebar=SimpleNamespace(collapsed=False),
                              _item=SimpleNamespace(thumb=SimpleNamespace(set_hint=set_hint)))
    HoverPreview._on_failed(preview, 1, "1001", "stale failure", True)
    assert not hasattr(preview, "_pending_failure")
    HoverPreview._on_failed(preview, 2, "1001", "private failure", True)
    set_hint.assert_not_called()
    preview._ready_to_show = True
    HoverPreview._on_failed(preview, *preview._pending_failure)
    set_hint.assert_called_once_with("大航海限定")
    HoverPreview._on_failed(preview, 2, "1001", "ordinary failure")
    set_hint.assert_called_with("取流失败")


def check_strict_codec() -> None:
    with patch.object(bili, "_app_play_info", return_value=app_payload(hevc=[], av1=[])) as info, \
            patch.object(bili, "_web_play_urls") as web, patch.object(bili, "_fetchable") as fetch:
        try:
            bili.play_url("1001", codec="av1", allow_codec_fallback=False)
        except bili.CodecUnavailable:
            pass
        else:
            raise AssertionError("严格探测不得用 H.264 替换缺失的 AV1")
        assert info.call_count == 1
        web.assert_not_called()
        fetch.assert_not_called()
    resolver = bili.StreamResolver("1001", codec="av1", strict_codec=True)
    failed, resolved = [], []
    resolver.failed.connect(lambda *args: failed.append(args))
    resolver.resolved.connect(lambda *args, results=resolved: results.append(args))
    with patch.object(bili, "play_url", side_effect=bili.CodecUnavailable("missing")) as play:
        resolver.run()
    assert play.call_args.kwargs["allow_codec_fallback"] is False
    assert resolver.codec_unavailable and failed and not resolved


def check_original_quality_gate() -> None:
    for codec, profile in (("avc", "app"), ("hevc", "app-hls-hevc"), ("av1", "app-hls-av1")):
        for options in ([{"qn": 400, "desc": "蓝光"}], []):
            resolver = bili.StreamResolver("1001", 400, codec=codec, strict_codec=True)
            resolved, failed = [], []
            resolver.resolved.connect(lambda *args, results=resolved: results.append(args))
            resolver.failed.connect(lambda *args, errors=failed: errors.append(args))
            with patch.object(bili, "play_url", return_value=("http://cdn/x", 400, profile, {})) as play, \
                    patch.object(bili, "room_quality_options", return_value=options):
                resolver.run()
            assert failed and not resolved and not resolver.codec_unavailable
            assert "原画" in resolver.original_quality_note
            assert ("未提供" if options else "未能验证") in resolver.original_quality_note
            assert play.call_count == 1

        resolver = bili.StreamResolver("1001", 400, codec=codec, strict_codec=True)
        resolved = []
        resolver.resolved.connect(lambda *args, results=resolved: results.append(args))
        with patch.object(bili, "play_url", return_value=("http://cdn/x", 400, profile, {})), \
                patch.object(bili, "room_quality_options", return_value=[{"qn": 10000, "desc": "原画"}]):
            resolver.run()
        assert resolved and resolved[0][2] == 400 and not resolver.original_quality_note

    for codec in ("hevc", "av1"):
        resolver = bili.StreamResolver("1001", codec=codec)
        resolved = []
        resolver.resolved.connect(lambda *args, results=resolved: results.append(args))
        with patch.object(bili, "play_url", side_effect=[
                ("http://cdn/preferred", 400, bili._app_profile(codec), {}),
                ("http://cdn/default", 250, "app", bili.STREAM_APP)]) as play, \
                patch.object(bili, "room_quality_options", side_effect=[
                    [{"qn": 400, "desc": "蓝光"}], [{"qn": 10000, "desc": "原画"}]]):
            resolver.run()
        assert resolved and resolved[0][3] == "app" and resolved[0][4][0]["qn"] == 10000
        assert [call.kwargs["codec"] for call in play.call_args_list] == [codec, "avc"]
        assert resolver.headers == bili.STREAM_APP and "未提供原画" in resolver.original_quality_note

    resolver = bili.StreamResolver("1001", codec="av1")
    resolved, failed = [], []
    resolver.resolved.connect(lambda *args, results=resolved: results.append(args))
    resolver.failed.connect(lambda *args, errors=failed: errors.append(args))

    def cancelled_options(*args, profile=""):
        resolver.cancel()
        return [{"qn": 400, "desc": "蓝光"}]

    with patch.object(bili, "play_url", return_value=("http://cdn/x", 400, "app-hls-av1", {})) as play, \
            patch.object(bili, "room_quality_options", side_effect=cancelled_options):
        resolver.run()
    assert not resolved and not failed and play.call_count == 1


def check_codec_preflight(application) -> None:
    from ddm import app as app_module
    from ddm.app import MainWindow
    from ddm.dialogs import SettingsDialog
    from ddm.player import TilePlayer

    rooms = [{"room_id": str(1001 + i), "uname": f"探测{i}", "live": True, "quality": 250}
             for i in range(2)]
    state = {"plugins_enabled": [], "settings": {"bili_codec": "avc", "decode_mode": "auto",
             "recording_enabled": False, "recording_replay_enabled": False,
             "preview_on_hover": False, "auto_quality": False}}
    with patch("ddm.app.QTimer.singleShot"), patch.object(MainWindow, "sync_danmaku"), \
            patch.object(MainWindow, "refresh_status"), patch.object(MainWindow, "refresh_stats"), \
            patch.object(bili.StreamResolver, "start"), patch.object(TilePlayer, "_play_media"), \
            patch.object(bili, "room_quality_options",
                         return_value=[{"qn": 10000, "desc": "原画"}]):
        window = MainWindow(rooms, [dict(room) for room in rooms], layout_id="1x2", state=state)
        window.show()
        application.processEvents()
        first, other = window.wall.tiles[:2]
        window._set_tile_codecs(first, {"bili_codec": "av1"})
        initial = window._resolvers[first]
        with patch.object(bili, "play_url", side_effect=[
                ("http://initial/av1", 400, "app-hls-av1", bili.STREAM_APP),
                ("http://initial/avc", 250, "app", bili.STREAM_APP)]), \
                patch.object(bili, "room_quality_options", side_effect=[
                    [{"qn": 400, "desc": "蓝光"}],
                    [{"qn": qn, "desc": str(qn)} for qn in (10000, 400, 250)]]):
            initial.run()
        window._on_resolver_finished(first, initial)
        assert first.stream_codec == "avc"
        assert "未提供原画" in first.codec_probe_note and "默认 H.264" in window._codec_status(first)
        assert window._codec_settings(first)["bili_codec"] == "avc"
        assert [option["qn"] for option in first.quality_options] == [10000, 400, 250]
        first.codec_overrides = {"bili_codec": "hevc"}
        first.codec_probe_note = ""
        window._play_on(first, "http://old/hevc", 250, "app-hls-hevc")
        window._play_on(other, "http://old/avc", 250, "app")
        player = window.players[first]
        original_prop = player._prop
        for params, dimensions in (({'w': 3840, 'h': 2160}, '3840×2160'),
                                   ({'w': 1280, 'h': 720}, '1280×720'), ({}, '')):
            with patch.object(player, '_prop', side_effect=lambda name, default=None:
                              params if name == 'video-params' else original_prop(name, default)):
                status = window._codec_status(first)
                assert (f'实际分辨率：{dimensions}' in status) if dimensions else ('实际分辨率' not in status)
        window._open_tile_codecs(first)
        dialog = window._codec_dialogs[first]

        def complete(tile, *, profile=None, error=None):
            resolver = window._resolvers[tile]
            result = ("http://new/stream", 250, profile, bili.STREAM_APP)
            with patch.object(bili, "play_url", return_value=result, side_effect=error):
                resolver.run()
            window._on_resolver_finished(tile, resolver)
            return resolver

        try:
            with patch.object(player, "play") as play, patch.object(window, "_schedule_retry") as retry:
                window._set_tile_codecs(first, {"bili_codec": "av1"})
                assert window._resolvers[first].strict_codec
                assert "正在探测 AV1" in window._codec_status(first)
                assert first.stream_url == "http://old/hevc"
                play.assert_not_called()
                complete(first, error=bili.CodecUnavailable("missing"))
                play.assert_not_called()
                retry.assert_not_called()
                assert window._codec_settings(first)["bili_codec"] == "hevc"
                assert "未提供 AV1" in window._codec_status(first)
                assert "继续使用 HEVC" in window._codec_status(first)
                assert dialog.controls.bili_codec.currentData() == "hevc"
                assert not player._decoder_error and other.stream_url == "http://old/avc"

                for options in ([{"qn": 400, "desc": "蓝光"}], []):
                    window._set_tile_codecs(first, {"bili_codec": "av1"})
                    with patch.object(bili, "room_quality_options", return_value=options):
                        complete(first, profile="app-hls-av1")
                    play.assert_not_called()
                    retry.assert_not_called()
                    assert first.stream_codec == "hevc" and first.stream_url == "http://old/hevc"
                    assert "原画" in first.codec_probe_note and "未切换" in window._codec_status(first)
                    assert ("未提供原画" if options else "未能验证") in first.codec_probe_note
                    assert not player._decoder_error and other.stream_url == "http://old/avc"
                    assert dialog.controls.bili_codec.currentData() == "hevc"

                window._set_tile_codecs(first, {"bili_codec": "av1"})
                complete(first, error=RuntimeError("network unavailable"))
                play.assert_not_called()
                assert "未能验证" in first.codec_probe_note and "未提供" not in first.codec_probe_note

                window._set_tile_codecs(first, {"bili_codec": "av1"})
                complete(first, profile="app-hls-av1")
                assert play.call_count == 1 and first.stream_codec == "av1"
                assert not first.codec_probe_note
                play.reset_mock()

                window._set_tile_codecs(first, {"bili_codec": "hevc"})
                complete(first, profile="app")
                play.assert_not_called()
                assert first.stream_codec == "av1" and "未提供 HEVC" in first.codec_probe_note

                window._set_tile_codecs(first, {"bili_codec": "hevc"})
                stale = window._resolvers[first]
                window._set_tile_codecs(first, {"bili_codec": "av1"})
                stale.failed.emit("1001", "cancelled probe")
                complete(first, profile="app-hls-av1")
                assert not first.codec_probe_note and play.call_count == 1
                play.reset_mock()

                window._set_tile_codecs(first, {"bili_codec": "hevc"})
                stale = window._resolvers[first]
                window._set_tile_codecs(first, {"bili_codec": "avc"})
                stale.resolved.emit("1001", "http://stale", 250, "app-hls-hevc", [])
                play.assert_not_called()
                complete(first, profile="app")
                assert play.call_count == 1 and first.stream_codec == "avc"
                play.reset_mock()

                window._set_tile_codecs(first, {"bili_codec": "av1"})
                stale = window._resolvers[first]
                window._on_pause_toggled(first.room)
                assert first.paused and first.codec_reconnect_pending and stale.is_cancelled()
                stale.resolved.emit("1001", "http://paused", 250, "app-hls-av1", [])
                play.assert_not_called()
                window._on_pause_toggled(first.room)
                complete(first, profile="app-hls-av1")
                assert play.call_count == 1 and not first.paused
                play.reset_mock()

                window._set_tile_codecs(first, {"bili_codec": "hevc", "decode_mode": "none"})
                complete(first, error=bili.CodecUnavailable("missing"))
                assert first.stream_codec == "av1"
                assert play.call_count == 1 and play.call_args.kwargs["options"] == ("hwdec=no",)
                assert window._codec_settings(first)["bili_codec"] == "av1"

            first.codec_overrides = {}
            other.codec_overrides = {}
            window.settings.update(bili_codec="hevc", decode_mode="auto")
            window._play_on(first, "http://retained/hevc", 250, "app-hls-hevc")
            window._play_on(other, "http://retained/avc", 250, "app")
            with patch.object(app_module, "SettingsDialog") as settings:
                settings.Accepted = int(SettingsDialog.DialogCode.Accepted)
                settings.return_value.exec.return_value = int(SettingsDialog.DialogCode.Accepted)
                settings.return_value.settings.return_value = {"bili_codec": "av1"}
                settings.return_value.shortcuts.return_value = {}
                settings.return_value.enabled_plugins.return_value = []
                settings.return_value.restart_requested = False
                settings.return_value.update_page.install_requested = False
                settings.return_value._loaded_pages = {}
                window.open_settings()
            assert window._resolvers[first].strict_codec and window._resolvers[other].strict_codec
            complete(first, error=bili.CodecUnavailable("missing"))
            complete(other, profile="app-hls-av1")
            assert window.settings["bili_codec"] == "av1"
            assert window._codec_settings(first)["bili_codec"] == "hevc"
            assert other.stream_codec == "av1"

            with patch.object(player, "play") as play:
                window._set_tile_codecs(first, {"bili_codec": "avc"})
                stale = window._resolvers[first]
                first.set_room({"room_id": "2001", "live": True})
                stale.resolved.emit("1001", "http://old-room", 250, "app", [])
                stale.failed.emit("1001", "old error")
                play.assert_not_called()
                assert not first.codec_probe_note and not first.stream_url
                window.close()
                stale.resolved.emit("1001", "http://closed", 250, "app", [])
                play.assert_not_called()
        finally:
            window.close()
            application.processEvents()


def check_platform_codec_resolver() -> None:
    from types import SimpleNamespace

    from ddm.plugins import LoginRequiredError, StreamCodecUnavailable

    success = ("http://fixture/source", 1002000, "huya", {"X-Selected": "yes"}, "avc")
    for error, note in ((StreamCodecUnavailable("missing"), "HEVC 直播源不可用"),
                        (RuntimeError("CDN failed"), "HEVC 取流失败")):
        platform = SimpleNamespace(play_url_for_codec=Mock(side_effect=[error, success]),
                                   room_quality_options=Mock(return_value=None))
        resolver = bili.StreamResolver("huya:1", 1002000, platform=platform, codec="av1")
        results, failures = [], []
        resolver.resolved.connect(lambda *args, output=results: output.append(args))
        resolver.failed.connect(lambda *args, output=failures: output.append(args))
        resolver.run()
        assert results and not failures and results[0][-1] == []
        assert [call.kwargs["codec"] for call in platform.play_url_for_codec.call_args_list] == ["hevc", "avc"]
        assert resolver.source_codec == "avc" and note in resolver.codec_probe_note
        assert resolver.headers == success[3]

    ended = RuntimeError("赛事已结束")
    ended.live_ended = True
    platform = SimpleNamespace(play_url_for_codec=Mock(side_effect=ended), room_quality_options=Mock())
    resolver = bili.StreamResolver("tencent_video:fixture", platform=platform, codec="av1")
    failures = []
    resolver.failed.connect(lambda *args: failures.append(args))
    resolver.run()
    assert failures == [("tencent_video:fixture", str(ended))] and resolver.live_ended
    assert platform.play_url_for_codec.call_count == 1
    platform.room_quality_options.assert_not_called()

    timeout = RuntimeError("internal diagnostic")
    timeout.user_message = "  腾讯视频访客播放器暂未提供直播流，请稍后重试。  "
    platform = SimpleNamespace(
        play_url_for_codec=Mock(side_effect=[timeout, StreamCodecUnavailable("missing")]),
        room_quality_options=Mock(return_value=[]))
    resolver = bili.StreamResolver("tencent_video:fixture", platform=platform, codec="hevc")
    resolver.run()
    assert resolver.failure_user_message == timeout.user_message.strip()
    assert platform.play_url_for_codec.call_count == 2 and not resolver.live_ended

    for errors, login, unavailable in (([RuntimeError("network"), StreamCodecUnavailable("missing")], False, False),
                                       ([StreamCodecUnavailable("missing")] * 2, False, True),
                                       ([LoginRequiredError("login expired")], True, False)):
        platform = SimpleNamespace(play_url_for_codec=Mock(side_effect=errors),
                                   room_quality_options=Mock(return_value=[]))
        resolver = bili.StreamResolver("huya:1", platform=platform, codec="av1")
        results, failures = [], []
        resolver.resolved.connect(lambda *args, output=results: output.append(args))
        resolver.failed.connect(lambda *args, output=failures: output.append(args))
        resolver.run()
        assert not results and len(failures) == 1
        assert resolver.login_required == login and resolver.codec_unavailable == unavailable
        assert platform.play_url_for_codec.call_count == len(errors)
        assert not resolver.live_ended
        assert resolver.failure_user_message == ""

    for options in ([{"qn": 1002000}], "bad options"):
        platform = SimpleNamespace(play_url_for_codec=Mock(return_value=success),
                                   room_quality_options=Mock(return_value=options))
        resolver = bili.StreamResolver("huya:1", platform=platform)
        failures = []
        resolver.failed.connect(lambda *args, output=failures: output.append(args))
        resolver.run()
        assert len(failures) == 1

    platform = Mock()
    platform.play_url.return_value = success[:4]
    platform.room_quality_options.return_value = []
    resolver = bili.StreamResolver("huya:1", platform=platform, codec="av1")
    resolver.run()
    platform.play_url.assert_called_once_with("huya:1", 250)
    assert not resolver.source_codec and "旧版插件" in resolver.codec_probe_note

    wrong_codec = (*success[:4], "av1")
    platform = SimpleNamespace(play_url_for_codec=Mock(side_effect=[wrong_codec, success]),
                               room_quality_options=Mock(return_value=[]))
    resolver = bili.StreamResolver("huya:1", platform=platform, codec="av1")
    resolver.run()
    assert resolver.source_codec == "avc" and platform.play_url_for_codec.call_count == 2

    def cancel_request(*args, **kwargs):
        resolver.cancel()
        raise RuntimeError("cancel during request")

    platform.play_url_for_codec = Mock(side_effect=cancel_request)
    resolver = bili.StreamResolver("huya:1", platform=platform, codec="av1")
    results, failures = [], []
    resolver.resolved.connect(lambda *args: results.append(args))
    resolver.failed.connect(lambda *args: failures.append(args))
    resolver.run()
    assert not results and not failures and platform.play_url_for_codec.call_count == 1


def check_platform_codec_wiring(application) -> None:
    from ddm.app import MainWindow
    from ddm.plugins import Platform, StreamCodecUnavailable

    class CodecPlatform(Platform):
        kind = "huya"

        def __init__(self):
            self.calls = []
            self.available = {"avc", "hevc"}

        def play_url_for_codec(self, room_id, quality=250, *, codec="avc"):
            self.calls.append((room_id, quality, codec))
            if codec not in self.available:
                raise StreamCodecUnavailable(f"missing {codec}")
            return f"http://fixture/{codec}", quality, self.kind, {"X-Codec": codec}, codec

        def room_quality_options(self, room_id):
            return [{"qn": 1002000, "desc": "平台高清"}]

    class LegacyPlatform(Platform):
        kind = "huya"

        def play_url(self, room_id, quality=250):
            return "http://fixture/legacy", quality, "app", {"X-Legacy": "1"}

    rooms = [{"room_id": f"huya:{i}", "uname": f"平台{i}", "live": True, "quality": 1002000}
             for i in range(2)]
    state = {"plugins_enabled": [], "settings": {"bili_codec": "av1", "auto_quality": False,
             "recording_enabled": False, "recording_replay_enabled": False,
             "preview_on_hover": False, "danmaku_enabled": False}}
    platform = CodecPlatform()
    with patch("ddm.app.QTimer.singleShot"), patch.object(MainWindow, "sync_danmaku"), \
            patch.object(MainWindow, "refresh_status"), patch.object(MainWindow, "refresh_stats"), \
            patch.object(bili.StreamResolver, "start"), patch.object(player_module.TilePlayer, "_play_media"):
        window = MainWindow(rooms, [dict(room) for room in rooms], layout_id="1x2", state=state)
        window.show()
        application.processEvents()
        first, other = window.wall.tiles[:2]

        first.set_room(dict(rooms[0]))
        other.set_room(dict(rooms[1]))

        def complete(tile):
            resolver = window._resolvers[tile]
            resolver.run()
            window._on_resolver_finished(tile, resolver)
            assert tile not in window._resolvers
            assert "等待新流" not in window._codec_status(tile)
            return resolver

        with patch.object(window.plugins, "platform_for", return_value=platform), \
                patch.object(window.recorder, "on_resolved") as record, \
                patch.object(window, "_schedule_retry"), \
                patch.object(bili, "room_quality_options", side_effect=AssertionError("Bili quality gate")):
            try:
                window.start_tile(first)
                assert window._resolvers[first].codec == "av1"
                complete(first)
                assert [call[2] for call in platform.calls] == ["hevc"]
                assert first.stream_codec == window.players[first].stream_codec == "hevc"
                assert first.stream_profile == "huya" and first.stream_headers == {"X-Codec": "hevc"}
                assert first.quality == 1002000 and record.call_args.args == (first,)
                assert "HEVC" in window._codec_status(first) and "AV1" in first.codec_probe_note
                assert window.settings["bili_codec"] == "av1" and first.codec_overrides == {}

                platform.calls.clear()
                platform.available = {"avc"}
                window.start_tile(other)
                complete(other)
                assert [call[2] for call in platform.calls] == ["hevc", "avc"]
                assert other.stream_codec == "avc" and "回退 H.264" in other.codec_probe_note
                assert first.stream_codec == "hevc"

                platform.calls.clear()
                window._set_tile_codecs(first, {"bili_codec": "avc"})
                complete(first)
                assert [call[2] for call in platform.calls] == ["avc"]
                assert window.settings["bili_codec"] == "av1"

                platform.available = set()
                platform.calls.clear()
                record.reset_mock()
                window.start_tile(other)
                complete(other)
                record.assert_not_called()
                assert [call[2] for call in platform.calls] == ["hevc", "avc"]
                assert "取流失败" in other.codec_probe_note
                assert not other._buffering

                platform.available = {"hevc", "avc"}
                window._set_tile_codecs(first, {"bili_codec": "hevc"})
                stale = window._resolvers[first]
                window._set_tile_codecs(first, {"bili_codec": "avc"})
                assert stale.is_cancelled()
                stale.source_codec = "hevc"
                stale.resolved.emit("huya:0", "http://stale", 1002000, "huya", [])
                assert first.stream_codec == "avc"
                complete(first)

                window._set_tile_codecs(first, {"bili_codec": "av1"})
                stale = window._resolvers[first]
                window._on_pause_toggled(first.room)
                assert first.paused and stale.is_cancelled() and first.codec_reconnect_pending
                stale.resolved.emit("huya:0", "http://paused", 1002000, "huya", [])
                assert first.stream_codec == "avc"
                window._on_pause_toggled(first.room)
                complete(first)
                assert not first.paused and first.stream_codec == "hevc"

                window.start_tile(first)
                with patch.object(platform, "room_quality_options", side_effect=RuntimeError("quality network failure")):
                    complete(first)
                assert "quality network failure" in first.codec_probe_note

                window.start_tile(first)
                with patch.object(window.players[first], "play", side_effect=RuntimeError("play failed")):
                    complete(first)
                assert "播放失败" in window._codec_status(first) and not first._buffering

                with patch.object(window.plugins, "platform_for", return_value=LegacyPlatform()):
                    window.start_tile(first)
                    complete(first)
                assert first.stream_profile == "app" and first.stream_codec == ""
                assert window.players[first].stream_codec == ""
                assert "旧版插件" in first.codec_probe_note

                window.start_tile(first)
                stale = window._resolvers[first]
                first.set_room({"room_id": "huya:changed", "live": True})
                stale.resolved.emit("huya:0", "http://old-room", 1002000, "huya", [])
                assert not first.stream_url
                window.close()
                stale.failed.emit("huya:0", "closed")
                assert not first.codec_probe_note
            finally:
                window.close()
                application.processEvents()


def main() -> None:
    application = QApplication([])
    for name, check in (("codec 参数", check_codec_param),
                        ("通道名", check_channel_name),
                        ("通道名 -> 编码", check_codec_from_profile),
                        ("app-room 地址", check_app_urls),
                        ("play_url", check_play_url),
                        ("B站同画质备用CDN", check_reconnect_cdn),
                        ("H.264仅HLS房间与FLV优先", check_avc_hls_only_room),
                        ("H.264 FLV失败后的App HLS与Web回退", check_avc_hls_fallback),
                        ("缺失编码回退及房间隔离", check_codec_fallback),
                        ("画质档位", check_quality_options),
                        ("4K能力、取流与降档显示", check_4k_quality),
                        ("取流线程", check_resolver),
                        ("大航海验权、拒绝条件与失败回退", check_guard_viewing_access),
                        ("大航海验权在普通取流耗尽后触发", check_guard_resolver),
                        ("直播地址全部失效与其他错误的区分", check_missing_live_sources),
                        ("大航海悬停预览及过期结果保护", check_guard_preview_feedback),
                        ("严格编码探测", check_strict_codec),
                        ("原画档位切换条件与初始回退", check_original_quality_gate)):
        check()
        print(f"  通过：{name}")
    check_player_container(application)
    print("  通过：播放器原生 FLV/HLS")
    print("  通过：没有 HLS 转发层时状态检测不崩")
    check_app_wiring(application)
    print("  通过：主窗口接线（编码传到取流、写回格子/播放器、改设置重取流）")
    check_codec_preflight(application)
    print("  通过：编码切换探测、原流保留、状态回写、全局隔离及迟到结果保护")
    check_platform_codec_wiring(application)
    print("  通过：平台编码映射、真实编码/通道、回退、兼容、暂停取消及终态")
    check_platform_codec_resolver()
    print("  通过：平台网络回退、登录、错误编码、兼容 Mock、空/异常画质及取消")
    print("PASS: Bili codec selection (avc=FLV/HLS, hevc/av1=native HLS), "
          "per-room H.264 fallback, actual-codec tiers, channels and containers")


if __name__ == "__main__":
    from ddm import config, plugins
    with tempfile.TemporaryDirectory(prefix='ddm-codec-check-') as directory, \
            patch.object(config, 'DATA_ROOT', directory), \
            patch.object(config, 'CONFIG_PATH', str(Path(directory) / 'config.json')), \
            patch.object(plugins, 'DEFAULT_PLUGINS_DIR', str(Path(directory) / 'plugins')):
        main()
