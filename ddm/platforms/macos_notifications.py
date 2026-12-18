"""Deliver local notifications through macOS UserNotifications.

Native imports run off the GUI thread. Authorization is requested only after
the user enables system notifications and an event actually needs delivery.
"""
from concurrent.futures import ThreadPoolExecutor
import logging
import subprocess
import sys
from uuid import uuid4

_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='ddm-mac-notice')
_logger = logging.getLogger(__name__)

_SCRIPT = '''on run argv
    display notification (item 2 of argv) with title (item 1 of argv) subtitle (item 3 of argv)
end run'''


def _send_source(title, message, room_title, suppress_popup):
    # UNUserNotificationCenter can abort an unsigned/interpreter process.
    # Source launches use Apple's notification host instead of that API.
    # AppleScript cannot silently replace a delivered notification, so retain
    # the opening alert and suppress duplicate banners for the same event.
    if suppress_popup:
        return
    subprocess.run(['/usr/bin/osascript', '-e', _SCRIPT, '--',
                    str(title), str(message), str(room_title)],
                   stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=15)


def _send(title, message, *, room_id='', room_title='', tag=None, suppress_popup=False):
    try:
        if not getattr(sys, 'frozen', False):
            _send_source(title, message, room_title, suppress_popup)
            return
        import UserNotifications as un
        center = un.UNUserNotificationCenter.currentNotificationCenter()

        def delivered(error):
            if error is not None:
                _logger.warning('macOS 通知发送失败：%s', error)

        def deliver():
            content = un.UNMutableNotificationContent.alloc().init()
            content.setTitle_(str(title))
            content.setBody_(str(message))
            content.setSubtitle_(str(room_title))
            content.setUserInfo_({'room_id': str(room_id)})
            if suppress_popup:
                content.setInterruptionLevel_(un.UNNotificationInterruptionLevelPassive)
            request = un.UNNotificationRequest.requestWithIdentifier_content_trigger_(
                str(tag or uuid4().hex), content, None)
            center.addNotificationRequest_withCompletionHandler_(request, delivered)

        def authorized(granted, error):
            if error is not None:
                _logger.warning('macOS 通知授权失败：%s', error)
            elif granted:
                deliver()

        def settings_ready(settings):
            status = settings.authorizationStatus()
            if status == un.UNAuthorizationStatusNotDetermined:
                center.requestAuthorizationWithOptions_completionHandler_(
                    un.UNAuthorizationOptionAlert, authorized)
            elif status in (un.UNAuthorizationStatusAuthorized, un.UNAuthorizationStatusProvisional):
                deliver()

        center.getNotificationSettingsWithCompletionHandler_(settings_ready)
    except (ImportError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        _logger.warning('macOS 通知不可用：%s', error)


def send(title, message, **options):
    _worker.submit(_send, title, message, **options)
