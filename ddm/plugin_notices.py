"""Owned GUI-thread delivery for the public plugin notice/login APIs."""
from copy import deepcopy
import traceback
import weakref

from PySide6.QtCore import QObject, Qt, Signal, Slot
import shiboken6


class PluginNotices(QObject):
    _requested = Signal(object)

    def __init__(self, window):
        super().__init__(window)
        self._window = weakref.ref(window)
        self._requested.connect(self._deliver, Qt.QueuedConnection)

    def available(self, context):
        window = self._window()
        return (context._active and not context._manager._unloaded
                and shiboken6.isValid(self) and window is not None
                and shiboken6.isValid(window) and not getattr(window, '_closing', False))

    def post(self, context, callback):
        return self._queue(context, 'callback', callback, {})

    def notify(self, context, message, *, rooms=(), kind='info', on_click=None):
        if kind not in ('info', 'warning', 'live'):
            raise ValueError('notice kind must be info, warning or live')
        if on_click is not None and not callable(on_click):
            raise ValueError('notice on_click must be callable')
        if not self.available(context) or not callable(getattr(self._window(), '_show_notice', None)):
            return False
        return self._queue(context, 'notice', str(message), {
            'rooms': deepcopy(tuple(rooms)), 'kind': kind, 'on_click': on_click})

    def notify_card(self, context, message, *, rooms, kind, **options):
        from .notice_card import make_card
        if not self.available(context) or not callable(
                getattr(getattr(self._window(), 'notice_control', None), 'show_notice', None)):
            return False
        if kind not in ('info', 'warning', 'live'):
            raise ValueError('notice kind must be info, warning or live')
        ref = weakref.ref(context)
        card = make_card(context, lambda action: self._guard_action(ref, action), **options)
        return self._queue(context, 'card', str(message), {
            'rooms': deepcopy(tuple(rooms)), 'kind': kind, 'card': card})

    def dismiss(self, context, key, *, history, group):
        from .notice_card import checked_key
        if not self.available(context) or not callable(
                getattr(getattr(self._window(), 'notice_control', None), 'dismiss_cards', None)):
            return False
        if type(history) is not bool:
            raise ValueError('notice history must be a bool')
        return self._queue(context, 'dismiss', checked_key(key), {'history': history, 'group': checked_key(group)})

    def discard(self, context):
        window = self._window()
        if window is not None and shiboken6.isValid(window):
            dismiss = getattr(getattr(window, 'notice_control', None), 'dismiss_cards', None)
            if callable(dismiss):
                dismiss(context._notice_owner)

    def request_login(self, context, platform, *, reauthenticate=False):
        if not self.available(context) or not callable(getattr(self._window(), 'open_login', None)):
            return False
        return self._queue(context, 'login', str(platform), {
            'reauthenticate': bool(reauthenticate)})

    def _queue(self, context, operation, value, options):
        if not self.available(context):
            return False
        try:
            self._requested.emit((weakref.ref(context), operation, value, options))
        except RuntimeError:
            return False  # Window deletion can race a worker's signal emission.
        return True

    def _guard_action(self, context_ref, callback):
        def guarded(*args):
            context = context_ref()
            if context is not None and self.available(context):
                try:
                    callback(*args)
                except Exception:
                    traceback.print_exc()
        return guarded

    @Slot(object)
    def _deliver(self, request):
        context_ref, operation, value, options = request
        context = context_ref()
        if context is None or not self.available(context):
            return
        try:
            if operation == 'callback':
                value()
            elif operation == 'card':
                self._window().notice_control.show_notice(value, auto_room_link=False, **options)
            elif operation == 'dismiss':
                self._window().notice_control.dismiss_cards(context._notice_owner, value, **options)
            elif operation == 'login':
                self._window().open_login(value, **options)
            else:
                callback = options['on_click']
                if callback is not None:
                    options['on_click'] = self._guard_action(context_ref, callback)
                self._window()._show_notice(value, **options)
        except Exception:
            traceback.print_exc()
