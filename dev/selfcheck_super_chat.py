"""Offline Super Chat state, snapshot, panel, and video-overlay regression."""
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QBuffer, QIODevice, QPoint, QRect, QThread, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFrame, QPushButton, QWidget

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DDM_NO_SAVE", "1")

from ddm import config, super_chat, theme  # noqa: E402
from ddm import app as app_module  # noqa: E402
from ddm.app import MainWindow  # noqa: E402
from ddm.video_danmaku import VideoDanmaku  # noqa: E402
from ddm.widgets import DanmakuPanel, SuperChatCard  # noqa: E402


def chat(chat_id, **values):
    now = int(time.time())
    return {
        "id": chat_id,
        "uid": "42",
        "uname": "测试用户",
        "message": "醒目留言内容",
        "price": 30,
        "start_time": now,
        "end_time": now + 120,
        "background_color": "#ffdd00",
        "background_price_color": "#ff8800",
        **values,
    }


def check_store():
    store = super_chat.SuperChatStore()
    first = store.upsert(chat("1"))
    assert first["super_chat_id"] == "1"
    store.upsert({**chat("1"), "message": "更新后的内容"})
    assert len(store.items) == 1
    assert store.items["1"]["message"] == "更新后的内容"
    store.upsert(chat("2"))
    assert [item["super_chat_id"] for item in store.active()] == ["1", "2"]
    store.remove(["1"])
    assert list(store.items) == ["2"], "删除要立即生效"
    store.upsert(chat("1", message="删除后的旧快照"))
    assert "1" not in store.items, "删除后迟到的快照不能把 SC 加回来"
    store.upsert(chat("2", source="snapshot", face="//example.invalid/face.png"))
    assert store.items["2"]["message"] == "醒目留言内容", "快照不能覆盖较新的实时内容"
    assert store.items["2"]["face"] == "https://example.invalid/face.png"
    store.upsert(chat("2", source="snapshot", face="https://example.invalid/different.png"))
    assert store.items["2"]["face"] == "https://example.invalid/face.png"
    snapshot_first = super_chat.SuperChatStore()
    snapshot_first.upsert({**chat("4"), "message": "快照先到",
                           "source": "snapshot"})
    snapshot_first.upsert({**chat("4"), "message": "实时后到",
                           "source": "websocket"})
    assert snapshot_first.items["4"]["message"] == "实时后到"
    expired = {**chat("3"), "start_time": 0, "end_time": int(time.time()) - 1}
    store.upsert(expired)
    assert "3" not in store.items, "已经过期的 SC 不应进入活动集合"
    assert store.expire(now=time.time() + 1000)
    assert not store.active()


def check_display_durations():
    from ddm.super_chat_model import SC_DURATION_DEFAULTS, sc_duration_overrides

    now = int(time.time())
    expected = {2: 5, 30: 60, 50: 120, 100: 300, 500: 1800, 1000: 3600, 2000: 7200}
    assert SC_DURATION_DEFAULTS == expected
    for price, duration in expected.items():
        normalized = super_chat.normalize(chat(str(price), price=price, start_time=now, end_time=0))
        assert normalized['end_time'] == now + duration
    platform = super_chat.normalize(chat('official', price=100, start_time=now - 20, end_time=now + 15))
    assert platform['end_time'] == now + 15
    snapshot = super_chat.normalize(chat('snapshot-only', price=50, start_time=0, end_time=now + 70))
    assert snapshot['start_time'] == now - 50 and snapshot['end_time'] == now + 70
    assert sc_duration_overrides({'30': 95, '50': 120, '100': -1, '500': True, '2000': '75'}) == {'30': 95}

    default = super_chat.SuperChatStore()
    default.upsert(platform)
    assert default.active(now)[0]['end_time'] == now + 15
    default.upsert(chat('two-yuan', price=2, start_time=now, end_time=0))
    assert default.expire(now + 5)
    assert default.history['two-yuan']['end_time'] == now + 5
    custom_low_price = super_chat.SuperChatStore(duration_overrides={'2': 15, '30': 75})
    custom_low_price.upsert(chat('two-yuan', price=2, start_time=now, end_time=now + 5))
    custom_low_price.upsert(chat('other-low-price', price=10, start_time=now, end_time=0))
    assert {item['price']: item['end_time'] for item in custom_low_price.active(now)} == {
        2: now + 15, 10: now + 75,
    }
    custom = super_chat.SuperChatStore(duration_overrides={'100': 70})
    custom.upsert(platform)
    assert custom.active(now + 40)[0]['end_time'] == now + 50
    custom.upsert(dict(platform, source='snapshot'))
    assert custom.active(now + 40)[0]['end_time'] == now + 50
    assert custom.items['official']['end_time'] == now + 15
    custom.duration_overrides = {'100': 30}
    assert custom.expire(now=now + 12)
    assert custom.timeline([])[0]['end_time'] == now + 10
    custom.duration_overrides = {}
    assert not custom.active(now + 12), '恢复默认不应重新显示已归档的 SC'
    custom.duration_overrides = {'50': 180}
    custom.upsert(chat('between-tiers', price=80, start_time=now, end_time=now + 15))
    assert custom.active(now)[0]['end_time'] == now + 180


def check_drawer_store():
    from ddm.super_chat_model import SC_HISTORY_LIMIT

    store = super_chat.SuperChatStore()
    now = int(time.time())
    for index in range(SC_HISTORY_LIMIT + 3):
        store.upsert(chat(str(index), start_time=now - SC_HISTORY_LIMIT - 10 + index, end_time=now - 1))
    assert len(store.history) == SC_HISTORY_LIMIT
    assert set(store.history).isdisjoint({'0', '1', '2'})
    store.upsert(chat('10', start_time=now, end_time=now + 120, source='snapshot'))
    assert '10' not in store.items, '迟到快照不能让已归档的 SC 重新展示'

    store.upsert(chat('live', start_time=now, end_time=now + 3))
    store.upsert(chat('other', start_time=now + 1, end_time=now + 4))
    store.upsert(chat('live', start_time=now, end_time=now + 3, source='snapshot'))
    active = {item['id']: item for item in store.active(now=now)}
    assert active['live']['end_time'] == now + 3 and active['other']['end_time'] == now + 4
    assert not store.expire(now=now + 2)
    assert store.expire(now=now + 3)
    assert list(item['id'] for item in store.active(now=now + 3)) == ['other']
    assert store.expire(now=now + 4)
    assert [item['id'] for item in store.timeline([])[-2:]] == ['live', 'other']
    assert len(store.history) == SC_HISTORY_LIMIT
    store.remove(['live'])
    assert 'live' not in store.history
    store.dismiss('other')
    assert not store.active(now=now + 1)
    store.upsert(chat('received-first', start_time=now, price=30, end_time=now + 9))
    store.upsert(chat('received-second', start_time=now, price=100, end_time=now + 8))
    for moment in (now, now + 8):
        store.expire(now=moment)
        same_second = [entry['id'] for entry in store.timeline(store.active(now=moment))
                       if entry['id'].startswith('received-')]
        assert same_second == ['received-first', 'received-second']


def check_focus_drawer(app):
    from ddm.danmaku import _Handler
    from ddm.danmaku_focus import active_rule, avatar_url, matches, normalize
    from ddm.settings_danmaku_focus import FocusSettings

    messages = []
    handler = _Handler(messages.append)
    for guard, expected in ((1, 'governor'), (2, 'admiral'), (3, 'captain'), (0, 'admin')):
        handler._on_danmaku(SimpleNamespace(room_id=123, room_owner_uid=42), SimpleNamespace(
            uid=9, uname='用户', msg='无牌', dm_type=0, privilege_type=guard, admin=int(not guard)))
        assert not messages[-1]['medal'] and matches(messages[-1], normalize({'roles': [expected]}))
    handler._on_danmaku(SimpleNamespace(room_id=123), SimpleNamespace(
        uid=9, uname='用户', msg='头像', dm_type=0, mode_info={'user': {'base': {'face': '//i0.hdslb.com/face.jpg'}}}))
    assert avatar_url(messages[-1]['face']) == 'https://i0.hdslb.com/face.jpg'
    assert not avatar_url('https://hdslb.com.invalid/face.jpg')
    event = dict(kind='danmaku', room_id='123', uid='42', uname='主播甲', text='开播', bili_anchor_uid=42)
    levels = normalize({'roles': [], 'medal': 20, 'glory': 30})
    for owner, level, match in ((42, 20, True), (42, 19, False), (43, 30, False)):
        medal = dict(owner_uid=owner, level=level)
        assert bool(matches(dict(event, bili_fan_medal=medal), levels)) == match
    assert not matches(dict(event, bili_glory_level=29), levels)
    assert matches(dict(event, bili_glory_level=30), levels)
    assert not matches(dict(event, platform='other'), normalize(None))
    assert not matches(dict(event, uid='', bili_anchor_uid=''), normalize(None))

    panel = DanmakuPanel()
    panel.setAttribute(Qt.WA_DontShowOnScreen)
    panel.resize(388, 430)
    drawer, sc = panel.focus_drawer, panel.super_chat_drawer
    drawer.set_sources(('123', '456'))
    sc.set_room('123')
    panel.show()
    try:
        app.processEvents()
        assert drawer.trigger.isHidden() and not drawer.trigger.isEnabled()
        drawer.configure({'enabled': True})
        app.processEvents()
        assert sc.trigger.geometry().right() < drawer.trigger.x() and not drawer.trigger.icon().isNull()
        with patch.object(drawer, '_refresh_surface') as focus_style, patch.object(sc, '_refresh_surface') as sc_style:
            with patch.object(panel, '_closing', True, create=True):
                theme.signals().changed.emit(theme.mode())
                focus_style.assert_not_called()
                sc_style.assert_not_called()
            theme.signals().changed.emit(theme.mode())
            focus_style.assert_called_once()
            sc_style.assert_called_once()
        panel.add_events([event, dict(event, kind='gift'), dict(event, uid=8, text='普通')])
        assert not drawer.entries
        original = panel.body.toPlainText()
        sc.trigger.click()
        drawer.trigger.click()
        assert drawer.opened and not sc.opened and len(drawer.entries) == 1
        assert panel.body.toPlainText() == original and '普通' not in drawer.feed.toPlainText()
        assert drawer.feed.toPlainText() == '主播甲：开播'
        editor = FocusSettings({}, {'123': {'name': '甲'}, '456': {'name': '乙', 'live': True},
                                    '789': {'name': '未关注', 'followed': False}, 'other:1': {'name': '其他平台'}})
        assert not editor.enabled_switch.isChecked() and editor.scope.isHidden()
        editor.enabled_switch.click()
        editor.scope.setValue('room')
        assert {card.room_id for _, cards in editor.picker.groups for card in cards} == {'123', '456'}
        editor.picker.live_only.click()
        editor.picker.search.setText('乙')
        editor.picker.select_first()
        assert editor.room_id == '456' and editor.columns.isHidden()
        assert not editor.independent.isChecked() and not editor.uid.isEnabled()
        editor.independent.setChecked(True)
        assert not any(check.isChecked() for check in editor.roles.values())
        assert not editor.users.count()
        editor.uid.setText('not-a-uid')
        editor._add()
        assert not editor.users.count()
        editor.uid.setText('008，8 9')
        editor._add()
        editor.levels['glory'].setValue(30)
        assert list(editor.values()['rooms']['456']['users']) == ['8', '9']
        drawer.configure(editor.values())
        panel.add_events([dict(event, room_id='456', text='客房主播'),
                          dict(event, room_id='456', uid='8', text='指定', bili_glory_level=30),
                          dict(event, uid=8, text='同人别房')])
        assert len(drawer.entries) == 2 and drawer.feed.toPlainText().count('指定') == 1
        assert '客房主播' not in drawer.feed.toPlainText() and '同人别房' not in drawer.feed.toPlainText()
        editor.independent.setChecked(False)
        drawer.configure(editor.values())
        assert '客房主播' in drawer.feed.toPlainText() and '指定' not in drawer.feed.toPlainText()
        restored = editor.values()
        assert active_rule(restored, '456') is restored['global']
        editor.set_rules(restored)
        editor.independent.setChecked(True)
        assert list(editor.values()['rooms']['456']['users']) == ['8', '9']
        assert editor.levels['glory'].value() == 30
        drawer.configure(editor.values())
        assert '客房主播' not in drawer.feed.toPlainText() and '指定' in drawer.feed.toPlainText()
        editor.enabled_switch.click()
        drawer.configure(editor.values())
        assert not drawer.opened and drawer.trigger.isHidden() and not drawer.entries
        assert not drawer.feed.toPlainText() and '指定' in panel.body.toPlainText()
        editor.enabled_switch.click()
        assert editor.values()['rooms']['456']['users']['8']['enabled']
        drawer.configure(restored)
        drawer.trigger.click()
        editor.deleteLater()
        panel.filter_events(lambda e: e['room_id'] != '456')
        assert drawer.feed.toPlainText().endswith('开播')
        panel.set_max_blocks(20)
        panel.add_events([dict(event, text=str(i)) for i in range(26)])
        assert len(drawer.entries) == drawer.feed.document().blockCount() == 20
        panel.add_event(dict(event, uid=8))
        assert len(drawer.entries) == drawer.feed.document().blockCount() == 19
        assert drawer.feed.toPlainText().splitlines()[0].endswith('：7')
        sc.trigger.click()
        assert sc.opened and not drawer.opened and not drawer.entries
        panel.apply_super_chat_settings({'super_chat_drawer_enabled': False})
        drawer.trigger.click()
        assert drawer.opened and drawer.feed.document().blockCount() == 19
        panel.clear()
        assert not drawer.entries and not drawer.feed.toPlainText()
        panel.set_max_blocks(300)
        panel.add_events([dict(event, text=str(i)) for i in range(250)])
        assert len(drawer.entries) == drawer.feed.document().blockCount() == drawer.LIMIT
        bar = drawer.feed.verticalScrollBar()
        bar.setValue(0)
        panel.add_event(event)
        assert bar.value() < bar.maximum() and len(drawer.entries) == drawer.LIMIT
        drawer.set_sources(('456',))
        assert not drawer.entries and not drawer.feed.toPlainText()
        panel.add_event(dict(event, room_id='456', text='换房'))
        assert drawer.feed.toPlainText().strip().endswith('换房')
        QTest.keyClick(drawer.handle, Qt.Key_Home)
        assert not drawer.opened
        QTest.mousePress(drawer.trigger, Qt.LeftButton, pos=drawer.trigger.rect().center())
        end = drawer.trigger.rect().center() + QPoint(0, 150)
        QTest.mouseMove(drawer.trigger, end)
        QTest.mouseRelease(drawer.trigger, Qt.LeftButton, pos=end)
        assert drawer.opened and drawer.height() == 150
        drawer.set_sources(('other:123',))
        assert not drawer.opened and drawer.trigger.isHidden()
    finally:
        panel.close()
        panel.deleteLater()


def check_drawer_widget(app):
    panel = DanmakuPanel()
    panel.setAttribute(Qt.WA_DontShowOnScreen)
    panel.resize(600, 530)
    drawer = panel.super_chat_drawer
    drawer.set_room('123')
    panel.show()
    try:
        now = int(time.time())
        expired = super_chat.normalize(chat('older', start_time=now - 90, end_time=now - 1))
        current = super_chat.normalize(chat('current', start_time=now, price=100))
        panel.add_events([dict(kind='danmaku', uname='观众', text=str(index)) for index in range(40)])
        panel.set_super_chats([current])
        history = [super_chat.normalize(chat(f'history-{index}', start_time=now - 300 + index, end_time=now - 1))
                   for index in range(123)]
        drawer.set_entries([*history, expired, current])
        assert len(drawer.entries) == 120 and drawer.entries[0]['id'] == 'history-5'
        drawer.set_entries([expired, current])
        QTest.qWait(20)
        assert drawer.trigger.isVisible() and drawer.trigger.text() == 'SC'
        assert drawer.trigger.width() == drawer.trigger.height() == 24
        assert drawer.trigger.geometry().center().y() == panel.header.rect().center().y()
        drawer.trigger.clearFocus()
        header = panel.header.grab().toImage()
        point = drawer.trigger.pos() + QPoint(3, 5)
        ratio = header.devicePixelRatio()
        assert header.pixelColor(point * ratio) == header.pixelColor((point - QPoint(6, 0)) * ratio), (
            'The idle SC button should share the header background')
        assert panel.header.layout().indexOf(drawer.trigger) == panel.header.layout().indexOf(panel.font_controls) + 1
        assert drawer.trigger.x() > panel.font_controls.geometry().right()
        assert '显示 2/120 条，已过期 1 条' in drawer.trigger.toolTip()
        assert not drawer.opened and panel.super_chats.isVisible()
        QTest.mousePress(drawer.trigger, Qt.LeftButton, pos=drawer.trigger.rect().center())
        QTest.mouseMove(drawer.trigger, drawer.trigger.rect().center() + QPoint(0, 250))
        QTest.mouseRelease(drawer.trigger, Qt.LeftButton, pos=drawer.trigger.rect().center() + QPoint(0, 250))
        QTest.qWait(30)
        assert drawer.opened and drawer.height() == 250, drawer.height()
        original = theme.mode()
        try:
            for mode, accent in (('dark', '#62dacc'), ('dark', '#f98fc4'), ('light', '#503288')):
                theme.configure_appearance({'appearance_accent': accent})
                theme.apply(mode)
                image = panel.header.grab().toImage()
                dot = panel.header.layout().itemAt(0).widget()
                assert image.pixelColor(dot.geometry().center() * image.devicePixelRatio()) == QColor(theme.ACCENT)
                assert image.pixelColor(point * image.devicePixelRatio()) == QColor(theme.ACCENT)
                expected = '#20242c' if mode == 'dark' else '#ffffff'
                assert drawer.trigger.palette().buttonText().color() == QColor(expected)
        finally:
            theme.configure_appearance({'appearance_accent': ''})
            theme.apply(original)
        assert not panel.super_chats.isVisible() and panel.body.height() >= 76
        grip = drawer.handle.geometry()
        assert grip.left() > 0 and grip.right() < drawer.rect().right()
        assert grip.bottom() < drawer.rect().bottom()
        assert panel._at_scroll_tail()
        assert drawer._placement[0] == 2
        panel.apply_super_chat_settings({'super_chat_drawer_entry_limit': 1})
        assert [entry['id'] for entry in drawer.entries] == ['current']
        assert set(drawer.cards) == {'current'}
        panel.apply_super_chat_settings({'super_chat_drawer_entry_limit': 2})
        assert [entry['id'] for entry in drawer.entries] == ['older', 'current']
        panel.apply_super_chat_settings({})
        assert drawer.cards['older'].findChild(QPushButton) is None
        assert drawer.cards['current'].findChild(QPushButton) is None
        past = drawer.cards['older']
        assert past.status.text() == '已过期' and past.status.clock_ink is not None
        card = drawer.cards['current']
        assert card.status.text().startswith('剩余') and card.status.clock_ink is None
        painted = past.grab().toImage()
        scale = painted.devicePixelRatio()
        assert painted.pixelColor(round(2 * scale), round(past.height() * scale / 2)) == QColor(
            super_chat.super_chat_palette(30)['background_bottom_color'])
        assert painted.pixelColor(round(past.width() * scale / 2), round(3 * scale)) == theme.qcolor(theme.CONTENT_HOVER)
        palette = super_chat.super_chat_palette(100)
        painted = card.grab().toImage()
        scale = painted.devicePixelRatio()
        probe_x = round(card.width() * scale / 2)
        assert painted.pixelColor(probe_x, round(3 * scale)) == QColor(palette['background_color'])
        assert painted.pixelColor(probe_x, round((card.header.height() + 2) * scale)) == QColor(palette['background_bottom_color'])
        with patch('ddm.super_chat_model.time.time', return_value=now + 121):
            card.tick()
            assert card.status.text() == '已过期' and card.status.clock_ink is not None
        card.tick()

        recent = [super_chat.normalize(chat(str(index), start_time=now + index)) for index in range(1, 22)]
        drawer.set_entries([expired, current, *recent])
        QTest.qWait(30)
        assert drawer._placement[1][-1] == '21'
        scroll = drawer.scroll.verticalScrollBar()
        assert scroll.maximum() > 0 and scroll.value() == scroll.maximum(), (scroll.value(), scroll.maximum())
        scroll.setValue(0)
        drawer.set_entries([expired, current, *recent, super_chat.normalize(chat('latest', start_time=now + 22))])
        QTest.qWait(30)
        assert scroll.value() == 0, '正在翻阅历史时不能被新 SC 拉回底部'
        panel.resize(320, 530)
        QTest.qWait(20)
        assert drawer._placement[0] == 1
        assert drawer.cards['current'].x() == drawer.cards['older'].x()
        assert drawer.cards['current'].width() > 250
        panel.resize(780, 530)
        panel.apply_super_chat_settings({'super_chat_drawer_columns': 3})
        QTest.qWait(20)
        assert drawer._placement[0] == 3
        assert drawer.cards['1'].x() > drawer.cards['current'].x() > drawer.cards['older'].x()
        panel.apply_super_chat_settings({'super_chat_drawer_columns': 3, 'super_chat_drawer_column_width': 300})
        assert drawer._placement[0] == 2
        panel.apply_super_chat_settings({'super_chat_drawer_columns': 3, 'super_chat_drawer_column_width': 450})
        assert drawer._placement[0] == 1
        panel.apply_super_chat_settings({'super_chat_drawer_columns': 1, 'super_chat_drawer_column_width': 160})
        assert drawer._placement[0] == 1
        origin = drawer.handle.rect().center()
        target = origin - QPoint(0, drawer.height() - drawer._snap_height())
        QTest.mousePress(drawer.handle, Qt.LeftButton, pos=origin)
        QTest.mouseMove(drawer.handle, target)
        assert drawer.opened and drawer.handle.text() == '松开收回'
        assert drawer.handle.geometry().bottom() < drawer.rect().bottom()
        QTest.mouseRelease(drawer.handle, Qt.LeftButton, pos=drawer.handle.rect().center())
        QTest.qWait(250)
        assert not drawer.opened and panel.super_chats.isVisible()
        drawer.trigger.setFocus()
        QTest.keyClick(drawer.trigger, Qt.Key_Space)
        assert drawer.opened
        QTest.mouseClick(drawer.handle, Qt.LeftButton)
        assert drawer.opened
        QTest.mouseDClick(drawer.handle, Qt.LeftButton)
        QTest.qWait(20)
        assert not drawer.opened and panel.super_chats.isVisible()
        drawer.trigger.click()
        assert drawer.opened
        QTest.keyClick(drawer.handle, Qt.Key_Home)
        assert not drawer.opened
        drawer.trigger.click()
        drawer.set_room('987')
        assert not drawer.entries and not drawer.cards
        panel.apply_super_chat_settings({'super_chat_drawer_enabled': False})
        assert not drawer.opened and drawer.trigger.isHidden()
        assert panel.super_chats.isVisible()
    finally:
        panel.close()


def check_floating_drawer(app):
    from ddm.danmaku_float_window import DanmakuFloatWindow
    from ddm.wall_widgets import WallGrid

    owner = WallGrid([], layout_id='1x1')
    panel = owner.danmaku
    owner.pane_danmaku._install_panel_menu(panel)
    floating = DanmakuFloatWindow(owner, owner.pane_danmaku, QRect(40, 40, 450, 560))
    floating.setAttribute(Qt.WA_ShowWithoutActivating)
    floating.setAttribute(Qt.WA_DontShowOnScreen)
    floating.attach_panel(panel)
    floating.show()
    drawer = panel.super_chat_drawer
    drawer.set_room('123')
    try:
        drawer.trigger.click()
        app.processEvents()
        handle = drawer.handle
        press = handle.mapToGlobal(handle.rect().center())
        top = press - QPoint(0, drawer.height() + 1)
        QTest.mousePress(handle, Qt.LeftButton, pos=handle.mapFromGlobal(press))
        QTest.mouseMove(handle, handle.mapFromGlobal(press - QPoint(0, 40)))
        assert drawer.opened
        QTest.mouseMove(handle, handle.mapFromGlobal(top))
        assert not drawer.opened, 'Dragging the handle all the way to the top must collapse the drawer'
        QTest.mouseRelease(handle, Qt.LeftButton, pos=handle.mapFromGlobal(top))
        app.processEvents()
        assert not drawer.opened

        drawer.trigger.click()
        app.processEvents()
        press = handle.mapToGlobal(handle.rect().center())
        top = press - QPoint(0, drawer.height())
        QTest.mousePress(handle, Qt.LeftButton, pos=handle.mapFromGlobal(press))
        QTest.mouseMove(handle, handle.mapFromGlobal(press - QPoint(0, 40)))
        QTest.mouseRelease(handle, Qt.LeftButton, pos=handle.mapFromGlobal(top))
        assert not drawer.opened, 'The release position must be honored if the last move stops short'

        drawer.trigger.click()
        app.processEvents()
        point = drawer.mapTo(floating, QPoint(3, 38))

        def alpha():
            app.processEvents()
            image = floating.grab().toImage()
            return image.pixelColor(point * image.devicePixelRatio()).alpha()

        assert alpha() == 255
        floating.set_material({'danmaku_float_glass_enabled': True, 'danmaku_float_glass_opacity': 60})
        empty_alpha = alpha()
        assert abs(empty_alpha - 183) <= 1, empty_alpha
        drawer.set_entries([super_chat.normalize(chat('glass'))])
        assert drawer.scroll.isVisible() and abs(alpha() - empty_alpha) <= 1
        drawer.toggle()
        assert abs(alpha() - empty_alpha) <= 1
        drawer.toggle()
        floating.set_material({'danmaku_float_glass_enabled': False})
        assert alpha() == 255
    finally:
        floating.hide()
        owner.deleteLater()
    print('PASS: floating SC drawer collapses at the top and shares the chat glass background')


def check_drawer_avatar_download():
    from ddm import images

    avatar_color = QColor('#1eb980')
    avatar = QImage(24, 24, QImage.Format_RGB32)
    avatar.fill(avatar_color)
    image_buffer = QBuffer()
    image_buffer.open(QIODevice.WriteOnly)
    assert avatar.save(image_buffer, 'PNG')
    payload = bytes(image_buffer.data())
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            requests.append(self.path)
            self.send_response(200)
            self.send_header('Content-Type', 'image/png')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    def wait_for_avatar(card):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            QApplication.processEvents()
            if card.avatar_image.pixmap is not None:
                assert card.avatar_image.pixmap.toImage().pixelColor(12, 12) == avatar_color
                painted = card.avatar.grab().toImage()
                assert painted.pixelColor(painted.width() // 2, painted.height() // 2) == avatar_color
                return
            time.sleep(.01)
        raise AssertionError(f"{card.entry['id']} 没有在头像下载完成后更新")

    with TemporaryDirectory(prefix='ddm-sc-drawer-') as directory, \
            patch.object(images, 'REPO', directory), ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        panel = DanmakuPanel()
        panel.setAttribute(Qt.WA_DontShowOnScreen)
        panel.resize(320, 365)
        drawer = panel.super_chat_drawer
        drawer.set_room('123')
        try:
            url = f'http://127.0.0.1:{server.server_port}'
            now = int(time.time())
            entries = [super_chat.normalize(chat(str(index), face=f'{url}/{index}.png',
                     start_time=now - 100 + index, end_time=now - 1 if index < 11 else now + 100))
                       for index in range(12)]
            drawer.set_entries(entries)
            panel.show()
            QTest.qWait(80)
            assert not requests
            drawer.trigger.click()
            wait_for_avatar(drawer.cards['11'])
            assert '/0.png' not in requests, requests
            assert images.load_cached_image(f'{url}/11.png', 'sc-avatars') is not None
            drawer.scroll.verticalScrollBar().setValue(0)
            wait_for_avatar(drawer.cards['0'])
            drawer.scroll.verticalScrollBar().setValue(drawer.scroll.verticalScrollBar().maximum())
            QTest.qWait(80)
            assert requests.count('/11.png') == 1 and requests.count('/0.png') == 1
        finally:
            panel.close()
            server.shutdown()
            thread.join()


def check_text_contrast():
    def contrast(first: QColor, second: QColor) -> float:
        def luminance(color):
            values = []
            for value in (color.redF(), color.greenF(), color.blueF()):
                values.append(value / 12.92 if value <= .03928
                              else ((value + .055) / 1.055) ** 2.4)
            return .2126 * values[0] + .7152 * values[1] + .0722 * values[2]
        low, high = sorted((luminance(first), luminance(second)))
        return (high + .05) / (low + .05)

    expected = {
        "#ffdd00": "#20242c",
        "#ffffff": "#20242c",
        "#1f2a44": "#ffffff",
        "#7b1029": "#ffffff",
    }
    for background, foreground in expected.items():
        text = super_chat.readable_text_color(background)
        assert text.name() == foreground, (background, text.name())
        assert contrast(QColor(background), text) >= 4.5
        assert super_chat.readable_text_color(QColor(background)).name() == foreground


def check_snapshot():
    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"code": 0, "data": {"list": None}}

    with patch.object(super_chat.requests, "get", return_value=Response()) as request:
        with patch.object(super_chat.bili, "_resolve_room_id", return_value="456"):
            assert super_chat.snapshot_events("123") == []
        assert request.call_args.kwargs["params"] == {"room_id": "456"}

    class Failing:
        status_code = 503

        def raise_for_status(self):
            raise RuntimeError("network")

        def json(self):
            raise ValueError("Service unavailable response is HTML")

    with patch.object(super_chat.requests, "get", return_value=Failing()):
        try:
            super_chat.snapshot_events("123")
        except RuntimeError:
            pass
        else:
            raise AssertionError("snapshot_events must expose network failures to its worker")

    with patch.object(super_chat, "snapshot_events", side_effect=RuntimeError("network")):
        worker = super_chat.SuperChatSnapshot("123")
        loaded = []
        worker.loaded.connect(lambda room_id, items: loaded.append((room_id, items)))
        worker.run()
        assert loaded == [("123", [])], "snapshot failure must degrade to an empty list"


def check_snapshot_retirement(app):
    class RunningSnapshot(QThread):
        loaded = Signal(str, list)

        def __init__(self, room_id, parent=None):
            super().__init__(parent)
            self.room_id = str(room_id)
            self.started = False

        def run(self) -> None:
            self.started = True
            while not self.isInterruptionRequested():
                self.msleep(5)

    with patch.object(app_module, "SuperChatSnapshot", RunningSnapshot), \
            patch.object(MainWindow, "refresh_status"), \
            patch.object(MainWindow, "refresh_stats"):
        window = MainWindow([], [], layout_id="1x1", state={"plugins_enabled": []})
        loader = RunningSnapshot("123", window)
        window._super_chat_snapshots["123"] = loader
        loader.start()
        try:
            deadline = time.monotonic() + 2
            while not loader.started and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.01)
            assert loader.started
            window._super_chat_snapshots.pop("123")
            loader.requestInterruption()
            window._super_chat_retired.append(loader)
            assert loader.wait(500)
            window._on_super_chat_snapshot_finished("123", loader)
            assert loader not in window._super_chat_retired
            assert window._super_chat_snapshots == {}
        finally:
            loader.requestInterruption()
            loader.wait(1000)
            window.close()
        assert app is not None


def check_websocket_adapter():
    from ddm.danmaku import _Handler

    events = []
    handler = _Handler(events.append)
    open_chat = SimpleNamespace(
        room_id=1, uid=2, open_id="open", uname="观众",
        uface="https://example.invalid/avatar.png", message_id=345,
        message="Open Live SC", rmb=50, timestamp=1, start_time=2,
        end_time=3, guard_level=0, fans_medal_level=0,
        fans_medal_name="", fans_medal_wearing_status=False, msg_id="m")
    handler._on_open_live_super_chat(None, open_chat)
    assert events[-1]["super_chat_id"] == "345"
    assert events[-1]["price"] == 50
    assert events[-1]["face"] == "https://example.invalid/avatar.png"
    handler._on_open_live_super_chat(
        None, SimpleNamespace(message_id=346, message="", msg="Open Live alias",
                              rmb=10, start_time=2, end_time=3, uid=2,
                              uname="观众"))
    assert events[-1]["message"] == "Open Live alias"
    handler._on_open_live_super_chat_delete(
        None, SimpleNamespace(message_ids=[345, 346]))
    assert events[-1] == {"kind": "super_chat_delete", "ids": ["345", "346"]}


def check_room_lifecycle():
    from selfcheck_video_danmaku import Client, Snapshot

    with patch.object(app_module, "SuperChatSnapshot", Snapshot), \
            patch.object(MainWindow, "refresh_status"), \
            patch.object(MainWindow, "refresh_stats"):
        window = MainWindow([], [], layout_id="1x1", state={"plugins_enabled": []})
        try:
            client = Client("123")
            window._danmaku_clients["123"] = client
            window._load_super_chat_snapshot("123", client)
            first = window._super_chat_snapshots["123"]
            window._on_danmaku_message(client, {"kind": "super_chat_delete", "ids": ["deleted"]})
            first.loaded.emit("123", [super_chat.normalize(chat("deleted"), source="snapshot")])
            assert not window._super_chats["123"].active(), "Delete before the first snapshot must persist"

            window._stop_danmaku_client("123")
            retired_client = client
            client = Client("123")
            window._danmaku_clients["123"] = client
            window._danmaku, window._danmaku_room = client, "123"
            window._danmaku_retired.append(retired_client)
            window._on_danmaku_finished("123", retired_client)
            assert window._danmaku_clients["123"] is client
            assert window._danmaku is client and window._danmaku_room == "123"
            assert retired_client not in window._danmaku_retired
            window._on_danmaku_status(retired_client, "旧连接已断开")
            assert "123" not in window._danmaku_status
            window._load_super_chat_snapshot("123", retired_client)
            assert "123" not in window._super_chat_snapshots
            window._load_super_chat_snapshot("123", client)
            current = window._super_chat_snapshots["123"]
            first.loaded.emit("123", [super_chat.normalize(chat("stale"), source="snapshot")])
            assert "123" not in window._super_chats, "A retired snapshot must not affect a new connection"
            current.loaded.emit("123", [super_chat.normalize(chat("current"), source="snapshot")])
            assert set(window._super_chats["123"].items) == {"current"}
            window._dismiss_super_chat('123', 'current')
            assert 'current' in window._super_chats['123'].items
            assert not window._super_chats['123'].active(), 'Local close must not delete the source event'
            window._on_super_chat_snapshot_finished("123", first)
            assert window._super_chat_snapshots["123"] is current
            assert first not in window._super_chat_retired
            window._closing = True
            current.loaded.emit("123", [super_chat.normalize(chat("closing"), source="snapshot")])
            assert "closing" not in window._super_chats["123"].items
        finally:
            window.close()


def check_drawer_room_lifecycle():
    from selfcheck_video_danmaku import Client

    with patch.object(MainWindow, "refresh_status"), patch.object(MainWindow, "refresh_stats"):
        window = MainWindow([], [], layout_id="1x1", state={"plugins_enabled": []})
        try:
            lifecycle = window.danmaku_lifecycle
            panel = window.wall.danmaku
            panel._linked_room_id = '123'
            drawer = panel.super_chat_drawer
            drawer.set_room('123')
            client = window._danmaku_clients['123'] = Client('123')
            foreign = window._danmaku_clients['456'] = Client('456')
            now = int(time.time())
            with patch.object(lifecycle, 'panels', return_value=[panel]):
                window._on_danmaku_message(client, dict(chat('open', end_time=now + 10), kind='super_chat'))
                window._on_danmaku_message(foreign, dict(chat('foreign'), kind='super_chat'))
                assert [entry['id'] for entry in drawer.entries] == ['open']
                assert drawer.entries[0]['end_time'] == now + 10
                window._on_video_danmaku_settings_changed({'super_chat_duration_overrides': {'30': 25}})
                assert drawer.entries[0]['end_time'] == now + 25
                assert panel.super_chats._events[0]['end_time'] == now + 25
                window._on_video_danmaku_settings_changed({'super_chat_duration_overrides': {}})
                assert drawer.entries[0]['end_time'] == now + 10
                window._stop_danmaku_client('123')
                assert not drawer.entries and 'open' in window._super_chats['123'].items
                with patch('ddm.super_chat_model.time.time', return_value=now + 13):
                    window._tick_super_chats()
                    assert [entry['id'] for entry in drawer.entries] == ['open']
                    assert 'open' in window._super_chats['123'].history
                    window._danmaku_clients['123'] = client
                    window._publish_super_chats('123')
                    assert [entry['id'] for entry in drawer.entries] == ['open']
                    window._on_danmaku_message(client, {'kind': 'super_chat_delete', 'ids': ['open']})
                    assert not drawer.entries
        finally:
            window.close()


def check_drawer_open_only_history():
    from selfcheck_video_danmaku import Client

    with patch.object(MainWindow, 'refresh_status'), patch.object(MainWindow, 'refresh_stats'):
        window = MainWindow([], [], layout_id='1x1', state={'plugins_enabled': []})
        second_panel = DanmakuPanel()
        try:
            lifecycle = window.danmaku_lifecycle
            first_panel = window.wall.danmaku
            lifecycle.connect_danmaku_panel(second_panel)
            first, second = (panel.super_chat_drawer for panel in (first_panel, second_panel))
            for panel in (first_panel, second_panel):
                panel.resize(620, 520)
                panel._linked_room_id = '123'
                panel.super_chat_drawer.set_room('123')
            client = window._danmaku_clients['123'] = Client('123')
            foreign = window._danmaku_clients['456'] = Client('456')
            now = int(time.time())
            with patch.object(lifecycle, 'panels', return_value=[first_panel, second_panel]), \
                    patch('ddm.super_chat_model.time.time', return_value=now) as clock:
                window._on_danmaku_message(client, chat(
                    'legacy', kind='super_chat', start_time=now - 10, end_time=now - 1))
                store = window._super_chats['123']
                assert 'legacy' in store.history
                window._on_video_danmaku_settings_changed({'super_chat_drawer_keep_expired_only_open': True})
                assert not store.history and not first.entries

                window._on_danmaku_message(client, chat('closed', kind='super_chat', end_time=now + 1))
                clock.return_value = now + 2
                first.toggle()
                assert first.opened and not first.entries and not store.history and not store.items
                window._on_super_chat_snapshot('123', [chat('snapshot', start_time=now, end_time=now + 1)])
                assert not first.entries and not store.history

                second.toggle()
                assert second.opened
                window._on_danmaku_message(client, chat('keep', kind='super_chat', end_time=now + 3))
                window._on_danmaku_message(client, chat('active', kind='super_chat', end_time=now + 20))
                window._on_danmaku_message(foreign, chat('other-room', kind='super_chat', end_time=now + 3))
                clock.return_value = now + 4
                window._tick_super_chats()
                assert set(store.history) == {'keep'}
                assert not window._super_chats['456'].history
                first.toggle()
                assert not first.opened and second.opened and set(store.history) == {'keep'}
                second.toggle()
                assert not second.opened and not store.history and set(store.items) == {'active'}
                first.toggle()
                assert [entry['id'] for entry in first.entries] == ['active']
        finally:
            window.close()
            second_panel.close()


def check_widgets(app):
    panel = DanmakuPanel()
    overlay = VideoDanmaku()
    now = int(time.time())
    items = [
        super_chat.normalize(chat("1", message="第一条", price=30)),
        super_chat.normalize(chat("2", message="第二条", price=50,
                                  background_color="#ff88aa")),
    ]
    try:
        panel.resize(480, 420)
        panel.set_super_chats(items)
        panel.show()
        app.processEvents()
        assert panel.super_chats.isVisible()
        assert panel.super_chats._cards[0].message.text() == "第二条"
        assert panel.super_chats._cards[0].price.text() == "¥50"
        assert panel.super_chats._cards[0].name.textFormat() == Qt.PlainText
        assert panel.super_chats._cards[0].message.textFormat() == Qt.PlainText
        assert "#FFFFFF" in panel.super_chats._cards[0].styleSheet()
        card = panel.super_chats._cards[0]
        panel.super_chats.presentation.collapse(card.chat_id)
        app.processEvents()
        old_width = card.width()
        with patch.object(card, 'setStyleSheet', wraps=card.setStyleSheet) as apply_style:
            with (patch.object(card, 'set_event', wraps=card.set_event) as bind,
                  patch.object(card, 'raise_', wraps=card.raise_) as raise_card):
                panel.resize(680, 420)
                app.processEvents()
                bind.assert_not_called()
                raise_card.assert_not_called()
            assert card.width() > old_width
            apply_style.assert_not_called()
            panel.super_chats.presentation.expand(card.chat_id, manual=True)
            app.processEvents()
            assert apply_style.called and card.message.isVisible()
        panel.resize(480, 420)
        panel.set_super_chats([
            super_chat.normalize(chat("dark", background_color="#1f2a44")),
        ])
        app.processEvents()
        assert "#FFFFFF" in panel.super_chats._cards[0].styleSheet()
        panel.set_super_chats([*items, super_chat.normalize(chat("3", message="第三条"))])
        panel.resize(480, 420)
        app.processEvents()
        visible = sum(card.isVisible() for card in panel.super_chats._cards)
        assert visible == 3, 'Every active SC must be visible'
        for first, second in zip(panel.super_chats._cards, panel.super_chats._cards[1:]):
            assert first.geometry().bottom() < second.y(), 'SCs must form separate rows'
        assert panel.super_chats.width() < panel.body.viewport().width() / 2
        assert panel.super_chats.x() >= panel.body.viewport().width() / 2
        assert panel.super_chats.parentWidget() is panel, "SC must not be scrolled by QTextBrowser"
        panel.set_placeholder("New room")
        assert not panel.super_chats._events and panel.super_chats.isHidden()

        overlay.resize(800, 450)
        overlay.set_enabled(True)
        overlay.set_active(True)
        overlay.set_super_chats(items)
        overlay.show()
        app.processEvents()
        assert overlay.super_chat_overlay.isVisible()
        image = overlay.super_chat_overlay.grab().toImage()
        assert image.pixelColor(image.width() - 30, 100).alpha() > 0
        overlay.set_super_chats([
            super_chat.normalize(chat(
                "dark", message="DARK", uname="NAME",
                background_color="#1f2a44", background_price_color="#0b1220")),
        ])
        app.processEvents()
        dark = overlay.super_chat_overlay.grab().toImage()
        region = dark.rect().intersected(
            overlay.super_chat_overlay.rect().adjusted(
                dark.width() - 360, 0, 0, min(200, dark.height())))
        assert any(dark.pixelColor(x, y).lightness() > 180
                   for y in range(region.top(), region.bottom() + 1)
                   for x in range(region.left(), region.right() + 1)), \
            "dark SC background needs light text"
        overlay.resize(140, 180)
        app.processEvents()
        assert overlay.super_chat_overlay.width() <= overlay.width()
        assert overlay.super_chat_overlay.height() <= overlay.height()
        small = overlay.super_chat_overlay.grab().toImage()
        assert any(small.pixelColor(x, y).alpha() > 0
                   for y in range(small.height()) for x in range(small.width()))
        overlay.set_enabled(False)
        assert overlay.super_chat_overlay.isHidden()
        assert len(overlay.super_chats) == 1, "关闭弹幕只隐藏 SC，不能清掉状态"
        overlay.set_enabled(True)
        assert overlay.super_chat_overlay.isVisible()
        overlay.clear()
        assert overlay.super_chat_overlay.isHidden() and not overlay.super_chats
        assert overlay.add_event({"kind": "gift"}) is False
    finally:
        panel.close()
        overlay.close()


def check_avatar_header_and_edges(app):
    avatar = QPixmap(64, 64)
    avatar.fill(QColor('#dd22bb'))
    event = super_chat.normalize(chat('avatar', price=100, face='https://example.invalid/avatar.png',
                                      background_color='#ddeeff', background_bottom_color='#234567',
                                      background_price_color='#ff8800'))
    card = SuperChatCard()
    overlay = VideoDanmaku()
    try:
        with patch.object(super_chat, 'load_cached_image', return_value=avatar):
            card.resize(340, 100)
            card.set_event(event)
            card.show()
            overlay.resize(1200, 600)
            overlay.apply_settings({'super_chat_opacity': 100})
            overlay.set_enabled(True)
            overlay.set_active(True)
            overlay.set_super_chats([event])
            overlay.show()
            app.processEvents()
        assert card.avatar_image.pixmap.cacheKey() == avatar.cacheKey()
        assert card.left.parentWidget() is card.user_details
        assert card.left.x() >= card.name.geometry().right()
        assert card.price.y() >= card.name.geometry().bottom()
        assert card.message.font().pixelSize() == 14
        image = card.avatar.grab().toImage()
        assert image.pixelColor(image.width() // 2, image.height() // 2).name() == '#dd22bb'
        sc = overlay.super_chat_overlay
        image = sc.render_image()
        rect = sc.card_rects()[0].translated(-sc._content_origin)
        scale = image.devicePixelRatio()
        def pixel(x, y):
            return image.pixelColor(round((rect.x() + x) * scale), round((rect.y() + y) * scale))
        assert pixel(22, 18).name() == '#dd22bb', 'Video SC must paint the sender avatar'
        assert pixel(rect.width() - 60, 5).name() == '#fff1c5', 'User information must use the light official header'
        assert any(0 < pixel(x, y).alpha() < 255 for x in range(9) for y in range(9)), \
            'Rounded corners must retain fractional alpha instead of a binary mask'
        before = sc.avatar_image.pixmap.cacheKey()
        sc.avatar_image._loaded('https://example.invalid/old-avatar.png', QPixmap(16, 16))
        assert sc.avatar_image.pixmap.cacheKey() == before, 'Late avatars must not replace the current sender'
        sc.set_chats([event], .35)
        baseline = sc.render_image()
        base_rect = sc.card_rects()[0].translated(-sc._content_origin)
        sc.set_chats([event, super_chat.normalize(chat('low', price=30, background_color='#ff0000')),
                      super_chat.normalize(chat('middle', price=50, background_color='#00ff00'))], .35)
        stacked = sc.render_image()
        front = sc.card_rects()[0].translated(-sc._content_origin)
        for x, y in ((2, 50), (7, 38), (rect.width() - 4, 50)):
            single_pixel = baseline.pixelColor(round((base_rect.x() + x) * scale), round((base_rect.y() + y) * scale))
            stack_pixel = stacked.pixelColor(round((front.x() + x) * scale), round((front.y() + y) * scale))
            assert single_pixel == stack_pixel, 'Rear colours must not bleed into foreground edges'
    finally:
        card.close()
        overlay.close()


def check_quick_card_mask(app):
    parent = QWidget()
    parent.resize(640, 360)
    overlay = VideoDanmaku(parent)
    overlay.setGeometry(parent.rect())
    try:
        # Quick hides its raster controller with an off-widget pixel. The SC
        # sibling must use the real video mask instead of inheriting that pixel.
        overlay._quick_requested = True
        overlay._suppress_quick_raster_surface()
        region = QRegion(QRect(0, 0, 640, 340))
        overlay.setMask(region)
        overlay.set_enabled(True)
        overlay.set_active(True)
        parent.show()
        app.processEvents()
        items = [super_chat.normalize(chat('quick-mask'))]
        for _ in range(2):
            overlay.set_super_chats(items)
            card = overlay.super_chat_overlay.card_rects()[0].toAlignedRect()
            sc = overlay.super_chat_overlay
            visible_mask = sc.mask().translated(sc._content_origin)
            assert visible_mask.subtracted(region).isEmpty()
            assert visible_mask.contains(card.center()), \
                'SC cards must remain inside the visible mask after every tick'
            assert sc.width() <= 342 and sc.height() <= 118, 'Native SC surface must stay card-sized'
            image = sc.render_image()
            assert any(image.pixelColor(x, y).alpha() > 0
                       for y in range(image.height()) for x in range(image.width()))
        overlay.super_chat_overlay.bind(overlay)
        assert overlay.super_chat_overlay.mask().translated(overlay.super_chat_overlay._content_origin).subtracted(region).isEmpty()
        overlay.set_native_video(False)
        overlay.super_chat_overlay.sync(overlay)
        assert overlay.mask() == region
        assert overlay.super_chat_overlay.mask().translated(overlay.super_chat_overlay._content_origin).subtracted(region).isEmpty()
    finally:
        overlay.clear()
        parent.close()


def check_official_palette(app):
    expected = (
        (30, '#EDF5FF', '#2A60B2'), (50, '#DBFFFD', '#427D9E'),
        (100, '#FFF1C5', '#E2B52B'), (500, '#FFEAD2', '#E09443'),
        (1000, '#FFE7E4', '#E54D4D'), (2000, '#FFD8D8', '#AB1A32'))
    for price, header, body in expected:
        for source in ('snapshot', 'websocket'):
            event = super_chat.normalize(chat(str(price), price=price, background_color='#010203',
                                             background_bottom_color='#040506'), source=source)
            assert event['background_color'] == header
            assert event['background_bottom_color'] == body
        card = SuperChatCard()
        overlay = VideoDanmaku()
        try:
            with patch('ddm.super_chat.motion.enabled', return_value=False):
                raw = chat(str(price), price=price, background_color='#FF0000',
                           background_bottom_color='#00FF00')
                card.resize(340, 100)
                card.set_event(raw)
                card.show()
                overlay.resize(1200, 600)
                overlay.apply_settings({'super_chat_opacity': 100})
                overlay.set_enabled(True)
                overlay.set_active(True)
                overlay.set_super_chats([dict(raw, kind='super_chat')])
                overlay.show()
                app.processEvents()
            panel_image = card.grab().toImage()
            assert panel_image.pixelColor(panel_image.width() // 2, 4).name() == header.lower()
            assert panel_image.pixelColor(5, panel_image.height() - 12).name() == body.lower()
            assert panel_image.pixelColor(panel_image.width() - 20, panel_image.height() - 10).name() == body.lower(), \
                'The SC text viewport must keep its official body background'
            sc = overlay.super_chat_overlay
            image = sc.render_image()
            rect = sc.card_rects()[0].translated(-sc._content_origin)
            ratio = image.devicePixelRatio()
            pixel = lambda x, y: image.pixelColor(round((rect.x() + x) * ratio), round((rect.y() + y) * ratio))
            assert pixel(rect.width() / 2, 4).name() == header.lower()
            assert pixel(5, rect.height() - 12).name() == body.lower()
            assert any(pixel(x, y).red() > 245 and pixel(x, y).green() > 245 and pixel(x, y).blue() > 245
                       for y in range(62, 90) for x in range(12, 120)), 'SC body text must be white'
            sc.presentation.collapse()
            rect = sc.card_rects()[0].translated(-sc._content_origin)
            image = sc.render_image()
            assert pixel(rect.width() / 2, 4).name() == header.lower()
            assert rect.height() == 36
        finally:
            card.close()
            overlay.close()
    for price, minimum in ((0, 30), (49, 30), (99, 50), (499, 100), (999, 500),
                           (1999, 1000), (5000, 2000)):
        assert super_chat.super_chat_palette(price) == super_chat.super_chat_palette(minimum)
    palette = super_chat.super_chat_palette(30)
    palette['background_color'] = '#FF0000'
    assert super_chat.super_chat_palette(30)['background_color'] == '#EDF5FF'


def check_dense_panel(app):
    from PySide6.QtGui import QWheelEvent

    panel = DanmakuPanel()
    panel.resize(406, 401)
    panel.show()
    app.processEvents()
    stack = panel.super_chats

    def wheel(widget, delta=-120):
        center = widget.rect().center()
        event = QWheelEvent(center, widget.mapToGlobal(center), QPoint(), QPoint(0, delta),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        app.sendEvent(widget, event)
        app.processEvents()
        assert event.isAccepted()

    def visible_cards():
        shown = []
        for card in stack._cards[:len(stack._events)]:
            rect = card.geometry().translated(stack._content.pos())
            area = stack.rect() if stack.mask().isEmpty() else stack.mask().boundingRect()
            if area.intersects(rect):
                assert area.contains(rect), ('SC row clipped', rect, area)
                shown.append(card)
        assert shown
        return shown

    try:
        events = [chat(str(i), start_time=i, message='这是一条用于核对中文换行的醒目留言，继续加油！')
                  for i in range(6)]
        panel.set_super_chats(events)
        for i in (1, 3, 4, 5):
            stack.presentation.collapse(str(i))
        app.processEvents()
        first, second, third = stack._cards[:3]
        for card in (first, third):
            body = card.message
            assert body.y() >= card.header.height(), 'SC body overlaps the header'
            assert body.document().size().height() <= body.viewport().height(), 'SC text clipped'
        assert first in visible_cards() and stack._scroll_maximum > 0
        seen = set(visible_cards())
        wheel(first.message.viewport())
        assert stack._scroll_offset > 0
        seen.update(visible_cards())
        for _ in events:
            wheel(visible_cards()[0].header)
            seen.update(visible_cards())
        assert len(seen) == len(events)
        assert stack._cards[-1] in visible_cards()
        wheel(stack._cards[-1].name, 12000)
        assert stack._scroll_offset == 0
        QTest.mouseClick(second.name, Qt.LeftButton)
        app.processEvents()
        assert second in visible_cards() and not second.message.isHidden()

        panel.set_super_chats([chat('long', price=100, message='一条特别长的留言' * 100), *events])
        app.processEvents()
        bar = first.message.verticalScrollBar()
        assert first in visible_cards() and bar.maximum() > 0
        wheel(first.message.viewport())
        assert bar.value() > 0 and stack._scroll_offset == 0
        bar.setValue(bar.maximum())
        wheel(first.message.viewport())
        assert stack._scroll_offset > 0
        wheel(second.message.viewport(), 120)
        assert stack._scroll_offset == 0 and bar.value() == bar.maximum()
        wheel(first.message.viewport(), 120)
        assert bar.value() < bar.maximum()

        panel.set_super_chats(events[:1])
        app.processEvents()
        assert stack.mask().isEmpty() and stack._scroll_offset == 0
        header = panel.height() - panel.body.viewport().height()
        for height in (76, 88, 94, 200):
            panel.resize(406, header + height)
            app.processEvents()
            line = first.message.document().begin().layout().lineAt(0)
            assert first.isVisible() and first.message.viewport().height() >= line.height(), height
    finally:
        panel.close()
    print('PASS: dense panel shows whole SC cards and chains body scrolling to the stack')


def check_adaptive_content(app):
    samples = ('第一行 abc\n第二行 gypq', '这是一条较长的醒目留言，全部正文应该完整展示。' * 6,
               'https://example.invalid/' + 'abcdefghijklmnop' * 10,
               'A long message with several English words. ' * 8,
               '第一段\n\n第二段\n第三段 😀 表情与换行\nEND gypq')
    for scale in (1.0, 1.25, 2.0):
        for message in samples:
            event = chat('adaptive', message=message)
            width = round(340 * scale)
            height = super_chat.sc_card_height(event, width, scale)
            images = []
            for extra in (0, 50):
                image = QImage(width, height + round(extra * scale), QImage.Format_ARGB32_Premultiplied)
                image.fill(Qt.transparent)
                painter = QPainter(image)
                VideoDanmaku._paint_super_chat(painter, image.rect(), event, scale)
                painter.end()
                images.append(image)
            region = QRect(round(12 * scale), round(56 * scale), width - round(24 * scale), height - round(56 * scale))
            assert images[0].copy(region) == images[1].copy(region), 'Expanded SC text must match an unconstrained render'
            card = SuperChatCard()
            try:
                card.configure(scale, False)
                card.setFixedWidth(width)
                card.set_event(event)
                card.show()
                app.processEvents()
                assert card.message.text() == message
                assert card.message.document().size().height() <= card.message.viewport().height(), \
                    ('All panel SC text must fit', scale, len(message), card.height())
                assert card.height() == height
            finally:
                card.close()
    short = super_chat.sc_card_height(chat('short', message='short'), 340)
    long = super_chat.sc_card_height(chat('long', message=samples[1]), 340)
    assert long > short
    assert super_chat.sc_card_height(chat('compact', message=samples[1]), 340, collapsed=True) == 36


def check_settings_persistence():
    from ddm.settings_danmaku import DanmakuSettingsPage
    from ddm.super_chat_model import SC_DURATION_DEFAULTS

    expected = {'super_chat_scale': 140, 'super_chat_collapse_delay': 9,
                'super_chat_scale_with_video': True,
                'super_chat_position': [.2, .7], 'super_chat_panel_position': [.9, .1],
                'super_chat_position_sync': False,
                'super_chat_drawer_enabled': False, 'super_chat_drawer_columns': 3,
                'super_chat_drawer_keep_expired_only_open': True,
                'super_chat_drawer_column_width': 280,
                'super_chat_drawer_entry_limit': 200,
                'super_chat_duration_overrides': {'2': 12, '30': 90, '2000': 7205}}
    with patch.object(MainWindow, 'refresh_status'), patch.object(MainWindow, 'refresh_stats'):
        window = MainWindow([], [], state={'plugins_enabled': []})
        try:
            window._on_video_danmaku_settings_changed(expected)
            saved = window.current_state()
            assert window._save_timer.isActive()
        finally:
            window.close()
        with TemporaryDirectory(prefix='ddm-sc-settings-') as directory, \
                patch.object(config, 'CONFIG_PATH', str(Path(directory) / 'config.json')), \
                patch.dict(os.environ):
            os.environ.pop('DDM_NO_SAVE', None)
            config.save(saved)
            loaded = config.load()
        restored = MainWindow([], [], state=loaded)
        try:
            for key, value in expected.items():
                assert restored.settings[key] == value, (key, restored.settings[key])
            page = DanmakuSettingsPage(restored.settings)
            page.setAttribute(Qt.WA_DontShowOnScreen)
            try:
                assert page.values()['super_chat_drawer_enabled'] is False
                assert page.values()['super_chat_drawer_keep_expired_only_open'] is True
                assert not page.sc_drawer_keep_expired_only_open.isEnabled()
                assert page.values()['super_chat_drawer_columns'] == 3
                assert not page.sc_drawer_columns.isEnabled()
                assert page.values()['super_chat_drawer_column_width'] == 280
                assert not page.sc_drawer_column_width.isEnabled()
                assert page.values()['super_chat_drawer_entry_limit'] == 200
                assert not page.sc_drawer_entry_limit.isEnabled()
                assert page.values()['super_chat_duration_overrides'] == expected['super_chat_duration_overrides']
                assert page.sc_duration_spins[2].value() == 12
                assert page.sc_duration_spins[30].value() == 90
                assert page.sc_duration_spins[50].value() == 120
                page.resize(880, 590)
                page.show()
                QApplication.processEvents()
                swatches = page.sections.section('sc_duration').findChildren(QFrame, 'SCDurationSwatch')
                assert len(swatches) == len(SC_DURATION_DEFAULTS)
                for price, swatch in zip(SC_DURATION_DEFAULTS, swatches):
                    palette = super_chat.super_chat_palette(price)
                    pixels = swatch.grab().toImage()
                    assert pixels.pixelColor(pixels.width() // 2, pixels.height() // 4) == QColor(palette['background_color'])
                    assert pixels.pixelColor(pixels.width() // 2, pixels.height() * 3 // 4) == QColor(palette['background_bottom_color'])
                for width in (880, 410):
                    page.resize(width, 590)
                    QApplication.processEvents()
                    drawer_box = page.sections.section('sc_drawer').geometry()
                    duration_box = page.sections.section('sc_duration').geometry()
                    if width == 880:
                        assert drawer_box.top() == duration_box.top() and drawer_box.right() < duration_box.left()
                    else:
                        assert drawer_box.left() == duration_box.left() and drawer_box.bottom() < duration_box.top()
                    previous_bottom = 0
                    for spin in page.sc_duration_spins.values():
                        stepper_box = spin.parentWidget().geometry()
                        assert stepper_box.top() > previous_bottom and stepper_box.bottom() < duration_box.height()
                        previous_bottom = stepper_box.bottom()
                    selector = page.sc_drawer_columns
                    for index in range(selector.count()):
                        selector.setCurrentIndex(index)
                        # The shared selector reserves 46px for padding and the arrow.
                        assert selector.fontMetrics().horizontalAdvance(selector.currentText()) <= selector.width() - 46
                page.reset()
                assert page.values()['super_chat_drawer_enabled'] is True
                assert page.values()['super_chat_drawer_keep_expired_only_open'] is False
                assert page.sc_drawer_keep_expired_only_open.isEnabled()
                assert page.values()['super_chat_drawer_columns'] == 2
                assert page.values()['super_chat_drawer_column_width'] == 208
                assert page.sc_drawer_column_width.isEnabled()
                assert page.values()['super_chat_drawer_entry_limit'] == 120
                assert page.sc_drawer_entry_limit.isEnabled()
                assert page.values()['super_chat_duration_overrides'] == {}
                assert [spin.value() for spin in page.sc_duration_spins.values()] == [5, 60, 120, 300, 1800, 3600, 7200]
            finally:
                page.close()
        finally:
            restored.close()


def check_small_viewport_readability(app):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    from ddm.super_chat_layout import MIN_SC_SCALE, sc_body_padding, sc_message_document
    overlay = VideoDanmaku()
    event = super_chat.normalize(chat('readable', message='可读的长留言内容与最后一行 END。' * 40))
    try:
        overlay.resize(320, 180)
        overlay.set_enabled(True)
        overlay.set_active(True)
        overlay.show()
        with patch('ddm.super_chat.motion.enabled', return_value=False):
            overlay.set_super_chats([event])
            app.processEvents()
        sc = overlay.super_chat_overlay
        assert sc.presentation.is_collapsed(event), 'Small tiles start with a compact header'
        compact = sc.card_rects()[0]
        sc._activate(compact.center())
        expanded = sc.card_rects()[0]
        assert not sc.presentation.is_collapsed(event)
        assert expanded.height() > compact.height(), 'Expansion grows downward instead of shrinking type'
        assert expanded.top() == compact.top(), 'Expanding should preserve the card top'
        assert sc._paint_scale >= MIN_SC_SCALE
        assert sc_message_document(event, expanded.width(), sc._paint_scale).defaultFont().pixelSize() >= 12
        assert overlay.rect().contains(expanded.toAlignedRect()), 'Expanded content remains inside the video'
        baseline = sc.render_image()
        position = expanded.center() - sc._content_origin
        wheel = QWheelEvent(QPointF(position), QPointF(sc.mapToGlobal(position.toPoint())),
                            QPoint(), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(sc, wheel)
        assert wheel.isAccepted() and sc._body_offsets['readable'] > 0
        assert sc.render_image() != baseline, 'Scrolling must reveal a different part of the complete message'
        with patch('ddm.super_chat.motion.enabled', return_value=False):
            overlay.set_super_chats([event])
        assert not sc.presentation.is_collapsed(event), 'Refreshing the same SC must preserve explicit expansion'
        others = [super_chat.normalize(chat(str(number), price=2000, message=event['message']))
                  for number in (2, 3)]
        overlay.set_super_chats([event, *others])
        target = sc.chats[0]
        sc._activate(sc.card_rects()[0].center())
        expanded_ids = [item['id'] for item in sc.chats if not sc.presentation.is_collapsed(item)]
        assert expanded_ids == [target['id']], 'Small tiles keep the selected card readable by compacting the others'
        rect = sc.card_rects()[0]
        assert rect.height() - round(56 * sc._paint_scale) - 2 * sc_body_padding(sc._paint_scale) >= 12
        overlay.resize(200, 120)
        app.processEvents()
        sc.presentation.expand(target['id'])
        first = sc.card_rects()[0]
        position = first.topLeft() + QPointF(20, 5) - sc._content_origin
        wheel = QWheelEvent(position, QPointF(sc.mapToGlobal(position.toPoint())),
                            QPoint(), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(sc, wheel)
        assert sc._stack_offset > 0, 'Overflowing compact titles remain reachable by scrolling their headers'
        overlay.resize(960, 540)
        app.processEvents()
        assert not sc.presentation.is_collapsed(event)
        overlay.set_super_chats([])
        assert not sc._body_offsets, 'Room/message changes release scroll state'
    finally:
        overlay.close()


def check_theme_stability(app):
    theme.apply('dark')
    card = SuperChatCard()
    overlay = VideoDanmaku()
    try:
        with patch('ddm.super_chat.motion.enabled', return_value=False):
            card.resize(340, 120)
            card.set_event(chat('theme'))
            card.show()
            overlay.resize(800, 450)
            overlay.set_enabled(True)
            overlay.set_active(True)
            overlay.show()
            overlay.set_super_chats([super_chat.normalize(chat('theme'))])
            app.processEvents()
        buttons = [card.close_button, overlay.super_chat_overlay.close_button]
        baseline = [button.grab().toImage() for button in buttons]
        geometry = [button.geometry() for button in buttons]
        for mode in ('light', 'dark', 'light', 'dark'):
            theme.apply(mode)
            app.processEvents()
            assert [button.geometry() for button in buttons] == geometry
            for index, button in enumerate(buttons):
                assert button.grab().toImage() == baseline[index], (mode, index, 'SC close appearance changed')
    finally:
        card.close()
        overlay.close()
    print('PASS: panel and video SC close controls retain pixels and geometry across theme changes')


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(theme.qss())
    if sys.argv[1:] == ['--drawer-only']:
        check_display_durations()
        check_drawer_store()
        check_drawer_widget(app)
        check_focus_drawer(app)
        check_floating_drawer(app)
        check_drawer_avatar_download()
        check_drawer_room_lifecycle()
        check_drawer_open_only_history()
        check_settings_persistence()
        print('PASS: SC 抽屉拖拽、列数、历史上限、直播间隔离、头像与设置持久化')
        return
    if sys.argv[1:] == ['--theme-only']:
        check_theme_stability(app)
        return
    if sys.argv[1:] == ['--readability-only']:
        check_small_viewport_readability(app)
        check_adaptive_content(app)
        check_dense_panel(app)
        check_widgets(app)
        print('PASS: readable small SC, downward expansion, constrained body scrolling and existing panel/video widgets')
        return
    check_small_viewport_readability(app)
    check_theme_stability(app)
    check_official_palette(app)
    check_adaptive_content(app)
    check_dense_panel(app)
    check_store()
    check_display_durations()
    check_drawer_store()
    check_drawer_widget(app)
    check_focus_drawer(app)
    check_floating_drawer(app)
    check_drawer_avatar_download()
    check_text_contrast()
    check_snapshot()
    check_snapshot_retirement(app)
    check_websocket_adapter()
    check_room_lifecycle()
    check_drawer_room_lifecycle()
    check_drawer_open_only_history()
    check_settings_persistence()
    with patch('ddm.super_chat.motion.enabled', return_value=False):
        check_widgets(app)
        check_avatar_header_and_edges(app)
        check_quick_card_mask(app)
    print("Super Chat store, snapshot, panel, and video overlay: PASS")
    sys.stdout.flush()
    sys.stderr.flush()


if __name__ == "__main__":
    with patch.object(MainWindow, "_check_startup_update"), \
            patch.object(MainWindow, "_check_startup_plugins"):
        main()
