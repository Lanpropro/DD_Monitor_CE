"""Asynchronous room lookup and duplicate display for original DD Monitor exports."""
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Qt, QThread, Signal, Slot
from PySide6.QtWidgets import QLabel

from . import bili
from .follow_folders import recording_folders
from .room_dialogs import FollowImportDialog
from .search import matches_text
from .ui.basics import ActionButton


class LegacyRoomLookup(QThread):
    updated = Signal(dict)

    def __init__(self, room_ids, face_uids, parent):
        super().__init__(parent)
        self.room_ids = room_ids
        self.face_uids = face_uids

    def run(self):
        missing = []
        self._read_batches({room_id: room_id for room_id in self.room_ids}, missing)
        self._read_faces(self.face_uids)
        if not missing or self.isInterruptionRequested():
            return
        # Publish the ordinary rooms first. Resolve short IDs in parallel, then query their
        # canonical room IDs together so one missing room cannot delay the ordinary batch.
        with ThreadPoolExecutor(max_workers=4) as pool:
            aliases = {room_id: resolved for room_id, resolved in zip(missing, pool.map(self._resolve, missing))
                       if room_id != resolved}
        self.updated.emit({room_id: {"room_id": canonical} for room_id, canonical in aliases.items()})
        self.face_uids.clear()
        self._read_batches(aliases, [])
        self._read_faces(self.face_uids)

    def _resolve(self, room_id):
        if self.isInterruptionRequested():
            return room_id
        return bili._resolve_room_id(room_id, timeout=4)

    def _read_batches(self, requested, missing):
        room_ids = list(dict.fromkeys(requested.values()))
        requested_by_room = {}
        for original, canonical in requested.items():
            requested_by_room.setdefault(canonical, []).append(original)
        for start in range(0, len(room_ids), 100):
            if self.isInterruptionRequested():
                return
            batch = room_ids[start:start + 100]
            try:
                rooms, uids = bili._rooms_status_base(batch, resolve_missing=False, timeout=5)
            except Exception as error:  # An unavailable batch should not prevent the next one.
                print(f"[旧版关注预览] 房间批量查询失败：{type(error).__name__}")
                continue
            self.updated.emit({key: dict(info, room_id=canonical) for canonical, info in rooms.items()
                               for key in requested_by_room[canonical]})
            missing.extend(key for canonical in batch if canonical not in rooms
                           for key in requested_by_room[canonical])
            self.face_uids.update({key: (canonical, uid) for canonical, uid in uids.items() if uid
                                  for key in requested_by_room[canonical]})

    def _read_faces(self, face_uids):
        pending_faces = list(face_uids.items())
        for start in range(0, len(pending_faces), 100):
            if self.isInterruptionRequested():
                return
            batch = pending_faces[start:start + 100]
            faces = {canonical: {} for _, (canonical, _) in batch}
            bili._fill_faces(faces, {canonical: uid for _, (canonical, uid) in batch})
            self.updated.emit({key: {"face": faces[canonical]["face"]} for key, (canonical, _) in batch
                               if faces[canonical].get("face")})


class LegacyFollowPreview(FollowImportDialog):
    def __init__(self, entries, owner, sidebar_avatars):
        self.owner = owner
        self.sidebar = owner.sidebar
        folders = self.sidebar.folder_state()
        self.followed = {str(room["room_id"]): room for room in self.sidebar.rooms()}
        self.followed_folders = recording_folders(folders, self.followed)
        self.lookup = None
        self.room_indices = {room_id: index for index, room_id in enumerate(entries)}
        rooms = [
            dict(room_id=room_id, uname=self.followed.get(room_id, {}).get("uname") or f"房间 {room_id}",
                 live=False, live_known=False, legacy_pin=pinned, legacy_status="正在读取资料")
            for room_id, pinned in entries.items()
        ]
        super().__init__(rooms, self.followed.keys(), owner, folders=folders,
                         folder_creator=self.sidebar.create_folder, sidebar_avatars=sidebar_avatars)
        self.search_edit.setPlaceholderText("搜索主播名称或房间号")
        self.hide_existing.setText("隐藏已关注")
        self.hide_existing.setToolTip("隐藏已经在本机关注列表里的主播")
        self.status = QLabel(self)
        self.status.setObjectName("SettingsHint")
        self.status.setWordWrap(True)
        self.retry = ActionButton("重试资料", self)
        self.retry.setAutoDefault(False)
        self.retry.clicked.connect(self.start_lookup)
        self.retry.hide()

    def start_lookup(self):
        if self.lookup is not None:
            return
        room_ids = [room["room_id"] for room in self.rooms if not room["live_known"]]
        face_uids = {room["room_id"]: (room.get("legacy_canonical_id", room["room_id"]), room["uid"])
                     for room in self.rooms if room.get("uid") and not room.get("face")}
        self._replace_rows({room_id: {"legacy_status": "正在读取资料"} for room_id in room_ids})
        self.retry.hide()
        self.status.setText("正在读取主播资料和头像…")
        owner = self.owner
        worker = LegacyRoomLookup(room_ids, face_uids, owner)
        self.lookup = worker
        running = getattr(owner, "_platform_info_running", None)
        if running is not None:
            running.add(worker)
            worker.finished.connect(lambda: running.discard(worker))
        worker.updated.connect(self._lookup_updated)
        worker.finished.connect(self._lookup_finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def stop_lookup(self):
        if self.lookup is not None:
            self.lookup.requestInterruption()
            self.lookup = None

    @Slot(dict)
    def _lookup_updated(self, result):
        if self.sender() is not self.lookup:
            return
        updates = {}
        for room_id, info in result.items():
            details = {key: value for key, value in info.items() if value or key == "live"}
            if "room_id" in details:
                details["legacy_canonical_id"] = str(details.pop("room_id"))
            if "live" in info:
                details.update(live_known=True, legacy_status="")
            updates[room_id] = details
        self._replace_rows(updates)
        loaded = sum(room["live_known"] for room in self.rooms)
        self.status.setText(f"正在读取资料和头像 · 已取得 {loaded}/{len(self.rooms)} 位主播的状态")

    @Slot()
    def _lookup_finished(self):
        if self.sender() is not self.lookup:
            return
        self.lookup = None
        missing = {room["room_id"]: {"legacy_status": "资料暂不可用"}
                   for room in self.rooms if not room["live_known"]}
        self._replace_rows(missing)
        faces_missing = any(room.get("uid") and not room.get("face") for room in self.rooms)
        if missing:
            self.status.setText(f"{len(missing)} 位主播的资料暂不可用，可按房间号勾选。")
        elif faces_missing:
            self.status.setText("部分头像暂不可用，可重试。")
        else:
            self.status.setText("主播资料读取完成。")
        self.retry.setVisible(bool(missing or faces_missing))

    def _replace_rows(self, updates):
        for room_id, info in updates.items():
            index = self.room_indices[room_id]
            room = dict(self.rooms[index], **info)
            self.rooms[index] = room
            canonical = room.get("legacy_canonical_id", room_id)
            if canonical in self.followed:
                self.existing.add(room_id)
            item = self._avatar_items.get(room_id)
            if item is not None:
                self._set_room_item(item, room)
                item.setHidden(self._room_hidden(room))
        if updates:
            if self.sort_control.currentData() != "original":
                self._sort_rooms()
            self._avatar_timer.start()
            self._update_header()

    def _room_hidden(self, room):
        query = self.search_edit.text().strip().casefold()
        return ((self.hide_existing.isChecked() and room["room_id"] in self.existing)
                or not (matches_text(room["uname"], query) or query in room["room_id"]
                        or query in room.get("legacy_canonical_id", "")))

    def _set_room_item(self, item, room):
        super()._set_room_item(item, room)
        room_id = room["room_id"]
        canonical = room.get("legacy_canonical_id", room_id)
        tooltip = f"{self._room_text(room)}\n房间号 {canonical}"
        if room_id != canonical:
            tooltip += f"（旧版房间号 {room_id}）"
        if room_id in self.existing:
            item.setData(Qt.AccessibleDescriptionRole, "已关注")
            folder = self.followed_folders.get(canonical) or self.followed_folders[room_id]
            tooltip += f"\n已在本机关注 · {folder['name']}"
        item.setToolTip(tooltip)

    def import_rooms(self):
        followed = {str(room["room_id"]) for room in self.sidebar.rooms()}
        selected = {}
        for room in self.selected():
            room_id = room["room_id"]
            canonical = room.get("legacy_canonical_id", room_id)
            if room_id in followed or canonical in followed:
                continue
            entry = {key: value for key, value in room.items()
                     if key not in ("legacy_canonical_id", "legacy_status")}
            entry["room_id"] = canonical
            entry["legacy_pin"] |= selected.get(canonical, {}).get("legacy_pin", False)
            selected[canonical] = entry
        return list(selected.values())
