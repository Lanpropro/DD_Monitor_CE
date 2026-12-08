"""Verify pending room references through the normal sidebar and status refresh."""
import os
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["DDM_NO_SAVE"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from ddm.app import MainWindow
from ddm.plugin_types import Platform, RoomInfo
from ddm.room_configuration import build_rooms
from dev.selfcheck_platform_follows import wait_for


REFERENCE = "douyin:uid_101"
CANONICAL = "douyin:123"
PAGE_ID = "MS4wLjABAAAAfixture_profile"


class Douyin(Platform):
    kind = "douyin"
    label = "抖音"

    def __init__(self):
        self.resolved = ""

    def matches(self, room_id):
        return room_id.startswith("douyin:")

    def room_info(self, room_id):
        assert room_id == REFERENCE
        return RoomInfo(room_id=room_id, uname="测试主播", title="开播了" if self.resolved else "",
                        platform=self.kind, live=bool(self.resolved),
                        extra={"follow_account_ref": True, "anchor_uid": "101", "sec_uid": PAGE_ID,
                               "resolved_room_id": self.resolved, "live_known": True,
                               "playback_mode": "stream"})

    def rooms_status(self, room_ids):
        return {room_id: self.room_info(room_id).as_dict() for room_id in room_ids}


def main():
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    with patch("ddm.app.QTimer.singleShot"):
        window = MainWindow([], [], state={"plugins_enabled": [], "settings": {"notifications_enabled": False}})
    provider = Douyin()
    window.plugins.platforms["douyin"] = provider
    try:
        with (patch.object(window, "load_avatars_for"), patch("ddm.online_ui.show_result")):
            folder = window.sidebar.create_folder("测试分组")
            window._add_room_id(REFERENCE, folder_id=folder, target_tile=window.wall.tiles[0])
            wait_for(app, lambda: bool(window.sidebar.rooms()))
        item = window.sidebar._items[0]
        assert item.sub._full_text == "等待开播确认房间"
        assert item.badge.text() == "待确认"
        assert not any(tile.room.get("room_id") for tile in window.wall.tiles)
        state, _ = build_rooms(window.current_state())
        assert state[0]["sec_uid"] == PAGE_ID and state[0]["follow_account_ref"]
        assert not state[0]["resolved_room_id"]

        window.refresh_status(force=True)
        wait_for(app, lambda: window._poller is None)
        assert item.sub._full_text == "等待开播确认房间"

        provider.resolved = CANONICAL
        window._save_timer.stop()
        window.refresh_status(force=True)
        wait_for(app, lambda: window._poller is None)
        assert window.sidebar._items[0] is item
        assert item.room["room_id"] == REFERENCE
        assert item.room["resolved_room_id"] == CANONICAL
        assert item.sub._full_text == "开播了" and item.badge.text() == "直播中"
        assert window._save_timer.isActive()
        restored, _ = build_rooms(window.current_state())
        assert restored[0]["resolved_room_id"] == CANONICAL
        window._add_room_id(CANONICAL)
        assert len(window.sidebar.rooms()) == 1 and window.sidebar.folder_for(REFERENCE) == folder
        assert not any(tile.room.get("room_id") for tile in window.wall.tiles)
    finally:
        window.close()
        app.processEvents()
    print("PASS: pending profile card, no wall placement, status association, saved mapping, folder and deduplication")


if __name__ == "__main__":
    main()
