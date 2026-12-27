"""Exercise the unified gallery with local fixtures only."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication
from ddm import theme
from dev.control_library.index import MOTION, SCENES, STYLES
from dev.motion_lab.catalog import Library, NAMES
from dev.motion_lab.window import Lab


class ControlLibraryChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        # On Windows the offscreen platform can start with an empty font database.
        if cls.app.platformName() == 'offscreen' and not QFontDatabase.families():
            fonts = Path(os.environ.get('WINDIR', '')) / 'Fonts'
            for name in ('msyh.ttc', 'msyhbd.ttc', 'segoeui.ttf', 'seguisb.ttf'):
                if (fonts / name).is_file():
                    QFontDatabase.addApplicationFont(str(fonts / name))
        theme.apply('dark')

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.lab = Lab(Library(Path(directory.name)), controls=True)
        self.lab.setAttribute(Qt.WA_DontShowOnScreen)
        self.lab.show()
        self.gallery = self.lab.gallery
        self.errors = []
        previous = sys.excepthook
        self.addCleanup(setattr, sys, 'excepthook', previous)
        sys.excepthook = lambda *args: (self.errors.append(args[1]), previous(*args))
        self.flush()

    def flush(self):
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        if self.errors:
            raise self.errors.pop(0)

    def tearDown(self):
        self.lab.close()
        self.lab.deleteLater()
        self.flush()

    def test_preview_motion_and_window_controls(self):
        from PySide6.QtTest import QTest
        from ddm import motion
        from ddm.sidebar_widgets import AppearanceButton
        from ddm.ui.selection import SegmentMotion
        from ddm.ui.color_dialog import ColorPalette
        from ddm.sidebar_navigation import NavigationButton
        lab, gallery = self.lab, self.gallery

        def select(key):
            gallery.show_scene(key)
            self.flush()
            return gallery.stage.widget()

        self.assertIsInstance(lab.theme_button, AppearanceButton)
        if lab.title_bar is not None:
            bar = lab.title_bar
            self.assertEqual(len(bar.findChildren(NavigationButton)), 3)
            self.assertIs(lab.theme_button.parentWidget(), bar)
            minimize = next(b for b in bar.findChildren(NavigationButton) if b.kind == 'minimize')
            minimize.click()
            self.flush()
            self.assertTrue(lab.isMinimized())
            lab.showNormal()
            self.flush()
            bar.maximize.click()
            self.flush()
            self.assertTrue(lab.isMaximized())
            self.assertEqual(bar.maximize.accessibleName(), '还原')
            bar.maximize.click()
            self.flush()
            self.assertFalse(lab.isMaximized())
        select('collapse')
        self.assertTrue(gallery.slide.isVisible())
        gallery.slide.click()
        for light in (False, True):
            if lab.light != light:
                lab.theme_button.click()
            self.assertIn('深色' if light else '浅色', lab.theme_button.toolTip())
            for key in ('collapse', 'theme', 'plugin-tabs', 'account-platform'):
                sample = select(key)
                indicator = sample.findChild(SegmentMotion)
                self.assertIsNotNone(indicator, key)
                self.assertEqual(indicator.enabled(), motion.enabled(), key)
            palette = select('palette').findChild(ColorPalette)
            QTest.mouseClick(palette.buttons['#20b976'], Qt.LeftButton)
            self.assertEqual(palette.current, '#20b976')
            self.assertEqual(bool(palette._slide.state().value), motion.enabled())
            gallery.slide.click()
            self.assertFalse(palette._slide.state().value)
            editor = select('settings-material')
            editor.controls['settings_segment_motion'].click()
            self.assertTrue(gallery.slide.isChecked())
            select('layout-picker')
            self.assertTrue(gallery.panels.isVisible())
            gallery.panels.setChecked(False)
            self.assertIsNone(gallery.overlay)
            gallery.panels.click()
            if motion.enabled():
                self.assertIsNotNone(gallery.overlay)
                self.assertFalse(gallery.overlay.image.isNull())
            select('text-buttons')
            self.assertFalse(gallery.slide.isVisible() or gallery.panels.isVisible())
        lab.theme_button.click()
        if lab.title_bar is not None:
            lab.title_bar.close_button.click()
            self.flush()
            self.assertFalse(lab.isVisible())

    def test_style_navigation(self):
        from PySide6.QtTest import QTest
        gallery = self.gallery
        keys = [k for styles in STYLES.values() for scenes in styles.values() for k in scenes]
        self.assertCountEqual(keys, list(SCENES))
        self.assertIs(gallery.index['codec'], gallery.index['collapse'])
        self.assertIs(gallery.index['theme'], gallery.index['collapse'])
        gallery.search.setText('SegmentedControl')
        self.assertEqual(gallery.title.text(), '分段选择器')
        self.assertEqual(gallery.usages.count(), 3)
        self.assertTrue(gallery.index['decoder'].isHidden())
        gallery.more.click()
        self.assertTrue(gallery.references.isVisible())
        self.assertIn('settings_categories.py', gallery.references.item(0).text())
        gallery.more.click()
        self.flush()
        for i, key in enumerate(('collapse', 'codec', 'theme')):
            rect = gallery.usages.visualItemRect(gallery.usages.item(i))
            self.assertTrue(gallery.usages.viewport().rect().contains(rect))
            QTest.mouseClick(gallery.usages.viewport(), Qt.LeftButton, pos=rect.center())
            self.flush()
            self.assertEqual(gallery.key, key)
            self.assertIn(SCENES[key][3], gallery.source.text())
            self.assertIn('SegmentedControl', gallery.source.text())
        gallery.search.setText('直播源格式')
        self.assertEqual(gallery.key, 'codec')
        gallery.search.clear()
        self.lab.theme_button.click()
        gallery.reset.click()
        self.assertEqual(gallery.usages.currentRow(), 1)
        gallery.jump.click()
        self.lab.related.click()
        self.assertEqual(gallery.key, 'codec')
        gallery.search.setText('settings_general.py')
        self.assertEqual(gallery.key, 'collapse')
        gallery.search.setText('本机解码方式')
        self.assertEqual(gallery.key, 'decoder')
        self.assertTrue(gallery.usages.isHidden())
        gallery.search.setText('settings_categories.py')
        self.assertTrue(gallery.references.isVisible())
        self.assertEqual(gallery.title.text(), '分段选择器')
        gallery.search.clear()
        self.assertFalse(gallery.references.isVisible())

    def test_review_catalog(self):
        from dev.control_library.index import AUDIT, BEWLY_KEYS
        g = self.gallery
        self.assertTrue(g.index['text-buttons'].isHidden())
        g.search.setText('本机解码方式')
        self.assertEqual(g.index['decoder'].data(Qt.UserRole + 2), '选择与输入')
        g.scope.buttons['bewly'].click()
        self.flush()
        self.assertEqual(g.matches, list(BEWLY_KEYS))
        self.assertEqual(g.progress.text(), '1 / 90')
        self.assertFalse(g.previous.isEnabled())
        self.assertTrue(g.index['decoder'].isHidden())
        self.assertEqual([item['编号'] for item in AUDIT.values()], [f'S{i:02}' for i in range(1, 90)])
        self.assertEqual(g.compare.count(), 86)
        g.next.click()
        self.assertEqual(g.key, 'text-buttons')
        g.next.click()
        self.assertEqual(g.key, 'plain-text-buttons')
        sample = g.stage.widget()
        g.compare.setCurrentIndex(g.compare.findData('codec'))
        self.assertIs(g.stage.widget(), sample)
        for _ in range(2):
            self.flush()
            self.assertTrue(g.comparison.widget().isVisible())
            self.assertEqual(g.compare.currentData(), 'codec')
            self.assertEqual(g.key, 'plain-text-buttons')
            self.lab.theme_button.click()
        g.search.setText('文本按钮')
        self.assertEqual(g.progress.text(), '2 / 2')
        self.assertFalse(g.next.isEnabled())
        g.previous.click()
        g.compare.setCurrentIndex(0)
        self.assertIsNone(g.comparison.widget())
        g.scope.setValue('project')
        self.assertEqual(g.key, 'decoder')
        self.assertTrue(g.review.isHidden())
        g.show_scene('bw-tabs-image')
        self.assertEqual(g.mode.text(), '截图参考')
        self.assertFalse(g.next.isEnabled())
        g.search.setText('S89')
        self.assertEqual(g.key, 'bw-s89')
        self.assertEqual(g.mode.text(), '交互试样')
        g.search.clear()
        g.show_scene('bw-crop')
        self.assertEqual(g.progress.text(), '86 / 90')
        g.show_scene('collapse')
        self.assertEqual(g.scope.value(), 'project')

    def test_bewly_search_states(self):
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QLabel
        from dev.control_library.bewly_motion import Action
        from ddm import motion

        g = self.gallery
        self.app.setActiveWindow(self.lab)
        for light in (False, True):
            if self.lab.light != light:
                self.lab.theme_button.click()
            g.show_scene('bw-s18')
            w = g.stage.widget()
            self.assertTrue(w.scroll.isHidden())
            w.edit.setFocus()
            self.flush()
            self.assertTrue(w.popup.open)
            self.assertEqual(w.edge.currentValue(), 1.)
            transition = w.popup.animation
            self.assertEqual(transition.duration(), 33+300 if motion.enabled() else 0)
            if motion.enabled():
                transition.setCurrentTime(32)
                self.assertAlmostEqual(transition.currentValue(), 0., places=3)
                transition.setCurrentTime(183)
                self.assertAlmostEqual(transition.currentValue(), .5, places=2)
                transition.setCurrentTime(333)
            self.assertEqual(w.scroll.size().toTuple(), (600, 420))
            headings = [item for item in w.scroll.widget().findChildren(QLabel)
                        if item.text() in ('热搜', '搜索历史')]
            self.assertEqual(len(headings), 2)
            self.assertTrue(all(item.x() == 15 and item.height() == 27 for item in headings))
            self.assertEqual(len(w.history), 20)
            self.assertEqual(w.scroll.y()-w.bar.bottom(), 8)
            hot = [b for b in w.scroll.findChildren(Action) if b.kind == 'hot']
            self.assertEqual(len(hot), 10)
            self.assertTrue(all(chip.geometry().right() < w.scroll.width() for chip, _ in w.items))
            chips = [b for b, _ in w.items]
            self.assertTrue(all(b.height() == 38 for b in chips))
            self.assertEqual(len(chips), 20)
            first = chips[0]
            delete = first.findChild(Action)
            self.assertEqual(delete.hover.duration(), 300 if motion.enabled() else 0)
            self.assertTrue(delete.isHidden())
            self.app.sendEvent(first, QEvent(QEvent.Enter))
            first.hover.setCurrentTime(first.hover.duration())
            self.assertTrue(delete.isVisible())
            self.app.sendEvent(delete, QEvent(QEvent.Enter))
            delete.hover.setCurrentTime(delete.hover.duration())
            image = delete.grab().toImage()
            self.assertEqual(image.pixelColor(image.width()//2, round(3*image.devicePixelRatio())).name(), '#00a1d6')
            self.assertTrue(all(a.y() < b.y() or a.geometry().right() < b.x()
                                for a, b in zip(chips, chips[1:])))
            self.assertGreater(w.scroll.verticalScrollBar().maximum(), 0)
            self.assertEqual(hot[0].y(), hot[1].y())
            self.assertGreater(hot[2].y(), hot[0].y())
            QTest.mouseClick(hot[0], Qt.LeftButton)
            self.assertEqual(w.history[0], hot[0].accessibleName())
            w.edit.setFocus()
            w.clear_button.click()
            self.flush()
            QTest.keyClick(w.edit, Qt.Key_Down)
            self.assertEqual(w.edit.text(), w.history[0])
            QTest.keyClick(w.edit, Qt.Key_Up)
            self.assertEqual(w.edit.text(), '')
            w.edit.setText('云')
            QTest.qWait(260)
            suggestions = w.popup
            suggestions.animation.setCurrentTime(suggestions.animation.duration())
            self.assertTrue(suggestions.open)
            self.assertTrue(all(row.kind == 'suggestion' for row, _ in w.items))
            QTest.keyClick(w.edit, Qt.Key_Escape)
            suggestions.animation.setCurrentTime(suggestions.animation.duration())
            w.edit.setFocus()
            self.assertFalse(w.debounce.isActive())
            self.assertTrue(w.popup.open)
            self.assertTrue(w.clear_button.isVisible())
            suggestions.animation.setCurrentTime(suggestions.animation.duration())
            w.clear_button.click()
            self.assertTrue(w.popup.open)
            self.assertEqual(len(w.items), 20)
            if motion.enabled():
                self.assertIs(w.outgoing, suggestions)
                self.assertIs(w.backdrop.parentWidget(), w.scroll)
                self.assertEqual(w.backdrop.size(), w.scroll.size())
                self.assertTrue(w.backdrop.isVisible())
                self.assertLess(w.children().index(w.scroll), w.children().index(suggestions.widget))
                self.assertTrue(suggestions.widget.testAttribute(Qt.WA_TransparentForMouseEvents))
                for pane in (suggestions, w.popup):
                    pane.animation.setCurrentTime(183)
                    self.assertAlmostEqual(pane.animation.currentValue(), .5, places=2)
                suggestions.animation.setCurrentTime(333)
                self.assertIsNone(w.outgoing)
                w.popup.animation.setCurrentTime(333)
                for query in ('云', '山'):
                    w.edit.setText(query)
                    w.clear_button.click()
                    w.popup.animation.setCurrentTime(183)
                self.assertTrue(w.popup.open)
                self.assertIsNotNone(w.outgoing)
                w.outgoing.animation.setCurrentTime(333)
                self.assertIsNone(w.outgoing)
                self.assertTrue(w.popup.open)
            else:
                self.assertIsNone(w.outgoing)
            w.edit.setText('历史测试')
            self.assertTrue(w.debounce.isActive())
            QTest.qWait(260)
            self.assertTrue(w.popup.open)
            QTest.keyClick(w.edit, Qt.Key_Down)
            QTest.keyClick(w.edit, Qt.Key_Return)
            self.assertEqual(w.history[0], '历史测试 视频')
            self.assertEqual(len(w.history), 20)
            self.assertFalse(w.popup.open)
            w.edit.setFocus()
            w.clear_button.click()
            self.assertEqual(w.edit.text(), '')
            w.remove(w.history[0])
            self.assertNotIn('历史测试 视频', w.history)
            clear = next(b for b in w.scroll.findChildren(Action) if b.text() == '清空搜索历史')
            clear.click()
            self.assertFalse(w.history)
            self.assertEqual(w.scroll.height(), 231)
            self.assertEqual(w.edge.currentValue(), 0.)
            self.assertFalse(w.edit.hasFocus())
            self.assertFalse(w.popup.open)
            w.edit.setFocus()
            self.flush()
            self.assertTrue(w.popup.open)
            self.assertFalse(w.items)
            QTest.keyClick(w.edit, Qt.Key_Escape)
            self.assertFalse(w.popup.open)
            for key, query, count in [('bw-s17', '主题', 10), ('bw-s19', '云', 2)]:
                g.show_scene(key)
                w = g.stage.widget()
                w.edit.setFocus()
                w.edit.setText(query)
                if key == 'bw-s19':
                    self.assertTrue(w.debounce.isActive())
                    if motion.enabled():
                        self.assertEqual(w.loading.state(), w.loading.State.Running)
                        self.assertEqual(w.popup.animation.duration(), 167)
                    QTest.qWait(370)
                    self.assertEqual(w.loading.state(), w.loading.State.Stopped)
                self.assertEqual(len(w.items), count)
                self.assertEqual(w.scroll.width(), int(w.bar.width()))
                self.assertTrue(all(not b.isHidden() for b, _ in w.items))
                if key == 'bw-s17':
                    self.assertEqual(w.scroll.height(), 418)
                    self.assertEqual(w.edit.textMargins().bottom(), 1)
                    QTest.keyClick(w.edit, Qt.Key_Up)
                    self.assertEqual(w.index, count-1)
                    QTest.keyClick(w.edit, Qt.Key_Down)
                    self.assertEqual(w.index, 0)
                    QTest.keyClick(w.edit, Qt.Key_Escape)
                    self.assertTrue(w.edit.hasFocus())
                    w.edit.setText('主题色')
                else:
                    self.assertEqual(w.index, 0)
                    self.assertEqual(w.scroll.height(), 96)
                    self.assertTrue(w.clear_button.isHidden())
                    QTest.keyClick(w.edit, Qt.Key_Escape)
                    self.assertFalse(w.popup.open)
                    self.assertEqual(w.edit.text(), query)
                    w.edit.setText('UID:0010321')
                    QTest.qWait(370)
                    self.assertEqual([title for _, title in w.items], ['云间漫游'])
                QTest.keyClick(w.edit, Qt.Key_Return)
                self.assertTrue(w.selected)
                self.assertEqual(w.edit.text(), '')
                self.assertFalse(w.popup.open)
            w.edit.setFocus()
            w.edit.setText('未完成的输入')
            g.show_scene('bw-s18')
            self.flush()
            self.assertTrue(g.stage.widget().history)

    def test_bewly_home_search_history_keys(self):
        from PySide6.QtTest import QTest

        self.gallery.show_scene('bw-s18')
        self.flush()
        self.app.setActiveWindow(self.lab)
        search = self.gallery.stage.widget()
        search.edit.setFocus()
        self.flush()
        scroll = search.scroll.verticalScrollBar()
        QTest.keyPress(search.edit, Qt.Key_Down)
        self.assertEqual(search.index, -1)
        QTest.keyRelease(search.edit, Qt.Key_Down)
        self.assertEqual(search.index, 0)
        self.assertEqual(scroll.maximum(), 101)
        for _ in search.history:
            QTest.keyClick(search.edit, Qt.Key_Down)
        self.assertEqual(search.edit.text(), search.history[-1])
        self.assertEqual(scroll.value(), 0)
        scroll.setValue(scroll.maximum())
        QTest.keyClick(search.edit, Qt.Key_Up)
        self.assertEqual(search.edit.text(), search.history[-2])
        self.assertEqual(scroll.value(), scroll.maximum())
        search.edit.setText('玩')
        search.debounce.stop()
        search.debounce.timeout.emit()
        self.flush()
        self.assertEqual(len(search.items), 7)
        self.assertEqual(search.scroll.verticalScrollBar().value(), 0)
        self.assertEqual(search.items[0][0].font().pixelSize(), 15)
        self.assertEqual(search.items[0][0].font().letterSpacing(), .75)
        QTest.keyClick(search.edit, Qt.Key_Down)
        choice = search.edit.text()
        self.assertEqual(choice, '玩机器 二路')
        QTest.keyClick(search.edit, Qt.Key_Escape)
        self.assertEqual(search.edit.text(), choice)
        self.assertEqual(search.index, -1)
        self.assertFalse(any(button.isChecked() for button, _ in search.items))
        self.assertFalse(search.popup.open)

    def test_bewly_home_search_actions(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest

        self.gallery.show_scene('bw-s18')
        self.app.setActiveWindow(self.lab)
        self.flush()
        search = self.gallery.stage.widget()
        for i, query in enumerate(('玩', '晴空')):
            search.edit.setFocus()
            search.edit.setText(query)
            search.debounce.stop()
            search.debounce.timeout.emit()
            self.flush()
            search.popup.animation.setCurrentTime(search.popup.animation.duration())
            button = search.submit if i else search.clear_button
            QTest.mousePress(button, Qt.LeftButton)
            self.assertTrue(button.hasFocus())
            self.assertEqual(search.edge.currentValue(), 0.)
            self.assertTrue(search.popup.open)
            self.assertFalse(search.selected)
            QTest.mouseRelease(button, Qt.LeftButton, pos=QPoint(-8, -8))
            self.assertEqual(search.edit.text(), query)
            self.assertTrue(search.popup.open)
            self.assertFalse(search.selected)
            QTest.mouseClick(button, Qt.LeftButton)
            self.flush()
            self.assertFalse(search.popup.open)
            self.assertTrue(search.clear_button.isHidden())
            self.assertEqual(search.edit.text(), query if i else '')
            self.assertEqual(search.selected, query if i else '')
            self.assertEqual(search.submit.hasFocus(), bool(i))
            self.assertFalse(search.edit.hasFocus())
        self.assertEqual(search.history[0], '晴空')

    def test_bewly_form_interactions(self):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QKeySequence
        from PySide6.QtTest import QTest
        from dev.control_library.bewly_buttons import Swatches, Tool
        from dev.control_library.bewly_surfaces import Amount, Shortcut, ShadowCurve
        from ddm import motion

        g = self.gallery

        def sample(n):
            g.show_scene(f'bw-s{n:02}')
            self.flush()
            return g.stage.widget()

        segment = sample(13)
        self.assertTrue(g.slide.isVisible())
        self.assertTrue(g.slide.isChecked())
        segment.group.button(1).click()
        if motion.enabled():
            segment.slide.setCurrentTime(155)
            self.assertGreater(segment.indicator.width(), segment.end.width())
        g.slide.setChecked(False)
        self.assertEqual(segment.indicator, segment.end)
        segment.group.button(0).click()
        self.assertEqual(segment.indicator, segment.end)
        g.slide.setChecked(True)
        segment.group.button(2).click()
        segment.group.button(1).click()
        segment.slide.setCurrentTime(segment.slide.duration())
        self.assertEqual(segment.indicator, segment.end)
        dropdown = sample(15)
        dropdown.trigger.click()
        self.assertTrue(dropdown.effect.open)
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QEnterEvent
        trigger = dropdown.trigger
        pos = trigger.rect().center()
        QCoreApplication.sendEvent(trigger, QEnterEvent(pos, pos, trigger.mapToGlobal(pos)))
        self.assertEqual(trigger.hover.endValue(), 0)
        QTest.mouseClick(dropdown, Qt.LeftButton, pos=QPoint(1, 1))
        self.assertFalse(dropdown.effect.open)
        trigger.click()
        option = dropdown.panel.layout().itemAt(0).widget().layout().itemAt(1).widget()
        self.assertEqual(option.hover.duration(), 200 if motion.enabled() else 0)
        option.click()
        self.assertEqual(dropdown.trigger.text(), '最多播放')
        self.assertFalse(dropdown.trigger.isChecked())
        def check_palette(n):
            colors = sample(n).findChild(Swatches)
            for item in colors.group.buttons():
                bounds = item.graphicsEffect().boundingRectFor(QRectF(item.geometry()))
                self.assertTrue(QRectF(colors.rect()).contains(bounds))
                self.assertGreaterEqual(bounds.width(), 2*13*1.3)
            return colors

        check_palette(22)
        swatches = check_palette(23)
        self.assertEqual(swatches.group.buttons()[7].x()-swatches.group.buttons()[0].x(), 193)
        swatches.group.buttons()[7].click()
        self.assertTrue(swatches.group.buttons()[7].isChecked())
        self.assertEqual(swatches.custom.color, '#6366f1')
        edge = swatches.custom.edge
        edge.setCurrentTime(edge.duration())
        self.assertEqual(edge.currentValue().name(), '#6366f1')
        swatches.set_color('#548793')
        self.assertEqual(swatches.custom.color, '#548793')
        if edge.duration():
            self.assertEqual(edge.currentValue().name(), '#6366f1')
        edge.setCurrentTime(edge.duration())
        self.assertEqual(edge.currentValue().name(), '#ffffff')
        self.assertIsNone(swatches.group.checkedButton())
        swatches.group.buttons()[4].click()
        edge.setCurrentTime(edge.duration())
        self.assertEqual(edge.currentValue().name(), '#00a1d6')
        self.assertEqual(swatches.custom.choice.endValue(), 0.)
        amount = sample(25).findChild(Amount)
        amount.setFocus()
        amount.lineEdit().setText('26')
        QTest.keyClick(amount, Qt.Key_Return)
        self.assertEqual(amount.value(), 26)
        self.assertFalse(amount.lineEdit().hasSelectedText())
        row = sample(26)
        edit = next(w for w in row.findChildren(Tool) if w.accessibleName() == '修改快捷键')
        key = row.findChild(Shortcut)
        edit.click()
        self.flush()
        self.assertTrue(key.isEnabled())
        self.assertGreaterEqual(key.x(), 0)
        self.assertTrue(all(row.rect().contains(b.geometry()) for b in row.findChildren(Tool)))
        QTest.keyClick(key, Qt.Key_Escape)
        self.assertFalse(key.isEnabled())
        self.assertEqual(key.keySequence(), QKeySequence('R'))
        edit.click()
        QTest.keyClick(key, Qt.Key_T, Qt.ControlModifier)
        self.assertEqual(key.keySequence(), QKeySequence('Ctrl+T'))
        edit.click()
        QTest.keyClick(key, Qt.Key_K, Qt.ControlModifier | Qt.ShiftModifier)
        self.flush()
        self.assertEqual(key.keySequence(), QKeySequence('Ctrl+Shift+K'))
        self.assertFalse(key.isEnabled())
        self.assertGreaterEqual(key.width(), 100)
        self.assertLess(key.width(), 125)
        self.assertEqual(key.width()+key.x()+6, edit.x())
        next(w for w in row.findChildren(Tool) if w.accessibleName() == '恢复默认').click()
        self.assertEqual(key.keySequence(), QKeySequence('R'))
        self.assertEqual(key.width(), 64)
        curve = sample(27).findChild(ShadowCurve)
        curve.add(55, 28)
        curve.change(66, 31)
        self.assertIn([66, 31], curve.stops)
        curve.remove(curve.selected)
        self.assertEqual(len(curve.stops), 4)
        thumb = sample(30)
        self.assertEqual(thumb.base_height, 190)
        self.assertTrue(thumb.post.isEnabled())
        thumb.pictures[0].click()
        self.assertTrue(thumb.viewer.isVisible())
        QTest.keyClick(thumb.viewer, Qt.Key_Escape)
        self.assertIsNone(thumb.viewer)
        thumb.pictures[0].remove.click()
        self.assertFalse(thumb.pictures)
        self.assertFalse(thumb.post.isEnabled())
        thumb.area.setFocus()
        for _ in range(10):
            thumb.add.click()
        self.assertEqual(len(thumb.pictures), 9)
        self.assertEqual(thumb.base_height, 266)
        self.assertFalse(thumb.add.isEnabled())
        thumb.post.click()
        self.assertFalse(thumb.pictures)
        self.assertTrue(thumb.add.isEnabled())
        editor = sample(72)
        self.assertFalse(editor.post.isEnabled())
        self.assertEqual(editor.post.width(), 40)
        self.assertEqual(editor.post.fade.currentValue(), 0.)
        editor.actions['提及'].click()
        self.assertEqual(editor.area.toPlainText(), '@')
        self.assertEqual(editor.post.fade.endValue(), 1.)
        if motion.enabled():
            editor.post.fade.setCurrentTime(75)
            self.assertTrue(0. < editor.post.fade.currentValue() < 1.)
        self.assertEqual(editor.picker.size().toTuple(), (320, 158))
        QTest.keyClick(editor.area, Qt.Key_Down)
        QTest.keyClick(editor.area, Qt.Key_Return)
        self.assertEqual(editor.area.toPlainText().strip(), '@林间小川')
        self.assertTrue(editor.post.isEnabled())
        QTest.keyClick(editor.area, Qt.Key_Return, Qt.ControlModifier)
        self.assertFalse(editor.area.toPlainText())

    def test_bewly_slider_press_drag_and_focus(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QLabel
        from dev.control_library.bewly_surfaces import Amount, Slider

        self.app.setActiveWindow(self.lab)
        self.gallery.show_scene('bw-s25')
        self.flush()
        row = self.gallery.stage.widget()
        slider = row.findChild(Slider)
        amount = row.findChild(Amount)
        end = QPoint(round(slider.width()*.73), slider.height()//2)
        QTest.mousePress(slider, Qt.LeftButton, pos=slider.rect().center())
        try:
            self.assertEqual(slider.value(), 48)
            self.assertEqual(slider.ring.endValue(), 1.)
            QTest.mouseMove(slider, end)
            self.assertEqual(amount.value(), 75)
        finally:
            QTest.mouseRelease(slider, Qt.LeftButton, pos=end)
        self.assertFalse(slider.isSliderDown())
        QTest.mouseClick(slider, Qt.LeftButton, pos=QPoint(1, end.y()))
        self.assertEqual(amount.value(), 0)
        self.gallery.show_scene('bw-s24')
        self.flush()
        slider = self.gallery.stage.widget().findChild(Slider)
        slider.setFocus(Qt.MouseFocusReason)
        self.assertTrue(slider.hasFocus())
        QTest.mouseClick(slider, Qt.LeftButton, pos=slider.rect().center())
        self.assertFalse(slider.keyboard_focus)
        self.assertEqual(slider.value(), 50)
        QTest.keyClick(slider, Qt.Key_Left)
        self.assertTrue(slider.keyboard_focus)
        self.assertEqual(slider.value(), 45)
        captions = slider.parentWidget().findChildren(QLabel)
        self.assertIn('45%', [label.text() for label in captions])
        self.assertTrue(all(label.contentsMargins().top() == 1 for label in captions))
        slider.clearFocus()
        self.assertFalse(slider.keyboard_focus)

    def test_bewly_filter_and_translucent_states(self):
        from PySide6.QtTest import QTest
        from dev.control_library.bewly_motion import BLUE, blend
        from ddm import motion

        border = blend(Qt.transparent, BLUE, .5)
        self.assertEqual(border.name(), BLUE)
        self.assertAlmostEqual(border.alphaF(), .5, places=3)
        self.gallery.show_scene('bw-s52')
        self.flush()
        panel = self.gallery.stage.widget()
        effect = panel.effect.animation
        self.assertTrue(panel.effect.open)
        self.assertEqual(effect.duration(), 167 if motion.enabled() else 0)
        effect.setCurrentTime(effect.duration())
        switch = panel.trigger.filter_switch
        self.assertFalse(switch.isChecked())
        switch.click()
        switch.color.setCurrentTime(switch.color.duration())
        QTest.keyClick(switch, Qt.Key_Escape)
        self.assertFalse(panel.effect.open)
        self.assertEqual(effect.duration(), 183 if motion.enabled() else 0)
        if motion.enabled():
            effect.setCurrentTime(32)
            self.assertAlmostEqual(effect.currentValue(), 1., places=3)
        effect.setCurrentTime(effect.duration())
        self.assertFalse(panel.trigger.isChecked())
        self.assertTrue(switch.isChecked())
        panel.trigger.click()
        self.assertTrue(panel.effect.open)
        self.assertEqual(effect.duration(), 167 if motion.enabled() else 0)
        self.assertTrue(switch.isChecked())

    def test_bewly_completions(self):
        from PySide6.QtTest import QTest

        self.app.setActiveWindow(self.lab)
        for n in (29, 30, 72):
            self.gallery.show_scene(f'bw-s{n}')
            self.flush()
            w = self.gallery.stage.widget()
            w.area.setFocus()
            w.area.insertPlainText('日落')
            w.expand.setCurrentTime(w.expand.duration())
            top = w.area.mapToGlobal(w.area.rect().topLeft())
            w.actions['表情'].click()
            self.assertEqual(w.picker.size().toTuple(), (320, 320))
            self.assertTrue(w.rect().contains(w.picker.geometry()))
            self.assertEqual(w.picker.x(), 14)
            self.assertEqual(len(w.buttons), 9)
            w.buttons[1].click()
            self.assertEqual(w.area.toPlainText(), '日落[点赞]')
            self.assertTrue(w.effect.open)
            QTest.keyClick(w.area, Qt.Key_Escape)
            self.assertFalse(w.effect.open)
            w.actions['提及'].click()
            self.assertEqual(w.picker.x(), 40)
            QTest.keyClick(w.area, Qt.Key_Down)
            QTest.keyClick(w.area, Qt.Key_Return)
            self.assertEqual(w.area.toPlainText(), '日落[点赞] @林间小川 ')
            self.assertFalse(w.effect.open)
            w.actions['话题'].click()
            self.assertEqual(w.picker.x(), 66)
            self.assertEqual(w.picker.height(), 122)
            w.buttons[2].click()
            self.assertEqual(w.area.toPlainText(), '日落[点赞] @林间小川 #旅行# ')
            self.assertEqual(w.area.mapToGlobal(w.area.rect().topLeft()), top)
            w.area.insertPlainText('@云')
            self.assertEqual(len(w.buttons), 2)
            w.area.insertPlainText('海')
            self.assertFalse(w.buttons)
            self.assertTrue(w.caption.isVisible())
            QTest.keyClick(w.area, Qt.Key_Escape)
            self.assertFalse(w.effect.open)

    def test_bewly_reduced_motion_defaults(self):
        from unittest.mock import patch
        from dev.control_library.bewly_layout import CardEditor
        from dev.control_library.bewly_search import Search
        from dev.control_library.bewly_surfaces import Switch

        with patch('ddm.motion.enabled', return_value=False):
            from dev.control_library.bewly_motion import move
            for key, record in SCENES.items():
                if record[4] != 'reference' or not key.startswith('bw-s'):
                    continue
                with self.subTest(scene=key):
                    self.gallery.show_scene(key)
                    self.flush()
                    sample = self.gallery.stage.widget()
                    self.assertFalse(sample.grab().isNull())
                    if key == 'bw-s06':
                        self.assertEqual(sample.watch.reveal.currentValue(), 0.)
                    elif key == 'bw-s16':
                        self.assertEqual(sample.focus.currentValue(), 0.)
                        self.assertEqual(sample.textMargins().bottom(), 1)
                    elif key == 'bw-s41':
                        self.assertTrue(all(b.tip.currentValue() == 0 for b in sample.group.buttons()))
                    elif key == 'bw-s63':
                        move(sample.fade, 1)
                        self.assertTrue(sample.arrows[1].isVisible())
                        sample.arrows[1].click()
                        self.assertEqual(sample.strip.x(), -32)
                    elif key == 'bw-s88':
                        move(sample.fade, 1)
                        self.assertTrue(sample.thumbs[0].isVisible())
                        move(sample.fade, 0)
                        self.assertTrue(sample.thumbs[0].isHidden())
            for initial in (True, False):
                switch = Switch('示例', checked=initial)
                self.assertEqual(switch.slide.currentValue(), float(initial))
                self.assertEqual(switch.color.currentValue(), float(initial))
                self.assertFalse(switch.press.currentValue() or switch.hover.currentValue())
                switch.click()
                self.assertEqual(switch.slide.currentValue(), float(not initial))
            for n in (17, 18, 19):
                search = Search(n)
                self.assertEqual(search.edge.currentValue(), 0.)
                self.assertEqual(search.popup.animation.currentValue(), 0.)
                for on in (True, False):
                    search.popup.show_panel(on)
                    self.assertEqual(search.popup.animation.currentValue(), float(on))
                    self.assertEqual(search.scroll.isHidden(), not on)
                search.deleteLater()
            editor = CardEditor()
            for tag in editor.tags:
                self.assertEqual(tag.choice.currentValue(), float(tag.isChecked()))

    def test_bewly_symbol_motion(self):
        from unittest.mock import patch
        from PySide6.QtCore import QAbstractAnimation
        from dev.control_library.bewly_buttons import Tool
        from dev.control_library.bewly_dock import Dock
        from dev.control_library.bewly_layout import LayoutEditor

        editor = LayoutEditor()
        self.assertFalse(editor.grab().isNull())
        self.assertEqual([target.symbol for target in editor.slots if target.sky], ['moon'])
        editor.deleteLater()
        for light in (False, True):
            with patch('ddm.theme.is_light', return_value=light), patch('ddm.motion.enabled', return_value=True):
                dock = Dock()
                home = dock.entries[0]
                home.show_tip(True)
                home.tip.setCurrentTime(299)
                self.assertAlmostEqual(home.tip.currentValue(), 0., places=3)
                home.tip.setCurrentTime(450)
                opacity = home.tip.currentValue()
                self.assertAlmostEqual(opacity, .802, places=2)
                home.show_tip(False)
                self.assertEqual(home.tip.duration(), 300)
                self.assertAlmostEqual(home.tip.currentValue(), opacity, places=3)
                home.tip.setCurrentTime(300)
                self.assertEqual(home.tip.currentValue(), 0.)
                moon = next(b for b in dock.entries if b.name == 'moon')
                self.assertEqual(moon.accessibleName(), '亮色模式' if light else '暗色模式')
                clock = moon.sky.clock
                self.assertEqual(clock.duration(), 1600 if light else 1400)
                first = moon.grab().toImage()
                clock.setCurrentTime(800)
                middle = moon.grab().toImage()
                clock.setCurrentTime(clock.duration())
                self.assertNotEqual(first, middle)
                self.assertNotEqual(middle, moon.grab().toImage())
                moon.sky.hover(True)
                self.assertEqual(clock.loopCount(), -1)
                self.assertEqual(clock.duration(), 30000 if light else 6000)
                moon.sky.hover(False)
                self.assertEqual(clock.state(), QAbstractAnimation.Stopped)
                self.assertEqual(clock.currentTime(), moon.sky.end)
                dock.deleteLater()
        with patch('ddm.motion.enabled', return_value=True):
            up = Tool('up', '返回顶部', 'float')
            blank = up.grab().toImage()
            up.stroke.setCurrentTime(160)
            stem = up.grab().toImage()
            up.stroke.setCurrentTime(400)
            arrow = up.grab().toImage()
            self.assertNotEqual(stem, blank)
            self.assertNotEqual(arrow, stem)
            up.deleteLater()
        with patch('ddm.motion.enabled', return_value=False):
            dock = Dock()
            symbol = next(b.sky for b in dock.entries if b.sky)
            symbol.hover(True)
            self.assertFalse(any(b.tip.currentValue() for b in dock.entries))
            self.assertFalse(symbol.loop)
            self.assertEqual(symbol.clock.duration(), 0)
            up = Tool('up', '返回顶部', 'float')
            self.assertEqual(up.grab().toImage(), arrow)
            dock.deleteLater()
            up.deleteLater()

    def test_bewly_hover_curves_and_shadows(self):
        from unittest.mock import patch
        from PySide6.QtCore import QEvent, QPointF
        from PySide6.QtGui import QEnterEvent
        from dev.control_library.bewly_buttons import Tool
        from dev.control_library.bewly_cards import LiftCard
        from dev.control_library.bewly_motion import timing

        with patch('ddm.motion.enabled', return_value=True):
            user, match = LiftCard(False), LiftCard(True)
            refresh = Tool('refresh', '刷新', 'float')
            for w in (refresh, user, match):
                w.enterEvent(QEnterEvent(QPointF(), QPointF(), QPointF()))
                w.hover.setCurrentTime(150)
            for effect, name in ((refresh.tint, 'ease'), (refresh.hover, 'press'),
                                 (user.hover, 'standard'), (user.lift, 'press'), (match.hover, 'ease')):
                self.assertEqual(effect.duration(), 300)
                effect.setCurrentTime(150)
                self.assertAlmostEqual(effect.currentValue(), timing(name).valueForProgress(.5), places=3)
            for w in (refresh, user, match):
                w.leaveEvent(QEvent(QEvent.Leave))
                self.assertEqual(w.hover.endValue(), 0.)
            self.assertEqual(refresh.tint.endValue(), 0.)
            self.assertEqual(user.lift.endValue(), 0.)
            for w in (refresh, user, match):
                w.deleteLater()
        with patch('ddm.motion.enabled', return_value=False):
            match = LiftCard(True)
            before = match.grab().toImage()
            match.enterEvent(QEnterEvent(QPointF(), QPointF(), QPointF()))
            after = match.grab().toImage()
            self.assertNotEqual(before, after)
            # A shadow belongs outside the glass, never behind its translucent fill.
            point = before.rect().center()
            self.assertEqual(before.pixelColor(point), after.pixelColor(point))
            match.deleteLater()

    def test_bewly_watch_later_feedback(self):
        from unittest.mock import patch
        from dev.control_library.bewly_buttons import Cover
        from dev.control_library.bewly_motion import move

        with patch('ddm.motion.enabled', return_value=True):
            cover = Cover()
            button = cover.watch
            initial = cover.grab().toImage()
            self.assertEqual(button.accessibleName(), '添加到稍后再看')
            cover.enterEvent(None)
            button.reveal.setCurrentTime(200)
            self.assertNotEqual(initial, cover.grab().toImage())
            button.click()
            self.assertEqual(button.accessibleName(), '已添加到稍后再看')
            self.assertEqual(button.stroke.duration(), 400)
            button.choice.setCurrentTime(200)
            start = cover.grab().toImage()
            button.stroke.setCurrentTime(200)
            middle = cover.grab().toImage()
            button.stroke.setCurrentTime(400)
            checked = cover.grab().toImage()
            self.assertNotEqual(start, middle)
            self.assertNotEqual(middle, checked)
            cover.leaveEvent(None)
            button.reveal.setCurrentTime(200)
            self.assertEqual(checked, cover.grab().toImage())
            move(button.hint, 1)
            button.hint.setCurrentTime(32)
            self.assertAlmostEqual(button.hint.currentValue(), 0., places=3)
            button.hint.setCurrentTime(183)
            self.assertNotEqual(checked, cover.grab().toImage())
            move(button.hint, 0)
            button.hint.setCurrentTime(183)
            button.click()
            button.choice.setCurrentTime(200)
            self.assertEqual(button.accessibleName(), '添加到稍后再看')
            self.assertEqual(initial, cover.grab().toImage())
            cover.deleteLater()
        with patch('ddm.motion.enabled', return_value=False):
            cover = Cover()
            self.assertEqual(initial, cover.grab().toImage())
            cover.watch.click()
            self.assertEqual(checked, cover.grab().toImage())
            cover.deleteLater()

    def test_bewly_reference_icons(self):
        from dev.control_library.bewly_icons import renderer, symbols
        from dev.control_library.bewly_lists import Channel
        from dev.control_library.bewly_motion import ui_font
        from PySide6.QtGui import QFontMetricsF

        for collection in ('mingcute', 'tabler', 'solar', 'channels'):
            for name in symbols(collection):
                key = collection+':'+name
                self.assertTrue(renderer(key, '#222427').isValid(), key)
        self.gallery.show_scene('bw-s54')
        self.flush()
        rows = self.gallery.stage.widget().findChildren(Channel)
        titles = set(symbols('channels')) | set(Channel.icons)
        self.assertEqual(len(titles), 47)
        self.assertEqual({b.text() for b in rows}, titles)
        for row in rows:
            width = QFontMetricsF(ui_font(row.font_size, row.weight)).horizontalAdvance(row.text())
            self.assertLessEqual(width, row.width()-row.inset-row.right_inset, row.text())

    def test_bewly_navigation_and_panels(self):
        from PySide6.QtWidgets import QAbstractButton, QLabel
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        from dev.control_library.bewly_buttons import Tool

        def sample(n):
            self.gallery.show_scene(f'bw-s{n:02}')
            self.flush()
            return self.gallery.stage.widget()

        self.lab.resize(1340, 826)
        for n, width in ((47, 270), (54, 833), (55, 300), (56, 450)):
            panel = sample(n)
            self.assertEqual(panel.sheet.width(), width)
            self.assertEqual(panel.sheet.geometry().left(), 16)
            self.assertEqual(panel.sheet.geometry().top(), 24)
            self.assertEqual(panel.height()-panel.sheet.height(), 48)
            self.assertFalse(panel.grab().isNull())
        for n in (55, 33):
            panel = sample(n)
            view = panel.scroll
            self.assertLessEqual(panel.height(), self.gallery.stage.viewport().height())
            self.assertEqual(view.verticalScrollBar().width(), 11 if n == 33 else 15)
            self.assertEqual(self.gallery.stage.verticalScrollBar().maximum(), 0)
            view.verticalScrollBar().setValue(view.verticalScrollBar().maximum())
            self.assertLessEqual(view.widget().geometry().bottom(), view.viewport().rect().bottom())
            view.verticalScrollBar().setValue(0)
        floating = sample(7)
        refresh = next(b for b in floating.findChildren(QAbstractButton) if b.accessibleName() == '刷新')
        self.assertIsNotNone(refresh.graphicsEffect())
        folder = sample(40)
        title = next(b for b in folder.findChildren(QAbstractButton) if b.text() == '播放控制')
        title.click()
        self.assertEqual(folder.height(), 24)
        title.click()
        self.assertEqual(folder.height(), 66)
        sidebar = sample(33)
        parent, children = sidebar.entries[1]
        toggle = sidebar.toggles[parent]
        self.assertEqual(sidebar.body.height(), 1264)
        self.assertTrue(sidebar.indicator.isHidden())
        parent.click()
        self.assertIs(sidebar.selected, children[0])
        self.assertTrue(parent.current)
        self.assertFalse(parent.isChecked())
        children[1].click()
        toggle.click()
        if toggle.choice.duration():
            toggle.choice.setCurrentTime(100)
            self.assertTrue(0 < toggle.group.height() < 124)
            toggle.choice.setCurrentTime(toggle.choice.duration())
        self.assertEqual(toggle.group.height(), 0)
        self.assertTrue(parent.isChecked())
        self.assertIs(sidebar.selected, children[1])
        parent.click()
        toggle.choice.setCurrentTime(toggle.choice.duration())
        self.assertEqual(toggle.group.height(), 124)
        self.assertTrue(children[1].isChecked())
        self.gallery.slide.click()
        children[0].click()
        sidebar.slide.setCurrentTime(sidebar.slide.duration())
        self.assertEqual(sidebar.indicator.pos(), children[0].mapTo(sidebar.body, QPoint()))
        self.gallery.slide.click()
        header = sample(35)
        header.login.click()
        self.assertTrue(header.dialog.effect.open)
        close = next(b for b in header.dialog.panel.findChildren(Tool) if b.kind == 'dialog')
        if close.hover.duration():
            self.assertEqual(close.hover.duration(), 300)
            self.assertAlmostEqual(close.hover.easingCurve().valueForProgress(.5), .802, places=2)
        desc = next(b for b in header.dialog.panel.findChildren(QLabel) if b.wordWrap())
        self.assertIn('有效期约为一个月', desc.text())
        self.assertLessEqual(desc.heightForWidth(desc.width()), desc.height())
        code = header.dialog.code
        matrix = code.matrix
        self.assertTrue(header.dialog.poll.isActive())
        header.dialog.poll.timeout.emit()
        self.assertTrue(header.dialog.note.isVisible())
        self.assertEqual(header.dialog.panel.height(), 428)
        header.dialog.refresh.click()
        self.assertNotEqual(matrix, code.matrix)
        self.assertTrue(header.dialog.note.isHidden())
        self.assertEqual(header.dialog.panel.height(), 407)
        header.dialog.close_panel()
        self.assertFalse(header.dialog.poll.isActive())
        header.dialog.effect.animation.setCurrentTime(header.dialog.effect.animation.duration())
        self.assertTrue(header.dialog.isHidden())
        order = sample(38)
        row = order.rows[0]
        QTest.mousePress(row, Qt.LeftButton, pos=QPoint(120, 16))
        QTest.mouseMove(row, QPoint(120, 65))
        self.assertEqual(order.drag_slot, 0)
        self.assertEqual(order.rows[0].lift.endValue(), 1.)
        self.assertEqual(row.lift.endValue(), 0.)
        QTest.mouseMove(row, QPoint(120, 65))
        self.assertIs(order.rows[2], row)
        QTest.mouseMove(row, QPoint(120, -31))
        self.assertIs(order.rows[1], row)
        QTest.mouseRelease(row, Qt.LeftButton, pos=QPoint(120, 16))
        self.assertIs(order.rows[1], row)
        self.assertTrue(row.isChecked())
        self.assertIsNone(order.drag_slot)
        self.assertEqual(order.rows[0].lift.endValue(), 0.)
        self.assertEqual(row.lift.endValue(), 1.)
        toast = sample(48)
        self.app.sendEvent(toast.panel, QEvent(QEvent.Enter))
        self.assertEqual(toast.expiry.state(), toast.expiry.State.Paused)
        self.app.sendEvent(toast.panel, QEvent(QEvent.Leave))
        self.assertEqual(toast.expiry.state(), toast.expiry.State.Running)
        toast.undo.click()
        self.assertFalse(toast.effect.open)
        self.assertEqual(toast.expiry.state(), toast.expiry.State.Stopped)
        menu = sample(49)
        self.assertFalse(any(b.choice.currentValue() for b in menu.entries))
        QTest.keyClick(menu, Qt.Key_Down)
        self.assertEqual(menu.index, 1)
        QTest.keyClick(menu, Qt.Key_Return)
        self.assertEqual(menu.selected, '添加收藏')
        self.assertFalse(menu.effect.open)
        for number in (50, 51, 79):
            dialog = sample(number)
            layer = dialog.effect.widget
            self.assertIs(dialog.panel.parentWidget(), layer)
            self.assertEqual(layer.size(), dialog.size())
            dialog.effect.animation.setCurrentTime(dialog.effect.animation.duration())
            QTest.mouseClick(layer, Qt.LeftButton, pos=QPoint(1, 1))
            self.assertFalse(dialog.effect.open)
            if dialog.effect.animation.duration():
                dialog.effect.animation.setCurrentTime(144)
                self.assertTrue(0 < dialog.effect.animation.currentValue() < 1)
                self.assertTrue(dialog.panel.isVisible())
            dialog.effect.animation.setCurrentTime(dialog.effect.animation.duration())
            self.assertFalse(dialog.panel.isVisible())
        drawer = sample(53)
        drawer.effect.animation.setCurrentTime(drawer.effect.animation.duration())
        drawer.slide.setCurrentTime(drawer.slide.duration())
        self.assertTrue(drawer.exit.shortcut)
        self.assertTrue(drawer.view.isVisible())
        self.assertEqual(drawer.page.y(), 0)
        QTest.keyClick(drawer, Qt.Key_Escape)
        self.flush()
        self.assertTrue(drawer.confirm.isActive())
        self.assertTrue(drawer.exit.primary)
        self.assertEqual(drawer.exit.width(), 203)
        self.assertEqual(drawer.exit.x()+drawer.exit.width(), 665)
        self.assertLessEqual(drawer.exit.fontMetrics().horizontalAdvance(drawer.exit.text()), 203-35-51)
        self.assertEqual(drawer.confirm.interval(), 1300)
        drawer.confirm.timeout.emit()
        self.assertFalse(drawer.exit.primary)
        self.assertEqual(drawer.exit.width(), 123)
        QTest.keyClick(drawer, Qt.Key_Escape)
        self.flush()
        self.assertTrue(drawer.effect.open)
        QTest.keyClick(drawer, Qt.Key_Escape)
        self.flush()
        self.assertFalse(drawer.effect.open)
        self.assertFalse(drawer.confirm.isActive())
        self.assertTrue(drawer.view.isHidden())
        if drawer.slide.duration():
            drawer.slide.setCurrentTime(183)
            self.assertAlmostEqual(drawer.page.y(), 302, delta=2)
            self.assertEqual(drawer.panel.y(), 16)
        drawer.slide.setCurrentTime(drawer.slide.duration())
        drawer.effect.animation.setCurrentTime(drawer.effect.animation.duration())
        self.assertTrue(drawer.trigger.isVisible())
        drawer.trigger.click()
        self.assertTrue(drawer.view.isVisible())
        self.assertFalse(drawer.exit.primary)
        drawer.external.click()
        self.assertFalse(drawer.effect.open)
        fav = sample(56)
        fav.group.button(1).click()
        self.assertEqual([b.choice.currentValue() for b in fav.group.buttons()], [0, 1, 0])
        self.assertEqual(fav.title.text(), '旅行')

    def test_bewly_rules(self):
        from PySide6.QtTest import QTest

        self.gallery.show_scene('bw-s58')
        self.flush()
        table = self.gallery.stage.widget()
        table.title.setText('旅行')
        table.create.click()
        self.assertEqual(len(table.rows), 1)
        table.title.setText('日落')
        table.note.setText('示例')
        QTest.keyClick(table.note, Qt.Key_Return)
        self.assertEqual([row.cells[0].text() for row in table.rows], ['日落', '旅行'])
        self.assertEqual([row.stripe.endValue() for row in table.rows], [0., 1.])
        last = table.rows[-1]
        last.stripe.setCurrentTime(last.stripe.duration())
        self.assertGreater(last.normal.alpha(), 0)
        row = table.rows[0]
        QTest.mouseDClick(row.cells[1], Qt.LeftButton)
        self.assertIs(table.editing, row)
        row.editors[1].setText('已编辑')
        QTest.keyClick(row.editors[1], Qt.Key_Return)
        self.assertEqual(row.cells[1].text(), '已编辑')
        row.edit.click()
        row.editors[0].setText('修改')
        row.delete.click()
        self.assertEqual(row.cells[0].text(), '日落')
        row.delete.click()
        self.flush()
        self.assertEqual(len(table.rows), 1)
        self.assertEqual(table.rows[0].index.text(), '0')
        self.assertIs(table.rows[0], last)
        self.assertEqual(last.stripe.endValue(), 0.)
        last.stripe.setCurrentTime(last.stripe.duration())
        self.assertEqual(last.normal.alpha(), 0)

    def test_bewly_horizontal_scroll(self):
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtTest import QTest
        from dev.control_library.bewly_parts import PreviewScrollBar

        for scene, limit, distance in (('bw-s36', 88, 125), ('bw-s61', 296, 168)):
            self.gallery.show_scene(scene)
            self.flush()
            strip = self.gallery.stage.widget()
            bar = strip.horizontalScrollBar()
            self.assertIsInstance(bar, PreviewScrollBar)
            self.assertEqual(bar.orientation(), Qt.Horizontal)
            self.assertEqual(bar.maximum(), limit)
            QTest.mouseClick(bar, Qt.LeftButton, pos=QPoint(bar.width()-9, 7))
            if strip.arrow.duration():
                strip.arrow.setCurrentTime(100)
                self.assertAlmostEqual(bar.value(), 20, delta=1)
            strip.arrow.setCurrentTime(strip.arrow.duration())
            self.assertEqual(bar.value(), 40)
            QTest.mouseClick(bar, Qt.LeftButton, pos=QPoint(9, 7))
            strip.arrow.setCurrentTime(strip.arrow.duration())
            self.assertEqual(bar.value(), 0)
            self.assertIsNotNone(strip.graphicsEffect().opacityMask().gradient())
            strip.scroll_by(distance)
            if strip.slide.duration():
                strip.slide.setCurrentTime(50)
                self.assertAlmostEqual(bar.value(), 55, delta=3)
            strip.slide.setCurrentTime(strip.slide.duration())
            self.assertEqual(bar.value(), min(distance, limit))
            for delta, expected in ((QPoint(0, 120), min(distance, limit)), (QPoint(24, 0), min(distance, limit)-24)):
                e = QWheelEvent(QPointF(50, 24), QPointF(50, 24), QPoint(), delta,
                                Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
                QApplication.sendEvent(strip.viewport(), e)
                self.assertEqual(bar.value(), expected)

    def test_bewly_schedule_drag_selection(self):
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtTest import QTest

        self.gallery.show_scene('bw-s61')
        self.flush()
        strip = self.gallery.stage.widget()
        first, today = strip.days[:2]
        self.assertEqual(first.image.width(), first.image.height())
        self.assertEqual(first.hover.duration(), 300 if strip.slide.duration() else 0)
        start = QPoint(84, 113)
        outside = QPointF(-293, 495)
        QTest.mousePress(today, Qt.LeftButton, pos=start)
        QApplication.sendEvent(today, QMouseEvent(QEvent.MouseMove, outside, today.mapToGlobal(outside),
                                                  Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        QTest.mouseRelease(today, Qt.LeftButton, pos=outside.toPoint())
        self.flush()

        def selected_text():
            return ''.join(text[slice(*strip.highlight(day.day, i, len(text)))]
                           for day in strip.days for i, (_, text, *_) in enumerate(day.lines))

        self.assertEqual(selected_text(), '云端之旅第 6 集周六12-2618:00')
        strip.horizontalScrollBar().setValue(168)
        self.assertIn('周六12-26', selected_text())
        QTest.mouseClick(today, Qt.LeftButton, pos=start)
        self.assertFalse(selected_text())

    def test_bewly_keyboard_and_label(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        from dev.control_library.bewly_search import Result

        self.gallery.show_scene('bw-s10')
        self.flush()
        self.app.setActiveWindow(self.lab)
        switch = self.gallery.stage.widget()
        self.assertTrue(switch.isChecked())
        QTest.mouseClick(switch, Qt.LeftButton, pos=QPoint(20, 18))
        self.assertFalse(switch.isChecked())
        self.assertFalse(switch.keyboard_focus)
        QTest.keyClick(switch, Qt.Key_Space)
        self.assertTrue(switch.isChecked())
        self.assertTrue(switch.keyboard_focus)
        QTest.mouseClick(switch, Qt.LeftButton, pos=QPoint(95, 18))
        self.assertFalse(switch.keyboard_focus)
        self.assertFalse(switch.isChecked())

        self.gallery.show_scene('bw-s59')
        self.flush()
        panel = self.gallery.stage.widget()
        rows = panel.findChildren(Result)
        self.assertEqual(len(rows), 10)
        QTest.mouseClick(rows[0], Qt.LeftButton)
        self.assertIsNone(panel.outline)
        for i in (1, 2):
            QTest.keyClick(rows[i-1], Qt.Key_Tab)
            self.assertTrue(rows[i].hasFocus())
            self.assertEqual(panel.outline, rows[i].geometry().adjusted(-3, -3, 3, 3))
        rows[2].clearFocus()
        self.assertIsNone(panel.outline)

    def test_bewly_popover_links_and_feedback(self):
        from dev.control_library.bewly_parts import Item
        from dev.control_library.bewly_motion import BLUE, timing
        from PySide6.QtGui import QColor

        def sample(n):
            self.gallery.show_scene(f'bw-s{n:02}')
            self.flush()
            return self.gallery.stage.widget()

        def hover(row, duration):
            self.app.sendEvent(row, QEvent(QEvent.Enter))
            if row.hover.duration():
                self.assertEqual(row.hover.duration(), duration)
                row.hover.setCurrentTime(duration)
            self.assertEqual(row.hover.currentValue(), 1)
            return row.grab().toImage()

        def link(row):
            before = row.grab().toImage()
            after = hover(row, 150)
            self.assertNotEqual(before, after)
            self.assertEqual(before.pixel(2, 2), after.pixel(2, 2))
            self.assertEqual(row.hover_ink, BLUE)
            self.assertFalse(row.isCheckable())

        tabs = sample(14)
        self.assertEqual(tabs.group.button(1).choice.easingCurve(), timing('material'))
        tabs.group.button(2).click()
        self.assertEqual(tabs.group.checkedId(), 2)
        bar = sample(31)
        more = bar.findChild(Item)
        link(more)
        more.click()
        self.assertEqual(more.text(), '查看更多')
        self.assertEqual(bar.tabs.checkedId(), 0)

        panel = sample(55)
        rows = {item.accessibleName(): item for item in panel.findChildren(Item)}
        for name in ('关注', '粉丝', '动态'):
            row = rows[name]
            before = row.grab().toImage()
            active = hover(row, 200)
            self.assertEqual(before.pixel(5, 5), active.pixel(5, 5))
            for lo, hi in ((0, 30), (30, 52)):
                scale = active.devicePixelRatio()
                self.assertTrue(any(active.pixelColor(x, y) == QColor(BLUE)
                                    for y in range(round(lo*scale), round(hi*scale))
                                    for x in range(active.width())))
        growth = rows['成长进度']
        before = growth.grab().toImage()
        self.assertNotEqual(before, hover(growth, 200))
        for name in ('投稿管理', '退出登录'):
            self.assertEqual(rows[name].icon_gap, 29.25)
            hover(rows[name], 300)

        favorites = sample(56)
        for item in favorites.findChildren(Item):
            if item.text() in ('播放全部', '查看更多', '云间漫游'):
                link(item)
        card = favorites.items[0]
        self.assertEqual(card.radius, 16)
        self.assertEqual(card.hover.easingCurve(), timing('material'))
        self.assertEqual(card.findChild(Item).text(), '云间漫游')
        self.assertEqual(favorites.group.checkedId(), 0)

    def test_bewly_history_and_author_focus(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest

        self.gallery.show_scene('bw-s31')
        self.flush()
        bar = self.gallery.stage.widget()
        current = bar.tabs.button(1)
        current.click()
        first = bar.grab().toImage()
        for tab in bar.tabs.buttons():
            tab.choice.setCurrentTime(tab.choice.duration())
        self.assertEqual(first, bar.grab().toImage())

        self.gallery.show_scene('bw-s63')
        self.flush()
        self.app.setActiveWindow(self.lab)
        authors = self.gallery.stage.widget()
        button = authors.group.button(2)
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertTrue(button.hasFocus())
        self.app.sendEvent(authors, QEvent(QEvent.Leave))
        authors.fade.setCurrentTime(authors.fade.duration())
        self.assertTrue(authors.arrows[1].isVisible())
        button.clearFocus()
        authors.fade.setCurrentTime(authors.fade.duration())
        self.assertTrue(authors.arrows[1].isHidden())
        button.setFocus(Qt.TabFocusReason)
        authors.fade.setCurrentTime(authors.fade.duration())
        self.assertTrue(authors.arrows[1].isVisible())
        authors.arrows[1].click()
        authors.scroll.setCurrentTime(authors.scroll.duration())
        self.assertEqual(authors.strip.x(), -32)
        self.assertTrue(authors.arrows[0].isVisible())
        self.assertTrue(authors.arrows[1].isHidden())
        authors.shade.setCurrentTime(authors.shade.duration())
        self.assertIsNotNone(authors.window_area.graphicsEffect().opacityMask().gradient())
        self.assertTrue(authors.group.button(5).unread)
        authors.group.button(5).click()
        self.assertFalse(authors.group.button(5).unread)
        for expected in (1, 0):
            authors.group.button(1).click()
            self.assertEqual(authors.group.checkedId(), expected)
            self.assertFalse(authors.grab().isNull())

        self.gallery.show_scene('bw-s65')
        self.flush()
        card = self.gallery.stage.widget()
        title = card.title
        self.assertFalse(title.testAttribute(Qt.WA_TransparentForMouseEvents))
        QTest.mousePress(title, Qt.LeftButton)
        QTest.mouseMove(title, QPoint(-10, -10))
        QTest.mouseRelease(title, Qt.LeftButton, pos=QPoint(-10, -10))
        self.assertEqual(title.selectedText(), title.text())

    def test_bewly_image_scroll_and_focus(self):
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtTest import QTest

        self.app.setActiveWindow(self.lab)
        for n in (74, 73):
            self.gallery.show_scene(f'bw-s{n}')
            self.flush()
            host = self.gallery.stage.widget()
            strip = host.strip
            if n == 74:
                QTest.mousePress(strip, Qt.LeftButton, pos=QPoint(231, 98))
                QTest.mouseMove(strip, QPoint(227, 98))
                self.assertFalse(strip.dragging)
                QTest.mouseMove(strip, QPoint(71, 98))
                QTest.mouseRelease(strip, Qt.LeftButton, pos=QPoint(71, 98))
                self.assertEqual(strip.offset, 160)
                self.assertTrue(host.viewer.isHidden())
                if strip.prev.fade.duration():
                    self.assertEqual(strip.prev.fade.duration(), 167)
                    self.assertAlmostEqual(strip.prev.fade.easingCurve().valueForProgress(16/167), 0., places=3)
                for dx, expected in ((-110, 270), (400, 0)):
                    wheel = QWheelEvent(QPointF(71, 98), QPointF(71, 98), QPoint(dx, 0), QPoint(),
                                        Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
                    self.app.sendEvent(strip, wheel)
                    self.assertEqual(strip.offset, expected)
            strip.items[0].setFocus(Qt.TabFocusReason)
            for i, item in enumerate(strip.items):
                self.assertIs(self.app.focusWidget(), item)
                self.assertEqual(strip.index, i)
                self.assertEqual(strip.offset, 340 if n == 74 and i == 2 else 0)
                if i < 2:
                    QTest.keyClick(item, Qt.Key_Tab)
            if n == 74:
                QTest.keyClick(strip.items[2], Qt.Key_Tab)
                self.assertTrue(strip.prev.hasFocus())
                self.assertEqual(strip.next.focusPolicy(), Qt.NoFocus)
                QTest.keyClick(strip.prev, Qt.Key_Tab, Qt.ShiftModifier)
                self.assertTrue(strip.items[2].hasFocus())
            QTest.keyClick(strip.items[2], Qt.Key_Return)
            self.assertTrue(host.viewer.isVisible())
            self.assertEqual(host.viewer.page, 2)
            QTest.keyClick(host.viewer, Qt.Key_Escape)
            self.assertTrue(strip.items[2].hasFocus())

    def test_bewly_feed_and_images(self):
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtTest import QTest

        def sample(n):
            self.gallery.show_scene(f'bw-s{n}')
            self.flush()
            return self.gallery.stage.widget()

        authors = sample(63)
        author = authors.group.button(2)
        self.assertTrue(author.unread)
        author.click()
        self.assertFalse(author.unread)
        self.assertEqual(authors.group.checkedId(), 2)
        video = sample(64)
        video.card.watch.click()
        self.assertFalse(video.card.watch.isChecked())
        video.card.more.click()
        menu = video.popup
        self.assertTrue(menu.effect.open)
        self.assertEqual(len(menu.entries), 13)
        self.assertEqual(menu.top.y()+menu.top.height()//2, menu.view.y())
        self.assertEqual(menu.bottom.y()+menu.bottom.height()//2, menu.view.y()+menu.view.height())
        self.assertFalse(menu.keyboard)
        self.assertEqual(menu.backdrop.size(), menu.size())
        QTest.keyClick(menu, Qt.Key_End)
        self.assertTrue(menu.keyboard)
        self.assertEqual(menu.entries[menu.index].text(), '自定义菜单')
        menu.bottom.click()
        self.assertFalse(menu.hasFocus())
        self.assertFalse(menu.keyboard)
        if menu.slide.duration():
            self.assertEqual(menu.slide.duration(), 200)
            menu.slide.setCurrentTime(100)
            self.assertAlmostEqual(menu.bar.value(), 143, delta=6)
        menu.slide.setCurrentTime(menu.slide.duration())
        self.assertEqual(menu.bar.value(), menu.bar.maximum())
        self.assertTrue(menu.top.isVisible())
        menu.top.click()
        if menu.slide.duration():
            menu.slide.setCurrentTime(40)
        for pixels, angle, expected in ((0, 315, 0), (-32, -120, 32), (0, -315, menu.bar.maximum())):
            wheel = QWheelEvent(QPointF(50, 40), QPointF(50, 40), QPoint(0, pixels), QPoint(0, angle),
                                Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
            QApplication.sendEvent(menu.view.viewport(), wheel)
            self.assertFalse(menu.slide.state().value)
            self.assertEqual(menu.bar.value(), expected)
        QTest.mouseClick(video, Qt.LeftButton, pos=QPoint(2, 5))
        self.assertFalse(menu.effect.open)
        video.card.more.setAttribute(Qt.WA_UnderMouse, True)
        video.card.more.click()
        self.assertTrue(menu.effect.open)
        QTest.keyClick(menu, Qt.Key_Escape)
        self.assertFalse(menu.effect.open)
        self.assertEqual(video.card.hover.endValue(), 1.)
        self.assertEqual(video.card.more.hover.endValue(), 1.)
        self.assertEqual(video.card.watch.reveal.endValue(), 0.)
        video.card.more.setAttribute(Qt.WA_UnderMouse, False)
        QTest.mousePress(video.card, Qt.LeftButton, pos=QPoint(90, 90))
        self.assertFalse(video.card.more.hasFocus())
        QTest.mouseMove(video.card, QPoint(-20, -20))
        self.assertEqual(video.card.press.endValue(), 1.)
        QTest.mouseRelease(video.card, Qt.LeftButton, pos=QPoint(-20, -20))
        self.assertEqual(video.card.press.endValue(), 0.)
        moment = sample(66)
        moment.card.more.click()
        self.assertEqual(len(moment.popup.entries), 2)
        self.assertEqual(moment.card.more.symbol, 'mingcute:more-2-line')
        if moment.card.more.hover.duration():
            self.assertEqual(moment.popup.entries[0].hover.duration(), 200)
        QTest.keyClick(moment.popup, Qt.Key_Down)
        QTest.keyClick(moment.popup, Qt.Key_Return)
        self.assertEqual(moment.popup.selected, '复制动态链接')
        self.assertFalse(moment.popup.effect.open)
        self.assertTrue(moment.popup.isHidden())
        vote = sample(70)
        self.assertFalse(vote.submit.isEnabled())
        vote.group.button(0).click()
        vote.group.button(1).click()
        self.assertFalse(vote.group.button(0).isChecked())
        vote.submit.click()
        self.assertTrue(vote.reveal.open)
        tree = sample(71)
        tree.toggle.click()
        self.assertEqual(tree.height(), 56)
        tree.toggle.click()
        self.assertEqual(tree.height(), 168)
        grid = sample(73)
        QTest.mouseClick(grid.strip, Qt.LeftButton, pos=QPoint(170, 60))
        self.assertTrue(grid.viewer.isVisible())
        self.assertEqual(grid.viewer.page, 1)
        QTest.keyClick(grid.viewer, Qt.Key_Escape)
        self.assertTrue(grid.viewer.isHidden())
        gallery = sample(74)
        strip = gallery.strip
        self.app.setActiveWindow(self.lab)
        strip.setFocus(Qt.TabFocusReason)
        self.assertTrue(strip.next.revealed)
        self.assertFalse(strip.prev.revealed)
        strip.next.fade.setCurrentTime(strip.next.fade.duration())
        QTest.mousePress(strip.next, Qt.LeftButton)
        outside = QPoint(-25, -10)
        QTest.mouseMove(strip.next, outside)
        self.assertTrue(strip.next.revealed)
        self.assertEqual(strip.next.press.endValue(), 1.)
        QTest.mouseRelease(strip.next, Qt.LeftButton, pos=outside)
        self.assertEqual(strip.next.press.endValue(), 0.)
        self.assertEqual(strip.offset, 0)
        strip.clearFocus()
        self.assertFalse(strip.next.revealed)
        if strip.slide.duration():
            strip.next.click()
            strip.slide.setCurrentTime(67)
            self.assertAlmostEqual(strip.offset, 91, delta=3)
            strip.slide.setCurrentTime(100)
            self.assertAlmostEqual(strip.offset, 216, delta=3)
            strip.prev.click()
            strip.slide.setCurrentTime(strip.slide.duration())
            self.assertEqual(strip.offset, 0)
        QTest.mousePress(strip, Qt.LeftButton, pos=QPoint(230, 90))
        QTest.mouseMove(strip, QPoint(100, 90))
        QTest.mouseRelease(strip, Qt.LeftButton, pos=QPoint(100, 90))
        self.assertEqual(strip.offset, 130)
        self.assertTrue(gallery.viewer.isHidden())
        QTest.keyClick(strip, Qt.Key_Right)
        strip.slide.setCurrentTime(strip.slide.duration())
        self.assertEqual(strip.offset, 340)
        QTest.mouseClick(strip, Qt.LeftButton, pos=QPoint(270, 60))
        self.assertEqual(gallery.viewer.page, 2)
        viewer = sample(75).viewer
        QTest.mouseDClick(viewer, Qt.LeftButton, pos=QPoint(350, 200))
        self.assertEqual(viewer.scale, 2.)
        QTest.mousePress(viewer, Qt.LeftButton, pos=QPoint(350, 200))
        QTest.mouseMove(viewer, QPoint(390, 224))
        QTest.mouseRelease(viewer, Qt.LeftButton, pos=QPoint(390, 224))
        self.assertEqual(viewer.pan.toPoint(), QPoint(40, 24))
        viewer.tools[3].click()
        self.assertEqual(viewer.rotation, 90)
        QTest.keyClick(viewer, Qt.Key_Left)
        self.assertEqual((viewer.page, viewer.scale, viewer.rotation), (2, 1., 0))
        self.assertTrue(viewer.pan.isNull())
        viewer.zoom.setText('10%')
        viewer.apply_zoom()
        self.assertEqual(viewer.scale, .25)
        viewer.zoom.setText('无效')
        viewer.apply_zoom()
        self.assertEqual(viewer.zoom.text(), '25%')
        viewer.tools[2].click()
        self.assertEqual(viewer.zoom.text(), '100%')
        layout = sample(77)
        self.assertEqual(len(layout.slots), 16)
        layout.slots[1].click()
        self.assertIn('设置', layout.hint.text())
        layout.done.click()
        self.assertTrue(layout.slots[0].isHidden())
        tags = sample(78).tags
        self.assertEqual((len(tags), sum(t.isChecked() for t in tags)), (13, 12))
        tags[0].click()
        self.assertFalse(tags[0].isChecked())
        dialog = sample(79)
        dialog.options[0].click()
        dialog.options[2].click()
        self.assertEqual([b.isChecked() for b in dialog.options], [True, False, True])
        dialog.accept.click()
        self.assertTrue(dialog.confirmed)
        opus = sample(87)
        from dev.control_library.bewly_motion import move
        move(opus.fade, 1)
        opus.fade.setCurrentTime(opus.fade.duration())
        opus.open()
        if opus.fade.duration():
            first = opus.viewer.grab().toImage()
            opus.fade.setCurrentTime(75)
            mid = opus.viewer.grab().toImage()
            opus.fade.setCurrentTime(opus.fade.duration())
            self.assertNotEqual(first, mid)
            self.assertNotEqual(mid, opus.viewer.grab().toImage())
        QTest.keyClick(opus.viewer, Qt.Key_Right)
        QTest.keyClick(opus.viewer, Qt.Key_Escape)
        self.assertEqual(opus.page, 1)
        self.assertTrue(opus.viewer.isHidden())

    def test_bewly_player_controls(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        from ddm import motion

        def sample(n):
            self.gallery.show_scene(f'bw-s{n}')
            self.flush()
            return self.gallery.stage.widget()

        picture = sample(80)
        QTest.mousePress(picture.external, Qt.LeftButton)
        QTest.mouseMove(picture.external, QPoint(-4, -4))
        self.assertTrue(picture.external.isDown())
        QTest.mouseRelease(picture.external, Qt.LeftButton, pos=QPoint(-4, -4))
        self.assertFalse(picture.external.isDown())
        self.assertTrue(picture.exit.isVisible())
        picture.external.click()
        self.assertTrue(picture.reopen.isVisible())
        picture.reopen.click()
        self.assertTrue(picture.exit.isVisible())
        for n in (81, 89):
            clip = sample(n)
            corner = clip.grab().toImage()
            self.assertEqual(corner.pixelColor(1, 1), corner.pixelColor(24, 1))
            start = QPoint(160, 80)
            QTest.mousePress(clip, Qt.LeftButton, pos=start)
            QTest.mouseMove(clip, QPoint(177, 80))
            self.assertFalse(clip.dragging)
            QTest.mouseMove(clip, QPoint(184, 118))
            QTest.mouseMove(clip, QPoint(250, 84))
            self.assertFalse(clip.dragging)
            QTest.mouseRelease(clip, Qt.LeftButton, pos=QPoint(250, 84))
            QTest.mousePress(clip, Qt.LeftButton, pos=start)
            QTest.mouseMove(clip, QPoint(250, 84))
            self.assertTrue(clip.dragging)
            self.assertAlmostEqual(clip.position-clip.start, 2.)
            QTest.mouseRelease(clip, Qt.LeftButton, pos=QPoint(250, 84))
            self.assertFalse(clip.dragging)
        feed = sample(82)
        self.assertTrue(feed.icon.movie().isValid())
        self.assertTrue(feed.cover.isVisible())
        QTest.keyClick(feed, Qt.Key_Down)
        self.assertEqual(feed.title.text(), '穿越山脊')
        feed.show_frame()
        if motion.enabled():
            feed.fade.setCurrentTime(32)
            self.assertAlmostEqual(feed.opacity.opacity(), 1., places=3)
            feed.fade.setCurrentTime(82)
            self.assertTrue(0 < feed.opacity.opacity() < 1)
        feed.fade.setCurrentTime(feed.fade.duration())
        self.assertTrue(feed.cover.isHidden())
        QTest.keyClick(feed, Qt.Key_W)
        self.assertTrue(feed.cover.isVisible())
        self.assertEqual(feed.index, 0)
        for n in (83, 84):
            frame = sample(n)
            sound = frame.controls
            QTest.keyClick(sound.trigger, Qt.Key_Down)
            self.assertTrue(sound.panel.isVisible())
            if motion.enabled():
                self.assertEqual(sound.trigger.slide.duration(), 840)
            rest = frame.grab().toImage()
            sound.mirrors[1].click()
            self.assertNotEqual(rest.pixelColor(8, rest.height()-24),
                                frame.grab().toImage().pixelColor(8, rest.height()-24))
            self.assertTrue(sound.adjusted())
            self.assertTrue(sound.reset.isVisible())
            sound.reset.click()
            self.assertFalse(sound.adjusted())
            sound.open()
            QTest.mouseClick(sound.target, Qt.LeftButton, pos=QPoint(198, 8))
            self.assertEqual(sound.target.value(), -16)
            QTest.keyClick(sound.target, Qt.Key_Left)
            self.assertEqual(sound.target.value(), -17)
            QTest.mouseClick(sound.strength, Qt.LeftButton, pos=QPoint(74, 8))
            self.assertEqual(sound.strength.value(), 57)
            if n == 84:
                sound.show_history()
                self.assertEqual(len(sound.history), 61)
                sound.enabled.click()
                self.assertFalse(sound.history)
                self.assertFalse(sound.enabled.isChecked())
                sound.enabled.click()
                self.assertTrue(sound.enabled.isChecked())
            QTest.keyClick(sound.target, Qt.Key_Escape)
            self.assertTrue(sound.panel.isHidden())
        wide = sample(85)
        wide.tabs.button(2).click()
        self.assertEqual(wide.tabs.checkedId(), 2)
        wide.exit.click()
        self.assertTrue(wide.reopen.isVisible())
        wide.reopen.click()
        self.assertTrue(wide.tabs.button(2).isVisible())

    def test_bewly_interactive_catalog(self):
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QSpinBox
        from dev.control_library.bewly_motion import Action
        from dev.control_library.bewly_surfaces import Slider
        from dev.control_library.index import AUDIT
        from ddm import motion

        g = self.gallery
        keys = [k for k in AUDIT if SCENES[k][4] == 'reference']
        self.assertEqual(len(keys), 74)
        g.show_scene('bw-s25')
        sample = g.stage.widget()
        slider = sample.findChild(Slider)
        number = sample.findChild(QSpinBox)
        slider.setValue(73)
        self.assertEqual(number.value(), 73)
        number.setValue(26)
        self.assertEqual(slider.value(), 26)
        g.show_scene('bw-s50')
        popup = g.stage.widget()
        QTest.qWait(350)
        self.assertTrue(popup.panel.isVisible())
        popup.trigger.click()
        if motion.enabled():
            popup.effect.animation.setCurrentTime(110)
            opacity = popup.grab().toImage().pixelColor(40, 120).alpha()
            self.assertGreater(opacity, 0)
            self.assertLess(opacity, 255)
        QTest.qWait(340)
        self.assertTrue(popup.effect.widget.isHidden())
        self.assertFalse(popup.panel.isVisible())
        self.assertTrue(popup.trigger.isVisible())
        popup.trigger.click()
        popup.effect.animation.setCurrentTime(popup.effect.animation.duration())
        self.assertTrue(popup.panel.isVisible())
        self.assertFalse(popup.trigger.isVisible())
        g.show_scene('bw-s88')
        album = g.stage.widget()
        thumbs = album.thumbs
        self.assertEqual(len(thumbs), 3)
        thumbs[-1].click()
        self.flush()
        self.assertEqual(album.page, 2)
        for key in keys:
            g.show_scene(key)
            self.assertEqual(g.mode.text(), '交互试样')
            self.flush()
            if key not in ('bw-s17', 'bw-s18', 'bw-s19', 'bw-s30'):
                for button in g.stage.widget().findChildren(Action):
                    if button.isEnabled():
                        button.click()
                        self.flush()

    def test_bewly_candidates(self):
        from PySide6.QtCore import QDate, QPoint
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QLabel, QTimeEdit
        from dev.control_library.bewly_inputs import Button
        from dev.control_library.index import BEWLY

        gallery = self.gallery
        self.assertEqual(len(BEWLY), 13)
        for light in (False, True):
            if self.lab.light != light:
                self.lab.theme_button.click()
            gallery.scope.setValue('bewly')
            gallery.search.setText('BewlyCat')
            for key in BEWLY:
                with self.subTest(key=key, light=light):
                    self.assertFalse(gallery.index[key].isHidden())
                    gallery.show_scene(key)
                    self.flush()
                    w = gallery.stage.widget()
                    self.assertEqual(gallery.mode.text(), '设计试样')
                    self.assertFalse(gallery.jump.isVisible())
                    self.assertFalse(w.grab().isNull())
                    buttons = w.findChildren(Button)
                    if key == 'bw-link':
                        QTest.keyClick(buttons[0], Qt.Key_Return, Qt.ControlModifier)
                        self.assertEqual(w.findChild(QLabel).text(), '新标签页预览')
                    elif key == 'bw-tag':
                        self.assertFalse(buttons[1].isChecked())
                        self.assertEqual(buttons[1].active.currentValue(), 0.)
                        QTest.keyClick(buttons[1], Qt.Key_Space)
                        self.assertTrue(all(b.isChecked() for b in buttons))
                    elif key == 'bw-choice':
                        for i in (0, 2):
                            QTest.mouseClick(buttons[i], Qt.LeftButton, pos=QPoint(168, 18))
                            self.assertEqual(w.group.checkedId(), i)
                            self.assertEqual(sum(b.isChecked() for b in buttons), 1)
                        QTest.keyClick(buttons[2], Qt.Key_Right)
                        self.assertEqual(w.group.checkedId(), 3)
                    elif key == 'bw-time':
                        start, end = w.findChildren(QTimeEdit)
                        self.assertIs(start, w._gallery_owner.rows[0][2])
                        start.setCurrentSection(QTimeEdit.MinuteSection)
                        QTest.keyClick(start, Qt.Key_Up)
                        self.assertEqual((start.text(), end.text()), ('07:01', '19:00'))
                    elif key == 'bw-date':
                        self.assertEqual(w.field.maximumDate(), QDate.currentDate())
                        w.edit.setText('2024年2月29日')
                        QTest.keyClick(w.edit, Qt.Key_Return)
                        self.assertEqual(w.field.date(), QDate(2024, 2, 29))
                        w.edit.setText('2025/02/29')
                        w.commit()
                        self.assertEqual(w.edit.text(), '2024-02-29')
                        w.open.click()
                        self.assertTrue(w.panel.isVisible())
                        w.move_month(1)
                        self.assertEqual(w.page, QDate(2024, 3, 1))
                        next(b for b in w.days if b.day == QDate(2024, 3, 6)).click()
                        self.assertEqual(w.edit.text(), '2024-03-06')
                        w.open.click()
                        w.clear.click()
                        self.assertFalse(w.edit.text())
                        w.open.click()
                        w.today.click()
                        self.assertEqual(w.field.date(), QDate.currentDate())
                        w.open.click()
                        QTest.keyClick(w.edit, Qt.Key_Escape)
                        self.assertFalse(w.panel.isVisible())
                    elif key == 'bw-pages':
                        self.assertFalse(buttons[0].isEnabled())
                        next(b for b in buttons if b.text() == '5').click()
                        self.assertTrue(w.finish.isActive())
                        self.assertFalse(any(b.isEnabled() for b in buttons if b.isVisible()))
                        QTest.qWait(620)
                        self.assertEqual(w.current, 5)
                        self.assertEqual(sum(b.text() == '…' for b in buttons), 2)
                        next(b for b in buttons if b.text() == '24').click()
                        QTest.qWait(620)
                        self.assertFalse([b for b in buttons if b.isVisible()][-1].isEnabled())
                    elif key == 'bw-scroll':
                        rail = w.verticalScrollBar()
                        self.assertGreater(rail.maximum(), 0)
                        QTest.mousePress(rail, Qt.LeftButton, pos=rail.thumb().center().toPoint())
                        QTest.mouseMove(rail, QPoint(6, rail.height()-1))
                        QTest.mouseRelease(rail, Qt.LeftButton)
                        self.assertEqual(rail.value(), rail.maximum())
                        QTest.mouseClick(rail, Qt.LeftButton, pos=QPoint(5, 5))
                        QTest.qWait(240)
                        self.assertLess(rail.value(), rail.maximum())
                    elif key == 'bw-new':
                        buttons[0].click()
                        self.assertTrue(buttons[0].busy)
                        QTest.qWait(620)
                        self.assertIn('上次', buttons[0].text())
                    elif key == 'bw-crop':
                        QTest.keyClick(w, Qt.Key_Down)
                        self.assertEqual(w.position, 54)
                        for y, expected in ((82, 0), (238, 100)):
                            QTest.mouseClick(w, Qt.LeftButton, pos=QPoint(380, y))
                            self.assertEqual(w.position, expected)
                    else:
                        self.assertIn(key, ('bw-watched', 'bw-empty', 'bw-skeleton', 'bw-stats'))
                    gallery.reset.click()
                    self.flush()
                    self.assertIsNot(gallery.stage.widget(), w)
            gallery.search.clear()
        self.assertFalse(self.lab.library.active.exists())

    def test_catalog(self):
        gallery = self.gallery
        self.assertTrue(set(MOTION) <= SCENES.keys())
        self.assertTrue(set(MOTION.values()) <= NAMES.keys())
        self.assertEqual(set(self.lab.sources), set(NAMES) - {'swap'})
        self.assertGreaterEqual(len(SCENES), 97)
        for light in (False, True):
            if self.lab.light != light:
                self.lab.theme_button.click()
            for key in SCENES:
                with self.subTest(key=key, light=light):
                    gallery.show_scene(key)
                    self.flush()
                    sample = gallery.stage.widget()
                    self.assertEqual(gallery.title.text(), gallery.styles[key][0])
                    usage = gallery.location if gallery.usages.isHidden() else gallery.usages.currentItem()
                    self.assertIn(SCENES[key][1], usage.text())
                    self.assertIn(SCENES[key][2], usage.text())
                    self.assertTrue(sample.isVisible())
                    self.assertFalse(sample.grab().isNull())
                    self.assertEqual(gallery.jump.isVisible(), key in MOTION)
                    if sample.property('readOnlySample'):
                        self.assertFalse(sample.pixmap().isNull())
        self.assertFalse(self.lab.library.active.exists())

    def test_text_buttons_are_local_interactive_samples(self):
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QPushButton

        gallery = self.gallery
        gallery.scope.setValue('bewly')
        gallery.search.setText('文本按钮')
        row = gallery.index['text-buttons']
        self.assertFalse(row.isHidden())
        gallery.listing.setCurrentItem(row)
        for light in (False, True):
            if self.lab.light != light:
                self.lab.theme_button.click()
            self.flush()
            sample = gallery.stage.widget()
            self.assertEqual(gallery.mode.text(), '设计试样')
            buttons = sample.findChildren(QPushButton)
            self.assertEqual([b.text() for b in buttons], ['稍后', '刷新全部页面', '立即刷新'])
            self.assertTrue(all(b.height() == 34 for b in buttons))
            self.assertEqual(buttons[1].x() - buttons[0].geometry().right() - 1, 8)
            for button in buttons:
                QTest.mouseClick(button, Qt.LeftButton)
                self.assertIn(button.text(), sample.feedback.text())
            self.assertFalse(buttons[-1].isEnabled())
            gallery.reset.click()
            self.flush()
            self.assertEqual(gallery.stage.widget().feedback.text(), '')
            self.assertTrue(all(b.isEnabled() for b in gallery.stage.widget().findChildren(QPushButton)))
        self.assertFalse(self.lab.library.active.exists())

    def test_plain_text_buttons_change_ink_without_moving(self):
        from PySide6.QtGui import QEnterEvent
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QPushButton

        gallery = self.gallery
        gallery.scope.setValue('bewly')
        gallery.search.setText('纯文本按钮')
        row = gallery.index['plain-text-buttons']
        self.assertFalse(row.isHidden())
        gallery.listing.setCurrentItem(row)
        for light in (False, True):
            if self.lab.light != light:
                self.lab.theme_button.click()
            self.flush()
            sample = gallery.stage.widget()
            buttons = sample.findChildren(QPushButton)
            self.assertEqual([b.text() for b in buttons], ['点击查看', '加载全部'])
            positions = [b.geometry() for b in buttons]
            for button in buttons:
                self.assertEqual(button.height(), 24)
                pos = button.rect().center()
                self.app.sendEvent(button, QEvent(QEvent.Leave))
                QTest.qWait(180)
                idle = button.grab().toImage()
                self.app.sendEvent(button, QEnterEvent(pos, pos, button.mapToGlobal(pos)))
                QTest.qWait(180)
                hover = button.grab().toImage()
                self.assertNotEqual(hover, idle)
                self.assertEqual(hover.pixelColor(2, 2), idle.pixelColor(2, 2))
                QTest.mousePress(button, Qt.LeftButton)
                QTest.qWait(180)
                self.assertNotEqual(button.grab().toImage(), hover)
                self.assertEqual([b.geometry() for b in buttons], positions)
                QTest.mouseRelease(button, Qt.LeftButton)
                QTest.qWait(180)
                self.assertTrue(button.isEnabled())
                self.assertIn(button.text(), sample.feedback.text())
                self.assertEqual(button.grab().toImage(), hover)
                self.app.sendEvent(button, QEvent(QEvent.Leave))
                QTest.qWait(180)
                self.assertEqual(button.grab().toImage(), idle)

    def test_capture_entry_uses_the_real_tile_without_capture_services(self):
        from PySide6.QtTest import QTest
        from ddm.tile_widgets import Tile
        from PySide6.QtWidgets import QWidgetAction
        from ddm.playback_controls import RecordingButton

        gallery = self.gallery
        gallery.search.setText('即时回放')
        row = gallery.index['capture-entry']
        self.assertFalse(row.isHidden())
        gallery.listing.setCurrentItem(row)
        self.flush()
        sample = gallery.stage.widget()
        self.assertIsInstance(sample.tile, Tile)
        button = sample.tile.recording_button
        self.assertIsInstance(button, RecordingButton)
        self.assertTrue(sample.save.isHidden())

        self.assertEqual(button.text().strip(), '● REC')
        self.assertTrue(sample.tile.chevron.isVisible())
        self.assertTrue(sample.tile.chevron.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertFalse(button.property('recording'))

        def choose(index, expected):
            # Keep the popup away from the edges even on the small offscreen test display.
            center = button.mapToGlobal(button.rect().center())
            window = self.lab.windowHandle()
            window.setPosition(window.position() + button.screen().availableGeometry().center() - center)
            self.flush()
            button.click()
            self.flush()
            self.assertTrue(sample.menu.isVisible())
            center = button.mapToGlobal(button.rect().center())
            panel = sample.menu.frameGeometry()
            self.assertLessEqual(abs(panel.center().x() - center.x()), 1)
            self.assertLess(panel.bottom(), button.mapToGlobal(button.rect().topLeft()).y())
            action = sample.menu.actions()[index]
            self.assertEqual(action.text(), expected)
            self.assertIsInstance(action, QWidgetAction)
            items = [entry.defaultWidget().findChild(RecordingButton) for entry in sample.menu.actions()]
            item = items[index]
            self.assertIsInstance(item, RecordingButton)
            active = sample.timer.isActive() if index == 0 else sample.caching
            code = 'REC' if index == 0 else 'IR'
            self.assertEqual(item.text(), ('■ ' if active else '● ') + code)
            self.assertEqual(item.toolTip(), expected)
            self.assertEqual(item.accessibleName(), expected)
            self.assertEqual(item.size(), button.size())
            self.assertTrue(sample.tile.chevron.isVisible())
            self.assertEqual(sample.tile.chevron.geometry(), button.rect())
            self.assertTrue(item.property('tileButton'))
            self.assertLessEqual(abs(item.mapToGlobal(item.rect().center()).x() - panel.center().x()), 1)
            self.assertGreater(items[1].mapToGlobal(item.rect().topLeft()).y(),
                               items[0].mapToGlobal(item.rect().bottomLeft()).y() + 1)
            QTest.mousePress(item, Qt.LeftButton)
            self.assertTrue(item.isDown())
            QTest.mouseRelease(item, Qt.LeftButton)
            self.flush()
            self.assertFalse(sample.menu.isVisible())

        button.click()
        self.flush()
        QTest.keyClick(sample.menu, Qt.Key_Escape)
        self.flush()
        self.assertFalse(sample.menu.isVisible())
        self.assertTrue(sample.save.isHidden())
        choose(1, '开启即时回放')
        self.assertTrue(sample.save.isVisible())
        self.assertIn('● IR', button.text())
        self.assertTrue(button.property('replayOnly'))
        self.assertNotIn('REC', button.text())
        sample.save.click()
        sample.save.click()
        self.assertIn('2', sample.feedback.text())
        self.assertTrue(sample.save.isVisible())
        choose(0, '开始录制')
        self.assertTrue(sample.timer.isActive())
        self.assertTrue(sample.save.isVisible())
        self.assertIn('● REC', button.text())
        self.assertTrue(button.property('recording'))
        self.assertTrue(sample.tile.recording_time.text())
        sample.size_control.buttons['narrow'].click()
        self.flush()
        self.assertTrue(sample.save.isVisible())
        self.assertLess(sample.save.geometry().right(), button.x())
        self.assertLess(button.geometry().right(), sample.tile.fullscreen_button.x())
        self.assertIn('REC', button.text())
        choose(0, '停止录制')
        self.assertIn('IR', button.text())
        self.assertTrue(sample.save.isVisible())
        choose(0, '开始录制')
        sample.size_control.buttons['wide'].click()
        self.flush()
        choose(1, '关闭即时回放')
        self.assertTrue(sample.save.isHidden())
        self.assertTrue(sample.timer.isActive())
        sample.replay_switch.click()
        self.assertTrue(sample.tile.chevron.isHidden())
        button.click()
        self.assertFalse(sample.timer.isActive())
        button.click()
        self.assertTrue(sample.timer.isActive())
        sample.record_switch.click()
        self.assertFalse(sample.timer.isActive())
        self.assertTrue(button.isHidden())
        sample.replay_switch.click()
        self.assertTrue(sample.tile.chevron.isHidden())
        self.assertEqual(button.text(), '● REC')
        button.click()
        self.assertFalse(sample.menu.isVisible())
        self.assertIn('● IR', button.text())
        self.assertTrue(sample.save.isVisible())
        sample.save.click()
        self.assertTrue(sample.save.isVisible())
        button.click()
        self.assertTrue(sample.save.isHidden())
        sample.record_switch.click()
        button.click()
        self.flush()
        QTest.keyClick(sample.menu, Qt.Key_Down)
        selected = sample.menu.activeAction().defaultWidget().findChild(RecordingButton)
        self.assertTrue(selected.property('playbackPopupOpen'))
        QTest.keyClick(sample.menu, Qt.Key_Return)
        self.flush()
        self.assertTrue(sample.timer.isActive())
        self.assertFalse(sample.menu.isVisible())
        gallery.reset.click()
        self.flush()
        fresh = gallery.stage.widget()
        self.assertFalse(fresh.timer.isActive())
        self.assertTrue(fresh.save.isHidden())
        self.assertFalse(self.lab.library.active.exists())

    def test_icon_library(self):
        from dev.control_library.icon_library import ICONS
        lab, icons = self.lab, self.lab.icons
        files = Path(__file__).parent / 'control_library' / 'lucide'
        self.assertEqual(set(ICONS), {p.stem for p in files.glob('*.svg')})
        self.assertEqual(len(ICONS), 14)
        lab.tabs.buttons['motion'].click()
        self.assertIs(lab.pages.currentWidget(), lab.motion_page)
        lab.tabs.buttons['icons'].click()
        self.flush()
        self.assertIs(lab.pages.currentWidget(), icons)
        self.assertFalse(lab.timer.isActive() or lab.ab.isVisible() or lab.related.isVisible())
        for query, count in [('VOLUME', 3), ('弹幕', 3), ('保存 回放', 1), ('不存在', 0), ('', 14)]:
            icons.search.setText(query)
            self.flush()
            self.assertEqual(icons.grid.count(), count, query)
            self.assertEqual(icons.empty.isVisible(), not count)
            self.assertEqual(icons.detail.isVisible(), bool(count))
        for width in (1010, 1340):
            lab.resize(width, 660)
            self.flush()
            icons.grid.doItemsLayout()
            last = icons.grid.item(len(ICONS)-1)
            icons.grid.scrollToItem(last)
            self.flush()
            rect = icons.grid.visualItemRect(last)
            self.assertTrue(icons.grid.viewport().rect().contains(rect.center()))
            self.assertIs(icons.grid.itemAt(rect.center()), last)
        icons.search.setText('剪刀')
        for light in (True, False):
            lab.theme_button.click()
            self.flush()
            self.assertEqual(lab.light, light)
            self.assertEqual(icons.search.text(), '剪刀')
            self.assertEqual(icons.key, 'scissors')
            self.assertTrue(all(svg.isValid() for svg in icons.renderers.values()))
            self.assertFalse(icons.grab().isNull())
        for key in ICONS:
            icons.search.setText(key + '.svg')
            self.flush()
            self.assertEqual(icons.key, key)
            icons.compare.click()
            self.flush()
            self.assertEqual(lab.tabs.value(), 'controls')
            self.assertEqual(self.gallery.key, 'lucide-bar')
            sample = self.gallery.stage.widget()
            self.assertEqual(sample.style_control.value(), 'lucide')
            self.assertIn(key, [sample.icon_name(b) for b in sample.icons if b.isVisible()], key)
            lab.tabs.buttons['icons'].click()
            self.flush()
            self.assertEqual(icons.key, key)
        self.assertFalse(lab.library.active.exists())

    def test_lucide_bar_switches_icons_without_replacing_controls(self):
        gallery = self.gallery
        gallery.search.setText('Lucide')
        row = gallery.index['lucide-bar']
        self.assertFalse(row.isHidden())
        gallery.listing.setCurrentItem(row)
        self.flush()
        sample = gallery.stage.widget()
        tile = sample.tile
        pause = tile.pause_button
        switch = sample.style_control.buttons['lucide']
        self.assertGreaterEqual(switch.width(), switch.sizeHint().width())
        tile.set_controls_visible(True)
        self.flush()
        self.assertEqual(sample.icon_name(tile.reload_button), 'refresh-cw')
        self.assertEqual(sample.icon_name(tile.close_button), 'x')
        self.assertTrue(sample.renderers)
        self.assertTrue(all(icon.isValid() for icon in sample.renderers.values()))
        self.assertEqual(sample.icon_name(pause), 'pause')
        pause.click()
        self.assertEqual(sample.icon_name(pause), 'play')
        tile.volume_button.click()
        self.assertEqual(sample.icon_name(tile.volume_button), 'volume-x')
        tile.volume_button.click()
        tile.set_volume_from_slider(75)
        self.assertEqual(sample.icon_name(tile.volume_button), 'volume-2')
        tile.danmaku_button.click()
        self.assertEqual(sample.icon_name(tile.danmaku_button), 'message-square-off')
        tile.fullscreen_button.click()
        self.assertEqual(sample.icon_name(tile.fullscreen_button), 'minimize')
        sample.toggle_replay()
        self.assertEqual(sample.icon_name(sample.save), 'scissors')
        sample.save.click()
        self.assertEqual(sample.saved, 1)
        sample.size_control.buttons['narrow'].click()
        self.flush()
        geometry = pause.geometry()
        preview = pause.grab().toImage()
        sample.style_control.buttons['original'].click()
        self.flush()
        self.assertIs(tile.pause_button, pause)
        self.assertEqual(pause.geometry(), geometry)
        self.assertNotEqual(preview, pause.grab().toImage())
        sample.style_control.buttons['lucide'].click()
        self.flush()
        self.assertEqual(sample.icon_name(pause), 'play')
        self.assertEqual(pause.grab().toImage(), preview)
        self.assertFalse(self.lab.library.active.exists())

    def test_capture_menu_follows_playback_opacity(self):
        from ddm.playback_controls import RecordingButton

        gallery = self.gallery
        gallery.show_scene('capture-entry')
        self.flush()
        sample = gallery.stage.widget()
        sample.tile.recording_button.click()
        self.flush()
        self.assertTrue(sample.menu.isVisible())

        def background_alpha(value):
            sample.opacity.setValue(value)
            self.flush()
            self.assertEqual(sample.tile.controls.property('playbackGlassOpacity'), value)
            image = sample.menu.grab().toImage()
            scale = image.devicePixelRatio()
            buttons = [row.defaultWidget().findChild(RecordingButton) for row in sample.menu.actions()]
            tops = [item.mapTo(sample.menu, item.rect().topLeft()).y() for item in buttons]
            center = image.width() // 2
            self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
            self.assertEqual(image.pixelColor(center, round((tops[1] - 2) * scale)).alpha(), 0)
            return [image.pixelColor(center, round((top + 4) * scale)).alpha() for top in tops]

        for faint, solid in zip(background_alpha(0), background_alpha(100)):
            self.assertGreater(faint, 0)
            self.assertLess(faint, solid)
        sample.menu.hide()

    def test_application_sample_parity(self):
        from ddm import settings_material
        from ddm.sidebar_navigation import NavigationButton
        from ddm.settings_pages import SETTINGS_PAGES
        from ddm.settings_navigation import SettingsNavigation
        from ddm.tile_menu import MENU_ITEMS
        from ddm.ui import ScaleCurveControl
        gallery = self.gallery

        def sample(key):
            gallery.show_scene(key)
            self.flush()
            return gallery.stage.widget()

        for light in (False, True):
            if self.lab.light != light:
                self.lab.theme_button.click()
            for key in ('collapse', 'interval', 'preview', 'codec', 'decoder', 'theme'):
                control = sample(key).layout().itemAt(0).widget()
                self.assertEqual(settings_material.base_color(control, 'control', ''),
                                 settings_material.settings_color('control'), key)
            multi = sample('sidebar-multi')
            self.assertIsInstance(multi, NavigationButton)
            self.assertEqual((multi.kind, multi.width(), multi.height()), ('multiselect', 26, 26))
            multi.click()
            self.assertTrue(multi.isChecked())
            filters = sample('sidebar-filter').layout()
            self.assertEqual(filters.spacing(), 5)
            self.assertEqual(filters.itemAt(0).widget().width(), 26)
            self.assertIn('标题', sample('room-search').placeholderText())
            self.assertEqual(sample('elided-title').objectName(), 'PluginName')
            self.assertEqual(sample('danmaku-font').currentText(), '默认')
            curve = sample('scale-curve').findChild(ScaleCurveControl)
            self.assertEqual(curve.reset_button.text(), '返回默认')
            self.assertFalse(curve.isAncestorOf(curve.reset_button))
            volume = sample('volume').layout()
            self.assertEqual(volume.itemAt(2).widget().width(), 24)
            volume.itemAt(0).widget().click()
            self.assertTrue(gallery.stage.widget()._gallery_owner.muted)
            volume.itemAt(1).widget().setValue(66)
            self.assertEqual(volume.itemAt(2).widget().text(), '66')
            self.assertFalse(gallery.stage.widget()._gallery_owner.muted)
            for key in ('quality', 'reconnect', 'close'):
                frame = sample(key)
                control = frame.layout().itemAt(0).widget()
                self.assertTrue(frame.rect().contains(control.geometry()), key)
                if key == 'quality':
                    self.assertLess(control.width(), 64)
                control.click()
                self.flush()
                self.assertTrue(control.isVisible())
            button = sample('record').layout().itemAt(0).widget()
            idle_label = button.text()
            self.assertFalse(button.property('recording'))
            button.click()
            self.assertTrue(button.property('recording'))
            self.assertEqual(button.text(), '● REC')
            button.click()
            self.assertFalse(button.property('recording'))
            self.assertEqual(button.text(), idle_label)
            nav = sample('settings-nav').findChild(SettingsNavigation)
            self.assertEqual(nav.nav.count(), len(SETTINGS_PAGES))
            self.assertTrue(nav.window().property('settingsGlassWindow'))
            picker = sample('layout-picker')
            grid = picker._grid
            self.assertGreaterEqual(grid.geometry().height(), grid.sizeHint().height())
            for key in ('replace-room', 'room-preset', 'record-path', 'diagnostic-form',
                        'smart-folder', 'stream-info'):
                image = sample(key)
                self.assertTrue(image.property('readOnlySample'), key)
                self.assertFalse(image.pixmap().isNull(), key)
                if key in ('record-path', 'diagnostic-form'):
                    self.assertLess(image.width(), 790 // 2, key)
            imported = sample('follow-import')
            self.assertEqual(imported.objectName(), 'FollowList')
            self.assertTrue(imported.hasMouseTracking())
            self.assertTrue(imported.uniformItemSizes())
            self.assertEqual(len(sample('menu-order').choices), len(MENU_ITEMS))
            self.assertEqual(sample('account-menu').property('sourceClass'), 'AccountRow')
            for key in ('match-clock', 'match-settings', 'appearance-page', 'settings-caption'):
                image = sample(key)
                self.assertEqual(image.size(), image.pixmap().deviceIndependentSize().toSize(), key)

    def test_cross_navigation(self):
        lab, gallery = self.lab, self.gallery
        self.assertFalse(lab.timer.isActive())
        gallery.search.setText('关注栏直播预览')
        self.assertFalse(gallery.index['preview'].isHidden())
        self.assertTrue(gallery.index['close'].isHidden())
        gallery.show_scene('preview')
        self.flush()
        switch = gallery.stage.widget().layout().itemAt(0).widget()
        initial = switch.isChecked()
        switch.click()
        self.assertNotEqual(initial, switch.isChecked())
        gallery.jump.click()
        self.flush()
        self.assertEqual(lab.key, 'switch')
        self.assertTrue(lab.motion_page.isVisible())
        lab.ab.click()
        lab.inputs['ms'].setValue(467)
        lab.related.click()
        self.flush()
        self.assertTrue(gallery.isVisible())
        self.assertFalse(lab.timer.isActive())
        self.assertEqual(gallery.key, 'preview')
        gallery.jump.click()
        self.assertEqual(lab.values['ms'], 467)
        self.assertTrue(lab.ab.isChecked())
        lab.listing.setCurrentItem(lab.index['swap'])
        self.assertFalse(lab.apply_button.isEnabled())
        self.assertFalse(lab.related.isVisible())
        self.assertFalse(lab.library.active.exists())

    def test_related_effects(self):
        lab, gallery = self.lab, self.gallery
        for key in ('paper', 'alert', 'dismiss', 'drawer', 'plus', 'refresh', 'genie'):
            lab.open_motion(key)
            lab.related.click()
            self.flush()
            self.assertEqual(gallery.effects.currentData(), key)
            gallery.jump.click()
            self.assertEqual(lab.key, key)
            self.assertTrue(lab.motion_page.isVisible())

    def test_embedded_picker(self):
        gallery = self.gallery
        gallery.show_scene('layout-picker')
        self.flush()
        picker = gallery.stage.widget()
        self.assertTrue(picker.mask().isEmpty() or picker.mask().boundingRect() == picker.rect())
        picker.close()
        self.assertTrue(picker.isVisible())
        from PySide6.QtTest import QTest
        QTest.mouseClick(gallery.jump, Qt.LeftButton)
        self.assertEqual(self.lab.key, 'layout')
        self.assertTrue(self.lab.motion_page.isVisible())

    def test_shared_effect_keeps_selected_widget(self):
        lab, gallery = self.lab, self.gallery
        lab.ab.click()
        for key in ('collapse', 'codec', 'volume', 'danmaku', 'pause', 'palette', 'interval'):
            gallery.show_scene(key)
            self.flush()
            original = gallery.stage.widget().layout().itemAt(0).widget()
            gallery.jump.click()
            lab.seek(350)
            self.flush()
            for lane in (lab.a, lab.b):
                subject = lane.sample.subject
                self.assertIs(type(subject), type(original))
                self.assertIsNot(subject, original)
                if key in ('collapse', 'codec', 'palette'):
                    self.assertEqual(list(subject.buttons), list(original.buttons))
            lab.related.click()
            self.assertEqual(gallery.key, key)


if __name__ == '__main__':
    unittest.main(verbosity=2)
