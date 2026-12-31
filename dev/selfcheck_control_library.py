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

    def setUp(self):
        # Each Lab starts in dark mode, even if the previous case switched to light.
        theme.apply('dark')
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
        self.assertEqual(g.compare.count(), 95)
        self.assertGreater(g.compare.findData('loading-placeholder'), 0)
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

    def test_bewly_project_pairs(self):
        from collections import Counter
        from dev.control_library.index import AUDIT, BEWLY_KEYS, review_pairs
        g = self.gallery
        self.assertEqual(tuple(g.pairs), BEWLY_KEYS)
        self.assertEqual(Counter(g.pairs[k].kind for k in AUDIT), {
            '已有同类': 20, '部分相近': 36, '仅有源码对照': 6, '候选试样': 6, '暂无对应': 21,
        })
        self.assertEqual(review_pairs(True)['bw-tabs-image'].scene, 'notices')
        self.assertEqual(review_pairs(False)['bw-tabs-image'].scene, 'plugin-tabs')
        for key, pair in g.pairs.items():
            self.assertTrue(pair.note, key)
            if pair.kind in ('仅有源码对照', '暂无对应'):
                self.assertIsNone(pair.scene, key)
            else:
                self.assertNotIn(pair.scene, BEWLY_KEYS)
                self.assertGreater(g.compare.findData(pair.scene), 0, key)
        for key, target in (('bw-s01', 'close-choice'), ('text-buttons', 'cache-action'),
                            ('plain-text-buttons', 'reset-action'), ('bw-link', 'startup-notice'),
                            ('bw-s16', 'folder-name'), ('bw-s26', 'shortcut-edit'),
                            ('bw-s13', 'collapse'), ('bw-s17', 'room-search'), ('bw-s18', 'room-search')):
            g.show_scene(key)
            self.flush()
            self.assertEqual(g.compare.currentData(), target)
            self.assertIn(SCENES[target][2], g.legend.text())
            sample = g.comparison.widget()
            self.assertTrue(sample.isVisible())
            kind = '只读取样' if sample.property('readOnlySample') else '可交互'
            self.assertIn(kind, g.legend.text())
        g.search.setText('关注搜索框')
        self.assertEqual(g.matches, ['bw-s17', 'bw-s18'])
        g.pair_filter.setCurrentIndex(g.pair_filter.findData('已有同类'))
        self.assertEqual(g.matches, ['bw-s17'])
        g.pair_filter.setCurrentIndex(g.pair_filter.findData('仅有源码对照'))
        self.assertTrue(g.empty.isVisible())
        self.assertFalse(g.comparison.isVisible())
        g.search.setText('recording_schedule_dialog.py')
        self.assertFalse(g.empty.isVisible())
        self.assertEqual(g.matches, ['bw-time', 'bw-date'])
        self.assertIsNone(g.comparison.widget())
        g.search.clear()
        g.pair_filter.setCurrentIndex(g.pair_filter.findData('暂无对应'))
        self.assertEqual(g.progress.text(), '1 / 21')
        self.assertTrue(g.comparison.isHidden())
        self.assertIsNone(g.comparison.widget())
        g.next.click()
        self.assertEqual(g.key, g.matches[1])

    def test_candidate_pairs(self):
        from dev.control_library.index import AUDIT, BEWLY_KEYS
        g = self.gallery
        expected = ['bw-tag', 'bw-pages', 'bw-skeleton', 'bw-watched', 'bw-new', 'bw-crop']
        for key in ('bw-choice', 'bw-empty', 'bw-stats'):
            self.assertEqual(g.pairs[key].kind, '暂无对应')
        g.search.setText('候选试样')
        self.assertEqual(len(g.matches), 6)
        for candidate, reference in zip(g.matches, expected):
            code = AUDIT[reference]['编号']
            with self.subTest(code=code):
                self.assertNotIn(candidate, BEWLY_KEYS)
                self.assertEqual(g.pairs[reference].scene, candidate)
                self.assertEqual(g.pairs[reference].kind, '候选试样')
                g.show_scene(candidate)
                g.search.setText(code)
                self.assertEqual(g.matches, [candidate])
                self.assertEqual(g.mode.text(), '候选试样')
                self.assertIn('拟用位置', g.location.text())
                self.assertEqual(g.linked.count(), 1)
                self.assertEqual(g.linked.itemData(0), reference)
                g.linked.activated.emit(0)
                self.flush()
                self.assertEqual(g.key, reference)
                self.assertEqual(g.compare.currentData(), candidate)
                self.assertIn('候选试样', g.legend.text())
                self.assertIn('dev/control_library/', g.comparison.toolTip())
                self.assertIn('仅展示' if code in ('S44', 'S68') else '可交互', g.legend.text())
                self.assertTrue(g.comparison.widget().isVisible())
                self.assertIsNot(g.comparison.widget(), g.stage.widget())
                g.scope.setValue('project')
                self.assertEqual(g.key, candidate)
        g.scope.setValue('bewly')
        g.pair_filter.setCurrentIndex(g.pair_filter.findData('候选试样'))
        self.assertEqual(g.matches, expected)
        self.assertEqual(g.progress.text(), '6 / 6')

    def test_candidate_layout(self):
        g = self.gallery
        self.lab.resize(1010, 660)
        g.show_scene('bw-tag')
        g.pair_filter.setCurrentIndex(g.pair_filter.findData('候选试样'))
        for reference in g.matches:
            g.show_scene(reference)
            self.flush()
            self.flush()
            for area in (g.stage, g.comparison):
                self.assertEqual(area.horizontalScrollBar().maximum(), 0, reference)
                self.assertEqual(area.verticalScrollBar().maximum(), 0, reference)

    def test_candidate_controls(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        from ddm.widget_support import NAV_ITEM_HEIGHT
        from ddm.sidebar_item import NavItem
        from ddm.follow_import_ui import FollowImportList
        from ddm.danmaku_widgets import DanmakuBottomButton
        g = self.gallery

        def preview(key):
            g.show_scene(key)
            self.flush()
            return g.stage.widget()

        tags = preview('candidate-tag')
        self.assertIsInstance(tags.card, NavItem)
        cover, platform, duration = tags.tags
        self.assertTrue(tags.card.thumb.cover.isVisible())
        self.assertFalse(tags.card.platform_badge.isVisible())
        QTest.keyClick(platform, Qt.Key_Space)
        self.assertTrue(tags.card.platform_badge.isVisible())
        QTest.mouseClick(cover, Qt.LeftButton)
        self.assertFalse(tags.card.thumb.cover.isVisible())
        self.assertIn('12:36', tags.card.badge.text())
        duration.click()
        self.assertEqual(tags.card.badge.text(), '直播中')
        self.assertTrue(platform.isChecked())
        skeleton = preview('candidate-skeleton')
        self.assertEqual(skeleton.height(), NAV_ITEM_HEIGHT)
        self.assertTrue(skeleton.property('displayOnly'))
        self.assertTrue(preview('candidate-watched').property('displayOnly'))

        pages = preview('candidate-pages')
        self.assertIsInstance(pages.rooms, FollowImportList)
        self.assertFalse(pages.buttons[0].isEnabled())
        pages.buttons[1].click()
        self.assertTrue(pages.buttons[1].isChecked())
        self.assertFalse(pages.finish.isActive())
        QTest.mouseClick(pages.rooms.viewport(), Qt.LeftButton,
                         pos=pages.rooms.visualItemRect(pages.rooms.item(0)).center())
        self.assertEqual(len(pages.selected), 1)
        for slot, target in ((5, 5), (-2, 24), (1, 1)):
            pages.buttons[slot].click()
            self.assertTrue(pages.finish.isActive())
            self.assertFalse(pages.rooms.isEnabled())
            self.assertFalse(any(b.isEnabled() for b in pages.buttons))
            QTest.qWait(630)
            self.assertTrue(pages.rooms.isEnabled())
            self.assertEqual(pages.current, target)
            self.assertEqual([b.text() for b in pages.buttons if b.isChecked()], [str(target)])
            self.assertEqual(pages.rooms.item(0).checkState(), Qt.Checked if target == 1 else Qt.Unchecked)
            self.assertEqual(pages.buttons[-1].isEnabled(), target != 24)
            self.assertEqual(sum(b.text() == '…' for b in pages.buttons), 2 if target == 5 else 1)

        news = preview('candidate-new')
        self.assertIsInstance(news.arrow, DanmakuBottomButton)
        bar = news.messages.verticalScrollBar()
        bar.setValue(3)
        self.assertGreater(bar.maximum(), 3)
        self.assertIn(str(bar.maximum()-3), news.jump.text())
        QTest.mouseClick(news.jump, Qt.LeftButton)
        self.assertFalse(news.jump.isEnabled())
        QTest.qWait(630)
        self.assertEqual(bar.value(), bar.maximum())
        self.assertIn('返回', news.jump.text())
        news.jump.click()
        self.assertEqual(bar.value(), 3)
        news.jump.click()
        g.reset.click()
        self.flush()
        self.assertFalse(g.stage.widget().finish.isActive())

        crop = preview('candidate-crop')
        self.assertEqual(crop.position, 50)
        QTest.mousePress(crop, Qt.LeftButton, pos=crop.frame.center().toPoint())
        QTest.mouseMove(crop, QPoint(round(crop.frame.center().x()), 1))
        self.assertEqual(crop.position, 0)
        QTest.mouseMove(crop, QPoint(round(crop.frame.center().x()), crop.height()-1))
        QTest.mouseRelease(crop, Qt.LeftButton)
        self.assertEqual(crop.position, 100)
        QTest.keyClick(crop, Qt.Key_Up)
        self.assertEqual(crop.position, 96)
        crop.center.click()
        self.assertEqual(crop.position, 50)
        self.assertFalse(crop.center.isEnabled())
        original = preview('bw-crop')
        QTest.keyClick(g.comparison.widget(), Qt.Key_Down)
        self.assertEqual(g.comparison.widget().position, 54)
        self.assertEqual(original.position, 50)
        self.assertFalse(self.lab.library.active.exists())

    def test_bewly_pair_choices(self):
        g = self.gallery
        g.show_scene('room-search')
        self.assertEqual([g.linked.itemData(i) for i in range(g.linked.count())], ['bw-s17', 'bw-s18'])
        g.linked.activated.emit(1)
        self.assertEqual(g.key, 'bw-s18')
        left = g.stage.widget()
        g.compare.setCurrentIndex(g.compare.findData('decoder'))
        self.assertIs(g.stage.widget(), left)
        self.assertIn('手动对照', g.legend.text())
        g.previous.click()
        self.assertEqual(g.compare.currentData(), 'room-search')
        g.next.click()
        g.reset.click()
        self.lab.theme_button.click()
        self.flush()
        self.assertEqual(g.compare.currentData(), 'decoder')
        g.compare.setCurrentIndex(0)
        g.reset.click()
        self.assertIsNone(g.comparison.widget())
        self.assertTrue(g.restore.isVisible())
        g.restore.click()
        self.assertEqual(g.compare.currentData(), 'room-search')
        self.assertFalse(g.restore.isVisible())
        g.show_scene('codec')
        self.assertTrue(g.pair_filter.isHidden())
        self.assertIsNone(g.comparison.widget())
        g.linked.activated.emit(0)
        self.assertEqual(g.key, 'bw-s13')
        self.assertEqual(g.compare.currentData(), 'codec')
        g.restore.click()
        self.assertEqual(g.compare.currentData(), 'collapse')

    def test_continuous_review(self):
        from PySide6.QtTest import QTest

        g = self.gallery
        self.assertEqual(set(g.routes), {(ref, p.scene) for ref, p in g.pairs.items() if p.scene}
                         | {('bw-s15', 'danmaku-font')})
        g.show_scene('danmaku-font')
        g.linked.activated.emit(0)
        self.assertEqual((g.key, g.compare.currentData()), ('bw-s15', 'danmaku-font'))
        self.assertIn('字体搜索', g.location.text())
        g.pair_filter.setCurrentIndex(g.pair_filter.findData('paired'))
        self.assertEqual(set(g.matches), {ref for ref, _ in g.routes})
        QTest.keyClick(g, Qt.Key_Left, Qt.AltModifier)
        self.assertEqual((g.key, g.compare.currentData()), ('bw-s15', 'decoder'))
        g.next_pair.click()
        self.assertEqual(g.compare.currentData(), 'danmaku-font')
        g.show_scene('shortcut-edit')
        self.assertEqual(g.linked.count(), 1)
        self.assertEqual(g.linked.itemData(0), 'bw-s26')
        g.show_scene('folder-edit')
        self.assertNotIn('bw-s16', [g.linked.itemData(i) for i in range(g.linked.count())])
        g.show_scene('room-search')
        g.linked.activated.emit(0)
        g.search.setText('关注搜索框')
        self.assertEqual(len(g.queue), 2)
        g.next_pair.click()
        self.assertEqual(g.key, 'bw-s18')
        self.assertFalse(g.next_pair.isEnabled())
        g.back_pair.click()
        self.assertEqual(g.key, 'bw-s17')
        g.search.clear()
        left = g.stage.widget()
        g.original.click()
        self.assertIs(g.stage.widget(), left)
        self.assertIn('标题', g.comparison.widget().placeholderText())
        g.original.click()
        self.assertIn('标题', g.comparison.widget().edit.placeholderText())

    def test_review_interactions(self):
        from PySide6.QtTest import QTest
        from PySide6.QtGui import QMovie
        from PySide6.QtWidgets import QListWidget
        from dev.control_library.bewly_surfaces import Shortcut
        from dev.control_library.bewly_buttons import Tool

        g = self.gallery

        def show(key):
            g.show_scene(key)
            self.flush()
            self.assertEqual(g.mode.text(), '改版试样')
            return g.stage.widget()

        for light in (False, True):
            if self.lab.light != light:
                self.lab.theme_button.click()
            combo = show('decoder')
            combo.trigger.click()
            self.assertTrue(combo.effect.open)
            combo.options.itemActivated.emit(combo.options.item(1))
            self.assertFalse(combo.effect.open)
            self.assertEqual(combo.trigger.text(), combo.options.item(1).text())
            for key in ('palette', 'danmaku-color'):
                colors = show(key)
                trigger = colors.trigger if key == 'danmaku-color' else colors.trigger.buttons['custom']
                trigger.click()
                self.assertTrue(colors.effect.open)
                colors.board.hex_edit.setText('#1685AF')
                self.assertEqual(colors.current.name(), '#1685af')
                self.assertEqual([spin.value() for spin in colors.board.channels], [22, 133, 175])
                trigger.click()
                self.assertFalse(colors.effect.open)
                trigger.click()
                self.assertEqual(colors.board.currentColor().name(), '#1685af')
            search = show('room-search')
            self.assertEqual(search.settings_results('10002')[0][0][0], '阿海')
            edit = show('shortcut-edit')
            field = edit.findChild(Shortcut)
            change, reset = edit.findChildren(Tool)
            change.click()
            self.assertTrue(field.isEnabled())
            QTest.keyClick(field, Qt.Key_K, Qt.ControlModifier)
            self.assertEqual(field.keySequence().toString(), 'Ctrl+K')
            reset.click()
            self.assertEqual(field.keySequence().toString(), 'M')
            path = show('record-path')
            path._gallery_owner.browse.click()
            choices = path.findChild(QListWidget)
            choices.itemClicked.emit(choices.item(1))
            self.assertEqual(path._gallery_owner.directory.text(), choices.item(1).text())
            refresh = show('reconnect').findChild(Tool)
            refresh.click()
            self.assertEqual(refresh.pulse.endValue(), 1.)
            strip = show('avatar-strip')
            for avatar in strip.strip._avatars.values():
                QTest.mouseClick(strip.strip, Qt.LeftButton, pos=avatar.geometry().center())
                self.assertEqual(strip.ring.geometry().center(), strip.strip.pos()+avatar.geometry().center())
            state = show('stream-state')
            self.assertEqual(state.badge._movie.state(), QMovie.Running)
            state.mode.buttons['buffer'].click()
            self.assertIn('缓冲', state.badge._text.text())
            self.assertTrue(state.badge._movie.isValid())
            curve = show('scale-curve')
            self.assertLess(curve.width(), 400)
            self.assertTrue(curve.graph.isVisible())
            follow = show('follow-card')
            follow.card.check.click()
            self.assertTrue(follow.card.property('selected'))
            from PySide6.QtGui import QEnterEvent
            center = follow.rect().center()
            QCoreApplication.sendEvent(follow, QEnterEvent(center, center, follow.mapToGlobal(center)))
            follow.lift.setCurrentTime(follow.lift.duration())
            self.assertEqual(follow.card.y(), 14)
            QCoreApplication.sendEvent(follow, QEvent(QEvent.Leave))
            follow.lift.setCurrentTime(follow.lift.duration())
            self.assertEqual(follow.card.y(), 16)
            self.assertFalse(self.lab.library.active.exists())

    def test_review_menus(self):
        from PySide6.QtTest import QTest
        from ddm.tile_menu import menu_choices
        g = self.gallery
        g.show_scene('sidebar-menu')
        menu = g.stage.widget()
        menu.entries[3].click()
        self.assertTrue(menu.sorting)
        QTest.keyClick(menu.entries[0], Qt.Key_Escape)
        self.assertFalse(menu.sorting)
        menu.entries[3].click()
        menu.entries[2].click()
        self.assertFalse(menu.effect.open)
        menu.trigger.click()
        self.assertEqual(menu.sort, menu.sorts[1])
        g.show_scene('menu-order')
        editor = g.stage.widget()
        baseline = menu_choices(None)
        if 'instant_replay' in editor.labels:
            editor.group.setCurrentText('录制与回放')
            self.assertTrue({'recording', 'instant_replay', 'live_review', 'save_replay'} <= set(editor.keys))
        editor.group.setCurrentText('声音')
        self.assertIn('volume', editor.keys)
        editor.items.checks['volume'].click()
        editor.select('mute')
        editor.shift(-1)
        self.assertEqual(editor.keys.index('mute'), 1)
        self.assertEqual(editor.choices[1], baseline[1])
        editor.search.setText('静音')
        self.assertEqual(editor.keys, ['mute'])
        editor.preview.click()
        self.assertNotIn('volume', editor.keys)
        editor.reset()
        self.assertEqual(editor.choices, baseline)
        editor.search.setText('不存在')
        self.assertFalse(editor.keys)
        self.assertFalse(self.lab.library.active.exists())

    def test_bewly_pair_layout(self):
        g = self.gallery
        self.lab.resize(1340, 826)
        g.show_scene('bw-s18')
        self.flush()
        self.assertEqual(g.split.orientation(), Qt.Horizontal)
        for area in (g.stage, g.comparison):
            self.assertEqual(area.horizontalScrollBar().maximum(), 0)
        g.show_scene('bw-s31')
        self.flush()
        self.assertEqual(g.split.orientation(), Qt.Vertical)
        self.assertIn('下方', g.legend.text())
        for area in (g.stage, g.comparison):
            self.assertEqual(area.horizontalScrollBar().maximum(), 0)
        self.lab.resize(1600, 900)
        self.flush()
        self.assertEqual(g.split.orientation(), Qt.Horizontal)
        self.assertIn('右侧', g.legend.text())
        g.show_scene('bw-tabs-image')
        self.assertNotIn(g.compare.currentData(), ('bw-tabs-image', None))
        self.assertIn('BC-001', g.location.text())
        for key in ('bw-s42', 'bw-s89'):
            g.show_scene(key)
            self.assertEqual(g.compare.currentData(), 'update-progress')
            self.assertIn('仅展示进度', g.legend.text())
            self.assertFalse(g.comparison.widget().property('readOnlySample'))

    def test_bewly_hot_badge_aspect(self):
        from dev.control_library.bewly_search import Result

        self.app.setActiveWindow(self.lab)
        for n in (18, 59):
            self.gallery.show_scene(f'bw-s{n}')
            self.flush()
            panel = self.gallery.stage.widget()
            if n == 18:
                panel.edit.setFocus()
                self.flush()
                panel.popup.animation.setCurrentTime(panel.popup.animation.duration())
            rows = [r for r in panel.findChildren(Result) if r.kind == 'hot']
            self.assertEqual(len(rows), 10)
            for rank, width, height in ((0, 16, 16), (3, 24, 16*24/28)):
                image = rows[rank].grab().toImage()
                dpr = image.devicePixelRatio()
                marked = []
                for x in range(image.width()-round(35*dpr), image.width()):
                    for y in range(image.height()):
                        color = image.pixelColor(x, y)
                        if color.red()-color.green() > 80:
                            marked.append((x, y))
                self.assertTrue(marked)
                xs, ys = zip(*marked)
                self.assertAlmostEqual(max(xs)-min(xs)+1, width*dpr, delta=1)
                self.assertAlmostEqual(max(ys)-min(ys)+1, height*dpr, delta=1)
                self.assertAlmostEqual((min(ys)+max(ys)+1)/2, image.height()/2, delta=1)

    def test_bewly_field_colors(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QColor, QPalette
        from PySide6.QtTest import QTest

        self.app.setActiveWindow(self.lab)
        for light in (False, True):
            if self.lab.light != light:
                self.lab.theme_button.click()
            for n in (16, 17, 18, 19, 35, 58):
                with self.subTest(light=light, field=n):
                    self.gallery.show_scene(f'bw-s{n:02}')
                    self.flush()
                    sample = self.gallery.stage.widget()
                    if n == 35:
                        sample = sample.search
                    field = sample if n == 16 else sample.title if n == 58 else sample.edit
                    self.assertFalse(field.text())
                    if n == 16:
                        self.assertEqual(field.size().toTuple(), (284, 38))
                    if n not in (18, 35):
                        self.assertTrue(field.placeholderText())
                        self.assertEqual(field.palette().color(QPalette.PlaceholderText), QColor('#9ca3af'))
                    self.assertEqual(field.palette().color(QPalette.HighlightedText),
                                     QColor('#15181e' if light else '#f1f2f4'))
                    field.setFocus()
                    field.setText('示例文本')
                    QTest.keyClick(field, Qt.Key_A, Qt.ControlModifier)
                    self.flush()
                    self.assertEqual(field.selectedText(), '示例文本')
                    image = field.grab().toImage()
                    scale = image.devicePixelRatio()
                    left = round((field.textMargins().left()+2)*scale)
                    width = round(48*scale)
                    def selected(x, y):
                        pixel = image.pixelColor(x, y)
                        return pixel.blue()-pixel.red() > 30
                    coverage = sum(sum(selected(x, y) for x in range(left, left+width)) > width/3
                                   for y in range(image.height()))
                    line = {16: 34, 17: 24, 58: 28}.get(n, 20)
                    self.assertAlmostEqual(coverage, line*scale, delta=2)
                    QTest.keyClick(field, Qt.Key_Left, Qt.ShiftModifier)
                    self.assertEqual(field.selectedText(), '示例文')
                    QTest.keyClick(field, Qt.Key_Right)
                    self.assertEqual(field.cursorPosition(), 3)
                    QTest.keyClick(field, Qt.Key_Home, Qt.ShiftModifier)
                    self.assertEqual(field.selectedText(), '示例文')
                    field.setSelection(1, 2)
                    QTest.keyClick(field, Qt.Key_Left)
                    self.assertEqual(field.cursorPosition(), 1)
                    long_text = '首'+'示例文字'*16+'末'
                    field.setText(long_text)
                    start = QPoint(field.textMargins().left()+2, field.height()//2)
                    QTest.keyClick(field, Qt.Key_Home)
                    QTest.keyClick(field, Qt.Key_A, Qt.ControlModifier)
                    self.flush()
                    self.assertEqual(field.selectedText(), long_text)
                    self.assertEqual(field.cursorPositionAt(start), 0)
                    QTest.keyClick(field, Qt.Key_Left, Qt.ShiftModifier)
                    self.assertEqual(field.selectedText(), long_text[:-1])
                    QTest.keyClick(field, Qt.Key_End)
                    QTest.keyClick(field, Qt.Key_A, Qt.ControlModifier)
                    self.flush()
                    self.assertGreater(field.cursorPositionAt(start), 0)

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
            w.hover.setCurrentTime(w.hover.duration())
            image = w.grab().toImage()
            dpr = image.devicePixelRatio()
            x = image.width()//2
            inset = image.pixelColor(x, int((w.bar.top()+3.25)*dpr))
            inside = image.pixelColor(x, int((w.bar.top()+10)*dpr))
            if light:
                self.assertGreater(inside.red()-inset.red(), 8)
            else:
                self.assertGreater(inset.blue()-inside.blue(), 4)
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
                self.assertTrue(w.outgoing.smooth and w.popup.smooth)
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
            self.assertTrue(w.edit.hasFocus())
            QTest.keyClick(w.edit, Qt.Key_Escape)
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
                        self.assertEqual(w.popup.animation.duration(), 183)
                    QTest.qWait(370)
                    self.assertEqual(w.loading.state(), w.loading.State.Stopped)
                self.assertEqual(len(w.items), count)
                self.assertEqual(w.scroll.width(), int(w.bar.width()))
                self.assertTrue(all(not b.isHidden() for b, _ in w.items))
                if key == 'bw-s17':
                    self.assertEqual(w.scroll.height(), 418)
                    self.assertEqual(w.edit.textMargins().bottom(), 1)
                    header = w.grab().toImage()
                    y = int(59.5*header.devicePixelRatio())
                    self.assertNotEqual(header.pixelColor(3, y), header.pixelColor(3, y-5))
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
                    self.assertEqual(w.scroll.height(), 50)
                    self.assertEqual(w.items[0][0].height(), 40)
                    w.edit.setText('https://space.bilibili.com/10321/?from=sample')
                    QTest.qWait(370)
                    self.assertEqual([title for _, title in w.items], ['云间漫游'])
                    self.assertEqual(w.scroll.height(), 50)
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

    def test_bewly_home_search_shortcuts(self):
        from PySide6.QtTest import QTest

        self.app.setActiveWindow(self.lab)
        g = self.gallery
        for key in ('bw-s18', 'bw-s35'):
            with self.subTest(scene=key):
                g.show_scene(key)
                self.flush()
                sample = g.stage.widget()
                search = sample if key == 'bw-s18' else sample.search
                g.search.setFocus()
                QTest.keyClicks(g.search, '/')
                self.assertEqual(g.search.text(), '/')
                self.assertTrue(g.search.hasFocus())
                g.search.clear()
                g.listing.setFocus()
                QTest.keyClicks(g.listing, '/')
                self.assertTrue(search.edit.hasFocus())
                self.assertTrue(search.popup.open)
                QTest.keyClicks(search.edit, '/')
                self.assertEqual(search.edit.text(), '/')
                search.edit.setText('   ')
                QTest.keyClick(search.edit, Qt.Key_Return)
                self.assertFalse(search.popup.open)
                self.assertTrue(search.clear_button.isVisible())
                self.assertFalse(search.items or search.debounce.isActive())
                search.edit.setText('  晴空  ')
                QTest.keyClick(search.edit, Qt.Key_Return, Qt.ShiftModifier)
                self.assertFalse(search.selected)
                QTest.keyClick(search.edit, Qt.Key_Return)
                self.assertEqual(search.selected, '晴空')
                self.assertEqual(search.history[0], '晴空')
                self.assertEqual(search.edit.text(), '晴空')
                self.assertTrue(search.edit.hasFocus())
                QTest.keyClicks(search.edit, 'x')
                self.assertEqual(search.edit.text(), '晴空x')
                self.assertFalse(search.popup.open or search.debounce.isActive())
                self.assertTrue(search.clear_button.isHidden())
                QTest.keyClick(search.edit, Qt.Key_Escape)
                self.assertFalse(search.edit.hasFocus())
                QTest.keyClicks(self.lab, '/')
                self.assertTrue(search.edit.hasFocus())
                self.assertTrue(search.debounce.isActive())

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
        # The 288 px rail contains three equal columns between 4 px gaps and insets.
        self.assertAlmostEqual(segment.indicator.width(), 272/3)
        track = segment.grab().toImage()
        x = track.width()//2
        y = round((segment.height()-6)*track.devicePixelRatio())
        self.assertGreater(track.pixelColor(x, y).alpha(), track.pixelColor(x, track.height()-1).alpha())
        segment.group.button(1).click()
        if motion.enabled():
            segment.slide.setCurrentTime(155)
            self.assertGreater(segment.indicator.width(), segment.end.width())
        g.slide.setChecked(False)
        self.assertEqual(segment.indicator, segment.end)
        self.assertAlmostEqual(segment.indicator.center().x(), segment.width()/2)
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
        self.assertEqual(trigger.focusPolicy(), Qt.NoFocus)
        pos = trigger.rect().center()
        QCoreApplication.sendEvent(trigger, QEnterEvent(pos, pos, trigger.mapToGlobal(pos)))
        self.assertEqual(trigger.hover.endValue(), 0)
        QTest.mouseClick(dropdown, Qt.LeftButton, pos=QPoint(1, 1))
        self.assertFalse(dropdown.effect.open)
        trigger.click()
        option = dropdown.panel.layout().itemAt(0).widget().layout().itemAt(1).widget()
        self.assertEqual(option.focusPolicy(), Qt.NoFocus)
        self.assertEqual(option.hover.duration(), 200 if motion.enabled() else 0)
        option.click()
        self.assertEqual(dropdown.trigger.text(), '最多播放')
        self.assertFalse(dropdown.trigger.isChecked())

        field = sample(16)
        self.assertEqual(field.height(), 38)
        self.app.setActiveWindow(self.lab)
        field.setFocus(Qt.TabFocusReason)
        self.assertIs(self.app.focusWidget(), field)
        field.focus.setCurrentTime(field.focus.duration())
        self.assertEqual(field.focus.currentValue(), 1.)
        field.setText('搜索房间')
        QTest.keyClick(field, Qt.Key_Home)
        self.assertEqual(field.cursorPosition(), 0)
        QTest.keyClick(field, Qt.Key_End)
        QTest.keyClick(field, Qt.Key_Backspace)
        QTest.keyClick(field, Qt.Key_Return)
        self.assertEqual(field.text(), '搜索房')
        occupied = field.grab().toImage()
        field.clearFocus()
        field.focus.setCurrentTime(field.focus.duration())
        self.assertEqual(field.focus.currentValue(), 0.)
        self.assertNotEqual(field.grab().toImage(), occupied)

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
        self.assertAlmostEqual(edit.x()-key.x()-key.field_rect().right(), 8, delta=.5)
        next(w for w in row.findChildren(Tool) if w.accessibleName() == '恢复默认').click()
        self.assertEqual(key.keySequence(), QKeySequence('R'))
        self.assertEqual(key.field_rect().width(), 60)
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
        self.assertEqual(editor.picker.size().toTuple(), (320, 76))
        self.assertFalse(editor.buttons)
        QTest.qWait(320)
        self.assertEqual(editor.picker.size().toTuple(), (320, 158))
        QTest.keyClick(editor.area, Qt.Key_Down)
        QTest.keyClick(editor.area, Qt.Key_Return)
        self.assertEqual(editor.area.toPlainText().strip(), '@林间小川')
        self.assertTrue(editor.post.isEnabled())
        QTest.keyClick(editor.area, Qt.Key_Return, Qt.ControlModifier)
        self.assertFalse(editor.area.toPlainText())

    def test_bewly_segment_keyboard_and_selection(self):
        from PySide6.QtTest import QTest

        self.app.setActiveWindow(self.lab)
        self.gallery.show_scene('bw-s13')
        self.flush()
        rail = self.gallery.stage.widget()
        first, middle, last = (rail.group.button(i) for i in range(3))
        first.setFocus(Qt.TabFocusReason)
        QTest.keyClick(first, Qt.Key_Right)
        self.assertIs(self.app.focusWidget(), first)
        self.assertTrue(first.isChecked())

        def middle_tint():
            image = rail.grab().toImage()
            rect = rail.option_rect(1)
            dpr = image.devicePixelRatio()
            ink = image.pixelColor(round((rect.x()+12)*dpr), round(rect.center().y()*dpr))
            return ink.blue()-ink.red()

        idle = middle_tint()
        QTest.keyClick(first, Qt.Key_Tab)
        self.assertIs(self.app.focusWidget(), middle)
        self.assertTrue(first.isChecked())
        self.assertEqual(middle.focus_fill.endValue(), 1.)
        middle.focus_fill.setCurrentTime(middle.focus_fill.duration())
        self.assertGreater(middle_tint(), idle+20)
        QTest.keyClick(middle, Qt.Key_Space)
        self.assertTrue(middle.isChecked())
        self.assertTrue(middle.keyboard_focus)
        self.assertEqual(middle.focus_fill.endValue(), 0.)
        QTest.keyClick(middle, Qt.Key_Tab)
        QTest.keyClick(last, Qt.Key_Return)
        self.assertTrue(last.isChecked())
        QTest.keyClick(last, Qt.Key_Tab, Qt.ShiftModifier)
        self.assertIs(self.app.focusWidget(), middle)
        QTest.keyClick(middle, Qt.Key_Tab, Qt.ShiftModifier)
        self.assertIs(self.app.focusWidget(), first)
        QTest.mouseClick(first, Qt.LeftButton)
        self.assertTrue(first.isChecked())
        self.assertFalse(first.keyboard_focus)

    def test_bewly_filter_and_shortcut_focus(self):
        from PySide6.QtTest import QTest
        from dev.control_library.bewly_buttons import Tool
        from dev.control_library.bewly_surfaces import Shortcut, Switch

        self.app.setActiveWindow(self.lab)
        self.gallery.show_scene('bw-s14')
        self.flush()
        rail = self.gallery.stage.widget()
        first, middle, last = rail.group.buttons()
        first.setFocus(Qt.TabFocusReason)
        QTest.keyClick(first, Qt.Key_Tab)
        self.assertIs(self.app.focusWidget(), middle)
        QTest.keyClick(middle, Qt.Key_Right)
        self.assertIs(self.app.focusWidget(), middle)
        self.assertIs(rail.group.checkedButton(), first)
        self.assertTrue(middle.graphicsEffect().keyboard)
        QTest.keyPress(middle, Qt.Key_Space)
        self.assertTrue(first.isChecked())
        QTest.keyRelease(middle, Qt.Key_Space)
        self.assertTrue(middle.isChecked())
        QTest.keyClick(middle, Qt.Key_Tab)
        QTest.keyClick(last, Qt.Key_Return)
        self.assertTrue(last.isChecked())
        self.assertTrue(rail.rect().contains(last.geometry().adjusted(-4, -4, 4, 4)))
        QTest.keyClick(last, Qt.Key_Tab, Qt.ShiftModifier)
        self.assertIs(self.app.focusWidget(), middle)
        QTest.mouseClick(middle, Qt.LeftButton)
        self.assertFalse(middle.graphicsEffect().keyboard)

        self.gallery.show_scene('bw-s26')
        self.flush()
        row = self.gallery.stage.widget()
        edit, reset = row.findChildren(Tool)
        key, switch = row.findChild(Shortcut), row.findChild(Switch)
        edit.setFocus(Qt.TabFocusReason)
        self.assertTrue(edit.graphicsEffect().keyboard)
        QTest.keyClick(edit, Qt.Key_Tab)
        self.assertTrue(reset.hasFocus() and reset.graphicsEffect().keyboard)
        QTest.keyClick(reset, Qt.Key_Tab)
        self.assertTrue(switch.hasFocus())
        QTest.keyClick(switch, Qt.Key_Space)
        self.assertFalse(switch.isChecked())
        QTest.keyClick(switch, Qt.Key_Tab, Qt.ShiftModifier)
        QTest.keyClick(reset, Qt.Key_Tab, Qt.ShiftModifier)
        QTest.keyClick(edit, Qt.Key_Return)
        self.assertTrue(key.hasFocus() and key.keyboard_focus)
        QTest.keyClick(key, Qt.Key_A)
        self.assertEqual(key.display_text(), 'A')
        self.assertFalse(switch.isChecked())
        QTest.mouseClick(reset, Qt.LeftButton)
        self.assertEqual(key.display_text(), 'R')
        self.assertTrue(switch.isChecked())
        QTest.mouseClick(edit, Qt.LeftButton)
        self.assertTrue(key.hasFocus())
        self.assertFalse(key.keyboard_focus)

    def test_bewly_shortcut_release_and_cancel(self):
        from PySide6.QtGui import QKeySequence
        from PySide6.QtTest import QTest
        from dev.control_library.bewly_buttons import Tool
        from dev.control_library.bewly_surfaces import Shortcut

        self.app.setActiveWindow(self.lab)
        self.gallery.show_scene('bw-s26')
        self.flush()
        row = self.gallery.stage.widget()
        edit = next(w for w in row.findChildren(Tool) if w.accessibleName() == '修改快捷键')
        key = row.findChild(Shortcut)
        saved = QKeySequence('Ctrl+Shift+K')
        edit.click()
        QTest.keyClick(key, Qt.Key_K, Qt.ControlModifier | Qt.ShiftModifier)
        for code in (Qt.Key_Escape, Qt.Key_Backspace):
            edit.click()
            QTest.keyPress(key, code)
            self.assertTrue(key.isEnabled())
            self.assertTrue(key.hasFocus())
            self.assertTrue(key.keyboard_focus)
            self.assertEqual(key.field_rect().width(), 120)
            QTest.keyRelease(key, code)
            self.assertFalse(key.isEnabled())
            self.assertEqual(key.keySequence(), saved)
        edit.click()
        QTest.keyPress(key, Qt.Key_J, Qt.ControlModifier)
        self.assertTrue(key.isEnabled())
        self.assertEqual(key.keySequence(), QKeySequence('Ctrl+J'))
        key.clearFocus()
        self.assertFalse(key.isEnabled())
        self.assertEqual(key.keySequence(), saved)
        edit.click()
        QTest.mouseClick(edit, Qt.LeftButton)
        self.assertFalse(key.isEnabled())
        self.assertEqual(key.keySequence(), saved)
        edit.click()
        QTest.keyClick(key, Qt.Key_Backspace, Qt.ControlModifier)
        self.assertEqual(key.keySequence(), QKeySequence('Ctrl+Backspace'))
        edit.click()
        QTest.keyClick(key, Qt.Key_G)
        self.assertTrue(key.isEnabled())
        self.assertTrue(key.keySequence().isEmpty())
        self.assertIs(self.app.focusWidget(), key)
        edit.setAttribute(Qt.WA_UnderMouse, False)
        cancel = edit.grab().toImage()
        edge = cancel.pixelColor(cancel.width()//2, 1)
        self.assertLess(edge.blue()-edge.red(), 30)
        QTest.keyClick(key, Qt.Key_Right)
        self.assertEqual(key.display_text(), '→')
        edit.click()
        QTest.keyClick(key, Qt.Key_Tab)
        self.assertEqual(key.display_text(), 'Tab')
        self.assertFalse(key.isEnabled())

    def test_bewly_editor_selection(self):
        from PySide6.QtGui import QColor, QInputMethodEvent, QPalette
        from PySide6.QtTest import QTest

        self.app.setActiveWindow(self.lab)
        for light in (False, True):
            if self.lab.light != light:
                self.lab.theme_button.click()
            for n in (28, 29, 30, 72):
                with self.subTest(light=light, editor=n):
                    self.gallery.show_scene(f'bw-s{n}')
                    self.flush()
                    field = self.gallery.stage.widget().area
                    field.setFocus()
                    field.selectAll()
                    entry = QInputMethodEvent()
                    entry.setCommitString('多行输入示例')
                    self.app.sendEvent(field, entry)
                    QTest.keyClick(field, Qt.Key_A, Qt.ControlModifier)
                    self.flush()
                    self.assertEqual(field.textCursor().selectedText(), '多行输入示例')
                    if n == 28:
                        self.assertEqual(field.currentFont().pixelSize(), 15)
                        self.assertIn('Consolas', field.currentFont().families())
                    self.assertEqual(field.palette().color(QPalette.HighlightedText),
                                     QColor('#15181e' if light else '#f1f2f4'))

                    def selection_height():
                        image = field.parentWidget().grab(field.geometry()).toImage()
                        scale = image.devicePixelRatio()
                        rows = 0
                        for y in range(round(36*scale)):
                            pixels = [image.pixelColor(x, y) for x in range(round(10*scale), round(88*scale))]
                            if sum(p.blue()-p.red() > 40 for p in pixels) > len(pixels)/3:
                                rows += 1
                        return rows/scale

                    line = 21 if n == 28 else 24
                    self.assertAlmostEqual(selection_height(), line, delta=1.5)
                    field.clearFocus()
                    self.flush()
                    self.assertAlmostEqual(selection_height(), 0 if n == 28 else line, delta=1.5)
                    field.setFocus()
                    self.flush()
                    self.assertEqual(field.textCursor().selectedText(), '多行输入示例')
                    self.assertAlmostEqual(selection_height(), line, delta=1.5)

                    text = '一行文字示例\n'*(26 if n == 28 else 14)+'最后一行'
                    entry = QInputMethodEvent()
                    entry.setCommitString(text)
                    self.app.sendEvent(field, entry)
                    self.flush()
                    bar = field.verticalScrollBar()
                    self.assertTrue(bar.isVisible())
                    self.assertEqual(bar.width(), 15)
                    self.assertAlmostEqual(bar.maximum(), 84 if n == 28 else 120, delta=1)
                    QTest.keyClick(field, Qt.Key_Home, Qt.ControlModifier)
                    self.assertAlmostEqual(bar.value(), 9 if n == 28 else 2, delta=1)
                    QTest.keyClick(field, Qt.Key_End, Qt.ControlModifier | Qt.ShiftModifier)
                    self.assertEqual(field.textCursor().selectedText().replace('\u2029', '\n'), text)
                    self.assertAlmostEqual(bar.value(), 75 if n == 28 else 117, delta=1)
                    bar.setValue(0)
                    self.assertEqual(bar.value(), 0)
                    bar.setValue(bar.maximum())
                    self.assertEqual(bar.value(), bar.maximum())

    def test_bewly_code_editor_resize(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest

        self.app.setActiveWindow(self.lab)
        self.gallery.show_scene('bw-s28')
        self.flush()
        editor = self.gallery.stage.widget()
        self.assertEqual((editor.width()-8, editor.height()-8), (360, 500))
        field = editor.area
        self.assertFalse(field.acceptRichText())
        self.assertTrue(field.tabChangesFocus())
        field.clearFocus()
        unfocused = editor.grab().toImage()
        field.setFocus(Qt.TabFocusReason)
        self.assertTrue(field.hasFocus())
        self.assertNotEqual(editor.grab().toImage().pixelColor(90, 1), unfocused.pixelColor(90, 1))
        field.selectAll()
        field.insertPlainText('A01 例子\n第二行\n第三行')
        self.assertEqual(field.document().blockCount(), 3)
        window = self.lab.size()
        for dx, dy, expected in ((42, 20, 520), (-24, -100, 420), (0, -510, 17), (0, 100, 117)):
            grip = editor.grip
            start = grip.rect().center()
            QTest.mousePress(grip, Qt.LeftButton, pos=start)
            QTest.mouseMove(grip, start+QPoint(dx, dy))
            QTest.mouseRelease(grip, Qt.LeftButton, pos=start)
            self.flush()
            self.assertEqual((editor.width()-8, editor.height()-8), (360, expected))
            self.assertEqual(self.lab.size(), window)
            self.assertEqual(field.toPlainText(), 'A01 例子\n第二行\n第三行')
        QTest.mouseMove(editor.grip, QPoint(6, 7))
        self.assertEqual(editor.height()-8, 117)

    def test_bewly_slider_press_drag_and_focus(self):
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QLabel
        from dev.control_library.bewly_surfaces import Amount, Slider

        self.app.setActiveWindow(self.lab)
        self.gallery.show_scene('bw-s25')
        self.flush()
        row = self.gallery.stage.widget()
        slider = row.findChild(Slider)
        amount = row.findChild(Amount)
        end = QPoint(slider.margin+round(slider.track_width*.73), slider.height()//2)
        QTest.mouseClick(slider, Qt.LeftButton, pos=QPoint(195, 24))
        self.assertEqual(slider.value(), 48)
        QTest.mousePress(slider, Qt.LeftButton, pos=slider.rect().center())
        try:
            self.assertEqual(slider.value(), 48)
            self.assertEqual(slider.ring.endValue(), 1.)
            QTest.mouseMove(slider, end)
            self.assertEqual(amount.value(), 75)
        finally:
            QTest.mouseRelease(slider, Qt.LeftButton, pos=end)
        self.assertFalse(slider.isSliderDown())
        QTest.mouseClick(slider, Qt.LeftButton, pos=QPoint(slider.margin+1, end.y()))
        self.assertEqual(amount.value(), 0)
        before = slider.grab().toImage()
        QTest.keyClick(slider, Qt.Key_Home)
        self.assertTrue(slider.keyboard_focus)
        self.assertNotEqual(before, slider.grab().toImage())
        self.assertEqual(slider.margin, 4)
        self.gallery.show_scene('bw-s24')
        self.flush()
        slider = self.gallery.stage.widget().findChild(Slider)
        QTest.mouseClick(slider, Qt.LeftButton, pos=QPoint(107, 24))
        self.assertEqual(slider.value(), 40)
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
        self.assertEqual(slider.thumb_x()-slider.margin, 50.375)
        self.assertTrue(slider.on_thumb(QPointF(slider.margin+57.875, 14)))
        self.assertFalse(slider.on_thumb(QPointF(slider.margin+58.05, 14)))
        self.assertTrue(all(label.contentsMargins().top() == 1 for label in captions))
        for key, expected in ((Qt.Key_PageUp, 50), (Qt.Key_PageDown, 45), (Qt.Key_Home, 30),
                              (Qt.Key_Up, 35), (Qt.Key_End, 70), (Qt.Key_Left, 65)):
            QTest.keyClick(slider, key)
            self.assertEqual(slider.value(), expected)
        center = slider.rect().center()
        QTest.mouseClick(slider, Qt.LeftButton, pos=center)
        self.assertEqual(slider.value(), 50)
        self.assertTrue(slider.keyboard_focus)
        wheel = QWheelEvent(QPointF(center), QPointF(slider.mapToGlobal(center)), QPoint(), QPoint(0, -120),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        self.app.sendEvent(slider, wheel)
        self.assertEqual(slider.value(), 50)
        slider.clearFocus()
        self.assertFalse(slider.keyboard_focus)

    def test_bewly_filter_popup_keyboard_and_tooltip(self):
        from PySide6.QtCore import QPoint, QSize
        from PySide6.QtGui import QEnterEvent
        from PySide6.QtTest import QTest
        from ddm import motion

        self.app.setActiveWindow(self.lab)
        for code, key in (('52', Qt.Key_Space), ('05', Qt.Key_Return)):
            self.gallery.show_scene('bw-s'+code)
            self.flush()
            panel = self.gallery.stage.widget()
            panel.close_panel()
            animation = panel.effect.animation
            animation.setCurrentTime(animation.duration())
            trigger = panel.trigger
            self.assertEqual(trigger.size(), QSize(26, 26))
            origin = trigger.pos()
            self.assertIsNot(panel.childAt(origin+QPoint(-2, 13)), trigger)
            self.assertIsNot(panel.childAt(origin+QPoint(1, 1)), trigger)
            self.assertIs(panel.childAt(origin+QPoint(1, 13)), trigger)
            QTest.mouseClick(panel, Qt.LeftButton, pos=origin+QPoint(-2, 13))
            self.assertFalse(panel.effect.open)
            # The shadow and 4px padding are painted outside the actual button.
            image = panel.parentWidget().grab(panel.geometry()).toImage()

            def shade(p):
                return image.pixelColor(p*image.devicePixelRatio()).lightness()

            self.assertLess(shade(origin+QPoint(13, 32)), shade(origin+QPoint(13, -9)))
            QTest.mouseClick(trigger, Qt.LeftButton)
            self.assertTrue(panel.effect.open)
            QTest.keyClick(trigger, Qt.Key_Escape)
            self.assertFalse(panel.effect.open)
            self.assertTrue(trigger.keyboard_focus)
            trigger.setFocus(Qt.TabFocusReason)
            QTest.keyClick(trigger, key)
            self.assertTrue(panel.effect.open)
            animation.setCurrentTime(animation.duration())
            QTest.keyClick(trigger, Qt.Key_Tab)
            switch = trigger.filter_switch
            self.assertIs(self.app.focusWidget(), switch)
            QTest.keyPress(switch, Qt.Key_Space)
            self.assertFalse(switch.isChecked())
            QTest.keyRelease(switch, Qt.Key_Space)
            self.assertTrue(switch.isChecked())
            QTest.keyClick(switch, Qt.Key_Escape)
            self.assertFalse(panel.effect.open)
            self.assertIs(self.app.focusWidget(), trigger)
            self.assertTrue(trigger.keyboard_focus)
            self.assertTrue(switch.isChecked())
            QTest.mouseClick(trigger, Qt.LeftButton)
            self.assertFalse(trigger.keyboard_focus)

        self.gallery.show_scene('bw-s46')
        self.flush()
        tooltip = self.gallery.stage.widget()
        tooltip.trigger.setFocus(Qt.TabFocusReason)
        self.assertTrue(tooltip.trigger.graphicsEffect().keyboard)
        self.assertFalse(tooltip.effect.open)
        QTest.mouseClick(tooltip.trigger, Qt.LeftButton)
        self.assertFalse(tooltip.trigger.graphicsEffect().keyboard)
        point = tooltip.trigger.rect().center()
        QCoreApplication.sendEvent(tooltip.trigger, QEnterEvent(point, point, tooltip.trigger.mapToGlobal(point)))
        fade = tooltip.effect.animation
        self.assertEqual(fade.duration(), 300 if motion.enabled() else 0)
        fade.setCurrentTime(fade.duration())
        self.assertTrue(tooltip.tip.isVisible())
        self.assertEqual(tooltip.tip.x()+tooltip.tip.box.center().x(), tooltip.width()/2)
        self.assertEqual(tooltip.trigger.y()-tooltip.tip.y()-tooltip.tip.box.bottom(), 6.5)
        QCoreApplication.sendEvent(tooltip.trigger, QEvent(QEvent.Leave))
        self.assertFalse(tooltip.effect.open)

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
        self.assertTrue(panel.effect.smooth)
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
        from PySide6.QtCore import QPoint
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
            self.assertEqual(w.effect.origin, (0., 0.))
            self.assertEqual(len(w.buttons), 9)
            self.assertTrue(all(b.height() == 32 for b in w.buttons))
            w.effect.animation.setCurrentTime(w.effect.animation.duration())
            bottom = w.picker.geometry().bottom()+4
            self.assertLess(bottom, w.height())

            def has_shadow():
                image = w.grab().toImage()
                scale = image.devicePixelRatio()
                y = round(bottom*scale)
                return image.pixelColor(round(160*scale), y) != image.pixelColor(round(400*scale), y)

            self.assertTrue(has_shadow())
            w.buttons[1].click()
            self.assertEqual(w.area.toPlainText(), '日落[点赞]')
            self.assertTrue(w.effect.open)
            QTest.keyClick(w.area, Qt.Key_Escape)
            self.assertFalse(w.effect.open)
            w.effect.animation.setCurrentTime(w.effect.animation.duration())
            self.assertFalse(has_shadow())
            w.actions['提及'].click()
            self.assertEqual(w.picker.x(), 40)
            self.assertEqual(w.picker.height(), 76)
            self.assertEqual(w.pending.duration(), 250)
            w.pending.setCurrentTime(249)
            self.assertFalse(w.buttons)
            w.focus.setCurrentTime(w.focus.duration())
            w.effect.animation.setCurrentTime(w.effect.animation.duration())
            image = w.grab().toImage()
            scale = image.devicePixelRatio()
            # The focus stroke is blurred behind the popup, sharp on either side.
            y = round((w.base_height-1)*scale)
            inside = image.pixelColor(round(180*scale), y)
            outside = image.pixelColor(round(395*scale), y)
            self.assertLess(inside.blue()-inside.red(), 22)
            self.assertGreater(outside.blue()-outside.red(), 30)
            w.pending.setCurrentTime(250)
            self.assertEqual(len(w.buttons), 4)
            option = w.buttons[0]
            self.assertEqual(option.size().toTuple(), (287, 32))
            self.assertEqual(option.press.easingCurve(), option.hover.easingCurve())
            before = option.grab().toImage()
            QTest.mousePress(option, Qt.LeftButton)
            option.press.setCurrentTime(option.press.duration())
            after = option.grab().toImage()
            self.assertNotEqual(before.pixelColor(before.rect().center()), after.pixelColor(after.rect().center()))
            QTest.mouseRelease(option, Qt.LeftButton, pos=QPoint(-5, -5))
            self.assertTrue(w.effect.open)
            QTest.keyClick(w.area, Qt.Key_Down)
            QTest.keyClick(w.area, Qt.Key_Return)
            self.assertEqual(w.area.toPlainText(), '日落[点赞] @林间小川 ')
            self.assertFalse(w.effect.open)
            w.actions['话题'].click()
            self.assertEqual(w.picker.x(), 66)
            self.assertEqual(w.picker.height(), 76)
            w.pending.setCurrentTime(250)
            self.assertEqual(w.picker.height(), 122)
            w.buttons[2].click()
            self.assertEqual(w.area.toPlainText(), '日落[点赞] @林间小川 #旅行# ')
            self.assertEqual(w.area.mapToGlobal(w.area.rect().topLeft()), top)
            w.area.insertPlainText('@云')
            self.assertFalse(w.buttons)
            w.pending.setCurrentTime(250)
            self.assertEqual(len(w.buttons), 2)
            w.area.insertPlainText('海')
            self.assertFalse(w.buttons)
            w.pending.setCurrentTime(120)
            w.area.insertPlainText('风')
            self.assertEqual(w.pending.currentTime(), 0)
            w.pending.setCurrentTime(250)
            self.assertTrue(w.caption.isVisible())
            self.assertEqual(w.caption.text(), '暂无结果')
            w.area.insertPlainText('景')
            self.assertTrue(w.loading.isVisible())
            QTest.keyClick(w.area, Qt.Key_Escape)
            self.assertFalse(w.effect.open)
            self.assertEqual(w.pending.state(), w.pending.State.Stopped)
            self.assertFalse(w.buttons)

    def test_bewly_comment_toolbar(self):
        from PySide6.QtTest import QTest
        from ddm import motion

        self.app.setActiveWindow(self.lab)
        self.gallery.show_scene('bw-s30')
        self.flush()
        w = self.gallery.stage.widget()
        w.area.setFocus()
        QTest.mouseClick(w.sync, Qt.LeftButton)
        self.assertTrue(w.sync.isChecked())
        self.assertTrue(w.area.hasFocus())
        self.assertEqual(w.sync.choice.duration(), 150 if motion.enabled() else 0)
        self.assertEqual(w.sync.hover.duration(), 200 if motion.enabled() else 0)
        if motion.enabled():
            # At 50ms the dark track interpolates in Oklab. Its thumb has cleared the left end.
            w.sync.choice.setCurrentTime(50)
            frame = w.sync.grab().toImage()
            scale = frame.devicePixelRatio()
            pixel = frame.pixelColor(round(16*scale), round(13*scale))
            for channel, reference in zip(pixel.getRgb()[:3], (53, 137, 175)):
                self.assertAlmostEqual(channel, reference, delta=2)
            w.sync.choice.setCurrentTime(w.sync.choice.duration())
        item = w.pictures[0]
        for target in (item, item.remove, *w.actions.values(), w.add, w.sync, w.post):
            QTest.keyClick(self.app.focusWidget(), Qt.Key_Tab)
            self.assertIs(self.app.focusWidget(), target)
        QTest.keyClick(w.post, Qt.Key_Tab, Qt.ShiftModifier)
        self.assertIs(self.app.focusWidget(), w.sync)
        QTest.keyClick(w.sync, Qt.Key_Return)
        self.assertFalse(w.sync.isChecked())
        QTest.keyClick(w.sync, Qt.Key_Space)
        self.assertTrue(w.sync.isChecked())
        for _ in range(9):
            w.add.click()
        self.assertEqual(len(w.pictures), 9)
        self.assertFalse(w.add.isEnabled())
        self.assertTrue(w.area.hasFocus())
        self.assertEqual(w.pictures[6].y()-item.y(), 76)
        item.remove.click()
        self.assertEqual(len(w.pictures), 8)
        self.assertTrue(w.add.isEnabled())
        w.area.insertPlainText('夏天')
        QTest.keyClick(w.area, Qt.Key_Return, Qt.ControlModifier)
        self.assertFalse(w.sync.isChecked())
        self.assertFalse(w.pictures)
        self.assertFalse(w.area.toPlainText())
        self.assertFalse(w.post.isEnabled())

    def test_bewly_editor_size_and_counter(self):
        from PySide6.QtGui import QInputMethodEvent

        for n, limit, minimum in ((29, 500, 64), (72, 1000, 48), (30, 1000, 48)):
            self.gallery.show_scene(f'bw-s{n}')
            self.flush()
            w = self.gallery.stage.widget()
            w.area.setFocus()
            for text, height, count in (('风景', minimum, ''), ('风景\n小屋\n镜头\n日落', 96, ''),
                                        ('湖'*(limit-101), 240, ''), ('湖'*(limit-100), 240, '100'),
                                        ('湖'*(limit-2)+'🎨', 240, '0'), ('湖'*(limit+1), 240, '-1')):
                w.area.selectAll()
                entry = QInputMethodEvent()
                entry.setCommitString(text)
                self.app.sendEvent(w.area, entry)
                self.flush()
                self.assertEqual(w.area.height(), height)
                self.assertTrue(w.area.viewport().rect().intersects(w.area.cursorRect()))
                self.assertEqual(w.counter.isHidden(), not count)
                if count:
                    self.assertEqual(w.counter.text(), count)
                if w.comment:
                    self.assertEqual(w.post.isEnabled(), count != '-1')
                if w.pictures:
                    # The remove button overlaps the corner. The thumbnail starts 12px below the text.
                    picture = w.pictures[0]
                    self.assertEqual(picture.geometry().bottom()-64-w.area.geometry().bottom(), 12)
                    self.assertGreater(w.tools.y(), w.pictures[0].geometry().bottom())
            if w.comment:
                w.submit()
                self.assertEqual(w.area.toPlainText(), text)
            w.area.clear()
            self.flush()
            self.assertEqual(w.area.height(), minimum)
            self.assertTrue(w.counter.isHidden())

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
                    elif key == 'bw-s13':
                        tab = sample.group.button(1)
                        self.assertEqual(tab.focus_fill.currentValue(), 0.)
                        tab.show_focus(True)
                        self.assertEqual(tab.focus_fill.currentValue(), 1.)
                        tab.click()
                        self.assertEqual(tab.focus_fill.currentValue(), 0.)
                        self.assertEqual(sample.indicator, sample.option_rect(1))
                    elif key == 'bw-s16':
                        self.assertEqual(sample.focus.currentValue(), 0.)
                        self.assertEqual(sample.textMargins().bottom(), 1)
                    elif key == 'bw-s41':
                        self.assertTrue(all(b.tip.currentValue() == 0 for b in sample.group.buttons()))
                    elif key == 'bw-s48':
                        self.assertTrue(sample.panel.isVisible())
                        self.assertEqual(sample.effect.blurRadius(), 0.)
                    elif key == 'bw-s63':
                        self.assertFalse(sample.edge.isEnabled())
                        move(sample.fade, 1)
                        self.assertTrue(sample.arrows[1].isVisible())
                        sample.arrows[1].click()
                        self.assertEqual(sample.strip.x(), -32)
                        self.assertTrue(sample.edge.isEnabled())
                        sample.arrows[0].click()
                        self.assertFalse(sample.edge.isEnabled())
                    elif key == 'bw-s74':
                        for direction, end in ((1, 340), (-1, 0)):
                            sample.strip.shift(130)
                            sample.strip.scroll_to(direction)
                            self.assertEqual(sample.strip.offset, end)
                    elif key == 'bw-s88':
                        bare = sample.grab().toImage()
                        move(sample.fade, 1)
                        self.assertNotEqual(sample.grab().toImage(), bare)
                        move(sample.fade, 0)
                        self.assertEqual(sample.grab().toImage(), bare)
                        self.assertEqual(sample.fade.currentValue(), 0.)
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

        for light in (False, True):
            with patch('ddm.theme.is_light', return_value=light), patch('ddm.motion.enabled', return_value=True):
                editor = LayoutEditor()
                sky = editor.slots[0]
                self.assertEqual(sky.symbol, 'moon')
                self.assertIs(editor.sky.clock.parent(), editor)
                editor.sky.clock.setCurrentTime(0)
                initial = editor.grab(sky.geometry()).toImage()
                editor.sky.clock.setCurrentTime(800)
                self.assertFalse(initial.isNull())
                self.assertNotEqual(initial, editor.grab(sky.geometry()).toImage())
                editor.deleteLater()
                dock = Dock()
                home = dock.entries[0]
                home.hover.setCurrentTime(300)
                self.assertAlmostEqual(home.zoom(), 1.1)
                home.press.setCurrentTime(300)
                self.assertAlmostEqual(home.zoom(), .9)
                home.hover.setCurrentTime(0)
                self.assertAlmostEqual(home.zoom(), .9)
                home.press.setCurrentTime(0)
                self.assertAlmostEqual(home.zoom(), 1.)
                paint = dock.grab().toImage()
                dpr = paint.devicePixelRatio()
                center = round((dock.left+27.45)*dpr)
                y = round((home.y()+45)*dpr)
                self.assertLess(paint.pixelColor(center, y).lightness(),
                                paint.pixelColor(center+round(21*dpr), y).lightness())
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
        from PySide6.QtCore import QEvent, QPoint, QPointF
        from PySide6.QtGui import QEnterEvent
        from PySide6.QtTest import QTest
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
            refresh.enterEvent(QEnterEvent(QPointF(), QPointF(), QPointF()))
            refresh.hover.setCurrentTime(300)
            self.assertAlmostEqual(refresh.zoom(), 1.1)
            QTest.mousePress(refresh, Qt.LeftButton)
            refresh.press.setCurrentTime(300)
            self.assertAlmostEqual(refresh.zoom(), .9)
            refresh.leaveEvent(QEvent(QEvent.Leave))
            refresh.hover.setCurrentTime(300)
            self.assertAlmostEqual(refresh.zoom(), .9)
            QTest.mouseRelease(refresh, Qt.LeftButton, pos=QPoint(-2, -2))
            refresh.press.setCurrentTime(300)
            self.assertAlmostEqual(refresh.zoom(), 1.)
            self.assertEqual(refresh.pulse.state(), refresh.pulse.State.Stopped)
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

    def test_bewly_settings_keyboard(self):
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QAbstractButton
        from unittest.mock import patch

        self.app.setActiveWindow(self.lab)
        for enabled in (True, False):
            with patch('ddm.motion.enabled', return_value=enabled):
                self.gallery.show_scene('bw-s33')
                self.flush()
                sidebar = self.gallery.stage.widget()
                head = sidebar.entries[1][0]
                toggle = sidebar.toggles[head]
                head.setFocus(Qt.TabFocusReason)
                QTest.keyClick(head, Qt.Key_Tab)
                self.assertIs(self.app.focusWidget(), toggle)
                QTest.keyClick(toggle, Qt.Key_Down)
                self.assertIs(self.app.focusWidget(), toggle)
                motion = sidebar.key_scroll
                self.assertEqual(motion.duration(), 150 if enabled else 0)
                motion.setCurrentTime(motion.duration())
                bar = sidebar.scroll.verticalScrollBar()
                self.assertEqual(bar.value(), 40)
                QTest.keyClick(toggle, Qt.Key_Up)
                motion.setCurrentTime(motion.duration())
                self.assertEqual(bar.value(), 0)
                QTest.keyClick(toggle, Qt.Key_Return)
                self.assertFalse(toggle.isChecked())
                QTest.keyClick(toggle, Qt.Key_Space)
                self.assertTrue(toggle.isChecked())
                self.gallery.show_scene('bw-s40')
                self.flush()
                panel = self.gallery.stage.widget()
                title = next(b for b in panel.findChildren(QAbstractButton) if b.text() == '播放控制')
                title.setFocus(Qt.TabFocusReason)
                QTest.keyClick(title, Qt.Key_Return)
                self.assertFalse(title.isChecked())
                self.assertTrue(title.graphicsEffect().keyboard)
                self.assertTrue(panel.rect().contains(title.geometry().adjusted(-4, -4, 4, 4)))
                QTest.keyClick(title, Qt.Key_Space)
                self.assertTrue(title.isChecked())

    def test_bewly_search_preview_cards(self):
        from PySide6.QtTest import QTest

        self.gallery.show_scene('bw-s41')
        self.flush()
        self.assertTrue(self.gallery.source.text().endswith('/SearchPage/SearchPage.vue#L73'))
        preview = self.gallery.stage.widget()
        plain, valley, sky, dusk = preview.group.buttons()
        self.assertTrue(plain.isChecked())
        self.assertTrue(all(b.focusPolicy() == Qt.NoFocus for b in preview.group.buttons()))
        self.assertEqual(valley.hover.duration(), 200)
        self.assertEqual(valley.tip.duration(), 300)
        image = valley.grab().toImage()
        self.app.sendEvent(valley, QEvent(QEvent.Enter))
        valley.hover.setCurrentTime(valley.hover.duration())
        valley.tip.setCurrentTime(valley.tip.duration())
        hot = valley.grab().toImage()
        x, y = image.width()//3, image.height()//3
        self.assertGreater(hot.pixelColor(x, y).blue(), image.pixelColor(x, y).blue())
        self.app.sendEvent(valley, QEvent(QEvent.Leave))
        valley.hover.setCurrentTime(valley.hover.duration())
        self.assertEqual(valley.grab().toImage(), image)
        QTest.mouseClick(dusk, Qt.LeftButton)
        self.assertTrue(dusk.isChecked())
        QTest.mouseClick(plain, Qt.LeftButton)
        self.assertTrue(plain.isChecked())
        self.assertFalse(sky.isChecked() or dusk.isChecked())

    def test_bewly_popover_tab_order(self):
        from PySide6.QtTest import QTest
        from dev.control_library.bewly_lists import Channel
        from dev.control_library.bewly_parts import Item
        from unittest.mock import patch

        self.app.setActiveWindow(self.lab)
        for enabled in (True, False):
            with patch('ddm.motion.enabled', return_value=enabled):
                self.gallery.show_scene('bw-s54')
                self.flush()
                pop = self.gallery.stage.widget()
                links = pop.findChildren(Channel)
                self.assertEqual(len(links), 47)
                links[0].setFocus(Qt.TabFocusReason)
                effect = pop.outline.animation
                self.assertEqual(effect.duration(), 300 if enabled else 0)
                before = pop.grab().toImage()
                effect.setCurrentTime(effect.duration())
                self.assertEqual(before != pop.grab().toImage(), enabled)
                for previous, following in zip(links, links[1:]):
                    QTest.keyClick(previous, Qt.Key_Tab)
                    self.assertIs(self.app.focusWidget(), following)
                    self.assertIs(pop.outline.target, following)
                QTest.mouseClick(links[1], Qt.LeftButton)
                self.assertFalse(pop.outline.isVisible())
                self.gallery.show_scene('bw-s56')
                self.flush()
                fav = self.gallery.stage.widget()
                self.assertTrue(all(b.focusPolicy() == Qt.NoFocus for b in fav.group.buttons()))
                names = [b.accessibleName() for b in fav.findChildren(Item) if b.focusPolicy() & Qt.TabFocus]
                self.assertEqual(names, ['播放全部', '查看更多', '日落之前', '云间漫游', '穿越山脊',
                                         '云间漫游', '傍晚的歌', '云间漫游'])
                first = next(b for b in fav.findChildren(Item) if b.text() == '播放全部')
                first.setFocus(Qt.TabFocusReason)
                for name in names[1:]:
                    QTest.keyClick(self.app.focusWidget(), Qt.Key_Tab)
                    self.assertEqual(self.app.focusWidget().accessibleName(), name)
                    self.assertIs(fav.outline.target, self.app.focusWidget())
                QTest.keyClick(self.app.focusWidget(), Qt.Key_Tab, Qt.ShiftModifier)
                self.assertIs(fav.outline.target, fav.items[-1])
                fav.outline.target.clearFocus()
                self.assertFalse(fav.outline.isVisible())

    def test_bewly_unread_and_account_links(self):
        from unittest.mock import patch

        from PySide6.QtTest import QTest
        from dev.control_library.bewly_parts import Item

        self.app.setActiveWindow(self.lab)
        for enabled in (True, False):
            with patch('ddm.motion.enabled', return_value=enabled):
                self.gallery.show_scene('bw-s47')
                self.flush()
                pop = self.gallery.stage.widget()
                links = pop.findChildren(Item)
                self.assertEqual(len(links), 5)
                links[0].setFocus(Qt.TabFocusReason)
                for link in links[1:]:
                    QTest.keyClick(self.app.focusWidget(), Qt.Key_Tab)
                    self.assertIs(pop.outline.target, link)
                row = links[0]
                badge = row.badge
                self.assertEqual(badge.caption, '3')
                self.assertIs(pop.trigger, self.gallery.replay)
                self.assertFalse(pop.isAncestorOf(pop.trigger))
                QTest.mouseClick(row, Qt.LeftButton)
                self.assertFalse(pop.outline.isVisible())
                self.assertEqual(badge.count, 0)
                self.assertEqual(badge.expand.duration(), 233 if enabled else 0)
                self.assertEqual(badge.fade.duration(), 183 if enabled else 0)
                if enabled:
                    badge.expand.setCurrentTime(32)
                    self.assertEqual(badge.expand.currentValue(), 1.)
                    badge.expand.setCurrentTime(100)
                    badge.fade.setCurrentTime(100)
                    self.assertTrue(0 < badge.fade.currentValue() < badge.expand.currentValue() < 1)
                badge.fade.setCurrentTime(badge.fade.duration())
                badge.expand.setCurrentTime(badge.expand.duration())
                self.assertTrue(badge.isHidden())
                for caption in ('23', '99+', '3'):
                    self.gallery.replay.click()
                    self.assertEqual(badge.caption, caption)
                    badge.fade.setCurrentTime(badge.fade.duration())
                    badge.expand.setCurrentTime(badge.expand.duration())
                    self.assertTrue(badge.isVisible())
                badge.set_count(0)
                badge.set_count(9)
                badge.expand.setCurrentTime(badge.expand.duration())
                self.assertTrue(badge.isVisible())
                self.assertEqual(badge.caption, '9')

                self.gallery.show_scene('bw-s55')
                self.flush()
                pop = self.gallery.stage.widget()
                links = pop.findChildren(Item)
                self.assertIsNone(self.gallery.replay)
                links[0].setFocus(Qt.TabFocusReason)
                for i, link in enumerate(links[:-1]):
                    if i:
                        QTest.keyClick(self.app.focusWidget(), Qt.Key_Tab)
                    self.assertIs(pop.outline.target, link)
                    duration = 200 if i < 3 else 0 if i < 6 else 300
                    self.assertEqual(pop.outline.animation.duration(), duration if enabled else 0)
                self.assertEqual(links[-1].focusPolicy(), Qt.NoFocus)
                self.gallery.show_scene('bw-s57')
                self.flush()
                rows = self.gallery.stage.widget().findChildren(Item)
                self.assertEqual(len(rows), 4)
                self.assertTrue(all(row.focusPolicy() == Qt.NoFocus for row in rows))

    def test_bewly_topbar_controls(self):
        from dev.control_library.bewly_lists import Channel
        from unittest.mock import patch

        for enabled in (True, False):
            with patch('ddm.motion.enabled', return_value=enabled):
                self.gallery.show_scene('bw-s35')
                self.flush()
                header = self.gallery.stage.widget()
                self.assertEqual(header.login.symbol, 'solar:user-circle-bold-duotone')
                self.assertEqual(header.switch.size().toTuple(), (34, 34))
                self.assertIs(header.trigger, self.gallery.replay)
                self.assertTrue(header.trigger.isHidden())
                self.assertNotEqual(header.grab().toImage().pixelColor(115, 0),
                                    header.grab().toImage().pixelColor(115, 126))
                self.app.sendEvent(header.brand, QEvent(QEvent.Enter))
                self.assertEqual(header.delay.interval(), 320)
                self.app.sendEvent(header.brand, QEvent(QEvent.Leave))
                self.assertFalse(header.delay.isActive())
                self.app.sendEvent(header.brand, QEvent(QEvent.Enter))
                header.delay.stop()
                header.delay.timeout.emit()
                self.assertTrue(header.categories.open)
                self.assertEqual(len(header.menu.findChildren(Channel)), 47)
                show = header.categories.animation
                show.setCurrentTime(show.duration())
                self.assertTrue(header.menu.isVisible())
                self.app.sendEvent(header.brand, QEvent(QEvent.Leave))
                self.assertEqual(header.delay.interval(), 520)
                self.app.sendEvent(header.menu, QEvent(QEvent.Enter))
                self.assertFalse(header.delay.isActive())
                self.app.sendEvent(header.menu, QEvent(QEvent.Leave))
                header.delay.stop()
                header.delay.timeout.emit()
                show.setCurrentTime(show.duration())
                self.assertTrue(header.menu.isHidden())
                self.app.sendEvent(header.switch, QEvent(QEvent.Enter))
                header.tip.animation.setCurrentTime(header.tip.animation.duration())
                self.assertTrue(header.tip.open)
                header.switch.click()
                animation = header.effect.animation
                if enabled:
                    self.assertEqual(animation.duration(), 333)
                    self.assertEqual(header.effect.dy, -80)
                animation.setCurrentTime(animation.duration())
                self.assertTrue(header.layer.isHidden())
                self.assertTrue(header.trigger.isVisible())
                header.trigger.click()
                animation.setCurrentTime(animation.duration())
                self.assertTrue(header.layer.isVisible())
                self.assertTrue(header.trigger.isHidden())
                self.gallery.show_scene('bw-s01')

    def test_bewly_moment_author(self):
        from PySide6.QtCore import QPoint, QRect
        from PySide6.QtTest import QTest
        from unittest.mock import patch

        self.app.setActiveWindow(self.lab)
        for enabled in (True, False):
            with patch('ddm.motion.enabled', return_value=enabled):
                self.gallery.show_scene('bw-s66')
                self.flush()
                host = self.gallery.stage.widget()
                card = host.card
                frame = host.frame

                def pixel(x, y):
                    box = QRect(host.x()+x-2, host.y()+y-2, 5, 5)
                    image = host.parentWidget().grab(box).toImage()
                    return image.pixelColor(round(2*image.devicePixelRatio()), round(2*image.devicePixelRatio()))

                self.assertEqual(host.focusPolicy(), Qt.StrongFocus)
                host.setFocus(Qt.TabFocusReason)
                self.assertEqual(pixel(240, -5).name(), '#00a1d6')
                for button in (card.avatar, card.author, card.more):
                    QTest.keyClick(self.app.focusWidget(), Qt.Key_Tab)
                    self.assertTrue(button.hasFocus())
                QTest.keyClick(card.more, Qt.Key_Backtab)
                self.assertTrue(card.author.hasFocus())
                self.assertEqual(pixel(90, 13).name(), '#00a1d6')
                self.assertIs(card.childAt(123, 24), card.author)
                self.assertIsNot(card.childAt(125, 24), card.author)
                self.app.sendEvent(card.author, QEvent(QEvent.Enter))
                self.assertEqual(card.author.hover.duration(), 150 if enabled else 0)
                card.author.hover.setCurrentTime(card.author.hover.duration())
                self.assertEqual(card.author.hover.currentValue(), 1.)
                self.app.sendEvent(card.author, QEvent(QEvent.Leave))
                card.author.hover.setCurrentTime(card.author.hover.duration())
                self.assertEqual(card.author.hover.currentValue(), 0.)
                QTest.mousePress(card.author, Qt.LeftButton, pos=QPoint(30, 10))
                QTest.mouseMove(card.author, QPoint(-48, 126))
                QTest.mouseRelease(card.author, Qt.LeftButton, pos=QPoint(-48, 126))
                self.assertEqual(card.anchor, (0, 2))
                self.assertEqual(card.caret, (3, 0))
                self.assertAlmostEqual(card.lines[2][1][-1], 121, delta=1)
                QTest.mouseClick(card, Qt.LeftButton, pos=QPoint(200, 110))
                self.assertEqual(card.anchor, card.caret)
                self.assertEqual(card.more.icon_size, 24)
                QTest.mousePress(card.more, Qt.LeftButton)
                QTest.mouseMove(card.more, QPoint(-20, 56))
                self.assertEqual(card.more.press.endValue(), 1.)
                self.assertEqual(card.anchor, (2, 0))
                QTest.mouseRelease(card.more, Qt.LeftButton, pos=QPoint(-20, 56))
                self.assertEqual(card.more.press.endValue(), 0.)
                self.assertFalse(host.popup.effect.open)
                QTest.keyClick(card.more, Qt.Key_Return)
                self.assertTrue(host.popup.effect.open)
                QTest.keyClick(host.popup, Qt.Key_Escape)
                self.assertTrue(card.more.hasFocus())
                card.more.clearFocus()
                self.assertIs(host.trigger, self.gallery.replay)
                self.assertTrue(frame.layer.isHidden())
                final = pixel(34, 25).red()
                host.trigger.click()
                self.assertEqual(frame.entrance.duration(), 200 if enabled else 0)
                if enabled:
                    initial = pixel(34, 25).red()
                    self.assertGreater(abs(initial-final), 20)
                    frame.entrance.setCurrentTime(100)
                    self.assertAlmostEqual(frame.entrance.currentValue(), .8024, places=3)
                    self.assertAlmostEqual(pixel(34, 25).red(), initial+(final-initial)*.8024, delta=2)
                    host.trigger.click()
                    self.assertEqual(pixel(34, 25).red(), initial)
                    frame.entrance.setCurrentTime(200)
                self.assertTrue(frame.layer.isHidden())
                self.assertEqual(pixel(34, 25).red(), final)
                self.gallery.show_scene('bw-s01')
                self.flush()

    def test_bewly_moment_panels(self):
        from unittest.mock import patch
        from PySide6.QtTest import QTest

        for enabled in (True, False):
            with patch('ddm.motion.enabled', return_value=enabled):
                self.gallery.show_scene('bw-s66')
                self.flush()
                self.app.setActiveWindow(self.lab)
                host = self.gallery.stage.widget()
                card = host.card
                share, comment, like = card.actions
                self.assertEqual(host.height(), 172)
                self.assertFalse(like.isCheckable())
                comment.click()
                comments, repost = card.comments, card.repost

                def settle():
                    for pane in (comments, repost):
                        pane.slide.setCurrentTime(pane.slide.duration())
                    self.flush()
                    self.assertEqual(host.height(), card.height())

                if enabled:
                    self.assertEqual(comments.slide.duration(), 233)
                    comments.slide.setCurrentTime(33)
                    self.assertEqual(comments.height(), 1)
                    comments.slide.setCurrentTime(133)
                    self.assertAlmostEqual(comments.height(), 178, delta=1)
                settle()
                self.assertEqual(host.height(), 376)
                self.assertTrue(comments.latest.isChecked())
                comments.hot.click()
                comments.retry.click()
                self.assertTrue(comments.hot.isChecked())
                self.assertIsNone(comments.hot.hover_ink)
                self.assertIsNotNone(comments.latest.hover_ink)
                comments.collapse.click()
                if enabled:
                    comments.slide.setCurrentTime(200)
                    self.assertEqual(comments.height(), 1)
                settle()
                self.assertFalse(comment.isChecked())
                self.assertTrue(comment.hasFocus())
                self.assertEqual(host.height(), 172)
                share.click()
                settle()
                self.assertEqual(host.height(), 407)
                self.assertTrue(repost.editor.area.hasFocus())
                QTest.keyClicks(repost.editor.area, 'test')
                QTest.keyClick(repost.editor.area, Qt.Key_Return, Qt.ControlModifier)
                self.assertEqual(repost.editor.area.toPlainText(), 'test')
                self.assertFalse(repost.post.isEnabled())
                repost.editor.actions['表情'].click()
                self.flush()
                self.assertGreaterEqual(repost.height(), repost.editor.y()+repost.editor.height())
                self.assertGreater(repost.editor.height(), repost.editor.picker.geometry().bottom()+4)
                QTest.keyClick(repost.editor.area, Qt.Key_Escape)
                repost.editor.effect.animation.setCurrentTime(repost.editor.effect.animation.duration())
                self.flush()
                self.assertEqual(host.height(), 407)
                repost.editor.area.selectAll()
                repost.editor.area.insertPlainText('湖'*1001)
                self.flush()
                self.assertEqual(repost.editor.area.height(), 240)
                self.assertEqual(repost.editor.counter.text(), '-1')
                self.assertGreater(repost.status.y(), repost.editor.geometry().bottom())
                self.assertTrue(repost.rect().contains(repost.link.geometry()))
                self.assertEqual(host.height(), 407+240-64)
                repost.editor.area.clear()
                QTest.keyClicks(repost.editor.area, 'test')
                self.flush()
                self.assertEqual(host.height(), 407)
                comment.click()
                if enabled:
                    self.assertEqual(repost.slide.duration(), 220)
                    repost.slide.setCurrentTime(100)
                    comments.slide.setCurrentTime(100)
                    self.assertTrue(comments.isVisible() and repost.isVisible())
                settle()
                self.assertEqual(host.height(), 376)
                self.assertTrue(comments.hot.isChecked())
                self.assertTrue(repost.isHidden())
                self.assertTrue(comment.isChecked())
                share.click()
                settle()
                self.assertFalse(comment.isChecked())
                self.assertEqual(host.height(), 407)
                self.assertEqual(repost.editor.area.toPlainText(), 'test')
                share.click()
                settle()
                self.assertEqual(host.height(), 172)
                self.assertTrue(comments.isHidden() and repost.isHidden())
                self.gallery.show_scene('bw-s01')

    def test_bewly_folder_hover_and_choice(self):
        from PySide6.QtCore import QPointF, QVariantAnimation
        from PySide6.QtGui import QEnterEvent
        from PySide6.QtTest import QTest

        self.gallery.show_scene('bw-s11')
        self.flush()
        row = self.gallery.stage.widget()
        self.app.sendEvent(row, QEvent(QEvent.Leave))
        pos = QPointF(row.rect().center())
        self.app.sendEvent(row, QEnterEvent(pos, row.mapTo(self.lab, pos), row.mapToGlobal(pos)))
        QTest.mouseClick(row, Qt.LeftButton)
        self.assertTrue(row.isChecked())

        def background(ms):
            for animation in row.findChildren(QVariantAnimation):
                animation.setCurrentTime(ms)
            return row.grab().toImage().pixelColor(12, 12).red()

        start, mid, hover = (background(ms) for ms in (0, 33, 150))
        self.assertLess(start, mid)
        self.assertLess(mid, hover)
        self.app.sendEvent(row, QEvent(QEvent.Leave))
        self.assertGreater(background(150), hover)
        row.click()
        self.assertEqual(background(150), start)

    def test_bewly_button_keyboard_and_footer(self):
        from PySide6.QtCore import QPointF, QVariantAnimation
        from PySide6.QtGui import QEnterEvent
        from PySide6.QtTest import QTest
        from dev.control_library.bewly_buttons import Tool
        from dev.control_library.bewly_motion import Action
        from dev.control_library.bewly_parts import Item

        def sample(n):
            self.gallery.show_scene(f'bw-s{n:02}')
            self.flush()
            self.app.setActiveWindow(self.lab)
            return self.gallery.stage.widget()

        primary = sample(1)
        confirm = primary if isinstance(primary, Action) else primary.findChild(Action)
        self.assertIsNotNone(confirm)
        clicks = []
        confirm.clicked.connect(lambda: clicks.append(True))
        confirm.clearFocus()
        plain = primary.grab().toImage()
        confirm.setFocus(Qt.TabFocusReason)
        self.assertTrue(confirm.graphicsEffect().keyboard)
        focused = primary.grab().toImage()
        self.assertNotEqual(plain.pixelColor(plain.width()//2, 1), focused.pixelColor(focused.width()//2, 1))
        QTest.keyClick(confirm, Qt.Key_Return)
        self.assertEqual(len(clicks), 1)
        QTest.mousePress(confirm, Qt.LeftButton)
        confirm.press.setCurrentTime(confirm.press.duration())
        pressed = primary.grab().toImage()
        QTest.mouseRelease(confirm, Qt.LeftButton)
        self.assertEqual(len(clicks), 2)
        # White lettering should stay centered as the blue button shrinks.
        for shot in (plain, pressed):
            ink = [y for y in range(shot.height()) if any(
                shot.pixelColor(x, y).red() > 180 for x in range(shot.width()//4, shot.width()*3//4))]
            self.assertTrue(ink)
            self.assertLessEqual(abs((ink[0]+ink[-1]+1-shot.height())/2), 1.5*shot.devicePixelRatio())
        floating = sample(7)
        refresh, back = floating.findChildren(Tool)
        refresh.setFocus(Qt.TabFocusReason)
        QTest.keyClick(refresh, Qt.Key_Tab)
        self.assertTrue(back.hasFocus())
        QTest.keyClick(back, Qt.Key_Return)
        if back.pulse.duration():
            self.assertEqual(back.pulse.state(), back.pulse.State.Running)
        footer = sample(8)
        forward, comment, like = footer.findChildren(Tool)
        self.assertFalse(forward.isCheckable())
        baseline = footer.grab().toImage()
        forward.setFocus(Qt.TabFocusReason)
        QTest.keyClick(forward, Qt.Key_Tab)
        self.assertTrue(comment.hasFocus())
        ring = footer.grab().toImage()
        y = round(2*ring.devicePixelRatio())
        self.assertNotEqual(baseline.pixelColor(ring.width()//2, y), ring.pixelColor(ring.width()//2, y))
        QTest.keyClick(comment, Qt.Key_Return)
        self.assertEqual(comment.text(), '收起评论')
        self.assertEqual(comment.symbol(), 'tabler:chevron-up')
        QTest.keyClick(comment, Qt.Key_Space)
        self.assertEqual(comment.text(), '36')
        self.assertEqual(comment.symbol(), 'tabler:message-circle')
        QTest.keyClick(comment, Qt.Key_Tab)
        self.assertTrue(like.hasFocus())
        QTest.keyClick(like, Qt.Key_Return)
        self.assertEqual((like.text(), like.accessibleName()), ('129', '取消点赞'))
        self.assertEqual(like.symbol(), 'tabler:thumb-up-filled')
        QTest.keyClick(like, Qt.Key_Space)
        self.assertEqual((like.text(), like.accessibleName()), ('128', '点赞'))
        self.assertEqual(like.symbol(), 'tabler:thumb-up')
        QTest.mouseClick(comment, Qt.LeftButton)
        self.assertTrue(comment.hasFocus())
        self.assertFalse(comment.graphicsEffect().keyboard)
        self.assertEqual(comment.text(), '收起评论')
        self.app.sendEvent(comment, QEvent(QEvent.Leave))

        def comment_at(ms):
            for anim in comment.findChildren(QVariantAnimation):
                if anim.state() == anim.State.Running:
                    anim.setCurrentTime(ms)
            return comment.grab().toImage()

        comment_at(150)
        point = QPointF(comment.rect().center())
        self.app.sendEvent(comment, QEnterEvent(point, comment.mapTo(self.lab, point), comment.mapToGlobal(point)))
        QTest.mouseClick(comment, Qt.LeftButton)
        self.assertEqual(comment.text(), '36')
        self.assertEqual(comment_at(50), comment_at(150))
        history = sample(31)
        self.assertTrue(all(b.focusPolicy() == Qt.NoFocus for b in history.tabs.buttons()))
        self.assertGreater(history.grab().toImage().pixelColor(8, 8).alpha(), 0)
        link = history.findChild(Item)
        link.setFocus(Qt.TabFocusReason)
        self.assertTrue(link.graphicsEffect().keyboard)
        history.tabs.button(2).click()
        self.assertEqual(history.tabs.checkedId(), 2)

    def test_bewly_card_keyboard(self):
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QLabel
        from dev.control_library.bewly_parts import Surface

        def sample(number):
            self.gallery.show_scene(f'bw-s{number:02}')
            self.flush()
            return self.gallery.stage.widget()

        self.app.setActiveWindow(self.lab)
        cover = sample(6)
        button = cover.watch
        button.setFocus(Qt.TabFocusReason)
        self.assertTrue(button.focus_ring)
        self.assertEqual(button.hint.endValue(), 1.)
        QTest.keyClick(button, Qt.Key_Space)
        self.assertTrue(button.isChecked())
        button.clearFocus()
        self.assertEqual(button.hint.endValue(), 0.)
        button.setFocus(Qt.TabFocusReason)
        QTest.keyClick(button, Qt.Key_Return)
        self.assertFalse(button.isChecked())
        for number in (62, 67):
            card = sample(number)
            card.clearFocus()
            before = card.grab().toImage()
            card.setFocus(Qt.TabFocusReason)
            self.assertNotEqual(before, card.grab().toImage())
            card.clearFocus()
            self.assertEqual(before, card.grab().toImage())
        editor = sample(78)
        tags = editor.tags
        # Two row separators and the editor's bottom edge after its 12px padding.
        self.assertEqual(sorted(line.y() for line in editor.findChildren(Surface)), [100, 189, 290])
        self.assertEqual(editor.height()-tags[-1].geometry().bottom()-1, 8+12+1)
        self.assertEqual(sorted(label.y() for label in editor.findChildren(QLabel)), [44, 133, 222])
        tags[0].setFocus(Qt.TabFocusReason)
        for i, tag in enumerate(tags):
            self.assertTrue(tag.hasFocus())
            if i in (0, 10):
                before = tag.isChecked()
                QTest.keyClick(tag, Qt.Key_Space)
                self.assertNotEqual(tag.isChecked(), before)
                QTest.keyClick(tag, Qt.Key_Return)
                self.assertEqual(tag.isChecked(), before)
            if i < len(tags)-1:
                QTest.keyClick(tag, Qt.Key_Tab)
        tag = tags[10]
        before = tag.isChecked()
        QTest.mousePress(tag, Qt.LeftButton)
        QTest.mouseRelease(tag, Qt.LeftButton, pos=tag.rect().topLeft()-tag.rect().center())
        self.assertTrue(tag.hasFocus())
        self.assertFalse(tag.keyboard)
        self.assertEqual(tag.isChecked(), before)
        QTest.keyClick(tag, Qt.Key_Space)
        self.assertTrue(tag.keyboard)
        self.assertNotEqual(tag.isChecked(), before)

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

    def test_bewly_grouped_icons_at_high_dpi(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QImage, QPainter
        from dev.control_library.bewly_icons import draw_icon

        def render(symbol, scale, opacity):
            edge = round(32*scale)
            image = QImage(edge, edge, QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            image.setDevicePixelRatio(scale)
            with QPainter(image) as painter:
                painter.setOpacity(opacity)
                draw_icon(painter, symbol, QPointF(16, 16), 20, '#ffffff')
                self.assertAlmostEqual(painter.opacity(), opacity)
            return [image.pixelColor(x, y).alpha() for y in range(edge) for x in range(edge)]

        for symbol in ('mingcute:search-2-line', 'mingcute:more-2-line', 'tabler:world'):
            for scale in (1.25, 1.5, 2.):
                with self.subTest(symbol=symbol, scale=scale):
                    opaque = render(symbol, scale, 1.)
                    half = render(symbol, scale, .5)
                    self.assertEqual(max(opaque), 255)
                    self.assertLessEqual(max(abs(a-2*b) for a, b in zip(opaque, half)), 2)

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

    def test_bewly_shortcut_card(self):
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QAbstractButton

        self.app.setActiveWindow(self.lab)
        for light in (False, True):
            if self.lab.light != light:
                self.lab.theme_button.click()
            self.gallery.show_scene('bw-s40')
            self.flush()
            section = self.gallery.stage.widget()
            heading, button = section.findChildren(QAbstractButton)
            heading.setFocus(Qt.TabFocusReason)
            QTest.keyClick(heading, Qt.Key_Tab)
            self.assertTrue(button.hasFocus())
            image = section.grab().toImage()
            dpr = image.devicePixelRatio()
            outline = image.pixelColor(round(61*dpr), round(33*dpr))
            self.assertGreater(outline.blue()-outline.red(), 50)
            if light:
                middle = image.pixelColor(round(210*dpr), round(52*dpr))
                self.assertGreaterEqual(middle.red(), 248)
            QTest.keyClick(button, Qt.Key_Backtab)
            self.assertTrue(heading.hasFocus())
            QTest.keyClick(heading, Qt.Key_Return)
            self.assertTrue(button.isHidden())
            QTest.keyClick(heading, Qt.Key_Space)
            self.assertTrue(button.isVisible())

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
        self.assertEqual(folder.height()-8, 24)
        title.click()
        self.assertEqual(folder.height()-8, 66)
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
        before = code.grab().toImage()
        self.assertTrue(header.dialog.poll.isActive())
        header.dialog.poll.timeout.emit()
        self.assertTrue(header.dialog.note.isVisible())
        self.assertEqual(header.dialog.panel.height(), 428)
        after = code.grab().toImage()
        self.assertEqual(code.matrix, matrix)
        x = round(7*after.devicePixelRatio())
        y = round(4*after.devicePixelRatio())-1
        self.assertLess(after.pixelColor(x, y).red(), before.pixelColor(x, y).red())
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
        self.assertEqual(toast.dismiss.size().toTuple(), (24, 24))
        self.assertEqual(toast.dismiss.press.duration(), 150)
        QTest.mousePress(toast.dismiss, Qt.LeftButton)
        self.assertEqual(toast.dismiss.press.endValue(), 1.)
        QTest.mouseRelease(toast.dismiss, Qt.LeftButton, pos=QPoint(-2, 2))
        self.assertEqual(toast.dismiss.press.endValue(), 0.)
        self.assertTrue(toast.effect.open)
        self.app.sendEvent(toast.panel, QEvent(QEvent.Enter))
        self.assertEqual(toast.expiry.state(), toast.expiry.State.Paused)
        self.app.sendEvent(toast.panel, QEvent(QEvent.Leave))
        self.assertEqual(toast.expiry.state(), toast.expiry.State.Running)
        toast.undo.click()
        self.assertFalse(toast.effect.open)
        self.assertEqual(toast.expiry.state(), toast.expiry.State.Stopped)
        toast.open_panel()
        toast.dismiss.setFocus(Qt.TabFocusReason)
        QTest.keyClick(toast.dismiss, Qt.Key_Return)
        self.assertFalse(toast.effect.open)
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
        self.assertTrue(drawer.exit.graphicsEffect().isEnabled())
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
            self.assertFalse(drawer.exit.graphicsEffect().isEnabled())
            self.assertFalse(drawer.external.graphicsEffect().isEnabled())
            drawer.slide.setCurrentTime(183)
            self.assertAlmostEqual(drawer.page.y(), 302, delta=2)
            self.assertEqual(drawer.panel.y(), 16)
        drawer.slide.setCurrentTime(drawer.slide.duration())
        drawer.effect.animation.setCurrentTime(drawer.effect.animation.duration())
        self.assertTrue(drawer.trigger.isVisible())
        self.assertIs(self.gallery.replay, drawer.trigger)
        self.assertFalse(drawer.isAncestorOf(drawer.trigger))
        drawer.trigger.click()
        self.assertTrue(drawer.trigger.isHidden())
        self.assertTrue(drawer.view.isVisible())
        self.assertFalse(drawer.exit.primary)
        drawer.external.click()
        self.assertFalse(drawer.effect.open)
        fav = sample(56)
        self.assertIsNone(self.gallery.replay)
        fav.group.button(1).click()
        self.assertEqual([b.choice.currentValue() for b in fav.group.buttons()], [0, 1, 0])
        self.assertEqual(fav.title.text(), '旅行')

    def test_bewly_dialog_keyboard_outline(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        from dev.control_library.bewly_buttons import Tool

        self.app.setActiveWindow(self.lab)
        for n in (50, 51, 79):
            self.gallery.show_scene(f'bw-s{n}')
            self.flush()
            dialog = self.gallery.stage.widget()
            panel = dialog.panel
            dialog.effect.animation.setCurrentTime(dialog.effect.animation.duration())
            image = panel.grab().toImage()
            dpr = image.devicePixelRatio()
            header = image.pixelColor(round((panel.width()-112)*dpr), round(27*dpr))
            self.assertEqual(header.name(), '#e6e6f0' if self.lab.light else '#31343b')
            close = panel.findChild(Tool)
            close.setFocus(Qt.TabFocusReason)
            self.assertIs(panel.focus_item, close)
            panel.outline.setCurrentTime(panel.outline.duration())
            self.assertEqual(panel.outline.currentValue(), 1.)
            QTest.keyClick(close, Qt.Key_Tab)
            target = dialog.options[0] if n == 79 else dialog.refresh if n == 51 else dialog.cancel
            self.assertIs(panel.focus_item, target)
            if n == 79:
                QTest.keyClick(target, Qt.Key_Space)
                self.assertTrue(target.isChecked())
                self.assertEqual(panel.focus_rect().width(), 24)
            QTest.mousePress(target, Qt.LeftButton)
            self.assertIsNone(panel.focus_item)
            mask = dialog.effect.widget
            QTest.mouseRelease(target, Qt.LeftButton, pos=target.mapFrom(mask, QPoint(6, 6)))
            self.assertTrue(dialog.effect.open)
            QTest.keyClick(target, Qt.Key_Escape)
            if dialog.effect.animation.duration():
                self.assertIs(panel.focus_item, target)
            self.assertFalse(dialog.effect.open)
            dialog.effect.animation.setCurrentTime(dialog.effect.animation.duration())
            self.flush()
            self.assertIsNone(panel.focus_item)
            self.assertTrue(dialog.trigger.isVisible())
            self.assertIs(dialog.trigger.parentWidget(), self.gallery.reset.parentWidget())
            dialog.trigger.click()
            self.assertTrue(dialog.trigger.isHidden())
            dialog.effect.animation.setCurrentTime(dialog.effect.animation.duration())
            self.assertTrue(dialog.effect.open)
            QTest.mouseClick(mask, Qt.LeftButton, pos=QPoint(6, 6))
            self.assertFalse(dialog.effect.open)

    def test_bewly_toast_symbols(self):
        from dev.control_library.bewly_panels import ToastSurface

        for warning in (False, True):
            panel = ToastSurface(warning)
            self.addCleanup(panel.deleteLater)
            image = panel.grab().toImage()
            dpr = image.devicePixelRatio()

            def stroke(y):
                # Count the partially covered pixels at both edges, including at 125% DPI.
                green = panel.accent.green()
                return sum((green-image.pixelColor(x, int(y*dpr)).green())/(green-0x33)
                           for x in range(int(18*dpr), int(26*dpr))) / dpr

            # The information mark has a foot, the warning mark a broad stem and a separate dot.
            self.assertGreaterEqual(stroke(20 if warning else 26.75), 2.5)
            self.assertGreaterEqual(stroke(26 if warning else 20), 1.5)

    def test_bewly_toast_actions(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest

        self.app.setActiveWindow(self.lab)
        self.gallery.show_scene('bw-s48')
        self.flush()
        toast = self.gallery.stage.widget()
        toast.effect.animation.setCurrentTime(300)
        origin = toast.pos()
        toast.undo.setFocus(Qt.TabFocusReason)
        self.assertFalse(toast.panel.grab().isNull())
        QTest.keyClick(toast.undo, Qt.Key_Tab)
        close = toast.dismiss
        self.assertTrue(close.hasFocus())
        self.assertEqual(close.hover.endValue(), 1.)
        close.hover.setCurrentTime(150)
        close.clearFocus()
        self.assertEqual(close.hover.endValue(), 0.)
        for target in (toast.undo, close):
            center = target.rect().center()
            QTest.mousePress(target, Qt.LeftButton, pos=center)
            self.assertTrue(target.hasFocus())
            QTest.mouseMove(target, center+QPoint(-72, 95))
            self.assertEqual(toast.x(), origin.x()-72)
            self.assertAlmostEqual(toast.effect.opacity, 2/3)
            QTest.mouseRelease(target, Qt.LeftButton, pos=center+QPoint(0, 95))
            self.assertTrue(toast.effect.open)
            self.assertEqual(toast.expiry.state(), toast.expiry.State.Running)
            toast.recover.setCurrentTime(200)
            self.assertEqual(toast.pos(), origin)
        center = close.rect().center()
        QTest.mousePress(close, Qt.LeftButton, pos=center)
        QTest.mouseMove(close, center-QPoint(250, 0))
        QTest.mouseRelease(close, Qt.LeftButton, pos=center)
        self.assertFalse(toast.effect.open)
        self.assertFalse(close.isDown())
        self.assertEqual(toast.effect.animation.duration(), 0)
        toast.trigger.click()
        toast.effect.animation.setCurrentTime(300)
        QTest.mouseClick(toast.undo, Qt.LeftButton)
        self.assertFalse(toast.effect.open)
        self.assertEqual(toast.effect.animation.duration(), 200)

    def test_bewly_toast_swipe(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        from shiboken6 import isValid

        self.gallery.show_scene('bw-s48')
        self.flush()
        toast = self.gallery.stage.widget()
        toast.effect.animation.setCurrentTime(toast.effect.animation.duration())
        panel = toast.panel
        origin = toast.pos()
        start = QPoint(180, 35)
        QTest.mousePress(panel, Qt.LeftButton, pos=start)
        QTest.mouseMove(panel, QPoint(46, 35))
        self.assertEqual(toast.x(), origin.x()-134)
        self.assertAlmostEqual(toast.effect.opacity, 1-134/216, places=3)
        self.assertEqual(toast.expiry.state(), toast.expiry.State.Paused)
        QTest.mouseRelease(panel, Qt.LeftButton, pos=start)
        self.assertTrue(toast.effect.open)
        self.assertEqual(toast.recover.duration(), 200)
        toast.recover.setCurrentTime(100)
        self.assertTrue(origin.x()-134 < toast.x() < origin.x())
        toast.recover.setCurrentTime(200)
        self.assertEqual(toast.pos(), origin)
        self.assertEqual(toast.effect.opacity, 1.)
        # At 180px the pointer is on the original edge. One more pixel is outside,
        # even though the moving toast is still under the pointer at release.
        for distance in (-180, -181, -215, 180, 181):
            QTest.mousePress(panel, Qt.LeftButton, pos=start)
            QTest.mouseMove(panel, start+QPoint(distance, 0))
            QTest.mouseRelease(panel, Qt.LeftButton, pos=start)
            self.assertTrue(toast.effect.open)
            state = toast.expiry.State.Paused if abs(distance) == 180 else toast.expiry.State.Running
            self.assertEqual(toast.expiry.state(), state, distance)
            toast.recover.setCurrentTime(200)
            self.assertEqual(toast.pos(), origin)
        QTest.mousePress(panel, Qt.LeftButton, pos=start)
        QTest.mouseMove(panel, QPoint(396, 35))
        QTest.mouseRelease(panel, Qt.LeftButton, pos=start)
        self.assertFalse(toast.effect.open)
        self.assertTrue(panel.isHidden())
        self.assertEqual(toast.expiry.state(), toast.expiry.State.Stopped)
        self.assertEqual(toast.pos(), origin)
        self.assertTrue(toast.trigger.isVisible())
        self.assertIs(toast.trigger.parentWidget(), self.gallery.reset.parentWidget())
        toast.trigger.click()
        self.assertTrue(toast.effect.open)
        self.assertEqual(toast.effect.animation.duration(), 300)
        self.assertEqual(toast.effect.opacity, 1.)
        self.assertEqual(toast.effect.animation.startValue(), 0.)
        toast.effect.animation.setCurrentTime(50)
        self.assertGreater(toast.effect.blurRadius(), 1.)
        self.assertFalse(toast.grab().isNull())
        toast.effect.animation.setCurrentTime(300)
        self.assertEqual(toast.effect.blurRadius(), 0.)
        toast.recover.setDuration(0)
        QTest.mousePress(panel, Qt.LeftButton, pos=start)
        QTest.mouseMove(panel, QPoint(72, 35))
        QTest.mouseRelease(panel, Qt.LeftButton, pos=start)
        self.assertEqual(toast.pos(), origin)
        self.assertEqual(toast.effect.opacity, 1.)
        self.assertEqual(toast.expiry.state(), toast.expiry.State.Paused)
        QTest.mousePress(panel, Qt.LeftButton, pos=start)
        QTest.mouseMove(panel, QPoint(-20, 35))
        QTest.mouseRelease(panel, Qt.LeftButton, pos=start)
        self.assertEqual(toast.pos(), origin)
        self.assertEqual(toast.expiry.state(), toast.expiry.State.Running)
        toast.dismiss.click()
        self.assertEqual(toast.effect.animation.duration(), 200)
        toast.effect.animation.setCurrentTime(50)
        self.assertEqual(toast.effect.blurRadius(), 0.)
        toast.effect.animation.setCurrentTime(200)
        self.assertTrue(panel.isHidden())
        previous = toast.trigger
        self.gallery.show_scene('bw-s50')
        self.flush()
        self.assertFalse(isValid(previous))

    def test_bewly_context_menu_focus_and_press(self):
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QEnterEvent
        from PySide6.QtTest import QTest

        self.app.setActiveWindow(self.lab)
        self.gallery.show_scene('bw-s49')
        self.flush()
        menu = self.gallery.stage.widget()
        first, second, last = menu.entries
        self.assertTrue(first.hasFocus())
        point = QPointF(second.rect().center())
        self.app.sendEvent(second, QEnterEvent(point, second.mapTo(self.lab, point), second.mapToGlobal(point)))
        self.assertEqual(menu.index, 1)
        self.assertTrue(first.hasFocus())
        QTest.keyClick(first, Qt.Key_Down)
        self.assertTrue(last.hasFocus())
        self.assertEqual(menu.index, 2)
        QTest.keyClick(last, Qt.Key_Down)
        self.assertTrue(first.hasFocus())
        QTest.mousePress(second, Qt.LeftButton)
        self.assertTrue(second.hasFocus())
        self.assertFalse(second.property('focusRing'))
        self.assertEqual(second.normal, menu.pressed_fill)
        QTest.mouseMove(second, QPoint(-8, -8))
        self.assertEqual(second.normal, menu.pressed_fill)
        QTest.mouseRelease(second, Qt.LeftButton, pos=QPoint(-8, -8))
        self.assertEqual(second.normal, menu.active_fill)
        self.assertIsNone(menu.selected)
        self.assertTrue(menu.effect.open)
        QTest.keyClick(second, Qt.Key_Tab)
        self.assertFalse(menu.effect.open)
        self.assertIsNone(menu.selected)
        menu.open_panel()
        self.assertEqual(menu.effect.animation.duration(), 0)
        self.assertTrue(first.hasFocus())
        QTest.mouseClick(menu.panel, Qt.LeftButton, pos=QPoint(36, 3))
        self.assertTrue(menu.effect.open)
        QTest.mouseClick(menu, Qt.LeftButton, pos=QPoint(1, 1))
        self.assertFalse(menu.effect.open)
        menu.open_panel()
        QTest.keyClick(first, Qt.Key_End)
        QTest.keyClick(last, Qt.Key_Space)
        self.assertEqual(menu.selected, '不感兴趣')
        self.assertFalse(menu.effect.open)

    def test_bewly_rules(self):
        from PySide6.QtTest import QTest

        self.app.setActiveWindow(self.lab)
        self.gallery.show_scene('bw-s58')
        self.flush()
        table = self.gallery.stage.widget()
        row = table.rows[0]
        self.assertEqual((row.edit.x(), row.delete.x()), (525, 559))
        self.assertEqual((row.edit.symbol, row.delete.symbol), ('edit-2', 'delete-2'))
        self.assertEqual(table.create.symbol, 'add')
        QTest.mousePress(row.edit, Qt.LeftButton)
        self.assertEqual(row.edit.press.endValue(), 1.)
        QTest.mouseRelease(row.edit, Qt.LeftButton)
        self.flush()
        self.assertIs(table.editing, row)
        self.assertTrue(row.editors[0].hasFocus())
        self.assertEqual((row.edit.symbol, row.delete.symbol), ('check', 'close'))
        self.assertEqual(row.editors[0].focus.endValue(), 1.)
        self.assertEqual(row.highlight_edit.endValue(), 1.)
        row.editors[0].setText('夜景')
        QTest.keyClick(row.editors[0], Qt.Key_Tab)
        self.assertTrue(row.editors[1].hasFocus())
        row.editors[1].setText('样例')
        QTest.keyClick(row.editors[1], Qt.Key_Escape)
        self.flush()
        self.assertIsNone(table.editing)
        self.assertEqual([cell.text() for cell in row.cells], ['旅行', '示例'])
        self.assertEqual(row.highlight_edit.endValue(), 0.)
        self.assertEqual((row.edit.symbol, row.delete.symbol), ('edit-2', 'delete-2'))
        table.create.setFocus(Qt.TabFocusReason)
        QTest.keyClick(table.create, Qt.Key_Return)
        self.assertTrue(table.create.hasFocus())
        self.assertEqual(len(table.rows), 1)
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
        self.assertTrue(row.editors[1].hasFocus())
        self.assertEqual(row.editors[0].focus.endValue(), 0.)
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

    def test_bewly_rule_overflow_and_duplicate(self):
        from PySide6.QtTest import QTest
        from shiboken6 import isValid

        self.gallery.show_scene('bw-s58')
        self.flush()
        table = self.gallery.stage.widget()
        table.title.setText('旅行')
        table.create.click()
        self.flush()
        self.assertEqual(len(table.rows), 1)
        toast = table.warnings[0]
        self.assertTrue(toast.isVisible())
        self.assertEqual(toast.expiry.duration(), 5000)
        self.assertEqual(toast.panel.height(), 50)
        toast.expiry.setCurrentTime(2000)
        for _ in range(4):
            table.create.click()
        self.assertEqual(len(table.warnings), 4)
        self.assertEqual(table.queued, 1)
        self.assertIs(table.warnings[-1], toast)
        for item in table.warnings:
            if item.shift.state() == item.shift.State.Running:
                item.shift.setCurrentTime(item.shift.duration())
        self.assertEqual([item.y() - table.warnings[0].y() for item in table.warnings], [0, 58, 116, 174])
        self.app.sendEvent(toast.panel, QEvent(QEvent.Enter))
        self.assertEqual(toast.expiry.state(), toast.expiry.State.Paused)
        self.app.sendEvent(toast.panel, QEvent(QEvent.Leave))
        self.assertEqual(toast.expiry.state(), toast.expiry.State.Running)
        toast.expiry.setCurrentTime(5000)
        toast.effect.animation.setCurrentTime(toast.effect.animation.duration())
        self.assertTrue(toast.isHidden())
        self.assertEqual(len(table.warnings), 4)
        self.assertEqual(table.queued, 0)
        self.assertNotIn(toast, table.warnings)
        for item in list(table.warnings):
            item.dismiss.click()
            self.assertFalse(item.effect.open)
            item.effect.animation.setCurrentTime(item.effect.animation.duration())
        self.assertFalse(table.warnings)
        table.title.setText('这条标题用于测试列表在列宽不足时能否自动换行以及增加高度')
        table.note.setText('备注')
        table.create.click()
        self.flush()
        self.assertEqual(table.rows[0].height(), 57)
        self.assertEqual(table.height(), 202)
        for i in range(2, 11):
            table.title.setText(f'旅行 {i}')
            table.note.setText(f'记录 {i}')
            table.create.click()
        self.flush()
        self.assertEqual(table.view.height(), 400)
        self.assertEqual(table.rows[0].width(), 605)
        bar = table.view.verticalScrollBar()
        self.assertGreater(bar.maximum(), 160)
        pos = table.header.mapTo(table, table.header.rect().topLeft())
        bar.setValue(bar.maximum())
        self.flush()
        self.assertEqual(table.header.mapTo(table, table.header.rect().topLeft()), pos)
        row = table.rows[-2]
        self.assertEqual(row.height(), 57)
        QTest.mouseDClick(row.cells[0], Qt.LeftButton)
        self.assertEqual(row.height(), 43)
        row.editors[0].setText('短标题')
        QTest.keyClick(row.editors[0], Qt.Key_Return)
        self.assertEqual(row.height(), 43)
        self.assertEqual(row.cells[0].text(), '短标题')
        for i in range(6):
            table.rows[0].delete.click()
        self.flush()
        self.assertEqual(bar.maximum(), 0)
        self.assertEqual(table.rows[0].width(), 620)
        table.title.setText('旅行')
        table.create.click()
        toast = table.warnings[0]
        self.assertTrue(toast.isVisible())
        self.gallery.show_scene('bw-s28')
        self.flush()
        self.assertFalse(isValid(toast))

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

    def test_bewly_settings_stage_material(self):
        for light, expected in ((False, '#2c2d31'), (True, '#fafafb')):
            if self.lab.light != light:
                self.lab.theme_button.click()
            view = self.gallery.stage.viewport()

            def background(key):
                self.gallery.show_scene(key)
                self.flush()
                image = view.grab().toImage()
                offset = round(16*image.devicePixelRatio())
                return image.pixelColor(offset, offset).name()

            initial = background('collapse')
            for n in (24, 26, 38, 41):
                self.assertEqual(background(f'bw-s{n:02}'), expected)
            self.assertEqual(background('bw-s39'), initial)
            self.assertEqual(background('collapse'), initial)

    def test_bewly_switch_hit_areas(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        from dev.control_library.bewly_surfaces import Switch

        for n, width in ((5, 286), (52, 286), (26, 55), (39, 55)):
            with self.subTest(scene=n):
                self.gallery.show_scene(f'bw-s{n:02}')
                self.flush()
                sample = self.gallery.stage.widget()
                if n in (5, 52):
                    sample.open_panel()
                    sample.effect.animation.setCurrentTime(sample.effect.animation.duration())
                switch = sample.findChild(Switch)
                self.assertTrue(switch.isVisible())
                self.assertEqual(switch.contentsRect().getRect(), (0, 6, width, 24))
                for x in (3, 30, width-2):
                    initial = switch.isChecked()
                    QTest.mouseClick(switch, Qt.LeftButton, pos=QPoint(x, 18))
                    self.assertNotEqual(switch.isChecked(), initial)
                for p in (QPoint(-1, 18), QPoint(width, 18), QPoint(16, 5), QPoint(16, 30)):
                    self.assertFalse(switch.hitButton(p))

    def test_bewly_sort_row_actions(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        from dev.control_library.bewly_surfaces import Switch

        self.gallery.show_scene('bw-s38')
        self.flush()
        self.app.setActiveWindow(self.lab)
        order = self.gallery.stage.widget()
        first, second, *_, last = order.rows
        switches = [b for row in order.rows for b in row.findChildren(Switch)]
        self.assertEqual([b.isChecked() for b in switches], [False]*12+[True, False])
        self.assertEqual(first.focusPolicy(), Qt.NoFocus)
        # A 39px row has a half-pixel midpoint. The white thumb should be
        # centered on the nearest physical pixel at every preview scale.
        image = switches[0].grab().toImage()
        scale = image.devicePixelRatio()
        pixels = [image.pixelColor(round(23*scale), y) for y in range(image.height())]
        weights = [max(0, c.red()-150)*c.alpha() for c in pixels]
        center = sum((y+.5)*weight for y, weight in enumerate(weights))/sum(weights)
        self.assertAlmostEqual(center, round(first.height()*scale/2), delta=.2)
        for x in (580, 736, 810):
            QTest.mouseClick(first, Qt.LeftButton, pos=QPoint(x, 18))
            self.assertTrue(first.isChecked())
        for switch in switches[:2]:
            QTest.mouseClick(switch, Qt.LeftButton, pos=QPoint(3, 18))
            self.assertTrue(switch.isChecked())
        self.assertTrue(first.isChecked())
        switches[1].setFocus(Qt.TabFocusReason)
        QTest.keyClick(switches[1], Qt.Key_Tab)
        self.assertIs(self.app.focusWidget(), switches[2])
        for row in order.rows:
            QTest.mouseClick(row, Qt.LeftButton, pos=QPoint(300, 18))
            self.assertEqual(row.choice.currentValue(), float(row is last))
        self.assertEqual([row.isChecked() for row in order.rows], [False]*6+[True])
        QTest.mouseClick(first, Qt.LeftButton, pos=QPoint(300, 18))
        QTest.mouseClick(last, Qt.LeftButton, pos=QPoint(911, 18))
        self.assertTrue(first.isChecked())
        self.assertFalse(last.isChecked())
        order.reorder(first, 1)
        self.assertIs(order.rows[0], second)
        switches[3].setFocus(Qt.TabFocusReason)
        QTest.keyClick(switches[3], Qt.Key_Tab)
        self.assertIs(self.app.focusWidget(), switches[0])
        self.assertTrue(all(b.isChecked() for b in switches[:2]))

    def test_bewly_switch_track_colors(self):
        from unittest.mock import patch
        from PySide6.QtCore import QPoint, QVariantAnimation
        from PySide6.QtGui import QColor, QImage, QPainter
        from PySide6.QtTest import QTest
        from dev.control_library.bewly_surfaces import Switch

        # Browser track samples 50ms after release, direct clicks and Space.
        for light, bg, colors in (
                (False, '#222427', ((39, 112, 144), (44, 72, 88), (41, 95, 119), (44, 65, 77))),
                (True, '#f5f6f7', ((119, 188, 220), (187, 214, 229), (149, 201, 224), (200, 220, 230)))):
            with patch('ddm.theme.is_light', return_value=light), patch('ddm.motion.enabled', return_value=True):
                cases = ((True, 'release'), (False, 'click'), (True, 'click'), (False, 'space'))
                for (checked, action), expected in zip(cases, colors):
                    with self.subTest(light=light, checked=checked, action=action):
                        switch = Switch('示例', checked=checked)
                        switch.setAttribute(Qt.WA_TranslucentBackground)
                        if action != 'space':
                            switch.update_hover(QPoint(28, 18))
                        if action == 'release':
                            for anim in switch.findChildren(QVariantAnimation):
                                anim.setCurrentTime(anim.duration())
                        if action == 'space':
                            QTest.keyClick(switch, Qt.Key_Space)
                        else:
                            switch.click()
                        for anim in switch.findChildren(QVariantAnimation):
                            if anim.state() == anim.State.Running:
                                anim.setCurrentTime(50)
                        image = QImage(switch.size(), QImage.Format_RGB32)
                        image.fill(QColor(bg))
                        with QPainter(image) as painter:
                            switch.render(painter, QPoint())
                        channels = image.pixelColor(switch.width()-14, 18).getRgb()[:3]
                        for value, target in zip(channels, expected):
                            self.assertAlmostEqual(value, target, delta=2, msg=str(channels))
                        switch.deleteLater()

    def test_bewly_keyboard_and_label(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        from dev.control_library.bewly_search import Result

        self.gallery.show_scene('bw-s10')
        self.flush()
        self.app.setActiveWindow(self.lab)
        switch = self.gallery.stage.widget()
        self.assertTrue(switch.isChecked())
        QTest.mouseClick(switch, Qt.LeftButton, pos=QPoint(117, 18))
        self.assertTrue(switch.isChecked())
        QTest.mousePress(switch, Qt.LeftButton, pos=QPoint(25, 18))
        QTest.mouseMove(switch, QPoint(-6, 18))
        self.assertTrue(switch.isDown())
        self.assertEqual(switch.press.endValue(), 1.)
        QTest.mouseRelease(switch, Qt.LeftButton, pos=QPoint(-6, 18))
        self.assertFalse(switch.isDown())
        self.assertTrue(switch.isChecked())
        self.assertEqual(switch.press.endValue(), 0.)
        QTest.mouseClick(switch, Qt.LeftButton, pos=QPoint(20, 18))
        self.assertFalse(switch.isChecked())
        self.assertFalse(switch.keyboard_focus)
        QTest.keyClick(switch, Qt.Key_Space)
        self.assertTrue(switch.isChecked())
        self.assertTrue(switch.keyboard_focus)
        QTest.mouseClick(switch, Qt.LeftButton, pos=QPoint(95, 18))
        # Clicking the same focused input keeps Chrome's :focus-visible until blur.
        self.assertTrue(switch.keyboard_focus)
        self.assertFalse(switch.isChecked())
        switch.clearFocus()
        QTest.mouseClick(switch, Qt.LeftButton, pos=QPoint(95, 18))
        self.assertFalse(switch.keyboard_focus)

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
        from dev.control_library.bewly_inputs import fill
        from dev.control_library.bewly_parts import Item
        from dev.control_library.bewly_motion import BLUE, timing
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QColor, QImage, QRegion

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

        channels = sample(54)
        first = channels.findChild(Item)
        self.assertEqual(first.highlight, fill(2))
        self.assertEqual(first.inset, 52.5)
        hover(first, 300)
        # Render the shadow without the gallery's background or the sheet.
        shadow = QImage(channels.size(), QImage.Format_ARGB32_Premultiplied)
        shadow.fill(Qt.transparent)
        channels.render(shadow, QPoint(), QRegion(), channels.RenderFlag(0))
        x, y = channels.sheet.x(), channels.height()//2
        fade = [shadow.pixelColor(i, y).alpha() for i in range(x)]
        self.assertEqual(fade, sorted(fade))
        self.assertGreater(len(set(fade)), 7)
        self.assertEqual(shadow.pixelColor(x+5, y).alpha(), 0)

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
        self.assertTrue(authors.edge.isEnabled())
        self.assertIsNotNone(authors.window_area.graphicsEffect().opacityMask().gradient())
        authors.arrows[0].click()
        authors.scroll.setCurrentTime(authors.scroll.duration())
        authors.shade.setCurrentTime(authors.shade.duration())
        self.assertEqual(authors.strip.x(), 0)
        self.assertFalse(authors.edge.isEnabled())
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
                if strip.slide.duration():
                    strip.scroll_to(1)
                    strip.slide.setCurrentTime(strip.slide.duration())
                    offsets = []
                    strip.slide.valueChanged.connect(offsets.append)
                    strip.scroll_to(-1)
                    self.assertTrue(all(x == 340 for x in offsets), offsets)
                    strip.slide.setCurrentTime(100)
                    current = strip.offset
                    offsets.clear()
                    strip.scroll_to(1)
                    self.assertTrue(all(round(x) == current for x in offsets), offsets)
                    strip.slide.stop()
                    strip.shift(0)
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

    def test_bewly_gallery_focus_and_navigation(self):
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QEnterEvent, QWheelEvent
        from PySide6.QtTest import QTest

        self.app.setActiveWindow(self.lab)
        self.gallery.show_scene('bw-s88')
        self.flush()
        album = self.gallery.stage.widget()

        def finish_slide():
            album.slide.setCurrentTime(album.slide.duration())
            self.assertEqual(album.previous, album.page)

        def hover(inside):
            album.setAttribute(Qt.WA_UnderMouse, inside)
            self.app.sendEvent(album, QEnterEvent(QPointF(), QPointF(), QPointF())
                               if inside else QEvent(QEvent.Leave))
            album.fade.setCurrentTime(album.fade.duration())

        hover(True)
        self.assertTrue(album.hasFocus())
        hover(False)
        self.assertFalse(album.hasFocus())
        self.assertEqual(album.fade.currentValue(), 0.)
        hover(True)
        thumb = album.thumbs[1]
        QTest.mouseClick(thumb, Qt.LeftButton)
        self.assertTrue(thumb.hasFocus())
        hover(False)
        self.assertTrue(thumb.isVisible())
        self.assertEqual(album.page, 1)
        if album.slide.duration():
            self.assertEqual(album.slide.duration(), 320)
            album.slide.setCurrentTime(160)
            self.assertEqual(album.previous, 0)
            QTest.keyClick(thumb, Qt.Key_Right)
            self.assertEqual(album.page, 1)
        finish_slide()
        QTest.keyClick(thumb, Qt.Key_Right)
        self.assertTrue(thumb.hasFocus())
        self.assertEqual(album.page, 2)
        finish_slide()
        QTest.keyClick(thumb, Qt.Key_Return)
        self.assertEqual(album.page, 1)
        finish_slide()
        self.assertTrue(album.viewer.isHidden())
        thumb.clearFocus()
        self.assertEqual(album.fade.endValue(), 0.)
        album.fade.setCurrentTime(album.fade.duration())
        self.assertEqual(album.fade.currentValue(), 0.)
        arrow = album.arrows[1]
        arrow.setFocus(Qt.OtherFocusReason)
        self.assertTrue(arrow.hasFocus())
        self.assertEqual(album.fade.endValue(), 1.)
        self.assertIsNone(album.outlined)
        QTest.keyClick(arrow, Qt.Key_Right)
        self.assertIs(album.outlined, arrow)
        self.assertEqual(album.page, 2)
        finish_slide()
        QTest.keyClick(arrow, Qt.Key_Return)
        self.assertEqual(album.page, 0)
        finish_slide()
        self.assertTrue(album.viewer.isHidden())
        QTest.mouseClick(arrow, Qt.LeftButton)
        self.assertIsNone(album.outlined)
        self.assertEqual(album.page, 1)
        finish_slide()
        arrow.clearFocus()
        album.setFocus(Qt.TabFocusReason)
        album.fade.setCurrentTime(album.fade.duration())
        QTest.keyClick(album, Qt.Key_Tab)
        self.assertTrue(album.arrows[0].hasFocus())
        self.assertEqual(album.fade.endValue(), 1.)
        QTest.keyClick(album.arrows[0], Qt.Key_Space)
        self.assertEqual(album.page, 0)
        finish_slide()
        album.setFocus()
        QTest.keyClick(album, Qt.Key_Return)
        QTest.keyClick(album, Qt.Key_Space)
        QTest.mouseClick(album, Qt.LeftButton, pos=QPoint(360, 8))
        self.assertTrue(album.viewer.isHidden())
        QTest.mouseClick(album, Qt.LeftButton, pos=QPoint(360, 225))
        self.assertTrue(album.viewer.hasFocus())
        self.assertTrue(arrow.isHidden())
        self.assertEqual(album.fade.endValue(), 0.)
        QTest.keyClick(album.viewer, Qt.Key_Escape)
        self.assertTrue(album.viewer.isHidden())
        self.assertTrue(arrow.isVisible())
        for dx, expected in ((-45, 0), (-50, 0), (-1, 1), (-120, 1)):
            wheel = QWheelEvent(QPointF(110, 150), QPointF(110, 150), QPoint(dx, 0), QPoint(),
                                Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
            self.app.sendEvent(album, wheel)
            self.assertEqual(album.page, expected)
            finish_slide()
        self.assertTrue(album.wheel_lock.isActive())
        self.assertEqual((album.wheel_reset.interval(), album.wheel_lock.interval()), (220, 520))

    def test_bewly_viewer_focus(self):
        from unittest.mock import patch
        from PySide6.QtTest import QTest

        def has_ring(viewer):
            edge = viewer.grab().toImage().pixelColor(0, 24)
            return edge.blue() - edge.red() > 130

        self.app.setActiveWindow(self.lab)
        self.gallery.show_scene('bw-s74')
        self.gallery.search.setFocus()
        self.gallery.search.setText('S75')
        self.flush()
        self.assertEqual(self.gallery.key, 'bw-s75')
        self.assertTrue(self.gallery.search.hasFocus())
        self.gallery.search.clear()
        self.gallery.listing.setFocus()
        self.gallery.show_scene('bw-s74')
        self.gallery.show_scene('bw-s75')
        self.assertTrue(self.gallery.listing.hasFocus())
        self.gallery.show_scene('bw-s74')
        self.gallery.listing.clearFocus()
        for n in (75, 87):
            self.gallery.show_scene(f'bw-s{n}')
            self.flush()
            host = self.gallery.stage.widget()
            viewer = host.viewer
            if n == 87:
                host.open()
                self.assertFalse(has_ring(viewer))
                viewer.focus_delay.setCurrentTime(viewer.focus_delay.duration())
            self.assertTrue(viewer.hasFocus())
            self.assertTrue(has_ring(viewer))
            QTest.keyClick(viewer, Qt.Key_Tab)
            self.assertTrue(viewer.exit.hasFocus())
            self.assertFalse(has_ring(viewer))
            self.assertEqual(viewer.exit.graphicsEffect() is not None, n == 87)
            QTest.keyClick(viewer.exit, Qt.Key_Backtab)
            self.assertFalse(viewer.hasFocus())
            QTest.mouseClick(viewer.zoom, Qt.LeftButton)
            QTest.keyClick(viewer.zoom, Qt.Key_Escape)
            self.assertTrue(has_ring(viewer))
        with patch('ddm.motion.enabled', return_value=False):
            self.gallery.refresh()
            host = self.gallery.stage.widget()
            host.open()
            self.assertTrue(has_ring(host.viewer))

    def test_bewly_viewer_input(self):
        from PySide6.QtTest import QTest

        self.app.setActiveWindow(self.lab)
        for n in (75, 87):
            self.gallery.show_scene(f'bw-s{n}')
            self.flush()
            host = self.gallery.stage.widget()
            if n == 87:
                host.open()
            viewer = host.viewer
            self.flush()
            field = viewer.zoom
            QTest.mouseClick(field, Qt.LeftButton)
            self.assertEqual(field.selectedText(), '100%')
            self.assertEqual(field.tint.duration(), 150)
            self.assertEqual(field.tint.endValue(), 1.)
            QTest.keyClicks(field, '183')
            QTest.keyClick(field, Qt.Key_Escape)
            self.assertTrue(viewer.hasFocus())
            self.assertEqual((viewer.scale, field.text()), (1., '100%'))
            QTest.mouseClick(field, Qt.LeftButton)
            QTest.keyClicks(field, '88')
            QTest.keyClick(field, Qt.Key_Tab)
            self.assertTrue(viewer.tools[1].hasFocus())
            self.assertEqual((viewer.scale, field.text()), (.88, '88%'))
            QTest.mouseClick(field, Qt.LeftButton)
            for text, expected in [('19', '25%'), ('abc', '25%'), ('125', '125%'),
                                   ('1 5 4%', '154%'), ('135 px', '135%'), ('-1', '135%')]:
                QTest.keyClicks(field, text)
                QTest.keyClick(field, Qt.Key_Return)
                self.assertTrue(field.hasFocus())
                self.assertEqual((field.text(), field.selectedText()), (expected, expected))
            QTest.mouseClick(viewer.tools[1], Qt.LeftButton)
            self.assertTrue(viewer.tools[1].hasFocus())
            self.assertAlmostEqual(viewer.scale, 1.6)
            QTest.keyClick(viewer.tools[1], Qt.Key_Return)
            self.assertAlmostEqual(viewer.scale, 1.85)
            self.assertEqual(viewer.tools[1].highlight.getRgb(), (0, 0, 0, 184))
            self.assertEqual([b.glyph_font.pixelSize() for b in viewer.tools], [20]*4)
            self.assertEqual(viewer.bar.width(), 317 if n == 87 else 329)
            self.assertEqual(viewer.exit.text(), '×' if n == 87 else '')
            QTest.mouseClick(viewer.tools[2], Qt.LeftButton)
            QTest.keyClick(viewer.tools[2], Qt.Key_Right)
            self.assertEqual(viewer.page, 1)
            QTest.keyClick(viewer.tools[2], Qt.Key_Left)
            self.assertEqual(viewer.page, 0)
            QTest.keyClick(viewer.tools[2], Qt.Key_Escape)
            self.assertTrue(viewer.isHidden())

    def test_bewly_episode_vote_and_branch_keys(self):
        from unittest.mock import patch

        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest

        self.app.setActiveWindow(self.lab)
        self.gallery.show_scene('bw-s60')
        self.flush()
        episodes = self.gallery.stage.widget()
        first, second = episodes.buttons[:2]
        ink = first.ink
        QTest.mouseClick(first, Qt.LeftButton)
        self.assertEqual(first.ink, ink)
        first.setFocus(Qt.TabFocusReason)
        QTest.keyClick(first, Qt.Key_Tab)
        self.assertTrue(second.graphicsEffect().keyboard)

        self.gallery.show_scene('bw-s70')
        self.flush()
        vote = self.gallery.stage.widget()
        with patch('dev.control_library.bewly_feeds.QDateTime') as clock:
            for seconds, expected in ((3601, '1小时1分钟后截止'), (3600, '1小时后截止'),
                                      (1, '1分钟后截止'), (0, '100 人参与')):
                clock.currentSecsSinceEpoch.return_value = 2140000000-seconds
                vote.countdown()
                self.assertTrue(vote.deadline.text().endswith(expected))
        snow, sea = vote.group.buttons()
        snow.setFocus(Qt.TabFocusReason)
        QTest.keyClick(snow, Qt.Key_Tab)
        self.assertIs(self.app.focusWidget(), sea)
        QTest.keyClick(sea, Qt.Key_Tab, Qt.ShiftModifier)
        self.assertIs(self.app.focusWidget(), snow)
        QTest.keyClick(snow, Qt.Key_Space)
        self.assertTrue(snow.isChecked())
        QTest.keyClick(snow, Qt.Key_Tab)
        self.assertTrue(snow.isChecked())
        QTest.keyClick(sea, Qt.Key_Return)
        self.assertTrue(sea.isChecked())
        self.assertTrue(vote.submit.isEnabled())

        self.gallery.show_scene('bw-s71')
        self.flush()
        tree = self.gallery.stage.widget()
        toggle = tree.toggle
        toggle.setFocus(Qt.TabFocusReason)
        QTest.keyClick(toggle, Qt.Key_Return)
        self.assertEqual(tree.height(), 56)
        QTest.keyPress(toggle, Qt.Key_Space)
        self.assertEqual(tree.height(), 168)
        QTest.keyRelease(toggle, Qt.Key_Space)
        self.assertEqual(tree.height(), 168)
        self.assertTrue(toggle.keyboard_focus)
        point = QPoint(39, 89)
        self.assertIs(tree.childAt(point), toggle)
        self.assertIsNone(tree.childAt(QPoint(62, 89)))
        QTest.mouseClick(toggle, Qt.LeftButton, pos=toggle.mapFrom(tree, point))
        self.assertFalse(toggle.keyboard_focus)
        self.assertEqual(tree.height(), 56)
        self.assertEqual(toggle.accessibleName(), '展开此评论及回复')

    def test_bewly_feed_and_images(self):
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QLabel
        from shiboken6 import isValid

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
        for distance, expected_ms in ((43, 110), (86, 147), (129, 176), (172, 200)):
            menu.bar.setValue(distance)
            menu.top.click()
            if menu.slide.duration():
                self.assertAlmostEqual(menu.slide.duration(), expected_ms, delta=3)
                menu.slide.setCurrentTime(50)
                self.assertGreater(menu.bar.value(), 0)
                self.assertLess(menu.bar.value(), distance)
            menu.slide.setCurrentTime(menu.slide.duration())
            self.assertEqual(menu.bar.value(), 0)
        menu.bar.setValue(menu.bar.maximum()-43)
        menu.bottom.click()
        if menu.slide.duration():
            menu.slide.setCurrentTime(50)
            self.assertAlmostEqual(menu.bar.maximum()-menu.bar.value(), 10, delta=5)
        menu.slide.setCurrentTime(menu.slide.duration())
        self.assertEqual(menu.bar.value(), menu.bar.maximum())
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
        warning = vote.warnings[0]
        self.assertTrue(warning.effect.open)
        self.assertIs(warning.parentWidget(), vote.parentWidget())
        self.assertEqual(warning.panel.findChild(QLabel).text(), '登录后才能参与投票')
        self.assertEqual(warning.panel.height(), 50)
        self.assertEqual(warning.expiry.duration(), 5000)
        warning.effect.animation.setCurrentTime(300)
        warning.dismiss.click()
        warning.effect.animation.setCurrentTime(200)
        self.assertFalse(vote.warnings)
        vote.submit.click()
        pending = vote.warnings[0]
        tree = sample(71)
        self.assertFalse(isValid(pending))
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
        self.assertIn('「设置」', self.gallery.description.text())
        self.assertEqual(layout.hint.text(), '点击你想要调整的元素')
        first, second = layout.shortcuts[:2]
        QTest.mouseClick(first, Qt.LeftButton)
        self.assertIs(self.app.focusWidget(), first)
        self.assertFalse(first.keyboard)
        QTest.keyClick(first, Qt.Key_Tab)
        self.assertTrue(second.keyboard)
        QTest.keyClick(second, Qt.Key_Return)
        self.assertIn(second.text(), self.gallery.description.text())
        self.assertEqual(layout.hint.text(), '点击你想要调整的元素')
        self.assertEqual(layout.slots[4].symbol, 'mingcute:pin-line')
        self.assertEqual(layout.slots[12].symbol, 'mingcute:upload-line')
        self.assertEqual(layout.slots[13].symbol, 'tabler:bell')
        self.assertEqual(layout.login.width(), 90)
        layout.done.click()
        self.assertTrue(layout.slots[0].isHidden())
        self.assertTrue(layout.hint.isHidden())
        self.assertTrue(layout.login.isVisible())
        self.assertEqual(layout.login.x(), 722)
        self.assertEqual(layout.fade.endValue(), 0.)
        self.assertEqual(layout.fade.duration(), 333)
        self.assertEqual(layout.search_shift.duration(), 200)
        self.assertEqual(layout.done.accessibleName(), '编辑模式')
        QTest.keyClick(layout.done, Qt.Key_Return)
        self.assertTrue(layout.slots[0].isVisible())
        self.assertEqual(layout.fade.endValue(), 1.)
        self.assertEqual(layout.login.x(), 370)
        self.assertEqual(layout.done.accessibleName(), '完成')
        QTest.keyClick(first, Qt.Key_Escape)
        self.assertFalse(layout.editing)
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
        if opus.slide.duration():
            self.assertEqual(opus.previous, 0)
            opus.slide.setCurrentTime(opus.slide.duration())
            self.assertEqual(opus.previous, 1)

    def test_bewly_player_focus_order(self):
        from PySide6.QtTest import QTest

        self.app.setActiveWindow(self.lab)
        self.gallery.show_scene('bw-s80')
        self.flush()
        picture = self.gallery.stage.widget()
        picture.external.setFocus(Qt.TabFocusReason)
        QTest.keyClick(picture.external, Qt.Key_Tab)
        self.assertTrue(picture.exit.graphicsEffect().keyboard)
        QTest.keyClick(picture.exit, Qt.Key_Return)
        self.assertFalse(picture.exit.isVisible())
        self.assertFalse(picture.isAncestorOf(self.gallery.replay))
        self.assertTrue(self.gallery.replay.isVisible())
        self.gallery.replay.click()
        self.assertTrue(picture.exit.isVisible())

        self.gallery.show_scene('bw-s85')
        self.flush()
        wide = self.gallery.stage.widget()
        # Offscreen can deactivate the lab when the preceding sample is detached.
        if self.app.platformName() == 'offscreen':
            self.app.setActiveWindow(self.lab)
        wide.exit.setFocus(Qt.TabFocusReason)
        self.assertIs(self.app.focusWidget(), wide.exit)
        for i in (0, 1, 2):
            QTest.keyClick(self.app.focusWidget(), Qt.Key_Tab)
            self.assertIs(self.app.focusWidget(), wide.tabs.button(i))
            self.assertTrue(wide.tabs.button(i).graphicsEffect().keyboard)
            self.assertEqual(wide.tabs.checkedId(), 0)
        QTest.keyClick(self.app.focusWidget(), Qt.Key_Return)
        self.assertEqual(wide.tabs.checkedId(), 2)
        QTest.keyClick(self.app.focusWidget(), Qt.Key_Tab, Qt.ShiftModifier)
        QTest.keyClick(self.app.focusWidget(), Qt.Key_Space)
        self.assertEqual(wide.tabs.checkedId(), 1)
        QTest.keyClick(wide.exit, Qt.Key_Return)
        self.assertTrue(self.gallery.replay.isVisible())
        self.assertFalse(wide.isAncestorOf(self.gallery.replay))

    def test_bewly_loading_frames(self):
        from unittest.mock import patch

        from PySide6.QtGui import QMovie
        from PySide6.QtWidgets import QLabel

        for enabled in (True, False):
            with patch('ddm.motion.enabled', return_value=enabled):
                for n in (43, 82):
                    self.gallery.show_scene(f'bw-s{n}')
                    self.flush()
                    sample = self.gallery.stage.widget()
                    image = next(label for label in sample.findChildren(QLabel) if label.movie())
                    animation = image.movie()
                    self.assertEqual(image.size().toTuple(), (46, 46))
                    self.assertEqual(animation.currentImage().size().toTuple(), (70, 70))
                    self.assertEqual(animation.frameCount(), 40)
                    self.assertEqual(animation.state() == QMovie.Running, enabled)
                    if not enabled:
                        self.assertEqual(animation.currentFrameNumber(), 0)
                    else:
                        animation.setPaused(True)
                        first = image.grab().toImage()
                        for _ in range(15):
                            self.assertTrue(animation.jumpToNextFrame())
                        self.assertNotEqual(first, image.grab().toImage())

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
        self.assertTrue(self.gallery.replay.isVisible())
        self.gallery.replay.click()
        self.assertTrue(picture.exit.isVisible())
        for n in (81, 89):
            clip = sample(n)
            self.assertEqual(clip.playback.isActive(), motion.enabled())
            self.assertEqual(clip.source_rect(0).size().toTuple(), (640, 360))
            self.assertEqual(clip.source_rect(3.74).getRect(), (16, 8, 606, 340))
            self.assertLess(clip.source_rect(7.99).width(), 575)
            self.assertEqual(clip.cursor().shape(), Qt.SizeHorCursor if n == 89 else Qt.ArrowCursor)
            clip.position = 7.6
            corner = clip.grab().toImage()
            self.assertEqual(corner.pixelColor(1, 1) == corner.pixelColor(24, 1), n == 81)
            clip.position = 0.
            start = QPoint(160, 80)
            QTest.mousePress(clip, Qt.LeftButton, pos=start)
            QTest.mouseMove(clip, QPoint(177, 80))
            self.assertFalse(clip.dragging)
            self.assertEqual(clip.playback.isActive(), motion.enabled())
            QTest.mouseMove(clip, QPoint(184, 118))
            QTest.mouseMove(clip, QPoint(250, 84))
            self.assertFalse(clip.dragging)
            QTest.mouseRelease(clip, Qt.LeftButton, pos=QPoint(250, 84))
            QTest.mousePress(clip, Qt.LeftButton, pos=start)
            QTest.mouseMove(clip, QPoint(250, 84))
            self.assertTrue(clip.dragging)
            self.assertAlmostEqual(clip.position-clip.start, 2.)
            self.assertEqual(clip.displayed, clip.position)
            self.assertEqual(clip.playback.isActive(), motion.enabled())
            QTest.mouseMove(clip, QPoint(295, 84))
            self.assertEqual(clip.seek.state(), clip.seek.State.Running)
            self.assertEqual(clip.seek.duration(), 120)
            self.assertAlmostEqual(clip.position-clip.start, 3.)
            self.assertAlmostEqual(clip.displayed-clip.start, 2.)
            QTest.mouseMove(clip, QPoint(304, 84))
            clip.seek.setCurrentTime(119)
            self.assertAlmostEqual(clip.displayed-clip.start, 2.)
            clip.seek.setCurrentTime(120)
            self.assertAlmostEqual(clip.displayed-clip.start, 3.2)
            QTest.mouseMove(clip, QPoint(250, 84))
            self.assertEqual(clip.seek.state(), clip.seek.State.Running)
            QTest.mouseRelease(clip, Qt.LeftButton, pos=QPoint(250, 84))
            self.assertEqual(clip.seek.state(), clip.seek.State.Stopped)
            self.assertAlmostEqual(clip.position-clip.start, 2.)
            self.assertEqual(clip.playback.isActive(), motion.enabled())
            if motion.enabled():
                clip.position = clip.duration
                clip.advance()
                self.assertEqual(clip.playback.isActive(), n == 81)
                if n == 89:
                    self.assertEqual(clip.frame_time(), clip.duration)
                else:
                    self.assertLess(clip.frame_time(), 1.)
            QTest.mousePress(clip, Qt.LeftButton, pos=start)
            QTest.mouseMove(clip, QPoint(115, 80))
            QTest.mouseMove(clip, QPoint(70, 80))
            self.assertEqual(clip.seek.state(), clip.seek.State.Running)
            clip.hide()
            QTest.mouseRelease(clip, Qt.LeftButton, pos=QPoint(70, 80))
            self.assertEqual(clip.seek.state(), clip.seek.State.Stopped)
            self.assertFalse(clip.playback.isActive())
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
        self.app.setActiveWindow(self.lab)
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
            self.assertTrue(sound.panel.isVisible())
            self.assertTrue(sound.strength.hasFocus())
            for control, step in ((sound.target, 1), (sound.strength, 6)):
                self.assertEqual(control.pageStep(), step)
                QTest.keyClick(control, Qt.Key_Home)
                QTest.keyClick(control, Qt.Key_PageUp)
                self.assertEqual(control.value(), control.minimum()+step)
                QTest.mouseClick(control, Qt.LeftButton, pos=QPoint(246, 8))
                self.assertEqual(control.value(), control.maximum())
                QTest.mouseClick(control, Qt.LeftButton, pos=QPoint(2, 8))
                self.assertEqual(control.value(), control.minimum())
            sound.enabled.setFocus(Qt.TabFocusReason)
            QTest.keyClick(sound.enabled, Qt.Key_Return)
            self.assertTrue(sound.enabled.isChecked())
            QTest.keyClick(sound.enabled, Qt.Key_Space)
            self.assertFalse(sound.enabled.isChecked())
            QTest.keyClick(sound.enabled, Qt.Key_Space)
            self.assertTrue(sound.enabled.isChecked())
            if n == 84:
                sound.show_history()
                self.assertEqual(len(sound.history), 61)
                sound.enabled.click()
                self.assertFalse(sound.history)
                self.assertFalse(sound.enabled.isChecked())
                sound.enabled.click()
                self.assertTrue(sound.enabled.isChecked())
            sound.target.setFocus(Qt.TabFocusReason)
            self.assertTrue(sound.target.hasFocus())
            QTest.keyClick(self.app.focusWidget(), Qt.Key_Escape)
            self.assertTrue(sound.panel.isHidden())
            self.assertTrue(sound.trigger.hasFocus())
            self.assertTrue(sound.trigger.property('keyboard'))
            self.assertGreaterEqual(frame.height()-sound.trigger.geometry().bottom()-1, 4)
            if motion.enabled():
                sound.trigger.slide.setCurrentTime(315)
                self.assertAlmostEqual(sound.trigger.knob_offsets()[0], 26., delta=.001)
                sound.trigger.slide.setCurrentTime(840)
                self.assertEqual(sound.trigger.knob_offsets(), (0., 0., 0.))
        wide = sample(85)
        wide.tabs.button(2).click()
        self.assertEqual(wide.tabs.checkedId(), 2)
        wide.exit.click()
        self.assertTrue(self.gallery.replay.isVisible())
        self.gallery.replay.click()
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
        from ddm.tile_menu import menu_choices
        from ddm.ui import ScaleCurveControl
        gallery = self.gallery
        gallery.original.setChecked(True)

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
            self.assertEqual([key for key, _ in sample('menu-order').rows()],
                             [row['id'] for row in menu_choices(None) if row['enabled']])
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
            sample = gallery.stage.widget()
            if key == 'palette':
                from ddm.ui.color_dialog import ColorPalette
                original = sample.findChild(ColorPalette)
                self.assertIs(original, sample.trigger)
            else:
                original = sample.layout().itemAt(0).widget()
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
