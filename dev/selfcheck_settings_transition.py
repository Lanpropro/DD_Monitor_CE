"""设置切页复用快照、连续打断、缩放收尾及录制页内部滚动。"""
import os
from pathlib import Path
import sys
from unittest.mock import patch

os.environ['DDM_NO_SAVE'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QAbstractAnimation, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QScrollArea, QWidget
from ddm import config, motion, theme
from ddm.dialogs import SettingsDialog


class PaintedPage(QWidget):
    def __init__(self, color):
        super().__init__()
        self.color = color
        self.paints = 0

    def paintEvent(self, event):
        self.paints += 1
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self.color))


def check_transition(app):
    stack = motion.SettingsStack()
    stack.resize(600, 400)
    pages = [PaintedPage(color) for color in ('red', 'green', 'blue')]
    from ddm.ui.basics import TitleLabel
    title = TitleLabel('Title', pages[1])
    title.setGeometry(0, 0, 200, 30)
    title.setStyleSheet('background:#ff00ff')
    for page in pages:
        stack.addWidget(page)
    stack.show()
    app.processEvents()
    with patch.object(motion, 'enabled', return_value=True):
        stack.show_page(1, animate=True)
        app.processEvents()
        assert stack._fade.duration() == 150
        assert stack._effect.opacity() == .75
        assert stack._effect.direction == 1
        assert pages[1].graphicsEffect() is stack._effect
        assert stack.graphicsEffect() is None
        start_paints = pages[1].paints
        # 模拟视频预览等内容持续更新；动画帧只应合成一次取得的页面快照。
        for frame in range(10, 130, 10):
            stack._fade.setCurrentTime(frame)
            pages[1].update()
            app.processEvents()
        extra_paints = pages[1].paints - start_paints
        assert extra_paints == 0, f'动画期间重复绘制设置内容 {extra_paints} 次'
        opacity = stack._effect.opacity()
        stack.show_page(2, animate=True)
        app.processEvents()
        assert stack._effect.opacity() >= opacity
        snapshot = stack.grab().toImage()
        assert snapshot.pixelColor(300, 200).blue() > snapshot.pixelColor(300, 200).green()
        stack.resize(640, 420)
        app.processEvents()
        assert stack.graphicsEffect() is None
        assert stack._fade.state() == QAbstractAnimation.Stopped
        assert pages[2].size() == stack.contentsRect().size()
        assert pages[2].graphicsEffect() is None and pages[1].graphicsEffect() is None
        stack.show_page(1, animate=True)
        assert stack._effect.direction == -1
        frame = stack.grab().toImage()
        scale = frame.devicePixelRatio()
        for y in (1, 28):
            assert frame.pixelColor(round(100 * scale), round(y * scale)) == QColor('#ff00ff')
        stack.hide()
        assert pages[1].graphicsEffect() is None
        assert stack.graphicsEffect() is None
        stack.show()
        stack.show_page(0, animate=False)
        assert stack._effect is None
        with patch.object(motion, 'enabled', return_value=False):
            stack.show_page(1, animate=True)
            assert stack._effect is None
        stack.show_page(2, animate=True)
        stack.removeWidget(pages[2])
        assert stack._effect is None and pages[2].graphicsEffect() is None
    stack.close()
    print('PASS: 页面内容在动画期间重复绘制 0 次；切页、缩放、隐藏及关闭动画正常')


def check_input_during_reveal(app):
    from ddm.settings_focus import SettingsInputFocus
    from ddm.settings_wheel import deliver

    for hosted in (False, True):
        # A hosted stack is its own input root. The settings shell owns local pages.
        stack = motion.SettingsStack()
        root = stack if hosted else QWidget()
        if not hosted:
            root.stack = stack
            stack.setParent(root)
        root.resize(480, 320)
        stack.resize(root.size())
        focus = SettingsInputFocus(root)
        scroll = QScrollArea()
        button = QPushButton('Click')
        button.resize(350, 1200)
        scroll.setWidget(button)
        stack.addWidget(scroll)
        root.show()
        app.processEvents()
        bar = scroll.verticalScrollBar()
        pressed = []
        button.pressed.connect(lambda: pressed.append(scroll.graphicsEffect()))

        def stalled_reveal():
            stack.reveal_page(1)
            stack._fade.pause()
            stack.grab()
            assert scroll.graphicsEffect() is not None

        with patch.object(motion, 'enabled', return_value=True):
            stalled_reveal()
            deliver(stack, dict(x=50, y=50, delta=-120, buttons=0, modifiers=0))
            assert bar.value() == bar.singleStep() > 0
            assert scroll.graphicsEffect() is None, 'First wheel left the page snapshot visible'
            stalled_reveal()
            QTest.mouseClick(button, Qt.LeftButton)
            assert pressed == [None], 'Click must reach the real button once, after the snapshot is gone'
            stalled_reveal()
            QTest.keyClick(button, Qt.Key_Space)
            assert pressed == [None, None]
            stalled_reveal()
            QTest.qWait(stack._fade.duration() + 250)
            assert scroll.graphicsEffect() is None and stack._fade.state() == QAbstractAnimation.Stopped
        app.removeEventFilter(focus)
        root.close()
        root.deleteLater()
    print('PASS: first wheel, click, key and stalled animation timeout for local and hosted pages')


def check_first_layout(app):
    from ddm.settings_layout import SettingsColumns
    dialog = SettingsDialog(config.DEFAULT_SETTINGS, {}, preview=True)
    dialog.set_host_layout(False, (0, 0, 1600, 1000))
    dialog.resize(1200, 800)
    dialog.show()
    app.processEvents()
    with patch.object(motion, 'enabled', return_value=True):
        for key in ('appearance', 'recording', 'playback', 'wall', 'notifications'):
            index = dialog.PAGE_INDEX[key]
            page = dialog._page(index)
            dialog.stack.show_page(index, animate=True)
            grids = [grid for grid in page.findChildren(SettingsColumns) if grid.isVisible()]
            assert grids and grids[0].columns == 2, key
            def positions():
                return [[card.geometry().getRect()[:3] for _, card, _ in grid.entries] for grid in grids]
            first = positions()
            dialog.stack.grab()
            dialog.stack.finish_transition()
            for _ in range(5):
                app.processEvents()
            assert first == positions(), (key, first, positions())
        dialog.set_material({'settings_card_layout': 'vertical'})
        dialog.stack.show_page(dialog.PAGE_INDEX['appearance'], animate=True)
        assert dialog.appearance_page.sections.columns == 1
    dialog.reject()
    print('PASS: 首帧与最终卡片位置一致，保留单列偏好')


def check_recording_scroll(app):
    dialog = SettingsDialog(config.DEFAULT_SETTINGS, {})
    dialog.show()
    app.processEvents()
    original_size = dialog.size()
    dialog.nav.setCurrentRow(dialog.PAGE_INDEX['recording'])
    app.processEvents()
    assert dialog.size() == original_size, (original_size, dialog.size())
    page = dialog.recording_page
    scroll = page.scroll
    # Guarantee overflow regardless of the platform's font metrics.
    scroll.setMaximumHeight(240)
    app.processEvents()
    assert scroll.verticalScrollBar().maximum() > 0
    assert scroll.horizontalScrollBar().maximum() == 0
    scroll.ensureWidgetVisible(page.lock_quality)
    app.processEvents()
    bottom = page.lock_quality.mapTo(scroll.viewport(), page.lock_quality.rect().bottomRight())
    assert scroll.viewport().rect().contains(bottom)
    assert dialog.reset_button.isHidden()
    assert page.values()['recording_segment_minutes'] == config.DEFAULT_SETTINGS['recording_segment_minutes']
    dialog.nav.setCurrentRow(0)
    app.processEvents()
    assert dialog.size() == original_size
    dialog.reject()
    print('PASS: 录制页不撑高设置窗口，末尾选项可滚动访问，无横向滚动')


if __name__ == '__main__':
    app = QApplication([])
    app.setStyleSheet(theme.qss())
    check_transition(app)
    check_input_during_reveal(app)
    check_first_layout(app)
    check_recording_scroll(app)
