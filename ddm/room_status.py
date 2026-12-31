"""Status requests and updates; the host owns Qt thread and UI lifetimes."""
import sys
from datetime import date

from PySide6.QtWidgets import QMessageBox

from . import plugins as plugin_api
from .bili_request_policy import policy
from .bili_room_events import lock_status
from .qt_lifecycle import delete_requested
from .streamer_defaults import monitored_streamers


def _apply_live_metadata(room, info):
    room["live_known"] = info.get("live_known", True)
    if str(room.get("room_id", "")).startswith("youtube:"):
        room["is_premiere"] = bool(room["live_known"] and info["live"] and info.get("is_premiere"))


def _unknown_bili(room):
    return (str(room.get('room_id') or '').isdigit() and not room.get('live')
            and room.get('live_known') is False)


def query_unknown_status(host, tile):
    """A drop or a manual reload can precede the first successful status poll."""
    if not _unknown_bili(tile.room):
        return False
    tile.set_cover(None)
    tile.set_status('正在查询开播状态')
    poller = host._poller
    if poller is None:
        host.refresh_status()
    elif (str(tile.room['room_id']) not in poller.room_ids
          or getattr(poller, 'status_summary', None) is not None):
        # This round missed the room or is only fetching avatars. Queue one follow-up.
        host.refresh_status(force=True)
    return True


class RoomStatus:
    def __init__(self, host):
        self.host = host
        self.last_poll = None
        # Keep one window-owned QObject per kind. Active references on the host
        # stay set until the GUI has consumed all results and the finished signal.
        self._status_worker = None
        self._stats_worker = None
        self._interruptions = {}
        self._pending_checks = {}
        self._checked_offline = set()
        self._dismissed_locks = {}

    def _clear_interruption_display(self, rid, replacement):
        text = self.interruption_text(rid)
        if not text:
            return
        parallel = getattr(getattr(self.host, 'picture_in_picture', None), 'parallel_tiles', ())
        for tile in (*self.host.wall.tiles, *parallel):
            if str(tile.room.get('room_id')) == rid and tile._status_text == text:
                tile.set_status(replacement)

    def playback_resumed(self, rid):
        if rid in self._interruptions:
            self._clear_interruption_display(rid, '')
            self._interruptions.pop(rid)
        self._checked_offline.discard(rid)
        self._dismissed_locks.pop(rid, None)

    def dismiss_lock(self, rid):
        info, _ = self._interruptions.get(rid, ({}, ''))
        if lock_status(info):
            self._clear_interruption_display(rid, '未开播')
            self._dismissed_locks[rid] = info.get('lock_till')

    def check_interruption(self, rid, cmd):
        if rid not in self._pending_checks:
            self._pending_checks[rid] = cmd
            self.host.refresh_status(force=True)

    def interruption_text(self, rid):
        info, hint = self._interruptions.get(rid, ({}, ''))
        if rid in self._dismissed_locks and info.get('lock_till') == self._dismissed_locks[rid]:
            return ''
        return lock_status(info) or ('直播被管理员切断' if hint == 'CUT_OFF' else '')

    def _interruption_result(self, rid, info, hint):
        host = self.host
        if host._closing or (not info and hint != 'CUT_OFF'):
            return
        parallel = getattr(getattr(host, 'picture_in_picture', None), 'parallel_tiles', ())
        previous = self.interruption_text(rid)
        for tile in (*host.wall.tiles, *parallel):
            if str(tile.room.get('room_id')) != rid or tile._player_active or tile.room.get('live'):
                continue
            lock = {k: info.get(k) for k in ('is_locked', 'lock_till')}
            if not lock_status(lock) or self._dismissed_locks.get(rid) != lock['lock_till']:
                self._dismissed_locks.pop(rid, None)
            self._interruptions[rid] = (lock, hint)
            self._checked_offline.add(rid)
            text = self.interruption_text(rid)
            if text:
                tile.set_status(text)
            elif previous and tile._status_text == previous:
                tile.set_status('未开播')

    def refresh_stats(self, poller_type) -> None:
        """取画面墙上各房间的"看过"人数（wbi 签名接口，和网页显示一致）。"""
        host = self.host
        if host._closing:
            return
        try:
            if host._stats_poller is not None and (
                    host._stats_poller is self._stats_worker or host._stats_poller.isRunning()):
                return
        except RuntimeError:
            host._stats_poller = None
        room_ids = [str(tile.room.get("room_id")) for tile in host.wall.tiles
                    if str(tile.room.get("room_id") or "").isdigit() and tile.room.get("live")]
        feed = getattr(getattr(host, 'plugins', None), '_room_feed', None)
        if feed is not None:
            room_ids = list(dict.fromkeys(room_ids + [
                rid for rid in feed.wanted('stats') if rid.isdigit() and feed.previous.get(rid, {}).get('live')]))
        if not room_ids:
            return
        poller = self._stats_worker
        if poller is None:
            poller = poller_type(room_ids, host)
            poller.updated.connect(host._on_stats_updated)
            poller.finished.connect(lambda: host._on_stats_finished(poller))
            if hasattr(poller, 'prepare_poll'):
                self._stats_worker = poller
        else:
            poller.prepare_poll(room_ids)
        host._stats_poller = poller
        poller.start()

    def stats_finished(self, poller) -> None:
        host = self.host
        # finished 可能在下一轮启动后才送达，只清理发出信号的线程。
        if host._stats_poller is poller:
            host._stats_poller = None
        if poller is self._stats_worker:
            poller.wait()
        else:
            delete_requested(poller)
            poller.deleteLater()

    def apply_stats(self, stats: dict) -> None:
        host = self.host
        if getattr(host, '_closing', False):
            return
        for tile in host.wall.tiles:
            info = stats.get(str(tile.room.get("room_id") or ""))
            if info and info.get("online_text"):
                tile.set_watched(info["online_text"])
        feed = getattr(getattr(host, 'plugins', None), '_room_feed', None)
        if feed is not None:
            feed.update_stats(stats)

    def refresh_status(self, poller_type, *, force: bool = False) -> None:
        host = self.host
        if host._closing:
            return
        try:
            if host._poller is not None and (
                    host._poller is self._status_worker or host._poller.isRunning()):
                if force:
                    host._refresh_queued = True
                return
        except RuntimeError:                 # 对象已被 Qt 回收
            host._poller = None
        parallel = getattr(getattr(host, 'picture_in_picture', None), 'parallel_tiles', ())
        room_ids = list(dict.fromkeys(str(room.get("room_id")) for room in
            host.sidebar.rooms() + [tile.room for tile in (*host.wall.tiles, *parallel)] if room.get("room_id")))
        auto_recording = getattr(host, 'auto_recording', None)
        watched = (auto_recording.watched_rooms() if auto_recording is not None
                   else monitored_streamers(host.settings))
        feed = getattr(getattr(host, 'plugins', None), '_room_feed', None)
        extra = feed.wanted('stats') if feed is not None else ()
        room_ids = list(dict.fromkeys((*room_ids, *watched, *extra)))
        if not room_ids:
            return
        options = {'platforms': dict(host.plugins.platforms)} if any(':' in rid for rid in room_ids) else {}
        poller = self._status_worker
        if poller is None:
            poller = poller_type(room_ids, host, **options)
            poller.updated.connect(host._on_status_updated)
            if hasattr(poller, 'interruption'):
                poller.interruption.connect(self._interruption_result)
            if hasattr(poller, "failed"):
                poller.failed.connect(host._on_status_failed)
            if hasattr(poller, "status_ready"):
                poller.status_ready.connect(lambda: self.status_ready(poller))
            poller.finished.connect(lambda: host._on_poller_finished(poller))
            if hasattr(poller, 'prepare_poll'):
                self._status_worker = poller
        else:
            poller.prepare_poll(room_ids, **options)
        if hasattr(poller, 'interruption'):
            assigned = {str(t.room.get('room_id')) for t in (*host.wall.tiles, *parallel)
                        if str(t.room.get('room_id')).isdigit()}
            self._checked_offline.intersection_update(assigned)
            self._interruptions = {k: v for k, v in self._interruptions.items() if k in assigned}
            poller.check_rooms = {rid: self._pending_checks.get(rid, '') for rid in assigned
                                  if rid not in self._checked_offline or rid in self._pending_checks}
            self._pending_checks.clear()
        host._poller = poller
        poller.start()

    def status_ready(self, poller) -> None:
        host = self.host
        if host._poller is not poller or host._closing:
            return
        host.sidebar.set_refreshing(False)
        missing = getattr(poller, 'missing_room_ids', None)
        if missing is not None:
            host.sidebar.follow_activity.missing = set(missing)
            if missing and host.sidebar.range_drawer is not None:
                host.sidebar.range_drawer.refresh()
        if host._refresh_queued:
            return
        for tile in host.wall.tiles:
            if _unknown_bili(tile.room) and str(tile.room['room_id']) in poller.room_ids:
                tile.set_status('开播状态查询失败，请刷新重试')

    def status_finished(self, poller) -> None:
        host = self.host
        if poller is self._status_worker:
            # finished precedes native thread teardown. Join before a queued restart.
            poller.wait()
            poller.platforms = {}
        else:
            delete_requested(poller)
            poller.deleteLater()
        if host._poller is not poller:
            return
        self.last_poll = getattr(poller, 'status_summary', None)
        host._poller = None
        if host._closing:
            return
        host._startup_status_complete = True
        if host._refresh_queued:
            host._refresh_queued = False
            host.refresh_status()
            host.sidebar.set_refreshing(host._poller is not None)
            if host._poller is not None:
                return
        host.sidebar.set_refreshing(False)

    def status_failed(self, reason: str) -> None:
        host = self.host
        if getattr(host, '_closing', False):
            return
        print(f"[状态刷新失败] {reason}", file=sys.stderr, flush=True)
        if policy.verification_required():
            label = "B 站需要网页验证 · 点击刷新确认"
        elif reason.startswith("B 站限制请求"):
            label = reason + " · 已保留上次状态"
        else:
            label = "状态刷新失败 · 点击重试"
        host.sidebar.count_label.setText(label)

    def refresh_follow(self) -> None:
        """侧栏的「刷新」：立刻拉一次直播状态，并把还没显示的头像补上。"""
        host = self.host
        if policy.verification_required():
            reply = QMessageBox.question(
                host, "B 站网页验证",
                "请先在 B 站官网完成验证，再确认恢复 DD Monitor 的 B 站请求。已完成验证吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if reply == QMessageBox.StandardButton.Yes:
                policy.resume_verified()
        intimacy = getattr(host, 'bili_intimacy', None)
        if intimacy is not None:
            intimacy.refresh_queue()
        info = getattr(host, 'room_info', None)
        if info is not None:
            info.load_medals(refresh=True)
        host.sidebar.refresh_frequent_order()
        host.sidebar.set_refreshing(True)
        host.refresh_status(force=True)
        host.load_room_avatars()
        if host._poller is None:            # 列表是空的，没真的开轮询
            host.sidebar.set_refreshing(False)

    def confirm_playback_live(self, tile) -> None:
        """原生播放器已出画，同步用播放确认状态的关注卡片。"""
        sidebar = self.host.sidebar
        room_id = tile.room["room_id"]
        for item in sidebar.items_control.items():
            if item.room["room_id"] == room_id and not (item.room.get("live") and item.room.get("live_known")):
                item.room["live_known"] = True
                item.set_live(True)
                if sidebar.follow_activity.observe(str(room_id), item.room, date.today().toordinal()):
                    self.host._save_timer.start()
                sidebar._folder_pending.discard(room_id)
                sidebar.resort()
                break
        tile.room["live_known"] = True
        tile.set_live(True)

    def apply_status(self, status: dict) -> None:
        host = self.host
        if getattr(host, '_closing', False):
            return
        preview_status = status.get(host.hover_preview._room_id())
        if preview_status and not preview_status.get("live") and preview_status.get("live_known", True):
            host.hover_preview.cancel()
        # 画面格可能直接持有侧栏条目的 room 字典。必须先记住两边旧状态，
        # 否则先更新画面格会让侧栏误以为状态没有变化，徽标仍停在“直播中”。
        parallel = getattr(getattr(host, 'picture_in_picture', None), 'parallel_tiles', ())
        playback_tiles = (*host.wall.tiles, *parallel)
        playing_channels = {str(tile.room["room_id"]) for tile in playback_tiles
                            if tile.room.get("live_from_playback") and tile._player_active}
        tile_was_live = {tile: bool(tile.room.get("live")) for tile in playback_tiles}
        item_was_live = {item: bool(item.room.get("live")) for item in host.sidebar._items}
        item_was_known = {item: bool(item.room.get("live_known", True))
                          for item in host.sidebar._items}
        before_live = (
            tuple((str(tile.room.get("room_id") or ""),
                   bool(tile.room.get("live")),
                   bool(tile.room.get("live_known", True)))
                  for tile in host.wall.tiles),
            tuple((str(item.room.get("room_id") or ""),
                   bool(item.room.get("live")),
                   bool(item.room.get("live_known", True)))
                  for item in host.sidebar._items),
        )
        faces: dict[str, str] = {}
        covers: dict[str, str] = {}
        for tile in playback_tiles:
            info = status.get(str(tile.room.get("room_id") or ""))
            if not info or (tile.room.get("live_from_playback") and not info.get("live_known", True)):
                continue
            was_live = tile_was_live[tile]
            rid = str(tile.room.get('room_id'))
            if info["live"]:
                self.playback_resumed(rid)
            _apply_live_metadata(tile.room, info)
            if info.get("uid"):
                tile.room["uid"] = info["uid"]
            tile.set_live(info["live"], info["viewers"])
            if info.get("uname") or info.get("title"):
                tile.set_uname_title(info.get("uname", ""), info.get("title", ""))
            if info["live"] and info.get("live_start_ts"):
                tile.room["live_start_ts"] = info["live_start_ts"]
                tile.start_elapsed_timer()
            elif not info["live"] and info.get("live_known", True):
                tile.room.pop("live_start_ts", None)
            if not info["live"] and tile.room["live_known"]:
                interruption = self.interruption_text(rid)
                if (was_live or tile in host.players or tile in host._resolvers
                        or tile in host._retry_timers or (tile._status_text not in ("未开播", "已下播")
                        and (not interruption or tile._status_text != interruption))):
                    host._offline_tile(tile)
                if was_live:
                    if tile not in parallel:
                        host.plugins.emit(plugin_api.EVENT_ROOM_OFFLINE, tile=tile,
                                          room=dict(tile.room or {}))
                if interruption or not was_live:
                    tile.set_status(interruption or "未开播")
            elif not was_live and info["live"]:
                print(f"[开播] {tile.room.get('uname')} 自动开始播放",
                      file=sys.stderr, flush=True)
                if tile not in parallel:
                    host.plugins.emit(plugin_api.EVENT_ROOM_LIVE, tile=tile, room=dict(tile.room or {}))
                if tile not in host._resolvers:
                    host.start_tile(tile)         # 已在取流的格子继续等待，不重复请求
        just_went_live: list = []
        filter_changed = False
        association_changed = False
        activity = getattr(host.sidebar, 'follow_activity', None)
        activity_changed = False
        today = date.today().toordinal()
        for item in host.sidebar._items:            # noqa: SLF001
            room_id = str(item.room.get("room_id"))
            info = status.get(room_id)
            if not info or (room_id in playing_channels and not info.get("live_known", True)):
                continue
            if activity is not None:
                activity_changed |= activity.observe(room_id, info, today)
            was_live = item_was_live[item]
            _apply_live_metadata(item.room, info)
            resolved = info.get("resolved_room_id")
            if item.room.get("follow_account_ref") and resolved and resolved != item.room.get("resolved_room_id"):
                item.room["resolved_room_id"] = resolved
                association_changed = True
            if info["title"] or (room_id.startswith("youtube:") and item.room["live_known"]
                                 and item.room.get("title")):
                if info["title"] != item.room.get("title") and host.sidebar.filter_text:
                    filter_changed = True
                item.set_title(info["title"])
            if info.get("uname"):
                item.set_uname(info["uname"])
            for key in ('uid', 'banner_url', 'display_room_id'):
                if key in info:
                    if key == 'display_room_id' and item.room.get(key) != info[key]:
                        filter_changed = True
                    item.room[key] = info[key]
            if info["live"] and info.get("live_start_ts"):
                item.room["live_start_ts"] = info["live_start_ts"]
            elif not info["live"] and info.get("live_known", True):
                item.room.pop("live_start_ts", None)
            cover = info.get("cover_url") or ""
            if cover and cover != item.room.get("cover_url"):
                item.room["cover_url"] = cover      # 开播/下播后封面会变，缩略图跟着换
                covers[str(item.room.get("room_id"))] = cover
            if info["live"] and not was_live:
                # 刚开播：马上置位并重排，让「开播优先」先把卡片挪上去；
                # 动效等重排落地后再播，否则水滴会留在卡片原来的行上（两者错开）。
                # 只有**本来就知道是没开播**的才算「刚开播」：启动时占位条目
                # （live_known=False）第一次补上真实状态不算，否则一开软件满列表
                # 冒气泡／弹提醒 —— 用户要的是「开播时」的提示。
                if (host._startup_status_complete and host.settings.get("notifications_enabled", True)
                        and host.settings.get("live_alert", True)
                        and item_was_known[item] and info.get("live_known", True)):
                    item.room["live"] = True        # 徽标由动效砸中时再换
                    just_went_live.append(item)
                else:
                    item.set_live(True)
            else:
                # 即使数据字典已被画面格更新，也要强制刷新侧栏徽标样式和文字。
                item.set_live(info["live"])
            face = info.get("face")
            if face and face != item.room.get("face"):
                item.room["face"] = face
                faces[str(item.room.get("room_id"))] = face
                # 缓存命中也由 AvatarLoader 后台读取，批量状态回调不在 UI 线程解码图片。
            host.sidebar._folder_pending.discard(room_id)
        after_live = (
            tuple((str(tile.room.get("room_id") or ""),
                   bool(tile.room.get("live")),
                   bool(tile.room.get("live_known", True)))
                  for tile in host.wall.tiles),
            tuple((str(item.room.get("room_id") or ""),
                   bool(item.room.get("live")),
                   bool(item.room.get("live_known", True)))
                  for item in host.sidebar._items),
        )
        live_state_changed = before_live != after_live
        if live_state_changed:
            host.sidebar.resort()           # 「开播优先」要跟着开播状态重排
            host._sync_replay_scope()      # 回放范围设成「所有格子」时在这里补开缓存
            host.sync_danmaku()
        if filter_changed:
            host.sidebar.refresh_filter()
        if association_changed or activity_changed:
            host._save_timer.start()
        if activity_changed and host.sidebar.range_drawer is not None:
            host.sidebar.range_drawer.refresh()
        if just_went_live:                  # 排完再播动效：水滴落在卡片的新位置上
            host.sidebar.play_live_alerts(just_went_live)
            rooms = [dict(item.room) for item in just_went_live]
            for room in rooms:
                name = str(room.get("uname") or room["room_id"])
                host._show_notice(name + " 开播了", rooms=[room], kind="live")
        if covers:
            host._aside_cover_loader = host._start_avatar_loader(
                covers, host._on_room_cover, subdir="covers")
        host._load_room_banners(host.sidebar.rooms())
        notices = getattr(host, 'notice_control', None)
        if notices is not None:
            notices.apply_live_status(status)
        auto_recording = getattr(host, 'auto_recording', None)
        if auto_recording is not None:
            faces.update(auto_recording.apply_status(status))
        if faces:
            host._status_avatar_loader = host._start_avatar_loader(faces, host._on_room_avatar)
        feed = getattr(getattr(host, 'plugins', None), '_room_feed', None)
        if feed is not None:
            feed.refresh(status=status)
