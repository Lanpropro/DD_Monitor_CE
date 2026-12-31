"""Offline room medal UI checks. All account actions use a local test double."""
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['DDM_NO_SAVE'] = '1'

from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from ddm import theme
from ddm.medal_panel import MedalPanel
from ddm.sidebar_item import NavItem
from ddm.sidebar_items import SidebarItems


APP = QApplication.instance() or QApplication([])


class Medals(QObject):
    changed = Signal()
    error = message = ''
    busy = False

    def __init__(self):
        super().__init__()
        self.room = dict(name='小月亮', level=25, id=40, lighted=False, color=0x256BBC,
                         current=84, next=120, today=35, limit=100, likes=5, like_enabled=True)
        self.other = dict(name='夜航', level=8, id=44, lighted=True, color=0xEEAC31)
        self.detail = Mock()
        self.like = Mock()
        self.wear = Mock()
        self.close_detail = Mock()

    def lookup(self, room_id, uid):
        return self.room if room_id == '123' else self.other

    def all_medals(self):
        return [self.room, self.other]

    def worn(self):
        return self.other


class RoomMedalUI(unittest.TestCase):
    def setUp(self):
        theme.apply('dark')
        self.host = QWidget()
        self.anchor = QWidget(self.host)
        self.anchor.setGeometry(40, 20, 82, 24)
        self.host.show()
        self.service = Medals()
        self.room = {'room_id': '123', 'uid': 111, 'uname': '主播', 'title': '直播标题'}
        self.panel = MedalPanel(self.host, self.service)
        self.panel.open_at(self.anchor, self.room)
        APP.processEvents()

    def tearDown(self):
        self.panel.shutdown()
        self.host.close()
        self.host.deleteLater()
        APP.processEvents()

    def preview(self, widget, name):
        directory = os.environ.get('DDM_MEDAL_PREVIEW')
        if directory:
            self.assertTrue(widget.grab().save(str(Path(directory) / f'{name}.png')))

    def test_progress_and_explicit_like(self):
        panel = self.panel
        self.assertTrue(panel.testAttribute(Qt.WA_ShowWithoutActivating))
        self.assertEqual(panel.progress.bar.value(), 70)
        self.assertEqual(panel.today.bar.value(), 35)
        self.assertIn('36', panel.next_level.text())
        self.assertEqual(panel.like.text(), '点赞 5 次')
        self.service.like.assert_not_called()
        self.preview(panel, 'detail')
        QTest.mouseClick(panel.like, Qt.LeftButton)
        self.service.like.assert_called_once_with('123', 111)
        self.service.room.update(likes=0, like_enabled=False)
        self.service.changed.emit()
        self.assertTrue(panel.like.isHidden())
        self.assertEqual(panel.state.text(), '未点亮')
        self.service.room['lighted'] = True
        self.service.changed.emit()
        self.assertEqual(panel.state.text(), '已点亮')

    def test_unknown_wear_is_distinct_from_confirmed_no_medal(self):
        for worn, text in ((None, '佩戴状态待确认'), ({}, '未佩戴')):
            self.service.other = worn
            self.service.changed.emit()
            self.assertEqual(self.panel.no_worn.text(), text)
            self.assertFalse(self.panel.no_worn.isHidden())

    def test_wear_needs_confirmation_and_different_medal(self):
        panel = self.panel
        self.service.room.update(guard=3, uname='小月亮')
        panel.switch.click()
        panel.options.setCurrentRow(1)
        self.assertEqual(panel.options.item(0).data(Qt.UserRole + 1)['guard'], 3)
        self.assertIn('小月亮', panel.options.item(0).text())
        self.assertIn('舰长', panel.chip.accessibleName())
        self.assertFalse(panel.confirm.isEnabled())
        panel.options.setCurrentRow(0)
        self.service.wear.assert_not_called()
        self.assertTrue(panel.confirm.isEnabled())
        self.preview(panel, 'picker')
        panel.confirm.click()
        self.service.wear.assert_called_once_with(40)
        self.assertFalse(panel.picker.isVisible())

    def test_changed_room_error_retry_and_close(self):
        panel = self.panel
        panel.switch.click()
        panel.open_at(self.anchor, {'room_id': '456'})
        self.assertFalse(panel.picker.isVisible())
        self.assertFalse(panel.next_level.isVisible())
        self.assertEqual(panel.chip.medal['name'], '夜航')
        self.service.error = '读取失败'
        self.service.changed.emit()
        self.assertEqual(panel.status.text(), '读取失败')
        panel.retry.click()
        self.service.detail.assert_called_with('456', 0, refresh=True)
        self.service.like.assert_not_called()
        self.service.wear.assert_not_called()
        panel.hide()
        self.assertFalse(panel.isVisible())
        self.service.close_detail.assert_called()

    def test_account_change_clears_choices_and_blocks_actions(self):
        theme.apply('light')
        panel = self.panel
        self.service.room.update(like_enabled=False, like_hint='正在点赞…')
        self.service.busy = True
        self.service.changed.emit()
        self.assertFalse(panel.like.isEnabled() or panel.switch.isEnabled())
        self.assertEqual(panel.status.text(), '正在点赞…')
        self.preview(panel, 'pending')
        self.service.busy = False
        self.service.changed.emit()
        panel.switch.click()
        panel.options.setCurrentRow(0)
        self.service.room = {}
        self.service.other = {}
        self.service.error = '请先登录 B 站'
        self.service.changed.emit()
        self.assertFalse(panel.picker.isVisible() or panel.chip.isVisible() or panel.worn.isVisible())
        self.assertFalse(panel.switch.isEnabled())
        self.assertEqual(panel.options.count(), 0)
        panel.confirm.click()
        self.service.wear.assert_not_called()

    def test_visit_uses_host_browser_entry(self):
        self.host.room_placement = Mock()
        self.host.room_placement.room_browser_url.return_value = 'https://live.bilibili.com/123'
        self.panel.visit.click()
        self.host.room_placement.open_room_browser.assert_called_once_with('https://live.bilibili.com/123')
        self.assertFalse(self.panel.isVisible())

    def test_optical_ink_weights_and_cache(self):
        from ddm.ui.optical_text import _shift, ink_offset

        # Same bounds, opposite stroke weights. The correction must follow
        # the ink, remain bounded, and leave balanced artwork alone.
        left = [0] * 5 + [255, 255, 255, 35, 35, 35] + [0] * 5
        self.assertGreater(_shift(left, 1.5), 0)
        self.assertAlmostEqual(_shift(left, 1.5), -_shift(left[::-1], 1.5))
        self.assertAlmostEqual(_shift(left + left[::-1], 1.5), 0)
        font = self.panel.chip.font()
        for text in ('小月亮 25', '星音sumi', 'LIVE  Lv.11', '', '   '):
            for scale in (1.25, 1.5, 1.75):
                offset = ink_offset(font, text, scale)
                self.assertTrue(all(abs(d) <= 1 for d in offset))
                self.assertIs(ink_offset(font, text, scale), offset)
                if not text.strip():
                    self.assertEqual(offset, (0, 0))

    def test_sidebar_card_isolated_from_room_selection(self):
        item = NavItem(self.room, 0, self.host)
        item.resize(230, item.height())
        item.show()
        info = SimpleNamespace(medals=self.service, toggle_medal=Mock())
        sidebar = SidebarItems(SimpleNamespace(_items=[item]))
        sidebar.bind_room_info(info)
        selected = Mock()
        item.clicked.connect(selected)
        chip = item.medal_chip
        self.assertTrue(chip.isVisible())
        self.assertEqual(chip.height(), 16)
        self.assertEqual(chip.size(), self.panel.chip.size())
        self.assertEqual(chip.grab().toImage(), self.panel.chip.grab().toImage())
        self.assertEqual(chip.accessibleName(), '粉丝牌 小月亮 Lv.25')
        platform = item.platform_badge
        self.assertEqual(item.thumb.x() + chip.x(), platform.geometry().right() + 5)
        self.assertEqual(item.thumb.y() + chip.geometry().center().y(), platform.geometry().center().y())
        self.assertEqual(item.badge.geometry().center().y(), chip.geometry().center().y())
        for widget in (item.name_label, item.sub, item.badge):
            self.assertFalse(chip.geometry().intersects(widget.geometry()))
        self.preview(item, 'card')
        QTest.mouseClick(chip, Qt.LeftButton)
        selected.assert_not_called()
        info.toggle_medal.assert_called_once_with(chip, self.room)
        for change in (item.set_compact, item.set_portrait_strip, item.set_select_mode):
            change(True)
            self.assertFalse(chip.isVisible())
            change(False)
            APP.processEvents()
            self.assertTrue(chip.isVisible(), (change.__name__, item.thumb.size()))
        item.set_card_mode(False)
        self.assertFalse(chip.isVisible())
        item.set_card_mode(True)
        self.service.room = {}
        self.service.changed.emit()
        self.assertFalse(chip.isVisible())

    def test_sidebar_fleet_icon_shares_medal_target_and_yields_to_status(self):
        item = NavItem(self.room, 0, self.host)
        item.resize(216, item.height())
        item.show()
        info = SimpleNamespace(medals=self.service, toggle_medal=Mock())
        sidebar = SidebarItems(SimpleNamespace(_items=[item]))
        sidebar.bind_room_info(info)
        chip = item.medal_chip
        plain_width = chip.width()
        # Wide and narrow cases should straddle the fit threshold even with
        # the fixed-width fallback font on the offscreen platform.
        wide = item.width() + plain_width + chip.height() + 3 + 6 - (item.badge.x() - chip.x()) + 16
        item.resize(wide, item.height())
        for live in (True, False):
            item.set_live(live)
            label = item.badge.grab().toImage()
            scale = label.devicePixelRatio()
            # A capsule would still be transparent at this point.
            self.assertGreater(label.pixelColor(round(4 * scale), round(scale)).alpha(), 0)
            self.assertEqual(item.badge.geometry().center().y(), chip.geometry().center().y())
        for guard, title in ((1, '总督'), (2, '提督'), (3, '舰长')):
            self.service.room.update(guard=guard)
            self.service.changed.emit()
            self.assertIn(title, chip.accessibleName())
            self.assertEqual(chip.width(), plain_width + chip.height() + 3)
            self.assertEqual(chip.size(), self.panel.chip.size())
            self.assertEqual(chip.grab().toImage(), self.panel.chip.grab().toImage())
            self.assertEqual(item.thumb.y() + chip.geometry().center().y(),
                             item.platform_badge.geometry().center().y())
            self.assertEqual(item.badge.geometry().center().y(), chip.geometry().center().y())
            self.assertLess(chip.geometry().right(), item.badge.x())
            self.preview(item, f'card-guard-{guard}')
        QTest.mouseClick(chip, Qt.LeftButton, pos=QPoint(8, 8))
        info.toggle_medal.assert_called_once_with(chip, self.room)
        spare = item.badge.x() - chip.x() - plain_width - 6
        item.resize(item.width() - spare, item.height())
        self.assertTrue(chip.isVisible())
        self.assertEqual(chip.width(), plain_width)
        self.assertIn('舰长', chip.toolTip())
        item.resize(wide, item.height())
        self.assertGreater(chip.width(), plain_width)
        self.service.room.update(guard=0)
        self.service.changed.emit()
        self.assertEqual(chip.width(), plain_width)
        self.assertNotIn('舰长', chip.toolTip())

    def test_sidebar_medal_tracks_bottom_row_space_and_preview(self):
        item = NavItem(self.room, 0, self.host)
        item.resize(216, item.height())
        item.show()
        self.service.room.update(name='超长粉丝牌', level=100)
        item.set_room_info(SimpleNamespace(medals=self.service))
        chip = item.medal_chip
        item.set_live(True)
        self.assertTrue(chip.isVisible())
        self.assertEqual(item.badge.geometry().center().y(), chip.geometry().center().y())
        self.assertLess(chip.geometry().right(), item.badge.x())
        self.preview(item, 'card-live')
        item.platform_badge.setProperty('showPlatform', False)
        item.thumb._layout_overlay()
        self.assertEqual(chip.x(), 8)
        self.assertTrue(chip.isVisible())
        item.thumb.video.show()
        item.thumb._set_overlay_visible(False)
        self.assertFalse(chip.isVisible())
        item.thumb.stop()
        self.assertTrue(chip.isVisible())
        item.resize(136, item.height())
        self.assertFalse(chip.isVisible())
        item.resize(216, item.height())
        self.assertTrue(chip.isVisible())
        item.badge.setText('正在等待直播间开播确认')
        item.thumb._layout_overlay()
        self.assertFalse(chip.isVisible())


if __name__ == '__main__':
    unittest.main()
