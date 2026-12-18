"""Recording/live system notifications, preserving the saved preference keys."""
import sys


def send_recording_notification(title, message, *, room_id='', room_title='', tag=None, suppress_popup=False):
    if sys.platform == 'darwin':
        from .platforms.macos_notifications import send
    elif sys.platform == 'win32':
        from .windows_recording_notifications import send_recording_notification as send
    else:
        return
    send(title, message, room_id=room_id, room_title=room_title,
         tag=tag, suppress_popup=suppress_popup)
