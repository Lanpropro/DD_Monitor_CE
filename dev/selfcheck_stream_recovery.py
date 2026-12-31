"""离线自检：备用 CDN、取流探测与实际播放器请求一致。"""
import os
import sys
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from ddm import bili  # noqa: E402


class Response:
    status_code = 200

    def __init__(self, *chunks):
        self.chunks = chunks or (b"FLV",)

    def iter_content(self, _size):
        yield from self.chunks

    def close(self):
        pass


class JsonResponse:
    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


def check_cdn_payloads() -> None:
    from ddm.bili_request_policy import RequestPolicy

    for body in (b"<!doctype html>", b"<iframe", b'{"code":403}', b"Gateway timeout", b""):
        with mock.patch.object(bili.requests, "get", return_value=Response(body)):
            assert bili._fetchable("https://cdn/live", bili.STREAM_APP) is False, body

    for body in (b"FLV\x01", b" #EXTM3U\n", b"\xef\xbb\xbf#EXTM3U", b"\x00\x00\x00\x18ftyp",
                 b"ID3", b"\x1a\x45\xdf\xa3", b"\x47\x40\x00\x10"):
        with mock.patch.object(bili.requests, "get", return_value=Response(body)):
            assert bili._fetchable("https://cdn/live", bili.STREAM_APP) is True, body

    for head in (b"<html>", b"  {", b"GIF8"):
        parts = iter((head, b"9a"))
        reply = mock.Mock(status_code=200, headers={})
        reply.iter_content.return_value = parts
        with mock.patch.object(bili.requests, "get", return_value=reply):
            assert bili._fetchable("https://cdn/live", bili.STREAM_APP) is False
        assert next(parts, None) == b"9a", "Do not wait for another chunk of an error page"
        reply.close.assert_called_once()

    for status in (412, 429):
        reply = mock.Mock(status_code=status, headers={})
        with mock.patch.object(bili, "policy", RequestPolicy()), \
             mock.patch.object(bili.requests, "get", return_value=reply):
            try:
                bili._fetchable("https://cdn/live", bili.STREAM_APP)
            except bili.RequestPaused:
                pass
            else:
                raise AssertionError(status)
        reply.close.assert_called_once()
        reply.iter_content.assert_not_called()


def main() -> None:
    check_cdn_payloads()
    with mock.patch.object(bili.requests, "get", return_value=Response()) as get:
        assert bili._fetchable("http://cdn/live.flv", bili.STREAM_APP)
        assert get.call_count == 1
        assert "cookies" not in get.call_args.kwargs, \
            "探测请求不能用播放器没有发送的登录 cookie"

    candidates = ["https://cdn-a/live.flv", "https://cdn-b/live.flv"]
    app_payload = {"data": {"playurl_info": {"playurl": {"stream": [{
        "protocol_name": "http_stream", "format": [{"codec": [{
            "base_url": "/live.flv", "current_qn": 250,
            "url_info": [{"host": "https://cdn-a", "extra": ""},
                         {"host": "https://cdn-b", "extra": ""}],
        }]}],
    }]}}}}
    with mock.patch.object(bili.requests, "get", return_value=JsonResponse(app_payload)):
        assert list(bili._app_play_urls("1001", 250)) == [(candidates, 250, "app")]

    web_payload = {"code": 0, "data": {"current_qn": 250, "durl": [{
        "url": candidates[0], "backup_url": [candidates[1]],
    }]}}
    with mock.patch.object(bili.requests, "get", return_value=JsonResponse(web_payload)):
        assert list(bili._web_play_urls("1001", 250)) == [(candidates, 250, "web")]

    with mock.patch.object(bili, "_app_play_urls", return_value=[(candidates, 250, "app")]), \
         mock.patch.object(bili, "_web_play_urls", side_effect=AssertionError("不应退回 web")), \
         mock.patch.object(bili, "_fetchable", return_value=True) as fetch:
        first = bili.play_url("1001", 250, source_offset=0)
        second = bili.play_url("1001", 250, source_offset=1)
    assert first[0] == "https://cdn-a/live.flv"
    assert second[0] == "https://cdn-b/live.flv", "重取流应试另一条 CDN"
    assert fetch.call_count == 2

    with mock.patch.object(bili, "_app_play_urls", return_value=[(candidates, 250, "app")]), \
         mock.patch.object(bili, "_web_play_urls", side_effect=AssertionError("不应退回 web")), \
         mock.patch.object(bili, "_fetchable", side_effect=[False, True]) as fetch:
        fallback = bili.play_url("1001", 250)
    assert fallback[0] == "https://cdn-b/live.flv"
    assert fetch.call_count == 2, "第一条 CDN 不通时应试同通道备用地址"

    for bodies, expected in (
        ((Response(b"<html>"), Response(b"F", b"LV")), (candidates[1], 250, "app", bili.STREAM_APP)),
        ((Response(b"<html>"), Response(b"<iframe>"), Response(b"#EXT", b"M3U")),
         ("https://web/live", 250, "web", bili.STREAM_WEB)),
    ):
        with mock.patch.object(bili, "_app_play_urls", lambda *_: [(candidates, 250, "app")]), \
             mock.patch.object(bili, "_web_play_urls", lambda *_: [(["https://web/live"], 250, "web")]), \
             mock.patch.object(bili.requests, "get", side_effect=bodies) as get:
            assert bili.play_url("1001", 250) == expected
            assert get.call_count == len(bodies)

    resolver = bili.StreamResolver("1001", 250, source_offset=1)
    with mock.patch.object(bili, "play_url", return_value=(
            "https://cdn-b/live.flv", 250, "app", bili.STREAM_APP)) as play, \
         mock.patch.object(bili, "room_quality_options", return_value=[]):
        resolver.run()
    assert play.call_args.kwargs["source_offset"] == 1, \
        "取流线程必须把轮换序号传给地址选择逻辑"
    print("取流探测、CDN 轮换与备用地址：通过")


if __name__ == "__main__":
    main()
