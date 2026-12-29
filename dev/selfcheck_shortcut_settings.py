"""Shortcut page filtering, compact layout and existing save contracts; offline Qt."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DDM_NO_SAVE'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QFontDatabase, QKeySequence, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from ddm import theme
from ddm.dialogs import SettingsDialog
from ddm.settings_shortcuts import ShortcutSettingsPage
from ddm.shortcut_actions import (
    DEFAULT_SHORTCUTS, LAYOUT_WHEEL_SHORTCUTS, SHORTCUT_ACTIONS, WHEEL_SHORTCUTS, configured_shortcuts,
    layout_wheel_delta, volume_wheel_delta
)

APP = QApplication.instance() or QApplication([])
QFontDatabase.addApplicationFont('C:/Windows/Fonts/msyh.ttc')


def settle():
    for _ in range(3):
        APP.processEvents()


def dispose(widget):
    widget.close()
    widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


class ShortcutSettingsTests(unittest.TestCase):
    def page(self, values=None, width=1000):
        page = ShortcutSettingsPage(values or {})
        self.addCleanup(dispose, page)
        page.setStyleSheet(theme.qss())
        page.resize(width, 800)
        page.show()
        settle()
        return page

    def test_search_matches_chinese_pinyin_initials_english_and_current_binding_without_changing_data(self):
        page = self.page({'focus': 'Ctrl+K', 'record': ''})
        before = page.values()
        self.assertEqual(set(before), {item[0] for item in SHORTCUT_ACTIONS})
        for query, expected in (('全屏查看', 'focus'), ('quanpingchakan', 'focus'),
                                ('qpck', 'focus'), ('audio_cycle', 'audio_cycle'),
                                ('轮换声道', 'audio_cycle'),
                                ('关闭直播格', 'close_tile'), ('移除弹幕格', 'close_tile'),
                                ('Ctrl+K', 'focus'), ('画中画 音量', 'pip_volume_up')):
            page.search.setText(query)
            settle()
            self.assertTrue(page._rows[expected].isVisible(), query)
            self.assertEqual(page.values(), before)
            self.assertFalse(page.empty.isVisible())
        sequence = page._edits['pip_volume_up'].keySequence()
        for format in (QKeySequence.PortableText, QKeySequence.NativeText):
            page.search.setText(sequence.toString(format))
            self.assertTrue(page._rows['pip_volume_up'].isVisible())
            self.assertEqual(page.values(), before)
        page.search.setText('audio_cycle')
        self.assertEqual([key for key, row in page._rows.items() if row.isVisible()], ['audio_cycle'])
        self.assertEqual([key for key, _card, _wide in page.sections.entries], ['general'])
        page.search.setText('没有此功能xyz')
        self.assertTrue(page.empty.isVisible())
        self.assertFalse(any(row.isVisible() for row in page._rows.values()))
        self.assertEqual(page.values(), before)
        page.search.clear()
        self.assertTrue(all(row.isVisible() for row in page._rows.values()))
        self.assertEqual([key for key, _card, _wide in page.sections.entries],
                         ['home', 'general', 'fullscreen', 'wheel', 'pip', 'custom_layout', 'drawing'])
        self.assertEqual(page.values(), before)

    def test_edit_button_and_escape_keep_original_binding(self):
        page = self.page({'mute': 'M'})
        field = page._edits['mute']
        button = next(b for b in page._rows['mute'].findChildren(QPushButton) if b.kind == 'edit')
        button.click()
        self.assertTrue(field.hasFocus())
        QTest.keyClick(field, Qt.Key_K)
        QTest.keyClick(field, Qt.Key_Escape)
        self.assertEqual(field.keySequence(), QKeySequence('M'))

    def test_keyboard_mouse_binding_disabled_values_and_reset_keep_original_contract(self):
        page = self.page({'focus': '', 'volume_up': 'Alt+WheelUp'})
        self.assertFalse(page._row_toggles['focus'].isChecked())
        self.assertFalse(page._edits['focus'].isEnabled())
        self.assertEqual(page.values()['focus'], '')
        page._row_toggles['focus'].click()
        self.assertTrue(page._edits['focus'].isEnabled())
        editor = page._edits['focus']
        editor.setFocus()
        QTest.keyClick(editor, Qt.Key_L, Qt.ControlModifier)
        self.assertEqual(editor.keySequence().toString(), 'Ctrl+L')
        self.assertEqual(page.values()['focus'], 'Ctrl+L')
        mouse = page._edits['volume_up']
        mouse.setFocus()
        mouse.selectAll()
        QTest.keyClicks(mouse, 'Shift+WheelUp')
        self.assertTrue(mouse.property('mouseShortcut'))
        self.assertEqual(page.values()['volume_up'], 'Shift+WheelUp')
        page._row_toggles['focus'].click()
        self.assertEqual(page.values()['focus'], '')
        reopened = self.page(page.values())
        self.assertEqual(reopened.values()['focus'], '')
        page._reset_one('focus')
        self.assertEqual(page.values()['focus'], 'F')
        page._edits['audio_cycle'].setKeySequence(QKeySequence('Ctrl+E'))
        page._reset_group([item for item in SHORTCUT_ACTIONS if item[0] in page._group_keys['general']])
        self.assertEqual(page.values()['audio_cycle'], 'E')
        page.reset()
        self.assertEqual(page.values(), {key: default for key, _label, default in SHORTCUT_ACTIONS})

    def test_layout_wheel_uses_horizontal_angle_only_for_windows_alt(self):
        def wheel(x, y=0, *, pixel_y=0, modifiers=Qt.AltModifier):
            return QWheelEvent(QPointF(), QPointF(), QPoint(0, pixel_y), QPoint(x, y),
                               Qt.NoButton, modifiers, Qt.NoScrollPhase, False)

        with patch.object(sys, 'platform', 'win32'):
            self.assertEqual(layout_wheel_delta(wheel(120)), 120)
            self.assertEqual(layout_wheel_delta(wheel(-120, modifiers=Qt.ControlModifier | Qt.AltModifier)), -120)
            self.assertEqual(layout_wheel_delta(wheel(120, -120)), -120)
            self.assertEqual(layout_wheel_delta(wheel(120, pixel_y=-8)), -8)
            for modifiers in (Qt.NoModifier, Qt.ControlModifier, Qt.ShiftModifier):
                self.assertEqual(layout_wheel_delta(wheel(120, modifiers=modifiers)), 0)
            self.assertEqual(volume_wheel_delta(wheel(120), shortcuts={'volume_up': 'Alt+WheelUp'}), 0)
        with patch.object(sys, 'platform', 'linux'):
            self.assertEqual(layout_wheel_delta(wheel(120)), 0)
            self.assertEqual(layout_wheel_delta(wheel(0, 120)), 120)

    def test_custom_layout_gestures_are_searchable_editable_and_reset_as_a_group(self):
        page = self.page(width=500)
        before = page.values()
        card = page.sections.section('custom_layout')
        self.assertIsNot(card, page.sections.section('wheel'))
        self.assertEqual(card.findChild(QLabel, 'SettingsSectionTitle').text(), '自定义布局 · 窗口快捷键')
        self.assertEqual(page._group_keys['custom_layout'], LAYOUT_WHEEL_SHORTCUTS)
        for query, expected in (
            ('Ctrl+滚轮', ('layout_grow', 'layout_shrink')), ('Ctrl+WheelDown', ('layout_shrink',)),
            ('Alt+滚轮', ('layout_portrait_tall', 'layout_portrait_short')),
            ('收缩弹幕格', ('layout_portrait_tall',)), ('延长弹幕格', ('layout_portrait_short',)),
            ('Alt+WheelUp', ('layout_portrait_tall',)), ('增加直播格高度', ('layout_portrait_tall',)),
        ):
            page.search.setText(query)
            settle()
            self.assertEqual(tuple(key for key in LAYOUT_WHEEL_SHORTCUTS if page._rows[key].isVisible()), expected)
            self.assertFalse(page.empty.isVisible())
            self.assertEqual([key for key, _card, _wide in page.sections.entries], ['custom_layout'])
        page.search.setText('自定义布局 窗口快捷键')
        self.assertTrue(all(page._edits[key].isVisible() and page._edits[key].property('mouseShortcut')
                            for key in LAYOUT_WHEEL_SHORTCUTS))
        editor = page._edits['layout_portrait_tall']
        editor.setFocus()
        editor.selectAll()
        QTest.keyClicks(editor, 'Ctrl+Alt+WheelDown')
        page._row_toggles['layout_grow'].click()
        saved = page.values()
        self.assertEqual(saved['layout_portrait_tall'], 'Ctrl+Alt+WheelDown')
        self.assertEqual(saved['layout_grow'], '')
        self.assertEqual(self.page(saved).values(), saved)
        page._edits['volume_up'].setText('Meta+WheelUp')
        reset = next(button for button in card.findChildren(QPushButton)
                     if button.accessibleName() == '恢复本组')
        reset.click()
        self.assertEqual({key: page.values()[key] for key in LAYOUT_WHEEL_SHORTCUTS},
                         {key: DEFAULT_SHORTCUTS[key] for key in LAYOUT_WHEEL_SHORTCUTS})
        self.assertEqual(page.values()['volume_up'], 'Meta+WheelUp')
        page.search.setText('设置页滚轮灵敏度')
        self.assertFalse(card.isVisible())
        self.assertFalse(page.sections.entries)
        self.assertEqual(page.values(), dict(before, volume_up='Meta+WheelUp'))

    def test_compact_rows_fit_narrow_width_large_font_and_descriptions_are_not_repeated(self):
        previous = dict(theme._preferences)
        self.addCleanup(theme.configure_appearance, previous)
        for size in (13, 20):
            theme.configure_appearance({'appearance_font_size': size})
            page = self.page(width=500)
            header = page.scroll.widget().layout().itemAt(0).layout()
            self.assertEqual([header.itemAt(i).widget().text() for i in range(header.count())], ['快捷键'])
            self.assertFalse(hasattr(page, 'hover_wheel_volume'))
            for width in (500, 1200):
                page.resize(width, 800)
                settle()
                self.assertEqual(page.scroll.horizontalScrollBar().maximum(), 0)
                self.assertTrue(all('⌄' not in label.text() for label in page.findChildren(QLabel)))
                self.assertFalse(any(button.text() == '✎' for button in page.findChildren(QPushButton)))
                for key, description, _default in SHORTCUT_ACTIONS:
                    row = page._rows[key]
                    edit, toggle = page._edits[key], page._row_toggles[key]
                    labels = row.findChildren(QLabel)
                    self.assertEqual(len(labels), 1)
                    self.assertEqual(labels[0].toolTip(), '' if key == 'restore' else description)
                    instruction = ('输入滚轮组合键，例如 Shift+WheelUp。' if key in WHEEL_SHORTCUTS else
                                   '点击输入框，再按下新快捷键。')
                    self.assertEqual(edit.toolTip(), instruction)
                    self.assertEqual(edit.accessibleDescription(), description)
                    self.assertEqual(edit.width(), 128)
                    change, reset = row.findChildren(QPushButton)
                    self.assertEqual((change.kind, reset.kind), ('edit', 'reset'))
                    for widget in (edit, change, reset, toggle):
                        self.assertTrue(row.rect().contains(widget.geometry().bottomRight()),
                                        (size, width, key, type(widget).__name__, row.rect(), widget.geometry()))
                    self.assertLess(labels[0].geometry().right(), edit.x())
                    self.assertLess(edit.geometry().right(), change.x())
                    self.assertLess(change.geometry().right(), reset.x())
                    self.assertLess(reset.geometry().right(), toggle.x())
                    self.assertLessEqual(max(widget.geometry().center().y() for widget in (edit, toggle, reset))
                                         - min(widget.geometry().center().y() for widget in (edit, toggle, reset)), 1)
            page.hide()

    def test_picture_in_picture_function_hints_are_concise(self):
        page = self.page()
        for key, text in (
            ('pip_volume_up', '提高当前画面的音量'),
            ('pip_volume_down', '降低当前画面的音量'),
            ('pip_mute', '切换鼠标所在画面的静音状态'),
            ('pip_solo', '只播放鼠标所在画面的声音'),
        ):
            label = page._rows[key].findChild(QLabel, 'ShortcutRowTitle')
            self.assertEqual(label.toolTip(), text)

    def test_filtering_does_not_save_and_existing_controls_still_trigger_autosave(self):
        dialog = SettingsDialog({}, {}, preview=True)
        self.addCleanup(dispose, dialog)
        dialog.nav.setCurrentRow(SettingsDialog.PAGE_INDEX['shortcuts'])
        page = dialog.shortcut_page
        requested = []
        dialog.auto_save.requested.connect(requested.append)
        dialog.auto_save.start()
        self.addCleanup(dialog.auto_save.stop)
        page.search.setText('全屏')
        dialog.auto_save.flush()
        self.assertEqual(requested, [])
        page._edits['focus'].setKeySequence(QKeySequence('Ctrl+K'))
        self.assertTrue(dialog.auto_save.timer.isActive())
        dialog.auto_save.flush()
        self.assertEqual(requested[-1]['shortcuts']['focus'], 'Ctrl+K')
        dialog.auto_save.acknowledge()
        page._row_toggles['focus'].click()
        dialog.auto_save.flush()
        self.assertEqual(requested[-1]['shortcuts']['focus'], '')
        dialog.auto_save.acknowledge()
        page.search.setText('自定义布局')
        page._edits['layout_portrait_tall'].setText('Ctrl+Alt+WheelUp')
        dialog.auto_save.flush()
        self.assertEqual(requested[-1], {'shortcuts': {'layout_portrait_tall': 'Ctrl+Alt+WheelUp'}})

    def test_wheel_options_save_in_playback_page_and_restore_defaults(self):
        dialog = SettingsDialog({'wheel_volume_step': 7, 'hover_wheel_volume': False,
                                 'settings_wheel_speed': 3}, {}, preview=True)
        self.addCleanup(dispose, dialog)
        self.assertIn('hover_wheel_volume', dialog.general_page.values())
        self.assertEqual(dialog.settings()['wheel_volume_step'], 7)
        self.assertEqual(dialog.settings()['hover_wheel_volume_step'], 3)
        dialog.nav.setCurrentRow(SettingsDialog.PAGE_INDEX['playback'])
        page = dialog.general_page.wheel
        self.assertEqual(page.wheel_step.value(), 7)
        self.assertEqual(page.hover_wheel_step.value(), 3)
        self.assertFalse(page.hover_wheel_volume.isChecked())
        self.assertEqual(dialog.general_page.interface.wheel_speed.currentData(), 3)
        requested = []
        dialog.auto_save.requested.connect(requested.append)
        dialog.auto_save.start()
        self.addCleanup(dialog.auto_save.stop)
        self.assertTrue(dialog.stack.currentWidget().isAncestorOf(page))
        page.hover_wheel_step.setValue(4)
        page.hover_wheel_volume.click()
        dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'],
                         {'hover_wheel_volume_step': 4, 'hover_wheel_volume': True})
        dialog.auto_save.acknowledge()
        page.wheel_step.setValue(8)
        dialog.auto_save.flush()
        self.assertEqual(requested[-1]['settings'], {'wheel_volume_step': 8})
        dialog.auto_save.acknowledge()
        page.reset()
        self.assertEqual(dialog.general_page.interface.wheel_speed.currentData(), 3)
        self.assertEqual(page.values(), {'wheel_volume_step': 10, 'hover_wheel_volume_step': 3,
                                                   'hover_wheel_volume': False})

    def test_drawing_shortcuts_can_be_recorded_disabled_and_reset(self):
        dialog = SettingsDialog({}, {}, preview=True)
        self.addCleanup(dispose, dialog)
        page = dialog.shortcut_page
        dialog.nav.setCurrentRow(SettingsDialog.PAGE_INDEX['shortcuts'])
        page.search.setText('自由布局')
        self.assertEqual([key for key, _card, _wide in page.sections.entries], ['drawing'])
        self.assertEqual(page.values()['drawing_copy'], 'Ctrl+C')
        self.assertEqual(page.values()['drawing_paste'], 'Ctrl+V')
        editor = page._edits['drawing_delete_alt']
        self.assertEqual(page.values()['drawing_delete_alt'], 'Backspace')
        self.assertEqual(editor.maximumSequenceLength(), 1)
        requested = []
        dialog.auto_save.requested.connect(requested.append)
        dialog.auto_save.start()
        self.addCleanup(dialog.auto_save.stop)
        QTest.keyClick(editor, Qt.Key_K, Qt.ControlModifier)
        dialog.auto_save.flush()
        self.assertEqual(requested[-1], {'shortcuts': {'drawing_delete_alt': 'Ctrl+K'}})
        dialog.auto_save.acknowledge()
        page._row_toggles['drawing_delete_alt'].click()
        dialog.auto_save.flush()
        self.assertEqual(requested[-1], {'shortcuts': {'drawing_delete_alt': ''}})
        dialog.auto_save.acknowledge()
        reset = next(button for button in page.sections.entries[0][1].findChildren(QPushButton)
                     if button.accessibleName() == '恢复本组')
        reset.click()
        dialog.auto_save.flush()
        self.assertEqual(requested[-1], {'shortcuts': {'drawing_delete_alt': 'Backspace'}})

    def test_shared_legacy_bindings_are_copied_and_explicit_context_bindings_win(self):
        bindings = configured_shortcuts({'mute': 'Ctrl+M', 'solo': '',
                                         'pip_volume_up': 'Ctrl+U', 'pip_mute': 'Ctrl+J'})
        page = self.page(bindings)
        self.assertEqual(page.values()['fullscreen_volume_up'], 'Ctrl+U')
        self.assertEqual(page.values()['pip_volume_up'], 'Ctrl+U')
        self.assertEqual(page.values()['pip_solo'], '')
        self.assertEqual(page.values()['pip_mute'], 'Ctrl+J')
        page._edits['pip_volume_up'].setKeySequence(QKeySequence('Ctrl+P'))
        page._row_toggles['pip_exit'].click()
        self.assertEqual(page.values()['fullscreen_volume_up'], 'Ctrl+U')
        self.assertEqual(page.values()['pip_volume_up'], 'Ctrl+P')
        self.assertEqual(page.values()['restore'], 'Esc')
        self.assertEqual(page.values()['pip_exit'], '')


if __name__ == '__main__':
    if len(sys.argv) == 1:
        from checks.widget_cases import run_widget_cases
        raise SystemExit(run_widget_cases(ShortcutSettingsTests, __file__))
    else:
        unittest.main()
