"""离线回归：批量状态必须按房间号刷新，下播状态不能沿用旧值。"""
import os
import sys
from unittest.mock import patch
from PySide6.QtCore import QCoreApplication

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from ddm import bili, bili_request_policy, bili_room_cache  # noqa: E402


class Response:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


def main() -> None:
    app = QCoreApplication([])
    calls = []

    def get(_url, *, params, **_kwargs):
        calls.append(params)
        return Response({"code": 0, "data": {"by_room_ids": {
            "3990387": {"live_status": 0, "uname": "皮特174", "title": "上次直播", "last_live_time": 1700000000},
            "8001": {"live_status": 1, "uname": "其他主播", "online": 12000},
        }}})

    with patch.object(bili.requests, "get", side_effect=get), \
         patch.object(bili.requests, "post", side_effect=AssertionError("不应按 UID 查状态")):
        status = bili.rooms_status(["3990387", "8001"])
    assert len(calls) == 1
    assert ("room_ids", "3990387") in calls[0]
    assert ("room_ids", "8001") in calls[0]
    assert status["3990387"]["live"] is False
    assert status["3990387"]["viewers"] == ""
    assert status["3990387"]["last_live_ts"] == 1700000000
    assert status["8001"]["last_live_ts"] == 0
    assert status["8001"]["live"] is True
    assert status["8001"]["viewers"] == "1.2万"

    imported = {"50": {"room_id": 8001}, "51": {"room_id": 8002, "live_status": 0, "last_live_time": 1700000000}}
    with patch.object(bili, 'my_uid', return_value=1), \
            patch.object(bili, 'following', return_value=[{'uid': 50}, {'uid': 51}]), \
            patch.object(bili, '_live_by_uids', return_value=imported):
        rooms = {r['room_id']: r for r in bili.follow_rooms()}
        assert rooms['8001']['live_known'] is False
        assert rooms['8002']['live_known'] and rooms['8002']['last_live_ts'] == 1700000000

    partial = {'1001': {}, '1002': {'live_status': False}, '1003': {'live_status': 2},
               '1004': {'live_status': -1}, '1005': {'live_status': '1'}}
    with patch.object(bili.requests, 'get', return_value=Response(
            {'code': 0, 'data': {'by_room_ids': partial}})), \
            patch.object(bili, '_resolve_room_id', return_value='1001'):
        status = bili.rooms_status(list(partial))
        assert set(status) == {'1003'} and status['1003']['live'] is False, status
        assert bili.room_info('1001') is None

    with patch.object(bili.requests, "get", return_value=Response({"code": 0, "data": {
            "by_room_ids": {"8001": {"live_status": 1, "uid": 123, "uname": "test"}}}})), \
            patch.object(bili, "_faces_by_room", return_value={"8001": "https://test/avatar.jpg"}) as faces:
        assert bili.rooms_status(["8001"])["8001"]["face"] == "https://test/avatar.jpg"
        faces.assert_called_once_with([123])
    assert bili.rooms_status([]) == {}

    with patch.object(bili_request_policy, "policy", bili_request_policy.RequestPolicy()), \
            patch.object(bili.requests, "get", return_value=Response({"code": -412})):
        try:
            bili.rooms_status(["3990387"])
        except bili_request_policy.RequestPaused as error:
            assert "-412" in str(error)
        else:
            raise AssertionError("接口失败时不能静默保留旧的直播状态")
    events = []
    poller = bili.StatusPoller(["8001"])
    poller.updated.connect(lambda data: events.append(("updated", data)))
    poller.status_ready.connect(lambda: events.append(("ready", None)))
    def fill_faces(data, uids):
        assert events[-1][0] == "ready", "状态完成信号必须先于头像补充"
        data["8001"]["face"] = "test-avatar"
    with patch.object(bili, "_rooms_status_base", return_value=({"8001": {"live": True}}, {"8001": 123})), \
            patch.object(bili, "_fill_faces", side_effect=fill_faces):
        poller.run()
    assert [kind for kind, data in events] == ["updated", "ready", "updated"]
    assert "face" not in events[0][1]["8001"] and events[2][1]["8001"]["face"] == "test-avatar"
    events.clear()
    with patch.object(bili, "_rooms_status_base", side_effect=RuntimeError("test failure")), \
            patch.object(bili, "_fill_faces"):
        poller.run()
    assert events == [("ready", None)], "查询失败也必须结束刷新阶段"
    assert poller.missing_room_ids == {"8001"}
    check_metadata_reuse()
    print("按房间号刷新、下播/失败提示及头像补充前结束状态刷新：通过")


def check_metadata_reuse():
    room_id, uid = "9102", 654321
    base = Response({"code": 0, "data": {"by_room_ids": {
        room_id: {"live_status": 1, "uid": uid, "online": 240},
    }}})
    rank = Response({"code": 0, "data": {"onlineNum": 18, "onlineNumText": "18"}})
    faces = Response({"code": 0, "data": {
        str(uid): {"room_id": room_id, "face": "https://test/cached.jpg"},
    }})
    with patch.object(bili_room_cache, "faces", bili_room_cache.RoomMetadataCache(30)), \
            patch.object(bili_room_cache, "room_base", bili_room_cache.RoomMetadataCache(10)), \
            patch.object(bili_room_cache.time, "monotonic", return_value=1) as clock, \
            patch.object(bili.requests, "get", side_effect=[base, faces, rank, base, rank, base, faces]) as get, \
            patch.object(bili.requests, "post", side_effect=AssertionError) as post:
        assert bili.rooms_status([room_id])[room_id]["face"].endswith("cached.jpg")
        assert bili.room_stats(room_id) == {"online": 18, "online_text": "18", "popularity": 240}
        assert [call.args[0].rsplit("/", 1)[-1] for call in get.call_args_list] == [
            "getRoomBaseInfo", "get_status_info_by_uids", "getOnlineGoldRank",
        ]
        clock.return_value = 12
        assert bili.room_stats(room_id)["online"] == 18
        assert get.call_count == 5
        clock.return_value = 20
        assert bili._faces_by_room([uid])[room_id].endswith("cached.jpg")
        post.assert_not_called()
        clock.return_value = 35
        assert bili.rooms_status([room_id])[room_id]["face"].endswith("cached.jpg")
        assert get.call_count == 7


if __name__ == "__main__":
    main()
