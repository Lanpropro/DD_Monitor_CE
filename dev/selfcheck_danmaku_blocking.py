"""Host-wide comment/user blocking, quick actions and persistence; isolated data only."""
import os
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton
from ddm import app as app_module, config, danmaku_actions, plugins, theme
from ddm.danmaku_filter import event_blocked, manual_user_error, normalize_users, user_identity
from ddm.danmaku_level_filter import SETTING as BILI_LEVEL_SETTING
from ddm.settings_danmaku_blocking import BlockedUsersEditor
from ddm.settings_focus import SettingsInputFocus
from ddm.settings_danmaku import DanmakuSettingsPage
from dev.selfcheck_tile_fullscreen import SilentPoller

APP = QApplication.instance() or QApplication([])


class FilterTests(unittest.TestCase):
    def test_bilibili_adapter_keeps_sender_id(self):
        from ddm.danmaku import _Handler
        events = []
        _Handler(events.append)._on_danmaku(SimpleNamespace(uid=0),
            SimpleNamespace(uid=1234567890123, uname='User', msg='text', dm_type=0,
                            mode=4, font_size=18, color=0x123456,
                            timestamp=1700000000123, mode_info={'extra': '{"id_str":"101"}'}))
        self.assertEqual(events[0]['recording_style'], (4, 18, 0x123456))
        self.assertEqual((events[0]['message_id'], events[0]['timestamp']), ('101', 1700000000))
        self.assertEqual(events[0]['uid'], '1234567890123')

    def test_bilibili_level_adapter_distinguishes_zero_missing_and_legacy_fields(self):
        from blivedm.models.web import DanmakuMessage
        from ddm.danmaku import _Handler

        events = []
        handler = _Handler(events.append)
        client = SimpleNamespace(room_id=1001, room_owner_uid=4321)
        medal = [9, '测试牌', '主播', 0, 0, '', 0, 0, 0, 0, 0, 0, 4321]
        info = [[0] * 16, '测试弹幕', [0] * 8, medal, [55, 0, 0, 0], [], [], 0]
        message = DanmakuMessage.from_command(info)
        handler._on_danmaku(client, message)
        self.assertEqual(events[-1]['bili_fan_medal'], {'owner_uid': '4321', 'room_id': '', 'level': 9})
        self.assertIsNone(events[-1]['bili_glory_level'])
        message.mode_info = {'user': {'medal': {'ruid': 4321, 'level': 10, 'is_light': 1},
                                      'wealth': {'level': 0}}, 'extra': '{"wealth_level":7}'}
        handler._on_danmaku(client, message)
        self.assertEqual(events[-1]['bili_fan_medal'], {'owner_uid': '4321', 'level': 10})
        self.assertEqual(events[-1]['bili_room_id'], '1001')
        self.assertEqual(events[-1]['bili_anchor_uid'], '4321')
        self.assertEqual(events[-1]['bili_glory_level'], 0)
        message.mode_info['user'] = {'medal': None, 'wealth': None}
        handler._on_danmaku(client, message)
        self.assertEqual(events[-1]['bili_fan_medal'], {'worn': False})
        self.assertEqual(events[-1]['bili_glory_level'], 7)

    def test_level_thresholds_use_the_source_rooms_medal_and_independent_overrides(self):
        event = {'uid': '42', 'bili_anchor_uid': '5', 'bili_fan_medal': {'owner_uid': '5', 'level': 9}}
        rules = {'global': {'medal': {'minimum': 10}, 'glory': 5},
                 'rooms': {'1002': {'medal': {'minimum': 0}}, '1003': {'glory': 0}}}
        settings = {BILI_LEVEL_SETTING: rules}
        self.assertTrue(event_blocked(event, '1001', settings))
        self.assertFalse(event_blocked(event, '1002', settings))
        self.assertFalse(event_blocked(event, 'twitch:1001', settings))
        self.assertFalse(event_blocked(dict(event, kind='gift'), '1001', settings))
        self.assertFalse(event_blocked(dict(event, bili_room_id='1002'), '12', settings))
        rules['rooms'].update({'1004': {}, '14': {'glory': 8}})
        self.assertTrue(event_blocked({'bili_room_id': '1004', 'bili_glory_level': 6}, '14', settings))
        at_limit = dict(event, bili_fan_medal={'owner_uid': '5', 'level': 10}, bili_glory_level=5)
        self.assertFalse(event_blocked(at_limit, '1001', settings))
        self.assertTrue(event_blocked(dict(at_limit, bili_glory_level=0), '1002', settings))
        self.assertFalse(event_blocked(dict(at_limit, bili_glory_level=0), '1003', settings))
        self.assertTrue(event_blocked(dict(event, bili_anchor_uid='', bili_fan_medal={'room_id': 12, 'level': 9},
                                           bili_room_id='1001'), '12', settings))
        other_medal = dict(event, bili_anchor_uid='6')
        self.assertFalse(event_blocked(other_medal, '1001', settings))
        rules['global']['medal'] = {'minimum': 0, 'hide_unworn': True}
        self.assertFalse(event_blocked(event, '1001', settings))
        self.assertTrue(event_blocked(other_medal, '1001', settings))
        self.assertTrue(event_blocked(dict(event, bili_fan_medal={'worn': False}), '1001', settings))
        self.assertFalse(event_blocked(dict(event, bili_fan_medal={'level': 3}), '1001', settings))
        self.assertFalse(event_blocked(dict(event, bili_fan_medal=None), '1001', settings))

    def test_platform_ids_are_independent_and_uid_survives_rename(self):
        settings = {'danmaku_blocked_users': [{'platform': 'douyin', 'uid': '42', 'uname': '旧名字'}]}
        self.assertTrue(event_blocked({'uid': 42, 'uname': '新名字'}, 'douyin:other-room', settings))
        for event, room in (({'uid': '43', 'uname': '旧名字'}, 'douyin:1'),
                            ({'uid': '42', 'uname': '旧名字'}, 'huya:1'),
                            ({'uid': '42'}, '1001'), ({}, 'douyin:1')):
            self.assertFalse(event_blocked(event, room, settings))
        self.assertEqual(user_identity({'uid': 'UCabc'}, 'youtube:live')['uid'], 'UCabc')
        self.assertEqual(user_identity({'uid': 42}, '1001')['platform'], 'bilibili')

    def test_normalization_nickname_fallback_and_control_messages(self):
        users = normalize_users([None, {}, {'uid': '42'},
            {'platform': 'twitch', 'uid': 42, 'uname': 'User'},
            {'platform': 'twitch', 'uid': '42', 'uname': 'Renamed'},
            {'platform': 'huya', 'uid': 0, 'uname': '昵称'}])
        self.assertEqual(len(users), 2)
        settings = {'danmaku_blocked_users': users, 'danmaku_block_words': [' 广告 ', 'HELLO', '']}
        self.assertTrue(event_blocked({'uname': '昵称'}, 'huya:2', settings))
        self.assertFalse(event_blocked({'uname': '昵称'}, 'douyu:2', settings))
        self.assertTrue(event_blocked({'text': 'say hello'}, 'twitch:x', settings))
        self.assertFalse(event_blocked({'kind': 'super_chat', 'text': '广告'}, '1', settings))
        self.assertTrue(event_blocked({'kind': 'super_chat', 'uid': '42'}, 'twitch:x', settings))
        self.assertFalse(event_blocked({'kind': 'super_chat_delete', 'uid': '42'}, 'twitch:x', settings))


    def test_block_origin_metadata_survives_normalization_without_changing_identity(self):
        rule = dict(platform='bilibili', uid='42', uname='User', blocked_at='2026-11-17T01:02:03+00:00',
                    source='message', source_text='<b>完整文本</b>\n第二行', source_room_id='1001', source_kind='danmaku')
        self.assertEqual(normalize_users([rule, dict(rule, source_text='later')]), [rule])
        legacy = {'platform': 'huya', 'uid': '123', 'uname': ''}
        self.assertEqual(normalize_users([legacy]), [legacy])
        self.assertTrue(event_blocked({'uid': '42', 'uname': 'Renamed'}, '2002',
                                     {'danmaku_blocked_users': [rule]}))

    def test_manual_identity_validation_follows_adapter_shapes_without_lookup(self):
        for platform in ('bilibili', 'douyin', 'douyu', 'huya', 'twitch'):
            self.assertEqual(manual_user_error(platform, '123456789012345'), '')
            for value in ('', '0', '-42', '昵称', '@login', 'https://example.invalid/42', '４２'):
                self.assertTrue(manual_user_error(platform, value), (platform, value))
        self.assertEqual(manual_user_error('youtube', 'UCfixture_123-abc'), '')
        self.assertIn('频道 ID', manual_user_error('youtube', '@handle'))
        self.assertTrue(manual_user_error('custom', 'opaque:user'))


class BlockingEditorTests(unittest.TestCase):
    def test_step_down_from_one_disables_only_the_level_threshold(self):
        from ddm.settings_danmaku_levels import _LevelRuleControls
        for room in (False, True):
            controls = _LevelRuleControls(room=room)
            changes = []
            controls.edited.connect(changes.append)
            controls.load({'medal': {'minimum': 1, 'hide_unworn': True}, 'glory': 1})
            for key in ('medal', 'glory'):
                stepper = controls.steppers[key]
                self.assertTrue(stepper.minus.isEnabled())
                stepper.minus.click()
                self.assertEqual(stepper.spin.text(), '关闭')
                self.assertFalse(stepper.minus.isEnabled())
                self.assertEqual(controls.enabled[key].isChecked(), key == 'medal')
                self.assertEqual(changes[-1][key], {'minimum': 0, 'hide_unworn': True} if key == 'medal' else 0)
                stepper.plus.click()
                self.assertEqual(stepper.spin.value(), 1)
                self.assertTrue(controls.enabled[key].isChecked())
            controls.hide_unworn.click()
            controls.steppers['medal'].minus.click()
            self.assertFalse(controls.enabled['medal'].isChecked())
            if room:
                controls.follow['medal'].click()
                self.assertFalse(controls.steppers['medal'].isEnabled())
                self.assertNotIn('medal', changes[-1])
            controls.deleteLater()

    def setUp(self):
        self.editor = BlockedUsersEditor([])
        self.editor.resize(850, 560)
        self.editor.show()
        APP.processEvents()

    def tearDown(self):
        self.editor.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_manual_feedback_single_row_and_metadata_without_network_verification(self):
        editor = self.editor
        changed = []
        editor.changed.connect(lambda: changed.append(True))
        with patch('requests.sessions.Session.request', side_effect=AssertionError('No account lookup')) as request:
            editor.uid.setText('昵称')
            editor.add.click()
            self.assertEqual(editor.users(), [])
            self.assertIn('正整数', editor.feedback.text())
            editor.uid.setText('42')
            editor.add.click()
            self.assertEqual(changed, [True])
            rule = editor.users()[0]
            self.assertEqual(rule['source'], 'manual')
            self.assertNotIn('source_text', rule)
            self.assertIsNotNone(datetime.fromisoformat(rule['blocked_at']).tzinfo)
            self.assertIn('未核验', editor.feedback.text())
            editor.uid.setText('42')
            editor.add.click()
            self.assertEqual(changed, [True])
            self.assertEqual(editor.users(), [rule])
            self.assertIn('已在屏蔽列表', editor.feedback.text())
            request.assert_not_called()
        controls = (editor.platform, editor.uid, editor.add, editor.remove)
        centers = [widget.geometry().center().y() for widget in controls]
        self.assertLessEqual(max(centers) - min(centers), 1)
        editor.list.setCurrentRow(0)
        self.assertIn('手动添加，没有触发消息', editor.details.toPlainText())
        self.assertIn('手动填写ID，未查询昵称', editor.details.toPlainText())
        self.assertNotIn('平台：', editor.details.toPlainText())
        self.assertTrue(editor.list.item(0).icon().isNull())

    def test_details_preserve_full_text_and_legacy_unknowns_in_bounded_area(self):
        rule = dict(platform='youtube', uid='UCfixture', uname='User', source='message',
                    blocked_at='2026-11-17T01:02:03+00:00', source_room_id='youtube:live',
                    source_text='<b>完整原文</b>\n' + '完整长文本\n' * 300)
        self.editor.set_users([rule, dict(platform='huya', uid='123', uname='Old')])
        self.editor.list.setCurrentRow(0)
        APP.processEvents()
        text = self.editor.details.toPlainText()
        self.assertIn(rule['source_text'], text)
        self.assertIn('2026-11-17', text)
        self.assertIn('youtube:live', text)
        self.assertLessEqual(self.editor.details.height(), 190)
        self.assertGreater(self.editor.details.verticalScrollBar().maximum(), 0)
        self.editor.list.setCurrentRow(1)
        text = self.editor.details.toPlainText()
        self.assertIn('未记录屏蔽时间', text)
        self.assertIn('未记录触发消息', text)
        self.assertNotIn('2026-', text)

    def test_ctrl_shift_multi_selection_and_batch_remove(self):
        editor = self.editor
        editor.set_users([dict(platform='bilibili', uid=str(n), uname=f'用户{n}') for n in range(1, 9)])
        APP.processEvents()
        viewport = editor.list.viewport()
        def click(row, modifier=Qt.NoModifier):
            point = editor.list.visualItemRect(editor.list.item(row)).center()
            QTest.mouseClick(viewport, Qt.LeftButton, modifier, point)
        click(0)
        click(2, Qt.ControlModifier)
        self.assertEqual({editor.list.row(item) for item in editor.list.selectedItems()}, {0, 2})
        click(5, Qt.ShiftModifier)
        selected = editor.list.selectedItems()
        rows = {editor.list.row(item) for item in selected}
        self.assertTrue({2, 3, 4, 5} <= rows)
        removing = {item.data(Qt.UserRole)['uid'] for item in selected}
        before = {rule['uid'] for rule in editor.users()}
        changed = []
        editor.changed.connect(lambda: changed.append(True))
        editor.remove.click()
        self.assertEqual({rule['uid'] for rule in editor.users()}, before - removing)
        self.assertEqual(changed, [True])
        self.assertIn(str(len(removing)), editor.feedback.text())

    def test_inline_user_details_fit_the_real_blocking_card_after_selection_changes(self):
        page = DanmakuSettingsPage({'danmaku_blocked_users': [
            dict(platform='bilibili', uid=str(n), source='message',
                 blocked_at='2026-11-17T01:02:03+00:00', source_text='完整触发文本\n' * 100)
            for n in range(1, 4)]})
        page.setStyleSheet(theme.qss())
        try:
            page.show()
            editor = page.blocked_users
            card = page.sections.section('blocking')
            words = page.blocking_columns.section('words')
            self.assertTrue(words.isAncestorOf(editor.details), 'Details share the existing words-column space')
            self.assertFalse(editor.isAncestorOf(editor.details))
            def settle():
                for _ in range(3):
                    APP.processEvents()
            def details_fit():
                settle()
                center = editor.details.mapTo(page.scroll.widget(), editor.details.rect().center())
                page.scroll.ensureVisible(center.x(), center.y(), 0, editor.details.height() // 2 + 16)
                settle()
                self.assertTrue(editor.details.isVisible())
                self.assertEqual(editor.details.height(), 160)
                bottom = editor.details.mapTo(card, editor.details.rect().bottomRight())
                self.assertTrue(card.rect().contains(bottom), (page.width(), card.rect(), bottom))
                self.assertEqual(editor.details.visibleRegion().boundingRect().height(), 160)
                self.assertTrue(page.blocking_details_title.isVisible())
                self.assertGreaterEqual(editor.details.y(), page.block_edit.y() + page.block_edit.height())
            for width in (1200, 700):
                page.resize(width, 720)
                editor.list.clearSelection()
                editor.list.setCurrentRow(-1)
                settle()
                self.assertFalse(editor.details.isVisible())
                self.assertFalse(page.blocking_details_title.isVisible())
                editor.list.setCurrentRow(0)
                details_fit()
                editor.list.item(1).setSelected(True)
                self.assertEqual(len(editor.list.selectedItems()), 2)
                details_fit()
                editor.list.clearSelection()
                settle()
                self.assertFalse(editor.details.isVisible())
                bottom = editor.mapTo(card, editor.rect().bottomRight())
                self.assertTrue(card.rect().contains(bottom), (page.width(), card.rect(), bottom))
        finally:
            page.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_user_list_and_origin_details_wheel_stay_local_at_both_boundaries(self):
        rules = [dict(platform='bilibili', uid=str(n), source='message',
                      source_text='完整原文\n' * 300) for n in range(1, 81)]
        page = DanmakuSettingsPage({'danmaku_blocked_users': rules})
        focus = SettingsInputFocus(page)
        try:
            page.resize(1200, 650)
            page.show()
            APP.processEvents()
            editor = page.blocked_users
            editor.list.setCurrentRow(0)
            APP.processEvents()
            outer = page.scroll.verticalScrollBar()
            self.assertGreater(outer.maximum(), 0)
            for control in (editor.list, editor.details):
                page.scroll.ensureWidgetVisible(control)
                APP.processEvents()
                bar = control.verticalScrollBar()
                self.assertGreater(bar.maximum(), 0)
                for position, delta in ((0, 120), (bar.maximum() // 2, -120), (bar.maximum(), -120)):
                    bar.setValue(position)
                    APP.processEvents()
                    value = outer.value()
                    viewport = control.viewport()
                    point = viewport.rect().center()
                    event = QWheelEvent(QPointF(point), QPointF(viewport.mapToGlobal(point)), QPoint(),
                                        QPoint(0, delta), Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
                    APP.sendEvent(viewport, event)
                    APP.processEvents()
                    self.assertTrue(event.isAccepted())
                    self.assertEqual(outer.value(), value, (type(control).__name__, position))
                    if position == bar.maximum() // 2:
                        self.assertGreater(bar.value(), position)
        finally:
            APP.removeEventFilter(focus)
            page.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


class EntryHistoryTests(unittest.TestCase):
    def setUp(self):
        from ddm.danmaku_widgets import DanmakuPanel
        self.panel = DanmakuPanel()
        self.panel.resize(390, 300)
        self.panel.show()
        self.addCleanup(self.panel.close)
        self.document = self.panel.document_control

    @staticmethod
    def message(mid, text='同一句', uid='1', stamp=100):
        return dict(kind='danmaku', room_id='42', platform='bilibili', message_id=mid, uid=uid,
                    uname='测试', text=text, timestamp=stamp)

    def test_prepend_keeps_live_and_removes_only_cross_source_overlap(self):
        self.panel.add_event(self.message('2'))
        self.document.prepend_history([self.message('1'), self.message('2')], room_id='42')
        self.assertEqual([m['message_id'] for m in self.panel._blocks], ['1', '2'])
        self.assertEqual(self.panel._received, 1)
        self.assertEqual(self.panel.body.toPlainText().count('以上为历史弹幕'), 1)
        self.assertEqual(self.panel.body.document().blockCount(), 2)
        self.panel.add_event(self.message('1'))
        self.assertEqual(len(self.panel._blocks), 2)
        self.assertEqual(self.panel._received, 2)
        self.assertNotIn('以上为历史弹幕', self.panel.body.toPlainText())
        self.panel.add_event(self.message('3'))
        self.assertEqual(len(self.panel._blocks), 3)

    def test_history_divider_fills_one_line_after_resizing(self):
        self.document.prepend_history([self.message('1')], room_id='42')
        self.panel.add_event(self.message('2'))
        body = self.panel.body
        for width, size in ((390, 13), (180, 13), (180, 32), (520, 32), (330, 16)):
            if size != self.panel._font_size():
                self.panel.apply_style('', size)
            self.panel.resize(width, 380)
            APP.processEvents()
            block = body.document().firstBlock()
            body.document().documentLayout().blockBoundingRect(block)
            layout = block.layout()
            start = block.text().index('以上为历史弹幕')
            line = layout.lineForTextPosition(start)
            self.assertEqual(line.lineNumber(), layout.lineCount() - 1)
            self.assertEqual(line.textStart(), block.text().index('\u2028') + 1)
            left = line.cursorToX(start)[0]
            right = line.cursorToX(start + len('以上为历史弹幕'))[0]
            self.assertAlmostEqual((left + right) / 2, line.width() / 2, delta=1.5)
            self.assertAlmostEqual(line.naturalTextWidth(), line.width(), delta=2)
            self.assertEqual(body.document().blockCount(), 2)
            self.assertEqual(body.horizontalScrollBar().maximum(), 0)

    def test_missing_ids_match_once_by_sender_second_text_and_room(self):
        self.panel.add_event(self.message(''))
        self.document.prepend_history(
            [self.message('1'), self.message('2'), self.message('3', stamp=99)], room_id='42')
        self.assertEqual(len(self.panel._blocks), 3)
        self.panel.add_event(dict(self.message('3', stamp=99), room_id='43'))
        self.assertEqual(len(self.panel._blocks), 4)
        self.panel.filter_events(lambda entry: not entry.get('history'))
        self.assertNotIn('以上为历史弹幕', self.panel.body.toPlainText())

    def test_mixed_history_respects_each_source_and_keeps_live_at_capacity(self):
        self.panel.max_blocks = 3
        self.panel.add_event(self.message('live'))
        self.document.prepend_history([self.message('1', stamp=98), self.message('2', stamp=99)], room_id='42')
        self.document.prepend_history([dict(self.message('2'), room_id='43')], room_id='43')
        self.assertEqual([(e['room_id'], e['message_id']) for e in self.panel._blocks],
                         [('42', '2'), ('43', '2'), ('42', 'live')])
        self.assertEqual(self.panel.body.toPlainText().count('以上为历史弹幕'), 1)
        self.document.configure_history({'bili_danmaku_history_divider': False})
        self.assertNotIn('以上为历史弹幕', self.panel.body.toPlainText())
        self.document.prepend_history([], room_id='42')
        self.assertEqual([e['room_id'] for e in self.panel._blocks], ['43', '42'])

    def test_same_room_shares_one_fetch_filters_and_ignores_late_results(self):
        from ddm.danmaku_history import RoomHistory
        from ddm.danmaku_widgets import DanmakuPanel
        from ddm import bili_danmaku_history as api
        other = DanmakuPanel()
        self.addCleanup(other.close)
        host = QObject()
        host.settings = {'bili_danmaku_history_count': 10, 'danmaku_block_words': ['屏蔽'],
                         'bili_danmaku_levels': {'global': {'glory': 5}},
                         'danmaku_blocked_users': [{'platform': 'bilibili', 'uid': '77'}]}
        host._closing = False
        host._danmaku_retired = []
        events = [self.message(str(i), str(i), stamp=i) for i in range(12)]
        events += [self.message('12', '屏蔽'), self.message('13', uid='77'),
                   dict(self.message('14'), bili_glory_level=4)]
        with patch.object(api, 'fetch_history', return_value=events) as fetch:
            job = RoomHistory('42', host)
            job.subscribe([self.panel, other])
            job.start()
            other.clear()
            job.subscribe([self.panel, other])
            self.assertTrue(job.wait(3000))
            APP.processEvents()
            self.assertEqual([e['text'] for e in self.panel._blocks], [str(i) for i in range(2, 12)])
            self.assertFalse(other._blocks)
            self.panel.add_event(self.message('live'))
            host.settings['bili_danmaku_history_count'] = 0
            job.subscribe([self.panel, other])
            self.assertEqual(len(self.panel._blocks), 13)
            self.assertFalse(other._blocks)
            host.settings['bili_danmaku_history_count'] = 10
            job.subscribe([self.panel, other])
            self.assertEqual(len(self.panel._blocks), 11)
            self.assertEqual(self.panel._blocks[-1]['message_id'], 'live')
            self.assertEqual(self.panel._received, 1)
            self.panel.clear()
            job.subscribe([self.panel])
            self.assertFalse(self.panel._blocks)
            fetch.assert_called_once_with('42', cancelled=job.isInterruptionRequested)
            job.retire()


class BlockingTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        root = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(config, 'REPO', root))
        self.stack.enter_context(patch.object(config, 'CONFIG_PATH', str(Path(root) / 'config.json')))
        self.stack.enter_context(patch.object(plugins, 'DEFAULT_PLUGINS_DIR', str(Path(root) / 'plugins')))
        self.stack.enter_context(patch.object(app_module, 'StatusPoller', SilentPoller))
        self.stack.enter_context(patch.object(app_module, 'StatsPoller', SilentPoller))
        self.stack.enter_context(patch('ddm.app.QTimer.singleShot', lambda *args: None))
        self.stack.enter_context(patch.object(app_module.MainWindow, 'sync_danmaku'))
        self.window = app_module.MainWindow([], [], layout_id='dm_main2', state={
            'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit',
                                               'preview_on_hover': False}})
        self.window.resize(1400, 800)
        self.window.show()
        APP.processEvents()
        self.emitted = self.stack.enter_context(patch.object(self.window.plugins, 'emit'))

    def tearDown(self):
        self.window._danmaku_clients.clear()  # Routing sentinels are not worker threads.
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.stack.close()

    def test_entry_history_follows_visible_bili_sources_and_ignores_old_jobs(self):
        from ddm.danmaku import DanmakuClient
        host = self.window
        panel = host.wall.danmaku
        lifecycle = host.danmaku_lifecycle
        sync = lifecycle._sync_entry_history
        host._danmaku_clients = {rid: DanmakuClient(rid) for rid in ('42', '43')}
        host._danmaku_clients['other:42'] = object()
        panel._linked_room_id = 'other:42'
        with patch('ddm.bili_danmaku_history.fetch_history') as fetch, \
                patch.object(host.wall_replay, 'record_comment') as replay, \
                patch.object(host.wall.tiles[0].video_danmaku, 'add_event') as overlay:
            sync([panel])
            panel._linked_room_id = '42'
            sync([])
            host.settings['bili_danmaku_history_enabled'] = False
            sync([panel])
            self.assertFalse(lifecycle._entry_history)
            host.settings['bili_danmaku_history_enabled'] = True
            fetch.side_effect = [[EntryHistoryTests.message('old')], TimeoutError()]
            sync([panel])
            self.assertTrue(lifecycle._entry_history['42'].wait(3000))
            panel._linked_room_id = '43'
            sync([panel])
            self.assertTrue(lifecycle._entry_history['43'].wait(3000))
            APP.processEvents()
            self.assertFalse(panel._blocks)
            host._danmaku_clients['43'] = DanmakuClient('43')
            sync([panel])
            self.assertEqual(fetch.call_count, 2)
            sync([])
            host.settings['bili_danmaku_history_divider'] = False
            panel.document_control.configure_history(host.settings)
            panel._linked_room_id = '42'
            fetch.side_effect = [[EntryHistoryTests.message('new')]]
            sync([panel])
            self.assertTrue(lifecycle._entry_history['42'].wait(3000))
            APP.processEvents()
            self.assertEqual([row['message_id'] for row in panel._blocks], ['new'])
            self.assertNotIn('以上为历史弹幕', panel.body.toPlainText())
            self.assertEqual(panel._received, 0)
            self.emitted.assert_not_called()
            overlay.assert_not_called()
            replay.assert_not_called()
            host.settings['bili_danmaku_history_enabled'] = False
            lifecycle.apply_danmaku_settings()
            self.assertFalse(panel._blocks)
            self.assertFalse(lifecycle._entry_history)

    def route(self, room_id, event):
        source = object()
        self.window._danmaku_clients = {room_id: source}
        self.window.wall.tiles[0].room = {'room_id': room_id}
        self.window.wall.danmaku._linked_room_id = room_id
        self.window._on_danmaku_message(source, event)

    def quick_action(self, index):
        parent = self.window.wall.danmaku
        class Choose(danmaku_actions.CommentToolbar):
            def popup(menu, position):
                menu.command_actions[index].trigger()
        with patch.object(danmaku_actions, 'CommentToolbar', Choose), \
                patch.object(danmaku_actions.QToolTip, 'showText'):
            parent._message_clicked(len(parent._blocks) - 1, QPoint())

    def test_all_platforms_filter_before_display_and_plugin_dispatch(self):
        for platform in ('bilibili', 'douyin', 'douyu', 'huya', 'twitch', 'youtube', 'custom'):
            with self.subTest(platform=platform):
                room = '1001' if platform == 'bilibili' else platform + ':room'
                self.window.settings['danmaku_blocked_users'] = [{'platform': platform, 'uid': '42'}]
                self.emitted.reset_mock()
                panel = self.window.wall.danmaku
                before = len(panel._blocks)
                self.route(room, {'kind': 'danmaku', 'uid': '42', 'uname': '被屏蔽', 'text': 'blocked'})
                self.assertEqual(len(panel._blocks), before)
                self.emitted.assert_not_called()
                self.route(room, {'kind': 'danmaku', 'uid': '43', 'uname': '被屏蔽', 'text': 'allowed'})
                self.assertEqual(len(panel._blocks), before + 1)
                self.assertEqual(panel._blocks[-1]['uid'], '43')
                self.assertEqual(panel._blocks[-1]['platform'], platform)
                self.assertEqual(self.emitted.call_count, 1)

    def test_level_changes_refilter_mixed_danmaku_by_original_room(self):
        panel = self.window.wall.danmaku
        panel._linked_room_id = '1001'
        panel.source_picker.mix.active = ('1002',)
        first, second = object(), object()
        self.window._danmaku_clients = {'1001': first, '1002': second}
        event = {'uid': '42', 'bili_glory_level': 2}
        self.window._on_danmaku_message(first, dict(event, text='主房'))
        self.window._on_danmaku_message(second, dict(event, text='混合来源'))
        self.assertEqual([entry['room_id'] for entry in panel._blocks], ['1001', '1002'])
        self.window.settings[BILI_LEVEL_SETTING] = {'rooms': {'1002': {'glory': 10}}}
        self.window.danmaku_blocking.apply()
        self.window._on_danmaku_message(second, dict(event, text='混合来源后续弹幕'))
        self.assertEqual([entry['text'] for entry in panel._blocks], ['主房'])

    def test_left_click_user_block_retains_identity_and_removes_existing_messages(self):
        self.route('douyin:one', {'uid': '42', 'uname': '用户', 'text': 'first'})
        self.quick_action(3)
        rule = self.window.settings['danmaku_blocked_users'][0]
        self.assertEqual({key: rule[key] for key in ('platform', 'uid', 'uname')},
                         {'platform': 'douyin', 'uid': '42', 'uname': '用户'})
        self.assertEqual(rule['source'], 'message')
        self.assertEqual(rule['source_text'], 'first')
        self.assertEqual(rule['source_room_id'], 'douyin:one')
        self.assertIsNotNone(datetime.fromisoformat(rule['blocked_at']).tzinfo)
        first = dict(rule)
        self.window.danmaku_blocking.block({'uid': '42', 'uname': '改名', 'text': 'later'},
                                          'douyin:two', user=True)
        self.assertEqual(self.window.settings['danmaku_blocked_users'][0], first)
        self.assertFalse(self.window.wall.danmaku._blocks)
        self.route('douyin:two', {'uid': '42', 'uname': '已改名', 'text': 'second'})
        self.assertFalse(self.window.wall.danmaku._blocks)
        self.route('huya:one', {'uid': '42', 'uname': '用户', 'text': 'other platform'})
        self.assertEqual(len(self.window.wall.danmaku._blocks), 1)
        self.assertTrue(self.window._save_timer.isActive())

    def test_left_click_body_blocks_words_globally_and_deduplicates(self):
        self.route('1001', {'uid': '42', 'text': '这条 广告 hello'})
        self.quick_action(2)
        self.assertEqual(self.window.settings['danmaku_block_words'], ['这条 广告 hello'])
        self.assertFalse(self.window.wall.danmaku._blocks)
        self.window.danmaku_blocking.block({'text': '这条 广告 HELLO'}, '1001')
        self.assertEqual(len(self.window.settings['danmaku_block_words']), 1)
        self.emitted.reset_mock()
        self.route('twitch:test', {'uid': '43', 'text': '说：这条 广告 HELLO'})
        self.emitted.assert_not_called()
        self.window.danmaku_blocking.block({'text': '两行\n弹幕'}, '1001')
        self.assertEqual(self.window.settings['danmaku_block_words'][-1], '两行 弹幕')
        self.assertTrue(event_blocked({'text': '两行\r\n弹幕'}, 'youtube:test', self.window.settings))

    def test_float_block_at_tail_keeps_last_line_visible_during_filter_and_undo(self):
        panel = self.window.wall.danmaku
        panel._linked_room_id = '1001'
        panel.float_button.click()
        try:
            self.check_float_block(panel)
        finally:
            self.window.wall.pane_danmaku.return_floating(panel)
            APP.processEvents()

    def check_float_block(self, panel):
        floating = panel.window()
        self.assertIsNot(floating, self.window)
        floating.resize(360, 480)
        panel.font_slider.setValue(18)
        QTest.qWait(120)
        panel.add_events(dict(room_id='1001', uid=str(42 if i % 9 == 0 else i + 1000),
                              uname=f'观众{i}', text='弹幕正常的' + '再长一点内容' * (i % 3),
                              medal=dict(name='牌牌', level=22, color='#308ad2'))
                         for i in range(1099))
        QTest.qWait(200)
        body = panel.body
        bar = body.verticalScrollBar()
        doc = body.document()
        panel.jump_to_bottom()

        def check_tail():
            self.assertEqual(doc.blockCount(), len(panel._blocks))
            bottom = doc.documentLayout().blockBoundingRect(doc.lastBlock()).bottom()
            self.assertLessEqual(abs(bottom - bar.value() - body.viewport().height()), 40)
            self.assertTrue(panel._follow_tail)
            self.assertEqual(bar.value(), bar.maximum())
            self.assertTrue(panel.bottom_button.isHidden())

        check_tail()
        panel._message_clicked(1098, QPoint(80, 80))
        popup = APP.activePopupWidget()
        panel.add_message('新观众', '菜单打开期间到达')
        popup.block_user_button.click()
        self.assertFalse(any(e['uid'] == '42' for e in panel._blocks))
        check_tail()
        panel.add_message('新观众', '屏蔽后到达')
        APP.processEvents()
        check_tail()
        notice = next(n for n in floating.findChildren(danmaku_actions.CommentUndoNotice) if n.isVisible())
        notice.undo.click()
        check_tail()
        self.assertTrue(doc.toPlainText().endswith('屏蔽后到达'))

    def test_block_last_message_and_receive_again(self):
        panel = self.window.wall.danmaku
        self.route('1001', {'uid': '42', 'text': '唯一弹幕'})
        panel._message_clicked(0, QPoint(80, 80))
        APP.activePopupWidget().block_button.click()
        self.assertEqual(panel._blocks, [])
        self.assertTrue(panel.body.document().isEmpty())
        self.assertTrue(panel._follow_tail)
        panel.add_message('新观众', '继续接收')
        self.assertEqual(panel.body.document().blockCount(), 1)
        self.assertTrue(panel.body.toPlainText().endswith('继续接收'))
        self.assertTrue(panel.bottom_button.isHidden())

    def test_scrolling_while_menu_open_overrides_original_follow(self):
        panel = self.window.wall.danmaku
        panel.add_events(dict(room_id='1001', uid=str(i + 1), text=f'消息{i}') for i in range(100))
        panel.jump_to_bottom()
        panel._message_clicked(99, QPoint(80, 80))
        bar = panel.body.verticalScrollBar()
        bar.setValue(100)
        panel._on_user_scroll()
        APP.activePopupWidget().block_user_button.click()
        self.assertEqual(len(panel._blocks), 99)
        self.assertFalse(panel._follow_tail)
        self.assertEqual(bar.value(), 100)

    def test_block_while_reading_keeps_surviving_message_and_pixel_offset(self):
        panel = self.window.wall.danmaku
        panel.add_events(dict(room_id='1001', uid=str(i % 5 + 1), uname=f'观众{i}',
                              text='消息' * (i % 4 + 1)) for i in range(150))
        APP.processEvents()
        body = panel.body
        bar = body.verticalScrollBar()
        block = body.document().findBlockByNumber(82)
        layout = body.document().documentLayout()
        bar.setValue(round(layout.blockBoundingRect(block).top()) + 3)
        panel._on_user_scroll()
        anchor = body.cursorForPosition(QPoint(10, 7))
        original = anchor.block().text(), body.cursorRect(anchor).y()
        panel._message_clicked(85, QPoint(80, 80))
        APP.activePopupWidget().block_user_button.click()
        APP.processEvents()
        current = body.cursorForPosition(QPoint(10, 7))
        self.assertEqual(current.block().text(), original[0])
        self.assertLessEqual(abs(body.cursorRect(current).y() - original[1]), 1)
        self.assertFalse(panel._follow_tail)

    def test_both_menu_blocks_offer_undo_and_restore_the_clicked_comment(self):
        panel = self.window.wall.danmaku
        text = '需要撤回的弹幕'
        for action, key, label in ((2, 'danmaku_block_words', '屏蔽弹幕'),
                                   (3, 'danmaku_blocked_users', '屏蔽用户')):
            with self.subTest(action=action):
                self.route('1001', {'uid': '42', 'text': text})
                self.route('1001', {'uid': '43', 'text': '后一条'})
                received = panel._received
                menu = danmaku_actions.show_comment_menu
                with patch.object(danmaku_actions, 'show_comment_menu', wraps=menu) as opened:
                    panel._message_clicked(len(panel._blocks) - 2, QPoint(80, 80))
                    popup = APP.activePopupWidget()
                    popup.command_actions[action].trigger()
                    self.assertEqual(opened.call_count, 1)
                notices = self.window.findChildren(danmaku_actions.CommentUndoNotice)
                notice = next(item for item in notices if item.isVisible())
                self.assertEqual(notice.message.text(), '已' + label)
                self.assertEqual([entry['text'] for entry in panel._blocks], ['后一条'])
                self.assertTrue(self.window.settings[key])
                notice.undo.click()
                self.assertEqual(notice.message.text(), '已撤回' + label)
                self.assertFalse(self.window.settings[key])
                self.assertEqual([entry['text'] for entry in panel._blocks], [text, '后一条'])
                self.assertEqual(panel._received, received)
                notice.close()
                panel.set_placeholder('')

    def test_undo_does_not_remove_existing_or_replaced_rules(self):
        blocker = self.window.danmaku_blocking
        self.window.settings['danmaku_block_words'] = ['existing']
        self.assertIsNone(blocker.block({'text': 'EXISTING'}, '1001'))
        undo = blocker.block({'text': 'new rule'}, '1001')
        self.window.settings['danmaku_block_words'] = ['existing', 'manual']
        self.assertFalse(undo())
        self.assertEqual(self.window.settings['danmaku_block_words'], ['existing', 'manual'])

    def test_pending_raster_and_super_chat_are_filtered_without_stopping_playback(self):
        tile = self.window.wall.tiles[0]
        tile.room = {'room_id': '1001'}
        video = tile.video_danmaku
        token, event = object(), {'uid': '42', 'text': 'pending'}
        video._pending_comments[token] = ('pending', '#ffffff', [('pending', '')], False, event)
        self.route('1001', {'kind': 'super_chat', 'id': 'sc-1', 'uid': '42', 'uname': 'User',
                            'message': 'SC', 'price': 30, 'time': 60})
        self.assertTrue(self.window.wall.danmaku.super_chats._events)
        with patch.object(self.window, 'start_tile') as start:
            self.window.danmaku_blocking.block(event, '1001', user=True)
            start.assert_not_called()
        self.assertNotIn(token, video._pending_comments)
        self.assertFalse(self.window.wall.danmaku.super_chats._events)
        self.route('1001', {'kind': 'super_chat_delete', 'ids': ['sc-1']})
        self.assertFalse(self.window._super_chats['1001'].active())

    def test_video_action_and_explicit_nickname_fallback(self):
        tile = self.window.wall.tiles[0]
        event = {'platform': 'youtube', 'room_id': 'youtube:live', 'uid': 'UCfixture', 'text': 'video'}
        class Choose(danmaku_actions.CommentToolbar):
            def popup(menu, position):
                menu.command_actions[3].trigger()
        with patch.object(danmaku_actions, 'CommentToolbar', Choose), \
                patch.object(danmaku_actions.QToolTip, 'showText'):
            tile._show_danmaku_actions(event, QPoint())
        self.assertEqual(self.window.settings['danmaku_blocked_users'][0]['uid'], 'UCfixture')
        self.route('huya:one', {'uname': '无ID昵称', 'text': 'fallback'})
        self.quick_action(3)
        self.assertEqual(self.window.settings['danmaku_blocked_users'][-1]['uid'], '')
        self.route('huya:two', {'uname': '无ID昵称', 'text': 'blocked'})
        self.assertFalse(self.window.wall.danmaku._blocks)
        menu = danmaku_actions.show_comment_menu(self.window.wall.danmaku, {'text': ''}, None, QPoint())
        try:
            self.assertFalse(menu.block_action.isEnabled())
            self.assertFalse(menu.block_user_action.isEnabled())
            self.assertIn('昵称', menu.block_user_button.toolTip())
        finally:
            menu.reject()

    def test_settings_add_remove_autosave_and_temporary_disk_persistence(self):
        dialog = self.window._create_settings_dialog()
        try:
            dialog.show()
            dialog.nav.setCurrentRow(dialog.PAGE_INDEX['danmaku'])
            APP.processEvents()
            page = dialog.danmaku_page
            editor = page.blocked_users
            editor.platform.setCurrentIndex(editor.platform.findData('youtube'))
            editor.uid.setText('UCfixture')
            editor.add.click()
            dialog.auto_save.flush()
            self.assertEqual(self.window.settings['danmaku_blocked_users'][0]['uid'], 'UCfixture')
            self.assertEqual(self.window.settings['danmaku_blocked_users'][0]['source'], 'manual')
            self.assertNotIn('source_text', self.window.settings['danmaku_blocked_users'][0])
            self.assertTrue(editor.list.item(0).icon().isNull())
            manual_rule = dict(editor.users()[0])
            editor.set_users([{'platform': 'youtube', 'uid': str(index)} for index in range(20)])
            self.assertGreater(editor.list.verticalScrollBar().maximum(), 0)
            editor.set_users([manual_rule])
            with patch.dict(os.environ):
                os.environ.pop('DDM_NO_SAVE', None)
                config.save(self.window.current_state(), raise_errors=True)
                saved = config.load()['settings']
            reopened = DanmakuSettingsPage(saved)
            self.assertEqual(reopened.blocked_users.users(), editor.users())
            reopened.deleteLater()
            editor.list.setCurrentRow(0)
            editor.remove.click()
            dialog.auto_save.flush()
            self.assertEqual(self.window.settings['danmaku_blocked_users'], [])
            page.block_edit.setPlainText('fixture')
            dialog.auto_save.flush()
            self.assertEqual(self.window.settings['danmaku_block_words'], ['fixture'])
            page.reset()
            dialog.auto_save.flush()
            self.assertEqual(self.window.settings['danmaku_block_words'], [])
        finally:
            dialog.auto_save.stop()
            dialog.close()
            dialog.deleteLater()

    def test_level_settings_scope_autosave_reopen_reset_and_fit(self):
        rooms = {'1001': {'name': '奶茶姬', 'display_room_id': '328'},
                 '1002': {'name': '其他主播'}, 'twitch:test': {'name': '其他平台'}}

        def results(picker):
            model = picker.model
            return [rid for row in range(model.rowCount()) for column in range(model.columnCount())
                    if (rid := model.index(row, column).data(Qt.UserRole))]

        with patch.object(self.window.settings_control, 'streamer_rooms', return_value=rooms):
            dialog = self.window._create_settings_dialog()
        try:
            dialog.show()
            dialog.nav.setCurrentRow(dialog.PAGE_INDEX['danmaku'])
            APP.processEvents()
            page = dialog.danmaku_page
            editor = page.bili_levels
            self.assertIsNone(editor.room_section)
            self.assertFalse(editor.global_rules.enabled['medal'].isChecked())
            self.assertFalse(editor.global_rules.enabled['glory'].isChecked())
            editor.global_rules.enabled['medal'].click()
            editor.global_rules.minimum['medal'].setValue(10)
            editor.scope.buttons['room'].click()
            self.assertFalse(editor.room_section.isHidden())
            self.assertFalse(editor.global_rules.isHidden())
            self.assertEqual(results(editor.picker), ['1001', '1002'])
            APP.processEvents()
            self.assertLess(editor.picker.scroll.geometry().bottom(), editor.picker.height())
            for query in ('奶茶', 'nai cha', 'ncj', '1001', '328'):
                editor.picker.search.setText(query)
                self.assertEqual(results(editor.picker), ['1001'])
            editor.picker.search.setText('其他平台')
            self.assertEqual(results(editor.picker), [])
            QTest.keyClick(editor.picker.search, Qt.Key_Return)
            self.assertFalse(editor.cards)
            editor.picker.search.setText('328')
            QTest.keyClick(editor.picker.search, Qt.Key_Return)
            self.assertEqual(results(editor.picker), [])
            first = editor.cards[('1001',)]
            rule = first.controls
            self.assertTrue(rule.follow['medal'].isChecked())
            self.assertTrue(rule.follow['glory'].isChecked())
            self.assertTrue(rule.enabled['medal'].isChecked())
            self.assertFalse(rule.enabled['medal'].isEnabled())
            self.assertEqual(rule.minimum['medal'].value(), 10)
            rule.follow['medal'].click()
            self.assertTrue(rule.enabled['medal'].isChecked())
            self.assertTrue(rule.enabled['medal'].isEnabled())
            rule.enabled['medal'].click()
            rule.follow['glory'].click()
            rule.enabled['glory'].click()
            rule.minimum['glory'].setValue(8)
            rule.follow['glory'].click()
            self.assertNotIn('glory', editor.values()['rooms']['1001'])
            self.assertFalse(rule.enabled['glory'].isEnabled())
            rule.follow['glory'].click()
            rule.enabled['glory'].click()
            rule.minimum['glory'].setValue(8)
            first.toggle.click()
            self.assertFalse(first.summary.isHidden())
            self.assertEqual(first.summary_values['medal'].toolTip(), '关闭')
            self.assertEqual(first.summary_values['glory'].toolTip(), '8 级起')
            self.assertTrue(rule.isHidden())
            editor.picker.search.setText('其他主播')
            QTest.keyClick(editor.picker.search, Qt.Key_Return)
            second = editor.cards[('1002',)].controls
            self.assertTrue(second.follow['medal'].isChecked())
            self.assertTrue(second.follow['glory'].isChecked())

            editor.global_rules.minimum['medal'].setValue(11)
            self.assertEqual(second.minimum['medal'].value(), 11)
            self.assertEqual(editor.cards[('1002',)].summary_values['medal'].toolTip(), '继承 · 11 级起')
            self.assertFalse(rule.enabled['medal'].isChecked())

            editor.scope.buttons['global'].click()
            self.assertTrue(editor.room_section.isHidden())
            self.assertFalse(editor.global_rules.isHidden())
            editor.scope.buttons['room'].click()
            self.assertEqual(second.minimum['medal'].value(), 11)
            self.assertFalse(rule.enabled['medal'].isChecked())
            dialog.auto_save.flush()
            expected = {'global': {'medal': {'minimum': 11}},
                        'rooms': {'1001': {'medal': {'minimum': 0}, 'glory': 8}, '1002': {}}}
            self.assertEqual(self.window.settings[BILI_LEVEL_SETTING], expected)
            with patch.dict(os.environ):
                os.environ.pop('DDM_NO_SAVE', None)
                config.save(self.window.current_state(), raise_errors=True)
                saved = config.load()['settings']
            reopened = DanmakuSettingsPage(saved)
            try:
                self.assertEqual(reopened.values()[BILI_LEVEL_SETTING], expected)
                other = reopened.bili_levels
                reopened.show()
                other.scope.setValue('room')
                self.assertEqual(list(other.cards), [('1001',), ('1002',)])
                self.assertIsNone(other.cards[('1001',)].controls)
                other.cards[('1001',)].toggle.click()
                reopened_rule = other.cards[('1001',)].controls
                self.assertEqual(reopened_rule.minimum['glory'].value(), 8)
                self.assertFalse(reopened_rule.enabled['medal'].isChecked())
                self.assertFalse(reopened_rule.follow['medal'].isChecked())
                for width in (420, 1050):
                    reopened.resize(width, 750)
                    APP.processEvents()
                    self.assertEqual(reopened.scroll.horizontalScrollBar().maximum(), 0)
                    self.assertLess(reopened_rule.enabled['medal'].geometry().right(), reopened_rule.width())
                    self.assertLess(reopened_rule.steppers['glory'].geometry().bottom(), reopened_rule.height())
            finally:
                reopened.close()
                reopened.deleteLater()
            first.remove.click()
            editor.picker.search.clear()
            self.assertEqual(results(editor.picker), ['1001'])
            self.assertEqual(editor.values()['rooms'], {'1002': {}})
            page.reset()
            dialog.auto_save.flush()
            self.assertEqual(self.window.settings[BILI_LEVEL_SETTING], {})
        finally:
            dialog.auto_save.stop()
            dialog.close()
            dialog.deleteLater()

    def test_level_scope_and_profile_resize_enclosing_card_and_scroll_area(self):
        self.window.settings[BILI_LEVEL_SETTING] = {'rooms': {'2001': {'glory': 8}}}
        rooms = {str(room): {'name': f'测试主播 {room}'} for room in range(2001, 2030)}
        with patch.object(self.window.settings_control, 'streamer_rooms', return_value=rooms):
            dialog = self.window._create_settings_dialog()
        try:
            dialog.show()
            dialog.nav.setCurrentRow(dialog.PAGE_INDEX['danmaku'])
            APP.processEvents()
            page = dialog.danmaku_page
            editor = page.bili_levels
            blocking = page.sections.section('blocking')
            focus = page.sections.section('focus')
            following = page.sections.section('sc_placement')

            def check_height():
                QTest.qWait(45)
                editor_bottom = editor.mapTo(blocking, QPoint(0, editor.height())).y()
                self.assertEqual(blocking.height() - editor_bottom,
                                 blocking.layout().contentsMargins().bottom())
                for upper, lower in ((blocking, focus), (focus, following)):
                    self.assertEqual(lower.y() - upper.geometry().bottom() - 1,
                                     page.sections.grid.verticalSpacing())
                return blocking.height(), page.scroll.verticalScrollBar().maximum()

            for width, height in ((1240, 805), (760, 890)):
                with self.subTest(width=width):
                    dialog.resize(width, height)
                    initial_height, initial_scroll = check_height()
                    editor.scope.buttons['room'].click()
                    collapsed_height, collapsed_scroll = check_height()
                    self.assertGreater(collapsed_height, initial_height)
                    profile = editor.cards[('2001',)]
                    self.assertFalse(profile.toggle.isCheckable())
                    page.scroll.ensureWidgetVisible(profile.toggle, 0, 12)
                    viewport = page.scroll.viewport()
                    header_y = profile.toggle.mapTo(viewport, QPoint()).y()
                    ranges = []
                    bar = page.scroll.verticalScrollBar()

                    def watch_range(_minimum, _maximum):
                        ranges.append(page.scroll.updatesEnabled())

                    bar.rangeChanged.connect(watch_range)
                    profile.toggle.click()
                    expanded_height, expanded_scroll = check_height()
                    bar.rangeChanged.disconnect(watch_range)
                    self.assertLessEqual(sum(ranges), 1)
                    self.assertEqual(profile.toggle.mapTo(viewport, QPoint()).y(), header_y)
                    self.assertGreater(expanded_height, collapsed_height)
                    self.assertGreater(expanded_scroll, collapsed_scroll)
                    page.scroll.ensureWidgetVisible(profile, 0, 12)
                    self.assertLess(profile.mapTo(blocking, QPoint(0, profile.height())).y(), blocking.height())
                    editor.scope.buttons['global'].click()
                    self.assertEqual(check_height(), (initial_height, initial_scroll))
                    editor.scope.buttons['room'].click()
                    self.assertEqual(check_height(), (expanded_height, expanded_scroll))
                    profile.toggle.click()
                    self.assertEqual(check_height(), (collapsed_height, collapsed_scroll))
                    editor.scope.buttons['global'].click()
                    self.assertEqual(check_height(), (initial_height, initial_scroll))
        finally:
            dialog.auto_save.stop()
            dialog.close()
            dialog.deleteLater()

    def test_level_scope_switch_paints_only_final_scroll_geometry(self):
        rooms = {str(room): {'name': f'测试主播 {room}', 'folder': f'分组 {room // 15}'}
                 for room in range(2001, 2080)}
        self.window.settings[BILI_LEVEL_SETTING] = {'rooms': {'2001': {}, '2002': {}}}
        with patch.object(self.window.settings_control, 'streamer_rooms', return_value=rooms):
            dialog = self.window._create_settings_dialog()
        try:
            dialog.resize(1220, 800)
            dialog.show()
            dialog.nav.setCurrentRow(dialog.PAGE_INDEX['danmaku'])
            QTest.qWait(65)
            page = dialog.danmaku_page
            scope = page.bili_levels.scope
            viewport = page.scroll.viewport()
            content = page.scroll.widget()
            bar = page.scroll.verticalScrollBar()
            bar.setValue(scope.mapTo(content, QPoint()).y() - viewport.height() // 2)
            QTest.qWait(30)
            anchor = scope.mapTo(viewport, QPoint()).y()
            painted = []

            class Paints(QObject):
                def eventFilter(self, watched, event):
                    if event.type() == QEvent.Paint:
                        painted.append((scope.value(), scope.mapTo(viewport, QPoint()).y(), bar.maximum()))
                    return False

            observer = Paints(viewport)
            viewport.installEventFilter(observer)
            for target in ('room', 'global') * 3:
                with self.subTest(scope=target):
                    painted.clear()
                    QTest.mouseClick(scope.buttons[target], Qt.LeftButton)
                    QTest.qWait(60)
                    self.assertEqual(scope.value(), target)
                    self.assertEqual({y for _, y, _ in painted}, {anchor})
                    self.assertEqual({maximum for mode, _, maximum in painted if mode == target}, {bar.maximum()})
        finally:
            dialog.auto_save.stop()
            dialog.close()
            dialog.deleteLater()

    def test_merge_level_profiles_edits_whole_group_or_a_selected_room(self):
        medal = {'minimum': 10}
        rooms = {'1001': {'medal': medal}, '1002': {'medal': medal}, '1003': {'medal': medal, 'glory': 0}}
        page = DanmakuSettingsPage({BILI_LEVEL_SETTING: {'rooms': rooms}})
        try:
            page.show()
            editor = page.bili_levels
            editor.scope.setValue('room')
            group = ('1001', '1002')
            self.assertTrue(editor.merge.isChecked())
            self.assertEqual(set(editor.cards), {group, ('1003',)})
            editor.merge.click()
            self.assertEqual(len(editor.cards), 3)
            disabled = editor.values()
            self.assertIs(disabled['merge_identical'], False)
            unmerged = DanmakuSettingsPage({BILI_LEVEL_SETTING: disabled})
            try:
                unmerged.bili_levels.scope.setValue('room')
                self.assertFalse(unmerged.bili_levels.merge.isChecked())
                self.assertEqual(len(unmerged.bili_levels.cards), 3)
            finally:
                unmerged.deleteLater()
            editor.merge.click()
            self.assertEqual(set(editor.cards), {group, ('1003',)})
            card = editor.cards[group]
            self.assertEqual(editor._profiles.indexOf(card), 0)
            APP.processEvents()
            self.assertEqual(card.summary_values['medal'].toolTip(), '10 级起')
            self.assertEqual(card.summary_values['glory'].toolTip(), '继承 · 关闭')
            self.assertLess(card.summary_values['medal'].x(), card.summary_values['glory'].x())
            card.toggle.click()
            card.controls.minimum['medal'].setValue(12)
            QTest.qWait(30)
            self.assertIs(editor.cards[group], card)
            self.assertEqual(editor.values()['rooms']['1001'], {'medal': {'minimum': 12}})
            self.assertEqual(editor.values()['rooms']['1002'], {'medal': {'minimum': 12}})
            card.avatars['1002'].click()
            card.controls.minimum['medal'].setValue(15)
            QTest.qWait(30)
            self.assertEqual(set(editor.cards), {('1001',), ('1002',), ('1003',)})
            saved = editor.values()
            self.assertEqual(saved['rooms']['1001'], {'medal': {'minimum': 12}})
            self.assertEqual(saved['rooms']['1002'], {'medal': {'minimum': 15}})
            self.assertTrue(saved['merge_identical'])
            editor.cards[('1002',)].controls.minimum['medal'].setValue(12)
            QTest.qWait(30)
            self.assertEqual(editor.cards[group].selected, '1002')
            editor.cards[group].remove.click()
            self.assertNotIn('1002', editor.values()['rooms'])
            self.assertIn('1001', editor.values()['rooms'])
            self.assertIn('1003', editor.values()['rooms'])
            notice = editor.undo_notice
            self.assertEqual(notice.undo_button.text(), '撤回')
            notice.undo_button.click()
            self.assertEqual(list(editor.values()['rooms']), ['1001', '1002', '1003'])
            card = editor.cards[group]
            self.assertTrue(card.expanded)
            if card.selected is not None:
                card.avatars[card.selected].click()
            card.remove.click()
            self.assertEqual(set(editor.values()['rooms']), {'1003'})
            self.assertEqual(notice.undo_button.text(), '全部撤回')
            notice.expand_button.click()
            notice.detail_rows['1001'].findChild(QPushButton).click()
            self.assertEqual(set(editor.values()['rooms']), {'1001', '1003'})
            self.assertEqual(notice.undo_button.text(), '撤回')
            notice.undo_button.click()
            self.assertEqual(list(editor.values()['rooms']), ['1001', '1002', '1003'])
            self.assertEqual(editor.values()['rooms']['1002'], {'medal': {'minimum': 12}})
            self.assertIn(group, editor.cards)
            reopened = DanmakuSettingsPage({BILI_LEVEL_SETTING: saved})
            try:
                reopened.bili_levels.scope.setValue('room')
                self.assertTrue(reopened.bili_levels.merge.isChecked())
                self.assertEqual(reopened.bili_levels.values(), saved)
            finally:
                reopened.deleteLater()
        finally:
            page.close()
            page.deleteLater()

    def test_focus_picker_reflows_and_keeps_both_rule_sets_when_disabled(self):
        from ddm.danmaku_focus import SETTING
        from ddm.settings_streamer_picker import StreamerPicker
        rooms = {str(i): {'name': f'主播 {i}', 'followed': True} for i in range(1001, 1011)}
        rooms['9999'] = {'name': '临时直播间', 'followed': False}
        self.window.settings[SETTING] = {'global': {'uids': ['77']}}
        with patch.object(self.window.settings_control, 'streamer_rooms', return_value=rooms):
            dialog = self.window._create_settings_dialog()
        try:
            dialog.resize(1100, 720)
            dialog.show()
            dialog.nav.setCurrentRow(dialog.PAGE_INDEX['danmaku'])
            QTest.qWait(90)
            page = dialog.danmaku_page
            editor = page.focus_rules
            collapsed = editor.height()
            self.assertFalse(editor.enabled_switch.isChecked())
            self.assertTrue(editor.scope.isHidden())
            editor.enabled_switch.click()
            QTest.qWait(90)
            self.assertGreater(editor.height(), collapsed)
            self.assertEqual(editor.users.item(0).data(Qt.UserRole), '77')
            editor.scope.buttons['room'].click()
            QTest.qWait(90)
            picker = editor.picker
            self.assertIsInstance(picker, StreamerPicker)
            picker.search.setText('9999')
            self.assertFalse(picker.model.rowCount())
            picker.search.setText('1001')
            picker.search.returnPressed.emit()
            self.assertEqual(editor.room_id, '1001')
            editor.independent.click()
            editor.uid.setText('88')
            editor.uid.returnPressed.emit()
            for width in (1100, 760):
                dialog.resize(width, 720)
                QTest.qWait(90)
                self.assertGreaterEqual(editor.columns.height(), editor.columns.minimumSizeHint().height())
                self.assertLess(editor.hint.geometry().bottom(), editor.height())
                self.assertEqual(page.sections.section('sc_placement').y() - editor.geometry().bottom() - 1,
                                 page.sections.grid.verticalSpacing())
            dialog.auto_save.flush()
            self.assertTrue(self.window.settings[SETTING]['enabled'])
            editor.enabled_switch.click()
            dialog.auto_save.flush()
            saved = self.window.settings[SETTING]
            self.assertFalse(saved['enabled'])
            self.assertEqual(list(saved['global']['users']), ['77'])
            self.assertEqual(list(saved['rooms']['1001']['users']), ['88'])
            self.assertTrue(editor.picker.isHidden())
        finally:
            dialog.auto_save.stop()
            dialog.close()
            dialog.deleteLater()

    def test_focus_rolling_toolbar_reactivates_user(self):
        from ddm.danmaku_focus import SETTING
        tile = self.window.wall.tiles[0]
        tile.room = {'room_id': '1001'}
        tile._show_danmaku_actions({'uid': 42, 'uname': '阿星', 'kind': 'danmaku'}, QPoint())
        disabled = APP.activePopupWidget()
        self.assertTrue(disabled.focus_button.isHidden())
        disabled.reject()
        self.window.settings[SETTING] = {'enabled': True, 'global': {'users': {'42': {'enabled': False}}}}
        tile._show_danmaku_actions({'uid': 42, 'uname': '阿星', 'kind': 'danmaku'}, QPoint())
        menu = APP.activePopupWidget()
        self.assertTrue(menu.focus_button.isEnabled())
        with patch.object(danmaku_actions.QToolTip, 'showText'):
            menu.focus_button.click()
        self.assertFalse(tile.video_danmaku._menu_open)
        users = self.window.settings[SETTING]['global']['users']
        self.assertEqual(users, {'42': {'name': '阿星', 'enabled': True}})

    def test_focus_context_tracks_sender_room_and_updates_open_settings(self):
        from ddm.danmaku_focus import SETTING, normalize_settings

        panel = self.window.wall.danmaku
        rules = normalize_settings({'enabled': True, 'global': {'uids': ['77']}, 'rooms': {'233': {'roles': []}}})
        self.window.settings[SETTING] = rules
        drawer = panel.focus_drawer
        drawer.configure(rules)
        drawer.set_sources(('1001', '233'))
        drawer.trigger.click()
        with patch.object(self.window.settings_control, 'streamer_rooms', return_value={'233': {'name': '阿星', 'followed': True}}):
            dialog = self.window._create_settings_dialog()
        try:
            dialog.show()
            dialog.nav.setCurrentRow(dialog.PAGE_INDEX['danmaku'])
            APP.processEvents()
            editor = dialog.danmaku_page.focus_rules
            self.assertEqual(editor.users.count(), 1)
            editor.scope.setValue('room')
            editor.picker.select_first()
            face = 'https://i0.hdslb.com/bfs/face/fixture.jpg'
            panel.add_event(dict(kind='danmaku', room_id='233', uid='42', uname='阿星', text='这条', face=face))
            APP.processEvents()
            panel._message_clicked(0, QPoint())
            menu = APP.activePopupWidget()
            self.assertTrue(menu.focus_button.isVisible())
            self.assertEqual(menu.focus_button.text(), '加入特看')
            self.assertTrue(menu.block_user_button.isVisible())
            panel.add_event(dict(kind='danmaku', room_id='1001', uid='9', uname='阿星', text='下一条'))
            with patch.object(danmaku_actions.QToolTip, 'showText'), patch.object(editor.avatars, 'request') as request:
                menu.focus_button.click()
                request.assert_called_with(face)
            self.assertFalse(editor.users.item(0).icon().isNull())
            self.assertEqual(editor.values()['rooms']['233']['users']['42']['face'], face)
            from PySide6.QtGui import QImage
            image = QImage(30, 30, QImage.Format_RGB32)
            image.fill(Qt.red)
            editor.scope.setValue('global')
            fallback = editor.users.item(0).icon().cacheKey()
            editor._avatar_loaded(face, image)
            self.assertEqual(editor.users.item(0).icon().cacheKey(), fallback)
            with patch.object(editor.avatars, 'request'):
                editor.scope.setValue('room')
            editor._avatar_loaded(face, image)
            icon = editor.users.item(0).icon().pixmap(24).toImage()
            self.assertEqual(icon.pixelColor(icon.rect().center()).red(), 255)
            self.assertEqual(drawer.feed.toPlainText(), '阿星：这条')
            self.assertEqual(editor.users.count(), 1)
            self.assertIn('阿星', editor.users.item(0).text())
            self.assertEqual(editor.users.item(0).data(Qt.UserRole), '42')
            self.assertEqual(list(editor.values()['global']['users']), ['77'])
            self.assertEqual(self.window.settings[SETTING], editor.values())
            editor.users.item(0).setCheckState(Qt.Unchecked)
            self.assertFalse(editor.values()['rooms']['233']['users']['42']['enabled'])
            self.assertTrue(self.window.settings[SETTING]['rooms']['233']['users']['42']['enabled'])
            editor.users.item(0).setSelected(True)
            editor.remove.click()
            self.assertFalse(editor.values()['rooms']['233']['users'])
            for uid in ('42', '0', ''):
                menu = danmaku_actions.show_comment_menu(panel, dict(room_id='233', uid=uid), None, QPoint())
                self.assertFalse(menu.focus_button.isEnabled())
                if uid == '42':
                    self.assertEqual(menu.focus_button.text(), '已加入特看')
                else:
                    self.assertIn('未提供有效 UID', menu.focus_button.toolTip())
                menu.reject()
            menu = danmaku_actions.show_comment_menu(panel, dict(room_id='other:233', uid='42'), None, QPoint())
            self.assertTrue(menu.focus_button.isHidden())
            menu.reject()
        finally:
            dialog.auto_save.stop()
            dialog.close()
            dialog.deleteLater()

    def test_menu_updates_loaded_and_lazy_settings_without_restoring_old_rules(self):
        dialog = self.window._create_settings_dialog()
        try:
            dialog.show()
            self.assertNotIn(dialog.PAGE_INDEX['danmaku'], dialog._loaded_pages)
            self.window.danmaku_blocking.block({'uid': '42', 'uname': 'User'}, 'huya:1', user=True)
            dialog.nav.setCurrentRow(dialog.PAGE_INDEX['danmaku'])
            APP.processEvents()
            page = dialog.danmaku_page
            self.assertEqual(page.blocked_users.users(), self.window.settings['danmaku_blocked_users'])
            self.window.danmaku_blocking.block({'text': 'fixture'}, '1001')
            self.assertEqual(page.block_edit.toPlainText(), 'fixture')
            page.keep_spin.setValue(500)
            dialog.auto_save.flush()
            self.assertEqual(self.window.settings['danmaku_block_words'], ['fixture'])
            self.assertEqual(self.window.settings['danmaku_blocked_users'][0]['uid'], '42')
        finally:
            dialog.auto_save.stop()
            dialog.close()
            dialog.deleteLater()

    def test_blocking_pushes_rules_to_isolated_settings_process(self):
        pushed = []
        class Process:
            def push_settings(self, values):
                pushed.append(values)
            def stop(self):
                pass
        self.window._settings_process = Process()
        self.window.danmaku_blocking.block({'text': 'fixture'}, '1001')
        self.assertEqual(pushed, [{'danmaku_block_words': ['fixture']}])
        self.window.danmaku_blocking.block({'uid': '42', 'text': '触发来源\n完整文本'}, '1001', user=True)
        rule = self.window.settings['danmaku_blocked_users'][0]
        self.assertEqual(pushed[-1], {'danmaku_blocked_users': [rule]})
        with patch.dict(os.environ):
            os.environ.pop('DDM_NO_SAVE', None)
            config.save(self.window.current_state(), raise_errors=True)
            saved = config.load()['settings']['danmaku_blocked_users']
        self.assertEqual(saved, [rule])
        self.assertEqual(saved[0]['source_text'], '触发来源\n完整文本')
        page = DanmakuSettingsPage({})
        try:
            page.sync_blocking(pushed[-1])
            self.assertEqual(page.values()['danmaku_blocked_users'], [rule])
        finally:
            page.deleteLater()


if __name__ == '__main__':
    if len(sys.argv) == 1:
        from checks.widget_cases import run_widget_cases
        results = [run_widget_cases(case, __file__)
                   for case in (FilterTests, BlockingEditorTests, BlockingTests)]
        raise SystemExit(int(any(results)))
    else:
        unittest.main()
