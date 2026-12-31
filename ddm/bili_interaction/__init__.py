"""Bilibili composer lifecycle and registration with the host's tile controls."""
import weakref

from PySide6.QtCore import Qt

from ..plugin_controls import TileControl
from ..plugin_types import PluginContext
from ..local_interactions import confirmed
from .composer import DanmakuComposer
from .gift_controller import GiftCoordinator
from .notifications import NotificationReporter
from .recent_emoticons import RecentEmoticons
from .session import BiliSession
from .workers import wait_for_requests


class BiliTileControl(TileControl):
    def __init__(self, widget, context):
        super().__init__(widget, minimum_width=90, preferred_width=240)
        self._invalidate_layout = context.invalidate_layout

    def set_room(self, room):
        room_id = room.get('room_id') if room.get('platform', 'bilibili') == 'bilibili' else ''
        self.widget.set_room(room_id, room=room)
        self._invalidate_layout()

    def interaction_active(self):
        return self.widget.interaction_active()

    def focus_input(self):
        if not self.widget.edit.isEnabled():
            return False
        self.widget.edit.setFocus(Qt.ShortcutFocusReason)
        return True

    def shutdown(self):
        self.widget.shutdown()

    def repeat_message(self, event):
        return self.widget.repeat_message(event)


class BiliInteraction:
    name = 'B 站直播互动'

    def __init__(self, manager):
        self.context = PluginContext(manager, 'bili_live')
        self._host_window = weakref.ref(manager.window) if manager.window is not None else None
        accounts = getattr(manager.window, 'account_control', None)
        self.session = BiliSession(self.context, account_profile=getattr(accounts, 'bili_display_profile', None))
        self.coordinator = GiftCoordinator()
        self.coordinator.confirmed.connect(lambda generation, event: confirmed(manager, generation, **event))
        self.recent = RecentEmoticons(self.context)
        self.controls = weakref.WeakSet()
        self.context.register_tile_control('interaction', self._make_control, priority=100)

    def _make_control(self, context):
        composer = DanmakuComposer(self.session, context.parent, coordinator=self.coordinator,
                                   notifier=NotificationReporter(self.context), recent=self.recent,
                                   prepare_medal=self._prepare_medal)
        composer.danmakuSent.connect(self._danmaku_sent)
        composer.localSent.connect(lambda generation, rid, text:
                                   confirmed(self.context.manager, generation, rid, 'danmu', text=text))
        control = BiliTileControl(composer, context)
        self.controls.add(control)
        return control

    def _prepare_medal(self, ready):
        # Controls can be registered before the host's room panels exist.
        host = self._host_window() if self._host_window is not None else None
        if getattr(host, 'settings', {}).get('bili_auto_wear_medal') is not True:
            ready()
            return
        medals = getattr(getattr(host, 'room_info', None), 'medals', None)
        if medals is None or host._closing:
            ready(error='暂时无法确认粉丝牌，弹幕未发送')
            return
        medals.prepare_send(ready)

    def _danmaku_sent(self, room_id):
        """Tell the host that the existing composer completed a send."""
        host = self._host_window() if self._host_window is not None else None
        service = getattr(host, 'bili_intimacy', None)
        if service is not None:
            service.note_danmaku_sent(room_id)

    def on_event(self, event, payload):
        if event == 'app.closing':
            self._close_controls()
        self.session.on_event(event, payload)

    def _close_controls(self):
        for control in tuple(self.controls):
            try:
                control.shutdown()
            except RuntimeError:
                pass  # Qt may already have destroyed a closing tile's widget.

    def on_unload(self):
        self._close_controls()
        wait_for_requests()
