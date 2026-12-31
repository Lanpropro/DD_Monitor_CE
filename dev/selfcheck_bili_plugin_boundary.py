"""Built-in Bilibili interaction with offline account and request fixtures."""
from contextlib import ExitStack
from dataclasses import replace
import os
import json
from pathlib import Path
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEvent, QPoint, QPointF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPixmap, QTextCharFormat
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QScrollArea, QWidget
from ddm import bili, bili_intimacy, config, plugins
from ddm.app import MainWindow
from ddm.bili_interaction import bili_api
from ddm.bili_interaction.workers import request_message
from ddm.bili_interaction.composer import DanmakuComposer
from ddm.bili_interaction.emoticon_order import EmoticonOrder
from ddm.bili_interaction.emoticons import EmoticonPopup
from ddm.bili_interaction.gift_api import GiftItem, GiftTab
from ddm.bili_interaction.gift_controller import GiftController, GiftPanelState
from ddm.bili_interaction.gift_media import GiftImageLabel
from ddm.bili_interaction.gift_popup import GiftPopup
from ddm.bili_interaction.popup import upward_popup_geometry
from ddm.bili_interaction import super_chat_api as sc
from ddm.danmaku_widgets import DanmakuPanel
from ddm.super_chat_model import super_chat_palette

APP = QApplication.instance() or QApplication([])
STANDARD_SC_TIERS = tuple(sc.SuperChatTier(index, index, price, seconds, 50)
                          for index, (price, seconds) in enumerate(
                              [(30, 60), (50, 120), (100, 300), (500, 1800), (1000, 3600), (2000, 7200)], 4))


class SuperChatOrderTests(unittest.TestCase):
    cookies = {'SESSDATA': 'fixture', 'bili_jct': 'fixture'}
    tier = sc.SuperChatTier(3, 1, 2, 5, 10)
    offer = sc.SuperChatOffer(101, 99, 12, (tier,), 3000, '测试账号')

    def test_offer_uses_canonical_room_and_room_specific_tiers(self):
        room = {'room_id': 101, 'uid': 99, 'parent_area_id': 17, 'area_id': 9, 'live_status': 1}
        config = {'goods_id': 12, 'custom_gold': False, 'uinfo': {'base': {'name': '测试账号'}},
                  'price_configs': [{'id': 3, 'level': 1, 'price': 2, 'second': 5, 'limit': 10,
                                     'type_detail': {'can_buy': True}}]}
        with patch.object(sc, '_read', side_effect=[room, config]) as read, \
                patch.object(sc, 'get_wallet', return_value=3000):
            self.assertEqual(sc.load_offer('7', cookies=self.cookies), self.offer)
        self.assertEqual(read.call_args.kwargs, {'room_id': 101, 'ruid': 99, 'parent_area_id': 17, 'area_id': 9})

    def test_order_checks_price_and_context_before_a_single_post(self):
        def send(current=True, message='你好'):
            return sc.send_super_chat('7', self.offer, self.tier, message,
                                      cookies=self.cookies, still_current=lambda: current)

        response = Mock(status_code=200)
        response.json.return_value = {'code': 0, 'data': {'status': 4, 'order_id': 'fixture-order'}}
        with patch.object(sc, 'load_offer', return_value=self.offer) as load, \
                patch.object(sc.requests, 'post', return_value=response) as post:
            with self.assertRaises(ValueError):
                send(message='😀' * 6)
            with self.assertRaisesRegex(ValueError, '已取消'):
                send(current=False)
            load.return_value = sc.SuperChatOffer(101, 99, 12, (), 3000)
            with self.assertRaisesRegex(ValueError, '档位已变化'):
                send()
            load.return_value = sc.SuperChatOffer(101, 99, 12, (self.tier,), 1000)
            with self.assertRaisesRegex(ValueError, '余额不足'):
                send()
            post.assert_not_called()
            load.return_value = self.offer
            self.assertEqual(send(), sc.SuperChatReceipt('fixture-order', True))
            post.assert_called_once()
            form = post.call_args.kwargs['data']
            self.assertEqual((form['context_id'], form['ruid'], form['pay_gold']), (101, 99, 2000))
            self.assertEqual(json.loads(form['biz_extra']),
                             {'msg': '你好', 'biz_id': 3, 'level': 1, 'trans_key': '', 'sc_image_id': 0})
            self.assertFalse(post.call_args.kwargs['allow_redirects'])
            post.reset_mock()
            post.side_effect = requests.Timeout()
            with self.assertRaises(sc.GiftSendError) as error:
                send()
            self.assertTrue(error.exception.uncertain)
            post.assert_called_once()

    def test_custom_charge_matches_website_tier_and_rechecks_fan_medal_eligibility(self):
        locked = replace(self.tier, disabled_reason='请点亮本直播间粉丝牌')
        standard = sc.SuperChatTier(4, 2, 30, 60, 50)
        quote = replace(self.offer, custom_amount=True, tiers=(self.tier, standard), wallet=50000)
        current = replace(quote, tiers=(locked, standard))
        self.assertEqual(sc.custom_tier(quote, 310), standard)
        self.assertEqual(sc.validate_purchase(quote, standard, '你好', battery_amount=310), 31000)
        with self.assertRaisesRegex(ValueError, '整数倍'):
            sc.custom_tier(quote, 311)
        with self.assertRaisesRegex(ValueError, '未开放'):
            sc.custom_tier(replace(quote, custom_amount=False), 310)
        with self.assertRaisesRegex(ValueError, '粉丝牌'):
            sc.validate_purchase(current, locked, '你好', battery_amount=30)
        response = Mock(status_code=200)
        response.json.return_value = {'code': 0, 'data': {'status': 4, 'order_id': 'fixture-order'}}
        with patch.object(sc, 'load_offer', return_value=current), \
                patch.object(sc.requests, 'post', return_value=response) as post:
            with self.assertRaisesRegex(ValueError, '粉丝牌'):
                sc.send_super_chat('7', quote, self.tier, '你好', cookies=self.cookies, still_current=lambda: True)
            post.assert_not_called()
            sc.send_super_chat('7', quote, standard, '你好', cookies=self.cookies, still_current=lambda: True,
                               battery_amount=310)
            self.assertEqual(post.call_args.kwargs['data']['pay_gold'], 31000)
            self.assertEqual(json.loads(post.call_args.kwargs['data']['biz_extra'])['biz_id'], standard.id)

    def test_fan_medal_uses_room_scope_and_respects_platform_denial(self):
        medal = {'target_id': 99, 'medal_level': 2, 'is_lighted': 1}
        row = {'price': 2}
        self.assertEqual(sc._tier_disabled_reason(row, {'medal_info': medal}, 99), '')
        self.assertIn('未点亮', sc._tier_disabled_reason(row, {'medal_info': dict(medal, is_lighted=0)}, 99))
        self.assertIn('需要当前直播间', sc._tier_disabled_reason(row, {'medal_info': medal}, 98))
        restricted = dict(row, type_detail={'can_buy': False, 'not_buy_desc': '粉丝牌未点亮'})
        self.assertEqual(sc._tier_disabled_reason(restricted, {'medal_info': medal}, 99), '粉丝牌未点亮')


class RoomLookupTests(unittest.TestCase):
    cookies = {'SESSDATA': 'fixture', 'bili_jct': 'fixture', 'buvid3': 'fixture'}

    def test_room_info_resolves_canonical_and_short_room_ids(self):
        for supplied, room_id, uid in (('23255738', 23255738, 46768206), ('1', 5440, 9617619)):
            response = Mock(status_code=200)
            response.json.return_value = {'code': 0, 'data': {'room_id': room_id, 'uid': uid}}
            with self.subTest(room=supplied), patch.object(bili_api.requests, 'get', return_value=response) as get:
                self.assertEqual(bili_api.resolve_room(supplied, cookies=self.cookies), (str(room_id), uid))
                get.assert_called_once_with(
                    'https://api.live.bilibili.com/room/v1/Room/get_info',
                    params={'room_id': supplied}, headers=bili_api.HEADERS, cookies=self.cookies, timeout=10)

    def test_missing_room_stops_send_before_post(self):
        response = Mock(status_code=200)
        response.json.return_value = {'code': 1, 'message': '未找到该房间'}
        with patch.object(bili_api.requests, 'get', return_value=response), \
                patch.object(bili_api.requests, 'post') as post, \
                self.assertRaisesRegex(bili_api.BiliAPIError, '未找到该房间'):
            bili_api.send_danmaku('999999999', 'fixture', cookies=self.cookies)
        post.assert_not_called()

    def test_http_rejection_keeps_status_and_stops_send_before_post(self):
        for status in (412, 503):
            response = requests.Response()
            response.status_code = status
            with self.subTest(http=status), patch.object(bili_api.requests, 'get', return_value=response), \
                    patch.object(bili_api.requests, 'post') as post:
                with self.assertRaises(requests.HTTPError) as failure:
                    bili_api.send_danmaku('1', 'fixture', cookies=self.cookies)
                self.assertIn(f'HTTP {status}', request_message(failure.exception, sending=True))
                post.assert_not_called()
        self.assertIn('结果可能未确认', request_message(requests.Timeout(), sending=True))


class BiliChargeCatalogTests(unittest.TestCase):
    def test_charge_rights_are_scoped_to_the_resolved_streamer(self):
        def reply(data):
            response = Mock(status_code=200)
            response.json.return_value = {'code': 0, 'data': data}
            return response

        def tier(locked, *names):
            return {'right_list': [{'right_type': 'emote', **locked,
                                    'list': [{'name': name} for name in names]}]}

        cookies = {'SESSDATA': 'test', 'bili_jct': 'csrf', 'buvid3': 'device'}
        native = {'pkg_type': 1, 'emoticons': [{'emoticon_unique': 'upower_[UPOWER_77_原有表情]', 'perm': 0}]}
        room = reply({'room_id': 5555, 'uid': 77})
        standard = reply({'data': [native]})
        rights = reply({'rights': [
            tier({'locked': True}, '碰杯', '锁定'),
            tier({'locked': False}, '碰杯', '原有表情'),
            tier({}, '权限未知'),
        ]})
        with patch.object(bili_api.requests, 'get', side_effect=(room, standard, rights)) as get:
            ordinary, charge = bili_api.get_emoticons('5', cookies=cookies)
        self.assertEqual(get.call_args_list[1].kwargs['params']['room_id'], '5555')
        self.assertEqual(get.call_args.kwargs['params']['up_mid'], 77)
        self.assertEqual(get.call_args.kwargs['cookies'], cookies)
        self.assertEqual(ordinary, native)
        self.assertEqual(charge['pkg_name'], '充电表情')
        self.assertEqual({emote['emoticon_unique']: emote['perm'] for emote in charge['emoticons']},
                         {'upower_[UPOWER_77_碰杯]': 1, 'upower_[UPOWER_77_锁定]': 0,
                          'upower_[UPOWER_77_权限未知]': 0})

        with patch.object(bili_api.requests, 'get', side_effect=(room, standard, requests.Timeout())):
            self.assertEqual(bili_api.get_emoticons('5', cookies=cookies), [native])
        with patch.object(bili_api.requests, 'get', side_effect=(room, standard)):
            self.assertEqual(bili_api.get_emoticons('5', cookies=cookies, include_charge=False), [native])


class GiftPanelBatchTests(unittest.TestCase):
    def setUp(self):
        # Force one card per batch independently of the machine's speed.
        self.enterContext(patch('ddm.bili_interaction.gift_popup._BUILD_BUDGET_SECONDS', 0))
        self.anchor = QWidget()
        self.addCleanup(self.anchor.close)
        self.anchor.show()
        # Deliver any deactivation from closing the previous window before
        # installing a new picker, which correctly hides on that event.
        APP.processEvents()
        self.popup = GiftPopup(self.anchor, cache_dir=self.enterContext(tempfile.TemporaryDirectory()))
        self.addCleanup(self.popup.shutdown)
        self.items = tuple(GiftItem(f'gold:{n}', 'gold', n, f'礼物 {n}', 100, '', '', (1,), 1, False, '')
                           for n in range(1, 37))
        bag = replace(self.items[0], key='bag:1', source='bag', stock=1)
        self.state = GiftPanelState((GiftTab('main', '礼物', self.items), GiftTab('bag', '背包', (bag,))),
                                    wallet=1000)

    def finish_batches(self):
        for _ in self.items:
            if not self.popup._build_timer.isActive():
                break
            APP.processEvents()
        self.assertFalse(self.popup._build_timer.isActive())
        APP.processEvents()
        self.assertTrue(self.popup.isVisible())
        self.assertEqual(tuple(card.item for card in self.popup._cards), self.items)

    def test_partial_grid_reserves_final_size_and_obeys_latest_send_state(self):
        popup = self.popup
        popup.open_at(self.anchor)
        popup.set_state(self.state)
        self.assertEqual(len(popup._cards), 1)
        first = popup._cards[0]
        self.assertTrue(first.isEnabled())
        APP.processEvents()
        bar = popup.scroll.verticalScrollBar()
        extent, width = bar.maximum(), first.width()
        self.assertGreater(extent, 0)
        bar.setValue(extent)
        popup.set_state(replace(self.state, sending=True))
        self.assertFalse(first.isEnabled())
        self.finish_batches()
        self.assertIs(first, popup._cards[0])
        self.assertEqual((bar.maximum(), bar.value(), first.width()), (extent, extent, width))
        self.assertFalse(any(card.isEnabled() for card in popup._cards))
        popup.set_state(self.state)
        self.assertTrue(all(card.isEnabled() for card in popup._cards))

    def test_switch_cancels_pending_cards_and_keeps_bag_independent_of_wallet(self):
        popup = self.popup
        popup.open_at(self.anchor)
        popup.set_state(self.state)
        self.assertTrue(popup._build_timer.isActive())
        popup.tabs.setCurrentIndex(1)
        popup.set_state(replace(self.state, wallet_valid=False))
        APP.processEvents()
        self.assertFalse(popup._build_timer.isActive())
        self.assertEqual([card.item.key for card in popup._cards], ['bag:1'])
        self.assertTrue(popup._cards[0].isEnabled())
        self.assertEqual(popup.scroll.verticalScrollBar().maximum(), 0)
        popup.tabs.setCurrentIndex(0)
        self.assertFalse(popup._cards[0].isEnabled())
        popup.set_state(self.state)
        self.finish_batches()
        self.assertTrue(all(card.isEnabled() for card in popup._cards))

    def test_hidden_panel_and_super_chat_pause_work_until_return(self):
        from ddm.bili_interaction.super_chat_purchase import SuperChatPurchasePage
        popup = self.popup
        popup.set_state(self.state)
        APP.processEvents()
        self.assertFalse(popup._cards)
        popup.open_at(self.anchor)
        self.assertTrue(popup._build_timer.isActive())
        popup.hide()
        self.assertFalse(popup._build_timer.isActive())
        popup.open_at(self.anchor)
        session = Mock()
        session.display_profile.return_value = ('', '', None)
        page = SuperChatPurchasePage({'room_id': '101'}, session, Mock(generation=1), Mock(busy=False), popup)
        popup.show_super_chat(page)
        count = len(popup._cards)
        APP.processEvents()
        self.assertFalse(popup._build_timer.isActive())
        self.assertEqual(len(popup._cards), count)
        page.back_button.click()
        self.finish_batches()
        popup.tabs.setCurrentIndex(1)
        popup.tabs.setCurrentIndex(0)
        self.assertTrue(popup._build_timer.isActive())
        popup.shutdown()
        self.assertFalse(popup._build_timer.isActive())

    def test_reopening_keeps_equivalent_style_but_applies_a_changed_theme(self):
        from ddm.continuous_corners import source_stylesheet, stylesheet
        popup = self.popup
        popup.setStyleSheet(stylesheet(popup.styleSheet()))
        with patch.object(popup, 'setStyleSheet', wraps=popup.setStyleSheet) as apply:
            popup.open_at(self.anchor)
            apply.assert_not_called()
            popup.hide()
            with patch('ddm.bili_interaction.gift_popup.theme.ACCENT', '#010203'):
                popup.open_at(self.anchor)
                self.assertIn('#010203', source_stylesheet(popup.styleSheet()))
                apply.reset_mock()
                popup.hide()
                popup.open_at(self.anchor)
                apply.assert_not_called()

    def test_partial_grid_resize_keeps_slots_and_order(self):
        popup = self.popup
        popup.open_at(self.anchor)
        popup.set_state(self.state)
        popup.resize(280, 340)
        APP.processEvents()
        self.assertLess(popup.columns, 5)
        self.finish_batches()
        for i, card in enumerate(popup._cards):
            self.assertIs(popup.grid.itemAtPosition(*divmod(i, popup.columns)).widget(), card)
        popup.resize(400, 340)
        APP.processEvents()
        self.assertEqual(popup.columns, 5)
        self.assertEqual(popup.grid.count(), len(self.items))

    def test_shared_thumbnail_reaches_every_visible_card_from_a_single_request(self):
        popup = self.popup
        self.items = tuple(replace(item, image_url='fixture') for item in self.items)
        with patch.object(popup.media, 'enqueue') as enqueue:
            popup.open_at(self.anchor)
            popup.set_state(GiftPanelState((GiftTab('main', '礼物', self.items),)))
            self.finish_batches()
            self.assertEqual([url for call in enqueue.call_args_list for url in call.args[0]], ['fixture'])
            visible = [card.image for card in popup._cards if not card.visibleRegion().isEmpty()]
            self.assertGreater(len(visible), 1)
            self.assertLess(len(visible), len(self.items))
            with patch.object(GiftImageLabel, 'set_file', autospec=True) as apply:
                popup._media_loaded(popup._generation, 'fixture', 'thumbnail')
                self.assertCountEqual([call.args[0] for call in apply.call_args_list], visible)


class BiliPluginBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.saved = bili._cookies()
        self.addCleanup(lambda: bili.set_login_cookies(
            self.saved.get('SESSDATA', ''), self.saved.get('bili_jct', ''),
            self.saved.get('buvid3', '')))
        for method in ('refresh_status', 'refresh_stats', 'refresh_account', 'load_room_avatars'):
            self.stack.enter_context(patch.object(MainWindow, method))
        self.stack.enter_context(patch('ddm.app.QTimer.singleShot'))
        folder = Path(self.stack.enter_context(tempfile.TemporaryDirectory(prefix='ddm-bili-builtin-')))
        self.legacy = folder / 'bili_live' / 'plugin.py'
        self.legacy.parent.mkdir()
        self.legacy.write_text('raise RuntimeError("obsolete plugin was loaded")\n', encoding='utf-8')
        self.legacy.with_name('plugin.json').write_text(json.dumps({
            'id': 'bili_live', 'name': 'B 站直播互动', 'description': '旧版插件', 'version': '1.1',
        }), encoding='utf-8')
        self.stack.enter_context(patch.object(plugins, 'DEFAULT_PLUGINS_DIR', str(folder)))
        self.window = MainWindow([], [{'room_id': '101', 'live': False}], layout_id='1x1', state={
            'plugins_enabled': [], 'sessdata': 'fake-session', 'bili_jct': 'fake-csrf',
            'buvid3': 'fake-device', 'settings': {'auto_update': False}})
        self.addCleanup(self.window.close)

    def test_legacy_emoticon_order_is_preserved_for_rollback(self):
        orders = {'_tabs': ['standard'], 'room': ['emote-1']}
        self.window.state['emoticon_order'] = orders
        saved = self.window.current_state()['emoticon_order']
        self.assertEqual(saved, orders)
        self.assertIsNot(saved, orders)

    def test_emoticon_order_reads_the_legacy_file_and_saves_in_user_data(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'program'
            data = Path(folder) / 'userdata'
            relative = Path('utils/bili_live/emoticon_order.json')
            legacy = program / relative
            legacy.parent.mkdir(parents=True)
            original = {'version': 1, 'orders': {'standard': ['old']}}
            legacy.write_text(json.dumps(original), encoding='utf-8')
            with patch.object(config, 'REPO', str(program)), patch.object(config, 'DATA_ROOT', str(data)), \
                    patch.dict(os.environ, {'DDM_NO_SAVE': ''}):
                order = EmoticonOrder()
                self.assertEqual(order.orders, original['orders'])
                order.save('standard', [{'emoji': 'new'}])
                self.assertEqual(EmoticonOrder().orders['standard'], ['old', 'new'])
            self.assertEqual(json.loads(legacy.read_text(encoding='utf-8')), original)

    def test_acceptance_preserves_original_titlebar_theme_hook(self):
        with patch('ddm.window_fullscreen.sync_titlebar') as sync:
            self.window.refresh_theme()
        sync.assert_called_once_with(self.window)

    def test_builtin_composer_loads_once_and_preserves_the_old_install(self):
        manager = self.window.plugins
        tile = self.window.wall.tiles[0]
        composer, = tile.bottom.findChildren(DanmakuComposer)
        self.assertTrue(composer.supported)
        self.assertTrue(composer.edit.isEnabled())
        self.assertFalse(manager.plugins)
        self.assertFalse(manager.catalog())
        self.assertTrue(self.legacy.is_file())
        manager.enabled.add('bili_live')
        with patch.object(manager, '_load_module') as load:
            manager.load_bili_interaction()
            manager.load()
            load.assert_not_called()
        self.assertEqual(tile.bottom.findChildren(DanmakuComposer), [composer])
        tile.set_room({'room_id': 'huya:101', 'platform': 'huya', 'live': False})
        self.assertFalse(composer.supported)

    def test_builtin_pickers_share_glass_and_use_the_existing_account(self):
        window = self.window
        window.resize(1020, 700)
        tile = window.wall.tiles[0]
        composer, = tile.bottom.findChildren(DanmakuComposer)
        self.assertEqual(composer.session.snapshot().values['SESSDATA'], 'fake-session')
        window.show()
        APP.processEvents()
        with patch.object(composer, '_start_request') as start, \
                patch.object(composer.catalog_cache, 'load', return_value=None), \
                patch.object(GiftController, 'load') as gifts:
            composer.emote_button.click()
            self.assertTrue(composer.popup.isVisible())
            start.assert_called_once()
            composer.gift_button.click()
            self.assertTrue(composer.gift_popup.isVisible())
            gifts.assert_called_once()
            quantity = composer.gift_popup.quantity_popup
            quantity.set_item(GiftItem('main:1', 'main', 1, '测试礼物', 100, '', '', (1,), 1, False, ''), 100)
            quantity.show()
            for popup in (composer.popup, composer.gift_popup, quantity):
                self.assertTrue(popup.property('playbackGlassPopup'))
                for enabled, opacity, expected in ((True, 0, 214), (True, 100, 255), (False, 0, 255)):
                    window.settings.update(settings_glass_enabled=enabled, settings_glass_opacity=opacity)
                    image = popup.grab().toImage()
                    self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
                    self.assertEqual(image.pixelColor(image.width() // 2, 4).alpha(), expected)

    def test_danmaku_focus_follows_accent_and_video_backing(self):
        from ddm import theme
        original = theme.mode(), theme._preferences['appearance_accent']
        self.addCleanup(theme.apply, original[0])
        self.addCleanup(theme.configure_appearance, {'appearance_accent': original[1]})
        bar = QWidget(objectName='TileBottom')
        bar.setProperty('overVideo', True)
        self.addCleanup(bar.deleteLater)
        self.addCleanup(bar.close)
        session = self.window.wall.tiles[0].bottom.findChild(DanmakuComposer).session
        composer = DanmakuComposer(session, bar)
        self.addCleanup(composer.shutdown)
        composer.set_room('1001')
        composer.setFixedWidth(260)
        bar.show()
        bar.activateWindow()
        edit = composer.edit
        edit.setFocus()
        for mode, accent in (('dark', '#ff6699'), ('light', '#007baa')):
            with self.subTest(mode=mode):
                theme.configure_appearance({'appearance_accent': accent})
                theme.apply(mode)
                APP.processEvents()
                self.assertTrue(edit.hasFocus())
                edit.setText('ABC')
                # A real cursor move restarts the visible blink phase on both themes.
                edit.setCursorPosition(0)
                edit.setCursorPosition(3)
                color = QColor(theme.ACCENT)
                image = QImage(composer.size(), QImage.Format_ARGB32_Premultiplied)
                image.fill(Qt.transparent)
                composer.render(image)
                point = edit.cursorRect().center()
                self.assertEqual(image.pixelColor(point + QPoint(1, 0)), color)
                self.assertEqual(edit.text(), 'ABC')
                self.assertEqual(edit.palette().text().color(), QColor('white'))
                self.assertEqual(image.pixelColor(edit.width() // 2, 0), color)
                # The video backing and focus stroke turn together at both left corners.
                for y in (2, edit.height() - 3):
                    edge = image.pixelColor(3, y)
                    self.assertLess(max(abs(a - b) for a, b in zip(edge.getRgb(), color.getRgb())), 25)
                self.assertEqual(edit.geometry().topLeft(), QPoint())
                self.assertEqual(edit.height(), composer.height())
                edit.selectAll()
                APP.processEvents()
                self.assertEqual(edit.selectedText(), 'ABC')
                self.assertFalse(edit._caret_visible)
                edit.deselect()
                self.assertTrue(edit._caret_visible)

    def test_emoticon_follows_composer_between_video_and_panel(self):
        from ddm import theme
        tile = self.window.wall.tiles[0]
        composer, = tile.bottom.findChildren(DanmakuComposer)
        button = composer.emote_button
        self.window.show()
        panel = DanmakuPanel()
        panel.resize(430, 250)
        panel.show()
        self.addCleanup(theme.apply, theme.mode())
        self.addCleanup(panel.close)
        self.addCleanup(tile.bottom.set_fullscreen, False)
        self.addCleanup(tile._plugin_controls.set_panel, None)

        def glyph():
            APP.processEvents()
            button.setAttribute(Qt.WA_UnderMouse, False)
            image = QImage(button.size(), QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            button.render(image)
            return image.pixelColor(button.width() // 2, 5)

        theme.apply('light')
        for fullscreen in (False, True):
            tile.bottom.set_fullscreen(fullscreen, windowed_overlay=not fullscreen)
            self.assertGreater(glyph().lightness(), 200)
            tile._plugin_controls.set_panel(panel)
            self.assertTrue(panel.isAncestorOf(button))
            self.assertLess(glyph().lightness(), 150)
            self.assertIs(button.property('fullscreen'), False)
            tile._plugin_controls.set_panel(None)
            self.assertGreater(glyph().lightness(), 200)
            self.assertIs(button.property('fullscreen'), fullscreen)

    def test_video_emoticon_uses_the_gift_button_surface(self):
        from ddm import theme
        tile = self.window.wall.tiles[0]
        composer, = tile.bottom.findChildren(DanmakuComposer)
        self.window.show()
        self.addCleanup(theme.apply, theme.mode())

        def render(button, backdrop, state):
            button.setEnabled(state != 'disabled')
            button.setAttribute(Qt.WA_UnderMouse, False)
            button.setProperty('hovered', state in ('hover', 'pressed'))
            button.setDown(state == 'pressed')
            if state == 'focus':
                button.setFocus()
            else:
                button.clearFocus()
            button.style().unpolish(button)
            button.style().polish(button)
            image = QImage(button.size(), QImage.Format_ARGB32_Premultiplied)
            image.fill(backdrop)
            painter = QPainter(image)
            button.render(painter, QPoint())
            painter.end()
            return image

        edge = QPoint(composer.emote_button.width() // 2, 2)
        glyph = QPoint(edge.x(), 5)
        for mode in ('dark', 'light'):
            theme.apply(mode)
            for fullscreen in (True, False):
                tile.bottom.set_fullscreen(fullscreen, windowed_overlay=not fullscreen)
                APP.processEvents()
                self.assertIs(composer.emote_button.property('overVideo'), True)
                for state in ('idle', 'disabled', 'focus', 'hover', 'pressed'):
                    for backdrop in (QColor('#ffffff'), QColor('#101010')):
                        with self.subTest(theme=mode, fullscreen=fullscreen, state=state, bg=backdrop.name()):
                            gift = render(composer.gift_button, backdrop, state)
                            face = render(composer.emote_button, backdrop, state)
                            self.assertEqual(face.pixelColor(edge), gift.pixelColor(edge))
                            if state in ('idle', 'disabled', 'focus'):
                                self.assertEqual(face.pixelColor(edge), backdrop)
                                self.assertEqual(face.pixelColor(12, 12), backdrop)
                            else:
                                self.assertNotEqual(face.pixelColor(edge), backdrop)
                            if state == 'idle':
                                self.assertGreater(face.pixelColor(glyph).lightness(), 200)
        tile.bottom.set_fullscreen(False)

    def test_super_chat_from_gift_picker_requires_explicit_confirmation(self):
        tile = self.window.wall.tiles[0]
        composer, = tile.bottom.findChildren(DanmakuComposer)
        self.window.show()
        APP.processEvents()
        restricted = replace(SuperChatOrderTests.tier, disabled_reason='粉丝牌未点亮')
        standard = STANDARD_SC_TIERS[0]
        offer = replace(SuperChatOrderTests.offer, custom_amount=True, wallet=50000,
                        tiers=(restricted, *STANDARD_SC_TIERS))
        with patch.object(GiftController, 'load'), \
                patch.object(bili, 'room_info', return_value=None), \
                patch.object(sc, 'load_offer', return_value=offer), \
                patch.object(sc, 'send_super_chat', return_value=sc.SuperChatReceipt('fixture', True)) as send:
            composer.gift_button.click()
            popup = composer.gift_popup
            APP.processEvents()
            center = popup.super_chat_button.geometry().center()
            self.assertLessEqual(abs(center.y() - popup.refresh_button.geometry().center().y()), 1)
            popup.super_chat_button.click()
            dialog = popup._sc_page
            self.assertIsNotNone(dialog)
            for _ in range(100):
                if dialog.offer:
                    break
                QTest.qWait(10)
            self.assertEqual(composer.gift_popup.super_chat_button.accessibleName(), '发送醒目留言')
            self.assertEqual(dialog.preview.name.text(), '测试账号')
            self.assertEqual(dialog.tiers.button(0).accessibleName(), '20 电池，展示 5 秒')
            battery = next(label for label in dialog.tiers.button(0).findChildren(QLabel)
                           if label.accessibleName() == '电池')
            self.assertFalse(battery.pixmap().isNull())
            self.assertFalse(dialog.tiers.button(0).isEnabled())
            self.assertIn('粉丝牌未点亮', dialog.eligibility.text())
            self.assertIs(dialog.tiers.button(len(offer.tiers)), dialog.custom_button)
            self.assertTrue(dialog.custom_row.isHidden())
            dialog.editor.setPlainText('你好')
            self.assertFalse(dialog.buy_button.isEnabled())
            dialog.custom_button.click()
            self.assertTrue(dialog.custom_row.isVisible())
            self.assert_custom_amount_position(dialog, button_column=1)
            dialog.custom_input.setText('20')
            self.assertFalse(dialog.buy_button.isEnabled())
            dialog.tiers.button(1).click()
            self.assertTrue(dialog.custom_row.isHidden())
            self.assertEqual(dialog.preview.price.text(), '¥30')
            dialog.custom_button.click()
            dialog.custom_input.setText('310')
            self.assertEqual(dialog.preview.price.text(), '310 电池')
            self.assertEqual(dialog.preview.length.text(), '2/50')
            dialog.buy_button.click()
            self.assertIs(dialog.window(), popup)
            self.assertTrue(popup.isVisible())
            self.assertTrue(dialog.review_page.isVisible())
            self.assertEqual(dialog.review_message.text(), '你好')
            self.assertIn('310 电池', dialog.review_details.text())
            dialog.cancel_button.click()
            send.assert_not_called()
            self.assertEqual(dialog.custom_input.text(), '310')
            dialog.buy_button.click()
            dialog.confirm_button.click()
            for _ in range(100):
                if dialog._locked:
                    break
                QTest.qWait(10)
            self.assertIn('订单已受理', dialog.feedback.text())
            self.assertFalse(dialog.buy_button.isEnabled())
            send.assert_called_once()
            self.assertEqual(send.call_args.args, ('101', offer, standard, '你好'))
            self.assertEqual(send.call_args.kwargs['battery_amount'], 310)
            dialog.back_button.click()
            self.assertTrue(popup.isVisible())
            self.assertTrue(popup._gift_page.isVisible())
            popup.super_chat_button.click()
            composer.set_room('202')
            self.assertIsNone(popup._sc_page)

    def test_super_chat_above_anchor_uses_available_height(self):
        self.assertEqual(upward_popup_geometry(0, 960, 410, 32, 590, 175, 6), (0, 404))
        self.assertEqual(upward_popup_geometry(0, 960, 720, 32, 590, 175, 6), (124, 590))
        self.assertEqual(upward_popup_geometry(0, 960, 90, 32, 590, 175, 6), (128, 590))

    def test_super_chat_shows_cached_sender_while_room_and_offer_load(self):
        window = self.window
        screen = window.screen().availableGeometry()
        window.setGeometry(screen.left(), screen.top(), 900, 390)
        window.show()
        APP.processEvents()
        composer, = window.wall.tiles[0].bottom.findChildren(DanmakuComposer)
        composer.set_room('101', room={'uname': '房间 101'})
        avatar = QPixmap(32, 32)
        avatar.fill(Qt.cyan)
        window._on_account_loaded({'uname': '侧栏账号', 'face': 'https://i0.hdslb.com/sender.png',
                                   '_pixmap': avatar})
        room = {'uname': '收件主播示例', 'face': 'https://i0.hdslb.com/anchor.png'}
        offer = replace(SuperChatOrderTests.offer, custom_amount=True, wallet=80000, tiers=STANDARD_SC_TIERS)
        ready = Event()
        self.addCleanup(ready.set)

        def delayed_offer(*_args, **_kwargs):
            ready.wait(3)
            return offer

        def header_color(page):
            image = page.preview.header.grab().toImage()
            return image.pixelColor(image.width() // 2, 5).name().upper()

        with patch.object(GiftController, 'load'), patch.object(bili, 'room_info', return_value=room), \
                patch('ddm.super_chat.load_cached_image', return_value=avatar) as images, \
                patch.object(sc, 'load_offer', side_effect=delayed_offer):
            composer.gift_button.click()
            popup = composer.gift_popup
            popup.super_chat_button.click()
            page = popup._sc_page
            APP.processEvents()
            self.assertIsNone(page.offer)
            self.assertEqual(page.preview.name.text(), '侧栏账号')
            self.assertIs(page.preview.avatar_image.pixmap, avatar)
            self.assertNotIn('101', page.room_label.text())
            self.assertEqual(page.preview.price.text(), '')
            default_color = super_chat_palette(30)['background_color']
            self.assertEqual(header_color(page), default_color)
            self.assertEqual(popup.refresh_button.text(), '')
            self.assertEqual(page.refresh_button.text(), '')
            anchor_top = composer.gift_button.mapToGlobal(QPoint()).y()
            self.assertLess(popup.height(), 590)
            self.assertGreaterEqual(popup.y(), screen.top())
            self.assertEqual(popup.y() + popup.height(), anchor_top - 6)
            for _ in range(100):
                if page.room_label.text() == room['uname']:
                    break
                QTest.qWait(10)
            self.assertEqual(page.room_label.text(), room['uname'])
            self.assertIs(page.room_avatar_image.pixmap, avatar)
            images.assert_called_once_with(room['face'], 'sc-avatars')
            ready.set()
            for _ in range(100):
                if page.offer:
                    break
                QTest.qWait(10)
            APP.processEvents()
            self.assertEqual(page.preview.name.text(), '侧栏账号')
            scroll = page.edit_page.findChild(QScrollArea).verticalScrollBar()
            self.assertGreater(scroll.maximum(), 0)
            page.custom_button.click()
            self.assert_custom_amount_position(page, button_column=0)
            page.custom_input.setText('490')
            self.assertEqual(header_color(page), default_color)
            page.custom_input.setText('500')
            self.assertEqual(header_color(page), super_chat_palette(50)['background_color'])
            page.custom_input.clear()
            self.assertEqual(header_color(page), default_color)
            page.back_button.click()
            self.assertIsNone(popup._upward_size)
            popup.super_chat_button.click()
            self.assertEqual(popup._sc_page.preview.name.text(), '侧栏账号')
            self.assertIs(popup._sc_page.preview.avatar_image.pixmap, avatar)
            bili.set_login_cookies('other-session', 'other-csrf', 'fake-device')
            window.plugins.notify_credentials('bilibili')
            self.assertIsNone(popup._sc_page)
            snapshot = composer.session.snapshot()
            self.assertEqual(composer.session.display_profile(snapshot.generation), ('', '', None))

    def assert_custom_amount_position(self, page, *, button_column):
        APP.processEvents()
        grid = page.tier_grid
        row = len(page.offer.tiers) // 3
        self.assertEqual(grid.getItemPosition(grid.indexOf(page.custom_button)), (row, button_column, 1, 1))
        self.assertEqual(grid.getItemPosition(grid.indexOf(page.custom_row)),
                         (row, button_column + 1, 1, 2 - button_column))
        self.assertGreater(page.custom_row.x(), page.custom_button.geometry().right())
        self.assertLessEqual(abs(page.custom_row.geometry().center().y() -
                                 page.custom_button.geometry().center().y()), 1)
        self.assertGreaterEqual(page.custom_input.width(), 64)

    def test_emoticon_picker_keeps_larger_cells_clickable_and_scrollable(self):
        tile = self.window.wall.tiles[0]
        composer, = tile.bottom.findChildren(DanmakuComposer)
        popup = EmoticonPopup(composer, order=EmoticonOrder())
        self.addCleanup(popup.shutdown)
        image = QImage(160, 80, QImage.Format_ARGB32)
        image.fill(Qt.magenta)
        url = 'https://example.invalid/sticker.png'
        emotes = [{'emoji': f'[表情{i}]', 'emoticon_unique': f'official_{i}', 'perm': int(i != 1), 'url': url}
                  for i in range(17)]
        selected = []
        popup.selected.connect(lambda kind, emote: selected.append((kind, emote)))
        with patch('ddm.bili_interaction.emoticons._load_image', return_value=image):
            self.window.show()
            APP.processEvents()
            popup.open_at(composer.emote_button)
            popup.set_packages([{'pkg_type': 1, 'pkg_id': 1, 'emoticons': emotes}])
            popup.tabs.setCurrentIndex(1)
            for _ in range(100):
                if len(popup._buttons) == len(emotes) and not popup._buttons[-1].icon().isNull():
                    break
                QTest.qWait(10)
        buttons = popup._buttons
        self.assertEqual(len(buttons), len(emotes))
        first = buttons[0]
        self.assertEqual(first.size().toTuple(), (84, 84))
        self.assertEqual(first.iconSize().toTuple(), (64, 64))
        self.assertEqual(first.toolButtonStyle(), Qt.ToolButtonTextUnderIcon)
        self.assertEqual(first.icon().actualSize(first.iconSize()).toTuple(), (64, 32))
        self.assertEqual(popup.grid.getItemPosition(popup.grid.indexOf(buttons[4]))[:2], (1, 0))
        self.assertEqual(popup.scroll.horizontalScrollBar().maximum(), 0)
        self.assertFalse(buttons[1].isEnabled())
        self.assertGreater(popup.scroll.verticalScrollBar().maximum(), 0)

        target = buttons[4].mapToGlobal(buttons[4].rect().center())
        QTest.mousePress(first, Qt.LeftButton, pos=first.rect().center())
        APP.sendEvent(first, QMouseEvent(QEvent.MouseMove, QPointF(first.mapFromGlobal(target)), QPointF(target),
                                        Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        QTest.mouseRelease(first, Qt.LeftButton, pos=first.mapFromGlobal(target))
        self.assertIs(popup._buttons[4], first)
        self.assertEqual(selected, [])

        popup.hide()
        popup._holder_size = QSize(310, popup._holder_size.height())
        popup.open_at(composer.emote_button)
        popup.tabs.setCurrentIndex(1)
        for _ in range(100):
            if len(popup._buttons) == len(emotes):
                break
            QTest.qWait(10)
        buttons = popup._buttons
        self.assertEqual(popup.grid.getItemPosition(popup.grid.indexOf(buttons[4]))[:2], (1, 1))
        self.assertEqual(popup.scroll.horizontalScrollBar().maximum(), 0)
        popup.scroll.ensureWidgetVisible(buttons[-1])
        self.assertTrue(popup.scroll.viewport().rect().contains(
            buttons[-1].mapTo(popup.scroll.viewport(), buttons[-1].rect().center())))
        QTest.mouseClick(buttons[-1], Qt.LeftButton, pos=buttons[-1].rect().center() + QPoint(36, 0))
        self.assertEqual(selected, [(1, emotes[-1])])

    def test_builtin_emojis_use_a_compact_icon_grid_and_reflow_on_narrow_screens(self):
        tile = self.window.wall.tiles[0]
        composer, = tile.bottom.findChildren(DanmakuComposer)
        popup = EmoticonPopup(composer, order=EmoticonOrder())
        self.addCleanup(popup.shutdown)
        image = QImage(80, 80, QImage.Format_ARGB32)
        image.fill(Qt.yellow)
        url = 'https://example.invalid/default-emoji.png'
        emotes = [{'emoji': f'[表情{i}]', 'perm': int(i != 1), 'url': url} for i in range(60)]
        selected = []
        popup.selected.connect(lambda kind, emote: selected.append((kind, emote)))
        with patch('ddm.bili_interaction.emoticons._load_image', return_value=image):
            self.window.show()
            APP.processEvents()
            popup.open_at(composer.emote_button)
            popup.set_packages([{'pkg_type': 3, 'pkg_id': 1, 'emoticons': emotes}])
            popup.tabs.setCurrentIndex(1)
            for _ in range(100):
                if len(popup._buttons) == len(emotes) and not popup._buttons[-1].icon().isNull():
                    break
                QTest.qWait(10)
            buttons = popup._buttons
            self.assertEqual(len(buttons), len(emotes))
            first = buttons[0]
            self.assertEqual(first.size().toTuple(), (44, 44))
            self.assertEqual(first.iconSize().toTuple(), (32, 32))
            self.assertEqual(first.icon().actualSize(first.iconSize()).toTuple(), (32, 32))
            self.assertEqual(first.toolButtonStyle(), Qt.ToolButtonIconOnly)
            self.assertEqual(first.accessibleName(), emotes[0]['emoji'])
            self.assertEqual(first.toolTip(), emotes[0]['emoji'])
            self.assertIn('尚未解锁', buttons[1].toolTip())
            self.assertFalse(buttons[1].isEnabled())
            self.assertEqual(popup.grid.getItemPosition(popup.grid.indexOf(buttons[6]))[:2], (1, 0))
            self.assertGreater(popup.scroll.verticalScrollBar().maximum(), 0)
            QTest.mouseClick(first, Qt.LeftButton)
            self.assertEqual(selected, [(3, emotes[0])])

            popup._holder_size = QSize(250, popup._holder_size.height())
            popup.open_at(composer.emote_button)
            APP.processEvents()
            self.assertEqual(popup.grid.getItemPosition(popup.grid.indexOf(buttons[4]))[:2], (1, 0))
            self.assertEqual(popup.scroll.horizontalScrollBar().maximum(), 0)
            popup.scroll.ensureWidgetVisible(buttons[-1])
            QTest.mouseClick(buttons[-1], Qt.LeftButton)
            self.assertEqual(selected[-1], (3, emotes[-1]))

    def test_charge_picker_checks_permission_at_send_and_after_room_change(self):
        tile = self.window.wall.tiles[0]
        composer, = tile.bottom.findChildren(DanmakuComposer)
        unlocked = {'emoji': '碰杯', 'emoticon_unique': 'upower_[UPOWER_77_碰杯]', 'perm': 1}
        locked = {'emoji': '锁定', 'emoticon_unique': 'upower_[UPOWER_77_锁定]', 'perm': 0}
        charge = {'pkg_type': 5, 'pkg_id': 'charge-77', 'pkg_name': '充电表情',
                  'emoticons': [unlocked, locked]}
        catalogs = {'101': [charge], '102': []}
        with patch.object(bili_api, 'get_emoticons', side_effect=lambda room, **kw: catalogs[room]) as get, \
                patch.object(bili_api, 'send_danmaku') as send, \
                patch.object(composer._request_pool, 'start', side_effect=lambda run: run()):
            self.window.resize(1020, 700)
            self.window.show()
            APP.processEvents()
            composer.open_emoticons()
            popup = composer.popup
            self.assertEqual(popup.tabs.tabToolTip(0), '最近发送')
            self.assertEqual(popup.tabs.tabToolTip(1), '充电表情')
            popup.tabs.setCurrentIndex(1)
            self.assertEqual(popup.tabs.tabText(1), '')
            bolt = popup.tabs.tabIcon(1).pixmap(QSize(24, 24)).toImage()
            self.assertFalse(bolt.isNull())
            self.assertEqual(bolt.pixelColor(bolt.width() // 2, bolt.height() // 2), Qt.white)
            popup._build_batch()
            buttons = {button.text(): button for button in popup._buttons}
            self.assertTrue(buttons['碰杯'].isEnabled())
            self.assertFalse(buttons['锁定'].isEnabled())
            buttons['锁定'].click()
            send.assert_not_called()
            self.assertTrue(popup.isVisible())

            buttons['碰杯'].click()
            self.assertFalse(popup.isVisible())
            self.assertEqual(get.call_count, 2)
            self.assertEqual(send.call_args.args, ('101', unlocked['emoticon_unique']))
            self.assertEqual(send.call_args.kwargs['dm_type'], 1)

            send.reset_mock()
            catalogs['101'] = [dict(charge, emoticons=[dict(unlocked, perm=0)])]
            composer.open_emoticons()
            composer._choose_cached_emoticon(5, unlocked)
            send.assert_not_called()
            self.assertIn('未解锁', composer.feedback.text())

            composer.set_room('102')
            self.assertEqual(popup.tabs.count(), 1)
            composer.open_emoticons()
            self.assertEqual(popup.tabs.count(), 1)
            self.assertEqual(popup.tabs.tabToolTip(0), '最近发送')
            composer._choose_cached_emoticon(5, unlocked)
            self.assertEqual(get.call_args.args, ('102',))
            send.assert_not_called()
            self.assertIn('无法使用此表情', composer.feedback.text())

    def test_guard_badges_rerender_history_and_follow_new_panels(self):
        key = 'danmaku_show_guard_badges'
        panel = self.window.wall.danmaku
        event = {'uname': '测试', 'text': '保留弹幕',
                 'medal': {'name': '星光', 'level': '32', 'bili_guard_level': 2}}
        panel.add_event(event)
        self.assertIn('guard:2', panel.body.toHtml())
        self.window._on_video_danmaku_settings_changed({key: False})
        self.assertNotIn('guard:', panel.body.toHtml())
        self.assertIn('medal:', panel.body.toHtml())
        panel.font_slider.setValue(19)
        panel.add_event(event)
        self.assertNotIn('guard:', panel.body.toHtml())
        another = DanmakuPanel()
        self.addCleanup(another.close)
        self.window.danmaku_lifecycle.connect_danmaku_panel(another)
        another.add_event(event)
        self.assertIn('medal:', another.body.toHtml())
        self.assertNotIn('guard:', another.body.toHtml())
        self.window._on_video_danmaku_settings_changed({key: True})
        self.assertEqual(panel.body.toHtml().count('guard:2'), 2)
        self.assertEqual(panel.body.toPlainText().count('保留弹幕'), 2)

    def test_danmaku_font_slider_follows_saved_settings(self):
        panel = self.window.wall.danmaku
        self.assertTrue(panel.font_slider.isHidden())
        self.window._on_video_danmaku_settings_changed({'danmaku_font_slider_visible': True})
        self.assertFalse(panel.font_slider.isHidden())
        panel.font_slider.setValue(19)
        self.assertEqual(self.window.settings['danmaku_font_size'], 19)
        self.window._on_video_danmaku_settings_changed({'danmaku_font_slider_visible': False})
        self.assertTrue(panel.font_slider.isHidden())
        self.assertEqual(panel.font_slider.value(), 19)

    def test_danmaku_panel_scales_default_and_other_emoticons_independently(self):
        panel = DanmakuPanel()
        self.addCleanup(panel.close)
        panel.resize(240, 380)
        panel.show()
        url = 'https://example.invalid/sticker.png'
        pixmap = QPixmap(80, 40)
        pixmap.fill(Qt.magenta)
        with patch.object(panel, '_ensure_emoticon'):
            panel.add_event({'uname': '测试', 'text': '前缀[表情]后缀', 'emoticons': {'[表情]': url}})
            panel.add_event({'uname': '测试', 'text': '[表情]', 'emoticon': url})
            panel.add_event({'uname': '测试', 'text': '[表情]', 'emoticon': url,
                             'emoticon_unique': 'official_13'})
            panel.add_event({'uname': '测试', 'text': '普通弹幕'})
            self.assertIn('[表情]', panel.body.toPlainText())
            panel._on_emoticon_loaded(url, pixmap)
        for font_size in (13, 8, 20):
            panel.apply_style('', font_size)
            rendered = panel.body.toHtml()
            self.assertEqual(rendered.count(f'width="{2 * font_size}"'), 3)
            self.assertIn('前缀', panel.body.toPlainText())
            self.assertIn('后缀', panel.body.toPlainText())
            self.assertEqual(panel.body.horizontalScrollBar().maximum(), 0)
        block = panel.body.document().begin()
        self.assertEqual(block.blockFormat().lineHeight(), 120)
        self.assertEqual(panel.body.document().lastBlock().blockFormat().lineHeight(), 150)
        fragment = block.begin()
        while not fragment.atEnd() and not fragment.fragment().charFormat().isImageFormat():
            fragment += 1
        self.assertFalse(fragment.atEnd())
        image_format = fragment.fragment().charFormat().toImageFormat()
        self.assertEqual(image_format.verticalAlignment(), QTextCharFormat.AlignMiddle)
        self.assertEqual(image_format.maximumWidth().rawValue(), 100)
        panel.apply_style('', 20, emoticon_scales=(50, 150))
        rendered = panel.body.toHtml()
        self.assertEqual(rendered.count('width="20"'), 2)
        self.assertEqual(rendered.count('width="60"'), 1)
        panel.resize(160, 380)
        panel.apply_style('', 32)
        APP.processEvents()
        self.assertLess(panel.body.viewport().width(), 172)
        self.assertEqual(panel.body.horizontalScrollBar().maximum(), 0)

    def _wait_for_send(self, composer):
        for _ in range(400):
            if not composer.busy:
                return
            QTest.qWait(10)
        self.assertFalse(composer.busy)

    def test_auto_wear_at_send_only_and_keep_draft_on_failure(self):
        composer, = self.window.wall.tiles[0].bottom.findChildren(DanmakuComposer)
        medals = self.window.room_info.medals
        index = bili_intimacy.MedalIndex({'201': False}, {})
        index.remember('201', '5001', {'medal_name': '星光', 'medal_id': 8}, '')
        events = []
        response = Mock(status_code=200)
        response.json.return_value = {'code': 0}

        def submit(text):
            composer.edit.setText(text)
            composer.send_text()
            self._wait_for_send(composer)

        def post(_url, **kwargs):
            events.append(('send', kwargs['data']['roomid']))
            return response

        with patch.object(bili_intimacy, 'fetch_my_medals', return_value=index) as read, \
                patch.object(bili_intimacy, 'wear_medal') as wear, \
                patch.object(bili_api, 'resolve_room', return_value=('5001', 201)) as resolve, \
                patch.object(bili_api.requests, 'post', side_effect=post):
            submit('default')
            read.assert_not_called()
            wear.assert_not_called()
            self.window.settings['bili_auto_wear_medal'] = True
            wear.side_effect = lambda mid, cookies, **kwargs: events.append(('wear', mid))
            submit('short room id')
            self.assertEqual(medals.worn()['id'], 8)
            submit('same room')
            resolve.return_value = ('5001', 202)  # Different owner, no medal.
            submit('no medal')
            self.assertEqual(events, [('send', '5001'), ('wear', 8)] + [('send', '5001')] * 3)
            self.assertFalse(composer.edit.text())
            read.assert_called_once()
            self.assertEqual(resolve.call_count, 4)
            self.assertEqual(medals.worn()['id'], 8)
            resolve.return_value = ('5001', 201)
            index.worn_id = 3
            wear.side_effect = requests.Timeout()
            submit('keep my draft')
            self.assertEqual(composer.edit.text(), 'keep my draft')
            self.assertIn('粉丝牌切换失败', composer.feedback.text())
            self.assertIn('未发送', composer.feedback.text())
            self.assertIsNone(medals.worn())
            self.assertEqual(len(events), 5)
            self.assertEqual(wear.call_count, 2)
            wear.side_effect = None
            response.json.return_value = {'code': 1, 'message': 'fixture refusal'}
            submit('still here')
            self.assertEqual(composer.edit.text(), 'still here')
            self.assertEqual(medals.worn()['id'], 8)
            self.assertEqual(len(events), 6)

    def test_auto_wear_does_not_run_for_locked_emotes(self):
        self.window.settings['bili_auto_wear_medal'] = True
        composer, = self.window.wall.tiles[0].bottom.findChildren(DanmakuComposer)
        index = bili_intimacy.MedalIndex({'201': True}, {})
        index.remember('201', '5001', {'medal_name': '星光', 'medal_id': 8}, '')
        with patch.object(bili_intimacy, 'fetch_my_medals', return_value=index), \
                patch.object(bili_intimacy, 'wear_medal') as wear, \
                patch.object(bili_api, 'get_emoticons', return_value=[]), \
                patch.object(bili_api, 'send_danmaku') as send:
            self.assertTrue(composer.repeat_message({'dm_type': 1, 'emoticon_unique': 'locked'}))
            self._wait_for_send(composer)
            self.assertIn('未发送', composer.feedback.text())
            send.assert_not_called()
            wear.assert_not_called()

    def test_auto_wear_list_failure_does_not_mean_no_medal(self):
        self.window.settings['bili_auto_wear_medal'] = True
        composer, = self.window.wall.tiles[0].bottom.findChildren(DanmakuComposer)
        with patch.object(bili_intimacy, 'fetch_my_medals', side_effect=requests.Timeout()), \
                patch.object(bili_api, 'send_danmaku') as send:
            composer.edit.setText('draft')
            composer.send_text()
            self._wait_for_send(composer)
            send.assert_not_called()
            self.assertEqual(composer.edit.text(), 'draft')
            self.assertIn('粉丝牌读取失败', composer.feedback.text())

    def test_changing_room_during_catalog_read_drops_pending_send(self):
        self.window.settings['bili_auto_wear_medal'] = True
        composer, = self.window.wall.tiles[0].bottom.findChildren(DanmakuComposer)
        service = self.window.bili_intimacy
        replies = []
        with patch.object(service, 'request_medals', side_effect=replies.append), \
                patch.object(composer, '_start_request') as start:
            composer.edit.setText('old room')
            composer.send_text()
            self.assertTrue(composer.busy)
            composer.set_room('102')
            composer.edit.setText('new room')
            service.medals.rooms = bili_intimacy.MedalIndex({}, {})
            for reply in replies:
                reply(service.medals.rooms, '')
            start.assert_not_called()
            self.assertFalse(composer.busy)
            self.assertEqual(composer.edit.text(), 'new room')

    def test_fullscreen_send_distinguishes_rejection_and_local_filter(self):
        window = self.window
        window.settings.update(close_behavior='exit', notifications_enabled=True, notice_hide_fullscreen=False,
                               danmaku_block_words=['fixture'])
        window.resize(1020, 700)
        window.show()
        tile = window.wall.tiles[0]
        composer, = tile.bottom.findChildren(DanmakuComposer)
        window._on_fullscreen(tile)
        self.addCleanup(window._exit_fullscreen)
        APP.processEvents()
        self.assertTrue(composer.isVisible())
        center = window.sidebar.notification_button.center
        sent = Mock()
        composer.danmakuSent.connect(sent)

        def submit(payload):
            response = Mock(status_code=200)
            response.json.return_value = payload
            with patch.object(bili_api, 'resolve_room', return_value=('101', 201)), \
                    patch.object(bili_api.requests, 'post', return_value=response) as post, \
                    patch.object(composer._request_pool, 'start', side_effect=lambda run: run()):
                composer.send_text()
                APP.processEvents()
                post.assert_called_once()

        composer.edit.setText('Fixture text')
        submit({'code': 0, 'data': {'msg': '含有屏蔽词'}})
        self.assertEqual(composer.edit.text(), 'Fixture text')
        sent.assert_not_called()
        self.assertIn('含有屏蔽词', window._result_notice.title.text())
        self.assertFalse(composer.feedback.isVisible())
        window._result_notice.dismiss(animate=False)

        window.settings['notice_hide_fullscreen'] = True
        submit({'code': 0, 'message': 'f'})
        self.assertEqual(composer.edit.text(), 'Fixture text')
        sent.assert_not_called()
        self.assertFalse(window._notices)
        self.assertTrue(composer.feedback.isVisible())
        self.assertIn('发送未成功', composer.feedback.text())
        self.assertIn(composer.feedback.text(), center.entries[-1].message)
        self.assertTrue(composer._feedback_timer.isActive())
        composer._feedback_timer.timeout.emit()
        self.assertFalse(composer.feedback.isVisible())

        submit({'code': 0, 'message': ''})
        sent.assert_called_once_with('101')
        self.assertEqual(composer.edit.text(), '')
        self.assertTrue(composer.feedback.isVisible())
        self.assertIn('已发送', composer.feedback.text())
        self.assertIn('本地屏蔽词', composer.feedback.text())
        self.assertNotIn('Fixture text', center.entries[-1].message)
        count = len(center.entries)
        composer.edit.setText('ordinary')
        self.assertFalse(composer.feedback.isVisible())
        submit({'code': 0})
        self.assertFalse(composer.feedback.isVisible())
        self.assertEqual(len(center.entries), count)

        window.settings['notice_hide_fullscreen'] = False
        composer.edit.setText('Fixture')
        submit({'code': 0})
        self.assertIn('本地屏蔽词', window._result_notice.title.text())
        self.assertFalse(composer.feedback.isVisible())
        window._result_notice.dismiss(animate=False)
        window._exit_fullscreen()
        composer.edit.setText('Fixture')
        submit({'code': 0})
        self.assertFalse(window._notices)

    def test_cookie_restoration_room_and_fullscreen_without_plugin(self):
        self.assertEqual(bili._cookies(), {'SESSDATA': 'fake-session',
            'bili_jct': 'fake-csrf', 'buvid3': 'fake-device'})
        tile = self.window.wall.tiles[0]
        for room in ({'room_id': '202', 'live': False}, {}, {'room_id': '303', 'live': False}):
            tile.set_room(room)
            self.assertEqual(tile.room.get('room_id'), room.get('room_id'))
            self.assertTrue(tile.danmaku_settings_button.isEnabled())
        self.window._on_fullscreen(tile)
        self.window._exit_fullscreen()
        self.assertIsNone(self.window._fullscreen_tile)
        saved = self.window.current_state()
        self.assertEqual((saved['sessdata'], saved['bili_jct'], saved['buvid3']),
                         ('fake-session', 'fake-csrf', 'fake-device'))

    def test_current_platform_codec_and_legacy_sender_apis_survive(self):
        class Legacy(plugins.Platform):
            def play_url(self, room_id, quality=250):
                return ('https://example.invalid/live', quality, 'fixture')
        platform = Legacy()
        self.assertEqual(platform.play_url_for_codec('1'),
                         ('https://example.invalid/live', 250, 'fixture', {}, ''))
        with self.assertRaises(plugins.StreamCodecUnavailable):
            platform.play_url_for_codec('1', codec='hevc')
        self.assertTrue(callable(plugins.PluginContext.register_danmaku_sender))


class LocalInteractionTests(unittest.TestCase):
    def test_profile_delivery_and_account_change(self):
        from types import SimpleNamespace
        from ddm.app_accounts import AppAccounts
        from ddm.local_interactions import confirmed
        window = SimpleNamespace(_accounts={}, _render_account=lambda: None)
        window.account_control = AppAccounts(window)
        window.plugins = manager = plugins.PluginManager(window, enabled=[])
        cookies = {'SESSDATA': 'fixture'}
        manager.register_credentials('bilibili', cookies.copy, identity_keys=('SESSDATA',))
        ctx = plugins.PluginContext(manager, 'fixture')
        received = []
        ctx.register_local_interactions(received.append)
        self.assertIsNone(ctx.local_bili_account())
        window.account_control.on_account_loaded(dict(uid=12, uname='Test', private='hidden'))
        self.assertEqual(ctx.local_bili_account(), dict(uid=12, uname='Test', generation=1))
        confirmed(manager, 1, '123', 'danmu', text='本机')
        manager.emit('danmaku.message', uid=12, text='其他设备')
        cookies['SESSDATA'] = 'another'
        self.assertIsNone(ctx.local_bili_account())
        window.account_control.on_account_loaded(dict(uid=44))
        confirmed(manager, 1, '123', 'gift', coins=99000)
        ctx._active = False
        confirmed(manager, 2, '123', 'like', quantity=1)
        self.assertEqual(len(received), 1)
        self.assertEqual(set(received[0]), {'uid', 'generation', 'room_id', 'kind', 'ts', 'text'})

    def test_local_avatars_are_cached_and_generation_bound(self):
        from types import SimpleNamespace
        face = QPixmap(16, 16)
        face.fill(Qt.red)
        account = Mock()
        account.local_bili_account.return_value = dict(uid=12, generation=3)
        account.bili_display_profile.return_value = ('Test', 'ignored', face)
        def item(rid, kind, pixmap):
            return SimpleNamespace(room=dict(room_id=rid, platform=kind),
                                   thumb=SimpleNamespace(face_pixmap=lambda: pixmap))
        sidebar = SimpleNamespace(items=lambda: [item('7', 'bilibili', face), item('8', 'bilibili', None),
                                                 item('9', 'other', face)])
        window = SimpleNamespace(account_control=account, sidebar=sidebar)
        ctx = plugins.PluginContext(plugins.PluginManager(window, enabled=[]), 'fixture')
        self.assertEqual(ctx.local_bili_avatars(2), (None, {}))
        account.bili_display_profile.assert_not_called()
        profile, rooms = ctx.local_bili_avatars(3)
        self.assertEqual(set(rooms), {'7'})
        self.assertEqual(profile.cacheKey(), face.cacheKey())
        rooms['7'].fill(Qt.green)
        self.assertEqual(face.toImage().pixelColor(0, 0), QColor(Qt.red))
        ctx._active = False
        self.assertEqual(ctx.local_bili_avatars(3), (None, {}))

    def test_confirmed_payments_only(self):
        from types import SimpleNamespace
        from ddm.bili_interaction.gift_controller import GiftCoordinator
        coordinator = GiftCoordinator()
        received = []
        coordinator.confirmed.connect(lambda gen, event: received.append((gen, event)))
        for pending, error in [(True, None), (False, ValueError()), (False, None)]:
            coordinator._worker = SimpleNamespace(local_activity=dict(kind='sc', room_id='12'))
            coordinator._token = (1, 2, 3)
            coordinator._debit = 30000
            coordinator._result = SimpleNamespace(pending=pending)
            coordinator._error = error
            coordinator._finished()
        self.assertEqual(received, [(3, dict(kind='sc', room_id='12', coins=30000))])


if __name__ == '__main__':
    unittest.main()
