"""System notification contracts with no real deliveries or permission prompts."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ddm import recording_notifications
from ddm.platforms import macos_notifications as mac


class NotificationTests(unittest.TestCase):
    def test_platform_routing_preserves_payload(self):
        for platform, module, function in (
                ('darwin', mac, 'send'),
                ('win32', __import__('ddm.windows_recording_notifications', fromlist=['send_recording_notification']),
                 'send_recording_notification')):
            with self.subTest(platform=platform), patch.object(sys, 'platform', platform), \
                    patch.object(module, function) as send:
                recording_notifications.send_recording_notification('title', 'body', tag='same', suppress_popup=True)
                send.assert_called_once_with('title', 'body', room_id='', room_title='', tag='same', suppress_popup=True)

    def test_source_applescript_uses_arguments_instead_of_interpolating_content(self):
        title, body = '主播 "中文"', 'hello\n$(touch /tmp/not-executed)'
        with patch.object(sys, 'frozen', False, create=True), patch.object(mac.subprocess, 'run') as run:
            mac._send(title, body, room_title='test')
            args = run.call_args.args[0]
            self.assertEqual(args[-4:], ['--', title, body, 'test'])
            self.assertNotIn(body, args[2])
            self.assertNotIn('shell', run.call_args.kwargs)
            run.reset_mock()
            mac._send(title, body, tag='same', suppress_popup=True)
            run.assert_not_called()

    def check_native(self, status, *, granted=True, suppress=False):
        center, content, request = Mock(), Mock(), Mock()
        api = SimpleNamespace(
            UNUserNotificationCenter=Mock(), UNMutableNotificationContent=Mock(),
            UNNotificationRequest=Mock(), UNAuthorizationStatusNotDetermined=0,
            UNAuthorizationStatusAuthorized=2, UNAuthorizationStatusProvisional=3,
            UNAuthorizationOptionAlert=4, UNNotificationInterruptionLevelPassive=0)
        api.UNUserNotificationCenter.currentNotificationCenter.return_value = center
        api.UNMutableNotificationContent.alloc.return_value.init.return_value = content
        api.UNNotificationRequest.requestWithIdentifier_content_trigger_.return_value = request
        settings = SimpleNamespace(authorizationStatus=lambda: status)
        center.getNotificationSettingsWithCompletionHandler_.side_effect = lambda done: done(settings)
        center.requestAuthorizationWithOptions_completionHandler_.side_effect = lambda _options, done: done(granted, None)
        with patch.dict(sys.modules, UserNotifications=api), patch.object(sys, 'frozen', True, create=True):
            mac._send('title', 'body', room_id='fixture:1', room_title='room', tag='same', suppress_popup=suppress)
        return center, content, request, api

    def test_native_authorized_delivery_and_silent_replacement(self):
        center, content, request, api = self.check_native(2, suppress=True)
        center.requestAuthorizationWithOptions_completionHandler_.assert_not_called()
        center.addNotificationRequest_withCompletionHandler_.assert_called_once()
        content.setInterruptionLevel_.assert_called_once_with(0)
        api.UNNotificationRequest.requestWithIdentifier_content_trigger_.assert_called_once_with('same', content, None)
        content.setUserInfo_.assert_called_once_with({'room_id': 'fixture:1'})

    def test_denied_authorization_does_not_schedule_or_repeat_prompt(self):
        center, *_ = self.check_native(1)
        center.requestAuthorizationWithOptions_completionHandler_.assert_not_called()
        center.addNotificationRequest_withCompletionHandler_.assert_not_called()

    def test_first_authorization_respects_user_response(self):
        for granted in (False, True):
            center, *_ = self.check_native(0, granted=granted)
            center.requestAuthorizationWithOptions_completionHandler_.assert_called_once()
            self.assertEqual(center.addNotificationRequest_withCompletionHandler_.call_count, int(granted))


if __name__ == '__main__':
    unittest.main()
