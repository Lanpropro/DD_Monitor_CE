"""Main window app notices; window remains the only state and Qt lifetime owner."""
from pathlib import Path
from time import monotonic
from uuid import uuid4
from .streamer_defaults import monitored_streamers, room_defaults


class AppNotices:
    def __init__(self, host):
        self.host = host
        self.official_announcement = None
        self._windows_live = {}
        self._screenshot_bursts = {}

    def screenshot_saved(self, room, path, *, copied=None):
        now = monotonic()
        bursts = self._screenshot_bursts
        for identity, (last, _key, _count) in tuple(bursts.items()):
            if now - last > 3:
                del bursts[identity]
        identity = str(room.get('room_id') or ''), Path(path).parent if path else None, copied
        previous = bursts.get(identity)
        key, count = (previous[1], previous[2] + 1) if previous else (('screenshot', uuid4().hex), 1)
        bursts[identity] = now, key, count
        message = f'已成功截图 {count} 张'
        if copied is True:
            message = f'已保存 {count} 张，最新截图已复制到剪贴板' if path else '截图已复制到剪贴板'
        elif copied is False:
            message = f'已保存 {count} 张，复制到剪贴板失败'
        self.show_notice(message, rooms=(room,), kind='screenshot', file_path=path, notice_key=key,
                         auto_room_link=False)
        return message

    def restore_announcements(self):
        if self.official_announcement is None:
            from .official_announcement import OfficialAnnouncement
            self.official_announcement = OfficialAnnouncement(self.host)

    def check_official_announcement(self):
        if not self.host._closing:
            self.restore_announcements()
            self.official_announcement.start()

    def cancel_official_announcement(self):
        if self.official_announcement is not None:
            self.official_announcement.cancel()

    def refresh_live_room_actions(self):
        from .notification_center import live_notice_action
        label = live_notice_action(self.host)
        for notice in getattr(self.host, '_notices', ()):
            refresh = getattr(notice, 'refresh_live_room_action', None)
            if refresh is not None:
                refresh(label)
        bell = getattr(self.host.sidebar, 'notification_button', None)
        if bell is not None:
            bell.center.refresh_live_room_actions(label)

    def windows_live_rooms(self):
        settings = self.host.settings
        if not settings.get('notice_windows_recording'):
            return {}
        return {room_id: row for room_id, row in monitored_streamers(settings).items()
                if row.get('windows_live_notice') is True}

    def apply_live_status(self, status):
        host = self.host
        if host._closing:
            return
        rooms = self.windows_live_rooms()
        for room_id in self._windows_live.keys() - rooms.keys():
            del self._windows_live[room_id]
        for room_id, profile in rooms.items():
            info = status.get(room_id)
            if not info or not info.get('live_known', True) or 'live' not in info:
                continue
            was_live, tag = self._windows_live.get(room_id, (None, None))
            live = bool(info['live'])
            if not live:
                tag = None
            elif was_live is False and host._startup_status_complete:
                from .windows_recording_notifications import send_recording_notification
                tag = uuid4().hex[:16]
                name = info.get('uname') or profile.get('name') or room_id
                send_recording_notification(f'{name} 开播了', info.get('title') or '', room_id=room_id, tag=tag)
            self._windows_live[room_id] = live, tag

    def background_recording_transition(self, event: str, room: dict) -> None:
        host = self.host
        if host._closing or not host.settings.get('notice_windows_recording', False):
            return
        if not room_defaults(host.settings, room['room_id']).get('windows_recording_notice'):
            return
        from .windows_recording_notifications import send_recording_notification
        if event == 'stopped_schedule':
            title = '时段已结束 · 已停止定时录制'
        elif event == 'started' and room.get('scheduled_recording'):
            title = '已开启定时录制'
        else:
            title = '开播 · 已开启自动录制' if event == 'started' else '下播 · 已停止自动录制'
        room_id = str(room['room_id'])
        name = str(room.get('uname') or room_id)
        _, live_tag = self._windows_live.get(room_id, (None, None))
        # Update the existing opening toast without popping it up a second time.
        tag = live_tag if event == 'started' and not room.get('scheduled_recording') else None
        send_recording_notification(title, name, room_id=room_id, room_title=room.get('title') or '',
                                    tag=tag, suppress_popup=tag is not None)

    def show_recording_interruptions(self):
        host = self.host
        history = host.recorder.history
        if host._closing or not host.isVisible() or host.isMinimized() or not history.startup_ids:
            return
        pending = set(history.startup_ids)
        records = [item for item in history.entries() if item['id'] in pending]
        if records:
            from .settings_pages import RECORDING_HISTORY
            target = next((item for item in records if item['retryable']), records[0])
            destination = f"{RECORDING_HISTORY}:{target['id']}"
            message = f'上次有 {len(records)} 条录制异常停止'
            message += '，可尝试恢复。' if target['retryable'] else '，请查看详情。'
            self.show_notice(message, kind='warning', action_text='查看录制历史',
                             on_click=lambda: host._open_sidebar_settings(destination))
        history.acknowledge_startup()

    def record_notice(self, message: str, room=None) -> None:
        host = self.host
        if host._closing:
            return
        folder = (room or {}).get('_recording_folder')
        if isinstance(folder, Path):
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            room = dict(room)
            room.pop('_recording_folder')

            def open_folder():
                try:
                    if folder.is_dir() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                        return
                except OSError:
                    pass
                host._show_notice('无法打开录制文件夹，请检查路径和权限。', kind='warning')

            self.show_notice(f'{message}，保存到 {folder}', rooms=[room], on_click=open_folder,
                             action_text='打开文件夹')
            return
        prefix, separator, path = message.partition('：')
        if separator and path and prefix in (
                '已保存录制', '已保存切片素材', '已保存即时回放', '正在导出录制', '正在导出即时回放',
                '导出录制失败（原始分段保留）', '导出即时回放失败（原始分段保留）'):
            host._show_notice(prefix + '：', rooms=[room] if room else (), file_path=path,
                              kind='warning' if '失败' in prefix else 'info',
                              notice_key=('record-export', str(Path(path))),
                              pending=prefix.startswith('正在导出'))
            return
        room_id = str((room or {}).get('room_id') or '')
        progress = any(text in message for text in (
            '开始录制', '开始自动录制', '已开始录制切片素材', '切片素材继续录制', '开启即时回放缓存', '正在重新获取录制地址', '取到新流，继续录制',
            '重新连接录制流', '正在保存分段', '分段已保存，', '等待 ',
            '重新获取录制地址失败', 'FFmpeg 意外退出'))
        warning = any(word in message for word in ("失败", "不足", "找不到", "请先", "只能", "意外退出"))
        host._show_notice(message, rooms=[room] if room else (), kind="warning" if warning else "info",
                          notice_key=('record-state', room_id) if room_id and progress else None,
                          auto_room_link=False)

    def show_notice(self, message: str, *, rooms=(), kind="info", on_click=None, file_path=None,
                     notice_key=None, pending=False, auto_room_link=True, card=None, action_text='') -> None:
        host = self.host
        if host._closing:
            return
        from .online_ui import show_result
        by_id = {str(item.room.get('room_id')): item.room for item in host.sidebar._items}
        rooms = [{**by_id.get(str(room.get('room_id')), {}), **room} for room in rooms]
        if kind != 'screenshot':
            host._load_room_banners(rooms)
        pinned_live = kind == 'live' and any(
            str(room.get('room_id')) in host.sidebar.pinned for room in rooms)
        category = 'pinned_live' if pinned_live else 'info' if kind == 'screenshot' else kind
        persistent = host.settings.get('notice_persist_' + category, pinned_live)
        if auto_room_link and on_click is None and rooms and not file_path:
            if kind == 'live':
                on_click = lambda targets=tuple(dict(room) for room in rooms): host._place_live_notice_rooms(targets)
            else:
                url = host._room_browser_url(rooms[0])
                if url:
                    on_click = lambda target=url: host._open_room_browser(target)
        if card is not None:
            from .result_notice import show_card
            return show_card(host, card, message, rooms, kind, persistent)
        show_result(host, message, rooms=rooms, kind=kind, on_click=on_click,
                    persistent=persistent or pending, file_path=file_path,
                    notice_key=notice_key, pending=pending, action_text=action_text)

    def dismiss_cards(self, owner, key=None, *, history=True, group=None):
        host = self.host
        for notice in tuple(getattr(host, '_notices', ())):
            card = getattr(notice, '_card', None)
            if card is not None and card.matches(owner, key, group):
                if history or not card.history:
                    card.revoke('dismissed')
                else:
                    card.closed('dismissed')
                notice.dismiss(animate=False)
        button = getattr(getattr(host, 'sidebar', None), 'notification_button', None)
        if history and button is not None:
            button.center.remove_cards(owner, key, group)
