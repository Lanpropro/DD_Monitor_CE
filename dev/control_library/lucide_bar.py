"""Local icon comparison on the gallery's interactive playback tile."""
from pathlib import Path

from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QStyleOptionButton

from ddm import theme
from ddm.playback_controls import _icon_color
from ddm.ui import SegmentedControl
from .capture_entry import CaptureEntry


def icon_renderer(name, color, parent):
    path = Path(__file__).with_name('lucide') / (name + '.svg')
    svg = path.read_bytes().replace(b'currentColor', color.encode())
    return QSvgRenderer(svg, parent)


class LucideBar(CaptureEntry):
    def __init__(self):
        super().__init__()
        self.style_control = SegmentedControl([('original', '原版'), ('lucide', 'Lucide')], 'lucide')
        self.style_control.setFixedWidth(180)
        self.layout().setSpacing(8)
        self.layout().insertWidget(0, self.style_control, 0, Qt.AlignHCenter)
        self.tile.setFixedHeight(192)
        self.style_control.valueChanged.connect(self.refresh_icons)
        tile = self.tile
        self.zoomed = False
        tile.pauseToggled.connect(lambda: tile.set_paused(not tile.paused))
        tile.fullscreenRequested.connect(self.toggle_zoom)
        self.icons = {
            tile.pause_button: 'pause', tile.volume_button: 'volume-1',
            tile.replay_button: 'history', tile.danmaku_button: 'message-square-text',
            tile.danmaku_settings_button: 'settings', self.save: 'scissors',
            tile.fullscreen_button: 'maximize', tile.reload_button: 'refresh-cw', tile.close_button: 'x',
        }
        self.renderers = {}
        for button in self.icons:
            button.installEventFilter(self)

    def preview_icon(self, name):
        # Enter the requested state on a freshly loaded local trial.
        tile = self.tile
        if name == 'play':
            tile.set_paused(True)
        elif name == 'volume-2':
            tile.set_volume_from_slider(75)
        elif name == 'volume-x':
            tile.volume_button.click()
        elif name.startswith('message-square-'):
            tile.danmaku_button.setChecked(name == 'message-square-text')
        elif name == 'minimize':
            self.toggle_zoom()
        elif name == 'scissors':
            self.toggle_replay()
        if name in ('refresh-cw', 'x'):
            tile.keep_top_actions = True
            tile.set_controls_visible(True)
        self.feedback.setText(f'当前图标  ·  {name}.svg    可切换原版与 Lucide 查看差异。')

    def refresh_icons(self):
        for button in self.icons:
            button.update()

    def toggle_zoom(self):
        self.zoomed = not self.zoomed
        self.tile.fullscreen_button.setToolTip('退出全屏' if self.zoomed else '全屏查看这一路')
        self.tile.fullscreen_button.update()
        self.feedback.setText('仅预览全屏按钮的切换状态。')

    def icon_name(self, button):
        tile = self.tile
        if button is tile.pause_button and button.paused:
            return 'play'
        if button is tile.volume_button:
            if button.muted or not button.level:
                return 'volume-x'
            if button.level >= 50:
                return 'volume-2'
        if button is tile.danmaku_button and not button.isChecked():
            return 'message-square-off'
        if button is tile.fullscreen_button and self.zoomed:
            return 'minimize'
        return self.icons[button]

    def eventFilter(self, button, event):
        if event.type() != QEvent.Paint or self.style_control.value() != 'lucide':
            return super().eventFilter(button, event)
        # Keep the real button's hit target, focus, press transform and hover surface.
        option = QStyleOptionButton()
        button.initStyleOption(option)
        option.text = ''
        name = self.icon_name(button)
        color = (theme.ACCENT if button is self.save or name == 'message-square-text'
                 else _icon_color(button).name())
        key = name, color
        if key not in self.renderers:
            self.renderers[key] = icon_renderer(name, color, self)
        with QPainter(button) as painter:
            button._paint_button(painter, option)
            center = QRectF(button.rect()).center()
            if button is self.tile.volume_button and name != 'volume-x':
                center.setX(center.x() - 6)
                button._paint_channel(painter, center.y() - 6, center.x() - 1)
            if name in ('volume-x', 'message-square-off'):
                painter.setOpacity(.65)
            self.renderers[key].render(painter, QRectF(center.x() - 10, center.y() - 10, 20, 20))
        return True
